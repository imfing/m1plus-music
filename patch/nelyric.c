/* NetEase Cloud Music synced lyrics (patch/nelyric.h, docs/modules/netease.md "Lyrics"): the playing NetEase record's song id drives one
 * asynchronous lyric request through patch/neapi.c; the worker parses the LRC and writes CARD_DIR/ne-lyrics/<hash8>.lrc atomically with a UTF-8
 * BOM. Hook 49 in patch/lyrics.c points the stock local .lrc reader at that file; when a fetched result arrives for the playing track, this
 * module calls stock mclLoadExLyric, sets force_refreshflag and calls ly_reload so the existing lyrics engine reads the rebuilt rows. */
#include "offsets.inc"
#include "stock.h"
#include "home.h"
#include "common.h"
#include "fnv.h"
#include "covercache.h"
#include "neapi.h"
#include "neplay.h"
#include "nelyric.h"
#include "lyrics.h"

#define NE_LYRIC_RETRY_MS 5000u
#define NE_LYRIC_RETRY_MAX 60000u
#define NE_LYRIC_KEEP 2048 /* same entry limit as the NetEase audio cache */
#define NE_LYRIC_TOTAL (128u << 20)
#define NE_LYRIC_SCAN (NE_LYRIC_KEEP + 1)

static struct {
    char song_id[NE_ID];
    unsigned req_gen, seq, retry_at, wait_check;
    int state; /* 0 none/new, 1 waiting for the worker, 2 done (cached or no lyrics), 3 retry after an error */
    int fails;
} nl __attribute__((section(".scratch")));

/* The song whose lyrics were asked for (hook 49 access or the visible lyrics page); others are not fetched. */
static char lyric_want_id[NE_ID] __attribute__((section(".scratch")));

static void lyric_want(const char *song_id) {
    unsigned n = 0;
    if (!song_id) return;
    while (song_id[n] && n + 1 < sizeof lyric_want_id) lyric_want_id[n] = song_id[n], ++n;
    lyric_want_id[n] = 0;
}

void ne_lyric_request_current(void) {
    void *rec = cc_playing();
    char sid[NE_ID];
    if (rec && ne_rec_ours(rec) && ne_rec_song_id(rec, sid, sizeof sid)) lyric_want(sid);
}

void ne_lyric_clear_want(void) { lyric_want_id[0] = 0; }

typedef struct {
    char name[64];
    unsigned mt, ns, sz;
} lyric_ent_t;

void ne_lyric_cache_path(const char *song_id, char *path, unsigned cap) {
    unsigned h = m1_fnv(FNV_SEED, song_id ? song_id : "");
    snprintf(path, cap, NE_LYRIC_DIR "/%08x.lrc", h);
}

int ne_lyric_cache_exists(const char *song_id) {
    if (!song_id || !song_id[0] || !m1_card_mounted()) return 0;
    char path[80];
    ne_lyric_cache_path(song_id, path, sizeof path);
    return access(path, F_OK) == 0;
}

int ne_lyric_access(void *rec, char *path, unsigned cap) {
    char sid[NE_ID], p[80];
    if (!rec || !path || !cap || !ne_rec_ours(rec) || !ne_rec_song_id(rec, sid, sizeof sid)) return 0;
    lyric_want(sid);
    if (!ne_lyric_cache_exists(sid)) return 0;
    ne_lyric_cache_path(sid, p, sizeof p);
    unsigned n = 0;
    while (p[n]) ++n;
    if (n + 1 > cap) return 0;
    memcpy(path, p, n + 1);
    return 1;
}

static unsigned lyric_backoff(int fails) {
    if (fails <= 1) return NE_LYRIC_RETRY_MS;
    if (fails == 2) return 15000u;
    return NE_LYRIC_RETRY_MAX;
}

static void lyric_reset(void) {
    unsigned seq = nl.seq;
    memset(&nl, 0, sizeof nl);
    nl.seq = seq;
}

static void lyric_clear_wait(void) {
    if (nl.state == 1 && nl.req_gen) ne_api_drop(NE_KIND_LYRIC, nl.req_gen);
    nl.req_gen = 0;
}

static void lyric_reload_if_current(const char *sid) {
    void *rec = cc_playing();
    char now[NE_ID];
    if (!rec || !ne_rec_ours(rec) || !ne_rec_song_id(rec, now, sizeof now) || strcmp(now, sid)) return;
    mclLoadExLyric();
    *(unsigned char *)FORCE_REFRESH = 1;
    ly_reload();
}

