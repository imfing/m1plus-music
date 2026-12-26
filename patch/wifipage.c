/* M1+ Music Wi-Fi settings entry and template helper (docs/modules/wifi.md).
 *
 * Copyright (c) 2026 Xin. MIT licence (see LICENSE).
 *
 * UI lives in patch/lvwifi.c (LVGL). This file keeps wk_subst (shared template
 * substitution), the stock All System Settings hub hook (wifi_hub_open, hook 21),
 * and wifipage_open().
 */
#include "offsets.inc"
#include "stock.h"
#include "common.h"
#include "home.h"
#include "entries.h"
#include "lvwifi.h"

/* tpl with its %s replaced by name (a template of the translation table, never a printf format). */
void wk_subst(char *out, unsigned size, const char *tpl, const char *name) {
    unsigned o = 0;
    for (; *tpl && o + 1 < size; tpl++) {
        if (tpl[0] == '%' && tpl[1] == 's') {
            const char *n = name;
            while (*n && o + 1 < size) out[o++] = *n++;
            tpl++;
        } else
            out[o++] = *tpl;
    }
    out[o] = 0;
}

int wifipage_open(void) { return lvwifi_open(); }

/* Hook at the Wi-Fi row of stock All System Settings (tools/pod.py WIFIHUB_SITE, hook 21):
 * opens LVGL Wi-Fi unless the kill switch exists or it fails, falling back to stock. */
int wifi_hub_open(const char *name) {
    if (access(KILL_SD, F_OK) != 0 && pd_open_page("m1plus_wifi_page", wifipage_open, 0)) return 0;
    return navigator_to(name);
}
