/* The LVGL Songs page, stock side: a local song list or a playlist's contents, its index, cover tiles, head, card and
 * sheet (docs/modules/lvgl.md). patch/lvgl/lvlist.c draws it, patch/lvlists.c has its covers, patch/lvhost.c the
 * window, the timer and the log.
 *
 * The rules are in patch/songs.c, patch/songs.h: the query, the order, what a row says, what a tap plays,
 * what the card and the sheet do, and select mode, a playlist's Edit mode and Add Songs.
 */
#include "offsets.inc"
#include "stock.h"
#include "i18n.h"
#include "home.h"
#include "common.h"
#include "entries.h"
#include "covercache.h"
#include "coverflow.h"
#include "durations.h"
#include "favset.h"
#include "fnv.h"
#include "artsplit.h"
#include "azlist.h"
#include "grid.h"
#include "libsrc.h"
#include "palette.h"
#include "pins.h"
#include "playlists.h"
#include "plcover.h"
#include "rowmenu.h"
#include "search.h"
#include "songops.h"
#include "upnext.h"
#include "sbsrc.h"
#include "tdapi.h"
#include "tdexport.h"
#include "tdsrc.h"
#include "lvtd.h"
#include "songs.h"
#include "keyboard.h"
#include "nextalbum.h"
#include "plmeta.h"
#include "sorttags.h"
#include "lvlists.h"
#include "lvalbums.h"
#include "lvextra_pages.h"
#include "lvsrc.h"

/* TIDAL's Downloads have two orders more. */
enum { LSG_BY_ADDED = SONGS_BY_YEAR + 1, LSG_ORDERS };
/* The card's rows: a sort row's id is the sort_flag's row (0..3). */
enum {
    LSG_SELECT = 4,
    LSG_CLEAN,
    LSG_PIN,
    LSG_ALBUMS,
    LSG_SONGS,
    LSG_SEARCH,
    LSG_ADD,
    LSG_NEXT,
    LSG_AFTER,
    LSG_DOWNLOAD,
    LSG_FIND,
    LSG_FAV,
    LSG_PL_RENAME,
    LSG_EXPORT,
    LSG_ORDER, /* + SONGS_BY_* */
    LSG_VIEW = LSG_ORDER + LSG_ORDERS, /* + the ids of lva_choices */
    LSG_PL_SORT = LSG_VIEW + LVA_CHOICES,
    LSG_PL_BY /* + PL_SORT_* */
};
/* Playlist song sort orders (in-memory view order; defaults to PL_SORT_ORDER on open). */
enum { PL_SORT_ORDER, PL_SORT_TITLE, PL_SORT_ARTIST, PL_SORT_ALBUM, PL_SORT_YEAR, PL_SORT_COUNT };
/* Playlist duration worker states. */
enum { LSG_DUR_NONE = 0, LSG_DUR_SCAN, LSG_DUR_QUEUE, LSG_DUR_MEASURE, LSG_DUR_DONE };
/* The page's own actions. */
enum { LSG_NAV_SELECT = LVL_OWN, LSG_NAV_SEARCH, LSG_NAV_BACK, LSG_CLEAR_DL, LSG_DL_PAGE };
#define LSG_DUR_BATCH 64 /* playlist songs checked or queued per idle tick */

static struct {
    void *win;
    songs_list_t l;
    const char *key; /* the title's key, or 0: the title is name */
    char name[0x100];
    unsigned char ci[CLASSINFO_SIZE];
    int sort, rev; /* sort_flag as last read; the library's Z-A */
    lvl_model m;
    lvs_t art;
    void *list, *first; /* the stock list the rows are of, and its first record */
    unsigned count, sig;
    void *albums;
    unsigned db[PL_SIG]; /* the database as the albums were read, for a list with an albums view */
    unsigned ldb[LIB_DB_SIG]; /* database signature when the song list was last read */
    unsigned st_sig[4]; /* sort-names header signature when a local list was sorted with Sort Tags */
    int ldb_ok, st_ok, st_on;
    unsigned fav_epoch; /* fs_epoch() when the song list was last read */
    cc_recent_t covers;
    az_t az; /* its sections only: no widget of it exists here */
    int rv; /* the albums view: the list's albums (valb, rows of the library's), shown as v says */
    void *valb;
    lva_t v;
    int by, byrev; /* the songs' order in a list that has a choice of them */
    int pl_sort, pl_rev; /* playlist songs view sort order (PL_SORT_*) and direction */
    int shape; /* what the tiles are allocated for: 0 the songs, else the albums' columns, 1 a list */
    /* a playlist's head */
    unsigned *pic, *htmp;
    grid_t hg;
    unsigned hcov, hkey[4], htone;
    int hnk, hdrawn, hpend, hhave;
    int hblank, hlight; /* the placeholder is shown; the theme the head was made in */
    /* what is to be done once the page is in front again */
    int dirty, stale, picker, sheet, renamed, held, play_row;
    unsigned play_next;
    int off; /* where the list stood as another LVGL page came over this one */
    unsigned char *bits; /* Clean Up's marks */
    unsigned nbits;
    char foot[128];
    char title_save[0x200];
    lvu_nav nav[5];
    /* a server's list: our own copy (own), its scope (a deque of the row) */
    lsrc_t s;
    void *own, *scope, *hlist; /* hlist: first PL_SCAN rows in Playlist Order when a playlist is sorted */
    unsigned dlsec[2], td_pl_ver, sb_dl_gen, sb_alb_gen;
    int dlq, td_dlq, part, cut, sb_dl_ok, sb_alb_sort, sb_alb_rev; /* cut: a mix or a radio that came in part */
    char dl_line[64];
    /* select mode (a playlist's: Edit) and Add Songs */
    m1_sel_t sel;
    lvs_head head;
    int selecting, editing, only; /* only: an album's tracks, the page closes with the mode */
    int adding, add_off; /* the library over the playlist, which is saved */
    songs_list_t saved;
    void *row; /* the album's */
    unsigned *have, nhave; /* the playlist's songs as so_song_key pairs */
    char add_title[0x140];
    /* in-playlist search (pull-down on a playlist) */
    lvk_cfg kb;
    search_filter_t filt;
    int finding, find_off, find_woke, find_was_shown;
    unsigned *frows;
    unsigned fcap, fnrows;
    int fnterms;
    char fq[KB_MAX + 1], find_saved_kb[KB_MAX + 1];
    /* playlist total duration (patch/durations.c, CC_DURATIONS) */
    int lheld, dur_state, dur_tried, dur_more, dur_redraw;
    unsigned dur_total, dur_epoch, dur_scan, dur_acc, dur_miss, dur_prev_miss;
} lsg __attribute__((section(".scratch")));

static unsigned char lsg_every[SG_RAIL_ITEMS + 7] __attribute__((section(".scratch"))); /* a letter is its own entry */
static const songs_list_t *lsg_want __attribute__((section(".scratch"))); /* lvsongs_open's, for begin */
static const char *lsg_want_key __attribute__((section(".scratch")));
static const lib_src_t *lsg_want_src __attribute__((section(".scratch")));
static void *lsg_want_scope __attribute__((section(".scratch")));
static int lsg_want_which __attribute__((section(".scratch")));

static int lsg_lib(void) { return lsg.l.cls == CLASS_ALL_SONGS && !lsg.s.src; }
static int lsg_playlist(void) {
    return lsg.l.cls == CLASS_PLAYLIST_SONGS || (lsg.s.src && lsg.s.which == LS_PLAYLISTS);
}
static int lsg_td_tracks(void) { return lsg.s.src == &lib_td && lsg.s.which == LS_SONGS && !lsg.scope; }
static int lsg_sb_songs(void) { return lsg.s.src == &lib_nd && lsg.s.which == LS_SONGS && !lsg.scope; }
static int lsg_src_songs(void) { return lsg_td_tracks() || lsg_sb_songs(); }
static int lsg_td_dl(void) { return lsg.s.src == &lib_td && lsg.s.which == LS_DOWNLOADED; }
static int lsg_sb_dl(void) { return lsg.s.src == &lib_nd && lsg.s.which == LS_DOWNLOADED; }
static int lsg_src_dl(void) { return lsg_td_dl() || lsg_sb_dl(); }
static int lsg_td_queue(void) { return lsg.s.src == &lib_td && lsg.s.which == LS_DOWNLOADING; }
static int lsg_can_find(void) { return lsg_playlist() || lsg_src_songs() || (lsg_src_dl() && !lsg.rv); }
static void *lsg_scope(void) { return lsg.scope ? deque_at(lsg.scope, 0) : (void *)0; }
static int lsg_sb_radio(void) { return lsg.s.src == &lib_nd && lsg_playlist() && sbs_is_radio_scope(lsg_scope()); }
static int lsg_artist(void) { return lsg.l.cls == CLASS_ARTIST_SONGS || lsg.l.cls == CLASS_14; }
static int lsg_searches(void) {
    if (lsg_src_dl() || lsg_td_queue()) return 0; /* (the service's search is not of what is on the card) */
    if (lsg.s.src) return !lsg_playlist() && !lsg.scope && (ls_caps(lsg.s.src) & LS_CAP_SEARCH) != 0;
    return !lsg_playlist() && !lsg_artist() && lsg.l.cls != CLASS_GENRE_SONGS;
}
/* The settings file of a list that has the two views, Albums and Songs; NULL: it has the songs alone. */
static const char *lsg_view_file(void) {
    if (lsg_td_dl()) return TD_DL_VIEW_FILE;
    if (lsg_sb_dl()) return SB_DL_VIEW_FILE;
    if (lsg.s.src || lsg.l.album) return (const char *)0;
    return lsg.l.cls == CLASS_RECENTADD     ? RECENTADD_VIEW_FILE
           : lsg.l.cls == CLASS_GENRE_SONGS ? GENRE_VIEW_FILE
           : lsg.l.cls == CLASS_HIRES       ? HIRES_VIEW_FILE
                                            : (const char *)0;
}
static int lsg_sorts(void) { return lsg_view_file() && lsg.l.cls != CLASS_RECENTADD; } /* (that is newest first) */
static int lsg_direct(void) { return !lsg_lib() && !lsg_playlist() && !lsg_view_file(); }
static int lsg_changes(void) {
    return lsg.l.cls == CLASS_FAV || lsg.l.cls == CLASS_RECENT || lsg.l.cls == CLASS_OFTEN ||
           lsg.l.cls == CLASS_PLAYLIST_SONGS;
}
static int lsg_uses_sort_tags(void) {
    if (lsg.s.src || lsg.rv) return 0;
    if (lsg_lib()) return lsg.sort == 0;
    if (lsg_sorts()) return lsg.by == SONGS_BY_TITLE || lsg.by == SONGS_BY_ARTIST || lsg.by == SONGS_BY_ALBUM;
    if (lsg_playlist() && !lsg.adding && !lsg.editing)
        return lsg.pl_sort == PL_SORT_TITLE || lsg.pl_sort == PL_SORT_ARTIST || lsg.pl_sort == PL_SORT_ALBUM;
    return 0;
}
static int lsg_st_moved(void) {
    unsigned st[4];
    if (!lsg_uses_sort_tags() || !lsg.count) return 0;
    if (!lsg.st_ok || st_setting() != lsg.st_on) return 1;
    st_sig(st);
    return st[0] != lsg.st_sig[0] || st[1] != lsg.st_sig[1] || st[2] != lsg.st_sig[2] || st[3] != lsg.st_sig[3];
}
/* Whether a list whose table can change while covered (Favorites, Recently/Most Played, Playlist) needs a re-query. */
static int lsg_list_moved(void) {
    unsigned db[LIB_DB_SIG];
    if (!lsg_changes()) return 0;
    if (lsg.l.cls == CLASS_FAV && fs_epoch() != lsg.fav_epoch) return 1;
    return !lsg.ldb_ok || !lib_db_sig(db) || !lib_db_same(db, lsg.ldb);
}
static int lsg_flipped(void) { return lsg_lib() && lsg.rev && lsg.sort < 3; }
static int lsg_addrow(void) { return lsg_playlist() && !lsg.s.src && !lsg.count && !lsg.list && lsg.pic; }
static int lsg_cls(void) { return lsg.l.gsplit ? CLASS_ALL_SONGS : lsg.l.cls; } /* what Delete and Add take */
/* The stock list is still the one the rows are of. */
static int lsg_valid(void) {
    return grid_list_same(lsg.s.src ? lsg.own : *(void **)PDEQ_SHOWLIST, lsg.list, lsg.count, lsg.first);
}

/* Display row i to raw index in lsg.list (differs during active in-playlist search). */
static int lsg_row_idx(int i) {
    if (lsg.finding && lsg.fnterms) return i >= 0 && (unsigned)i < lsg.fnrows ? (int)lsg.frows[i] : -1;
    return i;
}
/* Direct record at raw index i in lsg.list. */
static void *lsg_raw_rec(int i) {
    return !lsg.rv && i >= 0 && (unsigned)i < lsg.count && lsg_valid() ? deque_at(lsg.list, (unsigned)i) : (void *)0;
}
/* The record of display row i, or NULL: the albums view, or a list another query replaced. */
static void *lsg_rec(int i) { return lsg_raw_rec(lsg_row_idx(i)); }
/* The library album row of album i of the albums view. */
static void *lsg_album(int i) {
    return lsg.rv && i >= 0 && i < lsg.m.count ? cc_row(lsg.valb, lsg.v.order, (unsigned)i) : (void *)0;
}

/* The view's file: Songs or Albums (0, 1), the albums as a list or a grid (l, g), the grid's columns, the albums' order
 * and the songs' (a digit, its letter from a for the other direction). What is missing or unknown is the default. */
static void lsg_view_read(void) {
    char b[8];
    int fd = open(lsg_view_file(), O_RDONLY, 0), c, dl = lsg_src_dl();
    memset(b, 0, sizeof b);
    if (fd >= 0) read(fd, b, 5), close(fd);
    lsg.rv = b[0] == '1';
    lsg.v.list = b[1] == 'l';
    lsg.v.cols = b[2] == '3' || b[2] == '4' ? b[2] - '0' : 2;
    lsg.v.rev = b[3] >= 'a';
    c = b[3] - (lsg.v.rev ? 'a' : '0');
    if (c < 0 || c >= CC_SORT_MODES) c = dl ? CC_SORT_RECENT : CC_SORT_ARTIST, lsg.v.rev = 0;
    lsg.v.sort = c;
    lsg.byrev = b[4] >= 'a';
    c = b[4] - (lsg.byrev ? 'a' : '0');
    if (c < 0 || c >= (dl ? LSG_ORDERS : SONGS_ORDERS)) c = dl ? LSG_BY_ADDED : SONGS_BY_TITLE, lsg.byrev = 0;
    lsg.by = c;
}

