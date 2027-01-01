/* The LVGL Playlists page, stock side: the playlists, their order, their covers and what a tap does
 * (docs/modules/lvgl.md). patch/lvgl/lvlist.c draws it, patch/lvlists.c has its covers, patch/lvhost.c the
 * window, the timer and the log. The data and the actions are patch/playlists.c's.
 */
#include "offsets.inc"
#include "stock.h"
#include "i18n.h"
#include "home.h"
#include "common.h"
#include "entries.h"
#include "covercache.h"
#include "grid.h"
#include "keyboard.h"
#include "pins.h"
#include "plcover.h"
#include "playlists.h"
#include "rowmenu.h"
#include "search.h"
#include "songops.h"
#include "lvlists.h"
#include "lvsrc.h"
#include "sbsrc.h"
#include "tdapi.h"
#include "tdsrc.h"

/* The cards' rows: a sort row's id is its order (0..3). The sheet's are LVQ_ROW + RMA_*. */
enum {
    LVQ_GRID = 4,
    LVQ_LIST,
    LVQ_NEW,
    LVQ_IMPORT,
    LVQ_EXPORT,
    LVQ_DELETE,
    LVQ_SEARCH,
    LVQ_FIND,
    LVQ_PL_REN,
    LVQ_PL_DEL,
    LVQ_ROW = 32
};
#define LVQ_ACTIONS LVL_OWN /* the navbar's list-plus button */
#define LVQ_NAV_BACK (LVL_OWN + 1)
#define LVQ_MISS 2 /* read, but an album had no cover file: read again when the page is back */

/* What is known of a playlist, by its place in the stock list. */
typedef struct {
    unsigned key[4]; /* its mosaic's albums */
    unsigned sig; /* the chosen cover its picture was made for, 0 the mosaic */
    int nk, songs;
    int scanned; /* 0 not read, 1, LVQ_MISS */
    int named; /* the chosen cover has the name on it */
} lvq_info;

static struct {
    void *win, *pls, *albums;
    unsigned *order;
    lvq_info *info;
    lvl_model m;
    lvs_t art;
    int count; /* unfiltered count of lvq.pls / lvq.info */
    const char *empty; /* normal empty string when not filtering */
    lvs_find_t sf; /* in-collection local search (TIDAL Collection -> Playlists) */
    int list, sort, rev;
    int have; /* sig is the database's state as the list was read */
    unsigned sig[PL_SIG], msig[3];
    lvq_mos mos;
    m1_sel_t sel; /* Delete Playlists, by item */
    lvs_head head;
    int selecting;
    int stale; /* the list is to be read again */
    int busy, drop; /* a stock dialog is up in the tick; the touches it left are thrown away */
    int held; /* the id of the sheet's playlist */
    int play_id;
    int off; /* where the list stood as another LVGL page came over this one */
    char sub[48], play_name[0x100], edit_id[SBA_ID], edit_name[SBA_TEXT];
    lsrc_t s; /* a server's playlists: pls is our own copy */
    void *scope; /* a deque of the row whose playlists these are, in the server's order; NULL: all */
    int retry; /* cache slots still to check in this cover poll */
} lvq __attribute__((section(".scratch")));

static const lib_src_t *lvq_want __attribute__((section(".scratch")));
static void *lvq_want_scope __attribute__((section(".scratch"))); /* the caller's row */

static int lvq_td_col(void) { return lvq.s.src == &lib_td && !lvq.scope; }

static int lvq_slot(int item) {
    int i = lvs_find_idx(&lvq.sf, item);
    if (i < 0) return 0;
    return lvq.order ? (int)lvq.order[i] : i;
}
static void *lvq_rec(int item) { return deque_at(lvq.pls, (unsigned)lvq_slot(item)); }
static int lvq_id(void *rec) { return I(rec, REC_DISC); }

/* A server's: the count and the mosaic's cover files, some perhaps still on their way. */
static void lvq_scan_src(lvq_info *in, void *rec) {
    const lib_src_t *src = lvq.s.src;
    int miss = 0;
    if (src == &lib_td) {
        in->songs = src->count ? src->count(src, LS_PLAYLISTS, rec) : 0;
        in->nk = tds_playlist_key(rec, in->key, &miss);
        in->scanned = miss ? LVQ_MISS : 1;
        if (miss) ls_cover_wait(&lvq.s.covers);
        return;
    }
    {
        void *list = src == &lib_nd ? sbs_playlist_scan(src, rec) : src->list(src, LS_PLAYLISTS, rec);
        in->songs = list ? (int)deque_size(list) : src->count ? src->count(src, LS_PLAYLISTS, rec) : 0;
        in->nk = sbs_mosaic_keys(src, list, in->key, &miss);
        if (!list && src->state && src->state(src, LS_PLAYLISTS, rec) == LS_ST_LOADING) miss = 1;
        in->scanned = miss ? LVQ_MISS : 1;
        if (miss) ls_cover_wait(&lvq.s.covers);
        if (list) deque_destroy(list);
    }
}

