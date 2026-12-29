/* LVGL Wi-Fi settings suite (patch/lvwifi.c, patch/lvgl/lvcard.c). */
#pragma once

int lvwifi_open(void); /* Settings > Wi-Fi in LVGL; 0 once up (or already open), -1 fallback */
