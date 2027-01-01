/* TIDAL's home (patch/lvtd.h, docs/modules/tidal.md): Sign In, or three views behind the bar at the bottom: For You as
 * TIDAL puts it together (patch/lvtdfeed.c), Discover, and the user's own collection.
 */
#include "offsets.inc"
#include "stock.h"
#include "i18n.h"
#include "home.h"
#include "common.h"
#include "entries.h"
#include "libsrc.h"
#include "albums.h"
#include "artists.h"
#include "playlists.h"
#include "search.h"
#include "tdapi.h"
#include "tdsrc.h"
#include "lvhost.h"
#include "lvsrc.h"
#include "rowmenu.h"
#include "songops.h"
#include "lvtdshelf.h"
#include "lvtdfeed.h"
#include "lvtd.h"

#define LVTH_TICK_MS 500
#define LVTH_ITEMS 128
#define LVTH_WAIT_H 330 /* alone: in the middle of the page */
#define LVTH_WAIT_ROW_H 64
#define LVTH_NEAR 150 /* px out of view where the covers are loaded already */
#define LVTH_TOP_SONGS 3
#define LVTH_REACH 2 /* the parts of Discover that a page not scrolled shows */

/* The shelves' numbers (lvc_shelf_data.at): each keeps its place as the views change. */
enum {
    LVTH_AT_FEED = 0,
    LVTH_AT_CHIPS = LVTD_FEED_SHELVES,
    LVTH_AT_NEW,
    LVTH_AT_TOP,
    LVTH_AT_RISING,
    LVTH_AT_COL,
    LVTH_AT_STAFF,
    LVTH_AT_END = LVTH_AT_STAFF + 6
};
_Static_assert(LVTH_AT_END <= LVC_SHELVES, "one place per shelf");

enum { LVTH_FOR_YOU, LVTH_DISCOVER, LVTH_COLLECTION, LVTH_TABS };
enum { LVTH_NAV_SEARCH = LVL_OWN };
enum { LVTH_COLS = 5 }; /* the collection's tiles */
enum { LVTH_ACT_SYNC = 1, LVTH_ACT_ACCOUNT };
enum {
    LVTH_GAP,
    LVTH_SMALL_GAP,
    LVTH_HERO,
    LVTH_NOTE,
    LVTH_SIGNIN,
    LVTH_STATUS,
    LVTH_WAIT,
    LVTH_WHY,
    LVTH_FEED, /* the view's feed, a row of it */
    LVTH_CHIPS,
    LVTH_SHELF, /* lvth.shelf */
    LVTH_SONGS,
    LVTH_TILES
};
enum { LVTH_S_NEW, LVTH_S_TOP, LVTH_S_RISING, LVTH_S_COL, LVTH_S_N };
enum { LVTH_P_NEW, LVTH_P_SONGS, LVTH_P_STAFF, LVTH_P_TOP, LVTH_P_RISING, LVTH_P_N }; /* Discover's, from the top */
enum { LVTH_C_GENRES, LVTH_C_MOODS, LVTH_C_DECADES, LVTH_C_NEW, LVTH_C_TOP, LVTH_C_RISING, LVTH_C_HIRES, LVTH_C_N };

static struct {
    void *win;
    lvc_model m;
    lvc_tabs tabs;
    lvu_nav nav[4];
    struct {
        unsigned char what, k;
    } row[LVTH_ITEMS];
    int nrows, in, spin, tab, asked; /* asked: the user's own Refresh runs */
    int reach, more; /* the parts of Discover asked for so far; 1: the next is due as its place comes near */
    int off[LVTH_TABS], shelf_off[LVC_SHELVES], sheet;
    unsigned gen, next;
    char status[128];
    const char *why;
    lvc_bighero_data hero;
    lvtd_feed feed, staff;
    lvtd_shelf shelf[LVTH_S_N];
    lvtd_songs top;
    lvc_chips_data chips;
    lvc_tile tile[LVTH_COLS];
    lvc_tiles_data tiles;
} lvth __attribute__((section(".scratch")));

