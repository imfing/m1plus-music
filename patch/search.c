/* M1+ Music Search: the shared search engine (folding, Pinyin initials, incremental matching, ranking, recent history,
 * source search queries, and the title matcher for patch/pcfind.c / patch/lvpods.c) and entry points delegating to
 * patch/lvsearch.c (docs/modules/search.md).
 */
#include "offsets.inc"
#include "stock.h"
#include "covercache.h"
#include "common.h"
#include "fnv.h"
#include "keyboard.h"
#include "search.h"
#include "home.h"
#include "i18n.h"
#include "libsrc.h"
#include "sbsrc.h"
#include "tdapi.h"
#include "tdsrc.h"
#include "songops.h"
#include "artsplit.h"
#include "entries.h"
#include "rowmenu.h"
#include "favset.h"
#include "pins.h"
#include "artistphoto.h"

#define SE_TERMS 8 /* terms taken from the query (the rest are ignored) */
#define SE_QMAX 64 /* the keyboard's 63 bytes and the NUL */
#define SE_KEY 160 /* code points of a record's key (a longer one is cut) */
#define SE_HZ0 0x4e00u /* the characters whose reading is kept: U+4E00 .. U+9FFF */
#define SE_HZN 0x5200u
#define SE_PAL 254 /* distinct sets of initials (one per reading set: 26 single letters first) */
#define SE_MASK \
    0x80000000u /* a key entry with this bit is a set of initials (bit 0 'a' .. bit 25 'z'), not a code point */

enum { SE_ARTIST, SE_ALBUM, SE_SONG, SE_PLAYLIST, SE_KINDS };
enum { SE_W_PY, SE_W_ARTIST, SE_W_ALBUM, SE_W_PLAYLIST, SE_W_SONG, SE_W_DONE };
enum { CH_TOP, CH_ARTISTS, CH_ALBUMS, CH_SONGS, CH_PLAYLISTS };

static const unsigned char se_chip_kind[SE_CHIPS] = {0xff, SE_ARTIST, SE_ALBUM, SE_SONG,
                                                     SE_PLAYLIST}; /* the type a chip shows (Top Results: all) */
static const unsigned se_cap[SE_KINDS] = {SE_CAP_ARTISTS, SE_CAP_ALBUMS, SE_CAP_SONGS, SE_CAP_PLAYLISTS};
static const unsigned char se_top_order[SE_KINDS] = {
    SE_ARTIST, SE_ALBUM, SE_PLAYLIST, SE_SONG}; /* within a quality, Top Results lists the types in this order */

typedef struct {
    unsigned char kind;
    unsigned char pad[3];
    unsigned idx; /* the record in its list */
} se_row_t;

static struct {
    char query[SE_QMAX], typed[SE_QMAX]; /* the query being applied; the field's text last seen */
    unsigned q[SE_QMAX + 2]; /* its folding */
    unsigned pq[SE_QMAX + 2]; /* the folding of the query the candidates are of */
    unsigned toff[SE_TERMS], tlen[SE_TERMS];
    int nterms, nq, pn, loaded, warm;
    unsigned prefix[SE_QMAX + 2], saved; /* a wider song match set in the unused tail of cand[SE_SONG] */
    int prefix_len;
    void *lists[SE_KINDS]; /* artists, albums, playlists: our copies; songs: the stock list */
    unsigned n[SE_KINDS]; /* their sizes */
    unsigned *cand[SE_KINDS]; /* the records that match, in library order */
    unsigned char *sc[SE_KINDS]; /* ... and how well */
    unsigned nc[SE_KINDS];
    cc_recent_t covers;
    unsigned *ar_head, *ar_next, *ar_cov; /* artist -> albums hash index and cached artist cover keys */
    unsigned ar_mask;
    int ar_idx; /* 1 once ar_head/ar_next build was attempted for the current SE_ALBUM list */
    se_row_t *rows;
    int nrows, chip;
    int lo, hi; /* available chips [lo, hi) for this source */
    int py, seen; /* this instance holds se_py; a hanzi-range character went into the key being built */
    char rec[SE_REC_MAX][SE_QMAX]; /* the recent searches, newest first */
    int nrec; /* how many */
    const lib_src_t
        *src; /* a non-stock library source (search_open_src), or 0: the library is searched in memory as always */
    int srch,
        rc; /* the source's search is out (its results are not in yet); what sba_search answered for the last query */
    unsigned sgen; /* sba_gen + sba_cover_gen when the results or covers were last looked at */
    int titles; /* search_titles_open: the matcher is held for the Podcasts page's in-show search (no page of ours) */
    int lv; /* 1 while the LVGL Search page holds the engine */
} se __attribute__((section(".scratch")));

/* Folding. A text becomes lower-case code points with the marks of the Latin letters taken off, katakana as hiragana, full / half width forms as plain, every kind of space as
 * ' ' (the query is split at it). Nothing else changes: a dakuten stays (か is not が), CJK is as it is. */
static unsigned
se_next(const char **p) { /* the next UTF-8 character: 0 at the end; a byte that is not UTF-8 is its own code point */
    const unsigned char *s = (const unsigned char *)*p;
    unsigned c = s[0], n = 0, i;
    if (!c) return 0;
    if (c >= 0xf0 && c < 0xf8)
        c &= 7, n = 3;
    else if (c >= 0xe0)
        c &= 15, n = 2;
    else if (c >= 0xc0)
        c &= 31, n = 1;
    else {
        ++*p;
        return c;
    }
    for (i = 1; i <= n; ++i)
        if ((s[i] & 0xc0) != 0x80) {
            ++*p;
            return s[0];
        }
    for (i = 1; i <= n; ++i) c = c << 6 | (s[i] & 63);
    *p += n + 1;
    return c;
}

typedef struct {
    unsigned short lo, hi; /* a range of code points, inclusive */
    char a, b; /* its letters: one or two (b is 0 for one) */
} se_range_t;

