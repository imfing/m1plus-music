/* Native LVGL Equalizer / PEQ / 10-Band EQ / AutoEq suite (patch/lvpeq.c, patch/lvgl/lvpeq_draw.c).
 *
 * Copyright (c) 2026 Xin. MIT licence (see LICENSE). */
#pragma once

#include "peq.h"

/* Sub-view IDs of the unified EQ LVGL window (for lvpeq_active_view() and tests). */
enum {
    LVEQ_HUB = 0,
    LVEQ_LIB,
    LVEQ_AUTOEQ,
    LVEQ_PRESET,
    LVEQ_BAND,
    LVEQ_TENBAND,
    LVEQ_TENCURVE,
    LVEQ_TENPREAMP,
    LVEQ_NAME
};

/* Open Equalizer hub (or 10-Band EQ directly) in LVGL: 0 on success, -1 on fallback. */
int lvpeq_open(void);
int lvpeq_tenband_open(void);

/* Currently displayed LVEQ_* sub-view, or -1 when closed / not in front. */
int lvpeq_active_view(void);

/* Notify open LVGL EQ page when audio output switches (Headphones / Line Out / USB DAC). */
void lvpeq_output_changed(void);

/* LVGL custom card renderer registration (defined in patch/lvgl/lvpeq_draw.c). */
void lvc_peq_init(void);

/* Already non-static in patch/peqpage.c ("Low shelf · Q 0.7 [· L/R]"). */
void pp_line(char *out, unsigned size, const peq_band *b);