/* The line at the top says only what the page does not show by itself: the first sync, one the user asked for, no Wi-Fi,
 * a session that is over, a server that is not there. 0: nothing to say. */
static int lvth_status(void) {
    int code = TD_OK, st = tda_state(TD_K_SYNC, "", &code), count[4] = {0};
    const char *text = (const char *)0;
    if (st != TD_ST_LOAD) lvth.asked = 0;
    lvth.spin = 0;
    if (st == TD_ST_LOAD) {
        tda_col_summary(count, (td_album_t *)0, 0);
        if (lvth.asked || !(count[0] | count[1] | count[2] | count[3])) text = "Syncing…", lvth.spin = 1;
    } else if (get_wifisignal() <= 0)
        text = "Not Connected";
    else if (st == TD_ST_FAIL && code == TD_UNAUTH)
        text = "Session expired";
    else if (st == TD_ST_FAIL && code != TD_NOWIFI)
        text = "Can't connect to the server";
    td_str_copy(lvth.status, sizeof lvth.status, text ? TR(text) : "");
    return text != (const char *)0;
}

static void lvth_add(int what, int k) {
    if (lvth.nrows >= LVTH_ITEMS) return;
    lvth.row[lvth.nrows].what = (unsigned char)what, lvth.row[lvth.nrows++].k = (unsigned char)k;
}

/* Nothing to show of the view: why, or that it is on its way. */
static void lvth_none(int st, int code) {
    if (st == TD_ST_LOAD) {
        lvth_add(LVTH_WAIT, 1);
        return;
    }
    lvth.why = lvtd_why(st, code);
    lvth_add(LVTH_WHY, 0);
}

static void lvth_add_feed(const lvtd_feed *f) {
    int k;
    for (k = 0; k < f->rows; ++k) lvth_add(LVTH_FEED, k);
}

static void lvth_for_you(void) {
    int code = TD_OK, st = tda_state(TD_K_FEED, lvth.feed.key, &code);
    lvtd_feed_read(&lvth.feed);
    lvth_add_feed(&lvth.feed);
    if (!lvth.feed.rows)
        lvth_none(st, code);
    else if (st == TD_ST_LOAD && !lvth.feed.whole)
        lvth_add(LVTH_WAIT, 0);
}

static const struct {
    short ex, at;
    const char *head;
} lvth_list[] = {[LVTH_S_NEW] = {TD_EX_NEW_ALBUMS, LVTH_AT_NEW, "New Albums"},
                 [LVTH_S_TOP] = {TD_EX_TOP_ALBUMS, LVTH_AT_TOP, "Top Albums"},
                 [LVTH_S_RISING] = {TD_EX_RISING_ALBUMS, LVTH_AT_RISING, "Rising Albums"},
                 [LVTH_S_COL] = {-1, LVTH_AT_COL, ""}};

static int lvth_ex_state(int ex, int *code) {
    char key[TD_EX_KEY];
    td_explore_key(ex, "", key, sizeof key);
    return tda_state(TD_K_EXPLORE, key, code);
}

static lvtd_shelf *lvth_shelf(int k) {
    lvtd_shelf *s = &lvth.shelf[k];
    if (!s->win) lvtd_shelf_begin(s, lvth.win), s->data.at = lvth_list[k].at, s->max = LVTD_SHELF_FEW;
    return s;
}

/* A shelf of Discover: 1 once it is there or never will be, 0 while it is on its way. */
static int lvth_ex_shelf(int k) {
    lvtd_shelf *s = lvth_shelf(k);
    td_albums_t a;
    tda_explore_albums(lvth_list[k].ex, "", &a);
    if (a.n || !s->data.n) lvtd_shelf_set(s, TR(lvth_list[k].head), a.v, a.n);
    tda_free_albums(&a);
    if (s->data.n) lvth_add(LVTH_SHELF, k);
    return s->data.n || lvth_ex_state(lvth_list[k].ex, (int *)0) != TD_ST_LOAD;
}

