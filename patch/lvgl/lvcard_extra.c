/* LVGL custom card renderers for lvc_view (patch/lvgl/lvcard.c, patch/lvextra_pages.c):
 *   - LVC_CUST_BHSUM  : Battery History "Since Last Charge" stacked summary card
 *   - LVC_CUST_BHLVL  : Battery History 48-bar battery level chart (interactive press/drag)
 *   - LVC_CUST_BHACT  : Battery History 24-bar stacked hourly activity chart (interactive press/drag)
 *   - LVC_CUST_PLCOV  : Playlist Cover 3x2 rounded thumbnail picker
 *   - LVC_CUST_LOCKWP : Lock Screen Wallpaper 3-column portrait thumbnail picker
 *   - LVC_CUST_SONGHEAD : Get Info's cover, title, artist and album
 *   - LVC_CUST_STORAGE : Storage's room and bar
 *   - LVC_CUST_PICTURE : a picture of Files
 */
#include "lvcore.h"

#define VCE_IMGS 16
#define VCE_GREEN 0x34C759u
#define VCE_RED 0xFF3B30u

static lv_image_dsc_t vce_img[VCE_IMGS];
static int vce_img_n;
static int vce_last_sub = -1;
static int vce_down_cell = -1;
static int vce_down_x, vce_down_y, vce_bh_mode;

static int vce_area_intersect(lv_area_t *res, const lv_area_t *a, const lv_area_t *b) {
    res->x1 = LV_MAX(a->x1, b->x1);
    res->y1 = LV_MAX(a->y1, b->y1);
    res->x2 = LV_MIN(a->x2, b->x2);
    res->y2 = LV_MIN(a->y2, b->y2);
    return res->x1 <= res->x2 && res->y1 <= res->y2;
}

static unsigned vce_kind_col(int k) {
    if (k == 0) return lvu_host.light ? 0x1C1C1Eu : 0xE6E6E6u;
    if (k == 1) return lvu_accent(lvu_host.light ? 0x6E6E73u : 0x8E8E93u);
    return lvu_host.light ? 0xC7C7CCu : 0x58585Cu;
}

static unsigned vce_grid_col(void) { return lvu_host.light ? 0xD8D8DEu : 0x3A3A3Cu; }

static void vce_put_dotted(lv_layer_t *l, int x, int y, int w, unsigned col) {
    int dx;
    for (dx = 0; dx < w; dx += 4) lvu_put_fill(l, x + dx, y, dx + 2 <= w ? 2 : w - dx, 1, col, 255, 0);
}

static void vce_put_ring(lv_layer_t *l, int x, int y, int w, int h, int radius, int bw, unsigned col) {
    lv_draw_rect_dsc_t d;
    lv_area_t a;
    lv_draw_rect_dsc_init(&d);
    d.bg_opa = LV_OPA_TRANSP;
    d.border_color = lvu_rgb(col);
    d.border_width = bw;
    d.border_opa = LV_OPA_COVER;
    d.radius = radius;
    a.x1 = x, a.y1 = y, a.x2 = x + w - 1, a.y2 = y + h - 1;
    lv_draw_rect(l, &d, &a);
}

static void vce_put_img_buf(lv_layer_t *l, int x, int y, int w, int h, const unsigned *px) {
    lv_image_dsc_t *d = &vce_img[vce_img_n++ % VCE_IMGS];
    lvu_image_dsc(d, w, h, px, 1);
    lvu_put_image(l, d, x, y, 256, 255);
}

/* One rounded bar of n parts, v[k] of total each, `gap` px between them; what they leave is the track. */
static void vce_put_stack(lv_layer_t *l, int x, int y, int w, int h, unsigned track, const unsigned *v,
                          const unsigned *rgb, int n, unsigned total, int gap) {
    lv_area_t old = l->_clip_area, clip;
    int k, at = 0, shift = 0;
    unsigned sum = 0;
    while (total >> shift > 0xFFFFFu) ++shift; /* (its product with w fits) */
    total >>= shift;
    lvu_put_fill(l, x, y, w, h, track, 255, h / 2);
    for (k = 0; k < n && total; ++k) {
        int end;
        sum += v[k] >> shift;
        end = LV_MIN((int)(((unsigned)w * LV_MIN(sum, total) + total / 2) / total), w);
        if (gap && v[k] && end < at + 2) end = LV_MIN(at + 2, w); /* (the least of a chart: it is there) */
        if (end <= at) continue;
        lv_area_set(&clip, x + at, y, x + LV_MAX(end - (end < w ? gap : 0), at + 1) - 1, y + h - 1);
        if (vce_area_intersect(&clip, &clip, &old)) {
            l->_clip_area = clip;
            lvu_put_fill(l, x, y, w, h, rgb[k], 255, h / 2);
            l->_clip_area = old;
        }
        at = end;
    }
}

/* 1. LVC_CUST_BHSUM: Battery History "Since Last Charge" summary card */
static void vce_bhsum_draw(lv_layer_t *l, int x, int y, int w, int h, const lvc_item *it) {
    const lvc_bhsum_data *d = (const lvc_bhsum_data *)it->extra;
    int pad = 14, bw = w - 2 * pad, bx = x + pad, by = y + 76, bh = 10;
    int k, ry0 = y + 98, row_h = 50;
    unsigned rgb[3], tot = 0;
    char fit[80];
    (void)h;
    if (!d) return;

    /* Caption */
    if (d->caption && *d->caption) {
        lvu_fit(fit, sizeof fit, d->caption, 15, bw);
        lvu_put_text(l, fit, bx, y + 10, bw, 20, 15, lvu_pal.text2, LV_TEXT_ALIGN_LEFT, 1);
    }
    /* Big total + right-aligned % left */
    if (d->total && *d->total) {
        lvu_fit(fit, sizeof fit, d->total, 26, bw - 92);
        lvu_put_text(l, fit, bx, y + 34, bw - 92, 34, 26, lvu_pal.text, LV_TEXT_ALIGN_LEFT, 1);
    }
    if (d->pct_left && *d->pct_left) {
        lvu_fit(fit, sizeof fit, d->pct_left, 18, 92);
        lvu_put_text(l, fit, bx + bw - 92, y + 38, 92, 26, 18, lvu_pal.text2, LV_TEXT_ALIGN_RIGHT, 1);
    }

    /* Screen On | Playing Screen Off | Standby */
    for (k = 0; k < 3; ++k) rgb[k] = vce_kind_col(k), tot += d->secs[k];
    vce_put_stack(l, bx, by, bw, bh, rgb[2], d->secs, rgb, 2, tot, 0);

    /* Three labeled duration rows with colored rounded dots & hairlines */
    for (k = 0; k < 3; ++k) {
        int ry = ry0 + k * row_h;
        int dw = 0, nw;
        if (k > 0) lvu_put_fill(l, bx, ry, bw, 1, lvu_pal.hair, 255, 0);
        lvu_put_fill(l, bx, ry + (row_h - 10) / 2, 10, 10, vce_kind_col(k), 255, 4);
        if (d->row_dur[k] && *d->row_dur[k]) {
            dw = lvu_text_w(d->row_dur[k], 15) + 6;
            if (dw > 132) dw = 132;
            lvu_fit(fit, sizeof fit, d->row_dur[k], 15, dw);
            lvu_put_text(l, fit, bx + bw - dw, ry, dw, row_h, 15, lvu_pal.text2, LV_TEXT_ALIGN_RIGHT, 1);
        }
        nw = bw - 18 - (dw ? dw + 6 : 0);
        if (nw < 40) nw = 40;
        if (d->row_name[k] && *d->row_name[k]) {
            lvu_fit(fit, sizeof fit, d->row_name[k], 17, nw);
            lvu_put_text(l, fit, bx + 18, ry, nw, row_h, 17, lvu_pal.text, LV_TEXT_ALIGN_LEFT, 1);
        }
    }
}

