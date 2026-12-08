/* M1+ Music Listening Stats' reader (docs/modules/listens.md "Reader"): a calendar week's or month's totals, time per day and rankings from the listening history.
 *
 * Copyright (c) 2026 Xin. MIT licence (see LICENSE).
 *
 * Reads the month files patch/listens.c writes (LS_DIR "/2026-11"), never writes them. Each listen counts on the local day of its start, from its own line's start and
 * zone offset. Songs, artists and albums are counted in fixed tables keyed by two 32-bit hashes (the keys below); a line's byte offset names an entry, and only the
 * LSS_TOP of each ranking are read again for their names. tools/listens_model.py `stats` is the model; test/pod/listens.py compares the two.
 */
#include "offsets.inc"
#include "stock.h"
#include "covercache.h"
#include "home.h"
#include "common.h"
#include "fnv.h"
#include "listens.h"
#include "lsstats.h"

_Static_assert(!(LSS_SONGS & (LSS_SONGS - 1)) && !(LSS_ARTISTS & (LSS_ARTISTS - 1)) && !(LSS_ALBUMS & (LSS_ALBUMS - 1)),
               "table caps are powers of two");

struct ls_ent {
    unsigned h1, h2, secs, plays,
        off; /* the key's hashes; seconds heard, listens; the byte offset of the line that added it */
    int fi; /* that line's file, an index into ls_load.months */
};

struct ls_tab {
    struct ls_ent *e;
    unsigned short *slot; /* open addressing, twice the cap: an entry's index + 1, 0 free */
    unsigned n, cap;
};

struct ls_recent {
    unsigned start;
    int where; /* 1 the period, 2 the period before, 0 neither */
    int day; /* the day's index in the period */
    int idx[3]; /* the entry in each table + 1, 0 none (unknown, or the table full) */
};

struct ls_work {
    struct ls_ent songs[LSS_SONGS], artists[LSS_ARTISTS], albums[LSS_ALBUMS];
    unsigned short ss[LSS_SONGS * 2], as[LSS_ARTISTS * 2], bs[LSS_ALBUMS * 2];
    struct ls_tab tab[3];
    struct ls_recent rec[LSS_RECENT];
    unsigned nrec;
    long first, end, pfirst; /* the period [first, end), the one before from pfirst */
    int months[3], nmonths;
    struct ls_stats *out;
    char buf[LSS_CHUNK + LS_LINE + 1];
};

/* y, m, d of a day number (H. Hinnant's civil_from_days). */
static void ls_civil(long z, int *y, int *m, int *d) {
    long era, yr;
    unsigned doe, yoe, doy, mp;
    z += 719468;
    era = z / 146097;
    doe = (unsigned)(z - era * 146097);
    yoe = (doe - doe / 1460 + doe / 36524 - doe / 146096) / 365;
    yr = (long)yoe + era * 400;
    doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    mp = (5 * doy + 2) / 153;
    *d = (int)(doy - (153 * mp + 2) / 5 + 1);
    *m = (int)(mp < 10 ? mp + 3 : mp - 9);
    *y = (int)(yr + (*m <= 2));
}

static int ls_month_of(long day) {
    int y, m, d;
    ls_civil(day, &y, &m, &d);
    return y * 100 + m;
}

/* Days since the week's first day (1970-01-01 was a Thursday, 4 with Sunday 0). */
static int ls_weekday(long day) { return (int)(((day + 4 - LSS_WEEK_FIRST) % 7 + 7) % 7); }

long ls_stats_period(int kind, long day, int *days) {
    int y, m, d;
    long first;
    if (kind == LSS_WEEK || kind == LSS_LAST7) {
        *days = 7;
        return kind == LSS_WEEK ? day - ls_weekday(day) : day - 6;
    }
    ls_civil(day, &y, &m, &d);
    first = day - (d - 1);
    *days = (int)(ls_days(m == 12 ? y + 1 : y, m == 12 ? 1 : m + 1, 1) - first);
    return first;
}

