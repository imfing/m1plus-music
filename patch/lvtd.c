/* TIDAL's lists behind Discover (patch/lvtd.h, docs/modules/tidal.md): New, Top, Rising or a genre as its playlists shelf (where
 * TIDAL has one), its first tracks as rows, and its albums shelf (falling back to tiles when a feed is empty); Genres
 * as a card of rows, one of which opens such a page in the same window.
 */
#include "offsets.inc"
#include "stock.h"
#include "i18n.h"
#include "home.h"
#include "common.h"
#include "entries.h"
#include "libsrc.h"
#include "albums.h"
#include "playlists.h"
#include "search.h"
#include "tdapi.h"
#include "tdsrc.h"
#include "lvhost.h"
#include "lvtd.h"
#include "lvtdshelf.h"
#include "lvtdfeed.h"
#include "rowmenu.h"
#include "songops.h"
#include "covercache.h"

#define LVTD_TICK_MS 500
#define LVTD_WAIT_H 64
#define LVTD_WAIT_PAGE_H 330 /* alone: in the middle of the page */

int lvu_text_w(const char *text, unsigned px); /* patch/lvgl/lvcore.c: only while LVGL is up */

enum { LVTD_NAV_SEARCH = LVL_OWN };
enum { LVTD_ROW_NOTE, LVTD_ROW_SHELF, LVTD_ROW_SONGS, LVTD_ROW_LISTS, LVTD_ROW_TILES, LVTD_ROW_WAIT };
enum { LVTD_SONGS, LVTD_PLAYLISTS };

static const signed char lvtd_feeds_of[4][3] = {
    /* albums, songs, playlists (-1: TIDAL has none) */
    [LVTD_NEW] = {TD_EX_NEW_ALBUMS, TD_EX_NEW_TRACKS, TD_EX_NEW_PLAYLISTS},
    [LVTD_TOP] = {TD_EX_TOP_ALBUMS, TD_EX_TOP_TRACKS, -1},
    [LVTD_RISING] = {TD_EX_RISING_ALBUMS, TD_EX_RISING_TRACKS, -1},
    [LVTD_GENRES] = {TD_EX_GENRE_ALBUMS, TD_EX_GENRE_TRACKS, TD_EX_GENRE_PLAYLISTS}};

static struct {
    void *win;
    lvc_model m;
    int what; /* LVTD_* */
    int in; /* Genres: one is open */
    int off, shelf_off[LVC_SHELVES], genres_off;
    int sheet; /* a song's menu has been opened */
    char title[64], gpath[64]; /* the open genre's; else "" */
    unsigned gen, next;
    unsigned char rows[4]; /* what stands where; Genres: a note or the wait, or none and a row per genre */
    const char *note;
    lvtd_shelf shelf;
    lvtd_shelf lists; /* New's and a genre's playlists; elsewhere, and without any, a tile */
    lvtd_songs songs; /* the feed's first tracks; without any, a tile */
    td_genres_t genres;
    lvc_tile tile[2];
    unsigned char tile_is[2]; /* LVTD_SONGS, LVTD_PLAYLISTS */
    lvc_tiles_data tiles;
} lvtd __attribute__((section(".scratch")));

static int lvtd_want __attribute__((section(".scratch"))); /* lvtd_browse_open's, for begin */

static int lvtd_is_list(void) { return lvtd.what == LVTD_GENRES && !lvtd.in; }

/* The feed of which: 0 albums, 1 songs, 2 playlists. */
static void lvtd_key(int which, char key[TD_EX_KEY]) {
    td_explore_key(lvtd_feeds_of[lvtd.what][which], lvtd.gpath, key, TD_EX_KEY);
}

/* The state of a feed, or of the genres (key ""), asked for if it never was or the Wi-Fi is back. */
static int lvtd_ask(int which, int *code) {
    char key[TD_EX_KEY] = "";
    int kind = lvtd_is_list() ? TD_K_GENRES : TD_K_EXPLORE, st;
    if (kind == TD_K_EXPLORE) lvtd_key(which, key);
    *code = TD_OK;
    st = tda_state(kind, key, code);
    if (st == TD_ST_NONE || (st == TD_ST_FAIL && *code == TD_NOWIFI && get_wifisignal() > 0)) {
        if (kind == TD_K_GENRES)
            tda_fetch_genres();
        else
            tda_fetch_explore(lvtd_feeds_of[lvtd.what][which], lvtd.gpath);
        st = tda_state(kind, key, code);
    }
    return st;
}

