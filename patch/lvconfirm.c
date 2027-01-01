/* Shared Liquid Glass confirmation dialog (payload hook 57 on dialog_confirminfo_dialog_init @ 0x4732fc).
 *
 * Replaces stock's confirminfo_dialog with a concentric Liquid Glass alert matching the LVGL UI (280 px wide, 30 px
 * outer corners concentric with two 40 px pill buttons inset 10 px, left-aligned text, Light / Dark / Tinted palettes,
 * soft drop shadow, smooth fade-in, solid primary / destructive red right pill and translucent secondary left pill).
 * Falls back cleanly to stock_confirminfo_init_trampoline on /mnt/mmc/m1plus-off, unknown kinds, or any allocation
 * failure. Keeps stock widget names (btn_cancel, btn_enter) hidden and insensitive.
 */
#include "offsets.inc"
#include "stock.h"
#include "i18n.h"
#include "home.h"
#include "common.h"
#include "entries.h"
#include "palette.h"
#include "lvpage.h"
#include "lvhost.h"
#include "lvconfirm.h"

#define CF_W 280
#define CF_BTN_PAD 10 /* inset from card left/right/bottom to the pill buttons */
#define CF_BTN_GAP 8 /* gap between the two pill buttons */
#define CF_BTN_H 40
#define CF_BTN_R (CF_BTN_H / 2) /* 20 px full capsule */
#define CF_R (CF_BTN_R + CF_BTN_PAD) /* 30 px outer corner: exact concentric curve with the pill buttons */
#define CF_BTN_W ((CF_W - 2 * CF_BTN_PAD - CF_BTN_GAP) / 2) /* 126 px each */
#define CF_PAD 12 /* shadow margin around card */
#define CF_WIN_W (CF_W + 2 * CF_PAD) /* 304 */
#define CF_SCREEN_H 480
#define CF_TEXT_PAD 18
#define CF_TEXT_W (CF_W - 2 * CF_TEXT_PAD) /* 244 */
#define CF_TOP_PAD 20
#define CF_BTN_TOP_GAP 18
#define CF_BTN_TOP_CHK 14
#define CF_MSG_PX 18
#define CF_MSG_LH 24
#define CF_MSG_VIEW 6
#define CF_MSG_MAX 24
#define CF_SUB_PX 15
#define CF_SUB_LH 20
#define CF_SUB_GAP 8
#define CF_SUB_MAX 3
#define CF_CHK_GAP 10
#define CF_CHK_H 34
#define CF_CHK_BOX 18
#define CF_CHK_PX 15
#define CF_CHK_TEXT_GAP 8
#define CF_BTN_PX 16
#define CF_FADE_MS 130u
#define CF_FADE_TICK 16u
#define CF_CP_MAX 512
#define CF_LINE_CP 96

#define CF_KIND_PLAIN 1
#define CF_KIND_OVERWRITE 6
#define CF_KIND_WARN 7
#define CF_QUIT_CANCEL 4 /* stock btn_cancel / SHOT_QUIT_SHORT */

#define CF_RGB(r, g, b) ((unsigned)(r) | (unsigned)(g) << 8 | (unsigned)(b) << 16)

enum { CF_HIT_NONE = 0, CF_HIT_LEFT, CF_HIT_RIGHT, CF_HIT_CHK, CF_HIT_MSG };

typedef struct {
    int kind, ms;
    char text[MSGINFO_TEXT], text2[MSGINFO_TEXT];
} cf_info_t;

typedef struct {
    short x, y;
    unsigned short w, h, advance;
    unsigned char format, pitch;
    const unsigned char *data;
} cf_glyph_t;

typedef struct {
    unsigned cp[CF_LINE_CP];
    int len, w;
} cf_line_t;

typedef struct {
    void *dlg, *view, *bmp, *font;
    void *btn_cancel, *btn_enter;
    void *scrim, *scrim_win; /* only set when lvconfirm pushed the scrim itself (stock callers) */
    int kind, destructive, has_chk, checked;
    int win_w, win_h, card_h, btn_y, chk_y, msg_y, msg_h, sub_y;
    int scroll_y, scroll_max, drag_y, drag_scroll;
    int down_hit, cur_hit;
    unsigned t0, timer;
    int fading;
    int msg_n, sub_n;
    cf_line_t msg[CF_MSG_MAX];
    cf_line_t sub[CF_SUB_MAX];
    char chk_label[96];
    char left[48], right[48];
} lvcf_t;

static struct {
    int armed, destructive;
    char left[48], right[48];
} cf_next __attribute__((section(".scratch")));

static lvcf_t *cf_top __attribute__((section(".scratch")));

void lvconfirm_labels(const char *left, const char *right, int destructive) {
    unsigned i;
    cf_next.armed = 1;
    cf_next.destructive = destructive != 0;
    cf_next.left[0] = cf_next.right[0] = 0;
    if (left) {
        for (i = 0; left[i] && i < sizeof cf_next.left - 1; ++i) cf_next.left[i] = left[i];
        cf_next.left[i] = 0;
    }
    if (right) {
        for (i = 0; right[i] && i < sizeof cf_next.right - 1; ++i) cf_next.right[i] = right[i];
        cf_next.right[i] = 0;
    }
}

int lvconfirm_ask(const char *text, const char *yes) {
    lvconfirm_labels(TR("Cancel"), yes, 1);
    return pod_confirm(text);
}