long ls_stats_step(int kind, long day, int dir) {
    int n;
    long first = ls_stats_period(kind, day, &n);
    return dir < 0 ? ls_stats_period(kind, first - 1, &n) : first + n;
}

long ls_stats_today(void) {
    long t = time((long *)0);
    const int *tm = localtime(&t);
    return tm ? ls_days(tm[5] + 1900, tm[4] + 1, tm[3]) : t / 86400;
}

static void ls_hash(unsigned *h, const char *s, unsigned n) {
    unsigned i;
    for (i = 0; i < n; ++i) {
        unsigned char c = (unsigned char)s[i];
        h[0] = (h[0] ^ c) * FNV_PRIME; /* FNV-1a (patch/fnv.h hashes whole strings; these are fields) */
        h[1] = (h[1] * 33u) ^ c; /* djb2 (xor): a second, unrelated hash */
    }
}

/* One key: a tag byte, then the parts with a separator (0x1f: no field holds a control byte) between them. */
static void ls_key(unsigned *h, char tag, const char *a, unsigned na, const char *b, unsigned nb) {
    char sep = 0x1f;
    h[0] = 2166136261u, h[1] = 5381u;
    ls_hash(h, &tag, 1);
    ls_hash(h, a, na);
    if (b) ls_hash(h, &sep, 1), ls_hash(h, b, nb);
}

/* The entry of a key + 1, added when new; 0 when the table is full (*capped set). */
static int ls_find(struct ls_tab *t, const unsigned *h, unsigned off, int fi, int *capped) {
    unsigned mask = t->cap * 2 - 1, i = h[0] & mask;
    struct ls_ent *e;
    for (; t->slot[i]; i = (i + 1) & mask) {
        e = &t->e[t->slot[i] - 1];
        if (e->h1 == h[0] && e->h2 == h[1]) return t->slot[i];
    }
    if (t->n >= t->cap) {
        *capped = 1;
        return 0;
    }
    e = &t->e[t->n++];
    e->h1 = h[0], e->h2 = h[1], e->off = off, e->fi = fi;
    t->slot[i] = (unsigned short)t->n;
    return (int)t->n;
}

/* n bytes of s are those of t. */
static int ls_same(const char *s, const char *t, unsigned n) {
    while (n && *s == *t) --n, ++s, ++t;
    return !n;
}

/* An artist or album tag that names nothing: empty or "Unknown" (kept in the history, never ranked or counted as one). */
static int ls_known(const char *s, unsigned n) { return n && !(n == 7 && ls_same(s, "Unknown", 7)); }

/* A whole number field: an optional sign and one digit or more, the field all of it (as Python's int on what the writer writes). 0 when it is one. */
static int ls_num(const char *s, const char *e, unsigned *v) {
    int neg = 0;
    unsigned x = 0;
    if (s < e && (*s == '-' || *s == '+')) neg = *s++ == '-';
    if (s >= e) return -1;
    for (; s < e; ++s) {
        if (*s < '0' || *s > '9') return -1;
        x = x * 10 + (unsigned)(*s - '0');
    }
    *v = neg ? 0u - x : x;
    return 0;
}

static void ls_add(struct ls_work *w, const struct ls_recent *r, unsigned secs, int listen) {
    struct ls_stats *o = w->out;
    int k;
    if (r->where == 2) {
        o->prev_secs += secs, o->prev_plays += (unsigned)listen;
        return;
    }
    if (r->where != 1) return;
    o->secs += secs, o->plays += (unsigned)listen, o->day_secs[r->day] += secs;
    for (k = 0; k < 3; ++k)
        if (r->idx[k]) w->tab[k].e[r->idx[k] - 1].secs += secs, w->tab[k].e[r->idx[k] - 1].plays += (unsigned)listen;
}

/* Splits a line at its tabs into f (max + 1 pointers): the starts of the first max fields, and after the last of them the next field's start or one past the
 * line's end (so field i is f[i] to f[i + 1] - 1). The number of fields. */