static void lvq_scan(int item) {
    lvq_info *in = &lvq.info[lvq_slot(item)];
    int miss;
    if (lvq.s.src) {
        lvq_scan_src(in, lvq_rec(item));
        return;
    }
    if (!lvq.albums) lvq.albums = cc_albums();
    miss = playlists_scan(lvq_id(lvq_rec(item)), lvq.albums, in->key, &in->nk, &in->songs, (void **)0);
    in->scanned = miss ? LVQ_MISS : 1;
}

/* The pictures: the chosen cover, else the mosaic, a source a tick; the first tick of a playlist reads it. */
int lvq_mos_alloc(lvq_mos *m) {
    m->mix = calloc(GRID_COVER * GRID_COVER, 4);
    m->tmp = calloc((GRID_COVER / 2) * (GRID_COVER / 2), 4);
    m->making = 0;
    return m->mix && m->tmp;
}

void lvq_mos_free(lvq_mos *m) {
    free(m->mix);
    free(m->tmp);
    m->mix = m->tmp = (unsigned *)0;
}

int lvq_picture(lvq_mos *m, void *win, void *rec, const unsigned key[4], int nk, unsigned *sig, int *named, int item,
                int side, unsigned *px) {
    const char *(*from)(char *url, unsigned key) = m->url ? m->url : cc_url;
    char url[80];
    const char *file;
    plc_t c;
    int i;
    if (m->making != item + 1) {
        m->making = m->part = m->decoded = 0;
        *sig = !m->url && plc_get(lvq_id(rec), cc_str(rec, REC_TITLE), &c) ? c.sig : 0;
        *named = *sig && (c.flags & PLC_FLAG_NAME);
        if (*sig) {
            plc_art(px, side, c.style, c.tones, c.nt, c.seed);
            lvl_redraw();
            return 1;
        }
        if (!nk) return 0;
        if (nk == 1) {
            file = from(url, key[0]);
            return file && cc_decode(win, file, 1, (unsigned)side, 1, px);
        }
        m->making = item + 1;
        for (i = 0; i < side * side; ++i) m->mix[i] = GRID_GREY;
    }
    m->decoded += grid_quad(win, from(url, key[m->part]), m->mix, side, nk, m->part, m->tmp);
    if (++m->part < nk) return -1;
    m->making = 0;
    if (!m->decoded) return 0;
    memcpy(px, m->mix, (unsigned)(side * side) * 4);
    return 1;
}

static int lvq_make(int item, unsigned *px) {
    lvq_info *in = &lvq.info[lvq_slot(item)];
    int made;
    /* A timed-out tile can ask again when loaded into the cache anew. */
    if (!in->scanned || (lvq.s.src && in->scanned == LVQ_MISS && ls_cover_idle(&lvq.s.covers))) {
        lvq_scan(item);
        lvl_redraw(); /* (its count) */
        if (in->nk || !lvq.s.src) return -1;
    }
    made = lvq_picture(&lvq.mos, lvq.win, lvq_rec(item), in->key, in->nk, &in->sig, &in->named, item, lvq.art.side, px);
    return !made && ls_cover_pending(&lvq.s.covers) && in->scanned == LVQ_MISS ? LVS_PENDING : made;
}

static const unsigned *lvq_cover(int item, int *state) { return lvs_cover(&lvq.art, item, state); }

static void lvq_item(int item, lvl_item *out) {
    const lvq_info *in = &lvq.info[lvq_slot(item)];
    void *rec = lvq_rec(item);
    out->title = cc_str(rec, REC_TITLE);
    out->named = in->named;
    if (lvq.s.src && !ls_pl_own(lvq.s.src, rec)) out->flags = LVL_ROW_NOHOLD;
    if (lvq.s.src == &lib_td && tds_is_mix_scope(rec)) {
        out->sub = cc_str(rec, REC_ARTIST);
        return;
    }
    if (!in->scanned) return;
    m1_fmt(lvq.sub, sizeof lvq.sub, TR(in->songs == 1 ? "%d track" : "%d tracks"), in->songs);
    out->sub = lvq.sub;
}

static int lvq_shape(void) {
    lvq.m.shape = lvq.list ? LVL_ROWS : LVL_GRID, lvq.m.cols = 2;
    lvq.m.side = lvq.list ? LIST_ART : GRID_COVER;
    lvq.mos.making = 0;
    return lvs_alloc(&lvq.art, lvq.list ? 24 : 16, lvq.m.side, lvq.list ? LIST_R : GRID_R, lvq.list);
}

/* The list and its order. */
static unsigned *lvq_order(int *unplayed) {
    return playlists_order(lvq.pls, (unsigned)lvq.count, lvq.sort, lvq.rev, unplayed);
}