static int lvtd_has_songs(void) { return !lvtd_is_list(); }

static int lvtd_has_lists(void) { return !lvtd_is_list() && lvtd_feeds_of[lvtd.what][2] >= 0; }

static void lvtd_read_songs(void) {
    void *scope = tds_explore_scope(lvtd_feeds_of[lvtd.what][1], lvtd.gpath, "");
    if (!scope) return;
    lvtd_songs_set(&lvtd.songs, TR("Tracks"), lib_td.list(&lib_td, LS_SONGS, deque_at(scope, 0)));
    deque_destroy(scope);
}

static void lvtd_read_lists(void) {
    td_playlists_t p;
    tda_explore_playlists(lvtd_feeds_of[lvtd.what][2], lvtd.gpath, &p);
    lvtd_shelf_set_lists(&lvtd.lists, TR("Playlists"), p.v, p.n, TD_REC_PLAYLIST);
    tda_free_playlists(&p);
}

static void lvtd_read_albums(void) {
    td_albums_t a;
    tda_explore_albums(lvtd_feeds_of[lvtd.what][0], lvtd.gpath, &a);
    lvtd_shelf_set(&lvtd.shelf, TR("Albums"), a.v, a.n);
    tda_free_albums(&a);
}

static void lvtd_add_tile(int is, const char *glyph, const char *name) {
    lvtd.tile[lvtd.tiles.n].glyph = glyph, lvtd.tile[lvtd.tiles.n].name = name;
    lvtd.tile_is[lvtd.tiles.n++] = (unsigned char)is;
}

const char *lvtd_why(int st, int code) {
    return TR(st != TD_ST_FAIL    ? "Nothing here yet"
              : code == TD_NOWIFI ? "Connect to Wi-Fi first"
              : code == TD_UNAUTH ? "Session expired"
                                  : "Can't connect to the server");
}

/* The rows of a page of feeds. They come from the top: what is under a feed still on its way waits for it, so nothing
 * on the page moves as the rest arrives. */
static int lvtd_feeds(void) {
    int code, lists = lvtd_has_lists() ? lvtd_ask(2, &code) : TD_ST_NONE;
    int songs = lvtd_has_songs() ? lvtd_ask(1, &code) : TD_ST_NONE, albums = lvtd_ask(0, &code), n = 0, wait;
    if (lvtd_has_lists()) lvtd_read_lists();
    if (lvtd_has_songs()) lvtd_read_songs();
    lvtd_read_albums();
    lvtd.note = lvtd.shelf.data.n || albums != TD_ST_FAIL ? (const char *)0 : lvtd_why(albums, code);
    if (lvtd.lists.data.n) lvtd.rows[n++] = LVTD_ROW_LISTS;
    wait = !lvtd.lists.data.n && lists == TD_ST_LOAD;
    if (!wait && lvtd.songs.data.n) lvtd.rows[n++] = LVTD_ROW_SONGS;
    wait |= !lvtd.songs.data.n && songs == TD_ST_LOAD;
    if (!wait && lvtd.shelf.data.n) lvtd.rows[n++] = LVTD_ROW_SHELF;
    wait |= !lvtd.shelf.data.n && albums == TD_ST_LOAD;
    if (wait) {
        lvtd.rows[n++] = LVTD_ROW_WAIT;
        return n;
    }
    if (lvtd.note) lvtd.rows[n++] = LVTD_ROW_NOTE;
    lvtd.tiles.tile = lvtd.tile, lvtd.tiles.n = 0;
    if (!lvtd.songs.data.n) lvtd_add_tile(LVTD_SONGS, "pod_ic_td_tracks", TR("Tracks"));
    if (lvtd_feeds_of[lvtd.what][2] >= 0 && !lvtd.lists.data.n)
        lvtd_add_tile(LVTD_PLAYLISTS, "pod_ic_td_playlists", TR("Playlists"));
    if (lvtd.tiles.n) lvtd.rows[n++] = LVTD_ROW_TILES;
    return n;
}