static int lsg_view_save(void) {
    char b[7] = "";
    b[0] = lsg.rv ? '1' : '0', b[1] = lsg.v.list ? 'l' : 'g', b[2] = (char)('0' + lsg.v.cols);
    b[3] = (char)((lsg.v.rev ? 'a' : '0') + lsg.v.sort), b[4] = (char)((lsg.byrev ? 'a' : '0') + lsg.by), b[5] = '\n';
    return home_write_atomic(lsg_view_file(), b) == 0;
}

/* The rows and their pictures. */
static void lsg_heading(int s, char out[LVL_HDR_MAX]) {
    if (lsg.rv) {
        lva_heading(&lsg.v, s, out);
        return;
    }
    if (lsg_td_queue()) {
        m1_fmt(out, LVL_HDR_MAX, TR(lsg.dlq == 1 ? "%d track" : "%d tracks"), lsg.dlq);
        return;
    }
    if (lsg.dlq) {
        snprintf(out, LVL_HDR_MAX, "%s", TR(s ? "Downloaded" : "Downloading"));
        return;
    }
    out[0] = (char)lsg.az.sec_letter[s], out[1] = 0;
}
static void lsg_rail_text(int i, char out[8]) {
    if (lsg.rv)
        lva_rail_text(&lsg.v, &lsg.m, i, out);
    else
        out[0] = (char)lsg.az.sec_letter[lsg.m.rail[i]], out[1] = 0;
}

static int lsg_src_tile(int i, unsigned *px) {
    void *r = lsg.rv ? lsg_album(i) : lsg_rec(i);
    return r ? lsrc_tile(&lsg.s, &lsg.art, r, cc_album_key(r), px) : 0;
}

static const char *lsg_file(int i, char url[80]) {
    void *r = lsg_rec(i);
    if (r) {
        cc_page_cover(&lsg.covers, lsg.albums, cc_album_key(r), cc_str(r, REC_ALBUM), url);
        return *url ? url : (const char *)0;
    }
    r = lsg_album(i);
    return r ? cc_url(url, cc_album_key(r)) : (const char *)0;
}

/* The Add Songs row's tile: the notes and the white badge over its grey. */
static int lsg_add_tile(int item, unsigned *px) {
    static const struct {
        const char *name;
        unsigned rgb;
    } mask[2] = {{"sg_addnote", SG_HANDLE_RGB}, {"sg_addbadge", 0x00ffffffu}};
    int i, k;
    (void)item;
    for (i = 0; i < LIST_ART * LIST_ART; ++i) px[i] = ui_ink(SG_ADD_TILE_RGB);
    for (k = 0; k < 2; ++k) {
        void *b = rowmenu_make_bmp(lsg.win, mask[k].name, LIST_ART, mask[k].rgb);
        const unsigned *s = b ? (const unsigned *)bitmap_lock_buffer_for_read(b) : (const unsigned *)0;
        for (i = 0; s && i < LIST_ART * LIST_ART; ++i) {
            unsigned a = s[i] >> 24, v = 0xff000000u, c;
            for (c = 0; c < 24; c += 8) v |= ((s[i] >> c & 255) * a + (px[i] >> c & 255) * (255 - a)) / 255 << c;
            px[i] = v;
        }
        if (s) bitmap_unlock_buffer(b);
        if (b) bitmap_destroy(b);
    }
    return 1;
}

static const unsigned *lsg_cover(int i, int *state) { return lvs_cover(&lsg.art, i, state); }

static int lsg_has(void *rec) {
    unsigned h[2], i;
    so_song_key(rec, h);
    for (i = 0; i < lsg.nhave; ++i)
        if (lsg.have[2 * i] == h[0] && lsg.have[2 * i + 1] == h[1]) return 1;
    return 0;
}

static int lsg_mark(int i) { return lsg_addrow() ? -1 : m1_sel_is(&lsg.sel, i); }

static int lsg_is_playing(void *r) {
    void *t;
    if (!r || lsg.adding || lsg.selecting) return 0;
    if (lsg.s.src) return lsg.s.src->playing && lsg.s.src->playing(lsg.s.src, r);
    t = cc_playing();
    return t && I(r, REC_CUE_START) == I(t, REC_CUE_START) && !strcmp(cc_str(r, REC_PATH), cc_str(t, REC_PATH));
}

static int lsg_all_favs(void) { /* TIDAL's collection too: a star on every row says nothing */
    return lsg.s.which == LS_FAVORITES || (lsg.s.src == &lib_td && lsg.s.which == LS_SONGS && !lsg.scope);
}

static void lsg_item(int i, lvl_item *out) {
    static char sub[300] __attribute__((section(".scratch"))), got[320] __attribute__((section(".scratch")));
    void *r = lsg_rec(i);
    if (r && lsg.s.src) {
        ls_row_t x;
        int cls = lsg.scope && lsg.s.which == LS_SONGS && !ls_is_feed(lsg_scope()) ? CLASS_ARTIST_SONGS : lsg.l.cls;
        memset(&x, 0, sizeof x);
        lsg.s.src->row(lsg.s.src, r, &x);
        out->title = songs_name(r), out->sub = songs_sub(r, cls, sub, sizeof sub);
        out->star = x.fav && !lsg_all_favs();
        out->flags = (x.offline ? LVL_ROW_OFF : 0) | (lsg_is_playing(r) ? LVL_ROW_WAVE : 0);
        if (lsg_td_dl()) x.dl = LS_DL_NONE; /* (all of them are downloaded) */
        if (lsg_td_queue() && x.dl == LS_DL_ACTIVE && x.pct > 0) {
            snprintf(got, sizeof got, *out->sub ? "%d%% · %s" : "%d%%", x.pct, out->sub);
            out->sub = got;
        }
        out->marks = lsrc_marks(&lsg.s, lsg.win, &x, &out->marks_w);
    } else if (r) {
        out->title = songs_name(r), out->sub = songs_sub(r, lsg.l.cls, sub, sizeof sub);
        out->star = lsg.l.cls != CLASS_FAV && fs_has_rec(r);
        if (lsg.adding)
            out->flags = LVL_ROW_NOHOLD | (lsg_has(r) ? LVL_ROW_ADDED : LVL_ROW_PLUS);
        else if (lsg_is_playing(r))
            out->flags = LVL_ROW_WAVE;
    } else if ((r = lsg_album(i)) != 0)
        out->title = cc_str(r, REC_ALBUM), out->sub = cc_str(r, REC_ARTIST);
    else if (lsg_addrow())
        out->title = TR("Add Songs"), out->flags = LVL_ROW_NOHOLD;
}

/* A song row's swipes: the sheet's Play Next and Favorite. An album's are the Albums page's. */
static int lsg_swipe(int i, lvl_swipe *out) {
    void *r = lsg_rec(i);
    int fav;
    if (lsg.s.src) return 0;
    if (lsg_album(i)) {
        lva_swipe(out);
        return 1;
    }
    if (!r) return 0;
    fav = fs_has_rec(r);
    out->icon[0] = "rm_ic_next", out->word[0] = TR("Play Next");
    out->icon[1] = fav ? "rm_ic_unfav" : "rm_ic_fav", out->word[1] = fav ? TR("Undo Favorite") : TR("Favorite");
    return 1;
}

static void lsg_refresh(int keep);
static void lsg_album_act(int i, int act);

static void lsg_swiped(int i, int left) {
    void *r = lsg_rec(i);
    if (lsg.rv) lsg_album_act(i, left ? RMA_ADD : RMA_NEXT);
    if (!r) return;
    if (left) {
        int was_fav = lsg.l.cls == CLASS_FAV && fs_has_rec(r);
        if (was_fav) lvl_removing(i);
        rowmenu_song_favorite(r);
        if (was_fav) {
            fs_dirty();
            lsg_refresh(1);
        } else
            lvl_redraw(); /* (the star) */
    } else
        rowmenu_song_next(r);
}

static int lsg_dur_owns(void) { return lsg.dur_state == LSG_DUR_QUEUE || lsg.dur_state == LSG_DUR_MEASURE; }

static void lsg_sync_nobuild(void) {
    int was = lsg.art.nobuild;
    lsg.art.nobuild = lsg_addrow() || lsg.s.src || lsg.finding || lsg_dur_owns();
    if (was && !lsg.art.nobuild) lsg.art.next = time_now_ms();
}

static void lsg_free_hlist(void) {
    if (lsg.hlist) deque_destroy(lsg.hlist), lsg.hlist = (void *)0;
}

/* The tiles for the shape the page has. 0 without memory. */
static int lsg_shape(void) {
    int shape = !lsg.rv ? 0 : lsg.v.list ? 1 : lsg.v.cols;
    lsg.art.make = lsg_addrow() ? lsg_add_tile : lsg.s.src ? lsg_src_tile : 0;
    lsg_sync_nobuild();
    lsg.art.list = lsg.rv ? lsg.valb : lsg.list;
    lsg.art.order = lsg.rv ? lsg.v.order : (const unsigned *)0;
    lsg.art.reach = lsg.rv ? 0 : SG_BUILD_N;
    lsg.art.count = lsg.m.count;
    if (lsg.shape == shape && lsg.art.tex) return 1;
    lsg.shape = shape;
    if (lsg.rv) return lva_shape(&lsg.v, &lsg.m, &lsg.art, 0);
    lsg.m.shape = LVL_ROWS, lsg.m.cols = 0, lsg.m.side = LIST_ART;
    return lvs_alloc(&lsg.art, 24, LIST_ART, LIST_R, 1);
}

static void lsg_tint(void) {
    if (lsg.pic && !lsg.adding && !lsg.finding && lsg.hhave) {
        lsg.m.bg_top = lvh_ground(lsg.htone, 0, AH_TINT_A_TOP, AH_TINT_A_BOT, AH_TINT_ROWS);
        lsg.m.bg_bot = lvh_ground(lsg.htone, AH_TINT_ROWS - 1, AH_TINT_A_TOP, AH_TINT_A_BOT, AH_TINT_ROWS);
        lsg.m.tint_fade = 1;
    } else {
        lsg.m.bg_top = lsg.m.bg_bot = 0;
        lsg.m.tint_fade = 0;
    }
}

/* Copies a finished mosaic bitmap into lsg.pic and updates the playlist's ambient tint. */
static int lsg_head_finish(grid_tile_t *t) {
    const unsigned char *s;
    unsigned line;
    int y;
    if (t->art != 1 || !t->bmp) return 0;
    s = (const unsigned char *)bitmap_lock_buffer_for_read(t->bmp);
    if (!s) return 0;
    line = bitmap_get_line_length(t->bmp);
    for (y = 0; y < PH_COVER; ++y) memcpy(lsg.pic + y * PH_COVER, s + y * line, PH_COVER * 4);
    bitmap_unlock_buffer(t->bmp);
    lsg.htone = lvh_tone(lsg.hkey[0] ^ (lsg.hkey[1] << 7) ^ 0x504c4d00u, lsg.pic, PH_COVER * PH_COVER) & 0xffffffu;
    lsg.hhave = 1, lsg.hblank = 0;
    lsg_tint();
    lvh_round(lsg.pic, PH_COVER, PH_COVER_R);
    return 1;
}

static void lsg_blank(void) {
    cc_decode(lsg.win, GRID_PLACEHOLDER, 0, PH_COVER, 1, lsg.pic);
    lvh_round(lsg.pic, PH_COVER, PH_COVER_R);
    lsg.hblank = 1;
}

/* The head in another theme: its placeholder and its ground. 1 when it changed. */
static int lsg_relight(void) {
    if (!lsg.pic || !lsg.hdrawn || lsg.hlight == pal_light()) return 0;
    lsg.hlight = pal_light();
    if (lsg.hblank) lsg_blank();
    lsg_tint();
    return 1;
}

/* A playlist's head: the chosen cover, or the one TIDAL has for it, else the mosaic of its first albums, over the placeholder.
 * Returns 1 when lsg.pic changed synchronously (caller outside lsg_read needs lvl_redraw). */
static int lsg_head(void) {
    unsigned key[4], cov = 0;
    int nk, fresh;
    grid_tile_t *t;
    plc_t c;
    if (!lsg.pic || lsg.adding) return 0;
    if (!lsg.s.src && plc_get(lsg.l.pl_id, lsg.name, &c)) cov = c.sig;
    memset(key, 0, sizeof key);
    if (lsg.s.src) {
        void *mlist = lsg.hlist ? lsg.hlist : lsg.list;
        int miss = 0;
        nk = lsg.s.src == &lib_td ? tds_playlist_key(lsg_scope(), key, &miss) : 0;
        if (!nk && !miss && mlist && deque_size(mlist)) nk = sbs_mosaic_keys(lsg.s.src, mlist, key, &miss);
        if (miss) ls_cover_wait(&lsg.s.covers);
    } else {
        void *mlist = lsg.hlist ? lsg.hlist : lsg.list;
        nk = lsg.count && (lsg.hlist || lsg_valid()) ? grid_mosaic_keys(mlist, lsg.albums, key, (int *)0) : 0;
    }
    lsg.m.on_pic = cov && (c.flags & PLC_FLAG_NAME) ? lsg.name : (const char *)0;
    if (lsg.hdrawn && cov == lsg.hcov &&
        (cov || lsg.editing || /* (Edit keeps the mosaic until Done) */
         (nk == lsg.hnk && key[0] == lsg.hkey[0] && key[1] == lsg.hkey[1] && key[2] == lsg.hkey[2] &&
          key[3] == lsg.hkey[3])))
        return 0;
    lsg.hdrawn = 1, lsg.hcov = cov, lsg.hnk = nk, lsg.hpend = 0, lsg.hlight = pal_light();
    memcpy(lsg.hkey, key, sizeof key);
    if (cov) {
        plc_art(lsg.pic, PH_COVER, c.style, c.tones, c.nt, c.seed);
        lsg.htone = lvh_tone(cov ^ 0x504c4300u, lsg.pic, PH_COVER * PH_COVER) & 0xffffffu;
        lsg.hhave = 1, lsg.hblank = 0;
        lsg_tint();
        lvh_round(lsg.pic, PH_COVER, PH_COVER_R);
    } else {
        lsg_blank();
        if (!nk) lsg.hhave = 0, lsg.htone = 0, lsg_tint();
    }
    if (cov || !nk) return 1;
    t = grid_tile(&lsg.hg, 0, 0, 0, &fresh);
    grid_free_art(t);
    t->art = 0, t->qi = 0;
    t->nq = nk > 1 && !lsg.htmp ? 1 : nk;
    memcpy(t->qkey, key, sizeof key);
    /* The library's thumbnails, or a server's one cover: at once, so that frame 0 has it and its tint. */
    if (!lsg.s.src || nk == 1) {
        while (!t->art) grid_mosaic(&lsg.hg, t, lsg.htmp);
        if (!lsg_head_finish(t)) lsg.hhave = 0, lsg.htone = 0, lsg_tint();
        return 1;
    }
    lsg.hpend = 1;
    return 0;
}

