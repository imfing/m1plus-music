/* Pod-only appearance. Copyright (c) 2026 Xin. MIT licence, see LICENSE. */
#pragma once
#include "ipod_render.h"

#define IP_THEME_FILE "/mnt/data/m1plus/pod-appearance"

struct ip_theme_palette {
    unsigned bg, fg, sub, np_text, body, pane, rule;
    unsigned header[4], header_rule;
    unsigned battery_edge, battery_empty[3], mode;
};

void ip_theme_load(void);
int ip_theme_dark(void);
/* Persist atomically before changing the live theme. -1 leaves the live theme unchanged. */
int ip_theme_toggle(void);
const struct ip_theme_palette *ip_theme_colors(void);
/* Fill the 12 Pod text styles (row, sel, title, small, subsel, np1, np2, time, val, np3, shuf, selb). */
void ip_theme_styles(ip_style out[12]);
