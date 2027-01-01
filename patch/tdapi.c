/* TIDAL data, worker thread, cache, covers, queue map and JIT stream playback (patch/tdapi.h; docs/modules/tidal.md).
 *
 * Follows patch/sbapi.c's detached-worker pattern: zero work at boot, one detached worker drains queued jobs
 * (prioritising playback URL resolution, then auth, then lists, then covers) and exits when idle.
 */
#include "offsets.inc"
#include "stock.h"
#include "common.h"
#include "home.h"
#include "i18n.h"
#include "fnv.h"
#include "m1job.h"
#include "net.h"
#include "sbnet.h"
#include "radio.h"
#include "tdapi.h"
#include "tdnet.h"

#define P(r, off) (*(char **)((char *)(r) + (off)))
#define TD_SLOTS 32
#define TD_STATS 48
#define TD_DETAIL_SLOTS 12 /* TIDAL's home alone reads six */
#define TD_URL_CACHE 8
#define TD_ACACHE_SLOTS 256
#define TD_CACHE_SIZE_DEF 1 /* 1 GB */
#define TD_CACHE_DELAY_MS 3000 /* wait 3 s after play start before background caching */
#define TD_PSTAR_SLOTS TD_SLOTS
#define TD_URL_TTL_MS 600000u /* 10 min URL cache for instant output reroute */
#define TD_SYNC_TTL_MS 300000u /* 5 min auto-sync freshness */
#define TD_DL_TRIES 5 /* failures in a row, without a byte more, before a download is given up */
#define TD_DL_RETRY_MS 2000u /* the wait after the first one; twice as long after each */
#define TD_IMAGES 128 /* My Mix and For You together */
#define TD_RETRY_MS 30000u /* least wait before a failed request is made again unasked */
#define TD_KEEP_PLAYLIST_S 300u /* a playlist may be edited on another device */
#define TD_KEEP_FEED_S 3600u /* mixes, feeds, genres and an artist's releases */
#define TD_MAX_TRACKS 2000
#define TD_PL_ADD_MAX 100
#define TD_MAX_ALBUMS 600
#define TD_MAX_ARTISTS 500
#define TD_MAX_PLAYLISTS 300
#define TD_FEED_ITEMS (TD_FEED_GROUPS * TD_GROUP_MAX)
#define TD_FEED_TRACKS (6 * TD_GROUP_MAX)
#define TD_FEED_PAGES 4 /* of For You: it has two */
#define TD_MAX_PAGES 20
#define TD_MAX_FAV_IDS 4000
#define TD_MAX_FAV_OTHER 1000
#define TD_MAX_SEARCH 50
#define TD_RECENT_MAX 12
#define TD_DL_QMAX 1024
#define TD_DL_MAX 2000
#define TD_LY_SLOTS 2
#define TD_PLAY_TICK_MS 50
#define TD_SKIP_MS 1000 /* a track that cannot play stays this long, so that its toast is seen */
#define TD_SKIP_MAX 20
#define TD_COV_BAD 8
#define TD_AWAKE_MS 1000
#define TD_AWAKE_GRACE_MS 5000u
#define TD_AUDIO_DIR CARD_DIR "/tidal/cache"
#define TD_DL_DIR CARD_DIR "/tidal/downloads"
#define TD_LYRICS_DIR CARD_DIR "/tidal/lyrics"
#define TD_DL_IDX CARD_DIR "/tidal/dl.idx"
#define TD_DLQ_IDX CARD_DIR "/tidal/dlq.idx"
#define TD_DLQ_MAGIC 0x31514454u /* TDQ1 */
#define TD_COL_IDX CARD_DIR "/tidal/col.idx"
#define TD_RECENT_IDX CARD_DIR "/tidal/recent.idx"

enum { SLOT_FREE = 0, SLOT_FILL, SLOT_WAIT, SLOT_RUN };
enum {
    TD_J_SYNC = 1,
    TD_J_ALBUM,
    TD_J_PLAYLIST,
    TD_J_ARTIST_ALBUMS,
    TD_J_ARTIST_TRACKS,
    TD_J_GENRES,
    TD_J_EXPLORE,
    TD_J_SEARCH,
    TD_J_STAR,
    TD_J_COVER,
    TD_J_AUTH_START,
    TD_J_AUTH_POLL,
    TD_J_REFRESH,
    TD_J_LOGOUT,
    TD_J_PLAYURL,
    TD_J_LYRICS,
    TD_J_RADIO,
    TD_J_CACHE,
    TD_J_ARTIST_SIMILAR,
    TD_J_MIX_ITEMS,
    TD_J_PL_ADD,
    TD_J_PL_DEL,
    TD_J_DL,
    TD_J_ARTIST_BIO,
    TD_J_ALBUM_REVIEW,
    TD_J_TRACK_CREDITS,
    TD_J_FEED,
    TD_J_PL_CREATE,
    TD_J_PL_RENAME,
    TD_J_PL_DELETE
};

typedef struct {
    volatile unsigned state;
    unsigned seq;
    int job, arg;
    char id[TD_ID];
    char term[128];
    unsigned ver;
    char *ids; /* TD_J_PL_ADD / TD_J_PL_CREATE: the tracks, "1,2,3"; the worker frees them after the job */
} td_slot_t;

typedef struct {
    int kind;
    unsigned key, at; /* at: time_now_ms of the last change (the retry backoff) */
    unsigned when; /* and the wall clock's: time_now_ms stands still in standby, where a list still gets old */
    volatile int state, code;
} td_stat_t;

typedef struct {
    int kind;
    unsigned key, lru, ver;
    td_tracks_t tracks;
    int total; /* totalNumberOfItems when truncated at TD_MAX_TRACKS (TD_K_PLAYLIST) */
    int part; /* TD_K_EXPLORE: the first page alone, there may be more */
    int cut; /* TD_K_MIX_ITEMS, TD_K_RADIO: fewer tracks than were asked for and TIDAL says there are */
    int *track_idx; /* original 0-based remote playlist index per track (TD_K_PLAYLIST) */
    char etag[96]; /* playlist ETag captured when TD_K_PLAYLIST was loaded */
    td_albums_t albums;
    td_artists_t artists;
    td_playlists_t playlists;
    td_feed_t feed;
    td_credits_t credits;
    char *bio_text;
    char bio_src[48];
    char picture[TD_COVER]; /* artist picture UUID from /artists/{id} (TD_K_ARTIST_ALBUMS) */
} td_detail_t;

typedef struct {
    td_track_t t;
    char file[64];
    unsigned size; /* exact file byte size for startup/playback integrity verification */
} td_dl_ent_t;

typedef struct {
    td_track_t t;
    unsigned char state; /* 0 free, TD_DL_WAIT, TD_DL_ACTIVE */
    int pct;
} td_dl_q_t;

typedef struct {
    char id[TD_ID];
    char *text;
    unsigned n, lru;
} td_ly_slot_t;

typedef struct { /* what a queue record has no field for; its texts are the record's own */
    int rec;
    char id[TD_ID], album_id[TD_ID], artist_id[TD_ID], cover[TD_COVER];
    unsigned seconds;
    unsigned char hires;
} td_qmap_t;

typedef struct {
    char id[TD_ID];
    char url[TD_URL];
    int quality;
    unsigned at;
    td_stream_info_t info;
} td_ucache_t;

typedef struct {
    char id[TD_ID];
    int pending;
    unsigned char kind, confirmed;
} td_pstar_t;

static struct {
    volatile int lock, busy, net;
    int loaded, signed_in, quality, dl_quality, was_wifi;
    td_conf_t conf;
    td_auth_dev_t dev;
    volatile unsigned gen, rows, cgen, seq, stat_next, sync_at, detail_lru;
    td_slot_t q[TD_SLOTS];
    td_stat_t st[TD_STATS];
    /* Collection caches */
    td_tracks_t col_tracks;
    int col_tracks_total;
    td_albums_t col_albums;
    td_artists_t col_artists;
    td_playlists_t col_playlists;
    char (*fav_ids[TD_FAV_KINDS])[TD_ID];
    int fav_n[TD_FAV_KINDS], fav_cap[TD_FAV_KINDS];
    td_pstar_t pstar[TD_PSTAR_SLOTS];
    /* Genres & Mixes caches */
    td_genres_t genres;
    /* Recent activity (newest first, persisted on SD card) */
    td_recent_t recent[TD_RECENT_MAX];
    int recent_n;
    /* Offline downloads (pinned on SD card, never LRU-evicted) */
    td_dl_ent_t *dl_done;
    int dl_done_n, dl_done_cap, dl_loaded;
    unsigned dl_sig[2]; /* dl.idx as last read or written: its size and time (td_dl_moved) */
    int dl_sig_ok;
    int dlq_loaded; /* dlq.idx was read: until then nothing is queued, or the write would replace what is in it */
    td_dl_q_t *dl_q;
    volatile int dlq_dirty; /* dlq.idx is behind the queue (td_dlq_save) */
    tdn_part_t dl_part;
    td_dl_q_t *dl_paused; /* under td.lock: only this waiting slot can discard the worker's partial file */
    m1_cancel_t dl_stop; /* stop the transfer; whether it was cancelled is what its queue slot says */
    volatile int dl_failed; /* for the next td_awake_tick's toast */
    int dl_tries; /* the worker's: failures of the waiting download since it last got further, and how far that was */
    long long dl_tried_at;
    volatile unsigned dl_retry_at; /* time_now_ms, 0: at once. td_awake_tick starts the worker again */
    td_dash_t *dl_dash; /* the worker's: the manifest of the Hi-Res download under way, so that each cover or page that
                         * cuts it off does not cost another playbackinfo request (TIDAL limits those) */
    char dl_dash_id[TD_ID];
    unsigned dl_dash_when;
    volatile unsigned dl_gen, dl_done_gen;
    unsigned cov_bad[TD_COV_BAD], cov_bad_at; /* covers that did not come */
    struct {
        unsigned key;
        char *url;
    } img[TD_IMAGES]; /* the addresses behind the TD_IMAGE_ID covers; only the worker looks here */
    unsigned img_at;
    /* Search cache */
    volatile unsigned search_done, search_seq, search_done_seq;
    char search_want[64];
    td_tracks_t sr_tracks;
    td_albums_t sr_albums;
    td_artists_t sr_artists;
    td_playlists_t sr_playlists;
    /* Detail / Explore LRU cache */
    td_detail_t detail[TD_DETAIL_SLOTS];
    /* Queue map (committed + pending undo) */
    td_qmap_t *map, *prev_map;
    int map_n, map_cap, prev_n, prev_cap;
    int rid_next, active;
    /* JIT stream URL resolve state */
    td_ucache_t ucache[TD_URL_CACHE];
    volatile int p_busy, p_done, p_code, p_fail;
    int p_resume, p_paused;
    unsigned p_seq, p_timer, awake, awake_until;
    unsigned skip_timer;
    int skip_n; /* tracks skipped in a row */
    int save_pos, save_paused; /* an output change under a TIDAL track: td_save_stop to td_save_start */
    int p_file; /* the player was started on a file of ours, not on a stream */
    char save_id[TD_ID];
    char p_id[TD_ID];
    char p_url[TD_URL];
    int p_q; /* the quality p_url and p_info were asked for: td.quality may be another by now */
    td_stream_info_t p_info;
    char cov_dir[64];
    /* Current + prefetched next track lyrics (2 slots): under the lock */
    td_ly_slot_t ly[TD_LY_SLOTS];
    unsigned ly_lru;
    volatile unsigned ly_gen;
    /* Background audio cache & next-track prefetch */
    m1_cancel_t cache_stop; /* a request goes first: ends the prefetch that runs, not one that waits */
    m1_cancel_t cache_drop; /* not wanted any more: ends every prefetch asked for before, also one that waits */
    int acache_ready, c_q;
    unsigned *acache_set;
    int acache_n, acache_cap;
    unsigned c_timer;
    char c_id[TD_ID], c_next_id[TD_ID];
    /* Server-confirmed playlist mutation toasts (FIFO ring delivered on UI thread via timer) */
    unsigned char mut_q[8];
    int mut_head, mut_tail;
    unsigned mut_timer, mut_until, pl_ver_seq;
    int row_offline, row_card;
    volatile int cache_size; /* tda_cache_size_get's, plus 1; 0: not read yet */
    volatile int pruning, prune_seq; /* prune_seq: a size was chosen */
} td __attribute__((section(".scratch")));

static void td_lock(void) {
    while (__sync_lock_test_and_set(&td.lock, 1)) {
    }
}
static void td_unlock(void) { __sync_lock_release(&td.lock); }

/* Same zero-initialized MIPS pthread mutex as scrobble.c. Manifest writers hold it through
 * commit or rollback. Take it before td.lock, and never wait for card I/O under td.lock. */
static unsigned td_dl_mutex[8] __attribute__((section(".scratch"), aligned(8)));
static void td_dl_io_lock(void) { pthread_mutex_lock(td_dl_mutex); }
static void td_dl_io_unlock(void) { pthread_mutex_unlock(td_dl_mutex); }

static unsigned td_hash(const char *s) { return m1_fnv(FNV_SEED, s ? s : ""); }

/* The rows of a list may have changed; td_mark: only how they look (a star), so that no page reads its list again. */
static void td_mark(void) {
    __sync_synchronize();
    ++td.gen;
}

static void td_bump(void) {
    ++td.rows;
    td_mark();
}

static void td_cbump(void) {
    __sync_synchronize();
    ++td.cgen;
}

static int td_net_ready(void) {
    if (!td.net) td.net = net_init();
    return td.net;
}

static void td_col_load_disk(unsigned uid);
static void td_col_save_disk(void);
static void td_recent_load_disk(unsigned uid);
static void td_dl_ensure_loaded(void);
static void td_dl_bump(void) {
    __sync_synchronize();
    ++td.dl_gen;
    td_mark();
}

/* The finished downloads changed, not only what the queue shows. */
static void td_dl_bump_done(void) {
    __sync_synchronize();
    ++td.dl_done_gen;
    td_dl_bump();
}

static void td_ensure_loaded(void) {
    int dq;
    if (td.loaded) return;
    td.loaded = 1;
    td.signed_in = tdn_conf_load(&td.conf) > 0;
    td.quality = tdn_quality_load();
    dq = set_read(TD_DL_Q_FILE, 's');
    td.dl_quality = dq >= '0' && dq < '0' + TD_Q_COUNT ? dq - '0' : TD_DQ_SAME;
    if (td.signed_in) {
        td_col_load_disk(td.conf.user_id);
        td_recent_load_disk(td.conf.user_id);
    }
    td_dl_ensure_loaded();
}

static int td_ucache_find(const char *id, int quality, char *out, unsigned cap);
static void td_sched_cache(const char *track_id);
static void td_ucache_drop(const char *id);
static void td_ucache_put(const char *id, int quality, const char *url, const td_stream_info_t *info);
static void td_save_conf_from_worker(const td_conf_t *c, int signed_in);
static void td_run_cache(td_conf_t *c, sbn_sink_t *sink, const td_slot_t *s);
static void td_run_dl(td_conf_t *c, sbn_sink_t *sink);
static int td_prio(int job);
static int td_job_waiting(int job);
static void td_run_lyrics(td_conf_t *c, sbn_sink_t *sink, const char *id);
static int td_enqueue(int job, int stat_kind, const char *stat_key, const char *id, int arg, const char *term);
static void td_awake_arm(void);
static const char *td_cc(const td_conf_t *c);
static void td_save_conf_from_worker(const td_conf_t *c, int signed_in);
static void *td_shrink(void *buf, int n, unsigned elem_sz);

static const char *td_dl_dir(void) {
    if (!m1_card_mounted()) return (const char *)0;
    mkdir(CARD_DIR, 0755);
    mkdir(CARD_DIR "/tidal", 0755);
    mkdir(TD_DL_DIR, 0755);
    return TD_DL_DIR;
}

static const char *td_audio_dir(void) {
    if (!m1_card_mounted()) return (const char *)0;
    mkdir(CARD_DIR, 0755);
    mkdir(CARD_DIR "/tidal", 0755);
    mkdir(TD_AUDIO_DIR, 0755);
    return TD_AUDIO_DIR;
}

static unsigned td_acache_key_hash(const char *id, int q) {
    char key[TD_ID + 8];
    if (!id || !id[0]) return 0;
    snprintf(key, sizeof key, "%s_q%d", id, q);
    return m1_fnv(FNV_SEED, key) | 1u;
}

static unsigned td_acache_name_hash(const char *name) {
    unsigned n = strlen(name), cut = 0;
    char stem[TD_ID + 8];
    if (n > 5 && !strcmp(name + n - 5, ".flac"))
        cut = n - 5;
    else if (n > 4 && !strcmp(name + n - 4, ".m4a"))
        cut = n - 4;
    else
        return 0;
    if (!cut || cut >= sizeof stem) return 0;
    memcpy(stem, name, cut);
    stem[cut] = 0;
    return m1_fnv(FNV_SEED, stem) | 1u;
}

/* No limit of its own: the size setting and the card's folder are. A song left out could not be played offline. */
static void td_acache_add_locked(unsigned h) {
    int i, empty = -1;
    if (!h) return;
    for (i = 0; i < td.acache_n; ++i) {
        if (td.acache_set[i] == h) return;
        if (!td.acache_set[i] && empty < 0) empty = i;
    }
    if (empty >= 0) {
        td.acache_set[empty] = h;
        return;
    }
    if (td.acache_n >= td.acache_cap) {
        int ncap = td.acache_cap ? td.acache_cap * 2 : TD_ACACHE_SLOTS;
        unsigned *nv;
        nv = (unsigned *)calloc((unsigned)ncap, sizeof *nv);
        if (!nv) return;
        if (td.acache_set && td.acache_n > 0) memcpy(nv, td.acache_set, (unsigned)td.acache_n * sizeof *nv);
        free(td.acache_set);
        td.acache_set = nv;
        td.acache_cap = ncap;
    }
    td.acache_set[td.acache_n++] = h;
}

static void td_acache_del_locked(unsigned h) {
    int i;
    if (!h || !td.acache_set) return;
    for (i = 0; i < td.acache_n; ++i)
        if (td.acache_set[i] == h) td.acache_set[i] = 0;
}

static int td_errno_absent(void) {
    int e = *__errno_location();
    return e == 2 /* ENOENT */ || e == 20 /* ENOTDIR */;
}

static void td_acache_ensure_scanned(void) {
    void *d;
    char *ent;
    if (td.acache_ready || !m1_card_mounted()) return;
    td.acache_ready = 1;
    d = opendir(TD_AUDIO_DIR);
    if (!d) {
        if (!td_errno_absent()) td.acache_ready = 0; /* the card may read again later */
        return;
    }
    for (*__errno_location() = 0; (ent = readdir(d)) != (char *)0; *__errno_location() = 0) {
        unsigned h = td_acache_name_hash(ent + 11);
        if (h) {
            td_lock();
            td_acache_add_locked(h);
            td_unlock();
        }
    }
    if (*__errno_location()) td.acache_ready = 0;
    closedir(d);
}

static int td_audio_index_has(const char *id) {
    unsigned h = td_acache_key_hash(id, td.quality);
    int i, hit = 0;
    if (!h) return 0;
    td_lock();
    for (i = 0; i < td.acache_n; ++i)
        if (td.acache_set[i] == h) {
            hit = 1;
            break;
        }
    td_unlock();
    return hit;
}

int tda_audio_cached(const char *id) {
    if (!id || !id[0] || !m1_card_mounted()) return 0;
    td_ensure_loaded();
    td_acache_ensure_scanned();
    return td_audio_index_has(id);
}

enum { TD_AF_CORRUPT = 0, TD_AF_OK = 1, TD_AF_IOERR = -1 };

static long td_file_size(const char *path) {
    int fd = open(path, O_RDONLY, 0);
    long sz;
    if (fd < 0) return -1;
    sz = lseek(fd, 0, 2);
    close(fd);
    return sz;
}

static int td_audio_file_valid(const char *path, unsigned expect_size, long *size_out) {
    unsigned char hdr[42];
    int fd, got = 0, r;
    long sz;
    if (size_out) *size_out = -1;
    if (!path || !path[0]) return TD_AF_CORRUPT;
    fd = open(path, O_RDONLY, 0);
    if (fd < 0) return td_errno_absent() ? TD_AF_CORRUPT : TD_AF_IOERR;
    sz = lseek(fd, 0, 2);
    if (sz < 0) {
        close(fd);
        return TD_AF_IOERR;
    }
    if (sz < 4096 || (expect_size > 0 && sz != (long)expect_size)) {
        close(fd);
        return TD_AF_CORRUPT;
    }
    if (lseek(fd, 0, 0) < 0) {
        close(fd);
        return TD_AF_IOERR;
    }
    while (got < (int)sizeof hdr) {
        r = read(fd, hdr + got, (unsigned)((int)sizeof hdr - got));
        if (r <= 0) break;
        got += r;
    }
    close(fd);
    if (got < (int)sizeof hdr) return TD_AF_IOERR; /* sz >= 4096 already verified: short read / error is I/O */
    if (size_out) *size_out = sz;
    {
        unsigned plen = (unsigned)strlen(path);
        int is_flac = plen >= 5u && !strcmp(path + plen - 5u, ".flac");
        return tdp_audio_header_ok(hdr, (unsigned)got, is_flac) ? TD_AF_OK : TD_AF_CORRUPT;
    }
}

static const char *td_lyrics_dir(void) {
    if (!m1_card_mounted()) return (const char *)0;
    mkdir(CARD_DIR, 0755);
    mkdir(CARD_DIR "/tidal", 0755);
    mkdir(TD_LYRICS_DIR, 0755);
    return TD_LYRICS_DIR;
}

void tda_lyrics_file(const char *id, char *out, unsigned cap) { snprintf(out, cap, "%s/%s.lrc", TD_LYRICS_DIR, id); }

void tda_cover_file(const char *uuid, char *out, unsigned cap) {
    snprintf(out, cap, "%s/%08x.jpg", TD_COV_DIR_CARD, td_hash(uuid));
}

void tda_ensure_dir(void) {
    if (!m1_card_mounted()) return;
    mkdir(CARD_DIR, 0755);
    mkdir(CARD_DIR "/tidal", 0755);
}

static void td_lyrics_save_disk(const char *id, const char *text, unsigned n) {
    char path[160], tmp[168];
    const char *dir;
    if (!id || !id[0] || !text || !n || !(dir = td_lyrics_dir())) return;
    snprintf(path, sizeof path, "%s/%s.lrc", dir, id);
    snprintf(tmp, sizeof tmp, "%s.tmp", path);
    (void)m1_save_as(path, tmp, 0644, text, n);
}

static char *td_lyrics_load_disk(const char *id, unsigned *n_out) {
    char path[160], *buf;
    long sz;
    int fd;
    if (n_out) *n_out = 0;
    if (!id || !id[0] || !m1_card_mounted()) return (char *)0;
    snprintf(path, sizeof path, "%s/%s.lrc", TD_LYRICS_DIR, id);
    sz = td_file_size(path);
    if (sz <= 0 || sz > 65536) return (char *)0;
    buf = (char *)calloc(1, (unsigned)sz + 1u);
    if (!buf) return (char *)0;
    fd = open(path, O_RDONLY, 0);
    if (fd < 0 || read(fd, buf, (unsigned)sz) != sz) {
        if (fd >= 0) close(fd);
        free(buf);
        return (char *)0;
    }
    close(fd);
    buf[sz] = 0;
    if (n_out) *n_out = (unsigned)sz;
    return buf;
}

static const char *td_cov_dir(void);

int tda_audio_path(const char *id, int quality, char *out, unsigned cap) {
    static const char *const ext[2] = {"flac", "m4a"};
    int i;
    if (out && cap) out[0] = 0;
    if (!id || !id[0] || !out || cap < 64 || !m1_card_mounted()) return 0;
    for (i = 0; i < 2; ++i) {
        snprintf(out, cap, "%s/%s_q%d.%s", TD_AUDIO_DIR, id, quality, ext[i]);
        if (td_audio_file_valid(out, 0, (long *)0) == TD_AF_OK) return 1;
    }
    out[0] = 0;
    return 0;
}

static unsigned td_stat_size_mtime(const char *path, unsigned *mtime_out) {
    unsigned st[40], sz = 0;
    long fsz;
    if (mtime_out) *mtime_out = 0;
    memset(st, 0, sizeof st);
    if (__xstat(3, path, st) == 0) {
        sz = st[0x30 / 4];
        if (mtime_out) *mtime_out = st[0x40 / 4];
    }
    if (!sz && (fsz = td_file_size(path)) > 0) sz = (unsigned)fsz;
    return sz;
}

int tda_cache_stats(unsigned *kb_out, int *count_out) {
    void *d;
    char *ent, full[160];
    unsigned kb = 0;
    int cnt = 0, ok;
    if (kb_out) *kb_out = 0;
    if (count_out) *count_out = 0;
    if (!m1_card_mounted()) return 1;
    d = opendir(TD_AUDIO_DIR);
    if (!d) return td_errno_absent();
    for (*__errno_location() = 0; (ent = readdir(d)) != (char *)0; *__errno_location() = 0) {
        const char *name = ent + 11;
        unsigned sz;
        if (!td_acache_name_hash(name)) continue;
        snprintf(full, sizeof full, "%s/%s", TD_AUDIO_DIR, name);
        sz = td_stat_size_mtime(full, (unsigned *)0);
        if (sz) kb += (sz + 1023u) / 1024u, ++cnt;
    }
    ok = !*__errno_location();
    closedir(d);
    if (kb_out) *kb_out = kb;
    if (count_out) *count_out = cnt;
    return ok;
}

/* A cached file goes: 1 it is gone, 0 the card kept it, and then it still counts as cached. */
static int td_cache_unlink(const char *name) {
    char full[160];
    snprintf(full, sizeof full, "%s/%s", TD_AUDIO_DIR, name);
    return unlink(full) == 0 || td_errno_absent();
}

int tda_cache_clear(void) {
    void *d;
    char *ent;
    int ok = 1;
    m1_cancel_bump(&td.cache_drop);
    if (!m1_card_mounted()) return 0;
    d = opendir(TD_AUDIO_DIR);
    if (!d) return td_errno_absent();
    for (*__errno_location() = 0; (ent = readdir(d)) != (char *)0; *__errno_location() = 0) {
        const char *name = ent + 11;
        if (name[0] == '.' && (!name[1] || (name[1] == '.' && !name[2]))) continue;
        if (!td_cache_unlink(name)) {
            ok = 0;
            continue;
        }
        td_lock();
        td_acache_del_locked(td_acache_name_hash(name));
        td_unlock();
    }
    if (*__errno_location()) ok = 0;
    closedir(d);
    td_mark();
    return ok;
}

typedef struct {
    char name[64];
    unsigned kb, mtime;
} td_cent_t;

/* The songs the player has the cached files of, which eviction leaves: the playing one and the one handed to it ahead. The
 * mutex is held from the choice of a file until it is gone, so that a song is noted either before the choice or after. */
static char td_keep[2][TD_ID] __attribute__((section(".scratch")));
static unsigned td_keep_mutex[8] __attribute__((section(".scratch"), aligned(8)));

/* Before the song's file is looked for. "": none (for the playing one: no more TIDAL). */
static void td_keep_song(int ahead, const char *id) {
    pthread_mutex_lock(td_keep_mutex);
    if (!ahead) td_keep[1][0] = 0;
    td_str_copy(td_keep[ahead], sizeof td_keep[ahead], id);
    pthread_mutex_unlock(td_keep_mutex);
}

/* In any quality: the setting may have changed since the song started. */
static int td_kept(const char *name) {
    int i;
    for (i = 0; i < 2; ++i) {
        unsigned n = (unsigned)strlen(td_keep[i]);
        if (n && sbn_prefix(name, td_keep[i]) && name[n] == '_') return 1;
    }
    return 0;
}

/* TIDAL's worker and td_prune_main: one at a time, or each would delete for the files the other has counted too. */
static unsigned td_prune_mutex[8] __attribute__((section(".scratch"), aligned(8)));

static void td_cache_prune_locked(void) {
    void *d;
    char *ent, full[160];
    td_cent_t *v;
    int n = 0, cap = TD_ACACHE_SLOTS, i;
    unsigned total_kb = 0;
    if (!m1_card_mounted()) return;
    v = (td_cent_t *)calloc((unsigned)cap, sizeof *v);
    if (!v) return;
    d = opendir(TD_AUDIO_DIR);
    if (d) {
        while ((ent = readdir(d)) != (char *)0) {
            const char *name = ent + 11;
            unsigned sz, mt = 0;
            if (!td_acache_name_hash(name)) continue;
            snprintf(full, sizeof full, "%s/%s", TD_AUDIO_DIR, name);
            sz = td_stat_size_mtime(full, &mt);
            if (!sz) continue;
            if (n >= cap) {
                int ncap = cap * 2;
                td_cent_t *nv = (td_cent_t *)calloc((unsigned)ncap, sizeof *nv);
                if (!nv) break;
                memcpy(nv, v, (unsigned)n * sizeof *nv);
                free(v);
                v = nv;
                cap = ncap;
            }
            td_str_copy(v[n].name, sizeof v[n].name, name);
            v[n].kb = (sz + 1023u) / 1024u;
            v[n].mtime = mt;
            total_kb += v[n].kb;
            ++n;
        }
        closedir(d);
    }
    while (total_kb > (unsigned)tda_cache_mb(tda_cache_size_get()) * 1024u) {
        int pick = -1, gone = 0;
        pthread_mutex_lock(td_keep_mutex);
        for (i = 0; i < n; ++i)
            if (v[i].name[0] && (pick < 0 || v[i].mtime < v[pick].mtime) && !td_kept(v[i].name)) pick = i;
        if (pick >= 0) gone = td_cache_unlink(v[pick].name);
        pthread_mutex_unlock(td_keep_mutex);
        if (pick < 0) break;
        if (gone) {
            td_lock();
            td_acache_del_locked(td_acache_name_hash(v[pick].name));
            td_unlock();
            total_kb = total_kb > v[pick].kb ? total_kb - v[pick].kb : 0;
        }
        v[pick].name[0] = 0;
    }
    free(v);
}

