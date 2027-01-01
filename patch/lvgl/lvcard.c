/* The LVGL Settings / Grouped Cards view (docs/modules/lvgl.md, docs/modules/settings.md):
 *   Renders iOS-style grouped cards, animated pill switches, smooth 60 FPS capsule sliders
 *   (Brightness, Volume, Max/Boot Vol, Channel Balance, Crossfade), pickers, Hero/QR cards,
 *   progress bars, segmented controls, form fields with embedded LVGL keyboard, scrollable
 *   text readers, and extensible custom cards (Battery History, Playlist Cover, Lock Wallpaper,
 *   Equalizer response graph, vertical faders).
 */
#include "lvcore.h"

#define C_VIEW_Y LVU_NAV_H
#define C_VIEW_H (LVU_H - C_VIEW_Y)
#define C_CARD_X 10
#define C_CARD_W 300
#define C_CARD_R LVU_R_CARD
#define C_ROW_H 52
#define C_ROW2_H 60
#define C_DOT_H 44 /* a row with a small dot, as a chart card has them */
#define C_DOT 10
#define C_HDR_H 34
#define C_SLIM_CY 37 /* LVC_SL_SLIM: its bar; its label ends at C_SLIM_TAP */
#define C_SLIM_TAP 25
#define C_FINE_H 58 /* LVC_SL_FINE */
#define C_FINE_CY 40
#define C_FINE_BTN 30 /* its - / +, C_FINE_IN from the card's sides; the bar between them */
#define C_FINE_IN 14
#define C_FINE_BAR 54
#define C_FINE_DRAG 5 /* the steps a drag moves by */
#define C_RESET 14 /* its reset glyph, left of a value off the centre; the touch reaches C_RESET_IN further left */
#define C_RESET_IN 26
#define C_HOLD_MS 400 /* a held - / + starts to repeat, every C_REPEAT_MS */
#define C_REPEAT_MS 80
#define C_GAP_H 16
#define C_TEXT_PAD 12 /* above and below a text on a card */
#define C_TOP_PAD 10
#define C_BOT_PAD 24
#define C_PRESS_MS 55
#define C_SW_MS 150
#define C_SLIDE_MS 190
#define C_MAX_ITEMS 160
#define C_MAX_LINES 16

/* Custom card renderers registered by Wave 2 modules (weak/optional dispatch in lvcard.c). */
typedef void (*lvc_cust_draw_fn)(lv_layer_t *l, int x, int y, int w, int h, const lvc_item *it);
typedef int (*lvc_cust_touch_fn)(int kind, int rx, int ry, int w, int h, const lvc_item *it, int *out_sub);

static struct {
    lvc_cust_draw_fn draw;
    lvc_cust_touch_fn touch;
} c_cust[LVC_CUST_KINDS];

void lvc_register_custom(int custom_kind, lvc_cust_draw_fn draw, lvc_cust_touch_fn touch) {
    if (custom_kind > 0 && custom_kind < LVC_CUST_KINDS)
        c_cust[custom_kind].draw = draw, c_cust[custom_kind].touch = touch;
}

/* Switch animation slot (tracks up to 32 visible switches smoothly). */
#define C_SW_SLOTS 32
typedef struct {
    int idx;
    int target;
    int pos; /* 0..256 */
} c_sw_anim;

typedef struct {
    int y, h;
    unsigned char kind, card_pos; /* card_pos: 0 none, 1 top, 2 mid, 4 bot, 5 single */
    unsigned char hidden;
} c_lay;

typedef enum {
    C_BODY,
    C_INFO,
    C_EYE,
    C_DEC,
    C_ADD,
    C_VALUE,
    C_ZERO,
    C_SLIDE,
    C_CUSTOM,
    C_SEG0,
    C_SEG1,
    C_SEG2,
    C_PENDING,
    C_STEP_DOWN,
    C_STEP_UP,
    C_NONE
} c_part;

static struct {
    const lvc_model *m;
    lv_obj_t *view, *pblur, *chrome, *navbox, *rpill, *navhit;
    lvu_roll title_roll;
    unsigned roll_ms;
    lvu_nav nav[2];
    int nnav;
    lvu_scroll s;
    c_lay lay[C_MAX_ITEMS];
    int nlay, rev, content, drawn, small_opa, bar, first_off;
    /* Touch / drag state */
    int pressed;
    c_part press_part;
    unsigned char key[32], key_len, key_tag, key_mode;
    int key_id;
    int lit, x0, y0, last_x, sl_val;
    int rep; /* LVC_SL_FINE's - / +: 1 pressed, 2 repeating */
    /* A reset slider's thumb on its way to the centre: its item, from where, the time left */
    int back, back_from, back_ms;
    lvu_edge edge;
    unsigned press_at, then;
    /* Switch animations */
    c_sw_anim sw[C_SW_SLOTS];
    int nsw;
    /* Spinner presence */
    unsigned spin_at;
    int has_spin;
    /* Embedded keyboard state */
    int kb_on, kb_h;
    struct { /* an artist that comes out of a picture of the page below (lvu_host.morph) */
        int on, want, rolling, done;
        int still; /* closing with the photo scrolled away: the tile keeps its picture */
        float p, v, behind;
    } morph;
    lv_image_dsc_t photo;
} vc;

/* Palette helpers (iOS Settings grouped style in Dark, Tinted and Light) */
static int vc_area_intersect(lv_area_t *res, const lv_area_t *a, const lv_area_t *b) {
    res->x1 = LV_MAX(a->x1, b->x1);
    res->y1 = LV_MAX(a->y1, b->y1);
    res->x2 = LV_MIN(a->x2, b->x2);
    res->y2 = LV_MIN(a->y2, b->y2);
    return res->x1 <= res->x2 && res->y1 <= res->y2;
}

static unsigned c_canvas(void) { return lvu_host.light ? lvu_pal.surface : lvu_pal.bg; }
static unsigned c_card_bg(void) { return lvu_host.light ? lvu_pal.bg : lvu_pal.surface; }
static unsigned c_card_press(void) { return lvu_host.light ? lvu_pal.surface2 : lvu_pal.press; }
unsigned lvc_card_rgb(int lit) { return lit ? c_card_press() : c_card_bg(); }

static int vc_small_opa(void) {
    int at = !vc.m ? 0 : vc.m->title_at ? vc.m->title_at : vc.m->large_title ? SG_COLLAPSE : 0;
    return at ? LV_CLAMP(0, (vc.s.off - (at - 24)) * 255 / 24, 255) : 255;
}

/* The blurred photo behind the page (lvc_model.photo), and its blurred top while the page is scrolled: as a list's. */
int lvc_over_photo(void) { return vc.m && vc.m->photo && amb_bg_ready(); }
int lvc_morphing(void) { return vc.morph.on && vc.morph.p < 1.0f; }
static int vc_has_pblur(void) { return lvc_over_photo() && vc.s.off > 0 && !lvc_morphing(); }

static void vc_sync_photo(void) {
    if (vc.m && vc.m->photo)
        amb_bg_give(vc.m->photo, AL_PHOTO_D);
    else
        amb_bg_drop();
    amb_pblur_invalidate();
}

unsigned lvc_bar(void) {
    return lvc_morphing() && lvc_over_photo() && vc.morph.p < MORPH_SOLID ? lvu_morph_bar(amb_bg_top(), vc.morph.p) : 0;
}

const unsigned *lvc_bar_px(void) {
    if (lvc_morphing() && vc.morph.p < MORPH_SOLID) return NULL;
    if (vc_has_pblur() && amb_pblur_bar()) return amb_pblur_bar();
    return lvc_over_photo() ? amb_bg_bar() : NULL;
}

unsigned lvc_bar_gen(void) { return vc_has_pblur() && amb_pblur_bar() ? amb_pblur_gen() : 0; }

static const char *vc_eye_word(int show) {
    const char *w = show ? lvu_host.hide_word : lvu_host.show_word;
    return (w && *w) ? w : (show ? "Hide" : "Show");
}

static int vc_eye_x(const lvc_item *it) {
    const char *eye = vc_eye_word((it->flags & LVC_F_PASS_SHOW) != 0);
    int ew = LV_CLAMP(44, lvu_text_w(eye, 13) + 10, 72);
    return C_CARD_X + C_CARD_W - ew - 6;
}

static void vc_field_geom(const lvc_item *it, int y, int h, int *fx, int *fy, int *fw, int *fh, int *tx, int *tw,
                          int *caret_y) {
    int pass = (it->flags & LVC_F_PASS) != 0;
    int lx = C_CARD_X + 16;
    int rx = pass ? vc_eye_x(it) : (C_CARD_X + C_CARD_W - 8);
    if (it->title && *it->title) {
        int lw = lvu_text_w(it->title, 16) + 10;
        if (lw > 104) lw = 104;
        lx += lw;
    }
    *fx = lx;
    *fy = y;
    *fw = LV_MAX(rx - lx, 40);
    *fh = h;
    *tx = 2;
    *tw = LV_MAX(*fw - *tx - 38, 20);
    *caret_y = (h - 22) / 2;
}

static int vc_is_card(const lvc_item *it) {
    if (it->flags & LVC_F_HIDDEN) return 0;
    if (it->kind == LVC_ROW || it->kind == LVC_SLIDER || it->kind == LVC_BIGCARD || it->kind == LVC_FIELD ||
        it->kind == LVC_PROGRESS)
        return 1;
    if ((it->kind == LVC_CUSTOM || it->kind == LVC_TEXT) && (it->flags & LVC_F_CARD)) return 1;
    return 0;
}

#define WRAP_LINE 160

/* CJK closing punctuation that should not start a wrapped line in card notes (kinsoku). */
static int vc_closing(const char *p) {
    unsigned char a = (unsigned char)p[0], b = a ? (unsigned char)p[1] : 0, c = b ? (unsigned char)p[2] : 0;
    if (a == 0xE3 && b == 0x80)
        return c == 0x81 || c == 0x82 || c == 0x89 || c == 0x8B || c == 0x8D || c == 0x8F || c == 0x91;
    if (a == 0xEF && b == 0xBC)
        return c == 0x81 || c == 0x89 || c == 0x8C || c == 0x8E || c == 0x9A || c == 0x9B || c == 0x9F;
    return 0;
}

/* One line of wrapped text from p into buf; returns where the next one starts. */
static const char *vc_wrap_line(char buf[WRAP_LINE], const char *p, unsigned px, int max_w) {
    const char *line_start = p, *last_sp = NULL;
    int bi = 0, last_sp_bi = 0, w = 0;
    buf[0] = 0;
    while (*p && *p != '\n' && bi < WRAP_LINE - 5) {
        const char *next = p;
        unsigned char c = (unsigned char)*p;
        int clen = (c & 0x80) == 0 ? 1 : (c & 0xE0) == 0xC0 ? 2 : (c & 0xF0) == 0xE0 ? 3 : 4, prev_bi = bi;
        for (int k = 0; k < clen && *next; ++k) buf[bi++] = *next++;
        buf[bi] = 0;
        if (c == ' ') last_sp = p, last_sp_bi = prev_bi;
        w += lvu_text_w(buf + prev_bi, px);
        if (w > max_w) {
            if (last_sp && last_sp > line_start) {
                buf[last_sp_bi] = 0;
                p = last_sp + 1;
            } else if (prev_bi > 0) {
                bi = prev_bi;
                while (bi > 0 && vc_closing(p)) {
                    int back = bi - 1;
                    while (back > 0 && ((unsigned char)buf[back] & 0xC0) == 0x80) --back;
                    if (back == 0) break;
                    p -= bi - back;
                    bi = back;
                }
                buf[bi] = 0;
            } else
                p = next;
            break;
        }
        p = next;
    }
    if (*p == '\n') ++p;
    while (*p == ' ' && p != line_start) ++p;
    return p;
}

static int vc_wrap_measure(const char *text, unsigned px, int max_w, int max_lines) {
    const char *p = text;
    char buf[WRAP_LINE];
    int n = 0;
    if (!p || !*p) return 0;
    for (; *p && n < max_lines; ++n) p = vc_wrap_line(buf, p, px, max_w);
    return n > 0 ? n : 1;
}

void lvc_put_wrapped(lv_layer_t *l, const char *text, int x, int y, int w, unsigned px, int line_h, unsigned colour,
                     lv_text_align_t align, int max_lines) {
    const char *p = text;
    char buf[WRAP_LINE];
    int n;
    if (!p || !*p) return;
    for (n = 0; *p && n < max_lines; ++n) {
        p = vc_wrap_line(buf, p, px, w);
        lvu_put_text(l, buf, x, y + n * line_h, w, line_h, px, colour, align, 1);
    }
}

