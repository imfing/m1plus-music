/* M1+ Music Audiobooks: shared model, texts, playback, sheets and actions for the LVGL Audiobooks page
 * (patch/lvbooks.c, docs/modules/audiobooks.md "The page").
 *
 * Copyright (c) 2026 Xin. MIT licence (see LICENSE).
 */
#include "bkpage.h"
#include "home.h"
#include "i18n.h"
#include "podcasts.h"
#include "bkdl.h"
#include "entries.h"

_Static_assert(__builtin_offsetof(bk_t, level) == 244, "test/pod/lvbooks.py LEVEL");

static const char *const bk_speed_name[PC_SPEEDS] = {"1\xc3\x97", "1.25\xc3\x97", "1.5\xc3\x97",
                                                     "2\xc3\x97"}; /* "1x" with the multiplication sign U+00D7 */

/* ---------------------------------------------------------------------------
 * Texts
 */
void bk_cat(char *out, unsigned size, const char *s) {
    unsigned n = 0, k;
    while (out[n]) ++n;
    for (k = 0; s[k] && n + 1 < size; ++k) out[n++] = s[k];
    out[n] = 0;
}

static void bk_pct(char *out, unsigned size, unsigned permille) {
    unsigned p = permille / 10;
    pc_fmt(out, size, "%d%", p > 100 ? 100 : p);
}

void bk_kb_text(char *out, unsigned size, unsigned kb) {
    out[0] = 0;
    if (kb >= 10u << 20)
        pc_fmt(out, size, TR("%d GB"), (kb + 524288u) >> 20);
    else if (kb >= 1048576u) {
        unsigned tenths = (kb + 52428u) / 104858u;
        pc_fmt2(out, size, TR("%d.%d GB"), tenths / 10, tenths % 10);
    } else
        pc_fmt(out, size, TR("%d MB"), kb ? (kb + 1023) >> 10 : 0);
}

/* " - 12 parts" and the like: the second piece of a line after a middle dot. */
void bk_dot(char *out, unsigned size, const char *piece) {
    bk_cat(out, size, " \xc2\xb7 ");
    bk_cat(out, size, piece);
}

int bk_dl_kind(unsigned h) {
    int s = bd_state(h);
    return s == BD_S_RUN ? DR_RUN : s == BD_S_WAIT ? DR_WAIT : DR_IDLE;
}

/* A signature of the download as the page sees it: moves when the book fetched changes, a part ends, the download starts or ends. */
unsigned bk_dl_sig(void) {
    unsigned part, parts, got, total, h = bd_active();
    int wait;
    if (!h || !bd_progress(&part, &parts, &got, &total, &wait)) return 0;
    return h * 31u + part + 1u;
}

void bk_dl_mark(bk_t *s) {
    s->bgen = bd_gen();
    s->bsig = bk_dl_sig();
}

/* The parts the manifest of book k names: its tabs (four a part line) counted in a stream, 0 for no manifest or one that does not add up. A cheap look, not bd_open's 108 KB: the Library asks for every book. */
static unsigned bk_man_total(const bk_t *s, const bk_book_t *k) {
    char path[BK_FILE * 2 + 40], buf[1024];
    unsigned n = 0, tabs = 0, got = 0, i, at = 0;
    int fd, r;
    for (i = 0; s->root[i] && at < sizeof path - 1; ++i) path[at++] = s->root[i];
    path[at++] = '/';
    for (i = 0; k->dir[i] && at < sizeof path - 12; ++i) path[at++] = k->dir[i];
    path[at] = 0;
    bk_cat(path, sizeof path, "/" BD_MANIFEST);
    fd = open(path, O_RDONLY, 0);
    if (fd < 0) return 0;
    while ((r = (int)read(fd, buf, sizeof buf)) > 0 && got < BD_MAN_CAP) {
        got += (unsigned)r;
        for (i = 0; i < (unsigned)r; ++i) tabs += buf[i] == '\t';
    }
    close(fd);
    n = tabs / 4;
    return tabs % 4 || n > BK_MAX_PARTS ? 0 : n;
}

/* The open book's manifest read again (bd_open, 108 KB, freed at once; the parts of the card are read already, s->parts). A book with parts still to come lists every part the manifest names (s->mp, in the manifest's order):
 * the files on the card match their rows by name, the others are rows of their own with the manifest's size and time. A book with all its parts, or none, is the plain list of files. */
