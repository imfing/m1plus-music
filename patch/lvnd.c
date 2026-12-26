/* The LVGL Subsonic root and Folders pages, stock side (docs/modules/subsonic.md, docs/modules/lvgl.md):
 *   - lvnd_root_open(): Subsonic menu (Albums, Artists, Songs, Playlists, Folders, Favorites, Downloaded), live sync
 *     status line with icon/spinner, song-count footer, "..." card (Sync Now, Server Settings), Search button, and
 *     signed-out empty state (Add Server, Downloaded).
 *   - lvnd_folders_open(): Subsonic directory browser on one window with level stack, A-Z index & rail on root/mf:
 *     levels, 40 px directory covers, server song marks, "..." track sheet, Play/Shuffle pills, and LVGL Now Playing.
 *
 * Copyright (c) 2026 Xin. MIT licence (see LICENSE). */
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

/* ===========================================================================
 * Subsonic Root
 */
#define LVR_TICK_MS 500
#define LVR_FORCE_TICKS 8
#define LVR_ROWS 7

enum { LVR_ALBUMS, LVR_ARTISTS, LVR_SONGS, LVR_PLAYLISTS, LVR_FOLDERS, LVR_FAVORITES, LVR_DOWNLOADED };
enum { LVR_CONNECTED, LVR_OFFLINE, LVR_NOT_CONNECTED, LVR_SYNCING };
enum { LVR_NAV_SEARCH = LVL_OWN };
enum { LVR_ACT_SYNC = 1, LVR_ACT_SERVER = 2 };

static struct {
    void *win;
    lvl_model m;
    lvl_empty eb;
    lvu_nav nav[4];
    unsigned gen, next, ticks;
    int guard, sync, conf, off;
    char status[128], foot[48];
} lvr __attribute__((section(".scratch")));

static unsigned lvr_gen(void) { return sba_gen() + sba_dl_gen() + sba_bg_gen(); }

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

static void lvr_line(int state, char *out, unsigned size) {
    switch (state) {
    case LVR_SYNCING: {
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
        return;
    }
    case LVR_NOT_CONNECTED:
        snprintf(out, size, "%s", TR("Not Connected"));
        return;
    default:
        nd_synced_line(out, size);
        return;
    }
}

static void lvr_item(int item, lvl_item *out) {
    static const char *const name[LVR_ROWS] = {"Albums",  "Artists",   "Songs",     "Playlists",
                                               "Folders", "Favorites", "Downloaded"};
    static const char *const icon[LVR_ROWS] = {"pod_ic_albums",  "pod_ic_artists", "pod_ic_songs",   "pod_ic_playlists",
                                               "pod_ic_folders", "pod_ic_fav",     "pod_sb_download"};
    if (item < 0 || item >= LVR_ROWS) return;
    out->title = TR(name[item]);
    out->glyph = icon[item];
    out->flags = LVL_ROW_NOHOLD;
}

static void lvr_model(void) {
    static const lvu_nav back = {7, 44, LVU_BACK, "ah_nav_back", "ah_nav_back_down"},
                         search = {NAV_CF_X, NAV_VIEW_W, LVR_NAV_SEARCH, "pod_nav_search", "pod_nav_search_down"},
                         more_mid = {NAV_VIEW_X, NAV_VIEW_W, LVL_MORE, "pod_nav_moremid", "pod_nav_moremid_down"},
                         more_left = {NAV_VIEW_X, NAV_VIEW_W, LVL_MORE, "pod_nav_more", "pod_nav_more_down"},
                         play = {260, 60, LVL_PLAYER, "ah_nav_play", "ah_nav_play_down"};
    int conf = sba_configured(), has_search = conf && (ls_caps(&lib_nd) & LS_CAP_SEARCH) != 0, n = 0;
    unsigned songs, when;
    int trunc;
    lvr.conf = conf;
    lvr.nav[n++] = back;
    if (has_search) lvr.nav[n++] = search;
    lvr.nav[n++] = has_search ? more_mid : more_left;
    lvr.nav[n++] = play;
    memset(&lvr.m, 0, sizeof lvr.m);
    lvr.m.shape = LVL_NAMES, lvr.m.text_x = 58, lvr.m.tail = LVL_CHEVRON;
    lvr.m.title = TR("Subsonic"), lvr.m.empty = "", lvr.m.foot = lvr.foot;
    lvr.m.nav = lvr.nav, lvr.m.nnav = n, lvr.m.title_end = has_search ? NAV_CF_X : NAV_VIEW_X;
    lvr.m.item = lvr_item;
    lvr.status[0] = lvr.foot[0] = 0;
    if (conf) {
        int state = lvr_state();
        lvr_line(state, lvr.status, sizeof lvr.status);
        if (state != LVR_SYNCING) {
            int left = sba_dl_pending(), busy = left > 0 && sba_dl_busy();
            if (busy)
                m1_fmt(lvr.status, sizeof lvr.status, TR(left == 1 ? "Downloading 1 song" : "Downloading %d songs"),
                       left);
            else if (left > 0)
                m1_fmt(lvr.status, sizeof lvr.status, TR(left == 1 ? "1 download waiting" : "%d downloads waiting"),
                       left);
            if (busy) state = LVR_SYNCING;
        }
        lvr.m.count = LVR_ROWS;
        lvr.m.line = lvr.status;
        lvr.m.line_icon = state == LVR_SYNCING ? "@spin" : state == LVR_CONNECTED ? "nd_st_ok" : "nd_st_off";
        lvr.m.plain_top = 60;
        if (sba_summary(&songs, &when, &trunc))
            m1_fmt(lvr.foot, sizeof lvr.foot, TR(songs == 1 ? "%d song" : "%d songs"), (int)songs);
    } else {
        lvr.eb.icon = "pod_es_plug";
        lvr.eb.title = TR("Not Connected");
        lvr.eb.text = TR("Navidrome, Gonic, Airsonic and other Subsonic servers");
        lvr.eb.pill[0] = TR("Add Server");
        lvr.eb.pill[1] = TR("Downloaded");
        lvr.m.empty_box = &lvr.eb;
    }
}