static void td_cache_prune(void) {
    pthread_mutex_lock(td_prune_mutex);
    td_cache_prune_locked();
    pthread_mutex_unlock(td_prune_mutex);
}

int tda_cache_mb(int i) { return i >= 0 && i < TD_CACHE_SIZES ? 512 << i : 512 << TD_CACHE_SIZE_DEF; }

int tda_cache_size_get(void) {
    if (!td.cache_size) {
        int v = set_read(TD_CACHE_SIZE_FILE, '0' + TD_CACHE_SIZE_DEF) - '0';
        /* (a size chosen since the file was read stays) */
        (void)__sync_bool_compare_and_swap(&td.cache_size, 0,
                                           (v >= 0 && v < TD_CACHE_SIZES ? v : TD_CACHE_SIZE_DEF) + 1);
    }
    return td.cache_size - 1;
}

int tda_cache_pruning(void) { return td.pruning; }

static void *td_prune_main(void *arg) {
    int seq;
    (void)arg;
    do { /* a size chosen after the last file went, but before pruning was 0, has no thread of its own */
        seq = td.prune_seq;
        td_cache_prune();
        td_mark();
        __sync_synchronize();
        td.pruning = 0;
        __sync_synchronize();
    } while (seq != td.prune_seq && __sync_bool_compare_and_swap(&td.pruning, 0, 1));
    return (void *)0;
}

int tda_cache_size_set(int i) {
    int was = tda_cache_size_get();
    unsigned long th = 0;
    if (i < 0 || i >= TD_CACHE_SIZES) return -1;
    if (i == was) return 0;
    if (home_set_digit(TD_CACHE_SIZE_FILE, i, TD_CACHE_SIZES - 1) < 0) return -1;
    td.cache_size = i + 1;
    ++td.prune_seq;
    if (i > was || !__sync_bool_compare_and_swap(&td.pruning, 0, 1)) return 0; /* (td_prune_main) */
    if (pthread_create(&th, (const void *)0, td_prune_main, (void *)0))
        td.pruning = 0; /* the next cached song does it */
    else
        pthread_detach(th);
    return 0;
}

static void td_dl_dash_drop(void) {
    free(td.dl_dash);
    td.dl_dash = (td_dash_t *)0;
}

static td_dash_t *td_dl_dash_take(const char *tid) {
    td_dash_t *d = td.dl_dash;
    if (!d) return d;
    td.dl_dash = (td_dash_t *)0;
    if (!strcmp(td.dl_dash_id, tid) && (unsigned)time_now_ms() - td.dl_dash_when < TD_URL_TTL_MS) return d;
    free(d);
    return (td_dash_t *)0;
}

/* Fetch a track's audio file into dir as <tid>_q<q>.<flac|m4a>; uses HI_RES_LOSSLESS DASH->FLAC when quality is
 * TD_Q_HIRES, falling back to BTS LOSSLESS. Returns 1 ok, 0 aborted, -1 an error that may pass, -2 refused by TIDAL;
 * writes final filename to fname_out. */
static int td_fetch_audio_file(td_conf_t *c, sbn_sink_t *sink, const char *tid, int q, const char *dir, char *fname_out,
                               unsigned fname_cap, const m1_ctok_t *cancel, tdn_prog_fn prog, void *prog_user,
                               tdn_part_t *part) {
    char url[TD_URL], path[160];
    td_stream_info_t info;
    const char *ext;
    int refreshed = 0, r;
    if (fname_out && fname_cap) fname_out[0] = 0;
    if (!tid || !tid[0] || !dir) return -1;
    if (m1_ctok_cancelled(cancel)) return 0;
    memset(&info, 0, sizeof info);
    if (q == TD_Q_HIRES) {
        td_dash_t *dash = part ? td_dl_dash_take(tid) : (td_dash_t *)0;
        int known = dash != (td_dash_t *)0;
        if (known || (dash = (td_dash_t *)calloc(1, sizeof *dash)) != (td_dash_t *)0) {
            if (known)
                r = 2;
            else
                r = tdn_playback_hires(c, tid, sink, url, sizeof url, dash, &info, &refreshed, cancel);
            if (refreshed) td_save_conf_from_worker(c, 1);
            if (r == 2) {
                if (!known) td.dl_dash_when = part ? (unsigned)time_now_ms() : td.dl_dash_when;
                snprintf(path, sizeof path, "%s/%s_q%d.flac", dir, tid, q);
                r = tdn_download_dash_flac(dash, path, dir, cancel, prog, prog_user, part, sink->conn);
                if (part && r == 0)
                    td.dl_dash = dash, td_str_copy(td.dl_dash_id, sizeof td.dl_dash_id, tid);
                else
                    free(dash);
                if (r == 1) {
                    if (fname_out && fname_cap) snprintf(fname_out, fname_cap, "%s_q%d.flac", tid, q);
                    return 1;
                }
                return r;
            }
            free(dash);
            if (r == 1 && url[0]) {
                td_ucache_put(tid, q, url, &info);
                ext = !strcmp(info.codec, "AAC") ? "m4a" : "flac";
                snprintf(path, sizeof path, "%s/%s_q%d.%s", dir, tid, q, ext);
                r = tdn_download_audio_prog(url, path, dir, cancel, prog, prog_user, part, sink->conn);
                if (r < 0) td_ucache_drop(tid);
                if (r == 1 && fname_out && fname_cap) snprintf(fname_out, fname_cap, "%s_q%d.%s", tid, q, ext);
                return r;
            }
        }
    }
    if (m1_ctok_cancelled(cancel)) return 0; /* (the Hi-Res request may have taken its whole time-out) */
    if (!td_ucache_find(tid, q, url, sizeof url)) {
        r = tdn_playback_info(c, tid, q, sink, url, sizeof url, &info, &refreshed, cancel);
        if (refreshed) td_save_conf_from_worker(c, 1);
        if (r == TD_NOTFOUND) return -2;
        if (r != TD_OK || !url[0]) return m1_ctok_cancelled(cancel) ? 0 : -1;
        td_ucache_put(tid, q, url, &info);
    } else {
        (void)tda_stream_info(tid, &info);
    }
    if (m1_ctok_cancelled(cancel)) return 0;
    ext = (!strcmp(info.codec, "AAC") || q < TD_Q_LOSSLESS) ? "m4a" : "flac";
    if (!info.codec[0] && (strstr(url, ".mp4") || strstr(url, ".m4a"))) ext = "m4a";
    snprintf(path, sizeof path, "%s/%s_q%d.%s", dir, tid, q, ext);
    r = tdn_download_audio_prog(url, path, dir, cancel, prog, prog_user, part, sink->conn);
    if (r < 0) td_ucache_drop(tid); /* (it may be the address: the next try asks for a new one) */
    if (r == 1 && fname_out && fname_cap) snprintf(fname_out, fname_cap, "%s_q%d.%s", tid, q, ext);
    return r;
}

static void td_cache_one(td_conf_t *c, sbn_sink_t *sink, const char *tid, int q, const m1_ctok_t *cancel) {
    char path[160];
    const char *dir;
    if (m1_ctok_cancelled(cancel) || !tid || !tid[0] || get_wifisignal() <= 0) return;
    if (tda_dl_path(tid, path, sizeof path) || tda_audio_path(tid, q, path, sizeof path)) return;
    if (!(dir = td_audio_dir())) return;
    if (td_fetch_audio_file(c, sink, tid, q, dir, (char *)0, 0, cancel, (tdn_prog_fn)0, (void *)0, (tdn_part_t *)0) ==
        1) {
        td_lock();
        td_acache_add_locked(td_acache_key_hash(tid, q));
        td_unlock();
        td_cache_prune();
        td_mark();
    }
}

static int td_ly_has_locked(const char *id) {
    int i;
    for (i = 0; i < TD_LY_SLOTS; ++i)
        if (td.ly[i].id[0] && !strcmp(td.ly[i].id, id)) return i;
    return -1;
}

static void td_run_cache(td_conf_t *c, sbn_sink_t *sink, const td_slot_t *s) {
    const char *cur_id = s->id, *next_id = s->term;
    int q = s->arg;
    m1_ctok_t cancel;
    /* td_enqueue_ver cancels after its slot is waiting: token first and slots second, none is missed. */
    m1_ctok_init(&cancel, &td.cache_stop);
    m1_ctok_attach(&cancel, &td.cache_drop);
    cancel.pmine = s->ver; /* as it was when the prefetch was asked for (td_cache_tick) */
    __sync_synchronize();
    if (td_job_waiting(TD_J_CACHE)) return;
    td_cache_one(c, sink, cur_id, q, &cancel);
    if (!m1_ctok_cancelled(&cancel) && next_id && next_id[0] && strcmp(next_id, cur_id) != 0) {
        int have_ly;
        td_cache_one(c, sink, next_id, q, &cancel);
        td_lock();
        have_ly = td_ly_has_locked(next_id) >= 0;
        td_unlock();
        if (!m1_ctok_cancelled(&cancel) && !have_ly) {
            int slot = 0, i;
            char *old;
            td_lock();
            for (i = 0; i < TD_LY_SLOTS; ++i)
                if (!td.ly[i].id[0] || strcmp(td.ly[i].id, cur_id) != 0) {
                    slot = i;
                    break;
                }
            old = td.ly[slot].text;
            td_str_copy(td.ly[slot].id, sizeof td.ly[slot].id, next_id);
            td.ly[slot].text = (char *)0, td.ly[slot].n = 0, td.ly[slot].lru = ++td.ly_lru;
            td_unlock();
            free(old);
            td_run_lyrics(c, sink, next_id);
        }
    }
}

/* ---- Disk persistence for Collection (col.idx), Recent Activity (recent.idx) and Offline Downloads (dl.idx) ---- */

typedef struct {
    unsigned magic, uid;
    int tn, an, arn, pn, fn[TD_FAV_KINDS];
} td_col_hdr_t;

static void td_col_save_disk(void) {
    td_col_hdr_t h;
    unsigned total = sizeof h, off = sizeof h;
    unsigned char *buf;
    int k;
    if (!m1_card_mounted()) return;
    mkdir(CARD_DIR, 0755);
    mkdir(CARD_DIR "/tidal", 0755);
    td_lock();
    memset(&h, 0, sizeof h);
    h.magic = 0x31434454u; /* "TDC1" */
    h.uid = td.conf.user_id;
    h.tn = td.col_tracks.n > TD_MAX_TRACKS ? TD_MAX_TRACKS : td.col_tracks.n;
    h.an = td.col_albums.n > TD_MAX_ALBUMS ? TD_MAX_ALBUMS : td.col_albums.n;
    h.arn = td.col_artists.n > TD_MAX_ARTISTS ? TD_MAX_ARTISTS : td.col_artists.n;
    h.pn = td.col_playlists.n > TD_MAX_PLAYLISTS ? TD_MAX_PLAYLISTS : td.col_playlists.n;
    for (k = 0; k < TD_FAV_KINDS; ++k) {
        int cap = k == TD_FAV_TRACK ? TD_MAX_FAV_IDS : TD_MAX_FAV_OTHER;
        h.fn[k] = td.fav_n[k] > cap ? cap : td.fav_n[k];
    }
    total += (unsigned)h.tn * sizeof(td_track_t) + (unsigned)h.an * sizeof(td_album_t) +
             (unsigned)h.arn * sizeof(td_artist_t) + (unsigned)h.pn * sizeof(td_playlist_t);
    for (k = 0; k < TD_FAV_KINDS; ++k) total += (unsigned)h.fn[k] * TD_ID;
    buf = (unsigned char *)calloc(1, total);
    if (buf) {
        memcpy(buf, &h, sizeof h);
        if (h.tn > 0 && td.col_tracks.v) {
            memcpy(buf + off, td.col_tracks.v, (unsigned)h.tn * sizeof(td_track_t));
            off += (unsigned)h.tn * sizeof(td_track_t);
        }
        if (h.an > 0 && td.col_albums.v) {
            memcpy(buf + off, td.col_albums.v, (unsigned)h.an * sizeof(td_album_t));
            off += (unsigned)h.an * sizeof(td_album_t);
        }
        if (h.arn > 0 && td.col_artists.v) {
            memcpy(buf + off, td.col_artists.v, (unsigned)h.arn * sizeof(td_artist_t));
            off += (unsigned)h.arn * sizeof(td_artist_t);
        }
        if (h.pn > 0 && td.col_playlists.v) {
            memcpy(buf + off, td.col_playlists.v, (unsigned)h.pn * sizeof(td_playlist_t));
            off += (unsigned)h.pn * sizeof(td_playlist_t);
        }
        for (k = 0; k < TD_FAV_KINDS; ++k)
            if (h.fn[k] > 0 && td.fav_ids[k]) {
                memcpy(buf + off, td.fav_ids[k], (unsigned)h.fn[k] * TD_ID);
                off += (unsigned)h.fn[k] * TD_ID;
            }
    }
    td_unlock();
    if (buf) {
        (void)m1_save_as(TD_COL_IDX, TD_COL_IDX ".tmp", 0644, buf, total);
        free(buf);
    }
}

static void td_col_load_disk(unsigned uid) {
    td_col_hdr_t h;
    long sz;
    int fd, k, ok = 1;
    unsigned expect, off = sizeof h;
    unsigned char *buf;
    td_track_t *tv = (td_track_t *)0;
    td_album_t *av = (td_album_t *)0;
    td_artist_t *arv = (td_artist_t *)0;
    td_playlist_t *pv = (td_playlist_t *)0;
    char (*fv[TD_FAV_KINDS])[TD_ID] = {(char (*)[TD_ID])0};
    if (!m1_card_mounted()) return;
    sz = td_file_size(TD_COL_IDX);
    if (sz < (long)sizeof h || sz > 4 * 1024 * 1024) return;
    buf = (unsigned char *)calloc(1, (unsigned)sz);
    if (!buf) return;
    fd = open(TD_COL_IDX, O_RDONLY, 0);
    if (fd < 0 || read(fd, buf, (unsigned)sz) != sz) {
        if (fd >= 0) close(fd);
        free(buf);
        return;
    }
    close(fd);
    memcpy(&h, buf, sizeof h);
    if (h.magic != 0x31434454u || h.uid != uid || h.tn < 0 || h.tn > TD_MAX_TRACKS || h.an < 0 ||
        h.an > TD_MAX_ALBUMS || h.arn < 0 || h.arn > TD_MAX_ARTISTS || h.pn < 0 || h.pn > TD_MAX_PLAYLISTS) {
        free(buf);
        return;
    }
    expect = sizeof h + (unsigned)h.tn * sizeof(td_track_t) + (unsigned)h.an * sizeof(td_album_t) +
             (unsigned)h.arn * sizeof(td_artist_t) + (unsigned)h.pn * sizeof(td_playlist_t);
    for (k = 0; k < TD_FAV_KINDS; ++k) {
        int cap = k == TD_FAV_TRACK ? TD_MAX_FAV_IDS : TD_MAX_FAV_OTHER;
        if (h.fn[k] < 0 || h.fn[k] > cap) {
            free(buf);
            return;
        }
        expect += (unsigned)h.fn[k] * TD_ID;
    }
    if ((unsigned)sz != expect) {
        free(buf);
        return;
    }
    if (h.tn > 0) {
        tv = (td_track_t *)calloc((unsigned)h.tn, sizeof *tv);
        if (!tv)
            ok = 0;
        else
            memcpy(tv, buf + off, (unsigned)h.tn * sizeof *tv), off += (unsigned)h.tn * sizeof *tv;
    }
    if (ok && h.an > 0) {
        av = (td_album_t *)calloc((unsigned)h.an, sizeof *av);
        if (!av)
            ok = 0;
        else
            memcpy(av, buf + off, (unsigned)h.an * sizeof *av), off += (unsigned)h.an * sizeof *av;
    }
    if (ok && h.arn > 0) {
        arv = (td_artist_t *)calloc((unsigned)h.arn, sizeof *arv);
        if (!arv)
            ok = 0;
        else
            memcpy(arv, buf + off, (unsigned)h.arn * sizeof *arv), off += (unsigned)h.arn * sizeof *arv;
    }
    if (ok && h.pn > 0) {
        pv = (td_playlist_t *)calloc((unsigned)h.pn, sizeof *pv);
        if (!pv)
            ok = 0;
        else
            memcpy(pv, buf + off, (unsigned)h.pn * sizeof *pv), off += (unsigned)h.pn * sizeof *pv;
    }
    for (k = 0; ok && k < TD_FAV_KINDS; ++k) {
        if (h.fn[k] > 0) {
            fv[k] = (char (*)[TD_ID])calloc((unsigned)h.fn[k], TD_ID);
            if (!fv[k])
                ok = 0;
            else
                memcpy(fv[k], buf + off, (unsigned)h.fn[k] * TD_ID), off += (unsigned)h.fn[k] * TD_ID;
        }
    }
    free(buf);
    if (!ok) {
        free(tv), free(av), free(arv), free(pv);
        for (k = 0; k < TD_FAV_KINDS; ++k) free(fv[k]);
        return;
    }
    td_lock();
    free(td.col_tracks.v), td.col_tracks.v = tv, td.col_tracks.n = h.tn;
    free(td.col_albums.v), td.col_albums.v = av, td.col_albums.n = h.an;
    free(td.col_artists.v), td.col_artists.v = arv, td.col_artists.n = h.arn;
    free(td.col_playlists.v), td.col_playlists.v = pv, td.col_playlists.n = h.pn;
    for (k = 0; k < TD_FAV_KINDS; ++k) {
        free(td.fav_ids[k]);
        td.fav_ids[k] = fv[k], td.fav_n[k] = h.fn[k], td.fav_cap[k] = fv[k] ? h.fn[k] : 0;
    }
    td_unlock();
}

typedef struct {
    unsigned magic, uid;
    int n;
} td_rec_hdr_t;

static void td_recent_save_disk(void) {
    td_rec_hdr_t h;
    unsigned char buf[sizeof h + TD_RECENT_MAX * sizeof(td_recent_t)];
    unsigned total;
    if (!m1_card_mounted()) return;
    mkdir(CARD_DIR, 0755);
    mkdir(CARD_DIR "/tidal", 0755);
    td_lock();
    h.magic = 0x31524454u; /* "TDR1" */
    h.uid = td.conf.user_id;
    h.n = td.recent_n;
    total = sizeof h + (unsigned)h.n * sizeof(td_recent_t);
    memcpy(buf, &h, sizeof h);
    if (h.n > 0) memcpy(buf + sizeof h, td.recent, (unsigned)h.n * sizeof(td_recent_t));
    td_unlock();
    (void)m1_save_as(TD_RECENT_IDX, TD_RECENT_IDX ".tmp", 0644, buf, total);
}

static void td_recent_load_disk(unsigned uid) {
    td_rec_hdr_t h;
    unsigned char buf[sizeof h + TD_RECENT_MAX * sizeof(td_recent_t)];
    long sz;
    int fd;
    if (!m1_card_mounted()) return;
    sz = td_file_size(TD_RECENT_IDX);
    if (sz < (long)sizeof h || sz > (long)sizeof buf) return;
    fd = open(TD_RECENT_IDX, O_RDONLY, 0);
    if (fd < 0 || read(fd, buf, (unsigned)sz) != sz) {
        if (fd >= 0) close(fd);
        return;
    }
    close(fd);
    memcpy(&h, buf, sizeof h);
    if (h.magic != 0x31524454u || h.uid != uid || h.n < 0 || h.n > TD_RECENT_MAX) return;
    if ((unsigned)sz != sizeof h + (unsigned)h.n * sizeof(td_recent_t)) return;
    td_lock();
    if (h.n > 0) memcpy(td.recent, buf + sizeof h, (unsigned)h.n * sizeof(td_recent_t));
    td.recent_n = h.n;
    td_unlock();
}

void tda_recent_note(int kind, const char *id, const char *title, const char *sub, const char *cover, unsigned tracks,
                     unsigned short year) {
    td_recent_t item;
    int i, found = -1;
    if (!id || !id[0] || !title || !title[0]) return;
    td_ensure_loaded();
    if (!td.signed_in) return;
    memset(&item, 0, sizeof item);
    item.kind = (unsigned char)kind;
    td_str_copy(item.id, sizeof item.id, id);
    td_str_copy(item.title, sizeof item.title, title);
    td_str_copy(item.sub, sizeof item.sub, sub ? sub : "");
    td_str_copy(item.cover, sizeof item.cover, cover ? cover : "");
    item.tracks = tracks;
    item.year = year;
    td_lock();
    for (i = 0; i < td.recent_n; ++i)
        if (td.recent[i].kind == item.kind && !strcmp(td.recent[i].id, item.id)) {
            found = i;
            break;
        }
    if (found >= 0) {
        if (!item.cover[0] && td.recent[found].cover[0])
            td_str_copy(item.cover, sizeof item.cover, td.recent[found].cover);
        if (!item.sub[0] && td.recent[found].sub[0]) td_str_copy(item.sub, sizeof item.sub, td.recent[found].sub);
        if (found > 0) memmove(&td.recent[1], &td.recent[0], (unsigned)found * sizeof item);
        td.recent[0] = item;
    } else {
        int move = td.recent_n < TD_RECENT_MAX ? td.recent_n : TD_RECENT_MAX - 1;
        if (move > 0) memmove(&td.recent[1], &td.recent[0], (unsigned)move * sizeof item);
        td.recent[0] = item;
        if (td.recent_n < TD_RECENT_MAX) ++td.recent_n;
    }
    td_unlock();
    td_recent_save_disk();
    td_bump();
}

int tda_recent_list(td_recent_t *out, int max) {
    int n;
    td_ensure_loaded();
    if (!out || max <= 0) return 0;
    td_lock();
    n = td.recent_n < max ? td.recent_n : max;
    if (n > 0) memcpy(out, td.recent, (unsigned)n * sizeof *out);
    td_unlock();
    return n;
}

typedef struct {
    unsigned magic;
    int n;
} td_dl_hdr_t;

/* dl.idx on the card now: its size and time (0, 0: none). 0 when the card cannot say. */
static int td_dl_sig(unsigned sig[2]) {
    unsigned st[40];
    memset(st, 0, sizeof st);
    sig[0] = sig[1] = 0;
    if (__xstat(3, TD_DL_IDX, st) == 0) {
        sig[0] = st[0x30 / 4], sig[1] = st[0x40 / 4];
        return 1;
    }
    return td_errno_absent();
}

/* Another card is in (or a computer changed this one): the list in memory is not this card's, and writing it would
 * replace the card's own. */
static int td_dl_moved(void) {
    unsigned sig[2];
    return td.dl_sig_ok && td_dl_sig(sig) && (sig[0] != td.dl_sig[0] || sig[1] != td.dl_sig[1]);
}

/* The caller holds td_dl_mutex, so the entries stay stable even while readers use td.lock.
 * A directory sync failure after rename leaves the new manifest visible. Only roll back
 * when the old file is still in place. */
static int td_dl_save_disk(void) {
    td_dl_hdr_t h = {0x32444454u, td.dl_done_n}; /* TDD2 */
    if (!td.dl_loaded) return -1;
    if (m1_card_write(CARD_DIR "/tidal", TD_DL_IDX, &h, sizeof h, td.dl_done, (unsigned)h.n * sizeof *td.dl_done) < 0)
        return -1;
    td.dl_sig_ok = td_dl_sig(td.dl_sig);
    return 0;
}

/* One pass over the downloads folder: marks the entries whose file is there and removes what a cut-off transfer left.
 * 1 when the whole folder was read. A lookup by name reads a FAT folder from its start, so asking for each file would
 * hold the UI thread for seconds; what is in the files is checked when one plays (tda_dl_path). */
static int td_dl_scan(const td_dl_ent_t *v, int n, unsigned char *seen) {
    unsigned *hash = (unsigned *)calloc((unsigned)n + 1u, sizeof *hash);
    void *d = hash ? opendir(TD_DL_DIR) : (void *)0;
    char *ent, full[160];
    int i;
    if (!d) {
        free(hash);
        return 0;
    }
    for (i = 0; i < n; ++i) hash[i] = td_hash(v[i].file);
    for (*__errno_location() = 0; (ent = readdir(d)) != (char *)0; *__errno_location() = 0) {
        const char *name = ent + 11;
        unsigned len = (unsigned)strlen(name), h = td_hash(name);
        if (len > 5u && !strcmp(name + len - 5u, ".part")) {
            snprintf(full, sizeof full, "%s/%s", TD_DL_DIR, name);
            unlink(full);
            continue;
        }
        for (i = 0; i < n; ++i)
            if (hash[i] == h && !strcmp(v[i].file, name)) seen[i] = 1;
    }
    i = *__errno_location() == 0;
    closedir(d);
    free(hash);
    return i;
}

static int td_dl_cancel(const char *id);
static int td_dl_q_ensure_locked(void);
static int td_dl_find_done_locked(const char *id);
static void td_dl_ensure_loaded_locked(void);

/* As many of n bytes as the file has: fewer only at its end; -1 on an error. (A read may give a part and have the rest.) */
static int td_read_full(int fd, void *buf, unsigned n) {
    unsigned at = 0;
    while (at < n) {
        int got = read(fd, (char *)buf + at, n - at);
        if (got < 0) return -1;
        if (!got) break;
        at += (unsigned)got;
    }
    return (int)at;
}

/* The waiting downloads, read once with the card's dl.idx: the queue belongs to its card as the list does. Tracks that
 * were done since the last write are left out. A damaged file is an empty queue; one the card cannot read now is asked for
 * again. The caller holds td_dl_mutex. */
static void td_dlq_load_locked(void) {
    td_dl_hdr_t h = {0, 0};
    td_track_t *v = (td_track_t *)0;
    int fd, i, k = 0, ok = 0, got;
    td.dlq_loaded = 0;
    td_dl_cancel((const char *)0); /* what waited for another card is in that card's file */
    td.dlq_dirty = 0;
    fd = open(TD_DLQ_IDX, O_RDONLY, 0);
    if (fd < 0) {
        td.dlq_loaded = td_errno_absent();
        return;
    }
    got = td_read_full(fd, &h, sizeof h);
    if (got == (int)sizeof h && h.magic == TD_DLQ_MAGIC && h.n > 0 && h.n <= TD_DL_QMAX) {
        v = (td_track_t *)calloc((unsigned)h.n, sizeof *v);
        got = v ? td_read_full(fd, v, (unsigned)h.n * sizeof *v) : -1;
        ok = got == (int)((unsigned)h.n * sizeof *v);
    }
    close(fd);
    td_lock();
    if (ok && !td_dl_q_ensure_locked()) got = -1;
    if (ok && got >= 0)
        for (i = 0; i < h.n; ++i)
            if (v[i].id[0] && td_dl_find_done_locked(v[i].id) < 0)
                td.dl_q[k].t = v[i], td.dl_q[k].pct = -1, td.dl_q[k++].state = TD_DL_WAIT;
    td_unlock();
    free(v);
    td.dlq_loaded = got >= 0;
    if (k) td.was_wifi = 0; /* the next tda_gen starts them, as when the Wi-Fi comes back */
}

/* Write dlq.idx if the queue changed. The worker does it, before a transfer, during one and before it ends, so that a
 * whole playlist added is a write or two and none on the UI thread. A finished track alone is no reason (the load
 * leaves it out). A card that refuses is asked again at the next change. Takes td_dl_mutex. */
static void td_dlq_save(void) {
    td_dl_hdr_t h = {TD_DLQ_MAGIC, 0};
    td_track_t *v = (td_track_t *)0;
    int i, n = 0;
    if (!__sync_bool_compare_and_swap(&td.dlq_dirty, 1, 0)) return; /* (what changes from here on is the next one's) */
    td_dl_io_lock();
    td_dl_ensure_loaded_locked(); /* another card's file is not written over: its queue takes the place of ours */
    if (td.dl_loaded && td.dlq_loaded && m1_card_mounted()) {
        td_lock();
        for (i = 0; td.dl_q && i < TD_DL_QMAX; ++i) n += td.dl_q[i].state != 0;
        if (n) v = (td_track_t *)calloc((unsigned)n, sizeof *v);
        for (i = 0; v && i < TD_DL_QMAX; ++i)
            if (td.dl_q[i].state) v[h.n++] = td.dl_q[i].t;
        td_unlock();
        if (!n)
            unlink(TD_DLQ_IDX);
        else if (v)
            (void)m1_card_write(CARD_DIR "/tidal", TD_DLQ_IDX, &h, sizeof h, v, (unsigned)h.n * sizeof *v);
        free(v);
    }
    td_dl_io_unlock();
}

/* The queue changed on the UI thread: with no worker running there is nobody else to write it. */
static void td_dlq_changed(void) {
    td.dlq_dirty = 1;
    __sync_synchronize();
    if (!td.busy) td_dlq_save();
}

static void td_dl_read_locked(void);

static int td_dl_fresh(void) { return td.dl_loaded && td.dlq_loaded && !td_dl_moved(); }

