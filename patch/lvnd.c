/* The LVGL Subsonic root, Genres and Folders pages, stock side (docs/modules/subsonic.md, docs/modules/lvgl.md):
 *   - lvnd_root_open(): a card page as TIDAL's home: status line, tiles, album shelves, song count; signed out, Add
 *     Server and Downloaded. The Genres tile opens the genre list.
 *   - lvnd_folders_open(): Subsonic directory browser on one window with level stack, A-Z index & rail on root/mf:
 *     levels, 40 px directory covers, server song marks, "..." track sheet, Play/Shuffle pills, and LVGL Now Playing. */
#include "offsets.inc"
#include "stock.h"
#include "i18n.h"
#include "home.h"
#include "common.h"
#include "entries.h"
#include "azlist.h"
#include "covercache.h"
#include "grid.h"
#include "libsrc.h"
#include "albums.h"
#include "artists.h"
#include "playlists.h"
#include "rowmenu.h"
#include "sbapi.h"
#include "sbsrc.h"
#include "search.h"
#include "songops.h"
#include "lvlists.h"
#include "lvsrc.h"
#include "lvtd.h"
#include "lvtdshelf.h"
#include "fnv.h"

/* Subsonic Root */
#define LVR_TICK_MS 500
#define LVR_FORCE_TICKS 8
#define LVR_NEAR 150 /* px out of view where the covers are loaded already */
#define LVR_LISTS_MS 300000u /* the server's album lists are asked for again after this */
#define LVR_ITEMS 16
#define LVR_TILES 8

enum { LVR_ALBUMS, LVR_ARTISTS, LVR_SONGS, LVR_PLAYLISTS, LVR_GENRES, LVR_FOLDERS, LVR_FAVORITES, LVR_DOWNLOADED };
enum { LVR_CONNECTED, LVR_OFFLINE, LVR_NOT_CONNECTED, LVR_SYNCING };
enum { LVR_NAV_SEARCH = LVL_OWN };
enum { LVR_ACT_SYNC = 1, LVR_ACT_SERVER = 2 };
enum { LVR_ADDED, LVR_PLAYED, LVR_MOST, LVR_RANDOM, LVR_SHELVES };
enum { LVR_GAP, LVR_SMALL_GAP, LVR_HERO, LVR_ADD, LVR_DL, LVR_STATUS, LVR_TILE_ROW, LVR_SHELF, LVR_FOOT };

static const char *const lvr_head[LVR_SHELVES] = {"Recently Added", "Recently Played", "Most Played", "Random Albums"};

static struct {
    void *win;
    lvc_model m;
    lvu_nav nav[4];
    struct {
        unsigned char what, k;
    } row[LVR_ITEMS];
    int nrows, conf, spin, sync, guard, off, shelf_off[LVR_SHELVES];
    unsigned gen, next, ticks, server, read,
        read_all; /* sba_gen when the shelves were read, sba_albums_gen when those of all albums were */
    int have_read, again; /* again: the lists found the queue full (nothing moves the gen for it) */
    const char *glyph;
    char status[128], foot[48];
    lvc_bighero_data hero;
    lvtd_shelf shelf[LVR_SHELVES];
    lvc_tile tile[LVR_TILES];
    lvc_tiles_data tiles;
} lvr __attribute__((section(".scratch")));

/* Outlives the page: the lists are not asked for at every open. */
static struct {
    unsigned at, server;
} lvr_asked __attribute__((section(".scratch")));

static unsigned lvr_gen(void) { return sba_gen() + sba_dl_gen() + sba_bg_gen(); }

static void lvr_ask(void) {
    unsigned now = time_now_ms(), server;
    lvr.again = 0;
    if (!sba_configured() || sba_guard() != SBA_OK) return;
    server = sba_account();
    if (lvr_asked.server == server && now - lvr_asked.at < LVR_LISTS_MS) return;
    lvr.again = sba_fetch_album_list(SBA_AL_RECENT) == SBA_QFULL;
    lvr.again |= sba_fetch_album_list(SBA_AL_FREQUENT) == SBA_QFULL;
    if (!lvr.again) lvr_asked.server = server, lvr_asked.at = now;
}

void lvnd_cell(lvtd_cell_t *c, const sba_album_t *a) {
    memset(c, 0, sizeof *c);
    memcpy(c->id, a->id, sizeof a->id);
    memcpy(c->title, a->name, sizeof a->name);
    memcpy(c->artist, a->artist, sizeof a->artist);
    memcpy(c->artist_id, a->artist_id, sizeof a->artist_id);
    memcpy(c->cover, a->cover, sizeof a->cover);
    c->tracks = a->songs, c->seconds = a->seconds, c->created = a->created;
    c->year = (unsigned short)a->year, c->flags = a->starred;
}

static void lvr_open_album(const lvtd_cell_t *c, int kind) {
    sba_album_t *a = calloc(1, sizeof *a);
    void *q;
    (void)kind;
    if (!a) return;
    memcpy(a->id, c->id, sizeof a->id);
    memcpy(a->name, c->title, sizeof a->name);
    memcpy(a->artist, c->artist, sizeof a->artist);
    memcpy(a->artist_id, c->artist_id, sizeof a->artist_id);
    memcpy(a->cover, c->cover, sizeof a->cover);
    a->songs = c->tracks, a->seconds = c->seconds, a->created = c->created, a->year = c->year, a->starred = c->flags;
    q = sbs_album_row(a);
    free(a);
    if (!q) return;
    album_open_src(&lib_nd, 0, deque_at(q, 0));
    deque_destroy(q);
}

const lvtd_src_t lvnd_shelf_src = {sba_cover_get, lvr_open_album};

