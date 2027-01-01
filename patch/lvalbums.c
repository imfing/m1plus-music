/* The LVGL Albums page, stock side: the album list, its order and sections, the cover tiles, the cover build and what a
 * tap does (docs/modules/lvgl.md). patch/lvgl/lvlist.c draws it, patch/lvlists.c has its covers, patch/lvhost.c the
 * window, the timer and the log.
 *
 * The library's Albums page (docs/modules/lvgl.md), on the same list, order,
 * sections, cover cache and settings files. And one artist's (or composer's) albums, which albums_open_artist opens: the
 * same page scoped, with the artist's head, the Play and Shuffle pills and the All Songs row.
 */
#include "offsets.inc"
#include "stock.h"
#include "i18n.h"
#include "home.h"
#include "common.h"
#include "entries.h"
#include "covercache.h"
#include "sorttags.h"
#include "artistphoto.h"
#include "artsplit.h"
#include "favset.h"
#include "coverflow.h"
#include "azlist.h"
#include "grid.h"
#include "libsrc.h"
#include "tdsrc.h"
#include "nextalbum.h"
#include "pins.h"
#include "rowmenu.h"
#include "search.h"
#include "songops.h"
#include "lvlists.h"
#include "lvalbums.h"
#include "lvsrc.h"

/* The card's rows: a sort row's id is its CC_SORT_*. The sheet's are LVB_ROW + RMA_*. */
enum { LVB_GRID = LVA_GRID, LVB_LIST = LVA_LIST, LVB_SEARCH, LVB_FIND_COL, LVB_FIND, LVB_PIN, LVB_FAV, LVB_ROW = 16 };
#define LVB_NAV_BACK LVL_OWN
enum { LVB_LIBRARY, LVB_ARTIST }; /* the two pages there can be at once, one over the other; a feed's is the second */

struct lvb_page {
    void *win, *albums;
    lvl_model m;
    lvs_t art;
    lva_t v;
    int total; /* unfiltered count of lvb.albums */
    const char *empty; /* normal empty string when not filtering */
    lvs_find_t sf; /* in-collection local search (TIDAL Collection -> Albums) */
    int held;
    int stale; /* the list is to be read again once the album over it has closed */
    int off; /* where the list stood as another LVGL page came over this one */
    unsigned opens, open_sum, open_max; /* us: from the tap on an album to its first frame */
    /* one artist's albums only, else all 0: artist is a deque of our copy of its row, scope its list class, keys and
     * years are by the album's place in the list */
    void *artist;
    void *
        feed; /* a deque of a source's feed row (ls_is_feed) whose albums these are, in the source's order; NULL: none */
    unsigned scope, *keys, *years;
    unsigned *pic; /* the photo, AL_PHOTO_D squared */
    int circ, looked; /* there is a photo; it has been decoded, or tried */
    int rk,
        finding; /* the worker's second look for the photo: 0 not asked, 1 running, 2 over; Find Artist Photo is up */
    unsigned epoch; /* ap_epoch() when the photo was last asked about */
    char name[256];
    lsrc_t s; /* a server's albums */
    void *splay; /* the artist's songs last asked to play: the confirm reads them */
    void *songs; /* local artist's songs cached at page load: reused by Play / Shuffle without re-querying */
    unsigned db[LIB_DB_SIG]; /* database signature at last local read */
    int db_ok, sort_tags;
    unsigned split_mask;
};

/* A state each: the library's page keeps its own while an artist's is over it. begin and wake choose the front page's,
 * which its callbacks work on; end names its own. */
static struct lvb_page lvbs[2] __attribute__((section(".scratch")));
static struct lvb_page *lvbp __attribute__((section(".scratch")));
#define lvb (*lvbp)

static struct {
    void *row;
    unsigned scope;
    const lib_src_t *src;
} lvb_want __attribute__((section(".scratch"))); /* the artist the page to be opened is for */

/* A display position's place in the list. */
static int lvb_td_col(void) { return lvb.s.src == &lib_td && !lvb.artist && !lvb.feed; }

static unsigned lvb_at(int album) {
    int i = lvs_find_idx(&lvb.sf, album);
    if (i < 0) return 0;
    return lvb.v.order ? lvb.v.order[i] : (unsigned)i;
}
static int lvb_all_songs(void *r) { return lvb.artist && r && *(int *)((char *)r + REC_ID) == ID_ALL_SONGS; }
static unsigned lvb_key(int album, void *r) { return lvb.keys ? lvb.keys[lvb_at(album)] : cc_album_key(r); }

static void *lvb_row(int album) {
    int i = lvs_find_idx(&lvb.sf, album);
    return i >= 0 ? cc_row(lvb.albums, lvb.v.order, (unsigned)i) : (void *)0;
}

/* The order and the sections. */
void lva_heading(const lva_t *v, int s, char out[LVL_HDR_MAX]) {
    int c = v->az.sec_letter[s], y = v->az.sec_year[s];
    if (!v->az.years && !v->decades)
        out[0] = (char)c, out[1] = 0;
    else if (y)
        snprintf(out, LVL_HDR_MAX, v->decades ? "%ds" : "%d", y);
    else
        snprintf(out, LVL_HDR_MAX, "%s", TR("Unknown"));
}

void lva_rail_text(const lva_t *v, const lvl_model *m, int i, char out[8]) {
    if (v->az.years)
        snprintf(out, 8, "%d", (int)v->az.rail_label[i]);
    else
        out[0] = (char)v->az.sec_letter[m->rail[i]], out[1] = 0;
}

static void lva_years(lva_t *v, lvl_model *m) {
    unsigned short *year = v->ykey && v->order ? calloc((unsigned)m->count, sizeof *year) : (unsigned short *)0;
    int i, n = 0;
    if (!year) return;
    for (i = 0; i < m->count; ++i) {
        unsigned y = v->ykey[v->order[i]];
        year[i] = y >= 1000 && y <= 2999 ? (unsigned short)y : 0;
    }
    if (v->list) {
        az_year_sections(&v->az, year);
        m->nrail = v->az.nrail >= 2 ? v->az.nrail : 0;
    } else if (v->az.hdr_h) { /* the grid: by decade, no rail */
        for (i = 0; i < m->count; ++i) {
            int key = az_year_key(year[i]);
            if ((i && key == v->az.sec_year[n - 1]) || n == SG_MAX_SEC) continue;
            v->az.sec_start[n] = (unsigned)i, v->az.sec_year[n++] = (unsigned short)key;
        }
        v->az.nsec = n, v->decades = 1;
    }
    free(year);
}

