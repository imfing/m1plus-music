/* A page of TIDAL's own alone, by its path (patch/lvtd.h, docs/modules/tidal.md): Moods, Decades, Hi-Res, and what their
 * links open, a level down in the same window.
 */
#include "offsets.inc"
#include "stock.h"
#include "i18n.h"
#include "home.h"
#include "common.h"
#include "search.h"
#include "tdapi.h"
#include "tdsrc.h"
#include "lvhost.h"
#include "lvsrc.h"
#include "rowmenu.h"
#include "songops.h"
#include "lvtd.h"
#include "lvtdfeed.h"

#define LVTP_TICK_MS 500
#define LVTP_LEVELS 4
#define LVTP_WAIT_H 330

enum { LVTP_NAV_SEARCH = LVL_OWN };

typedef struct {
    char path[TD_PATH], title[TD_TEXT];
    int off;
} lvtp_level;

static struct {
    void *win;
    lvc_model m;
    lvtp_level lev[LVTP_LEVELS];
    int at; /* the level shown */
    int shelf_off[LVC_SHELVES], sheet;
    lvtd_feed feed; /* that level's; a level gone back to is read again, from memory as a rule */
    const char *note;
    int wait;
    unsigned gen, next;
} lvtp __attribute__((section(".scratch")));

static lvtp_level lvtp_want __attribute__((section(".scratch"))); /* lvtd_page_open's, for begin */

static void lvtp_item(int i, lvc_item *out) {
    if (i < lvtp.feed.rows)
        lvtd_feed_item(&lvtp.feed, i, out);
    else if (lvtp.wait)
        out->kind = LVC_GAP, out->flags = LVC_F_SPIN, out->max_v = LVTP_WAIT_H;
    else
        out->kind = LVC_NOTE, out->flags = LVC_F_CENTER, out->title = lvtp.note;
}

static void lvtp_model(void) {
    static const lvu_nav nav[3] = {{7, 44, LVC_BACK, "ah_nav_back", "ah_nav_back_down"},
                                   {NAV_VIEW_X, NAV_VIEW_W, LVTP_NAV_SEARCH, "pod_nav_search", "pod_nav_search_down"},
                                   {260, 60, LVC_RIGHT, "ah_nav_play", "ah_nav_play_down"}};
    int rev = lvtp.m.rev, code = TD_OK, st = tda_state(TD_K_FEED, lvtp.feed.key, &code);
    lvtd_feed_read(&lvtp.feed);
    lvtp.wait = st == TD_ST_LOAD, lvtp.note = lvtd_why(st, code);
    memset(&lvtp.m, 0, sizeof lvtp.m);
    lvtp.m.item = lvtp_item, lvtp.m.count = lvtp.feed.rows ? lvtp.feed.rows : 1;
    lvtp.m.title = lvtp.lev[lvtp.at].title, lvtp.m.large_title = 1;
    lvtp.m.can_edge_pop = lvtp.at > 0;
    lvtp.m.nav = nav, lvtp.m.nnav = 3, lvtp.m.title_end = NAV_VIEW_X;
    lvtp.m.rev = rev + 1;
}

static void lvtp_enter(void) {
    int k;
    if (lvtp.feed.win) lvtd_feed_end(&lvtp.feed);
    lvtd_feed_begin(&lvtp.feed, lvtp.win, lvtp.lev[lvtp.at].path, 0, LVTD_FEED_SHELVES);
    tda_reopen(TD_K_FEED, lvtp.feed.key);
    lvtd_feed_ask(&lvtp.feed);
    for (k = 0; k < LVC_SHELVES; ++k) lvc_shelf_to(k, 0);
    lvtp.gen = tda_gen(), lvtp.next = time_now_ms() + LVTP_TICK_MS;
    lvtp_model();
}

static void lvtp_back(void) {
    if (!lvtp.at) {
        lvh_back();
        return;
    }
    --lvtp.at;
    lvtp_enter();
    lvc_reload(&lvtp.m, lvtp.lev[lvtp.at].off, -1);
}

