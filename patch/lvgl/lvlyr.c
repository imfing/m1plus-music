/* The lyrics of the LVGL Now Playing page: its second side (docs/modules/lvgl-player.md "Now Playing"). patch/lvlyr.c is the stock
 * side, patch/lvgl/lvnow.c the page.
 *
 * Copyright (c) 2026 Xin. MIT licence (see LICENSE). Uses LVGL (https://github.com/lvgl/lvgl, MIT, Copyright (c) LVGL Kft).
 *
 * The stock-drawn lyrics page (patch/lyrics.c, docs/modules/lyrics.md) again, by its numbers (LY_*) and with its own
 * breaking, spring and opacities, drawn in the root's draw event: only the lines in view cost anything. A line's place is
 * the heights of those above it less `s`, the scroll: the anchored line's place while the lines follow the song, the
 * finger's (lvu_scroll) while it browses. A move to another line leaves each line where it was on the screen and lets a
 * spring bring it, each a little after the one before.
 */
#include "lvcore.h"
#include "src/misc/lv_area_private.h" /* lv_area_intersect */
#include "src/misc/lv_text_private.h" /* lv_text_get_next_line */

#define W_TEXT LY_W
#define NEAR (LY_POOL / 2) /* lines laid out either side of the middle one */
#define DOT_MS LY_DOT_MS
#define NT_PX 16 /* spoken-audio show notes on side 1 */
#define NT_PITCH 22
#define NT_PGAP 10
#define NT_W (LVU_W - 2 * LYV_X)
#define NT_FADE 16
#define NT_TOP 12
#define NT_FOOT 16

static struct {
    const lvn_model *m;
    unsigned gen;
    int done; /* lines broken into rows */
    int top[LY_MAX + 1]; /* a line's place: the heights of those above it */
    lvu_scroll s; /* off: s less smin */
    int smin, drawn; /* s with the first line anchored; the offset last drawn */
    int base, cur, pad, fresh, browse; /* the line followed (-1: follow anew), the song's, the intro dots' room */
    int mv[LY_POOL], o0[LY_POOL]; /* per slot: the line, what its spring started from ... */
    unsigned ts[LY_POOL]; /* ... and when */
    int gd, gcur; /* the latest move: its distance and its line */
    unsigned gt, now, touch_at, hold_until, dot_at;
    int h; /* the view's height */
    int ms, hold, down, tapok, find,
        dirty; /* the position; a tap's seek is on its way; a finger; on the link; redraw */
    int swept, segs; /* the timed line laid out below, plus one (0 none), and its pieces, a row each */
    struct {
        int t0, t1;
        short x0, x1, row;
    } seg[LY_WORDS + LY_LINES_MAX];
    short row_w[LY_LINES_MAX], sung[LY_LINES_MAX]; /* its rows' widths, and how far each is sung */
    unsigned sung_at;
    lv_area_t box; /* what lyv_step's 2 asks to draw again */
    unsigned char dop[3];
    const char *nt_src; /* spoken-audio notes last measured */
    unsigned nt_gen;
    int nt_h; /* their total height */
} lyv;

#define L (&lyv.m->ly)
static int is_spoken(void) { return lyv.m && (lyv.m->kind == LVN_PODCAST || lyv.m->kind == LVN_BOOK); }

/* Walk spoken-audio notes paragraph by paragraph, measuring or drawing lines inside the clip area. */
static int nt_walk(lv_layer_t *l, const char *s, int x, int y0, float a) {
    lv_text_attributes_t t = {0};
    const char *p = s;
    int at = NT_TOP;
    char line[256];
    if (!s || !*s) return 0;
    t.max_width = NT_W;
    while (*p) {
        const char *nl = lv_strchr(p, '\n');
        unsigned plen = nl ? (unsigned)(nl - p) : (unsigned)lv_strlen(p);
        unsigned pos = 0;
        if (at > NT_TOP) at += NT_PGAP;
        while (pos < plen) {
            unsigned n = lv_text_get_next_line(p + pos, plen - pos, lvu_font_of(NT_PX), NULL, &t);
            if (!n) break;
            if (l) {
                int rel = at - lyv.s.off, mid = rel + NT_PITCH / 2;
                int e = LV_CLAMP(0, LV_MIN(mid, lyv.h - mid), NT_FADE);
                int op = (int)(a * (float)(e * 255 / NT_FADE));
                if (op && rel + NT_PITCH > 0 && rel < lyv.h) {
                    unsigned k = LV_MIN(n, sizeof line - 1);
                    lv_memcpy(line, p + pos, k);
                    while (k && (line[k - 1] == ' ' || line[k - 1] == '\r')) --k;
                    line[k] = 0;
                    lvu_put_text(l, line, x, y0 + rel, NT_W, NT_PITCH, NT_PX,
                                 (lvu_host.light ? 0x222226u : 0xE6E6E6u) | (unsigned)(255 - op) << 24,
                                 LV_TEXT_ALIGN_LEFT, 1);
                }
            }
            pos += n, at += NT_PITCH;
        }
        p = nl ? nl + 1 : p + plen;
    }
    return at + NT_FOOT;
}

