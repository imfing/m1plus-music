/* Export: downloads copied to TDX_ROOT/<album artist>/<album>/<nn> <title>.<ext>, tagged (patch/tdtag.c), and added to
 * the local library. The downloads stay. Local work only, on a thread of its own: TIDAL's worker goes on serving pages
 * and playback meanwhile. */
#include "offsets.inc"
#include "stock.h"
#include "common.h"
#include "covercache.h"
#include "fnv.h"
#include "home.h"
#include "i18n.h"
#include "m1job.h"
#include "netfile.h"
#include "pccover.h"
#include "sbapi.h"
#include "sbnet.h"
#include "tdapi.h"
#include "tdtag.h"
#include "tdexport.h"

/* A line per exported file, the newest last: "<download's file>\t<album id>\t<bytes>\t<FNV-1a of the bytes, hex>\t<1: with
 * its cover, or it can have none>\t<1: named>\t<path under TDX_ROOT>". It tells which download a file came from, so that another edition of an
 * album gets a folder of its own, a later track goes to its album's folder, and a track downloaded again in another
 * quality replaces its file. A line is written before the file gets its name, so that a power loss leaves no file without
 * one, and once more after (named): a line that was never named counts only when the file has its very bytes.
 * A file is written over or removed only when its bytes are those of its line: any other is the user's. */
#define TDX_IDX CARD_DIR "/tidal/exported.idx"
/* Written here, then renamed into TDX_ROOT: a file there beside a song may be the user's, whatever its name. */
#define TDX_NEW CARD_DIR "/tidal/export.part"
/* The folder the library has yet to read, written before the folder changes: after a power loss, or when the card was
 * pulled out, the next export has it read. */
#define TDX_SCAN CARD_DIR "/tidal/export.scan"
#define TDX_IDX_MAX (4u * 1024u * 1024u)
#define TDX_PART 60 /* bytes of a folder's or a title's name */
#define TDX_REL 256
#define TDX_PATH 320
#define TDX_BUF 65536u
#define TDX_SYNC \
    (2u * 1024u * 1024u) /* written between two syncs: a longer write-back would hold up the song playing */
#define TDX_LRC_MAX 65536u
#define TDX_COVER_MAX (1024u * 1024u)
#define TDX_TICK_MS 1000
#define TDX_TRIES 9

enum { TDX_OK = 0, TDX_CARD, TDX_FULL, TDX_MEM };

typedef struct {
    char *src, *album, *path; /* in one allocation, src's */
    unsigned size, hash;
    int pic, named;
} tdx_ent_t;

typedef struct {
    m1_run_t run; /* first: m1_task_start hands it to tdx_main */
    td_tracks_t list;
    tdx_ent_t *ent;
    int n, cap;
    unsigned char *buf;
    unsigned hash; /* of what tdx_copy has written so far */
    char scan[TDX_PATH]; /* the folder the library has not read yet */
} tdx_job_t;

static struct {
    m1_task_t task;
    m1_tid_t id;
    volatile int done, total, made, failed, gone;
    unsigned timer;
    int seen; /* the page has shown how it ended */
} tdx __attribute__((section(".scratch")));

static struct {
    m1_task_t task;
    m1_tid_t id;
    volatile int todo, have;
} tdx_look __attribute__((section(".scratch")));

/* ---- exported.idx ---- */

static int tdx_note(tdx_job_t *j, const tdx_ent_t *in) {
    unsigned sn = (unsigned)strlen(in->src) + 1u, an = (unsigned)strlen(in->album) + 1u,
             pn = (unsigned)strlen(in->path) + 1u;
    tdx_ent_t *e;
    if (j->n >= j->cap) {
        int cap = j->cap ? j->cap * 2 : 64;
        tdx_ent_t *v = (tdx_ent_t *)calloc((unsigned)cap, sizeof *v);
        if (!v) return 0;
        if (j->n) memcpy(v, j->ent, (unsigned)j->n * sizeof *v);
        free(j->ent);
        j->ent = v, j->cap = cap;
    }
    e = &j->ent[j->n];
    *e = *in;
    e->src = (char *)calloc(sn + an + pn, 1);
    if (!e->src) return 0;
    e->album = e->src + sn, e->path = e->album + an;
    memcpy(e->src, in->src, sn), memcpy(e->album, in->album, an), memcpy(e->path, in->path, pn);
    ++j->n;
    return 1;
}

/* A path of the file is only followed when it stays under TDX_ROOT. */
static int tdx_rel_ok(const char *p) {
    unsigned i, n = (unsigned)strlen(p);
    if (!n || n >= TDX_REL) return 0;
    for (i = 0; i < n; ++i)
        if ((!i || p[i - 1] == '/') && (p[i] == '.' || p[i] == '/')) return 0;
    return p[n - 1] != '/';
}

static unsigned tdx_num(const char *p, unsigned base) {
    unsigned v = 0, d;
    for (; (d = *p >= 'a' ? (unsigned)(*p - 'a') + 10u : (unsigned)(*p - '0')) < base; ++p) v = v * base + d;
    return v;
}

