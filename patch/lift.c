/* A list row lifted by its handle in an Edit mode (patch/lift.h, docs/modules/selmode.md "Reorder").
 *
 * Copyright (c) 2026 Xin. MIT licence (see LICENSE).
 */
#include "offsets.inc"
#include "stock.h"
#include "scroll.h"
#include "common.h"
#include "grid.h"
#include "lift.h"

static m1_lift_t *lf_cur __attribute__((section(".scratch"))); /* the one lift there can be, for the edge timer */

static void *lf_wl __attribute__((section(".scratch"))); /* the page of widget rows being lifted (wl_float) */

static int lf_off(const m1_lift_t *l) { return grid_sv_off(l->sv); }

int m1_lift_zone(void *view, void *e) {
    int pt[2];
    if (!view || !e) return 0;
    grid_ev_local(view, e, pt);
    return pt[0] >= SG_HANDLE_X && pt[0] < SG_HANDLE_X + SG_HANDLE_W;
}

int m1_lift_vrow(const m1_lift_t *l, int r) { return l->on ? r == l->on - 1 ? r : m1_moved(r, l->on - 1, l->slot) : r; }

int m1_lift_row_at(const m1_lift_t *l, int p) {
    int a = l->on - 1, s = l->slot;
    if (!l->on) return p;
    if (p == s) return -1;
    if (a < s && p >= a && p < s) return p + 1;
    if (s < a && p > s && p <= a) return p - 1;
    return p;
}

/* The slot the lifted row's middle is over (clamped to the list). */
static void lf_slot(m1_lift_t *l) {
    int s = l->fy - l->grab + lf_off(l) + l->row / 2 - l->top;
    s = s < 0 ? 0 : s / l->row;
    if (s > l->count - 1) s = l->count - 1;
    l->slot = s;
}

/* Which way the finger asks the list to scroll: -1 near the top, 1 near the select bar, 0 else; and where one tick takes the list (the offset when it is at an end). */
static int lf_edge_dir(const m1_lift_t *l) {
    return l->fy < SG_EDGE ? -1 : l->fy >= GRID_VIEW_H - SG_BAR_H - SG_EDGE ? 1 : 0;
}
static int lf_edge_to(const m1_lift_t *l, int d) {
    int to = lf_off(l) + d * SG_EDGE_STEP;
    return to < 0 ? 0 : to > l->max ? l->max : to;
}

static int lf_on_edge(const void *unused) {
    m1_lift_t *l = lf_cur;
    int d, to;
    (void)unused;
    if (!l) return RET_OK;
    d = l->on ? lf_edge_dir(l) : 0, to = lf_edge_to(l, d);
    if (!d ||
        to ==
            lf_off(
                l)) { /* not near an edge or at the end of the list: the timer ends (a move near the edge starts it again) */
        l->timer = 0;
        return RET_OK;
    }
    widget_set_prop_int(l->sv, "yoffset", to);
    lf_slot(l);
    if (l->moved) l->moved();
    grid_sv_redraw(l->sv);
    return RET_REPEAT;
}

static void lf_edge_arm(m1_lift_t *l) {
    int d = lf_edge_dir(l);
    if (l->timer || !l->on || !d || lf_edge_to(l, d) == lf_off(l)) return;
    l->timer = timer_add(lf_on_edge, (void *)0, SG_EDGE_MS);
}

void m1_lift_start(m1_lift_t *l, int a, void *e) {
    int pt[2];
    if (lf_cur && lf_cur != l) m1_lift_end(lf_cur, 0);
    grid_ev_local(l->view, e, pt);
    l->on = a + 1, l->slot = a, l->grab = pt[1] - (l->top + a * l->row), l->fy = pt[1] - lf_off(l);
    l->slide = widget_get_prop_int(l->sv, "yslidable", 1);
    widget_set_prop_int(l->sv, "yslidable", 0);
    lf_cur = l;
    m1_lift_sv = l->sv;
    widget_grab(l->sv,
                l->view); /* (stock refuses it when the list has another grab: the sliding is off all the same) */
    grid_sv_redraw(l->sv);
}

