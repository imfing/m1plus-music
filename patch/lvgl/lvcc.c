/* LVGL Liquid Glass Control Center view (docs/modules/pulldown.md, docs/modules/lvgl.md):
 *   Fullscreen 320 x 450 Liquid Glass sheet below the status bar with:
 *     - Spring slide-in from top on open, smooth drag-up-to-dismiss and tap-outside dismiss
 *     - Horizontal swipe between Page 1 (Tiles + Brightness) and Page 2 (Media + Discs + Pills)
 *     - 500 ms long-press on Wi-Fi / Bluetooth tiles
 *     - Native Dark / Tinted / Light palette + accent glow support
 *
 * Copyright (c) 2026 Xin. MIT licence (see LICENSE). Uses LVGL (https://github.com/lvgl/lvgl, MIT, Copyright (c) LVGL Kft).
 */
#include "lvcore.h"
#include "../lvcc_view.h"

/* Sheet geometry (320 x 450 canvas below 30 px status bar) */
#define VCC_SX 6
#define VCC_SY 6
#define VCC_SW 308
#define VCC_SH 312
#define VCC_SR LVU_R_CC

/* Page 1 tile grid (relative to sheet top-left) */
#define VCC_COL0 43
#define VCC_COL_STEP 74
#define VCC_ROW0_LAB 44
#define VCC_ROW1_LAB 148
#define VCC_ROW0_NOLAB 60
#define VCC_ROW1_NOLAB 156
#define VCC_TILE_D 56
#define VCC_TILE_HIT 34
#define VCC_THEME_W 64
#define VCC_THEME_H 38
#define VCC_THEME_K 32
#define VCC_THEME_DX 13
#define VCC_THEME_MS 200

/* Page 1 brightness capsule (relative to sheet) */
#define VCC_BL_X 14
#define VCC_BL_Y 228
#define VCC_BL_W 280
#define VCC_BL_H 54
#define VCC_BL_SL_X 54
#define VCC_BL_SL_W 200

/* Page 2 media card, 2x2 action discs card, 2 stacked status pills (aligned to mod_pulldown.py) */
#define VCC_M_X 10
#define VCC_CARD_R (VCC_SR - VCC_M_X) /* concentric with outer sheet (28 - 10 = 18) */
#define VCC_M_Y 12
#define VCC_M_W 288
#define VCC_M_H 120
#define VCC_M_COV_X 22
#define VCC_M_COV_Y 24
#define VCC_M_COV_S LVCC_COVER_PX

#define VCC_M_TX_X 130
#define VCC_M_FAV_X 254
#define VCC_M_FAV_Y 22
#define VCC_M_FAV_S 32

#define VCC_M_TR_Y 59
#define VCC_M_TR_S 44
#define VCC_M_PREV_X 142
#define VCC_M_PLAY_X 186
#define VCC_M_NEXT_X 230
#define VCC_M_PLAY_ONLY_X 186

#define VCC_M_BAR_X 130
#define VCC_M_BAR_Y 102
#define VCC_M_BAR_W 156
#define VCC_M_BAR_H 5

#define VCC_D_X 10
#define VCC_D_Y 142
#define VCC_D_W 140
#define VCC_D_H 142
#define VCC_D_CX0 47
#define VCC_D_CX1 113
#define VCC_D_CY0 179
#define VCC_D_CY1 247
#define VCC_D_S 54

#define VCC_P_X 158
#define VCC_P_W 140
#define VCC_P_H 67
#define VCC_P0_Y 142
#define VCC_P1_Y 217

/* Footer segmented page indicator / grabber bar (38 x 4: active 24 px, inactive 10 px, 4 px gap, true r=2 semicircle ends) */
#define VCC_BAR_Y 296
#define VCC_BAR_H 4
#define VCC_BAR_LONG 24
#define VCC_BAR_SHORT 10
#define VCC_BAR_GAP 4
#define VCC_BAR_W (VCC_BAR_LONG + VCC_BAR_GAP + VCC_BAR_SHORT)

/* Timing & gesture thresholds */
#define VCC_OPEN_MS 220
#define VCC_CLOSE_MS 170
#define VCC_SNAP_MS 220
#define VCC_HOLD_MS 500
#define VCC_DRAG_SLOP 10
#define VCC_DISMISS_PX 64

enum { VCC_G_NONE = 0, VCC_G_UNDECIDED, VCC_G_HPAGE, VCC_G_VDISMISS, VCC_G_BRIGHT, VCC_G_OUTSIDE };

enum {
    VCC_HIT_NONE = 0,
    VCC_HIT_TILE,
    VCC_HIT_MEDIA_CARD,
    VCC_HIT_MEDIA_PLAY,
    VCC_HIT_MEDIA_PREV,
    VCC_HIT_MEDIA_NEXT,
    VCC_HIT_MEDIA_FAV,
    VCC_HIT_DISC,
    VCC_HIT_PILL,
    VCC_HIT_DOTS
};

static struct {
    const lvcc_model *m;
    lv_obj_t *root;
    unsigned rev;
    /* Open / close spring state: open_p 0..1024 */
    int open_p, open_from, open_to, open_anim, closing, dismissed;
    unsigned open_t0, open_dur;
    /* Horizontal page state: page_x 0..VCC_SW */
    int page, page_x, page_from, page_to, page_anim;
    unsigned page_t0, page_dur;
    /* Appearance pill toggle slide: 0 = Light/Sun (left), 1024 = Dark/Moon (right) */
    int theme_p, theme_from, theme_to, theme_anim;
    unsigned theme_t0;
    /* Interactive touch state */
    int down, gest;
    int x0, y0, lx, ly;
    int page_x0;
    int dismiss_dy;
    int br_val;
    int hit_kind, hit_idx;
    int hold_fired;
    unsigned down_t, move_t;
    int vx, vy; /* px/s */
} vcc;

static int vcc_clamp(int v, int lo, int hi) { return v < lo ? lo : v > hi ? hi : v; }

static int vcc_ease_out3(unsigned el, unsigned dur) {
    int r;
    if (!dur || el >= dur) return 1024;
    r = (int)((dur - el) * 1024u / dur);
    return 1024 - (r * r >> 10) * r / 1024;
}

static int vcc_area_intersect(lv_area_t *res, const lv_area_t *a, const lv_area_t *b) {
    res->x1 = LV_MAX(a->x1, b->x1);
    res->y1 = LV_MAX(a->y1, b->y1);
    res->x2 = LV_MIN(a->x2, b->x2);
    res->y2 = LV_MIN(a->y2, b->y2);
    return res->x1 <= res->x2 && res->y1 <= res->y2;
}