/* Another order of the same playlists: what is known of them stays, the pictures are made again. */
static void lvq_reorder(unsigned *order) {
    free(lvq.order);
    lvq.order = order;
    lvq.mos.making = 0;
    lvs_empty(&lvq.art);
}

static int lvq_reordered(const unsigned *order) {
    int i;
    for (i = 0; i < lvq.count; ++i)
        if ((order ? (int)order[i] : i) != (lvq.order ? (int)lvq.order[i] : i)) return 1;
    return 0;
}

/* Revisit cached server tiles over idle ticks. Local artwork can also change while the list is away. */
static void lvq_recheck(void) {
    int i;
    plc_t c;
    if (lvq.s.src) {
        lvq.retry = lvq.art.n;
        return;
    }
    for (i = 0; i < lvq.m.count; ++i) {
        lvq_info *in = &lvq.info[lvq_slot(i)];
        if (in->scanned != LVQ_MISS) continue;
        in->scanned = 0;
        lvs_drop(&lvq.art, i);
    }
    for (i = 0; i < lvq.art.n; ++i) {
        int item = lvq.art.slot[i] - 1;
        void *rec;
        if (item < 0 || item >= lvq.m.count) continue;
        rec = lvq_rec(item);
        if ((plc_get(lvq_id(rec), cc_str(rec, REC_TITLE), &c) ? c.sig : 0) != lvq.info[lvq_slot(item)].sig)
            lvs_drop(&lvq.art, item);
    }
    lvq.mos.making = 0;
}

/* One server playlist per idle tick. Keep a partial picture (and its fade) until its keys change. */
static int lvq_retry(void) {
    while (lvq.retry) {
        int slot = --lvq.retry, item = lvq.art.slot[slot] - 1, i;
        lvq_info *in, old;
        if (item < 0 || item >= lvq.m.count) continue;
        in = &lvq.info[lvq_slot(item)];
        if (in->scanned != LVQ_MISS) continue;
        old = *in;
        lvq_scan_src(in, lvq_rec(item));
        if (old.songs != in->songs) lvl_redraw();
        int changed = old.nk != in->nk;
        for (i = 0; !changed && i < in->nk; ++i) changed = old.key[i] != in->key[i];
        int pending = in->scanned == LVQ_MISS && ls_cover_pending(&lvq.s.covers);
        if (changed || (lvq.art.art[slot] == LVL_ART_PENDING && !pending)) lvs_drop(&lvq.art, item);
        return 1;
    }
    return 0;
}

static void lvq_chrome(void);

/* The server's playlists again. 0: the same ones, their counts and covers too; 1: others. */
static int lvq_read_src(void) {
    const lib_src_t *src = lvq.s.src;
    void *fresh, *scope = lvq.scope ? deque_at(lvq.scope, 0) : (void *)0;
    int st = LS_ST_READY, n, i, same, unplayed;
    lsrc_mark(&lvq.s);
    fresh = src->list(src, LS_PLAYLISTS, scope);
    n = fresh ? (int)deque_size(fresh) : 0;
    if (n > PL_MAX) n = PL_MAX;
    if (!n && src->state) st = src->state(src, LS_PLAYLISTS, scope);
    lvq.m.spin = st == LS_ST_LOADING;
    lvq.empty = lvq.m.empty = TR(ls_empty_key(st, "No playlists"));
    same = lvq.info && n && n == lvq.count && ls_same_list(lvq.pls, (unsigned)n, fresh, (unsigned)n);
    for (i = 0; same && i < n; ++i)
        same =
            !strcmp(cc_str(deque_at(lvq.pls, (unsigned)i), REC_META), cc_str(deque_at(fresh, (unsigned)i), REC_META));
    if (lvq.pls) deque_destroy(lvq.pls);
    lvq.pls = fresh;
    if (same) {
        if (lvq.sf.on && lvq.sf.nterms) lvq.m.empty = TR("No results");
        return 0;
    }
    free(lvq.info);
    lvq.info = n ? calloc((unsigned)n, sizeof *lvq.info) : (lvq_info *)0;
    lvq.count = lvq.info ? n : 0;
    lvq.rev = lvq.sort ? 0 : lvq.rev, lvq.sort = 0; /* (Title alone) */
    lvq_reorder(scope ? (unsigned *)0 : playlists_order(lvq.pls, (unsigned)lvq.count, 0, lvq.rev, &unplayed));
    if (lvq.sf.on && !lvq.count) {
        lvs_find_close(&lvq.sf);
        lvq.m.kb = (const lvk_cfg *)0, lvq.m.can_edge_pop = 0, lvq.m.head = LVL_TITLE;
        lvq.m.empty = lvq.empty;
    }
    if (lvq.sf.on) {
        lvs_find_hold(&lvq.sf, lvq.pls, (unsigned)lvq.count, LVS_FIND_NAME);
        lvq.m.count = lvq.art.count = lvs_find_match(&lvq.sf, lvq.pls, lvq.order, (unsigned)lvq.count, LVS_FIND_NAME);
        lvq.m.empty = lvq.sf.nterms ? TR("No results") : lvq.empty;
    } else {
        lvq.m.count = lvq.art.count = lvq.count;
        lvq_chrome();
    }
    return 1;
}

