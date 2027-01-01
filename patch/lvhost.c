/* The stock side of the pages drawn by LVGL: the window, the bitmap LVGL draws in, the timer, the touches, the glyphs,
 * the theme images, the clock and the log (docs/modules/lvgl.md). A page's own file gives the rest (lvh_page).
 *
 * One view (lv_view) covers the window: it takes the touches and paints the bitmap. One page timer drives LVGL; nothing
 * runs while the screen is off or another window is on top. LVGL's callbacks only ask for an action (lvu_ask): the stock
 * call is made here, after LVGL has returned. LVGL's state is one for the payload: a page that another opens over keeps its
 * data and its last frame (lvhs), and LVGL starts again in it when it is back in front. So one slides over the other.
 */
#include "offsets.inc"
#include "stock.h"
#include "i18n.h"
#include "home.h"
#include "common.h"
#include "entries.h"
#include "palette.h"
#include "lvlists.h"
#include "lvlyr.h"
#include "playlists.h"
#include "lvhome.h"
#include "lyrics.h"

#define LVH_LOG_MAX (512 * 1024) /* cap opt-in /mnt/mmc/m1plus.log so it never grows unbounded */
#define LVH_TICK_MS \
    8 /* the main loop sleeps in steps of up to 8 ms: a longer period misses its step and drops frames */
#define LVH_REST_MS 20 /* nothing moves and no finger is down */
#define LVH_REST_AFTER 30 /* ticks */
#define LVH_DARK_IDLE_MS 4000u /* screen off, idle (not playing, no A-B Repeat): wake runs lvh_on_wake */
#define LVH_PICS 128
#define LVH_PIC_NAME 48
#define LVH_PIC_KEEP 96 /* trim oldest cached UI icons between pages above this count */
#define LVH_LOG_FRAMES 60 /* fewer new ones are not worth a block of Home's log */
#define LVH_UNDER 8 /* the pages that can wait under the one in front */
#define LVH_LSTACK 3 /* parent snapshots kept for interactive internal left-edge swipe back */
#define LVH_SLIDE_MS 300
#define LVH_FADE_MS 220 /* smooth theme/accent crossfade duration */
#define LVH_BOOT_FADE_MS 260 /* smooth Home fade-in from the black boot transition */
#define LVH_FADE_ROWS \
    45 /* 320 x 45 RGBA blend strip (57.6 KB, 10 strips cover 450 px) */ /* one page over another, or away from it */
#define LVH_EDGE 18 /* a contact that begins this near to the left edge can pull the page away */
#define LVH_EDGE_SLOP 8
#define LVH_NAP_SLOP 10
#define LVH_BACK_W 52
#define LVH_STANDS 12 /* px: a page that slides takes a finger this near its place; under half a key's pitch */

/* The panel, read beside AWTK (stock's reader takes no EVIOCGRAB): tslib's dejitter averages four samples and its pthres
 * drops the first one, which the driver reports with pressure 1 and 0 in one frame (docs/modules/lvgl.md). */
#define LVH_PANEL "/dev/input/event3"
#define LVH_NONBLOCK 0x80 /* O_NONBLOCK on MIPS */
#define LVH_SCLOCKID 0x800445a0u /* EVIOCSCLOCKID: this descriptor's times are CLOCK_MONOTONIC, less lvh.skew */
#define LVH_GABS_PRESS 0x40184558u /* MIPS EVIOCGABS(ABS_PRESSURE): resync pressed state on overflow or silence */
#define LVH_STUCK_MS 250 /* if LVH_ON has no panel events this long, poll EVIOCGABS(ABS_PRESSURE) */
#define LVH_LONE_MS \
    40 /* the second frame comes after 12 ms; none by now: the contact had one, and reports no release */
enum { LVH_UP, LVH_FIRST, LVH_ON, LVH_OTHER }; /* no contact; a first frame of pressure 1 and 0; a contact; another's */

/* The driver's parameter: 1 (stock) has FBIOPAN_DISPLAY wait until the panel has the frame, about 17 ms in which the UI
 * thread could draw the next one. 0: the next call waits, for the frame before. */
#define LVH_SYNC "/sys/module/soc_fb/parameters/pan_display_sync"

typedef struct {
    unsigned s, us;
    unsigned short type, code;
    int value;
} lvh_event_t; /* struct input_event */

typedef struct {
    short x, y;
    unsigned short w, h, advance;
    unsigned char format, pitch;
    const unsigned char *data;
} lvh_glyph_t; /* AWTK's glyph_t */

static struct {
    const lvh_page *page;
    void *win, *view, *bitmap;
    unsigned timer, period, opened, open_us;
    int quiet, down, away, dark, covered;
    int panel, contact, x, y, pressed, seen, drop; /* the descriptor + 1; LVH_UP ..; frame; skipping SYN_DROPPED tail */
    unsigned contacts, others; /* since the page opened; those that began on the status bar */
    unsigned skew; /* ms: CLOCK_MONOTONIC less time_now_ms, which counts from the UI's start */
    unsigned first, last_ev; /* when the contact's first frame came; when the panel last read an event (time_now_ms) */
    int async; /* pan_display_sync is 0 now */
    unsigned bar; /* the status bar's colour; ~0: another window had it */
    void *bar_bmp; /* 320 x LVU_OVER RGBA8888 strip for m1_bar_under */
    const unsigned *bar_src; /* last pixel source written into bar_bmp */
    unsigned bar_gen;
    int bar_px_on, bar_px_auto, bar_px_bound, bar_dim;
    const unsigned *seed; /* overlay frame-0 pixels copied into lvh.bitmap at open */
    int asleep; /* in front again, LVGL not started yet: the last frame shows */
    int blind; /* it comes back as another view than its frame's: no touch counts until that one shows */
    int leaving; /* its window is closed; stock ends it from an idle, after a paint of the one under it, perhaps */
    struct {
        int on, tap, x, y;
    } nap; /* a contact while the page is asleep, or above it; a whole tap waits for LVGL */
    int direct; /* it opened from the LVGL page under it, not from a stock-drawn one between them */
    int overlay; /* 1: floating overlay (no horizontal slide in/out) */
    int sheet; /* 1: modal sheet (slides up from bottom on open, drops down on close) */
    int full; /* 1: 320 x 480 fullscreen window (m1plus_lvgl_fs, no status bar) */
    struct {
        int on, open;
        lvu_morph from; /* (its under and start_open are lvh_draw's) */
    } morph; /* hero cover morph from the parked page below */
    unsigned look; /* the palette and the font LVGL started with */
    unsigned said; /* lvh_bar's explicit page colour, a scrim apart */
    unsigned over_bar; /* temporary overlay colour (Now Playing / Queue); never overwrites said or bar_px */
    int over_bar_on;
    unsigned bar_rgb; /* last visible status bar RGB (used as crossfade start on theme change) */
    unsigned logged; /* Home: the frames the log has */
    struct {
        int on; /* 1 this page comes over the one under it, -1 the one that was over it goes, 2 it goes back in place */
        int from, at; /* 0..1024: how far the upper page covers the lower, as it began and now */
        int push; /* 1: ghost is the lower (outgoing) page under lvh.bitmap; 0: ghost is the upper (closing) page */
        int vert; /* 1: vertical bottom-sheet slide instead of horizontal push/pop */
        int own_ghost; /* 1: ghost is owned by the active slide; 0: borrowed from lstack[] */
        int ledge; /* 1: finger is dragging an internal subpage from the left edge */
        int ledge_at; /* slide.at + 1 saved on commit so lvh_slide_local(-1) continues without a jump */
        unsigned t0;
        void *ghost; /* the frame of the page that goes */
        void *lstack[LVH_LSTACK]; /* parent subpage snapshots for interactive left-edge reveal */
        int lstack_n;
    } slide;
    struct {
        int on, at; /* 1 while crossfading after a theme/accent switch or Home open; at: 0..256 */
        unsigned t0, dur, bar_from, bar_now; /* the status bar: the colour it left, and the one it has */
        int bar_on; /* it fades too, to the colour the page wants by then */
        int ask; /* the page has not said its colour in the new theme yet */
        void *old, *strip; /* old: 320x450 old-theme (or black) snapshot; strip: 320x45 blend scratch */
    } fade;
    struct {
        int on, x, y, last; /* 1 the contact began on the left edge, 2 it pulls the page */
        unsigned ms, before; /* when it was at x last, and at the place before */
        int was;
    } edge;
    struct {
        unsigned n, work, before, after, tick_end, paint_end; /* us: covers, tick to paint, paint to the next tick */
    } part;
    void (*sleep_cb)(void); /* fired when page is actually covered by another window */
} lvh __attribute__((section(".scratch")));

/* The pages under the one in front, the nearest last. */
static struct {
    struct {
        const lvh_page *page;
        void (*sleep_cb)(void);
        void *win, *view, *bitmap, *bar_bmp, *over_strip_bmp;
        const unsigned *over_strip;
        unsigned opened, bar_said, over_bar, look, drawn; /* drawn: the look its bitmap has (lvh_under_relight) */
        int direct, bar_px_on, over_bar_on, sheet, full;
        int morph_on;
        lvu_morph morph_from;
        int bare; /* it was asked for itself, and its frame is not what it comes back as (lvh_bare) */
        void *own, *over; /* the page's data while it is open again above; its album's and its player's */
    } under[LVH_UNDER];
    int n;
    int turn; /* another page has LVGL: a tick that sees it change is the old page's and ends */
    int acting; /* inside a tick, whose timer ends with the tick and must not be removed */
    void *leave_bar_bmp; /* parked under-page's bar strip while a fullscreen page is leaving (before EVT_DESTROY) */
    struct {
        int armed;
        lvu_morph from;
    } morph_req;
} lvhs __attribute__((section(".scratch")));

/* UI icon cache persisted across LVGL window stack switches; flushed on theme/language change or full exit. */
static struct {
    unsigned look;
    int n, have_look;
    struct {
        char name[LVH_PIC_NAME];
        unsigned turn;
        lvu_pic pic;
    } ent[LVH_PICS];
} lvh_pics __attribute__((section(".scratch")));

static void lvh_pics_clear(void) {
    int i;
    for (i = 0; i < lvh_pics.n; ++i) free((void *)lvh_pics.ent[i].pic.px);
    lvh_pics.n = 0;
}

static void lvh_pics_trim(void) {
    int i, w = 0;
    unsigned keep;
    if (lvh_pics.n <= LVH_PIC_KEEP) return;
    keep = (unsigned)lvhs.turn > 1u ? (unsigned)lvhs.turn - 1u : 0u;
    for (i = 0; i < lvh_pics.n; ++i) {
        if (lvh_pics.ent[i].turn >= keep)
            lvh_pics.ent[w++] = lvh_pics.ent[i];
        else
            free((void *)lvh_pics.ent[i].pic.px);
    }
    lvh_pics.n = w;
    if (lvh_pics.n > LVH_PIC_KEEP) lvh_pics_clear();
}

static void lvh_caches_drop(void) {
    lvh_pics_clear();
    lvh_pics.have_look = 0;
    lvu_cache_drop();
}

static void lvh_slide(int on, int from);
static int lvh_can_pull(void);
static void lvh_pulled(int kind, int x, int y, unsigned ms);
static int lvh_h(void) { return lvh.full ? LVU_FS_H : LVU_H; }
static int lvh_under_h(int i) { return lvhs.under[i].full ? LVU_FS_H : LVU_H; }

unsigned lvh_us(void) {
    int t[2] = {0, 0};
    clock_gettime(1, t);
    return (unsigned)t[0] * 1000000u + (unsigned)t[1] / 1000u;
}

static unsigned lvh_ms(void) { return time_now_ms(); }
static void *lvh_alloc(unsigned n) { return calloc(n, 1); }
static void lvh_release(void *p) { free(p); }

/* n bytes of a page's data and those put away for it change places. */
static void lvh_swap(void *live, void *kept, unsigned n) {
    unsigned char *a = live, *b = kept, t;
    while (n--) t = *a, *a++ = *b, *b++ = t;
}

/* The same for the album page and the player over page i. */
static void lvh_swap_over(int i) {
    static void *(*const data[4])(unsigned *) = {lvt_data, lvp_data, lvly_data, lvin_data};
    unsigned char *at = lvhs.under[i].over;
    unsigned n = 0;
    int k;
    for (k = 0; k < 4; ++k, at += n) {
        void *live = data[k](&n);
        lvh_swap(live, at, n);
    }
}

static unsigned lvh_over_size(void) {
    unsigned a, b, c, d;
    lvt_data(&a), lvp_data(&b), lvly_data(&c), lvin_data(&d);
    return a + b + c + d;
}

/* The glyphs of the UI's own font, and the theme's images. */
/* Asked for each time, never kept: a language or theme change frees every font object (0x67b4dc), and the page in front
 * goes on until an idle closes it. LVGL keeps the glyphs, so only a new one comes here. */
static void *lvh_font(void) {
    void *fm = font_manager();
    return fm ? font_manager_get_font(fm, "default", 0) : (void *)0;
}

static int lvh_glyph(unsigned ch, unsigned size, lvu_glyph *out) {
    void *font;
    lvh_glyph_t g;
    if ((ch >= 0xFE00u && ch <= 0xFE0Fu) || (ch >= 0x200Bu && ch <= 0x200Fu) || ch == 0x2060u || ch == 0xFEFFu) {
        memset(out, 0, sizeof *out);
        return 0;
    }
    font = lvh_font();
    if (!font) return -1;
    memset(&g, 0, sizeof g);
    if (font_get_glyph(font, ch, size, &g)) {
        /* Stock fills in the advance but fails for every glyph without ink except U+0020: LVGL would draw its box for a missing glyph. */
        if (ch != 0xA0u && ch != 0x3000u && !(ch >= 0x2000u && ch <= 0x200Au)) return -1;
        memset(out, 0, sizeof *out);
        out->advance = g.advance;
        return 0;
    }
    out->x = g.x, out->y = g.y, out->w = g.w, out->h = g.h, out->advance = g.advance;
    out->data = g.format == GLYPH_FORMAT_ALPHA ? g.data : (const unsigned char *)0;
    return 0;
}

static int lvh_bold_glyph(unsigned ch, unsigned size, lvu_glyph *out) {
    lvh_glyph_t g;
    void *font = ly_font();
    if (!font || font_get_glyph(font, ch, size, &g)) return -1;
    out->x = g.x, out->y = g.y, out->w = g.w, out->h = g.h, out->advance = g.advance;
    out->data = g.format == GLYPH_FORMAT_ALPHA ? g.data : (const unsigned char *)0;
    return 0;
}

static void lvh_metrics(unsigned size, int *ascent, int *descent) {
    short v[4] = {0, 0, 0, 0};
    void *font = lvh_font();
    if (font) font_get_vmetrics(v, font, size);
    *ascent = v[0] > 0 ? v[0] : (int)size;
    *descent = v[1] < 0 ? v[1] : 0;
}

/* The select marks as m1_make_mark has them (the accent), and masks in their colours. */
static void *lvh_made(const char *name) {
    if (!strcmp(name, "unselect") || !strcmp(name, "selected")) return m1_make_mark(lvh.win, name);
    if (!strcmp(name, "partial")) return playlists_partial();
    if (!strcmp(name, "star")) return playlists_star();
    if (!strcmp(name, "handle")) return rowmenu_make_bmp(lvh.win, "sg_handle", SG_HANDLE_PX, SG_HANDLE_RGB);
    if (!strcmp(name, "padd")) return rowmenu_make_bmp(lvh.win, "sg_padd", RM_DOTS_PX, 0x00ffffffu);
    if (!strcmp(name, "cross")) return m1_make_cross();
    return rowmenu_make_bmp(lvh.win, "sg_pdone", RM_DOTS_PX, SG_HANDLE_RGB);
}