/* The newest LVC_SHELF_MAX of all, by `created`. */
static void lvr_added(const sba_albums_t *a, lvtd_cell_t *c) {
    const sba_album_t *top[LVC_SHELF_MAX];
    int n = 0, i, j;
    for (i = 0; i < a->n; ++i) {
        const sba_album_t *x = &a->v[i];
        if (n == LVC_SHELF_MAX && x->created <= top[n - 1]->created) continue;
        if (n < LVC_SHELF_MAX) ++n;
        for (j = n - 1; j > 0 && top[j - 1]->created < x->created; --j) top[j] = top[j - 1];
        top[j] = x;
    }
    for (i = 0; i < n; ++i) lvnd_cell(&c[i], top[i]);
    lvtd_shelf_set_cells(&lvr.shelf[LVR_ADDED], TR(lvr_head[LVR_ADDED]), c, (const unsigned char *)0, n);
}

/* Random Albums keeps what it picked while its albums are in the library. */
static void lvr_random(const sba_albums_t *a, lvtd_cell_t *c) {
    lvtd_shelf *s = &lvr.shelf[LVR_RANDOM];
    int pick[LVC_SHELF_MAX], n = 0, i, j, want = m1_min(a->n, LVC_SHELF_MAX);
    unsigned seed = time_now_ms() ^ (unsigned)time((long *)0);
    for (i = 0; i < s->data.n; ++i) {
        for (j = 0; j < a->n && strcmp(a->v[j].id, s->album[i].id); ++j);
        if (j == a->n) break;
        pick[n++] = j;
    }
    if (!n || n < s->data.n)
        for (n = 0; n < want;) {
            seed = seed * 1664525u + 1013904223u;
            j = (int)((seed >> 8) % (unsigned)a->n);
            for (i = 0; i < n && pick[i] != j; ++i);
            if (i == n) pick[n++] = j;
        }
    for (i = 0; i < n; ++i) lvnd_cell(&c[i], &a->v[pick[i]]);
    lvtd_shelf_set_cells(s, TR(lvr_head[LVR_RANDOM]), c, (const unsigned char *)0, n);
}

/* The shelves, from the card. sba_albums reads a file of up to SBA_MAX_ALBUMS rows: only when it is another file, and
 * the list is not kept. */
static void lvr_read(void) {
    static const int which[2] = {SBA_AL_RECENT, SBA_AL_FREQUENT};
    unsigned gen = sba_gen(), all = sba_albums_gen();
    lvtd_cell_t *c;
    sba_albums_t a;
    int k, i;
    if (lvr.have_read && gen == lvr.read) return;
    c = calloc(LVC_SHELF_MAX, sizeof *c);
    if (!c) return;
    if ((!lvr.have_read || all != lvr.read_all) && sba_albums(&a) >= 0) {
        lvr_added(&a, c);
        lvr_random(&a, c);
        sba_free_albums(&a);
    }
    lvr.read = gen, lvr.read_all = all, lvr.have_read = 1;
    for (k = 0; k < 2; ++k) {
        int sh = k ? LVR_MOST : LVR_PLAYED, n;
        if (sba_album_list(which[k], &a) < 0) continue;
        n = m1_min(a.n, LVC_SHELF_MAX);
        for (i = 0; i < n; ++i) lvnd_cell(&c[i], &a.v[i]);
        lvtd_shelf_set_cells(&lvr.shelf[sh], TR(lvr_head[sh]), c, (const unsigned char *)0, n);
        sba_free_albums(&a);
    }
    free(c);
}

static void lvr_shelves_end(void) {
    int k;
    for (k = 0; k < LVR_SHELVES; ++k) lvtd_shelf_end(&lvr.shelf[k]);
    lvr.have_read = 0;
}

static void lvr_shelves_begin(void) {
    int k;
    for (k = 0; k < LVR_SHELVES; ++k) {
        lvtd_shelf_begin(&lvr.shelf[k], lvr.win);
        lvr.shelf[k].src = &lvnd_shelf_src;
        lvr.shelf[k].data.at = k, lvr.shelf[k].data.no_all = 1;
    }
}

static int lvr_state(void) {
    int sync = sba_state(SBA_K_SYNC, "", (int *)0);
    unsigned songs, when;
    int trunc;
    if (sync == SBA_ST_LOAD || sba_bg_progress((unsigned *)0, (unsigned *)0)) return LVR_SYNCING;
    if (sba_guard() == SBA_NOWIFI) return LVR_OFFLINE;
    if (sync == SBA_ST_FAIL) return LVR_NOT_CONNECTED;
    if (sync == SBA_ST_OK) return LVR_CONNECTED;
    return sba_summary(&songs, &when, &trunc) ? LVR_CONNECTED : LVR_NOT_CONNECTED;
}

static void lvr_syncing_line(char *out, unsigned size) {
    unsigned done, total;
    int kind = sba_bg_progress(&done, &total);
    if (kind && sba_state(SBA_K_SYNC, "", (int *)0) != SBA_ST_LOAD) {
        if (kind == 1)
            snprintf(out, size, TR("Updating library… %d/%d"), (int)done, (int)total);
        else if (kind == 2)
            snprintf(out, size, TR("Loading covers… %d/%d"), (int)done, (int)total);
        else
            snprintf(out, size, TR("Loading artist images… %d/%d"), (int)done, (int)total);
        return;
    }
    snprintf(out, size, "%s", TR("Syncing…"));
}

