/* The Subsonic songs in the queue and their audio cache (patch/sbcache.h). */
#include "offsets.inc"
#include "stock.h"
#include "common.h"
#include "covercache.h"
#include "fnv.h"
#include "home.h"
#include "m1job.h"
#include "sbapi.h"
#include "sbnet.h"
#include "sbsrc.h"
#include "sbcache.h"
#include "xfade.h"

#define P(w, off) (*(const char **)((char *)(w) + (off)))

#define SBC_SCHEME "ndq://"
#define SBC_DIR SBA_DIR "/audio"
#define SBC_PART SBC_DIR "/song.part" /* one for all: what a cancelled fetch leaves is written over by the next */
#define SBC_SIZE_FILE SET_DIR "/subsonic-cache-size"
#define SBC_DELAY_MS 3000u /* a song starts before others are fetched beside it */
#define SBC_STEM 17 /* 16 hex digits and the NUL */

typedef struct {
    char url[SBA_URL], identity[SBN_IDENTITY], stem[SBC_STEM], ext[SBA_SUFFIX];
} sbc_song_t;

typedef struct {
    m1_run_t run; /* first */
    int n;
    sbc_song_t s[2];
} sbc_job_t;

static struct {
    acache_t ac;
    m1_task_t task;
    m1_cancel_t drop; /* the cache was cleared: a file that arrives later goes too */
    int active, file; /* file: the playing song plays from the card */
    int again; /* this start's lyrics were asked for */
    unsigned cover[2]; /* the playing and the next song (sbc_cover): its key, | 1 when there is no more to do */
    unsigned started, asked; /* asked: the (playing, next) pair the last fetch was for, 0 none */
    volatile unsigned gen;
    void *volatile sink; /* the fetch's transfer, and its token */
    const m1_ctok_t *volatile tok;
} sbc __attribute__((section(".scratch"), aligned(8)));

static void sbc_bump(void) { (void)__sync_add_and_fetch(&sbc.gen, 1u); }

unsigned sbc_gen(void) { return sbc.gen; }

acache_t *sbc_cache(void) {
    if (!sbc.ac.dir) {
        sbc.ac.size_file = SBC_SIZE_FILE;
        sbc.ac.changed = sbc_bump;
        sbc.ac.dir = SBC_DIR;
    }
    return &sbc.ac;
}

int sbc_is_path(const char *path) { return path && sbn_prefix(path, SBC_SCHEME); }

/* By hand: a walk of the queue asks it for every record. */
const char *sbc_path_id(const char *path) {
    unsigned v = 0, i;
    if (!sbc_is_path(path)) return "";
    path += sizeof SBC_SCHEME - 1;
    for (i = 0; i < 8; ++i) {
        char c = path[i];
        if (!c) return "";
        v = v << 4 | (unsigned)(c <= '9' ? c - '0' : c - 'a' + 10);
    }
    return path[8] == '/' && v == sba_account() ? path + 9 : "";
}

int sbc_make_path(char *out, unsigned cap, const char *id) {
    sbc.active = 1;
    return id && id[0] && snprintf(out, cap, SBC_SCHEME "%08x/%s", sba_account(), id) < (int)cap;
}

int sbc_active(void) { return sbc.active; }

static const char *sbc_rec_id(void *rec) { return rec ? sbc_path_id(P(rec, REC_PATH)) : ""; }

/* A cached song's file name without its extension. Of the server and the user too: two servers may use the same ids, and
 * an id may hold what a file name cannot. */
static const char *sbc_stem(const char *id, char out[SBC_STEM]) {
    const char *part[3];
    unsigned h[2] = {FNV_SEED, 0}, i, k;
    out[0] = 0;
    if (!id || !id[0] || !sba_configured()) return out;
    part[0] = sba_url(), part[1] = sba_user(), part[2] = id;
    for (k = 0; k < 2; ++k) {
        if (k) h[1] = ~h[0];
        for (i = 0; i < 3; ++i) h[k] = m1_fnv_bytes(m1_fnv(h[k], part[i]), (const unsigned char *)"\n", 1);
    }
    snprintf(out, SBC_STEM, "%08x%08x", h[0], h[1]);
    return out;
}

/* The song's file type from the queue map, else (no memory for the map) from the record's file name; 0 for one the cache
 * does not take. */
static int sbc_ext(void *rec, char out[SBA_SUFFIX]) {
    sba_track_t t;
    char name[SBA_SUFFIX + 4];
    const char *dot;
    if (sba_rec_row(I(rec, REC_ID), &t) && !strcmp(t.id, sbc_rec_id(rec)))
        snprintf(out, SBA_SUFFIX, "%s", t.suffix);
    else {
        dot = strrchr(cc_str(rec, REC_NAME), '.');
        snprintf(out, SBA_SUFFIX, "%s", dot ? dot + 1 : "");
    }
    snprintf(name, sizeof name, "x.%s", out);
    return out[0] && !strchr(out, '/') && ac_song(name);
}