static void bk_man_rows(bk_t *s) {
    bd_book_t *b = bd_open(s->books[s->sel].dir);
    int i, j = 0, k;
    s->mrows = s->has_man = s->nm = 0;
    s->dl_missing = s->man_parts = s->man_secs = s->man_bytes = 0;
    if (!b) return;
    s->has_man = 1;
    s->man_parts = (unsigned)b->n;
    for (i = 0; i < b->n; ++i) {
        bk_mrow_t *r = &s->mp[i];
        const char *f = b->parts[i].file;
        unsigned n = 0, dot = 0, c;
        int p = -1;
        if (j < s->nparts &&
            !strcmp(s->parts[j].rel, f)) /* (the files are in the manifest's order unless the folder holds others) */
            p = j++;
        else
            for (k = 0; k < s->nparts; ++k)
                if (!strcmp(s->parts[k].rel, f)) p = k;
        for (c = 0; f[c] && n < BK_TITLE - 1; ++c) {
            r->title[n++] = f[c];
            if (f[c] == '.') dot = n;
        }
        r->title[dot > 1 ? dot - 1 : n] = 0; /* (the file name without its extension, as the model titles a part) */
        r->secs = b->parts[i].secs, r->bytes = b->parts[i].bytes, r->part = (short)p;
        s->man_secs += r->secs;
        s->man_bytes = r->bytes > 0xffffffffu - s->man_bytes ? 0xffffffffu : s->man_bytes + r->bytes;
        s->dl_missing += p < 0;
    }
    bd_free(b);
    if (s->dl_missing) s->mrows = 1, s->nm = (int)s->man_parts;
}

/* How many rows the Book level has, and the file (place in s->parts) of row r: -1 for a part that is not on the card yet. */
int bk_nrows(const bk_t *s) { return s->mrows ? s->nm : s->nparts; }
int bk_row_part(const bk_t *s, int r) { return r < 0 || r >= bk_nrows(s) ? -1 : s->mrows ? s->mp[r].part : r; }

/* The row of the part the player is on right now (the stock playing record's path is the part's file), -1 when it is on another book, music, or nothing. */
int bk_playing_row(const bk_t *s) {
    void *track = cc_playing();
    const char *pp = track ? *(const char **)((char *)track + REC_PATH) : (const char *)0;
    int r;
    if (!pp || bk_book_of(pp) != s->sel_hash) return -1;
    for (r = 0; r < bk_nrows(s); ++r) {
        char path[BK_FILE * 2 + BK_REL + 40];
        int p = bk_row_part(s, r);
        if (p >= 0 && bk_part_path(&s->books[s->sel], &s->parts[p], path, sizeof path) && !strcasecmp(path, pp))
            return r;
    }
    return -1;
}

/* The open book's manifest and the row that plays, read together (the rows make the playing part's place). */
static void bk_man_read(bk_t *s) {
    bk_man_rows(s);
    s->pl_row = bk_playing_row(s);
}

/* Percent of the part being fetched, 0 to 100 (the sizes are scaled down first: no 64-bit division). */
static unsigned bk_dl_pct(unsigned got, unsigned total) {
    unsigned p;
    while (total > (1u << 24)) got >>= 4, total >>= 4;
    p = total ? got * 100u / total : 0;
    return p > 100 ? 100 : p;
}

/* The first manifest part that is not on the card: where the job is, or stopped. */
static int bk_first_missing(const bk_t *s) {
    int i;
    for (i = 0; s->mrows && i < s->nm; ++i)
        if (s->mp[i].part < 0) return i;
    return -1;
}

/* "Failed: <why>" (Podcasts' In Progress rows): the page's word for the code. */
static void bk_failed_text(char *out, unsigned size, int code) {
    bk_cat(out, size, TR("Failed"));
    bk_cat(out, size, ": ");
    bk_cat(out, size, bf_word(code));
}

/* The row of the manifest part that the job is fetching, -1 when it is on no part of this book. */
static int bk_dl_row_now(const bk_t *s) {
    unsigned part, parts, got, total;
    int wait;
    if (bk_dl_kind(s->sel_hash) != DR_RUN || !bd_progress(&part, &parts, &got, &total, &wait)) return -1;
    return (int)part;
}

/* The grey line of manifest part i that is not on the card: the part being fetched says how far it is ("45%", "12 MB" when its length is unknown, Waiting while the job sleeps before a
 * retry); the part the last try failed on, "Failed: <why>"; the others their time and size, as the preview's rows. */