static int vc_item_h(const lvc_item *it) {
    if (it->flags & LVC_F_HIDDEN) return 0;
    switch (it->kind) {
    case LVC_ROW:
        if ((it->flags & LVC_F_SWATCH) && it->step) return C_DOT_H;
        if (it->flags & LVC_F_SMALL) return LVC_SMALL_H + (it->sub && *it->sub ? 14 : 0);
        /* fall through */
    case LVC_FIELD:
        return it->sub && *it->sub ? C_ROW2_H : C_ROW_H;
    case LVC_HDR:
        return it->flags & LVC_F_SMALL ? C_HDR_H - 4 : C_HDR_H;
    case LVC_GAP:
        return it->max_v > 0 ? it->max_v : C_GAP_H;
    case LVC_NOTE: {
        int w = C_CARD_W - 24;
        unsigned px = 15;
        int lh = (it->flags & LVC_F_CENTER) ? 18 : 21;
        int nl = vc_wrap_measure(it->title, px, w, 8);
        return 6 + nl * lh + 10;
    }
    case LVC_SLIDER:
        if (it->tail == LVC_SL_BRIGHT) return 54;
        if (it->tail == LVC_SL_STEPPER) return 104;
        if (it->tail == LVC_SL_VOLUME) return 168;
        if (it->tail == LVC_SL_SLIM) return C_ROW_H;
        if (it->tail == LVC_SL_FINE) return C_FINE_H;
        return (it->flags & LVC_F_TICKS) ? 98 : 76; /* LVC_SL_PLAIN */
    case LVC_HERO:
        if (it->qr && it->qr_size > 0) return 192;
        return 118 + vc_wrap_measure(it->sub, 14, C_CARD_W - 28, 4) * 18 + 14;
    case LVC_BIGCARD:
        return 60;
    case LVC_PILL:
        return 52;
    case LVC_PROGRESS:
        return 66;
    case LVC_SEG:
        return 48;
    case LVC_TEXT: {
        if (it->tail == LVC_TXT_FOOT) return 44;
        if (it->tail == LVC_TXT_BODY) {
            int top = (it->val & LVC_TXT_FIRST) ? 16 : (it->val & LVC_TXT_PARA) ? 10 : 0;
            int bot = (it->val & LVC_TXT_LAST) ? 16 : 0;
            int nl = it->sub && *it->sub ? vc_wrap_measure(it->sub, 15, C_CARD_W - 32, C_MAX_LINES) : 0;
            return top + nl * 22 + bot;
        }
        int h = 0;
        if (it->title && *it->title) h += 32;
        if (it->sub && *it->sub) {
            unsigned px = (it->flags & LVC_F_MONO) ? 15 : 18;
            int lh = (it->flags & LVC_F_MONO) ? 20 : 24;
            int card = (it->flags & LVC_F_CARD) != 0;
            int nl = vc_wrap_measure(it->sub, px, C_CARD_W - (card ? 32 : 20), C_MAX_LINES);
            h += nl * lh + (card ? 2 * C_TEXT_PAD : 10);
        }
        return h > 0 ? h : 20;
    }
    case LVC_CUSTOM:
        return it->max_v > 0 ? it->max_v : 100;
    }
    return C_ROW_H;
}

static int vc_view_h(void) { return C_VIEW_H - (vc.kb_on ? vc.kb_h : 0); }

static int vc_same_key(const lvc_item *it) {
    const unsigned char *key = it->key;
    if (it->key_tag != vc.key_tag || it->key_id != vc.key_id || it->key_mode != vc.key_mode ||
        it->key_len != vc.key_len)
        return 0;
    for (unsigned j = 0; j < vc.key_len; ++j)
        if (vc.key[j] != key[j]) return 0;
    return 1;
}

static void vc_layout(void) {
    const lvc_model *m = vc.m;
    const lvc_update_data *up_d = NULL;
    int i, n, y;
    vc.nlay = 0, vc.has_spin = 0;
    if (!m) {
        lvc_update_sync(NULL, NULL);
        vc.content = 0, vc.s.view = vc_view_h(), vc.s.end = 0;
        return;
    }
    n = m->count > C_MAX_ITEMS ? C_MAX_ITEMS : m->count;
    if (vc.pressed >= n) vc.pressed = -1, vc.lit = 0;
    y = m->large_title ? SG_TITLE_H + C_TOP_PAD : C_TOP_PAD;
    for (i = 0; i < n; ++i) {
        lvc_item it;
        lv_memzero(&it, sizeof it);
        m->item(i, &it);
        if (vc.pressed == i && !vc_same_key(&it)) vc.pressed = -1, vc.lit = 0;
        vc.lay[i].kind = it.kind;
        vc.lay[i].hidden = (it.flags & LVC_F_HIDDEN) ? 1 : 0;
        vc.lay[i].y = y;
        vc.lay[i].h = vc_item_h(&it);
        vc.lay[i].card_pos = vc_is_card(&it) ? 1 : 0;
        if (!vc.lay[i].hidden &&
            ((it.kind == LVC_ROW && (it.tail == LVC_TAIL_SPINNER || (it.tail == LVC_TAIL_WIFI && (it.val & 64)))) ||
             (it.flags & LVC_F_SPIN)))
            vc.has_spin = 1;
        if (!vc.lay[i].hidden && it.kind == LVC_CUSTOM && it.tail == LVC_CUST_UPDATE)
            up_d = (const lvc_update_data *)it.extra;
        y += vc.lay[i].h;
    }
    lvc_update_sync(up_d, vc.chrome);
    vc.nlay = n;
    /* Assign top/mid/bot/single card roles across visible card runs. */
    for (i = 0; i < n; ++i) {
        int prev_card = 0, next_card = 0, j;
        if (!vc.lay[i].card_pos) continue;
        for (j = i - 1; j >= 0; --j) {
            if (vc.lay[j].hidden) continue;
            prev_card = vc.lay[j].card_pos != 0;
            break;
        }
        for (j = i + 1; j < n; ++j) {
            if (vc.lay[j].hidden) continue;
            next_card = vc.lay[j].card_pos != 0;
            break;
        }
        vc.lay[i].card_pos = (unsigned char)((!prev_card && !next_card) ? 5 : !prev_card ? 1 : !next_card ? 4 : 2);
    }
    vc.content = y + (m->tabs ? LVU_H - MB_Y + MB_GAP : C_BOT_PAD);
    vc.s.view = vc_view_h();
    vc.s.end = LV_MAX(vc.content - vc.s.view, m->large_title ? SG_TITLE_H : 0);
    vc.s.tap_v = 0.2f;
    if (vc.s.off > vc.s.end) lvu_scroll_to(&vc.s, vc.s.end);
    if (vc.title_roll.o && m->title && lvu_roll_set(&vc.title_roll, m->title)) vc.roll_ms = 0;
    vc.rev = m->rev;
}

/* Switch animations */
static int sw_pos_for(int idx, int val, int snap) {
    int i;
    for (i = 0; i < vc.nsw; ++i)
        if (vc.sw[i].idx == idx) {
            if (snap)
                vc.sw[i].target = val ? 1 : 0, vc.sw[i].pos = val ? 256 : 0;
            else
                vc.sw[i].target = val ? 1 : 0;
            return vc.sw[i].pos;
        }
    if (vc.nsw < C_SW_SLOTS) {
        vc.sw[vc.nsw].idx = idx;
        vc.sw[vc.nsw].target = val ? 1 : 0;
        vc.sw[vc.nsw].pos = val ? 256 : 0;
        ++vc.nsw;
    }
    return val ? 256 : 0;
}

static int sw_step(unsigned dt) {
    int i, moved = 0, step = (int)(dt * 256 / C_SW_MS);
    if (step < 1) step = 1;
    for (i = 0; i < vc.nsw; ++i) {
        int want = vc.sw[i].target ? 256 : 0;
        if (vc.sw[i].pos == want) continue;
        if (vc.sw[i].pos < want)
            vc.sw[i].pos = LV_MIN(want, vc.sw[i].pos + step);
        else
            vc.sw[i].pos = LV_MAX(want, vc.sw[i].pos - step);
        moved = 1;
    }
    return moved;
}

static int sw_moving(void) {
    int i;
    for (i = 0; i < vc.nsw; ++i)
        if (vc.sw[i].pos != (vc.sw[i].target ? 256 : 0)) return 1;
    return 0;
}

/* Primitives: animated iOS switch, checkmark, chevron, spinner, Wi-Fi bars, slider, QR */
static unsigned mix_rgb(unsigned a, unsigned b, int t) {
    int r = (int)((a >> 16) & 0xFF) + ((int)((b >> 16) & 0xFF) - (int)((a >> 16) & 0xFF)) * t / 256;
    int g = (int)((a >> 8) & 0xFF) + ((int)((b >> 8) & 0xFF) - (int)((a >> 8) & 0xFF)) * t / 256;
    int bl = (int)(a & 0xFF) + ((int)(b & 0xFF) - (int)(a & 0xFF)) * t / 256;
    return ((unsigned)r << 16) | ((unsigned)g << 8) | (unsigned)bl;
}

static void put_switch(lv_layer_t *l, int x, int y, int pos, int opa) {
    const int w = 54, h = 24, r = 12, kw = 32, kh = 20, kr = 10;
    unsigned off_bg =
        lvu_host.light ? (lvu_host.tinted && lvu_pal.accent ? lvu_pal.surface2 : 0xDDDDE0) : lvu_ink(0x39393D);
    unsigned on_bg = lvu_pal.accent ? lvu_pal.accent : (lvu_host.light ? 0x262628 : 0xEEEEEC);
    unsigned off_kb = 0xFFFFFF;
    unsigned on_kb = lvu_pal.accent ? 0xFFFFFF : (lvu_host.light ? 0xFFFFFF : 0x141414);
    unsigned bg = mix_rgb(off_bg, on_bg, pos);
    unsigned kb = off_kb == on_kb ? off_kb : (pos < 128 ? off_kb : mix_rgb(off_kb, on_kb, (pos - 128) * 2));
    int kx = x + 2 + (w - kw - 4) * pos / 256;
    lvu_put_fill(l, x, y, w, h, bg, opa, r);
    lvu_put_fill(l, kx, y + 2, kw, kh, kb, opa, kr);
}

static void put_check(lv_layer_t *l, int cx, int cy, int opa) {
    const lv_image_dsc_t *ck = lvu_pic_of("pod_check");
    if (ck) {
        lvu_put_image(l, ck, cx - (int)ck->header.w / 2, cy - (int)ck->header.h / 2, 256, opa);
        return;
    }
    lv_draw_line_dsc_t d;
    lv_draw_line_dsc_init(&d);
    d.color = lvu_rgb(lvu_accent(lvu_pal.text));
    d.width = 2;
    d.opa = (lv_opa_t)opa;
    d.round_start = 1;
    d.round_end = 1;
    d.p1.x = cx - 6, d.p1.y = cy;
    d.p2.x = cx - 2, d.p2.y = cy + 5;
    lv_draw_line(l, &d);
    d.p1.x = cx - 2, d.p1.y = cy + 5;
    d.p2.x = cx + 7, d.p2.y = cy - 5;
    lv_draw_line(l, &d);
}

static void put_chevron(lv_layer_t *l, int cx, int cy, int opa) {
    const lv_image_dsc_t *g = lvu_pic_of("pod_chev");
    if (g) {
        lvu_put_image(l, g, cx - (int)g->header.w / 2, cy - (int)g->header.h / 2, 256, opa);
        return;
    }
    lv_draw_line_dsc_t d;
    lv_draw_line_dsc_init(&d);
    d.color = lvu_rgb(lvu_pal.text3);
    d.width = 2, d.opa = (lv_opa_t)opa, d.round_start = 1, d.round_end = 1;
    d.p1.x = cx - 3, d.p1.y = cy - 5, d.p2.x = cx + 3, d.p2.y = cy;
    lv_draw_line(l, &d);
    d.p1.x = cx + 3, d.p1.y = cy, d.p2.x = cx - 3, d.p2.y = cy + 5;
    lv_draw_line(l, &d);
}

static void put_wifi_tail(lv_layer_t *l, int cy, int val, int opa) {
    static const char *const sig_name[4] = {"wf_sig0", "wf_sig1", "wf_sig2", "wf_sig3"};
    int bars = val & 3, has_sig = (val >> 2) & 1, locked = (val >> 3) & 1, has_info = (val >> 4) & 1;
    const lv_image_dsc_t *g;
    if (has_info) {
        if ((g = lvu_pic_of("wf_info")) != NULL) {
            lvu_put_image(l, g, 274 + (22 - (int)g->header.w) / 2, cy - (int)g->header.h / 2, 256, opa);
        } else {
            lv_draw_arc_dsc_t a;
            lv_draw_arc_dsc_init(&a);
            a.center.x = 285, a.center.y = cy, a.radius = 10, a.width = 1;
            a.color = lvu_rgb(lvu_accent(lvu_pal.text2));
            a.opa = (lv_opa_t)opa, a.start_angle = 0, a.end_angle = 360;
            lv_draw_arc(l, &a);
            lvu_put_text(l, "i", 275, cy - 9, 20, 18, 13, lvu_accent(lvu_pal.text2), LV_TEXT_ALIGN_CENTER, 1);
        }
    }
    if (has_sig) {
        if ((g = lvu_pic_of(sig_name[bars])) != NULL) {
            lvu_put_image(l, g, 242 + (20 - (int)g->header.w) / 2, cy - (int)g->header.h / 2, 256, opa);
        } else {
            for (int b = 0; b < 3; ++b) {
                int bh = 5 + b * 4;
                unsigned col = (b < bars) ? lvu_pal.text : lvu_pal.text3;
                lvu_put_fill(l, 244 + b * 5, cy + 7 - bh, 3, bh, col, opa * (b < bars ? 220 : 90) / 255, 1);
            }
        }
    }
    if (locked) {
        if ((g = lvu_pic_of("wf_lock")) != NULL) {
            lvu_put_image(l, g, 216 + (16 - (int)g->header.w) / 2, cy - (int)g->header.h / 2, 256, opa);
        } else {
            lvu_put_fill(l, 219, cy, 9, 7, lvu_pal.text2, opa * 200 / 255, 2);
            lv_draw_arc_dsc_t a;
            lv_draw_arc_dsc_init(&a);
            a.center.x = 223, a.center.y = cy, a.radius = 3, a.width = 1;
            a.color = lvu_rgb(lvu_pal.text2);
            a.opa = (lv_opa_t)(opa * 200 / 255), a.start_angle = 180, a.end_angle = 360;
            lv_draw_arc(l, &a);
        }
    }
}

