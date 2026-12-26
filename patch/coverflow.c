/* M1+ Music Cover Flow: the depth renderer (shared by patch/lvcover.c and patch/ipod_cf.c), the Cover Flow settings,
 * position persistence, artist album query, and LVGL entry points. The page itself is patch/lvcover.c.
 *
 * Copyright (c) 2026 Xin. MIT licence (see LICENSE).
 *
 * After the design of q2-pod's Cover Flow (https://github.com/DiamondBond/q2-pod). The depth renderer
 * (pose/project/unproject/column/draw_cover/coverflow_render, after Rockbox PictureFlow) follows its design.
 * With CF_HOST the renderer alone is built for the host (test/coverflow.py). docs/modules/coverflow.md.
 */
#include "offsets.inc"
#include "coverflow.h" /* CF_ONE, CF_REACH, CF_RING, cfg_t, coverflow_render */
#define CF_MAXW CFL_W /* the most columns a shelf has: the per-column spans below */

#ifdef CF_HOST
#include <stdlib.h>
#include <string.h>
#else
#include "stock.h"
#include "entries.h"
#include "artsplit.h"
#include "home.h"
#include "covercache.h"
#include "common.h"
#include "fnv.h"
#endif

/* ===========================================================================
 * The depth renderer (q2-pod, after Rockbox PictureFlow). All integer: 16.16 turns and
 * rotations, geometry in 1/16 px, row spans in 1/256 px. Built on the host too (test/coverflow.py).
 */

/* cos and sin of 0 to 90 degrees in 3.75 degree steps, 16.16 (a shelf turns its side covers cfg_t.turn steps) */
static const int cf_cos[25] = {65536, 65396, 64975, 64277, 63303, 62058, 60547, 58777, 56756,
                               54491, 51993, 49273, 46341, 43211, 39896, 36410, 32768, 28986,
                               25080, 21066, 16962, 12785, 8554,  4286,  0};
static const int cf_sin[25] = {0,     4286,  8554,  12785, 16962, 21066, 25080, 28986, 32768,
                               36410, 39896, 43211, 46341, 49273, 51993, 54491, 56756, 58777,
                               60547, 62058, 63303, 64277, 64975, 65396, 65536};

#define CF_GO_FADE 64 /* coverflow_morph: the first quarter fades the side covers, the rest moves the centre cover */
#define CF_GO_SLIDE 160 /* coverflow_morph back: in the last 5/8 the side covers slide in from the edges, easing out */
#define CF_GO_SLIDE_FROM (7 * CF_ONE / 2) /* from this many albums further out (past the shelf's fade) */
#define CF_TURN_IN_NEAR 150 /* coverflow_turn_in: the near edge starts this % of its height, close to the eye */

/* cfg_t (a shelf's geometry) is in coverflow.h. */
const cfg_t cf_portrait = {CF_VIEW_W,  CF_VIEW_H, CF_CX,   CF_TOP, ART_SIZE, CF_EYE, CF_X1, CF_XS, CF_Z1, CF_ZS,
                           CF_REFLECT, 0,         CF_TURN, 0,      0,        0,      0,     0,     0};
const cfg_t cf_land = {CFL_W,      CFL_H, CFL_CX,  CFL_TOP, ART_SIZE, CF_EYE, CFL_X1, CFL_XS, CF_Z1, CF_ZS,
                       CF_REFLECT, 1,     CF_TURN, 0,       0,        0,      0,      0,      0};

/* A right-hand cover t (16.16, >= 0) from the visual position: centre xc and depth zc (1/16 px),
 * rotation c, s (16.16) and brightness (of 256). Left covers mirror it. */
typedef struct {
    int xc, zc, c, s, bright;
} pose_t;

static void pose(const cfg_t *g, int t, pose_t *p) {
    int x1 = g->x1, a = (t < CF_ONE ? t : CF_ONE) * g->turn, i, f;
    a -= a * g->fold >> 8; /* folded, the covers turn back towards facing front */
    if (t < CF_ONE) {
        /* xc = A t + B t^2: x1 at t = 1, arriving at the stack's xs slope, and quick at
         * first, so the covers turning in and out mid-step keep clear of each other. */
        int sq = (int)((unsigned)t * (unsigned)t >> 16);
        p->xc = (16 * (2 * x1 - g->xs) * t + 16 * (g->xs - x1) * sq) >> 16;
        p->zc = 16 * g->z1 * t >> 16;
        p->bright = 256 - ((256 - CF_BRIGHT1) * t >> 16);
    } else {
        int e = t - CF_ONE;
        p->xc = 16 * x1 + (16 * g->xs * e >> 16);
        p->zc = 16 * g->z1 + (16 * g->zs * e >> 16);
        p->bright = e < CF_ONE       ? CF_BRIGHT1 - ((CF_BRIGHT1 - CF_BRIGHT2) * e >> 16)
                    : e < 2 * CF_ONE ? CF_BRIGHT2 * (2 * CF_ONE - e) >> 16
                                     : 0;
    }
    if (g->tail) /* the iPod page's longer shelf: a light dim to g->tail at three out, gone by 3.5 */
        p->bright = t < 3 * CF_ONE       ? 256 - (int)((256 - g->tail) * (unsigned)t / (3 * CF_ONE))
                    : t < 7 * CF_ONE / 2 ? g->tail * (7 * CF_ONE - 2 * t) >> 16
                                         : 0;
    if (g->fold > 0) { /* folded: a flat deck, every cover g->spread apart at depth g->deck, the centre no different */
        int xf = 16 * g->spread * (t >> 4) >> 12;
        p->xc += (xf - p->xc) * g->fold >> 8;
        p->zc += (16 * g->deck - p->zc) * g->fold >> 8;
    }
    i = a >> 16, f = a >> 4 & 4095;
    p->c = cf_cos[i] + (i < g->turn ? (cf_cos[i + 1] - cf_cos[i]) * f >> 12 : 0);
    p->s = cf_sin[i] + (i < g->turn ? (cf_sin[i + 1] - cf_sin[i]) * f >> 12 : 0);
}