static unsigned lvh_unflip(unsigned v, unsigned a, int premul) {
    if (!a) return 0;
    if (premul) {
        v = v * 255u / a;
        if (v > 255) v = 255;
    }
    v = v >= LIGHT_PAPER ? 0 : v <= LIGHT_INK ? 255 : (LIGHT_PAPER - v) * 255u / (LIGHT_PAPER - LIGHT_INK);
    return premul ? v * a / 255u : v;
}

static int lvh_pfx(const char *s, const char *p) {
    while (*p && *s == *p) ++s, ++p;
    return !*p;
}

static int lvh_has(const char *s, const char *sub) {
    for (; *s; ++s)
        if (lvh_pfx(s, sub)) return 1;
    return 0;
}

static const lvu_pic *lvh_pic(const char *name) {
    static const unsigned char at[4][4] = BITMAP_RGBA_AT;
    unsigned bitmap[32]; /* bitmap_t is 0x48 bytes */
    unsigned w, h, x, y, line, format, *px = (unsigned *)0;
    const unsigned char *data, *p, *o;
    const char *raw = name;
    lvu_pic *out;
    void *made = (void *)0, *bmp = bitmap;
    int dark = *name == '!', glyph = *name == '%', premul, i;
    for (i = 0; i < lvh_pics.n; ++i)
        if (!strcmp(lvh_pics.ent[i].name, raw)) {
            lvh_pics.ent[i].turn = (unsigned)lvhs.turn;
            return &lvh_pics.ent[i].pic;
        }
    if (dark || glyph) ++name;
    if (lvh_pics.n == LVH_PICS || strlen(raw) >= LVH_PIC_NAME) return (const lvu_pic *)0;
    out = &lvh_pics.ent[lvh_pics.n].pic;
    memset(bitmap, 0, sizeof bitmap);
    if (*name == '@') { /* one the stock side draws */
        made = bmp = lvh_made(name + 1);
        if (!made) return (const lvu_pic *)0;
        memcpy(bitmap, made, BITMAP_FORMAT + 2); /* (its size and format) */
    } else if (widget_load_image(lvh.win, name, bitmap))
        return (const lvu_pic *)0;
    w = bitmap[0], h = bitmap[1];
    format = (unsigned)(*(unsigned short *)((char *)bitmap + BITMAP_FORMAT)) - 1u;
    premul = *(unsigned short *)((char *)bitmap + BITMAP_FLAGS) & BITMAP_PREMULTI;
    data = format < 4 && w && h && w <= LVU_W && h <= (unsigned)lvh_h() ? bitmap_lock_buffer_for_read(bmp)
                                                                        : (const unsigned char *)0;
    if (data) {
        px = calloc(w * h, 4);
        line = bitmap_get_line_length(bmp), o = at[format];
        if (glyph && px) {
            /* Extract bare antialiased glyph from a glass button PNG (ah_nav_*, pod_nav_*, sg_bar_*) for native
             * LVGL Liquid Glass chrome: undo light flip on neutral pixels, unblend from flat dark glass. */
            int is_bar = lvh_pfx(name, "sg_bar_");
            int cx = w == 42 ? 21 : lvh_pfx(name, "pod_nav_") ? 37 : 30, rbox = is_bar ? 12 : 11;
            int off = lvh_has(name, "_off"), red = is_bar && (lvh_has(name, "del") || lvh_has(name, "one"));
            int gr = off ? 89 : 255, y0 = 21 - rbox, y1 = 21 + rbox, x0 = cx - rbox, x1 = cx + rbox;
            unsigned ink = red ? (pal_light() ? (0xffu | 0x3bu << 8 | 0x30u << 16) : (0xffu | 0x6bu << 8 | 0x6bu << 16))
                               : (pal_light() ? (0x16u | 0x16u << 8 | 0x16u << 16) : 0xffffffu);
            if (y0 < 0) y0 = 0;
            if (y1 >= (int)h) y1 = (int)h - 1;
            if (x0 < 0) x0 = 0;
            if (x1 >= (int)w) x1 = (int)w - 1;
            for (y = (unsigned)y0; y <= (unsigned)y1; ++y) {
                int bg = h > 1 ? 45 - 10 * (int)y / (int)(h - 1) : 40, den = 255 * gr - 209 * bg;
                for (x = (unsigned)x0, p = data + y * line + (unsigned)x0 * 4; x <= (unsigned)x1; ++x, p += 4) {
                    unsigned r = p[o[0]], g = p[o[1]], b = p[o[2]], a = p[o[3]], hi, lo, ga;
                    int num;
                    if (!a) continue;
                    if (premul) {
                        r = r * 255u / a, g = g * 255u / a, b = b * 255u / a;
                        if (r > 255) r = 255;
                        if (g > 255) g = 255;
                        if (b > 255) b = 255;
                    }
                    hi = r > g ? (r > b ? r : b) : (g > b ? g : b);
                    lo = r < g ? (r < b ? r : b) : (g < b ? g : b);
                    if (pal_light() && hi - lo <= LIGHT_SPREAD) r = lvh_unflip(r, 255, 0);
                    num = ((int)r * (int)a - bg * 209) * 255;
                    ga = num <= 0 ? 0 : (unsigned)(num / den);
                    if (ga > 255) ga = 255;
                    if (off) ga = ga * 90u / 255u;
                    if (ga) px[y * w + x] = ink | ga << 24;
                }
            }
        } else {
            int badge = pal_light() && lvh_pfx(name, "np_i_badge_");
            for (y = 0; px && y < h; ++y)
                for (x = 0, p = data + y * line; x < w; ++x, p += 4) {
                    unsigned r = p[o[0]], g = p[o[1]], b = p[o[2]], a = p[o[3]];
                    if (dark && pal_light() && a)
                        r = lvh_unflip(r, a, premul), g = lvh_unflip(g, a, premul), b = lvh_unflip(b, a, premul);
                    else if (badge && a)
                        r = r * 148u / 255u, g = g * 140u / 255u, b = b * 116u / 255u;
                    px[y * w + x] = r | g << 8 | b << 16 | a << 24;
                }
        }
        bitmap_unlock_buffer(bmp);
    }
    if (made) bitmap_destroy(made);
    if (!px) return (const lvu_pic *)0;
    snprintf(lvh_pics.ent[lvh_pics.n].name, LVH_PIC_NAME, "%s", raw);
    lvh_pics.ent[lvh_pics.n].turn = (unsigned)lvhs.turn;
    out->w = (int)w, out->h = (int)h, out->px = px;
    ++lvh_pics.n;
    return out;
}

/* The finger, from the panel itself. */
static int lvh_near(const int *p) { /* the contact is a tap still */
    return m1_abs(p[0] - lvh.nap.x) < LVH_NAP_SLOP && m1_abs(p[1] - lvh.nap.y) < LVH_NAP_SLOP;
}

/* The page in front is what shows at p, and it stands there but for a few px: a contact that begins on the page that goes,
 * or on a control far from the place it is drawn at yet, is nobody's. Back is at the same place on every page but Home
 * and always counts. (3: the finger holds the slide.) */
static int lvh_shows(const int *p) {
    int vert = lvh.slide.vert != 0, size = vert ? LVU_H : LVU_W, edge = size * (1024 - lvh.slide.at) / 1024;
    if (!lvh.slide.on || lvh.slide.on == 3) return 1;
    if (!lvh.page->lost && p[0] < LVH_BACK_W && p[1] < LVU_NAV_H) return 1;
    if (lvh.slide.ghost && !lvh.slide.push) return p[vert] < edge && (vert || (size - edge) / 3 <= LVH_STANDS);
    return p[vert] >= edge && edge <= LVH_STANDS;
}

static void lvh_contact(int kind, unsigned ms) {
    int p[2] = {lvh.x, lvh.y};
    if (disp_rotate()) p[0] = LVU_W - 1 - p[0], p[1] = LVU_FS_H - 1 - p[1];
    widget_to_local(lvh.view, p);
    lvh.contacts += kind == LVU_DOWN;
    if (kind == LVU_DOWN && (p[1] < 0 || p[1] >= lvh_h())) { /* the status bar's */
        ++lvh.others;
        lvh.nap.on = lvp_over(), lvh.nap.x = p[0], lvh.nap.y = p[1];
        if (!lvh.nap.on) lvh.contact = LVH_OTHER;
        return;
    }
    if (kind == LVU_DOWN && !lvh_shows(p)) {
        lvh.contact = LVH_OTHER;
        return;
    }
    if (lvh.nap.on) { /* ... a page's that is there too: a tap is its own, a pull the Control Center's */
        if (!lvh_near(p))
            lvh.nap.on = 0, lvh.contact = LVH_OTHER;
        else if (kind == LVU_UP)
            lvh.nap.on = 0, lvh.nap.tap = 1;
        return;
    }
    lvh.quiet = 0;
    if (kind == LVU_DOWN && p[0] < LVH_EDGE && lvh_can_pull()) {
        lvh.edge.on = 1, lvh.edge.x = lvh.edge.last = lvh.edge.was = p[0], lvh.edge.y = p[1];
        lvh.edge.ms = lvh.edge.before = ms;
        return;
    }
    if (lvh.edge.on)
        lvh_pulled(kind, p[0], p[1], ms);
    else
        lvu_touch(kind, p[0], p[1], ms);
}

static void lvh_panel_frame(unsigned ms) {
    int on = lvh.pressed || lvh.seen;
    if (lvh.seen && !lvh.pressed && lvh.contact != LVH_UP) { /* a first frame: the contact before had no release */
        if (lvh.contact != LVH_OTHER) lvh_contact(LVU_UP, ms);
        lvh.contact = LVH_UP;
    }
    if (on && lvh.contact == LVH_UP) {
        lvh.contact = lvh.pressed ? LVH_ON : LVH_FIRST, lvh.first = ms; /* pressed still: its release will come */
        lvh_contact(LVU_DOWN, ms);
    } else if (on && lvh.contact != LVH_OTHER) {
        lvh.contact = LVH_ON;
        lvh_contact(LVU_MOVE, ms);
    } else if (!on && lvh.contact != LVH_UP) {
        if (lvh.contact != LVH_OTHER) lvh_contact(LVU_UP, ms);
        lvh.contact = LVH_UP;
    }
    lvh.seen = 0;
}

static void lvh_panel_abort(int next_contact) {
    lvh.nap.on = 0;
    if (lvh.contact == LVH_FIRST || lvh.contact == LVH_ON) {
        if (lvh.edge.on == 1)
            lvh.edge.on = 0; /* (never reached the page: drop it, do not synthesize a tap) */
        else
            lvh_contact(LVU_ABORT, time_now_ms());
        if (lvh.edge.on == 4) lvh.edge.on = 0, lvh_slide(2, lvh.slide.at);
    }
    lvh.contact = next_contact;
}

/* Every frame since the last call; `keep` 0 throws them away (another window is in front). */
static void lvh_panel(int keep) {
    lvh_event_t e[32];
    int n, i, got = 0;
    unsigned now = time_now_ms();
    if (!lvh.panel) return;
    if (!keep) {
        lvh.nap.on = 0;
        if (lvh.contact == LVH_FIRST || lvh.contact == LVH_ON) lvh_panel_abort(LVH_OTHER);
    }
    do {
        n = (int)read(lvh.panel - 1, e, sizeof e);
        if (n > 0) got = 1;
        for (i = 0; i < n / (int)sizeof *e; ++i) {
            if (e[i].type == 0 && e[i].code == 3) { /* EV_SYN / SYN_DROPPED: evdev buffer overflow */
                int abs[6] = {0};
                int held = ioctl(lvh.panel - 1, LVH_GABS_PRESS, abs) == 0 && abs[0] > 0;
                lvh_panel_abort(held ? LVH_OTHER : LVH_UP);
                lvh.pressed = held, lvh.seen = 0, lvh.drop = 1;
                continue;
            }
            if (lvh.drop) {
                if (e[i].type == 0 && e[i].code == 0) lvh.drop = 0;
                continue;
            }
            if (e[i].type == 3 && e[i].code == 0) lvh.x = e[i].value; /* EV_ABS: ABS_X, ABS_Y, ABS_PRESSURE */
            if (e[i].type == 3 && e[i].code == 1) lvh.y = e[i].value;
            if (e[i].type == 3 && e[i].code == 24) lvh.pressed = e[i].value > 0, lvh.seen |= lvh.pressed;
            if (e[i].type != 0 || e[i].code != 0) continue;
            if (keep)
                lvh_panel_frame(e[i].s * 1000 + e[i].us / 1000 - lvh.skew);
            else
                lvh.contact = lvh.pressed || lvh.seen ? LVH_OTHER : LVH_UP, lvh.seen = 0; /* (its rest is not ours) */
        }
    } while (n == (int)sizeof e);
    lvh.drop = 0;
    if (got) lvh.last_ev = now;
    if (lvh.contact == LVH_FIRST && (int)(now - lvh.first) > LVH_LONE_MS) {
        lvh_contact(LVU_UP, lvh.first + 12);
        lvh.contact = LVH_UP;
    } else if (lvh.contact == LVH_OTHER && !lvh.pressed && (int)(now - lvh.last_ev) > LVH_LONE_MS) {
        lvh.contact = LVH_UP; /* another's of one frame: the next contact is not the rest of it */
    } else if (keep && lvh.contact == LVH_ON && (int)(now - lvh.last_ev) >= LVH_STUCK_MS) {
        int abs[6] = {0};
        lvh.last_ev = now;
        if (ioctl(lvh.panel - 1, LVH_GABS_PRESS, abs) == 0 && abs[0] <= 0) {
            lvh_panel_abort(LVH_UP);
            lvh.pressed = lvh.seen = 0;
        }
    }
}

static void lvh_panel_open(void) {
    int t[2] = {0, 0}, clock = 1, fd = open(LVH_PANEL, O_RDONLY | LVH_NONBLOCK, 0);
    if (fd < 0) return;
    if (ioctl(fd, LVH_SCLOCKID, &clock)) { /* its times would be the wall clock's: AWTK's touches serve */
        close(fd);
        return;
    }
    clock_gettime(1, t);
    lvh.skew = (unsigned)t[0] * 1000u + (unsigned)t[1] / 1000000u - time_now_ms();
    lvh.panel = fd + 1;
    lvh.last_ev = time_now_ms();
    lvh.drop = 0;
    lvh_panel(0);
}

/* The panel gets its frames while the next one is drawn, as long as the page moves (docs/modules/lvgl.md "Frames"). */
static void lvh_async(int on) {
    int fd;
    if (lvh.async == on || (fd = open(LVH_SYNC, O_WRONLY, 0)) < 0) return;
    if (write(fd, on ? "0" : "1", 1) == 1) lvh.async = on;
    close(fd);
}

/* What the pages with a cover's colour share. */
unsigned lvh_rgb(unsigned bgr) { return (bgr & 255) << 16 | (bgr & 0xff00) | (bgr >> 16 & 255); }

static unsigned lvh_ink(unsigned rgb) {
    if (!pal_active()) return rgb;
    return lvh_rgb(pal_map(0xff000000u | lvh_rgb(rgb))) & 0xffffff;
}

unsigned lvh_paper(void) { return pal_light() ? LIGHT_PAPER * 0x010101u : 0; }

unsigned lvh_mix(unsigned a, unsigned b, unsigned k) {
    unsigned i, v = 0;
    for (i = 0; i < 24; i += 8) v |= ((a >> i & 255) * (LVU_SHOWN - k) + (b >> i & 255) * k) / LVU_SHOWN << i;
    return v;
}

