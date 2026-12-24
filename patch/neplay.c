/* NetEase Cloud Music playback bridge (patch/neplay.h, docs/modules/netease.md "Playback"): fresh-URL stSongInfo queues, stable REC_ID slots,
 * the 500 ms URL keep-alive, Hook 51's asynchronous start_playqueue and the 30 s scrobble. Only the UI thread calls ne_play_start/step/stop;
 * Hook 51 may run on any thread and only takes the session lock plus read-only queue lookups. */
#include "offsets.inc"
#include "stock.h"
#include "common.h"
#include "home.h"
#include "i18n.h"
#include "necover.h"
#include "neaudio.h"
#include "nestream.h"
#include "streamtap.h"
#include "neapi.h"
#include "nequal.h"
#include "songops.h"
#include "radio.h"
#include "neplay.h"
#include "nelyric.h"

extern int stock_start_playqueue_trampoline(int idx);

#define NE_BASE_STEP 0x100000u
#define NE_BASE_LAST (NE_REC_ID_BASE + 0x7fu * NE_BASE_STEP)
#define NE_TICK_MS 500u
#define NE_REFRESH_MS 1500u
#define NE_HOOK_MS 5000u
#define NE_SCROBBLE_MS 30000u
#define NE_SCROBBLE_GAP_MS 10000u
#define NE_APPLY_MAX 4
#define NE_LIKES_MAX 8
#define NE_REC_FIRST 0x04
#define NE_REC_RESERVED_A 0x1c
#define NE_REC_RESERVED_B 0x20
#define NE_REC_ALBUMARTIST 0x24
#define NE_REC_META 0x28
#define NE_REC_LAST 0x2c

typedef struct {
    unsigned rec_id;
    char song_id[NE_ID], title[NE_TITLE], sub[NE_SUB], album[NE_SUB], art[NE_ART];
    char url[NE_URL_MAX], level[16], type[8], cache_path[NE_AUDIO_PATH];
    unsigned size, expi_sec, resolved_ms, dur;
    int live_idx;
    unsigned char liked, has_url, dirty, queued, local, cached, need_url, url_done, cache_tried;
} ne_slot_t;

typedef struct {
    int active, start_idx, shuffle, mode, wait_cache, cache_requested;
    unsigned gen, req_gen, await_gen, next_batch, n_candidates;
    ne_slot_t *slots;
    void *snap_q;
    int snap_pos, snap_status;
    unsigned snap_rec;
    unsigned batch_idx[NE_BATCH];
    int batch_n;
} ne_prep_t;

typedef struct {
    unsigned rec_id, resolved_ms;
    unsigned char remove;
    ne_url_t u;
} ne_pending_t;

static struct {
    unsigned mu[8];
    int active;
    unsigned gen, base, next_base, serial;
    int nslots;
    ne_slot_t *slots;
    int seen;
    ne_prep_t prep;
    unsigned req_seq;
    unsigned last_refresh, backoff;
    unsigned refresh_await, refresh_req_gen, refresh_req_n;
    unsigned refresh_req_rec[NE_BATCH];
    ne_pending_t *pending;
    int npending, next_pending;
    unsigned hook_gen, hook_rec, hook_deadline;
    int hook_wait, hook_cache;
    unsigned start_rec, start_deadline;
    int start_wait;
    unsigned cache_rec;
    unsigned stream_watch[4];
    int nstream_watch;
    unsigned timer;
    int auth_stopped;
    unsigned play_rec, play_ms, last_now, last_scrobble;
    int reported;
    struct {
        unsigned gen, rec_id;
        char song_id[NE_ID];
        unsigned char old, browse;
    } likes[NE_LIKES_MAX];
    int nlikes;
    struct {
        char song_id[NE_ID];
        unsigned char liked;
    } browse[NE_LIKES_MAX];
    int nbrowse;
    struct {
        unsigned gen;
        char song_id[NE_ID];
        unsigned char old;
    } blikes[NE_LIKES_MAX];
    int nblikes;
    unsigned auth_gen_seen;
} ne __attribute__((section(".scratch")));

static char ne_cover_now[128] __attribute__((section(".scratch")));

static void ne_play_step_inner(unsigned now_ms);
static int ne_timer_cb(const void *unused);

static void nl_copy(char *d, unsigned cap, const char *s, unsigned n) {
    if (!cap) return;
    if (!s) n = 0;
    if (n >= cap) n = cap - 1;
    if (n) memcpy(d, s, n);
    d[n] = 0;
}

static unsigned n_len(const char *s) {
    unsigned n = 0;
    while (s && s[n]) ++n;
    return n;
}

static void ne_lock(void) { pthread_mutex_lock(ne.mu); }
static void ne_unlock(void) { pthread_mutex_unlock(ne.mu); }
static void toast_key(const char *key) { pod_toast(TR(key)); }

/* Browse like state belongs to the signed-in account: clear it and abandon its pending likes when auth_gen changes. */
static void ne_browse_sync(void) {
    unsigned g = ne_auth_gen();
    ne_lock();
    if (!ne.auth_gen_seen)
        ne.auth_gen_seen = g;
    else if (ne.auth_gen_seen != g) {
        ne.auth_gen_seen = g;
        memset(ne.browse, 0, sizeof ne.browse);
        ne.nbrowse = 0;
        memset(ne.blikes, 0, sizeof ne.blikes);
        ne.nblikes = 0;
    }
    ne_unlock();
}

static int ne_radio_active(void) { return rd_running() || (rd_owns_bar() && rd_state() != RD_IDLE); }

static const char *err_key(int code, int prep) {
    if (code == NE_NOWIFI) return "No Wi-Fi";
    if (code == NE_NOCLOCK) return "Set the date first";
    if (code == NE_NOCERT) return "Certificates missing";
    if (code == NE_AUTH) return "Could not sign in";
    return prep ? "Could not prepare stream queue" : "Try Again";
}

static unsigned unsigned_at(void *rec, unsigned off) {
    unsigned v = 0;
    if (rec) memcpy(&v, (char *)rec + off, sizeof v);
    return v;
}

static const char *rec_str(void *rec, unsigned off) {
    return rec ? *(const char **)((char *)rec + off) : (const char *)0;
}

static unsigned ne_next_backoff(unsigned b) { return !b ? 3000u : b < 8000u ? 8000u : b < 20000u ? 20000u : 60000u; }

static int slot_url_fresh_locked(const ne_slot_t *s, unsigned now) {
    unsigned age, lim;
    if (!s || !s->has_url || !s->url[0]) return 0;
    lim = s->expi_sec ? s->expi_sec * 500u : 600000u;
    if (!s->expi_sec || lim > NE_URL_AGE_MAX) lim = NE_URL_AGE_MAX;
    age = now - s->resolved_ms;
    return age < lim;
}

static int slot_url_missing_locked(const ne_slot_t *s, unsigned now) {
    if (!s) return 0;
    if (s->local && s->cache_path[0] && access(s->cache_path, F_OK) == 0) return 0;
    return !slot_url_fresh_locked(s, now);
}

static int slot_fresh_locked(const ne_slot_t *s, unsigned now) {
    if (!s) return 0;
    if (s->local && s->cache_path[0] && access(s->cache_path, F_OK) == 0) return 1;
    return slot_url_fresh_locked(s, now);
}

static ne_slot_t *slot_of(unsigned rec_id) {
    if (!ne.active || !ne.slots || rec_id < ne.base || rec_id - ne.base >= (unsigned)ne.nslots) return (ne_slot_t *)0;
    ne_slot_t *s = &ne.slots[rec_id - ne.base];
    return s->rec_id == rec_id ? s : (ne_slot_t *)0;
}

static int rec_ours_locked(void *rec) { return rec && slot_of(unsigned_at(rec, REC_ID)) != (ne_slot_t *)0; }

int ne_rec_ours(void *rec) {
    if (!rec || !ne.active || home_off()) return 0;
    ne_lock();
    int r = rec_ours_locked(rec);
    ne_unlock();
    return r;
}

int ne_playing_ours(void) {
    if (home_off()) return 0;
    ne_lock();
    int r = 0;
    void *q = *(void **)PLAY_QUEUE;
    int pos = mclGetPlayPos();
    if (ne.active && q && pos >= 0 && (unsigned)pos < deque_size(q)) r = rec_ours_locked(deque_at(q, (unsigned)pos));
    ne_unlock();
    return r;
}

unsigned ne_play_gen(void) {
    ne_lock();
    unsigned g = ne.gen;
    ne_unlock();
    return g;
}