static void bk_miss_sub(const bk_t *s, int i, char *out, unsigned size) {
    unsigned part, parts, got, total;
    int wait, code;
    out[0] = 0;
    if (i == bk_dl_row_now(s) && bd_progress(&part, &parts, &got, &total, &wait)) {
        if (wait)
            bk_cat(out, size, TR("Waiting"));
        else if (total)
            bk_pct(out, size, bk_dl_pct(got, total) * 10u);
        else if (got >> 20)
            pc_fmt(out, size, TR("%d MB"), got >> 20);
        else /* (no length yet and no whole MB: not "0 MB" beside the ring) */
            bk_cat(out, size, TR("Downloading"));
        return;
    }
    if (bk_dl_kind(s->sel_hash) == DR_IDLE && bd_result(s->sel_hash, &code) == BD_R_FAILED &&
        i == bk_first_missing(s)) {
        bk_failed_text(out, size, code);
        return;
    }
    bf_line(out, size, 0, s->mp[i].secs, s->mp[i].bytes);
}

/* "Downloading · Part 13 of 37" ("Waiting · Part 13 of 37" while the job sleeps before a retry): the one wording of the Library's row and of the Book header while a job runs on the book. */
static void bk_dl_text(char *out, unsigned size, int wait, unsigned part, unsigned total) {
    char t[48];
    out[0] = 0;
    bk_cat(out, size, wait ? TR("Waiting") : TR("Downloading"));
    pc_fmt2(t, sizeof t, TR("Part %d of %d"), part + 1, total);
    bk_dot(out, size, t);
}

/* The reading progress, one wording for every line of the page: "Part 14 of 41 · 33%", "42%" (a book of one file), "Finished", "Not started · 12 parts" ("Not started" for one file). "" for a book with no part. */
static void bk_prog(char *out, unsigned size, int state, unsigned permille, unsigned cur, unsigned parts) {
    char t[48];
    out[0] = 0;
    if (!parts) return;
    if (state == BK_FINISHED) {
        bk_cat(out, size, TR("Finished"));
    } else if (state == BK_IN_PROGRESS) {
        if (parts > 1) {
            pc_fmt2(out, size, TR("Part %d of %d"), cur + 1, parts);
            bk_pct(t, sizeof t, permille);
            bk_dot(out, size, t);
        } else
            bk_pct(out, size, permille);
    } else {
        bk_cat(out, size, TR("Not started"));
        if (parts > 1) {
            pc_fmt(t, sizeof t, TR("%d parts"), parts);
            bk_dot(out, size, t);
        }
    }
}

/* The header's grey line of a book with parts on the card and parts to come: what the download does, why it stopped ("Failed: <why>"), or how many parts are there. */
static void bk_dl_head(const bk_t *s, char *out, unsigned size) {
    unsigned part, parts, got, total;
    int wait, code;
    out[0] = 0;
    if (bk_dl_kind(s->sel_hash) == DR_RUN && bd_progress(&part, &parts, &got, &total, &wait))
        bk_dl_text(out, size, wait, part, s->man_parts);
    else if (bk_dl_kind(s->sel_hash) ==
             DR_WAIT) { /* queued behind another book: "Waiting · 12 of 37 parts downloaded" */
        char t[64];
        bk_cat(out, size, TR("Waiting"));
        pc_fmt2(t, sizeof t, TR("%d of %d parts downloaded"), s->man_parts - s->dl_missing, s->man_parts);
        bk_dot(out, size, t);
    } else if (bd_result(s->sel_hash, &code) == BD_R_FAILED)
        bk_failed_text(out, size, code);
    else
        pc_fmt2(out, size, TR("%d of %d parts downloaded"), s->man_parts - s->dl_missing, s->man_parts);
}

/* The Library line of a book whose manifest names more parts than are on the card: the part the job is on (after the ring), or the parts downloaded. */
static void bk_dl_lib_sub(const bk_t *s, int b, char *out, unsigned size) {
    const bk_book_t *k = &s->books[b];
    unsigned total = s->bst[b].total, done = k->parts, part, parts, got, t;
    int wait;
    if (bk_dl_kind(k->hash) == DR_RUN && bd_progress(&part, &parts, &got, &t, &wait) && part < total) {
        pc_fmt2(out, size, TR("Part %d of %d"), part + 1, total);
        return;
    }
    if (done > total) done = total;
    if (bk_dl_kind(k->hash) == DR_WAIT) {
        bk_cat(out, size, TR("Waiting"));
        return;
    }
    pc_fmt2(out, size, TR("%d of %d parts downloaded"), done, total);
}

/* The grey line of book b on the Library level ("" until its progress is read): a LibriVox book with parts still to come says what the download does or how many parts are there. */
void bk_lib_sub(const bk_t *bkm, int b, char *out, unsigned size) {
    const bk_st_t *st = &bkm->bst[b];
    const bk_book_t *k = &bkm->books[b];
    out[0] = 0;
    if (!st->have) return;
    if (st->total > k->parts)
        bk_dl_lib_sub(bkm, b, out, size);
    else
        bk_prog(out, size, st->state, st->permille, st->cur, k->parts);
}

