/* The track rows' "..." menu (patch/rowmenu.c, docs/modules/rowmenu.md).
 * Shared by the pages of songs: the page's view shows the rows it is given (rowmenu_bind_view) and hands a tapped one back (rowmenu_tap).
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

/* A sheet of the page's own rows (rowmenu_open_rows): called once the sheet has closed with the row it opened for and the act of the row tapped. */
typedef void (*rowmenu_queue_fn)(int row, int act);
/* The Queue page's sheet (patch/lvqueue.c). */
#define RMQ_NEXT 0 /* Play Next */
#define RMQ_AFTER 1 /* Play After */
#define RMQ_REMOVE 2 /* Remove from Queue */
/* The acts of a sheet opened with rowmenu_open_rows (the album sheet: Albums page, Home pins, Recently Played, the album page's "..."): what its rows call back with. */
#define RMA_PLAY 0
#define RMA_SHUFFLE 1
#define RMA_PIN 2 /* Pin / Unpin Album (Unpin Playlist / Artist / Song on Home) */
#define RMA_ADD 3 /* Add to Playlist */
#define RMA_NEXT 4
#define RMA_AFTER 5
#define RMA_SELECT 6 /* the album page's Select */
#define RMA_FAV 7 /* Favorite / Undo Favorite on a source album page */
#define RMA_ARTIST 8 /* Go to Artist on the album page */
#define RMA_INFO 9 /* Album Info (review) on a TIDAL album page */
#define RMA_DELETE_DL 10 /* Remove downloaded album tracks on a TIDAL album page */
#define RMA_CANCEL_DL 11 /* a row of TIDAL's Downloading page */
#define RMA_EXPORT 12 /* a downloaded TIDAL album (patch/tdexport.h) */
/* A row of a sheet opened with rowmenu_open_rows: its words, its glyph and the act it calls back with; text NULL (RM_GROUP) is a group break: a hairline between two groups, none inside one. */
typedef struct {
    const char *text, *glyph;
    int act;
} rowmenu_row_t;
#define RM_GROUP {(const char *)0, (const char *)0, -1}
#define RM_PAGE (-2) /* the act of a break after which the sheet's second page starts (the track sheet only) */

#define RM_RED_GLYPH "pod_ic_remove_red" /* Remove from Playlist / Queue */
#define RM_TRASH_GLYPH "pod_ic_trash_red" /* Remove Download on a sheet */
#define RM_TRASH_CARD_GLYPH "pod_ic_vstrash" /* and on a card */
int rowmenu_red(const char *glyph); /* one of those: the row's words are red too */

/* The page shows the menu: n rows, translated, and RM_GROUP / RM_PAGE breaks, as the popup or as the sheet; rows NULL: the menu closes. A row tapped is
 * rowmenu_tap with its act; one closed by a touch beside it rowmenu_close. */
typedef void (*rowmenu_show_fn)(const rowmenu_row_t *rows, int n, int popup);

#define RM_SLOTS \
    11 /* internal row slots: 0..6 (RM_ROWS) + Radio (7), Go to Album (8), Go to Artist (9), TIDAL Add to Playlist (10) */
#define RM_RADIO_ROW 7
#define RM_ALBUM_ROW 8
#define RM_ARTIST_ROW 9
#define RM_TD_ADD_ROW 10

struct rowmenu {
    rowmenu_show_fn show;
    const char *text[RM_SLOTS],
        *glyph
            [RM_SLOTS]; /* by row: 0 Play Next, 1 Play After, 2 Add to Playlist, 3 Favorite, 4 Get Info, RM_PIN_ROW, RM_REMOVE_ROW, RM_RADIO_ROW, RM_ALBUM_ROW, RM_ARTIST_ROW */
    int popup; /* shown as the popup, not as the sheet */
    signed char act[RM_SLOTS]; /* what row i calls back with (rowmenu_open_rows) */
    void *
        rows; /* a deque of one stSongInfo, the row the open menu is for (a copy: the page's list may be replaced under the menu) */
    int fav; /* the open menu's row is a favourite (stock myfav) */
    int on; /* bound */
    int open;
    int row; /* the page's index of the row */
    rowmenu_add_fn add;
    rowmenu_queue_fn queue; /* what the rows of rowmenu_open_rows call */
    int alt; /* the sheet shows rows of rowmenu_open_rows (their acts in act[]); on the track sheet its words are put back at the next rowmenu_open_src */
    /* A source's row (rowmenu_open_src): the third row is Download / Cancel Download / Remove Download in place of Add to Playlist, Favorite and its toast go through the source. */
    const lib_src_t *src; /* NULL: the stock library */
    int pin; /* the open menu has the Pin Song row: a song of the card (no source) */
    rowmenu_remove_fn remove; /* the page's Remove from Playlist (rowmenu_set_remove), NULL: the page has no such row */
    int rm_row; /* the open menu has the Remove from Playlist row */
    int no_next; /* set by the page before each rowmenu_open_src: the track sheet leaves out Play Next and Play After and the break before them (the Folders page when upnext_add would refuse) */
    int no_album; /* set by the album page: omit Go to Album on a track sheet inside its own album */
    int dl; /* the third row's action for a source: LS_ACT_DOWNLOAD / LS_ACT_CANCEL_DL / LS_ACT_DELETE_DL */
};

