/* Now Playing's ground: the cover blurred over the whole screen (docs/modules/lvgl-player.md "Now Playing").
 *
 * A cover becomes AMB_W x AMB_H colours, blurred, a little more vivid, and darker towards the foot of the screen so that
 * the texts stay readable. Two covers are mixed as those few colours, and only the result is scaled up to the screen.
 */
#include "lvcore.h"

#define AMB_W 32
#define AMB_H 45
#define PASSES 3 /* of a box AMB_R px to either side: near enough a Gaussian */
#define AMB_R 3
#define CAP_TOP \
    158 /* a row's brightest channel: at the top, from the title on (0xAAAAAA is 4.5:1 there), at the foot */
#define CAP_TEXT 62
#define CAP_FOOT 44
#define TEXT_AT 30 /* the title's row */
#define VIVID 51 /* 256ths added to a colour's distance from its brightest channel */
#define EDGE 72 /* 256ths taken from the left and right edges */
#define DARK_BELOW 72 /* mean max-channel below this blends in dark-cover lift (0..256) */
#define DARK_GAIN_MAX (218 * 4) /* auto-exposure ceiling (4x default) */
#define DARK_TARGET 175 /* target peak brightness for dark covers before the per-row cap */
#define DARK_FLOOR_AT 16 /* pitch-black covers below this blurred peak get a subtle studio sheen */
#define PALE_TOP 156 /* 256ths of its colour a cover keeps on Light: at the top, and from the title on */
#define PALE_TEXT 68
#define NP_CAP_TOP 150 /* Now Playing's own, as CAP_TOP...EDGE: 0xC8C8C8 is 4.5:1 from the title on */
#define NP_CAP_TEXT 84
#define NP_CAP_FOOT 58
#define NP_GAIN 256
#define NP_VIVID 60
#define NP_EDGE 56
#define NP_WASH 77 /* 256ths of the cover's main colour mixed in: Dark, Light */
#define NP_WASH_PALE 102
#define FADE_MS 380
#define STEP (LVU_W / AMB_W)
#define SAME 8 /* levels */
#define ROWS (LVU_H + lvu_over)
#define TOP_SHADE_H 120 /* px from screen top where Dark/Tinted status-bar scrim fades smoothly to 0 */
#define TOP_SHADE_MAX 96 /* 256ths darkened at y = 0 (keeps status bar <= NP_BAR_LUM_MAX on bright photos) */

typedef struct {
    unsigned char c[AMB_H][AMB_W][3];
} amb_pic;

static struct {
    amb_pic from, to, shown;
    int ready, t; /* it has a picture; ms into the fade, FADE_MS at rest */
    int fresh; /* no frame has shown the fade yet: the decoding before it does not count */
    int dim; /* 256ths taken from every colour */
    unsigned *px; /* the screen's, from the first cover on */
    lv_image_dsc_t dsc;
} amb;

static struct {
    unsigned *px;
    lv_image_dsc_t dsc;
    unsigned top;
    const unsigned *src;
} bg;

static void amb_box(amb_pic *p, int r, int across) { /* one pass along the rows, or down the columns */
    unsigned char line[LV_MAX(AMB_W, AMB_H)];
    int n = across ? AMB_W : AMB_H, m = across ? AMB_H : AMB_W, i, j, k, ch, sum;
#define AT(j, i) (across ? &p->c[j][i][ch] : &p->c[i][j][ch])
    for (j = 0; j < m; ++j)
        for (ch = 0; ch < 3; ++ch) {
            for (i = 0; i < n; ++i) line[i] = *AT(j, i);
            for (sum = 0, k = -r; k <= r; ++k) sum += line[LV_CLAMP(0, k, n - 1)];
            for (i = 0; i < n; ++i) {
                *AT(j, i) = (unsigned char)((sum + r) / (2 * r + 1));
                sum += line[LV_MIN(i + r + 1, n - 1)] - line[LV_MAX(i - r, 0)];
            }
        }
#undef AT
}

/* The middle of a square picture as wide as the screen's shape takes, each colour the mean of its box. The picture's
 * corners are cut in the alpha only: their colours are whole. */
static void amb_shrink(amb_pic *p, const unsigned *px, int side) {
    int wide = side * AMB_W / AMB_H, left = (side - wide) / 2, x, y, i, j, ch;
    for (y = 0; y < AMB_H; ++y)
        for (x = 0; x < AMB_W; ++x) {
            int x0 = left + x * wide / AMB_W, x1 = LV_MAX(left + (x + 1) * wide / AMB_W, x0 + 1);
            int y0 = y * side / AMB_H, y1 = LV_MAX((y + 1) * side / AMB_H, y0 + 1);
            unsigned sum[3] = {0, 0, 0}, n = (unsigned)((x1 - x0) * (y1 - y0));
            for (j = y0; j < y1; ++j)
                for (i = x0; i < x1; ++i)
                    for (ch = 0; ch < 3; ++ch) sum[ch] += px[j * side + i] >> (8 * ch) & 255;
            for (ch = 0; ch < 3; ++ch) p->c[y][x][ch] = (unsigned char)(sum[ch] / n);
        }
}

/* 0 for normal/bright covers, ramping up to 256 for pitch-black ones. */
static int amb_dark(const amb_pic *p) {
    unsigned sum = 0;
    int x, y;
    for (y = 0; y < AMB_H; ++y)
        for (x = 0; x < AMB_W; ++x) sum += (unsigned)LV_MAX3(p->c[y][x][0], p->c[y][x][1], p->c[y][x][2]);
    sum /= AMB_W * AMB_H;
    return sum < DARK_BELOW ? (int)((DARK_BELOW - sum) * 256 / DARK_BELOW) : 0;
}

/* For dark covers (e.g. a narrow rainbow or logo on black): sample the full cover width so edge accents aren't
 * cropped off, weight saturated pixels strongly over black/white, and blend into `p` by `dark`. */
