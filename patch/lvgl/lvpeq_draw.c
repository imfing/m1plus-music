/* The Equalizer's own cards on the LVGL card view (docs/modules/peq.md, docs/modules/lvgl.md):
 *   - LVC_CUST_PEQGRAPH: the frequency response (20 Hz..20 kHz log grid, translucent fill, anti-aliased polyline), with the preset
 *     alone in grey under it and a mark on one band; the small one has no labels.
 *   - LVC_CUST_FADERS: up to ten vertical faders, one per band (+-12 dB, a drag anywhere in a column).
 *
 * Copyright (c) 2026 Xin. MIT licence (see LICENSE). Uses LVGL (https://github.com/lvgl/lvgl, MIT, Copyright (c) LVGL Kft).
 */
#include "lvcore.h"

#define VPEQ_MINUS "\xe2\x88\x92" /* U+2212 */
#define VPEQ_W 0.032f /* critically damped preset-transition spring, per ms (~180 ms settle) */

static struct {
    int drag_col;
    int drag_gain;
    int gr_ready, gr_anim, gr_n;
    float gr_db[LVC_PEQ_GRAPH_MAX], gr_to[LVC_PEQ_GRAPH_MAX], gr_v[LVC_PEQ_GRAPH_MAX];
    int tb_ready, tb_anim; /* tb_ready: how many faders tb_* holds */
    float tb_g[LVC_FADERS], tb_to[LVC_FADERS], tb_v[LVC_FADERS];
} vpeq_s = {.drag_col = -1};

static int vpeq_clamp(int v, int lo, int hi) { return v < lo ? lo : v > hi ? hi : v; }

static unsigned vpeq_curve_col(void) { return lvu_accent(lvu_host.light ? 0x1C1C1E : 0xF2F2F7); }

static unsigned vpeq_card_bg(void) { return lvu_host.light ? lvu_pal.bg : lvu_pal.surface; }

static unsigned vpeq_grid_col(void) { return lvu_host.light ? 0xE5E5EA : 0x2F2F33; }

static unsigned vpeq_zero_col(void) { return lvu_host.light ? 0xC7C7CC : 0x48484C; }

/* ---------------------------------------------------------------------------
 * LVC_CUST_PEQGRAPH
 */
static int vpeq_db_y(float db, int range, int py0, int ph) {
    float half = (float)ph * 0.5f;
    float y0 = (float)py0 + half;
    float y = y0 - db * half / (float)range;
    int yi = (int)(y + 0.5f);
    return vpeq_clamp(yi, py0 + 1, py0 + ph - 2);
}

static void vpeq_polyline(lv_layer_t *l, const float *db, int n, int range, int px0, int py0, int pw, int ph,
                          unsigned colour, int width) {
    lv_draw_line_dsc_t ld;
    int i, px = px0, py = vpeq_db_y(db[0], range, py0, ph);
    lv_draw_line_dsc_init(&ld);
    ld.color = lvu_rgb(colour);
    ld.width = width;
    ld.opa = 255;
    ld.round_start = 1;
    ld.round_end = 1;
    for (i = 1; i < n; ++i) {
        int nx = px0 + i * (pw - 1) / (n - 1);
        int ny = vpeq_db_y(db[i], range, py0, ph);
        ld.p1.x = px, ld.p1.y = py;
        ld.p2.x = nx, ld.p2.y = ny;
        lv_draw_line(l, &ld);
        px = nx, py = ny;
    }
}

