/* The LVGL album page: the header, the tracks and the cover's way out of the Albums page and back
 * (docs/modules/lvgl.md). patch/lvalbum.c is the stock side.
 *
 * One LVGL object, `root`, covers the screen and draws the page: its colour, the tracks in view, the header, the cover.
 * How far it is open is one number, det.p, that a spring takes to 1 or to 0: the colour, the texts and the cover's place
 * follow it, so Back in the middle of the opening turns the cover round where it is.
 */
#include "lvcore.h"

#define SPRING 0.025f /* critically damped, per ms: open in 0.3 s */
#define SOLID 0.55f /* det.p from which the page hides what is under it */
#define TEXT_FROM 0.35f /* ... and from which its texts appear */
#define RISE 28 /* the px the texts come up */
#define SHRINK 0.375f /* the cover loses this much of its side for each px scrolled */
#define COVER_SPIN_R 14
#define PRESS_MS 70
#define TEXTS 32
#define TITLE_X 60
#define BEAT_MS 80 /* the playing track's bars: about 12 a second, 10 once the host's timer rests (LVH_REST_MS) */
#define MARK_GAP 6
#define SWIPE_EDGE 18
#define SWIPE_SLOP 12
#define SWIPE_PX 96
#define SWIPE_MAX 160
#define SWIPE_MS 180

enum { HIT_NONE = -1, HIT_SHUFFLE = -2, HIT_PLAY = -3, HIT_TITLE = -4 };

typedef struct {
    int track, w, room; /* + 1; its width, for the star after it; width budget it was fitted to */
    char t[128];
} line_t; /* a track's title as it is shown */

static struct {
    const lvd_model *m;
    lv_obj_t *root, *nav;
    lv_image_dsc_t art;
    lvu_scroll s;
    int drawn, up; /* the offset root was last drawn for; it is on the screen */
    float p, v, behind; /* how far it is open, its speed a ms */
    int want, rolling, leaving;
    int (*from)(int *x, int *y, int *side);
    void (*closed)(void);
    unsigned then, press_at;
    int hit, more, lit; /* what the finger is on: a track or HIT_*; in its "..." zone; it shows */
    int sw_on, sw_item, sw_x0, sw_y0, sw_x; /* horizontal track row swipe (Play Next / Favorite) */
    int standalone_morph; /* 1: opened via lvh_morph across two windows (draws lvu_host.morph.under) */
    int two, bar; /* the title takes two lines; the scroll bar's opacity */
    char line[2][160], small[96], artist[128], meta[96];
    line_t text[TEXTS];
    lv_area_t beat_box; /* the bars */
    unsigned beat_at, spin_at;
    int phase;
    lv_image_dsc_t mark;
} det;

static int mix(int a, int b, float t) { return a + (int)((float)(b - a) * t + (b > a ? 0.5f : -0.5f)); }
static float part(float x) { return LV_CLAMP(0.0f, x, 1.0f); }

/* 0xRRGGBB with the page's texts' opacity, as lvu_put_text takes it. */
static unsigned ink(unsigned rgb, float a) { return rgb | (unsigned)(255 - (int)(a * 255)) << 24; }
static int light_tint(void) { return lvu_host.light && det.m->top != 0xFFFFFF; }
static unsigned sub_col(void) { return light_tint() ? LVU_NP_SUB : lvu_pal.text2; }

/* The layout, by the numbers of the stock-drawn album page (patch/offsets.inc AH_*, AB_*). */
static int hdr_h(void) { return AH_HDR_H + det.two; }
static int row_y(int i) {
    if (i < det.m->count) return hdr_h() + i * AB_ROW_H + det.m->track[i].disc * AB_DISC_H;
    return i ? row_y(i - 1) + AB_ROW_H : hdr_h();
}

/* The first track whose row ends below content y. */
static int track_at(int y) {
    int a = 0, b = det.m->count;
    while (a < b) {
        int c = (a + b) / 2;
        if (row_y(c) + AB_ROW_H > y)
            b = c;
        else
            a = c + 1;
    }
    return a;
}

static void lay_out(void) {
    int h;
    det.two = lvu_wrap2(det.line[0], det.line[1], sizeof det.line[0], det.m->title, 22, AH_TEXT_W) ? AH_TITLE_LH : 0;
    lvu_fit(det.small, sizeof det.small, det.m->title, 20, NAV_VIEW_X - 8 - TITLE_X);
    lvu_fit(det.artist, sizeof det.artist, det.m->artist, 18, AH_TEXT_W);
    lvu_fit(det.meta, sizeof det.meta, det.m->meta, 15, AH_TEXT_W);
    h = row_y(det.m->count) + (*det.m->foot ? AB_FOOT_GAP + AB_FOOT_TEXT_H + AB_FOOT_PAD : 0);
    det.s.view = LVU_H, det.s.end = LV_MAX(h - LVU_H, 0);
    lv_memzero(det.text, sizeof det.text);
}

