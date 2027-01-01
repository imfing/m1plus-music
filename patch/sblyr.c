/* Lyrics and biography parsing (patch/sblyr.h). The LRC written here is read by stock's .lrc reader and patch/lyrics.c (docs/modules/lyrics.md "Word timing"): stock takes
 * the text after a line's last ']', so brackets in the text become parentheses.
 */
#include "offsets.inc"
#include "stock.h"
#include "common.h"
#include "utf8.h"
#include "sbnet.h"
#include "sblyr.h"

#define SL_LINE 1024 /* bytes of one lyric line's text */
#define SL_BIO_RAW 16384 /* bytes of the biography as sent, markup included */

typedef struct {
    const char *p, *end;
} sl_it_t;

typedef struct {
    char *v;
    unsigned used, cap;
    int full;
} sl_out_t;

/* The "subsonic-response" of a complete ok body, else NULL. */
static const char *sl_open(const char *json, unsigned n, const char **end) {
    if (!json || !n || !sbn_response_ok(json, n)) return 0;
    *end = json + n;
    return sbn_object(sbn_ws(json, *end), *end, "subsonic-response");
}

static int sl_array(const char *obj, const char *end, const char *key, sl_it_t *it) {
    const char *arr;
    it->p = it->end = end;
    if (sbn_array_member(obj, end, key, &arr) <= 0) return 0;
    it->p = arr;
    return 1;
}

static int sl_next(sl_it_t *it, const char **o, const char **oe) {
    for (;;) {
        const char *p = sbn_ws(it->p, it->end), *e;
        if (p < it->end && *p == ',') p = sbn_ws(p + 1, it->end);
        if (p >= it->end || *p == ']' || !(e = sbn_skip(p, it->end))) return 0;
        it->p = e;
        if (*p != '{') continue;
        *o = p, *oe = e;
        return 1;
    }
}

static void sl_text(char *dst, unsigned cap, const char *obj, const char *end, const char *key) {
    dst[0] = 0;
    if (sbn_member_truncate(obj, end, key, dst, cap) <= 0) dst[0] = 0;
}

/* An integer member, a minus sign too (sbn_member reads none): 1 and *v, 0 when absent or not a number. */
static int sl_int(const char *obj, const char *end, const char *key, int *v) {
    const char *p = sbn_ws(obj, end);
    if (p >= end || *p != '{') return 0;
    ++p;
    while ((p = sbn_ws(p, end)) < end && *p != '}') {
        char name[48];
        const char *q = sbn_string(p, end, name, sizeof name);
        if (!q) return 0;
        p = sbn_ws(q, end);
        if (p >= end || *p++ != ':') return 0;
        p = sbn_ws(p, end);
        if (sbn_eq(name, sbn_len(name), key)) {
            int neg = p < end && *p == '-', n = 0;
            p += neg;
            if (p >= end || *p < '0' || *p > '9') return 0;
            for (; p < end && *p >= '0' && *p <= '9'; ++p)
                if (n < 100000000) n = n * 10 + (*p - '0');
            *v = neg ? -n : n;
            return 1;
        }
        if (!(p = sbn_skip(p, end))) return 0;
        p = sbn_ws(p, end);
        if (p < end && *p == ',') ++p;
    }
    return 0;
}

static void sl_put(sl_out_t *o, const char *s, unsigned n) {
    if (o->full || o->used + n >= o->cap) {
        o->full = 1;
        return;
    }
    memcpy(o->v + o->used, s, n);
    o->used += n;
}

static void sl_str(sl_out_t *o, const char *s) { sl_put(o, s, sbn_len(s)); }

static void sl_words(sl_out_t *o, const char *s, unsigned n) {
    unsigned i;
    for (i = 0; i < n; ++i) {
        char c = s[i] == '[' ? '(' : s[i] == ']' ? ')' : s[i] == '\n' || s[i] == '\r' ? ' ' : s[i];
        sl_put(o, &c, 1);
    }
}

/* "[mm:ss.xx]" or "<mm:ss.xx>" */
static void sl_time(sl_out_t *o, char open, int ms, int offset) {
    char s[24];
    unsigned t = ms - offset > 0 ? (unsigned)(ms - offset) : 0;
    snprintf(s, sizeof s, open == '[' ? "[%02d:%02d.%02d]" : "<%02d:%02d.%02d>", (int)(t / 60000u),
             (int)(t / 1000u % 60u), (int)(t / 10u % 100u));
    sl_str(o, s);
}

/* A line's words with their times, from its cueLine; 0 (nothing written) when it has no usable cue. A cue's byte offsets point into the cueLine's value, which also holds what
 * no cue covers (the blanks); without usable offsets the cues' own values are joined as they are. */