static void lva_letters(lva_t *v, lvl_model *m, void *albums, int src) {
    unsigned char *rank = calloc((unsigned)m->count, 1);
    int i;
    if (!rank) return;
    for (i = 0; i < m->count; ++i) {
        const char *name = cc_str(cc_row(albums, v->order, (unsigned)i), REC_ALBUM);
        int k = az_rank_of(cc_name_initial(src || !v->order ? name : st_album(name))); /* (as the order files it) */
        rank[i] = (unsigned char)(v->rev ? az_flip_rank(k) : k);
    }
    az_sections(&v->az, rank, 1);
    free(rank);
    if (v->rev) az_flip_letters(&v->az);
    m->nrail = v->az.nsec >= 2 ? v->az.nsec : 0; /* (at most 27) */
}

void lva_sections(lva_t *v, lvl_model *m, void *albums, int src, int plain) {
    static unsigned char every[SG_RAIL_ITEMS + 7] __attribute__((section(".scratch"))); /* a letter is its own entry */
    int i;
    v->az.nsec = v->az.years = v->az.nrail = 0, v->decades = 0, m->nrail = 0;
    v->az.count = m->count;
    if (m->count && !plain && v->sort == CC_SORT_YEAR)
        lva_years(v, m);
    else if (m->count && !plain && v->sort == CC_SORT_TITLE && v->list)
        lva_letters(v, m, albums, src);
    m->nsec = v->az.nsec, m->start = v->az.sec_start, m->hdr = v->az.hdr_h;
    m->rail = v->az.rail_sec;
    if (!v->az.years) {
        for (i = 0; i < SG_RAIL_ITEMS + 7; ++i) every[i] = (unsigned char)i;
        m->rail = every;
    }
    if (v->az.norail) m->nrail = 0;
}

void lva_free(lva_t *v) {
    free(v->order);
    free(v->ykey);
    v->order = v->ykey = (unsigned *)0;
}

void lva_order(lva_t *v, void *albums, int src, int plain) {
    lva_free(v);
    v->order = !albums || !deque_size(albums)      ? (unsigned *)0
               : src                               ? cc_album_order_src(albums, v->sort, v->rev)
               : v->sort == CC_SORT_YEAR && !plain ? cc_album_order_years(albums, v->rev, &v->ykey)
                                                   : cc_album_order_mode(albums, v->sort, v->rev);
}

static void lvb_heading(int s, char out[LVL_HDR_MAX]) { lva_heading(&lvb.v, s, out); }
static void lvb_rail_text(int i, char out[8]) { lva_rail_text(&lvb.v, &lvb.m, i, out); }
static void lvb_sections(void) {
    lva_sections(&lvb.v, &lvb.m, lvb.albums, lvb.s.src != (const lib_src_t *)0, lvb.artist || lvb.feed);
}

static void lvb_sort(void) {
    lva_order(&lvb.v, lvb.total && !lvb.feed ? lvb.albums : (void *)0, lvb.s.src != (const lib_src_t *)0,
              lvb.artist != (void *)0);
    lvb.art.list = lvb.albums, lvb.art.order = lvb.v.order;
    lvb.art.keys = lvb.keys;
    lvs_empty(&lvb.art);
    if (lvb.sf.on) {
        lvb.m.count = lvb.art.count =
            lvs_find_match(&lvb.sf, lvb.albums, lvb.v.order, (unsigned)lvb.total, LVS_FIND_ALBUM);
        lvb.m.empty = lvb.sf.nterms ? TR("No results") : lvb.empty;
        lvb.m.nsec = lvb.m.nrail = 0;
    } else {
        lvb.m.count = lvb.art.count = lvb.total;
        lvb_sections();
    }
}

/* The shapes: list, grid of 2, walls of 3 and 4. */
static int lvb_src_tile(int album, unsigned *px) {
    void *r = lvb_row(album);
    if (!r || lvb_all_songs(r)) return 0;
    return lsrc_tile(&lvb.s, &lvb.art, r, lvb_key(album, r), px);
}

static const char *lvb_file(int album, char url[80]) {
    void *r = lvb_row(album);
    if (!r || lvb_all_songs(r)) return (const char *)0; /* (All Songs: no cover) */
    return cc_url(url, lvb_key(album, r));
}

static const unsigned *lvb_cover(int album, int *state) { return lvs_cover(&lvb.art, album, state); }

static void lvb_item(int album, lvl_item *out) {
    static char year[8] __attribute__((section(".scratch"))); /* (the list copies it at once) */
    void *r = lvb_row(album);
    unsigned y;
    if (!r) return;
    if (lvb_all_songs(r)) {
        out->title = TR("local_allsong"), out->flags = LVL_ROW_NOHOLD;
        return;
    }
    if (lvb.s.src) out->flags = LVL_ROW_NOHOLD;
    out->title = cc_str(r, REC_ALBUM);
    if (!lvb.artist && !(lvb.feed && tds_is_releases(deque_at(lvb.feed, 0)))) {
        out->sub = cc_str(r, REC_ARTIST);
        return;
    }
    y = lvb.s.src   ? (unsigned)*(int *)((char *)r + REC_YEAR)
        : lvb.years ? lvb.years[lvb_at(album)]
                    : 0; /* an artist's album: its year, if a song of it has one */
    if (y >= 1000 && y <= 2999) {
        snprintf(year, sizeof year, "%u", y);
        out->sub = year;
    }
}

int lva_shape(const lva_t *v, lvl_model *m, lvs_t *t, int fade) {
    int two = v->cols == 2;
    m->shape = v->list ? LVL_ROWS : LVL_GRID, m->cols = v->cols;
    m->side = v->list ? LIST_ART : two ? GRID_COVER : GRID_WALL_SIDE(v->cols);
    return lvs_alloc(t,
                     v->list        ? 24
                     : two          ? 16
                     : v->cols == 3 ? 30
                                    : 48,
                     m->side,
                     v->list        ? LIST_R
                     : two          ? GRID_R
                     : v->cols == 3 ? cover_radius(m->side)
                                    : GRID_WALL_R,
                     v->list || fade);
}

static int lvb_shape(void) { return lva_shape(&lvb.v, &lvb.m, &lvb.art, lvb.circ); }

/* The artist's head: the photo, and the worker's second look for it once the covers are made (patch/albums.c albums_recheck). */
static int lvb_photo_url(char url[80]) {
    if (lvb.s.src) return lsrc_cover(&lvb.s, deque_at(lvb.artist, 0), 0, url) == 1;
    return albums_photo_url(lvb.artist, url);
}

static int lvb_has_photo(void) {
    char url[80];
    if (lvb.s.src) return lvb_photo_url(url);
    return lvb.scope == CLASS_ARTISTS && albums_photo_url(lvb.artist, url);
}

/* 1 when Play / Shuffle pills can play this scoped album view (always for stock artists; for sources, only when an
 * ID_ALL_SONGS row is present). */
