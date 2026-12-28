/* Cover tiles: Home's Recently Played and pins (patch/recent.c, patch/pins.c) and a playlist's header on the Songs page
 * (patch/lvsongs.c). The covers are decoded here into bitmaps, one a call; LVGL draws them (lvh_pixels).
 *
 * Copyright (c) 2026 Xin. MIT licence (see LICENSE).
 *
 *   tiles    grid_tile_t: a cell's cover, a bitmap made once from the Cover Flow cache file (cc_url; box-reduced by cc_decode) or
 *            the placeholder.
 *   ring     grid_tile: a fixed ring keyed by the user's album number; the least recently used one outside the window the user
 *            protects is replaced.
 *   loader   grid_art makes ONE cover (the user decides when).
 *   corners  g->round: the radius of the cover's corners in px, in the bitmap's alpha (g->blend) or blended into black.
 */
#pragma once

#include "plcover.h"

#define GRID_CELL_H (GRID_COVER + GRID_TITLE_GAP + GRID_TITLE_H + GRID_SUB_H)
#define GRID_PITCH (GRID_CELL_H + GRID_ROW_GAP) /* row to row */
#define GRID_LIST_W 320 /* the view's width */
/* The wall's covers (offsets.inc GRID_WALL_*): the side and the gap between covers (and rows) for 3 or 4 a row. */
#define GRID_WALL_GAP(c) ((c) == 3 ? GRID_WALL_GAP3 : GRID_WALL_GAP4)
#define GRID_WALL_SIDE(c) ((GRID_LIST_W - 2 * GRID_WALL_EDGE - ((c) - 1) * GRID_WALL_GAP(c)) / (c))
#define GRID_PLACEHOLDER "p_default" /* the 254 px no-cover tile (tools/mod_icons.py nocover), as Cover Flow's */
#define GRID_FOLDER \
    "p_folder" /* the same tile with a folder glyph for the note: a pinned folder with no cover (tools/mod_icons.py FOLDER_COVER) */
#define GRID_GREY 0xff2b2b2bu
#define GRID_MAX_ROUND 22 /* the largest corner radius (the Search page's round artist thumbnails: half of 44) */

typedef struct {
    int album; /* the user's album number + 1; 0 = free */
    unsigned stamp;
    unsigned ckey; /* the cover key (cc_album_key of the album row: the cache file's name) */
    void *bmp; /* the cover, side x side RGBA, once decoded */
    int art; /* 0 not tried, 1 bmp is the cover, 2 no cache file / no picture: the placeholder */
    unsigned qkey
        [4]; /* a mosaic tile (grid_mosaic): the distinct cover keys, nq of them (0..4), qi of them already placed in bmp */
    int nq, qi, qok; /* qok: how many of the qi placed decoded */
    unsigned
        cov; /* a playlist tile: the sig of the chosen cover it was made for (plc_t.sig), 0 the mosaic; the owner compares it to see a cover change */
    int nm; /* a chosen cover with the Name on Cover flag (grid_plc sets it, grid_free_art clears it): the page draws the playlist's name on it */
} grid_tile_t;

typedef struct {
    void *win; /* the page's window (the image loader wants one) */
    int side; /* the cover size (GRID_COVER, or the Albums list mode's) */
    int round; /* corner radius in px, 0: square */
    int blend; /* 1: the corners are cut in the bitmap's alpha (drawn over a background that changes, the Albums list's
                                    * pressed row); 0: blended into black once, the tile opaque (both grids lie on black) */
    unsigned char corner[GRID_MAX_ROUND * GRID_MAX_ROUND]; /* the top left corner's coverage outside the arc, 0..255 */
    grid_tile_t *tiles; /* n tiles, heap */
    int n;
    void *placeholder; /* bitmap of the disc */
    unsigned clock;
    /* the file of a cover key as "file://<path>" into out (80 bytes), NULL when there is none; NULL here: the Cover Flow cache file (cc_url). A source's page sets it. */
    const char *(*url)(char *out, unsigned key);
} grid_t;

