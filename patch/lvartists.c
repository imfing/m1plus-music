/* The LVGL Artists page, stock side: Artists, Album Artists, Genres and Composers as one list, its photos, its card and
 * sheet and what a tap does (docs/modules/lvgl.md). patch/lvgl/lvlist.c draws it.
 *
 * The library's page of patch/artists.c again, on the same queries, order, sections, photo files and settings files.
 */
#include "offsets.inc"
#include "stock.h"
#include "i18n.h"
#include "home.h"
#include "common.h"
#include "albums.h"
#include "entries.h"
#include "covercache.h"
#include "sorttags.h"
#include "artsplit.h"
#include "genresplit.h"
#include "artistphoto.h"
#include "artists.h"
#include "azlist.h"
#include "grid.h"
#include "pins.h"
#include "rowmenu.h"
#include "search.h"
#include "songops.h"
#include "lvlists.h"
#include "lvsrc.h"
#include "tdsrc.h"

#define LVA_TILES 24 /* the circles of the rows in view and around them */

/* The card's rows, and the sheet's. */
enum { LVA_SEARCH = 1, LVA_FIND, LVA_ARTISTS, LVA_ALBUM_ARTISTS, LVA_NAME, LVA_PLAY, LVA_SHUFFLE, LVA_PIN };
#define LVA_NAV_BACK LVL_OWN

static struct {
    void *win, *rows, *held, *played; /* rows: our own list; held, played: a deque of one */
    unsigned *order, count, cls, epoch;
    int split, rev;
    int stale; /* the list is to be asked again once Now Playing over it has closed */
    int waiting; /* a photo file was missing while the Home pass was making them */
    unsigned wait_done, wait_at; /* incremental photo retries while Home pass progresses */
    az_t az; /* its sections only: no widget of it exists here */
    lvl_model m;
    lvs_t art;
    int off; /* where the list stood as another LVGL page came over this one */
    const char *empty; /* normal empty string when not filtering */
    lvs_find_t sf; /* in-collection local search (TIDAL Collection -> Artists) */
    lsrc_t s; /* a server's artists: rows is our own copy */
    void *scope; /* optional scoped artist list (e.g. TIDAL Similar Artists) */
    char title[128];
    unsigned db[LIB_DB_SIG]; /* database signature at last local read */
    int db_ok, sort_tags, artist_type;
    unsigned split_mask;
} lva __attribute__((section(".scratch")));

static unsigned lva_want __attribute__((section(".scratch"))); /* the class the page to be opened lists */
static const lib_src_t *lva_want_src __attribute__((section(".scratch")));
static void *lva_want_scope __attribute__((section(".scratch")));
static const char *lva_want_title __attribute__((section(".scratch")));

static int lva_td_col(void) { return lva.s.src == &lib_td && !lva.scope && lva.cls == CLASS_ARTISTS; }

static void *lva_rec(int item) {
    int i = lvs_find_idx(&lva.sf, item);
    if (i < 0) return (void *)0;
    return deque_at(lva.rows, lva.order ? lva.order[i] : (unsigned)i);
}

static void lva_heading(int s, char out[LVL_HDR_MAX]) { out[0] = (char)lva.az.sec_letter[s], out[1] = 0; }

static void lva_rail_text(int i, char out[8]) { out[0] = (char)lva.az.sec_letter[i], out[1] = 0; }

static void lva_item(int item, lvl_item *out) { out->title = cc_str(lva_rec(item), REC_TITLE); }

static const unsigned *lva_cover(int item, int *state) { return lvs_cover(&lva.art, item, state); }

/* An artist's circle, from its own photo file or the lead artist's; 0: the placeholder stays. */
static int lva_photo(int item, unsigned *px) {
    void *r = lva_rec(item);
    char url[80];
    int st;
    if (lva.s.src) return lsrc_tile(&lva.s, &lva.art, r, 0, px);
    if (I(r, REC_ID) == -1) return 0;
    st = ap_lookup(cc_str(r, REC_TITLE), AP_LIST, url);
    if (st == AP_UNKNOWN && cc_build_active()) lva.waiting = 1;
    return (st == AP_PHOTO || st == AP_LEAD) && cc_decode(lva.win, url, 1, AP_ROW_D, 2, px);
}

