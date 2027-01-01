/* The LVGL side of the pages drawn by LVGL: the display, the finger, the clock, the stock font's glyphs and the timings
 * (docs/modules/lvgl.md). One page is open at a time.
 */
#include "lvcore.h"
#include "lvcc_view.h"
#include "src/core/lv_obj_event_private.h" /* lv_cover_check_info_t */
#include "src/misc/lv_area_private.h" /* lv_area_intersect */

#define TOUCHES 32
#define ACTS 32
#define TRACK 16
#define SPEED_MS 50 /* the speed of a contact is measured over this long */
#define LIFT_MS 28 /* the panel reports a release this long after the last position */
#define STILL_MS 70 /* longer: the finger stood still before it left */
#define REST_MS 120 /* a finger that went at most REST_PX in this long rested: the panel is silent then, ... */
#define REST_PX 8 /* ... and the few px it shifts as it lifts, 12 ms apart, are no speed */
#define FLICK_PX 24 /* from here on it is all speed */
#define PERF_MS 500
#define GAP_US 250000 /* a longer pause is not a late frame */
#define FONTS 24
#define PICS 128
#define GLYPHS 2048 /* a store's slots, a power of two; at most half of them are used */
#define GLYPH_SHIFT 21 /* 32 less its bits */
#define SCALED 320 /* px: the largest cover scale_square makes */
#define GLYPH_BYTES (128 * 1024) /* a store's masks */
#define SEGS 4 /* animated segmented controls tracked per page */
#define SEG_W 0.032f /* critically damped thumb spring, per ms (~180 ms settle) */

LV_FONT_DECLARE(lvu_font)

typedef struct {
    int kind, x, y;
    unsigned t;
} touch_t;

typedef struct {
    unsigned key; /* the character and the size, 0 none */
    lvu_glyph g; /* data points into the store's bits */
} glyph_t;

typedef struct {
    glyph_t *slot;
    unsigned char *bits;
    unsigned n, used;
} store_t;

static struct {
    store_t store[2]; /* persistent across LVGL page switches: new glyphs go to store[newer] */
    int newer;
    void (*release)(void *);
} gcache;

static struct {
    void *pool;
    unsigned *scaled; /* lvu_put_cover's picture, from its first use */
    lv_display_t *disp;
    lv_font_t font[FONTS];
    int fonts;
    struct {
        const char *name;
        int glyph;
        lv_image_dsc_t dsc;
    } pic[PICS];
    int pics;
    int out, x0, y0, x1, y1; /* lvu_tick's result, and the box drawn */
    struct {
        int what, arg;
    } acts[ACTS];
    int ahead, atail;
    touch_t touch[TOUCHES];
    int head, tail, down, px, py;
    touch_t track[TRACK]; /* the contact's last positions */
    int ntrack, x_down, y_down, dragged;
    unsigned t_down, t_up, last_t;
    unsigned last, last_perf;
    int was_moving, set;
    int (*bold)(unsigned ch, unsigned size, lvu_glyph *g);
    lvu_stats stats[LVU_STATS];
    lvu_stats shown; /* the last PERF_MS of motion */
    struct {
        char key[24];
        int n, target, x, y, w, h, active;
        float pos, v;
    } seg[SEGS];
    int nseg;
    unsigned seg_ms;
} core;

lvu_page lvu_host;
lvu_pal_t lvu_pal;
lv_indev_t *lvu_indev;
int lvu_h = LVU_H;

static unsigned pal_mix_rgb(unsigned a, unsigned b, unsigned pct) {
    unsigned out = 0, s;
    for (s = 0; s < 24; s += 8) out |= (((a >> s & 255) * (100 - pct) + (b >> s & 255) * pct + 50) / 100) << s;
    return out;
}

/* Native semantic palette for Dark / Tinted / Light (Apple Music light hierarchy, Apple HIG light accents). */
static void pal_init(void) {
    static const unsigned light_acc[ACC_COUNT] = {0, 0xFA233B, 0xE88500, 0x28A745, 0x0099B8, 0xAF52DE, 0xA38240};
    if (lvu_host.light) {
        int id = lvu_host.accent_id;
        unsigned acc = id > 0 && id < ACC_COUNT ? light_acc[id] : 0;
        int tint = lvu_host.tinted && acc;
        lvu_pal.bg = tint ? pal_mix_rgb(0xFFFFFF, acc, 3) : 0xFFFFFF;
        lvu_pal.surface = tint ? pal_mix_rgb(0xF2F2F7, acc, 9) : 0xF2F2F7;
        lvu_pal.surface2 = tint ? pal_mix_rgb(0xE5E5EA, acc, 12) : 0xE5E5EA;
        lvu_pal.press = acc ? pal_mix_rgb(lvu_pal.bg, acc, 14) : 0xE5E5EA;
        lvu_pal.pill_down = acc ? pal_mix_rgb(lvu_pal.surface, acc, 18) : 0xDCDCE2;
        lvu_pal.pair = tint ? pal_mix_rgb(0xDCDCE2, acc, 12) : 0xDCDCE2;
        lvu_pal.pair_down = acc ? pal_mix_rgb(lvu_pal.pair, acc, 24) : 0xC7C7CC;
        lvu_pal.hair = tint ? pal_mix_rgb(0xE5E5EA, acc, 11) : 0xE5E5EA;
        lvu_pal.text = 0x111111;
        lvu_pal.text2 = 0x6E6E73;
        lvu_pal.text3 = 0x8E8E93;
        lvu_pal.red = 0xFF3B30;
        lvu_pal.accent = acc;
        lvu_pal.rail = 0x6E6E73;
        lvu_pal.rail_disc = acc ? acc : 0x1C1C1E;
        lvu_pal.scroll = 0x000000;
    } else {
        lvu_pal.bg = lvu_host.ink(0);
        lvu_pal.surface = lvu_host.ink(0x1C1C1E);
        lvu_pal.surface2 = lvu_host.ink(0x2C2C2E);
        lvu_pal.press = lvu_host.ink(0x333334);
        lvu_pal.pill_down = lvu_host.ink(0x333335);
        lvu_pal.pair = lvu_host.ink(0x3A3A3C);
        lvu_pal.pair_down = lvu_host.ink(0x505052);
        lvu_pal.hair = lvu_host.ink(0x222222);
        lvu_pal.text = 0xFFFFFF;
        lvu_pal.text2 = 0xAAAAAA;
        lvu_pal.text3 = 0x636366;
        lvu_pal.red = 0xFF6B6B;
        lvu_pal.accent = lvu_host.accent;
        lvu_pal.rail = 0xEEEEEC;
        lvu_pal.rail_disc = lvu_host.accent ? lvu_host.accent : 0xEEEEEC;
        lvu_pal.scroll = 0xFFFFFF;
    }
}

/* r, g, b as LVGL's pixels hold b, g, r. */
unsigned lvu_ink(unsigned rgb) { return lvu_host.ink(rgb); }
unsigned lvu_accent(unsigned neutral) { return lvu_pal.accent ? lvu_pal.accent : neutral; }
unsigned lvu_on_rgb(unsigned rgb) {
    unsigned lum = ((rgb >> 16 & 255u) * 299u + (rgb >> 8 & 255u) * 587u + (rgb & 255u) * 114u) / 1000u;
    return lum >= 140u ? 0x141414u : 0xFFFFFFu;
}

lv_color_t lvu_rgb(unsigned hex) { return lv_color_make((uint8_t)hex, (uint8_t)(hex >> 8), (uint8_t)(hex >> 16)); }

void *lvu_pool(unsigned size) {
    (void)size; /* LV_MEM_SIZE, which lvu_open allocated */
    return core.pool;
}

/* The font: the stock font's own glyphs, so no second font file. A font of size n is lv_font_t.dsc. A list draws a few
 * hundred glyphs a frame and LVGL asks for each several times, so they are kept here, in two stores: when the newer is
 * full the older is emptied and takes its place, and a glyph found in the older one moves over. What is on the screen is
 * so never thrown away at once, however many characters the library has. */
static glyph_t *slot_of(const store_t *s, unsigned key) { /* its own, or the empty one it would take */
    unsigned i = (key * 2654435761u) >> GLYPH_SHIFT;
    while (s->slot[i].key && s->slot[i].key != key) i = (i + 1) & (GLYPHS - 1);
    return &s->slot[i];
}

static const lvu_glyph *glyph_of(unsigned ch, unsigned px) {
    unsigned key = ch | px << 24, n;
    store_t *s = &gcache.store[gcache.newer];
    glyph_t *t;
    lvu_glyph g;
    if (!ch || ch >= 1u << 24 || !s->slot) return NULL;
    t = slot_of(s, key);
    if (t->key) return &t->g;
    t = slot_of(&gcache.store[!gcache.newer], key);
    if (t->key)
        g = t->g;
    else if (px & LVU_BOLD ? (!core.bold || core.bold(ch, px & ~LVU_BOLD, &g)) && lvu_host.glyph(ch, px & ~LVU_BOLD, &g)
                           : lvu_host.glyph(ch, px, &g))
        return NULL;
    n = g.data ? (unsigned)(g.w * g.h) : 0;
    if (n > GLYPH_BYTES / 4) return NULL;
    if (s->n >= GLYPHS / 2 || s->used + n > GLYPH_BYTES) {
        if (t->key) return &t->g; /* (it is in the store that would go; the next new glyph makes the room) */
        gcache.newer = !gcache.newer, s = &gcache.store[gcache.newer];
        lv_memzero(s->slot, GLYPHS * sizeof *s->slot);
        s->n = s->used = 0;
    }
    t = slot_of(s, key);
    t->key = key, t->g = g;
    if (n) {
        lv_memcpy(s->bits + s->used, g.data, n);
        t->g.data = s->bits + s->used;
    }
    ++s->n, s->used += n;
    return &t->g;
}

static unsigned font_px(const lv_font_t *f) { return f->dsc ? (unsigned)(uintptr_t)f->dsc : 18; }

static bool glyph_dsc(const lv_font_t *f, lv_font_glyph_dsc_t *d, uint32_t ch, uint32_t next) {
    const lvu_glyph *g = glyph_of(ch, font_px(f));
    (void)next;
    if (!g) return false;
    d->adv_w = (uint16_t)(g->advance + 1); /* as canvas_draw_text steps */
    d->box_w = (uint16_t)g->w, d->box_h = (uint16_t)g->h;
    d->ofs_x = (int16_t)g->x, d->ofs_y = (int16_t)(-g->y - g->h);
    d->format = g->data && g->w && g->h ? LV_FONT_GLYPH_FORMAT_A8 : LV_FONT_GLYPH_FORMAT_NONE;
    d->gid.index = ch;
    return true;
}

static const void *glyph_bitmap(lv_font_glyph_dsc_t *d, lv_draw_buf_t *buf) {
    const lvu_glyph *g = glyph_of(d->gid.index, font_px(d->resolved_font));
    int y;
    if (!g || !g->data) return NULL;
    for (y = 0; y < g->h; ++y)
        lv_memcpy(buf->data + (uint32_t)y * buf->header.stride, g->data + y * g->w, (size_t)g->w);
    return buf;
}

/* (LV_FONT_DEFAULT; every label of the pages has a font of its own size) */
const lv_font_t lvu_font = {
    .get_glyph_dsc = glyph_dsc, .get_glyph_bitmap = glyph_bitmap, .line_height = 22, .base_line = 4};

const lv_font_t *lvu_font_of(unsigned px) {
    lv_font_t *f;
    int i, up, down;
    for (i = 0; i < core.fonts; ++i)
        if (font_px(&core.font[i]) == px) return &core.font[i];
    if (core.fonts == FONTS) return &lvu_font;
    f = &core.font[core.fonts++];
    lvu_host.metrics(px & ~LVU_BOLD, &up, &down);
    *f = lvu_font;
    f->line_height = up - down, f->base_line = -down;
    f->dsc = (const void *)(uintptr_t)px;
    return f;
}

void lvu_bold_font(int (*glyph)(unsigned ch, unsigned size, lvu_glyph *g)) { core.bold = glyph; }

