/* The Equalizer page (patch/lvpeq.c, patch/lvgl/lvpeq_draw.c; docs/modules/peq.md).
 *
 * Copyright (c) 2026 Xin. MIT licence (see LICENSE). */
#pragma once

/* The views of its one window. */
enum {
    LVEQ_HUB = 0, /* Equalizer: the switch, the preset, Bass and Treble */
    LVEQ_LIB, /* Presets */
    LVEQ_AUTOEQ, /* Download from AutoEq */
    LVEQ_EDIT, /* Edit Bands: the playing preset */
    LVEQ_BAND,
    LVEQ_PREAMP,
    LVEQ_NAME /* Rename, Save As, New Preset */
};

int lvpeq_open(void); /* 0, or -1: it could not open */
int lvpeq_active_view(void); /* LVEQ_*, or -1 when it is not in front */
void lvpeq_output_changed(void); /* each second (patch/peqout.c): follow the record if it is another output's now */
void lvc_peq_init(void); /* patch/lvgl/lvpeq_draw.c: its cards */
