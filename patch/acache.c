/* The on-card audio cache folders (patch/acache.h). */
#include "offsets.inc"
#include "stock.h"
#include "common.h"
#include "home.h"
#include "fnv.h"
#include "i18n.h"
#include "sbnet.h"
#include "acache.h"

#define AC_SLOTS 256
#define AC_SIZE_DEF 1 /* 1 GB */
#define AC_NAME (AC_STEM + 8) /* a song's whole file name */
/* The card is asked who it is this often: a list asks for every row, and nobody swaps a card faster. */
#define AC_LOOK_MS 1000

typedef struct {
    char name[AC_NAME];
    unsigned kb, mtime;
} ac_ent_t;

static void ac_lock(acache_t *c) {
    while (__sync_lock_test_and_set(&c->lock, 1)) {
    }
}
static void ac_unlock(acache_t *c) { __sync_lock_release(&c->lock); }

int ac_song(const char *name) {
    static const char *const ext[] = {"flac", "m4a",  "mp3", "ogg", "opus", "oga", "wav", "aac",
                                      "aif",  "aiff", "ape", "wma", "wv",   "dsf", "dff", "mp4"};
    const char *dot = strrchr(name, '.');
    char low[8];
    unsigned i;
    if (name[0] == '.' || !dot || dot - name >= AC_STEM) return 0;
    for (i = 0; dot[1 + i] && i < sizeof low - 1; ++i) {
        char ch = dot[1 + i];
        low[i] = ch >= 'A' && ch <= 'Z' ? (char)(ch + 32) : ch;
    }
    if (dot[1 + i]) return 0;
    low[i] = 0;
    for (i = 0; i < sizeof ext / sizeof ext[0]; ++i)
        if (!strcmp(low, ext[i])) return 1;
    return 0;
}

static unsigned ac_stem_hash(const char *stem) { return stem && stem[0] ? m1_fnv(FNV_SEED, stem) | 1u : 0; }

static unsigned ac_name_hash(const char *name) {
    char stem[AC_STEM];
    unsigned cut;
    if (!ac_song(name)) return 0;
    cut = (unsigned)(strrchr(name, '.') - name);
    memcpy(stem, name, cut);
    stem[cut] = 0;
    return ac_stem_hash(stem);
}

/* No limit of its own: the size setting and the card's folder are. A song left out could not be played offline. */
static void ac_add_locked(acache_t *c, unsigned h) {
    int i, empty = -1;
    if (!h) return;
    for (i = 0; i < c->n; ++i) {
        if (c->set[i] == h) return;
        if (!c->set[i] && empty < 0) empty = i;
    }
    if (empty >= 0) {
        c->set[empty] = h;
        return;
    }
    if (c->n >= c->cap) {
        int ncap = c->cap ? c->cap * 2 : AC_SLOTS;
        unsigned *nv;
        nv = (unsigned *)calloc((unsigned)ncap, sizeof *nv);
        if (!nv) return;
        if (c->set && c->n > 0) memcpy(nv, c->set, (unsigned)c->n * sizeof *nv);
        free(c->set);
        c->set = nv;
        c->cap = ncap;
    }
    c->set[c->n++] = h;
}

static void ac_add_hash(acache_t *c, unsigned h) {
    ac_lock(c);
    ac_add_locked(c, h);
    ac_unlock(c);
}

static void ac_del_hash(acache_t *c, unsigned h) {
    int i;
    if (!h) return;
    ac_lock(c);
    for (i = 0; i < c->n; ++i)
        if (c->set[i] == h) c->set[i] = 0;
    ac_unlock(c);
}

void ac_add(acache_t *c, const char *stem) { ac_add_hash(c, ac_stem_hash(stem)); }

void ac_del(acache_t *c, const char *stem) { ac_del_hash(c, ac_stem_hash(stem)); }

void ac_forget(acache_t *c) {
    ac_lock(c);
    c->n = c->ready = 0;
    ac_unlock(c);
}

static int ac_errno_absent(void) {
    int e = *__errno_location();
    return e == 2 /* ENOENT */ || e == 20 /* ENOTDIR */;
}

void ac_scan(acache_t *c) {
    void *d;
    char *ent;
    unsigned id[3], now = (unsigned)time_now_ms();
    int on;
    if (c->ready && now - c->looked < AC_LOOK_MS) return;
    on = m1_card_id(id);
    c->looked = now;
    if (c->ready && (!on || id[0] != c->card[0] || id[1] != c->card[1] || id[2] != c->card[2])) ac_forget(c);
    if (c->ready || !on) return;
    memcpy(c->card, id, sizeof id);
    c->ready = 1;
    d = opendir(c->dir);
    if (!d) {
        if (!ac_errno_absent()) c->ready = 0; /* the card may read again later */
        return;
    }
    for (*__errno_location() = 0; (ent = readdir(d)) != (char *)0; *__errno_location() = 0)
        ac_add_hash(c, ac_name_hash(ent + 11));
    if (*__errno_location()) c->ready = 0;
    closedir(d);
}

