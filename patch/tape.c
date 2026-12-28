/* M1+ Music Tape: a landscape, fullscreen cassette Now Playing page.
 *
 * Copyright (c) 2026 Xin. MIT licence (see LICENSE).
 *
 * docs/modules/tape.md has the design. The page is ui/m1plus_tape.bin (tools/pod_ui.py build_tape_page): a fullscreen window (320 x 480, the stock status bar is not drawn) holding
 * one view tape_view (the whole window: the touch target, painted by this file in its own EVT_AFTER_PAINT) and a hidden label that only carries the font. Like the Pod
 * (patch/ipod.c) it has no hook, no widget per thing drawn, one page-scoped timer set in place with timer_modify, and nothing at boot.
 *
 *   picture   LANDSCAPE, 480 x 320, on the portrait panel: the picture is turned 90 degrees clockwise into a 320 x 480 RGBA frame this file owns, so landscape (x, y) is the frame's
 *             row x, column 319 - y (tp_pix), the map Cover Flow's landscape captions use (patch/coverflow.c). The frame starts as tape_shell with the grain and the knurl laid on (tp_finish; the cassette, no text), and only what
 *             changes is drawn into it: the tape packs and hub sprites (the timer), the printed marks (the timer) and the text (the paint, which has the canvas and so the font). The
 *             paint blits the frame 1:1; the timer invalidates only the rectangle that changed.
 *   text      the device font's glyph alpha (font_get_glyph) blended into the frame through the same map: AWTK's text drawing does not rotate, this does not need it (Cover Flow's
 *             landscape captions are the precedent, on the device). Each field restores its rectangle from the shell and clips the glyphs to it.
 *   reels     tape_top (the holes' rings, the window's scale and bevel) over a tape pack drawn per pixel (a distance table, integer) over the shell; tape_hubs: 12 frames. A pack
 *             is redrawn when its radius changes (position / length: the area of tape is conserved), a hub only when its frame (5 degrees) changes.
 *   cover     with the Cover theme the shell is clear plastic in the playing track's cover colour and the cover is printed on the label: blurred under the text, sharp behind the
 *             reels, whole as a small stamp (tp_wash; docs/modules/tape.md "The cover"); no cover: the theme's paper and shell
 *   touch     mapped back to landscape: a tap on the top left screw (50 x 50 px, drawn darker and turned while it is held) closes the page, a tap anywhere else plays / pauses, a
 *             swipe left or right changes the track (tp_slide), one down closes the page. No grab: the window manager's own touch hook (the pull-down, the swipe Home) sees every drag as on any other page.
 */
#include "offsets.inc"
#include "stock.h"
#include "i18n.h"
#include "home.h"
#include "common.h"
#include "covercache.h"
#include "entries.h"
#include "scrobble.h"
#include "lvhost.h"
#include "fnv.h"
#include "minibar.h"
#include "palette.h"

#define FRAME_W 320 /* the frame is TP_H wide (columns) and TP_W tall (rows) */

enum { F_TITLE, F_ARTIST, F_ALBUM, F_TIMES, F_BIG, F_MODEL, F_STATUS, F_SPEC, F_BADGE, F_N };
enum {
    C_INK,
    C_SUB,
    C_BAND,
    C_PRINT,
    C_BADGE
}; /* a field's colour: the theme's title / artist ink, album / times / status ink, the band's ink (the big A), the print (the model name, the bias line), the sticker's ink (one for every theme) */

/* The themes, in the order of the saved value (tools/tape_art.py THEME_NAMES, THEMES; test/pod/tape.py draws every one from the python table and compares): the picture names
 * (tape_shell_<name>, tape_hubs_<name>, tape_marks_<name>), the colours as r | g << 8 | b << 16, the model name and the bias line printed on the label, the tape's own colour
 * (the pack's base and what its sheen adds, r g b: ferric brown, chrome's darker brown, metal's blue-black). */
#define TP_THEMES 3
static const char *const theme_name[TP_THEMES] = {"normal", "chrome", "metal"};
/* (the last two rows: the inks on a cover, on a dark one and on a light one) */
static const unsigned theme_rgb[TP_THEMES + 2][5] = {{0x2a1f1bu, 0x62524au, 0xffffffu, 0xbe783cu, 0x081c2au},
                                                     {0x181412u, 0x483e3au, 0xffffffu, 0x3a3ac0u, 0x081c2au},
                                                     {0x5eb2d9u, 0x4888a8u, 0x5eb2d9u, 0x5eb2d9u, 0x081c2au},
                                                     {0xf8fdffu, 0xe4e3e1u, 0xf3faffu, 0xecf2f6u, 0x081c2au},
                                                     {0x221c1cu, 0x504646u, 0x282020u, 0x443a3au, 0x081c2au}};
static const char *const theme_model[TP_THEMES] = {"TYPE I NORMAL", "TYPE II CHROME", "TYPE IV METAL"};
static const char *const cover_model[TP_THEMES] = {"DIGITAL AUDIO", "LOSSLESS AUDIO", "HI-RES AUDIO"};
static const char *const theme_spec[TP_THEMES] = {
    "NORMAL BIAS \xc2\xb7 120\xc2\xb5s EQ", "HIGH BIAS \xc2\xb7 70\xc2\xb5s EQ", "METAL BIAS \xc2\xb7 70\xc2\xb5s EQ"};
static const unsigned char theme_pack[TP_THEMES][2][3] = {
    {{0x22, 0x15, 0x0e}, {0x6c - 0x22, 0x4f - 0x15, 0x38 - 0x0e}},
    {{0x1a, 0x14, 0x12}, {0x5a - 0x1a, 0x4c - 0x14, 0x46 - 0x12}},
    {{0x12, 0x12, 0x15}, {0x50 - 0x12, 0x50 - 0x12, 0x58 - 0x15}}};
static const unsigned char style_pack[2][3] = {{0x34, 0x24, 0x1a}, {0x6e - 0x34, 0x52 - 0x24, 0x3e - 0x1a}};
static const char *const badge_text[3] = {"", "HI-RES", "DSD"}; /* tp.badge: none, a hi-res PCM stream, DSD */

struct field {
    short x, y; /* the pen's start, or the right end / middle by `anchor`; y is the line's vertical middle */
    unsigned char px, anchor, bold; /* font size; 'l', 'r', 'm' */
    unsigned short room; /* the width the text is cut to */
    short x0, y0, x1, y1; /* the rectangle the field restores and clips to (x1, y1 exclusive) */
    unsigned char rgb; /* C_* */
};

/* tools/tape_art.py TEXT; the numbers are checked by test/pod/tape.py */
static const struct field fields[F_N] = {
    [F_TITLE] = {47, 49, 22, 'l', 0, 388, 43, 37, 439, 62, C_INK},
    [F_ARTIST] = {47, 70, 16, 'l', 0, 262, 43, 62, 311, 83, C_INK},
    [F_ALBUM] = {47, 89, 13, 'l', 0, 190, 43, 83, 243, 99, C_SUB},
    [F_TIMES] = {435, 89, 12, 'r', 0, 100, 325, 83, 439, 99, C_SUB},
    [F_BIG] = {65, 146, 54, 'm', 1, 400, 39, 112, 97, 182, C_BAND},
    [F_MODEL] = {47, 206, 12, 'l', 0, 130, 41, 195, 175, 218, C_PRINT}, /* the fine print: type and grade */
    [F_STATUS] = {435, 206, 12, 'r', 0, 212, 219, 195, 441, 219, C_SUB},
    [F_SPEC] = {435, 70, 11, 'r', 0, 124, 311, 62, 439, 83,
                C_PRINT}, /* the tape's bias and equalisation, at the right end of the artist's line */
    [F_BADGE] = {58, 248, 11, 'm', 1, 44, TP_BADGE_X, TP_BADGE_Y, TP_BADGE_X + TP_BADGE_W, TP_BADGE_Y + TP_BADGE_H,
                 C_BADGE}, /* the sticker on the shell: tape_badge under the text */
};
/* With a cover: the label fills the shell's recess, the bold title is right of the stamp, the A is 44 px. */
static const struct field style_fields[F_N] = {
    [F_TITLE] = {106, 54, 22, 'l', 1, 328, 102, 41, 439, 67, C_INK},
    [F_ARTIST] = {106, 75, 16, 'l', 0, 202, 102, 67, 311, 87, C_INK},
    [F_ALBUM] = {106, 94, 13, 'l', 0, 205, 102, 87, 315, 103, C_SUB},
    [F_TIMES] = {436, 94, 12, 'r', 0, 100, 325, 87, 440, 103, C_SUB},
    [F_BIG] = {65, 147, 44, 'm', 1, 56, 39, 118, 97, 178, C_BAND},
    [F_MODEL] = {46, 212, 12, 'l', 0, 130, 41, 197, 175, 224, C_PRINT},
    [F_STATUS] = {436, 212, 12, 'r', 0, 212, 219, 200, 441, 225, C_SUB},
    [F_SPEC] = {436, 75, 11, 'r', 0, 124, 311, 67, 440, 87, C_PRINT},
    [F_BADGE] = {71, 211, 11, 'm', 1, 44, 46, 200, 46 + TP_BADGE_W, 200 + TP_BADGE_H, C_BADGE},
};
#define STATUS_W 212
#define TP_SPIN_MS 1229 /* tp_turn of a millisecond's play: TP_SPIN / 1000 x 16 */
#define TP_PULL_PX 14668 /* tp_turn of a pixel of tape: 16 x 16 x 180 / pi */
/* The cover blurred on the label, a dark one and a light one: the level under it and its strength (of 256); the arrow's grey */
static const unsigned char wash_base[2] = {12, 134}, wash_tint[2] = {118, 122};
static const unsigned char print_fade[TP_PRINT_FADE] = {1, 11, 29, 52, 81, 112, 143, 174, 203, 226, 244, 254};
static const unsigned wash_arrow[2] = {0xdcdcdcu, 0x5a5050u};
#define SLABEL_W (TP_SLABEL_X1 - TP_SLABEL_X0)
#define SLABEL_H (TP_SLABEL_Y1 - TP_SLABEL_Y0)
#define STRIP_H (TP_PRINT_Y1 - TP_PRINT_Y0)
enum {
    SW_NONE,
    SW_DRAG,
    SW_BACK,
    SW_OUT,
    SW_IN
}; /* tp.sw: the finger holds the text; it goes back; it left, the reels wind; the new text comes in */

enum {
    DK_NONE,
    DK_IN,
    DK_EJECT_CLOSE,
    DK_DRAG,
    DK_DRAG_OUT,
    DK_DRAG_BACK,
    DK_SWAP
}; /* tp.deck: Sony Walkman cassette insert / eject / finger-drag slide (lvpix ox) */

typedef struct {
    short x, y;
    unsigned short w, h, advance;
    unsigned char format, pitch;
    const unsigned char *data;
} tp_glyph;

static struct {
    unsigned *frame; /* TP_H x TP_W RGBA8888 pixel buffer displayed by lvpix */
    unsigned *next; /* previous cassette buffer kept beneath tp.frame during DK_SWAP crossfade */
    void *win;
    int theme; /* the theme shown (0 .. 2): the saved one when the page opened, or the playing track's (tp.automatic) */
    int automatic; /* the saved theme was TP_THEME_AUTO or a Cover theme: the theme follows the track */
    void *base, *top, *top_pill, *hubs, *marks, *screw, *sticker, *mat,
        *hubs_big; /* RGBA8888 bitmaps in the frame's orientation (the images are made turned); top_pill, sticker, mat and hubs_big may be missing */
    unsigned short *lut; /* sqrt(d2h) * 8 for d2h < TP_LUT_N: a distance in 1/16 px */
    /* the cover */
    unsigned *pic; /* the stamp, TP_STAMP_SZ square; NULL: not the Cover theme. tp.strip is in the same allocation */
    unsigned *strip; /* the cover as wide as the label, the rows behind the reels: SLABEL_W columns of STRIP_H */
    unsigned tint; /* the cover's colour, for the shell (tp_cover_hue) */
    unsigned style_ink[5], style_arr, mark_ink; /* the inks on it, the direction arrow, the play / repeat marks */
    unsigned hub_lut[256]; /* the hubs' tint, by luma */
    short cell[TP_WASH_N][TP_WASH_N][3]; /* the blurred cover, 1/16 levels */
    int style_light, shell_light,
        shell_boost; /* a light label, the light shell, the dark shell's gain (of 256): by the cover */
    int mat_loaded; /* -1 none, 0 dark mat, 1 light mat */
    unsigned cover; /* the hash of the cover on the label, 0: the theme's paper */
    int due; /* the base is to be washed (another cover, or another tape under the same one) */
    np_art_t art;
    unsigned cover_t; /* the next look at a cover that may still come */
    unsigned hd_fkey, hd_t; /* the strip from the full-size /tmp cover */
    int hd_settle;
    lvpix_model lv;
    int first_done, resumed;
    int deck, deck_started, deck_from, deck_dur, swap_theme;
    unsigned deck_t, ramp_t;
    /* what the page shows now */
    unsigned key; /* the playing track (a hash), 0 none, ~0 not looked at yet */
    unsigned under_key,
        under_t; /* the track Now Playing shows under the page; when the page saw another (0: it has not) */
    int playing, repeat, pos, len;
    char title[96], artist[64], album[64], fmt[24], times[24];
    /* the stream's quality (tp_quality): what the status line, the sticker and an automatic theme show */
    unsigned
        t_key; /* when the track changed (ms, never 0), 0 once the player's information is looked at again; until then the page holds the last track (tp.key is the last one's) */
    int q_rate, q_bits; /* the stream the quality was last worked out from (-1: the file name alone) */
    unsigned q_name; /* its codec name's hash */
    int q_br; /* and its bit rate (bit/s), compared only while the record is not known to be this track's */
    int o_rate, o_bits, o_br; /* the player's record as it was when the track changed */
    unsigned o_name;
    int unsure; /* the record read since the change is still that one: it may be the last track's */
    int r_pos,
        r_len; /* the record's position and length at its last look with a length, before a change of track: the last track's */
    unsigned
        p_hash; /* the shown track's file (a hash, set with its texts), 0 none: a change to the same file is not held */
    unsigned q_key; /* the track all of this is for (tp.key is forgotten by a full redraw, this is not) */
    int q_seen; /* 0 until the page's first look */
    int badge; /* 0 none, 1 HI-RES, 2 DSD */
    int tried; /* the theme whose pictures would not load (-1 none): not tried again for this track */
    int batt, charging, vol, hh, mm; /* batt -1: no bar */
    int rs, rt; /* the packs' radii, 1/16 px; -1: not drawn yet */
    unsigned ang[2]; /* the hubs' turn, 1/16 degree, 0 .. 959 (60 degrees: six teeth) */
    int hub[2]; /* the hub frame drawn */
    unsigned t_last;
    unsigned pending; /* fields to draw at the next paint */
    int dx0, dy0, dx1, dy1; /* the landscape rectangle changed since the last invalidate (empty: dx1 <= dx0) */
    /* the touch */
    int touch, pressed, sx, sy; /* a touch is down; the close screw is held; where it began (landscape) */
    /* the swipe */
    int sw, off, dir; /* SW_*; the title, artist and album are this far right of their place; 1 next, -1 previous */
    int sw_from; /* the offset the text goes back or leaves from */
    unsigned sw_t, sw_last; /* when this part of it began, and its last step */
    int idle; /* opened by Now Playing's timer (tape_open_idle): a tap anywhere closes the page; cleared with the rest at destroy */
} tp __attribute__((section(".scratch")));

