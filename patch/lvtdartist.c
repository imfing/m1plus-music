/* A service's artist (patch/lvtd.h; docs/modules/tidal.md, subsonic.md): the photo and its blur, Play and Info, the
 * first top tracks, and a shelf per group of releases, whose heading opens the whole list. What differs by service is
 * in one lvar_source each: TIDAL's has albums and singles, Subsonic's albums alone.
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
#include "sbapi.h"
#include "sbsrc.h"
#include "lvhost.h"
#include "lvsrc.h"
#include "lvtd.h"
#include "lvtdshelf.h"
#include "rowmenu.h"

#define LVAR_TICK_MS 500
#define LVAR_WAIT_H 64
#define LVAR_SHELVES 2 /* one per TD_AG_* */
#define LVAR_WAIT_PAGE_H 160 /* under the head alone */

enum { LVAR_ROW_HEAD, LVAR_ROW_SONGS, LVAR_ROW_ALBUMS, LVAR_ROW_SINGLES, LVAR_ROW_WAIT, LVAR_ROW_NOTE, LVAR_ROWS };
enum { LVAR_PLAY, LVAR_INFO };
enum { LVAR_RADIO, LVAR_SIMILAR, LVAR_FAV };
enum { LVAR_TOP, LVAR_RELEASES }; /* the two lists a source is asked for */

typedef struct {
    const lib_src_t *lib;
    const lvtd_src_t *shelf; /* NULL: TIDAL's */
    int (*ask)(int list); /* LS_ST_*; asks if it never did or the Wi-Fi is back */
    void *(*top)(const char *id, const char *name); /* the top tracks as a song list's scope */
    void (*opened)(void *artist); /* what failed earlier is asked for again */
    void (*releases)(void); /* the shelves, from the cache */
    void (*all)(int group); /* a shelf's heading: the whole list */
    void (*info)(void);
    void (*radio)(void);
    void (*similar)(void); /* NULL: the service has none */
    void (*played)(void *artist);
    unsigned (*gen)(void);
    int kept; /* rows on the card are the answer while there is no Wi-Fi: no note under them */
} lvar_source;

static struct {
    void *win;
    const lvar_source *by;
    int again; /* a request found the queue full */
    lvc_model m;
    void *artist, *tracks; /* deques of one record: the artist, its top tracks as a song list's scope */
    char id[SBA_ID], name[SBA_TEXT];
    lvc_artist_data head;
    unsigned *pic; /* the photo, or the placeholder's glyph until it is there (photo) */
    int photo;
    lsrc_t s; /* the photo's */
    lvtd_songs songs;
    lvtd_shelf shelf[LVAR_SHELVES]; /* by TD_AG_* */
    unsigned char rows[LVAR_ROWS];
    const char *note;
    int off, shelf_off[LVAR_SHELVES], sheet;
    unsigned gen, next;
} lvar __attribute__((section(".scratch")));

static void *lvar_want __attribute__((section(".scratch"))); /* lvtd_artist_open's row and source, for begin */
static const lvar_source *lvar_want_by __attribute__((section(".scratch")));

static const char *lvar_group(int g) { return TR(g == TD_AG_SINGLE ? "Singles & EPs" : "Albums"); }

/* TIDAL's source. */
static int lvar_td_ask(int list) {
    int kind = list == LVAR_TOP ? TD_K_ARTIST_TRACKS : TD_K_ARTIST_ALBUMS, code;
    int st = tda_state(kind, lvar.id, &code);
    if (st == TD_ST_NONE || (st == TD_ST_FAIL && code == TD_NOWIFI && get_wifisignal() > 0)) {
        if (list == LVAR_TOP)
            tda_fetch_artist_tracks(lvar.id);
        else
            tda_fetch_artist_albums(lvar.id);
        st = tda_state(kind, lvar.id, &code);
    }
    if (st == TD_ST_LOAD) return LS_ST_LOADING;
    if (st != TD_ST_FAIL) return LS_ST_READY;
    return code == TD_NOWIFI ? LS_ST_OFFLINE : LS_ST_FAILED;
}

static void lvar_td_opened(void *artist) {
    tds_on_open(LS_SONGS, deque_at(lvar.tracks, 0));
    tds_on_open(LS_ALBUMS, artist);
}

