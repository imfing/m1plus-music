/* LVGL Control Center stock-side entry points, tile ids and pulldown bridges (patch/lvcc.c, patch/pulldown.c, patch/lvedit.c).
 *
 * Copyright (c) 2026 Xin. MIT licence (see LICENSE). */
#pragma once

#define PD_N 17 /* every tile: the eight stock ones, then ours (ids '0'..'9', 'a'..'g') */
#define PD_STOCK 8 /* ids 0..7 are the stock tiles: the default shows them in this order */
#define PD_SLOTS 8 /* the pull-down has room for eight tiles: a file that shows more is invalid */
#define PD_FILE_MAX 21 /* tools/pod_pages.py PULLDOWN_FILE_MAX */

enum {
    PD_WIFI = 0,
    PD_BT = 1,
    PD_LOCK = 2,
    PD_GAIN = 3,
    PD_USB = 4,
    PD_OUTPUT = 5,
    PD_PLAYSET = 6,
    PD_SYSSET = 7,
    PD_SLEEP = PD_STOCK,
    PD_SETTINGS,
    PD_EQ,
    PD_POWER,
    PD_AIRPLAY,
    PD_DLNA,
    PD_TRANSFER,
    PD_SHOT,
    PD_APPEARANCE
}; /* tile ids; AirPlay, DLNA and Appearance toggle in place */

/* Deferred action ids (after tile ids 0..PD_N-1), shared by patch/lvcc.c and patch/pulldown.c. */
enum {
    PD_ACT_WIFI = PD_N + 0,
    PD_ACT_BT = PD_N + 1,
    PD_ACT_NP = PD_N + 2,
    PD_ACT_QUEUE = PD_N + 3,
    PD_ACT_ARTIST = PD_N + 4,
    PD_ACT_ALBUM = PD_N + 5,
    PD_ACT_PODS = PD_N + 7,
    PD_ACT_BOOKS = PD_N + 8,
    PD_ACT_NOTES = PD_N + 10,
    PD_ACT_RD_NP = PD_N + 20,
    PD_ACT_RD_MY = PD_N + 21,
    PD_ACT_RD_RECENT = PD_N + 22,
    PD_ACT_RD_INFO = PD_N + 23,
    PD_ACT_RD_SEARCH = PD_N + 24,
    PD_ACT_PLAYSET = PD_N + 30,
    PD_ACT_SYSSET = PD_N + 31
};

int lvcc_open(void); /* 0 once open (or already open), -1 to fall back to stock dropdown_dialog */
int lvcc_is_open(void); /* 1 while LVGL Control Center is currently open */

/* Pulldown helpers exposed by patch/pulldown.c for patch/lvcc.c and patch/lvedit.c. */
unsigned pd_load_order(unsigned char *ord);
int pd_is_blocked(void);
void pd_exec_action(unsigned id);
void pd_toggle_net(unsigned id);
int pd_open_settings(const char *name);
int pd_labels_setting(void);