/* ---------------------------------------------------------------------------
 * Pixels: the frame's orientation
 */
static unsigned *tp_pix(unsigned *d, int pitch, int x, int y) { return d + x * pitch + (TP_H - 1 - y); }

/* A pixel moved by alpha a (of 256) towards white or black, channel by channel (tools/tape_art.py blend_to). */
static inline __attribute__((always_inline)) unsigned tp_blend(unsigned v, unsigned a, unsigned white) {
    unsigned rb = v & 0xff00ffu, g = v >> 8 & 0xffu, o = v & 0xff000000u;
    if (white) return o | (rb + ((0xff00ffu - rb) * a >> 8 & 0xff00ffu)) | (g + ((255 - g) * a >> 8)) << 8;
    return o | (rb - (rb * a >> 8 & 0xff00ffu)) | (g - (g * a >> 8)) << 8;
}

/* The paper's grain on pixel i of the frame, amplitude a (tools/tape_art.py grain) */
static inline __attribute__((always_inline)) unsigned tp_grain(unsigned v, unsigned i, unsigned a) {
    unsigned n = (i + 1) * 0x9E3779B1u;
    n ^= n >> 16, n *= 0x85EBCA6Bu, n = (n ^ n >> 13) >> 8 & 255;
    a = (n >= 128 ? n - 128 : 128 - n) * a >> 7;
    return a ? tp_blend(v, a, n >= 128) : v;
}

/* The shell's grain and knurl, laid on bmp (the page's own copy of tape_shell, TP_H x TP_W) once when the page opens, by tape_tex: red the knurl's strength (128 is the cell's
 * own alpha), green the grain's amplitude (tools/tape_art.py finish, integer for integer). The grain is a hash of the pixel's place: light or dark by its top bit, alpha
 * |n - 128| * amplitude >> 7. The knurl is a 4 x 4 cell at the landscape place (row, 319 - column): the groove, the lit top and left edge, the shaded bottom and right edge, the
 * face. Both are texture no PNG packs: baked into the three shells they cost the rootfs about 600 KB. A tape_tex that will not load or has another size leaves the shell smooth. */
static void tp_finish(void *bmp) {
    static const unsigned char at[4][4] = BITMAP_RGBA_AT;
    static const unsigned char kn[4][2] = {{78, 0}, {58, 1}, {64, 0}, {14, 1}}; /* alpha, towards white */
    unsigned bitmap[32], format, stride, *p = (unsigned *)0, x, y;
    const unsigned char *m = (const unsigned char *)0;
    memset(bitmap, 0, sizeof bitmap);
    if (widget_load_image(tp.win, "tape_tex", bitmap)) return;
    format = (unsigned)(*(unsigned short *)((char *)bitmap + BITMAP_FORMAT)) - 1u;
    if (format < 4 && bitmap[0] == TP_H && bitmap[1] == TP_W)
        m = bitmap_lock_buffer_for_read(bitmap); /* read in place */
    p = m ? (unsigned *)bitmap_lock_buffer_for_write(bmp) : (unsigned *)0;
    if (p) {
        stride = bitmap_get_line_length(bitmap);
        for (y = 0; y < TP_W; ++y)
            for (x = 0; x < TP_H; ++x) {
                const unsigned char *t = m + y * stride + x * 4;
                unsigned g = t[at[format][0]], a = t[at[format][1]], i = y * TP_H + x, v, n, u, w;
                if (!(g | a)) continue;
                v = p[i];
                if (a) v = tp_grain(v, i, a);
                if (g) {
                    u = y & 3, w = ~x & 3;
                    n = u == 3 || w == 3 ? 0 : !u || !w ? 1 : u == 2 || w == 2 ? 2 : 3;
                    u = kn[n][0] * g >> 7;
                    v = tp_blend(v, u > 255 ? 255 : u, kn[n][1]);
                }
                p[i] = v;
            }
        bitmap_unlock_buffer(bmp);
    }
    if (m) bitmap_unlock_buffer(bitmap);
    widget_unload_image(tp.win, bitmap);
}

/* ---------------------------------------------------------------------------
 * The cover on the label (tools/tape_art.py cover_label is the same arithmetic)
 */
/* How much of pixel (x, y) the rounded rectangle covers, in 1/16 (4 x 4 samples in the corners). */
static int tp_round(int x, int y, int x0, int y0, int x1, int y1, int r) {
    int i, j, n = 0, cx, cy;
    if (x < x0 || x >= x1 || y < y0 || y >= y1) return 0;
    if ((x >= x0 + r && x < x1 - r) || (y >= y0 + r && y < y1 - r)) return 16;
    cx = 8 * (x < x0 + r ? x0 + r : x1 - r), cy = 8 * (y < y0 + r ? y0 + r : y1 - r);
    for (i = 1; i < 8; i += 2)
        for (j = 1; j < 8; j += 2) {
            int dx = 8 * x + i - cx, dy = 8 * y + j - cy;
            n += dx * dx + dy * dy <= 64 * r * r;
        }
    return n;
}

/* The same for the direction arrow: a shaft 20 x 8 and a head 14 long, 18 high. */
static int tp_arrow_at(int x, int y, int rx, int ry) {
    int i, j, n = 0;
    if (x < rx || x >= rx + 34 || y < ry - 9 || y >= ry + 9) return 0;
    for (i = 1; i < 8; i += 2)
        for (j = 1; j < 8; j += 2) {
            int ax = 8 * (x - rx) + i, ay = 8 * (y - ry) + j;
            if (ay < 0) ay = -ay;
            n += ax < 160 ? ay < 32 : ay * 14 < 9 * (272 - ax);
        }
    return n;
}

static inline unsigned tp_luma(unsigned c) {
    return ((c & 255) * 77 + (c >> 8 & 255) * 150 + (c >> 16 & 255) * 29) >> 8;
}

/* The cover (TP_WASH_N square) into tp.cell: vividness-boosted and luminance-shaped for system Dark (capped at 128) or
 * Light (paled to 196) mode, mirroring Now Playing's ambient backdrop, then a Gaussian of 1.45 cells. */
static void tp_blur(const unsigned *px, int light) {
    static const unsigned char g[5] = {72, 55, 27, 8, 2}; /* 72 + 2 (55 + 27 + 8 + 2) = 256 */
    static short h[TP_WASH_N][TP_WASH_N][3] __attribute__((section(".scratch")));
    int i, j, k, a;
    for (j = 0; j < TP_WASH_N; ++j) {
        int row[TP_WASH_N][3];
        for (i = 0; i < TP_WASH_N; ++i) {
            unsigned c = px[j * TP_WASH_N + i], hi = 0, l, ch[3];
            for (a = 0; a < 3; ++a) {
                ch[a] = c >> 8 * a & 255;
                if (ch[a] > hi) hi = ch[a];
            }
            if (light) {
                unsigned den = hi > 128 ? hi : 128;
                for (a = 0; a < 3; ++a) {
                    int v = (int)hi - ((int)(hi - ch[a]) * 304 >> 8);
                    ch[a] = v > 0 ? (unsigned)v * 255u / den : 0u;
                }
                l = tp_luma(ch[0] | ch[1] << 8 | ch[2] << 16);
                if (l < 196)
                    for (a = 0; a < 3; ++a) ch[a] += (255 - ch[a]) * (196 - l) / (256 - l);
            } else {
                if (hi)
                    for (a = 0; a < 3; ++a) {
                        int v = (int)hi - ((int)(hi - ch[a]) * 316 >> 8);
                        ch[a] = v > 0 ? (unsigned)v : 0u;
                    }
                l = tp_luma(ch[0] | ch[1] << 8 | ch[2] << 16);
                if (l > 128)
                    for (a = 0; a < 3; ++a) ch[a] = ch[a] * (128 + (l - 128) / 6) / l;
            }
            for (a = 0; a < 3; ++a) row[i][a] = (int)ch[a];
        }
        for (i = 0; i < TP_WASH_N; ++i)
            for (a = 0; a < 3; ++a) {
                int v = row[i][a] * g[0];
                for (k = 1; k < 5; ++k)
                    v += g[k] * (row[i < k ? 0 : i - k][a] + row[i + k >= TP_WASH_N ? TP_WASH_N - 1 : i + k][a]);
                h[j][i][a] = (short)(v >> 4);
            }
    }
    for (j = 0; j < TP_WASH_N; ++j)
        for (i = 0; i < TP_WASH_N; ++i)
            for (a = 0; a < 3; ++a) {
                int v = h[j][i][a] * g[0];
                for (k = 1; k < 5; ++k)
                    v += g[k] * (h[j < k ? 0 : j - k][i][a] + h[j + k >= TP_WASH_N ? TP_WASH_N - 1 : j + k][i][a]);
                tp.cell[j][i][a] = (short)(v >> 8);
            }
}

/* Pixel i of n across the cells: the first of the four it lies between (two of a line's cells are doubled before its first), and their cubic weights (of 1024). */
static int tp_cubic(int i, int n, int *w) {
    int u = (2 * i + 1) * TP_WASH_N * 128 / n - 128, f = u & 255, f2 = f * f, f3 = f2 * f;
    w[0] = (-f * 65536 + 512 * f2 - f3) >> 15;
    w[2] = (f * 65536 + 1024 * f2 - 3 * f3) >> 15;
    w[3] = (f3 - 256 * f2) >> 15;
    w[1] = 1024 - w[0] - w[2] - w[3];
    return (u >> 8) + 1;
}

/* The cover's hue around a neutral 128, its chroma capped (tools/tape_art.py cover_hue). */
static unsigned tp_cover_hue(const unsigned *px) {
    unsigned sum[3] = {0, 0, 0}, dom[3] = {0, 0, 0}, c[3], n = 0, share = 0, i, a, l, k, v = 0;
    int dev = 0;
    for (i = 0; i < TP_WASH_N * TP_WASH_N; ++i) {
        unsigned hi = 0, lo = 255, w;
        for (a = 0; a < 3; ++a) {
            c[a] = px[i] >> 8 * a & 255;
            if (c[a] > hi) hi = c[a];
            if (c[a] < lo) lo = c[a];
        }
        hi -= lo, w = (hi * hi >> 4) + 1, n += w, share += hi > 64 ? 64 : hi;
        for (a = 0; a < 3; ++a) sum[a] += c[a], dom[a] += w * c[a];
    }
    k = share * 4 / 81;
    if (k > 256) k = 256;
    for (a = 0; a < 3; ++a) c[a] = (sum[a] / (TP_WASH_N * TP_WASH_N) * (256 - k) + dom[a] / n * k) >> 8;
    l = tp_luma(c[0] | c[1] << 8 | c[2] << 16);
    if (l < 12) {
        for (a = 0; a < 3; ++a) c[a] += 12 - l;
        l = 12;
    }
    for (a = 0; a < 3; ++a) {
        c[a] = c[a] * 128u / l;
        if (c[a] > 255) c[a] = 255;
    }
    l = tp_luma(c[0] | c[1] << 8 | c[2] << 16);
    for (a = 0; a < 3; ++a) {
        int d = (int)c[a] - (int)l;
        if (d < 0) d = -d;
        if (d > dev) dev = d;
    }
    if (dev > 34)
        for (a = 0; a < 3; ++a) {
            int t = c[a] >= l ? (int)l + (int)(c[a] - l) * 34 / dev : (int)l - (int)(l - c[a]) * 34 / dev;
            c[a] = t < 0 ? 0 : t > 255 ? 255 : (unsigned)t;
        }
    for (a = 0; a < 3; ++a) v |= c[a] << 8 * a;
    return v;
}

/* Preserve-luminance colouriser (tools/tape_art.py colorize_luma). */
static unsigned tp_colorize(unsigned l, unsigned hue128, unsigned sat) {
    unsigned base = 0xff000000u, a;
    for (a = 0; a < 24; a += 8) {
        int hv = (int)(hue128 >> a & 255);
        int h = sat < 256 ? 128 + ((hv - 128) * (int)sat >> 8) : hv;
        unsigned q = h > 0 ? l * (unsigned)h >> 7 : 0u;
        base |= (q > 255 ? 255 : q) << a;
    }
    if (l <= 184) return base;
    return m1_mix(base, 0xff000000u | l * 0x10101u, ((l - 184u) * 255u / 71u) * 140u >> 8);
}

/* System-theme label & shell lightness (tools/tape_art.py cover_style_mode): follows pal_light() like Now Playing's
 * ambient backdrop. */
static void tp_cover_mode(void) {
    tp.style_light = pal_light() != 0;
    tp.shell_light = tp.style_light;
    tp.shell_boost = tp.shell_light ? 260 : 188;
}

/* The inks and the arrow for the cover, and the hubs' tint (tools/tape_art.py adaptive_ink). */
static void tp_style_inks(unsigned hue128) {
    int warm = tp.style_light ? 0 : (int)(hue128 & 255) - (int)(hue128 >> 16 & 255), i;
    for (i = 0; i < 5; ++i) tp.style_ink[i] = 0xff000000u | theme_rgb[TP_THEMES + tp.style_light][i];
    tp.style_arr = 0xff000000u | wash_arrow[tp.style_light];
    if (warm > 18) {
        unsigned w = (unsigned)(warm - 18) * 6u;
        if (w > 255) w = 255;
        tp.style_ink[C_INK] = m1_mix(0xfff8fdffu, 0xffb4def2u, w * 140u >> 8);
        tp.style_ink[C_SUB] = m1_mix(0xffe4e3e1u, 0xff8ebcd4u, w * 160u >> 8);
        tp.style_ink[C_BAND] = m1_mix(0xfff3faffu, 0xff96cce8u, w * 180u >> 8);
        tp.style_ink[C_PRINT] = m1_mix(0xffecf2f6u, 0xff90c4dfu, w * 180u >> 8);
        tp.style_arr = m1_mix(0xffdcdcdcu, 0xff90c4dfu, w * 180u >> 8);
    }
    tp.mark_ink = tp.style_ink[C_BAND];
    for (i = 0; i < 256; ++i) tp.hub_lut[i] = tp_colorize((unsigned)i, hue128, 130u);
}

