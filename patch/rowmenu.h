/* The track rows' "..." menu: Play Next, Play After, Add to Playlist, Favorite, Get Info (patch/rowmenu.c, docs/modules/rowmenu.md).
 *
 * Copyright (c) 2026 Xin. MIT licence (see LICENSE).
 * Shared by the pages of songs. A page paints the "..." in its own row painter (rowmenu_paint), hit-tests the zone itself
 * with its own press and drag rules (rowmenu_zone_x) and calls rowmenu_open_src for the row; the scrim, the bottom sheet and its five rows are widgets of the page's asset
 * (tools/pod_ui.py row_menu, last in z-order); nothing here adds a widget per row.
 */
#pragma once
#include "offsets.inc"
#include "libsrc.h"
#include "common.h"

typedef struct rowmenu rowmenu_t;

/* A page's "Add to Playlist" for the row `row` (its own one-row selection and the picker, patch/songops.c so_add). Called after the menu has closed. */
typedef void (*rowmenu_add_fn)(int row);

/* A stock playlist's "Remove from Playlist" (rowmenu_set_remove): called after the menu has closed with the menu's own copy of the row's record (its REC_ID is the playlist row's id; freed after the call). */
typedef void (*rowmenu_remove_fn)(void *rec);

/* The Queue page's sheet (rowmenu_open_queue): called once the sheet has closed with the row it opened for and the row of the sheet that was tapped (RMQ_*). */
typedef void (*rowmenu_queue_fn)(int row, int act);
#define RMQ_NEXT 0 /* Play Next */
#define RMQ_AFTER 1 /* Play After */
#define RMQ_REMOVE 2 /* Remove from Queue */
/* The Home pins' sheet (patch/pins.c, tools/pod_ui.py row_menu(pins=True)) is the same three-row sheet with other words and glyphs; its rows call back with these. */
#define RMP_PLAY RMQ_NEXT /* Play */
#define RMP_SHUFFLE RMQ_AFTER /* Shuffle */
#define RMP_UNPIN RMQ_REMOVE /* Unpin Playlist / Unpin Artist / Pin Artist (three-row sheet) */
/* The acts of a sheet opened with rowmenu_open_rows (the album sheet: Albums page, Home pins, Recently Played, the album page's "..."): what its rows call back with. */
#define RMA_PLAY 0
#define RMA_SHUFFLE 1
#define RMA_PIN 2 /* Pin / Unpin Album (Unpin Playlist / Artist / Song on Home) */
#define RMA_ADD 3 /* Add to Playlist */
#define RMA_NEXT 4
#define RMA_AFTER 5
#define RMA_SELECT 6 /* the album page's Select */
/* A row of a sheet opened with rowmenu_open_rows: its words, its glyph and the act it calls back with; text NULL (RM_GROUP) is a group break: a hairline between two groups, none inside one. */
typedef struct {
    const char *text, *glyph;
    int act;
} rowmenu_row_t;
#define RM_GROUP {(const char *)0, (const char *)0, -1}

struct rowmenu_slot {
    rowmenu_t *rm;
    int k; /* 0 Play Next, 1 Play After, 2 Add to Playlist, 3 Favorite, 4 Get Info, 5 Pin Song, 6 Remove from Playlist */
};

#define RM_RED_GLYPH "pod_ic_remove_red" /* Remove from Playlist: its words are red too */

/* A page that has no widgets for the menu shows it itself (rowmenu_bind_view): n rows, translated, and RM_GROUP breaks, as the popup or as the sheet; rows NULL: the menu closes. A row tapped is
 * rowmenu_tap with its act; one closed by a touch beside it rowmenu_close. */
typedef void (*rowmenu_show_fn)(const rowmenu_row_t *rows, int n, int popup);