static int lvtd_genres(void) {
    int code, st = lvtd_ask(0, &code);
    tda_free_genres(&lvtd.genres);
    if (tda_genres(&lvtd.genres)) return lvtd.genres.n;
    lvtd.note = st == TD_ST_FAIL ? lvtd_why(st, code) : TR("No genres");
    lvtd.rows[0] = st == TD_ST_LOAD ? LVTD_ROW_WAIT : LVTD_ROW_NOTE;
    return 1;
}

static void lvtd_item(int i, lvc_item *out) {
    if (i < 0 || i >= lvtd.m.count) return;
    if (lvtd_is_list() && lvtd.genres.n) {
        out->kind = LVC_ROW, out->title = lvtd.genres.v[i].name, out->tail = LVC_TAIL_CHEVRON;
        return;
    }
    out->kind = LVC_CUSTOM;
    if (lvtd.rows[i] == LVTD_ROW_WAIT)
        out->kind = LVC_GAP, out->flags = LVC_F_SPIN, out->max_v = i ? LVTD_WAIT_H : LVTD_WAIT_PAGE_H;
    else if (lvtd.rows[i] == LVTD_ROW_NOTE)
        out->kind = LVC_NOTE, out->flags = LVC_F_CENTER, out->title = lvtd.note;
    else if (lvtd.rows[i] == LVTD_ROW_SHELF)
        out->tail = LVC_CUST_SHELF, out->max_v = LVC_SHELF_H + LVC_SHELF_NOTE_H, out->extra = &lvtd.shelf.data;
    else if (lvtd.rows[i] == LVTD_ROW_LISTS)
        out->tail = LVC_CUST_SHELF, out->max_v = LVC_SHELF_H, out->extra = &lvtd.lists.data;
    else if (lvtd.rows[i] == LVTD_ROW_SONGS)
        out->tail = LVC_CUST_SONGS, out->max_v = LVC_SONGS_H(lvtd.songs.data.n), out->extra = &lvtd.songs.data;
    else
        out->tail = LVC_CUST_TILES, out->max_v = LVC_TILES_H(lvtd.tiles.n), out->extra = &lvtd.tiles;
}

static void lvtd_model(void) {
    static const char *const titles[] = {"New", "Top", "Rising", "Genres"};
    static const lvu_nav nav[3] = {{7, 44, LVC_BACK, "ah_nav_back", "ah_nav_back_down"},
                                   {NAV_VIEW_X, NAV_VIEW_W, LVTD_NAV_SEARCH, "pod_nav_search", "pod_nav_search_down"},
                                   {260, 60, LVC_RIGHT, "ah_nav_play", "ah_nav_play_down"}};
    int rev = lvtd.m.rev;
    memset(&lvtd.m, 0, sizeof lvtd.m);
    lvtd.m.item = lvtd_item, lvtd.m.count = lvtd_is_list() ? lvtd_genres() : lvtd_feeds();
    lvtd.m.title = lvtd.in ? lvtd.title : TR(titles[lvtd.what]);
    lvtd.m.large_title = 1;
    lvtd.m.can_edge_pop = lvtd.in;
    lvtd.m.nav = nav, lvtd.m.nnav = 3, lvtd.m.title_end = NAV_VIEW_X;
    lvtd.m.rev = rev + 1;
}

/* A page of feeds comes up: a failure of last time is asked again. */
static void lvtd_enter(void) {
    char key[TD_EX_KEY] = "";
    int which;
    for (which = 0; which < 3 && !lvtd_is_list(); ++which)
        if (!which || (which == 1 ? lvtd_has_songs() : lvtd_has_lists()))
            lvtd_key(which, key), tda_reopen(TD_K_EXPLORE, key);
    if (lvtd_is_list()) tda_reopen(TD_K_GENRES, "");
    if (!lvtd_is_list())
        lvtd_shelf_begin(&lvtd.shelf, lvtd.win), lvtd.shelf.years = LVTD_YEAR_UNDER, lvtd.shelf.max = LVTD_SHELF_FEW;
    if (lvtd_has_songs()) lvtd_songs_begin(&lvtd.songs, lvtd.win);
    if (lvtd_has_lists())
        lvtd_shelf_begin(&lvtd.lists, lvtd.win), lvtd.lists.data.at = 1, lvtd.lists.max = LVTD_SHELF_FEW;
    lvc_shelf_to(0, 0), lvc_shelf_to(1, 0);
}