int ac_has(acache_t *c, const char *stem) {
    unsigned h = ac_stem_hash(stem);
    int i, hit = 0;
    if (!h) return 0;
    ac_lock(c);
    for (i = 0; i < c->n; ++i)
        if (c->set[i] == h) {
            hit = 1;
            break;
        }
    ac_unlock(c);
    return hit;
}

static unsigned ac_stat_size_mtime(const char *path, unsigned *mtime_out) {
    unsigned st[40], sz = 0;
    if (mtime_out) *mtime_out = 0;
    memset(st, 0, sizeof st);
    if (__xstat(3, path, st) == 0) {
        sz = st[0x30 / 4];
        if (mtime_out) *mtime_out = st[0x40 / 4];
    }
    if (!sz) {
        int fd = open(path, O_RDONLY, 0);
        if (fd >= 0) {
            long fsz = lseek(fd, 0, 2);
            close(fd);
            if (fsz > 0) sz = (unsigned)fsz;
        }
    }
    return sz;
}

int ac_stats(acache_t *c, unsigned *kb_out, int *count_out) {
    void *d;
    char *ent, full[256];
    unsigned kb = 0;
    int cnt = 0, ok;
    if (kb_out) *kb_out = 0;
    if (count_out) *count_out = 0;
    if (!m1_card_mounted()) return 1;
    d = opendir(c->dir);
    if (!d) return ac_errno_absent();
    for (*__errno_location() = 0; (ent = readdir(d)) != (char *)0; *__errno_location() = 0) {
        const char *name = ent + 11;
        unsigned sz;
        if (!ac_song(name)) continue;
        snprintf(full, sizeof full, "%s/%s", c->dir, name);
        sz = ac_stat_size_mtime(full, (unsigned *)0);
        if (sz) kb += (sz + 1023u) / 1024u, ++cnt;
    }
    ok = !*__errno_location();
    closedir(d);
    if (kb_out) *kb_out = kb;
    if (count_out) *count_out = cnt;
    return ok;
}

/* A cached file goes: 1 it is gone, 0 the card kept it, and then it still counts as cached. */
static int ac_unlink(acache_t *c, const char *name) {
    char full[256];
    snprintf(full, sizeof full, "%s/%s", c->dir, name);
    return unlink(full) == 0 || ac_errno_absent();
}

static void ac_changed(acache_t *c) {
    if (c->changed) c->changed();
}

int ac_clear(acache_t *c) {
    void *d;
    char *ent;
    int ok = 1;
    if (!m1_card_mounted()) return 0;
    d = opendir(c->dir);
    if (!d) return ac_errno_absent();
    for (*__errno_location() = 0; (ent = readdir(d)) != (char *)0; *__errno_location() = 0) {
        const char *name = ent + 11;
        if (name[0] == '.' && (!name[1] || (name[1] == '.' && !name[2]))) continue;
        if (!ac_unlink(c, name)) {
            ok = 0;
            continue;
        }
        ac_del_hash(c, ac_name_hash(name));
    }
    if (*__errno_location()) ok = 0;
    closedir(d);
    ac_changed(c);
    return ok;
}

/* The mutex is held from the choice of a file until it is gone, so that a song is noted either before the choice or
 * after. */
void ac_keep(acache_t *c, int ahead, const char *stem) {
    pthread_mutex_lock(c->keep_mutex);
    if (!ahead) c->keep[1][0] = 0;
    snprintf(c->keep[ahead], sizeof c->keep[ahead], "%s", stem);
    pthread_mutex_unlock(c->keep_mutex);
}

static int ac_kept(acache_t *c, const char *name) {
    int i;
    for (i = 0; i < 2; ++i) {
        unsigned n = (unsigned)strlen(c->keep[i]);
        if (n && sbn_prefix(name, c->keep[i]) && (name[n] == '_' || name[n] == '.')) return 1;
    }
    return 0;
}

int ac_take(acache_t *c, const char *name, const char *src, const char *dst) {
    int moved = 0;
    pthread_mutex_lock(c->keep_mutex);
    if (!ac_kept(c, name)) moved = rename(src, dst) == 0;
    pthread_mutex_unlock(c->keep_mutex);
    return moved;
}