static void put_card_bg(lv_layer_t *l, int y, int h, unsigned char pos, int lit) {
    unsigned bg = lit ? c_card_press() : c_card_bg();
    int r = C_CARD_R;
    if (pos == 5) {
        lvu_put_fill(l, C_CARD_X, y, C_CARD_W, h, bg, 255, r);
    } else if (pos == 1) {
        lvu_put_fill(l, C_CARD_X, y, C_CARD_W, h, bg, 255, r);
        lvu_put_fill(l, C_CARD_X, y + h - r, C_CARD_W, r, bg, 255, 0);
    } else if (pos == 4) {
        lvu_put_fill(l, C_CARD_X, y, C_CARD_W, h, bg, 255, r);
        lvu_put_fill(l, C_CARD_X, y, C_CARD_W, r, bg, 255, 0);
    } else {
        lvu_put_fill(l, C_CARD_X, y, C_CARD_W, h, bg, 255, 0);
    }
}

static void put_slider_bar(lv_layer_t *l, int x, int y, int w, int val, int min_v, int max_v, int center, int active,
                           int opa) {
    lvu_put_slider(l, x, y, w, val, min_v, max_v, center, active, opa);
}

/* LVC_SL_FINE's reset glyph and its left; NULL (neither drawn nor touched) without the image or anything to reset. */
static const lv_image_dsc_t *c_reset(const lvc_item *it, int *x) {
    if (it->tail != LVC_SL_FINE || !(it->flags & LVC_F_CENTER) || (it->flags & LVC_F_DIM) ||
        it->val == (it->min_v + it->max_v) / 2)
        return NULL;
    *x = C_CARD_X + C_CARD_W - 16 - lvu_text_w(it->value ? it->value : "", 18) - 8 - C_RESET;
    return lvu_pic_of("pod_ic_sh_undo");
}

static void put_slider_item(lv_layer_t *l, int idx, int y, int h, const lvc_item *it, int opa) {
    int active = vc.pressed == idx && vc.press_part == C_SLIDE;
    int val = active ? vc.sl_val : it->val;
    int min_v = it->min_v, max_v = it->max_v > it->min_v ? it->max_v : 100;
    if (it->tail == LVC_SL_BRIGHT) {
        lvu_put_sun(l, C_CARD_X + 22, y + h / 2, 0, opa);
        lvu_put_sun(l, C_CARD_X + C_CARD_W - 22, y + h / 2, 1, opa);
        put_slider_bar(l, C_CARD_X + 44, y + h / 2, C_CARD_W - 88, val, min_v, max_v, 0, active, opa);
    } else if (it->tail == LVC_SL_STEPPER) {
        int dim = (it->flags & LVC_F_DIM) != 0;
        char vbuf[24];
        const char *vl = it->value && *it->value ? it->value : vbuf;
        if (!it->value || !*it->value) lv_snprintf(vbuf, sizeof vbuf, "%d", val);
        lvu_put_text(l, vl, C_CARD_X + 16, y + 10, C_CARD_W - 32, 34, 24, dim ? lvu_pal.text3 : lvu_pal.text,
                     LV_TEXT_ALIGN_CENTER, 1);
        /* - and + glass step buttons flanking slider */
        const char *lbtn = (it->flags & LVC_F_CENTER) ? "L" : "\xe2\x88\x92";
        const char *rbtn = (it->flags & LVC_F_CENTER) ? "R" : "+";
        int dec_lit = vc.pressed == idx && vc.press_part == C_DEC;
        int add_lit = vc.pressed == idx && vc.press_part == C_ADD;
        int by = y + 54;
        lvu_put_fill(l, C_CARD_X + 12, by, 36, 36, dec_lit ? lvu_pal.pill_down : lvu_pal.surface2, opa, 18);
        lvu_put_text(l, lbtn, C_CARD_X + 12, by, 36, 36, 22, lvu_pal.text, LV_TEXT_ALIGN_CENTER, 1);
        lvu_put_fill(l, C_CARD_X + C_CARD_W - 48, by, 36, 36, add_lit ? lvu_pal.pill_down : lvu_pal.surface2, opa, 18);
        lvu_put_text(l, rbtn, C_CARD_X + C_CARD_W - 48, by, 36, 36, 22, lvu_pal.text, LV_TEXT_ALIGN_CENTER, 1);
        put_slider_bar(l, C_CARD_X + 60, by + 18, C_CARD_W - 120, val, min_v, max_v, (it->flags & LVC_F_CENTER) != 0,
                       active, opa);
    } else if (it->tail == LVC_SL_VOLUME) {
        /* Original Volume card layout (168 px): 60 px bold left readout, top-right -/+ round buttons,
         * left-aligned output subtitle, full-width 276x52 capsule bar with subtle grey Max tick and
         * official pod_ci_volume / pod_vol_ink 24 px speaker icon split at the fill edge. */
        char vbuf[16];
        int bx = C_CARD_X + 12, by = y + 104, bw = C_CARD_W - 24, bh = 52;
        int dec_lit = vc.pressed == idx && vc.press_part == C_DEC;
        int add_lit = vc.pressed == idx && vc.press_part == C_ADD;
        int dec_x = C_CARD_X + 202, add_x = C_CARD_X + 252, btny = y + 27;
        int span = max_v > min_v ? max_v - min_v : 100;
        int fw = LV_CLAMP(0, val - min_v, span) * bw / span;
        unsigned track = lvu_host.light ? 0xD8D8DE : 0x3A3A3C;
        unsigned fill = lvu_accent(lvu_host.light ? 0x1C1C1E : 0xFFFFFF);
        const lv_image_dsc_t *ic_fill = lvu_pic_of("pod_vol_ink");
        const lv_image_dsc_t *ic_track = lvu_pic_of("pod_ci_volume");
        lv_snprintf(vbuf, sizeof vbuf, "%d", val);
        lvu_put_text(l, vbuf, bx, y + 12, 150, 66, 60 | LVU_BOLD, lvu_pal.text, LV_TEXT_ALIGN_LEFT, 1);
        if (it->sub && *it->sub) lvu_put_text(l, it->sub, bx, y + 78, bw, 22, 16, lvu_pal.text2, LV_TEXT_ALIGN_LEFT, 1);
        lvu_put_fill(l, dec_x, btny, 36, 36, dec_lit ? lvu_pal.pill_down : lvu_pal.surface2, opa, 18);
        lvu_put_text(l, "\xe2\x88\x92", dec_x, btny, 36, 36, 24, lvu_pal.text, LV_TEXT_ALIGN_CENTER, 1);
        lvu_put_fill(l, add_x, btny, 36, 36, add_lit ? lvu_pal.pill_down : lvu_pal.surface2, opa, 18);
        lvu_put_text(l, "+", add_x, btny, 36, 36, 24, lvu_pal.text, LV_TEXT_ALIGN_CENTER, 1);
        lvu_put_fill(l, bx, by, bw, bh, track, opa, bh / 2);
        if (fw > 0) {
            int fdraw = fw < bh ? bh : fw;
            lv_area_t old_clip = l->_clip_area, clip;
            lv_area_set(&clip, bx, by, bx + fw - 1, by + bh - 1);
            if (vc_area_intersect(&clip, &clip, &old_clip)) {
                l->_clip_area = clip;
                lvu_put_fill(l, bx, by, fdraw, bh, fill, opa, bh / 2);
                l->_clip_area = old_clip;
            }
        }
        /* Subtle grey Max volume tick mark shortened in the end caps so it stays inside the capsule outline */
        if (it->step > 0 && it->step < max_v) {
            int mx = LV_CLAMP(0, it->step * bw / span - 1, bw - 2);
            int r = bh / 2, half = r - 12, d = mx < bw - 1 - mx ? mx : bw - 1 - mx;
            int d2 = (mx + 1) < bw - 2 - mx ? (mx + 1) : bw - 2 - mx;
            if (d2 < d) d = d2;
            if (d < r) {
                int dx2 = 2 * r - (2 * d + 1), v = r * r - dx2 * dx2 / 4, ch = 0;
                while ((ch + 1) * (ch + 1) <= v) ++ch;
                if (ch - 1 < half) half = ch - 1;
            }
            if (half > 0)
                lvu_put_fill(l, bx + mx, by + r - half, 2, 2 * half, lvu_host.light ? 0x8E8E93 : 0x6A6A6E, opa, 0);
        }
        /* Official 24 px speaker icon centred 26 px from left end, split at fill edge */
        {
            int ix = bx + 26 - 12, iy = by + (bh - 24) / 2;
            lv_area_t old_clip = l->_clip_area, clip;
            if (ic_fill && fw > ix - bx) {
                lv_area_set(&clip, bx, by, bx + fw - 1, by + bh - 1);
                if (vc_area_intersect(&clip, &clip, &old_clip)) {
                    l->_clip_area = clip;
                    lvu_put_image(l, ic_fill, ix, iy, 256, opa);
                    l->_clip_area = old_clip;
                }
            }
            if (ic_track && fw < ix - bx + 24) {
                lv_area_set(&clip, bx + fw, by, bx + bw - 1, by + bh - 1);
                if (vc_area_intersect(&clip, &clip, &old_clip)) {
                    l->_clip_area = clip;
                    lvu_put_image(l, ic_track, ix, iy, 256, opa);
                    l->_clip_area = old_clip;
                }
            }
        }
    } else if (it->tail == LVC_SL_SLIM || it->tail == LVC_SL_FINE) {
        const char *v = it->value ? it->value : "";
        int rx = C_CARD_X + C_CARD_W - 16, fine = it->tail == LVC_SL_FINE, in = fine ? C_FINE_BAR : 20;
        int cy = y + (fine ? C_FINE_CY : C_SLIM_CY), dim = (it->flags & LVC_F_DIM) != 0, k;
        if (vc.lit && vc.pressed == idx && vc.press_part == C_VALUE)
            lvu_put_fill(l, C_CARD_X + 8, y + 2, C_CARD_W - 16, 23, c_card_press(), opa, 8);
        lvu_put_text(l, it->title ? it->title : "", C_CARD_X + 16, y + 3, 160, 22, 18,
                     dim ? lvu_pal.text3 : lvu_pal.text, LV_TEXT_ALIGN_LEFT, 1);
        if (active) {
            unsigned pill = lvu_accent(lvu_host.light ? 0x1C1C1E : 0xFFFFFF);
            int pw = lvu_text_w(v, 16) + 18;
            lvu_put_fill(l, rx - pw, y + 2, pw, 22, pill, opa, 11);
            lvu_put_text(l, v, rx - pw, y + 2, pw, 22, 16, lvu_on_rgb(pill), LV_TEXT_ALIGN_CENTER, 1);
        } else {
            int gx;
            const lv_image_dsc_t *g = c_reset(it, &gx);
            lvu_put_text(l, v, rx - 110, y + 3, 110, 22, 18, dim ? lvu_pal.text3 : lvu_pal.text2, LV_TEXT_ALIGN_RIGHT,
                         1);
            if (g) {
                int side = (int)g->header.w;
                if (vc.lit && vc.pressed == idx && vc.press_part == C_ZERO)
                    lvu_put_fill(l, gx - 4, y + 3, C_RESET + 8, C_RESET + 8, c_card_press(), opa, C_RESET / 2 + 4);
                lvu_put_image(l, g, gx, y + 7, C_RESET * 256 / side, opa * 170 / 255);
            }
        }
        if (vc.back_ms > 0 && vc.back == idx && !active) {
            int t = vc.back_ms * 256 / C_SLIDE_MS; /* eased out */
            val += (vc.back_from - val) * (t * t / 256) / 256;
        }
        for (k = 0; fine && k < 2; ++k) {
            int bx = C_CARD_X + (k ? C_CARD_W - C_FINE_IN - C_FINE_BTN : C_FINE_IN), by = cy - C_FINE_BTN / 2;
            int lit = vc.pressed == idx && vc.press_part == (k ? C_ADD : C_DEC);
            lvu_put_fill(l, bx, by, C_FINE_BTN, C_FINE_BTN, lit ? lvu_pal.pill_down : lvu_pal.surface2, opa,
                         C_FINE_BTN / 2);
            lvu_put_text(l, k ? "+" : "\xe2\x88\x92", bx, by, C_FINE_BTN, C_FINE_BTN, 22,
                         dim ? lvu_pal.text3 : lvu_pal.text, LV_TEXT_ALIGN_CENTER, 1);
        }
        put_slider_bar(l, C_CARD_X + in, cy, C_CARD_W - 2 * in, val, min_v, max_v, (it->flags & LVC_F_CENTER) != 0,
                       active, opa);
    } else {
        /* LVC_SL_PLAIN: title + right value + horizontal slider */
        int valtap = (it->flags & LVC_F_VALTAP) != 0;
        int vlit = valtap && vc.lit && vc.pressed == idx && vc.press_part == C_VALUE;
        if (vlit) lvu_put_fill(l, C_CARD_X + 8, y + 4, C_CARD_W - 16, 30, c_card_press(), opa, 8);
        lvu_put_text(l, it->title ? it->title : "", C_CARD_X + 16, y + 8, 160, 24, 18, lvu_pal.text, LV_TEXT_ALIGN_LEFT,
                     1);
        if (it->value && *it->value)
            lvu_put_text(l, it->value, C_CARD_X + C_CARD_W - 126, y + 8, 110, 24, 18,
                         valtap ? lvu_accent(lvu_pal.text2) : lvu_pal.text2, LV_TEXT_ALIGN_RIGHT, 1);
        put_slider_bar(l, C_CARD_X + 20, y + 50, C_CARD_W - 40, val, min_v, max_v, 0, active, opa);
        if (it->flags & LVC_F_TICKS) {
            int sx = C_CARD_X + 20, sw = C_CARD_W - 40;
            int span = max_v > min_v ? max_v - min_v : 1;
            int travel = sw > LVU_SL_W ? sw - LVU_SL_W : 1, k;
            char lo[16], hi[16];
            for (k = 0; k <= span && k <= 24; ++k) {
                int dx = sx + LVU_SL_HALF + (k * travel + span / 2) / span;
                unsigned tc = (min_v + k == val) ? lvu_accent(lvu_pal.text) : lvu_pal.text3;
                lvu_put_fill(l, dx - 1, y + 67, 3, 3, tc, opa, 1);
            }
            lv_snprintf(lo, sizeof lo, "%d s", min_v);
            lv_snprintf(hi, sizeof hi, "%d s", max_v);
            lvu_put_text(l, lo, sx, y + 74, 48, 18, 13, lvu_pal.text3, LV_TEXT_ALIGN_LEFT, 1);
            lvu_put_text(l, hi, sx + sw - 48, y + 74, 48, 18, 13, lvu_pal.text3, LV_TEXT_ALIGN_RIGHT, 1);
        }
    }
}

