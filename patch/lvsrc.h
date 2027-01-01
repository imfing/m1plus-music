/* A server's list on the pages drawn by LVGL: its gen, the covers it was asked for, the row marks, the DSD confirm
 * (patch/lvsrc.c, docs/modules/lvgl-lists.md "A server's lists"). */
#pragma once
#include "libsrc.h"
#include "lvlists.h"

#define LSRC_MARKS 52 /* the pictures a row's marks can make */

enum { LSRC_SAME, LSRC_PAINT, LSRC_READ };

typedef struct {
    const lib_src_t *src; /* NULL: the library */
    int which; /* LS_*: LS_DOWNLOADED and LS_DOWNLOADING also watch dl_rows */
    int dls; /* so does this list: a downloaded album's */
    unsigned gen, rows, dl, look;
    ls_cpoll_t covers;
    void *dsd; /* the list a play answered -2 for, to be asked about; the page keeps it */
    int dsd_at;
    unsigned *marks[LSRC_MARKS];
} lsrc_t;

void lsrc_mark(lsrc_t *s); /* before the list is read */
int lsrc_poll(lsrc_t *s); /* once a tick: LSRC_*; READ waits while the user is at the page */
void lsrc_front(lsrc_t *s, lvs_t *art); /* in front again: poll gen on next tick and re-check missing covers */
/* The record's cover: 1 with its "file://..." in url, 0 asked for (ls_cover_due says when to look again), -1 none. */
int lsrc_cover(lsrc_t *s, void *rec, unsigned key, char url[80]);
int lsrc_tile(lsrc_t *s, lvs_t *t, void *rec, unsigned key, unsigned *px); /* as lvs_t.make */
/* The marks of a row, *w x PA_DSD_H pixels; NULL with none. */
const unsigned *lsrc_marks(lsrc_t *s, void *win, const ls_row_t *r, int *w);
int lsrc_play(lsrc_t *s, int cls, void *list, int at, int how, void (*open)(void *queue, int idx, int cls));
int lsrc_confirm(lsrc_t *s); /* once a tick: "Download to Play?" when a play asked; 1 when it did */
int lsrc_menu(void); /* an lvh_page.menu: the confirm has the touches */
void lsrc_end(lsrc_t *s);