/* 2. LVC_CUST_BHLVL: Battery History 48-bar level chart */
static void vce_bhlvl_draw(lv_layer_t *l, int x, int y, int w, int h, const lvc_item *it) {
    const lvc_bhlvl_data *d = (const lvc_bhlvl_data *)it->extra;
    int px0 = x + 12, pw = 240, py0 = y + 28, ph = 104, yb = py0 + ph;
    int j, k;
    unsigned grid = vce_grid_col();
    unsigned norm = lvu_accent(lvu_host.light ? 0x8E8E93u : 0xA5A5AAu);
    char fit[80];
    (void)h;
    if (!d) return;

    /* Inspected bar readout */
    if (d->sel >= 0 && d->sel_text && *d->sel_text) {
        lvu_fit(fit, sizeof fit, d->sel_text, 13, w - 24);
        lvu_put_text(l, fit, x + 12, y + 6, w - 24, 18, 13, lvu_accent(lvu_pal.text), LV_TEXT_ALIGN_LEFT, 1);
    }

    /* Faint green band behind charging buckets */
    for (j = 0; j < 48; ++j) {
        if (d->level[j] >= 0 && d->chg[j])
            lvu_put_fill(l, px0 + j * 5, py0, 5, ph, VCE_GREEN, lvu_host.light ? 22 : 28, 0);
    }

    /* Dotted 100%, 50%, 0% gridlines & right-axis labels */
    vce_put_dotted(l, px0, py0, pw, grid);
    vce_put_dotted(l, px0, py0 + ph / 2, pw, grid);
    lvu_put_fill(l, px0, yb, pw, 1, grid, 255, 0);
    lvu_put_text(l, "100%", x + 256, py0 - 7, 40, 14, 11, lvu_pal.text3, LV_TEXT_ALIGN_LEFT, 1);
    lvu_put_text(l, "50%", x + 256, py0 + ph / 2 - 7, 40, 14, 11, lvu_pal.text3, LV_TEXT_ALIGN_LEFT, 1);
    lvu_put_text(l, "0%", x + 256, yb - 7, 40, 14, 11, lvu_pal.text3, LV_TEXT_ALIGN_LEFT, 1);

    /* Subtle selection cursor behind active bar */
    if (d->sel >= 0 && d->sel < 48) lvu_put_fill(l, px0 + d->sel * 5 + 1, py0, 1, ph, lvu_pal.text2, 110, 0);

    /* 48 bars with rounded top and flat bottom */
    for (j = 0; j < 48; ++j) {
        int lv = (int)d->level[j];
        int bh, bx, opa;
        unsigned col;
        if (lv < 0) continue;
        if (lv > 100) lv = 100;
        bh = (lv * ph + 50) / 100;
        if (lv > 0 && bh < 2) bh = 2;
        if (bh <= 0) continue;
        bx = px0 + j * 5;
        col = d->chg[j] ? VCE_GREEN : lv <= 20 ? VCE_RED : norm;
        opa = (d->sel >= 0 && d->sel != j) ? 95 : 255;
        lvu_put_fill(l, bx, yb - bh, 3, bh, col, opa, 1);
        if (bh >= 3) lvu_put_fill(l, bx, yb - 1, 3, 1, col, opa, 0);
    }

    /* 4 x-axis hour labels */
    for (k = 0; k < 4; ++k) {
        int lx = px0 + k * 60;
        lvu_put_fill(l, lx, yb + 2, 1, 3, grid, 255, 0);
        if (d->hour_lab[k] && *d->hour_lab[k])
            lvu_put_text(l, d->hour_lab[k], lx, yb + 6, 58, 16, 11, lvu_pal.text3, LV_TEXT_ALIGN_LEFT, 1);
    }
}

static int vce_bhlvl_touch(int kind, int rx, int ry, int w, int h, const lvc_item *it, int *out_sub) {
    int idx;
    (void)w;
    (void)it;
    if (kind == LVU_DOWN) {
        if (ry < 16 || ry > h - 4 || rx < 4 || rx > 264) return 0;
        idx = LV_CLAMP(0, (rx - 12) / 5, 47);
        vce_down_x = rx, vce_down_y = ry, vce_bh_mode = 0;
        vce_last_sub = idx;
        *out_sub = idx;
        return 2;
    }
    if (kind == LVU_MOVE) {
        if (vce_bh_mode == 0) {
            int dx = LV_ABS(rx - vce_down_x), dy = LV_ABS(ry - vce_down_y);
            if (dx >= 8 || dy >= 8) {
                if (dy > dx) {
                    vce_last_sub = -1;
                    *out_sub = 0xFF;
                    return -2;
                }
                vce_bh_mode = 1;
            }
        }
        idx = LV_CLAMP(0, (rx - 12) / 5, 47);
        if (idx != vce_last_sub) {
            vce_last_sub = idx;
            *out_sub = idx;
            return 2;
        }
        return 1;
    }
    vce_last_sub = -1;
    vce_bh_mode = 0;
    *out_sub = 0xFF;
    return 2;
}