unsigned lvh_ground(unsigned bgr, unsigned y, unsigned a_top, unsigned a_bot, unsigned rows) {
    unsigned raw = m1_shade(bgr & 0xffffff, y, a_top, a_bot, rows);
    unsigned c = lvh_rgb(!pal_light() && y == 0 ? m1_bar_color(raw) : raw) & 0xffffff;
    int ch[3], top = 0, den, k, i, n;
    unsigned span = rows > 1 ? rows - 1 : 1, floor;
    if (!pal_light()) return c;
    c = lvh_rgb(bgr) & 0xffffff;
    for (i = 0; i < 3; ++i) {
        ch[i] = (int)(c >> (16 - 8 * i) & 255);
        if (ch[i] > top) top = ch[i];
    }
    den = top > 96 ? top : 96;
    if (y > span) y = span;
    /* Symmetric with Dark Mode's held deep tint: rich pastel top (50%) fading into a visible soft pastel ground (23%) */
    k = 128 - (int)((128 - 58) * y / span);
    floor = 460u + (630u - 460u) * y / span;
    for (i = 0; i < 3; ++i) {
        int v = top - (top - ch[i]) * (256 + 36) / 256;
        if (v < 0) v = 0;
        v = v * 255 / den;
        ch[i] = LIGHT_PAPER - (LIGHT_PAPER - v * LIGHT_PAPER / 255) * k / 255;
    }
    for (n = 0; n < 40; ++n) {
        unsigned lum =
            (2126u * (unsigned)(ch[0] * ch[0]) + 7152u * (unsigned)(ch[1] * ch[1]) + 722u * (unsigned)(ch[2] * ch[2])) /
            650250u;
        if (lum >= floor) break;
        for (i = 0; i < 3; ++i) ch[i] += (LIGHT_PAPER - ch[i] + 15) / 16;
    }
    return (unsigned)ch[0] << 16 | (unsigned)ch[1] << 8 | (unsigned)ch[2];
}

static unsigned lvh_bar_eff_page(const lvh_page *page, unsigned rgb);
static unsigned lvh_bar_eff(unsigned rgb);

static void lvh_bar_under_paint(void *canvas, int w, int h) {
    int bh = h < LVU_OVER ? h : LVU_OVER;
    if (!lvh.bar_bmp) return;
    if (lvh.bar_px_on && lvh.slide.on > 0 && (!lvh.slide.push || lvh.slide.ledge)) {
        int edge = w * (1024 - lvh.slide.at) / 1024;
        if (edge > 0) {
            unsigned bg = lvh.slide.ledge ? lvh_bar_eff_page(lvh.page, 0u)
                          : lvhs.n > 0 ? lvh_bar_eff_page(lvhs.under[lvhs.n - 1].page, lvhs.under[lvhs.n - 1].bar_said)
                                       : lvh_ink(0x000000u);
            canvas_set_fill_color(canvas, lvh_rgb(bg) | 0xff000000u);
            canvas_fill_rect(canvas, 0, 0, edge, bh);
        }
        if (edge < w) {
            int src[4] = {0, 0, w - edge, bh}, dst[4] = {edge, 0, w - edge, bh};
            canvas_draw_image(canvas, lvh.bar_bmp, src, dst);
        }
        return;
    }
    {
        int r[4] = {0, 0, w, bh};
        canvas_draw_image(canvas, lvh.bar_bmp, r, r);
    }
}

static void lvh_bar_px_set(const unsigned *px, unsigned gen, int dim, int automatic) {
    unsigned *dst;
    int i, keep;
    if (!lvh.win) return;
    if (!px) {
        if (lvh.bar_px_on || lvh.bar_px_bound) {
            lvh.bar_px_on = lvh.bar_px_auto = lvh.bar_px_bound = 0, lvh.bar_src = (const unsigned *)0, lvh.bar_gen = 0;
            m1_bar_under(lvh.win, (m1_bar_paint_t)0);
        }
        return;
    }
    if (dim < 0) dim = 0;
    if (dim > 255) dim = 255;
    if (lvh.bar_px_on && lvh.bar_src == px && lvh.bar_gen == gen && lvh.bar_dim == dim && lvh.bar_bmp) {
        lvh.bar_px_auto = automatic;
        if (!lvh.bar_px_bound && !lvh.over_bar_on) lvh.bar_px_bound = 1, m1_bar_under(lvh.win, lvh_bar_under_paint);
        return;
    }
    if (!lvh.bar_bmp) {
        lvh.bar_bmp = bitmap_create_ex(LVU_W, LVU_OVER, LVU_W * 4, BITMAP_RGBA8888);
        if (!lvh.bar_bmp) return;
        *(unsigned short *)((char *)lvh.bar_bmp + BITMAP_FLAGS) |= 1; /* OPAQUE */
    }
    dst = (unsigned *)bitmap_lock_buffer_for_write(lvh.bar_bmp);
    if (!dst) return;
    if (!dim) {
        memcpy(dst, px, LVU_W * LVU_OVER * 4);
    } else {
        keep = 255 - dim;
        for (i = 0; i < LVU_W * LVU_OVER; ++i) {
            unsigned p = px[i];
            unsigned r = (p & 255) * (unsigned)keep / 255;
            unsigned g = (p >> 8 & 255) * (unsigned)keep / 255;
            unsigned b = (p >> 16 & 255) * (unsigned)keep / 255;
            dst[i] = 0xff000000u | r | g << 8 | b << 16;
        }
    }
    bitmap_unlock_buffer(lvh.bar_bmp);
    lvh.bar_src = px, lvh.bar_gen = gen, lvh.bar_dim = dim, lvh.bar_px_on = 1, lvh.bar_px_auto = automatic,
    lvh.bar = ~0u;
    if (!lvh.over_bar_on) lvh.bar_px_bound = 1, m1_bar_under(lvh.win, lvh_bar_under_paint);
}

void lvh_bar_px(const unsigned *px) { lvh_bar_px_set(px, 0, lvm_shade(), 1); }

void lvh_bar_px_gen(const unsigned *px, unsigned gen) { lvh_bar_px_set(px, gen, lvm_shade(), 1); }

void lvh_bar_px_dim(const unsigned *px, int dim) { lvh_bar_px_set(px, 0, dim, 0); }

void lvh_seed(const unsigned *px) { lvh.seed = px; }

void lvh_morph_arm_from(const lvu_morph *from) {
    lvhs.morph_req.armed = from->side > 0;
    lvhs.morph_req.from = *from;
}

void lvh_morph_arm(int x, int y, int side) {
    lvu_morph from;
    memset(&from, 0, sizeof from);
    from.x = x, from.y = y, from.side = side;
    lvh_morph_arm_from(&from);
}

void lvh_morph_clear(void) { lvhs.morph_req.armed = 0; }

unsigned *lvh_snap(void) {
    const unsigned *src;
    unsigned *dst;
    if (!lvh.bitmap) return (unsigned *)0;
    src = lvh_pixels(lvh.bitmap);
    if (!src) return (unsigned *)0;
    if (lvh.full) src += LVU_W * LVU_OVER;
    dst = calloc(LVU_W * LVU_H, 4);
    if (dst) memcpy(dst, src, LVU_W * LVU_H * 4);
    return dst;
}

static int lvh_playing(void) { return mclGetPlayStatus() == MB_PLAYING; }

static unsigned lvh_light_acc(void) {
    static const unsigned la[ACC_COUNT] = {0, 0xFA233B, 0xE88500, 0x28A745, 0x0099B8, 0xAF52DE, 0xA38240};
    int id = pal_accent();
    return id > 0 && id < ACC_COUNT ? la[id] : 0u;
}

static unsigned lvh_mix_pct(unsigned a, unsigned b, unsigned pct) {
    unsigned out = 0, s;
    for (s = 0; s < 24; s += 8) out |= (((a >> s & 255u) * (100u - pct) + (b >> s & 255u) * pct + 50u) / 100u) << s;
    return out;
}

static unsigned lvh_light_bg(const lvh_page *page) {
    int grp = page && (page->view == &lvc_view || page->view == &lvst_view);
    unsigned base = grp ? 0xF2F2F7u : 0xFFFFFFu;
    unsigned acc = pal_tinted() ? lvh_light_acc() : 0u;
    return acc ? lvh_mix_pct(base, acc, grp ? 9u : 3u) : base;
}

static unsigned lvh_bar_eff_page(const lvh_page *page, unsigned rgb) {
    if (rgb) return rgb;
    if (pal_light()) return lvh_light_bg(page);
    return lvh_ink(0x000000u);
}

static unsigned lvh_bar_eff(unsigned rgb) { return lvh_bar_eff_page(lvh.page, rgb); }

static void lvh_bar_tint_win(void *win, unsigned eff) {
    if (eff == lvh_paper()) eff = 0;
    if (eff && pal_light() &&
        light_is_neutral(eff)) { /* per-channel inverse of Light flip_v() for exact match (e.g. #F2F2F7) */
        unsigned inv[3], lo = 255, s;
        for (s = 0; s < 3; ++s) {
            unsigned v = eff >> (s * 8) & 255;
            inv[s] = v >= LIGHT_PAPER
                         ? 0
                         : ((LIGHT_PAPER - v) * 255 + (LIGHT_PAPER - LIGHT_INK) - 1) / (LIGHT_PAPER - LIGHT_INK);
            if (inv[s] > 255) inv[s] = 255;
            if (inv[s] < lo) lo = inv[s];
        }
        /* Keep spread <= LIGHT_SPREAD so pal_map() is guaranteed to flip it back to Light. */
        for (s = 0; s < 3; ++s)
            if (inv[s] > lo + LIGHT_SPREAD) inv[s] = lo + LIGHT_SPREAD;
        eff = inv[0] | inv[1] << 8 | inv[2] << 16;
    }
    if (eff)
        m1_bar_tint(win, lvh_rgb(eff));
    else
        m1_bar_black(win);
}

static void lvh_leave_bar_paint(void *canvas, int w, int h) {
    int r[4] = {0, 0, w, h < LVU_OVER ? h : LVU_OVER};
    if (lvhs.leave_bar_bmp) canvas_draw_image(canvas, lvhs.leave_bar_bmp, r, r);
}

static void lvh_bar_apply(void) {
    unsigned eff;
    if (!lvh.win || lvh.full) return;
    if (!lvh.over_bar_on && lvh.bar_px_on && lvh.bar_bmp) {
        if (lvh.bar_px_auto && lvh.bar_src) lvh_bar_px_gen(lvh.bar_src, lvh.bar_gen);
        if (!lvh.bar_px_bound) lvh.bar_px_bound = 1, m1_bar_under(lvh.win, lvh_bar_under_paint);
        return;
    }
    if (lvh.fade.on && lvh.fade.bar_on) return; /* (lvh_fade_step takes the bar there; a tint would drop its strip) */
    if (lvh.over_bar_on && lvh.bar_px_bound) lvh.bar_px_bound = 0, m1_bar_under(lvh.win, (m1_bar_paint_t)0);
    eff = lvh.over_bar_on ? lvh.over_bar : lvh.said ? lvh.said : (pal_light() ? lvh_light_bg(lvh.page) : 0u);
    {
        int shade = lvm_shade();
        if (!lvh.over_bar_on && lvc_shade() > shade) shade = lvc_shade();
        if (!lvh.over_bar_on && lvl_shade() > shade) shade = lvl_shade();
        if (pal_light() && shade) /* a menu's or popup's scrim over the page (on black it does not show) */
            eff = lvh_mix(eff ? eff : lvh_paper(), 0, (unsigned)shade * LVU_SHOWN / 255);
    }
    lvh.bar_rgb = eff ? eff : lvh_ink(0x000000u);
    if (eff == lvh.bar) return;
    lvh.bar = eff;
    lvh_bar_tint_win(lvh.win, eff);
}

unsigned lvh_bar_base(void) { return lvh_bar_eff(lvh.said); }

void lvh_bar(unsigned rgb) {
    if (lvh.bar_px_on || lvh.bar_px_bound) {
        lvh.bar_px_on = lvh.bar_px_auto = lvh.bar_px_bound = 0, lvh.bar_src = (const unsigned *)0, lvh.bar = ~0u;
        if (lvh.win) m1_bar_under(lvh.win, (m1_bar_paint_t)0);
    }
    lvh.said = rgb;
    lvh_bar_apply();
}

void lvh_bar_over(unsigned rgb, int on) {
    int was = lvh.over_bar_on;
    lvh.over_bar = on ? rgb : 0u;
    lvh.over_bar_on = on != 0;
    if (was != lvh.over_bar_on) lvh.bar = ~0u;
    lvh_bar_apply();
}

static void lvh_bar_off(void) { /* another window is in front: never let a closing menu's scrim tint the next page */
    m1_bar_over(lvh.win, (m1_bar_paint_t)0);
    if (lvh.bar_px_on || lvh.bar_px_bound) {
        lvh.bar_px_on = lvh.bar_px_auto = lvh.bar_px_bound = 0, lvh.bar_src = (const unsigned *)0;
        m1_bar_under(lvh.win, (m1_bar_paint_t)0);
    }
    lvh.bar = lvh.said = lvh.over_bar = 0;
    lvh.over_bar_on = 0;
    m1_bar_black(lvh.win);
}

void lvh_round(unsigned *px, int side, int r) {
    const unsigned char *tab;
    unsigned char *heap = (unsigned char *)0;
    int k, x, y;
    if (!px || side <= 0 || r <= 0) return;
    if (r > side / 2) r = side / 2;
    tab = m1_corner_tab((unsigned)r);
    if (!tab) {
        heap = (unsigned char *)calloc((unsigned)(r * r), 1);
        if (!heap) return;
        m1_corner_fill(heap, (unsigned)r);
        tab = heap;
    }
    for (k = 0; k < 4; ++k)
        for (y = 0; y < r; ++y)
            for (x = 0; x < r; ++x) {
                unsigned *p = px + (k & 2 ? side - 1 - y : y) * side + (k & 1 ? side - 1 - x : x);
                *p = (*p & 0xffffff) | (255u - tab[y * r + x]) << 24;
            }
    free(heap);
}

unsigned lvh_tone(unsigned key, const unsigned *px, int n) {
    unsigned tone, r = 0, g = 0, b = 0;
    int i;
    if (key && m1_tone_get(key, &tone)) return tone;
    for (i = 0; i < n; ++i) r += px[i] & 255, g += px[i] >> 8 & 255, b += px[i] >> 16 & 255;
    tone = m1_tone(r / (unsigned)n, g / (unsigned)n, b / (unsigned)n);
    if (key) m1_tone_put(key, tone);
    return tone;
}

const unsigned *lvh_pixels(void *bitmap) { /* (a heap block: the same address at every lock) */
    const unsigned *px = bitmap ? (const unsigned *)bitmap_lock_buffer_for_read(bitmap) : (const unsigned *)0;
    if (px) bitmap_unlock_buffer(bitmap);
    return px;
}

/* The log: one block a visit, appended to the card (m1_save would replace the visits before). */
static unsigned lvh_avg(unsigned sum, unsigned n) { return n ? sum / n : 0; }

