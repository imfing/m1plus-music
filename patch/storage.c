/* The walk of the card behind the Storage and Files pages (patch/storage.h, docs/modules/storage.md).
 *
 * The library has no file sizes, so they are read from the card: every folder once, one statx a file, on a thread below the
 * player and the UI. The thread owns `made`, `path` and `files` until it sets `fin`; the UI thread joins it then and takes
 * the result. The result is kept on the card (STO_FILE) and used again while the free space is about the same.
 */
#include "offsets.inc"
#include "stock.h"
#include "common.h"
#include "entries.h"
#include "home.h"
#include "podcasts.h"
#include "i18n.h"
#include "fnv.h"
#include "storage.h"

#define STO_FILE CARD_DIR "/storage"
#define STO_MAGIC 0x31415453u /* "STA1" */
#define STO_DEPTH 40
#define STO_DIRS 32768 /* folders remembered; the sums go on past them */
#define STO_SLACK_KB (16u << 10) /* the free space moves by itself: covers, statistics, the queue */
#define STO_NICE 10
#define STO_HALT_MS 500
#define STO_CARD_MS 500 /* how often the card is looked for */
#define STO_TRIES 3 /* a walk that could not start or read the card is tried again */
#define STO_RETRY_MS 2000
#define STO_IN \
    "/tmp/mmc_add" /* removed before the card is unmounted and made after it is mounted: by mdev, and by stock around Standby */

#define STATX_WANT 0x643u /* STATX_TYPE | MODE | MTIME | SIZE | BLOCKS */

typedef struct {
    unsigned key, kb, items; /* key: a hash of its path without case, as the card's file system has it */
} sto_dir_t;

typedef struct {
    unsigned magic, ndir, total_kb, free_kb, kb[STO_KINDS];
} sto_head_t;

typedef struct {
    sto_head_t h;
    sto_dir_t *dir;
} sto_set_t;

extern int cc_setprio(int which, int who, int prio); /* patch/covercache.c */

static struct {
    int users, want, run, have, made_ok, tries, failed;
    int bad, lost; /* the thread's: folders and files it could not read; the root was one */
    unsigned card, on, look, at; /* storage_card: of `now`, of the walk; when to look for it, when to start the walk */
    volatile int fin, cancel;
    unsigned long thread;
    sto_set_t now, made;
    unsigned cap;
    volatile unsigned files;
    char path[STORAGE_PATH];
} sto __attribute__((section(".scratch")));

/* What the pages do not show unless asked: dot names and what other systems leave on a card. */
int storage_hidden(const char *name) {
    static const char *const junk[] = {"System Volume Information", "$RECYCLE.BIN", "RECYCLER", "lost+found"};
    unsigned i;
    if (*name == '.') return 1;
    for (i = 0; i < sizeof junk / sizeof junk[0]; ++i)
        if (!cc_nocase(name, junk[i])) return 1;
    return 0;
}

int storage_ext(const char *name, const char *list) {
    const char *dot = strrchr(name, '.');
    if (!dot || dot == name) return 0;
    ++dot;
    while (*list) {
        const char *d = dot;
        while (*d && *list && *list != ' ' && (*d >= 'A' && *d <= 'Z' ? *d + 32 : *d) == *list) ++d, ++list;
        if (!*d && d != dot && (!*list || *list == ' ')) return 1;
        while (*list && *list != ' ') ++list;
        while (*list == ' ') ++list;
    }
    return 0;
}

int storage_audio(const char *name) {
    return storage_ext(
        name, "mp3 flac wav aac m4a m4b ape ogg oga opus wma aif aiff aifc dsf dff iso dts alac mp2 mpc wv tta");
}

int storage_stat(const char *path, int *dir, unsigned *kb, int *mtime, int on_card) {
    unsigned sx[64], lo, hi, blk; /* struct statx: mode at 28, size at 40, blocks at 48, mtime at 112 */
    memset(sx, 0, sizeof sx);
    if (ft_statx(-100 /* AT_FDCWD */, path, 0, STATX_WANT, sx)) return 0;
    *dir = (((unsigned short *)sx)[14] & 0xf000) == 0x4000;
    lo = sx[10], hi = sx[11];
    *kb = hi >= 1024 ? 0xffffffffu : hi << 22 | lo >> 10;
    if (lo & 1023) ++*kb;
    blk = sx[13] << 31 | sx[12] >> 1; /* (of 512 bytes) */
    if (on_card && blk) *kb = blk;
    if (mtime) *mtime = (int)sx[28];
    return 1;
}