static void nt_fit(void) {
    if (lyv.nt_gen == L->gen && lyv.nt_src == lyv.m->notes && lyv.nt_h >= 0) return;
    lyv.nt_gen = L->gen, lyv.nt_src = lyv.m->notes;
    lyv.nt_h = nt_walk(NULL, lyv.nt_src, 0, 0, 0);
    lyv.s.view = lyv.h, lyv.s.end = LV_MAX(0, lyv.nt_h - lyv.h);
    lvu_scroll_to(&lyv.s, 0);
}

void lyv_reset(const lvn_model *m) {
    lv_memzero(&lyv, sizeof lyv);
    lyv.m = m, lyv.gen = m->ly.gen - 1, lyv.fresh = 1, lyv.h = LYV_H, lyv.nt_h = -1;
    lvu_bold_font(m->ly.glyph);
}

static void restart(void) { /* other lines, or another size */
    int i, h = lyv.h;
    const lvn_model *m = lyv.m;
    lv_memzero(&lyv, sizeof lyv);
    lyv.m = m, lyv.gen = m->ly.gen;
    lyv.cur = -1, lyv.base = -1, lyv.fresh = 1;
    for (i = 0; i < LY_POOL; ++i) lyv.mv[i] = -1;
    lyv.s.view = lyv.h = h;
}

void lyv_height(int h) { lyv.s.view = lyv.h = h, lyv.dirty = 1; }
int lyv_bottom(void) { return LYV_Y + lyv.h; }

static unsigned px_of(const lvn_line *n) { return (unsigned)L->font | (n->bold ? LVU_BOLD : 0); }

static int span(void *ctx, const char *s, int n) {
    char t[LY_BUF];
    lv_memcpy(t, s, (size_t)n);
    t[n] = 0;
    return lvu_text_w(t, *(unsigned *)ctx);
}

static int ready(void) { return lyv.gen == L->gen && L->count && lyv.done == L->count; }

/* Up to `upto` lines get their rows; with the last, the scroll its range. */
static void lay_out(int upto) {
    for (; lyv.done < L->count && lyv.done < upto; ++lyv.done) {
        lvn_line *n = &L->line[lyv.done];
        const char *t = L->text + n->at;
        unsigned px;
        int rows;
        n->bold = (unsigned char)(L->bold_font && L->latin(t));
        px = px_of(n);
        lv_memzero(n->brk, sizeof n->brk);
        rows = L->split(t, n->brk, span, &px);
        n->rows = (unsigned char)(rows < 1 ? 1 : rows);
        lyv.top[lyv.done + 1] = lyv.top[lyv.done] + n->rows * L->pitch + L->gap;
    }
}

static int anchor(int i) {
    int a = lyv.h - LY_ANCHOR_ROOM - L->pitch - (lyv.top[i + 1] - lyv.top[i]);
    if (L->plain) return LY_FADE - L->pitch / 2;
    return a >= LYV_ANCHOR ? LYV_ANCHOR : a < LY_ANCHOR_MIN ? LY_ANCHOR_MIN : a;
}
static int target(int i) { return lyv.top[i] - anchor(i); }
static int s_now(void) { return lyv.smin + lyv.s.off; }

