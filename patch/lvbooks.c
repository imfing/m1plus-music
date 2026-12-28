/* The LVGL Audiobooks page, stock side: the Library, See All, Book, LibriVox Popular, LibriVox Search (with embedded
 * LVGL keyboard) and LibriVox Preview levels in one window (docs/modules/lvgl.md "Audiobooks"). patch/lvgl/lvlist.c
 * draws it; the model, texts and acts are patch/bkpage.c's and patch/bknet.c's.
 */
#include "offsets.inc"
#include "stock.h"
#include "i18n.h"
#include "home.h"
#include "common.h"
#include "entries.h"
#include "keyboard.h"
#include "bkpage.h"
#include "bknet.h"
#include "bkdl.h"
#include "podcasts.h"
#include "pcjson.h"
#include "pcnet.h"
#include "lvlists.h"

extern void pod_toast(const char *text);

#define LBK_TILES 24
#define LBK_ART_MS 250 /* the poll of the cover worker's set */
#define LBK_DNA 32 /* rows remembered as PN_NOBOOK for the session */

enum { LBK_BACK = LVL_OWN, LBK_FIND };
enum { IT_NONE, IT_CONT, IT_BOOK, IT_ALL, IT_LV };
enum { SH_NAV, SH_BOOK, SH_PART };
enum { LVP_NONE = 0, LVP_CAT = 1, LVP_PREV = 2, LVP_THUMB = 3 };

static struct {
    void *win;
    bk_t *s; /* the model; its level is BL_LIB, BL_BOOK, BL_LV, BL_PRE or BL_SRCH */
    lvl_model m;
    lvs_t art;
    lvu_nav nav[3];
    int cont, all, shown, gone; /* cont: the book of Continue Listening, -1 none; shown: the books' rows */
    int lib_off, all_off, off;
    unsigned start[3], sig;
    const char *head[3];
    unsigned *pic; /* the Book / Preview level's cover */
    unsigned *shelf_pic; /* Continue Listening's 92 x 92 cover */
    unsigned shelf_hash;
    int pic_want, shelf_want;
    int light; /* the theme their placeholders were decoded in */
    int art_own, art_done;
    unsigned art_at, at, awake;
    int sheet;
    unsigned sh_hash, sh_part;
    int want; /* lvbooks_open over the page: go to the book of want_key once in front */
    unsigned want_key;
    char line[160], pill[48];
    /* LibriVox (BL_LV, BL_SRCH, BL_PRE) */
    lvk_cfg kb;
    int woke, was_shown;
    char saved_kb[KB_MAX + 1];
    char sq[160], ask[BN_ID + BN_TERM + 64];
    int lv_pend, lv_code, lv_loading, lv_sel, lv_want, lv_mine, lv_from, lv_off, disc_off, lv_sig;
    unsigned lv_gen, dna[LBK_DNA];
    int ndna;
    char pid[BN_ID], ptitle[BK_TITLE], pauthor[BN_AUTHOR], pdir[BK_FILE];
    int pn, has_open;
    unsigned on_card, on_total;
    unsigned *under; /* snapshot for in-window cover morph (Library -> Book) */
} lbk __attribute__((section(".scratch")));

static unsigned lbk_key __attribute__((section(".scratch"))); /* lvbooks_open's, for begin */

static int lbk_lv_list(void) { return lbk.s->level == BL_LV || lbk.s->level == BL_SRCH; }

static int lbk_dna(const char *id) {
    unsigned h = pc_hash(id);
    int i;
    for (i = 0; i < lbk.ndna; ++i)
        if (lbk.dna[i] == h) return 1;
    return 0;
}

static int lbk_lv_rows(void) {
    if (lbk.lv_pend == LVP_CAT || lbk.lv_code) return 0;
    if (lbk.s->level == BL_SRCH && !lbk.sq[0]) return 0;
    if (bn_catalog_state() < BN_S_THUMBS || bn_catalog_code() != PN_OK) return 0;
    if (bn_catalog_search() != lbk.lv_want) return 0;
    return bn_catalog_count();
}

static const char *lbk_lv_status(int *busy) {
    int st = bn_catalog_state(), c;
    *busy = 0;
    if (!lbk_lv_list() || (lbk.s->level == BL_SRCH && !lbk.sq[0] && !lbk.lv_pend)) return (const char *)0;
    if (lbk.lv_pend == LVP_CAT) return *busy = 1, TR("Loading…");
    if (lbk.lv_code) return bf_word(lbk.lv_code);
    if (st == BN_S_QUERY || st < BN_S_THUMBS) return *busy = 1, TR("Loading…");
    c = bn_catalog_code();
    if (c == PN_CANCELLED || bn_catalog_search() != lbk.lv_want) return *busy = 1, TR("Loading…");
    if (c) return bf_word(c);
    return bn_catalog_count() ? (const char *)0 : TR("No results");
}

/* What item i of the Library (or See All) is; *b: its book. */
static int lbk_kind(int i, int *b) {
    int cont = !lbk.all && lbk.cont >= 0;
    *b = -1;
    if (i < 0) return IT_NONE;
    if (cont && !i) return *b = lbk.cont, IT_CONT;
    i -= cont;
    if (i < lbk.shown) return *b = i, IT_BOOK;
    i -= lbk.shown;
    if (lbk.all) return IT_NONE;
    if (lbk.s->nbooks > lbk.shown && !i--) return IT_ALL;
    return i ? IT_NONE : IT_LV;
}

/* ---------------------------------------------------------------------------
 * The model.
 */
static void lbk_heading(int sec, char out[32]) { snprintf(out, 32, "%s", lbk.head[sec]); }

static void lbk_shelf_reset(void) {
    if (!lbk.shelf_pic) return;
    if (cc_decode(lbk.win, GRID_PLACEHOLDER, 0, PP_SHELF_ART, 1, lbk.shelf_pic))
        lvh_round(lbk.shelf_pic, PP_SHELF_ART, PP_SHELF_R);
    lbk.shelf_hash = 0, lbk.shelf_want = lbk.cont >= 0;
}

/* Continue Listening's cover over the placeholder. */
static void lbk_shelf_read(void) {
    char url[BK_FILE * 2 + 60];
    const char *u = bk_cover_url(lbk.s, &lbk.s->books[lbk.cont], url, sizeof url);
    lbk.shelf_want = 0, lbk.shelf_hash = lbk.s->books[lbk.cont].hash;
    if (u && cc_decode(lbk.win, u, 1, PP_SHELF_ART, 1, lbk.shelf_pic))
        lvh_round(lbk.shelf_pic, PP_SHELF_ART, PP_SHELF_R);
}

