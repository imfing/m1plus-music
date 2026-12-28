/* The LVGL Search page: search capsule, close button, scrollable filter chips, live results / recent searches list
 * with lvu_scroll momentum, and the embedded LVGL keyboard (patch/lvgl/lvkb.c). patch/lvsearch.c is the stock side.
 *
 * Copyright (c) 2026 Xin. MIT licence (see LICENSE). Uses LVGL (https://github.com/lvgl/lvgl, MIT, Copyright (c) LVGL Kft).
 */
#include "lvcore.h"
#include "src/misc/lv_area_private.h" /* lv_area_intersect */

#define FIELD_X 12
#define FIELD_Y 6
#define FIELD_W 250
#define FIELD_H 38
#define FIELD_R 19
#define TEXT_X 36
#define TEXT_W 178
#define CARET_Y 8
#define CLOSE_X 270
#define CLOSE_Y 6
#define CLOSE_W 38
#define CLOSE_H 38
#define CHIPS_Y 50
#define CHIPS_H 30
#define CHIP_Y 3
#define CHIP_H 24
#define CHIP_X 16
#define CHIP_PAD 12
#define CHIP_GAP 4
#define CHIP_R 12
#define LIST_Y 84
#define LIST_H (LVU_H - LIST_Y)
#define ROW_H 60
#define ART 44
#define ART_X 12
#define ART_Y 8
#define TITLE_Y 6
#define SUB_Y 32
#define TEXT_LEFT 68
#define END_CHEV 278
#define END_PLAIN 302
#define CHEV_X 288
#define SEP_END 310
#define REC_HEAD_H 40
#define REC_ROW_H 50
#define REC_TEXT_X 16
#define REC_TEXT_END 262
#define REC_X 266
#define REC_X_W 44
#define REC_X_C 292
#define BOTTOM_AIR 12
#define HOLD_MS 450
#define DRAG_SLOP 6

enum { CT_NONE = 0, CT_CLOSE, CT_KB, CT_CHIPS, CT_LIST };

static struct {
    const lvsr_model *m;
    lv_obj_t *root;
    lvu_scroll s;
    int chip_x[6], chip_sx, chip_down, chip_sx0, chip_drag;
    int ct, press, hitx, down_x, down_y, held;
    unsigned down_at, then, spin_at;
    int kb_h, first_off;
} sr;

static int chip_w(int i) { return sr.chip_x[i + 1] - sr.chip_x[i] - CHIP_GAP; }
static int chips_end(void) { return sr.chip_x[sr.m->hi] - CHIP_GAP + CHIP_X; }

static void chips_layout(void) {
    int i, x = CHIP_X;
    for (i = sr.m->lo; i < sr.m->hi; ++i) {
        sr.chip_x[i] = x;
        x += lvu_text_w(sr.m->chip_word[i], 16) + 2 * CHIP_PAD + CHIP_GAP;
    }
    sr.chip_x[sr.m->hi] = x;
}

static void chip_reveal(int k) {
    int l = sr.chip_x[k] - CHIP_X, r = sr.chip_x[k] + chip_w(k) + CHIP_X, mx = LV_MAX(0, chips_end() - LVU_W);
    if (l < sr.chip_sx) sr.chip_sx = l;
    if (r > sr.chip_sx + LVU_W) sr.chip_sx = r - LVU_W;
    sr.chip_sx = LV_CLAMP(0, sr.chip_sx, mx);
}

static int chip_at(int x) {
    int i;
    x += sr.chip_sx;
    for (i = sr.m->lo; i < sr.m->hi; ++i)
        if (x < sr.chip_x[i + 1]) return x >= sr.chip_x[i] - CHIP_GAP / 2 ? i : -1;
    return -1;
}

static void fit_scroll(void) {
    int pad = LV_MAX(lvkb_bar_h(), BOTTOM_AIR);
    int content = sr.m->recent ? REC_HEAD_H + sr.m->nrec * REC_ROW_H + pad : sr.m->count * ROW_H + pad;
    sr.s.view = LIST_H;
    sr.s.end = LV_MAX(0, content - LIST_H);
    if (!sr.s.drag && !sr.s.coast && sr.s.off > sr.s.end) lvu_scroll_to(&sr.s, sr.s.end);
}