/* One source of the mosaic a tick. */
static void lsg_head_work(void) {
    int fresh;
    grid_tile_t *t = grid_tile(&lsg.hg, 0, 0, 0, &fresh);
    grid_mosaic(&lsg.hg, t, lsg.htmp);
    if (!t->art) return;
    lsg.hpend = 0;
    if (lsg_head_finish(t))
        lvl_redraw();
    else
        lsg.hdrawn = 0; /* a failed decode can retry even with the same keys */
}

/* The list: the query, the order, the sections. */
/* What select mode and Add Songs show in the place of the list's own navbar, pills, row ends and bar. */
static void lsg_nav(void);
static void lsg_chrome(void) {
    static const lvl_tool bar[4] = {LVS_ADD, LVS_DEL, LVS_EDEL, LVS_EPLUS};
    int n = !lsg.rv && lsg.count && !lsg.adding && !lsg.finding && !lsg_td_queue();
    lsg.m.select = lsg.m.bar_on = lsg.m.edit = 0;
    lsg.m.seltitle = lsg.m.selall = (const char *)0;
    memset(lsg.m.bar, 0, sizeof lsg.m.bar);
    lsg.m.kb = lsg.finding ? &lsg.kb : (const lvk_cfg *)0;
    lsg.m.can_edge_pop = lsg.finding ? 1 : 0;
    lsg.m.swipe = lsg.adding || lsg.selecting ? 0 : lsg_swipe;
    lsg.m.tail = lsg.rv ? LVL_CHEVRON : lsg_addrow() || lsg.adding || lsg.selecting ? LVL_BARE : LVL_MENU;
    lsg.m.pill[0] = n && !lsg.editing ? TR("Play") : (const char *)0;
    lsg.m.pill[1] = n && !lsg.editing ? TR("Shuffle") : (const char *)0;
    if (lsg.finding || lsg.adding || lsg.selecting)
        lsg.m.search = (const char *)0, lsg.m.search_id = 0;
    else if (lsg_can_find())
        lsg.m.search = lsg.count ? TR("Search") : (const char *)0, lsg.m.search_id = LSG_FIND;
    else if (lsg_searches())
        lsg.m.search = TR("Search"), lsg.m.search_id = LSG_SEARCH;
    else
        lsg.m.search = (const char *)0, lsg.m.search_id = 0;
    if (lsg.adding) {
        lsg.head.nav = (lvu_nav){7, 44, LVL_SELEND, "ah_nav_done", "ah_nav_done_down"};
        lsg.m.nav = &lsg.head.nav, lsg.m.nnav = 1, lsg.m.title_end = NAV_VIEW_X + NAV_VIEW_W;
        lsg.m.seltitle = lsg.add_title;
    } else if (lsg.selecting) {
        lvs_select(&lsg.m, &lsg.head, &lsg.sel, lsg.editing && lsg.count, lsg.editing);
        lsg.m.bar[0] = bar[lsg.editing ? 2 : 0], lsg.m.bar[1] = bar[lsg.editing ? 3 : 1];
        lsg.m.bar_on = lsg.editing ? 2 | (lsg.sel.nsel != 0) : lsg.sel.nsel ? 3 : 0;
        lsg.m.edit = lsg.editing && lsg.pic;
    } else
        lsg_nav();
    lsg_tint();
}

/* Playlist total duration: merge completed CC_DURATIONS results into the held durations table. */
static void lsg_dur_measured(void) {
    int n = cc_build_done(), i, k = 0;
    dur_ent_t *e;
    if (n <= 0) return;
    e = calloc((unsigned)n, sizeof *e);
    for (i = 0; e && i < n; ++i)
        if (cc_build_dur(i, &e[k].key, &e[k].size, &e[k].sec)) ++k;
    if (e && k) dur_merge(e, (unsigned)k);
    free(e);
}

static void lsg_dur_harvest_stop(void) {
    if (lsg.dur_state == LSG_DUR_MEASURE && lsg.dur_epoch == dur_epoch()) lsg_dur_measured();
    cc_build_stop();
}

static void lsg_dur_stop(void) {
    lsg.dur_redraw = 0;
    if (!lsg_dur_owns()) return;
    lsg_dur_harvest_stop();
    lsg.dur_state = LSG_DUR_SCAN, lsg.dur_tried = lsg.dur_more = 0;
    lsg.dur_scan = lsg.dur_acc = lsg.dur_miss = lsg.dur_prev_miss = 0;
    lsg_sync_nobuild();
}

/* The covers' job set and the lengths': Now Playing and the album page need the worker, and under them neither is polled. */
static void lsg_worker_stop(void) {
    lvs_build_stop(&lsg.art);
    lsg_dur_stop();
}

static void lsg_set_foot(void) {
    lsg.foot[0] = 0;
    if (lsg.adding || lsg.finding || lsg.part || lsg_td_queue()) return;
    if (lsg.rv) {
        if (lsg_src_dl() && lsg.m.count)
            m1_fmt(lsg.foot, sizeof lsg.foot, TR(lsg.m.count == 1 ? "%d Album" : "%d Albums"), lsg.m.count);
        return;
    }
    if (!lsg.count) return;
    if (lsg.s.src == &lib_td &&
        (lsg_td_tracks() || (lsg_playlist() && !tds_is_mix_scope(lsg_scope()) && !tds_is_radio_scope(lsg_scope())))) {
        int tot = tda_tracks_total(lsg_playlist() ? lsg.s.src->rec_id(lsg.s.src, lsg_scope()) : (const char *)0);
        if (tot > (int)lsg.count) {
            snprintf(lsg.foot, sizeof lsg.foot, TR("%d of %d tracks"), (int)lsg.count, tot);
            return;
        }
    }
    if (lsg_playlist() && lsg.dur_total) {
        char dur[64];
        dur_text(dur, sizeof dur, lsg.dur_total);
        dur_subst(lsg.foot, sizeof lsg.foot, TR(lsg.count == 1 ? "%d track, %s" : "%d tracks, %s"), (int)lsg.count, dur,
                  (const char *)0);
    } else {
        int songs = (int)lsg.count - lsg.dlq; /* (a download still to come is not one yet) */
        m1_fmt(lsg.foot, sizeof lsg.foot, TR(ls_song_key(lsg.s.src, songs == 1 ? "%d song" : "%d songs")), songs);
    }
}

/* In-playlist search helpers. */
static void lsg_find_close(void) {
    search_filter_close(&lsg.filt);
    free(lsg.frows);
    lsg.frows = (unsigned *)0, lsg.fcap = lsg.fnrows = 0, lsg.fnterms = 0, lsg.fq[0] = 0;
}

static void lsg_find_hold(void) {
    unsigned i;
    int hz = 0;
    for (i = 0; i < lsg.count && !hz; ++i) {
        void *r = lsg_raw_rec((int)i);
        if (!r) continue;
        hz = search_titles_hanzi(songs_name(r)) || search_titles_hanzi(cc_str(r, REC_ARTIST)) ||
             search_titles_hanzi(cc_str(r, REC_ALBUM));
    }
    if (hz) search_filter_hold(&lsg.filt);
}

static void lsg_find_match(void) {
    unsigned i;
    lsg.fnrows = 0;
    lsg.fnterms = search_filter_query(&lsg.filt, lsg.fq);
    if (lsg.fnterms) {
        if (lsg.count > lsg.fcap) {
            unsigned *g = calloc(lsg.count, sizeof *g);
            if (g) free(lsg.frows), lsg.frows = g, lsg.fcap = lsg.count;
        }
        if (lsg.frows)
            for (i = 0; i < lsg.count && i < lsg.fcap; ++i) {
                void *r = lsg_raw_rec((int)i);
                if (r && search_filter_song(&lsg.filt, r)) lsg.frows[lsg.fnrows++] = i;
            }
    }
    lsg.m.count = lsg.art.count = lsg.fnterms ? (int)lsg.fnrows : (int)lsg.count;
    lsg.m.empty = lsg.fnterms ? TR("No results") : TR(ls_song_key(lsg.s.src, "No songs"));
}

static void lsg_apply_sections(void) {
    lsg.m.act = (const char *)0, lsg.m.act_ask = 0;
    if (lsg.finding) {
        lsg.m.nsec = lsg.m.nrail = 0;
        return;
    }
    if (lsg.rv) return;
    if (lsg.dlq) { /* the downloads still to come are a section of their own, with Clear */
        lsg.dlsec[0] = 0, lsg.dlsec[1] = (unsigned)lsg.dlq;
        lsg.m.nsec = lsg.dlq < (int)lsg.count ? 2 : 1, lsg.m.start = lsg.dlsec, lsg.m.hdr = SG_HDR_H, lsg.m.nrail = 0;
        lsg.m.act = TR("Clear"), lsg.m.act_ask = LSG_CLEAR_DL;
        return;
    }
    lsg.m.nsec = lsg.az.nsec, lsg.m.start = lsg.az.sec_start, lsg.m.hdr = lsg.az.hdr_h;
    lsg.m.nrail = lsg.az.nsec >= 2 && !lsg.az.norail ? lsg.az.nsec : 0, lsg.m.rail = lsg_every;
}

static void lsg_find_enter(void) {
    if (!lsg_can_find() || !lsg.count || lsg.selecting || lsg.adding || lsg.finding) return;
    if (!lsg_valid()) {
        lsg_refresh(1);
        if (!lsg.count) return;
    }
    lsg_worker_stop();
    if (lsg.count > lsg.fcap) {
        unsigned *g = calloc(lsg.count, sizeof *g);
        if (!g) {
            pod_toast(TR("Not enough memory"));
            return;
        }
        free(lsg.frows);
        lsg.frows = g, lsg.fcap = lsg.count;
    }
    lsg.find_off = lvl_off();
    lsg.finding = 1, lsg.fq[0] = 0, lsg.fnrows = 0, lsg.fnterms = 0;
    lsg_find_hold();
    lvkb_config(&lsg.kb, TR(lsg_playlist() ? "Search Playlist" : "Search"), TR("Search"), KB_MAX, 0);
    lsg.m.head = LVL_COMPACT, lsg.m.title = lsg.name, lsg.m.foot = "";
    lsg.m.count = lsg.art.count = (int)lsg.count;
    lsg.m.empty = TR(ls_song_key(lsg.s.src, "No songs"));
    lsg_apply_sections();
    lsg_chrome();
    lsg_shape();
    lvs_empty(&lsg.art);
    lvl_again_slide(&lsg.m, 0, 1);
    lvh_bar(0);
}

static void lsg_find_leave(void) {
    if (!lsg.finding) return;
    lsg.finding = 0;
    lsg_find_close();
    lsg.m.head = lsg.pic ? LVL_COVER : LVL_TITLE, lsg.m.title = lsg.name, lsg.m.foot = lsg.foot;
    lsg.m.count = lsg.art.count = lsg_addrow() ? 1 : (int)lsg.count;
    lsg.m.empty = TR(ls_song_key(lsg.s.src, "No songs"));
    lsg_apply_sections();
    lsg_set_foot();
    lsg_chrome();
    lsg_shape();
    lvs_empty(&lsg.art);
    lvl_again_slide(&lsg.m, lsg.find_off, -1);
    if (lsg.pic) lvh_bar(lvl_bar());
}

/* The database was written since the library's albums were read, or its state cannot be read. */
static int lsg_moved(void) {
    unsigned db[PL_SIG];
    int i, moved = !playlists_sig(db);
    for (i = 0; i < PL_SIG && !moved; ++i) moved = db[i] != lsg.db[i];
    return moved;
}

/* The library's albums again. An empty library has none; a read that failed keeps the old ones, for another try. */
static void lsg_library(void) {
    unsigned db[PL_SIG];
    void *fresh;
    memset(db, 0, sizeof db);
    playlists_sig(db); /* (before the read: a write during it shows as one) */
    fresh = cc_albums();
    if (!fresh && cc_list_failed()) return;
    if (lsg.albums) deque_destroy(lsg.albums);
    lsg.albums = fresh;
    memcpy(lsg.db, db, sizeof db);
    memset(&lsg.covers, 0, sizeof lsg.covers); /* (its places are the old list's) */
}

static void lsg_free_albums(void) {
    lva_free(&lsg.v);
    if (lsg.valb) deque_destroy(lsg.valb);
    lsg.valb = (void *)0;
    lsg.sb_dl_ok = 0;
}

/* The albums of the list into valb, in their order; how many. The stock list is left empty: its songs were read for
 * this alone. */
static unsigned lsg_read_albums(void) {
    unsigned i, n, row[SONGS_RV_MAX];
    void *songs;
    if (lsg_sb_dl() && lsg.valb && lsg.sb_dl_ok && lsg.sb_dl_gen == sba_dl_rows() &&
        lsg.sb_alb_gen == sba_albums_gen() && lsg.sb_alb_sort == lsg.v.sort && lsg.sb_alb_rev == lsg.v.rev)
        return deque_size(lsg.valb);
    lsg_free_albums();
    if (lsg_src_dl()) {
        if (lsg_sb_dl())
            lsg.sb_dl_gen = sba_dl_rows(), lsg.sb_alb_gen = sba_albums_gen(), lsg.sb_alb_sort = lsg.v.sort,
            lsg.sb_alb_rev = lsg.v.rev;
        lsg.valb = lsg_td_dl() ? tds_dl_albums() : sbs_dl_albums();
        if (lsg.v.sort != CC_SORT_RECENT)
            lva_order(&lsg.v, lsg.valb, 1, 0);
        else if (lsg.valb && lsg.v.rev) /* (its list has the newest first, its rows no date) */
            songs_reverse(lsg.valb);
        if (lsg_sb_dl() && lsg.valb) lsg.sb_dl_ok = 1;
        return lsg.valb ? deque_size(lsg.valb) : 0;
    }
    if (lsg_moved()) lsg_library();
    if (lsg_sorts()) {
        songs = songs_query(&lsg.l) > 0 ? *(void **)PDEQ_SHOWLIST : (void *)0;
        lsg.valb = as_album_rows(songs, lsg.albums);
        lva_order(&lsg.v, lsg.valb, 0, 0);
    } else {
        n = songs_recent_albums(lsg.albums, lsg.l.cls, row);
        lsg.valb = _create_deque("stSongInfo");
        if (lsg.valb) deque_init(lsg.valb);
        for (i = 0; lsg.valb && i < n; ++i) _deque_push_back(lsg.valb, deque_at(lsg.albums, row[i]));
    }
    songs = *(void **)PDEQ_SHOWLIST;
    if (songs) deque_clear(songs);
    return lsg.valb ? deque_size(lsg.valb) : 0;
}