static unsigned ne_next_base_locked(void) {
    unsigned b = ne.next_base ? ne.next_base : NE_REC_ID_BASE;
    ne.next_base = b >= NE_BASE_LAST ? NE_REC_ID_BASE : b + NE_BASE_STEP;
    return b;
}

static void clear_session_locked(void) {
    if (ne.slots) free(ne.slots);
    ne.slots = (ne_slot_t *)0;
    ne.nslots = 0;
    ne.active = 0;
    ne.seen = 0;
    if (ne.pending) free(ne.pending);
    ne.pending = (ne_pending_t *)0;
    ne.npending = ne.next_pending = 0;
    ne.refresh_await = 0;
    ne.refresh_req_n = 0;
    ne.refresh_req_gen = 0;
    ne.hook_wait = 0;
    ne.hook_cache = 0;
    ne.hook_rec = 0;
    ne.hook_deadline = 0;
    ne.start_wait = 0;
    ne.start_rec = 0;
    ne.start_deadline = 0;
    ne.cache_rec = 0;
    ne.nstream_watch = 0;
    ne.auth_stopped = 0;
    ne.backoff = 0;
    ne.last_refresh = 0;
    ne.play_rec = ne.play_ms = ne.last_now = ne.last_scrobble = 0;
    ne.reported = 0;
    ne.nlikes = 0;
}

static void prep_clear_locked(void) {
    if (ne.prep.slots) free(ne.prep.slots);
    memset(&ne.prep, 0, sizeof ne.prep);
}

static void prep_maybe_finish(unsigned now);

static void ne_timer_update(void) {
    int need;
    ne_lock();
    need = (ne.prep.active || ne.active) && !home_off();
    ne_unlock();
    if (need && !ne.timer)
        ne.timer = timer_add(ne_timer_cb, (void *)0, NE_TICK_MS);
    else if (!need)
        m1_timer_stop(&ne.timer);
}

static int ne_timer_cb(const void *unused) {
    (void)unused;
    ne_lock();
    ne.timer = 0;
    ne_unlock();
    ne_play_step((unsigned)time_now_ms());
    return RET_OK;
}

static unsigned rec_id_at(void *q, int pos) {
    if (!q || pos < 0) return 0;
    unsigned n = deque_size(q);
    if ((unsigned)pos >= n) return 0;
    void *r = deque_at(q, (unsigned)pos);
    return r ? unsigned_at(r, REC_ID) : 0;
}

static int prep_stolen(const ne_prep_t *p) {
    if (home_off() || ne_radio_active()) return 1;
    void *q = *(void **)PLAY_QUEUE;
    int pos = mclGetPlayPos(), st = mclGetPlayStatus();
    unsigned rec = rec_id_at(q, pos);
    if (q == p->snap_q && pos == p->snap_pos && st == p->snap_status && rec == p->snap_rec) return 0;
    ne_lock();
    int ours = rec && slot_of(rec) != (ne_slot_t *)0;
    ne_unlock();
    return !ours;
}

static void prep_fail(const char *key) {
    int had;
    ne_lock();
    had = ne.prep.active;
    prep_clear_locked();
    ne_unlock();
    if (had && key) toast_key(key);
}

static void prep_build_name(char *out, unsigned cap, const ne_slot_t *s) {
    unsigned n = 0, i, en = 0;
    char ext[8];
    const char *t;
    for (i = 0; s->title[i] && n + 9 < cap; ++i) {
        unsigned char c = (unsigned char)s->title[i];
        if (c < 0x20 || c == '/' || c == '\\' || c == ':' || c == '*' || c == '?' || c == '"' || c == '<' || c == '>' ||
            c == '|')
            c = '_';
        out[n++] = (char)c;
    }
    if (!n)
        for (i = 0; s->song_id[i] && n + 9 < cap; ++i) {
            unsigned char c = (unsigned char)s->song_id[i];
            if (c < 0x20 || c == '/' || c == '\\' || c == ':' || c == '*' || c == '?' || c == '"' || c == '<' ||
                c == '>' || c == '|')
                c = '_';
            out[n++] = (char)c;
        }
    if (!n) out[n++] = 'n';
    t = s->type[0] ? s->type : "mp3";
    for (i = 0; t[i] && en < sizeof ext - 1; ++i) {
        unsigned char c = (unsigned char)t[i];
        if ((c >= 'a' && c <= 'z') || (c >= '0' && c <= '9'))
            ext[en++] = (char)c;
        else if (c >= 'A' && c <= 'Z')
            ext[en++] = (char)(c + 32);
        else
            break;
    }
    if (!en) ext[en++] = 'm', ext[en++] = 'p', ext[en++] = '3';
    out[n++] = '.';
    for (i = 0; i < en && n + 1 < cap; ++i) out[n++] = ext[i];
    out[n] = 0;
}

static int slot_playable(const ne_slot_t *s) {
    return s && s->has_url && (s->local ? s->cache_path[0] != 0 : s->url[0] != 0);
}

static void prep_finish(unsigned now) {
    ne_prep_t *p = &ne.prep;
    if (!p->active || !p->slots) return;
    if (prep_stolen(p)) {
        prep_clear_locked();
        return;
    }
    unsigned kept = 0;
    int target = -1, first = -1;
    for (unsigned i = 0; i < p->n_candidates; ++i) {
        ne_slot_t *s = &p->slots[i];
        if (s->song_id[0] && slot_playable(s)) {
            if (first < 0) first = (int)kept;
            if ((int)i == p->start_idx) target = (int)kept;
            kept++;
        }
    }
    if (!kept) {
        prep_fail("Could not prepare stream queue");
        return;
    }
    if (target < 0) target = first;
    ne_slot_t *active = (ne_slot_t *)calloc(kept, sizeof *active);
    void *queue = _create_deque("stSongInfo");
    if (!active || !queue) {
        if (active) free(active);
        if (queue) deque_destroy(queue);
        prep_fail("Not enough memory");
        return;
    }
    deque_init(queue);
    unsigned base;
    ne_lock();
    base = ne_next_base_locked();
    ne_unlock();
    unsigned out = 0;
    for (unsigned i = 0; i < p->n_candidates && out < kept; ++i) {
        ne_slot_t *s = &p->slots[i];
        if (!s->song_id[0] || !slot_playable(s)) continue;
        char rec[REC_SIZE], name[NE_TITLE + 16];
        memset(rec, 0, sizeof rec);
        prep_build_name(name, sizeof name, s);
        *(int *)(rec + REC_ID) = (int)(base + out);
        *(char **)(rec + NE_REC_FIRST) = (char *)"";
        *(char **)(rec + REC_NAME) = name;
        *(char **)(rec + REC_PATH) = s->local ? s->cache_path : s->url;
        *(char **)(rec + REC_TITLE) = s->title[0] ? s->title : s->song_id;
        *(char **)(rec + REC_ALBUM) = s->album;
        *(char **)(rec + REC_ARTIST) = s->sub;
        *(char **)(rec + NE_REC_RESERVED_A) = (char *)"";
        *(char **)(rec + NE_REC_RESERVED_B) = (char *)"";
        *(char **)(rec + NE_REC_ALBUMARTIST) = s->sub;
        *(char **)(rec + NE_REC_META) = (char *)"";
        *(char **)(rec + NE_REC_LAST) = (char *)"";
        *(int *)(rec + REC_TYPE) = 8;
        *(int *)(rec + REC_CLASS) = 0;
        *(int *)(rec + REC_YEAR) = 0;
        *(int *)(rec + REC_TRACK) = 0;
        *(int *)(rec + REC_DISC) = 0;
        *(int *)(rec + REC_TIME_CREATE) = 0;
        *(int *)(rec + REC_INITIAL) = 0;
        unsigned before = deque_size(queue);
        _deque_push_back(queue, rec);
        if (deque_size(queue) <= before) {
            free(active);
            deque_destroy(queue);
            prep_fail("Not enough memory");
            return;
        }
        active[out] = *s;
        active[out].rec_id = base + out;
        active[out].resolved_ms = now;
        active[out].live_idx = -1;
        active[out].liked = 0;
        active[out].dirty = 0;
        active[out].queued = 0;
        active[out].has_url = 1;
        out++;
    }
    if (out < kept) {
        free(active);
        deque_destroy(queue);
        prep_fail("Not enough memory");
        return;
    }
    unsigned gen = p->gen;
    int stream_enable = 0;
    if (p->mode == NE_CACHE_BACKGROUND) {
        for (unsigned i = 0; i < out; ++i)
            if (!active[i].local && active[i].has_url && active[i].url[0]) {
                stream_enable = 1;
                break;
            }
    }
    if (p->shuffle)
        pod_set_mode_for_queue(MODE_SHUFFLE);
    else
        pod_set_in_order_for_queue();
    *(int *)G_CLASS_TYPE = CLASS_ALL_SONGS;
    ne_lock();
    if (ne.slots) free(ne.slots);
    ne.slots = active;
    ne.nslots = (int)out;
    ne.base = base;
    ne.gen = gen;
    ne.active = 1;
    ne.seen = 0;
    ne.serial++;
    if (ne.pending) free(ne.pending);
    ne.pending = (ne_pending_t *)0;
    ne.npending = ne.next_pending = 0;
    ne.refresh_await = 0;
    ne.refresh_req_n = 0;
    ne.refresh_req_gen = 0;
    ne.hook_wait = 0;
    ne.hook_cache = 0;
    ne.hook_rec = 0;
    ne.hook_deadline = 0;
    ne.start_wait = 0;
    ne.start_rec = 0;
    ne.start_deadline = 0;
    ne.cache_rec = 0;
    ne.nstream_watch = 0;
    ne.auth_stopped = 0;
    ne.backoff = 0;
    ne.last_refresh = now;
    ne.play_rec = ne.play_ms = ne.last_scrobble = 0;
    ne.last_now = now;
    ne.reported = 0;
    ne.nlikes = 0;
    prep_clear_locked();
    ne_unlock();
    if (stream_enable) ne_stream_enable();
    pod_start_player(queue, target, CLASS_ALL_SONGS);
    deque_destroy(queue);
}