static const unsigned *lbk_cover(int i, int *state) {
    int b, kind;
    if (lbk_lv_list()) return lvs_cover(&lbk.art, i, state);
    kind = lbk_kind(i, &b);
    if (kind == IT_ALL || kind == IT_LV) return *state = LVL_ART_NONE, (const unsigned *)0;
    if (kind == IT_CONT) {
        *state = lbk.shelf_pic && !lbk.shelf_want ? LVL_ART_YES : LVL_ART_SOON;
        return lbk.shelf_pic;
    }
    return lvs_cover(&lbk.art, i, state);
}

static int lbk_make(int i, unsigned *px) {
    char url[BK_FILE * 2 + 60], path[160];
    int b, kind;
    const char *u;
    if (lbk_lv_list()) {
        if (!bn_thumb(i, path, sizeof path)) return 0;
        snprintf(url, sizeof url, "file://%s", path);
        return cc_decode(lbk.win, url, 1, LIST_ART, 1, px);
    }
    kind = lbk_kind(i, &b);
    u = kind == IT_BOOK && b >= 0 ? bk_cover_url(lbk.s, &lbk.s->books[b], url, sizeof url) : (const char *)0;
    return u && cc_decode(lbk.win, u, 1, LIST_ART, 1, px);
}

static int lbk_dl_ring(const bk_book_t *k) {
    int dk = bk_dl_kind(k->hash);
    if (dk == DR_WAIT) return -1;
    if (dk == DR_RUN) {
        unsigned part = 0, parts = 0, got = 0, total = 0;
        int wait = 0;
        if (!bd_progress(&part, &parts, &got, &total, &wait) || wait || !total) return -1;
        {
            int pct = (int)((got >> 10) * 100 / ((total >> 10) ? (total >> 10) : 1));
            return 1 + (pct < 0 ? 0 : pct > 100 ? 100 : pct);
        }
    }
    return 0;
}

static void lbk_item(int i, lvl_item *out) {
    static char sub[96] __attribute__((section(".scratch")));
    static char all[48] __attribute__((section(".scratch")));
    const bk_t *s = lbk.s;
    int b, kind;
    sub[0] = 0, out->sub = sub;
    if (lbk_lv_list()) {
        const bn_row_t *r = bn_row(i);
        int dim = r && lbk_dna(r->id);
        out->title = r ? r->title : "";
        out->sub = !r                                      ? ""
                   : dim                                   ? TR("Not available")
                   : lbk.lv_loading && lbk.lv_sel == i + 1 ? TR("Loading…")
                                                           : r->author;
        out->flags = LVL_ROW_NOHOLD | (dim ? LVL_ROW_OFF : LVL_ROW_CHEVRON);
        return;
    }
    if (s->level == BL_PRE) {
        const bn_part_t *p = bn_part(i);
        out->title = p ? p->title : "";
        if (p) bf_line(sub, sizeof sub, 0, p->secs, p->bytes);
        out->flags = LVL_ROW_NOHOLD;
        return;
    }
    if (s->level == BL_BOOK) {
        unsigned pos, len;
        int p = bk_row_part(s, i);
        out->title = bk_row_text(s, i, sub, sizeof sub);
        if (p < 0 && bk_dl_kind(s->sel_hash) == DR_RUN) {
            unsigned part = 0, parts = 0, got = 0, total = 0;
            int wait = 0;
            if (bd_progress(&part, &parts, &got, &total, &wait) && (int)part == i)
                out->ring = lbk_dl_ring(&s->books[s->sel]);
        }
        out->flags = (i == s->pl_row ? LVL_ROW_WAVE : 0) |
                     (p >= 0 && pc_state(s->parts[p].hash, &pos, &len) == PC_DONE ? LVL_ROW_DIM : 0);
        return;
    }
    kind = lbk_kind(i, &b);
    out->flags = kind == IT_CONT ? 0 : LVL_ROW_CHEVRON;
    if (kind == IT_LV) {
        out->title = TR("LibriVox"), out->sub = TR("Public domain audiobooks"), out->glyph = "pod_ic_discovertile";
        out->flags |= LVL_ROW_NOHOLD;
    } else if (kind == IT_ALL) {
        pc_fmt(all, sizeof all, TR("See All (%d)"), (unsigned)s->nbooks);
        out->title = all, out->flags = LVL_ROW_PLAIN | LVL_ROW_NOHOLD;
    } else if (kind == IT_CONT) {
        out->title = s->books[b].title;
        pc_fmt(sub, sizeof sub, "%d%", s->bst[b].permille > 1000 ? 100u : s->bst[b].permille / 10u);
    } else if (kind == IT_BOOK) {
        const bk_book_t *k = &s->books[b];
        unsigned part, parts, got, total;
        int wait;
        out->title = k->title;
        if (s->bst[b].total > k->parts) out->ring = lbk_dl_ring(k);
        if (s->bst[b].total > k->parts && bk_dl_kind(k->hash) == DR_RUN &&
            bd_progress(&part, &parts, &got, &total, &wait) && !wait) {
            snprintf(sub, sizeof sub, "%s \xc2\xb7 %u/%u", TR("Downloading"), part + 1, (unsigned)s->bst[b].total);
        } else
            bk_lib_sub(s, b, sub, sizeof sub);
    }
}

