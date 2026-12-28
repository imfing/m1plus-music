/* The Add to Playlist picker drawn by LVGL (docs/modules/lvgl.md "Playlists"): the rows, marks and Done
 * of patch/picker.c on patch/lvgl/lvlist.c's list. */
#include "offsets.inc"
#include "stock.h"
#include "i18n.h"
#include "home.h"
#include "common.h"
#include "entries.h"
#include "covercache.h"
#include "grid.h"
#include "palette.h"
#include "keyboard.h"
#include "picker.h"
#include "playlists.h"
#include "rowmenu.h"
#include "songops.h"
#include "lvlists.h"

#define LPK_DONE LVL_OWN
#define LPK_HEAD 2 /* New playlist and Favorites, before the playlists */

typedef struct {
    unsigned key[4], sig;
    int nk, songs, has, scanned, named;
    signed char want;
} lpk_info;

static struct {
    void *win, *pls, *albums;
    unsigned *order;
    lpk_info *info; /* by item */
    lvl_model m;
    lvs_t art;
    lvq_mos mos;
    int stale, new_id, began, off;
    char sub[48];
} lpk __attribute__((section(".scratch")));

static void *lpk_rec(int item) {
    int k = item - LPK_HEAD;
    return deque_at(lpk.pls, lpk.order ? lpk.order[k] : (unsigned)k);
}
static int lpk_id(int item) { return I(lpk_rec(item), REC_DISC); }

static void lpk_scan(int item) {
    lpk_info *in = &lpk.info[item];
    void *list = (void *)0;
    if (item == 1) {
        in->has = picker_in_fav();
    } else {
        if (!lpk.albums) lpk.albums = cc_albums();
        playlists_scan(lpk_id(item), lpk.albums, in->key, &in->nk, &in->songs, &list);
        in->has = list ? picker_in(list) : 0;
        picker_restore();
    }
    in->scanned = 1;
}

/* New playlist's plus and Favorites' star, on a grey tile. */
static void lpk_tile(int item, unsigned *px) {
    int i, x, y, side = lpk.art.side, c = side / 2;
    unsigned ink = ui_ink(0xffffffffu), tile = ui_ink(SG_ADD_TILE_RGB);
    for (i = 0; i < side * side; ++i) px[i] = tile;
    if (!item) {
        for (i = -10; i < 10; ++i)
            for (x = -1; x < 1; ++x) px[(c + x) * side + c + i] = px[(c + i) * side + c + x] = ink;
    } else {
        void *b = playlists_star();
        const unsigned *s = b ? (const unsigned *)bitmap_lock_buffer_for_read(b) : (const unsigned *)0;
        int w = s ? *(int *)b : 0;
        for (y = 0; s && y < w; ++y)
            for (x = 0; x < w; ++x) {
                unsigned a = s[y * w + x] >> 24, *p = &px[(y + c - w / 2) * side + x + c - w / 2], v = 0xff000000u, k;
                for (k = 0; k < 24; k += 8) v |= ((ink >> k & 255) * a + (*p >> k & 255) * (255 - a)) / 255 << k;
                *p = v;
            }
        if (s) bitmap_unlock_buffer(b);
        if (b) bitmap_destroy(b);
    }
    lvs_round(&lpk.art, px);
}

static int lpk_make(int item, unsigned *px) {
    lpk_info *in = &lpk.info[item];
    if (item && !in->scanned) {
        lpk_scan(item);
        lvl_redraw(); /* (its count and mark) */
        return -1;
    }
    if (item < LPK_HEAD) {
        lpk_tile(item, px);
        return 1;
    }
    return lvq_picture(&lpk.mos, lpk.win, lpk_rec(item), in->key, in->nk, &in->sig, &in->named, item, lpk.art.side, px);
}

static const unsigned *lpk_cover(int item, int *state) { return lvs_cover(&lpk.art, item, state); }
/* picker_state says 1 some, 2 all; the list's mark is 1 yes, 2 some. */
static int lpk_mark(int item) {
    int st = picker_state(lpk.info[item].has, lpk.info[item].want);
    return st ? 3 - st : 0;
}

static void lpk_item(int item, lvl_item *out) {
    const lpk_info *in = &lpk.info[item];
    out->flags = LVL_ROW_NOHOLD;
    if (item && (!picker_count() || in->scanned || in->want)) out->flags |= LVL_ROW_CHECK;
    if (item < LPK_HEAD) {
        out->title = TR(item ? "Favorites" : "playlist_create");
        return;
    }
    out->title = cc_str(lpk_rec(item), REC_TITLE);
    if (!in->scanned) return;
    m1_fmt(lpk.sub, sizeof lpk.sub, TR(in->songs == 1 ? "%d track" : "%d tracks"), in->songs);
    out->sub = lpk.sub;
}

static int lpk_dirty(void) {
    int i;
    for (i = 1; i < lpk.m.count; ++i)
        if (lpk.info[i].want) return 1;
    return 0;
}

/* Back at rest; x and the check once something is asked. */
static void lpk_chrome(void) {
    static const lvu_nav rest[1] = {{7, 44, LVL_SELEND, "ah_nav_back", "ah_nav_back_down"}},
                         pending[2] = {{7, 44, LVL_SELEND, "ah_nav_close", "ah_nav_close_down"},
                                       {260, 60, LPK_DONE, "ah_nav_done", "ah_nav_done_down"}};
    int dirty = lpk_dirty();
    lpk.m.nav = dirty ? pending : rest, lpk.m.nnav = dirty ? 2 : 1;
}