static int lvb_can_play(void) {
    unsigned n;
    void *last;
    if (!lvb.m.count) return 0;
    if (!lvb.s.src) return 1;
    n = lvb.albums ? deque_size(lvb.albums) : 0;
    last = n ? deque_at(lvb.albums, n - 1) : (void *)0;
    return last && *(int *)((char *)last + REC_ID) == ID_ALL_SONGS;
}

/* The head with the photo or without, and the pills while there is something to play. */
static void lvb_head_pills(void) {
    int play = lvb_can_play();
    lvb.m.pill[0] = play ? TR("Play") : (const char *)0;
    lvb.m.pill[1] = play ? TR("Shuffle") : (const char *)0;
}

static void lvb_head(void) {
    int play = lvb_can_play();
    lvb.m.head = lvb.circ ? LVL_CIRCLE : LVL_NAME;
    lvb.m.pic = (const unsigned *)0;
    lvb.looked = 0;
    lvb.m.pill[0] = play ? TR("Play") : (const char *)0;
    lvb.m.pill[1] = play ? TR("Shuffle") : (const char *)0;
}

static void lvb_photo_load(void) {
    char url[80];
    lvb.looked = 1;
    if (!lvb.pic) lvb.pic = calloc(AL_PHOTO_D * AL_PHOTO_D, 4);
    if (lvb.pic && lvb_photo_url(url) && cc_decode(lvb.win, url, 1, AL_PHOTO_D, 2, lvb.pic)) {
        ap_circle(lvb.pic, AL_PHOTO_D);
        lvb.m.pic = lvb.pic;
    } else { /* a photo that does not decode: the head without one */
        lvb.circ = 0;
        lvb.m.head = LVL_NAME, lvb.m.pic = (const unsigned *)0;
    }
}

static void lvb_photo(void) {
    lvb_photo_load();
    if (lvb.m.pic)
        lvl_redraw();
    else
        lvl_changed(1);
}

/* The photo may have come, gone or changed. */
static void lvb_photo_again(void) {
    int want = lvb_has_photo();
    if (want == lvb.circ && (!want || ap_epoch() == lvb.epoch)) return;
    lvb.circ = want, lvb.epoch = ap_epoch();
    lvb_head();
    lvl_changed(1);
}

static void lvb_look_stop(void) {
    if (lvb.rk != 1) return;
    cc_build_stop();
    lvb.rk = 0; /* (asked again) */
}

/* One step: 1 when it did something. */
static int lvb_artist_work(void) {
    int first, last;
    if (lvb.m.count && lvl_window(&first, &last)) return 0; /* nothing is decoded while the list moves */
    if (lvb.circ && !lvb.looked) {
        lvb_photo();
        return 1;
    }
    if (lvb.rk == 1 && cc_build_done() >= cc_build_total()) {
        lvb_look_stop();
        lvb.rk = 2;
        lvb_photo_again();
        return 1;
    }
    if (!lvb.rk && lvb.scope == CLASS_ARTISTS && lvs_built(&lvb.art)) {
        lvb.epoch = ap_epoch();
        lvb.rk = albums_recheck(lvb.albums, lvb.artist) ? 1 : 2;
    }
    return 0;
}

/* The server's albums (an artist's: with All Songs last, when there are two albums). */
static void *lvb_src_list(int *n) {
    const lib_src_t *src = lvb.s.src;
    void *row = lvb.artist ? lvb.artist : lvb.feed, *scope = row ? deque_at(row, 0) : (void *)0, *list;
    int st = LS_ST_READY;
    lsrc_mark(&lvb.s);
    list = src->list(src, LS_ALBUMS, scope);
    *n = list ? (int)deque_size(list) : 0;
    if (*n && lvb.artist && *(int *)((char *)deque_at(list, (unsigned)*n - 1) + REC_ID) == ID_ALL_SONGS && *n - 1 < 2)
        --*n;
    if (!*n && src->state) st = src->state(src, LS_ALBUMS, scope);
    lvb.m.spin = st == LS_ST_LOADING;
    lvb.m.empty = TR(ls_empty_key(st, "No albums"));
    return list;
}

static void lvb_nav(void);

static void lvb_find_leave(void) {
    int off;
    if (!lvb.sf.on) return;
    off = lvb.sf.off;
    lvs_find_close(&lvb.sf);
    lvb.m.kb = (const lvk_cfg *)0, lvb.m.can_edge_pop = 0, lvb.m.head = LVL_TITLE;
    lvb.m.empty = lvb.empty;
    lvb.m.count = lvb.art.count = lvb.total;
    lvb_nav();
    lvb_sections();
    lvs_empty(&lvb.art);
    lvl_again_slide(&lvb.m, off, -1);
}

static void lvb_src_again(void) {
    int n, same, spin = lvb.m.spin;
    const char *empty = lvb.empty;
    void *fresh = lvb_src_list(&n);
    lvb.empty = lvb.m.empty;
    same = n && n == lvb.total && ls_same_list(lvb.albums, (unsigned)n, fresh, (unsigned)n);
    if (lvb.albums) deque_destroy(lvb.albums);
    lvb.albums = lvb.art.list = fresh;
    if (lvb.artist && !lvb.circ) lvb_photo_again();
    if (same || (!n && !lvb.total && spin == lvb.m.spin && empty == lvb.empty)) {
        if (lvb.sf.on && lvb.sf.nterms) lvb.m.empty = TR("No results");
        return;
    }
    lvb.total = n;
    if (lvb.sf.on && !n) {
        lvb_find_leave();
        return;
    }
    if (lvb.sf.on)
        lvs_find_hold(&lvb.sf, lvb.albums, (unsigned)n, LVS_FIND_ALBUM);
    else
        lvb_nav();
    if (lvb.artist) lvb.m.count = n, lvb_head_pills();
    lvb_sort();
    lvl_changed(1);
}

static void lvb_src_work(void) {
    int poll = lsrc_poll(&lvb.s);
    if (poll == LSRC_READ) lvb_src_again();
    if (poll == LSRC_PAINT) lvl_redraw();
    if (ls_cover_due(&lvb.s.covers)) {
        lvs_retry_pending(&lvb.art);
        if (lvb.artist && !lvb.circ) lvb_photo_again();
    }
}

static void lvb_front(void);

static int lvb_work(void) {
    int did;
    if (!lvs_free_to_park()) {
        lvs_layers(&did);
        return did;
    }
    {
        const unsigned *bp = lvb.artist ? lvl_bar_px() : (const unsigned *)0;
        if (bp)
            lvh_bar_px_gen(bp, lvl_bar_gen());
        else
            lvh_bar(lvb.artist ? lvl_bar() : 0);
    }
    if (lvb.s.src) {
        if (lsrc_confirm(&lvb.s)) return 1;
        lvb_src_work();
    }
    if (lvb.stale) { /* (read once nothing is over the list) */
        lvb.stale = 0;
        lvb_front();
    }
    if (lvb.artist && lvb_artist_work()) return 1;
    return lvs_work(&lvb.art);
}

