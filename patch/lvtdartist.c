/* A TIDAL artist (patch/lvtd.h, docs/modules/tidal.md): the photo and its blur, Play and Info, the first top tracks, and
 * the albums and the singles as a shelf each, whose headings open the whole lists.
 */
#include "offsets.inc"
#include "stock.h"
#include "i18n.h"
#include "home.h"
#include "common.h"
#include "entries.h"
#include "libsrc.h"
#include "albums.h"
#include "artistphoto.h"
#include "covercache.h"
#include "songs.h"
#include "songops.h"
#include "tdapi.h"
#include "tdsrc.h"
#include "lvhost.h"
#include "lvsrc.h"
#include "lvtd.h"
#include "lvtdshelf.h"
#include "rowmenu.h"

#define LVTA_TICK_MS 500
#define LVTA_WAIT_H 64
#define LVTA_SHELVES 2 /* one per TD_AG_* */
#define LVTA_WAIT_PAGE_H 160 /* under the head alone */

enum { LVTA_ROW_HEAD, LVTA_ROW_SONGS, LVTA_ROW_ALBUMS, LVTA_ROW_SINGLES, LVTA_ROW_WAIT, LVTA_ROW_NOTE, LVTA_ROWS };
enum { LVTA_PLAY, LVTA_INFO };
enum { LVTA_RADIO, LVTA_SIMILAR, LVTA_FAV };

static struct {
    void *win;
    lvc_model m;
    void *artist, *tracks; /* deques of one record: the artist, its top tracks as a song list's scope */
    char id[TD_ID], name[TD_TEXT];
    lvc_artist_data head;
    unsigned *pic; /* the photo, or the placeholder's glyph until it is there (photo) */
    int photo;
    lsrc_t s; /* the photo's */
    lvtd_songs songs;
    lvtd_shelf shelf[LVTA_SHELVES]; /* by TD_AG_* */
    unsigned char rows[LVTA_ROWS];
    const char *note;
    int off, shelf_off[LVTA_SHELVES], sheet;
    unsigned gen, next;
} lvta __attribute__((section(".scratch")));

static void *lvta_want __attribute__((section(".scratch"))); /* lvtd_artist_open's row, for begin */

static const char *lvta_group(int g) { return TR(g == TD_AG_SINGLE ? "Singles & EPs" : "Albums"); }

/* The state of a list, asked for if it never was or the Wi-Fi is back. */
static int lvta_ask(int kind, int *code) {
    int st = tda_state(kind, lvta.id, code);
    if (st == TD_ST_NONE || (st == TD_ST_FAIL && *code == TD_NOWIFI && get_wifisignal() > 0)) {
        if (kind == TD_K_ARTIST_TRACKS)
            tda_fetch_artist_tracks(lvta.id);
        else
            tda_fetch_artist_albums(lvta.id);
        st = tda_state(kind, lvta.id, code);
    }
    return st;
}

static void lvta_read_albums(void) {
    td_album_t *part = calloc(LVTD_SHELF_FEW, sizeof *part);
    td_albums_t a;
    int g, i;
    if (!part) return;
    tda_artist_albums(lvta.id, &a);
    for (g = 0; g < LVTA_SHELVES; ++g) {
        int n = 0;
        for (i = 0; i < a.n; ++i) {
            if (td_album_group(&a.v[i]) != g) continue;
            if (n < LVTD_SHELF_FEW) part[n] = a.v[i];
            ++n;
        }
        lvtd_shelf_set(&lvta.shelf[g], lvta_group(g), part, m1_min(n, LVTD_SHELF_FEW));
        lvta.shelf[g].data.no_all = n <= LVTD_SHELF_FEW; /* (all of them stand there) */
    }
    tda_free_albums(&a);
    free(part);
}

static void lvta_item(int i, lvc_item *out) {
    int row = i >= 0 && i < lvta.m.count ? lvta.rows[i] : -1;
    if (row < 0) return;
    out->kind = LVC_CUSTOM;
    if (row == LVTA_ROW_HEAD)
        out->tail = LVC_CUST_ARTIST, out->max_v = LVC_ARTIST_H, out->extra = &lvta.head, out->title = lvta.name;
    else if (row == LVTA_ROW_SONGS)
        out->tail = LVC_CUST_SONGS, out->max_v = LVC_SONGS_H(lvta.songs.data.n), out->extra = &lvta.songs.data;
    else if (row == LVTA_ROW_WAIT)
        out->kind = LVC_GAP, out->flags = LVC_F_SPIN, out->max_v = i > 1 ? LVTA_WAIT_H : LVTA_WAIT_PAGE_H;
    else if (row == LVTA_ROW_NOTE)
        out->kind = LVC_NOTE, out->flags = LVC_F_CENTER, out->title = lvta.note;
    else
        out->tail = LVC_CUST_SHELF, out->max_v = LVC_SHELF_H,
        out->extra = &lvta.shelf[row == LVTA_ROW_SINGLES ? TD_AG_SINGLE : TD_AG_ALBUM].data;
}