/* The furthest the finger takes them: the last line at its anchor; unsynced lines until it is whole above the fade. */
static void range(void) {
    int last = L->count - 1, max, lim;
    lyv.smin = target(0);
    if (L->plain) {
        lim = LV_MIN(lyv.h - LY_FADE - L->pitch / 2, lyv.h - LY_ANCHOR_ROOM - L->line[last].rows * L->pitch);
        max = lyv.top[last] - lim;
    } else
        max = target(last);
    lyv.s.end = LV_MAX(0, max - lyv.smin);
}

/* The line nearest its anchor at scroll s. */
static int nearest(int s) {
    int a = 0, b = L->count - 1;
    while (a < b) {
        int m = (a + b) / 2;
        if (target(m) < s)
            a = m + 1;
        else
            b = m;
    }
    return a > 0 && s - target(a - 1) < target(a) - s ? a - 1 : a;
}

static int gap_ms(void) { /* the intro the dots fill */
    int t = L->count && !L->plain && lyv.cur < 0 ? L->line[0].ms : 0;
    return t >= LY_DOT_MIN_S * 1000 && t < 10000000 ? t : 0;
}
static int want_pad(void) { return gap_ms() ? L->pitch + L->gap : 0; }

static int off_of(int slot) { return L->spring(lyv.o0[slot], (int)(lyv.now - lyv.ts[slot])); }

static int springs(void) {
    int k;
    for (k = 0; k < LY_POOL; ++k)
        if (lyv.mv[k] >= 0 && lyv.o0[k] && (int)(lyv.now - lyv.ts[k]) < LY_SPRING_MS) return 1;
    return 0;
}

/* Line nb goes to its anchor: every line stays where it is and springs there; a long way, or new lines, at once. */
static void follow(int nb) {
    int npad = want_pad(), to = target(nb), d = to - s_now() + lyv.pad - npad, from = nearest(s_now()), k;
    if (lyv.fresh || LV_ABS(nb - from) > LY_SNAP_LINES) {
        for (k = 0; k < LY_POOL; ++k) lyv.o0[k] = 0;
        lyv.gd = 0;
    } else {
        for (k = 0; k < LY_POOL; ++k)
            if (lyv.mv[k] >= 0) {
                lyv.o0[k] = LV_CLAMP(-4 * LY_VIEW_H, off_of(k) + d, 4 * LY_VIEW_H);
                lyv.ts[k] = lyv.now + (unsigned)L->delay(lyv.mv[k], nb);
            }
        lyv.gd = d, lyv.gt = lyv.now, lyv.gcur = nb;
    }
    lyv.base = nb, lyv.pad = npad, lyv.fresh = 0;
    lyv.s.coast = 0, lyv.s.v = 0;
    lyv.s.off = to - lyv.smin, lyv.s.pos = (float)lyv.s.off;
}

static int middle(void) { return lyv.browse || lyv.base < 0 ? nearest(s_now()) : lyv.base; }

/* The lines round the middle take their slots; one new to its slot moves with the latest move. */
static void slots(void) {
    int i, mid = middle(), hi = LV_MIN(mid + NEAR, L->count - 1);
    for (i = LV_MAX(mid - NEAR + 1, 0); i <= hi; ++i) {
        int k = i % LY_POOL;
        if (lyv.mv[k] == i) continue;
        lyv.o0[k] = lyv.gd, lyv.ts[k] = lyv.gt + (unsigned)L->delay(i, lyv.gcur), lyv.mv[k] = i;
    }
}

/* Where line i is in the view now. */
static int line_y(int i) {
    int k = i % LY_POOL;
    return lyv.top[i] - s_now() + lyv.pad + (lyv.mv[k] == i ? off_of(k) : 0);
}