static void lbk_model(void) {
    static const lvu_nav back = {7, 44, LBK_BACK, "ah_nav_back", "ah_nav_back_down"},
                         more = {NAV_VIEW_X, NAV_VIEW_W, LVL_MORE, "pod_nav_more", "pod_nav_more_down"},
                         find = {NAV_VIEW_X, NAV_VIEW_W, LBK_FIND, "pod_nav_search", "pod_nav_search_down"},
                         right = {260, 60, LVL_PLAYER, "ah_nav_play", "ah_nav_play_down"},
                         disc = {260, 60, LVL_PLAYER, "ah_nav_np", "ah_nav_np_down"};
    bk_t *s = lbk.s;
    lvl_model *m = &lbk.m;
    int book = s->level == BL_BOOK, lv = s->level == BL_LV, n = 0, sec = 0, at = 0;
    lbk.nav[n++] = back;
    if (book) lbk.nav[n++] = more;
    if (lv) lbk.nav[n++] = find;
    lbk.nav[n++] = book || lv ? right : disc;
    memset(m, 0, sizeof *m);
    m->shape = LVL_ROWS, m->tail = LVL_BARE, m->centre = 1;
    m->item = lbk_item, m->heading = lbk_heading, m->start = lbk.start;
    m->nav = lbk.nav, m->nnav = n, m->title_end = book || lv ? NAV_VIEW_X : 260;
    m->foot = m->empty = "";
    m->can_edge_pop = s->level != BL_LIB || lbk.all;
    if (lbk_lv_list()) {
        int busy = 0;
        const char *st = lbk_lv_status(&busy);
        m->title = TR("LibriVox"), m->side = LIST_ART, m->cover = lbk_cover;
        m->count = lbk_lv_rows();
        m->empty = st ? st : "", m->spin = busy && !m->count;
        if (s->level == BL_SRCH) {
            m->head = LVL_COMPACT, m->kb = &lbk.kb;
        } else {
            m->line = TR("Public domain audiobooks");
            if (m->count) {
                lbk.head[0] = TR("Popular"), lbk.start[0] = 0;
                m->nsec = 1, m->hdr = PP_HEAD_PITCH, m->nopin = 1;
            }
        }
        lbk.art.count = m->count;
        return;
    }
    if (s->level == BL_PRE) {
        char tot[96], dl[64];
        unsigned parts = 0, secs = 0, bytes = 0;
        int morep = 0;
        bn_preview_totals(&parts, &secs, &bytes, &morep);
        bf_line(tot, sizeof tot, parts, secs, bytes);
        lbk.line[0] = 0;
        if (lbk.pauthor[0]) bk_cat(lbk.line, sizeof lbk.line, lbk.pauthor);
        if (tot[0]) {
            if (lbk.line[0])
                bk_dot(lbk.line, sizeof lbk.line, tot);
            else
                bk_cat(lbk.line, sizeof lbk.line, tot);
        }
        if (lbk.on_total) {
            dl[0] = 0;
            pc_fmt2(dl, sizeof dl, TR("%d of %d parts downloaded"), lbk.on_card, lbk.on_total);
            if (lbk.line[0])
                bk_dot(lbk.line, sizeof lbk.line, dl);
            else
                bk_cat(lbk.line, sizeof lbk.line, dl);
        }
        m->count = lbk.pn, m->text_x = BK_PART_X, m->text_end = 304;
        m->head = LVL_COVER, m->pic = lbk.pic, m->title = lbk.ptitle, m->line = lbk.line;
        snprintf(lbk.pill, sizeof lbk.pill, "%s", TR(lbk.has_open ? "Open Book" : "Download"));
        m->pill[0] = lbk.pill, m->pill_icon = "", m->pill_light = 1;
        return;
    }
    if (book) {
        m->count = bk_nrows(s);
        m->text_x = BK_PART_X, m->text_end = 278; /* (the wave stands after it) */
        m->head = LVL_COVER, m->pic = lbk.pic, m->title = s->books[s->sel].title;
        bk_book_sub(s, lbk.line, sizeof lbk.line);
        m->line = lbk.line;
        {
            int btn = bk_hdr_btn(s);
            if (btn) {
                bk_play_text(s, lbk.pill, sizeof lbk.pill), m->pill[0] = lbk.pill;
                m->pill_light = btn == HB_PLAY;
                m->pill_icon = btn == HB_PLAY    ? "ah_play"
                               : btn == HB_PAUSE ? "pod_ic_pause"
                               : btn == HB_RETRY ? "pc_ic_undo"
                                                 : "pc_ic_down";
                if (btn == HB_PAUSE) m->pill_ring = lbk_dl_ring(&s->books[s->sel]);
            }
        }
        return;
    }
    lbk.shown = !lbk.all && s->nbooks > PS_SHOW_MAX ? PS_SHOW_MAX : s->nbooks;
    m->title = TR("Audiobooks"), m->side = LIST_ART, m->cover = lbk_cover;
    m->count = lbk.shown;
    if (lbk.all) {
        m->head = LVL_COMPACT;
    } else {
        if (lbk.cont >= 0) {
            lbk.head[sec] = TR("Continue Listening"), lbk.start[sec++] = 0, at = 1;
            m->shelf_mask = 1, m->shelf_side = PP_SHELF_ART;
        }
        if (s->nbooks) {
            lbk.head[sec] = TR("Books"), lbk.start[sec++] = (unsigned)at;
            at += lbk.shown + (s->nbooks > lbk.shown);
        }
        lbk.head[sec] = TR("Discover"), lbk.start[sec++] = (unsigned)at;
        m->count = at + 1, m->nsec = sec, m->hdr = PP_HEAD_PITCH, m->sec_gap = PP_SEC_GAP, m->nopin = 1;
        // clang-format off: a translation key stays on one line (test/pod/i18n.py reads the source)
        if (!s->nbooks) m->notes = TR("No audiobooks. Copy a folder for each book into Audiobooks on the card.");
        // clang-format on
    }
    lbk.art.count = m->count;
}

/* The books and every progress. */
static void lbk_read(void) {
    bk_t *s = lbk.s;
    unsigned sig;
    int b;
    bk_scan(s);
    if (s->nbooks <= PS_SHOW_MAX) lbk.all = 0;
    memset(s->bst, 0, BK_MAX_BOOKS * sizeof *s->bst);
    s->level = BL_LIB, s->nparts = 0, s->sel_hash = 0, s->mrows = s->nm = s->has_man = 0;
    for (b = 0; b < s->nbooks; ++b) bk_read_status(s, b);
    lbk.cont = bk_best(s);
    if (lbk.cont < 0 || s->books[lbk.cont].hash != lbk.shelf_hash) lbk_shelf_reset();
    bk_dl_mark(s);
    s->rev = pc_rev();
    for (sig = lbk.all, b = 0; b < s->nbooks; ++b) sig = sig * 31u + s->books[b].hash + pc_hash(s->books[b].cover);
    sig = sig * 31u + (unsigned)lbk.cont;
    if (sig != lbk.sig) lvs_empty(&lbk.art), lbk.sig = sig;
}

/* The same level made again where it stands. */
static void lbk_show(void) {
    int count = lbk.m.count, nsec = lbk.m.nsec, pill = lbk.m.pill[0] != 0, line = lbk.m.line != 0;
    lbk_model();
    if (count != lbk.m.count || nsec != lbk.m.nsec || pill != (lbk.m.pill[0] != 0) || line != (lbk.m.line != 0))
        lvl_changed(1);
    else
        lvl_redraw();
}

/* ---------------------------------------------------------------------------
 * The levels.
 */
static void lbk_art_stop(void) {
    if (!lbk.art_own) return;
    cc_build_stop();
    lbk.art_own = 0;
    bk_art_flags(lbk.s, 1, 0);
}

static void lbk_morph_drop(void) {
    if (!lbk.under) return;
    lvl_morph_drop();
    free(lbk.under);
    lbk.under = (unsigned *)0;
}

/* Another level, standing at `off`, with optional horizontal push (+1) / pop (-1) slide. */
static void lbk_go_slide(int off, int dir) {
    lbk_morph_drop();
    lbk_model();
    lvs_empty(&lbk.art);
    lvl_again_slide(&lbk.m, off, dir);
}