static int sl_cues(sl_out_t *o, const char *line, const char *line_end, int offset) {
    char value[SL_LINE], word[256];
    sl_it_t it, look;
    const char *c, *ce, *nc, *nce;
    int t, stop = 0, have_stop = 0, bytes, from, next, len;
    unsigned mark = o->used;
    sl_text(value, sizeof value, line, line_end, "value");
    len = (int)sbn_len(value);
    if (!sl_array(line, line_end, "cue", &it)) return 0;
    look = it;
    bytes = 1; /* every cue starts inside the value, in order */
    for (from = 0; sl_next(&look, &c, &ce); from = next)
        if (!sl_int(c, ce, "byteStart", &next) || next < from || next >= len) {
            bytes = 0;
            break;
        }
    from = 0;
    if (!sl_next(&it, &c, &ce)) return 0;
    for (;;) {
        int more = sl_next(&it, &nc, &nce), nt = 0;
        if (!sl_int(c, ce, "start", &t)) {
            o->used = mark;
            return 0;
        }
        have_stop = sl_int(c, ce, "end", &stop);
        if (more) (void)sl_int(nc, nce, "start", &nt);
        sl_time(o, '<', t, offset);
        if (bytes) {
            const char *piece;
            unsigned n, words;
            next = len;
            if (more) (void)sl_int(nc, nce, "byteStart", &next);
            piece = value + from, n = (unsigned)(next - from);
            for (words = n; words && piece[words - 1] == ' ';) --words;
            sl_words(o, piece, words);
            if (more && have_stop && words < n && nt > stop) sl_time(o, '<', stop, offset); /* a pause */
            sl_words(o, piece + words, n - words);
            from = next;
        } else {
            sl_text(word, sizeof word, c, ce, "value");
            sl_words(o, word, sbn_len(word));
        }
        if (!more) break;
        c = nc, ce = nce;
    }
    if (have_stop) sl_time(o, '<', stop, offset);
    return 1;
}

static int sl_end(sl_out_t *o) {
    unsigned n = o->used;
    unsigned i = 0;
    while (i < n && (o->v[i] == ' ' || o->v[i] == '\n' || o->v[i] == '\r')) ++i;
    if (i == n) n = 0;
    o->v[n] = 0;
    return (int)n;
}

int sblyr_song(const char *json, unsigned n, char *out, unsigned cap) {
    const char *end, *resp, *list, *s, *se, *best = 0, *best_end = 0, *line, *le, *cl = 0, *cle = 0;
    sl_it_t all, lines, cues;
    sl_out_t o = {out, 0, cap, 0};
    char text[SL_LINE], kind[16];
    int synced = 0, offset = 0, index, at = -1, have_cue = 0;
    if (!cap) return -1;
    out[0] = 0;
    if (!(resp = sl_open(json, n, &end))) return -1;
    if (!(list = sbn_object(resp, end, "lyricsList")) || !sl_array(list, end, "structuredLyrics", &all)) return 0;
    while (sl_next(&all, &s, &se)) {
        int timed = sbn_bool(s, se, "synced");
        sl_text(kind, sizeof kind, s, se, "kind");
        if (kind[0] && !sbn_eq(kind, sbn_len(kind), "main")) continue;
        if (!sl_array(s, se, "line", &lines) || !sl_next(&lines, &line, &le)) continue;
        if (!best || (timed && !synced)) best = s, best_end = se, synced = timed;
    }
    if (!best) return 0;
    (void)sl_int(best, best_end, "offset", &offset);
    (void)sl_array(best, best_end, "line", &lines);
    if (synced && sl_array(best, best_end, "cueLine", &cues)) have_cue = sl_next(&cues, &cl, &cle);
    for (index = 0; sl_next(&lines, &line, &le); ++index) {
        unsigned mark = o.used;
        int start = 0;
        if (synced) {
            (void)sl_int(line, le, "start", &start);
            sl_time(&o, '[', start, offset);
        }
        while (have_cue && (!sl_int(cl, cle, "index", &at) || at < index)) have_cue = sl_next(&cues, &cl, &cle);
        if (!(synced && have_cue && at == index && sl_cues(&o, cl, cle, offset))) {
            sl_text(text, sizeof text, line, le, "value");
            sl_words(&o, text, sbn_len(text));
        }
        sl_put(&o, "\n", 1);
        if (o.full) { /* whole lines only */
            o.used = mark;
            break;
        }
    }
    return sl_end(&o);
}

unsigned sblyr_cut(char *text, unsigned len) {
    unsigned n = sbn_len(text);
    if (n > len) {
        n = len;
        while (n && ((unsigned char)text[n] & 0xc0) == 0x80) --n;
        text[n] = 0;
    }
    return n;
}