/* 1: a file went. */
static int ac_prune_locked(acache_t *c) {
    void *d;
    char *ent, full[256];
    ac_ent_t *v;
    int n = 0, cap = AC_SLOTS, i, went = 0;
    unsigned total_kb = 0;
    if (!m1_card_mounted()) return 0;
    v = (ac_ent_t *)calloc((unsigned)cap, sizeof *v);
    if (!v) return 0;
    d = opendir(c->dir);
    if (d) {
        while ((ent = readdir(d)) != (char *)0) {
            const char *name = ent + 11;
            unsigned sz, mt = 0;
            if (!ac_song(name)) continue;
            snprintf(full, sizeof full, "%s/%s", c->dir, name);
            sz = ac_stat_size_mtime(full, &mt);
            if (!sz) continue;
            if (n >= cap) {
                int ncap = cap * 2;
                ac_ent_t *nv = (ac_ent_t *)calloc((unsigned)ncap, sizeof *nv);
                if (!nv) break;
                memcpy(nv, v, (unsigned)n * sizeof *nv);
                free(v);
                v = nv;
                cap = ncap;
            }
            snprintf(v[n].name, sizeof v[n].name, "%s", name);
            v[n].kb = (sz + 1023u) / 1024u;
            v[n].mtime = mt;
            total_kb += v[n].kb;
            ++n;
        }
        closedir(d);
    }
    while (total_kb > (unsigned)ac_mb(ac_size_get(c)) * 1024u) {
        int pick = -1, gone = 0;
        pthread_mutex_lock(c->keep_mutex);
        for (i = 0; i < n; ++i)
            if (v[i].name[0] && (pick < 0 || v[i].mtime < v[pick].mtime) && !ac_kept(c, v[i].name)) pick = i;
        if (pick >= 0) gone = ac_unlink(c, v[pick].name);
        pthread_mutex_unlock(c->keep_mutex);
        if (pick < 0) break;
        if (gone) {
            ac_del_hash(c, ac_name_hash(v[pick].name));
            total_kb = total_kb > v[pick].kb ? total_kb - v[pick].kb : 0;
            went = 1;
        }
        v[pick].name[0] = 0;
    }
    free(v);
    return went;
}

/* The source's worker and ac_prune_main: one at a time, or each would delete for the files the other has counted too. */
static int ac_prune_run(acache_t *c) {
    int went;
    pthread_mutex_lock(c->prune_mutex);
    went = ac_prune_locked(c);
    pthread_mutex_unlock(c->prune_mutex);
    return went;
}

void ac_prune(acache_t *c) {
    if (ac_prune_run(c)) ac_changed(c);
}

int ac_mb(int i) { return i >= 0 && i < AC_SIZES ? 512 << i : 512 << AC_SIZE_DEF; }

int ac_size_get(acache_t *c) {
    if (!c->size) {
        int v = set_read(c->size_file, '0' + AC_SIZE_DEF) - '0';
        /* (a size chosen since the file was read stays) */
        (void)__sync_bool_compare_and_swap(&c->size, 0, (v >= 0 && v < AC_SIZES ? v : AC_SIZE_DEF) + 1);
    }
    return c->size - 1;
}

int ac_pruning(acache_t *c) { return c->pruning; }

static void *ac_prune_main(void *arg) {
    acache_t *c = (acache_t *)arg;
    int seq;
    do { /* a size chosen after the last file went, but before pruning was 0, has no thread of its own */
        seq = c->prune_seq;
        (void)ac_prune_run(c);
        ac_changed(c);
        __sync_synchronize();
        c->pruning = 0;
        __sync_synchronize();
    } while (seq != c->prune_seq && __sync_bool_compare_and_swap(&c->pruning, 0, 1));
    return (void *)0;
}

int ac_size_set(acache_t *c, int i) {
    int was = ac_size_get(c);
    unsigned long th = 0;
    if (i < 0 || i >= AC_SIZES) return -1;
    if (i == was) return 0;
    if (home_set_digit(c->size_file, i, AC_SIZES - 1) < 0) return -1;
    c->size = i + 1;
    ++c->prune_seq;
    if (i > was || !__sync_bool_compare_and_swap(&c->pruning, 0, 1)) return 0; /* (ac_prune_main) */
    if (pthread_create(&th, (const void *)0, ac_prune_main, c))
        c->pruning = 0; /* the next cached song does it */
    else
        pthread_detach(th);
    return 0;
}

const char *ac_size_text(int i, char out[AC_SIZE_TEXT]) {
    int mb = ac_mb(i);
    m1_fmt(out, AC_SIZE_TEXT, TR(mb < 1024 ? "%d MB" : "%d GB"), mb < 1024 ? mb : mb / 1024);
    return out;
}

void ac_use_text(char *out, unsigned cap, unsigned kb, int count) {
    unsigned mb = (kb + 512u) / 1024u;
    char sz[24], tr[48];
    snprintf(sz, sizeof sz, TR("%d MB"), !count ? 0 : mb ? (int)mb : 1);
    if (!count) {
        snprintf(out, cap, "%s", sz);
        return;
    }
    m1_fmt(tr, sizeof tr, TR(count == 1 ? "%d track" : "%d tracks"), count);
    snprintf(out, cap, "%s · %s", sz, tr);
}