/* The line under the title says only that something goes on or is wrong. 0: nothing to say. */
static int lvr_status(void) {
    int state = lvr_state();
    lvr.status[0] = 0, lvr.spin = 0, lvr.glyph = "nd_st_off";
    if (state == LVR_SYNCING) {
        lvr_syncing_line(lvr.status, sizeof lvr.status);
        lvr.spin = 1;
    } else {
        int left = sba_dl_pending(), busy = left > 0 && sba_dl_busy();
        if (state == LVR_CONNECTED)
            lvr.glyph = "nd_st_ok";
        else
            snprintf(lvr.status, sizeof lvr.status, "%s", TR("Not Connected"));
        if (busy)
            m1_fmt(lvr.status, sizeof lvr.status, TR(left == 1 ? "Downloading 1 song" : "Downloading %d songs"), left);
        else if (left > 0)
            m1_fmt(lvr.status, sizeof lvr.status, TR(left == 1 ? "1 download waiting" : "%d downloads waiting"), left);
        lvr.spin = busy;
    }
    return lvr.status[0] != 0;
}

static void lvr_add(int what, int k) {
    if (lvr.nrows >= LVR_ITEMS) return;
    lvr.row[lvr.nrows].what = (unsigned char)what, lvr.row[lvr.nrows++].k = (unsigned char)k;
}

static void lvr_item(int i, lvc_item *out) {
    int k;
    if (i < 0 || i >= lvr.nrows) return;
    k = lvr.row[i].k;
    out->kind = LVC_CUSTOM;
    switch (lvr.row[i].what) {
    case LVR_GAP:
        out->kind = LVC_GAP, out->max_v = 28;
        break;
    case LVR_SMALL_GAP:
        out->kind = LVC_GAP, out->max_v = 12;
        break;
    case LVR_HERO:
        out->tail = LVC_CUST_BIGHERO, out->extra = &lvr.hero, out->max_v = lvc_bighero_h(&lvr.hero);
        break;
    case LVR_ADD:
        out->kind = LVC_PILL, out->flags = LVC_F_ACCENT, out->min_v = LVTD_PILL_W;
        out->title = TR("Add Server");
        break;
    case LVR_DL:
        out->kind = LVC_PILL, out->min_v = LVTD_PILL_W;
        out->title = TR("Downloaded");
        break;
    case LVR_STATUS:
        out->tail = LVC_CUST_STATUS, out->max_v = LVC_STATUS_H;
        out->title = lvr.status, out->glyph = lvr.glyph, out->flags = lvr.spin ? LVC_F_SPIN : 0;
        break;
    case LVR_TILE_ROW:
        out->tail = LVC_CUST_TILES, out->max_v = LVC_TILES_H(lvr.tiles.n), out->extra = &lvr.tiles;
        break;
    case LVR_SHELF:
        out->tail = LVC_CUST_SHELF, out->max_v = lvtd_shelf_h(&lvr.shelf[k]), out->extra = &lvr.shelf[k].data;
        break;
    case LVR_FOOT:
        out->kind = LVC_NOTE, out->flags = LVC_F_CENTER, out->title = lvr.foot;
        break;
    }
}

static void lvr_model(void) {
    static const lvu_nav back = {7, 44, LVC_BACK, "ah_nav_back", "ah_nav_back_down"},
                         search = {NAV_CF_X, NAV_VIEW_W, LVR_NAV_SEARCH, "pod_nav_search", "pod_nav_search_down"},
                         more_mid = {NAV_VIEW_X, NAV_VIEW_W, LVL_MORE, "pod_nav_moremid", "pod_nav_moremid_down"},
                         more_left = {NAV_VIEW_X, NAV_VIEW_W, LVL_MORE, "pod_nav_more", "pod_nav_more_down"},
                         play = {260, 60, LVC_RIGHT, "ah_nav_play", "ah_nav_play_down"};
    static const char *const name[LVR_TILES] = {"Albums", "Artists", "Songs",     "Playlists",
                                                "Genres", "Folders", "Favorites", "Downloaded"};
    static const char *const icon[LVR_TILES] = {"pod_ic_td_albums",    "pod_ic_td_artists",  "pod_ic_td_tracks",
                                                "pod_ic_td_playlists", "pod_ic_td_genres",   "pod_ic_td_folders",
                                                "pod_ic_td_favorites", "pod_ic_td_downloads"};
    int conf = sba_configured(), has_search = conf && (ls_caps(&lib_nd) & LS_CAP_SEARCH) != 0, n = 0, k;
    int rev = lvr.m.rev;
    unsigned songs, when;
    int trunc;
    /* Signed out, another server or another user: nothing of the last one stays. */
    if (lvr.server != (conf ? sba_account() : 0)) {
        lvr.server = conf ? sba_account() : 0;
        lvr_shelves_end();
        lvr_shelves_begin();
    }
    lvr.conf = conf;
    lvr.nav[n++] = back;
    if (has_search) lvr.nav[n++] = search;
    lvr.nav[n++] = has_search ? more_mid : more_left;
    lvr.nav[n++] = play;
    memset(&lvr.m, 0, sizeof lvr.m);
    lvr.nrows = 0;
    lvr.m.item = lvr_item;
    lvr.m.right_kind = 1;
    lvr.m.nav = lvr.nav, lvr.m.nnav = n, lvr.m.title_end = has_search ? NAV_CF_X : NAV_VIEW_X;
    if (conf) {
        lvr.m.title = TR("Subsonic"), lvr.m.large_title = 1;
        lvr_read();
        if (lvr_status()) lvr_add(LVR_STATUS, 0);
        lvr.tiles.tile = lvr.tile, lvr.tiles.n = LVR_TILES;
        for (k = 0; k < LVR_TILES; ++k) lvr.tile[k].glyph = icon[k], lvr.tile[k].name = TR(name[k]);
        lvr_add(LVR_TILE_ROW, 0);
        for (k = 0; k < LVR_SHELVES; ++k)
            if (lvr.shelf[k].data.n) lvr_add(LVR_SMALL_GAP, 0), lvr_add(LVR_SHELF, k);
        if (sba_summary(&songs, &when, &trunc)) {
            m1_fmt(lvr.foot, sizeof lvr.foot, TR(songs == 1 ? "%d song" : "%d songs"), (int)songs);
            lvr_add(LVR_FOOT, 0);
        }
    } else {
        lvr.hero.side = 80, lvr.hero.glyph = "pod_es_plug", lvr.hero.title = TR("Not Connected");
        lvr.hero.text = TR("Navidrome, Gonic, Airsonic and other Subsonic servers");
        lvr.m.title = "";
        lvr_add(LVR_GAP, 0), lvr_add(LVR_HERO, 0), lvr_add(LVR_GAP, 0);
        lvr_add(LVR_ADD, 0), lvr_add(LVR_DL, 0);
    }
    lvr.m.count = lvr.nrows;
    lvr.m.rev = rev + 1;
}