/* The circles' placeholder is the artists' own, in the tile past the last one. */
static void lva_placeholder(unsigned *dst) {
    void *b = ap_placeholder(lva.win, AP_ROW_D);
    const unsigned *px = b ? (const unsigned *)bitmap_lock_buffer_for_read(b) : (const unsigned *)0;
    if (px) {
        memcpy(dst, px, AP_ROW_D * AP_ROW_D * 4);
        bitmap_unlock_buffer(b);
    }
    if (b) bitmap_destroy(b);
}

static int lva_album_artists(void) { return !lva.s.src && *(volatile int *)ARTIST_TYPE == 1; }

static void lva_title(void) {
    if (lva.title[0]) {
        lva.m.title = lva.title;
        return;
    }
    lva.m.title = TR(lva.cls == CLASS_GENRES      ? "Genres"
                     : lva.cls == CLASS_COMPOSERS ? "Composers"
                     : lva_album_artists()        ? "Album Artists"
                                                  : "Artists");
}

static void *lva_src_list(void) {
    void *list, *scope = lva.scope ? deque_at(lva.scope, 0) : (void *)0;
    int st = LS_ST_READY;
    lsrc_mark(&lva.s);
    list = lva.s.src->list(lva.s.src, LS_ARTISTS, scope);
    if (!list && lva.s.src->state) st = lva.s.src->state(lva.s.src, LS_ARTISTS, scope);
    lva.m.spin = st == LS_ST_LOADING;
    lva.empty = lva.m.empty = TR(ls_empty_key(st, "No artists"));
    return list;
}

static unsigned lva_split_mask(void) {
    return lva.cls == CLASS_GENRES ? gs_mask() : lva.cls == CLASS_ARTISTS ? as_mask() : 0u;
}

static void lva_commit_db(const unsigned db[LIB_DB_SIG], int ok, int tags, int atype, unsigned smask) {
    if (ok) memcpy(lva.db, db, sizeof lva.db);
    lva.db_ok = ok;
    lva.sort_tags = tags;
    lva.artist_type = atype;
    lva.split_mask = smask;
}

static const lvu_nav lva_nav_std[3] = {{7, 44, LVU_BACK, "ah_nav_back", "ah_nav_back_down"},
                                       {NAV_VIEW_X, NAV_VIEW_W, LVL_MORE, "pod_nav_more", "pod_nav_more_down"},
                                       {260, 60, LVL_PLAYER, "ah_nav_play", "ah_nav_play_down"}};

static void lva_set_search(void) {
    int feed = lva.scope && ls_is_feed(deque_at(lva.scope, 0));
    if (lva.sf.on)
        lva.m.search = (const char *)0, lva.m.search_id = 0;
    else if (lva_td_col())
        lva.m.search = lva.count ? TR("Search") : (const char *)0, lva.m.search_id = LVA_FIND;
    else if (!feed && lva.cls == CLASS_ARTISTS && (ls_caps(lva.s.src) & LS_CAP_SEARCH))
        lva.m.search = TR("Search"), lva.m.search_id = LVA_SEARCH;
    else
        lva.m.search = (const char *)0, lva.m.search_id = 0;
}

static void lva_find_leave(void) {
    int off;
    if (!lva.sf.on) return;
    off = lva.sf.off;
    lvs_find_close(&lva.sf);
    lva.m.kb = (const lvk_cfg *)0, lva.m.can_edge_pop = 0, lva.m.head = LVL_TITLE;
    lva.m.empty = lva.empty;
    lva.m.nav = lva_nav_std, lva.m.nnav = 3, lva.m.title_end = NAV_VIEW_X;
    lva.m.count = lva.art.count = (int)lva.count;
    lva.m.nsec = lva.az.nsec;
    lva.m.nrail = lva.az.nsec >= 2 && !lva.az.norail ? lva.az.nsec : 0;
    lva_set_search();
    lvs_empty(&lva.art);
    lvl_again_slide(&lva.m, off, -1);
}