/* 3. LVC_CUST_BHACT: Battery History 24-bar stacked hourly activity chart */
static void vce_bhact_draw(lv_layer_t *l, int x, int y, int w, int h, const lvc_item *it) {
    const lvc_bhact_data *d = (const lvc_bhact_data *)it->extra;
    int px0 = x + 12, pw = 240, py0 = y + 28, ph = 84, yb = py0 + ph;
    int j, k, leg_y = yb + 30;
    unsigned grid = vce_grid_col();
    unsigned col_on = vce_kind_col(0), col_pl = vce_kind_col(1);
    char fit[80];
    (void)h;
    if (!d) return;

    /* Inspected bar readout */
    if (d->sel >= 0 && d->sel_text && *d->sel_text) {
        lvu_fit(fit, sizeof fit, d->sel_text, 13, w - 24);
        lvu_put_text(l, fit, x + 12, y + 6, w - 24, 18, 13, lvu_accent(lvu_pal.text), LV_TEXT_ALIGN_LEFT, 1);
    }

    /* Dotted 60m / 30m gridlines & right-axis labels */
    vce_put_dotted(l, px0, py0, pw, grid);
    vce_put_dotted(l, px0, py0 + ph / 2, pw, grid);
    lvu_put_fill(l, px0, yb, pw, 1, grid, 255, 0);
    lvu_fit(fit, sizeof fit, d->y_lab[0] && *d->y_lab[0] ? d->y_lab[0] : "60m", 11, 42);
    lvu_put_text(l, fit, x + 256, py0 - 7, 42, 14, 11, lvu_pal.text3, LV_TEXT_ALIGN_LEFT, 1);
    lvu_fit(fit, sizeof fit, d->y_lab[1] && *d->y_lab[1] ? d->y_lab[1] : "30m", 11, 42);
    lvu_put_text(l, fit, x + 256, py0 + ph / 2 - 7, 42, 14, 11, lvu_pal.text3, LV_TEXT_ALIGN_LEFT, 1);
    lvu_put_text(l, "0", x + 256, yb - 7, 40, 14, 11, lvu_pal.text3, LV_TEXT_ALIGN_LEFT, 1);

    /* Selection cursor behind active bar */
    if (d->sel >= 0 && d->sel < 24) lvu_put_fill(l, px0 + d->sel * 10 + 3, py0, 2, ph, lvu_pal.text2, 90, 0);

    /* 24 stacked hourly bars (bottom: Screen On light, top: Playing Screen Off accent/mid) */
    for (j = 0; j < 24; ++j) {
        unsigned on_s = LV_MIN((unsigned)d->scr_on[j], 3600u);
        unsigned pl_s = LV_MIN((unsigned)d->play_off[j], 3600u);
        int hon = (int)((on_s * (unsigned)ph + 1800u) / 3600u);
        int hpl = (int)((pl_s * (unsigned)ph + 1800u) / 3600u);
        int htot, bx, opa, rr;
        if (on_s > 0 && hon == 0) hon = 1;
        if (pl_s > 0 && hpl == 0) hpl = 1;
        if (hpl > ph - hon) hpl = ph - hon;
        htot = hon + hpl;
        if (htot <= 0) continue;
        bx = px0 + j * 10;
        opa = (d->sel >= 0 && d->sel != j) ? 95 : 255;
        rr = htot >= 6 ? 3 : LV_MAX(1, htot / 2);

        if (hpl > 0 && hon > 0) {
            lv_area_t old_clip = l->_clip_area, clip;
            /* Top segment: Playing Screen Off */
            lv_area_set(&clip, bx, yb - htot, bx + 7, yb - hon - 1);
            if (vce_area_intersect(&clip, &clip, &old_clip)) {
                l->_clip_area = clip;
                lvu_put_fill(l, bx, yb - htot, 8, htot, col_pl, opa, rr);
                l->_clip_area = old_clip;
            }
            /* Bottom segment: Screen On */
            lv_area_set(&clip, bx, yb - hon, bx + 7, yb - 1);
            if (vce_area_intersect(&clip, &clip, &old_clip)) {
                l->_clip_area = clip;
                lvu_put_fill(l, bx, yb - htot, 8, htot, col_on, opa, rr);
                if (hon >= 3) lvu_put_fill(l, bx, yb - 2, 8, 2, col_on, opa, 0);
                l->_clip_area = old_clip;
            }
        } else {
            unsigned col = hon > 0 ? col_on : col_pl;
            lvu_put_fill(l, bx, yb - htot, 8, htot, col, opa, rr);
            if (htot >= 3) lvu_put_fill(l, bx, yb - 2, 8, 2, col, opa, 0);
        }
    }

    /* 4 x-axis hour labels */
    for (k = 0; k < 4; ++k) {
        int lx = px0 + k * 60;
        lvu_put_fill(l, lx, yb + 2, 1, 3, grid, 255, 0);
        if (d->hour_lab[k] && *d->hour_lab[k])
            lvu_put_text(l, d->hour_lab[k], lx, yb + 6, 58, 16, 11, lvu_pal.text3, LV_TEXT_ALIGN_LEFT, 1);
    }

    /* Legend below chart */
    lvu_put_fill(l, x + 14, leg_y + 4, 10, 10, col_on, 255, 4);
    if (d->leg_on && *d->leg_on) {
        lvu_fit(fit, sizeof fit, d->leg_on, 12, 98);
        lvu_put_text(l, fit, x + 28, leg_y, 98, 18, 12, lvu_pal.text2, LV_TEXT_ALIGN_LEFT, 1);
    }
    lvu_put_fill(l, x + 132, leg_y + 4, 10, 10, col_pl, 255, 4);
    if (d->leg_play && *d->leg_play) {
        lvu_fit(fit, sizeof fit, d->leg_play, 12, 146);
        lvu_put_text(l, fit, x + 146, leg_y, 146, 18, 12, lvu_pal.text2, LV_TEXT_ALIGN_LEFT, 1);
    }
}