static void lvta_model(void) {
    static const lvu_nav nav[3] = {{7, 44, LVC_BACK, "ah_nav_back", "ah_nav_back_down"},
                                   {NAV_VIEW_X, NAV_VIEW_W, LVL_MORE, "pod_nav_more", "pod_nav_more_down"},
                                   {260, 60, LVC_RIGHT, "ah_nav_play", "ah_nav_play_down"}};
    int rev = lvta.m.rev, n = 0, why = TD_OK, code, songs, albums;
    songs = lvta_ask(TD_K_ARTIST_TRACKS, &code);
    if (songs == TD_ST_FAIL) why = code;
    albums = lvta_ask(TD_K_ARTIST_ALBUMS, &code);
    if (albums == TD_ST_FAIL) why = code;
    lvtd_songs_set(&lvta.songs, TR("Top Tracks"), lib_td.list(&lib_td, LS_SONGS, deque_at(lvta.tracks, 0)));
    lvta_read_albums();
    lvta.rows[n++] = LVTA_ROW_HEAD;
    if (lvta.songs.data.n) lvta.rows[n++] = LVTA_ROW_SONGS;
    /* What is under the songs waits for them, so nothing moves as the rest arrives. */
    if (lvta.songs.data.n || songs != TD_ST_LOAD) {
        if (lvta.shelf[TD_AG_ALBUM].data.n) lvta.rows[n++] = LVTA_ROW_ALBUMS;
        if (lvta.shelf[TD_AG_SINGLE].data.n) lvta.rows[n++] = LVTA_ROW_SINGLES;
    }
    if ((songs == TD_ST_LOAD && !lvta.songs.data.n) ||
        (albums == TD_ST_LOAD && !lvta.shelf[TD_AG_ALBUM].data.n && !lvta.shelf[TD_AG_SINGLE].data.n))
        lvta.rows[n++] = LVTA_ROW_WAIT;
    else if (n == 1 || why != TD_OK) {
        lvta.note = TR(why == TD_NOWIFI ? "Connect to Wi-Fi first"
                       : why != TD_OK   ? "Can't connect to the server"
                                        : "No albums");
        lvta.rows[n++] = LVTA_ROW_NOTE;
    }
    lvta.head.pic = lvta.pic;
    /* Both come with the songs, in the place kept for them; without songs there is nothing to play. */
    lvta.head.pill[LVTA_PLAY] = lvta.songs.data.n ? TR("Play") : (const char *)0;
    lvta.head.pill[LVTA_INFO] = lvta.songs.data.n || songs != TD_ST_LOAD ? TR("Info") : (const char *)0;
    lvta.head.glyph[LVTA_PLAY] = "sg_play", lvta.head.glyph[LVTA_INFO] = "sg_info";
    memset(&lvta.m, 0, sizeof lvta.m);
    lvta.m.item = lvta_item, lvta.m.count = n, lvta.m.title = lvta.name;
    lvta.m.title_at = AL_HEAD_COLLAPSE;
    lvta.m.photo = lvta.photo ? lvta.pic : (const unsigned *)0;
    lvta.m.nav = nav, lvta.m.nnav = 3, lvta.m.title_end = NAV_VIEW_X;
    lvta.m.rev = rev + 1;
}

/* The photo, once its file is there: 1 when it has come. */
static int lvta_photo(void) {
    char url[80];
    if (lvta.photo || !lvta.pic || lsrc_cover(&lvta.s, deque_at(lvta.artist, 0), 0, url) != 1) return 0;
    if (!cc_decode(lvta.win, url, 1, AL_PHOTO_D, 2, lvta.pic)) return 0;
    ap_circle(lvta.pic, AL_PHOTO_D);
    lvta.photo = 1;
    return 1;
}

static void lvta_no_photo(void) {
    void *b = ap_placeholder(lvta.win, AL_PHOTO_D);
    const unsigned *px = b ? (const unsigned *)bitmap_lock_buffer_for_read(b) : (const unsigned *)0;
    if (px) {
        memcpy(lvta.pic, px, AL_PHOTO_D * AL_PHOTO_D * 4);
        bitmap_unlock_buffer(b);
    }
    if (b) bitmap_destroy(b);
}