/* Screen x (1/16 px right of the centre line) of the cover point u (1/16 px from its middle). */
static int project(const cfg_t *g, const pose_t *p, int u) {
    int eye = 16 * g->eye;
    return (p->xc + (u * p->c >> 16)) * eye / (eye + p->zc - (u * p->s >> 16));
}

/* The cover point under screen x dx (1/16 px right of the centre line), the inverse of project;
 * 0 when the column misses the cover. *h gets the cover's projected height there (1/256 px). */
int coverflow_side_far(const cfg_t *g) {
    pose_t p1;
    int a, b;
    pose(g, CF_ONE, &p1);
    a = project(g, &p1, -8 * g->art), b = project(g, &p1, 8 * g->art);
    return a > b ? a : b;
}

static int unproject(const cfg_t *g, const pose_t *p, int dx, int *u, int *h) {
    int eye = 16 * g->eye, half = 8 * g->art, den = (eye * p->c + dx * p->s) >> 16;
    if (den <= 0) return 0;
    *u = (dx * (eye + p->zc) - eye * p->xc) / den;
    if (*u < -half || *u >= half) return 0;
    *h = g->art * 256 * eye / (eye + p->zc - (*u * p->s >> 16));
    return 1;
}

#define HOT static inline __attribute__((always_inline)) /* -Oz would call these per pixel */

/* p scaled by b (of 256), per 8-bit channel; alpha is left 0. */
HOT unsigned shade(unsigned p, unsigned b) {
    return ((p & 0xff00ffu) * b >> 8 & 0xff00ffu) | ((p & 0xff00u) * b >> 8 & 0xff00u);
}

/* The frame being drawn, nearest cover first: each pixel's alpha byte holds the coverage so far
 * (255 opaque), and a layer only fills what is left, which composites as drawing back to front
 * would. Per column, rows solid_top to solid_bottom are known opaque and skipped outright. */
typedef struct {
    const cfg_t *g;
    unsigned *d; /* the logical (0, 0) pixel */
    int cs, rs; /* pixels from one logical column / row to the next: 1 and pitch, or pitch and -1 */
    short solid_top[CF_MAXW], solid_bottom[CF_MAXW];
} shelf_t;

/* colour (alpha ignored) under what is already at px, covering cov (of 256) of the pixel */
HOT void put(unsigned *px, unsigned colour, unsigned cov) {
    unsigned a = *px >> 24, have = a + (a >> 7), w = cov * (256 - have) >> 8;
    if (!a && cov == 256) {
        *px = colour | 0xff000000u;
        return;
    }
    if (!w) return;
    have += w;
    *px = ((*px & 0xffffffu) + shade(colour, w)) | (have > 255 ? 255u : have) << 24;
}

/* One texture column (texels ART_SIZE apart) h high (1/256 px) on the horizon at frame column col,
 * its partial end rows by coverage, then its reflection fading out below. */
