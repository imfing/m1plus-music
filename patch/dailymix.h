/* The mix (patch/dailymix.c) for the page that shows it (patch/lvmix.c). */
#pragma once
#include "offsets.inc"

typedef struct {
    unsigned char raw[REC_SIZE];
} pick_t; /* a library record, its strings our own */

typedef struct {
    void *art; /* the bitmap, DP_W x DP_ART_H, or NULL */
    unsigned tint, grey, accent, barc, tint_foot; /* 0x00BBGGRR; barc: the art's top row; tint_foot: list ground */
} dp_art_t;

/* The mix file's day and made time (0: not known); 0 without a mix. */
int dp_mix(unsigned *day, unsigned *made);
/* The mix's songs that are in the library and on the card; *rows: NULL without memory or a mix. */
unsigned dp_songs(pick_t **rows);
void dp_rows_free(pick_t *rows, unsigned n);
void dp_keys(pick_t *rows, unsigned n, unsigned *key); /* each song's cover key, 0 none */
void dp_art(dp_art_t *a); /* the art and the colours out of it */
unsigned *dp_art_bar(void *art); /* 320x30 status-bar strip above `art`, plus top 120 px shade onto `art` */
unsigned dp_updated(char *out, unsigned size, unsigned day, unsigned made); /* the Updated line */
const char *dp_about(void);
int dp_exists(unsigned day); /* the mix's playlist is there */
/* The Add disc's tap (saved: it shows the check): 1 when it is to show the check from now on. */
int dp_save(pick_t *rows, unsigned n, unsigned day, int saved);
/* The song `want` (a path and a CUE start; NULL: the first, or with `shuffle` a random one) of the mix as the queue,
 * which `open` gets. -1: nothing started, and it has said so. */
int dp_play(pick_t *rows, unsigned n, const char *want, int want_cue, int shuffle,
            void (*open)(void *queue, int idx, int cls));

int lvmix_open(void); /* patch/lvmix.c: 0 up, 1 no song of the mix is left, -1 not */