static void amb_vivid(amb_pic *p, const unsigned *px, int side, int dark) {
    int x, y, i, j, ch;
    for (y = 0; y < AMB_H; ++y) {
        int y0 = y * side / AMB_H, y1 = LV_MAX((y + 1) * side / AMB_H, y0 + 1);
        for (x = 0; x < AMB_W; ++x) {
            int x0 = x * side / AMB_W, x1 = LV_MAX((x + 1) * side / AMB_W, x0 + 1);
            unsigned ws[3] = {0, 0, 0}, wt = 0;
            for (j = y0; j < y1; ++j)
                for (i = x0; i < x1; ++i) {
                    unsigned c = px[j * side + i], r = c & 255, g = c >> 8 & 255, b = c >> 16 & 255;
                    unsigned hi = LV_MAX3(r, g, b), lo = LV_MIN3(r, g, b), chr = hi - lo;
                    unsigned w = 1 + (chr * chr >> 6);
                    ws[0] += r * w, ws[1] += g * w, ws[2] += b * w, wt += w;
                }
            for (ch = 0; ch < 3; ++ch) {
                int a = p->c[y][x][ch], b = (int)(ws[ch] / wt);
                p->c[y][x][ch] = (unsigned char)(a + (b - a) * dark / 256);
            }
        }
    }
}

static unsigned np_lum(const unsigned char *c) { /* 0..1000 */
    return (2126u * c[0] * c[0] + 7152u * c[1] * c[1] + 722u * c[2] * c[2]) / 650250u;
}

/* On Light the colour is thinned with white, holding a clear pastel wash down behind the list, floored for dark ink. */
static void amb_pale(amb_pic *p) {
    int x, y, ch, n;
    for (y = 0; y < AMB_H; ++y) {
        int keep = PALE_TOP - (PALE_TOP - PALE_TEXT) * LV_MIN(y, TEXT_AT) / TEXT_AT;
        unsigned floor = (unsigned)(450 + (630 - 450) * LV_MIN(y, TEXT_AT) / TEXT_AT);
        for (x = 0; x < AMB_W; ++x) {
            unsigned char *c = p->c[y][x];
            int top = LV_MAX3(c[0], c[1], c[2]);
            for (ch = 0; ch < 3; ++ch) {
                int v = LV_MAX(top - (top - c[ch]) * (256 + VIVID) / 256, 0) * 255 / LV_MAX(top, 128);
                c[ch] = (unsigned char)(LIGHT_PAPER - (LIGHT_PAPER - v * LIGHT_PAPER / 255) * keep / 256);
            }
            for (n = 0; n < 40 && np_lum(c) < floor; ++n)
                for (ch = 0; ch < 3; ++ch) c[ch] = (unsigned char)(c[ch] + (LIGHT_PAPER - c[ch] + 15) / 16);
        }
    }
}

/* a at the top, b from the title's row, c at the foot */
static int np_ramp(int y, int a, int b, int c) {
    return y < TEXT_AT ? a - (a - b) * y / TEXT_AT : b - (b - c) * (y - TEXT_AT) / (AMB_H - 1 - TEXT_AT);
}

/* The cover's main colour, vivid ones counting more, mixed into every colour: a grey or black foot takes its hue. */
static void np_wash(amb_pic *p, int k) {
    unsigned char *c = &p->c[0][0][0];
    unsigned sum[3] = {0, 0, 0}, wt = 0;
    int m[3], hi, i, ch;
    for (i = 0; i < AMB_W * AMB_H; ++i) {
        int chr = LV_MAX3(c[3 * i], c[3 * i + 1], c[3 * i + 2]) - LV_MIN3(c[3 * i], c[3 * i + 1], c[3 * i + 2]);
        unsigned w = 1 + (unsigned)(chr * chr >> 6);
        for (ch = 0; ch < 3; ++ch) sum[ch] += c[3 * i + ch] * w;
        wt += w;
    }
    for (ch = 0; ch < 3; ++ch) m[ch] = (int)(sum[ch] / wt);
    hi = LV_MAX3(m[0], m[1], m[2]);
    if (!hi) return;
    for (i = 0; i < AMB_W * AMB_H; ++i, c += 3) {
        int t = LV_MAX(LV_MAX3(c[0], c[1], c[2]), hi * 154 / 256);
        for (ch = 0; ch < 3; ++ch) c[ch] = (unsigned char)((c[ch] * (256 - k) + m[ch] * t / hi * k) / 256);
    }
}

/* Light: thinned with white, then lifted until 0x424246 stays >= 4.5:1 while keeping rich cover colour. */
static void np_pale(amb_pic *p) {
    int x, y, ch, n;
    for (y = 0; y < AMB_H; ++y) {
        int keep = np_ramp(y, 172, 140, 116);
        unsigned floor = (unsigned)np_ramp(y, 468, 518, 560);
        for (x = 0; x < AMB_W; ++x) {
            unsigned char *c = p->c[y][x];
            int top = LV_MAX3(c[0], c[1], c[2]);
            for (ch = 0; ch < 3; ++ch) {
                int v = LV_MAX(top - (top - c[ch]) * (256 + 52) / 256, 0) * 255 / LV_MAX(top, 128);
                c[ch] = (unsigned char)(255 - (255 - v) * keep / 256);
            }
            for (n = 0; n < 40 && np_lum(c) < floor; ++n)
                for (ch = 0; ch < 3; ++ch) c[ch] = (unsigned char)(c[ch] + (255 - c[ch] + 15) / 16);
        }
    }
}