static int tdx_line(tdx_job_t *j, char *p) {
    char *f[7];
    tdx_ent_t e;
    int k;
    for (f[0] = p, k = 1; k < 7; ++k) {
        if (!(f[k] = strchr(f[k - 1], '\t'))) return 1;
        *f[k]++ = 0;
    }
    e.src = f[0], e.album = f[1], e.path = f[6];
    e.size = tdx_num(f[2], 10u), e.hash = tdx_num(f[3], 16u);
    e.pic = f[4][0] == '1', e.named = f[5][0] == '1';
    return !tdx_rel_ok(e.path) || tdx_note(j, &e);
}

/* A file to read, or -1; *none: because there is none. */
static int tdx_open(const char *path, int *none) {
    int fd = open(path, O_RDONLY, 0), e = fd < 0 ? *__errno_location() : 0;
    *none = e == 2 /* ENOENT */ || e == 20 /* ENOTDIR */;
    return fd;
}

static int tdx_load(tdx_job_t *j) {
    int none, fd = tdx_open(TDX_IDX, &none), ok = 1;
    long size;
    char *text, *p, *nl;
    if (fd < 0) return none;
    size = lseek(fd, 0, 2);
    if (size <= 0 || (unsigned long)size > TDX_IDX_MAX) {
        close(fd);
        return size == 0;
    }
    text = (char *)calloc((unsigned)size + 1u, 1);
    if (!text || lseek(fd, 0, 0) != 0 || read(fd, text, (unsigned)size) != size) ok = 0;
    close(fd);
    if (ok) {
        for (p = text; (nl = strchr(p, '\n')) != 0;) p = nl + 1;
        /* A power loss cut the last line off: it goes now, or the next line would be joined to it. */
        if (p != text + size) ok = m1_save_as(TDX_IDX, TDX_IDX ".tmp", 0644, text, (unsigned)(p - text));
    }
    for (p = text; ok && (nl = strchr(p, '\n')) != 0; p = nl + 1) {
        *nl = 0;
        ok = tdx_line(j, p);
    }
    free(text);
    return ok;
}

static int tdx_append(tdx_job_t *j, const tdx_ent_t *e) {
    char line[TDX_REL + 128];
    int n = snprintf(line, sizeof line, "%s\t%s\t%u\t%08x\t%d\t%d\t%s\n", e->src, e->album, e->size, e->hash, e->pic,
                     e->named, e->path),
        fd, ok;
    if (n <= 0 || n >= (int)sizeof line) return 0;
    fd = open(TDX_IDX, O_WRONLY | O_APPEND | O_CREAT, 0644);
    if (fd < 0) return 0;
    ok = m1_write_all(fd, line, (unsigned)n) && fsync(fd) == 0;
    close(fd);
    return ok && tdx_note(j, e);
}

/* "<id>_q<quality>.<ext>": the same track, in any quality. */
static int tdx_same_track(const char *a, const char *b) {
    while (*a && *a == *b && *a != '_') ++a, ++b;
    return *a == '_' && *b == '_';
}

/* No file has the name: 1, 0 one has (an empty one may be an upload that has just begun), -1 the card does not tell. */
static int tdx_vacant(const char *path) {
    int none, fd = tdx_open(path, &none);
    if (fd < 0) return none ? 1 : -1;
    close(fd);
    return 0;
}

/* The bytes of a file: 0 there is none (or an empty one), -1 the card does not tell. */
static long tdx_size(const char *path) {
    int none, fd = tdx_open(path, &none);
    long size;
    if (fd < 0) return none ? 0 : -1;
    size = lseek(fd, 0, 2);
    close(fd);
    return size;
}

/* What changes when a file is written or replaced: st_ino (the card's times are two seconds apart), st_size, st_mtime and
 * its nanoseconds. 0 when the card does not tell. */
static int tdx_state(const char *path, unsigned *st) {
    unsigned x[40];
    if (__xstat(3, path, x) != 0) return 0;
    st[0] = x[0x10 / 4], st[1] = x[0x30 / 4], st[2] = x[0x40 / 4], st[3] = x[0x44 / 4];
    return 1;
}

/* Whether the file is still the one of st: 1, 0 it is another or was written to, -1 the card does not tell. */
static int tdx_still(const char *path, const unsigned *st) {
    unsigned now[4];
    if (!tdx_state(path, now)) return -1;
    return now[0] == st[0] && now[1] == st[1] && now[2] == st[2] && now[3] == st[3];
}

/* Whether the file has the bytes its line tells: 1, 0 it has others, -1 it cannot be read (or the export was stopped).
 * This takes seconds: a file written meanwhile (Wi-Fi Transfer) has others. st: its state then, 4 words for tdx_still. */