/* Reads the stock list. 0: the same rows where they were; 1: other rows; 2: another order. */
static int lvq_read(void) {
    if (lvq.s.src) return lvq_read_src();
    unsigned sig[PL_SIG], msig[3], *order;
    int have = playlists_sig(sig), rev, sort = playlists_sort_read(&rev), turned, timed, same, n, i, unplayed;
    void *fresh = playlists_stock_list();
    n = fresh ? (int)deque_size(fresh) : 0;
    if (n > PL_MAX) n = PL_MAX;
    same = have && lvq.have && lvq.info && n == lvq.count && playlists_same(lvq.pls, fresh, (unsigned)n);
    for (i = 0; same && i < PL_SIG; ++i) same = sig[i] == lvq.sig[i];
    if (lvq.pls) deque_destroy(lvq.pls);
    lvq.pls = fresh, lvq.have = have;
    for (i = 0; i < PL_SIG; ++i) lvq.sig[i] = sig[i];
    playlists_metasig(msig);
    turned = sort != lvq.sort || rev != lvq.rev;
    timed = sort && (msig[0] != lvq.msig[0] || msig[1] != lvq.msig[1] || msig[2] != lvq.msig[2]);
    lvq.sort = sort, lvq.rev = rev;
    for (i = 0; i < 3; ++i) lvq.msig[i] = msig[i];
    if (!same) {
        if (lvq.selecting) { /* (the marks were of the old list) */
            lvq.selecting = 0;
            m1_sel_reset(&lvq.sel, 0);
            lvq_chrome();
        }
        free(lvq.info);
        lvq.info = n ? calloc((unsigned)n, sizeof *lvq.info) : (lvq_info *)0;
        lvq.count = lvq.m.count = lvq.art.count = lvq.info ? n : 0;
        lvq_reorder(lvq_order(&unplayed));
        return turned ? 2 : 1;
    }
    lvq_recheck();
    if (!turned && !timed) return 0;
    order = lvq_order(&unplayed);
    if (!lvq_reordered(order)) {
        free(order);
        return 0;
    }
    lvq_reorder(order);
    return 2;
}

static void lvq_refresh(void) {
    int was_find = lvq.sf.on, r = lvq_read();
    if (was_find && !lvq.sf.on)
        lvl_again_slide(&lvq.m, 0, -1);
    else if (r)
        lvl_changed(r == 1);
    else
        lvl_redraw();
}

static void lvq_stale(void) { lvq.stale = 1; }

/* Delete Playlists: select mode on this page. */
static int lvq_mark(int item) { return m1_sel_is(&lvq.sel, item); }

static const lvu_nav lvq_nav[4] = {{7, 44, LVU_BACK, "ah_nav_back", "ah_nav_back_down"},
                                   {NAV_CF_X, NAV_CF_W, LVQ_ACTIONS, "pod_nav_listplus", "pod_nav_listplus_down"},
                                   {NAV_VIEW_X, NAV_VIEW_W, LVL_MORE, "pod_nav_moremid", "pod_nav_moremid_down"},
                                   {260, 60, LVL_PLAYER, "ah_nav_play", "ah_nav_play_down"}};

static const lvu_nav lvq_src_nav[3] = {{7, 44, LVU_BACK, "ah_nav_back", "ah_nav_back_down"}, /* read only */
                                       {NAV_VIEW_X, NAV_VIEW_W, LVL_MORE, "pod_nav_more", "pod_nav_more_down"},
                                       {260, 60, LVL_PLAYER, "ah_nav_play", "ah_nav_play_down"}};

static void lvq_chrome(void) {
    static const lvl_tool one = LVS_ONE;
    memset(lvq.m.bar, 0, sizeof lvq.m.bar);
    if (lvq.sf.on) {
        lvq.m.select = lvq.m.bar_on = 0, lvq.m.seltitle = lvq.m.selall = (const char *)0;
        lvq.m.nav = lvq.sf.nav, lvq.m.nnav = 2, lvq.m.title_end = 260, lvq.m.tail = LVL_CHEVRON;
        lvq.m.search = (const char *)0, lvq.m.search_id = 0;
        return;
    }
    if (lvq.selecting) {
        lvs_select(&lvq.m, &lvq.head, &lvq.sel, 0, 0);
        lvq.m.bar[0] = one, lvq.m.bar_on = lvq.sel.nsel != 0, lvq.m.tail = LVL_BARE;
        lvq.m.search = (const char *)0, lvq.m.search_id = 0;
    } else {
        lvq.m.select = lvq.m.bar_on = 0, lvq.m.seltitle = lvq.m.selall = (const char *)0;
        lvq.m.nav = lvq_nav, lvq.m.nnav = 4, lvq.m.title_end = NAV_CF_X, lvq.m.tail = LVL_CHEVRON;
        if (lvq.s.src && !(ls_pl(lvq.s.src) && !lvq.scope))
            lvq.m.nav = lvq_src_nav, lvq.m.nnav = 3, lvq.m.title_end = NAV_VIEW_X;
        if (lvq_td_col())
            lvq.m.search = lvq.count ? TR("Search") : (const char *)0, lvq.m.search_id = LVQ_FIND;
        else if (!lvq.s.src || (!lvq.scope && (lvq.s.src->caps & LS_CAP_SEARCH_PLAYLISTS)))
            lvq.m.search = TR("Search"), lvq.m.search_id = LVQ_SEARCH;
        else
            lvq.m.search = (const char *)0, lvq.m.search_id = 0;
    }
}

