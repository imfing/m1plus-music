/* Fast software blend paths for LVGL's 32-bit XRGB8888 framebuffer (compiled at -O2 by tools/lvgl.py).
 *
 * LVGL's generic XRGB8888 image-with-opacity and ARGB8888-to-XRGB8888 blenders load and store individual RGB bytes per
 * pixel (~29 MIPS instructions/px, 4.2M for a full 320x450 frame). Because both source and destination are 4-byte aligned
 * 32-bit pixels (0xAABBGGRR), word loads/stores with 2-channel SWAR (R+B in one word, G via signed delta) cut translucent
 * full-screen blits roughly in half and opaque-interior ARGB8888 cover blits by ~3x, benefiting Now Playing fly-in,
 * Control Center crossfade, Lyrics dimming, and rounded-corner covers. Unhandled cases delegate to LVGL's stock blenders.
 */
#include "lvcore.h"
#include "src/misc/lv_area_private.h"
#include "src/draw/lv_draw_private.h"
#include "src/draw/sw/blend/lv_draw_sw_blend_private.h"
#include "src/draw/sw/blend/lv_draw_sw_blend_to_rgb888.h"

/* Blend one XRGB8888 pixel `s` over `d` with weight `f` in 0..256 (`inv = 256 - f`). */
static inline __attribute__((always_inline)) unsigned mix_px(unsigned s, unsigned d, unsigned f, unsigned inv) {
    unsigned rb = (((s & 0x00ff00ffu) * f + (d & 0x00ff00ffu) * inv) >> 8) & 0x00ff00ffu;
    int dg = (int)((d >> 8) & 255u);
    unsigned g = (unsigned)(dg + ((((int)((s >> 8) & 255u) - dg) * (int)f) >> 8));
    return 0xff000000u | rb | (g << 8);
}

static void fill_opa_black(uint32_t *dp, int32_t w, int32_t h, int32_t dstep, unsigned inv) {
    int32_t y, x;
    if (dstep == w) w *= h, h = 1;
    for (y = 0; y < h; ++y, dp += dstep) {
        for (x = 0; x <= w - 4; x += 4) {
            unsigned d0 = dp[x + 0], d1 = dp[x + 1], d2 = dp[x + 2], d3 = dp[x + 3];
            dp[x + 0] = 0xff000000u | (((d0 & 0x00ff00ffu) * inv >> 8) & 0x00ff00ffu) |
                        (((d0 & 0x0000ff00u) * inv >> 8) & 0x0000ff00u);
            dp[x + 1] = 0xff000000u | (((d1 & 0x00ff00ffu) * inv >> 8) & 0x00ff00ffu) |
                        (((d1 & 0x0000ff00u) * inv >> 8) & 0x0000ff00u);
            dp[x + 2] = 0xff000000u | (((d2 & 0x00ff00ffu) * inv >> 8) & 0x00ff00ffu) |
                        (((d2 & 0x0000ff00u) * inv >> 8) & 0x0000ff00u);
            dp[x + 3] = 0xff000000u | (((d3 & 0x00ff00ffu) * inv >> 8) & 0x00ff00ffu) |
                        (((d3 & 0x0000ff00u) * inv >> 8) & 0x0000ff00u);
        }
        for (; x < w; ++x) {
            unsigned d0 = dp[x];
            dp[x] = 0xff000000u | (((d0 & 0x00ff00ffu) * inv >> 8) & 0x00ff00ffu) |
                    (((d0 & 0x0000ff00u) * inv >> 8) & 0x0000ff00u);
        }
    }
}

