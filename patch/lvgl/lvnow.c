/* The LVGL Now Playing page: the cover on its way from the page below, the controls and the finger
 * (docs/modules/lvgl-player.md "Now Playing"). patch/lvplay.c is the stock side.
 *
 * One LVGL object, `root`, covers the screen and draws the page; only the title and the artist are labels, for LVGL's own
 * scrolling. How far it is open is one number, now.p: a spring takes it to 1 or 0, a finger that pulls the page down holds
 * it, and the colour, the texts and the cover's place follow it. Places are the stock-drawn page's (tools/mod_nowplaying.py).
 * The lyrics (patch/lvgl/lvlyr.c) and the track information (patch/lvgl/lvinf.c) are its other sides: now.side, 0 the cover, 1
 * and 2 these, moves them across, and the cover between its place and a small one at the top left, beside the title and the
 * artist.
 */
#include "lvcore.h"
#include "src/misc/lv_area_private.h" /* lv_area_intersect */

#define SPRING 0.025f /* critically damped, per ms, as the album page's */
#define SOLID 0.55f /* now.p from which the page hides what is under it */
#define TEXT_FROM 0.35f /* ... from which its texts and buttons appear */
#define SHADOW_FROM 0.9f /* ... and the cover's shadow */
#define RISE 40 /* the px they come up */
#define PULL 330 /* the px of a pull down from open to closed */
#define SLACK 10 /* the px a contact moves before it is a pull or a swipe */
#define SIDE 30 /* the px of a swipe to the left that opens a server track's lyrics */
#define FLICK 0.3f /* px a ms: a swipe this fast goes its way, a slower one to the nearer side */
#define SPEED_MS 80 /* ... measured over this long */
#define SAMPLES 8
#define SMALL_W 0.022f /* the paused cover's springs, as np_shrink_tab and np_grow_tab: per ms */
#define GROW_W 0.018f
#define GROW_Z 0.75f

#define TITLE_Y BY(305, 297)
#define TITLE_H 24
#define ARTIST_Y BY(329, 321)
#define ARTIST_H 22
#define TEXT_W BY(182, 198)
#define DISC_Y BY(306, 298)
#define DISC 44
#define FAV_X BY(210, 218)
#define MORE_X BY(254, 262)
#define BAR_X BY(28, 20)
#define BAR_W BY(264, 280)
#define BAR_Y BY(363, 358) /* its middle */
#define BAR_TOP BY(348, 343)
#define TIMES_Y BY(379, 374)
#define TIMES_H 18
#define TIMES_W 72
#define DOTS_X 145
#define DOTS_Y BY(384, 379)
#define ROW_Y 392
#define GRAB_X 100
#define GRAB_W 120
#define GRAB_H 44
#define GRAB_Y BY(0, -28)
#define ART (now.m->art) /* the cover's side, its place, and its side while paused */
#define ART_X ((LVU_W - ART) / 2)
#define ART_Y BY(NP_ART_Y, 2)
#define ART_SMALL (ART - NP_ART + NP_ART_SMALL)
#define SMALL_SIDE 44 /* the cover beside the lyrics ... */
#define SMALL_X BY(28, 20)
#define SMALL_Y BY(NP_ART_Y, 2) /* top-aligned with page 1's album cover (ART_Y) */
#define HEAD_X BY(84, 76) /* ... and the title and the artist beside it */
#define HEAD_W BY(208, 224)
#define HUE_MS 380 /* a change of the page's colours */
#define SIDE_DIM 72 /* 256ths the blurred ground is darker beside the lyrics: they stand on its brighter part too */
#define IDLE_DIM 128 /* 256ths the blurred ground is darker behind the fullscreen idle cover */
#define IDLE_COVER_Y BY(33, 18) /* centred 320 px cover + title/artist block in 450 px (bar) or 480 px (whole screen) */
#define IDLE_TEXT_GAP 18
#define IDLE_TITLE_Y (IDLE_COVER_Y + LVU_W + IDLE_TEXT_GAP)
#define IDLE_ARTIST_Y (IDLE_TITLE_Y + TITLE_H)
#define IDLE_TEXT_X 20
#define IDLE_TEXT_W (LVU_W - 2 * IDLE_TEXT_X)
#define IDLE_OUT 0.25f /* normal controls & text fade out before cover reaches TITLE_Y */
#define IDLE_IN 0.50f /* centred idle title & artist fade in after controls are gone */
#define TURN_MS 300 /* ... and of the cover, at another track */
#define TURN_WAY (LVU_W - ART_X) /* how far the covers go: the new one begins just off the screen */
#define TURN_SHRINK 0.08f /* of the old one's side */

#define LAST 2 /* the information, the last side */

enum { ON_NONE, ON_BUTTON, ON_BAR, ON_PULL, ON_SIDE, ON_LYR, ON_INFO, ON_IGNORED, ON_IDLE }; /* what the contact is */

static const struct {
    short x, w;
} slot[5] = {{4, 56}, {64, 60}, {124, 72}, {196, 60}, {260, 56}}; /* mode, previous, play, next, queue */
static const short slot_ask[5] = {LVN_MODE, LVN_PREV, LVN_PLAY, LVN_NEXT, LVN_QUEUE};

static struct {
    const lvn_model *m;
    lv_obj_t *root, *title, *artist;
    lv_image_dsc_t small, cover;
    int up, want, rolling;
    float p, v, behind; /* how far it is open, its speed a ms */
    int (*from)(int *x, int *y, int *side);
    void (*closed)(void);
    unsigned then;
    float z, zv; /* the cover's size: 1 full, 0 as while paused */
    float thick, dots_a; /* the progress bar: 1 as under a finger; 1 page dots, 0 Center Info */
    int what, hit, x0, y0, y1, at,
        hold; /* the contact, what it began on, where; where a pull began; the second it is on */
    float p0;
    unsigned roll_ms; /* of the round the title and the artist go together */
    float side, sv, sbehind, side0; /* 0 the cover, 1 the lyrics, 2 the information; its speed; where a swipe began */
    float full, fv, fbehind; /* 0 the controls, 1 the lyrics have the screen; its speed */
    int fwant, growing;
    int swant, sliding, slides, x1, vert; /* a swipe moves the sides from x1; a contact on the lines goes up or down */
    struct {
        unsigned t;
        int x;
    } at_x[SAMPLES];
    unsigned nx;
    unsigned hue[2], hue_from[2], hue_to[2]; /* the colours, top and bottom: shown, left, going to */
    int hue_ms, turn_ms; /* how long the colours and the cover have been changing, -1 at rest */
    int hue_new, turn_new; /* a change no frame has shown yet: its time does not run */
    lv_image_dsc_t old, thumb; /* the cover that leaves; the small one */
    lv_image_dsc_t fit, old_fit; /* uncropped pictures for Idle Display */
    int turn_dir; /* 1 it leaves to the left, -1 to the right */
    const unsigned *shown; /* the picture shown */
    int over_new, arranged; /* the rows above the page were drawn; layout fitted to lvu_over */
    char head[3][256]; /* title, artist, and optional podcast date/duration beside the small cover */
    int idle, idle_moving, idle_prev_side, idle_prev_full;
    float idle_p, idle_v, idle_behind; /* 0 normal, 1 fullscreen idle cover */
    float qfade; /* 0..1 while Queue morphs over Now Playing */
    unsigned touched; /* incremented on touch activity on now.root */
    int morph_on, morph_x, morph_y, morph_side; /* one-shot open morph box (e.g. from Control Center) */
} now;

static struct {
    int on, x, y, side;
} lvn_mf;

int lvu_over;

static unsigned lvn_thumb[SMALL_SIDE * SMALL_SIDE]; /* the small cover's pixels */

static lvu_roll title, artist;

static int mix(int a, int b, float t) { return a + (int)((float)(b - a) * t + (b > a ? 0.5f : -0.5f)); }
static float part(float x) { return LV_CLAMP(0.0f, x, 1.0f); }
static unsigned ink(unsigned rgb, float a) { return rgb | (unsigned)(255 - (int)(a * 255)) << 24; }