static int lvth_ex_songs(void) {
    void *scope = tds_explore_scope(TD_EX_TOP_TRACKS, "", "");
    void *list = scope ? lib_td.list(&lib_td, LS_SONGS, deque_at(scope, 0)) : (void *)0;
    deque_destroy(scope);
    if (!lvth.top.win) lvtd_songs_begin(&lvth.top, lvth.win), lvth.top.max = LVTH_TOP_SONGS;
    if (list || !lvth.top.data.n) lvtd_songs_set(&lvth.top, TR("Top Tracks"), list);
    lvth.top.data.rank = 1;
    if (lvth.top.data.n) lvth_add(LVTH_SONGS, 0);
    return lvth.top.data.n || lvth_ex_state(TD_EX_TOP_TRACKS, (int *)0) != TD_ST_LOAD;
}

static int lvth_staff(void) {
    lvtd_feed_read(&lvth.staff);
    lvth_add_feed(&lvth.staff);
    return lvth.staff.whole || tda_state(TD_K_FEED, lvth.staff.key, (int *)0) != TD_ST_LOAD;
}

/* A part's rows; 1 as lvth_ex_shelf. */
static int lvth_part(int k) {
    return k == LVTH_P_SONGS   ? lvth_ex_songs()
           : k == LVTH_P_STAFF ? lvth_staff()
                               : lvth_ex_shelf(k == LVTH_P_NEW   ? LVTH_S_NEW
                                               : k == LVTH_P_TOP ? LVTH_S_TOP
                                                                 : LVTH_S_RISING);
}

/* The rows come from the top: what is under one still on its way waits for it, so nothing moves as the rest arrives. */
static void lvth_discover(void) {
    static const char *const names[LVTH_C_N] = {"Genres", "Moods", "Decades", "New", "Top", "Rising", "hr"};
    int k, had, code = TD_OK, st;
    lvth.chips.at = LVTH_AT_CHIPS, lvth.chips.n = LVTH_C_N;
    for (k = 0; k < LVTH_C_N; ++k) lvth.chips.name[k] = TR(names[k]);
    lvth_add(LVTH_CHIPS, 0), lvth_add(LVTH_SMALL_GAP, 0);
    had = lvth.nrows;
    for (k = 0; k < lvth.reach && lvth_part(k);) ++k;
    lvth.more = k == lvth.reach && k < LVTH_P_N;
    if (k < LVTH_P_N) {
        lvth_add(LVTH_WAIT, lvth.nrows == had);
    } else if (lvth.nrows == had) {
        st = lvth_ex_state(TD_EX_NEW_ALBUMS, &code);
        lvth_none(st, code);
    }
}

static void lvth_collection(void) {
    static const char *const names[LVTH_COLS] = {"Playlists", "Albums", "Tracks", "Artists", "Downloads"};
    static const char *const icons[LVTH_COLS] = {"pod_ic_td_playlists", "pod_ic_td_albums", "pod_ic_td_tracks",
                                                 "pod_ic_td_artists", "pod_ic_td_downloads"};
    td_recent_t *rec = calloc(LVC_SHELF_MAX, sizeof *rec);
    lvtd_shelf *s = lvth_shelf(LVTH_S_COL);
    int k, got = rec ? tda_recent_list(rec, LVC_SHELF_MAX) : 0;
    lvth.tiles.tile = lvth.tile, lvth.tiles.n = LVTH_COLS;
    for (k = 0; k < LVTH_COLS; ++k) lvth.tile[k].glyph = icons[k], lvth.tile[k].name = TR(names[k]);
    lvth_add(LVTH_TILES, 0);
    s->max = got ? 0 : LVTD_SHELF_FEW;
    if (got) {
        lvtd_shelf_set_recent(s, TR("Recent Activity"), rec, got);
    } else {
        int count[4];
        td_album_t *fresh = calloc(LVC_SHELF_MAX, sizeof *fresh);
        lvtd_shelf_set(s, TR("Recently Added"), fresh, fresh ? tda_col_summary(count, fresh, LVC_SHELF_MAX) : 0);
        free(fresh);
    }
    s->data.no_all = got > 0;
    free(rec);
    if (s->data.n) lvth_add(LVTH_SMALL_GAP, 0), lvth_add(LVTH_SHELF, LVTH_S_COL);
}