static void fill_opa_color(uint32_t *dp, int32_t w, int32_t h, int32_t dstep, unsigned k_rb, unsigned k_g,
                           unsigned inv) {
    int32_t y, x;
    if (dstep == w) w *= h, h = 1;
    for (y = 0; y < h; ++y, dp += dstep) {
        for (x = 0; x <= w - 4; x += 4) {
            unsigned d0 = dp[x + 0], d1 = dp[x + 1], d2 = dp[x + 2], d3 = dp[x + 3];
            dp[x + 0] = 0xff000000u | ((((d0 & 0x00ff00ffu) * inv + k_rb) >> 8) & 0x00ff00ffu) |
                        ((((d0 & 0x0000ff00u) * inv + k_g) >> 8) & 0x0000ff00u);
            dp[x + 1] = 0xff000000u | ((((d1 & 0x00ff00ffu) * inv + k_rb) >> 8) & 0x00ff00ffu) |
                        ((((d1 & 0x0000ff00u) * inv + k_g) >> 8) & 0x0000ff00u);
            dp[x + 2] = 0xff000000u | ((((d2 & 0x00ff00ffu) * inv + k_rb) >> 8) & 0x00ff00ffu) |
                        ((((d2 & 0x0000ff00u) * inv + k_g) >> 8) & 0x0000ff00u);
            dp[x + 3] = 0xff000000u | ((((d3 & 0x00ff00ffu) * inv + k_rb) >> 8) & 0x00ff00ffu) |
                        ((((d3 & 0x0000ff00u) * inv + k_g) >> 8) & 0x0000ff00u);
        }
        for (; x < w; ++x) {
            unsigned d0 = dp[x];
            dp[x] = 0xff000000u | ((((d0 & 0x00ff00ffu) * inv + k_rb) >> 8) & 0x00ff00ffu) |
                    ((((d0 & 0x0000ff00u) * inv + k_g) >> 8) & 0x0000ff00u);
        }
    }
}

/* One row of a colour through a mask: what LVGL draws a rounded rectangle's corner rows with. The mask is one value
 * between the corners (the opacity), so whole words of it are alike. Glyphs (all edges) are faster in LVGL's own loop. */
static void fill_mask_row(uint32_t *dp, const lv_opa_t *mp, int32_t w, unsigned c) {
    unsigned last = 0, k_rb = 0, k_g = 0, inv = 256;
    int32_t x = 0, end;
    while (x < w) {
        if (!((uintptr_t)(mp + x) & 3u) && x <= w - 4) {
            uint32_t m4 = ((const lv_draw_sw_word_t *)(mp + x))->u32;
            if (m4 == (m4 << 8 | m4 >> 24)) {
                unsigned m = m4 & 255u;
                if (m >= LV_OPA_MAX)
                    dp[x + 0] = dp[x + 1] = dp[x + 2] = dp[x + 3] = c;
                else if (m > LV_OPA_MIN) {
                    if (m != last) {
                        unsigned f = m + (m >> 7);
                        last = m, inv = 256u - f, k_rb = (c & 0x00ff00ffu) * f, k_g = (c & 0x0000ff00u) * f;
                    }
                    for (end = x + 4; x < end; ++x) {
                        unsigned d = dp[x];
                        dp[x] = 0xff000000u | ((((d & 0x00ff00ffu) * inv + k_rb) >> 8) & 0x00ff00ffu) |
                                ((((d & 0x0000ff00u) * inv + k_g) >> 8) & 0x0000ff00u);
                    }
                    continue;
                }
                x += 4;
                continue;
            }
        }
        {
            unsigned m = mp[x];
            if (m >= LV_OPA_MAX)
                dp[x] = c;
            else if (m > LV_OPA_MIN) {
                unsigned f = m + (m >> 7);
                dp[x] = mix_px(c, dp[x], f, 256u - f);
            }
        }
        ++x;
    }
}

static void img_xrgb_opa(uint32_t *dp, const uint32_t *sp, int32_t w, int32_t h, int32_t dstep, int32_t sstep,
                         unsigned f) {
    unsigned inv = 256u - f;
    int32_t y, x;
    if (dstep == w && sstep == w) w *= h, h = 1;
    for (y = 0; y < h; ++y, dp += dstep, sp += sstep) {
        for (x = 0; x <= w - 4; x += 4) {
            dp[x + 0] = mix_px(sp[x + 0], dp[x + 0], f, inv);
            dp[x + 1] = mix_px(sp[x + 1], dp[x + 1], f, inv);
            dp[x + 2] = mix_px(sp[x + 2], dp[x + 2], f, inv);
            dp[x + 3] = mix_px(sp[x + 3], dp[x + 3], f, inv);
        }
        for (; x < w; ++x) dp[x] = mix_px(sp[x], dp[x], f, inv);
    }
}