void ne_lyric_step(unsigned now_ms) {
    char cur[NE_ID];
    cur[0] = 0;
    {
        void *rec0 = cc_playing();
        if (rec0 && ne_rec_ours(rec0)) ne_rec_song_id(rec0, cur, sizeof cur);
    }
    ne_result_t r;
    while (ne_api_take_kind(NE_KIND_LYRIC, &r)) {
        int matched = nl.state == 1 && r.gen == nl.req_gen && !strcmp(r.song_id, nl.song_id);
        if (matched) {
            if (r.code == NE_OK && ne_lyric_cache_exists(nl.song_id)) {
                nl.state = 2;
                nl.req_gen = 0;
                lyric_reload_if_current(nl.song_id);
            } else if (r.code == NE_NOLYRICS || r.code == NE_AUTH || r.code == NE_BLOCKED) {
                nl.state = 2;
                nl.req_gen = 0;
            } else {
                nl.state = 3;
                nl.req_gen = 0;
                nl.fails++;
                nl.retry_at = now_ms + lyric_backoff(nl.fails);
            }
        } else if (nl.state != 2 && r.code == NE_OK && r.song_id[0] && cur[0] && !strcmp(r.song_id, cur) &&
                   ne_lyric_cache_exists(r.song_id)) {
            /* a late success for this same playing song (A -> B -> A): its cache is valid; reload the rows */
            lyric_clear_wait();
            nl.state = 2;
            lyric_reload_if_current(r.song_id);
        }
        ne_result_free(&r);
    }
    if (!cur[0]) {
        lyric_clear_wait();
        lyric_reset();
        return;
    }
    if (strcmp(cur, nl.song_id)) {
        lyric_clear_wait();
        lyric_reset();
        unsigned n = 0;
        while (cur[n] && n + 1 < sizeof nl.song_id) nl.song_id[n] = cur[n], ++n;
        nl.song_id[n] = 0;
    }
    if (nl.state == 2) return;
    if (nl.state == 1) {
        if (now_ms - nl.wait_check < 1000) return;
        nl.wait_check = now_ms;
        if (ne_lyric_cache_exists(cur)) {
            lyric_clear_wait();
            nl.state = 2;
            lyric_reload_if_current(cur);
        }
        return;
    }
    if (strcmp(cur, lyric_want_id)) return;
    if (nl.state == 3 && (int)(now_ms - nl.retry_at) < 0) return;
    if (ne_lyric_cache_exists(cur)) {
        int was_retry = nl.state == 3;
        nl.state = 2;
        if (was_retry) lyric_reload_if_current(cur);
        return;
    }
    if (!m1_card_mounted()) {
        nl.state = 3;
        nl.fails++;
        nl.retry_at = now_ms + lyric_backoff(nl.fails);
        return;
    }
    unsigned gen = ++nl.seq;
    int e = ne_api_lyric(cur, gen);
    if (e == NE_OK) {
        nl.req_gen = gen;
        nl.state = 1;
        nl.wait_check = now_ms;
    } else {
        nl.state = 3;
        nl.fails++;
        nl.retry_at = now_ms + lyric_backoff(nl.fails);
    }
}

static int lyric_ent_before(const lyric_ent_t *a, const lyric_ent_t *b) {
    if (a->mt != b->mt) return a->mt < b->mt;
    if (a->ns != b->ns) return a->ns < b->ns;
    return strcmp(a->name, b->name) < 0;
}

static void lyric_sift(lyric_ent_t *v, int n, int i) {
    for (;;) {
        int c = 2 * i + 1;
        if (c >= n) break;
        if (c + 1 < n && lyric_ent_before(&v[c], &v[c + 1])) ++c;
        if (!lyric_ent_before(&v[i], &v[c])) break;
        lyric_ent_t t = v[i];
        v[i] = v[c];
        v[c] = t;
        i = c;
    }
}

static void lyric_sort(lyric_ent_t *v, int n) {
    for (int i = n / 2 - 1; i >= 0; --i) lyric_sift(v, n, i);
    for (int end = n - 1; end > 0; --end) {
        lyric_ent_t t = v[0];
        v[0] = v[end];
        v[end] = t;
        lyric_sift(v, end, 0);
    }
}

void ne_lyric_trim_keep(const char *keep_path) {
    if (!m1_card_mounted()) return;
    lyric_ent_t *v = calloc(NE_LYRIC_SCAN, sizeof *v);
    if (!v) return;
    for (int pass = 0; pass < 16; ++pass) {
        void *d = opendir(NE_LYRIC_DIR);
        if (!d) break;
        int n = 0;
        unsigned total = 0;
        char *e;
        while (n < NE_LYRIC_SCAN && (e = readdir(d)) != (char *)0) {
            const char *nm = e + 11;
            unsigned l = 0;
            while (nm[l] && l < sizeof v[n].name - 1) v[n].name[l] = nm[l], ++l;
            v[n].name[l] = 0;
            if (l < 5 || v[n].name[l - 4] != '.' || v[n].name[l - 3] != 'l' || v[n].name[l - 2] != 'r' ||
                v[n].name[l - 1] != 'c')
                continue;
            char p[128];
            snprintf(p, sizeof p, NE_LYRIC_DIR "/%s", v[n].name);
            unsigned st[40];
            memset(st, 0, sizeof st);
            if (__xstat(3, p, st)) continue;
            v[n].sz = st[0x30 / 4], v[n].mt = st[0x40 / 4], v[n].ns = st[0x44 / 4];
            total += v[n].sz;
            ++n;
        }
        closedir(d);
        if (!n || (n <= NE_LYRIC_KEEP && total <= NE_LYRIC_TOTAL)) break;
        lyric_sort(v, n);
        int kill = n / 2;
        if (kill < 1) kill = 1;
        int removed = 0;
        for (int i = 0; i < n && removed < kill; ++i) {
            char p[128];
            snprintf(p, sizeof p, NE_LYRIC_DIR "/%s", v[i].name);
            if (keep_path && !strcmp(p, keep_path)) continue;
            if (unlink(p) == 0) ++removed;
        }
        if (!removed) break;
    }
    free(v);
}

void ne_lyric_trim(void) { ne_lyric_trim_keep((const char *)0); }
