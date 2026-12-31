/* M1+ Music Artists, Genres and Composers: the stock rows (loadLocalClassList 0xf004, 0xf006, 0xf005), their order,
 * sections and pins, for the page drawn by patch/lvartists.c (docs/modules/artists.md).
 * The Artists list hands an artist's albums to Cover Flow through coverflow_artist.
 */
#include "offsets.inc"
#include "stock.h"
#include "home.h"
#include "covercache.h"
#include "sorttags.h"
#include "common.h"
#include "grid.h"
#include "azlist.h"
#include "artistphoto.h"
#include "libsrc.h"
#include "artists.h"
#include "albums.h"
#include "artsplit.h"
#include "genresplit.h"
#include "coverflow.h"
#include "entries.h"
#include "rowmenu.h"
#include "songops.h"
#include "pins.h"

#define MAX_ARTISTS 20000 /* one byte of rank and four of order each, no widget: bounded by the stock list's own size */

static const char *ar_name(void *r) {
    const char *s = r ? *(const char **)((char *)r + REC_TITLE) : (const char *)0;
    return s ? s : "";
}

/* One row for the artist `name`, as the Albums page and Cover Flow take it (artists.h). */
void *artists_find(const char *name) {
    void *list, *one;
    unsigned i, n;
    if (!name || !*name) return (void *)0;
    if (*(volatile int *)ARTIST_TYPE != 1 && as_mask()) {
        one = as_first_row(name); /* the split on: the first name of the field */
        if (one) return one;
    }
    if (loadLocalClassList(CLASS_ARTISTS) <= 0) return (void *)0;
    list = *(void **)PDEQ_SHOWLIST;
    n = list ? deque_size(list) : 0;
    for (i = 0; i < n; i++) {
        void *r = deque_at(list, i);
        if (*(int *)((char *)r + REC_ID) == -1 || cc_nocase(cc_str(r, REC_TITLE), name)) continue;
        one = _create_deque(
            "stSongInfo"); /* the page takes its own copy of the row; this list only carries it there (and keeps the stock list's reload from pulling it away) */
        if (!one) return (void *)0;
        deque_init(one);
        _deque_push_back(one, r);
        return one;
    }
    return (void *)0;
}

/* A tap: an artist's or a composer's albums on our Albums page (Cover Flow if that window will not open); a genre's songs on our Songs page (the stock row tap's classinfo and class 0xff09, songs_open_genre). */
void artists_tap(void *rows, unsigned row, unsigned cls) {
    if (cls == CLASS_GENRES) {
        void *r = deque_at(rows, row);
        int unknown = *(int *)((char *)r + REC_ID) == -1;
        if (gs_is_row(r))
            songs_open_genre_split(ar_name(r), unknown); /* a name the genre split made: every tag that names it */
        else
            songs_open_genre(ar_name(r), unknown);
    } else if (albums_open_artist(rows, row, cls) == -1)
        coverflow_artist(rows, row, cls);
}

/* The display order: all rows but the "Unknown Artist" row (id -1) are sorted as the album Artist order sorts names (cc_name_keys / cc_key_cmp: digit runs by
 * value, ASCII case aside, a leading "The " and white space dropped, a CJK name placed by its pinyin initials among the Latin ones; ties keep the stock order).
 * The Unknown rows keep their stock positions (stock puts them last) and the sorted rows fill the other positions in order, so "The Beatles" reaches B wherever
 * a fixed row sits. The stock rows are never reordered: order[] is the stock row number at each position; NULL (stock order) when there is no memory. */
static void **ar_rec __attribute__((section(".scratch")));
static const char **ar_key __attribute__((section(".scratch")));

static int ar_fixed(void *r) { return *(int *)((char *)r + REC_ID) == -1; }

static int ar_cmp(unsigned a, unsigned b) {
    int d = cc_key_cmp(ar_key[a], ar_key[b]);
    return d ? d : a < b ? -1 : a > b;
}

/* The name a row is ordered and filed by. tags (the library's artists): the sort tag when Use Sort Tags is on (patch/sorttags.c), else the name shown. */
static const char *ar_text(const void *ctx, unsigned i) { return ar_name(((void *const *)ctx)[i]); }
static const char *ar_tag_text(const void *ctx, unsigned i) { return st_person(ar_text(ctx, i)); }

unsigned *artists_order(void *rows, unsigned count, unsigned cls, int rev, int tags) {
    unsigned i, n = 0, *v, *order;
    int keyed =
        cls == CLASS_ARTISTS; /* Genres and Composers keep stock's order (the in-memory title sort) unless reversed */
    ar_key = (const char **)0;
    if (tags) st_begin();
    if (count < 2 || (!keyed && !rev)) return (unsigned *)0;
    order = calloc(count, sizeof *order);
    ar_rec = calloc(count, sizeof *ar_rec);
    if (order && ar_rec) {
        for (i = 0; i < count; ++i) ar_rec[i] = deque_at(rows, i);
        if (keyed) ar_key = cc_name_keys(count, tags ? ar_tag_text : ar_text, ar_rec);
    }
    if (!order || !ar_rec || (keyed && !ar_key)) {
        free(order);
        order = (unsigned *)0;
    } else {
        v = order; /* the sorted rows first (their stock numbers), then spread over the positions the fixed rows leave */
        for (i = 0; i < count; ++i)
            if (!ar_fixed(ar_rec[i])) v[n++] = i;
        if (keyed) cc_heapsort(v, n, ar_cmp);
        if (rev) /* Z-A: the sorted rows the other way round; the Unknown rows still keep their stock (last) positions */
            for (i = 0; i < n / 2; ++i) {
                unsigned t = v[i];
                v[i] = v[n - 1 - i], v[n - 1 - i] = t;
            }
        /* from the end: the next sorted row sits at or before i, so nothing still to read is overwritten */
        for (i = count; i-- > 0;) v[i] = ar_fixed(ar_rec[i]) ? i : v[--n];
    }
    free(ar_rec);
    free((void *)ar_key);
    ar_rec = (void **)0, ar_key = (const char **)0;
    return order;
}