static void img_xrgb_mask(uint32_t *dp, const uint32_t *sp, const lv_opa_t *mp, int32_t w, int32_t h, int32_t dstep,
                          int32_t sstep, int32_t mstep, unsigned f_opa) {
    int32_t y, x;
    for (y = 0; y < h; ++y, dp += dstep, sp += sstep, mp += mstep) {
        x = 0;
        if (f_opa >= 256u) {
            while (x < w && ((uintptr_t)(mp + x) & 3u)) {
                unsigned m = mp[x];
                if (m >= LV_OPA_MAX)
                    dp[x] = sp[x];
                else if (m > LV_OPA_MIN) {
                    unsigned f = m + (m >> 7);
                    dp[x] = mix_px(sp[x], dp[x], f, 256u - f);
                }
                ++x;
            }
            for (; x <= w - 4; x += 4) {
                uint32_t m4 = ((const lv_draw_sw_word_t *)(mp + x))->u32;
                if (m4 == 0u) continue;
                if (m4 == 0xffffffffu) {
                    dp[x + 0] = sp[x + 0];
                    dp[x + 1] = sp[x + 1];
                    dp[x + 2] = sp[x + 2];
                    dp[x + 3] = sp[x + 3];
                    continue;
                }
                for (int k = 0; k < 4; ++k) {
                    unsigned m = mp[x + k];
                    if (m >= LV_OPA_MAX)
                        dp[x + k] = sp[x + k];
                    else if (m > LV_OPA_MIN) {
                        unsigned f = m + (m >> 7);
                        dp[x + k] = mix_px(sp[x + k], dp[x + k], f, 256u - f);
                    }
                }
            }
            for (; x < w; ++x) {
                unsigned m = mp[x];
                if (m >= LV_OPA_MAX)
                    dp[x] = sp[x];
                else if (m > LV_OPA_MIN) {
                    unsigned f = m + (m >> 7);
                    dp[x] = mix_px(sp[x], dp[x], f, 256u - f);
                }
            }
        } else {
            for (; x < w; ++x) {
                unsigned m = mp[x];
                if (m > LV_OPA_MIN) {
                    unsigned f = ((m + (m >> 7)) * f_opa) >> 8;
                    if (f) dp[x] = mix_px(sp[x], dp[x], f, 256u - f);
                }
            }
        }
    }
}

static void img_argb_nomask(uint32_t *dp, const uint32_t *sp, int32_t w, int32_t h, int32_t dstep, int32_t sstep,
                            unsigned f_opa) {
    int32_t y, x;
    if (f_opa >= 256u) {
        for (y = 0; y < h; ++y, dp += dstep, sp += sstep) {
            for (x = 0; x <= w - 4; x += 4) {
                unsigned s0 = sp[x + 0], s1 = sp[x + 1], s2 = sp[x + 2], s3 = sp[x + 3];
                if ((s0 & s1 & s2 & s3) >= 0xfd000000u) {
                    dp[x + 0] = s0;
                    dp[x + 1] = s1;
                    dp[x + 2] = s2;
                    dp[x + 3] = s3;
                    continue;
                }
                if (((s0 | s1 | s2 | s3) >> 24) <= LV_OPA_MIN) continue;
                for (int k = 0; k < 4; ++k) {
                    unsigned s = sp[x + k], a = s >> 24;
                    if (a >= LV_OPA_MAX)
                        dp[x + k] = s;
                    else if (a > LV_OPA_MIN) {
                        unsigned f = a + (a >> 7);
                        dp[x + k] = mix_px(s, dp[x + k], f, 256u - f);
                    }
                }
            }
            for (; x < w; ++x) {
                unsigned s = sp[x], a = s >> 24;
                if (a >= LV_OPA_MAX)
                    dp[x] = s;
                else if (a > LV_OPA_MIN) {
                    unsigned f = a + (a >> 7);
                    dp[x] = mix_px(s, dp[x], f, 256u - f);
                }
            }
        }
    } else {
        unsigned inv_opa = 256u - f_opa;
        for (y = 0; y < h; ++y, dp += dstep, sp += sstep) {
            for (x = 0; x <= w - 4; x += 4) {
                unsigned s0 = sp[x + 0], s1 = sp[x + 1], s2 = sp[x + 2], s3 = sp[x + 3];
                if ((s0 & s1 & s2 & s3) >= 0xfd000000u) {
                    dp[x + 0] = mix_px(s0, dp[x + 0], f_opa, inv_opa);
                    dp[x + 1] = mix_px(s1, dp[x + 1], f_opa, inv_opa);
                    dp[x + 2] = mix_px(s2, dp[x + 2], f_opa, inv_opa);
                    dp[x + 3] = mix_px(s3, dp[x + 3], f_opa, inv_opa);
                    continue;
                }
                if (((s0 | s1 | s2 | s3) >> 24) <= LV_OPA_MIN) continue;
                for (int k = 0; k < 4; ++k) {
                    unsigned s = sp[x + k], a = s >> 24;
                    if (a > LV_OPA_MIN) {
                        unsigned f = ((a + (a >> 7)) * f_opa) >> 8;
                        if (f) dp[x + k] = mix_px(s, dp[x + k], f, 256u - f);
                    }
                }
            }
            for (; x < w; ++x) {
                unsigned s = sp[x], a = s >> 24;
                if (a > LV_OPA_MIN) {
                    unsigned f = ((a + (a >> 7)) * f_opa) >> 8;
                    if (f) dp[x] = mix_px(s, dp[x], f, 256u - f);
                }
            }
        }
    }
}