static const se_range_t se_latin[] = {
    /* Latin-1 */
    {0xc0, 0xc5, 'a', 0},
    {0xc6, 0xc6, 'a', 'e'},
    {0xc7, 0xc7, 'c', 0},
    {0xc8, 0xcb, 'e', 0},
    {0xcc, 0xcf, 'i', 0},
    {0xd0, 0xd0, 'd', 0},
    {0xd1, 0xd1, 'n', 0},
    {0xd2, 0xd6, 'o', 0},
    {0xd8, 0xd8, 'o', 0},
    {0xd9, 0xdc, 'u', 0},
    {0xdd, 0xdd, 'y', 0},
    {0xde, 0xde, 't', 'h'},
    {0xdf, 0xdf, 's', 's'},
    {0xe0, 0xe5, 'a', 0},
    {0xe6, 0xe6, 'a', 'e'},
    {0xe7, 0xe7, 'c', 0},
    {0xe8, 0xeb, 'e', 0},
    {0xec, 0xef, 'i', 0},
    {0xf0, 0xf0, 'd', 0},
    {0xf1, 0xf1, 'n', 0},
    {0xf2, 0xf6, 'o', 0},
    {0xf8, 0xf8, 'o', 0},
    {0xf9, 0xfc, 'u', 0},
    {0xfd, 0xfd, 'y', 0},
    {0xfe, 0xfe, 't', 'h'},
    {0xff, 0xff, 'y', 0},
    /* Latin Extended-A */
    {0x100, 0x105, 'a', 0},
    {0x106, 0x10d, 'c', 0},
    {0x10e, 0x111, 'd', 0},
    {0x112, 0x11b, 'e', 0},
    {0x11c, 0x123, 'g', 0},
    {0x124, 0x127, 'h', 0},
    {0x128, 0x131, 'i', 0},
    {0x132, 0x133, 'i', 'j'},
    {0x134, 0x135, 'j', 0},
    {0x136, 0x138, 'k', 0},
    {0x139, 0x142, 'l', 0},
    {0x143, 0x14b, 'n', 0},
    {0x14c, 0x151, 'o', 0},
    {0x152, 0x153, 'o', 'e'},
    {0x154, 0x159, 'r', 0},
    {0x15a, 0x161, 's', 0},
    {0x162, 0x167, 't', 0},
    {0x168, 0x173, 'u', 0},
    {0x174, 0x175, 'w', 0},
    {0x176, 0x178, 'y', 0},
    {0x179, 0x17e, 'z', 0},
    {0x17f, 0x17f, 's', 0},
    /* Latin Extended-B, the letters with marks that songs use */
    {0x1cd, 0x1ce, 'a', 0},
    {0x1cf, 0x1d0, 'i', 0},
    {0x1d1, 0x1d2, 'o', 0},
    {0x1d3, 0x1dc, 'u', 0},
    {0x1e6, 0x1e7, 'g', 0},
    {0x1e8, 0x1e9, 'k', 0},
    {0x1ea, 0x1eb, 'o', 0},
    {0x218, 0x219, 's', 0},
    {0x21a, 0x21b, 't', 0},
    /* Latin Extended Additional */
    {0x1e00, 0x1e01, 'a', 0},
    {0x1e02, 0x1e07, 'b', 0},
    {0x1e08, 0x1e09, 'c', 0},
    {0x1e0a, 0x1e13, 'd', 0},
    {0x1e14, 0x1e1d, 'e', 0},
    {0x1e1e, 0x1e1f, 'f', 0},
    {0x1e20, 0x1e21, 'g', 0},
    {0x1e22, 0x1e2b, 'h', 0},
    {0x1e2c, 0x1e2f, 'i', 0},
    {0x1e30, 0x1e35, 'k', 0},
    {0x1e36, 0x1e3d, 'l', 0},
    {0x1e3e, 0x1e43, 'm', 0},
    {0x1e44, 0x1e4b, 'n', 0},
    {0x1e4c, 0x1e53, 'o', 0},
    {0x1e54, 0x1e57, 'p', 0},
    {0x1e58, 0x1e5f, 'r', 0},
    {0x1e60, 0x1e69, 's', 0},
    {0x1e6a, 0x1e71, 't', 0},
    {0x1e72, 0x1e7b, 'u', 0},
    {0x1e7c, 0x1e7f, 'v', 0},
    {0x1e80, 0x1e89, 'w', 0},
    {0x1e8a, 0x1e8d, 'x', 0},
    {0x1e8e, 0x1e8f, 'y', 0},
    {0x1e90, 0x1e95, 'z', 0},
    {0x1e9e, 0x1e9e, 's', 's'},
    {0x1ea0, 0x1eb7, 'a', 0}, /* Vietnamese */
    {0x1eb8, 0x1ec7, 'e', 0},
    {0x1ec8, 0x1ecb, 'i', 0},
    {0x1ecc, 0x1ee3, 'o', 0},
    {0x1ee4, 0x1ef1, 'u', 0},
    {0x1ef2, 0x1ef9, 'y', 0},
};

/* Greek letters with a tonos, as the plain letter (the capitals and small letters of the rest are folded by arithmetic). */
static const unsigned short se_greek[][2] = {{0x386, 0x3b1}, {0x388, 0x3b5}, {0x389, 0x3b7}, {0x38a, 0x3b9},
                                             {0x38c, 0x3bf}, {0x38e, 0x3c5}, {0x38f, 0x3c9}, {0x3ac, 0x3b1},
                                             {0x3ad, 0x3b5}, {0x3ae, 0x3b7}, {0x3af, 0x3b9}, {0x3cc, 0x3bf},
                                             {0x3cd, 0x3c5}, {0x3ce, 0x3c9}, {0x3c2, 0x3c3}};

/* Half-width katakana U+FF66 .. U+FF9D as the full-width katakana. */
static const unsigned short se_half[] = {
    0x30f2, 0x30a1, 0x30a3, 0x30a5, 0x30a7, 0x30a9, 0x30e3, 0x30e5, 0x30e7, 0x30c3, 0x30fc, 0x30a2, 0x30a4, 0x30a6,
    0x30a8, 0x30aa, 0x30ab, 0x30ad, 0x30af, 0x30b1, 0x30b3, 0x30b5, 0x30b7, 0x30b9, 0x30bb, 0x30bd, 0x30bf, 0x30c1,
    0x30c4, 0x30c6, 0x30c8, 0x30ca, 0x30cb, 0x30cc, 0x30cd, 0x30ce, 0x30cf, 0x30d2, 0x30d5, 0x30d8, 0x30db, 0x30de,
    0x30df, 0x30e0, 0x30e1, 0x30e2, 0x30e4, 0x30e6, 0x30e8, 0x30e9, 0x30ea, 0x30eb, 0x30ec, 0x30ed, 0x30ef, 0x30f3};

/* Hiragana h with a dakuten (mark 0x3099) or a handakuten (0x309a): the voiced letter, or 0 when it has none. */
static unsigned se_voice(unsigned h, unsigned mark) {
    int hrow = h == 0x306f || h == 0x3072 || h == 0x3075 || h == 0x3078 || h == 0x307b;
    if (mark == 0x309a) return hrow ? h + 2 : 0;
    if (h == 0x3046) return 0x3094;
    if (hrow || (h >= 0x304b && h <= 0x3061 && !((h - 0x304b) & 1)) ||
        (h >= 0x3064 && h <= 0x3068 && !((h - 0x3064) & 1)))
        return h + 1;
    return 0;
}