/* The cover's place in the header: its foot goes up with the page while it shrinks; pulled down it grows. */
static void cover_place(int *x, int *y, int *side) {
    int off = det.s.off, foot = AH_ART_Y + AH_ART - off;
    *side = off < 0 ? AH_ART - off : AH_ART - (int)((float)LV_MIN(off, AH_ART) * SHRINK);
    *x = (LVU_W - *side) / 2, *y = foot - *side;
}

static int num_w(int i) { return det.m->track[i].num >= 100 ? ROW_NUM_W3 : ROW_NUM_W; }

/* The playing track's bars, when its row is wholly on the screen. */
static int beat_box(lv_area_t *a) {
    int i, y;
    for (i = track_at(det.s.off + LVU_NAV_H); i < det.m->count; ++i) {
        y = row_y(i) - det.s.off + AB_WAVE_Y;
        if (y + AB_WAVE > LVU_H) break;
        if (!det.m->track[i].playing || y < LVU_NAV_H) continue;
        a->x1 = AB_NUM_X + num_w(i) - AB_WAVE, a->y1 = y;
        a->x2 = a->x1 + AB_WAVE - 1, a->y2 = y + AB_WAVE - 1;
        return 1;
    }
    return 0;
}

/* Drawing. */
/* The page's colour on the rows above `h`: down to AH_TINT_ROWS a gradient. */
static void put_ground(lv_layer_t *l, int h, int opa) {
    lv_draw_rect_dsc_t d;
    int ramp = LV_MIN(h, AH_TINT_ROWS);
    lv_area_t a = {0, 0, LVU_W - 1, ramp - 1};
    lv_color_t top, foot;
    top = lvu_rgb(det.m->top), foot = lvu_rgb(det.m->bottom);
    lv_draw_rect_dsc_init(&d);
    d.bg_opa = (lv_opa_t)opa, d.bg_color = top;
    if (det.m->top != det.m->bottom) {
        d.bg_grad.dir = LV_GRAD_DIR_VER, d.bg_grad.stops_count = 2;
        d.bg_grad.stops[0].color = top;
        d.bg_grad.stops[1].color = lv_color_mix(foot, top, (uint8_t)(ramp * 255 / AH_TINT_ROWS));
        d.bg_grad.stops[0].opa = d.bg_grad.stops[1].opa = LV_OPA_COVER;
        d.bg_grad.stops[0].frac = 0, d.bg_grad.stops[1].frac = 255;
    }
    lv_draw_rect(l, &d, &a);
    if (h > ramp) lvu_put_fill(l, 0, ramp, LVU_W, h - ramp, det.m->bottom, opa, 0);
}

static const line_t *text_of(int i, int w) {
    int k = i % TEXTS;
    if (det.text[k].track != i + 1 || det.text[k].room != w) {
        det.text[k].track = i + 1;
        det.text[k].room = w;
        lvu_fit(det.text[k].t, sizeof det.text[k].t, det.m->track[i].text, 20, w);
        det.text[k].w = lvu_text_w(det.text[k].t, 20);
    }
    return &det.text[k];
}

static void set_sw_x(void *p, int32_t v) {
    (void)p;
    det.sw_x = (int)v;
    if (det.root) lv_obj_invalidate(det.root);
}

static void sw_done(lv_anim_t *a) {
    (void)a;
    det.sw_item = 0, det.sw_x = 0;
}

static void put_strip(lv_layer_t *l, int i, int y) {
    int left = det.sw_x < 0, past = LV_ABS(det.sw_x) >= SWIPE_PX, h = AB_ROW_H - 1;
    int cx = left ? LVU_W - SWIPE_PX / 2 : SWIPE_PX / 2, w = SWIPE_PX - 4, opa = past ? 255 : 110;
    int star = det.m->track[i].star;
    const lv_image_dsc_t *g = lvu_pic_of(left ? (star ? "rm_ic_unfav" : "rm_ic_fav") : "rm_ic_next");
    const char *word = left ? (star ? det.m->sw_unfav : det.m->sw_fav) : det.m->sw_next;
    int gh = g ? (int)g->header.h : 0, top;
    unsigned colour = (unsigned)(255 - opa) << 24 | lvu_pal.text;
    char one[48];
    lvu_fit(one, sizeof one, word ? word : "", 13, w);
    top = y + (h - gh - (word && *word ? 16 : 0)) / 2;
    lvu_put_fill(l, 0, y, LVU_W, h,
                 light_tint()     ? 0x000000
                 : lvu_host.light ? lvu_pal.surface2
                                  : lvu_pal.surface2,
                 light_tint() ? 24 : 255, 0);
    if (g) lvu_put_image(l, g, cx - (int)g->header.w / 2, top, 256, opa);
    if (one[0]) lvu_put_text(l, one, cx - w / 2, top + gh, w, 16, 13, colour, LV_TEXT_ALIGN_CENTER, 1);
}

