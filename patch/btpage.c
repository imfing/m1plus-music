/* M1+ Music Bluetooth settings entry and codec helper (docs/modules/bluetooth.md).
 *
 * Copyright (c) 2026 Xin. MIT licence (see LICENSE).
 *
 * UI lives in patch/lvbt.c (LVGL). This file keeps the Audio Codec picker helper
 * (bp_codec / bp_codec_set), the stock All System Settings hub hook (bt_hub_open,
 * hook 32), and btpage_open().
 */
#include "offsets.inc"
#include "stock.h"
#include "common.h"
#include "home.h"
#include "entries.h"
#include "btset.h"
#include "lvbt.h"

int bp_codec(void) { return bs_codec(); }

int bp_codec_set(int c) {
    if (bs_init_guard()) return -1;
    bs_codec_set(c);
    return bs_codec() == c ? 0 : -1;
}

int btpage_open(void) { return lvbt_open(); }

/* Hook at the Bluetooth row of stock All System Settings (tools/pod.py BTHUB_SITE, hook 32):
 * opens LVGL Bluetooth unless the kill switch exists or it fails, falling back to stock. */
int bt_hub_open(const char *name) {
    if (access(KILL_SD, F_OK) != 0 && pd_open_page("m1plus_bluetooth_page", btpage_open, 0)) return 0;
    return navigator_to(name);
}
