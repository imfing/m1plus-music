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

static void pv_draw(lv_event_t *e) {
    lv_layer_t *l = lv_event_get_layer(e);
    const lvpix_model *m = pv.m;
    int i;
    if (!m || !m->frame || m->w <= 0 || m->h <= 0) return;
    {
        lv_image_dsc_t d;
        lv_draw_image_dsc_t id;
        lv_area_t a = {0, 0, m->w - 1, m->h - 1};
        lvu_image_dsc(&d, m->w, m->h, m->frame, 0);
        lv_draw_image_dsc_init(&id);
        id.src = &d;
        lv_draw_image(l, &id, &a);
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

static int pv_moving(void) { return 0; }

const lvu_view lvpix_view = {pv_build, NULL, NULL, pv_moving, NULL, NULL, NULL};
