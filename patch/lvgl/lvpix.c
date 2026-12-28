/* Shared fullscreen pixel-canvas LVGL view (Tape, Vinyl, VU Meter).
 *
 * Copyright (c) 2026 Xin. MIT licence (see LICENSE). Uses LVGL (https://github.com/lvgl/lvgl, MIT, Copyright (c) LVGL Kft).
 *
 * Blits a caller-owned w x h RGBA8888 pixel buffer on dirty rectangles, renders up to LVPIX_MAX_LABELS single-line
 * ellipsis labels when their rectangles overlap the clip area, and forwards pointer DOWN / (optional MOVE) / UP / ABORT
 * as LVPIX_* actions.
 */
#include "lvcore.h"

static struct {
    const lvpix_model *m;
    lv_obj_t *root;
    int pressed, last_x, last_y;
} pv;

static int pack_pt(int x, int y) { return ((y & 0xffff) << 16) | (x & 0xffff); }

static int area_hits(const lv_area_t *a, int x, int y, int w, int h) {
    return a->x2 >= x && a->x1 < x + w && a->y2 >= y && a->y1 < y + h;
}

static void pv_blit_sub(lv_layer_t *l, const unsigned *px, int stride_px, int sx, int sy, int sw, int sh, int dx,
                        int dy) {
    lv_image_dsc_t sub;
    lv_draw_image_dsc_t id;
    lv_area_t a = {dx, dy, dx + sw - 1, dy + sh - 1};
    lvu_image_dsc(&sub, sw, sh, px + sy * stride_px + sx, 0);
    sub.header.stride = (uint32_t)(stride_px * 4) & 0xffffu;
    sub.data_size = (uint32_t)(stride_px * sh * 4);
    lv_draw_image_dsc_init(&id);
    id.src = &sub;
    lv_draw_image(l, &id, &a);
}

static void pv_draw_bg_strip(lv_layer_t *l, const lvpix_model *m, int sx, int sw) {
    if (sw <= 0) return;
    if (m->show_under && m->under) {
        if (m->under_bar)
            pv_blit_sub(l, m->under_bar, m->w, sx, 0, sw, LVU_OVER, sx, 0);
        else {
            lv_draw_rect_dsc_t rd;
            lv_area_t ba = {sx, 0, sx + sw - 1, LVU_OVER - 1};
            lv_draw_rect_dsc_init(&rd);
            rd.bg_color = lvu_rgb(m->under_bar_rgb);
            rd.bg_opa = LV_OPA_COVER;
            lv_draw_rect(l, &rd, &ba);
        }
        if (m->h > LVU_OVER) pv_blit_sub(l, m->under, m->w, sx, 0, sw, m->h - LVU_OVER, sx, LVU_OVER);
        if (m->under_dim) {
            lv_draw_rect_dsc_t rd;
            lv_area_t da = {sx, 0, sx + sw - 1, m->h - 1};
            lv_draw_rect_dsc_init(&rd);
            rd.bg_color = lv_color_black();
            rd.bg_opa = (lv_opa_t)m->under_dim;
            lv_draw_rect(l, &rd, &da);
        }
        return;
    }
    {
        lv_draw_rect_dsc_t rd;
        lv_area_t bg = {sx, 0, sx + sw - 1, m->h - 1};
        lv_draw_rect_dsc_init(&rd);
        rd.bg_color = lvu_rgb(m->bg);
        rd.bg_opa = LV_OPA_COVER;
        lv_draw_rect(l, &rd, &bg);
    }
}