void lvc_put_qr(lv_layer_t *l, int cx, int cy, const unsigned char *bits, int n, int box) {
    int mod = box / (n + 4);
    if (mod < 3) mod = 3;
    int quiet = 2, side = (n + 2 * quiet) * mod;
    int x0 = cx - side / 2, y0 = cy - side / 2, r, c;
    lvu_put_fill(l, x0 - 4, y0 - 4, side + 8, side + 8, 0xFFFFFF, 255, 12);
    for (r = 0; r < n; ++r)
        for (c = 0; c < n;) {
            int i = r * n + c, run = 0;
            while (c + run < n && ((bits[(i + run) >> 3] >> (7 - ((i + run) & 7))) & 1)) ++run;
            if (run) lvu_put_fill(l, x0 + (quiet + c) * mod, y0 + (quiet + r) * mod, run * mod, mod, 0x111111, 255, 0);
            c += run ? run : 1;
        }
}

/* Main draw callback */
static void vc_put_item(lv_layer_t *l, int i, int oy, int top) {
    const lvc_model *m = vc.m;
    lvc_item it;
    int y = oy + vc.lay[i].y, h = vc.lay[i].h, opa;
    unsigned char cpos = vc.lay[i].card_pos;
    if (vc.lay[i].hidden || y + h <= top || y >= C_VIEW_Y + vc_view_h()) return;
    lv_memzero(&it, sizeof it);
    m->item(i, &it);
    opa = (it.flags & LVC_F_DIM) ? 115 : 255;

    if (cpos) {
        int lit = vc.lit && vc.pressed == i && vc.press_part == C_BODY && !(it.flags & (LVC_F_DIM | LVC_F_NOTAP)) &&
                  it.kind != LVC_SLIDER && it.kind != LVC_BIGCARD && it.kind != LVC_PROGRESS &&
                  it.tail != LVC_TAIL_SWITCH && it.tail != LVC_TAIL_STEP && it.kind != LVC_CUSTOM;
        put_card_bg(l, y, h, cpos, lit);
    }

    switch (it.kind) {
    case LVC_ROW: {
        int has_ic = (it.glyph && *it.glyph) || (it.flags & LVC_F_SWATCH);
        int dot = (it.flags & LVC_F_SWATCH) && it.step;
        int lx = C_CARD_X + (dot ? 32 : has_ic ? 48 : 16);
        int rx = C_CARD_X + C_CARD_W - 14;
        int tw, small = (it.flags & LVC_F_SMALL) != 0;
        unsigned tpx = small ? LVC_SMALL_PX : 21;
        unsigned tcol = (it.flags & LVC_F_RED)      ? lvu_pal.red
                        : (it.flags & LVC_F_ACCENT) ? lvu_accent(lvu_pal.text)
                                                    : lvu_pal.text;
        char fit[96];

        /* Leading icon or swatch */
        if (dot) {
            lvu_put_fill(l, C_CARD_X + 14, y + (h - C_DOT) / 2, C_DOT, C_DOT, it.swatch_rgb, opa, 4);
        } else if (it.flags & LVC_F_SWATCH) {
            int sy = y + h / 2;
            lvu_put_fill(l, C_CARD_X + 16, sy - 10, 20, 20, it.swatch_rgb, opa, 10);
            lv_draw_arc_dsc_t a;
            lv_draw_arc_dsc_init(&a);
            a.center.x = C_CARD_X + 26, a.center.y = sy, a.radius = 10, a.width = 1;
            a.color = lvu_rgb(lvu_pal.hair), a.opa = (lv_opa_t)opa, a.start_angle = 0, a.end_angle = 360;
            lv_draw_arc(l, &a);
        } else if (it.glyph && *it.glyph) {
            const lv_image_dsc_t *g = lvu_pic_of(it.glyph);
            if (g)
                lvu_put_image(l, g, C_CARD_X + 14 + (24 - (int)g->header.w) / 2, y + (h - (int)g->header.h) / 2, 256,
                              opa);
        }

        /* Right accessory & reserve width */
        if (it.tail == LVC_TAIL_SWITCH) {
            int pos = sw_pos_for(i, it.val, 0);
            put_switch(l, rx - 54, y + (h - 24) / 2, pos, opa);
            rx -= 64;
        } else if (it.tail == LVC_TAIL_CHECK) {
            if (it.val) put_check(l, rx - 8, y + h / 2, opa);
            rx -= 24;
        } else if (it.tail == LVC_TAIL_CHEVRON) {
            put_chevron(l, rx - 4, y + h / 2, opa);
            rx -= 18;
        } else if (it.tail == LVC_TAIL_SPINNER) {
            lvu_put_spinner(l, rx - 10, y + h / 2, 8, lvu_host.now_ms(), opa);
            rx -= 26;
        } else if (it.tail == LVC_TAIL_WIFI) {
            /* Original iOS Wi-Fi / Bluetooth column layout: left check/spinner at x=24, name at x=54, fixed right glyphs. */
            lx = 54;
            if (it.val & 64) {
                lvu_put_spinner(l, 34, y + h / 2, 7, lvu_host.now_ms(), opa);
            } else if (it.val & 32) {
                const lv_image_dsc_t *ck = lvu_pic_of("pod_check");
                if (ck)
                    lvu_put_image(l, ck, 24 + (20 - (int)ck->header.w) / 2, y + (h - (int)ck->header.h) / 2, 256, opa);
                else
                    put_check(l, 34, y + h / 2, opa);
            }
            put_wifi_tail(l, y + h / 2, it.val, opa);
            if (it.val & 4)
                rx = 212;
            else if (it.val & 16)
                rx = 266;
        } else if (it.tail == LVC_TAIL_PLUS) {
            lvu_put_text(l, "+", rx - 20, y + h / 2 - 12, 20, 24, 22, lvu_accent(lvu_pal.text2), LV_TEXT_ALIGN_CENTER,
                         1);
            rx -= 24;
        } else if (it.tail == LVC_TAIL_STEP) {
            int up_x = rx - 38, dn_x = up_x - 10 - 38, py = y + (h - 34) / 2, cy = y + h / 2;
            int dn_lit = vc.pressed == i && vc.press_part == C_STEP_DOWN,
                up_lit = vc.pressed == i && vc.press_part == C_STEP_UP;
            unsigned rest = lvu_host.light ? lvu_pal.surface2 : 0x3A3A3C;
            unsigned down = lvu_host.light ? lvu_pal.pill_down : 0x555558;
            unsigned ink = lvu_host.light ? 0x1C1C1E : 0xFFFFFF;
            lvu_put_fill(l, dn_x, py, 38, 34, dn_lit ? down : rest, opa, 17);
            lvu_put_fill(l, dn_x + 13, cy - 1, 12, 2, ink, opa, 1);
            lvu_put_fill(l, up_x, py, 38, 34, up_lit ? down : rest, opa, 17);
            lvu_put_fill(l, up_x + 13, cy - 1, 12, 2, ink, opa, 1);
            lvu_put_fill(l, up_x + 18, cy - 6, 2, 12, ink, opa, 1);
            rx = dn_x - 10;
        } else if (it.tail == LVC_TAIL_VALUE || it.tail == LVC_TAIL_INFO) {
            int chev = it.tail == LVC_TAIL_VALUE, vmax = chev ? 140 : 186, gap = chev ? 8 : 6;
            unsigned vpx = small ? LVC_SMALL_PX - 1 : 18;
            if (chev) put_chevron(l, rx - 4, y + h / 2, opa), rx -= 16;
            if (it.value && *it.value) {
                int lw = it.title ? lvu_text_w(it.title, tpx) : 0;
                int vw = lvu_text_w(it.value, vpx) + 4;
                if (!chev && (vw > vmax || lw + gap + vw > rx - lx))
                    vpx = small ? LVC_SMALL_PX - 2 : 16,
                    vw = lvu_text_w(it.value, vpx) + 4; /* both in full before the size */
                if (vw > vmax) { /* a long value: the room its title leaves, if that is more */
                    int room = rx - lx - lw - (chev ? 16 : gap);
                    if (room > vmax) vmax = room;
                }
                if (vw > vmax) vw = vmax;
                lvu_fit(fit, sizeof fit, it.value, vpx, vw);
                lvu_put_text(l, fit, rx - vw, y, vw, h, vpx, lvu_pal.text2 | ((unsigned)(255 - opa) << 24),
                             LV_TEXT_ALIGN_RIGHT, 1);
                rx -= vw + gap;
            }
        }

        tw = rx - lx;
        if (tw < 20) tw = 20;
        if (small && it.sub && *it.sub) {
            lvu_fit(fit, sizeof fit, it.title ? it.title : "", tpx, tw);
            lvu_put_text(l, fit, lx, y + 5, tw, 22, tpx, tcol | ((unsigned)(255 - opa) << 24), LV_TEXT_ALIGN_LEFT, 1);
            lvu_fit(fit, sizeof fit, it.sub, tpx - 2, tw);
            lvu_put_text(l, fit, lx, y + h - 25, tw, 20, tpx - 2, lvu_pal.text2 | ((unsigned)(255 - opa) << 24),
                         LV_TEXT_ALIGN_LEFT, 1);
        } else if (it.sub && *it.sub) {
            lvu_fit(fit, sizeof fit, it.title ? it.title : "", 20, tw);
            lvu_put_text(l, fit, lx, y + 7, tw, 24, 20, tcol | ((unsigned)(255 - opa) << 24), LV_TEXT_ALIGN_LEFT, 1);
            lvu_fit(fit, sizeof fit, it.sub, 16, tw);
            lvu_put_text(l, fit, lx, y + 33, tw, 20, 16, lvu_pal.text2 | ((unsigned)(255 - opa) << 24),
                         LV_TEXT_ALIGN_LEFT, 1);
        } else {
            lvu_fit(fit, sizeof fit, it.title ? it.title : "", tpx, tw);
            lvu_put_text(l, fit, lx, y, tw, h, tpx, tcol | ((unsigned)(255 - opa) << 24), LV_TEXT_ALIGN_LEFT, 1);
        }

        /* Hairline between adjacent card rows */
        if ((cpos == 1 || cpos == 2) && !(it.flags & LVC_F_NOSEP))
            lvu_put_fill(l, lx, y + h - 1, C_CARD_X + C_CARD_W - lx, 1, lvu_pal.hair, 255, 0);
        break;
    }

    case LVC_GAP:
        if (it.flags & LVC_F_SPIN) lvu_put_spinner(l, LVU_W / 2, y + h / 2, 12, lvu_host.now_ms(), opa);
        break;

    case LVC_HDR: {
        char fit[96];
        int hx = it.min_v ? it.min_v : C_CARD_X + 14;
        int hw = C_CARD_X + C_CARD_W - 30 - hx;
        unsigned hpx = it.flags & LVC_F_SMALL ? 16 : 18;
        lvu_fit(fit, sizeof fit, it.title ? it.title : "", hpx, hw);
        lvu_put_text(l, fit, hx, y + h - 24, hw, 22, hpx, lvu_pal.text2, LV_TEXT_ALIGN_LEFT, 1);
        if (it.flags & LVC_F_SPIN) {
            int sx = hx + lvu_text_w(fit, hpx) + 12;
            if (sx > C_CARD_X + C_CARD_W - 18) sx = C_CARD_X + C_CARD_W - 18;
            lvu_put_spinner(l, sx, y + h - 13, 6, lvu_host.now_ms(), 255);
        }
        break;
    }

    case LVC_NOTE: {
        int center = (it.flags & LVC_F_CENTER) != 0;
        unsigned col = lvc_over_photo() && lvu_host.light ? LVU_NP_SUB : lvu_pal.text2;
        lvc_put_wrapped(l, it.title, C_CARD_X + 14, y + 6, C_CARD_W - 28, 15, center ? 18 : 21, col,
                        center ? LV_TEXT_ALIGN_CENTER : LV_TEXT_ALIGN_LEFT, 8);
        break;
    }

    case LVC_SLIDER:
        put_slider_item(l, i, y, h, &it, opa);
        if ((cpos == 1 || cpos == 2) && !(it.flags & LVC_F_NOSEP))
            lvu_put_fill(l, C_CARD_X + 16, y + h - 1, C_CARD_W - 16, 1, lvu_pal.hair, 255, 0);
        break;

    case LVC_HERO:
        if (it.qr && it.qr_size > 0) {
            lvc_put_qr(l, LVU_W / 2, y + h / 2, it.qr, it.qr_size, 148);
        } else {
            int tile = 64, tx = (LVU_W - tile) / 2, ty = y + 8;
            lvu_put_fill(l, tx, ty, tile, tile, lvu_host.light ? lvu_pal.bg : lvu_pal.surface2, 255, 16);
            if (it.glyph && *it.glyph) {
                const lv_image_dsc_t *g = lvu_pic_of(it.glyph);
                if (g)
                    lvu_put_image(l, g, tx + (tile - (int)g->header.w) / 2, ty + (tile - (int)g->header.h) / 2, 256,
                                  255);
            }
            if (it.title && *it.title)
                lvu_put_text(l, it.title, C_CARD_X + 8, ty + tile + 10, C_CARD_W - 16, 30, 22, lvu_pal.text,
                             LV_TEXT_ALIGN_CENTER, 1);
            if (it.sub && *it.sub)
                lvc_put_wrapped(l, it.sub, C_CARD_X + 14, ty + tile + 42, C_CARD_W - 28, 14, 18, lvu_pal.text2,
                                LV_TEXT_ALIGN_CENTER, 4);
        }
        break;

    case LVC_BIGCARD: {
        char fit[80];
        lvu_fit(fit, sizeof fit, it.title ? it.title : "", 22, C_CARD_W - 24);
        lvu_put_text(l, fit, C_CARD_X + 12, y, C_CARD_W - 24, h, 22, lvu_pal.text, LV_TEXT_ALIGN_CENTER, 1);
        break;
    }

    case LVC_PILL: {
        int lit = vc.lit && vc.pressed == i && !(it.flags & LVC_F_DIM);
        int accent = (it.flags & LVC_F_ACCENT) != 0;
        const char *tx = it.title ? it.title : "";
        int pw = lvu_text_w(tx, 18) + 38;
        if (pw < LV_MAX(it.min_v, 120)) pw = LV_MAX(it.min_v, 120);
        if (pw > C_CARD_W) pw = C_CARD_W;
        int px = (LVU_W - pw) / 2, py = y + (h - 40) / 2;
        unsigned bg = accent ? lvu_accent(lvu_host.light ? 0x1C1C1E : 0xFFFFFF)
                             : (lit ? lvu_pal.pill_down : (lvu_host.light ? lvu_pal.bg : lvu_pal.surface2));
        unsigned fg = accent ? lvu_on_rgb(bg) : lvu_pal.text;
        lvu_put_fill(l, px, py, pw, 40, bg, lit && accent ? 200 : opa, 20);
        lvu_put_text(l, tx, px + 8, py, pw - 16, 40, 18, fg, LV_TEXT_ALIGN_CENTER, 1);
        break;
    }

    case LVC_PROGRESS: {
        int pct = LV_CLAMP(0, it.val, 1000);
        int bx = C_CARD_X + 16, bw = C_CARD_W - 32, by = y + 20, bh = 8;
        int fw = pct * bw / 1000;
        lvu_put_fill(l, bx, by, bw, bh, lvu_host.light ? lvu_pal.surface2 : 0x3A3A3C, opa, 4);
        if (fw > 0) lvu_put_fill(l, bx, by, fw, bh, lvu_accent(lvu_host.light ? 0x1C1C1E : 0xFFFFFF), opa, 4);
        if (it.sub && *it.sub) lvu_put_text(l, it.sub, bx, y + 36, bw, 22, 15, lvu_pal.text2, LV_TEXT_ALIGN_CENTER, 1);
        break;
    }

    case LVC_SEG: {
        const char *labs[3] = {it.title, it.sub, it.value};
        int n = (it.value && *it.value) ? 3 : 2;
        int sx = C_CARD_X, sy = y + 6, sw = C_CARD_W, sh = 36;
        int at = LV_CLAMP(0, it.val, n - 1);
        lvu_put_seg(l, sx, sy, sw, sh, labs, n, at);
        break;
    }

    case LVC_FIELD: {
        int active = (it.flags & LVC_F_ACTIVE) != 0;
        int pass = (it.flags & LVC_F_PASS) != 0;
        int show = (it.flags & LVC_F_PASS_SHOW) != 0;
        int fx, fy, fw, fh, tx, tw, caret_y;
        vc_field_geom(&it, y, h, &fx, &fy, &fw, &fh, &tx, &tw, &caret_y);
        if (it.title && *it.title) {
            int lw = lvu_text_w(it.title, 16) + 10;
            if (lw > 104) lw = 104;
            lvu_put_text(l, it.title, C_CARD_X + 16, y, lw, h, 16, active ? lvu_accent(lvu_pal.text) : lvu_pal.text2,
                         LV_TEXT_ALIGN_LEFT, 1);
        }
        if (active && vc.kb_on) {
            lvkb_draw_field(l, fx, fy, fw, fh, tx, tw, caret_y);
        } else {
            const char *val = it.value ? it.value : "";
            char masked[64];
            if (pass && !show && *val) {
                int n = 0;
                for (const char *p = val; *p && n < 24; ++p)
                    if (((unsigned char)*p & 0xC0) != 0x80) masked[n++] = '*';
                masked[n] = 0;
                val = masked;
            }
            if (*val) {
                char fit[80];
                lvu_fit(fit, sizeof fit, val, 18, fw - tx);
                lvu_put_text(l, fit, fx + tx, y, fw - tx, h, 18, lvu_pal.text, LV_TEXT_ALIGN_LEFT, 1);
            } else if (it.sub && *it.sub) {
                lvu_put_text(l, it.sub, fx + tx, y, fw - tx, h, 18, lvu_pal.text3, LV_TEXT_ALIGN_LEFT, 1);
            }
        }
        if (pass) {
            int ex = vc_eye_x(&it), ew = C_CARD_X + C_CARD_W - 6 - ex;
            const lv_image_dsc_t *eg = lvu_pic_of(show ? "wf_eye" : "wf_eyeoff");
            if (eg) {
                lvu_put_image(l, eg, ex + (ew - (int)eg->header.w) / 2, y + (h - (int)eg->header.h) / 2, 256, 255);
            } else {
                const char *eye = vc_eye_word(show);
                char efit[32];
                lvu_fit(efit, sizeof efit, eye, 13, ew);
                lvu_put_text(l, efit, ex, y, ew, h, 13, lvu_accent(lvu_pal.text2), LV_TEXT_ALIGN_CENTER, 1);
            }
        }
        if ((cpos == 1 || cpos == 2) && !(it.flags & LVC_F_NOSEP))
            lvu_put_fill(l, C_CARD_X + 16, y + h - 1, C_CARD_W - 16, 1, lvu_pal.hair, 255, 0);
        break;
    }

    case LVC_TEXT: {
        if (it.tail == LVC_TXT_FOOT) {
            lvu_put_fill(l, C_CARD_X + 16, y + 10, C_CARD_W - 32, 1, lvu_pal.hair, 255, 0);
            if (it.title && *it.title) {
                char fit[96];
                lvu_fit(fit, sizeof fit, it.title, 13, C_CARD_W - 32);
                lvu_put_text(l, fit, C_CARD_X + 16, y + 18, C_CARD_W - 32, 18, 13, lvu_pal.text3, LV_TEXT_ALIGN_LEFT,
                             1);
            }
            break;
        }
        if (it.tail == LVC_TXT_BODY) {
            int top = (it.val & LVC_TXT_FIRST) ? 16 : (it.val & LVC_TXT_PARA) ? 10 : 0;
            if (it.sub && *it.sub)
                lvc_put_wrapped(l, it.sub, C_CARD_X + 16, y + top, C_CARD_W - 32, 15, 22, lvu_pal.text,
                                LV_TEXT_ALIGN_LEFT, C_MAX_LINES);
            break;
        }
        int ty = y;
        if (it.title && *it.title) {
            lvu_put_text(l, it.title, C_CARD_X + 10, ty, C_CARD_W - 20, 30, 22, lvu_pal.text, LV_TEXT_ALIGN_LEFT, 1);
            ty += 32;
        }
        if (it.sub && *it.sub) {
            unsigned px = (it.flags & LVC_F_MONO) ? 15 : 18;
            int lh = (it.flags & LVC_F_MONO) ? 20 : 24;
            int card = (it.flags & LVC_F_CARD) != 0, in = card ? 16 : 10;
            lvc_put_wrapped(l, it.sub, C_CARD_X + in, ty + (card ? C_TEXT_PAD : 0), C_CARD_W - 2 * in, px, lh,
                            lvu_pal.text, LV_TEXT_ALIGN_LEFT, C_MAX_LINES);
        }
        break;
    }

    case LVC_CUSTOM:
        if (it.tail > 0 && it.tail < LVC_CUST_KINDS && c_cust[it.tail].draw)
            c_cust[it.tail].draw(l, C_CARD_X, y, C_CARD_W, h, &it);
        if (cpos && (cpos == 1 || cpos == 2) && !(it.flags & LVC_F_NOSEP))
            lvu_put_fill(l, C_CARD_X + 16, y + h - 1, C_CARD_W - 16, 1, lvu_pal.hair, 255, 0);
        break;
    }
}