static int vcc_sheet_y(void) {
    int base = VCC_SY - (1024 - vcc.open_p) * (VCC_SH + 24) / 1024;
    if (vcc.gest == VCC_G_VDISMISS) base -= vcc.dismiss_dy;
    return base;
}

static int vcc_tile_cx(int slot) { return VCC_COL0 + (slot % 4) * VCC_COL_STEP; }

static int vcc_tile_cy(int slot) {
    int row = slot / 4;
    if (vcc.m && !vcc.m->labels) return row == 0 ? VCC_ROW0_NOLAB : VCC_ROW1_NOLAB;
    return row == 0 ? VCC_ROW0_LAB : VCC_ROW1_LAB;
}

static void vcc_start_open(int to, unsigned dur) {
    vcc.open_from = vcc.open_p;
    vcc.open_to = to;
    vcc.open_t0 = lvu_host.now_ms();
    vcc.open_dur = dur;
    vcc.open_anim = 1;
    vcc.closing = (to == 0);
    if (vcc.root) lv_obj_invalidate(vcc.root);
}

static void vcc_start_page(int target) {
    int to = target ? VCC_SW : 0;
    int dist = LV_ABS(to - vcc.page_x);
    unsigned dur = (unsigned)(VCC_SNAP_MS * dist / VCC_SW);
    if (dur < 90) dur = 90;
    if (target != vcc.page) {
        vcc.page = target;
        lvu_ask(LVCC_PAGE, target);
    }
    if (dist == 0) {
        vcc.page_x = to;
        vcc.page_anim = 0;
        if (vcc.root) lv_obj_invalidate(vcc.root);
        return;
    }
    vcc.page_from = vcc.page_x;
    vcc.page_to = to;
    vcc.page_t0 = lvu_host.now_ms();
    vcc.page_dur = dur;
    vcc.page_anim = 1;
    if (vcc.root) lv_obj_invalidate(vcc.root);
}

/* ---------------------------------------------------------------------------
 * Drawing helpers
 */
static void vcc_draw_disc_btn(lv_layer_t *l, int cx, int cy, int side, const char *icon, int on, int dim, int pressed,
                              int opa) {
    const lv_image_dsc_t *pic = icon && *icon ? lvu_pic_of(icon) : NULL;
    int eff = dim ? opa * 115 / 255 : opa;
    int r = side / 2;
    /* Subtle glass halo / press feedback */
    if (pressed) {
        lvu_put_fill(l, cx - r - 3, cy - r - 3, side + 6, side + 6, lvu_accent(lvu_host.light ? 0x000000 : 0xFFFFFF),
                     eff * 48 / 255, r + 3);
    } else if (on && lvu_pal.accent && !dim) {
        lvu_put_fill(l, cx - r - 2, cy - r - 2, side + 4, side + 4, lvu_pal.accent, eff * 52 / 255, r + 2);
    }
    if (pic) {
        int scale = pressed ? 244 : 256;
        int dw = (int)pic->header.w * scale / 256;
        int dh = (int)pic->header.h * scale / 256;
        lvu_put_image(l, pic, cx - dw / 2, cy - dh / 2, scale, eff);
    } else {
        unsigned bg = on ? lvu_accent(lvu_host.light ? 0x1C1C1E : 0xFFFFFF)
                         : (lvu_host.light ? lvu_pal.surface2 : lvu_ink(0x323236));
        lvu_put_fill(l, cx - r, cy - r, side, side, bg, eff, r);
    }
}

/* Bare glyph button (media transport & star): no background disc halo, so tight neighbours never overlap. */
static void vcc_draw_glyph_btn(lv_layer_t *l, int cx, int cy, const char *icon, int dim, int pressed, int opa) {
    const lv_image_dsc_t *pic = icon && *icon ? lvu_pic_of(icon) : NULL;
    int eff = dim ? opa * 115 / 255 : pressed ? opa * 145 / 255 : opa;
    int scale = pressed && !dim ? 220 : 256;
    if (!pic) return;
    lvu_put_image(l, pic, cx - (int)pic->header.w * scale / 512, cy - (int)pic->header.h * scale / 512, scale, eff);
}

static unsigned vcc_label_px(const char *s, char *l1, char *l2, unsigned cap, int *two) {
    static const unsigned sizes[3] = {16, 14, 12};
    int i;
    for (i = 0; i < 3; ++i) {
        *two = lvu_wrap2(l1, l2, cap, s, sizes[i], 71);
        if (!*two) return sizes[i];
        {
            const char *tail = s + lv_strlen(l1);
            if (*tail == ' ') {
                while (*tail == ' ') ++tail;
                if (!lv_strcmp(l2, tail)) return sizes[i];
            }
        }
    }
    return 12;
}

static unsigned vcc_mix_rgb(unsigned a, unsigned b, int k) {
    unsigned out = 0;
    int s;
    k = vcc_clamp(k, 0, 1024);
    for (s = 0; s < 24; s += 8) {
        int ca = (int)((a >> s) & 255u), cb = (int)((b >> s) & 255u);
        out |= (unsigned)(ca + (cb - ca) * k / 1024) << s;
    }
    return out;
}

static unsigned vcc_theme_buf[2][20 * 20];

static void vcc_draw_tinted_icon(lv_layer_t *l, int slot, const char *name, int cx, int cy, unsigned rgb, int opa) {
    const lv_image_dsc_t *pic = lvu_pic_of(name);
    if (opa <= 0) return;
    if (pic && pic->data && pic->header.w <= 20 && pic->header.h <= 20) {
        int w = (int)pic->header.w, h = (int)pic->header.h, n = w * h, i;
        const unsigned *src = (const unsigned *)pic->data;
        unsigned *dst = vcc_theme_buf[slot & 1];
        unsigned base = ((rgb >> 16) & 255u) | (rgb & 0xff00u) | ((rgb & 255u) << 16);
        lv_image_dsc_t d;
        for (i = 0; i < n; ++i) {
            unsigned a = src[i] >> 24;
            dst[i] = a ? (base | (a << 24)) : 0u;
        }
        lvu_image_dsc(&d, w, h, dst, 1);
        lvu_put_image(l, &d, cx - w / 2, cy - h / 2, 256, opa);
        return;
    }
    /* Geometric fallback when icon assets are absent */
    if (slot == 0) {
        lvu_put_fill(l, cx - 4, cy - 4, 8, 8, rgb, opa, 4);
        lvu_put_fill(l, cx - 1, cy - 8, 2, 3, rgb, opa, 1);
        lvu_put_fill(l, cx - 1, cy + 5, 2, 3, rgb, opa, 1);
        lvu_put_fill(l, cx - 8, cy - 1, 3, 2, rgb, opa, 1);
        lvu_put_fill(l, cx + 5, cy - 1, 3, 2, rgb, opa, 1);
    } else {
        lvu_put_fill(l, cx - 6, cy - 6, 12, 12, rgb, opa, 6);
    }
}