static int row_at(int y) {
    int cy = y - LIST_Y + sr.s.off;
    if (sr.m->recent) {
        cy -= REC_HEAD_H;
        return cy >= 0 && cy / REC_ROW_H < sr.m->nrec ? cy / REC_ROW_H : -1;
    }
    return cy >= 0 && cy / ROW_H < sr.m->count ? cy / ROW_H : -1;
}

/* ---------------------------------------------------------------------------
 * Drawing.
 */
static void draw_header(lv_layer_t *l) {
    int i, cx = CLOSE_X + CLOSE_W / 2, cy = CLOSE_Y + CLOSE_H / 2;
    int gopa = lvu_host.light ? 236 : 204, sopa = lvu_host.light ? 24 : 56;
    lvu_put_fill(l, 0, 0, LVU_W, LIST_Y, lvu_pal.bg, 255, 0);
    lvu_put_top_fade(l, LIST_Y, 14, lvu_pal.bg, sr.s.off, 220);
    /* Floating Liquid Glass search capsule */
    lvu_put_glass(l, FIELD_X, FIELD_Y, FIELD_W, FIELD_H, FIELD_R, gopa, 0, 0, 12, 2, sopa);
    lvkb_draw_field(l, FIELD_X, FIELD_Y, FIELD_W, FIELD_H, TEXT_X, TEXT_W, CARET_Y);
    /* Floating Liquid Glass circular close button */
    lvu_put_glass(l, CLOSE_X, CLOSE_Y, CLOSE_W, CLOSE_H, CLOSE_W / 2, gopa, sr.ct == CT_CLOSE, 0, 12, 2, sopa);
    {
        lv_draw_line_dsc_t xd;
        lv_draw_line_dsc_init(&xd);
        xd.color = lvu_rgb(lvu_pal.text);
        xd.width = 2, xd.opa = 255, xd.round_start = 1, xd.round_end = 1;
        xd.p1.x = cx - 6, xd.p1.y = cy - 6, xd.p2.x = cx + 6, xd.p2.y = cy + 6;
        lv_draw_line(l, &xd);
        xd.p1.x = cx + 6, xd.p1.y = cy - 6, xd.p2.x = cx - 6, xd.p2.y = cy + 6;
        lv_draw_line(l, &xd);
    }
    /* Floating Liquid Glass filter chip(s) */
    if (sr.m->hi - sr.m->lo == 1) {
        int lo = sr.m->lo, w = chip_w(lo);
        lvu_put_glass(l, FIELD_X, CHIPS_Y + 2, w, 26, 13, gopa, 0, 0, 10, 2, lvu_host.light ? 20 : 46);
        lvu_put_text(l, sr.m->chip_word[lo], FIELD_X, CHIPS_Y + 2, w, 26, 16, lvu_pal.text, LV_TEXT_ALIGN_CENTER, 1);
    } else if (sr.m->hi > sr.m->lo) {
        int span = sr.chip_x[sr.m->hi] - CHIP_GAP - sr.chip_x[sr.m->lo];
        int rail_w = LV_MIN(LVU_W - 24, span + 8);
        lv_area_t was = l->_clip_area, box = {FIELD_X + 3, CHIPS_Y + 2, FIELD_X + rail_w - 4, CHIPS_Y + CHIPS_H - 3};
        lvu_put_glass(l, FIELD_X, CHIPS_Y, rail_w, CHIPS_H, CHIPS_H / 2, gopa, 0, 0, 12, 2, lvu_host.light ? 22 : 50);
        if (lv_area_intersect(&l->_clip_area, &was, &box)) {
            for (i = sr.m->lo; i < sr.m->hi; ++i) {
                int x = sr.chip_x[i] - sr.chip_sx, w = chip_w(i), on = i == sr.m->chip;
                unsigned ink = on ? lvu_pal.text : (lvu_host.light ? lvu_pal.text : lvu_pal.text2);
                if (x + w <= FIELD_X + 3 || x >= FIELD_X + rail_w - 3) continue;
                if (on)
                    lvu_put_fill(l, x, CHIPS_Y + CHIP_Y, w, CHIP_H,
                                 lvu_host.light ? lvu_pal.surface2 : lvu_ink(0x3C3C40), 255, CHIP_R);
                lvu_put_text(l, sr.m->chip_word[i], x, CHIPS_Y + CHIP_Y, w, CHIP_H, 16, ink, LV_TEXT_ALIGN_CENTER, 1);
            }
        }
        l->_clip_area = was;
    }
}