int sbc_has(const char *id) {
    char stem[SBC_STEM];
    ac_scan(sbc_cache());
    return ac_has(sbc_cache(), sbc_stem(id, stem));
}

int sbc_file(void *rec, char *out, unsigned cap) {
    const char *id = sbc_rec_id(rec);
    char stem[SBC_STEM], ext[SBA_SUFFIX];
    if (sba_dl_path(id, out, cap)) return 1;
    out[0] = 0;
    if (!sbc_stem(id, stem)[0] || !sbc_ext(rec, ext)) return 0;
    snprintf(out, cap, SBC_DIR "/%s.%s", stem, ext);
    if (sbc_has(id)) {
        if (access(out, F_OK) == 0) return 1;
        ac_del(sbc_cache(), stem); /* deleted by hand */
    }
    out[0] = 0;
    return 0;
}

static int sbc_downloaded(const char *id) {
    return sba_dl_state(id, (int *)0, (unsigned *)0, (unsigned *)0) == SBA_DL_DONE;
}

/* Asked again after a page's sba_cancel dropped the request or the queue was full; a failure once more a start. */
static void sbc_lyrics(void *rec) {
    const char *id = sbc_rec_id(rec);
    int st = id[0] ? sba_state(SBA_K_LYRICS, id, (int *)0) : SBA_ST_OK;
    if (st == SBA_ST_NONE || (st == SBA_ST_FAIL && !sbc.again))
        (void)sba_fetch_lyrics(id, cc_str(rec, REC_ARTIST), cc_str(rec, REC_TITLE));
}

static void sbc_cover(int ahead, void *rec) {
    char path[160];
    unsigned key = m1_fnv(FNV_SEED, sbc_rec_id(rec)) & ~1u;
    if (!sbc_rec_id(rec)[0] || sbc.cover[ahead] == (key | 1u)) return;
    sbc.cover[ahead] = key | (sba_rec_cover(rec, path, sizeof path) != 0);
}

static void sbc_keep(int ahead, void *rec) {
    char stem[SBC_STEM];
    ac_keep(sbc_cache(), ahead, sbc_stem(sbc_rec_id(rec), stem));
}

static void sbc_playing(void *rec, int file) {
    sbc.file = file, sbc.again = 0, sbc.asked = 0, sbc.started = (unsigned)time_now_ms();
    if (sbc_rec_id(rec)[0]) sbs_awake();
}

/* The song that starts needs the network first, and no song of ours is in the player. */
void sbc_left(void) {
    if (!sbc.active) return;
    m1_task_cancel_any(&sbc.task);
    sbc_keep(0, (void *)0);
    sbc.file = 0, sbc.asked = 0, sbc.started = (unsigned)time_now_ms();
}

/* Stock reads the path only inside mclStartPlayer. Without a file or a network it gets the path of a file that is not
 * there: hciplayer then reports a missing file, and the queue goes on to a song that is (patch/songops.c). */
static int sbc_start(int (*stock)(void)) {
    void *rec = cc_playing();
    const char *own = rec ? P(rec, REC_PATH) : (const char *)0;
    char where[SBA_URL];
    int file, r;
    sbc_left();
    if (!sbc_is_path(own)) return stock();
    sbc_keep(0, rec);
    file = sbc_file(rec, where, sizeof where);
    if (!file && get_wifisignal() > 0) {
        char url[SBA_URL];
        if (!sba_stream_url(url, sizeof url, sbc_path_id(own))) memcpy(where, url, sizeof where);
    }
    if (!where[0]) snprintf(where, sizeof where, SBC_DIR "/none.mp3");
    sbc_playing(rec, file);
    P(rec, REC_PATH) = where;
    r = stock();
    P(rec, REC_PATH) = own;
    return r;
}

int sbc_start_player(int (*stock)(void)) { return sbc.active && !home_off() ? sbc_start(stock) : stock(); }

int sbc_joinable(void *rec, int playing) {
    const char *id = sbc_rec_id(rec);
    if (!id[0]) return 0;
    return playing ? sbc.file : sbc_downloaded(id) || sbc_has(id);
}

int sbc_local_path(void *rec, char *out, unsigned cap) {
    if (sbc.active) sbc_keep(1, rec);
    return rec && sbc_is_path(P(rec, REC_PATH)) ? sbc_file(rec, out, cap) : -1;
}

void sbc_went_on(void) {
    void *rec = cc_playing();
    if (!sbc.active) return;
    sbc_keep(0, rec);
    sbc_playing(rec, 1);
}

int sbc_clear(void) {
    m1_cancel_bump(&sbc.drop);
    m1_task_cancel_any(&sbc.task);
    sbc.asked = 0;
    return ac_clear(sbc_cache());
}