/* One UTF-8 character and the bytes it took; a stray byte counts as itself. */
static unsigned utf8_at(const char *s, int *n) {
    const unsigned char *p = (const unsigned char *)s;
    int k = *p < 0x80 ? 1 : *p >> 5 == 6 ? 2 : *p >> 4 == 14 ? 3 : *p >> 3 == 30 ? 4 : 1, i;
    unsigned c = k == 1 ? *p : *p & (0x7fu >> k);
    for (i = 1; i < k; ++i) {
        if (p[i] >> 6 != 2) {
            k = 1, c = *p;
            break;
        }
        c = c << 6 | (p[i] & 63);
    }
    *n = k;
    return c;
}

static int char_w(unsigned ch, unsigned px) {
    const lvu_glyph *g = glyph_of(ch, px);
    return g ? g->advance + 1 : 0;
}

int lvu_text_w(const char *text, unsigned px) {
    int w = 0, n;
    for (; *text; text += n) w += char_w(utf8_at(text, &n), px);
    return w;
}

/* Keep the break classes in sync with tools/pod_wrap.py. */
static int cjk(unsigned c) {
    return (c >= 0x2e80 && c <= 0x9fff) || (c >= 0xff00 && c <= 0xffef) || c == 0x201c || c == 0x201d;
}

static int no_start(unsigned c) {
    static const unsigned short set[] = {0xff0c, 0x3002, 0x3001, 0xff01, 0xff1f, 0xff1b, 0xff1a, 0xff09,
                                         0x201d, 0x2019, 0x300b, 0x300d, 0x300f, 0x3011, 0x2026, 0x2014,
                                         ',',    '.',    '!',    '?',    ';',    ':',    ')'};
    unsigned i;
    if (c > '?' && c < 0x2014) return 0;
    for (i = 0; i < sizeof set / sizeof *set; ++i)
        if (c == set[i]) return 1;
    return 0;
}

static int no_end(unsigned c) {
    return c == 0x201c || c == 0x2018 || c == 0xff08 || c == 0x300a || c == 0x300c || c == 0x300e || c == 0x3010 ||
           c == '(';
}

static void fit_line(char *out, unsigned size, const char *text, unsigned px, int w, int wrapped) {
    int dots = char_w(0x2026, px), x = 0, n, c;
    unsigned at = 0, cut = 0; /* cut: the bytes that fit with an ellipsis after them */
    for (; *text; text += n) {
        unsigned ch = utf8_at(text, &n);
        c = char_w(ch, px);
        if (x + c > w || at + (unsigned)n + 4 > size) {
            at = cut;
            out[at++] = (char)0xe2, out[at++] = (char)0x80, out[at++] = (char)0xa6;
            break;
        }
        lv_memcpy(out + at, text, (size_t)n);
        at += (unsigned)n, x += c;
        if (x + dots <= w && (!wrapped || (ch != ' ' && !no_end(ch)))) cut = at;
    }
    out[at] = 0;
}

void lvu_fit(char *out, unsigned size, const char *text, unsigned px, int w) { fit_line(out, size, text, px, w, 0); }

/* Objects the pages are made of. */
lv_obj_t *lvu_box(lv_obj_t *parent, int x, int y, int w, int h) {
    lv_obj_t *o = lv_obj_create(parent);
    lv_obj_set_pos(o, x, y);
    lv_obj_set_size(o, w, h);
    lv_obj_set_scrollable(o, false);
    lv_obj_set_clickable(o, false);
    return o;
}

lv_obj_t *lvu_label(lv_obj_t *parent, int x, int y, int w, unsigned px, unsigned colour, lv_text_align_t align) {
    lv_obj_t *o = lv_label_create(parent);
    const lv_font_t *f = lvu_font_of(px);
    lv_obj_set_pos(o, x, y);
    lv_obj_set_size(o, w, f->line_height);
    lv_label_set_long_mode(o, LV_LABEL_LONG_MODE_CLIP);
    lv_obj_set_style_text_font(o, f, 0);
    lv_obj_set_style_text_color(o, lvu_rgb(colour), 0);
    lv_obj_set_style_text_align(o, align, 0);
    lv_label_set_text_static(o, "");
    return o;
}

void lvu_image_dsc(lv_image_dsc_t *d, int w, int h, const unsigned *px, int alpha) {
    lv_memzero(d, sizeof *d);
    d->header.magic = LV_IMAGE_HEADER_MAGIC;
    d->header.cf = alpha ? LV_COLOR_FORMAT_ARGB8888 : LV_COLOR_FORMAT_XRGB8888;
    d->header.w = (uint32_t)w & 0xffff, d->header.h = (uint32_t)h & 0xffff,
    d->header.stride = (uint32_t)(w * 4) & 0xffff;
    d->data_size = (uint32_t)(w * h * 4);
    d->data = (const uint8_t *)px;
}

static const lv_image_dsc_t *pic_find(const char *name, int glyph) {
    const lvu_pic *p;
    char buf[64];
    int i;
    for (i = 0; i < core.pics; ++i)
        if (core.pic[i].glyph == glyph && !lv_strcmp(core.pic[i].name, name)) return &core.pic[i].dsc;
    if (core.pics >= PICS) return NULL;
    if (glyph) {
        lv_snprintf(buf, sizeof buf, "%%%s", name);
        p = lvu_host.pic(buf);
    } else
        p = lvu_host.pic(name);
    if (!p) return NULL;
    core.pic[i].name = name, core.pic[i].glyph = glyph; /* (a literal) */
    lvu_image_dsc(&core.pic[i].dsc, p->w, p->h, p->px, 1);
    ++core.pics;
    return &core.pic[i].dsc;
}

const lv_image_dsc_t *lvu_pic_of(const char *name) { return pic_find(name, 0); }
const lv_image_dsc_t *lvu_glyph_of(const char *name) { return pic_find(name, 1); }

void lvu_icon_set(lv_obj_t *icon, const char *name) {
    const lv_image_dsc_t *d = icon ? lvu_pic_of(name) : NULL;
    if (d) lv_image_set_src(icon, d);
}

lv_obj_t *lvu_icon(lv_obj_t *parent, const char *name, int x, int y, int w, int h) {
    const lv_image_dsc_t *d = lvu_pic_of(name);
    lv_obj_t *o;
    if (!d) return NULL;
    o = lv_image_create(parent);
    lv_image_set_src(o, d);
    lv_obj_set_pos(o, x + (w - (int)d->header.w) / 2, y + (h - (int)d->header.h) / 2);
    return o;
}

int lvu_break(char *one, unsigned size, const char *t, unsigned px, int w) {
    int at = 0, width = 0, cut = 0, fallback = 0, n;
    unsigned prev = 0;
    while (t[at] && t[at] != '\n') {
        unsigned ch = utf8_at(t + at, &n);
        if (at && !no_end(prev) && !no_start(ch)) {
            fallback = at;
            if (prev == ' ' || ch == ' ' || cjk(prev) || cjk(ch)) cut = at;
        }
        width += char_w(ch, px);
        if ((unsigned)(at + n) >= size || (at && width > w)) break;
        at += n;
        prev = ch;
    }
    if (!t[at] || t[at] == '\n')
        cut = at;
    else if (!cut)
        cut = fallback ? fallback : at;
    at = cut;
    while (at && t[at - 1] == ' ') --at;
    lv_memcpy(one, t, (size_t)at);
    one[at] = 0;
    while (t[cut] == ' ') ++cut;
    if (t[cut] == '\n') ++cut;
    return t[cut] ? cut : 0;
}

int lvu_wrap2(char *one, char *two, unsigned size, const char *t, unsigned px, int w) {
    int cut = lvu_break(one, size, t, px, w);
    two[0] = 0;
    if (cut) fit_line(two, size, t + cut, px, w, 1);
    return cut != 0;
}

int lvu_alpha = 255;
int lvu_morph_accepted, lvu_morph_closed;

int lvu_morphed(void) { return lvu_morph_accepted; }
int lvu_morph_closing(void) { return lvu_morph_closed; }

void lvu_put_under_rect(lv_layer_t *l, const unsigned *under, int fx, int fy, int fw, int fh) {
    lv_image_dsc_t d;
    if (!under) return;
    lvu_image_dsc(&d, LVU_W, LVU_H, under, 0);
    lvu_put_image(l, &d, 0, 0, 256, 255);
    if (fw <= 0 || fh <= 0) return;
    if (under == lvu_host.morph.under && lvu_host.morph.ground)
        lvu_put_fill(l, fx, fy, fw, fh, lvu_host.morph.ground, 255, 0);
    else
        lvu_put_fill(l, fx - 1, fy - 1, fw + 2, fh + 2, lvu_pal.bg, 255, 0);
}

#define MORPH_SPRING 0.028f /* about 200 ms */

int lvu_morph_spring(float *p, float *v, float *behind, int want, unsigned dt) {
    unsigned go;
    for (go = lvu_paced(behind, dt); go; --go) {
        *v -= MORPH_SPRING * MORPH_SPRING * (*p - (float)want) + 2 * MORPH_SPRING * *v;
        *p += *v;
    }
    if (LV_ABS(*p - (float)want) >= 0.004f) return 0;
    *p = (float)want, *v = 0;
    return 1;
}

void lvu_put_morph_bar(lv_layer_t *l, float p) {
    static lv_image_dsc_t d; /* (LVGL may draw after this returns) */
    const lvu_morph *m = &lvu_host.morph;
    int opa = 255 - (int)(clamp01(p / MORPH_SOLID) * 255);
    if (!m->under || m->bar_w <= 0 || opa <= 0) return;
    lvu_image_dsc(&d, m->bar_w, m->bar_h, m->under + m->bar_y * LVU_W + m->bar_x, 0);
    d.header.stride = LVU_W * 4, d.data_size = (uint32_t)(m->bar_h * LVU_W * 4);
    lvu_put_rect_r(l, &d, m->bar_x, m->bar_y, m->bar_w, m->bar_h, m->bar_h / 2, opa);
}

int lvu_morph_words(float p) { return (int)(clamp01((p - MORPH_TEXT_FROM) / (1.0f - MORPH_TEXT_FROM)) * 255); }

int lvu_morph_nav(float p, int want) { return want ? (int)(clamp01(p / MORPH_SOLID) * 255) : lvu_morph_words(p); }

unsigned lvu_morph_bar(unsigned target, float p) {
    int k = (int)(clamp01(p / MORPH_SOLID) * 256.0f);
    unsigned base = lvu_pal.bg;
    if (!target || k <= 0) return 0;
    return (((base >> 16 & 255u) * (unsigned)(256 - k) + (target >> 16 & 255u) * (unsigned)k) >> 8) << 16 |
           (((base >> 8 & 255u) * (unsigned)(256 - k) + (target >> 8 & 255u) * (unsigned)k) >> 8) << 8 |
           (((base & 255u) * (unsigned)(256 - k) + (target & 255u) * (unsigned)k) >> 8);
}

void lvu_put_under(lv_layer_t *l, const unsigned *under, int fx, int fy, int fside) {
    lvu_put_under_rect(l, under, fx, fy, fside, fside);
}

void lvu_put_text(lv_layer_t *l, const char *t, int x, int y, int w, int h, unsigned px, unsigned colour,
                  lv_text_align_t align, int lines) {
    lv_draw_label_dsc_t d;
    lv_area_t a;
    int opa;
    if (!*t) return;
    opa = 255 - (int)(colour >> 24);
    if (lvu_alpha < 255) opa = opa * lvu_alpha / 255;
    if (opa <= 0) return;
    lv_draw_label_dsc_init(&d);
    d.text = t, d.font = lvu_font_of(px), d.color = lvu_rgb(colour), d.align = align, d.opa = (lv_opa_t)opa;
    if (lines == 1) d.flag = LV_TEXT_FLAG_EXPAND, y += (h - d.font->line_height) / 2, h = d.font->line_height;
    d.text_local = 1; /* (LVGL may draw after this returns) */
    a.x1 = x, a.y1 = y, a.x2 = x + w - 1, a.y2 = y + h - 1;
    lv_draw_label(l, &d, &a);
}