/* macOS-style Light/Dark capsule pill toggle (Sun on left, Moon on right, sliding circular thumb). */
static void vcc_draw_theme_pill(lv_layer_t *l, int cx, int cy, int dim, int pressed, int opa) {
    int eff = dim ? opa * 115 / 255 : opa;
    int x = cx - VCC_THEME_W / 2, y = cy - VCC_THEME_H / 2, r = VCC_THEME_H / 2;
    int tx = cx - VCC_THEME_DX + (2 * VCC_THEME_DX) * vcc.theme_p / 1024;
    int kr = VCC_THEME_K / 2;
    unsigned track_bg = lvu_host.light ? lvu_pal.surface2 : lvu_ink(0x323236);
    unsigned thumb_bg = lvu_pal.accent ? lvu_pal.accent : 0xFFFFFFu;
    unsigned on_col = lvu_on_rgb(thumb_bg);
    unsigned off_col = lvu_host.light ? 0x6E6E73u : 0xFFFFFFu;
    int off_opa = (lvu_host.light ? 190 : 145) * eff / 255;
    int w_sun = 1024 - vcc.theme_p, w_moon = vcc.theme_p;
    lv_draw_rect_dsc_t d;
    lv_area_t a;

    if (pressed) {
        lvu_put_fill(l, x - 3, y - 3, VCC_THEME_W + 6, VCC_THEME_H + 6,
                     lvu_accent(lvu_host.light ? 0x000000 : 0xFFFFFF), eff * 44 / 255, r + 3);
    }
    /* Capsule track with subtle Liquid Glass rim */
    lv_draw_rect_dsc_init(&d);
    d.bg_color = lvu_rgb(track_bg);
    d.bg_opa = (lv_opa_t)eff;
    d.radius = r;
    d.border_width = 1;
    d.border_color = lvu_rgb(lvu_host.light ? 0x000000 : 0xFFFFFF);
    d.border_opa = (lv_opa_t)((lvu_host.light ? 20 : 34) * eff / 255);
    lv_area_set(&a, x, y, x + VCC_THEME_W - 1, y + VCC_THEME_H - 1);
    lv_draw_rect(l, &d, &a);

    /* Accent glow behind active thumb when accented */
    if (lvu_pal.accent && !dim)
        lvu_put_fill(l, tx - kr - 1, cy - kr - 1, VCC_THEME_K + 2, VCC_THEME_K + 2, lvu_pal.accent, eff * 44 / 255,
                     kr + 1);

    /* Sliding circular thumb */
    lv_draw_rect_dsc_init(&d);
    d.bg_color = lvu_rgb(thumb_bg);
    d.bg_opa = (lv_opa_t)eff;
    d.radius = kr;
    d.shadow_width = 8;
    d.shadow_offset_y = 2;
    d.shadow_color = lvu_rgb(0x000000);
    d.shadow_opa = (lv_opa_t)((lvu_host.light ? 44 : 76) * eff / 255);
    if (lvu_host.light && !lvu_pal.accent) {
        d.border_width = 1;
        d.border_color = lvu_rgb(0xD0D0D6);
        d.border_opa = (lv_opa_t)eff;
    }
    lv_area_set(&a, tx - kr, cy - kr, tx - kr + VCC_THEME_K - 1, cy - kr + VCC_THEME_K - 1);
    lv_draw_rect(l, &d, &a);

    /* Crisp Sun (left) & Moon (right) glyphs with smooth active/inactive color blend */
    vcc_draw_tinted_icon(l, 0, "!drop_cc_sun", cx - VCC_THEME_DX, cy, vcc_mix_rgb(off_col, on_col, w_sun),
                         off_opa + (eff - off_opa) * w_sun / 1024);
    vcc_draw_tinted_icon(l, 1, "!drop_cc_moon", cx + VCC_THEME_DX, cy, vcc_mix_rgb(off_col, on_col, w_moon),
                         off_opa + (eff - off_opa) * w_moon / 1024);
}

static void vcc_draw_page1(lv_layer_t *l, int ox, int sy, int opa) {
    const lvcc_model *m = vcc.m;
    int i;
    /* 4 x 2 tiles */
    for (i = 0; i < m->ntiles && i < LVCC_MAX_TILES; ++i) {
        const lvcc_tile *t = &m->tiles[i];
        int cx = ox + vcc_tile_cx(i);
        int cy = sy + vcc_tile_cy(i);
        int dim = t->off || m->blocked;
        int pressed = vcc.down && vcc.gest == VCC_G_UNDECIDED && vcc.hit_kind == VCC_HIT_TILE && vcc.hit_idx == i;
        if (t->kind == LVCC_TILE_THEME)
            vcc_draw_theme_pill(l, cx, cy, dim, pressed, opa);
        else
            vcc_draw_disc_btn(l, cx, cy, VCC_TILE_D, t->icon, t->on, dim, pressed, opa);
        if (m->labels && t->label && *t->label) {
            char line1[48], line2[48];
            unsigned col = (dim ? lvu_pal.text3 : lvu_pal.text2) | (unsigned)(255 - opa) << 24;
            int two = 0;
            unsigned px = vcc_label_px(t->label, line1, line2, sizeof line1, &two);
            int lh = px <= 13 ? 15 : 18;
            lvu_put_text(l, line1, cx - 35, cy + 31, 71, lh, px, col, LV_TEXT_ALIGN_CENTER, 1);
            if (two && line2[0])
                lvu_put_text(l, line2, cx - 35, cy + 31 + lh, 71, lh, px, col, LV_TEXT_ALIGN_CENTER, 1);
        }
    }

    /* Brightness frosted capsule */
    {
        int bx = ox + VCC_BL_X, by = sy + VCC_BL_Y;
        int active = vcc.gest == VCC_G_BRIGHT;
        int val = active ? vcc.br_val : m->brightness;
        int sx = ox + VCC_BL_SL_X, sw = VCC_BL_SL_W, cy = by + VCC_BL_H / 2;
        lvu_put_glass(l, bx, by, VCC_BL_W, VCC_BL_H, VCC_BL_H / 2, (lvu_host.light ? 196 : 148) * opa / 255, active, 0,
                      0, 0, 0);
        lvu_put_sun(l, bx + 22, cy, 0, opa);
        lvu_put_sun(l, bx + VCC_BL_W - 22, cy, 1, opa);
        lvu_put_slider(l, sx, cy, sw, val, 0, 100, 0, active, opa);
    }
}

