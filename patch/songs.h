/* The Songs page's rules (patch/songs.c, docs/modules/songs.md), for the page drawn by LVGL over the same local lists
 * (patch/lvsongs.c). */
#pragma once

#define SONGS_RV_MAX 60 /* albums kept in Recently Added's albums view */

/* A local list: its class and what the stock query of the class needs. */
typedef struct {
    int cls, pl_id; /* pl_id: a playlist's id; a genre's or an artist split's: its Unknown row */
    int split, gsplit; /* an artist split's or a genre split's list */
    const char *name; /* a playlist's or a genre's; an artist split's */
    const unsigned char *ci; /* an artist's or composer's browsing record */
    void *album; /* an album's tracks, for Select: its row (stock's loadAlbumdetailList) */
    unsigned from; /* the class of the list that row is of */
    int own; /* the page has it in an order of its own (songs_sort): what is shown is what plays */
} songs_list_t;

void songs_classinfo(const songs_list_t *l); /* the browsing record put back */
int songs_query(const songs_list_t *l); /* the class query into *pdeq_showlist; > 0: there is a list */
const char *songs_name(void *rec); /* the title, or the file name */
/* The row's grey line in class cls; buf: room for one that is made. */
const char *songs_sub(void *rec, int cls, char *buf, unsigned size);
unsigned char songs_rank(void *rec, int flipped); /* the section rank in Title order */
unsigned char songs_title_rank(void *rec, int flipped); /* the section rank in Title order with Use Sort Tags */
void songs_reverse(void *list); /* Z-A */
void songs_reverse_from(void *list, unsigned from); /* reverse [from .. n-1] in place */
/* The orders of a genre's songs and Hi-Res. By artist and by album, an album's songs stay in disc and track order.
 * SONGS_BY_YEAR is used by playlist sort too; SONGS_BY_CREATED by a server's songs. */
enum { SONGS_BY_TITLE, SONGS_BY_ARTIST, SONGS_BY_ALBUM, SONGS_ORDERS, SONGS_BY_YEAR = SONGS_ORDERS, SONGS_BY_CREATED };
int songs_sort(void *list, int by, int rev); /* the stock list in place (with Use Sort Tags); 1 when complete */
int songs_sort_src(void *list, int by,
                   int rev); /* a library source's list in place (no local sort tags); 1 when complete */
int songs_sort_src_from(void *list, unsigned from, int by,
                        int rev); /* [from .. n-1] in place (no local sort tags); 1 when complete */
/* Local playlist sort: resolves real disc numbers from songtable (playlist rows store pl_id in REC_DISC). 1 when complete. */
int songs_sort_playlist(void *list, int by, int rev, int pl_id);
/* Song `at` (-1: a random one) and the list as the queue, then `open`; 0 when it started. */
int songs_play(const songs_list_t *l, void *list, int at, int how, void (*open)(void *queue, int idx, int cls),
               int flipped);
/* The library's card row k (0..3) was taken; sort: the flag now, *rev: Z-A. 1 when the order changed. */
int songs_sort_pick(int k, int sort, int *rev);
/* The albums of the newest songs as rows of `albums` (cc_albums), at most SONGS_RV_MAX; how many. */
unsigned songs_recent_albums(void *albums, int cls, unsigned *rows);
int songs_remove(int pl_id, const char *name, void *rec); /* Remove from Playlist, one row; 1 when it left */
void songs_pin(int pl_id, const char *name, void *list, unsigned count, void *albums); /* Pin / Unpin Playlist */

/* Clean Up Playlist, for a page's own list. */
typedef struct {
    int pl_id;
    const char *name;
    /* the list, its size and a cleared bit per row; 0: none. */
    int (*get)(void **list, unsigned *count, unsigned char **bits);
    void (*reload)(void); /* read the list again */
} songs_clean_t;
void songs_clean(const songs_clean_t *c);

/* patch/lvsongs.c: the page of a local list drawn by LVGL. 0 once it is up, -1: not. */
int lvsongs_open(const songs_list_t *l, const char *key);
int lvsongs_select(const songs_list_t *l); /* that page on an album's tracks, in select mode; it closes with the mode */

/* A stock playlist's Edit mode, for both pages (each says what it did). */
/* Remove from Playlist, the marked rows, after a confirm. 1: done with the marks. */
int songs_remove_marked(int pl_id, const char *name, void *list, unsigned count, const unsigned char *bits, unsigned n,
                        int valid);
int songs_reorder(int pl_id, const char *name, void *list, int from, int to); /* row from to to; 1: written */
/* name (room: size) is the playlist's: renamed to `to`, with its times, pin and cover. 1: renamed. */
int songs_rename(int pl_id, char *name, unsigned size, const char *to);