static void issue_prep_batch(void) {
    ne_prep_t *p = &ne.prep;
    if (!p->active || !p->slots) return;
    const char *ids[NE_BATCH];
    unsigned cnt = 0;
    for (unsigned i = 0; i < p->n_candidates && cnt < NE_BATCH; ++i) {
        ne_slot_t *s = &p->slots[i];
        if (!s->song_id[0] || !s->need_url || s->url_done) continue;
        p->batch_idx[cnt++] = i;
        ids[cnt - 1] = s->song_id;
    }
    p->batch_n = (int)cnt;
    if (!cnt) {
        prep_maybe_finish((unsigned)time_now_ms());
        return;
    }
    unsigned gen;
    ne_lock();
    gen = ++ne.req_seq;
    ne_unlock();
    int r = ne_api_urls(ids, (int)cnt, ne_quality_get(), gen);
    if (r != NE_OK) {
        prep_fail(err_key(r, 1));
        return;
    }
    p->await_gen = gen;
}

static int ne_play_start_inner(const ne_row_t *rows, int n, int start, int shuffle, int force_cache) {
    if (!rows || n <= 0) return -1;
    ne_browse_sync();
    if (home_off()) return -1;
    if (!m1_card_mounted()) {
        toast_key("msg_nottf");
        return -1;
    }
    if (start < 0) start = 0;
    if (start >= n) start = n - 1;
    int mode = ne_cache_mode();
    void *snap_q = *(void **)PLAY_QUEUE;
    int snap_pos = mclGetPlayPos(), snap_st = mclGetPlayStatus();
    unsigned snap_rec = rec_id_at(snap_q, snap_pos);
    unsigned count = n > NE_QUEUE_MAX ? NE_QUEUE_MAX : (unsigned)n;
    ne_slot_t *slots = (ne_slot_t *)calloc(count, sizeof *slots);
    if (!slots) return -1;
    unsigned need_url = 0;
    for (unsigned k = 0; k < count; ++k) {
        int ri = (start + (int)k) % n;
        ne_slot_t *s = &slots[k];
        const char *title = rows[ri].title[0] ? rows[ri].title : rows[ri].id;
        nl_copy(s->song_id, sizeof s->song_id, rows[ri].id, n_len(rows[ri].id));
        nl_copy(s->title, sizeof s->title, title, n_len(title));
        nl_copy(s->sub, sizeof s->sub, rows[ri].sub, n_len(rows[ri].sub));
        nl_copy(s->album, sizeof s->album, rows[ri].album, n_len(rows[ri].album));
        nl_copy(s->art, sizeof s->art, rows[ri].art, n_len(rows[ri].art));
        s->dur = rows[ri].duration_ms;
        ne_cache_ent_t ent;
        int use_cache = force_cache || mode != NE_CACHE_OFF;
        if (use_cache && ne_cache_lookup(s->song_id, &ent)) {
            s->local = 1;
            s->cached = 1;
            s->has_url = 1;
            s->need_url = 0;
            nl_copy(s->art, sizeof s->art, ent.art, n_len(ent.art));
            nl_copy(s->cache_path, sizeof s->cache_path, ent.path, n_len(ent.path));
            nl_copy(s->level, sizeof s->level, ent.level, n_len(ent.level));
            nl_copy(s->type, sizeof s->type, ent.type, n_len(ent.type));
            s->size = ent.size;
            if (ent.duration_ms) s->dur = ent.duration_ms;
            if (!s->title[0]) nl_copy(s->title, sizeof s->title, ent.title, n_len(ent.title));
        } else if (force_cache) {
            s->has_url = 0;
            s->need_url = 0;
        } else if (mode == NE_CACHE_BEFORE) {
            s->local = 1;
            s->cached = 0;
            s->need_url = 1;
            need_url++;
        } else {
            s->need_url = 1;
            need_url++;
        }
    }
    int target_ready = force_cache ? slots[0].local && slots[0].cached : slots[0].local ? slots[0].cached : 0;
    if (need_url && get_wifisignal() <= 0 && !target_ready) {
        free(slots);
        toast_key("Connect to Wi-Fi first");
        return -1;
    }
    if (need_url && get_wifisignal() <= 0) {
        /* Cached rows can still play offline; drop the rows that need a URL. */
        for (unsigned k = 0; k < count; ++k)
            if (slots[k].need_url) slots[k].need_url = 0, slots[k].has_url = 0;
        need_url = 0;
    }
    ne_cache_cancel();
    ne_lock();
    if (ne.prep.active) prep_clear_locked();
    ne.hook_wait = 0;
    ne.hook_cache = 0;
    ne.hook_deadline = 0;
    ne.start_wait = 0;
    ne.start_rec = 0;
    ne.start_deadline = 0;
    ne.cache_rec = 0;
    memset(&ne.prep, 0, sizeof ne.prep);
    ne.prep.active = 1;
    ne.prep.slots = slots;
    ne.prep.n_candidates = count;
    ne.prep.start_idx = 0;
    ne.prep.shuffle = shuffle ? 1 : 0;
    ne.prep.mode = mode;
    ne.prep.gen = ++ne.gen;
    unsigned pgen = ne.prep.gen;
    ne.prep.req_gen = ne.prep.gen;
    ne.prep.snap_q = snap_q;
    ne.prep.snap_pos = snap_pos;
    ne.prep.snap_status = snap_st;
    ne.prep.snap_rec = snap_rec;
    ne_unlock();
    issue_prep_batch();
    ne_lock();
    int ok = ne.prep.active ? (ne.prep.await_gen != 0 || ne.prep.wait_cache || ne.prep.cache_requested)
                            : (ne.active && ne.gen == pgen);
    ne_unlock();
    ne_timer_update();
    return ok ? 0 : -1;
}

int ne_play_start(const ne_row_t *rows, int n, int start, int shuffle) {
    return ne_play_start_inner(rows, n, start, shuffle, 0);
}

int ne_play_start_cached(const ne_row_t *rows, int n, int start, int shuffle) {
    return ne_play_start_inner(rows, n, start, shuffle, 1);
}

void ne_play_stop(void) {
    ne_cache_cancel();
    ne_lock();
    if (ne.prep.active) prep_clear_locked();
    clear_session_locked();
    ne.gen++;
    ne_unlock();
    ne_timer_update();
}

static ne_slot_t *prep_target_slot(void) {
    ne_prep_t *p = &ne.prep;
    if (!p->active || !p->slots) return (ne_slot_t *)0;
    ne_slot_t *first = (ne_slot_t *)0;
    for (unsigned i = 0; i < p->n_candidates; ++i)
        if (p->slots[i].song_id[0] && slot_playable(&p->slots[i])) {
            if (!first) first = &p->slots[i];
            if ((int)i == p->start_idx) return &p->slots[i];
        }
    return first;
}