static void column(shelf_t *f, int col, const unsigned *tex, int h, int bright) {
    if (h < 16) return;
    const cfg_t *g = f->g;
    unsigned *d = f->d + col * f->cs;
    int top = 256 * (g->top + g->art / 2) - h / 2, bottom = top + h, step = (ART_SIZE << 20) / (h >> 4);
    int solid_top = f->solid_top[col], solid_bottom = f->solid_bottom[col];
    int y = top >> 8, end = (bottom + 255) >> 8, last = end < g->h ? end : g->h;
    int first = y, final = end - 1; /* the rows the edges cross */
    int v = (((y << 8) + 128 - top) >> 4) * step >> 4, pitch = f->rs; /* v: 16.16 texel row */
    unsigned *px,
        haze = shade(g->bg, 256 - (unsigned)bright); /* the fade: towards black, or towards bg (still opaque) */
    if (y < 0) v -= y * step, y = 0;
    px = d + y * pitch;
    while (y < last) {
        int run;
        if (y >= solid_top && y < solid_bottom) {
            int skip = solid_bottom - y;
            v += skip * step, px += skip * pitch, y = solid_bottom;
            continue;
        }
        run = y < solid_top && solid_top < last ? solid_top : last; /* up to the opaque span */
        for (; y < run; ++y, v += step, px += pitch) {
            int row = v < 0 ? 0 : v >> 16 >= ART_SIZE ? ART_SIZE - 1 : v >> 16;
            unsigned cov = 256;
            if (y == first || y == final) {
                int from = y << 8 > top ? y << 8 : top, to = (y + 1) << 8 < bottom ? (y + 1) << 8 : bottom;
                cov = (unsigned)(to - from);
            }
            put(px, shade(tex[row * ART_SIZE], (unsigned)bright) + haze, cov);
        }
    }
    /* The reflection starts where the body ends, sharing the row the body only partly covers. */
    {
        int reflect = h * g->reflect / g->art, stop = (bottom + reflect + 255) >> 8;
        int fade = reflect > 0 ? (256 << 16) / reflect : 0; /* fading per 1/256 px, 16.16 */
        unsigned dim = (unsigned)bright * CF_REFLECT_TOP >> 8;
        int s0, s1;
        if (stop > g->h) stop = g->h;
        for (y = bottom >> 8, px = d + y * pitch; reflect && y < stop; ++y, px += pitch) {
            int from = y << 8 > bottom ? y << 8 : bottom, dist = ((from + ((y + 1) << 8)) >> 1) - bottom, mirrored, row;
            unsigned cov;
            if (dist >= reflect) break;
            if (y < 0 || (y >= solid_top && y < solid_bottom)) continue;
            mirrored = dist * step >> 8 >> 16; /* texel rows up from the bottom edge */
            row = ART_SIZE - 1 - (mirrored >= ART_SIZE ? ART_SIZE - 1 : mirrored);
            cov = (unsigned)(((y + 1) << 8) - from) * (256u - (unsigned)(dist * fade >> 16)) >> 8;
            if (g->bg)
                put(px, tex[row * ART_SIZE], cov * dim >> 8);
            else
                put(px, shade(tex[row * ART_SIZE], dim), cov);
        }
        /* The rows this body covers whole are opaque now: join them to the known span, or keep
         * the longer of the two. */
        s0 = (top + 255) >> 8, s1 = bottom >> 8;
        s0 = s0 < 0 ? 0 : s0, s1 = s1 > g->h ? g->h : s1;
        if (s1 <= s0) return;
        if (solid_bottom > solid_top && s0 <= solid_bottom && s1 >= solid_top) {
            s0 = s0 < solid_top ? s0 : solid_top;
            s1 = s1 > solid_bottom ? s1 : solid_bottom;
        } else if (s1 - s0 <= solid_bottom - solid_top)
            return;
        f->solid_top[col] = (short)s0, f->solid_bottom[col] = (short)s1;
    }
}

/* The cover t (16.16, signed) turns from the visual position, under what is drawn. dim (0 .. 256) scales brightness. */
static void draw_cover(shelf_t *f, int t, const unsigned *tex, int dim) {
    pose_t p;
    int side = t < 0 ? -1 : 1, a, b, lo, hi, v, bright;
    const cfg_t *g = f->g;
    int half = 8 * g->art;
    pose(g, t * side, &p);
    bright = p.bright * dim >> 8;
    if (bright <= 0 || !tex) return;
    a = project(g, &p, -half), b = project(g, &p, half);
    lo = (16 * g->cx + (a < b ? a : b)) >> 4, hi = (16 * g->cx + (a < b ? b : a)) >> 4;
    for (v = lo; v <= hi; ++v) { /* v: the column as if the cover were on the right */
        int col = side > 0 ? v : 2 * g->cx - 1 - v, u, h, k;
        if (col < 0 || col >= g->w || !unproject(g, &p, (2 * v + 1 - 2 * g->cx) * 8, &u, &h)) continue;
        k = (u + half) * ART_SIZE / (16 * g->art); /* the texture column under that point */
        if (k < 0) k = 0;
        if (k >= ART_SIZE) k = ART_SIZE - 1;
        column(f, col, tex + (side > 0 ? k : ART_SIZE - 1 - k), h, bright);
    }
}

/* The ring slot of the k-th nearest pair's nearer (i 0) or farther (i 1) cover at frac: the side
 * the position is moving away from is farther. */
static int slot(int frac, int k, int i) { return (i == 0) == (frac < 0) ? CF_REACH - k : CF_REACH + k; }