struct rowmenu {
    void *win, *scrim, *card;
    rowmenu_show_fn show; /* rowmenu_bind_view; the rows' words and glyphs are then in text[] and glyph[] */
    const char *text[RM_ROWS], *glyph[RM_ROWS];
    void *item[RM_ROWS];
    void *hair
        [RM_HAIRS]; /* the hairlines between groups (rm_hair0..1), placed at every open; NULL: an asset without them (no lines) */
    void *label[RM_ROWS]; /* the rows' labels (the popup measures them) */
    int nitems; /* the rows the asset has (RM_ROWS, RM_QUEUE_ROWS, RM_ALBUM_ROWS) */
    int popup; /* rowmenu_bind_view: shown as the popup, not as the sheet */
    signed char act[RM_ROWS]; /* what row i calls back with (rowmenu_open_rows; i itself for the Queue / pins sheets) */
    void *
        dots; /* the "..." as a RGBA bitmap (RM_DOTS_PX square, RM_DOTS_RGB with the image's coverage as alpha); NULL: the page has no "..." */
    void *
        rows; /* a deque of one stSongInfo, the row the open menu is for (a copy: the page's list may be replaced under the menu) */
    int fav; /* the open menu's row is a favourite (stock myfav) */
    int on; /* the "..." is shown: the assets are there */
    int open;
    int row; /* the page's index of the row */
    rowmenu_add_fn add;
    rowmenu_queue_fn queue; /* the Queue page's sheet is open (three rows: RMQ_*), this is what its rows call */
    int alt; /* the sheet shows rows of rowmenu_open_rows (their acts in act[]); on the track sheet its words are put back at the next rowmenu_open_src */
    int queued; /* bound by rowmenu_bind_queue (three rows, the Queue page's) or rowmenu_bind_album (six rows) */
    struct rowmenu_slot slot[RM_ROWS];
    /* A source's row (rowmenu_open_src): the third row is Download / Cancel Download / Remove Download in place of Add to Playlist, Favorite and its toast go through the source. */
    const lib_src_t *src; /* NULL: the stock library */
    int pin; /* the open menu has the Pin Song row: a song of the card (no source), the asset has the row */
    rowmenu_remove_fn remove; /* the page's Remove from Playlist (rowmenu_set_remove), NULL: the page has no such row */
    int rm_row; /* the open menu has the Remove from Playlist row */
    int no_next; /* set by the page before each rowmenu_open_src: the track sheet leaves out Play Next and Play After and the break before them (the Folders page when upnext_add would refuse) */
    int dl; /* the third row's action for a source: LS_ACT_DOWNLOAD / LS_ACT_CANCEL_DL / LS_ACT_DELETE_DL */
};

/* Looks up and binds the widgets of the page's window and makes the "..." bitmap. 1 when the "..." can be shown (assets found, M1+ Music not switched off), else 0
 * (the page then paints no "..." and takes no tap for it; it works as before). Call once, after the window opened. */
int rowmenu_bind(rowmenu_t *rm, void *win);

/* The Queue page's menu: the same widgets and the same sheet with three rows only (Play Next, Play After, Remove from Queue; the page's asset, tools/pod_ui.py row_menu(queue=True)). */
int rowmenu_bind_queue(rowmenu_t *rm, void *win);

/* The album long-press sheet's widgets: RM_ALBUM_ROWS (6) rows (tools/pod_ui.py row_menu(album=True)), opened with rowmenu_open_album or rowmenu_open_rows. */
int rowmenu_bind_album(rowmenu_t *rm, void *win);

/* The track sheet, or the popup, that the page shows itself. */
void rowmenu_bind_view(rowmenu_t *rm, void *win, int popup, rowmenu_show_fn show);
void rowmenu_tap(rowmenu_t *rm, int act);

/* Opens the three-row Queue or pins sheet (rows 0 and 1, a hairline, row 2) for its row `row`; `fn(row, act)` with act the row's index (RMQ_* / RMP_*) runs after the sheet has closed, when a
 * row of it is tapped. 1 when open. */
int rowmenu_open_queue(rowmenu_t *rm, int row, rowmenu_queue_fn fn);

/* Opens the sheet with the n entries of `rows` (rows and RM_GROUP breaks, top to bottom) on any bound menu with enough rows: the asset's rows are worded in order, the glass is as high as the
 * rows, a hairline marks each group break. `fn(row, act)` with the tapped row's act runs after the sheet has closed. 1 when open. */
int rowmenu_open_rows(rowmenu_t *rm, int row, const rowmenu_row_t *rows, int n, rowmenu_queue_fn fn);

/* The toast of upnext_add's return status (`r`, with `after` 0 Play Next / 1 Play After): UPNEXT_ADDED -> "Playing Next" / "Added to Queue", refusal -> translated reason, UPNEXT_STARTED -> none. */
void rowmenu_upnext_toast(int r, int after);

/* The track sheet's Play Next and Favorite / Undo Favorite for a card song, with their toasts, without the sheet. */
void rowmenu_song_next(void *rec);
void rowmenu_song_favorite(void *rec);