static void lvr_refresh(void) {
    int was = lvr.conf;
    lvr_model();
    if (lvr.conf != was) /* another navbar and title */
        lvc_reload(&lvr.m, -1, 0);
    else
        lvc_redraw();
}

static void lvr_open_card(void) {
    lvl_choice c[2];
    int n = 0;
    if (sba_configured()) {
        int busy = sba_state(SBA_K_SYNC, "", (int *)0) == SBA_ST_LOAD;
        memset(&c[n], 0, sizeof c[n]);
        c[n].label = TR("Sync Now"), c[n].icon = "pod_ic_vsrefresh", c[n].id = LVR_ACT_SYNC;
        c[n].red = busy ? 2 : 0;
        ++n;
    }
    memset(&c[n], 0, sizeof c[n]);
    c[n].label = TR("Server Settings"), c[n].icon = "pod_ic_vsserver", c[n].id = LVR_ACT_SERVER;
    ++n;
    lvm_card(c, n, LVL_PICK);
}

static void lvr_open_tile(int k) {
    switch (k) {
    case LVR_ALBUMS:
        albums_open_src(&lib_nd, (void *)0);
        break;
    case LVR_ARTISTS:
        artists_open_src(&lib_nd);
        break;
    case LVR_SONGS:
        songs_open_src(&lib_nd, LS_SONGS, TR("Songs"));
        break;
    case LVR_PLAYLISTS:
        playlists_open_src(&lib_nd);
        break;
    case LVR_GENRES:
        lvnd_genres_open();
        break;
    case LVR_FOLDERS:
        nd_folders_open();
        break;
    case LVR_FAVORITES:
        songs_open_src(&lib_nd, LS_FAVORITES, TR("Favorites"));
        break;
    case LVR_DOWNLOADED:
        songs_open_src(&lib_nd, LS_DOWNLOADED, TR("Downloaded"));
        break;
    }
}

static void lvr_tap(int row, int sub) { /* sub -1: LVC_TAP */
    switch (lvr.row[row].what) {
    case LVR_ADD:
        nd_signin_open();
        break;
    case LVR_DL:
        songs_open_src(&lib_nd, LS_DOWNLOADED, TR("Downloaded"));
        break;
    case LVR_TILE_ROW:
        lvr_open_tile(sub);
        break;
    case LVR_SHELF:
        if (sub != LVC_SHELF_ALL) lvtd_shelf_open(&lvr.shelf[lvr.row[row].k], sub);
        break;
    }
}

static void lvr_act(int what, int arg) {
    if (lvp_act(what, arg)) return;
    if (what == LVU_BACK || what == LVC_BACK) {
        lvh_back();
    } else if (what == LVC_RIGHT) {
        if (!lvh_player()) m1_open_now_playing();
    } else if (what == LVC_CUSTOM_TAP && arg >> 12 < lvr.nrows) {
        lvtd_tap_from(arg);
        lvr_tap(arg >> 12, arg & 0xFFF);
        lvh_morph_clear();
    } else if (what == LVC_TAP && arg >= 0 && arg < lvr.nrows) {
        lvr_tap(arg, -1);
    } else if (what == LVR_NAV_SEARCH) {
        if (sba_configured()) search_open_src(&lib_nd);
    } else if (what == LVL_MORE) {
        lvr_open_card();
    } else if (what == LVL_PICK) {
        if (arg == LVR_ACT_SYNC) {
            if (sba_configured()) {
                nd_sync_now();
                lvr_refresh();
            }
        } else if (arg == LVR_ACT_SERVER) {
            if (sba_configured())
                nd_server_open();
            else
                nd_signin_open();
        }
    }
}

static int lvr_covers(void) {
    unsigned t0 = time_now_ms();
    int i, left = LVTD_BURST_MAX, did = 0;
    for (i = 0; i < lvr.nrows && left > 0 && time_now_ms() - t0 < LVTD_BURST_MS; ++i)
        if (lvr.row[i].what == LVR_SHELF && lvc_item_near(i, LVR_NEAR) &&
            lvtd_shelf_work_burst(&lvr.shelf[lvr.row[i].k], t0, &left))
            did = 1;
    return did;
}

static int lvr_work(void) {
    unsigned now = time_now_ms();
    if (lvp_on()) return lvp_work();
    if (lvu_busy() || lvc_custom_busy()) return 0; /* (a press keeps the album under it) */
    if ((int)(now - lvr.next) >= 0) {
        int code = 0, st = sba_state(SBA_K_SYNC, "", &code), guard = sba_guard();
        lvr.next = now + LVR_TICK_MS;
        if (lvr.sync == SBA_ST_LOAD && st == SBA_ST_FAIL) pod_toast(sbs_request_message(code, 0));
        lvr.sync = st;
        if (lvr.guard != SBA_OK && guard == SBA_OK) sbs_dl_resume(), sba_sync_auto(), lvr.again = 1;
        lvr.guard = guard;
        if (lvr.again) lvr_ask();
        if (lvr_gen() != lvr.gen || ++lvr.ticks % LVR_FORCE_TICKS == 0) {
            lvr.gen = lvr_gen();
            lvr_refresh();
            return 1;
        }
    }
    return lvr_covers();
}

