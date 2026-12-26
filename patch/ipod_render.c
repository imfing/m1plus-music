/* A display model owns strings and (only while moving) cloned images, and renders directly into the Pod's
 * 320 x 480 RGBA8888 LVGL pixel buffer via ip_canvas. Paint never allocates. No borrowed library record survives a query.
 * MIT, Copyright (c) 2026 Xin. */
#include "stock.h"
#include "offsets.inc"
#include "ipod_render.h"

#define COMMANDS 192
#define TEXT_WORDS 2048
#define IMAGES 8
#define SLIDE_MS 280 /* the reference's push and pop: 280 ms, eased out (the iPod video) */
#define SPLIT_MS 200 /* the split: the halves part and close over a fullscreen page faster than a push */
#define COVER_MS \
    300 /* the cover slide: 320 px at a steady speed, the menu pushed over its second half (the reference video: 9 frames at 30 fps, linear) */
#define I(p, o) (*(int *)((char *)(p) + (o)))

enum { DRAW_FILL, DRAW_TEXT, DRAW_IMAGE };
struct command {
    int kind, rect[4], src[4],
        edge; /* edge: the image is the menu half's edge shadow (ip_render_edge): it belongs to the left half of a split */
    unsigned color, text, n;
    void *style, *bitmap;
};
struct picture {
    struct command commands[COMMANDS];
    unsigned text[TEXT_WORDS];
    unsigned count, used;
    int valid;
};
static struct {
    struct picture *last, *old, *cap; /* cap: what ip_render_raster records (dry: nothing is drawn) */
    struct picture *rec; /* the picture being recorded: last, or cap */
    void *style, *edge, *images[IMAGES];
    unsigned nimages, start, elapsed, ms;
    int recording, overflow, active, direction, width, split, cover, dry;
} render __attribute__((section(".scratch")));

typedef struct {
    short x, y;
    unsigned short w, h, advance;
    unsigned char format, pitch;
    const unsigned char *data;
} raster_glyph;

static unsigned mix(unsigned v, unsigned c, unsigned a) {
    unsigned k = a + (a >> 7);
    return 0xff000000u | (((v & 0xff00ffu) * (256 - k) + (c & 0xff00ffu) * k) >> 8 & 0xff00ffu) |
           (((v & 0xff00u) * (256 - k) + (c & 0xff00u) * k) >> 8 & 0xff00u);
}

void ip_canvas_init(ip_canvas *c, unsigned *fb, int w, int h, int x0, int y0, int x1, int y1) {
    void *fm = font_manager();
    memset(c, 0, sizeof *c);
    c->clip[0] = x0, c->clip[1] = y0, c->clip[2] = x1, c->clip[3] = y1;
    c->fb = fb, c->fb_w = w, c->fb_h = h;
    c->font_reg = fm ? font_manager_get_font(fm, "default", 0) : (void *)0;
    c->font_bold = fm ? font_manager_get_font(fm, "lyrics", 0) : (void *)0;
}

static void clear_old(void) {
    unsigned i;
    for (i = 0; i < render.nimages; ++i) bitmap_destroy(render.images[i]);
    render.nimages = 0;
    render.active = 0;
}

void ip_render_cancel(void) {
    clear_old();
    if (render.last) render.last->valid = 0;
}

void ip_render_close(void) {
    clear_old();
    if (render.last) free(render.last);
    if (render.old) free(render.old);
    if (render.cap) free(render.cap);
    memset(&render, 0, sizeof render);
}

void ip_render_open(void) {
    ip_render_close();
    render.last = calloc(1, sizeof(struct picture));
    render.old = calloc(1, sizeof(struct picture));
    render.cap = calloc(1, sizeof(struct picture));
    if (!render.last || !render.old || !render.cap) ip_render_close();
}

static void *clone(void *source) {
    unsigned w = (unsigned)I(source, 0), h = (unsigned)I(source, 4), pitch, y;
    const unsigned char *src;
    unsigned char *dst;
    void *copy;
    if (!w || !h || w > 320 || h > 264 || *(unsigned short *)((char *)source + BITMAP_FORMAT) != BITMAP_RGBA8888)
        return (void *)0;
    pitch = bitmap_get_line_length(source);
    if (pitch < w * 4) return (void *)0;
    copy = bitmap_create_ex(w, h, w * 4, BITMAP_RGBA8888);
    if (!copy) return (void *)0;
    src = bitmap_lock_buffer_for_read(source);
    dst = bitmap_lock_buffer_for_write(copy);
    if (src && dst)
        for (y = 0; y < h; ++y) memcpy(dst + y * w * 4, src + y * pitch, w * 4);
    if (src) bitmap_unlock_buffer(source);
    if (dst) bitmap_unlock_buffer(copy);
    if (!src || !dst) {
        bitmap_destroy(copy);
        return (void *)0;
    }
    return copy;
}