/* The album sheet (Play, Shuffle | Pin Album / Unpin Album by `pinned`, Add to Playlist | Play Next, Play After) through rowmenu_open_rows, on the album asset or the track sheet's (rowmenu_open_src
 * puts the track words back). `fn(row, act)` with act RMA_* runs after the sheet has closed. 1 when open. */
int rowmenu_open_album(rowmenu_t *rm, int row, int pinned, rowmenu_queue_fn fn);

/* The playlist sheet: the album sheet's six rows with Pin Playlist / Unpin Playlist (by `pinned`), on the album asset. `fn(row, act)` with act RMA_* runs after the sheet has closed. 1 when open. */
int rowmenu_open_playlist(rowmenu_t *rm, int row, int pinned, rowmenu_queue_fn fn);
#define RM_PLAYLIST_ROWS 8 /* its rows and group breaks */
int rowmenu_playlist_rows(int pinned, rowmenu_row_t out[RM_PLAYLIST_ROWS]);
int rowmenu_album_rows(int pinned, rowmenu_row_t out[RM_PLAYLIST_ROWS]); /* the album sheet's */

/* Frees the bitmap and the row copy (the window's destroy). */
void rowmenu_free(rowmenu_t *rm);

/* The "..." is shown (the page's text end and hit test follow this). */
static inline int rowmenu_on(const rowmenu_t *rm) { return rm->on; }

/* The left edge of the "..." zone whose right edge is `right` (RM_MORE_RIGHT, or RM_MORE_RIGHT_RAIL beside the Songs page's rail). */
int rowmenu_zone_x(int right);

/* Where the text of a row ends: RM_INK_GAP before the glyph's ink, for the zone whose right edge is `right` and `flush` as rowmenu_paint takes them. */
int rowmenu_text_end(int right, int flush);

/* The long press (RM_LONG_MS): a page calls rowmenu_hold_start from its press on a row; when the time is up `fn(row)` runs (the page clears its press and calls its open). The page stops it on a
 * release, an abort and a move of SC_DRAG_PX or more (rowmenu_hold_move with the press point); rowmenu_close and rowmenu_free stop it too. */
typedef void (*rowmenu_hold_fn)(int row);
void rowmenu_hold_start(int row, rowmenu_hold_fn fn);
void rowmenu_hold_stop(void);
void rowmenu_hold_move(const m1_tap_t *t, void *e);

/* The "..." of a row whose top is at y (the page's paint coordinates) in the zone whose right edge is `right`, cut to [0, view_h) like the chevrons. `flush` 0: centred in the
 * zone; `flush` 1: its bitmap's right edge on `right` (the Songs page beside the A-Z rail). */
void rowmenu_paint(void *canvas, const rowmenu_t *rm, int right, int flush, int y, int row_h, int view_h);
/* A bitmap of the "..."'s size from a white-on-transparent image of that size (the "...": rm_dots; the picker's tick: sg_pdone), its colour rgb (A<<24 | B<<16 | G<<8 | R, the alpha the
 * image's coverage). NULL where it cannot be made. The caller destroys it. */
void *rowmenu_make_glyph(void *win, const char *image, unsigned rgb);
/* The same from an image `size` px square (an Edit mode's reorder handle, sg_handle: SG_HANDLE_PX). */
void *rowmenu_make_bmp(void *win, const char *image, unsigned size, unsigned rgb);

/* Opens the sheet for the row `row` whose record is `rec`; `add` is the page's Add to Playlist; src is the row's library source (NULL or &lib_stock: the card's library).
 * 1 when the menu is open, 0 when it cannot be (no "...", no memory). The five rows: Play Next, Play After (the source's queue record through upnext_add; an undownloaded DSD row asks
 * "Download to Play?" first), Download / Cancel Download / Remove Download by the row's state, Favorite / Undo Favorite (the source's star), Get Info (the page for the source's data). */
int rowmenu_open_src(rowmenu_t *rm, int row, void *rec, rowmenu_add_fn add, const lib_src_t *src);

/* Closes the menu and drops the row copy. */
void rowmenu_close(rowmenu_t *rm);

/* The page's Remove from Playlist (a stock playlist's songs page, patch/songs.c): the sheet then has the row last (after Pin Song when that shows) for a playlist song record (PL_SONG_ROW). Call after rowmenu_bind; NULL takes it away. */
void rowmenu_set_remove(rowmenu_t *rm, rowmenu_remove_fn fn);