static void lvtd_push(int genre) {
    td_str_copy(lvtd.title, sizeof lvtd.title, lvtd.genres.v[genre].name);
    td_str_copy(lvtd.gpath, sizeof lvtd.gpath, lvtd.genres.v[genre].path);
    lvtd.genres_off = lvc_off(), lvtd.in = 1;
    lvtd_enter();
    lvtd_model();
    lvc_reload(&lvtd.m, -1, +1);
}

static void lvtd_back(void) {
    if (!lvtd.in) {
        lvh_back();
        return;
    }
    lvtd.in = 0, lvtd.gpath[0] = 0;
    lvtd_model();
    lvc_reload(&lvtd.m, lvtd.genres_off, -1);
    lvtd_shelf_end(&lvtd.shelf);
    lvtd_shelf_end(&lvtd.lists);
    lvtd_songs_end(&lvtd.songs);
}

/* The title says which list it is; a genre whose name leaves no room for that in the navbar is left out. */
static void lvtd_list_title(char *out, unsigned size, int which) {
    static const char *const feed[4][3] = {[LVTD_NEW] = {"New Albums", "New Tracks", "New Playlists"},
                                           [LVTD_TOP] = {"Top Albums", "Top Tracks", ""},
                                           [LVTD_RISING] = {"Rising Albums", "Rising Tracks", ""}};
    static const char *const genre[3] = {"%s Albums", "%s Tracks", "%s Playlists"};
    static const char *const plain[3] = {"Albums", "Tracks", "Playlists"};
    if (lvtd.what != LVTD_GENRES) {
        td_str_copy(out, size, TR(feed[lvtd.what][which]));
        return;
    }
    wk_subst(out, size, TR(genre[which]), lvtd.title);
    if (lvu_text_w(out, 20) > NAV_VIEW_X - NAV_TITLE_X) td_str_copy(out, size, TR(plain[which]));
}

static void lvtd_open(int which) {
    char title[128];
    lvtd_list_title(title, sizeof title, which);
    lvtd_list_open(lvtd_feeds_of[lvtd.what][which], lvtd.gpath, title);
}

static void lvtd_tap(int row, int sub) {
    if (lvtd.rows[row] == LVTD_ROW_SHELF && sub == LVC_SHELF_ALL)
        lvtd_open(0);
    else if (lvtd.rows[row] == LVTD_ROW_SHELF)
        lvtd_shelf_open(&lvtd.shelf, sub);
    else if (lvtd.rows[row] == LVTD_ROW_LISTS && sub == LVC_SHELF_ALL)
        lvtd_open(2);
    else if (lvtd.rows[row] == LVTD_ROW_LISTS)
        lvtd_shelf_open(&lvtd.lists, sub);
    else if (lvtd.rows[row] == LVTD_ROW_SONGS && sub != LVC_SHELF_ALL)
        lvtd.sheet = lvtd_songs_tap(&lvtd.songs, sub, (lvp_start_t)0);
    else if (lvtd.rows[row] == LVTD_ROW_SONGS)
        lvtd_open(1);
    else if (sub < lvtd.tiles.n)
        lvtd_open(1 + lvtd.tile_is[sub]);
}

static void lvtd_act(int what, int arg) {
    if (lvp_act(what, arg)) return;
    if (what == LVU_BACK || what == LVC_BACK || what == LVC_BACK_POP)
        lvtd_back();
    else if (what == LVC_CUSTOM_TAP && arg >> 12 < lvtd.m.count) {
        lvtd_tap_from(arg);
        lvtd_tap(arg >> 12, arg & 0xFFF);
        lvh_morph_clear();
    } else if (what == LVC_TAP && lvtd_is_list() && (unsigned)arg < (unsigned)lvtd.genres.n)
        lvtd_push(arg);
    else if (what == LVM_ROW)
        lvt_pick(arg);
    else if (what == LVTD_NAV_SEARCH)
        search_open_src(&lib_td);
    else if (what == LVC_RIGHT && !lvh_player())
        m1_open_now_playing();
}