static void td_dl_ensure_loaded_locked(void) {
    if (!m1_card_mounted() || td_dl_fresh()) return;
    if (!td.dl_loaded || td_dl_moved()) {
        td.dlq_loaded = 0;
        td_dl_read_locked();
    }
    if (td.dl_loaded && !td.dlq_loaded) td_dlq_load_locked();
}

static void td_dl_read_locked(void) {
    td_dl_hdr_t h;
    long sz;
    int fd, i, kept = 0, pruned = 0, whole;
    unsigned char *buf, *seen;
    td_dl_ent_t *v = (td_dl_ent_t *)0;
    if (td.dl_loaded) {
        td_lock();
        free(td.dl_done), td.dl_done = (td_dl_ent_t *)0, td.dl_done_n = td.dl_done_cap = 0;
        td.acache_n = td.acache_ready = 0;
        td.dl_loaded = 0;
        td_unlock();
        td_dl_bump_done();
    }
    td.dl_sig_ok = td_dl_sig(td.dl_sig);
    fd = open(TD_DL_IDX, O_RDONLY, 0);
    if (fd < 0) {
        /* Only a genuinely absent manifest initializes empty; EIO/other errors stay retryable. */
        if (td_errno_absent()) td.dl_loaded = 1;
        return;
    }
    sz = lseek(fd, 0, 2);
    if (sz < 0) {
        close(fd);
        return;
    }
    if (sz < (long)sizeof h || sz > 2 * 1024 * 1024) {
        close(fd);
        td.dl_loaded = 1;
        return;
    }
    buf = (unsigned char *)calloc(1, (unsigned)sz);
    if (!buf) {
        close(fd);
        return;
    }
    lseek(fd, 0, 0);
    if (read(fd, buf, (unsigned)sz) != sz) {
        close(fd);
        free(buf);
        return; /* transient read error: leave dl_loaded = 0 so next call retries */
    }
    close(fd);
    memcpy(&h, buf, sizeof h);
    if (h.magic != 0x32444454u || h.n < 0 || h.n > TD_DL_MAX ||
        (unsigned)sz != sizeof h + (unsigned)h.n * sizeof(td_dl_ent_t)) {
        td.dl_loaded = 1;
        free(buf);
        return;
    }
    if (h.n == 0) {
        td.dl_loaded = 1;
        free(buf);
        return;
    }
    v = (td_dl_ent_t *)calloc((unsigned)h.n, sizeof *v);
    seen = (unsigned char *)calloc((unsigned)h.n, 1);
    if (!v || !seen) {
        free(v);
        free(seen);
        free(buf);
        return;
    }
    memcpy(v, buf + sizeof h, (unsigned)h.n * sizeof *v);
    whole = td_dl_scan(v, h.n, seen);
    for (i = 0; i < h.n; ++i) { /* only a file that is certainly gone leaves the list */
        if (v[i].t.id[0] && v[i].file[0] && (seen[i] || !whole)) {
            if (kept != i) v[kept] = v[i];
            ++kept;
        } else {
            pruned = 1;
        }
    }
    td_lock();
    free(td.dl_done), td.dl_done = kept ? v : (td_dl_ent_t *)0, td.dl_done_n = kept, td.dl_done_cap = kept ? h.n : 0;
    td.dl_loaded = 1;
    td_unlock();
    if (!kept) free(v);
    if (pruned) (void)td_dl_save_disk();
    free(seen);
    free(buf);
}

static void td_dl_ensure_loaded(void) {
    if (!m1_card_mounted() || td_dl_fresh()) return;
    td_dl_io_lock();
    td_dl_ensure_loaded_locked();
    td_dl_io_unlock();
}

static int td_dl_find_done_locked(const char *id) {
    int i;
    for (i = 0; i < td.dl_done_n; ++i)
        if (!strcmp(td.dl_done[i].t.id, id)) return i;
    return -1;
}

static int td_dl_record_done_locked(const td_track_t *t, const char *fname, unsigned fsize) {
    td_dl_ent_t prev, *entry;
    int idx;
    td_dl_ensure_loaded_locked();
    if (!td.dl_loaded) return TD_NET;
    td_lock();
    idx = td_dl_find_done_locked(t->id);
    if (idx >= 0) {
        entry = &td.dl_done[idx];
        prev = *entry;
    } else {
        if (td.dl_done_n >= TD_DL_MAX) {
            td_unlock();
            return TD_NOMEM;
        }
        if (td.dl_done_n >= td.dl_done_cap) {
            int ncap = td.dl_done_cap ? td.dl_done_cap * 2 : 16;
            td_dl_ent_t *nv = (td_dl_ent_t *)calloc((unsigned)ncap, sizeof *nv);
            if (!nv) {
                td_unlock();
                return TD_NOMEM;
            }
            if (td.dl_done && td.dl_done_n) memcpy(nv, td.dl_done, (unsigned)td.dl_done_n * sizeof *nv);
            free(td.dl_done);
            td.dl_done = nv, td.dl_done_cap = ncap;
        }
        entry = &td.dl_done[td.dl_done_n++];
    }
    entry->t = *t;
    td_str_copy(entry->file, sizeof entry->file, fname);
    entry->size = fsize;
    td_unlock();
    if (td_dl_save_disk() != 0) {
        /* No other writer can move the replaced entry or append after us. */
        td_lock();
        if (idx >= 0)
            *entry = prev;
        else
            --td.dl_done_n;
        td_unlock();
        return TD_NET;
    }
    td_dl_bump_done();
    return 0;
}

static int td_dl_record_done(const td_track_t *t, const char *fname, unsigned fsize) {
    int r;
    td_dl_io_lock();
    r = td_dl_record_done_locked(t, fname, fsize);
    td_dl_io_unlock();
    return r;
}

unsigned tda_dl_gen(void) { return td.dl_gen; }
unsigned tda_dl_done_gen(void) { return td.dl_done_gen; }

static int td_dl_q_ensure_locked(void) {
    if (!td.dl_q) td.dl_q = (td_dl_q_t *)calloc(TD_DL_QMAX, sizeof *td.dl_q);
    return td.dl_q != (td_dl_q_t *)0;
}

void tda_dl_stats(unsigned *kb_out, int *count_out) {
    unsigned long long bytes = 0;
    int i, cnt = 0;
    if (kb_out) *kb_out = 0;
    if (count_out) *count_out = 0;
    td_ensure_loaded();
    td_dl_ensure_loaded();
    td_lock();
    cnt = td.dl_done_n;
    for (i = 0; i < td.dl_done_n; ++i) bytes += td.dl_done[i].size;
    td_unlock();
    if (kb_out) *kb_out = (unsigned)(bytes / 1024u);
    if (count_out) *count_out = cnt;
}

/* NULL cancels all. Detach an idle transfer under td.lock and leave active files to the worker. */
static int td_dl_cancel(const char *id) {
    tdn_part_t drop = {0};
    int i, hit = 0;
    td_lock();
    for (i = 0; td.dl_q && i < TD_DL_QMAX; ++i) {
        td_dl_q_t *slot = &td.dl_q[i];
        if (!slot->state || (id && strcmp(slot->t.id, id))) continue;
        if (slot->state == TD_DL_ACTIVE) m1_cancel_bump(&td.dl_stop);
        if (slot == td.dl_paused) {
            drop = td.dl_part;
            memset(&td.dl_part, 0, sizeof td.dl_part);
            td.dl_paused = (td_dl_q_t *)0;
            td.dl_retry_at = 0;
        }
        slot->state = 0;
        slot->t.id[0] = 0;
        hit = 1;
    }
    td_unlock();
    if (drop.tmp[0]) tdn_part_drop(&drop);
    return hit;
}

int tda_dl_clear(void) {
    char full[160], lrc[160];
    td_dl_ent_t *old;
    int i, n, old_cap, keep_n = 0, failed = 0;
    td_ensure_loaded();
    td_dl_io_lock();
    td_dl_ensure_loaded_locked();
    if (!td.dl_loaded || !td.dlq_loaded) {
        td_dl_io_unlock();
        return -1;
    }
    td_dl_cancel((const char *)0);
    td_lock();
    old = td.dl_done, n = td.dl_done_n, old_cap = td.dl_done_cap;
    td.dl_done = (td_dl_ent_t *)0, td.dl_done_n = td.dl_done_cap = 0;
    td_unlock();
    for (i = 0; i < n; ++i) {
        int gone = 1;
        if (old[i].file[0]) {
            snprintf(full, sizeof full, "%s/%s", TD_DL_DIR, old[i].file);
            if (unlink(full) != 0 && access(full, F_OK) == 0) gone = 0;
        }
        if (gone) {
            if (old[i].t.id[0]) {
                snprintf(lrc, sizeof lrc, "%s/%s.lrc", TD_LYRICS_DIR, old[i].t.id);
                unlink(lrc);
            }
        } else {
            failed = 1;
            if (keep_n != i) old[keep_n] = old[i];
            ++keep_n;
        }
    }
    if (keep_n > 0) {
        td_lock();
        free(td.dl_done);
        td.dl_done = old, td.dl_done_n = keep_n, td.dl_done_cap = old_cap;
        old = (td_dl_ent_t *)0;
        td_unlock();
    }
    free(old);
    if (td_dl_save_disk() != 0) failed = 1;
    td_dl_io_unlock();
    td_dlq_changed();
    td_dl_bump_done();
    return failed ? -1 : 0;
}

static int td_dl_lookup(const char *id, int *pct_out) {
    int i, st = TD_DL_NONE, pct = -1;
    if (pct_out) *pct_out = -1;
    if (!id || !id[0]) return TD_DL_NONE;
    td_lock();
    if (td_dl_find_done_locked(id) >= 0) {
        st = TD_DL_DONE;
    } else if (td.dl_q) {
        for (i = 0; i < TD_DL_QMAX; ++i)
            if (td.dl_q[i].state && !strcmp(td.dl_q[i].t.id, id)) {
                st = td.dl_q[i].state;
                pct = td.dl_q[i].pct;
                break;
            }
    }
    td_unlock();
    if (pct_out) *pct_out = pct;
    return st;
}

int tda_dl_state(const char *id, int *pct_out) {
    td_ensure_loaded();
    td_dl_ensure_loaded();
    return td_dl_lookup(id, pct_out);
}

/* Row callbacks run during paint. Poll the card and build the offline index at list refresh only. */
unsigned tda_list_gen(void) {
    int offline, card, loaded = td.dl_loaded;
    td_ensure_loaded();
    (void)tda_gen();
    offline = !td.was_wifi;
    card = m1_card_mounted();
    if (card) {
        td_dl_ensure_loaded();
        if (offline) td_acache_ensure_scanned();
    }
    if (!loaded && td.dl_loaded)
        td_dl_bump();
    else if (offline != td.row_offline || card != td.row_card)
        td_mark();
    td.row_offline = offline;
    td.row_card = card;
    return td.gen;
}

int tda_download_row(const char *id, int *pct, int *offline) {
    int st = td_dl_lookup(id, pct);
    if (!td.row_card && st == TD_DL_DONE) st = TD_DL_NONE;
    *offline = td.row_offline && st != TD_DL_DONE && !(td.row_card && td_audio_index_has(id));
    return st;
}

/* TD_AF_OK, or what is wrong with the file, left in out; out is empty when it is no finished download. */
static int td_dl_look(const char *id, char *out, unsigned cap) {
    char fname[64];
    unsigned expect_sz = 0;
    int idx;
    if (out && cap) out[0] = 0;
    if (!id || !id[0] || !out || cap < 64 || !m1_card_mounted()) return TD_AF_IOERR;
    td_ensure_loaded();
    td_dl_ensure_loaded();
    fname[0] = 0;
    td_lock();
    idx = td_dl_find_done_locked(id);
    if (idx >= 0) {
        td_str_copy(fname, sizeof fname, td.dl_done[idx].file);
        expect_sz = td.dl_done[idx].size;
    }
    td_unlock();
    if (!fname[0]) return TD_AF_IOERR;
    snprintf(out, cap, "%s/%s", TD_DL_DIR, fname);
    return td_audio_file_valid(out, expect_sz, (long *)0);
}

int tda_dl_file(const char *id, char *out, unsigned cap) { return td_dl_look(id, out, cap) == TD_AF_OK; }

int tda_dl_path(const char *id, char *out, unsigned cap) {
    int r = td_dl_look(id, out, cap);
    if (r == TD_AF_OK) return 1;
    if (r == TD_AF_CORRUPT) {
        /* File confirmed missing or corrupted on SD card: prune stale manifest entry cleanly. */
        unlink(out);
        (void)tda_dl_remove(id);
    }
    if (out && cap) out[0] = 0;
    return 0;
}

int tda_dl_add(const td_track_t *track) {
    char cached[160], dst[160], fname[64];
    const char *dir;
    int i, slot = -1, q;
    if (!track || !track->id[0]) return TD_PARSE;
    td_ensure_loaded();
    td_dl_ensure_loaded();
    if (!m1_card_mounted() || !td.dl_loaded || !td.dlq_loaded) return TD_NET;
    if (tda_dl_state(track->id, (int *)0) != TD_DL_NONE) return TD_OK;
    q = tda_dl_quality_eff();
    /* Instant zero-network promotion if already in SD auto-cache at current quality (verified valid)! */
    if (tda_audio_path(track->id, q, cached, sizeof cached) && (dir = td_dl_dir()) != (const char *)0) {
        const char *slash = strrchr(cached, '/');
        long fsz = td_file_size(cached);
        if (slash && slash[1] && fsz >= 4096) {
            td_str_copy(fname, sizeof fname, slash + 1);
            snprintf(dst, sizeof dst, "%s/%s", dir, fname);
            if (rename(cached, dst) == 0) {
                int r = td_dl_record_done(track, fname, (unsigned)fsz);
                if (r != 0) {
                    (void)rename(dst, cached);
                    return r;
                }
                td_lock();
                td_acache_del_locked(td_acache_key_hash(track->id, q));
                td_unlock();
                if (get_wifisignal() > 0) {
                    if (track->cover[0]) {
                        char cpath[128];
                        (void)tda_cover_get(track->cover, cpath, sizeof cpath);
                    }
                    (void)td_enqueue(TD_J_LYRICS, -1, "", track->id, 1, "");
                }
                return 0;
            }
        }
    }
    if (get_wifisignal() <= 0) return TD_NOWIFI;
    td_lock();
    if (!td_dl_q_ensure_locked()) {
        td_unlock();
        return TD_NOMEM;
    }
    for (i = 0; i < TD_DL_QMAX; ++i) {
        if (td.dl_q[i].state && !strcmp(td.dl_q[i].t.id, track->id)) {
            td_unlock();
            return TD_OK;
        }
        if (!td.dl_q[i].state && slot < 0) slot = i;
    }
    if (slot < 0) {
        td_unlock();
        return TD_BUSY;
    }
    td.dl_q[slot].t = *track;
    td.dl_q[slot].state = TD_DL_WAIT;
    td.dl_q[slot].pct = -1;
    td.dlq_dirty = 1; /* before the worker is asked for: it writes the file */
    td_unlock();
    {
        int r = td_enqueue(TD_J_DL, -1, "", "", 0, "");
        if (r != TD_OK) {
            td_lock();
            if (td.dl_q && td.dl_q[slot].state == TD_DL_WAIT && !strcmp(td.dl_q[slot].t.id, track->id)) {
                td.dl_q[slot].state = 0;
                td.dl_q[slot].t.id[0] = 0;
            }
            td_unlock();
            return r;
        }
    }
    td_dl_bump();
    td_awake_arm();
    return TD_OK;
}

int tda_dl_cancel(const char *id) {
    if (!id || !id[0] || !td_dl_cancel(id)) return -1;
    td_dlq_changed();
    td_dl_bump();
    return 0;
}

int tda_dl_cancel_all(void) {
    if (td_dl_cancel((const char *)0)) td_dlq_changed(), td_dl_bump();
    return 0;
}

int tda_dl_remove(const char *id) {
    char full[160], lrc[160];
    int idx;
    if (!id || !id[0]) return -1;
    td_ensure_loaded();
    td_dl_io_lock();
    td_dl_ensure_loaded_locked();
    full[0] = 0;
    td_lock();
    idx = td_dl_find_done_locked(id);
    if (idx >= 0 && td.dl_done[idx].file[0]) snprintf(full, sizeof full, "%s/%s", TD_DL_DIR, td.dl_done[idx].file);
    td_unlock();
    if (idx < 0) {
        td_dl_io_unlock();
        return -1;
    }
    if (full[0] && unlink(full) != 0 && access(full, F_OK) == 0) {
        td_dl_io_unlock();
        return -1;
    }
    td_lock();
    idx = td_dl_find_done_locked(id);
    if (idx >= 0) {
        memmove(&td.dl_done[idx], &td.dl_done[idx + 1], (unsigned)(td.dl_done_n - idx - 1) * sizeof *td.dl_done);
        --td.dl_done_n;
    }
    td_unlock();
    snprintf(lrc, sizeof lrc, "%s/%s.lrc", TD_LYRICS_DIR, id);
    unlink(lrc);
    (void)td_dl_save_disk();
    td_dl_io_unlock();
    td_dlq_changed(); /* or the removed track, still in the file, would be fetched again after a restart */
    td_dl_bump_done();
    return 0;
}

int tda_dl_remove_album(const char *album_id) {
    char full[160], lrc[160];
    int i, removed = 0;
    if (!album_id || !album_id[0]) return -1;
    td_ensure_loaded();
    td_dl_io_lock();
    td_dl_ensure_loaded_locked();
    for (i = td.dl_done_n - 1; i >= 0; --i) {
        char tid[TD_ID], file[64];
        int match = 0;
        td_lock();
        if (i < td.dl_done_n && (!strcmp(td.dl_done[i].t.album_id, album_id) ||
                                 (!td.dl_done[i].t.album_id[0] && !strcmp(td.dl_done[i].t.album, album_id)))) {
            match = 1;
            td_str_copy(tid, sizeof tid, td.dl_done[i].t.id);
            td_str_copy(file, sizeof file, td.dl_done[i].file);
        }
        td_unlock();
        if (!match) continue;
        if (file[0]) {
            snprintf(full, sizeof full, "%s/%s", TD_DL_DIR, file);
            if (unlink(full) != 0 && access(full, F_OK) == 0) continue;
        }
        snprintf(lrc, sizeof lrc, "%s/%s.lrc", TD_LYRICS_DIR, tid);
        unlink(lrc);
        td_lock();
        {
            int idx = td_dl_find_done_locked(tid);
            if (idx >= 0) {
                memmove(&td.dl_done[idx], &td.dl_done[idx + 1],
                        (unsigned)(td.dl_done_n - idx - 1) * sizeof *td.dl_done);
                --td.dl_done_n;
                ++removed;
            }
        }
        td_unlock();
    }
    if (removed > 0) (void)td_dl_save_disk();
    td_dl_io_unlock();
    if (removed > 0) td_dlq_changed(), td_dl_bump_done();
    return removed > 0 ? removed : -1;
}

int tda_dl_tracks(td_tracks_t *out, int *queued_out) {
    int i, qn = 0, dn = 0, k = 0;
    out->v = (td_track_t *)0, out->n = 0;
    if (queued_out) *queued_out = 0;
    td_ensure_loaded();
    td_dl_ensure_loaded();
    td_lock();
    if (td.dl_q)
        for (i = 0; i < TD_DL_QMAX; ++i)
            if (td.dl_q[i].state) ++qn;
    dn = td.dl_done_n;
    if (qn + dn > 0) {
        out->v = (td_track_t *)calloc((unsigned)(qn + dn), sizeof *out->v);
        if (out->v) {
            if (td.dl_q) {
                for (i = 0; i < TD_DL_QMAX; ++i)
                    if (td.dl_q[i].state == TD_DL_ACTIVE) out->v[k++] = td.dl_q[i].t;
                for (i = 0; i < TD_DL_QMAX; ++i)
                    if (td.dl_q[i].state == TD_DL_WAIT) out->v[k++] = td.dl_q[i].t;
            }
            for (i = dn - 1; i >= 0; --i) out->v[k++] = td.dl_done[i].t;
            out->n = k;
        }
    }
    td_unlock();
    if (queued_out) *queued_out = out->v ? qn : 0;
    return out->n;
}

int tda_dl_done_tracks(td_tracks_t *out) {
    int i, dn = 0, k = 0;
    out->v = (td_track_t *)0, out->n = 0;
    td_ensure_loaded();
    td_dl_ensure_loaded();
    td_lock();
    dn = td.dl_done_n;
    if (dn > 0) {
        out->v = (td_track_t *)calloc((unsigned)dn, sizeof *out->v);
        if (out->v) {
            for (i = dn - 1; i >= 0; --i) out->v[k++] = td.dl_done[i].t;
            out->n = k;
        }
    }
    td_unlock();
    return out->n;
}

int tda_dl_albums(td_albums_t *out) {
    int i, j, dn, n = 0;
    out->v = (td_album_t *)0, out->n = 0;
    td_ensure_loaded();
    td_dl_ensure_loaded();
    td_lock();
    dn = td.dl_done_n;
    if (dn > 0) {
        out->v = (td_album_t *)calloc((unsigned)dn, sizeof *out->v);
        if (out->v) {
            for (i = dn - 1; i >= 0; --i) {
                const td_track_t *t = &td.dl_done[i].t;
                const char *key = t->album_id[0] ? t->album_id : t->album;
                int at = -1;
                if (!key[0]) continue;
                for (j = 0; j < n; ++j)
                    if (!strcmp(out->v[j].id, key)) {
                        at = j;
                        break;
                    }
                if (at < 0) {
                    td_album_t *a = &out->v[n++];
                    td_str_copy(a->id, sizeof a->id, key);
                    td_str_copy(a->title, sizeof a->title, t->album[0] ? t->album : t->title);
                    td_str_copy(a->artist, sizeof a->artist, t->artist);
                    td_str_copy(a->artist_id, sizeof a->artist_id, t->artist_id);
                    td_str_copy(a->cover, sizeof a->cover, t->cover);
                    a->tracks = 1;
                    a->seconds = t->seconds;
                    a->year = t->year;
                    a->hires = t->hires;
                } else {
                    ++out->v[at].tracks;
                    out->v[at].seconds += t->seconds;
                    if (!out->v[at].cover[0] && t->cover[0])
                        td_str_copy(out->v[at].cover, sizeof out->v[at].cover, t->cover);
                    if (t->hires) out->v[at].hires = 1;
                }
            }
            out->v = (td_album_t *)td_shrink(out->v, n, sizeof *out->v);
            out->n = n;
        }
    }
    td_unlock();
    return out->n;
}

static int td_album_artist_in(const td_albums_t *a, const char *id, char *out, unsigned cap) {
    int i;
    for (i = 0; a->v && i < a->n; ++i)
        if (a->v[i].artist[0] && !strcmp(a->v[i].id, id)) {
            td_str_copy(out, cap, a->v[i].artist);
            return 1;
        }
    return 0;
}

int tda_album_artist(const char *album_id, char *out, unsigned cap) {
    int i, hit;
    td_lock();
    hit =
        td_album_artist_in(&td.col_albums, album_id, out, cap) || td_album_artist_in(&td.sr_albums, album_id, out, cap);
    for (i = 0; !hit && i < TD_DETAIL_SLOTS; ++i) hit = td_album_artist_in(&td.detail[i].albums, album_id, out, cap);
    td_unlock();
    return hit;
}

int tda_dl_album_tracks(const char *album_id, td_tracks_t *out) {
    int i, j, dn, n = 0;
    out->v = (td_track_t *)0, out->n = 0;
    if (!album_id || !album_id[0]) return 0;
    td_ensure_loaded();
    td_dl_ensure_loaded();
    td_lock();
    dn = td.dl_done_n;
    if (dn > 0) {
        out->v = (td_track_t *)calloc((unsigned)dn, sizeof *out->v);
        if (out->v) {
            for (i = 0; i < dn; ++i) {
                const td_track_t *t = &td.dl_done[i].t;
                if (!strcmp(t->album_id, album_id) || (!t->album_id[0] && !strcmp(t->album, album_id)))
                    out->v[n++] = *t;
            }
            for (i = 1; i < n; ++i) {
                td_track_t cur = out->v[i];
                for (j = i; j > 0 && (out->v[j - 1].disc > cur.disc ||
                                      (out->v[j - 1].disc == cur.disc && out->v[j - 1].track > cur.track));
                     --j)
                    out->v[j] = out->v[j - 1];
                out->v[j] = cur;
            }
            out->v = (td_track_t *)td_shrink(out->v, n, sizeof *out->v);
            out->n = n;
        }
    }
    td_unlock();
    return out->n;
}

int tda_dl_queue_tracks(td_tracks_t *out) {
    int i, qn = 0, k = 0;
    out->v = (td_track_t *)0, out->n = 0;
    td_ensure_loaded();
    td_dl_ensure_loaded();
    td_lock();
    for (i = 0; td.dl_q && i < TD_DL_QMAX; ++i) qn += td.dl_q[i].state != 0;
    if (qn > 0 && (out->v = (td_track_t *)calloc((unsigned)qn, sizeof *out->v)) != (td_track_t *)0) {
        for (i = 0; i < TD_DL_QMAX; ++i)
            if (td.dl_q[i].state == TD_DL_ACTIVE) out->v[k++] = td.dl_q[i].t;
        for (i = 0; i < TD_DL_QMAX; ++i)
            if (td.dl_q[i].state == TD_DL_WAIT) out->v[k++] = td.dl_q[i].t;
        out->n = k;
    }
    td_unlock();
    return out->n;
}

int tda_dl_queued(void) {
    int i, qn = 0;
    td_ensure_loaded();
    td_dl_ensure_loaded();
    td_lock();
    if (td.dl_q)
        for (i = 0; i < TD_DL_QMAX; ++i)
            if (td.dl_q[i].state) ++qn;
    td_unlock();
    return qn;
}

static void td_dl_prog_cb(int pct, void *user) {
    int slot = *(int *)user;
    td_dlq_save();
    if (slot < 0 || slot >= TD_DL_QMAX) return;
    td_lock();
    if (td.dl_q && td.dl_q[slot].state == TD_DL_ACTIVE && td.dl_q[slot].pct != pct) {
        td.dl_q[slot].pct = pct;
        td_unlock();
        td_dl_bump();
        return;
    }
    td_unlock();
}

static void td_dl_bundle_extras(td_conf_t *c, sbn_sink_t *sink, const td_track_t *tr) {
    char url[192], dst[160], path[128];
    int refreshed = 0;
    if (get_wifisignal() <= 0 || !m1_card_mounted()) return;
    /* Bundle album cover on SD card so offline Now Playing never shows a placeholder. */
    if (tr->cover[0] && tdp_cover_url(tr->cover, TD_COVER_PX, url, sizeof url) == 0) {
        snprintf(dst, sizeof dst, "%s/%08x.jpg", td_cov_dir(), td_hash(tr->cover));
        if (access(dst, F_OK) != 0 && tdn_download_cover(url, dst, sink) == 1) td_cbump();
    }
    /* Bundle lyrics (.lrc) on SD card for offline lyrics view. */
    snprintf(dst, sizeof dst, "%s/%s.lrc", TD_LYRICS_DIR, tr->id);
    if (access(dst, F_OK) != 0) {
        snprintf(path, sizeof path, "/tracks/%s/lyrics?countryCode=%s", tr->id, td_cc(c));
        if (tdn_api(c, (const char *)0, path, (const char *)0, sink, &refreshed) == TD_OK) {
            char *text = (char *)calloc(1, sink->used + 1u);
            if (text) {
                int ln = tdp_lyrics(sink->data, sink->used, text);
                if (ln > 0) td_lyrics_save_disk(tr->id, text, (unsigned)ln);
                free(text);
            }
        }
        if (refreshed) td_save_conf_from_worker(c, 1);
    }
}

static int td_has_dl_wait(td_conf_t *c_out);

/* Move an unregistered downloaded file into the LRU audio cache (or unlink it) so it is never orphaned. */
static void td_dl_demote_or_unlink(const char *full, const char *fname, const char *id, int q) {
    const char *adir;
    char cached[160];
    if (!full || !full[0]) return;
    if (fname && fname[0] && (adir = td_audio_dir()) != (const char *)0) {
        snprintf(cached, sizeof cached, "%s/%s", adir, fname);
        if (rename(full, cached) == 0) {
            td_lock();
            td_acache_add_locked(td_acache_key_hash(id, q));
            td_unlock();
            return;
        }
    }
    unlink(full);
}

/* A request that goes before job (a download or the prefetch) is waiting. */
static int td_job_waiting(int job) {
    int i;
    for (i = 0; i < TD_SLOTS; ++i)
        if (td.q[i].state == SLOT_WAIT && td.q[i].job != job && td_prio(td.q[i].job) < 5) return 1;
    return 0;
}

/* A download failed with the network up. 1: it stays in the queue and is tried again a little later, from where it was. */
static int td_dl_try_again(void) {
    long long at = td.dl_part.tmp[0] ? td.dl_part.bytes : 0;
    if (at > td.dl_tried_at) td.dl_tries = 0;
    td.dl_tried_at = at;
    if (++td.dl_tries >= TD_DL_TRIES) return 0;
    td.dl_retry_at = ((unsigned)time_now_ms() + (TD_DL_RETRY_MS << (td.dl_tries - 1))) | 1u;
    return 1;
}

static int td_dl_not_yet(void) { return td.dl_retry_at && (int)((unsigned)time_now_ms() - td.dl_retry_at) < 0; }

