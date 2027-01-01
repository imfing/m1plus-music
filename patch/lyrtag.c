/* Embedded lyrics (lyrtag.h, docs/modules/lyrics.md "Embedded lyrics"): our own bounded readers of the three tag formats that carry lyrics, no libtag.
 * The layouts are the public specifications: ID3v2.2 / 2.3 / 2.4 (id3.org), the FLAC format (xiph.org) with its Vorbis comment, and the MP4 / iTunes metadata atoms.
 *
 * Only headers are read; a frame, block or atom that is not the lyrics is passed with lseek (cover art is never read). Every length is checked against its parent and the
 * file, at most LT_HEADS headers are read a file and one text at most LT_IN bytes. Runs on the UI thread (the stock .lrc reader, the Pod lyrics view).
 */
#include "offsets.inc"
#include "stock.h"
#include "covercache.h"
#include "common.h"
#include "lyrtag.h"
#include "tdapi.h"
#include "sbapi.h"
#include "sbcache.h"

#define LT_HEADS 512 /* frame, block, comment and atom headers read in one file */
#define LT_IN (2 * LT_CAP + 64) /* the bytes of one lyrics text read: UTF-16 takes two a character */
#define LT_SKIP \
    (256 * \
     1024) /* the bytes an ID3v2.2 / 2.3 tag unsynchronised as a whole may be read through (its frames cannot be seeked over) */

typedef struct {
    int fd, heads; /* heads: headers still allowed */
    unsigned size; /* the file's */
} lt_file;

static unsigned lt_be(const unsigned char *p, int n) {
    unsigned v = 0;
    while (n--) v = v << 8 | *p++;
    return v;
}

static unsigned lt_le32(const unsigned char *p) { return p[0] | p[1] << 8 | p[2] << 16 | (unsigned)p[3] << 24; }

/* n bytes at offset at of the file; 0 when they are not all in it or the read fails. */
static int lt_pread(lt_file *f, unsigned at, void *buf, unsigned n) {
    unsigned got = 0;
    int r;
    if (at > f->size || n > f->size - at || lseek(f->fd, (long)at, 0) != (long)at) return 0;
    while (got < n && (r = read(f->fd, (char *)buf + got, n - got)) > 0) got += (unsigned)r;
    return got == n;
}

static int lt_ieq(const unsigned char *a, const char *b, unsigned n) { /* ASCII case-insensitive */
    unsigned i;
    for (i = 0; i < n; ++i) {
        unsigned c = a[i];
        if (c >= 'a' && c <= 'z') c -= 32;
        if (c != (unsigned char)b[i]) return 0;
    }
    return 1;
}

/* ---- The text: UTF-8 (or the raw bytes) with '\n' line ends, cut at LT_CAP */

/* Code point c (a byte as it is when byte is set) appended at o + *k; a CR, or a CR LF, is one '\n'. 0 when it does not fit. */
static int lt_put(char *o, unsigned *k, unsigned c, int *cr, int byte) {
    unsigned char u[4];
    unsigned m, j;
    if (c == '\n' && *cr) {
        *cr = 0;
        return 1;
    }
    *cr = c == '\r';
    if (c == '\r') c = '\n';
    if (byte || c < 0x80)
        u[0] = (unsigned char)c, m = 1;
    else if (c < 0x800)
        u[0] = (unsigned char)(0xc0 | c >> 6), u[1] = (unsigned char)(0x80 | (c & 0x3f)), m = 2;
    else if (c < 0x10000)
        u[0] = (unsigned char)(0xe0 | c >> 12), u[1] = (unsigned char)(0x80 | (c >> 6 & 0x3f)),
        u[2] = (unsigned char)(0x80 | (c & 0x3f)), m = 3;
    else
        u[0] = (unsigned char)(0xf0 | c >> 18), u[1] = (unsigned char)(0x80 | (c >> 12 & 0x3f)),
        u[2] = (unsigned char)(0x80 | (c >> 6 & 0x3f)), u[3] = (unsigned char)(0x80 | (c & 0x3f)), m = 4;
    if (*k + m > LT_CAP) return 0;
    for (j = 0; j < m; ++j) o[(*k)++] = (char)u[j];
    return 1;
}