/* Code point c as 0, 1 or 2 folded code points in o[]; the count. A mark of the kana (dakuten) comes out as 0x3099 / 0x309a for se_fold to put on the letter before. */
static unsigned se_cp(unsigned c, unsigned *o) {
    unsigned i;
    o[0] = c;
    if (c < 0x80) {
        o[0] = c >= 'A' && c <= 'Z' ? c + 32 : c <= ' ' ? ' ' : c;
        return 1;
    }
    if (c == 0xa0 || c == 0x3000 || (c >= 0x2000 && c <= 0x200a)) return o[0] = ' ', 1;
    if (c >= 0x300 && c <= 0x36f) return 0; /* combining marks (a file name in NFD) */
    if (c < 0x250 || (c >= 0x1e00 && c < 0x1f00)) {
        for (i = 0; i < sizeof se_latin / sizeof *se_latin; ++i)
            if (c >= se_latin[i].lo && c <= se_latin[i].hi) {
                o[0] = (unsigned char)se_latin[i].a, o[1] = (unsigned char)se_latin[i].b;
                return o[1] ? 2 : 1;
            }
        return 1;
    }
    if (c >= 0x370 && c < 0x400) {
        for (i = 0; i < sizeof se_greek / sizeof *se_greek; ++i)
            if (c == se_greek[i][0]) return o[0] = se_greek[i][1], 1;
        if (c >= 0x391 && c <= 0x3a9) o[0] = c + 32;
        return 1;
    }
    if (c >= 0x400 && c < 0x460) { /* Cyrillic: lower case, and ё is е */
        if (c == 0x401 || c == 0x451)
            o[0] = 0x435;
        else if (c < 0x410)
            o[0] = c + 0x50;
        else if (c < 0x430)
            o[0] = c + 0x20;
        return 1;
    }
    if (c >= 0x2018 && c <= 0x201f) return o[0] = c < 0x201c ? '\'' : '"', 1; /* typographic quotes */
    if (c >= 0x2010 && c <= 0x2015) return o[0] = '-', 1;
    if (c >= 0x30a1 && c <= 0x30f6) return o[0] = c - 0x60, 1; /* katakana as hiragana */
    if (c == 0x30fd || c == 0x30fe) return o[0] = c - 0x60, 1;
    if (c == 0x309b || c == 0x3099 || c == 0xff9e) return o[0] = 0x3099, 1;
    if (c == 0x309c || c == 0x309a || c == 0xff9f) return o[0] = 0x309a, 1;
    if (c >= 0xff66 && c <= 0xff9d) { /* (the prolonged sound mark ｰ is U+30FC as it is, not a hiragana) */
        o[0] = se_half[c - 0xff66] == 0x30fc ? 0x30fc : se_half[c - 0xff66] - 0x60;
        return 1;
    }
    if (c >= 0xff21 && c <= 0xff3a) return o[0] = c - 0xff21 + 'a', 1; /* full-width Latin and digits */
    if (c >= 0xff41 && c <= 0xff5a) return o[0] = c - 0xff41 + 'a', 1;
    if (c >= 0xff10 && c <= 0xff19) return o[0] = c - 0xff10 + '0', 1;
    return 1;
}

/* Shared Pinyin-initial lookup table, refcounted across global Search, search_titles_* and search_filter_t. */
static struct {
    int users, npal;
    unsigned pal[SE_PAL];
    unsigned char *hz; /* SE_HZN bytes, per character: 0 not asked, 1 no reading, else the palette index + 2 */
} se_py __attribute__((section(".scratch")));

static int se_py_acquire(void) {
    int k;
    if (se_py.users) {
        ++se_py.users;
        return 1;
    }
    if (pinyin_hold() != 0) return 0;
    if (!(se_py.hz = calloc(SE_HZN, 1))) {
        pinyin_release();
        return 0;
    }
    for (k = 0; k < 26; ++k) se_py.pal[k] = 1u << k;
    se_py.npal = 26;
    se_py.users = 1;
    return 1;
}

static void se_py_drop(void) {
    if (!se_py.users || --se_py.users) return;
    free(se_py.hz);
    memset(&se_py, 0, sizeof se_py);
    pinyin_release();
}

/* The initials of a character's readings as a set (bit 0 'a' .. bit 25 'z'), as a hz[] byte: 0 when the engine is not there (asked again), 1 for a character without a reading. The engine is the
 * keyboard's Chinese layer's (docs/modules/keyboard.md "Hanzi to pinyin"): MatrixSearch +0xc is the DictTrie, its +4 the DictList, its +8 the SpellingTrie. get_splids_for_hanzi crashes for a character
 * that is not in the dictionary, so get_lemma_id (0: not) is asked first. Every reading counts (行: h and x); a spelling's first letter is its initial (Zh, Ch, Sh are z, c, s). */
static unsigned char se_read_hanzi(unsigned c) {
    void *eng = *(void *volatile *)PY_ENGINE, *trie, *dl, *spt;
    unsigned short ch = (unsigned short)c, ids[8];
    unsigned m = 0, first = 0, n, i;
    if (!eng || !*(volatile unsigned char *)eng || !(trie = ((void **)eng)[3]) || !(dl = ((void **)trie)[1]) ||
        !(spt = ((void **)trie)[2]))
        return 0;
    if (!py_lemma_id(dl, &ch, 1)) return 1;
    n = py_splids(dl, ch, 0, ids, 8);
    for (i = 0; i < n && i < 8; ++i) {
        const char *s = py_spelling(spt, ids[i]);
        unsigned l = s ? (unsigned char)s[0] | 0x20u : 0;
        if (l < 'a' || l > 'z') continue;
        m |= 1u << (l - 'a');
        if (!first) first = 1u << (l - 'a');
    }
    if (!m) return 1;
    for (i = 0; i < (unsigned)se_py.npal; ++i)
        if (se_py.pal[i] == m) return (unsigned char)(i + 2);
    if (se_py.npal < SE_PAL) return se_py.pal[se_py.npal] = m, (unsigned char)(se_py.npal++ + 2);
    for (i = 0; se_py.pal[i] != first;
         ++i) { /* the palette is full: the first reading's letter (the 26 single letters are the first entries) */
    }
    return (unsigned char)(i + 2);
}

/* The set of initials of character c, 0 when it has none or the engine is not held. */
static unsigned se_hanzi(unsigned c) {
    unsigned char *e;
    if (!se_py.users || c < SE_HZ0 || c >= SE_HZ0 + SE_HZN) return 0;
    e = &se_py.hz[c - SE_HZ0];
    if (!*e) *e = se_read_hanzi(c);
    return *e > 1 ? se_py.pal[*e - 2] : 0;
}

/* The folded s, appended to out[n ..] after a ' ' when n > 0 (a term never has a space, so a match cannot straddle two fields); at most max code points and a 0 in out[max]. The new n.
 * *seen (when non-NULL) is set when a character of the hanzi range went in. With py a character that has readings is its set of initials (SE_MASK | bits). */
static unsigned se_cat_ex(const char *s, unsigned *out, unsigned n, unsigned max, int py, int *seen) {
    unsigned c, o[2], k, i, w;
    if (n && n < max) out[n++] = ' ';
    while (n + 2 <= max && (c = se_next(&s))) {
        if (c - SE_HZ0 < SE_HZN) {
            if (seen) *seen = 1;
            if (py && (w = se_hanzi(c))) {
                out[n++] = SE_MASK | w;
                continue;
            }
        }
        k = se_cp(c, o);
        for (i = 0; i < k; ++i) {
            if (o[i] == 0x3099 || o[i] == 0x309a) {
                if (n && (w = se_voice(out[n - 1], o[i]))) out[n - 1] = w;
                continue;
            }
            out[n++] = o[i];
        }
    }
    out[n] = 0;
    return n;
}

static unsigned se_cat(const char *s, unsigned *out, unsigned n, unsigned max, int py) {
    return se_cat_ex(s, out, n, max, py, &se.seen);
}

/* The folded text alone (a query). External so that the compiler keeps its general form: test/pod/search.py calls it with texts and room of its own. */
__attribute__((noinline)) unsigned se_fold(const char *s, unsigned *out, unsigned max) {
    return se_cat(s, out, 0, max, 0);
}

/* Matching */
static int se_find(const unsigned *key, unsigned n, const unsigned *t, unsigned tn) {
    unsigned i, j;
    for (i = 0; i + tn <= n; ++i) {
        for (j = 0; j < tn; ++j) {
            unsigned k = key[i + j], d = t[j] - 'a'; /* a set of initials holds the letter when its bit is set */
            if (k != t[j] && !(k >= SE_MASK && d < 26 && (k >> d & 1))) break;
        }
        if (j == tn) return (int)i;
    }
    return -1;
}

