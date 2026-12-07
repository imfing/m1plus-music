/* A list row lifted by its handle in an Edit mode (patch/lift.c, docs/modules/selmode.md "Reorder"): a playlist's songs (patch/songs.c) Radio's My Stations (patch/radiopage.c) and, with widget rows, the Main Menu page (patch/menu.c). The press in the
 * handle's zone lifts the row at once; it follows the finger, the others close up around its slot, a finger near the list's top or the select bar scrolls the list on a timer. The page paints the
 * rows (m1_lift_vrow / m1_lift_row_at, m1_lift_y) and writes the new order at the drop.
 *
 * Copyright (c) 2026 Xin. MIT licence (see LICENSE).
 */
#pragma once

typedef struct {
    void *sv, *view; /* the list and its content view */
    int row, top, count,
        max; /* the rows' pitch, row 0's content y, the rows, the list's largest offset: all set by the page before m1_lift_start */
    int on; /* the lifted row + 1 (0: none) */
    int slot, grab, fy,
        slide; /* the slot the row would land in, the finger's offset on the row's top, the finger's y in the window (the list's top 0), the list's yslidable before */
    unsigned timer; /* the auto-scroll near the list's top or the select bar */
    void (*moved)(
        void); /* optional: called after the edge timer scrolled the list (a page of widget rows places them; the painted lists leave it 0) */
} m1_lift_t;

/* Where row r is once row `from` has moved to `to` (the rows between shift by one). */
static inline int m1_moved(int r, int from, int to) {
    if (r == from) return to;
    if (from < to && r > from && r <= to) return r - 1;
    if (to < from && r >= to && r < from) return r + 1;
    return r;
}

/* The press or release e (in view) is in the handle's zone, x SG_HANDLE_X .. + SG_HANDLE_W. */
int m1_lift_zone(void *view, void *e);
/* The press e on row a's handle: the row lifts, the touch is grabbed at the list and the list's sliding goes off (m1_lift_sv keeps it off, patch/scroll.c). */
void m1_lift_start(m1_lift_t *l, int a, void *e);
/* A move: the row follows the finger, the slot under its middle, the edge timer when the finger is near an edge. */
void m1_lift_follow(m1_lift_t *l, void *e);
/* The release (e may be NULL): the slot under it, the lift over. 1 when the row landed in another slot: *from the row, *to the slot. */
int m1_lift_drop(m1_lift_t *l, void *e, int *from, int *to);
/* The lift is let go, nothing moved: the timer removed, the touch released, the list slides again. Safe at any time. */
void m1_lift_end(m1_lift_t *l, int repaint);
/* The position row r is shown at (the lifted row's own is the slot, drawn empty), and the row shown at position p (-1: the empty slot). */
int m1_lift_vrow(const m1_lift_t *l, int r);
int m1_lift_row_at(const m1_lift_t *l, int p);
/* The lifted row's top in the window. */
static inline int m1_lift_y(const m1_lift_t *l) { return l->fy - l->grab; }

/* A page of widget rows edited in place (the Main Menu page, patch/menu.c; Settings > Control Center, patch/pulldown.c): the rows pod_row<i> with their select mark pod_mark<i>, handle
 * pod_handle<i> and veil pod_dim<i>, under the captions pod_hdr0 (shown) / pod_hdr1 (hidden). The page keeps the order (order[0..n) shown, then the hidden ones, ids < total) and
 * the two callbacks that change and save it; the shared code lays the rows out, lifts a shown row by its handle and calls reorder at the drop, toggle on a tap. */
#define M1_WL_MAX 32
typedef struct m1_wl {
    void *row[M1_WL_MAX], *mark[M1_WL_MAX], *handle[M1_WL_MAX], *dim[M1_WL_MAX], *cap[2], *win,
        *sv; /* cap[0] is also the lift's view: it stays at y 0 */
    unsigned char order[M1_WL_MAX];
    unsigned n, total; /* the shown rows, every row */
    unsigned single,
        on_bits; /* single list (m1_wl_open_list): one caption, every row in the group (n == total, every handle shown), the marks and veils by bit id of on_bits */
    unsigned skip; /* tile id + 1 of the row whose press began a lift: its click does nothing */
    int raised; /* the lifted row is the last child (it paints over the others) */
    m1_lift_t lift;
    int (*reorder)(
        int from,
        int to); /* the shown row at position from goes to position to; saved; 1 when it saved (the page then lays out) */
    void (*toggle)(unsigned id); /* a tap on the row */
    struct {
        struct m1_wl *wl;
        unsigned id;
    } bind[M1_WL_MAX];
} m1_wl_t;

/* Find the page's widgets (0: not our asset, *wl cleared). The page then fills order / n and calls m1_wl_layout and m1_wl_bind. */
int m1_wl_open(m1_wl_t *wl, void *win, unsigned total);
/* The same for a single list: one caption pod_hdr0, every row in its group; a row that is off stays in place and keeps its handle (the page sets on_bits and calls m1_wl_layout). */
int m1_wl_open_list(m1_wl_t *wl, void *win, unsigned total);
/* Arrange the rows from order[]: y, mark, handle, veil, the captions; keep the row of item `focus` (255: none) in the window; repaint. */
void m1_wl_layout(m1_wl_t *wl, unsigned focus);
/* Bind taps, the lift's touch events and the destroy (which ends the lift and clears *wl). */
void m1_wl_bind(m1_wl_t *wl);