static void td_run_dl(td_conf_t *c, sbn_sink_t *sink) {
    td_track_t tr;
    m1_ctok_t cancel;
    char fname[64] = "", full[160] = "";
    const char *dir;
    int slot = -1, i, q, r = 0, wanted = 0, again = 0, saved = 0;
    long fsz = 0;
    td_dlq_save();
    m1_ctok_init(&cancel, &td.dl_stop); /* (before the slots are looked at, as in td_run_cache) */
    __sync_synchronize();
    if (td_job_waiting(TD_J_DL) || td_dl_not_yet()) goto next;
    td.dl_retry_at = 0;
    td_lock();
    td.dl_paused = (td_dl_q_t *)0;
    if (td.dl_q)
        for (i = 0; i < TD_DL_QMAX; ++i)
            if (td.dl_q[i].state == TD_DL_WAIT) {
                slot = i;
                td.dl_q[i].state = TD_DL_ACTIVE;
                if (td.dl_q[i].pct < 0) td.dl_q[i].pct = 0;
                tr = td.dl_q[i].t;
                break;
            }
    q = tda_dl_quality_eff();
    td_unlock();
    if (slot < 0) {
        tdn_part_drop(&td.dl_part);
        td_dl_dash_drop();
        return;
    }
    td_dl_bump();
    dir = td_dl_dir();
    r = dir ? td_fetch_audio_file(c, sink, tr.id, q, dir, fname, sizeof fname, &cancel, td_dl_prog_cb, &slot,
                                  &td.dl_part)
            : -1;
    if (r == 1 && fname[0]) {
        int vres;
        snprintf(full, sizeof full, "%s/%s", dir, fname);
        vres = td_audio_file_valid(full, 0, &fsz);
        if (vres == TD_AF_CORRUPT) {
            unlink(full);
            full[0] = 0, r = -1;
        } else if (vres != TD_AF_OK) {
            td_dl_demote_or_unlink(full, fname, tr.id, q);
            full[0] = 0, r = -1;
        }
    }
    /* Serialize slot completion + manifest commit with tda_dl_clear() so cancelled downloads never reappear. */
    td_dl_io_lock();
    td_lock();
    if (td.dl_q && td.dl_q[slot].state == TD_DL_ACTIVE && !strcmp(td.dl_q[slot].t.id, tr.id)) {
        wanted = 1; /* every way to cancel frees the slot */
        again = r == 0 || (r < 0 && (get_wifisignal() <= 0 || (r == -1 && td_dl_try_again())));
        if (again) {
            td.dl_q[slot].state = TD_DL_WAIT;
            td.dl_paused = &td.dl_q[slot];
        } else {
            td.dl_q[slot].state = 0;
            td.dl_q[slot].t.id[0] = 0;
        }
    }
    td_unlock();
    if (r == 1 && wanted && fname[0] && fsz >= 4096) {
        if (td_dl_record_done_locked(&tr, fname, (unsigned)fsz) == 0)
            saved = 1;
        else
            td_dl_demote_or_unlink(full, fname, tr.id, q);
    } else if (full[0]) {
        unlink(full);
    }
    td_dl_io_unlock();
    if (!again) tdn_part_drop(&td.dl_part), td_dl_dash_drop(), td.dl_tries = 0, td.dl_tried_at = 0;
    if (wanted && !again && !saved) td.dl_failed = 1;
    if (wanted && !again && (!saved || !td_has_dl_wait((td_conf_t *)0))) td.dlq_dirty = 1;
    if (saved)
        td_dl_bundle_extras(c, sink, &tr);
    else
        td_dl_bump();
next:
    /* Yield after one track so higher-priority playback/browse jobs run next; re-enqueue if more remain. */
    if (get_wifisignal() > 0 && m1_card_mounted() && td_has_dl_wait((td_conf_t *)0))
        (void)td_enqueue(TD_J_DL, -1, "", "", 0, "");
}

void td_image_note(const char *id, const char *url) {
    unsigned key = td_hash(id), i, len = (unsigned)strlen(url) + 1u;
    char *copy;
    for (i = 0; i < TD_IMAGES && td.img[i].url; ++i)
        if (td.img[i].key == key) return;
    copy = (char *)calloc(1, len);
    if (!copy) return;
    memcpy(copy, url, len);
    i = td.img_at++ % TD_IMAGES;
    free(td.img[i].url);
    td.img[i].key = key, td.img[i].url = copy;
}

static int td_cover_is_bad(unsigned key) {
    int i;
    for (i = 0; i < TD_COV_BAD; ++i)
        if (td.cov_bad[i] == key) return 1;
    return 0;
}

/* The address of the photo behind a TD_PHOTO_ID, 1 when there is one. */
static int td_photo_address(td_conf_t *c, sbn_sink_t *sink, const char *id, char *url, unsigned cap) {
    char path[128], pic[TD_COVER] = "";
    int refreshed = 0, r;
    if (td_cover_is_bad(td_hash(id))) return 0; /* (a page asks again and again) */
    if (!tda_artist_picture(id + 2, pic, sizeof pic)) {
        snprintf(path, sizeof path, "/artists/%s?countryCode=%s", id + 2, td_cc(c));
        r = tdn_api(c, (const char *)0, path, (const char *)0, sink, &refreshed);
        if (refreshed) td_save_conf_from_worker(c, 1);
        if (r != TD_OK) return 0;
        tdp_artist_picture(sink->data, sink->used, pic, sizeof pic);
    }
    if (pic[0] && tdp_cover_url(pic, TD_COVER_PX, url, cap) == 0) return 1;
    td.cov_bad[td.cov_bad_at++ % TD_COV_BAD] = td_hash(id);
    return 0;
}

/* The address of a cover id, 1 when there is one. */
static int td_cover_address(td_conf_t *c, sbn_sink_t *sink, const char *id, char *url, unsigned cap) {
    unsigned key, i;
    if (id[0] == TD_PHOTO_ID) return td_photo_address(c, sink, id, url, cap);
    if (id[0] != TD_IMAGE_ID) return tdp_cover_url(id, TD_COVER_PX, url, cap) == 0;
    key = td_hash(id);
    for (i = 0; i < TD_IMAGES && td.img[i].url; ++i)
        if (td.img[i].key == key) {
            td_str_copy(url, cap, td.img[i].url);
            return 1;
        }
    return 0;
}

static const char *td_cov_dir(void) {
    if (!td.cov_dir[0]) {
        mkdir(CARD_DIR, 0755);
        mkdir(CARD_DIR "/tidal", 0755);
        if (mkdir(TD_COV_DIR_CARD, 0755) == 0 || access(TD_COV_DIR_CARD, F_OK) == 0)
            td_str_copy(td.cov_dir, sizeof td.cov_dir, TD_COV_DIR_CARD);
        else {
            mkdir("/tmp/m1plus-td", 0755);
            mkdir(TD_COV_DIR_TMP, 0755);
            td_str_copy(td.cov_dir, sizeof td.cov_dir, TD_COV_DIR_TMP);
        }
    }
    return td.cov_dir;
}

static void td_stat_set(int kind, const char *key, int state, int code) {
    unsigned h = td_hash(key), i;
    for (i = 0; i < TD_STATS; ++i)
        if (td.st[i].kind == kind && td.st[i].key == h) {
            td.st[i].code = code;
            td.st[i].at = (unsigned)time_now_ms();
            td.st[i].when = (unsigned)time((long *)0);
            __sync_synchronize();
            td.st[i].state = state;
            return;
        }
    i = td.stat_next++ % TD_STATS;
    td.st[i].kind = kind;
    td.st[i].key = h;
    td.st[i].code = code;
    td.st[i].at = (unsigned)time_now_ms();
    td.st[i].when = (unsigned)time((long *)0);
    __sync_synchronize();
    td.st[i].state = state;
}

/* How long an answer stands, in seconds; 0: for good. The collection has its own (tda_sync_due). */
static unsigned td_keep_s(int kind) {
    switch (kind) {
    case TD_K_PLAYLIST:
        return TD_KEEP_PLAYLIST_S;
    case TD_K_MIX_ITEMS:
    case TD_K_FEED:
    case TD_K_EXPLORE:
    case TD_K_GENRES:
    case TD_K_ARTIST_ALBUMS:
    case TD_K_ARTIST_TRACKS:
        return TD_KEEP_FEED_S;
    }
    return 0;
}

static int td_stat_old(const td_stat_t *st) {
    unsigned keep = td_keep_s(st->kind);
    return st->state == TD_ST_OK && keep && (unsigned)time((long *)0) - st->when >= keep && get_wifisignal() > 0;
}

int tda_may_fetch(int kind, const char *key) {
    unsigned h = td_hash(key), i;
    for (i = 0; i < TD_STATS; ++i)
        if (td.st[i].kind == kind && td.st[i].key == h) {
            int code = td.st[i].code;
            if (td.st[i].state == TD_ST_NONE || td_stat_old(&td.st[i])) return 1;
            if (td.st[i].state != TD_ST_FAIL || get_wifisignal() <= 0) return 0;
            if (code == TD_NOWIFI) return 1;
            /* TD_UNAUTH and the rest wait for the user. */
            return (code == TD_NET || code == TD_PARSE) && (unsigned)time_now_ms() - td.st[i].at >= TD_RETRY_MS;
        }
    return 1;
}

int tda_state(int kind, const char *key, int *code) {
    unsigned h = td_hash(key), i;
    if (code) *code = TD_OK;
    for (i = 0; i < TD_STATS; ++i)
        if (td.st[i].kind == kind && td.st[i].key == h) {
            if (code) *code = td.st[i].code;
            return td.st[i].state;
        }
    return TD_ST_NONE;
}

void tda_reopen(int kind, const char *key) {
    unsigned h = td_hash(key), i;
    int cut = tda_cut(kind, key) && get_wifisignal() > 0;
    for (i = 0; i < TD_STATS; ++i)
        if (td.st[i].kind == kind && td.st[i].key == h &&
            (td_stat_old(&td.st[i]) || (cut && td.st[i].state == TD_ST_OK) ||
             (td.st[i].state == TD_ST_FAIL && td.st[i].code != TD_UNAUTH &&
              (td.st[i].code != TD_NOWIFI || get_wifisignal() > 0)))) {
            td.st[i].code = TD_OK;
            __sync_synchronize();
            td.st[i].state = TD_ST_NONE;
        }
}

void tda_refresh_lists(void) {
    unsigned i;
    for (i = 0; i < TD_STATS; ++i)
        if (td.st[i].state == TD_ST_OK && td_keep_s(td.st[i].kind)) td.st[i].state = TD_ST_NONE;
}

/* A new session: what the old one was refused may be asked for again. Only after the user's own sign-in or refresh: a
 * request TIDAL refuses under a renewed token too would otherwise clear the others and be cleared by them for ever. */
static void td_stat_clear_unauth(void) {
    unsigned i;
    for (i = 0; i < TD_STATS; ++i)
        if (td.st[i].state == TD_ST_FAIL && td.st[i].code == TD_UNAUTH) {
            td.st[i].code = TD_OK;
            __sync_synchronize();
            td.st[i].state = TD_ST_NONE;
        }
}

static int td_has_nowifi_fail(void) {
    unsigned i;
    for (i = 0; i < TD_STATS; ++i)
        if (td.st[i].state == TD_ST_FAIL && td.st[i].code == TD_NOWIFI) return 1;
    return 0;
}

static int td_has_dl_wait(td_conf_t *c_out) {
    int i, any = 0;
    if (td_dl_not_yet()) return 0;
    td_lock();
    if (td.signed_in && td.dl_q)
        for (i = 0; i < TD_DL_QMAX; ++i)
            if (td.dl_q[i].state == TD_DL_WAIT) {
                any = 1;
                if (c_out) *c_out = td.conf;
                break;
            }
    td_unlock();
    return any;
}

unsigned tda_gen(void) {
    int wifi = get_wifisignal() > 0;
    if (wifi && !td.was_wifi) {
        td.was_wifi = 1;
        if (td_has_nowifi_fail()) td_bump();
        if (td_has_dl_wait((td_conf_t *)0) && td_enqueue(TD_J_DL, -1, "", "", 0, "") == TD_OK) td_awake_arm();
    } else if (!wifi) {
        td.was_wifi = 0;
    }
    return td.gen;
}
unsigned tda_gen_rows(void) {
    (void)tda_gen(); /* (the Wi-Fi may be back) */
    return td.rows;
}
unsigned tda_cover_gen(void) { return td.cgen; }

int tda_signed_in(void) {
    td_ensure_loaded();
    return td.signed_in;
}

int tda_conf_get(td_conf_t *out) {
    td_ensure_loaded();
    if (!out) return td.signed_in;
    td_lock();
    *out = td.conf;
    td_unlock();
    return td.signed_in;
}

int tda_quality_get(void) {
    td_ensure_loaded();
    return td.quality;
}

int tda_quality_set(int q) {
    td_ensure_loaded();
    if (q < 0 || q >= TD_Q_COUNT) return -1;
    if (q == td.quality) return 0;
    td.quality = q;
    /* Invalidate cached URLs and stream specs so next track uses the new quality. */
    td_lock();
    memset(td.ucache, 0, sizeof td.ucache);
    memset(&td.p_info, 0, sizeof td.p_info);
    td_unlock();
    tdn_quality_save(q);
    td_mark();
    return 0;
}

int tda_dl_quality_get(void) {
    td_ensure_loaded();
    return td.dl_quality;
}

int tda_dl_quality_eff(void) {
    td_ensure_loaded();
    return td.dl_quality >= 0 && td.dl_quality < TD_Q_COUNT ? td.dl_quality : td.quality;
}

int tda_dl_quality_set(int q) {
    char buf[3];
    td_ensure_loaded();
    if (q != TD_DQ_SAME && (q < 0 || q >= TD_Q_COUNT)) return -1;
    if (q == td.dl_quality) return 0;
    buf[0] = q == TD_DQ_SAME ? 's' : (char)('0' + q);
    buf[1] = '\n', buf[2] = 0;
    if (home_write_atomic(TD_DL_Q_FILE, buf) != 0) return -1;
    td.dl_quality = q;
    td_mark();
    return 0;
}

/* Detail cache helpers */
static void td_stat_clear_hash(int kind, unsigned h) {
    unsigned i;
    for (i = 0; i < TD_STATS; ++i)
        if (td.st[i].kind == kind && td.st[i].key == h) {
            td.st[i].kind = 0;
            td.st[i].key = 0;
            td.st[i].code = TD_OK;
            __sync_synchronize();
            td.st[i].state = TD_ST_NONE;
        }
}

static void td_detail_free_slot(td_detail_t *d) {
    free(d->tracks.v), d->tracks.v = (td_track_t *)0, d->tracks.n = 0;
    free(d->track_idx), d->track_idx = (int *)0;
    d->etag[0] = 0;
    free(d->albums.v), d->albums.v = (td_album_t *)0, d->albums.n = 0;
    free(d->artists.v), d->artists.v = (td_artist_t *)0, d->artists.n = 0;
    free(d->playlists.v), d->playlists.v = (td_playlist_t *)0, d->playlists.n = 0;
    free(d->credits.v), d->credits.v = (td_credit_t *)0, d->credits.n = 0;
    tda_free_feed(&d->feed);
    free(d->bio_text), d->bio_text = (char *)0, d->bio_src[0] = 0;
    d->picture[0] = 0;
    d->total = 0, d->part = 0, d->cut = 0;
    d->kind = 0, d->key = 0, d->lru = 0, d->ver = 0;
}

static td_detail_t *td_detail_find(int kind, const char *key) {
    unsigned h = td_hash(key), i;
    for (i = 0; i < TD_DETAIL_SLOTS; ++i)
        if (td.detail[i].kind == kind && td.detail[i].key == h) {
            td.detail[i].lru = ++td.detail_lru;
            return &td.detail[i];
        }
    return (td_detail_t *)0;
}

static td_detail_t *td_detail_alloc(int kind, const char *key) {
    td_detail_t *d = td_detail_find(kind, key);
    unsigned i, best = 0;
    if (d) return d;
    for (i = 0; i < TD_DETAIL_SLOTS; ++i) {
        if (!td.detail[i].kind) {
            best = i;
            break;
        }
        if (td.detail[i].lru < td.detail[best].lru) best = i;
    }
    d = &td.detail[best];
    if (d->kind) td_stat_clear_hash(d->kind, d->key);
    td_detail_free_slot(d);
    d->kind = kind;
    d->key = td_hash(key);
    d->lru = ++td.detail_lru;
    return d;
}

void td_explore_key(int ex_kind, const char *genre_path, char *out, unsigned cap) {
    snprintf(out, cap, "%d:%s", ex_kind, genre_path ? genre_path : "");
}

/* Worker routines */
static const char *td_cc(const td_conf_t *c) { return c->country_code[0] ? c->country_code : "US"; }

static void td_save_conf_from_worker(const td_conf_t *c, int signed_in) {
    td_lock();
    td.conf = *c;
    td.signed_in = signed_in;
    td_unlock();
}

static void td_clear_all_caches(void) {
    int i;
    m1_cancel_bump(&td.cache_drop);
    m1_cancel_bump(&td.dl_stop);
    td_lock();
    free(td.col_tracks.v), td.col_tracks.v = (td_track_t *)0, td.col_tracks.n = 0;
    free(td.col_albums.v), td.col_albums.v = (td_album_t *)0, td.col_albums.n = 0;
    free(td.col_artists.v), td.col_artists.v = (td_artist_t *)0, td.col_artists.n = 0;
    free(td.col_playlists.v), td.col_playlists.v = (td_playlist_t *)0, td.col_playlists.n = 0;
    for (i = 0; i < TD_FAV_KINDS; ++i)
        free(td.fav_ids[i]), td.fav_ids[i] = (char (*)[TD_ID])0, td.fav_n[i] = 0, td.fav_cap[i] = 0;
    free(td.genres.v), td.genres.v = (td_genre_t *)0, td.genres.n = 0;
    memset(td.recent, 0, sizeof td.recent), td.recent_n = 0;
    td.search_want[0] = 0, td.search_done = 0, ++td.search_seq, td.search_done_seq = td.search_seq;
    free(td.sr_tracks.v), td.sr_tracks.v = (td_track_t *)0, td.sr_tracks.n = 0;
    free(td.sr_albums.v), td.sr_albums.v = (td_album_t *)0, td.sr_albums.n = 0;
    free(td.sr_artists.v), td.sr_artists.v = (td_artist_t *)0, td.sr_artists.n = 0;
    free(td.sr_playlists.v), td.sr_playlists.v = (td_playlist_t *)0, td.sr_playlists.n = 0;
    for (i = 0; i < TD_DETAIL_SLOTS; ++i) td_detail_free_slot(&td.detail[i]);
    memset(td.ucache, 0, sizeof td.ucache);
    memset(&td.p_info, 0, sizeof td.p_info);
    for (i = 0; i < TD_LY_SLOTS; ++i)
        free(td.ly[i].text), td.ly[i].text = (char *)0, td.ly[i].n = 0, td.ly[i].id[0] = 0;
    ++td.ly_gen;
    memset(td.pstar, 0, sizeof td.pstar);
    memset(td.st, 0, sizeof td.st);
    td.sync_at = 0;
    td_unlock();
    unlink(TD_COL_IDX);
    unlink(TD_RECENT_IDX);
}

static void *td_shrink(void *buf, int n, unsigned elem_sz) {
    void *fit;
    if (!buf) return (void *)0;
    if (n <= 0) {
        free(buf);
        return (void *)0;
    }
    fit = calloc((unsigned)n, elem_sz);
    if (!fit) return buf;
    memcpy(fit, buf, (unsigned)n * elem_sz);
    free(buf);
    return fit;
}

static void td_run_job(const td_slot_t *s, sbn_sink_t *sink);

/* A song someone waits for, then its lyrics, go before the next page of a long list. The sink is free then; the job may
 * renew the token. */
static void td_run_waiting_song(td_conf_t *c, sbn_sink_t *sink) {
    int k, i;
    for (k = 0; k < 2 * TD_SLOTS; ++k) {
        td_slot_t job;
        i = k % TD_SLOTS;
        if (td.q[i].state != SLOT_WAIT || td.q[i].job != (k < TD_SLOTS ? TD_J_PLAYURL : TD_J_LYRICS) ||
            !__sync_bool_compare_and_swap(&td.q[i].state, SLOT_WAIT, SLOT_RUN))
            continue;
        job = td.q[i];
        td_run_job(&job, sink);
        __sync_synchronize();
        td.q[i].state = SLOT_FREE;
        td_lock();
        *c = td.conf;
        td_unlock();
    }
}

typedef int (*td_page_fn)(const char *js, unsigned len, void *out, int max_n, int *total, int *consumed);

static int td_parse_tracks_cb(const char *js, unsigned len, void *out, int max_n, int *total, int *consumed) {
    return tdp_tracks_page(js, len, (td_track_t *)out, max_n, total, consumed);
}

static int td_parse_albums_cb(const char *js, unsigned len, void *out, int max_n, int *total, int *consumed) {
    return tdp_albums_page(js, len, (td_album_t *)out, max_n, total, consumed);
}

static int td_parse_artists_cb(const char *js, unsigned len, void *out, int max_n, int *total, int *consumed) {
    return tdp_artists_page(js, len, (td_artist_t *)out, max_n, total, consumed);
}

static int td_parse_playlists_cb(const char *js, unsigned len, void *out, int max_n, int *total, int *consumed) {
    return tdp_playlists_page(js, len, (td_playlist_t *)out, max_n, total, consumed);
}

static int td_parse_mixes_cb(const char *js, unsigned len, void *out, int max_n, int *total, int *consumed) {
    int n = tdp_mixes_page(js, len, (td_playlist_t *)out, max_n);
    (void)total;
    *consumed = n > 0 ? n : 0;
    return n;
}

/* keep: when a later page fails (not for want of a session), *out_v holds the pages before it beside the error; without
 * it a failure leaves nothing.
 * cut: the list ended before the total TIDAL gave, or max_n of it. Counted in rows as they came, as some are left out;
 * an answer without an error can be short too. */
static int td_fetch_paged_tot(td_conf_t *c, sbn_sink_t *sink, const char *base_q, int page_lim, int max_n,
                              unsigned elem_sz, td_page_fn parse, int keep, void **out_v, int *out_n, int *total_out,
                              int *cut) {
    char *v = (char *)calloc((unsigned)max_n, elem_sz);
    char path[288];
    int n = 0, offset = 0, pages = 0, total = 0, said = 0, r = TD_OK, refreshed = 0;
    /* Enough full pages for max_n, and some to spare for short ones; a server answering a row at a time is cut off. */
    int max_pages = (max_n + page_lim - 1) / page_lim + TD_MAX_PAGES;
    int v2 = sbn_prefix(base_q, "v2/"); /* its lists come whole */
    *out_v = (void *)0, *out_n = 0;
    if (total_out) *total_out = 0;
    if (cut) *cut = 1;
    if (!v) return TD_NOMEM;
    while (pages < max_pages && n < max_n) {
        int want = max_n - n < page_lim ? max_n - n : page_lim, got, step = 0;
        td_run_waiting_song(c, sink);
        if (v2)
            td_str_copy(path, sizeof path, base_q);
        else
            snprintf(path, sizeof path, "%s&limit=%d&offset=%d", base_q, want, offset);
        r = tdn_api(c, (const char *)0, path, (const char *)0, sink, &refreshed);
        if (refreshed) td_save_conf_from_worker(c, 1);
        if (r != TD_OK) break;
        got = parse(sink->data, sink->used, v + (unsigned)n * elem_sz, max_n - n, &total, &step);
        if (got < 0) {
            r = TD_PARSE;
            break;
        }
        if (step < got) step = got;
        if (total > 0) said = total; /* (an empty page may come without it) */
        n += got;
        offset += step;
        ++pages;
        if (v2 || step == 0 || (total > 0 && offset >= total) || (total <= 0 && step < want)) break;
    }
    if (r != TD_OK && (!keep || !n || r == TD_UNAUTH)) {
        free(v);
        return r;
    }
    *out_v = td_shrink(v, n, elem_sz);
    *out_n = n;
    if (total_out) *total_out = total;
    if (cut) *cut = r != TD_OK || offset < (said < max_n ? said : max_n);
    return r;
}

static int td_fetch_paged(td_conf_t *c, sbn_sink_t *sink, const char *base_q, int page_lim, int max_n, unsigned elem_sz,
                          td_page_fn parse, int keep, void **out_v, int *out_n) {
    return td_fetch_paged_tot(c, sink, base_q, page_lim, max_n, elem_sz, parse, keep, out_v, out_n, (int *)0, (int *)0);
}

static int td_fetch_tracks_paged(td_conf_t *c, sbn_sink_t *sink, const char *base_q, int page_lim, int max_n,
                                 td_track_t **out_v, int *out_n, int *cut) {
    void *raw = (void *)0;
    int r = td_fetch_paged_tot(c, sink, base_q, page_lim, max_n, sizeof **out_v, td_parse_tracks_cb, 0, &raw, out_n,
                               (int *)0, cut);
    *out_v = (td_track_t *)raw;
    return r;
}

static int td_fetch_albums_paged(td_conf_t *c, sbn_sink_t *sink, const char *base_q, int page_lim, int max_n,
                                 td_album_t **out_v, int *out_n) {
    void *raw = (void *)0;
    int r = td_fetch_paged(c, sink, base_q, page_lim, max_n, sizeof **out_v, td_parse_albums_cb, 0, &raw, out_n);
    *out_v = (td_album_t *)raw;
    return r;
}

static int td_fetch_artists_paged(td_conf_t *c, sbn_sink_t *sink, const char *base_q, int page_lim, int max_n,
                                  td_artist_t **out_v, int *out_n) {
    void *raw = (void *)0;
    int r = td_fetch_paged(c, sink, base_q, page_lim, max_n, sizeof **out_v, td_parse_artists_cb, 0, &raw, out_n);
    *out_v = (td_artist_t *)raw;
    return r;
}

static int td_fetch_playlists_paged(td_conf_t *c, sbn_sink_t *sink, const char *base_q, int page_lim, int max_n,
                                    td_playlist_t **out_v, int *out_n) {
    void *raw = (void *)0;
    int r = td_fetch_paged(c, sink, base_q, page_lim, max_n, sizeof **out_v, td_parse_playlists_cb, 0, &raw, out_n);
    *out_v = (td_playlist_t *)raw;
    return r;
}

static int td_fav_cap(int kind) { return kind == TD_FAV_TRACK ? TD_MAX_FAV_IDS : TD_MAX_FAV_OTHER; }