int lvn_up(void) { return now.up; }
int lvn_shown(void) { return now.up ? (int)(part(now.p) * LVU_SHOWN) : 0; }
int lvn_lent(void) { return now.up && now.from && now.m->home; }

static float ease(int ms, int of) { /* out, 0..1 */
    float t = 1 - (float)LV_MIN(ms, of) / (float)of;
    return 1 - t * t * t;
}
static int has_lines(void) { return now.m->kind == LVN_MUSIC && now.m->ly.count > 0; }
static int last_side(void) { return (now.m->kind == LVN_RADIO || now.m->empty) ? 0 : LAST; }
static int is_spoken(void) { return now.m->kind == LVN_PODCAST || now.m->kind == LVN_BOOK; }
static int off_x(void) { return -(int)(now.side * LVU_W + 0.5f); } /* the cover side's x */

/* Drawing. */
/* The cover's side when the page is open: an even number of px from the full one, so that it stays centred. */
static int side_now(void) {
    float s = (float)ART_SMALL + (float)(NP_ART - NP_ART_SMALL) * now.z;
    return ART - 2 * (int)(((float)ART - s) / 2 + (s > (float)ART ? -0.5f : 0.5f));
}

/* The shadow of a cover of `side` px at (x, y): the picture's four corners at the cover's, each up to the middle, and only
 * where the cover does not hide it, for it costs by the pixel. */
static void put_shadow(lv_layer_t *l, const lv_image_dsc_t *g, int x, int y, int side, int opa) {
    int in = NP_ART_R + 1, i;
    lv_area_t was = l->_clip_area;
    for (i = 0; i < 8; ++i) {
        int right = i & 1, low = i & 2, ox = right ? x + side - NP_ART : x, oy = low ? y + side - NP_ART : y;
        lv_area_t a = {x - NP_SHADOW_PAD, y - NP_SHADOW_PAD, x + (side + !right) / 2 - 1,
                       y + in - 1}; /* the top of the left half */
        if (i & 4) a.y1 = y + in, a.y2 = y + (side + !low) / 2 - 1, a.x2 = x + in - 1; /* its side */
        if (right) lv_area_set(&a, 2 * x + side - 1 - a.x2, a.y1, 2 * x + side - 1 - a.x1, a.y2);
        if (low) lv_area_set(&a, a.x1, 2 * y + side - 1 - a.y2, a.x2, 2 * y + side - 1 - a.y1);
        if (lv_area_intersect(&l->_clip_area, &was, &a))
            lvu_put_image(l, g, ox - NP_SHADOW_PAD, oy - NP_SHADOW_PAD, 256, opa);
    }
    l->_clip_area = was;
}

static void put_shade(lv_layer_t *l, int x, int y, int side, float a) {
    const lv_image_dsc_t *g = lvu_pic_of("np_shadow");
    int dim = LV_CLAMP(0, side_now() - ART_SMALL, NP_ART - NP_ART_SMALL), opa;
    if (!g) return;
    dim = NP_SHADOW_DIM + (255 - NP_SHADOW_DIM) * dim / (NP_ART - NP_ART_SMALL);
    opa = (int)((float)dim * a);
    if (lvu_host.light) opa = opa * 3 / 5;
    put_shadow(l, g, x, y, side, opa);
}

/* Fade from the normal crop to the whole image as the idle square grows. Both tracks use their own
 * aspect ratios during a turn. The fitted picture's longer edge is always LVU_W. */
static void put_art(lv_layer_t *l, const lv_image_dsc_t *d, const lv_image_dsc_t *fit, int x, int y, int side, int r,
                    int opa, float ic) {
    if (ic > 0 && fit->data) {
        int w = LV_MAX(1, (fit->header.w * side + LVU_W / 2) / LVU_W);
        int h = LV_MAX(1, (fit->header.h * side + LVU_W / 2) / LVU_W);
        if (fit->header.w == fit->header.h) {
            lvu_put_rect_r(l, fit, x, y, side, side, r, opa);
        } else {
            if (ic < 1) lvu_put_cover_r(l, d, x, y, side, r, (int)(opa * (1 - ic)));
            lvu_put_rect_r(l, fit, x + (side - w) / 2, y + (side - h) / 2, w, h, r, (int)(opa * ic));
        }
    } else
        lvu_put_cover_r(l, d, x, y, side, r, opa);
}

/* Another track's cover: the old one leaves, a little smaller, and the new one follows it in. Both stay opaque and the
 * screen's edges cut them, so only the leaving one is scaled. */
static void put_turn(lv_layer_t *l, int x, int y, int side) {
    float e = ease(now.turn_ms, TURN_MS), ic = part(now.idle_p);
    int way = LVU_W - x;
    int gone = (int)(e * way + 0.5f), old = side - 2 * (int)((float)side * TURN_SHRINK * e / 2 + 0.5f);
    int in = x + now.turn_dir * (way - gone);
    int r = ic > 0 ? (int)((float)cover_radius(side) * (1.0f - ic) + 0.5f) : cover_radius(side);
    put_art(l, &now.old, &now.old_fit, x + (side - old) / 2 - now.turn_dir * gone, y + (side - old) / 2, old, r, 255,
            ic);
    if (ic < 1) put_shade(l, in, y, side, 1 - ic);
    put_art(l, &now.cover, &now.fit, in, y, side, r, 255, ic);
}

static void put_cover(lv_layer_t *l) {
    const lv_image_dsc_t *d = now.m->cover ? &now.cover : &now.small;
    int full = side_now(), side = full, x = ART_X + (ART - side) / 2, y = ART_Y + (ART - side) / 2;
    int fx, fy, fside, opa = 255, r;
    float p = part(now.p), s = part(now.side), ic = part(now.idle_p);
    if (lyq_morphing()) return; /* Queue draws the single morphing hero cover during its open/close */
    side = mix(side, SMALL_SIDE, s), x = mix(x, SMALL_X, s), y = mix(y, SMALL_Y, s);
    if (ic > 0) side = mix(side, LVU_W, ic), x = mix(x, 0, ic), y = mix(y, IDLE_COVER_Y, ic);
    if (p >= 1 && s >= 1 && ic <= 0) {
        lvu_put_image(l, &now.thumb, x, y, 256, 255);
        return;
    }
    if (p >= 1 && s <= 0 && now.turn_ms >= 0) {
        put_turn(l, x, y, side);
        return;
    }
    r = ic > 0  ? (int)((float)cover_radius(full) * (1.0f - ic) + 0.5f)
        : s > 0 ? mix(cover_radius(full), cover_radius(SMALL_SIDE), s)
                : cover_radius(full);
    if (p < 1) {
        if (now.want && now.morph_on) {
            fx = now.morph_x, fy = now.morph_y, fside = now.morph_side;
            r = mix(cover_radius(fside), r, p);
        } else if (!now.m->home || !now.from ||
                   !now.from(&fx, &fy, &fside)) { /* nowhere to come from: it grows in its place */
            fside = side * 4 / 5, fx = x + (side - fside) / 2, fy = y + (side - fside) / 2;
            opa = (int)(255 * part(p * 1.5f));
        } else {
            r = mix(cover_radius(fside), r, p);
        }
        side = mix(fside, side, p), x = mix(fx, x, p), y = mix(fy, y, p);
    }
    if (p > SHADOW_FROM && s < 1 && ic < 1)
        put_shade(l, x, y, side, (p - SHADOW_FROM) / (1 - SHADOW_FROM) * (1 - s) * (1 - s) * (1 - ic));
    put_art(l, d, &now.fit, x, y, side, r, opa, ic);
}