static int tdx_same(tdx_job_t *j, const char *path, const tdx_ent_t *e, unsigned *st) {
    unsigned h = FNV_SEED, left = e->size;
    int fd, got;
    long size;
    if (!tdx_state(path, st) || (fd = open(path, O_RDONLY, 0)) < 0) return -1;
    size = lseek(fd, 0, 2);
    if (size != (long)e->size || lseek(fd, 0, 0) != 0) {
        close(fd);
        return size < 0 || size == (long)e->size ? -1 : 0;
    }
    while (left && !m1_ctok_cancelled(&j->run.cancel)) {
        got = read(fd, j->buf, left < TDX_BUF ? left : TDX_BUF);
        if (got <= 0) break;
        h = m1_fnv_bytes(h, j->buf, (unsigned)got);
        left -= (unsigned)got;
    }
    close(fd);
    if (left) return -1;
    return h == e->hash ? tdx_still(path, st) : 0;
}

/* The newest line of the track, in any quality, whose file is on the card: 1 and the file as path; 0 none; -1 the card
 * does not tell. The file may have been changed since: tdx_same. */
static int tdx_find(tdx_job_t *j, const char *src, tdx_ent_t *e, char *path) {
    unsigned st[4];
    int i, r;
    for (i = j->n - 1; i >= 0; --i) {
        const tdx_ent_t *o = &j->ent[i];
        long have;
        if (!tdx_same_track(o->src, src)) continue;
        snprintf(path, TDX_PATH, "%s/%s", TDX_ROOT, o->path);
        have = tdx_size(path);
        r = have <= 0 ? (int)have : o->named ? 1 : tdx_same(j, path, o, st);
        if (r < 0) return -1;
        if (r) {
            *e = *o;
            return 1;
        }
    }
    path[0] = 0;
    return 0;
}

/* ---- names ---- */

/* The album's artist: as TIDAL's lists have it, else who most of the album's downloads are by. */
static const char *tdx_artist(const tdx_job_t *j, const td_track_t *t, char *buf, unsigned cap) {
    const char *most = t->artist;
    int i, pass, votes = 0;
    if (t->album_id[0] && tda_album_artist(t->album_id, buf, cap)) return buf;
    for (pass = 0; pass < 2; ++pass) { /* who can have more than half, then whether they do */
        votes = 0;
        for (i = 0; i < j->list.n; ++i) {
            const td_track_t *o = &j->list.v[i];
            if (strcmp(o->album_id, t->album_id) || strcmp(o->album, t->album)) continue;
            if (!pass && !votes) most = o->artist;
            votes += strcmp(o->artist, most) ? -1 : 1;
        }
    }
    return votes > 0 ? most : "Various Artists";
}

static int tdx_discs(const tdx_job_t *j, const td_track_t *t) {
    int i;
    if (t->disc > 1) return 1;
    for (i = 0; i < j->list.n; ++i)
        if (j->list.v[i].disc > 1 && t->album_id[0] && !strcmp(j->list.v[i].album_id, t->album_id)) return 1;
    return 0;
}

static unsigned tdx_dir_n(const char *path) {
    const char *cut = strrchr(path, '/');
    return cut ? (unsigned)(cut - path) : 0;
}

/* The album's folder, under TDX_ROOT: the one its other tracks are in, or a new one no other album has. */
static int tdx_dir(const tdx_job_t *j, const td_track_t *t, const char *artist, char *out, unsigned cap) {
    char ar[TDX_PART + 16], al[TDX_PART + 16];
    int i, v;
    for (i = j->n - 1; i >= 0 && t->album_id[0]; --i)
        if (!strcmp(j->ent[i].album, t->album_id)) {
            unsigned n = tdx_dir_n(j->ent[i].path);
            if (!n || n >= cap) break;
            memcpy(out, j->ent[i].path, n);
            out[n] = 0;
            return 1;
        }
    sbd_clean(ar, artist, TDX_PART, "Unknown Artist");
    sbd_clean(al, t->album, TDX_PART, "Unknown Album");
    for (v = 1; v <= TDX_TRIES; ++v) {
        unsigned n = (unsigned)snprintf(out, cap, v > 1 ? "%s/%s (%d)" : "%s/%s", ar, al, v);
        if (n >= cap) return 0;
        for (i = 0; i < j->n; ++i) {
            const char *p = j->ent[i].path;
            char dir[TDX_REL];
            if (tdx_dir_n(p) != n || !strcmp(j->ent[i].album, t->album_id)) continue;
            memcpy(dir, p, n);
            dir[n] = 0;
            if (!strcasecmp(dir, out)) break; /* (the card does not tell the cases apart) */
        }
        if (i == j->n) return 1;
    }
    return 0;
}