/* The text of the len bytes at s in encoding enc (0 kept as bytes; 1 UTF-16 with a BOM, be the order without one; 2 UTF-16BE; 3 UTF-8; 4 Latin-1). It ends at a NUL. more: the
 * text went on after the len bytes read, so its last, partial line goes. NULL when it has no character but blanks. */
static char *lt_text(const unsigned char *s, unsigned len, int enc, int be, int more, unsigned *n) {
    char *o = (char *)calloc(LT_CAP + 1, 1);
    unsigned i = 0, k = 0, c, d, cut = 0;
    int cr = 0, full = 0;
    if (!o) return (char *)0;
    if (enc == 1 || enc == 2) {
        if (len >= 2 && ((s[0] == 0xff && s[1] == 0xfe) || (s[0] == 0xfe && s[1] == 0xff))) be = s[0] == 0xfe, i = 2;
        for (; i + 1 < len && !full; i += 2) {
            c = be ? (unsigned)s[i] << 8 | s[i + 1] : (unsigned)s[i + 1] << 8 | s[i];
            if (!c) {
                more = 0;
                break;
            }
            if (c >= 0xd800 && c < 0xdc00 && i + 3 < len) { /* a pair */
                d = be ? (unsigned)s[i + 2] << 8 | s[i + 3] : (unsigned)s[i + 3] << 8 | s[i + 2];
                if (d >= 0xdc00 && d < 0xe000)
                    c = 0x10000 + ((c - 0xd800) << 10) + (d - 0xdc00), i += 2;
                else
                    c = 0xfffd;
            } else if (c >= 0xd800 && c < 0xe000)
                c = 0xfffd;
            full = !lt_put(o, &k, c, &cr, 0);
        }
    } else {
        if (enc == 3 && len >= 3 && s[0] == 0xef && s[1] == 0xbb && s[2] == 0xbf) i = 3;
        for (; i < len && s[i] && !full; ++i) full = !lt_put(o, &k, s[i], &cr, enc != 4);
        if (i < len && !full) more = 0; /* (a NUL: the whole text) */
        if ((full || more) && enc == 3) { /* a character cut short at the end goes */
            unsigned j = k, c0;
            while (j > 0 && k - j < 3 && ((unsigned char)o[j - 1] & 0xc0) == 0x80) --j;
            c0 = j > 0 ? (unsigned char)o[j - 1] : 0;
            if (c0 >= 0xc0 && k - (j - 1) < (c0 >= 0xf0 ? 4u : c0 >= 0xe0 ? 3u : 2u)) k = j - 1;
        }
    }
    if (full || more) { /* over LT_CAP, or cut by the read: up to the last line break */
        for (cut = k; cut > 0 && o[cut - 1] != '\n';) --cut;
        if (cut) k = cut - 1;
    }
    while (k > 0 && (o[k - 1] == '\n' || o[k - 1] == ' ' || o[k - 1] == '\t')) --k;
    for (i = 0; i < k && (o[i] == '\n' || o[i] == ' ' || o[i] == '\t');) ++i;
    if (i == k) {
        free(o);
        return (char *)0;
    }
    o[k] = 0;
    *n = k;
    return o;
}

/* ---- ID3v2 */

/* The tag's bytes in order: unsynchronised (0xff 0x00 read as 0xff) when unsync is set. A small buffer: the frame headers of a tag are read in one or two reads. */
typedef struct {
    lt_file *f;
    unsigned pos, end,
        left; /* the next raw byte to read into the buffer, the tag's end, the raw bytes still allowed to be read */
    int unsync, ff;
    unsigned bi, bn;
    unsigned char b[512];
} lt_tag;

static int lt_byte(lt_tag *t) {
    if (t->bi == t->bn) {
        unsigned k = t->end - t->pos;
        if (!k) return -1;
        if (k > sizeof t->b) k = sizeof t->b;
        if (k > t->left || !lt_pread(t->f, t->pos, t->b, k)) return -1;
        t->left -= k, t->pos += k, t->bi = 0, t->bn = k;
    }
    return t->b[t->bi++];
}