static void amb_tone(amb_pic *p, int pale, int dark, int np) {
    int x, y, ch, hi_max = 0, gain0 = np ? NP_GAIN : 218, gain = gain0, viv = np ? NP_VIVID : VIVID, fl = 0;
    if (pale) {
        if (np)
            np_pale(p);
        else
            amb_pale(p);
        return;
    }
    if (dark) {
        int want;
        for (y = 0; y < AMB_H; ++y)
            for (x = 0; x < AMB_W; ++x) {
                int t = LV_MAX3(p->c[y][x][0], p->c[y][x][1], p->c[y][x][2]);
                if (t > hi_max) hi_max = t;
            }
        want = hi_max > 4 ? LV_MIN(DARK_GAIN_MAX, DARK_TARGET * 256 / hi_max) : gain0;
        if (np) want = LV_MAX(want, gain0);
        gain = gain0 + (want - gain0) * dark / 256;
        viv += dark * 140 / 256;
        fl = hi_max < DARK_FLOOR_AT ? dark * (DARK_FLOOR_AT - hi_max) / DARK_FLOOR_AT : 0;
    }
    for (y = 0; y < AMB_H; ++y) {
        int cap = np ? np_ramp(y, NP_CAP_TOP, NP_CAP_TEXT, NP_CAP_FOOT) : np_ramp(y, CAP_TOP, CAP_TEXT, CAP_FOOT);
        for (x = 0; x < AMB_W; ++x) {
            unsigned char *c = p->c[y][x];
            int top = LV_MAX3(c[0], c[1], c[2]), d = LV_ABS(2 * x - AMB_W + 1);
            int edge_k = 256 - (np ? NP_EDGE : EDGE) * d * d / ((AMB_W - 1) * (AMB_W - 1));
            if (top) {
                int to = LV_MIN(top * gain / 256, cap) * edge_k / 256;
                for (ch = 0; ch < 3; ++ch) {
                    int v = LV_MAX(top - (top - c[ch]) * (256 + viv) / 256, 0);
                    c[ch] = (unsigned char)(v * to / top);
                }
            }
            if (fl) {
                int base = (22 - 14 * y / (AMB_H - 1)) * edge_k / 256 * fl / 256;
                c[0] = (unsigned char)LV_MIN(cap, c[0] + base);
                c[1] = (unsigned char)LV_MIN(cap, c[1] + base);
                c[2] = (unsigned char)LV_MIN(cap, c[2] + base + (base >> 2));
            }
        }
    }
}

static void amb_make(amb_pic *p, const unsigned *px, int side, int pale, int np) {
    int i, dark, rx = AMB_R, ry = AMB_R;
    amb_shrink(p, px, side);
    dark = pale ? 0 : amb_dark(p);
    if (dark) {
        amb_vivid(p, px, side, dark);
        rx = AMB_R + (dark * 3 + 128) / 256;
        ry = AMB_R + (dark * 4 + 128) / 256;
    }
    for (i = 0; i < PASSES; ++i) amb_box(p, rx, 1), amb_box(p, ry, 0);
    if (np) np_wash(p, pale ? NP_WASH_PALE : NP_WASH);
    amb_tone(p, pale, dark, np);
}

/* The shown colours over the screen, two channels in a word with 8 bits below the point: 8 instructions a px. A step
 * between two colours is under one level a px, and a fixed pattern of quarters hides the bands that would leave. */
static void amb_spread_to(unsigned *dst, int rows, const amb_pic *src, int dim, int pale, int top_shade) {
    static const unsigned char dither[2][2] = {{32, 160}, {224, 96}};
    int x, y, k, i, keep = 256 - dim, white = pale ? LIGHT_PAPER * dim : 0;
    for (y = 0; y < rows; ++y) {
        int at = LV_CLAMP(0, (2 * y + 1) * AMB_H * 128 / rows - 128, (AMB_H - 1) * 256), j = at >> 8, f = at & 255;
        int row_keep = keep;
        const unsigned char (*a)[3] = src->c[j], (*b)[3] = src->c[LV_MIN(j + 1, AMB_H - 1)];
        unsigned *to = dst + y * LVU_W, two[2], one[2];
        int v[AMB_W][3];
        if (top_shade && y < TOP_SHADE_H) {
            int t = (TOP_SHADE_H - y) * 256 / TOP_SHADE_H;
            int s = t * t * (768 - 2 * t) >> 16; /* smoothstep 0..256 */
            row_keep = keep * (256 - TOP_SHADE_MAX * s / 256) / 256;
        }
        for (x = 0; x < AMB_W; ++x)
            for (k = 0; k < 3; ++k) v[x][k] = ((a[x][k] * (256 - f) + b[x][k] * f) * row_keep >> 8) + white;
        for (i = 0; i < 2; ++i) one[i] = dither[y & 1][i], two[i] = one[i] << 16 | one[i];
        for (x = -1; x < AMB_W;
             ++x) { /* STEP px from one colour to the next; half of that before the first and after the last */
            const int *c = v[LV_MAX(x, 0)], *d = v[LV_MIN(x + 1, AMB_W - 1)];
            int n = x < 0 || x == AMB_W - 1 ? STEP / 2 : STEP, r = (d[2] - c[2]) / STEP, g = (d[1] - c[1]) / STEP,
                l = (d[0] - c[0]) / STEP;
            unsigned rl = ((unsigned)c[2] << 16) + (unsigned)c[0], m = (unsigned)c[1];
            unsigned drl = ((unsigned)r << 16) + (unsigned)l;
            for (i = 0; i < n; ++i, rl += drl, m += (unsigned)g)
                *to++ = 0xff000000u | ((rl + two[(i ^ (n == STEP)) & 1]) >> 8 & 0xff00ff) |
                        ((m + one[(i ^ (n == STEP)) & 1]) & 0xff00);
        }
    }
}

static void amb_spread(void) { amb_spread_to(amb.px, ROWS, &amb.shown, 0, lvu_host.light, 0); }

static int amb_near(const amb_pic *a, const amb_pic *b) { /* the same cover from another file */
    const unsigned char *p = &a->c[0][0][0], *q = &b->c[0][0][0];
    unsigned i;
    for (i = 0; i < sizeof *a; ++i)
        if (LV_ABS(p[i] - q[i]) > SAME) return 0;
    return 1;
}

void amb_give(const unsigned *px, int side, int fade) {
    amb_pic p;
    if (!px || side < AMB_H) return;
    if (!amb.px && !(amb.px = lvu_host.alloc(LVU_W * (LVU_H + LVU_OVER) * 4))) return;
    amb_make(&p, px, side, lvu_host.light, 1);
    if (amb.ready && amb_near(&p, &amb.to)) return;
    amb.from = amb.shown, amb.to = p, amb.t = 0, amb.fresh = 1;
    if (amb.ready && fade) return;
    amb.ready = 1, amb.t = FADE_MS, amb.shown = p;
    amb_fit();
}

void amb_fit(void) {
    if (!amb.ready) return;
    lvu_image_dsc(&amb.dsc, LVU_W, ROWS, amb.px, 0);
    amb_spread();
}

int amb_moving(void) { return amb.ready && amb.t < FADE_MS; }