static void cf_copy(char *dst, unsigned cap, const char *src) {
    unsigned i = 0;
    if (!cap) return;
    if (src)
        for (; src[i] && i < cap - 1; ++i) dst[i] = src[i];
    dst[i] = 0;
}

/* Straight-alpha Porter-Duff src-over into a BITMAP_RGBA8888 pixel (0xAABBGGRR). */
static unsigned cf_over(unsigned dst, unsigned rgb, unsigned sa) {
    unsigned da = dst >> 24, inv = 255u - sa, da2, oa;
    if (!sa) return dst;
    if (sa >= 255u || !da) return (sa >= 255u ? 255u : sa) << 24 | (rgb & 0xffffffu);
    da2 = (da * inv + 127u) / 255u;
    oa = sa + da2;
    if (!oa) return 0;
    return oa << 24 | (((rgb & 255u) * sa + (dst & 255u) * da2 + oa / 2) / oa) |
           ((((rgb >> 8 & 255u) * sa + (dst >> 8 & 255u) * da2 + oa / 2) / oa) << 8) |
           ((((rgb >> 16 & 255u) * sa + (dst >> 16 & 255u) * da2 + oa / 2) / oa) << 16);
}

static unsigned cf_lerp_rgb(unsigned a, unsigned b, int num, int den) {
    unsigned r, g, bl;
    if (den <= 0 || num <= 0) return a & 0xffffffu;
    if (num >= den) return b & 0xffffffu;
    r = ((a & 255u) * (unsigned)(den - num) + (b & 255u) * (unsigned)num) / (unsigned)den;
    g = ((a >> 8 & 255u) * (unsigned)(den - num) + (b >> 8 & 255u) * (unsigned)num) / (unsigned)den;
    bl = ((a >> 16 & 255u) * (unsigned)(den - num) + (b >> 16 & 255u) * (unsigned)num) / (unsigned)den;
    return r | g << 8 | bl << 16;
}

static unsigned cf_darken(unsigned rgb, int pct) {
    unsigned k = (unsigned)(100 - pct);
    return ((rgb & 255u) * k / 100u) | (((rgb >> 8 & 255u) * k / 100u) << 8) | (((rgb >> 16 & 255u) * k / 100u) << 16);
}

static int cf_glyph_adv(void *font, unsigned px, unsigned ch) {
    cf_glyph_t g;
    if (!font) return (int)(px / 2);
    if ((ch >= 0xFE00u && ch <= 0xFE0Fu) || (ch >= 0x200Bu && ch <= 0x200Fu) || ch == 0x2060u || ch == 0xFEFFu)
        return 0;
    return font_get_glyph(font, ch, px, &g) ? (int)(px / 2) : (int)g.advance;
}

static int cf_utf8_to_cp(const char *s, unsigned *out, int cap) {
    unsigned n = 0;
    int len = 0;
    if (!s || !*s || cap <= 1) return 0;
    while (s[n] && n < 511) ++n;
    tk_utf8_to_utf16_ex(s, n, out, (unsigned)(cap - 1));
    out[cap - 1] = 0;
    while (len < cap - 1 && out[len]) ++len;
    return len;
}

/* Word-wrap UTF-8 text into at most max_lines lines within max_w px. */
static int cf_wrap(void *font, const char *text, unsigned px, int max_w, cf_line_t *lines, int max_lines) {
    unsigned cp[CF_CP_MAX];
    short adv[CF_CP_MAX];
    int n = cf_utf8_to_cp(text, cp, CF_CP_MAX), i, pos = 0, out = 0;
    int ell = cf_glyph_adv(font, px, ELLIPSIS);
    for (i = 0; i < n; ++i) adv[i] = (short)(cp[i] == '\n' ? 0 : cf_glyph_adv(font, px, cp[i]));
    while (pos < n && out < max_lines) {
        int start = pos, w = 0, last_sp = -1, last_sp_w = 0, end, last = (out == max_lines - 1);
        while (start < n && cp[start] == ' ') ++start;
        if (start >= n) break;
        if (cp[start] == '\n') {
            pos = start + 1;
            continue;
        }
        i = start;
        while (i < n && cp[i] != '\n') {
            int cw = adv[i];
            if (w + cw > max_w && i > start) break;
            if (cp[i] == ' ') last_sp = i, last_sp_w = w;
            w += cw;
            ++i;
        }
        if (i < n && cp[i] != '\n') {
            if (last) {
                while (i > start && w + ell > max_w) w -= adv[--i];
                while (i > start && cp[i - 1] == ' ') w -= adv[--i];
                end = i;
                lines[out].len = 0;
                for (i = start; i < end && lines[out].len < CF_LINE_CP - 1; ++i)
                    lines[out].cp[lines[out].len++] = cp[i];
                lines[out].cp[lines[out].len++] = ELLIPSIS;
                lines[out].w = w + ell;
                ++out;
                break;
            }
            if (last_sp > start) {
                end = last_sp;
                w = last_sp_w;
                pos = last_sp + 1;
            } else {
                end = i;
                pos = i;
            }
        } else {
            end = i;
            pos = (i < n && cp[i] == '\n') ? i + 1 : i;
        }
        while (end > start && cp[end - 1] == ' ') w -= adv[--end];
        lines[out].len = 0;
        for (i = start; i < end && lines[out].len < CF_LINE_CP; ++i) lines[out].cp[lines[out].len++] = cp[i];
        lines[out].w = w;
        ++out;
    }
    return out;
}

