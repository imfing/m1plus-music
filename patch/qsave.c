/* M1+ Music Persisted Queue (docs/modules/queue-restore.md):
 *
 * Keeps the active local play queue and position on the SD card (/mnt/mmc/.m1plus/queue and
 * /mnt/mmc/.m1plus/queue-pos) so custom queues (Play Next / Play After, Queue edits, Clear,
 * Shuffle order, Shuffle Albums / Folders, Daily Mix, Split Artist / Genre, Continue Playing,
 * Podcasts and Audiobooks) survive restarts, Auto-Shutdown, Standby power loss and reboots.
 *
 * Because m1plus-mod already keeps PLAY_QUEUE in exact play order (patch/shuffle.c reorders and
 * edits the deque in place), the snapshot only stores the ordered list of (path, cue_start,
 * cue_end), the play position, elapsed seconds, play type, and (optionally) Shuffle's sh.orig
 * permutation so turning Shuffle off after a reboot can still restore the pre-shuffle order.
 *
 * Two files split queue writes from progress writes:
 *   - QSAVE_FILE (/mnt/mmc/.m1plus/queue): written atomically (m1_card_write) only when the queue
 *     contents or order change, debounced QSAVE_DIRTY_MS after edits/loads, or flushed at once on
 *     Standby / Power Off / Reboot.
 *   - QSAVE_POS_FILE (/mnt/mmc/.m1plus/queue-pos): 16-byte checkpoint ({checksum, snapshot, pos,
 *     elapsed}), updated once a track change has held QSAVE_POS_MS, on pause/seek, every
 *     QSAVE_PLAY_MS while playing, and at once on Standby / Power Off / Reboot.
 * The tick-driven writes are synchronous on the UI thread (no worker helper fits).
 *
 * Three pinned prologue hooks (hooks 51..53):
 *   - memeory_startplayer (0x4e390c, boot-reachable via home_page_init): qsave_restore
 *   - save_memoryplay_info (0x4e3770, into_poweroff): qsave_poweroff
 *   - device_reboot (0x4e78c8, Restart): qsave_reboot
 * Plus existing hooks: sh_load_playlist (one-shot restore guard + dirty), rd_save_stop (flush
 * before into_standby unmounts /mnt/mmc) and bp_capacity (1 s status-bar tick).
 */
#include "offsets.inc"
#include "stock.h"
#include "covercache.h"
#include "home.h"
#include "common.h"
#include "radio.h"
#include "entries.h"
#include "podcasts.h"
#include "books.h"
#include "lvhost.h"
#include "qsave.h"

extern int stock_memory_trampoline(void *out);
extern int stock_savemem_trampoline(void);
extern int stock_reboot_trampoline(void);

typedef struct {
    unsigned magic;
    unsigned version;
    unsigned size;
    unsigned checksum;
    unsigned n;
    unsigned pos;
    unsigned elapsed;
    unsigned type;
    unsigned has_orig;
} qsave_hdr_t;

typedef struct {
    unsigned checksum;
    unsigned snapshot;
    unsigned pos;
    unsigned elapsed;
} qsave_pos_t;

static struct {
    unsigned char dirty; /* queue contents or order changed since last snapshot write */
    unsigned char dirty_set; /* dirty_at has been stamped by qsave_tick */
    unsigned char save_failed; /* last write failed: retry after QSAVE_RETRY_MS */
    unsigned char have_sum; /* saved_sum matches a snapshot written (or restored) on disk */
    unsigned char resume_wait; /* boot restore succeeded: keep resume_elapsed until player reports > 0 */
    unsigned char pend; /* tick-driven save deferred while UI is actively moving */
    unsigned defer_ms; /* first tick a card write was deferred while m1_screen_lit() && lvh_busy() */
    unsigned dirty_at; /* time_now_ms when dirty was first seen on a tick */
    unsigned chg_at; /* time_now_ms when chg_pos was first seen */
    int chg_pos; /* raw play position awaiting the track-change debounce (-1: none) */
    unsigned stamp; /* time_now_ms of last save attempt */
    unsigned poll_stamp; /* time_now_ms of last periodic queue-hash / drift poll */
    unsigned saved_sum; /* checksum of the last written QSAVE_FILE */
    unsigned saved_qhash; /* hash of (type, orig, tracks) when QSAVE_FILE was last written */
    unsigned saved_pos; /* last saved track index (in kept local order) */
    int saved_raw_pos; /* raw mclGetPlayPos() corresponding to saved_pos (differs when streams are filtered) */
    unsigned saved_track; /* track identity hash at saved_pos */
    int saved_elapsed; /* last saved elapsed seconds */
    unsigned resume_track; /* track identity hash at boot restore */
    int resume_elapsed; /* boot-restored elapsed seconds */
} qs __attribute__((section(".scratch")));

static int qsave_enabled(void) { return *(volatile int *)MEMORY_PLAY != 0 || *(volatile unsigned char *)CAR_MODE != 0; }

static int qsave_local_type(int type) { return type == 1 || ((type & 0xf000) == 0xf000 && type <= 0xffff); }

