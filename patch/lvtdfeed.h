/* A page TIDAL puts together itself (td_feed_t: For You, a mood) as rows of a card page: a shelf, a few songs, picture tiles
 * or links per group (patch/lvtdfeed.c). The home has two of them among other rows; patch/lvtdpage.c shows one alone. */
#pragma once
#include "lvtdshelf.h"

#define LVTD_FEED_SHELVES 16
#define LVTD_FEED_SONGS 4
#define LVTD_FEED_ROWS 96
#define LVTD_FEED_ROOM 3 /* rows of songs a group shows */

typedef struct {
    void *win;
    char key[TD_PATH];
    unsigned ver;
    int whole; /* what is shown is not the first part of one still on its way */
    int at, max; /* its shelves' first number (lvc_shelf_data), and how many it may have */
    td_feed_t feed;
    lvtd_shelf *shelf; /* max of them; a stable address: the cover pool points there */
    lvtd_songs songs[LVTD_FEED_SONGS];
    char shelf_title[LVTD_FEED_SHELVES][TD_TEXT]; /* a shelf that shows another group starts at its first cover */
    int nshelf, nsongs, rows;
    struct {
        unsigned char what;
        short group, k; /* k: which shelf, songs or link */
    } row[LVTD_FEED_ROWS];
    lvc_tile tile[TD_GROUP_MAX];
    lvc_tiles_data tiles;
    unsigned *pic; /* the tiles' pictures, then the placeholder */
    unsigned char art[TD_GROUP_MAX];
    int place;
    ls_cpoll_t covers;
} lvtd_feed;

void lvtd_feed_begin(lvtd_feed *f, void *win, const char *key, int at, int max);
int lvtd_feed_ask(lvtd_feed *f); /* asks for it when it is due; its state */
void lvtd_feed_read(lvtd_feed *f); /* its rows as they are now; what was there stays while there is nothing */
void lvtd_feed_item(const lvtd_feed *f, int row, lvc_item *out);
int lvtd_feed_tap(lvtd_feed *f, int row, int sub); /* sub -1: LVC_TAP. 1: a song's menu is up */
int lvtd_feed_work_burst(lvtd_feed *f, int first, unsigned t0, int *left);
int lvtd_feed_work(lvtd_feed *f, int first); /* first: the page's row of its row 0. As lvtd_shelf_work_burst */
void lvtd_feed_retry(lvtd_feed *f); /* re-check missing or pending covers on return */
void lvtd_feed_end(lvtd_feed *f);

/* The list page of a feed or a group (TD_EX_*). */
void lvtd_list_open(int ex, const char *path, const char *title);