static void cf_draw_cp_clip(unsigned *px, int bw, int bh, void *font, const unsigned *cp, int len, unsigned size, int x,
                            int y, unsigned rgb, int clip_y0, int clip_y1) {
    short vm[4] = {0, 0, 0, 0};
    cf_glyph_t g;
    int i, r, c, ascent;
    if (!font || len <= 0) return;
    if (clip_y0 < 0) clip_y0 = 0;
    if (clip_y1 > bh) clip_y1 = bh;
    if (clip_y0 >= clip_y1) return;
    font_get_vmetrics(vm, font, size);
    ascent = vm[0] > 0 ? vm[0] : (int)size;
    for (i = 0; i < len; ++i) {
        if ((cp[i] >= 0xFE00u && cp[i] <= 0xFE0Fu) || (cp[i] >= 0x200Bu && cp[i] <= 0x200Fu) || cp[i] == 0x2060u ||
            cp[i] == 0xFEFFu)
            continue;
        if (font_get_glyph(font, cp[i], size, &g)) {
            x += (int)(size / 2);
            continue;
        }
        if (g.data && g.format == GLYPH_FORMAT_ALPHA) {
            int gx = x + g.x, gy = y + g.y + ascent;
            for (r = 0; r < g.h; ++r) {
                int py = gy + r;
                if (py < clip_y0 || py >= clip_y1) continue;
                for (c = 0; c < g.w; ++c) {
                    int pxx = gx + c;
                    unsigned a;
                    if ((unsigned)pxx >= (unsigned)bw) continue;
                    a = g.data[r * g.w + c];
                    if (a) px[py * bw + pxx] = cf_over(px[py * bw + pxx], rgb, a);
                }
            }
        }
        x += (int)g.advance;
    }
}

static void cf_draw_cp(unsigned *px, int bw, int bh, void *font, const unsigned *cp, int len, unsigned size, int x,
                       int y, unsigned rgb) {
    cf_draw_cp_clip(px, bw, bh, font, cp, len, size, x, y, rgb, 0, bh);
}

static int cf_measure_str(void *font, const char *s, unsigned size, unsigned *cp, int cap, int max_w, int *len_out) {
    int n = cf_utf8_to_cp(s, cp, cap), i, w = 0;
    for (i = 0; i < n; ++i) w += cf_glyph_adv(font, size, cp[i]);
    if (max_w > 0 && w > max_w) {
        int ell = cf_glyph_adv(font, size, ELLIPSIS);
        for (w = 0, i = 0; i < n; ++i) {
            int cw = cf_glyph_adv(font, size, cp[i]);
            if (w + cw + ell > max_w) break;
            w += cw;
        }
        cp[i] = ELLIPSIS;
        n = i + 1;
        w += ell;
    }
    *len_out = n;
    return w;
}

/* Signed distance in 1/4 px from rounded rectangle [x0, x0+w) x [y0, y0+h) with corner radius r.
 * Negative inside, 0 on boundary, positive outside. */
static int cf_rrect_sdf4(int x, int y, int x0, int y0, int w, int h, int r) {
    int lx = x - x0, ly = y - y0;
    int cx = 0, cy = 0;
    if (lx < r)
        cx = 4 * (r - lx) - 2;
    else if (lx >= w - r)
        cx = 4 * (lx - (w - r)) + 2;
    if (ly < r)
        cy = 4 * (r - ly) - 2;
    else if (ly >= h - r)
        cy = 4 * (ly - (h - r)) + 2;
    if (cx > 0 && cy > 0) return (int)m1_isqrt((unsigned)(cx * cx + cy * cy)) - 4 * r;
    {
        int d_left = -(4 * lx + 2), d_right = 4 * (lx - w) + 2;
        int d_top = -(4 * ly + 2), d_bot = 4 * (ly - h) + 2;
        int dx = d_left > d_right ? d_left : d_right;
        int dy = d_top > d_bot ? d_top : d_bot;
        return dx > dy ? dx : dy;
    }
}

static unsigned cf_accent_rgb(int light) {
    static const unsigned light_acc[PAL_ACCENTS] = {0,
                                                    CF_RGB(0xFA, 0x23, 0x3B),
                                                    CF_RGB(0xE8, 0x85, 0x00),
                                                    CF_RGB(0x28, 0xA7, 0x45),
                                                    CF_RGB(0x00, 0x99, 0xB8),
                                                    CF_RGB(0xAF, 0x52, 0xDE),
                                                    CF_RGB(0xA3, 0x82, 0x40)};
    int id = pal_accent();
    if (light) return id > 0 && id < PAL_ACCENTS ? light_acc[id] : CF_RGB(17, 17, 17);
    return id > 0 ? (pal_fill() & 0xffffffu) : CF_RGB(0xEE, 0xEE, 0xEC);
}

static unsigned cf_on_rgb(unsigned rgb) {
    unsigned lum = ((rgb & 255u) * 299u + (rgb >> 8 & 255u) * 587u + (rgb >> 16 & 255u) * 114u) / 1000u;
    return lum >= 140u ? CF_RGB(20, 20, 20) : CF_RGB(255, 255, 255);
}