/* FNV-1a 32-bit over arbitrary bytes. */
static unsigned qs_fnv(unsigned h, const void *data, unsigned n) {
    const unsigned char *p = (const unsigned char *)data;
    while (n--) h = (h ^ *p++) * 16777619u;
    return h;
}

static unsigned qs_fnv_u32(unsigned h, unsigned v) { return qs_fnv(h, &v, sizeof v); }

/* Non-zero identity hash of one local track row (path + CUE bounds). */
static unsigned qs_hash_track(const char *path, unsigned len, int cs, int ce) {
    unsigned h = qs_fnv(2166136261u, path, len);
    h = qs_fnv_u32(h, (unsigned)cs);
    h = qs_fnv_u32(h, (unsigned)ce);
    return h | !h;
}

/* 1 when a queue record has a valid local path. */
static int qs_local_path(const char *path, unsigned *len_out) {
    unsigned len;
    if (!path || path[0] != '/') return 0;
    len = (unsigned)strlen(path) + 1;
    if (len < 2 || len > QSAVE_PATH_MAX) return 0;
    if (len_out) *len_out = len;
    return 1;
}

/* Hash (type, kept local tracks, optional orig) of a deque. Called under pod_queue_lock for PLAY_QUEUE,
 * or on a private deque during boot restore. */
static unsigned qs_hash_deque(void *q, int type, const unsigned *orig, unsigned orig_n) {
    unsigned h = qs_fnv_u32(2166136261u, (unsigned)type);
    unsigned raw_n = q ? deque_size(q) : 0, i, kept = 0, len;
    for (i = 0; i < raw_n; ++i) {
        void *r = deque_at(q, i);
        const char *path = cc_str(r, REC_PATH);
        if (!qs_local_path(path, &len)) continue;
        h = qs_fnv(h, path, len);
        h = qs_fnv_u32(h, (unsigned)I(r, REC_CUE_START));
        h = qs_fnv_u32(h, (unsigned)I(r, REC_CUE_END));
        ++kept;
    }
    if (orig && orig_n == raw_n && kept == raw_n) {
        h = qs_fnv_u32(h, 1u);
        h = qs_fnv(h, orig, orig_n * sizeof *orig);
    } else {
        h = qs_fnv_u32(h, 0u);
    }
    return h | !h;
}

static void qs_clear_files(void) {
    if (m1_card_mounted()) {
        unlink(QSAVE_FILE);
        unlink(QSAVE_POS_FILE);
    }
    qs.have_sum = 0;
    qs.saved_sum = 0;
    qs.saved_qhash = 0;
    qs.saved_raw_pos = -1;
    qs.saved_track = 0;
    qs.save_failed = 0;
    qs.resume_wait = 0;
    qs.resume_track = 0;
}

static int qs_write_pos(unsigned snap_sum, unsigned pos, int sec) {
    qsave_pos_t c;
    c.snapshot = snap_sum;
    c.pos = pos;
    c.elapsed = sec > 0 ? (unsigned)sec : 0u;
    c.checksum = qs_fnv(2166136261u, &c.snapshot, 3u * sizeof(unsigned));
    return m1_card_write(CARD_DIR, QSAVE_POS_FILE, &c, sizeof c, (const void *)0, 0) >= 0;
}

void qsave_mark_dirty(void) {
    qs.dirty = 1;
    qs.dirty_set = 0;
}

void qsave_on_load(void) {
    qs.dirty = 1;
    qs.dirty_set = 0;
    qs.resume_wait = 0;
    qs.resume_track = 0;
    qs.saved_track = 0;
}