/* The pieces of line i as its rows have them: where each starts and ends, one over two rows in two parts. */
static void sweep_lay(int i) {
    const lvn_line *n = &L->line[i];
    const char *t = L->text + n->at;
    int r, k, from = 0, len = (int)lv_strlen(t), cut = n->rows > 1 ? n->brk[LY_LINES_MAX - 1] : 0;
    unsigned px = px_of(n);
    lyv.swept = i + 1, lyv.segs = 0;
    for (r = 0; r < n->rows; ++r) {
        int end = r < n->rows - 1 ? n->brk[r] : cut ? cut : len;
        lyv.row_w[r] = (short)(span(&px, t + from, end - from) + (cut && end == cut ? lvu_text_w(LY_MARK, px) : 0));
        for (k = 0; k < n->words && lyv.segs < LY_WORDS + LY_LINES_MAX; ++k) {
            const lvn_word *w = &L->word[n->word + (unsigned)k];
            int a = LV_MAX(w->at, from), b = LV_MIN(w->end, end), all = w->end - w->at, dt = w->t1 - w->t0;
            if (a >= b) continue;
            lyv.seg[lyv.segs].t0 = w->t0 + dt * (a - w->at) / all;
            lyv.seg[lyv.segs].t1 = w->t0 + dt * (b - w->at) / all;
            lyv.seg[lyv.segs].x0 = (short)span(&px, t + from, a - from);
            lyv.seg[lyv.segs].x1 = b == end ? lyv.row_w[r] : (short)span(&px, t + from, b - from);
            lyv.seg[lyv.segs++].row = (short)r;
        }
        from = end + (t[end] == ' ');
    }
}

/* How far the current line is sung. 1: further, or less, than drawn; its box is what has changed. */
static int sweep(void) {
    int k, r, far = 0, x0 = LVU_W, x1 = 0, r0 = LY_LINES_MAX, r1 = 0, top;
    short to[LY_LINES_MAX] = {0};
    if (lyv.cur < 0 || !L->line[lyv.cur].words) return 0;
    if (lyv.swept != lyv.cur + 1) sweep_lay(lyv.cur), lv_memzero(lyv.sung, sizeof lyv.sung);
    for (k = 0; k < lyv.segs; ++k) {
        int t0 = lyv.seg[k].t0, t1 = lyv.seg[k].t1, a = lyv.seg[k].x0, b = lyv.seg[k].x1;
        if (lyv.ms < t0) continue;
        if (lyv.ms < t1) b = a + (b - a) * (lyv.ms - t0) / (t1 - t0);
        r = lyv.seg[k].row;
        to[r] = (short)LV_MAX(to[r], b), far = LV_MAX(far, r);
    }
    for (r = 0; r < L->line[lyv.cur].rows; ++r) {
        if (r < far) to[r] = lyv.row_w[r];
        if (to[r] == lyv.sung[r]) continue;
        x0 = LV_MIN(x0, LV_MIN(to[r], lyv.sung[r])), x1 = LV_MAX(x1, LV_MAX(to[r], lyv.sung[r]));
        r0 = LV_MIN(r0, r), r1 = r + 1, lyv.sung[r] = to[r];
    }
    if (!r1) return 0;
    top = LYV_Y + line_y(lyv.cur);
    lv_area_set(&lyv.box, LYV_X + x0 - LY_SOFT, LV_MAX(top + r0 * L->pitch - 4, LYV_Y), LYV_X + x1 + LY_SOFT,
                LV_MIN(top + r1 * L->pitch + 3, lyv_bottom() - 1));
    return 1;
}

const lv_area_t *lyv_box(void) { return &lyv.box; }