/* The track's file, under TDX_ROOT: a name no other track has, nor a file on the card but old, the track's own. */
static int tdx_name(const tdx_job_t *j, const td_track_t *t, const char *src, const char *artist, const char *old,
                    char *out) {
    char dir[TDX_REL], title[TDX_PART + 16], num[16] = "", path[TDX_PATH];
    const char *ext = strrchr(src, '.');
    int i, v;
    if (!ext || !tdx_dir(j, t, artist, dir, sizeof dir)) return 0;
    sbd_clean(title, t->title, TDX_PART, "Track");
    if (t->track && tdx_discs(j, t))
        snprintf(num, sizeof num, "%d-%02d ", t->disc ? (int)t->disc : 1, (int)t->track);
    else if (t->track)
        snprintf(num, sizeof num, "%02d ", (int)t->track);
    for (v = 1; v <= TDX_TRIES; ++v) {
        char var[8] = "";
        if (v > 1) snprintf(var, sizeof var, " (%d)", v);
        if (snprintf(out, TDX_REL, "%s/%s%s%s%s", dir, num, title, var, ext) >= TDX_REL) return 0;
        for (i = 0; i < j->n; ++i)
            if (!strcasecmp(j->ent[i].path, out) && !tdx_same_track(j->ent[i].src, src)) break;
        if (i < j->n) continue;
        snprintf(path, sizeof path, "%s/%s", TDX_ROOT, out);
        if (!strcasecmp(path, old) || tdx_vacant(path) == 1) return 1;
    }
    return 0;
}

static void tdx_mkdirs(char *path) {
    unsigned i;
    mkdir(TDX_ROOT, 0775);
    for (i = sizeof TDX_ROOT; path[i]; ++i)
        if (path[i] == '/') {
            path[i] = 0;
            mkdir(path, 0775);
            path[i] = '/';
        }
}

/* ---- copying ---- */

/* n bytes of in, from its position, to out. 1 done, 0 cancelled, -1 failed. */
static int tdx_copy(tdx_job_t *j, int in, int out, unsigned n, unsigned *unsynced) {
    while (n) {
        unsigned want = n < TDX_BUF ? n : TDX_BUF;
        int got;
        if (m1_ctok_cancelled(&j->run.cancel)) return 0;
        got = read(in, j->buf, want);
        if (got <= 0 || !m1_write_all(out, j->buf, (unsigned)got)) return -1;
        j->hash = m1_fnv_bytes(j->hash, j->buf, (unsigned)got);
        n -= (unsigned)got;
        if ((*unsynced += (unsigned)got) >= TDX_SYNC) {
            if (fsync(out) != 0) return -1;
            *unsynced = 0;
            usleep(1000);
        }
    }
    return 1;
}

static unsigned char *tdx_slurp(const char *path, unsigned max, unsigned *n) {
    int fd = open(path, O_RDONLY, 0);
    long size = fd >= 0 ? lseek(fd, 0, 2) : 0;
    unsigned char *p = (unsigned char *)0;
    *n = 0;
    if (size > 0 && (unsigned long)size <= max && (p = (unsigned char *)calloc((unsigned)size, 1)) != 0) {
        if (lseek(fd, 0, 0) == 0 && read(fd, p, (unsigned)size) == size)
            *n = (unsigned)size;
        else
            free(p), p = (unsigned char *)0;
    }
    if (fd >= 0) close(fd);
    return p;
}

/* The song's cover, a JPEG of *n bytes, or NULL: there is none, or (*bad) it cannot be read. */
static unsigned char *tdx_cover(const td_track_t *t, unsigned *n, int *bad) {
    char path[160];
    unsigned char *p;
    *n = 0, *bad = 0;
    if (!t->cover[0]) return (unsigned char *)0;
    tda_cover_file(t->cover, path, sizeof path);
    if (!tdx_size(path)) return (unsigned char *)0;
    p = tdx_slurp(path, TDX_COVER_MAX, n);
    *bad = !p;
    return p;
}

/* The tagged copy of src as TDX_NEW, and its line but for the name: 1 done, 0 cancelled, -1 failed. */
static int tdx_write(tdx_job_t *j, const td_track_t *t, const char *artist, const char *src, unsigned size,
                     const unsigned char *pic, unsigned pic_n, tdx_ent_t *e) {
    tdt_tags_t tags = {t->title, t->artist, t->album, artist, t->track, t->disc, t->year, pic, pic_n, TD_COVER_PX};
    tdt_plan_t plan;
    unsigned unsynced = 0, len = (unsigned)strlen(src);
    int in = open(src, O_RDONLY, 0), out = -1, r = -1, plain;
    if (in < 0) return -1;
    r = tdt_plan(in, size, len > 4u && !strcmp(src + len - 4u, ".m4a"), &tags, &plan);
    plain = !r;
    if (r >= 0 && plan.from <= size && (out = open(TDX_NEW, O_WRONLY | O_CREAT | O_TRUNC, 0644)) >= 0) {
        j->hash = FNV_SEED;
        r = lseek(in, 0, 0) == 0 ? tdx_copy(j, in, out, plan.cut, &unsynced) : -1;
        if (r == 1 && plan.blob_n) {
            j->hash = m1_fnv_bytes(j->hash, plan.blob, plan.blob_n);
            if (!m1_write_all(out, plan.blob, plan.blob_n)) r = -1;
        }
        if (r == 1)
            r = lseek(in, (long)plan.from, 0) == (long)plan.from ? tdx_copy(j, in, out, size - plan.from, &unsynced)
                                                                 : -1;
        if (r == 1 && fsync(out) != 0) r = -1;
        if (close(out) != 0 && r == 1) r = -1;
        if (r != 1) unlink(TDX_NEW);
    } else
        r = -1;
    e->src = strrchr(src, '/') + 1, e->album = (char *)t->album_id;
    e->size = plan.cut + plan.blob_n + (size - plan.from), e->hash = j->hash, e->pic = plain || pic_n;
    free(plan.blob);
    close(in);
    return r;
}