static int lt_get(lt_tag *t, unsigned char *buf, unsigned n) { /* 0 at the tag's end or a failed read */
    if (!t->unsync && n > t->bn - t->bi) { /* what is buffered, then one read */
        unsigned b = t->bn - t->bi;
        memcpy(buf, t->b + t->bi, b);
        t->bi = t->bn;
        if (n - b > t->end - t->pos || !lt_pread(t->f, t->pos, buf + b, n - b)) return 0;
        t->pos += n - b;
        return 1;
    }
    while (n) {
        int c = lt_byte(t);
        if (c < 0) return 0;
        if (t->unsync && t->ff && !c) {
            t->ff = 0;
            continue;
        }
        t->ff = c == 0xff;
        *buf++ = (unsigned char)c, --n;
    }
    return 1;
}

static int lt_skip(lt_tag *t, unsigned n) {
    unsigned char sink[64];
    if (t->unsync) { /* read through, within LT_SKIP */
        while (n) {
            unsigned k = n < sizeof sink ? n : sizeof sink;
            if (!lt_get(t, sink, k)) return 0;
            n -= k;
        }
        return 1;
    }
    if (n <= t->bn - t->bi) {
        t->bi += n;
        return 1;
    }
    n -= t->bn - t->bi, t->bi = t->bn;
    if (n > t->end - t->pos) return 0;
    t->pos += n;
    return 1;
}

static int lt_utf8(const char *s, unsigned n);

/* What ID3 encoding 0 text really is: 3 valid UTF-8, 0 GBK / GB18030 by its byte pairs (kept as bytes), else 4, the Latin-1 the specification says. A guess: every byte over
 * 0x7f must start a GB18030 character, and most of those have a second byte over 0x7f too (Latin-1 words have a letter after an accented one). more: as lt_text. */
static int lt_enc0(const unsigned char *s, unsigned len, int more) {
    unsigned n = 0, i, c, hi = 0, lo = 0;
    while (n < len && s[n]) ++n;
    if (more && n == len) { /* (the partial last line is not judged) */
        for (i = n; i > 0 && s[i - 1] != '\n';) --i;
        if (i) n = i;
    }
    if (lt_utf8((const char *)s, n)) return 3;
    for (i = 0; i < n; ++i) {
        if (s[i] < 0x80) continue;
        if (s[i] == 0x80 || s[i] == 0xff || i + 1 >= n) return 4;
        c = s[i + 1];
        if (c >= 0x30 && c <= 0x39) { /* four bytes */
            if (i + 3 >= n || s[i + 2] < 0x81 || s[i + 2] == 0xff || s[i + 3] < 0x30 || s[i + 3] > 0x39) return 4;
            i += 3, ++hi;
            continue;
        }
        if (c < 0x40 || c == 0x7f || c == 0xff) return 4;
        if (c >= 0x80)
            ++hi;
        else
            ++lo;
        ++i;
    }
    return hi >= lo ? 0 : 4;
}

/* A USLT / ULT frame's body (d, len: encoding, language, descriptor, text): its text. more: the frame went on after len. */
static char *lt_uslt(const unsigned char *d, unsigned len, int more, unsigned *n, int *raw) {
    unsigned i = 4;
    int enc, be = 0;
    if (len < 5 || d[0] > 3) return (char *)0;
    enc = d[0];
    if (enc == 1 || enc == 2) {
        if (enc == 1 && len >= 6 && d[4] == 0xfe && d[5] == 0xff) be = 1;
        if (enc == 2) be = 1;
        while (i + 1 < len && (d[i] || d[i + 1])) i += 2;
        i += 2;
    } else {
        while (i < len && d[i]) ++i;
        ++i;
    }
    if (i >= len) return (char *)0;
    if (!enc) enc = lt_enc0(d + i, len - i, more);
    *raw = enc == 0;
    return lt_text(d + i, len - i, enc, be, more, n);
}