/* Fast bilinear image scaler (compiled at -O2) for cover morphs and Now Playing fly-in. */
static inline __attribute__((always_inline)) unsigned scale_blend4(unsigned a, unsigned b, unsigned f) {
    unsigned inv = 256u - f;
    unsigned lo = (((a & 0x00ff00ffu) * inv + (b & 0x00ff00ffu) * f) >> 8) & 0x00ff00ffu;
    unsigned hi = ((((a >> 8) & 0x00ff00ffu) * inv + ((b >> 8) & 0x00ff00ffu) * f) >> 8) & 0x00ff00ffu;
    return lo | (hi << 8);
}

static void scale_line(unsigned *to, const unsigned *from, int n, int side, int first, int step) {
    int i = 0, at = first;
    while (i < side && at < 0) to[i++] = from[0], at += step;
    for (; i < side; ++i, at += step) {
        int k = at >> 16;
        if (k >= n - 1) break;
        to[i] = scale_blend4(from[k], from[k + 1], (unsigned)(at >> 8) & 255u);
    }
    for (; i < side; ++i) to[i] = from[n - 1];
}

void lvu_scale_rect(unsigned *to, const unsigned *from, int sw, int sh, int dw, int dh) {
    static unsigned line[2][320];
    int sx = (sw << 16) / dw, fx = sx / 2 - 0x8000;
    int sy = (sh << 16) / dh, at = sy / 2 - 0x8000, have[2] = {-1, -1}, x, y, k;
    for (y = 0; y < dh; ++y, at += sy, to += dw) {
        int clamped = at < 0 ? 0 : at;
        int row = clamped >> 16, next;
        unsigned f, *a, *b;
        if (row >= sh - 1)
            row = sh - 1, next = sh - 1, f = 0;
        else
            next = row + 1, f = (unsigned)(clamped >> 8) & 255u;
        a = line[row & 1], b = line[next & 1];
        for (k = 0; k < 2; ++k) {
            int want = k ? next : row;
            if (have[want & 1] != want)
                scale_line(line[want & 1], from + want * sw, sw, dw, fx, sx), have[want & 1] = want;
        }
        if (f == 0) {
            lv_memcpy(to, a, (size_t)dw * 4u);
        } else {
            for (x = 0; x <= dw - 4; x += 4) {
                to[x + 0] = scale_blend4(a[x + 0], b[x + 0], f);
                to[x + 1] = scale_blend4(a[x + 1], b[x + 1], f);
                to[x + 2] = scale_blend4(a[x + 2], b[x + 2], f);
                to[x + 3] = scale_blend4(a[x + 3], b[x + 3], f);
            }
            for (; x < dw; ++x) to[x] = scale_blend4(a[x], b[x], f);
        }
    }
}

