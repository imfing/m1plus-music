/* M1+ Music Now Playing lookup helpers (pm_goto) and stock More dialog pass-through.
 */
#include "offsets.inc"
#include "stock.h"
#include "i18n.h"
#include "home.h"
#include "common.h"
#include "covercache.h"
#include "sbapi.h"
#include "libsrc.h"
#include "sbsrc.h"
#include "tdapi.h"
#include "tdsrc.h"
#include "albums.h"
#include "coverflow.h"
#include "entries.h"
#include "artists.h"

static void *pm_flag_owner __attribute__((section(".scratch")));
static unsigned char pm_flag_prev __attribute__((section(".scratch")));
static unsigned char pm_no_np __attribute__((section(".scratch")));

static int pm_on_album_gone(void *ctx, void *e) {
    (void)e;
    if (ctx == pm_flag_owner) {
        pm_flag_owner = (void *)0;
        *(unsigned char *)SONGER_FLAG = pm_flag_prev;
    }
    return RET_OK;
}

static void pm_close_albums(void) {
    if (navigator_window_is_exist("albuminfo_page")) navigator_close("albuminfo_page");
}

static unsigned char pm_flag_set(unsigned char prev) { return pm_no_np ? prev : 1; }

static void pm_flag_hold(void *below, unsigned char prev) {
    void *top = window_manager_get_top_window(window_manager());
    if (top && top != below && widget_on(top, EVT_DESTROY, pm_on_album_gone, top)) {
        if (!pm_flag_owner) pm_flag_prev = prev;
        pm_flag_owner = top;
    } else
        *(unsigned char *)SONGER_FLAG = prev;
}

static int pm_src_open(const lib_src_t *src, void *d, int artist, void *below) {
    unsigned char prev = *(unsigned char *)SONGER_FLAG;
    int r;
    *(unsigned char *)SONGER_FLAG = pm_flag_set(prev);
    r = artist ? albums_open_src(src, deque_at(d, 0)) : album_open_src(src, 0, deque_at(d, 0));
    if (r != 0)
        *(unsigned char *)SONGER_FLAG = prev;
    else
        pm_flag_hold(below, prev);
    return r;
}

static int pm_lookup_src(void *dlg, void *track, int artist, const lib_src_t *src) {
    void *d = src == &lib_td ? (artist ? tds_track_artist(track) : tds_track_album(track))
                             : (artist ? sbs_queue_artist(track) : sbs_queue_album(track));
    if (!d) {
        pod_toast(TR("Not found"));
        return RET_STOP;
    }
    if (dlg) window_close(dlg);
    pm_close_albums();
    pm_src_open(src, d, artist, window_manager_get_top_window(window_manager()));
    deque_destroy(d);
    return RET_STOP;
}

static void pm_local_open(int row) {
    void *below = window_manager_get_top_window(window_manager());
    unsigned char prev = *(unsigned char *)SONGER_FLAG;
    *(unsigned char *)SONGER_FLAG = pm_flag_set(prev);
    if (cc_open_album((void *)0, 0, row) < 0) {
        *(unsigned char *)SONGER_FLAG = prev;
        return;
    }
    pm_flag_hold(below, prev);
}

static int pm_go_album(void *ctx) {
    void *track = cc_playing();
    const char *name;
    int row;
    if (!track) return RET_OK;
    {
        const lib_src_t *src = ls_rec_source(track);
        if (src) return pm_lookup_src(ctx, track, 0, src);
    }
    name = cc_str(track, REC_ALBUM);
    row = cc_find_album(name);
    if (row < 0) return RET_OK;
    if (ctx) window_close(ctx);
    pm_close_albums();
    pm_local_open(row);
    return RET_STOP;
}

static int pm_artist_open(void *d) {
    unsigned char prev = *(unsigned char *)SONGER_FLAG;
    void *below = window_manager_get_top_window(window_manager());
    int ret;
    *(unsigned char *)SONGER_FLAG = pm_flag_set(prev);
    ret = albums_open_artist(d, 0, CLASS_ARTISTS);
    if (ret == -1) ret = coverflow_artist(d, 0, CLASS_ARTISTS);
    if (ret != 0)
        *(unsigned char *)SONGER_FLAG = prev;
    else
        pm_flag_hold(below, prev);
    return ret;
}

static int pm_go_artist(void *ctx) {
    void *track = cc_playing(), *one;
    const char *name;
    int ret;
    if (!track) return RET_OK;
    {
        const lib_src_t *src = ls_rec_source(track);
        if (src) return pm_lookup_src(ctx, track, 1, src);
    }
    name = cc_str(track, REC_ARTIST);
    if (!*name) return RET_OK;
    one = artists_find(name);
    if (!one) return RET_OK;
    ret = pm_artist_open(one);
    deque_destroy(one);
    if (ret != 0) return RET_OK;
    if (ctx) window_close(ctx);
    pm_close_albums();
    return RET_STOP;
}

/* Go to Artist (1) / Go to Album (0) for any local track by album / artist name (e.g. Queue row menu). */
int pm_goto_names(const char *album, const char *artist_name, int go_artist) {
    pm_no_np = !navigator_window_is_exist("playing_page");
    if (go_artist) {
        void *one;
        int ret;
        if (!artist_name || !*artist_name) return 0;
        one = artists_find(artist_name);
        if (!one) return 0;
        ret = pm_artist_open(one);
        deque_destroy(one);
        if (ret != 0) return 0;
        pm_close_albums();
        return 1;
    }
    if (!album || !*album) return 0;
    {
        int row = cc_find_album(album);
        if (row < 0) return 0;
        pm_close_albums();
        pm_local_open(row);
        return 1;
    }
}

int pm_goto_rec(void *rec, int artist) {
    const lib_src_t *src = ls_rec_source(rec);
    if (!src) return pm_goto_names(cc_str(rec, REC_ALBUM), cc_str(rec, REC_ARTIST), artist);
    pm_no_np = !navigator_window_is_exist("playing_page");
    pm_lookup_src((void *)0, rec, artist, src);
    return 1;
}

/* Go to Artist (1) / Go to Album (0) for the playing track (LVGL Now Playing & Control Center). */
int pm_goto(int artist) {
    pm_no_np = !navigator_window_is_exist("playing_page");
    return (artist ? pm_go_artist((void *)0) : pm_go_album((void *)0)) == RET_STOP;
}

/* The hook (tools/pod.py PLAYMORE_INIT): AirPlay/DLNA and fallback use stock More dialog untouched. */
int m1plus_playmore_init(void *dlg, void *ctx) { return stock_playmore_init_trampoline(dlg, ctx); }
