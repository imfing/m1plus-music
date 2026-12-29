/* LVGL Bluetooth settings suite (patch/lvbt.c, patch/lvgl/lvcard.c). */
#pragma once

int lvbt_open(void); /* Settings > Bluetooth in LVGL; 0 once up (or already open), -1 fallback */