static void lvq_find_leave(void) {
    int off;
    if (!lvq.sf.on) return;
    off = lvq.sf.off;
    lvs_find_close(&lvq.sf);
    lvq.m.kb = (const lvk_cfg *)0, lvq.m.can_edge_pop = 0, lvq.m.head = LVL_TITLE;
    lvq.m.empty = lvq.empty;
    lvq.m.count = lvq.art.count = lvq.count;
    lvq_chrome();
    lvq.mos.making = 0;
    lvs_empty(&lvq.art);
    lvl_again_slide(&lvq.m, off, -1);
}

static void lvq_select(int on) {
    if (on && !m1_sel_reset(&lvq.sel, (unsigned)lvq.m.count)) return;
    if (!on) m1_sel_reset(&lvq.sel, 0);
    lvq.selecting = on;
    lvq_chrome();
    lvl_redraw();
}

static void lvq_delete(void) {
    unsigned char slots[(PL_MAX + 7) / 8];
    int i, k, r;
    memset(slots, 0, sizeof slots);
    for (i = 0; i < lvq.m.count; ++i)
        if (m1_sel_is(&lvq.sel, i)) k = lvq_slot(i), slots[k >> 3] |= (unsigned char)(1 << (k & 7));
    lvq.busy = 1;
    r = playlists_delete(lvq.pls, slots, lvq.sel.nsel);
    lvq.busy = 0;
    lvq.drop = 1;
    if (r) lvq_select(0), lvq.stale = 1;
}

/* The cards and the sheet. */
static void lvq_view(int list) {
    if (list == lvq.list) return;
    lvq.list = list;
    home_write_atomic(PLAYLISTS_FILE, list ? "0\n" : "1\n");
    lvq_shape();
    lvl_changed(1);
}

static void lvq_sorted(int sort) {
    int rev = sort == lvq.sort ? !lvq.rev : 0, unplayed; /* the ticked row reverses it */
    if (playlists_sort_write(sort, rev) != 0) return;
    lvq.sort = sort, lvq.rev = rev;
    lvq_reorder(lvq_order(&unplayed));
    lvl_changed(0);
    if (unplayed) pod_toast(TR("No playlists played yet"));
}

static void lvq_card(void) {
    static const char *const word[4] = {"Title", "Date Added", "Last Played", "Updated"};
    lvl_choice c[6] = {LVS_CHOICE("Grid", "pod_ic_vsgrid", LVQ_GRID, 1 + !lvq.list, 0),
                       LVS_CHOICE("List", "pod_ic_vslist", LVQ_LIST, 1 + lvq.list, 0)};
    int i;
    for (i = 0; i < 4; ++i) {
        lvl_choice *k = &c[2 + i];
        k->label = TR(word[i]), k->sub = k->icon = (const char *)0;
        k->id = (short)i, k->tick = (unsigned char)(1 + (i == lvq.sort)), k->red = 0, k->hair = !i;
        if (i == lvq.sort)
            k->sub = !i ? (lvq.rev ? TR("Z–A") : TR("A–Z")) : (lvq.rev ? TR("Oldest First") : TR("Newest First"));
    }
    lvm_card(c, lvq.scope ? 2 : lvq.s.src ? 3 : 6, LVL_PICK); /* (a server's: Title alone) */
}

static void lvq_pl_new_done(const char *text) {
    const ls_pl_t *pl = ls_pl(lvq.s.src);
    if (pl && text && text[0]) pl->create(text, "");
}

static void lvq_actions(void) {
    if (lvq.s.src) {
        lvl_choice c[1] = {LVS_CHOICE("New Playlist", "pl_ic_new", LVQ_NEW, 0, 0)};
        lvm_card(c, 1, LVL_PICK);
        return;
    }
    {
        lvl_choice c[4] = {LVS_CHOICE("New Playlist", "pl_ic_new", LVQ_NEW, 0, 0),
                           LVS_CHOICE("Import", "pl_ic_import", LVQ_IMPORT, 0, 0),
                           LVS_CHOICE("Export", "pl_ic_export", LVQ_EXPORT, 0, 0),
                           LVS_CHOICE("Delete Playlists", "pl_ic_delete", LVQ_DELETE, 0, 0)};
        lvm_card(c, 4, LVL_PICK);
    }
}