static void lvh_log(void) {
    char line[320];
    unsigned used, peak;
    int m, n, fd;
    if (access(LOG_ENABLE, F_OK) != 0) return;
    fd = open(LOG_FILE, O_WRONLY | O_CREAT | O_APPEND, 0644);
    if (fd < 0) return;
    if (lseek(fd, 0, 2) >= LVH_LOG_MAX) {
        close(fd);
        return;
    }
    lvu_heap(&used, &peak);
    n = snprintf(line, sizeof line,
                 "== %s, build %s, up %u s, open for %u s\nopened in %u ms, LVGL heap %u bytes (peak %u)\n",
                 lvh.page->name, M1PLUS_TAG, lvh.opened / 1000, (time_now_ms() - lvh.opened) / 1000, lvh.open_us / 1000,
                 used, peak);
    write(fd, line, (unsigned)n);
    if (lvh.page->log)
        for (m = 0; (n = lvh.page->log(line, sizeof line, m)) > 0; ++m) write(fd, line, (unsigned)n);
    n = snprintf(line, sizeof line,
                 "touch from %s, %u contacts, %u on the status bar; a moving frame outside LVGL: covers %u us, to the "
                 "paint %u us, after it %u us (%u)\n",
                 lvh.panel ? "the panel" : "AWTK", lvh.contacts, lvh.others, lvh_avg(lvh.part.work, lvh.part.n),
                 lvh_avg(lvh.part.before, lvh.part.n), lvh_avg(lvh.part.after, lvh.part.n), lvh.part.n);
    write(fd, line, (unsigned)n);
    for (m = 0; m < LVU_STATS; ++m) {
        const lvu_stats *s = lvu_stats_of(m);
        unsigned gap = lvh_avg(s->gap_sum, s->gaps);
        if (!s->frames) continue;
        n = snprintf(line, sizeof line,
                     "set %d: %u frames while moving, %u.%u fps\n  drawing avg %u us, max %u us; AWTK blit avg %u us, "
                     "max %u us\n"
                     "  between frames avg %u us, max %u us, over 20 ms %u, over 33 ms %u of %u\n",
                     m, s->frames, gap ? 1000000 / gap : 0, gap ? 10000000 / gap % 10 : 0,
                     lvh_avg(s->draw_sum, s->frames), s->draw_max, lvh_avg(s->blit_sum, s->blits), s->blit_max, gap,
                     s->gap_max, s->over20, s->over33, s->gaps);
        write(fd, line, (unsigned)n);
        for (used = s->over33 > LVU_LATE ? s->over33 - LVU_LATE : 0; used < s->over33; ++used) {
            n = snprintf(line, sizeof line, "  late at %u: %u us, %u of them drawing\n", s->late[used % LVU_LATE].at,
                         s->late[used % LVU_LATE].gap, s->late[used % LVU_LATE].draw);
            write(fd, line, (unsigned)n);
        }
    }
    if (!lvh.page->lost) fsync(fd); /* (Home's is written as the next page opens: that does not wait for the card) */
    close(fd);
}

/* Home does not close: its block, with the numbers since LVGL started in it, comes as another page takes its place. */
static void lvh_visit(void) {
    unsigned n = 0;
    int i;
    if (!lvh.page->lost) return;
    for (i = 0; i < LVU_STATS; ++i) n += lvu_stats_of(i)->frames;
    if (n < lvh.logged + LVH_LOG_FRAMES) return;
    lvh.logged = n;
    lvh_log();
}

static void lvh_fade_bar(unsigned rgb) {
    unsigned *dst, px = 0xff000000u | lvh_rgb(rgb);
    int i;
    if (!lvh.win || lvh.bar_px_on) return;
    if (!lvh.bar_bmp) {
        lvh.bar_bmp = bitmap_create_ex(LVU_W, LVU_OVER, LVU_W * 4, BITMAP_RGBA8888);
        if (!lvh.bar_bmp) return;
        *(unsigned short *)((char *)lvh.bar_bmp + BITMAP_FLAGS) |= 1; /* OPAQUE */
    }
    dst = (unsigned *)bitmap_lock_buffer_for_write(lvh.bar_bmp);
    if (!dst) return;
    for (i = 0; i < LVU_W * LVU_OVER; ++i) dst[i] = px;
    bitmap_unlock_buffer(lvh.bar_bmp);
    m1_bar_under(lvh.win, lvh_bar_under_paint);
}

/* What the page wants on the status bar now, a scrim apart. */
static unsigned lvh_bar_want(void) { return lvh.over_bar_on ? lvh.over_bar : lvh_bar_eff(lvh.said); }

static void lvh_fade_end(void) {
    if (lvh.fade.old) bitmap_destroy(lvh.fade.old), lvh.fade.old = (void *)0;
    if (lvh.fade.strip) bitmap_destroy(lvh.fade.strip), lvh.fade.strip = (void *)0;
    if (lvh.fade.on) {
        lvh.fade.on = 0, lvh.fade.at = 0, lvh.fade.ask = 0;
        if (lvh.win && !lvh.bar_px_on) {
            m1_bar_under(lvh.win, (m1_bar_paint_t)0);
            lvh.bar = ~0u;
            lvh_bar(lvh.said);
        }
    }
}

/* Start a crossfade from `take` (ownership transferred, zero copy) or a snapshot of lvh.bitmap when take is NULL.
 * Returns 0 on success, -1 on failure (caller still owns `take` on failure). */
static int lvh_fade_start(unsigned bar_from, void *take) {
    void *old = lvh.fade.old, *strip = lvh.fade.strip;
    if (!lvh.bitmap) return -1;
    if (lvh.fade.on && lvh.fade.bar_on) bar_from = lvh.fade.bar_now;
    if (!strip) {
        strip = bitmap_create_ex(LVU_W, LVH_FADE_ROWS, LVU_W * 4, BITMAP_RGBA8888);
        if (!strip) return -1;
        *(unsigned short *)((char *)strip + BITMAP_FLAGS) |= 1;
    }
    if (take) {
        if (old) bitmap_destroy(old);
        old = take;
    } else {
        const unsigned *src;
        unsigned *dst;
        if (!old) {
            old = bitmap_create_ex(LVU_W, LVU_H, LVU_W * 4, BITMAP_RGBA8888);
            if (!old) {
                if (!lvh.fade.strip) bitmap_destroy(strip);
                return -1;
            }
            *(unsigned short *)((char *)old + BITMAP_FLAGS) |= 1;
        }
        src = lvh_pixels(lvh.bitmap);
        dst = src ? (unsigned *)bitmap_lock_buffer_for_write(old) : (unsigned *)0;
        if (!dst) {
            if (!lvh.fade.old) bitmap_destroy(old);
            if (!lvh.fade.strip) bitmap_destroy(strip);
            return -1;
        }
        memcpy(dst, src, LVU_W * LVU_H * 4);
        bitmap_unlock_buffer(old);
    }
    lvh.fade.old = old, lvh.fade.strip = strip;
    lvh.fade.on = 1, lvh.fade.at = 0, lvh.fade.t0 = 0, lvh.fade.dur = LVH_FADE_MS;
    lvh.fade.bar_from = lvh.fade.bar_now = bar_from, lvh.fade.bar_on = lvh.fade.ask = 1;
    lvh_fade_bar(bar_from);
    return 0;
}

static void lvh_fade_black(unsigned ms) {
    void *old, *strip;
    unsigned *dst;
    int i;
    if (!lvh.bitmap || lvh.full || lvh.overlay) return;
    old = bitmap_create_ex(LVU_W, LVU_H, LVU_W * 4, BITMAP_RGBA8888);
    if (!old) return;
    *(unsigned short *)((char *)old + BITMAP_FLAGS) |= 1;
    strip = bitmap_create_ex(LVU_W, LVH_FADE_ROWS, LVU_W * 4, BITMAP_RGBA8888);
    if (!strip) {
        bitmap_destroy(old);
        return;
    }
    *(unsigned short *)((char *)strip + BITMAP_FLAGS) |= 1;
    dst = (unsigned *)bitmap_lock_buffer_for_write(old);
    if (!dst) {
        bitmap_destroy(old);
        bitmap_destroy(strip);
        return;
    }
    for (i = 0; i < LVU_W * LVU_H; ++i) dst[i] = 0xff000000u;
    bitmap_unlock_buffer(old);
    lvh.fade.old = old, lvh.fade.strip = strip;
    lvh.fade.on = 1, lvh.fade.at = 0, lvh.fade.t0 = 0, lvh.fade.dur = ms;
    lvh.fade.bar_from = lvh.fade.bar_now = 0u, lvh.fade.bar_on = lvh_bar_want() != 0;
    if (lvh.fade.bar_on) lvh_fade_bar(0u);
}

static int lvh_fade_step(void) {
    int t, left, k, dur;
    if (!lvh.fade.on) return 0;
    if (!lvh.fade.t0) lvh.fade.t0 = time_now_ms() | 1;
    dur = lvh.fade.dur ? (int)lvh.fade.dur : LVH_FADE_MS;
    t = (int)(time_now_ms() - lvh.fade.t0);
    left = t >= dur ? 0 : t < 0 ? 1024 : 1024 - t * 1024 / dur;
    left = (left * left >> 10) * left >> 10; /* cubic ease-out */
    k = 256 - (left + 2) / 4;
    if (k < 0) k = 0;
    if (k > 256) k = 256;
    lvh.fade.at = k;
    if (lvh.fade.bar_on) { /* (the page says its colour in the new theme at the end of the first tick) */
        unsigned rgb = lvh_mix(lvh.fade.bar_from, lvh_bar_want(), (unsigned)(k * LVU_SHOWN / 256));
        if (rgb != lvh.fade.bar_now) lvh.fade.bar_now = rgb, lvh_fade_bar(rgb);
    }
    widget_invalidate_force(lvh.view, (void *)0);
    if (left) return 1;
    lvh_fade_end();
    return 0;
}

static void lvh_paint_fade(void *canvas) {
    const unsigned *a = lvh_pixels(lvh.fade.old), *b = lvh_pixels(lvh.bitmap);
    unsigned k = (unsigned)lvh.fade.at, inv = 256u - k;
    int y;
    if (!a || !b || !lvh.fade.strip) {
        int r[4] = {0, 0, LVU_W, LVU_H};
        canvas_draw_image(canvas, lvh.bitmap, r, r);
        return;
    }
    for (y = 0; y < LVU_H; y += LVH_FADE_ROWS) {
        int h = LVU_H - y < LVH_FADE_ROWS ? LVU_H - y : LVH_FADE_ROWS, n = LVU_W * h, i;
        int src[4] = {0, 0, LVU_W, h}, dst[4] = {0, y, LVU_W, h};
        unsigned *out = (unsigned *)bitmap_lock_buffer_for_write(lvh.fade.strip);
        const unsigned *pa = a + y * LVU_W, *pb = b + y * LVU_W;
        if (!out) break;
        for (i = 0; i < n; ++i) {
            unsigned ca = pa[i], cb = pb[i];
            unsigned rb = (((ca & 0x00ff00ffu) * inv + (cb & 0x00ff00ffu) * k) >> 8) & 0x00ff00ffu;
            unsigned g = (((ca & 0x0000ff00u) * inv + (cb & 0x0000ff00u) * k) >> 8) & 0x0000ff00u;
            out[i] = 0xff000000u | rb | g;
        }
        bitmap_unlock_buffer(lvh.fade.strip);
        canvas_draw_image(canvas, lvh.fade.strip, src, dst);
    }
}

/* One page over another: the upper one slides in from the right and away again, the lower one goes a third of that way. */
static void lvh_slide(int on, int from) {
    lvh_fade_end();
    lvh.slide.on = on, lvh.slide.from = lvh.slide.at = from, lvh.slide.t0 = 0, lvh.slide.vert = 0;
}

static int lvh_slide_to(void) { return lvh.slide.on == -1 ? 0 : 1024; }

static void lvh_ghost_drop(void) {
    if (lvh.slide.ghost && lvh.slide.own_ghost) bitmap_destroy(lvh.slide.ghost);
    lvh.slide.ghost = (void *)0;
    lvh.slide.own_ghost = 0;
}

static void lvh_lstack_clear(void) {
    int i;
    lvh_ghost_drop();
    for (i = 0; i < lvh.slide.lstack_n; ++i)
        if (lvh.slide.lstack[i]) bitmap_destroy(lvh.slide.lstack[i]), lvh.slide.lstack[i] = (void *)0;
    lvh.slide.lstack_n = 0;
    lvh.slide.on = lvh.slide.push = lvh.slide.ledge = lvh.slide.ledge_at = 0;
}

static void *lvh_lstack_push(void *bmp) {
    int i;
    if (lvh.slide.lstack_n >= LVH_LSTACK) {
        if (lvh.slide.ghost == lvh.slide.lstack[0] && !lvh.slide.own_ghost) lvh.slide.ghost = (void *)0;
        if (lvh.slide.lstack[0]) bitmap_destroy(lvh.slide.lstack[0]);
        for (i = 1; i < LVH_LSTACK; ++i) lvh.slide.lstack[i - 1] = lvh.slide.lstack[i];
        --lvh.slide.lstack_n;
    }
    lvh.slide.lstack[lvh.slide.lstack_n++] = bmp;
    return bmp;
}

static void lvh_lstack_pop(void) {
    void *top;
    if (lvh.slide.lstack_n <= 0) return;
    top = lvh.slide.lstack[--lvh.slide.lstack_n];
    lvh.slide.lstack[lvh.slide.lstack_n] = (void *)0;
    if (lvh.slide.ghost == top && !lvh.slide.own_ghost) lvh.slide.ghost = (void *)0;
    if (top) bitmap_destroy(top);
}

static void *lvh_snap_fb(void *reuse) {
    void *bmp = reuse;
    const unsigned *src;
    unsigned *dst;
    if (!lvh.bitmap || lvh.full) return (void *)0;
    if (!bmp) {
        bmp = bitmap_create_ex(LVU_W, LVU_H, LVU_W * 4, BITMAP_RGBA8888);
        if (!bmp) return (void *)0;
        *(unsigned short *)((char *)bmp + BITMAP_FLAGS) |= 1; /* OPAQUE */
    }
    src = lvh_pixels(lvh.bitmap);
    dst = src ? (unsigned *)bitmap_lock_buffer_for_write(bmp) : (unsigned *)0;
    if (!dst) {
        if (!reuse) bitmap_destroy(bmp);
        return (void *)0;
    }
    memcpy(dst, src, LVU_W * LVU_H * 4);
    bitmap_unlock_buffer(bmp);
    return bmp;
}

/* A tick of it: 1 while it goes on. Slower and slower towards its end. */
static int lvh_slide_step(void) {
    int t, left;
    if (!lvh.slide.on) return 0;
    if (!lvh.slide.t0) lvh.slide.t0 = time_now_ms() | 1; /* (from its first frame on, however long that took) */
    t = (int)(time_now_ms() - lvh.slide.t0);
    left = t >= LVH_SLIDE_MS ? 0 : t < 0 ? 1024 : 1024 - t * 1024 / LVH_SLIDE_MS;
    left = (left * left >> 10) * left >> 10;
    lvh.slide.at = lvh_slide_to() + (lvh.slide.from - lvh_slide_to()) * left / 1024;
    widget_invalidate_force(lvh.view, (void *)0);
    if (lvh.bar_px_on && lvh.bar_bmp && (!lvh.slide.push || lvh.slide.ledge))
        m1_bar_under(lvh.win, lvh_bar_under_paint);
    if (left) return 1;
    lvh.slide.on = 0;
    lvh.slide.push = 0;
    lvh.slide.ledge = 0;
    lvh.slide.ledge_at = 0;
    if (lvh.bar_px_on && lvh.bar_bmp) m1_bar_under(lvh.win, lvh_bar_under_paint);
    lvh_ghost_drop();
    return 0;
}

/* Full-screen push (+1) / pop (-1) transition within one LVGL window (e.g. Settings / EQ / Wi-Fi / List subpages).
 * +2 / -2 push or pop the parent snapshot stack without starting a horizontal slide (for in-window cover morphs);
 * +3 slides as a push over a subpage that closes with it: the parent's snapshot stays the top one;
 * -3 slides as a pop without touching the parent snapshot stack (for an overlay layer over the page). */