int ip_render_transition(int direction, int width) {
    void *original[IMAGES];
    unsigned i, j;
    /* Fast input settles immediately, rather than stacking transitions or snapshots. */
    if (render.active) {
        ip_render_cancel();
        return 0;
    }
    if (!render.last || !render.old || !render.last->valid) return 0;
    memcpy(render.old, render.last, sizeof(struct picture));
    /* width 0: the split. The menu half and the artwork pane of a split page part (opening a fullscreen page) or close over it; every command is kept. */
    render.split = width == 0;
    if (render.split) width = IP_SPLIT_X;
    /* width -1: the cover. A full-width page comes in over a split page's still artwork pane and pushes its menu half out on the left (closing, the reverse). */
    render.cover = width < 0;
    if (render.cover) width = IP_W;
    render.ms = render.cover ? COVER_MS : render.split ? SPLIT_MS : SLIDE_MS;
    /* Half-width navigation does not move or clone the stationary artwork pane. */
    for (i = 0, j = 0; i < render.old->count; ++i) {
        if (render.split) {
            j = render.old->count;
            break;
        }
        struct command *c = &render.old->commands[i];
        if (c->rect[0] >= width || c->rect[0] + c->rect[2] <= 0) continue;
        if (i != j) memcpy(&render.old->commands[j], c, sizeof *c);
        ++j;
    }
    render.old->count = j;
    for (i = 0; i < render.old->count; ++i) {
        struct command *c = &render.old->commands[i];
        if (c->kind != DRAW_IMAGE) continue;
        for (j = 0; j < render.nimages; ++j)
            if (original[j] == c->bitmap) break;
        if (j == render.nimages) {
            void *copy;
            if (j >= IMAGES || !(copy = clone(c->bitmap))) {
                ip_render_cancel();
                return 0;
            }
            original[j] = c->bitmap;
            render.images[render.nimages++] = copy;
        }
        c->bitmap = render.images[j];
    }
    render.direction = direction;
    render.width = width;
    render.start = time_now_ms();
    render.elapsed = 0;
    render.active = 1;
    render.last->valid = 0;
    return 1;
}

int ip_render_active(void) { return render.active; }
/* The slide's clock starts again: after the new level's query, which may take longer than the slide (Music > Songs on a big library), so the slide is seen whole. */
void ip_render_restart(void) {
    if (render.active) render.start = time_now_ms(), render.elapsed = 0;
}
int ip_render_width(void) { return render.width; }
int ip_render_split(void) { return render.active && render.split; }
int ip_render_cover(void) { return render.active && render.cover; }
int ip_render_direction(void) { return render.direction; }
void ip_render_edge(void *bitmap) {
    render.edge = bitmap;
} /* the menu edge's shadow image: recorded images that are it replay with the menu half */

int ip_render_tick(void) {
    if (!render.active) return 0;
    render.elapsed = time_now_ms() - render.start;
    if (render.elapsed >= render.ms) clear_old();
    return 1;
}

/* The shadow's leading columns left out while a split slides: none to all IP_SHADOW_W as the halves part, all to none as they close, so the shadow fades with the
 * slide and is whole only when the menu rests (no jump when the halves meet). 0 outside a split. */
int ip_render_shadow_skip(void) {
    unsigned p;
    if (!render.active || !render.split) return 0;
    p = render.elapsed * 1024 / render.ms;
    if (p > 1024) p = 1024;
    return (int)((render.direction > 0 ? p : 1024 - p) * IP_SHADOW_W / 1024);
}

void ip_render_offsets(int *outgoing, int *incoming) {
    unsigned p = render.elapsed * 1024 / render.ms;
    unsigned eased;
    if (p > 1024) p = 1024;
    if (render.cover)
        eased = p; /* the cover slide is linear */
    else if (render.split)
        eased = (p * p / 1024) * (3072 - 2 * p) / 1024; /* the split eases in and out */
    else
        eased = 1024 - (1024 - p) * (1024 - p) /
                           1024; /* push and pop ease out: a third of the way in the first frame, as the iPod's */
    int travel = (int)(render.width * eased / 1024);
    *outgoing = render.direction > 0 ? -travel : travel;
    *incoming = render.direction > 0 ? render.width - travel : travel - render.width;
}

void ip_render_begin(void) {
    if (!render.last) return;
    render.last->count = render.last->used = 0;
    render.last->valid = 0;
    render.rec = render.last;
    render.overflow = 0;
    render.recording = 1;
}