static void lf_follow(m1_lift_t *l, void *e) {
    int pt[2];
    grid_ev_local(l->view, e, pt);
    l->fy = pt[1] - lf_off(l);
    lf_slot(l);
    grid_sv_redraw(l->sv);
}

void m1_lift_follow(m1_lift_t *l, void *e) {
    if (!l->on || !e) return;
    lf_follow(l, e);
    lf_edge_arm(l);
}

void m1_lift_end(m1_lift_t *l, int repaint) {
    if (!l->on) return;
    l->on = 0;
    m1_timer_stop(&l->timer);
    if (lf_cur == l) lf_cur = (m1_lift_t *)0;
    if (m1_lift_sv == l->sv) m1_lift_sv = (void *)0;
    if (l->sv) {
        widget_ungrab(l->sv, l->view);
        widget_set_prop_int(l->sv, "yslidable", l->slide);
    }
    if (repaint) grid_sv_redraw(l->sv);
}

int m1_lift_drop(m1_lift_t *l, void *e, int *from, int *to) {
    if (!l->on) return 0;
    if (e && l->view) lf_follow(l, e);
    *from = l->on - 1, *to = l->slot;
    m1_lift_end(l, 1);
    return *to != *from;
}

/* ---- a page of widget rows (patch/lift.h m1_wl_t) */

#define WL_TOP POD_EXTRAS_HDR_H /* the first shown row: under the first caption */

static void *wl_find(void *win, const char *base, unsigned i) {
    char name[24];
    snprintf(name, sizeof name, "%s%u", base, i);
    return widget_lookup(win, name, 1);
}

/* A caption (tools/pod_ui.py extras_header): at y or parked, shown or hidden, and never sensitive: a touch on it falls to the list. */
static void wl_header(void *w, int y) {
    widget_move(w, 0, y);
    widget_set_visible(w, 1, 0);
    widget_set_sensitive(w, 0);
}

static int wl_height(const m1_wl_t *wl) { return (wl->single ? 1 : 2) * POD_EXTRAS_HDR_H + (int)wl->total * POD_ROW_H; }

/* The y of the row at position pos: the shown ones under the first caption, the hidden ones under the second. */
static int wl_y(const m1_wl_t *wl, unsigned pos) {
    return WL_TOP + (int)pos * POD_ROW_H + (pos < wl->n ? 0 : POD_EXTRAS_HDR_H);
}

static int wl_open(m1_wl_t *wl, void *win, unsigned total, unsigned single) {
    unsigned i;
    memset(wl, 0, sizeof *wl);
    if (total > M1_WL_MAX) return 0;
    for (i = 0; i < total; i++) {
        wl->row[i] = wl_find(win, "pod_row", i);
        wl->mark[i] = wl_find(win, "pod_mark", i);
        wl->handle[i] = wl_find(win, "pod_handle", i);
        wl->dim[i] = wl_find(win, "pod_dim", i);
        if (!wl->row[i] || !wl->mark[i] || !wl->handle[i] || !wl->dim[i])
            goto bad; /* not our asset: leave it as it is */
    }
    for (i = 0; i < 2 - single; i++) wl->cap[i] = wl_find(win, "pod_hdr", i);
    wl->sv = widget_lookup(win, "pod_scrollview", 1);
    if (!wl->cap[0] || (!single && !wl->cap[1]) || !wl->sv) goto bad;
    wl->win = win;
    wl->total = total;
    wl->single = single;
    if (single) wl->n = total;
    return 1;
bad:
    memset(wl, 0, sizeof *wl);
    return 0;
}

int m1_wl_open(m1_wl_t *wl, void *win, unsigned total) { return wl_open(wl, win, total, 0); }
int m1_wl_open_list(m1_wl_t *wl, void *win, unsigned total) { return wl_open(wl, win, total, 1); }