static void lvh_slide_local(int dir) {
    void *ghost;
    if (!dir || !lvh.bitmap || lvh.asleep || lvh.full) return;
    if (dir == 2) {
        ghost = lvh_snap_fb((void *)0);
        if (ghost) lvh_lstack_push(ghost);
        return;
    }
    if (dir == -2) {
        lvh_lstack_pop();
        return;
    }
    if (dir > 0) {
        lvh_ghost_drop();
        ghost = lvh_snap_fb((void *)0);
        if (!ghost) return;
        if (dir != 3) lvh_lstack_push(ghost);
        lvh.slide.ghost = ghost;
        lvh.slide.own_ghost = dir == 3;
        lvh.slide.push = 1;
        lvh.slide.ledge = 0;
        lvh.slide.ledge_at = 0;
        lvh_slide(1, 0);
        return;
    }
    {
        int from = lvh.slide.ledge_at ? lvh.slide.ledge_at - 1 : 1024;
        lvh.slide.ledge_at = 0;
        lvh.slide.ledge = 0;
        if (dir != -3) lvh_lstack_pop();
        if (from <= 0 || lvp_on()) { /* (under Now Playing, which has a way out of its own) */
            lvh_ghost_drop();
            lvh.slide.on = 0, lvh.slide.push = 0;
            widget_invalidate_force(lvh.view, (void *)0);
            return;
        }
        ghost = lvh_snap_fb(lvh.slide.own_ghost ? lvh.slide.ghost : (void *)0);
        if (!ghost) return;
        lvh.slide.ghost = ghost;
        lvh.slide.own_ghost = 1;
        lvh.slide.push = 0;
        lvh_slide(-1, from);
    }
}

/* Interactive left-edge drag for internal subpages: x >= 0 updates drag offset, -1 cancels, -2 commits pop. */
static void lvh_edge_local(int x) {
    if (!lvh.bitmap || lvh.asleep || lvh.full) return;
    if (x >= 0) {
        if (x > LVU_W) x = LVU_W;
        if (!lvh.slide.ledge) {
            lvh_ghost_drop();
            lvh_fade_end();
            lvh.slide.ghost = lvh.slide.lstack_n > 0 ? lvh.slide.lstack[lvh.slide.lstack_n - 1] : (void *)0;
            lvh.slide.own_ghost = 0;
            lvh.slide.push = 1;
            lvh.slide.ledge = 1;
            lvh.slide.vert = 0;
        }
        lvh.slide.on = 3;
        lvh.slide.at = 1024 - x * 1024 / LVU_W;
        widget_invalidate_force(lvh.view, (void *)0);
        if (lvh.bar_px_on && lvh.bar_bmp) m1_bar_under(lvh.win, lvh_bar_under_paint);
        return;
    }
    if (x == -1) {
        if (lvh.slide.ledge) lvh_slide(2, lvh.slide.at);
        return;
    }
    if (x == -2) {
        lvh.slide.ledge_at = lvh.slide.ledge ? lvh.slide.at + 1 : 0;
        lvh.slide.ledge = 0;
    }
}

/* The columns x.. of a frame at column `to`. */
static void lvh_put(void *canvas, void *bitmap, int x, int to, int w) {
    int src[4] = {x, 0, w, LVU_H}, dst[4] = {to, 0, w, LVU_H};
    if (w > 0) canvas_draw_image(canvas, bitmap, src, dst);
}

/* The rows y.. of a frame at row `to`. */
static void lvh_put_v(void *canvas, void *bitmap, int y, int to, int h) {
    int src[4] = {0, y, LVU_W, h}, dst[4] = {0, to, LVU_W, h};
    if (h > 0) canvas_draw_image(canvas, bitmap, src, dst);
}

/* How far the page in front covers the one under it (cross-window slides only; local/ghost slides cover 100%). */
static int lvh_cover(void) { return lvh.slide.on && !lvh.slide.ghost && !lvh.slide.ledge ? lvh.slide.at : 1024; }

static void lvh_paint_two(void *canvas, void *upper, void *lower, int at, int vert) {
    if (vert) {
        int top = LVU_H * (1024 - at) / 1024;
        if (lower)
            lvh_put_v(canvas, lower, 0, 0, top);
        else if (top > 0) {
            canvas_set_fill_color(canvas, lvh_rgb(lvh_paper()) | 0xff000000u);
            canvas_fill_rect(canvas, 0, 0, LVU_W, top);
        }
        lvh_put_v(canvas, upper, 0, top, LVU_H - top);
        return;
    }
    int edge = LVU_W * (1024 - at) / 1024, back = (LVU_W - edge) / 3;
    if (lower)
        lvh_put(canvas, lower, back, 0, edge);
    else if (edge > 0) {
        canvas_set_fill_color(canvas, lvh_rgb(lvh_paper()) | 0xff000000u);
        canvas_fill_rect(canvas, 0, 0, edge, LVU_H);
    }
    lvh_put(canvas, upper, 0, edge, LVU_W - edge);
}

static lvh_park_mode lvh_park_mode_now(void) {
    if (lvh.page->park) return lvh.page->park();
    return lvh.page->wake ? LVH_PARK_READY : LVH_PARK_BLOCKED;
}

/* The left edge: a contact there waits until it is clear what it is. */
static int lvh_can_pull(void) {
    return lvhs.n && lvh.direct && !lvh.slide.on && !lvh.overlay && !lvh.sheet && !lvh.full && !lvu_moving() &&
           !lvm_up() && !(lvh.page->view == &lvl_view && lvl_selecting()) && lvs_free_to_park() &&
           lvh_park_mode_now() == LVH_PARK_READY;
}

static void lvh_pulled(int kind, int x, int y, unsigned ms) {
    int dx = x - lvh.edge.x, dy = y - lvh.edge.y, speed, at;
    if (lvh.edge.on == 1) {
        if (kind == LVU_ABORT) {
            lvh.edge.on = 0;
            return;
        }
        if (kind == LVU_MOVE && m1_abs(dx) < LVH_EDGE_SLOP && m1_abs(dy) < LVH_EDGE_SLOP) return;
        if (kind == LVU_MOVE && dx > m1_abs(dy)) {
            lvh.edge.on = 2;
        } else { /* the page's own after all */
            lvh.edge.on = 0;
            lvu_touch(LVU_DOWN, lvh.edge.x, lvh.edge.y, lvh.edge.ms);
            lvu_touch(kind, x, y, ms);
            return;
        }
    }
    at = 1024 - (dx < 0 ? 0 : dx) * 1024 / LVU_W;
    if (kind == LVU_ABORT) {
        lvh_slide(2, at);
        lvh.edge.on = 0;
        return;
    }
    if (kind == LVU_MOVE) {
        lvh.edge.before = lvh.edge.ms, lvh.edge.was = lvh.edge.last;
        lvh.edge.ms = ms, lvh.edge.last = x;
        lvh.slide.on = 3, lvh.slide.at = at;
        widget_invalidate_force(lvh.view, (void *)0);
        if (lvh.bar_px_on && lvh.bar_bmp) m1_bar_under(lvh.win, lvh_bar_under_paint);
        return;
    }
    speed = (lvh.edge.last - lvh.edge.was) * 1000 /
            (int)(lvh.edge.ms > lvh.edge.before ? lvh.edge.ms - lvh.edge.before : 12);
    lvh.edge.on = ms - lvh.edge.ms < 100 && speed > 300    ? 4
                  : ms - lvh.edge.ms < 100 && speed < -300 ? 5
                  : at < 640                               ? 4
                                                           : 5;
    if (lvh.edge.on == 5) {
        lvh_slide(2, at);
        lvh.edge.on = 0;
    } else
        lvh.slide.from = at; /* the tick leaves the page */
}

/* The page. */
static void lvh_retime(unsigned ms) {
    if (lvh.timer && lvh.period != ms) timer_modify(lvh.timer, lvh.period = ms);
}

static int lvh_tick(const void *unused);

static void lvh_timer(void) { lvh.timer = timer_add(lvh_tick, (void *)0, lvh.period = LVH_TICK_MS); }

static void lvh_timer_end(void) {
    if (lvhs.acting)
        lvh.timer = 0; /* (that one ends itself) */
    else
        m1_timer_stop(&lvh.timer);
}

static unsigned lvh_look(void) {
    return pal_map(0xff000000u) * 31 + pal_map(LIST_PRESS) * 7 + pal_fill() + (unsigned)pal_tinted() * 131u +
           fr_changes() * 65537u;
}

static struct {
    char text[160], btn[32];
    unsigned start, hold, gen;
    int on;
    lvh_undo_fn fn, drop;
    void *win;
} lvh_tst __attribute__((section(".scratch")));

/* Each action owns one backup slot. A second edit of the same kind has already replaced its contents. */
static void lvh_toast_end(lvh_undo_fn keep) {
    lvh_undo_fn drop = lvh_tst.drop;
    lvh_tst.on = 0, lvh_tst.fn = lvh_tst.drop = (lvh_undo_fn)0, lvh_tst.btn[0] = 0, lvh_tst.win = (void *)0;
    if (drop && drop != keep) drop();
}

static void lvh_toast_expire(void) {
    if (lvh_tst.on && (int)(time_now_ms() - lvh_tst.start) >= (int)(lvh_tst.hold + 160u)) lvh_toast_end((lvh_undo_fn)0);
}

static void lvh_toast_sync(void) {
    lvh_toast_expire();
    if (!lvh_tst.on) return;
    lvu_toast(lvh_tst.text, lvh_tst.btn[0] ? lvh_tst.btn : (const char *)0, lvh_tst.start, lvh_tst.hold, lvh_tst.gen);
}

/* Observed by test/pod/harness.py so existing toast assertions work alongside real LVGL toast rendering. */
__attribute__((noinline)) static void lvh_toast_show(const char *text, int ms) {
    snprintf(lvh_tst.text, sizeof lvh_tst.text, "%s", text);
    lvh_tst.start = time_now_ms();
    lvh_tst.hold = ms > 0 ? (unsigned)ms : (unsigned)MSGINFO_MS;
    ++lvh_tst.gen;
    lvh_tst.on = 1;
    if (!lvh.asleep && !lvh.leaving) {
        lvu_toast(lvh_tst.text, lvh_tst.btn[0] ? lvh_tst.btn : (const char *)0, lvh_tst.start, lvh_tst.hold,
                  lvh_tst.gen);
        lvh.quiet = 0;
        lvh_retime(LVH_TICK_MS);
    }
}

static void lvh_toast_fire(unsigned gen) {
    lvh_undo_fn fn = lvh_tst.fn;
    if (!fn || gen != lvh_tst.gen) return;
    if (lvh.win != lvh_tst.win) {
        lvh_toast_end((lvh_undo_fn)0);
        return;
    }
    lvh_toast_end(lvh_tst.drop);
    fn();
}

static int lvh_covered(void);

static int lvh_can_toast(const char *text) {
    return text && *text && lvh.win && (m1_is_top(lvh.win) || (lvh.leaving && lvhs.n > 0)) && !lvh_covered() &&
           !home_off();
}

int lvh_toast(const char *text, int ms) {
    if (!lvh_can_toast(text)) return 0;
    lvh_toast_end((lvh_undo_fn)0);
    lvh_toast_show(text, ms);
    return 1;
}

void lvh_toast_undo(const char *text, lvh_undo_fn run, lvh_undo_fn drop) {
    if (!lvh_can_toast(text)) {
        if (lvh_tst.drop == drop) lvh_toast_end(drop);
        drop();
        return;
    }
    lvh_toast_end(drop);
    snprintf(lvh_tst.btn, sizeof lvh_tst.btn, "%s", TR("Undo"));
    lvh_tst.fn = run, lvh_tst.drop = drop, lvh_tst.win = lvh.win;
    lvh_toast_show(text, 4000);
}

static struct {
    int val, max_vol, on;
    unsigned start, hold, gen;
} lvh_vhud __attribute__((section(".scratch")));

static void lvh_volhud_sync(void) {
    if (!lvh_vhud.on) return;
    if ((int)(time_now_ms() - lvh_vhud.start) >= (int)(lvh_vhud.hold + 150u)) {
        lvh_vhud.on = 0;
        return;
    }
    lvu_volhud(lvh_vhud.val, lvh_vhud.max_vol, lvh_vhud.start, lvh_vhud.hold, lvh_vhud.gen);
}

static void lvh_volhud_clear(void) {
    int area[4];
    if (!lvh_vhud.on) return;
    lvh_vhud.on = 0;
    if (lvh.asleep || !lvh.bitmap) return;
    lvu_volhud_hide();
    if (bitmap_lock_buffer_for_write(lvh.bitmap)) {
        lvu_tick(area);
        bitmap_unlock_buffer(lvh.bitmap);
    }
}

void *lvh_volhud_target(void *win) {
    if (!win || lvh.win != win || !lvh.view || lvh.asleep || lvh.leaving || lvh_covered()) return (void *)0;
    return lvh.view;
}

void lvh_volhud(int val, int max_vol, int ms) {
    lvh_vhud.val = val;
    lvh_vhud.max_vol = max_vol;
    lvh_vhud.start = time_now_ms();
    lvh_vhud.hold = ms > 0 ? (unsigned)ms : (unsigned)VH_MS;
    ++lvh_vhud.gen;
    lvh_vhud.on = 1;
    if (!lvh.asleep && !lvh.leaving) {
        lvu_volhud(lvh_vhud.val, lvh_vhud.max_vol, lvh_vhud.start, lvh_vhud.hold, lvh_vhud.gen);
        lvh.quiet = 0;
        lvh_retime(LVH_TICK_MS);
    }
}

/* Page i was put away in another theme or accent: its data and status bar colours are stale. */
static int lvh_under_stale(int i) { return lvhs.under[i].look != lvh_look(); }

/* So is its snapshot, unless Control Center had it drawn again. */
static int lvh_under_old(int i) { return lvhs.under[i].drawn != lvh_look(); }

/* LVGL on the page's bitmap: 0, or -1. */
static int lvh_draw(void) {
    lvu_page p;
    int r;
    memset(&p, 0, sizeof p);
    p.view = lvh.page->view;
    p.fb = (unsigned *)bitmap_lock_buffer_for_write(lvh.bitmap); /* (a heap block: the same address at every lock) */
    p.pitch = (int)(bitmap_get_line_length(lvh.bitmap) / 4);
    p.h = lvh_h();
    p.now_ms = lvh_ms, p.now_us = lvh_us, p.alloc = lvh_alloc, p.release = lvh_release;
    p.glyph = lvh_glyph, p.metrics = lvh_metrics, p.pic = lvh_pic, p.ink = lvh_ink;
    p.light = pal_light();
    p.tinted = pal_tinted();
    p.accent_id = pal_accent();
    p.accent = p.accent_id ? lvh_rgb(pal_fill()) & 0xffffff : 0;
    p.show_word = TR("Show"), p.hide_word = TR("Hide");
    p.playing = lvh_playing;
    p.has_now = lvp_has_now;
    p.slide = lvh_slide_local;
    p.edge = lvh_edge_local;
    if (lvh.morph.on && lvhs.n > 0 && lvh.direct) {
        if (lvh_under_stale(lvhs.n - 1)) {
            lvh.morph.on = 0;
        } else {
            p.morph = lvh.morph.from;
            p.morph.under = lvh_pixels(lvhs.under[lvhs.n - 1].bitmap);
            p.morph.start_open = lvh.morph.open;
        }
    }
    lvh.look = lvh_look();
    if (!lvh_pics.have_look || lvh_pics.look != lvh.look) {
        lvh_pics_clear();
        lvu_glyph_clear();
        lvh_pics.look = lvh.look;
        lvh_pics.have_look = 1;
    }
    lvh.bar_rgb = lvh_bar_eff(lvh.said);
    r = p.fb ? lvu_open(&p) : -1;
    if (!r) lvu_bold_font(lvh_bold_glyph), lvh_toast_sync(), lvh_volhud_sync();
    if (p.fb) bitmap_unlock_buffer(lvh.bitmap);
    if (!r && !lvh.panel) lvh_panel_open();
    return r;
}