unsigned storage_card(void) {
    unsigned sx[64], h = FNV_SEED, i;
    static const unsigned char word[] = {8, 9, 28,
                                         30}; /* struct statx: the inode, the mtime's seconds and nanoseconds */
    if (!m1_card_mounted()) return 0;
    memset(sx, 0, sizeof sx);
    if (ft_statx(-100 /* AT_FDCWD */, STO_IN, 0, 0x140u /* STATX_INO | MTIME */, sx))
        return STORAGE_UNSURE; /* (it comes or goes now) */
    for (i = 0; i < sizeof word; ++i) h = (h ^ sx[word[i]]) * FNV_PRIME;
    return h > STORAGE_UNSURE ? h : STORAGE_UNSURE + 1;
}

int storage_same(unsigned card) { return card > STORAGE_UNSURE && storage_card() == card; }

static void sto_remember(unsigned key, unsigned kb, unsigned items) {
    sto_dir_t *d;
    if (sto.made.h.ndir >= sto.cap) {
        unsigned cap = sto.cap ? sto.cap * 2 : 512;
        if (cap > STO_DIRS || !(d = calloc(cap, sizeof *d))) return;
        if (sto.made.dir) memcpy(d, sto.made.dir, sto.made.h.ndir * sizeof *d);
        free(sto.made.dir);
        sto.made.dir = d, sto.cap = cap;
    }
    d = &sto.made.dir[sto.made.h.ndir++];
    d->key = key, d->kb = kb, d->items = items;
}

/* The kind of all that is in a folder of the card's top level; STO_OTHER: told by the file. -1: other whatever it is (the
 * player's own data, a computer's leftovers). */
static int sto_top(const char *name) {
    if (storage_hidden(name)) return -1;
    return !cc_nocase(name, "Podcasts")     ? STO_PODCASTS
           : !cc_nocase(name, "Audiobooks") ? STO_BOOKS
           : !cc_nocase(name, "Subsonic")   ? STO_SUBSONIC
                                            : STO_OTHER;
}

/* The folder sto.path (len bytes long); its size in KB. One with something in it that could not be read is not remembered:
 * its size is not known. */
static unsigned sto_walk(unsigned len, unsigned key, int kind, int depth) {
    unsigned sum = 0, items = 0, kb;
    char *ent;
    int was = sto.bad, *err = __errno_location();
    void *d;
    if (depth >= STO_DEPTH) return 0;
    if (!(d = opendir(sto.path))) {
        ++sto.bad, sto.lost |= !depth;
        return 0;
    }
    while (!sto.cancel) {
        *err = 0;
        if (!(ent = readdir(d))) {
            if (*err) ++sto.bad, sto.lost |= !depth;
            break;
        }
        const char *name = ent + 11; /* struct dirent: d_type at 10, d_name at 11 */
        unsigned n = strlen(name);
        int type = ent[10], dir = type == 4;
        if (!strcmp(name, ".") || !strcmp(name, "..") || len + n + 2 > sizeof sto.path) continue;
        if (type != 0 && type != 4 && type != 8) continue; /* (a link, a device) */
        sto.path[len] = '/';
        memcpy(sto.path + len + 1, name, n + 1);
        if ((dir || storage_stat(sto.path, &dir, &kb, (int *)0, 1))) {
            name = sto.path + len + 1;
            if (!storage_hidden(name)) ++items;
            if (dir)
                sum += sto_walk(len + 1 + n, m1_fnv_fold(m1_fnv_fold(key, "/"), name), depth ? kind : sto_top(name),
                                depth + 1);
            else {
                int k = kind < 0 ? STO_OTHER : kind == STO_OTHER && storage_audio(name) ? STO_MUSIC : kind;
                sum += kb, sto.made.h.kb[k] += kb;
                ++sto.files;
            }
        } else
            ++sto.bad;
        sto.path[len] = 0;
    }
    closedir(d);
    if (sto.bad == was) sto_remember(key, sum, items);
    return sum;
}