/* The fetch */
int sbc_xfer(void *sink) {
    const m1_ctok_t *tok = sbc.tok;
    return sink && sink == sbc.sink && tok && m1_ctok_cancelled(tok);
}

/* Worker. No login, queue or list is read here: the job has it all. */
static void sbc_fetch(sbc_job_t *j, const sbc_song_t *s) {
    char final[sizeof SBC_DIR + SBC_STEM + SBA_SUFFIX + 2];
    sbn_sink_t *sink;
    int resumable, ok;
    if (!s->url[0] || ac_has(&sbc.ac, s->stem) || !m1_card_mounted()) return;
    sink = calloc(1, sizeof *sink);
    if (!sink) return;
    snprintf(final, sizeof final, SBC_DIR "/%s.%s", s->stem, s->ext);
    mkdir(CARD_DIR, 0755);
    mkdir(SBA_DIR, 0755);
    mkdir(SBC_DIR, 0755);
    sbn_sink_reset(sink);
    sbc.tok = &j->run.cancel;
    __sync_synchronize();
    sbc.sink = sink;
    ok = sbn_download(s->url, SBC_PART, final, SBC_DIR, s->identity[0] ? s->identity : (const char *)0, sink,
                      &resumable) == 1;
    sbc.sink = (void *)0;
    __sync_synchronize();
    sbc.tok = (const m1_ctok_t *)0;
    sbn_sink_free(sink);
    free(sink);
    if (!ok) return;
    ac_add(&sbc.ac, s->stem);
    __sync_synchronize();
    if (j->run.cancel.parent && *j->run.cancel.parent != j->run.cancel.pmine) { /* cleared meanwhile */
        unlink(final);
        ac_del(&sbc.ac, s->stem);
        return;
    }
    ac_prune(&sbc.ac);
    sbc_bump();
}

static void *sbc_main(void *arg) {
    sbc_job_t *j = (sbc_job_t *)arg;
    while (j) {
        m1_run_t *next;
        int i, committed;
        for (i = 0; i < j->n && !m1_ctok_cancelled(&j->run.cancel); ++i)
            if (!i || !sba_dl_busy()) sbc_fetch(j, &j->s[i]); /* (downloads go before the song that is being heard) */
        next = m1_task_finish_next(&j->run, 0, &committed);
        memset(j, 0, sizeof *j); /* (the login token) */
        free(j);
        j = (sbc_job_t *)next;
    }
    return (void *)0;
}

static int sbc_song(sbc_song_t *s, void *rec) {
    char base[SBA_URL], user[SBA_TEXT], auth[SBA_TEXT];
    const char *id = sbc_rec_id(rec);
    int ok;
    if (!id[0] || sbc_downloaded(id) || sbc_has(id) || !sbc_ext(rec, s->ext) || !sbc_stem(id, s->stem)[0] ||
        sba_net_open(base, sizeof base, user, sizeof user, auth, sizeof auth) != SBA_OK)
        return 0;
    memset(auth, 0, sizeof auth);
    ok = !sba_stream_url(s->url, sizeof s->url, id);
    if (snprintf(s->identity, sizeof s->identity, "%s\n%s\n%s", base, user, id) >= (int)sizeof s->identity)
        s->identity[0] = 0;
    return ok;
}

void sbc_tick(void) {
    void *rec = cc_playing(), *q = *(void **)PLAY_QUEUE, *nxt;
    m1_run_t *dropped = (m1_run_t *)0;
    sbc_job_t *j;
    unsigned key;
    int i;
    if (!sbc.active || !rec || !q || mclGetPlayStatus() != 2) return;
    sbc_lyrics(rec);
    sbc.again = 1;
    sbc_cover(0, rec);
    if ((unsigned)time_now_ms() - sbc.started < SBC_DELAY_MS) return;
    i = xfade_next_index(q, mclGetPlayPos(), mclGetPlayMode());
    nxt = i >= 0 ? deque_at(q, (unsigned)i) : (void *)0;
    if (nxt) sbc_lyrics(nxt), sbc_cover(1, nxt);
    key = m1_fnv(m1_fnv(FNV_SEED, sbc_rec_id(rec)) + 1u, sbc_rec_id(nxt)) | 1u;
    if (key == sbc.asked || sba_guard() != SBA_OK) return;
    sbc.asked = key;
    j = calloc(1, sizeof *j);
    if (!j) return;
    j->n = nxt ? sbc_song(&j->s[0], nxt) : 0;
    /* (the first place is the next song's, filled or not: the worker passes an empty one over) */
    if (sbc_song(&j->s[1], rec)) j->n = 2;
    if (!j->n || m1_task_queue(&sbc.task, &j->run, sbc_main, &sbc.drop, &dropped, (int *)0) == M1_TID_NONE) free(j);
    free(dropped);
}
