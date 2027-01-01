/* The menu of the pages drawn by LVGL: a Liquid Glass card under the navbar's "...", or a floating glass sheet from
 * the foot of the screen, over a scrim (docs/modules/lvgl.md). A page of the stock side gives the rows and gets
 * the one that was taken.
 *
 * Both panels share the mini player bar's inset geometry and blurred frosted glass material (lv_draw_blur + gradient
 * tint + specular 1 px rim). When a grid cell is long-pressed, lvm_head() adds a compact header row at the top of the
 * sheet (matching Now Playing's third page header) with a rounded 44 px thumbnail.
 */
#include "lvcore.h"

#define ROW_H 44
#define ROW2_H 52 /* a card's row with a second line: at ROW_H its title touches the hairline above */
#define TEXT_DROP 1 /* a one-line row: the line box has room for descenders, so its middle is below the letters' */
#define SHEET_ICON 20 /* 20 px sheet glyphs, matching the Settings cards */
#define SHEET_LABEL_X 44 /* 14 px inset + 20 px glyph + 10 px gap */
#define CARD_X1 (LVU_W - 8) /* 8 px from the right edge, matching the mini bar */
#define CARD_Y 50
#define CARD_MAX 264
#define CARD_MIN 188
#define CARD_R LVU_R_POP
#define CARD_PAD 6
#define SHEET_X 8 /* 8 px inset on each side and the foot, matching the mini bar (MB_X, MB_W) */
#define SHEET_W (LVU_W - 2 * SHEET_X)
#define SHEET_GAP 8
#define SHEET_R LVU_R_SHEET
#define SHEET_PAD 6
#define GRAB_H 14 /* single-page sheet's strip with the grabber */
#define SEG_BAR_H 18 /* 2-page sheet's strip with the segmented page indicator / grabber bar (38 x 4) */
#define SEG_LONG 24
#define SEG_SHORT 10
#define SEG_GAP 4
#define SEG_W (SEG_LONG + SEG_GAP + SEG_SHORT)
#define HEAD_H 56 /* compact header row (same height as mini bar MB_H) */
#define HEAD_ART 44 /* small cover size, matching Now Playing page 3 (SMALL_SIDE) */
#define HEAD_R cover_radius(HEAD_ART) /* unified cover corner radius for the 44 px header thumbnail */
#define HEAD_ART_X 12
#define HEAD_ART_Y 6
#define HEAD_TEXT_X (HEAD_ART_X + HEAD_ART + 10)
#define HEAD_TEXT_W (SHEET_W - HEAD_TEXT_X - 12)
#define BLUR_R 12
#define ALERT_W 280 /* centered Liquid Glass alert matching patch/lvconfirm.c */
#define ALERT_X ((LVU_W - ALERT_W) / 2)
#define ALERT_PAD 10
#define ALERT_BTN_H 40
#define ALERT_BTN_R (ALERT_BTN_H / 2)
#define ALERT_BTN_GAP 8
#define ALERT_R (ALERT_BTN_R + ALERT_PAD) /* 30 px concentric outer corner */
#define ALERT_TOP_PAD 20
#define ALERT_TEXT_PAD 18
#define ALERT_FADE_MS 130
#define SHADE (lvu_host.light ? 0x3C : 0x68) /* the scrim's opacity: black on Light too */
#define SLACK 8 /* the px a contact moves before it pulls */
#define FLICK 0.3f /* px a ms */
#define IN_MS 220
#define OUT_MS 150

enum { NONE, CARD, SHEET, ALERT };
enum { DRAG_NONE = 0, DRAG_VERT = 1, DRAG_HORIZ = 2 };

static struct {
    lvl_choice row[LVL_CHOICES]; /* kept first (offset 0..239), n at 240, up at 244 */
    int n, up, ask; /* what is open; the action a row makes */
    lv_obj_t *scrim, *card, *sheet, *lit; /* lit: over the row under the finger */
    int h, hit, y0, drag, card_v;
    int pend, has_head, pend_art, has_art;
    /* Optional 2nd swipeable page (offset 304: row2[12], 544: n2, 548: pages, 552: page, 556: page_x) */
    lvl_choice row2[LVL_CHOICES];
    int n2, pages, page, page_x, x0, px0;
    lv_obj_t *pg_box, *pg[2], *lit2;
    char pend_title[128], pend_sub[128];
    char head_title[128], head_sub[128];
    lv_image_dsc_t art_dsc;
    lv_obj_t *alert; /* kept at the end so mnu's existing field offsets stay fixed */
    int scrim_opa;
} mnu;

static unsigned mnu_art[HEAD_ART * HEAD_ART];

static int head_y(void) { return mnu.pages > 1 ? SEG_BAR_H : GRAB_H; }
static int rows_y(void) { return mnu.up == SHEET ? head_y() + (mnu.has_head ? HEAD_H : 0) : CARD_PAD; }
static int sheet_y(void) { return LVU_H - SHEET_GAP - mnu.h; } /* where it stands open */
static int cur_n(void) { return mnu.pages > 1 && mnu.page ? mnu.n2 : mnu.n; }
static const lvl_choice *cur_rows(void) { return mnu.pages > 1 && mnu.page ? mnu.row2 : mnu.row; }

static int row_h(const lvl_choice *k, int card) { return card && k->sub ? ROW2_H : ROW_H; }