/* Tint the lossless material frame `mat` (R=luma, G=neutral luma / pill cov, B=mode/mask) into p and tp.frame (tools/tape_art.py tint_mat). */
static void tp_tint_mat(unsigned *p, const unsigned *mat) {
    static struct {
        unsigned shell[256], p1[256];
    } ml __attribute__((section(".scratch")));
    unsigned sat = tp.shell_light ? 176u : 208u, p1_sat = tp.shell_light ? 152u : 180u,
             boost = (unsigned)tp.shell_boost, *f = tp.frame, i, x;
    for (i = 0; i < 256; ++i) {
        unsigned bl = i * boost >> 8;
        if (bl > 255) bl = 255;
        ml.shell[i] = tp_colorize(bl, tp.tint, sat);
        ml.p1[i] = tp_colorize(bl, tp.tint, p1_sat);
    }
    for (x = 0; x < TP_W; ++x, p += TP_H, f += TP_H, mat += TP_H) {
        int inner = x >= TP_SLABEL_X0 + TP_SLABEL_R && x < TP_SLABEL_X1 - TP_SLABEL_R;
        unsigned stop = inner ? TP_H - TP_SLABEL_Y1 : TP_H;
        for (i = 0; i < stop; ++i) {
            unsigned mp = mat[i], b = mp >> 16 & 255, c;
            if (!b)
                c = ml.shell[mp & 255];
            else if (b == 255)
                c = 0xff000000u | (mp >> 8 & 255) * 0x10101u;
            else if (b == 1)
                c = ml.p1[mp & 255];
            else
                c = m1_mix(ml.shell[mp & 255], 0xff000000u | (mp >> 8 & 255) * 0x10101u, b);
            p[i] = f[i] = c;
        }
        if (inner) {
            for (i = TP_H - TP_SLABEL_Y1; i < TP_H - TP_SLABEL_Y0; ++i) {
                unsigned mp = mat[i];
                if (mp != 0xff000000u) {
                    unsigned b = mp >> 16 & 255;
                    if (b == 255)
                        p[i] = f[i] = 0xff000000u | (mp >> 8 & 255) * 0x10101u;
                    else if (b == 1)
                        p[i] = f[i] = ml.p1[mp & 255];
                }
            }
            for (i = TP_H - TP_SLABEL_Y0; i < TP_H; ++i) {
                unsigned mp = mat[i], b = mp >> 16 & 255, c;
                if (!b)
                    c = ml.shell[mp & 255];
                else if (b == 255)
                    c = 0xff000000u | (mp >> 8 & 255) * 0x10101u;
                else if (b == 1)
                    c = ml.p1[mp & 255];
                else
                    c = m1_mix(ml.shell[mp & 255], 0xff000000u | (mp >> 8 & 255) * 0x10101u, b);
                p[i] = f[i] = c;
            }
        }
    }
}

/* The ink that reads on the strip between landscape columns x0 and x1, rows y0 and y1: by its mean luma (tools/tape_art.py strip_ink). */
static unsigned tp_strip_ink(int x0, int y0, int x1, int y1) {
    unsigned sum = 0, n = 0;
    int x, y;
    for (x = x0; x < x1; x += 2)
        for (y = y0; y < y1; y += 2) sum += tp_luma(tp.strip[(x - TP_SLABEL_X0) * STRIP_H + y - TP_PRINT_Y0]), ++n;
    return 0xff000000u | theme_rgb[TP_THEMES + (sum / n >= 122)][C_BAND];
}

/* The A and the marks lie on the picture. */
static void tp_strip_inks(void) {
    tp.style_ink[C_BAND] = tp_strip_ink(46, 128, 84, 166);
    tp.mark_ink = tp_strip_ink(TP_PLAY_X, TP_PLAY_CENTER_Y, TP_PLAY_X + TP_MARK_PX, TP_PLAY_CENTER_Y + TP_MARK_PX);
}

/* The square picture `data` (sq pixels a side, channels at ch) as wide as the label, bilinear: the rows of the strip into tp.strip (tools/tape_art.py print_strip). What the window hides is left out. */
static void tp_strip_scale(const unsigned char *data, unsigned stride, const unsigned char *ch, int sq) {
    unsigned short row[STRIP_H];
    unsigned char fy[STRIP_H];
    int x, y, max_u = (sq - 1) * 256, r = ch[0], g = ch[1], b = ch[2];
    for (y = 0; y < STRIP_H; ++y) {
        int u = (2 * (y + TP_PRINT_TOP) + 1) * sq * 128 / SLABEL_W - 128;
        u = u < 0 ? 0 : u > max_u ? max_u : u;
        row[y] = (unsigned short)(u >> 8), fy[y] = (unsigned char)u;
    }
    for (x = 0; x < SLABEL_W; ++x) {
        int u = (2 * x + 1) * sq * 128 / SLABEL_W - 128, dx, at = -1;
        int hidden = x + TP_SLABEL_X0 >= TP_REEL_X0 && x + TP_SLABEL_X0 < TP_REEL_X1;
        unsigned fx, c0 = 0, c1 = 0, *dst = tp.strip + x * STRIP_H;
        const unsigned char *col;
        u = u < 0 ? 0 : u > max_u ? max_u : u;
        col = data + (u >> 8) * 4, fx = (unsigned)u & 255, dx = u < max_u ? 4 : 0;
        for (y = 0; y < STRIP_H; ++y) {
            if (hidden && y == TP_REEL_Y - 34 - TP_PRINT_Y0) y += 68;
            while (at < row[y] + 1) { /* the two rows it lies between, each mixed once */
                const unsigned char *q, *p;
                at = at < row[y] - 1 ? row[y] : at + 1;
                q = col + (unsigned)(at < sq ? at : sq - 1) * stride, p = q + dx;
                c0 = c1;
                c1 = m1_mix(q[r] | (unsigned)q[g] << 8 | (unsigned)q[b] << 16,
                            p[r] | (unsigned)p[g] << 8 | (unsigned)p[b] << 16, fx);
            }
            dst[y] = m1_mix(c0, c1, fy[y]);
        }
    }
}

/* The strip again from demo's full-resolution cover file, when that is larger than ART_SIZE. */
static int tp_load_hd(const char *path) {
    static const unsigned char at[4][4] = BITMAP_RGBA_AT;
    char url[NP_COVER_URL];
    unsigned bitmap[32], format, iw, ih, stride, sq;
    const unsigned char *data;
    snprintf(url, sizeof url, "file://%s", path);
    memset(bitmap, 0, sizeof bitmap);
    if (widget_load_image(tp.win, url, bitmap)) return 0;
    format = (unsigned)(*(unsigned short *)((char *)bitmap + BITMAP_FORMAT)) - 1u;
    iw = bitmap[0], ih = bitmap[1];
    data = format < 4 && iw > ART_SIZE && ih > ART_SIZE && iw <= 2048 && ih <= 2048
               ? bitmap_lock_buffer_for_read(bitmap)
               : (const unsigned char *)0;
    if (data) {
        stride = bitmap_get_line_length(bitmap);
        sq = iw < ih ? iw : ih;
        tp_strip_scale(data + (ih - sq) / 2 * stride + (iw - sq) / 2 * 4, stride, at[format], (int)sq);
        bitmap_unlock_buffer(bitmap);
    }
    widget_unload_image(tp.win, bitmap);
    return data != (const unsigned char *)0;
}

/* The blurred cover's cells between the columns at pixel i of n: a value a channel for each row of cells, two rows doubled at both ends. */
static void tp_wash_col(int i, int n, int (*col)[3]) {
    int w[4], at = tp_cubic(i, n, w) - 2, j, k, a, *to = col[2];
    const short *from[4];
    for (k = 0; k < 4; ++k) from[k] = tp.cell[0][at + k < 0 ? 0 : at + k < TP_WASH_N ? at + k : TP_WASH_N - 1];
    for (j = 0; j < TP_WASH_N * TP_WASH_N * 3; j += TP_WASH_N * 3 - 3)
        for (a = 0; a < 3; ++a, ++j, ++to)
            *to = (w[0] * from[0][j] + w[1] * from[1][j] + w[2] * from[2][j] + w[3] * from[3][j]) >> 10;
    for (a = 0; a < 3; ++a)
        col[0][a] = col[1][a] = col[2][a], col[TP_WASH_N + 3][a] = col[TP_WASH_N + 2][a] = col[TP_WASH_N + 1][a];
}

/* The colour between those rows: r is a line's four weights (tp_cubic), its first cell x 3 and the cover's strength; base: 1/4096 levels. */
static inline __attribute__((always_inline)) unsigned tp_wash_px(const int (*col)[3], const int *r, int base) {
    const int *q = col[0] + r[4];
    int w0 = r[0], w1 = r[1], w2 = r[2], w3 = r[3], str = r[5], v0, v1, v2;
#define CH(a) ((base + ((w0 * q[a] + w1 * q[(a) + 3] + w2 * q[(a) + 6] + w3 * q[(a) + 9]) >> 10) * str) >> 12)
    v0 = CH(0), v1 = CH(1), v2 = CH(2);
#undef CH
    if ((unsigned)(v0 | v1 | v2) > 255) { /* (a negative one has the high bits too) */
        v0 = v0 < 0 ? 0 : v0 > 255 ? 255 : v0;
        v1 = v1 < 0 ? 0 : v1 > 255 ? 255 : v1;
        v2 = v2 < 0 ? 0 : v2 > 255 ? 255 : v2;
    }
    return 0xff000000u | (unsigned)(v0 | v1 << 8 | v2 << 16);
}

/* The label's rows y0 .. y1 (tools/tape_art.py cover_label): the cover blurred evenly under the text, the sharp strip of it behind the reels, the rounded stamp. */
static void tp_label(unsigned *p, const unsigned *mat, int y0, int y1) {
    static int row[SLABEL_H][6] __attribute__((section(".scratch"))); /* (tp_wash_px) */
    int light = tp.style_light, base = wash_base[light] * 4096 + 2048;
    unsigned tint = 0xff000000u, border_col;
    int sx0 = TP_STAMP_X, sy0 = TP_STAMP_Y, sx1 = TP_STAMP_X + TP_STAMP_SZ, sy1 = TP_STAMP_Y + TP_STAMP_SZ;
    int x, y, k;
    for (k = 0; k < 24; k += 8) {
        unsigned t = (tp.tint >> k & 255) * (light ? 196u : 64u) >> 7;
        tint |= (t > 255 ? 255 : t) << k;
    }
    border_col = light ? m1_mix(0xff98a0a4u, tint, 32u) : m1_mix(0xff504a48u, tint, 40u);
    for (y = 0; y < SLABEL_H; ++y) row[y][4] = 3 * tp_cubic(y, SLABEL_H, row[y]), row[y][5] = wash_tint[light];
    for (x = TP_SLABEL_X0; x < TP_SLABEL_X1; ++x) {
        int col[TP_WASH_N + 4][3], blur_at = -1;
        const unsigned *mp = mat + x * FRAME_W + (TP_H - 1 - y0);
        unsigned blur = 0, *o = tp_pix(p, FRAME_W, x, y0);
        tp_wash_col(x - TP_SLABEL_X0, SLABEL_W, col);
        for (y = y0; y < y1; ++y, --o, --mp) {
            int lcov = (x < TP_SLABEL_X0 + TP_SLABEL_R || x >= TP_SLABEL_X1 - TP_SLABEL_R)
                           ? tp_round(x, y, TP_SLABEL_X0, TP_SLABEL_Y0, TP_SLABEL_X1, TP_SLABEL_Y1, TP_SLABEL_R)
                           : 16;
            unsigned mv, mg, mb, c, fa = 0;
            int scov = 0, bcov = 0;
            if (lcov <= 0) continue;
            mv = *mp, mg = mv >> 8 & 255, mb = mv >> 16 & 255;
            if (mb == 255 || (mb == 1 && mg == 255)) continue;
            if (x >= sx0 - 1 && x < sx1 + 1 && y >= sy0 - 1 && y < sy1 + 1) {
                bcov = tp_round(x, y, sx0 - 1, sy0 - 1, sx1 + 1, sy1 + 1, 4);
                scov = tp_round(x, y, sx0, sy0, sx1, sy1, 3);
            }
            if (y >= TP_PRINT_Y0 && y < TP_PRINT_Y1) {
                int d = y - TP_PRINT_Y0 < TP_PRINT_Y1 - 1 - y ? y - TP_PRINT_Y0 : TP_PRINT_Y1 - 1 - y;
                fa = d < TP_PRINT_FADE ? print_fade[d] : 255u;
            }
            if (fa == 255u)
                c = tp.strip[(x - TP_SLABEL_X0) * STRIP_H + y - TP_PRINT_Y0];
            else {
                int at = (y - TP_SLABEL_Y0) & ~1; /* (too smooth for every line to be worked out) */
                if (at != blur_at) blur = tp_wash_px((const int (*)[3])col, row[at], base), blur_at = at;
                c = blur;
                if (y < TP_SLABEL_Y0 + 2) {
                    unsigned mul = (unsigned)(234 + (y - TP_SLABEL_Y0) * 11);
                    c = 0xff000000u | (((c & 0xff00ffu) * mul >> 8) & 0xff00ffu) |
                        (((c & 0xff00u) * mul >> 8) & 0xff00u);
                }
                if (x < TP_SLABEL_X0 + 2) {
                    unsigned mul = (unsigned)(238 + (x - TP_SLABEL_X0) * 9);
                    c = 0xff000000u | (((c & 0xff00ffu) * mul >> 8) & 0xff00ffu) |
                        (((c & 0xff00u) * mul >> 8) & 0xff00u);
                }
                if (fa) c = m1_mix(c, tp.strip[(x - TP_SLABEL_X0) * STRIP_H + y - TP_PRINT_Y0], fa);
                if (y >= TP_STAMP_ARR_Y - 9 && y < TP_STAMP_ARR_Y + 9 && x >= TP_ARROW_X && x < TP_ARROW_X + 34 &&
                    (k = tp_arrow_at(x, y, TP_ARROW_X, TP_STAMP_ARR_Y)) != 0)
                    c = m1_mix(c, tp.style_arr, (unsigned)k * 255 / 16);
                c = tp_grain(c, (unsigned)(o - p), 3u);
                if (bcov > 0) c = m1_mix(c, border_col, (unsigned)bcov * 255 / 16);
                if (scov > 0) {
                    unsigned spix = tp.pic[(y - sy0) * TP_STAMP_SZ + (x - sx0)];
                    c = scov == 16 ? spix : m1_mix(c, spix, (unsigned)scov * 255 / 16);
                }
            }
            if (mb == 1 &&
                mg > 0) { /* the window's rim: over the glass as tp_tint_mat makes it, whatever is there now */
                unsigned l = (mv & 255) * (unsigned)tp.shell_boost >> 8;
                c = m1_mix(c, tp_colorize(l > 255 ? 255 : l, tp.tint, tp.shell_light ? 152u : 180u), mg);
            }
            if (lcov < 16) c = m1_mix(*o, c, (unsigned)lcov * 255 / 16);
            *o = c;
        }
    }
}

/* The cover onto bmp (the page's own shell) and into the frame. */
static void tp_wash(void *bmp) {
    unsigned *p = (unsigned *)bitmap_lock_buffer_for_write(bmp);
    const unsigned *mat = (const unsigned *)bitmap_lock_buffer_for_read(tp.mat);
    int x;
    if (p && mat) {
        tp_tint_mat(p, mat);
        tp_label(p, mat, TP_SLABEL_Y0, TP_SLABEL_Y1);
        for (x = TP_SLABEL_X0; x < TP_SLABEL_X1; ++x)
            memcpy(tp_pix(tp.frame, FRAME_W, x, TP_SLABEL_Y1 - 1), tp_pix(p, FRAME_W, x, TP_SLABEL_Y1 - 1),
                   SLABEL_H * 4);
    }
    if (mat) bitmap_unlock_buffer(tp.mat);
    if (p) bitmap_unlock_buffer(bmp);
}

static void tp_free(void) {
    void **b[9] = {&tp.base, &tp.top, &tp.top_pill, &tp.hubs, &tp.marks, &tp.screw, &tp.sticker, &tp.mat, &tp.hubs_big};
    int i;
    if (tp.frame) free(tp.frame), tp.frame = (unsigned *)0;
    if (tp.next) free(tp.next), tp.next = (unsigned *)0;
    for (i = 0; i < 9; ++i)
        if (*b[i]) bitmap_destroy(*b[i]), *b[i] = (void *)0;
    if (tp.lut) free(tp.lut), tp.lut = (unsigned short *)0;
    if (tp.pic) free(tp.pic), tp.pic = (unsigned *)0, tp.strip = (unsigned *)0;
}