static void vcc_draw_page2(lv_layer_t *l, int ox, int sy, int opa) {
    const lvcc_media *md = &vcc.m->media;
    int card_pressed = vcc.down && vcc.gest == VCC_G_UNDECIDED && vcc.hit_kind == VCC_HIT_MEDIA_CARD;
    int glass_opa = (lvu_host.light ? 196 : 148) * opa / 255;

    /* 1. Frosted Now Playing Media Card */
    {
        int mx = ox + VCC_M_X, my = sy + VCC_M_Y;
        int cx = ox + VCC_M_COV_X, cy = sy + VCC_M_COV_Y;
        int tw = md->has_fav ? (VCC_M_FAV_X - VCC_M_TX_X - 4) : VCC_M_BAR_W;
        char fit_t[96], fit_a[96];
        unsigned col1 = lvu_pal.text | (unsigned)(255 - opa) << 24;
        unsigned col2 = lvu_pal.text2 | (unsigned)(255 - opa) << 24;

        lvu_put_glass(l, mx, my, VCC_M_W, VCC_M_H, VCC_CARD_R, glass_opa, card_pressed, 0, 0, 0, 0);

        /* Rounded cover art or placeholder */
        if (md->cover) {
            lv_image_dsc_t cd;
            lvu_image_dsc(&cd, VCC_M_COV_S, VCC_M_COV_S, md->cover, 1);
            lvu_put_image(l, &cd, cx, cy, 256, opa);
        } else {
            lvu_put_fill(l, cx, cy, VCC_M_COV_S, VCC_M_COV_S, lvu_pal.surface2, opa, LVCC_COVER_R);
            lvu_put_bars(l, cx + (VCC_M_COV_S - 28) / 2, cy + (VCC_M_COV_S - 28) / 2, 28, -1, opa * 130 / 255);
        }

        /* Title & artist */
        lvu_fit(fit_t, sizeof fit_t, md->title && *md->title ? md->title : "", 18, tw);
        lvu_fit(fit_a, sizeof fit_a, md->artist && *md->artist ? md->artist : "", 15, tw);
        lvu_put_text(l, fit_t, ox + VCC_M_TX_X, my + 11, tw, 22, 18, col1, LV_TEXT_ALIGN_LEFT, 1);
        if (fit_a[0]) lvu_put_text(l, fit_a, ox + VCC_M_TX_X, my + 33, tw, 20, 15, col2, LV_TEXT_ALIGN_LEFT, 1);

        /* Favorite star */
        if (md->has_fav) {
            int f_pr = vcc.down && vcc.gest == VCC_G_UNDECIDED && vcc.hit_kind == VCC_HIT_MEDIA_FAV;
            int fcx = ox + VCC_M_FAV_X + VCC_M_FAV_S / 2, fcy = sy + VCC_M_FAV_Y + VCC_M_FAV_S / 2;
            if (md->fav && lvu_pal.accent && lvu_pic_of("np_fav")) {
                int s = f_pr ? VCC_M_FAV_S * 220 / 256 : VCC_M_FAV_S, r = s / 2;
                int eff = f_pr ? opa * 145 / 255 : opa;
                lvu_put_fill(l, fcx - r, fcy - r, s, s, lvu_host.light ? lvu_pal.surface2 : lvu_ink(0x3A3A3C), eff, r);
                vcc_draw_glyph_btn(l, fcx, fcy, "np_fav", 0, f_pr, opa);
            } else {
                vcc_draw_glyph_btn(l, fcx, fcy, md->fav_icon, 0, f_pr, opa);
            }
        }

        /* Transport buttons (bare glyphs: shrink + dim on press, no halo overlapping artist or progress bar) */
        if (md->has_skip) {
            int p_pr = vcc.down && vcc.gest == VCC_G_UNDECIDED && vcc.hit_kind == VCC_HIT_MEDIA_PREV;
            int n_pr = vcc.down && vcc.gest == VCC_G_UNDECIDED && vcc.hit_kind == VCC_HIT_MEDIA_NEXT;
            int off = md->src == LVCC_SRC_NONE;
            vcc_draw_glyph_btn(l, ox + VCC_M_PREV_X + VCC_M_TR_S / 2, sy + VCC_M_TR_Y + VCC_M_TR_S / 2, md->prev_icon,
                               off, p_pr, opa);
            vcc_draw_glyph_btn(l, ox + VCC_M_NEXT_X + VCC_M_TR_S / 2, sy + VCC_M_TR_Y + VCC_M_TR_S / 2, md->next_icon,
                               off, n_pr, opa);
        }
        {
            int pl_x = md->has_skip ? VCC_M_PLAY_X : VCC_M_PLAY_ONLY_X;
            int pl_pr = vcc.down && vcc.gest == VCC_G_UNDECIDED && vcc.hit_kind == VCC_HIT_MEDIA_PLAY;
            int off = md->src == LVCC_SRC_NONE;
            vcc_draw_glyph_btn(l, ox + pl_x + VCC_M_TR_S / 2, sy + VCC_M_TR_Y + VCC_M_TR_S / 2, md->play_icon, off,
                               pl_pr, opa);
        }

        /* Progress bar or Radio LIVE divider */
        if (md->live) {
            const char *lw = (md->live_word && *md->live_word) ? md->live_word : "LIVE";
            int ly = sy + VCC_M_BAR_Y + 1;
            int lw_px = vcc_clamp(lvu_text_w(lw, 13) + 12, 36, VCC_M_BAR_W - 16);
            int side = (VCC_M_BAR_W - lw_px) / 2;
            if (side > 4) {
                lvu_put_fill(l, ox + VCC_M_BAR_X, ly, side - 2, 3, lvu_pal.text3, opa * 160 / 255, 2);
                lvu_put_fill(l, ox + VCC_M_BAR_X + VCC_M_BAR_W - (side - 2), ly, side - 2, 3, lvu_pal.text3,
                             opa * 160 / 255, 2);
            }
            lvu_put_text(l, lw, ox + VCC_M_BAR_X + side, sy + VCC_M_BAR_Y - 5, lw_px, 16, 13, col1,
                         LV_TEXT_ALIGN_CENTER, 1);
        } else if (md->src != LVCC_SRC_RADIO) {
            int bx = ox + VCC_M_BAR_X, by = sy + VCC_M_BAR_Y, bw = VCC_M_BAR_W;
            int fw = md->len > 0 ? vcc_clamp(md->pos, 0, md->len) * bw / md->len : 0;
            unsigned track =
                lvu_host.light ? (lvu_host.tinted && lvu_pal.accent ? lvu_pal.surface2 : 0xD8D8DF) : lvu_ink(0x48484A);
            unsigned fill = lvu_accent(lvu_host.light ? 0x1C1C1E : 0xF2F2F2);
            lvu_put_fill(l, bx, by, bw, VCC_M_BAR_H, track, opa, 2);
            if (fw >= 4) lvu_put_fill(l, bx, by, fw, VCC_M_BAR_H, fill, opa, 2);
            if (md->el_txt && *md->el_txt)
                lvu_put_text(l, md->el_txt, bx, my + 99, 76, 16, 12, col2, LV_TEXT_ALIGN_LEFT, 1);
            if (md->rem_txt && *md->rem_txt)
                lvu_put_text(l, md->rem_txt, bx + bw - 76, my + 99, 76, 16, 12, col2, LV_TEXT_ALIGN_RIGHT, 1);
        }
    }

    /* 2. Four Glass Action Discs (2 x 2 left card, matching mod_pulldown.py) */
    {
        static const int dx[4] = {VCC_D_CX0, VCC_D_CX1, VCC_D_CX0, VCC_D_CX1};
        static const int dy[4] = {VCC_D_CY0, VCC_D_CY0, VCC_D_CY1, VCC_D_CY1};
        int i;
        lvu_put_glass(l, ox + VCC_D_X, sy + VCC_D_Y, VCC_D_W, VCC_D_H, VCC_CARD_R, glass_opa, 0, 0, 0, 0, 0);
        for (i = 0; i < 4; ++i) {
            int cx = ox + dx[i], cy = sy + dy[i];
            int pr = vcc.down && vcc.gest == VCC_G_UNDECIDED && vcc.hit_kind == VCC_HIT_DISC && vcc.hit_idx == i;
            vcc_draw_disc_btn(l, cx, cy, VCC_D_S, md->disc_icon[i], md->disc_on[i], !md->disc_en[i], pr, opa);
        }
    }

    /* 3. Right Stacked Frosted Status Pills (Equalizer / Sleep) */
    {
        int i;
        for (i = 0; i < 2; ++i) {
            int px = ox + VCC_P_X;
            int py = sy + (i == 0 ? VCC_P0_Y : VCC_P1_Y);
            int pr = vcc.down && vcc.gest == VCC_G_UNDECIDED && vcc.hit_kind == VCC_HIT_PILL && vcc.hit_idx == i;
            char ft[48], fs[48];
            unsigned col1 = lvu_pal.text | (unsigned)(255 - opa) << 24;
            unsigned col2 = lvu_pal.text2 | (unsigned)(255 - opa) << 24;
            lvu_put_glass(l, px, py, VCC_P_W, VCC_P_H, VCC_CARD_R, glass_opa, pr, 0, 0, 0, 0);
            vcc_draw_disc_btn(l, px + 33, py + VCC_P_H / 2, 44, md->pill_icon[i], md->pill_on[i], 0, 0, opa);
            lvu_fit(ft, sizeof ft, md->pill_title[i] ? md->pill_title[i] : "", 17, 70);
            lvu_fit(fs, sizeof fs, md->pill_sub[i] ? md->pill_sub[i] : "", 14, 70);
            lvu_put_text(l, ft, px + 62, py + 13, 70, 22, 17, col1, LV_TEXT_ALIGN_LEFT, 1);
            lvu_put_text(l, fs, px + 62, py + 37, 70, 18, 14, col2, LV_TEXT_ALIGN_LEFT, 1);
        }
    }
}