static void put_track(lv_layer_t *l, int i, int y, float a) {
    const lvd_track *t = &det.m->track[i];
    const lv_image_dsc_t *g;
    const line_t *text;
    int ox = det.sw_item == i + 1 ? det.sw_x : 0;
    int nw = num_w(i), x = AB_NUM_X + nw + AB_NUM_GAP + ox, opa = (int)(a * 255);
    int end = RM_MORE_RIGHT - RM_MORE_W + (RM_MORE_W - RM_DOTS_PX) / 2 + RM_INK_X - RM_INK_GAP + ox;
    char num[8];
    if (ox) {
        put_strip(l, i, y);
        lvu_put_fill(l, ox, y, LVU_W, AB_ROW_H, det.m->bottom, 255, 0);
    }
    if (det.lit && det.hit == i && !det.more && !ox)
        lvu_put_fill(l, 0, y, LVU_W, AB_ROW_H,
                     light_tint()     ? lvu_accent(0x000000)
                     : lvu_host.light ? lvu_pal.press
                                      : lvu_accent(0xFFFFFF),
                     light_tint()     ? (lvu_pal.accent ? opa * LVU_LIT / 255 : opa * 22 / 255)
                     : lvu_host.light ? opa
                                      : (lvu_pal.accent ? opa * LVU_LIT / 255 : opa / 5),
                     0);
    if (t->playing)
        lvu_put_bars(l, AB_NUM_X + nw - AB_WAVE + ox, y + AB_WAVE_Y, AB_WAVE, det.m->on ? det.phase : -1, opa);
    else {
        lv_snprintf(num, sizeof num, "%d", t->num);
        lvu_put_text(l, num, AB_NUM_X + ox, y + AB_NUM_Y, nw, AB_TEXT_H, AB_NUM_PX, ink(sub_col(), a),
                     LV_TEXT_ALIGN_RIGHT, 1);
    }
    if (t->marks) {
        lvu_image_dsc(&det.mark, t->marks_w, PA_DSD_H, t->marks, 1);
        lvu_put_image(l, &det.mark, end - t->marks_w, y + AB_TEXT_Y + (AB_TEXT_H - PA_DSD_H) / 2, 256, opa);
        end -= t->marks_w + MARK_GAP;
    }
    if (t->star) end -= FS_STAR_ROOM;
    text = text_of(i, end - x);
    lvu_put_text(l, text->t, x, y + AB_TEXT_Y, end - x, AB_TEXT_H, 20, ink(t->off ? lvu_pal.text3 : lvu_pal.text, a),
                 LV_TEXT_ALIGN_LEFT, 1);
    if (t->star && (g = lvu_pic_of("sg_star")) != NULL)
        lvu_put_image(l, g, x + text->w + FS_STAR_GAP, y + AB_ROW_H / 2 - FS_STAR / 2 + FS_STAR_DY,
                      256 * FS_STAR / (int)g->header.w, opa * 142 / 255);
    if ((g = lvu_pic_of("rm_dots")) != NULL)
        lvu_put_image(l, g, RM_MORE_RIGHT - RM_MORE_W + (RM_MORE_W - RM_DOTS_PX) / 2 + ox,
                      y + (AB_ROW_H - RM_DOTS_PX) / 2, 256,
                      opa * (det.lit && det.hit == i && det.more ? 255 : 140) / 255);
    lvu_put_fill(l, x, y + AB_ROW_H - 1, AB_ROW_W + ox - x, 1,
                 light_tint()     ? 0x000000
                 : lvu_host.light ? lvu_pal.hair
                                  : 0xFFFFFF,
                 light_tint()     ? opa * 24 / 255
                 : lvu_host.light ? opa
                                  : opa * 34 / 255,
                 0);
}