/* Read again; 1 when the rows are as before (their covers, their sections). */
static int lsg_read(void) {
    unsigned i, n = 0, sig = FNV_SEED, old = lsg.sig, oldn = (unsigned)lsg.m.count;
    unsigned char *rank = (unsigned char *)0;
    void *list = (void *)0, *was = lsg.own;
    int ranked = 0, az_flip = lsg_flipped(), nomem = 0, st = LS_ST_READY;
    lvs_build_stop(&lsg.art); /* (the worker's scan reads the list) */
    rowmenu_close(lvt_sheet(lsg.win)); /* (its row is one of the list that goes) */
    lsg.sheet = 0;
    lsg.sort = lsg_lib() ? *(int *)SORT_FLAG : 0;
    if (lsg.sort < 0 || lsg.sort > 4) lsg.sort = 0;
    lsg.list = lsg.first = (void *)0, lsg.count = 0;
    lsg.dlq = lsg.td_dlq = lsg.part = lsg.cut = 0, lsg.m.act = (const char *)0;
    lsg.m.line = lsg.m.line_icon = (const char *)0, lsg.m.link = (const char *)0;
    lsg.az.nsec = lsg.az.years = lsg.az.nrail = 0;
    if (lsg.rv) {
        lsg.ldb_ok = lsg.st_ok = 0;
        if (lsg_src_dl()) lsrc_mark(&lsg.s), lsg.td_dlq = lsg_td_dl() ? tda_dl_queued() : sba_dl_pending();
        n = lsg_read_albums();
        nomem = !lsg_src_dl() && !lsg.valb;
        for (i = 0; i < n; ++i) sig = (sig ^ cc_album_key(cc_row(lsg.valb, lsg.v.order, i))) * FNV_PRIME;
    } else {
        const lib_src_t *src = lsg.s.src;
        unsigned ldb[LIB_DB_SIG], st_cur[4] = {0, 0, 0, 0};
        int ldb_ok = 0, sort_ok = 1, title_sorted = 0, st_on = 0;
        unsigned fe = fs_epoch();
        lsg_free_albums();
        if (src) { /* completeness is read before the list: one read after "complete" is the whole one */
            lsrc_mark(&lsg.s);
            lsg.part = !lsg.scope && src->complete && !src->complete(src, lsg.s.which);
            lsg.cut = src == &lib_td && tds_is_cut(lsg.s.which, lsg_scope());
            lsg.td_pl_ver = src == &lib_td && lsg.s.which == LS_PLAYLISTS && lsg_scope()
                                ? tda_playlist_ver(src->rec_id(src, lsg_scope()))
                                : 0;
            list = lsg.own = src->list(src, lsg.s.which, lsg_scope());
            if (!list && src->state) st = src->state(src, lsg.s.which, lsg_scope());
            if (list && (lsg.s.which == LS_DOWNLOADED || lsg_td_queue()) && src->dl_rows) src->dl_rows(src, &lsg.dlq);
            if (lsg_td_dl()) lsg.td_dlq = tda_dl_queued();
        } else {
            if (lsg_changes()) ldb_ok = lib_db_sig(ldb);
            if (songs_query(&lsg.l) > 0) list = *(void **)PDEQ_SHOWLIST;
        }
        if (list) n = deque_size(list);
        if (lsg.dlq < 0 || lsg.dlq > (int)n) lsg.dlq = 0;
        if (list && lsg_uses_sort_tags()) st_on = st_setting(), st_sig(st_cur);
        if (list && lsg_lib() && lsg.sort == 0 && st_on) {
            if (st_begin()) {
                sort_ok = songs_sort(list, SONGS_BY_TITLE, lsg.rev);
                title_sorted = sort_ok;
            } else
                sort_ok = 0;
        }
        if (list && lsg_flipped() && !title_sorted) songs_reverse(list);
        if (list && lsg_sorts()) {
            unsigned from = lsg_sb_dl() ? (unsigned)lsg.dlq : 0;
            if (lsg.by != LSG_BY_ADDED)
                sort_ok =
                    src ? songs_sort_src_from(list, from, lsg.by, lsg.byrev) : songs_sort(list, lsg.by, lsg.byrev);
            else if (lsg_sb_dl() ? !lsg.byrev
                                 : lsg.byrev) /* TIDAL is newest first; Subsonic manifest is oldest first */
                songs_reverse_from(list, from);
        }
        lsg.list = list, lsg.first = n ? deque_at(list, 0) : (void *)0, lsg.count = n;
        lsg_free_hlist();
        if (lsg_playlist() && !lsg.adding) {
            if (list && !lsg.editing && (lsg.pl_sort != PL_SORT_ORDER || lsg.pl_rev)) {
                unsigned k = n < PL_SCAN ? n : PL_SCAN;
                lsg.hlist = _create_deque("stSongInfo");
                if (lsg.hlist) {
                    deque_init(lsg.hlist);
                    for (i = 0; i < k; ++i) _deque_push_back(lsg.hlist, deque_at(list, i));
                }
            }
            lsg_head(); /* mosaic stays in Playlist Order regardless of view sort */
            if (list && !lsg.editing) {
                if (lsg.pl_sort == PL_SORT_ORDER) {
                    if (lsg.pl_rev) songs_reverse(list);
                } else if (lsg.pl_sort > PL_SORT_ORDER && lsg.pl_sort < PL_SORT_COUNT) {
                    static const int pl_by[PL_SORT_COUNT] = {0, SONGS_BY_TITLE, SONGS_BY_ARTIST, SONGS_BY_ALBUM,
                                                             SONGS_BY_YEAR};
                    if (lsg.s.src)
                        songs_sort_src(list, pl_by[lsg.pl_sort], lsg.pl_rev);
                    else
                        sort_ok = songs_sort_playlist(list, pl_by[lsg.pl_sort], lsg.pl_rev, lsg.l.pl_id);
                }
            }
        }
        if (lsg_src_songs() && list) {
            if (lsg.pl_sort == PL_SORT_ORDER) {
                if (lsg_sb_songs())
                    songs_sort_src(list, SONGS_BY_CREATED, lsg.pl_rev);
                else if (lsg.pl_rev)
                    songs_reverse(list);
            } else if (lsg.pl_sort == PL_SORT_TITLE)
                songs_sort_src(list, SONGS_BY_TITLE, lsg.pl_rev);
            else if (lsg.pl_sort == PL_SORT_ARTIST)
                songs_sort_src(list, SONGS_BY_ARTIST, lsg.pl_rev);
            else if (lsg.pl_sort == PL_SORT_ALBUM)
                songs_sort_src(list, SONGS_BY_ALBUM, lsg.pl_rev);
        }
        lsg.l.own = title_sorted || lsg_sorts() ||
                    (lsg_playlist() && !lsg.s.src && !lsg.editing && (lsg.pl_sort != PL_SORT_ORDER || lsg.pl_rev));
        {
            int src_az = lsg_src_songs() && lsg.pl_sort == PL_SORT_TITLE;
            az_flip = src_az ? lsg.pl_rev : lsg_flipped();
            ranked = n && (lsg_lib() ? lsg.sort == 0 : src_az && !lsg.part);
        }
        if (ranked) rank = calloc(n, 1);
        for (i = 0; i < n; ++i) {
            void *r = deque_at(list, i);
            unsigned k = ranked ? (title_sorted ? songs_title_rank(r, az_flip) : songs_rank(r, az_flip)) : 0, sk[2];
            if (rank) rank[i] = (unsigned char)k;
            so_song_key(r, sk);
            sig = ((sig ^ cc_album_key(r)) * FNV_PRIME ^ k) * FNV_PRIME;
            sig = ((sig ^ sk[0]) * FNV_PRIME ^ sk[1]) * FNV_PRIME;
        }
        if (ranked && !rank) nomem = 1;
        if (!src && list && !nomem && sort_ok) {
            memcpy(lsg.st_sig, st_cur, sizeof lsg.st_sig);
            lsg.st_on = st_on, lsg.st_ok = 1;
        } else
            lsg.st_ok = 0;
        if (!src && ldb_ok && list && !nomem && sort_ok) {
            memcpy(lsg.ldb, ldb, sizeof lsg.ldb);
            lsg.ldb_ok = 1;
        } else
            lsg.ldb_ok = 0;
        lsg.fav_epoch = fe;
    }
    if (lsg.finding && !lsg.count) {
        lsg.finding = 0;
        lsg_find_close();
        lsg.m.head = lsg.pic ? LVL_COVER : LVL_TITLE, lsg.m.title = lsg.name, lsg.m.foot = lsg.foot;
    }
    lsg.m.count = lsg_addrow() ? 1 : (int)n;
    lsg.az.count = lsg.m.count;
    if (rank) {
        az_sections(&lsg.az, rank, 1);
        if (az_flip) az_flip_letters(&lsg.az);
        free(rank);
    }
    if (lsg.rv) {
        const az_t *z = &lsg.v.az;
        lva_sections(&lsg.v, &lsg.m, lsg.valb, lsg_src_dl(), !lsg_sorts());
        for (i = 0; i < (unsigned)lsg.m.nsec; ++i) /* (a year can change where the order does not) */
            sig = ((sig ^ z->sec_start[i]) * FNV_PRIME ^ z->sec_year[i]) * FNV_PRIME;
    }
    sig = (sig ^ (unsigned)lsg.dlq) * FNV_PRIME;
    if (lsg_src_dl()) sig = ((sig ^ (unsigned)lsg.td_dlq) * FNV_PRIME ^ (unsigned)lsg.rv) * FNV_PRIME;
    lsg.sig = sig;
    lsg_apply_sections();
    lsg.m.centre = lsg_addrow();
    lsg.m.spin = st == LS_ST_LOADING;
    lsg.m.empty = nomem                            ? TR("Not enough memory")
                  : lsg_src_dl() || lsg_td_queue() ? TR("No downloads")
                  : lsg.rv                         ? TR("No albums")
                  : lsg.s.src                      ? TR(ls_empty_key(st, ls_song_key(lsg.s.src, "No songs")))
                  : lsg_lib()                      ? TR("Update Library first")
                                                   : TR("No songs");
    if (lsg_sb_radio() || (lsg_playlist() && lsg.s.src == &lib_td && tds_is_radio_scope(lsg_scope())))
        lsg.m.line = cc_str(lsg_scope(), REC_ARTIST);
    if (lsg_src_dl() && lsg.td_dlq > 0) {
        m1_fmt(lsg.dl_line, sizeof lsg.dl_line, TR(ls_song_key(lsg.s.src, lsg.td_dlq == 1 ? "%d song" : "%d songs")),
               lsg.td_dlq);
        lsg.m.link = TR("Downloading"), lsg.m.link_val = lsg.dl_line, lsg.m.link_ask = LSG_DL_PAGE;
        lsg.m.link_icon = get_wifisignal() > 0 ? "nd_st_dl" : "nd_st_off";
    }
    if (lsg_playlist() && !lsg.adding && !lsg.part && n) {
        if (lsg.s.src) {
            unsigned total = 0, v = lsg.s.src->seconds != 0;
            for (i = 0; v && i < n; ++i) total += v = lsg.s.src->seconds(lsg.s.src, deque_at(list, i));
            lsg.dur_total = v ? total : 0, lsg.dur_state = LSG_DUR_NONE, lsg.dur_redraw = 0;
        } else if (sig != old || lsg.dur_epoch != dur_epoch() || lsg.dur_state == LSG_DUR_NONE) {
            if (lsg_dur_owns()) lsg_dur_harvest_stop();
            lsg.dur_total = 0, lsg.dur_tried = lsg.dur_more = lsg.dur_redraw = 0;
            lsg.dur_scan = lsg.dur_acc = lsg.dur_miss = lsg.dur_prev_miss = 0;
            lsg.dur_state = LSG_DUR_SCAN, lsg.dur_epoch = dur_epoch();
        }
    } else {
        if (lsg_dur_owns()) lsg_dur_harvest_stop();
        lsg.dur_total = 0, lsg.dur_state = LSG_DUR_NONE, lsg.dur_redraw = 0;
    }
    if (lsg.finding) {
        lsg_find_hold();
        lsg_find_match();
    }
    lsg_set_foot();
    if (!lsg_playlist() || lsg.adding) lsg_head();
    if (lsg.selecting && (sig != old || lsg.sel.count != lsg.count) && !m1_sel_reset(&lsg.sel, lsg.count))
        lsg.selecting = lsg.editing = 0;
    lsg_chrome();
    if (!lsg_shape()) lsg.m.empty = TR("Not enough memory"), lsg.m.count = lsg.art.count = 0, lsg.ldb_ok = 0;
    if (was && was != lsg.own) deque_destroy(was);
    return sig == old && (unsigned)lsg.m.count == oldn;
}

/* Read again where the list stands (keep), or from the top. */
static void lsg_refresh(int keep) {
    int was_find = lsg.finding;
    int same = lsg_read();
    if (!same) lvs_empty(&lsg.art);
    if (was_find && !lsg.finding) {
        lvl_again_slide(&lsg.m, 0, -2);
        if (lsg.pic) lvh_bar(lvl_bar());
    } else if (same && keep && !lsg.renamed && (lsg.rv ? lsg.m.count != 0 : lsg.count && (!lsg.dlq || lsg_td_queue())))
        lvl_redraw();
    else
        lvl_changed(keep);
    lsg.renamed = 0;
}

/* Playing. */
static int lsg_start(int at, int how, void (*open)(void *queue, int idx, int cls)) {
    if (!lsg_valid()) {
        lsg_refresh(1);
        return -1;
    }
    if (lsg.s.src) {
        if (lsg.s.src == &lib_td && lsg_playlist() && lsg.scope && !tds_is_radio_scope(lsg_scope()))
            tds_recent_next(TD_REC_PLAYLIST, lsg_scope());
        return lsrc_play(&lsg.s, lsg.l.cls, lsg.list, at, how, open);
    }
    return songs_play(&lsg.l, lsg.list, at, how, open, lsg_flipped());
}