static void vcc_draw(lv_event_t *e) {
    lv_layer_t *l = lv_event_get_layer(e);
    int sy, opa, scrim_opa, blur_r;
    lv_area_t old_clip, sheet_clip;
    if (!vcc.m) return;

    /* Live page backdrop + progressive dimming scrim */
    opa = vcc_clamp(vcc.open_p * 255 / 1024, 0, 255);
    if (vcc.m->backdrop) {
        lv_image_dsc_t bg;
        if (vcc.m->blur_backdrop && opa >= 255) {
            lvu_image_dsc(&bg, LVU_W, LVU_H, vcc.m->blur_backdrop, 0);
            lvu_put_image(l, &bg, 0, 0, 256, 255);
        } else {
            lvu_image_dsc(&bg, LVU_W, LVU_H, vcc.m->backdrop, 0);
            lvu_put_image(l, &bg, 0, 0, 256, 255);
            if (vcc.m->blur_backdrop && opa > 0) {
                lvu_image_dsc(&bg, LVU_W, LVU_H, vcc.m->blur_backdrop, 0);
                lvu_put_image(l, &bg, 0, 0, 256, opa);
            }
        }
        scrim_opa = (lvu_host.light ? 64 : 112) * opa / 255;
        if (scrim_opa > 0) lvu_put_fill(l, 0, 0, LVU_W, LVU_H, 0x000000, scrim_opa, 0);
    } else {
        scrim_opa = (lvu_host.light ? 195 : 218) * opa / 255;
        lvu_put_fill(l, 0, 0, LVU_W, LVU_H, lvu_host.light ? 0xD8D8E0 : 0x050507, scrim_opa, 0);
    }

    sy = vcc_sheet_y();
    if (sy + VCC_SH <= 0 || opa <= 0) return;

    /* Floating Liquid Glass Control Center sheet (skip per-frame blur when backdrop is already pre-blurred) */
    blur_r = (!vcc.m->blur_backdrop && vcc.m->backdrop && opa > 32) ? LV_MAX(2, 12 * opa / 255) : 0;
    lvu_put_glass(l, VCC_SX, sy, VCC_SW, VCC_SH, VCC_SR, (lvu_host.light ? 218 : 184) * opa / 255, 0, blur_r, 18, 6,
                  (lvu_host.light ? 44 : 96) * opa / 255);

    /* Clip pages inside sheet width */
    old_clip = l->_clip_area;
    lv_area_set(&sheet_clip, VCC_SX + 2, sy + 2, VCC_SX + VCC_SW - 3, sy + VCC_SH - 3);
    if (vcc_area_intersect(&l->_clip_area, &old_clip, &sheet_clip)) {
        if (vcc.page_x < VCC_SW) vcc_draw_page1(l, VCC_SX - vcc.page_x, sy, opa);
        if (vcc.page_x > 0) vcc_draw_page2(l, VCC_SX + VCC_SW - vcc.page_x, sy, opa);

        /* Segmented page indicator / grabber bar (smooth length + opacity interpolation with page_x) */
        {
            static const int dim = 42, lit = 108;
            int t = vcc_clamp(vcc.page_x, 0, VCC_SW);
            int w0 = VCC_BAR_LONG - (VCC_BAR_LONG - VCC_BAR_SHORT) * t / VCC_SW;
            int w1 = VCC_BAR_W - VCC_BAR_GAP - w0;
            int bx = VCC_SX + (VCC_SW - VCC_BAR_W) / 2, by = sy + VCC_BAR_Y;
            int o0 = (lit - (lit - dim) * t / VCC_SW) * opa / 255;
            int o1 = (dim + (lit - dim) * t / VCC_SW) * opa / 255;
            lvu_put_fill(l, bx, by, w0, VCC_BAR_H, lvu_pal.text, o0, VCC_BAR_H / 2);
            lvu_put_fill(l, bx + w0 + VCC_BAR_GAP, by, w1, VCC_BAR_H, lvu_pal.text, o1, VCC_BAR_H / 2);
        }
        l->_clip_area = old_clip;
    }
}