static void lvq_sheet(int item) {
    rowmenu_row_t rows[RM_PLAYLIST_ROWS];
    lvl_choice c[RM_PLAYLIST_ROWS];
    void *rec = lvq_rec(item);
    int n, i, m = 0, hair = 0;
    if (lvq.s.src) {
        const char *id;
        if (!ls_pl_own(lvq.s.src, rec)) return;
        id = lvq.s.src->rec_id(lvq.s.src, rec);
        if (!id[0]) return;
        snprintf(lvq.edit_id, sizeof lvq.edit_id, "%s", id);
        snprintf(lvq.edit_name, sizeof lvq.edit_name, "%s", cc_str(rec, REC_TITLE));
        memset(c, 0, sizeof c[0] * 2);
        c[0].label = TR("Rename"), c[0].icon = "pod_ic_vsrename", c[0].id = LVQ_PL_REN;
        c[1].label = TR("Delete Playlist"), c[1].icon = "pod_ic_trash_red", c[1].id = LVQ_PL_DEL, c[1].red = 1,
        c[1].hair = 1;
        lvm_sheet(c, 2, LVL_PICK);
        return;
    }
    memset(c, 0, sizeof c);
    lvq.held = lvq_id(rec);
    n = rowmenu_playlist_rows(pins_has_playlist(lvq.held, cc_str(rec, REC_TITLE)), rows);
    for (i = 0; i < n; ++i) {
        lvl_choice *k = &c[m];
        if (!rows[i].text) {
            hair = 1;
            continue;
        }
        k->label = TR(rows[i].text), k->sub = (const char *)0, k->icon = rows[i].glyph;
        k->id = (short)(LVQ_ROW + rows[i].act), k->tick = 0, k->red = 0, k->hair = (unsigned char)hair;
        hair = 0, ++m;
    }
    lvm_sheet(c, m, LVL_PICK);
}

static int lvq_start(int at, int how, void (*open)(void *queue, int idx, int cls)) {
    int r = pins_start_playlist(lvq.play_id, lvq.play_name, how, open);
    (void)at;
    if (r < 0) pod_toast(TR("Can't play"));
    if (!r) lvq.stale = 1; /* (Last Played) */
    return r;
}

/* A row of the sheet, for the playlist it was opened on. */
static void lvq_sheet_act(int act) {
    const lvq_info *in;
    const char *name;
    int i, shuffle = act == RMA_SHUFFLE;
    for (i = 0; i < lvq.m.count && lvq_id(lvq_rec(i)) != lvq.held; ++i) {
    }
    if (i == lvq.m.count) return;
    in = &lvq.info[lvq_slot(i)];
    name = cc_str(lvq_rec(i), REC_TITLE);
    if (act == RMA_PIN) {
        if (pins_has_playlist(lvq.held, name))
            pins_unpin_playlist(lvq.held, name);
        else {
            if (!in->scanned) lvq_scan(i);
            pins_pin_playlist(lvq.held, name, in->key, in->nk > 4 ? 4u : (unsigned)in->nk);
        }
        return;
    }
    if (act == RMA_PLAY || shuffle) {
        if (in->scanned && !in->songs) {
            pod_toast(TR("Can't play"));
            return;
        }
        lvq.play_id = lvq.held;
        snprintf(lvq.play_name, sizeof lvq.play_name, "%s", name);
        if (lvp_play(lvq.win, (void *)0, -1, lvq_start, shuffle ? -1 : 0, shuffle ? SO_SHUFFLE : SO_IN_ORDER)) return;
    }
    pins_playlist_act(lvq.held, name, act);
}

/* Import and Export: patch/playlists.c's, with the stock dialogs. */
static void lvq_dialog(int export) {
    lvq.busy = 1;
    if (export)
        playlists_export();
    else
        playlists_import(lvq.pls);
    lvq.busy = 0;
    lvq.drop = lvq.stale = 1;
}

static void lvq_pl_ren_done(const char *text) {
    const ls_pl_t *pl = ls_pl(lvq.s.src);
    if (pl && text && text[0] && lvq.edit_id[0]) pl->rename(lvq.edit_id, text);
}