static void put_header(lv_layer_t *l, int y, float a) {
    const lv_image_dsc_t *g;
    int opa = (int)(a * 255), w, x, i, b = y + AH_BTN_Y + det.two;
    for (i = 0; i < 2; ++i)
        lvu_put_text(l, det.line[i], AH_TEXT_X, y + AH_TITLE_Y + i * AH_TITLE_LH, AH_TEXT_W, AH_TITLE_H, 22,
                     ink(lvu_pal.text, a), LV_TEXT_ALIGN_CENTER, 1);
    lvu_put_text(l, det.artist, AH_TEXT_X, y + AH_ARTIST_Y + det.two, AH_TEXT_W, AH_ARTIST_H, 18, ink(sub_col(), a),
                 LV_TEXT_ALIGN_CENTER, 1);
    lvu_put_text(l, det.meta, AH_TEXT_X, y + AH_META_Y + det.two, AH_TEXT_W, AH_META_H, 15, ink(sub_col(), a),
                 LV_TEXT_ALIGN_CENTER, 1);
    if (!det.m->count) return; /* (no pills over no tracks) */
    g = lvu_pic_of(det.lit && det.hit == HIT_SHUFFLE ? "ah_shuffle_down" : "ah_shuffle");
    if (g) lvu_put_image(l, g, AH_SHUF_X + (AH_SHUF_W - AH_DISC) / 2, b + (AH_BTN_H - AH_DISC) / 2, 256, opa);
    g = lvu_pic_of(det.lit && det.hit == HIT_PLAY ? "ah_pill_down" : "ah_pill");
    if (g) lvu_put_image(l, g, AH_PLAY_X, b + (AH_BTN_H - AH_PILL_H) / 2, 256, opa);
    w = lvu_text_w(det.m->play, 18);
    x = AH_PLAY_X + (AH_PLAY_W - (AH_PILL_GLYPH + AH_PILL_GAP + w)) / 2;
    g = lvu_pic_of("ah_play");
    if (g) lvu_put_image(l, g, x, b + (AH_BTN_H - AH_PILL_GLYPH) / 2, 256, opa);
    lvu_put_text(l, det.m->play, x + AH_PILL_GLYPH + AH_PILL_GAP, b, w + 4, AH_BTN_H, 18,
                 ink(lvu_host.light ? 0xFFFFFF : 0x141414, a), LV_TEXT_ALIGN_LEFT, 1);
}

static void put_cover(lv_layer_t *l) {
    int x, y, side, fx, fy, fside, opa = 255, r;
    if (lvn_lent()) return; /* (Now Playing draws it) */
    cover_place(&x, &y, &side);
    r = cover_radius(side);
    if (det.s.off > 0) opa = 255 - LV_MIN(det.s.off, AH_ART + 10) * 255 / (AH_ART + 10);
    if (det.p < 1) {
        if (det.from && det.from(&fx, &fy, &fside)) {
            opa = mix(255, opa, det.p); /* (scrolled away it comes back into sight on its way) */
            r = mix(cover_radius(fside), r, det.p);
        } else { /* nowhere to come from: it grows in its place */
            fside = side * 4 / 5, fx = x + (side - fside) / 2, fy = y + (side - fside) / 2;
            opa = (int)((float)opa * part(det.p * 1.5f));
        }
        side = mix(fside, side, det.p), x = mix(fx, x, det.p), y = mix(fy, y, det.p);
    }
    if (opa > 0 && y + side > 0) {
        lvu_put_cover_r(l, &det.art, x, y, side, r, opa);
        if (det.m->pending) lvu_put_spinner(l, x + side / 2, y + side / 2, COVER_SPIN_R, lvu_host.now_ms(), opa);
    }
}

/* No track: the spinner while they are on their way, else why. */
static void put_wait(lv_layer_t *l, int y, float a) {
    if (det.m->spin)
        lvu_put_spinner(l, LVU_W / 2, y + 12, 12, lvu_host.now_ms(), (int)(a * 255));
    else if (det.m->empty)
        lvu_put_text(l, det.m->empty, 16, y, LVU_W - 32, 40, 16, ink(lvu_pal.text2, a), LV_TEXT_ALIGN_CENTER, 2);
}