/* Release only the view when lending LVGL to the page underneath for a frame.
 * The foreground timer stays live and the panel keeps queuing input. */
static void lvh_drop_view(void) {
    lvh_async(0);
    lvh_lstack_clear();
    lvu_close();
    lvkb_release();
    lvh_pics_trim();
}

static void lvh_undraw(void) {
    lvh_timer_end();
    if (lvh.panel) close(lvh.panel - 1);
    lvh.panel = 0;
    lvh_drop_view();
}

/* The page in front becomes lvhs.under[i], with its album's and its player's data, and LVGL is off it. */
static void lvh_park(int i, int overlay) {
    unsigned bar_said, over_bar;
    void *bar_bmp, *over_strip_bmp;
    const unsigned *over_strip;
    int bar_px_on, over_bar_on;
    if (!lvh.asleep) lvp_sleep(overlay), lvt_sleep(); /* (asleep: put away before, with LVGL off they look closed) */
    bar_said = lvh.said, bar_bmp = lvh.bar_bmp, bar_px_on = lvh.bar_px_on;
    over_bar = lvh.over_bar, over_bar_on = lvh.over_bar_on;
    over_strip = lvp_under_strip(), over_strip_bmp = lvp_under_strip_bmp();
    lvh_fade_end();
    if (!overlay) lvh_bar_off();
    lvh_undraw();
    lvhs.under[i].page = lvh.page, lvhs.under[i].sleep_cb = lvh.sleep_cb, lvhs.under[i].opened = lvh.opened,
    lvhs.under[i].direct = lvh.direct;
    lvhs.under[i].win = lvh.win, lvhs.under[i].view = lvh.view, lvhs.under[i].bitmap = lvh.bitmap;
    lvhs.under[i].bar_bmp = bar_bmp, lvhs.under[i].bar_said = bar_said, lvhs.under[i].bar_px_on = bar_px_on;
    lvhs.under[i].over_bar = over_bar, lvhs.under[i].over_bar_on = over_bar_on;
    lvhs.under[i].over_strip = over_strip, lvhs.under[i].over_strip_bmp = over_strip_bmp;
    lvhs.under[i].look = lvhs.under[i].drawn = lvh.look;
    lvhs.under[i].sheet = lvh.sheet, lvhs.under[i].full = lvh.full;
    lvhs.under[i].morph_on = lvh.morph.on, lvhs.under[i].morph_from = lvh.morph.from;
    lvh_swap_over(i);
    memset(&lvh, 0, sizeof lvh);
}

/* lvhs.under[i] in lvh again, asleep; its data is lvh_whole's or lvh_under_refresh's to bring. */
static void lvh_unpark(int i) {
    memset(&lvh, 0, sizeof lvh);
    lvh.page = lvhs.under[i].page, lvh.sleep_cb = lvhs.under[i].sleep_cb, lvh.opened = lvhs.under[i].opened,
    lvh.direct = lvhs.under[i].direct;
    lvh.win = lvhs.under[i].win, lvh.view = lvhs.under[i].view, lvh.bitmap = lvhs.under[i].bitmap;
    lvh.bar_bmp = lvhs.under[i].bar_bmp, lvh.said = lvhs.under[i].bar_said, lvh.bar_px_on = lvhs.under[i].bar_px_on;
    lvh.over_bar = lvhs.under[i].over_bar, lvh.over_bar_on = lvhs.under[i].over_bar_on;
    lvh.sheet = lvhs.under[i].sheet, lvh.full = lvhs.under[i].full;
    lvh.morph.on = lvhs.under[i].morph_on, lvh.morph.open = 1, lvh.morph.from = lvhs.under[i].morph_from;
    lvh.look = lvhs.under[i].look;
    lvh.bar_px_auto = lvh.bar_px_on;
    lvh.asleep = lvh.away = 1, lvh.bar = ~0u;
}

/* over: room for what is put away of the page in front. overlay: floating overlay keeps the status bar live. */
static void lvh_sleep(void *over, int overlay) {
    int i = lvhs.n++;
    if (!lvh.asleep) lvh_visit();
    if (lvh.sleep_cb) lvh.sleep_cb();
    /* Dismiss any open or fading dropdown/sheet before snapshotting lvh.bitmap so returning never flashes it. */
    if (!lvh.asleep && !overlay && lvm_snap_close() && lvh.bitmap) {
        if (bitmap_lock_buffer_for_write(lvh.bitmap)) {
            lvu_refr_now();
            bitmap_unlock_buffer(lvh.bitmap);
        }
        if (lvh.bar_px_on && lvh.bar_px_auto && lvh.bar_src) lvh_bar_px_set(lvh.bar_src, lvh.bar_gen, 0, 1);
    }
    lvt_shut(lvh.win);
    lvhs.under[i].own = (void *)0, lvhs.under[i].over = over, lvhs.under[i].bare = 0;
    lvh_park(i, overlay);
    ++lvhs.turn;
}

/* Page i's data in place again. */
static void lvh_whole(int i) {
    lvh_swap_over(i);
    free(lvhs.under[i].over);
    if (!lvhs.under[i].own) return;
    lvh_swap(lvhs.under[i].page->data, lvhs.under[i].own, lvhs.under[i].page->size);
    free(lvhs.under[i].own);
}

static void lvh_fill_paper(void *bmp) {
    unsigned *dst = bmp ? (unsigned *)bitmap_lock_buffer_for_write(bmp) : (unsigned *)0;
    unsigned px = lvh_rgb(lvh_paper()) | 0xff000000u;
    int k;
    if (!dst) return;
    for (k = 0; k < LVU_W * LVU_H; ++k) dst[k] = px;
    bitmap_unlock_buffer(bmp);
}

/* The nearest page under is in front again; ghost: the frame of the one that was over it, which goes from `at`; bar: the
 * status bar's colour on the screen. */
static void lvh_wake(void *ghost, int at, int from_overlay, int from_sheet, int was_direct, unsigned bar) {
    int i = --lvhs.n, bare = lvhs.under[i].bare;
    int stale = bare || lvh_under_stale(i);
    lvhs.leave_bar_bmp = (void *)0;
    lvh_whole(i);
    lvh_unpark(i);
    if (bare) lvp_drop(), lvh.blind = 1;
    if (stale) lvh.said = lvh.over_bar = 0, lvh.over_bar_on = lvh.bar_px_on = lvh.bar_px_auto = 0;
    ++lvhs.turn;
    if ((from_overlay || was_direct) && !lvh.full) {
        lvh_bar_apply();
        if (!stale) lvp_bar_rearm();
    }
    lvh.slide.push = 0;
    if (stale) {
        /* Never expose a stale old-theme snapshot: on a committed left-edge drag (0 < at < 1024), replace the lower
         * bitmap with new-theme paper and finish sliding ghost off from `at`; on a full-screen back (at == 1024),
         * adopt ghost directly as fade.old (zero copy) and crossfade into the freshly drawn page on the next tick. */
        if (ghost) {
            if (!lvh.full && lvh.bitmap && at > 0 && at < 1024) {
                lvh_fill_paper(lvh.bitmap);
                lvh_slide(-1, at), lvh.slide.ghost = ghost, lvh.slide.own_ghost = 1, lvh.slide.vert = from_sheet;
            } else if (lvh.full || !lvh.bitmap || at <= 0 || lvh_fade_start(bar, ghost) != 0) {
                bitmap_destroy(ghost);
                if (!lvh.full && lvh.bitmap) lvh_fill_paper(lvh.bitmap);
            }
            ghost = (void *)0;
        } else if (from_overlay && !lvh.full) {
            lvh_fade_start(bar, (void *)0);
        } else if (!lvh.full && lvh.bitmap) {
            lvh_fill_paper(lvh.bitmap);
        }
    } else if (ghost) {
        lvh_slide(-1, at), lvh.slide.ghost = ghost, lvh.slide.own_ghost = 1, lvh.slide.vert = from_sheet;
    }
    lvh_timer();
}

void lvh_relight(void) {
    if (!lvh.win || lvh.asleep) return;
    lvh_lstack_clear();
    lvh_pics_clear();
    lvu_glyph_clear();
    lvh.look = lvh_look();
    lvh_pics.look = lvh.look;
    lvh_pics.have_look = 1;
    lvu_relight(pal_light(), pal_tinted(), pal_accent(), pal_accent() ? lvh_rgb(pal_fill()) & 0xffffff : 0);
    widget_invalidate_force(lvh.view, (void *)0);
}

static void lvh_free(void **frame, int keep_bar);

/* Home without LVGL: its window's widgets again, until the next one. */
static void lvh_lose(void) {
    void (*lost)(void) = lvh.page->lost;
    if (!lvh.asleep && lvh.page->leave) lvh.page->leave();
    lvh_bar_off();
    widget_destroy(lvh.view);
    lvh_free((void **)0, 0);
    ++lvhs.turn;
    lost();
}

void lvh_back(void) {
    if (!lvh.win) return;
    lvh.leaving = 1;
    lvh_timer_end();
    /* AWTK paints the uncovered window before firing EVT_DESTROY in an idle: pre-arm the status bar here so exiting a
     * fullscreen page (Cassette, Vinyl, VU) back to Now Playing never flashes the bare white/stock status bar. */
    if (lvh.full && lvh.direct && lvhs.n > 0 && !lvhs.under[lvhs.n - 1].full) {
        int i = lvhs.n - 1;
        if (lvh_under_stale(i)) {
            lvh_bar_tint_win(lvhs.under[i].win, lvh_bar_eff_page(lvhs.under[i].page, 0u));
        } else if (lvhs.under[i].over_strip_bmp) {
            lvhs.leave_bar_bmp = lvhs.under[i].over_strip_bmp;
            m1_bar_over(lvhs.under[i].win, lvh_leave_bar_paint);
        } else if (lvhs.under[i].over_bar_on) {
            lvh_bar_tint_win(lvhs.under[i].win, lvhs.under[i].over_bar);
        } else if (!lvhs.under[i].bar_px_on) {
            lvh_bar_tint_win(lvhs.under[i].win, lvh_bar_eff_page(lvhs.under[i].page, lvhs.under[i].bar_said));
        }
    }
    navigator_back();
}

void lvh_after_modal(void) {
    if (!lvh.win) return;
    lvh.covered = 1;
    lvh.nap.on = lvh.nap.tap = 0;
    lvh_panel(0);
    if (lvh.down) {
        lvh.down = 0;
        widget_ungrab(lvh.win, lvh.view);
        lvu_touch(LVU_ABORT, 0, 0, time_now_ms());
    }
}

/* A dialog, toast or modal over this window takes the touches, even though m1_is_top() stays true. */
static int lvh_covered(void) {
    void *wm = window_manager(), *top = wm ? window_manager_get_top_window(wm) : (void *)0;
    return (top && top != lvh.win) || (lvh.page->menu && lvh.page->menu());
}

/* The page in front again starts LVGL once it stands. 1 when it is up. */
static int lvh_awake(void) {
    if (lvh_slide_step()) return 0;
    lvh.asleep = 0;
    if (lvh.page->wake) lvh.page->wake();
    if (!lvh_draw()) {
        lvt_wake(), lvp_wake();
        return 1;
    }
    lvh.asleep = 1;
    if (lvh.page->lost)
        lvh_lose();
    else
        navigator_back();
    return 0;
}

static int lvh_check_look(int animate) {
    unsigned timer, bar_from;
    if (lvh.asleep || lvh.look == lvh_look() || lvu_busy() || lvh_park_mode_now() == LVH_PARK_BLOCKED) return 0;
    if (lvh.page->suspend) lvh.page->suspend();
    bar_from = lvh.bar_rgb;
    if (animate && !lvh.away && !lvh.overlay && !lvh.full && !lvh.slide.on && lvh.bitmap)
        lvh_fade_start(bar_from, (void *)0);
    timer = lvh.timer; /* another accent or background since: LVGL starts again with it */
    lvp_sleep(0), lvt_sleep();
    lvhs.acting = 1, lvh_undraw(), lvhs.acting = 0;
    lvh.timer = timer, lvh.asleep = lvh.away = 1;
    return 1;
}

static int lvh_top_is_lock(void) { return *(volatile int *)LOCK_PAGEFLAG != 0; }

static void lvh_front_now(int lit_ok) {
    int turn, was_away;
    void *win;
    if (!lvh.win || lvh.asleep || (!lvh.away && !lvh.dark) || !lvh.bitmap || lvh.slide.on || lvhs.acting) return;
    if ((!lit_ok && !m1_screen_lit()) || !m1_is_top(lvh.win)) return;
    was_away = lvh.away;
    lvh.away = 0, lvh.dark = 0, lvh.covered = 0;
    lvh_panel(0);
    if (!was_away) {
        if (!lvp_on()) {
            lvh_retime(LVH_TICK_MS);
            return;
        }
        lvh.bar = ~0u;
        lvhs.acting = 1, lvp_front(), lvhs.acting = 0;
    } else {
        turn = lvhs.turn, win = lvh.win;
        lvh.bar = ~0u;
        if (lvh.page->front) lvhs.acting = 1, lvh.page->front(), lvhs.acting = 0;
        if (turn != lvhs.turn || lvh.win != win || lvh.asleep || !lvh.bitmap) return;
    }
    if (bitmap_lock_buffer_for_write(lvh.bitmap)) {
        lvu_refr_now();
        bitmap_unlock_buffer(lvh.bitmap);
    }
    if (lvp_on())
        lvp_bar_sync();
    else
        lvh_bar_apply();
    widget_invalidate_force(lvh.view, (void *)0);
    lvh_retime(LVH_TICK_MS);
}

void lvh_on_dark(void) {
    if (lvh.win) lvh.dark = 1;
}

void lvh_on_wake(void) {
    lvh_front_now(1);
    if (lvh.win && lvh.period > LVH_REST_MS) lvh_retime(LVH_TICK_MS);
}

static int lvh_on_fg(void *ctx, void *e) {
    (void)e;
    if (ctx == lvh.win) lvh_front_now(0);
    return RET_OK;
}