/* What a tap does. */
static void *lvb_real(int a) { /* an album the sheet can act on: not "Unknown Album" */
    void *r = a >= 0 && a < lvb.m.count && !lvb.s.src ? lvb_row(a) : (void *)0; /* (a server's: no sheet) */
    return r && !lvb_all_songs(r) && *(int *)((char *)r + REC_ID) != -1 && *cc_str(r, REC_ALBUM) ? r : (void *)0;
}

void lva_swipe(lvl_swipe *out) {
    out->icon[0] = "rm_ic_next", out->word[0] = TR("Play Next");
    out->icon[1] = "rm_ic_add", out->word[1] = TR("Add to Playlist");
}

static int lvb_swipe(int a, lvl_swipe *out) {
    if (!lvb_real(a)) return 0;
    lva_swipe(out);
    return 1;
}

static void lvb_swiped(int a, int act) {
    void *r = lvb_real(a);
    if (r) pins_album_act(cc_str(r, REC_ALBUM), lvb_key(a, r), cc_str(r, REC_PATH), act);
}

int lva_view(lva_t *v, int list) {
    if (list && v->list) return 0;
    if (!list && !v->list) v->cols = v->cols == 2 ? 3 : v->cols == 3 ? 4 : 2; /* the ticked Grid row: the next size */
    v->list = list;
    return 1;
}

static void lvb_view(int list) {
    int cols = lvb.v.cols;
    if (!lva_view(&lvb.v, list)) return;
    if (lvb.v.cols != cols)
        home_write_atomic(ALBUMS_COLS_FILE, lvb.v.cols == 3 ? "3\n" : lvb.v.cols == 4 ? "4\n" : "2\n");
    home_write_atomic(ALBUMS_FILE, list ? "0\n" : "1\n");
    lvb_shape();
    lvb_sections();
    lvl_changed(1);
}

/* One artist's album from the list itself, as cc_open_album: the artist in the browsing record, the row in the stock
 * list. 0: not this way. */
static int lvb_album_scoped(int a) {
    unsigned cls = lvb.scope == CLASS_COMPOSERS ? CLASS_COMPOSER_ALBUMS : CLASS_ARTIST_ALBUMS;
    void *list;
    int r;
    cc_album_list(lvb.artist, lvb.scope);
    list = *(void **)PDEQ_SHOWLIST;
    if (!list || lvb_at(a) >= deque_size(list)) return 0;
    lvt_key_hint(lvb_key(a, lvb_row(a)));
    r = lvs_album(lvb.win, cls, deque_at(list, lvb_at(a)), a);
    lvt_key_hint(0);
    return r;
}

/* The album in this window, its cover out of the list; what lvt_load cannot show goes the way of the other pages. */
static void lvb_open(int a) {
    unsigned t = lvh_us();
    if (!lvb.artist) {
        memset((void *)CLASSINFO, 0, CLASSINFO_SIZE); /* as loadAlbumList leaves it: its list is the one we have */
        if (!lvs_album(lvb.win, CLASS_ALBUMS, lvb_row(a), a)) {
            cc_open_album((void *)0, 0, (int)lvb_at(a));
            return;
        }
    } else if (lvb.scope != CLASS_COMPOSERS && as_is_row(deque_at(lvb.artist, 0))) {
        as_open_album(lvb_row(a));
        return;
    } else if (!lvb_album_scoped(a)) {
        cc_open_album(lvb.artist, lvb.scope, (int)lvb_at(a));
        return;
    }
    t = lvh_us() - t;
    ++lvb.opens, lvb.open_sum += t;
    if (t > lvb.open_max) lvb.open_max = t;
}

/* The playing track's album in the list, or -1. */
static int lvb_playing(void) {
    void *t = cc_playing();
    unsigned key = t && *cc_str(t, REC_ALBUM) ? cc_album_key(t) : 0;
    int i;
    for (i = 0; key && i < lvb.m.count; ++i)
        if (cc_album_key(lvb_row(i)) == key) return i;
    return -1;
}

/* An artist's page has Find Artist Photo where the library's has Search, and Pin Artist: both for a library artist that
 * has a name (patch/albums.c albums_can_find). */
static int lvb_can_find(void) {
    return lvb.artist && !lvb.s.src && lvb.scope == CLASS_ARTISTS && albums_can_find(lvb.artist);
}

int lva_choices(lva_t *v, lvl_choice *c, int id, unsigned sorts, int hair) {
    static const char *const word[VS_SORTS] = {"Title", "Artist", "Recently Added", "Year"};
    int i, n = 0, first = 1;
    c[n++] = (lvl_choice)LVS_CHOICE("Grid", "pod_ic_vsgrid", (short)(id + LVA_GRID), 1 + !v->list, hair);
    c[n++] = (lvl_choice)LVS_CHOICE("List", "pod_ic_vslist", (short)(id + LVA_LIST), 1 + v->list, 0);
    snprintf(v->columns, sizeof v->columns, TR("%d Columns"), v->cols);
    if (!v->list) c[0].sub = v->columns;
    for (i = 0; i < VS_SORTS; ++i) {
        lvl_choice *k = &c[n];
        if (!(sorts >> i & 1)) continue;
        ++n;
        k->label = TR(word[i]), k->sub = k->icon = (const char *)0;
        k->id = (short)(id + i), k->tick = (unsigned char)(1 + (i == v->sort)), k->red = 0;
        k->hair = (unsigned char)first, first = 0;
        if (i == v->sort)
            k->sub = i < 2 ? (v->rev ? TR("Z–A") : TR("A–Z")) : (v->rev ? TR("Oldest First") : TR("Newest First"));
    }
    return n;
}