/* ---------------------------------------------------------------------------
 * Dirty rectangles (landscape) and the invalidate (frame coordinates: column 319 - y1 + 1, row x0)
 */
static void tp_dirty(int x0, int y0, int x1, int y1) {
    if (tp.dx1 <= tp.dx0)
        tp.dx0 = x0, tp.dy0 = y0, tp.dx1 = x1, tp.dy1 = y1;
    else {
        if (x0 < tp.dx0) tp.dx0 = x0;
        if (y0 < tp.dy0) tp.dy0 = y0;
        if (x1 > tp.dx1) tp.dx1 = x1;
        if (y1 > tp.dy1) tp.dy1 = y1;
    }
}

static int tp_flush(void) {
    int x, y, w, h;
    if (tp.dx1 <= tp.dx0) return 0;
    x = TP_H - tp.dy1, y = tp.dx0, w = tp.dy1 - tp.dy0, h = tp.dx1 - tp.dx0;
    tp.dx0 = tp.dy0 = tp.dx1 = tp.dy1 = 0;
    lvpix_dirty(x, y, w, h);
    return 1;
}

/* ---------------------------------------------------------------------------
 * The reels: base, tape pack, tape_top, hub, per landscape pixel
 */
/* The tape pack: a smooth near-black brown #22150E with a static bow-tie sheen towards #6C4F38 (the light does not turn with the reel): |cos|^14 of the angle from the
 * upper left / lower right axis through the centre, the lower right lobe x 0.45; 2 px windings modulating both; a lighter ring just inside the edge and a dark edge.
 * tools/tape_art.py pack_rgb is the same arithmetic. */
static const unsigned char pk_wind[32] = {/* 32 + 32 sin(2 pi i / 32): the windings, one period per 2 px of distance */
                                          32, 38, 44, 50, 55, 59, 62, 63, 64, 63, 62, 59, 55, 50, 44, 38,
                                          32, 26, 20, 14, 9,  5,  2,  1,  0,  1,  2,  5,  9,  14, 20, 26};

/* The pack of radius R (1/16 px) at distance d (1/16 px) laid over `under` clipped by window coverage wcov (of 16); (dx, dy) are the pixel's half pixels from the centre. */
static unsigned tp_pack(unsigned under, int d, int R, int dx, int dy, int wcov) {
    int style = tp.cover != 0;
    const unsigned char *base = style ? style_pack[0] : theme_pack[tp.theme][0],
                        *rise = style ? style_pack[1] : theme_pack[tp.theme][1];
    unsigned u, u2, d2, lobe, w, mb, k, e, c = 0xff000000u;
    int cov, s = -dx - dy, i;
    if (d < 0 || d > R + 8 || wcov <= 0) return under;
    cov = R + 8 - d;
    if (cov > 16) cov = 16;
    if (wcov < 16) {
        cov = cov * wcov >> 4;
        if (cov <= 0) return under;
    }
    d2 = (unsigned)(dx * dx + dy * dy);
    lobe = 0;
    if ((unsigned)(s * s) >=
        d2) { /* cos^2 >= 1/2; below it the lobe is under 513 of 65536 and adds nothing (same pixels as without this test) */
        u = ((unsigned)(s * s) << 15) / d2; /* cos^2 of the angle, 16 bits (65536: on the axis) */
        if (u > 65535u) u = 65535u;
        u2 = u * u >> 16;
        lobe = (u2 * u2 >> 16) * u2 >> 16; /* u^7 = cos^14 */
        lobe = lobe * u >> 16;
        if (s < 0) lobe = lobe * 115 >> 8;
    }
    w = pk_wind[d & 31];
    mb = 236 + (w * 13 >> 5);
    k = lobe * (179 + (w * 77 >> 6)) >> 8;
    e = d > R - 16 ? 115 : d > R - 35 ? 287 : 256;
    for (i = 0; i < 3; ++i) {
        unsigned v = ((base[i] * mb >> 8) + (rise[i] * k >> 16)) * e >> 8;
        c |= (v > 255 ? 255 : v) << 8 * i;
    }
    if (style) {
        c = tp_colorize(tp_luma(c), tp.tint, 120u);
        return m1_mix(under, c, (unsigned)cov * 192u / 16u);
    }
    return cov >= 16 ? c : m1_mix(under, c, (unsigned)cov * 255 / 16);
}

static inline int tp_in_rrect(int x, int y, int cx0, int cy0, int cx1, int cy1) {
    int qx, qy;
    if (x < cx0 || x >= cx1 || y < cy0 || y >= cy1) return 0;
    qx = x < cx0 + TP_CLEAR_R ? cx0 + TP_CLEAR_R : x > cx1 - 1 - TP_CLEAR_R ? cx1 - 1 - TP_CLEAR_R : x;
    qy = y < cy0 + TP_CLEAR_R ? cy0 + TP_CLEAR_R : y > cy1 - 1 - TP_CLEAR_R ? cy1 - 1 - TP_CLEAR_R : y;
    return (x - qx) * (x - qx) + (y - qy) * (y - qy) <= TP_CLEAR_R * TP_CLEAR_R;
}

static inline int tp_dist(
    int x, int y, int cx, int *dx,
    int *
        dy) { /* the pixel's centre from the reel's centre: half pixels, and the distance in 1/16 px (-1: past the table) */
    unsigned d2;
    *dx = 2 * (x - cx) + 1, *dy = 2 * (y - TP_REEL_Y) + 1;
    d2 = (unsigned)(*dx * *dx + *dy * *dy);
    return d2 < TP_LUT_N ? tp.lut[d2] : -1;
}

/* The pixel at landscape (x, y) of the window area as it is now: the shell, the packs where the holes or the window show them, the overlay. */
static unsigned tp_reel_px(const unsigned *base, const unsigned *top, int x, int y) {
    unsigned c = *tp_pix((unsigned *)base, FRAME_W, x, y), a;
    int k, dx, dy;
    const unsigned *t;
    if (tp.cover) {
        if (x >= TP_STAMP_WIN_X0 && x < TP_STAMP_WIN_X1 && y >= TP_STAMP_WIN_Y0 && y < TP_STAMP_WIN_Y1) {
            int dx0, dx1, d0 = tp_dist(x, y, TP_REEL_X0, &dx0, &dy), d1 = tp_dist(x, y, TP_REEL_X1, &dx1, &dy);
            int a0 = d0 < 0 ? 9999 : d0, a1 = d1 < 0 ? 9999 : d1;
            int dmin = (a0 < a1 ? a0 : a1) - TP_STAMP_BOSS_R * 16;
            if (dmin > 0) {
                int wcov = dmin > 16 ? 16 : dmin;
                c = tp_pack(c, d0, tp.rs, dx0, dy, wcov);
                c = tp_pack(c, d1, tp.rt, dx1, dy, wcov);
            }
        }
    } else {
        if (tp_in_rrect(x, y, TP_CLEAR_X0, TP_CLEAR_Y0, TP_CLEAR_X1, TP_CLEAR_Y1)) {
            for (k = 0; k < 2; ++k) {
                int cx = k ? TP_REEL_X1 : TP_REEL_X0, d = tp_dist(x, y, cx, &dx, &dy);
                c = tp_pack(c, d, k ? tp.rt : tp.rs, dx, dy, 16);
            }
        }
    }
    if (x >= TP_TOP_X && x < TP_TOP_X + TP_TOP_W && y >= TP_TOP_Y && y < TP_TOP_Y + TP_TOP_H) {
        t = top + (x - TP_TOP_X) * TP_TOP_H + (TP_TOP_H - 1 - (y - TP_TOP_Y));
        a = *t >> 24;
        if (a) {
            unsigned tc = *t;
            if ((tp.cover && !tp.style_light) || (!tp.cover && tp.theme == 2)) {
                unsigned r = tc & 255, g = tc >> 8 & 255, b = tc >> 16 & 255, mx = r > g ? r : g;
                if (b > mx) mx = b;
                if (mx > 110) tc = 0xff74bcdcu; /* warm champagne gold scale on dark cover / Metal */
            }
            c = m1_mix(c, tc, a);
        }
    }
    return c;
}

/* A sprite of a sheet of cells `cell` px square, stacked, turned: cell i's landscape pixel (u, v). */
static unsigned tp_sprite(const unsigned *sheet, int cell, int i, int u, int v) {
    return sheet[(i * cell + u) * cell + (cell - 1 - v)];
}

/* The reels' pixels of the landscape rectangle (x0, y0, x1, y1) into the frame, and the hubs over them where they reach. */
static void tp_reel_rect(unsigned *f, int pitch, const unsigned *base, const unsigned *top, const unsigned *hubs,
                         int hpx, int hmod, int tint_hub, int x0, int y0, int x1, int y1) {
    int x, y, k;
    for (x = x0; x < x1; ++x)
        for (y = y0; y < y1; ++y) *tp_pix(f, pitch, x, y) = tp_reel_px(base, top, x, y);
    for (k = 0; k < 2; ++k) {
        int hx = (k ? TP_REEL_X1 : TP_REEL_X0) - hpx / 2, hy = TP_REEL_Y - hpx / 2;
        int frame = hmod ? tp.hub[k] % hmod : tp.hub[k];
        for (x = hx > x0 ? hx : x0; x < hx + hpx && x < x1; ++x)
            for (y = hy > y0 ? hy : y0; y < hy + hpx && y < y1; ++y) {
                unsigned s = tp_sprite(hubs, hpx, frame, x - hx, y - hy), a = s >> 24;
                if (a) {
                    if (tint_hub) {
                        unsigned r = s & 255, g = s >> 8 & 255, b = s >> 16 & 255, mx = r > g ? r : g;
                        if (b > mx) mx = b;
                        if (mx > 34) s = tp.hub_lut[tp_luma(s)];
                    }
                    *tp_pix(f, pitch, x, y) = m1_mix(*tp_pix(f, pitch, x, y), s, a);
                }
            }
    }
}

/* Redraw the reel window area (all = 1: the whole of tape_top's rectangle) or just the two hub squares; marks the change dirty. */
static void tp_reels(int all) {
    int big = tp.hubs_big && tp.cover, hpx = big ? TP_HUB_BIG_PX : TP_HUB_PX;
    int hmod = big ? TP_HUB_BIG_FRAMES : 0;
    int tint_hub = big;
    void *hbmp = big ? tp.hubs_big : tp.hubs, *tbmp = big && tp.top_pill ? tp.top_pill : tp.top;
    unsigned *f = tp.frame, *base, *top, *hubs;
    int pitch = FRAME_W, k;
    base = (unsigned *)bitmap_lock_buffer_for_read(tp.base);
    top = (unsigned *)bitmap_lock_buffer_for_read(tbmp);
    hubs = (unsigned *)bitmap_lock_buffer_for_read(hbmp);
    if (f && base && top && hubs) {
        if (all) {
            tp_reel_rect(f, pitch, base, top, hubs, hpx, hmod, tint_hub, TP_TOP_X, TP_TOP_Y, TP_TOP_X + TP_TOP_W,
                         TP_TOP_Y + TP_TOP_H);
            tp_dirty(TP_TOP_X, TP_TOP_Y, TP_TOP_X + TP_TOP_W, TP_TOP_Y + TP_TOP_H);
        } else {
            for (k = 0; k < 2; ++k) {
                int hx = (k ? TP_REEL_X1 : TP_REEL_X0) - hpx / 2, hy = TP_REEL_Y - hpx / 2;
                tp_reel_rect(f, pitch, base, top, hubs, hpx, hmod, tint_hub, hx, hy, hx + hpx, hy + hpx);
                tp_dirty(hx, hy, hx + hpx, hy + hpx);
            }
        }
    }
    if (base) bitmap_unlock_buffer(tp.base);
    if (top) bitmap_unlock_buffer(tbmp);
    if (hubs) bitmap_unlock_buffer(hbmp);
}

/* The thin shade right below an ink on the cover: the other ink. */
static unsigned tp_shade(unsigned ink) {
    return 0xff000000u | theme_rgb[TP_THEMES + (tp_luma(ink) < 128 ? 0 : 1)][C_BAND];
}

/* The printed play / pause mark, the repeat arrow and the close screw (pressed: its darker, turned sprite): the band restored under them, the sprite over it. */
static void tp_marks(unsigned which) { /* which: bit 0 the play / pause mark, 1 the repeat arrow, 2 the close screw */
    unsigned *f = tp.frame;
    const unsigned *base = (const unsigned *)bitmap_lock_buffer_for_read(tp.base),
                   *m = (const unsigned *)bitmap_lock_buffer_for_read(tp.marks),
                   *sc = (const unsigned *)bitmap_lock_buffer_for_read(tp.screw);
    int i, u, v;
    if (f && base && m && sc) {
        if (tp.cover && (which & 3)) {
            unsigned col = tp.mark_ink;
            int py = tp.repeat ? TP_PLAY_Y : TP_PLAY_CENTER_Y;
            for (u = 0; u < TP_MARK_PX; ++u)
                for (v = TP_PLAY_Y; v < TP_REPEAT_Y + TP_MARK_PX; ++v)
                    *tp_pix(f, FRAME_W, TP_PLAY_X + u, v) = *tp_pix((unsigned *)base, FRAME_W, TP_PLAY_X + u, v);
            for (i = 0; i < (tp.repeat ? 2 : 1); ++i) {
                int my = i ? TP_REPEAT_Y : py, cell = i ? 2 : tp.playing ? 0 : 1;
                int shade;
                for (shade = 1; shade >= 0; --shade)
                    for (u = 0; u < TP_MARK_PX - shade; ++u)
                        for (v = 0; v < TP_MARK_PX - shade; ++v) {
                            unsigned a = tp_sprite(m, TP_MARK_PX, cell, u, v) >> 24;
                            unsigned *p = tp_pix(f, FRAME_W, TP_PLAY_X + u + shade, my + v + shade);
                            if (a) *p = shade ? m1_mix(*p, tp_shade(col), a / 2) : m1_mix(*p, col, a);
                        }
            }
            tp_dirty(TP_PLAY_X, TP_PLAY_Y, TP_PLAY_X + TP_MARK_PX, TP_REPEAT_Y + TP_MARK_PX);
            which &= ~3u;
        }
        for (i = 0; i < 3; ++i) {
            int mx = i == 2 ? TP_SCREW_X
                     : i    ? TP_REPEAT_X
                            : TP_PLAY_X,
                my = i == 2 ? TP_SCREW_Y
                     : i    ? TP_REPEAT_Y
                            : TP_PLAY_Y,
                cell = i            ? 2
                       : tp.playing ? 0
                                    : 1;
            if (!(which >> i & 1)) continue;
            for (u = 0; u < TP_MARK_PX; ++u)
                for (v = 0; v < TP_MARK_PX; ++v) {
                    unsigned *p = tp_pix(f, FRAME_W, mx + u, my + v),
                             s = (i == 1 && !tp.repeat) || (i == 2 && !tp.pressed)
                                     ? 0
                                     : (i == 2 ? tp_sprite(sc, TP_MARK_PX, 0, u, v)
                                               : tp_sprite(m, TP_MARK_PX, cell, u, v));
                    *p = *tp_pix((unsigned *)base, FRAME_W, mx + u, my + v);
                    if (s >> 24) *p = m1_mix(*p, s, s >> 24);
                }
            tp_dirty(mx, my, mx + TP_MARK_PX, my + TP_MARK_PX);
        }
    }
    if (base) bitmap_unlock_buffer(tp.base);
    if (m) bitmap_unlock_buffer(tp.marks);
    if (sc) bitmap_unlock_buffer(tp.screw);
}