void ip_render_end(void) {
    render.recording = 0;
    if (render.last) render.last->valid = !render.overflow;
}

static struct command *append(int kind, const int *rect) {
    struct command *c;
    if (!render.recording || !render.rec) return (struct command *)0;
    if (render.rec->count == COMMANDS) {
        render.overflow = 1;
        return (struct command *)0;
    }
    c = &render.rec->commands[render.rec->count++];
    c->kind = kind, c->edge = 0;
    memcpy(c->rect, rect, 4 * sizeof(int));
    return c;
}

/* ---------------------------------------------------------------------------
 * Software RGBA8888 canvas drawing primitives (into ip_canvas->fb)
 */
static void fb_fill(const ip_canvas *cv, int x, int y, int w, int h, unsigned rgb) {
    int x0, y0, x1, y1, r, k;
    unsigned px;
    if (!cv || !cv->fb || w <= 0 || h <= 0) return;
    x0 = x + cv->ox, y0 = y + cv->oy, x1 = x0 + w, y1 = y0 + h;
    if (x0 < cv->clip[0]) x0 = cv->clip[0];
    if (y0 < cv->clip[1]) y0 = cv->clip[1];
    if (x1 > cv->clip[2] + 1) x1 = cv->clip[2] + 1;
    if (y1 > cv->clip[3] + 1) y1 = cv->clip[3] + 1;
    if (x0 < 0) x0 = 0;
    if (y0 < 0) y0 = 0;
    if (x1 > cv->fb_w) x1 = cv->fb_w;
    if (y1 > cv->fb_h) y1 = cv->fb_h;
    if (x0 >= x1 || y0 >= y1) return;
    px = 0xff000000u | rgb;
    for (r = y0; r < y1; ++r) {
        unsigned *row = cv->fb + r * cv->fb_w;
        for (k = x0; k < x1; ++k) row[k] = px;
    }
}

static void *style_font(const ip_canvas *cv, const ip_style *st) {
    return st && st->bold && cv->font_bold ? cv->font_bold : cv->font_reg;
}

static void fb_text(const ip_canvas *cv, const unsigned *text, unsigned n, const int *rect, unsigned rgb_override,
                    int use_override) {
    const ip_style *st;
    void *font;
    unsigned size, rgb, i;
    int cx0, cy0, cx1, cy1, pen, top, r, k;
    short vm[4] = {0, 0, 0, 0};
    raster_glyph g;
    if (!cv || !cv->fb || !n || rect[2] <= 0 || rect[3] <= 0) return;
    st = cv->style;
    font = style_font(cv, st);
    if (!font) return;
    size = st ? st->px : 16u;
    rgb = use_override ? rgb_override : (st ? st->rgb : 0u);
    cx0 = rect[0] + cv->ox, cy0 = rect[1] + cv->oy;
    cx1 = cx0 + rect[2] - 1, cy1 = cy0 + rect[3] - 1;
    if (cx0 < cv->clip[0]) cx0 = cv->clip[0];
    if (cy0 < cv->clip[1]) cy0 = cv->clip[1];
    if (cx1 > cv->clip[2]) cx1 = cv->clip[2];
    if (cy1 > cv->clip[3]) cy1 = cv->clip[3];
    if (cx0 < 0) cx0 = 0;
    if (cy0 < 0) cy0 = 0;
    if (cx1 >= cv->fb_w) cx1 = cv->fb_w - 1;
    if (cy1 >= cv->fb_h) cy1 = cv->fb_h - 1;
    if (cx0 > cx1 || cy0 > cy1) return;
    pen = rect[0] + cv->ox;
    if (st && st->align) {
        int tw = 0;
        for (i = 0; i < n; ++i) tw += font_get_glyph(font, text[i], size, &g) ? 4 : g.advance + 1;
        pen = rect[0] + cv->ox + rect[2] - tw;
    }
    font_get_vmetrics(vm, font, size);
    top = rect[1] + cv->oy + ((rect[3] - (int)size) >> 1) + vm[0];
    for (i = 0; i < n; ++i) {
        if (font_get_glyph(font, text[i], size, &g)) {
            pen += 4;
            continue;
        }
        if (g.data && g.format == GLYPH_FORMAT_ALPHA) {
            for (r = 0; r < g.h; ++r) {
                int y = top + g.y + r;
                unsigned *row;
                if (y < cy0 || y > cy1) continue;
                row = cv->fb + y * cv->fb_w;
                for (k = 0; k < g.w; ++k) {
                    int x = pen + g.x + k;
                    unsigned a;
                    if (x < cx0 || x > cx1) continue;
                    a = g.data[r * g.w + k];
                    if (a) row[x] = mix(row[x], rgb, a);
                }
            }
        }
        pen += g.advance + 1;
    }
}

