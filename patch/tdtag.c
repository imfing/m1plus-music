/* TIDAL's files come with hardly a tag, so a plain copy would be an "Unknown" song in the library and elsewhere. FLAC:
 * the comment and picture blocks are ours, the stream's own blocks stay. MP4: moov gets an iTunes list, and the chunk
 * offsets move with what comes after it (patch/tdtag.h). */
#include "offsets.inc"
#include "stock.h"
#include "common.h"
#include "tdtag.h"

#define TT_KEEP_MAX (1024u * 1024u) /* the blocks kept of a FLAC */
#define TT_MOOV_MAX (8u * 1024u * 1024u)
#define TT_PIC_MAX (4u * 1024u * 1024u)

typedef struct {
    unsigned char *p;
    unsigned n, cap;
    int bad;
} tt_buf_t;

static unsigned char *tt_room(tt_buf_t *b, unsigned n) {
    unsigned char *at;
    if (b->bad) return (unsigned char *)0;
    if (b->cap - b->n < n) {
        unsigned cap = (b->n + n) * 2u;
        unsigned char *q = (unsigned char *)calloc(cap, 1);
        if (!q) {
            b->bad = 1;
            return q;
        }
        if (b->n) memcpy(q, b->p, b->n);
        free(b->p);
        b->p = q, b->cap = cap;
    }
    at = b->p + b->n;
    b->n += n;
    return at;
}

static void tt_put(tt_buf_t *b, const void *src, unsigned n) {
    unsigned char *at = tt_room(b, n);
    if (at && n) memcpy(at, src, n);
}

static void tt_set32(unsigned char *at, unsigned v) {
    at[0] = (unsigned char)(v >> 24), at[1] = (unsigned char)(v >> 16), at[2] = (unsigned char)(v >> 8);
    at[3] = (unsigned char)v;
}

static unsigned tt_get32(const unsigned char *b) {
    return ((unsigned)b[0] << 24) | ((unsigned)b[1] << 16) | ((unsigned)b[2] << 8) | b[3];
}

static void tt_be32(tt_buf_t *b, unsigned v) {
    unsigned char *at = tt_room(b, 4);
    if (at) tt_set32(at, v);
}

static void tt_le32(tt_buf_t *b, unsigned v) {
    unsigned char c[4] = {(unsigned char)v, (unsigned char)(v >> 8), (unsigned char)(v >> 16),
                          (unsigned char)(v >> 24)};
    tt_put(b, c, 4);
}

static int tt_is(const unsigned char *b, const char *name) {
    return b[0] == (unsigned char)name[0] && b[1] == (unsigned char)name[1] && b[2] == (unsigned char)name[2] &&
           b[3] == (unsigned char)name[3];
}

static int tt_read(int fd, unsigned at, void *out, unsigned n) {
    unsigned got = 0;
    if (lseek(fd, (long)at, 0) != (long)at) return 0;
    while (got < n) {
        int r = read(fd, (char *)out + got, n - got);
        if (r <= 0) return 0;
        got += (unsigned)r;
    }
    return 1;
}

/* ---- FLAC ---- */

static void tt_comment(tt_buf_t *b, unsigned *count, const char *key, const char *v) {
    unsigned k = (unsigned)strlen(key), n = v ? (unsigned)strlen(v) : 0;
    if (!n) return;
    tt_le32(b, k + 1u + n);
    tt_put(b, key, k), tt_put(b, "=", 1), tt_put(b, v, n);
    ++*count;
}

static void tt_comment_n(tt_buf_t *b, unsigned *count, const char *key, unsigned v) {
    char s[12];
    snprintf(s, sizeof s, "%u", v);
    if (v) tt_comment(b, count, key, s);
}

/* The block's header goes in first, its length when it is known. */
static unsigned tt_block(tt_buf_t *b, int type) {
    unsigned at = b->n;
    tt_be32(b, (unsigned)type << 24);
    return at;
}

static void tt_block_end(tt_buf_t *b, unsigned at) {
    if (!b->bad) tt_set32(b->p + at, ((unsigned)b->p[at] << 24) | (b->n - at - 4u));
}