static void lvar_td_releases(void) {
    td_album_t *part = calloc(LVTD_SHELF_FEW, sizeof *part);
    td_albums_t a;
    int g, i;
    if (!part) return;
    tda_artist_albums(lvar.id, &a);
    for (g = 0; g < LVAR_SHELVES; ++g) {
        int n = 0;
        for (i = 0; i < a.n; ++i) {
            if (td_album_group(&a.v[i]) != g) continue;
            if (n < LVTD_SHELF_FEW) part[n] = a.v[i];
            ++n;
        }
        lvtd_shelf_set(&lvar.shelf[g], lvar_group(g), part, m1_min(n, LVTD_SHELF_FEW));
        lvar.shelf[g].data.no_all = n <= LVTD_SHELF_FEW; /* (all of them stand there) */
    }
    tda_free_albums(&a);
    free(part);
}

static void lvar_td_all(int group) {
    void *q = tds_artist_releases(lvar.id, lvar.name, group, lvar_group(group));
    if (!q) return;
    albums_open_src(&lib_td, deque_at(q, 0));
    deque_destroy(q);
}

static void lvar_td_info(void) { lvtd_info_open(0, lvar.id, lvar.name, "", ""); }
static void lvar_td_radio(void) { tds_open_radio(1, lvar.id, lvar.name); }
static void lvar_td_similar(void) { tds_open_similar_artists(lvar.id, lvar.name); }
static void lvar_td_played(void *artist) { tds_recent_next(TD_REC_ARTIST, artist); }

static const lvar_source lvar_td = {&lib_td,
                                    (const lvtd_src_t *)0,
                                    lvar_td_ask,
                                    tds_artist_tracks,
                                    lvar_td_opened,
                                    lvar_td_releases,
                                    lvar_td_all,
                                    lvar_td_info,
                                    lvar_td_radio,
                                    lvar_td_similar,
                                    lvar_td_played,
                                    tda_gen,
                                    0};

/* Subsonic's source. */
static int lvar_nd_fetch(int list) {
    return list == LVAR_TOP ? sba_fetch_top(lvar.id, lvar.name) : sba_fetch_artist(lvar.id);
}

static int lvar_nd_ask(int list) {
    int kind = list == LVAR_TOP ? SBA_K_TOP : SBA_K_ARTIST, code = 0;
    int st = sba_state(kind, lvar.id, &code);
    if (st == SBA_ST_NONE || (st == SBA_ST_FAIL && code == SBA_NOWIFI && get_wifisignal() > 0)) {
        int rc = lvar_nd_fetch(list);
        if (rc == SBA_QFULL) { /* (nothing moves the gen for it) */
            lvar.again = 1;
            return LS_ST_LOADING;
        }
        if (rc == SBA_OK)
            st = sba_state(kind, lvar.id, &code);
        else
            st = SBA_ST_FAIL, code = rc;
    }
    if (st == SBA_ST_LOAD) return LS_ST_LOADING;
    if (st != SBA_ST_FAIL || code == SBA_NOTFOUND) return LS_ST_READY; /* (NOTFOUND: no name to ask by) */
    return code == SBA_NOWIFI ? LS_ST_OFFLINE : LS_ST_FAILED;
}

static void lvar_nd_opened(void *artist) {
    int k;
    (void)artist;
    sba_items_load(); /* the star */
    for (k = LVAR_TOP; k <= LVAR_RELEASES; ++k)
        if (sba_state(k == LVAR_TOP ? SBA_K_TOP : SBA_K_ARTIST, lvar.id, (int *)0) == SBA_ST_FAIL) lvar_nd_fetch(k);
}

/* The newest years first. */
static void lvar_nd_releases(void) {
    const sba_album_t *top[LVTD_SHELF_FEW];
    lvtd_cell_t *c = calloc(LVTD_SHELF_FEW, sizeof *c);
    sba_albums_t a;
    int n = 0, i, j;
    if (!c) return;
    sba_artist_albums(lvar.id, &a);
    for (i = 0; i < a.n; ++i) {
        const sba_album_t *x = &a.v[i];
        if (n == LVTD_SHELF_FEW && x->year <= top[n - 1]->year) continue;
        if (n < LVTD_SHELF_FEW) ++n;
        for (j = n - 1; j > 0 && top[j - 1]->year < x->year; --j) top[j] = top[j - 1];
        top[j] = x;
    }
    for (i = 0; i < n; ++i) lvnd_cell(&c[i], top[i]);
    lvtd_shelf_set_cells(&lvar.shelf[TD_AG_ALBUM], lvar_group(TD_AG_ALBUM), c, (const unsigned char *)0, n);
    lvar.shelf[TD_AG_ALBUM].data.no_all = 0; /* (the list also has All Songs, so it opens even when all stand here) */
    sba_free_albums(&a);
    free(c);
}

