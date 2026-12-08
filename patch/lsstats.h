/* M1+ Music Listening Stats' reader: a calendar week's or month's totals and rankings from the listening history (patch/lsstats.c, docs/modules/listens.md "Reader").
 *
 * Copyright (c) 2026 Xin. MIT licence (see LICENSE).
 *
 * Days are local day numbers: days since 1970-01-01 on the wall clock of each listen's own zone (its line's start plus its zone offset).
 */
#pragma once

#define LSS_WEEK 0 /* a calendar week, LSS_WEEK_FIRST its first day */
#define LSS_MONTH 1 /* a calendar month */
#define LSS_LAST7 2 /* the seven days ending on the given day (the Home card only; no stepper) */

#define LSS_SONG 0 /* the rankings, ls_stats.top[...] */
#define LSS_ARTIST 1
#define LSS_ALBUM 2

#define LSS_EARLIER \
    1 /* ls_stats.flags: there is data before the period (the period before has a listen, or the files hold one before it, or an earlier month file exists) */
#define LSS_LATER 2 /* data after it (a listen after the period, or a later month file) */
#define LSS_CAPPED \
    4 /* a table was full: the distinct counts are lower bounds and the late new entries are not ranked (the totals are exact) */

struct ls_rank {
    unsigned secs, plays; /* seconds heard, listens */
    int month; /* the line that named it first (year * 100 + month, its byte offset): ls_stats_path */
    unsigned off;
    char name[LSS_NAME]; /* the song's title, the artist, the album */
    char sub[LSS_NAME]; /* the song's or album's artist (of that first line); "" for an artist */
};

struct ls_stats {
    int kind; /* LSS_WEEK, LSS_MONTH or LSS_LAST7 */
    long first; /* the period's first local day */
    int days; /* 7, or 28 to 31 */
    int flags; /* LSS_EARLIER | LSS_LATER | LSS_CAPPED */
    unsigned secs, plays; /* the period's seconds heard and listens */
    unsigned songs, artists, albums; /* distinct ones (an empty or "Unknown" artist or album is not one) */
    unsigned prev_secs, prev_plays; /* the period before's */
    unsigned day_secs[31]; /* seconds heard each day of the period, a listen on the day of its start */
    int n[3]; /* the entries in each ranking */
    struct ls_rank
        top[3][LSS_TOP]; /* [LSS_SONG / LSS_ARTIST / LSS_ALBUM], by seconds heard, then listens, then the first heard */
};

/* The local day number now. */
long ls_stats_today(void);
/* The first day of the kind's period that holds day, and its number of days in *days. */
long ls_stats_period(int kind, long day, int *days);
/* The first day of the period before (dir < 0) or after (dir > 0) the one that holds day. */
long ls_stats_step(int kind, long day, int dir);
/* The period of the kind that holds day into *out (cleared first). Reads the month files the period and the period before touch, at most LSS_FILE_MAX bytes each, and
 * LSS_TOP lines of each ranking again for their names; one calloc of some 176 KB, freed before it returns. Bounded but not quick on the card (some 100 ms a few hundred
 * KB): call it from a worker thread. 0 when read (an empty period or no files too); -1 with *out cleared: no card, the kill switch, no memory. Never writes. */
int ls_stats_load(int kind, long day, struct ls_stats *out);
/* The path (n bytes at most with the NUL) and CUE start of a ranking entry's line (for its cover); 0 when found, -1 none (an empty path field, no card, gone). */
int ls_stats_path(const struct ls_rank *r, char *path, unsigned n, int *cue);