/* The header's grey line of the open book: the reading progress; a LibriVox book with parts to come: its totals, or what the download does. */
void bk_book_sub(const bk_t *s, char *out, unsigned size) {
    const bk_book_t *k = &s->books[s->sel];
    out[0] = 0;
    if (s->mrows &&
        !s->nparts) /* nothing on the card yet: what the manifest says of the book, as the preview's line does */
        bf_line(out, size, s->man_parts, s->man_secs, s->man_bytes);
    else if (s->mrows) /* parts on the card and parts to come: the download's state */
        bk_dl_head(s, out, size);
    else
        bk_prog(out, size, s->state, s->permille, (unsigned)s->cur, k->parts);
}

/* The manifest's row of file i of the card (s->parts), NULL for a book of your own or a file the manifest does not name. */
static const bk_mrow_t *bk_mrow_of(const bk_t *s, int i) {
    int r;
    if (!s->has_man) return (const bk_mrow_t *)0;
    for (r = 0; r < (int)s->man_parts && r < BK_MAX_PARTS; ++r)
        if (s->mp[r].part == i) return &s->mp[r];
    return (const bk_mrow_t *)0;
}

/* The grey line of part i: Played, "12m left" (a place in the ring) or, for a part not played, what it said before it landed: the manifest's time and size ("19m · 9 MB"; the size of the file for a book of your own). */
static void bk_part_sub(const bk_t *bkm, int i, char *out, unsigned size) {
    unsigned pos, len;
    int st = pc_state(bkm->parts[i].hash, &pos, &len);
    const bk_mrow_t *m;
    out[0] = 0;
    if (st == PC_DONE)
        bk_cat(out, size, TR("Played"));
    else if (st == PC_PROGRESS && len > pos)
        pc_left_text(out, size, len - pos);
    else if ((m = bk_mrow_of(bkm, i)) != (const bk_mrow_t *)0 && (m->secs || m->bytes))
        bf_line(out, size, 0, m->secs, m->bytes);
    else
        bk_kb_text(out, size, bkm->parts[i].kb);
}

/* The texts of row i of the Book level: a file on the card (its title and grey line), or a part the manifest names that is not there yet (the manifest's title, and its time and size or the download's progress). */
const char *bk_row_text(const bk_t *s, int i, char *sub, unsigned size) {
    int p = bk_row_part(s, i);
    sub[0] = 0;
    if (p < 0) {
        if (i >= bk_nrows(s)) return "";
        bk_miss_sub(s, i, sub, size);
        return s->mp[i].title;
    }
    bk_part_sub(s, p, sub, size);
    return s->parts[p].title;
}

/* ---------------------------------------------------------------------------
 * Progress
 */
/* Book b's progress from the ring into bst[b] (its parts are read into s->parts: the Library level only; the open book's list is its own). */
void bk_read_status(bk_t *bkm, int b) {
    unsigned pm = 0;
    int cur = 0, n = bk_load_parts(&bkm->books[b], bkm->parts, BK_MAX_PARTS);
    bk_st_t *st = &bkm->bst[b];
    st->state = (unsigned char)bk_progress(bkm->parts, n, &pm, &cur);
    st->permille = (unsigned short)pm;
    st->cur = (unsigned short)(cur < 0 ? 0 : cur);
    st->total = (unsigned short)bk_man_total(bkm, &bkm->books[b]);
    st->rank = 0xffff;
    for (
        cur = 0; cur < n;
        ++cur) { /* the latest touched part's place in the ring: Continue Listening picks the in-progress book with the smallest */
        unsigned h = bkm->parts[cur].hash, ps, pl;
        int rk;
        if (pc_state(h, &ps, &pl) == PC_NEW) continue;
        rk = pc_recent_rank(h);
        if (rk >= 0 && rk < st->rank) st->rank = (unsigned short)rk;
    }
    st->have = 1;
}

/* The book in progress that was played last (-1 for none). */
int bk_best(const bk_t *s) {
    int b, best = -1;
    for (b = 0; b < s->nbooks; ++b)
        if (s->bst[b].have && s->bst[b].state == BK_IN_PROGRESS && s->bst[b].rank != 0xffff &&
            (best < 0 || s->bst[b].rank < s->bst[best].rank))
            best = b;
    return best;
}

/* After a place moved: the book the player is on, read again (the others cannot have changed: only playing writes the ring there). Its index, -1 for none. */
int bk_read_playing(bk_t *s) {
    void *track = cc_playing();
    unsigned h = track ? bk_book_of(*(const char **)((char *)track + REC_PATH)) : 0;
    int b, found = -1;
    for (b = 0; h && b < s->nbooks; ++b)
        if (s->books[b].hash == h) {
            unsigned short was = s->bst[b].rank;
            int k;
            bk_read_status(s, b);
            if (was &&
                s->bst[b].rank == 0) /* (it moved to the front of the ring: the others' places are one further back) */
                for (k = 0; k < s->nbooks; ++k)
                    if (k != b && s->bst[k].rank < 0xfffe) ++s->bst[k].rank;
            found = b;
        }
    return found;
}