static void finish_bg(const cfg_t *g, unsigned *d, int pitch) {
    int x, y, pw = g->rot ? g->h : g->w, ph = g->rot ? g->w : g->h;
    for (y = 0; y < ph; ++y) { /* over black, or over g->bg: what the covers do not cover of each pixel */
        unsigned *p = d + y * pitch;
        x = pw;
        if (g->bg) do {
                unsigned a = *p >> 24, have = a + (a >> 7);
                *p = ((*p & 0xffffffu) + shade(g->bg, 256 - have)) | 0xff000000u;
                ++p;
            } while (--x);
        else
            do *p++ |= 0xff000000u;
            while (--x);
    }
}

/* The shelf at frac (16.16, -CF_ONE/2 to under CF_ONE/2) past its centre cover: ring[j] is the
 * texture of the cover j - CF_REACH from the centre, or 0 to leave it out. Nearest first; nearer
 * covers and their reflections overlap farther ones. The bitmap d (pitch pixels a line) holds the
 * whole frame: g->w x g->h, or for a rotated shelf g->h wide and g->w high, where the logical
 * (x, y) lands at physical (g->h - 1 - y, x) and the renderer simply walks columns down the bitmap
 * and rows leftwards, so the turn costs no copy and no second bitmap. */
void coverflow_render(const cfg_t *g, unsigned *d, int pitch, int frac, const unsigned *const ring[CF_RING]) {
    shelf_t f;
    int x, y, k, i, pw = g->rot ? g->h : g->w, ph = g->rot ? g->w : g->h;
    f.g = g;
    f.d = g->rot ? d + (g->h - 1) : d;
    f.cs = g->rot ? pitch : 1, f.rs = g->rot ? -1 : pitch;
    for (x = 0; x < g->w; ++x) f.solid_top[x] = f.solid_bottom[x] = 0;
    for (y = 0; y < ph; ++y) memset(d + y * pitch, 0, pw * 4);
    if (g->fold >= 192 && g->dir) /* the deck: the covers coming in (g->dir's side) lie over the ones before them */
        for (k = 0; k < CF_RING; ++k) {
            int j = g->dir > 0 ? CF_RING - 1 - k : k;
            draw_cover(&f, (j - CF_REACH) * CF_ONE - frac, ring[j], 256);
        }
    else
        for (k = 0; k <= CF_REACH; ++k)
            for (i = 0; i < (k ? 2 : 1); ++i) {
                int j = slot(frac, k, i);
                draw_cover(&f, (j - CF_REACH) * CF_ONE - frac, ring[j], 256);
            }
    finish_bg(g, d, pitch);
}

/* One cover as ip_tilt draws Now Playing's (patch/ipod.c): its edges at columns l and r, h0 and h1 px tall, centred on
 * row cy, every column's height linear in x and its texture column the perspective one, its reflection reflect px under
 * a cover of the shelf's art size. */
static void tilted(shelf_t *f, cfg_t *fg, const unsigned *tex, int l, int r, int h0, int h1, int cy, int reflect) {
    int x, k;
    fg->top = cy - fg->art / 2; /* column() centres on top + art / 2 */
    fg->reflect = reflect;
    if (!tex || r <= l) return;
    for (x = l < 0 ? 0 : l; x < r && x < fg->w; ++x) {
        int t = ((2 * (x - l) + 1) << 11) / (r - l);
        int q = (int)(((unsigned)t * (unsigned)h1 << 12) / (unsigned)(h0 * 4096 - (h0 - h1) * t));
        k = q * ART_SIZE >> 12;
        column(f, x, tex + (k < ART_SIZE ? k : ART_SIZE - 1), (h0 << 8) - (((h0 - h1) << 8) * t >> 12), 256);
    }
}

/* The centre cover going to Now Playing's turned cover (patch/ipod.c ip_tilt), u 0 (the shelf at rest) .. 256:
 * until CF_GO_FADE the side covers fade out where they are, then the centre cover's near (left) and far edges
 * travel (smoothstep) to columns xl and xr, hl and hr px tall, centred on row cy (logical frame rows), its texture
 * columns in perspective and its reflection shortening to reflect. At u 0 it is the shelf's own frame at frac 0.
 * back (the way back, u falling): instead of fading in, the side covers slide in from both edges in the last
 * CF_GO_SLIDE, as a shelf, each from CF_GO_SLIDE_FROM albums further out, easing out. */