static void lvtp_act(int what, int arg) {
    if (lvp_act(what, arg)) return;
    if (what == LVU_BACK || what == LVC_BACK || what == LVC_BACK_POP)
        lvtp_back();
    else if (what == LVC_CUSTOM_TAP) {
        lvtd_tap_from(arg);
        lvtp.sheet |= lvtd_feed_tap(&lvtp.feed, arg >> 12, arg & 0xFFF);
        lvh_morph_clear();
    } else if (what == LVC_TAP)
        lvtd_feed_tap(&lvtp.feed, arg, -1);
    else if (what == LVM_ROW)
        lvt_pick(arg);
    else if (what == LVTP_NAV_SEARCH)
        search_open_src(&lib_td);
    else if (what == LVC_RIGHT && !lvh_player())
        m1_open_now_playing();
}

static void lvtp_refresh(void) {
    lvtp.gen = tda_gen();
    lvtp_model();
    lvc_redraw();
}

static int lvtp_work(void) {
    unsigned now = time_now_ms();
    if (lvp_on()) return lvp_work();
    if (lvu_busy() || lvc_custom_busy()) return 0; /* (a press keeps what is under it) */
    if ((int)(now - lvtp.next) >= 0) {
        lvtp.next = now + LVTP_TICK_MS;
        if (tda_state(TD_K_FEED, lvtp.feed.key, (int *)0) == TD_ST_FAIL) lvtd_feed_ask(&lvtp.feed);
        if (tda_gen() != lvtp.gen) {
            lvtp_refresh();
            return 1;
        }
    }
    if (lvtp.sheet && !lvt_menu()) { /* it has closed: a star may have changed */
        lvtp.sheet = 0;
        lvtp_refresh();
        return 1;
    }
    return lvtd_feed_work(&lvtp.feed, 0);
}

static void lvtp_front(void) {
    if (lvp_front()) return;
    lvtp.next = time_now_ms() + LVTP_TICK_MS;
    lvtd_feed_retry(&lvtp.feed);
    lvtp_refresh();
}

static lvh_park_mode lvtp_park(void) {
    return lvc_custom_busy() ? LVH_PARK_BLOCKED : lvtp.at ? LVH_PARK_INTERNAL : LVH_PARK_READY;
}

static void lvtp_suspend(void) {
    int k;
    if (lvtp.sheet) rowmenu_close(lvt_sheet(lvtp.win));
    lvtp.lev[lvtp.at].off = lvc_off();
    for (k = 0; k < LVC_SHELVES; ++k) lvtp.shelf_off[k] = lvc_shelf_off(k);
}

static void lvtp_wake(void) {
    int k;
    lvc_tiles_init();
    for (k = 0; k < LVC_SHELVES; ++k) lvc_shelf_to(k, lvtp.shelf_off[k]);
    lvtp_model();
    lvc_give(&lvtp.m, lvtp.lev[lvtp.at].off);
}

static void lvtp_end(void) {
    lvp_drop();
    lvtd_feed_end(&lvtp.feed);
    lvt_end(lvtp.win);
    memset(&lvtp, 0, sizeof lvtp);
}

static int lvtp_begin(void *win) {
    memset(&lvtp, 0, sizeof lvtp);
    lvtp.win = win, lvtp.lev[0] = lvtp_want;
    lvc_tiles_init();
    lvtp_enter();
    lvc_give(&lvtp.m, -1);
    return 0;
}

int lvtd_page_open(const char *path, const char *title) {
    static const lvh_page page = {
        .name = "LVGL TIDAL Page",
        .view = &lvc_view,
        .begin = lvtp_begin,
        .act = lvtp_act,
        .work = lvtp_work,
        .front = lvtp_front,
        .end = lvtp_end,
        .dark = lvp_dark,
        .park = lvtp_park,
        .suspend = lvtp_suspend,
        .wake = lvtp_wake,
        .player = 1,
    };
    lvtp_level to;
    memset(&to, 0, sizeof to);
    td_str_copy(to.path, sizeof to.path, path), td_str_copy(to.title, sizeof to.title, title);
    if (lvtp.win) { /* a link of the page itself (its text goes with the feed) */
        if (lvtp.at + 1 >= LVTP_LEVELS) return -1;
        lvtp.lev[lvtp.at].off = lvc_off();
        lvtp.lev[++lvtp.at] = to;
        lvtp_enter();
        lvc_reload(&lvtp.m, -1, +1);
        return 0;
    }
    lvtp_want = to;
    return lvh_open(&page);
}