/* The list, with its order and sections. rows: a server's, read already. */
static void lva_read(void *rows) {
    static unsigned char every[SG_RAIL_ITEMS + 7] __attribute__((section(".scratch"))); /* a letter is its own entry */
    unsigned db[LIB_DB_SIG];
    int i, tags = lva.cls == CLASS_ARTISTS && !lva.s.src, feed = lva.scope && ls_is_feed(deque_at(lva.scope, 0));
    int db_ok = 0, st = 0, atype = 0;
    unsigned smask = 0;
    if (!lva.s.src) {
        db_ok = lib_db_sig(db);
        st = st_setting();
        atype = *(volatile int *)ARTIST_TYPE;
        smask = lva_split_mask();
    }
    if (lva.rows) deque_destroy(lva.rows);
    free(lva.order);
    lva.rows = lva.s.src ? rows : artists_rows(lva.cls, &lva.split);
    if (!lva.s.src) lva_commit_db(db, db_ok && lva.rows != (void *)0, st, atype, smask);
    lva.count = lva.rows ? deque_size(lva.rows) : 0;
    lva.order = feed ? (unsigned *)0 : artists_order(lva.rows, lva.count, lva.cls, lva.rev, tags);
    lva.az.count = (int)lva.count, lva.az.nsec = 0;
    if (lva.count && !feed) artists_sections(&lva.az, lva.rows, lva.order, lva.count, lva.rev, tags);
    for (i = 0; i < SG_RAIL_ITEMS + 7; ++i) every[i] = (unsigned char)i;
    lva.m.start = lva.az.sec_start, lva.m.hdr = lva.az.hdr_h;
    lva.m.rail = every;
    if (lva.sf.on && !lva.count) {
        lvs_find_close(&lva.sf);
        lva.m.kb = (const lvk_cfg *)0, lva.m.can_edge_pop = 0, lva.m.head = LVL_TITLE;
        lva.m.nav = lva_nav_std, lva.m.nnav = 3, lva.m.title_end = NAV_VIEW_X;
        lva.m.empty = lva.empty;
    }
    if (lva.sf.on) {
        lvs_find_hold(&lva.sf, lva.rows, lva.count, LVS_FIND_NAME);
        lva.m.count = lva.art.count = lvs_find_match(&lva.sf, lva.rows, lva.order, lva.count, LVS_FIND_NAME);
        lva.m.empty = lva.sf.nterms ? TR("No results") : lva.empty;
        lva.m.nsec = lva.m.nrail = 0;
    } else {
        lva.m.count = lva.art.count = (int)lva.count;
        lva.m.nsec = lva.az.nsec;
        lva.m.nrail = lva.az.nsec >= 2 && !lva.az.norail ? lva.az.nsec : 0;
        lva_set_search();
    }
    lvs_empty(&lva.art);
    lva_title();
}

/* The card and the sheet. */
static void lva_card(void) {
    lvl_choice c[4] = {
        LVS_CHOICE("Search Artists", "pod_ic_vssearch", LVA_SEARCH, 0, 0),
        LVS_CHOICE("Artists", "pod_ic_vsartist", LVA_ARTISTS, 1 + !lva_album_artists(), 1),
        LVS_CHOICE("Album Artists", "pod_ic_vsalbumartist", LVA_ALBUM_ARTISTS, 1 + lva_album_artists(), 0),
        LVS_CHOICE("Name", (const char *)0, LVA_NAME, 2, 1)};
    int only = lva.cls != CLASS_ARTISTS;
    c[3].sub = lva.rev ? TR("Z–A") : TR("A–Z");
    if (only) c[3].hair = 0;
    if (lva.s.src) { /* Search and Name: no Show group */
        if (lva_td_col()) {
            if (!lva.count) {
                c[3].hair = 0;
                lvm_card(c + 3, 1, LVL_PICK);
                return;
            }
            c[0].id = LVA_FIND;
            c[1] = c[3];
            lvm_card(c, 2, LVL_PICK);
            return;
        }
        if (!(ls_caps(lva.s.src) & LS_CAP_SEARCH)) {
            c[3].hair = 0;
            lvm_card(c + 3, 1, LVL_PICK);
            return;
        }
        c[1] = c[3];
        lvm_card(c, 2, LVL_PICK);
        return;
    }
    lvm_card(c + (only ? 3 : 0), only ? 1 : 4, LVL_PICK);
}