void coverflow_morph(const cfg_t *g, unsigned *d, int pitch, int u, const unsigned *const ring[CF_RING], int xl, int xr,
                     int hl, int hr, int cy, int reflect, int back) {
    shelf_t f;
    cfg_t fg = *g;
    int x, y, k, i, m, cy0 = g->top + g->art / 2, dim, off = 0;
    f.g = &fg;
    f.d = d;
    f.cs = 1, f.rs = pitch;
    for (x = 0; x < g->w; ++x) f.solid_top[x] = f.solid_bottom[x] = 0;
    for (y = 0; y < g->h; ++y) memset(d + y * pitch, 0, g->w * 4);
    u = u < 0 ? 0 : u > 256 ? 256 : u;
    dim = u < CF_GO_FADE ? 256 - u * 256 / CF_GO_FADE : 0;
    if (back) {
        int s = u < CF_GO_SLIDE ? u * 256 / CF_GO_SLIDE : 256;
        dim = s < 256 ? 256 : 0,
        off = (int)((long long)CF_GO_SLIDE_FROM * (s * s) >> 16); /* quick in, slowing to rest */
    }
    m = u <= CF_GO_FADE ? 0 : (u - CF_GO_FADE) * 256 / (256 - CF_GO_FADE);
    m = m * m * (768 - 2 * m) >> 16; /* smoothstep 0 .. 256 */
    fg.fold = 0;
    tilted(&f, &fg, ring[CF_REACH], g->cx - g->art / 2 + ((xl - (g->cx - g->art / 2)) * m >> 8),
           g->cx + g->art / 2 + ((xr - (g->cx + g->art / 2)) * m >> 8), g->art + ((hl - g->art) * m >> 8),
           g->art + ((hr - g->art) * m >> 8), cy0 + ((cy - cy0) * m >> 8),
           g->reflect + ((reflect * g->art / (hl > 0 ? hl : 1) - g->reflect) * m >> 8));
    f.g = g; /* the side covers stay on the shelf, fading (or sliding in) */
    for (k = 1; dim && k <= CF_REACH; ++k)
        for (i = 0; i < 2; ++i) {
            int j = i ? CF_REACH + k : CF_REACH - k;
            draw_cover(&f, (j - CF_REACH) * CF_ONE + (i ? off : -off), ring[j], dim);
        }
    finish_bg(g, d, pitch);
}

/* The second half of the card's flip when a track plays from it: the album's cover turns in from edge-on (at column
 * xs, its near edge CF_TURN_IN_NEAR % of hl) to Now Playing's turned cover (as coverflow_morph's end), u 0 .. 256,
 * while the side covers left behind the card fade out (the first half). */
void coverflow_turn_in(const cfg_t *g, unsigned *d, int pitch, int u, const unsigned *const ring[CF_RING], int xs,
                       int xl, int xr, int hl, int hr, int cy, int reflect) {
    shelf_t f;
    cfg_t fg = *g;
    int x, y, m, k, i, dim;
    f.g = &fg;
    f.d = d;
    f.cs = 1, f.rs = pitch;
    for (x = 0; x < g->w; ++x) f.solid_top[x] = f.solid_bottom[x] = 0;
    for (y = 0; y < g->h; ++y) memset(d + y * pitch, 0, g->w * 4);
    u = u < 0 ? 0 : u > 256 ? 256 : u;
    m = 256 - u, m = 256 - (m * m >> 8); /* ease out: quick from edge-on, settling into place */
    fg.fold = 0;
    tilted(&f, &fg, ring[CF_REACH], xs + ((xl - xs) * m >> 8), xs + ((xr - xs) * m >> 8),
           hl * CF_TURN_IN_NEAR / 100 + ((hl - hl * CF_TURN_IN_NEAR / 100) * m >> 8), hr, cy,
           reflect * g->art / (hl > 0 ? hl : 1));
    dim = u < 128 ? 256 - u * 2 : 0; /* the side covers left behind the card fade out as it turns in */
    f.g = g;
    for (k = 1; dim && k <= CF_REACH; ++k)
        for (i = 0; i < 2; ++i) {
            int j = i ? CF_REACH + k : CF_REACH - k;
            draw_cover(&f, (j - CF_REACH) * CF_ONE, ring[j], dim);
        }
    finish_bg(g, d, pitch);
}

/* Sky-blue gloss header colour at row ry of card_hdr (r | g << 8 | b << 16, matching the iPod classic Cover Flow card). */
static unsigned card_hdr_col(int ry, int card_hdr) {
    int h = card_hdr > 2 ? card_hdr - 2 : 1, t = ry > 0 ? ry - 1 : 0;
    int r = 0x5a + (0x96 - 0x5a) * t / h;
    int g = 0xae + (0xd1 - 0xae) * t / h;
    int b = 0xe4 + (0xf6 - 0xe4) * t / h;
    if (ry <= 1) return 0xe8bb74u;
    return (unsigned)(r | g << 8 | b << 16);
}

/* One column of the flipped back tracklist card: the card's own picture (face: card_w x card_h, the settled card's pixels with its text)
 * or, with no face, a sketch of it (sky-blue glossy header, white track area and blue selection bar). */