/* A picture in the middle of a box, another one under the finger. */
static void put_button(lv_layer_t *l, const char *up, const char *down, int ask, int x, int y, int w, int h, int opa) {
    int on = now.what == ON_BUTTON && now.hit == ask;
    const lv_image_dsc_t *g = lvu_pic_of(on ? down : up);
    if (on && up == down) opa = opa * 2 / 5; /* (the mode's glyphs have no pressed picture) */
    if (g) lvu_put_image(l, g, x + (w - (int)g->header.w) / 2, y + (h - (int)g->header.h) / 2, 256, opa);
}

/* "1:23", from an hour on "1:02:03". */
static void put_time(lv_layer_t *l, int secs, int neg, int x, int y, lv_text_align_t align, float a) {
    char t[16];
    const char *s = neg ? "-" : "";
    if (secs >= 3600)
        lv_snprintf(t, sizeof t, "%s%d:%02d:%02d", s, secs / 3600, secs / 60 % 60, secs % 60);
    else
        lv_snprintf(t, sizeof t, "%s%d:%02d", s, secs / 60, secs % 60);
    lvu_put_text(l, t, x, y, TIMES_W, TIMES_H, 14, ink(LVU_NP_SUB, a), align, 1);
}

static void put_bar(lv_layer_t *l, int oy, float a) {
    static const int dim = 70, lit = 235;
    int len, pos, h, y, w = 0, i;
    if (now.m->kind == LVN_RADIO) {
        if (now.m->live && *now.m->live) {
            const lv_image_dsc_t *gl = lvu_pic_of("rn_live_l"), *gr = lvu_pic_of("rn_live_r");
            int opa = (int)(a * 255), ly = oy + BAR_Y - 2;
            if (gl) lvu_put_image(l, gl, BAR_X, ly, 256, opa);
            if (gr) lvu_put_image(l, gr, BAR_X + BAR_W - (int)gr->header.w, ly, 256, opa);
            lvu_put_text(l, now.m->live, BAR_X, oy + BAR_Y - 8, BAR_W, 16, 12, ink(LVU_NP_FG, a), LV_TEXT_ALIGN_CENTER,
                         1);
        }
        return;
    }
    if (now.m->empty) a *= 0.45f;
    len = now.m->len, pos = now.what == ON_BAR || now.hold ? now.at : LV_MIN(now.m->pos, len);
    h = NP_BAR + (int)((float)(NP_BAR_SCRUB - NP_BAR) * now.thick + 0.5f), y = oy + BAR_Y - h / 2;
    if (len > 0) w = (int)((float)BAR_W * (float)pos / (float)len);
    lvu_put_fill(l, BAR_X, y, BAR_W, h, LVU_NP_FG, (int)(a * (lvu_host.light ? 60 : 77)), h / 2);
    if (w > 0) {
        unsigned fill_col = lvu_host.light ? (lvu_pal.accent ? lvu_pal.accent : 0x111111u)
                                           : (lvu_host.accent ? lvu_host.accent : 0xFFFFFFu);
        lvu_put_fill(l, BAR_X, y, LV_MAX(w, h), h, fill_col, (int)(a * 235), h / 2);
    }
    if (now.m->ab_state >= 1 && len > 0) {
        unsigned ab_col = lvu_accent(lvu_host.light ? 0xE88500u : 0xFFD60Au);
        int ax = BAR_X + (int)((float)BAR_W * (float)LV_CLAMP(0, now.m->ab_a, len) / (float)len);
        if (now.m->ab_state == 2) {
            int bx = BAR_X + (int)((float)BAR_W * (float)LV_CLAMP(0, now.m->ab_b, len) / (float)len);
            if (bx > ax) lvu_put_fill(l, ax, y, bx - ax, h, ab_col, (int)(a * 200), h / 2);
            lvu_put_fill(l, LV_CLAMP(BAR_X, bx - 1, BAR_X + BAR_W - 2), y - 3, 2, h + 6, ab_col, (int)(a * 255), 1);
        }
        lvu_put_fill(l, LV_CLAMP(BAR_X, ax - 1, BAR_X + BAR_W - 2), y - 3, 2, h + 6, ab_col, (int)(a * 255), 1);
    }
    put_time(l, pos, 0, BAR_X, oy + TIMES_Y, LV_TEXT_ALIGN_LEFT, a);
    if (len > 0) put_time(l, len - pos, 1, BAR_X + BAR_W - TIMES_W, oy + TIMES_Y, LV_TEXT_ALIGN_RIGHT, a);
    if (now.m->ab_state >= 1) {
        char ab[20];
        unsigned ab_col = lvu_accent(lvu_host.light ? 0xE88500u : 0xFFD60Au);
        if (now.m->ab_state == 1)
            lv_snprintf(ab, sizeof ab, "A %d:%02d", now.m->ab_a / 60, now.m->ab_a % 60);
        else
            lv_snprintf(ab, sizeof ab,
                        "A\xe2\x80\x93"
                        "B");
        lvu_put_text(l, ab, BAR_X + TIMES_W, oy + TIMES_Y, BAR_W - 2 * TIMES_W, TIMES_H, 14, ink(ab_col, a),
                     LV_TEXT_ALIGN_CENTER, 1);
    } else if (!now.m->empty && now.dots_a > 0.004f)
        for (i = 0; i <= last_side(); ++i)
            lvu_put_fill(l, DOTS_X + 3 + i * 10, oy + DOTS_Y, 4, 4, LVU_NP_FG,
                         (int)(a * now.dots_a * (float)mix(lit, dim, part(LV_ABS(now.side - (float)i)))), 2);
    if (!now.m->ab_state && now.dots_a < 0.996f && now.m->idx_val && *now.m->idx_val) {
        float ia = a * (1.0f - now.dots_a);
        const char *c = now.m->idx_codec && *now.m->idx_codec ? now.m->idx_codec : NULL;
        int wc = c ? lvu_text_w(c, 14) : 0, wv = lvu_text_w(now.m->idx_val, 14);
        int x0 = (LVU_W - (wc ? wc + NP_QGAP + wv : wv)) / 2;
        unsigned col = lvu_host.light ? (now.m->idx_gold  ? 0x8A6D2Bu
                                         : now.m->idx_lit ? 0x111111u
                                                          : 0x424246u)
                                      : (now.m->idx_gold  ? 0xCDB98Au
                                         : now.m->idx_lit ? 0xE8E8E8u
                                                          : 0xC8C8C8u);
        if (c) lvu_put_text(l, c, x0, oy + TIMES_Y, wc, TIMES_H, 14, ink(LVU_NP_SUB, ia), LV_TEXT_ALIGN_LEFT, 1);
        lvu_put_text(l, now.m->idx_val, c ? x0 + wc + NP_QGAP : x0, oy + TIMES_Y, wv, TIMES_H, 14, ink(col, ia),
                     LV_TEXT_ALIGN_LEFT, 1);
    }
}

/* What the page stands on, `opa` of it: the blurred cover (patch/lvgl/lvamb.c), or, without the memory for it, from the
 * top colour shown to the bottom one. */
static void put_ground(lv_layer_t *l, int opa) {
    lv_draw_rect_dsc_t d;
    lv_area_t all = {0, -lvu_over, LVU_W - 1, LVU_H - 1};
    if (amb_draw(l, opa)) return;
    lv_draw_rect_dsc_init(&d);
    d.bg_opa = (lv_opa_t)opa, d.bg_color = lvu_rgb(now.hue[0]);
    d.bg_grad.dir = LV_GRAD_DIR_VER, d.bg_grad.stops_count = 2;
    d.bg_grad.stops[0].color = lvu_rgb(now.hue[0]), d.bg_grad.stops[1].color = lvu_rgb(now.hue[1]);
    d.bg_grad.stops[0].opa = d.bg_grad.stops[1].opa = LV_OPA_COVER;
    d.bg_grad.stops[0].frac = 0, d.bg_grad.stops[1].frac = 255;
    lv_draw_rect(l, &d, &all);
}