/* Stock's library reads a folder once, when its album is done. */
static void tdx_scan(tdx_job_t *j) {
    if (j->scan[0] && m1_card_mounted()) {
        scanSpecFolder(j->scan, 0);
        unlink(TDX_SCAN);
    }
    j->scan[0] = 0;
}

/* The folder of path is about to change. 0 when that cannot be noted on the card: then it must not. */
static int tdx_scan_later(tdx_job_t *j, const char *path) {
    char dir[TDX_PATH];
    unsigned n = tdx_dir_n(path);
    memcpy(dir, path, n);
    dir[n] = 0;
    if (!strcmp(dir, j->scan)) return 1;
    tdx_scan(j);
    if (!m1_save_as(TDX_SCAN, TDX_SCAN ".tmp", 0644, dir, n) || !m1_sync_dir(CARD_DIR "/tidal")) return 0;
    memcpy(j->scan, dir, n + 1u);
    return 1;
}

/* The folder an export before left unread is read with this one's. 0 when the card does not tell. */
static int tdx_scan_left(tdx_job_t *j) {
    long size = tdx_size(TDX_SCAN);
    unsigned char *p;
    unsigned n;
    if (size <= 0 || size >= TDX_PATH) return size >= 0;
    if (!(p = tdx_slurp(TDX_SCAN, TDX_PATH - 1, &n))) return 0;
    memcpy(j->scan, p, n);
    j->scan[n] = 0;
    free(p);
    if (!sbn_prefix(j->scan, TDX_ROOT "/") || !tdx_rel_ok(j->scan + sizeof TDX_ROOT) || tdx_vacant(j->scan) == 1)
        j->scan[0] = 0;
    return 1;
}

/* TDX_NEW gets its name, path, and its line e: 1 done, 0 not this track, -1 the card failed. The copy took a while, and the user
 * may write to the card meanwhile (Wi-Fi Transfer): what has the name is looked at last, just before it goes. old: the
 * track's file until now, of the line was. */
static int tdx_publish(tdx_job_t *j, const td_track_t *t, const char *artist, const tdx_ent_t *was, char *old,
                       tdx_ent_t *e, char *path) {
    char rel[TDX_REL], dir[TDX_PATH];
    unsigned st[4];
    int i, n, ours, r = 0;
    e->path = rel;
    for (i = 0; i < TDX_TRIES; ++i) {
        if (!tdx_name(j, t, e->src, artist, old, rel)) break;
        snprintf(path, TDX_PATH, "%s/%s", TDX_ROOT, rel);
        tdx_mkdirs(path);
        e->named = 0;
        if (!tdx_scan_later(j, path) || !tdx_append(j, e)) {
            r = -1;
            break;
        }
        ours = tdx_vacant(path);
        if (!ours && !strcasecmp(path, old)) {
            ours = tdx_same(j, path, was, st);
            if (!ours) old[0] = 0; /* the user's now */
        }
        if (!ours) continue; /* another name */
        if (ours == 1) r = rename(TDX_NEW, path) == 0 ? 1 : -1;
        break;
    }
    if (r != 1) {
        unlink(TDX_NEW);
        return r;
    }
    memcpy(dir, path, (unsigned)(n = (int)tdx_dir_n(path)));
    dir[n] = 0;
    e->named = 1;
    /* Only once the name is on the card for good. Without this line the next export compares the bytes. */
    if (m1_sync_dir(dir)) (void)tdx_append(j, e);
    return 1;
}

/* The lyrics' file, and its name beside the song, as the player and others look for it: 1 it is to be added, 0 there is
 * none or a file has the name, -1 the card does not tell. */
static int tdx_lyrics_due(const char *id, const char *path, char from[160], char to[TDX_PATH + 8]) {
    tda_lyrics_file(id, from, 160);
    if (!tdx_size(from)) return 0;
    snprintf(to, TDX_PATH + 8, "%s", path);
    memcpy(strrchr(to, '.'), ".lrc", 5); /* (tdx_name gave the path an extension) */
    return tdx_vacant(to);
}