static void on_draw(lv_layer_t *l) {
    float a = part((det.p - TEXT_FROM) / (1 - TEXT_FROM));
    int oy = -det.s.off + (int)((1 - part(det.p)) * RISE), i, y, h, band;
    const lv_area_t *c = &l->_clip_area, *b = &det.beat_box;
    if (b->x2 > b->x1 && c->x1 >= b->x1 && c->x2 <= b->x2 && c->y1 >= b->y1 && c->y2 <= b->y2) {
        put_ground(l, LVU_H, 255); /* (only the bars are asked for: nothing else is in their box) */
        lvu_put_bars(l, b->x1, b->y1, AB_WAVE, det.m->on ? det.phase : -1, 255);
        return;
    }
    if (det.standalone_morph && det.p < 1.0f)
        lvu_put_under(l, lvu_host.morph.under, lvu_host.morph.x, lvu_host.morph.y, lvu_host.morph.side);
    put_ground(l, LVU_H, det.from ? (int)(part(det.p / SOLID) * 255) : 255);
    if (a > 0) {
        for (i = track_at(-oy); i < det.m->count && (y = oy + row_y(i)) - AB_DISC_H < LVU_H; ++i) {
            if (det.m->track[i].disc && det.m->track[i].num == 1)
                lvu_put_text(l, det.m->disc[det.m->track[i].disc - 1], AB_NUM_X, y - AB_DISC_H + AB_DISC_Y, 280,
                             AB_TEXT_H, AB_DISC_PX, ink(sub_col(), a), LV_TEXT_ALIGN_LEFT, 1);
            if (y < LVU_H) put_track(l, i, y, a);
        }
        y = oy + row_y(det.m->count) + AB_FOOT_GAP;
        if (y < LVU_H)
            lvu_put_text(l, det.m->foot, AB_NUM_X, y, LVU_W - AB_NUM_X - AB_FOOT_R, AB_FOOT_TEXT_H, AB_FOOT_PX,
                         ink(sub_col(), a), LV_TEXT_ALIGN_LEFT, 1);
        if (oy + hdr_h() > 0) put_header(l, oy, a);
        if (!det.m->count) put_wait(l, oy + AH_HDR_H - 40 + det.two, a);
    }
    put_cover(l);
    if (det.standalone_morph && det.p < 1.0f) lvu_put_morph_bar(l, det.p);
    /* Soft top fade under navbar when scrolling, and navbar title once the header's title is under it */
    {
        int top_opa = LV_CLAMP(0, det.s.off * 255 / 12, 255) * (int)(a * 255) / 255;
        band = LV_CLAMP(0, (det.s.off - (AH_TITLE_Y - LVU_NAV_H)) * 255 / 24, 255) * (int)(a * 255) / 255;
        if (top_opa > 0) {
            lv_draw_rect_dsc_t fd;
            lv_area_t fa = {0, LVU_NAV_H, LVU_W - 1, LVU_NAV_H + 20 - 1};
            lv_color_t top = lvu_rgb(det.m->top), foot = lvu_rgb(det.m->bottom);
            lv_color_t at_nav =
                det.m->top != det.m->bottom ? lv_color_mix(foot, top, (uint8_t)(LVU_NAV_H * 255 / AH_TINT_ROWS)) : top;
            put_ground(l, LVU_NAV_H, LV_MAX(top_opa, band));
            lv_draw_rect_dsc_init(&fd);
            fd.bg_opa = LV_OPA_COVER;
            fd.bg_grad.dir = LV_GRAD_DIR_VER, fd.bg_grad.stops_count = 2;
            fd.bg_grad.stops[0].color = fd.bg_grad.stops[1].color = at_nav;
            fd.bg_grad.stops[0].frac = 0, fd.bg_grad.stops[1].frac = 255;
            fd.bg_grad.stops[0].opa = (lv_opa_t)top_opa, fd.bg_grad.stops[1].opa = 0;
            lv_draw_rect(l, &fd, &fa);
        }
        if (band)
            lvu_put_text(l, det.small, TITLE_X, 0, NAV_VIEW_X - 8 - TITLE_X, LVU_NAV_H, 20,
                         ink(lvu_pal.text, (float)band / 255), LV_TEXT_ALIGN_LEFT, 1);
    }
    if (det.bar && det.s.end) {
        h = LV_MAX((LVU_H - LVU_NAV_H - 8) * LVU_H / (det.s.end + LVU_H), 28);
        y = (LVU_H - LVU_NAV_H - 8 - h) * LV_CLAMP(0, det.s.off, det.s.end) / det.s.end;
        lvu_put_fill(l, LVU_W - 5, LVU_NAV_H + 4 + y, 3, h, lvu_pal.scroll, (int)((float)det.bar * a), 1);
    }
}

/* The finger. */
static void light(int on) {
    if (on == det.lit) return;
    det.lit = on;
    lv_obj_invalidate(det.root);
}

static int hit_at(int x, int y) {
    int b = AH_BTN_Y + det.two, i;
    if (y < LVU_NAV_H) return x >= TITLE_X && x < NAV_VIEW_X && det.s.off > 0 ? HIT_TITLE : HIT_NONE;
    y += det.s.off;
    if (det.m->count && y >= b && y < b + AH_BTN_H) {
        if (x >= AH_SHUF_X && x < AH_SHUF_X + AH_SHUF_W) return HIT_SHUFFLE;
        if (x >= AH_PLAY_X && x < AH_PLAY_X + AH_PLAY_W) return HIT_PLAY;
    }
    i = track_at(y);
    if (i >= det.m->count || y < row_y(i)) return HIT_NONE;
    return i;
}

