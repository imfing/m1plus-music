/* LVGL Control Center view interface (docs/modules/pulldown.md, docs/modules/lvgl.md):
 *   Shared pure-C contract between stock side (patch/lvcc.c) and LVGL side (patch/lvgl/lvcc.c).
 *   Includes NO stock headers and NO LVGL headers.
 *
 * Copyright (c) 2026 Xin. MIT licence (see LICENSE). */
#pragma once
#include "lvpage.h"

enum {
    LVCC_DISMISS = 240, /* sheet dismissed (drag up, tap outside, or after close animation) */
    LVCC_TILE_TAP, /* arg: tile id (0..16) */
    LVCC_TILE_HOLD, /* arg: tile id (0..16) — Wi-Fi / Bluetooth 500 ms long press */
    LVCC_BRIGHT_SLIDE, /* arg: brightness 0..100 (live drag) */
    LVCC_BRIGHT_END, /* arg: brightness 0..100 (release -> save) */
    LVCC_PAGE, /* arg: 0 or 1 (remembered page changed) */
    LVCC_MEDIA_OPEN, /* tap on Page 2 Now Playing card (cover / title) */
    LVCC_MEDIA_PLAY, /* play / pause / stop */
    LVCC_MEDIA_PREV, /* prev track / -15 s */
    LVCC_MEDIA_NEXT, /* next track / +30 s */
    LVCC_MEDIA_FAV, /* favorite star toggle */
    LVCC_DISC, /* arg: 0..3 (Page 2 action discs) */
    LVCC_PILL /* arg: 0 (Equalizer / Speed / Station) or 1 (Sleep Timer) */
};

#define LVCC_MAX_TILES 8
#define LVCC_COVER_PX 96
#define LVCC_COVER_R 8 /* <= MB_ART_RMAX (8) */
#define LVCC_COV_SCREEN_X 28 /* VCC_SX (6) + VCC_M_COV_X (22) */
#define LVCC_COV_SCREEN_Y 30 /* VCC_SY (6) + VCC_M_COV_Y (24) */

enum { LVCC_SRC_NONE = 0, LVCC_SRC_MUSIC = 1, LVCC_SRC_PODCAST = 2, LVCC_SRC_BOOK = 3, LVCC_SRC_RADIO = 4 };

enum { LVCC_TILE_DISC = 0, LVCC_TILE_THEME = 1 };

typedef struct {
    unsigned char id; /* 0..16 (PD_* tile id) */
    unsigned char on; /* 1: active / lit */
    unsigned char off; /* 1: disabled / dimmed */
    unsigned char hold; /* 1: supports 500 ms long press (Wi-Fi, Bluetooth) */
    unsigned char kind; /* LVCC_TILE_DISC (56 px disc) or LVCC_TILE_THEME (Sun/Moon capsule toggle) */
    const char *icon; /* theme image name (e.g. "drop_wifiopen", "drop_wifi") */
    const char *label; /* translated caption (shown when labels == 1) */
} lvcc_tile;

typedef struct {
    int src; /* LVCC_SRC_* */
    int playing; /* 1: playing */
    int has_skip; /* 1: show prev / next buttons */
    int has_fav; /* 1: show favorite star button */
    int fav; /* 1: favorited */
    int live; /* 1: radio LIVE indicator */
    int pos, len; /* seconds; len 0: no progress bar */
    const char *title;
    const char *artist;
    const char *el_txt; /* "1:23" or "" */
    const char *rem_txt; /* "-2:45" or "" */
    const unsigned *cover; /* LVCC_COVER_PX x LVCC_COVER_PX RGBA (corners rounded), or NULL */
    const char *prev_icon;
    const char *play_icon;
    const char *next_icon;
    const char *fav_icon;
    /* 4 action discs */
    const char *disc_icon[4];
    unsigned char disc_on[4];
    unsigned char disc_en[4];
    /* 2 bottom status pills */
    const char *pill_title[2];
    const char *pill_sub[2];
    const char *pill_icon[2];
    unsigned char pill_on[2];
    const char *live_word; /* translated "LIVE" label (NULL: fallback "LIVE") */
} lvcc_media;

typedef struct {
    int ntiles;
    lvcc_tile tiles[LVCC_MAX_TILES];
    int labels; /* 1: show 16 px labels under tiles; 0: hide labels */
    int blocked; /* 1: pd_is_blocked() */
    int brightness; /* 0..100 */
    int start_page; /* 0 or 1 */
    const unsigned *backdrop; /* 320 x 450 XRGB8888 snapshot of page below status bar, or NULL */
    const unsigned *blur_backdrop; /* optional pre-blurred 320 x 450 XRGB8888 backdrop (~12 px blur), or NULL */
    lvcc_media media;
    unsigned rev; /* bumped on every state refresh */
} lvcc_model;

extern const lvu_view lvcc_view;
void lvcc_give(const lvcc_model *m);
void lvcc_redraw(void);
void lvcc_request_dismiss(void);
int lvcc_scrim_opa(void);
