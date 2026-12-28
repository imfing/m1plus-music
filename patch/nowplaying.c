/* M1+ Music Now Playing shared helpers and playing_page_init redirect hook (docs/modules/nowplaying.md).
 *
 * Copyright (c) 2026 Xin. MIT licence (see LICENSE).
 *
 * Redirects non-AirPlay/DLNA playback from stock lists and Tidal into standalone LVGL Now Playing;
 * AirPlay, DLNA, kill-switch and fallback run pure stock playing_page.
 */
#include "offsets.inc"
#include "stock.h"
#include "covercache.h"
#include "home.h"
#include "i18n.h"
#include "common.h"
#include "sbsrc.h"
#include "entries.h"
#include "podcasts.h"
#include "books.h"
#include "radio.h"
#include "fnv.h"
#include "lvhost.h"

__attribute__((noinline)) unsigned np_tone(unsigned r, unsigned g, unsigned b) { return m1_tone(r, g, b); }

__attribute__((noinline)) void np_format_clock(char *out, unsigned size, int secs, int neg) {
    const char *sign = neg ? "-" : "";
    if (secs < 0) secs = 0;
    if (secs >= 3600)
        snprintf(out, size, "%s%d:%02d:%02d", sign, secs / 3600, secs / 60 % 60, secs % 60);
    else
        snprintf(out, size, "%s%d:%02d", sign, secs / 60, secs % 60);
}

__attribute__((noinline)) void np_format_remaining(char *out, unsigned size, int pos, int len) {
    np_format_clock(out, size, len - pos, 1);
}

/* Settings > Now Playing > Shrink on Pause (NPSHRINK_FILE): on by default; "0" keeps the cover full size. */
int np_shrink_setting(void) { return set_read(NPSHRINK_FILE, '1') != '0'; }
int np_shrink_toggle(void) { return home_set_digit(NPSHRINK_FILE, !np_shrink_setting(), 1); }

/* Settings > Now Playing > Status Bar (NPBAR_FILE): off by default. */
int np_bar_setting(void) { return set_read(NPBAR_FILE, 0) == '1'; }
int np_bar_toggle(void) { return home_set_digit(NPBAR_FILE, !np_bar_setting(), 1); }

/* Settings > Now Playing > Center Info (NPPOS_FILE): 0 Off, 1 Track Position, 2 Audio Quality. */
int np_pos_setting(void) {
    int c = set_read(NPPOS_FILE, 0);
    return c == '1' ? 1 : c == '2' ? 2 : 0;
}
int np_pos_set(int v) { return home_set_digit(NPPOS_FILE, v, 2); }

__attribute__((noinline)) unsigned np_file_key(const char *path) {
    unsigned char buf[512];
    unsigned h = FNV_SEED, total = 0, n, i;
    void *f = fopen(path, "rb");
    if (!f) return 0;
    while (total < NP_HASH_MAX && (n = fread(buf, 1, sizeof buf, f)) > 0) {
        for (i = 0; i < n; ++i) h = (h ^ buf[i]) * FNV_PRIME;
        total += n;
    }
    fclose(f);
    h = (h ^ total) * FNV_PRIME;
    return total ? h | !h : 0;
}

__attribute__((noinline)) unsigned np_bar_color(unsigned color) {
    return m1_bar_color(m1_shade(color, 0, NP_ALPHA_TOP, NP_ALPHA_BOTTOM, NP_WIN_H));
}

__attribute__((noinline)) unsigned np_hash(const char *s) {
    unsigned h = m1_fnv(FNV_SEED, s);
    return h | !h;
}

static struct {
    unsigned key;
    int ok;
    char url[NP_COVER_URL];
} npb __attribute__((section(".scratch")));

static unsigned np_book_key(const char **path) {
    void *t = cc_playing();
    const char *p = t ? cc_str(t, REC_PATH) : (const char *)0;
    *path = p;
    return p && bk_is_path(p) ? np_hash(p) : 0;
}

const char *np_book_cover(void) {
    const char *p;
    unsigned key = np_book_key(&p);
    if (!key) return (const char *)0;
    if (key != npb.key) npb.key = key, npb.ok = bk_art_cover(p, npb.url, sizeof npb.url) != (const char *)0;
    return npb.ok ? npb.url + 7 : (const char *)0;
}

const char *np_cover_resolve(int *busy, const char *server_cover) {
    int src = *(volatile int *)COVER_SRC;
    const char *p;
    *busy = src == COVER_SRC_BUSY;
    if (*busy || np_book_key(&p) != npb.key) npb.key = 0;
    if (server_cover) return server_cover;
    if (src == COVER_SRC_EMBEDDED) return "/tmp/coverpic.jpg";
    if (src == COVER_SRC_FOLDER || src == COVER_SRC_CACHE) return "/tmp/externpic.jpg";
    return *busy ? (const char *)0 : np_book_cover();
}

const char *np_cover_file(int *busy) { return np_cover_resolve(busy, sba_now_cover(cc_playing())); }