static void prep_maybe_finish(unsigned now) {
    ne_prep_t *p = &ne.prep;
    if (!p->active || !p->slots) return;
    ne_slot_t *target = prep_target_slot();
    if (!target) {
        prep_finish(now);
        return;
    }
    if (p->mode == NE_CACHE_BEFORE && target->local && !ne_cache_lookup(target->song_id, (ne_cache_ent_t *)0)) {
        if (!p->cache_requested) {
            ne_cache_ent_t meta;
            memset(&meta, 0, sizeof meta);
            memcpy(meta.song_id, target->song_id, sizeof meta.song_id);
            memcpy(meta.title, target->title, sizeof meta.title);
            memcpy(meta.sub, target->sub, sizeof meta.sub);
            memcpy(meta.album, target->album, sizeof meta.album);
            memcpy(meta.art, target->art, sizeof meta.art);
            memcpy(meta.level, target->level, sizeof meta.level);
            meta.duration_ms = target->dur;
            target->cache_path[0] = 0;
            ne_cache_path_for(target->song_id, target->type, target->cache_path, sizeof target->cache_path);
            if (ne_cache_request(&meta, target->url, target->type, target->size, 1)) {
                p->wait_cache = 1;
                p->cache_requested = 1;
                toast_key("Downloading…");
            } else {
                prep_fail("Try Again");
            }
        }
        return;
    }
    prep_finish(now);
}

static void process_urls_result(ne_result_t *r, unsigned now) {
    if (ne.prep.active && r->gen == ne.prep.await_gen) {
        ne_prep_t *p = &ne.prep;
        if (r->code != NE_OK) {
            prep_fail(err_key(r->code, 1));
            return;
        }
        if (r->nurls <= 0 || p->batch_n <= 0) {
            prep_fail("Could not prepare stream queue");
            return;
        }
        for (int i = 0; i < p->batch_n; ++i) {
            unsigned idx = p->batch_idx[i];
            if (idx >= p->n_candidates || !p->slots) break;
            ne_slot_t *s = &p->slots[idx];
            s->url_done = 1;
            if (i < r->nurls) {
                ne_url_t *u = &r->urls[i];
                nl_copy(s->url, sizeof s->url, u->url, n_len(u->url));
                nl_copy(s->level, sizeof s->level, u->level, n_len(u->level));
                nl_copy(s->type, sizeof s->type, u->type, n_len(u->type));
                s->size = u->size;
                s->expi_sec = u->expi_sec ? u->expi_sec : 1200;
                s->has_url = (unsigned char)(u->valid && !u->trial && u->url[0] && s->song_id[0] ? 1 : 0);
                if (s->has_url && p->mode == NE_CACHE_BEFORE) {
                    s->local = 1;
                    ne_cache_path_for(s->song_id, s->type, s->cache_path, sizeof s->cache_path);
                }
            }
        }
        int more = 0;
        for (unsigned i = 0; i < p->n_candidates; ++i)
            if (p->slots[i].song_id[0] && p->slots[i].need_url && !p->slots[i].url_done) more = 1;
        if (more)
            issue_prep_batch();
        else
            prep_maybe_finish(now);
        return;
    }
    unsigned reqn = 0, reqgen = 0, req[NE_BATCH];
    int matched = 0;
    ne_lock();
    if (ne.refresh_await && r->gen == ne.refresh_await) {
        reqn = ne.refresh_req_n;
        reqgen = ne.refresh_req_gen;
        if (reqn > NE_BATCH) reqn = NE_BATCH;
        memcpy(req, ne.refresh_req_rec, reqn * sizeof req[0]);
        ne.refresh_await = 0;
        ne.refresh_req_n = 0;
        ne.refresh_req_gen = 0;
        for (unsigned i = 0; i < reqn; ++i) {
            ne_slot_t *s = slot_of(req[i]);
            if (s) s->queued = 0;
        }
        matched = 1;
        if (r->code == NE_AUTH) {
            ne.auth_stopped = 1;
            ne.backoff = ne_next_backoff(ne.backoff);
            ne.last_refresh = now;
        } else if (r->code != NE_OK) {
            ne.backoff = ne_next_backoff(ne.backoff);
            ne.last_refresh = now;
        } else
            ne.backoff = 0;
    }
    ne_unlock();
    if (!matched) return;
    if (r->code == NE_AUTH) {
        toast_key("Could not sign in");
        return;
    }
    if (r->code != NE_OK) return;
    if (!ne.active || reqgen != ne.gen || !ne.slots) return;
    ne_pending_t *np = (ne_pending_t *)calloc(NE_BATCH, sizeof *np);
    if (!np) return;
    int npn = 0;
    unsigned pair = (unsigned)r->nurls < reqn ? (unsigned)r->nurls : reqn;
    for (unsigned i = 0; i < reqn; ++i) {
        ne_pending_t *pe = &np[npn++];
        pe->rec_id = req[i];
        pe->resolved_ms = now;
        if (i < pair) {
            ne_url_t *u = &r->urls[i];
            if (u->valid && !u->trial && u->url[0]) {
                pe->remove = 0;
                pe->u = *u;
            } else
                pe->remove = 1;
        } else
            pe->remove = 1;
    }
    ne_lock();
    if (ne.active && ne.gen == reqgen && ne.slots) {
        if (ne.pending) free(ne.pending);
        ne.pending = np;
        ne.npending = npn;
        ne.next_pending = 0;
        np = (ne_pending_t *)0;
    }
    ne_unlock();
    if (np) free(np);
}

static void process_like_result(ne_result_t *r) {
    int fail = r->code != NE_OK, found = 0;
    ne_lock();
    for (int i = 0; i < ne.nlikes; ++i)
        if (ne.likes[i].gen == r->gen) {
            if (fail) {
                ne_slot_t *s = slot_of(ne.likes[i].rec_id);
                if (s) s->liked = ne.likes[i].old;
            }
            for (int k = i + 1; k < ne.nlikes; ++k) ne.likes[k - 1] = ne.likes[k];
            ne.nlikes--;
            found = 1;
            break;
        }
    if (!found)
        for (int i = 0; i < ne.nblikes; ++i)
            if (ne.blikes[i].gen == r->gen) {
                if (fail) {
                    for (int b = 0; b < ne.nbrowse; ++b)
                        if (!strcmp(ne.browse[b].song_id, ne.blikes[i].song_id)) {
                            ne.browse[b].liked = ne.blikes[i].old;
                            break;
                        }
                }
                for (int k = i + 1; k < ne.nblikes; ++k) ne.blikes[k - 1] = ne.blikes[k];
                ne.nblikes--;
                found = 1;
                break;
            }
    ne_unlock();
    if (fail && found) toast_key("Try Again");
}

static void apply_pending(void) {
    for (int done = 0; done < NE_APPLY_MAX; ++done) {
        ne_pending_t pe;
        int have = 0;
        ne_lock();
        if (ne.active && ne.slots && ne.pending && ne.next_pending < ne.npending) {
            if (ne.hook_wait) {
                for (int k = ne.next_pending; k < ne.npending; ++k)
                    if (ne.pending[k].rec_id == ne.hook_rec) {
                        if (k != ne.next_pending) {
                            ne_pending_t t = ne.pending[k];
                            ne.pending[k] = ne.pending[ne.next_pending];
                            ne.pending[ne.next_pending] = t;
                        }
                        break;
                    }
            }
            pe = ne.pending[ne.next_pending++];
            have = 1;
            if (ne.next_pending >= ne.npending) {
                free(ne.pending);
                ne.pending = (ne_pending_t *)0;
                ne.npending = ne.next_pending = 0;
            }
        }
        ne_unlock();
        if (!have) break;
        if (pe.remove) {
            int rr = pod_queue_remove_netease((int)pe.rec_id);
            ne_lock();
            ne_slot_t *s = slot_of(pe.rec_id);
            if (s) {
                s->queued = 0;
                if (rr == 0) {
                    s->has_url = 0;
                    s->dirty = 0;
                    s->live_idx = -1;
                }
            }
            ne_unlock();
        } else {
            int rr = pod_queue_replace_path((int)pe.rec_id, pe.u.url);
            ne_lock();
            ne_slot_t *s = slot_of(pe.rec_id);
            if (s) {
                s->queued = 0;
                if (rr == 0) {
                    nl_copy(s->url, sizeof s->url, pe.u.url, n_len(pe.u.url));
                    nl_copy(s->level, sizeof s->level, pe.u.level, n_len(pe.u.level));
                    nl_copy(s->type, sizeof s->type, pe.u.type, n_len(pe.u.type));
                    s->size = pe.u.size;
                    s->expi_sec = pe.u.expi_sec ? pe.u.expi_sec : 1200;
                    s->resolved_ms = pe.resolved_ms;
                    s->dirty = 0;
                    s->has_url = 1;
                    if (s->local && !s->cached && s->type[0])
                        ne_cache_path_for(s->song_id, s->type, s->cache_path, sizeof s->cache_path);
                } else
                    s->dirty = 1;
            }
            ne_unlock();
        }
    }
}

