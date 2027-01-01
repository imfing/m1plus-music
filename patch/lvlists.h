/* What the pages with a list drawn by LVGL share on the stock side (patch/lvlists.c, docs/modules/lvgl.md): the
 * pictures of the items near the view, the worker that makes missing cover files, and the pages over a list. */
#pragma once
#include "keyboard.h"
#include "lvhost.h"
#include "search.h"
#include "selmode.h"

#define LVS_TILES 48 /* the most tiles a list has */
#define LVS_PENDING (-2) /* make: show the placeholder with a spinner until lvs_retry_pending */

typedef struct {
    /* the page's, set before lvs_alloc */
    void *win;
    const char *(*file)(int item, char url[80]); /* the item's picture, "file://...", or NULL: none (yet) */
    int (*make)(int item,
                unsigned *px); /* instead of file: draws side x side pixels, 0 when it has none (may be NULL); -1: not
                                * finished, asked again at a later tick (px is not kept in between) */
    void (*blank)(unsigned *px); /* optional custom placeholder (side x side); NULL: GRID_PLACEHOLDER */
    void *list; /* for the worker: the records whose covers it makes, in `order` (NULL: as they are), with their keys */
    const unsigned *order, *keys; /* keys: by the record's place in the list, NULL: cc_album_key */
    int reach; /* it makes those this near to the first item in view, 0 all */
    int nobuild; /* the worker is not used */
    int still; /* pictures for the items in view alone, none while the list moves (one that costs a query) */
    /* lvs's */
    int count, side, n, radius, fade; /* the items; n tiles of side squared; fade: the corners go to the alpha */
    int rows, light; /* what lvs_alloc was asked for, and the background it was made on */
    unsigned *tex; /* the tiles, then the placeholder */
    int slot[LVS_TILES], art[LVS_TILES]; /* the item each holds + 1, and its LVL_ART_* */
    int build, done;
    unsigned cursor, centre, next;
    unsigned decodes, decode_sum, decode_max;
} lvs_t;

/* n tiles of side squared with corners of that radius, all empty; round: a circle's is side / 2. 0 without memory. */
int lvs_alloc(lvs_t *t, int n, int side, int radius, int fade);
const unsigned *lvs_cover(const lvs_t *t, int item, int *state); /* as lvl_model.cover */
int lvs_work(lvs_t *t); /* once a tick: one picture, nearest first; 1 when it did something */
void lvs_round(const lvs_t *t, unsigned *px); /* a page's own placeholder gets the tiles' corners */
void lvs_retry(lvs_t *t); /* the items without a picture are looked at again, in place */
void lvs_retry_pending(lvs_t *t); /* only the server pictures on their way */
void lvs_empty(lvs_t *t); /* every tile again: another order, or other pictures */
void lvs_drop(lvs_t *t, int item); /* that item's again */
void lvs_drop_missing(lvs_t *t); /* every tile without a picture yet: re-checked on return */
int lvs_built(const lvs_t *t); /* every missing file has been tried */
void lvs_build_stop(lvs_t *t); /* the shared worker is free for another page; it goes on 50 ms after */
void lvs_free(lvs_t *t);
int lvs_log(const lvs_t *t, char *line, unsigned size);

/* A playlist's picture, the chosen cover or the mosaic, a source a tick (patch/lvplaylists.c; its picker's too). */
typedef struct {
    unsigned *mix, *tmp; /* a mosaic being put together, and one quarter of it */
    const char *(*url)(char *url, unsigned key); /* a server's cover files; NULL: the card's, and the chosen covers */
    int making, part, decoded; /* the item of `mix` + 1, its next source, how many decoded */
} lvq_mos;
int lvq_mos_alloc(lvq_mos *m); /* 0 without memory */
void lvq_mos_free(lvq_mos *m);
/* As lvs_t.make: playlist rec is item `item`, its mosaic's albums key[nk]. sig, named: the chosen cover's, 0 none. */
int lvq_picture(lvq_mos *m, void *win, void *rec, const unsigned key[4], int nk, unsigned *sig, int *named, int item,
                int side, unsigned *px);

/* The album page and Now Playing over a list. */
int lvs_layers(int *did); /* 1 when one is there: its work is done, did what lvs_work returns */
int lvs_layers_front(void); /* in front again: 1 when one is there; the list is read once it has closed */
int lvs_free_to_park(void); /* 1: nothing is over the list, so another LVGL page may open over its window */
void lvs_player(void *win, int item); /* Now Playing, from that item's picture (-1: from nowhere) */
int lvs_album(void *win, unsigned cls, void *row, int item); /* the album page, from it; 0: not one it can show */
void lvs_leave(void);

/* Select mode on a list: the marks are an m1_sel_t (its chrome unused), this is what the navbar shows. */
typedef struct {
    char title[48];
    lvu_nav nav;
} lvs_head;
/* The model's select fields from the marks: "N Selected", Select All, the x (done: a check). The bar is the caller's. */
void lvs_select(lvl_model *m, lvs_head *h, const m1_sel_t *s, int grips, int done);
/* The bars' pills. */
#define LVS_ADD {"sg_bar_add", "sg_bar_add_down", "sg_bar_add_off"}
#define LVS_DEL {"sg_bar_del", "sg_bar_del_down", "sg_bar_del_off"}
#define LVS_MOVE {"sg_bar_move", "sg_bar_move_down", "sg_bar_move_off"}
#define LVS_ONE {"sg_bar_one", "sg_bar_one_down", "sg_bar_one_off"}
#define LVS_EDEL {"sg_bar_edel", "sg_bar_edel_down", "sg_bar_edel_off"}
#define LVS_EPLUS {"sg_bar_eplus", "sg_bar_eplus_down", "sg_bar_eplus_off"}

/* A choice's words in the UI's language. */
#define LVS_CHOICE(word, glyph, i, ticks, line) {TR(word), (const char *)0, glyph, i, ticks, line, 0, 0}

/* In-list search (pull-down local filter over a loaded collection): shared by Albums, Artists and Playlists. */
enum { LVS_FIND_ALBUM = 0, LVS_FIND_NAME = 1 };

typedef struct {
    lvk_cfg kb;
    search_filter_t filt;
    lvu_nav nav[2];
    int on, off, woke, was_shown;
    unsigned *rows, cap, n;
    int nterms;
    char q[KB_MAX + 1], saved[KB_MAX + 1];
} lvs_find_t;

void lvs_find_close(lvs_find_t *f);
void lvs_find_hold(lvs_find_t *f, void *list, unsigned count, int kind);
int lvs_find_match(lvs_find_t *f, void *list, const unsigned *order, unsigned count, int kind);
int lvs_find_idx(const lvs_find_t *f, int item);
int lvs_find_enter(lvs_find_t *f, lvl_model *m, lvs_t *art, void *list, unsigned count, int kind,
                   const char *placeholder, int back_ask);
void lvs_find_change(lvs_find_t *f, lvl_model *m, lvs_t *art, void *list, const unsigned *order, unsigned count,
                     int kind, const char *empty);
void lvs_find_suspend(lvs_find_t *f);
void lvs_find_wake(lvs_find_t *f);
void lvs_find_front(lvs_find_t *f);