static void td_run_sync(td_conf_t *c, sbn_sink_t *sink) {
    static const char *const fav_key[TD_FAV_KINDS] = {"TRACK", "ALBUM", "ARTIST", "PLAYLIST"};
    char base_q[256];
    int r, r_al, r_ar, r_up, r_fp, r_fi, failed = TD_OK, refreshed = 0, got, i, j, k;
    td_track_t *tv = (td_track_t *)0;
    td_album_t *av = (td_album_t *)0;
    td_artist_t *arv = (td_artist_t *)0;
    td_playlist_t *pv = (td_playlist_t *)0, *upv = (td_playlist_t *)0, *fpv = (td_playlist_t *)0;
    char (*fv[TD_FAV_KINDS])[TD_ID] = {(char (*)[TD_ID])0};
    int tn = 0, an = 0, arn = 0, pn = 0, upn = 0, fpn = 0, fn[TD_FAV_KINDS] = {0};

    if (!c->user_id || !c->country_code[0]) {
        r = tdn_fetch_session(c, sink);
        if (r == TD_UNAUTH && c->refresh_token[0]) r = tdn_refresh_token(c, sink);
        if (r != TD_OK) {
            td_stat_set(TD_K_SYNC, "", TD_ST_FAIL, r);
            return;
        }
        tdn_conf_save(c);
        td_save_conf_from_worker(c, 1);
    }

    /* 1. Favorite tracks (paginated) */
    {
        void *raw = (void *)0;
        int ttot = 0;
        snprintf(base_q, sizeof base_q, "/users/%u/favorites/tracks?order=DATE&orderDirection=DESC&countryCode=%s",
                 c->user_id, td_cc(c));
        r = td_fetch_paged_tot(c, sink, base_q, 50, TD_MAX_TRACKS, sizeof *tv, td_parse_tracks_cb, 0, &raw, &tn, &ttot,
                               (int *)0);
        tv = (td_track_t *)raw;
        if (r != TD_OK) {
            td_stat_set(TD_K_SYNC, "", TD_ST_FAIL, r);
            return;
        }
        td_lock();
        free(td.col_tracks.v), td.col_tracks.v = tv, td.col_tracks.n = tn;
        td.col_tracks_total = ttot > tn ? ttot : 0;
        td_unlock();
    }
    if (tn > 0) td_bump();

    /* 2. Favorite albums (paginated) */
    snprintf(base_q, sizeof base_q, "/users/%u/favorites/albums?order=DATE&orderDirection=DESC&countryCode=%s",
             c->user_id, td_cc(c));
    r_al = td_fetch_albums_paged(c, sink, base_q, 50, TD_MAX_ALBUMS, &av, &an);
    if (r_al == TD_UNAUTH) {
        td_stat_set(TD_K_SYNC, "", TD_ST_FAIL, r_al);
        return;
    }
    if (r_al != TD_OK && failed == TD_OK) failed = r_al;

    /* 3. Favorite artists (paginated) */
    snprintf(base_q, sizeof base_q, "/users/%u/favorites/artists?order=DATE&orderDirection=DESC&countryCode=%s",
             c->user_id, td_cc(c));
    r_ar = td_fetch_artists_paged(c, sink, base_q, 50, TD_MAX_ARTISTS, &arv, &arn);
    if (r_ar != TD_OK && failed == TD_OK) failed = r_ar;

    /* 4. User playlists + Favorite playlists (paginated, merged, deduplicated by UUID) */
    snprintf(base_q, sizeof base_q, "/users/%u/playlists?order=DATE&orderDirection=DESC&countryCode=%s", c->user_id,
             td_cc(c));
    r_up = td_fetch_playlists_paged(c, sink, base_q, 50, TD_MAX_PLAYLISTS, &upv, &upn);
    snprintf(base_q, sizeof base_q, "/users/%u/favorites/playlists?order=DATE&orderDirection=DESC&countryCode=%s",
             c->user_id, td_cc(c));
    r_fp = td_fetch_playlists_paged(c, sink, base_q, 50, TD_MAX_PLAYLISTS, &fpv, &fpn);
    if (r_up == TD_OK && r_fp == TD_OK && upn + fpn > 0) {
        int cap = upn + fpn < TD_MAX_PLAYLISTS ? upn + fpn : TD_MAX_PLAYLISTS;
        pv = (td_playlist_t *)calloc((unsigned)cap, sizeof *pv);
        if (pv) {
            for (i = 0; i < upn && pn < cap; ++i) pv[pn++] = upv[i];
            for (i = 0; i < fpn && pn < cap; ++i) {
                int dup = 0;
                for (j = 0; j < pn; ++j)
                    if (!strcmp(pv[j].id, fpv[i].id)) {
                        dup = 1;
                        break;
                    }
                if (!dup) pv[pn++] = fpv[i];
            }
            pv = (td_playlist_t *)td_shrink(pv, pn, sizeof *pv);
        }
    } else if ((r_up != TD_OK || r_fp != TD_OK) && failed == TD_OK) {
        failed = r_up != TD_OK ? r_up : r_fp;
    }
    free(upv);
    free(fpv);

    /* 5. Favorite IDs (tracks, albums, artists, playlists in one call) */
    snprintf(base_q, sizeof base_q, "/users/%u/favorites/ids?countryCode=%s", c->user_id, td_cc(c));
    r_fi = tdn_api(c, (const char *)0, base_q, (const char *)0, sink, &refreshed);
    if (refreshed) td_save_conf_from_worker(c, 1);
    if (r_fi == TD_OK) {
        for (k = 0; k < TD_FAV_KINDS; ++k) {
            int cap = td_fav_cap(k);
            fv[k] = (char (*)[TD_ID])calloc((unsigned)cap, sizeof *fv[k]);
            if (!fv[k]) {
                r_fi = TD_NOMEM;
                break;
            }
            got = k == TD_FAV_TRACK ? tdp_fav_ids(sink->data, sink->used, fv[k], cap)
                                    : tdp_fav_ids_of(sink->data, sink->used, fav_key[k], fv[k], cap);
            if (got == -2 && k != TD_FAV_TRACK) got = 0;
            if (got < 0) {
                r_fi = TD_PARSE;
                break;
            }
            fn[k] = got;
        }
        if (r_fi != TD_OK)
            for (k = 0; k < TD_FAV_KINDS; ++k) free(fv[k]), fv[k] = (char (*)[TD_ID])0, fn[k] = 0;
    }
    if (r_fi != TD_OK && failed == TD_OK) failed = r_fi;

    td_lock();
    if (r_al == TD_OK) free(td.col_albums.v), td.col_albums.v = av, td.col_albums.n = an;
    if (r_ar == TD_OK) free(td.col_artists.v), td.col_artists.v = arv, td.col_artists.n = arn;
    if (r_up == TD_OK && r_fp == TD_OK) free(td.col_playlists.v), td.col_playlists.v = pv, td.col_playlists.n = pn;
    if (r_fi == TD_OK && fv[TD_FAV_TRACK])
        for (k = 0; k < TD_FAV_KINDS; ++k) {
            free(td.fav_ids[k]);
            td.fav_ids[k] = fv[k], td.fav_n[k] = fn[k], td.fav_cap[k] = fv[k] ? td_fav_cap(k) : 0;
        }
    if (failed == TD_OK) td.sync_at = (unsigned)time_now_ms();
    td_unlock();
    if (failed == TD_OK) td_col_save_disk();
    td_stat_set(TD_K_SYNC, "", failed == TD_OK ? TD_ST_OK : TD_ST_FAIL, failed);
}

static void td_run_detail_tracks(td_conf_t *c, sbn_sink_t *sink, int stat_kind, const char *key, const char *base_q,
                                 int page_lim, int max_n) {
    void *raw = (void *)0;
    int tn = 0, cut,
        r = td_fetch_paged_tot(c, sink, base_q, page_lim, max_n, sizeof(td_track_t), td_parse_tracks_cb, 1, &raw, &tn,
                               (int *)0, &cut);
    td_track_t *tv = (td_track_t *)raw;
    if (r != TD_OK && !tn) {
        td_stat_set(stat_kind, key, TD_ST_FAIL, r);
        return;
    }
    td_lock();
    {
        td_detail_t *d = td_detail_alloc(stat_kind, key);
        free(d->tracks.v);
        d->tracks.v = tv, d->tracks.n = tn;
        d->part = max_n == page_lim && tn > 0;
        d->cut = cut && stat_kind == TD_K_MIX_ITEMS;
    }
    td_unlock();
    td_stat_set(stat_kind, key, r == TD_OK ? TD_ST_OK : TD_ST_FAIL, r); /* FAIL: asked again when reopened */
}

static void td_run_detail_albums(td_conf_t *c, sbn_sink_t *sink, int stat_kind, const char *key, const char *base_q,
                                 int page_lim, int max_n) {
    void *raw = (void *)0;
    int an = 0,
        r = td_fetch_paged(c, sink, base_q, page_lim, max_n, sizeof(td_album_t), td_parse_albums_cb, 1, &raw, &an);
    td_album_t *av = (td_album_t *)raw;
    if (r != TD_OK && !an) {
        td_stat_set(stat_kind, key, TD_ST_FAIL, r);
        return;
    }
    td_lock();
    {
        td_detail_t *d = td_detail_alloc(stat_kind, key);
        free(d->albums.v);
        d->albums.v = av, d->albums.n = an;
        d->part = max_n == page_lim && an > 0;
    }
    td_unlock();
    td_stat_set(stat_kind, key, r == TD_OK ? TD_ST_OK : TD_ST_FAIL, r); /* FAIL: asked again when reopened */
}

static int td_ci_eq(const char *a, const char *b) {
    while (*a && *b) {
        int ca = (unsigned char)*a, cb = (unsigned char)*b;
        if (ca >= 'A' && ca <= 'Z') ca += 32;
        if (cb >= 'A' && cb <= 'Z') cb += 32;
        if (ca != cb) return 0;
        ++a, ++b;
    }
    return *a == 0 && *b == 0;
}

static int td_album_score(const td_album_t *a) {
    return (a->hires ? 4 : 0) + ((a->flags & TD_AF_LOSSLESS) ? 2 : 0) + ((a->flags & TD_AF_EXPLICIT) ? 1 : 0);
}

static int td_album_same(const td_album_t *a, const td_album_t *b) {
    if (!strcmp(a->id, b->id)) return 1;
    if (!td_ci_eq(a->title, b->title)) return 0;
    return !a->tracks || !b->tracks || a->tracks == b->tracks;
}

static void td_run_artist_albums(td_conf_t *c, sbn_sink_t *sink, const char *id) {
    static const char *const filt[2] = {[TD_AG_ALBUM] = "", [TD_AG_SINGLE] = "&filter=EPSANDSINGLES"};
    td_album_t *all = (td_album_t *)calloc(TD_MAX_ALBUMS, sizeof *all);
    char path[256], pic[TD_COVER];
    int n = 0, k, i, j, any_ok = 0, first_err = TD_OK, refreshed = 0;
    pic[0] = 0;
    if (!all) {
        td_stat_set(TD_K_ARTIST_ALBUMS, id, TD_ST_FAIL, TD_NOMEM);
        return;
    }
    if (!tda_artist_picture(id, pic, sizeof pic)) {
        snprintf(path, sizeof path, "/artists/%s?countryCode=%s", id, td_cc(c));
        if (tdn_api(c, (const char *)0, path, (const char *)0, sink, &refreshed) == TD_OK)
            tdp_artist_picture(sink->data, sink->used, pic, sizeof pic);
        if (refreshed) td_save_conf_from_worker(c, 1);
    }
    for (k = 0; k < 2 && n < TD_MAX_ALBUMS; ++k) {
        td_album_t *part = (td_album_t *)0;
        int pn = 0, r;
        snprintf(path, sizeof path, "/artists/%s/albums?countryCode=%s%s", id, td_cc(c), filt[k]);
        r = td_fetch_albums_paged(c, sink, path, 50, TD_MAX_ALBUMS - n, &part, &pn);
        if (r == TD_OK) {
            any_ok = 1;
            for (i = 0; i < pn; ++i) {
                int dup = -1;
                if (part[i].flags & TD_AF_NONSTEREO) continue;
                part[i].flags =
                    (unsigned char)((part[i].flags & ~TD_AF_GROUP_MASK) | ((unsigned)k << TD_AF_GROUP_SHIFT));
                for (j = 0; j < n; ++j)
                    if (td_album_same(&all[j], &part[i])) {
                        dup = j;
                        break;
                    }
                if (dup >= 0) {
                    if (td_album_score(&part[i]) > td_album_score(&all[dup])) {
                        unsigned char grp = (unsigned char)(all[dup].flags & TD_AF_GROUP_MASK);
                        all[dup] = part[i];
                        all[dup].flags = (unsigned char)((all[dup].flags & ~TD_AF_GROUP_MASK) | grp);
                    }
                } else if (n < TD_MAX_ALBUMS) {
                    all[n++] = part[i];
                }
            }
        } else {
            if (first_err == TD_OK) first_err = r;
            if (r == TD_UNAUTH || r == TD_NOWIFI) {
                free(part);
                free(all);
                td_stat_set(TD_K_ARTIST_ALBUMS, id, TD_ST_FAIL, r);
                return;
            }
        }
        free(part);
    }
    if (!any_ok) {
        free(all);
        td_stat_set(TD_K_ARTIST_ALBUMS, id, TD_ST_FAIL, first_err);
        return;
    }
    all = (td_album_t *)td_shrink(all, n, sizeof *all);
    td_lock();
    {
        td_detail_t *d = td_detail_alloc(TD_K_ARTIST_ALBUMS, id);
        free(d->albums.v);
        d->albums.v = all, d->albums.n = n;
        if (pic[0]) td_str_copy(d->picture, sizeof d->picture, pic);
    }
    td_unlock();
    td_stat_set(TD_K_ARTIST_ALBUMS, id, TD_ST_OK, TD_OK);
}

static void td_run_detail_playlists(td_conf_t *c, sbn_sink_t *sink, int stat_kind, const char *key, const char *base_q,
                                    int page_lim, int max_n, td_page_fn parse) {
    void *raw = (void *)0;
    int pn = 0, r = td_fetch_paged(c, sink, base_q, page_lim, max_n, sizeof(td_playlist_t), parse, 1, &raw, &pn);
    td_playlist_t *pv = (td_playlist_t *)raw;
    if (r != TD_OK && !pn) {
        td_stat_set(stat_kind, key, TD_ST_FAIL, r);
        return;
    }
    td_lock();
    {
        td_detail_t *d = td_detail_alloc(stat_kind, key);
        free(d->playlists.v);
        d->playlists.v = pv, d->playlists.n = pn;
        d->part = max_n == page_lim && pn > 0;
    }
    td_unlock();
    td_stat_set(stat_kind, key, r == TD_OK ? TD_ST_OK : TD_ST_FAIL, r); /* FAIL: asked again when reopened */
}

void td_radio_key(int artist, const char *id, char *out, unsigned cap) {
    snprintf(out, cap, "%s:%s", artist ? "a" : "t", id ? id : "");
}

/* The words of a feed come in English or Chinese; v2 refuses a language it does not know. */
static const char *td_locale(void) {
    const char *l = locale_info();
    return l && l[LOCALE_LANGUAGE] == 'z' && l[LOCALE_LANGUAGE + 1] == 'h' ? "zh_CN" : "en_US";
}

/* A td_group_t.more or a page's own path as a request. */
static void td_page_path(char *out, unsigned cap, const char *path, const char *cc) {
    int v2 = sbn_prefix(path, "v2/"), i;
    for (i = 0; path[i] && path[i] != '?';) ++i;
    snprintf(out, cap, "%s%s%scountryCode=%s&deviceType=BROWSER&locale=%s%s", v2 ? "" : "/", path, path[i] ? "&" : "?",
             cc, td_locale(), v2 ? "&platform=WEB" : "");
}

static int td_copy_feed(const td_feed_t *f, td_feed_t *out) {
    memset(out, 0, sizeof *out);
    if (!f->groups) return 0;
    out->group = (td_group_t *)calloc((unsigned)f->groups, sizeof *out->group);
    out->item = (td_album_t *)calloc((unsigned)f->items + 1, sizeof *out->item);
    out->kind = (unsigned char *)calloc((unsigned)f->items + 1, 1);
    out->track = (td_track_t *)calloc((unsigned)f->tracks + 1, sizeof *out->track);
    if (!out->group || !out->item || !out->kind || !out->track) {
        tda_free_feed(out);
        return 0;
    }
    memcpy(out->group, f->group, (unsigned)f->groups * sizeof *out->group);
    memcpy(out->item, f->item, (unsigned)f->items * sizeof *out->item);
    memcpy(out->kind, f->kind, (unsigned)f->items);
    memcpy(out->track, f->track, (unsigned)f->tracks * sizeof *out->track);
    out->groups = f->groups, out->items = f->items, out->tracks = f->tracks;
    return f->groups;
}

/* first: only when there is none yet, so that a feed read again changes once. */
static void td_feed_put(const char *key, const td_feed_t *f, int first) {
    td_feed_t x;
    td_detail_t *d;
    td_copy_feed(f, &x);
    td_lock();
    d = td_detail_alloc(TD_K_FEED, key);
    if (!first || !d->feed.groups) {
        td_feed_t was = d->feed;
        d->feed = x, x = was;
        d->ver = ++td.pl_ver_seq;
    }
    td_unlock();
    tda_free_feed(&x);
}

static void td_run_feed(td_conf_t *c, sbn_sink_t *sink, const char *key) {
    int fy = !strcmp(key, TD_FEED_FOR_YOU), v2 = fy || !strcmp(key, TD_FEED_STAFF), page, r = TD_OK, refreshed;
    char path[320], cursor[96] = "";
    td_feed_t f = {(td_group_t *)calloc(TD_FEED_GROUPS, sizeof(td_group_t)),
                   (td_album_t *)calloc(TD_FEED_ITEMS, sizeof(td_album_t)),
                   (unsigned char *)calloc(TD_FEED_ITEMS, 1),
                   (td_track_t *)calloc(TD_FEED_TRACKS, sizeof(td_track_t)),
                   0,
                   0,
                   0,
                   TD_FEED_GROUPS,
                   TD_FEED_ITEMS,
                   TD_FEED_TRACKS};
    if (!f.group || !f.item || !f.kind || !f.track) {
        tda_free_feed(&f);
        td_stat_set(TD_K_FEED, key, TD_ST_FAIL, TD_NOMEM);
        return;
    }
    for (page = 0; page < (v2 ? TD_FEED_PAGES : 1); ++page) {
        unsigned n;
        td_page_path(path, sizeof path, !v2 ? key : fy ? "v2/home/feed/static" : "v2/home/feed/editorial", td_cc(c));
        n = sbn_len(path);
        if (cursor[0]) snprintf(path + n, sizeof path - n, "&cursor=%s", cursor);
        if (page) td_run_waiting_song(c, sink);
        r = tdn_api(c, (const char *)0, path, (const char *)0, sink, &refreshed);
        if (refreshed) td_save_conf_from_worker(c, 1);
        if (r == TD_OK) r = tdp_feed(sink->data, sink->used, &f, cursor, sizeof cursor);
        if (r != TD_OK || !cursor[0]) break;
        if (f.groups) td_feed_put(key, &f, 1), td_bump();
    }
    if (fy && !f.groups && r != TD_UNAUTH) { /* v2 is not a published API: v1's page has the mixes and new releases */
        td_page_path(path, sizeof path, "pages/for_you", td_cc(c));
        r = tdn_api(c, (const char *)0, path, (const char *)0, sink, &refreshed);
        if (refreshed) td_save_conf_from_worker(c, 1);
        if (r == TD_OK) r = tdp_feed(sink->data, sink->used, &f, (char *)0, 0);
    }
    if (r == TD_OK || f.groups) td_feed_put(key, &f, r != TD_OK);
    tda_free_feed(&f);
    td_stat_set(TD_K_FEED, key, r == TD_OK ? TD_ST_OK : TD_ST_FAIL, r);
}

/* A page of feeds shows a few of each list: one request each is enough until the list itself is opened. */
static void td_run_explore(td_conf_t *c, sbn_sink_t *sink, int ex_kind, const char *gpath) {
    char key[TD_EX_KEY], path[256];
    const char *cc = td_cc(c);
    int whole = ex_kind & TD_EX_WHOLE, tracks = whole ? TD_MAX_TRACKS : 40, albums = whole ? TD_MAX_ALBUMS : 40,
        lists = whole ? TD_MAX_PLAYLISTS : 50;
    ex_kind &= ~TD_EX_WHOLE;
    td_explore_key(ex_kind, gpath, key, sizeof key);
    switch (ex_kind) {
    case TD_EX_NEW_ALBUMS:
        snprintf(path, sizeof path, "/featured/new/albums?countryCode=%s", cc);
        td_run_detail_albums(c, sink, TD_K_EXPLORE, key, path, 40, albums);
        break;
    case TD_EX_NEW_TRACKS:
        snprintf(path, sizeof path, "/featured/new/tracks?countryCode=%s", cc);
        td_run_detail_tracks(c, sink, TD_K_EXPLORE, key, path, 40, tracks);
        break;
    case TD_EX_NEW_PLAYLISTS:
        snprintf(path, sizeof path, "/featured/new/playlists?countryCode=%s", cc);
        td_run_detail_playlists(c, sink, TD_K_EXPLORE, key, path, 50, lists, td_parse_playlists_cb);
        break;
    case TD_EX_TOP_ALBUMS:
        snprintf(path, sizeof path, "/featured/top/albums?countryCode=%s", cc);
        td_run_detail_albums(c, sink, TD_K_EXPLORE, key, path, 40, albums);
        break;
    case TD_EX_TOP_TRACKS:
        snprintf(path, sizeof path, "/featured/top/tracks?countryCode=%s", cc);
        td_run_detail_tracks(c, sink, TD_K_EXPLORE, key, path, 40, tracks);
        break;
    case TD_EX_RISING_ALBUMS:
        snprintf(path, sizeof path, "/rising/new/albums?countryCode=%s", cc);
        td_run_detail_albums(c, sink, TD_K_EXPLORE, key, path, 40, albums);
        break;
    case TD_EX_RISING_TRACKS:
        snprintf(path, sizeof path, "/rising/new/tracks?countryCode=%s", cc);
        td_run_detail_tracks(c, sink, TD_K_EXPLORE, key, path, 40, tracks);
        break;
    case TD_EX_GENRE_ALBUMS:
        snprintf(path, sizeof path, "/genres/%s/albums?countryCode=%s", gpath, cc);
        td_run_detail_albums(c, sink, TD_K_EXPLORE, key, path, 40, albums);
        break;
    case TD_EX_GENRE_TRACKS:
        snprintf(path, sizeof path, "/genres/%s/tracks?countryCode=%s", gpath, cc);
        td_run_detail_tracks(c, sink, TD_K_EXPLORE, key, path, 40, tracks);
        break;
    case TD_EX_GENRE_PLAYLISTS:
        snprintf(path, sizeof path, "/genres/%s/playlists?countryCode=%s", gpath, cc);
        td_run_detail_playlists(c, sink, TD_K_EXPLORE, key, path, 50, lists, td_parse_playlists_cb);
        break;
    case TD_EX_MORE_ALBUMS:
    case TD_EX_MORE_TRACKS:
    case TD_EX_MORE_PLAYLISTS:
    case TD_EX_MORE_MIXES: {
        td_page_path(path, sizeof path, gpath, cc);
        if (ex_kind == TD_EX_MORE_ALBUMS)
            td_run_detail_albums(c, sink, TD_K_EXPLORE, key, path, 50, TD_MAX_ALBUMS);
        else if (ex_kind == TD_EX_MORE_TRACKS)
            td_run_detail_tracks(c, sink, TD_K_EXPLORE, key, path, 50, TD_MAX_TRACKS);
        else
            td_run_detail_playlists(c, sink, TD_K_EXPLORE, key, path, 50, TD_MAX_PLAYLISTS,
                                    ex_kind == TD_EX_MORE_MIXES ? td_parse_mixes_cb : td_parse_playlists_cb);
        break;
    }
    default:
        td_stat_set(TD_K_EXPLORE, key, TD_ST_FAIL, TD_PARSE);
        break;
    }
}

static void td_run_playlist_tracks(td_conf_t *c, sbn_sink_t *sink, const char *pl_id) {
    td_track_t *tv = (td_track_t *)calloc(TD_MAX_TRACKS, sizeof *tv);
    int *iv = (int *)calloc(TD_MAX_TRACKS, sizeof *iv);
    char base_q[224], path[288], etag[96];
    int n = 0, offset = 0, pages = 0, total = 0, r = TD_OK, refreshed = 0;
    etag[0] = 0;
    if (!tv || !iv) {
        free(tv), free(iv);
        td_stat_set(TD_K_PLAYLIST, pl_id, TD_ST_FAIL, TD_NOMEM);
        return;
    }
    snprintf(base_q, sizeof base_q, "/playlists/%s/items?order=INDEX&orderDirection=ASC&countryCode=%s", pl_id,
             td_cc(c));
    while (pages < TD_MAX_PAGES && n < TD_MAX_TRACKS) {
        int want = TD_MAX_TRACKS - n < 100 ? TD_MAX_TRACKS - n : 100, got, step = 0, i;
        td_run_waiting_song(c, sink);
        snprintf(path, sizeof path, "%s&limit=%d&offset=%d", base_q, want, offset);
        r = tdn_api_ex(c, (const char *)0, path, (const char *)0, (const char *)0, pages == 0 ? etag : (char *)0,
                       pages == 0 ? sizeof etag : 0, sink, &refreshed);
        if (refreshed) td_save_conf_from_worker(c, 1);
        if (r != TD_OK) {
            free(tv), free(iv);
            td_stat_set(TD_K_PLAYLIST, pl_id, TD_ST_FAIL, r);
            return;
        }
        got = tdp_tracks_page_idx(sink->data, sink->used, tv + n, iv + n, TD_MAX_TRACKS - n, &total, &step);
        if (got < 0) {
            free(tv), free(iv);
            td_stat_set(TD_K_PLAYLIST, pl_id, TD_ST_FAIL, TD_PARSE);
            return;
        }
        for (i = 0; i < got; ++i) iv[n + i] += offset;
        if (step < got) step = got;
        n += got;
        offset += step;
        ++pages;
        if (step == 0 || (total > 0 && offset >= total) || (total <= 0 && step < want)) break;
    }
    tv = (td_track_t *)td_shrink(tv, n, sizeof *tv);
    iv = (int *)td_shrink(iv, n, sizeof *iv);
    td_lock();
    {
        td_detail_t *d = td_detail_alloc(TD_K_PLAYLIST, pl_id);
        free(d->tracks.v), free(d->track_idx);
        d->tracks.v = tv, d->tracks.n = n;
        d->total = total > n ? total : 0;
        d->track_idx = iv;
        td_str_copy(d->etag, sizeof d->etag, etag);
        d->ver = ++td.pl_ver_seq;
    }
    td_unlock();
    td_stat_set(TD_K_PLAYLIST, pl_id, TD_ST_OK, TD_OK);
}

static void td_run_search(td_conf_t *c, sbn_sink_t *sink, const char *fallback_query) {
    for (;;) {
        char cur[64], enc[256], path[384];
        unsigned seq;
        int r, refreshed = 0;
        td_tracks_t tr;
        td_albums_t al;
        td_artists_t ar;
        td_playlists_t pl;
        td_lock();
        if (td.search_seq == td.search_done_seq && td.search_want[0]) {
            td_unlock();
            return;
        }
        td_str_copy(cur, sizeof cur, td.search_want[0] ? td.search_want : (fallback_query ? fallback_query : ""));
        seq = td.search_seq;
        td_unlock();
        if (!cur[0]) return;
        m1_urlenc(enc, sizeof enc, 0, cur);
        snprintf(path, sizeof path, "/search/?query=%s&countryCode=%s&types=TRACKS,ALBUMS,ARTISTS,PLAYLISTS&limit=%d",
                 enc, td_cc(c), TD_MAX_SEARCH);
        r = tdn_api(c, (const char *)0, path, (const char *)0, sink, &refreshed);
        if (refreshed) td_save_conf_from_worker(c, 1);
        /* If a newer query arrived while this request was in flight, discard stale results and run the latest. */
        if (td.search_seq != seq) continue;
        if (r != TD_OK) {
            td.search_done = td_hash(cur);
            td.search_done_seq = seq;
            td_stat_set(TD_K_SEARCH, "", TD_ST_FAIL, r);
            return;
        }
        tr.v = (td_track_t *)calloc(TD_MAX_SEARCH, sizeof *tr.v), tr.n = 0;
        al.v = (td_album_t *)calloc(TD_MAX_SEARCH, sizeof *al.v), al.n = 0;
        ar.v = (td_artist_t *)calloc(TD_MAX_SEARCH, sizeof *ar.v), ar.n = 0;
        pl.v = (td_playlist_t *)calloc(TD_MAX_SEARCH, sizeof *pl.v), pl.n = 0;
        r = tdp_search(sink->data, sink->used, &tr, TD_MAX_SEARCH, &al, TD_MAX_SEARCH, &ar, TD_MAX_SEARCH, &pl,
                       TD_MAX_SEARCH);
        tr.v = (td_track_t *)td_shrink(tr.v, tr.n, sizeof *tr.v);
        al.v = (td_album_t *)td_shrink(al.v, al.n, sizeof *al.v);
        ar.v = (td_artist_t *)td_shrink(ar.v, ar.n, sizeof *ar.v);
        pl.v = (td_playlist_t *)td_shrink(pl.v, pl.n, sizeof *pl.v);
        td_lock();
        free(td.sr_tracks.v), td.sr_tracks = tr;
        free(td.sr_albums.v), td.sr_albums = al;
        free(td.sr_artists.v), td.sr_artists = ar;
        free(td.sr_playlists.v), td.sr_playlists = pl;
        td.search_done = td_hash(cur);
        td.search_done_seq = seq;
        td_unlock();
        td_stat_set(TD_K_SEARCH, "", r == TD_OK ? TD_ST_OK : TD_ST_FAIL, r);
        if (td.search_seq == seq) return;
    }
}

static int td_fav_set_locked(int kind, const char *id, int on) {
    int i, found = -1, cap = td_fav_cap(kind);
    if (kind < 0 || kind >= TD_FAV_KINDS) return 0;
    for (i = 0; i < td.fav_n[kind]; ++i)
        if (!strcmp(td.fav_ids[kind][i], id)) {
            found = i;
            break;
        }
    if (on && found < 0) {
        if (td.fav_n[kind] >= td.fav_cap[kind] && td.fav_cap[kind] < cap) {
            char (*nv)[TD_ID] = (char (*)[TD_ID])calloc((unsigned)cap, sizeof *nv);
            if (nv) {
                if (td.fav_ids[kind] && td.fav_n[kind] > 0)
                    memcpy(nv, td.fav_ids[kind], (unsigned)td.fav_n[kind] * sizeof *nv);
                free(td.fav_ids[kind]);
                td.fav_ids[kind] = nv;
                td.fav_cap[kind] = cap;
            }
        }
        if (td.fav_ids[kind] && td.fav_n[kind] < td.fav_cap[kind])
            td_str_copy(td.fav_ids[kind][td.fav_n[kind]++], TD_ID, id);
    } else if (!on && found >= 0) {
        td.fav_ids[kind][found][0] = 0;
        if (found < td.fav_n[kind] - 1) memcpy(td.fav_ids[kind][found], td.fav_ids[kind][td.fav_n[kind] - 1], TD_ID);
        --td.fav_n[kind];
    }
    return found >= 0;
}

static td_pstar_t *td_pstar_find_locked(int kind, const char *id) {
    int i;
    for (i = 0; i < TD_PSTAR_SLOTS; ++i)
        if (td.pstar[i].pending > 0 && td.pstar[i].kind == (unsigned char)kind && !strcmp(td.pstar[i].id, id))
            return &td.pstar[i];
    return (td_pstar_t *)0;
}

static td_pstar_t *td_pstar_alloc_locked(int kind, const char *id, int prev) {
    td_pstar_t *ps = td_pstar_find_locked(kind, id);
    int i;
    if (ps) return ps;
    for (i = 0; i < TD_PSTAR_SLOTS; ++i)
        if (td.pstar[i].pending == 0) {
            td_str_copy(td.pstar[i].id, sizeof td.pstar[i].id, id);
            td.pstar[i].kind = (unsigned char)kind;
            td.pstar[i].confirmed = (unsigned char)(prev != 0);
            return &td.pstar[i];
        }
    return (td_pstar_t *)0;
}

/* Every collection record begins with its id. */
static int td_drop_row(void *v, int *n, unsigned elem_sz, const char *id) {
    char *p = (char *)v;
    int i;
    for (i = 0; i < *n; ++i, p += elem_sz)
        if (!strcmp(p, id)) {
            memmove(p, p + elem_sz, (unsigned)(*n - i - 1) * elem_sz);
            --*n;
            return 1;
        }
    return 0;
}