static int lvh_tick(const void *unused) {
    int area[4], out, what, arg = 0, turn = lvhs.turn;
    unsigned t = lvh_us();
    (void)unused;
    if (!lvh.win) return RET_REMOVE;
    if (!m1_screen_lit() || !m1_is_top(lvh.win)) {
        unsigned dark_ms = POD_DARK_MS / 4;
        if (lvh_vhud.on) lvh_volhud_clear();
        if (m1_screen_lit()) {
            if (!lvh.away && !lvh.asleep) {
                if (lvh.sleep_cb) lvh.sleep_cb();
                if (lvm_snap_close() && lvh.bitmap && bitmap_lock_buffer_for_write(lvh.bitmap)) {
                    lvu_refr_now();
                    bitmap_unlock_buffer(lvh.bitmap);
                }
                lvh_visit();
            }
            lvh.away = 1;
            lvh_fade_end();
            if (!lvh_top_is_lock()) lvh_bar_off();
            lvh_panel(0);
        } else {
            lvh.dark = 1;
            if (m1_is_top(lvh.win)) {
                if (lvh.page->dark)
                    lvh.page->dark();
                else if (lvh.page->player)
                    lvp_dark();
                if (!lvp_ab_active())
                    dark_ms = lvh_playing() || (lvh.page->dark && lvh.page->dark != lvp_dark) ? POD_DARK_MS
                                                                                              : LVH_DARK_IDLE_MS;
            } else {
                dark_ms = LVH_DARK_IDLE_MS;
            }
            if (lvh.contact == LVH_FIRST || lvh.contact == LVH_ON || lvh.nap.on)
                lvh_panel_abort(lvh.pressed ? LVH_OTHER : LVH_UP);
        }
        lvh_async(0);
        lvh.nap.tap = 0;
        lvh.part.paint_end = 0;
        lvh_retime(dark_ms);
        return RET_REPEAT;
    }
    lvh_check_look(1);
    if (lvh.asleep) {
        lvhs.acting = 1, what = lvh_awake(), lvhs.acting = 0;
        if (turn != lvhs.turn || !lvh.win) return RET_REMOVE;
        lvh_retime(LVH_TICK_MS);
        if (!what) return RET_REPEAT;
    }
    if (lvh.away) {
        lvh.away = 0, lvh.dark = 0, lvh.covered = 0, lvh.bar = ~0u;
        lvh_panel(0); /* drop touches queued while another window was in front */
        if (lvh.page->front) lvh.page->front();
    } else if (lvh.dark) {
        lvh.dark = 0;
        lvh_panel(0);
        if (lvp_on()) lvp_front();
    }
    if (!bitmap_lock_buffer_for_write(lvh.bitmap)) return RET_REPEAT;
    if (lvh.part.paint_end && lvu_moving()) ++lvh.part.n, lvh.part.after += t - lvh.part.paint_end;
    lvh.part.paint_end = 0;
    if (lvh_covered()) {
        lvh.covered = 1;
        lvh.nap.tap = 0;
        lvh_panel(0);
    } else if (lvh.covered) {
        lvh.covered = 0;
        lvh_panel(0); /* drop the tap that just dismissed a dialog or toast */
    } else if (lvh.blind) {
        lvh.nap.tap = 0;
        lvh_panel(0);
        lvh.blind = lvh.fade.on || lvh.slide.on;
    } else
        lvh_panel(1);
    out = lvu_tick(area);
    lvh_toast_expire();
    if (lvh_vhud.on && (int)(time_now_ms() - lvh_vhud.start) >= (int)(lvh_vhud.hold + 150u)) lvh_vhud.on = 0;
    if (lvkb_tracking()) *(volatile int *)BEFORE_PRESS_Y = 0;
    if (lvh.nap.tap) { /* (after a frame: the objects have their places) */
        lvh.nap.tap = 0;
        lvu_touch(LVU_DOWN, lvh.nap.x, lvh.nap.y, time_now_ms() - 40);
        lvu_touch(LVU_UP, lvh.nap.x, lvh.nap.y, time_now_ms());
    }
    bitmap_unlock_buffer(lvh.bitmap);
    if (lvu_moving() || lvh.slide.on || lvh.fade.on) lvh_async(1);
    if (out & LVU_DREW) widget_invalidate_force(lvh.view, lvh.slide.on || lvh.fade.on ? (void *)0 : area);
    if (out & LVU_ACT || lvh.edge.on == 4) {
        int edge_back = lvh.edge.on == 4;
        lvh.edge.on = 0;
        lvh_async(0);
        for (;;) {
            what = edge_back ? (edge_back = 0, LVU_BACK) : lvu_acted(&arg);
            if (what < 0) break;
            if (what == LVU_BACK && !lvh.page->lost) {
                lvhs.acting = 1, lvh_back(), lvhs.acting = 0;
                return RET_REMOVE;
            }
            lvhs.acting = 1;
            if (what == LVU_TOAST_ACT)
                lvh_toast_fire((unsigned)arg);
            else if (what == LVM_ROW)
                lvt_pick(arg);
            else
                lvh.page->act(what, arg);
            lvhs.acting = 0;
            if (turn != lvhs.turn || !lvh.win || lvh.leaving)
                return RET_REMOVE; /* another page has LVGL now, or this one left */
            if (lvh.covered) {
                while (lvu_acted(&arg) >= 0) {
                }
                break;
            }
        }
        if (lvh.slide.ledge_at) {
            lvh.slide.ledge_at = 0;
            if (lvh.slide.on == 3)
                lvh.slide.on = 0, lvh.slide.push = 0, lvh_ghost_drop(), widget_invalidate_force(lvh.view, (void *)0);
        }
        if (lvh_check_look(1)) lvh_async(1), lvh_retime(LVH_TICK_MS);
        lvh.quiet = 0;
        return RET_REPEAT;
    }
    what = lvh.slide.on == 3 || (lvh.slide.on && lvh_slide_step()) ||
           (lvh.fade.on && lvh_fade_step()); /* (3: the finger holds it) */
    if (lvu_busy() || what) lvh_async(1);
    if (!lvp_on() && lvh.over_bar_on) lvh.over_bar_on = 0, lvh.over_bar = 0, lvh.bar = ~0u;
    if (!lvh.overlay && !lvh.fade.on && !lvh.full) lvh_bar_apply();
    if (lvh.fade.on && lvh.fade.ask) lvh.fade.ask = 0, lvh.page->work(); /* (it says the colour the bar fades to) */
    t = lvh_us();
    lvh.quiet =
        what || lvh.page->work() || (out & (LVU_DREW | LVU_AMBIENT)) == LVU_DREW || lvu_busy() ? 0 : lvh.quiet + 1;
    lvh.part.tick_end = lvh_us();
    if (lvu_moving()) lvh.part.work += lvh.part.tick_end - t;
    if (lvh.quiet > LVH_REST_AFTER) lvh_async(0);
    lvh_retime(lvh.quiet > LVH_REST_AFTER ? LVH_REST_MS : LVH_TICK_MS);
    return RET_REPEAT;
}

static int lvh_on_paint(void *ctx, void *e) {
    void *canvas = e ? *(void **)((char *)e + EVENT_PAINT_CANVAS) : (void *)0;
    int r[4] = {0, 0, LVU_W, lvh_h()}, i;
    unsigned t;
    if (!canvas) return RET_OK;
    if (ctx != lvh.win) { /* a page under another one */
        for (i = 0; i < lvhs.n; ++i) {
            int ur[4];
            if (ctx != lvhs.under[i].win) continue;
            ur[0] = 0, ur[1] = 0, ur[2] = LVU_W, ur[3] = lvh_under_h(i);
            /* Asked for itself, its frame an old view: the one that closes stays until the page fades in. */
            if (lvhs.under[i].bare && !lvh.asleep && !lvh.full && lvh.bitmap)
                canvas_draw_image(canvas, lvh.bitmap, r, r);
            else if (lvh.leaving && lvh.direct && i == lvhs.n - 1 && !lvh.full && !lvhs.under[i].full)
                lvh_paint_two(canvas, lvh.bitmap, lvh_under_old(i) ? (void *)0 : lvhs.under[i].bitmap, lvh_cover(),
                              lvh.sheet);
            else if (lvhs.under[i].bare || lvh_under_old(i)) {
                canvas_set_fill_color(canvas, lvh_rgb(lvh_paper()) | 0xff000000u);
                canvas_fill_rect(canvas, 0, 0, ur[2], ur[3]);
            } else
                canvas_draw_image(canvas, lvhs.under[i].bitmap, ur, ur);
        }
        return RET_OK;
    }
    if (!lvh.bitmap) return RET_OK;
    if (!lvh.asleep && lvh_vhud.on &&
        (lvh.away || (int)(time_now_ms() - lvh_vhud.start) >= (int)(lvh_vhud.hold + 150u)))
        lvh_volhud_clear();
    if (lvh.away) lvh_retime(LVH_TICK_MS); /* in front again: not a quarter of a second later */
    t = lvh_us();
    if (lvh.fade.on) {
        if (lvh.asleep && lvh.fade.old)
            canvas_draw_image(canvas, lvh.fade.old, r, r);
        else
            lvh_paint_fade(canvas);
    } else if (!lvh.slide.on)
        canvas_draw_image(canvas, lvh.bitmap, r, r);
    else if (lvh.slide.ghost)
        lvh_paint_two(canvas, lvh.slide.push ? lvh.bitmap : lvh.slide.ghost,
                      lvh.slide.push ? lvh.slide.ghost : lvh.bitmap, lvh.slide.at, lvh.slide.vert);
    else if (lvh.slide.ledge) {
        int edge = LVU_W * (1024 - lvh.slide.at) / 1024;
        if (edge > 0) {
            canvas_set_fill_color(canvas, lvh_rgb(lvh_bar_eff_page(lvh.page, 0u)) | 0xff000000u);
            canvas_fill_rect(canvas, 0, 0, edge, LVU_H);
        }
        lvh_put(canvas, lvh.bitmap, 0, edge, LVU_W - edge);
    } else
        lvh_paint_two(canvas, lvh.bitmap,
                      lvhs.n && !lvh_under_old(lvhs.n - 1) ? lvhs.under[lvhs.n - 1].bitmap : (void *)0, lvh.slide.at,
                      lvh.slide.vert);
    lvh.part.paint_end = lvh_us();
    if (lvh.asleep) return RET_OK;
    if (lvu_moving() && lvh.part.tick_end) lvh.part.before += t - lvh.part.tick_end;
    lvh.part.tick_end = 0;
    lvu_blit(lvh.part.paint_end - t);
    return RET_OK;
}

/* The page slides into view, LVGL is not up: a tap on it counts after the first frame. */
static void lvh_nap(void *e) {
    int type = *(int *)e, p[2] = {*(int *)((char *)e + PE_X), *(int *)((char *)e + PE_Y)};
    widget_to_local(lvh.view, p);
    if (type == EVT_POINTER_DOWN) lvh.nap.on = lvh_shows(p), lvh.nap.tap = 0, lvh.nap.x = p[0], lvh.nap.y = p[1];
    if (!lvh_near(p) || type == EVT_POINTER_ABORT) lvh.nap.on = 0;
    if (type == EVT_POINTER_UP) lvh.nap.tap = lvh.nap.on, lvh.nap.on = 0;
}

static int lvh_on_touch(void *ctx, void *e) {
    int type, p[2];
    (void)ctx;
    if (!e || !lvh.win || lvh.blind) return RET_OK;
    if (lvh.asleep) {
        lvh_nap(e);
        return RET_OK;
    }
    lvh.quiet = 0;
    lvh_retime(LVH_TICK_MS);
    /* A pull from its grabber is not the Control Center's (patch/pulldown.c). One that began on the status bar is: its
     * moves come here too once the finger is over the page, before stock reads the press point. */
    if (lvp_on() && *(int *)e == EVT_POINTER_MOVE && *(volatile int *)PRESSDOWN_Y >= LVU_FS_H - LVU_H)
        *(volatile int *)PRESSDOWN_Y = 480;
    if (lvkb_tracking()) *(volatile int *)BEFORE_PRESS_Y = 0;
    if (lvh.panel) return RET_OK; /* (the next tick reads it) */
    type = *(int *)e;
    p[0] = *(int *)((char *)e + PE_X), p[1] = *(int *)((char *)e + PE_Y);
    widget_to_local(lvh.view, p);
    {
        unsigned ms = *(unsigned *)((char *)e + 8);
        if (!ms) ms = time_now_ms();
        if (type == EVT_POINTER_DOWN) {
            if (!lvh_shows(p)) return RET_OK;
            lvh.down = 1;
            widget_grab(lvh.win, lvh.view); /* the moves and the release come here wherever they go */
            lvu_touch(LVU_DOWN, p[0], p[1], ms);
        } else if (lvh.down && type == EVT_POINTER_MOVE) {
            lvu_touch(LVU_MOVE, p[0], p[1], ms);
        } else if (lvh.down) {
            lvh.down = 0;
            widget_ungrab(lvh.win, lvh.view);
            lvu_touch(type == EVT_POINTER_ABORT ? LVU_ABORT : LVU_UP, p[0], p[1], ms);
        }
    }
    return RET_OK;
}

/* The page's end; its last frame is the caller's when it asks for it. */
static void lvh_free(void **frame, int keep_bar) {
    lvh_fade_end();
    if (lvh.win && !keep_bar) lvh_bar_off();
    lvh_undraw();
    if (!lvhs.n) lvh_caches_drop();
    if (lvh.bar_bmp) bitmap_destroy(lvh.bar_bmp);
    if (frame)
        *frame = lvh.bitmap;
    else if (lvh.bitmap)
        bitmap_destroy(lvh.bitmap);
    if (lvh.page) lvs_leave(), lvh.page->end();
    memset(&lvh, 0, sizeof lvh);
}

/* A page that waits ends, whatever is open above it: that one's data steps aside. */
static void lvh_end_under(int i) {
    const lvh_page *p = lvhs.under[i].page;
    void *own = lvhs.under[i].own;
    lvh_swap_over(i);
    if (own) lvh_swap(p->data, own, p->size);
    lvs_leave();
    p->end();
    if (own) lvh_swap(p->data, own, p->size);
    lvh_swap_over(i);
    free(own);
    free(lvhs.under[i].over);
}

static int lvh_on_destroy(void *ctx, void *e) {
    void *frame = (void *)0;
    int i, at, from_overlay;
    (void)e;
    if (ctx == lvh_tst.win) lvh_toast_end((lvh_undo_fn)0);
    for (i = 0; i < lvhs.n; ++i) { /* one that waited under another: Home closes them all */
        if (ctx != lvhs.under[i].win) continue;
        if (lvhs.leave_bar_bmp && lvhs.leave_bar_bmp == lvhs.under[i].over_strip_bmp) {
            lvhs.leave_bar_bmp = (void *)0;
            m1_bar_over(lvhs.under[i].win, (m1_bar_paint_t)0);
        }
        lvh_end_under(i);
        if (lvhs.under[i].bar_bmp) bitmap_destroy(lvhs.under[i].bar_bmp);
        bitmap_destroy(lvhs.under[i].bitmap);
        for (--lvhs.n; i < lvhs.n; ++i) lvhs.under[i] = lvhs.under[i + 1];
        return RET_OK;
    }
    if (ctx != lvh.win) return RET_OK; /* an earlier window's end leaves a newer page alone */
    if (!lvh.asleep) {
        if (lvh.page->leave) lvh.page->leave();
        lvh_log();
    }
    at = lvh_cover(); /* (closed while it still came in: from there) */
    from_overlay = lvh.overlay && lvh.direct && lvhs.n > 0 && !lvhs.under[lvhs.n - 1].full;
    {
        int from_sheet = lvh.sheet, was_direct = lvh.direct;
        int morph_out = lvh.morph.on && lvu_morph_closing();
        int can_slide = lvhs.n && lvh.direct && !lvh.asleep && !lvh.overlay && !morph_out && !lvh.full &&
                        !lvhs.under[lvhs.n - 1].full;
        unsigned bar = lvh.bar_rgb;
        lvh_free(can_slide ? &frame : (void **)0, from_overlay);
        if (lvhs.n) lvh_wake(frame, at, from_overlay, from_sheet, was_direct, bar);
    }
    return RET_OK;
}

static int lvh_begin(void) {
    unsigned t = lvh_us();
    int r, h = lvh_h();
    if (lvh.page->begin(lvh.win)) return -1;
    lvh.bitmap = bitmap_create_ex(LVU_W, h, LVU_W * 4, BITMAP_RGBA8888);
    if (!lvh.bitmap) return -1;
    *(unsigned short *)((char *)lvh.bitmap + BITMAP_FLAGS) |= 1; /* OPAQUE */
    if (!lvh.full && (lvh.overlay || lvh.morph.on)) {
        const unsigned *src = lvh.seed ? lvh.seed : lvh_under_pixels();
        unsigned *dst = src ? (unsigned *)bitmap_lock_buffer_for_write(lvh.bitmap) : (unsigned *)0;
        if (dst) {
            memcpy(dst, src, LVU_W * LVU_H * 4);
            bitmap_unlock_buffer(lvh.bitmap);
        }
    }
    r = lvh_draw();
    if (!r && lvh.full && bitmap_lock_buffer_for_write(lvh.bitmap)) {
        int area[4];
        lvu_tick(area);
        bitmap_unlock_buffer(lvh.bitmap);
    }
    lvh.open_us = lvh_us() - t;
    return r;
}