static void on_draw(lv_layer_t *l) {
    static const char *const mode[4] = {"np_order", "np_cycle1", "np_random", "np_cycle"}; /* mclGetPlayMode's */
    static const char *const speed[4] = {"np_speed0", "np_speed1", "np_speed2", "np_speed3"};
    const lvn_model *m = now.m;
    int sp = is_spoken(), rd = m->kind == LVN_RADIO;
    const char *glyph = sp ? speed[m->speed & 3] : mode[m->mode & 3];
    float a = part((now.p - TEXT_FROM) / (1 - TEXT_FROM)) * (1.0f - part(now.idle_p / IDLE_OUT)) *
              (1.0f - part(now.qfade / 0.45f));
    int opa = (int)(a * 255), grab_opa = (int)(a * (1.0f - part(now.full)) * 255);
    int oy = (int)((1 - part(now.p)) * RISE), i, head = HEAD_X + LV_MAX(LVU_W + off_x(), 0);
    put_ground(l, l->buf_area.y1 < 0 ? 255 : lvn_over_opa()); /* (above the page the host mixes) */
    put_cover(l);
    if (!opa) return;
    if (grab_opa) put_button(l, "np_grabber", "np_grabber_down", LVU_BACK, GRAB_X, GRAB_Y, GRAB_W, GRAB_H, grab_opa);
    if (now.side < 1) {
        int bopa = m->empty ? opa * 85 / 255 : opa;
        if (m->fav >= 0) {
            const char *fu =
                m->kind == LVN_PODCAST ? (m->fav ? "np_save" : "np_unsave") : (m->fav ? "np_fav" : "np_unfav");
            const char *fd = m->kind == LVN_PODCAST ? "np_unsave_down" : "np_unfav_down";
            put_button(l, fu, fd, LVN_FAV, FAV_X + off_x(), oy + DISC_Y, DISC, DISC, bopa);
        }
        put_button(l, "np_more", "np_more_down", LVN_MORE, MORE_X + off_x(), oy + DISC_Y, DISC, DISC, bopa);
    }
    if (now.side > 0 && now.side < 2) lyv_draw(l, LVU_W + off_x(), oy, a);
    if (now.side > 1) inf_draw(l, 2 * LVU_W + off_x(), oy, a);
    if (now.side > 0) { /* (it comes in with the lines; Queue owns title/artist in place during its page 2/3 morph) */
        int qhdr = lyq_morphing() == 2;
        if (now.head[2][0]) {
            if (!qhdr) {
                lvu_put_text(l, now.head[0], head, oy + SMALL_Y - 3, HEAD_W, 20, 18, ink(LVU_NP_FG, a),
                             LV_TEXT_ALIGN_LEFT, 1);
                lvu_put_text(l, now.head[1], head, oy + SMALL_Y + 17, HEAD_W, 18, 15, ink(LVU_NP_SUB, a),
                             LV_TEXT_ALIGN_LEFT, 1);
            }
            lvu_put_text(l, now.head[2], head, oy + SMALL_Y + 35, HEAD_W, 16, 13, ink(LVU_NP_SUB, a),
                         LV_TEXT_ALIGN_LEFT, 1);
        } else if (!qhdr) {
            lvu_put_text(l, now.head[0], head, oy + SMALL_Y, HEAD_W, 24, 18, ink(LVU_NP_FG, a), LV_TEXT_ALIGN_LEFT, 1);
            lvu_put_text(l, now.head[1], head, oy + SMALL_Y + 24, HEAD_W, 20, 15, ink(LVU_NP_SUB, a),
                         LV_TEXT_ALIGN_LEFT, 1);
        }
    }
    a *= 1 - part(now.full), opa = (int)(a * 255);
    if (!opa) return;
    if (now.side > 0 && now.side < 2 && has_lines())
        put_button(l, "np_lyrfull", "np_lyrfull_down", LVN_FULL, MORE_X + LVU_W + off_x(), oy + DISC_Y, DISC, DISC,
                   opa);
    oy += (int)(part(now.full) * RISE);
    put_bar(l, oy, a);
    for (i = 0; i < 5; ++i) {
        static const char *const up[5] = {NULL, "np_prev", NULL, "np_next", "np_playqueue"};
        static const char *const down[5] = {NULL, "np_prev_down", NULL, "np_next_down", "np_playqueue_down"};
        static const char *const sup[5] = {NULL, "np_back15", NULL, "np_fwd30", "np_playlist"};
        static const char *const sdown[5] = {NULL, "np_back15_down", NULL, "np_fwd30_down", "np_playlist_down"};
        const char *u, *v;
        if (rd && i != 2) continue;
        if (i == 0)
            u = v = glyph;
        else if (i == 2) {
            u = rd ? (m->playing ? "rn_stop" : "rn_play") : (m->playing ? "np_pause" : "np_play");
            v = rd ? (m->playing ? "rn_stop_down" : "rn_play_down") : (m->playing ? "np_pause_down" : "np_play_down");
        } else
            u = sp ? sup[i] : up[i], v = sp ? sdown[i] : down[i];
        put_button(l, u, v, slot_ask[i], slot[i].x, oy + ROW_Y, slot[i].w, LVU_H - ROW_Y,
                   m->empty ? opa * 85 / 255 : opa);
    }
}

static void place_roll(lvu_roll *r, int y0, int y1, int h, int oy, int idle) {
    int x = idle ? IDLE_TEXT_X + (IDLE_TEXT_W - LV_MIN(r->len, IDLE_TEXT_W)) / 2 : BAR_X;
    int y = (idle ? y1 : y0) + oy + (h - lvu_font_of(r->px)->line_height) / 2;
    int w = idle ? IDLE_TEXT_W : TEXT_W;
    if (r->w != w) lvu_roll_room(r, w);
    lv_obj_set_pos(r->o, x + off_x(), y);
}

/* The finger. */
static void show_at(void) { /* the page at now.p */
    float ic = part(now.idle_p);
    int idle = ic >= IDLE_IN;
    float ia = idle ? part((ic - IDLE_IN) / (1.0f - IDLE_IN)) : 1.0f - part(ic / IDLE_OUT);
    float a = part((now.p - TEXT_FROM) / (1 - TEXT_FROM)) * ia * (1.0f - part(now.qfade / 0.45f));
    int oy = (int)((1 - part(now.p)) * RISE);
    place_roll(&title, TITLE_Y, IDLE_TITLE_Y, TITLE_H, oy, idle);
    place_roll(&artist, ARTIST_Y, IDLE_ARTIST_Y, ARTIST_H, oy, idle);
    title.opa = artist.opa = (int)(a * 255);
    lv_obj_invalidate(now.root);
}

static void redraw(int y0, int y1) {
    lv_area_t a = {0, y0, LVU_W - 1, y1};
    lv_obj_invalidate_area(now.root, &a);
}

static int hit_at(int x, int y) {
    int i;
    if (now.full > 0) return -1;
    if (y < GRAB_Y + GRAB_H && x >= GRAB_X && x < GRAB_X + GRAB_W) return LVU_BACK;
    if (now.m->empty) return -1;
    if (now.side == 1 && has_lines() && y >= DISC_Y && y < DISC_Y + DISC && x >= MORE_X && x < MORE_X + DISC)
        return LVN_FULL;
    if (now.side < 0.5f && y >= DISC_Y && y < DISC_Y + DISC && x >= FAV_X && x < MORE_X + DISC)
        return x >= MORE_X ? LVN_MORE : now.m->fav >= 0 ? LVN_FAV : -1;
    if (y < ROW_Y) return -1;
    for (i = 0; i < 4 && x >= slot[i + 1].x; ++i) {
    }
    if (now.m->kind == LVN_RADIO && i != 2) return -1;
    return slot_ask[i];
}

static int second_at(int x) { return (int)((float)now.m->len * (float)LV_CLAMP(0, x - BAR_X, BAR_W) / (float)BAR_W); }