#define ROLL_REST 2500 /* ms at the start of a round */
#define ROLL_RAMP 1000 /* ms to its full speed, and from it */
#define ROLL_SPEED 30 /* px a second: one in two frames of the panel */
#define ROLL_GAP 40
#define ROLL_FADE 12

static void roll_put(lv_layer_t *l, const lvu_roll *r, int x0, int y0, int h, unsigned colour, int base_opa, int from,
                     int to, int opa) {
    lv_area_t was = l->_clip_area, c = {x0 + from, y0, x0 + to - 1, y0 + h - 1};
    int x = x0 - r->off, n = r->len + ROLL_GAP;
    unsigned ink = colour | (unsigned)(255 - opa * base_opa / 255) << 24;
    if (lv_area_intersect(&l->_clip_area, &was, &c)) {
        lvu_put_text(l, r->text, x, y0, r->len, h, r->px, ink, LV_TEXT_ALIGN_LEFT, 1);
        if (n - r->off < r->w) lvu_put_text(l, r->text, x + n, y0, r->len, h, r->px, ink, LV_TEXT_ALIGN_LEFT, 1);
    }
    l->_clip_area = was;
}

void lvu_roll_draw(lv_layer_t *l, const lvu_roll *r, int x, int y, int h, unsigned colour, int opa) {
    int i, end = LV_MIN(LV_MIN(r->off, r->len + ROLL_GAP - r->off), ROLL_FADE); /* whole at its start */
    if (opa <= 0 || !r->text[0]) return;
    if (r->len <= r->w) {
        lvu_put_text(l, r->text, x, y, r->w, h, r->px, colour | (unsigned)(255 - opa) << 24, r->align, 1);
        return;
    }
    roll_put(l, r, x, y, h, colour, opa, end ? ROLL_FADE : 0, r->w - ROLL_FADE, 255);
    for (i = 0; i < ROLL_FADE; i += 2) {
        int op = (i + 1) * 255 / ROLL_FADE;
        if (end) roll_put(l, r, x, y, h, colour, opa, i, i + 2, 255 - (255 - op) * end / ROLL_FADE);
        roll_put(l, r, x, y, h, colour, opa, r->w - i - 2, r->w - i, op);
    }
}

static void roll_draw(lv_event_t *e) {
    const lvu_roll *r = lv_event_get_user_data(e);
    lv_area_t a;
    lv_obj_get_coords(r->o, &a);
    lvu_roll_draw(lv_event_get_layer(e), r, a.x1, a.y1, lv_area_get_height(&a), r->colour, r->opa);
}

void lvu_roll_build(lvu_roll *r, lv_obj_t *parent, int x, int y, int w, unsigned px, unsigned colour,
                    lv_text_align_t a) {
    lv_memzero(r, sizeof *r);
    r->o = lvu_box(parent, x, y, w, lvu_font_of(px)->line_height);
    r->w = w, r->px = px, r->colour = colour, r->opa = 255, r->align = a;
    lv_obj_add_event_cb(r->o, roll_draw, LV_EVENT_DRAW_MAIN, r);
}

void lvu_roll_room(lvu_roll *r, int w) {
    r->w = w, r->off = 0;
    if (r->o) lv_obj_set_width(r->o, w);
}

int lvu_roll_set(lvu_roll *r, const char *text) {
    if (!lv_strcmp(r->text, text)) return 0;
    lv_strlcpy(r->text, text, sizeof r->text);
    r->len = lvu_text_w(r->text, r->px), r->off = 0;
    if (r->o) lv_obj_invalidate(r->o);
    return 1;
}

/* px gone t ms after a start: the speed goes up along a smoothstep. */
static float roll_way(float t) {
    float u = LV_MIN(t / ROLL_RAMP, 1.0f), full = (float)ROLL_SPEED / 1000;
    return full * (ROLL_RAMP * u * u * u * (1 - u / 2) + LV_MAX(t - ROLL_RAMP, 0.0f));
}

int lvu_roll_step(lvu_roll *r, unsigned ms) {
    float way = (float)(r->len + ROLL_GAP), all = way * 1000 / ROLL_SPEED + ROLL_RAMP, t = (float)ms - ROLL_REST;
    int on = r->len > r->w && t < all, off = 0;
    if (on && t > 0) off = (int)(t < all / 2 ? roll_way(t) : way - roll_way(all - t));
    if (off != r->off) {
        r->off = off;
        if (r->o) lv_obj_invalidate(r->o);
    }
    return on;
}

void lvu_put_fill(lv_layer_t *l, int x, int y, int w, int h, unsigned colour, int opa, int radius) {
    lv_draw_rect_dsc_t d;
    lv_area_t a;
    if (lvu_alpha < 255) opa = opa * lvu_alpha / 255;
    if (opa <= 0) return;
    lv_draw_rect_dsc_init(&d);
    d.bg_color = lvu_rgb(colour), d.bg_opa = (lv_opa_t)opa, d.radius = radius;
    a.x1 = x, a.y1 = y, a.x2 = x + w - 1, a.y2 = y + h - 1;
    lv_draw_rect(l, &d, &a);
}

void lvu_put_top_fade(lv_layer_t *l, int y, int h, unsigned rgb, int off, int max_opa) {
    lv_draw_rect_dsc_t fd;
    lv_area_t fa;
    int opa, mid, h1;
    if (off <= 0 || h <= 0 || max_opa <= 0) return;
    opa = LV_CLAMP(0, off * max_opa / 12, max_opa);
    if (opa <= 0) return;
    mid = opa / 4;
    h1 = h * 7 / 20;
    if (h1 < 1) h1 = 1;
    lv_draw_rect_dsc_init(&fd);
    fd.bg_opa = LV_OPA_COVER;
    fd.bg_grad.dir = LV_GRAD_DIR_VER, fd.bg_grad.stops_count = 2;
    fd.bg_grad.stops[0].color = fd.bg_grad.stops[1].color = lvu_rgb(rgb);
    fd.bg_grad.stops[0].frac = 0, fd.bg_grad.stops[1].frac = 255;
    fa.x1 = 0, fa.y1 = y, fa.x2 = LVU_W - 1, fa.y2 = y + h1 - 1;
    fd.bg_grad.stops[0].opa = (lv_opa_t)opa, fd.bg_grad.stops[1].opa = (lv_opa_t)mid;
    lv_draw_rect(l, &fd, &fa);
    if (h > h1 && mid > 0) {
        fa.y1 = y + h1, fa.y2 = y + h - 1;
        fd.bg_grad.stops[0].opa = (lv_opa_t)mid, fd.bg_grad.stops[1].opa = 0;
        lv_draw_rect(l, &fd, &fa);
    }
}

static unsigned scale_rgb(unsigned rgb, int num, int den) {
    unsigned r = ((rgb >> 16) & 255u) * (unsigned)num / (unsigned)den;
    unsigned g = ((rgb >> 8) & 255u) * (unsigned)num / (unsigned)den;
    unsigned b = (rgb & 255u) * (unsigned)num / (unsigned)den;
    return (r << 16) | (g << 8) | b;
}

void lvu_cover(lv_event_t *e) {
    lv_cover_check_info_t *info = lv_event_get_param(e);
    if (info && info->res != LV_COVER_RES_MASKED) info->res = LV_COVER_RES_COVER;
}

void lvu_put_glass(lv_layer_t *l, int x, int y, int w, int h, int radius, int opa, int pressed, int blur, int shadow_w,
                   int shadow_y, int shadow_opa) {
    lv_area_t a = {x, y, x + w - 1, y + h - 1};
    lv_draw_rect_dsc_t d;
    unsigned top, bot, border;
    int b_opa, froze = 0, bopa = 0;
    if (lvu_alpha < 255) opa = opa * lvu_alpha / 255, shadow_opa = shadow_opa * lvu_alpha / 255;
    if (opa <= 0) return;
    if (shadow_w > 0 && shadow_opa > 0) {
        lv_draw_box_shadow_dsc_t s;
        lv_draw_box_shadow_dsc_init(&s);
        s.color = lvu_rgb(0x000000);
        s.width = shadow_w, s.ofs_y = shadow_y, s.opa = (lv_opa_t)shadow_opa, s.radius = radius, s.bg_cover = false;
        lv_draw_box_shadow(l, &s, &a);
    }
    if (blur > 0) {
        bopa = blur >= 10 ? 255 : LV_MIN(255, blur * 255 / 10);
        froze = lvu_freeze_draw_glass_bg(l, x, y, w, h, radius, bopa);
        if (!froze) {
            lv_draw_blur_dsc_t b;
            lv_draw_blur_dsc_init(&b);
            b.blur_radius = blur, b.corner_radius = radius, b.quality = LV_BLUR_QUALITY_SPEED;
            lv_draw_blur(l, &b, &a);
        }
    }
    if (lvu_host.light) {
        if (lvu_host.tinted && lvu_pal.accent) {
            top = pressed ? pal_mix_rgb(0xF0F0F5, lvu_pal.accent, 6) : pal_mix_rgb(0xFFFFFF, lvu_pal.accent, 3);
            bot = pressed ? pal_mix_rgb(0xE6E6EC, lvu_pal.accent, 9) : pal_mix_rgb(0xF6F6FA, lvu_pal.accent, 6);
        } else {
            top = pressed ? 0xF0F0F5 : 0xFFFFFF, bot = pressed ? 0xE6E6EC : 0xF6F6FA;
        }
        border = 0x000000, b_opa = pressed ? 24 : 18;
    } else {
        top = lvu_ink(pressed ? 0x3E3E40 : 0x323236), bot = lvu_ink(pressed ? 0x2E2E32 : 0x202024);
        border = 0xFFFFFF, b_opa = pressed ? 72 : 52;
    }
    if (opa < 216) b_opa = b_opa * opa / 216;
    if (froze) {
        int s = lvu_freeze_scrim() * bopa / 255;
        if (s > 0) {
            int eff = opa + s - opa * s / 255;
            if (eff > 255) eff = 255;
            if (eff > 0) top = scale_rgb(top, opa, eff), bot = scale_rgb(bot, opa, eff), opa = eff;
        }
    }
    lv_draw_rect_dsc_init(&d);
    d.radius = radius;
    d.bg_opa = (lv_opa_t)opa;
    d.bg_color = lvu_rgb(top);
    d.bg_grad.dir = LV_GRAD_DIR_VER, d.bg_grad.stops_count = 2;
    d.bg_grad.stops[0].color = lvu_rgb(top);
    d.bg_grad.stops[1].color = lvu_rgb(bot);
    d.bg_grad.stops[0].opa = d.bg_grad.stops[1].opa = LV_OPA_COVER;
    d.bg_grad.stops[0].frac = 0, d.bg_grad.stops[1].frac = 255;
    d.border_color = lvu_rgb(border);
    d.border_width = 1;
    d.border_opa = (lv_opa_t)b_opa;
    lv_draw_rect(l, &d, &a);
}