/* ---------------------------------------------------------------------------
 * Hit testing & touch handling
 */
static int vcc_in_rect(int x, int y, int rx, int ry, int rw, int rh) {
    return x >= rx && x < rx + rw && y >= ry && y < ry + rh;
}

static int vcc_bright_from_x(int x) {
    int sx = VCC_SX + VCC_BL_SL_X + LVU_SL_HALF;
    int travel = VCC_BL_SL_W > LVU_SL_W ? VCC_BL_SL_W - LVU_SL_W : 1;
    return vcc_clamp((x - sx) * 100 / travel, 0, 100);
}

static void vcc_hit_test(int x, int y, int sy) {
    int rx = x - VCC_SX, ry = y - sy, i;
    vcc.hit_kind = VCC_HIT_NONE;
    vcc.hit_idx = -1;
    if (!vcc.m) return;

    if (ry >= VCC_BAR_Y - 12 && ry < VCC_SH && rx >= VCC_SW / 2 - 44 && rx <= VCC_SW / 2 + 44) {
        vcc.hit_kind = VCC_HIT_DOTS;
        return;
    }

    if (vcc.page == 0) {
        for (i = 0; i < vcc.m->ntiles && i < LVCC_MAX_TILES; ++i) {
            int cx = vcc_tile_cx(i), cy = vcc_tile_cy(i);
            if (LV_ABS(rx - cx) <= VCC_TILE_HIT && LV_ABS(ry - cy) <= VCC_TILE_HIT) {
                vcc.hit_kind = VCC_HIT_TILE;
                vcc.hit_idx = i;
                return;
            }
        }
    } else {
        const lvcc_media *md = &vcc.m->media;
        if (vcc_in_rect(rx, ry, VCC_M_X, VCC_M_Y, VCC_M_W, VCC_M_H)) {
            if (md->has_fav &&
                vcc_in_rect(rx, ry, VCC_M_FAV_X - 4, VCC_M_FAV_Y - 4, VCC_M_FAV_S + 8, VCC_M_FAV_S + 8)) {
                vcc.hit_kind = VCC_HIT_MEDIA_FAV;
                return;
            }
            if (md->has_skip && vcc_in_rect(rx, ry, VCC_M_PREV_X, VCC_M_TR_Y, VCC_M_TR_S, VCC_M_TR_S)) {
                vcc.hit_kind = VCC_HIT_MEDIA_PREV;
                return;
            }
            if (md->has_skip && vcc_in_rect(rx, ry, VCC_M_NEXT_X, VCC_M_TR_Y, VCC_M_TR_S, VCC_M_TR_S)) {
                vcc.hit_kind = VCC_HIT_MEDIA_NEXT;
                return;
            }
            {
                int pl_x = md->has_skip ? VCC_M_PLAY_X : VCC_M_PLAY_ONLY_X;
                if (vcc_in_rect(rx, ry, pl_x, VCC_M_TR_Y, VCC_M_TR_S, VCC_M_TR_S)) {
                    vcc.hit_kind = VCC_HIT_MEDIA_PLAY;
                    return;
                }
            }
            vcc.hit_kind = VCC_HIT_MEDIA_CARD;
            return;
        }
        if (vcc_in_rect(rx, ry, VCC_D_X, VCC_D_Y, VCC_D_W, VCC_D_H)) {
            static const int dx[4] = {VCC_D_CX0, VCC_D_CX1, VCC_D_CX0, VCC_D_CX1};
            static const int dy[4] = {VCC_D_CY0, VCC_D_CY0, VCC_D_CY1, VCC_D_CY1};
            for (i = 0; i < 4; ++i) {
                if (LV_ABS(rx - dx[i]) <= 30 && LV_ABS(ry - dy[i]) <= 30) {
                    vcc.hit_kind = VCC_HIT_DISC;
                    vcc.hit_idx = i;
                    return;
                }
            }
        }
        if (vcc_in_rect(rx, ry, VCC_P_X, VCC_P0_Y, VCC_P_W, VCC_P_H)) {
            vcc.hit_kind = VCC_HIT_PILL;
            vcc.hit_idx = 0;
            return;
        }
        if (vcc_in_rect(rx, ry, VCC_P_X, VCC_P1_Y, VCC_P_W, VCC_P_H)) {
            vcc.hit_kind = VCC_HIT_PILL;
            vcc.hit_idx = 1;
            return;
        }
    }
}