static void lbk_go(int off) { lbk_go_slide(off, 0); }

/* The cover of the book or preview opened: the placeholder until the work decodes it. */
static void lbk_pic_reset(void) {
    if (cc_decode(lbk.win, GRID_PLACEHOLDER, 0, PH_COVER, 1, lbk.pic)) lvh_round(lbk.pic, PH_COVER, PH_COVER_R);
    lbk.pic_want = 1;
}

/* The Book or Preview level's cover over the placeholder. */
static void lbk_pic_read(void) {
    char path[160], url[BK_FILE * 2 + 60];
    const char *u = (const char *)0;
    lbk.pic_want = 0;
    if (lbk.s->level == BL_BOOK)
        u = bk_cover_url(lbk.s, &lbk.s->books[lbk.s->sel], url, sizeof url);
    else if (bn_preview_cover(path, sizeof path))
        snprintf(url, sizeof url, "file://%s", path), u = url;
    if (u && cc_decode(lbk.win, u, 1, PH_COVER, 1, lbk.pic)) lvh_round(lbk.pic, PH_COVER, PH_COVER_R);
}

/* The placeholders again in another theme, with the covers over them at once. */
static void lbk_relight(void) {
    if (lbk.light == pal_light()) return;
    lbk.light = pal_light();
    lbk_shelf_reset();
    if (lbk.shelf_want) lbk_shelf_read();
    if (lbk.s->level != BL_BOOK && lbk.s->level != BL_PRE) return;
    lbk_pic_reset();
    lbk_pic_read();
}

/* Back to the Library (or See All), read again. */
static void lbk_leave_book(int slide) {
    int off = lbk.all ? lbk.all_off : lbk.lib_off;
    lbk_art_stop();
    lbk_read();
    lbk_go_slide(off, slide);
}

static int lbk_load(int b) {
    if (bk_book_load(lbk.s, b)) {
        pod_toast(TR("Storage unavailable"));
        return 0;
    }
    lbk.s->level = BL_BOOK, lbk.s->rev = pc_rev();
    lbk_pic_reset();
    return 1;
}

static void lbk_open_book(int b) {
    int off = lvl_off();
    lbk_art_stop();
    if (!lbk_load(b)) return;
    if (lbk.all)
        lbk.all_off = off;
    else
        lbk.lib_off = off;
    lbk_go_slide(0, 1);
}

static void lbk_open_book_morph(int b, int x, int y, int side, unsigned *snap) {
    int off;
    char url[BK_FILE * 2 + 60];
    const char *u;
    if (!snap || side <= 0) {
        free(snap);
        lbk_open_book(b);
        return;
    }
    off = lvl_off();
    lbk_art_stop();
    if (!lbk_load(b)) {
        free(snap);
        return;
    }
    if (lbk.all)
        lbk.all_off = off;
    else
        lbk.lib_off = off;
    u = bk_cover_url(lbk.s, &lbk.s->books[lbk.s->sel], url, sizeof url);
    if (u && cc_decode(lbk.win, u, 1, PH_COVER, 1, lbk.pic)) {
        lvh_round(lbk.pic, PH_COVER, PH_COVER_R);
        lbk.pic_want = 0;
    }
    lbk_morph_drop();
    lbk_model();
    lvs_empty(&lbk.art);
    lbk.under = snap;
    lvl_morph_again(&lbk.m, 0, x, y, side, snap);
}

/* ---------------------------------------------------------------------------
 * LibriVox (Popular, Search, Preview).
 */
static void lbk_lv_cancel(void) {
    lbk.lv_pend = LVP_NONE;
    lbk.lv_loading = 0;
    if (lbk.lv_mine) pn_cancel(PN_K_BOOKS);
    lbk.lv_mine = 0;
    if (bn_preview_id()[0]) bn_preview_drop();
}

static void lbk_lv_apply(void) {
    int n = lbk_lv_rows(), sig, was_n = lbk.m.count, was_spin = lbk.m.spin;
    const char *was_empty = lbk.m.empty;
    const bn_row_t *r = n ? bn_row(0) : (const bn_row_t *)0;
    int new_set;
    sig = (n << 1 | lbk.lv_want) ^ (int)(r ? pc_hash(r->id) : 0);
    new_set = sig != lbk.lv_sig;
    if (new_set) lbk.lv_sig = sig, lvs_empty(&lbk.art);
    lbk.lv_gen = bn_gen();
    lbk_model();
    if (new_set || lbk.m.count != was_n || lbk.m.spin != was_spin || lbk.m.empty != was_empty)
        lvl_changed(0);
    else
        lvs_retry(&lbk.art);
}

static void lbk_lv_ask(const char *term) {
    char t[BN_TERM];
    int r;
    lbk.lv_code = 0, lbk.lv_pend = LVP_NONE, lbk.lv_loading = 0, lbk.lv_sel = 0;
    bn_preview_drop();
    lbk.lv_want = bn_clean_term(term, t, sizeof t) > 0;
    r = bn_catalog(term);
    if (r == PN_BUSY) {
        snprintf(lbk.ask, sizeof lbk.ask, "%s", term);
        lbk.lv_pend = LVP_CAT;
    } else if (r)
        lbk.lv_code = r;
    else
        lbk.lv_mine = 1;
    lbk_lv_apply();
}

static void lbk_lv_pre_fail(int code) {
    int a = lbk.lv_sel - 1;
    lbk.lv_loading = 0;
    if (code == PN_NOBOOK && lbk.ndna < LBK_DNA) {
        const bn_row_t *r = bn_row(a);
        if (r) lbk.dna[lbk.ndna++] = pc_hash(r->id);
    } else if (code != PN_CANCELLED)
        pod_toast(bf_word(code));
    lvl_redraw();
}

static void lbk_lv_pump(void) {
    int r, job = lbk.lv_pend;
    if (!job) return;
    if (pn_busy() || pn_job_busy()) {
        pn_cancel(PN_K_BOOKS);
        return;
    }
    r = job == LVP_CAT ? bn_catalog(lbk.ask) : job == LVP_THUMB ? bn_thumbs() : bn_preview(lbk.ask);
    if (r == PN_BUSY) return;
    lbk.lv_pend = LVP_NONE;
    if (!r)
        lbk.lv_mine = 1;
    else if (job == LVP_CAT)
        lbk.lv_code = r;
    else if (job == LVP_PREV)
        lbk_lv_pre_fail(r);
    lbk_lv_apply();
}