int lvu_put_glass_2x(lv_layer_t *l, int x, int y, int w, int h, int radius, int opa, int pressed, int blur_opa,
                     int shadow_w, int shadow_y, int shadow_opa, unsigned *buf, const lv_image_dsc_t *dsc,
                     int capture) {
    lv_area_t a = {x, y, x + w - 1, y + h - 1}, was = l->_clip_area;
    int hw = w >> 1, hh = h >> 1;
    if (blur_opa <= 0 || lvu_freeze_active() || !buf || !l->draw_buf || !l->draw_buf->data || hw < 4 || hh < 4 ||
        l->buf_area.x1 > 0 || l->buf_area.y1 > 0 || l->buf_area.x2 < LVU_W - 1 || l->buf_area.y2 < LVU_H - 1) {
        lvu_put_glass(l, x, y, w, h, radius, opa, pressed, blur_opa > 0 ? LV_MAX(2, blur_opa * 10 / 255) : 0, shadow_w,
                      shadow_y, shadow_opa);
        return 0;
    }
    {
        int pitch = (int)(l->draw_buf->header.stride / 4);
        int sh_opa = lvu_alpha < 255 ? shadow_opa * lvu_alpha / 255 : shadow_opa;
        int b_opa = lvu_alpha < 255 ? blur_opa * lvu_alpha / 255 : blur_opa;
        unsigned *fb = (unsigned *)l->draw_buf->data - l->buf_area.y1 * pitch - l->buf_area.x1;
        if (shadow_w > 0 && sh_opa > 0) {
            lv_draw_box_shadow_dsc_t s;
            lv_draw_box_shadow_dsc_init(&s);
            s.color = lvu_rgb(0x000000);
            s.width = shadow_w, s.ofs_y = shadow_y, s.opa = (lv_opa_t)sh_opa, s.radius = radius, s.bg_cover = false;
            lv_draw_box_shadow(l, &s, &a);
        }
        lvu_flush_layer(l);
        lvu_blur_2x(buf, fb, pitch, LVU_W, LVU_H, x, y, w, h, buf + w * h, buf + w * h + hw * hh);
        if (b_opa > 0) {
            lv_draw_image_dsc_t img;
            lv_draw_image_dsc_init(&img);
            img.src = dsc;
            img.opa = (lv_opa_t)b_opa;
            img.clip_radius = radius;
            lv_draw_image(l, &img, &a);
        }
        lvu_put_glass(l, x, y, w, h, radius, opa, pressed, 0, 0, 0, 0);
        if (capture && lvu_alpha == 255 && x >= 0 && y >= 0 && x + w <= LVU_W && y + h <= LVU_H && was.x1 <= x &&
            was.y1 <= y && was.x2 >= x + w - 1 && was.y2 >= y + h - 1) {
            int row;
            lvu_flush_layer(l);
            for (row = 0; row < h; ++row) lv_memcpy(buf + row * w, fb + (y + row) * pitch + x, (size_t)w * 4u);
            return 1;
        }
    }
    return 0;
}

void lvu_put_glass_cached(lv_layer_t *l, int x, int y, int w, int h, int radius, int shadow_w, int shadow_y,
                          int shadow_opa, const lv_image_dsc_t *dsc) {
    lv_area_t was = l->_clip_area;
    if (shadow_w > 0 && shadow_opa > 0 && (was.x1 < x || was.y1 < y || was.x2 >= x + w || was.y2 >= y + h)) {
        lv_area_t a = {x, y, x + w - 1, y + h - 1};
        lv_draw_box_shadow_dsc_t s;
        lv_draw_box_shadow_dsc_init(&s);
        s.color = lvu_rgb(0x000000);
        s.width = shadow_w, s.ofs_y = shadow_y, s.opa = (lv_opa_t)shadow_opa, s.radius = radius, s.bg_cover = false;
        lv_draw_box_shadow(l, &s, &a);
    }
    lvu_put_image(l, dsc, x, y, 256, 255);
}

static int seg_moving(void) {
    int i;
    for (i = 0; i < core.nseg; ++i)
        if (core.seg[i].active) return 1;
    return 0;
}

static void seg_step(void) {
    unsigned now, dt, ms;
    int i;
    if (!seg_moving()) return;
    now = lvu_host.now_ms();
    dt = core.seg_ms ? LV_MIN(now - core.seg_ms, 64u) : 16u;
    core.seg_ms = now;
    for (i = 0; i < core.nseg; ++i) {
        if (!core.seg[i].active) continue;
        float to = (float)core.seg[i].target, d;
        lv_area_t a;
        for (ms = dt; ms; --ms) {
            d = core.seg[i].pos - to;
            core.seg[i].v -= SEG_W * SEG_W * d + 2.0f * SEG_W * core.seg[i].v;
            core.seg[i].pos += core.seg[i].v;
        }
        if (LV_ABS(core.seg[i].pos - to) < 0.004f && LV_ABS(core.seg[i].v) < 0.0005f) {
            core.seg[i].pos = to, core.seg[i].v = 0.0f, core.seg[i].active = 0;
        }
        a.x1 = core.seg[i].x, a.y1 = core.seg[i].y;
        a.x2 = core.seg[i].x + core.seg[i].w - 1, a.y2 = core.seg[i].y + core.seg[i].h - 1;
        lv_obj_invalidate_area(lv_screen_active(), &a);
    }
}

void lvu_put_rail(lv_layer_t *l, int x, int y, int w) {
    lvu_put_glass(l, x, y, w, LVU_RAIL_H, LVU_RAIL_H / 2, lvu_host.light ? 236 : 204, 0, 0, 12, 2,
                  lvu_host.light ? 10 : 50);
}

void lvu_put_rail_pill(lv_layer_t *l, int x, int y, int w) {
    int h = LVU_RAIL_H - 2 * LVU_RAIL_PAD;
    lvu_put_fill(l, x, y + LVU_RAIL_PAD, w, h, lvu_host.light ? lvu_pal.surface2 : lvu_ink(0x3C3C40), 255, h / 2);
}

void lvu_put_pair_fill(lv_layer_t *l, int x, int y, int w, int lit, int glass) {
    if (glass)
        lvu_put_fill(l, x, y, w, SG_PILL_H, 0xFFFFFF, lvu_host.light ? (lit ? 180 : 230) : (lit ? 96 : 64), SG_PILL_R);
    else
        lvu_put_fill(l, x, y, w, SG_PILL_H, lit ? lvu_pal.pair_down : lvu_pal.pair, 255, SG_PILL_R);
}

int lvu_put_pill_word(lv_layer_t *l, const char *word, const lv_image_dsc_t *g, int room, int x, int y, int w,
                      unsigned ink, int tint) {
    int gw = room ? SG_PILL_GLYPH + SG_PILL_GAP : 0, px = 18, tw = lvu_text_w(word, 18);
    if (tw > w - (SG_PILL_H - SG_PILL_GLYPH) / 2 - gw) px = SG_PILL_PX_SMALL;
    if (px != 18) tw = lvu_text_w(word, (unsigned)px);
    x += LV_MAX((w - gw - tw) / 2, 8);
    if (g) {
        int gx = x + (SG_PILL_GLYPH - (int)g->header.w) / 2, gy = y + (SG_PILL_H - (int)g->header.h) / 2;
        if (tint)
            lvu_put_glyph(l, g, gx, gy, ink);
        else
            lvu_put_image(l, g, gx, gy, 256, 255);
    }
    lvu_put_text(l, word, x + gw, y + 1, tw + 4, SG_PILL_H, (unsigned)px, ink, LV_TEXT_ALIGN_LEFT,
                 1); /* (capitals sit high in the line) */
    return x;
}

void lvu_put_press(lv_layer_t *l, int x, int y, int w, int h, int over) {
    lvu_put_fill(l, x, y, w, h,
                 !over            ? lvu_pal.press
                 : lvu_host.light ? 0x000000
                                  : 0xFFFFFF,
                 !over            ? 255
                 : lvu_host.light ? 22
                                  : DP_PRESS >> 24,
                 0);
}

void lvu_put_hair(lv_layer_t *l, int x, int y, int w, int over) {
    lvu_put_fill(l, x, y, w, 1,
                 !over            ? lvu_pal.hair
                 : lvu_host.light ? 0x000000
                                  : 0xFFFFFF,
                 !over            ? 255
                 : lvu_host.light ? 24
                                  : DP_HAIR >> 24,
                 0);
}

void lvu_put_rail_word(lv_layer_t *l, const char *t, int x, int y, int w, int on) {
    lvu_put_text(l, t, x, y, w, LVU_RAIL_H, 16, on || lvu_host.light ? lvu_pal.text : lvu_pal.text2,
                 LV_TEXT_ALIGN_CENTER, 1);
}

void lvu_put_seg(lv_layer_t *l, int x, int y, int w, int h, const char *const *lab, int n, int at) {
    int i, slot = -1;
    char key[24];
    float p;
    if (n <= 0) return;
    if (at < 0) at = 0;
    if (at >= n) at = n - 1;
    lv_snprintf(key, sizeof key, "%s", lab[0] ? lab[0] : "");
    for (i = 0; i < core.nseg; ++i)
        if (core.seg[i].n == n && !lv_strcmp(core.seg[i].key, key)) {
            slot = i;
            break;
        }
    if (slot < 0) {
        if (core.nseg < SEGS) {
            slot = core.nseg++;
        } else {
            lv_memmove(&core.seg[0], &core.seg[1], (SEGS - 1) * sizeof core.seg[0]);
            slot = SEGS - 1;
        }
        lv_memzero(&core.seg[slot], sizeof core.seg[slot]);
        lv_memcpy(core.seg[slot].key, key, sizeof key);
        core.seg[slot].n = n, core.seg[slot].target = at, core.seg[slot].pos = (float)at;
    } else if (core.seg[slot].target != at) {
        core.seg[slot].target = at;
        core.seg[slot].active = 1;
        core.seg_ms = lvu_host.now_ms();
    }
    core.seg[slot].x = x, core.seg[slot].y = y, core.seg[slot].w = w, core.seg[slot].h = h;
    p = LV_CLAMP(0.0f, core.seg[slot].pos, (float)(n - 1));
    y += (h - LVU_RAIL_H) / 2;
    lvu_put_rail(l, x, y, w);
    {
        int tx0, tx1;
        if (!core.seg[slot].active) {
            tx0 = x + at * w / n, tx1 = x + (at + 1) * w / n;
        } else {
            tx0 = x + (int)(p * (float)w / (float)n + 0.5f);
            tx1 = x + (int)((p + 1.0f) * (float)w / (float)n + 0.5f);
        }
        lvu_put_rail_pill(l, tx0 + LVU_RAIL_PAD, y, tx1 - tx0 - 2 * LVU_RAIL_PAD);
    }
    for (i = 0; i < n; ++i) {
        int sx0 = x + i * w / n, sx1 = x + (i + 1) * w / n;
        char fit[64];
        lvu_fit(fit, sizeof fit, lab[i] ? lab[i] : "", 16, sx1 - sx0 - 8);
        lvu_put_rail_word(l, fit, sx0, y, sx1 - sx0, i == at);
    }
}

static void put_image_r(lv_layer_t *l, const lv_image_dsc_t *src, int x, int y, int scale, int radius, int opa) {
    lv_draw_image_dsc_t d;
    lv_area_t a;
    if (lvu_alpha < 255) opa = opa * lvu_alpha / 255;
    if (opa <= 0) return;
    lv_draw_image_dsc_init(&d);
    d.src = src, d.opa = (lv_opa_t)opa, d.scale_x = d.scale_y = scale, d.clip_radius = radius;
    a.x1 = x, a.y1 = y, a.x2 = x + (int)src->header.w - 1, a.y2 = y + (int)src->header.h - 1;
    lv_draw_image(l, &d, &a);
}

void lvu_put_image(lv_layer_t *l, const lv_image_dsc_t *src, int x, int y, int scale, int opa) {
    put_image_r(l, src, x, y, scale, 0, opa);
}

void lvu_put_glyph(lv_layer_t *l, const lv_image_dsc_t *src, int x, int y, unsigned colour) {
    lv_draw_image_dsc_t d;
    lv_area_t a = {x, y, x + (int)src->header.w - 1, y + (int)src->header.h - 1};
    lv_draw_image_dsc_init(&d);
    d.src = src, d.opa = (lv_opa_t)lvu_alpha, d.recolor = lvu_rgb(colour), d.recolor_opa = 255;
    lv_draw_image(l, &d, &a);
}

static void scale_square(unsigned *to, const unsigned *from, int n, int side) {
    lvu_scale_rect(to, from, n, n, side, side);
}

/* Everything given to the layer is on the frame when this returns. */
static void drawn(lv_layer_t *l) {
    while (l->draw_task_head)
        if (!lv_draw_dispatch_layer(core.disp, l)) lv_draw_dispatch();
}

void lvu_flush_layer(lv_layer_t *l) { drawn(l); }

void lvu_draw_over(unsigned *px, int rows, void (*draw)(lv_layer_t *l)) {
    lv_layer_t l;
    lv_draw_buf_t b;
    lv_draw_buf_init(&b, LVU_W, (uint32_t)rows, LV_COLOR_FORMAT_XRGB8888, LVU_W * 4, px, (uint32_t)(LVU_W * rows * 4));
    lv_layer_init(&l);
    l.draw_buf = &b, l.display = core.disp, l.color_format = LV_COLOR_FORMAT_XRGB8888;
    lv_area_set(&l.buf_area, 0, -rows, LVU_W - 1, -1);
    l._clip_area = l.phy_clip_area = l.buf_area;
    draw(&l);
    drawn(&l);
}