int sblyr_plain(const char *json, unsigned n, char *out, unsigned cap) {
    const char *end, *resp, *lyr;
    sl_out_t o = {out, 0, cap, 0};
    if (!cap) return -1;
    out[0] = 0;
    if (!(resp = sl_open(json, n, &end))) return -1;
    if (!(lyr = sbn_object(resp, end, "lyrics")) || sbn_member_lines(lyr, end, "value", out, cap) <= 0) return 0;
    o.used = sbn_len(out);
    if (o.used + 4 >= cap) /* cut by the cap: whole lines only */
        while (o.used && out[o.used - 1] != '\n') --o.used;
    return sl_end(&o);
}

/* The entity at s ("&amp;", "&#39;", "&#x27;"): its length and code point, 0 when it is none of them. */
static unsigned sl_entity(const char *s, unsigned *cp) {
    static const struct {
        const char *name;
        unsigned cp;
    } named[] = {{"&amp;", '&'}, {"&quot;", '"'}, {"&apos;", '\''}, {"&lt;", '<'}, {"&gt;", '>'}, {"&nbsp;", ' '}};
    unsigned i, v = 0, base = 10;
    for (i = 0; i < sizeof named / sizeof named[0]; ++i)
        if (sbn_prefix(s, named[i].name)) {
            *cp = named[i].cp;
            return sbn_len(named[i].name);
        }
    if (s[1] != '#') return 0;
    i = 2;
    if (s[i] == 'x' || s[i] == 'X') base = 16, ++i;
    for (; s[i] && s[i] != ';' && v < 0x110000u; ++i) {
        int d = m1_hexval(s[i]);
        if (d < 0 || (unsigned)d >= base) return 0;
        v = v * base + (unsigned)d;
    }
    if (s[i] != ';' || !v || v >= 0x110000u) return 0;
    *cp = v;
    return i + 1;
}

/* Tags out (a break or the end of a paragraph is a new line), then entities, so an escaped '<' stays text. */
static unsigned sl_plain_text(char *s) {
    unsigned i = 0, o = 0, cp, k;
    while (s[i]) {
        char c = s[i], d = c == '<' ? (char)sbn_ascii_lower((unsigned char)s[i + 1]) : 0;
        if (c == '<' && ((d >= 'a' && d <= 'z') || d == '/' || d == '!')) {
            if (d == 'b' && sbn_ascii_lower((unsigned char)s[i + 2]) == 'r') s[o++] = '\n';
            if (d == '/' && sbn_ascii_lower((unsigned char)s[i + 2]) == 'p') s[o++] = '\n';
            while (s[i] && s[i++] != '>') {
            }
        } else if (c == '&' && (k = sl_entity(s + i, &cp)) != 0) {
            o += m1_utf8_put(s + o, cp); /* (never longer than the entity) */
            i += k;
        } else
            s[o++] = s[i++];
    }
    s[o] = 0;
    return o;
}

static unsigned sl_trim(char *s, unsigned n) {
    while (n && (s[n - 1] == ' ' || s[n - 1] == '\n')) --n;
    s[n] = 0;
    return n;
}

int sblyr_bio(const char *json, unsigned n, char *out, unsigned cap) {
    static const char more[] = "Read more on Last.fm";
    const char *end, *resp, *info;
    char *raw;
    unsigned len, k, from = 0;
    if (!cap) return -1;
    out[0] = 0;
    if (!(resp = sl_open(json, n, &end))) return -1;
    if (!(info = sbn_object(resp, end, "artistInfo2")) || !(raw = calloc(1, SL_BIO_RAW))) return 0;
    if (sbn_member_lines(info, end, "biography", raw, SL_BIO_RAW) <= 0) raw[0] = 0;
    len = sl_trim(raw, sl_plain_text(raw));
    k = len && raw[len - 1] == '.' ? len - 1 : len;
    if (k >= sizeof more - 1 && sbn_prefix(raw + k - (sizeof more - 1), more))
        len = sl_trim(raw, k - (unsigned)(sizeof more - 1));
    while (raw[from] == ' ' || raw[from] == '\n') ++from;
    len = sblyr_cut(raw + from, cap - 1);
    memcpy(out, raw + from, len);
    out[len] = 0;
    free(raw);
    return (int)len;
}

int sblyr_refused(const char *json, unsigned n) {
    const char *end, *resp, *e;
    char status[12];
    unsigned code = 0;
    if (!json || !n) return 0;
    end = json + n;
    if (!sbn_skip(json, end) || !(resp = sbn_object(sbn_ws(json, end), end, "subsonic-response"))) return 0;
    sl_text(status, sizeof status, resp, end, "status");
    if (!sbn_eq(status, sbn_len(status), "failed") || !(e = sbn_object(resp, end, "error"))) return 0;
    if (sbn_member(e, end, "code", status, sizeof status, &code) != 1) return 1;
    return code != 40 && code != 41;
}