/* The open book's progress from its parts. */
void bk_book_progress(bk_t *s) {
    unsigned pm = 0;
    int cur = 0;
    s->state = bk_progress(s->parts, s->nparts, &pm, &cur);
    s->permille = pm;
    s->cur = cur;
}

/* What the header's capsule is: Play (the book has a part), or, for a LibriVox book with no part on the card yet, the download's own button: Pause while it downloads, Retry after a failure, else Resume. */
int bk_hdr_btn(const bk_t *s) {
    int code;
    if (s->nparts) return HB_PLAY;
    if (!s->mrows) return HB_NONE;
    if (bk_dl_kind(s->sel_hash) != DR_IDLE) return HB_PAUSE;
    return bd_result(s->sel_hash, &code) == BD_R_FAILED ? HB_RETRY : HB_RESUME;
}

/* The word of a book's play act by its state: Play (not started), Resume (a place in the book), Play Again (every part played): the capsule's and the long press sheet's first row. */
const char *bk_state_word(int state) {
    return state == BK_FINISHED ? TR("Play Again") : state == BK_IN_PROGRESS ? TR("Resume") : TR("Play");
}

/* The capsule's word: Play (not started), Resume (a place in the book), Play Again (every part played); the download's Pause, Resume or Retry. */
void bk_play_text(const bk_t *s, char *out, unsigned size) {
    int kind = bk_hdr_btn(s);
    out[0] = 0;
    if (kind == HB_PAUSE)
        bk_cat(out, size, TR("Pause"));
    else if (kind == HB_RESUME)
        bk_cat(out, size, TR("Resume"));
    else if (kind == HB_RETRY)
        bk_cat(out, size, TR("Retry"));
    else
        bk_cat(out, size, bk_state_word(s->state));
}

/* ---------------------------------------------------------------------------
 * A book's own art (docs/modules/audiobooks.md "The book's own art")
 */
static unsigned bk_art_key(const bk_book_t *b) { return bk_art_key_of(b->dir); }

void bk_art_flags(bk_t *s, int from, int to) {
    int b;
    for (b = 0; b < s->nbooks; ++b)
        if (s->bst[b].art == from) s->bst[b].art = (unsigned char)to;
}

/* Book b looked at once since the books were read: 1 when its job joined the set, -1 when it has a picture after all. */
int bk_art_want(bk_t *s, int b) {
    char path[BK_FILE * 2 + BK_REL + 40], url[BK_FILE * 2 + 60];
    const bk_book_t *k = &s->books[b];
    unsigned key = bk_art_key(k);
    int n;
    if (s->bst[b].art || !k->parts) return 0;
    s->bst[b].art = 2;
    if (bk_cover_url(s, k, url, sizeof url)) return -1;
    if (!access(cc_path(path, sizeof path, key, ""), F_OK)) return 0; /* the marker: no art in it */
    n = s->level == BL_BOOK
            ? s->nparts
            : bk_load_parts(k, s->parts, BK_MAX_PARTS); /* (the Library borrows s->parts, as bk_read_status) */
    if (n <= 0 || !bk_part_path(k, &s->parts[0], path, sizeof path) || cc_build_add(path, key) != 1) return 0;
    s->bst[b].art = 1;
    return 1;
}

/* A book's cover as a file:// url: its cover file, else its own art from the cache; NULL for none or one the stock decoder would refuse. */
const char *bk_cover_url(const bk_t *s, const bk_book_t *b, char *url, unsigned size) {
    char path[BK_FILE * 2 + 40];
    unsigned n = 0, k;
    if (b->cover[0]) {
        for (k = 0; s->root[k] && n < sizeof path - 1; ++k) path[n++] = s->root[k];
        path[n++] = '/';
        for (k = 0; b->dir[k] && n < sizeof path - 1; ++k) path[n++] = b->dir[k];
        path[n++] = '/';
        for (k = 0; b->cover[k] && n < sizeof path - 1; ++k) path[n++] = b->cover[k];
        path[n] = 0;
        if (pc_cover_ok(path) && n + 8 <= size) {
            memcpy(url, "file://", 7);
            memcpy(url + 7, path, n + 1);
            return url;
        }
    }
    return size >= 80 ? cc_url(url, bk_art_key(b))
                      : (const char *)0; /* (the book's own art, once the worker has made it) */
}