void lvu_put_cover_r(lv_layer_t *l, const lv_image_dsc_t *src, int x, int y, int side, int radius, int opa) {
    lv_image_dsc_t d;
    int n = (int)src->header.w;
    if (!src->data || side <= 0) return;
    if (side != n && side <= SCALED && (core.scaled || (core.scaled = lvu_host.alloc(SCALED * SCALED * 4)))) {
        scale_square(core.scaled, (const unsigned *)src->data, n, side);
        lvu_image_dsc(&d, side, side, core.scaled, 1);
        put_image_r(l, &d, x, y, 256, radius, opa);
        drawn(l); /* (the buffer and d are the next cover's) */
    } else
        put_image_r(l, src, x, y, (side * 256 + n / 2) / n, side == n ? radius : 0, opa);
}

void lvu_put_rect_r(lv_layer_t *l, const lv_image_dsc_t *src, int x, int y, int w, int h, int radius, int opa) {
    lv_image_dsc_t d;
    int sw = (int)src->header.w, sh = (int)src->header.h;
    if (!src->data || w <= 0 || h <= 0 || sw <= 0 || sh <= 0) return;
    if (w == sw && h == sh) {
        put_image_r(l, src, x, y, 256, radius, opa);
        return;
    }
    if (w <= SCALED && h <= SCALED && (core.scaled || (core.scaled = lvu_host.alloc(SCALED * SCALED * 4)))) {
        lvu_scale_rect(core.scaled, (const unsigned *)src->data, sw, sh, w, h);
        lvu_image_dsc(&d, w, h, core.scaled, 0);
        put_image_r(l, &d, x, y, 256, radius, opa);
        drawn(l);
    } else
        put_image_r(l, src, x, y, (w * 256 + sw / 2) / sw, 0, opa);
}

void lvu_put_cover(lv_layer_t *l, const lv_image_dsc_t *src, int x, int y, int side, int opa) {
    lvu_put_cover_r(l, src, x, y, side, 0, opa);
}

void lvu_put_bars(lv_layer_t *l, int x, int y, int side, int phase, int opa) {
    static const unsigned char period[3] = {7, 5, 9}, start[3] = {2, 4, 0}; /* a triangle wave each */
    int i, low = side / 3;
    for (i = 0; i < 3; ++i) {
        int t = period[i], at = phase < 0 ? 0 : LV_ABS(2 * ((phase + start[i]) % t) - t);
        int h = low + (side - low) * at / t;
        lvu_put_fill(l, x + (side - 10) / 2 + 4 * i, y + side - h, 2, h, lvu_accent(lvu_pal.text), opa, 1);
    }
}

void lvu_put_spinner(lv_layer_t *l, int cx, int cy, int r, unsigned ms, int opa) {
    lv_draw_arc_dsc_t a;
    int ang = (int)((ms % 1000u) * 360u / 1000u);
    int w = LV_CLAMP(2, r / 4, 4);
    if (r < 2 || opa <= 0) return;
    lv_draw_arc_dsc_init(&a);
    a.center.x = cx, a.center.y = cy, a.radius = (uint16_t)r, a.width = (int32_t)w, a.rounded = 1;
    a.color = lvu_rgb(lvu_pal.text2);
    a.opa = (lv_opa_t)(opa * 220 / 255);
    a.start_angle = (lv_value_precise_t)ang;
    a.end_angle = (lv_value_precise_t)((ang + 270) % 360);
    lv_draw_arc(l, &a);
}

void lvu_put_slider(lv_layer_t *l, int x, int y, int w, int val, int min_v, int max_v, int center, int active,
                    int opa) {
    const int th = 6;
    int span = max_v > min_v ? max_v - min_v : 1;
    int pct = LV_CLAMP(0, val - min_v, span);
    int travel = w > LVU_SL_W ? w - LVU_SL_W : 1;
    int tx = x + LVU_SL_HALF + (pct * travel + span / 2) / span;
    int kw = active ? LVU_SL_W + 4 : LVU_SL_W;
    int kh = active ? LVU_SL_H + 2 : LVU_SL_H;
    unsigned track = lvu_host.light ? 0xD8D8DE : 0x3A3A3C;
    unsigned fill = lvu_accent(lvu_host.light ? 0x1C1C1E : 0xFFFFFF);
    lv_draw_rect_dsc_t d;
    lv_area_t a;
    if (opa <= 0 || w <= 0) return;
    lvu_put_fill(l, x, y - th / 2, w, th, track, opa, th / 2);
    if (center) {
        int mid = x + w / 2;
        if (opa == 255 || LV_ABS(tx - mid) > kw / 2) /* (a dim thumb would show it) */
            lvu_put_fill(l, mid - 1, y - 6, 2, 12, lvu_pal.text3, opa, 1);
        if (tx >= mid)
            lvu_put_fill(l, mid, y - th / 2, tx - mid, th, fill, opa, th / 2);
        else
            lvu_put_fill(l, tx, y - th / 2, mid - tx, th, fill, opa, th / 2);
    } else if (pct > 0 && tx > x) {
        lvu_put_fill(l, x, y - th / 2, tx - x, th, fill, opa, th / 2);
    }
    lv_draw_rect_dsc_init(&d);
    d.bg_color = lvu_rgb(0xFFFFFF);
    d.bg_opa = (lv_opa_t)opa;
    d.radius = kh / 2;
    d.shadow_width = 8;
    d.shadow_offset_y = 2;
    d.shadow_color = lvu_rgb(0x000000);
    d.shadow_opa = (lv_opa_t)((lvu_host.light ? 44 : 96) * opa / 255);
    if (lvu_host.light) {
        d.border_width = 1;
        d.border_color = lvu_rgb(0xD0D0D6);
        d.border_opa = (lv_opa_t)opa;
    }
    lv_area_set(&a, tx - kw / 2, y - kh / 2, tx - kw / 2 + kw - 1, y - kh / 2 + kh - 1);
    lv_draw_rect(l, &d, &a);
}

void lvu_put_sun(lv_layer_t *l, int cx, int cy, int big, int opa) {
    const lv_image_dsc_t *pic = lvu_pic_of(big ? "drop_lighticon1" : "drop_lighticon0");
    if (pic) {
        lvu_put_image(l, pic, cx - (int)pic->header.w / 2, cy - (int)pic->header.h / 2, 256, opa);
        return;
    }
    {
        unsigned c = lvu_pal.text2;
        int r = big ? 5 : 4;
        lvu_put_fill(l, cx - r, cy - r, r * 2, r * 2, c, opa, r);
        if (big) {
            lvu_put_fill(l, cx - 1, cy - 9, 2, 3, c, opa, 1);
            lvu_put_fill(l, cx - 1, cy + 6, 2, 3, c, opa, 1);
            lvu_put_fill(l, cx - 9, cy - 1, 3, 2, c, opa, 1);
            lvu_put_fill(l, cx + 6, cy - 1, 3, 2, c, opa, 1);
        }
    }
}

static int is_nav_glass(const char *s) { return s && (!lv_strncmp(s, "ah_nav_", 7) || !lv_strncmp(s, "pod_nav_", 8)); }
static int is_nav_cap(const char *s) { return s && (!lv_strncmp(s, "pod_nav_", 8) || !lv_strcmp(s, "ah_nav_play")); }
static int is_nav_play(const char *s) {
    return s && (!lv_strcmp(s, "ah_nav_play") || !lv_strcmp(s, "ah_nav_play_solo") || !lv_strcmp(s, "ah_nav_np"));
}

static void on_nav_cap(lv_event_t *e) {
    lv_event_code_t c = lv_event_get_code(e);
    if (c == LV_EVENT_REFR_EXT_DRAW_SIZE) {
        lv_event_set_ext_draw_size(e, 20);
        return;
    }
    if (c == LV_EVENT_DRAW_MAIN) {
        lv_obj_t *o = lv_event_get_target_obj(e);
        int opa = lv_obj_get_style_opa_recursive(o, LV_PART_MAIN);
        lv_area_t a;
        if (!opa) return;
        lv_obj_get_coords(o, &a);
        lvu_put_glass(lv_event_get_layer(e), a.x1, a.y1, lv_area_get_width(&a), lv_area_get_height(&a), 21,
                      (lvu_host.light ? 236 : 216) * opa / 255, 0, 0, 12, 3, (lvu_host.light ? 26 : 56) * opa / 255);
    }
}

static void on_nav_glass(lv_event_t *e) {
    lv_obj_t *o = lv_event_get_target_obj(e);
    const lvu_nav *n = lv_obj_get_user_data(o);
    lv_event_code_t c = lv_event_get_code(e);
    int cap = is_nav_cap(n->up);
    int off = is_nav_play(n->up) && lvu_host.has_now && !lvu_host.has_now();
    if (c == LV_EVENT_REFR_EXT_DRAW_SIZE) {
        lv_event_set_ext_draw_size(e, 20);
        return;
    }
    if (c == LV_EVENT_DRAW_MAIN) {
        lv_layer_t *l = lv_event_get_layer(e);
        const lv_image_dsc_t *g = lvu_glyph_of(n->up);
        int opa = lv_obj_get_style_opa_recursive(o, LV_PART_MAIN);
        int lit = !off && lv_obj_has_state(o, LV_STATE_PRESSED);
        lv_area_t a;
        if (!opa) return;
        lv_obj_get_coords(o, &a);
        if (!cap) {
            int gx = n->w == 60 ? a.x1 + 9 : a.x1 + (n->w - 42) / 2;
            lvu_put_glass(l, gx, a.y1 + 4, 42, 42, 21, (lvu_host.light ? 236 : 216) * opa / 255, lit, 0, 12, 3,
                          (lvu_host.light ? 26 : 56) * opa / 255);
        } else if (lit) {
            lvu_put_fill(l, a.x1 + 30 - 18, a.y1 + 25 - 18, 36, 36, lvu_host.light ? 0x000000 : 0xFFFFFF,
                         (lvu_host.light ? 18 : 36) * opa / 255, 18);
        }
        if (g)
            lvu_put_image(l, g, a.x1 + (n->w - (int)g->header.w) / 2, a.y1 + (LVU_NAV_H - (int)g->header.h) / 2, 256,
                          off ? opa * 85 / 255 : opa);
        return;
    }
    if (off) return;
    if (c == LV_EVENT_PRESSED || c == LV_EVENT_RELEASED || c == LV_EVENT_PRESS_LOST) lv_obj_invalidate(o);
    if (c == LV_EVENT_CLICKED) ((void (*)(int))lv_event_get_user_data(e))(n->ask);
}

static void on_nav(lv_event_t *e) {
    lv_obj_t *o = lv_event_get_target_obj(e), *icon = lv_obj_get_sibling(o, 1);
    const lvu_nav *n = lv_obj_get_user_data(o);
    lv_event_code_t c = lv_event_get_code(e);
    if (c == LV_EVENT_PRESSED) lvu_icon_set(icon, n->down);
    if (c == LV_EVENT_RELEASED || c == LV_EVENT_PRESS_LOST) lvu_icon_set(icon, n->up);
    if (c == LV_EVENT_CLICKED) ((void (*)(int))lv_event_get_user_data(e))(n->ask);
}