static unsigned lvar_nd_gen(void) {
    sba_items_load(); /* a star the server has taken is read from memory */
    return sba_gen();
}

/* The library's artist page, not albums_open_src, which would come back here. */
static void lvar_nd_all(int group) {
    (void)group;
    lvalbums_artist_open_src(&lib_nd, deque_at(lvar.artist, 0));
}

static void lvar_nd_info(void) {
    char cover[SBA_ID];
    sbs_rec_cover_id(deque_at(lvar.artist, 0), cover, sizeof cover);
    lvtd_info_open_nd(lvar.id, lvar.name, cover);
}

static void lvar_nd_radio(void) { sbs_open_artist_radio(lvar.id, lvar.name); }

static const lvar_source lvar_nd = {&lib_nd,
                                    &lvnd_shelf_src,
                                    lvar_nd_ask,
                                    sbs_artist_top_scope,
                                    lvar_nd_opened,
                                    lvar_nd_releases,
                                    lvar_nd_all,
                                    lvar_nd_info,
                                    lvar_nd_radio,
                                    (void (*)(void))0,
                                    (void (*)(void *))0,
                                    lvar_nd_gen,
                                    1};

static void lvar_item(int i, lvc_item *out) {
    int row = i >= 0 && i < lvar.m.count ? lvar.rows[i] : -1;
    if (row < 0) return;
    out->kind = LVC_CUSTOM;
    if (row == LVAR_ROW_HEAD)
        out->tail = LVC_CUST_ARTIST, out->max_v = LVC_ARTIST_H, out->extra = &lvar.head, out->title = lvar.name;
    else if (row == LVAR_ROW_SONGS)
        out->tail = LVC_CUST_SONGS, out->max_v = LVC_SONGS_H(lvar.songs.data.n), out->extra = &lvar.songs.data;
    else if (row == LVAR_ROW_WAIT)
        out->kind = LVC_GAP, out->flags = LVC_F_SPIN, out->max_v = i > 1 ? LVAR_WAIT_H : LVAR_WAIT_PAGE_H;
    else if (row == LVAR_ROW_NOTE)
        out->kind = LVC_NOTE, out->flags = LVC_F_CENTER, out->title = lvar.note;
    else
        out->tail = LVC_CUST_SHELF, out->max_v = LVC_SHELF_H,
        out->extra = &lvar.shelf[row == LVAR_ROW_SINGLES ? TD_AG_SINGLE : TD_AG_ALBUM].data;
}