static void vc_put_over(lv_layer_t *l) { /* what of the page has gone behind the status bar */
    int i;
    for (i = 0; i < vc.nlay; ++i) vc_put_item(l, i, C_VIEW_Y - vc.s.off, -LVU_OVER);
}

static void vc_on_pblur(lv_event_t *e) {
    if (vc_has_pblur())
        amb_pblur_run(lv_event_get_layer(e), LV_CLAMP(0, vc.s.off * 256 / 48, 256), lvu_pal.bg, vc_put_over);
}

/* The artist's photo at the head of the page; NULL: it has none. */
static const unsigned *vc_photo(void) {
    lvc_item it;
    if (!vc.m || !vc.nlay || vc.lay[0].hidden || vc.lay[0].kind != LVC_CUSTOM) return NULL;
    lv_memzero(&it, sizeof it);
    vc.m->item(0, &it);
    return it.tail == LVC_CUST_ARTIST && it.extra ? ((const lvc_artist_data *)it.extra)->pic : NULL;
}

#define C_TILE_OUT 0.5f /* the tile's own picture has gone by then */
static unsigned vc_tile_px[LVC_PIC_H * LVC_PIC_H];

static void vc_put_tile(lv_layer_t *l, int x, int y, int side, float p) { /* as the page below has it, over the photo */
    const lvu_morph *m = &lvu_host.morph;
    static lv_image_dsc_t d;
    int i, opa = 255 - (int)(clamp01(p / C_TILE_OUT) * 255);
    if (!m->tile || m->side != LVC_PIC_H || opa <= 0) return;
    if (m->x < 0 || m->x + LVC_PIC_H > LVU_W || m->y < 0 || m->y + LVC_PIC_H > LVU_H) return;
    for (i = 0; i < LVC_PIC_H; ++i)
        lv_memcpy(vc_tile_px + i * LVC_PIC_H, m->under + (m->y + i) * LVU_W + m->x, LVC_PIC_H * 4);
    lvu_image_dsc(&d, LVC_PIC_H, LVC_PIC_H, vc_tile_px, 0);
    lvu_put_rect_r(l, &d, x, y, side, side, 0, opa);
}

static void vc_put_photo(lv_layer_t *l) { /* on its way, over the page */
    const unsigned *px = vc_photo();
    float p = vc.morph.p;
    int x = mix_i(lvu_host.morph.x, AL_PHOTO_X, p), y = C_VIEW_Y - vc.s.off + vc.lay[0].y, opa = 255,
        side = mix_i(lvu_host.morph.side, AL_PHOTO_D, p);
    if (!px) return;
    if (vc.s.off > 0) opa = 255 - LV_MIN(vc.s.off, AL_PHOTO_D + 10) * 255 / (AL_PHOTO_D + 10);
    opa = mix_i(255, opa, p), y = mix_i(lvu_host.morph.y, y, p);
    lvu_image_dsc(&vc.photo, AL_PHOTO_D, AL_PHOTO_D, px, 1);
    if (opa > 0 && y + side > 0) lvu_put_cover(l, &vc.photo, x, y, side, opa);
    vc_put_tile(l, x, y, side, p);
}

static void vc_morph_sync(void) {
    int na = lvc_morphing() ? lvu_morph_nav(vc.morph.p, vc.morph.want) : 255;
    if (vc.chrome) lv_obj_set_style_opa(vc.chrome, (lv_opa_t)na, 0), lv_obj_set_hidden(vc.chrome, na == 0);
    lv_obj_invalidate(lv_screen_active());
}

