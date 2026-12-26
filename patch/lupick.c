/* M1+ Music Update Library folder picker entries (docs/modules/libupdate.md).
 *
 * Copyright (c) 2026 Xin. MIT licence (see LICENSE).
 *
 * UI lives in patch/lvedit.c (lvlupick_open / lvlupick_scan_done).
 */
#include "lvedit.h"

void lp_scan_done(void) { lvlupick_scan_done(); }

int lupick_open(void) { return lvlupick_open(); }