static int ls_split(char *s, unsigned n, const char **f, int max) {
    int k = 0;
    unsigned i;
    f[k++] = s;
    for (i = 0; i < n; ++i)
        if (s[i] == '\t') {
            if (k <= max) f[k] = s + i + 1;
            ++k;
        }
    if (k <= max) f[k] = s + n + 1;
    return k;
}

#define LSS_FLEN(f, i) ((unsigned)((f)[(i) + 1] - (f)[i] - 1))

/* One whole line of file fi (n bytes, no newline) at byte off. */
static void ls_line(struct ls_work *w, char *s, unsigned n, unsigned off, int fi) {
    const char *f[11];
    unsigned v[6], i, start, more, cue = 0;
    int nf, k, capped = 0;
    long day;
    struct ls_recent r, *p;
    for (i = 0; i < n; ++i)
        if ((unsigned char)s[i] < 0x20 && s[i] != '\t') return; /* closed after a cut write */
    nf = ls_split(s, n, f, 10);
    if (n && s[0] == '+') {
        if (nf != 2 || ls_num(f[0] + 1, f[1] - 1, &start) || ls_num(f[1], s + n, &more)) return;
        for (i = 0; i < w->nrec && i < LSS_RECENT; ++i) { /* the latest listen of that start */
            p = &w->rec[(w->nrec - 1 - i) % LSS_RECENT];
            if (p->start != start) continue;
            if ((int)more > 0) ls_add(w, p, more, 0);
            return;
        }
        return;
    }
    if (nf < 8) return;
    for (k = 0; k < 4; ++k)
        if (ls_num(f[k], f[k + 1] - 1, &v[k])) return;
    for (k = 8; k < 10 && k < nf; ++k)
        if (ls_num(f[k], f[k + 1] - 1, &v[k - 4])) return;
    if (nf > 9) cue = v[5];
    r.start = v[0];
    day = (long)((v[0] + (unsigned)((int)v[1] * 60)) / 86400u);
    r.where = day >= w->first && day < w->end ? 1 : day >= w->pfirst && day < w->first ? 2 : 0;
    r.day = (int)(day - w->first);
    r.idx[0] = r.idx[1] = r.idx[2] = 0;
    if (!r.where) w->out->flags |= day < w->pfirst ? LSS_EARLIER : LSS_LATER;
    if (r.where == 2) w->out->flags |= LSS_EARLIER;
    if (r.where == 1) {
        unsigned h[2], np = LSS_FLEN(f, 7), na = LSS_FLEN(f, 4), nb = LSS_FLEN(f, 5), dir = np;
        if (np)
            ls_key(h, 'p', f[7], np, (const char *)&cue, sizeof cue);
        else
            ls_key(h, 't', f[4], na, f[6], LSS_FLEN(f, 6));
        r.idx[LSS_SONG] = ls_find(&w->tab[LSS_SONG], h, off, fi, &capped);
        if (ls_known(f[4], na)) {
            ls_key(h, 'a', f[4], na, 0, 0);
            r.idx[LSS_ARTIST] = ls_find(&w->tab[LSS_ARTIST], h, off, fi, &capped);
        }
        if (ls_known(f[5], nb)) {
            while (dir && f[7][dir - 1] != '/')
                --dir; /* the album's folder: a compilation stays one album, two albums of one name in two folders stay two */
            if (np)
                ls_key(h, 'd', f[5], nb, f[7], dir ? dir - 1 : 0);
            else
                ls_key(h, 'b', f[5], nb, f[4], na);
            r.idx[LSS_ALBUM] = ls_find(&w->tab[LSS_ALBUM], h, off, fi, &capped);
        }
        if (capped) w->out->flags |= LSS_CAPPED;
    }
    ls_add(w, &r, v[2], 1);
    w->rec[w->nrec++ % LSS_RECENT] = r;
}

static int ls_open(int month) {
    char path[sizeof LS_DIR + 12];
    snprintf(path, sizeof path, LS_DIR "/%04d-%02d", month / 100, month % 100);
    return open(path, 0, 0);
}