static void on_root(lv_event_t *e) {
    lv_event_code_t c = lv_event_get_code(e);
    unsigned now = lvu_host.now_ms();
    lv_point_t p;
    int hit;
    if (c == LV_EVENT_DRAW_MAIN) on_draw(lv_event_get_layer(e));
    if (c == LV_EVENT_COVER_CHECK && (!det.from || det.p >= SOLID)) lvu_cover(e);
    if (!det.want || det.leaving) return; /* (on its way out) */
    if (c == LV_EVENT_PRESSED) {
        lv_indev_get_point(lvu_indev, &p);
        lv_anim_delete(&det.sw_x, NULL);
        det.sw_on = 0, det.sw_item = 0, det.sw_x = 0;
        det.sw_x0 = p.x, det.sw_y0 = p.y;
        lvu_scroll_press(&det.s, p.y);
        det.press_at = now, det.hit = lvu_scroll_settled(&det.s) && det.p > SOLID ? hit_at(p.x, p.y) : HIT_NONE;
        det.more = det.hit >= 0 && p.x >= RM_MORE_RIGHT - RM_MORE_W;
    }
    if (c == LV_EVENT_PRESSED || c == LV_EVENT_PRESSING) {
        lv_indev_get_point(lvu_indev, &p);
        if (det.sw_on || (det.hit >= 0 && !det.more && det.m->swipe && !det.s.drag && det.sw_x0 >= SWIPE_EDGE)) {
            int dx = p.x - det.sw_x0, dy = p.y - det.sw_y0;
            if (!det.sw_on) {
                int ok = (dx > 0 && (det.m->swipe & 1)) || (dx < 0 && (det.m->swipe & 2));
                if (ok && LV_ABS(dx) >= SWIPE_SLOP && LV_ABS(dx) * 2 > LV_ABS(dy) * 3) {
                    light(0);
                    det.sw_on = 1, det.sw_item = det.hit + 1, det.hit = HIT_NONE, det.s.down = 0;
                }
            }
            if (det.sw_on) {
                dx -= LV_CLAMP(-SWIPE_SLOP, dx, SWIPE_SLOP);
                if (dx > 0 && !(det.m->swipe & 1)) dx = 0;
                if (dx < 0 && !(det.m->swipe & 2)) dx = 0;
                dx = LV_CLAMP(-SWIPE_MAX, dx, SWIPE_MAX);
                if (dx != det.sw_x) set_sw_x(NULL, dx);
                return;
            }
        }
        if (!det.s.down) return;
        if (lvu_scroll_move(&det.s, p.y) || lvu_touch_dragged())
            light(0);
        else if (!det.s.drag && det.hit != HIT_NONE && det.hit != HIT_TITLE && now - det.press_at >= PRESS_MS)
            light(1);
    } else if (c == LV_EVENT_LONG_PRESSED) {
        if (!lvu_scroll_holding(&det.s) || det.hit < 0 || det.sw_on) return;
        lvu_ask(LVD_MENU, det.hit);
        det.hit = HIT_NONE, det.s.down = 0;
        light(0);
    } else if (c == LV_EVENT_RELEASED || c == LV_EVENT_PRESS_LOST) {
        if (det.sw_on) {
            int item = det.sw_item - 1, sx = det.sw_x;
            lv_anim_t a;
            det.sw_on = 0;
            lv_anim_init(&a);
            lv_anim_set_var(&a, &det.sw_x);
            lv_anim_set_exec_cb(&a, set_sw_x);
            lv_anim_set_values(&a, sx, 0);
            lv_anim_set_duration(&a, SWIPE_MS);
            lv_anim_set_path_cb(&a, lv_anim_path_ease_out);
            lv_anim_set_completed_cb(&a, sw_done);
            lv_anim_start(&a);
            if (c == LV_EVENT_RELEASED && LV_ABS(sx) >= SWIPE_PX && item >= 0 && item < det.m->count)
                lvu_ask(sx > 0 ? LVD_SWIPE_R : LVD_SWIPE_L, item);
            return;
        }
        int tap = det.s.down && lvu_scroll_release(&det.s);
        hit = det.hit, det.hit = HIT_NONE;
        light(0);
        if (!tap || c != LV_EVENT_RELEASED || hit == HIT_NONE) return;
        lvu_point(&p);
        if (hit_at(p.x, p.y) != hit || (hit >= 0 && det.more != (p.x >= RM_MORE_RIGHT - RM_MORE_W))) return;
        if (hit == HIT_TITLE)
            lvu_scroll_top(&det.s);
        else if (hit < 0)
            lvu_ask(hit == HIT_PLAY ? LVD_PLAY : LVD_SHUFFLE, 0);
        else
            lvu_ask(det.more ? LVD_MENU : LVD_TRACK, hit);
    }
}

