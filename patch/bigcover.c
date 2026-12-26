/* M1+ Music Idle Display settings and Keep Screen On helpers, plus stock bigcover pass-through hooks.
 *
 * Copyright (c) 2026 Xin. MIT licence (see LICENSE).
 */
#include "offsets.inc"
#include "stock.h"
#include "home.h"
#include "common.h"
#include "entries.h"

/* The hook (tools/pod.py BIGCOVER_INIT): AirPlay/DLNA and fallback use stock bigcover untouched. */
int m1plus_bigcover_init(void *win, void *ctx) { return stock_bigcover_init_trampoline(win, ctx); }

/* The hook (tools/pod.py IDLE_SITE): stock playing_page opens stock bigcover untouched. */
int bc_timed_open(const char *name) { return navigator_to(name); }

/* ---------------------------------------------------------------------------
 * Idle view (docs/modules/bigcover.md "Idle view"): Settings > Now Playing > Idle Display.
 */
#define IDLE_COVER 0
#define IDLE_TAPE 1
#define IDLE_VINYL 2
#define IDLE_LYRICS 3
#define IDLE_VU 4

int idle_view(void) {
    int c = set_read(IDLE_FILE, 0);
    return c == '1' ? IDLE_TAPE : c == '2' ? IDLE_VINYL : c == '3' ? IDLE_LYRICS : c == '4' ? IDLE_VU : IDLE_COVER;
}

int idle_choice(void) { return *(volatile unsigned char *)COVER_MODE ? 1 + idle_view() : 0; }

static int idle_cover_mode(int on) {
    if (write_int_config(on, "SYSSET", "COVERMODE") != 0) return -1;
    *(volatile unsigned char *)COVER_MODE = (unsigned char)on;
    return 0;
}

int idle_set(int choice) {
    int dest = choice - 1, was = idle_view(), had, changed;
    if (choice < 0 || choice > 5) return -1;
    if (choice == 0) return !*(volatile unsigned char *)COVER_MODE || idle_cover_mode(0) == 0 ? 0 : -1;
    had = access(IDLE_FILE, F_OK) == 0;
    changed = !had || dest != was;
    if (changed && home_set_digit(IDLE_FILE, dest, IDLE_VU) < 0) return -1;
    if (!*(volatile unsigned char *)COVER_MODE && idle_cover_mode(1) != 0) {
        if (changed) {
            if (had)
                home_set_digit(IDLE_FILE, was, IDLE_VU);
            else
                unlink(IDLE_FILE);
        }
        return -1;
    }
    return choice;
}

/* Keep Screen On (Settings > Now Playing > Keep Screen On, /mnt/data/m1plus/nowplaying-awake): off by default. */
#define IA_POLL_MS 2000

static struct {
    unsigned last_ms;
    int armed;
} ia __attribute__((section(".scratch")));

int idle_awake_setting(void) { return set_read(NPAWAKE_FILE, 0) == '1'; }

int idle_awake_toggle(void) {
    int r = home_set_digit(NPAWAKE_FILE, !idle_awake_setting(), 1);
    if (r >= 0) ia.armed = 0;
    return r;
}

void idle_keep_awake(void) {
    unsigned now;
    if (!m1_screen_lit() || mclGetPlayStatus() != MB_PLAYING) return;
    now = time_now_ms();
    if (ia.armed && (unsigned)(now - ia.last_ms) < IA_POLL_MS) return;
    ia.armed = 1;
    ia.last_ms = now;
    if (!idle_awake_setting()) return;
    reset_poweroptions_timer(0, 0, 1);
}