/* ---------------------------------------------------------------------------
 * Text: the font's glyph alpha, blended in turned (the paint has the canvas, so the font)
 */
static int tp_adv(void *font, unsigned size, unsigned ch) {
    tp_glyph g;
    return font_get_glyph(font, ch, size, &g) ? 4 : g.advance + 1;
}

static int tp_width(void *font, unsigned size, const unsigned *s, int len) {
    int i, w = 0;
    for (i = 0; i < len; ++i) w += tp_adv(font, size, s[i]);
    return w;
}

/* One field: its rectangle restored from the shell, then the text of the field at its place, cut with an ellipsis to its room, the glyphs clipped to the rectangle. */
static void tp_field(unsigned *f, const unsigned *base, void *font, int id, const char *utf8, unsigned px) {
    const struct field *fd = tp.cover ? &style_fields[id] : &fields[id];
    unsigned wide[64], n = 0, i;
    int x, y, w, ascent, pass, off = id <= F_ALBUM ? tp.off : 0, soft = m1_abs(off) < 16 ? m1_abs(off) : 16;
    short vm[4];
    tp_glyph g;
    if (!px) px = fd->px;
    for (x = fd->x0; x < fd->x1; ++x)
        for (y = fd->y0; y < fd->y1; ++y) *tp_pix(f, FRAME_W, x, y) = *tp_pix((unsigned *)base, FRAME_W, x, y);
    tp_dirty(fd->x0, fd->y0, fd->x1, fd->y1);
    while (utf8[n] && n < 255) ++n;
    if (!n) return;
    if (id == F_BADGE) { /* the sticker under its text (the field's rectangle is the picture's) */
        const unsigned *s = (const unsigned *)bitmap_lock_buffer_for_read(tp.sticker);
        if (!s) return;
        for (x = 0; x < TP_BADGE_W; ++x)
            for (y = 0; y < TP_BADGE_H; ++y) {
                unsigned c = s[x * TP_BADGE_H + (TP_BADGE_H - 1 - y)], *p = tp_pix(f, FRAME_W, fd->x0 + x, fd->y0 + y);
                if (c >> 24) *p = m1_mix(*p, c, c >> 24);
            }
        bitmap_unlock_buffer(tp.sticker);
    }
    tk_utf8_to_utf16_ex(utf8, n, wide, 63);
    wide[63] = 0;
    for (n = 0; wide[n]; ++n) {
    }
    w = tp_width(font, px, wide, (int)n);
    if (w > fd->room) {
        int ell = tp_adv(font, px, ELLIPSIS), keep = 0;
        for (w = 0, i = 0; i < n && w + tp_adv(font, px, wide[i]) + ell <= fd->room; ++i)
            w += tp_adv(font, px, wide[i]);
        keep = (int)i;
        wide[keep] = ELLIPSIS, n = (unsigned)keep + 1, w += ell;
    }
    x = fd->anchor == 'r' ? fd->x - w : fd->anchor == 'm' ? fd->x - w / 2 : fd->x;
    y = fd->y - ((int)px + 1) / 2;
    font_get_vmetrics(vm, font, px);
    ascent = vm[0];
    /* passes below 0: the shade of the A on the cover */
    for (pass = id == F_BIG && tp.cover ? -2 : 0; pass <= fd->bold; ++pass) {
        int shade = pass < 0, pen = x + (shade ? pass + 3 : pass) + off;
        for (i = 0; i < n; pen += tp_adv(font, px, wide[i++])) {
            int r, c;
            if (font_get_glyph(font, wide[i], px, &g) || !g.data || g.format != GLYPH_FORMAT_ALPHA) continue;
            for (r = 0; r < g.h; ++r)
                for (c = 0; c < g.w; ++c) {
                    unsigned a = g.data[r * g.w + c];
                    int gx = pen + g.x + c, gy = y + g.y + ascent + r + shade;
                    if (a && gx >= fd->x0 && gx < fd->x1 && gy >= fd->y0 && gy < fd->y1) {
                        int edge = off < 0 ? gx - fd->x0 + 1 : fd->x1 - gx; /* (text on the move fades out there) */
                        if (edge < soft) a = a * (unsigned)edge / (unsigned)soft;
                        unsigned *p = tp_pix(f, FRAME_W, gx, gy);
                        unsigned col = tp.cover ? tp.style_ink[fd->rgb] : theme_rgb[tp.theme][fd->rgb];
                        *p = shade ? m1_mix(*p, tp_shade(col), a / 2) : m1_mix(*p, col, a);
                    }
                }
        }
    }
}

/* "VOL 42 | FLAC | 21:07 | 60%": 12 px if it fits STATUS_W, else 11; the clock goes first, then the format. */
static void tp_status(void *font, char *out, unsigned size, unsigned *px) {
    char batt[8], parts[3][24];
    unsigned wide[64], p, form, n;
    snprintf(batt, sizeof batt, "%s%d%%", tp.charging ? "+" : "", tp.batt < 0 ? 0 : tp.batt);
    snprintf(parts[0], sizeof parts[0], "VOL %d", tp.vol);
    snprintf(parts[1], sizeof parts[1], "%s", tp.fmt);
    snprintf(parts[2], sizeof parts[2], "%02d:%02d", tp.hh, tp.mm);
    for (p = 12;; p = 11)
        for (form = 0; form < 3; ++form) {
            if (tp.batt < 0)
                snprintf(out, size, "VOL %d", tp.vol);
            else if (form == 0)
                snprintf(out, size, "%s%s%s%s%s%s%s", parts[0], tp.fmt[0] ? " | " : "", tp.fmt, " | ", parts[2], " | ",
                         batt);
            else if (form == 1)
                snprintf(out, size, "%s%s%s | %s", parts[0], tp.fmt[0] ? " | " : "", tp.fmt, batt);
            else
                snprintf(out, size, "%s | %s", parts[0], batt);
            for (n = 0; out[n]; ++n) wide[n] = (unsigned char)out[n]; /* ASCII only */
            if (tp_width(font, p, wide, (int)n) <= STATUS_W || (p == 11 && form == 2)) {
                *px = p;
                return;
            }
        }
}

static void tp_draw_text(void) {
    unsigned *f = tp.frame;
    const unsigned *base;
    void *fm, *font;
    int i;
    if (!tp.pending || !f || !tp.base) return;
    fm = font_manager();
    font = fm ? font_manager_get_font(fm, "default", 0) : (void *)0;
    base = font ? (const unsigned *)bitmap_lock_buffer_for_read(tp.base) : (const unsigned *)0;
    if (base) {
        char line[64];
        unsigned px;
        for (i = 0; i < F_N; ++i) {
            if (!(tp.pending >> i & 1)) continue;
            switch (i) {
            case F_TITLE:
                tp_field(f, base, font, i, tp.title, 0);
                break;
            case F_ARTIST:
                tp_field(f, base, font, i, tp.artist, 0);
                break;
            case F_ALBUM:
                tp_field(f, base, font, i, tp.album, 0);
                break;
            case F_TIMES:
                tp_field(f, base, font, i, tp.times, 0);
                break;
            case F_BIG:
                tp_field(f, base, font, i, "A", 0);
                break;
            case F_MODEL:
                tp_field(f, base, font, i,
                         tp.cover ? (tp.badge && tp.sticker ? "" : cover_model[tp.theme]) : theme_model[tp.theme], 0);
                break;
            case F_SPEC:
                tp_field(f, base, font, i, theme_spec[tp.theme], 0);
                break;
            case F_BADGE:
                if (!tp.cover || (tp.badge && tp.sticker))
                    tp_field(f, base, font, i, tp.sticker ? badge_text[tp.badge] : "", 0);
                break;
            default:
                tp_status(font, line, sizeof line, &px);
                tp_field(f, base, font, i, line, px);
            }
        }
        tp.pending = 0;
        bitmap_unlock_buffer(tp.base);
    }
}

/* ---------------------------------------------------------------------------
 * What the page shows: the player, the status bar and the clock, looked at on the timer
 */
static int tp_battery(int *charging) {
    void *bar = *(void **)SYSTEM_BAR, *pg, *img;
    const char *name;
    *charging = 0;
    pg = bar ? widget_lookup(bar, "pgbar_battery", 1) : (void *)0;
    if (!pg) return -1;
    img = widget_lookup(bar, "img_battery", 1);
    name = img ? widget_get_prop_str(img, "image", "") : "";
    *charging = name && !strcmp(name, "bar_charge");
    return widget_get_prop_int(pg, "value", 0);
}

static int tp_volume(void) { /* the status bar's label_volume text, read only (never set) */
    void *bar = *(void **)SYSTEM_BAR, *lab = bar ? widget_lookup(bar, "label_volume", 1) : (void *)0;
    char buf[16];
    int v = 0, i;
    if (!lab) return 0;
    buf[0] = 0;
    m1_text_utf8(lab, buf, sizeof buf);
    for (i = 0; buf[i] >= '0' && buf[i] <= '9' && i < 4; ++i) v = v * 10 + buf[i] - '0';
    return v;
}

static void tp_copy(char *dst, unsigned size, const char *s) {
    unsigned n = 0;
    while (s[n] && n + 1 < size) dst[n] = s[n], ++n;
    while (n && ((unsigned char)s[n] & 0xc0) == 0x80 && s[n]) --n; /* a cut never leaves half a UTF-8 character */
    dst[n] = 0;
}

static void tp_format(
    char *out,
    const char *path) { /* the file extension, upper case, at most 4 characters: what the track's information gives */
    unsigned n = 0, dot = 0, i, k = 0;
    out[0] = 0;
    if (path[0] == 'h' && path[1] == 't' && path[2] == 't' && path[3] == 'p')
        return; /* a stream's address (Subsonic's stream.view) has no file format in it */
    while (path[n]) {
        if (path[n] == '.') dot = n + 1;
        if (path[n] == '/') dot = 0;
        ++n;
    }
    for (i = dot; dot && path[i] && k < 4; ++i)
        out[k++] = path[i] >= 'a' && path[i] <= 'z' ? (char)(path[i] - 32) : path[i];
    out[k] = 0;
}

/* The playing stream's quality: the status line's text ("FLAC 24/96", "MP3 320", "DSD64"; the file's extension alone when the player's information is not used), the tape an
 * automatic theme shows (lossy Normal, lossless Chrome, hi-res and DSD Metal) and the sticker (1 HI-RES, 2 DSD). `look` asks the player (mclGetInfo: a mutex and a copy);
 * without it, or while the player has no stream (no rate, no name), everything follows the extension. Lossless is by the codec's name as stock's get_hrflag spells it, or by
 * the extension; hi-res is get_hrflag's rule (over 48 kHz, or 24 bit from 44.1 kHz), DSD is 1 bit. rate / bits / name tell one stream from the next (-1, -1, 0: the extension). */
struct tp_q {
    int theme, badge, rate, bits, br, pos, len; /* pos, len: the record's position and length (0 without a record) */
    unsigned name;
    char fmt[24];
};

static int tp_lossless(const char *s) {
    static const char names[] = "FLAC\0ALAC\0WAV\0APE\0AIFF\0AIF\0DSD\0DSF\0DFF\0ISO\0WV\0";
    const char *n = names;
    while (*n) {
        if (!strcmp(n, s)) return 1;
        while (*n++) {
        }
    }
    return 0;
}

int tape_lossless(const char *fmt) { return tp_lossless(fmt); }

static void tp_quality(void *t, int look, struct tp_q *q);

/* The sticker for another page (Now Playing's information page): 0 none, 1 HI-RES, 2 DSD, by the same rule as the cassette's. */
int tape_badge(void *rec) {
    struct tp_q q;
    tp_quality(rec, 1, &q);
    return q.badge;
}

static void tp_quality(void *t, int look, struct tp_q *q) {
    int in[PLAYINFO_SIZE / 4], rate, bits, kbps, ok, dsd, lossless, hires;
    char ext[8], *codec = (char *)in + PLAYINFO_FMT;
    const char *name;
    memset(in, 0, sizeof in);
    if (t && look) mclGetInfo(in);
    q->pos = in[PLAYINFO_POS / 4], q->len = in[PLAYINFO_LEN / 4];
    codec[PLAYINFO_BITS - PLAYINFO_FMT - 1] = 0;
    rate = in[PLAYINFO_RATE / 4], bits = in[PLAYINFO_BITS / 4], kbps = in[PLAYINFO_BITRATE / 4] / 1000;
    ok = rate > 0 && codec[0];
    tp_format(ext, t ? cc_str(t, REC_PATH) : "");
    name = ext[0] ? ext : codec;
    dsd = ok ? bits == 1 : !strcmp(ext, "DSF") || !strcmp(ext, "DFF");
    lossless = dsd || tp_lossless(ext) || (ok && tp_lossless(codec));
    hires = ok && lossless && !dsd && (rate > 48000 || (bits >= 24 && rate >= 44100));
    q->theme = dsd || hires ? 2 : lossless;
    q->badge = dsd ? 2 : hires;
    q->rate = ok ? rate : -1, q->bits = ok ? bits : -1, q->name = ok ? cc_fnv(FNV_SEED, codec) : 0;
    q->br = ok ? in[PLAYINFO_BITRATE / 4] : 0;
    if (ok && dsd && rate >= 32 * 44100)
        snprintf(q->fmt, sizeof q->fmt, "DSD%d", (rate + 22050) / 44100);
    else if (ok && lossless && !dsd && rate % 1000 / 100)
        snprintf(q->fmt, sizeof q->fmt, "%s %d/%d.%d", name, bits, rate / 1000, rate % 1000 / 100);
    else if (ok && lossless && !dsd)
        snprintf(q->fmt, sizeof q->fmt, "%s %d/%d", name, bits, rate / 1000);
    else if (ok && !lossless && kbps > 0)
        snprintf(q->fmt, sizeof q->fmt, "%s %d", name, kbps);
    else
        snprintf(q->fmt, sizeof q->fmt, "%s", name);
}

/* The theme's three pictures (the shell with its grain and knurl, the hubs, the marks) in place of the ones shown, and the shell copied into the frame: 1, or 0 with nothing
 * changed (a picture missing or of another size, no memory). The page then draws everything again. */