/* The finger's way across, in px a ms towards the lyrics, over its last SPEED_MS. */
static float side_speed(void) {
    unsigned t = lvu_host.now_ms(), n = LV_MIN(now.nx, SAMPLES), k, old = 0, last;
    if (n < 2) return 0;
    last = (now.nx - 1) % SAMPLES;
    if (t - now.at_x[last].t > SPEED_MS) return 0; /* it stood still */
    for (k = 1; k < n && now.at_x[last].t - now.at_x[(now.nx - 1 - k) % SAMPLES].t <= SPEED_MS; ++k) old = k;
    if (!old) return 0;
    k = (now.nx - 1 - old) % SAMPLES;
    return (float)(now.at_x[k].x - now.at_x[last].x) / (float)LV_MAX(now.at_x[last].t - now.at_x[k].t, 1u);
}

static void sample(int x) {
    unsigned k = now.nx++ % SAMPLES;
    now.at_x[k].t = lvu_host.now_ms(), now.at_x[k].x = x;
}

static void begin_side(int x) { /* a swipe between cover, lyrics and track info */
    now.what = ON_SIDE, now.slides = last_side() > 0 && now.p >= 1;
    now.x1 = x, now.side0 = now.side, now.sliding = 0, now.nx = 0;
    sample(x);
}

static void leave_contact(void) {
    if (now.what == ON_BUTTON) lv_obj_invalidate(now.root);
    now.what = ON_NONE;
}

static void on_root(lv_event_t *e) {
    lv_event_code_t c = lv_event_get_code(e);
    lv_point_t p;
    int what = now.what;
    if (c == LV_EVENT_DRAW_MAIN) on_draw(lv_event_get_layer(e));
    if (c == LV_EVENT_COVER_CHECK && now.p >= SOLID) lvu_cover(e);
    if (!now.up || !now.want) return; /* (on its way out) */
    if (c != LV_EVENT_PRESSED && c != LV_EVENT_PRESSING && c != LV_EVENT_RELEASED && c != LV_EVENT_PRESS_LOST) return;
    if (c != LV_EVENT_PRESS_LOST) ++now.touched;
    lvu_point(&p);
    if (c == LV_EVENT_PRESSED) {
        now.x0 = p.x, now.y0 = p.y;
        if (now.idle == LVN_IDLE_COVER) {
            now.hit = -1, now.what = ON_IDLE;
            return;
        }
        if (!now.idle && now.idle_p >= IDLE_OUT) { /* leaving the idle cover: the controls are not visible yet */
            now.hit = -1, now.what = ON_IGNORED;
            return;
        }
        if (now.idle == LVN_IDLE_LYRICS || now.full > 0) {
            now.hit = -1, now.vert = 0;
            if (now.side >= 0.99f && p.y >= LYV_Y && p.y < lyv_bottom()) {
                now.what = ON_LYR;
                lyv_press(p.x, p.y);
            } else
                now.what = ON_IDLE;
            return;
        }
        now.hit = now.p > SOLID ? hit_at(p.x, p.y) : -1;
        now.what = now.hit >= 0 ? ON_BUTTON : ON_NONE;
        if (now.hit < 0 && !now.m->empty && now.p >= 1 && now.full <= 0 && now.m->kind != LVN_RADIO && now.m->len > 0 &&
            p.y >= BAR_TOP && p.y < TIMES_Y)
            now.what = ON_BAR, now.at = second_at(p.x);
        if (now.what == ON_NONE && now.side >= 1 && now.side == (float)now.swant && now.p >= 1 && p.y >= LYV_Y &&
            p.y < lyv_bottom()) {
            now.what = now.side > 1.5f ? ON_INFO : ON_LYR, now.vert = 0;
            if (now.what == ON_INFO)
                inf_press(p.y);
            else
                lyv_press(p.x, p.y);
        }
        if (now.what == ON_BUTTON) lv_obj_invalidate(now.root);
    } else if (c == LV_EVENT_PRESSING) {
        int dx = p.x - now.x0, dy = p.y - now.y0;
        if (what == ON_IDLE) {
            if ((now.idle == LVN_IDLE_LYRICS || now.full > 0) && (LV_ABS(dx) > SLACK || LV_ABS(dy) > SLACK))
                now.vert = 1;
            return;
        }
        if (what == ON_LYR) {
            if (!now.vert && LV_ABS(dx) > SLACK && LV_ABS(dx) > LV_ABS(dy)) {
                lyv_cancel();
                if (now.full > 0 || now.idle == LVN_IDLE_LYRICS)
                    now.what = ON_IGNORED;
                else
                    begin_side(p.x);
            } else if (now.vert || LV_ABS(dy) > SLACK) {
                now.vert = 1;
                lyv_move(p.y);
            }
        } else if (what == ON_INFO) {
            if (!now.vert && LV_ABS(dx) > SLACK && LV_ABS(dx) > LV_ABS(dy))
                inf_cancel(), begin_side(p.x);
            else if (!now.vert && dy > SLACK && inf_at_top()) /* down from its top: the page's pull */
                inf_cancel(), now.what = ON_PULL, now.y1 = p.y, now.p0 = now.p, now.rolling = 0;
            else if (now.vert || LV_ABS(dy) > SLACK)
                now.vert = 1, inf_move(p.y);
        } else if (what == ON_SIDE) {
            sample(p.x);
            if (now.slides) {
                now.side = LV_CLAMP(0.0f, now.side0 - (float)(p.x - now.x1) / LVU_W, (float)last_side()), now.sv = 0;
                show_at();
            }
        } else if (what == ON_BAR) {
            now.at = second_at(p.x);
            redraw(BAR_TOP, ROW_Y - 1);
        } else if (what == ON_PULL) {
            now.p = LV_CLAMP(0.0f, now.p0 - (float)(p.y - now.y1) / PULL, 1.0f), now.v = 0;
            show_at();
        } else if (what != ON_IGNORED && (LV_ABS(dx) > SLACK || LV_ABS(dy) > SLACK)) {
            leave_contact();
            if (LV_ABS(dx) >= LV_ABS(dy) && now.full <= 0)
                begin_side(p.x);
            else if (dy > 0 && (now.side <= 0 || now.y0 < LYV_Y)) /* beside the lines only what is above them pulls */
                now.what = ON_PULL, now.y1 = p.y, now.p0 = now.p, now.rolling = 0;
            else
                now.what = ON_IGNORED;
        }
    } else {
        int hit = now.hit;
        float down = -lvu_touch_speed();
        leave_contact();
        if (what == ON_IDLE) {
            if (c == LV_EVENT_RELEASED && now.idle && !(now.idle == LVN_IDLE_LYRICS && now.vert)) {
                lvn_idle_set(LVN_IDLE_OFF);
                lvu_ask(LVN_IDLE_EXIT, 0);
            } else if (c == LV_EVENT_RELEASED && !now.idle && now.full > 0 && !now.vert) {
                now.fwant = 0;
            }
        } else if (what == ON_PULL) {
            now.v = -down / PULL;
            if (c == LV_EVENT_RELEASED && (down > 0.25f || (now.p < 0.75f && down > -0.1f))) lvn_close();
        } else if (what == ON_SIDE && now.slides) {
            float v = side_speed();
            int at = (int)now.side, more = now.side > (float)at; /* the side at its left, or the one it is on */
            now.swant = v > FLICK ? at + 1 : v < -FLICK ? at - !more : (int)(now.side + 0.5f);
            now.swant = LV_CLAMP(0, now.swant, last_side());
            now.sv = v / LVU_W;
        } else if (what == ON_INFO && c == LV_EVENT_PRESS_LOST)
            inf_cancel();
        else if (what == ON_INFO)
            inf_release();
        else if (what == ON_LYR && c == LV_EVENT_PRESS_LOST)
            lyv_cancel();
        else if (c == LV_EVENT_PRESS_LOST)
            return;
        else if (what == ON_LYR && now.idle == LVN_IDLE_LYRICS && !now.vert) { /* short tap exits idle lyrics */
            lyv_cancel();
            lvn_idle_set(LVN_IDLE_OFF);
            lvu_ask(LVN_IDLE_EXIT, 0);
        } else if (what == ON_LYR && now.full > 0 && !now.vert) { /* a tap: the controls again */
            lyv_cancel();
            now.fwant = 0;
        } else if (what == ON_LYR)
            lyv_release(p.x, p.y);
        else if (what == ON_BAR)
            now.hold = 1, lvu_ask(LVN_SEEK, now.at);
        else if (what == ON_BUTTON && hit == LVU_BACK)
            lvn_close();
        else if (what == ON_BUTTON && hit == LVN_FULL)
            now.fwant = 1;
        else if (what == ON_BUTTON)
            lvu_ask(hit, 0);
    }
}