static void lva_sheet(int item) {
    void *r = item >= 0 && item < (int)lva.count ? lva_rec(item) : (void *)0;
    lvl_choice c[3] = {LVS_CHOICE("Play", "rm_ic_pplay", LVA_PLAY, 0, 0),
                       LVS_CHOICE("Shuffle", "rm_ic_pshuffle", LVA_SHUFFLE, 0, 0),
                       LVS_CHOICE("Pin Artist", "rm_ic_pin", LVA_PIN, 0, 1)};
    if (lva.s.src || lva.cls != CLASS_ARTISTS || !r || !artists_pinnable(r)) return;
    if (pins_has_artist(cc_str(r, REC_TITLE))) c[2].label = TR("Unpin Artist"), c[2].icon = "rm_ic_unpin";
    if (lva.held) deque_destroy(lva.held);
    lva.held = so_row_deque(r);
    if (lva.held) lvm_sheet(c, 3, LVL_PICK);
}

/* As lvp_start_t: the songs of the artist the sheet was on, asked for now. */
static int lva_start(int at, int how, void (*open)(void *queue, int idx, int cls)) {
    (void)at;
    if (!lva.played || songs_play_artist_to(deque_at(lva.played, 0), CLASS_ARTISTS, how, open) < 0) {
        pod_toast(TR("Can't play"));
        return -1;
    }
    return 0;
}

static void lva_play(int how) {
    if (lva.played) deque_destroy(lva.played);
    lva.played = lva.held, lva.held = (void *)0;
    if (!lva.played) return;
    if (!lvp_play(lva.win, (void *)0, -1, lva_start, 0, how)) lva_start(0, how, pod_start_player);
}

static void lva_again(void) {
    lva_read(lva.s.src ? lva_src_list() : (void *)0);
    lvl_changed(0);
}

static void lva_pick(int id) {
    if (id == LVA_FIND) {
        lvs_find_enter(&lva.sf, &lva.m, &lva.art, lva.rows, lva.count, LVS_FIND_NAME, TR("Search Artists"),
                       LVA_NAV_BACK);
    } else if (id == LVA_SEARCH) {
        int scope = lva.cls == CLASS_ARTISTS ? SEARCH_ARTISTS : SEARCH_ALL;
        if (lva.s.src)
            search_open_src_in(lva.s.src, scope);
        else if (scope == SEARCH_ALL || search_open_in(scope) < 0)
            search_open();
    } else if (id == LVA_ARTISTS || id == LVA_ALBUM_ARTISTS) {
        if (artists_set_type(id == LVA_ALBUM_ARTISTS)) lva_again();
    } else if (id == LVA_NAME) {
        if (home_write_atomic(artists_sort_file(lva.cls), lva.rev ? "0\n" : "a\n") == 0) {
            lva.rev = !lva.rev;
            lva_again();
        }
    } else if (id == LVA_PIN) {
        if (lva.held) artists_pin_toggle(deque_at(lva.held, 0));
    } else
        lva_play(id == LVA_SHUFFLE ? SO_SHUFFLE : SO_IN_ORDER);
}