static void lvr_front(void) {
    int k;
    if (lvp_front()) return;
    lvr_ask();
    lvr.gen = lvr_gen();
    lvr.next = time_now_ms() + LVR_TICK_MS;
    for (k = 0; k < LVR_SHELVES; ++k) lvtd_shelf_retry(&lvr.shelf[k]);
    lvr_refresh();
}

static lvh_park_mode lvr_park(void) { return lvc_custom_busy() ? LVH_PARK_BLOCKED : LVH_PARK_READY; }

static void lvr_suspend(void) {
    int k;
    lvr.off = lvc_off();
    for (k = 0; k < LVR_SHELVES; ++k) lvr.shelf_off[k] = lvc_shelf_off(k);
}

static void lvr_wake(void) {
    int was = lvr.conf, k;
    lvc_tiles_init();
    for (k = 0; k < LVR_SHELVES; ++k) lvc_shelf_to(k, lvr.shelf_off[k]);
    lvr_model();
    lvc_give(&lvr.m, lvr.conf == was ? lvr.off : -1);
}

static int lvr_log(char *line, unsigned size, int part) {
    return part ? lvu_gestures(line, size, part - 1) : lvp_log(line, size);
}

static void lvr_end(void) {
    lvp_drop();
    lvr_shelves_end();
    lvt_end(lvr.win);
    memset(&lvr, 0, sizeof lvr);
}

static int lvr_begin(void *win) {
    int k;
    memset(&lvr, 0, sizeof lvr);
    lvr.win = win;
    sba_retire_old();
    lvr.guard = sba_guard();
    lvr.sync = sba_state(SBA_K_SYNC, "", (int *)0);
    if (sba_configured()) sba_sync_auto(), sbs_dl_resume();
    lvr_ask();
    lvr.gen = lvr_gen();
    lvr.next = time_now_ms() + LVR_TICK_MS;
    lvc_tiles_init();
    for (k = 0; k < LVR_SHELVES; ++k) lvc_shelf_to(k, 0);
    lvr_shelves_begin();
    lvr_model();
    lvc_give(&lvr.m, -1);
    return 0;
}

int lvnd_root_open(void) {
    static const lvh_page page = {
        .name = "LVGL Subsonic",
        .view = &lvc_view,
        .begin = lvr_begin,
        .act = lvr_act,
        .work = lvr_work,
        .front = lvr_front,
        .log = lvr_log,
        .end = lvr_end,
        .dark = lvp_dark,
        .park = lvr_park,
        .suspend = lvr_suspend,
        .wake = lvr_wake,
        .player = 1,
    };
    return lvh_open(&page);
}

/* Subsonic Genres: the server's genres A to Z with their album counts, as a list (a library has more than a card page
 * holds rows); one opens the Albums page with its albums. */
static struct {
    void *win;
    lvl_model m;
    sba_genres_t g;
    unsigned gen, next;
    int off, wifi, again; /* again: the request found the queue full (nothing moves the gen for it) */
} lvg __attribute__((section(".scratch")));

static void lvg_item(int i, lvl_item *out) {
    static char count[48] __attribute__((section(".scratch")));
    if (i < 0 || i >= lvg.g.n) return;
    m1_fmt(count, sizeof count, TR(lvg.g.v[i].albums == 1 ? "%d Album" : "%d Albums"), (int)lvg.g.v[i].albums);
    out->title = lvg.g.v[i].name, out->sub = count, out->flags = LVL_ROW_NOHOLD;
}

static void lvg_model(void) {
    static const lvu_nav nav[2] = {{7, 44, LVU_BACK, "ah_nav_back", "ah_nav_back_down"},
                                   {260, 60, LVL_PLAYER, "ah_nav_play", "ah_nav_play_down"}};
    int code = 0, state = sba_state(SBA_K_GENRES, "", &code), i, gap, st = LS_ST_READY;
    sba_free_genres(&lvg.g);
    sba_genres(&lvg.g);
    for (gap = lvg.g.n / 2; gap; gap /= 2)
        for (i = gap; i < lvg.g.n; ++i) {
            sba_genre_t t = lvg.g.v[i];
            int j;
            for (j = i; j >= gap && cc_nocase(lvg.g.v[j - gap].name, t.name) > 0; j -= gap)
                lvg.g.v[j] = lvg.g.v[j - gap];
            lvg.g.v[j] = t;
        }
    if (state == SBA_ST_LOAD || lvg.again)
        st = LS_ST_LOADING;
    else if (state == SBA_ST_FAIL)
        st = code == SBA_NOWIFI ? LS_ST_OFFLINE : LS_ST_FAILED;
    else if (state == SBA_ST_NONE && get_wifisignal() <= 0)
        st = LS_ST_OFFLINE;
    memset(&lvg.m, 0, sizeof lvg.m);
    lvg.m.count = lvg.g.n, lvg.m.shape = LVL_ROWS, lvg.m.text_x = 24, lvg.m.tail = LVL_CHEVRON;
    lvg.m.title = TR("Genres"), lvg.m.foot = "";
    lvg.m.empty = lvg.g.n ? "" : TR(ls_empty_key(st, "No genres"));
    lvg.m.spin = st == LS_ST_LOADING && !lvg.g.n;
    lvg.m.item = lvg_item;
    lvg.m.nav = nav, lvg.m.nnav = 2, lvg.m.title_end = 260;
}