/* Opening and closing. */
void lvn_reset(void) {
    lv_memzero(&now, sizeof now);
    lv_memzero(&title, sizeof title);
    lv_memzero(&artist, sizeof artist);
}

void lvn_build(void) {
    lv_memzero(&now, sizeof now);
    now.root = lvu_box(lv_screen_active(), 0, 0, LVU_W, LVU_H);
    lv_obj_set_clickable(now.root, true);
    lv_obj_add_event_cb(now.root, on_root, LV_EVENT_ALL, NULL);
    lvu_roll_build(&title, now.root, BAR_X, TITLE_Y, TEXT_W, 20, LVU_NP_FG, LV_TEXT_ALIGN_LEFT);
    lvu_roll_build(&artist, now.root, BAR_X, ARTIST_Y, TEXT_W, 18, LVU_NP_SUB, LV_TEXT_ALIGN_LEFT);
    lv_obj_set_hidden(now.root, 1);
    lyq_build(); /* over it */
}

/* Everything on the rows above the page: the page, the queue over it, a menu's scrim over both. */
static void draw_over(lv_layer_t *l) {
    int shade = lvm_shade();
    if (!lv_obj_is_hidden(now.root)) on_draw(l);
    if (lyq_up()) lyq_draw(l);
    if (shade) lvu_put_fill(l, 0, -lvu_over, LVU_W, lvu_over, 0, shade, 0);
}

void lvn_over(void) {
    if (!now.up || !lvu_over || !now.m->over) return;
    lvu_draw_over(now.m->over, lvu_over, draw_over);
    now.over_new = 1;
}

int lvn_over_new(void) {
    int was = now.over_new;
    now.over_new = 0;
    return was;
}

int lvn_over_opa(void) { return now.up ? (int)(part(now.p / SOLID) * 255) : 0; }

/* The queue stands over the page: nothing of it is drawn. */
void lvn_under(int under) {
    if (now.up && lv_obj_is_hidden(now.root) != under) lv_obj_set_hidden(now.root, under);
}

const lv_image_dsc_t *lvn_cover_info(int *x, int *y, int *side, int *r) {
    int full, sd, cx, cy, rad;
    float s, ic;
    if (!now.up || !now.m || (!now.m->cover && !now.m->small)) return NULL;
    full = side_now();
    s = part(now.side), ic = part(now.idle_p);
    sd = mix(full, SMALL_SIDE, s);
    cx = mix(ART_X + (ART - full) / 2, SMALL_X, s);
    cy = mix(ART_Y + (ART - full) / 2, SMALL_Y, s);
    if (ic > 0) sd = mix(sd, LVU_W, ic), cx = mix(cx, 0, ic), cy = mix(cy, IDLE_COVER_Y, ic);
    rad = ic > 0  ? (int)((float)cover_radius(full) * (1.0f - ic) + 0.5f)
          : s > 0 ? mix(cover_radius(full), cover_radius(SMALL_SIDE), s)
                  : cover_radius(full);
    if (x) *x = cx;
    if (y) *y = cy;
    if (side) *side = sd;
    if (r) *r = rad;
    return now.m->cover ? &now.cover : &now.small;
}

int lvn_in_header(void) {
    if (!now.up || !now.m || now.side < 0.99f || now.idle_p > 0.01f) return 0;
    return now.head[2][0] ? 2 : 1;
}

void lvn_queue_morph(float p) {
    if (!now.up) return;
    now.qfade = p;
    show_at();
}

/* The small cover, each of its pixels the mean of those it stands for: scaled once, and without the grain of two taps,
 * with its own 6 px anti-aliased rounded corners (264 px's 12 px radius would shrink to a near-square 2 px). */
static void make_thumb(const unsigned *from, int n) {
    const int rad = cover_radius(SMALL_SIDE);
    int x, y, i, j, k;
    for (y = 0; y < SMALL_SIDE; ++y) {
        int y0 = y * n / SMALL_SIDE, y1 = LV_MAX((y + 1) * n / SMALL_SIDE, y0 + 1);
        for (x = 0; x < SMALL_SIDE; ++x) {
            int x0 = x * n / SMALL_SIDE, x1 = LV_MAX((x + 1) * n / SMALL_SIDE, x0 + 1);
            unsigned sum[4] = {0, 0, 0, 0}, v = 0, count = (unsigned)((y1 - y0) * (x1 - x0));
            for (j = y0; j < y1; ++j)
                for (i = x0; i < x1; ++i)
                    for (k = 0; k < 4; ++k) sum[k] += from[j * n + i] >> 8 * k & 255;
            for (k = 0; k < 4; ++k) v |= sum[k] / count << 8 * k;
            lvn_thumb[y * SMALL_SIDE + x] = v;
        }
    }
    for (y = 0; y < rad; ++y)
        for (x = 0; x < rad; ++x) {
            int in = 0, sx, sy;
            for (sy = 0; sy < 4; ++sy)
                for (sx = 0; sx < 4; ++sx) {
                    int dx = 4 * (rad - x) - sx - 1, dy = 4 * (rad - y) - sy - 1;
                    if (dx * dx + dy * dy <= 16 * rad * rad) ++in;
                }
            if (in == 16) continue;
            for (k = 0; k < 4; ++k) {
                int cx = k & 1 ? SMALL_SIDE - 1 - x : x, cy = k & 2 ? SMALL_SIDE - 1 - y : y;
                unsigned *p = &lvn_thumb[cy * SMALL_SIDE + cx];
                unsigned a = (*p >> 24) * (unsigned)in / 16u;
                *p = (*p & 0xffffffu) | a << 24;
            }
        }
    lvu_image_dsc(&now.thumb, SMALL_SIDE, SMALL_SIDE, lvn_thumb, 1);
}

/* Another picture is the one shown from now on: n x n pixels at px. */
static void cover_shown(const unsigned *px, int n) {
    make_thumb(px, n);
    amb_give(px, n, now.p >= 1);
}

/* The places for a page with the status bar above it, or on the whole screen. */
static void arrange(void) {
    int over = now.m->over ? LVU_OVER : 0;
    if (now.arranged && over == lvu_over) return;
    now.arranged = 1, lvu_over = over;
    lvu_roll_room(&title, TEXT_W), lvu_roll_room(&artist, TEXT_W);
    amb_fit();
    lyv_height(now.fwant ? LYV_FULL_H : LYV_H);
    inf_reset(now.m);
    show_at();
}

static void give(void) { /* the model's texts and pictures */
    const unsigned *was = (const unsigned *)now.cover.data, *pic = now.m->cover ? now.m->cover : now.m->small;
    arrange();
    if (now.m->small) lvu_image_dsc(&now.small, now.m->side, now.m->side, now.m->small, 1);
    if (now.m->cover && was && was != now.m->cover && now.p >= 1 && now.side <= 0) { /* another picture: it moves in */
        now.old = now.cover, now.old_fit = now.fit, now.turn_ms = 0, now.turn_new = 1;
        now.turn_dir = now.m->back ? -1 : 1;
    }
    if (now.m->cover) lvu_image_dsc(&now.cover, ART, ART, now.m->cover, 1);
    if (now.m->cover && now.m->fit)
        lvu_image_dsc(&now.fit, now.m->fit_w, now.m->fit_h, now.m->fit, 1);
    else
        now.fit.data = NULL;
    if (pic && pic != now.shown) now.shown = pic, cover_shown(pic, now.m->cover ? ART : now.m->side);
    lvu_fit(now.head[0], sizeof now.head[0], now.m->title, 18, HEAD_W);
    lvu_fit(now.head[1], sizeof now.head[1], now.m->artist, 15, HEAD_W);
    now.head[2][0] = 0;
    if (now.m->ep_meta && *now.m->ep_meta) lvu_fit(now.head[2], sizeof now.head[2], now.m->ep_meta, 13, HEAD_W);
    if (lvu_roll_set(&title, now.m->title) | lvu_roll_set(&artist, now.m->artist)) now.roll_ms = 0;
    if (now.idle_p > 0) show_at();
}