static void vc_morph_begin(void) {
    if (!lvu_host.morph.under || lvu_host.morph.side <= 0 || !vc_photo()) return;
    vc.morph.on = vc.morph.want = 1;
    vc.morph.p = lvu_host.morph.start_open ? 1.0f : 0.0f, vc.morph.rolling = !lvu_host.morph.start_open;
    lvu_morph_accepted = 1;
    vc_morph_sync();
}

int lvc_morph_close(void) {
    if (!vc.morph.on || vc.morph.done) return 0;
    if (vc.morph.want) {
        vc.morph.want = 0, vc.morph.rolling = 1, vc.morph.behind = 0;
        vc.morph.still = vc.s.off >= vc.lay[0].y + AL_PHOTO_D;
        vc.s.coast = vc.s.down = vc.s.drag = 0;
        vc.pressed = -1, vc.lit = 0;
        vc_morph_sync();
    }
    return 1;
}

static void vc_morph_step(unsigned dt) {
    if (!vc.morph.rolling) return;
    vc.morph.rolling = !lvu_morph_spring(&vc.morph.p, &vc.morph.v, &vc.morph.behind, vc.morph.want, dt);
    vc_morph_sync();
    if (vc.morph.want || vc.morph.rolling || vc.morph.done) return;
    vc.morph.done = 1; /* (this tick still draws the page below, until the window goes) */
    lvu_morph_closed = 1;
    lvu_ask(LVU_BACK, 0);
}

static void vc_dirty(void) {
    lvc_tabs_invalidate();
    if (vc.view) lv_obj_invalidate(vc.view);
}

static void vc_on_draw(lv_event_t *e) {
    lv_layer_t *l = lv_event_get_layer(e);
    const lvc_model *m = vc.m;
    int i, oy, vh = vc_view_h(), top = vc_has_pblur() ? 0 : C_VIEW_Y, rise = 0, ground = 255;
    if (!m) return;
    if (m->tabs && !lvc_morphing() && !vc.kb_on && lvc_tabs_cache_only(l, m->tabs, vc.s.off)) {
        lvc_tabs_draw(l, m->tabs, vc.s.off);
        return;
    }

    /* Canvas */
    if (lvc_morphing()) {
        float p = vc.morph.p;
        lvu_put_under(l, lvu_host.morph.under, lvu_host.morph.x, lvu_host.morph.y,
                      vc.morph.still ? 0 : lvu_host.morph.side);
        ground = (int)(clamp01(p / MORPH_SOLID) * 255), rise = (int)((1.0f - clamp01(p)) * MORPH_RISE);
        lvu_alpha = lvu_morph_words(p);
    }
    {
        int alpha = lvu_alpha;
        lvu_alpha = 255;
        if (lvc_over_photo())
            amb_bg_draw_opa(l, ground);
        else
            lvu_put_fill(l, 0, 0, LVU_W, LVU_H, c_canvas(), ground, 0);
        lvu_alpha = alpha;
    }

    /* Clip content below navbar and above keyboard */
    {
        lv_area_t old_clip = l->_clip_area, clip;
        lv_area_set(&clip, 0, top, LVU_W - 1, C_VIEW_Y + vh - 1);
        if (vc_area_intersect(&clip, &clip, &old_clip)) {
            l->_clip_area = clip;
            oy = C_VIEW_Y - vc.s.off + rise;
            if (m->large_title && oy + SG_TITLE_H > C_VIEW_Y) {
                char fit[96];
                lvu_fit(fit, sizeof fit, m->title ? m->title : "", 32, SG_TITLE_W);
                lvu_put_text(l, fit, SG_TITLE_X, oy, SG_TITLE_W, SG_TITLE_H, 32, lvu_pal.text, LV_TEXT_ALIGN_LEFT, 1);
            }
            for (i = 0; lvu_alpha > 0 && i < vc.nlay; ++i) vc_put_item(l, i, oy, top);
            l->_clip_area = old_clip;
        }
    }

    /* Soft top fade mask below navbar so scrolling content fades smoothly behind chrome */
    if (!lvc_over_photo() && !lvc_morphing())
        lvu_put_top_fade(l, C_VIEW_Y, 20, c_canvas(), vc.s.off - (m->large_title ? SG_TITLE_H : 0), 255);

    /* Scrollbar */
    if (vc.s.end > 0) {
        int bo = lvu_scroll_bar(&vc.s);
        if (bo > 0) {
            int bh = LV_MAX(28, (vh - 8) * vh / LV_MAX(vc.content, vh));
            int by = C_VIEW_Y + 4 + (vh - bh - 8) * LV_CLAMP(0, vc.s.off, vc.s.end) / vc.s.end;
            lvu_put_fill(l, LVU_W - 5, by, 3, bh, lvu_pal.scroll, bo, 2);
        }
    }

    if (m->tabs) lvc_tabs_draw(l, m->tabs, vc.s.off);
    lvu_alpha = 255;
    if (lvc_morphing() && !vc.morph.still) vc_put_photo(l), lvu_put_morph_bar(l, vc.morph.p);

    /* Embedded LVGL keyboard at bottom */
    if (vc.kb_on) lvkb_draw(l);
}

/* Touch handling */
static int slider_val_at(const lvc_item *it, int x) {
    int sx, sw, min_v = it->min_v, max_v = it->max_v > it->min_v ? it->max_v : 100;
    if (it->tail == LVC_SL_VOLUME) {
        sx = C_CARD_X + 12, sw = C_CARD_W - 24;
    } else {
        if (it->tail == LVC_SL_BRIGHT)
            sx = C_CARD_X + 44, sw = C_CARD_W - 88;
        else if (it->tail == LVC_SL_STEPPER)
            sx = C_CARD_X + 60, sw = C_CARD_W - 120;
        else if (it->tail == LVC_SL_FINE)
            sx = C_CARD_X + C_FINE_BAR, sw = C_CARD_W - 2 * C_FINE_BAR;
        else
            sx = C_CARD_X + 20, sw = C_CARD_W - 40;
        if (sw > LVU_SL_W) sx += LVU_SL_HALF, sw -= LVU_SL_W;
    }
    int t = LV_CLAMP(0, x - sx, sw);
    if (it->tail == LVC_SL_FINE) {
        int d = C_FINE_DRAG * (it->step > 0 ? it->step : 1), n = (max_v - min_v) / d;
        return min_v + (t * n + sw / 2) / sw * d;
    }
    return min_v + (t * (max_v - min_v) + sw / 2) / sw;
}

static int item_at_y(int cy) {
    int i;
    for (i = 0; i < vc.nlay; ++i)
        if (!vc.lay[i].hidden && cy >= vc.lay[i].y && cy < vc.lay[i].y + vc.lay[i].h) return i;
    return -1;
}

static c_part vc_part(const lvc_item *it, int x, int ry) {
    if (it->flags & LVC_F_DIM) return C_NONE;
    if (it->kind == LVC_SLIDER && it->tail == LVC_SL_STEPPER && ry >= 48) {
        if (x < C_CARD_X + 54) return C_DEC;
        if (x > C_CARD_X + C_CARD_W - 54) return C_ADD;
    } else if (it->kind == LVC_SLIDER && it->tail == LVC_SL_VOLUME && ry < 94) {
        if (x >= C_CARD_X + 195 && x < C_CARD_X + 245) return C_DEC;
        if (x >= C_CARD_X + 245 && x <= C_CARD_X + C_CARD_W - 4) return C_ADD;
        return C_NONE;
    } else if (it->kind == LVC_SLIDER && it->tail == LVC_SL_FINE && ry >= C_SLIM_TAP) {
        if (x < C_CARD_X + C_FINE_BAR) return C_DEC;
        if (x >= C_CARD_X + C_CARD_W - C_FINE_BAR) return C_ADD;
    } else if (it->kind == LVC_ROW && it->tail == LVC_TAIL_STEP) {
        int up = C_CARD_X + C_CARD_W - 14 - 38, down = up - 10 - 38;
        if (x >= down - 4 && x < down + 42) return C_STEP_DOWN;
        if (x >= up - 4 && x < up + 42) return C_STEP_UP;
        return C_NONE;
    }
    if (it->kind == LVC_SLIDER) {
        int gx;
        if (ry < C_SLIM_TAP && c_reset(it, &gx) && x >= gx - C_RESET_IN && x < gx + C_RESET + 4) return C_ZERO;
        if ((it->tail == LVC_SL_PLAIN && (it->flags & LVC_F_VALTAP) && ry < 34) ||
            ((it->tail == LVC_SL_SLIM || it->tail == LVC_SL_FINE) && ry < C_SLIM_TAP))
            return it->flags & LVC_F_VALTAP ? C_VALUE : C_NONE;
        return C_PENDING;
    }
    if (it->kind == LVC_SEG && x >= C_CARD_X && x < C_CARD_X + C_CARD_W) {
        int n = (it->value && *it->value) ? 3 : 2;
        return C_SEG0 + (x - C_CARD_X) * n / C_CARD_W;
    }
    if (it->kind == LVC_ROW && it->tail == LVC_TAIL_WIFI && (it->val & 16) && x >= C_CARD_X + C_CARD_W - 44)
        return C_INFO;
    if (it->kind == LVC_FIELD && (it->flags & LVC_F_PASS) && x >= vc_eye_x(it)) return C_EYE;
    if ((it->kind == LVC_ROW && !(it->flags & LVC_F_NOTAP)) || it->kind == LVC_PILL || it->kind == LVC_FIELD ||
        (it->kind == LVC_CUSTOM && (it->flags & LVC_F_VALTAP)))
        return C_BODY;
    return C_NONE;
}