static void lvar_model(void) {
    static const lvu_nav nav[3] = {{7, 44, LVC_BACK, "ah_nav_back", "ah_nav_back_down"},
                                   {NAV_VIEW_X, NAV_VIEW_W, LVL_MORE, "pod_nav_more", "pod_nav_more_down"},
                                   {260, 60, LVC_RIGHT, "ah_nav_play", "ah_nav_play_down"}};
    const lib_src_t *lib = lvar.by->lib;
    int rev = lvar.m.rev, n = 0, why = LS_ST_READY, songs, albums;
    songs = lvar.by->ask(LVAR_TOP);
    albums = lvar.by->ask(LVAR_RELEASES);
    lvtd_songs_set(&lvar.songs, TR("Top Tracks"), lib->list(lib, LS_SONGS, deque_at(lvar.tracks, 0)));
    lvar.by->releases();
    if (lvar.by->kept) {
        if (songs == LS_ST_OFFLINE && lvar.songs.data.n) songs = LS_ST_READY;
        if (albums == LS_ST_OFFLINE && lvar.shelf[TD_AG_ALBUM].data.n) albums = LS_ST_READY;
    }
    if (songs == LS_ST_FAILED || songs == LS_ST_OFFLINE) why = songs;
    if (albums == LS_ST_FAILED || albums == LS_ST_OFFLINE) why = albums;
    lvar.rows[n++] = LVAR_ROW_HEAD;
    if (lvar.songs.data.n) lvar.rows[n++] = LVAR_ROW_SONGS;
    /* What is under the songs waits for them, so nothing moves as the rest arrives. */
    if (lvar.songs.data.n || songs != LS_ST_LOADING) {
        if (lvar.shelf[TD_AG_ALBUM].data.n) lvar.rows[n++] = LVAR_ROW_ALBUMS;
        if (lvar.shelf[TD_AG_SINGLE].data.n) lvar.rows[n++] = LVAR_ROW_SINGLES;
    }
    if ((songs == LS_ST_LOADING && !lvar.songs.data.n) ||
        (albums == LS_ST_LOADING && !lvar.shelf[TD_AG_ALBUM].data.n && !lvar.shelf[TD_AG_SINGLE].data.n))
        lvar.rows[n++] = LVAR_ROW_WAIT;
    else if (n == 1 || why != LS_ST_READY) {
        lvar.note = TR(why == LS_ST_OFFLINE ? "Connect to Wi-Fi first"
                       : why != LS_ST_READY ? "Can't connect to the server"
                                            : "No albums");
        lvar.rows[n++] = LVAR_ROW_NOTE;
    }
    lvar.head.pic = lvar.pic;
    /* Both come with the songs, in the place kept for them; without songs there is nothing to play. */
    lvar.head.pill[LVAR_PLAY] = lvar.songs.data.n ? TR("Play") : (const char *)0;
    lvar.head.pill[LVAR_INFO] = lvar.songs.data.n || songs != LS_ST_LOADING ? TR("Info") : (const char *)0;
    lvar.head.glyph[LVAR_PLAY] = "sg_play", lvar.head.glyph[LVAR_INFO] = "sg_info";
    memset(&lvar.m, 0, sizeof lvar.m);
    lvar.m.item = lvar_item, lvar.m.count = n, lvar.m.title = lvar.name;
    lvar.m.title_at = AL_HEAD_COLLAPSE;
    lvar.m.photo = lvar.photo ? lvar.pic : (const unsigned *)0;
    lvar.m.nav = nav, lvar.m.nnav = 3, lvar.m.title_end = NAV_VIEW_X;
    lvar.m.rev = rev + 1;
}

/* The photo, once its file is there: 1 when it has come. */
static int lvar_photo(void) {
    char url[80];
    if (lvar.photo || !lvar.pic || lsrc_cover(&lvar.s, deque_at(lvar.artist, 0), 0, url) != 1) return 0;
    if (!cc_decode(lvar.win, url, 1, AL_PHOTO_D, 2, lvar.pic)) return 0;
    ap_circle(lvar.pic, AL_PHOTO_D);
    lvar.photo = 1;
    return 1;
}

static void lvar_no_photo(void) {
    void *b = ap_placeholder(lvar.win, AL_PHOTO_D);
    const unsigned *px = b ? (const unsigned *)bitmap_lock_buffer_for_read(b) : (const unsigned *)0;
    if (px) {
        memcpy(lvar.pic, px, AL_PHOTO_D * AL_PHOTO_D * 4);
        bitmap_unlock_buffer(b);
    }
    if (b) bitmap_destroy(b);
}

static void lvar_refresh(void) {
    lvar.gen = lvar.by->gen();
    lvar.again = 0;
    lvar_photo(); /* (its address may have come) */
    lvar_model();
    lvc_redraw();
}

static int lvar_start(int at, int how, void (*open)(void *queue, int idx, int cls)) {
    if (lvar.artist && lvar.by->played) lvar.by->played(deque_at(lvar.artist, 0));
    return lsrc_play(&lvar.songs.s, CLASS_ARTISTS, lvar.songs.list, at, how, open);
}

static void lvar_open_all(int row) {
    if (row == LVAR_ROW_SONGS)
        songs_open_src_in(lvar.by->lib, LS_SONGS, deque_at(lvar.tracks, 0), TR("Top Tracks"));
    else
        lvar.by->all(row == LVAR_ROW_SINGLES ? TD_AG_SINGLE : TD_AG_ALBUM);
}