void lvn_morph_from(int x, int y, int side) {
    lvn_mf.on = side > 0;
    lvn_mf.x = x, lvn_mf.y = y, lvn_mf.side = side;
}

void lvn_show(const lvn_model *m, int (*from)(int *x, int *y, int *side), void (*closed)(void)) {
    lv_obj_t *root = now.root;
    lv_memzero(&now, sizeof now);
    now.root = root;
    now.m = m, now.from = from, now.closed = closed;
    now.morph_on = lvn_mf.on, now.morph_x = lvn_mf.x, now.morph_y = lvn_mf.y, now.morph_side = lvn_mf.side;
    lvn_mf.on = 0;
    now.up = now.want = 1, now.hit = -1, now.then = lvu_host.now_ms();
    now.z = m->shrunk ? 0 : 1;
    now.hue[0] = now.hue_to[0] = m->top, now.hue[1] = now.hue_to[1] = m->bottom, now.hue_ms = now.turn_ms = -1;
    now.dots_a = m->idx_val && *m->idx_val ? 0.0f : 1.0f;
    give();
    lyv_reset(m);
    inf_reset(m);
    lyq_drop();
    lv_obj_set_hidden(root, 0);
    show_at();
}

int lvn_open(void) { return now.up && now.want; }

void lvn_stand(void) {
    if (!now.up) return;
    now.p = 1, now.v = 0;
    lvn_settle();
    lvn_snap();
    show_at();
}

int lvn_side(void) { return now.up ? now.swant : 0; }
int lvn_full(void) { return now.up && now.fwant ? 1 : 0; }

void lvn_restore(int side, int full) {
    if (!now.up || !now.m) return;
    side = LV_CLAMP(0, side, last_side());
    full = full && side == 1 && has_lines() ? 1 : 0;
    now.swant = side, now.side = (float)side, now.sv = 0, now.sliding = 0;
    now.fwant = full, now.full = (float)full, now.fv = 0, now.growing = 0;
    now.dots_a = !now.m->idx_val || !*now.m->idx_val || side > 0 ? 1.0f : 0.0f;
    lyv_height(full ? LYV_FULL_H : LYV_H);
    amb_dim(LV_MAX((int)(part(now.side) * SIDE_DIM), (int)(part(now.idle_p) * IDLE_DIM)));
    show_at();
}

void lvn_lyrics_open(void) {
    if (now.up && now.want && last_side() > 0) now.swant = 1;
}

void lvn_settle(void) {
    if (!now.up || !now.m) return;
    now.z = now.m->shrunk ? 0 : 1, now.zv = 0;
}

void lvn_snap(void) {
    if (!now.up || !now.root || !now.m) return;
    now.hue[0] = now.hue_to[0] = now.m->top, now.hue[1] = now.hue_to[1] = now.m->bottom, now.hue_ms = now.turn_ms = -1;
    amb_step(1000); /* (past its end) */
    lv_obj_invalidate(now.root);
}

unsigned lvn_top(void) { return amb_ready() ? amb_top() : now.hue[0]; }

void lvn_close(void) {
    if (!now.up || !now.want) return;
    leave_contact();
    lyq_close();
    now.idle = LVN_IDLE_OFF;
    now.morph_on = 0;
    now.want = 0;
}

void lvn_idle_set(int mode) {
    if (!now.up) return;
    if (mode < LVN_IDLE_OFF || mode > LVN_IDLE_LYRICS) mode = LVN_IDLE_OFF;
    if (mode == now.idle) return;
    if (mode != LVN_IDLE_OFF) {
        if (now.idle == LVN_IDLE_OFF) now.idle_prev_side = now.swant, now.idle_prev_full = now.fwant;
        leave_contact();
        now.idle = mode;
        if (mode == LVN_IDLE_COVER)
            now.swant = 0, now.fwant = 0;
        else if (mode == LVN_IDLE_LYRICS)
            now.swant = last_side() > 0 ? 1 : 0, now.fwant = 1;
    } else {
        now.idle = LVN_IDLE_OFF;
        now.swant = LV_CLAMP(0, now.idle_prev_side, last_side());
        now.fwant = now.idle_prev_full && has_lines() ? 1 : 0;
    }
    lv_obj_invalidate(now.root);
}

int lvn_idle_mode(void) { return now.up ? now.idle : LVN_IDLE_OFF; }
unsigned lvn_touched(void) { return now.touched; }

static void gone(void) {
    now.up = 0, now.p = now.v = 0;
    lyq_drop();
    lv_obj_set_hidden(now.root, 1);
    amb_drop();
    if (now.closed) now.closed();
}

/* The cover's size after a pause or a start: critically damped to the small one, a little over the full one on the way back. */
static int size_moves(void) {
    return LV_ABS(now.z - (now.m->shrunk ? 0.0f : 1.0f)) > 0.004f || LV_ABS(now.zv) > 0.0002f;
}
static int side_moves(void) { return now.what != ON_SIDE && (now.side != (float)now.swant || now.sv != 0); }
static int full_moves(void) { return now.full != (float)now.fwant || now.fv != 0; }
static int idle_moves(void) {
    float to = now.idle == LVN_IDLE_COVER ? 1.0f : 0.0f;
    return now.idle_p != to || now.idle_v != 0;
}
static int bar_moves(void) { return LV_ABS(now.thick - (now.what == ON_BAR ? 1.0f : 0.0f)) > 0.02f; }

/* The colours go from those shown to the model's; while the page is on its way they are the model's at once. */
static void hue_step(int dt) {
    unsigned to[2] = {now.m->top, now.m->bottom}, was[2] = {now.hue[0], now.hue[1]};
    int i, k;
    float e;
    if (to[0] != now.hue_to[0] || to[1] != now.hue_to[1]) {
        for (i = 0; i < 2; ++i) now.hue_from[i] = now.hue[i], now.hue_to[i] = to[i];
        now.hue_ms = 0, now.hue_new = 1;
    }
    if (now.hue_ms < 0) return;
    now.hue_ms = now.p < 1 || amb_ready() ? HUE_MS : now.hue_ms + (now.hue_new ? 0 : dt), now.hue_new = 0;
    e = ease(now.hue_ms, HUE_MS);
    for (i = 0; i < 2; ++i) {
        unsigned v = 0;
        for (k = 0; k < 24; k += 8)
            v |= (unsigned)mix((int)(now.hue_from[i] >> k & 255), (int)(now.hue_to[i] >> k & 255), e) << k;
        now.hue[i] = v;
    }
    if (now.hue_ms >= HUE_MS) now.hue_ms = -1;
    if (!amb_ready() && (now.hue[0] != was[0] || now.hue[1] != was[1])) lv_obj_invalidate(now.root);
}

static void turn_step(int dt) {
    if (now.turn_ms < 0) return;
    now.turn_ms += now.turn_new ? 0 : dt, now.turn_new = 0;
    if (now.turn_ms >= TURN_MS || now.p < 1 || now.side > 0) now.turn_ms = -1;
    if (now.idle_p > 0)
        lv_obj_invalidate(now.root);
    else
        redraw(0, ART_Y + ART + NP_SHADOW_PAD);
}