static void lbk_lv_open_pre(void) {
    const bn_row_t *r = bn_row(lbk.lv_sel - 1);
    lbk.pn = bn_preview_count();
    if (r && strcmp(bn_preview_id(), r->id)) {
        lbk_lv_pre_fail(PN_CANCELLED);
        return;
    }
    if (!r || lbk.pn <= 0) {
        lbk_lv_pre_fail(PN_NOBOOK);
        return;
    }
    snprintf(lbk.pid, sizeof lbk.pid, "%s", r->id);
    snprintf(lbk.ptitle, sizeof lbk.ptitle, "%s", r->title);
    snprintf(lbk.pauthor, sizeof lbk.pauthor, "%s", r->author);
    lbk.lv_loading = 0;
    lbk.lv_off = lvl_off();
    lbk.lv_from = lbk.s->level;
    lbk.s->level = BL_PRE;
    lbk.has_open = bd_find(lbk.pid, lbk.pdir, sizeof lbk.pdir);
    lbk.on_card = lbk.on_total = 0;
    if (lbk.has_open) {
        bd_book_t *b = bd_open(lbk.pdir);
        unsigned missing = 0, bytes = 0;
        if (b) {
            bd_counts(b, &lbk.on_card, &missing, &bytes);
            lbk.on_total = missing ? lbk.on_card + missing : 0;
            bd_free(b);
        }
    }
    lbk_pic_reset();
    lbk_go_slide(0, 1);
}

static void lbk_lv_sync(void) {
    if (!pn_job_busy()) lbk.lv_mine = 0;
    if (!lbk_lv_list()) return;
    if (lbk.lv_pend) lbk_lv_pump();
    if (!lbk.lv_pend && !lbk.lv_code && !lbk.lv_loading && (lbk.s->level == BL_LV || lbk.sq[0])) {
        int st = bn_catalog_state();
        if (st == BN_S_IDLE ||
            (st == BN_S_DONE && (bn_catalog_code() == PN_CANCELLED || bn_catalog_search() != lbk.lv_want)))
            lbk_lv_ask(lbk.lv_want ? lbk.sq : "");
    }
    if (lbk.lv_loading && !lbk.lv_pend && !pn_job_busy()) {
        int st = bn_preview_state();
        if (st == 2) {
            if (bn_preview_code() == PN_OK)
                lbk_lv_open_pre();
            else
                lbk_lv_pre_fail(bn_preview_code());
        } else if (st == 0)
            lbk_lv_pre_fail(PN_CANCELLED);
    }
    if (lbk_lv_list() && !lbk.lv_loading && bn_preview_id()[0]) bn_preview_drop();
    if (lbk_lv_list() && bn_gen() != lbk.lv_gen) lbk_lv_apply();
}

static void lbk_lv_enter(void) {
    lbk.lib_off = lvl_off();
    lbk_art_stop();
    lbk.s->level = BL_LV;
    lbk.sq[0] = 0, lbk.lv_want = 0, lbk.lv_sel = 0, lbk.lv_sig = -1, lbk.lv_code = 0, lbk.lv_loading = 0;
    lbk_go_slide(0, 1);
    lbk_lv_ask("");
}

static void lbk_lv_search(void) {
    if (lbk.s->level != BL_LV || lbk.lv_loading) return;
    lbk.disc_off = lvl_off();
    lbk_lv_cancel();
    lbk.s->level = BL_SRCH;
    lbk.sq[0] = 0, lbk.lv_want = 0, lbk.lv_sel = 0, lbk.lv_sig = -1, lbk.lv_code = 0;
    lvkb_config(&lbk.kb, TR("Search LibriVox"), TR("Search"), KB_MAX, 0);
    lbk_go_slide(0, 1);
}

static void lbk_lv_search_go(void) {
    const char *text = lvkb_text();
    if (lbk.s->level != BL_SRCH || !text[0]) return;
    lvkb_show(0);
    snprintf(lbk.sq, sizeof lbk.sq, "%s", text);
    lbk_lv_ask(lbk.sq);
}

static void lbk_lv_search_change(void) {
    if (lbk.s->level != BL_SRCH || lvkb_text()[0] || !lbk.sq[0]) return;
    lbk.sq[0] = 0, lbk.lv_want = 0, lbk.lv_code = 0, lbk.lv_pend = LVP_NONE, lbk.lv_loading = 0, lbk.lv_sel = 0;
    lbk_lv_cancel();
    lbk_lv_apply();
}

static int lbk_lv_untried(void) {
    int i, n = lbk_lv_rows();
    for (i = 0; i < n; ++i)
        if (bn_thumb_state(i) == 0) return 1;
    return 0;
}

static void lbk_lv_back_to_list(void) {
    bn_preview_drop();
    lbk.s->level = lbk.lv_from;
    if (lbk.s->level == BL_SRCH) {
        lvkb_config(&lbk.kb, TR("Search LibriVox"), TR("Search"), KB_MAX, 0);
        lbk.kb.start_hidden = 1;
    }
    lbk_go_slide(lbk.lv_off, -1);
    if (lbk.s->level == BL_SRCH) lvkb_set_text(lbk.sq);
    if (lbk_lv_untried() && !lbk.lv_code) {
        int r = bn_thumbs();
        if (r == PN_BUSY)
            lbk.lv_pend = LVP_THUMB;
        else if (!r)
            lbk.lv_mine = 1;
    }
}

static void lbk_lv_open_dir(const char *dir) {
    int b;
    lbk_lv_cancel();
    lbk_read();
    for (b = 0; b < lbk.s->nbooks; ++b)
        if (!strcmp(lbk.s->books[b].dir, dir)) break;
    if (b < lbk.s->nbooks && lbk_load(b))
        lbk_go_slide(0, 1);
    else
        lbk_go_slide(lbk.lib_off, -1);
}

static void lbk_lv_download(void) {
    char dir[BK_FILE];
    int r;
    if (bd_find(lbk.pid, dir, sizeof dir)) {
        lbk_lv_open_dir(dir);
        return;
    }
    r = bd_create(lbk.pid, lbk.ptitle, lbk.pauthor, dir, sizeof dir);
    if (r != PN_OK) {
        pod_toast(bf_word(r));
        return;
    }
    r = bd_start(dir);
    lbk_lv_open_dir(dir);
    if (r) pod_toast(bf_word(r));
}

static void lbk_lv_tap(int a) {
    const bn_row_t *r = bn_row(a);
    if (!r || lbk_dna(r->id) || lbk.lv_loading) return;
    lbk.lv_sel = a + 1;
    lbk.lv_loading = 1;
    lbk.lv_pend = LVP_PREV;
    snprintf(lbk.ask, sizeof lbk.ask, "%s", r->id);
    lvl_redraw();
    lbk_lv_pump();
}