/* The ID3v2 tag at offset 0: the first lyrics frame with text. *end is the offset after the tag. */
static char *lt_id3(lt_file *f, unsigned *end, unsigned *n, int *raw) {
    unsigned char h[10], *d;
    unsigned size, fs, got, hl;
    int ver, flags, ff, i, idn;
    lt_tag t;
    char *r = (char *)0;
    *end = 0;
    if (!lt_pread(f, 0, h, 10) || h[0] != 'I' || h[1] != 'D' || h[2] != '3' || h[3] < 2 || h[3] > 4 ||
        ((h[6] | h[7] | h[8] | h[9]) & 0x80))
        return r;
    ver = h[3], flags = h[5];
    size = (unsigned)h[6] << 21 | h[7] << 14 | h[8] << 7 | h[9];
    *end = 10 + size + (ver == 4 && (flags & 0x10) ? 10 : 0);
    if (ver == 2 && (flags & 0x40)) return r; /* a compressed v2.2 tag */
    memset(&t, 0, sizeof t);
    t.f = f, t.pos = 10, t.end = 10 + size < f->size ? 10 + size : f->size, t.left = LT_IN + LT_SKIP;
    t.unsync = ver < 4 && (flags & 0x80); /* (v2.4: frame by frame) */
    if (ver > 2 && (flags & 0x40)) { /* the extended header */
        if (!lt_get(&t, h, 4)) return r;
        if (ver == 3)
            fs = lt_be(h, 4);
        else {
            fs = (unsigned)h[0] << 21 | h[1] << 14 | h[2] << 7 | h[3];
            if (fs < 4) return r;
            fs -= 4; /* (v2.4 counts its own size) */
        }
        if (!lt_skip(&t, fs)) return r;
    }
    hl = ver == 2 ? 6 : 10, idn = ver == 2 ? 3 : 4;
    while (f->heads-- > 0 && lt_get(&t, h, hl)) {
        if (!h[0]) break; /* the padding */
        for (i = 0; i < idn; ++i)
            if (!((h[i] >= 'A' && h[i] <= 'Z') || (h[i] >= '0' && h[i] <= '9'))) return r;
        if (ver == 2)
            fs = lt_be(h + 3, 3), ff = 0;
        else if (ver == 3 ||
                 ((h[4] | h[5] | h[6] | h[7]) & 0x80)) /* (a v2.4 size that is not syncsafe: written as v2.3's) */
            fs = lt_be(h + 4, 4), ff = h[9];
        else
            fs = (unsigned)h[4] << 21 | h[5] << 14 | h[6] << 7 | h[7], ff = h[9];
        if (!(ver == 2 ? h[0] == 'U' && h[1] == 'L' && h[2] == 'T'
                       : h[0] == 'U' && h[1] == 'S' && h[2] == 'L' && h[3] == 'T') ||
            (ver == 3 && (ff & 0xc0)) || (ver == 4 && (ff & 0x0c)) ||
            fs < 5) { /* not lyrics, or compressed / encrypted */
            if (!lt_skip(&t, fs)) return r;
            continue;
        }
        if (!t.unsync && fs > t.end - t.pos + (t.bn - t.bi)) return r; /* longer than the tag */
        got = fs < LT_IN ? fs : LT_IN;
        if (!(d = (unsigned char *)calloc(got, 1))) return r;
        if (!lt_get(&t, d, got)) {
            free(d);
            return r;
        }
        i = 0;
        if (ver == 3 && (ff & 0x20)) i = 1; /* the group byte */
        if (ver == 4) {
            unsigned j, k;
            i = (ff & 0x40 ? 1 : 0) + (ff & 0x01 ? 4 : 0); /* the group byte, the data length */
            if ((ff & 0x02) || (flags & 0x80)) /* unsynchronised */
                for (j = k = (unsigned)i; j < got; ++j) {
                    d[k++] = d[j];
                    if (d[j] == 0xff && j + 1 < got && !d[j + 1]) ++j;
                }
            else
                k = got;
            got = k;
        }
        if ((unsigned)i < got) r = lt_uslt(d + i, got - (unsigned)i, fs > LT_IN, n, raw);
        free(d);
        if (r || !lt_skip(&t, fs - (fs < LT_IN ? fs : LT_IN))) return r;
    }
    return r;
}

/* ---- FLAC */

