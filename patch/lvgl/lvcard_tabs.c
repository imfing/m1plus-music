/* The bar at the bottom of a card page that switches its main views (lvc_model.tabs; docs/modules/lvgl.md): the glass of
 * Home's mini player, an icon for each view and a pill under the one shown. No words: the page's large title has them. A
 * view of the page draws it last, over the content.
 */
#include "lvcore.h"
#include "src/misc/lv_area_private.h" /* lv_area_intersect */

#define TAB_H 44
#define TAB_Y (MB_Y + MB_H - TAB_H) /* its foot is the mini player's */
#define TAB_IN 4 /* the pill inside the glass */
#define TAB_W 56
#define TAB_AWAY (LVU_H - TAB_Y + 20) /* off the screen with its shadow */
#define TAB_MS 180
#define TAB_DOWN 16 /* px the page goes down until the bar leaves, */
#define TAB_UP 10 /* and up until it is back */
#define TAB_PAD 18 /* the shadow, and what the blur reads */

static struct {
    int at; /* the one shown, -1 before the first step */
    int away, pos; /* it leaves or has left; how far, 0..256 */
    int turn; /* the page's offset where it last turned back */
    int pill; /* the pill's place, in 256ths of a tab */
    int down, lit; /* the contact is the bar's; the tab pressed, -1 none */
    /* Cached composited glass pill backdrop + 2x2 blur scratch. */
    unsigned *buf;
    lv_image_dsc_t dsc;
    int buf_w, cache_ok, cache_n, cache_off, cache_light, cache_tinted;
    unsigned cache_accent;
} tb = {.at = -1, .lit = -1};

void lvc_tabs_reset(void) {
    if (tb.buf) lvu_host.release(tb.buf);
    lv_memzero(&tb, sizeof tb);
    tb.at = tb.lit = -1;
}

void lvc_tabs_invalidate(void) { tb.cache_ok = 0; }

static int tab_y(void) { /* slow at both ends */
    int p = tb.pos;
    return TAB_Y + p * p * (768 - 2 * p) / 65536 * TAB_AWAY / 256;
}

static int bar_w(const lvc_tabs *t) { return TAB_W * t->n + 2 * TAB_IN; }
static int bar_x(const lvc_tabs *t) { return (LVU_W - bar_w(t)) / 2; }

static int tab_cache_valid(const lvc_tabs *t, int off) {
    return tb.cache_ok && tb.buf && !tb.pos && lvu_alpha == 255 && !lvu_freeze_active() && tb.cache_n == t->n &&
           tb.cache_off == off && tb.cache_light == lvu_host.light && tb.cache_tinted == lvu_host.tinted &&
           tb.cache_accent == lvu_pal.accent;
}

static int tab_ensure_buf(int w) {
    int hw = w >> 1, hh = TAB_H >> 1;
    if (tb.buf && tb.buf_w == w) return 1;
    if (tb.buf) lvu_host.release(tb.buf), tb.buf = NULL, tb.buf_w = 0, tb.cache_ok = 0;
    tb.buf = lvu_host.alloc((unsigned)(w * TAB_H + 2 * hw * hh) * 4u);
    if (!tb.buf) return 0;
    tb.buf_w = w;
    lvu_image_dsc(&tb.dsc, w, TAB_H, tb.buf, 0);
    return 1;
}

int lvc_tabs_cache_only(const lv_layer_t *l, const lvc_tabs *t, int off) {
    int x = bar_x(t), w = bar_w(t);
    return tab_cache_valid(t, off) && l->_clip_area.x1 >= x && l->_clip_area.y1 >= TAB_Y && l->_clip_area.x2 < x + w &&
           l->_clip_area.y2 < TAB_Y + TAB_H;
}

void lvc_tabs_dirty(lv_obj_t *view, const lvc_tabs *t, int off) {
    if (!view) return;
    if (tab_cache_valid(t, off)) {
        lv_area_t a = {bar_x(t), TAB_Y, bar_x(t) + bar_w(t) - 1, TAB_Y + TAB_H - 1};
        lv_obj_invalidate_area(view, &a);
    } else {
        lv_obj_invalidate(view);
    }
}