/* Snapshot or checkpoint write; skips writing if nothing changed since the last successful write. */
static void qsave_save(void) {
    void *q;
    unsigned raw_n, n = 0, i, len, size, pos = 0, qhash = 0, orig_n = 0, has_orig = 0, need_snap;
    unsigned cur_track = 0, first_track = 0;
    int raw_pos, type, pos_found = 0, pos_filtered = 0, sec = 0, total = 0, status;
    unsigned char *buf = (unsigned char *)0, *p;
    const unsigned *orig;
    unsigned now;

    if (!qsave_enabled() || rd_running() || airplayGetFlag() == 2) return;
    qs.pend = 0;
    if (!m1_card_mounted()) { /* USB mode / no card: no buffer, retry later */
        qs.stamp = time_now_ms();
        qs.save_failed = 1;
        return;
    }

    pod_queue_lock();
    q = *(void **)PLAY_QUEUE;
    raw_n = q ? deque_size(q) : 0;
    raw_pos = mclGetPlayPos();
    type = mclGetPlayType();

    if (!qsave_local_type(type)) {
        pod_queue_unlock();
        if (raw_n > 0 && qs.have_sum) qs_clear_files();
        qs.dirty = 0;
        return;
    }
    if (!raw_n) {
        int was_dirty = qs.dirty;
        pod_queue_unlock();
        if (was_dirty) {
            qs_clear_files();
            qs.dirty = 0;
        }
        return;
    }
    if (raw_pos < 0 || (unsigned)raw_pos >= raw_n) {
        pod_queue_unlock();
        return;
    }

    size = sizeof(qsave_hdr_t);
    for (i = 0; i < raw_n; ++i) {
        void *r = deque_at(q, i);
        const char *path = cc_str(r, REC_PATH);
        if (!qs_local_path(path, &len)) {
            if (i == (unsigned)raw_pos) pos_filtered = 1;
            continue;
        }
        if (!n) first_track = qs_hash_track(path, len, I(r, REC_CUE_START), I(r, REC_CUE_END));
        if (!pos_found && i >= (unsigned)raw_pos) {
            pos = n;
            pos_found = 1;
            cur_track = qs_hash_track(path, len, I(r, REC_CUE_START), I(r, REC_CUE_END));
        }
        ++n;
        if (n <= QSAVE_MAX) size += 12u + len;
    }
    if (!n || n > QSAVE_MAX) {
        pod_queue_unlock();
        qs_clear_files();
        qs.dirty = 0;
        return;
    }
    if (!pos_found) {
        pos = 0;
        cur_track = first_track;
    }

    orig = pod_shuffle_orig(&orig_n);
    has_orig = (orig && orig_n == raw_n && n == raw_n) ? 1u : 0u;
    if (has_orig) size += n * 4u;

    qhash = qs_hash_deque(q, type, has_orig ? orig : (const unsigned *)0, has_orig ? orig_n : 0u);
    need_snap = qs.dirty || !qs.have_sum || qhash != qs.saved_qhash;
    if (need_snap) { /* clear before the snapshot so a mark set during the write survives */
        qs.dirty = 0;
        qs.dirty_set = 0;
    }

    if (need_snap) {
        buf = calloc(1, size);
        if (buf) {
            qsave_hdr_t h;
            h.magic = QSAVE_MAGIC;
            h.version = QSAVE_VER;
            h.size = size;
            h.checksum = 0;
            h.n = n;
            h.pos = pos;
            h.elapsed = 0;
            h.type = (unsigned)type;
            h.has_orig = has_orig;
            memcpy(buf, &h, sizeof h);
            p = buf + sizeof h;
            if (has_orig) {
                memcpy(p, orig, n * 4u);
                p += n * 4u;
            }
            for (i = 0; i < raw_n; ++i) {
                void *r = deque_at(q, i);
                const char *path = cc_str(r, REC_PATH);
                unsigned id[3];
                if (!qs_local_path(path, &len)) continue;
                id[0] = len;
                id[1] = (unsigned)I(r, REC_CUE_START);
                id[2] = (unsigned)I(r, REC_CUE_END);
                memcpy(p, id, sizeof id);
                p += sizeof id;
                memcpy(p, path, len);
                p += len;
            }
        }
    }
    pod_queue_unlock();

    now = time_now_ms();
    status = mclGetPlayStatus();
    if (pos_filtered) {
        sec = 0;
        qs.resume_wait = 0;
    } else {
        mclGetPlayTime(&sec, &total);
        if (sec < 0) sec = 0;
        if (qs.resume_wait && (cur_track != qs.resume_track || sec > 0)) qs.resume_wait = 0;
        if (!sec && qs.resume_wait)
            sec = qs.resume_elapsed;
        else if (!sec && cur_track == qs.saved_track && status == 1)
            sec = qs.saved_elapsed;
    }

    if (!need_snap && !qs.save_failed && pos == qs.saved_pos && cur_track == qs.saved_track &&
        sec == qs.saved_elapsed) {
        qs.saved_raw_pos = raw_pos;
        return;
    }

    qs.stamp = now;

    if (need_snap) {
        unsigned sum;
        int ok;
        if (!buf) {
            qs.dirty = 1;
            qs.dirty_set = 1;
            qs.save_failed = 1;
            return;
        }
        ((qsave_hdr_t *)buf)->elapsed = (unsigned)sec;
        sum = qs_fnv(2166136261u, buf, size);
        ((qsave_hdr_t *)buf)->checksum = sum;
        ok = m1_card_write(CARD_DIR, QSAVE_FILE, buf, size, (const void *)0, 0) >= 0;
        free(buf);
        if (ok) {
            qs.saved_sum = sum;
            qs.saved_qhash = qhash;
            qs.saved_pos = pos;
            qs.saved_raw_pos = raw_pos;
            qs.saved_track = cur_track;
            qs.saved_elapsed = sec;
            qs.have_sum = 1;
            qs.save_failed = !qs_write_pos(sum, pos, sec);
        } else {
            qs.dirty = 1;
            qs.dirty_set = 1;
            qs.save_failed = 1;
        }
        return;
    }

    if (qs_write_pos(qs.saved_sum, pos, sec)) {
        qs.saved_pos = pos;
        qs.saved_raw_pos = raw_pos;
        qs.saved_track = cur_track;
        qs.saved_elapsed = sec;
        qs.save_failed = 0;
    } else {
        qs.save_failed = 1;
    }
}