/* The FLAC stream at offset at ("fLaC"): the first LYRICS or UNSYNCEDLYRICS comment with text. */
static char *lt_flac(lt_file *f, unsigned at, unsigned *n) {
    unsigned char h[16], *d;
    unsigned len, end, p, cnt, i, vl;
    char *r = (char *)0;
    if (!lt_pread(f, at, h, 4) || h[0] != 'f' || h[1] != 'L' || h[2] != 'a' || h[3] != 'C') return r;
    for (at += 4; f->heads-- > 0 && lt_pread(f, at, h, 4); at += 4 + len) {
        len = lt_be(h + 1, 3);
        if (len > f->size - at - 4) return r;
        if ((h[0] & 0x7f) ==
            4) { /* VORBIS_COMMENT, little-endian lengths: vendor, count, then each comment "KEY=value" */
            end = at + 4 + len, p = at + 4;
            if (end - p < 4 || !lt_pread(f, p, h, 4) || (vl = lt_le32(h)) > end - p - 4 || end - p - 4 - vl < 4)
                return r;
            p += 4 + vl;
            if (!lt_pread(f, p, h, 4)) return r;
            cnt = lt_le32(h), p += 4;
            for (i = 0; i < cnt && f->heads-- > 0; ++i, p += 4 + len) {
                unsigned k;
                if (end - p < 4 || !lt_pread(f, p, h, 4) || (len = lt_le32(h)) > end - p - 4) return r;
                k = len < 15 ? len : 15;
                if (!lt_pread(f, p + 4, h, k)) return r;
                k = k >= 7 && lt_ieq(h, "LYRICS=", 7) ? 7 : k >= 15 && lt_ieq(h, "UNSYNCEDLYRICS=", 15) ? 15 : 0;
                if (!k) continue;
                vl = len - k < LT_IN ? len - k : LT_IN;
                if (!vl || !(d = (unsigned char *)calloc(vl, 1))) continue;
                if (lt_pread(f, p + 4 + k, d, vl)) r = lt_text(d, vl, 3, 0, len - k > LT_IN, n);
                free(d);
                if (r) return r;
            }
            return r; /* (one comment block) */
        }
        if (h[0] & 0x80) break; /* the last block */
    }
    return r;
}

/* ---- MP4 */

static const char lt_path[6][4] = {{'m', 'o', 'o', 'v'}, {'u', 'd', 't', 'a'},        {'m', 'e', 't', 'a'},
                                   {'i', 'l', 's', 't'}, {(char)0xa9, 'l', 'y', 'r'}, {'d', 'a', 't', 'a'}};

/* The atoms in [at, end) at depth: down moov / udta / meta / ilst / (c)lyr to its data atom (type 1 UTF-8, 2 UTF-16BE; after it 8 bytes of type and locale). */
static char *lt_atoms(lt_file *f, unsigned at, unsigned end, int depth, unsigned *n) {
    unsigned char h[16], *d;
    unsigned size, head, body, k;
    char *r;
    while (end - at >= 8 && f->heads-- > 0) {
        if (!lt_pread(f, at, h, 8)) return (char *)0;
        size = lt_be(h, 4), head = 8;
        if (size == 1) { /* a 64-bit size */
            if (end - at < 16 || !lt_pread(f, at + 8, h + 8, 8) || lt_be(h + 8, 4)) return (char *)0;
            size = lt_be(h + 12, 4), head = 16;
        } else if (!size)
            size = end - at; /* to the end */
        if (size < head || size > end - at) return (char *)0;
        if (h[4] == (unsigned char)lt_path[depth][0] && h[5] == (unsigned char)lt_path[depth][1] &&
            h[6] == (unsigned char)lt_path[depth][2] && h[7] == (unsigned char)lt_path[depth][3]) {
            body = at + head;
            if (depth == 5) {
                k = size - head;
                if (k <= 8) return (char *)0;
                k = k < LT_IN ? k : LT_IN;
                if (!(d = (unsigned char *)calloc(k, 1))) return (char *)0;
                r = (char *)0;
                if (lt_pread(f, body, d, k) && (lt_be(d, 4) & 0xffffff) <= 2 && (lt_be(d, 4) & 0xffffff))
                    r = lt_text(d + 8, k - 8, (lt_be(d, 4) & 0xffffff) == 1 ? 3 : 2, 1, size - head > LT_IN, n);
                free(d);
                return r;
            }
            if (depth ==
                2) { /* meta: a full box (version and flags first), unless an atom header follows at once (QuickTime's) */
                if (size - head < 8 || !lt_pread(f, body, h, 8)) return (char *)0;
                if (!(h[4] == 'h' && h[5] == 'd' && h[6] == 'l' && h[7] == 'r')) body += 4;
            }
            if ((r = lt_atoms(f, body, at + size, depth + 1, n))) return r;
        }
        at += size;
    }
    return (char *)0;
}