static int td_col_drop_locked(int kind, const char *id) {
    if (kind == TD_FAV_TRACK) return td_drop_row(td.col_tracks.v, &td.col_tracks.n, sizeof *td.col_tracks.v, id);
    if (kind == TD_FAV_ALBUM) return td_drop_row(td.col_albums.v, &td.col_albums.n, sizeof *td.col_albums.v, id);
    if (kind == TD_FAV_ARTIST) return td_drop_row(td.col_artists.v, &td.col_artists.n, sizeof *td.col_artists.v, id);
    return td_drop_row(td.col_playlists.v, &td.col_playlists.n, sizeof *td.col_playlists.v, id);
}

static int td_run_star(td_conf_t *c, sbn_sink_t *sink, int kind, const char *id, int on) {
    static const char *const res[TD_FAV_KINDS] = {"tracks", "albums", "artists", "playlists"};
    static const char *const param[TD_FAV_KINDS] = {"trackId", "albumId", "artistId", "uuid"};
    char path[192], body[96];
    int r, refreshed = 0, dropped = 0;
    td_pstar_t *ps;
    if (kind < 0 || kind >= TD_FAV_KINDS) return 0;
    if (on) {
        snprintf(path, sizeof path, "/users/%u/favorites/%s?countryCode=%s", c->user_id, res[kind], td_cc(c));
        snprintf(body, sizeof body, "%s=%s", param[kind], id);
        r = tdn_api(c, "POST", path, body, sink, &refreshed);
    } else {
        snprintf(path, sizeof path, "/users/%u/favorites/%s/%s?countryCode=%s", c->user_id, res[kind], id, td_cc(c));
        r = tdn_api(c, "DELETE", path, (const char *)0, sink, &refreshed);
    }
    if (refreshed) td_save_conf_from_worker(c, 1);
    td_lock();
    if (r == TD_OK) {
        /* A track un-starred only has to leave the list; asking for up to 2000 again is not worth it. */
        if (kind != TD_FAV_TRACK || on) td.sync_at = 0;
        if (!on) dropped = td_col_drop_locked(kind, id);
    }
    ps = td_pstar_find_locked(kind, id);
    if (ps) {
        if (r == TD_OK) ps->confirmed = (unsigned char)(on != 0);
        if (--ps->pending == 0) {
            (void)td_fav_set_locked(kind, id, ps->confirmed);
            ps->id[0] = 0;
        }
    } else if (r != TD_OK) {
        (void)td_fav_set_locked(kind, id, !on);
    }
    td_unlock();
    if (dropped) td_col_save_disk();
    return dropped;
}

static void td_run_lyrics(td_conf_t *c, sbn_sink_t *sink, const char *id) {
    char path[128], *text = (char *)0;
    int r, refreshed = 0, slot, is_dl, n = 0;
    td_lock();
    slot = td_ly_has_locked(id);
    is_dl = td_dl_find_done_locked(id) >= 0;
    td_unlock();
    if (slot < 0 && !is_dl) return; /* (skipped since) */
    snprintf(path, sizeof path, "/tracks/%s/lyrics?countryCode=%s", id, td_cc(c));
    r = tdn_api(c, (const char *)0, path, (const char *)0, sink, &refreshed);
    if (refreshed) td_save_conf_from_worker(c, 1);
    if (r == TD_OK && (text = calloc(1, sink->used + 1)) != (char *)0) n = tdp_lyrics(sink->data, sink->used, text);
    if (n > 0) {
        if (is_dl) td_lyrics_save_disk(id, text, (unsigned)n);
        text = (char *)td_shrink(text, n + 1, 1);
    }
    td_lock();
    slot = td_ly_has_locked(id);
    if (slot >= 0) {
        if (n > 0) {
            char *old = td.ly[slot].text;
            td.ly[slot].text = text, td.ly[slot].n = (unsigned)n, text = old;
            ++td.ly_gen;
        } else if (r != TD_OK && r != TD_NOTFOUND)
            td.ly[slot].id[0] = 0; /* (asked again as the song starts again) */
    }
    td_unlock();
    free(text);
}

static void td_run_bio(td_conf_t *c, sbn_sink_t *sink, int kind, const char *id, const char *path) {
    int r, refreshed = 0, len = 0;
    char *txt = (char *)calloc(1, 4096);
    char src[48];
    src[0] = 0;
    if (!txt) {
        td_stat_set(kind, id, TD_ST_FAIL, TD_NOMEM);
        return;
    }
    r = tdn_api(c, (const char *)0, path, (const char *)0, sink, &refreshed);
    if (refreshed) td_save_conf_from_worker(c, 1);
    if (r == TD_NOTFOUND) {
        free(txt);
        td_lock();
        {
            td_detail_t *d = td_detail_alloc(kind, id);
            free(d->bio_text), d->bio_text = (char *)0, d->bio_src[0] = 0;
        }
        td_unlock();
        td_stat_set(kind, id, TD_ST_OK, TD_OK);
        return;
    }
    if (r != TD_OK) {
        free(txt);
        td_stat_set(kind, id, TD_ST_FAIL, r);
        return;
    }
    len = tdp_bio_text(sink->data, sink->used, txt, 4096, src, sizeof src);
    if (len < 0) {
        free(txt);
        td_stat_set(kind, id, TD_ST_FAIL, TD_PARSE);
        return;
    }
    if (len > 0)
        txt = (char *)td_shrink(txt, len + 1, 1);
    else
        free(txt), txt = (char *)0;
    td_lock();
    {
        td_detail_t *d = td_detail_alloc(kind, id);
        free(d->bio_text);
        d->bio_text = txt;
        td_str_copy(d->bio_src, sizeof d->bio_src, src);
    }
    td_unlock();
    td_stat_set(kind, id, TD_ST_OK, TD_OK);
}

enum {
    TD_MUT_NONE = 0,
    TD_MUT_ADDED,
    TD_MUT_REMOVED,
    TD_MUT_CREATED,
    TD_MUT_RENAMED,
    TD_MUT_DELETED,
    TD_MUT_NOWIFI,
    TD_MUT_SOME, /* a later lot of the tracks failed */
    TD_MUT_EMPTY, /* the new playlist is there, its tracks are not */
    TD_MUT_FAIL
};

static void td_mut_post(int code) {
    td_lock();
    {
        int next = (td.mut_tail + 1) & 7;
        if (next != td.mut_head) {
            td.mut_q[td.mut_tail] = (unsigned char)code;
            td.mut_tail = next;
        }
    }
    td_unlock();
}

static int td_has_pl_job(void) {
    int i;
    for (i = 0; i < TD_SLOTS; ++i) {
        unsigned st = td.q[i].state;
        int j = td.q[i].job;
        if ((st == SLOT_WAIT || st == SLOT_RUN) &&
            (j == TD_J_PL_ADD || j == TD_J_PL_DEL || j == TD_J_PL_CREATE || j == TD_J_PL_RENAME || j == TD_J_PL_DELETE))
            return 1;
    }
    return 0;
}

#define TD_MUT_TOAST_MS 2000u

static int td_mut_tick(const void *timer) {
    unsigned now = (unsigned)time_now_ms();
    int code = TD_MUT_NONE, more = 0;
    (void)timer;
    /* Pace consecutive toasts to the 2 s LVGL toast window so an earlier error isn't overwritten in 100 ms. */
    if (td.mut_until && (int)(now - td.mut_until) < 0) return RET_REPEAT;
    td.mut_until = 0;
    td_lock();
    if (td.mut_head != td.mut_tail) {
        code = td.mut_q[td.mut_head];
        td.mut_head = (td.mut_head + 1) & 7;
        more = td.mut_head != td.mut_tail;
    }
    td_unlock();
    if (code != TD_MUT_NONE) {
        if (code == TD_MUT_ADDED)
            pod_toast(TR("Added to Playlist"));
        else if (code == TD_MUT_REMOVED)
            pod_toast(TR("Removed from Playlist"));
        else if (code == TD_MUT_CREATED)
            pod_toast(TR("Playlist created"));
        else if (code == TD_MUT_RENAMED)
            pod_toast(TR("Playlist renamed"));
        else if (code == TD_MUT_DELETED)
            pod_toast(TR("Playlist deleted"));
        else if (code == TD_MUT_NOWIFI)
            pod_toast(TR("Connect to Wi-Fi first"));
        else if (code == TD_MUT_SOME)
            pod_toast(TR("Only some songs were added"));
        else if (code == TD_MUT_EMPTY)
            pod_toast(TR("Playlist created without songs"));
        else if (code == TD_MUT_FAIL)
            pod_toast(TR("Failed"));
        td.mut_until = (now + TD_MUT_TOAST_MS) ? (now + TD_MUT_TOAST_MS) : 1u;
    }
    if (more || td_has_pl_job()) return RET_REPEAT;
    td.mut_timer = 0;
    return RET_OK;
}

/* The tracks ids ("1,2,3") go to the end of a playlist, TD_PL_ADD_MAX in a request: TIDAL limits it, and each request
 * changes the ETag. What the playlist has already is left out. A single track TIDAL does not have is a failure, one of
 * many is left out. *sent: how many TIDAL took the request for, also when a later one fails; not how many it added. */
static int td_run_pl_add(td_conf_t *c, sbn_sink_t *sink, const char *uuid, const char *ids, int *sent) {
    unsigned cap = TD_PL_ADD_MAX * TD_ID + 80u;
    const char *many = strchr(ids, ',') ? "SKIP" : "FAIL";
    char *body = (char *)calloc(cap, 1);
    int r = TD_OK, refreshed = 0;
    *sent = 0;
    if (!body) return TD_NOMEM;
    while (*ids) {
        char path[256], etag[96];
        const char *q = ids;
        int n = 1;
        td_run_waiting_song(c, sink); /* (before the ETag, which is to be fresh) */
        while (*q && (*q != ',' || n++ < TD_PL_ADD_MAX)) ++q;
        etag[0] = 0;
        snprintf(path, sizeof path, "/playlists/%s?countryCode=%s", uuid, td_cc(c));
        r = tdn_api_ex(c, (const char *)0, path, (const char *)0, (const char *)0, etag, sizeof etag, sink, &refreshed);
        if (refreshed) td_save_conf_from_worker(c, 1);
        if (r != TD_OK) break;
        snprintf(path, sizeof path, "/playlists/%s/items?countryCode=%s", uuid, td_cc(c));
        n = snprintf(body, cap, "onArtifactNotFound=%s&onDupes=SKIP&trackIds=", many);
        memcpy(body + n, ids, (unsigned)(q - ids)), body[n + (q - ids)] = 0;
        r = tdn_api_ex(c, "POST", path, body, etag[0] ? etag : "*", (char *)0, 0, sink, &refreshed);
        if (refreshed) td_save_conf_from_worker(c, 1);
        if (r != TD_OK) break;
        for (++*sent; ids < q; ++ids) *sent += *ids == ',';
        if (*ids) ++ids;
    }
    free(body);
    return r;
}

static void td_run_job(const td_slot_t *s, sbn_sink_t *sink) {
    td_conf_t c;
    int signed_in, r, refreshed = 0;
    char path[256];
    td_lock();
    c = td.conf;
    signed_in = td.signed_in;
    td_unlock();

    switch (s->job) {
    case TD_J_AUTH_START: {
        td_auth_dev_t dev;
        r = tdn_device_auth(sink, &dev);
        td_lock();
        if (r == TD_OK) td.dev = dev;
        td_unlock();
        td_stat_set(TD_K_AUTH_START, "", r == TD_OK ? TD_ST_OK : TD_ST_FAIL, r);
        td_bump();
        break;
    }
    case TD_J_AUTH_POLL: {
        td_conf_t fresh;
        memset(&fresh, 0, sizeof fresh);
        r = tdn_poll_token(s->term, sink, &fresh);
        if (r == TD_OK) {
            tdn_conf_save(&fresh);
            td_save_conf_from_worker(&fresh, 1);
            td_stat_clear_unauth();
            td_stat_set(TD_K_AUTH_POLL, "", TD_ST_OK, TD_OK);
        } else {
            td_stat_set(TD_K_AUTH_POLL, "", TD_ST_FAIL, r);
        }
        td_bump();
        break;
    }
    case TD_J_REFRESH:
        r = signed_in ? tdn_refresh_token(&c, sink) : TD_UNAUTH;
        if (r == TD_OK) td_save_conf_from_worker(&c, 1), td_stat_clear_unauth();
        td_stat_set(TD_K_REFRESH, "", r == TD_OK ? TD_ST_OK : TD_ST_FAIL, r);
        td_bump();
        break;
    case TD_J_LOGOUT:
        r = tdn_logout(&c, sink);
        net_conn_close(sink->conn);
        if (r != 0) {
            td_stat_set(TD_K_LOGOUT, "", TD_ST_FAIL, TD_NET);
        } else {
            memset(&c, 0, sizeof c);
            td_save_conf_from_worker(&c, 0);
            tda_dl_cancel_all();
            td_clear_all_caches();
            td_stat_set(TD_K_LOGOUT, "", TD_ST_OK, TD_OK);
        }
        td_bump();
        break;
    case TD_J_PLAYURL: {
        char url[TD_URL];
        td_stream_info_t info;
        int q = td.quality;
        url[0] = 0;
        memset(&info, 0, sizeof info);
        r = signed_in ? tdn_playback_info(&c, s->id, q, sink, url, sizeof url, &info, &refreshed, (const m1_ctok_t *)0)
                      : TD_UNAUTH;
        if (refreshed) td_save_conf_from_worker(&c, 1);
        td_lock();
        if (s->arg == (int)td.p_seq) {
            td_str_copy(td.p_url, sizeof td.p_url, r == TD_OK ? url : "");
            td.p_q = q;
            td.p_info = info;
            td.p_code = r;
            __sync_synchronize();
            td.p_done = 1;
        }
        td_unlock();
        break;
    }
    case TD_J_SYNC:
        if (!signed_in)
            td_stat_set(TD_K_SYNC, "", TD_ST_FAIL, TD_UNAUTH);
        else
            td_run_sync(&c, sink);
        td_bump();
        break;
    case TD_J_ALBUM:
        snprintf(path, sizeof path, "/albums/%s/tracks?countryCode=%s", s->id, td_cc(&c));
        td_run_detail_tracks(&c, sink, TD_K_ALBUM, s->id, path, 100, TD_MAX_TRACKS);
        td_bump();
        break;
    case TD_J_PLAYLIST:
        td_run_playlist_tracks(&c, sink, s->id);
        td_bump();
        break;
    case TD_J_ARTIST_ALBUMS:
        td_run_artist_albums(&c, sink, s->id);
        td_bump();
        break;
    case TD_J_ARTIST_TRACKS:
        snprintf(path, sizeof path, "/artists/%s/toptracks?countryCode=%s", s->id, td_cc(&c));
        td_run_detail_tracks(&c, sink, TD_K_ARTIST_TRACKS, s->id, path, 50, TD_MAX_TRACKS);
        td_bump();
        break;
    case TD_J_ARTIST_SIMILAR: {
        td_artist_t *arv = (td_artist_t *)0;
        int arn = 0;
        snprintf(path, sizeof path, "/artists/%s/similar?countryCode=%s", s->id, td_cc(&c));
        r = td_fetch_artists_paged(&c, sink, path, 20, 20, &arv, &arn);
        if (r != TD_OK) {
            td_stat_set(TD_K_ARTIST_SIMILAR, s->id, TD_ST_FAIL, r);
        } else {
            td_lock();
            {
                td_detail_t *d = td_detail_alloc(TD_K_ARTIST_SIMILAR, s->id);
                free(d->artists.v);
                d->artists.v = arv, d->artists.n = arn;
            }
            td_unlock();
            td_stat_set(TD_K_ARTIST_SIMILAR, s->id, TD_ST_OK, TD_OK);
        }
        td_bump();
        break;
    }
    case TD_J_MIX_ITEMS:
        snprintf(path, sizeof path, "/mixes/%s/items?countryCode=%s", s->id, td_cc(&c));
        td_run_detail_tracks(&c, sink, TD_K_MIX_ITEMS, s->id, path, 100, TD_MAX_TRACKS);
        td_bump();
        break;
    case TD_J_PL_ADD: {
        int sent;
        r = td_run_pl_add(&c, sink, s->id, s->ids, &sent);
        if (sent) {
            td_lock();
            {
                td_detail_t *d = td_detail_find(TD_K_PLAYLIST, s->id);
                if (d) td_detail_free_slot(d);
                td.sync_at = 0;
            }
            td_unlock();
            td_stat_clear_hash(TD_K_PLAYLIST, td_hash(s->id));
            td_bump();
        }
        td_mut_post(r == TD_OK ? TD_MUT_ADDED : sent ? TD_MUT_SOME : r == TD_NOWIFI ? TD_MUT_NOWIFI : TD_MUT_FAIL);
        break;
    }
    case TD_J_PL_DEL: {
        char etag[96], new_etag[96];
        int remote_idx = -1, have_cache = 0;
        etag[0] = new_etag[0] = 0;
        td_lock();
        {
            td_detail_t *d = td_detail_find(TD_K_PLAYLIST, s->id);
            if (d && s->arg >= 0 && s->arg < d->tracks.n && (!s->ver || d->ver == s->ver) &&
                (!s->term[0] || !strcmp(d->tracks.v[s->arg].id, s->term))) {
                have_cache = 1;
                remote_idx = d->track_idx ? d->track_idx[s->arg] : s->arg;
                td_str_copy(etag, sizeof etag, d->etag);
            }
        }
        td_unlock();
        if (!have_cache || remote_idx < 0 || !etag[0]) {
            /* Playlist wasn't loaded, ETag is missing, or snapshot version/track changed: reload safely. */
            td_run_playlist_tracks(&c, sink, s->id);
            td_mut_post(TD_MUT_FAIL);
            td_bump();
            break;
        }
        snprintf(path, sizeof path, "/playlists/%s/items/%d?countryCode=%s", s->id, remote_idx, td_cc(&c));
        r = tdn_api_ex(&c, "DELETE", path, (const char *)0, etag, new_etag, sizeof new_etag, sink, &refreshed);
        if (refreshed) td_save_conf_from_worker(&c, 1);
        if (r == TD_OK) {
            int j, need_reload = !new_etag[0];
            td_lock();
            {
                td_detail_t *d = td_detail_find(TD_K_PLAYLIST, s->id);
                if (d && s->arg >= 0 && s->arg < d->tracks.n && (!s->ver || d->ver == s->ver) &&
                    (!s->term[0] || !strcmp(d->tracks.v[s->arg].id, s->term))) {
                    memmove(&d->tracks.v[s->arg], &d->tracks.v[s->arg + 1],
                            (unsigned)(d->tracks.n - s->arg - 1) * sizeof *d->tracks.v);
                    if (d->track_idx) {
                        memmove(&d->track_idx[s->arg], &d->track_idx[s->arg + 1],
                                (unsigned)(d->tracks.n - s->arg - 1) * sizeof *d->track_idx);
                        for (j = s->arg; j < d->tracks.n - 1; ++j)
                            if (d->track_idx[j] > remote_idx) --d->track_idx[j];
                    }
                    --d->tracks.n;
                    td_str_copy(d->etag, sizeof d->etag, new_etag);
                    d->ver = ++td.pl_ver_seq;
                }
                td.sync_at = 0;
            }
            td_unlock();
            if (need_reload) td_run_playlist_tracks(&c, sink, s->id);
            td_mut_post(TD_MUT_REMOVED);
            td_bump();
        } else {
            /* Conflict (e.g. HTTP 412 ETag mismatch after remote edit) or error: reload authoritative list. */
            td_run_playlist_tracks(&c, sink, s->id);
            td_mut_post(r == TD_NOWIFI ? TD_MUT_NOWIFI : TD_MUT_FAIL);
            td_bump();
        }
        break;
    }
    case TD_J_DL:
        if (signed_in) td_run_dl(&c, sink);
        break;
    case TD_J_ARTIST_BIO:
        snprintf(path, sizeof path, "/artists/%s/bio?countryCode=%s", s->id, td_cc(&c));
        td_run_bio(&c, sink, TD_K_ARTIST_BIO, s->id, path);
        td_bump();
        break;
    case TD_J_ALBUM_REVIEW:
        snprintf(path, sizeof path, "/albums/%s/review?countryCode=%s", s->id, td_cc(&c));
        td_run_bio(&c, sink, TD_K_ALBUM_REVIEW, s->id, path);
        td_bump();
        break;
    case TD_J_TRACK_CREDITS: {
        snprintf(path, sizeof path, "/tracks/%s/credits?countryCode=%s&includeContributors=true", s->id, td_cc(&c));
        r = tdn_api(&c, (const char *)0, path, (const char *)0, sink, &refreshed);
        if (refreshed) td_save_conf_from_worker(&c, 1);
        if (r == TD_NOTFOUND) {
            td_lock();
            {
                td_detail_t *d = td_detail_alloc(TD_K_TRACK_CREDITS, s->id);
                free(d->credits.v), d->credits.v = (td_credit_t *)0, d->credits.n = 0;
            }
            td_unlock();
            td_stat_set(TD_K_TRACK_CREDITS, s->id, TD_ST_OK, TD_OK);
        } else if (r != TD_OK) {
            td_stat_set(TD_K_TRACK_CREDITS, s->id, TD_ST_FAIL, r);
        } else {
            td_credit_t *cv = (td_credit_t *)calloc(TD_MAX_CREDITS, sizeof *cv);
            int cn = cv ? tdp_credits(sink->data, sink->used, cv, TD_MAX_CREDITS) : -1;
            if (cn < 0) {
                free(cv);
                td_stat_set(TD_K_TRACK_CREDITS, s->id, TD_ST_FAIL, TD_PARSE);
            } else {
                cv = (td_credit_t *)td_shrink(cv, cn, sizeof *cv);
                td_lock();
                {
                    td_detail_t *d = td_detail_alloc(TD_K_TRACK_CREDITS, s->id);
                    free(d->credits.v);
                    d->credits.v = cv, d->credits.n = cn;
                }
                td_unlock();
                td_stat_set(TD_K_TRACK_CREDITS, s->id, TD_ST_OK, TD_OK);
            }
        }
        td_bump();
        break;
    }
    case TD_J_FEED:
        td_run_feed(&c, sink, s->term);
        td_bump();
        break;
    case TD_J_PL_CREATE: {
        char enc[192], body[240];
        td_playlist_t pl;
        int code = TD_MUT_FAIL;
        m1_urlenc(enc, sizeof enc, 0, s->term);
        snprintf(path, sizeof path, "/users/%u/playlists?countryCode=%s", c.user_id, td_cc(&c));
        snprintf(body, sizeof body, "title=%s&description=", enc);
        r = tdn_api(&c, "POST", path, body, sink, &refreshed);
        if (refreshed) td_save_conf_from_worker(&c, 1);
        if (r == TD_OK && tdp_playlist_one(sink->data, sink->used, &pl) && pl.id[0]) {
            code = TD_MUT_CREATED;
            if (!pl.creator_id) pl.creator_id = c.user_id;
            if (s->ids) {
                int sent;
                r = td_run_pl_add(&c, sink, pl.id, s->ids, &sent);
                if (r != TD_OK) code = sent ? TD_MUT_SOME : TD_MUT_EMPTY;
                if (sent) { /* only TIDAL knows how many it left out; without an answer the next sync has the count */
                    td_playlist_t now;
                    td_run_waiting_song(&c, sink);
                    snprintf(path, sizeof path, "/playlists/%s?countryCode=%s", pl.id, td_cc(&c));
                    r = tdn_api(&c, (const char *)0, path, (const char *)0, sink, &refreshed);
                    if (refreshed) td_save_conf_from_worker(&c, 1);
                    if (r == TD_OK && tdp_playlist_one(sink->data, sink->used, &now)) pl.tracks = now.tracks;
                }
            }
            td_lock();
            {
                int keep = td.col_playlists.n < TD_MAX_PLAYLISTS ? td.col_playlists.n : TD_MAX_PLAYLISTS - 1;
                td_playlist_t *nv = (td_playlist_t *)calloc((unsigned)(keep + 1), sizeof *nv);
                if (nv) {
                    nv[0] = pl;
                    if (td.col_playlists.v && keep > 0) memcpy(&nv[1], td.col_playlists.v, (unsigned)keep * sizeof *nv);
                    free(td.col_playlists.v);
                    td.col_playlists.v = nv;
                    td.col_playlists.n = keep + 1;
                }
                td.sync_at = 0;
            }
            td_unlock();
            td_col_save_disk();
            td_bump();
        } else if (r == TD_NOWIFI)
            code = TD_MUT_NOWIFI;
        td_mut_post(code);
        break;
    }
    case TD_J_PL_RENAME: {
        char etag[96], enc[192], body[240];
        etag[0] = 0;
        snprintf(path, sizeof path, "/playlists/%s?countryCode=%s", s->id, td_cc(&c));
        r = tdn_api_ex(&c, (const char *)0, path, (const char *)0, (const char *)0, etag, sizeof etag, sink,
                       &refreshed);
        if (refreshed) td_save_conf_from_worker(&c, 1);
        if (r == TD_OK) {
            m1_urlenc(enc, sizeof enc, 0, s->term);
            snprintf(body, sizeof body, "title=%s", enc);
            r = tdn_api_ex(&c, "POST", path, body, etag[0] ? etag : "*", (char *)0, 0, sink, &refreshed);
            if (refreshed) td_save_conf_from_worker(&c, 1);
            if (r == TD_OK) {
                int i;
                td_lock();
                for (i = 0; i < td.col_playlists.n; ++i)
                    if (!strcmp(td.col_playlists.v[i].id, s->id)) {
                        td_str_copy(td.col_playlists.v[i].title, sizeof td.col_playlists.v[i].title, s->term);
                        break;
                    }
                for (i = 0; i < td.recent_n; ++i)
                    if (td.recent[i].kind == TD_REC_PLAYLIST && !strcmp(td.recent[i].id, s->id))
                        td_str_copy(td.recent[i].title, sizeof td.recent[i].title, s->term);
                td_unlock();
                td_col_save_disk();
                td_bump();
            }
        }
        td_mut_post(r == TD_OK ? TD_MUT_RENAMED : r == TD_NOWIFI ? TD_MUT_NOWIFI : TD_MUT_FAIL);
        break;
    }
    case TD_J_PL_DELETE: {
        snprintf(path, sizeof path, "/playlists/%s?countryCode=%s", s->id, td_cc(&c));
        r = tdn_api(&c, "DELETE", path, (const char *)0, sink, &refreshed);
        if (refreshed) td_save_conf_from_worker(&c, 1);
        if (r == TD_OK) {
            td_lock();
            {
                int i;
                td_detail_t *d = td_detail_find(TD_K_PLAYLIST, s->id);
                if (d) td_detail_free_slot(d);
                for (i = 0; i < td.col_playlists.n; ++i)
                    if (!strcmp(td.col_playlists.v[i].id, s->id)) {
                        memmove(&td.col_playlists.v[i], &td.col_playlists.v[i + 1],
                                (unsigned)(td.col_playlists.n - i - 1) * sizeof *td.col_playlists.v);
                        --td.col_playlists.n;
                        break;
                    }
                td.sync_at = 0;
            }
            td_unlock();
            td_stat_clear_hash(TD_K_PLAYLIST, td_hash(s->id));
            td_col_save_disk();
            td_bump();
        }
        td_mut_post(r == TD_OK ? TD_MUT_DELETED : r == TD_NOWIFI ? TD_MUT_NOWIFI : TD_MUT_FAIL);
        break;
    }
    case TD_J_RADIO: {
        char rkey[TD_ID + 4];
        td_track_t *tv = (td_track_t *)0;
        int tn = 0, cut;
        td_radio_key(s->arg, s->id, rkey, sizeof rkey);
        snprintf(path, sizeof path, "/%s/%s/radio?countryCode=%s", s->arg ? "artists" : "tracks", s->id, td_cc(&c));
        r = td_fetch_tracks_paged(&c, sink, path, 50, 50, &tv, &tn, &cut); /* (our radio is its first 50) */
        if (r != TD_OK) {
            td_stat_set(TD_K_RADIO, rkey, TD_ST_FAIL, r);
        } else {
            td_lock();
            {
                td_detail_t *d = td_detail_alloc(TD_K_RADIO, rkey);
                free(d->tracks.v);
                d->tracks.v = tv, d->tracks.n = tn, d->cut = cut;
            }
            td_unlock();
            td_stat_set(TD_K_RADIO, rkey, TD_ST_OK, TD_OK);
        }
        td_bump();
        break;
    }
    case TD_J_GENRES: {
        snprintf(path, sizeof path, "/genres?countryCode=%s", td_cc(&c));
        r = tdn_api(&c, (const char *)0, path, (const char *)0, sink, &refreshed);
        if (refreshed) td_save_conf_from_worker(&c, 1);
        if (r != TD_OK) {
            td_stat_set(TD_K_GENRES, "", TD_ST_FAIL, r);
        } else {
            td_genre_t *gv = (td_genre_t *)calloc(TD_MAX_GENRES, sizeof *gv);
            int gn = gv ? tdp_genres(sink->data, sink->used, gv, TD_MAX_GENRES) : -1;
            if (gn < 0) {
                free(gv);
                td_stat_set(TD_K_GENRES, "", TD_ST_FAIL, TD_PARSE);
            } else {
                gv = (td_genre_t *)td_shrink(gv, gn, sizeof *gv);
                td_lock();
                free(td.genres.v), td.genres.v = gv, td.genres.n = gn;
                td_unlock();
                td_stat_set(TD_K_GENRES, "", TD_ST_OK, TD_OK);
            }
        }
        td_bump();
        break;
    }
    case TD_J_EXPLORE:
        td_run_explore(&c, sink, s->arg, s->term);
        td_bump();
        break;
    case TD_J_SEARCH:
        td_run_search(&c, sink, s->term);
        td_bump();
        break;
    case TD_J_LYRICS:
        if (signed_in) td_run_lyrics(&c, sink, s->id);
        break;
    case TD_J_STAR:
        if (td_run_star(&c, sink, s->arg >> 1, s->id, s->arg & 1))
            td_bump();
        else
            td_mark();
        break;
    case TD_J_COVER: {
        char url[TD_IMAGE_URL], dst[128];
        snprintf(dst, sizeof dst, "%s/%08x.jpg", td_cov_dir(), td_hash(s->id));
        if (access(dst, F_OK) != 0 && td_cover_address(&c, sink, s->id, url, sizeof url)) {
            if (tdn_download_cover(url, dst, sink) == 1)
                td_cbump();
            else
                td.cov_bad[td.cov_bad_at++ % TD_COV_BAD] = td_hash(s->id);
        }
        break;
    }
    case TD_J_CACHE:
        if (signed_in) td_run_cache(&c, sink, s);
        break;
    }
}

