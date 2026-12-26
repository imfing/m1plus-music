/* The Subsonic root page entry point and shared sync-age formatting (docs/modules/subsonic.md):
 * the page itself is drawn by patch/lvnd.c (lvnd_root_open); nd_synced_line is shared with
 * patch/ndserver.c and patch/lvnd.c.
 *
 * Copyright (c) 2026 Xin. MIT licence (see LICENSE).
 */
#include "offsets.inc"
#include "stock.h"
#include "i18n.h"
#include "podcasts.h"
#include "sbapi.h"
#include "entries.h"

/* "Synced 5m ago" (the age as the Podcasts dates say it), "Synced just now" under a minute, or "Not synced yet". */
void nd_synced_line(char *out, unsigned size) {
    unsigned songs, when, now = (unsigned)time((long *)0);
    int trunc;
    char age[40];
    if (!sba_summary(&songs, &when, &trunc)) {
        snprintf(out, size, "%s", TR("Not synced yet"));
        return;
    }
    age[0] = 0;
    if (when <= now && now - when >= 60) pc_when(when, now, age, sizeof age);
    if (age[0])
        snprintf(out, size, TR("Synced %s"), age);
    else /* under a minute (or a clock set back) */
        snprintf(out, size, "%s", TR("Synced just now"));
}

/* Open the Subsonic root page (LVGL, patch/lvnd.c). 0 once it is up, -1 when it could not open. */
int nd_root_open(void) { return lvnd_root_open(); }