static int vce_bhact_touch(int kind, int rx, int ry, int w, int h, const lvc_item *it, int *out_sub) {
    int idx;
    (void)w;
    (void)it;
    if (kind == LVU_DOWN) {
        if (ry < 16 || ry > h - 26 || rx < 4 || rx > 264) return 0;
        idx = LV_CLAMP(0, (rx - 12) / 10, 23);
        vce_down_x = rx, vce_down_y = ry, vce_bh_mode = 0;
        vce_last_sub = idx;
        *out_sub = idx;
        return 2;
    }
    if (kind == LVU_MOVE) {
        if (vce_bh_mode == 0) {
            int dx = LV_ABS(rx - vce_down_x), dy = LV_ABS(ry - vce_down_y);
            if (dx >= 8 || dy >= 8) {
                if (dy > dx) {
                    vce_last_sub = -1;
                    *out_sub = 0xFF;
                    return -2;
                }
                vce_bh_mode = 1;
            }
        }
        idx = LV_CLAMP(0, (rx - 12) / 10, 23);
        if (idx != vce_last_sub) {
            vce_last_sub = idx;
            *out_sub = idx;
            return 2;
        }
        return 1;
    }
    vce_last_sub = -1;
    vce_bh_mode = 0;
    *out_sub = 0xFF;
    return 2;
}

/* 4. LVC_CUST_PLCOV: Playlist Cover 3x2 rounded thumbnail grid */
static void vce_plcov_geom(int w, int side, int *pad_x, int *gap_x, int *row_p) {
    int rem = w - 3 * side;
    *gap_x = rem >= 32 ? 10 : LV_MAX(4, rem / 4);
    *pad_x = (w - 3 * side - 2 * *gap_x) / 2;
    *row_p = side + 34;
}

static int vce_plcov_hit(int rx, int ry, int w, const lvc_plcov_data *d) {
    int side = d->side > 0 ? d->side : 88;
    int pad_x, gap_x, row_p, k;
    vce_plcov_geom(w, side, &pad_x, &gap_x, &row_p);
    for (k = 0; k < 6; ++k) {
        int col = k % 3, row = k / 3;
        int tx = pad_x + col * (side + gap_x), ty = 10 + row * row_p;
        if (rx >= tx - 3 && rx < tx + side + 3 && ry >= ty - 3 && ry < ty + side + 24) return k;
    }
    return -1;
}

static void vce_plcov_draw(lv_layer_t *l, int x, int y, int w, int h, const lvc_item *it) {
    const lvc_plcov_data *d = (const lvc_plcov_data *)it->extra;
    int side, pad_x, gap_x, row_p, k;
    unsigned ring = lvu_accent(lvu_host.light ? 0x1C1C1Eu : 0xFFFFFFu);
    char fit[48];
    (void)h;
    if (!d) return;
    side = d->side > 0 ? d->side : 88;
    vce_plcov_geom(w, side, &pad_x, &gap_x, &row_p);

    for (k = 0; k < 6; ++k) {
        int col = k % 3, row = k / 3;
        int tx = x + pad_x + col * (side + gap_x);
        int ty = y + 10 + row * row_p;
        if (d->thumb[k])
            vce_put_img_buf(l, tx, ty, side, side, d->thumb[k]);
        else
            lvu_put_fill(l, tx, ty, side, side, lvu_pal.surface2, 255, PLP_R);
        if (k == d->chosen) vce_put_ring(l, tx - 3, ty - 3, side + 6, side + 6, PLP_R + 3, 3, ring);
        if (d->name[k] && *d->name[k]) {
            lvu_fit(fit, sizeof fit, d->name[k], 13, side + 8);
            lvu_put_text(l, fit, tx - 4, ty + side + 5, side + 8, 18, 13, k == d->chosen ? lvu_pal.text : lvu_pal.text2,
                         LV_TEXT_ALIGN_CENTER, 1);
        }
    }
}

static int vce_plcov_touch(int kind, int rx, int ry, int w, int h, const lvc_item *it, int *out_sub) {
    const lvc_plcov_data *d = (const lvc_plcov_data *)it->extra;
    int cell;
    (void)h;
    if (!d) return 0;
    cell = vce_plcov_hit(rx, ry, w, d);
    if (kind == LVU_DOWN) {
        if (cell < 0) return 0;
        vce_down_cell = cell, vce_down_x = rx, vce_down_y = ry;
        return 1;
    }
    if (kind == LVU_MOVE) {
        if (vce_down_cell >= 0 && LV_ABS(ry - vce_down_y) >= 8 && LV_ABS(ry - vce_down_y) > LV_ABS(rx - vce_down_x)) {
            vce_down_cell = -1;
            return -1;
        }
        return vce_down_cell >= 0 ? 1 : 0;
    }
    if (vce_down_cell >= 0 && cell == vce_down_cell && LV_ABS(rx - vce_down_x) < 22 && LV_ABS(ry - vce_down_y) < 22) {
        *out_sub = vce_down_cell;
        vce_down_cell = -1;
        return 2;
    }
    vce_down_cell = -1;
    return 0;
}

/* 5. LVC_CUST_LOCKWP: Lock Screen Wallpaper 3-column portrait thumbnail grid */
static void vce_lockwp_geom(int w, int tw, int th, int *pad_x, int *gap_x, int *row_p) {
    int rem = w - 3 * tw;
    *gap_x = rem >= 32 ? 12 : LV_MAX(6, rem / 4);
    *pad_x = (w - 3 * tw - 2 * *gap_x) / 2;
    *row_p = th + 14;
}

static int vce_lockwp_hit(int rx, int ry, int w, const lvc_lockwp_data *d) {
    int tw = d->w > 0 ? d->w : 86, th = d->h > 0 ? d->h : 129;
    int count = LV_CLAMP(0, d->count, 6);
    int pad_x, gap_x, row_p, k;
    vce_lockwp_geom(w, tw, th, &pad_x, &gap_x, &row_p);
    for (k = 0; k < count; ++k) {
        int col = k % 3, row = k / 3;
        int tx = pad_x + col * (tw + gap_x), ty = 12 + row * row_p;
        if (rx >= tx - 3 && rx < tx + tw + 3 && ry >= ty - 3 && ry < ty + th + 3) return k;
    }
    return -1;
}

static void vce_put_badge_check(lv_layer_t *l, int cx, int cy, unsigned bg) {
    lv_draw_line_dsc_t d;
    unsigned fg = (!lvu_host.light && !lvu_host.accent) ? 0x111111u : 0xFFFFFFu;
    lvu_put_fill(l, cx - 10, cy - 10, 20, 20, bg, 255, 10);
    lv_draw_line_dsc_init(&d);
    d.color = lvu_rgb(fg);
    d.width = 2;
    d.opa = LV_OPA_COVER;
    d.round_start = 1;
    d.round_end = 1;
    d.p1.x = cx - 4, d.p1.y = cy;
    d.p2.x = cx - 1, d.p2.y = cy + 3;
    lv_draw_line(l, &d);
    d.p1.x = cx - 1, d.p1.y = cy + 3;
    d.p2.x = cx + 5, d.p2.y = cy - 4;
    lv_draw_line(l, &d);
}