static void lvg_act(int what, int arg) {
    if (lvp_act(what, arg)) return;
    if (what == LVU_BACK) {
        lvh_back();
    } else if (what == LVL_OPEN && arg >= 0 && arg < lvg.g.n) {
        void *q = sbs_genre_scope(lvg.g.v[arg].name);
        if (!q) return;
        albums_open_src(&lib_nd, deque_at(q, 0));
        deque_destroy(q);
    } else if (what == LVL_PLAYER) {
        lvs_player(lvg.win, -1);
    }
}

static void lvg_ask(void) { lvg.again = sba_fetch_genres() == SBA_QFULL; }

static int lvg_work(void) {
    unsigned now = time_now_ms();
    int wifi, was = lvg.again;
    if (lvp_on()) return lvp_work();
    if ((int)(now - lvg.next) < 0) return 0;
    lvg.next = now + LVR_TICK_MS;
    wifi = get_wifisignal() > 0;
    if (was || (wifi && !lvg.wifi)) lvg_ask(); /* as the Wi-Fi returns, never after a failure alone */
    lvg.wifi = wifi;
    if (sba_gen() == lvg.gen && lvg.again == was) return 0;
    lvg.gen = sba_gen();
    lvg.off = lvl_off();
    lvg_model();
    lvl_again(&lvg.m, lvg.off);
    return 1;
}

static void lvg_front(void) {
    if (!lvp_front()) lvl_redraw();
}

static void lvg_suspend(void) { lvg.off = lvl_off(); }

static void lvg_wake(void) {
    lvg_model();
    lvl_give(&lvg.m, lvg.off);
}

static void lvg_end(void) {
    lvp_drop();
    sba_free_genres(&lvg.g);
    memset(&lvg, 0, sizeof lvg);
}

static int lvg_begin(void *win) {
    memset(&lvg, 0, sizeof lvg);
    lvg.win = win;
    lvg.wifi = get_wifisignal() > 0;
    if (lvg.wifi) lvg_ask();
    lvg.gen = sba_gen();
    lvg.next = time_now_ms() + LVR_TICK_MS;
    lvg_model();
    lvl_give(&lvg.m, 0);
    return 0;
}

int lvnd_genres_open(void) {
    static const lvh_page page = {
        .name = "LVGL Subsonic Genres",
        .view = &lvl_view,
        .begin = lvg_begin,
        .act = lvg_act,
        .work = lvg_work,
        .front = lvg_front,
        .end = lvg_end,
        .dark = lvp_dark,
        .suspend = lvg_suspend,
        .wake = lvg_wake,
        .player = 1,
    };
    return lvh_open(&page);
}

/* Subsonic Folders */
#define LVF_ART 40
#define LVF_ART_X 8
#define LVF_TEXT_X 56
#define LVF_TEXT_END 256
#define LVF_TITLE_END 260
#define LVF_TOP_PLAIN 60
#define LVF_END 24
#define LVF_TILES 24
#define LVF_DEPTH 24
#define LVF_KEY (SBA_ID + 4)

enum { LVF_BACK = LVL_OWN };

static struct {
    void *win;
    lvl_model m;
    lvs_t art;
    lsrc_t s;
    az_t az;
    void *rows, *pre;
    unsigned count;
    int nsong, first_song, depth, off, sheet;
    struct {
        char key[LVF_KEY];
        char name[SBA_TEXT];
        int off;
    } lv[LVF_DEPTH];
    void *play_list;
    int play_at, play_how;
} lvf __attribute__((section(".scratch")));

static const char *lvf_key(void) { return lvf.lv[lvf.depth].key; }
static int lvf_is_dir(int r) {
    return r >= 0 && (unsigned)r < lvf.count && lvf.rows && I(deque_at(lvf.rows, (unsigned)r), REC_TYPE) != 8;
}

static const unsigned *lvf_cover(int row, int *state) {
    const unsigned *px;
    *state = LVL_ART_NONE;
    if (!lvf_is_dir(row)) return (const unsigned *)0;
    px = lvs_cover(&lvf.art, row, state);
    return *state == LVL_ART_YES ? px : (const unsigned *)0;
}

static int lvf_tile(int row, unsigned *px) {
    if (!lvf_is_dir(row)) return 0;
    return lsrc_tile(&lvf.s, &lvf.art, deque_at(lvf.rows, (unsigned)row), 0, px);
}

static void lvf_heading(int s, char out[32]) { out[0] = (char)lvf.az.sec_letter[s], out[1] = 0; }
static void lvf_rail_text(int i, char out[8]) { out[0] = (char)lvf.az.sec_letter[i], out[1] = 0; }

static void lvf_item(int row, lvl_item *out) {
    void *rec;
    if (!lvf.rows || row < 0 || (unsigned)row >= lvf.count) return;
    rec = deque_at(lvf.rows, (unsigned)row);
    out->title = cc_str(rec, REC_TITLE);
    if (lvf_is_dir(row)) {
        out->glyph = "pod_ic_folders";
        out->flags = LVL_ROW_CHEVRON | LVL_ROW_NODOTS | LVL_ROW_NOHOLD;
    } else {
        ls_row_t xr;
        memset(&xr, 0, sizeof xr);
        lib_nd.row(&lib_nd, rec, &xr);
        out->glyph = "fo_ic_file";
        out->flags = 0;
        out->marks = lsrc_marks(&lvf.s, lvf.win, &xr, &out->marks_w);
    }
}

