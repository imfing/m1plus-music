/* TIDAL's LVGL pages: home (patch/lvtdhome.c), New, Top, Rising and Genres (patch/lvtd.c), a page of TIDAL's own
 * (patch/lvtdpage.c), an artist, TIDAL's or Subsonic's (patch/lvtdartist.c), sign-in and account (patch/lvtdauth.c). */
#pragma once
#include "libsrc.h"

#define LVTD_PILL_W 280 /* Sign In and Try Again */

enum { LVTD_NEW, LVTD_TOP, LVTD_RISING, LVTD_GENRES };

int lvtd_root_open(void);
int lvtd_browse_open(int what); /* LVTD_NEW ... */
int lvtd_page_open(const char *path,
                   const char *title); /* a page by its path (TD_K_FEED); from such a page: one level down */
const char *lvtd_why(int st, int code); /* why a list is empty, by its state */
/* The artist page of lib_td or lib_nd; an artist's row, which is copied; 0 up, -1 not. */
int lvtd_artist_open(const lib_src_t *src, void *row);
int lvtd_auth_open(void);
int lvtd_account_open(void);
/* Add to Playlist, TIDAL's own: the tracks ids ("1,2,3"); name is what New Playlist proposes, "" nothing. */
int lvtd_pl_pick(const char *ids, const char *name);
int lvtd_info_open(int is_album, const char *id, const char *title, const char *sub, const char *cover_uuid);
/* The same reader for a Subsonic artist's biography; cover is the artist's coverArt id. */
int lvtd_info_open_nd(const char *artist_id, const char *name, const char *cover);
