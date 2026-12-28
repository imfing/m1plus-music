/* The sections of the A-Z and year lists (Songs, Albums, Artists, Genres, Composers, a server's lists, Radio's countries).
 *
 * Copyright (c) 2026 Xin. MIT licence (see LICENSE).
 *
 *   sections  az_sections: the non-decreasing labelling of the rows' ranks ("#" 0, A..Z 1..26) that puts the most rows under their own letter; the
 *             list keeps its order, a stray stays in the section around it. sec_start / sec_letter, at most SG_MAX_SEC (128) sections.
 *   switches  az_prefs: Index Rail (on by default; off: norail) and Section Headers (on by default: hdr_h), read when a page opens (docs/modules/artists.md).
 * The headers and the rail are drawn by LVGL (patch/lvgl/lvlist.c).
 */
#pragma once

typedef struct {
    int count; /* (page) rows */
    int nsec; /* 0: a plain list; else the sections */
    unsigned sec_start[SG_MAX_SEC]; /* the first row of each section */
    unsigned char sec_letter[SG_MAX_SEC];
    /* Sections that are years (az_year_sections: the Albums page's Year order): sec_year[s] is section s's year (0: the last section, "Unknown"; years 2: its decade or century key); the rail has nrail entries (decades from 1900, centuries before), each a first
     * section (rail_sec) and a four-digit label (rail_label); fewer than two entries: no rail. 0 years: letters. */
    int years, nrail;
    unsigned short sec_year[SG_MAX_SEC];
    unsigned char rail_sec[SG_RAIL_ITEMS];
    unsigned short rail_label[SG_RAIL_ITEMS];
    int hdr_h; /* the section header's height: SG_HDR_H, 0 with Section Headers off (az_prefs sets it: the page calls it when it opens) */
    int norail; /* Index Rail off (az_prefs) */
} az_t;

/* The two switches of Settings > Library (appearance-index-rail, appearance-headers), read when a page opens: az_prefs sets hdr_h and norail. */
void az_prefs(az_t *az);
int azrail_setting(void);
int azrail_toggle(void);
int azhead_setting(void);
int azhead_toggle(void);

/* The rank of a character in the sections: 0 "#" (a digit, '*', anything else), 1..26 'A'..'Z' (either case). */
int az_rank_of(int c);
unsigned char az_rank_letter(int rank); /* the letter a rank shows */
/* The Z-A mirror: Z is rank 0 .. A rank 25 and "#" last (26), so the ranks still rise down the list. */
static inline int az_flip_rank(int k) { return k ? 26 - k : 26; }
void az_flip_letters(
    az_t *
        az); /* the headers and the rail of mirrored ranks: each section's letter (the rank az_sections labelled it with) shows as its mirror */
/* The sections of az->count rows whose ranks are the bytes rank[0], rank[stride], ...; no memory = a plain list (nsec 0). */
void az_sections(az_t *az, const unsigned char *rank, unsigned stride);

/* The sections of az->count rows whose years (year[i], 0 or outside 1000..2999 = none, last) are in runs: a section per run, the Unknown one last; the rail's decades. No section past SG_MAX_SEC: a plain list. */
void az_year_sections(az_t *az, const unsigned short *year);
int az_year_key(int year); /* a year's rail entry: its decade from 1900, its century before, 0 for none */
