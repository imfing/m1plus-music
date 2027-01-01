/* Downloaded TIDAL tracks copied to named, tagged files on the card (patch/tdexport.c).
 * UI thread. */
#pragma once

#define TDX_ROOT "/mnt/mmc/TIDAL"

/* How an export ended; NONE while one runs, and before the first. */
enum { TDX_END_NONE = 0, TDX_END_DONE, TDX_END_ALREADY, TDX_END_CANCELLED, TDX_END_FULL, TDX_END_FAILED };

/* album_id NULL: every download, here and in tdx_start. The downloads an export goes through; 0: none, or no card. */
int tdx_count(const char *album_id);
int tdx_start(const char *album_id); /* 0: started, -1: not */
void tdx_cancel(void);
/* What an export would do, looked up on a thread of its own. 0: started, 1: an earlier one still ends, ask again, -1: not.
 * The caller does not start an export meanwhile: both may mend the index. */
int tdx_check(const char *album_id);
/* 1: *todo songs would be written or added to, *have are there as they should be; 0: still looking, -1: cannot be told. */
int tdx_checked(int *todo, int *have);
void tdx_check_stop(void);
int tdx_running(int *done, int *total);
int tdx_ended(int *made); /* the last export, and how many songs it copied */
void tdx_seen(void); /* the page has shown that: no toast, though the page is left before the timer looks */

/* The Export page (patch/lvtdexport.c). While it shows, it tells the end itself; else a toast does. */
int lvtdx_open(const char *album_id); /* 0: up, -1: not (told in a toast) */
int lvtdx_shows(void);