static void card_column(shelf_t *f, int col, int cy, int h, int rx, int card_w, int card_h, int card_hdr, int card_rows,
                        int sel_row, int bright, const unsigned *face) {
    const cfg_t *g = f->g;
    unsigned *d, *px;
    int top, bottom, step, y, end, last, first, final, v, pitch = f->rs, s0, s1;
    int border_x = rx == 0 || rx == card_w - 1, list_h = card_h - card_hdr - 1;
    if (h < 16) return;
    d = f->d + col * f->cs;
    top = 256 * cy - h / 2, bottom = top + h, step = (card_h << 20) / (h >> 4);
    y = top >> 8, end = (bottom + 255) >> 8, last = end < g->h ? end : g->h;
    first = y, final = end - 1;
    v = (((y << 8) + 128 - top) >> 4) * step >> 4;
    if (y < 0) v -= y * step, y = 0;
    for (px = d + y * pitch; y < last; ++y, v += step, px += pitch) {
        int ry = v < 0 ? 0 : v >> 16 >= card_h ? card_h - 1 : v >> 16;
        unsigned cov = 256, c;
        if (y == first || y == final) {
            int from = y << 8 > top ? y << 8 : top, to = (y + 1) << 8 < bottom ? (y + 1) << 8 : bottom;
            cov = (unsigned)(to - from);
        }
        if (face)
            c = face[ry * card_w + rx] & 0xffffffu;
        else if (ry == 0 || (border_x && ry <= card_hdr))
            c = 0xb8976bu;
        else if (border_x)
            c = 0xd4cec8u;
        else if (ry == card_hdr)
            c = 0xbc9252u;
        else if (ry < card_hdr)
            c = ry >= 9 && ry <= 14 && rx >= 10 && rx < card_w * 3 / 5 ? 0xf8f8f8u
                : ry >= 25 && ry <= 28 && rx >= 10 && rx < card_w / 2  ? 0xf4ece2u
                                                                       : card_hdr_col(ry, card_hdr);
        else {
            int rel = ry - card_hdr - 1;
            int ri = list_h > 0 && card_rows > 0 ? rel * card_rows / list_h : 0;
            if (ri == sel_row) {
                int r0 = ri * list_h / card_rows, r1 = (ri + 1) * list_h / card_rows;
                c = rel == r0 ? 0xf8dd9au : rel == r1 - 1 ? 0x814f15u : 0xdc972cu;
            } else
                c = 0xffffffu;
        }
        put(px, shade(c, (unsigned)bright), cov);
    }
    s0 = (top + 255) >> 8, s1 = bottom >> 8;
    s0 = s0 < 0 ? 0 : s0, s1 = s1 > g->h ? g->h : s1;
    if (s1 > s0) f->solid_top[col] = (short)s0, f->solid_bottom[col] = (short)s1;
}

void coverflow_flip(const cfg_t *g, unsigned *d, int pitch, int u, const unsigned *const ring[CF_RING], int card_y,
                    int card_w, int card_h, int card_hdr, int card_rows, int sel_row, int axis, int spin,
                    const unsigned *face) {
    shelf_t f;
    cfg_t fg = *g;
    int x, y, w, h, cy0, cy1, cy, ang, ai, af, c, s, bright, eye, half_w, a, b, lo, hi, col, k, i;
    pose_t p;
    f.g = &fg;
    f.d = d;
    f.cs = 1, f.rs = pitch;
    for (x = 0; x < g->w; ++x) f.solid_top[x] = f.solid_bottom[x] = 0;
    for (y = 0; y < g->h; ++y) memset(d + y * pitch, 0, g->w * 4);
    if (u < 1) u = 1;
    if (u > 256) u = 256;
    if (u < 256) {
        w = g->art + ((card_w - g->art) * u >> 8);
        h = (g->art + ((card_h - g->art) * u >> 8)) & ~1;
        cy0 = g->top + g->art / 2, cy1 = card_y + card_h / 2;
        cy = cy0 + ((cy1 - cy0) * u >> 8);
        ang = (u < 128 ? u : 256 - u) * 24 << 9; /* 0 .. 24 (90 deg) in 16.16 */
        ai = ang >> 16, af = ang >> 4 & 4095;
        if (ai >= 24)
            c = 0, s = CF_ONE;
        else {
            c = cf_cos[ai] + ((cf_cos[ai + 1] - cf_cos[ai]) * af >> 12);
            s = cf_sin[ai] + ((cf_sin[ai + 1] - cf_sin[ai]) * af >> 12);
        }
        if (u >= 128) s = -s; /* keep turning the same way past 90 degrees */
        s *= spin;
        bright = 216 + (40 * c >> 16);
        if (c > 256) {
            int abs_s = s < 0 ? -s : s;
            int z_flip = 16 * (((w * abs_s) >> 16) / 3); /* slight Z pull-back mid-spin so corners stay inside */
            p.xc = 0, p.zc = z_flip, p.c = c, p.s = s, p.bright = bright;
            eye = 16 * g->eye, half_w = 8 * w;
            a = project(g, &p, -half_w), b = project(g, &p, half_w);
            lo = (16 * axis + (a < b ? a : b)) >> 4, hi = (16 * axis + (a < b ? b : a)) >> 4;
            if (lo < 0) lo = 0;
            if (hi >= g->w) hi = g->w - 1;
            fg.top = cy - h / 2, fg.art = h;
            fg.reflect = u < 96 ? g->reflect * (96 - u) / 96 : 0;
            for (col = lo; col <= hi; ++col) {
                int dx = (2 * col + 1 - 2 * axis) * 8, den = (eye * c + dx * s) >> 16, upt, ph_col;
                if (den <= 0) continue;
                upt = (dx * (eye + z_flip)) / den;
                if (upt < -half_w || upt >= half_w) continue;
                ph_col = h * 256 * eye / (eye + z_flip - (upt * s >> 16));
                if (u < 128) {
                    int tc = (upt + half_w) * ART_SIZE / (16 * w);
                    if (tc < 0) tc = 0;
                    if (tc >= ART_SIZE) tc = ART_SIZE - 1;
                    if (ring[CF_REACH]) column(&f, col, ring[CF_REACH] + tc, ph_col, bright);
                } else {
                    int rx = (upt + half_w) * card_w / (16 * w);
                    if (rx < 0) rx = 0;
                    if (rx >= card_w) rx = card_w - 1;
                    card_column(&f, col, cy, ph_col, rx, card_w, card_h, card_hdr, card_rows, sel_row, bright, face);
                }
            }
        }
    }
    /* Side covers stay where they are behind the floating card. */
    fg = *g;
    fg.fold = 0;
    for (k = 1; k <= CF_REACH; ++k)
        for (i = 0; i < 2; ++i) {
            int j = i ? CF_REACH + k : CF_REACH - k;
            draw_cover(&f, (j - CF_REACH) * CF_ONE, ring[j], 256);
        }
    finish_bg(g, d, pitch);
}