static void vcc_on_touch(lv_event_t *e) {
    lv_event_code_t c = lv_event_get_code(e);
    lv_point_t p;
    unsigned now;
    int sy;
    if (!vcc.m || vcc.closing || vcc.dismissed) return;
    lvu_point(&p);
    now = lvu_host.now_ms();
    sy = vcc_sheet_y();

    if (c == LV_EVENT_PRESSED) {
        vcc.down = 1;
        vcc.x0 = vcc.lx = p.x;
        vcc.y0 = vcc.ly = p.y;
        vcc.down_t = vcc.move_t = now;
        vcc.vx = vcc.vy = 0;
        vcc.hold_fired = 0;
        vcc.dismiss_dy = 0;
        vcc.hit_kind = VCC_HIT_NONE;
        vcc.hit_idx = -1;

        /* Tap outside sheet (below bottom edge) */
        if (p.y > sy + VCC_SH) {
            vcc.gest = VCC_G_OUTSIDE;
            return;
        }

        /* Brightness capsule captures drag immediately on Page 1 */
        if (vcc.page == 0 && !vcc.page_anim &&
            vcc_in_rect(p.x - VCC_SX, p.y - sy, VCC_BL_X, VCC_BL_Y, VCC_BL_W, VCC_BL_H)) {
            vcc.gest = VCC_G_BRIGHT;
            vcc.br_val = vcc_bright_from_x(p.x);
            lvu_ask(LVCC_BRIGHT_SLIDE, vcc.br_val);
            lv_obj_invalidate(vcc.root);
            return;
        }

        /* Catch an in-flight page swipe */
        if (vcc.page_anim) {
            vcc.page_anim = 0;
            vcc.gest = VCC_G_HPAGE;
            vcc.page_x0 = vcc.page_x;
            return;
        }

        vcc.gest = VCC_G_UNDECIDED;
        vcc.page_x0 = vcc.page_x;
        vcc_hit_test(p.x, p.y, sy);
        lv_obj_invalidate(vcc.root);
    } else if (c == LV_EVENT_PRESSING && vcc.down) {
        int dx = p.x - vcc.x0, dy = p.y - vcc.y0;
        unsigned dt = now - vcc.move_t;
        if (dt > 0) {
            vcc.vx = (vcc.vx + (p.x - vcc.lx) * 1000 / (int)dt) / 2;
            vcc.vy = (vcc.vy + (p.y - vcc.ly) * 1000 / (int)dt) / 2;
        }
        vcc.lx = p.x, vcc.ly = p.y, vcc.move_t = now;

        if (vcc.gest == VCC_G_BRIGHT) {
            int nv = vcc_bright_from_x(p.x);
            if (nv != vcc.br_val) {
                vcc.br_val = nv;
                lvu_ask(LVCC_BRIGHT_SLIDE, nv);
                lv_obj_invalidate(vcc.root);
            }
            return;
        }

        if (vcc.gest == VCC_G_UNDECIDED) {
            if (LV_ABS(dx) > VCC_DRAG_SLOP || LV_ABS(dy) > VCC_DRAG_SLOP) {
                /* Cancel any pending tile press/hold */
                vcc.hit_kind = VCC_HIT_NONE;
                if (LV_ABS(dx) > LV_ABS(dy)) {
                    vcc.gest = VCC_G_HPAGE;
                    vcc.page_x0 = vcc.page_x;
                } else if (dy < 0) {
                    vcc.gest = VCC_G_VDISMISS;
                }
            }
        }

        if (vcc.gest == VCC_G_HPAGE) {
            int nx = vcc.page_x0 - dx;
            if (nx < 0)
                nx /= 3;
            else if (nx > VCC_SW)
                nx = VCC_SW + (nx - VCC_SW) / 3;
            if (nx != vcc.page_x) {
                vcc.page_x = nx;
                lv_obj_invalidate(vcc.root);
            }
        } else if (vcc.gest == VCC_G_VDISMISS) {
            int ndy = -dy;
            if (ndy < 0) ndy = 0;
            if (ndy != vcc.dismiss_dy) {
                vcc.dismiss_dy = ndy;
                lv_obj_invalidate(vcc.root);
            }
        }
    } else if (c == LV_EVENT_RELEASED || c == LV_EVENT_PRESS_LOST) {
        int gest = vcc.gest;
        int hit = vcc.hit_kind, idx = vcc.hit_idx;
        int fired = vcc.hold_fired;
        vcc.down = 0;
        vcc.gest = VCC_G_NONE;
        vcc.hit_kind = VCC_HIT_NONE;

        if (c == LV_EVENT_PRESS_LOST) {
            if (gest == VCC_G_BRIGHT) lvu_ask(LVCC_BRIGHT_END, vcc.br_val);
            if (gest == VCC_G_HPAGE) vcc_start_page(vcc.page);
            if (gest == VCC_G_VDISMISS) vcc.dismiss_dy = 0;
            lv_obj_invalidate(vcc.root);
            return;
        }

        if (gest == VCC_G_OUTSIDE) {
            if (p.y > sy + VCC_SH) vcc_start_open(0, VCC_CLOSE_MS);
            return;
        }
        if (gest == VCC_G_BRIGHT) {
            lvu_ask(LVCC_BRIGHT_END, vcc.br_val);
            lv_obj_invalidate(vcc.root);
            return;
        }
        if (gest == VCC_G_HPAGE) {
            int stale = now - vcc.move_t > 100;
            int target = !stale && vcc.vx < -300 ? 1 : !stale && vcc.vx > 300 ? 0 : (vcc.page_x > VCC_SW / 2);
            vcc_start_page(target);
            return;
        }
        if (gest == VCC_G_VDISMISS) {
            int stale = now - vcc.move_t > 100;
            int cur_y = VCC_SY - vcc.dismiss_dy;
            int cur_p = vcc_clamp(1024 - (VCC_SY - cur_y) * 1024 / (VCC_SH + 24), 0, 1024);
            vcc.dismiss_dy = 0;
            vcc.open_p = cur_p;
            if (vcc.y0 - p.y > VCC_DISMISS_PX || (!stale && vcc.vy < -350))
                vcc_start_open(0, VCC_CLOSE_MS);
            else
                vcc_start_open(1024, 150);
            return;
        }

        /* Tap action (unless a 500 ms long-press already fired) */
        lv_obj_invalidate(vcc.root);
        if (fired) return;

        if (hit == VCC_HIT_DOTS) {
            vcc_start_page(!vcc.page);
        } else if (hit == VCC_HIT_TILE && idx >= 0 && idx < vcc.m->ntiles) {
            const lvcc_tile *t = &vcc.m->tiles[idx];
            if (!t->off && !vcc.m->blocked) lvu_ask(LVCC_TILE_TAP, t->id);
        } else if (hit == VCC_HIT_MEDIA_CARD) {
            if (!vcc.m->blocked) lvu_ask(LVCC_MEDIA_OPEN, 0);
        } else if (hit == VCC_HIT_MEDIA_PLAY) {
            if (vcc.m->media.src != LVCC_SRC_NONE) lvu_ask(LVCC_MEDIA_PLAY, 0);
        } else if (hit == VCC_HIT_MEDIA_PREV) {
            if (vcc.m->media.src != LVCC_SRC_NONE && vcc.m->media.has_skip) lvu_ask(LVCC_MEDIA_PREV, 0);
        } else if (hit == VCC_HIT_MEDIA_NEXT) {
            if (vcc.m->media.src != LVCC_SRC_NONE && vcc.m->media.has_skip) lvu_ask(LVCC_MEDIA_NEXT, 0);
        } else if (hit == VCC_HIT_MEDIA_FAV) {
            if (vcc.m->media.has_fav) lvu_ask(LVCC_MEDIA_FAV, 0);
        } else if (hit == VCC_HIT_DISC && idx >= 0 && idx < 4) {
            if (vcc.m->media.disc_en[idx] && !vcc.m->blocked) lvu_ask(LVCC_DISC, idx);
        } else if (hit == VCC_HIT_PILL && (idx == 0 || idx == 1)) {
            if (!vcc.m->blocked) lvu_ask(LVCC_PILL, idx);
        }
    }
}