static void draw_recent(lv_layer_t *l) {
    const lv_image_dsc_t *cr = lvu_pic_of("@cross");
    int i, hy = LIST_Y - sr.s.off;
    char buf[160];
    lvu_put_text(l, sr.m->rec_head, REC_TEXT_X, hy + REC_HEAD_H - 20 - 6, REC_TEXT_END - REC_TEXT_X, 20, 14,
                 lvu_pal.text2, LV_TEXT_ALIGN_LEFT, 1);
    for (i = 0; i < sr.m->nrec; ++i) {
        int y = hy + REC_HEAD_H + i * REC_ROW_H;
        if (y + REC_ROW_H <= LIST_Y || y >= LVU_H) continue;
        if (sr.press == i + 1) lvu_put_fill(l, 0, y, LVU_W, REC_ROW_H - 1, lvu_pal.press, 255, 0);
        lvu_fit(buf, sizeof buf, sr.m->rec[i], 18, REC_TEXT_END - REC_TEXT_X);
        lvu_put_text(l, buf, REC_TEXT_X, y, REC_TEXT_END - REC_TEXT_X, REC_ROW_H, 18, lvu_pal.text, LV_TEXT_ALIGN_LEFT,
                     1);
        if (cr)
            lvu_put_image(l, cr, REC_X_C - (int)cr->header.w / 2, y + (REC_ROW_H - (int)cr->header.h) / 2, 256, 255);
        lvu_put_fill(l, REC_TEXT_X, y + REC_ROW_H - 1, SEP_END - REC_TEXT_X, 1, lvu_pal.hair, 255, 0);
    }
}

static void draw_results(lv_layer_t *l) {
    const lv_image_dsc_t *chev = lvu_pic_of("pod_chev");
    int chev_dx = 0;
    const lv_image_dsc_t *star = lvu_pic_of("sg_star");
    int star_opa = 142;
    if (!chev) chev = lvu_pic_of("right_arrow"), chev_dx = -3;
    if (!star) star = lvu_pic_of("@star"), star_opa = 255;
    int r0 = LV_MAX(0, sr.s.off / ROW_H), r1 = LV_MIN(sr.m->count - 1, (sr.s.off + LIST_H) / ROW_H), r;
    for (r = r0; r <= r1; ++r) {
        int y = LIST_Y + r * ROW_H - sr.s.off, st = LVL_ART_NONE, end, sw = 0;
        const unsigned *px = sr.m->cover ? sr.m->cover(r, &st) : NULL;
        lvsr_row row = {"", "", 2, 0};
        char tbuf[160], sbuf[160];
        sr.m->row(r, &row);
        if (sr.press == r + 1) lvu_put_fill(l, 0, y, LVU_W, ROW_H - 1, lvu_pal.press, 255, 0);
        if (px) {
            lv_image_dsc_t d;
            lvu_image_dsc(&d, ART, ART, px, 1);
            lvu_put_image(l, &d, ART_X, y + ART_Y, 256, 255);
        } else {
            lvu_put_fill(l, ART_X, y + ART_Y, ART, ART, lvu_pal.surface, 255,
                         row.kind == 0 ? ART / 2 : cover_radius(ART));
        }
        end = row.kind == 2 ? END_PLAIN : END_CHEV;
        if (row.star && star) sw = (int)star->header.w + 6;
        lvu_fit(tbuf, sizeof tbuf, row.title, 20, end - TEXT_LEFT - sw);
        lvu_put_text(l, tbuf, TEXT_LEFT, y + TITLE_Y, end - TEXT_LEFT - sw, 26, 20, lvu_pal.text, LV_TEXT_ALIGN_LEFT,
                     1);
        if (row.star && star) {
            int tw = lvu_text_w(tbuf, 20);
            lvu_put_image(l, star, TEXT_LEFT + tw + 6, y + TITLE_Y + (26 - (int)star->header.h) / 2, 256, star_opa);
        }
        lvu_fit(sbuf, sizeof sbuf, row.sub, 18, end - TEXT_LEFT);
        lvu_put_text(l, sbuf, TEXT_LEFT, y + SUB_Y, end - TEXT_LEFT, 22, 18, lvu_pal.text2, LV_TEXT_ALIGN_LEFT, 1);
        if (row.kind != 2 && chev)
            lvu_put_image(l, chev, CHEV_X + chev_dx, y + (ROW_H - (int)chev->header.h) / 2, 256, 255);
        lvu_put_fill(l, TEXT_LEFT, y + ROW_H - 1, SEP_END - TEXT_LEFT, 1, lvu_pal.hair, 255, 0);
    }
}