static void vpeq_graph_draw(lv_layer_t *l, int x, int y, int w, int h, const lvc_item *it) {
    static const int gfrac[3] = {233, 566, 900}; /* log10(f/20)/3 for 100 Hz, 1 kHz, 10 kHz */
    static const char *const flab[3] = {"100", "1k", "10k"};
    const lvc_peqgraph_data *d = (const lvc_peqgraph_data *)it->extra;
    int mini = d && d->mini;
    int px0 = x + (mini ? 16 : 36), py0 = y + (mini ? 8 : 12), pw = w - (mini ? 32 : 48), ph = h - (mini ? 18 : 32);
    int y_zero, range, n, k;
    unsigned grid = vpeq_grid_col(), zero = vpeq_zero_col(), curve = vpeq_curve_col();
    char buf[12];
    if (!d || pw < 40 || ph < 32) return;
    if (d->dim) curve = lvu_pal.text3;
    range = d->range == 18 ? 18 : d->range == 24 ? 24 : 12;
    y_zero = py0 + ph / 2;

    /* Horizontal dB gridlines (+range, 0, -range) */
    lvu_put_fill(l, px0, py0, pw, 1, grid, 255, 0);
    lvu_put_fill(l, px0, y_zero, pw, 1, zero, 255, 0);
    lvu_put_fill(l, px0, py0 + ph - 1, pw, 1, grid, 255, 0);

    /* Vertical decade gridlines (100 Hz, 1 kHz, 10 kHz) and labels */
    for (k = 0; k < 3; ++k) {
        int gx = px0 + (pw - 1) * gfrac[k] / 1000;
        lvu_put_fill(l, gx, py0, 1, ph, grid, 255, 0);
        if (!mini) lvu_put_text(l, flab[k], gx - 16, py0 + ph + 2, 32, 16, 11, lvu_pal.text3, LV_TEXT_ALIGN_CENTER, 1);
    }

    /* Left dB scale labels */
    if (!mini) {
        lv_snprintf(buf, sizeof buf, "+%d", range);
        lvu_put_text(l, buf, x + 2, py0 - 6, 30, 14, 11, lvu_pal.text3, LV_TEXT_ALIGN_RIGHT, 1);
        lvu_put_text(l, "0", x + 2, y_zero - 7, 30, 14, 11, lvu_pal.text2, LV_TEXT_ALIGN_RIGHT, 1);
        lv_snprintf(buf, sizeof buf, VPEQ_MINUS "%d", range);
        lvu_put_text(l, buf, x + 2, py0 + ph - 8, 30, 14, 11, lvu_pal.text3, LV_TEXT_ALIGN_RIGHT, 1);
    }

    n = d->n;
    if (n > LVC_PEQ_GRAPH_MAX) n = LVC_PEQ_GRAPH_MAX;
    if (n >= 2) {
        int i, changed = 0, fill_opa = lvu_host.light ? 36 : 44;
        if (!vpeq_s.gr_ready || vpeq_s.gr_n != n) {
            for (i = 0; i < n; ++i) vpeq_s.gr_db[i] = vpeq_s.gr_to[i] = d->db[i], vpeq_s.gr_v[i] = 0.0f;
            vpeq_s.gr_n = n, vpeq_s.gr_ready = 1, vpeq_s.gr_anim = 0;
        } else {
            for (i = 0; i < n; ++i)
                if (LV_ABS(d->db[i] - vpeq_s.gr_to[i]) > 0.01f) {
                    changed = 1;
                    break;
                }
            if (changed) {
                int live = vpeq_s.drag_col >= 0 || lvc_custom_busy();
                for (i = 0; i < n; ++i) {
                    vpeq_s.gr_to[i] = d->db[i];
                    if (live) vpeq_s.gr_db[i] = d->db[i], vpeq_s.gr_v[i] = 0.0f;
                }
                vpeq_s.gr_anim = !live;
            }
        }

        /* Translucent fill between curve and 0 dB centerline */
        {
            int px = px0, py = vpeq_db_y(vpeq_s.gr_db[0], range, py0, ph);
            for (i = 1; i < n; ++i) {
                int nx = px0 + i * (pw - 1) / (n - 1);
                int ny = vpeq_db_y(vpeq_s.gr_db[i], range, py0, ph);
                int sw = nx - px;
                int ym = (py + ny) / 2;
                int top = ym < y_zero ? ym : y_zero;
                int bot = ym > y_zero ? ym : y_zero;
                if (sw < 1) sw = 1;
                if (bot > top) lvu_put_fill(l, px, top, sw, bot - top, curve, fill_opa, 0);
                px = nx, py = ny;
            }
        }

        if (d->base) vpeq_polyline(l, d->base, n, range, px0, py0, pw, ph, d->dim ? lvu_pal.text3 : lvu_pal.text2, 1);
        vpeq_polyline(l, vpeq_s.gr_db, n, range, px0, py0, pw, ph, curve, 2);

        /* Optional active band vertical highlight and curve marker */
        if (d->band_x >= 0) {
            int f256 = vpeq_clamp(d->band_x, 0, 256);
            int bx = px0 + (f256 * (pw - 1) + 128) / 256;
            int idx = (f256 * (n - 1) + 128) / 256;
            int by = vpeq_db_y(vpeq_s.gr_db[vpeq_clamp(idx, 0, n - 1)], range, py0, ph);
            lvu_put_fill(l, bx, py0, 1, ph, curve, 130, 0);
            lvu_put_fill(l, bx - 6, by - 6, 12, 12, curve, 255, 6);
            lvu_put_fill(l, bx - 3, by - 3, 6, 6, vpeq_card_bg(), 255, 3);
        }
    }
}

/* ---------------------------------------------------------------------------
 * LVC_CUST_FADERS
 */
#define VPEQ_FULL 120 /* tenths of a dB at the end of a track */
#define VPEQ_COL_MAX 44 /* few bands stand together in the middle */
#define VPEQ_COL_PAD 10 /* how far beside them a finger still has the first or last */

static void vpeq_tb_geom(int w, int h, int n, int *x0, int *col_w, int *ty0, int *span) {
    *col_w = vpeq_clamp((w - 16) / n, 16, VPEQ_COL_MAX);
    *x0 = (w - n * *col_w) / 2;
    *ty0 = 48;
    *span = h - 78; /* leaves 48 px top (region + gain row) and 30 px bottom (freq labels) */
    if (*span < 48) *span = 48;
}

static void vpeq_tb_gain_str(char *buf, unsigned size, int g) {
    int a = g < 0 ? -g : g;
    const char *sign = g > 0 ? "+" : g < 0 ? VPEQ_MINUS : "";
    if (a % 10)
        lv_snprintf(buf, size, "%s%d.%d", sign, a / 10, a % 10);
    else
        lv_snprintf(buf, size, "%s%d", sign, a / 10);
}

static int vpeq_tb_y(float g, int tmid, int span) {
    float d = g * (float)(span / 2) / (float)VPEQ_FULL;
    return tmid - (int)(d + (d >= 0.0f ? 0.5f : -0.5f));
}