static void vce_lockwp_draw(lv_layer_t *l, int x, int y, int w, int h, const lvc_item *it) {
    const lvc_lockwp_data *d = (const lvc_lockwp_data *)it->extra;
    int tw, th, count, pad_x, gap_x, row_p, k;
    unsigned ring = lvu_accent(lvu_host.light ? 0x1C1C1Eu : 0xFFFFFFu);
    (void)h;
    if (!d) return;
    tw = d->w > 0 ? d->w : 86;
    th = d->h > 0 ? d->h : 129;
    count = LV_CLAMP(0, d->count, 6);
    vce_lockwp_geom(w, tw, th, &pad_x, &gap_x, &row_p);

    for (k = 0; k < count; ++k) {
        int col = k % 3, row = k / 3;
        int tx = x + pad_x + col * (tw + gap_x);
        int ty = y + 12 + row * row_p;
        if (d->thumb[k])
            vce_put_img_buf(l, tx, ty, tw, th, d->thumb[k]);
        else
            lvu_put_fill(l, tx, ty, tw, th, lvu_pal.surface2, 255, 10);
        if (k == d->chosen) {
            vce_put_ring(l, tx - 3, ty - 3, tw + 6, th + 6, 13, 3, ring);
            vce_put_badge_check(l, tx + tw - 14, ty + th - 14, ring);
        }
    }
}

static int vce_lockwp_touch(int kind, int rx, int ry, int w, int h, const lvc_item *it, int *out_sub) {
    const lvc_lockwp_data *d = (const lvc_lockwp_data *)it->extra;
    int cell;
    (void)h;
    if (!d) return 0;
    cell = vce_lockwp_hit(rx, ry, w, d);
    if (kind == LVU_DOWN) {
        if (cell < 0) return 0;
        vce_down_cell = cell, vce_down_x = rx, vce_down_y = ry;
        return 1;
    }
    if (kind == LVU_MOVE) {
        if (vce_down_cell >= 0 && LV_ABS(ry - vce_down_y) >= 8 && LV_ABS(ry - vce_down_y) > LV_ABS(rx - vce_down_x)) {
            vce_down_cell = -1;
            return -1;
        }
        return vce_down_cell >= 0 ? 1 : 0;
    }
    if (vce_down_cell >= 0 && cell == vce_down_cell && LV_ABS(rx - vce_down_x) < 22 && LV_ABS(ry - vce_down_y) < 22) {
        *out_sub = vce_down_cell;
        vce_down_cell = -1;
        return 2;
    }
    vce_down_cell = -1;
    return 0;
}

/* 6. LVC_CUST_UPDATE: Software Update fixed-position hero/pills + download popup (matching patch/update.c) */
#define VCE_UP_ICON_Y 109
#define VCE_UP_TITLE_Y 173
#define VCE_UP_TEXT_Y 211
#define VCE_UP_PILL_Y 283
#define VCE_UP_PILL2_Y 343
#define VCE_UP_PILL_W 260
#define VCE_UP_PILL_H 40
#define VCE_UP_POP_W 280
#define VCE_UP_POP_H 178
#define VCE_UP_POP_Y 136
#define VCE_UP_POP_R 30
#define VCE_UP_POP_CANCEL_Y (VCE_UP_POP_Y + 128)

static void vce_put_wrapped(lv_layer_t *l, const char *s, int x, int y, int w, unsigned px, int lh, unsigned col,
                            int max_lines) {
    const char *p = s;
    int line = 0;
    if (!s || !*s) return;
    while (*p && line < max_lines) {
        char buf[160];
        const char *q = p, *last_sp = NULL;
        int n = 0;
        while (*q && *q != '\n' && n < (int)sizeof buf - 4) {
            int step = 1;
            unsigned char ch = (unsigned char)*q;
            if ((ch & 0xE0) == 0xC0)
                step = 2;
            else if ((ch & 0xF0) == 0xE0)
                step = 3;
            else if ((ch & 0xF8) == 0xF0)
                step = 4;
            if (n + step >= (int)sizeof buf) break;
            lv_memcpy(buf + n, q, (size_t)step);
            buf[n + step] = 0;
            if (lvu_text_w(buf, px) > w) {
                if (last_sp && line + 1 < max_lines) {
                    n = (int)(last_sp - p);
                    q = last_sp;
                } else if (n == 0) {
                    n = step;
                    q += step;
                }
                break;
            }
            if (step == 1 && *q == ' ') last_sp = q;
            n += step;
            q += step;
        }
        while (n > 0 && p[n - 1] == ' ') --n;
        lv_memcpy(buf, p, (size_t)n);
        buf[n] = 0;
        if (line + 1 == max_lines && *q && *q != '\n') lvu_fit(buf, sizeof buf, p, px, w);
        lvu_put_text(l, buf, x, y + line * lh, w, lh, px, col, LV_TEXT_ALIGN_CENTER, 1);
        ++line;
        p = q;
        while (*p == ' ') ++p;
        if (*p == '\n') ++p;
    }
}

static void vce_up_pill(lv_layer_t *l, int py, const char *tx, int lit, int primary) {
    int px = (LVU_W - VCE_UP_PILL_W) / 2;
    unsigned bg = primary ? lvu_accent(lvu_host.light ? 0x1C1C1Eu : 0xFFFFFFu)
                          : (lit ? lvu_pal.pill_down : (lvu_host.light ? lvu_pal.bg : lvu_pal.surface2));
    unsigned fg = primary ? lvu_on_rgb(bg) : lvu_pal.text;
    char fit[80];
    lvu_put_fill(l, px, py, VCE_UP_PILL_W, VCE_UP_PILL_H, bg, lit && primary ? 200 : 255, VCE_UP_PILL_H / 2);
    lvu_fit(fit, sizeof fit, tx ? tx : "", 18, VCE_UP_PILL_W - 24);
    lvu_put_text(l, fit, px + 12, py, VCE_UP_PILL_W - 24, VCE_UP_PILL_H, 18, fg, LV_TEXT_ALIGN_CENTER, 1);
}

static struct {
    lv_obj_t *ov;
    const lvc_update_data *d;
    int sopa;
} vce_up;

static const int vce_up_tag = 1;

static void vce_up_on_del(lv_event_t *e) {
    (void)e;
    vce_up.ov = NULL;
    vce_up.d = NULL;
    vce_up.sopa = 0;
    lvu_freeze_drop(&vce_up_tag);
}