/* The level read again in place: in front again, a part landed, a download started or stopped. */
static void lbk_reload(void) {
    bk_t *s = lbk.s;
    int b;
    lbk_art_stop();
    if (s->level >= BL_LV) {
        if (lbk_lv_list()) lbk_lv_sync();
        return;
    }
    if (s->level != BL_BOOK) {
        lbk_read();
        lbk_show();
        return;
    }
    bk_scan(s);
    b = bk_book_by_hash(s, s->sel_hash);
    if (b < 0 || bk_book_load(s, b)) {
        lbk_leave_book(-1);
        return;
    }
    lbk.pic_want = 1;
    lbk_show();
}

static void lbk_deleted(void) {
    unsigned h = bk_delete_run(lbk.s);
    if (!h) return;
    if (lbk.s->level == BL_LIB)
        lbk_reload();
    else if (lbk.s->sel_hash == h)
        lbk_leave_book(-1);
}

static void lbk_back(void) {
    if (lbk.s->level == BL_PRE) {
        lbk_lv_back_to_list();
    } else if (lbk.s->level == BL_SRCH) {
        lbk_lv_cancel();
        lbk.s->level = BL_LV;
        lbk.sq[0] = 0, lbk.lv_sel = 0, lbk.lv_sig = -1;
        lbk_go_slide(lbk.disc_off, -1);
        lbk_lv_ask("");
    } else if (lbk.s->level == BL_LV) {
        lbk_lv_cancel();
        lbk_read();
        lbk_go_slide(lbk.lib_off, -1);
    } else if (lbk.s->level == BL_BOOK) {
        int morphed = lbk.under != (unsigned *)0;
        if (morphed && lvl_morph_close()) return;
        lbk_leave_book(morphed ? 0 : -1);
    } else if (lbk.all) {
        lbk.all = 0;
        lbk_art_stop();
        lbk_read();
        lbk_go_slide(lbk.lib_off, -1);
    } else {
        lbk.gone = 1;
        lvh_back();
    }
}

/* The books' marks, place and download as they are now, once a second. */
static void lbk_step(void) {
    bk_t *s = lbk.s;
    unsigned now = time_now_ms();
    if ((int)(now - lbk.at) < 0) return;
    lbk.at = now + BK_TICK_MS;
    pc_note(cc_playing());
    if (!m1_screen_lit()) return;
    if (s->level >= BL_LV) {
        lbk_lv_sync();
        return;
    }
    if (s->del_hash && bd_active() != s->del_hash) lbk_deleted();
    if (s->level == BL_BOOK && bk_playing_row(s) != s->pl_row) s->pl_row = bk_playing_row(s), lvl_redraw();
    if (bd_gen() != s->bgen || bk_dl_sig() != s->bsig) {
        if (bk_dl_sig() != s->bsig)
            lbk_reload();
        else
            s->bgen = bd_gen(), lbk_show();
    }
    if (pc_rev() != s->rev) {
        s->rev = pc_rev();
        if (s->level == BL_BOOK)
            bk_book_progress(s);
        else if (bk_read_playing(s) >= 0 && lbk.cont != bk_best(s))
            lbk.cont = bk_best(s), lbk_shelf_reset(), lvs_empty(&lbk.art);
        lbk_show();
    }
}

/* ---------------------------------------------------------------------------
 * A book with no cover file: the shared worker makes its own art (patch/bkpage.c bk_art_want), for the books in view.
 */
static void lbk_art_fresh(int b) {
    int i, k, state;
    if (lbk.s->level == BL_BOOK) {
        if (b == lbk.s->sel) lbk.pic_want = 1;
        return;
    }
    if (b == lbk.cont) lbk.shelf_want = 1;
    for (i = 0; i < lbk.m.count; ++i) {
        lbk_kind(i, &k);
        if (k != b) continue;
        lvs_cover(&lbk.art, i, &state);
        if (state != LVL_ART_YES) lvs_drop(&lbk.art, i);
    }
}

static void lbk_art(void) {
    bk_t *s = lbk.s;
    unsigned now = time_now_ms();
    int first = 0, last = -1, i, b, r, n = 0, any = 0;
    if (s->level >= BL_LV) return;
    if (lbk.art_own) {
        int done, fin;
        if ((int)(now - lbk.art_at) < 0) return;
        lbk.art_at = now + LBK_ART_MS;
        done = cc_build_done(), fin = done >= cc_build_total();
        if (fin || done != lbk.art_done)
            for (b = 0, lbk.art_done = done; b < s->nbooks; ++b)
                if (s->bst[b].art == 1) lbk_art_fresh(b);
        if (fin) {
            bk_art_flags(s, 1, 2);
            lbk_art_stop();
        }
        return;
    }
    if (s->level == BL_BOOK)
        first = last = 0;
    else if (lvl_window(&first, &last))
        return;
    for (i = first; i <= last && !any; ++i) {
        lbk_kind(i, &b);
        if (s->level == BL_BOOK) b = s->sel;
        any = b >= 0 && !s->bst[b].art && s->books[b].parts;
    }
    if (!any || cc_build_busy() || !m1_card_mounted() || !cc_build_open((unsigned)(last - first + 1), CC_MISSING))
        return;
    lbk.art_own = 1, lbk.art_done = 0, lbk.art_at = now + LBK_ART_MS;
    for (i = first; i <= last; ++i) {
        lbk_kind(i, &b);
        if (s->level == BL_BOOK) b = s->sel;
        if (b < 0) continue;
        r = bk_art_want(s, b);
        if (r < 0) lbk_art_fresh(b);
        n += r > 0;
    }
    if (!n || !cc_build_start()) {
        bk_art_flags(s, 1, 2);
        lbk_art_stop();
    }
}

static int lbk_work(void) {
    int did;
    if (lbk.gone) return 0;
    if (lvs_layers(&did)) {
        if (lbk.want) lvn_close(); /* (then the level) */
        return did;
    }
    if (lbk.want) {
        int b;
        lbk.want = lbk.all = 0;
        lbk_art_stop();
        lbk_lv_cancel();
        lbk_read();
        if ((b = bk_book_by_hash(lbk.s, lbk.want_key)) >= 0) lbk_load(b);
        lbk_go(0);
        return 1;
    }
    lbk_step();
    if ((lbk.s->level == BL_PRE || lbk.s->level == BL_BOOK) && lbk.pic_want) {
        lbk_pic_read();
        lvl_redraw();
        return 1;
    }
    if (lbk.s->level == BL_LIB && !lbk.all && lbk.cont >= 0 && lbk.shelf_want) {
        lbk_shelf_read();
        lvl_cover_ready(0);
        return 1;
    }
    lbk_art();
    return lbk.s->level == BL_LIB || lbk_lv_list() ? lvs_work(&lbk.art) : 0;
}