static int td_prio(int job) {
    if (job == TD_J_PLAYURL) return 0;
    if (job == TD_J_AUTH_START || job == TD_J_AUTH_POLL || job == TD_J_REFRESH || job == TD_J_LOGOUT) return 1;
    if (job == TD_J_SYNC) return 3;
    if (job == TD_J_COVER || job == TD_J_DL) return 4;
    if (job == TD_J_CACHE) return 5;
    return 2;
}

static net_conn_t td_conn __attribute__((section(".scratch")));

static void *td_worker(void *arg) {
    sbn_sink_t *sink = (sbn_sink_t *)calloc(1, sizeof *sink);
    (void)arg;
    if (!sink) {
        td.busy = 0;
        return (void *)0;
    }
    sink->conn = &td_conn;
    for (;;) {
        int pick = -1, best_p = 99, i;
        unsigned best_seq = 0xffffffffu;
        for (i = 0; i < TD_SLOTS; ++i) {
            if (td.q[i].state != SLOT_WAIT) continue;
            int p = td_prio(td.q[i].job);
            if (p < best_p || (p == best_p && td.q[i].seq < best_seq)) best_p = p, best_seq = td.q[i].seq, pick = i;
        }
        if (pick < 0) {
            td_conf_t c;
            if (get_wifisignal() > 0 && m1_card_mounted() && td_has_dl_wait(&c)) {
                td_run_dl(&c, sink);
                sbn_sink_trim(sink, 65536u);
                continue;
            }
            td_dlq_save();
            __sync_synchronize(); /* publish td_conn writes before handing busy back */
            td.busy = 0;
            __sync_synchronize();
            /* Re-check in case a slot or a change of the download queue arrived right before busy cleared. */
            for (i = 0; i < TD_SLOTS; ++i)
                if (td.q[i].state == SLOT_WAIT) {
                    pick = i;
                    break;
                }
            if ((pick < 0 && !td.dlq_dirty &&
                 !(get_wifisignal() > 0 && m1_card_mounted() && td_has_dl_wait((td_conf_t *)0))) ||
                !__sync_bool_compare_and_swap(&td.busy, 0, 1))
                break;
            continue;
        }
        if (!__sync_bool_compare_and_swap(&td.q[pick].state, SLOT_WAIT, SLOT_RUN)) continue;
        {
            td_slot_t job = td.q[pick];
            td_run_job(&job, sink);
            free(job.ids);
        }
        sbn_sink_trim(sink, 65536u);
        __sync_synchronize();
        td.q[pick].state = SLOT_FREE;
    }
    sbn_sink_free(sink);
    free(sink);
    return (void *)0;
}

/* Everything but a cache job goes before a running download, which goes on from where it was cut off. A page asks for a
 * cover that does not come again and again: that one waits, or the download would never get anywhere. */
static int td_job_cuts(int job, const char *id) {
    if (job == TD_J_DL || job == TD_J_CACHE) return 0;
    if (job != TD_J_COVER) return 1;
    return !td_cover_is_bad(td_hash(id));
}

/* ids (or NULL): *ids goes to the job and is NULL then; it stays the caller's when nothing new was queued. */
static int td_enqueue_ids(int job, int stat_kind, const char *stat_key, const char *id, int arg, const char *term,
                          unsigned ver, char **ids) {
    int i, slot = -1, covers = 0;
    char *mine;
    unsigned long th = 0;
    td_ensure_loaded();
    if (get_wifisignal() <= 0 && job != TD_J_LOGOUT) {
        td.was_wifi = 0;
        if (stat_kind >= 0) td_stat_set(stat_kind, stat_key, TD_ST_FAIL, TD_NOWIFI);
        return TD_NOWIFI;
    }
    if (!td_net_ready()) return TD_NET;
    for (i = 0; i < TD_SLOTS; ++i) {
        unsigned st = td.q[i].state;
        if (st == SLOT_FREE) {
            if (slot < 0) slot = i;
            continue;
        }
        if (td.q[i].job == TD_J_COVER) ++covers;
        /* Coalesce queued searches into the single waiting search slot (td_run_search reads td.search_want). */
        if (job == TD_J_SEARCH && st == SLOT_WAIT && td.q[i].job == TD_J_SEARCH) {
            if (stat_kind >= 0) td_stat_set(stat_kind, stat_key, TD_ST_LOAD, TD_OK);
            return TD_OK;
        }
        /* Only deduplicate TD_J_DL against SLOT_WAIT so td_run_dl can re-enqueue the next track while SLOT_RUN. */
        if (job == TD_J_DL && st == SLOT_WAIT && td.q[i].job == TD_J_DL) return TD_OK;
        /* Deduplicate identical in-flight jobs (except PLAYURL/STAR/POLL/SEARCH/DL). */
        if ((st == SLOT_WAIT || st == SLOT_RUN) && td.q[i].job == job && job != TD_J_PLAYURL && job != TD_J_STAR &&
            job != TD_J_AUTH_POLL && job != TD_J_SEARCH && job != TD_J_DL && td.q[i].arg == arg && td.q[i].ver == ver &&
            !strcmp(td.q[i].id, id ? id : "") && !strcmp(td.q[i].term, term ? term : ""))
            return TD_OK;
    }
    if (slot < 0 || (job == TD_J_COVER && covers >= TD_SLOTS - 6)) return TD_BUSY;
    if (!__sync_bool_compare_and_swap(&td.q[slot].state, SLOT_FREE, SLOT_FILL)) return TD_BUSY;
    td.q[slot].job = job;
    td.q[slot].arg = arg;
    td.q[slot].ver = ver;
    td.q[slot].seq = ++td.seq;
    td_str_copy(td.q[slot].id, sizeof td.q[slot].id, id ? id : "");
    td_str_copy(td.q[slot].term, sizeof td.q[slot].term, term ? term : "");
    td.q[slot].ids = mine = ids ? *ids : (char *)0;
    if (ids) *ids = (char *)0;
    if (stat_kind >= 0) td_stat_set(stat_kind, stat_key, TD_ST_LOAD, TD_OK);
    __sync_synchronize();
    td.q[slot].state = SLOT_WAIT;
    __sync_synchronize();
    if (td_prio(job) < 5) m1_cancel_bump(&td.cache_stop);
    if (td_job_cuts(job, id)) m1_cancel_bump(&td.dl_stop);
    if (job != TD_J_COVER && job != TD_J_PLAYURL && job != TD_J_STAR) td_bump();
    if (__sync_bool_compare_and_swap(&td.busy, 0, 1)) {
        if (pthread_create(&th, (const void *)0, td_worker, (void *)0)) {
            td.busy = 0;
            if (__sync_bool_compare_and_swap(&td.q[slot].state, SLOT_WAIT, SLOT_FREE)) {
                free(mine);
                if (stat_kind >= 0) td_stat_set(stat_kind, stat_key, TD_ST_FAIL, TD_NOMEM);
                return TD_NOMEM;
            }
            return TD_OK;
        }
        if (th) pthread_detach(th);
    }
    return TD_OK;
}

static int td_enqueue_ver(int job, int stat_kind, const char *stat_key, const char *id, int arg, const char *term,
                          unsigned ver) {
    return td_enqueue_ids(job, stat_kind, stat_key, id, arg, term, ver, (char **)0);
}

static int td_enqueue(int job, int stat_kind, const char *stat_key, const char *id, int arg, const char *term) {
    return td_enqueue_ver(job, stat_kind, stat_key, id, arg, term, 0);
}

/* Public Auth & Fetch API */
int tda_auth_start(void) {
    td_lock();
    memset(&td.dev, 0, sizeof td.dev);
    td_unlock();
    return td_enqueue(TD_J_AUTH_START, TD_K_AUTH_START, "", "", 0, "");
}

int tda_auth_poll(void) {
    char dcode[140];
    td_lock();
    td_str_copy(dcode, sizeof dcode, td.dev.device_code);
    td_unlock();
    if (!dcode[0]) return TD_PARSE;
    return td_enqueue(TD_J_AUTH_POLL, TD_K_AUTH_POLL, "", "", 0, dcode);
}

int tda_auth_device(td_auth_dev_t *out) {
    if (!out) return 0;
    td_lock();
    *out = td.dev;
    td_unlock();
    return out->verify_uri[0] != 0;
}

void tda_auth_reset(void) {
    td_lock();
    memset(&td.dev, 0, sizeof td.dev);
    td_unlock();
    td_stat_clear_hash(TD_K_AUTH_START, td_hash(""));
}

int tda_refresh_session(void) { return td_enqueue(TD_J_REFRESH, TD_K_REFRESH, "", "", 0, ""); }
int tda_logout(void) { return td_enqueue(TD_J_LOGOUT, TD_K_LOGOUT, "", "", 0, ""); }

int tda_sync(void) { return td_enqueue(TD_J_SYNC, TD_K_SYNC, "", "", 0, ""); }

int tda_sync_due(void) {
    if (!td.sync_at) return 1;
    return (unsigned)time_now_ms() - td.sync_at >= TD_SYNC_TTL_MS;
}

int tda_fetch_album(const char *id) {
    return id && id[0] ? td_enqueue(TD_J_ALBUM, TD_K_ALBUM, id, id, 0, "") : TD_PARSE;
}
int tda_fetch_playlist(const char *uuid) {
    return uuid && uuid[0] ? td_enqueue(TD_J_PLAYLIST, TD_K_PLAYLIST, uuid, uuid, 0, "") : TD_PARSE;
}
int tda_fetch_artist_albums(const char *id) {
    return id && id[0] ? td_enqueue(TD_J_ARTIST_ALBUMS, TD_K_ARTIST_ALBUMS, id, id, 0, "") : TD_PARSE;
}
int tda_fetch_artist_tracks(const char *id) {
    return id && id[0] ? td_enqueue(TD_J_ARTIST_TRACKS, TD_K_ARTIST_TRACKS, id, id, 0, "") : TD_PARSE;
}
int tda_fetch_artist_similar(const char *id) {
    return id && id[0] ? td_enqueue(TD_J_ARTIST_SIMILAR, TD_K_ARTIST_SIMILAR, id, id, 0, "") : TD_PARSE;
}
int tda_fetch_artist_bio(const char *id) {
    return id && id[0] ? td_enqueue(TD_J_ARTIST_BIO, TD_K_ARTIST_BIO, id, id, 0, "") : TD_PARSE;
}
int tda_fetch_album_review(const char *id) {
    return id && id[0] ? td_enqueue(TD_J_ALBUM_REVIEW, TD_K_ALBUM_REVIEW, id, id, 0, "") : TD_PARSE;
}
int tda_fetch_track_credits(const char *id) {
    return id && id[0] ? td_enqueue(TD_J_TRACK_CREDITS, TD_K_TRACK_CREDITS, id, id, 0, "") : TD_PARSE;
}
int tda_fetch_radio(int artist, const char *id) {
    char key[TD_ID + 4];
    if (!id || !id[0]) return TD_PARSE;
    td_radio_key(artist, id, key, sizeof key);
    return td_enqueue(TD_J_RADIO, TD_K_RADIO, key, id, artist != 0, "");
}
int tda_fetch_mix_items(const char *mix_id) {
    return mix_id && mix_id[0] ? td_enqueue(TD_J_MIX_ITEMS, TD_K_MIX_ITEMS, mix_id, mix_id, 0, "") : TD_PARSE;
}
int tda_fetch_feed(const char *key) { return td_enqueue(TD_J_FEED, TD_K_FEED, key, "", 0, key); }
static int td_mut_queued(int r) {
    if (r == TD_OK && !td.mut_timer) td.mut_timer = timer_add(td_mut_tick, (void *)0, 100);
    return r;
}

static int td_mut_enqueue_ver(int job, const char *id, int arg, const char *term, unsigned ver) {
    return td_mut_queued(td_enqueue_ver(job, -1, "", id, arg, term, ver));
}

/* A job with tracks. Their hash is its ver, so that only the same tracks count as the same job. */
static int td_mut_enqueue_ids(int job, const char *id, const char *term, const char *ids) {
    char *own = strdup(ids);
    int r;
    if (!own) return TD_NOMEM;
    r = td_mut_queued(td_enqueue_ids(job, -1, "", id, 0, term, td_hash(ids), &own));
    free(own);
    return r;
}

static int td_mut_enqueue(int job, const char *id, int arg, const char *term) {
    return td_mut_enqueue_ver(job, id, arg, term, 0);
}

unsigned tda_playlist_ver(const char *uuid) {
    td_detail_t *d;
    unsigned v = 0;
    if (!uuid || !uuid[0]) return 0;
    td_lock();
    if ((d = td_detail_find(TD_K_PLAYLIST, uuid)) != (td_detail_t *)0) v = d->ver;
    td_unlock();
    return v;
}

int tda_playlist_add_tracks(const char *uuid, const char *ids) {
    if (!uuid || !uuid[0] || !ids || !ids[0]) return TD_PARSE;
    return td_mut_enqueue_ids(TD_J_PL_ADD, uuid, "", ids);
}
int tda_playlist_remove_track(const char *uuid, int index, const char *track_id, unsigned expect_ver) {
    int match = 0;
    if (!uuid || !uuid[0] || index < 0 || !track_id || !track_id[0]) return TD_PARSE;
    td_lock();
    {
        td_detail_t *d = td_detail_find(TD_K_PLAYLIST, uuid);
        if (d && index < d->tracks.n && (!expect_ver || d->ver == expect_ver) &&
            !strcmp(d->tracks.v[index].id, track_id))
            match = 1;
    }
    td_unlock();
    if (!match) {
        /* List changed between opening the menu and confirming removal: refresh UI and refuse stale delete. */
        (void)tda_fetch_playlist(uuid);
        td_bump();
        return TD_BUSY;
    }
    return td_mut_enqueue_ver(TD_J_PL_DEL, uuid, index, track_id, expect_ver);
}
int tda_playlist_create(const char *title, const char *ids) {
    if (!title || !title[0]) return TD_PARSE;
    if (!ids || !ids[0]) return td_mut_enqueue(TD_J_PL_CREATE, "", 0, title);
    return td_mut_enqueue_ids(TD_J_PL_CREATE, "", title, ids);
}
int tda_playlist_rename(const char *uuid, const char *title) {
    if (!uuid || !uuid[0] || !title || !title[0]) return TD_PARSE;
    return td_mut_enqueue(TD_J_PL_RENAME, uuid, 0, title);
}
int tda_playlist_delete(const char *uuid) {
    if (!uuid || !uuid[0]) return TD_PARSE;
    return td_mut_enqueue(TD_J_PL_DELETE, uuid, 0, "");
}
int tda_tracks_total(const char *playlist_uuid) {
    int tot = 0;
    td_lock();
    if (!playlist_uuid || !playlist_uuid[0]) {
        if (td.col_tracks_total > td.col_tracks.n) tot = td.col_tracks_total;
    } else {
        td_detail_t *d = td_detail_find(TD_K_PLAYLIST, playlist_uuid);
        if (d && d->total > d->tracks.n) tot = d->total;
    }
    td_unlock();
    return tot;
}
int tda_fetch_genres(void) { return td_enqueue(TD_J_GENRES, TD_K_GENRES, "", "", 0, ""); }

int tda_fetch_explore(int ex_kind, const char *genre_path) {
    char key[TD_EX_KEY];
    td_explore_key(ex_kind & ~TD_EX_WHOLE, genre_path, key, sizeof key);
    return td_enqueue(TD_J_EXPLORE, TD_K_EXPLORE, key, "", ex_kind, genre_path ? genre_path : "");
}

void tda_explore_rest(int ex_kind, const char *genre_path) {
    char key[TD_EX_KEY];
    td_detail_t *d;
    int part;
    td_explore_key(ex_kind, genre_path, key, sizeof key);
    td_lock();
    d = td_detail_find(TD_K_EXPLORE, key);
    part = d && d->part;
    td_unlock();
    if (part) tda_fetch_explore(ex_kind | TD_EX_WHOLE, genre_path);
}

int tda_search(const char *query) {
    if (!query || !query[0]) return TD_PARSE;
    td_lock();
    td_str_copy(td.search_want, sizeof td.search_want, query);
    ++td.search_seq;
    td_unlock();
    return td_enqueue(TD_J_SEARCH, TD_K_SEARCH, "", "", 0, query);
}

int tda_search_is(const char *query) { return query && td.search_done == td_hash(query); }

int tda_is_fav(int kind, const char *id) {
    int i, found = 0;
    if (kind < 0 || kind >= TD_FAV_KINDS || !id || !id[0]) return 0;
    td_lock();
    for (i = 0; i < td.fav_n[kind]; ++i)
        if (!strcmp(td.fav_ids[kind][i], id)) {
            found = 1;
            break;
        }
    td_unlock();
    return found;
}

int tda_star(int kind, const char *id, int on) {
    int r, prev;
    td_pstar_t *ps;
    if (kind < 0 || kind >= TD_FAV_KINDS || !id || !id[0]) return TD_PARSE;
    if (get_wifisignal() <= 0) return TD_NOWIFI;
    td_lock();
    prev = td_fav_set_locked(kind, id, on);
    ps = td_pstar_alloc_locked(kind, id, prev);
    if (ps) ++ps->pending;
    td_unlock();
    td_mark();
    r = td_enqueue(TD_J_STAR, -1, "", id, (kind << 1) | (on ? 1 : 0), "");
    if (r != TD_OK) {
        td_lock();
        ps = td_pstar_find_locked(kind, id);
        if (ps) {
            if (--ps->pending == 0) {
                (void)td_fav_set_locked(kind, id, ps->confirmed);
                ps->id[0] = 0;
            }
        } else {
            (void)td_fav_set_locked(kind, id, prev);
        }
        td_unlock();
        td_mark();
    }
    return r;
}

int tda_is_fav_track(const char *id) { return tda_is_fav(TD_FAV_TRACK, id); }
int tda_star_track(const char *id, int on) { return tda_star(TD_FAV_TRACK, id, on); }

/* Cached reads (copy out under spinlock) */
static int td_copy_tracks(const td_tracks_t *src, td_tracks_t *out) {
    out->v = (td_track_t *)0, out->n = 0;
    if (!src->v || src->n <= 0) return 0;
    out->v = (td_track_t *)calloc((unsigned)src->n, sizeof *out->v);
    if (!out->v) return 0;
    memcpy(out->v, src->v, (unsigned)src->n * sizeof *out->v);
    out->n = src->n;
    return out->n;
}

static int td_copy_albums(const td_albums_t *src, td_albums_t *out) {
    out->v = (td_album_t *)0, out->n = 0;
    if (!src->v || src->n <= 0) return 0;
    out->v = (td_album_t *)calloc((unsigned)src->n, sizeof *out->v);
    if (!out->v) return 0;
    memcpy(out->v, src->v, (unsigned)src->n * sizeof *out->v);
    out->n = src->n;
    return out->n;
}

static int td_copy_artists(const td_artists_t *src, td_artists_t *out) {
    out->v = (td_artist_t *)0, out->n = 0;
    if (!src->v || src->n <= 0) return 0;
    out->v = (td_artist_t *)calloc((unsigned)src->n, sizeof *out->v);
    if (!out->v) return 0;
    memcpy(out->v, src->v, (unsigned)src->n * sizeof *out->v);
    out->n = src->n;
    return out->n;
}

static int td_copy_playlists(const td_playlists_t *src, td_playlists_t *out) {
    out->v = (td_playlist_t *)0, out->n = 0;
    if (!src->v || src->n <= 0) return 0;
    out->v = (td_playlist_t *)calloc((unsigned)src->n, sizeof *out->v);
    if (!out->v) return 0;
    memcpy(out->v, src->v, (unsigned)src->n * sizeof *out->v);
    out->n = src->n;
    return out->n;
}

int tda_col_tracks(td_tracks_t *out) {
    int n;
    td_ensure_loaded();
    td_lock();
    n = td_copy_tracks(&td.col_tracks, out);
    td_unlock();
    return n;
}
int tda_col_albums(td_albums_t *out) {
    int n;
    td_ensure_loaded();
    td_lock();
    n = td_copy_albums(&td.col_albums, out);
    td_unlock();
    return n;
}
int tda_col_artists(td_artists_t *out) {
    int n;
    td_ensure_loaded();
    td_lock();
    n = td_copy_artists(&td.col_artists, out);
    td_unlock();
    return n;
}
int tda_col_playlists(td_playlists_t *out) {
    int n;
    td_ensure_loaded();
    td_lock();
    n = td_copy_playlists(&td.col_playlists, out);
    td_unlock();
    return n;
}

unsigned tda_playlist_creator_id(const char *uuid) {
    unsigned cid = 0;
    int i;
    if (!uuid || !uuid[0]) return 0;
    td_ensure_loaded();
    td_lock();
    for (i = 0; i < td.col_playlists.n; ++i)
        if (!strcmp(td.col_playlists.v[i].id, uuid)) {
            cid = td.col_playlists.v[i].creator_id;
            break;
        }
    td_unlock();
    return cid;
}

int tda_col_summary(int count[4], td_album_t *recent, int max) {
    int n;
    td_ensure_loaded();
    td_lock();
    count[0] = td.col_tracks.n, count[1] = td.col_albums.n;
    count[2] = td.col_artists.n, count[3] = td.col_playlists.n;
    n = !td.col_albums.v ? 0 : count[1] < max ? count[1] : max; /* (synced newest first) */
    if (n > 0) memcpy(recent, td.col_albums.v, (unsigned)n * sizeof *recent);
    td_unlock();
    return n > 0 ? n : 0;
}

int tda_album_tracks(const char *id, td_tracks_t *out) {
    td_detail_t *d;
    int n = 0;
    out->v = (td_track_t *)0, out->n = 0;
    td_lock();
    if ((d = td_detail_find(TD_K_ALBUM, id)) != (td_detail_t *)0) n = td_copy_tracks(&d->tracks, out);
    td_unlock();
    if (!n && get_wifisignal() <= 0) n = tda_dl_album_tracks(id, out);
    return n;
}
int tda_playlist_tracks(const char *uuid, td_tracks_t *out) {
    td_detail_t *d;
    int n = 0;
    out->v = (td_track_t *)0, out->n = 0;
    td_lock();
    if ((d = td_detail_find(TD_K_PLAYLIST, uuid)) != (td_detail_t *)0) n = td_copy_tracks(&d->tracks, out);
    td_unlock();
    return n;
}
int tda_artist_albums(const char *id, td_albums_t *out) {
    td_detail_t *d;
    int n = 0;
    out->v = (td_album_t *)0, out->n = 0;
    td_lock();
    if ((d = td_detail_find(TD_K_ARTIST_ALBUMS, id)) != (td_detail_t *)0) n = td_copy_albums(&d->albums, out);
    td_unlock();
    return n;
}
int tda_artist_picture(const char *id, char *out, unsigned cap) {
    td_detail_t *d;
    int i, ok = 0;
    if (out && cap) out[0] = 0;
    if (!id || !id[0] || !out || !cap) return 0;
    td_lock();
    if ((d = td_detail_find(TD_K_ARTIST_ALBUMS, id)) != (td_detail_t *)0 && d->picture[0]) {
        td_str_copy(out, cap, d->picture);
        ok = 1;
    }
    for (i = 0; !ok && i < td.col_artists.n; ++i)
        if (!strcmp(td.col_artists.v[i].id, id) && td.col_artists.v[i].picture[0]) {
            td_str_copy(out, cap, td.col_artists.v[i].picture);
            ok = 1;
        }
    for (i = 0; !ok && i < td.sr_artists.n; ++i)
        if (!strcmp(td.sr_artists.v[i].id, id) && td.sr_artists.v[i].picture[0]) {
            td_str_copy(out, cap, td.sr_artists.v[i].picture);
            ok = 1;
        }
    td_unlock();
    return ok;
}
int tda_artist_tracks(const char *id, td_tracks_t *out) {
    td_detail_t *d;
    int n = 0;
    out->v = (td_track_t *)0, out->n = 0;
    td_lock();
    if ((d = td_detail_find(TD_K_ARTIST_TRACKS, id)) != (td_detail_t *)0) n = td_copy_tracks(&d->tracks, out);
    td_unlock();
    return n;
}
int tda_artist_similar(const char *id, td_artists_t *out) {
    td_detail_t *d;
    int n = 0;
    out->v = (td_artist_t *)0, out->n = 0;
    td_lock();
    if ((d = td_detail_find(TD_K_ARTIST_SIMILAR, id)) != (td_detail_t *)0) n = td_copy_artists(&d->artists, out);
    td_unlock();
    return n;
}
static int td_read_bio(int kind, const char *id, char *text_out, unsigned text_cap, char *src_out, unsigned src_cap) {
    td_detail_t *d;
    int ok = 0;
    if (text_out && text_cap) text_out[0] = 0;
    if (src_out && src_cap) src_out[0] = 0;
    if (!id || !id[0]) return 0;
    td_lock();
    if ((d = td_detail_find(kind, id)) != (td_detail_t *)0 && d->bio_text && d->bio_text[0]) {
        if (text_out && text_cap) td_str_copy(text_out, text_cap, d->bio_text);
        if (src_out && src_cap) td_str_copy(src_out, src_cap, d->bio_src);
        ok = 1;
    }
    td_unlock();
    return ok;
}
int tda_artist_bio(const char *id, char *text_out, unsigned text_cap, char *src_out, unsigned src_cap) {
    return td_read_bio(TD_K_ARTIST_BIO, id, text_out, text_cap, src_out, src_cap);
}
int tda_album_review(const char *id, char *text_out, unsigned text_cap, char *src_out, unsigned src_cap) {
    return td_read_bio(TD_K_ALBUM_REVIEW, id, text_out, text_cap, src_out, src_cap);
}
int tda_track_credits(const char *id, td_credits_t *out) {
    td_detail_t *d;
    int n = 0;
    out->v = (td_credit_t *)0, out->n = 0;
    if (!id || !id[0]) return 0;
    td_lock();
    if ((d = td_detail_find(TD_K_TRACK_CREDITS, id)) != (td_detail_t *)0 && d->credits.v && d->credits.n > 0) {
        out->v = (td_credit_t *)calloc((unsigned)d->credits.n, sizeof *out->v);
        if (out->v) {
            memcpy(out->v, d->credits.v, (unsigned)d->credits.n * sizeof *out->v);
            out->n = n = d->credits.n;
        }
    }
    td_unlock();
    return n;
}
void tda_free_credits(td_credits_t *x) { free(x->v), x->v = (td_credit_t *)0, x->n = 0; }
unsigned tda_feed_ver(const char *key) {
    td_detail_t *d;
    unsigned v;
    td_lock();
    d = td_detail_find(TD_K_FEED, key);
    v = d ? d->ver : 0;
    td_unlock();
    return v;
}
int tda_feed(const char *key, td_feed_t *out) {
    td_detail_t *d;
    int n = 0;
    memset(out, 0, sizeof *out);
    td_lock();
    if ((d = td_detail_find(TD_K_FEED, key)) != (td_detail_t *)0) n = td_copy_feed(&d->feed, out);
    td_unlock();
    return n;
}
void tda_free_feed(td_feed_t *x) {
    free(x->group), free(x->item), free(x->kind), free(x->track);
    memset(x, 0, sizeof *x);
}
int tda_mix_tracks(const char *mix_id, td_tracks_t *out) {
    td_detail_t *d;
    int n = 0;
    out->v = (td_track_t *)0, out->n = 0;
    td_lock();
    if ((d = td_detail_find(TD_K_MIX_ITEMS, mix_id)) != (td_detail_t *)0) n = td_copy_tracks(&d->tracks, out);
    td_unlock();
    return n;
}
int tda_cut(int kind, const char *key) {
    td_detail_t *d;
    int cut;
    td_lock();
    d = td_detail_find(kind, key);
    cut = d && d->cut;
    td_unlock();
    return cut;
}
int tda_own_playlists(td_playlists_t *out) {
    int i, n = 0;
    unsigned uid;
    out->v = (td_playlist_t *)0, out->n = 0;
    td_ensure_loaded();
    td_lock();
    uid = td.conf.user_id;
    if (uid && td.col_playlists.v && td.col_playlists.n > 0) {
        out->v = (td_playlist_t *)calloc((unsigned)td.col_playlists.n, sizeof *out->v);
        if (out->v) {
            for (i = 0; i < td.col_playlists.n; ++i)
                if (td.col_playlists.v[i].creator_id == uid) out->v[n++] = td.col_playlists.v[i];
            if (!n) free(out->v), out->v = (td_playlist_t *)0;
            out->n = n;
        }
    }
    td_unlock();
    return out->n;
}
int tda_radio_tracks(int artist, const char *id, td_tracks_t *out) {
    char key[TD_ID + 4];
    td_detail_t *d;
    int n = 0;
    out->v = (td_track_t *)0, out->n = 0;
    if (!id || !id[0]) return 0;
    td_radio_key(artist, id, key, sizeof key);
    td_lock();
    if ((d = td_detail_find(TD_K_RADIO, key)) != (td_detail_t *)0) n = td_copy_tracks(&d->tracks, out);
    td_unlock();
    return n;
}
int tda_radio_state(int artist, const char *id, int *code) {
    char key[TD_ID + 4];
    if (!id || !id[0]) return TD_ST_NONE;
    td_radio_key(artist, id, key, sizeof key);
    return tda_state(TD_K_RADIO, key, code);
}