static void lvf_sections(void) {
    unsigned i, prev = 0;
    unsigned char *rank;
    lvf.az.nsec = 0, lvf.az.count = (int)lvf.count;
    az_prefs(&lvf.az);
    if (strcmp(lvf_key(), SBA_FOLDER_ROOT) && !(lvf_key()[0] == 'm' && lvf_key()[1] == 'f' && lvf_key()[2] == ':'))
        return;
    if (!lvf.count || !lvf_is_dir(0) || !*cc_str(deque_at(lvf.rows, 0), REC_ALBUM)) return;
    rank = calloc(lvf.count, 1);
    if (!rank) return;
    for (i = 0; i < lvf.count; ++i) {
        void *rec = deque_at(lvf.rows, i);
        rank[i] = lvf_is_dir((int)i) ? (unsigned char)az_rank_of((unsigned char)cc_str(rec, REC_ALBUM)[0])
                                     : (unsigned char)prev;
        prev = rank[i];
    }
    az_sections(&lvf.az, rank, 1);
    free(rank);
}

static void lvf_model(int st) {
    static const lvu_nav nav[2] = {{7, 44, LVF_BACK, "ah_nav_back", "ah_nav_back_down"},
                                   {260, 60, LVL_PLAYER, "ah_nav_np", "ah_nav_np_down"}};
    static unsigned char every[SG_RAIL_ITEMS + 7] __attribute__((section(".scratch")));
    int i, has_rail = lvf.az.nsec >= 2 && !lvf.az.norail;
    for (i = 0; i < SG_RAIL_ITEMS + 7; ++i) every[i] = (unsigned char)i;
    memset(&lvf.m, 0, sizeof lvf.m);
    lvf.m.count = (int)lvf.count, lvf.m.shape = LVL_NAMES, lvf.m.side = lvf.art.tex ? LVF_ART : 0;
    lvf.m.art_x = LVF_ART_X, lvf.m.text_x = LVF_TEXT_X;
    lvf.m.text_end = LVF_TEXT_END - (has_rail ? SG_RAIL_INSET : 0);
    lvf.m.tail = LVL_MENU, lvf.m.plain_top = lvf.az.nsec ? SG_TITLE_H : LVF_TOP_PLAIN, lvf.m.air = LVF_END;
    lvf.m.cover = lvf_cover, lvf.m.item = lvf_item;
    lvf.m.title = lvf.depth ? lvf.lv[lvf.depth].name : TR("Folders");
    lvf.m.empty = lvf.count ? "" : TR(ls_empty_key(st, "Empty folder"));
    lvf.m.spin = st == LS_ST_LOADING && !lvf.count;
    lvf.m.foot = "";
    if (lvf.nsong) lvf.m.pill[0] = TR("Play"), lvf.m.pill[1] = TR("Shuffle");
    if (lvf.az.nsec) {
        lvf.m.hdr = lvf.az.hdr_h, lvf.m.nsec = lvf.az.nsec, lvf.m.start = lvf.az.sec_start;
        lvf.m.nrail = has_rail ? lvf.az.nsec : 0, lvf.m.rail = every;
        lvf.m.heading = lvf_heading, lvf.m.rail_text = lvf_rail_text;
    }
    lvf.m.nav = nav, lvf.m.nnav = 2, lvf.m.title_end = LVF_TITLE_END;
}

static void lvf_load(int off, int give) {
    void *list;
    int st = LS_ST_READY;
    unsigned i;
    lvt_shut(lvf.win);
    lvf.s.dsd = (void *)0;
    if (lvf.rows) deque_destroy(lvf.rows);
    lvf.rows = (void *)0;
    lvf.count = 0, lvf.nsong = 0, lvf.first_song = -1;
    lvs_empty(&lvf.art);
    ls_cover_reset(&lvf.s.covers);
    lsrc_mark(&lvf.s);
    list = lvf.pre ? lvf.pre : sbs_folder_list(lvf_key());
    lvf.pre = (void *)0;
    if (list && deque_size(list))
        lvf.rows = list, lvf.count = deque_size(list);
    else if (list)
        deque_destroy(list);
    if (lvf.count > SBA_FOLDER_MAX) lvf.count = SBA_FOLDER_MAX;
    if (!lvf.count) st = sbs_folder_state(lvf_key());
    for (i = 0; i < lvf.count; ++i)
        if (!lvf_is_dir((int)i)) {
            if (lvf.first_song < 0) lvf.first_song = (int)i;
            ++lvf.nsong;
        }
    lvf.art.count = (int)lvf.count;
    lvf_sections();
    lvf_model(st);
    if (give)
        lvl_give(&lvf.m, off);
    else
        lvl_again(&lvf.m, off);
}

static int lvf_start(int at, int how, void (*open)(void *queue, int idx, int cls)) {
    return lsrc_play(&lvf.s, 0, lvf.play_list, at, how, open);
}

static void lvf_play_at(int at, int how) {
    void *list = lvf.rows, *own = (void *)0;
    int sat = at, r;
    if (!lvf.rows || (at >= 0 && (unsigned)at >= lvf.count)) return;
    if (lvf.nsong < (int)lvf.count) {
        own = _create_deque("stSongInfo");
        if (!own) return;
        deque_init(own);
        for (r = 0; r < (int)lvf.count; ++r) {
            if (lvf_is_dir(r)) continue;
            if (r == at) sat = (int)deque_size(own);
            _deque_push_back(own, deque_at(lvf.rows, (unsigned)r));
        }
        list = own;
    }
    lvf.play_list = list, lvf.play_at = sat, lvf.play_how = how;
    if (!lvp_play(lvf.win, at >= 0 ? deque_at(lvf.rows, (unsigned)at) : (void *)0, -1, lvf_start, sat, how))
        lsrc_play(&lvf.s, 0, list, sat, how, pod_start_player);
    /* lsrc_play may store list in lvf.s.dsd for lsrc_confirm(); copy it if own is about to be freed. */
    if (own) {
        if (lvf.s.dsd == own) {
            lvf.s.dsd = (void *)0;
            ls_dsd_confirm(&lib_nd, own, sat);
        }
        deque_destroy(own);
    }
    lvf.play_list = (void *)0;
}