static int sto_space(unsigned *total, unsigned *left) {
    unsigned fs[32]; /* MIPS o32 statfs: f_bsize 1, f_blocks 3, f_bavail 7 */
    memset(fs, 0, sizeof fs);
    if (!m1_card_mounted() || statfs(STORAGE_ROOT, fs)) return 0;
    *total = (unsigned)((unsigned long long)fs[3] * fs[1] >> 10);
    *left = (unsigned)((unsigned long long)fs[7] * fs[1] >> 10);
    return 1;
}

/* By key, for storage_dir. */
static void sto_sort(sto_dir_t *d, unsigned n) {
    unsigned gap, i, k;
    for (gap = n / 2; gap; gap /= 2)
        for (i = gap; i < n; ++i) {
            sto_dir_t t = d[i];
            for (k = i; k >= gap && d[k - gap].key > t.key; k -= gap) d[k] = d[k - gap];
            d[k] = t;
        }
}

static void *sto_main(void *unused) {
    sto_set_t *m = &sto.made;
    (void)unused;
    cc_setprio(0, 0, STO_NICE);
    memcpy(sto.path, STORAGE_ROOT, sizeof STORAGE_ROOT);
    sto_walk(sizeof STORAGE_ROOT - 1, m1_fnv_fold(FNV_SEED, STORAGE_ROOT), STO_OTHER, 0);
    sto_sort(m->dir, m->h.ndir);
    m->h.magic = STO_MAGIC;
    if (!sto.cancel && !sto.lost && sto_space(&m->h.total_kb, &m->h.free_kb) && storage_card() == sto.on) {
        /* A walk with holes in it is shown, not kept: the next page tries again. */
        int keep = !sto.bad && storage_same(sto.on);
        if (keep) m1_card_write(CARD_DIR, STO_FILE, &m->h, sizeof m->h, m->dir, m->h.ndir * sizeof *m->dir);
        __sync_synchronize();
        /* storage_rescan has dropped the kept result meanwhile: this one is older. */
        if (keep && sto.cancel && storage_same(sto.on)) unlink(STO_FILE);
        sto.made_ok = 1;
    }
    __sync_synchronize();
    sto.fin = 1;
    return (void *)0;
}

static void sto_free(sto_set_t *s) {
    free(s->dir);
    memset(s, 0, sizeof *s);
}

static void sto_load(void) {
    unsigned n = 0;
    char *b = m1_read_file(STO_FILE, sizeof(sto_head_t) + STO_DIRS * sizeof(sto_dir_t), &n);
    sto_head_t *h = (sto_head_t *)b;
    if (b && n >= sizeof *h && h->magic == STO_MAGIC && h->ndir <= STO_DIRS &&
        n == sizeof *h + h->ndir * sizeof(sto_dir_t)) {
        sto_free(&sto.now);
        sto.now.h = *h;
        sto.now.dir = calloc(h->ndir + 1, sizeof(sto_dir_t));
        if (sto.now.dir)
            memcpy(sto.now.dir, b + sizeof *h, h->ndir * sizeof(sto_dir_t));
        else
            sto.now.h.ndir = 0;
        sto.have = 1;
    }
    free(b);
}

/* A walk is wanted: at once, and as many tries as there are. */
static void sto_ask(void) { sto.want = 1, sto.tries = 0, sto.at = time_now_ms(); }

/* A walk did not start, or could not read the card. 1: it is given up. */
static int sto_failed(void) {
    sto.want = ++sto.tries < STO_TRIES, sto.at = time_now_ms() + STO_RETRY_MS;
    sto.failed |= !sto.want;
    return !sto.want;
}

/* The thread has ended: joined, its result taken unless it was cut short. 1 when there is a new one, or none will come. */
static int sto_reap(void) {
    int ok;
    if (!sto.run || !sto.fin) return 0;
    __sync_synchronize();
    pthread_join(sto.thread, (void **)0);
    ok = sto.made_ok && !sto.cancel && sto.users;
    sto.run = 0;
    if (ok) {
        sto_free(&sto.now);
        sto.now = sto.made, sto.have = 1, sto.failed = 0;
        memset(&sto.made, 0, sizeof sto.made);
    } else {
        sto_free(&sto.made);
        if (!sto.cancel && sto.users) return sto_failed();
    }
    return ok;
}

/* 1: given up. */
static int sto_start(void) {
    if (sto.run || (int)(time_now_ms() - sto.at) < 0 || !(sto.on = storage_card())) return 0;
    sto_free(&sto.made);
    sto.fin = sto.cancel = sto.made_ok = sto.bad = sto.lost = 0;
    sto.cap = sto.files = 0;
    if (pthread_create(&sto.thread, (const void *)0, sto_main, (void *)0)) return sto_failed();
    sto.run = 1, sto.want = 0;
    return 0;
}