/* Row `at` (-1: a random one), Now Playing over the list, its cover out of the row. */
static void lsg_play(int at, int how) {
    char url[80] = "";
    int raw = at >= 0 ? lsg_row_idx(at) : at;
    void *r;
    if (!lsg_valid()) {
        lsg_refresh(1);
        return;
    }
    if (at >= 0 && raw < 0) return;
    r = lsg_raw_rec(raw);
    if (r && lsg.s.src) {
        if (lsrc_cover(&lsg.s, r, cc_album_key(r), url) != 1) url[0] = 0;
        r = (void *)0; /* (Now Playing opens on the queue's own record) */
    } else if (r)
        cc_page_cover(&lsg.covers, lsg.albums, cc_album_key(r), cc_str(r, REC_ALBUM), url);
    lsg_worker_stop();
    lvp_lend(url);
    if (!lvp_play(lsg.win, r, at, lsg_start, raw, how)) lsg_start(raw, how, pod_start_player);
}

/* The playing track's row among those in view, or -1. */
static int lsg_playing(void) {
    void *t = cc_playing();
    int i, first = 0, last = -1;
    if (!t || lsg.rv) return -1;
    lvl_window(&first, &last);
    for (i = first; i <= last; ++i) {
        void *r = lsg_rec(i);
        if (lsg.s.src) {
            if (r && lsg.s.src->playing && lsg.s.src->playing(lsg.s.src, r)) return i;
            continue;
        }
        if (r && I(r, REC_CUE_START) == I(t, REC_CUE_START) && !strcmp(cc_str(r, REC_PATH), cc_str(t, REC_PATH)))
            return i;
    }
    return -1;
}

/* The card and the sheets. */
/* Select mode, a playlist's Edit mode, Add Songs. */
static void lsg_marked(void) { /* the marks changed */
    lsg_chrome();
    lvl_redraw();
}

static void lsg_select(int on) {
    int playlist = lsg_playlist();
    int sorted = playlist && (lsg.pl_sort != PL_SORT_ORDER || lsg.pl_rev);
    if (on && !m1_sel_reset(&lsg.sel, lsg.count)) return;
    lsg.selecting = on, lsg.editing = on && playlist;
    if (!on) m1_sel_reset(&lsg.sel, 0);
    if (!on && lsg.only) {
        lvh_back();
        return;
    }
    if (sorted) { /* Edit shows true database order for reorder; leaving restores the view sort */
        lsg_read();
        lvs_empty(&lsg.art);
        lvl_changed(0);
        return;
    }
    if (!on) lsg_head(); /* (the mosaic from the first albums now) */
    lsg_marked();
}

/* The list read again with the mode, its marks and its place: the rows are the same, in another order or not. */
static void lsg_reload_marks(void) {
    unsigned n = lsg.count, nsel = lsg.sel.nsel, bytes = (n + 7) / 8;
    unsigned char *keep = n && lsg.sel.bits ? calloc(bytes, 1) : (unsigned char *)0;
    if (keep) memcpy(keep, lsg.sel.bits, bytes);
    lsg_read();
    lvs_empty(&lsg.art);
    if (keep && lsg.count == n && lsg.sel.bits) {
        memcpy(lsg.sel.bits, keep, bytes);
        lsg.sel.nsel = nsel;
    }
    free(keep);
    lsg_marked();
}

static void lsg_drop(void) {
    int from, to;
    lvl_drag(&from, &to);
    if (!lsg_valid()) {
        lsg_refresh(1);
        return;
    }
    if (from >= 0 && songs_reorder(lsg.l.pl_id, lsg.name, lsg.list, from, to)) {
        m1_sel_move(&lsg.sel, from, to);
        lsg_reload_marks();
    } else
        lvl_redraw(); /* (the row is back where it was) */
}

static void lsg_adding(int on) {
    unsigned i, n;
    if (on) {
        lsg_dur_stop();
        if (lsg.count && !lsg_valid()) lsg_refresh(1);
        n = lsg.list ? lsg.count : 0;
        lsg.have = calloc(2 * (n + 1), sizeof *lsg.have);
        if (!lsg.have) return;
        for (i = 0; i < n; ++i) so_song_key(deque_at(lsg.list, i), &lsg.have[2 * i]);
        lsg.nhave = n;
        wk_subst(lsg.add_title, sizeof lsg.add_title, TR("Add to %s"), lsg.name);
        lsg.saved = lsg.l, lsg.add_off = lvl_off();
        lsg.l.cls = CLASS_ALL_SONGS;
        lsg.rev = set_read(SONGS_SORT_FILE, '0') == 'a';
        lsg.m.head = LVL_TITLE, lsg.m.title = "", lsg.m.plain_top = 1;
    } else {
        free(lsg.have);
        lsg.have = (unsigned *)0, lsg.nhave = 0;
        lsg.l = lsg.saved;
        lsg.rev = 0;
        lsg.m.head = lsg.pic ? LVL_COVER : LVL_TITLE, lsg.m.title = lsg.name, lsg.m.plain_top = 0;
    }
    lsg.adding = on;
    *(int *)G_CLASS_TYPE = lsg.l.cls;
    lsg_read();
    lvs_empty(&lsg.art);
    lvl_again(&lsg.m, on ? 0 : lsg.add_off);
}

/* A tap on a row of Add Songs: to the end of the playlist at once, as the stock picker adds it. */
static void lsg_add_row(int a) {
    unsigned h[2], *g;
    void *rec = lsg_rec(a);
    if (!rec) {
        lsg_refresh(1);
        return;
    }
    if (lsg_has(rec)) return;
    if (!so_add_row(CLASS_ALL_SONGS, lsg.list, lsg.count, (unsigned)a, lsg.saved.pl_id)) {
        pod_toast(TR("msg_addfailed"));
        return;
    }
    plm_updated(lsg.saved.pl_id, lsg.name);
    so_song_key(rec, h);
    g = calloc(2 * (lsg.nhave + 1), sizeof *g);
    if (g) {
        memcpy(g, lsg.have, 2 * lsg.nhave * sizeof *g);
        g[2 * lsg.nhave] = h[0], g[2 * lsg.nhave + 1] = h[1];
        free(lsg.have);
        lsg.have = g, ++lsg.nhave;
    }
    pod_toast(TR("msg_addplaylistsuccess"));
    lvl_redraw();
}

/* The bar: Add and Delete; in Edit mode Delete and Add Songs. */
static void lsg_bar(int k) {
    if (lsg.editing) {
        if (k) {
            lsg_adding(1);
        } else if (songs_remove_marked(lsg.l.pl_id, lsg.name, lsg.list, lsg.count, lsg.sel.bits, lsg.sel.nsel,
                                       lsg_valid())) {
            if (lsg.sel.nsel == 1) {
                unsigned j;
                for (j = 0; j < lsg.count; ++j)
                    if (m1_sel_is(&lsg.sel, (int)j)) {
                        lvl_removing((int)j);
                        break;
                    }
            }
            lsg_read();
            lvs_empty(&lsg.art);
            m1_sel_reset(&lsg.sel, lsg.count);
            lsg_chrome();
            lvl_changed(1);
        }
    } else if (!k) {
        if (so_add(lsg_cls(), lsg.count, lsg.sel.bits, lsg.sel.nsel, lsg_valid(), lsg.title_save, &lsg.picker) < 0)
            lsg_select(0), lsg_refresh(1);
    } else if (so_delete(lsg_cls(), lsg.list, lsg.count, lsg.sel.bits, lsg.sel.nsel, lsg_valid)) {
        lsg_select(0);
        if (!lsg.only) lsg_refresh(1);
    }
}

static void lsg_renamed(const char *name) {
    if (lsg.win && lsg.editing && songs_rename(lsg.l.pl_id, lsg.name, sizeof lsg.name, name)) lsg.renamed = 1;
}

static void lsg_pl_renamed(const char *name) {
    const ls_pl_t *pl;
    if (!lsg.win || !name || !name[0] || !lsg_playlist() || !(pl = ls_pl(lsg.s.src)) || !lsg_scope()) return;
    if (pl->rename(lsg.s.src->rec_id(lsg.s.src, lsg_scope()), name)) return;
    snprintf(lsg.name, sizeof lsg.name, "%s", name);
    lsg.m.title = lsg.name;
    lsg.renamed = 1;
    lvl_redraw();
}

static const char *lsg_src_songs_sort_file(void) { return lsg_td_tracks() ? TD_TRACKS_SORT_FILE : SB_SONGS_SORT_FILE; }

static void lsg_src_songs_sort_read(void) {
    int def = lsg_sb_songs() ? '1' : '0';
    int c = set_read(lsg_src_songs_sort_file(), def);
    if (c >= 'a' && c <= 'd')
        lsg.pl_sort = c - 'a', lsg.pl_rev = 1;
    else if (c >= '0' && c <= '3')
        lsg.pl_sort = c - '0', lsg.pl_rev = 0;
    else
        lsg.pl_sort = def - '0', lsg.pl_rev = 0;
}

static void lsg_src_songs_sort_save(void) {
    char b[3] = {(char)((lsg.pl_rev ? 'a' : '0') + lsg.pl_sort), '\n', 0};
    (void)home_write_atomic(lsg_src_songs_sort_file(), b);
}

/* Edit mode: the head's picture opens the Cover page, its name the keyboard. */
static void lsg_head_tap(int name) {
    unsigned key[4];
    int nk;
    if (name) {
        lvkb_prompt_open(TR("Rename Playlist"), TR("msg_newplaylists"), lsg.name, TR("Done"), KB_MAX, lsg_renamed);
        return;
    }
    memset(key, 0, sizeof key);
    nk = lsg.count && lsg_valid() ? grid_mosaic_keys(lsg.list, lsg.albums, key, (int *)0) : 0;
    lvplcover_open(lsg.l.pl_id, lsg.name, key, nk);
}

/* The orders of the view shown, the one in use ticked. How many, at most LVA_CHOICES. */
static int lsg_view_orders(lvl_choice *c) {
    static const char *const word[LSG_ORDERS] = {"Title", "Artist", "Album", "Release Date", "Recently Added"};
    int i, k, n = 0, dl = lsg_src_dl(), orders = dl ? LSG_ORDERS : SONGS_ORDERS;
    if (!lsg_sorts()) return 0;
    if (lsg.rv) {
        lvl_choice all[LVA_CHOICES];
        for (i = 0, k = lva_choices(&lsg.v, all, LSG_VIEW, LVA_SORTS, 1); i < k; ++i)
            if (all[i].id < LSG_VIEW + CC_SORT_MODES) c[n++] = all[i];
        return n;
    }
    for (i = 0; i < orders; ++i) {
        k = dl ? (i + LSG_BY_ADDED) % LSG_ORDERS : i; /* (its own order comes first) */
        c[n] = (lvl_choice)LVS_CHOICE(word[k], (const char *)0, (short)(LSG_ORDER + k),
                                      (unsigned char)(1 + (k == lsg.by)), !i);
        if (k == lsg.by)
            c[n].sub = k >= SONGS_BY_YEAR ? (lsg.byrev ? TR("Oldest First") : TR("Newest First"))
                       : lsg.byrev        ? TR("Z–A")
                                          : TR("A–Z");
        ++n;
    }
    return n;
}

/* The card of a list with two views: which, then what that view alone has. Downloads have more than the screen has
 * room for, so their orders are a card of their own. */
static void lsg_views_card(void) {
    int i, k, n = 2, dl = lsg_src_dl();
    lvl_choice by[LVA_CHOICES],
        c[LVA_CHOICES + 3] = {LVS_CHOICE("Albums", "pod_ic_vsalbums", LSG_ALBUMS, 1 + lsg.rv, 0),
                              LVS_CHOICE("Songs", "pod_ic_vssongs", LSG_SONGS, 1 + !lsg.rv, 0)};
    if (lsg_td_dl()) c[1].label = TR("Tracks");
    if (lsg.rv) n += lva_choices(&lsg.v, c + n, LSG_VIEW, 0, 1);
    k = lsg_view_orders(by);
    if (!dl) {
        for (i = 0; i < k; ++i) c[n++] = by[i];
        if (!lsg.rv && !lsg.s.src) c[n++] = (lvl_choice)LVS_CHOICE("Select", "pod_ic_vsselect", LSG_SELECT, 0, 1);
    } else if (lsg.m.count) {
        c[n] = (lvl_choice)LVS_CHOICE("Sort", "pod_ic_vssort", LSG_PL_SORT, 0, 1);
        for (i = 0; i < k; ++i)
            if (by[i].tick == 2) c[n].sub = by[i].label;
        ++n;
        if (!lsg.rv) c[n++] = (lvl_choice)LVS_CHOICE("Search", "pod_ic_vssearch", LSG_FIND, 0, 1);
        if (lsg_td_dl())
            c[n++] = (lvl_choice)LVS_CHOICE("Export", "pod_ic_vsexport", LSG_EXPORT, 0, (unsigned char)lsg.rv);
    }
    lvm_card(c, n, LVL_PICK);
}

static const char *const lsg_pl_sort_word[PL_SORT_COUNT] = {"Playlist Order", "Title", "Artist", "Album",
                                                            "Release Date"};

static void lsg_pl_sort_card(void) {
    lvl_choice c[PL_SORT_COUNT];
    int i;
    memset(c, 0, sizeof c);
    for (i = 0; i < PL_SORT_COUNT; ++i) {
        c[i].label = TR(lsg_pl_sort_word[i]);
        c[i].id = (short)(LSG_PL_BY + i);
        c[i].tick = (unsigned char)(1 + (i == lsg.pl_sort));
        if (i == lsg.pl_sort)
            c[i].sub = i == PL_SORT_ORDER  ? (lsg.pl_rev ? TR("Reversed") : (const char *)0)
                       : i == PL_SORT_YEAR ? (lsg.pl_rev ? TR("Oldest First") : TR("Newest First"))
                                           : (lsg.pl_rev ? TR("Z–A") : TR("A–Z"));
    }
    lvm_card(c, PL_SORT_COUNT, LVL_PICK);
}

static int lsg_can_fav_playlist(void) {
    ls_row_t x;
    if (!lsg.s.src || !lsg_playlist() || !(lsg.s.src->caps & LS_CAP_FAV_ITEM) || !lsg_scope()) return 0;
    memset(&x, 0, sizeof x);
    if (lsg.s.src->row) lsg.s.src->row(lsg.s.src, lsg_scope(), &x);
    return x.fav >= 0;
}