void m1_wl_layout(m1_wl_t *wl, unsigned focus) {
    unsigned pos, k = 0;
    void *seq[M1_WL_MAX + 2];
    wl_header(wl->cap[0], 0);
    seq[k++] = wl->cap[0];
    for (pos = 0; pos < wl->total; pos++) {
        unsigned id = wl->order[pos];
        int on = wl->single ? (int)(wl->on_bits >> id & 1) : pos < wl->n;
        if (!wl->single && pos == wl->n) {
            wl_header(wl->cap[1], WL_TOP + (int)wl->n * POD_ROW_H);
            seq[k++] = wl->cap[1];
        }
        widget_move(wl->row[id], 0, wl_y(wl, pos));
        image_base_set_image(wl->mark[id], on ? "selected" : "unselect");
        widget_set_visible(wl->handle[id], pos < wl->n, 0); /* a picture only: never a touch target */
        widget_set_sensitive(wl->handle[id], 0);
        widget_set_visible(wl->dim[id], !on, 0);
        widget_set_sensitive(wl->dim[id], 0);
        seq[k++] = wl->row[id];
    }
    if (!wl->single && wl->n == wl->total) { /* every row shown: the second caption sits at the end */
        wl_header(wl->cap[1], WL_TOP + (int)wl->total * POD_ROW_H);
        seq[k++] = wl->cap[1];
    }
    for (pos = 0; pos < k; pos++) widget_restack(seq[pos], pos); /* the children in page order: a relayout keeps it */
    {
        int vh = widget_get_prop_int(wl->sv, "h", 0), off = widget_get_prop_int(wl->sv, "yoffset", 0), top = 0,
            max = wl_height(wl) - vh;
        widget_set_prop_int(wl->sv, "virtual_h", wl_height(wl));
        if (focus < wl->total)
            for (pos = 0; pos < wl->total; pos++)
                if (wl->order[pos] == focus) top = wl_y(wl, pos);
        if (vh > 0) {
            if (focus < wl->total) {
                if (top < off) off = top;
                if (top + POD_ROW_H > off + vh) off = top + POD_ROW_H - vh;
            }
            if (off > max) off = max;
            if (off < 0) off = 0;
            widget_set_prop_int(wl->sv, "yoffset", off);
        }
    }
    widget_invalidate_force(wl->win, (void *)0);
}

/* The lift: the rows are widgets, so the page places them (wl_float) after every move of the finger and every tick of the edge timer; the lifted row is in its pressed look
 * (the stock row's own press: #242426, SG_FLOAT_BG) and the last child, over the others. */
static void wl_float(void) {
    m1_wl_t *wl = (m1_wl_t *)lf_wl;
    m1_lift_t *l;
    int a, p;
    if (!wl) return;
    l = &wl->lift;
    a = l->on - 1;
    if (!l->on) return;
    if (!wl->raised) {
        widget_restack(wl->row[wl->order[a]], wl->total + 1);
        wl->raised = 1;
    }
    for (p = 0; p < (int)wl->n; p++)
        widget_move(wl->row[wl->order[p]], 0,
                    p == a ? m1_lift_y(l) + grid_sv_off(wl->sv) : l->top + m1_lift_vrow(l, p) * POD_ROW_H);
    widget_invalidate_force(wl->win, (void *)0);
}

/* The lift is over: every row back in its place, the lifted one in its normal look. */
static void wl_over(m1_wl_t *wl, unsigned id) {
    widget_set_state(wl->row[id], "normal");
    m1_wl_layout(wl, 255);
}