/* The query as terms: the folded text split at spaces. */
static void se_set_query(const char *text) {
    unsigned n, i = 0, s;
    se.nterms = 0;
    snprintf(se.query, sizeof se.query, "%s", text);
    n = se_fold(se.query, se.q, SE_QMAX);
    se.nq = (int)n;
    while (i < n && se.nterms < SE_TERMS) {
        while (i < n && se.q[i] == ' ') ++i;
        s = i;
        while (i < n && se.q[i] != ' ') ++i;
        if (i > s) se.toff[se.nterms] = s, se.tlen[se.nterms++] = i - s;
    }
}

/* Is the key's first field (pn code points) the whole query, the terms joined by single spaces? */
static int se_exact(const unsigned *key, unsigned pn) {
    unsigned k = 0, j;
    int t;
    for (t = 0; t < se.nterms; ++t) {
        if (t) {
            if (k >= pn || key[k] != ' ') return 0;
            ++k;
        }
        if (k + se.tlen[t] > pn) return 0;
        for (j = 0; j < se.tlen[t]; ++j)
            if (key[k + j] != se.q[se.toff[t] + j]) return 0;
        k += se.tlen[t];
    }
    return k == pn;
}

/* Does the key (n code points, its first field pn long) hold every term? -1 no; else the quality: 0 the first field is the whole query, 1 the key starts with the first term (a title that
 * begins with what was typed), 2 otherwise. A record's initials key (SE_MASK entries) is one more call of this on its own array (se_search), the better quality of the two kept. */
static int se_test(const unsigned *key, unsigned n, unsigned pn) {
    int t, pos, prefix = 0;
    if (!se.nterms) return -1;
    for (t = 0; t < se.nterms; ++t) {
        pos = se_find(key, n, se.q + se.toff[t], se.tlen[t]);
        if (pos < 0) return -1;
        if (t == 0 && pos == 0) prefix = 1;
    }
    if (!prefix) return 2;
    return se_exact(key, pn) ? 0 : 1;
}

/* The key of a record of a kind: its fields in order, folded (with py: the characters with readings as their initials); *pn the length of the first one (the name). The title of a song falls
 * back to its file name. */
static unsigned se_song_key(void *rec, unsigned *key, unsigned *pn, int py, int *seen) {
    unsigned n = *pn =
        se_cat_ex(*cc_str(rec, REC_TITLE) ? cc_str(rec, REC_TITLE) : cc_str(rec, REC_NAME), key, 0, SE_KEY, py, seen);
    n = se_cat_ex(cc_str(rec, REC_ARTIST), key, n, SE_KEY, py, seen);
    return se_cat_ex(cc_str(rec, REC_ALBUM), key, n, SE_KEY, py, seen);
}

static unsigned se_key_ex(void *rec, int kind, unsigned *key, unsigned *pn, int py, int *seen) {
    unsigned n;
    if (kind == SE_ARTIST || kind == SE_PLAYLIST)
        return *pn = se_cat_ex(cc_str(rec, REC_TITLE), key, 0, SE_KEY, py, seen);
    if (kind == SE_ALBUM) {
        const char *al = cc_str(rec, REC_ALBUM);
        n = *pn = se_cat_ex(*al ? al : cc_str(rec, REC_TITLE), key, 0, SE_KEY, py, seen);
        return se_cat_ex(cc_str(rec, REC_ARTIST), key, n, SE_KEY, py, seen);
    }
    return se_song_key(rec, key, pn, py, seen);
}

static unsigned se_key(void *rec, int kind, unsigned *key, unsigned *pn, int py) {
    return se_key_ex(rec, kind, key, pn, py, &se.seen);
}

/* Titles: the same folding, terms and initials for a list of titles that is not the library (the Podcasts page's search inside one show, patch/pcfind.c / patch/lvpods.c). The state is this file's `se`, so
 * it refuses while a Search page exists; one title is one key. A term that is all digits is a whole number: it matches a run of digits (leading zeros dropped on both sides) that is bounded by
 * characters that are not digits, so 37 is in "Ep 37", "EP037" and "#37", not in "137", "2037" or "370". */
static void se_py_hold(void);
static int se_digit(unsigned c) { return c - '0' < 10u; }

static int se_num_find(const unsigned *key, unsigned n, const unsigned *t, unsigned tn) {
    unsigned i = 0, j, a, b, z = 0;
    while (z < tn && t[z] == '0') ++z; /* the term without its leading zeros */
    while (i < n) {
        if (!se_digit(key[i])) {
            ++i;
            continue;
        }
        a = i;
        while (i < n && se_digit(key[i])) ++i;
        b = i; /* the run [a, b) */
        while (a < b && key[a] == '0') ++a;
        if (b - a != tn - z) continue;
        for (j = 0; j < b - a && key[a + j] == t[z + j]; ++j) {
        }
        if (j == b - a) return 1;
    }
    return 0;
}

static int se_titles_test(const unsigned *key, unsigned n) {
    int t;
    if (!se.nterms) return 0;
    for (t = 0; t < se.nterms; ++t) {
        const unsigned *q = se.q + se.toff[t];
        unsigned l = se.tlen[t], i;
        for (i = 0; i < l && se_digit(q[i]); ++i) {
        }
        if (i == l ? !se_num_find(key, n, q, l) : se_find(key, n, q, l) < 0) return 0;
    }
    return 1;
}

int search_titles_open(void) {
    if (se.titles || se.lv) return -1;
    memset(&se, 0, sizeof se);
    se.titles = 1;
    return 0;
}

void search_titles_close(void) {
    if (!se.titles) return;
    if (se.py) se_py_drop();
    memset(&se, 0, sizeof se);
}

void search_titles_hold(void) {
    if (se.titles) se_py_hold();
}

int search_titles_hanzi(const char *title) {
    unsigned c;
    while ((c = se_next(&title))) {
        if (c - SE_HZ0 < SE_HZN) return 1;
    }
    return 0;
}

int search_titles_query(const char *text) {
    if (!se.titles) return 0;
    se_set_query(text);
    return se.nterms;
}

int search_titles_match(const char *title) {
    unsigned key[SE_KEY + 2], n;
    if (!se.titles || !se.nterms) return 0;
    se.seen = 0;
    n = se_cat(title, key, 0, SE_KEY, 0);
    if (se_titles_test(key, n)) return 1;
    if (!se.py || !se.seen) return 0;
    n = se_cat(title, key, 0, SE_KEY, 1);
    return se_titles_test(key, n);
}

/* Reentrant song filter for in-playlist search (does not touch `se`). */
void search_filter_hold(search_filter_t *f) {
    if (f && !f->py) f->py = se_py_acquire();
}

void search_filter_close(search_filter_t *f) {
    if (!f) return;
    if (f->py) se_py_drop();
    memset(f, 0, sizeof *f);
}

int search_filter_query(search_filter_t *f, const char *text) {
    char buf[SE_QMAX];
    unsigned n, i = 0, s;
    if (!f) return 0;
    f->nterms = 0;
    snprintf(buf, sizeof buf, "%s", text ? text : "");
    n = se_cat_ex(buf, f->q, 0, SE_QMAX, 0, (int *)0);
    while (i < n && f->nterms < SE_TERMS) {
        while (i < n && f->q[i] == ' ') ++i;
        s = i;
        while (i < n && f->q[i] != ' ') ++i;
        if (i > s) f->toff[f->nterms] = s, f->tlen[f->nterms++] = i - s;
    }
    return f->nterms;
}