/* A server track's cover (the source's file, never the library's album of the same name; none until it lands, np_art_settle looks again), else the album's cached cover
 * (/mnt/mmc/.m1plus/covers), else the playing track's /tmp cover once demo has made it. first: a new track (the /tmp file is looked at again NP_ART_SETTLE times: demo
 * writes it a little after the change). */
int np_art_load(np_art_t *a, void *win, void *t, int first, unsigned size, unsigned *px) {
    char url[80], tmp[NP_COVER_URL], srv[120];
    const char *file = (const char *)0, *path;
    unsigned album = t && *cc_str(t, REC_ALBUM) ? cc_album_key(t) : 0;
    int busy = 0, server = 0, sc = t ? ls_rec_cover(t, srv, sizeof srv, &server) : -1;
    if (first) a->settle = NP_ART_SETTLE;
    a->fkey = 0;
    if (sc == 1 && (a->fkey = np_file_key(srv + 7)) != 0) {
        file = srv;
        if (first) a->settle = 0; /* the server's file is the track's own, and does not change */
    } else if (sc == 0) {
        a->settle = NP_ART_SETTLE; /* on its way */
    } else {
        file = !server && album ? cc_url(url, album) : (const char *)0;
        if (file) {
            if (first) a->settle = 0; /* the cache file is the album's: nothing to wait for */
        } else if (t && (path = np_cover_file(&busy)) != (const char *)0 && !busy) {
            a->fkey = np_file_key(path);
            if (a->fkey) {
                snprintf(tmp, sizeof tmp, "file://%s", path);
                file = tmp;
            }
        }
    }
    return file && cc_decode(win, file, 1, size, 1, px);
}

int np_art_settle(np_art_t *a, void *t) {
    int busy = 0, server = 0, sc;
    char srv[120];
    const char *path;
    unsigned k;
    sc = t ? ls_rec_cover(t, srv, sizeof srv, &server) : -1;
    if (sc == 0) return 0; /* a server cover on its way: nothing is counted off while it is asked for */
    if (sc == 1) { /* it landed: shown once */
        a->settle = 0;
        k = np_file_key(srv + 7);
    } else {
        path = np_cover_file(&busy);
        if (busy) return 0; /* being replaced: not counted */
        a->settle--;
        k = path ? np_file_key(path) : 0;
    }
    return k && k != a->fkey;
}

int np_cover_parsed(const char *path) {
    if (*(volatile int *)COVER_SRC == COVER_SRC_BUSY) return 0;
    return *path != '/' || !strcmp((const char *)COVER_PARSED, path);
}

__attribute__((noinline)) unsigned np_cover_sig(const char *path, int src) {
    void *f = fopen(path, "rb");
    void *track;
    long size;
    unsigned h;
    if (!f) return 0;
    size = !fseek(f, 0, 2) ? ftell(f) : -1;
    fclose(f);
    if (size <= 0) return 0;
    track = cc_playing();
    h = np_hash(track ? cc_str(track, REC_PATH) : "");
    h = (h ^ (unsigned)size) * FNV_PRIME;
    h = (h ^ (unsigned)src) * FNV_PRIME;
    return h | !h;
}

typedef struct {
    char *p, *end;
} np_out;

static void np_put(np_out *o, char c) {
    if (o->p < o->end) *o->p++ = c;
}
static void np_puts(np_out *o, const char *s) {
    while (*s) np_put(o, *s++);
}
static int np_starts(const char *s, const char *w) {
    while (*w)
        if (*s++ != *w++) return 0;
    return 1;
}

__attribute__((noinline)) int np_stream_text(int i, const char *s, char *out, unsigned size) {
    void *t = cc_playing();
    const char *path, *colon = s, *u, *e, *at;
    int rec;
    np_out o;
    if ((i != 4 && i != 5) || !t) return 0;
    rec = *(int *)((char *)t + REC_ID);
    path = cc_str(t, REC_PATH);
    if (rec > -2 || !np_starts(path, "http") || !sba_rec_track(rec)[0]) return 0;
    o.p = out, o.end = out + size - 1;
    while (*colon && *colon != ':') ++colon;
    if (*colon && colon != s) {
        for (u = s; u < colon; ++u) np_put(&o, *u);
        np_puts(&o, ": ");
    }
    if (i == 4) {
        unsigned bytes = sba_rec_size(rec), mb = bytes >> 20,
                 hundredths = (((bytes & 0xfffffu) * 100u) + 524288u) >> 20;
        char num[24];
        if (hundredths >= 100) ++mb, hundredths -= 100;
        if (bytes) {
            snprintf(num, sizeof num, "%u.%02d MB", mb, (int)hundredths);
            np_puts(&o, num);
        } else {
            np_puts(&o, TR("Unknown"));
        }
    } else {
        const char *auth, *host;
        u = sba_url();
        auth = u;
        while (*auth && !(auth[0] == ':' && auth[1] == '/' && auth[2] == '/')) ++auth;
        auth = *auth ? auth + 3 : u;
        for (e = auth; *e && *e != '/'; ++e) {
        }
        for (host = at = auth; at < e; ++at)
            if (*at == '@') host = at + 1;
        if (host == e) {
            np_puts(&o, TR("Unknown"));
        } else {
            for (at = u; at < auth; ++at) np_put(&o, *at);
            for (at = host; at < e; ++at) np_put(&o, *at);
        }
    }
    if (o.p >= o.end) return 0;
    *o.p = 0;
    return 1;
}