static int tp_theme_load(int theme) {
    char name[32];
    void *b[3], **old[3] = {&tp.base, &tp.hubs, &tp.marks};
    const unsigned *s = (const unsigned *)0;
    int i;
    snprintf(name, sizeof name, "tape_shell_%s", theme_name[theme]);
    b[0] = m1_asset_rgba(tp.win, name, TP_H, TP_W, 0);
    snprintf(name, sizeof name, "tape_hubs_%s", theme_name[theme]);
    b[1] = m1_asset_rgba(tp.win, name, TP_HUB_PX, TP_HUB_PX * TP_SPRITES, 0);
    snprintf(name, sizeof name, "tape_marks_%s", theme_name[theme]);
    b[2] = m1_asset_rgba(tp.win, name, TP_MARK_PX, TP_MARK_PX * 3, 0);
    if (b[0] && b[1] && b[2] && tp.frame) {
        tp_finish(b[0]);
        tp.due = tp.cover != 0;
        s = (const unsigned *)bitmap_lock_buffer_for_read(b[0]);
        if (s) {
            memcpy(tp.frame, s, (unsigned)TP_H * TP_W * 4);
            bitmap_unlock_buffer(b[0]);
        }
    }
    for (i = 0; i < 3; ++i) {
        void *drop = s ? *old[i] : b[i];
        if (s) *old[i] = b[i];
        if (drop) bitmap_destroy(drop);
    }
    if (s) tp.theme = theme;
    return s != (const unsigned *)0;
}

static void tp_mat_load(int shell_light) {
    const char *name = shell_light ? "tape_mat_clear_l" : "tape_mat_clear_d";
    void *m;
    if (tp.mat && tp.mat_loaded == shell_light) return;
    m = m1_asset_rgba(tp.win, name, TP_H, TP_W, 0);
    if (m) {
        if (tp.mat) bitmap_destroy(tp.mat);
        tp.mat = m;
        tp.mat_loaded = shell_light;
    }
}

/* The playing track's cover (np_art_load) on the label; first: a new track. A cover that may still come leaves the last track's, so no paper shows between two covers; a
 * track without one brings the theme's paper back. 1: the shell is loaded again, 2: another cover on the label, 0: nothing changed. */
static int tp_cover(void *t, int first) {
    static const unsigned char at[4] = {0, 1, 2, 4}; /* (4: opaque) */
    unsigned px[TP_WASH_N * TP_WASH_N], h = FNV_SEED, i, was = tp.cover;
    unsigned *src;
    tp.cover_t = time_now_ms() + NP_ART_MS;
    if (!tp.pic || !tp.mat) return 0;
    src = (unsigned *)calloc(ART_SIZE * ART_SIZE, 4);
    if (src && np_art_load(&tp.art, tp.win, t, first, ART_SIZE, src)) {
        cc_box((const unsigned char *)src, ART_SIZE, ART_SIZE, ART_SIZE * 4, at, TP_WASH_N, px);
        for (i = 0; i < TP_WASH_N * TP_WASH_N; ++i) h = (h ^ px[i]) * FNV_PRIME;
        h |= !h;
        if (h != was) {
            cc_box((const unsigned char *)src, ART_SIZE, ART_SIZE, ART_SIZE * 4, at, TP_STAMP_SZ, tp.pic);
            tp_strip_scale((const unsigned char *)src, ART_SIZE * 4, at, ART_SIZE);
        }
        free(src);
        if (h == was) return 0; /* the album's next track */
        tp.cover = h;
        tp_cover_mode();
        tp_mat_load(tp.shell_light);
        tp.tint = tp_cover_hue(px);
        tp_style_inks(tp.tint);
        tp_blur(px, tp.style_light);
        tp_strip_inks();
        tp.hd_settle = NP_ART_SETTLE, tp.hd_fkey = 0, tp.hd_t = time_now_ms() + NP_ART_MS;
        tp.due = 1;
        return 2;
    }
    if (src) free(src);
    if (!was || (t && tp.art.settle > 0)) return 0;
    tp.cover = 0;
    tp.hd_settle = 0;
    if (tp.first_done && tp.resumed && !tp.deck) {
        if (tp.swap_theme < 0) tp.swap_theme = tp.theme;
        return 0;
    }
    if (tp_theme_load(tp.theme)) return 1;
    tp.cover = was; /* no memory: the cover stays */
    return 0;
}

/* The strip from demo's full-resolution /tmp cover once that is parsed, in place of the ART_SIZE one. 1: the strip is drawn again, without the reels, the A and the marks. */
static int tp_hd_poll(void *t, unsigned now) {
    int busy = 0;
    const char *path, *track;
    unsigned k, *p;
    const unsigned *mat;
    int x;
    if (!tp.cover || !t || tp.hd_settle <= 0 || (int)(now - tp.hd_t) < 0) return 0;
    tp.hd_t = now + NP_ART_MS;
    path = np_cover_file(&busy);
    if (busy) return 0;
    track = cc_str(t, REC_PATH);
    if (!path || !np_cover_parsed(track)) {
        --tp.hd_settle;
        return 0;
    }
    k = np_file_key(path);
    --tp.hd_settle;
    if (!k || k == tp.hd_fkey) return 0;
    tp.hd_fkey = k;
    tp.hd_settle = 0;
    if (!tp_load_hd(path)) return 0;
    tp_strip_inks();
    p = (unsigned *)bitmap_lock_buffer_for_write(tp.base);
    mat = (const unsigned *)bitmap_lock_buffer_for_read(tp.mat);
    if (p && mat) {
        tp_label(p, mat, TP_PRINT_Y0, TP_PRINT_Y1);
        for (x = TP_SLABEL_X0; x < TP_SLABEL_X1; ++x)
            memcpy(tp_pix(tp.frame, FRAME_W, x, TP_PRINT_Y1 - 1), tp_pix(p, FRAME_W, x, TP_PRINT_Y1 - 1), STRIP_H * 4);
        tp_dirty(TP_SLABEL_X0, TP_PRINT_Y0, TP_SLABEL_X1, TP_PRINT_Y1);
    }
    if (p) bitmap_unlock_buffer(tp.base);
    if (mat) bitmap_unlock_buffer(tp.mat);
    return 1;
}

/* The quality looked at again: the status line's format, the sticker and, with the automatic theme, the tape. After a change of track (tp.t_key) the page holds the last track
 * (tp_update shows its texts, time, format, sticker and tape) until the player's record is the new track's, and then all of the new track comes at once. The player is asked at
 * every look meanwhile. The record is the new track's when it has a stream (rate, name), a length, and that length is not the last track's (tp.r_len) or its position is below the
 * last track's (tp.r_pos): the player updates the whole record every 200 ms and a change of track zeroes the position and length first, so a record with no length is not yet
 * and one with the old length and a later position is the last track's arriving late. TP_INFO_MS is the fallback (equal lengths, a pause, a player that says nothing): the record
 * is taken as it is. A VBR file's bit rate is the one of the first look (the rate is not part of what tells streams apart); while the record is word for word the one read when
 * the track changed (tp.unsure) it may be the last track's, so the bit rate is compared too and the first record that differs is the track's (not needed once the length or
 * position has told). `hold`: the texts of the new track are not shown yet, so nothing changes until the record is ready. 1: the theme changed, everything is to be drawn again. */
static int tp_look(void *t, unsigned now, int hold) {
    struct tp_q q;
    int look = !tp.t_key;
    if (tp.t_key) {
        tp_quality(t, 1, &q);
        if (now - tp.t_key >= TP_INFO_MS)
            look = 1;
        else if (q.rate > 0 && q.len > 0 && (q.len != tp.r_len || q.pos < tp.r_pos))
            look = 1, tp.unsure = 0;
        if (look)
            tp.t_key = 0;
        else if (hold)
            return 0;
    } else
        tp_quality(t, 1, &q);
    if (look && q.len > 0) tp.r_pos = q.pos, tp.r_len = q.len;
    if (!look) tp_quality(t, 0, &q), q.rate = -3;
    if (q.rate == tp.q_rate && q.bits == tp.q_bits && q.name == tp.q_name && (!tp.unsure || q.br == tp.q_br)) return 0;
    if (look && (q.rate != tp.o_rate || q.bits != tp.o_bits || q.name != tp.o_name || q.br != tp.o_br)) tp.unsure = 0;
    tp.q_rate = q.rate, tp.q_bits = q.bits, tp.q_name = q.name, tp.q_br = q.br;
    if (strcmp(tp.fmt, q.fmt)) {
        snprintf(tp.fmt, sizeof tp.fmt, "%s", q.fmt);
        tp.pending |= 1u << F_STATUS;
    }
    if (!look) return 0;
    if (q.badge != tp.badge) tp.badge = q.badge, tp.pending |= 1u << F_BADGE | (tp.cover ? 1u << F_MODEL : 0u);
    if (tp.automatic && t && q.theme != tp.theme && q.theme != tp.tried) {
        if (tp.first_done && tp.resumed && !tp.deck && tp.swap_theme < 0) {
            tp.swap_theme = q.theme;
            return 0;
        }
        if (tp_theme_load(q.theme)) return 1;
        tp.tried = q.theme; /* no memory, a picture gone: the tape shown stays for this track */
    }
    return 0;
}

static unsigned tp_track_key(void *t) {
    unsigned h = cc_fnv(cc_fnv(cc_fnv(FNV_SEED, cc_str(t, REC_PATH)), cc_str(t, REC_TITLE)), cc_str(t, REC_NAME));
    return h | !h;
}

/* The packs' radii in 1/16 px at pos / len: r_supply^2 + r_takeup^2 = 66^2 + 16^2, the take-up's area growing in step. */
__attribute__((noinline)) void tp_radii(int pos, int len, int *rs, int *rt) {
    unsigned p = len > 0 ? (unsigned)pos * 65536u / (unsigned)len : 0, take2; /* pos <= len <= 65535: fits 32 bits */
    if (p > 65536u) p = 65536u;
    take2 =
        TP_PACK_MIN * TP_PACK_MIN * 256u + (unsigned)((TP_PACK_MAX * TP_PACK_MAX - TP_PACK_MIN * TP_PACK_MIN) * p >> 8);
    *rt = (int)m1_isqrt(take2);
    *rs = (int)m1_isqrt((TP_PACK_MAX * TP_PACK_MAX + TP_PACK_MIN * TP_PACK_MIN) * 256u - take2);
}

/* The reels turned by adv (1/16 degree x 1/16 px of radius; below 0 backwards): 1 when a hub shows another frame. While a swipe turns them a step stays under half the ring's
 * 60 degrees, so they never seem to turn the other way. */
static int tp_turn(int adv) {
    int k, hubs = 0;
    for (k = 0; k < 2; ++k) {
        int r = k ? tp.rt : tp.rs, step = adv / (r > 0 ? r : 1);
        if (tp.sw) step = step > 400 ? 400 : step < -400 ? -400 : step;
        tp.ang[k] = (unsigned)(tp.ang[k] + 1920 * 2 - step) % 1920u; /* the 120 degree cycle of the 3-spoke drive */
        if ((int)(tp.ang[k] / 80) != tp.hub[k]) tp.hub[k] = (int)(tp.ang[k] / 80), hubs = 1;
    }
    return hubs;
}

/* The new track's text (or, when none came, the old one's) comes in from the other side. */
static void tp_arrive(void) { tp.sw = SW_IN, tp.off = tp.dir * TP_SLIDE, tp.sw_t = time_now_ms(); }

static void tp_deck_start(int kind, int start_now);

/* One look at everything: updates the state, draws reels, marks and rotated text into the frame, and invalidates. */
static int tp_update(int force) {
    void *t = cc_playing();
    int pos = 0, len = 0, charging, batt, vol, playing = mclGetPlayStatus() == 2, mode = mclGetPlayMode(),
        repeat = mode == MODE_REPEAT_ONE || mode == MODE_REPEAT_ALL;
    int rs, rt, k, all = 0, hubs = 0, marks = 0, held = 0, came = 0,
                   wash = tp.due; /* the last look read a cover: its wash is this look's */
    unsigned *staging_old = (unsigned *)0;
    unsigned key = t ? tp_track_key(t) : 0, now = time_now_ms(), dt = now - tp.t_last;
    long secs = time((long *)0);
    const int *tm = secs > 1577836800L ? localtime(&secs) : (const int *)0;
    int hh = tm ? tm[2] : 0, mm = tm ? tm[1] : 0;
    if (force) tp.key = ~0u, tp.rs = -1;
    if (!tp.t_last || dt > 250)
        dt = tp.t_last ? 250 : 0; /* the first look turns nothing; a stalled loop never jumps the reels */
    tp.t_last = now | !now;
    if (!t || get_playtimeandlength(&pos, &len) != 1 || len <= 0) pos = len = 0;
    if (pos < 0) pos = 0;
    if (pos > len) pos = len;
    if (len > 65535) len = 65535, pos = pos > len ? len : pos;
    /* Another track than the one the quality is for (tp.q_key, not the track shown: a full redraw forgets tp.key and is no change, and a held track that is left for the one
     * shown again is a change, which ends its wait): the page's first look asks the player at once, a change waits (and holds the page, below), unless it is the same file as
     * the track shown (the next track of a CUE image, or the shown track itself come back: the same stream). Either way the record as it is now may be the last track's (the
     * page may open, or come back to the front, right after a change), so it is kept to tell this track's from. Its position and length are not taken here: the record may
     * already be the new track's, and the ones to compare with are the last track's (tp.r_pos, tp.r_len: tp_look keeps them while nothing is held). The file compared is the
     * one of the track shown (tp.p_hash), not of a track skipped while held. */
    if (key != tp.q_key || !tp.q_seen) {
        struct tp_q q;
        unsigned file = t ? cc_fnv(FNV_SEED, cc_str(t, REC_PATH)) | 1u : 0;
        tp.t_key = tp.q_seen && file && tp.p_hash && file != tp.p_hash ? now | !now : 0;
        tp.q_rate = -2, tp.tried = -1;
        tp_quality(t, 1, &q);
        tp.o_rate = q.rate, tp.o_bits = q.bits, tp.o_name = q.name, tp.o_br = q.br;
        tp.unsure = 1, tp.q_key = key, tp.q_seen = 1;
    }
    /* A change of track while a track plays is one event: the texts, the position, the format, the sticker and the tape stay as they were until the player's record is the new
     * track's, and all change in that update (tp_look). Not held: the first look, a full redraw, the same file, nothing playing. */
    k = tp_look(t, now, key != tp.key && t && !force);
    held = key != tp.key && t && !force && tp.t_key;
    if (key != tp.key && !held) {
        const char *s;
        tp.key = key;
        tp.under_t = 0;
        tp.p_hash = t ? cc_fnv(FNV_SEED, cc_str(t, REC_PATH)) | 1u : 0;
        s = t ? cc_str(t, REC_TITLE) : "";
        if (t && !*s) s = cc_str(t, REC_NAME);
        tp_copy(tp.title, sizeof tp.title, t ? s : TR("Not Playing"));
        tp_copy(tp.artist, sizeof tp.artist, t ? cc_str(t, REC_ARTIST) : "");
        tp_copy(tp.album, sizeof tp.album, t ? cc_str(t, REC_ALBUM) : "");
        tp.pending |= 1u << F_TITLE | 1u << F_ARTIST | 1u << F_ALBUM | 1u << F_STATUS;
        tp.pos = -1;
        k |= tp_cover(t, 1);
        came = 1;
    } else if (held)
        pos = tp.pos, len = tp.len; /* the time and the packs stay too (the hubs go on turning) */
    else if (tp.art.settle > 0 && (int)(now - tp.cover_t) >= 0) {
        tp.cover_t = now + NP_ART_MS;
        if (np_art_settle(&tp.art, t) || tp.art.settle <= 0) k |= tp_cover(t, 0);
    }
    /* Look 1 read a new cover: return so Look 2 stages the washed cassette into tp.next before ejecting (bounds per-tick work). */
    if (!force && tp.due && !wash && !(k & 1)) return tp_flush();
    /* Stage a cover or Auto-tape change into tp.next BEFORE ejecting the old cassette, so the top-of-swap switch is 0 ms. */
    if (!force && tp.first_done && tp.resumed && !tp.deck && !tp.next && (wash || tp.swap_theme >= 0)) {
        unsigned *nf = (unsigned *)calloc((unsigned)TP_H * TP_W, 4);
        int loaded = 0;
        if (nf) {
            staging_old = tp.frame;
            tp.frame = nf;
        }
        if (tp.swap_theme >= 0) {
            int th = tp.swap_theme;
            tp.swap_theme = -1;
            if (tp_theme_load(th))
                loaded = 1, k |= 1;
            else if (th != tp.theme)
                tp.tried = th;
        }
        if (staging_old && !loaded && !tp.due) {
            /* Nothing actually swapped (e.g. missing tape shell): update text/badge in place instead of ejecting. */
            free(nf);
            tp.frame = staging_old;
            staging_old = (unsigned *)0;
        } else if (staging_old) {
            k |= 1;
        }
    } else if (tp.swap_theme >= 0) {
        int th = tp.swap_theme;
        tp.swap_theme = -1;
        if (tp_theme_load(th))
            k |= 1;
        else if (th != tp.theme)
            tp.tried = th;
    }
    if (!held && !tp.due && !staging_old && tp_hd_poll(t, now))
        all = marks = 1, tp.pending |= 1u << F_BIG | 1u << F_ALBUM | 1u << F_TIMES;
    if (came && tp.sw == SW_OUT && !staging_old) tp_arrive();
    if (wash) k |= 2;
    if (k) { /* another cover or another tape: the frame is the new shell, everything on it is drawn again */
        if (tp.due) tp_wash(tp.base), tp.due = 0;
        force = 1;
        tp.rs = -1;
        if (!staging_old) tp_dirty(0, 0, TP_W, TP_H);
    }
    if (pos != tp.pos || len != tp.len) {
        tp.pos = pos, tp.len = len;
        snprintf(tp.times, sizeof tp.times, "%d:%02d  -%d:%02d", pos / 60, pos % 60, (len - pos) / 60,
                 (len - pos) % 60);
        tp.pending |= 1u << F_TIMES;
    }
    batt = tp_battery(&charging);
    vol = tp_volume();
    if (batt != tp.batt || charging != tp.charging || vol != tp.vol || hh != tp.hh || mm != tp.mm) {
        tp.batt = batt, tp.charging = charging, tp.vol = vol, tp.hh = hh, tp.mm = mm;
        tp.pending |= 1u << F_STATUS;
    }
    if (force) tp.pending = (1u << F_N) - 1, marks = 1;
    if (playing != tp.playing || repeat != tp.repeat) tp.playing = playing, tp.repeat = repeat, marks = 1;
    tp_radii(pos, len, &rs, &rt);
    if (tp.rs < 0 || rs - tp.rs >= 4 || tp.rs - rs >= 4 || rt - tp.rt >= 4 || tp.rt - rt >= 4)
        tp.rs = rs, tp.rt = rt, all = 1;
    if (playing && !tp.sw && !staging_old) {
        int adv = (int)dt * TP_SPIN_MS;
        if (tp.ramp_t) {
            unsigned r_ms = now - tp.ramp_t;
            if (r_ms >= TP_DECK_RAMP_MS)
                tp.ramp_t = 0;
            else
                adv = (int)(((unsigned)adv * r_ms / TP_DECK_RAMP_MS) * r_ms / TP_DECK_RAMP_MS);
        }
        hubs = tp_turn(adv);
    }
    if (all || hubs) tp_reels(all);
    if (marks) tp_marks(7);
    if (staging_old) tp.sw = SW_NONE, tp.off = 0; /* a swipe ends: the new cassette has its text in place */
    tp_draw_text();
    if (staging_old) {
        tp.next = staging_old;
        tp.lv.frame = tp.frame;
        tp.dx0 = tp.dy0 = tp.dx1 = tp.dy1 = 0;
        tp_deck_start(DK_SWAP, 0);
        return 1;
    }
    return tp_flush();
}