static void fb_image(const ip_canvas *cv, void *bitmap, const int *src, const int *dst) {
    static const unsigned char at[4][4] = BITMAP_RGBA_AT;
    unsigned format, pitch;
    int bw, bh, dx0, dy0, cx0, cy0, cx1, cy1, x, y;
    const unsigned char *data, *o;
    if (!cv || !cv->fb || !bitmap || dst[2] <= 0 || dst[3] <= 0 || src[2] <= 0 || src[3] <= 0) return;
    format = (unsigned)(*(unsigned short *)((char *)bitmap + BITMAP_FORMAT)) - 1u;
    if (format >= 4) return;
    bw = I(bitmap, 0), bh = I(bitmap, 4);
    if (bw <= 0 || bh <= 0) return;
    dx0 = dst[0] + cv->ox, dy0 = dst[1] + cv->oy;
    cx0 = dx0, cy0 = dy0, cx1 = dx0 + dst[2] - 1, cy1 = dy0 + dst[3] - 1;
    if (cx0 < cv->clip[0]) cx0 = cv->clip[0];
    if (cy0 < cv->clip[1]) cy0 = cv->clip[1];
    if (cx1 > cv->clip[2]) cx1 = cv->clip[2];
    if (cy1 > cv->clip[3]) cy1 = cv->clip[3];
    if (cx0 < 0) cx0 = 0;
    if (cy0 < 0) cy0 = 0;
    if (cx1 >= cv->fb_w) cx1 = cv->fb_w - 1;
    if (cy1 >= cv->fb_h) cy1 = cv->fb_h - 1;
    if (cx0 > cx1 || cy0 > cy1) return;
    pitch = bitmap_get_line_length(bitmap);
    data = bitmap_lock_buffer_for_read(bitmap);
    if (!data) return;
    o = at[format];
    if (src[2] == dst[2] && src[3] == dst[3] && format == BITMAP_RGBA8888 - 1) {
        for (y = cy0; y <= cy1; ++y) {
            int sy = src[1] + y - dy0;
            const unsigned *srow;
            unsigned *drow;
            if ((unsigned)sy >= (unsigned)bh) continue;
            srow = (const unsigned *)(data + (unsigned)sy * pitch);
            drow = cv->fb + y * cv->fb_w;
            for (x = cx0; x <= cx1; ++x) {
                int sx = src[0] + x - dx0;
                unsigned p, a;
                if ((unsigned)sx >= (unsigned)bw) continue;
                p = srow[sx], a = p >> 24;
                if (a == 255)
                    drow[x] = p;
                else if (a)
                    drow[x] = mix(drow[x], p, a);
            }
        }
    } else {
        for (y = cy0; y <= cy1; ++y) {
            int sy = src[1] + (y - dy0) * src[3] / dst[3];
            const unsigned char *srow;
            unsigned *drow;
            if ((unsigned)sy >= (unsigned)bh) continue;
            srow = data + (unsigned)sy * pitch;
            drow = cv->fb + y * cv->fb_w;
            for (x = cx0; x <= cx1; ++x) {
                int sx = src[0] + (x - dx0) * src[2] / dst[2];
                const unsigned char *sp;
                unsigned a, p;
                if ((unsigned)sx >= (unsigned)bw) continue;
                sp = srow + sx * 4;
                a = sp[o[3]];
                if (!a) continue;
                p = (unsigned)sp[o[0]] | (unsigned)sp[o[1]] << 8 | (unsigned)sp[o[2]] << 16 | 0xff000000u;
                drow[x] = a == 255 ? p : mix(drow[x], p, a);
            }
        }
    }
    bitmap_unlock_buffer(bitmap);
}

__attribute__((noinline)) void ip_render_prepare(void *style, void *canvas) {
    render.style = style;
    if (canvas) ((ip_canvas *)canvas)->style = (const ip_style *)style;
}

__attribute__((noinline)) float ip_render_measure(void *canvas, const unsigned *text, unsigned n) {
    const ip_canvas *cv = (const ip_canvas *)canvas;
    const ip_style *st = cv ? cv->style : (const ip_style *)0;
    void *font = cv ? style_font(cv, st) : (void *)0;
    unsigned size = st ? st->px : 16u, i;
    int w = 0;
    raster_glyph g;
    if (!font) return (float)(n * 8u);
    for (i = 0; i < n; ++i) w += font_get_glyph(font, text[i], size, &g) ? 4 : g.advance + 1;
    return (float)w;
}