static void vpeq_faders_draw(lv_layer_t *l, int x, int y, int w, int h, const lvc_item *it) {
    const lvc_faders_data *d = (const lvc_faders_data *)it->extra;
    int x0_r, col_w, ty0_r, span, ty0, tmid, c;
    unsigned track = lvu_host.light ? 0xD8D8DE : 0x3A3A3C;
    unsigned fill = vpeq_curve_col();
    unsigned zero = vpeq_zero_col();
    if (!d || d->n < 1 || d->n > LVC_FADERS) return;
    vpeq_tb_geom(w, h, d->n, &x0_r, &col_w, &ty0_r, &span);
    ty0 = y + ty0_r;
    tmid = ty0 + span / 2;

    /* Optional live region / readout header */
    if (d->region && *d->region) {
        unsigned rcol = d->active >= 0 ? fill : lvu_pal.text2;
        lvu_put_text(l, d->region, x + 8, y + 7, w - 16, 16, 12, rcol, LV_TEXT_ALIGN_CENTER, 1);
    }

    /* Subtle 0 dB centerline across the faders */
    lvu_put_fill(l, x + 10, tmid, w - 20, 1, zero, 180, 0);

    if (vpeq_s.tb_ready != d->n) {
        for (c = 0; c < d->n; ++c)
            vpeq_s.tb_g[c] = vpeq_s.tb_to[c] = (float)vpeq_clamp(d->gain[c], -VPEQ_FULL, VPEQ_FULL),
            vpeq_s.tb_v[c] = 0.0f;
        vpeq_s.tb_ready = d->n, vpeq_s.tb_anim = 0;
    } else {
        for (c = 0; c < d->n; ++c) {
            float tg = (float)vpeq_clamp(d->gain[c], -VPEQ_FULL, VPEQ_FULL);
            if (tg != vpeq_s.tb_to[c]) {
                vpeq_s.tb_to[c] = tg;
                if (vpeq_s.drag_col == c)
                    vpeq_s.tb_g[c] = tg, vpeq_s.tb_v[c] = 0.0f;
                else
                    vpeq_s.tb_anim = 1;
            }
        }
    }

    for (c = 0; c < d->n; ++c) {
        int cx = x + x0_r + c * col_w + col_w / 2;
        int g = d->gain[c], ky = vpeq_tb_y(vpeq_s.tb_g[c], tmid, span);
        int act = (d->active == c);
        char vbuf[10];

        /* Per-band gain value above track */
        vpeq_tb_gain_str(vbuf, sizeof vbuf, g);
        if (act) {
            unsigned fg = lvu_on_rgb(fill);
            lvu_put_fill(l, cx - 16, y + 25, 32, 16, fill, 255, 8);
            lvu_put_text(l, vbuf, cx - 16, y + 25, 32, 16, 11, fg, LV_TEXT_ALIGN_CENTER, 1);
        } else {
            lvu_put_text(l, vbuf, cx - 15, y + 25, 30, 16, 10, g ? lvu_pal.text2 : lvu_pal.text3, LV_TEXT_ALIGN_CENTER,
                         1);
        }

        /* Vertical track capsule */
        lvu_put_fill(l, cx - 2, ty0, 4, span, track, 255, 2);

        /* Accent fill from 0 dB centerline to thumb */
        if (ky < tmid)
            lvu_put_fill(l, cx - 2, ky, 4, tmid - ky, fill, 255, 2);
        else if (ky > tmid)
            lvu_put_fill(l, cx - 2, tmid, 4, ky - tmid, fill, 255, 2);

        /* Horizontal small capsule thumb (24x13 resting, 26x15 active, soft shadow, center grip line, accent-tinted when accent active) */
        {
            int kw = act ? 26 : 24, kh = act ? 15 : 13;
            int min_y = ty0 + kh / 2, max_y = ty0 + span - kh / 2;
            int cy = vpeq_clamp(ky, min_y, max_y);
            int colored = lvu_host.accent != 0;
            unsigned body = colored ? fill : 0xFFFFFF;
            unsigned grip = colored ? lvu_on_rgb(fill) : (lvu_host.light ? 0x9A9AA0 : 0x8E8E93);
            lv_draw_rect_dsc_t td;
            lv_area_t ta;
            lv_draw_rect_dsc_init(&td);
            td.bg_color = lvu_rgb(body);
            td.bg_opa = 255;
            td.radius = kh / 2;
            td.shadow_width = 5;
            td.shadow_offset_y = 1;
            td.shadow_color = lvu_rgb(0x000000);
            td.shadow_opa = lvu_host.light ? 44 : 96;
            if (!colored && lvu_host.light) {
                td.border_width = 1;
                td.border_color = lvu_rgb(0xD0D0D6);
                td.border_opa = 255;
            }
            lv_area_set(&ta, cx - kw / 2, cy - kh / 2, cx - kw / 2 + kw - 1, cy - kh / 2 + kh - 1);
            lv_draw_rect(l, &td, &ta);
            lvu_put_fill(l, cx - (kw - 10) / 2, cy, kw - 10, 1, grip, colored ? 190 : 210, 0);
        }

        /* Frequency label underneath */
        lvu_put_text(l, d->freq[c], cx - (col_w / 2 + 2), y + h - 22, col_w + 4, 16, 11,
                     act ? lvu_pal.text : lvu_pal.text3, LV_TEXT_ALIGN_CENTER, 1);
    }
}