/* ---------------------------------------------------------------------------
 * View lifecycle
 */
static void vcc_build(void) {
    lv_obj_t *scr = lv_screen_active();
    lv_obj_set_style_bg_opa(scr, LV_OPA_TRANSP, 0);
    vcc.root = lvu_box(scr, 0, 0, LVU_W, LVU_H);
    lv_obj_set_clickable(vcc.root, true);
    lv_obj_add_event_cb(vcc.root, vcc_draw, LV_EVENT_DRAW_MAIN, NULL);
    lv_obj_add_event_cb(vcc.root, vcc_on_touch, LV_EVENT_ALL, NULL);

    vcc.page = vcc.m && vcc.m->start_page ? 1 : 0;
    vcc.page_x = vcc.page ? VCC_SW : 0;
    vcc.page_anim = 0;
    vcc.theme_p = vcc.theme_to = lvu_host.light ? 0 : 1024;
    vcc.theme_anim = 0;
    vcc.open_p = 0;
    vcc.closing = 0;
    vcc.dismissed = 0;
    vcc.down = 0;
    vcc.gest = VCC_G_NONE;
    vcc.hit_kind = VCC_HIT_NONE;
    vcc.rev = vcc.m ? vcc.m->rev : 0;
    vcc_start_open(1024, VCC_OPEN_MS);
}

static void vcc_step(void) {
    unsigned now = lvu_host.now_ms();
    int dirty = 0;

    if (vcc.m && vcc.m->rev != vcc.rev) {
        vcc.rev = vcc.m->rev;
        dirty = 1;
    }

    if (vcc.open_anim) {
        unsigned el = now - vcc.open_t0;
        int e = vcc_ease_out3(el, vcc.open_dur);
        vcc.open_p = vcc.open_from + (vcc.open_to - vcc.open_from) * e / 1024;
        if (el >= vcc.open_dur) {
            vcc.open_p = vcc.open_to;
            vcc.open_anim = 0;
            if (vcc.closing && !vcc.dismissed) {
                vcc.dismissed = 1;
                lvu_ask(LVCC_DISMISS, 0);
            }
        }
        dirty = 1;
    }

    if (vcc.page_anim) {
        unsigned el = now - vcc.page_t0;
        int e = vcc_ease_out3(el, vcc.page_dur);
        vcc.page_x = vcc.page_from + (vcc.page_to - vcc.page_from) * e / 1024;
        if (el >= vcc.page_dur) {
            vcc.page_x = vcc.page_to;
            vcc.page_anim = 0;
        }
        dirty = 1;
    }

    {
        int want = lvu_host.light ? 0 : 1024;
        if (want != vcc.theme_to) {
            vcc.theme_from = vcc.theme_p;
            vcc.theme_to = want;
            vcc.theme_t0 = now;
            vcc.theme_anim = 1;
            dirty = 1;
        }
    }

    if (vcc.theme_anim) {
        unsigned el = now - vcc.theme_t0;
        int e = vcc_ease_out3(el, VCC_THEME_MS);
        vcc.theme_p = vcc.theme_from + (vcc.theme_to - vcc.theme_from) * e / 1024;
        if (el >= VCC_THEME_MS) {
            vcc.theme_p = vcc.theme_to;
            vcc.theme_anim = 0;
        }
        dirty = 1;
    }

    /* 500 ms long-press detection for Wi-Fi / Bluetooth tiles */
    if (vcc.down && vcc.gest == VCC_G_UNDECIDED && !vcc.hold_fired && vcc.hit_kind == VCC_HIT_TILE && vcc.m &&
        vcc.hit_idx >= 0 && vcc.hit_idx < vcc.m->ntiles) {
        const lvcc_tile *t = &vcc.m->tiles[vcc.hit_idx];
        if (t->hold && !t->off && !vcc.m->blocked && now - vcc.down_t >= VCC_HOLD_MS) {
            vcc.hold_fired = 1;
            vcc.hit_kind = VCC_HIT_NONE;
            lvu_ask(LVCC_TILE_HOLD, t->id);
            dirty = 1;
        }
    }

    if (dirty && vcc.root) lv_obj_invalidate(vcc.root);
}

static int vcc_moving(void) { return vcc.open_anim || vcc.page_anim || vcc.theme_anim; }

const lvu_view lvcc_view = {
    .build = vcc_build,
    .step = vcc_step,
    .moving = vcc_moving,
};

void lvcc_give(const lvcc_model *m) {
    lv_memzero(&vcc, sizeof vcc);
    vcc.m = m;
}

void lvcc_redraw(void) {
    if (!lvu_indev || lvu_host.view != &lvcc_view) return;
    if (vcc.root) lv_obj_invalidate(vcc.root);
}

void lvcc_request_dismiss(void) {
    if (!vcc.closing && !vcc.dismissed) vcc_start_open(0, VCC_CLOSE_MS);
}

int lvcc_scrim_opa(void) {
    int opa;
    if (!vcc.m) return 0;
    opa = vcc_clamp(vcc.open_p * 255 / 1024, 0, 255);
    return (lvu_host.light ? 64 : 112) * opa / 255;
}