static void lvar_tap(int row, int sub) {
    if (row == LVAR_ROW_HEAD && sub == LVAR_INFO)
        lvar.by->info();
    else if (row == LVAR_ROW_HEAD) {
        if (!lvp_play(lvar.win, (void *)0, -1, lvar_start, 0, SO_IN_ORDER))
            lvar_start(0, SO_IN_ORDER, pod_start_player);
    } else if (sub == LVC_SHELF_ALL)
        lvar_open_all(row);
    else if (row == LVAR_ROW_SONGS)
        lvar.sheet = lvtd_songs_tap(&lvar.songs, sub, lvar_start);
    else
        lvtd_shelf_open(&lvar.shelf[row == LVAR_ROW_SINGLES ? TD_AG_SINGLE : TD_AG_ALBUM], sub);
}

static int lvar_fav(void) {
    ls_row_t x;
    lvar.by->lib->row(lvar.by->lib, deque_at(lvar.artist, 0), &x);
    return x.fav > 0;
}

static void lvar_card(void) {
    int fav = lvar_fav(), n = 0;
    lvl_choice c[3];
    c[n++] = (lvl_choice)LVS_CHOICE("Go to Artist Radio", "pod_ic_vsradio", LVAR_RADIO, 0, 0);
    if (lvar.by->similar) c[n++] = (lvl_choice)LVS_CHOICE("Similar Artists", "pod_ic_vsartist", LVAR_SIMILAR, 0, 0);
    c[n++] =
        (lvl_choice)LVS_CHOICE(ls_fav_word(lvar.by->lib, fav), fav ? "pod_ic_vsunfav" : "pod_ic_vsfav", LVAR_FAV, 0, 0);
    lvm_card(c, n, LVL_PICK);
}

static void lvar_pick(int id) {
    if (id == LVAR_RADIO)
        lvar.by->radio();
    else if (id == LVAR_SIMILAR && lvar.by->similar)
        lvar.by->similar();
    else if (id == LVAR_FAV)
        ls_favorite(lvar.by->lib, deque_at(lvar.artist, 0), lvar_fav());
}

static void lvar_act(int what, int arg) {
    if (lvp_act(what, arg)) return;
    if (what == LVU_BACK || what == LVC_BACK || what == LVC_BACK_POP) {
        if (!lvc_morph_close()) lvh_back();
    } else if (what == LVC_CUSTOM_TAP && arg >> 12 < lvar.m.count) {
        lvtd_tap_from(arg);
        lvar_tap(lvar.rows[arg >> 12], arg & 0xFFF);
        lvh_morph_clear();
    } else if (what == LVL_MORE)
        lvar_card();
    else if (what == LVL_PICK)
        lvar_pick(arg);
    else if (what == LVM_ROW)
        lvt_pick(arg);
    else if (what == LVC_RIGHT && !lvh_player())
        m1_open_now_playing();
}

static int lvar_work(void) {
    unsigned now = time_now_ms();
    const unsigned *bar;
    if (lvp_on()) return lvp_work();
    if ((bar = lvc_bar_px()) != 0)
        lvh_bar_px_gen(bar, lvc_bar_gen());
    else
        lvh_bar(lvc_bar());
    if (lvu_busy() || lvc_custom_busy()) return 0; /* (a press keeps what is under it) */
    if ((int)(now - lvar.next) >= 0) {
        lvar.next = now + LVAR_TICK_MS;
        if (lvar.by->gen() != lvar.gen || lvar.again) {
            lvar_refresh();
            return 1;
        }
    }
    if ((lvar.sheet && !lvt_menu()) || (ls_cover_due(&lvar.s.covers) && lvar_photo())) {
        lvar.sheet = 0; /* (it has closed: a star may have changed) */
        lvar_refresh();
        return 1;
    }
    {
        unsigned t0 = time_now_ms();
        int left = LVTD_BURST_MAX, did = 0;
        if (lvtd_songs_work_burst(&lvar.songs, t0, &left)) did = 1;
        if (left > 0 && time_now_ms() - t0 < LVTD_BURST_MS &&
            lvtd_shelf_work_burst(&lvar.shelf[TD_AG_ALBUM], t0, &left))
            did = 1;
        if (left > 0 && time_now_ms() - t0 < LVTD_BURST_MS &&
            lvtd_shelf_work_burst(&lvar.shelf[TD_AG_SINGLE], t0, &left))
            did = 1;
        return did;
    }
}