int amb_step(unsigned dt) {
    const unsigned char *a = &amb.from.c[0][0][0], *b = &amb.to.c[0][0][0];
    unsigned char *s = &amb.shown.c[0][0][0];
    int left, f;
    unsigned i;
    if (!amb_moving()) return 0;
    amb.t = LV_MIN(amb.t + (amb.fresh && dt < FADE_MS ? 0 : (int)dt), FADE_MS), amb.fresh = 0;
    left = (FADE_MS - amb.t) * 256 / FADE_MS, f = 256 - left * left / 256;
    for (i = 0; i < sizeof amb.shown; ++i) s[i] = (unsigned char)(a[i] + (b[i] - a[i]) * f / 256);
    amb_spread();
    return 1;
}

int amb_dim(int dim) {
    if (dim == amb.dim) return 0;
    amb.dim = dim;
    return amb.ready;
}

int amb_draw(lv_layer_t *l, int opa) {
    if (!amb.ready) return 0;
    lvu_put_image(l, &amb.dsc, 0, -lvu_over, 256, opa);
    if (amb.dim > 0) {
        int dopa = (amb.dim * opa) >> 8;
        if (dopa > 0)
            lvu_put_fill(l, 0, -lvu_over, LVU_W, ROWS, lvu_host.light ? (LIGHT_PAPER * 0x010101u) : 0x000000u, dopa, 0);
    }
    return 1;
}

unsigned amb_top(void) {
    unsigned sum[3] = {0, 0, 0}, white = lvu_host.light ? (unsigned)LIGHT_PAPER * (unsigned)amb.dim / 256 : 0;
    int x, k;
    for (x = 0; x < AMB_W; ++x)
        for (k = 0; k < 3; ++k) sum[k] += amb.shown.c[0][x][k];
    for (k = 0; k < 3; ++k) sum[k] = sum[k] / AMB_W * (unsigned)(256 - amb.dim) / 256 + white;
    return sum[0] << 16 | sum[1] << 8 | sum[2];
}

int amb_ready(void) { return amb.ready; }

void amb_drop(void) {
    if (amb.px) lvu_host.release(amb.px);
    lv_memzero(&amb, sizeof amb);
}

void amb_bg_give(const unsigned *px, int side) {
    amb_pic p;
    unsigned sum[3] = {0, 0, 0};
    int x, k, keep = lvu_host.light ? 256 : 256 - TOP_SHADE_MAX;
    if (!px || side < AMB_H) {
        amb_bg_drop();
        return;
    }
    if (px == bg.src && bg.px) return;
    if (!bg.px && !(bg.px = lvu_host.alloc(LVU_W * (LVU_H + LVU_OVER) * 4))) return;
    amb_make(&p, px, side, lvu_host.light, 0);
    amb_spread_to(bg.px, LVU_H + LVU_OVER, &p, 0, lvu_host.light, !lvu_host.light);
    for (x = 0; x < AMB_W; ++x)
        for (k = 0; k < 3; ++k) sum[k] += p.c[0][x][k];
    bg.top = (sum[0] / AMB_W * (unsigned)keep / 256) << 16 | (sum[1] / AMB_W * (unsigned)keep / 256) << 8 |
             (sum[2] / AMB_W * (unsigned)keep / 256);
    lvu_image_dsc(&bg.dsc, LVU_W, LVU_H, bg.px + LVU_W * LVU_OVER, 0);
    bg.src = px;
}

int amb_bg_draw_opa(lv_layer_t *l, int opa) {
    if (!bg.px || opa <= 0) return 0;
    lvu_put_image(l, &bg.dsc, 0, 0, 256, opa);
    return 1;
}

int amb_bg_draw(lv_layer_t *l) { return amb_bg_draw_opa(l, 255); }

int amb_bg_ready(void) { return bg.px != NULL; }
unsigned amb_bg_at(int x, int y) {
    return bg.px ? ((const unsigned *)bg.dsc.data)[LV_CLAMP(0, y, LVU_H - 1) * LVU_W + LV_CLAMP(0, x, LVU_W - 1)] &
                       0xffffffu
                 : 0;
}
unsigned amb_bg_top(void) { return bg.px ? bg.top : 0; }
const unsigned *amb_bg_bar(void) { return bg.px; }

void amb_bg_drop(void) {
    amb_pblur_drop();
    if (bg.px) lvu_host.release(bg.px);
    lv_memzero(&bg, sizeof bg);
}

/* Progressive top blur + top darkening/brightening for scrolled blurred-bg lists.
 *
 * Uses a 2-level integer blur pyramid over the top 96 screen rows (30 status bar + 66 window):
 *   L1: 160 x 48 (2x box blur r=2 -> ~5 px Gaussian)
 *   L2:  80 x 24 (2x box blur r=2 -> ~14 px Gaussian)
 * Window rows smoothly blend L2 -> L1 -> L0 (sharp) with a smoothstep top scrim so status bar
 * icons and navbar title remain legible over bright (Dark) or dark (Light) covers. Partial
 * redraws (navbar button press, small title fade) blit the cached window strip in ~0.02 ms. */
#define PB_TOT (LVU_OVER + PBLUR_WIN_H)
#define PB_W1 (LVU_W / 2)
#define PB_H1 (PB_TOT / 2)
#define PB_W2 (LVU_W / 4)
#define PB_H2 (PB_TOT / 4)

static struct {
    unsigned *bar, *win, *l1, *l2, *tmp;
    lv_image_dsc_t win_dsc;
    unsigned gen;
    int valid;
} pb;

static inline __attribute__((always_inline)) unsigned pb_avg_lo(unsigned a, unsigned b) {
    return (a & b) + (((a ^ b) & 0xfefefefeu) >> 1);
}

static inline __attribute__((always_inline)) unsigned pb_avg_hi(unsigned a, unsigned b) {
    return (a | b) - (((a ^ b) & 0xfefefefeu) >> 1);
}