#ifndef CF_HOST
/* ===========================================================================
 * Settings, saved position, artist album query, and LVGL entry points.
 */

#define POSITION_FILE \
    CARD_DIR "/coverflow-position" /* the centre album's key (8 hex digits), so a reboot opens on it */
#define MAX_ALBUMS 4000
#define IDX_MIN 24

/* Settings > Library > Cover Flow > Landscape (LANDSCAPE_FILE). */
static int use_land(void) { return set_read(LANDSCAPE_FILE, 0) == '1'; }

int coverflow_landscape(void) { return use_land(); }

int coverflow_landscape_toggle(void) {
    int next = !use_land();
    return home_set_digit(LANDSCAPE_FILE, next, 1);
}

/* Settings > Library > Cover Flow > Start At (CFSTART_FILE), shared with the Pod's Cover Flow (patch/ipod_cf.c):
 * CF_START_PLAYING (the default), CF_START_LAST, or CF_START_FIRST. Reading never writes. */
int coverflow_start(void) {
    int c = set_read(CFSTART_FILE, '0');
    return c == '1' ? CF_START_LAST : c == '2' ? CF_START_FIRST : CF_START_PLAYING;
}

int coverflow_start_set(int mode) { return home_set_digit(CFSTART_FILE, mode, CF_START_FIRST); }

/* Settings > Library > Cover Flow > Slider (CFBAR_FILE): on unless the file says "0". */
int coverflow_bar(void) { return set_read(CFBAR_FILE, 0) != '0'; }

int coverflow_bar_toggle(void) {
    int next = !coverflow_bar();
    return home_set_digit(CFBAR_FILE, next, 1);
}

/* Settings > Library > Cover Flow > Volume Buttons (VOLKEYS_FILE). */
static int volkeys_on(void) { return set_read(VOLKEYS_FILE, 0) == '1'; }

int coverflow_volkeys(void) { return volkeys_on(); }

int coverflow_volkeys_toggle(void) {
    int next = !volkeys_on();
    return home_set_digit(VOLKEYS_FILE, next, 1);
}

/* The centre album's key as 8 lowercase hex digits and a newline, in a file of the card's own (the keys belong to the card's
 * library, so the file stays on it), written by m1_card_write. Only with the card mounted. */
static void position_save(unsigned key) {
    char text[16];
    snprintf(text, sizeof text, "%08x\n", key);
    m1_card_write(CARD_DIR, POSITION_FILE, text, 9, (const void *)0, 0);
}

/* The saved key: exactly 8 hex digits and an optional newline; anything else, a missing file or the card not mounted is 0. */
static unsigned position_load(void) {
    char text[16];
    unsigned key = 0;
    int fd, n, i;
    if (!m1_card_mounted()) return 0;
    fd = open(POSITION_FILE, O_RDONLY, 0);
    if (fd < 0) return 0;
    n = read(fd, text, sizeof text);
    close(fd);
    if (n == 9 && text[8] == '\n') n = 8;
    if (n != 8) return 0;
    for (i = 0; i < 8; ++i) {
        int c = text[i];
        if (c >= '0' && c <= '9')
            c -= '0';
        else if (c >= 'a' && c <= 'f')
            c -= 'a' - 10;
        else if (c >= 'A' && c <= 'F')
            c -= 'A' - 10;
        else
            return 0;
        key = key << 4 | (unsigned)c;
    }
    return key;
}