static void lvta_refresh(void) {
    lvta.gen = tda_gen();
    lvta_photo(); /* (its address may have come) */
    lvta_model();
    lvc_redraw();
}

static int lvta_start(int at, int how, void (*open)(void *queue, int idx, int cls)) {
    if (lvta.artist) tds_recent_next(TD_REC_ARTIST, deque_at(lvta.artist, 0));
    return lsrc_play(&lvta.songs.s, CLASS_ARTISTS, lvta.songs.list, at, how, open);
}

static void lvta_open_all(int row) {
    int g = row == LVTA_ROW_SINGLES ? TD_AG_SINGLE : TD_AG_ALBUM;
    void *q;
    if (row == LVTA_ROW_SONGS) {
        songs_open_src_in(&lib_td, LS_SONGS, deque_at(lvta.tracks, 0), TR("Top Tracks"));
        return;
    }
    q = tds_artist_releases(lvta.id, lvta.name, g, lvta_group(g));
    if (!q) return;
    albums_open_src(&lib_td, deque_at(q, 0));
    deque_destroy(q);
}

static void lvta_tap(int row, int sub) {
    if (row == LVTA_ROW_HEAD && sub == LVTA_INFO)
        lvtd_info_open(0, lvta.id, lvta.name, "", "");
    else if (row == LVTA_ROW_HEAD) {
        if (!lvp_play(lvta.win, (void *)0, -1, lvta_start, 0, SO_IN_ORDER))
            lvta_start(0, SO_IN_ORDER, pod_start_player);
    } else if (sub == LVC_SHELF_ALL)
        lvta_open_all(row);
    else if (row == LVTA_ROW_SONGS)
        lvta.sheet = lvtd_songs_tap(&lvta.songs, sub, lvta_start);
    else
        lvtd_shelf_open(&lvta.shelf[row == LVTA_ROW_SINGLES ? TD_AG_SINGLE : TD_AG_ALBUM], sub);
}

static int lvta_fav(void) {
    ls_row_t x;
    lib_td.row(&lib_td, deque_at(lvta.artist, 0), &x);
    return x.fav > 0;
}

static void lvta_card(void) {
    int fav = lvta_fav();
    lvl_choice c[3] = {
        LVS_CHOICE("Go to Artist Radio", "pod_ic_sh_radio", LVTA_RADIO, 0, 0),
        LVS_CHOICE("Similar Artists", "pod_ic_vsartist", LVTA_SIMILAR, 0, 0),
        LVS_CHOICE(fav ? "Undo Favorite" : "Favorite", fav ? "pod_ic_sh_unfav" : "pod_ic_sh_fav", LVTA_FAV, 0, 0),
    };
    lvm_card(c, 3, LVL_PICK);
}

static void lvta_pick(int id) {
    if (id == LVTA_RADIO)
        tds_open_radio(1, lvta.id, lvta.name);
    else if (id == LVTA_SIMILAR)
        tds_open_similar_artists(lvta.id, lvta.name);
    else if (id == LVTA_FAV)
        ls_favorite(&lib_td, deque_at(lvta.artist, 0), lvta_fav());
}

static void lvta_act(int what, int arg) {
    if (lvp_act(what, arg)) return;
    if (what == LVU_BACK || what == LVC_BACK || what == LVC_BACK_POP) {
        if (!lvc_morph_close()) lvh_back();
    } else if (what == LVC_CUSTOM_TAP && arg >> 12 < lvta.m.count) {
        lvtd_tap_from(arg);
        lvta_tap(lvta.rows[arg >> 12], arg & 0xFFF);
        lvh_morph_clear();
    } else if (what == LVL_MORE)
        lvta_card();
    else if (what == LVL_PICK)
        lvta_pick(arg);
    else if (what == LVM_ROW)
        lvt_pick(arg);
    else if (what == LVC_RIGHT && !lvh_player())
        m1_open_now_playing();
}