static void on_draw(lv_layer_t *l) {
    lv_area_t was = l->_clip_area, box = {0, LIST_Y, LVU_W - 1, LVU_H - 1};
    lvu_put_fill(l, 0, 0, LVU_W, LVU_H, lvu_pal.bg, 255, 0);
    if (lv_area_intersect(&l->_clip_area, &was, &box)) {
        int mid_y = LIST_Y + (LIST_H - lvkb_bar_h()) / 2;
        if (sr.m->recent)
            draw_recent(l);
        else if (sr.m->count > 0)
            draw_results(l);
        else if (sr.m->spin)
            lvu_put_spinner(l, LVU_W / 2, mid_y, 12, lvu_host.now_ms(), 255);
        else if (sr.m->status && *sr.m->status)
            lvu_put_text(l, sr.m->status, 24, mid_y - 14, LVU_W - 48, 28, 16, lvu_pal.text2, LV_TEXT_ALIGN_CENTER, 1);
        {
            int sb = lvu_scroll_bar(&sr.s);
            if (sb && sr.s.end > 0) {
                int avail = LIST_H - lvkb_bar_h() - 8;
                int bh = LV_MAX(24, avail * LIST_H / (LIST_H + sr.s.end));
                int by = LIST_Y + 4 + (avail - bh) * LV_CLAMP(0, sr.s.off, sr.s.end) / sr.s.end;
                if (avail > 32) lvu_put_fill(l, LVU_W - 5, by, 3, bh, lvu_pal.scroll, sb, 1);
            }
        }
    }
    l->_clip_area = was;
    draw_header(l);
    lvkb_draw(l);
}

/* ---------------------------------------------------------------------------
 * Touch.
 */