static int vpeq_tb_gain_at(int ry, int ty0_r, int span) {
    int mid = ty0_r + span / 2;
    int dy = mid - ry;
    int half = span / 2;
    int g = (dy * 24 + (dy >= 0 ? half / 2 : -half / 2)) / half;
    return vpeq_clamp(g, -24, 24);
}

static int vpeq_faders_touch(int kind, int rx, int ry, int w, int h, const lvc_item *it, int *out_sub) {
    const lvc_faders_data *d = (const lvc_faders_data *)it->extra;
    int x0_r, col_w, ty0_r, span, b, g;
    if (!d || d->n < 1 || d->n > LVC_FADERS) return 0;
    vpeq_tb_geom(w, h, d->n, &x0_r, &col_w, &ty0_r, &span);
    if (kind == LVU_DOWN) {
        if (rx < x0_r - VPEQ_COL_PAD || rx >= x0_r + d->n * col_w + VPEQ_COL_PAD || ry < 20 || ry >= h) return 0;
        b = vpeq_clamp((rx - x0_r) / col_w, 0, d->n - 1);
        g = vpeq_tb_gain_at(ry, ty0_r, span);
        vpeq_s.drag_col = b;
        vpeq_s.drag_gain = g;
        *out_sub = ((b & 0xF) << 8) | ((g + 24) & 0xFF);
        return 2;
    }
    if (vpeq_s.drag_col < 0) return 0;
    b = vpeq_s.drag_col;
    g = vpeq_tb_gain_at(ry, ty0_r, span);
    if (kind == LVU_MOVE) {
        if (g == vpeq_s.drag_gain) return 1;
        vpeq_s.drag_gain = g;
        *out_sub = ((b & 0xF) << 8) | ((g + 24) & 0xFF);
        return 2;
    }
    vpeq_s.drag_col = -1;
    vpeq_s.drag_gain = g;
    *out_sub = ((b & 0xF) << 8) | ((g + 24) & 0xFF);
    return 2;
}

void lvc_peq_reset(void) {
    vpeq_s.gr_ready = vpeq_s.gr_anim = vpeq_s.gr_n = 0;
    vpeq_s.tb_ready = vpeq_s.tb_anim = 0;
    vpeq_s.drag_col = -1;
}

int lvc_peq_moving(void) { return vpeq_s.gr_anim || vpeq_s.tb_anim; }

int lvc_peq_step(unsigned dt) {
    int dirty = 0, i;
    unsigned ms;
    if (!lvc_custom_busy()) vpeq_s.drag_col = -1; /* (lvc_reload ends a drag without its release) */
    if (vpeq_s.gr_anim) {
        int going = 0;
        for (i = 0; i < vpeq_s.gr_n; ++i) {
            float d = vpeq_s.gr_db[i] - vpeq_s.gr_to[i];
            if (d == 0.0f && vpeq_s.gr_v[i] == 0.0f) continue;
            for (ms = dt; ms; --ms) {
                d = vpeq_s.gr_db[i] - vpeq_s.gr_to[i];
                vpeq_s.gr_v[i] -= VPEQ_W * VPEQ_W * d + 2.0f * VPEQ_W * vpeq_s.gr_v[i];
                vpeq_s.gr_db[i] += vpeq_s.gr_v[i];
            }
            if (LV_ABS(vpeq_s.gr_db[i] - vpeq_s.gr_to[i]) < 0.03f && LV_ABS(vpeq_s.gr_v[i]) < 0.002f)
                vpeq_s.gr_db[i] = vpeq_s.gr_to[i], vpeq_s.gr_v[i] = 0.0f;
            else
                going = 1;
        }
        vpeq_s.gr_anim = going, dirty = 1;
    }
    if (vpeq_s.tb_anim) {
        int going = 0;
        for (i = 0; i < vpeq_s.tb_ready; ++i) {
            float d = vpeq_s.tb_g[i] - vpeq_s.tb_to[i];
            if (d == 0.0f && vpeq_s.tb_v[i] == 0.0f) continue;
            for (ms = dt; ms; --ms) {
                d = vpeq_s.tb_g[i] - vpeq_s.tb_to[i];
                vpeq_s.tb_v[i] -= VPEQ_W * VPEQ_W * d + 2.0f * VPEQ_W * vpeq_s.tb_v[i];
                vpeq_s.tb_g[i] += vpeq_s.tb_v[i];
            }
            if (LV_ABS(vpeq_s.tb_g[i] - vpeq_s.tb_to[i]) < 0.2f && LV_ABS(vpeq_s.tb_v[i]) < 0.015f)
                vpeq_s.tb_g[i] = vpeq_s.tb_to[i], vpeq_s.tb_v[i] = 0.0f;
            else
                going = 1;
        }
        vpeq_s.tb_anim = going, dirty = 1;
    }
    return dirty;
}

void lvc_peq_init(void) {
    lvc_register_custom(LVC_CUST_PEQGRAPH, vpeq_graph_draw, NULL);
    lvc_register_custom(LVC_CUST_FADERS, vpeq_faders_draw, vpeq_faders_touch);
}