int np_resampled(const char *v, int out, char full[48], char alt[24]) {
    char o[16];
    unsigned n, vl = 0;
    if (!out || !v[0]) return 0;
    n = (unsigned)snprintf(o, sizeof o, "%d.%03d", out / 1000, out % 1000);
    while (o[n - 1] == '0') --n;
    if (o[n - 1] == '.') --n;
    snprintf(o + n, sizeof o - n, " kHz");
    if (!strcmp(v, o)) return 0;
    while (v[vl]) ++vl;
    if (vl > 4 && !strcmp(v + vl - 4, " kHz")) vl -= 4;
    if (vl > 23) vl = 23;
    memcpy(full, v, vl);
    snprintf(full + vl, 48 - vl, " \xe2\x86\x92 %s", o);
    snprintf(alt, 24, "\xe2\x86\x92 %s", o);
    return 1;
}

static int np_speed_mode(void) {
    int mode = *(volatile int *)PLAYSPEED_MODE;
    return mode < 0 || mode >= PC_SPEEDS ? 0 : mode;
}

int np_speed_set(int mode) {
    void *rec = cc_playing();
    const char *path;
    unsigned key;
    int st;
    if (!rec || !pc_spoken_path(cc_str(rec, REC_PATH)) || mode < 0 || mode >= PC_SPEEDS) return 0;
    if (mode == np_speed_mode()) return 1;
    path = cc_str(rec, REC_PATH);
    key = bk_is_path(path) ? bk_book_of(path) : pc_show_of(path);
    if (!key || !pc_speed_set(key, mode)) {
        pod_toast(TR("Storage unavailable"));
        return 0;
    }
    pc_speed_apply(key);
    st = mclGetPlayStatus();
    if (st == MB_PLAYING || st == NP_PAUSED) {
        save_stop_player();
        save_start_player(mclGetSavePlayStatus() == NP_PAUSED);
    }
    return 1;
}

int np_speed_step(void) { return np_speed_set((np_speed_mode() + 1) % PC_SPEEDS); }

#define NP_SKIP_BACK 15
#define NP_SKIP_FWD 30
#define NP_SKIP_END 5

int np_spoken_seek(int fwd) {
    int pos = 0, len = 0, to;
    if (get_playtimeandlength(&pos, &len) != 1 || len <= 0 || pos < 0) return 0;
    if (fwd) {
        to = pos + NP_SKIP_FWD;
        if (to > len - NP_SKIP_END) to = len - NP_SKIP_END;
        if (to <= pos) return 1;
    } else
        to = pos > NP_SKIP_BACK ? pos - NP_SKIP_BACK : 0;
    seek_time(to);
    return 1;
}

typedef struct {
    void *dq;
    int idx, cls, mode;
} np_play_ctx_t;

static int np_close_redirect(void *ctx, void *e) {
    (void)e;
    if (ctx) window_close(ctx);
    return RET_OK;
}

static void np_finish_redirect(void *win) {
    if (widget_is_window_opened(win) || !widget_on(win, EVT_WINDOW_OPEN, np_close_redirect, win)) window_close(win);
}

static int np_is_stream(int pt) {
    return pt == QP_STREAM_A || pt == QP_STREAM_B || pt == QP_STREAM_C || pt == QP_STREAM_D;
}

/* The hook (tools/pod.py PLAYING_INIT): local and Subsonic playback redirects to standalone LVGL Now Playing;
 * AirPlay, DLNA, HiFi, Tidal, kill-switch, pre-boot/tripped crash guard (Memory Playback / Car Mode during
 * home_page_init), and LVGL open failures run pure stock playing_page. */
int m1plus_playing_init(void *win, void *ctx) {
    if (win && home_ready() && !home_off() && (unsigned)ctx >= 0x10000u && !((unsigned)ctx & 3)) {
        const np_play_ctx_t *pc = (const np_play_ctx_t *)ctx;
        if (pc->cls == 0xff) {
            if (!np_is_stream(mclGetPlayType())) {
                if (rd_running() ? lvplay_open_radio() == 0 : (cc_playing() && lvplay_open_page(0) == 0)) {
                    np_finish_redirect(win);
                    return RET_OK;
                }
            }
        } else if (!np_is_stream(pc->cls)) {
            start_player(pc->dq, pc->idx, pc->cls, pc->mode);
            if (lvplay_open_page(1) == 0) {
                np_finish_redirect(win);
                return RET_OK;
            }
            {
                np_play_ctx_t done = {0, 0, 0xff, pc->mode};
                return stock_playing_init_trampoline(win, &done);
            }
        }
    }
    return stock_playing_init_trampoline(win, ctx);
}