static void vce_up_on_ov(lv_event_t *e) {
    lv_event_code_t c = lv_event_get_code(e);
    if (c == LV_EVENT_COVER_CHECK) {
        if (lvu_freeze_ready(&vce_up_tag)) lvu_cover(e);
        return;
    }
    if (c == LV_EVENT_DRAW_MAIN) {
        const lvc_update_data *d = vce_up.d;
        lv_layer_t *l = lv_event_get_layer(e);
        int px, py, bx, bw, by, bh, pct, fw, sopa;
        char fit[96];
        if (!d || d->hide || !d->popup) return;
        px = (LVU_W - VCE_UP_POP_W) / 2;
        py = VCE_UP_POP_Y;
        bx = px + 18;
        bw = VCE_UP_POP_W - 36;
        by = py + 82;
        bh = 6;
        pct = LV_CLAMP(0, d->pct, 100);
        fw = pct * bw / 100;
        sopa = vce_up.sopa;
        if (!lvu_freeze_ready(&vce_up_tag))
            lvu_freeze_capture(l, &vce_up_tag, 0, LVU_H);
        else
            lvu_freeze_draw_crisp(l);
        lvu_freeze_set_scrim(sopa);
        lvu_put_fill(l, 0, 0, LVU_W, LVU_H, 0x000000, sopa, 0);
        lvu_put_glass(l, px, py, VCE_UP_POP_W, VCE_UP_POP_H, VCE_UP_POP_R, lvu_host.light ? 242 : 228, 0, 10, 18, 6,
                      lvu_host.light ? 44 : 96);
        if (d->pop_title && *d->pop_title) {
            lvu_fit(fit, sizeof fit, d->pop_title, 20, bw);
            lvu_put_text(l, fit, bx, py + 18, bw, 26, 20, lvu_pal.text, LV_TEXT_ALIGN_LEFT, 1);
        }
        if (d->pop_sub && *d->pop_sub) {
            lvu_fit(fit, sizeof fit, d->pop_sub, 15, bw);
            lvu_put_text(l, fit, bx, py + 48, bw, 20, 15, lvu_pal.text2, LV_TEXT_ALIGN_LEFT, 1);
        }
        lvu_put_fill(l, bx, by, bw, bh,
                     lvu_host.light ? (lvu_host.tinted && lvu_pal.accent ? lvu_pal.surface2 : 0xD8D8DF) : 0x48484A, 255,
                     3);
        if (fw > 0)
            lvu_put_fill(l, bx, by, LV_MAX(fw, bh), bh, lvu_accent(lvu_host.light ? 0x1C1C1E : 0xFFFFFF), 255, 3);
        if (d->pop_count && *d->pop_count)
            lvu_put_text(l, d->pop_count, bx, py + 96, bw, 20, 15, lvu_pal.text2, LV_TEXT_ALIGN_LEFT, 1);
        {
            int lit = vce_down_cell == 2 && !d->cancelling;
            unsigned cbg = lvu_host.light ? 0x000000u : 0xFFFFFFu;
            int copa = lit ? (lvu_host.light ? 34 : 52) : (lvu_host.light ? 18 : 30);
            lvu_put_fill(l, px + 10, py + 128, VCE_UP_POP_W - 20, 40, cbg, copa, 20);
        }
        if (d->pop_cancel && *d->pop_cancel)
            lvu_put_text(l, d->pop_cancel, px + 18, py + 128, VCE_UP_POP_W - 36, 40, 16,
                         d->cancelling ? lvu_pal.text3 : lvu_pal.text, LV_TEXT_ALIGN_CENTER, 1);
    }
}

void lvc_update_sync(const lvc_update_data *d, lv_obj_t *after) {
    if (!d || d->hide || !d->popup) {
        vce_up.d = NULL;
        vce_up.sopa = 0;
        lvu_freeze_drop(&vce_up_tag);
        if (vce_up.ov && !lv_obj_is_hidden(vce_up.ov)) lv_obj_set_hidden(vce_up.ov, 1);
        return;
    }
    vce_up.d = d;
    vce_up.sopa = lvu_host.light ? 112 : 130;
    if (!vce_up.ov && lv_screen_active()) {
        vce_up.ov = lvu_box(lv_screen_active(), 0, 0, LVU_W, LVU_H);
        if (after) lv_obj_move_to_index(vce_up.ov, lv_obj_get_index(after) + 1);
        lv_obj_add_event_cb(vce_up.ov, vce_up_on_ov, LV_EVENT_COVER_CHECK, NULL);
        lv_obj_add_event_cb(vce_up.ov, vce_up_on_ov, LV_EVENT_DRAW_MAIN, NULL);
        lv_obj_add_event_cb(vce_up.ov, vce_up_on_del, LV_EVENT_DELETE, NULL);
    }
    if (vce_up.ov) {
        if (lv_obj_is_hidden(vce_up.ov)) lv_obj_set_hidden(vce_up.ov, 0);
        lv_obj_invalidate(vce_up.ov);
    }
}

int lvc_shade(void) { return lvu_indev && vce_up.ov && !lv_obj_is_hidden(vce_up.ov) ? vce_up.sopa : 0; }

static void vce_update_draw(lv_layer_t *l, int x, int y, int w, int h, const lvc_item *it) {
    const lvc_update_data *d = (const lvc_update_data *)it->extra;
    int dy = y - 60; /* 0 at rest (item sits at C_VIEW_Y + C_TOP_PAD = 60); screen y matches UP_YS */
    (void)x;
    (void)w;
    (void)h;
    if (!d || d->hide) return;

    if (d->checking) {
        lvu_put_spinner(l, LVU_W / 2, VCE_UP_ICON_Y + dy + 24, 14, lvu_host.now_ms(), 255);
    } else if (d->glyph && *d->glyph) {
        const lv_image_dsc_t *g = lvu_pic_of(d->glyph);
        if (g)
            lvu_put_image(l, g, (LVU_W - (int)g->header.w) / 2, VCE_UP_ICON_Y + dy + (48 - (int)g->header.h) / 2, 256,
                          255);
    }
    if (d->title && *d->title) {
        char fit[96];
        lvu_fit(fit, sizeof fit, d->title, 22, 288);
        lvu_put_text(l, fit, (LVU_W - 288) / 2, VCE_UP_TITLE_Y + dy, 288, 30, 22, lvu_pal.text, LV_TEXT_ALIGN_CENTER,
                     1);
    }
    if (d->text && *d->text)
        vce_put_wrapped(l, d->text, (LVU_W - 280) / 2, VCE_UP_TEXT_Y + dy, 280, 18, 24, lvu_pal.text2, 3);
    if (!d->popup && d->pill && *d->pill) vce_up_pill(l, VCE_UP_PILL_Y + dy, d->pill, vce_down_cell == 0, 1);
    if (!d->popup && d->pill2 && *d->pill2) vce_up_pill(l, VCE_UP_PILL2_Y + dy, d->pill2, vce_down_cell == 1, 0);
}