/* ---- */

char *lt_read(const char *path, unsigned *n, int *raw) {
    lt_file f;
    unsigned char h[12];
    unsigned end = 0;
    long size;
    char *r = (char *)0;
    *raw = 0;
    f.fd = open(path, O_RDONLY, 0);
    if (f.fd < 0) return r;
    size = lseek(f.fd, 0, 2);
    f.size = size > 0 ? (unsigned)size : 0, f.heads = LT_HEADS;
    if (f.size >= 12 && lt_pread(&f, 0, h, 12)) {
        if (h[0] == 'I' && h[1] == 'D' && h[2] == '3') {
            r = lt_id3(&f, &end, n, raw);
            if (!r && end && end < f.size) r = lt_flac(&f, end, n);
        } else if (h[0] == 'f' && h[1] == 'L' && h[2] == 'a' && h[3] == 'C')
            r = lt_flac(&f, 0, n);
        else if (h[4] == 'f' && h[5] == 't' && h[6] == 'y' && h[7] == 'p')
            r = lt_atoms(&f, 0, f.size, 0, n);
    }
    close(f.fd);
    return r;
}

char *lt_beside(const char *path, unsigned *n, int *raw) {
    char p[1100], *r = (char *)0;
    unsigned char *b;
    unsigned k, dot = 0, len;
    int enc, more;
    long size;
    lt_file f;
    *raw = 0;
    for (k = 0; path[k]; ++k)
        if (path[k] == '.' || path[k] == '/') dot = path[k] == '.' ? k : 0;
    if (!dot) dot = k;
    if (!k || dot + 5 > sizeof p) return r;
    memcpy(p, path, dot), memcpy(p + dot, ".lrc", 5);
    f.fd = open(p, O_RDONLY, 0);
    if (f.fd < 0) memcpy(p + dot, ".LRC", 5), f.fd = open(p, O_RDONLY, 0);
    if (f.fd < 0) return r;
    size = lseek(f.fd, 0, 2);
    f.size = size > 0 ? (unsigned)size : 0;
    more = f.size > LT_IN, len = more ? LT_IN : f.size;
    b = len ? calloc(len, 1) : (unsigned char *)0;
    if (b && lt_pread(&f, 0, b, len)) {
        enc = len > 1 && ((b[0] == 0xff && b[1] == 0xfe) || (b[0] == 0xfe && b[1] == 0xff)) ? 1 : lt_enc0(b, len, more);
        *raw = enc == 0;
        r = lt_text(b, len, enc, 0, more, n);
    }
    free(b);
    close(f.fd);
    return r;
}

char *lt_track(void *rec, unsigned *n, int *raw) {
    const char *p;
    if (!rec || I(rec, REC_CUE_START) > 0 || I(rec, REC_CUE_END) > 0) return (char *)0;
    p = cc_str(rec, REC_PATH);
    if (td_is_path(p)) {
        *raw = 0;
        return tda_lyrics(p + 5, n);
    }
    if (sbc_is_path(p)) { /* the server's, else the cached file's own */
        char *t = sba_lyrics(sbc_path_id(p), n), file[512];
        *raw = 0;
        return t ? t : sbc_file(rec, file, sizeof file) ? lt_read(file, n, raw) : (char *)0;
    }
    return p[0] == '/' ? lt_read(p, n, raw) : (char *)0;
}

static int lt_utf8(const char *s, unsigned n) { /* 1 when the n bytes at s are valid UTF-8 */
    const unsigned char *p = (const unsigned char *)s;
    unsigned i = 0, m, j, c;
    while (i < n) {
        c = p[i];
        m = c < 0x80 ? 0 : c >= 0xc2 && c < 0xe0 ? 1 : c >= 0xe0 && c < 0xf0 ? 2 : c >= 0xf0 && c < 0xf5 ? 3 : 4;
        if (m == 4 || (m && i + m >= n)) return 0;
        for (j = 1; j <= m; ++j)
            if ((p[i + j] & 0xc0) != 0x80) return 0;
        i += m + 1;
    }
    return 1;
}