/* Check under the queue lock whether the live queue diverged from saved_qhash (e.g. stock Delete song). */
static int qs_queue_changed(void) {
    void *q;
    unsigned raw_n, orig_n = 0, i, kept = 0, len;
    int type;
    const unsigned *orig;
    unsigned h;
    pod_queue_lock();
    q = *(void **)PLAY_QUEUE;
    raw_n = q ? deque_size(q) : 0;
    type = mclGetPlayType();
    if (!raw_n || !qsave_local_type(type)) {
        pod_queue_unlock();
        return raw_n > 0 && qs.have_sum;
    }
    for (i = 0; i < raw_n; ++i)
        if (qs_local_path(cc_str(deque_at(q, i), REC_PATH), &len)) ++kept;
    if (!kept || kept > QSAVE_MAX) {
        pod_queue_unlock();
        return qs.have_sum;
    }
    orig = pod_shuffle_orig(&orig_n);
    h = qs_hash_deque(q, type, (orig && orig_n == raw_n && kept == raw_n) ? orig : (const unsigned *)0,
                      (orig && orig_n == raw_n && kept == raw_n) ? orig_n : 0u);
    pod_queue_unlock();
    return !qs.have_sum || h != qs.saved_qhash;
}

#define QS_DEFER_MS 5000u

static int qs_ui_busy(unsigned now) {
    if (!m1_screen_lit() || !lvh_busy()) {
        qs.defer_ms = 0;
        return 0;
    }
    if (!qs.defer_ms) {
        qs.defer_ms = now ? now : 1u;
        return 1;
    }
    return (unsigned)(now - qs.defer_ms) < QS_DEFER_MS;
}

static void qs_try_save(unsigned now) {
    if (qs_ui_busy(now)) {
        qs.pend = 1;
        return;
    }
    qs.pend = 0;
    qsave_save();
}

void qsave_tick(void) {
    unsigned now;
    int sec = 0, total = 0, status, pos;
    if (!qsave_enabled() || rd_running() || airplayGetFlag() == 2) return;
    now = time_now_ms();
    if (qs.defer_ms && (!m1_screen_lit() || !lvh_busy())) qs.defer_ms = 0;
    if (qs.dirty) {
        if (!qs.dirty_set) {
            qs.dirty_at = now;
            qs.dirty_set = 1;
            return;
        }
        if (qs.save_failed && now - qs.stamp < QSAVE_RETRY_MS) return;
        if (!qs.save_failed && now - qs.dirty_at < QSAVE_DIRTY_MS) return;
        qs_try_save(now);
        return;
    }
    if (qs.save_failed) {
        if (now - qs.stamp < QSAVE_RETRY_MS) return;
        qs_try_save(now);
        return;
    }
    if (!qs.pend && now - qs.poll_stamp < QSAVE_POLL_MS) return;
    if (qs.pend && qs_ui_busy(now)) return;
    qs.pend = 0;
    qs.poll_stamp = now;
    if (qs_queue_changed()) {
        qs_try_save(now);
        return;
    }
    if (!qs.have_sum) return;
    pos = mclGetPlayPos();
    status = mclGetPlayStatus();
    mclGetPlayTime(&sec, &total);
    if (sec < 0) sec = 0;
    if (sec > 0) qs.resume_wait = 0;
    if (pos >= 0 && pos != qs.saved_raw_pos) { /* track change: write once the position held for QSAVE_POS_MS */
        if (pos != qs.chg_pos) {
            qs.chg_pos = pos;
            qs.chg_at = now;
            return;
        }
        if (now - qs.chg_at >= QSAVE_POS_MS) qs_try_save(now);
        return;
    }
    qs.chg_pos = -1;
    if (status == 2) {
        if (now - qs.stamp >= QSAVE_PLAY_MS || (unsigned)(sec - qs.saved_elapsed) > 35u) qs_try_save(now);
    } else if (status == 3 && sec != qs.saved_elapsed && now - qs.stamp >= QSAVE_POS_MS) {
        qs_try_save(now);
    }
}

void qsave_flush(void) {
    if (!qsave_enabled() || home_off()) return;
    qs.pend = 0;
    qs.defer_ms = 0;
    qsave_save();
}

/* Boot restore (qsave_restore, hook 51 on memeory_startplayer 0x4e390c) */
typedef struct {
    void *rec;
    unsigned ord;
} qs_row_t;

static int qs_row_cmp(void *r, const char *path, int cue_start, int cue_end) {
    int c = strcmp(cc_str(r, REC_PATH), path);
    if (c) return c;
    c = I(r, REC_CUE_START);
    if (c != cue_start) return c < cue_start ? -1 : 1;
    c = I(r, REC_CUE_END);
    return c != cue_end ? (c < cue_end ? -1 : 1) : 0;
}

static int qs_pair_cmp(const qs_row_t *a, const qs_row_t *b) {
    int c = qs_row_cmp(a->rec, cc_str(b->rec, REC_PATH), I(b->rec, REC_CUE_START), I(b->rec, REC_CUE_END));
    return c ? c : (a->ord > b->ord) - (a->ord < b->ord);
}