/* The long title and artist go round while the cover's side stands still, and wait for each other before the next round. */
static void roll_step(unsigned dt) {
    if (now.side >= 1 || (now.idle_p > 0 && now.idle_p < 1))
        now.roll_ms = 0;
    else if (now.p >= 1 && !now.rolling && now.side <= 0 && !now.idle_moving)
        now.roll_ms += dt;
    if (!(lvu_roll_step(&title, now.roll_ms) | lvu_roll_step(&artist, now.roll_ms))) now.roll_ms = 0;
}

void lvn_step(void) {
    unsigned t = lvu_host.now_ms(), dt = LV_MIN(t - now.then, 64), go;
    if (!now.up) return;
    now.then = t;
    lyq_step();
    if (now.what != ON_PULL && (now.p != (float)now.want || now.v != 0)) {
        if (!now.rolling) now.behind = 1000.0f / 60 - (float)dt;
        now.rolling = 1;
        for (go = lvu_paced(&now.behind, dt); go; --go) {
            now.v -= SPRING * SPRING * (now.p - (float)now.want) + 2 * SPRING * now.v;
            now.p += now.v;
        }
        if (LV_ABS(now.p - (float)now.want) < 0.004f || now.p < 0)
            now.p = (float)now.want, now.v = 0, now.rolling = 0, now.morph_on = 0;
        show_at();
        if (!now.want && now.p <= 0) {
            gone();
            return;
        }
    }
    if (!last_side() && now.p >= 1) now.swant = 0;
    hue_step((int)dt);
    turn_step((int)dt);
    roll_step(dt);
    if (side_moves()) {
        if (!now.sliding) now.sbehind = 1000.0f / 60 - (float)dt;
        now.sliding = 1;
        for (go = lvu_paced(&now.sbehind, dt); go; --go) {
            now.sv -= SPRING * SPRING * (now.side - (float)now.swant) + 2 * SPRING * now.sv;
            float was = now.side - (float)now.swant;
            now.side = LV_CLAMP(0.0f, now.side + now.sv, (float)last_side());
            if ((now.side - (float)now.swant) * was < 0) now.side = (float)now.swant, now.sv = 0; /* (not past it) */
        }
        if (LV_ABS(now.side - (float)now.swant) < 0.004f) now.side = (float)now.swant, now.sv = 0, now.sliding = 0;
        show_at();
    }
    if (idle_moves()) {
        float to = now.idle == LVN_IDLE_COVER ? 1.0f : 0.0f;
        if (!now.idle_moving) now.idle_behind = 1000.0f / 60 - (float)dt;
        now.idle_moving = 1;
        for (go = lvu_paced(&now.idle_behind, dt); go; --go) {
            now.idle_v -= SPRING * SPRING * (now.idle_p - to) + 2 * SPRING * now.idle_v;
            now.idle_p = LV_CLAMP(0.0f, now.idle_p + now.idle_v, 1.0f);
        }
        if (LV_ABS(now.idle_p - to) < 0.004f) now.idle_p = to, now.idle_v = 0, now.idle_moving = 0;
        show_at();
    }
    if (amb_step(dt) | amb_dim(LV_MAX((int)(part(now.side) * SIDE_DIM), (int)(part(now.idle_p) * IDLE_DIM))))
        lv_obj_invalidate(now.root);
    if (now.fwant && !has_lines() && now.idle != LVN_IDLE_LYRICS) now.fwant = 0; /* another track, without lyrics */
    if (full_moves()) {
        if (!now.growing) now.fbehind = 1000.0f / 60 - (float)dt;
        now.growing = 1;
        for (go = lvu_paced(&now.fbehind, dt); go; --go) {
            now.fv -= SPRING * SPRING * (now.full - (float)now.fwant) + 2 * SPRING * now.fv;
            now.full = LV_CLAMP(0.0f, now.full + now.fv, 1.0f);
        }
        if (LV_ABS(now.full - (float)now.fwant) < 0.004f) now.full = (float)now.fwant, now.fv = 0, now.growing = 0;
        lyv_height(LYV_H + (int)((LYV_FULL_H - LYV_H) * now.full));
        lv_obj_invalidate(now.root);
    }
    {
        int shown = (now.side > 0 && now.side < 2) || now.swant == 1 || now.what == ON_SIDE;
        if (inf_step(dt, now.side > 1 || now.what == ON_SIDE) && now.side > 1) redraw(LYV_Y, LYV_Y + LYV_H - 1);
        int lyr = shown || (now.p >= 1 && !now.rolling) ? lyv_step(dt, shown) : 0;
        if (lyr == 2 && now.side == 1 && !now.sliding && now.p >= 1) {
            lv_obj_invalidate_area(now.root, lyv_box());
            lvu_ambient();
        } else if (lyr && shown)
            redraw(LYV_Y, lyv_bottom() - 1);
    }
    if (size_moves()) {
        float to = now.m->shrunk ? 0 : 1, w = now.m->shrunk ? SMALL_W : GROW_W, zeta = now.m->shrunk ? 1 : GROW_Z;
        if (now.idle_p >= 1.0f) {
            now.z = to, now.zv = 0;
        } else {
            for (go = dt; go; --go) {
                now.zv -= w * w * (now.z - to) + 2 * zeta * w * now.zv;
                now.z += now.zv;
            }
            if (!size_moves()) now.z = to, now.zv = 0;
            if (now.idle_p > 0)
                lv_obj_invalidate(now.root);
            else if (now.side < 1)
                redraw(0, TITLE_Y - 1);
        }
    }
    if (bar_moves()) {
        float to = now.what == ON_BAR ? 1 : 0;
        for (go = dt; go; --go) now.thick += (to - now.thick) * 0.02f;
        if (!bar_moves()) now.thick = to;
        redraw(BAR_TOP, ROW_Y - 1);
    }
    {
        float to = !now.m->idx_val || !*now.m->idx_val || now.what == ON_SIDE || now.side > 0.01f ? 1.0f : 0.0f;
        if (now.dots_a != to) {
            float d = (float)dt / 180.0f;
            now.dots_a = to > now.dots_a ? LV_MIN(now.dots_a + d, 1.0f) : LV_MAX(now.dots_a - d, 0.0f);
            redraw(TIMES_Y, ROW_Y - 1);
        }
    }
}

int lvn_holding(void) {
    return now.up &&
           (lyq_holding() || now.rolling || now.p != (float)now.want || now.what == ON_PULL || now.what == ON_BAR ||
            now.what == ON_SIDE || now.what == ON_LYR || now.what == ON_INFO || side_moves() || full_moves() ||
            idle_moves() || size_moves() || bar_moves() || now.hue_ms >= 0 || amb_moving() || now.turn_ms >= 0 ||
            (now.side > 0 && lyv_coasting()) || (now.side > 1 && inf_moving()));
}

int lvn_moving(void) { return lvn_holding() || lyq_moving() || (now.up && now.side > 0 && lyv_moving()); }

void lvn_changed(int what) {
    if (!now.up) return;
    now.hold = 0;
    if (what) {
        now.shown = NULL;
        if (!lvm_up()) lvu_freeze_drop(NULL);
        give();
        lv_obj_invalidate(now.root);
    } else if (now.what != ON_BAR && now.idle_p < 1.0f && now.full < 1.0f)
        redraw(BAR_TOP, ROW_Y - 1);
}

static const lvn_model *solo_m;

void lvn_give(const lvn_model *m) { solo_m = m; }

static void solo_build(void) {
    lvn_build();
    lyq_build();
    lvm_build();
    if (solo_m) {
        lvn_show(solo_m, NULL, NULL);
        lvn_stand();
        solo_m = NULL;
    }
}

static void solo_step(void) {
    if (now.up)
        lvn_step();
    else
        lyq_step();
}

static int solo_moving(void) { return lvn_moving() || lvm_moving(); }

static void solo_player(int item, const lvn_model *m) {
    (void)item;
    lvn_show(m, NULL, NULL);
}

const lvu_view lvn_view = {solo_build, solo_step, NULL, solo_moving, NULL, solo_player, NULL};