/* The section ranks of the display order: the rank of the first character of the name the order compares (a leading "The " dropped, a CJK character as its pinyin
 * initial; a digit, a symbol and a name in another script are "#"), as the Songs page's Initial. The "Unknown ..." row (id -1; stock puts it last) takes the rank of the row before it: it is a stray by
 * nature and, as the last row of a run of single rows, could else tie with the row before it and swallow that row's section. The sections are then az_sections' (the
 * non-decreasing labelling: the list keeps its order, a row out of place stays in the section around it). No memory = a plain list. */
void artists_sections(az_t *al, void *rows, const unsigned *order, unsigned count, int rev, int tags) {
    unsigned char *rank;
    unsigned i, prev = 0;
    al->nsec = 0;
    rank = calloc(count, 1);
    if (!rank) return;
    for (i = 0; i < count; ++i) {
        void *r = deque_at(rows, order ? order[i] : i);
        const char *name = ar_name(r);
        int k = az_rank_of(cc_name_initial(tags ? st_person(name) : name)); /* (as the order files it) */
        if (rev) k = az_flip_rank(k); /* Z-A */
        rank[i] = *(int *)((char *)r + REC_ID) == -1 && i ? (unsigned char)prev : (unsigned char)k;
        prev = rank[i];
    }
    az_sections(al, rank, 1);
    free(rank);
    if (rev) /* the headers and the rail show the letters of those ranks: rank 0 is Z, 25 is A, 26 is "#" */
        az_flip_letters(al);
}

/* Pins, the rows and the openers */

int artists_pinnable(void *rec) {
    const char *name = ar_name(rec);
    return rec && *(int *)((char *)rec + REC_ID) != -1 && *name && ap_key(name) && strlen(name) < PIN_STR;
}

void artists_pin_toggle(void *rec) {
    const char *name = ar_name(rec);
    if (pins_has_artist(name))
        pins_unpin_artist(name);
    else
        pins_pin_artist(name);
}

/* The page is in front again: a re-check on an artist's page since the circles were last looked at made, replaced or removed a photo, so every circle is looked for again (the tiles dropped, the answers forgotten; one decode a tick as ever). */
int artists_changed(unsigned cls, int split, void *rows, unsigned count) {
    void *list = split                         ? (cls == CLASS_GENRES ? gs_rows() : as_rows())
                 : loadLocalClassList(cls) > 0 ? *(void **)PDEQ_SHOWLIST
                                               : (void *)0;
    unsigned n = list ? deque_size(list) : 0;
    int changed;
    if (n > MAX_ARTISTS) n = MAX_ARTISTS;
    changed = (n || count) && !(n && rows && count == n && ls_same_list(rows, n, list, n));
    if (list && split)
        deque_destroy(list);
    else if (list)
        deque_clear(list); /* (read for the comparison alone: the page has its own rows) */
    return changed;
}

void *artists_rows(unsigned cls, int *split) {
    void *list = (void *)0;
    *split = 0;
    if (cls == CLASS_ARTISTS && *(volatile int *)ARTIST_TYPE != 1 && as_mask())
        list = as_rows(); /* the artist split is on: one row per name (patch/artsplit.c) */
    else if (cls == CLASS_GENRES && gs_mask())
        list = gs_rows(); /* the genre split is on: one row per name (patch/genresplit.c) */
    if (list) {
        *split = 1;
        return list;
    }
    list = loadLocalClassList(cls) > 0 ? *(void **)PDEQ_SHOWLIST : (void *)0;
    return list && deque_size(list) ? lib_take_list(list) /* (not copied: *pdeq_showlist is left empty) */
                                    : (void *)0;
}

/* The page's saved order: artists-sort, genres-sort or composers-sort, one character: '0' Name A-Z (the default and any other content), 'a' Name Z-A. */
const char *artists_sort_file(unsigned cls) {
    return cls == CLASS_GENRES ? GENRES_SORT_FILE : cls == CLASS_COMPOSERS ? COMPOSERS_SORT_FILE : ARTISTS_SORT_FILE;
}

/* The Show group's rows (Artists only): flip the stock setting the way the stock switch does, then list again; the row already ticked does nothing. */
int artists_set_type(int type) {
    if (type == (*(volatile int *)ARTIST_TYPE == 1)) return 0;
    *(volatile int *)ARTIST_TYPE = type;
    write_int_config(type, "PLAYSET", "ARTISTTYPE");
    *(volatile unsigned char *)ARTIST_RELOAD = 1;
    return 1;
}

/* The page (patch/lvartists.c); one that will not open leaves the stock page. */
int artists_open(int home) { return lvartists_open(home) ? pod_home_open(home ? home : HOME_MYMUSIC) : 0; }

/* The same over a library source's LS_ARTISTS; NULL or &lib_stock is artists_open(0). */
int artists_open_src(const lib_src_t *src) {
    return src && src != &lib_stock ? lvartists_open_src(src) : artists_open(0);
}

int artists_open_src_in(const lib_src_t *src, void *scope, const char *title) {
    return src && src != &lib_stock ? lvartists_open_src_in(src, scope, title) : artists_open(0);
}