/* ---------------------------------------------------------------------------
 * Loading, speed, downloads, delete
 */
/* The books read again. Their progress (s->bst) is by position in the sorted list, which a new or deleted book shifts, so every book's art is looked at again. */
void bk_scan(bk_t *s) {
    int b;
    s->nbooks = bk_scan_books(s->books, BK_MAX_BOOKS);
    for (b = 0; b < BK_MAX_BOOKS; ++b) s->bst[b].art = 0;
}

/* Book b opened in s: its parts, progress, manifest and the download's mark. -1 when the card does not give them (s is as it was). */
int bk_book_load(bk_t *s, int b) {
    int n = bk_load_parts(&s->books[b], s->parts, BK_MAX_PARTS);
    if (n < 0 || (n == 0 && s->books[b].parts)) return -1;
    s->sel = b, s->sel_hash = s->books[b].hash, s->nparts = n;
    bk_book_progress(s);
    bk_man_read(s);
    bk_dl_mark(s);
    return 0;
}

/* A tap on the download row: a download that runs or waits is paused for good (it does not come back by itself), else it starts; a refusal says why in the page's words. */
void bk_dl_book(const bk_t *s, int b, int run) {
    unsigned h = s->books[b].hash;
    int r = 0, idle = bk_dl_kind(h) == DR_IDLE;
    if (!run && !idle)
        bd_pause(h);
    else if (run && idle)
        r = bd_start(s->books[b].dir);
    if (r) pod_toast(bf_word(r));
}

/* A tap on Playback Speed: the next of 1x 1.25x 1.5x 2x, saved under the book's key at once and applied (a part that plays takes it now, the stock page shows it). */
const char *bk_speed_word(unsigned h) { return bk_speed_name[pc_speed_get(h)]; }

void bk_speed_cycle(unsigned h) {
    int mode = (pc_speed_get(h) + 1) % PC_SPEEDS;
    if (!pc_speed_set(h, mode)) pod_toast(TR("Storage unavailable"));
    pc_speed_apply(h);
}

/* Whether the player is on a file of the book keyed h. */
int bk_book_playing(unsigned h) {
    void *track = cc_playing();
    return track && bk_book_of(*(const char **)((char *)track + REC_PATH)) == h;
}

/* The file `name` of the book folder dir (and, for a part, the same with ".part"): removed, and its place in the ring forgotten. 1 when the file is gone after it. */
static int bk_rm(const char *root, const char *dir, const char *name, int part) {
    char path[BK_FILE * 2 + BK_REL + 40];
    unsigned at = 0, k;
    for (k = 0; root[k] && at < sizeof path - 8; ++k) path[at++] = root[k];
    path[at++] = '/';
    for (k = 0; dir[k] && at < sizeof path - 8; ++k) path[at++] = dir[k];
    path[at++] = '/';
    for (k = 0; name[k] && at < sizeof path - 8; ++k) path[at++] = name[k];
    path[at] = 0;
    pc_mark(pc_hash(path), 0);
    unlink(path);
    if (part) {
        bk_cat(path, sizeof path, ".part");
        unlink(path);
        path[at] = 0;
    }
    return access(path, F_OK) != 0;
}

/* The files the manifest of the book folder del_dir names (and their .part files), a cover the download wrote, the manifest, then the folder if nothing else is in it (rmdir: never a recursive delete, never a file
 * the manifest does not name). A part that cannot be removed leaves the manifest (the book stays whole enough to be deleted or fetched again) and a toast. */
unsigned bk_delete_run(bk_t *s) {
    bd_book_t *b;
    char dirpath[BK_FILE * 2 + 40];
    int i, ok = 1;
    unsigned at = 0, k, h = s->del_hash;
    const char *dir = s->del_dir;
    s->del_hash = 0;
    b = bd_open(dir);
    if (!b) {
        pod_toast(TR("Storage unavailable"));
        return 0;
    }
    for (i = 0; i < b->n; ++i) ok &= bk_rm(s->root, dir, b->parts[i].file, 1);
    bd_free(b);
    if (ok) {
        bk_rm(s->root, dir, "cover.jpg", 0); /* (the cover the download copied from the preview) */
        bk_rm(s->root, dir, "cover.png", 0);
        ok = bk_rm(s->root, dir, BD_MANIFEST, 0);
    }
    if (ok) {
        for (k = 0; s->root[k] && at < sizeof dirpath - 2; ++k) dirpath[at++] = s->root[k];
        dirpath[at++] = '/';
        for (k = 0; dir[k] && at < sizeof dirpath - 1; ++k) dirpath[at++] = dir[k];
        dirpath[at] = 0;
        rmdir(dirpath); /* (fails, and stays, when the folder holds anything else) */
    }
    pc_flush();
    if (!ok) pod_toast(TR("Storage unavailable"));
    return h;
}