static void lvb_card(void) {
    lvl_choice c[LVA_CHOICES + 5];
    int n = 0;
    memset(c, 0, sizeof c);
    if (!lvb.artist) {
        if (lvb_td_col()) {
            if (lvb.total) c[n++] = (lvl_choice)LVS_CHOICE("Search Albums", "pod_ic_vssearch", LVB_FIND_COL, 0, 0);
        } else if (!lvb.feed && ls_caps(lvb.s.src) & LS_CAP_SEARCH)
            c[n++] = (lvl_choice)LVS_CHOICE("Search Albums", "pod_ic_vssearch", LVB_SEARCH, 0, 0);
    } else if (lvb_can_find()) {
        int pinned = pins_has_artist(cc_str(deque_at(lvb.artist, 0), REC_TITLE));
        c[n++] = (lvl_choice)LVS_CHOICE("Find Artist Photo", "pod_ic_vsphoto", LVB_FIND, 0, 0);
        c[n] = (lvl_choice)LVS_CHOICE("Pin Artist", "pod_ic_vspin", LVB_PIN, 0, 0);
        if (pinned) c[n].label = TR("Unpin Artist"), c[n].icon = "pod_ic_vsunpin";
        ++n;
    } else if (lvb.s.src) {
        if (lvb.s.src->caps & LS_CAP_FAV_ITEM) {
            ls_row_t x;
            memset(&x, 0, sizeof x);
            if (lvb.s.src->row) lvb.s.src->row(lvb.s.src, deque_at(lvb.artist, 0), &x);
            if (x.fav >= 0)
                c[n++] = (lvl_choice)LVS_CHOICE(ls_fav_word(lvb.s.src, x.fav),
                                                x.fav ? "pod_ic_vsunfav" : "pod_ic_vsfav", LVB_FAV, 0, 0);
        }
    }
    n += lva_choices(&lvb.v, c + n, 0,
                     lvb.feed     ? 0
                     : lvb.artist ? LVA_SORTS & ~(1u << CC_SORT_ARTIST)
                                  : LVA_SORTS,
                     n != 0);
    lvm_card(c, n, LVL_PICK);
}

static void lvb_sheet(int a) {
    void *r = lvb_real(a);
    int pinned = r && pins_has_album(cc_str(r, REC_ALBUM));
    lvl_choice c[RM_ALBUM_ROWS] = {
        LVS_CHOICE("Play", "rm_ic_pplay", LVB_ROW + RMA_PLAY, 0, 0),
        LVS_CHOICE("Shuffle", "rm_ic_pshuffle", LVB_ROW + RMA_SHUFFLE, 0, 0),
        LVS_CHOICE("Pin Album", "rm_ic_pin", LVB_ROW + RMA_PIN, 0, 1),
        LVS_CHOICE("Add to Playlist", "rm_ic_add", LVB_ROW + RMA_ADD, 0, 0),
        LVS_CHOICE("Play Next", "rm_ic_next", LVB_ROW + RMA_NEXT, 0, 1),
        LVS_CHOICE("Play After", "rm_ic_after", LVB_ROW + RMA_AFTER, 0, 0),
    };
    if (!r) return;
    if (pinned) c[2].label = TR("Unpin Album"), c[2].icon = "rm_ic_unpin";
    lvb.held = a;
    lvm_sheet(c, RM_ALBUM_ROWS, LVL_PICK);
}

static void lvb_sorted(int sort) {
    int rev = sort == lvb.v.sort ? !lvb.v.rev : 0; /* the ticked row reverses it */
    if (cc_sort_mode_set(sort, rev) != sort) return;
    lvs_build_stop(&lvb.art);
    lvb.v.sort = sort, lvb.v.rev = rev;
    lvb_sort();
    lvl_changed(0);
}

static void lvb_pick(int id) {
    void *r;
    if (id == LVB_FIND_COL) {
        lvs_find_enter(&lvb.sf, &lvb.m, &lvb.art, lvb.albums, (unsigned)lvb.total, LVS_FIND_ALBUM, TR("Search Albums"),
                       LVB_NAV_BACK);
    } else if (id == LVB_SEARCH) {
        if (lvb.s.src)
            search_open_src_in(lvb.s.src, SEARCH_ALBUMS);
        else if (search_open_in(SEARCH_ALBUMS) < 0)
            search_open();
    } else if (id == LVB_FIND) {
        lvb.epoch = ap_epoch(); /* (what the page shows now: in front again it looks) */
        lvb.finding = onlineart_open_artist(cc_str(deque_at(lvb.artist, 0), REC_TITLE)) == 0;
    } else if (id == LVB_PIN) {
        const char *name = cc_str(deque_at(lvb.artist, 0), REC_TITLE);
        if (pins_has_artist(name))
            pins_unpin_artist(name);
        else
            pins_pin_artist(name); /* (a full list: its toast) */
    } else if (id == LVB_FAV) {
        if (lvb.artist && lvb.s.src) {
            void *rec = deque_at(lvb.artist, 0);
            ls_row_t x;
            memset(&x, 0, sizeof x);
            if (lvb.s.src->row) lvb.s.src->row(lvb.s.src, rec, &x);
            ls_favorite(lvb.s.src, rec, x.fav > 0);
        }
    } else if (id == LVB_GRID || id == LVB_LIST)
        lvb_view(id == LVB_LIST);
    else if (id < VS_SORTS)
        lvb_sorted(id);
    else if ((r = lvb_real(lvb.held)) != 0) {
        int act = id - LVB_ROW;
        if (act == RMA_PLAY || act == RMA_SHUFFLE) { /* (Now Playing needs the worker) */
            lvs_build_stop(&lvb.art);
            lvb_look_stop();
        }
        pins_album_act(cc_str(r, REC_ALBUM), lvb_key(lvb.held, r), cc_str(r, REC_PATH), act);
    }
}

/* As lvp_start_t: the artist's songs, asked for now. */
static int lvb_start(int at, int how, void (*open)(void *queue, int idx, int cls)) {
    const struct lvb_page *a = &lvbs[LVB_ARTIST];
    (void)at;
    if (a->artist && a->s.src) { /* the All Songs record's songs */
        struct lvb_page *p = &lvbs[LVB_ARTIST];
        unsigned n = p->albums ? deque_size(p->albums) : 0;
        void *all = n ? deque_at(p->albums, n - 1) : (void *)0, *list;
        if (!all || *(int *)((char *)all + REC_ID) != ID_ALL_SONGS) return -1;
        list = p->s.src->list(p->s.src, LS_SONGS, all);
        if (!list) {
            int loading = p->s.src->state && p->s.src->state(p->s.src, LS_SONGS, all) == LS_ST_LOADING;
            pod_toast(TR(loading ? "Loading…" : "Can't play"));
            return -1;
        }
        if (p->splay) deque_destroy(p->splay);
        p->splay = list;
        return lsrc_play(&p->s, CLASS_ARTISTS, list, how == SO_SHUFFLE ? -1 : 0, how, open) ? -1 : 0;
    }
    if (a->artist && a->songs && deque_size(a->songs))
        return so_play_own(a->songs, how == SO_SHUFFLE ? -1 : 0, how, open) < 0 ? -1 : 0;
    if (!a->artist || songs_play_artist_to(deque_at(a->artist, 0), a->scope, how, open) < 0) {
        pod_toast(TR("Can't play"));
        return -1;
    }
    return 0;
}

static void lvb_pill(int i) {
    int how = i ? SO_SHUFFLE : SO_IN_ORDER;
    if (!lvb.artist || !lvb.m.count) return;
    lvs_build_stop(&lvb.art);
    lvb_look_stop();
    if (!lvp_play(lvb.win, (void *)0, -1, lvb_start, 0, how)) lvb_start(0, how, pod_start_player);
}