/* A radio or a mix of TIDAL: another one tomorrow, so the whole of it can be kept in a playlist. */
static int lsg_td_adds(void) {
    return lsg.s.src == &lib_td && lsg_playlist() && lsg.count &&
           (tds_is_radio_scope(lsg_scope()) || tds_is_mix_scope(lsg_scope()));
}

static void lsg_td_add_all(void) {
    unsigned size = lsg.count * TD_ID, used = 0, i;
    char *ids;
    if (lsg.cut) { /* not a part of it as if it were all: the rest is asked for again */
        if (get_wifisignal() <= 0) {
            pod_toast(TR("Connect to Wi-Fi first"));
            return;
        }
        tds_on_open(lsg.s.which, lsg_scope());
        lsg_refresh(1);
        pod_toast(TR("Not all songs loaded, loading again"));
        return;
    }
    ids = (char *)calloc(size, 1);
    if (!ids) {
        pod_toast(TR("Not enough memory"));
        return;
    }
    for (i = 0; i < lsg.count; ++i) {
        void *r = lsg_raw_rec((int)i);
        const char *id = r ? lib_td.rec_id(&lib_td, r) : "";
        if (*id && used < size) used += (unsigned)snprintf(ids + used, size - used, "%s%s", used ? "," : "", id);
    }
    if (*ids) lvtd_pl_pick(ids, lsg.name);
    free(ids);
}

static void lsg_card(void) {
    static const char *const word[4] = {"Title", "File Name", "Format", "Recently Added"};
    lvl_choice c[8];
    int i, n = 0, ticked = lsg.sort > 3 ? 3 : lsg.sort, rev = lsg.sort == 4 || lsg_flipped();
    if (lsg_view_file()) {
        lsg_views_card();
        return;
    }
    memset(c, 0, sizeof c);
    if (lsg.s.src) {
        if (lsg_src_songs()) {
            static const char *const td_sort[4] = {"Recently Added", "Title", "Artist", "Album"};
            c[n++] = (lvl_choice)LVS_CHOICE("Search", "pod_ic_vssearch", lsg.count ? LSG_FIND : LSG_SEARCH, 0, 0);
            for (i = 0; i < 4; ++i) {
                lvl_choice *k = &c[n++];
                k->label = TR(td_sort[i]), k->sub = k->icon = (const char *)0;
                k->id = (short)(LSG_PL_BY + i), k->tick = (unsigned char)(1 + (i == lsg.pl_sort)), k->red = 0,
                k->hair = !i;
                if (i == lsg.pl_sort)
                    k->sub = i == PL_SORT_ORDER ? (lsg.pl_rev ? TR("Oldest First") : TR("Newest First"))
                                                : (lsg.pl_rev ? TR("Z–A") : TR("A–Z"));
            }
            lvm_card(c, n, LVL_PICK);
            return;
        }
        if (lsg_playlist() && ls_pl_own(lsg.s.src, lsg_scope()))
            c[n++] = (lvl_choice)LVS_CHOICE("Rename", "pod_ic_vsrename", LSG_PL_RENAME, 0, 0);
        if (lsg_playlist() && lsg.count) {
            c[n] = (lvl_choice)LVS_CHOICE("Sort", "pod_ic_vssort", LSG_PL_SORT, 0, n != 0);
            c[n++].sub = TR(lsg_pl_sort_word[lsg.pl_sort]);
            if (lsg_td_adds()) c[n++] = (lvl_choice)LVS_CHOICE("Add to Playlist", "pod_ic_vsadd", LSG_ADD, 0, 1);
            if (lsg.s.src->caps & LS_CAP_DOWNLOAD && !lsg_sb_radio())
                c[n++] = (lvl_choice)LVS_CHOICE("Download", "pod_ic_vsdownload", LSG_DOWNLOAD, 0, 1);
        }
        if (lsg_can_fav_playlist()) {
            ls_row_t x;
            memset(&x, 0, sizeof x);
            if (lsg.s.src->row) lsg.s.src->row(lsg.s.src, lsg_scope(), &x);
            c[n] = (lvl_choice)LVS_CHOICE(ls_fav_word(lsg.s.src, x.fav), x.fav ? "pod_ic_vsunfav" : "pod_ic_vsfav",
                                          LSG_FAV, 0, n != 0);
            ++n;
        }
        if (n) lvm_card(c, n, LVL_PICK);
        return;
    }
    if (lsg_playlist()) {
        int pinned = pins_has_playlist(lsg.l.pl_id, lsg.name);
        c[n++] = (lvl_choice)LVS_CHOICE("Edit", "pod_ic_vsrename", LSG_SELECT, 0, 0);
        c[n++] = (lvl_choice)LVS_CHOICE("Clean Up", "pod_ic_vsclean", LSG_CLEAN, 0, 0);
        if (lsg.count) {
            c[n] = (lvl_choice)LVS_CHOICE("Sort", "pod_ic_vssort", LSG_PL_SORT, 0, 1);
            c[n++].sub = TR(lsg_pl_sort_word[lsg.pl_sort]);
        }
        c[n++] = (lvl_choice){TR(pins_label_playlist(lsg.l.pl_id, lsg.name)),
                              (const char *)0,
                              pinned ? "pod_ic_vsunpin" : "pod_ic_vspin",
                              LSG_PIN,
                              0,
                              1,
                              0,
                              0};
        if (lsg.count) {
            c[n++] = (lvl_choice)LVS_CHOICE("Add to Playlist", "pod_ic_vsadd", LSG_ADD, 0, 0);
            c[n++] = (lvl_choice)LVS_CHOICE("Play Next", "pod_ic_vsnext", LSG_NEXT, 0, 1);
            c[n++] = (lvl_choice)LVS_CHOICE("Play After", "pod_ic_vsafter", LSG_AFTER, 0, 0);
        }
    } else {
        if (lsg_lib()) c[n++] = (lvl_choice)LVS_CHOICE("Search", "pod_ic_vssearch", LSG_SEARCH, 0, 0);
        c[n++] = (lvl_choice)LVS_CHOICE("Select", "pod_ic_vsselect", LSG_SELECT, 0, 0);
        for (i = 0; lsg_lib() && i < 4; ++i) {
            lvl_choice *k = &c[n++];
            k->label = TR(word[i]), k->sub = k->icon = (const char *)0;
            k->id = (short)i, k->tick = (unsigned char)(1 + (i == ticked)), k->red = 0, k->hair = !i;
            if (i == ticked)
                k->sub = i < 3 ? (rev ? TR("Z–A") : TR("A–Z")) : (rev ? TR("Oldest First") : TR("Newest First"));
        }
    }
    lvm_card(c, n, LVL_PICK);
}

static void lsg_view(int albums) {
    if (!lsg_view_file() || albums == lsg.rv) return;
    lsg.rv = albums;
    lsg_view_save();
    lsg_refresh(0);
}

/* An order of the view was taken; the ticked one turns round. A save that fails changes nothing. */
static void lsg_order(int k, int *sort, int *rev) {
    int was = *sort, dir = *rev;
    *rev = k == was && !dir, *sort = k;
    if (!lsg_view_save()) {
        *sort = was, *rev = dir;
        return;
    }
    lsg_read();
    lvs_empty(&lsg.art);
    lvl_changed(0);
}

/* A row of lva_choices. */
static void lsg_view_pick(int k) {
    if (k < CC_SORT_MODES) {
        lsg_order(k, &lsg.v.sort, &lsg.v.rev);
        return;
    }
    if (!lva_view(&lsg.v, k == LVA_LIST)) return;
    lsg_view_save();
    lsg_shape();
    lva_sections(&lsg.v, &lsg.m, lsg.valb, lsg_src_dl(), !lsg_sorts());
    lvl_changed(1);
}

static int lsg_clean_get(void **list, unsigned *count, unsigned char **bits) {
    unsigned n = (lsg.count + 7) / 8;
    if (n != lsg.nbits) {
        free(lsg.bits);
        lsg.bits = n ? calloc(n, 1) : (unsigned char *)0;
        lsg.nbits = lsg.bits ? n : 0;
    }
    *list = lsg.list, *count = lsg.bits ? lsg.count : 0, *bits = lsg.bits;
    return lsg_valid();
}

static void lsg_reload(void) { lsg_refresh(1); }

static void lsg_search(void);

/* Add to Playlist: the picker, on a selection of the n rows from `from`. */
static void lsg_add_rows(unsigned from, unsigned n) {
    unsigned char *sel;
    unsigned i;
    if (from >= lsg.count || n > lsg.count - from) return;
    sel = calloc((lsg.count + 7) / 8, 1);
    if (!sel) {
        pod_toast(TR("msg_addfailed"));
        return;
    }
    for (i = from; i < from + n; ++i) sel[i >> 3] |= (unsigned char)(1 << (i & 7));
    if (so_add(lsg_cls(), lsg.count, sel, n, lsg_valid(), lsg.title_save, &lsg.picker) < 0) lsg_refresh(1);
    free(sel);
}

static void lsg_pick(int id) {
    if (id == LSG_FIND) {
        lsg_find_enter();
    } else if (id == LSG_SEARCH) {
        if (!lsg.selecting) lsg_search();
    } else if (id == LSG_SELECT) {
        if (lsg_playlist() || lsg.count) lsg_select(1);
    } else if (id == LSG_CLEAN) {
        songs_clean_t c = {lsg.l.pl_id, lsg.name, lsg_clean_get, lsg_reload};
        songs_clean(&c);
    } else if (id == LSG_PIN) {
        if (lsg.hlist)
            songs_pin(lsg.l.pl_id, lsg.name, lsg.hlist, deque_size(lsg.hlist), lsg.albums);
        else if (!lsg.count || lsg_valid())
            songs_pin(lsg.l.pl_id, lsg.name, lsg.list, lsg.count, lsg.albums);
    } else if (id == LSG_ADD) {
        if (lsg_td_adds())
            lsg_td_add_all();
        else if (!lsg.s.src && !lsg.selecting)
            lsg_add_rows(0, lsg.count);
    } else if (id == LSG_NEXT || id == LSG_AFTER) {
        if (lsg.s.src || !lsg.count) return;
        if (!lsg_valid()) {
            lsg_refresh(1);
            return;
        }
        rowmenu_upnext_toast(upnext_add(lsg.list, id == LSG_AFTER), id == LSG_AFTER);
    } else if (id == LSG_DOWNLOAD) {
        if (lsg.s.src && lsg.s.src->act && lsg.count) lsg.s.src->act(lsg.s.src, lsg.list, LS_ACT_DOWNLOAD_ALL);
    } else if (id == LSG_EXPORT) {
        (void)lvtdx_open((const char *)0);
    } else if (id == LSG_FAV) {
        if (lsg_can_fav_playlist()) {
            ls_row_t x;
            memset(&x, 0, sizeof x);
            if (lsg.s.src->row) lsg.s.src->row(lsg.s.src, lsg_scope(), &x);
            ls_favorite(lsg.s.src, lsg_scope(), x.fav > 0);
        }
    } else if (id == LSG_PL_RENAME) {
        if (lsg_playlist() && ls_pl_own(lsg.s.src, lsg_scope())) {
            if (get_wifisignal() <= 0)
                pod_toast(TR("Connect to Wi-Fi first"));
            else
                lvkb_prompt_open(TR("Rename Playlist"), TR("msg_newplaylists"), lsg.name, TR("Done"), KB_MAX,
                                 lsg_pl_renamed);
        }
    } else if (id == LSG_ALBUMS || id == LSG_SONGS)
        lsg_view(id == LSG_ALBUMS);
    else if (id == LSG_PL_SORT) {
        if (lsg_src_dl()) {
            lvl_choice c[LVA_CHOICES];
            lvm_card(c, lsg_view_orders(c), LVL_PICK);
        } else if (lsg_playlist() && lsg.count && !lsg.selecting)
            lsg_pl_sort_card();
    } else if (id >= LSG_PL_BY && id < LSG_PL_BY + PL_SORT_COUNT) {
        int k = id - LSG_PL_BY;
        lsg.pl_rev = k == lsg.pl_sort ? !lsg.pl_rev : 0;
        lsg.pl_sort = k;
        if (lsg_src_songs()) lsg_src_songs_sort_save();
        lsg_read();
        lvs_empty(&lsg.art);
        lvl_changed(0);
    } else if (id >= LSG_VIEW)
        lsg_view_pick(id - LSG_VIEW);
    else if (id >= LSG_ORDER)
        lsg_order(id - LSG_ORDER, &lsg.by, &lsg.byrev);
    else if (id >= 0 && id < 4 && songs_sort_pick(id, lsg.sort, &lsg.rev)) {
        lsg_read();
        lvs_empty(&lsg.art);
        lvl_changed(0);
    }
}

/* The row sheet's Add to Playlist: this one row. */
static void lsg_add(int row) {
    int raw = lsg_row_idx(row);
    if (raw >= 0) lsg_add_rows((unsigned)raw, 1);
}

static struct {
    void *q;
    int pl_id;
    char name[128];
} lsg_undo __attribute__((section(".scratch")));

static void lsg_undo_drop(void) {
    if (lsg_undo.q) deque_destroy(lsg_undo.q);
    memset(&lsg_undo, 0, sizeof lsg_undo);
}

static void lsg_undo_run(void) {
    void *q = lsg_undo.q;
    int pl_id = lsg_undo.pl_id;
    char name[128];
    memcpy(name, lsg_undo.name, sizeof name);
    lsg_undo.q = (void *)0;
    if (!q) return;
    if (deque_size(q)) {
        void *rec = deque_at(q, 0);
        I(rec, REC_DISC) = pl_id;
        int added = addPlayList(rec);
        if (added != 1) {
            int mx = getPlayListMaxId();
            I(rec, REC_ID) = (mx < PL_STOCK_IDS ? PL_STOCK_IDS : mx) + 1;
            added = addPlayList(rec);
        }
        if (added == 1)
            plm_updated(pl_id, name);
        else
            lvh_toast(TR("Undo failed"), 2500);
    }
    deque_destroy(q);
    if (lsg.win && lsg_playlist() && lsg.l.pl_id == pl_id) lsg_refresh(1);
}

static int lsg_same_row(void *a, void *b) {
    return a == b || (a && b && I(a, REC_ID) == I(b, REC_ID) && I(a, REC_CUE_START) == I(b, REC_CUE_START) &&
                      !strcmp(cc_str(a, REC_PATH), cc_str(b, REC_PATH)));
}