static int find_rec_idx_locked(unsigned rec_id) {
    void *q = *(void **)PLAY_QUEUE;
    if (!q) return -1;
    unsigned n = deque_size(q);
    if (n > 1000) n = 1000;
    for (unsigned i = 0; i < n; ++i) {
        void *rec = deque_at(q, i);
        if (unsigned_at(rec, REC_ID) == rec_id) return (int)i;
    }
    return -1;
}

static void refresh_issue(unsigned now) {
    unsigned cand[NE_BATCH], recs[NE_BATCH];
    char idbuf[NE_BATCH][NE_ID];
    const char *ids[NE_BATCH];
    unsigned ncand = 0, nreq = 0, gen = 0;
    ne_lock();
    if (!ne.active || !ne.slots || ne.auth_stopped || ne.refresh_await ||
        (ne.pending && ne.next_pending < ne.npending)) {
        ne_unlock();
        return;
    }
    unsigned wait = ne.backoff ? ne.backoff : NE_REFRESH_MS;
    if (ne.last_refresh && (now - ne.last_refresh) < wait) {
        ne_unlock();
        return;
    }
    void *q = *(void **)PLAY_QUEUE;
    int pos = mclGetPlayPos();
    if (!q || pos < 0) {
        ne_unlock();
        return;
    }
    unsigned n = deque_size(q);
    if (n > 1000) n = 1000;
    if (ne.hook_wait) {
        ne_slot_t *hs = slot_of(ne.hook_rec);
        if (hs && slot_url_missing_locked(hs, now)) cand[ncand++] = hs->rec_id;
    }
    if (ne.start_wait && ncand < NE_BATCH) {
        ne_slot_t *ss = slot_of(ne.start_rec);
        if (ss && slot_url_missing_locked(ss, now)) {
            int dup = 0;
            for (unsigned k = 0; k < ncand; ++k)
                if (cand[k] == ss->rec_id) dup = 1;
            if (!dup) cand[ncand++] = ss->rec_id;
        }
    }
    for (unsigned i = (unsigned)pos + 1; i < n && ncand < NE_BATCH; ++i) {
        void *rec = deque_at(q, i);
        if (!rec) continue;
        unsigned id = unsigned_at(rec, REC_ID);
        ne_slot_t *s = slot_of(id);
        if (!s) continue;
        int dup = 0;
        for (unsigned k = 0; k < ncand; ++k)
            if (cand[k] == id) {
                dup = 1;
                break;
            }
        if (dup || slot_fresh_locked(s, now)) continue;
        s->queued = 1;
        cand[ncand++] = id;
    }
    for (unsigned i = 0; i < ncand; ++i) {
        ne_slot_t *s = slot_of(cand[i]);
        if (!s) continue;
        nl_copy(idbuf[nreq], NE_ID, s->song_id, n_len(s->song_id));
        ids[nreq] = idbuf[nreq];
        recs[nreq] = cand[i];
        s->queued = 1;
        nreq++;
    }
    if (!nreq) {
        ne_unlock();
        return;
    }
    gen = ++ne.req_seq;
    ne.refresh_req_gen = ne.gen;
    ne.refresh_req_n = nreq;
    for (unsigned i = 0; i < nreq; ++i) ne.refresh_req_rec[i] = recs[i];
    ne_unlock();
    int r = ne_api_urls(ids, (int)nreq, ne_quality_get(), gen);
    ne_lock();
    if (r == NE_OK) {
        ne.refresh_await = gen;
        ne.last_refresh = now;
    } else {
        for (unsigned i = 0; i < nreq; ++i) {
            ne_slot_t *s = slot_of(recs[i]);
            if (s) s->queued = 0;
        }
        ne.backoff = ne_next_backoff(ne.backoff);
        ne.last_refresh = now;
    }
    ne_unlock();
}

static void scrobble_tick(unsigned now, char *out_song, unsigned *out_gen) {
    *out_gen = 0;
    out_song[0] = 0;
    ne_lock();
    if (ne.active && ne.slots) {
        void *q = *(void **)PLAY_QUEUE;
        int pos = mclGetPlayPos(), playing = mclGetPlayStatus() == 2;
        unsigned cur = 0;
        if (q && pos >= 0 && (unsigned)pos < deque_size(q)) {
            unsigned id = unsigned_at(deque_at(q, (unsigned)pos), REC_ID);
            if (slot_of(id)) cur = id;
        }
        if (!playing || !cur) {
            ne.play_rec = 0;
            ne.play_ms = 0;
            ne.reported = 0;
            ne.last_now = now;
        } else if (cur != ne.play_rec) {
            ne.play_rec = cur;
            ne.play_ms = 0;
            ne.reported = 0;
            ne.last_now = now;
        } else {
            ne.play_ms += now - ne.last_now;
            ne.last_now = now;
            if (ne.play_ms >= NE_SCROBBLE_MS && !ne.reported &&
                (!ne.last_scrobble || (now - ne.last_scrobble) >= NE_SCROBBLE_GAP_MS)) {
                ne_slot_t *s = slot_of(cur);
                if (s) {
                    nl_copy(out_song, NE_ID, s->song_id, n_len(s->song_id));
                    *out_gen = ++ne.req_seq;
                    ne.reported = 1;
                    ne.last_scrobble = now;
                }
            }
        }
    }
    ne_unlock();
}

int ne_rec_cover(void *rec, char *path, unsigned cap) {
    ne_lock();
    unsigned id = rec ? unsigned_at(rec, REC_ID) : 0;
    ne_slot_t *s = slot_of(id);
    char art[NE_ART];
    int cached = 0;
    if (s) {
        nl_copy(art, sizeof art, s->art, n_len(s->art));
        cached = s->cached ? 1 : 0;
    } else
        art[0] = 0;
    ne_unlock();
    if (!art[0]) return -1;
    if (cached) return ne_cached_cover_get(art, path, cap);
    return ne_cover_get(art, 1, path, cap);
}

int ne_rec_thumb(void *rec, char *path, unsigned cap) {
    ne_lock();
    unsigned id = rec ? unsigned_at(rec, REC_ID) : 0;
    ne_slot_t *s = slot_of(id);
    char art[NE_ART];
    int cached = 0;
    if (s) {
        nl_copy(art, sizeof art, s->art, n_len(s->art));
        cached = s->cached ? 1 : 0;
    } else
        art[0] = 0;
    ne_unlock();
    if (!art[0]) return -1;
    if (cached) return ne_cached_cover_get(art, path, cap);
    return ne_cover_get(art, 0, path, cap);
}

int ne_rec_size(void *rec) {
    ne_lock();
    ne_slot_t *s = slot_of(rec ? unsigned_at(rec, REC_ID) : 0);
    int r = s ? (int)s->size : 0;
    ne_unlock();
    return r;
}

int ne_rec_level(void *rec, char *out, unsigned cap) {
    if (!out || !cap) return 0;
    out[0] = 0;
    ne_lock();
    ne_slot_t *s = slot_of(rec ? unsigned_at(rec, REC_ID) : 0);
    if (s && s->level[0]) nl_copy(out, cap, s->level, n_len(s->level));
    ne_unlock();
    return out[0] != 0;
}

const char *ne_now_cover(void *rec) {
    return ne_rec_cover(rec, ne_cover_now, sizeof ne_cover_now) == 1 ? ne_cover_now : (const char *)0;
}

int ne_rec_song_id(void *rec, char *out, unsigned cap) {
    if (!out || !cap) return 0;
    out[0] = 0;
    ne_lock();
    ne_slot_t *s = slot_of(rec ? unsigned_at(rec, REC_ID) : 0);
    if (s && s->song_id[0]) nl_copy(out, cap, s->song_id, n_len(s->song_id));
    ne_unlock();
    return out[0] != 0;
}

static const char *like_song(void *rec) {
    const char *s = rec_str(rec, REC_NAME);
    return s && s[0] && strlen(s) < NE_ID ? s : (const char *)0;
}

int ne_rec_liked(void *rec) {
    if (!rec) return 0;
    unsigned id = unsigned_at(rec, REC_ID);
    if (id == NE_LIKE_REC_ID) {
        const char *song = like_song(rec);
        int r = 0;
        if (!song) return 0;
        ne_browse_sync();
        ne_lock();
        for (int i = 0; i < ne.nbrowse; ++i)
            if (!strcmp(ne.browse[i].song_id, song)) {
                r = ne.browse[i].liked;
                break;
            }
        ne_unlock();
        return r;
    }
    ne_lock();
    ne_slot_t *s = slot_of(id);
    int r = s ? (int)s->liked : 0;
    ne_unlock();
    return r;
}

