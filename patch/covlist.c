/* M1+ Music Missing Covers list entry (docs/modules/coverart.md).
 *
 * Copyright (c) 2026 Xin. MIT licence (see LICENSE).
 *
 * UI lives in patch/lvextra_pages.c (lvcovlist_open).
 */
#include "lvextra_pages.h"

int covlist_open(int kind, const unsigned short *idx, unsigned n) { return lvcovlist_open(kind, idx, n); }