int lyv_step(unsigned dt, int shown) {
    int changed = 0, i, cur, len, off;
    if (!lyv.m) return 0;
    if (is_spoken()) {
        if (!shown) {
            lvu_scroll_to(&lyv.s, 0);
            return 0;
        }
        nt_fit();
        lvu_scroll_step(&lyv.s, dt);
        changed = lyv.s.off != lyv.drawn || lyv.dirty;
        lyv.drawn = lyv.s.off, lyv.dirty = 0;
        return changed;
    }
    lyv.now = lvu_host.now_ms();
    if (lyv.gen != L->gen) restart(), lyv.now = lvu_host.now_ms(), changed = 1;
    if (!L->count) return changed;
    if (lyv.done < L->count) {
        lay_out(shown ? L->count : lyv.done + 2);
        if (lyv.done < L->count) return changed;
    }
    if (!shown) { /* out of sight the song goes its way: the next look takes its place at once */
        lyv.fresh = 1, lyv.base = -1, lyv.browse = lyv.hold = 0, lyv.s.coast = 0;
        return changed;
    }
    range();
    if (lyv.hold && (int)(lyv.now - lyv.hold_until) >= 0) lyv.hold = 0;
    if (lyv.hold == 2)
        lyv.hold = 1; /* LVN_SEEK has not run on the stock side yet: keep tap()'s ms for this frame */
    else
        lyv.ms = L->plain ? -1 : L->ms();
    if (!lyv.hold && lyv.ms >= 0) {
        cur = -1;
        for (i = 0; i < L->count && L->line[i].ms <= lyv.ms; ++i) cur = i;
        if (cur != lyv.cur) lyv.cur = cur, changed = 1;
    }
    lvu_scroll_step(&lyv.s, dt);
    if (lyv.s.coast) lyv.touch_at = lyv.now;
    if (lyv.browse && !lyv.down && !lyv.s.coast && (int)(lyv.now - lyv.touch_at) >= LY_IDLE_MS) {
        lyv.browse = 0, changed = 1;
        if (!L->plain) lyv.base = -1;
    }
    if (lyv.browse) {
        int np = want_pad(); /* the dots' room comes or goes without moving the lines */
        if (np != lyv.pad) lyv.s.off += np - lyv.pad, lyv.s.pos = (float)lyv.s.off, lyv.pad = np;
    } else if (!lyv.down) {
        int nb = L->plain ? 0 : LV_MAX(lyv.cur, 0);
        if (nb != lyv.base || want_pad() != lyv.pad) follow(nb), changed = 1;
    }
    slots();
    len = gap_ms();
    if (len || lyv.dop[0] || lyv.dop[1] || lyv.dop[2]) {
        int due = !len || lyv.now - lyv.dot_at >= DOT_MS;
        for (i = 0; i < 3 && due; ++i) {
            unsigned op = len ? L->dot_op(i, lyv.ms, len) : 0;
            if (op != lyv.dop[i]) lyv.dop[i] = (unsigned char)op, changed = 1, lyv.dot_at = lyv.now;
        }
    }
    off = lyv.s.off;
    if (off != lyv.drawn || lyv.dirty || springs()) changed = 1;
    lyv.drawn = off, lyv.dirty = 0;
    if ((changed || lyv.now - lyv.sung_at >= LY_FRAME_MS) && sweep()) {
        lyv.sung_at = lyv.now;
        if (!changed && lyv.box.y1 <= lyv.box.y2) return 2;
    }
    return changed;
}

int lyv_coasting(void) { return lyv.m && (lyv.s.coast || lyv.s.drag); }

int lyv_moving(void) {
    if (!lyv.m) return 0;
    if (is_spoken()) return lyv.s.coast || lyv.s.drag;
    if (!ready()) return 0;
    lyv.now = lvu_host.now_ms();
    return lyv.s.coast || lyv.s.drag || springs();
}

/* ---------------------------------------------------------------------------
 * Drawing.
 */
static int edge(int y, int rows) { /* ly_edge: the row nearest an edge, by its middle */
    int top = y + rows * L->pitch - L->pitch / 2, bot = lyv.h - (y + L->pitch / 2), e = LV_MIN(top, bot);
    return e <= 0 ? 0 : e >= LY_FADE ? 255 : e * 255 / LY_FADE;
}

static void put_link(lv_layer_t *l, int x, int y, float a) {
    unsigned grey = LVU_NP_SUB | (unsigned)(255 - (int)(a * 255)) << 24;
    int w = lvu_text_w(L->find_word, 16);
    w = LV_MIN(w, LY_FIND_W - 2 * LY_FIND_PAD);
    lvu_put_text(l, L->find_word, x + LY_FIND_X, y + LY_FIND_Y, LY_FIND_W, LY_FIND_H, 16, grey, LV_TEXT_ALIGN_CENTER,
                 1);
    lvu_put_fill(l, x + LY_FIND_X + (LY_FIND_W - w) / 2, y + LY_FIND_Y + LY_FIND_LINE_Y, w, 1, LVU_NP_SUB,
                 (int)(a * 255), 0);
}

/* Columns x0 .. x1 of a row of text. */
static void put_part(lv_layer_t *l, const char *row, int x, int y, int x0, int x1, unsigned px, int op) {
    lv_area_t was = l->_clip_area, c = {x + x0, was.y1, x + x1 - 1, was.y2};
    if (x0 < x1 && op > 0 && lv_area_intersect(&l->_clip_area, &was, &c))
        lvu_put_text(l, row, x, y, W_TEXT + 8, L->pitch, px, LVU_NP_FG | (unsigned)(255 - op) << 24, LV_TEXT_ALIGN_LEFT,
                     1);
    l->_clip_area = was;
}