/* ---------------------------------------------------------------------------
 * Liquid Glass numeric keypad bottom sheet for Band Frequency / Gain / Q
 */
#define NP_X 8
#define NP_W (LVU_W - 2 * NP_X) /* 304 */
#define NP_H 338
#define NP_GAP 8
#define NP_R LVU_R_SHEET
#define NP_Y (LVU_H - NP_GAP - NP_H) /* 104 */
#define NP_MAX 7
#define NP_IN_MS 200
#define NP_OUT_MS 140
#define NP_KX0 13
#define NP_KY0 128
#define NP_KW 65
#define NP_KH 46
#define NP_KGAP 6
#define NP_KPX (NP_KW + NP_KGAP) /* 71 */
#define NP_KPY (NP_KH + NP_KGAP) /* 52 */
#define NP_SHADE (lvu_host.light ? 0x3C : 0x68)
#define NP_SLACK 8
#define NP_FLICK 0.3f

enum { NP_K_DOT = 10, NP_K_DEL = 11, NP_K_SIGN = 12, NP_K_UNIT = 13, NP_K_DONE = 14, NP_K_CANCEL = 15 };

static struct {
    lv_obj_t *scr, *scrim, *sheet;
    int up, tag, neg, khz, len, hit, drag, y0, scrim_opa;
    unsigned flags;
    char text[16];
    char title[48], range[64], unit[12], cancel_word[32], done_word[32];
} vnp;

static void vnp_set_scrim(void *o, int32_t v) {
    vnp.scrim_opa = v;
    lv_obj_invalidate(o);
}
static void vnp_set_sheet(void *o, int32_t v) { lv_obj_set_y(o, v); }

static void vnp_anim(void *o, lv_anim_exec_xcb_t set, int from, int to, int ms, lv_anim_completed_cb_t done) {
    lv_anim_t a;
    lv_anim_init(&a);
    lv_anim_set_var(&a, o);
    lv_anim_set_exec_cb(&a, set);
    lv_anim_set_values(&a, from, to);
    lv_anim_set_duration(&a, (uint32_t)ms);
    lv_anim_set_path_cb(&a, lv_anim_path_ease_out);
    lv_anim_set_completed_cb(&a, done);
    lv_anim_start(&a);
}

static void vnp_gone(lv_anim_t *a) {
    (void)a;
    if (vnp.scrim) lv_obj_set_hidden(vnp.scrim, 1);
    if (vnp.sheet) lv_obj_set_hidden(vnp.sheet, 1);
    vnp.scrim_opa = 0;
    lvu_freeze_drop(&vnp);
}

static void vnp_takes(int on) {
    if (vnp.scrim) lv_obj_set_clickable(vnp.scrim, on);
    if (vnp.sheet) lv_obj_set_clickable(vnp.sheet, on);
}

static int vnp_hit(int rx, int ry) {
    if (rx < 0 || rx >= NP_W || ry < 0 || ry >= NP_H) return -1;
    if (ry >= 10 && ry < 52) {
        if (rx < 96) return NP_K_CANCEL;
        if (rx >= NP_W - 96) return NP_K_DONE;
        return -1;
    }
    if (ry >= NP_KY0 && ry < NP_KY0 + 4 * NP_KPY && rx >= NP_KX0 && rx < NP_KX0 + 4 * NP_KPX) {
        int r = (ry - NP_KY0) / NP_KPY;
        int c = (rx - NP_KX0) / NP_KPX;
        if (r < 0 || r > 3 || c < 0 || c > 3) return -1;
        if (r == 0) return c < 3 ? (1 + c) : NP_K_DEL;
        if (r == 1) return c < 3 ? (4 + c) : ((vnp.flags & LVC_NP_SIGN) ? NP_K_SIGN : -1);
        if (r == 2) return c < 3 ? (7 + c) : ((vnp.flags & LVC_NP_KHZ) ? NP_K_UNIT : -1);
        if (c < 2) return 0;
        return c == 2 ? NP_K_DOT : NP_K_DONE;
    }
    return -1;
}

static void vnp_cancel(void) {
    int tag = vnp.tag;
    lvc_numpad_close();
    lvu_ask(LVC_NUMPAD_CANCEL, tag);
}

static void vnp_done(void) {
    int tag = vnp.tag;
    if (vnp.len && vnp.text[vnp.len - 1] == '.') vnp.text[--vnp.len] = 0;
    lvc_numpad_close();
    lvu_ask(LVC_NUMPAD_DONE, tag);
}

static void vnp_key(int k) {
    if (k == NP_K_CANCEL) {
        vnp_cancel();
        return;
    }
    if (k == NP_K_DONE) {
        vnp_done();
        return;
    }
    if (k == NP_K_DEL) {
        if (vnp.len > 0)
            vnp.text[--vnp.len] = 0;
        else
            vnp.neg = 0;
        return;
    }
    if (k == NP_K_SIGN) {
        if (vnp.flags & LVC_NP_SIGN) vnp.neg = !vnp.neg;
        return;
    }
    if (k == NP_K_UNIT) {
        if (vnp.flags & LVC_NP_KHZ) vnp.khz = !vnp.khz;
        return;
    }
    if (k == NP_K_DOT) {
        int i;
        for (i = 0; i < vnp.len; ++i)
            if (vnp.text[i] == '.') return;
        if (vnp.len + 2 > NP_MAX) return;
        if (!vnp.len) vnp.text[vnp.len++] = '0';
        vnp.text[vnp.len++] = '.';
        vnp.text[vnp.len] = 0;
        return;
    }
    if (k >= 0 && k <= 9) {
        if (vnp.len == 1 && vnp.text[0] == '0') vnp.len = 0;
        if (vnp.len >= NP_MAX) return;
        vnp.text[vnp.len++] = (char)('0' + k);
        vnp.text[vnp.len] = 0;
    }
}