int bk_book_by_hash(const bk_t *s, unsigned h) {
    int b;
    for (b = 0; h && b < s->nbooks; ++b)
        if (s->books[b].hash == h) return b;
    return -1;
}

/* Delete Book: refused with a toast while the player is on one of its files; else after a confirm, a running download is stopped first and the files go when its thread has let go of them. */
int bk_delete_ask(bk_t *s, int b) {
    unsigned h;
    if (b < 0 || b >= s->nbooks || s->del_hash) return 0;
    h = s->books[b].hash;
    if (bk_book_playing(h)) {
        pod_toast(TR("This book is playing"));
        return 0;
    }
    if (!pod_confirm(TR("Delete this book and its files?"))) return 0;
    b = bk_book_by_hash(s, h); /* the return from the dialog reads the library again: the book is found by its key */
    if (b < 0 || s->del_hash || bk_book_playing(h)) return 0;
    s->del_hash = h;
    s->del_dir[0] = 0;
    bk_cat(s->del_dir, sizeof s->del_dir, s->books[b].dir);
    if (bk_dl_kind(s->del_hash) == DR_RUN) {
        bd_pause(
            s->del_hash); /* (the queue goes on with the next book: the tick deletes when this one no longer runs) */
        return 0;
    }
    bd_pause(s->del_hash); /* a book waiting leaves the queue; nothing holds its files */
    return 1;
}

/* ---------------------------------------------------------------------------
 * Playing
 */
/* An stSongInfo of our own for part p of the open book (strings duplicated; the deque copies them again and the caller frees these). */
static void bk_record(const bk_t *bkm, unsigned *rec, const bk_part_t *p, const char *path) {
    const char *name = path, *s;
    const bk_book_t *b = &bkm->books[bkm->sel];
    for (s = path; *s; ++s)
        if (*s == '/') name = s + 1;
    memset(rec, 0, REC_SIZE);
    *(char **)((char *)rec + REC_NAME) = strdup(name);
    *(char **)((char *)rec + REC_PATH) = strdup(path);
    *(char **)((char *)rec + REC_TITLE) = strdup(p->title);
    *(char **)((char *)rec + REC_ALBUM) = strdup(b->title);
    *(char **)((char *)rec + REC_ARTIST) = strdup(b->title);
    *(int *)((char *)rec + REC_TYPE) = 8;
    *(int *)((char *)rec + REC_CLASS) = CLASS_ALL_SONGS;
}

static void bk_record_free(unsigned *rec) {
    static const int field[] = {REC_NAME, REC_PATH, REC_TITLE, REC_ALBUM, REC_ARTIST};
    unsigned i;
    for (i = 0; i < sizeof field / sizeof *field; ++i) free(*(char **)((char *)rec + field[i]));
}

/* Parts `from` to the end as the queue, Now Playing. again: the book's marks and places are forgotten first (Play Again). Nothing starts, and a toast says why, when the first part is not on the card or
 * any part is an MP4 the guard refuses. */
void *bk_play_queue(const bk_t *bkm, int from, int again) {
    void *queue;
    int i, ok = 0;
    char path[BK_FILE * 2 + BK_REL + 8];
    const bk_book_t *b = &bkm->books[bkm->sel];
    if (from < 0 || from >= bkm->nparts || !bk_part_path(b, &bkm->parts[from], path, sizeof path) ||
        access(path, F_OK)) {
        pod_toast(TR("Storage unavailable"));
        return (void *)0;
    }
    for (i = from; i < bkm->nparts; ++i) {
        if (!bk_part_path(b, &bkm->parts[i], path, sizeof path)) continue;
        if (!bk_mp4_fits(path)) {
            pod_toast(TR("Too long. Split it into parts."));
            return (void *)0;
        }
    }
    queue = _create_deque("stSongInfo");
    if (!queue) return (void *)0;
    deque_init(queue);
    for (i = from; i < bkm->nparts; ++i) {
        unsigned rec[REC_SIZE / 4];
        if (!bk_part_path(b, &bkm->parts[i], path, sizeof path))
            continue; /* (the model refused such names: the belt) */
        bk_record(bkm, rec, &bkm->parts[i], path);
        _deque_push_back(queue, rec);
        bk_record_free(rec);
        ++ok;
    }
    if (!ok) {
        deque_destroy(queue);
        pod_toast(TR("Storage unavailable"));
        return (void *)0;
    }
    if (again) {
        for (i = 0; i < bkm->nparts; ++i) pc_mark(bkm->parts[i].hash, 0);
    } else
        pc_restart(bkm->parts[from].hash);
    pc_speed_apply(b->hash);
    pod_set_in_order();
    *(int *)G_CLASS_TYPE = CLASS_ALL_SONGS;
    return queue;
}

