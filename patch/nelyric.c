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
#define NE_LYRIC_KEEP 64
#define NE_LYRIC_TOTAL (8u << 20)

static struct {
    char song_id[NE_ID];
    unsigned req_gen, seq, retry_at;
    int state; /* 0 none/new, 1 waiting for the worker, 2 done (cached or no lyrics), 3 retry after an error */
    int fails;
} nl __attribute__((section(".scratch")));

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
    if (!rec || !path || !cap || !ne_rec_ours(rec) || !ne_rec_song_id(rec, sid, sizeof sid) ||
        !ne_lyric_cache_exists(sid))
        return 0;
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
    ne_result_t r;
    while (ne_api_take_kind(NE_KIND_LYRIC, &r)) {
        if (nl.state == 1 && r.gen == nl.req_gen && !strcmp(r.song_id, nl.song_id)) {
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
        }
        ne_result_free(&r);
    }
    void *rec = cc_playing();
    char sid[NE_ID];
    sid[0] = 0;
    if (rec && ne_rec_ours(rec)) ne_rec_song_id(rec, sid, sizeof sid);
    if (!sid[0]) {
        lyric_clear_wait();
        memset(&nl, 0, sizeof nl);
        return;
    }
    if (strcmp(sid, nl.song_id)) {
        lyric_clear_wait();
        memset(&nl, 0, sizeof nl);
        unsigned n = 0;
        while (sid[n] && n + 1 < sizeof nl.song_id) nl.song_id[n] = sid[n], ++n;
        nl.song_id[n] = 0;
    }
    if (nl.state == 2) return;
    if (nl.state == 1) {
        if (ne_lyric_cache_exists(sid)) {
            lyric_clear_wait();
            nl.state = 2;
            lyric_reload_if_current(sid);
        }
        return;
    }
    if (ne_lyric_cache_exists(sid)) {
        nl.state = 2;
        return;
    }
    if (nl.state == 3 && (int)(now_ms - nl.retry_at) < 0) return;
    unsigned gen = ++nl.seq;
    int e = ne_api_lyric(sid, gen);
    if (e == NE_OK) {
        nl.req_gen = gen;
        nl.state = 1;
    } else {
        nl.state = 3;
        nl.fails++;
        nl.retry_at = now_ms + lyric_backoff(nl.fails);
    }
}

void ne_lyric_trim(void) {
    if (!m1_card_mounted()) return;
    void *d = opendir(NE_LYRIC_DIR);
    if (!d) return;
    struct ent {
        char name[64];
        unsigned mt, sz;
    };
    struct ent *v = calloc(128, sizeof *v);
    int n = 0;
    unsigned total = 0;
    char *e;
    if (v) {
        while (n < 128 && (e = readdir(d)) != (char *)0) {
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
            v[n].sz = st[0x30 / 4], v[n].mt = st[0x40 / 4];
            total += v[n].sz;
            ++n;
        }
    }
    closedir(d);
    if (v && (n > NE_LYRIC_KEEP || total > NE_LYRIC_TOTAL) && n > 0) {
        for (int i = 0; i < n; ++i)
            for (int j = i + 1; j < n; ++j)
                if (v[j].mt < v[i].mt) {
                    struct ent t = v[i];
                    v[i] = v[j];
                    v[j] = t;
                }
        int kill = n / 2;
        if (kill < 1) kill = 1;
        for (int i = 0; i < kill; ++i) {
            char p[128];
            snprintf(p, sizeof p, NE_LYRIC_DIR "/%s", v[i].name);
            unlink(p);
        }
    }
    if (v) free(v);
}
