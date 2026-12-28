/* The sections of the A-Z and year lists and their two settings (patch/azlist.h has the design).
 *
 * Copyright (c) 2026 Xin. MIT licence (see LICENSE).
 */
#include "offsets.inc"
#include "stock.h"
#include "scroll.h"
#include "common.h"
#include "utf8.h"
#include "home.h"
#include "palette.h"
#include "azlist.h"
#include "i18n.h"

#define SG_RANKS 27
#if SG_MAX_SEC < SG_RANKS
#error a section per rank does not fit
#endif

int az_rank_of(int c) {
    if (c >= 'a' && c <= 'z') c -= 32;
    return c >= 'A' && c <= 'Z' ? c - 'A' + 1 : 0;
}

unsigned char az_rank_letter(int r) { return r > 0 ? (unsigned char)('A' + r - 1) : '#'; }

void az_flip_letters(az_t *az) {
    int i;
    for (i = 0; i < az->nsec; ++i) {
        int t = az->sec_letter[i] == '#' ? 0 : az->sec_letter[i] - 'A' + 1;
        az->sec_letter[i] = (unsigned char)(t == 26 ? '#' : 'Z' - t);
    }
}

/* The sections of the stock Title order. It sorts by the whole title (toolsQueryDbTable's comparator) and the Initial is the scan's first surviving character, so the
 * two only roughly agree (a symbol that sorts after 'z', an accented letter, a dropped kana, a CJK title placed by its whole pinyin): the songs are not in runs of
 * equal letters (V2.1oGS made a section per run and fell back to a plain list over SG_MAX_SEC runs: on the device no headers, no rail). The list keeps the stock
 * order (the play queue), so the sections are the non-decreasing labelling of the songs that puts the most of them under their own letter: a stray stays in the
 * section around it and cannot open one early. One pass forward keeps m[r] = the most songs labelled correctly so far with a last label <= r and, per song, a
 * bit per rank that says the best for r came from a lower label; one pass back reads the labels off; a section starts where the label changes. 4 bytes per
 * song, for the duration of the call; no memory = a plain list. At most SG_RANKS sections. */
void az_sections(az_t *az, const unsigned char *rank, unsigned stride) {
    unsigned *bits = calloc((unsigned)az->count, sizeof(unsigned)), i, b, n = (unsigned)az->count;
    int m[SG_RANKS], r, d, k, lab = SG_RANKS - 1, prev = -1;
    az->nsec = az->years = az->nrail = 0;
    if (!bits) return;
    for (r = 0; r < SG_RANKS; ++r) m[r] = 0;
    for (i = 0; i < n; ++i) {
        for (b = 0, k = rank[i * stride], r = 0; r < SG_RANKS;
             ++r) { /* m[r] still holds the previous song's value, m[r - 1] already this song's */
            d = m[r] + (r == k);
            if (r && m[r - 1] >= d)
                m[r] = m[r - 1], b |= 1u << r; /* a tie takes the lower label: a section starts as late as it can */
            else
                m[r] = d;
        }
        bits[i] = b;
    }
    for (i = n; i-- > 0;) {
        while (lab && (bits[i] >> lab & 1)) --lab;
        bits[i] = (unsigned)lab;
    }
    for (i = 0; i < n; ++i)
        if ((int)bits[i] != prev)
            prev = (int)bits[i], az->sec_start[az->nsec] = i, az->sec_letter[az->nsec++] = az_rank_letter(prev);
    free(bits);
}

/* The Year order's sections (Albums, list mode): the albums are already sorted by year (newest first or oldest first, the ones without a year last), so a section is a run of equal years and
 * the Unknown section, if there is one, is the last. The rail has an entry per decade that has albums (from 1900, named by its first year) and one per century before 1900 ("1800", "1700"), the
 * Unknown section none; an entry jumps to its first section. More entries than SG_RAIL_ITEMS (only years before 1900 in more than eight centuries make it) leave the surplus ones to the
 * last entry. More runs than SG_MAX_SEC (128 distinct years): a plain list. */
int az_year_key(int y) { return y >= 1900 && y <= 2999 ? y / 10 * 10 : y >= 1000 && y < 1900 ? y / 100 * 100 : 0; }

void az_year_sections(az_t *az, const unsigned short *year) {
    int i, s, last = 0;
    az->nsec = az->years = az->nrail = 0;
    for (i = 0; i < az->count; ++i) {
        int y = year[i] >= 1000 && year[i] <= 2999 ? year[i] : 0;
        if (i && y == (az->sec_year[az->nsec - 1])) continue;
        if (az->nsec >= SG_MAX_SEC) {
            az->nsec = 0;
            return;
        }
        az->sec_start[az->nsec] = (unsigned)i, az->sec_letter[az->nsec] = 0,
        az->sec_year[az->nsec++] = (unsigned short)y;
    }
    az->years = 1;
    for (s = 0; s < az->nsec; ++s) {
        int key = az_year_key(az->sec_year[s]);
        if (key && key != last && az->nrail < SG_RAIL_ITEMS)
            az->rail_sec[az->nrail] = (unsigned char)s, az->rail_label[az->nrail++] = (unsigned short)key;
        if (key) last = key;
    }
}

/* The two switches of Settings > Library, read when a page opens (set_read: one character). Index Rail and Section Headers are
 * both on unless the file says "0". A toggle saves first and changes only when the save worked: the new state, or -1.
 */
int azrail_setting(void) { return set_read(AZRAIL_FILE, '1') != '0'; }
int azhead_setting(void) { return set_read(AZHEAD_FILE, '1') != '0'; }

int azrail_toggle(void) {
    int next = !azrail_setting();
    return home_write_atomic(AZRAIL_FILE, next ? "1\n" : "0\n") != 0 ? -1 : next;
}

int azhead_toggle(void) {
    int next = !azhead_setting();
    return home_write_atomic(AZHEAD_FILE, next ? "1\n" : "0\n") != 0 ? -1 : next;
}

void az_prefs(az_t *az) {
    az->hdr_h = azhead_setting() ? SG_HDR_H : 0;
    az->norail = !azrail_setting();
}