/* 5-tap separable box blur (r = 2): reciprocal multiply ((sum + 2) * 13108 >> 16) is exact / 5 for 0..1275. */
static void pb_box_r2(unsigned *buf, unsigned *tmp, int w, int h) {
    int x, y;
    for (y = 0; y < h; ++y) {
        const unsigned *s = buf + y * w;
        unsigned *o = tmp + y * w;
        unsigned p0 = s[0], p1 = s[1], p2 = s[2];
        unsigned srb = 3u * (p0 & 0x00ff00ffu) + (p1 & 0x00ff00ffu) + (p2 & 0x00ff00ffu);
        unsigned sg = 3u * (p0 >> 8 & 255u) + (p1 >> 8 & 255u) + (p2 >> 8 & 255u);
        for (x = 0; x < w; ++x) {
            unsigned r = (((srb & 0xffffu) + 2u) * 13108u) >> 16;
            unsigned g = ((sg + 2u) * 13108u) >> 16;
            unsigned b = (((srb >> 16) + 2u) * 13108u) >> 16;
            unsigned p_add = s[x + 3 < w ? x + 3 : w - 1];
            unsigned p_sub = s[x >= 2 ? x - 2 : 0];
            o[x] = 0xff000000u | r | g << 8 | b << 16;
            srb += (p_add & 0x00ff00ffu) - (p_sub & 0x00ff00ffu);
            sg += (p_add >> 8 & 255u) - (p_sub >> 8 & 255u);
        }
    }
    for (x = 0; x < w; ++x) {
        unsigned p0 = tmp[x], p1 = tmp[w + x], p2 = tmp[2 * w + x];
        unsigned srb = 3u * (p0 & 0x00ff00ffu) + (p1 & 0x00ff00ffu) + (p2 & 0x00ff00ffu);
        unsigned sg = 3u * (p0 >> 8 & 255u) + (p1 >> 8 & 255u) + (p2 >> 8 & 255u);
        for (y = 0; y < h; ++y) {
            unsigned r = (((srb & 0xffffu) + 2u) * 13108u) >> 16;
            unsigned g = ((sg + 2u) * 13108u) >> 16;
            unsigned b = (((srb >> 16) + 2u) * 13108u) >> 16;
            unsigned p_add = tmp[(y + 3 < h ? y + 3 : h - 1) * w + x];
            unsigned p_sub = tmp[(y >= 2 ? y - 2 : 0) * w + x];
            buf[y * w + x] = 0xff000000u | r | g << 8 | b << 16;
            srb += (p_add & 0x00ff00ffu) - (p_sub & 0x00ff00ffu);
            sg += (p_add >> 8 & 255u) - (p_sub >> 8 & 255u);
        }
    }
}

/* Vertically interpolate one row of `src` (w x h) at fixed-point `fy256`, scale by `wt` (0..256), add `white`. */
static void pb_row_v(unsigned *out, const unsigned *src, int w, int h, int fy256, unsigned wt, unsigned white) {
    int y0, y1, x;
    unsigned wy, iwy, wrb = white | (white << 16), wg = white << 8;
    const unsigned *r0, *r1;
    if (fy256 < 0) fy256 = 0;
    if (fy256 > ((h - 1) << 8)) fy256 = (h - 1) << 8;
    y0 = fy256 >> 8;
    y1 = y0 + 1 < h ? y0 + 1 : h - 1;
    wy = (unsigned)(fy256 & 255), iwy = 256u - wy;
    r0 = src + y0 * w, r1 = src + y1 * w;
    for (x = 0; x < w; ++x) {
        unsigned a = r0[x], b = r1[x];
        unsigned rb = (((a & 0x00ff00ffu) * iwy + (b & 0x00ff00ffu) * wy) >> 8) & 0x00ff00ffu;
        unsigned g = (((a & 0x0000ff00u) * iwy + (b & 0x0000ff00u) * wy) >> 8) & 0x0000ff00u;
        rb = (((rb * wt) >> 8) & 0x00ff00ffu) + wrb;
        g = (((g * wt) >> 8) & 0x0000ff00u) + wg;
        out[x] = 0xff000000u | rb | g;
    }
}

/* 4x dyadic horizontal upsample (80 -> 320): exact 1/8, 3/8, 5/8, 7/8 weights using 7 branchless avg ops per 4 px. */
static void pb_up4_row(unsigned *dst, const unsigned *row2, int w2) {
    int k;
    dst[0] = dst[1] = row2[0];
    for (k = 0; k < w2 - 1; ++k) {
        unsigned a = row2[k], b = row2[k + 1];
        unsigned m = pb_avg_lo(a, b);
        unsigned q1 = pb_avg_hi(a, m);
        unsigned q3 = pb_avg_hi(b, m);
        dst[4 * k + 2] = pb_avg_lo(a, q1);
        dst[4 * k + 3] = pb_avg_lo(m, q1);
        dst[4 * k + 4] = pb_avg_lo(m, q3);
        dst[4 * k + 5] = pb_avg_lo(b, q3);
    }
    dst[4 * w2 - 2] = dst[4 * w2 - 1] = row2[w2 - 1];
}

static int pb_scrim_at(int sy, int ramp, int light) {
    int u = (PB_TOT - sy) * 256 / PB_TOT;
    int u2 = (u * u * (768 - 2 * u)) >> 16;
    int ms = light ? 176 : 136;
    return ((ms * u2) >> 8) * ramp >> 8;
}

static int pb_alloc(void) {
    if (pb.bar) return 1;
    pb.bar = lvu_host.alloc(LVU_W * LVU_OVER * 4);
    pb.win = lvu_host.alloc(LVU_W * PBLUR_WIN_H * 4);
    pb.l1 = lvu_host.alloc(PB_W1 * PB_H1 * 4);
    pb.l2 = lvu_host.alloc(PB_W2 * PB_H2 * 4);
    pb.tmp = lvu_host.alloc(PB_W1 * PB_H1 * 4);
    if (!pb.bar || !pb.win || !pb.l1 || !pb.l2 || !pb.tmp) {
        amb_pblur_drop();
        return 0;
    }
    lvu_image_dsc(&pb.win_dsc, LVU_W, PBLUR_WIN_H, pb.win, 0);
    return 1;
}