static void vc_on_touch(lv_event_t *e) {
    lv_event_code_t code = lv_event_get_code(e);
    const lvc_model *m = vc.m;
    lv_point_t p;
    int cy, idx;
    if (!m || (vc.morph.on && !vc.morph.want)) return; /* (on its way out) */
    lvu_point(&p);

    /* Forward to embedded keyboard first when visible */
    if (vc.kb_on) {
        int kh = lvkb_bar_h();
        int fx = 0, fy = 0, fw = 0, fh = 0, tx = 0, tw = 0, cy_ign = 0, has_f = 0, i;
        for (i = 0; i < vc.nlay; ++i) {
            lvc_item it;
            if (vc.lay[i].hidden || vc.lay[i].kind != LVC_FIELD) continue;
            lv_memzero(&it, sizeof it);
            m->item(i, &it);
            if (it.flags & LVC_F_ACTIVE) {
                int iy = C_VIEW_Y - vc.s.off + vc.lay[i].y;
                vc_field_geom(&it, iy, vc.lay[i].h, &fx, &fy, &fw, &fh, &tx, &tw, &cy_ign);
                has_f = 1;
                break;
            }
        }
        int in_field =
            has_f && p.y >= C_VIEW_Y && p.y < LVU_H - kh && p.x >= fx && p.x < fx + fw && p.y >= fy && p.y < fy + fh;
        if (code == LV_EVENT_PRESS_LOST) {
            lvkb_cancel();
        } else if (p.y >= LVU_H - kh || in_field || code != LV_EVENT_PRESSED) {
            int tk = code == LV_EVENT_PRESSED ? LVU_DOWN : code == LV_EVENT_PRESSING ? LVU_MOVE : LVU_UP;
            if (lvkb_touch(tk, p.x, p.y, fx, fy, fw, fh, tx, tw)) {
                vc_dirty();
                return;
            }
        }
    }

    if (m->tabs) {
        int hit = lvc_tabs_touch(code == LV_EVENT_PRESSED    ? LVU_DOWN
                                 : code == LV_EVENT_PRESSING ? LVU_MOVE
                                                             : LVU_UP,
                                 p.x, code == LV_EVENT_PRESS_LOST ? -1 : p.y, m->tabs);
        if (hit) {
            if (hit >= LVC_TABS_HIT && hit - LVC_TABS_HIT != m->tabs->at)
                lvu_ask(LVC_TAB, hit - LVC_TABS_HIT);
            else if (hit >= LVC_TABS_HIT)
                lvu_scroll_top(&vc.s);
            lvc_tabs_dirty(vc.view, m->tabs, vc.s.off);
            return;
        }
    }

    if (code == LV_EVENT_PRESSED) {
        if (p.y < C_VIEW_Y || (lvc_morphing() && vc.morph.p < MORPH_SOLID)) return;
        vc.x0 = vc.last_x = p.x, vc.y0 = p.y;
        vc.pressed = -1, vc.press_part = C_BODY, vc.lit = 0, vc.edge.state = LVU_EDGE_IDLE, vc.rep = 0;
        if (m->can_edge_pop && p.x < LVU_EDGE_W) {
            lvu_edge_press(&vc.edge, p, lvu_host.now_ms(), LVU_EDGE_RESERVED);
            return;
        }
        cy = p.y - C_VIEW_Y + vc.s.off;
        lvu_scroll_press(&vc.s, p.y);
        idx = item_at_y(cy);
        if (idx >= 0) {
            lvc_item it;
            lv_memzero(&it, sizeof it);
            m->item(idx, &it);
            if (!(it.flags & LVC_F_DIM)) {
                if (it.key_len > sizeof vc.key) return;
                vc.key_len = it.key_len, vc.key_tag = it.key_tag, vc.key_mode = it.key_mode, vc.key_id = it.key_id;
                if (it.key_len) lv_memcpy(vc.key, it.key, it.key_len);
                int ry = cy - vc.lay[idx].y;
                if (it.kind == LVC_CUSTOM && it.tail > 0 && it.tail < LVC_CUST_KINDS && c_cust[it.tail].touch) {
                    int sub = 0;
                    if (vc.s.caught) return; /* it stopped the list, no more */
                    int r = c_cust[it.tail].touch(LVU_DOWN, p.x - C_CARD_X, cy - vc.lay[idx].y, C_CARD_W, vc.lay[idx].h,
                                                  &it, &sub);
                    if (r > 0) {
                        vc.pressed = idx, vc.press_part = C_CUSTOM;
                        if (r == 2) lvu_ask(LVC_CUSTOM_TAP, (idx << 12) | (sub & 0xFFF));
                        vc_dirty();
                        return;
                    }
                }
                c_part part = vc_part(&it, p.x, ry);
                if (part == C_NONE) return;
                vc.pressed = idx, vc.press_part = part;
                if (vc.back_ms > 0 && vc.back == idx) vc.back_ms = 0, vc_dirty();
                if (part == C_DEC || part == C_ADD || part == C_STEP_DOWN || part == C_STEP_UP) {
                    vc.lit = 1;
                    if (it.kind == LVC_SLIDER && it.tail == LVC_SL_FINE) vc.rep = 1, vc.sl_val = it.val;
                    vc_dirty();
                }
                vc.press_at = lvu_host.now_ms();
            }
        }
        return;
    }

    if (vc.pressed >= 0 && vc.rep != 2 && vc.press_part != C_SLIDE && vc.press_part != C_CUSTOM &&
        (code == LV_EVENT_RELEASED || vc.press_part == C_DEC || vc.press_part == C_ADD ||
         vc.press_part == C_STEP_DOWN || vc.press_part == C_STEP_UP)) {
        lvc_item it;
        cy = p.y - C_VIEW_Y + vc.s.off;
        lv_memzero(&it, sizeof it);
        m->item(vc.pressed, &it);
        if (lvu_touch_dragged() || p.y < C_VIEW_Y || item_at_y(cy) != vc.pressed ||
            vc_part(&it, p.x, cy - vc.lay[vc.pressed].y) != vc.press_part) {
            vc.pressed = -1, vc.lit = 0;
            vc_dirty();
        }
    }

    if (code == LV_EVENT_PRESSING) {
        if (vc.edge.state) {
            lvu_edge_move(&vc.edge, p, lvu_host.now_ms());
            if (vc.edge.state == LVU_EDGE_IDLE) lvu_scroll_press(&vc.s, p.y);
            if (vc.edge.state == LVU_EDGE_DRAG && lvu_host.edge) lvu_host.edge(LV_MAX(vc.edge.dx, 0));
            return;
        }
        if (vc.pressed >= 0 && vc.rep == 2) return;
        if (vc.pressed >= 0 && vc.press_part == C_PENDING) {
            int dx = LV_ABS(p.x - vc.x0), dy = LV_ABS(p.y - vc.y0);
            if (dx >= 8 || dy >= 8) {
                if (dy > dx) {
                    vc.pressed = -1, vc.press_part = C_BODY;
                } else {
                    lvc_item it;
                    lv_memzero(&it, sizeof it);
                    m->item(vc.pressed, &it);
                    vc.press_part = C_SLIDE;
                    vc.s.down = 0, vc.s.drag = 0;
                    vc.sl_val = slider_val_at(&it, p.x);
                    lvu_ask(LVC_SLIDE, (vc.pressed << 12) | (vc.sl_val & 0xFFF));
                    vc_dirty();
                    return;
                }
            } else {
                return;
            }
        }
        if (vc.pressed >= 0 && vc.press_part == C_SLIDE) {
            lvc_item it;
            lv_memzero(&it, sizeof it);
            m->item(vc.pressed, &it);
            int nv = slider_val_at(&it, p.x);
            if (nv != vc.sl_val) {
                vc.sl_val = nv;
                lvu_ask(LVC_SLIDE, (vc.pressed << 12) | (nv & 0xFFF));
                vc_dirty();
            }
            return;
        }
        if (vc.pressed >= 0 && vc.press_part == C_CUSTOM) {
            lvc_item it;
            int sub = 0;
            lv_memzero(&it, sizeof it);
            m->item(vc.pressed, &it);
            if (it.tail > 0 && it.tail < LVC_CUST_KINDS && c_cust[it.tail].touch) {
                int r;
                cy = p.y - C_VIEW_Y + vc.s.off;
                r = c_cust[it.tail].touch(LVU_MOVE, p.x - C_CARD_X, cy - vc.lay[vc.pressed].y, C_CARD_W,
                                          vc.lay[vc.pressed].h, &it, &sub);
                if (r < 0) {
                    if (r == -2) lvu_ask(LVC_CUSTOM_TAP, (vc.pressed << 12) | (sub & 0xFFF));
                    vc.pressed = -1, vc.press_part = C_BODY;
                    lvu_scroll_move(&vc.s, p.y);
                    vc_dirty();
                    return;
                }
                if (r == 2) lvu_ask(LVC_CUSTOM_TAP, (vc.pressed << 12) | (sub & 0xFFF));
                vc_dirty();
            }
            return;
        }
        int scrolling = lvu_scroll_move(&vc.s, p.y);
        if (scrolling || lvu_touch_dragged()) {
            if (vc.lit) vc.lit = 0, vc_dirty();
            vc.pressed = -1;
            if (scrolling && vc.kb_on && lvkb_shown()) lvkb_show(0);
        }
        return;
    }

    /* Released / press lost */
    if (vc.edge.state) {
        if (vc.edge.state == LVU_EDGE_DRAG) {
            int pop = lvu_edge_release(&vc.edge, lvu_host.now_ms(), code == LV_EVENT_RELEASED);
            if (lvu_host.edge) lvu_host.edge(pop ? -2 : -1);
            if (pop) lvu_ask(LVC_BACK_POP, 0);
        } else {
            vc.edge.state = LVU_EDGE_IDLE;
        }
        return;
    }
    if (vc.pressed >= 0 && vc.press_part == C_PENDING) {
        int pi = vc.pressed, ok = !vc.s.drag && !vc.s.caught && code == LV_EVENT_RELEASED;
        lvu_scroll_release(&vc.s);
        vc.pressed = -1, vc.press_part = C_BODY;
        if (ok) {
            lvc_item it;
            lv_memzero(&it, sizeof it);
            m->item(pi, &it);
            vc.sl_val = slider_val_at(&it, p.x);
            lvu_ask(LVC_SLIDE_END, (pi << 12) | (vc.sl_val & 0xFFF));
            vc_dirty();
        }
        return;
    }
    if (vc.pressed >= 0 && vc.press_part == C_SLIDE) {
        int pi = vc.pressed, v = vc.sl_val;
        vc.pressed = -1, vc.press_part = C_BODY;
        lvu_ask(LVC_SLIDE_END, (pi << 12) | (v & 0xFFF));
        vc_dirty();
        return;
    }
    if (vc.pressed >= 0 && vc.press_part == C_CUSTOM) {
        lvc_item it;
        int pi = vc.pressed, sub = 0;
        vc.pressed = -1, vc.press_part = C_BODY;
        vc.s.down = 0, vc.s.drag = 0;
        if (vc.s.pos < 0 || vc.s.pos > (float)vc.s.end) vc.s.coast = 1; /* (pressed past an end: it springs back) */
        lv_memzero(&it, sizeof it);
        m->item(pi, &it);
        if (it.tail > 0 && it.tail < LVC_CUST_KINDS && c_cust[it.tail].touch) {
            cy = p.y - C_VIEW_Y + vc.s.off;
            if (c_cust[it.tail].touch(LVU_UP, p.x - C_CARD_X, cy - vc.lay[pi].y, C_CARD_W, vc.lay[pi].h, &it, &sub) ==
                    2 &&
                (code == LV_EVENT_RELEASED || sub == 0xFF))
                lvu_ask(LVC_CUSTOM_TAP, (pi << 12) | (sub & 0xFFF));
        }
        vc_dirty();
        return;
    }
    if (vc.pressed >= 0 && vc.rep == 2) { /* a held - / + ends as a drag does */
        int pi = vc.pressed;
        vc.pressed = -1, vc.press_part = C_BODY, vc.lit = 0, vc.rep = 0;
        lvu_ask(LVC_SLIDE_END, (pi << 12) | (vc.sl_val & 0xFFF));
        vc_dirty();
        return;
    }
    int tap = lvu_scroll_release(&vc.s) && code == LV_EVENT_RELEASED;
    int pi = vc.pressed, part = vc.press_part;
    vc.pressed = -1, vc.press_part = C_BODY;
    if (vc.lit) vc.lit = 0, vc_dirty();
    if (!tap || pi < 0) return;

    if (part == C_DEC || part == C_ADD) {
        lvc_item it;
        lv_memzero(&it, sizeof it);
        m->item(pi, &it);
        int step = it.tail == LVC_SL_VOLUME ? 1 : (it.step > 0 ? it.step : 1);
        int nv = LV_CLAMP(it.min_v, it.val + (part == C_ADD ? step : -step), it.max_v > it.min_v ? it.max_v : 100);
        lvu_ask(LVC_SLIDE_END, (pi << 12) | (nv & 0xFFF));
    } else if (part == C_ZERO) {
        lvc_item it;
        lv_memzero(&it, sizeof it);
        m->item(pi, &it);
        vc.back = pi, vc.back_from = it.val, vc.back_ms = C_SLIDE_MS;
        lvu_ask(LVC_SLIDE_END, (pi << 12) | ((it.min_v + it.max_v) / 2 & 0xFFF));
    } else if (part == C_STEP_DOWN) {
        lvu_ask(LVC_TAP, pi);
    } else if (part == C_STEP_UP) {
        lvu_ask(LVC_TAP, pi | LVC_INFO_BIT);
    } else if (part >= C_SEG0) {
        lvu_ask(LVC_SEG_ACT, (pi << 8) | (part - C_SEG0));
    } else if (part == C_INFO) {
        lvu_ask(LVC_TAP, pi | LVC_INFO_BIT);
    } else if (part == C_EYE) {
        lvu_ask(LVC_TAP, pi | LVC_EYE_BIT);
    } else if (part == C_VALUE) {
        lvu_ask(LVC_TAP, pi | LVC_VAL_BIT);
    } else {
        lvu_ask(LVC_TAP, pi);
    }
}

/* Navbar & lifecycle */
static void vc_on_nav_tap(int ask) { lvu_ask(ask, 0); }

static void vc_on_title_tap(lv_event_t *e) {
    (void)e;
    if (vc.s.off > 0) lvu_scroll_top(&vc.s);
}

static void vc_on_rpill(lv_event_t *e) {
    lv_event_code_t c = lv_event_get_code(e);
    if (c == LV_EVENT_REFR_EXT_DRAW_SIZE) {
        lv_event_set_ext_draw_size(e, 16);
        return;
    }
    if (c == LV_EVENT_DRAW_MAIN) {
        lv_obj_t *o = lv_event_get_target_obj(e);
        lv_area_t a;
        int lit = lv_obj_has_state(o, LV_STATE_PRESSED);
        const char *tx = vc.m && vc.m->right_text ? vc.m->right_text : "";
        lv_obj_get_coords(o, &a);
        lvu_put_glass(lv_event_get_layer(e), a.x1, a.y1, lv_area_get_width(&a), lv_area_get_height(&a), 18,
                      lvu_host.light ? 236 : 216, lit, 0, 10, 2, lvu_host.light ? 24 : 50);
        lvu_put_text(lv_event_get_layer(e), tx, a.x1 + 8, a.y1, lv_area_get_width(&a) - 16, lv_area_get_height(&a), 14,
                     lvu_accent(lvu_pal.text), LV_TEXT_ALIGN_CENTER, 1);
        return;
    }
    if (c == LV_EVENT_PRESSED || c == LV_EVENT_RELEASED || c == LV_EVENT_PRESS_LOST)
        lv_obj_invalidate(lv_event_get_target_obj(e));
    if (c == LV_EVENT_CLICKED) lvu_ask(LVC_RIGHT, 0);
}