static void on_root(lv_event_t *e) {
    lv_event_code_t c = lv_event_get_code(e);
    lv_point_t p;
    if (c == LV_EVENT_DRAW_MAIN) {
        on_draw(lv_event_get_layer(e));
        return;
    }
    if (c == LV_EVENT_COVER_CHECK) {
        lvu_cover(e);
        return;
    }
    if (c != LV_EVENT_PRESSED && c != LV_EVENT_PRESSING && c != LV_EVENT_RELEASED && c != LV_EVENT_PRESS_LOST) return;
    lvu_point(&p);
    if (c == LV_EVENT_PRESSED) {
        sr.ct = CT_NONE, sr.press = 0, sr.held = 0, sr.down_x = p.x, sr.down_y = p.y, sr.down_at = lvu_host.now_ms();
        if (p.y < CHIPS_Y && p.x >= CLOSE_X) {
            sr.ct = CT_CLOSE;
        } else if (lvkb_touch(LVU_DOWN, p.x, p.y, FIELD_X, FIELD_Y, FIELD_W, FIELD_H, TEXT_X, TEXT_W)) {
            sr.ct = CT_KB;
        } else if (p.y >= CHIPS_Y && p.y < LIST_Y) {
            sr.ct = CT_CHIPS, sr.chip_down = chip_at(p.x), sr.chip_sx0 = sr.chip_sx, sr.chip_drag = 0;
        } else if (p.y >= LIST_Y) {
            int a = row_at(p.y);
            sr.ct = CT_LIST;
            lvu_scroll_press(&sr.s, p.y);
            if (lvu_scroll_settled(&sr.s) && a >= 0) {
                sr.press = a + 1;
                sr.hitx = p.x >= REC_X && p.x < REC_X + REC_X_W;
            }
        }
        lv_obj_invalidate(sr.root);
    } else if (c == LV_EVENT_PRESSING) {
        if (sr.ct == CT_KB) {
            lvkb_touch(LVU_MOVE, p.x, p.y, FIELD_X, FIELD_Y, FIELD_W, FIELD_H, TEXT_X, TEXT_W);
            lv_obj_invalidate(sr.root);
        } else if (sr.ct == CT_CHIPS) {
            int dx = p.x - sr.down_x, mx = LV_MAX(0, chips_end() - LVU_W);
            if (p.y < CHIPS_Y || p.y >= LIST_Y || LV_ABS(p.y - sr.down_y) >= DRAG_SLOP) sr.chip_down = -1;
            if (!sr.chip_drag && LV_ABS(dx) >= DRAG_SLOP) sr.chip_drag = 1;
            if (sr.chip_drag) sr.chip_sx = LV_CLAMP(0, sr.chip_sx0 - dx, mx), lv_obj_invalidate(sr.root);
        } else if (sr.ct == CT_LIST) {
            if (sr.press && (LV_ABS(p.x - sr.down_x) > DRAG_SLOP || LV_ABS(p.y - sr.down_y) > DRAG_SLOP)) sr.press = 0;
            if (lvu_scroll_move(&sr.s, p.y)) {
                sr.press = 0;
                if (lvkb_shown()) lvkb_show(0);
            }
            lv_obj_invalidate(sr.root);
        }
    } else {
        int ct = sr.ct, a = sr.press - 1, hx = sr.hitx, ok = c == LV_EVENT_RELEASED;
        sr.ct = CT_NONE, sr.press = 0;
        if (ct == CT_CLOSE) {
            if (ok && p.y < CHIPS_Y && p.x >= CLOSE_X) lvu_ask(LVU_BACK, 0);
        } else if (ct == CT_KB) {
            if (ok)
                lvkb_touch(LVU_UP, p.x, p.y, FIELD_X, FIELD_Y, FIELD_W, FIELD_H, TEXT_X, TEXT_W);
            else
                lvkb_cancel();
        } else if (ct == CT_CHIPS) {
            int k = sr.chip_down;
            if (ok && !sr.chip_drag && k >= 0 && k != sr.m->chip && p.y >= CHIPS_Y && p.y < LIST_Y &&
                LV_ABS(p.y - sr.down_y) < DRAG_SLOP && LV_ABS(p.x - sr.down_x) < DRAG_SLOP && chip_at(p.x) == k)
                chip_reveal(k), lvu_ask(LVS_CHIP, k);
        } else if (ct == CT_LIST) {
            int tap = ok ? lvu_scroll_release(&sr.s) : (sr.s.down = sr.s.drag = 0, 0);
            if (tap && a >= 0 && !sr.held && row_at(p.y) == a) {
                if (sr.m->recent)
                    lvu_ask(hx && p.x >= REC_X && p.x < REC_X + REC_X_W ? LVS_REC_DEL : LVS_REC, a);
                else
                    lvu_ask(LVS_ROW, a);
            }
        }
        lv_obj_invalidate(sr.root);
    }
}

/* ---------------------------------------------------------------------------
 * View interface.
 */
void lvsr_give(const lvsr_model *m) {
    lv_memzero(&sr, sizeof sr);
    sr.m = m;
}

int lvsr_off(void) { return LV_CLAMP(0, sr.s.off, sr.s.end); }

void lvsr_scroll(int off) {
    sr.first_off = off;
    if (sr.root) {
        fit_scroll();
        lvu_scroll_to(&sr.s, LV_CLAMP(0, off, sr.s.end));
        lv_obj_invalidate(sr.root);
    }
}