static int tt_flac(int fd, unsigned size, const tdt_tags_t *t, tt_buf_t *b, tdt_plan_t *p) {
    unsigned char h[4];
    unsigned at = 4, last = 0, count = 0, block, count_at;
    if (size < 42u) return 0;
    if (!tt_read(fd, 0, h, 4)) return -1;
    if (!tt_is(h, "fLaC")) return 0;
    tt_put(b, h, 4);
    while (!last) {
        unsigned n, type;
        if (size - at < 4u) return 0;
        if (!tt_read(fd, at, h, 4)) return -1;
        last = h[0] & 0x80u, type = h[0] & 0x7fu;
        n = tt_get32(h) & 0xffffffu;
        if (size - at - 4u < n || (at == 4u && type)) return 0;
        if (type != 1 && type != 4 && type != 6) { /* padding, comments and pictures are left out */
            unsigned char *to;
            if (b->n + n > TT_KEEP_MAX) return 0;
            h[0] = (unsigned char)type;
            tt_put(b, h, 4);
            to = tt_room(b, n);
            if (!to) return -1;
            if (!tt_read(fd, at + 4u, to, n)) return -1;
        }
        at += 4u + n;
    }
    block = tt_block(b, 4);
    tt_le32(b, 6), tt_put(b, "m1plus", 6);
    count_at = b->n;
    tt_le32(b, 0);
    tt_comment(b, &count, "TITLE", t->title);
    tt_comment(b, &count, "ARTIST", t->artist);
    tt_comment(b, &count, "ALBUM", t->album);
    tt_comment(b, &count, "ALBUMARTIST", t->album_artist);
    tt_comment_n(b, &count, "TRACKNUMBER", t->track);
    tt_comment_n(b, &count, "DISCNUMBER", t->disc);
    tt_comment_n(b, &count, "DATE", t->year);
    if (!b->bad) b->p[count_at] = (unsigned char)count;
    tt_block_end(b, block);
    if (t->pic) {
        block = tt_block(b, 6);
        tt_be32(b, 3); /* the front cover */
        tt_be32(b, 10), tt_put(b, "image/jpeg", 10);
        tt_be32(b, 0); /* no description */
        tt_be32(b, t->side), tt_be32(b, t->side), tt_be32(b, 24), tt_be32(b, 0);
        tt_be32(b, t->pic_n), tt_put(b, t->pic, t->pic_n);
        tt_block_end(b, block);
    }
    if (b->bad) return -1;
    b->p[block] |= 0x80u;
    p->cut = 0, p->from = at;
    return 1;
}

/* ---- MP4 ---- */

static unsigned tt_box(tt_buf_t *b, const char *name) {
    unsigned at = b->n;
    tt_be32(b, 0), tt_put(b, name, 4);
    return at;
}

static void tt_box_end(tt_buf_t *b, unsigned at) {
    if (!b->bad) tt_set32(b->p + at, b->n - at);
}

static void tt_item(tt_buf_t *b, const char *name, unsigned type, const void *v, unsigned n) {
    unsigned item, data;
    if (!n) return;
    item = tt_box(b, name), data = tt_box(b, "data");
    tt_be32(b, type), tt_be32(b, 0);
    tt_put(b, v, n);
    tt_box_end(b, data), tt_box_end(b, item);
}

static void tt_text(tt_buf_t *b, const char *name, const char *v) {
    tt_item(b, name, 1, v, v ? (unsigned)strlen(v) : 0);
}

static void tt_udta(tt_buf_t *b, const tdt_tags_t *t) {
    unsigned udta = tt_box(b, "udta"), meta = tt_box(b, "meta"), at;
    char year[12];
    tt_be32(b, 0);
    at = tt_box(b, "hdlr");
    tt_be32(b, 0), tt_be32(b, 0), tt_put(b, "mdirappl\0\0\0\0\0\0\0\0", 17);
    tt_box_end(b, at);
    at = tt_box(b, "ilst");
    snprintf(year, sizeof year, "%u", t->year);
    tt_text(b, "\251nam", t->title), tt_text(b, "\251ART", t->artist), tt_text(b, "\251alb", t->album);
    tt_text(b, "aART", t->album_artist);
    if (t->year) tt_text(b, "\251day", year);
    if (t->track) {
        unsigned char v[8] = {0, 0, (unsigned char)(t->track >> 8), (unsigned char)t->track};
        tt_item(b, "trkn", 0, v, 8);
    }
    if (t->disc) {
        unsigned char v[6] = {0, 0, (unsigned char)(t->disc >> 8), (unsigned char)t->disc};
        tt_item(b, "disk", 0, v, 6);
    }
    if (t->pic) tt_item(b, "covr", 13, t->pic, t->pic_n);
    tt_box_end(b, at), tt_box_end(b, meta), tt_box_end(b, udta);
}