/* The motion. */
static void set_scrim(void *o, int32_t v) {
    mnu.scrim_opa = v;
    lv_obj_invalidate(o);
}
static void set_sheet(void *o, int32_t v) { lv_obj_set_y(o, v); }
static void set_page_x(void *o, int32_t v) {
    (void)o;
    mnu.page_x = v;
    if (mnu.pg[0]) lv_obj_set_x(mnu.pg[0], -v);
    if (mnu.pg[1]) lv_obj_set_x(mnu.pg[1], SHEET_W - v);
    if (mnu.sheet) lv_obj_invalidate(mnu.sheet);
}
static void set_card(void *o, int32_t v) { /* 0..256: it grows down out of the button */
    mnu.card_v = v;
    lv_obj_set_height(o, LV_MAX(mnu.h * (128 + v / 2) / 256, 2 * CARD_R));
    lv_obj_invalidate(o);
}
static void set_alert(void *o, int32_t v) { /* 0..256: centered Liquid Glass fade */
    mnu.card_v = v;
    lv_obj_invalidate(o);
}

static void animate(void *o, lv_anim_exec_xcb_t set, int from, int to, int ms, lv_anim_completed_cb_t done) {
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

static void gone(lv_anim_t *a) {
    (void)a;
    lv_obj_set_hidden(mnu.scrim, 1);
    lv_obj_set_hidden(mnu.card, 1);
    lv_obj_set_hidden(mnu.sheet, 1);
    lv_obj_set_hidden(mnu.alert, 1);
    mnu.has_head = mnu.has_art = mnu.pages = mnu.page = mnu.page_x = mnu.scrim_opa = 0;
    mnu.pg_box = mnu.pg[0] = mnu.pg[1] = mnu.lit2 = NULL;
    lvu_freeze_drop(&mnu);
}

static void takes(int on) { /* a menu on its way out is not in the way of the next touch */
    lv_obj_set_clickable(mnu.scrim, on);
    lv_obj_set_clickable(mnu.card, on);
    lv_obj_set_clickable(mnu.sheet, on);
    lv_obj_set_clickable(mnu.alert, on);
}

static void make_thumb(const unsigned *from, int n) {
    int x, y, i, j, k;
    for (y = 0; y < HEAD_ART; ++y) {
        int y0 = y * n / HEAD_ART, y1 = LV_MAX((y + 1) * n / HEAD_ART, y0 + 1);
        for (x = 0; x < HEAD_ART; ++x) {
            int x0 = x * n / HEAD_ART, x1 = LV_MAX((x + 1) * n / HEAD_ART, x0 + 1);
            unsigned sum[4] = {0, 0, 0, 0}, v = 0, count = (unsigned)((y1 - y0) * (x1 - x0));
            for (j = y0; j < y1; ++j)
                for (i = x0; i < x1; ++i)
                    for (k = 0; k < 4; ++k) sum[k] += from[j * n + i] >> (8 * k) & 255;
            for (k = 0; k < 4; ++k) v |= sum[k] / count << (8 * k);
            mnu_art[y * HEAD_ART + x] = v;
        }
    }
    lvu_image_dsc(&mnu.art_dsc, HEAD_ART, HEAD_ART, mnu_art, 1);
}

void lvm_head(const char *title, const char *sub, const unsigned *cover, int side) {
    mnu.pend = title && *title;
    mnu.pend_art = mnu.pend && cover && side > 0;
    if (mnu.pend_art) make_thumb(cover, side);
    lv_strlcpy(mnu.pend_title, title ? title : "", sizeof mnu.pend_title);
    lv_strlcpy(mnu.pend_sub, sub ? sub : "", sizeof mnu.pend_sub);
}

int lvm_up(void) { return lvu_indev && mnu.up; }
int lvm_shade(void) { return lvu_indev && mnu.scrim && !lv_obj_is_hidden(mnu.scrim) ? mnu.scrim_opa : 0; }
int lvm_moving(void) {
    return lvu_indev && mnu.scrim &&
           (mnu.drag || lv_anim_get(mnu.scrim, NULL) || lv_anim_get(mnu.sheet, NULL) || lv_anim_get(mnu.card, NULL) ||
            lv_anim_get(mnu.alert, NULL) || lv_anim_get(&mnu.page_x, NULL));
}

void lvm_reset(void) {
    lvu_freeze_drop(&mnu);
    lv_memzero(&mnu, sizeof mnu);
}

void lvm_close(void) {
    int ms;
    if (!lvm_up()) return;
    lv_anim_delete(&mnu.page_x, NULL);
    ms = mnu.up == ALERT ? ALERT_FADE_MS : OUT_MS;
    animate(mnu.scrim, set_scrim, mnu.scrim_opa, 0, ms, gone);
    if (mnu.up == CARD)
        animate(mnu.card, set_card, mnu.card_v, 0, OUT_MS, NULL);
    else if (mnu.up == ALERT)
        animate(mnu.alert, set_alert, mnu.card_v, 0, ALERT_FADE_MS, NULL);
    else
        animate(mnu.sheet, set_sheet, lv_obj_get_y(mnu.sheet), LVU_H + SHEET_GAP, OUT_MS, NULL);
    mnu.up = NONE, mnu.drag = DRAG_NONE;
    takes(0);
}

int lvm_snap_close(void) {
    if (!lvu_indev || !mnu.scrim || (lv_obj_is_hidden(mnu.scrim) && !mnu.up)) return 0;
    lv_anim_delete(mnu.scrim, NULL);
    lv_anim_delete(mnu.card, NULL);
    lv_anim_delete(mnu.sheet, NULL);
    lv_anim_delete(mnu.alert, NULL);
    lv_anim_delete(&mnu.page_x, NULL);
    mnu.up = NONE, mnu.drag = DRAG_NONE, mnu.card_v = 0;
    takes(0);
    gone(NULL);
    lv_obj_invalidate(lv_screen_active());
    return 1;
}

static void open_as(int what, int ask) {
    int ms = what == ALERT ? ALERT_FADE_MS : IN_MS;
    mnu.up = what, mnu.ask = ask, mnu.hit = -1, mnu.drag = DRAG_NONE;
    takes(1);
    lv_obj_set_hidden(mnu.scrim, 0);
    lv_obj_set_hidden(mnu.card, what != CARD);
    lv_obj_set_hidden(mnu.sheet, what != SHEET);
    lv_obj_set_hidden(mnu.alert, what != ALERT);
    animate(mnu.scrim, set_scrim, mnu.scrim_opa, SHADE, ms, NULL);
    if (what == CARD)
        animate(mnu.card, set_card, 0, 256, IN_MS, NULL);
    else if (what == ALERT)
        animate(mnu.alert, set_alert, 0, 256, ALERT_FADE_MS, NULL);
    else
        animate(mnu.sheet, set_sheet, LVU_H + SHEET_GAP, sheet_y(), IN_MS, NULL);
}

static void dismiss(void) { /* closed without a choice: a list has nothing to do then */
    int alert = mnu.up == ALERT;
    lvm_close();
    if (alert || mnu.ask == LVM_ROW) lvu_ask(mnu.ask, LVM_NONE);
}

/* Liquid Glass panel rendering and touch handling. */
static int alert_by0(void) {
    if (!mnu.has_head) return ALERT_PAD;
    return ALERT_TOP_PAD + 24 + (mnu.head_sub[0] ? 24 : 0) + 16;
}

static void put_alert(lv_layer_t *l, lv_obj_t *o) {
    lv_area_t a;
    int v = LV_CLAMP(0, mnu.card_v, 256), opa = v * 255 / 256, light = lvu_host.light;
    int by0 = alert_by0(), i;
    char fit[128];
    lv_obj_get_coords(o, &a);
    lvu_put_glass(l, a.x1, a.y1, ALERT_W, mnu.h, ALERT_R, (light ? 236 : 196) * v / 256, 0,
                  v > 16 ? LV_MAX(2, BLUR_R * v / 256) : 0, 20, 4, (light ? 30 : 68) * v / 256);
    if (!opa) return;
    if (mnu.has_head) {
        int tw = ALERT_W - 2 * ALERT_TEXT_PAD;
        lvu_fit(fit, sizeof fit, mnu.head_title, 18, tw);
        lvu_put_text(l, fit, a.x1 + ALERT_TEXT_PAD, a.y1 + ALERT_TOP_PAD, tw, 24, 18,
                     lvu_pal.text | ((unsigned)(255 - opa) << 24), LV_TEXT_ALIGN_LEFT, 1);
        if (mnu.head_sub[0]) {
            lvu_fit(fit, sizeof fit, mnu.head_sub, 15, tw);
            lvu_put_text(l, fit, a.x1 + ALERT_TEXT_PAD, a.y1 + ALERT_TOP_PAD + 28, tw, 20, 15,
                         lvu_pal.text2 | ((unsigned)(255 - opa) << 24), LV_TEXT_ALIGN_LEFT, 1);
        }
    }
    for (i = 0; i < mnu.n; ++i) {
        const lvl_choice *ch = &mnu.row[i];
        int bx = a.x1 + ALERT_PAD, bw = ALERT_W - 2 * ALERT_PAD;
        int by = a.y1 + by0 + i * (ALERT_BTN_H + ALERT_BTN_GAP);
        int lit = mnu.hit == i;
        unsigned bg, fg;
        int bopa;
        if (ch->flags & LVM_ROW_PRIMARY) {
            bg = lvu_accent(light ? 0x1C1C1E : 0xF2F2F7);
            bopa = (lit ? 210 : 255) * v / 256;
            fg = lvu_on_rgb(bg);
        } else if (ch->red == 1) {
            bg = light ? 0xFF3B30 : 0xFF453A;
            bopa = (lit ? (light ? 52 : 68) : (light ? 28 : 42)) * v / 256;
            fg = lvu_pal.red;
        } else {
            bg = light ? 0x000000 : 0xFFFFFF;
            bopa = (lit ? (light ? 34 : 52) : (light ? 18 : 30)) * v / 256;
            fg = lvu_pal.text;
        }
        lvu_put_fill(l, bx, by, bw, ALERT_BTN_H, bg, bopa, ALERT_BTN_R);
        lvu_put_text(l, ch->label, bx + 12, by, bw - 24, ALERT_BTN_H, 16, fg | ((unsigned)(255 - opa) << 24),
                     LV_TEXT_ALIGN_CENTER, 1);
    }
}

static int alert_at(lv_obj_t *o, int x, int y) {
    lv_area_t a;
    int rx, ry, by0 = alert_by0(), i;
    lv_obj_get_coords(o, &a);
    rx = x - a.x1, ry = y - a.y1;
    if (rx < ALERT_PAD || rx >= ALERT_W - ALERT_PAD) return -1;
    for (i = 0; i < mnu.n; ++i) {
        int by = by0 + i * (ALERT_BTN_H + ALERT_BTN_GAP);
        if (ry >= by && ry < by + ALERT_BTN_H) return mnu.row[i].red != 2 ? i : -1;
    }
    return -1;
}

static void put_glass(lv_layer_t *l, lv_obj_t *o) {
    lv_area_t a;
    int is_card = o == mnu.card, r = is_card ? CARD_R : SHEET_R, v = is_card ? mnu.card_v : 256;
    if (o == mnu.alert) {
        put_alert(l, o);
        return;
    }
    lv_obj_get_coords(o, &a);
    lvu_put_glass(l, a.x1, a.y1, lv_area_get_width(&a), lv_area_get_height(&a), r,
                  (lvu_host.light ? 218 : 172) * v / 256, 0, v > 16 ? LV_MAX(2, BLUR_R * v / 256) : 0, 18,
                  is_card ? 4 : -2, (lvu_host.light ? 30 : 68) * v / 256);
    if (!is_card && mnu.has_head && mnu.has_art) {
        lv_draw_image_dsc_t img;
        int hy = head_y();
        lv_area_t ca = {a.x1 + HEAD_ART_X, a.y1 + hy + HEAD_ART_Y, a.x1 + HEAD_ART_X + HEAD_ART - 1,
                        a.y1 + hy + HEAD_ART_Y + HEAD_ART - 1};
        lv_draw_image_dsc_init(&img);
        img.src = &mnu.art_dsc, img.clip_radius = HEAD_R;
        lv_draw_image(l, &img, &ca);
    }
    if (!is_card && mnu.pages > 1) { /* Segmented page indicator / grabber bar (matching Control Center: 38 x 4) */
        static const int dim = 42, lit = 108;
        int t = LV_CLAMP(0, mnu.page_x, SHEET_W);
        int w0 = SEG_LONG - (SEG_LONG - SEG_SHORT) * t / SHEET_W;
        int w1 = SEG_W - SEG_GAP - w0;
        int bx = a.x1 + (SHEET_W - SEG_W) / 2, by = a.y1 + 7;
        int o0 = lit - (lit - dim) * t / SHEET_W;
        int o1 = dim + (lit - dim) * t / SHEET_W;
        lvu_put_fill(l, bx, by, w0, 4, lvu_pal.text, o0, 2);
        lvu_put_fill(l, bx + w0 + SEG_GAP, by, w1, 4, lvu_pal.text, o1, 2);
    }
}

static void light(int hit) {
    lv_obj_t *l = mnu.pages > 1 && mnu.page ? mnu.lit2 : mnu.lit;
    if (hit == mnu.hit) return;
    mnu.hit = hit;
    if (mnu.lit) lv_obj_set_hidden(mnu.lit, 1);
    if (mnu.lit2) lv_obj_set_hidden(mnu.lit2, 1);
    if (hit >= 0 && l) {
        const lvl_choice *r = cur_rows();
        int i, card = mnu.up == CARD, y = mnu.pages > 1 ? 0 : rows_y();
        for (i = 0; i < hit; ++i) y += row_h(&r[i], card);
        lv_obj_set_hidden(l, 0);
        lv_obj_set_height(l, row_h(&r[hit], card) - 2);
        lv_obj_set_y(l, y + 1);
    }
}

static int row_at(lv_obj_t *o, int x, int y) {
    lv_area_t a;
    int i, h, n = cur_n();
    const lvl_choice *r = cur_rows();
    lv_obj_get_coords(o, &a);
    if (x < a.x1 || x > a.x2 || y < a.y1 + rows_y()) return -1;
    y -= a.y1 + rows_y();
    for (i = 0; i < n; ++i, y -= h)
        if (y < (h = row_h(&r[i], mnu.up == CARD))) return r[i].red != 2 ? i : -1;
    return -1;
}

static void pulled(int dy) { /* a pull up gives a little */
    int d = dy > 0 ? dy : LV_MAX(dy / 5, -10);
    lv_obj_set_y(mnu.sheet, sheet_y() + d);
    set_scrim(mnu.scrim, SHADE - SHADE * LV_CLAMP(0, d, mnu.h) / mnu.h);
}

static void flip_page(int to) {
    mnu.page = to ? 1 : 0;
    animate(&mnu.page_x, set_page_x, mnu.page_x, mnu.page * SHEET_W, IN_MS, NULL);
}

static void on_panel(lv_event_t *e) {
    lv_event_code_t c = lv_event_get_code(e);
    lv_obj_t *o = lv_event_get_target_obj(e);
    lv_point_t p;
    int hit;
    if (c == LV_EVENT_REFR_EXT_DRAW_SIZE) {
        lv_event_set_ext_draw_size(e, 24);
        return;
    }
    if (c == LV_EVENT_DRAW_MAIN) {
        put_glass(lv_event_get_layer(e), o);
        return;
    }
    if (!mnu.up) return;
    lv_indev_get_point(lvu_indev, &p);
    if (mnu.up == ALERT) {
        if (c == LV_EVENT_PRESSED) {
            mnu.hit = alert_at(o, p.x, p.y);
            lv_obj_invalidate(o);
        } else if (c == LV_EVENT_PRESSING) {
            if (mnu.hit >= 0 && alert_at(o, p.x, p.y) != mnu.hit) mnu.hit = -1, lv_obj_invalidate(o);
        } else if (c == LV_EVENT_RELEASED || c == LV_EVENT_PRESS_LOST) {
            hit = mnu.hit;
            mnu.hit = -1;
            lv_obj_invalidate(o);
            if (c == LV_EVENT_RELEASED && hit >= 0) {
                int id = mnu.row[hit].id;
                lvm_close();
                lvu_ask(mnu.ask, id);
            }
        }
        return;
    }
    if (c == LV_EVENT_PRESSED) {
        mnu.x0 = p.x, mnu.y0 = p.y, mnu.drag = DRAG_NONE, mnu.px0 = mnu.page_x;
        light(row_at(o, p.x, p.y));
    } else if (c == LV_EVENT_PRESSING) {
        int dx = p.x - mnu.x0, dy = p.y - mnu.y0;
        if (!mnu.drag && mnu.up == SHEET) {
            if (mnu.pages > 1 && LV_ABS(dx) > SLACK && LV_ABS(dx) > LV_ABS(dy)) {
                mnu.drag = DRAG_HORIZ;
                lv_anim_delete(&mnu.page_x, NULL);
                light(-1);
            } else if (LV_ABS(dy) > SLACK) {
                mnu.drag = DRAG_VERT;
                lv_anim_delete(mnu.sheet, NULL);
                lv_anim_delete(mnu.scrim, NULL);
                light(-1);
            }
        }
        if (mnu.drag == DRAG_HORIZ) {
            int nx = mnu.px0 - (dx > 0 ? dx - SLACK : dx + SLACK);
            set_page_x(NULL, LV_CLAMP(0, nx, SHEET_W));
        } else if (mnu.drag == DRAG_VERT)
            pulled(dy > 0 ? LV_MAX(dy - SLACK, 0) : LV_MIN(dy + SLACK, 0));
        else if (mnu.hit >= 0 && row_at(o, p.x, p.y) != mnu.hit)
            light(-1);
    } else if (c == LV_EVENT_RELEASED || c == LV_EVENT_PRESS_LOST) {
        hit = mnu.hit;
        light(-1);
        if (mnu.drag == DRAG_HORIZ) {
            int dx = p.x - mnu.x0, to = mnu.page;
            mnu.drag = DRAG_NONE;
            if (c == LV_EVENT_RELEASED) {
                if (dx < -SHEET_W / 4)
                    to = 1;
                else if (dx > SHEET_W / 4)
                    to = 0;
                else
                    to = mnu.page_x >= SHEET_W / 2 ? 1 : 0;
            }
            flip_page(to);
        } else if (mnu.drag == DRAG_VERT) {
            float down = -lvu_touch_speed();
            int far = p.y - mnu.y0;
            mnu.drag = DRAG_NONE;
            if (c == LV_EVENT_RELEASED && (down > FLICK || (far > mnu.h / 3 && down > -0.1f)))
                dismiss();
            else {
                animate(mnu.sheet, set_sheet, lv_obj_get_y(mnu.sheet), sheet_y(), IN_MS, NULL);
                animate(mnu.scrim, set_scrim, mnu.scrim_opa, SHADE, IN_MS, NULL);
            }
        } else if (c == LV_EVENT_RELEASED && hit >= 0) {
            const lvl_choice *ch = &cur_rows()[hit];
            int id = ch->id, stay = mnu.up == SHEET && (ch->flags & LVM_ROW_STAY) != 0;
            if (!stay) lvm_close();
            lvu_ask(mnu.ask, id);
        } else if (c == LV_EVENT_RELEASED && mnu.up == SHEET && mnu.pages > 1) {
            lv_area_t a;
            lv_obj_get_coords(o, &a);
            if (p.y >= a.y1 && p.y < a.y1 + SEG_BAR_H) flip_page(!mnu.page);
        }
    }
}

static void on_scrim(lv_event_t *e) {
    lv_event_code_t c = lv_event_get_code(e);
    if (c == LV_EVENT_COVER_CHECK) {
        if (lvu_freeze_ready(&mnu)) lvu_cover(e);
        return;
    }
    if (c == LV_EVENT_DRAW_MAIN) {
        lv_layer_t *l = lv_event_get_layer(e);
        if (!lvu_freeze_ready(&mnu))
            lvu_freeze_capture(l, &mnu, 0, LVU_H);
        else
            lvu_freeze_draw_crisp(l);
        lvu_freeze_set_scrim(mnu.scrim_opa);
        if (mnu.scrim_opa > 0) lvu_put_fill(l, 0, 0, LVU_W, LVU_H, 0x000000u, mnu.scrim_opa, 0);
        return;
    }
    if (c == LV_EVENT_CLICKED && mnu.up) dismiss();
}

/* The rows: made as the menu opens. */
static lv_obj_t *fill(lv_obj_t *parent, int x, int y, int w, int h, int opa) {
    lv_obj_t *o = lvu_box(parent, x, y, w, h);
    lv_obj_set_style_bg_color(o, lvu_rgb(lvu_pal.text), 0);
    lv_obj_set_style_bg_opa(o, (lv_opa_t)opa, 0);
    return o;
}

static lv_obj_t *make_lit(lv_obj_t *parent, int pw, int radius) {
    lv_obj_t *o = fill(parent, 6, 0, pw - 12, ROW_H - 2,
                       lvu_pal.accent ? (lvu_host.light ? 36 : LVU_LIT) : (lvu_host.light ? 18 : 22));
    lv_obj_set_style_bg_color(o, lvu_rgb(lvu_accent(lvu_pal.text)), 0);
    lv_obj_set_style_radius(o, radius, 0);
    lv_obj_set_hidden(o, 1);
    return o;
}

static void put_head(lv_obj_t *panel) {
    int lh1 = lvu_font_of(18)->line_height, lh2 = lvu_font_of(15)->line_height;
    int has_sub = mnu.head_sub[0] != 0, hy = head_y();
    int tx = mnu.has_art ? HEAD_TEXT_X : 14, tw = SHEET_W - tx - 12;
    int ty = hy + (has_sub ? 6 : (HEAD_H - lh1) / 2);
    char t1[128], t2[128];
    lv_obj_t *o;
    lvu_fit(t1, sizeof t1, mnu.head_title, 18, tw);
    o = lvu_label(panel, tx, ty, tw, 18, lvu_pal.text, LV_TEXT_ALIGN_LEFT);
    lv_label_set_text(o, t1);
    if (has_sub) {
        lvu_fit(t2, sizeof t2, mnu.head_sub, 15, tw);
        o = lvu_label(panel, tx, hy + 30 + (20 - lh2) / 2, tw, 15, lvu_pal.text2, LV_TEXT_ALIGN_LEFT);
        lv_label_set_text(o, t2);
    }
    fill(panel, 12, hy + HEAD_H - 1, SHEET_W - 24, 1, lvu_host.light ? 26 : 34);
}

/* Map a caller's 24 px icon name to its crisp 20 px bottom-sheet twin (tools/mod_icons.py SHEET_ICONS). */
static const char *sheet_icon(const char *name) {
    static const struct {
        const char *from, *to;
    } map[] = {
        {"rm_ic_next", "pod_ic_sh_next"},
        {"rm_ic_after", "pod_ic_sh_after"},
        {"rm_ic_add", "pod_ic_sh_add"},
        {"rm_ic_fav", "pod_ic_sh_fav"},
        {"rm_ic_unfav", "pod_ic_sh_unfav"},
        {"rm_ic_info", "pod_ic_sh_info"},
        {"rm_ic_pin", "pod_ic_sh_pin"},
        {"rm_ic_unpin", "pod_ic_sh_unpin"},
        {"rm_ic_pplay", "pod_ic_sh_play"},
        {"rm_ic_pshuffle", "pod_ic_sh_shuffle"},
        {"rm_ic_dl", "pod_ic_sh_dl"},
        {"rm_ic_cxdl", "pod_ic_sh_cancel"},
        {"pc_ic_speed", "pod_ic_sh_speed"},
        {"pc_ic_refresh", "pod_ic_sh_refresh"},
        {"pc_ic_select", "pod_ic_sh_select"},
        {"pc_ic_check", "pod_ic_sh_check"},
        {"pc_ic_unsub", "pod_ic_sh_unsub_red"},
        {"pc_ic_down", "pod_ic_sh_down"},
        {"pc_ic_trash", "pod_ic_sh_trash"},
        {"pc_ic_undo", "pod_ic_sh_undo"},
        {"pc_ic_import", "pod_ic_sh_import"},
        {"pod_ic_remove_red", "pod_ic_sh_remove_red"},
        {"pod_ic_trash_red", "pod_ic_sh_trash_red"},
        {"pod_ic_save", "pod_ic_sh_save"},
        {"pod_ic_order", "pod_ic_sh_order"},
        {"pod_ic_filter", "pod_ic_sh_filter"},
        {"pod_ic_play", "pod_ic_sh_play"},
        {"pod_ic_pause", "pod_ic_sh_pause"},
        {"pod_ic_cancel", "pod_ic_sh_cancel"},
        {"pod_ic_export", "pod_ic_sh_export"},
        {"pod_ic_podcasts", "pod_ic_sh_podcasts"},
        {"pod_ic_sleep", "pod_ic_sh_sleep"},
        {"pod_ic_mode", "pod_ic_sh_mode"},
        {"pod_ic_art", "pod_ic_sh_art"},
        {"pod_ic_tape", "pod_ic_sh_tape"},
        {"pod_ic_vinyl", "pod_ic_sh_vinyl"},
        {"pod_ic_vu", "pod_ic_sh_vu"},
        {"pod_ic_lyrics", "pod_ic_sh_artist"},
        {"pod_ic_vsrename", "pod_ic_sh_rename"},
        {"pod_ic_rd_add", "pod_ic_sh_rd_add"},
        {"pod_ic_rd_remove", "pod_ic_sh_rd_remove"},
        {"player_albuminfo", "pod_ic_sh_album"},
        {"player_songerinfo", "pod_ic_sh_artist"},
        {"p_abrepeat", "pod_ic_sh_ab"},
        {"%ah_nav_back", "pod_ic_sh_back"},
    };
    unsigned i;
    for (i = 0; i < sizeof map / sizeof map[0]; ++i)
        if (!lv_strcmp(name, map[i].from)) return map[i].to;
    return name;
}

static void fill_rows(lv_obj_t *parent, lvl_choice *dst, const lvl_choice *c, int n, int card, int pw, int top,
                      int gx) {
    int i, x, y, h, lh = lvu_font_of(18)->line_height, lhv = lvu_font_of(15)->line_height;
    lv_obj_t *o;
    for (i = 0, y = top; i < n; ++i, y += h) {
        const lvl_choice *k = &dst[i];
        int val, chev, right_pad = 12, y2; /* y2: where a two-line row's ROW_H of text starts */
        dst[i] = c[i];
        h = row_h(k, card), y2 = y + (h - ROW_H) / 2;
        val = !card && k->sub && (k->flags & LVM_ROW_VAL);
        chev = !card && (k->flags & LVM_ROW_CHEV);
        if (card && k->tick == 2) lvu_icon(parent, "sg_tick", VS_TICK_X, y, VS_TICK_W, h);
        if (k->icon) {
            const char *name = card ? k->icon : sheet_icon(k->icon);
            lv_obj_t *ic = lvu_icon(parent, name, gx, y, card ? VS_GLYPH : SHEET_ICON, h);
            if (!ic && name != k->icon) ic = lvu_icon(parent, k->icon, gx, y, SHEET_ICON, ROW_H);
            if (ic && k->red == 2) lv_obj_set_style_image_opa(ic, 110, 0);
        }
        if (chev) {
            lv_obj_t *ch = lvu_icon(parent, "pod_chev", pw - 22, y, 10, ROW_H);
            if (ch && k->red == 2) lv_obj_set_style_image_opa(ch, 110, 0);
            right_pad = 26;
        }
        if (val) {
            int vw = lvu_text_w(k->sub, 15) + 4;
            o = lvu_label(parent, pw - right_pad - vw, y + (ROW_H - lhv) / 2 + TEXT_DROP, vw, 15,
                          k->red == 2 ? lvu_pal.text3 : lvu_pal.text2, LV_TEXT_ALIGN_RIGHT);
            lv_label_set_text_static(o, k->sub);
            right_pad += vw + 8;
        }
        if (!card && !k->icon && k->red == 2 && !k->sub) {
            o = lvu_label(parent, 16, y + (ROW_H - lhv) / 2 + TEXT_DROP, pw - 32, 15, lvu_pal.text3,
                          LV_TEXT_ALIGN_CENTER);
            lv_label_set_text_static(o, k->label);
            if (i && k->hair) fill(parent, 12, y, pw - 24, 1, lvu_host.light ? 26 : 34);
            continue;
        }
        x = !card ? SHEET_LABEL_X : k->icon ? gx + VS_LABEL_X_GLYPH - VS_GLYPH_X : VS_LABEL_X;
        o = lvu_label(parent, x, k->sub && !val ? y2 + 3 + (20 - lh) / 2 : y + (h - lh) / 2 + TEXT_DROP,
                      LV_MAX(pw - x - right_pad, 20), 18,
                      k->red == 1   ? lvu_pal.red
                      : k->red == 2 ? lvu_pal.text3
                                    : lvu_pal.text,
                      LV_TEXT_ALIGN_LEFT);
        lv_label_set_text_static(o, k->label);
        if (k->sub && !val) {
            o = lvu_label(parent, x, y2 + 23 + (18 - lhv) / 2, pw - x - 12, 15, lvu_pal.text2, LV_TEXT_ALIGN_LEFT);
            lv_label_set_text_static(o, k->sub);
        }
        if (i && k->hair) fill(parent, 12, y, pw - 24, 1, lvu_host.light ? 26 : 34);
    }
}

/* A card's rows have a tick's room and a glyph before the word, a sheet's the glyph alone. The widest row. */
static int put_rows(lv_obj_t *panel, const lvl_choice *c, int n, int card) {
    int i, x, w = CARD_MIN, ticks = 0, gx, pw;
    int top = card ? CARD_PAD : GRAB_H + (mnu.has_head ? HEAD_H : 0);
    lv_obj_clean(panel);
    mnu.pages = 1, mnu.page = 0, mnu.page_x = 0, mnu.n2 = 0;
    mnu.pg_box = mnu.pg[0] = mnu.pg[1] = mnu.lit2 = NULL;
    for (i = 0; i < n; ++i) ticks |= c[i].tick;
    gx = !card ? 14 : ticks ? VS_GLYPH_X : VS_TICK_X; /* (a card with nothing to tick: no tick column) */
    for (i = 0; card && i < n; ++i) {
        x = c[i].icon ? gx + VS_LABEL_X_GLYPH - VS_GLYPH_X : VS_LABEL_X;
        w = LV_MAX(w, x + lvu_text_w(c[i].label, 18) + VS_LABEL_R + VS_TEXT_SLACK);
        if (c[i].sub) w = LV_MAX(w, x + lvu_text_w(c[i].sub, 15) + VS_LABEL_R + VS_TEXT_SLACK);
    }
    pw = card ? LV_MIN(w, CARD_MAX) : SHEET_W;
    mnu.lit = make_lit(panel, pw, card ? CARD_R - CARD_PAD : SHEET_R - SHEET_PAD);
    if (!card) {
        lv_obj_set_style_radius(fill(panel, (SHEET_W - 36) / 2, 5, 36, 5, 110), 3, 0);
        if (mnu.has_head) put_head(panel);
    }
    fill_rows(panel, mnu.row, c, n, card, pw, top, gx);
    mnu.n = n, mnu.h = top + (card ? CARD_PAD : SHEET_PAD);
    for (i = 0; i < n; ++i) mnu.h += row_h(&c[i], card);
    return pw;
}

static void put_pages(const lvl_choice *p0, int n0, const lvl_choice *p1, int n1) {
    int top = SEG_BAR_H + (mnu.has_head ? HEAD_H : 0), rows = LV_MAX(n0, n1), bh = rows * ROW_H;
    lv_obj_clean(mnu.sheet);
    mnu.pages = 2;
    if (mnu.has_head) put_head(mnu.sheet);
    mnu.pg_box = lvu_box(mnu.sheet, 0, top, SHEET_W, bh);
    mnu.pg[0] = lvu_box(mnu.pg_box, -mnu.page_x, 0, SHEET_W, bh);
    mnu.pg[1] = lvu_box(mnu.pg_box, SHEET_W - mnu.page_x, 0, SHEET_W, bh);
    mnu.lit = make_lit(mnu.pg[0], SHEET_W, SHEET_R - SHEET_PAD);
    mnu.lit2 = make_lit(mnu.pg[1], SHEET_W, SHEET_R - SHEET_PAD);
    fill_rows(mnu.pg[0], mnu.row, p0, n0, 0, SHEET_W, 0, 14);
    fill_rows(mnu.pg[1], mnu.row2, p1, n1, 0, SHEET_W, 0, 14);
    mnu.n = n0, mnu.n2 = n1;
    mnu.h = top + bh + SHEET_PAD;
}

void lvm_card(const lvl_choice *c, int n, int ask) {
    int w;
    mnu.pend = mnu.has_head = mnu.pend_art = mnu.has_art = 0;
    w = put_rows(mnu.card, c, LV_MIN(n, LVL_CHOICES), 1);
    lv_obj_set_width(mnu.card, w);
    lv_obj_set_x(mnu.card, CARD_X1 - w);
    open_as(CARD, ask);
}

void lvm_sheet_held(const lvl_choice *c, int n, int ask) {
    int max_n;
    mnu.has_head = mnu.pend, mnu.has_art = mnu.pend_art, mnu.pend = mnu.pend_art = 0;
    if (mnu.has_head) {
        lv_strlcpy(mnu.head_title, mnu.pend_title, sizeof mnu.head_title);
        lv_strlcpy(mnu.head_sub, mnu.pend_sub, sizeof mnu.head_sub);
    }
    max_n = (LVU_H - LVU_NAV_H - SHEET_GAP - GRAB_H - SHEET_PAD - (mnu.has_head ? HEAD_H : 0)) / ROW_H;
    put_rows(mnu.sheet, c, LV_MIN(n, max_n), 0);
    lv_obj_set_height(mnu.sheet, mnu.h);
    open_as(SHEET, ask);
}

void lvm_sheet(const lvl_choice *c, int n, int ask) {
    lvm_sheet_held(c, n, ask);
    lv_indev_wait_release(lvu_indev); /* the finger that holds the item is still down */
}

void lvm_sheet_pages(const lvl_choice *p0, int n0, const lvl_choice *p1, int n1, int ask) {
    int max_n;
    if (!p1 || n1 <= 0) {
        lvm_sheet(p0, n0, ask);
        return;
    }
    mnu.has_head = mnu.pend, mnu.has_art = mnu.pend_art, mnu.pend = mnu.pend_art = 0;
    if (mnu.has_head) {
        lv_strlcpy(mnu.head_title, mnu.pend_title, sizeof mnu.head_title);
        lv_strlcpy(mnu.head_sub, mnu.pend_sub, sizeof mnu.head_sub);
    }
    mnu.page = 0, mnu.page_x = 0;
    max_n = (LVU_H - LVU_NAV_H - SHEET_GAP - SEG_BAR_H - SHEET_PAD - (mnu.has_head ? HEAD_H : 0)) / ROW_H;
    put_pages(p0, LV_MIN(n0, max_n), p1, LV_MIN(n1, max_n));
    lv_obj_set_height(mnu.sheet, mnu.h);
    open_as(SHEET, ask);
    lv_indev_wait_release(lvu_indev);
}

void lvm_alert(const lvl_choice *c, int n, int ask) {
    int i;
    mnu.has_head = mnu.pend, mnu.has_art = 0, mnu.pend = mnu.pend_art = 0;
    if (mnu.has_head) {
        lv_strlcpy(mnu.head_title, mnu.pend_title, sizeof mnu.head_title);
        lv_strlcpy(mnu.head_sub, mnu.pend_sub, sizeof mnu.head_sub);
    }
    mnu.pages = 1, mnu.page = 0, mnu.page_x = 0, mnu.n2 = 0;
    mnu.n = LV_MIN(n, LVL_CHOICES);
    for (i = 0; i < mnu.n; ++i) mnu.row[i] = c[i];
    mnu.h = alert_by0() + mnu.n * ALERT_BTN_H + (mnu.n > 0 ? (mnu.n - 1) * ALERT_BTN_GAP : 0) + ALERT_PAD;
    lv_obj_set_pos(mnu.alert, ALERT_X, (LVU_H - mnu.h) / 2);
    lv_obj_set_size(mnu.alert, ALERT_W, mnu.h);
    open_as(ALERT, ask);
}

void lvm_sheet_refresh(const lvl_choice *p0, int n0, const lvl_choice *p1, int n1) {
    int max_n, saved_page, saved_px;
    if (mnu.up != SHEET) return;
    mnu.hit = -1;
    lvu_freeze_drop(&mnu);
    if (mnu.scrim) lv_obj_invalidate(mnu.scrim);
    if (p1 && n1 > 0) {
        saved_page = mnu.page, saved_px = mnu.page_x;
        max_n = (LVU_H - LVU_NAV_H - SHEET_GAP - SEG_BAR_H - SHEET_PAD - (mnu.has_head ? HEAD_H : 0)) / ROW_H;
        mnu.page = saved_page, mnu.page_x = saved_px;
        put_pages(p0, LV_MIN(n0, max_n), p1, LV_MIN(n1, max_n));
    } else {
        max_n = (LVU_H - LVU_NAV_H - SHEET_GAP - GRAB_H - SHEET_PAD - (mnu.has_head ? HEAD_H : 0)) / ROW_H;
        put_rows(mnu.sheet, p0, LV_MIN(n0, max_n), 0);
    }
    lv_obj_set_height(mnu.sheet, mnu.h);
    lv_obj_set_y(mnu.sheet, sheet_y());
    lv_obj_invalidate(mnu.sheet);
}

static lv_obj_t *panel(int x, int y, int w, int radius) {
    lv_obj_t *o = lvu_box(lv_screen_active(), x, y, w, 10);
    lv_obj_set_clickable(o, true);
    lv_obj_add_event_cb(o, on_panel, LV_EVENT_ALL, NULL);
    lv_obj_set_style_radius(o, radius, 0);
    lv_obj_set_hidden(o, 1);
    return o;
}

void lvm_build(void) {
    lv_memzero(&mnu, sizeof mnu);
    mnu.scrim = lvu_box(lv_screen_active(), 0, 0, LVU_W, LVU_H);
    lv_obj_set_clickable(mnu.scrim, true);
    lv_obj_set_hidden(mnu.scrim, 1);
    lv_obj_set_style_bg_opa(mnu.scrim, LV_OPA_TRANSP, 0);
    lv_obj_add_event_cb(mnu.scrim, on_scrim, LV_EVENT_ALL, NULL);
    mnu.card = panel(0, CARD_Y, CARD_MAX, CARD_R);
    mnu.sheet = panel(SHEET_X, LVU_H + SHEET_GAP, SHEET_W, SHEET_R);
    mnu.alert = panel(ALERT_X, 0, ALERT_W, ALERT_R);
}