/* Row k of the line that is sung, `op` strong: white up to where it is sung, dim after it, the edge between them soft. */
static void put_sung(lv_layer_t *l, const char *row, int k, int x, int y, unsigned px, int op) {
    int at = lyv.sung[k], w = lyv.row_w[k], soft, i, s;
    int dim = op * (lyv.browse ? LY_BROWSE_OP : (int)L->opacity(1)) / 255;
    if (at <= 0 || at >= w) {
        int o = at <= 0 ? dim : op;
        if (o > 0)
            lvu_put_text(l, row, x, y, W_TEXT + 8, L->pitch, px, LVU_NP_FG | (unsigned)(255 - o) << 24,
                         LV_TEXT_ALIGN_LEFT, 1);
        return;
    }
    soft = LV_MIN(LV_MIN(at, w - at), LY_SOFT);
    put_part(l, row, x, y, -4, at - soft, px, op);
    for (i = -soft; i < soft; i = s) {
        s = LV_MIN(i + 3, soft);
        put_part(l, row, x, y, at + i, at + s, px, op - (op - dim) * (i + s + 2 * soft) / (4 * soft));
    }
    put_part(l, row, x, y, at + soft, W_TEXT + 8, px, dim);
}

static void put_line(lv_layer_t *l, int i, int x, int y, int at, int op, float a) {
    const lvn_line *n = &L->line[i];
    char out[LY_OUT], *row = out, *end;
    int k;
    L->join(L->text + n->at, n->brk, n->rows, out);
    for (k = 0; row; ++k, row = end) {
        int rop;
        end = lv_strchr(row, '\n');
        if (end) *end++ = 0;
        rop = (int)((float)(op * edge(at + k * L->pitch, 1) / 255) * a);
        if (rop && n->words && i == lyv.cur && lyv.swept == i + 1)
            put_sung(l, row, k, x, y + k * L->pitch, px_of(n), rop);
        else if (rop)
            lvu_put_text(l, row, x, y + k * L->pitch, W_TEXT + 8, L->pitch, px_of(n),
                         LVU_NP_FG | (unsigned)(255 - rop) << 24, LV_TEXT_ALIGN_LEFT, 1);
    }
}

void lyv_draw(lv_layer_t *l, int x, int y, float a) {
    lv_area_t was, box = {0, y + LYV_Y, LVU_W - 1, y + lyv_bottom() - 1};
    int i, k, mid, hi, len;
    if (!lyv.m) return;
    if (is_spoken()) {
        nt_fit();
        if (!lyv.nt_src || !*lyv.nt_src) {
            if (lyv.m->notes_none)
                lvu_put_text(l, lyv.m->notes_none, x, y + 28 + (LY_VIEW_H - 28) / 2, LVU_W, 28, 18,
                             LVU_NP_SUB | (unsigned)(255 - (int)(a * 255)) << 24, LV_TEXT_ALIGN_CENTER, 1);
            return;
        }
        was = l->_clip_area;
        if (lv_area_intersect(&l->_clip_area, &was, &box)) nt_walk(l, lyv.nt_src, x + LYV_X, y + LYV_Y, a);
        l->_clip_area = was;
        return;
    }
    if (lyv.gen != L->gen) return;
    if (!L->count) {
        if (!L->ready) return;
        lvu_put_text(l, L->none, x, y + 28 + (LY_VIEW_H - 28) / 2, LVU_W, 28, 18,
                     LVU_NP_SUB | (unsigned)(255 - (int)(a * 255)) << 24, LV_TEXT_ALIGN_CENTER, 1);
        if (L->find) put_link(l, x, y, a);
        return;
    }
    if (!ready() || lyv.base < 0) return;
    was = l->_clip_area;
    if (!lv_area_intersect(&l->_clip_area, &was, &box)) {
        l->_clip_area = was;
        return;
    }
    mid = middle(), hi = LV_MIN(mid + NEAR, L->count - 1);
    for (i = LV_MAX(mid - NEAR + 1, 0); i <= hi; ++i) {
        const lvn_line *n = &L->line[i];
        int at = line_y(i), top = y + LYV_Y + at, op;
        if (at + n->rows * L->pitch <= 0 || at >= lyv.h || top > l->_clip_area.y2 ||
            top + n->rows * L->pitch <= l->_clip_area.y1)
            continue;
        op = L->plain     ? 255
             : lyv.browse ? (i == lyv.cur ? 255 : LY_BROWSE_OP)
                          : (int)L->opacity(i - (lyv.cur < 0 ? -1 : lyv.cur));
        if (op) put_line(l, i, x + LYV_X, top, at, op, a);
    }
    len = gap_ms();
    if (len && mid < NEAR) {
        int at = line_y(0) - (L->pitch + L->gap);
        for (k = 0; k < 3; ++k)
            lvu_put_fill(l, x + LYV_X + LY_DOT_X + k * LY_DOT_PITCH, y + LYV_Y + at + (L->pitch - LY_DOT) / 2, LY_DOT,
                         LY_DOT, LVU_NP_FG, (int)((float)(lyv.dop[k] * edge(at, 1) / 255) * a), LY_DOT / 2);
    }
    l->_clip_area = was;
}