/* ---------------------------------------------------------------------------
 * Taps, sheets.
 */
static void lbk_download(int b, int run) {
    if (lbk.s->del_hash) return;
    bk_dl_book(lbk.s, b, run);
    if (lbk.s->level == BL_BOOK)
        lbk_reload();
    else
        lbk_show();
}

static void lbk_sheet(int kind, const int *rows, int n) {
    static const char *const icon[BH_ROWS] = {"pc_ic_speed", "pod_ic_pause", "pod_ic_play", "pod_ic_trash_red",
                                              "pod_ic_play", "pc_ic_undo",   "pc_ic_check", "pc_ic_undo",
                                              "pc_ic_check", "pc_ic_down"};
    static const char *const word[BH_ROWS] = {
        "Playback Speed",      "Pause Download",   "Resume Download",  "Delete Book",    "Play",
        "Play from Beginning", "Mark as Finished", "Mark as Unplayed", "Mark as Played", "Download"};
    lvl_choice c[BH_ROWS];
    const bk_t *s = lbk.s;
    int i;
    lbk.sheet = kind;
    for (i = 0; i < n; ++i) {
        int id = rows[i];
        c[i] = (lvl_choice){TR(word[id]), (const char *)0, icon[id], (short)id, 0, 0, id == BH_DELETE, 0};
        if (id == BH_SPEED) c[i].sub = bk_speed_word(s->books[s->sel].hash);
        if (id == BH_PLAY && kind == SH_BOOK) c[i].label = bk_state_word(s->bst[bk_book_by_hash(s, lbk.sh_hash)].state);
    }
    lvm_sheet(c, n, LVL_PICK);
}

static void lbk_hold(int i) {
    bk_t *s = lbk.s;
    int n, b, rows[BH_ROWS];
    if (s->del_hash || s->level >= BL_LV) return;
    if (s->level == BL_BOOK) {
        lbk.sh_hash = s->sel_hash;
        if ((n = bk_part_rows(s, i, rows, &lbk.sh_part))) lbk_sheet(SH_PART, rows, n);
        return;
    }
    lbk_kind(i, &b);
    if (b < 0 || !(n = bk_book_rows(s, b, rows))) return;
    lbk.sh_hash = s->books[b].hash;
    lbk_sheet(SH_BOOK, rows, n);
}

static void lbk_more(void) {
    int rows[BH_ROWS];
    if (lbk.s->level == BL_BOOK && !lbk.s->del_hash) lbk_sheet(SH_NAV, rows, bk_nav_rows(lbk.s, rows));
}

static int lbk_play_start(int from, int again, void (*open)(void *queue, int idx, int cls)) {
    void *q = bk_play_queue(lbk.s, from, again);
    if (!q) return -1;
    open(q, 0, CLASS_ALL_SONGS);
    deque_destroy(q);
    return 0;
}

static void lbk_play(int from, int again, int item) {
    char url[80];
    if (lbk.s->sel >= 0 && lbk.s->sel < lbk.s->nbooks &&
        bk_cover_url(lbk.s, &lbk.s->books[lbk.s->sel], url, sizeof url))
        lvp_lend(url);
    if (!lvp_play(lbk.win, (void *)0, item, lbk_play_start, from, again)) bk_play(lbk.s, from, again);
}

static void lbk_resume(int item) {
    lbk_play(lbk.s->state == BK_IN_PROGRESS ? lbk.s->cur : 0, lbk.s->state == BK_FINISHED, item);
}

static void lbk_book_pick(int id) {
    bk_t *s = lbk.s;
    int b = s->level == BL_LIB && !s->del_hash ? bk_book_by_hash(s, lbk.sh_hash) : -1;
    if (b < 0) return;
    if (id == BH_PAUSE || id == BH_RESUME) {
        lbk_download(b, id == BH_RESUME);
    } else if (id == BH_DELETE) {
        if (s->bst[b].total && bk_delete_ask(s, b)) lbk_deleted();
    } else if (bk_borrow(s, b)) {
        if (id == BH_PLAY)
            lbk_resume(-1);
        else if (id == BH_BEGIN)
            lbk_play(0, 1, -1);
        else if (id == BH_FINISH || id == BH_UNPLAYED) {
            bk_mark_book(s, id == BH_FINISH);
            bk_read_status(s, b);
            lbk.cont = bk_best(s), lbk_shelf_reset(), lvs_empty(&lbk.art);
            s->rev = pc_rev();
            lbk_show();
        }
        s->nparts = 0;
    }
}

static void lbk_part_pick(int id) {
    bk_t *s = lbk.s;
    int p;
    if (s->level != BL_BOOK || s->del_hash || s->sel_hash != lbk.sh_hash) return;
    if (id == BH_DOWNLOAD) {
        if (bk_dl_kind(s->sel_hash) == DR_IDLE) lbk_download(s->sel, 1);
        return;
    }
    for (p = 0; p < s->nparts && s->parts[p].hash != lbk.sh_part; ++p) {
    }
    if (p >= s->nparts) return;
    if (id == BH_PLAY)
        lbk_play(p, 0, -1);
    else
        pc_mark(s->parts[p].hash, id == BH_PLAYED); /* (the step sees it) */
}

static void lbk_pick(int id) {
    bk_t *s = lbk.s;
    if (lbk.sheet == SH_BOOK)
        lbk_book_pick(id);
    else if (lbk.sheet == SH_PART)
        lbk_part_pick(id);
    else if (s->level != BL_BOOK || s->del_hash)
        return;
    else if (id == BH_SPEED) { /* the sheet comes again with the next speed */
        bk_speed_cycle(s->books[s->sel].hash);
        lbk_more();
    } else if (!s->has_man)
        return;
    else if (id == BH_DELETE) {
        if (bk_delete_ask(s, s->sel)) lbk_deleted();
    } else
        lbk_download(s->sel, id == BH_RESUME);
    lbk.at = time_now_ms(); /* (the marks show at once) */
}