static void qs_sift(qs_row_t *v, unsigned i, unsigned n) {
    for (;;) {
        unsigned c = 2u * i + 1u;
        qs_row_t t;
        if (c >= n) return;
        if (c + 1u < n && qs_pair_cmp(&v[c], &v[c + 1u]) < 0) ++c;
        if (qs_pair_cmp(&v[i], &v[c]) >= 0) return;
        t = v[i], v[i] = v[c], v[c] = t;
        i = c;
    }
}

static void qs_sort(qs_row_t *v, unsigned n) {
    unsigned i;
    qs_row_t t;
    for (i = n / 2u; i-- > 0;) qs_sift(v, i, n);
    for (i = n; i-- > 1;) {
        t = v[0], v[0] = v[i], v[i] = t;
        qs_sift(v, 0, i);
    }
}

/* Binary search a sorted qs_row_t table for (path, cue_start, cue_end); returns index or ~0u. */
static unsigned qs_lookup_find(const qs_row_t *v, unsigned n, const char *path, int cs, int ce) {
    unsigned lo = 0u, hi = n;
    while (lo < hi) {
        unsigned mid = lo + (hi - lo) / 2u;
        if (qs_row_cmp(v[mid].rec, path, cs, ce) < 0)
            lo = mid + 1u;
        else
            hi = mid;
    }
    return (lo < n && !qs_row_cmp(v[lo].rec, path, cs, ce)) ? lo : ~0u;
}

/* Length of path's parent directory prefix ("/a/b.mp3" -> 2, "/b.mp3" -> 1, "b.mp3" -> 0). */
static unsigned qs_dir_len(const char *path) {
    const char *slash = strrchr(path, '/');
    if (!slash) return 0u;
    return slash == path ? 1u : (unsigned)(slash - path);
}

/* Compare n bytes of two path prefixes (freestanding: avoids adding a libc import). */
static int qs_memcmp(const char *a, const char *b, unsigned n) {
    while (n--) {
        unsigned char ca = (unsigned char)*a++, cb = (unsigned char)*b++;
        if (ca != cb) return (int)ca - (int)cb;
    }
    return 0;
}

/* Sort unresolved snapshot indices by parent directory so each unindexed folder is scanned at most once. */
static int qs_miss_cmp(const char *const *paths, unsigned a, unsigned b) {
    unsigned la = qs_dir_len(paths[a]), lb = qs_dir_len(paths[b]);
    unsigned mn = la < lb ? la : lb;
    int c = mn ? qs_memcmp(paths[a], paths[b], mn) : 0;
    if (c) return c;
    if (la != lb) return la < lb ? -1 : 1;
    return (a > b) - (a < b);
}

static void qs_miss_sift(unsigned *v, const char *const *paths, unsigned i, unsigned n) {
    for (;;) {
        unsigned c = 2u * i + 1u;
        if (c >= n) return;
        if (c + 1u < n && qs_miss_cmp(paths, v[c], v[c + 1u]) < 0) ++c;
        if (qs_miss_cmp(paths, v[i], v[c]) >= 0) return;
        {
            unsigned t = v[i];
            v[i] = v[c];
            v[c] = t;
        }
        i = c;
    }
}

static void qs_miss_sort(unsigned *v, const char *const *paths, unsigned n) {
    unsigned i;
    for (i = n / 2u; i-- > 0u;) qs_miss_sift(v, paths, i, n);
    for (i = n; i-- > 1u;) {
        unsigned t = v[0];
        v[0] = v[i];
        v[i] = t;
        qs_miss_sift(v, paths, 0u, i);
    }
}

/* Read an exact number of bytes from fd; 1 on success, 0 on short read or error. */
static int qs_read_exact(int fd, void *buf, unsigned n) {
    unsigned char *p = (unsigned char *)buf;
    unsigned got = 0;
    while (got < n) {
        int r = read(fd, p + got, n - got);
        if (r <= 0) return 0;
        got += (unsigned)r;
    }
    return 1;
}

/* Query songtable for a batch of paths[from..to) that exist on disk, appending REC_TYPE==8 rows to `all`. */
static void qs_query_batch(void *all, const char *const *paths, const unsigned char *exists, unsigned from,
                           unsigned to) {
    static const char head[] = "select * from songtable where fileurl in (";
    unsigned i, sz = sizeof head + 2u, cnt = 0;
    const char *s;
    char *sql, *o;
    void *tmp;

    for (i = from; i < to; ++i) {
        if (!exists[i]) continue;
        ++cnt;
        sz += 3u;
        for (s = paths[i]; *s; ++s) sz += 1u + (*s == '\'');
    }
    if (!cnt) return;
    sql = calloc(1, sz);
    if (!sql) return;
    memcpy(sql, head, sizeof head - 1u);
    o = sql + sizeof head - 1u;
    cnt = 0;
    for (i = from; i < to; ++i) {
        if (!exists[i]) continue;
        if (cnt++) *o++ = ',';
        *o++ = '\'';
        for (s = paths[i]; *s; ++s) {
            if (*s == '\'') *o++ = '\'';
            *o++ = *s;
        }
        *o++ = '\'';
    }
    *o++ = ')';
    *o = 0;
    if (toolsQueryDbTable(STOCK_DB_PATH, sql, STOCK_SONG_ROW, 0) >= 0 && (tmp = *(void **)PDEQ_TOOLS_TMP)) {
        unsigned m = deque_size(tmp);
        for (i = 0; i < m; ++i) {
            void *r = deque_at(tmp, i);
            if (I(r, REC_TYPE) == 8 && cc_str(r, REC_PATH)[0]) _deque_push_back(all, r);
        }
        deque_clear(tmp);
    }
    free(sql);
}

