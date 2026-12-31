/* The Playlists page (patch/playlists.c, docs/modules/playlists.md). */
#pragma once
#include "libsrc.h"

/* The Playlists page over a library source: the grid (mosaics of the tracks' covers via src->cover, "N tracks") from src->list(LS_PLAYLISTS, NULL), a tap on a playlist opens its page
 * (songs_open_src_in, the Songs page of its tracks) or, if that does not open, plays it in order through so_play_src. Read-only for a non-stock source: no list-plus button (New Playlist, Import, Export, Delete Playlists,
 * Clean Up). A change of src->gen() reads again. src NULL or &lib_stock is playlists_open (today's page). 0 once up, < 0 where the window did not open. */
int playlists_open_src(const lib_src_t *src);
/* The same over src->list(LS_PLAYLISTS, scope), in the order it gives; the row is copied. */
int playlists_open_src_in(const lib_src_t *src, void *scope);

int playlists_open(void); /* Playlists, a grid of mosaics of each playlist's covers */
int playlists_pick(void); /* the page in pick mode; 0 open, < 0 not */

/* For the page drawn by LVGL (patch/lvplaylists.c): this page's data and actions on the stock playlists. */
#define PL_SIG 9 /* playlists_sig: three files, three words each */
void *playlists_stock_list(void);
int playlists_same(void *old, void *fresh, unsigned n); /* the same ids and names, in order */
int playlists_sig(unsigned sig[PL_SIG]); /* the database's state; 0: not known */
void playlists_metasig(unsigned sig[3]); /* the times' state */
unsigned *playlists_order(void *pls, unsigned n, int sort, int rev, int *unplayed);
int playlists_sort_read(int *rev), playlists_sort_write(int sort, int rev);
int playlists_use_grid(void);
int playlists_scan(int id, void *albums, unsigned key[4], int *nk, int *songs, void **list_out);
void playlists_open_songs(int id, const char *name);
void playlists_new(void *win, void (*changed)(void)), playlists_over_end(void);
void playlists_import(void *before), playlists_export(void);
int playlists_make(const char *name); /* stock's New Playlist, with its toasts: the id, < 0 not made */
/* Delete Playlists after the stock confirm: bit k of slots marks position k of `shown`. 1: the list is to be read again. */
int playlists_delete(void *shown, const unsigned char *slots, unsigned nsel);
int lvpick_open(void); /* patch/lvpick.c: the Add to Playlist picker drawn by LVGL; 0 once it is up */
void *playlists_star(void), *playlists_partial(void); /* the picker's Favourites glyph and partial mark, bitmaps */