static int cover_at(int *x, int *y, int *side);
static void gone(void);

static void on_nav_tap(int ask) {
    if (!det.want || det.leaving) return;
    if (ask == LVU_BACK && det.closed) {
        int x, y, side;
        if (!cover_at(&x, &y, &side)) {
            det.leaving = 1, det.hit = HIT_NONE, det.s.coast = det.s.down = det.s.drag = 0;
            light(0);
            lvu_ask(det.standalone_morph ? LVU_BACK : LVD_BACK, 0);
        } else
            lvd_close();
    } else
        lvu_ask(ask, 0);
}

/* Opening and closing. */
static void nav_to(int no_more) {
    static const lvu_nav nav[3] = {{7, 44, LVU_BACK, "ah_nav_back", "ah_nav_back_down"},
                                   {NAV_VIEW_X, NAV_VIEW_W, LVD_MORE, "pod_nav_more", "pod_nav_more_down"},
                                   {260, 60, LVD_PLAYER, "ah_nav_play", "ah_nav_play_down"}},
                         bare[2] = {{7, 44, LVU_BACK, "ah_nav_back", "ah_nav_back_down"},
                                    {260, 60, LVD_PLAYER, "ah_nav_np", "ah_nav_np_down"}};
    lv_obj_clean(det.nav);
    lvu_nav_build(det.nav, no_more ? bare : nav, no_more ? 2 : 3, on_nav_tap);
}

void lvd_build(void) {
    lv_memzero(&det, sizeof det);
    det.root = lvu_box(lv_screen_active(), 0, 0, LVU_W, LVU_H);
    lv_obj_set_clickable(det.root, true);
    lv_obj_add_event_cb(det.root, on_root, LV_EVENT_ALL, NULL);
    det.nav = lvu_box(det.root, 0, 0, LVU_W, LVU_NAV_H + 20);
    lv_obj_set_hidden(det.root, 1);
    lvn_build(); /* over it */
}

static void show_at(void) { /* the page at det.p */
    int a = (int)(part(det.want ? det.p / SOLID : (det.p - TEXT_FROM) / (1 - TEXT_FROM)) * 255);
    lv_obj_set_style_opa(det.nav, (lv_opa_t)a, 0);
    lv_obj_set_hidden(det.nav, a == 0);
    lv_obj_invalidate(det.root);
}

void lvd_show(const lvd_model *m, int (*from)(int *x, int *y, int *side), void (*closed)(void)) {
    lv_obj_t *root = det.root, *nav = det.nav;
    lv_memzero(&det, sizeof det);
    det.root = root, det.nav = nav, det.m = m, det.from = from, det.closed = closed;
    nav_to(m->no_more);
    det.up = det.want = 1, det.hit = HIT_NONE, det.then = lvu_host.now_ms();
    lvu_image_dsc(&det.art, AH_ART, AH_ART, m->cover, 1);
    lay_out();
    lv_obj_set_hidden(root, 0);
    show_at();
}

void lvd_close(void) {
    int x, y, side;
    if (!det.up || !det.want) return;
    if (!det.standalone_morph && det.closed && (det.leaving || !cover_at(&x, &y, &side))) {
        if (lvu_host.slide) lvu_host.slide(-3);
        det.want = 0, det.leaving = 0, det.s.coast = det.s.down = det.s.drag = 0;
        light(0);
        gone();
        return;
    }
    det.want = 0, det.leaving = 0, det.s.coast = det.s.down = det.s.drag = 0;
    light(0);
}

/* The playing track's bars go on: only their box is drawn, and the host's timer may still rest (lvu_ambient). */
static void beat(unsigned now) {
    lv_area_t a;
    det.beat_box.x2 = det.beat_box.x1;
    if (!det.m->on || !det.want || det.leaving || det.p != 1 || det.rolling || det.s.down || det.s.coast ||
        det.s.off != det.drawn || lvn_shown() || !beat_box(&a))
        return;
    det.beat_box = a;
    if (now - det.beat_at < BEAT_MS) return;
    det.beat_at = now, ++det.phase;
    lv_obj_invalidate_area(det.root, &a);
    lvu_ambient();
}