static int like_toggle_browse(void *rec) {
    const char *song = like_song(rec);
    if (!song) return -1;
    char sid[NE_ID];
    nl_copy(sid, sizeof sid, song, n_len(song));
    ne_lock();
    int idx = -1;
    for (int i = 0; i < ne.nbrowse; ++i)
        if (!strcmp(ne.browse[i].song_id, sid)) {
            idx = i;
            break;
        }
    if (idx < 0) {
        if (ne.nbrowse >= NE_LIKES_MAX || ne.nblikes >= NE_LIKES_MAX) {
            ne_unlock();
            return -1;
        }
        idx = ne.nbrowse++;
        memset(&ne.browse[idx], 0, sizeof ne.browse[idx]);
        nl_copy(ne.browse[idx].song_id, sizeof ne.browse[idx].song_id, sid, n_len(sid));
    }
    unsigned char old = ne.browse[idx].liked, want = (unsigned char)!old;
    ne.browse[idx].liked = want;
    unsigned gen = ++ne.req_seq;
    ne_unlock();
    int r = ne_api_like(sid, want ? 1 : 0, gen);
    if (r != NE_OK) {
        ne_lock();
        for (int i = 0; i < ne.nbrowse; ++i)
            if (!strcmp(ne.browse[i].song_id, sid) && ne.browse[i].liked == want) {
                ne.browse[i].liked = old;
                break;
            }
        ne_unlock();
        toast_key("Try Again");
        return -1;
    }
    ne_lock();
    if (ne.nblikes < NE_LIKES_MAX) {
        ne.blikes[ne.nblikes].gen = gen;
        nl_copy(ne.blikes[ne.nblikes].song_id, NE_ID, sid, n_len(sid));
        ne.blikes[ne.nblikes].old = old;
        ne.nblikes++;
    }
    ne_unlock();
    return want ? 1 : 0;
}

int ne_like_toggle(void *rec) {
    char song[NE_ID];
    unsigned id, gen;
    unsigned char old, want;
    int n;
    if (!rec || home_off()) return -1;
    ne_browse_sync();
    if (unsigned_at(rec, REC_ID) == NE_LIKE_REC_ID) return like_toggle_browse(rec);
    ne_lock();
    id = unsigned_at(rec, REC_ID);
    ne_slot_t *s = slot_of(id);
    if (!s || ne.nlikes >= NE_LIKES_MAX) {
        ne_unlock();
        return -1;
    }
    old = s->liked;
    want = (unsigned char)!old;
    s->liked = want;
    nl_copy(song, sizeof song, s->song_id, n_len(s->song_id));
    gen = ++ne.req_seq;
    ne_unlock();
    int r = ne_api_like(song, want ? 1 : 0, gen);
    if (r != NE_OK) {
        ne_lock();
        ne_slot_t *s2 = slot_of(id);
        if (s2 && s2->liked == want) s2->liked = old;
        ne_unlock();
        toast_key("Try Again");
        return -1;
    }
    ne_lock();
    s = slot_of(id);
    if (s && ne.nlikes < NE_LIKES_MAX) {
        ne.likes[ne.nlikes].gen = gen;
        ne.likes[ne.nlikes].rec_id = id;
        ne.likes[ne.nlikes].song_id[0] = 0;
        ne.likes[ne.nlikes].old = old;
        ne.likes[ne.nlikes].browse = 0;
        ne.nlikes++;
        n = (int)s->liked;
    } else
        n = want ? 1 : 0;
    ne_unlock();
    return n;
}

int ne_start_playqueue(int idx) {
    ne_lock();
    void *q = *(void **)PLAY_QUEUE;
    if (home_off() || !q || idx < 0 || (unsigned)idx >= deque_size(q)) {
        ne_unlock();
        return stock_start_playqueue_trampoline(idx);
    }
    void *rec = deque_at(q, (unsigned)idx);
    unsigned id = unsigned_at(rec, REC_ID), now = (unsigned)time_now_ms();
    ne_slot_t *s = slot_of(id);
    if (!s) {
        ne_unlock();
        return stock_start_playqueue_trampoline(idx);
    }
    if (slot_fresh_locked(s, now) && !(s->local && s->cache_path[0] && access(s->cache_path, F_OK) != 0)) {
        ne_unlock();
        return stock_start_playqueue_trampoline(idx);
    }
    s->dirty = 1;
    s->queued = 0;
    ne.hook_gen++;
    ne.hook_rec = id;
    ne.hook_wait = 1;
    ne.hook_cache = s->local ? 1 : 0;
    ne.hook_deadline = now + NE_HOOK_MS;
    ne.last_refresh = 0;
    ne.backoff = 0;
    ne_unlock();
    return 1;
}

int ne_cache_before_start(void) {
    if (home_off() || !ne.active) return 0;
    unsigned id = rec_id_at(*(void **)PLAY_QUEUE, mclGetPlayPos());
    if (!id) return 0;
    ne_lock();
    ne_slot_t *s = slot_of(id);
    int defer = 0;
    if (ne.active && s && s->local && s->cache_path[0] && access(s->cache_path, F_OK) != 0) {
        if (!(ne.start_wait && ne.start_rec == id)) {
            ne.start_wait = 1;
            ne.start_rec = id;
            ne.start_deadline = (unsigned)time_now_ms() + NE_HOOK_MS;
            ne.last_refresh = 0;
            ne.backoff = 0;
        }
        defer = 1;
    }
    ne_unlock();
    return defer;
}

static void cache_meta_from_slot(const ne_slot_t *s, ne_cache_ent_t *m) {
    memset(m, 0, sizeof *m);
    nl_copy(m->song_id, sizeof m->song_id, s->song_id, n_len(s->song_id));
    nl_copy(m->title, sizeof m->title, s->title, n_len(s->title));
    nl_copy(m->sub, sizeof m->sub, s->sub, n_len(s->sub));
    nl_copy(m->album, sizeof m->album, s->album, n_len(s->album));
    nl_copy(m->art, sizeof m->art, s->art, n_len(s->art));
    nl_copy(m->level, sizeof m->level, s->level, n_len(s->level));
    nl_copy(m->type, sizeof m->type, s->type, n_len(s->type));
    m->duration_ms = s->dur;
}

static void cache_protect_now(void) {
    const char *ids[NE_QUEUE_MAX];
    int n = 0;
    char cur_id[NE_ID];
    cur_id[0] = 0;
    unsigned cur = rec_id_at(*(void **)PLAY_QUEUE, mclGetPlayPos());
    ne_lock();
    if (ne.active && ne.slots) {
        for (int i = 0; i < ne.nslots && n < NE_QUEUE_MAX; ++i)
            if (ne.slots[i].live_idx >= 0) ids[n++] = ne.slots[i].song_id;
        ne_slot_t *cs = slot_of(cur);
        if (cs) nl_copy(cur_id, sizeof cur_id, cs->song_id, n_len(cs->song_id));
    }
    ne_cache_protect_set(cur_id, ids, n);
    ne_unlock();
}

static void cache_prep_tick(unsigned now) {
    if (!ne.prep.active || !ne.prep.wait_cache) return;
    if (ne_cache_mode() != NE_CACHE_BEFORE) {
        prep_fail("Try Again");
        return;
    }
    ne_slot_t *target = prep_target_slot();
    ne_cache_ent_t ent;
    if (target && ne_cache_lookup(target->song_id, &ent)) {
        target->cached = 1;
        nl_copy(target->art, sizeof target->art, ent.art, n_len(ent.art));
        ne_lock();
        if (ne.prep.active) {
            ne.prep.wait_cache = 0;
            ne.prep.cache_requested = 0;
        }
        ne_unlock();
        prep_maybe_finish(now);
    }
}