void lvu_nav_build(lv_obj_t *parent, const lvu_nav *n, int count, void (*tap)(int ask)) {
    int i = 0;
    while (i < count) {
        if (!is_nav_glass(n[i].up)) {
            lv_obj_t *o = lvu_box(parent, n[i].x, 0, n[i].w, LVU_NAV_H);
            lv_obj_set_clickable(o, true);
            lvu_icon(parent, n[i].up, n[i].x, 0, n[i].w, LVU_NAV_H);
            lv_obj_set_user_data(o, (void *)&n[i]);
            lv_obj_add_event_cb(o, on_nav, LV_EVENT_ALL, (void *)tap);
            ++i;
            continue;
        }
        if (is_nav_cap(n[i].up)) {
            int j = i + 1;
            while (j < count && is_nav_cap(n[j].up)) ++j;
            {
                int x0 = n[i].x + 9, x1 = n[j - 1].x + 51;
                lv_obj_t *cap = lvu_box(parent, x0, 4, x1 - x0, 42);
                lv_obj_add_event_cb(cap, on_nav_cap, LV_EVENT_ALL, NULL);
            }
            for (; i < j; ++i) {
                lv_obj_t *o = lvu_box(parent, n[i].x, 0, n[i].w, LVU_NAV_H);
                lv_obj_set_clickable(o, true);
                lvu_glyph_of(n[i].up);
                lv_obj_set_user_data(o, (void *)&n[i]);
                lv_obj_add_event_cb(o, on_nav_glass, LV_EVENT_ALL, (void *)tap);
            }
            continue;
        }
        {
            lv_obj_t *o = lvu_box(parent, n[i].x, 0, n[i].w, LVU_NAV_H);
            lv_obj_set_clickable(o, true);
            lvu_glyph_of(n[i].up);
            lv_obj_set_user_data(o, (void *)&n[i]);
            lv_obj_add_event_cb(o, on_nav_glass, LV_EVENT_ALL, (void *)tap);
            ++i;
        }
    }
}

static int act_coalesce(int what, int a, int b) {
    if (what == LVC_SLIDE) return (a >> 12) == (b >> 12);
    return what == LVCC_BRIGHT_SLIDE || what == LVCF_SCRUB_MOVE || what == LVN_SEEK || what == LVPIX_MOVE ||
           what == LVK_CHANGE;
}

void lvu_ask(int what, int arg) {
    int next, prev;
    if (core.ahead != core.atail) {
        prev = (core.ahead + ACTS - 1) % ACTS;
        if (core.acts[prev].what == what && act_coalesce(what, core.acts[prev].arg, arg)) {
            core.acts[prev].arg = arg;
            core.out |= LVU_ACT;
            return;
        }
    }
    next = (core.ahead + 1) % ACTS;
    if (next == core.atail) {
        int i = core.atail, drop = -1;
        while (i != core.ahead) {
            if (act_coalesce(core.acts[i].what, core.acts[i].arg, core.acts[i].arg)) {
                drop = i;
                break;
            }
            i = (i + 1) % ACTS;
        }
        if (drop >= 0) {
            while (drop != core.atail) {
                int p = (drop + ACTS - 1) % ACTS;
                core.acts[drop] = core.acts[p];
                drop = p;
            }
        }
        core.atail = (core.atail + 1) % ACTS;
    }
    core.acts[core.ahead].what = what, core.acts[core.ahead].arg = arg;
    core.ahead = next;
    core.out |= LVU_ACT;
}

void lvu_ambient(void) { core.out |= LVU_AMBIENT; }

int lvu_acted(int *arg) {
    int what;
    if (core.atail == core.ahead) return -1;
    what = core.acts[core.atail].what, *arg = core.acts[core.atail].arg;
    core.atail = (core.atail + 1) % ACTS;
    return what;
}

void lvu_measure(int set) {
    core.set = set;
    lv_memzero(&core.shown, sizeof core.shown);
}

/* The display, the finger and the clock. */
static void on_flush(lv_display_t *d, const lv_area_t *a, uint8_t *px) {
    (void)px; /* LV_DISPLAY_RENDER_MODE_DIRECT: already in the page's bitmap */
    if (!(core.out & LVU_DREW)) core.x0 = LVU_W, core.y0 = lvu_h, core.x1 = core.y1 = 0;
    core.x0 = LV_MIN(core.x0, a->x1), core.y0 = LV_MIN(core.y0, a->y1);
    core.x1 = LV_MAX(core.x1, a->x2 + 1), core.y1 = LV_MAX(core.y1, a->y2 + 1);
    core.out |= LVU_DREW;
    lv_display_flush_ready(d);
}

static void on_read(lv_indev_t *i, lv_indev_data_t *d) {
    (void)i;
    if (core.head != core.tail) {
        const touch_t *t = &core.touch[core.tail];
        core.tail = (core.tail + 1) % TOUCHES;
        core.px = t->x, core.py = t->y, core.last_t = t->t, core.down = t->kind == LVU_DOWN || t->kind == LVU_MOVE;
        if (t->kind == LVU_DOWN) {
            core.ntrack = core.dragged = 0, core.t_down = t->t;
            core.x_down = t->x, core.y_down = t->y;
        } else if (LV_ABS(t->x - core.x_down) >= SC_DRAG_PX || LV_ABS(t->y - core.y_down) >= SC_DRAG_PX)
            core.dragged = 1;
        if (t->kind == LVU_UP || t->kind == LVU_ABORT) {
            core.t_up = t->t;
            if (t->kind == LVU_ABORT) lv_indev_wait_release(i);
        } else
            core.track[core.ntrack++ % TRACK] = *t;
    }
    d->point.x = core.px, d->point.y = LV_MAX(core.py, 0); /* (LVGL looks for the object there) */
    d->state = core.down ? LV_INDEV_STATE_PRESSED : LV_INDEV_STATE_RELEASED;
}

void lvu_point(lv_point_t *p) { p->x = core.px, p->y = core.py; }

unsigned lvu_touch_time(void) { return core.last_t ? core.last_t : lvu_host.now_ms(); }

void lvu_touch(int kind, int x, int y, unsigned ms) {
    int next = (core.head + 1) % TOUCHES, last = (core.head + TOUCHES - 1) % TOUCHES;
    int waiting = (core.head - core.tail + TOUCHES) % TOUCHES;
    if (!core.disp) return;
    if (kind == LVU_MOVE && waiting > TOUCHES / 2 && core.touch[last].kind == LVU_MOVE)
        next = core.head, core.head = last; /* after a long stall only the newest of the moves counts */
    else if (next == core.tail)
        return;
    core.touch[core.head].kind = kind, core.touch[core.head].x = x, core.touch[core.head].y = y;
    core.touch[core.head].t = ms;
    core.head = next;
}

int lvu_touch_frames(void) { return core.ntrack; }
int lvu_touch_dragged(void) { return core.dragged; }
int lvu_touch_ms(void) { return (int)((core.down ? lvu_host.now_ms() : core.t_up) - core.t_down); }
int lvu_touch_dy(void) { return core.ntrack ? core.y_down - core.track[(core.ntrack - 1) % TRACK].y : 0; }
int lvu_touch_dx(void) { return core.ntrack ? core.x_down - core.track[(core.ntrack - 1) % TRACK].x : 0; }

static int along(const touch_t *t, int across) { return across ? t->x : t->y; }

static float touch_speed(int across) {
    const touch_t *last = &core.track[(core.ntrack + TRACK - 1) % TRACK], *old = last;
    int i, dt, still = (int)((core.down ? lvu_host.now_ms() : core.t_up) - last->t);
    if (core.ntrack < 2 || still > STILL_MS) return 0;
    for (i = 2; i <= TRACK && i <= core.ntrack; ++i) {
        const touch_t *k = &core.track[(core.ntrack - i) % TRACK];
        if (i > 2 && last->t - k->t > SPEED_MS) break;
        old = k;
    }
    dt = (int)(last->t - old->t) + (still > LIFT_MS ? still - LIFT_MS : 0);
    return (float)(along(old, across) - along(last, across)) / (float)LV_MAX(dt, 8);
}

float lvu_touch_speed(void) { return touch_speed(0); }

/* The speed a list goes on with: by how far the finger went that way in the last REST_MS. */
static float touch_fling(int across) {
    const touch_t *last = &core.track[(core.ntrack + TRACK - 1) % TRACK];
    float v = touch_speed(across);
    int i, far = 0;
    if (v == 0 || last->t - core.t_down < REST_MS) return v;
    for (i = 2; i <= TRACK && i <= core.ntrack; ++i) {
        const touch_t *k = &core.track[(core.ntrack - i) % TRACK];
        int went = along(k, across) - along(last, across);
        far = LV_MAX(far, v > 0 ? went : -went);
        if (last->t - k->t >= REST_MS) break; /* (where it was as they began) */
    }
    return v * (float)LV_CLAMP(0, far - REST_PX, FLICK_PX - REST_PX) / (float)(FLICK_PX - REST_PX);
}

float lvu_touch_fling(void) { return touch_fling(0); }
float lvu_touch_fling_x(void) { return touch_fling(1); }

static uint32_t on_clock(void) { return lvu_host.now_ms(); }

static void on_frame(lv_event_t *e) {
    (void)e;
    if (lvu_host.view->frame) lvu_host.view->frame();
}

static void note_draw(lvu_stats *s, unsigned us, unsigned gap) {
    unsigned before = s->draw;
    s->draw = us;
    ++s->frames, s->draw_sum += us;
    if (us > s->draw_max) s->draw_max = us;
    if (!gap || gap > GAP_US) return;
    ++s->gaps, s->gap_sum += gap;
    if (gap > s->gap_max) s->gap_max = gap;
    s->over20 += gap > 20000;
    if (gap <= 33000) return;
    s->late[s->over33 % LVU_LATE].at = lvu_host.now_ms();
    s->late[s->over33 % LVU_LATE].gap = gap, s->late[s->over33 % LVU_LATE].draw = before;
    ++s->over33;
}

void lvu_player(int item, const lvn_model *m) {
    if (core.disp && lvu_host.view->player) lvu_host.view->player(item, m);
}

void lvu_album(int item, const lvd_model *m) {
    if (core.disp && lvu_host.view->album) lvu_host.view->album(item, m);
}

static struct {
    lv_obj_t *obj;
    char l1[96], l2[96], btn[32];
    int two, w, h, r, y, opa, on, no_in, btn_w, btn_x, btn_down;
    unsigned start, hold, gen;
} tst;

#define TOAST_IN_MS 180
#define TOAST_OUT_MS 160
#define TOAST_Y 8
#define TOAST_PX 15
#define TOAST_MAX_W 280
#define TOAST_MIN_W 96
#define TOAST_PAD_X 16
#define TOAST_H1 36
#define TOAST_H2 52