void amb_pblur_run(lv_layer_t *l, int ramp, unsigned bar_fill, void (*draw_over)(lv_layer_t *l)) {
    int full = l->_clip_area.x1 <= 0 && l->_clip_area.x2 >= LVU_W - 1 && l->_clip_area.y1 <= 0 &&
               l->_clip_area.y2 >= PBLUR_WIN_H - 1;
    int x, y, wy, sy, pitch, light = lvu_host.light;
    unsigned *fb, row1[PB_W1], row2[PB_W2];
    if (!pb_alloc()) return;
    if (!full) {
        if (pb.valid) lvu_put_image(l, &pb.win_dsc, 0, 0, 256, 255);
        return;
    }
    lvu_flush_layer(l);
    if (!l->draw_buf || !l->draw_buf->data) return;
    fb = (unsigned *)l->draw_buf->data;
    pitch = (int)(l->draw_buf->header.stride / 4);
    fb -= l->buf_area.y1 * pitch + l->buf_area.x1;

    if (bg.px) {
        lv_memcpy(pb.bar, bg.px, LVU_W * LVU_OVER * 4);
    } else {
        unsigned fill = 0xff000000u | (bar_fill & 255u) << 16 | (bar_fill & 0xff00u) | (bar_fill >> 16 & 255u);
        for (x = 0; x < LVU_W * LVU_OVER; ++x) pb.bar[x] = fill;
    }
    if (draw_over) lvu_draw_over(pb.bar, LVU_OVER, draw_over);

    /* 2x2 downsample (pb.bar[0..29] + fb[0..65]) -> pb.l1 (160 x 48) */
    for (y = 0; y < PB_H1; ++y) {
        int s0 = y * 2, s1 = s0 + 1;
        const unsigned *r0 = s0 < LVU_OVER ? pb.bar + s0 * LVU_W : fb + (s0 - LVU_OVER) * pitch;
        const unsigned *r1 = s1 < LVU_OVER ? pb.bar + s1 * LVU_W : fb + (s1 - LVU_OVER) * pitch;
        unsigned *o = pb.l1 + y * PB_W1;
        for (x = 0; x < PB_W1; ++x)
            o[x] = pb_avg_lo(pb_avg_hi(r0[2 * x], r0[2 * x + 1]), pb_avg_hi(r1[2 * x], r1[2 * x + 1]));
    }
    pb_box_r2(pb.l1, pb.tmp, PB_W1, PB_H1);
    pb_box_r2(pb.l1, pb.tmp, PB_W1, PB_H1);

    /* 2x2 downsample pb.l1 -> pb.l2 (80 x 24) */
    for (y = 0; y < PB_H2; ++y) {
        const unsigned *r0 = pb.l1 + (y * 2) * PB_W1, *r1 = pb.l1 + (y * 2 + 1) * PB_W1;
        unsigned *o = pb.l2 + y * PB_W2;
        for (x = 0; x < PB_W2; ++x)
            o[x] = pb_avg_lo(pb_avg_hi(r0[2 * x], r0[2 * x + 1]), pb_avg_hi(r1[2 * x], r1[2 * x + 1]));
    }
    pb_box_r2(pb.l2, pb.tmp, PB_W2, PB_H2);
    pb_box_r2(pb.l2, pb.tmp, PB_W2, PB_H2);

    /* Output 1: status bar strip (screen y 0..29) from L2 + top scrim (row-by-row vertical + 4x dyadic horizontal) */
    for (sy = 0; sy < LVU_OVER; ++sy) {
        int sc = pb_scrim_at(sy, ramp, light);
        unsigned k = (unsigned)(256 - sc), white = light ? ((255u * (unsigned)sc) >> 8) : 0u;
        pb_row_v(row2, pb.l2, PB_W2, PB_H2, sy * 64 - 96, k, white);
        pb_up4_row(pb.bar + sy * LVU_W, row2, PB_W2);
    }

    /* Output 2: window top (y 0..PBLUR_WIN_H-1) blending L2 -> L1 -> L0 + top scrim */
    for (wy = 0; wy < PBLUR_WIN_H; ++wy) {
        int b = (PBLUR_WIN_H - 1 - wy) * 256 / (PBLUR_WIN_H - 1);
        int bt = (b * b * (768 - 2 * b)) >> 16;
        int sc, fy1, fy2, k;
        unsigned *dst_fb = fb + wy * pitch, *dst_w = pb.win + wy * LVU_W;
        unsigned row_k, white;
        sy = LVU_OVER + wy;
        sc = pb_scrim_at(sy, ramp, light);
        row_k = (unsigned)(256 - sc);
        white = light ? ((255u * (unsigned)sc) >> 8) : 0u;
        fy1 = sy * 128 - 64;
        fy2 = sy * 64 - 96;
        if (bt >= 128) {
            unsigned mix = (unsigned)((bt - 128) * 2);
            unsigned w1 = ((256u - mix) * row_k) >> 8, w2 = (mix * row_k) >> 8;
            pb_row_v(row1, pb.l1, PB_W1, PB_H1, fy1, w1, 0u);
            pb_row_v(row2, pb.l2, PB_W2, PB_H2, fy2, w2, white);
            pb_up4_row(dst_w, row2, PB_W2);
            dst_fb[0] = dst_w[0] = 0xff000000u | ((row1[0] & 0x00ffffffu) + (dst_w[0] & 0x00ffffffu));
            for (k = 0; k < PB_W1 - 1; ++k) {
                unsigned a = row1[k], c = row1[k + 1], m = pb_avg_hi(a, c);
                unsigned c1a = pb_avg_lo(a, m), c1b = pb_avg_lo(c, m);
                int x1 = 2 * k + 1, x2 = x1 + 1;
                dst_fb[x1] = dst_w[x1] = 0xff000000u | ((c1a & 0x00ffffffu) + (dst_w[x1] & 0x00ffffffu));
                dst_fb[x2] = dst_w[x2] = 0xff000000u | ((c1b & 0x00ffffffu) + (dst_w[x2] & 0x00ffffffu));
            }
            dst_fb[LVU_W - 1] = dst_w[LVU_W - 1] =
                0xff000000u | ((row1[PB_W1 - 1] & 0x00ffffffu) + (dst_w[LVU_W - 1] & 0x00ffffffu));
        } else {
            unsigned mix = (unsigned)(bt * 2);
            unsigned w0 = ((256u - mix) * row_k) >> 8, w1 = (mix * row_k) >> 8;
            unsigned d0;
            pb_row_v(row1, pb.l1, PB_W1, PB_H1, fy1, w1, white);
            d0 = dst_fb[0];
            dst_fb[0] = dst_w[0] = 0xff000000u | ((((d0 & 0x00ff00ffu) * w0 >> 8) & 0x00ff00ffu) |
                                                  (((d0 & 0x0000ff00u) * w0 >> 8) & 0x0000ff00u)) +
                                                     (row1[0] & 0x00ffffffu);
            for (k = 0; k < PB_W1 - 1; ++k) {
                unsigned a = row1[k], c = row1[k + 1], m = pb_avg_hi(a, c);
                unsigned c1a = pb_avg_lo(a, m) & 0x00ffffffu, c1b = pb_avg_lo(c, m) & 0x00ffffffu;
                int x1 = 2 * k + 1, x2 = x1 + 1;
                unsigned p1 = dst_fb[x1], p2 = dst_fb[x2];
                unsigned s1 =
                    (((p1 & 0x00ff00ffu) * w0 >> 8) & 0x00ff00ffu) | (((p1 & 0x0000ff00u) * w0 >> 8) & 0x0000ff00u);
                unsigned s2 =
                    (((p2 & 0x00ff00ffu) * w0 >> 8) & 0x00ff00ffu) | (((p2 & 0x0000ff00u) * w0 >> 8) & 0x0000ff00u);
                dst_fb[x1] = dst_w[x1] = 0xff000000u | (s1 + c1a);
                dst_fb[x2] = dst_w[x2] = 0xff000000u | (s2 + c1b);
            }
            d0 = dst_fb[LVU_W - 1];
            dst_fb[LVU_W - 1] = dst_w[LVU_W - 1] = 0xff000000u | ((((d0 & 0x00ff00ffu) * w0 >> 8) & 0x00ff00ffu) |
                                                                  (((d0 & 0x0000ff00u) * w0 >> 8) & 0x0000ff00u)) +
                                                                     (row1[PB_W1 - 1] & 0x00ffffffu);
        }
    }
    pb.valid = 1;
    ++pb.gen;
}

