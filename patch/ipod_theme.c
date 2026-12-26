/* Pod-only light/dark appearance. Copyright (c) 2026 Xin. MIT licence, see LICENSE. */
#include "stock.h"
#include "home.h"
#include "ipod_theme.h"

static int dark __attribute__((section(".scratch")));

/* Colours are AWTK's low 24 bits: r | g << 8 | b << 16. */
/* Dark is the case and wheel only, as the black iPod Classic: its screen is the same white screen (the reference app and the real one). */
#define SCREEN_COLORS \
    0xffffffu, 0x000000u, 0x666666u, \
        0x3c3c3cu /* np_text: the artist, album and queue place, a dark grey under the black title (the user's nano photo) */
#define SCREEN_REST \
    0xf5f3f2u, 0xddddddu, {0xfdfdfdu, 0xe7e7e7u, 0xd8d8d8u, 0xabababu}, 0x6a6a6au, 0x646363u, \
        {0x5b5853u, 0x797471u, 0xa6a4a0u}, 0x000000u
static const struct ip_theme_palette palettes[2] = {{SCREEN_COLORS, 0xcec9c6u, SCREEN_REST},
                                                    {SCREEN_COLORS, 0x111111u, SCREEN_REST}};

void ip_theme_load(void) { dark = set_read(IP_THEME_FILE, 0) == '1'; /* missing and invalid settings are Light */ }

int ip_theme_dark(void) { return dark; }

int ip_theme_toggle(void) {
    int next = !dark;
    if (home_set_digit(IP_THEME_FILE, next, 1) < 0) return -1;
    dark = next;
    return dark;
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
    out[8].rgb = out[10].rgb = 0xd2620cu;
}