__attribute__((noinline)) void ip_render_fill(void *canvas, int x, int y, int w, int h, unsigned rgb) {
    int rect[4] = {x, y, w, h};
    struct command *c = append(DRAW_FILL, rect);
    if (c) c->color = rgb;
    if (render.dry) return;
    fb_fill((const ip_canvas *)canvas, x, y, w, h, rgb);
}

__attribute__((noinline)) void ip_render_text(void *canvas, const unsigned *text, unsigned n, const int *rect) {
    struct command *c = append(DRAW_TEXT, rect);
    if (c) {
        if (n > TEXT_WORDS - render.rec->used) {
            render.overflow = 1;
            --render.rec->count;
        } else {
            c->text = render.rec->used, c->n = n, c->style = render.style;
            memcpy(render.rec->text + c->text, text, n * sizeof(unsigned));
            render.rec->used += n;
        }
    }
    if (render.dry) return;
    fb_text((const ip_canvas *)canvas, text, n, rect, 0, 0);
}

__attribute__((noinline)) void ip_render_image(void *canvas, void *bitmap, const int *src, const int *dst) {
    struct command *c = append(DRAW_IMAGE, dst);
    if (c) {
        c->bitmap = bitmap;
        c->edge = bitmap == render.edge;
        memcpy(c->src, src, 4 * sizeof(int));
    }
    if (render.dry) return;
    fb_image((const ip_canvas *)canvas, bitmap, src, dst);
}

void ip_render_out(void *canvas, int half) {
    unsigned i;
    if (!render.active || !render.old) return;
    for (i = 0; i < render.old->count; ++i) {
        const struct command *c = &render.old->commands[i];
        if (half < 2 && (!c->edge && c->rect[0] >= IP_SPLIT_X) != half) continue;
        if (c->kind == DRAW_FILL) {
            ip_render_fill(canvas, c->rect[0], c->rect[1], c->rect[2], c->rect[3], c->color);
        } else if (c->kind == DRAW_TEXT) {
            ip_render_prepare(c->style, canvas);
            ip_render_text(canvas, render.old->text + c->text, c->n, c->rect);
        } else if (c->edge && render.split) { /* the split's fading shadow: its outer columns only */
            int skip = ip_render_shadow_skip();
            int src[4] = {c->src[0] + skip, c->src[1], c->src[2] - skip, c->src[3]};
            int dst[4] = {c->rect[0], c->rect[1], c->rect[2] - skip, c->rect[3]};
            if (skip < c->src[2]) ip_render_image(canvas, c->bitmap, src, dst);
        } else
            ip_render_image(canvas, c->bitmap, c->src, c->rect);
    }
}

int ip_render_raster(void (*paint)(void *), void *canvas, unsigned *d, int x, int y, int w, int h,
                     unsigned (*ink)(const void *style)) {
    struct picture *rec = render.rec, *cap = render.cap;
    void *style = render.style;
    const ip_canvas *src_cv = (const ip_canvas *)canvas;
    int recording = render.recording, overflow = render.overflow, ok;
    unsigned i;
    if (!cap || !d || !src_cv) return 0;
    cap->count = cap->used = 0;
    render.rec = cap, render.recording = 1, render.overflow = 0, render.dry = 1;
    {
        ip_canvas dry_cv = *src_cv;
        dry_cv.fb = (unsigned *)0;
        paint(&dry_cv);
    }
    ok = !render.overflow;
    render.rec = rec, render.recording = recording, render.overflow = overflow, render.dry = 0;
    if (ok) {
        ip_canvas tmp = *src_cv;
        tmp.fb = d, tmp.fb_w = w, tmp.fb_h = h;
        tmp.ox = -x, tmp.oy = -y;
        tmp.clip[0] = 0, tmp.clip[1] = 0, tmp.clip[2] = w - 1, tmp.clip[3] = h - 1;
        for (i = 0; i < cap->count; ++i) {
            const struct command *c = &cap->commands[i];
            if (c->kind == DRAW_FILL) {
                fb_fill(&tmp, c->rect[0], c->rect[1], c->rect[2], c->rect[3], c->color);
            } else if (c->kind == DRAW_TEXT) {
                tmp.style = (const ip_style *)c->style;
                fb_text(&tmp, cap->text + c->text, c->n, c->rect, ink(c->style), 1);
            } else
                fb_image(&tmp, c->bitmap, c->src, c->rect);
        }
    }
    render.style = style;
    if (style) ((ip_canvas *)canvas)->style = (const ip_style *)style;
    return ok;
}
