/* The Queue's shared rules (patch/queuepage.c), used by the LVGL Queue (patch/lvqueue.c): row texts, cover keys and picture paths, the folder / History block above the header, edits and row actions. */
#pragma once
#include "books.h"
#include "covercache.h"
#include "qhist.h"

/* What the covers are looked up with, for the life of a page; zeroed to begin with, `map` freed with cc_cmap_free. */
typedef struct {
    cc_cmap_t
        *map; /* the library's album name -> cover key map (qp_key), built by the first miss; freed with the page */
    int map_tried; /* the map was asked for (built or not): never built twice in the page's life */
    unsigned queued; /* the queue's size, for the log */
    unsigned pshow; /* the show (pc_show_of) whose picture purl is, 0 for none looked at yet */
    int purl_ok; /* purl holds that show's picture */
    char purl[408]; /* "file://" and the picture's path */
    unsigned pbook; /* the book (bk_book_of) whose cover burl is, 0 for none looked at yet */
    int burl_ok; /* burl holds that book's cover */
    char burl[BK_FILE * 2 + 60]; /* "file://" and the cover's path (folder and file name BK_FILE each) */
} qp_art_t;

const char *qp_text(void *rec); /* a track's title as the stock drawer shows it */
const char *qp_htext(const qh_entry *e); /* a History entry's */
int qp_stream(void); /* the play type is a stream: the stock drawer's */
/* fold: folder playback of a local file, whose records may have no tags yet. */
unsigned qp_key(qp_art_t *a, void *rec, int fold);
unsigned qp_hkey(qp_art_t *a, const qh_entry *e);
const char *qp_ep_url(qp_art_t *a, void *rec); /* an episode's show picture, "file://...", or NULL */
const char *qp_book_url(qp_art_t *a, void *rec); /* an audiobook part's book cover, or NULL */
int qp_srv(void *rec); /* a server track's record */
/* The block above the header: folder playback's earlier tracks (qp_fold_row), else History (qp_hshow_row). */
int qp_fold_row(void *list, int row);
int qp_hshow_row(void *list, int row, int fold);
qh_entry *qp_hread(void *list, int row, int *count); /* History without the playing song; qhist_free it */
void qp_folder(const char *path, char *out, unsigned size); /* the name of the folder a file is in */
/* Look up a History entry in the stock DB and return a 1-row deque copy (or NULL, toasting the reason). */
void *qp_hist_find(const qh_entry *e);
void *qp_hist_find_quiet(const qh_entry *e);
/* A tap on a History row. 1: something started, the page reads the queue again. */
int qp_hist_play(void *list, unsigned count, const qh_entry *e);
int qp_can_edit(unsigned n); /* Clear and the rows' edits are offered, with n Up Next rows */
void qp_next_repeat(void); /* off, all, one */
int qp_do_clear(void);
void qp_edit_toast(int r); /* an engine answer's toast (DLNA only) */
/* The sheet's Play Next, Play After or Remove (RMQ_*) on the track at `at` of the queue, Up Next beginning at `base`,
 * `n` rows of `count`. The engine's answer. */
int qp_row_act(unsigned at, unsigned base, unsigned count, unsigned n, int act);