/* The stock list again, in the page's saved order; what was asked stays with its playlist. */
static void lpk_read(void) {
    int i, j, n, rev, unplayed, sort = playlists_sort_read(&rev), old = lpk.m.count;
    void *fresh = playlists_stock_list();
    lpk_info *info;
    n = fresh ? (int)deque_size(fresh) : 0;
    if (n > PL_MAX) n = PL_MAX;
    info = calloc((unsigned)(n + LPK_HEAD), sizeof *info);
    if (!info) {
        if (fresh) deque_destroy(fresh);
        return;
    }
    {
        unsigned *order = n ? playlists_order(fresh, (unsigned)n, sort, rev, &unplayed) : (unsigned *)0;
        for (i = 0; i < n; ++i) {
            void *rec = deque_at(fresh, order ? order[i] : (unsigned)i);
            int id = I(rec, REC_DISC);
            for (j = LPK_HEAD; j < old; ++j)
                if (lpk_id(j) == id) info[i + LPK_HEAD].want = lpk.info[j].want;
            if (id == lpk.new_id) info[i + LPK_HEAD].want = 1;
        }
        if (old) info[1].want = lpk.info[1].want;
        free(lpk.order);
        lpk.order = order;
    }
    lpk.new_id = -1;
    info[0].scanned = 1;
    if (lpk.pls) deque_destroy(lpk.pls);
    free(lpk.info);
    lpk.pls = fresh, lpk.info = info;
    lpk.m.count = lpk.art.count = n + LPK_HEAD;
    lpk.mos.making = 0;
    lvs_empty(&lpk.art);
    lpk_chrome();
}

static void lpk_named(const char *name) {
    int r;
    if (!lpk.win) return;
    r = playlists_make(name);
    if (r >= 0) lpk.new_id = r;
    lpk.stale = 1;
}

static void lpk_tap(int item) {
    lpk_info *in;
    int fresh;
    if (item < 0 || item >= lpk.m.count) return;
    if (!item) {
        lvkb_prompt_open(TR("playlist_create"), TR("msg_newplaylists"), (const char *)0, TR("Done"), KB_MAX, lpk_named);
        return;
    }
    in = &lpk.info[item];
    fresh = !in->scanned;
    if (fresh) lpk_scan(item);
    picker_flip(in->has, &in->want, fresh);
    lpk_chrome();
    lvl_redraw();
}

static int lpk_ref(int i, picker_ref *r) {
    if (i < 1) return 0;
    r->id = i == 1 ? PICKER_FAVOURITES : lpk_id(i), r->name = i == 1 ? "" : cc_str(lpk_rec(i), REC_TITLE);
    r->has = &lpk.info[i].has, r->want = &lpk.info[i].want;
    return 1;
}

static void lpk_act(int what, int arg) {
    if (what == LVL_OPEN) {
        lpk_tap(arg);
    } else if (what == LVL_SELEND) {
        if (!lpk_dirty() || pod_confirm(TR("Discard changes?"))) lvh_back();
    } else if (what == LPK_DONE && lpk_dirty()) {
        if (picker_done(lpk.m.count, lpk_ref, lpk_scan))
            lvh_back();
        else {
            lpk_chrome();
            lvl_redraw();
        }
    }
}

static int lpk_work(void) {
    int first, last;
    if (lpk.stale) {
        lpk.stale = 0;
        lpk_read();
        lvl_changed(1);
        return 1;
    }
    if (lvl_window(&first, &last)) return 0; /* no query and no decode while the list moves */
    return lvs_work(&lpk.art);
}

/* The edge pull, which would drop what was asked, is refused. */
static lvh_park_mode lpk_park(void) { return LVH_PARK_INTERNAL; }

static void lpk_suspend(void) { lpk.off = lvl_off(); }

static void lpk_wake(void) { lvl_give(&lpk.m, lpk.off); }

static int lpk_log(char *line, unsigned size, int part) {
    if (part) return lvu_gestures(line, size, part - 1);
    return lvs_log(&lpk.art, line, size);
}

static void lpk_end(void) {
    lvs_free(&lpk.art);
    lvq_mos_free(&lpk.mos);
    if (lpk.pls) deque_destroy(lpk.pls);
    if (lpk.albums) deque_destroy(lpk.albums);
    free(lpk.info);
    free(lpk.order);
    if (lpk.began) picker_release(); /* (a page that did not open: pk_open releases it) */
    memset(&lpk, 0, sizeof lpk);
}

static int lpk_begin(void *win) {
    memset(&lpk, 0, sizeof lpk);
    lpk.win = lpk.art.win = win, lpk.art.make = lpk_make, lpk.art.nobuild = 1;
    lpk.new_id = -1;
    lpk.m.head = LVL_COMPACT;
    lpk.m.shape = LVL_ROWS, lpk.m.side = LIST_ART, lpk.m.tail = LVL_BARE, lpk.m.centre = 1;
    lpk.m.cover = lpk_cover, lpk.m.item = lpk_item, lpk.m.mark = lpk_mark;
    lpk.m.title = TR("Add to Playlist"), lpk.m.empty = lpk.m.foot = "";
    lpk.m.title_end = SG_SELALL_X;
    if (!lvq_mos_alloc(&lpk.mos)) return -1;
    lpk_read();
    if (!lpk.info || !lvs_alloc(&lpk.art, 24, LIST_ART, LIST_R, 1)) return -1;
    lvl_give(&lpk.m, 0);
    lpk.began = 1;
    return 0;
}

int lvpick_open(void) {
    static const lvh_page page = {
        .name = "LVGL Picker",
        .view = &lvl_view,
        .begin = lpk_begin,
        .act = lpk_act,
        .work = lpk_work,
        .log = lpk_log,
        .end = lpk_end,
        .park = lpk_park,
        .suspend = lpk_suspend,
        .wake = lpk_wake,
    };
    if (lpk.win) return -1;
    return lvh_open(&page);
}