static void lvq_pick(int id) {
    if (id >= LVQ_ROW)
        lvq_sheet_act(id - LVQ_ROW);
    else if (id == LVQ_GRID || id == LVQ_LIST)
        lvq_view(id == LVQ_LIST);
    else if (id == LVQ_NEW) {
        if (lvq.s.src) {
            if (get_wifisignal() <= 0)
                pod_toast(TR("Connect to Wi-Fi first"));
            else
                lvkb_prompt_open(TR("New Playlist"), TR("Playlist name"), "", TR("Create"), KB_MAX, lvq_pl_new_done);
        } else {
            playlists_new(lvq.win, lvq_stale);
        }
    } else if (id == LVQ_PL_REN && lvq.edit_id[0]) {
        if (get_wifisignal() <= 0)
            pod_toast(TR("Connect to Wi-Fi first"));
        else
            lvkb_prompt_open(TR("Rename Playlist"), TR("msg_newplaylists"), lvq.edit_name, TR("Done"), KB_MAX,
                             lvq_pl_ren_done);
    } else if (id == LVQ_PL_DEL && lvq.edit_id[0]) {
        if (get_wifisignal() <= 0) {
            pod_toast(TR("Connect to Wi-Fi first"));
        } else {
            char msg[SBA_TEXT + 64];
            wk_subst(msg, sizeof msg, TR("Delete %s?"), lvq.edit_name);
            lvq.busy = 1;
            if (pod_confirm_code(msg) == CONFIRM_YES) {
                const ls_pl_t *pl = ls_pl(lvq.s.src);
                if (pl) pl->del(lvq.edit_id);
            }
            lvq.busy = 0;
            lvq.drop = 1;
        }
    } else if (id == LVQ_IMPORT || id == LVQ_EXPORT)
        lvq_dialog(id == LVQ_EXPORT);
    else if (id == LVQ_FIND) {
        lvq.mos.making = 0;
        lvs_find_enter(&lvq.sf, &lvq.m, &lvq.art, lvq.pls, (unsigned)lvq.count, LVS_FIND_NAME, TR("Search"),
                       LVQ_NAV_BACK);
    } else if (id == LVQ_SEARCH) {
        if (lvq.s.src)
            search_open_src_in(lvq.s.src, SEARCH_PLAYLISTS);
        else if (search_open_in(SEARCH_PLAYLISTS) < 0)
            search_open();
    } else if (id == LVQ_DELETE) {
        if (lvq.m.count) lvq_select(1);
    } else
        lvq_sorted(id);
}

/* Its Songs page; where that does not open, the playlist plays in order. */
static void lvq_open_src(void *rec) {
    void *list;
    if (songs_open_src_in(lvq.s.src, LS_PLAYLISTS, rec, cc_str(rec, REC_TITLE)) == 0) return;
    list = lvq.s.src->list(lvq.s.src, LS_PLAYLISTS, rec);
    if (!list) return;
    so_play_src(lvq.s.src, CLASS_PLAYLIST_SONGS, list, 0, LS_PLAY_ORDER, pod_open_player);
    deque_destroy(list);
}

static void lvq_act(int what, int arg) {
    int item = arg >= 0 && arg < lvq.m.count;
    switch (what) {
    case LVL_PLAYER:
        lvs_player(lvq.win, -1);
        break;
    case LVL_MORE:
        lvq_card();
        break;
    case LVQ_ACTIONS:
        lvq_actions();
        break;
    case LVL_OPEN:
        if (item) {
            int x, y, side;
            if (lvq.sf.on && lvkb_shown()) lvkb_show(0);
            if (lvl_item_box(arg, &x, &y, &side)) lvh_morph_arm(x, y, side);
            if (lvq.s.src)
                lvq_open_src(lvq_rec(arg));
            else
                playlists_open_songs(lvq_id(lvq_rec(arg)), cc_str(lvq_rec(arg), REC_TITLE));
            lvh_morph_clear();
        }
        break;
    case LVL_HOLD:
        if (item) lvq_sheet(arg);
        break;
    case LVL_PICK:
        lvq_pick(arg);
        break;
    case LVL_MARK:
        if (lvq.selecting && m1_sel_toggle(&lvq.sel, arg)) lvq_chrome(), lvl_redraw();
        break;
    case LVL_SELALL:
        if (lvq.selecting) m1_sel_toggle_all(&lvq.sel), lvq_chrome(), lvl_redraw();
        break;
    case LVL_SELEND:
        if (lvq.selecting) lvq_select(0);
        break;
    case LVL_BAR:
        if (lvq.selecting) lvq_delete();
        break;
    case LVQ_NAV_BACK:
        lvq_find_leave();
        break;
    case LVK_CHANGE:
        lvq.mos.making = 0;
        lvs_find_change(&lvq.sf, &lvq.m, &lvq.art, lvq.pls, lvq.order, (unsigned)lvq.count, LVS_FIND_NAME, lvq.empty);
        break;
    case LVK_GO:
        if (lvq.sf.on) lvkb_show(0);
        break;
    case LVK_HIDE:
        break;
    default:
        lvp_act(what, arg);
        break;
    }
}