/* The view takes the touches and the paint, and the timer runs. 0 on success, -1 on failure. */
static int lvh_run(void) {
    static const int touches[4] = {EVT_POINTER_DOWN, EVT_POINTER_MOVE, EVT_POINTER_UP, EVT_POINTER_ABORT};
    int i;
    for (i = 0; i < 4; ++i)
        if (!widget_on(lvh.view, touches[i], lvh_on_touch, (void *)0)) return -1;
    if (!widget_on(lvh.view, EVT_AFTER_PAINT, lvh_on_paint, lvh.win)) return -1;
    if (!lvh.full) widget_on(lvh.win, EVT_WINDOW_TO_FG, lvh_on_fg, lvh.win);
    lvh_timer();
    return lvh.timer ? 0 : -1;
}

int lvh_is_top(void) { return lvh.win && m1_is_top(lvh.win); }
int lvh_is_covered(void) { return lvh.win && lvh.covered; }
int lvh_unready(void) { return lvh.win && (lvh.leaving || (lvh.asleep && m1_is_top(lvh.win))); }
int lvh_busy(void) {
    if (!lvh.win || lvh.asleep || lvh.away || lvh.covered) return 0;
    return lvh.down || lvh.contact == LVH_FIRST || lvh.contact == LVH_ON || lvh.edge.on || lvh.slide.on ||
           lvh.fade.on || (lvh.page && lvh.page->view == &lve_view ? lve_scrolling() : lvu_moving());
}

const unsigned *lvh_under_pixels(void) {
    const unsigned *px;
    if (lvhs.n <= 0 || !lvh.direct) return (const unsigned *)0;
    px = lvh_pixels(lvhs.under[lvhs.n - 1].bitmap);
    return px && lvhs.under[lvhs.n - 1].full ? px + LVU_W * LVU_OVER : px;
}

void lvh_under_bar(unsigned *rgb, const unsigned **bar_px) {
    int top, old;
    if (rgb) *rgb = 0;
    if (bar_px) *bar_px = (const unsigned *)0;
    if (!lvhs.n || !lvh.direct) return;
    top = lvhs.n - 1;
    old = lvh_under_old(top);
    if (!old && lvhs.under[top].full) {
        if (bar_px) *bar_px = lvh_pixels(lvhs.under[top].bitmap);
        return;
    }
    if (!old && lvhs.under[top].over_bar_on) {
        if (rgb) *rgb = lvhs.under[top].over_bar;
        if (bar_px && lvhs.under[top].over_strip) *bar_px = lvhs.under[top].over_strip;
        return;
    }
    if (lvh_under_stale(top)) {
        if (rgb) *rgb = lvh_bar_eff_page(lvhs.under[top].page, 0u);
        return;
    }
    if (rgb) *rgb = lvh_bar_eff_page(lvhs.under[top].page, lvhs.under[top].bar_said);
    if (bar_px && lvhs.under[top].bar_px_on && lvhs.under[top].bar_bmp) *bar_px = lvh_pixels(lvhs.under[top].bar_bmp);
}

/* With the foreground saved, wake page i for one frame and park it back in the same slot. overlay: Control Center is
 * over it, and any page returns as when that closes; else only Now Playing. */
static int lvh_draw_under(int i, int overlay) {
    lvh_swap_over(i);
    lvh_unpark(i);
    if (lvh_under_stale(i)) {
        lvh.said = 0;
        if (!overlay) lvh.over_bar = 0, lvh.over_bar_on = lvh.bar_px_on = lvh.bar_px_auto = 0; /* (as lvh_wake) */
    }
    lvh.asleep = lvh.away = 0;
    if (lvh.page->wake) lvh.page->wake();
    if (lvh_draw()) {
        lvh_undraw();
        lvh_swap_over(i);
        return -1;
    }
    lvt_wake(), lvp_wake();
    if (overlay && lvh.page->front)
        lvh.page->front();
    else
        lvp_front();
    if (bitmap_lock_buffer_for_write(lvh.bitmap)) {
        lvu_refr_now();
        bitmap_unlock_buffer(lvh.bitmap);
    }
    lvp_bar_sync();
    if (overlay && lvh.page->suspend) lvh.page->suspend();
    lvh_park(i, overlay);
    return 1;
}

/* Lend LVGL to page i underneath for a frame: 1, or -1. */
static int lvh_lend(int i, int overlay) {
    int result, acting = lvhs.acting;
    void *keep = lvh_alloc(sizeof lvh);
    if (!keep) return -1;
    lvhs.acting = 1;
    lvh_drop_view();
    memcpy(keep, &lvh, sizeof lvh);
    lvhs.n = i;
    result = lvh_draw_under(i, overlay);
    lvhs.n = i + 1;
    memcpy(&lvh, keep, sizeof lvh);
    lvh_release(keep);
    if (lvh.page->wake) lvh.page->wake();
    if (lvh_draw()) lvh.asleep = lvh.away = 1; /* the next tick tries again */
    lvhs.acting = acting;
    return result;
}

int lvh_under_aged(void) { return lvhs.n > 0 && lvh.direct && lvh_under_old(lvhs.n - 1); }

int lvh_under_shows(void *rec) {
    int i = lvhs.n - 1, shows;
    if (i < 0 || !lvh.direct || lvhs.under[i].own) return 1;
    lvh_swap_over(i), shows = lvp_shows(rec), lvh_swap_over(i);
    return shows;
}

/* Lend LVGL to Now Playing underneath. 1 drawn, 0 busy, -1 unavailable. */
int lvh_under_refresh(void) {
    int i = lvhs.n - 1, on;
    if (i < 0 || !lvh.win || !lvh.direct || lvhs.under[i].own) return -1;
    if (lvh.asleep || lvh.leaving || lvh.slide.on || lvh.fade.on || lvh_tst.on || lvh_vhud.on) return 0;
    lvh_swap_over(i), on = lvp_on(), lvh_swap_over(i);
    return on ? lvh_lend(i, 0) : -1;
}

/* The theme changed under Control Center: the page below is drawn again in it, and the screen crossfades there.
 * 1 drawn, 0 not while something moves, -1 there is none to draw (the crossfade runs). */
int lvh_under_relight(void) {
    int i = lvhs.n - 1, r;
    unsigned look, said;
    int px_on, morph_on;
    if (!lvh.win || lvh.asleep || lvh.leaving || lvh.slide.on || lvh_tst.on || lvh_vhud.on || lvu_busy()) return 0;
    lvh_fade_start(lvh.bar_rgb, (void *)0);
    if (lvh.bar_px_on) lvh.fade.bar_on = 0; /* (a strip does not fade) */
    if (i < 0 || !lvh.direct || lvhs.under[i].own) return -1;
    look = lvhs.under[i].look, said = lvhs.under[i].bar_said;
    px_on = lvhs.under[i].bar_px_on, morph_on = lvhs.under[i].morph_on;
    r = lvh_lend(i, 1);
    /* As it was put away: lvh_wake draws a stale page afresh, and after there and back its colours are good again. */
    lvhs.under[i].look = look, lvhs.under[i].bar_said = said;
    lvhs.under[i].bar_px_on = px_on, lvhs.under[i].morph_on = morph_on;
    lvh.bar = ~0u, lvh.bar_px_bound = 0, lvh.bar_src = (const unsigned *)0; /* (the page below had the status bar) */
    return r;
}

/* A picture of a page drawn in the other theme, its greys as this one has them. */
void lvh_turn(unsigned *px, int n) {
    int light = pal_light(), i, s;
    for (i = 0; i < n; ++i) {
        unsigned c = px[i], out = 0xff000000u;
        if (!light_is_neutral(c & 0xffffff)) continue;
        for (s = 0; s < 24; s += 8) {
            unsigned v = c >> s & 255;
            out |= (light ? LIGHT_PAPER - v * (LIGHT_PAPER - LIGHT_INK) / 255 : lvh_unflip(v, 255, 0)) << s;
        }
        px[i] = out;
    }
}

int lvh_own_top(void) { return lvh.win && lvp_over() && m1_is_top(lvh.win); }

static int lvh_can_player(void) {
    return lvh.win && !lvh.asleep && !lvh.leaving && m1_is_top(lvh.win) && lvh.page->player && lvh.page->view->player;
}

int lvh_player(void) { return lvh_can_player() && (lvp_on() || lvp_now(lvh.win, -1)); }

int lvh_player_radio(void) { return lvh_can_player() && (lvp_on() || lvp_radio(lvh.win, -1)); }

int lvh_queue(void) {
    if (!lvh_can_player()) return 0;
    if (!lvp_on() && !lvp_now(lvh.win, -1)) return 0;
    return lvk_open(lvh.win) == 0;
}

static struct {
    void *queue;
    int active;
} lvh_q __attribute__((section(".scratch")));

static int lvh_q_start(int idx, int cls, void (*open)(void *queue, int idx, int cls)) {
    open(lvh_q.queue, idx, cls);
    return 0;
}

int lvh_play_queue(void *queue, int idx, int cls) {
    void *rec;
    int r;
    if (lvh_q.active || !queue || !lvh_can_player()) return 0;
    rec = idx >= 0 && (unsigned)idx < deque_size(queue) ? deque_at(queue, (unsigned)idx) : (void *)0;
    lvh_q.queue = queue;
    lvh_q.active = 1;
    r = lvp_play(lvh.win, rec, -1, lvh_q_start, idx, cls);
    lvh_q.active = 0;
    lvh_q.queue = (void *)0;
    return r;
}

/* Page i (lvhs.n: the one in front), open already, is asked for itself: Now Playing, a layer over it, goes. moves: it
 * comes back on another view than the one it left. */
static void lvh_bare(int i, int moves) {
    if (i < lvhs.n)
        lvh_swap_over(i), lvhs.under[i].bare = moves || lvp_on(), lvh_swap_over(i);
    else if (lvh.asleep && (moves || lvp_on()))
        lvp_drop(), lvh_fill_paper(lvh.bitmap), lvh.blind = 1;
    else if (lvp_on())
        lvn_close();
}

static int lvh_open_impl(const lvh_page *page, int overlay, int sheet, int full) {
    void *win, *over = (void *)0, *own = (void *)0;
    int i, direct = 0, same = -1;
    int m_armed = lvhs.morph_req.armed;
    lvhs.morph_req.armed = 0;
    if (lvh.win && lvh.leaving) return -1;
    if (lvh.win && overlay && (lvhs.acting || (m1_is_top(lvh.win) && lvh_covered())))
        return -1; /* (a stock page over the LVGL one does not cover the overlay) */
    if (lvh.win) { /* over the page in front, when that can wait */
        if (lvh.page == page) same = lvhs.n;
        for (i = 0; i < lvhs.n; ++i)
            if (lvhs.under[i].page == page && !lvhs.under[i].own) same = i;
        if (same >= 0 && !page->data) { /* it is open: what covers it closes */
            if (page->view != &lvn_view) lvh_bare(same, 0);
            m1_uncover(same < lvhs.n ? lvhs.under[same].win : lvh.win);
            return 0;
        }
        direct = m1_is_top(lvh.win);
        if (lvhs.n == LVH_UNDER || (lvh.asleep ? direct : lvh_park_mode_now() == LVH_PARK_BLOCKED)) return -1;
        over = calloc(1, lvh_over_size());
        own = same >= 0 ? calloc(1, page->size) : (void *)0;
        if (!over || (same >= 0 && !own)) {
            free(over);
            free(own);
            return -1;
        }
    }
    win = window_open(full ? "m1plus_lvgl_fs" : "m1plus_lvgl");
    if (!win) {
        free(over);
        free(own);
        return -1;
    }
    if (lvh.win) {
        if (!lvh.asleep && lvh.page->suspend) lvh.page->suspend();
        lvh_sleep(over, direct && (overlay || m_armed));
    }
    if (own) lvh_swap(page->data, own, page->size), lvhs.under[same].own = own;
    memset(&lvh, 0, sizeof lvh);
    lvh.opened = time_now_ms(), lvh.bar = ~0u;
    lvh.win = win, lvh.page = page, lvh.direct = direct, lvh.overlay = overlay, lvh.sheet = sheet, lvh.full = full;
    if (direct && !overlay && !full && m_armed) lvh.morph.on = 1, lvh.morph.from = lvhs.morph_req.from;
    lvh.view = widget_lookup(lvh.win, "lv_view", 1);
    if (!lvh.view || !widget_on(lvh.win, EVT_DESTROY, lvh_on_destroy, lvh.win) || lvh_begin() || lvh_run()) {
        lvh_free((void **)0, overlay && direct && lvhs.n > 0 && !lvhs.under[lvhs.n - 1].full);
        navigator_back();
        if (lvhs.n) lvh_wake((void *)0, 0, overlay && direct && !lvhs.under[lvhs.n - 1].full, 0, direct, 0u);
        return -1;
    }
    if (!overlay && !full) lvh_bar_apply();
    if (lvh.morph.on) {
        if (lvu_morphed())
            lvh.morph.open = 1;
        else
            lvh.morph.on = 0;
    }
    if (direct && !overlay && !full && !lvh.morph.on && (!lvhs.n || !lvhs.under[lvhs.n - 1].full))
        lvh_slide(1, 0), lvh.slide.vert = sheet;
    return 0;
}

int lvh_open(const lvh_page *page) { return lvh_open_impl(page, 0, 0, 0); }

int lvh_open_sheet(const lvh_page *page) { return lvh_open_impl(page, 0, 1, 0); }

int lvh_open_overlay(const lvh_page *page) { return lvh_open_impl(page, 1, 0, 0); }

int lvh_open_fullscreen(const lvh_page *page) { return lvh_open_impl(page, 0, 0, 1); }

void lvh_on_sleep(void (*fn)(void)) { lvh.sleep_cb = fn; }

int lvh_uncover_match(const lvh_page *page, int (*match)(void *data, int ctx), int ctx) {
    int i, m;
    if (!page || !match || !lvh.win) return 0;
    if (lvh.page == page && !lvh.leaving && (m = match(page->data, ctx)) != 0) {
        lvh_bare(lvhs.n, m == 2);
        m1_uncover(lvh.win);
        return lvh.asleep ? 1 : 2;
    }
    for (i = lvhs.n - 1; i >= 0; --i) {
        void *d;
        if (lvhs.under[i].page != page) continue;
        d = lvhs.under[i].own ? lvhs.under[i].own : page->data;
        if ((m = match(d, ctx)) != 0) {
            lvh_bare(i, m == 2);
            m1_uncover(lvhs.under[i].win);
            return 1;
        }
    }
    return 0;
}

int lvh_home(const lvh_page *page, void *win) {
    if (lvh.win || lvhs.n) return -1;
    memset(&lvh, 0, sizeof lvh);
    lvh.opened = time_now_ms(), lvh.bar = ~0u;
    lvh.win = win, lvh.page = page;
    lvh.view = view_create(win, 0, 0, LVU_W, LVU_H);
    if (!lvh.view || lvh_begin() || !widget_on(win, EVT_DESTROY, lvh_on_destroy, win) || lvh_run()) {
        if (lvh.view) widget_destroy(lvh.view);
        lvh_free((void **)0, 0);
        return -1;
    }
    lvh_fade_black(LVH_BOOT_FADE_MS);
    return 0;
}
