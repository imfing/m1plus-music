/* Reorder index helper shared by Edit-mode lists (patch/lvedit.c, patch/radio.c, patch/songs.c).
 *
 * Copyright (c) 2026 Xin. MIT licence (see LICENSE).
 */
#pragma once

/* Where row r is once row `from` has moved to `to` (the rows between shift by one). */
static inline int m1_moved(int r, int from, int to) {
    if (r == from) return to;
    if (from < to && r > from && r <= to) return r - 1;
    if (to < from && r >= to && r < from) return r + 1;
    return r;
}