static void lvtd_refresh(void) {
    lvtd.gen = tda_gen();
    lvtd_model();
    lvc_redraw();
}

static int lvtd_work(void) {
    unsigned now = time_now_ms();
    if (lvp_on()) return lvp_work();
    if (lvu_busy() || lvc_custom_busy()) return 0; /* (a press keeps what is under it) */
    if ((int)(now - lvtd.next) >= 0) {
        lvtd.next = now + LVTD_TICK_MS;
        if (tda_gen() != lvtd.gen) {
            lvtd_refresh();
            return 1;
        }
    }
    if (lvtd.sheet && !lvt_menu()) { /* it has closed: a star may have changed */
        lvtd.sheet = 0;
        lvtd_refresh();
        return 1;
    }
    {
        unsigned t0 = time_now_ms();
        int left = LVTD_BURST_MAX, did = 0;
        if (lvtd_shelf_work_burst(&lvtd.shelf, t0, &left)) did = 1;
        if (left > 0 && time_now_ms() - t0 < LVTD_BURST_MS && lvtd_songs_work_burst(&lvtd.songs, t0, &left)) did = 1;
        if (left > 0 && time_now_ms() - t0 < LVTD_BURST_MS && lvtd_shelf_work_burst(&lvtd.lists, t0, &left)) did = 1;
        return did;
    }
}

static void lvtd_front(void) {
    if (lvp_front()) return;
    lvtd.next = time_now_ms() + LVTD_TICK_MS;
    lvtd_shelf_retry(&lvtd.shelf);
    lvtd_shelf_retry(&lvtd.lists);
    lvtd_songs_retry(&lvtd.songs);
    lvtd_refresh();
}

static lvh_park_mode lvtd_park(void) {
    return lvc_custom_busy() ? LVH_PARK_BLOCKED : lvtd.in ? LVH_PARK_INTERNAL : LVH_PARK_READY;
}

static void lvtd_suspend(void) {
    int k;
    if (lvtd.sheet) rowmenu_close(lvt_sheet(lvtd.win));
    lvtd.off = lvc_off();
    for (k = 0; k < LVC_SHELVES; ++k) lvtd.shelf_off[k] = lvc_shelf_off(k);
}

static void lvtd_wake(void) {
    int k;
    lvc_tiles_init();
    for (k = 0; k < LVC_SHELVES; ++k) lvc_shelf_to(k, lvtd.shelf_off[k]);
    lvtd_model();
    lvc_give(&lvtd.m, lvtd.off);
}

static void lvtd_end(void) {
    lvp_drop();
    tda_free_genres(&lvtd.genres);
    lvtd_shelf_end(&lvtd.shelf);
    lvtd_shelf_end(&lvtd.lists);
    lvtd_songs_end(&lvtd.songs);
    lvt_end(lvtd.win);
    memset(&lvtd, 0, sizeof lvtd);
}

static int lvtd_begin(void *win) {
    memset(&lvtd, 0, sizeof lvtd);
    lvtd.win = win, lvtd.what = lvtd_want;
    lvtd.next = time_now_ms() + LVTD_TICK_MS;
    lvc_tiles_init();
    lvtd_enter();
    lvtd.gen = tda_gen();
    lvtd_model();
    lvc_give(&lvtd.m, -1);
    return 0;
}

int lvtd_browse_open(int what) {
    static const lvh_page page = {
        .name = "LVGL TIDAL Explore",
        .view = &lvc_view,
        .begin = lvtd_begin,
        .act = lvtd_act,
        .work = lvtd_work,
        .front = lvtd_front,
        .end = lvtd_end,
        .dark = lvp_dark,
        .park = lvtd_park,
        .suspend = lvtd_suspend,
        .wake = lvtd_wake,
        .player = 1,
    };
    lvtd_want = what;
    return lvh_open(&page);
}