static const lvtd_feed *lvth_feed(void) { return lvth.tab == LVTH_FOR_YOU ? &lvth.feed : &lvth.staff; }

static void lvth_item(int i, lvc_item *out) {
    int k;
    if (i < 0 || i >= lvth.nrows) return;
    k = lvth.row[i].k;
    out->kind = LVC_CUSTOM;
    switch (lvth.row[i].what) {
    case LVTH_GAP:
        out->kind = LVC_GAP, out->max_v = 28;
        break;
    case LVTH_SMALL_GAP:
        out->kind = LVC_GAP, out->max_v = 12;
        break;
    case LVTH_HERO:
        out->tail = LVC_CUST_BIGHERO, out->extra = &lvth.hero, out->max_v = lvc_bighero_h(&lvth.hero);
        break;
    case LVTH_NOTE:
        out->kind = LVC_NOTE, out->flags = LVC_F_CENTER;
        out->title = TR("Sign in with your phone, no typing here");
        break;
    case LVTH_SIGNIN:
        out->kind = LVC_PILL, out->flags = LVC_F_ACCENT, out->min_v = LVTD_PILL_W;
        out->title = TR("Sign In");
        break;
    case LVTH_STATUS:
        out->tail = LVC_CUST_STATUS, out->max_v = LVC_STATUS_H;
        out->title = lvth.status, out->glyph = "nd_st_off", out->flags = lvth.spin ? LVC_F_SPIN : 0;
        break;
    case LVTH_WAIT:
        out->kind = LVC_GAP, out->flags = LVC_F_SPIN, out->max_v = k ? LVTH_WAIT_H : LVTH_WAIT_ROW_H;
        break;
    case LVTH_WHY:
        out->kind = LVC_NOTE, out->flags = LVC_F_CENTER, out->title = lvth.why;
        break;
    case LVTH_FEED:
        lvtd_feed_item(lvth_feed(), k, out);
        break;
    case LVTH_CHIPS:
        out->tail = LVC_CUST_CHIPS, out->max_v = LVC_CHIPS_H, out->extra = &lvth.chips;
        break;
    case LVTH_SHELF:
        out->tail = LVC_CUST_SHELF, out->max_v = lvtd_shelf_h(&lvth.shelf[k]), out->extra = &lvth.shelf[k].data;
        break;
    case LVTH_SONGS:
        out->tail = LVC_CUST_SONGS, out->max_v = LVC_SONGS_H(lvth.top.data.n), out->extra = &lvth.top.data;
        break;
    case LVTH_TILES:
        out->tail = LVC_CUST_TILES, out->max_v = LVC_TILES_H(lvth.tiles.n), out->extra = &lvth.tiles;
        break;
    }
}