unsigned coverflow_position(void) { return position_load(); }

void coverflow_position_save(unsigned key) {
    if (key) position_save(key);
}

/* The library's album-name index (case-insensitive, the first row of a name wins), used when an artist has enough
 * albums that one pass over the library to build it costs less than a scan per album (IDX_MIN: about a pass over the
 * library per 24 scans). Open addressing, at most half full: a slot holds a library row + 1. */
static unsigned nc_hash(const char *s) { /* FNV-1a over the ASCII-folded bytes (cc_nocase's equality) */
    return m1_fnv_fold(FNV_SEED, s);
}

static unsigned *name_index(void *all, unsigned m, unsigned *mask) {
    unsigned size = 16, i, *t;
    while (size < 2 * m) size <<= 1;
    t = calloc(size, sizeof *t);
    if (!t) return (unsigned *)0;
    *mask = size - 1;
    for (i = 0; i < m; ++i) {
        const char *s = cc_str(deque_at(all, i), REC_ALBUM);
        unsigned h = nc_hash(s) & *mask;
        while (t[h] && cc_nocase(cc_str(deque_at(all, t[h] - 1), REC_ALBUM), s)) h = (h + 1) & *mask;
        if (!t[h]) t[h] = i + 1; /* an equal name is already there from an earlier row: it stays */
    }
    return t;
}

static void *name_find(void *all, const unsigned *t, unsigned mask, const char *s) {
    unsigned h = nc_hash(s) & mask;
    for (; t[h]; h = (h + 1) & mask) {
        void *r = deque_at(all, t[h] - 1);
        if (!cc_nocase(cc_str(r, REC_ALBUM), s)) return r;
    }
    return (void *)0;
}

/* One artist's (or composer's) albums for any page: the rows of loadAlbumList(scope, the artist) copied into *albums (the stock All songs row last, kept
 * when keep_card and two albums or more, else dropped from the count), their cache keys into *keys (calloc, n entries; NULL when it cannot be made or
 * the list is over MAX_ALBUMS: each album then keys itself). Returns the count (0: none, *albums NULL). The caller frees both. The Cover Flow page and
 * the Albums page's scoped mode (patch/lvalbums.c) share it. */
int coverflow_artist_albums(void *artist_row, unsigned scope, int keep_card, void **albums, unsigned **keys) {
    void *list, *all;
    unsigned n, i, j, m, mask = 0, *ix = (unsigned *)0;
    *albums = (void *)0, *keys = (unsigned *)0;
    if (scope == CLASS_ARTISTS && as_is_row(deque_at(artist_row, 0)))
        return as_albums(deque_at(artist_row, 0), keep_card, albums,
                         keys); /* the artist split's row (patch/artsplit.c) */
    loadAlbumList(scope, deque_at(artist_row, 0));
    list = *(void **)PDEQ_SHOWLIST;
    n = list ? deque_size(list) : 0;
    if (!n || !(*albums = cc_copy_list(list))) return 0;
    if (I(deque_at(*albums, n - 1), REC_ID) == ID_ALL_SONGS && (!keep_card || n - 1 < 2)) --n;
    if (!n || n > MAX_ALBUMS) return (int)n;
    *keys = calloc(n, sizeof **keys); /* none: each album keys itself */
    all = *keys && loadLocalClassList(CLASS_ALBUMS) > 0 ? *(void **)PDEQ_SHOWLIST : (void *)0;
    m = all ? deque_size(all) : 0;
    if (n >= IDX_MIN && m) ix = name_index(all, m, &mask); /* none (few albums, or no memory): the scan below */
    for (i = 0; *keys && i < n; ++i) {
        void *r = deque_at(*albums, i), *same = r, *hit;
        if (I(r, REC_ID) == ID_ALL_SONGS) continue; /* key 0: no art */
        if (ix) {
            hit = name_find(all, ix, mask, cc_str(r, REC_ALBUM));
            if (hit) same = hit;
        } else {
            for (j = 0; j < m; ++j)
                if (!strcasecmp(cc_str(deque_at(all, j), REC_ALBUM), cc_str(r, REC_ALBUM))) {
                    same = deque_at(all, j);
                    break;
                }
        }
        (*keys)[i] = cc_album_key(same);
    }
    free(ix);
    return (int)n;
}

void *coverflow_artist_page(void) { return lvcover_artist_page(); }

int coverflow_open(void) { return lvcover_open(); }

int coverflow_artist(void *artists, unsigned index, unsigned scope) { return lvcover_artist(artists, index, scope); }

int coverflow_reopen(void *artist_row, unsigned scope) {
    return artist_row ? lvcover_artist(artist_row, 0, scope) : lvcover_open();
}
#endif /* CF_HOST */