static void lvb_tap(int a) {
    lvs_build_stop(&lvb.art); /* (the album may need the worker) */
    lvb_look_stop();
    if (lvb.s.src) {
        void *r = lvb_row(a);
        if (lvb.sf.on && lvkb_shown()) lvkb_show(0);
        if (lvb_all_songs(r))
            songs_open_src_in(lvb.s.src, LS_SONGS, r, lvb.name);
        else {
            lvt_src_hint(lvb.s.src);
            lvt_key_hint(lvb_key(a, r));
            if (!lvs_album(lvb.win, CLASS_ALBUMS, r, a)) album_open_src(lvb.s.src, 0, r);
            lvt_src_hint((const lib_src_t *)0);
            lvt_key_hint(0);
        }
        return;
    }
    if (lvb_all_songs(lvb_row(a)) && songs_open_artist(deque_at(lvb.artist, 0), lvb.scope) != -1) return;
    na_note_albums(lvb.albums, lvb.v.order, (unsigned)lvb.m.count, lvb.scope, lvb.artist);
    lvb_open(a);
    na_note_drop();
}

static void lvb_act(int what, int arg) {
    switch (what) {
    case LVL_COVERFLOW:
        lvs_build_stop(&lvb.art); /* one worker at a time */
        lvb_look_stop();
        coverflow_reopen(lvb.artist, lvb.scope);
        break;
    case LVL_PILL:
        lvb_pill(arg);
        break;
    case LVL_PLAYER:
        lvs_build_stop(&lvb.art);
        lvb_look_stop();
        lvs_player(lvb.win, lvb_playing());
        break;
    case LVL_MORE:
        lvb_card();
        break;
    case LVL_OPEN:
        if (arg >= 0 && arg < lvb.m.count) lvb_tap(arg);
        break;
    case LVL_HOLD:
        lvb_sheet(arg);
        break;
    case LVL_PICK:
        lvb_pick(arg);
        break;
    case LVL_SWIPE_RIGHT:
    case LVL_SWIPE_LEFT:
        lvb_swiped(arg, what == LVL_SWIPE_LEFT ? RMA_ADD : RMA_NEXT);
        break;
    case LVB_NAV_BACK:
        lvb_find_leave();
        break;
    case LVK_CHANGE:
        lvs_find_change(&lvb.sf, &lvb.m, &lvb.art, lvb.albums, lvb.v.order, (unsigned)lvb.total, LVS_FIND_ALBUM,
                        lvb.empty);
        break;
    case LVK_GO:
        if (lvb.sf.on) lvkb_show(0);
        break;
    case LVK_HIDE:
        break;
    case LVD_CLOSED:
        lvt_drop();
        break;
    default:
        lvt_act(what, arg);
        break;
    }
}

/* One artist's albums with their cache keys and years, the All Songs row last: the caller's, to free.
 * Also copies the artist's song list into *songs_out so Play / Shuffle reuse it without extra DB queries. */
static int lvb_artist_list(void **albums, unsigned **keys, unsigned **years, void **songs_out) {
    void *songs;
    int n;
    *albums = (void *)0, *keys = *years = (unsigned *)0;
    if (songs_out) *songs_out = (void *)0;
    n = coverflow_artist_albums(lvb.artist, lvb.scope, 1, albums, keys);
    if (n <= 0) return 0;
    songs = songs_artist_list(deque_at(lvb.artist, 0), lvb.scope);
    if (songs) {
        *years = cc_album_years(*albums, songs);
        if (songs_out && deque_size(songs)) *songs_out = cc_copy_list(songs);
    }
    return n;
}

static int lvb_same(const unsigned *a, const unsigned *b, int n) {
    int i;
    if (!a || !b) return a == b;
    for (i = 0; i < n; ++i)
        if (a[i] != b[i]) return 0;
    return 1;
}

static void lvb_commit_db(const unsigned db[LIB_DB_SIG], int ok, int tags, unsigned smask) {
    if (ok) memcpy(lvb.db, db, sizeof lvb.db);
    lvb.db_ok = ok;
    lvb.sort_tags = tags;
    lvb.split_mask = smask;
}

/* The artist's page in front again: its list and its photo may have changed. */
static void lvb_artist_front(void) {
    void *fresh, *songs;
    unsigned *keys, *years, *order, db[LIB_DB_SIG];
    int n, rev, sort, same, kept, ok, tags;
    unsigned smask;
    sort = cc_scoped_sort(), rev = cc_sort_rev();
    ok = lib_db_sig(db), tags = st_setting(), smask = as_mask();
    if (lvb.db_ok && ok && lib_db_same(db, lvb.db) && smask == lvb.split_mask) {
        if (sort != lvb.v.sort || rev != lvb.v.rev || tags != lvb.sort_tags) {
            lvs_build_stop(&lvb.art);
            lvb.v.sort = sort, lvb.v.rev = rev, lvb.sort_tags = tags;
            lvb_sort();
            lvl_changed(0);
        }
        if (lvb.finding) {
            lvb.finding = 0;
            if (ap_epoch() != lvb.epoch) lvb_photo_again();
        }
        return;
    }
    {
        int old_tags = lvb.sort_tags;
        n = lvb_artist_list(&fresh, &keys, &years, &songs);
        lvb_commit_db(db, ok && n > 0 && fresh != (void *)0 && years != (void *)0 && songs != (void *)0, tags, smask);
        kept = sort == lvb.v.sort && rev == lvb.v.rev && tags == old_tags;
    }
    same = n == lvb.m.count && (!n || (ls_same_list(lvb.albums, (unsigned)n, fresh, (unsigned)n) &&
                                       lvb_same(lvb.keys, keys, n) && lvb_same(lvb.years, years, n)));
    if (same && kept && n) { /* (a deleted song can move an album by date with the rows the same) */
        order = cc_album_order_mode(fresh, sort, rev);
        same = lvb_same(lvb.v.order, order, n);
        free(order);
    }
    if (!same || !kept) lvs_build_stop(&lvb.art);
    if (lvb.albums) deque_destroy(lvb.albums);
    if (lvb.songs) deque_destroy(lvb.songs);
    free(lvb.keys);
    free(lvb.years);
    lvb.albums = fresh, lvb.songs = songs, lvb.keys = keys, lvb.years = years, lvb.total = lvb.m.count = n;
    lvb.art.list = fresh, lvb.art.keys = keys, lvb.art.count = n;
    if (!same || !kept) {
        lvb.v.sort = sort, lvb.v.rev = rev;
        lvb.m.pill[0] = n ? TR("Play") : (const char *)0;
        lvb.m.pill[1] = n ? TR("Shuffle") : (const char *)0;
        lvb_sort();
        lvl_changed(kept);
    }
    if (lvb.finding) { /* back from Find Artist Photo: a photo that was picked shows at once */
        lvb.finding = 0;
        if (ap_epoch() != lvb.epoch) lvb_photo_again();
    }
}