static void cf_draw_pill(unsigned *px, int bw, int bh, int x0, int y0, int w, int h, int r, unsigned rgb, unsigned a,
                         unsigned rim_rgb, unsigned rim_a) {
    int x, y;
    for (y = y0; y < y0 + h; ++y) {
        if ((unsigned)y >= (unsigned)bh) continue;
        for (x = x0; x < x0 + w; ++x) {
            int sd;
            if ((unsigned)x >= (unsigned)bw) continue;
            sd = cf_rrect_sdf4(x, y, x0, y0, w, h, r);
            if (sd >= 2) continue;
            {
                unsigned cov = sd <= -2 ? 255u : (unsigned)(128 - 64 * sd);
                px[y * bw + x] = cf_over(px[y * bw + x], rgb, cov * a / 255u);
                if (rim_a && sd > -6) {
                    unsigned rcov =
                        sd > -2 ? (unsigned)(128 - 64 * sd) : (sd < -4 ? (unsigned)(128 + 64 * (sd + 4)) : 255u);
                    px[y * bw + x] = cf_over(px[y * bw + x], rim_rgb, rcov * rim_a / 255u);
                }
            }
        }
    }
}

/* Distance squared (in quarter-pixel units) from point (px, py) to segment (ax, ay)-(bx, by). */
static int cf_seg_dist2(int px, int py, int ax, int ay, int bx, int by) {
    int vx = bx - ax, vy = by - ay, wx = px - ax, wy = py - ay;
    int c1 = vx * wx + vy * wy, c2 = vx * vx + vy * vy, dx, dy;
    if (c1 <= 0) return wx * wx + wy * wy;
    if (c1 >= c2) {
        dx = px - bx, dy = py - by;
        return dx * dx + dy * dy;
    }
    dx = px - (ax + vx * c1 / c2);
    dy = py - (ay + vy * c1 / c2);
    return dx * dx + dy * dy;
}

static void cf_draw_checkbox(unsigned *px, int bw, int bh, int bx, int by, int checked, int light) {
    int x, y;
    unsigned fill = cf_accent_rgb(light);
    unsigned rim = light ? CF_RGB(0, 0, 0) : CF_RGB(255, 255, 255);
    unsigned rim_a = light ? 96u : 115u;
    unsigned tick_rgb = cf_on_rgb(fill);
    for (y = by; y < by + CF_CHK_BOX; ++y) {
        if ((unsigned)y >= (unsigned)bh) continue;
        for (x = bx; x < bx + CF_CHK_BOX; ++x) {
            int sd;
            if ((unsigned)x >= (unsigned)bw) continue;
            sd = cf_rrect_sdf4(x, y, bx, by, CF_CHK_BOX, CF_CHK_BOX, 5);
            if (sd >= 2) continue;
            if (checked) {
                unsigned cov = sd <= -2 ? 255u : (unsigned)(128 - 64 * sd);
                px[y * bw + x] = cf_over(px[y * bw + x], fill, cov);
                if (sd <= -2) {
                    int sx = (x - bx) * 4 + 2, sy = (y - by) * 4 + 2;
                    int d1 = cf_seg_dist2(sx, sy, 16, 38, 29, 51);
                    int d2 = cf_seg_dist2(sx, sy, 29, 51, 56, 22);
                    int d = (int)m1_isqrt((unsigned)(d1 < d2 ? d1 : d2));
                    if (d < 8) {
                        unsigned ta = d <= 4 ? 255u : (unsigned)((8 - d) * 63);
                        px[y * bw + x] = cf_over(px[y * bw + x], tick_rgb, ta);
                    }
                }
            } else if (sd > -8) {
                unsigned cov;
                if (sd > -2)
                    cov = (unsigned)(128 - 64 * sd);
                else if (sd < -6)
                    cov = (unsigned)(128 + 64 * (sd + 6));
                else
                    cov = 255u;
                px[y * bw + x] = cf_over(px[y * bw + x], rim, cov * rim_a / 255u);
            }
        }
    }
}

