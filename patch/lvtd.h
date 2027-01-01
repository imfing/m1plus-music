/* TIDAL's LVGL pages: home (patch/lvtdhome.c), New, Top, Rising and Genres (patch/lvtd.c), a page of TIDAL's own
 * (patch/lvtdpage.c), an artist (patch/lvtdartist.c), sign-in and account (patch/lvtdauth.c). */
#pragma once

#define LVTD_PILL_W 280 /* Sign In and Try Again */

enum { LVTD_NEW, LVTD_TOP, LVTD_RISING, LVTD_GENRES };

int lvtd_root_open(void);
int lvtd_browse_open(int what); /* LVTD_NEW ... */
int lvtd_page_open(const char *path,
                   const char *title); /* a page by its path (TD_K_FEED); from such a page: one level down */
const char *lvtd_why(int st, int code); /* why a list is empty, by its state */
int lvtd_artist_open(void *row); /* an artist's row, which is copied; 0 up, -1 not */
int lvtd_auth_open(void);
int lvtd_account_open(void);
/* Add to Playlist, TIDAL's own: the tracks ids ("1,2,3"); name is what New Playlist proposes, "" nothing. */
int lvtd_pl_pick(const char *ids, const char *name);
int lvtd_info_open(int is_album, const char *id, const char *title, const char *sub, const char *cover_uuid);