/* n tiles on the heap; 0 when there is no memory (the grid is then unusable: grid_free it). side and round as above. */
int grid_init(grid_t *g, void *win, int n, int side, int round);
/* The cover size and corners (round clamped to GRID_MAX_ROUND; blend as above). Call grid_drop first when tiles exist: they were made for the old shape. */
void grid_shape(grid_t *g, int side, int round, int blend);
void grid_free(grid_t *g);
void grid_drop(grid_t *g); /* every tile and the placeholder dropped (the cover size changes) */
void grid_placeholder(grid_t *g); /* the placeholder bitmap: the theme's disc reduced like a cover, else flat grey */
void grid_free_art(grid_tile_t *t);

/* The tile of album a: the one it has, else a free one, else the least recently used one outside [lo, hi] (the window). *fresh is 1 when
 * the tile was just reset: the caller then sets its cover key. */
grid_tile_t *grid_tile(grid_t *g, int a, int lo, int hi, int *fresh);
/* The cover from the cache file of t->ckey (t->art 1), else the placeholder (t->art 2); a bitmap that cannot be made also gives 2. */
void grid_art(grid_t *g, grid_tile_t *t);
/* The same from a picture file at url ("file://<path>", any size the stock loader takes; NULL: no picture, the placeholder): the Podcasts page's covers. The caller has checked the size (pc_cover_ok). */
void grid_art_url(grid_t *g, grid_tile_t *t, const char *url);
/* The cover from the asset image `name` (a resource such as "p_folder", not a file), reduced like a cover and rounded: t->art 1 with its own bitmap, else 2 (the shared placeholder). */
void grid_art_res(grid_t *g, grid_tile_t *t, const char *name);

/* A mosaic cover (the Playlists page): the tile's nq distinct cover keys qkey[] (the caller sets them, qi 0), ONE source decoded per call into
 * tmp (side / 2 squared words, the caller's) and placed in its quadrants; the covers repeat to fill four quadrants (1: the one cover full size,
 * 2: A B / B A, 3: A B / C A, 4: A B / C D). The tile's bitmap exists, unfinished, until the last call, which rounds the corners and sets
 * art 1; 0 keys, or a bitmap that cannot be made, give art 2 (the placeholder). A source that does not decode leaves its quadrants grey; when none
 * decoded the last call drops the bitmap and gives art 2 too (a grey square is no cover). */
void grid_mosaic(grid_t *g, grid_tile_t *t, unsigned *tmp);
/* Source i of a mosaic of nq (2..4) into its quadrants of px (side squared), grey where it does not decode; 1 when it did. */
int grid_quad(void *win, const char *file, unsigned *px, int side, int nq, int i, unsigned *tmp);
/* A playlist's chosen cover (patch/plcover.h) as the whole tile in one call: plc_art at the grid's side, the rounded corners, art 1 (art 2 without memory). */
void grid_plc(grid_t *g, grid_tile_t *t, const plc_t *c);
/* A playlist's mosaic: the first (up to) four distinct albums of its songs that have a Cover Flow cache file, as cache keys in key[4], and how many (0..4). From the
 * first PL_SCAN songs of the list `songs` (a stock song list); the key is the cc_album_key of the song (its artist and album as the playlist stored them), and when
 * that has no file the album of that name in `albums` (the library's copy, cc_albums; NULL: no lookup), whose record carries the artist the cache key was made from.
 * *miss (NULL: not wanted) is set to 1 when a scanned song's album had a key but no file under any of them (the file may be written later), else 0.
 * Shared by the Playlists page (one playlist a tick) and the Songs page's playlist header. */
int grid_mosaic_keys(void *songs, void *albums, unsigned *key, int *miss);

/* The stock list `list` (count rows, the first record `first`) is still the one in *pdeq_showlist (cur). */
static inline int grid_list_same(void *cur, void *list, unsigned count, void *first) {
    return list && cur == list && deque_size(cur) == count && (!count || deque_at(cur, 0) == first);
}