static void cf_render(lvcf_t *st) {
    unsigned *px;
    int x, y, i, light = pal_light();
    unsigned top_rgb, bot_rgb, rim_rgb;
    unsigned card_a, rim_a, shad_peak;
    unsigned msg_rgb, sub_rgb, chk_rgb;
    unsigned lpill_rgb, lpill_a, lrim_a, ltxt_rgb;
    unsigned rpill_rgb, rtxt_rgb;
    int bw = st->win_w, bh = st->win_h, ch = st->card_h;
    int lx0 = CF_PAD + CF_BTN_PAD, rx0 = lx0 + CF_BTN_W + CF_BTN_GAP;
    unsigned cp[CF_LINE_CP];
    int clen, cw;

    if (!st->bmp) return;
    px = (unsigned *)bitmap_lock_buffer_for_write(st->bmp);
    if (!px) return;

    if (light) {
        top_rgb = CF_RGB(255, 255, 255);
        bot_rgb = CF_RGB(246, 246, 250);
        card_a = 246u;
        rim_rgb = CF_RGB(0, 0, 0), rim_a = 22u;
        shad_peak = 40u;
        msg_rgb = CF_RGB(17, 17, 17);
        sub_rgb = CF_RGB(224, 40, 40);
        chk_rgb = CF_RGB(66, 66, 70);
        lpill_rgb = CF_RGB(0, 0, 0);
        lpill_a = st->cur_hit == CF_HIT_LEFT ? 38u : 18u;
        lrim_a = 12u;
        ltxt_rgb = CF_RGB(17, 17, 17);
        rpill_rgb = st->destructive ? CF_RGB(0xFF, 0x3B, 0x30) : cf_accent_rgb(1);
        if (st->cur_hit == CF_HIT_RIGHT)
            rpill_rgb = st->destructive || pal_accent() > 0 ? cf_darken(rpill_rgb, 15) : CF_RGB(52, 52, 56);
        rtxt_rgb = st->destructive ? CF_RGB(255, 255, 255) : cf_on_rgb(rpill_rgb);
    } else {
        top_rgb = pal_map(0xff000000u | CF_RGB(50, 50, 54)) & 0xffffffu;
        bot_rgb = pal_map(0xff000000u | CF_RGB(32, 32, 36)) & 0xffffffu;
        card_a = 238u;
        rim_rgb = CF_RGB(255, 255, 255), rim_a = 54u;
        shad_peak = 96u;
        msg_rgb = CF_RGB(255, 255, 255);
        sub_rgb = CF_RGB(255, 90, 82);
        chk_rgb = CF_RGB(200, 200, 204);
        lpill_rgb = CF_RGB(255, 255, 255);
        lpill_a = st->cur_hit == CF_HIT_LEFT ? 62u : 36u;
        lrim_a = 24u;
        ltxt_rgb = CF_RGB(255, 255, 255);
        rpill_rgb = st->destructive ? CF_RGB(0xFF, 0x45, 0x3A) : cf_accent_rgb(0);
        if (st->cur_hit == CF_HIT_RIGHT) rpill_rgb = cf_darken(rpill_rgb, 15);
        rtxt_rgb = st->destructive ? CF_RGB(255, 255, 255) : cf_on_rgb(rpill_rgb);
    }

    /* 1. Soft drop shadow, frosted Liquid Glass gradient card, and 1 px specular rim. */
    for (y = 0; y < bh; ++y) {
        unsigned row_rgb = cf_lerp_rgb(top_rgb, bot_rgb, y - CF_PAD, ch);
        for (x = 0; x < bw; ++x) {
            int sd = cf_rrect_sdf4(x, y, CF_PAD, CF_PAD, CF_W, ch, CF_R);
            unsigned dst = 0;
            if (sd > -2) {
                int ssd = cf_rrect_sdf4(x, y - 4, CF_PAD, CF_PAD, CF_W, ch, CF_R);
                if (ssd < 40) {
                    int t = ssd < 0 ? 40 : 40 - ssd;
                    unsigned sa = (unsigned)(t * t) * shad_peak / 1600u;
                    if (sa) dst = sa << 24;
                }
            }
            if (sd < 2) {
                unsigned cov = sd <= -2 ? 255u : (unsigned)(128 - 64 * sd);
                dst = cf_over(dst, row_rgb, cov * card_a / 255u);
                if (st->has_chk && st->cur_hit == CF_HIT_CHK && y >= st->chk_y && y < st->chk_y + CF_CHK_H)
                    dst = cf_over(dst, lpill_rgb, cov * (light ? 14u : 20u) / 255u);
                if (sd > -6) {
                    unsigned rcov =
                        sd > -2 ? (unsigned)(128 - 64 * sd) : (sd < -4 ? (unsigned)(128 + 64 * (sd + 4)) : 255u);
                    dst = cf_over(dst, rim_rgb, rcov * rim_a / 255u);
                }
            }
            px[y * bw + x] = dst;
        }
    }

    /* 2. Left-aligned message text (clipped and scrollable when > CF_MSG_VIEW lines). */
    for (i = 0; i < st->msg_n; ++i) {
        int ly = st->msg_y + i * CF_MSG_LH - st->scroll_y;
        if (ly + CF_MSG_LH <= st->msg_y || ly >= st->msg_y + st->msg_h) continue;
        cf_draw_cp_clip(px, bw, bh, st->font, st->msg[i].cp, st->msg[i].len, CF_MSG_PX, CF_PAD + CF_TEXT_PAD, ly,
                        msg_rgb, st->msg_y, st->msg_y + st->msg_h);
    }
    if (st->scroll_max > 0) {
        int content_h = st->msg_n * CF_MSG_LH;
        int th = st->msg_h * st->msg_h / content_h;
        int ty;
        if (th < 24) th = 24;
        if (th > st->msg_h) th = st->msg_h;
        ty = st->msg_y + (st->msg_h - th) * st->scroll_y / st->scroll_max;
        cf_draw_pill(px, bw, bh, CF_PAD + CF_W - 8, ty, 3, th, 1, msg_rgb, light ? 72u : 96u, 0, 0);
    }

    /* 3. Optional secondary red warning (kind == 7), left-aligned. */
    for (i = 0; i < st->sub_n; ++i)
        cf_draw_cp(px, bw, bh, st->font, st->sub[i].cp, st->sub[i].len, CF_SUB_PX, CF_PAD + CF_TEXT_PAD,
                   st->sub_y + i * CF_SUB_LH, sub_rgb);

    /* 4. Optional checkbox row (kind == 3 delete source file, kind == 6 allow overwrite), left-aligned. */
    if (st->has_chk) {
        int max_lbl = CF_TEXT_W - CF_CHK_BOX - CF_CHK_TEXT_GAP;
        int bx = CF_PAD + CF_TEXT_PAD;
        int by = st->chk_y + (CF_CHK_H - CF_CHK_BOX) / 2;
        int ty = st->chk_y + (CF_CHK_H - CF_CHK_PX) / 2 - 1;
        cf_measure_str(st->font, st->chk_label, CF_CHK_PX, cp, CF_LINE_CP, max_lbl, &clen);
        cf_draw_checkbox(px, bw, bh, bx, by, st->checked, light);
        cf_draw_cp(px, bw, bh, st->font, cp, clen, CF_CHK_PX, bx + CF_CHK_BOX + CF_CHK_TEXT_GAP, ty, chk_rgb);
    }

    /* 5. Two concentric floating pill buttons (Secondary left, Primary right). */
    cf_draw_pill(px, bw, bh, lx0, st->btn_y, CF_BTN_W, CF_BTN_H, CF_BTN_R, lpill_rgb, lpill_a, rim_rgb, lrim_a);
    cf_draw_pill(px, bw, bh, rx0, st->btn_y, CF_BTN_W, CF_BTN_H, CF_BTN_R, rpill_rgb, 255u, 0, 0);
    {
        int max_btn = CF_BTN_W - 16;
        int ty = st->btn_y + (CF_BTN_H - CF_BTN_PX) / 2 - 1;
        cw = cf_measure_str(st->font, st->left, CF_BTN_PX, cp, CF_LINE_CP, max_btn, &clen);
        cf_draw_cp(px, bw, bh, st->font, cp, clen, CF_BTN_PX, lx0 + (CF_BTN_W - cw) / 2, ty, ltxt_rgb);
        cw = cf_measure_str(st->font, st->right, CF_BTN_PX, cp, CF_LINE_CP, max_btn, &clen);
        cf_draw_cp(px, bw, bh, st->font, cp, clen, CF_BTN_PX, rx0 + (CF_BTN_W - cw) / 2, ty, rtxt_rgb);
    }

    bitmap_unlock_buffer(st->bmp);
}