static void lsg_remove(void *rec) {
    int at = -1, i;
    void *bak = so_row_deque(rec);
    if (lsg_valid()) {
        if (lsg.held >= 0 && lsg.held < lsg.m.count && lsg_same_row(lsg_rec(lsg.held), rec))
            at = lsg.held;
        else
            for (i = 0; i < lsg.m.count; ++i)
                if (lsg_same_row(lsg_rec(i), rec)) {
                    at = i;
                    break;
                }
    }
    if (songs_remove(lsg.l.pl_id, lsg.name, rec)) {
        if (at >= 0) lvl_removing(at);
        lsg_refresh(1);
        if (bak) {
            lsg_undo_drop();
            lsg_undo.q = bak, lsg_undo.pl_id = lsg.l.pl_id;
            snprintf(lsg_undo.name, sizeof lsg_undo.name, "%s", lsg.name);
            lvh_toast_undo(TR("Removed from Playlist"), lsg_undo_run, lsg_undo_drop);
            bak = (void *)0;
        }
    }
    if (bak) deque_destroy(bak);
}

static void lsg_pl_remove(void *rec) {
    const ls_pl_t *pl = ls_pl(lsg.s.src);
    if (pl) pl->remove(lsg_scope(), rec, lsg.td_pl_ver);
}

/* The sheet of the album held (a row of it was taken, the sheet has closed). */
static void lsg_album_act(int i, int act) {
    void *r = lsg_album(i);
    if (r && (act == RMA_PLAY || act == RMA_SHUFFLE)) lsg_worker_stop(); /* (Now Playing needs the worker) */
    if (r) pins_album_act(cc_str(r, REC_ALBUM), cc_album_key(r), cc_str(r, REC_PATH), act);
}

static void lsg_src_dl_alb_act(int i, int act) {
    const lib_src_t *src = lsg.s.src;
    void *r = lsg_album(i), *one = r ? so_row_deque(r) : (void *)0, *list = (void *)0;
    if (!one || !src) return;
    r = deque_at(one, 0); /* (a page that opens, or the question, may have this list read again) */
    if (act == RMA_NEXT || act == RMA_AFTER) list = src->list(src, LS_SONGS, r);
    if (lvt_srv_act(src, r, list, act)) lsg_refresh(1);
    if (list) deque_destroy(list);
    deque_destroy(one);
}

static void lsg_td_queue_act(int i, int act) {
    void *r = lsg_rec(i);
    if (!r || act != RMA_CANCEL_DL || lib_td.act(&lib_td, r, LS_ACT_CANCEL_DL) != 0) return;
    lvl_removing(i);
    lsg_refresh(1);
}

/* The window's own sheet (patch/rowmenu.c), as the album page has it over LVGL. */
static void lsg_menu(int i) {
    rowmenu_t *rm = lvt_sheet(lsg.win);
    void *r = lsg_rec(i);
    if (r && lsg_td_queue()) {
        rowmenu_row_t row[1] = {{"Cancel Download", "rm_ic_cxdl", RMA_CANCEL_DL}};
        rowmenu_open_rows(rm, i, row, 1, lsg_td_queue_act);
    } else if (r) {
        rowmenu_remove_fn rmfn = (rowmenu_remove_fn)0;
        if (lsg.s.src && I(r, REC_TYPE) != 8) return; /* (only a track has a sheet) */
        lsg.held = i;
        if (lsg_playlist() && !lsg.s.src)
            rmfn = lsg_remove;
        else if (lsg_playlist() && ls_pl_own(lsg.s.src, lsg_scope()))
            rmfn = lsg_pl_remove;
        rowmenu_set_remove(rm, rmfn);
        lsg.sheet = rowmenu_open_src(rm, i, r, lsg_add, lsg.s.src);
    } else if ((r = lsg_album(i)) != 0) {
        if (lsg_src_dl()) {
            rowmenu_row_t row[LVT_SRV_ROWS];
            rowmenu_open_rows(rm, i, row, lvt_srv_rows(lsg.s.src, r, 1, 1, row), lsg_src_dl_alb_act);
        } else
            rowmenu_open_album(rm, i, pins_has_album(cc_str(r, REC_ALBUM)), lsg_album_act);
    } else if (!lsg_addrow() && !lsg.rv)
        lsg_refresh(1);
}

static void lsg_open_item(int i) {
    void *r;
    if (lsg.adding) {
        lsg_add_row(i);
        return;
    }
    if (lsg_addrow()) {
        lsg_adding(1);
        return;
    }
    if (lsg_td_queue()) { /* (nothing to play yet) */
        lsg_menu(i);
        return;
    }
    r = lsg_album(i);
    if (r) {
        if (lsg_src_dl()) {
            int x, y, side;
            if (lvl_item_box(i, &x, &y, &side)) lvh_morph_arm(x, y, side);
            album_open_src(lsg.s.src, 0, r);
            lvh_morph_clear();
            return;
        }
        lsg_worker_stop(); /* (the album may need the worker) */
        memset((void *)CLASSINFO, 0, CLASSINFO_SIZE); /* as loadAlbumList leaves it */
        if (lsg_sorts()) na_note_albums(lsg.valb, lsg.v.order, (unsigned)lsg.m.count, 0, (void *)0);
        if (!lvs_album(lsg.win, CLASS_ALBUMS, r, i)) {
            int at = cc_find_album(cc_str(r, REC_ALBUM));
            if (at >= 0) cc_open_album((void *)0, 0, at);
        }
        na_note_drop();
    } else
        lsg_play(i, SO_KEEP);
}

static void lsg_search(void) {
    lsg_worker_stop();
    lsg.dirty = 1; /* (its queries replace the stock list) */
    if (lsg.s.src)
        search_open_src_in(lsg.s.src, SEARCH_SONGS);
    else if (search_open_in(SEARCH_SONGS) < 0)
        navigator_to_with_context("search_page", (const void *)0);
}

/* Back from find mode leaves find; from an artist's songs closes Cover Flow's page of it too. */
static void lsg_back(void) {
    void *cfw;
    if (lsg.finding) {
        lsg_find_leave();
        return;
    }
    cfw = coverflow_artist_page();
    if (!cfw && lvl_morph_close()) return;
    lvh_back();
    if (cfw && window_manager_get_top_window(window_manager()) == cfw) navigator_back();
}

static void lsg_act(int what, int arg) {
    switch (what) {
    case LVL_PLAYER:
        lsg_worker_stop();
        lvs_player(lsg.win, lsg_playing());
        break;
    case LVL_MORE:
        lsg_card();
        break;
    case LSG_NAV_SELECT:
        if (lsg.count) lsg_select(1);
        break;
    case LVL_MARK:
        if (lsg_addrow())
            lsg_adding(1);
        else if (lsg.selecting && m1_sel_toggle(&lsg.sel, arg))
            lsg_marked();
        break;
    case LVL_SELALL:
        if (lsg.selecting) m1_sel_toggle_all(&lsg.sel), lsg_marked();
        break;
    case LVL_SELEND:
        if (lsg.adding)
            lsg_adding(0);
        else if (lsg.selecting)
            lsg_select(0);
        break;
    case LVL_BAR:
        if (lsg.selecting) lsg_bar(arg);
        break;
    case LVL_DROP:
        if (lsg.editing) lsg_drop();
        break;
    case LVL_HEAD:
        if (lsg.editing) lsg_head_tap(arg);
        break;
    case LSG_NAV_SEARCH:
        lsg_search();
        break;
    case LSG_NAV_BACK:
        lsg_back();
        break;
    case LSG_CLEAR_DL:
        lsg.s.src->act(lsg.s.src, (void *)0, LS_ACT_CANCEL_ALL_DL);
        lsg_refresh(1);
        break;
    case LVL_OPEN:
        lsg_open_item(arg);
        break;
    case LVL_HOLD:
    case LVL_DOTS:
        if (!lsg.adding && !lsg.selecting) lsg_menu(arg);
        break;
    case LVL_PICK:
        lsg_pick(arg);
        break;
    case LVL_SWIPE_RIGHT:
    case LVL_SWIPE_LEFT:
        lsg_swiped(arg, what == LVL_SWIPE_LEFT);
        break;
    case LSG_DL_PAGE:
        if (lsg_sb_dl()) {
            if (lsg.rv) lsg.rv = 0, lsg_refresh(0);
        } else
            songs_open_src(&lib_td, LS_DOWNLOADING, TR("Downloading"));
        break;
    case LVL_PILL:
        if (!lsg.count) break;
        if (arg == 0)
            lsg_play(0, SO_IN_ORDER);
        else if (lsg_lib()) {
            lsg_worker_stop();
            shuffle_play(0);
            if (!lsg_valid()) {
                void *cur = *(void **)PDEQ_SHOWLIST;
                if (!lsg_flipped() && !lsg.l.own && cur && deque_size(cur) == lsg.count)
                    lsg.list = cur, lsg.first = lsg.count ? deque_at(cur, 0) : (void *)0, lsg.art.list = cur;
                else if (!lsg_read())
                    lvs_empty(&lsg.art);
            }
        } else
            lsg_play(-1, SO_SHUFFLE);
        break;
    case LVD_CLOSED:
        lvt_drop();
        break;
    case LVK_CHANGE:
        if (lsg.finding) {
            snprintf(lsg.fq, sizeof lsg.fq, "%s", lvkb_text());
            lsg_find_match();
            lvs_empty(&lsg.art);
            lvl_changed(0);
        }
        break;
    case LVK_GO:
        if (lsg.finding) lvkb_show(0);
        break;
    case LVK_HIDE:
        break;
    default:
        lvt_act(what, arg);
        break;
    }
}

/* Playlist total duration: check /mnt/mmc/.m1plus/durations in batches, measure missing tracks via CC_DURATIONS. */
static void lsg_dur_flush_foot(void) {
    int from = -1, to = -1;
    lsg_set_foot();
    lvl_drag(&from, &to);
    if (from >= 0)
        lsg.dur_redraw = 1;
    else
        lvl_redraw();
}

static void lsg_dur_recheck(void) {
    if (!lsg_playlist() || lsg.s.src || lsg.adding || !lsg.count) return;
    if (lsg.dur_state == LSG_DUR_MEASURE && lsg.dur_epoch == dur_epoch()) {
        if (cc_build_done() < cc_build_total()) {
            lsg.dur_tried = 0; /* finish measuring first; the following scan re-verifies every file */
            return;
        }
        lsg_dur_measured();
        cc_build_stop();
    } else if (lsg_dur_owns())
        lsg_dur_harvest_stop();
    lsg.dur_tried = lsg.dur_more = 0;
    lsg.dur_scan = lsg.dur_acc = lsg.dur_miss = lsg.dur_prev_miss = 0;
    lsg.dur_state = LSG_DUR_SCAN, lsg.dur_epoch = dur_epoch();
    lsg_sync_nobuild();
}

static int lsg_dur_work(void) {
    unsigned end, size;
    int first, last, from, to, v, had, changed;
    if (!lsg_playlist() || lsg.s.src || lsg.adding || lsg.finding || !lsg.count || !lsg_valid()) return 0;
    if (lsg.dur_redraw) {
        lvl_drag(&from, &to);
        if (from >= 0) return 0;
        lsg.dur_redraw = 0;
        lvl_redraw();
        return 1;
    }
    if (lsg.dur_state == LSG_DUR_MEASURE) {
        if (cc_build_done() < cc_build_total()) return 0;
        lsg_dur_harvest_stop();
        lsg.dur_state = LSG_DUR_SCAN, lsg.dur_scan = lsg.dur_acc = lsg.dur_miss = 0;
        lsg_sync_nobuild();
        return 1;
    }
    if (lsg.dur_state == LSG_DUR_QUEUE) {
        if (lvl_window(&first, &last)) return 0;
        end = lsg.dur_scan + LSG_DUR_BATCH;
        if (end > lsg.count) end = lsg.count;
        for (; lsg.dur_scan < end; ++lsg.dur_scan) {
            void *r = lsg_raw_rec((int)lsg.dur_scan);
            const char *path = cc_str(r, REC_PATH);
            v = dur_song(r, &size);
            if (!v) {
                cc_build_stop();
                had = lsg.dur_total != 0;
                lsg.dur_total = 0, lsg.dur_state = LSG_DUR_DONE;
                lsg_sync_nobuild();
                if (had) lsg_dur_flush_foot();
                return had;
            }
            if (v < 0 && cc_build_add_dur(path, dur_key(path), size) < 0) {
                lsg.dur_more = 1; /* batch full (CC_MAX_LEN_JOBS): measure this round, then scan again */
                break;
            }
        }
        if (!lsg.dur_more && lsg.dur_scan < lsg.count) return 1;
        if (cc_build_start())
            lsg.dur_state = LSG_DUR_MEASURE;
        else
            cc_build_stop(), lsg.dur_state = LSG_DUR_DONE, lsg_sync_nobuild();
        return 1;
    }
    if (lsg.dur_state != LSG_DUR_SCAN) return 0;
    if (lvl_window(&first, &last)) return 0;
    if (!m1_card_mounted()) {
        if (lsg.lheld) dur_release(), lsg.lheld = 0; /* card out: re-read table when a card returns */
        had = lsg.dur_total != 0;
        lsg.dur_total = 0, lsg.dur_state = LSG_DUR_DONE;
        if (had) lsg_dur_flush_foot();
        return had;
    }
    if (!lsg.lheld) dur_acquire(), lsg.lheld = 1;
    end = lsg.dur_scan + LSG_DUR_BATCH;
    if (end > lsg.count) end = lsg.count;
    for (; lsg.dur_scan < end; ++lsg.dur_scan) {
        v = dur_song(lsg_raw_rec((int)lsg.dur_scan), &size);
        if (!v) {
            had = lsg.dur_total != 0;
            lsg.dur_total = 0, lsg.dur_state = LSG_DUR_DONE;
            if (had) lsg_dur_flush_foot();
            return had;
        }
        if (v < 0)
            ++lsg.dur_miss;
        else
            lsg.dur_acc += (unsigned)v;
    }
    if (lsg.dur_scan < lsg.count) return 1;
    if (!lsg.dur_miss) {
        changed = lsg.dur_total != lsg.dur_acc;
        lsg.dur_total = lsg.dur_acc, lsg.dur_state = LSG_DUR_DONE;
        if (changed) lsg_dur_flush_foot();
        return changed;
    }
    if (lsg.dur_total) lsg.dur_total = 0, lsg_dur_flush_foot();
    if (lsg.dur_tried && !(lsg.dur_more && lsg.dur_miss < lsg.dur_prev_miss)) {
        lsg.dur_state = LSG_DUR_DONE;
        return 0;
    }
    if (!lvs_built(&lsg.art)) return 0;
    if (!cc_build_open(lsg.dur_miss, CC_DURATIONS)) return 0;
    lsg.dur_tried = 1, lsg.dur_more = 0, lsg.dur_prev_miss = lsg.dur_miss;
    lsg.dur_scan = 0, lsg.dur_state = LSG_DUR_QUEUE;
    lsg_sync_nobuild();
    return 1;
}