int tda_genres(td_genres_t *out) {
    out->v = (td_genre_t *)0, out->n = 0;
    td_lock();
    if (td.genres.v && td.genres.n > 0) {
        out->v = (td_genre_t *)calloc((unsigned)td.genres.n, sizeof *out->v);
        if (out->v) {
            memcpy(out->v, td.genres.v, (unsigned)td.genres.n * sizeof *out->v);
            out->n = td.genres.n;
        }
    }
    td_unlock();
    return out->n;
}

int tda_explore_tracks(int ex_kind, const char *genre_path, td_tracks_t *out) {
    char key[TD_EX_KEY];
    td_detail_t *d;
    int n = 0;
    out->v = (td_track_t *)0, out->n = 0;
    td_explore_key(ex_kind, genre_path, key, sizeof key);
    td_lock();
    if ((d = td_detail_find(TD_K_EXPLORE, key)) != (td_detail_t *)0) n = td_copy_tracks(&d->tracks, out);
    td_unlock();
    return n;
}
int tda_explore_albums(int ex_kind, const char *genre_path, td_albums_t *out) {
    char key[TD_EX_KEY];
    td_detail_t *d;
    int n = 0;
    out->v = (td_album_t *)0, out->n = 0;
    td_explore_key(ex_kind, genre_path, key, sizeof key);
    td_lock();
    if ((d = td_detail_find(TD_K_EXPLORE, key)) != (td_detail_t *)0) n = td_copy_albums(&d->albums, out);
    td_unlock();
    return n;
}
int tda_explore_playlists(int ex_kind, const char *genre_path, td_playlists_t *out) {
    char key[TD_EX_KEY];
    td_detail_t *d;
    int n = 0;
    out->v = (td_playlist_t *)0, out->n = 0;
    td_explore_key(ex_kind, genre_path, key, sizeof key);
    td_lock();
    if ((d = td_detail_find(TD_K_EXPLORE, key)) != (td_detail_t *)0) n = td_copy_playlists(&d->playlists, out);
    td_unlock();
    return n;
}

int tda_search_tracks(td_tracks_t *out) {
    int n;
    td_lock();
    n = td_copy_tracks(&td.sr_tracks, out);
    td_unlock();
    return n;
}
int tda_search_albums(td_albums_t *out) {
    int n;
    td_lock();
    n = td_copy_albums(&td.sr_albums, out);
    td_unlock();
    return n;
}
int tda_search_artists(td_artists_t *out) {
    int n;
    td_lock();
    n = td_copy_artists(&td.sr_artists, out);
    td_unlock();
    return n;
}
int tda_search_playlists(td_playlists_t *out) {
    int n;
    td_lock();
    n = td_copy_playlists(&td.sr_playlists, out);
    td_unlock();
    return n;
}

void tda_free_tracks(td_tracks_t *x) { free(x->v), x->v = (td_track_t *)0, x->n = 0; }
void tda_free_albums(td_albums_t *x) { free(x->v), x->v = (td_album_t *)0, x->n = 0; }
void tda_free_artists(td_artists_t *x) { free(x->v), x->v = (td_artist_t *)0, x->n = 0; }
void tda_free_playlists(td_playlists_t *x) { free(x->v), x->v = (td_playlist_t *)0, x->n = 0; }
void tda_free_genres(td_genres_t *x) { free(x->v), x->v = (td_genre_t *)0, x->n = 0; }

/* Covers */
int tda_cover_get(const char *uuid, char *path, unsigned cap) {
    if (!uuid || !uuid[0] || !path || !cap) return -1;
    snprintf(path, cap, "%s/%08x.jpg", td_cov_dir(), td_hash(uuid));
    if (access(path, F_OK) == 0) return 1;
    if (get_wifisignal() <= 0) return -1;
    td_enqueue(TD_J_COVER, -1, "", uuid, 0, "");
    return 0;
}

int tda_cover_url(unsigned key, char *url, unsigned cap) {
    if (!key || !url || !cap) return 0;
    snprintf(url, cap, "file://%s/%08x.jpg", td_cov_dir(), key);
    return 1;
}

/* Queue map & JIT stream playback */
int td_is_path(const char *path) {
    return path && path[0] == 't' && path[1] == 'd' && path[2] == ':' && path[3] == '/' && path[4] == '/';
}

static int td_next_rid(void) {
    if (td.rid_next >= TD_RID_BASE || td.rid_next < TD_RID_BASE - 0x00ffffff) td.rid_next = TD_RID_BASE - 1;
    return td.rid_next--;
}

static void td_map_put(td_qmap_t *m, int rid, const td_track_t *t) {
    m->rec = rid;
    td_str_copy(m->id, sizeof m->id, t->id);
    td_str_copy(m->album_id, sizeof m->album_id, t->album_id);
    td_str_copy(m->artist_id, sizeof m->artist_id, t->artist_id);
    td_str_copy(m->cover, sizeof m->cover, t->cover);
    m->seconds = t->seconds, m->hires = t->hires;
}

static const td_qmap_t *td_map_find(int rec_id) {
    int i;
    if (rec_id > TD_RID_BASE) return (const td_qmap_t *)0;
    for (i = 0; i < td.map_n; ++i)
        if (td.map[i].rec == rec_id) return &td.map[i];
    return (const td_qmap_t *)0;
}

int tda_queue_note(const td_track_t *tracks, int n, int *ids) {
    td_qmap_t *m;
    int i;
    if (!tracks || n <= 0 || !ids) return -1;
    m = (td_qmap_t *)calloc((unsigned)n, sizeof *m);
    if (!m) return -1;
    for (i = 0; i < n; ++i) {
        int rid = td_next_rid();
        td_map_put(&m[i], rid, &tracks[i]);
        ids[i] = rid;
    }
    free(td.prev_map);
    td.prev_map = td.map, td.prev_n = td.map_n, td.prev_cap = td.map_cap;
    td.map = m, td.map_n = n, td.map_cap = n;
    td.active = 1;
    return 0;
}

void tda_queue_keep(void) { free(td.prev_map), td.prev_map = (td_qmap_t *)0, td.prev_n = 0, td.prev_cap = 0; }

void tda_queue_undo(void) {
    free(td.map);
    td.map = td.prev_map, td.map_n = td.prev_n, td.map_cap = td.prev_cap;
    td.prev_map = (td_qmap_t *)0, td.prev_n = 0, td.prev_cap = 0;
}

int tda_queue_add(const td_track_t *track) {
    int rid;
    if (!track) return 0;
    if (td.map_n >= td.map_cap) {
        int ncap = td.map_cap ? td.map_cap * 2 : 16;
        td_qmap_t *m = (td_qmap_t *)calloc((unsigned)ncap, sizeof *m);
        if (!m) return 0;
        if (td.map && td.map_n) memcpy(m, td.map, (unsigned)td.map_n * sizeof *m);
        free(td.map);
        td.map = m, td.map_cap = ncap;
    }
    rid = td_next_rid();
    td_map_put(&td.map[td.map_n++], rid, track);
    td.active = 1;
    return rid;
}

void tda_queue_trim(int n) {
    if (n > 0) td.map_n = n < td.map_n ? td.map_n - n : 0;
}

const char *tda_rec_track(int rec_id) {
    const td_qmap_t *m = td_map_find(rec_id);
    return m ? m->id : "";
}

int tda_rec_row(int rec_id, td_track_t *out) {
    const td_qmap_t *m = td_map_find(rec_id);
    if (!m) return 0;
    td_str_copy(out->id, sizeof out->id, m->id);
    td_str_copy(out->album_id, sizeof out->album_id, m->album_id);
    td_str_copy(out->artist_id, sizeof out->artist_id, m->artist_id);
    td_str_copy(out->cover, sizeof out->cover, m->cover);
    out->seconds = m->seconds, out->hires = m->hires;
    return 1;
}

int tda_rec_cover(void *rec, char *path, unsigned cap) {
    const td_qmap_t *m = rec ? td_map_find(I(rec, REC_ID)) : (const td_qmap_t *)0;
    return m ? tda_cover_get(m->cover, path, cap) : -1;
}

int tda_playing_stream(void) {
    void *rec = cc_playing();
    return rec && td_is_path(P(rec, REC_PATH));
}

int tda_resolving(void) { return td.active && td.p_busy && !td.p_paused && tda_playing_stream(); }

/* The worker runs and downloads are queued. */
static int td_dl_busy(void) {
    int i, any = 0;
    if (!td.busy) return 0;
    td_lock();
    if (td.dl_q)
        for (i = 0; i < TD_DL_QMAX && !any; ++i) any = td.dl_q[i].state != 0;
    td_unlock();
    return any;
}

/* Keep the player awake while a TIDAL stream is active or a download runs (mirrors patch/sbsrc.c nl_awake_tick). It is
 * also where a failed download is told: the worker cannot touch the UI. */
static int td_awake_tick(const void *timer) {
    int st = mclGetPlayStatus(), ours = tda_playing_stream(), busy;
    (void)timer;
    if (td.dl_failed) {
        td.dl_failed = 0;
        pod_toast(TR("Download interrupted"));
    }
    if (td.dl_retry_at && !td.busy && td_has_dl_wait((td_conf_t *)0)) (void)td_enqueue(TD_J_DL, -1, "", "", 0, "");
    /* Evaluate after re-enqueue so the timer stays alive through every retry and any failure toast. */
    busy = td_dl_busy() || td_dl_not_yet() || td.dl_failed;
    /* The next song is known now: it is fetched ahead as any other. */
    if (st == 2 && ours && !td.p_busy && !td.p_fail && td_autoplay_tick())
        td_sched_cache(P(cc_playing(), REC_PATH) + 5);
    if (td.p_busy || (st == 2 && ours && !td.p_fail) || busy) {
        reset_poweroptions_timer(1, 1, 0);
        return RET_REPEAT;
    }
    if ((int)((unsigned)time_now_ms() - td.awake_until) < 0 || (ours && st == 3)) return RET_REPEAT;
    td.awake = 0;
    return RET_OK;
}

static void td_awake_arm(void) {
    td.awake_until = (unsigned)time_now_ms() + TD_AWAKE_GRACE_MS;
    if (!td.awake) td.awake = timer_add(td_awake_tick, (void *)0, TD_AWAKE_MS);
}

static void td_ucache_drop(const char *id) {
    int i;
    td_lock();
    for (i = 0; i < TD_URL_CACHE; ++i)
        if (!strcmp(td.ucache[i].id, id)) td.ucache[i].url[0] = 0;
    td_unlock();
}

static int td_ucache_find(const char *id, int quality, char *url, unsigned cap) {
    unsigned now = (unsigned)time_now_ms();
    int i, hit = 0;
    td_lock();
    for (i = 0; i < TD_URL_CACHE; ++i) {
        if (td.ucache[i].url[0] && td.ucache[i].quality == quality && !strcmp(td.ucache[i].id, id) &&
            now - td.ucache[i].at < TD_URL_TTL_MS) {
            td_str_copy(url, cap, td.ucache[i].url);
            hit = 1;
            break;
        }
    }
    td_unlock();
    return hit;
}

static void td_ucache_put(const char *id, int quality, const char *url, const td_stream_info_t *info) {
    unsigned now = (unsigned)time_now_ms();
    int i, slot = 0;
    td_lock();
    for (i = 0; i < TD_URL_CACHE; ++i) {
        if (!td.ucache[i].url[0] || !strcmp(td.ucache[i].id, id)) {
            slot = i;
            break;
        }
        if (td.ucache[i].at < td.ucache[slot].at) slot = i;
    }
    td_str_copy(td.ucache[slot].id, sizeof td.ucache[slot].id, id);
    td_str_copy(td.ucache[slot].url, sizeof td.ucache[slot].url, url);
    td.ucache[slot].quality = quality;
    td.ucache[slot].at = now;
    if (info)
        td.ucache[slot].info = *info;
    else
        memset(&td.ucache[slot].info, 0, sizeof td.ucache[slot].info);
    td_unlock();
}

static int td_info_has(const td_stream_info_t *info) {
    return info->sample_rate || info->bit_depth || info->quality[0] || info->codec[0];
}

static int td_probe_local_flac(const char *path, td_stream_info_t *out) {
    unsigned char hdr[42];
    int fd, n;
    unsigned plen = path ? (unsigned)strlen(path) : 0;
    if (plen < 5u || strcmp(path + plen - 5u, ".flac") != 0) return 0;
    fd = open(path, O_RDONLY, 0);
    if (fd < 0) return 0;
    n = read(fd, hdr, sizeof hdr);
    close(fd);
    return n >= 26 && tdp_flac_info(hdr, (unsigned)n, out);
}

/* What a file on the card holds: a FLAC's own header; an AAC file has no more than the quality in its name (_q<TD_Q_*>). */
static int td_file_info(const char *path, td_stream_info_t *out) {
    unsigned n = (unsigned)strlen(path);
    int q;
    if (td_probe_local_flac(path, out)) return 1;
    if (n < 5u || strcmp(path + n - 4u, ".m4a") != 0) return 0;
    q = path[n - 5u] - '0';
    td_str_copy(out->codec, sizeof out->codec, "AAC");
    if (q >= 0 && q < TD_Q_LOSSLESS) td_str_copy(out->quality, sizeof out->quality, tda_quality_api(q));
    return 1;
}

int tda_stream_info(const char *id, td_stream_info_t *out) {
    char local[160];
    int i, hit = 0, q;
    if (out) memset(out, 0, sizeof *out);
    if (!id || !id[0] || !out) return 0;
    td_ensure_loaded();
    if (tda_dl_path(id, local, sizeof local) && td_file_info(local, out)) return 1; /* (it plays before any stream) */
    q = td.quality;
    td_lock();
    for (i = 0; i < TD_URL_CACHE; ++i) {
        if (td.ucache[i].url[0] && td.ucache[i].quality == q && !strcmp(td.ucache[i].id, id) &&
            td_info_has(&td.ucache[i].info)) {
            *out = td.ucache[i].info;
            hit = 1;
            break;
        }
    }
    if (!hit && td.p_done && td.p_code == TD_OK && td.p_q == q && !strcmp(td.p_id, id) && td_info_has(&td.p_info)) {
        *out = td.p_info;
        hit = 1;
    }
    td_unlock();
    if (!hit && tda_audio_path(id, q, local, sizeof local)) hit = td_file_info(local, out);
    return hit;
}

static void td_play_off(void) {
    td.skip_n = 0;
    m1_timer_stop(&td.skip_timer);
    m1_cancel_bump(&td.cache_drop);
    td_lock();
    ++td.p_seq;
    td.p_busy = 0;
    td.p_done = 0;
    td.p_fail = 0;
    td_unlock();
    m1_timer_stop(&td.p_timer);
    m1_timer_stop(&td.c_timer);
}

/* The player goes on to something else. */
void tda_cancel_play(void) {
    if (!td.active) return;
    td_play_off();
    td_keep_song(0, "");
}

static void td_next_queue_id(char *out, unsigned cap) {
    void *list, *nxt;
    int pos;
    const char *p;
    out[0] = 0;
    if (mclGetPlayMode() == MODE_REPEAT_ONE) return;
    list = *(void **)PLAY_QUEUE;
    pos = mclGetPlayPos();
    if (!list || pos < 0 || (unsigned)(pos + 1) >= deque_size(list)) return;
    nxt = deque_at(list, (unsigned)(pos + 1));
    p = nxt ? P(nxt, REC_PATH) : (const char *)0;
    if (td_is_path(p)) td_str_copy(out, cap, p + 5);
}

static int td_cache_tick(const void *timer) {
    void *rec;
    const char *cur;
    (void)timer;
    td.c_timer = 0;
    if (!td.active || !td.c_id[0] || get_wifisignal() <= 0 || rd_running()) return RET_OK;
    if (mclGetPlayStatus() != MB_PLAYING) return RET_OK;
    rec = cc_playing();
    cur = rec ? P(rec, REC_PATH) : (const char *)0;
    if (!td_is_path(cur) || strcmp(cur + 5, td.c_id) != 0) return RET_OK;
    td_next_queue_id(td.c_next_id, sizeof td.c_next_id);
    (void)td_enqueue_ver(TD_J_CACHE, -1, "", td.c_id, td.c_q, td.c_next_id, td.cache_drop.gen);
    return RET_OK;
}

static void td_sched_cache(const char *track_id) {
    m1_timer_stop(&td.c_timer);
    td.c_id[0] = td.c_next_id[0] = 0;
    if (!track_id || !track_id[0] || get_wifisignal() <= 0) return;
    td_str_copy(td.c_id, sizeof td.c_id, track_id);
    td.c_q = td.quality;
    td_next_queue_id(td.c_next_id, sizeof td.c_next_id);
    td.c_timer = timer_add(td_cache_tick, (void *)0, TD_CACHE_DELAY_MS);
}

static int td_launch_url(const char *url, int resume, int paused) {
    int r;
    if (*(volatile int *)HCI_SOCK_FD == -1) return 0;
    if (*(volatile unsigned char *)HCI_RUNNING) mclStop();
    td.p_file = url[0] == '/';
    rd_dac_take();
    *(volatile int *)RESUME_POS = resume >= 0 ? resume : 0;
    r = mcl_tidalStartPlayer(url);
    mclSetMute(0);
    if (r != 1) return 0;
    if (paused) mclSetPause();
    td.skip_n = 0;
    td_awake_arm();
    return 1;
}

/* A track that TIDAL will not stream does not stop the queue, as a missing file does not (patch/songops.c). The player is
 * stopped by now, where stock's mclAutoChange does nothing, so its step is made here. */
static int td_skip_tick(const void *timer) {
    void *rec = cc_playing();
    const char *cur = rec ? P(rec, REC_PATH) : (const char *)0;
    (void)timer;
    td.skip_timer = 0;
    if (!td.p_fail || td.p_busy || rd_running() || home_off() || !td_is_path(cur) || strcmp(cur + 5, td.p_id) != 0)
        return RET_OK;
    ++td.skip_n;
    mclNextSong(1);
    return RET_OK;
}

/* Only for an answer about the track itself: without a network or a session the next track fails too. */
static void td_skip_arm(int code) {
    void *list = *(void **)PLAY_QUEUE;
    unsigned size = list ? deque_size(list) : 0;
    if (code != TD_NOTFOUND && code != TD_PARSE && code != TD_NONBTS) return;
    if (mclGetPlayMode() == MODE_REPEAT_ONE || td.skip_n >= TD_SKIP_MAX || (unsigned)td.skip_n >= size) {
        td.skip_n = 0; /* the run is over: the queue stays here until the user acts */
        return;
    }
    if (!td.skip_timer) td.skip_timer = timer_add(td_skip_tick, (void *)0, TD_SKIP_MS);
}

static int td_play_tick(const void *timer) {
    char url[TD_URL], id[TD_ID];
    td_stream_info_t info;
    int done, code, resume, paused, q;
    void *rec;
    const char *cur;
    (void)timer;
    if (!td.p_busy || rd_running() || !tda_playing_stream()) {
        td.p_busy = 0;
        td.p_timer = 0;
        return RET_OK;
    }
    td_lock();
    done = td.p_done;
    code = td.p_code;
    resume = td.p_resume;
    paused = td.p_paused;
    q = td.p_q;
    td_str_copy(id, sizeof id, td.p_id);
    td_str_copy(url, sizeof url, td.p_url);
    info = td.p_info;
    td_unlock();
    if (!done) return RET_REPEAT;
    td.p_busy = 0;
    td.p_timer = 0;
    rec = cc_playing();
    cur = rec ? P(rec, REC_PATH) : (const char *)0;
    if (!td_is_path(cur) || strcmp(cur + 5, id) != 0) return RET_OK;
    if (code == TD_OK && url[0]) {
        if (td_launch_url(url, resume, paused)) {
            td.p_fail = 0;
            td_ucache_put(id, q, url, &info);
            td_sched_cache(id);
        } else {
            td.p_fail = 1;
            pod_toast(TR("Can't play"));
        }
    } else {
        td.p_fail = 1;
        pod_toast(TR(code == TD_NOWIFI   ? "Connect to Wi-Fi first"
                     : code == TD_UNAUTH ? "Session expired"
                                         : "Can't play"));
        td_skip_arm(code);
    }
    return RET_OK;
}

char *tda_lyrics(const char *id, unsigned *n) {
    char *out = (char *)0;
    unsigned size = 0;
    int slot;
    if (n) *n = 0;
    if (!id || !id[0]) return (char *)0;
    td_lock();
    slot = td_ly_has_locked(id);
    if (slot >= 0 && td.ly[slot].text) size = td.ly[slot].n;
    td_unlock();
    if (size) {
        out = calloc(1, size + 1);
        if (!out) return out;
        td_lock();
        slot = td_ly_has_locked(id);
        if (slot >= 0 && td.ly[slot].text && td.ly[slot].n == size)
            memcpy(out, td.ly[slot].text, size + 1), *n = size;
        else
            size = 0;
        td_unlock();
        if (size) return out;
        free(out);
    }
    return td_lyrics_load_disk(id, n);
}

unsigned tda_lyrics_gen(void) { return td.ly_gen; }

static void td_ask_lyrics(const char *id) {
    char *old;
    int slot, i, best = 0;
    td_lock();
    slot = td_ly_has_locked(id);
    if (slot >= 0) {
        td.ly[slot].lru = ++td.ly_lru;
        td_unlock();
        return;
    }
    for (i = 0; i < TD_LY_SLOTS; ++i) {
        if (!td.ly[i].id[0]) {
            best = i;
            break;
        }
        if (td.ly[i].lru < td.ly[best].lru) best = i;
    }
    old = td.ly[best].text;
    td_str_copy(td.ly[best].id, sizeof td.ly[best].id, id);
    td.ly[best].text = (char *)0, td.ly[best].n = 0, td.ly[best].lru = ++td.ly_lru;
    ++td.ly_gen;
    td_unlock();
    free(old);
    if (td_enqueue(TD_J_LYRICS, -1, "", id, 0, "") != TD_OK) {
        td_lock();
        slot = td_ly_has_locked(id);
        if (slot >= 0) td.ly[slot].id[0] = 0;
        td_unlock();
    }
}

static int td_begin_track(const char *track_id, int resume, int paused) {
    char cached[TD_URL];
    int r, is_dl = 0;
    td_ensure_loaded();
    m1_timer_stop(&td.skip_timer);
    td_keep_song(0, track_id);
    if ((is_dl = tda_dl_path(track_id, cached, sizeof cached)) ||
        tda_audio_path(track_id, td.quality, cached, sizeof cached)) {
        td.p_busy = 0;
        if (td_launch_url(cached, resume, paused)) {
            td.p_fail = 0;
            if (get_wifisignal() > 0) td_ask_lyrics(track_id);
            td_sched_cache(track_id);
            return 1;
        }
        /* Local file failed to launch: if auto-cache and Wi-Fi is available, drop bad cache and fall back to stream. */
        if (!is_dl) {
            unlink(cached);
            td_lock();
            td_acache_del_locked(td_acache_key_hash(track_id, td.quality));
            td_unlock();
        }
        if (get_wifisignal() <= 0) {
            td.p_fail = 1;
            pod_toast(TR("Can't play"));
            return -1;
        }
    }
    if (td_ucache_find(track_id, td.quality, cached, sizeof cached)) {
        td.p_busy = 0;
        if (td_launch_url(cached, resume, paused)) {
            td.p_fail = 0;
            td_ask_lyrics(track_id);
            td_sched_cache(track_id);
            return 1;
        }
        td.p_fail = 1;
        pod_toast(TR("Can't play"));
        return -1;
    }
    if (*(volatile unsigned char *)HCI_RUNNING) mclStop();
    td_lock();
    ++td.p_seq;
    td_str_copy(td.p_id, sizeof td.p_id, track_id);
    td.p_url[0] = 0;
    td.p_resume = resume;
    td.p_paused = paused;
    td.p_done = 0;
    td.p_code = TD_OK;
    td.p_fail = 0;
    td.p_busy = 1;
    td_unlock();
    r = td_enqueue(TD_J_PLAYURL, -1, "", track_id, (int)td.p_seq, "");
    if (r != TD_OK) {
        td.p_busy = 0;
        td.p_fail = 1;
        pod_toast(TR(r == TD_NOWIFI ? "Connect to Wi-Fi first" : "Can't play"));
        return -1;
    }
    if (!td.p_timer) {
        td.p_timer = timer_add(td_play_tick, (void *)0, TD_PLAY_TICK_MS);
        if (!td.p_timer) {
            td_lock();
            ++td.p_seq;
            td.p_busy = 0;
            td.p_done = 0;
            td.p_fail = 0;
            td_unlock();
            pod_toast(TR("Can't play"));
            return -1;
        }
    }
    td_ask_lyrics(track_id);
    td_awake_arm();
    return 1;
}

/* Called from rd_start_player (hook 34): returns 1 if this track is a TIDAL track (handled), 0 for local/Subsonic. */
int td_start_player(void) {
    void *rec;
    const char *path;
    if (!td.active) return 0;
    rec = cc_playing();
    path = rec ? P(rec, REC_PATH) : (const char *)0;
    if (!td_is_path(path)) {
        tda_cancel_play();
        return 0;
    }
    if (home_off()) return 0;
    {
        int res = *(volatile int *)RESUME_POS;
        *(volatile int *)RESUME_POS = -1;
        td_begin_track(path + 5, res >= 0 ? res : 0, 0);
    }
    return 1;
}

int td_active(void) { return td.active; }

int td_joinable(void *rec, int playing) {
    const char *path = rec ? P(rec, REC_PATH) : (const char *)0;
    if (!td_is_path(path)) return 0;
    if (playing) return td.p_file;
    td_acache_ensure_scanned();
    return td_dl_lookup(path + 5, (int *)0) == TD_DL_DONE || td_audio_index_has(path + 5);
}

int td_local_path(void *rec, char *out, unsigned cap) {
    const char *path = rec ? P(rec, REC_PATH) : (const char *)0;
    td_keep_song(1, td_is_path(path) ? path + 5 : "");
    if (!td_is_path(path)) return -1;
    return tda_dl_path(path + 5, out, cap) || tda_audio_path(path + 5, td.quality, out, cap);
}

/* What td_begin_track does around a start. */
void td_went_on(void) {
    void *rec = cc_playing();
    const char *path = rec ? P(rec, REC_PATH) : (const char *)0;
    if (!td.active) return;
    if (!td_is_path(path)) {
        tda_cancel_play();
        return;
    }
    td.p_busy = td.p_fail = td.skip_n = 0;
    td.p_file = 1;
    td_keep_song(0, path + 5);
    if (get_wifisignal() > 0) td_ask_lyrics(path + 5);
    td_sched_cache(path + 5);
    td_awake_arm();
}

/* Called from rd_auto_change (hook 36): 1 holds off stock mclAutoChange while resolving or after a stream failure (where
 * td_skip_tick goes on by itself when the track was the reason). */
int td_auto_hold(void) {
    if (!td.active || (!td.p_busy && !td.p_fail)) return 0;
    if (home_off() || !tda_playing_stream()) return 0;
    return 1;
}

/* Called from rd_save_stop / rd_save_start (hooks 35/38) on output change while a TIDAL stream plays. mclStop clears the
 * play time, so the position is taken first; like stock, a stopped player is not started again. */
int td_save_stop(void) {
    void *rec;
    int st, len = 0;
    if (!td.active || home_off() || !tda_playing_stream()) return 0;
    st = mclGetPlayStatus();
    td.save_id[0] = 0;
    td.save_pos = td.save_paused = 0;
    if (td.p_busy)
        td.save_pos = td.p_resume, td.save_paused = td.p_paused;
    else if (st == 2 || st == 3) {
        td.save_paused = st == 3;
        get_playtimeandlength(&td.save_pos, &len);
    }
    if ((td.p_busy || st == 2 || st == 3) && (rec = cc_playing()) != (void *)0)
        td_str_copy(td.save_id, sizeof td.save_id, P(rec, REC_PATH) + 5);
    td_play_off(); /* (td_save_start goes on with the song) */
    mclStop();
    return 1;
}

int td_save_start(int paused) {
    void *rec;
    const char *path;
    char id[TD_ID];
    if (!td.active || home_off()) return 0;
    rec = cc_playing();
    path = rec ? P(rec, REC_PATH) : (const char *)0;
    if (!td_is_path(path)) return 0;
    td_str_copy(id, sizeof id, td.save_id);
    td.save_id[0] = 0;
    if (!id[0]) return 1;
    td_begin_track(path + 5, !strcmp(path + 5, id) && td.save_pos > 0 ? td.save_pos : 0, paused || td.save_paused);
    return 1;
}