/* Every whole line of file fi after its magic line, LSS_FILE_MAX bytes at most. */
static void ls_file(struct ls_work *w, int fi) {
    char *b = w->buf;
    unsigned have = 0, base = 0, total = 0, at, i;
    int fd = ls_open(w->months[fi]), r, head = 1, skip = 0;
    if (fd < 0) return;
    w->nrec = 0;
    while (total < LSS_FILE_MAX && (r = read(fd, b + have, LSS_CHUNK)) > 0) {
        have += (unsigned)r, total += (unsigned)r;
        for (at = 0, i = 0; i < have; ++i) {
            if (b[i] != '\n') continue;
            b[i] = 0;
            if (skip)
                skip = 0;
            else if (head) {
                unsigned k;
                head = 0;
                for (k = at; k < i && ((unsigned char)b[k] >= 0x20 || b[k] == '\t'); ++k);
                if (k == i && !(i - at == 4 && ls_same(b + at, LS_MAGIC, 4)))
                    goto done; /* not a history file (a cut magic line is closed with the mark: read on) */
            } else if (i - at < LS_LINE) /* (a longer line, never written, is skipped however it falls in the reads) */
                ls_line(w, b + at, i - at, base + at, fi);
            at = i + 1;
        }
        base += at, have -= at;
        memmove(b, b + at, have);
        if (have >= LS_LINE) { /* a line longer than the writer ever writes: skipped */
            if (head) goto done;
            base += have, have = 0, skip = 1;
        }
    }
done:
    close(fd);
}

/* Copies n bytes of s into d (LSS_NAME), cut on a UTF-8 boundary. */
static void ls_copy(char *d, const char *s, unsigned n) {
    if (n > LSS_NAME - 1) {
        n = LSS_NAME - 1;
        while (n && m1_utf8_cont(s, n)) --n;
    }
    memcpy(d, s, n);
    d[n] = 0;
}

/* The fields of the line at off in fd into buf (LS_LINE + 1 bytes); their number, 0 when it cannot be read. */
static int ls_reread(char *buf, int fd, unsigned off, const char **f) {
    int r, i;
    if (fd < 0 || lseek(fd, (long)off, 0) != (long)off || (r = read(fd, buf, LS_LINE)) <= 0) return 0;
    for (i = 0; i < r && buf[i] != '\n'; ++i);
    if (i >= r) return 0;
    buf[i] = 0;
    return ls_split(buf, (unsigned)i, f, 10);
}

/* The LSS_TOP of each table, the songs by listens then seconds, the artists and albums by seconds then listens, a tie by the first added; their names read again from their lines. */
static void ls_rank(struct ls_work *w) {
    int fds[3] = {-1, -1, -1}, k, j, m;
    unsigned i;
    for (k = 0; k < 3; ++k) {
        const struct ls_tab *t = &w->tab[k];
        int top[LSS_TOP], n = 0;
        for (i = 0; i < t->n; ++i) {
            const struct ls_ent *e = &t->e[i];
            for (j = n; j > 0; --j) { /* (stable: an equal entry stays after the earlier one) */
                const struct ls_ent *q = &t->e[top[j - 1]];
                unsigned qa = k == LSS_SONG ? q->plays : q->secs, qb = k == LSS_SONG ? q->secs : q->plays;
                unsigned ea = k == LSS_SONG ? e->plays : e->secs, eb = k == LSS_SONG ? e->secs : e->plays;
                if (qa > ea || (qa == ea && qb >= eb)) break;
            }
            if (j >= LSS_TOP) continue;
            for (m = n < LSS_TOP ? n : LSS_TOP - 1; m > j; --m) top[m] = top[m - 1];
            top[j] = (int)i;
            if (n < LSS_TOP) ++n;
        }
        w->out->n[k] = n;
        for (j = 0; j < n; ++j) {
            const struct ls_ent *e = &t->e[top[j]];
            struct ls_rank *o = &w->out->top[k][j];
            const char *f[11];
            o->secs = e->secs, o->plays = e->plays, o->month = w->months[e->fi], o->off = e->off;
            if (fds[e->fi] < 0) fds[e->fi] = ls_open(o->month);
            if (ls_reread(w->buf, fds[e->fi], e->off, f) < 8) continue;
            ls_copy(o->name,
                    f[k == LSS_SONG     ? 6
                      : k == LSS_ARTIST ? 4
                                        : 5],
                    LSS_FLEN(f, k == LSS_SONG     ? 6
                                : k == LSS_ARTIST ? 4
                                                  : 5));
            if (k != LSS_ARTIST) ls_copy(o->sub, f[4], LSS_FLEN(f, 4));
        }
    }
    for (k = 0; k < 3; ++k)
        if (fds[k] >= 0) close(fds[k]);
}

