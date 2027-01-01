/* The shelves of albums or playlists on TIDAL's home and Explore pages and each feed's first tracks (patch/lvtdshelf.c): the rows, their covers,
 * the card's data. */
#pragma once
#include "libsrc.h"
#include "tdapi.h"
#include "lvpage.h"
#include "lvsrc.h"
#include "lvhost.h"

enum { LVTD_YEAR_NONE, LVTD_YEAR_UNDER, LVTD_YEAR_ONLY }; /* under an album's artist, or in its place */

#define LVTD_SHELF_FEW 5 /* what a shelf shows of a list its heading opens whole */
#define LVTD_BURST_MS 12u /* stationary visible-cover decode budget per tick */
#define LVTD_BURST_MAX 6 /* cap per tick when stationary */

typedef struct {
    void *win;
    int max; /* cells shown, 0: LVC_SHELF_MAX */
    lvc_shelf_data data; /* LVC_CUST_SHELF's `extra`; data.n 0: nothing to show */
    td_album_t album[LVC_SHELF_MAX]; /* lists: playlists, the artist being their count of tracks */
    unsigned char kind[LVC_SHELF_MAX]; /* TD_REC_* per cell */
    unsigned char art[LVC_SHELF_MAX]; /* a cover's state */
    const unsigned *px[LVC_SHELF_MAX]; /* it: one of the pictures all shelves share; NULL none, or taken away again */
    int place; /* the placeholder's cover_place_kind as the cells were last filled */
    ls_cpoll_t covers;
    char over[TD_TEXT], over_cover[TD_COVER]; /* what the shelf goes on from; "" nothing */
    unsigned *over_px;
    int over_art;
    int years; /* LVTD_YEAR_* */
    char year[LVC_SHELF_MAX][6];
} lvtd_shelf;

typedef struct {
    void *win;
    lvc_songs_data data; /* LVC_CUST_SONGS's `extra`; data.n 0: nothing to show */
    void *list; /* all the songs, a deque: a tap plays from there */
    int max; /* rows shown, 0: LVC_SONGS_MAX */
    lsrc_t s;
    unsigned char art[LVC_SONGS_MAX];
    unsigned *px; /* LVC_SONGS_MAX covers, then the placeholder; NULL without memory */
    int place;
} lvtd_songs;

void lvtd_shelf_begin(lvtd_shelf *s, void *win);
/* The line over the heading, before lvtd_shelf_set*: how the shelf comes from what the heading names, whose cover is cover. */
void lvtd_shelf_over(lvtd_shelf *s, const char *how, const char *cover);
/* The newest first. An album still there keeps its cover. */
void lvtd_shelf_set(lvtd_shelf *s, const char *head, const td_album_t *fresh, int n);
/* kind is TD_REC_PLAYLIST or TD_REC_MIX. */
void lvtd_shelf_set_lists(lvtd_shelf *s, const char *head, const td_playlist_t *fresh, int n, int kind);
/* Mixed Recent Activity (albums, playlists, mixes, circular artists). */
void lvtd_shelf_set_recent(lvtd_shelf *s, const char *head, const td_recent_t *fresh, int n);
void lvtd_shelf_set_mixed(lvtd_shelf *s, const char *head, const td_album_t *fresh, const unsigned char *kinds, int n);
/* Visible covers of a stationary shelf (up to *left within LVTD_BURST_MS from t0): a cover nobody scrolls to is not asked for. 1: it drew. Only for a shelf in or near the view: the
 * pictures are few (SHELF_POOL), and a shelf that is not worked on loses its own to those that are. */
int lvtd_shelf_work_burst(lvtd_shelf *s, unsigned t0, int *left);
int lvtd_shelf_work(lvtd_shelf *s);
int lvtd_shelf_h(const lvtd_shelf *s); /* LVC_CUST_SHELF's max_v */
void lvtd_tracks_line(td_album_t *a); /* a playlist's count of tracks as its second line */
void lvtd_shelf_open(const lvtd_shelf *s, int cell);
void lvtd_open_rec(const td_album_t *a, int kind); /* the page of an album, playlist, artist or mix (TD_REC_*) */
void lvtd_shelf_end(lvtd_shelf *s);
/* Before what LVC_CUSTOM_TAP's arg asks for: the page it opens comes out of the picture tapped. lvh_morph_clear after it. */
void lvtd_tap_from(int arg);

void lvtd_songs_begin(lvtd_songs *s, void *win);
/* fresh is the caller's list no longer. */
void lvtd_songs_set(lvtd_songs *s, const char *head, void *fresh);
int lvtd_songs_work_burst(lvtd_songs *s, unsigned t0, int *left);
int lvtd_songs_work(lvtd_songs *s); /* as lvtd_shelf_work; also notices another playing song */
/* LVC_CUSTOM_TAP on a song: `start` (NULL: the list's own) plays from it, its "..." opens the track sheet (1: that is up). */
int lvtd_songs_tap(lvtd_songs *s, int sub, lvp_start_t start);
void *lvtd_songs_row(const lvtd_songs *s, int row); /* its record, or NULL */
void lvtd_songs_end(lvtd_songs *s);