static void gone(void) {
    lv_anim_delete(&det.sw_x, NULL);
    det.up = 0, det.leaving = 0, det.p = det.v = 0, det.sw_on = det.sw_item = det.sw_x = 0;
    if (!det.standalone_morph)
        lv_obj_set_hidden(det.root, 1); /* (else it draws the page below until its window goes) */
    if (det.closed) det.closed();
    lvu_ask(LVD_CLOSED, 0);
}

void lvd_step(void) {
    unsigned now = lvu_host.now_ms(), dt = LV_MIN(now - det.then, 64), go;
    int bar;
    lvn_step();
    if (!det.up || det.leaving) return;
    det.then = now;
    if (det.p != (float)det.want || det.v != 0) {
        if (!det.rolling) det.behind = 1000.0f / 60 - (float)dt;
        det.rolling = 1;
        for (go = lvu_paced(&det.behind, dt); go; --go) {
            det.v -= SPRING * SPRING * (det.p - (float)det.want) + 2 * SPRING * det.v;
            det.p += det.v;
        }
        if (LV_ABS(det.p - (float)det.want) < 0.004f) det.p = (float)det.want, det.v = 0, det.rolling = 0;
        show_at();
        if (!det.want && det.p <= 0) {
            gone();
            return;
        }
    }
    lvu_scroll_step(&det.s, dt);
    bar = lvu_scroll_bar(&det.s);
    if (det.s.off != det.drawn || bar != det.bar) lv_obj_invalidate(det.root);
    beat(now);
    if (now - det.spin_at >= LVU_SPIN_STEP && ((det.m->spin && !det.m->count) || det.m->pending)) {
        det.spin_at = now;
        if (det.m->spin && !det.m->count)
            lv_obj_invalidate(det.root);
        else if (det.s.off < AH_ART + 10 && !lvn_lent()) {
            int x, y, side, r = COVER_SPIN_R + 1;
            cover_place(&x, &y, &side);
            x += side / 2, y += side / 2;
            lv_area_t a = {x - r, y - r, x + r, y + r};
            lv_obj_invalidate_area(det.root, &a);
        }
        lvu_ambient();
    }
    det.drawn = det.s.off, det.bar = bar;
}

int lvd_moving(void) {
    return lvn_moving() || lvm_moving() ||
           (det.up && (det.rolling || det.s.drag || det.s.coast || det.sw_on || lv_anim_get(&det.sw_x, NULL) != NULL));
}

int lvd_off(void) { return det.up && det.want && !det.leaving ? LV_MAX(det.s.off, 0) : -1; }

void lvd_stand(int off) {
    if (!det.up) return;
    det.p = 1, det.v = 0;
    lvu_scroll_to(&det.s, LV_MIN(off, det.s.end));
    show_at();
}

int lvd_shown(void) { return det.up ? (int)(part(det.p) * LVU_SHOWN) : 0; }

/* Where Now Playing's cover comes from and goes back to: the header's, unless it is scrolled away. */
static int cover_at(int *x, int *y, int *side) {
    if (!det.up || !det.want || det.leaving) return 0;
    cover_place(x, y, side);
    return *y + *side > LVU_NAV_H;
}

void lvd_player(const lvn_model *m) { lvn_show(m, cover_at, NULL); }

void lvd_changed(int what) {
    if (!det.up) return;
    if (what) lay_out();
    if (det.s.off > det.s.end && !det.s.down) lvu_scroll_to(&det.s, det.s.end);
    lv_obj_invalidate(det.root);
}

void lvd_give(const lvd_model *m) {
    lv_memzero(&det, sizeof det);
    det.m = m;
}

static int morph_from(int *x, int *y, int *side) {
    if (!lvu_host.morph.under || lvu_host.morph.side <= 0) return 0;
    *x = lvu_host.morph.x, *y = lvu_host.morph.y, *side = lvu_host.morph.side;
    return 1;
}

static void morph_closed(void) {
    lvu_morph_closed = 1;
    lvu_ask(LVU_BACK, 0);
}

static void page_build(void) {
    const lvd_model *m = det.m;
    lv_indev_set_long_press_time(lvu_indev, RM_LONG_MS);
    lvd_build();
    lvm_build();
    if (lvu_host.morph.under && m && m->cover) {
        lvu_morph_accepted = 1;
        lvd_show(m, morph_from, morph_closed);
        det.standalone_morph = 1;
        if (lvu_host.morph.start_open) lvd_stand(0);
    } else {
        lvd_show(m, NULL, NULL);
    }
}

const lvu_view lvd_view = {page_build, lvd_step, NULL, lvd_moving, NULL, NULL, NULL};
