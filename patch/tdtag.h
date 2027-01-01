/* The tags of an exported TIDAL file (patch/tdtag.c). */
#pragma once

typedef struct {
    const char *title, *artist, *album, *album_artist;
    unsigned track, disc, year; /* 0: left out */
    const unsigned char *pic; /* a JPEG of side px, NULL: none */
    unsigned pic_n, side;
} tdt_tags_t;

/* The tagged file is the source's [0, cut), then blob, then the source from `from` on. */
typedef struct {
    unsigned char *blob; /* the caller frees it */
    unsigned blob_n, cut, from;
} tdt_plan_t;

/* 1: planned. 0: a layout that is not known, copied as it is (the plan says so). -1: no memory, or the card failed. */
int tdt_plan(int fd, unsigned size, int m4a, const tdt_tags_t *t, tdt_plan_t *p);