/* An earlier or later month file than the ones read. */
static void ls_scan_dir(struct ls_work *w) {
    void *d;
    char *ent;
    int seen = 0, lo = w->months[0], hi = w->months[w->nmonths - 1];
    if ((w->out->flags & (LSS_EARLIER | LSS_LATER)) == (LSS_EARLIER | LSS_LATER) || !(d = opendir(LS_DIR))) return;
    while (seen++ < LSS_DIR_MAX && (ent = readdir(d)) != (char *)0) {
        const char *s = ent + 11; /* struct dirent: d_name at 11 */
        int k, mo = 0;
        for (k = 0; k < 7; ++k)
            if (k == 4 ? s[k] != '-' : (s[k] < '0' || s[k] > '9')) break;
        if (k < 7 || s[7]) continue;
        for (k = 0; k < 7; ++k)
            if (k != 4) mo = mo * 10 + s[k] - '0';
        if (mo < lo) w->out->flags |= LSS_EARLIER;
        if (mo > hi) w->out->flags |= LSS_LATER;
    }
    closedir(d);
}

int ls_stats_load(int kind, long day, struct ls_stats *out) {
    struct ls_work *w;
    int n, k, mo, last;
    memset(out, 0, sizeof *out);
    out->kind = kind;
    out->first = ls_stats_period(kind, day, &out->days);
    if (!m1_card_mounted() || home_off() || !(w = calloc(1, sizeof *w))) return -1;
    w->out = out;
    w->first = out->first, w->end = out->first + out->days;
    w->pfirst = ls_stats_period(kind, out->first - 1, &n);
    w->tab[LSS_SONG] = (struct ls_tab){w->songs, w->ss, 0, LSS_SONGS};
    w->tab[LSS_ARTIST] = (struct ls_tab){w->artists, w->as, 0, LSS_ARTISTS};
    w->tab[LSS_ALBUM] = (struct ls_tab){w->albums, w->bs, 0, LSS_ALBUMS};
    last = ls_month_of(w->end - 1);
    for (mo = ls_month_of(w->pfirst); mo <= last && w->nmonths < 3; mo = mo % 100 == 12 ? mo + 89 : mo + 1)
        w->months[w->nmonths++] =
            mo; /* (a week and the one before touch two months at most, a month and the one before two) */
    for (k = 0; k < w->nmonths; ++k) ls_file(w, k);
    ls_scan_dir(w);
    out->songs = w->tab[LSS_SONG].n, out->artists = w->tab[LSS_ARTIST].n, out->albums = w->tab[LSS_ALBUM].n;
    ls_rank(w);
    free(w);
    return 0;
}

int ls_stats_path(const struct ls_rank *r, char *path, unsigned n, int *cue) {
    const char *f[11];
    char line[LS_LINE + 1];
    unsigned c = 0, len;
    int fd, nf;
    if (!n || !m1_card_mounted() || home_off()) return -1;
    path[0] = 0, *cue = 0;
    if ((fd = ls_open(r->month)) < 0) return -1;
    nf = ls_reread(line, fd, r->off, f);
    close(fd);
    if (nf < 8 || !(len = LSS_FLEN(f, 7)) || len >= n) return -1;
    if (nf > 9 && ls_num(f[9], f[10] - 1, &c)) return -1;
    memcpy(path, f[7], len);
    path[len] = 0, *cue = (int)c;
    return 0;
}