static void lva_act(int what, int arg) {
    switch (what) {
    case LVL_PLAYER:
        lvs_player(lva.win, -1);
        break;
    case LVL_MORE:
        lva_card();
        break;
    case LVL_OPEN:
        if (arg >= 0 && arg < lva.m.count) {
            int x, y, side;
            if (lva.sf.on && lvkb_shown()) lvkb_show(0);
            if (lva.m.side && lvl_item_box(arg, &x, &y, &side)) lvh_morph_arm(x, y, side);
            if (lva.s.src)
                albums_open_src(lva.s.src, lva_rec(arg));
            else
                artists_tap(lva.rows, lva.order ? lva.order[arg] : (unsigned)arg, lva.cls);
            lvh_morph_clear();
        }
        break;
    case LVL_HOLD:
        lva_sheet(arg);
        break;
    case LVL_PICK:
        lva_pick(arg);
        break;
    case LVA_NAV_BACK:
        lva_find_leave();
        break;
    case LVK_CHANGE:
        lvs_find_change(&lva.sf, &lva.m, &lva.art, lva.rows, lva.order, lva.count, LVS_FIND_NAME, lva.empty);
        break;
    case LVK_GO:
        if (lva.sf.on) lvkb_show(0);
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

/* The page. */
static void lva_front(void);

static void lva_src_work(void) {
    int poll = lsrc_poll(&lva.s);
    if (poll == LSRC_READ) {
        int spin = lva.m.spin, was_find = lva.sf.on;
        const char *empty = lva.empty;
        void *fresh = lva_src_list();
        unsigned n = fresh ? deque_size(fresh) : 0;
        if (n && n == lva.count && ls_same_list(lva.rows, n, fresh, n)) { /* (the pictures stay) */
            deque_destroy(lva.rows);
            lva.rows = fresh;
            if (lva.sf.on && lva.sf.nterms) lva.m.empty = TR("No results");
            lvs_retry(&lva.art);
        } else if (n || lva.count || spin != lva.m.spin || empty != lva.empty) {
            lva_read(fresh);
            if (was_find && !lva.sf.on)
                lvl_again_slide(&lva.m, 0, -1);
            else
                lvl_changed(1);
        } else if (fresh)
            deque_destroy(fresh);
    }
    if (poll == LSRC_PAINT) lvl_redraw();
    if (ls_cover_due(&lva.s.covers)) lvs_retry_pending(&lva.art);
}

static int lva_work(void) {
    int did, first, last;
    if (lvs_layers(&did)) return did;
    if (lva.s.src) lva_src_work();
    if (lva.stale) {
        lva.stale = 0;
        lva_front();
    }
    if (!lva.m.count || lvl_window(&first, &last)) return 0; /* nothing is decoded while the list moves */
    if (lva.waiting) { /* retry missing photos incrementally as the Home pass generates them, and once when it ends */
        int active = cc_build_active();
        unsigned now = time_now_ms(), done = active ? (unsigned)cc_build_done() : 0;
        if (!active || (done != lva.wait_done && (int)(now - lva.wait_at) >= 300)) {
            int i;
            if (!active) lva.waiting = 0;
            lva.wait_done = done, lva.wait_at = now;
            for (i = 0; i < lva.art.n; ++i)
                if (lva.art.slot[i] && lva.art.art[i] == LVL_ART_NONE) lva.art.slot[i] = 0;
        }
    }
    return lvs_work(&lva.art);
}

/* In front again: songs deleted elsewhere leave an artist with none, and an artist's page may have changed a photo. */
static void lva_front(void) {
    lvs_find_front(&lva.sf);
    if (lvs_layers_front()) {
        lva.stale = 1;
        return;
    }
    if (lva.s.src) {
        lsrc_front(&lva.s, &lva.art);
        return;
    }
    {
        unsigned db[LIB_DB_SIG];
        int ok = lib_db_sig(db), tags = st_setting(), atype = *(volatile int *)ARTIST_TYPE;
        int old_tags = lva.sort_tags;
        unsigned smask = lva_split_mask();
        int same_src =
            lva.db_ok && ok && lib_db_same(db, lva.db) && atype == lva.artist_type && smask == lva.split_mask;
        if (!same_src) {
            if (atype != lva.artist_type || smask != lva.split_mask ||
                artists_changed(lva.cls, lva.split, lva.rows, lva.count)) {
                lva.epoch = ap_epoch();
                lva_read((void *)0);
                lvl_changed(1);
                return;
            }
            lva_commit_db(db, ok && lva.rows != (void *)0, old_tags, atype, smask);
        }
        if (lva.cls == CLASS_ARTISTS && tags != old_tags) {
            lva.epoch = ap_epoch();
            lva_read((void *)0);
            lvl_changed(1);
        } else if (lva.art.side && lva.epoch != ap_epoch()) {
            lva.epoch = ap_epoch();
            lvs_empty(&lva.art);
            lvl_redraw();
        }
    }
}

static lvh_park_mode lva_park(void) { return lva.sf.on ? LVH_PARK_INTERNAL : LVH_PARK_READY; }

static void lva_suspend(void) {
    lva.off = lvl_off();
    lvs_find_suspend(&lva.sf);
}

static void lva_wake(void) {
    lvs_find_wake(&lva.sf);
    lvl_give(&lva.m, lva.off);
}

static int lva_log(char *line, unsigned size, int part) {
    if (part == 1) return lvp_log(line, size);
    if (part) return lvu_gestures(line, size, part - 2);
    return lvs_log(&lva.art, line, size);
}

static void lva_end(void) {
    lvs_find_close(&lva.sf);
    lvs_free(&lva.art);
    lvt_end(lva.win);
    lsrc_end(&lva.s);
    if (lva.rows) deque_destroy(lva.rows);
    if (lva.held) deque_destroy(lva.held);
    if (lva.played) deque_destroy(lva.played);
    if (lva.scope) deque_destroy(lva.scope);
    free(lva.order);
    memset(&lva, 0, sizeof lva);
}

static int lva_begin(void *win) {
    static const lvu_nav nav_plain[2] = {{7, 44, LVU_BACK, "ah_nav_back", "ah_nav_back_down"},
                                         {260, 60, LVL_PLAYER, "ah_nav_play", "ah_nav_play_down"}};
    int feed = 0;
    memset(&lva, 0, sizeof lva);
    lva.win = lva.art.win = win;
    lva.cls = lva_want;
    lva.s.src = lva_want_src, lva.s.which = LS_ARTISTS;
    if (lva_want_scope) lva.scope = so_row_deque(lva_want_scope);
    if (lva_want_title && lva_want_title[0]) snprintf(lva.title, sizeof lva.title, "%s", lva_want_title);
    feed = lva.scope && ls_is_feed(deque_at(lva.scope, 0));
    lva.rev = set_read(artists_sort_file(lva.cls), '0') == 'a';
    lva.epoch = ap_epoch();
    lva.m.shape = LVL_NAMES, lva.m.cols = 1, lva.m.side = lva.cls == CLASS_ARTISTS ? AP_ROW_D : 0;
    lva.m.heading = lva_heading, lva.m.rail_text = lva_rail_text;
    lva.m.cover = lva_cover, lva.m.item = lva_item;
    lva.empty = lva.m.empty = TR("Update Library first"), lva.m.foot = "";
    lva.m.tail = LVL_CHEVRON;
    lva.m.nav = feed ? nav_plain : lva_nav_std, lva.m.nnav = feed ? 2 : 3, lva.m.title_end = feed ? 260 : NAV_VIEW_X;
    az_prefs(&lva.az);
    if (lva.m.side) { /* Genres and Composers have no pictures */
        lva.art.make = lva_photo, lva.art.blank = lva_placeholder, lva.art.nobuild = 1;
        if (!lvs_alloc(&lva.art, LVA_TILES, AP_ROW_D, AP_ROW_D / 2, 1)) return -1;
    }
    lva_read(lva.s.src ? lva_src_list() : (void *)0);
    lva.m.folded = feed || lva.s.src != (const lib_src_t *)0;
    lvl_give(&lva.m, lva.m.folded ? SG_TITLE_H : 0);
    return 0;
}

static int lva_open(const lib_src_t *src, unsigned cls, void *scope, const char *title) {
    static const lvh_page page = {
        .name = "LVGL Artists",
        .view = &lvl_view,
        .begin = lva_begin,
        .act = lva_act,
        .work = lva_work,
        .front = lva_front,
        .leave = lvs_leave,
        .log = lva_log,
        .end = lva_end,
        .dark = lvp_dark,
        .park = lva_park,
        .suspend = lva_suspend,
        .wake = lva_wake,
        .data = &lva,
        .size = sizeof lva,
        .player = 1,
    };
    int r;
    lva_want = cls, lva_want_src = src, lva_want_scope = scope, lva_want_title = title;
    r = lvh_open(&page);
    lva_want_scope = (void *)0, lva_want_title = (const char *)0;
    return r;
}

int lvartists_open(int home) {
    return lva_open((const lib_src_t *)0,
                    home == HOME_GENRE      ? CLASS_GENRES
                    : home == HOME_COMPOSER ? CLASS_COMPOSERS
                                            : CLASS_ARTISTS,
                    (void *)0, (const char *)0);
}

int lvartists_open_src(const lib_src_t *src) { return lva_open(src, CLASS_ARTISTS, (void *)0, (const char *)0); }

int lvartists_open_src_in(const lib_src_t *src, void *scope, const char *title) {
    return lva_open(src, CLASS_ARTISTS, scope, title);
}