static void lvth_model(void) {
    static const lvu_nav nav[4] = {{7, 44, LVC_BACK, "ah_nav_back", "ah_nav_back_down"},
                                   {NAV_CF_X, NAV_VIEW_W, LVTH_NAV_SEARCH, "pod_nav_search", "pod_nav_search_down"},
                                   {NAV_VIEW_X, NAV_VIEW_W, LVL_MORE, "pod_nav_moremid", "pod_nav_moremid_down"},
                                   {260, 60, LVC_RIGHT, "ah_nav_play", "ah_nav_play_down"}};
    static const char *const names[LVTH_TABS] = {"For You", "Discover", "Collection"};
    static const char *const icons[LVTH_TABS] = {"td_tab_foryou", "td_tab_discover", "td_tab_collection"};
    int rev = lvth.m.rev, k, said;
    lvth.in = tda_signed_in();
    memset(&lvth.m, 0, sizeof lvth.m);
    lvth.nrows = 0;
    lvth.m.item = lvth_item;
    lvth.m.right_kind = 1;
    if (lvth.in) {
        memcpy(lvth.nav, nav, sizeof nav);
        lvth.m.title = TR(names[lvth.tab]), lvth.m.large_title = 1;
        lvth.m.nav = lvth.nav, lvth.m.nnav = 4, lvth.m.title_end = NAV_CF_X;
        lvth.tabs.n = LVTH_TABS, lvth.tabs.at = lvth.tab;
        for (k = 0; k < LVTH_TABS; ++k) lvth.tabs.glyph[k] = icons[k];
        lvth.m.tabs = &lvth.tabs;
        said = lvth_status();
        if (said) lvth_add(LVTH_STATUS, 0);
        if (lvth.tab == LVTH_FOR_YOU)
            lvth_for_you();
        else if (lvth.tab == LVTH_DISCOVER)
            lvth_discover();
        else
            lvth_collection();
        k = lvth.row[lvth.nrows - 1].what;
        if (said && (k == LVTH_WHY || (k == LVTH_WAIT && lvth.row[lvth.nrows - 1].k))) /* (the view says it itself) */
            memmove(lvth.row, lvth.row + 1, (unsigned)--lvth.nrows * sizeof lvth.row[0]);
    } else {
        lvth.spin = 0;
        lvth.hero.side = 80, lvth.hero.glyph = "pod_es_tidal", lvth.hero.title = "TIDAL";
        lvth.hero.text = TR("Stream lossless music from your TIDAL account");
        lvth.m.title = "";
        lvth_add(LVTH_GAP, 0), lvth_add(LVTH_HERO, 0), lvth_add(LVTH_GAP, 0);
        lvth_add(LVTH_NOTE, 0), lvth_add(LVTH_SIGNIN, 0);
    }
    lvth.m.count = lvth.nrows;
    lvth.m.rev = rev + 1;
}

/* What the views hold; the next account's is another's. */
static void lvth_drop(void) {
    int k;
    for (k = 0; k < LVTH_S_N; ++k)
        if (lvth.shelf[k].win) lvtd_shelf_end(&lvth.shelf[k]);
    if (lvth.top.win) lvtd_songs_end(&lvth.top);
    memset(lvth.shelf, 0, sizeof lvth.shelf), memset(&lvth.top, 0, sizeof lvth.top);
    memset(lvth.off, 0, sizeof lvth.off);
    if (lvth.feed.win) lvtd_feed_end(&lvth.feed);
    if (lvth.staff.win) lvtd_feed_end(&lvth.staff);
}

static void lvth_views(void) {
    int k;
    lvtd_feed_begin(&lvth.feed, lvth.win, TD_FEED_FOR_YOU, LVTH_AT_FEED, LVTD_FEED_SHELVES);
    lvtd_feed_begin(&lvth.staff, lvth.win, TD_FEED_STAFF, LVTH_AT_STAFF, LVTH_AT_END - LVTH_AT_STAFF);
    lvth.reach = LVTH_REACH;
    /* Without Wi-Fi there is only what is on the card. A tab stays as the Wi-Fi comes back: nothing turns by itself. */
    lvth.tab = get_wifisignal() > 0 ? LVTH_FOR_YOU : LVTH_COLLECTION;
    for (k = 0; k < LVTH_TABS; ++k)
        lvth.off[k] = SG_TITLE_H; /* the title in the navbar: a pull down has the large one */
}

static void lvth_refresh(void) {
    int was = lvth.in;
    if (tda_signed_in() != was) lvth_drop(), lvth_views();
    lvth_model();
    if (lvth.in != was) /* another navbar and title */
        lvc_reload(&lvth.m, -1, 0);
    else
        lvc_redraw();
}

