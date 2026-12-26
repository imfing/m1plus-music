/* M1+ Music Radio & Now Playing stock entry hook (docs/modules/radio.md).
 *
 * Copyright (c) 2026 Xin. MIT licence (see LICENSE).
 *
 * Routes stock Now Playing buttons (on_backtoplayer_onclick, hook 17) and radio Now Playing requests
 * to standalone LVGL Now Playing; AirPlay, DLNA, kill-switch and fallback open pure stock.
 */
#include "offsets.inc"
#include "stock.h"
#include "home.h"
#include "covercache.h"
#include "radio.h"
#include "lvhost.h"

int rn_open(void) { return home_ready() && !home_off() ? lvplay_open_radio() : -1; }

int rn_open_if_active(void) { return rd_running() && rn_open() == 0; }

/* Hook 17: stock's on_backtoplayer_onclick, every stock page's Now Playing button. Radio opens LVGL Radio Now Playing;
 * active local/Subsonic playback opens standalone LVGL Now Playing; AirPlay, DLNA, HiFi, Tidal and fallback run stock. */
int rn_backtoplayer(void *ctx, void *e) {
    int pt;
    if (rn_open_if_active()) return RET_OK;
    pt = mclGetPlayType();
    if (home_ready() && !home_off() && pt != QP_STREAM_A && pt != QP_STREAM_B && pt != QP_STREAM_C &&
        pt != QP_STREAM_D && cc_playing() && lvplay_open_page(0) == 0)
        return RET_OK;
    return stock_backtoplayer_trampoline(ctx, e);
}
