/* The Extras page drawn by LVGL, stock side: the items Home does not show, in their groups (docs/modules/lvgl.md).
 * patch/menu.c has the list, patch/m1plus.c the rows' words, glyphs and taps. */
#include "offsets.inc"
#include "stock.h"
#include "i18n.h"
#include "home.h"
#include "common.h"
#include "entries.h"
#include "lvlists.h"
#include "lvhome.h"

#define LVX_SETTINGS LVL_OWN
#define LVX_TEXT_X 58 /* as Home's rows */

static struct {
    void *win;
    lvl_model m;
    unsigned char id[POD_MENU_ITEMS], group[POD_EXTRAS_GROUPS];
    unsigned start[POD_EXTRAS_GROUPS];
    int stale, off; /* the list is to be read again; where it stood as another LVGL page came over it */
} lvx __attribute__((section(".scratch")));

static void lvx_heading(int s, char out[LVL_HDR_MAX]) {
    static const char *const title[POD_EXTRAS_GROUPS] = POD_EXTRAS_TITLES;
    snprintf(out, LVL_HDR_MAX, "%s", TR(title[lvx.group[s]]));
}

static void lvx_item(int item, lvl_item *out) { out->title = pod_menu_word(lvx.id[item], &out->glyph); }

static void lvx_read(void) { lvx.m.count = menu_extras_items(lvx.id, lvx.start, lvx.group, &lvx.m.nsec); }

static void lvx_act(int what, int arg) {
    if (what == LVL_OPEN && arg >= 0 && arg < lvx.m.count)
        pod_menu_tap(lvx.id[arg]);
    else if (what == LVX_SETTINGS)
        pod_open_settings();
    else if (what == LVL_PLAYER)
        lvs_player(lvx.win, -1);
    else
        lvp_act(what, arg);
}

static int lvx_work(void) {
    int did, was_n, was_sec, same, i;
    unsigned char was_id[POD_MENU_ITEMS], was_grp[POD_EXTRAS_GROUPS];
    unsigned was_st[POD_EXTRAS_GROUPS];
    if (lvs_layers(&did)) return did;
    if (!lvx.stale) return 0;
    lvx.stale = 0;
    was_n = lvx.m.count, was_sec = lvx.m.nsec;
    memcpy(was_id, lvx.id, sizeof was_id);
    memcpy(was_grp, lvx.group, sizeof was_grp);
    memcpy(was_st, lvx.start, sizeof was_st);
    lvx_read(); /* (Settings > Extras or Main Menu may have changed it) */
    same = lvx.m.count == was_n && lvx.m.nsec == was_sec;
    for (i = 0; same && i < was_n; ++i) same = lvx.id[i] == was_id[i];
    for (i = 0; same && i < was_sec; ++i) same = lvx.group[i] == was_grp[i] && lvx.start[i] == was_st[i];
    if (same) return 0;
    lvl_changed(1);
    return 1;
}

static void lvx_front(void) {
    lvs_layers_front();
    lvx.stale = 1;
}

static void lvx_suspend(void) { lvx.off = lvl_off(); }

static void lvx_wake(void) { lvl_give(&lvx.m, lvx.off); }

static int lvx_log(char *line, unsigned size, int part) {
    return part ? lvu_gestures(line, size, part - 1) : lvp_log(line, size);
}

static void lvx_end(void) { memset(&lvx, 0, sizeof lvx); }

static int lvx_begin(void *win) {
    static const lvu_nav nav[] = {{7, 44, LVU_BACK, "ah_nav_back", "ah_nav_back_down"},
                                  {NAV_VIEW_X, NAV_VIEW_W, LVX_SETTINGS, "pod_nav_settings", "pod_nav_settings_down"},
                                  {260, 60, LVL_PLAYER, "ah_nav_play", "ah_nav_play_down"}};
    lvx_end();
    lvx.win = win;
    lvx.m.shape = LVL_NAMES, lvx.m.text_x = LVX_TEXT_X, lvx.m.tail = LVL_CHEVRON;
    lvx.m.hdr = 40, lvx.m.hdr_caption = 1, lvx.m.nopin = 1;
    lvx.m.start = lvx.start, lvx.m.heading = lvx_heading, lvx.m.item = lvx_item;
    lvx.m.title = TR("Extras"), lvx.m.empty = lvx.m.foot = "";
    lvx.m.nav = nav, lvx.m.nnav = 3, lvx.m.title_end = NAV_VIEW_X;
    lvx_read();
    home_extras_opened(win);
    lvx.m.folded = 1;
    lvl_give(&lvx.m, SG_TITLE_H);
    return 0;
}

int lvextras_open(void) {
    static const lvh_page page = {
        .name = "LVGL Extras",
        .view = &lvl_view,
        .begin = lvx_begin,
        .act = lvx_act,
        .work = lvx_work,
        .front = lvx_front,
        .leave = lvs_leave,
        .log = lvx_log,
        .end = lvx_end,
        .dark = lvp_dark,
        .suspend = lvx_suspend,
        .wake = lvx_wake,
        .player = 1,
    };
    return lvh_open(&page);
}