/* What is due of the collection, For You and, as far as it has been seen, Discover. again: only what failed for now, so
 * that no list changes under a finger. */
static void lvth_sync(int again) {
    static const short ex[LVTH_P_N] = {[LVTH_P_NEW] = TD_EX_NEW_ALBUMS,
                                       [LVTH_P_SONGS] = TD_EX_TOP_TRACKS,
                                       [LVTH_P_TOP] = TD_EX_TOP_ALBUMS,
                                       [LVTH_P_RISING] = TD_EX_RISING_ALBUMS};
    int st = tda_state(TD_K_SYNC, "", (int *)0), k;
    if (!tda_signed_in()) return;
    if (st == TD_ST_OK ? !again && tda_sync_due() : tda_may_fetch(TD_K_SYNC, "")) tda_sync();
    if (!again || tda_state(TD_K_FEED, TD_FEED_FOR_YOU, (int *)0) == TD_ST_FAIL) lvtd_feed_ask(&lvth.feed);
    if (lvth.tab != LVTH_DISCOVER) return;
    if (get_wifisignal() <= 0) lvth.reach = LVTH_P_N; /* (nothing is asked for: what is there, or why nothing) */
    for (k = 0; k < lvth.reach; ++k) {
        char key[TD_EX_KEY];
        if (k == LVTH_P_STAFF) {
            if (!again || tda_state(TD_K_FEED, TD_FEED_STAFF, (int *)0) == TD_ST_FAIL) lvtd_feed_ask(&lvth.staff);
            continue;
        }
        td_explore_key(ex[k], "", key, sizeof key);
        if (again && tda_state(TD_K_EXPLORE, key, (int *)0) != TD_ST_FAIL) continue;
        if (tda_may_fetch(TD_K_EXPLORE, key)) tda_fetch_explore(ex[k], "");
    }
}

/* The next part of Discover, asked for as the end of those there are comes near the view. */
static int lvth_reach_on(void) {
    if (lvth.tab != LVTH_DISCOVER || !lvth.more || !lvc_item_near(lvth.nrows - 1, LVTH_NEAR)) return 0;
    ++lvth.reach;
    lvth_sync(0);
    lvth.gen = tda_gen();
    lvth_refresh();
    return 1;
}

static void lvth_card(void) {
    lvl_choice c[2];
    memset(c, 0, sizeof c);
    c[0].label = TR("Refresh"), c[0].icon = "pod_ic_vsrefresh", c[0].id = LVTH_ACT_SYNC;
    c[0].red = tda_state(TD_K_SYNC, "", (int *)0) == TD_ST_LOAD ? 2 : 0;
    c[1].label = TR("Settings"), c[1].icon = "pod_ic_vssettings", c[1].id = LVTH_ACT_ACCOUNT;
    lvm_card(c, 2, LVL_PICK);
}

static void lvth_open_col(int k) {
    if (k == 0)
        playlists_open_src(&lib_td);
    else if (k == 1)
        albums_open_src(&lib_td, (void *)0);
    else if (k == 2)
        songs_open_src(&lib_td, LS_SONGS, TR("Tracks"));
    else if (k == 3)
        artists_open_src(&lib_td);
    else if (k == 4)
        songs_open_src(&lib_td, LS_DOWNLOADED, TR("Downloads"));
}

static void lvth_chip(int k) {
    static const signed char browse[LVTH_C_N] = {
        [LVTH_C_GENRES] = LVTD_GENRES, [LVTH_C_MOODS] = -1,           [LVTH_C_DECADES] = -1, [LVTH_C_NEW] = LVTD_NEW,
        [LVTH_C_TOP] = LVTD_TOP,       [LVTH_C_RISING] = LVTD_RISING, [LVTH_C_HIRES] = -1};
    if (k < 0 || k >= LVTH_C_N) return;
    if (browse[k] >= 0)
        lvtd_browse_open(browse[k]);
    else
        lvtd_page_open(k == LVTH_C_MOODS     ? "pages/moods"
                       : k == LVTH_C_DECADES ? "pages/genre_decades"
                                             : "pages/hires",
                       lvth.chips.name[k]);
}

