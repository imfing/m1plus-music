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
#include "upnext.h"
#include "neplay.h"
#include "nelyric.h"

extern int stock_start_playqueue_trampoline(int idx);

#define NE_BASE_STEP 0x100000u
#define NE_BASE_LAST (NE_REC_ID_BASE + 0x7fu * NE_BASE_STEP)
#define NE_TICK_MS 500u
#define NE_TICK_PAUSED_MS 1000u
#define NE_TICK_DARK_MS 5000u
#define NE_REFRESH_MS 1500u
#define NE_PREFETCH 8u
#define NE_PREFETCH_DARK 2u
#define NE_HOOK_MS 5000u
#define NE_SCROBBLE_MS 30000u
#define NE_SCROBBLE_GAP_MS 10000u
#define NE_APPLY_MAX 4
#define NE_LIKES_MAX 8
#define NE_LIKES_TABLE 16384
#define NE_LIKES_RETRY_MS 30000u
#define NE_LIKES_REQ_TIMEOUT_MS 60000u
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
    unsigned char liked, has_url, dirty, queued, local, cached, need_url, url_done;
} ne_slot_t;

typedef struct {
    int active, start_idx, shuffle, mode, snap_ours;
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
    int active, queue_only;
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
    int hook_wait;
    unsigned cache_rec;
    unsigned stream_watch[4];
    unsigned stream_hash[4];
    unsigned char stream_tries[4];
    int nstream_watch;
    unsigned timer, timer_ms;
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
    unsigned long long *liked_set;
    unsigned likes_pending, likes_loaded, likes_partial;
    unsigned likes_req_gen, likes_req_seq, like_edit_seq, likes_ver, likes_req_ms;
    char likes_uid[NE_ID];
    unsigned likes_auth;
    unsigned likes_retry_ms;
    unsigned auth_gen_seen;
    struct {
        int active, after, n, req_n;
        unsigned await_gen, auth, gen;
        void *playq;
        ne_slot_t *slots;
        unsigned short req_idx[NE_BATCH];
    } qpend;
    int qres_code, qres_after;
} ne __attribute__((section(".scratch")));

static char ne_cover_now[128] __attribute__((section(".scratch")));
static int like_quiet __attribute__((section(".scratch")));

static void ne_play_step_inner(unsigned now_ms);
static int ne_timer_cb(const void *unused);
static int find_rec_idx_locked(unsigned rec_id);
static void qpend_free_locked(void) {
    if (ne.qpend.slots) free(ne.qpend.slots);
    memset(&ne.qpend, 0, sizeof ne.qpend);
}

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

static int nl_same(const char *a, const char *b) {
    unsigned i = 0;
    if (!a || !b) return 0;
    while (a[i] && a[i] == b[i]) ++i;
    return a[i] == b[i];
}

static void ne_lock(void) { pthread_mutex_lock(ne.mu); }
static void ne_unlock(void) { pthread_mutex_unlock(ne.mu); }
static void toast_key(const char *key) { pod_toast(TR(key)); }

static int like_key(const char *s, unsigned long long *out) {
    if (!s || !s[0] || !out) return 0;
    unsigned i = 0;
    while (s[i] == '0') ++i;
    if (!s[i]) return 0;
    unsigned n = 0;
    while (s[i + n]) {
        if (s[i + n] < '0' || s[i + n] > '9') return 0;
        ++n;
    }
    if (n > 20) return 0;
    if (n == 20) {
        static const char umax[] = "18446744073709551615";
        for (unsigned k = 0; k < 20; ++k) {
            if (s[i + k] != umax[k]) {
                if (s[i + k] > umax[k]) return 0;
                break;
            }
        }
    }
    unsigned long long x = 0;
    for (unsigned k = 0; k < n; ++k) x = x * 10 + (unsigned)(s[i + k] - '0');
    if (!x || x == ~0ULL) return 0;
    *out = x;
    return 1;
}

static unsigned like_hash(unsigned long long k) {
    unsigned h = (unsigned)(k ^ (k >> 32));
    h ^= h >> 16;
    h *= 0x7feb352du;
    h ^= h >> 15;
    h *= 0x846ca68bu;
    h ^= h >> 16;
    return h & (NE_LIKES_TABLE - 1);
}

static int like_set_has_locked(unsigned long long key) {
    if (!key || !ne.liked_set) return 0;
    unsigned idx = like_hash(key);
    for (unsigned n = 0; n < NE_LIKES_TABLE; ++n) {
        unsigned long long v = ne.liked_set[idx];
        if (!v) return 0;
        if (v == key) return 1;
        idx = (idx + 1) & (NE_LIKES_TABLE - 1);
    }
    return 0;
}

static int like_set_put_locked(unsigned long long key, int present) {
    if (!key || !ne.liked_set) return 0;
    unsigned idx = like_hash(key);
    int tomb = -1;
    for (unsigned n = 0; n < NE_LIKES_TABLE; ++n) {
        unsigned long long v = ne.liked_set[idx];
        if (v == key) {
            if (present) return 0;
            ne.liked_set[idx] = ~0ULL;
            return 1;
        }
        if (!v) {
            if (!present) return 0;
            ne.liked_set[tomb >= 0 ? (unsigned)tomb : idx] = key;
            return 1;
        }
        if (v == ~0ULL && tomb < 0) tomb = (int)idx;
        idx = (idx + 1) & (NE_LIKES_TABLE - 1);
    }
    return 0;
}

/* Set the visible liked state of one song in the hash set, browse entries and active slots; 1 when it changed. */
static int like_apply_locked(const char *sid, int liked) {
    if (!sid || !sid[0]) return 0;
    int changed = 0;
    unsigned long long key;
    if (like_key(sid, &key) && like_set_put_locked(key, liked)) changed = 1;
    for (int i = 0; i < ne.nbrowse; ++i)
        if (!strcmp(ne.browse[i].song_id, sid) && ne.browse[i].liked != (unsigned char)liked) {
            ne.browse[i].liked = (unsigned char)liked;
            changed = 1;
        }
    if (ne.active && ne.slots)
        for (int i = 0; i < ne.nslots; ++i)
            if (!strcmp(ne.slots[i].song_id, sid) && ne.slots[i].liked != (unsigned char)liked) {
                ne.slots[i].liked = (unsigned char)liked;
                changed = 1;
            }
    if (changed) ne.likes_ver++;
    return changed;
}

static void like_reset_locked(void) {
    if (ne.liked_set) memset(ne.liked_set, 0, NE_LIKES_TABLE * sizeof *ne.liked_set);
    ne.likes_pending = 0;
    ne.likes_loaded = 0;
    ne.likes_partial = 0;
    ne.likes_req_gen = 0;
    ne.likes_req_seq = 0;
    ne.likes_req_ms = 0;
    ne.likes_uid[0] = 0;
    ne.likes_auth = 0;
    ne.likes_retry_ms = 0;
    memset(ne.likes, 0, sizeof ne.likes);
    ne.nlikes = 0;
    memset(ne.browse, 0, sizeof ne.browse);
    ne.nbrowse = 0;
    memset(ne.blikes, 0, sizeof ne.blikes);
    ne.nblikes = 0;
    like_quiet = 0;
    if (ne.active && ne.slots)
        for (int i = 0; i < ne.nslots; ++i) ne.slots[i].liked = 0;
    ne.likes_ver++;
}