/* 1 added now, 0 nothing to add, -1 failed. */
static int tdx_lyrics(const char *id, const char *path) {
    char from[160], to[TDX_PATH + 8];
    unsigned char *text;
    unsigned n;
    int r = tdx_lyrics_due(id, path, from, to);
    if (r != 1) return r;
    if (!(text = tdx_slurp(from, TDX_LRC_MAX, &n))) return -1;
    r = m1_save_as(TDX_NEW, TDX_NEW ".tmp", 0644, (const char *)text, n) ? tdx_vacant(to) : -1;
    free(text);
    if (r == 1 && rename(TDX_NEW, to) != 0) r = -1;
    if (r != 1) unlink(TDX_NEW);
    return r;
}

/* The track's files of before go once it has path, of the line is: another format has another name. One the user changed
 * stays, and all do when path is no longer our file: they may be the only copy. An export that could not remove one tells
 * so, and the next tries again. 0 when a file is left that should not be. */
static int tdx_clean(tdx_job_t *j, const char *src, const char *path, const tdx_ent_t *is) {
    unsigned st[4], mine[4];
    int i, r, ours = 0, ok = 1;
    for (i = 0; i < j->n; ++i) {
        const tdx_ent_t *o = &j->ent[i];
        char at[TDX_PATH];
        long have;
        if (!tdx_same_track(o->src, src)) continue;
        snprintf(at, sizeof at, "%s/%s", TDX_ROOT, o->path);
        if (!strcasecmp(at, path) || !(have = tdx_size(at))) continue;
        if (!ours && (ours = tdx_same(j, path, is, mine)) != 1) return !ours && ok;
        r = have < 0 ? -1 : tdx_same(j, at, o, st);
        if (r == 1 && !tdx_scan_later(j, at)) r = -1;
        /* Comparing and noting took a while: both are looked at again, last. */
        if (r == 1 && (ours = tdx_still(path, mine)) != 1) return !ours && ok;
        if (r == 1) r = tdx_still(at, st);
        if (r < 0 || (r == 1 && unlink(at) != 0)) ok = 0;
    }
    return ok;
}

/* Seed the local cover cache from the TIDAL cover JPEG already on the card, so Albums, Folders and Queue show it before
 * Home's pass runs. Never overwrites an existing cover. */
static void tdx_cache_cover(const td_track_t *t) {
    char src[160], dst[80], tmp[88];
    unsigned key;
    if (!t->album[0] || !t->cover[0] || !m1_card_mounted()) return;
    key = cc_key_of(t->artist, t->album);
    cc_path(dst, sizeof dst, key, "");
    if (tdx_size(dst) > 0) return;
    tda_cover_file(t->cover, src, sizeof src);
    if (tdx_size(src) <= 0) return;
    mkdir(CARD_DIR, 0755);
    mkdir(ART_DIR, 0755);
    cc_path(tmp, sizeof tmp, key, ".tdx");
    if (pv_cover(src, tmp, ART_SIZE) == 1 && rename(tmp, dst) == 0)
        unlink(cc_path(tmp, sizeof tmp, key, ".bad"));
    else
        unlink(tmp);
}

static int tdx_one(tdx_job_t *j, const td_track_t *t) {
    char src[160], path[TDX_PATH], old[TDX_PATH], rel[TDX_REL], ar[TD_TEXT];
    const char *file, *artist;
    unsigned char *pic = (unsigned char *)0;
    tdx_ent_t was, e;
    unsigned kb = 0, pic_n = 0, st[4];
    int r, had, bad = 0, code = TDX_OK, ok = 0;
    long size;
    if (tda_dl_state(t->id, (int *)0) != TD_DL_DONE) {
        ++tdx.gone;
        return TDX_OK;
    }
    if (!tda_dl_path(t->id, src, sizeof src)) {
        ++tdx.failed;
        return TDX_OK;
    }
    if ((size = tdx_size(src)) <= 0) goto out;
    file = strrchr(src, '/') + 1;
    if ((had = tdx_find(j, file, &was, old)) < 0) goto out;
    had = had && !strcmp(was.src, file);
    /* The cover and the lyrics are fetched after the song: what came since the last export is added. */
    if (!had || !was.pic) pic = tdx_cover(t, &pic_n, &bad);
    if (had && (r = pic ? tdx_same(j, old, &was, st) : 0) != 1) {
        ok = r == 0 && !bad && tdx_clean(j, file, old, &was);
        r = tdx_lyrics(t->id, old);
        if (r > 0) ++tdx.made;
        ok = ok && r >= 0;
        goto out;
    }
    artist = tdx_artist(j, t, ar, sizeof ar);
    if (!tdx_name(j, t, file, artist, old, rel)) goto out;
    ok = 1;
    if (!m1_free_kb("/mnt/mmc", &kb))
        code = TDX_CARD;
    else if (kb < NET_RESERVE_KB || kb - NET_RESERVE_KB < (unsigned)size / 1024u)
        code = TDX_FULL;
    if (code != TDX_OK) goto out;
    r = tdx_write(j, t, artist, src, (unsigned)size, pic, pic_n, &e);
    if (!r) goto out;
    if (r == 1) r = tdx_publish(j, t, artist, &was, old, &e, path);
    if (r < 0) {
        code = m1_card_mounted() && m1_free_kb("/mnt/mmc", &kb) && kb < NET_RESERVE_KB ? TDX_FULL : TDX_CARD;
        goto out;
    }
    ok = r;
    if (!ok) goto out;
    ++tdx.made;
    if (pic_n) tdx_cache_cover(t);
    ok = tdx_clean(j, file, path, &e) && !bad;
    if (tdx_lyrics(t->id, path) < 0) ok = 0;
out:
    if ((!ok || code != TDX_OK) && m1_card_mounted() &&
        (tda_dl_state(t->id, (int *)0) != TD_DL_DONE || tdx_vacant(src) == 1)) {
        ++tdx.gone; /* the user removed the download meanwhile: no failure, and the others go on */
        ok = 1, code = TDX_OK;
    }
    if (!ok) ++tdx.failed; /* (the next export does what is missing) */
    free(pic);
    return code;
}