static void lvth_tap(int row, int sub) { /* sub -1: LVC_TAP */
    int k = lvth.row[row].k;
    switch (lvth.row[row].what) {
    case LVTH_SIGNIN:
        lvtd_auth_open();
        break;
    case LVTH_FEED:
        if (lvtd_feed_tap(lvth.tab == LVTH_FOR_YOU ? &lvth.feed : &lvth.staff, k, sub)) lvth.sheet = 1;
        break;
    case LVTH_CHIPS:
        lvth_chip(sub);
        break;
    case LVTH_TILES:
        lvth_open_col(sub);
        break;
    case LVTH_SONGS:
        if (sub == LVC_SHELF_ALL)
            lvtd_list_open(TD_EX_TOP_TRACKS, "", TR("Top Tracks"));
        else if (sub >= 0 && lvtd_songs_tap(&lvth.top, sub, (lvp_start_t)0))
            lvth.sheet = 1;
        break;
    case LVTH_SHELF:
        if (sub != LVC_SHELF_ALL)
            lvtd_shelf_open(&lvth.shelf[k], sub);
        else if (k != LVTH_S_COL)
            lvtd_list_open(lvth_list[k].ex, "", TR(lvth_list[k].head));
        else if (!lvth.shelf[k].data.no_all)
            albums_open_src(&lib_td, (void *)0);
        break;
    }
}

static void lvth_turn(int tab) {
    if (tab < 0 || tab >= LVTH_TABS || tab == lvth.tab) return;
    lvth.off[lvth.tab] = lvc_off();
    lvth.tab = tab;
    lvth_sync(0);
    lvth.gen = tda_gen();
    lvth_model();
    lvc_redraw(); /* (lays the rows out: the place is one of the new view's) */
    lvc_scroll_to(lvth.off[tab]);
}

static void lvth_act(int what, int arg) {
    if (lvp_act(what, arg)) return;
    if (what == LVU_BACK || what == LVC_BACK) {
        lvh_back();
    } else if (what == LVC_RIGHT) {
        if (!lvh_player()) m1_open_now_playing();
    } else if (what == LVC_TAB) {
        lvth_turn(arg);
    } else if (what == LVC_CUSTOM_TAP && arg >> 12 < lvth.nrows) {
        lvtd_tap_from(arg);
        lvth_tap(arg >> 12, arg & 0xFFF);
        lvh_morph_clear();
    } else if (what == LVC_TAP && arg >= 0 && arg < lvth.nrows) {
        lvth_tap(arg, -1);
    } else if (what == LVM_ROW) {
        lvt_pick(arg);
    } else if (what == LVTH_NAV_SEARCH) {
        search_open_src(&lib_td);
    } else if (what == LVL_MORE) {
        lvth_card();
    } else if (what == LVL_PICK && arg == LVTH_ACT_SYNC) {
        if (tda_sync() == TD_NOWIFI) pod_toast(TR("Connect to Wi-Fi first"));
        lvth.asked = 1;
        if (get_wifisignal() > 0) tda_refresh_lists(), lvth_sync(0);
        lvth_refresh();
    } else if (what == LVL_PICK && arg == LVTH_ACT_ACCOUNT) {
        lvtd_account_open();
    }
}

