/* Pod-only appearance. */
#pragma once
#include "ipod_render.h"

#define IP_THEME_FILE "/mnt/data/m1plus/pod-appearance"
enum { IP_THEME_LIGHT, IP_THEME_DARK, IP_THEME_SYSTEM }; /* the digit in the file */

struct ip_theme_palette {
    unsigned bg, fg, sub, np_text, body, pane, rule;
    unsigned header[4], header_rule;
    unsigned battery_edge, battery_empty[3], mode;
    unsigned card, card_edge; /* the Cover Flow album card's rows and outline */
    unsigned value, chosen; /* a Settings value; the shuffle slider's chosen name */
    unsigned glyph[2]; /* the play and speaker glyphs' gradient, top to bottom */
    unsigned letter_box,
        letter_alpha; /* the fast turn's letter box: its colour, blended over the list at this of 255 */
};

void ip_theme_load(void);
int ip_theme_mode(void);
int ip_theme_dark(void);
int ip_theme_sync(void);
/* Light, Dark, System, Light ...: persisted atomically before the live theme changes. 1 when the look changed, 0 when it
 * did not, -1 when the save failed (nothing changed). */
int ip_theme_next(void);
const struct ip_theme_palette *ip_theme_colors(void);
/* Fill the 12 Pod text styles (row, sel, title, small, subsel, np1, np2, time, val, np3, shuf, selb). */
void ip_theme_styles(ip_style out[12]);