static void lbk_open(int i) {
    bk_t *s = lbk.s;
    int b, p;
    if (lbk_lv_list()) {
        lbk_lv_tap(i);
        return;
    }
    if (s->level == BL_PRE) return;
    if (s->level == BL_BOOK) {
        if (s->del_hash || i < 0 || i >= bk_nrows(s)) return;
        if ((p = bk_row_part(s, i)) >= 0)
            lbk_play(p, 0, -1);
        else if (bk_dl_kind(s->sel_hash) == DR_IDLE)
            lbk_download(s->sel, 1);
        return;
    }
    switch (lbk_kind(i, &b)) {
    case IT_BOOK: {
        int x, y, side;
        unsigned *snap = lvl_item_box(i, &x, &y, &side) ? lvh_snap() : (unsigned *)0;
        lbk_open_book_morph(b, x, y, side, snap);
        break;
    }
    case IT_CONT:
        if (!bk_borrow(s, b)) {
            pod_toast(TR("Storage unavailable"));
            break;
        }
        lbk_resume(i);
        s->nparts = 0;
        break;
    case IT_ALL:
        lbk.lib_off = lvl_off(), lbk.all = 1;
        lbk_art_stop();
        lbk_read();
        lbk_go_slide(0, 1);
        break;
    case IT_LV:
        lbk_lv_enter();
        break;
    default:
        break;
    }
}

static void lbk_act(int what, int arg) {
    switch (what) {
    case LBK_BACK:
        lbk_back();
        break;
    case LBK_FIND:
        lbk_lv_search();
        break;
    case LVL_PLAYER:
        lvs_player(lbk.win, -1);
        break;
    case LVL_MORE:
        lbk_more();
        break;
    case LVL_OPEN:
        lbk_open(arg);
        break;
    case LVL_HOLD:
        lbk_hold(arg);
        break;
    case LVL_PICK:
        lbk_pick(arg);
        break;
    case LVL_PILL:
        if (lbk.s->level == BL_PRE) {
            lbk_lv_download();
            break;
        }
        if (lbk.s->level != BL_BOOK || lbk.s->del_hash) break;
        if (lbk.s->nparts)
            lbk_resume(-1);
        else /* a book with no part yet: the pill is the download's button */
            lbk_download(lbk.s->sel, bk_dl_kind(lbk.s->sel_hash) == DR_IDLE);
        break;
    case LVK_CHANGE:
        lbk_lv_search_change();
        break;
    case LVK_GO:
        lbk_lv_search_go();
        break;
    case LVK_HIDE:
        break;
    default:
        lvp_act(what, arg);
        break;
    }
}

/* ---------------------------------------------------------------------------
 * The page.
 */
static void lbk_front(void) {
    if (lbk.woke) {
        lbk.woke = 0;
        if (lbk.s->level == BL_SRCH) {
            lvkb_set_text(lbk.saved_kb);
            lvl_redraw();
        }
    }
    if (!lvs_layers_front()) lbk_reload();
}

/* Screen off: the place is still noted. */
static void lbk_dark(void) {
    if (!lbk.gone) lbk_step();
    lvp_dark();
}

/* Below the Library Back goes up a level: no edge pull there. */
static lvh_park_mode lbk_park(void) { return lbk.s->level != BL_LIB || lbk.all ? LVH_PARK_INTERNAL : LVH_PARK_READY; }

static void lbk_suspend(void) {
    lbk_morph_drop();
    lbk_art_stop();
    lbk.off = lvl_off();
    if (lbk.s->level == BL_SRCH) {
        snprintf(lbk.saved_kb, sizeof lbk.saved_kb, "%s", lvkb_text());
        lbk.was_shown = lvkb_shown();
    }
}

static void lbk_wake(void) {
    lbk_relight();
    if (lbk.s->level == BL_SRCH) {
        lbk.woke = 1;
        lvkb_sync_layer(&lbk.kb);
        lbk.kb.start_hidden = !lbk.was_shown;
    }
    lvl_give(&lbk.m, lbk.off);
}

static int lbk_log(char *line, unsigned size, int part) {
    if (part == 1) return lvp_log(line, size);
    if (part) return lvu_gestures(line, size, part - 2);
    return lvs_log(&lbk.art, line, size);
}

/* While a download runs the device does not go to standby, also behind another page. */
static int lbk_awake(const void *unused) {
    (void)unused;
    if (bd_active()) reset_poweroptions_timer(1, 1, 0);
    return RET_REPEAT;
}

static void lbk_end(void) {
    bk_t *s = lbk.s;
    lbk_lv_cancel();
    free(lbk.under);
    if (!pn_job_busy()) bn_catalog_clean();
    if (s) {
        lbk_art_stop();
        pc_flush();
        free(s->books), free(s->parts), free(s->bst), free(s->mp), free(s);
    }
    m1_timer_stop(&lbk.awake);
    lvs_free(&lbk.art);
    lvt_end(lbk.win);
    free(lbk.pic);
    free(lbk.shelf_pic);
    memset(&lbk, 0, sizeof lbk);
}

static int lbk_begin(void *win) {
    bk_t *s;
    int b;
    memset(&lbk, 0, sizeof lbk);
    lbk.win = lbk.art.win = win, lbk.art.make = lbk_make, lbk.art.nobuild = 1;
    if (!(s = lbk.s = calloc(1, sizeof *s))) return -1;
    s->books = calloc(BK_MAX_BOOKS, sizeof *s->books);
    s->parts = calloc(BK_MAX_PARTS, sizeof *s->parts);
    s->bst = calloc(BK_MAX_BOOKS, sizeof *s->bst);
    s->mp = calloc(BK_MAX_PARTS, sizeof *s->mp);
    lbk.pic = calloc(PH_COVER * PH_COVER, 4);
    lbk.shelf_pic = calloc(PP_SHELF_ART * PP_SHELF_ART, 4);
    if (!s->books || !s->parts || !s->bst || !s->mp || !lbk.pic || !lbk.shelf_pic ||
        !lvs_alloc(&lbk.art, LBK_TILES, LIST_ART, LIST_R, 1))
        return -1;
    bk_root(s->root);
    lbk.light = pal_light();
    lbk_read();
    if (lbk_key && (b = bk_book_by_hash(s, lbk_key)) >= 0) lbk_load(b);
    lbk_model();
    lbk.awake = timer_add(lbk_awake, (void *)0, BK_AWAKE_MS);
    lvl_give(&lbk.m, 0);
    return 0;
}

int lvbooks_up(void) { return lbk.win != 0; }

int lvbooks_open(unsigned key) {
    static const lvh_page page = {
        .name = "LVGL Audiobooks",
        .view = &lvl_view,
        .begin = lbk_begin,
        .act = lbk_act,
        .work = lbk_work,
        .front = lbk_front,
        .leave = lvs_leave,
        .log = lbk_log,
        .end = lbk_end,
        .dark = lbk_dark,
        .park = lbk_park,
        .suspend = lbk_suspend,
        .wake = lbk_wake,
        .player = 1,
    };
    if (lbk.win) { /* the Control Center's shortcut: what is over the page closes, the work goes to the level */
        m1_uncover(lbk.win);
        lbk.want = 1, lbk.want_key = key;
        return 0;
    }
    lbk_key = key;
    return lvh_open(&page);
}