static int vce_update_hit(int rx, int ry, const lvc_update_data *d) {
    /* rx is relative to C_CARD_X (12), ry is relative to item y (60). */
    int sx = rx + 12, sy = ry + 60;
    if (!d || d->hide || d->checking) return -1;
    if (d->popup) {
        int px = (LVU_W - VCE_UP_POP_W) / 2;
        if (!d->cancelling && sx >= px && sx < px + VCE_UP_POP_W && sy >= VCE_UP_POP_CANCEL_Y &&
            sy < VCE_UP_POP_Y + VCE_UP_POP_H)
            return 2;
        return -1;
    }
    if (sx >= (LVU_W - VCE_UP_PILL_W) / 2 && sx < (LVU_W + VCE_UP_PILL_W) / 2) {
        if (d->pill && *d->pill && sy >= VCE_UP_PILL_Y && sy < VCE_UP_PILL_Y + VCE_UP_PILL_H) return 0;
        if (d->pill2 && *d->pill2 && sy >= VCE_UP_PILL2_Y && sy < VCE_UP_PILL2_Y + VCE_UP_PILL_H) return 1;
    }
    return -1;
}

static int vce_update_touch(int kind, int rx, int ry, int w, int h, const lvc_item *it, int *out_sub) {
    const lvc_update_data *d = (const lvc_update_data *)it->extra;
    int hit = vce_update_hit(rx, ry, d), prev = vce_down_cell, res = 0;
    (void)w;
    (void)h;
    if (kind == LVU_DOWN) {
        if (hit >= 0) vce_down_cell = hit, res = 1;
    } else if (kind == LVU_MOVE) {
        if (vce_down_cell >= 0 && hit != vce_down_cell) vce_down_cell = -1;
        res = vce_down_cell >= 0 ? 1 : 0;
    } else {
        if (vce_down_cell >= 0 && hit == vce_down_cell) *out_sub = vce_down_cell, res = 2;
        vce_down_cell = -1;
    }
    if (vce_down_cell != prev && vce_up.ov && !lv_obj_is_hidden(vce_up.ov)) lv_obj_invalidate(vce_up.ov);
    return res;
}

/* LVC_CUST_SONGHEAD: Get Info's head, on the canvas (no card) */
#define VCE_SH_X 16
#define VCE_SH_TX (VCE_SH_X + LVC_SONGHEAD_SIDE + 12)
#define VCE_SH_TW (LVU_W - 12 - VCE_SH_TX)
#define VCE_SH_LINES 3
#define VCE_SH_TITLE_H 26
#define VCE_SH_SUB_H 20

static int vce_songhead_lines(const char *t, char line[VCE_SH_LINES][200]) {
    char rest[200];
    int n = 0;
    while (n < VCE_SH_LINES - 1) {
        int more = lvu_wrap2(line[n], rest, sizeof rest, t, 22, VCE_SH_TW);
        t += lv_strlen(line[n++]);
        if (!more) return n;
        while (*t == ' ') ++t;
        if (!*t) return n; /* (only spaces were left) */
    }
    lvu_fit(line[n], sizeof line[n], t, 22, VCE_SH_TW);
    return n + 1;
}

static int vce_songhead_text_h(const lvc_songhead_data *d, int lines) {
    int subs = (*d->artist != 0) + (*d->album != 0);
    return lines * VCE_SH_TITLE_H + (subs ? 2 + subs * VCE_SH_SUB_H : 0);
}

int lvc_info_fits(const char *title, const char *value) {
    int w = lvu_text_w(value, LVC_SMALL_PX - 2) + 4;
    return w <= 186 && lvu_text_w(title, LVC_SMALL_PX) + 8 + w <= 270;
}

int lvc_songhead_h(const lvc_songhead_data *d) {
    char line[VCE_SH_LINES][200];
    int h = vce_songhead_text_h(d, vce_songhead_lines(d->title, line));
    return LV_MAX(h, LVC_SONGHEAD_SIDE);
}

static void vce_songhead_draw(lv_layer_t *l, int x, int y, int w, int h, const lvc_item *it) {
    const lvc_songhead_data *d = (const lvc_songhead_data *)it->extra;
    char line[VCE_SH_LINES][200];
    const char *sub[2];
    int n, k;
    (void)x, (void)w;
    if (!d) return;
    if (d->cover)
        vce_put_img_buf(l, VCE_SH_X, y, LVC_SONGHEAD_SIDE, LVC_SONGHEAD_SIDE, d->cover);
    else
        lvu_put_fill(l, VCE_SH_X, y, LVC_SONGHEAD_SIDE, LVC_SONGHEAD_SIDE, lvu_pal.surface2, 255,
                     cover_radius(LVC_SONGHEAD_SIDE));
    n = vce_songhead_lines(d->title, line);
    y += (h - vce_songhead_text_h(d, n)) / 2;
    for (k = 0; k < n; ++k, y += VCE_SH_TITLE_H)
        lvu_put_text(l, line[k], VCE_SH_TX, y, VCE_SH_TW, VCE_SH_TITLE_H, 22, lvu_pal.text, LV_TEXT_ALIGN_LEFT, 1);
    y += 2;
    sub[0] = d->artist, sub[1] = d->album;
    for (k = 0; k < 2; ++k) {
        if (!*sub[k]) continue;
        lvu_fit(line[0], sizeof line[0], sub[k], 16, VCE_SH_TW);
        lvu_put_text(l, line[0], VCE_SH_TX, y, VCE_SH_TW, VCE_SH_SUB_H, 16, lvu_pal.text2, LV_TEXT_ALIGN_LEFT, 1);
        y += VCE_SH_SUB_H;
    }
}

/* LVC_CUST_STORAGE: neutral steps from the ink down, the largest contrast to what music takes. */
unsigned lvc_storage_rgb(int part) {
    static const unsigned dark[LVC_STORAGE_PARTS] = {0xF2F2F2, 0xB4B4B8, 0x86868B, 0x66666B, 0x4E4E53},
                          light[LVC_STORAGE_PARTS] = {0x1C1C1E, 0x55555A, 0x85858B, 0xA9A9AF, 0xC7C7CC};
    return (lvu_host.light ? light : dark)[part];
}