/* ---------------------------------------------------------------------------
 * The finger.
 */
static int on_link(int x, int y) {
    int w;
    if (L->count || !L->find) return 0;
    w = LV_MIN(lvu_text_w(L->find_word, 16), LY_FIND_W - 2 * LY_FIND_PAD) + 2 * LY_FIND_PAD;
    return y >= LY_FIND_Y && y < LY_FIND_Y + LY_FIND_H && LV_ABS(x - (LY_FIND_X + LY_FIND_W / 2)) <= w / 2;
}

void lyv_press(int x, int y) {
    if (is_spoken()) {
        nt_fit();
        lvu_scroll_press(&lyv.s, y);
        return;
    }
    lyv.now = lvu_host.now_ms();
    lyv.down = 1, lyv.touch_at = lyv.now;
    lyv.tapok = !(ready() && springs() && (int)(lyv.now - lyv.gt) < LY_COAST_MS); /* (it was not there to aim at) */
    lyv.find = on_link(x, y);
    if (ready()) lvu_scroll_press(&lyv.s, y);
}

void lyv_move(int y) {
    if (is_spoken()) {
        lvu_scroll_move(&lyv.s, y);
        return;
    }
    lyv.find = 0;
    lyv.touch_at = lvu_host.now_ms();
    if (!ready()) return;
    lvu_scroll_move(&lyv.s, y);
    if (lyv.s.drag) lyv.browse = 1;
}

void lyv_cancel(void) {
    if (is_spoken()) {
        lyv.s.down = lyv.s.drag = 0;
        lvu_scroll_to(&lyv.s, lyv.s.off);
        return;
    }
    lyv.down = lyv.find = 0;
    lyv.s.down = 0;
    if (ready() && !lyv.s.drag) lvu_scroll_to(&lyv.s, lyv.s.off);
    lyv.s.drag = 0;
}

/* A tap on a line seeks to it. */
static void tap(int y) {
    int i, mid = middle(), hi = LV_MIN(mid + NEAR, L->count - 1), at = y - LYV_Y;
    if (!lyv.tapok || L->plain || lyv.m->stopped || at < 0 || at >= lyv.h) return;
    for (i = LV_MAX(mid - NEAR + 1, 0); i <= hi; ++i) {
        int top = line_y(i);
        if (at < top - L->gap / 2 || at >= top + L->line[i].rows * L->pitch + L->gap / 2) continue;
        lyv.browse = 0;
        lyv.cur = i, lyv.hold = 2, lyv.ms = L->line[i].ms / 1000 * 1000,
        lyv.hold_until = lyv.now + LY_HOLD_MS; /* the player's old place does not pull back */
        follow(i);
        slots();
        lyv.dirty = 1;
        lvu_ask(LVN_SEEK, L->line[i].ms / 1000);
        return;
    }
}

void lyv_release(int x, int y) {
    if (is_spoken()) {
        lvu_scroll_release(&lyv.s);
        return;
    }
    lyv.now = lvu_host.now_ms();
    lyv.down = 0, lyv.touch_at = lyv.now;
    if (lyv.find && on_link(x, y)) lvu_ask(LVN_FIND, 0);
    lyv.find = 0;
    if (!ready()) return;
    if (lvu_scroll_release(&lyv.s))
        tap(y);
    else if (lyv.s.coast)
        lyv.browse = 1;
}