static void toast_draw(lv_event_t *e) {
    lv_event_code_t c = lv_event_get_code(e);
    lv_obj_t *o = lv_event_get_target_obj(e);
    lv_area_t a;
    if (c == LV_EVENT_REFR_EXT_DRAW_SIZE) {
        lv_event_set_ext_draw_size(e, 20);
        return;
    }
    lv_obj_get_coords(o, &a);
    if (tst.on && tst.btn[0] &&
        (c == LV_EVENT_PRESSED || c == LV_EVENT_PRESSING || c == LV_EVENT_RELEASED || c == LV_EVENT_PRESS_LOST)) {
        lv_point_t p;
        int hit;
        lv_indev_get_point(lvu_indev, &p);
        hit = p.x >= a.x1 + tst.btn_x - 8 && p.x <= a.x2 + 6 && p.y >= a.y1 - 6 && p.y <= a.y2 + 6;
        if (c == LV_EVENT_PRESSED)
            tst.btn_down = hit;
        else if (c == LV_EVENT_PRESSING) {
            if (tst.btn_down && !hit) tst.btn_down = 0;
        } else {
            int fire = c == LV_EVENT_RELEASED && tst.btn_down && hit;
            tst.btn_down = 0;
            if (fire) {
                tst.on = 0, tst.opa = 0, tst.btn[0] = 0;
                lv_obj_set_clickable(o, false);
                lv_obj_set_hidden(o, 1);
                lvu_ask(LVU_TOAST_ACT, (int)tst.gen);
                return;
            }
        }
        lv_obj_invalidate(o);
        return;
    }
    if (c == LV_EVENT_DRAW_MAIN && tst.on && tst.opa > 0) {
        lv_layer_t *l = lv_event_get_layer(e);
        int w = lv_area_get_width(&a), h = lv_area_get_height(&a);
        unsigned ink = lvu_pal.text | (unsigned)(255 - tst.opa) << 24;
        lvu_put_glass(l, a.x1, a.y1, w, h, tst.r, (lvu_host.light ? 244 : 238) * tst.opa / 255, 0, 0, 14, 4,
                      (lvu_host.light ? 34 : 76) * tst.opa / 255);
        if (tst.btn[0]) {
            unsigned acc = lvu_accent(lvu_pal.text) | (unsigned)(255 - tst.opa) << 24;
            int bx = a.x1 + tst.btn_x;
            if (tst.btn_down)
                lvu_put_fill(l, bx + 2, a.y1 + 4, tst.btn_w - 6, h - 8, lvu_pal.text, 28 * tst.opa / 255, (h - 8) / 2);
            lvu_put_fill(l, bx, a.y1 + 9, 1, h - 18, lvu_pal.hair, 200 * tst.opa / 255, 0);
            lvu_put_text(l, tst.l1, a.x1 + TOAST_PAD_X, a.y1, tst.btn_x - TOAST_PAD_X - 8, h, TOAST_PX, ink,
                         LV_TEXT_ALIGN_LEFT, 1);
            lvu_put_text(l, tst.btn, bx + 4, a.y1, tst.btn_w - 8, h, TOAST_PX, acc, LV_TEXT_ALIGN_CENTER, 1);
        } else if (!tst.two)
            lvu_put_text(l, tst.l1, a.x1 + TOAST_PAD_X, a.y1, w - 2 * TOAST_PAD_X, h, TOAST_PX, ink,
                         LV_TEXT_ALIGN_CENTER, 1);
        else {
            lvu_put_text(l, tst.l1, a.x1 + TOAST_PAD_X, a.y1 + 6, w - 2 * TOAST_PAD_X, 20, TOAST_PX, ink,
                         LV_TEXT_ALIGN_CENTER, 1);
            lvu_put_text(l, tst.l2, a.x1 + TOAST_PAD_X, a.y1 + 26, w - 2 * TOAST_PAD_X, 20, TOAST_PX, ink,
                         LV_TEXT_ALIGN_CENTER, 1);
        }
    }
}

static void toast_step(void) {
    int dt, end, hidden_y, rest_y = lvu_h > LVU_H ? 12 : TOAST_Y, ny, nopa;
    if (!tst.on || !tst.obj) return;
    dt = (int)(lvu_host.now_ms() - tst.start);
    end = (int)tst.hold + TOAST_OUT_MS;
    if (dt < 0) dt = 0;
    if (dt >= end) {
        tst.on = 0, tst.opa = 0, tst.btn[0] = 0, tst.btn_down = 0;
        lv_obj_set_clickable(tst.obj, false);
        lv_obj_set_hidden(tst.obj, 1);
        return;
    }
    hidden_y = -tst.h - 12;
    if (!tst.no_in && dt < TOAST_IN_MS) {
        int rem = 1024 - dt * 1024 / TOAST_IN_MS;
        int ease = 1024 - ((rem * rem >> 10) * rem >> 10);
        ny = hidden_y + (rest_y - hidden_y) * ease / 1024;
        nopa = ease * 255 / 1024;
    } else if (dt < (int)tst.hold) {
        ny = rest_y, nopa = 255;
    } else {
        int k = (dt - (int)tst.hold) * 1024 / TOAST_OUT_MS;
        int ease = (k * k) >> 10;
        ny = rest_y + (hidden_y - rest_y) * ease / 1024;
        nopa = 255 - ease * 255 / 1024;
    }
    if (ny != tst.y || nopa != tst.opa) {
        tst.y = ny, tst.opa = nopa;
        lv_obj_set_y(tst.obj, ny);
        lv_obj_invalidate(tst.obj);
    }
}

static int toast_animating(void) {
    int dt;
    if (!tst.on || !tst.obj) return 0;
    dt = (int)(lvu_host.now_ms() - tst.start);
    return (!tst.no_in && dt < TOAST_IN_MS) || dt >= (int)tst.hold;
}

void lvu_toast(const char *text, const char *btn, unsigned start, unsigned hold, unsigned gen) {
    int was_up, tw;
    if (!core.disp || !text || !*text) return;
    if (!tst.obj) {
        tst.obj = lvu_box(lv_layer_top(), 0, -64, TOAST_MIN_W, TOAST_H1);
        lv_obj_add_event_cb(tst.obj, toast_draw, LV_EVENT_ALL, NULL);
    }
    was_up = tst.on && tst.opa >= 220;
    tst.btn[0] = 0, tst.btn_w = 0, tst.btn_x = 0, tst.btn_down = 0;
    if (btn && *btn) {
        int bw, room;
        lv_strlcpy(tst.btn, btn, sizeof tst.btn);
        bw = LV_CLAMP(56, lvu_text_w(tst.btn, TOAST_PX) + 22, 112);
        room = 304 - TOAST_PAD_X - bw - 12;
        tst.two = 0;
        lvu_fit(tst.l1, sizeof tst.l1, text, TOAST_PX, room);
        tw = lvu_text_w(tst.l1, TOAST_PX);
        tst.w = LV_CLAMP(156, TOAST_PAD_X + tw + 12 + bw, 304);
        tst.h = 40, tst.r = 20;
        tst.btn_w = bw, tst.btn_x = tst.w - bw;
        lv_obj_set_clickable(tst.obj, true);
    } else {
        tst.two = lvu_wrap2(tst.l1, tst.l2, sizeof tst.l1, text, TOAST_PX, TOAST_MAX_W - 2 * TOAST_PAD_X);
        tw = lvu_text_w(tst.l1, TOAST_PX);
        if (tst.two) tw = LV_MAX(tw, lvu_text_w(tst.l2, TOAST_PX));
        tst.w = LV_CLAMP(TOAST_MIN_W, tw + 2 * TOAST_PAD_X, TOAST_MAX_W);
        tst.h = tst.two ? TOAST_H2 : TOAST_H1;
        tst.r = tst.two ? 20 : TOAST_H1 / 2;
        lv_obj_set_clickable(tst.obj, false);
    }
    tst.start = start, tst.hold = hold, tst.gen = gen, tst.on = 1;
    tst.no_in = was_up || (int)(lvu_host.now_ms() - start) >= TOAST_IN_MS;
    tst.y = -999, tst.opa = -1;
    lv_obj_set_pos(tst.obj, (LVU_W - tst.w) / 2, lvu_h > LVU_H ? 12 : TOAST_Y);
    lv_obj_set_size(tst.obj, tst.w, tst.h);
    lv_obj_set_hidden(tst.obj, 0);
    lv_obj_move_foreground(tst.obj);
    toast_step();
}

static struct {
    lv_obj_t *obj;
    int val, max_vol, cur_x10, tgt_x10, y, opa, on, no_in;
    unsigned start, hold, last_ms, gen;
} vhud;

#define VHUD_W VH_W
#define VHUD_H VH_H
#define VHUD_X VH_X
#define VHUD_Y 4
#define VHUD_R (VHUD_H / 2)
#define VHUD_IN_MS 150
#define VHUD_OUT_MS 150

static int vhud_clip_intersect(lv_area_t *res, const lv_area_t *a, const lv_area_t *b) {
    res->x1 = LV_MAX(a->x1, b->x1);
    res->y1 = LV_MAX(a->y1, b->y1);
    res->x2 = LV_MIN(a->x2, b->x2);
    res->y2 = LV_MIN(a->y2, b->y2);
    return res->x1 <= res->x2 && res->y1 <= res->y2;
}

static void vhud_draw(lv_event_t *e) {
    lv_event_code_t c = lv_event_get_code(e);
    if (c == LV_EVENT_REFR_EXT_DRAW_SIZE) {
        lv_event_set_ext_draw_size(e, 20);
        return;
    }
    if (c == LV_EVENT_DRAW_MAIN && vhud.on && vhud.opa > 0) {
        lv_obj_t *o = lv_event_get_target_obj(e);
        lv_layer_t *l = lv_event_get_layer(e);
        lv_area_t a, old_clip, clip;
        int x, y, w, h, fw, ix, iy, tw, nx;
        unsigned fill, num_fill, num_track;
        const lv_image_dsc_t *ic_fill = lvu_pic_of("pod_vol_ink");
        const lv_image_dsc_t *ic_track = lvu_pic_of("pod_ci_volume");
        char vbuf[16];
        lv_obj_get_coords(o, &a);
        x = a.x1, y = a.y1, w = lv_area_get_width(&a), h = lv_area_get_height(&a);
        fw = LV_CLAMP(0, (vhud.cur_x10 * w + 500) / 1000, w);
        fill = lvu_accent(lvu_host.light ? 0x1C1C1E : 0xFFFFFF);
        lvu_put_glass(l, x, y, w, h, VHUD_R, vhud.opa, 0, 0, 14, 4, (lvu_host.light ? 34 : 76) * vhud.opa / 255);
        old_clip = l->_clip_area;
        if (fw > 0) {
            lv_area_set(&clip, x, y, x + fw - 1, y + h - 1);
            if (vhud_clip_intersect(&clip, &clip, &old_clip)) {
                l->_clip_area = clip;
                lvu_put_fill(l, x, y, w, h, fill, vhud.opa, VHUD_R);
                l->_clip_area = old_clip;
            }
        }
        {
            lv_draw_rect_dsc_t d;
            lv_draw_rect_dsc_init(&d);
            d.radius = VHUD_R;
            d.bg_opa = LV_OPA_TRANSP;
            d.border_color = lvu_rgb(lvu_host.light ? 0x000000 : 0xFFFFFF);
            d.border_width = 1;
            d.border_opa = (lv_opa_t)((lvu_host.light ? 18 : 52) * vhud.opa / 255);
            lv_draw_rect(l, &d, &a);
        }
        if (vhud.max_vol > 0 && vhud.max_vol < 100) {
            int mx = LV_CLAMP(0, vhud.max_vol * w / 100 - 1, w - 2);
            int r = VHUD_R, half = r - VH_TICK_INSET, d1 = mx < w - 1 - mx ? mx : w - 1 - mx;
            int d2 = (mx + 1) < w - 2 - mx ? (mx + 1) : w - 2 - mx;
            if (d2 < d1) d1 = d2;
            if (d1 < r) {
                int dx2 = 2 * r - (2 * d1 + 1), v = r * r - dx2 * dx2 / 4, ch = 0;
                while ((ch + 1) * (ch + 1) <= v) ++ch;
                if (ch - 1 < half) half = ch - 1;
            }
            if (half > 0)
                lvu_put_fill(l, x + mx, y + r - half, 2, 2 * half, lvu_host.light ? 0x8E8E93 : 0x6A6A6E, vhud.opa, 0);
        }
        ix = x + VH_ICON_CX - VB_ICON / 2, iy = y + (h - VB_ICON) / 2;
        if (ic_fill && fw > ix - x) {
            lv_area_set(&clip, x, y, x + fw - 1, y + h - 1);
            if (vhud_clip_intersect(&clip, &clip, &old_clip)) {
                l->_clip_area = clip;
                lvu_put_image(l, ic_fill, ix, iy, 256, vhud.opa);
                l->_clip_area = old_clip;
            }
        }
        if (ic_track && fw < ix - x + VB_ICON) {
            lv_area_set(&clip, x + fw, y, x + w - 1, y + h - 1);
            if (vhud_clip_intersect(&clip, &clip, &old_clip)) {
                l->_clip_area = clip;
                lvu_put_image(l, ic_track, ix, iy, 256, vhud.opa);
                l->_clip_area = old_clip;
            }
        }
        lv_snprintf(vbuf, sizeof vbuf, "%d", vhud.val);
        tw = lvu_text_w(vbuf, VH_NUM_PX);
        nx = x + VH_NUM_R - tw;
        num_fill = (lvu_host.light ? 0xFFFFFFu : 0x161616u) | (unsigned)(255 - vhud.opa) << 24;
        num_track = (lvu_host.light ? 0x5A5A60u : 0x98989Du) | (unsigned)(255 - vhud.opa) << 24;
        if (fw > nx - x) {
            lv_area_set(&clip, x, y, x + fw - 1, y + h - 1);
            if (vhud_clip_intersect(&clip, &clip, &old_clip)) {
                l->_clip_area = clip;
                lvu_put_text(l, vbuf, nx, y, tw + 2, h, VH_NUM_PX, num_fill, LV_TEXT_ALIGN_LEFT, 1);
                l->_clip_area = old_clip;
            }
        }
        if (fw < nx - x + tw + 2) {
            lv_area_set(&clip, x + fw, y, x + w - 1, y + h - 1);
            if (vhud_clip_intersect(&clip, &clip, &old_clip)) {
                l->_clip_area = clip;
                lvu_put_text(l, vbuf, nx, y, tw + 2, h, VH_NUM_PX, num_track, LV_TEXT_ALIGN_LEFT, 1);
                l->_clip_area = old_clip;
            }
        }
    }
}