/* Browse like state belongs to the signed-in account: clear it and abandon its pending likes when auth_gen changes. */
static void ne_browse_sync(void) {
    unsigned g = ne_auth_gen();
    ne_lock();
    if (!ne.auth_gen_seen)
        ne.auth_gen_seen = g;
    else if (ne.auth_gen_seen != g) {
        ne.auth_gen_seen = g;
        like_reset_locked();
        if (ne.qpend.active) {
            int after = ne.qpend.after;
            qpend_free_locked();
            ne.qres_code = NE_QUEUE_FAILED;
            ne.qres_after = after;
        }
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
    if (ne.qpend.active) {
        int after = ne.qpend.after;
        qpend_free_locked();
        ne.qres_code = NE_QUEUE_FAILED;
        ne.qres_after = after;
    }
    if (ne.slots) free(ne.slots);
    ne.slots = (ne_slot_t *)0;
    ne.nslots = 0;
    ne.active = 0;
    ne.queue_only = 0;
    ne.seen = 0;
    if (ne.pending) free(ne.pending);
    ne.pending = (ne_pending_t *)0;
    ne.npending = ne.next_pending = 0;
    ne.refresh_await = 0;
    ne.refresh_req_n = 0;
    ne.refresh_req_gen = 0;
    ne.hook_wait = 0;
    ne.hook_rec = 0;
    ne.hook_deadline = 0;
    ne.cache_rec = 0;
    ne.nstream_watch = 0;
    memset(ne.stream_hash, 0, sizeof ne.stream_hash);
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
    unsigned want = NE_TICK_MS;
    int lit = m1_screen_lit();
    ne_lock();
    need = (ne.prep.active || ne.active || ne.qpend.active) && !home_off();
    if (need) {
        if (ne.hook_wait || ne.prep.active || ne.qpend.active)
            want = NE_TICK_MS;
        else if (!lit)
            want = NE_TICK_DARK_MS;
        else if (mclGetPlayStatus() == 2)
            want = NE_TICK_MS;
        else
            want = NE_TICK_PAUSED_MS;
    }
    ne_unlock();
    if (!need) {
        m1_timer_stop(&ne.timer);
        ne.timer_ms = 0;
    } else if (!ne.timer) {
        ne.timer = timer_add(ne_timer_cb, (void *)0, want);
        ne.timer_ms = ne.timer ? want : 0;
    } else if (ne.timer_ms != want && timer_modify(ne.timer, want) == RET_OK) {
        ne.timer_ms = want;
    }
}

static int ne_timer_cb(const void *unused) {
    (void)unused;
    ne_lock();
    ne.timer = 0;
    ne.timer_ms = 0;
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
    if (!ours && !p->snap_ours && q == p->snap_q) return 0;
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

static void prep_build_name(char *out, unsigned cap, const ne_slot_t *s, const char *type) {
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
    t = type && type[0] ? type : "mp3";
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

static int slot_queued(const ne_slot_t *s) {
    if (!s || !s->song_id[0]) return 0;
    if (s->local) return s->cache_path[0] != 0;
    if (s->has_url && s->url[0]) return 1;
    return s->need_url && !s->url_done;
}

static void ne_rec_fill(char *rec, unsigned rec_id, const ne_slot_t *s, const char *name, const char *path) {
    memset(rec, 0, REC_SIZE);
    *(int *)(rec + REC_ID) = (int)rec_id;
    *(char **)(rec + NE_REC_FIRST) = (char *)"";
    *(char **)(rec + REC_NAME) = (char *)name;
    *(char **)(rec + REC_PATH) = (char *)path;
    *(char **)(rec + REC_TITLE) = (char *)(s->title[0] ? s->title : s->song_id);
    *(char **)(rec + REC_ALBUM) = (char *)s->album;
    *(char **)(rec + REC_ARTIST) = (char *)s->sub;
    *(char **)(rec + NE_REC_RESERVED_A) = (char *)"";
    *(char **)(rec + NE_REC_RESERVED_B) = (char *)"";
    *(char **)(rec + NE_REC_ALBUMARTIST) = (char *)s->sub;
    *(char **)(rec + NE_REC_META) = (char *)"";
    *(char **)(rec + NE_REC_LAST) = (char *)"";
    *(int *)(rec + REC_TYPE) = 8;
    *(int *)(rec + REC_CLASS) = 0;
    *(int *)(rec + REC_YEAR) = 0;
    *(int *)(rec + REC_TRACK) = 0;
    *(int *)(rec + REC_DISC) = 0;
    *(int *)(rec + REC_TIME_CREATE) = 0;
    *(int *)(rec + REC_INITIAL) = 0;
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
        if (slot_queued(s)) {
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
        if (!slot_queued(s)) continue;
        char rec[REC_SIZE], name[NE_TITLE + 16];
        prep_build_name(name, sizeof name, s, s->type);
        ne_rec_fill(rec, base + out, s, name, s->local ? s->cache_path : s->url);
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
        active[out].dirty = 0;
        active[out].queued = 0;
        active[out].has_url = s->has_url;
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
            if (!active[i].local &&
                ((active[i].has_url && active[i].url[0]) || (active[i].need_url && !active[i].url_done))) {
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
    for (int i = 0; i < (int)out; ++i) {
        unsigned long long key;
        active[i].liked = (unsigned char)(like_key(active[i].song_id, &key) && like_set_has_locked(key) ? 1 : 0);
    }
    ne.gen = gen;
    ne.active = 1;
    ne.queue_only = 0;
    ne.seen = 0;
    ne.serial++;
    if (ne.pending) free(ne.pending);
    ne.pending = (ne_pending_t *)0;
    ne.npending = ne.next_pending = 0;
    ne.refresh_await = 0;
    ne.refresh_req_n = 0;
    ne.refresh_req_gen = 0;
    ne.hook_wait = 0;
    ne.hook_rec = 0;
    ne.hook_deadline = 0;
    ne.cache_rec = 0;
    ne.nstream_watch = 0;
    memset(ne.stream_hash, 0, sizeof ne.stream_hash);
    ne.auth_stopped = 0;
    ne.backoff = 0;
    ne.last_refresh = now;
    ne.play_rec = ne.play_ms = ne.last_scrobble = 0;
    ne.last_now = now;
    ne.reported = 0;
    ne.nlikes = 0;
    prep_clear_locked();
    ne_unlock();
    if (stream_enable)
        ne_stream_enable();
    else if (ne_stream_gen())
        ne_stream_disable();
    pod_start_player(queue, target, CLASS_ALL_SONGS);
    deque_destroy(queue);
}

static void issue_prep_batch(void) {
    ne_prep_t *p = &ne.prep;
    if (!p->active || !p->slots) return;
    const char *ids[NE_BATCH];
    unsigned cnt = 0;
    for (unsigned i = 0; i < p->n_candidates && i < NE_PREFETCH && cnt < NE_BATCH; ++i) {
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
        if (ne_cache_lookup(s->song_id, &ent)) {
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
    ne_lock();
    if (ne.qpend.active) {
        int after = ne.qpend.after;
        qpend_free_locked();
        ne.qres_code = NE_QUEUE_FAILED;
        ne.qres_after = after;
    }
    int had_active = ne.active && ne.slots != 0;
    unsigned serial0 = ne.serial;
    if (ne.prep.active) prep_clear_locked();
    ne.hook_wait = 0;
    ne.hook_deadline = 0;
    memset(&ne.prep, 0, sizeof ne.prep);
    ne.prep.active = 1;
    ne.prep.slots = slots;
    ne.prep.n_candidates = count;
    ne.prep.start_idx = 0;
    ne.prep.shuffle = shuffle ? 1 : 0;
    ne.prep.mode = mode;
    ne.prep.gen = ++ne.gen;
    ne.prep.req_gen = ne.prep.gen;
    ne.prep.snap_q = snap_q;
    ne.prep.snap_pos = snap_pos;
    ne.prep.snap_status = snap_st;
    ne.prep.snap_rec = snap_rec;
    ne.prep.snap_ours = snap_rec && slot_of(snap_rec) != (ne_slot_t *)0;
    ne_unlock();
    if (had_active)
        ne_cache_flush((unsigned)time_now_ms(), 0);
    else
        ne_cache_cancel();
    issue_prep_batch();
    ne_lock();
    int ok = ne.prep.active ? ne.prep.await_gen != 0 : (ne.active && ne.serial != serial0);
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

int ne_queue_refusal(void) {
    if (home_off()) return NE_QUEUE_OFF;
    int r = upnext_refusal();
    if (r) return r;
    if (*(volatile int *)DMR_SERVERFLAG == 1) return UPNEXT_DLNA;
    return 0;
}

/* Fill one appended slot from a browse row; 1 when the row is cached (0: it needs a URL request). */
static int queue_slot_from_row(ne_slot_t *s, const ne_row_t *row) {
    memset(s, 0, sizeof *s);
    const char *title = row->title[0] ? row->title : row->id;
    nl_copy(s->song_id, sizeof s->song_id, row->id, n_len(row->id));
    nl_copy(s->title, sizeof s->title, title, n_len(title));
    nl_copy(s->sub, sizeof s->sub, row->sub, n_len(row->sub));
    nl_copy(s->album, sizeof s->album, row->album, n_len(row->album));
    nl_copy(s->art, sizeof s->art, row->art, n_len(row->art));
    s->dur = row->duration_ms;
    ne_cache_ent_t ent;
    if (!ne_cache_lookup(s->song_id, &ent)) return 0;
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
    return 1;
}

static int queue_api_code(int r) {
    if (r == NE_NOWIFI) return NE_QUEUE_NOWIFI;
    if (r == NE_NOCLOCK) return NE_QUEUE_NOCLOCK;
    if (r == NE_NOCERT || r == NE_CERT) return NE_QUEUE_NOCERT;
    if (r == NE_AUTH) return NE_QUEUE_AUTH;
    if (r == NE_BLOCKED) return NE_QUEUE_BLOCKED;
    return NE_QUEUE_FAILED;
}

/* Insert prepared slots (consumes slots) into the playing queue after the current song or at its tail. */
static int queue_insert_slots(ne_slot_t *slots, int n, int after, int *idle) {
    if (idle) *idle = 0;
    unsigned now = (unsigned)time_now_ms();
    unsigned oldn, base;
    ne_lock();
    if (ne.active && ne.slots) {
        oldn = (unsigned)ne.nslots;
        base = ne.base;
    } else {
        oldn = 0;
        base = ne.next_base ? ne.next_base : NE_REC_ID_BASE;
    }
    if (oldn + (unsigned)n > NE_QUEUE_MAX) {
        ne_unlock();
        free(slots);
        return UPNEXT_FULL;
    }
    ne_unlock();
    for (int i = 0; i < n; ++i) {
        ne_slot_t *s = &slots[i];
        s->rec_id = base + oldn + (unsigned)i;
        if (!s->resolved_ms) s->resolved_ms = now;
        s->live_idx = -1;
        s->dirty = 0;
        s->queued = 0;
    }
    ne_slot_t *combined = (ne_slot_t *)calloc(oldn + (unsigned)n, sizeof *combined);
    if (!combined) {
        free(slots);
        return UPNEXT_MEMORY;
    }
    if (oldn) {
        ne_lock();
        if (!ne.active || !ne.slots || (unsigned)ne.nslots != oldn) {
            ne_unlock();
            free(slots);
            free(combined);
            return NE_QUEUE_BUSY;
        }
        memcpy(combined, ne.slots, oldn * sizeof *combined);
        ne_unlock();
    }
    memcpy(combined + oldn, slots, (unsigned)n * sizeof *combined);
    free(slots);
    void *dq = _create_deque("stSongInfo");
    if (!dq) {
        free(combined);
        return UPNEXT_MEMORY;
    }
    deque_init(dq);
    char rec[REC_SIZE], name[NE_TITLE + 16];
    for (int i = 0; i < n; ++i) {
        ne_slot_t *s = &combined[oldn + (unsigned)i];
        prep_build_name(name, sizeof name, s, s->type);
        ne_rec_fill(rec, s->rec_id, s, name, s->local ? s->cache_path : s->url);
        unsigned before = deque_size(dq);
        _deque_push_back(dq, rec);
        if (deque_size(dq) <= before) {
            deque_destroy(dq);
            free(combined);
            return UPNEXT_MEMORY;
        }
    }
    int ir = pod_queue_insert(dq, after);
    deque_destroy(dq);
    if (ir != POD_INSERT_OK) {
        free(combined);
        if (ir == POD_INSERT_DLNA) return UPNEXT_DLNA;
        if (ir == POD_INSERT_FULL) return UPNEXT_FULL;
        if (ir == POD_INSERT_MEMORY) return UPNEXT_MEMORY;
        if (ir == POD_INSERT_IDLE) {
            if (idle) *idle = 1;
            return UPNEXT_EMPTY;
        }
        return UPNEXT_EMPTY;
    }
    ne_lock();
    if (ne.active && ne.slots) {
        free(ne.slots);
        ne.slots = combined;
        ne.nslots = (int)(oldn + (unsigned)n);
    } else if (!ne.active) {
        ne.slots = combined;
        ne.nslots = n;
        ne.base = base;
        ne.next_base = base >= NE_BASE_LAST ? NE_REC_ID_BASE : base + NE_BASE_STEP;
        ne.active = 1;
        ne.queue_only = 1;
        ne.gen++;
        ne.serial++;
        ne.seen = 0;
        if (ne.pending) free(ne.pending);
        ne.pending = (ne_pending_t *)0;
        ne.npending = ne.next_pending = 0;
        ne.refresh_await = 0;
        ne.refresh_req_n = 0;
        ne.refresh_req_gen = 0;
        ne.hook_wait = 0;
        ne.hook_rec = 0;
        ne.hook_deadline = 0;
        ne.cache_rec = 0;
        ne.nstream_watch = 0;
        memset(ne.stream_hash, 0, sizeof ne.stream_hash);
        ne.auth_stopped = 0;
        ne.backoff = 0;
        ne.last_refresh = now;
        ne.play_rec = ne.play_ms = ne.last_scrobble = 0;
        ne.last_now = now;
        ne.reported = 0;
        ne.nlikes = 0;
    } else {
        ne_unlock();
        free(combined);
        return NE_QUEUE_BUSY;
    }
    for (int i = 0; i < n; ++i) {
        ne_slot_t *s = &combined[oldn + (unsigned)i];
        unsigned long long key;
        s->liked = (unsigned char)(like_key(s->song_id, &key) && like_set_has_locked(key) ? 1 : 0);
    }
    ne_unlock();
    ne_timer_update();
    return UPNEXT_ADDED;
}

/* Issue the next batch of up-to-NE_BATCH URLs for the pending queue add: 0 sent, 1 all ready, <0 mapped error. */
static int queue_issue_batch(void) {
    char idbuf[NE_BATCH][NE_ID];
    const char *ids[NE_BATCH];
    unsigned short idx[NE_BATCH];
    int cnt = 0;
    unsigned gen = 0;
    ne_lock();
    if (!ne.qpend.active || !ne.qpend.slots) {
        ne_unlock();
        return NE_QUEUE_FAILED;
    }
    for (int i = 0; i < ne.qpend.n && cnt < NE_BATCH; ++i) {
        ne_slot_t *s = &ne.qpend.slots[i];
        if (!s->need_url || s->url_done) continue;
        nl_copy(idbuf[cnt], NE_ID, s->song_id, n_len(s->song_id));
        ids[cnt] = idbuf[cnt];
        idx[cnt] = (unsigned short)i;
        cnt++;
    }
    if (!cnt) {
        ne_unlock();
        return 1;
    }
    for (int i = 0; i < cnt; ++i) ne.qpend.req_idx[i] = idx[i];
    ne.qpend.req_n = cnt;
    gen = ++ne.req_seq;
    if (!gen) gen = ++ne.req_seq;
    ne.qpend.await_gen = gen;
    ne_unlock();
    int r = ne_api_urls(ids, cnt, ne_quality_get(), gen);
    if (r != NE_OK) return queue_api_code(r);
    return 0;
}

/* The refusals/guard/queue checks applied while a queue-add URL request is pending; 0 when still valid. */
static int queue_pending_state(void) {
    int r = ne_queue_refusal();
    if (r) return r;
    void *q = *(void **)PLAY_QUEUE;
    int pos = mclGetPlayPos();
    unsigned qs = q ? deque_size(q) : 0;
    ne_lock();
    int active = ne.qpend.active;
    void *playq = ne.qpend.playq;
    unsigned auth = ne.qpend.auth;
    ne_unlock();
    if (!active) return 0;
    if (q != playq || !qs || pos < 0 || (unsigned)pos >= qs) return NE_QUEUE_FAILED;
    if (ne_auth_gen() != auth) return NE_QUEUE_FAILED;
    int g = ne_api_guard();
    if (g != NE_OK) return queue_api_code(g);
    return 0;
}

static void queue_pending_cancel_result(int code) {
    ne_lock();
    if (ne.qpend.active) {
        int after = ne.qpend.after;
        qpend_free_locked();
        ne.qres_code = code;
        ne.qres_after = after;
    }
    ne_unlock();
}

int ne_queue_take_result(int *after) {
    ne_lock();
    int code = ne.qres_code, af = ne.qres_after;
    if (code) ne.qres_code = 0, ne.qres_after = 0;
    ne_unlock();
    if (after) *after = code ? af : 0;
    return code;
}

void ne_queue_cancel(void) {
    ne_lock();
    if (ne.qpend.active) qpend_free_locked();
    ne.qres_code = 0;
    ne.qres_after = 0;
    ne_unlock();
    ne_timer_update();
}

/* Play Next (after == 0) / Play After (after != 0) for NetEase rows: cached rows insert synchronously into the playing
 * queue; rows with any uncached song use one pending URL request at a time. No active playing queue starts the rows. */
int ne_queue_add(const ne_row_t *rows, int n, int after) {
    if (!rows || n <= 0) return UPNEXT_EMPTY;
    ne_browse_sync();
    int ref = ne_queue_refusal();
    if (ref) return ref;
    void *playq = *(void **)PLAY_QUEUE;
    unsigned qsize = playq ? deque_size(playq) : 0;
    int pos = mclGetPlayPos();
    if (!qsize || pos < 0 || (unsigned)pos >= qsize) {
        int r = ne_play_start(rows, n, 0, 0);
        return r == 0 ? UPNEXT_STARTED : UPNEXT_EMPTY;
    }
    if (!m1_card_mounted()) return UPNEXT_MISSING;
    if (n > NE_QUEUE_MAX) return UPNEXT_FULL;
    if (qsize + (unsigned)n > 1000) return UPNEXT_FULL;
    for (int i = 0; i < n; ++i)
        if (!rows[i].id[0]) return UPNEXT_EMPTY;
    ne_lock();
    if (ne.prep.active || ne.qpend.active) {
        ne_unlock();
        return NE_QUEUE_BUSY;
    }
    unsigned oldn = ne.active && ne.slots ? (unsigned)ne.nslots : 0;
    if (oldn + (unsigned)n > NE_QUEUE_MAX) {
        ne_unlock();
        return UPNEXT_FULL;
    }
    ne_unlock();
    ne_slot_t *news = (ne_slot_t *)calloc((unsigned)n, sizeof *news);
    if (!news) return UPNEXT_MEMORY;
    int uncached = 0;
    for (int i = 0; i < n; ++i) {
        if (queue_slot_from_row(&news[i], &rows[i]))
            news[i].url_done = 1;
        else {
            news[i].need_url = 1;
            news[i].has_url = 0;
            news[i].url_done = 0;
            news[i].local = 0;
            news[i].cached = 0;
            uncached++;
        }
    }
    if (uncached) {
        int g = ne_api_guard();
        if (g != NE_OK) {
            free(news);
            return queue_api_code(g);
        }
        ne_lock();
        if (ne.prep.active || ne.qpend.active) {
            ne_unlock();
            free(news);
            return NE_QUEUE_BUSY;
        }
        ne.qpend.active = 1;
        ne.qpend.after = after ? 1 : 0;
        ne.qpend.n = n;
        ne.qpend.auth = ne_auth_gen();
        ne.qpend.gen = ne.gen;
        ne.qpend.playq = playq;
        ne.qpend.slots = news;
        ne.qpend.await_gen = 0;
        ne.qpend.req_n = 0;
        ne.qres_code = 0;
        ne.qres_after = 0;
        ne_unlock();
        int ir = queue_issue_batch();
        if (ir < 0) {
            ne_lock();
            if (ne.qpend.active) qpend_free_locked();
            ne_unlock();
            ne_timer_update();
            return ir;
        }
        if (ir > 0) {
            ne_lock();
            if (ne.qpend.active) qpend_free_locked();
            ne_unlock();
            ne_timer_update();
            return NE_QUEUE_FAILED;
        }
        ne_timer_update();
        return NE_QUEUE_PENDING;
    }
    int idle = 0;
    int r = queue_insert_slots(news, n, after, &idle);
    if (idle) {
        int sr = ne_play_start(rows, n, 0, 0);
        return sr == 0 ? UPNEXT_STARTED : UPNEXT_EMPTY;
    }
    return r;
}

static void prep_maybe_finish(unsigned now) {
    ne_prep_t *p = &ne.prep;
    if (!p->active || !p->slots) return;
    prep_finish(now);
}

static void process_urls_result(ne_result_t *r, unsigned now) {
    if (ne.qpend.active && r->gen == ne.qpend.await_gen) {
        int code = 0, after = 0;
        ne_lock();
        if (!ne.qpend.active || r->gen != ne.qpend.await_gen) {
            ne_unlock();
            return;
        }
        after = ne.qpend.after;
        ne.qpend.await_gen = 0;
        if (r->code != NE_OK)
            code = queue_api_code(r->code);
        else if (r->nurls <= 0 || r->nurls < ne.qpend.req_n)
            code = NE_QUEUE_FAILED;
        else {
            for (int i = 0; i < ne.qpend.req_n && !code; ++i) {
                unsigned idx = ne.qpend.req_idx[i];
                if (!ne.qpend.slots || idx >= (unsigned)ne.qpend.n) {
                    code = NE_QUEUE_FAILED;
                    break;
                }
                ne_slot_t *s = &ne.qpend.slots[idx];
                ne_url_t *u = &r->urls[i];
                if (!u->valid || u->trial || !u->url[0] || !nl_same(u->id, s->song_id)) {
                    code = NE_QUEUE_FAILED;
                    break;
                }
                nl_copy(s->url, sizeof s->url, u->url, n_len(u->url));
                nl_copy(s->level, sizeof s->level, u->level, n_len(u->level));
                nl_copy(s->type, sizeof s->type, u->type, n_len(u->type));
                s->size = u->size;
                s->expi_sec = u->expi_sec ? u->expi_sec : 1200;
                s->resolved_ms = now;
                s->has_url = 1;
                s->url_done = 1;
                s->need_url = 0;
                s->local = 0;
                s->cached = 0;
            }
        }
        if (code) {
            qpend_free_locked();
            ne.qres_code = code;
            ne.qres_after = after;
            ne_unlock();
            ne_timer_update();
            return;
        }
        ne_unlock();
        int st = queue_pending_state();
        if (st) {
            queue_pending_cancel_result(st);
            ne_timer_update();
            return;
        }
        int more = 0;
        ne_lock();
        if (ne.qpend.active && ne.qpend.slots)
            for (int i = 0; i < ne.qpend.n; ++i)
                if (ne.qpend.slots[i].need_url && !ne.qpend.slots[i].url_done) {
                    more = 1;
                    break;
                }
        ne_unlock();
        if (more) {
            int ir = queue_issue_batch();
            if (ir < 0) queue_pending_cancel_result(ir);
            ne_timer_update();
            return;
        }
        void *q = *(void **)PLAY_QUEUE;
        int pos = mclGetPlayPos();
        unsigned qs = q ? deque_size(q) : 0;
        ne_lock();
        if (!ne.qpend.active || ne.qpend.await_gen) {
            ne_unlock();
            return;
        }
        ne_slot_t *slots = ne.qpend.slots;
        int n = ne.qpend.n;
        int af = ne.qpend.after;
        memset(&ne.qpend, 0, sizeof ne.qpend);
        ne_unlock();
        if (!qs || pos < 0 || (unsigned)pos >= qs) {
            free(slots);
            ne_lock();
            ne.qres_code = NE_QUEUE_FAILED;
            ne.qres_after = af;
            ne_unlock();
            ne_timer_update();
            return;
        }
        if (qs + (unsigned)n > 1000) {
            free(slots);
            ne_lock();
            ne.qres_code = UPNEXT_FULL;
            ne.qres_after = af;
            ne_unlock();
            ne_timer_update();
            return;
        }
        int idle = 0;
        int res = queue_insert_slots(slots, n, af, &idle);
        if (idle) res = NE_QUEUE_FAILED;
        ne_lock();
        ne.qres_code = res;
        ne.qres_after = af;
        ne_unlock();
        ne_timer_update();
        return;
    }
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
            }
        }
        int more = 0;
        for (unsigned i = 0; i < p->n_candidates && i < NE_PREFETCH; ++i)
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
            char sid[NE_ID];
            nl_copy(sid, sizeof sid, ne.likes[i].song_id, n_len(ne.likes[i].song_id));
            if (!sid[0]) {
                ne_slot_t *s = slot_of(ne.likes[i].rec_id);
                if (s) nl_copy(sid, sizeof sid, s->song_id, n_len(s->song_id));
            }
            if (fail && sid[0]) like_apply_locked(sid, ne.likes[i].old);
            for (int k = i + 1; k < ne.nlikes; ++k) ne.likes[k - 1] = ne.likes[k];
            ne.nlikes--;
            found = 1;
            break;
        }
    if (!found)
        for (int i = 0; i < ne.nblikes; ++i)
            if (ne.blikes[i].gen == r->gen) {
                if (fail) like_apply_locked(ne.blikes[i].song_id, ne.blikes[i].old);
                for (int k = i + 1; k < ne.nblikes; ++k) ne.blikes[k - 1] = ne.blikes[k];
                ne.nblikes--;
                found = 1;
                break;
            }
    ne_unlock();
    if (fail && found && !like_quiet) toast_key("Try Again");
}

static void process_likes_result(ne_result_t *r) {
    ne_browse_sync();
    unsigned now = (unsigned)time_now_ms();
    ne_lock();
    if (ne.likes_pending && r->gen == ne.likes_req_gen && ne.likes_auth == ne.auth_gen_seen) {
        ne.likes_pending = 0;
        ne.likes_req_ms = 0;
        if (r->code != NE_OK) {
            ne.likes_retry_ms = now + NE_LIKES_RETRY_MS;
        } else if (ne.likes_req_seq != ne.like_edit_seq) {
            ne.likes_retry_ms = now;
        } else if (ne.liked_set) {
            memset(ne.liked_set, 0, NE_LIKES_TABLE * sizeof *ne.liked_set);
            int n = r->nlikes;
            if (n > NE_LIKES_SET_MAX) n = NE_LIKES_SET_MAX;
            if (n < 0) n = 0;
            ne.likes_partial = n >= NE_LIKES_SET_MAX ? 1u : 0u;
            for (int i = 0; i < n; ++i)
                if (r->likes[i]) like_set_put_locked(r->likes[i], 1);
            ne.likes_loaded = 1;
            ne.likes_retry_ms = 0;
            if (ne.active && ne.slots)
                for (int i = 0; i < ne.nslots; ++i) {
                    unsigned long long key;
                    ne.slots[i].liked =
                        (unsigned char)(like_key(ne.slots[i].song_id, &key) && like_set_has_locked(key) ? 1 : 0);
                }
            ne.likes_ver++;
        } else
            ne.likes_retry_ms = now;
    }
    ne_unlock();
}

static void apply_pending(unsigned now, int *jump_idx) {
    for (int done = 0; done < NE_APPLY_MAX; ++done) {
        ne_pending_t pe;
        int have = 0, hook_remove = 0, hook_idx = -1;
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
            if (pe.remove && ne.hook_wait && ne.hook_rec == pe.rec_id) {
                hook_remove = 1;
                hook_idx = find_rec_idx_locked(pe.rec_id);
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
            if (hook_remove) {
                ne.hook_wait = 0;
                ne.hook_deadline = 0;
                ne.hook_rec = 0;
                if (rr == 0) {
                    void *q = *(void **)PLAY_QUEUE;
                    unsigned n = q ? deque_size(q) : 0;
                    if (n > 1000) n = 1000;
                    for (unsigned i = hook_idx >= 0 ? (unsigned)hook_idx : 0; i < n; ++i) {
                        void *rec = deque_at(q, i);
                        if (!rec) continue;
                        unsigned id = unsigned_at(rec, REC_ID);
                        ne_slot_t *ns = slot_of(id);
                        if (!ns) continue;
                        if (slot_fresh_locked(ns, now)) {
                            *jump_idx = (int)i;
                            break;
                        }
                        ne.hook_rec = id;
                        ne.hook_wait = 1;
                        ne.hook_deadline = now + NE_HOOK_MS;
                        ne.last_refresh = 0;
                        ne.backoff = 0;
                        break;
                    }
                }
                ne_unlock();
                return;
            }
            ne_unlock();
        } else {
            char new_name[NE_TITLE + 16];
            int have_name = 0;
            ne_lock();
            ne_slot_t *s0 = slot_of(pe.rec_id);
            if (s0) {
                prep_build_name(new_name, sizeof new_name, s0, pe.u.type);
                have_name = 1;
            }
            ne_unlock();
            int rr = have_name ? pod_queue_replace_netease((int)pe.rec_id, pe.u.url, new_name)
                               : pod_queue_replace_path((int)pe.rec_id, pe.u.url);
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
    unsigned window = m1_screen_lit() ? NE_PREFETCH : NE_PREFETCH_DARK;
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
    int pos = mclGetPlayPos(), playing = mclGetPlayStatus() == 2, hook = ne.hook_wait != 0;
    if (!q || pos < 0 || (!playing && !hook)) {
        ne_unlock();
        return;
    }
    unsigned n = deque_size(q);
    if (n > 1000) n = 1000;
    if (hook) {
        ne_slot_t *hs = slot_of(ne.hook_rec);
        if (hs && slot_url_missing_locked(hs, now)) cand[ncand++] = hs->rec_id;
    }
    if (playing) {
        unsigned first = (unsigned)pos + 1, last = first + window;
        if (last > n) last = n;
        for (unsigned i = first; i < last && ncand < NE_BATCH; ++i) {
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

int ne_liked(const char *song_id) {
    unsigned long long key;
    if (!like_key(song_id, &key)) return 0;
    ne_browse_sync();
    ne_lock();
    int r = like_set_has_locked(key);
    ne_unlock();
    return r;
}

int ne_likes_ready(void) {
    ne_browse_sync();
    ne_lock();
    int r = ne.likes_loaded && !ne.likes_partial && ne.likes_auth == ne.auth_gen_seen;
    ne_unlock();
    return r;
}

unsigned ne_likes_gen(void) {
    ne_lock();
    unsigned g = ne.likes_ver;
    ne_unlock();
    return g;
}

static int ne_uid_ok(const char *s) {
    if (!s || !s[0]) return 0;
    for (unsigned i = 0; s[i]; ++i) {
        unsigned char c = (unsigned char)s[i];
        if (i + 1 >= NE_ID) return 0;
        if (!((c >= '0' && c <= '9') || (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || c == '_' || c == '-'))
            return 0;
    }
    return 1;
}

void ne_likes_need(const char *uid) {
    ne_browse_sync();
    if (!ne_uid_ok(uid)) return;
    unsigned now = (unsigned)time_now_ms();
    if (home_off()) {
        ne_lock();
        if (ne.likes_pending) {
            ne.likes_pending = 0;
            ne.likes_req_ms = 0;
            ne.likes_retry_ms = now;
        }
        ne_unlock();
        return;
    }
    unsigned gen = 0;
    int send = 0;
    ne_lock();
    if (ne.likes_uid[0] && strcmp(ne.likes_uid, uid) != 0) like_reset_locked();
    if (ne.likes_pending && (int)(now - ne.likes_req_ms) > (int)NE_LIKES_REQ_TIMEOUT_MS) {
        /* a dropped/killed request (for example the kill switch cleared the API queue) must not block the fetch forever */
        ne.likes_pending = 0;
        ne.likes_req_ms = 0;
        ne.likes_retry_ms = now;
    }
    if (!ne.likes_loaded && !ne.likes_pending && ne.nlikes + ne.nblikes == 0 &&
        (!ne.likes_retry_ms || (int)(now - ne.likes_retry_ms) >= 0)) {
        if (!ne.liked_set) ne.liked_set = (unsigned long long *)calloc(NE_LIKES_TABLE, sizeof *ne.liked_set);
        if (ne.liked_set) {
            nl_copy(ne.likes_uid, sizeof ne.likes_uid, uid, n_len(uid));
            ne.likes_auth = ne.auth_gen_seen;
            ne.likes_pending = 1;
            ne.likes_req_ms = now;
            ne.likes_req_seq = ne.like_edit_seq;
            gen = ++ne.req_seq;
            ne.likes_req_gen = gen;
            send = 1;
        }
    }
    ne_unlock();
    if (!send) return;
    int r = ne_api_likes(uid, gen);
    if (r != NE_OK) {
        ne_lock();
        if (ne.likes_pending && ne.likes_req_gen == gen) {
            ne.likes_pending = 0;
            ne.likes_req_ms = 0;
            ne.likes_retry_ms = (unsigned)time_now_ms() + NE_LIKES_RETRY_MS;
        }
        ne_unlock();
    }
}

int ne_rec_liked(void *rec) {
    if (!rec) return 0;
    unsigned id = unsigned_at(rec, REC_ID);
    if (id == NE_LIKE_REC_ID) {
        const char *song = like_song(rec);
        if (!song) return 0;
        ne_browse_sync();
        ne_lock();
        int r = -1;
        for (int i = 0; i < ne.nbrowse; ++i)
            if (!strcmp(ne.browse[i].song_id, song)) {
                r = ne.browse[i].liked;
                break;
            }
        if (r < 0) {
            unsigned long long key;
            r = like_key(song, &key) ? like_set_has_locked(key) : 0;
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
    unsigned long long key;
    int valid = like_key(sid, &key);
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
    if (valid && !ne.liked_set) ne.liked_set = (unsigned long long *)calloc(NE_LIKES_TABLE, sizeof *ne.liked_set);
    unsigned char old = valid && ne.liked_set ? (unsigned char)like_set_has_locked(key) : ne.browse[idx].liked;
    unsigned char want = (unsigned char)!old;
    ne.like_edit_seq++;
    like_apply_locked(sid, want);
    unsigned gen = ++ne.req_seq;
    ne_unlock();
    int r = ne_api_like(sid, want ? 1 : 0, gen);
    if (r != NE_OK) {
        ne_lock();
        like_apply_locked(sid, old);
        ne_unlock();
        if (!like_quiet) toast_key("Try Again");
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

int ne_like_pending(void) {
    ne_browse_sync();
    ne_lock();
    int n = ne.nlikes + ne.nblikes;
    ne_unlock();
    return n;
}

void ne_like_quiet(int on) {
    ne_lock();
    like_quiet = on ? 1 : 0;
    ne_unlock();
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
    nl_copy(song, sizeof song, s->song_id, n_len(s->song_id));
    unsigned long long key;
    if (like_key(song, &key) && !ne.liked_set)
        ne.liked_set = (unsigned long long *)calloc(NE_LIKES_TABLE, sizeof *ne.liked_set);
    ne.like_edit_seq++;
    like_apply_locked(song, want);
    gen = ++ne.req_seq;
    ne_unlock();
    int r = ne_api_like(song, want ? 1 : 0, gen);
    if (r != NE_OK) {
        ne_lock();
        like_apply_locked(song, old);
        ne_unlock();
        if (!like_quiet) toast_key("Try Again");
        return -1;
    }
    ne_lock();
    s = slot_of(id);
    if (s && ne.nlikes < NE_LIKES_MAX) {
        ne.likes[ne.nlikes].gen = gen;
        ne.likes[ne.nlikes].rec_id = id;
        nl_copy(ne.likes[ne.nlikes].song_id, NE_ID, song, n_len(song));
        ne.likes[ne.nlikes].old = old;
        ne.likes[ne.nlikes].browse = 0;
        ne.nlikes++;
        n = (int)s->liked;
    } else
        n = want ? 1 : 0;
    ne_unlock();
    return n;
}

void ne_likes_forget(const char *const *ids, int n) {
    if (!ids || n <= 0) return;
    ne_browse_sync();
    ne_lock();
    for (int i = 0; i < n; ++i)
        if (ids[i] && ids[i][0]) like_apply_locked(ids[i], 0);
    ne_unlock();
}

int ne_start_playqueue(int idx) {
    unsigned old_await = 0;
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
    if (slot_fresh_locked(s, now)) {
        ne_unlock();
        return stock_start_playqueue_trampoline(idx);
    }
    s->dirty = 1;
    s->queued = 0;
    ne.hook_gen++;
    ne.hook_rec = id;
    ne.hook_wait = 1;
    ne.hook_deadline = now + NE_HOOK_MS;
    ne.last_refresh = 0;
    ne.backoff = 0;
    old_await = ne.refresh_await;
    if (old_await) {
        for (unsigned i = 0; i < ne.refresh_req_n && i < NE_BATCH; ++i) {
            ne_slot_t *rs = slot_of(ne.refresh_req_rec[i]);
            if (rs) rs->queued = 0;
        }
        ne.refresh_await = 0;
        ne.refresh_req_n = 0;
        ne.refresh_req_gen = 0;
    }
    ne_unlock();
    if (old_await) ne_api_drop(NE_KIND_URLS, old_await);
    ne_timer_update();
    return 1;
}

void ne_play_cache_dropped(const char *song_id) {
    if (!song_id || !song_id[0]) return;
    ne_lock();
    if (ne.active && ne.slots) {
        for (int i = 0; i < ne.nslots; ++i) {
            ne_slot_t *s = &ne.slots[i];
            if (!nl_same(s->song_id, song_id)) continue;
            if (s->local || s->cached) {
                s->local = 0;
                s->cached = 0;
                s->has_url = 0;
                s->need_url = s->song_id[0] != 0;
                s->dirty = 1;
                s->queued = 0;
                s->url[0] = 0;
                if (ne.cache_rec == s->rec_id) ne.cache_rec = 0;
            }
        }
    }
    ne_unlock();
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
    m->size = s->size;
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
    (void)now;
    unsigned cur_rec = rec_id_at(*(void **)PLAY_QUEUE, mclGetPlayPos());
    char cur_sid[NE_ID];
    int touch = 0;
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
    }
    ne_unlock();
    if (touch) ne_cache_touch_lazy(cur_sid);
}

/* Dark playback caches the current song's lyrics and its offline cover without waiting for a visible page. */
static void cache_dark_tick(void) {
    if (m1_screen_lit() || mclGetPlayStatus() != 2 || ne_cache_mode() == NE_CACHE_OFF) return;
    void *rec = cc_playing();
    if (!rec || !ne_rec_ours(rec)) return;
    ne_lyric_request_current();
    char art[NE_ART], path[96];
    art[0] = 0;
    ne_lock();
    ne_slot_t *s = slot_of(unsigned_at(rec, REC_ID));
    if (s && s->art[0]) nl_copy(art, sizeof art, s->art, n_len(s->art));
    ne_unlock();
    if (art[0]) (void)ne_cached_cover_get(art, path, sizeof path);
}

static void stream_watch_drop_locked(unsigned rec) {
    int i;
    for (i = 0; i < ne.nstream_watch; ++i)
        if (ne.stream_watch[i] == rec) break;
    if (i >= ne.nstream_watch) return;
    for (; i + 1 < ne.nstream_watch; ++i) {
        ne.stream_watch[i] = ne.stream_watch[i + 1];
        ne.stream_hash[i] = ne.stream_hash[i + 1];
        ne.stream_tries[i] = ne.stream_tries[i + 1];
    }
    ne.nstream_watch--;
    ne.stream_watch[ne.nstream_watch] = 0;
    ne.stream_hash[ne.nstream_watch] = 0;
    ne.stream_tries[ne.nstream_watch] = 0;
}

static int stream_watch_retry_locked(unsigned rec) {
    for (int i = 0; i < ne.nstream_watch; ++i)
        if (ne.stream_watch[i] == rec) {
            if (ne.stream_tries[i] < 255) ++ne.stream_tries[i];
            return ne.stream_tries[i];
        }
    return 255;
}

static void stream_discard(const char *part, const char *done_path) {
    int fd = open(part, O_RDONLY, 0);
    long sz = fd >= 0 ? lseek(fd, 0, 2) : -1;
    if (fd >= 0) close(fd);
    int gone = unlink(part) == 0 || access(part, F_OK) != 0;
    if (done_path) unlink(done_path);
    if (gone && sz > 0) {
        unsigned long long n = (unsigned long long)sz;
        ne_stream_budget_add(n > STREAMTAP_TOTAL_MAX ? STREAMTAP_TOTAL_MAX : (unsigned)n);
    }
}

typedef struct {
    unsigned rec, hash;
    int keep;
} stream_item_t;

/* Watch the current/next While Playing queue slots and adopt completed hciplayer stream files into the cache. */
static void stream_tick(unsigned now) {
    (void)now;
    unsigned gen = ne_stream_gen();
    if (!gen || ne_cache_mode() != NE_CACHE_BACKGROUND || home_off() || !m1_card_mounted() || ne_radio_active()) {
        if (gen) ne_stream_disable();
        ne_lock();
        ne.nstream_watch = 0;
        memset(ne.stream_hash, 0, sizeof ne.stream_hash);
        memset(ne.stream_tries, 0, sizeof ne.stream_tries);
        ne_unlock();
        return;
    }
    void *q = *(void **)PLAY_QUEUE;
    int pos = mclGetPlayPos();
    unsigned cur = rec_id_at(q, pos), nxt = rec_id_at(q, pos + 1);
    stream_item_t items[8];
    int n = 0;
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
        }
        if (at < 0) continue;
        if (ne.stream_watch[at] && n < 8) {
            /* Evicted entries are still processed this tick (adopted on done or discarded) so their files never
             * become orphans. */
            items[n].rec = ne.stream_watch[at];
            items[n].hash = ne.stream_hash[at];
            items[n].keep = 0;
            ++n;
        }
        ne.stream_watch[at] = rec;
        ne.stream_hash[at] = st_url_hash(s->url);
        ne.stream_tries[at] = 0;
        keep[at] = 1;
    }
    for (int i = 0; i < ne.nstream_watch; ++i)
        if (ne.stream_watch[i] && n < 8) {
            items[n].rec = ne.stream_watch[i];
            items[n].hash = ne.stream_hash[i];
            items[n].keep = keep[i];
            ++n;
        }
    ne_unlock();
    for (int i = 0; i < n; ++i) {
        unsigned rec = items[i].rec, hash = items[i].hash;
        int is_keep = items[i].keep;
        char url[NE_URL_MAX], part[sizeof(STREAMTAP_DIR) + 48], done_path[sizeof(STREAMTAP_DIR) + 48];
        ne_cache_ent_t meta;
        int drop = 0, have = 0, paths = 0;
        url[0] = 0;
        ne_lock();
        ne_slot_t *s = ne.active ? slot_of(rec) : (ne_slot_t *)0;
        if (s && !s->local && !s->cached && s->has_url && s->url[0]) {
            cache_meta_from_slot(s, &meta);
            nl_copy(url, sizeof url, s->url, n_len(s->url));
            have = 1;
        }
        ne_unlock();
        paths = st_stream_path(part, sizeof part, hash, gen, 0) &&
                st_stream_path(done_path, sizeof done_path, hash, gen, 1);
        if (!have) {
            if (paths) stream_discard(part, done_path);
            drop = 1;
        } else if (st_url_hash(url) != hash) {
            /* The slot's URL changed: clean the old stream files and follow the new URL while the slot is kept. */
            if (paths) stream_discard(part, done_path);
            paths = 0;
            if (!is_keep) {
                drop = 1;
            } else {
                unsigned nh = st_url_hash(url);
                int found = 0;
                ne_lock();
                for (int k = 0; k < ne.nstream_watch; ++k)
                    if (ne.stream_watch[k] == rec && ne.stream_hash[k] == hash) {
                        ne.stream_hash[k] = nh;
                        ne.stream_tries[k] = 0;
                        found = 1;
                        break;
                    }
                ne_unlock();
                if (!found) {
                    drop = 1;
                } else {
                    hash = nh;
                    paths = st_stream_path(part, sizeof part, hash, gen, 0) &&
                            st_stream_path(done_path, sizeof done_path, hash, gen, 1);
                }
            }
        }
        if (!drop && have && ne_cache_index_unreadable()) continue;
        if (!drop && have && paths) {
            /* .done marks a complete EOF stream: adopt it even after auto-next made the slot non-keep (playback can
             * advance before the next UI tick). Only a non-keep .part without .done is an incomplete skipped stream. */
            if (access(done_path, F_OK) == 0) {
                unsigned got = 0;
                char *raw = m1_read_file(done_path, (unsigned)sizeof(streamtap_done_t) + 1u, &got);
                int tries = 0;
                if (!raw || got != sizeof(streamtap_done_t)) {
                    /* The player may still be writing the completion record: wait a few ticks before cleaning. */
                    if (raw) free(raw);
                    ne_lock();
                    tries = stream_watch_retry_locked(rec);
                    ne_unlock();
                    if (tries < 5) continue;
                }
                int ok = 0;
                streamtap_done_t done;
                if (tries == 0) {
                    memcpy(&done, raw, sizeof done);
                    free(raw);
                    ok = 1;
                    for (unsigned k = 0; k < sizeof done.magic; ++k)
                        if (done.magic[k] != STREAMTAP_DONE_MAGIC[k]) {
                            ok = 0;
                            break;
                        }
                    if (ok && done.gen != gen) ok = 0;
                }
                if (ok)
                    ne_cache_adopt_stream(&meta, url, &done, part, done_path);
                else
                    stream_discard(part, done_path);
                drop = 1;
            } else if (!is_keep) {
                stream_discard(part, done_path);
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

int ne_play_timer_active(void) {
    ne_lock();
    int on = ne.timer != 0;
    ne_unlock();
    return on;
}

void ne_play_step(unsigned now_ms) { ne_play_step_inner(now_ms); }

static void ne_play_step_inner(unsigned now_ms) {
    ne_browse_sync();
    if (ne.qpend.active) {
        int st = queue_pending_state();
        if (st) queue_pending_cancel_result(st);
    }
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
    while (ne_api_take_kind(NE_KIND_LIKES, &r)) {
        process_likes_result(&r);
        ne_result_free(&r);
    }
    while (ne_api_take_kind(NE_KIND_SCROBBLE, &r)) ne_result_free(&r);

    if (ne.prep.active && prep_stolen(&ne.prep)) {
        ne_lock();
        int keep_stream = ne.active && ne.slots != 0;
        if (ne.prep.active) prep_clear_locked();
        ne_unlock();
        if (!keep_stream) ne_cache_cancel();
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
    stream_tick(now_ms);
    char saved_id[NE_ID];
    if (ne_cache_take_saved(saved_id, sizeof saved_id) && ne_cache_mode() != NE_CACHE_OFF)
        cache_slot_from_cache(saved_id);
    cache_play_tick(now_ms);
    ne_cache_flush(now_ms, 0);
    cache_dark_tick();
    ne_lyric_step(now_ms);
    int active = ne.active;
    char scrob_song[NE_ID];
    unsigned scrob_gen = 0;
    if (active) scrobble_tick(now_ms, scrob_song, &scrob_gen);
    if (scrob_gen && scrob_song[0]) ne_api_scrobble(scrob_song, scrob_gen);
    int do_jump = 0, timeout = 0, jump_idx = -1;
    if (active) apply_pending(now_ms, &jump_idx);
    if (jump_idx >= 0) do_jump = 1;
    ne_lock();
    if (ne.hook_wait) {
        ne_slot_t *s = slot_of(ne.hook_rec);
        if (!ne.active || !s) {
            ne.hook_wait = 0;
            ne.hook_deadline = 0;
        } else if (slot_fresh_locked(s, now_ms)) {
            int idx = find_rec_idx_locked(s->rec_id);
            ne.hook_wait = 0;
            if (idx >= 0) {
                do_jump = 1;
                jump_idx = idx;
            }
        } else if (ne.hook_deadline && (int)(now_ms - ne.hook_deadline) >= 0) {
            ne.hook_wait = 0;
            timeout = 1;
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