static void vc_build_nav(void) {
    const lvc_model *m = vc.m;
    int tx = NAV_TITLE_X, tw = 260 - NAV_TITLE_X - 8;
    if (vc.navbox) lv_obj_delete(vc.navbox), vc.navbox = NULL;
    if (vc.rpill) lv_obj_delete(vc.rpill), vc.rpill = NULL;
    if (vc.navhit) lv_obj_delete(vc.navhit), vc.navhit = NULL;
    if (!m || !vc.chrome) return;
    vc.navbox = lvu_box(vc.chrome, 0, 0, LVU_W, LVU_NAV_H + 20);
    if (m->nav && m->nnav > 0) {
        lvu_nav_build(vc.navbox, m->nav, m->nnav, vc_on_nav_tap);
        if (m->title_end > tx + 24) tw = m->title_end - tx - 8;
    } else {
        vc.nav[0] = (lvu_nav){7, 44, LVC_BACK, "ah_nav_back", "ah_nav_back_down"};
        vc.nnav = 1;
        if (m->right_kind == 1) {
            vc.nav[1] = (lvu_nav){LVU_W - 60, 60, LVC_RIGHT, "ah_nav_np", "ah_nav_np_down"};
            vc.nnav = 2;
        }
        lvu_nav_build(vc.navbox, vc.nav, vc.nnav, vc_on_nav_tap);
        if (m->right_kind == 2 && m->right_text && *m->right_text) {
            int pw = lvu_text_w(m->right_text, 14) + 24;
            if (pw < 56) pw = 56;
            if (pw > 108) pw = 108;
            vc.rpill = lvu_box(vc.chrome, LVU_W - pw - 10, 7, pw, 36);
            lv_obj_set_clickable(vc.rpill, true);
            lv_obj_add_event_cb(vc.rpill, vc_on_rpill, LV_EVENT_ALL, NULL);
            tw = LVU_W - tx - pw - 18;
        } else if (m->right_kind == 0) {
            tw = LVU_W - tx - 14;
        }
    }
    if (vc.title_roll.o) {
        int lh = lvu_font_of(20)->line_height;
        lv_obj_set_pos(vc.title_roll.o, tx, (LVU_NAV_H - lh) / 2);
        lv_obj_set_size(vc.title_roll.o, tw, lh);
        lvu_roll_room(&vc.title_roll, tw);
        if (lvu_roll_set(&vc.title_roll, m->title ? m->title : "")) vc.roll_ms = 0;
        vc.small_opa = vc_small_opa();
        vc.title_roll.opa = vc.small_opa;
        lv_obj_move_foreground(vc.title_roll.o);
        lv_obj_invalidate(vc.title_roll.o);
    }
    vc.navhit = lvu_box(vc.chrome, tx, 0, tw, LVU_NAV_H);
    lv_obj_set_clickable(vc.navhit, true);
    lv_obj_add_event_cb(vc.navhit, vc_on_title_tap, LV_EVENT_CLICKED, NULL);
}

static void vc_sync_kb(void) {
    if (vc.m && vc.m->kb) {
        if (!vc.kb_on) lvkb_init(vc.m->kb);
        vc.kb_on = 1;
        vc.kb_h = lvkb_bar_h();
    } else {
        vc.kb_on = 0, vc.kb_h = 0;
    }
}

static void vc_build(void) {
    lv_obj_t *scr = lv_screen_active();
    int lh = lvu_font_of(20)->line_height;
    vc.view = lvu_box(scr, 0, 0, LVU_W, LVU_H);
    lv_obj_set_clickable(vc.view, true);
    lv_obj_add_event_cb(vc.view, vc_on_draw, LV_EVENT_DRAW_MAIN, NULL);
    lv_obj_add_event_cb(vc.view, vc_on_touch, LV_EVENT_PRESSED, NULL);
    lv_obj_add_event_cb(vc.view, vc_on_touch, LV_EVENT_PRESSING, NULL);
    lv_obj_add_event_cb(vc.view, vc_on_touch, LV_EVENT_RELEASED, NULL);
    lv_obj_add_event_cb(vc.view, vc_on_touch, LV_EVENT_PRESS_LOST, NULL);

    vc.pblur = lvu_box(scr, 0, 0, LVU_W, PBLUR_WIN_H);
    lv_obj_add_event_cb(vc.pblur, vc_on_pblur, LV_EVENT_DRAW_MAIN, NULL);
    vc.chrome = lvu_box(scr, 0, 0, LVU_W, LVU_NAV_H + 20);
    lvu_roll_build(&vc.title_roll, vc.chrome, NAV_TITLE_X, (LVU_NAV_H - lh) / 2, 260 - NAV_TITLE_X - 8, 20,
                   lvu_pal.text, LV_TEXT_ALIGN_LEFT);
    vc.roll_ms = 0;

    vc.pressed = -1, vc.lit = 0, vc.nsw = 0, vc.then = lvu_host.now_ms(), vc.drawn = -1, vc.bar = 0;
    vc_sync_kb();
    vc_sync_photo();
    vc_layout();
    lvu_scroll_to(
        &vc.s, LV_CLAMP(0, vc.first_off < 0 ? (vc.m && vc.m->large_title ? SG_TITLE_H : 0) : vc.first_off, vc.s.end));
    vc_build_nav();
    lvn_build();
    lvm_build();
    lvc_numpad_reset();
    vc_morph_begin();
}

/* A held - / + of LVC_SL_FINE: a step every C_REPEAT_MS; its release ends it as a drag's does. */
static int vc_repeat(unsigned now) {
    lvc_item it;
    int step, v;
    if (vc.pressed < 0 || !vc.rep || vc.s.caught) return 0;
    if (now - vc.press_at < (vc.rep == 1 ? C_HOLD_MS : C_REPEAT_MS)) return 0;
    lv_memzero(&it, sizeof it);
    vc.m->item(vc.pressed, &it);
    step = it.step > 0 ? it.step : 1;
    v = LV_CLAMP(it.min_v, vc.sl_val + (vc.press_part == C_ADD ? step : -step), it.max_v);
    vc.rep = 2, vc.press_at = now, vc.s.down = 0, vc.s.drag = 0;
    if (v == vc.sl_val) return 0;
    vc.sl_val = v;
    lvu_ask(LVC_SLIDE, (vc.pressed << 12) | (v & 0xFFF));
    return 1;
}

static void vc_step(void) {
    unsigned now = lvu_host.now_ms(), dt = now - vc.then;
    int dirty = 0, tabs_chg = 0;
    vc.then = now;
    lvn_step();
    if (!vc.m) return;
    vc_morph_step(LV_MIN(dt, 64)); /* (the screen was off, or another window was in front) */
    if (vc.m->rev != vc.rev) vc_sync_photo(), vc_layout(), lvc_tabs_invalidate(), dirty = 1;
    if (vc.kb_on) {
        int old_h = vc.kb_h;
        lvkb_step(dt);
        vc.kb_h = lvkb_bar_h();
        if (vc.kb_h != old_h) vc_layout(), lvc_tabs_invalidate(), dirty = 1;
        if (lvkb_moving()) lvc_tabs_invalidate(), dirty = 1;
    }
    lvu_scroll_step(&vc.s, dt);
    if (vc.s.off != vc.drawn) vc.drawn = vc.s.off, dirty = 1;
    if (vc.back_ms > 0) vc.back_ms -= (int)LV_MIN(dt, C_SLIDE_MS), lvc_tabs_invalidate(), dirty = 1;
    if (vc.s.off <= 0) amb_pblur_invalidate();
    if (vc.pressed >= 0 && (vc.press_part == C_BODY || vc.press_part == C_VALUE || vc.press_part == C_ZERO) &&
        !vc.lit && now - vc.press_at >= C_PRESS_MS)
        vc.lit = 1, lvc_tabs_invalidate(), dirty = 1;
    if (vc.pressed >= 0 && vc.press_part == C_BODY && vc.m->hold && lvu_scroll_holding(&vc.s) &&
        now - vc.press_at >= RM_LONG_MS && vc.m->hold(vc.pressed)) {
        lvu_ask(LVC_HOLD, vc.pressed);
        vc.pressed = -1, vc.lit = 0, vc.s.down = 0, lvc_tabs_invalidate(), dirty = 1;
    }
    if (vc_repeat(now)) lvc_tabs_invalidate(), dirty = 1;
    if (sw_step(dt)) lvc_tabs_invalidate(), dirty = 1;
    if (lvc_peq_step(dt)) lvc_tabs_invalidate(), dirty = 1;
    if (lvc_tiles_step(dt)) lvc_tabs_invalidate(), dirty = 1;
    if (vc.m->tabs) {
        tabs_chg = lvc_tabs_step(dt, vc.m->tabs, vc.s.off, vc.s.end);
        if (tabs_chg == 1) dirty = 1;
    }
    if (vc.has_spin && now - vc.spin_at >= LVU_SPIN_STEP) {
        vc.spin_at = now;
        lvu_ambient();
        dirty = 1;
    }
    {
        int opa = vc_small_opa();
        if (opa != vc.small_opa) {
            vc.small_opa = opa;
            vc.title_roll.opa = opa;
            if (vc.title_roll.o) lv_obj_invalidate(vc.title_roll.o);
        }
        if (vc.title_roll.o && vc.small_opa == 255 && vc.title_roll.len > vc.title_roll.w && !vc.s.down &&
            !vc.s.coast) {
            vc.roll_ms += dt;
            if (!lvu_roll_step(&vc.title_roll, vc.roll_ms)) vc.roll_ms = 0;
            lvu_ambient();
        }
    }
    {
        int b = lvu_scroll_bar(&vc.s);
        if (b != vc.bar) {
            vc.bar = b;
            if (!dirty && vc.view) {
                lv_area_t sb = {LVU_W - 5, C_VIEW_Y, LVU_W - 1, C_VIEW_Y + vc_view_h() - 1};
                lv_obj_invalidate_area(vc.view, &sb);
            }
        }
    }
    if (dirty && vc.view)
        lv_obj_invalidate(vc.view);
    else if (tabs_chg == 2 && vc.view)
        lvc_tabs_dirty(vc.view, vc.m->tabs, vc.s.off);
}

static int vc_moving(void) {
    return vc.morph.rolling || lvn_moving() || lvm_moving() || lvc_numpad_moving() || vc.s.drag || vc.s.coast ||
           vc.edge.state == LVU_EDGE_DRAG || sw_moving() || vc.back_ms > 0 || lvc_peq_moving() || lvc_tiles_moving() ||
           lvc_tabs_moving() || (vc.kb_on && lvkb_moving()) || vc.bar > 0 || lvc_custom_busy();
}

static void vc_player(int item, const lvn_model *m) {
    (void)item;
    lvn_show(m, NULL, NULL);
}

const lvu_view lvc_view = {vc_build, vc_step, NULL, vc_moving, NULL, vc_player, NULL};

void lvc_give(const lvc_model *m, int off) {
    amb_bg_drop();
    lv_memzero(&vc, sizeof vc);
    lvc_peq_reset();
    lvc_tabs_reset();
    vc.m = m;
    vc.first_off = off;
}

void lvc_reload(const lvc_model *m, int off, int slide_dir) {
    if (!lvu_indev || lvu_host.view != &lvc_view) return;
    if (slide_dir && lvu_host.slide) lvu_host.slide(slide_dir);
    vc.m = m;
    vc.pressed = -1, vc.lit = 0, vc.nsw = 0, vc.edge.state = LVU_EDGE_IDLE;
    if (slide_dir) vc.kb_on = 0, vc.back_ms = 0; /* another view: its own keyboard */
    vc_sync_kb();
    vc_sync_photo();
    vc_layout();
    lvu_scroll_to(&vc.s, LV_CLAMP(0, off < 0 ? (m && m->large_title ? SG_TITLE_H : 0) : off, vc.s.end));
    vc.drawn = -1;
    vc_build_nav();
    vc_dirty();
}

void lvc_redraw_box(int x, int y, int w, int h) {
    lv_area_t a = {x, y, x + w - 1, y + h - 1};
    if (vc.m && vc.m->tabs && lvc_tabs_reach(&a)) lvc_tabs_invalidate();
    if (vc.view) lv_obj_invalidate_area(vc.view, &a);
}

void lvc_redraw(void) {
    if (!lvu_indev || lvu_host.view != &lvc_view) return;
    if (vc.m && vc.m->rev != vc.rev) vc_sync_photo(), vc_layout();
    vc_dirty();
}

int lvc_off(void) { return vc.s.off; }

void lvc_scroll_to(int off) {
    if (!lvu_indev || lvu_host.view != &lvc_view) return;
    lvu_scroll_to(&vc.s, LV_CLAMP(0, off, vc.s.end));
    if (vc.view) lv_obj_invalidate(vc.view);
}

int lvc_item_near(int i, int margin) {
    int y;
    if (i < 0 || i >= vc.nlay) return 0;
    y = vc.lay[i].y - vc.s.off;
    return y + vc.lay[i].h > -margin && y < vc.s.view + margin;
}

void lvc_show_item(int i) {
    int y, h;
    if (i < 0 || i >= vc.nlay) return;
    y = vc.lay[i].y, h = vc.lay[i].h;
    if (y < vc.s.off || y + h > vc.s.off + vc.s.view) lvc_scroll_to(y - (vc.s.view - h) / 2);
}

int lvc_cell_box(int arg, lvu_morph *out) {
    lvc_item it;
    int i = arg >> 12, card = 0;
    if (!vc.m || i < 0 || i >= vc.nlay || vc.lay[i].hidden || vc.lay[i].kind != LVC_CUSTOM) return 0;
    lv_memzero(&it, sizeof it);
    vc.m->item(i, &it);
    lv_memzero(out, sizeof *out);
    if (!lvc_tiles_box(&it, arg & 0xFFF, &out->x, &out->y, &out->side, &card)) return 0;
    out->y += C_VIEW_Y - vc.s.off + vc.lay[i].y;
    if (out->x + out->side <= 0 || out->x >= LVU_W || out->y + out->side <= C_VIEW_Y || out->y >= LVU_H) return 0;
    out->tile = card, out->ground = card               ? c_card_bg()
                                    : lvc_over_photo() ? amb_bg_at(out->x + out->side / 2, out->y + out->side / 2)
                                                       : c_canvas();
    if (vc.m->tabs) lvc_tabs_box(vc.m->tabs, &out->bar_x, &out->bar_y, &out->bar_w, &out->bar_h);
    return 1;
}

int lvc_custom_busy(void) {
    return vc.pressed >= 0 && (vc.press_part == C_SLIDE || vc.press_part == C_CUSTOM || vc.rep);
}