static void vnp_draw_key(lv_layer_t *l, int x, int y, int w, int h, unsigned bg, unsigned fg, const char *txt,
                         unsigned px) {
    lvu_put_fill(l, x, y, w, h, bg, 255, 8);
    if (txt && *txt) lvu_put_text(l, txt, x + 2, y, w - 4, h, px, fg, LV_TEXT_ALIGN_CENTER, 1);
}

static void vnp_draw(lv_layer_t *l, lv_obj_t *o) {
    lv_area_t a;
    int x, y, r, c, light = lvu_host.light;
    unsigned kbg = light ? 0xFFFFFF : 0x4A4A4E, kdown = light ? 0xC7C7CC : 0x6E6E73;
    unsigned fbg = light ? 0xD1D3D9 : 0x2E2E32, fdown = light ? 0xAEB3BE : 0x4A4A4E;
    unsigned ink = light ? 0x000000 : 0xFFFFFF, dim = light ? 0x9A9AA0 : 0x5A5A5E;
    unsigned done_bg = lvu_accent(light ? 0x1C1C1E : 0xE5E5EA);
    unsigned done_fg = lvu_on_rgb(done_bg);
    const char *unit;
    int uw, ux, cx;
    char vbuf[24];
    lv_obj_get_coords(o, &a);
    x = a.x1, y = a.y1;

    /* Liquid Glass bottom sheet matching lvmenu.c & Now Playing's 36 x 5 grabber */
    lvu_put_glass(l, x, y, NP_W, NP_H, NP_R, light ? 232 : 196, 0, 12, 18, -2, light ? 30 : 68);
    lvu_put_fill(l, x + (NP_W - 36) / 2, y + 6, 36, 5, lvu_pal.text, 110, 3);

    /* Top bar: Cancel | Title | Done */
    lvu_put_text(l, vnp.cancel_word, x + 14, y + 14, 80, 34, 16, vnp.hit == NP_K_CANCEL ? lvu_pal.text3 : lvu_pal.text2,
                 LV_TEXT_ALIGN_LEFT, 1);
    lvu_put_text(l, vnp.title, x + 94, y + 14, NP_W - 188, 34, 18, lvu_pal.text, LV_TEXT_ALIGN_CENTER, 1);
    lvu_put_text(l, vnp.done_word, x + NP_W - 94, y + 14, 80, 34, 16,
                 vnp.hit == NP_K_DONE ? lvu_pal.text2 : lvu_accent(lvu_pal.text), LV_TEXT_ALIGN_RIGHT, 1);

    /* Valid range hint */
    if (vnp.range[0])
        lvu_put_text(l, vnp.range, x + 14, y + 48, NP_W - 28, 18, 13, lvu_pal.text2, LV_TEXT_ALIGN_LEFT, 1);

    /* Value field */
    {
        int fx = x + 12, fy = y + 70, fw = NP_W - 24, fh = 48;
        lv_draw_rect_dsc_t bd;
        lv_area_t fa = {fx, fy, fx + fw - 1, fy + fh - 1};
        lvu_put_fill(l, fx, fy, fw, fh, light ? 0xEFEFF4 : 0x161618, 240, 12);
        lv_draw_rect_dsc_init(&bd);
        bd.bg_opa = LV_OPA_TRANSP;
        bd.border_color = lvu_rgb(lvu_pal.hair);
        bd.border_width = 1;
        bd.border_opa = LV_OPA_COVER;
        bd.radius = 12;
        lv_draw_rect(l, &bd, &fa);

        unit = (vnp.flags & LVC_NP_KHZ) ? (vnp.khz ? "kHz" : "Hz") : vnp.unit;
        uw = unit && *unit ? lvu_text_w(unit, 18) + 4 : 0;
        ux = fx + fw - 12 - uw;
        cx = ux - (uw ? 6 : 0) - 2;
        if (uw) lvu_put_text(l, unit, ux, fy, uw, fh, 18, lvu_pal.text2, LV_TEXT_ALIGN_RIGHT, 1);
        lvu_put_fill(l, cx, fy + 10, 2, 28, lvu_accent(lvu_pal.text), 255, 1);
        lv_snprintf(vbuf, sizeof vbuf, "%s%s", vnp.neg ? VPEQ_MINUS : "", vnp.text);
        lvu_put_text(l, vbuf, fx + 10, fy, cx - 6 - (fx + 10), fh, 26, lvu_pal.text, LV_TEXT_ALIGN_RIGHT, 1);
    }

    /* 4x4 numeric keypad grid */
    for (r = 0; r < 3; ++r) {
        for (c = 0; c < 3; ++c) {
            int d = r * 3 + c + 1;
            char ds[2] = {(char)('0' + d), 0};
            vnp_draw_key(l, x + NP_KX0 + c * NP_KPX, y + NP_KY0 + r * NP_KPY, NP_KW, NP_KH, vnp.hit == d ? kdown : kbg,
                         ink, ds, 22);
        }
    }
    /* Row 3: wide 0, '.', accent Done */
    vnp_draw_key(l, x + NP_KX0, y + NP_KY0 + 3 * NP_KPY, 2 * NP_KW + NP_KGAP, NP_KH, vnp.hit == 0 ? kdown : kbg, ink,
                 "0", 22);
    vnp_draw_key(l, x + NP_KX0 + 2 * NP_KPX, y + NP_KY0 + 3 * NP_KPY, NP_KW, NP_KH, vnp.hit == NP_K_DOT ? kdown : kbg,
                 ink, ".", 24);
    vnp_draw_key(l, x + NP_KX0 + 3 * NP_KPX, y + NP_KY0 + 3 * NP_KPY, NP_KW, NP_KH,
                 vnp.hit == NP_K_DONE ? lvu_pal.pill_down : done_bg, done_fg, vnp.done_word, 15);

    /* Right column function keys: Backspace, +/- (Gain), Hz/kHz (Frequency) */
    {
        int dx = x + NP_KX0 + 3 * NP_KPX, dy = y + NP_KY0;
        const lv_image_dsc_t *del = lvu_pic_of("qk_delete");
        vnp_draw_key(l, dx, dy, NP_KW, NP_KH, vnp.hit == NP_K_DEL ? fdown : fbg, ink, del ? NULL : "<-", 18);
        if (del)
            lvu_put_image(l, del, dx + (NP_KW - (int)del->header.w) / 2, dy + (NP_KH - (int)del->header.h) / 2, 256,
                          255);
    }
    {
        int sx = x + NP_KX0 + 3 * NP_KPX, sy = y + NP_KY0 + NP_KPY;
        int en = (vnp.flags & LVC_NP_SIGN) != 0;
        vnp_draw_key(l, sx, sy, NP_KW, NP_KH, en && vnp.hit == NP_K_SIGN ? fdown : fbg, en ? ink : dim, "+/-", 16);
    }
    if (vnp.flags & LVC_NP_KHZ) {
        int ux2 = x + NP_KX0 + 3 * NP_KPX, uy2 = y + NP_KY0 + 2 * NP_KPY;
        vnp_draw_key(l, ux2, uy2, NP_KW, NP_KH, vnp.hit == NP_K_UNIT ? fdown : fbg, ink, vnp.khz ? "kHz" : "Hz", 16);
    }
}