/* The page. */
/* In front again, nothing over the list: read again when it may have changed. */
static void lsg_again(void) {
    int sort = lsg_lib() ? *(int *)SORT_FLAG : lsg.sort;
    if (lsg.s.src) {
        lsrc_front(&lsg.s, lsg.m.side ? &lsg.art : (lvs_t *)0);
        lvl_redraw();
    } else if (lsg.dirty || lsg.renamed || lsg_list_moved() || lsg_st_moved() || sort != lsg.sort ||
               (lsg.rv ? !lsg.m.count || lsg_moved() /* (none: it may have been the memory) */
                       : lsg.count && !lsg_valid())) {
        lsg.dirty = 0;
        lsg_refresh(1);
        lsg_dur_recheck();
    } else {
        lsg_dur_recheck();
        lsg_head();
        lvl_redraw(); /* (a star, the Cover page's choice) */
    }
}

static void lsg_front(void) {
    if (lsg.find_woke) {
        lsg.find_woke = 0;
        if (lsg.finding) {
            lvkb_set_text(lsg.find_saved_kb);
            lvl_redraw();
        }
    }
    fs_check(); /* (reload myfav only if database.db or fs_dirty moved it) */
    if (lsg.picker) { /* the picker put its own title and class there */
        lsg.picker = 0;
        *(int *)G_CLASS_TYPE = lsg.l.cls;
        memcpy((void *)NAV_TITLE, lsg.title_save, sizeof lsg.title_save);
        lsg.dirty = 1;
        if (lsg.selecting) { /* Add ends the mode */
            if (lsg.only) {
                lvh_back();
                return;
            }
            lsg.selecting = lsg.editing = 0;
        }
    }
    if (lvs_layers_front()) {
        lsg.stale = 1;
        return;
    }
    lsg_again();
}

static int lsg_work(void) {
    int did;
    if (lvs_layers(&did)) {
        lsg.stale = 1;
        return did;
    }
    if (lsg.pic) {
        if (lsg_relight()) lvl_redraw();
        lvh_bar(lvl_bar());
    }
    if (lsg.stale) {
        lsg.stale = 0;
        fs_check();
        lsg_again();
        return 1;
    }
    if (lsg.s.src) {
        int poll;
        if (lsrc_confirm(&lsg.s)) return 1;
        poll = lsrc_poll(&lsg.s);
        if (poll == LSRC_READ) {
            lsg_refresh(1);
            return 1;
        }
        if (poll == LSRC_PAINT) lvl_redraw();
        if (ls_cover_due(&lsg.s.covers)) {
            lvs_retry_pending(&lsg.art);
            if (lsg_playlist() && lsg_head()) lvl_redraw();
        }
    }
    if (!lsg.rv && lsg.count && !lsg_valid()) { /* another query replaced the stock list */
        lsg_refresh(1);
        return 1;
    }
    if (lsg.sheet && !lvt_menu()) { /* the sheet has closed: a star may have changed */
        lsg.sheet = 0;
        if (lsg.l.cls == CLASS_FAV) {
            void *hr = lsg_rec(lsg.held);
            fs_check();
            if (lsg_list_moved()) {
                if (hr && !fs_has_rec(hr)) lvl_removing(lsg.held);
                lsg_refresh(1);
            } else
                lvl_redraw();
        } else
            lvl_redraw();
    }
    if (lsg.hpend) {
        lsg_head_work();
        return 1;
    }
    if (!lsg.rv && !lsg.adding && !lsg.selecting && (int)(time_now_ms() - lsg.play_next) >= 0) {
        int p = lsg_playing();
        lsg.play_next = time_now_ms() + 500;
        if (p != lsg.play_row) {
            lsg.play_row = p;
            lvl_redraw();
        }
    }
    did = lvs_work(&lsg.art);
    return did | lsg_dur_work();
}

static lvh_park_mode lsg_park(void) {
    return lsg.finding || lsg.adding || lsg.selecting ? LVH_PARK_INTERNAL : LVH_PARK_READY;
}

static void lsg_suspend(void) {
    rowmenu_close(lvt_sheet(lsg.win));
    lsg_worker_stop();
    if (lsg.lheld) dur_release(), lsg.lheld = 0;
    lsg.off = lvl_off();
    if (lsg.finding) {
        snprintf(lsg.find_saved_kb, sizeof lsg.find_saved_kb, "%s", lvkb_text());
        snprintf(lsg.fq, sizeof lsg.fq, "%s", lsg.find_saved_kb);
        lsg.find_was_shown = lvkb_shown();
    }
}

static void lsg_wake(void) {
    if (!lsg.rv && !lsg.s.src && !lvt_on() && lsg.count && !lsg_valid() && !lsg_read()) lvs_empty(&lsg.art);
    lsg_relight();
    if (lsg.finding) {
        lsg.find_woke = 1;
        lvkb_sync_layer(&lsg.kb);
        lsg.kb.start_hidden = !lsg.find_was_shown;
    }
    lvl_give(&lsg.m, lsg.off);
}

static int lsg_log(char *line, unsigned size, int part) {
    if (part == 1) return lvp_log(line, size);
    if (part) return lvu_gestures(line, size, part - 2);
    return lvs_log(&lsg.art, line, size);
}

static void lsg_end(void) {
    lsg_undo_drop();
    lsg_find_close();
    if (lsg_dur_owns()) lsg_dur_harvest_stop();
    if (lsg.lheld) dur_release();
    lvs_free(&lsg.art);
    m1_sel_free(&lsg.sel);
    free(lsg.have);
    if (lsg.row) deque_destroy(lsg.row);
    lvt_end(lsg.win);
    grid_free(&lsg.hg);
    free(lsg.pic);
    free(lsg.htmp);
    lsg_free_albums();
    free(lsg.bits);
    lsrc_end(&lsg.s);
    lsg_free_hlist();
    if (lsg.own) deque_destroy(lsg.own);
    if (lsg.scope) deque_destroy(lsg.scope);
    if (lsg.albums) deque_destroy(lsg.albums);
    memset(&lsg, 0, sizeof lsg);
}

static void lsg_nav(void) {
    static const lvu_nav back = {7, 44, LVU_BACK, "ah_nav_back", "ah_nav_back_down"},
                         player = {260, 60, LVL_PLAYER, "ah_nav_play", "ah_nav_play_down"},
                         disc = {260, 60, LVL_PLAYER, "ah_nav_np", "ah_nav_np_down"};
    lvu_nav *n = lsg.nav;
    *n = back;
    if (lsg.finding || lsg_artist()) n->ask = LSG_NAV_BACK;
    ++n;
    if (lsg.finding) {
        *n++ = disc;
        lsg.m.title_end = player.x;
        lsg.m.nav = lsg.nav, lsg.m.nnav = (int)(n - lsg.nav);
        return;
    }
    if (lsg.s.src) { /* [Search | Now Playing], [Search | ... | Now Playing], [... | Now Playing], or Now Playing */
        int src_tr = lsg_src_songs(), src_dl = lsg_src_dl() && (lsg.m.count || lsg.rv);
        int own_pl = lsg_playlist() && ls_pl_own(lsg.s.src, lsg_scope());
        int search = !src_tr && lsg_searches();
        int more = src_tr || src_dl || (!search && lsg_playlist() && (lsg.count || own_pl || lsg_can_fav_playlist()));
        if (search && more) {
            *n++ = (lvu_nav){NAV_CF_X, NAV_VIEW_W, LSG_NAV_SEARCH, "pod_nav_search", "pod_nav_search_down"};
            *n++ = (lvu_nav){NAV_VIEW_X, NAV_VIEW_W, LVL_MORE, "pod_nav_moremid", "pod_nav_moremid_down"};
            *n++ = player;
            lsg.m.title_end = NAV_CF_X;
        } else {
            if (search)
                *n++ = (lvu_nav){NAV_VIEW_X, NAV_VIEW_W, LSG_NAV_SEARCH, "pod_nav_search", "pod_nav_search_down"};
            if (more) *n++ = (lvu_nav){NAV_VIEW_X, NAV_VIEW_W, LVL_MORE, "pod_nav_more", "pod_nav_more_down"};
            *n++ = search || more ? player : disc;
            lsg.m.title_end = search || more ? NAV_VIEW_X : player.x;
        }
    } else { /* Search is folded into "..." on Songs; smart lists (Favorites, Recently Played/Added, Most Played) use pull-down. */
        int left = lsg_artist();
        if (left) /* Cover Flow's artist page is the list's other view: the button leaves the list alone */
            *n++ = (lvu_nav){NAV_CF_X, NAV_CF_W, LVU_BACK, "pod_nav_coverflow", "pod_nav_coverflow_down"};
        if (!lsg_direct())
            *n++ = (lvu_nav){NAV_VIEW_X, NAV_VIEW_W, LVL_MORE, left ? "pod_nav_moremid" : "pod_nav_more",
                             left ? "pod_nav_moremid_down" : "pod_nav_more_down"};
        else
            *n++ = (lvu_nav){NAV_VIEW_X, NAV_VIEW_W, LSG_NAV_SELECT, left ? "pod_nav_select" : "pod_nav_selectl",
                             left ? "pod_nav_select_down" : "pod_nav_selectl_down"};
        *n++ = player;
        lsg.m.title_end = left ? NAV_CF_X : NAV_VIEW_X;
    }
    lsg.m.nav = lsg.nav, lsg.m.nnav = (int)(n - lsg.nav);
}

static int lsg_begin(void *win) {
    const songs_list_t *l = lsg_want;
    int i;
    memset(&lsg, 0, sizeof lsg);
    lsg.win = lsg.art.win = win, lsg.art.file = lsg_file;
    lsg.l = *l, lsg.key = lsg_want_key;
    snprintf(lsg.name, sizeof lsg.name, "%s", l->name);
    memcpy(lsg.ci, l->ci, CLASSINFO_SIZE); /* (before the albums' query) */
    lsg.l.name = lsg.name, lsg.l.ci = lsg.ci;
    lsg.s.src = lsg_want_src, lsg.s.which = lsg_want_which;
    if (l->album) {
        if (!(lsg.row = so_row_deque(l->album))) return -1;
        lsg.l.album = deque_at(lsg.row, 0);
    }
    fs_check();
    if (!lsg.s.src)
        lsg_library();
    else if (lsg_want_scope && !(lsg.scope = so_row_deque(lsg_want_scope)))
        return -1;
    if (lsg_lib()) lsg.rev = set_read(SONGS_SORT_FILE, '0') == 'a';
    if (lsg_src_songs()) lsg_src_songs_sort_read();
    if (lsg_view_file()) lsg_view_read();
    lsg.l.own = lsg_sorts();
    *(int *)G_CLASS_TYPE = l->cls;
    for (i = 0; i < SG_RAIL_ITEMS + 7; ++i) lsg_every[i] = (unsigned char)i;
    lsg.m.heading = lsg_heading, lsg.m.rail_text = lsg_rail_text;
    lsg.m.cover = lsg_cover, lsg.m.item = lsg_item;
    lsg.m.title = lsg_lib() ? TR("Songs") : lsg.key ? TR(lsg.key) : lsg.name;
    lsg.m.mark = lsg_mark;
    lsg.m.foot = lsg.foot;
    if (lsg_playlist()) { /* (without the memory the page has the large title) */
        lsg.pic = calloc(PH_COVER * PH_COVER, 4);
        lsg.htmp = calloc((PH_COVER / 2) * (PH_COVER / 2), 4);
        if (lsg.pic && grid_init(&lsg.hg, win, 1, PH_COVER, PH_COVER_R)) {
            lsg.m.head = LVL_COVER, lsg.m.pic = lsg.pic;
            if (lsg.s.src)
                lsg.hg.url = lsg.s.src == &lib_td ? tds_cover_url
                                                  : sbs_cover_url; /* (a server's mosaic keys are its cover files') */
        } else
            free(lsg.pic), lsg.pic = (unsigned *)0;
    }
    lsg_nav();
    az_prefs(&lsg.az);
    az_prefs(&lsg.v.az);
    lsg.selecting = lsg.only = l->album != 0;
    if (lsg.s.src == &lib_td && lsg.scope) tds_on_open(lsg.s.which, lsg_scope());
    lsg_read();
    if (!lsg.art.tex) return -1;
    lsg.art.next = time_now_ms() + 50;
    lsg.play_row = -2;
    lsg.m.folded = lsg.m.head == LVL_TITLE && lsg.s.src != (const lib_src_t *)0;
    lvl_give(&lsg.m, lsg.m.folded ? SG_TITLE_H : 0);
    return 0;
}

static int lsg_open(const songs_list_t *l, const char *key) {
    static const lvh_page page = {
        .name = "LVGL Songs",
        .view = &lvl_view,
        .begin = lsg_begin,
        .act = lsg_act,
        .work = lsg_work,
        .front = lsg_front,
        .leave = lvs_leave,
        .log = lsg_log,
        .end = lsg_end,
        .menu = lsrc_menu,
        .dark = lvp_dark,
        .park = lsg_park,
        .suspend = lsg_suspend,
        .wake = lsg_wake,
        .data = &lsg,
        .size = sizeof lsg,
        .player = 1,
    };
    static unsigned char ci[CLASSINFO_SIZE] __attribute__((section(".scratch")));
    int r;
    memcpy(ci, (void *)CLASSINFO, sizeof ci);
    lsg_want = l, lsg_want_key = key;
    r = lvh_open(&page);
    if (r) memcpy((void *)CLASSINFO, ci, sizeof ci); /* (the stock page reads the record there) */
    return r;
}

int lvsongs_open(const songs_list_t *l, const char *key) {
    lsg_want_src = (const lib_src_t *)0, lsg_want_scope = (void *)0, lsg_want_which = 0;
    return lsg_open(l, key);
}

int lvsongs_open_src(const lib_src_t *src, int which, void *scope, const char *title) {
    static const unsigned char ci[CLASSINFO_SIZE];
    songs_list_t l = {CLASS_ALL_SONGS, 0, 0, 0, title, ci, (void *)0, 0, 0};
    lsg_want_src = src, lsg_want_scope = scope, lsg_want_which = which;
    return lsg_open(&l, (const char *)0);
}

int lvsongs_select(const songs_list_t *l) { return lvsongs_open(l, (const char *)0); }