/* The track sheet, or the popup, shown by `show`. Call once, after the window opened. */
void rowmenu_bind_view(rowmenu_t *rm, int popup, rowmenu_show_fn show);
void rowmenu_tap(rowmenu_t *rm, int k); /* row k (the act `show` was given with it) */

/* Opens the sheet with the n entries of `rows` (rows and RM_GROUP breaks, top to bottom; at most RM_ROWS rows). `fn(row, act)` with the tapped
 * row's act runs after the sheet has closed. 1 when open. */
int rowmenu_open_rows(rowmenu_t *rm, int row, const rowmenu_row_t *rows, int n, rowmenu_queue_fn fn);

/* The toast of upnext_add's return status (`r`, with `after` 0 Play Next / 1 Play After): UPNEXT_ADDED -> "Playing Next" / "Added to Queue", refusal -> translated reason, UPNEXT_STARTED -> none. */
void rowmenu_upnext_toast(int r, int after);

/* The track sheet's Play Next and Favorite / Undo Favorite for a card song, with their toasts, without the sheet. */
void rowmenu_song_next(void *rec);
void rowmenu_song_favorite(void *rec);

/* The album sheet (Play, Shuffle | Pin Album / Unpin Album by `pinned`, Add to Playlist | Play Next, Play After) through rowmenu_open_rows (rowmenu_open_src
 * puts the track words back). `fn(row, act)` with act RMA_* runs after the sheet has closed. 1 when open. */
int rowmenu_open_album(rowmenu_t *rm, int row, int pinned, rowmenu_queue_fn fn);

/* The playlist sheet: the album sheet's six rows with Pin Playlist / Unpin Playlist (by `pinned`). `fn(row, act)` with act RMA_* runs after the sheet has closed. 1 when open. */
int rowmenu_open_playlist(rowmenu_t *rm, int row, int pinned, rowmenu_queue_fn fn);
#define RM_PLAYLIST_ROWS 8 /* its rows and group breaks */
int rowmenu_playlist_rows(int pinned, rowmenu_row_t out[RM_PLAYLIST_ROWS]);
int rowmenu_album_rows(int pinned, rowmenu_row_t out[RM_PLAYLIST_ROWS]); /* the album sheet's */

/* Frees the row copy (the window's destroy). */
void rowmenu_free(rowmenu_t *rm);

/* The menu is bound: a row can open it. */
static inline int rowmenu_on(const rowmenu_t *rm) { return rm->on; }

/* A size x size bitmap from a white-on-transparent image of that size (the picker's tick: sg_pdone; an Edit mode's reorder handle: sg_handle), its colour rgb
 * (A<<24 | B<<16 | G<<8 | R, the alpha the image's coverage). NULL where it cannot be made. The caller destroys it. */
void *rowmenu_make_bmp(void *win, const char *image, unsigned size, unsigned rgb);

/* Opens the sheet for the row `row` whose record is `rec`; `add` is the page's Add to Playlist; src is the row's library source (NULL or &lib_stock: the card's library).
 * 1 when the menu is open, 0 when it cannot be (not bound, open already, no memory). A source's rows: Play Next, Play After (the source's queue record through upnext_add; an undownloaded DSD row asks
 * "Download to Play?" first), Download / Cancel Download / Remove Download by the row's state, Favorite / Undo Favorite (the source's star), Get Info (the page for the source's data). */
int rowmenu_open_src(rowmenu_t *rm, int row, void *rec, rowmenu_add_fn add, const lib_src_t *src);

/* Closes the menu and drops the row copy. */
void rowmenu_close(rowmenu_t *rm);

/* The page's Remove from Playlist (a stock playlist's songs page, patch/songs.c): the sheet then has the row last for a playlist song record (PL_SONG_ROW). Call after rowmenu_bind_view; NULL takes it away. */
void rowmenu_set_remove(rowmenu_t *rm, rowmenu_remove_fn fn);