static char *qs_dup(const char *s) {
    unsigned n = (unsigned)strlen(s) + 1u;
    char *d = calloc(1, n);
    if (d) memcpy(d, s, n);
    return d;
}

/* Fallback stSongInfo for a file present on disk that is neither in songtable nor listed by
 * toolsLoadDirectory (for example an .m4b audiobook part). */
static int qs_push_synth(void *out, const char *path, int cue_start, int cue_end, int type) {
    unsigned rec[REC_SIZE / sizeof(unsigned)];
    const char *base = strrchr(path, '/');
    char *name, *dup_path;
    base = base ? base + 1 : path;
    name = qs_dup(base);
    dup_path = qs_dup(path);
    if (!name || !dup_path) {
        free(name);
        free(dup_path);
        return 0;
    }
    memset(rec, 0, sizeof rec);
    *(char **)((char *)rec + REC_NAME) = name;
    *(char **)((char *)rec + REC_PATH) = dup_path;
    I(rec, REC_TYPE) = 8;
    I(rec, REC_CLASS) = type;
    I(rec, REC_CUE_START) = cue_start;
    I(rec, REC_CUE_END) = cue_end;
    _deque_push_back(out, rec);
    free(name);
    free(dup_path);
    return 1;
}

/* The file can be queued: it is there, and the audiobook guard does not refuse it (patch/bkmodel.c: its index would not
 * fit in memory, and the player would stall on it at every boot). */
static int qs_playable(const char *path, int *refused) {
    if (access(path, F_OK)) return 0;
    if (!bk_is_path(path) || bk_mp4_fits(path)) return 1;
    *refused = 1;
    return 0;
}