/* Shared frozen backdrop + pre-blurred glass source for menus, numpad, and modals.
 * Captures the live framebuffer once when an overlay opens, so subsequent frames skip redrawing
 * the page below (via LV_EVENT_COVER_CHECK) and skip per-frame lv_draw_blur inside glass panels. */
static struct {
    unsigned *crisp, *blur;
    lv_image_dsc_t crisp_dsc;
    int y0, h, scrim_opa, active;
    const void *owner;
} frz;

static void frz_blur_1q(unsigned *dst, const unsigned *src, int w, int h) {
    int dw = (w + 3) / 4, dh = (h + 3) / 4, x, y, dx, dy;
    unsigned *a = lvu_host.alloc((unsigned)(dw * dh * 4));
    unsigned *b = lvu_host.alloc((unsigned)(dw * dh * 4));
    unsigned row2[LVU_W / 4];
    if (!a || !b) {
        if (a) lvu_host.release(a);
        if (b) lvu_host.release(b);
        lv_memcpy(dst, src, (size_t)w * (size_t)h * 4u);
        return;
    }
    /* Fast 4x4 downsample (full rows via SWAR avg, optional tail row exact) */
    for (dy = 0; dy < h / 4; ++dy) {
        const unsigned *r0 = src + (dy * 4 + 0) * w;
        const unsigned *r1 = src + (dy * 4 + 1) * w;
        const unsigned *r2 = src + (dy * 4 + 2) * w;
        const unsigned *r3 = src + (dy * 4 + 3) * w;
        unsigned *o = a + dy * dw;
        for (dx = 0; dx < dw; ++dx) {
            int sx = dx * 4;
            unsigned t0 = pb_avg_lo(pb_avg_hi(r0[sx], r0[sx + 1]), pb_avg_hi(r0[sx + 2], r0[sx + 3]));
            unsigned t1 = pb_avg_lo(pb_avg_hi(r1[sx], r1[sx + 1]), pb_avg_hi(r1[sx + 2], r1[sx + 3]));
            unsigned t2 = pb_avg_lo(pb_avg_hi(r2[sx], r2[sx + 1]), pb_avg_hi(r2[sx + 2], r2[sx + 3]));
            unsigned t3 = pb_avg_lo(pb_avg_hi(r3[sx], r3[sx + 1]), pb_avg_hi(r3[sx + 2], r3[sx + 3]));
            o[dx] = pb_avg_lo(pb_avg_hi(t0, t1), pb_avg_hi(t2, t3));
        }
    }
    if (h & 3) {
        int y0 = (h / 4) * 4, rows = h - y0;
        unsigned *o = a + (h / 4) * dw;
        for (dx = 0; dx < dw; ++dx) {
            unsigned sr = 0, sg = 0, sb = 0, cnt = (unsigned)(rows * 4);
            for (y = y0; y < h; ++y)
                for (x = dx * 4; x < dx * 4 + 4; ++x) {
                    unsigned p = src[y * w + x];
                    sr += p & 255u, sg += (p >> 8) & 255u, sb += (p >> 16) & 255u;
                }
            o[dx] = 0xff000000u | (sr / cnt) | ((sg / cnt) << 8) | ((sb / cnt) << 16);
        }
    }
    /* 3-pass separable r=2 box blur (~11 px Gaussian at full scale) */
    pb_box_r2(a, b, dw, dh);
    pb_box_r2(a, b, dw, dh);
    pb_box_r2(a, b, dw, dh);
    /* Row-by-row vertical SWAR + 4x dyadic horizontal upsample */
    for (y = 0; y < h; ++y) {
        pb_row_v(row2, a, dw, dh, y * 64 - 96, 256u, 0u);
        pb_up4_row(dst + y * w, row2, dw);
    }
    lvu_host.release(a);
    lvu_host.release(b);
}

int lvu_freeze_ready(const void *owner) { return frz.crisp && frz.owner == owner; }
int lvu_freeze_active(void) { return frz.active && frz.blur != NULL; }
void lvu_freeze_set_scrim(int opa) { frz.scrim_opa = opa; }
int lvu_freeze_scrim(void) { return frz.scrim_opa; }

