/* M1+ Music Online Cover & Lyrics entries (docs/modules/onlineart.md).
 *
 * Copyright (c) 2026 Xin. MIT licence (see LICENSE).
 *
 * UI and fetch pipeline live in patch/lvonlineart.c (LVGL).
 */
#include "offsets.inc"
#include "stock.h"
#include "covercache.h"
#include "sbapi.h"
#include "artistphoto.h"
#include "lvonlineart.h"

#define OA_PATH 300
#define I(p, o) (*(int *)((char *)(p) + (o)))

int onlineart_can(void) {
    void *rec = cc_playing();
    const char *path;
    unsigned n = 0;
    if (!rec) return 0;
    if (sba_rec_track(I(rec, REC_ID))[0]) return 0;
    path = cc_str(rec, REC_PATH);
    if (!*path) return 0;
    while (path[n] && n + 5 < OA_PATH) ++n;
    return !path[n];
}

int onlineart_open(void) { return lvonlineart_open(); }

int onlineart_open_lyrics(void) { return lvonlineart_open_lyrics(); }

int onlineart_open_artist(const char *name) {
    if (!ap_key(name)) return -1;
    return lvonlineart_open_artist(name);
}