static int lvth_covers(void) {
    unsigned t0 = time_now_ms();
    int i, was = -1, left = LVTD_BURST_MAX, did = 0;
    for (i = 0; i < lvth.nrows && left > 0 && time_now_ms() - t0 < LVTD_BURST_MS; ++i) {
        int what = lvth.row[i].what, k = lvth.row[i].k;
        if (what == LVTH_FEED && was != LVTH_FEED) {
            if (lvtd_feed_work_burst(lvth.tab == LVTH_FOR_YOU ? &lvth.feed : &lvth.staff, i, t0, &left)) did = 1;
            was = what;
            continue;
        }
        was = what;
        if (!lvc_item_near(i, LVTH_NEAR)) continue;
        if ((what == LVTH_SHELF && lvtd_shelf_work_burst(&lvth.shelf[k], t0, &left)) ||
            (what == LVTH_SONGS && lvtd_songs_work_burst(&lvth.top, t0, &left)))
            did = 1;
    }
    return did;
}

static int lvth_work(void) {
    unsigned now = time_now_ms();
    if (lvp_on()) return lvp_work();
    if (lvu_busy() || lvc_custom_busy()) return 0; /* (a press keeps the album under it) */
    if ((int)(now - lvth.next) >= 0) {
        unsigned g = tda_gen();
        lvth.next = now + LVTH_TICK_MS;
        lvth_sync(1);
        if (g != lvth.gen) {
            lvth.gen = g;
            lvth_refresh();
            return 1;
        }
    }
    if (lvth.sheet && !lvt_menu()) { /* it has closed: a star may have changed */
        lvth.sheet = 0;
        lvth_refresh();
        return 1;
    }
    return lvth_reach_on() || lvth_covers();
}

static void lvth_front(void) {
    int k;
    if (lvp_front()) return;
    lvth_sync(0);
    lvth.gen = tda_gen();
    lvth.next = time_now_ms() + LVTH_TICK_MS;
    lvtd_feed_retry(&lvth.feed);
    lvtd_feed_retry(&lvth.staff);
    for (k = 0; k < LVTH_S_N; ++k) lvtd_shelf_retry(&lvth.shelf[k]);
    lvtd_songs_retry(&lvth.top);
    lvth_refresh();
}

static lvh_park_mode lvth_park(void) { return lvc_custom_busy() ? LVH_PARK_BLOCKED : LVH_PARK_READY; }

static void lvth_suspend(void) {
    int k;
    if (lvth.sheet) rowmenu_close(lvt_sheet(lvth.win));
    lvth.off[lvth.tab] = lvc_off();
    for (k = 0; k < LVC_SHELVES; ++k) lvth.shelf_off[k] = lvc_shelf_off(k);
}

static void lvth_wake(void) {
    int was = lvth.in, k;
    lvc_tiles_init();
    for (k = 0; k < LVC_SHELVES; ++k) lvc_shelf_to(k, lvth.shelf_off[k]);
    if (tda_signed_in() != was) lvth_drop(), lvth_views();
    lvth_model();
    lvc_give(&lvth.m, lvth.in == was ? lvth.off[lvth.tab] : -1);
}

static void lvth_end(void) {
    lvp_drop();
    lvth_drop();
    lvt_end(lvth.win);
    memset(&lvth, 0, sizeof lvth);
}

static int lvth_begin(void *win) {
    int k;
    memset(&lvth, 0, sizeof lvth);
    lvth.win = win;
    lvth.in = tda_signed_in();
    lvth_views();
    lvth_sync(0);
    lvth.gen = tda_gen();
    lvth.next = time_now_ms() + LVTH_TICK_MS;
    lvc_tiles_init();
    for (k = 0; k < LVC_SHELVES; ++k) lvc_shelf_to(k, 0);
    lvth_model();
    lvc_give(&lvth.m, -1);
    return 0;
}

int lvtd_root_open(void) {
    static const lvh_page page = {
        .name = "LVGL TIDAL",
        .view = &lvc_view,
        .begin = lvth_begin,
        .act = lvth_act,
        .work = lvth_work,
        .front = lvth_front,
        .end = lvth_end,
        .dark = lvp_dark,
        .park = lvth_park,
        .suspend = lvth_suspend,
        .wake = lvth_wake,
        .player = 1,
    };
    return lvh_open(&page);
}