static int lvta_work(void) {
    unsigned now = time_now_ms();
    const unsigned *bar;
    if (lvp_on()) return lvp_work();
    if ((bar = lvc_bar_px()) != 0)
        lvh_bar_px_gen(bar, lvc_bar_gen());
    else
        lvh_bar(lvc_bar());
    if (lvu_busy() || lvc_custom_busy()) return 0; /* (a press keeps what is under it) */
    if ((int)(now - lvta.next) >= 0) {
        lvta.next = now + LVTA_TICK_MS;
        if (tda_gen() != lvta.gen) {
            lvta_refresh();
            return 1;
        }
    }
    if ((lvta.sheet && !lvt_menu()) || (ls_cover_due(&lvta.s.covers) && lvta_photo())) {
        lvta.sheet = 0; /* (it has closed: a star may have changed) */
        lvta_refresh();
        return 1;
    }
    {
        unsigned t0 = time_now_ms();
        int left = LVTD_BURST_MAX, did = 0;
        if (lvtd_songs_work_burst(&lvta.songs, t0, &left)) did = 1;
        if (left > 0 && time_now_ms() - t0 < LVTD_BURST_MS &&
            lvtd_shelf_work_burst(&lvta.shelf[TD_AG_ALBUM], t0, &left))
            did = 1;
        if (left > 0 && time_now_ms() - t0 < LVTD_BURST_MS &&
            lvtd_shelf_work_burst(&lvta.shelf[TD_AG_SINGLE], t0, &left))
            did = 1;
        return did;
    }
}

static void lvta_front(void) {
    if (lvp_front()) return;
    lvta.next = time_now_ms() + LVTA_TICK_MS;
    lvta_refresh();
}

static lvh_park_mode lvta_park(void) { return lvc_custom_busy() ? LVH_PARK_BLOCKED : LVH_PARK_READY; }

static void lvta_suspend(void) {
    int k;
    if (lvta.sheet) rowmenu_close(lvt_sheet(lvta.win));
    lvta.off = lvc_off();
    for (k = 0; k < LVTA_SHELVES; ++k) lvta.shelf_off[k] = lvc_shelf_off(k);
}

static void lvta_wake(void) {
    int k;
    lvc_tiles_init();
    for (k = 0; k < LVTA_SHELVES; ++k) lvc_shelf_to(k, lvta.shelf_off[k]);
    lvta_model();
    lvc_give(&lvta.m, lvta.off);
}

static void lvta_end(void) {
    int k;
    lvp_drop();
    for (k = 0; k < LVTA_SHELVES; ++k) lvtd_shelf_end(&lvta.shelf[k]);
    lvtd_songs_end(&lvta.songs);
    lsrc_end(&lvta.s);
    lvt_end(lvta.win);
    if (lvta.artist) deque_destroy(lvta.artist);
    if (lvta.tracks) deque_destroy(lvta.tracks);
    free(lvta.pic);
    memset(&lvta, 0, sizeof lvta);
}

static int lvta_begin(void *win) {
    void *row;
    int k;
    memset(&lvta, 0, sizeof lvta);
    lvta.win = win, lvta.s.src = &lib_td, lvta.s.which = LS_ARTISTS;
    if (!(lvta.artist = so_row_deque(lvta_want))) return -1;
    row = deque_at(lvta.artist, 0);
    td_str_copy(lvta.id, sizeof lvta.id, lib_td.rec_id(&lib_td, row));
    td_str_copy(lvta.name, sizeof lvta.name, cc_str(row, REC_TITLE));
    if (!(lvta.tracks = tds_artist_tracks(lvta.id, lvta.name))) return -1;
    tds_on_open(LS_SONGS, deque_at(lvta.tracks, 0));
    tds_on_open(LS_ALBUMS, row);
    lvtd_songs_begin(&lvta.songs, win);
    lvc_tiles_init();
    for (k = 0; k < LVTA_SHELVES; ++k) {
        lvtd_shelf_begin(&lvta.shelf[k], win);
        lvta.shelf[k].years = LVTD_YEAR_ONLY, lvta.shelf[k].data.at = k;
        lvc_shelf_to(k, 0);
    }
    lvta.pic = calloc(AL_PHOTO_D * AL_PHOTO_D, 4);
    if (lvta.pic && !lvta_photo()) lvta_no_photo();
    lvta.next = time_now_ms() + LVTA_TICK_MS;
    lvta.gen = tda_gen();
    lvta_model();
    lvc_give(&lvta.m, 0);
    return 0;
}

int lvtd_artist_open(void *row) {
    static const lvh_page page = {
        .name = "LVGL TIDAL artist",
        .view = &lvc_view,
        .begin = lvta_begin,
        .act = lvta_act,
        .work = lvta_work,
        .front = lvta_front,
        .end = lvta_end,
        .dark = lvp_dark,
        .park = lvta_park,
        .suspend = lvta_suspend,
        .wake = lvta_wake,
        .data = &lvta,
        .size = sizeof lvta,
        .player = 1,
    };
    int r;
    lvta_want = row;
    r = lvh_open(&page);
    lvta_want = (void *)0;
    return r;
}
