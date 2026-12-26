/* The Subsonic Folders browser entry point (docs/modules/subsonic.md "Folders"):
 * the page itself is drawn by patch/lvnd.c (lvnd_folders_open).
 *
 * Copyright (c) 2026 Xin. MIT licence (see LICENSE).
 */
#include "entries.h"

/* Open the Subsonic Folders browser (LVGL, patch/lvnd.c). 0 once it is up, -1 when it could not open. */
int nd_folders_open(void) { return lvnd_folders_open(); }