int lvu_freeze_capture(lv_layer_t *l, const void *owner, int y0, int h) {
    unsigned *fb;
    int pitch, y;
    if (!l || l->buf_area.y1 < 0 || !l->draw_buf || !l->draw_buf->data) return 0;
    if (y0 < 0 || h <= 0 || y0 + h > LVU_H) return 0;
    lvu_flush_layer(l);
    if (frz.crisp && (frz.h != h || frz.y0 != y0)) lvu_freeze_drop(NULL);
    if (!frz.crisp) {
        frz.crisp = lvu_host.alloc((unsigned)(LVU_W * h * 4));
        frz.blur = lvu_host.alloc((unsigned)(LVU_W * h * 4));
        if (!frz.crisp || !frz.blur) {
            lvu_freeze_drop(NULL);
            return 0;
        }
    }
    fb = (unsigned *)l->draw_buf->data;
    pitch = (int)(l->draw_buf->header.stride / 4);
    fb -= l->buf_area.y1 * pitch + l->buf_area.x1;
    for (y = 0; y < h; ++y) lv_memcpy(frz.crisp + y * LVU_W, fb + (y0 + y) * pitch, LVU_W * 4);
    frz_blur_1q(frz.blur, frz.crisp, LVU_W, h);
    lvu_image_dsc(&frz.crisp_dsc, LVU_W, h, frz.crisp, 0);
    frz.y0 = y0, frz.h = h, frz.owner = owner, frz.active = 1;
    return 1;
}

void lvu_freeze_draw_crisp(lv_layer_t *l) {
    if (!frz.crisp) return;
    lvu_put_image(l, &frz.crisp_dsc, 0, frz.y0, 256, 255);
}

int lvu_freeze_draw_glass_bg(lv_layer_t *l, int x, int y, int w, int h, int radius, int blur_opa) {
    lv_image_dsc_t sub;
    lv_draw_image_dsc_t img;
    lv_area_t coords;
    int sub_h;
    if (!frz.active || !frz.blur || blur_opa <= 0) return 0;
    if (x < 0 || x + w > LVU_W || y < frz.y0 || y >= frz.y0 + frz.h) return 0;
    sub_h = LV_MIN(h, frz.y0 + frz.h - y);
    if (sub_h <= 0) return 0;
    lv_memzero(&sub, sizeof sub);
    sub.header.magic = LV_IMAGE_HEADER_MAGIC;
    sub.header.cf = LV_COLOR_FORMAT_XRGB8888;
    sub.header.w = (uint32_t)w & 0xffffu;
    sub.header.h = (uint32_t)sub_h & 0xffffu;
    sub.header.stride = (uint32_t)(LVU_W * 4) & 0xffffu;
    sub.data_size = (uint32_t)(LVU_W * sub_h * 4);
    sub.data = (const uint8_t *)(frz.blur + (y - frz.y0) * LVU_W + x);
    lv_draw_image_dsc_init(&img);
    img.src = &sub;
    img.opa = (lv_opa_t)blur_opa;
    img.clip_radius = radius;
    coords.x1 = x, coords.y1 = y, coords.x2 = x + w - 1, coords.y2 = y + h - 1;
    lv_draw_image(l, &img, &coords);
    return 1;
}

void lvu_freeze_drop(const void *owner) {
    if (owner && frz.owner != owner) return;
    if (frz.crisp) lvu_host.release(frz.crisp);
    if (frz.blur) lvu_host.release(frz.blur);
    lv_memzero(&frz, sizeof frz);
}

const unsigned *amb_pblur_bar(void) { return pb.valid ? pb.bar : NULL; }
unsigned amb_pblur_gen(void) { return pb.gen; }
void amb_pblur_invalidate(void) { pb.valid = 0; }

void amb_pblur_drop(void) {
    if (pb.bar) lvu_host.release(pb.bar);
    if (pb.win) lvu_host.release(pb.win);
    if (pb.l1) lvu_host.release(pb.l1);
    if (pb.l2) lvu_host.release(pb.l2);
    if (pb.tmp) lvu_host.release(pb.tmp);
    lv_memzero(&pb, sizeof pb);
}

void lvu_blur_2x(unsigned *dst, const unsigned *fb, int pitch, int fb_w, int fb_h, int x, int y, int w, int h,
                 unsigned *a, unsigned *b) {
    int hw = w >> 1, hh = h >> 1, dx, dy;
    if (hw < 4 || hh < 4) return;
    for (dy = 0; dy < hh; ++dy) {
        int sy0 = LV_CLAMP(0, y + dy * 2, fb_h - 1);
        int sy1 = LV_CLAMP(0, y + dy * 2 + 1, fb_h - 1);
        const unsigned *r0 = fb + sy0 * pitch;
        const unsigned *r1 = fb + sy1 * pitch;
        unsigned *o = a + dy * hw;
        for (dx = 0; dx < hw; ++dx) {
            int sx0 = LV_CLAMP(0, x + dx * 2, fb_w - 1);
            int sx1 = LV_CLAMP(0, x + dx * 2 + 1, fb_w - 1);
            o[dx] = pb_avg_lo(pb_avg_hi(r0[sx0], r0[sx1]), pb_avg_hi(r1[sx0], r1[sx1]));
        }
    }
    pb_box_r2(a, b, hw, hh);
    pb_box_r2(a, b, hw, hh);
    pb_box_r2(a, b, hw, hh);
    for (dy = 0; dy < hh; ++dy) {
        const unsigned *s = a + dy * hw;
        unsigned *o = dst + (dy * 2) * w;
        o[0] = s[0];
        for (dx = 0; dx < hw - 1; ++dx) {
            unsigned p0 = s[dx], p1 = s[dx + 1], m = pb_avg_hi(p0, p1);
            o[2 * dx + 1] = pb_avg_lo(p0, m);
            o[2 * dx + 2] = pb_avg_lo(p1, m);
        }
        o[w - 1] = s[hw - 1];
    }
    for (dy = 0; dy < hh - 1; ++dy) {
        const unsigned *r0 = dst + (dy * 2) * w, *r2 = dst + (dy * 2 + 2) * w;
        unsigned *o = dst + (dy * 2 + 1) * w;
        for (dx = 0; dx < w; ++dx) o[dx] = pb_avg_lo(r0[dx], r2[dx]);
    }
    lv_memcpy(dst + (h - 1) * w, dst + (h - 2) * w, (size_t)w * 4u);
}