static int cf_hit(const lvcf_t *st, int x, int y) {
    int lx0 = CF_PAD + CF_BTN_PAD, rx0 = lx0 + CF_BTN_W + CF_BTN_GAP;
    if (x < CF_PAD || x >= CF_PAD + CF_W || y < CF_PAD || y >= CF_PAD + st->card_h) return CF_HIT_NONE;
    if (y >= st->btn_y - 4 && y < st->btn_y + CF_BTN_H + 6) {
        if (x >= lx0 - 4 && x < lx0 + CF_BTN_W + CF_BTN_GAP / 2) return CF_HIT_LEFT;
        if (x >= rx0 - CF_BTN_GAP / 2 && x < rx0 + CF_BTN_W + 4) return CF_HIT_RIGHT;
    }
    if (st->has_chk && y >= st->chk_y - 2 && y < st->chk_y + CF_CHK_H + 2) return CF_HIT_CHK;
    if (st->scroll_max > 0 && y >= st->msg_y - 4 && y < st->msg_y + st->msg_h + 4) return CF_HIT_MSG;
    return CF_HIT_NONE;
}

static void cf_sync_labels(lvcf_t *st) {
    char b0[48], b1[48];
    int changed = 0;
    if (st->btn_cancel && m1_text_utf8(st->btn_cancel, b0, sizeof b0) > 0 && strcmp(b0, st->left)) {
        cf_copy(st->left, sizeof st->left, b0);
        changed = 1;
    }
    if (st->btn_enter && m1_text_utf8(st->btn_enter, b1, sizeof b1) > 0 && strcmp(b1, st->right)) {
        cf_copy(st->right, sizeof st->right, b1);
        changed = 1;
    }
    if (changed) {
        cf_render(st);
        widget_invalidate_force(st->view, (void *)0);
    }
}

static int cf_tick(const void *timer) {
    lvcf_t *st = cf_top;
    unsigned dt;
    int opa;
    (void)timer;
    if (!st || !st->view) return RET_OK;
    cf_sync_labels(st);
    dt = time_now_ms() - st->t0;
    if (dt >= CF_FADE_MS) {
        widget_set_opacity(st->view, 255);
        st->fading = 0;
        st->timer = 0;
        return RET_OK;
    }
    {
        unsigned rem = CF_FADE_MS - dt;
        opa = 255 - (int)(255u * rem * rem / (CF_FADE_MS * CF_FADE_MS));
        if (opa < 1) opa = 1;
    }
    widget_set_opacity(st->view, opa);
    return RET_REPEAT;
}

static void cf_snap_visible(lvcf_t *st) {
    if (!st->fading) return;
    st->fading = 0;
    m1_timer_stop(&st->timer);
    widget_set_opacity(st->view, 255);
}

static int cf_on_paint(void *ctx, void *e) {
    lvcf_t *st = ctx;
    void *canvas = *(void **)((char *)e + EVENT_PAINT_CANVAS);
    int r[4];
    if (!st || !st->bmp || !canvas) return RET_OK;
    r[0] = 0, r[1] = 0, r[2] = st->win_w, r[3] = st->win_h;
    canvas_draw_image(canvas, st->bmp, r, r);
    return RET_OK;
}