void bk_play(const bk_t *bkm, int from, int again) {
    void *queue = bk_play_queue(bkm, from, again);
    struct {
        void *dq;
        int idx, cls, mode;
    } context;
    if (!queue) return;
    context.dq = queue, context.idx = 0, context.cls = CLASS_ALL_SONGS, context.mode = PLAY_MODE;
    navigator_to_with_context("playing_page", &context); /* start_player copies the queue */
    deque_destroy(queue);
}

/* Play / Resume / Play Again of the book whose parts are read (bk_play_text's word). */
void bk_resume(const bk_t *s) { bk_play(s, s->state == BK_IN_PROGRESS ? s->cur : 0, s->state == BK_FINISHED); }

/* The parts of book b read into s->parts (the Library level borrows it) and its progress; 0 when it has no part on the card. The caller sets nparts to 0 after. */
int bk_borrow(bk_t *s, int b) {
    int n = bk_load_parts(&s->books[b], s->parts, BK_MAX_PARTS);
    if (n <= 0) return 0;
    s->sel = b, s->nparts = n;
    bk_book_progress(s);
    return 1;
}

/* ---------------------------------------------------------------------------
 * Sheet rows and marks
 */
/* Every part of the borrowed book marked played or unplayed. */
void bk_mark_book(const bk_t *s, int done) {
    int i;
    for (i = 0; i < s->nparts; ++i) pc_mark_hold(s->parts[i].hash, done);
    pc_flush();
}

/* Book b's sheet: Play / Resume / Play Again (Play from Beginning with a place in the book) | Mark as Finished, or Mark as Unplayed when it is finished | Pause Download or Resume Download | Delete Book, under the
 * conditions of the "..." sheet: a book with parts to come, a book with a manifest. The rows (BH_*) into rows; how many. */
int bk_book_rows(const bk_t *s, int b, int *rows) {
    const bk_book_t *k = &s->books[b];
    const bk_st_t *st = &s->bst[b];
    int n = 0;
    if (!st->have) return 0;
    if (k->parts) {
        rows[n++] = BH_PLAY;
        if (st->state == BK_IN_PROGRESS) rows[n++] = BH_BEGIN;
        rows[n++] = st->state == BK_FINISHED ? BH_UNPLAYED : BH_FINISH;
    }
    if (st->total > k->parts) rows[n++] = bk_dl_kind(k->hash) != DR_IDLE ? BH_PAUSE : BH_RESUME;
    if (st->total) rows[n++] = BH_DELETE;
    return n;
}

/* Row r of the Book level: a part on the card, Play | Mark as Played or Mark as Unplayed; a part not on the card, Download as a tap would (left out, and no sheet, while the book downloads or waits). *part: its
 * ring key, 0 for one not on the card. */
int bk_part_rows(const bk_t *s, int r, int *rows, unsigned *part) {
    int n = 0, p = bk_row_part(s, r);
    if (r < 0 || r >= bk_nrows(s)) return 0;
    if (p >= 0) {
        unsigned pos, len;
        rows[n++] = BH_PLAY;
        rows[n++] = pc_state(s->parts[p].hash, &pos, &len) == PC_DONE ? BH_UNPLAYED : BH_PLAYED;
        *part = s->parts[p].hash;
    } else {
        if (bk_dl_kind(s->sel_hash) != DR_IDLE) return 0;
        rows[n++] = BH_DOWNLOAD;
        *part = 0;
    }
    return n;
}

/* The Book level's "...": Playback Speed, then a LibriVox book's Pause or Resume Download and Delete Book. */
int bk_nav_rows(const bk_t *s, int *rows) {
    int n = 0;
    rows[n++] = BH_SPEED;
    if (s->mrows) rows[n++] = bk_dl_kind(s->sel_hash) != DR_IDLE ? BH_PAUSE : BH_RESUME;
    if (s->has_man) rows[n++] = BH_DELETE;
    return n;
}

/* ---------------------------------------------------------------------------
 * Entry points (all delegate to LVGL, patch/lvbooks.c)
 */
int books_open(void) {
    if (access(KILL_SD, F_OK) == 0 || lvbooks_up()) return -1;
    return lvbooks_open(0);
}

int books_librivox(void) {
    if (access(KILL_SD, F_OK) == 0) return -1;
    return lvbooks_open(0);
}

int books_goto(const char *path) {
    if (access(KILL_SD, F_OK) == 0) return -1;
    return lvbooks_open(path ? bk_book_of(path) : 0);
}
