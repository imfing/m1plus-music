/* The Audiobooks page's model state and shared helpers for patch/lvbooks.c (patch/bkpage.c: books, progress, playback,
 * sheets and actions; patch/bkfind.c: LibriVox words and line formatting). docs/modules/audiobooks.md.
 *
 * Copyright (c) 2026 Xin. MIT licence (see LICENSE).
 */
#pragma once
#include "offsets.inc"
#include "stock.h"
#include "covercache.h"
#include "common.h"
#include "grid.h"
#include "books.h"

enum {
    BL_LIB = 0,
    BL_BOOK = 1,
    BL_LV = 2,
    BL_PRE = 3,
    BL_SRCH = 4
}; /* the levels: the Library, a book, LibriVox (Popular), Preview, LibriVox search */

/* The sheets' rows. */
enum {
    BH_SPEED = 0,
    BH_PAUSE,
    BH_RESUME,
    BH_DELETE,
    BH_PLAY, /* Play / Resume / Play Again (a part: Play) */
    BH_BEGIN, /* Play from Beginning */
    BH_FINISH, /* Mark as Finished (a book) */
    BH_UNPLAYED, /* Mark as Unplayed (a book that is finished, a part that is played) */
    BH_PLAYED, /* Mark as Played (a part) */
    BH_DOWNLOAD, /* Download (a part not on the card) */
    BH_ROWS
};
/* What the header's capsule is: Play (the book has a part), or, for a LibriVox book with no part on the card yet, the download's own button: Pause while it downloads, Retry after a failure, else Resume. */
enum { HB_NONE = 0, HB_PLAY, HB_PAUSE, HB_RESUME, HB_RETRY };
enum {
    DR_IDLE = 0,
    DR_RUN = 1,
    DR_WAIT = 2
}; /* the download is not on this book, runs on it, or has it waiting in the queue (bkdl.h BD_S_*) */

typedef struct { /* a book's progress as the Library shows it */
    unsigned char have, state;
    unsigned char
        art; /* the book's own art: 0 not looked at since the books were read, 1 a job of the cover worker's set makes it, 2 settled (a cover file, a cache file, no part, or nothing more to try) */
    unsigned short permille, cur;
    unsigned short total; /* the parts its .librivox manifest names, 0 for a book with none */
    unsigned short
        rank; /* the place of its most recently played part in the resume ring (0 the latest), 0xffff for none: Continue Listening is the in-progress book with the smallest */
} bk_st_t;

typedef struct
{ /* a part a LibriVox manifest names, on the card or not: its row on the Book level (the manifest's order) */
    char title[BK_TITLE]; /* the local file's name without its extension: what the part's row says on the card too */
    unsigned secs, bytes; /* 0 = unknown */
    short part; /* its place in parts (the files on the card), -1 when it is not on the card */
} bk_mrow_t;

typedef struct {
    unsigned char _pad[76]; /* keeps level at offset 244 (test/pod/lvbooks.py LEVEL) */
    char root[BK_FILE + 20];
    bk_book_t *books;
    int nbooks;
    bk_part_t *parts; /* the open book's parts; the Library level borrows it to read each book's progress */
    int nparts;
    bk_st_t *bst; /* per book */
    int level, sel;
    unsigned sel_hash; /* the open book's key: found again when the folders are read again */
    int cur, state; /* the open book: the part to resume, BK_* state */
    unsigned permille;
    unsigned rev; /* pc_rev() the rows were made at */
    unsigned bgen, bsig; /* bd_gen() and bk_dl_sig() the page last looked at */
    int mrows; /* the Book level lists every part the manifest names (mp, nm of them), those not on the card too */
    bk_mrow_t *mp; /* the manifest's parts in order, while mrows */
    int nm;
    unsigned dl_missing; /* the manifest's parts not on the card */
    int pl_row; /* the Book level's row the player is on (-1 none) */
    int has_man; /* the open book has a readable LibriVox manifest */
    unsigned man_parts, man_secs, man_bytes; /* the manifest's totals: parts, running time, size */
    unsigned del_hash; /* Delete Book waits for this book's download thread to let go (0: none) */
    char del_dir[BK_FILE]; /* ... and its folder */
} bk_t;

/* Shared text helpers (patch/bkpage.c, patch/bkfind.c). */
void bk_cat(char *out, unsigned size, const char *s);
void bk_dot(char *out, unsigned size, const char *piece);
void bk_kb_text(char *out, unsigned size, unsigned kb);
const char *bf_word(int code); /* a PN_* code in the page's words (patch/bkfind.c) */
/* A book's grey line: "37 parts · 13h 6m · 380 MB", the pieces that are known (parts only above one); a part's: parts 0. */
void bf_line(char *out, unsigned size, unsigned parts, unsigned secs, unsigned bytes);

/* The model and the acts, on a bk_t (patch/lvbooks.c): its books, parts, bst, mp and root, and what bk_book_load sets. */
void bk_scan(bk_t *s); /* the books again; their art is looked at again */
void bk_read_status(bk_t *s, int b); /* (borrows s->parts) */
int bk_read_playing(bk_t *s); /* the book the player is on, read again: its index or -1 */
int bk_best(const bk_t *s); /* Continue Listening's book, -1 none */
int bk_book_load(bk_t *s, int b); /* 0, or -1: not readable */
void bk_book_progress(bk_t *s);
int bk_borrow(bk_t *s, int b); /* the parts of a book of the Library: 0 none; the caller zeroes nparts after */
void bk_lib_sub(const bk_t *s, int b, char *out, unsigned size);
void bk_book_sub(const bk_t *s, char *out, unsigned size);
int bk_nrows(const bk_t *s);
int bk_row_part(const bk_t *s, int r); /* its file in s->parts, -1: not on the card */
const char *bk_row_text(const bk_t *s, int r, char *sub, unsigned size); /* the title; the grey line into sub */
int bk_playing_row(const bk_t *s);
int bk_book_playing(unsigned hash);
int bk_book_by_hash(const bk_t *s, unsigned hash);
const char *bk_state_word(int state);
int bk_hdr_btn(const bk_t *s); /* HB_* */
void bk_play_text(const bk_t *s, char *out, unsigned size);
void *bk_play_queue(const bk_t *s, int from, int again);
void bk_play(const bk_t *s, int from, int again);
void bk_resume(const bk_t *s);
void bk_mark_book(const bk_t *s, int done);
const char *bk_speed_word(unsigned hash);
void bk_speed_cycle(unsigned hash);
int bk_dl_kind(unsigned hash); /* DR_* */
unsigned bk_dl_sig(void);
void bk_dl_mark(bk_t *s);
void bk_dl_book(const bk_t *s, int b, int run);
int bk_book_rows(const bk_t *s, int b, int *rows);
int bk_part_rows(const bk_t *s, int r, int *rows, unsigned *part);
int bk_nav_rows(const bk_t *s, int *rows);
int bk_delete_ask(bk_t *s, int b); /* asks; 1: run bk_delete_run now, else s->del_hash waits for the download */
unsigned bk_delete_run(bk_t *s); /* the key of the book, 0: its files are untouched */
/* A book's cover url; its own art (the cover worker's set): 1 a job added, -1 it has a picture, 0 nothing. */
const char *bk_cover_url(const bk_t *s, const bk_book_t *b, char *url, unsigned size);
int bk_art_want(bk_t *s, int b);
void bk_art_flags(bk_t *s, int from, int to);