static void cache_start_tick(unsigned now) {
    unsigned rec, deadline;
    int waiting, ready = 0, have = 0;
    ne_slot_t *s;
    ne_cache_ent_t meta;
    char url[NE_URL_MAX], type[8];
    unsigned size = 0;
    ne_lock();
    waiting = ne.start_wait;
    rec = ne.start_rec;
    deadline = ne.start_deadline;
    ne_unlock();
    if (!waiting) return;
    ne_lock();
    s = ne.active ? slot_of(rec) : (ne_slot_t *)0;
    if (!s) {
        ne.start_wait = 0;
        ne.start_deadline = 0;
        ne_unlock();
        return;
    }
    if (rec_id_at(*(void **)PLAY_QUEUE, mclGetPlayPos()) != rec) {
        ne.start_wait = 0;
        ne.start_rec = 0;
        ne.start_deadline = 0;
        ne_unlock();
        toast_key("Try Again");
        return;
    }
    if (ne_cache_mode() == NE_CACHE_OFF) {
        ne.start_wait = 0;
        ne.start_rec = 0;
        ne.start_deadline = 0;
        ne_unlock();
        toast_key("Try Again");
        return;
    }
    if (s->local && s->cache_path[0] && access(s->cache_path, F_OK) == 0)
        ready = 1;
    else if (!s->local) {
        ne.start_wait = 0;
        ne.start_deadline = 0;
        ne_unlock();
        return;
    } else if (slot_url_fresh_locked(s, now)) {
        cache_meta_from_slot(s, &meta);
        nl_copy(url, sizeof url, s->url, n_len(s->url));
        nl_copy(type, sizeof type, s->type, n_len(s->type));
        size = s->size;
        have = 1;
    }
    ne_unlock();
    if (ready) {
        ne_lock();
        ne.start_wait = 0;
        ne.start_rec = 0;
        ne.start_deadline = 0;
        ne_unlock();
        rd_start_player();
        return;
    }
    if (have) {
        if (ne_cache_request(&meta, url, type, size, 1)) {
            ne_lock();
            if (ne.start_wait && ne.start_rec == rec) ne.start_deadline = 0;
            ne_unlock();
            return;
        }
    }
    if (deadline && (int)(now - deadline) >= 0) {
        ne_lock();
        if (ne.start_wait && ne.start_rec == rec) {
            ne.start_wait = 0;
            ne.start_rec = 0;
            ne.start_deadline = 0;
        }
        ne_unlock();
        toast_key("Try Again");
    }
}

static void cache_slot_from_cache(const char *song_id) {
    if (!song_id || !song_id[0]) return;
    ne_lock();
    int active = ne.active;
    ne_unlock();
    if (!active) return;
    ne_cache_ent_t ent;
    if (!ne_cache_lookup(song_id, &ent)) return;
    unsigned recs[NE_QUEUE_MAX];
    int nr = 0;
    ne_lock();
    if (ne.active && ne.slots) {
        for (int i = 0; i < ne.nslots && nr < NE_QUEUE_MAX; ++i) {
            ne_slot_t *s = &ne.slots[i];
            if (strcmp(s->song_id, song_id)) continue;
            if (!s->local) recs[nr++] = s->rec_id;
            s->local = 1;
            s->cached = 1;
            s->need_url = 0;
            s->has_url = 1;
            s->dirty = 0;
            s->queued = 0;
            nl_copy(s->art, sizeof s->art, ent.art, n_len(ent.art));
            nl_copy(s->cache_path, sizeof s->cache_path, ent.path, n_len(ent.path));
            if (ent.level[0]) nl_copy(s->level, sizeof s->level, ent.level, n_len(ent.level));
            if (ent.type[0]) nl_copy(s->type, sizeof s->type, ent.type, n_len(ent.type));
            s->size = ent.size;
            if (ent.duration_ms) s->dur = ent.duration_ms;
        }
    }
    ne_unlock();
    for (int i = 0; i < nr; ++i) pod_queue_replace_cache_path((int)recs[i], ent.path);
}

static void cache_play_tick(unsigned now) {
    int mode = ne_cache_mode();
    if (mode == NE_CACHE_OFF) return;
    unsigned cur_rec = rec_id_at(*(void **)PLAY_QUEUE, mclGetPlayPos());
    int playing = mclGetPlayStatus() == 2;
    ne_cache_ent_t cur_meta, pre_meta;
    char cur_url[NE_URL_MAX], cur_type[8], cur_sid[NE_ID], pre_url[NE_URL_MAX], pre_type[8];
    unsigned cur_size = 0, pre_size = 0;
    int touch = 0, want_cur = 0, want_pre = 0;
    cur_sid[0] = 0;
    ne_lock();
    if (ne.active && ne.slots) {
        ne_slot_t *cur = slot_of(cur_rec);
        if (cur && cur_rec != ne.cache_rec) {
            ne.cache_rec = cur_rec;
            if (cur->local && cur->cache_path[0] && access(cur->cache_path, F_OK) == 0) {
                touch = 1;
                nl_copy(cur_sid, sizeof cur_sid, cur->song_id, n_len(cur->song_id));
            }
        }
        if (cur && playing) {
            if (cur->local && cur->cache_path[0] && access(cur->cache_path, F_OK) == 0) {
                /* cached playback; Before Play prefetches the next uncached row */
                if (mode == NE_CACHE_BEFORE && cur->live_idx >= 0) {
                    int best = 0x7fffffff;
                    ne_slot_t *nx = (ne_slot_t *)0;
                    for (int i = 0; i < ne.nslots; ++i) {
                        ne_slot_t *c = &ne.slots[i];
                        if (c->live_idx > cur->live_idx && c->live_idx < best && c->local && c->cache_path[0] &&
                            !c->cache_tried && access(c->cache_path, F_OK) != 0 && slot_url_fresh_locked(c, now)) {
                            best = c->live_idx;
                            nx = c;
                        }
                    }
                    if (nx) {
                        cache_meta_from_slot(nx, &pre_meta);
                        nl_copy(pre_url, sizeof pre_url, nx->url, n_len(nx->url));
                        nl_copy(pre_type, sizeof pre_type, nx->type, n_len(nx->type));
                        pre_size = nx->size;
                        nx->cache_tried = 1;
                        want_pre = 1;
                    }
                }
            } else if (cur->local) {
                /* Before Play missing local path (normally handled by the hook) */
                if (!cur->cache_tried && slot_url_fresh_locked(cur, now)) {
                    cache_meta_from_slot(cur, &cur_meta);
                    nl_copy(cur_url, sizeof cur_url, cur->url, n_len(cur->url));
                    nl_copy(cur_type, sizeof cur_type, cur->type, n_len(cur->type));
                    cur_size = cur->size;
                    cur->cache_tried = 1;
                    want_cur = 1;
                }
            }
        }
    }
    ne_unlock();
    if (touch) ne_cache_touch(cur_sid);
    if (want_cur) ne_cache_request(&cur_meta, cur_url, cur_type, cur_size, 1);
    if (want_pre) ne_cache_request(&pre_meta, pre_url, pre_type, pre_size, 0);
}

static void stream_watch_drop_locked(unsigned rec) {
    int i;
    for (i = 0; i < ne.nstream_watch; ++i)
        if (ne.stream_watch[i] == rec) break;
    if (i >= ne.nstream_watch) return;
    for (; i + 1 < ne.nstream_watch; ++i) ne.stream_watch[i] = ne.stream_watch[i + 1];
    ne.nstream_watch--;
    ne.stream_watch[ne.nstream_watch] = 0;
}