static void pv_draw(lv_event_t *e) {
    lv_layer_t *l = lv_event_get_layer(e);
    const lvpix_model *m = pv.m;
    int i;
    if (!m || !m->frame || m->w <= 0 || m->h <= 0) return;
    if (m->ox > 0) {
        int sw = m->ox < m->w ? m->ox : m->w;
        pv_draw_bg_strip(l, m, 0, sw);
        if (m->ox < m->w) pv_blit_sub(l, m->frame, m->w, 0, 0, m->w - m->ox, m->h, m->ox, m->oy);
    } else if (m->ox < 0) {
        int pull = -m->ox;
        int sw = pull < m->w ? pull : m->w;
        pv_draw_bg_strip(l, m, m->w - sw, sw);
        if (pull < m->w) pv_blit_sub(l, m->frame, m->w, pull, 0, m->w - pull, m->h, 0, m->oy);
    } else {
        lv_image_dsc_t d;
        lv_draw_image_dsc_t id;
        lv_area_t a = {0, m->oy, m->w - 1, m->oy + m->h - 1};
        if (m->fade_from && m->fade_opa < 255) {
            lvu_image_dsc(&d, m->w, m->h, m->fade_from, 0);
            lv_draw_image_dsc_init(&id);
            id.src = &d;
            lv_draw_image(l, &id, &a);
            if (m->fade_opa) {
                lv_image_dsc_t d2;
                lvu_image_dsc(&d2, m->w, m->h, m->frame, 0);
                lv_draw_image_dsc_init(&id);
                id.src = &d2;
                id.opa = (lv_opa_t)m->fade_opa;
                lv_draw_image(l, &id, &a);
            }
        } else {
            lvu_image_dsc(&d, m->w, m->h, m->frame, 0);
            lv_draw_image_dsc_init(&id);
            id.src = &d;
            lv_draw_image(l, &id, &a);
        }
    }
    for (i = 0; i < m->n_labels && i < LVPIX_MAX_LABELS; ++i) {
        const lvpix_label *lab = &m->label[i];
        char fit[160];
        unsigned fpx;
        if (!lab->text || !*lab->text || lab->w <= 0 || lab->h <= 0) continue;
        if (!area_hits(&l->_clip_area, lab->x, lab->y, lab->w, lab->h)) continue;
        fpx = (unsigned)lab->px | (lab->bold ? LVU_BOLD : 0u);
        lvu_fit(fit, sizeof fit, lab->text, fpx, lab->w);
        lvu_put_text(l, fit, lab->x, lab->y, lab->w, lab->h, fpx, lab->rgb, LV_TEXT_ALIGN_LEFT, 1);
    }
}

static void pv_on_root(lv_event_t *e) {
    lv_event_code_t c = lv_event_get_code(e);
    lv_point_t pt;
    if (c == LV_EVENT_DRAW_MAIN) {
        pv_draw(e);
        return;
    }
    if (c == LV_EVENT_PRESSED) {
        lvu_point(&pt);
        pv.pressed = 1, pv.last_x = pt.x, pv.last_y = pt.y;
        lvu_ask(LVPIX_DOWN, pack_pt(pt.x, pt.y));
    } else if (c == LV_EVENT_PRESSING) {
        if (pv.pressed && pv.m && pv.m->want_move) {
            lvu_point(&pt);
            if (pt.x != pv.last_x || pt.y != pv.last_y) {
                pv.last_x = pt.x, pv.last_y = pt.y;
                lvu_ask(LVPIX_MOVE, pack_pt(pt.x, pt.y));
            }
        }
    } else if (c == LV_EVENT_RELEASED) {
        if (pv.pressed) {
            lvu_point(&pt);
            pv.pressed = 0;
            lvu_ask(LVPIX_UP, pack_pt(pt.x, pt.y));
        }
    } else if (c == LV_EVENT_PRESS_LOST) {
        if (pv.pressed) {
            pv.pressed = 0;
            lvu_ask(LVPIX_ABORT, 0);
        }
    }
}

void lvpix_reset(void) { lv_memzero(&pv, sizeof pv); }

void lvpix_give(const lvpix_model *m) {
    lv_memzero(&pv, sizeof pv);
    pv.m = m;
}

void lvpix_dirty(int x, int y, int w, int h) {
    lv_area_t a;
    if (!lvu_indev || lvu_host.view != &lvpix_view || !pv.root || w <= 0 || h <= 0) return;
    a.x1 = x, a.y1 = y, a.x2 = x + w - 1, a.y2 = y + h - 1;
    lv_obj_invalidate_area(pv.root, &a);
}

void lvpix_full(void) {
    if (!lvu_indev || lvu_host.view != &lvpix_view || !pv.root) return;
    lv_obj_invalidate(pv.root);
}

static void pv_build(void) {
    const lvpix_model *m = pv.m;
    int w = m && m->w > 0 ? m->w : LVU_W;
    int h = m && m->h > 0 ? m->h : lvu_h;
    lv_memzero(&pv, sizeof pv);
    pv.m = m;
    pv.root = lvu_box(lv_screen_active(), 0, 0, w, h);
    lv_obj_set_clickable(pv.root, true);
    lv_obj_add_event_cb(pv.root, pv_on_root, LV_EVENT_ALL, NULL);
}

static int pv_moving(void) { return pv.m && (pv.m->ox || pv.m->oy); }

const lvu_view lvpix_view = {pv_build, NULL, NULL, pv_moving, NULL, NULL, NULL};