static void vhud_step(void) {
    unsigned now;
    int dt, end, hidden_y, rest_y = lvu_h > LVU_H ? 10 : VHUD_Y, ny, nopa, dirty = 0;
    if (!vhud.on || !vhud.obj) return;
    now = lvu_host.now_ms();
    dt = (int)(now - vhud.start);
    end = (int)vhud.hold + VHUD_OUT_MS;
    if (dt < 0) dt = 0;
    if (dt >= end) {
        vhud.on = 0, vhud.opa = 0, vhud.cur_x10 = vhud.tgt_x10;
        lv_obj_set_hidden(vhud.obj, 1);
        return;
    }
    hidden_y = -VHUD_H - 12;
    if (!vhud.no_in && dt < VHUD_IN_MS) {
        int rem = 1024 - dt * 1024 / VHUD_IN_MS;
        int ease = 1024 - ((rem * rem >> 10) * rem >> 10);
        ny = hidden_y + (rest_y - hidden_y) * ease / 1024;
        nopa = ease * 255 / 1024;
    } else if (dt < (int)vhud.hold) {
        ny = rest_y, nopa = 255;
    } else {
        int k = (dt - (int)vhud.hold) * 1024 / VHUD_OUT_MS;
        int ease = (k * k) >> 10;
        ny = rest_y + (hidden_y - rest_y) * ease / 1024;
        nopa = 255 - ease * 255 / 1024;
    }
    if (vhud.cur_x10 != vhud.tgt_x10) {
        int step_ms = vhud.last_ms ? (int)LV_MIN(now - vhud.last_ms, 64u) : 16;
        int diff = vhud.tgt_x10 - vhud.cur_x10;
        int delta = diff * LV_MIN(step_ms * 10, 1000) / 400;
        if (LV_ABS(diff) <= 3 || LV_ABS(delta) >= LV_ABS(diff))
            vhud.cur_x10 = vhud.tgt_x10;
        else
            vhud.cur_x10 += delta ? delta : (diff > 0 ? 1 : -1);
        dirty = 1;
    }
    vhud.last_ms = now;
    if (ny != vhud.y || nopa != vhud.opa) {
        vhud.y = ny, vhud.opa = nopa;
        lv_obj_set_y(vhud.obj, ny);
        dirty = 1;
    }
    if (dirty) lv_obj_invalidate(vhud.obj);
}

static int vhud_animating(void) {
    int dt;
    if (!vhud.on || !vhud.obj) return 0;
    dt = (int)(lvu_host.now_ms() - vhud.start);
    return (!vhud.no_in && dt < VHUD_IN_MS) || dt >= (int)vhud.hold || vhud.cur_x10 != vhud.tgt_x10;
}

void lvu_volhud(int val, int max_vol, unsigned start, unsigned hold, unsigned gen) {
    int was_up;
    if (!core.disp) return;
    val = LV_CLAMP(0, val, 100);
    if (!vhud.obj) {
        vhud.obj = lvu_box(lv_layer_top(), VHUD_X, -64, VHUD_W, VHUD_H);
        lv_obj_add_event_cb(vhud.obj, vhud_draw, LV_EVENT_ALL, NULL);
    }
    was_up = vhud.on && vhud.opa >= 200;
    vhud.val = val, vhud.max_vol = max_vol;
    vhud.tgt_x10 = val * 10;
    if (!was_up) vhud.cur_x10 = vhud.tgt_x10;
    vhud.start = start, vhud.hold = hold, vhud.last_ms = lvu_host.now_ms(), vhud.gen = gen, vhud.on = 1;
    vhud.no_in = was_up || (int)(vhud.last_ms - start) >= VHUD_IN_MS;
    vhud.y = -999, vhud.opa = -1;
    lv_obj_set_pos(vhud.obj, VHUD_X, lvu_h > LVU_H ? 10 : VHUD_Y);
    lv_obj_set_size(vhud.obj, VHUD_W, VHUD_H);
    lv_obj_set_hidden(vhud.obj, 0);
    lv_obj_move_foreground(vhud.obj);
    vhud_step();
}

void lvu_volhud_hide(void) {
    if (!vhud.on) return;
    vhud.on = 0, vhud.opa = 0, vhud.cur_x10 = vhud.tgt_x10;
    if (vhud.obj) lv_obj_set_hidden(vhud.obj, 1);
}

int lvu_moving(void) {
    return core.disp && (lvu_host.view->moving() || seg_moving() || toast_animating() || vhud_animating());
}

int lvu_busy(void) {
    /* Reopening the view clears both queues, including actions still waiting for dispatch. */
    return core.disp && (core.down || core.head != core.tail || core.atail != core.ahead || lvu_moving());
}

void lvu_refr_now(void) {
    if (!core.disp) return;
    core.out = 0;
    lv_refr_now(core.disp);
    if ((core.out & LVU_DREW) && !core.y0) lvn_over();
}

int lvu_tick(int area[4]) {
    unsigned start, end;
    int moving;
    if (!core.disp) return 0;
    core.out = core.atail != core.ahead ? LVU_ACT : 0;
    start = lvu_host.now_us();
    do lv_indev_read(lvu_indev); /* once a tick without a touch too: the release's momentum runs from here */
    while (core.head != core.tail);
    seg_step();
    toast_step();
    vhud_step();
    if (lvu_host.view->step) lvu_host.view->step();
    lv_timer_handler();
    if ((core.out & LVU_DREW) && !core.y0) lvn_over();
    end = lvu_host.now_us();
    moving = lvu_moving();
    if ((core.out & LVU_DREW) && moving) {
        note_draw(&core.stats[core.set], end - start, core.was_moving ? start - core.last : 0);
        note_draw(&core.shown, end - start, core.was_moving ? start - core.last : 0);
        core.last = start;
    }
    if (core.shown.frames && (!moving || start - core.last_perf >= PERF_MS * 1000)) {
        if (lvu_host.view->perf) lvu_host.view->perf(&core.shown);
        lv_memzero(&core.shown, sizeof core.shown);
        core.last_perf = start;
    }
    core.was_moving = moving;
    if (core.out & LVU_DREW)
        area[0] = core.x0, area[1] = core.y0, area[2] = core.x1 - core.x0, area[3] = core.y1 - core.y0;
    return core.out;
}

void lvu_blit(unsigned us) {
    lvu_stats *s = &core.stats[core.set];
    if (!core.was_moving) return;
    ++s->blits, s->blit_sum += us;
    if (us > s->blit_max) s->blit_max = us;
}

const lvu_stats *lvu_stats_of(int set) { return &core.stats[set]; }

void lvu_heap(unsigned *used, unsigned *peak) {
    lv_mem_monitor_t m;
    *used = *peak = 0;
    if (!core.disp) return;
    lv_mem_monitor(&m);
    *used = (unsigned)(m.total_size - m.free_size), *peak = (unsigned)m.max_used;
}

void lvu_glyph_clear(void) {
    int i;
    for (i = 0; i < 2; ++i) {
        if (gcache.store[i].slot) lv_memzero(gcache.store[i].slot, GLYPHS * sizeof *gcache.store[i].slot);
        gcache.store[i].n = gcache.store[i].used = 0;
    }
}

void lvu_cache_drop(void) {
    void (*release)(void *) = gcache.release;
    int i;
    if (release) {
        for (i = 0; i < 2; ++i) {
            if (gcache.store[i].slot) release(gcache.store[i].slot);
            if (gcache.store[i].bits) release(gcache.store[i].bits);
        }
    }
    lv_memzero(&gcache, sizeof gcache);
}

void lvu_relight(int light, int tinted, int accent_id, unsigned accent) {
    lv_obj_t *scr;
    if (!core.disp) return;
    lvu_host.light = light;
    lvu_host.tinted = tinted;
    lvu_host.accent_id = accent_id;
    lvu_host.accent = accent;
    pal_init();
    core.pics = 0;
    scr = lv_screen_active();
    if (scr) {
        if (lv_obj_get_style_bg_opa(scr, 0) > LV_OPA_TRANSP) lv_obj_set_style_bg_color(scr, lvu_rgb(lvu_pal.bg), 0);
        lv_obj_invalidate(scr);
    }
    if (tst.on && tst.obj) lv_obj_invalidate(tst.obj);
    if (vhud.on && vhud.obj) lv_obj_invalidate(vhud.obj);
}

int lvu_open(const lvu_page *page) {
    lv_obj_t *scr;
    int i, ok = 1;
    if (core.disp) return -1;
    lv_memzero(&core, sizeof core);
    lv_memzero(&tst, sizeof tst);
    lv_memzero(&vhud, sizeof vhud);
    lvu_over = 0;
    lvu_h = page->h > 0 ? page->h : LVU_H;
    lvu_alpha = 255;
    lvu_morph_accepted = lvu_morph_closed = 0;
    lvu_host = *page;
    pal_init();
    core.pool = page->alloc(LV_MEM_SIZE);
    gcache.release = page->release;
    for (i = 0; i < 2; ++i) {
        if (!gcache.store[i].slot) gcache.store[i].slot = page->alloc(GLYPHS * sizeof *gcache.store[i].slot);
        if (!gcache.store[i].bits) gcache.store[i].bits = page->alloc(GLYPH_BYTES);
        ok = ok && gcache.store[i].slot && gcache.store[i].bits;
    }
    if (!core.pool || !ok) {
        if (!ok) lvu_cache_drop();
        lvu_close();
        return -1;
    }
    lvu_gestures(NULL, 0, 0);
    lv_init();
    lvu_fast_blend_init();
    lv_tick_set_cb(on_clock);
    core.disp = lv_display_create(LVU_W, lvu_h);
    lv_display_set_flush_cb(core.disp, on_flush);
    lv_display_set_buffers_with_stride(core.disp, page->fb, NULL, (uint32_t)(page->pitch * lvu_h * 4),
                                       (uint32_t)page->pitch * 4, LV_DISPLAY_RENDER_MODE_DIRECT);
    lv_display_add_event_cb(core.disp, on_frame, LV_EVENT_REFR_START, NULL);
    lvu_indev = lv_indev_create();
    lv_indev_set_type(lvu_indev, LV_INDEV_TYPE_POINTER);
    lv_indev_set_mode(lvu_indev, LV_INDEV_MODE_EVENT); /* read from lvu_tick, in step with the frame */
    lv_indev_set_read_cb(lvu_indev, on_read);
    scr = lv_screen_active();
    lv_obj_set_style_bg_opa(scr, LV_OPA_COVER, 0);
    lv_obj_set_style_bg_color(scr, lvu_rgb(lvu_pal.bg), 0);
    lv_obj_set_scrollable(scr, false);
    page->view->build();
    return 0;
}

void lvu_close(void) {
    void (*release)(void *) = lvu_host.release;
    if (core.disp) lv_deinit();
    core.disp = NULL, lvu_indev = NULL;
    lv_memzero(&tst, sizeof tst);
    lv_memzero(&vhud, sizeof vhud);
    lvm_reset();
    lvn_reset();
    lyq_reset();
    lve_reset();
    lvcf_reset();
    lvc_tabs_reset();
    lvc_numpad_reset();
    lvpix_reset();
    if (core.pool) release(core.pool);
    if (core.scaled) release(core.scaled);
    amb_drop();
    amb_bg_drop();
    lvu_freeze_drop(NULL);
    core.scaled = NULL, core.pool = NULL;
}
