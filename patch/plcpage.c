/* M1+ Music Playlist Cover picker entry (docs/modules/plcover.md).
 *
 * Copyright (c) 2026 Xin. MIT licence (see LICENSE).
 *
 * UI lives in patch/lvextra_pages.c (lvplcover_open).
 */
#include "lvextra_pages.h"

int plcpage_open(int id, const char *name, const unsigned *key, int nk) {
    if (!name || !*name || nk < 0 || nk > 4 || (nk && !key)) return -1;
    return lvplcover_open(id, name, key, nk);
}