static int se_filter_test(const search_filter_t *f, const unsigned *key, unsigned n) {
    int t;
    for (t = 0; t < f->nterms; ++t)
        if (se_find(key, n, f->q + f->toff[t], f->tlen[t]) < 0) return 0;
    return 1;
}

static int se_filter_rec(const search_filter_t *f, void *rec, int kind) {
    unsigned key[SE_KEY + 2], n, pn;
    int seen = 0;
    if (!f || !f->nterms || !rec) return 0;
    n = se_key_ex(rec, kind, key, &pn, 0, &seen);
    if (se_filter_test(f, key, n)) return 1;
    if (!f->py || !seen) return 0;
    n = se_key_ex(rec, kind, key, &pn, 1, &seen);
    return se_filter_test(f, key, n);
}

int search_filter_song(const search_filter_t *f, void *rec) { return se_filter_rec(f, rec, SE_SONG); }
int search_filter_album(const search_filter_t *f, void *rec) { return se_filter_rec(f, rec, SE_ALBUM); }
int search_filter_name(const search_filter_t *f, void *rec) { return se_filter_rec(f, rec, SE_ARTIST); }

/* The library: read once (step-by-step on idle ticks or finished on demand), searched in memory */
static void se_free_data(void) {
    int k;
    for (k = 0; k < SE_KINDS; ++k) {
        if (se.lists[k] && (k != SE_SONG || se.src)) deque_destroy(se.lists[k]); /* the song list is the stock's own */
        free(se.cand[k]);
        free(se.sc[k]);
        se.lists[k] = (void *)0, se.cand[k] = (unsigned *)0, se.sc[k] = (unsigned char *)0;
        se.n[k] = se.nc[k] = 0;
    }
    free(se.ar_head);
    free(se.ar_next);
    free(se.ar_cov);
    se.ar_head = se.ar_next = se.ar_cov = (unsigned *)0;
    se.ar_mask = 0;
    se.ar_idx = 0;
    se.pn = se.prefix_len = se.loaded = se.warm = 0;
    memset(&se.covers, 0, sizeof se.covers);
}

/* The stock song list the rows index is still the one in *pdeq_showlist (another page's query replaces it). */
static int se_valid(void) {
    void *l = se.lists[SE_SONG];
    return se.src || !l || (*(void **)PDEQ_SHOWLIST == l && deque_size(l) == se.n[SE_SONG]);
}

/* The engine's dictionary for the initials, held for the page's life; without it the search just has none. */
static void se_py_hold(void) {
    if (!se.py) se.py = se_py_acquire();
}

static void se_size_kind(int k) {
    if (!se.lists[k]) return;
    se.n[k] = deque_size(se.lists[k]);
    se.cand[k] = calloc(se.n[k], sizeof *se.cand[k]);
    se.sc[k] = calloc(se.n[k], 1);
    if (!se.cand[k] || !se.sc[k]) { /* no memory for this type: it has no results */
        free(se.cand[k]);
        free(se.sc[k]);
        se.cand[k] = (unsigned *)0, se.sc[k] = (unsigned char *)0;
    }
}

/* Advance local library warming by one bounded stage (Pinyin engine, Artists, Albums, Playlists, Songs).
 * Songs runs last so *pdeq_showlist holds the library and g_class_type is 0xf001 when warming completes. */
static int se_load_step(void) {
    void *list;
    if (se.src || se.loaded) return 0;
    if (se.warm == SE_W_PY) {
        se.warm = SE_W_ARTIST;
        if (!se.py) {
            se_py_hold();
            return 1;
        }
    }
    switch (se.warm) {
    case SE_W_ARTIST:
        if (*(volatile int *)ARTIST_TYPE != 1 && as_mask() && (list = as_rows()) != (void *)0 && deque_size(list))
            se.lists[SE_ARTIST] =
                list; /* the artist split is on: one row per name, marked (patch/artsplit.c), so a name that only occurs inside another's field is found and opens its own page */
        else if (loadLocalClassList(CLASS_ARTISTS) > 0 && (list = *(void **)PDEQ_SHOWLIST) != (void *)0 &&
                 deque_size(list))
            se.lists[SE_ARTIST] = cc_copy_list(list);
        se_size_kind(SE_ARTIST);
        se.warm = SE_W_ALBUM;
        return 1;
    case SE_W_ALBUM:
        se.lists[SE_ALBUM] = cc_albums();
        se_size_kind(SE_ALBUM);
        se.warm = SE_W_PLAYLIST;
        return 1;
    case SE_W_PLAYLIST:
        if (loadLocalClassList(CLASS_PLAYLISTS) > 0 && (list = *(void **)PDEQ_PLAYLIST) != (void *)0 &&
            deque_size(list))
            se.lists[SE_PLAYLIST] = cc_copy_list(list);
        se_size_kind(SE_PLAYLIST);
        se.warm = SE_W_SONG;
        return 1;
    case SE_W_SONG:
        if (loadLocalClassList(CLASS_ALL_SONGS) > 0 && (list = *(void **)PDEQ_SHOWLIST) != (void *)0 &&
            deque_size(list))
            se.lists[SE_SONG] = list;
        *(int *)G_CLASS_TYPE = CLASS_ALL_SONGS;
        se_size_kind(SE_SONG);
        se.warm = SE_W_DONE;
        se.loaded = 1;
        return 1;
    default:
        se.loaded = 1;
        return 0;
    }
}

/* Complete any remaining local warm stages (reloading from scratch if already loaded or stale), or fetch source lists. */
static void se_load(void) {
    int k;
    if (se.src) { /* the cached results of the last search; the server did the matching */
        se_free_data();
        se.lists[SE_ARTIST] = se.src->list(se.src, LS_SEARCH_ARTISTS, (void *)0);
        se.lists[SE_ALBUM] = se.src->list(se.src, LS_SEARCH_ALBUMS, (void *)0);
        se.lists[SE_SONG] = se.src->list(se.src, LS_SEARCH_SONGS, (void *)0);
        if (se.src == &lib_td) se.lists[SE_PLAYLIST] = se.src->list(se.src, LS_SEARCH_PLAYLISTS, (void *)0);
        for (k = 0; k < SE_KINDS; ++k) se_size_kind(k);
        se.loaded = 1;
        return;
    }
    if (se.loaded || !se_valid()) se_free_data();
    while (!se.loaded) se_load_step();
}

static int se_extends(const unsigned *q, int n) {
    int i;
    if (!n || se.nq < n) return 0;
    for (i = 0; i < n; ++i)
        if (se.q[i] != q[i]) return 0;
    return 1;
}

/* Extending a query filters in place. Keep one wider prefix for backspace as long as it still
 * matches. Its candidates take at most half the array, so even a full restore cannot overwrite
 * them. Discard it before a different query can fill the array again. */