static void wl_start(m1_wl_t *wl, unsigned id, void *e) {
    unsigned a;
    int max = wl_height(wl) - widget_get_prop_int(wl->sv, "h", 0);
    for (a = 0; a < wl->n && wl->order[a] != id; a++) {
    }
    wl->lift.sv = wl->sv, wl->lift.view = wl->cap[0];
    wl->lift.row = POD_ROW_H, wl->lift.top = WL_TOP, wl->lift.count = (int)wl->n, wl->lift.max = max < 0 ? 0 : max;
    wl->lift.moved = wl_float;
    wl->raised = 0;
    wl->skip = id + 1;
    lf_wl = wl;
    m1_lift_start(&wl->lift, (int)a, e);
}

/* The lifted touch (the scroll_view's own events): a move, the release, an abort. */
static int wl_on_move(void *ctx, void *e) {
    m1_wl_t *wl = ctx;
    if (wl->lift.on) {
        m1_lift_follow(&wl->lift, e);
        wl_float();
    }
    return RET_OK;
}

static int wl_on_up(void *ctx, void *e) {
    m1_wl_t *wl = ctx;
    int from, to;
    unsigned id;
    if (!wl->lift.on) return RET_OK;
    id = wl->order[wl->lift.on - 1];
    if (m1_lift_drop(&wl->lift, e, &from, &to)) {
        if (wl->reorder(from, to)) {
            widget_set_state(wl->row[id], "normal");
            return RET_OK;
        }
    }
    wl_over(wl, id); /* released where it was, or a save that did not run: the row is back */
    return RET_OK;
}

static int wl_on_abort(void *ctx, void *e) {
    m1_wl_t *wl = ctx;
    unsigned id;
    (void)e;
    if (!wl->lift.on) return RET_OK;
    id = wl->order[wl->lift.on - 1];
    m1_lift_end(&wl->lift, 0);
    wl_over(wl, id);
    return RET_OK;
}

/* The row's pointer DOWN: in a shown row's handle zone the row lifts at once. */
static int wl_on_touch(void *ctx, void *e) {
    struct m1_wl *wl = *(struct m1_wl **)ctx;
    unsigned id = ((unsigned *)ctx)[1], pos;
    wl->skip = 0;
    for (pos = 0; pos < wl->n && wl->order[pos] != id; pos++) {
    }
    if (e && pos < wl->n && m1_lift_zone(wl->cap[0], e)) wl_start(wl, id, e);
    return RET_OK;
}

/* A tap on the row (anywhere on it). The click of a press that lifted the row is none. */
static int wl_on_row(void *ctx, void *e) {
    struct m1_wl *wl = *(struct m1_wl **)ctx;
    unsigned id = ((unsigned *)ctx)[1];
    (void)e;
    if (wl->skip == id + 1) {
        wl->skip = 0;
        return RET_OK;
    }
    wl->toggle(id);
    return RET_OK;
}

static int wl_on_destroy(void *ctx, void *e) {
    m1_wl_t *wl = ctx;
    (void)e;
    m1_lift_end(&wl->lift, 0);
    if (lf_wl == wl) lf_wl = 0;
    memset(wl, 0, sizeof *wl);
    return RET_OK;
}

void m1_wl_bind(m1_wl_t *wl) {
    unsigned i;
    for (i = 0; i < wl->total; i++) {
        wl->bind[i].wl = wl, wl->bind[i].id = i;
        widget_on(wl->row[i], EVT_CLICK, wl_on_row, &wl->bind[i]);
        widget_on(wl->row[i], EVT_POINTER_DOWN, wl_on_touch, &wl->bind[i]);
    }
    /* The lift's moves, release and abort are the list's own events: stock's DOWN grabs the row it began on (so m1_lift_start's grab is refused) and that row takes no move once the finger is outside it,
     * while the scroll_view's own emitter gets every one. */
    widget_on(wl->sv, EVT_POINTER_MOVE, wl_on_move, wl);
    widget_on(wl->sv, EVT_POINTER_UP, wl_on_up, wl);
    widget_on(wl->sv, EVT_POINTER_ABORT, wl_on_abort, wl);
    widget_on(wl->win, EVT_DESTROY, wl_on_destroy, wl);
}