/* In front again: the list is read again (an album page can delete songs, Cover Flow's card sets the same order). */
static void lvb_front(void) {
    int rev, sort, n, same, ok, tags;
    unsigned db[LIB_DB_SIG];
    void *fresh;
    lvs_find_front(&lvb.sf);
    fs_check(); /* (reload myfav only if database.db or fs_dirty moved it) */
    if (lvs_layers_front()) {
        lvb.stale = 1;
        return;
    }
    if (lvb.s.src) {
        lsrc_front(&lvb.s, &lvb.art);
        if (lvb.artist && !lvb.circ) lvb_photo_again();
        return;
    }
    if (lvb.artist) {
        lvb_artist_front();
        return;
    }
    sort = cc_sort_both(&rev);
    ok = lib_db_sig(db), tags = st_setting();
    if (lvb.db_ok && ok && lib_db_same(db, lvb.db)) {
        if (sort == lvb.v.sort && rev == lvb.v.rev && tags == lvb.sort_tags) return;
        lvs_build_stop(&lvb.art);
        lvb.v.sort = sort, lvb.v.rev = rev, lvb.sort_tags = tags;
        lvb_sort();
        lvl_changed(0);
        return;
    }
    {
        int old_tags = lvb.sort_tags;
        fresh = cc_albums();
        if (!fresh) {
            lvb.db_ok = 0;
            return; /* a failed read keeps the page and retries on next return */
        }
        lvb_commit_db(db, ok, tags, as_mask());
        n = (int)deque_size(fresh);
        same = lvb.albums && n == lvb.m.count && ls_same_list(lvb.albums, (unsigned)n, fresh, (unsigned)n);
        if (!same) lvs_build_stop(&lvb.art);
        if (lvb.albums) deque_destroy(lvb.albums);
        lvb.albums = lvb.art.list = fresh, lvb.total = lvb.m.count = lvb.art.count = n;
        if (same && sort == lvb.v.sort && rev == lvb.v.rev && tags == old_tags) return;
        if (same) lvs_build_stop(&lvb.art);
        same = sort == lvb.v.sort && rev == lvb.v.rev && tags == old_tags;
    }
    lvb.v.sort = sort, lvb.v.rev = rev;
    lvb_sort();
    lvl_changed(same);
}

/* The page. */
static lvh_park_mode lvb_park(void) { return lvbs[LVB_LIBRARY].sf.on ? LVH_PARK_INTERNAL : LVH_PARK_READY; }

static void lvb_suspend(void) {
    lvs_build_stop(&lvb.art); /* (the page over this one may need the worker) */
    if (lvb.artist) lvb_look_stop();
    lvb.off = lvl_off();
    lvs_find_suspend(&lvb.sf);
}

static void lvb_wake(int which) {
    lvbp = &lvbs[which];
    lvs_find_wake(&lvb.sf);
    lvl_give(&lvb.m, lvb.off);
}

static void lvb_wake_library(void) { lvb_wake(LVB_LIBRARY); }
static void lvb_wake_artist(void) { lvb_wake(LVB_ARTIST); }

static int lvb_log(char *line, unsigned size, int part) {
    if (part == 1)
        return snprintf(line, size, "%u albums opened here: read in avg %u us, max %u us\n", lvb.opens,
                        lvb.opens ? lvb.open_sum / lvb.opens : 0, lvb.open_max);
    if (part == 2) return lvp_log(line, size);
    if (part) return lvu_gestures(line, size, part - 3);
    return lvs_log(&lvb.art, line, size);
}

/* Frees one page's data; the page in front, if it is the other one, stays chosen. */
static void lvb_end(int which) {
    struct lvb_page *front = lvbp;
    lvbp = &lvbs[which];
    lvb_look_stop();
    lvs_find_close(&lvb.sf);
    lvs_free(&lvb.art);
    lvt_end(lvb.win);
    lsrc_end(&lvb.s);
    if (lvb.splay) deque_destroy(lvb.splay);
    if (lvb.songs) deque_destroy(lvb.songs);
    if (lvb.albums) deque_destroy(lvb.albums);
    if (lvb.artist) deque_destroy(lvb.artist);
    if (lvb.feed) deque_destroy(lvb.feed);
    lva_free(&lvb.v);
    free(lvb.keys);
    free(lvb.years);
    free(lvb.pic);
    memset(&lvb, 0, sizeof lvb);
    if (front) lvbp = front;
}

static void lvb_end_library(void) { lvb_end(LVB_LIBRARY); }
static void lvb_end_artist(void) { lvb_end(LVB_ARTIST); }

static void lvb_nav(void) {
    static const lvu_nav nav[4] = {{7, 44, LVU_BACK, "ah_nav_back", "ah_nav_back_down"},
                                   {NAV_CF_X, NAV_CF_W, LVL_COVERFLOW, "pod_nav_coverflow", "pod_nav_coverflow_down"},
                                   {NAV_VIEW_X, NAV_VIEW_W, LVL_MORE, "pod_nav_moremid", "pod_nav_moremid_down"},
                                   {260, 60, LVL_PLAYER, "ah_nav_play", "ah_nav_play_down"}};
    static const lvu_nav src_nav[3] = {{7, 44, LVU_BACK, "ah_nav_back", "ah_nav_back_down"},
                                       {NAV_VIEW_X, NAV_VIEW_W, LVL_MORE, "pod_nav_more", "pod_nav_more_down"},
                                       {260, 60, LVL_PLAYER, "ah_nav_play", "ah_nav_play_down"}};
    if (lvb.s.src) /* no Cover Flow: the "..." takes the capsule's left end */
        lvb.m.nav = src_nav, lvb.m.nnav = 3, lvb.m.title_end = NAV_VIEW_X;
    else
        lvb.m.nav = nav, lvb.m.nnav = 4, lvb.m.title_end = NAV_CF_X;
    if (lvb_td_col())
        lvb.m.search = lvb.total ? TR("Search") : (const char *)0, lvb.m.search_id = LVB_FIND_COL;
    else if (!lvb.artist && !lvb.feed && (ls_caps(lvb.s.src) & LS_CAP_SEARCH))
        lvb.m.search = TR("Search"), lvb.m.search_id = LVB_SEARCH;
    else
        lvb.m.search = (const char *)0, lvb.m.search_id = 0;
}