static void lvar_front(void) {
    int k;
    if (lvp_front()) return;
    lvar.next = time_now_ms() + LVAR_TICK_MS;
    ls_cover_reset(&lvar.s.covers);
    lvtd_songs_retry(&lvar.songs);
    for (k = 0; k < LVAR_SHELVES; ++k) lvtd_shelf_retry(&lvar.shelf[k]);
    lvar_refresh();
}

static lvh_park_mode lvar_park(void) { return lvc_custom_busy() ? LVH_PARK_BLOCKED : LVH_PARK_READY; }

static void lvar_suspend(void) {
    int k;
    if (lvar.sheet) rowmenu_close(lvt_sheet(lvar.win));
    lvar.off = lvc_off();
    for (k = 0; k < LVAR_SHELVES; ++k) lvar.shelf_off[k] = lvc_shelf_off(k);
}

static void lvar_wake(void) {
    int k;
    lvc_tiles_init();
    for (k = 0; k < LVAR_SHELVES; ++k) lvc_shelf_to(k, lvar.shelf_off[k]);
    lvar_model();
    lvc_give(&lvar.m, lvar.off);
}

static void lvar_end(void) {
    int k;
    lvp_drop();
    for (k = 0; k < LVAR_SHELVES; ++k) lvtd_shelf_end(&lvar.shelf[k]);
    lvtd_songs_end(&lvar.songs);
    lsrc_end(&lvar.s);
    lvt_end(lvar.win);
    if (lvar.artist) deque_destroy(lvar.artist);
    if (lvar.tracks) deque_destroy(lvar.tracks);
    free(lvar.pic);
    memset(&lvar, 0, sizeof lvar);
}

static int lvar_begin(void *win) {
    void *row;
    int k;
    memset(&lvar, 0, sizeof lvar);
    lvar.win = win, lvar.by = lvar_want_by, lvar.s.src = lvar.by->lib, lvar.s.which = LS_ARTISTS;
    if (!(lvar.artist = so_row_deque(lvar_want))) return -1;
    row = deque_at(lvar.artist, 0);
    td_str_copy(lvar.id, sizeof lvar.id, lvar.by->lib->rec_id(lvar.by->lib, row));
    td_str_copy(lvar.name, sizeof lvar.name, cc_str(row, REC_TITLE));
    if (!(lvar.tracks = lvar.by->top(lvar.id, lvar.name))) return -1;
    lvar.by->opened(row);
    lvtd_songs_begin(&lvar.songs, win);
    lvar.songs.s.src = lvar.by->lib;
    lvc_tiles_init();
    for (k = 0; k < LVAR_SHELVES; ++k) {
        lvtd_shelf_begin(&lvar.shelf[k], win);
        lvar.shelf[k].src = lvar.by->shelf;
        lvar.shelf[k].years = LVTD_YEAR_ONLY, lvar.shelf[k].data.at = k;
        lvc_shelf_to(k, 0);
    }
    lvar.pic = calloc(AL_PHOTO_D * AL_PHOTO_D, 4);
    if (lvar.pic && !lvar_photo()) lvar_no_photo();
    lvar.next = time_now_ms() + LVAR_TICK_MS;
    lvar.gen = lvar.by->gen();
    lvar_model();
    lvc_give(&lvar.m, 0);
    return 0;
}

int lvtd_artist_open(const lib_src_t *src, void *row) {
    static const lvh_page page = {
        .name = "LVGL artist card",
        .view = &lvc_view,
        .begin = lvar_begin,
        .act = lvar_act,
        .work = lvar_work,
        .front = lvar_front,
        .end = lvar_end,
        .dark = lvp_dark,
        .park = lvar_park,
        .suspend = lvar_suspend,
        .wake = lvar_wake,
        .data = &lvar,
        .size = sizeof lvar,
        .player = 1,
    };
    int r;
    lvar_want = row, lvar_want_by = src == &lib_nd ? &lvar_nd : &lvar_td;
    r = lvh_open(&page);
    lvar_want = (void *)0;
    return r;
}