static void build(void) {
    const lvsr_model *m = sr.m;
    int off = sr.first_off;
    lv_memzero(&sr, sizeof sr);
    sr.m = m, sr.then = lvu_host.now_ms(), sr.s.tap_v = 0.5f;
    sr.root = lvu_box(lv_screen_active(), 0, 0, LVU_W, LVU_H);
    lv_obj_set_clickable(sr.root, true);
    lv_obj_add_event_cb(sr.root, on_root, LV_EVENT_ALL, NULL);
    lvkb_init(&m->kb);
    chips_layout();
    chip_reveal(m->chip);
    fit_scroll();
    if (off > 0) lvu_scroll_to(&sr.s, LV_CLAMP(0, off, sr.s.end));
    lvd_build();
    lvm_build();
}

static void step(void) {
    unsigned t = lvu_host.now_ms(), dt = LV_MIN(t - sr.then, 64);
    int was_off = sr.s.off, was_kb = sr.kb_h, dirty = 0;
    sr.then = t;
    lvkb_step(dt);
    sr.kb_h = lvkb_bar_h();
    if (sr.kb_h != was_kb) fit_scroll(), dirty = 1;
    lvu_scroll_step(&sr.s, dt);
    if (sr.s.off != was_off || lvkb_moving()) dirty = 1;
    if (sr.m->spin && t - sr.spin_at >= LVU_SPIN_STEP) sr.spin_at = t, dirty = 1, lvu_ambient();
    if (sr.ct == CT_LIST && sr.press > 0 && !sr.held && !sr.m->recent && (int)(t - sr.down_at) >= HOLD_MS) {
        int a = sr.press - 1;
        sr.held = 1, sr.press = 0;
        lvu_ask(LVS_HOLD, a);
        dirty = 1;
    }
    lvd_step();
    if (dirty) lv_obj_invalidate(sr.root);
}

static int moving(void) {
    return sr.s.coast || sr.s.drag || lvkb_moving() || lvd_moving() || lvn_moving() || lvm_moving();
}

void lvsr_changed(int top) {
    if (!sr.root) return;
    sr.press = 0; /* A replacement row cannot inherit a tap or long press. */
    chip_reveal(sr.m->chip);
    fit_scroll();
    if (top) lvu_scroll_to(&sr.s, 0);
    lv_obj_invalidate(sr.root);
}

void lvsr_redraw(void) {
    if (!lvu_indev || lvu_host.view != &lvsr_view) return;
    if (sr.root) lv_obj_invalidate(sr.root);
}

int lvsr_window(int *first, int *last) {
    if (!sr.m || sr.m->recent || sr.m->count <= 0) return 0;
    *first = LV_MAX(0, sr.s.off / ROW_H);
    *last = LV_MIN(sr.m->count - 1, (sr.s.off + LIST_H) / ROW_H);
    return (int)(LV_ABS(sr.s.v) * 1000.0f);
}

int lvsr_landing(int *first, int *last) {
    int off;
    if (!sr.m || sr.m->recent || sr.m->count <= 0 || !sr.s.coast) return 0;
    off = lvu_scroll_landing(&sr.s);
    *first = LV_MAX(0, off / ROW_H);
    *last = LV_MIN(sr.m->count - 1, (off + LIST_H) / ROW_H);
    return 1;
}

void lvsr_cover_ready(int item) {
    (void)item;
    if (sr.root) lv_obj_invalidate(sr.root);
}

static int sr_from;

int lvsr_row_box(int row, int *x, int *y, int *side) {
    int ry;
    if (!sr.m || sr.m->recent || row < 0 || row >= sr.m->count) return 0;
    ry = LIST_Y + row * ROW_H - sr.s.off + ART_Y;
    if (ry + ART <= LIST_Y || ry >= LVU_H) return 0;
    *x = ART_X, *y = ry, *side = ART;
    return 1;
}

static int from_row(int *x, int *y, int *side) { return lvsr_row_box(sr_from, x, y, side); }

static void lvsr_player(int item, const lvn_model *m) {
    sr_from = item;
    lvn_show(m, item >= 0 ? from_row : NULL, NULL);
}

const lvu_view lvsr_view = {build, step, NULL, moving, NULL, lvsr_player, NULL};