/* ---------------------------------------------------------------------------
 * The swipe to another track: the text follows the finger and leaves, the reels wind that way until the track is there (tp_update), its text comes in from the other side
 */
/* The text at `off`, the reels turned by adv: two rectangles, so the band between them is not painted. */
static void tp_shift(int off, int adv) {
    if (tp_turn(adv)) tp_reels(0), tp_flush();
    if (off == tp.off) return;
    tp.off = off;
    tp.pending |= 1u << F_TITLE | 1u << F_ARTIST | 1u << F_ALBUM;
    tp_draw_text();
    tp_flush();
}

/* What is left of `from` after t of ms, easing out. */
static int tp_ease(int from, int t, int ms) { return t >= ms ? 0 : from * (ms - t) / ms * (ms - t) / ms; }

static void tp_slide(unsigned now) {
    int t = (int)(now - tp.sw_t), dt = (int)(now - tp.sw_last), off = tp.off;
    if (tp.sw < SW_BACK) return;
    if (dt > 50) dt = 50;
    tp.sw_last = now;
    if (tp.sw == SW_BACK) {
        off = tp_ease(tp.sw_from, t, TP_BACK_MS);
        tp_shift(off, (tp.off - off) * TP_PULL_PX);
        if (t >= TP_BACK_MS) tp.sw = SW_NONE;
    } else if (tp.sw == SW_OUT) {
        off = tp_ease(tp.sw_from + tp.dir * TP_SLIDE, t, TP_OUT_MS) - tp.dir * TP_SLIDE;
        tp_shift(off, dt * TP_SPIN_MS * TP_WIND * tp.dir);
        if (t >= TP_WAIT_MS) tp_arrive();
    } else {
        int rest = t < TP_IN_MS ? TP_IN_MS - t : 0, play = tp.playing; /* the winding slows into the playing speed */
        off = tp_ease(tp.dir * TP_SLIDE, t, TP_IN_MS);
        tp_shift(off, dt * TP_SPIN_MS * (play * TP_IN_MS + (TP_WIND * tp.dir - play) * rest) / TP_IN_MS);
        if (!rest) tp.sw = SW_NONE;
    }
}

static void tp_let_go(void) { /* the finger's hold on the text ends: it goes back */
    if (tp.sw == SW_DRAG) tp.sw = SW_BACK, tp.sw_from = tp.off, tp.sw_t = tp.sw_last = time_now_ms();
}

static void tp_still(void) { /* nothing on the move, the text in its place */
    if (tp.sw) tp.sw = SW_NONE, tp_shift(0, 0);
}

static void tp_drag(int dx, int dy) {
    int off;
    if (tp.sw != SW_DRAG) {
        if (tp.sw == SW_OUT || m1_abs(dx) < TP_TAP_PX || 2 * m1_abs(dx) <= 3 * m1_abs(dy)) return;
        if (dx > 0 ? tp.sx < TP_PULL_X : tp.sx >= TP_HOME_X) return;
        if (!cc_playing() || mb_radio_active()) return; /* nothing to skip to */
        tp.sw = SW_DRAG;
    }
    off = dx > TP_TAP_PX ? dx - TP_TAP_PX : dx < -TP_TAP_PX ? dx + TP_TAP_PX : 0;
    if (off > TP_SLIDE) off = TP_SLIDE;
    if (off < -TP_SLIDE) off = -TP_SLIDE;
    tp_shift(off, (tp.off - off) * TP_PULL_PX);
}

/* ---------------------------------------------------------------------------
 * Sony Walkman cassette insert / eject / finger-drag slide (lvpix ox: >0 slides up, <0 slides down)
 */
static unsigned tp_bg_rgb(void) {
    unsigned c = tp.frame ? tp.frame[0] : 0xff111111u;
    return (c & 0xffu) << 16 | (c & 0xff00u) | (c >> 16 & 0xffu);
}

static void tp_bind_under(void) {
    tp.lv.under = lvh_under_pixels();
    lvh_under_bar(&tp.lv.under_bar_rgb, &tp.lv.under_bar);
}

/* Now Playing under the page shows the track of now: the frame it was left with is what a cassette pulled away uncovers. It takes the time Now Playing takes to come back, so
 * only when nothing moves (`force`: the cassette is about to go), and once demo has the track's cover. 1: drawn. */
static int tp_under_sync(int force) {
    unsigned now = time_now_ms();
    void *t = cc_playing();
    int r;
    if (tp.key == ~0u || tp.key == tp.under_key) {
        tp.under_t = 0;
        return 0;
    }
    if (!t) return 0;
    if (!tp.under_t) tp.under_t = now | !now;
    if (!force && now - tp.under_t < TP_UNDER_MS && !np_cover_parsed(cc_str(t, REC_PATH))) return 0;
    r = lvh_under_refresh();
    if (r) tp.under_key = tp.key, tp.under_t = 0;
    if (r <= 0) return 0;
    tp_bind_under();
    if (tp.t_last) {
        unsigned ts = time_now_ms();
        tp.t_last = ts | !ts; /* the reels do not jump */
    }
    return 1;
}

static void tp_deck_start(int kind, int start_now) {
    tp.deck = kind;
    tp.deck_started = start_now;
    tp.deck_t = start_now ? time_now_ms() : 0;
    tp.lv.bg = tp_bg_rgb();
    tp.lv.oy = 0;
    tp.lv.fade_from = (const unsigned *)0;
    tp.lv.fade_opa = 0;
    if (kind == DK_IN) {
        tp.lv.ox = -TP_DECK_DIST;
        tp.lv.show_under = 1;
        tp.lv.under_dim = 0;
    } else if (kind == DK_EJECT_CLOSE) {
        tp.lv.ox = 0;
        tp.lv.show_under = 0;
        tp.lv.under_dim = 0;
        tp.ramp_t = 0;
    } else if (kind == DK_SWAP) {
        tp.lv.ox = 0;
        tp.lv.show_under = 0;
        tp.lv.under_dim = 0;
        tp.lv.fade_from = tp.next;
        tp.lv.fade_opa = 0;
    }
    lvpix_dirty(0, 0, TP_H, TP_W);
}

static void tp_deck_snap(void) {
    int was = tp.deck;
    if (!was) return;
    tp.deck = DK_NONE;
    tp.deck_started = 0;
    tp.lv.ox = tp.lv.oy = 0;
    tp.lv.show_under = 0;
    tp.lv.under_dim = 0;
    tp.lv.fade_from = (const unsigned *)0;
    tp.lv.fade_opa = 0;
    if (was == DK_EJECT_CLOSE || was == DK_DRAG_OUT) {
        lvh_back();
        return;
    }
    if (was == DK_SWAP && tp.next) {
        free(tp.next);
        tp.next = (unsigned *)0;
    }
    lvpix_dirty(0, 0, TP_H, TP_W);
}

static int tp_deck_step(unsigned now) {
    unsigned dt;
    if (tp.deck == DK_DRAG) return 1;
    if (!tp.deck_started) {
        if (tp.deck == DK_EJECT_CLOSE && tp_under_sync(1)) now = time_now_ms();
        tp.deck_started = 1;
        tp.deck_t = now;
        lvpix_dirty(0, 0, TP_H, TP_W);
        return 1;
    }
    dt = now - tp.deck_t;
    if (tp.deck == DK_IN) {
        if (dt < TP_DECK_IN_MS) {
            unsigned u = dt * 256u / TP_DECK_IN_MS;
            unsigned sm = ((u * u >> 8) * (768u - 2u * u)) >> 8;
            unsigned p = (sm * 205u + u * 51u) >> 8;
            tp.lv.ox = (short)(-(int)(TP_DECK_DIST - (TP_DECK_DIST * p >> 8)));
            tp.lv.show_under = 1;
            tp.lv.under_dim = (unsigned char)((p * 176u) >> 8);
            lvpix_dirty(0, 0, TP_H, TP_W);
            return 1;
        }
        if (dt < TP_DECK_IN_MS + TP_DECK_BOUNCE_MS) {
            unsigned b = (dt - TP_DECK_IN_MS) * 256u / TP_DECK_BOUNCE_MS;
            unsigned dip = (4u * b * (256u - b)) >> 14;
            tp.lv.ox = (short)dip;
            tp.lv.show_under = 0;
            tp.lv.under_dim = 0;
            lvpix_dirty(0, 0, TP_H, TP_W);
            return 1;
        }
        tp.deck = DK_NONE;
        tp.lv.ox = 0;
        tp.lv.show_under = 0;
        tp.lv.under_dim = 0;
        tp.t_last = now | !now;
        tp.ramp_t = now | !now;
        lvpix_dirty(0, 0, TP_H, TP_W);
        return 0;
    }
    if (tp.deck == DK_EJECT_CLOSE) {
        if (dt < 50u) {
            unsigned b = dt * 256u / 50u;
            unsigned dip = (4u * b * (256u - b)) >> 14;
            tp.lv.ox = (short)dip;
            tp.lv.show_under = 0;
            tp.lv.under_dim = 0;
            lvpix_dirty(0, 0, TP_H, TP_W);
            return 1;
        }
        if (dt < TP_DECK_OUT_MS) {
            unsigned u = (dt - 50u) * 256u / (TP_DECK_OUT_MS - 50u);
            unsigned p = (u * u) >> 8;
            tp.lv.ox = (short)(-(int)(TP_DECK_DIST * p >> 8));
            tp.lv.show_under = 1;
            tp.lv.under_dim = (unsigned char)(((256u - p) * 176u) >> 8);
            lvpix_dirty(0, 0, TP_H, TP_W);
            return 1;
        }
        tp.deck = DK_NONE;
        tp.lv.ox = -TP_DECK_DIST;
        tp.lv.show_under = 1;
        tp.lv.under_dim = 0;
        lvpix_dirty(0, 0, TP_H, TP_W);
        lvh_back();
        return 0;
    }
    if (tp.deck == DK_DRAG_OUT) {
        if (dt < (unsigned)tp.deck_dur) {
            unsigned u = dt * 256u / (unsigned)tp.deck_dur;
            unsigned p = 256u - (((256u - u) * (256u - u)) >> 8);
            int ox = tp.deck_from + ((-TP_DECK_DIST - tp.deck_from) * (int)p >> 8);
            int pull = ox < 0 ? -ox : 0;
            tp.lv.ox = (short)ox;
            tp.lv.show_under = 1;
            tp.lv.under_dim = (unsigned char)(((TP_DECK_DIST - pull) * 176) / TP_DECK_DIST);
            lvpix_dirty(0, 0, TP_H, TP_W);
            return 1;
        }
        tp.deck = DK_NONE;
        tp.lv.ox = -TP_DECK_DIST;
        tp.lv.show_under = 1;
        tp.lv.under_dim = 0;
        lvpix_dirty(0, 0, TP_H, TP_W);
        lvh_back();
        return 0;
    }
    if (tp.deck == DK_DRAG_BACK) {
        if (dt < TP_DECK_BACK_MS) {
            unsigned u = (TP_DECK_BACK_MS - dt) * 256u / TP_DECK_BACK_MS;
            int ox = (tp.deck_from * (int)((u * u) >> 8)) >> 8;
            int pull = ox < 0 ? -ox : 0;
            tp.lv.ox = (short)ox;
            tp.lv.show_under = 1;
            tp.lv.under_dim = (unsigned char)(((TP_DECK_DIST - pull) * 176) / TP_DECK_DIST);
            lvpix_dirty(0, 0, TP_H, TP_W);
            return 1;
        }
        tp.deck = DK_NONE;
        tp.lv.ox = 0;
        tp.lv.show_under = 0;
        tp.lv.under_dim = 0;
        tp.t_last = now | !now;
        lvpix_dirty(0, 0, TP_H, TP_W);
        return 0;
    }
    /* DK_SWAP: smooth 220 ms crossfade from old cassette (tp.next) to new cassette (tp.frame) */
    if (dt < TP_DECK_SWAP_MS) {
        unsigned u = dt * 256u / TP_DECK_SWAP_MS;
        unsigned p = ((u * u >> 8) * (768u - 2u * u)) >> 8;
        tp.lv.ox = 0;
        tp.lv.show_under = 0;
        tp.lv.under_dim = 0;
        tp.lv.fade_from = tp.next;
        tp.lv.fade_opa = (unsigned char)(p > 255u ? 255u : p);
        lvpix_dirty(0, 0, TP_H, TP_W);
        return 1;
    }
    tp.deck = DK_NONE;
    tp.lv.ox = 0;
    tp.lv.show_under = 0;
    tp.lv.under_dim = 0;
    tp.lv.fade_from = (const unsigned *)0;
    tp.lv.fade_opa = 0;
    if (tp.next) {
        free(tp.next);
        tp.next = (unsigned *)0;
    }
    tp.t_last = now | !now;
    lvpix_dirty(0, 0, TP_H, TP_W);
    return 0;
}