static int cf_on_down(void *ctx, void *e) {
    lvcf_t *st = ctx;
    int pt[2] = {I(e, PE_X), I(e, PE_Y)};
    int h;
    if (!st || !st->view) return RET_OK;
    cf_snap_visible(st);
    cf_sync_labels(st);
    widget_to_local(st->view, pt);
    h = cf_hit(st, pt[0], pt[1]);
    st->down_hit = st->cur_hit = h;
    if (h == CF_HIT_MSG) {
        st->drag_y = pt[1];
        st->drag_scroll = st->scroll_y;
        widget_grab(st->dlg, st->view);
    } else if (h != CF_HIT_NONE) {
        widget_grab(st->dlg, st->view);
        cf_render(st);
        widget_invalidate_force(st->view, (void *)0);
    }
    return RET_STOP;
}

static int cf_on_move(void *ctx, void *e) {
    lvcf_t *st = ctx;
    int pt[2] = {I(e, PE_X), I(e, PE_Y)};
    int h;
    if (!st || !st->down_hit) return RET_OK;
    widget_to_local(st->view, pt);
    if (st->down_hit == CF_HIT_MSG) {
        int ny = st->drag_scroll - (pt[1] - st->drag_y);
        if (ny < 0) ny = 0;
        if (ny > st->scroll_max) ny = st->scroll_max;
        if (ny != st->scroll_y) {
            st->scroll_y = ny;
            cf_render(st);
            widget_invalidate_force(st->view, (void *)0);
        }
        return RET_STOP;
    }
    h = cf_hit(st, pt[0], pt[1]) == st->down_hit ? st->down_hit : CF_HIT_NONE;
    if (h != st->cur_hit) {
        st->cur_hit = h;
        cf_render(st);
        widget_invalidate_force(st->view, (void *)0);
    }
    return RET_STOP;
}

static int cf_on_up(void *ctx, void *e) {
    lvcf_t *st = ctx;
    int pt[2], act = CF_HIT_NONE;
    if (!st) return RET_OK;
    if (!st->down_hit) return RET_STOP;
    if (st->down_hit == CF_HIT_MSG) {
        widget_ungrab(st->dlg, st->view);
        st->down_hit = st->cur_hit = CF_HIT_NONE;
        return RET_STOP;
    }
    widget_ungrab(st->dlg, st->view);
    if (e && st->view) {
        pt[0] = I(e, PE_X), pt[1] = I(e, PE_Y);
        widget_to_local(st->view, pt);
        if (cf_hit(st, pt[0], pt[1]) == st->down_hit) act = st->down_hit;
    }
    st->down_hit = st->cur_hit = CF_HIT_NONE;
    if (act == CF_HIT_CHK) {
        st->checked = !st->checked;
        cf_render(st);
        widget_invalidate_force(st->view, (void *)0);
        return RET_STOP;
    }
    cf_render(st);
    widget_invalidate_force(st->view, (void *)0);
    if (act == CF_HIT_LEFT)
        dialog_quit(st->dlg, CF_QUIT_CANCEL);
    else if (act == CF_HIT_RIGHT)
        dialog_quit(st->dlg, (st->has_chk && st->checked) ? CONFIRM_DELETE_FILE : CONFIRM_YES);
    return RET_STOP;
}

static int cf_on_abort(void *ctx, void *e) {
    lvcf_t *st = ctx;
    (void)e;
    if (!st || !st->down_hit) return RET_OK;
    if (st->down_hit == CF_HIT_MSG) {
        widget_ungrab(st->dlg, st->view);
        st->down_hit = st->cur_hit = CF_HIT_NONE;
        return RET_STOP;
    }
    widget_ungrab(st->dlg, st->view);
    st->down_hit = st->cur_hit = CF_HIT_NONE;
    cf_render(st);
    widget_invalidate_force(st->view, (void *)0);
    return RET_STOP;
}

static int cf_on_destroy(void *ctx, void *e) {
    lvcf_t *st = ctx;
    (void)e;
    if (!st) return RET_OK;
    m1_timer_stop(&st->timer);
    if (cf_top == st) cf_top = (lvcf_t *)0;
    if (st->bmp) {
        bitmap_destroy(st->bmp);
        st->bmp = (void *)0;
    }
    if (st->scrim) {
        pod_scrim_pop(st->scrim_win, st->scrim);
        st->scrim = (void *)0;
        lvh_after_modal();
    }
    free(st);
    return RET_OK;
}

static void cf_clear_bg(void *dlg) {
    static const char *const st[] = {"style:normal:bg_image", "style:disable:bg_image", "style:focused:bg_image"};
    int i;
    widget_set_prop_str(dlg, "highlight", "");
    for (i = 0; i < 3; ++i) widget_set_prop_str(dlg, st[i], "");
}