static void lvr_refresh(void) {
    int was = lvr.conf;
    lvr_model();
    if (lvr.conf != was)
        lvl_again(&lvr.m, 0);
    else
        lvl_redraw();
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

static void lvr_act(int what, int arg) {
    if (what == LVL_OPEN) {
        switch (arg) {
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
    } else if (what == LVL_PILL) {
        if (arg == 0)
            nd_signin_open();
        else if (arg == 1)
            songs_open_src(&lib_nd, LS_DOWNLOADED, TR("Downloaded"));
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
    } else if (what == LVL_PLAYER) {
        lvs_player(lvr.win, -1);
    } else {
        lvp_act(what, arg);
    }
}

static int lvr_work(void) {
    int did;
    unsigned now;
    if (lvs_layers(&did)) return did;
    now = time_now_ms();
    if ((int)(now - lvr.next) < 0) return 0;
    lvr.next = now + LVR_TICK_MS;
    {
        int code = 0, st = sba_state(SBA_K_SYNC, "", &code);
        if (lvr.sync == SBA_ST_LOAD && st == SBA_ST_FAIL) pod_toast(sbs_request_message(code, 0));
        lvr.sync = st;
    }
    {
        int guard = sba_guard();
        if (lvr.guard != SBA_OK && guard == SBA_OK) sbs_dl_resume(), sba_sync_auto();
        lvr.guard = guard;
    }
    if (lvr_gen() != lvr.gen || ++lvr.ticks % LVR_FORCE_TICKS == 0) {
        lvr.gen = lvr_gen();
        lvr_refresh();
        return 1;
    }
    return 0;
}

static void lvr_front(void) {
    lvs_layers_front();
    lvr.gen = lvr_gen();
    lvr.next = time_now_ms() + LVR_TICK_MS;
    lvr_refresh();
}

static int lvr_park(void) {
    lvr.off = lvl_off();
    return lvs_free_to_park() ? 1 : -1;
}

static void lvr_wake(void) {
    lvr_model();
    lvl_give(&lvr.m, lvr.off);
}

static int lvr_log(char *line, unsigned size, int part) {
    return part ? lvu_gestures(line, size, part - 1) : lvp_log(line, size);
}

static void lvr_end(void) { memset(&lvr, 0, sizeof lvr); }

static int lvr_begin(void *win) {
    lvr_end();
    lvr.win = win;
    sba_retire_old();
    lvr.guard = sba_guard();
    lvr.sync = sba_state(SBA_K_SYNC, "", (int *)0);
    if (sba_configured()) sba_sync_auto(), sbs_dl_resume();
    lvr.gen = lvr_gen();
    lvr.next = time_now_ms() + LVR_TICK_MS;
    lvr_model();
    lvl_give(&lvr.m, 0);
    return 0;
}

int lvnd_root_open(void) {
    static const lvh_page page = {"LVGL Subsonic", &lvl_view, lvr_begin, lvr_act, lvr_work, lvr_front,
                                  lvs_leave,       lvr_log,   lvr_end,   0,       lvp_dark, lvr_park,
                                  lvr_wake,        0,         0,         0,       1};
    return lvh_open(&page);
}

/* ===========================================================================
 * Subsonic Folders
 */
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

static const char *lvf_file(int row, char url[80]) {
    if (!lvf_is_dir(row)) return (const char *)0;
    return lsrc_cover(&lvf.s, deque_at(lvf.rows, (unsigned)row), 0, url) == 1 ? url : (const char *)0;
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
    lvf.s.pend = 0, lvf.s.polls = 0;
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
            lvf_play_at(arg, SO_ROW_ORDER);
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
    if (lsrc_covers(&lvf.s)) lvs_retry(&lvf.art);
    return lvs_work(&lvf.art);
}

static void lvf_front(void) {
    lvs_layers_front();
    lvl_redraw();
}

static int lvf_park(void) {
    lvf.off = lvl_off();
    return lvf.depth || !lvs_free_to_park() ? -1 : 1;
}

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
    lvf.art.win = win, lvf.art.file = lvf_file, lvf.art.nobuild = 1;
    lvs_alloc(&lvf.art, LVF_TILES, LVF_ART, LIST_R, 1);
    memcpy(lvf.lv[0].key, SBA_FOLDER_ROOT, sizeof SBA_FOLDER_ROOT);
    lvf_load(0, 1);
    return 0;
}

int lvnd_folders_open(void) {
    static const lvh_page page = {"LVGL Subsonic Folders",
                                  &lvl_view,
                                  lvf_begin,
                                  lvf_act,
                                  lvf_work,
                                  lvf_front,
                                  lvs_leave,
                                  lvf_log,
                                  lvf_end,
                                  lsrc_menu,
                                  lvp_dark,
                                  lvf_park,
                                  lvf_wake,
                                  0,
                                  0,
                                  0,
                                  1};
    return lvh_open(&page);
}