static void se_search(void) {
    int k, ext = se_extends(se.pq, se.pn);
    unsigned i, key[SE_KEY + 2], key2[SE_KEY + 2], pn, kn;
    if (!se_extends(se.prefix, se.prefix_len)) se.prefix_len = 0;
    for (k = 0; k < SE_KINDS; ++k) {
        unsigned m, w = 0;
        unsigned *from = ext ? se.cand[k] : (unsigned *)0;
        void *list = se.lists[k];
        if (!list || !se.cand[k] || !se.nterms) {
            se.nc[k] = 0;
            continue;
        }
        if (se.src) { /* every result is a match, in the server's order, all of one quality */
            for (i = 0; i < se.n[k]; ++i) se.cand[k][i] = i, se.sc[k][i] = 1;
            se.nc[k] = se.n[k];
            continue;
        }
        m = ext ? se.nc[k] : se.n[k];
        if (k == SE_SONG) {
            if (!se.prefix_len && ext && se.nq > se.pn && m && m <= 4096 && m <= se.n[k] / 2) {
                se.prefix_len = se.pn, se.saved = m;
                memcpy(se.prefix, se.pq, sizeof se.pq);
                memcpy(se.cand[k] + se.n[k] - m, from, m * sizeof *from);
            } else if (!ext && se.prefix_len) {
                m = se.saved;
                from = se.cand[k] + se.n[k] - m;
            }
        }
        for (i = 0; i < m; ++i) {
            unsigned idx = from ? from[i] : i;
            void *rec = deque_at(list, idx);
            int tier;
            if ((k == SE_ARTIST || k == SE_ALBUM) && *(int *)((char *)rec + REC_ID) == -1)
                continue; /* "Unknown Artist" / "Unknown Album" */
            se.seen = 0;
            kn = se_key(rec, k, key, &pn, 0);
            tier = se_test(key, kn, pn);
            if (se.py && se.seen &&
                (tier < 0 ||
                 tier ==
                     2)) { /* a record with Chinese characters: its initials can only improve a match that is not a prefix (an initials match is never exact) */
                int t2;
                kn = se_key(rec, k, key2, &pn, 1);
                t2 = se_test(key2, kn, pn);
                if (t2 >= 0 && (tier < 0 || t2 < tier)) tier = t2;
            }
            if (tier >= 0) se.cand[k][w] = idx, se.sc[k][w++] = (unsigned char)tier;
        }
        se.nc[k] = w;
    }
    memcpy(se.pq, se.q, sizeof se.q);
    se.pn = se.nterms ? se.nq : 0;
}

/* The rows of the selected chip */
static void se_add(int kind, unsigned idx) {
    se.rows[se.nrows].kind = (unsigned char)kind;
    se.rows[se.nrows++].idx = idx;
}

static void se_build(void) {
    int t, o, k, cap;
    unsigned j;
    se.nrows = 0;
    if (se.chip == CH_TOP) {
        if (se.src) {
            /* Remote hits share one tier; interleave across types in server order so one type cannot fill the page. */
            for (j = 0; se.nrows < SE_CAP_TOP; ++j) {
                int any = 0;
                for (o = 0; o < SE_KINDS && se.nrows < SE_CAP_TOP; ++o) {
                    k = se_top_order[o];
                    if (j < se.nc[k]) se_add(k, se.cand[k][j]), any = 1;
                }
                if (!any) break;
            }
        } else {
            for (t = 0; t < 3; ++t)
                for (o = 0; o < SE_KINDS; ++o)
                    for (j = 0, k = se_top_order[o]; j < se.nc[k] && se.nrows < SE_CAP_TOP; ++j)
                        if (se.sc[k][j] == t) se_add(k, se.cand[k][j]);
        }
    } else {
        k = se_chip_kind[se.chip], cap = (int)se_cap[k];
        for (t = 0; t < 3; ++t)
            for (j = 0; j < se.nc[k] && se.nrows < cap; ++j)
                if (se.sc[k][j] == t) se_add(k, se.cand[k][j]);
    }
}

/* Recent searches: the last SE_REC_MAX queries the user committed to (a result tapped, the action key), newest first, in SEARCH_RECENT_FILE (one UTF-8 line each). */
static unsigned se_rec_fold(const char *t, unsigned *f) { return se_fold(t, f, SE_QMAX); }

/* The index of the entry that folds as t, or -1. */
static int se_rec_find(const char *t) {
    unsigned f[SE_QMAX + 2], g[SE_QMAX + 2], n = se_rec_fold(t, f), i, j;
    for (i = 0; i < (unsigned)se.nrec; ++i) {
        if (se_rec_fold(se.rec[i], g) != n) continue;
        for (j = 0; j < n && f[j] == g[j]; ++j) {
        }
        if (j == n) return (int)i;
    }
    return -1;
}

/* The history file: the settings folder's for the library, each remote source's own card folder so histories don't mix. */
static const char *se_rec_file(void) {
    if (se.src == &lib_td) return TD_SEARCH_HIST_FILE;
    return se.src ? SBA_DIR "/search-history" : SEARCH_RECENT_FILE;
}

static void se_rec_save(void) {
    char buf[SE_REC_MAX * SE_QMAX + 1];
    unsigned k = 0, n;
    int i;
    if (se.src == &lib_td) tda_ensure_dir();
    for (i = 0; i < se.nrec; ++i) {
        for (n = 0; se.rec[i][n]; ++n) {
        }
        memcpy(buf + k, se.rec[i], n);
        k += n;
        buf[k++] = '\n';
    }
    buf[k] = 0;
    home_write_atomic(se_rec_file(), buf);
}

/* The file into se.rec; anything malformed (too long, a line too long, empty or control characters, a repeat, too many lines) is no history at all. */
static void se_rec_load(void) {
    char buf[SE_REC_MAX * SE_QMAX + 2];
    int fd, n, p = 0;
    se.nrec = 0;
    fd = open(se_rec_file(), 0, 0);
    if (fd >= 0) {
        n = read(fd, buf, sizeof buf);
        close(fd);
        while (n > 0 && n < (int)sizeof buf && p < n) {
            int e = p, i;
            while (e < n && buf[e] != '\n') ++e;
            if (e == p || e - p >= SE_QMAX || se.nrec == SE_REC_MAX) goto bad;
            for (i = p; i < e; ++i)
                if ((unsigned char)buf[i] < 0x20) goto bad;
            memcpy(se.rec[se.nrec], buf + p, (unsigned)(e - p));
            se.rec[se.nrec][e - p] = 0;
            if (se_rec_find(se.rec[se.nrec]) >= 0) goto bad;
            se.nrec++;
            p = e + 1;
        }
        if (n >= (int)sizeof buf) goto bad;
    }
    return;
bad:
    se.nrec = 0;
}

/* A query the user committed to: trimmed, at the top (an entry that folds the same moves there), the file written only when the list changed. */
static void se_rec_add(const char *text) {
    char t[SE_QMAX];
    unsigned n = 0;
    int i, at;
    while (*text == ' ' || *text == '\t') ++text;
    while (text[n]) ++n;
    while (n && (text[n - 1] == ' ' || text[n - 1] == '\t')) --n;
    if (!n || n >= SE_QMAX) return;
    memcpy(t, text, n);
    t[n] = 0;
    at = se_rec_find(t);
    if (at == 0 && !strcmp(se.rec[0], t)) return;
    if (at < 0) at = se.nrec < SE_REC_MAX ? se.nrec++ : SE_REC_MAX - 1;
    for (i = at; i > 0; --i) memcpy(se.rec[i], se.rec[i - 1], SE_QMAX);
    memcpy(se.rec[0], t, n + 1);
    se_rec_save();
}