int lvconfirm_init(void *dlg, void *raw) {
    const cf_info_t *info = raw;
    lvcf_t *st;
    void *fm;
    int kind, y;
    char lay[64];
    int armed = cf_next.armed, dest = cf_next.destructive;
    char next_l[48], next_r[48];

    cf_copy(next_l, sizeof next_l, armed ? cf_next.left : (const char *)0);
    cf_copy(next_r, sizeof next_r, armed ? cf_next.right : (const char *)0);
    cf_next.armed = cf_next.destructive = 0;
    cf_next.left[0] = cf_next.right[0] = 0;

    if (!dlg || !info || home_off()) return stock_confirminfo_init_trampoline(dlg, raw);
    kind = info->kind;
    if (kind != CF_KIND_PLAIN && kind != CONFIRM_KIND_DELETE && kind != CONFIRM_KIND_WRAP &&
        kind != CF_KIND_OVERWRITE && kind != CF_KIND_WARN)
        return stock_confirminfo_init_trampoline(dlg, raw);

    st = calloc(1, sizeof *st);
    if (!st) return stock_confirminfo_init_trampoline(dlg, raw);

    fm = font_manager();
    st->font = fm ? font_manager_get_font(fm, "default", 0) : (void *)0;
    if (!st->font) {
        free(st);
        return stock_confirminfo_init_trampoline(dlg, raw);
    }
    st->dlg = dlg;
    st->kind = kind;
    st->has_chk = (kind == CONFIRM_KIND_DELETE || kind == CF_KIND_OVERWRITE);
    st->destructive = dest || kind == CONFIRM_KIND_DELETE || kind == CF_KIND_WARN;
    if (st->has_chk)
        cf_copy(st->chk_label, sizeof st->chk_label,
                TR(kind == CONFIRM_KIND_DELETE ? "msg_deletesource" : "msg_allowrepeatwrite"));

    cf_copy(st->left, sizeof st->left, next_l[0] ? next_l : TR("msg_no"));
    cf_copy(st->right, sizeof st->right, next_r[0] ? next_r : TR("msg_yes"));

    /* Measure and stack body -> pill button bar */
    st->msg_n = cf_wrap(st->font, info->text, CF_MSG_PX, CF_TEXT_W, st->msg, CF_MSG_MAX);
    if (kind == CF_KIND_WARN && info->text2[0])
        st->sub_n = cf_wrap(st->font, info->text2, CF_SUB_PX, CF_TEXT_W, st->sub, CF_SUB_MAX);

    y = CF_PAD + CF_TOP_PAD;
    st->msg_y = y;
    {
        int vis = st->msg_n > CF_MSG_VIEW ? CF_MSG_VIEW : (st->msg_n > 0 ? st->msg_n : 1);
        st->msg_h = vis * CF_MSG_LH;
        st->scroll_max = st->msg_n > CF_MSG_VIEW ? (st->msg_n - CF_MSG_VIEW) * CF_MSG_LH : 0;
    }
    y += st->msg_h;
    if (st->sub_n > 0) {
        y += CF_SUB_GAP;
        st->sub_y = y;
        y += st->sub_n * CF_SUB_LH;
    }
    if (st->has_chk) {
        y += CF_CHK_GAP;
        st->chk_y = y;
        y += CF_CHK_H + CF_BTN_TOP_CHK;
    } else {
        y += CF_BTN_TOP_GAP;
    }
    st->btn_y = y;
    st->card_h = (st->btn_y - CF_PAD) + CF_BTN_H + CF_BTN_PAD;
    st->win_w = CF_WIN_W;
    st->win_h = st->card_h + 2 * CF_PAD;

    st->bmp = bitmap_create_ex((unsigned)st->win_w, (unsigned)st->win_h, (unsigned)(st->win_w * 4), BITMAP_RGBA8888);
    if (!st->bmp) {
        free(st);
        return stock_confirminfo_init_trampoline(dlg, raw);
    }

    st->view = view_create(dlg, 0, 0, st->win_w, st->win_h);
    if (!st->view) {
        bitmap_destroy(st->bmp);
        free(st);
        return stock_confirminfo_init_trampoline(dlg, raw);
    }

    if (!widget_on(st->view, EVT_AFTER_PAINT, cf_on_paint, st) ||
        !widget_on(st->view, EVT_POINTER_DOWN, cf_on_down, st) ||
        !widget_on(st->view, EVT_POINTER_MOVE, cf_on_move, st) || !widget_on(st->view, EVT_POINTER_UP, cf_on_up, st) ||
        !widget_on(st->view, EVT_POINTER_ABORT, cf_on_abort, st) || !widget_on(dlg, EVT_DESTROY, cf_on_destroy, st)) {
        widget_destroy(st->view);
        bitmap_destroy(st->bmp);
        free(st);
        return stock_confirminfo_init_trampoline(dlg, raw);
    }

    /* Hide and disable stock buttons (keeping widget names); record initial labels to detect external relabel timers. */
    st->btn_cancel = widget_lookup(dlg, "btn_cancel", 1);
    st->btn_enter = widget_lookup(dlg, "btn_enter", 1);
    if (st->btn_cancel) {
        widget_set_text_utf8(st->btn_cancel, st->left);
        m1_show(st->btn_cancel, 0);
    }
    if (st->btn_enter) {
        widget_set_text_utf8(st->btn_enter, st->right);
        m1_show(st->btn_enter, 0);
    }

    cf_clear_bg(dlg);
    snprintf(lay, sizeof lay, "default(x=c,y=m,w=%d,h=%d)", st->win_w, st->win_h);
    widget_set_prop_str(dlg, "self_layout", lay);
    widget_move(dlg, (SCREEN_W - st->win_w) / 2, (CF_SCREEN_H - st->win_h) / 2);
    widget_resize(dlg, st->win_w, st->win_h);

    /* If opened by stock code without pod_confirm_dialog, push the standard dim scrim + status bar dim. */
    if (!pod_scrim_active()) st->scrim = pod_scrim_push(&st->scrim_win);

    cf_render(st);

    cf_top = st;
    st->t0 = time_now_ms();
    st->fading = 1;
    widget_set_opacity(st->view, 0);
    st->timer = timer_add(cf_tick, (void *)0, CF_FADE_TICK);
    if (!st->timer) {
        st->fading = 0;
        widget_set_opacity(st->view, 255);
    }
    return RET_OK;
}