static void fast_blend_xrgb8888(lv_draw_task_t *t, const lv_draw_sw_blend_dsc_t *dsc) {
    lv_area_t blend_area;
    lv_layer_t *layer;
    uint32_t dest_stride;
    const lv_opa_t *mask;

    if (dsc->opa <= LV_OPA_MIN) return;
    if (dsc->mask_buf && dsc->mask_res == LV_DRAW_SW_MASK_RES_TRANSP) return;
    if (!lv_area_intersect(&blend_area, dsc->blend_area, &t->clip_area)) return;

    layer = t->target_layer;
    dest_stride = layer->draw_buf->header.stride;
    mask = (dsc->mask_buf && dsc->mask_res != LV_DRAW_SW_MASK_RES_FULL_COVER) ? dsc->mask_buf : NULL;

    if (dsc->src_buf == NULL) {
        if (mask == NULL && dsc->opa < LV_OPA_MAX) {
            uint32_t *dp = (uint32_t *)lv_draw_layer_go_to_xy(layer, blend_area.x1 - layer->buf_area.x1,
                                                              blend_area.y1 - layer->buf_area.y1);
            int32_t w = lv_area_get_width(&blend_area), h = lv_area_get_height(&blend_area);
            int32_t dstep = (int32_t)(dest_stride >> 2);
            unsigned f = dsc->opa + (dsc->opa >> 7), inv = 256u - f;
            unsigned r = dsc->color.red, g = dsc->color.green, b = dsc->color.blue;
            if (!(r | g | b))
                fill_opa_black(dp, w, h, dstep, inv);
            else
                fill_opa_color(dp, w, h, dstep, ((r << 16) | b) * f, (g << 8) * f, inv);
            return;
        }
        {
            lv_draw_sw_blend_fill_dsc_t fill_dsc;
            fill_dsc.dest_w = lv_area_get_width(&blend_area);
            fill_dsc.dest_h = lv_area_get_height(&blend_area);
            fill_dsc.dest_stride = (int32_t)dest_stride;
            fill_dsc.opa = dsc->opa;
            fill_dsc.color = dsc->color;
            fill_dsc.mask_buf = mask;
            fill_dsc.mask_stride = 0;
            fill_dsc.relative_area = blend_area;
            lv_area_move(&fill_dsc.relative_area, -layer->buf_area.x1, -layer->buf_area.y1);
            fill_dsc.dest_buf =
                lv_draw_layer_go_to_xy(layer, blend_area.x1 - layer->buf_area.x1, blend_area.y1 - layer->buf_area.y1);
            if (fill_dsc.mask_buf) {
                fill_dsc.mask_stride = dsc->mask_stride == 0 ? lv_area_get_width(dsc->mask_area) : dsc->mask_stride;
                fill_dsc.mask_buf +=
                    fill_dsc.mask_stride * (blend_area.y1 - dsc->mask_area->y1) + (blend_area.x1 - dsc->mask_area->x1);
                /* (the height before the clip: a glyph cut to one row must look as it does whole) */
                if (lv_area_get_height(dsc->blend_area) == 1 && dsc->opa >= LV_OPA_MAX) {
                    fill_mask_row(fill_dsc.dest_buf, fill_dsc.mask_buf, fill_dsc.dest_w,
                                  0xff000000u | (unsigned)dsc->color.red << 16 | (unsigned)dsc->color.green << 8 |
                                      dsc->color.blue);
                    return;
                }
            }
            lv_draw_sw_blend_color_to_rgb888(&fill_dsc, 4);
        }
        return;
    }

    if (!lv_area_intersect(&blend_area, &blend_area, dsc->src_area)) return;
    if (dsc->mask_area && !lv_area_intersect(&blend_area, &blend_area, dsc->mask_area)) return;

    if (dsc->blend_mode == LV_BLEND_MODE_NORMAL &&
        (dsc->src_color_format == LV_COLOR_FORMAT_XRGB8888 || dsc->src_color_format == LV_COLOR_FORMAT_ARGB8888) &&
        ((dsc->src_stride & 3u) == 0)) {
        int32_t w = lv_area_get_width(&blend_area), h = lv_area_get_height(&blend_area);
        int32_t dstep = (int32_t)(dest_stride >> 2), sstep = (int32_t)(dsc->src_stride >> 2);
        uint32_t *dp = (uint32_t *)lv_draw_layer_go_to_xy(layer, blend_area.x1 - layer->buf_area.x1,
                                                          blend_area.y1 - layer->buf_area.y1);
        const uint32_t *sp = (const uint32_t *)((const uint8_t *)dsc->src_buf +
                                                dsc->src_stride * (uint32_t)(blend_area.y1 - dsc->src_area->y1) +
                                                (uint32_t)(blend_area.x1 - dsc->src_area->x1) * 4u);
        unsigned f_opa = dsc->opa >= LV_OPA_MAX ? 256u : (unsigned)(dsc->opa + (dsc->opa >> 7));
        if (dsc->src_color_format == LV_COLOR_FORMAT_XRGB8888) {
            if (mask == NULL && f_opa < 256u) {
                img_xrgb_opa(dp, sp, w, h, dstep, sstep, f_opa);
                return;
            }
            if (mask != NULL) {
                int32_t mstep = dsc->mask_stride ? dsc->mask_stride : lv_area_get_width(dsc->mask_area);
                const lv_opa_t *mp =
                    mask + mstep * (blend_area.y1 - dsc->mask_area->y1) + (blend_area.x1 - dsc->mask_area->x1);
                img_xrgb_mask(dp, sp, mp, w, h, dstep, sstep, mstep, f_opa);
                return;
            }
        } else if (mask == NULL) {
            img_argb_nomask(dp, sp, w, h, dstep, sstep, f_opa);
            return;
        }
    }

    {
        lv_draw_sw_blend_image_dsc_t image_dsc;
        const uint8_t *src_buf = dsc->src_buf;
        uint32_t src_px_size = lv_color_format_get_bpp(dsc->src_color_format);
        image_dsc.dest_w = lv_area_get_width(&blend_area);
        image_dsc.dest_h = lv_area_get_height(&blend_area);
        image_dsc.dest_stride = (int32_t)dest_stride;
        image_dsc.opa = dsc->opa;
        image_dsc.blend_mode = dsc->blend_mode;
        image_dsc.src_stride = (int32_t)dsc->src_stride;
        image_dsc.src_color_format = dsc->src_color_format;
        src_buf += image_dsc.src_stride * (blend_area.y1 - dsc->src_area->y1);
        src_buf += ((uint32_t)(blend_area.x1 - dsc->src_area->x1) * src_px_size) >> 3;
        image_dsc.src_buf = src_buf;
        image_dsc.mask_buf = mask;
        image_dsc.mask_stride = 0;
        if (image_dsc.mask_buf) {
            image_dsc.mask_stride = dsc->mask_stride ? dsc->mask_stride : lv_area_get_width(dsc->mask_area);
            image_dsc.mask_buf +=
                image_dsc.mask_stride * (blend_area.y1 - dsc->mask_area->y1) + (blend_area.x1 - dsc->mask_area->x1);
        }
        image_dsc.relative_area = blend_area;
        lv_area_move(&image_dsc.relative_area, -layer->buf_area.x1, -layer->buf_area.y1);
        image_dsc.src_area = *dsc->src_area;
        lv_area_move(&image_dsc.src_area, -layer->buf_area.x1, -layer->buf_area.y1);
        image_dsc.dest_buf =
            lv_draw_layer_go_to_xy(layer, blend_area.x1 - layer->buf_area.x1, blend_area.y1 - layer->buf_area.y1);
        lv_draw_sw_blend_image_to_rgb888(&image_dsc, 4);
    }
}

void lvu_fast_blend_init(void) {
    lv_draw_sw_custom_blend_handler_t h;
    h.dest_cf = LV_COLOR_FORMAT_XRGB8888;
    h.handler = fast_blend_xrgb8888;
    lv_draw_sw_register_blend_handler(&h);
}