/* What both pages begin with. */
static void lvb_setup(void *win, int which) {
    int c = set_read(ALBUMS_FILE, 0), k = set_read(ALBUMS_COLS_FILE, 0);
    lvbp = &lvbs[which];
    memset(&lvb, 0, sizeof lvb);
    lvb.win = lvb.art.win = win, lvb.art.file = lvb_file;
    lvb.s.src = lvb_want.src, lvb.s.which = LS_ALBUMS;
    lvb.art.nobuild = lvb.s.src != (const lib_src_t *)0;
    if (lvb.s.src) lvb.art.make = lvb_src_tile;
    fs_check();
    lvb.v.list = c == '1' ? 0 : c == '0' ? 1 : !ALBUMS_DEFAULT_GRID;
    lvb.v.cols = k == '3' ? 3 : k == '4' ? 4 : 2;
    lvb.m.heading = lvb_heading, lvb.m.rail_text = lvb_rail_text;
    lvb.m.cover = lvb_cover, lvb.m.item = lvb_item, lvb.m.swipe = lvb_swipe;
    lvb.m.foot = "";
    lvb.m.tail = LVL_CHEVRON;
    lvb_nav();
    az_prefs(&lvb.v.az);
}

/* The list's order, its pictures' shape, and the view. */
static int lvb_show(void) {
    lvb_sort();
    if (!lvb_shape()) return -1;
    lvb.art.next = time_now_ms() + 50;
    lvb.m.folded = lvb.feed != (void *)0 || (lvb.s.src != (const lib_src_t *)0 && !lvb.artist);
    lvl_give(&lvb.m, lvb.m.folded ? SG_TITLE_H : 0);
    return 0;
}

static int lvb_begin_library(void *win) {
    lvb_setup(win, LVB_LIBRARY);
    if (lvb.s.src) {
        lvb.albums = lvb_src_list(&lvb.total);
        lvb.empty = lvb.m.empty;
    } else {
        unsigned db[LIB_DB_SIG];
        int ok = lib_db_sig(db), tags = st_setting();
        unsigned smask = as_mask();
        lvb.albums = cc_albums();
        lvb.total = lvb.albums ? (int)deque_size(lvb.albums) : 0;
        lvb_commit_db(db, ok && lvb.albums != (void *)0, tags, smask);
        lvb.empty = lvb.m.empty = TR("Update Library first");
    }
    lvb.m.count = lvb.total;
    lvb.v.sort = cc_sort_both(&lvb.v.rev);
    lvb.m.title = TR("Albums");
    lvb_nav();
    return lvb_show();
}

/* The library's page over a source's feed. */
static int lvb_begin_feed(void) {
    void *row;
    if (!(lvb.feed = so_row_deque(lvb_want.row))) return -1;
    row = deque_at(lvb.feed, 0);
    if (lvb.s.src == &lib_td) tds_on_open(LS_ALBUMS, row);
    lvb.albums = lvb_src_list(&lvb.total);
    lvb.empty = lvb.m.empty;
    lvb.m.count = lvb.total;
    snprintf(lvb.name, sizeof lvb.name, "%s", cc_str(row, REC_TITLE));
    lvb.m.title = lvb.name;
    lvb_nav();
    return lvb_show();
}

static int lvb_begin_artist(void *win) {
    lvb_setup(win, LVB_ARTIST);
    if (lvb.s.src && ls_is_feed(lvb_want.row)) return lvb_begin_feed();
    lvb.artist = so_row_deque(lvb_want.row), lvb.scope = lvb_want.scope;
    if (!lvb.artist) return -1;
    if (lvb.s.src) {
        lvb.albums = lvb_src_list(&lvb.total);
        lvb.empty = lvb.m.empty;
    } else {
        unsigned db[LIB_DB_SIG];
        int ok = lib_db_sig(db), tags = st_setting();
        unsigned smask = as_mask();
        lvb.total = lvb_artist_list(&lvb.albums, &lvb.keys, &lvb.years, &lvb.songs);
        lvb_commit_db(
            db, ok && lvb.total > 0 && lvb.albums != (void *)0 && lvb.years != (void *)0 && lvb.songs != (void *)0,
            tags, smask);
        lvb.empty = lvb.m.empty = TR("No albums");
    }
    lvb.m.count = lvb.total;
    lvb.v.sort = cc_scoped_sort(), lvb.v.rev = cc_sort_rev();
    snprintf(lvb.name, sizeof lvb.name, "%s", cc_str(deque_at(lvb.artist, 0), REC_TITLE));
    lvb.m.title = lvb.name, lvb.m.wide = 1;
    lvb_nav();
    lvb.circ = lvb_has_photo(), lvb.epoch = ap_epoch();
    lvb_head();
    if (lvb.circ) lvb_photo_load();
    return lvb_show();
}

static int lvb_open_library(const lib_src_t *src) {
    static const lvh_page page = {
        .name = "LVGL Albums",
        .view = &lvl_view,
        .begin = lvb_begin_library,
        .act = lvb_act,
        .work = lvb_work,
        .front = lvb_front,
        .leave = lvs_leave,
        .log = lvb_log,
        .end = lvb_end_library,
        .menu = lsrc_menu,
        .dark = lvp_dark,
        .park = lvb_park,
        .suspend = lvb_suspend,
        .wake = lvb_wake_library,
        .data = &lvbs[LVB_LIBRARY],
        .size = sizeof lvbs[0],
        .player = 1,
    };
    lvb_want.src = src;
    return lvh_open(&page);
}

static int lvb_open_artist(const lib_src_t *src, void *artist_row, unsigned scope) {
    static const lvh_page page = {
        .name = "LVGL artist",
        .view = &lvl_view,
        .begin = lvb_begin_artist,
        .act = lvb_act,
        .work = lvb_work,
        .front = lvb_front,
        .leave = lvs_leave,
        .log = lvb_log,
        .end = lvb_end_artist,
        .menu = lsrc_menu,
        .dark = lvp_dark,
        .park = lvb_park,
        .suspend = lvb_suspend,
        .wake = lvb_wake_artist,
        .data = &lvbs[LVB_ARTIST],
        .size = sizeof lvbs[0],
        .player = 1,
    };
    int r;
    lvb_want.row = artist_row, lvb_want.scope = scope, lvb_want.src = src;
    r = lvh_open(&page);
    lvb_want.row = (void *)0;
    return r;
}

int lvalbums_open(void) { return lvb_open_library((const lib_src_t *)0); }
int lvalbums_open_src(const lib_src_t *src) { return lvb_open_library(src); }
int lvalbums_artist_open(void *artist_row, unsigned scope) {
    return lvb_open_artist((const lib_src_t *)0, artist_row, scope);
}
int lvalbums_artist_open_src(const lib_src_t *src, void *artist_row) {
    return lvb_open_artist(src, artist_row, CLASS_ARTISTS);
}