static void se_rec_remove(int at) {
    int i;
    for (i = at; i + 1 < se.nrec; ++i) memcpy(se.rec[i], se.rec[i + 1], SE_QMAX);
    se.nrec--;
    se_rec_save();
}

/* Build an in-memory artist -> albums bucket index once per SE_ALBUM load (no disk I/O), preserving library order. */
static void se_ar_index_build(void) {
    unsigned n = se.n[SE_ALBUM], buckets = 64, i;
    se.ar_idx = 1;
    if (!se.lists[SE_ALBUM] || !n) return;
    while (buckets < 8192 && buckets / 2 < n) buckets <<= 1;
    se.ar_head = calloc(buckets, sizeof *se.ar_head);
    se.ar_next = calloc(n, sizeof *se.ar_next);
    if (!se.ar_head || !se.ar_next) {
        free(se.ar_head);
        free(se.ar_next);
        se.ar_head = se.ar_next = (unsigned *)0;
        return;
    }
    se.ar_mask = buckets - 1;
    for (i = n; i > 0; --i) {
        unsigned idx = i - 1, b;
        const char *ar = cc_str(deque_at(se.lists[SE_ALBUM], idx), REC_ARTIST);
        if (!*ar) continue;
        b = m1_fnv_fold(FNV_SEED, ar) & se.ar_mask;
        se.ar_next[idx] = se.ar_head[b];
        se.ar_head[b] = idx + 1;
    }
    if (se.n[SE_ARTIST]) se.ar_cov = calloc(se.n[SE_ARTIST], sizeof *se.ar_cov);
}

static int se_artist_try(unsigned artist_idx, const char *name, void *a, char out[80], int *missed) {
    unsigned ckey;
    if (cc_nocase(cc_str(a, REC_ARTIST), name)) return 0;
    ckey = cc_album_key(a);
    if (!cc_url(out, ckey)) {
        *missed = 1;
        return 0;
    }
    if (!*missed && se.ar_cov && artist_idx < se.n[SE_ARTIST]) se.ar_cov[artist_idx] = ckey;
    return 1;
}

/* An artist's picture: the cover of the first album of theirs that has one, writing its URL directly into out. */
static int se_artist_cover(unsigned artist_idx, const char *name, char out[80]) {
    unsigned i, n = se.n[SE_ALBUM];
    int missed = 0;
    out[0] = 0;
    if (!*name || !se.lists[SE_ALBUM] || !n) return 0;
    if (se.ar_cov && artist_idx < se.n[SE_ARTIST] && se.ar_cov[artist_idx]) {
        if (cc_url(out, se.ar_cov[artist_idx])) return 1;
        se.ar_cov[artist_idx] = 0;
        out[0] = 0;
    }
    if (!se.ar_idx) se_ar_index_build();
    if (se.ar_head && se.ar_next) {
        unsigned k = se.ar_head[m1_fnv_fold(FNV_SEED, name) & se.ar_mask];
        for (; k; k = se.ar_next[k - 1])
            if (se_artist_try(artist_idx, name, deque_at(se.lists[SE_ALBUM], k - 1), out, &missed)) return 1;
    } else {
        for (i = 0; i < n; ++i)
            if (se_artist_try(artist_idx, name, deque_at(se.lists[SE_ALBUM], i), out, &missed)) return 1;
    }
    out[0] = 0;
    return 0;
}

static int se_star_w(int r) {
    void *rec;
    ls_row_t x;
    if (se.rows[r].kind != SE_SONG) return 0;
    rec = deque_at(se.lists[SE_SONG], se.rows[r].idx);
    if (!se.src) return fs_has_rec(rec) ? FS_STAR_ROOM : 0;
    memset(&x, 0, sizeof x);
    se.src->row(se.src, rec, &x);
    return x.fav ? FS_STAR_ROOM : 0;
}

static int se_artist_pinnable(void *rec) {
    const char *name = cc_str(rec, REC_TITLE);
    return I(rec, REC_ID) != -1 && *name && ap_key(name) && strlen(name) < PIN_STR;
}

int se_chip_count(const lib_src_t *src) { return !src || src == &lib_td ? SE_CHIPS : SEARCH_PLAYLISTS; }

/* Entry points: delegate directly to LVGL Search (patch/lvsearch.c). */
static int se_open(int scope, const lib_src_t *src) {
    if (se.titles || se.lv || scope < SEARCH_ALL || scope >= se_chip_count(src)) return -1;
    return lvsearch_open(scope, src);
}

int search_open_in(int scope) { return se_open(scope, (const lib_src_t *)0); }

int search_open(void) { return search_open_in(SEARCH_ALL); }

int search_open_src_in(const lib_src_t *src, int scope) {
    return se_open(scope, src == &lib_stock ? (const lib_src_t *)0 : src);
}

int search_open_src(const lib_src_t *src) { return search_open_src_in(src, SEARCH_ALL); }

/* Shared engine interface for patch/lvsearch.c (reuses folding, initials, ranking, history and source queries). */
int se_eng_open(int scope, const lib_src_t *src) {
    if (se.titles || se.lv || scope < SEARCH_ALL || scope >= se_chip_count(src)) return -1;
    memset(&se, 0, sizeof se);
    se.lv = 1, se.src = src;
    se.lo = SEARCH_ALL, se.hi = se_chip_count(src);
    se.chip = scope;
    se.rows = calloc(SE_MAX_ROWS, sizeof *se.rows);
    if (!se.rows) {
        memset(&se, 0, sizeof se);
        return -1;
    }
    se_rec_load();
    return 0;
}

void se_eng_close(void) {
    if (!se.lv) return;
    if (se.py) se_py_drop();
    se_free_data();
    free(se.rows);
    memset(&se, 0, sizeof se);
}

int se_eng_loaded(void) { return se.lv && se.loaded; }

int se_eng_warm_step(void) {
    if (!se.lv || se.src || se.loaded) return 0;
    return se_load_step();
}

void se_eng_invalidate(void) {
    if (!se.lv || se.src) return;
    se_free_data();
    se.query[0] = se.typed[0] = 0;
    se.nq = se.nterms = se.nrows = 0;
}

void se_eng_apply(const char *typed) {
    if (!se.lv) return;
    snprintf(se.typed, sizeof se.typed, "%s", typed ? typed : "");
    if (se.src) {
        se_set_query(se.typed);
        se_free_data();
        if (se.src == &lib_td) {
            int r = se.nterms ? tda_search(se.query) : TD_OK;
            se.rc = r == TD_OK ? SBA_OK : r == TD_NOWIFI ? SBA_NOWIFI : SBA_NOTFOUND;
            se.srch = se.nterms && r == TD_OK;
            se.sgen = tda_gen() + tda_cover_gen();
        } else {
            se.rc = se.nterms ? sba_search(se.query) : SBA_OK;
            se.srch = se.nterms && se.rc == SBA_OK;
            se.sgen = sba_gen() + sba_cover_gen();
        }
        se.nrows = 0;
        return;
    }
    if (!se.loaded || !se_valid()) se_load();
    se_set_query(se.typed);
    se_search();
    se_build();
}