/* The card that is in now, or none: its kept result, and a walk when that does not fit. */
static void sto_card(void) {
    unsigned total, left, was;
    int read;
    sto.look = time_now_ms() + STO_CARD_MS;
    sto_free(&sto.now), sto.have = sto.want = sto.failed = 0;
    if (sto.run) sto.cancel = 1;
    if (!(sto.card = storage_card())) return;
    if ((read = sto_space(&total, &left))) sto_load();
    was = sto.now.h.free_kb;
    if (!read || !sto.have || sto.now.h.total_kb != total || (left > was ? left - was : was - left) > STO_SLACK_KB)
        sto_ask();
}

void storage_open(void) {
    if (sto.users++) return;
    sto_reap();
    sto_card();
}

void storage_close(void) {
    if (!sto.users || --sto.users) return;
    sto.want = 0, sto.cancel = 1;
    sto_reap();
    sto_free(&sto.now), sto.have = 0;
}

int storage_poll(void) {
    int r = sto_reap();
    if (sto.users && (int)(time_now_ms() - sto.look) >= 0) {
        sto.look = time_now_ms() + STO_CARD_MS;
        if (storage_card() != sto.card) sto_card(), r = 1;
    }
    if (sto.want && sto.users && sto_start()) r = 1;
    return r;
}

int storage_busy(void) { return sto.want || (sto.run && !sto.cancel); }
unsigned storage_seen(void) { return sto.run && !sto.cancel ? sto.files : 0; }

void storage_retry(void) {
    if (!sto.users) return;
    sto_ask();
    if (sto.run) sto.cancel = 1;
}

void storage_rescan(unsigned card) {
    if (!sto.users || !storage_same(card)) return; /* (storage_poll sees the one that is in now) */
    storage_retry();
    __sync_synchronize();
    /* The page may close before the new walk ends, and a new name leaves the free space as it is: the next page would take
     * the kept result for a good one. */
    unlink(STO_FILE);
}

void storage_halt(void) {
    int ms;
    if (!sto.run) return;
    if (sto.users) sto_ask();
    sto.cancel = 1;
    for (ms = 0; ms < STO_HALT_MS && !sto.fin; ms += 5) usleep(5000);
}

int storage_sum_get(storage_sum *s) {
    unsigned used, kinds = 0;
    int k;
    memset(s, 0, sizeof *s);
    if (!sto_space(&s->total_kb, &s->free_kb)) return 0;
    s->failed = sto.failed;
    if (!sto.have) return 1;
    s->known = 1;
    used = s->total_kb - s->free_kb;
    for (k = 0; k < STO_OTHER; ++k) kinds += s->kb[k] = sto.now.h.kb[k];
    s->kb[STO_OTHER] = used > kinds ? used - kinds : 0; /* (the file system's own room too, so that the rows add up) */
    return 1;
}

int storage_dir(const char *path, unsigned *kb, unsigned *items) {
    unsigned key = m1_fnv_fold(FNV_SEED, path), lo = 0, hi = sto.have ? sto.now.h.ndir : 0;
    const sto_dir_t *d = sto.now.dir;
    while (lo < hi) {
        unsigned mid = (lo + hi) / 2;
        if (d[mid].key < key)
            lo = mid + 1;
        else
            hi = mid;
    }
    if (!sto.have || lo >= sto.now.h.ndir || d[lo].key != key) return 0;
    *kb = d[lo].kb, *items = d[lo].items;
    return 1;
}

void storage_size(char *out, unsigned size, unsigned kb) {
    unsigned t;
    if (kb < 1024)
        pc_fmt(out, size, TR("%d KB"), kb);
    else if (kb < 100u << 10) {
        t = (kb * 10 + 512) >> 10;
        pc_fmt2(out, size, TR("%d.%d MB"), t / 10, t % 10);
    } else if (kb < 1000u << 10)
        pc_fmt(out, size, TR("%d MB"), (kb + 512) >> 10);
    else {
        t = (unsigned)(((unsigned long long)kb * 10 + (1u << 19)) >> 20);
        pc_fmt2(out, size, TR("%d.%d GB"), t / 10, t % 10);
    }
}