/* The album of list.v[first], whole: the downloads may have two albums in turns, and the library reads a folder when the
 * next one begins. What is done has no id any more. */
static int tdx_album(tdx_job_t *j, int first) {
    const td_track_t *a = &j->list.v[first];
    int i, code = TDX_OK;
    for (i = first; code == TDX_OK && i < j->list.n && !m1_ctok_cancelled(&j->run.cancel); ++i) {
        td_track_t *t = &j->list.v[i];
        if (!t->id[0] || strcmp(t->album_id, a->album_id) || (!t->album_id[0] && strcmp(t->album, a->album))) continue;
        code = m1_card_mounted() ? tdx_one(j, t) : TDX_CARD;
        t->id[0] = 0;
        ++tdx.done;
    }
    return code;
}

static void tdx_free(tdx_job_t *j) {
    int i;
    for (i = 0; i < j->n; ++i) free(j->ent[i].src);
    free(j->ent), free(j->buf);
    tda_free_tracks(&j->list);
    free(j);
}

static void *tdx_main(void *arg) {
    tdx_job_t *j = (tdx_job_t *)arg;
    int i, code = TDX_OK;
    j->buf = (unsigned char *)calloc(1, TDX_BUF);
    if (!j->buf)
        code = TDX_MEM;
    else if (!tdx_load(j) || !tdx_scan_left(j))
        code = TDX_CARD; /* without the index every file would be made a second time */
    for (i = 0; code == TDX_OK && i < j->list.n && !m1_ctok_cancelled(&j->run.cancel); ++i)
        if (j->list.v[i].id[0]) code = tdx_album(j, i);
    tdx_scan(j);
    (void)m1_task_finish(&j->run, code);
    tdx_free(j);
    return (void *)0;
}

/* ---- what an export would do ---- */

/* What tdx_one would do with the track: 1 something, or the card does not tell; 0 nothing; -1 it is no download any more.
 * Whether a file is still ours is told by its size alone: comparing the bytes of a library takes minutes. */
static int tdx_wants(tdx_job_t *j, const td_track_t *t) {
    char src[160], path[TDX_PATH], a[160], b[TDX_PATH + 8];
    const char *file;
    tdx_ent_t was;
    int i;
    /* (tda_dl_path would remove a download whose file was changed: only the export may) */
    if (!tda_dl_file(t->id, src, sizeof src)) return tda_dl_state(t->id, (int *)0) == TD_DL_DONE ? 1 : -1;
    file = strrchr(src, '/') + 1;
    if (tdx_find(j, file, &was, path) != 1 || strcmp(was.src, file) || tdx_lyrics_due(t->id, path, a, b)) return 1;
    if (tdx_size(path) != (long)was.size) return 0; /* the user's now: it stays as it is */
    if (!was.pic && t->cover[0]) {
        tda_cover_file(t->cover, a, sizeof a);
        if (tdx_size(a)) return 1;
    }
    for (i = 0; i < j->n; ++i) { /* a file of before that tdx_clean could not remove */
        const tdx_ent_t *o = &j->ent[i];
        if (!tdx_same_track(o->src, file) || !strcasecmp(o->path, was.path)) continue;
        snprintf(b, sizeof b, "%s/%s", TDX_ROOT, o->path);
        if (tdx_size(b) == (long)o->size) return 1;
    }
    return 0;
}

static void *tdx_check_main(void *arg) {
    tdx_job_t *j = (tdx_job_t *)arg;
    int i, r, todo = 0, have = 0, ok;
    j->buf = (unsigned char *)calloc(1, TDX_BUF);
    ok = j->buf && tdx_load(j);
    for (i = 0; ok && i < j->list.n && !m1_ctok_cancelled(&j->run.cancel); ++i) {
        r = tdx_wants(j, &j->list.v[i]);
        todo += r > 0, have += !r;
    }
    /* A folder the library has yet to read needs an export, though no song does. */
    if (!m1_card_mounted() || (!todo && tdx_size(TDX_SCAN))) ok = 0;
    tdx_look.todo = todo, tdx_look.have = have;
    (void)m1_task_finish(&j->run, ok ? TDX_OK : TDX_CARD);
    tdx_free(j);
    return (void *)0;
}