/* The play position in `out`; -1: nothing restored; -2: the same, and the guard refused a file. */
static int qs_restore_card(void *out) {
    int fd, ok = 0, seek, refused = 0;
    qsave_hdr_t h;
    qsave_pos_t cp;
    unsigned char *buf = (unsigned char *)0, *p, *exists = (unsigned char *)0, extra;
    unsigned *map = (unsigned *)0, *src = (unsigned *)0, *miss = (unsigned *)0;
    unsigned *orig_in = (unsigned *)0, *ro = (unsigned *)0;
    const char **paths = (const char **)0;
    int *cues = (int *)0;
    unsigned want_sum, min_sz, max_sz, i, out_n, new_pos;
    void *all = (void *)0, *extra_dq = (void *)0, *tmp;
    qs_row_t *lookup = (qs_row_t *)0;
    unsigned lookup_n = 0, miss_n = 0;
    char *parent = (char *)0;

    if (!m1_card_mounted()) return -1;
    fd = open(QSAVE_FILE, O_RDONLY, 0);
    if (fd < 0) return -1;
    ok = qs_read_exact(fd, &h, sizeof h) && h.magic == QSAVE_MAGIC && h.version == QSAVE_VER && h.n >= 1u &&
         h.n <= QSAVE_MAX && h.pos < h.n && qsave_local_type((int)h.type) && h.has_orig <= 1u &&
         h.elapsed <= 0x7fffffffu;
    if (ok) {
        min_sz = sizeof h + (h.has_orig ? h.n * 4u : 0u) + h.n * 14u;
        max_sz = sizeof h + (h.has_orig ? h.n * 4u : 0u) + h.n * (12u + QSAVE_PATH_MAX);
        ok = h.size >= min_sz && h.size <= max_sz;
    }
    if (ok) {
        buf = calloc(1, h.size);
        ok = buf != (unsigned char *)0;
    }
    if (ok) {
        memcpy(buf, &h, sizeof h);
        ok = qs_read_exact(fd, buf + sizeof h, h.size - sizeof h) && read(fd, &extra, 1) == 0;
    }
    close(fd);
    if (!ok) goto fail;

    want_sum = h.checksum;
    ((qsave_hdr_t *)buf)->checksum = 0;
    if (qs_fnv(2166136261u, buf, h.size) != want_sum) goto fail;

    p = buf + sizeof h;
    if (h.has_orig) {
        unsigned char *seen = calloc(h.n, 1);
        if (!seen) goto fail;
        orig_in = (unsigned *)p;
        for (i = 0; i < h.n; ++i) {
            unsigned v = orig_in[i];
            if (v >= h.n || seen[v]) {
                free(seen);
                goto fail;
            }
            seen[v] = 1;
        }
        free(seen);
        p += h.n * 4u;
    }

    paths = calloc(h.n, sizeof *paths);
    cues = calloc(h.n * 2u, sizeof *cues);
    map = calloc(h.n, sizeof *map);
    src = calloc(h.n, sizeof *src);
    miss = calloc(h.n, sizeof *miss);
    exists = calloc(h.n, 1);
    if (!paths || !cues || !map || !src || !miss || !exists) goto fail;

    for (i = 0; i < h.n; ++i) {
        unsigned id[3];
        if ((unsigned)(buf + h.size - p) < 12u) goto fail;
        memcpy(id, p, 12u);
        p += 12u;
        if (id[0] < 2u || id[0] > QSAVE_PATH_MAX || id[0] > (unsigned)(buf + h.size - p) || p[0] != '/' ||
            p[id[0] - 1u] != 0 || (unsigned)strlen((const char *)p) != id[0] - 1u)
            goto fail;
        paths[i] = (const char *)p;
        cues[2u * i] = (int)id[1];
        cues[2u * i + 1u] = (int)id[2];
        p += id[0];
    }
    if (p != buf + h.size) goto fail;

    /* Apply newer 16-byte checkpoint if it matches this snapshot. */
    fd = open(QSAVE_POS_FILE, O_RDONLY, 0);
    if (fd >= 0) {
        int cp_ok = qs_read_exact(fd, &cp, sizeof cp) && read(fd, &extra, 1) == 0 && cp.snapshot == want_sum &&
                    cp.pos < h.n && cp.elapsed <= 0x7fffffffu &&
                    qs_fnv(2166136261u, &cp.snapshot, 3u * sizeof(unsigned)) == cp.checksum;
        close(fd);
        if (cp_ok) {
            h.pos = cp.pos;
            h.elapsed = cp.elapsed;
        }
    }

    /* Check which saved files can be queued, and query songtable in bounded batches. */
    for (i = 0; i < h.n; ++i) exists[i] = (unsigned char)qs_playable(paths[i], &refused);
    all = _create_deque("stSongInfo");
    if (!all) goto fail;
    deque_init(all);
    for (i = 0; i < h.n; i += QSAVE_BATCH) {
        unsigned end = i + QSAVE_BATCH < h.n ? i + QSAVE_BATCH : h.n;
        qs_query_batch(all, paths, exists, i, end);
    }

    lookup_n = deque_size(all);
    if (lookup_n) {
        lookup = calloc(lookup_n, sizeof *lookup);
        if (!lookup) goto fail;
        for (i = 0; i < lookup_n; ++i) {
            lookup[i].rec = deque_at(all, i);
            lookup[i].ord = i;
        }
        qs_sort(lookup, lookup_n);
    }

    /* Pass 1: resolve surviving tracks from the batched songtable lookup. */
    for (i = 0; i < h.n; ++i) {
        src[i] = ~0u;
        if (!exists[i]) continue;
        {
            unsigned hit = qs_lookup_find(lookup, lookup_n, paths[i], cues[2u * i], cues[2u * i + 1u]);
            if (hit != ~0u)
                src[i] = lookup[hit].ord;
            else
                miss[miss_n++] = i;
        }
    }

    /* Pass 2: group unresolved tracks (Podcasts, Audiobooks, unscanned folders) by parent folder
     * so each folder is scanned at most once, capped at QSAVE_DIR_MAX scans to bound boot latency. */
    if (miss_n) {
        unsigned g = 0, scans = 0;
        parent = calloc(1, QSAVE_PATH_MAX);
        extra_dq = _create_deque("stSongInfo");
        if (!parent || !extra_dq) goto fail;
        deque_init(extra_dq);
        qs_miss_sort(miss, (const char *const *)paths, miss_n);
        while (g < miss_n && scans < QSAVE_DIR_MAX) {
            unsigned dlen = qs_dir_len(paths[miss[g]]);
            unsigned gend = g + 1u;
            while (gend < miss_n) {
                unsigned len2 = qs_dir_len(paths[miss[gend]]);
                if (len2 != dlen || (dlen && qs_memcmp(paths[miss[g]], paths[miss[gend]], dlen))) break;
                ++gend;
            }
            if (dlen > 0u && dlen < QSAVE_PATH_MAX) {
                ++scans;
                memcpy(parent, paths[miss[g]], dlen);
                parent[dlen] = 0;
                if (toolsLoadDirectory(parent) > 0 && (tmp = *(void **)PDEQ_TOOLS_TMP)) {
                    unsigned dm = deque_size(tmp), j, dn = 0;
                    qs_row_t *dl = dm ? calloc(dm, sizeof *dl) : (qs_row_t *)0;
                    if (dl) {
                        for (j = 0; j < dm; ++j) {
                            void *r = deque_at(tmp, j);
                            if (I(r, REC_TYPE) == 8) {
                                dl[dn].rec = r;
                                dl[dn].ord = j;
                                ++dn;
                            }
                        }
                        qs_sort(dl, dn);
                        for (j = g; j < gend; ++j) {
                            unsigned idx = miss[j];
                            unsigned hit = qs_lookup_find(dl, dn, paths[idx], cues[2u * idx], cues[2u * idx + 1u]);
                            if (hit != ~0u) {
                                unsigned ei = deque_size(extra_dq);
                                _deque_push_back(extra_dq, dl[hit].rec);
                                src[idx] = lookup_n + ei;
                            }
                        }
                        free(dl);
                    }
                    deque_clear(tmp);
                }
            }
            g = gend;
        }
    }

    /* Pass 3: emit surviving tracks in exact saved order, synthesizing records (preserving CUE offsets)
     * for files not found in songtable or past the directory scan cap. */
    for (i = 0; i < h.n; ++i) {
        map[i] = ~0u;
        if (!exists[i]) continue;
        if (src[i] != ~0u) {
            void *r = src[i] < lookup_n ? deque_at(all, src[i]) : deque_at(extra_dq, src[i] - lookup_n);
            map[i] = deque_size(out);
            _deque_push_back(out, r);
            I(deque_at(out, map[i]), REC_CLASS) = (int)h.type;
        } else {
            if (qs_push_synth(out, paths[i], cues[2u * i], cues[2u * i + 1u], (int)h.type))
                map[i] = deque_size(out) - 1u;
        }
    }

    out_n = deque_size(out);
    if (!out_n) goto fail;

    new_pos = map[h.pos];
    if (new_pos == ~0u) {
        for (i = h.pos + 1u; i < h.n && new_pos == ~0u; ++i) new_pos = map[i];
        if (new_pos == ~0u) new_pos = 0;
        h.elapsed = 0;
    }

    if (orig_in && out_n == h.n && pod_shuffle_on()) {
        ro = calloc(out_n, sizeof *ro);
        if (ro) memcpy(ro, orig_in, out_n * sizeof *ro);
    }

    /* Keep stock's browse record in g_memory_info as stock's own load would (the same file, the same
     * 0xd94 bytes, the same validity test), so a later stock save_memoryplay_info does not write it empty. */
    {
        unsigned char *mrec = calloc(1, QSAVE_MEMREC);
        if (mrec) {
            if (read_memory_from_file(mrec) == 1 && mrec[0x8] && mrec[0x208])
                memcpy((void *)G_MEMORY_INFO, mrec, QSAVE_MEMREC);
            free(mrec);
        }
    }
    *(int *)G_MEMORY_INFO = (int)h.type;
    seek = (*(volatile int *)MEMORY_PLAY == 2 || *(volatile unsigned char *)CAR_MODE) ? (int)h.elapsed : 0;
    mclSetStartSeekTime(seek);

    qs.saved_sum = want_sum;
    qs.have_sum = (unsigned char)(out_n == h.n);
    qs.dirty = (unsigned char)(out_n != h.n);
    qs.dirty_set = 0;
    qs.save_failed = 0;
    qs.saved_qhash = (out_n == h.n) ? qs_hash_deque(out, (int)h.type, ro, ro ? out_n : 0u) : 0u;
    qs.saved_pos = new_pos;
    qs.saved_raw_pos = (int)new_pos;
    qs.chg_pos = -1;
    qs.saved_elapsed = seek;
    qs.resume_wait = 1;
    qs.resume_elapsed = seek;
    {
        void *r = deque_at(out, new_pos);
        const char *rp = cc_str(r, REC_PATH);
        qs.resume_track = qs.saved_track =
            qs_hash_track(rp, (unsigned)strlen(rp) + 1u, I(r, REC_CUE_START), I(r, REC_CUE_END));
    }
    qs.stamp = qs.poll_stamp = time_now_ms();

    pod_shuffle_arm_restore(out_n, ro);

    free(parent);
    if (extra_dq) deque_destroy(extra_dq);
    free(lookup);
    deque_destroy(all);
    free(exists);
    free(miss);
    free(src);
    free(map);
    free(cues);
    free(paths);
    free(buf);
    return (int)new_pos;

fail:
    free(parent);
    if (extra_dq) deque_destroy(extra_dq);
    free(lookup);
    if (all) deque_destroy(all);
    free(exists);
    free(miss);
    free(src);
    free(map);
    free(cues);
    free(paths);
    free(buf);
    return refused ? -2 : -1;
}

/* Hook 51: memeory_startplayer (0x4e390c, called once by home_page_init at 0x536aa8). */
int qsave_restore(void *out) {
    int pos;
    if (home_off() || !qsave_enabled() || !out) return stock_memory_trampoline(out);
    pos = qs_restore_card(out);
    if (pos >= 0) return pos;
    deque_clear(out);
    if (pos == -2) return -1; /* (stock's own resume would load the refused file) */
    return stock_memory_trampoline(out);
}

/* Hook 52: save_memoryplay_info (0x4e3770, called by into_poweroff at 0x4e7750). */
int qsave_poweroff(void) {
    qsave_flush();
    return stock_savemem_trampoline();
}

/* Hook 53: device_reboot (0x4e78c8, Restart). Stock's reboot skips save_memoryplay_info; save first
 * so Restart preserves both our queue snapshot and stock's memoryfile fallback. */
int qsave_reboot(void) {
    if (qsave_enabled() && !home_off()) {
        if (mclGetPlayStatus() != 1)
            save_memoryplay_info();
        else
            qsave_flush();
    }
    return stock_reboot_trampoline();
}