/* Watch the current/next While Playing queue slots and adopt completed hciplayer stream files into the cache. */
static void stream_tick(unsigned now) {
    (void)now;
    unsigned gen = ne_stream_gen();
    if (!gen || ne_cache_mode() != NE_CACHE_BACKGROUND || home_off() || !m1_card_mounted() || ne_radio_active()) {
        if (gen) ne_stream_disable();
        ne_lock();
        ne.nstream_watch = 0;
        ne_unlock();
        return;
    }
    void *q = *(void **)PLAY_QUEUE;
    int pos = mclGetPlayPos();
    unsigned cur = rec_id_at(q, pos), nxt = rec_id_at(q, pos + 1);
    unsigned ids[4];
    int keeps[4], n = 0;
    ne_lock();
    int keep[4];
    for (int i = 0; i < ne.nstream_watch; ++i)
        keep[i] = ne.stream_watch[i] && (ne.stream_watch[i] == cur || ne.stream_watch[i] == nxt);
    unsigned cand[2];
    cand[0] = cur;
    cand[1] = nxt;
    for (int c = 0; c < 2; ++c) {
        unsigned rec = cand[c];
        if (!rec) continue;
        int watched = 0;
        for (int i = 0; i < ne.nstream_watch; ++i)
            if (ne.stream_watch[i] == rec) watched = 1;
        if (watched) continue;
        ne_slot_t *s = ne.active ? slot_of(rec) : (ne_slot_t *)0;
        if (!s || s->local || s->cached || !s->has_url || !s->url[0]) continue;
        int at = -1;
        if (ne.nstream_watch < 4)
            at = ne.nstream_watch++;
        else {
            for (int i = 0; i < 4; ++i)
                if (!keep[i]) {
                    at = i;
                    break;
                }
            if (at < 0) at = 0;
        }
        ne.stream_watch[at] = rec;
        keep[at] = 1;
    }
    n = ne.nstream_watch;
    for (int i = 0; i < n; ++i) {
        ids[i] = ne.stream_watch[i];
        keeps[i] = keep[i];
    }
    ne_unlock();
    for (int i = 0; i < n; ++i) {
        unsigned rec = ids[i];
        int is_keep = keeps[i];
        char url[NE_URL_MAX], part[sizeof(STREAMTAP_DIR) + 48], done_path[sizeof(STREAMTAP_DIR) + 48];
        ne_cache_ent_t meta;
        int drop = 0, have = 0;
        url[0] = 0;
        ne_lock();
        ne_slot_t *s = ne.active ? slot_of(rec) : (ne_slot_t *)0;
        if (!s || s->local || s->cached || !s->has_url || !s->url[0])
            drop = 1;
        else {
            cache_meta_from_slot(s, &meta);
            nl_copy(url, sizeof url, s->url, n_len(s->url));
            have = 1;
        }
        ne_unlock();
        if (!drop && have && st_stream_path(part, sizeof part, st_url_hash(url), gen, 0) &&
            st_stream_path(done_path, sizeof done_path, st_url_hash(url), gen, 1)) {
            /* .done marks a complete EOF stream: adopt it even after auto-next made the slot non-keep (playback can
             * advance before the next UI tick). Only a non-keep .part without .done is an incomplete skipped stream. */
            if (access(done_path, F_OK) == 0) {
                unsigned got = 0;
                char *raw = m1_read_file(done_path, (unsigned)sizeof(streamtap_done_t) + 1u, &got);
                int ok = raw && got == sizeof(streamtap_done_t);
                if (ok) {
                    streamtap_done_t done;
                    memcpy(&done, raw, sizeof done);
                    for (unsigned k = 0; k < sizeof done.magic; ++k)
                        if (done.magic[k] != STREAMTAP_DONE_MAGIC[k]) {
                            ok = 0;
                            break;
                        }
                    if (ok) ne_cache_adopt_stream(&meta, url, &done, part, done_path);
                }
                if (!ok) {
                    unlink(part);
                    unlink(done_path);
                }
                if (raw) free(raw);
                drop = 1;
            } else if (!is_keep) {
                unlink(part);
                unlink(done_path);
                drop = 1;
            }
        }
        if (drop) {
            ne_lock();
            stream_watch_drop_locked(rec);
            ne_unlock();
        }
    }
}

int ne_play_stream_watch_count(void) {
    ne_lock();
    int n = ne.nstream_watch;
    ne_unlock();
    return n;
}

unsigned ne_play_stream_watch_id(int i) {
    unsigned id = 0;
    ne_lock();
    if (i >= 0 && i < ne.nstream_watch) id = ne.stream_watch[i];
    ne_unlock();
    return id;
}

void ne_play_step(unsigned now_ms) { ne_play_step_inner(now_ms); }

static void ne_play_step_inner(unsigned now_ms) {
    ne_browse_sync();
    unsigned serial0 = ne.serial;
    ne_result_t r;
    while (ne_api_take_kind(NE_KIND_URLS, &r)) {
        process_urls_result(&r, now_ms);
        ne_result_free(&r);
    }
    while (ne_api_take_kind(NE_KIND_LIKE, &r)) {
        process_like_result(&r);
        ne_result_free(&r);
    }
    while (ne_api_take_kind(NE_KIND_SCROBBLE, &r)) ne_result_free(&r);

    if (ne.prep.active && prep_stolen(&ne.prep)) {
        ne_cache_cancel();
        ne_lock();
        if (ne.prep.active) prep_clear_locked();
        ne_unlock();
    }
    int deact = 0, any = 0;
    if (ne.serial == serial0) {
        ne_lock();
        if (ne.active) {
            if (home_off() || rd_running())
                deact = 1;
            else {
                if (ne.slots) {
                    for (int i = 0; i < ne.nslots; ++i) ne.slots[i].live_idx = -1;
                    void *q = *(void **)PLAY_QUEUE;
                    if (q) {
                        unsigned n = deque_size(q);
                        if (n > 1000) n = 1000;
                        for (unsigned i = 0; i < n; ++i) {
                            void *rec = deque_at(q, i);
                            if (!rec) continue;
                            ne_slot_t *s = slot_of(unsigned_at(rec, REC_ID));
                            if (s) {
                                s->live_idx = (int)i;
                                any = 1;
                            }
                        }
                    }
                }
                if (any)
                    ne.seen = 1;
                else
                    deact = 1;
            }
            if (deact) clear_session_locked();
        }
        ne_unlock();
    }
    if (deact) ne_cache_cancel();
    cache_protect_now();
    ne_cache_step(now_ms);
    stream_tick(now_ms);
    char saved_id[NE_ID];
    if (ne_cache_take_saved(saved_id, sizeof saved_id) && ne_cache_mode() != NE_CACHE_OFF)
        cache_slot_from_cache(saved_id);
    char fail_id[NE_ID];
    if (ne_cache_take_failed(fail_id, sizeof fail_id)) {
        int fail_start = 0, fail_hook = 0, fail_prep = 0;
        ne_lock();
        if (ne.start_wait) {
            ne_slot_t *s = slot_of(ne.start_rec);
            if (s && !strcmp(s->song_id, fail_id)) {
                ne.start_wait = 0;
                ne.start_deadline = 0;
                fail_start = 1;
            }
        }
        if (ne.hook_wait && ne.hook_cache) {
            ne_slot_t *s = slot_of(ne.hook_rec);
            if (s && !strcmp(s->song_id, fail_id)) {
                ne.hook_wait = 0;
                ne.hook_cache = 0;
                ne.hook_deadline = 0;
                fail_hook = 1;
            }
        }
        if (ne.prep.active && ne.prep.wait_cache) {
            ne_slot_t *t = prep_target_slot();
            if (t && !strcmp(t->song_id, fail_id)) fail_prep = 1;
        }
        ne_unlock();
        if (fail_prep)
            prep_fail("Try Again");
        else if (fail_start || fail_hook)
            toast_key("Try Again");
    }
    cache_prep_tick(now_ms);
    cache_play_tick(now_ms);
    cache_start_tick(now_ms);
    ne_lyric_step(now_ms);
    int active = ne.active;
    char scrob_song[NE_ID];
    unsigned scrob_gen = 0;
    if (active) scrobble_tick(now_ms, scrob_song, &scrob_gen);
    if (scrob_gen && scrob_song[0]) ne_api_scrobble(scrob_song, scrob_gen);
    if (active) apply_pending();

    int do_jump = 0, timeout = 0, jump_idx = -1;
    ne_lock();
    if (ne.hook_wait) {
        ne_slot_t *s = slot_of(ne.hook_rec);
        if (!ne.active || !s) {
            ne.hook_wait = 0;
            ne.hook_cache = 0;
        } else {
            int ready =
                s->local ? (s->cache_path[0] != 0 && access(s->cache_path, F_OK) == 0) : slot_fresh_locked(s, now_ms);
            if (ready) {
                int idx = find_rec_idx_locked(s->rec_id);
                ne.hook_wait = 0;
                ne.hook_cache = 0;
                if (idx >= 0) {
                    do_jump = 1;
                    jump_idx = idx;
                }
            } else if (s->local) {
                if (ne_cache_mode() == NE_CACHE_OFF) {
                    ne.hook_wait = 0;
                    ne.hook_cache = 0;
                    ne.hook_deadline = 0;
                    timeout = 1;
                } else {
                    if (slot_url_fresh_locked(s, now_ms)) {
                        ne_cache_ent_t meta;
                        cache_meta_from_slot(s, &meta);
                        if (ne_cache_request(&meta, s->url, s->type, s->size, 1)) {
                            ne.hook_cache = 1;
                            ne.hook_deadline = 0;
                        } else if (!ne.hook_deadline)
                            ne.hook_deadline = now_ms + NE_HOOK_MS;
                    } else if (!ne.hook_deadline)
                        ne.hook_deadline = now_ms + NE_HOOK_MS;
                    if (ne.hook_deadline && (int)(now_ms - ne.hook_deadline) >= 0) {
                        ne.hook_wait = 0;
                        ne.hook_cache = 0;
                        timeout = 1;
                    }
                }
            } else if (ne.hook_deadline && (int)(now_ms - ne.hook_deadline) >= 0) {
                ne.hook_wait = 0;
                timeout = 1;
            }
        }
    }
    ne_unlock();
    if (do_jump) {
        stock_start_playqueue_trampoline(jump_idx);
        queuepage_netease_jump_complete();
    } else if (timeout)
        toast_key("Try Again");

    if (ne.active) refresh_issue(now_ms);
    ne_timer_update();
}