static void vce_storage_draw(lv_layer_t *l, int x, int y, int w, int h, const lvc_item *it) {
    const lvc_storage_data *d = (const lvc_storage_data *)it->extra;
    int bx = x + 14, bw = w - 28, k, uw;
    unsigned rgb[LVC_STORAGE_PARTS];
    char fit[80];
    (void)h;
    if (!d) return;
    lvu_put_text(l, d->name, bx, y + 9, bw / 2, 20, 15, lvu_pal.text2, LV_TEXT_ALIGN_LEFT, 1);
    lvu_put_text(l, d->total, bx + bw / 2, y + 9, bw / 2, 20, 15, lvu_pal.text2, LV_TEXT_ALIGN_RIGHT, 1);
    uw = lvu_text_w(d->used, 15) + 2;
    lvu_put_text(l, d->used, bx + bw - uw, y + 39, uw, 20, 15, lvu_pal.text2, LV_TEXT_ALIGN_RIGHT, 1);
    k = lvu_text_w(d->left, 26) > bw - uw - 8 ? 21 : 26;
    lvu_fit(fit, sizeof fit, d->left, (unsigned)k, bw - uw - 8);
    lvu_put_text(l, fit, bx, y + 31, bw - uw - 8, 34, (unsigned)k, lvu_pal.text, LV_TEXT_ALIGN_LEFT, 1);
    for (k = 0; k < LVC_STORAGE_PARTS; ++k) rgb[k] = lvc_storage_rgb(k);
    if (!d->parts) rgb[0] = lvc_storage_rgb(2);
    vce_put_stack(l, bx, y + 70, bw, 12, lvu_host.light ? 0xEDEDF1 : 0x2A2A2D, d->kb, rgb,
                  d->parts ? LVC_STORAGE_PARTS : 1, d->total_kb, 2);
}

/* LVC_CUST_PICTURE: on the canvas, from edge to edge. */
static void vce_picture_draw(lv_layer_t *l, int x, int y, int w, int h, const lvc_item *it) {
    const lvc_picture_data *d = (const lvc_picture_data *)it->extra;
    (void)x, (void)w;
    if (d && d->px) vce_put_img_buf(l, (LVU_W - d->w) / 2, y + (h - d->h) / 2, d->w, d->h, d->px);
}

/* LVC_CUST_INFOHEAD: centered 96 px photo/cover, title and subtitle (Artist/Album Info) */
#define VCE_IH_W 280
#define VCE_IH_TITLE_H 26

static int vce_infohead_lines(const char *t, char l0[200], char l1[200]) {
    l0[0] = l1[0] = 0;
    if (!t || !*t) return 0;
    return lvu_wrap2(l0, l1, 200, t, 22, VCE_IH_W) ? 2 : 1;
}

int lvc_infohead_h(const lvc_infohead_data *d) {
    char l0[200], l1[200];
    int n = d ? vce_infohead_lines(d->title, l0, l1) : 1;
    int sub_h = d && d->sub && *d->sub ? 22 : 0;
    return 4 + LVC_INFOHEAD_SIDE + 10 + (n ? n * VCE_IH_TITLE_H : VCE_IH_TITLE_H) + sub_h + 14;
}

static void vce_infohead_draw(lv_layer_t *l, int x, int y, int w, int h, const lvc_item *it) {
    const lvc_infohead_data *d = (const lvc_infohead_data *)it->extra;
    char l0[200], l1[200];
    int cx = (LVU_W - LVC_INFOHEAD_SIDE) / 2, tx = (LVU_W - VCE_IH_W) / 2, cy = y + 4, n;
    (void)x, (void)w, (void)h;
    if (!d) return;
    if (d->cover)
        vce_put_img_buf(l, cx, cy, LVC_INFOHEAD_SIDE, LVC_INFOHEAD_SIDE, d->cover);
    else
        lvu_put_fill(l, cx, cy, LVC_INFOHEAD_SIDE, LVC_INFOHEAD_SIDE, lvu_pal.surface2, 255,
                     d->is_album ? cover_radius(LVC_INFOHEAD_SIDE) : LVC_INFOHEAD_SIDE / 2);
    cy += LVC_INFOHEAD_SIDE + 10;
    n = vce_infohead_lines(d->title, l0, l1);
    if (n >= 1) {
        lvu_put_text(l, l0, tx, cy, VCE_IH_W, VCE_IH_TITLE_H, 22, lvu_pal.text, LV_TEXT_ALIGN_CENTER, 1);
        cy += VCE_IH_TITLE_H;
    }
    if (n >= 2) {
        lvu_put_text(l, l1, tx, cy, VCE_IH_W, VCE_IH_TITLE_H, 22, lvu_pal.text, LV_TEXT_ALIGN_CENTER, 1);
        cy += VCE_IH_TITLE_H;
    }
    if (d->sub && *d->sub) {
        unsigned col = lvc_over_photo() && lvu_host.light ? LVU_NP_SUB : lvu_pal.text2;
        lvu_fit(l0, sizeof l0, d->sub, 15u, VCE_IH_W);
        lvu_put_text(l, l0, tx, cy + 2, VCE_IH_W, 20, 15u, col, LV_TEXT_ALIGN_CENTER, 1);
    }
}

void lvc_extra_init(void) {
    lvc_register_custom(LVC_CUST_BHSUM, vce_bhsum_draw, NULL);
    lvc_register_custom(LVC_CUST_BHLVL, vce_bhlvl_draw, vce_bhlvl_touch);
    lvc_register_custom(LVC_CUST_BHACT, vce_bhact_draw, vce_bhact_touch);
    lvc_register_custom(LVC_CUST_PLCOV, vce_plcov_draw, vce_plcov_touch);
    lvc_register_custom(LVC_CUST_LOCKWP, vce_lockwp_draw, vce_lockwp_touch);
    lvc_register_custom(LVC_CUST_UPDATE, vce_update_draw, vce_update_touch);
    lvc_register_custom(LVC_CUST_SONGHEAD, vce_songhead_draw, NULL);
    lvc_register_custom(LVC_CUST_STORAGE, vce_storage_draw, NULL);
    lvc_register_custom(LVC_CUST_PICTURE, vce_picture_draw, NULL);
    lvc_register_custom(LVC_CUST_INFOHEAD, vce_infohead_draw, NULL);
}