static void vnp_on_sheet(lv_event_t *e) {
    lv_event_code_t c = lv_event_get_code(e);
    lv_obj_t *o = lv_event_get_target_obj(e);
    lv_point_t p;
    lv_area_t a;
    int rx, ry;
    if (c == LV_EVENT_REFR_EXT_DRAW_SIZE) {
        lv_event_set_ext_draw_size(e, 24);
        return;
    }
    if (c == LV_EVENT_DRAW_MAIN) {
        vnp_draw(lv_event_get_layer(e), o);
        return;
    }
    if (!vnp.up) return;
    lv_indev_get_point(lvu_indev, &p);
    lv_obj_get_coords(o, &a);
    rx = p.x - a.x1, ry = p.y - a.y1;
    if (c == LV_EVENT_PRESSED) {
        vnp.y0 = p.y, vnp.drag = 0;
        vnp.hit = vnp_hit(rx, ry);
        if (vnp.hit >= 0) lv_obj_invalidate(o);
    } else if (c == LV_EVENT_PRESSING) {
        int dy = p.y - vnp.y0;
        if (vnp.hit < 0 && !vnp.drag && dy > NP_SLACK) {
            vnp.drag = 1;
            lv_anim_delete(vnp.sheet, NULL);
            lv_anim_delete(vnp.scrim, NULL);
        }
        if (vnp.drag) {
            int d = dy > 0 ? LV_MAX(dy - NP_SLACK, 0) : 0;
            lv_obj_set_y(vnp.sheet, NP_Y + d);
            vnp_set_scrim(vnp.scrim, NP_SHADE - NP_SHADE * LV_CLAMP(0, d, NP_H) / NP_H);
        } else if (vnp.hit >= 0 && vnp_hit(rx, ry) != vnp.hit) {
            vnp.hit = -1;
            lv_obj_invalidate(o);
        }
    } else if (c == LV_EVENT_RELEASED || c == LV_EVENT_PRESS_LOST) {
        int hit = vnp.hit;
        vnp.hit = -1;
        if (vnp.drag) {
            float down = -lvu_touch_speed();
            int far = p.y - vnp.y0;
            vnp.drag = 0;
            if (c == LV_EVENT_RELEASED && (down > NP_FLICK || (far > NP_H / 3 && down > -0.1f)))
                vnp_cancel();
            else {
                vnp_anim(vnp.sheet, vnp_set_sheet, lv_obj_get_y(vnp.sheet), NP_Y, NP_IN_MS, NULL);
                vnp_anim(vnp.scrim, vnp_set_scrim, vnp.scrim_opa, NP_SHADE, NP_IN_MS, NULL);
            }
        } else if (c == LV_EVENT_RELEASED && hit >= 0) {
            vnp_key(hit);
            lv_obj_invalidate(o);
        } else {
            lv_obj_invalidate(o);
        }
    }
}