/* ---- the UI thread ---- */

int tdx_ended(int *made) {
    int code = 0, state = m1_task_query(&tdx.task, tdx.id, &code);
    if (made) *made = tdx.made;
    if (state == M1_TASK_IDLE || state == M1_TASK_RUNNING || state == M1_TASK_CANCELLING) return TDX_END_NONE;
    if (state == M1_TASK_CANCELLED || (state == M1_TASK_DONE && !tdx.failed && !tdx.made && tdx.gone))
        return TDX_END_CANCELLED;
    if (state != M1_TASK_DONE) return code == TDX_FULL ? TDX_END_FULL : TDX_END_FAILED;
    if (tdx.failed) return TDX_END_FAILED;
    return tdx.made ? TDX_END_DONE : TDX_END_ALREADY;
}

static void tdx_tell(void) {
    char text[96];
    int made, end = tdx_ended(&made);
    if (end == TDX_END_DONE) {
        m1_fmt(text, sizeof text, TR(made == 1 ? "Exported %d track" : "Exported %d tracks"), made);
        pod_toast(text);
    } else {
        pod_toast(TR(end == TDX_END_CANCELLED ? "Export cancelled"
                     : end == TDX_END_ALREADY ? "Already exported"
                     : end == TDX_END_FULL    ? "Card is full"
                                              : "Export failed"));
    }
}

/* Holds off standby while files are copied, and tells the end: the worker cannot touch the UI. */
static int tdx_tick(const void *timer) {
    int code = 0, state = m1_task_query(&tdx.task, tdx.id, &code);
    (void)timer;
    if (state == M1_TASK_RUNNING || state == M1_TASK_CANCELLING) {
        reset_poweroptions_timer(1, 1, 0);
        return RET_REPEAT;
    }
    tdx.timer = 0;
    if (!tdx.seen && !lvtdx_shows()) tdx_tell();
    return RET_OK;
}

void tdx_seen(void) { tdx.seen = 1; }

int tdx_running(int *done, int *total) {
    if (done) *done = tdx.done;
    if (total) *total = tdx.total;
    return m1_task_running(&tdx.task);
}

void tdx_cancel(void) { (void)m1_task_cancel(&tdx.task, tdx.id); }

static int tdx_list(const char *album_id, td_tracks_t *list) {
    return album_id ? tda_dl_album_tracks(album_id, list) : tda_dl_done_tracks(list);
}

int tdx_count(const char *album_id) {
    td_tracks_t list;
    int n;
    if (!m1_card_mounted()) return 0;
    memset(&list, 0, sizeof list);
    n = tdx_list(album_id, &list);
    tda_free_tracks(&list);
    return n > 0 ? n : 0;
}

/* The job for the downloads, or NULL: there are none, or no card. */
static tdx_job_t *tdx_job(const char *album_id) {
    tdx_job_t *j = m1_card_mounted() ? (tdx_job_t *)calloc(1, sizeof *j) : (tdx_job_t *)0;
    if (!j || tdx_list(album_id, &j->list) > 0) return j;
    tdx_free(j);
    return (tdx_job_t *)0;
}

int tdx_check(const char *album_id) {
    tdx_job_t *j;
    if (m1_task_busy(&tdx_look.task) || m1_task_busy(&tdx.task)) return 1;
    if (!(j = tdx_job(album_id))) return -1;
    tdx_look.id = m1_task_start(&tdx_look.task, &j->run, tdx_check_main, (int *)0);
    if (tdx_look.id != M1_TID_NONE) return 0;
    tdx_free(j);
    return -1;
}

int tdx_checked(int *todo, int *have) {
    int state = m1_task_query(&tdx_look.task, tdx_look.id, (int *)0);
    if (state == M1_TASK_RUNNING || state == M1_TASK_CANCELLING) return 0;
    *todo = tdx_look.todo, *have = tdx_look.have;
    return state == M1_TASK_DONE ? 1 : -1;
}

void tdx_check_stop(void) { (void)m1_task_cancel(&tdx_look.task, tdx_look.id); }

int tdx_start(const char *album_id) {
    tdx_job_t *j;
    if (m1_task_busy(&tdx.task)) return -1;
    if ((j = tdx_job(album_id)) != 0) {
        int n = j->list.n;
        tdx.done = tdx.made = tdx.failed = tdx.gone = 0, tdx.total = n, tdx.seen = 0;
        tdx.id = m1_task_start(&tdx.task, &j->run, tdx_main, (int *)0);
        if (tdx.id != M1_TID_NONE) {
            if (!tdx.timer) tdx.timer = timer_add(tdx_tick, (void *)0, TDX_TICK_MS);
            return 0;
        }
    }
    if (j) tdx_free(j);
    return -1;
}
