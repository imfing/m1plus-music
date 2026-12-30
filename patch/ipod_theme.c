/* Pod-only light/dark appearance. */
#include "offsets.inc"
#include "stock.h"
#include "home.h"
#include "palette.h"
#include "ipod_theme.h"

static int mode __attribute__((section(".scratch"))); /* the saved choice, IP_THEME_* */
static int dark __attribute__((section(".scratch"))); /* what is drawn; only load, next and sync change it */

/* Light, Dark. Colours are AWTK's low 24 bits: r | g << 8 | b << 16. */
static const struct ip_theme_palette palettes[2] = {
    {
        .bg = 0xffffffu,
        .fg = 0x000000u,
        .sub = 0x666666u,
        .np_text = 0x3c3c3cu,
        .body = 0xcec9c6u,
        .pane = 0xf5f3f2u,
        .rule = 0xddddddu,
        .header = {0xfdfdfdu, 0xe7e7e7u, 0xd8d8d8u, 0xabababu},
        .header_rule = 0x6a6a6au,
        .battery_edge = 0x646363u,
        .battery_empty = {0x5b5853u, 0x797471u, 0xa6a4a0u},
        .mode = 0x000000u,
        .card = 0xffffffu,
        .card_edge = 0xd4cec8u,
        .value = IP_SEL_BOT,
        .chosen = IP_SEL_BOT,
        .glyph = {IP_SEL_TOP, IP_SEL_BOT},
        .letter_box = 0x000000u,
        .letter_alpha = 150,
    },
    {
        .bg = 0x000000u,
        .fg = 0xffffffu,
        .sub = 0x989898u,
        .np_text = 0xc4c4c4u,
        .body = 0x111111u,
        .pane = 0x1c1c1cu,
        .rule = 0x2c2c2cu,
        .header = {0x525252u, 0x3c3c3cu, 0x323232u, 0x1e1e1eu},
        .header_rule = 0x464646u,
        .battery_edge = 0xa0a0a0u,
        .battery_empty = {0x202020u, 0x303030u, 0x404040u},
        .mode = 0xffffffu,
        .card = 0x1c1c1cu,
        .card_edge = 0x484848u,
        .value = 0xf5b05au,
        .chosen = 0xfbcb8fu,
        .glyph = {0xfbcb8fu, 0xee943au},
        .letter_box = 0x5a5a5au, /* black would vanish on the black screen */
        .letter_alpha = 217,
    },
};

/* Re-resolves System against the player's Background (Auto included). 1 when what is drawn changed: the caller repaints. */
int ip_theme_sync(void) {
    int was = dark;
    dark = mode == IP_THEME_SYSTEM ? !pal_light() : mode == IP_THEME_DARK;
    return dark != was;
}

void ip_theme_load(void) {
    int c = set_read(IP_THEME_FILE, 0) - '0';
    mode = c == IP_THEME_DARK || c == IP_THEME_SYSTEM ? c : IP_THEME_LIGHT; /* missing and invalid settings are Light */
    ip_theme_sync();
}

int ip_theme_mode(void) { return mode; }

int ip_theme_dark(void) { return dark; }

int ip_theme_next(void) {
    int next = mode == IP_THEME_SYSTEM ? IP_THEME_LIGHT : mode + 1;
    if (home_set_digit(IP_THEME_FILE, next, IP_THEME_SYSTEM) < 0) return -1;
    mode = next;
    return ip_theme_sync();
}

const struct ip_theme_palette *ip_theme_colors(void) { return &palettes[dark != 0]; }

/* Order: st_row, st_sel, st_title, st_small, st_subsel, st_np1, st_np2, st_time, st_val, st_np3, st_shuf, st_selb. */
void ip_theme_styles(ip_style out[12]) {
    static const unsigned char px[12] = {18, 18, 16, 16, 16, 18, 16, 16, 16, 14, 14, 18};
    const struct ip_theme_palette *p = ip_theme_colors();
    unsigned i;
    for (i = 0; i < 12; ++i)
        out[i].px = px[i], out[i].bold = (unsigned char)(i == 11), out[i].align = (unsigned char)(i == 7);
    out[0].rgb = out[2].rgb = out[5].rgb = p->fg;
    out[1].rgb = out[4].rgb = out[11].rgb = 0xffffffu;
    out[3].rgb = p->sub;
    out[6].rgb = out[9].rgb = p->np_text;
    out[7].rgb = p->fg;
    out[8].rgb = p->value;
    out[10].rgb = p->chosen;
}