/* Every chunk offset past `after` moves by delta. 0: a box does not fit its parent. */
static int tt_shift(unsigned char *p, unsigned n, unsigned after, unsigned delta) {
    unsigned at = 0;
    while (n - at >= 8u) {
        unsigned char *b = p + at;
        unsigned sz = tt_get32(b), i, count, wide;
        if (sz < 8u || sz > n - at) return 0;
        if (tt_is(b + 4, "trak") || tt_is(b + 4, "mdia") || tt_is(b + 4, "minf") || tt_is(b + 4, "stbl")) {
            if (!tt_shift(b + 8, sz - 8u, after, delta)) return 0;
        } else if (tt_is(b + 4, "stco") || tt_is(b + 4, "co64")) {
            wide = b[4] == 'c' ? 8u : 4u;
            if (sz < 16u || (count = tt_get32(b + 12)) > (sz - 16u) / wide) return 0;
            for (i = 0; i < count; ++i) {
                unsigned char *v = b + 16 + i * wide + (wide - 4u); /* (a file here is under 4 GB: the low word) */
                if (tt_get32(v) > after) tt_set32(v, tt_get32(v) + delta);
            }
        }
        at += sz;
    }
    return 1;
}

static int tt_mp4(int fd, unsigned size, const tdt_tags_t *t, tt_buf_t *b, tdt_plan_t *p) {
    unsigned char h[8], *old;
    unsigned at = 0, moov = 0, moov_n = 0, i, box;
    int r = 1;
    while (size - at >= 8u) {
        unsigned sz;
        if (!tt_read(fd, at, h, 8)) return -1;
        sz = tt_get32(h);
        if (tt_is(h + 4, "moof")) return 0; /* fragments have offsets of their own */
        if (tt_is(h + 4, "moov")) {
            if (moov_n) return 0;
            moov = at, moov_n = sz;
        }
        if (!sz) break; /* to the end of the file */
        if (sz < 8u || sz > size - at) return 0;
        at += sz;
    }
    if (moov_n < 16u || moov_n > TT_MOOV_MAX || moov_n > size - moov) return 0;
    old = (unsigned char *)calloc(moov_n, 1);
    if (!old) return -1;
    if (!tt_read(fd, moov, old, moov_n)) {
        free(old);
        return -1;
    }
    box = tt_box(b, "moov");
    for (i = 8; r == 1 && moov_n - i >= 8u;) {
        unsigned sz = tt_get32(old + i);
        if (sz < 8u || sz > moov_n - i)
            r = 0;
        else {
            if (!tt_is(old + i + 4, "udta")) tt_put(b, old + i, sz);
            i += sz;
        }
    }
    free(old);
    if (r != 1 || i != moov_n) return 0;
    tt_udta(b, t);
    tt_box_end(b, box);
    if (b->bad) return -1;
    if (!tt_shift(b->p + 8, b->n - 8u, moov, b->n - moov_n)) return 0;
    p->cut = moov, p->from = moov + moov_n;
    return 1;
}

int tdt_plan(int fd, unsigned size, int m4a, const tdt_tags_t *t, tdt_plan_t *p) {
    tt_buf_t b = {0};
    tdt_tags_t tags = *t;
    int r;
    memset(p, 0, sizeof *p);
    if (tags.pic_n > TT_PIC_MAX || !tags.pic_n) tags.pic = (const unsigned char *)0;
    r = m4a ? tt_mp4(fd, size, &tags, &b, p) : tt_flac(fd, size, &tags, &b, p);
    if (r != 1) {
        free(b.p);
        return r;
    }
    p->blob = b.p, p->blob_n = b.n;
    return 1;
}