int se_eng_poll(void) {
    int st;
    if (!se.lv || !se.src || !se.srch) return 0;
    if (se.src == &lib_td) {
        int code = TD_OK;
        if (tda_gen() + tda_cover_gen() == se.sgen) return 0;
        se.sgen = tda_gen() + tda_cover_gen();
        st = tda_state(TD_K_SEARCH, "", &code);
        se.rc = code == TD_OK ? SBA_OK : code == TD_NOWIFI ? SBA_NOWIFI : SBA_NOTFOUND;
        if (st != TD_ST_LOAD && st != TD_ST_NONE && !tda_search_is(se.query)) st = TD_ST_LOAD;
        if (st == TD_ST_LOAD) return 0;
        se.srch = 0;
        if (st != TD_ST_OK)
            se_free_data();
        else
            se_load();
        se_search();
        se_build();
        return 1;
    }
    if (sba_gen() + sba_cover_gen() == se.sgen) return 0;
    se.sgen = sba_gen() + sba_cover_gen();
    st = sba_state(SBA_K_SEARCH, "", &se.rc);
    if (st != SBA_ST_LOAD && st != SBA_ST_NONE && !sba_search_is(se.query)) st = SBA_ST_LOAD;
    if (st == SBA_ST_LOAD) return 0;
    se.srch = 0;
    if (st != SBA_ST_OK)
        se_free_data();
    else
        se_load();
    se_search();
    se_build();
    return 1;
}

void se_eng_chip(int k) {
    if (!se.lv || k < se.lo || k >= se.hi) return;
    se.chip = k;
    se_build();
}

int se_eng_valid(void) { return se_valid(); }
void se_eng_rec_add(const char *text) { se_rec_add(text); }
void se_eng_rec_remove(int at) { se_rec_remove(at); }
int se_eng_nrec(void) { return se.nrec; }
const char *se_eng_rec(int i) { return i >= 0 && i < se.nrec ? se.rec[i] : ""; }
int se_eng_nrows(void) { return se.nrows; }
int se_eng_nterms(void) { return se.nterms; }
int se_eng_srch(void) { return se.srch; }
int se_eng_rc(void) { return se.rc; }
int se_eng_lo(void) { return se.lo; }
int se_eng_hi(void) { return se.hi; }
int se_eng_chip_now(void) { return se.chip; }
const char *se_eng_query(void) { return se.query; }
void *se_eng_list(int kind) {
    if (kind < 0 || kind >= SE_KINDS) return (void *)0;
    if (kind == SE_SONG && !se_valid()) return (void *)0;
    return se.lists[kind];
}
int se_eng_artist_pinnable(void *rec) { return se_artist_pinnable(rec); }

void *se_eng_row(int r, int *kind, unsigned *idx, char title[160], char sub[160], int *star) {
    const se_row_t *w;
    void *rec;
    const char *a, *t;
    if (!se.lv || !se.rows || r < 0 || r >= se.nrows) return (void *)0;
    w = &se.rows[r];
    if (w->kind == SE_SONG && !se_valid()) return (void *)0;
    if (!se.lists[w->kind] || w->idx >= se.n[w->kind]) return (void *)0;
    rec = deque_at(se.lists[w->kind], w->idx);
    if (kind) *kind = w->kind;
    if (idx) *idx = w->idx;
    if (star) *star = se_star_w(r) != 0;
    if (title || sub) {
        a = cc_str(rec, REC_ARTIST), t = cc_str(rec, REC_TITLE);
        switch (w->kind) {
        case SE_ARTIST:
            if (sub) snprintf(sub, 160, "%s", TR("Artist"));
            break;
        case SE_ALBUM:
            if (*cc_str(rec, REC_ALBUM)) t = cc_str(rec, REC_ALBUM);
            if (sub) snprintf(sub, 160, *a ? "%s \xc2\xb7 %s" : "%s", TR("album"), a);
            break;
        case SE_PLAYLIST:
            if (sub) snprintf(sub, 160, se.src && *a ? "%s \xc2\xb7 %s" : "%s", TR("Playlist"), a);
            break;
        default:
            if (!*t) t = cc_str(rec, REC_NAME);
            if (sub) snprintf(sub, 160, *a ? "%s \xc2\xb7 %s" : "%s", TR(ls_song_key(se.src, "Song")), a);
            break;
        }
        if (title) snprintf(title, 160, "%s", t);
    }
    return rec;
}

int se_eng_cover(int r, char url[80], int *asked) {
    const se_row_t *w;
    void *rec;
    url[0] = 0;
    if (asked) *asked = 0;
    if (!se.lv || !se.rows || r < 0 || r >= se.nrows) return 0;
    w = &se.rows[r];
    if (w->kind == SE_SONG && !se_valid()) return 0;
    if (!se.lists[w->kind] || w->idx >= se.n[w->kind]) return 0;
    rec = deque_at(se.lists[w->kind], w->idx);
    if (se.src) {
        int res;
        memcpy(url, "file://", 8);
        res = se.src->cover(se.src, rec, 0, url + 7, 80 - 7);
        if (res > 0) return 1;
        url[0] = 0;
        if (res == 0 && asked) *asked = 1;
        return 0;
    }
    switch (w->kind) {
    case SE_ARTIST: {
        int ar = ap_lookup(cc_str(rec, REC_TITLE), AP_LIST, url);
        if (ar == AP_PHOTO || ar == AP_LEAD) return 1;
        return se_artist_cover(w->idx, cc_str(rec, REC_TITLE), url);
    }
    case SE_ALBUM:
        cc_page_cover(&se.covers, se.lists[SE_ALBUM], cc_album_key(rec),
                      *cc_str(rec, REC_ALBUM) ? cc_str(rec, REC_ALBUM) : cc_str(rec, REC_TITLE), url);
        return url[0] != 0;
    case SE_PLAYLIST:
        return 0;
    default:
        cc_page_cover(&se.covers, se.lists[SE_ALBUM], cc_album_key(rec), cc_str(rec, REC_ALBUM), url);
        return url[0] != 0;
    }
}

void se_eng_sheet_act(int kind, int idx, int act) {
    void *rec;
    const char *name;
    if (!se.lv || se.src || kind < 0 || kind >= SE_KINDS || !se.lists[kind] || idx < 0 || idx >= (int)se.n[kind])
        return;
    if (kind == SE_SONG && !se_valid()) return;
    rec = deque_at(se.lists[kind], (unsigned)idx);
    if (!rec) return;
    name = cc_str(rec, kind == SE_ALBUM ? REC_ALBUM : REC_TITLE);
    if (kind == SE_ALBUM) {
        pins_album_act(name, cc_album_key(rec), cc_str(rec, REC_PATH), act);
    } else if (kind == SE_PLAYLIST) {
        int id = I(rec, REC_DISC);
        if (act != RMA_PIN)
            pins_playlist_act(id, name, act);
        else if (pins_has_playlist(id, name))
            pins_unpin_playlist(id, name);
        else
            pins_pin_playlist(id, name, (const unsigned *)0, 0);
    } else if (act == RMA_PIN) {
        if (pins_has_artist(name))
            pins_unpin_artist(name);
        else
            pins_pin_artist(name);
    } else if (songs_play_artist(rec, CLASS_ARTISTS, act == RMA_SHUFFLE ? SO_SHUFFLE : SO_IN_ORDER) < 0)
        pod_toast(TR("Can't play"));
    if (!se_valid()) {
        se_load();
        se_search();
        se_build();
    }
}