void lvc_tabs_draw(lv_layer_t *l, const lvc_tabs *t, int off) {
    int y = tab_y(), bw = bar_w(t), bx = bar_x(t), w = TAB_W, x0 = bx + TAB_IN, k;
    lv_area_t sa = {bx - 16, y - 16, bx + bw - 1 + 16, y + TAB_H - 1 + 20}, in;
    if (tb.pos >= 256 || !lv_area_intersect(&in, &l->_clip_area, &sa)) return;
    if (tab_cache_valid(t, off)) {
        lvu_put_glass_cached(l, bx, y, bw, TAB_H, TAB_H / 2, 16, 4, lvu_host.light ? 28 : 64, &tb.dsc);
    } else {
        tb.cache_ok = 0; /* lvu_put_glass_2x overwrites tb.buf before any capture */
        if (lvu_put_glass_2x(l, bx, y, bw, TAB_H, TAB_H / 2, lvu_host.light ? 218 : 188, 0, 255, 16, 4,
                             lvu_host.light ? 28 : 64, tab_ensure_buf(bw) ? tb.buf : NULL, &tb.dsc, !tb.pos)) {
            tb.cache_ok = 1;
            tb.cache_n = t->n;
            tb.cache_off = off;
            tb.cache_light = lvu_host.light;
            tb.cache_tinted = lvu_host.tinted;
            tb.cache_accent = lvu_pal.accent;
        }
    }
    lvu_put_fill(l, x0 + (tb.at < 0 ? t->at * 256 : tb.pill) * w / 256, y + TAB_IN, w, TAB_H - 2 * TAB_IN,
                 lvu_pal.pair_down, 255, TAB_H / 2 - TAB_IN);
    for (k = 0; k < t->n; ++k) {
        int x = x0 + k * w, opa = tb.lit == k ? 140 : 255;
        const lv_image_dsc_t *g = lvu_pic_of(t->glyph[k]);
        if (g) lvu_put_image(l, g, x + (w - (int)g->header.w) / 2, y + (TAB_H - (int)g->header.h) / 2, 256, opa);
    }
}

static int tab_hit(const lvc_tabs *t, int x) { return LV_CLAMP(0, (x - bar_x(t) - TAB_IN) / TAB_W, t->n - 1); }

int lvc_tabs_touch(int kind, int x, int y, const lvc_tabs *t) {
    int was = tb.lit;
    if (kind == LVU_DOWN) {
        tb.down = !tb.away && y >= TAB_Y && x >= bar_x(t) && x < bar_x(t) + bar_w(t);
        tb.lit = tb.down ? tab_hit(t, x) : -1;
        return tb.down;
    }
    if (!tb.down) return 0;
    if (lvu_touch_dragged() || y < TAB_Y || tab_hit(t, x) != tb.lit) tb.lit = -1;
    if (kind == LVU_MOVE) return 1;
    tb.down = 0, tb.lit = -1;
    return was >= 0 && y >= TAB_Y && !lvu_touch_dragged() && tab_hit(t, x) == was ? LVC_TABS_HIT + was : 1;
}

int lvc_tabs_step(unsigned dt, const lvc_tabs *t, int off, int end) {
    int pos = tb.pos, pill = tb.pill, by = LV_MAX((int)dt * 256 / TAB_MS, 1), to = t->at * 256;
    off = LV_CLAMP(0, off, end); /* (the spring at an end is no turn) */
    if (tb.at != t->at) { /* another view, at its own place */
        if (tb.at < 0) tb.pill = pill = to;
        tb.at = t->at, tb.away = 0, tb.turn = off;
    }
    if (off <= SG_TITLE_H) {
        tb.away = 0, tb.turn = off;
    } else if (!tb.away) {
        tb.turn = LV_MIN(tb.turn, off);
        if (off - tb.turn > TAB_DOWN && !tb.down) tb.away = 1, tb.turn = off;
    } else {
        tb.turn = LV_MAX(tb.turn, off);
        if (tb.turn - off > TAB_UP) tb.away = 0, tb.turn = off;
    }
    tb.pos = tb.away ? LV_MIN(tb.pos + by, 256) : LV_MAX(tb.pos - by, 0);
    if (tb.pill != to) {
        int d = to - tb.pill, go = d * (int)LV_MIN(dt, 60) / 60;
        tb.pill = LV_ABS(d) < 6 || !go ? to : tb.pill + go;
    }
    if (tb.pos != pos) return 1;
    return tb.pill != pill ? 2 : 0;
}

int lvc_tabs_moving(void) { return tb.pos != (tb.away ? 256 : 0) || (tb.at >= 0 && tb.pill != tb.at * 256); }

void lvc_tabs_box(const lvc_tabs *t, int *x, int *y, int *w, int *h) {
    *x = bar_x(t), *y = tab_y(), *w = bar_w(t), *h = LV_MIN(TAB_H, LVU_H - *y);
    if (tb.pos >= 256 || *h <= 0) *w = 0;
}

int lvc_tabs_reach(lv_area_t *a) {
    lv_area_t b = {LV_MAX(MB_X - TAB_PAD, 0), tab_y() - TAB_PAD, LV_MIN(MB_X + MB_W - 1 + TAB_PAD, LVU_W - 1),
                   LVU_H - 1};
    if (tb.pos >= 256 || a->x1 > b.x2 || a->x2 < b.x1 || a->y1 > b.y2 || a->y2 < b.y1) return 0;
    a->x1 = LV_MIN(a->x1, b.x1), a->y1 = LV_MIN(a->y1, b.y1), a->x2 = LV_MAX(a->x2, b.x2), a->y2 = LV_MAX(a->y2, b.y2);
    return 1;
}
