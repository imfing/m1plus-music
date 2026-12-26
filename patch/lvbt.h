/* LVGL Bluetooth settings suite (patch/lvbt.c, patch/lvgl/lvcard.c).
 *
 * Copyright (c) 2026 Xin. MIT licence (see LICENSE). */
#pragma once

int lvbt_open(void); /* Settings > Bluetooth in LVGL; 0 once up (or already open), -1 fallback */
