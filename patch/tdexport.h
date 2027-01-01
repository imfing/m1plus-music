/* Downloaded TIDAL tracks copied to named, tagged files on the card (patch/tdexport.c).
 * UI thread. */
#pragma once

#define TDX_ROOT "/mnt/mmc/TIDAL"

/* album_id NULL: every download. 0: started; the end is told in a toast. -1: not (told too). */
int tdx_start(const char *album_id);
void tdx_cancel(void);
int tdx_running(int *done, int *total);