/* ---------------------------------------------------------------------------
 * LVGL host callbacks (patch/lvhost.c, patch/lvgl/lvpix.c)
 */
static void tp_release(void) { /* the touch is over (or never was): the close screw, text and drag are let go */
    int was = tp.pressed;
    tp_let_go();
    if (tp.deck == DK_DRAG) {
        tp.deck = DK_DRAG_BACK;
        tp.deck_started = 1;
        tp.deck_from = tp.lv.ox;
        tp.deck_t = time_now_ms();
    }
    tp.touch = tp.pressed = 0;
    if (was && tp.frame) tp_marks(4), tp_flush();
}

static int tp_in_close(int x, int y) {
    return x >= TP_CLOSE_X0 && x < TP_CLOSE_X1 && y >= TP_CLOSE_Y0 && y < TP_CLOSE_Y1;
}

static unsigned tp_next_ms __attribute__((section(".scratch")));

static void tp_act(int what, int arg) {
    int px = (short)(arg & 0xffff), py = (short)((arg >> 16) & 0xffff);
    int x = py, y = TP_H - 1 - px; /* portrait to landscape (x, y) = (row, 319 - column) */
    if (!tp.win) return;
    if (tp.deck == DK_EJECT_CLOSE || tp.deck == DK_DRAG_OUT) return;
    if (what == LVPIX_DOWN) {
        if (tp.deck == DK_IN || tp.deck == DK_DRAG_BACK || tp.deck == DK_SWAP) tp_deck_snap();
        tp_release();
        tp.touch = 1, tp.sx = x, tp.sy = y;
        if (tp_in_close(x, y)) tp.pressed = 1, tp_marks(4), tp_flush();
    } else if (what == LVPIX_MOVE && tp.touch) {
        if (!tp.pressed) {
            int dx = x - tp.sx, dy = y - tp.sy;
            if (tp.deck == DK_DRAG || (tp.sw != SW_DRAG && dy >= TP_TAP_PX && 2 * dy > 3 * m1_abs(dx))) {
                int pull = dy > TP_TAP_PX ? dy - TP_TAP_PX : 0;
                if (pull > TP_DECK_DIST) pull = TP_DECK_DIST;
                if (tp.deck != DK_DRAG) tp_still(), tp.deck = DK_DRAG, tp.ramp_t = 0;
                tp.lv.bg = tp_bg_rgb();
                tp.lv.ox = (short)(-pull);
                tp.lv.show_under = 1;
                tp.lv.under_dim = (unsigned char)(((TP_DECK_DIST - pull) * 176) / TP_DECK_DIST);
                lvpix_dirty(0, 0, TP_H, TP_W);
            } else {
                tp_drag(dx, dy);
            }
        }
    } else if (what == LVPIX_UP && tp.touch) {
        int dx = x - tp.sx, dy = y - tp.sy, close = tp.pressed, swiped = tp.sw == SW_DRAG;
        int dragged = tp.deck == DK_DRAG;
        int can_hswipe = !swiped && !close && tp.sw != SW_OUT && 2 * m1_abs(dx) > 3 * m1_abs(dy) &&
                         !(dx > 0 ? tp.sx < TP_PULL_X : tp.sx >= TP_HOME_X) && cc_playing() && !mb_radio_active();
        if (dragged) {
            int pull = dy > TP_TAP_PX ? dy - TP_TAP_PX : 0;
            if (pull > TP_DECK_DIST) pull = TP_DECK_DIST;
            tp.touch = tp.pressed = 0;
            if (pull >= TP_SWIPE_PX && 2 * dy > 3 * m1_abs(dx)) {
                int dur = TP_DECK_DRAG_OUT_MS * (TP_DECK_DIST - pull) / TP_DECK_DIST;
                tp.deck = DK_DRAG_OUT;
                tp.deck_started = 1;
                tp.deck_from = tp.lv.ox;
                tp.deck_dur = dur < 100 ? 100 : dur;
                tp.deck_t = time_now_ms();
                lvpix_dirty(0, 0, TP_H, TP_W);
            } else {
                tp.deck = DK_DRAG_BACK;
                tp.deck_started = 1;
                tp.deck_from = tp.lv.ox;
                tp.deck_t = time_now_ms();
                lvpix_dirty(0, 0, TP_H, TP_W);
            }
            return;
        }
        tp_release();
        if (swiped || (can_hswipe && m1_abs(dx) >= TP_TAP_PX + TP_SWIPE_PX)) {
            unsigned ev[4] = {0, 0, time_now_ms(), 0}; /* a click event: stock reads its time */
            int off = dx > TP_TAP_PX ? dx - TP_TAP_PX : dx < -TP_TAP_PX ? dx + TP_TAP_PX : 0;
            if (off > TP_SLIDE) off = TP_SLIDE;
            if (off < -TP_SLIDE) off = -TP_SLIDE;
            if (m1_abs(off) < TP_SWIPE_PX) return;
            tp.sw = SW_OUT, tp.dir = off < 0 ? 1 : -1;
            (tp.dir > 0 ? next_quick_click : prev_quick_click)(ev, 0);
            tp_next_ms = ev[2];
        } else if (close) { /* began on the screw: ends on it, ejects and closes; the finger left it, nothing */
            if (tp_in_close(x, y)) tp_deck_start(DK_EJECT_CLOSE, tp.key == tp.under_key);
        } else if (dy >= TP_TAP_PX + TP_SWIPE_PX && 2 * dy > 3 * m1_abs(dx)) {
            int pull = dy - TP_TAP_PX;
            int dur = TP_DECK_DRAG_OUT_MS * (TP_DECK_DIST - (pull > TP_DECK_DIST ? TP_DECK_DIST : pull)) / TP_DECK_DIST;
            tp.deck = DK_DRAG_OUT;
            tp.deck_started = 1;
            tp.deck_from = 0;
            tp.deck_dur = dur < 100 ? 100 : dur;
            tp.deck_t = time_now_ms();
            tp.lv.bg = tp_bg_rgb();
            tp.lv.show_under = 1;
            lvpix_dirty(0, 0, TP_H, TP_W);
        } else if ((dx < 0 ? -dx : dx) < TP_TAP_PX && (dy < 0 ? -dy : dy) < TP_TAP_PX) {
            if (tp.idle) {
                tp_deck_start(DK_EJECT_CLOSE, tp.key == tp.under_key);
                return;
            }
            playpause_quick_click();
            tp_update(0);
            tp_next_ms = time_now_ms() + (tp.playing ? TP_PLAY_MS : TP_IDLE_MS);
        }
    } else if (what == LVPIX_ABORT) {
        tp_release();
    }
}

static int tp_work(void) {
    unsigned now = time_now_ms();
    int drew;
    if (!tp.win) return 0;
    if (!tp.first_done) {
        tp.first_done = 1;
        tp_update(1);
        if (!tp.resumed) {
            tp.under_key = tp.key;
            tp.resumed = 1;
            tp_deck_start(DK_IN, 0);
        } else {
            tp.lv.ox = tp.lv.oy = 0;
            tp.lv.show_under = 0;
            tp.lv.under_dim = 0;
            lvpix_dirty(0, 0, TP_H, TP_W);
        }
        tp_next_ms = time_now_ms() + (tp.playing ? TP_PLAY_MS : TP_IDLE_MS);
        return 1;
    }
    if (tp.deck) {
        if (tp_deck_step(now)) return 1;
        tp_next_ms = now + (tp.playing ? TP_PLAY_MS : TP_IDLE_MS);
        return 1;
    }
    tp_slide(now);
    if (tp.sw == SW_OUT && now - tp.sw_t < TP_OUT_MS)
        return 1; /* the old text leaves before the new track is looked for */
    if ((int)(now - tp_next_ms) < 0) return tp.playing || tp.sw;
    scrobble_note(cc_playing());
    drew = tp_update(0);
    idle_keep_awake();
    if (!tp.deck && !tp.sw && !tp.touch && !tp.due && !tp.t_key) drew |= tp_under_sync(0);
    tp_next_ms =
        tp.due ? now : now + (tp.playing || tp.sw ? TP_PLAY_MS : TP_IDLE_MS); /* (a cover read: its wash is next) */
    return tp.playing || tp.sw || tp.deck || drew || tp.due;
}

static void tp_dark(void) {
    tp_deck_snap();
    tp_still();
    scrobble_note(cc_playing());
}

static void tp_front(void) {
    tp_still();
    if (tp.cover && tp.shell_light != (pal_light() != 0)) tp.cover = 0, tp.key = ~0u, tp.hd_fkey = 0;
    tp.first_done = 0;
    tp_next_ms = time_now_ms();
}

static int tp_park(void) {
    tp_release();
    tp_deck_snap();
    tp_still();
    return 1;
}

static void tp_wake(void) {
    tp_bind_under();
    lvpix_give(&tp.lv);
}

static void tp_end(void) {
    tp_free();
    memset(&tp, 0, sizeof tp);
}

static int tp_want_idle __attribute__((section(".scratch")));

static int tp_begin(void *win) {
    unsigned d2;
    int theme = tape_theme(); /* read once: a change in Settings shows the next time the page opens */
    memset(&tp, 0, sizeof tp);
    tp.win = win;
    tp.idle = tp_want_idle;
    tp.automatic = theme >= TP_THEME_AUTO;
    tp.mat_loaded = -1;
    tp.swap_theme = -1;
    tp.shell_boost = 256;
    if (theme == TP_THEME_COVER) {
        tp.pic = (unsigned *)calloc(TP_STAMP_SZ * TP_STAMP_SZ + SLABEL_W * STRIP_H, 4); /* NULL: the paper */
        tp.strip = tp.pic + TP_STAMP_SZ * TP_STAMP_SZ; /* (used only when tp.pic is there) */
        tp_mat_load(pal_light() != 0);
        tp.top_pill = m1_asset_rgba(tp.win, "tape_top_pill", TP_TOP_H, TP_TOP_W, 0);
        tp.hubs_big = m1_asset_rgba(tp.win, "tape_hubs_big", TP_HUB_BIG_PX, TP_HUB_BIG_PX * TP_HUB_BIG_FRAMES, 0);
    }
    if (tp.automatic) { /* the playing track's tape at once (nothing playing: Normal), so the open loads one shell */
        struct tp_q q;
        void *t = cc_playing();
        tp_quality(t, 1, &q);
        theme = t ? q.theme : 0;
    }
    tp.frame = (unsigned *)calloc((unsigned)TP_H * TP_W, 4);
    tp.top = m1_asset_rgba(tp.win, "tape_top", TP_TOP_H, TP_TOP_W, 0);
    tp.screw = m1_asset_rgba(tp.win, "tape_screw", TP_MARK_PX, TP_MARK_PX, 0);
    tp.sticker = m1_asset_rgba(tp.win, "tape_badge", TP_BADGE_H, TP_BADGE_W,
                               0); /* missing: the page opens without the sticker */
    tp.lut = (unsigned short *)calloc(TP_LUT_N, sizeof(unsigned short));
    if (!tp.frame || !tp.top || !tp.screw || !tp.lut || !tp_theme_load(theme)) return -1;
    for (d2 = 0; d2 < TP_LUT_N; ++d2) tp.lut[d2] = (unsigned short)m1_isqrt(d2 << 6);
    tp.ang[1] = 400, tp.hub[1] = 400 / 80; /* the reels do not start in step */
    tp.rs = tp.rt = -1;
    tp.key = ~0u;
    tp.pending = (1u << F_N) - 1;
    tp.lv.frame = tp.frame, tp.lv.w = TP_H, tp.lv.h = TP_W, tp.lv.want_move = 1;
    tp.lv.bg = tp_bg_rgb();
    tp_bind_under();
    tp.lv.ox = -TP_DECK_DIST, tp.lv.oy = 0, tp.lv.show_under = 1, tp.lv.under_dim = 0;
    tp_next_ms = 0;
    lvpix_give(&tp.lv);
    return 0;
}

static const lvh_page tp_page = {"tape",    &lvpix_view, tp_begin,  tp_act,    tp_work, tp_front,
                                 (void *)0, (void *)0,   tp_end,    (void *)0, tp_dark, tp_park,
                                 tp_wake,   (void *)0,   (void *)0, 0,         0};

/* ---------------------------------------------------------------------------
 * The saved theme (Settings > Now Playing > Theme): "0" Normal, "1" Chrome, "2" Metal, "3" by the track's quality (TP_THEME_AUTO), "4" the playing
 * track's cover (TP_THEME_COVER; each with an optional newline), anything else or no file by the quality; reading never writes.
 */
int tape_theme(void) {
    int c = set_read(TAPETHEME_FILE, 0);
    return c >= '0' && c <= '0' + TP_THEME_COVER ? c - '0' : TP_THEME_AUTO;
}

/* Choose the theme (0 Normal, 1 Chrome, 2 Metal, 3 Auto, 4 Cover), saved atomically; the theme, or -1 on error. */
int tape_theme_set(int theme) { return home_set_digit(TAPETHEME_FILE, theme, TP_THEME_COVER); }

/* ---------------------------------------------------------------------------
 * Open: the More dialog's Cassette Mode row. 0 once the page is up (or already open); -1 when it could not open (nothing is left of it).
 */
int tape_open(void) {
    tp_want_idle = 0;
    return lvh_open_fullscreen(&tp_page);
}

/* Open for Now Playing's idle timer: as tape_open, and a tap anywhere (the screw included) then closes the page, as stock's Album Cover page does, instead of
 * pausing. A page that is already open is left as it is, flag included. The flag lives in the page's state, which end clears. */
int tape_open_idle(void) {
    if (tp.win) return 0;
    tp_want_idle = 1;
    return lvh_open_fullscreen(&tp_page);
}