/* The page. */
static int lvq_work(void) {
    int did, first, last;
    if (lvq.busy) return 0;
    if (lvs_layers(&did)) return did;
    if (lvq.s.src) {
        int poll = lsrc_poll(&lvq.s);
        if (poll == LSRC_READ) lvq_refresh();
        if (poll == LSRC_PAINT) lvl_redraw();
    }
    if (lvq.stale) { /* (read once nothing is over the list) */
        lvq.stale = 0;
        lvq_refresh();
        return 1;
    }
    if (lvl_window(&first, &last)) return 0; /* no query and no decode while the list moves */
    did = lvs_work(&lvq.art);
    if (!did && lvq.s.src) {
        /* Finish the batch before ls_cover_due can reset its budget or begin another. */
        if (!lvq.retry && ls_cover_due(&lvq.s.covers)) lvq_recheck();
        if (lvq_retry()) return 1;
    }
    return did;
}

static void lvq_front(void) {
    lvs_find_front(&lvq.sf);
    if (lvs_layers_front()) {
        lvq.stale = 1;
        return;
    }
    if (lvq.s.src) {
        if (!ls_cover_pending(&lvq.s.covers)) lvq_recheck();
        lvq.s.look = time_now_ms(); /* (the next tick looks at gen) */
    } else
        lvq_refresh();
}

/* Import and Export block the page while running, and drop any touch they left behind. */
static int lvq_menu(void) {
    if (lvq.busy) return 1;
    if (lvq.drop) {
        lvq.drop = 0;
        return 1;
    }
    return 0;
}

static lvh_park_mode lvq_park(void) { return lvq.sf.on ? LVH_PARK_INTERNAL : LVH_PARK_READY; }

static void lvq_suspend(void) {
    lvq.off = lvl_off();
    lvs_find_suspend(&lvq.sf);
}

static void lvq_wake(void) {
    lvq.mos.making = 0;
    lvs_find_wake(&lvq.sf);
    lvl_give(&lvq.m, lvq.off);
}

static int lvq_log(char *line, unsigned size, int part) {
    if (part == 1) return lvp_log(line, size);
    if (part) return lvu_gestures(line, size, part - 2);
    return lvs_log(&lvq.art, line, size);
}

static void lvq_end(void) {
    playlists_over_end();
    lvs_find_close(&lvq.sf);
    lvs_free(&lvq.art);
    lvt_end(lvq.win);
    lsrc_end(&lvq.s);
    if (lvq.pls) deque_destroy(lvq.pls);
    if (lvq.scope) deque_destroy(lvq.scope);
    if (lvq.albums) deque_destroy(lvq.albums);
    free(lvq.info);
    free(lvq.order);
    lvq_mos_free(&lvq.mos);
    m1_sel_free(&lvq.sel);
    memset(&lvq, 0, sizeof lvq);
}

static int lvq_begin(void *win) {
    memset(&lvq, 0, sizeof lvq);
    lvq.win = lvq.art.win = win, lvq.art.make = lvq_make, lvq.art.nobuild = 1;
    lvq.s.src = lvq_want, lvq.s.which = LS_PLAYLISTS;
    if (lvq_want_scope && !(lvq.scope = so_row_deque(lvq_want_scope))) return -1;
    if (!lvq_mos_alloc(&lvq.mos)) return -1;
    if (lvq.s.src) lvq.mos.url = lvq.s.src == &lib_td ? tds_cover_url : sbs_cover_url;
    lvq.list = !playlists_use_grid();
    lvq.sort = playlists_sort_read(&lvq.rev);
    if (lvq.s.src == &lib_td && lvq.scope) tds_on_open(LS_PLAYLISTS, deque_at(lvq.scope, 0));
    lvq_read();
    lvq.m.cover = lvq_cover, lvq.m.item = lvq_item;
    lvq.m.title = lvq.scope ? cc_str(deque_at(lvq.scope, 0), REC_TITLE) : TR("Playlists"), lvq.m.foot = "";
    if (!lvq.s.src) lvq.empty = lvq.m.empty = TR("No playlists");
    lvq.m.mark = lvq_mark;
    lvq_chrome();
    if (!lvq_shape()) return -1;
    lvq.m.folded = lvq.scope && ls_is_feed(deque_at(lvq.scope, 0));
    lvl_give(&lvq.m, lvq.m.folded ? SG_TITLE_H : 0);
    return 0;
}

static int lvq_open(const lib_src_t *src, void *scope) {
    static const lvh_page page = {
        .name = "LVGL Playlists",
        .view = &lvl_view,
        .begin = lvq_begin,
        .act = lvq_act,
        .work = lvq_work,
        .front = lvq_front,
        .leave = lvs_leave,
        .log = lvq_log,
        .end = lvq_end,
        .menu = lvq_menu,
        .dark = lvp_dark,
        .park = lvq_park,
        .suspend = lvq_suspend,
        .wake = lvq_wake,
        .data = &lvq,
        .size = sizeof lvq,
        .player = 1,
    };
    lvq_want = src, lvq_want_scope = scope;
    return lvh_open(&page);
}

int lvplaylists_open(void) { return lvq_open((const lib_src_t *)0, (void *)0); }
int lvplaylists_open_src(const lib_src_t *src, void *scope) { return lvq_open(src, scope); }