static void vnp_on_scrim(lv_event_t *e) {
    lv_event_code_t c = lv_event_get_code(e);
    if (c == LV_EVENT_COVER_CHECK) {
        if (lvu_freeze_ready(&vnp)) lvu_cover(e);
        return;
    }
    if (c == LV_EVENT_DRAW_MAIN) {
        lv_layer_t *l = lv_event_get_layer(e);
        if (!lvu_freeze_ready(&vnp))
            lvu_freeze_capture(l, &vnp, 0, LVU_H);
        else
            lvu_freeze_draw_crisp(l);
        lvu_freeze_set_scrim(vnp.scrim_opa);
        if (vnp.scrim_opa > 0) lvu_put_fill(l, 0, 0, LVU_W, LVU_H, 0x000000u, vnp.scrim_opa, 0);
        return;
    }
    if (c == LV_EVENT_CLICKED && vnp.up) vnp_cancel();
}

static void vnp_ensure(void) {
    lv_obj_t *scr = lv_screen_active();
    if (!scr || (vnp.scr == scr && vnp.scrim && vnp.sheet)) return;
    lv_memzero(&vnp, sizeof vnp);
    vnp.scr = scr;
    vnp.scrim = lvu_box(scr, 0, 0, LVU_W, LVU_H);
    lv_obj_set_clickable(vnp.scrim, true);
    lv_obj_set_hidden(vnp.scrim, 1);
    lv_obj_set_style_bg_opa(vnp.scrim, LV_OPA_TRANSP, 0);
    lv_obj_add_event_cb(vnp.scrim, vnp_on_scrim, LV_EVENT_ALL, NULL);
    vnp.sheet = lvu_box(scr, NP_X, LVU_H + NP_GAP, NP_W, NP_H);
    lv_obj_set_clickable(vnp.sheet, true);
    lv_obj_set_style_radius(vnp.sheet, NP_R, 0);
    lv_obj_set_hidden(vnp.sheet, 1);
    lv_obj_add_event_cb(vnp.sheet, vnp_on_sheet, LV_EVENT_ALL, NULL);
}

void lvc_numpad_reset(void) {
    lvu_freeze_drop(&vnp);
    lv_memzero(&vnp, sizeof vnp);
}

void lvc_numpad_open(const lvc_numpad_cfg *cfg) {
    if (!cfg) return;
    vnp_ensure();
    if (!vnp.scrim || !vnp.sheet) return;
    vnp.up = 1, vnp.tag = cfg->tag, vnp.flags = cfg->flags;
    vnp.neg = cfg->neg ? 1 : 0, vnp.khz = cfg->khz ? 1 : 0;
    vnp.hit = -1, vnp.drag = 0;
    lv_strlcpy(vnp.text, cfg->initial ? cfg->initial : "", sizeof vnp.text);
    vnp.len = (int)lv_strlen(vnp.text);
    if (vnp.len > NP_MAX) vnp.len = NP_MAX, vnp.text[NP_MAX] = 0;
    lv_strlcpy(vnp.title, cfg->title ? cfg->title : "", sizeof vnp.title);
    lv_strlcpy(vnp.range, cfg->range ? cfg->range : "", sizeof vnp.range);
    lv_strlcpy(vnp.unit, cfg->unit ? cfg->unit : "", sizeof vnp.unit);
    lv_strlcpy(vnp.cancel_word, cfg->cancel_word ? cfg->cancel_word : "Cancel", sizeof vnp.cancel_word);
    lv_strlcpy(vnp.done_word, cfg->done_word ? cfg->done_word : "Done", sizeof vnp.done_word);
    lv_obj_move_foreground(vnp.scrim);
    lv_obj_move_foreground(vnp.sheet);
    vnp_takes(1);
    lv_obj_set_hidden(vnp.scrim, 0);
    lv_obj_set_hidden(vnp.sheet, 0);
    vnp_anim(vnp.scrim, vnp_set_scrim, vnp.scrim_opa, NP_SHADE, NP_IN_MS, NULL);
    vnp_anim(vnp.sheet, vnp_set_sheet, LVU_H + NP_GAP, NP_Y, NP_IN_MS, NULL);
    lv_obj_invalidate(vnp.sheet);
}

void lvc_numpad_close(void) {
    if (!lvc_numpad_up()) return;
    vnp.up = 0, vnp.hit = -1, vnp.drag = 0;
    vnp_takes(0);
    vnp_anim(vnp.scrim, vnp_set_scrim, vnp.scrim_opa, 0, NP_OUT_MS, vnp_gone);
    vnp_anim(vnp.sheet, vnp_set_sheet, lv_obj_get_y(vnp.sheet), LVU_H + NP_GAP, NP_OUT_MS, NULL);
}

int lvc_numpad_up(void) { return lvu_indev && vnp.up; }

int lvc_numpad_moving(void) {
    return vnp.scrim && (vnp.drag || lv_anim_get(vnp.scrim, NULL) || lv_anim_get(vnp.sheet, NULL));
}

const char *lvc_numpad_result(int *neg, int *khz) {
    if (neg) *neg = vnp.neg;
    if (khz) *khz = vnp.khz;
    return vnp.text;
}