static void lvf_enter(int r) {
    void *rec = deque_at(lvf.rows, (unsigned)r);
    const char *id = lib_nd.rec_id(&lib_nd, rec), *name = cc_str(rec, REC_TITLE);
    unsigned n;
    if (!id[0] || lvf.depth >= LVF_DEPTH - 1 || strlen(id) >= LVF_KEY) return;
    lvf.lv[lvf.depth].off = lvl_off();
    ++lvf.depth;
    memcpy(lvf.lv[lvf.depth].key, id, strlen(id) + 1);
    for (n = 0; name[n] && n < sizeof lvf.lv[0].name - 1; ++n) lvf.lv[lvf.depth].name[n] = name[n];
    if (name[n])
        while (n > 0 && ((unsigned char)lvf.lv[lvf.depth].name[n] & 0xc0) == 0x80) --n;
    lvf.lv[lvf.depth].name[n] = 0;
    lvf_load(0, 0);
}

static void lvf_sheet(int row) {
    if (!lvf.rows || row < 0 || (unsigned)row >= lvf.count || lvf_is_dir(row)) return;
    rowmenu_open_src(lvt_sheet(lvf.win), row, deque_at(lvf.rows, (unsigned)row), (rowmenu_add_fn)0, &lib_nd);
}

static void lvf_act(int what, int arg) {
    if (what == LVF_BACK) {
        if (!lvf.depth)
            lvh_back();
        else {
            --lvf.depth;
            lvf_load(lvf.lv[lvf.depth].off, 0);
        }
    } else if (what == LVL_OPEN) {
        if (lvf_is_dir(arg))
            lvf_enter(arg);
        else
            lvf_play_at(arg, SO_KEEP);
    } else if (what == LVL_DOTS || what == LVL_HOLD) {
        lvf_sheet(arg);
    } else if (what == LVM_ROW) {
        lvt_pick(arg);
    } else if (what == LVL_PILL) {
        if (arg == 0 && lvf.first_song >= 0)
            lvf_play_at(lvf.first_song, SO_IN_ORDER);
        else if (arg == 1 && lvf.nsong)
            lvf_play_at(-1, SO_SHUFFLE);
    } else if (what == LVL_PLAYER) {
        lvs_player(lvf.win, -1);
    } else {
        lvp_act(what, arg);
    }
}

static int lvf_work(void) {
    int did, p;
    if (lvs_layers(&did)) return did;
    if (lsrc_confirm(&lvf.s)) return 1;
    p = lsrc_poll(&lvf.s);
    if (p == LSRC_PAINT) {
        lvl_redraw();
        return 1;
    }
    if (p == LSRC_READ) {
        void *list = sbs_folder_list(lvf_key());
        unsigned n = list ? deque_size(list) : 0;
        if (n > SBA_FOLDER_MAX) n = SBA_FOLDER_MAX;
        if (n && lvf.count == n && lvf.rows && ls_same_list(lvf.rows, n, list, n)) {
            deque_destroy(lvf.rows);
            lvf.rows = list;
            lsrc_mark(&lvf.s);
            lvl_redraw();
        } else {
            lvf.pre = list;
            lvf_load(lvl_off(), 0);
        }
        return 1;
    }
    if (ls_cover_due(&lvf.s.covers)) lvs_retry_pending(&lvf.art);
    return lvs_work(&lvf.art);
}

static void lvf_front(void) {
    lvs_layers_front();
    lvl_redraw();
}

static lvh_park_mode lvf_park(void) { return lvf.depth || !lvs_free_to_park() ? LVH_PARK_INTERNAL : LVH_PARK_READY; }

static void lvf_suspend(void) { lvf.off = lvl_off(); }

static void lvf_wake(void) { lvl_give(&lvf.m, lvf.off); }

static int lvf_log(char *line, unsigned size, int part) {
    if (part == 0) return lvs_log(&lvf.art, line, size);
    if (part == 1) return lvp_log(line, size);
    return lvu_gestures(line, size, part - 2);
}

static void lvf_end(void) {
    lvt_end(lvf.win);
    lsrc_end(&lvf.s);
    lvs_free(&lvf.art);
    if (lvf.rows) deque_destroy(lvf.rows);
    if (lvf.pre) deque_destroy(lvf.pre);
    memset(&lvf, 0, sizeof lvf);
}

static int lvf_begin(void *win) {
    lvf_end();
    lvf.win = win;
    lvf.s.src = &lib_nd, lvf.s.which = LS_FOLDERS;
    lvf.art.win = win, lvf.art.make = lvf_tile, lvf.art.nobuild = 1;
    lvs_alloc(&lvf.art, LVF_TILES, LVF_ART, LIST_R, 1);
    memcpy(lvf.lv[0].key, SBA_FOLDER_ROOT, sizeof SBA_FOLDER_ROOT);
    lvf_load(0, 1);
    return 0;
}

int lvnd_folders_open(void) {
    static const lvh_page page = {
        .name = "LVGL Subsonic Folders",
        .view = &lvl_view,
        .begin = lvf_begin,
        .act = lvf_act,
        .work = lvf_work,
        .front = lvf_front,
        .leave = lvs_leave,
        .log = lvf_log,
        .end = lvf_end,
        .menu = lsrc_menu,
        .dark = lvp_dark,
        .park = lvf_park,
        .suspend = lvf_suspend,
        .wake = lvf_wake,
        .player = 1,
    };
    return lvh_open(&page);
}
