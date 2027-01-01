/* The cover cache and the album helpers Cover Flow and the Albums grid share.
 *
 * One JPEG per album, /mnt/mmc/.m1plus/covers/s<key>-168.jpg, written by the one worker thread below (started by
 * Cover Flow's Preparing screen, its Rebuild Covers, or the Albums page in the background); key = FNV-1a of the artist then the album, so the same album has the same file
 * wherever it is listed. Readers decode through the stock image loader (JPEG and PNG to RGBA8888) and
 * reduce the centred square to the size they draw: nearest for Cover Flow's depth textures, an area
 * average for the grid's small tiles. UI thread only. docs/modules/coverflow.md.
 */
#include "offsets.inc"
#include "entries.h"
#include "artsplit.h"

#ifdef CF_HOST
#include <stdlib.h>
#include <string.h>
#else
#include "stock.h"
#include "home.h"
#include "podcasts.h"
#include "pcjson.h"
#include "pcnet.h"
#include "pccover.h"
#include "artistphoto.h"
#include "radio.h"
#include "sbapi.h"
#include "storage.h"
#include "tdapi.h"
#endif
#include "covercache.h"
#include "sorttags.h"
#include "durations.h"
#include "common.h"
#include "fnv.h"

/* FNV-1a over a string, with a separator so "ab"+"c" and "a"+"bc" differ. */
unsigned cc_fnv(unsigned h, const char *s) { return m1_fnv(h, s ? s : "") * FNV_PRIME; }

/* One source pixel over black (straight alpha; the offsets of r, g, b, a in the pixel), into the sums. The fully
 * opaque pixel, which is nearly all of them, takes no multiplication. -Oz would call this per pixel. */
static inline __attribute__((always_inline)) void over_black(const unsigned char *px, unsigned ro, unsigned go,
                                                             unsigned bo, unsigned ao, unsigned *r, unsigned *g,
                                                             unsigned *b) {
    unsigned a = px[ao];
    if (a == 255)
        *r += px[ro], *g += px[go], *b += px[bo];
    else
        *r += px[ro] * a / 255, *g += px[go] * a / 255, *b += px[bo] * a / 255;
}

/* floor((start + n * inc) / den) for n = 0, 1, 2, ..., exactly, without a division per step: the quotient and the
 * remainder advance together. A row's x mapping costs two divisions instead of one per pixel. */
typedef struct {
    unsigned q, r, dq, dr, den;
} stepper_t;

static inline __attribute__((always_inline)) void step_init(stepper_t *s, unsigned start, unsigned inc, unsigned den) {
    s->q = start / den, s->r = start % den, s->dq = inc / den, s->dr = inc % den, s->den = den;
}

static inline __attribute__((always_inline)) void step_next(stepper_t *s) {
    s->q += s->dq, s->r += s->dr;
    if (s->r >= s->den) s->r -= s->den, ++s->q;
}

void cc_sample(const unsigned char *data, unsigned w, unsigned h, unsigned stride, const unsigned char *at,
               unsigned size, unsigned *out) {
    unsigned side = w < h ? w : h, x, y, ro = at[0], go = at[1], bo = at[2], ao = at[3];
    const unsigned char *base = data + (h - side) / 2 * stride + (w - side) / 2 * 4;
    for (y = 0; y < size; ++y) {
        const unsigned char *line = base + y * side / size * stride;
        stepper_t sx;
        step_init(&sx, 0, side, size); /* x * side / size */
        for (x = 0; x < size; ++x, step_next(&sx)) {
            unsigned r = 0, g = 0, b = 0;
            over_black(line + sx.q * 4, ro, go, bo, ao, &r, &g, &b);
            *out++ = 0xff000000u | r | g << 8 | b << 16;
        }
    }
}

int ar_init(ar_t *a, unsigned ow, unsigned oh, unsigned tw, unsigned th) {
    unsigned total, l = 0, p = 1u;
    if (!ow || !oh || !tw || !th || tw > AR_MAX || ow > 8192 || oh > 8192 || ow * oh > AR_LIMIT) return 0;
    memset(a->acc, 0, tw * 3 * sizeof a->acc[0]);
    total = ow * oh;
    while (p < total) p <<= 1, ++l;
    a->ow = ow, a->oh = oh, a->tw = tw, a->th = th, a->total = total, a->j = a->ty = 0, a->rend = oh;
    if (p == total) {
        a->mul = 0, a->s1 = l ? 1u : 0u, a->s2 = l ? l - 1u : 0u;
    } else {
        /* Granlund-Montgomery reciprocal m' = floor(2^32 * (2^l - total) / total) + 1 without 64-bit division. */
        unsigned rem = p - total, m = 0, bit;
        for (bit = 0; bit < 32; ++bit) {
            rem <<= 1;
            m <<= 1;
            if (rem >= total) rem -= total, m |= 1u;
        }
        a->mul = m + 1u, a->s1 = 1u, a->s2 = l - 1u;
    }
    return 1;
}

/* Target cell k covers [k * ow, (k + 1) * ow) and source pixel i [i * tw, (i + 1) * tw), the same units, so a pixel's share of a cell is an integer: the
 * horizontal sums of one source row (each at most 255 * ow), then the vertical weights the same way over the rows; a pixel or a row meets one cell, or two. */
void ar_push(ar_t *a, const unsigned char *px, unsigned step, unsigned ro, unsigned go, unsigned bo, unsigned ao,
             ar_emit_t emit, void *user) {
    unsigned ow = a->ow, tw = a->tw, i, x, k = 0, cell = ow, p = 0, e, q, *h = a->h;
    memset(h, 0, tw * 3 * sizeof h[0]);
    for (i = 0; i < ow; ++i, px += step) {
        unsigned r = px[ro], g = px[go], b = px[bo], end = p + tw;
        if (ao < step && px[ao] != 255) {
            unsigned al = px[ao];
            r = r * al / 255, g = g * al / 255, b = b * al / 255;
        }
        while (p < end) { /* the part of this pixel in cell k */
            e = end < cell ? end : cell, q = e - p;
            h[3 * k] += q * r, h[3 * k + 1] += q * g, h[3 * k + 2] += q * b;
            p = e;
            if (p == cell) ++k, cell += ow;
        }
    }
    p = a->j++ * a->th;
    for (cell = p + a->th; p < cell;) { /* this row's share of target row ty */
        e = cell < a->rend ? cell : a->rend, q = e - p;
        for (x = 0; x < tw * 3; ++x) a->acc[x] += q * h[x];
        p = e;
        if (p == a->rend) {
            unsigned half = a->total >> 1, mul = a->mul, s1 = a->s1, s2 = a->s2;
            for (x = 0; x < tw * 3; ++x) {
                unsigned n = a->acc[x] + half;
                unsigned t = (unsigned)(((unsigned long long)n * mul) >> 32);
                a->out[x] = (unsigned char)((t + ((n - t) >> s1)) >> s2);
            }
            memset(a->acc, 0, tw * 3 * sizeof a->acc[0]);
            ++a->ty, a->rend += a->oh;
            emit(user, a->out);
        }
    }
}

typedef struct {
    unsigned *out, size;
} box_out_t;

static void box_emit(void *user, const unsigned char *rgb) {
    box_out_t *o = user;
    unsigned x;
    for (x = 0; x < o->size; ++x, rgb += 3) *o->out++ = 0xff000000u | rgb[0] | rgb[1] << 8 | rgb[2] << 16;
}

/* Every destination pixel is the exact area average of the source its box covers: edge pixels count for the fraction of them inside (ar_push), so a 168 px
 * cover reduced to 144 or 92 reads cleanly where nearest sampling would shimmer, and no ratio blurs more than the box itself. */
static void cc_box_cut(const unsigned char *data, unsigned w, unsigned h, unsigned stride, const unsigned char *at,
                       unsigned size, unsigned *out, unsigned up) {
    ar_t a;
    unsigned side = w < h ? w : h, y;
    const unsigned char *base = data + (h - side) / up * stride + (w - side) / 2 * 4;
    box_out_t o;
    o.out = out, o.size = size;
    if (side == size && !at[0] && at[1] == 1 && at[2] == 2 && at[3] == 3) { /* already that size: its own pixels */
        for (y = 0; y < side; ++y, base += stride) {
            const unsigned *px = (const unsigned *)base, *end = px + side;
            for (; px < end; ++px, ++out) {
                unsigned r = 0, g = 0, b = 0;
                if (*px >> 24 == 255)
                    *out = *px;
                else {
                    over_black((const unsigned char *)px, 0, 1, 2, 3, &r, &g, &b);
                    *out = 0xff000000u | r | g << 8 | b << 16;
                }
            }
        }
        return;
    }
    if (!ar_init(&a, side, side, size, size)) {
        cc_sample(data, w, h, stride, at, size, out);
        return;
    }
    for (y = 0; y < side; ++y) ar_push(&a, base + y * stride, 4, at[0], at[1], at[2], at[3], box_emit, &o);
}

void cc_box(const unsigned char *data, unsigned w, unsigned h, unsigned stride, const unsigned char *at, unsigned size,
            unsigned *out) {
    cc_box_cut(data, w, h, stride, at, size, out, 2);
}

static inline int cr_clamp(int v) { return v < 0 ? 0 : v > 255 ? 255 : v; }

/* Catmull-Rom cubic weights in Q8 (sum == 256 identically, so flat colours stay exact). */
static void cr_weights(int t, int w[4]) {
    int t2 = t * t, t3 = t2 * t;
    w[0] = (-t * 65536 + 512 * t2 - t3) >> 17;
    w[1] = (33554432 - 1280 * t2 + 3 * t3) >> 17;
    w[2] = (t * 65536 + 1024 * t2 - 3 * t3) >> 17;
    w[3] = (-256 * t2 + t3) >> 17;
    w[1] += 256 - (w[0] + w[1] + w[2] + w[3]);
}

static void cr_row(const unsigned char *line, unsigned sw, const unsigned char *at, unsigned tw, unsigned char *dst) {
    unsigned x, ro = at[0], go = at[1], bo = at[2], ao = at[3];
    int max_i = (int)sw - 1;
    for (x = 0; x < tw; ++x) {
        int pos = (int)(((2u * x + 1u) * sw << 7) / tw) - 128, ix, t, wt[4], i;
        int acc[3] = {0, 0, 0};
        if (pos <= 0)
            ix = 0, t = 0;
        else if (pos >= max_i << 8)
            ix = max_i, t = 0;
        else
            ix = pos >> 8, t = pos & 255;
        cr_weights(t, wt);
        for (i = 0; i < 4; ++i) {
            int sx = ix - 1 + i;
            unsigned r = 0, g = 0, b = 0;
            if (sx < 0) sx = 0;
            if (sx > max_i) sx = max_i;
            over_black(line + (unsigned)sx * 4u, ro, go, bo, ao, &r, &g, &b);
            acc[0] += wt[i] * (int)r, acc[1] += wt[i] * (int)g, acc[2] += wt[i] * (int)b;
        }
        dst[3 * x] = (unsigned char)cr_clamp((acc[0] + 128) >> 8);
        dst[3 * x + 1] = (unsigned char)cr_clamp((acc[1] + 128) >> 8);
        dst[3 * x + 2] = (unsigned char)cr_clamp((acc[2] + 128) >> 8);
    }
}

/* Separable Catmull-Rom bicubic resize of a w x h RGBA buffer into tw x th over black (tw <= AR_MAX). */
void cc_smooth_rect(const unsigned char *data, unsigned w, unsigned h, unsigned stride, const unsigned char *at,
                    unsigned tw, unsigned th, unsigned *out) {
    unsigned char rbuf[4][AR_MAX * 3];
    int ridx[4] = {-1, -1, -1, -1}, max_i = (int)h - 1;
    unsigned y, x;
    if (!w || !h || !tw || !th || tw > AR_MAX) return;
    for (y = 0; y < th; ++y) {
        int pos = (int)(((2u * y + 1u) * h << 7) / th) - 128, iy, t, wt[4], i;
        const unsigned char *sr[4];
        unsigned *dst = out + y * tw;
        if (pos <= 0)
            iy = 0, t = 0;
        else if (pos >= max_i << 8)
            iy = max_i, t = 0;
        else
            iy = pos >> 8, t = pos & 255;
        cr_weights(t, wt);
        for (i = 0; i < 4; ++i) {
            int sy = iy - 1 + i, slot;
            if (sy < 0) sy = 0;
            if (sy > max_i) sy = max_i;
            slot = sy & 3;
            if (ridx[slot] != sy) cr_row(data + (unsigned)sy * stride, w, at, tw, rbuf[slot]), ridx[slot] = sy;
            sr[i] = rbuf[slot];
        }
        for (x = 0; x < tw; ++x) {
            unsigned off = 3u * x;
            unsigned r = (unsigned)cr_clamp(
                (wt[0] * sr[0][off] + wt[1] * sr[1][off] + wt[2] * sr[2][off] + wt[3] * sr[3][off] + 128) >> 8);
            unsigned g = (unsigned)cr_clamp((wt[0] * sr[0][off + 1] + wt[1] * sr[1][off + 1] + wt[2] * sr[2][off + 1] +
                                             wt[3] * sr[3][off + 1] + 128) >>
                                            8);
            unsigned b = (unsigned)cr_clamp((wt[0] * sr[0][off + 2] + wt[1] * sr[1][off + 2] + wt[2] * sr[2][off + 2] +
                                             wt[3] * sr[3][off + 2] + 128) >>
                                            8);
            dst[x] = 0xff000000u | r | g << 8 | b << 16;
        }
    }
}

/* Smooth resize of the centred square: exact area average when shrinking or 1:1 (cc_box), separable Catmull-Rom
 * bicubic when enlarging (size > min(w, h)) to avoid box-filter stair-stepping on upscaled covers. */
void cc_smooth(const unsigned char *data, unsigned w, unsigned h, unsigned stride, const unsigned char *at,
               unsigned size, unsigned *out) {
    unsigned side = w < h ? w : h;
    if (size <= side || side < 2 || size > AR_MAX) {
        cc_box(data, w, h, stride, at, size, out);
        return;
    }
    cc_smooth_rect(data + (h - side) / 2 * stride + (w - side) / 2 * 4, side, side, stride, at, size, size, out);
}

#ifndef CF_HOST
/* cc_box for a picture of a person (the artist pictures, pv_square's rule): a landscape picture is cut at the centre of its width, a portrait one a third of the extra height from the top. */
static void cc_box_top(const unsigned char *data, unsigned w, unsigned h, unsigned stride, const unsigned char *at,
                       unsigned size, unsigned *out) {
    cc_box_cut(data, w, h, stride, at, size, out, 3);
}
#endif

/* Stock's resize 0x5e15d8 (toolsGetAlbumCover / toolsGetExternCover) with the picture decoded to w x h and t the requested size on both sides. The wider side (the
 * width when square) is cut to t when it is over t, the other side follows by single precision division (the FPU sequence at 0x5e1734..0x5e175c and, for a
 * portrait, 0x5e182c..0x5e1854, so the same truncation); a side exactly t falls through to the resize with the plain request, t x t (0x5e1858..0x5e1860, a stretch of
 * the other side); a smaller picture is kept as it is (a copy of the file, or the decoded rows encoded again). */
int cc_stock_fit(unsigned w, unsigned h, unsigned t, unsigned *tw, unsigned *th) {
    float f;
    if (w >= h) {
        if (t < w) {
            f = (float)(int)w /
                (float)(int)t; /* (signed: an unsigned conversion would be a libgcc call, which the payload has not) */
            *tw = t, *th = (unsigned)(int)((float)(int)h / f);
        } else if (w == t)
            *tw = *th = t;
        else
            return 0;
    } else {
        if (t < h) {
            f = (float)(int)h / (float)(int)t;
            *th = t, *tw = (unsigned)(int)((float)(int)w / f);
        } else if (h == t)
            *tw = *th = t;
        else
            return 0;
    }
    if (!*tw) *tw = 1;
    if (!*th) *th = 1;
    return 1;
}

void cc_stock_dims(unsigned w0, unsigned h0, unsigned ncomp, unsigned *w, unsigned *h) {
    unsigned m = w0 > h0 ? w0 : h0, d = m < 1024 ? 1 : m <= 2048 ? 2 : m <= 4096 ? 4 : 8;
    if (w0 <= 1024 && h0 <= 1024 && ncomp >= 3) d = 1; /* 0x5e1488..0x5e14a0: the whole picture */
    *w = (w0 + d - 1) / d, *h = (h0 + d - 1) / d;
}

#ifndef CF_HOST
#define P(r, off) (*(char **)((char *)(r) + (off)))
#define CF_STR_(x) #x
#define CF_STR(x) CF_STR_(x)

const char *cc_str(void *r, int field) {
    const char *s = r ? P(r, field) : (const char *)0;
    return s ? s : "";
}

unsigned cc_key_of(const char *artist, const char *album) {
    unsigned h = cc_fnv(cc_fnv(FNV_SEED, artist), album);
    return h | !h;
}

unsigned cc_album_key(void *r) { return cc_key_of(cc_str(r, REC_ARTIST), cc_str(r, REC_ALBUM)); }

/* ART_DIR/s<key>-168.jpg<suffix>: the cache files carry their size, so files of another size are never scaled
 * up, and the letter (ART_LETTER) says how the cover was made: s = from an album's first track by the area average of
 * pv_cover, the picture chosen by art_flac_scan and art_make. Files of another letter are never read (but see
 * art_last_letter), so every cover is made once more. out holds at least 64 bytes. */
char *cc_path(char *out, unsigned size, unsigned key, const char *suffix) {
    snprintf(out, size, ART_DIR "/" ART_LETTER "%08x-" CF_STR(ART_SIZE) ".jpg%s", key, suffix);
    return out;
}

long cc_file_size(const char *path) {
    unsigned st[40];
    st[0x30 / 4] = 0;
    if (!path || __xstat(3, path, st) != 0) return -1;
    return (long)st[0x30 / 4];
}

void cc_size_text(char *buf, unsigned n, unsigned bytes) {
    unsigned v = (bytes / 1024 * 10 + 512) / 1024; /* tenths of a MB */
    if (v < 100)
        snprintf(buf, n, "%u.%u MB", v / 10, v % 10);
    else
        snprintf(buf, n, "%u MB", v / 10);
}

/* The url of key's cache file when it exists and holds a picture (an empty file is the "no art"
 * marker), else NULL. */
const char *cc_url(char *out, unsigned key) {
    if (!key) return (const char *)0;
    memcpy(out, "file://", 8);
    cc_path(out + 7, 73, key, "");
    return cc_file_size(out + 7) > 0 ? out : (const char *)0; /* a missing file does not open: -1 */
}

/* A song's or an album's cover: the cache is keyed by the library's album record, which lists an album once under the artist of
 * one of its tracks, so a track of a compilation (its own artist) finds no file under its own key, and the album of that name has it. */
unsigned cc_page_cover(cc_recent_t *recent, void *albums, unsigned key, const char *album, char *url) {
    char tmp[80];
    unsigned n, i, rep = 0;
    if (!url) url = tmp;
    if (cc_url(url, key)) return key;
    url[0] = 0;
    if (!albums || !album || !*album) return key;
    if (recent)
        for (i = 0; i < CC_RECENT_ALBUMS; ++i)
            if (!cc_nocase(recent->name[i], album)) {
                rep = recent->key[i];
                if (rep && rep != key && cc_url(url, rep)) return rep;
                url[0] = 0;
                return key;
            }
    n = deque_size(albums);
    for (i = 0; i < n; ++i) {
        void *r = deque_at(albums, i);
        if (I(r, REC_ID) == -1 || cc_nocase(cc_str(r, REC_ALBUM), album)) continue;
        if (rep) recent = (cc_recent_t *)0; /* ambiguous name: keep scanning as before */
        rep = cc_album_key(r);
        if (rep != key && cc_url(url, rep)) return rep;
    }
    if (recent && (n = strlen(album)) < sizeof recent->name[0]) {
        i = recent->next++ % CC_RECENT_ALBUMS;
        memcpy(recent->name[i], album, n + 1);
        recent->key[i] = rep;
    }
    url[0] = 0;
    return key;
}

unsigned cc_cover_key(void *albums, unsigned key, const char *album, char *url) {
    return cc_page_cover((cc_recent_t *)0, albums, key, album, url);
}

/* The cache key of the library album record named album (ASCII case folded): the key of the row getAllAlbum lists for that name, which the cover files of the Albums page,
 * Cover Flow, Home and the builder are named after, and so the file of a collab ("A; B") or a feature, whose own artist and album give another key. For a page that has no
 * album list and must not load one (cc_albums replaces *pdeq_showlist, which the page under Now Playing or the Songs page draws from): ONE targeted query, getAllAlbum's own
 * statement with the album as its filter (the getAlbumBy* shape: STOCK_ALBUM_HEAD where album='<name>' COLLATE NOCASE STOCK_ALBUM_GROUP) and stock's album row callback through
 * the hooked toolsQueryDbTable (the dm_rows way: the record lands in *tools_pdeq_directory and is cleared at once). The Library filter (pcmodel.c pq_filter) rewrites it as it
 * rewrites every album list: the condition joins its WHERE and the one min() of its HAVING picks the album's first track, whose row gives the bare columns (id, songer, fileurl), so
 * the record is the one getAllAlbum's full list has for the name however SQLite orders the rows (test/pod/scan.py runs both on SQLite). 0: no album tag, a name over 250 bytes, a
 * failed query, no such album. */
unsigned cc_album_rep_key(const char *album) {
    static const char head[] = STOCK_ALBUM_HEAD " where album='", tail[] = "' COLLATE NOCASE" STOCK_ALBUM_GROUP;
    char sql[sizeof head + 2 * 250 + sizeof tail], *o = sql;
    const char *p;
    unsigned key = 0;
    void *dq = (void *)0;
    if (!album || !*album) return 0;
    memcpy(o, head, sizeof head - 1), o += sizeof head - 1;
    for (p = album; *p; ++p) {
        if (p - album >= 250) return 0;
        if (*p == '\'') *o++ = '\'';
        *o++ = *p;
    }
    memcpy(o, tail, sizeof tail);
    if (toolsQueryDbTable(STOCK_DB_PATH, sql, STOCK_ALBUM_ROW, 0) >= 0) dq = *(void **)PDEQ_TOOLS_TMP;
    if (dq && deque_size(dq)) key = cc_album_key(deque_at(dq, 0));
    if (dq) deque_clear(dq);
    return key;
}

void cc_fit_rgba(const unsigned char *data, unsigned w, unsigned h, unsigned stride, const unsigned char *at,
                 unsigned size, cc_picture_t *pic) {
    ar_t a;
    box_out_t o;
    unsigned y, long_side = w > h ? w : h;
    pic->w = (w * size + long_side / 2) / long_side;
    pic->h = (h * size + long_side / 2) / long_side;
    if (!pic->w) pic->w = 1;
    if (!pic->h) pic->h = 1;
    if (w == pic->w && h == pic->h && !at[0] && at[1] == 1 && at[2] == 2 && at[3] == 3) {
        unsigned *out = calloc(w * h, 4);
        if (!out) return;
        pic->pixels = out;
        for (y = 0; y < h; ++y, data += stride) {
            const unsigned *px = (const unsigned *)data, *end = px + w;
            for (; px < end; ++px, ++out) {
                unsigned r = 0, g = 0, b = 0;
                if (*px >> 24 == 255)
                    *out = *px;
                else {
                    over_black((const unsigned char *)px, 0, 1, 2, 3, &r, &g, &b);
                    *out = 0xff000000u | r | g << 8 | b << 16;
                }
            }
        }
        return;
    }
    if ((pic->w > w || pic->h > h) && w >= 2 && h >= 2 && pic->w <= AR_MAX && pic->h <= AR_MAX) {
        pic->pixels = calloc(pic->w * pic->h, 4);
        if (!pic->pixels) return;
        cc_smooth_rect(data, w, h, stride, at, pic->w, pic->h, pic->pixels);
        return;
    }
    if (!ar_init(&a, w, h, pic->w, pic->h)) return;
    pic->pixels = calloc(pic->w * pic->h, 4);
    if (!pic->pixels) return;
    o.out = pic->pixels, o.size = pic->w;
    for (y = 0; y < h; ++y) ar_push(&a, data + y * stride, 4, at[0], at[1], at[2], at[3], box_emit, &o);
}

static int cc_prefix(const char *s, const char *p) {
    while (*p && *s == *p) ++s, ++p;
    return !*p;
}

static int cc_fast_path(const char *path) {
    return cc_prefix(path, STORAGE_ROOT "/") || cc_prefix(path, TD_COV_DIR_TMP "/") ||
           !strcmp(path, "/tmp/m1plus-pane.jpg") || !strcmp(path, "/tmp/m1plus-npcover.jpg") ||
           !strcmp(path, "/tmp/coverpic.jpg") || !strcmp(path, "/tmp/externpic.jpg");
}

/* A decoded image reduced to size x size over black. Only the four 32-bit formats; the stock loader
 * decodes JPEG and PNG to RGBA8888 with straight alpha. The image manager's copy is only read, and a
 * cover's load is dropped again at once (unload), as the stock cover rows do; w is any widget (the
 * loader needs one). */
static int cc_read(void *w, const char *url, int unload, unsigned size, int box, unsigned *out, unsigned fit,
                   cc_picture_t *pic) {
    static const unsigned char at[4][4] = BITMAP_RGBA_AT;
    unsigned bitmap[32]; /* bitmap_t is 0x48 bytes */
    unsigned iw, ih, format;
    const unsigned char *data;
    if ((out || pic) && box != 3 && url && cc_prefix(url, "file://") && cc_fast_path(url + 7) &&
        pv_decode_cover_jpeg(url + 7, size, box, out, fit, pic))
        return 1;
    memset(bitmap, 0, sizeof bitmap);
    if (widget_load_image(w, url, bitmap)) return 0;
    iw = bitmap[0], ih = bitmap[1];
    format = (unsigned)(*(unsigned short *)((char *)bitmap + BITMAP_FORMAT)) - 1u;
    data = format < 4 && iw && ih && iw <= 4096 && ih <= 4096 ? bitmap_lock_buffer_for_read(bitmap)
                                                              : (const unsigned char *)0;
    if (data) {
        const unsigned char a = at[format][3], mask[4] = {a, a, a, 4}; /* (4: past the pixel, so taken as opaque) */
        unsigned stride = bitmap_get_line_length(bitmap);
        if (out)
            (box == 4   ? cc_smooth
             : box == 2 ? cc_box_top
             : box      ? cc_box
                        : cc_sample)(data, iw, ih, stride, box == 3 ? mask : at[format], size, out);
        if (pic && (iw != ih || iw > size)) {
            pic->w = iw, pic->h = ih;
            if (fit && fit <= AR_MAX) cc_fit_rgba(data, iw, ih, stride, at[format], fit, pic);
        }
        bitmap_unlock_buffer(bitmap);
    }
    if (unload) widget_unload_image(w, bitmap);
    return data != (const unsigned char *)0;
}

int cc_decode(void *w, const char *url, int unload, unsigned size, int box, unsigned *out) {
    return cc_read(w, url, unload, size, box, out, 0, (cc_picture_t *)0);
}

int cc_decode_cover(void *w, const char *url, unsigned size, unsigned *square, unsigned fit, cc_picture_t *pic) {
    memset(pic, 0, sizeof *pic);
    return cc_read(w, url, 1, size, 4, square, fit, pic);
}

/* A stock list copied into a deque of our own, so later stock queries cannot pull it away. */
void *cc_copy_list(void *list) {
    void *d = _create_deque("stSongInfo");
    if (!d) return d;
    deque_init(d);
    deque_assign(d, list);
    return d;
}

static int cc_lfail __attribute__((section(
    ".scratch"))); /* the last cc_albums / cc_songs failed to copy a non-empty list, as opposed to an empty one: cc_list_failed */

/* The stock Albums list (*pdeq_showlist, as loadLocalClassList left it) without its "Unknown Album" row when no track lacks an album tag. getAllAlbum appends that row (REC_ID -1,
 * last) to every non-empty list, tracks or none; here one query asks (STOCK_UNTAGGED_SQL, its condition bracketed so pq_filter's album-tracks branch, which would put `limit 1` inside its WHERE, leaves it alone; with the song row callback, through the hooked toolsQueryDbTable so the
 * Library filter applies; the record lands in *tools_pdeq_directory and is cleared at once) and the row is popped with libcstl's deque_pop_back (it runs the record's destructor).
 * A failed query or an unpinned libcstl keeps the row. */
void cc_drop_unknown_album(void *list) {
    void *dq = (void *)0;
    void (*pop)(void *);
    unsigned n = list ? deque_size(list) : 0;
    int found = 1;
    if (!n || *(int *)((char *)deque_at(list, n - 1) + REC_ID) != -1 || !(pop = cstl_pop_back())) return;
    if (toolsQueryDbTable(STOCK_DB_PATH, STOCK_UNTAGGED_SQL, STOCK_SONG_ROW, 0) >= 0) {
        dq = *(void **)PDEQ_TOOLS_TMP;
        found = dq && deque_size(dq);
        if (dq) deque_clear(dq);
    }
    if (!found) pop(list);
}

/* A stock list class read into *pdeq_showlist and taken from it into a deque of our own (lib_take_list, patch/libload.c: the records change owner, none is copied, and *pdeq_showlist is left
 * empty; a page that shows the stock list reads it again, as after any query). NULL when empty (cc_lfail 0: stock's loadLocalClassList returns the deque's size, so a query that failed before any
 * row reads as empty too) or when there was no memory for the deque (cc_lfail 1: rows but no list). */
static void *cc_class_copy(int cls) {
    void *list, *copy;
    cc_lfail = 0;
    if (loadLocalClassList(cls) <= 0) return (void *)0;
    list = *(void **)PDEQ_SHOWLIST;
    if (cls == CLASS_ALBUMS) cc_drop_unknown_album(list);
    if (!list || !deque_size(list)) return (void *)0;
    copy = lib_take_list(list);
    if (copy && !deque_size(copy)) {
        deque_destroy(copy);
        copy = (void *)0;
    }
    if (!copy) cc_lfail = 1; /* (the source had rows) */
    return copy;
}

/* The albums, exactly as the stock Albums page lists them (loadLocalClassList 0xf003 = getAllAlbum into
 * *pdeq_showlist), copied. NULL when the library has none (or the read failed: cc_list_failed). */
void *cc_albums(void) { return cc_class_copy(CLASS_ALBUMS); }

/* The library's songs as the Songs page lists them (loadLocalClassList 0xf001 = getAllMusic into *pdeq_showlist), copied; NULL when there are none (or the read failed: cc_list_failed). */
void *cc_songs(void) { return cc_class_copy(CLASS_ALL_SONGS); }

int cc_list_failed(void) { return cc_lfail; }

/* The stock album list the album page is opened from (the Albums rows, or an artist's / composer's): into *pdeq_showlist, the browsing record set. */
void cc_album_list(void *artist_row, unsigned scope) {
    if (artist_row)
        loadAlbumList(scope == CLASS_COMPOSERS ? CLASS_COMPOSERS : CLASS_ARTISTS, deque_at(artist_row, 0));
    else
        loadAlbumList(CLASS_ALBUMS, (void *)0);
}

int cc_stock_album(unsigned cls, int index) {
    void *list = *(void **)PDEQ_SHOWLIST;
    if (!list || (unsigned)index >= deque_size(list)) return -1;
    albumcoverinfo_init(list);
    batchadd_albumcover_task(0, 0); /* no row queued: it only ends as stock's Albums list does, taskstate = 1 */
    navigator_to_with_context("albuminfo_page", (const void *)(cls | (unsigned)index << 16));
    return 0;
}

/* Open the album page on row `index` of the album list the page was built from, the way a stock Albums row does. Ours first (patch/lvalbum.c: album_open takes the album row,
 * runs loadAlbumdetailList on it); when it cannot (the All albums card, a window that will not open) the plain stock albuminfo_page (cc_stock_album):
 * the stock list the page's own copy was made from goes back into
 * *pdeq_showlist (albuminfo_page_init reads the album row from it), the cover-task list is rebuilt
 * from it (album_page_init's albumcoverinfo_init, which add_albumcover_task indexes) and released, and
 * the page opens with the context the row handler builds, the browsing class in the low 16 bits and the
 * row in the high ones (@0x525944). Library: loadAlbumList(0xf003, 0), class 0xf003. Scoped to an artist
 * (artist_row: a deque holding our copy of the artist's row): loadAlbumList(0xf004, artist) puts the
 * artist into the browsing record (and the cover-task list is rebuilt for it), class 0xff01; the All
 * albums card is the stock All songs row of that list, which the page loads as the artist's every
 * song. Both repeat on every open: the stock queries since our copy was made may have reused the record.
 *
 * albumcoverinfo_init leaves albumcover_taskstate (0xa0a138) at 2, which parks the cover thread
 * (parse_albumcovertask_thd sleeps while it is 2); only the batch queuers (batchadd_albumcover_task ->
 * local_albumsmallcover_task, run by the stock Albums list right after) set it back to 1, and
 * albuminfo_page_init's add_albumcover_task(row, 1) does not. Without this call the page's cover task
 * waits forever and the header keeps its placeholder. batchadd_albumcover_task(0, 0) queues nothing (the
 * page clears and refills the task list itself) and sets the state to 1; the page's own 500 ms timer
 * (@0x527d88) then picks the finished /tmp/abp file up. Returns -1 when the row is not in the list. */
int cc_open_album(void *artist_row, unsigned scope, int index) {
    void *list;
    int r;
    unsigned cls = !artist_row ? CLASS_ALBUMS : scope == CLASS_COMPOSERS ? CLASS_COMPOSER_ALBUMS : CLASS_ARTIST_ALBUMS;
    if (artist_row && scope != CLASS_COMPOSERS && as_is_row(deque_at(artist_row, 0)))
        return -1; /* the artist split's row: no stock list has its albums (as_open_album) */
    cc_album_list(artist_row, scope);
    list = *(void **)PDEQ_SHOWLIST;
    if (!list || (unsigned)index >= deque_size(list)) return -1;
    r = album_open(cls, deque_at(list, (unsigned)index)); /* our page (patch/lvalbum.c) */
    if (r == 0) return 0;
    if (r < -1) cc_album_list(artist_row, scope); /* it queried the tracks: the album list again for the stock page */
    return cc_stock_album(cls, index);
}

/* The row of the library's album list (the stock Albums rows, class 0xf003) whose album is `album` (ASCII case-insensitive:
 * the list groups by album COLLATE NOCASE, so there is one row per name; "Unknown Album", id -1, is never matched), or -1 when
 * the name is empty or no row has it. Loads the list into *PDEQ_SHOWLIST as cc_open_album does and changes nothing else; the
 * row number is what cc_open_album(NULL, 0, row) opens (it loads the list again). */
int cc_find_album(const char *album) {
    void *list;
    unsigned i, n;
    if (!album || !*album) return -1;
    loadAlbumList(CLASS_ALBUMS, (void *)0);
    list = *(void **)PDEQ_SHOWLIST;
    n = list ? deque_size(list) : 0;
    for (i = 0; i < n; i++) {
        void *r = deque_at(list, i);
        if (*(int *)((char *)r + REC_ID) != -1 && !cc_nocase(cc_str(r, REC_ALBUM), album)) return (int)i;
    }
    return -1;
}

/* The album order (Settings > Library > Album Order), shared by Cover Flow and the Albums page.
 *
 * Album: the stock list as it is (getAllAlbum: group by album COLLATE NOCASE, then toolsQueryDbTable's in-memory title sort, comparator
 * 0x5e44d8). Artist (the default, iPod style): by the album row's artist, then by album title, each compared as the stock title sort
 * does in the points that matter here (digit runs by value, ASCII case folded, digits and symbols before letters, a CJK name placed by
 * its pinyin initials and a kana name by its romaji initials among the Latin names, any other non-ASCII character a symbol) with a leading "The " ignored ("The Beatles" files under B) and leading white space
 * skipped; ties (the same artist and title) keep the stock order, so the order is total and the same on every open. The stock album
 * row carries only the artist of the album's representative track (`select id,album,songer,fileurl`; the album artist is a separate
 * column the Albums query does not fetch), so that is the artist sorted by. The "Unknown Album" row (id -1) stays last. The stock
 * deque is never touched: the sorted view is an array of the rows' stock numbers (a heapsort, no libc callback into the payload), and
 * cc_open_album gets the stock number. The Artist Cover Flow keeps the stock order of an artist's albums. */
static int fold(int c) { return c >= 'A' && c <= 'Z' ? c + 32 : c; }

int cc_nocase(const char *a, const char *b) {
    while (*a && fold((unsigned char)*a) == fold((unsigned char)*b)) ++a, ++b;
    return fold((unsigned char)*a) - fold((unsigned char)*b);
}

/* The cover map: album name -> the Cover Flow cache key whose file holds that album's cover, for a page that asks about many tracks (the Queue page) and must not load the
 * album list (cc_albums replaces *pdeq_showlist) or query once per track. ONE query builds it: getAllAlbum's own statement and row callback (STOCK_ALBUM_SQL, STOCK_ALBUM_ROW,
 * pinned in tools/pod.py QUERY_PINS) through the hooked toolsQueryDbTable, so the Library filter and the "album = its first track" rule apply and every record is exactly the
 * Albums page's row; cc_album_key of that record is the name the cache file was built under (the Albums page, Cover Flow, Home and the builder all key by these rows), so no
 * sibling track is ever guessed at. The records land in *tools_pdeq_directory (the Daily Mix's dm_rows way; *pdeq_showlist is not touched) and are cleared before anything else is
 * done. The map keeps two integers per album, no names and no record pointers: the album name folded to lower case (ASCII A-Z only, every other byte as is, UTF-8 included: SQLite's
 * NOCASE, which is also what the query groups by and cc_nocase compares) hashed with FNV-1a, and the key. The build opens NO cover file: whether an entry's file holds a picture
 * (cc_url: an empty file is the no-art marker) is looked at the first time the entry is asked for and kept in a side array of 2 bits an entry (cmap_state: unknown, picture, none;
 * 4 to a byte, n / 4 bytes, 1 KB at the cap), so a queue of five tracks probes the files of the albums it shows, not the library's. That is the existence check only, once per
 * album for the map's life: a tile shown again after it was evicted still opens and decodes its image (grid_art), it just does not ask whether the file is there again. Two albums
 * with one hash are told apart by nothing but their keys: a hash with two different keys is a collision of two names (or one name under two artists), it cannot be said which cover is
 * right, so every entry of that hash is dropped (a lookup finds nothing: the placeholder); the same key twice is one album. That holds across the cap too: the albums past CC_CMAP_MAX
 * are not kept, but their rows are still in the scratch deque, so each is hashed and looked up in the sorted array, and an entry whose hash a later album shares with a different key
 * is dropped as well (no memory beyond the loop's, only the rows already there are read). The array is sorted by hash (Shell sort: no qsort among the imports), lookup is a binary search. */
typedef struct {
    unsigned hash, key;
} cc_cmap_e;

/* state: 2 bits an entry, 4 to a byte, in the same allocation after e[] (CMAP_UNKNOWN, CMAP_ART or CMAP_NONE) */
struct cc_cmap {
    unsigned n;
    unsigned char *state;
    cc_cmap_e e[1];
};

/* the file was not looked at yet */
#define CMAP_UNKNOWN 0
/* the cache file exists and holds a picture */
#define CMAP_ART 1
/* no file, or the no-art marker: the placeholder, not looked at again */
#define CMAP_NONE 2

static unsigned cmap_hash(const char *s) { return m1_fnv_fold(FNV_SEED, s); }

static int cmap_less(const cc_cmap_e *x, const cc_cmap_e *y) {
    return x->hash != y->hash ? x->hash < y->hash : x->key < y->key;
}

/* The first of the n sorted entries whose hash is not below h (n when none). */
static unsigned cmap_lower(const cc_cmap_e *e, unsigned n, unsigned h) {
    unsigned lo = 0, hi = n;
    while (lo < hi) {
        unsigned mid = (lo + hi) / 2;
        if (e[mid].hash < h)
            lo = mid + 1;
        else
            hi = mid;
    }
    return lo;
}

/* The map of the library's albums, NULL when there is none (no albums, a failed query, no memory, or only ambiguous names). st (NULL ok) gets the counts. The first CC_CMAP_MAX
 * rows of the query (album name order, NOCASE) are kept and the rest only checked for a shared hash. The query costs what the Albums list costs to build (about five strings
 * malloc'd and strcpy'd for each album, then _deque_push_back's deep copy of the record); no file is opened. The caller asks once per page. */
cc_cmap_t *cc_cmap_build(cc_cmap_stat_t *st) {
    static const unsigned gap[] = {1750, 701, 301, 132, 57, 23, 10, 4, 1};
    void *dq = toolsQueryDbTable(STOCK_DB_PATH, STOCK_ALBUM_SQL, STOCK_ALBUM_ROW, 0) >= 0 ? *(void **)PDEQ_TOOLS_TMP
                                                                                          : (void *)0;
    unsigned rows = dq ? deque_size(dq) : 0, n = rows > CC_CMAP_MAX ? CC_CMAP_MAX : rows, i, j, g, m = 0, out = 0,
             bad = 0;
    cc_cmap_t *map =
        n ? (cc_cmap_t *)calloc(1, sizeof(cc_cmap_t) + (n - 1) * sizeof(cc_cmap_e) + (n + 3) / 4) : (cc_cmap_t *)0;
    for (i = 0; map && i < n; ++i) {
        void *r = deque_at(dq, i);
        if (!*cc_str(r, REC_ALBUM)) continue;
        map->e[m].hash = cmap_hash(cc_str(r, REC_ALBUM));
        map->e[m++].key = cc_album_key(r);
    }
    if (map) {
        map->state = (unsigned char *)&map->e[n];
        for (g = 0; g < sizeof gap / sizeof gap[0]; ++g)
            for (i = gap[g]; i < m; ++i) {
                cc_cmap_e x = map->e[i];
                for (j = i; j >= gap[g] && cmap_less(&x, &map->e[j - gap[g]]); j -= gap[g])
                    map->e[j] = map->e[j - gap[g]];
                map->e[j] = x;
            }
        for (i = n; i < rows; ++i) {
            /* an album past the cap that shares a kept hash under another key makes that hash ambiguous: the first entry of the hash gets the key 0 (no album's), which the pass below drops */
            void *r = deque_at(dq, i);
            const char *a = cc_str(r, REC_ALBUM);
            unsigned h = cmap_hash(a), at = cmap_lower(map->e, m, h);
            if (*a && at < m && map->e[at].hash == h && map->e[at].key != cc_album_key(r)) map->e[at].key = 0;
        }
    }
    if (dq) deque_clear(dq); /* (the stock records are gone before anything else) */
    if (map) {
        for (i = 0; i < m; i = j) {
            for (j = i + 1; j < m && map->e[j].hash == map->e[i].hash; ++j) {
            }
            if (!map->e[i].key || map->e[j - 1].key != map->e[i].key)
                bad += j - i; /* two keys under one hash */
            else
                map->e[out++] = map->e[i];
        }
        map->n = out;
    }
    if (st) st->rows = rows, st->kept = out, st->ambiguous = bad;
    if (map && !out) free(map), map = (cc_cmap_t *)0;
    return map;
}

/* The key of the cache file that holds album's cover (ASCII case folded), 0 when the library has no such album, its name is ambiguous or its file holds no picture. The first
 * ask for an album looks at the file (cc_url) and keeps the answer in the entry's 2 bits; later asks do not touch the disk. */
unsigned cc_cmap_key(cc_cmap_t *map, const char *album) {
    unsigned i, h, shift, s;
    char url[80];
    if (!map || !album || !*album) return 0;
    h = cmap_hash(album);
    i = cmap_lower(map->e, map->n, h);
    if (i >= map->n || map->e[i].hash != h) return 0;
    shift = (i & 3) * 2;
    s = (map->state[i >> 2] >> shift) & 3;
    if (s == CMAP_UNKNOWN) {
        s = cc_url(url, map->e[i].key) ? CMAP_ART : CMAP_NONE;
        map->state[i >> 2] = (unsigned char)(map->state[i >> 2] | s << shift);
    }
    return s == CMAP_ART ? map->e[i].key : 0;
}

unsigned cc_cmap_raw(const cc_cmap_t *map, const char *album) {
    unsigned i, h, s;
    if (!map || !album || !*album) return 0;
    h = cmap_hash(album);
    i = cmap_lower(map->e, map->n, h);
    if (i >= map->n || map->e[i].hash != h) return 0;
    s = (map->state[i >> 2] >> ((i & 3) * 2)) & 3;
    return s == CMAP_NONE ? 0 : map->e[i].key;
}

void cc_cmap_free(cc_cmap_t *map) { free(map); }

/* The bytes of the punctuation character at s that so_name skips in front of a name, else 0: ASCII punctuation (everything printable that is not a
 * letter, digit or space), and these opening / quote marks: Latin-1 inverted ! ? and guillemets, the general punctuation single, double and
 * angle quotes (U+2018 2019 201A 201C 201D 201E 2039 203A), CJK brackets (U+3008..U+3011 less U+300A.. which are included too: 〈 〉 《 》 「 」 『 』 【 】)
 * and the full-width ( ) [ ] { } " ' (U+FF08 FF09 FF3B FF3D FF5B FF5D FF02 FF07). Any other non-ASCII character counts as a letter. */
static unsigned so_punct(const unsigned char *s) {
    unsigned c = s[0];
    if (c < 0x80) return c > ' ' && c < 0x7f && !(c >= '0' && c <= '9') && !((c | 0x20) >= 'a' && (c | 0x20) <= 'z');
    if (c == 0xc2) return s[1] == 0xa1 || s[1] == 0xbf || s[1] == 0xab || s[1] == 0xbb ? 2 : 0;
    if (c == 0xe2 && s[1] == 0x80) {
        c = s[2];
        return c == 0x98 || c == 0x99 || c == 0x9a || c == 0x9c || c == 0x9d || c == 0x9e || c == 0xb9 || c == 0xba ? 3
                                                                                                                    : 0;
    }
    if (c == 0xe3 && s[1] == 0x80) return s[2] >= 0x88 && s[2] <= 0x91 ? 3 : 0;
    if (c == 0xef && s[1] == 0xbc)
        return s[2] == 0x88 || s[2] == 0x89 || s[2] == 0x82 || s[2] == 0x87 || s[2] == 0xbb || s[2] == 0xbd ? 3 : 0;
    if (c == 0xef && s[1] == 0xbd) return s[2] == 0x9b || s[2] == 0x9d ? 3 : 0;
    return 0;
}

/* s without leading white space (toolsTrimLeft), without a leading run of punctuation (so_punct, with white space between) when a letter or digit
 * (or a non-ASCII character that is not so_punct) follows it, and without a following "The " (when something follows it). A name of
 * punctuation only ("!!!", "...") keeps it. */
static const char *so_name(const char *s) {
    const unsigned char *p;
    unsigned l;
    while (*s == ' ' || (*s >= '\t' && *s <= '\r')) ++s;
    p = (const unsigned char *)s;
    for (;;) {
        while (*p == ' ' || (*p >= '\t' && *p <= '\r')) ++p;
        if (!(l = so_punct(p))) break;
        p += l;
    }
    if (*p && p != (const unsigned char *)s) s = (const char *)p;
    if (fold((unsigned char)s[0]) == 't' && fold((unsigned char)s[1]) == 'h' && fold((unsigned char)s[2]) == 'e' &&
        s[3] == ' ' && s[4])
        return s + 4;
    return s;
}

static int kc_digit(unsigned c) { return c >= '0' && c <= '9'; }

/* The class of a (folded) byte: digits, then symbols, then letters (stock: "digits and symbols before letters"). A non-ASCII byte is a symbol:
 * a character with no initial (Hangul, Cyrillic, Greek, × ÷, a CJK character outside stock's table) files with the symbols
 * under "#" (az_rank_of 0), by its UTF-8 bytes (code point order); one with an initial is replaced by it in cc_name_keys. */
static int kc_class(unsigned c) { return kc_digit(c) ? 0 : c >= 'a' && c <= 'z' ? 2 : 1; }

/* Two keys (see cc_name_cmp): runs of digits by value, other bytes by class and then folded value; a key that is a prefix is first.
 * The common prefix is skipped byte by byte (folding only bytes that differ); a difference inside a run of digits goes back to the
 * run's start (the same offset in both, the prefix being common) and compares the two runs by value. */
/* The digit runs around a and b (the first difference, after a common part since a0) by value: -1, 0 (equal values) or 1. The
 * common digits before a are the same in both; when one of them is not '0', the leading zeros are common too, so the longer rest
 * is the larger value and, at equal lengths, the differing digit decides. Otherwise the zeros after a and b are skipped and the
 * significant digits compared. */
static int __attribute__((noinline)) kc_runs(const char *a, const char *b, const char *a0) {
    unsigned ra = 0, rb = 0, za = 0, zb = 0, i;
    int nz = 0;
    const char *p;
    for (p = a; p > a0 && kc_digit((unsigned char)p[-1]); --p) nz |= p[-1] != '0';
    while (kc_digit((unsigned char)a[ra])) ++ra;
    while (kc_digit((unsigned char)b[rb])) ++rb;
    if (!nz) {
        while (za < ra && a[za] == '0') ++za;
        while (zb < rb && b[zb] == '0') ++zb;
        a += za, b += zb, ra -= za, rb -= zb;
    }
    if (ra != rb) return ra < rb ? -1 : 1;
    for (i = 0; i < ra; ++i)
        if (a[i] != b[i]) return a[i] < b[i] ? -1 : 1;
    return 0;
}

int cc_key_cmp(const char *a, const char *b) {
    const char *a0 = a;
    for (;;) {
        unsigned ca, cb;
        while ((ca = (unsigned char)*a) == (cb = (unsigned char)*b)) {
            if (!ca) return 0;
            ++a, ++b;
        }
        if ((kc_digit(ca) || kc_digit(cb)) &&
            ((kc_digit(ca) && kc_digit(cb)) || (a > a0 && kc_digit((unsigned char)a[-1])))) {
            int d = kc_runs(a, b, a0);
            if (d) return d;
            /* equal values ("007", "7"): go on after each run */
            while (a > a0 && kc_digit((unsigned char)a[-1])) --a, --b;
            while (kc_digit((unsigned char)*a)) ++a;
            while (kc_digit((unsigned char)*b)) ++b;
            a0 = a;
            continue;
        }
        if (!ca || !cb) return (ca != 0) - (cb != 0);
        ca = (unsigned)fold((int)ca), cb = (unsigned)fold((int)cb);
        if (ca == cb) {
            ++a, ++b;
            continue;
        }
        if (ca - 'a' < 26 && cb - 'a' < 26) return ca < cb ? -1 : 1;
        {
            int ra = kc_class(ca), rb = kc_class(cb);
            if (ra != rb) return ra < rb ? -1 : 1;
            return ca < cb ? -1 : 1;
        }
    }
}

/* The order of both lists on raw names (the Artist order's name, the podcast and country lists): no pinyin, kana or
 * base-letter initials (see cc_name_keys, whose copies these small lists would not repay); every non-ASCII character is a symbol (see kc_class), so those names lead the list, under "#". */
int cc_name_cmp(const char *a, const char *b) { return cc_key_cmp(so_name(a), so_name(b)); }
const char *cc_name_key(const char *s) { return so_name(s); }

/* The Hepburn syllable of each kana, three bytes padded with spaces: hiragana U+3041..U+3096 (a small kana as the large one; っ T);
 * katakana U+30A1..U+30F6 is the same table (hiragana + 0x60), then U+30F7..U+30FA (ヷ..ヺ). The prolonged mark ー, the iteration marks and the
 * voicing marks have none. Hepburn: し SHI, ち CHI, つ TSU, ふ FU, じ ぢ JI, づ ZU, を O, ゐ I, ゑ E. */
static const char kc_kana[] = "A  A  I  I  U  U  E  E  O  O  "
                              "KA GA KI GI KU GU KE GE KO GO "
                              "SA ZA SHIJI SU ZU SE ZE SO ZO "
                              "TA DA CHIJI T  TSUZU TE DE TO DO "
                              "NA NI NU NE NO "
                              "HA BA PA HI BI PI FU BU PU HE BE PE HO BO PO "
                              "MA MI MU ME MO "
                              "YA YA YU YU YO YO "
                              "RA RI RU RE RO "
                              "WA WA I  E  O  N  "
                              "VU KA KE "
                              "VA VI VE VO ";
#define KC_TSU 34 /* っ */
#define KC_YA 66 /* ゃ, ゅ + 2, ょ + 4 */

/* The kana at s (3 bytes) as its place in kc_kana, else -1 (a string's end too). */
static int kc_kana_at(const unsigned char *s) {
    unsigned cp;
    if (s[0] != 0xe3 || (s[1] & 0xc0) != 0x80 || (s[2] & 0xc0) != 0x80) return -1;
    cp = (unsigned)(s[1] & 0x3f) << 6 | (s[2] & 0x3f); /* the code point - 0x3000 */
    if (cp >= 0x41 && cp <= 0x96) return (int)cp - 0x41;
    return cp >= 0xa1 && cp <= 0xfa ? (int)cp - 0xa1 : -1;
}

/* A run of kana from *ps as romaji at o (never more bytes than it reads); *ps moves past it, the end of the text is returned. Hepburn, for an order close to the reading's: a small ya / yu / yo
 * joins the syllable before it (きゃ KYA, しゃ SHA), a small vowel replaces its vowel (ファ FA, ティ TI), っ doubles the consonant after it (T before CH), ー adds nothing. The first letter is always
 * kc_initial's, so a name's section and its place agree. */
static char *kc_romaji(char *o, const unsigned char **ps) {
    const unsigned char *s = *ps;
    int k, prev = -1; /* the syllable just written, when a small kana can join it */
    for (;; s += 3) {
        const char *y;
        unsigned n;
        if ((k = kc_kana_at(s)) < 0) {
            if (s != *ps && s[0] == 0xe3 && s[1] == 0x83 && s[2] == 0xbc) continue; /* ー */
            break;
        }
        y = kc_kana + 3 * k, n = y[1] == ' ' ? 1 : y[2] == ' ' ? 2 : 3;
        if (k == KC_TSU) {
            int next = s != *ps ? kc_kana_at(s + 3) : -1;
            *o++ = next < 0 || kc_kana[3 * next] == 'C' ? 'T' : kc_kana[3 * next];
            prev = -1;
        } else if (prev >= 0 && k < 10 && !(k & 1)) {
            o[-1] = y[0], prev = -1;
        } else if (prev >= 0 && o[-1] == 'I' && (k == KC_YA || k == KC_YA + 2 || k == KC_YA + 4)) {
            if (kc_kana[3 * prev + 2] != ' ' || o[-2] == 'J')
                --o; /* SHI, CHI, JI */
            else
                o[-1] = 'Y';
            *o++ = y[1], prev = -1;
        } else {
            memcpy(o, y, n);
            o += n, prev = n > 1 ? k : -1;
        }
    }
    *ps = s;
    return o;
}

/* The base letter (lower case) of each Latin-1 Supplement and Latin Extended-A letter, U+00C0..U+017F, one byte per code point, ' ' = none
 * (the symbols x and / at U+00D7 and U+00F7): from the Unicode decomposition (Ó O, ç c), and by hand for a letter with none: ß s, æ Æ a,
 * œ Œ o, ø Ø o, ð Ð d, þ Þ t, ł Ł l, đ Đ d, ı i, ħ h, ŧ t, ŋ n, ĸ k, ĳ Ĳ i, ŀ Ŀ l, ŉ n, ſ s. */
static const char kc_latin[] = "aaaaaaaceeeeiiii"
                               "dnooooo ouuuuyts"
                               "aaaaaaaceeeeiiii"
                               "dnooooo ouuuuyty"
                               "aaaaaaccccccccdd"
                               "ddeeeeeeeeeegggg"
                               "gggghhhhiiiiiiii"
                               "iiiijjkkklllllll"
                               "lllnnnnnnnnnoooo"
                               "oooorrrrrrssssss"
                               "ssttttttuuuuuuuu"
                               "uuuuwwyyyzzzzzzs";

/* The initial of the character at s: a kana's romaji letter (3 bytes, U+3041..U+30FA), a CJK character's (3 bytes, U+4E00..U+9FFF: E4..E9)
 * pinyin initial as stock's utf8_to_pinyin gives it (it appends to a zeroed buffer: nothing for a character outside U+4E00..U+9FA5), or
 * a Latin letter with a mark's base letter (2 bytes, C3..C5, kc_latin); else 0. *len is the bytes the character takes. */
static int kc_initial(const unsigned char *s, unsigned *len) {
    char in[4], out[4] = {0, 0, 0, 0};
    if (s[0] >= 0xc3 && s[0] <= 0xc5) {
        unsigned cp;
        int c;
        if ((s[1] & 0xc0) != 0x80) return 0;
        cp = (unsigned)(s[0] & 0x1f) << 6 | (s[1] & 0x3f); /* the code point */
        c = cp >= 0xc0 && cp <= 0x17f ? kc_latin[cp - 0xc0] : ' ';
        return c == ' ' ? 0 : (*len = 2, c);
    }
    if (s[0] < 0xe3 || s[0] > 0xe9 || (s[1] & 0xc0) != 0x80 || (s[2] & 0xc0) != 0x80) return 0;
    *len = 3;
    if (s[0] == 0xe3) {
        int k = kc_kana_at(s);
        return k >= 0 ? kc_kana[3 * k] : 0;
    }
    in[0] = (char)s[0], in[1] = (char)s[1], in[2] = (char)s[2], in[3] = 0;
    utf8_to_pinyin(in, out);
    return (unsigned char)out[0];
}

int cc_name_initial(const char *name) {
    const unsigned char *s = (const unsigned char *)so_name(name);
    unsigned len;
    int c = kc_initial(s, &len);
    return c ? c : *s;
}

/* The keys of n names: key[i] is name(ctx, i) without white space and "The ", the text cc_key_cmp compares. A name with a kana, CJK or
 * accented Latin character has its own copy in which a run of kana is its romaji (kc_romaji) and each other such character its initial (kc_initial: pinyin for CJK, the base letter
 * for an accented one, 2 bytes to 1; at most 3 letters for a kana's 3 bytes, so a copy never grows; other bytes as they
 * are, a character with no initial being a symbol to cc_key_cmp, so a name in another script leads the list under "#"); every other key
 * points into the name. One block (the pointers, then the copies), free()d by
 * the caller; NULL when n is 0 or there is no memory (the caller keeps the stock order). */
const char **cc_name_keys(unsigned n, const char *(*name)(const void *, unsigned), const void *ctx) {
    unsigned i, pool = 0;
    const char **key;
    char *p;
    if (!n) return (const char **)0;
    for (i = 0; i < n; ++i) {
        const unsigned char *s = (const unsigned char *)so_name(name(ctx, i)), *e = s;
        while (*e && !(*e >= 0xc3 && *e <= 0xc5) && !(*e >= 0xe3 && *e <= 0xe9)) ++e;
        if (!*e) continue;
        while (*e) ++e;
        pool += (unsigned)(e - s) + 1;
    }
    key = calloc(1, n * sizeof *key + pool);
    if (!key) return (const char **)0;
    p = (char *)(key + n);
    for (i = 0; i < n; ++i) {
        const char *s = so_name(name(ctx, i)), *t = "";
        if (pool) /* else no name has a CJK lead byte: no second scan */
            for (t = s; *t && !((unsigned char)*t >= 0xc3 && (unsigned char)*t <= 0xc5) &&
                        !((unsigned char)*t >= 0xe3 && (unsigned char)*t <= 0xe9);
                 ++t) {
            }
        key[i] = s;
        if (*t) {
            char *o = p;
            for (; *s;) {
                int c;
                unsigned len = 0;
                const unsigned char *u = (const unsigned char *)s;
                if (kc_kana_at(u) >= 0)
                    o = kc_romaji(o, &u), s = (const char *)u;
                else if ((c = kc_initial((const unsigned char *)s, &len)))
                    *o++ = (char)c, s += len;
                else
                    *o++ = *s++;
            }
            *o++ = 0;
            key[i] = p, p = o;
        }
    }
    return key;
}

/* Heapsort of v[0..n) by cmp, which must be total (ties broken by the row numbers in v, so equal names keep the stock
 * order). No libc callback into the payload; no memory. */
static int (*so_less)(unsigned, unsigned) __attribute__((section(".scratch")));

static void so_sift(unsigned *v, unsigned i, unsigned n) {
    for (;;) {
        unsigned c = 2 * i + 1, t;
        if (c >= n) return;
        if (c + 1 < n && so_less(v[c], v[c + 1]) < 0) ++c;
        if (so_less(v[i], v[c]) >= 0) return;
        t = v[i], v[i] = v[c], v[c] = t;
        i = c;
    }
}

void cc_heapsort(unsigned *v, unsigned n, int (*cmp)(unsigned, unsigned)) {
    unsigned i, t;
    so_less = cmp;
    for (i = n / 2; i-- > 0;) so_sift(v, i, n);
    for (i = n; i-- > 1;) {
        t = v[0], v[0] = v[i], v[i] = t;
        so_sift(v, 0, i);
    }
}

static void **so_rec __attribute__((section(".scratch"))); /* the rows being sorted, by stock number */
static const char **so_key __attribute__((section(".scratch"))); /* their keys: artist 2 * i, album title 2 * i + 1 */
static int so_rev __attribute__((section(
    ".scratch"))); /* 1: the order's other direction (Z-A, oldest first); the special rows stay last either way */

static int so_src __attribute__((section(
    ".scratch"))); /* 1: a library source's records (their REC_ID is a negative hash: only -1 and -2 are special rows) */

static int so_last(unsigned i) {
    int id = I(so_rec[i], REC_ID);
    return so_src ? id == -1 || id == -2 : id < 0;
}

static int so_cmp(unsigned a, unsigned b) {
    int ua = so_last(a), ub = so_last(b), d; /* "Unknown Album" (-1) and a scoped page's All songs row (-2) last */
    if (ua != ub) return ua - ub;
    d = cc_key_cmp(so_key[2 * a], so_key[2 * b]);
    if (!d) d = cc_key_cmp(so_key[2 * a + 1], so_key[2 * b + 1]);
    return d ? (so_rev ? -d : d) : a < b ? -1 : a > b;
}

/* The title order's fallback when there are no keys: the stock order, as it is or backwards (Z-A). */
static int so_title_cmp(unsigned a, unsigned b) {
    int ua = so_last(a), ub = so_last(b);
    if (ua != ub) return ua - ub;
    return (a < b) != (so_rev != 0) ? -1 : 1;
}

/* The Title order: the album titles' keys (one per row, so_key[i]) as the Artist order compares names; ties keep the stock order. */
static int so_tkey_cmp(unsigned a, unsigned b) {
    int ua = so_last(a), ub = so_last(b), d;
    if (ua != ub) return ua - ub;
    d = cc_key_cmp(so_key[a], so_key[b]);
    return d ? (so_rev ? -d : d) : a < b ? -1 : a > b;
}

/* The key texts of the albums being sorted: even i the artist of row i / 2, odd i its title; the library's by their sort tags when Use Sort Tags is on (patch/sorttags.c). */
static const char *so_text(const void *ctx, unsigned i) {
    void *r = ((void *const *)ctx)[i / 2];
    const char *s = cc_str(r, i & 1 ? REC_ALBUM : REC_ARTIST);
    return so_src ? s : i & 1 ? st_album(s) : st_person(s);
}

/* The album titles being sorted: i the title of row i. */
static const char *so_title(const void *ctx, unsigned i) {
    const char *s = cc_str(((void *const *)ctx)[i], REC_ALBUM);
    return so_src ? s : st_album(s);
}

/* One-off: the retired Settings > Library > Album Order file. When ALBUMS_SORT_FILE is missing its meaning moves there ("0" Title, anything else Artist), then
 * the old file (and its .tmp) is deleted, whether or not that write worked (a failed write leaves the default, Artist). Nothing else reads it. */
static void sort_migrate(void) {
    if (access(OLD_ORDER_FILE, F_OK)) return;
    if (access(ALBUMS_SORT_FILE, F_OK))
        home_write_atomic(ALBUMS_SORT_FILE, set_read(OLD_ORDER_FILE, '1') == '0' ? "0\n" : "1\n");
    unlink(OLD_ORDER_FILE), unlink(OLD_ORDER_FILE ".tmp");
}

/* The album order (the Albums page's "..." card, ALBUMS_SORT_FILE): one character, 0 Title (our name keys, as Artist), 1 Artist, 2 Recently Added, 3 Year, or a, b, c, d for the same order in its other
 * direction (Z-A, Oldest First). A missing or invalid file is Artist, not reversed. */
static int sort_char(void) {
    sort_migrate();
    return set_read(ALBUMS_SORT_FILE, 0);
}

/* the saved order and, in *rev, its direction: one read of the file */
static int sort_read(int *rev) {
    int c = sort_char();
    *rev = c >= 'a' && c <= 'a' + CC_SORT_MODES - 1;
    if (*rev) return c - 'a';
    return c >= '0' && c <= '0' + CC_SORT_MODES - 1 ? c - '0' : CC_SORT_ARTIST;
}

int cc_sort_mode(void) {
    int rev;
    return sort_read(&rev);
}

int cc_sort_both(int *rev) { return sort_read(rev); }

int cc_sort_rev(void) {
    int rev;
    sort_read(&rev);
    return rev;
}

int cc_sort_mode_set(int mode, int rev) {
    char s[3];
    if (mode < 0 || mode >= CC_SORT_MODES) return -1;
    s[0] = (char)((rev ? 'a' : '0') + mode), s[1] = '\n', s[2] = 0;
    return home_write_atomic(ALBUMS_SORT_FILE, s) == 0 ? mode : -1;
}

/* Recently Added and Year need the songs: per album row (stock number) the rank of its newest song (the position of its first track in the full
 * `time_create desc` query, stock's sort_flag 3, put back at once) and the earliest year tag among its tracks (1000..2999; 0 none). A song finds its album
 * by name (ASCII case-insensitive, as getAllAlbum groups) in a copy of the rows ordered by name, a binary search each. */
#define SO_SORT_TIME_DESC 3
#define SO_NONE 0xffffffffu
static unsigned *so_rank __attribute__((section(".scratch"))), *so_year __attribute__((section(".scratch")));

static int so_name_cmp(unsigned a, unsigned b) {
    int d = cc_nocase(cc_str(so_rec[a], REC_ALBUM), cc_str(so_rec[b], REC_ALBUM));
    return d ? d : a < b ? -1 : a > b;
}

static int so_recent_cmp(unsigned a, unsigned b) {
    int ua = so_last(a), ub = so_last(b);
    if (ua != ub) return ua - ub;
    if (so_rank[a] != so_rank[b]) {
        int d = so_rank[a] < so_rank[b] ? -1 : 1;
        return so_rev && so_rank[a] != SO_NONE && so_rank[b] != SO_NONE ? -d
                                                                        : d; /* (an album with no song stays last) */
    }
    return a < b ? -1 : a > b;
}

/* newest year first (oldest first reversed), albums without one after them, then the stock (title) order */
static int so_year_cmp(unsigned a, unsigned b) {
    int ua = so_last(a), ub = so_last(b);
    if (ua != ub) return ua - ub;
    if (so_year[a] != so_year[b]) {
        if (so_rev && so_year[a] && so_year[b]) return so_year[a] < so_year[b] ? -1 : 1;
        return !so_year[b] || (so_year[a] && so_year[a] > so_year[b]) ? -1 : 1;
    }
    return a < b ? -1 : a > b;
}

/* Each song of `songs` finds its album among the m rows idx (so_rec's, ordered by name) and sets that row's rank (the song's position, the first only) and year (the earliest). */
static void so_scan(void *songs, const unsigned *idx, unsigned m) {
    unsigned i, lo, hi;
    for (i = 0; i < deque_size(songs); ++i) {
        void *r = deque_at(songs, i);
        const char *album = cc_str(r, REC_ALBUM);
        int y = I(r, REC_YEAR);
        lo = 0, hi = m;
        if (!*album) continue;
        while (lo < hi) { /* the first of the rows ordered by name that is not before the song's album */
            unsigned mid = (lo + hi) / 2;
            if (cc_nocase(cc_str(so_rec[idx[mid]], REC_ALBUM), album) < 0)
                lo = mid + 1;
            else
                hi = mid;
        }
        if (lo < m && !cc_nocase(cc_str(so_rec[idx[lo]], REC_ALBUM), album)) {
            unsigned k = idx[lo];
            if (so_rank[k] == SO_NONE) so_rank[k] = i;
            if (y >= 1000 && y <= 2999 && (!so_year[k] || (unsigned)y < so_year[k])) so_year[k] = (unsigned)y;
        }
    }
}

/* Compact per-DB cache of (album folded 64-bit hash -> newest song rank, earliest valid year) so switching to or
 * reopening Year / Recently Added skips re-scanning the entire songtable while database.db is unchanged. */
#define SO_CACHE_CAP_MAX 32768u

typedef struct {
    unsigned h1, h2;
    unsigned rank;
    unsigned short year, pad;
} so_stat_e;

static struct {
    unsigned db[LIB_DB_SIG];
    unsigned n;
    int valid;
    so_stat_e *e;
} so_cache __attribute__((section(".scratch")));

static void so_album_hash(const char *s, unsigned *h1, unsigned *h2) {
    unsigned a = FNV_SEED, b = 0x9e3779b9u, len = 0;
    for (; *s; ++s, ++len) {
        unsigned c = (unsigned)fold((unsigned char)*s);
        a = (a ^ c) * FNV_PRIME;
        b = (b ^ c) * 2246822519u;
    }
    b ^= len * 3266489917u;
    *h1 = a | !a;
    *h2 = b;
}

static int so_stat_less(const so_stat_e *a, const so_stat_e *b) {
    return a->h1 != b->h1 ? a->h1 < b->h1 : a->h2 < b->h2;
}

static void so_cache_drop(void) {
    free(so_cache.e);
    so_cache.e = (so_stat_e *)0;
    so_cache.n = 0;
    so_cache.valid = 0;
}

static int so_cache_build(void *songs, const unsigned db[LIB_DB_SIG]) {
    static const unsigned gap[] = {1750, 701, 301, 132, 57, 23, 10, 4, 1};
    unsigned cap = 1024, used = 0, i, j, g, total = deque_size(songs);
    so_stat_e *tab = calloc(cap, sizeof *tab), *arr;
    if (!tab) return 0;
    for (i = 0; i < total; ++i) {
        void *r = deque_at(songs, i);
        const char *album = cc_str(r, REC_ALBUM);
        int y = I(r, REC_YEAR);
        unsigned h1, h2, mask, slot;
        if (!*album) continue;
        so_album_hash(album, &h1, &h2);
        mask = cap - 1;
        slot = h1 & mask;
        while (tab[slot].h1 && (tab[slot].h1 != h1 || tab[slot].h2 != h2)) slot = (slot + 1) & mask;
        if (!tab[slot].h1) {
            if (used * 2 >= cap) {
                if (cap >= SO_CACHE_CAP_MAX) {
                    free(tab);
                    return 0;
                }
                {
                    unsigned ncap = cap * 2, nmask = ncap - 1, k;
                    so_stat_e *ntab = calloc(ncap, sizeof *ntab);
                    if (!ntab) {
                        free(tab);
                        return 0;
                    }
                    for (k = 0; k < cap; ++k) {
                        if (!tab[k].h1) continue;
                        j = tab[k].h1 & nmask;
                        while (ntab[j].h1) j = (j + 1) & nmask;
                        ntab[j] = tab[k];
                    }
                    free(tab);
                    tab = ntab, cap = ncap, mask = nmask;
                    slot = h1 & mask;
                    while (tab[slot].h1) slot = (slot + 1) & mask;
                }
            }
            tab[slot].h1 = h1, tab[slot].h2 = h2, tab[slot].rank = i;
            tab[slot].year = y >= 1000 && y <= 2999 ? (unsigned short)y : 0;
            ++used;
        } else if (y >= 1000 && y <= 2999 && (!tab[slot].year || (unsigned)y < tab[slot].year)) {
            tab[slot].year = (unsigned short)y;
        }
    }
    arr = used ? calloc(used, sizeof *arr) : (so_stat_e *)0;
    if (used && !arr) {
        free(tab);
        return 0;
    }
    for (i = 0, j = 0; i < cap; ++i)
        if (tab[i].h1) arr[j++] = tab[i];
    free(tab);
    for (g = 0; g < sizeof gap / sizeof gap[0]; ++g)
        for (i = gap[g]; i < used; ++i) {
            so_stat_e x = arr[i];
            for (j = i; j >= gap[g] && so_stat_less(&x, &arr[j - gap[g]]); j -= gap[g]) arr[j] = arr[j - gap[g]];
            arr[j] = x;
        }
    so_cache_drop();
    so_cache.e = arr, so_cache.n = used, so_cache.valid = 1;
    memcpy(so_cache.db, db, sizeof so_cache.db);
    return 1;
}

static void so_cache_fill(unsigned n) {
    unsigned i;
    for (i = 0; i < n; ++i) {
        const char *album;
        unsigned h1, h2, lo = 0, hi = so_cache.n;
        so_rank[i] = SO_NONE, so_year[i] = 0;
        if (I(so_rec[i], REC_ID) < 0) continue;
        album = cc_str(so_rec[i], REC_ALBUM);
        if (!*album || !so_cache.n) continue;
        so_album_hash(album, &h1, &h2);
        while (lo < hi) {
            unsigned mid = (lo + hi) / 2;
            const so_stat_e *e = &so_cache.e[mid];
            if (e->h1 < h1 || (e->h1 == h1 && e->h2 < h2))
                lo = mid + 1;
            else
                hi = mid;
        }
        if (lo < so_cache.n && so_cache.e[lo].h1 == h1 && so_cache.e[lo].h2 == h2)
            so_rank[i] = so_cache.e[lo].rank, so_year[i] = so_cache.e[lo].year;
    }
}

/* rank / year of the n rows in so_rec; 0 when the query or the memory failed (nothing is changed then) */
static int so_stats(unsigned n) {
    unsigned db[LIB_DB_SIG];
    int have_db = lib_db_sig(db);
    unsigned *idx, m = 0, i;
    int flag, cls;
    void *songs;
    if (have_db && so_cache.valid && lib_db_same(db, so_cache.db)) {
        so_cache_fill(n);
        return 1;
    }
    if (so_cache.valid) so_cache_drop();
    flag = *(int *)SORT_FLAG, cls = *(int *)G_CLASS_TYPE;
    *(int *)SORT_FLAG = SO_SORT_TIME_DESC;
    songs = loadLocalClassList(CLASS_ALL_SONGS) > 0 ? *(void **)PDEQ_SHOWLIST : (void *)0;
    *(int *)SORT_FLAG = flag;
    *(int *)G_CLASS_TYPE = cls;
    if (!songs) return 0;
    if (have_db && so_cache_build(songs, db)) {
        so_cache_fill(n);
        deque_clear(songs);
        return 1;
    }
    idx = calloc(n, sizeof *idx);
    if (!idx) {
        deque_clear(songs);
        return 0;
    }
    for (i = 0; i < n; ++i) {
        so_rank[i] = SO_NONE, so_year[i] = 0;
        if (I(so_rec[i], REC_ID) >= 0) idx[m++] = i;
    }
    cc_heapsort(idx, m, so_name_cmp);
    so_scan(songs, idx, m);
    deque_clear(songs); /* (the whole song table, read for this scan alone: not left in *pdeq_showlist) */
    free(idx);
    return 1;
}

/* One artist's albums (the Albums page scoped to an artist): the earliest year tag (1000..2999) of each album's songs in `songs`, by the same rule as the Year order;
 * a heap array of one entry per row of `albums` (0: none, the All Songs row too), NULL when there is no memory. The rows must be one per album name (a stock album list). */
unsigned *cc_album_years(void *albums, void *songs) {
    unsigned n = albums ? deque_size(albums) : 0, m = 0, i;
    unsigned *idx, *year = calloc(n ? n : 1, sizeof *year);
    so_rec = calloc(n ? n : 1, sizeof *so_rec);
    idx = calloc(n ? n : 1, sizeof *idx);
    so_rank = calloc(n ? n : 1, sizeof *so_rank);
    so_year = year;
    if (year && so_rec && idx && so_rank) {
        for (i = 0; i < n; ++i) {
            so_rec[i] = deque_at(albums, i), so_rank[i] = SO_NONE;
            if (I(so_rec[i], REC_ID) >= 0) idx[m++] = i;
        }
        cc_heapsort(idx, m, so_name_cmp);
        if (songs) so_scan(songs, idx, m);
    } else {
        free(year);
        year = (unsigned *)0;
    }
    free(so_rec);
    free(idx);
    free(so_rank);
    so_rec = (void **)0, so_rank = so_year = (unsigned *)0;
    return year;
}

/* One artist's albums have one artist: the saved Artist order shows as Title there. */
int cc_scoped_sort(void) {
    int mode = cc_sort_mode();
    return mode == CC_SORT_ARTIST ? CC_SORT_TITLE : mode;
}

unsigned *cc_album_order(void *albums) {
    int rev, mode = sort_read(&rev);
    return cc_album_order_mode(albums, mode, rev);
}

/* A source's album records carry their own year and creation time (REC_YEAR, REC_TIME_CREATE: getAlbumList2): rank 0xfffffffe - created (newest first; none stays last) and the year tag (1000..2999; 0 none). */
static void so_rec_stats(unsigned n) {
    unsigned i;
    for (i = 0; i < n; ++i) {
        unsigned c = (unsigned)I(so_rec[i], REC_TIME_CREATE);
        int y = I(so_rec[i], REC_YEAR);
        so_rank[i] = c ? 0xfffffffeu - c : SO_NONE;
        so_year[i] = y >= 1000 && y <= 2999 ? (unsigned)y : 0;
    }
}

static unsigned *so_order(void *albums, int mode, int rev, int src, unsigned **ykeep) {
    unsigned n = albums ? deque_size(albums) : 0, i;
    unsigned *v;
    if (!n) return (unsigned *)0;
    so_rev = rev, so_src = src;
    if (!src && (mode == CC_SORT_ARTIST || mode == CC_SORT_TITLE)) st_begin();
    v = calloc(n, sizeof *v);
    so_rec = calloc(n, sizeof *so_rec);
    so_key = (const char **)0;
    so_rank = so_year = (unsigned *)0;
    if (v && so_rec) {
        for (i = 0; i < n; ++i) v[i] = i, so_rec[i] = deque_at(albums, i);
        if (mode == CC_SORT_ARTIST)
            so_key = cc_name_keys(2 * n, so_text, so_rec);
        else if (mode == CC_SORT_TITLE)
            so_key = cc_name_keys(n, so_title, so_rec);
        else {
            so_rank = calloc(n, sizeof *so_rank), so_year = calloc(n, sizeof *so_year);
            if (so_rank && so_year && (src ? (so_rec_stats(n), 1) : so_stats(n)))
                so_key = (const char **)so_rank; /* (only "it worked") */
        }
    }
    if (!v || !so_rec || (!so_key && mode != CC_SORT_TITLE)) {
        free(v);
        v = (unsigned *)0;
    } else
        cc_heapsort(v, n,
                    mode == CC_SORT_ARTIST   ? so_cmp
                    : mode == CC_SORT_TITLE  ? (so_key ? so_tkey_cmp : so_title_cmp) /* (no keys: the stock order) */
                    : mode == CC_SORT_RECENT ? so_recent_cmp
                                             : so_year_cmp);
    free(so_rec);
    if (mode == CC_SORT_ARTIST || mode == CC_SORT_TITLE) free((void *)so_key);
    free(so_rank);
    if (ykeep && v && mode == CC_SORT_YEAR && so_year)
        *ykeep = so_year; /* (the Year order's scan already read them) */
    else
        free(so_year);
    so_rec = (void **)0, so_key = (const char **)0, so_rank = so_year = (unsigned *)0;
    return v;
}

unsigned *cc_album_order_mode(void *albums, int mode, int rev) {
    return so_order(albums, mode, rev, 0, (unsigned **)0);
}
unsigned *cc_album_order_src(void *albums, int mode, int rev) { return so_order(albums, mode, rev, 1, (unsigned **)0); }
unsigned *cc_album_order_years(void *albums, int rev, unsigned **years) {
    *years = (unsigned *)0;
    return so_order(albums, CC_SORT_YEAR, rev, 0, years);
}

void *cc_row(void *albums, const unsigned *order, unsigned i) { return deque_at(albums, order ? order[i] : i); }

/* The track the player is on: the stock readers (get_playtimeandlength, the lock screen) take the position
 * mclGetPlayPos and the row of the play queue (a deque_t * at PLAY_QUEUE) at it; "queued" is 0 <= position < size. */
void *cc_playing(void) {
    int pos = mclGetPlayPos();
    void *queue = *(void **)PLAY_QUEUE;
    return pos >= 0 && queue && (unsigned)pos < deque_size(queue) ? deque_at(queue, (unsigned)pos) : (void *)0;
}

/* The cache builder (see covercache.h): the one worker thread of the app. Moved from Cover Flow unchanged in behaviour.
 *
 * The thread touches only: its own job array (built before it started), the volatile counters below, files under
 * ART_DIR, and the art calls (art_make: taglib_album_picture and our resize, with the two stock art functions as the fallback) under parse_cover_mutex, which is the lock every stock caller holds
 * (parse_albumcovertask_thd 0x4ddef8, parseplaycover_thd 0x4dfa30). It never touches a widget, a deque or the image manager. */
#define CC_STALL_MS 10000 /* a job that takes longer is taken to be hung */
#define MIN_FREE_MB 16 /* no new cache files below this much free space on the card */

#define CR_PATH 256 /* a path kept in a record: cut (on a character boundary) to this many bytes with the NUL */
#define CR_MAX 2400 /* a record: its fields stop at CR_SOFT, only the line ends and `end` use the rest */
#define CR_SOFT 2048

/* The image a job is working on (set under cb_mutex before pv_cover; path "" none). kind: 1 JPEG, 2 PNG; sof: the JPEG frame marker (0xc2 progressive). w = 0: size unknown (an embedded picture is not opened for diagnostics). */
typedef struct {
    unsigned w, h, kind, sof;
    char path[CR_PATH];
} img_t;

#define CC_ARTIST_JOB 1 /* job_t sec of an artist photo job (a cover job never sets it) */
#define CC_RECHECK_JOB 2 /* ... of the re-check of one artist: track holds the albums' first tracks, one per line */

typedef struct {
    char *track; /* the album's first track, copied so the thread never reads stock deques */
    unsigned
        key; /* 0: the one transient job (xf below), not a cache job (cc_build_add refuses key 0); CC_DURATIONS: the path's dur_key */
    unsigned size,
        sec; /* CC_DURATIONS: the file's size when queued, and its measured seconds (written by the worker before done advances). An artist photo job (patch/artistphoto.c; key the artist key): sec 1, size 1 = check it again even if it has a result */
} job_t;

/* The one transient extraction a set may hold instead of cache jobs (cc_build_add_file): where it writes and how big. Set before the worker starts, read only by it. */
static struct {
    char dst[80];
    unsigned px;
} xf __attribute__((section(".scratch")));

static struct {
    job_t *jobs;
    unsigned cap;
    unsigned long thread;
    int mode, running;
    volatile int done, total, cancelled;
    volatile int exited; /* the worker's last act: join it now and it returns at once */
    int orphan; /* stopped while the worker was still inside a job: it keeps the set (jobs, tracks, xf) until it has exited */
    int seen; /* done when last looked at, and the time_now_ms it last moved (build_watch) */
    unsigned at;
    volatile int
        stalled; /* build_watch gave up on the set (kept after it is freed, until the next open: cc_build_stalled) */
    unsigned cur,
        orphan_at; /* the card job's key, and whether art_begin has written its .inflight (began); when the worker was orphaned */
    volatile int began;
    volatile unsigned seq,
        claimed; /* the job sequence (started under cb_mutex); the key build_watch gave up on (read by the worker to undo its .bad on a late success) */
    unsigned seen_seq; /* seq when build_watch last looked */
    int phase; /* where the current card job's progress is (PH_*, the "phase:" of a .bad); set and read under cb_mutex, reset when a job starts */
    img_t img; /* its image (same rules) */
    volatile int
        truncated; /* cc_build_near_step could not queue an album (the set was full, or no memory): cc_build_truncated, kept like stalled */
    volatile int missed; /* cc_build_missed, kept like stalled */
} cb __attribute__((section(".scratch")));

/* Ours, zero-filled like stock's parse_cover_mutex (a default mutex): serialises a job's start (cur, began, seq) with build_watch's claim of a stalled job. Never held over extraction or file I/O. */
static unsigned cb_mutex[8] __attribute__((section(".scratch"), aligned(8)));

/* ---- The text records of ART_DIR: .inflight (header, key, build, track, end) and the .bad of a job that hung or died twice (header, key, build, result, phase, track, image if known, end). One line per field: `\` and
 * newline in a path are written as `\\` and `\n`, any other control byte as `\xNN`. A record without its `end` line was cut short. The phase says where progress stopped, not that a file is corrupt. docs/modules/coverflow.md. */
enum { PH_NONE, PH_EMB_TAGS, PH_EMB_SHRINK, PH_EMB_STOCK, PH_FOLDER_SCAN, PH_FOLDER_SHRINK, PH_FOLDER_STOCK };
static const char *const ph_name[] = {
    "unknown",          "embedded art, reading tags", "embedded art, shrinking", "embedded art, stock fallback",
    "folder, scanning", "folder image, shrinking",    "folder, stock fallback"};

typedef struct {
    char b[CR_MAX];
    unsigned n;
} rec_t;

/* What a .bad says about a job. pre: track is already escaped (read back from an .inflight). */
typedef struct {
    unsigned key, phase, pre;
    img_t img;
    char track[CR_MAX / 2];
} snap_t;

static void r_put(rec_t *r, const char *s) {
    for (; *s && r->n < CR_SOFT; ++s) r->b[r->n++] = *s;
}

static void r_nl(rec_t *r) { r->b[r->n++] = '\n'; } /* (at most 10 lines: CR_MAX - CR_SOFT is room enough) */

/* s as one line: `\`, newline and the other control bytes escaped; bytes from 0x80 as they are (UTF-8). */
static void r_esc(rec_t *r, const char *s) {
    static const char hex[] = "0123456789abcdef";
    for (; *s && r->n + 4 < CR_SOFT; ++s) {
        unsigned c = (unsigned char)*s;
        if (c == '\\' || c == '\n') {
            r->b[r->n++] = '\\', r->b[r->n++] = c == '\n' ? 'n' : '\\';
        } else if (c < 32 || c == 127) {
            r->b[r->n++] = '\\', r->b[r->n++] = 'x', r->b[r->n++] = hex[c >> 4], r->b[r->n++] = hex[c & 15];
        } else
            r->b[r->n++] = (char)c;
    }
}

/* s, already escaped (an .inflight's track line), to its end of line: a control byte, which no record of ours holds, becomes '?'. */
static void r_pre(rec_t *r, const char *s) {
    for (; *s && *s != '\n' && r->n < CR_SOFT; ++s) r->b[r->n++] = (unsigned char)*s < 32 || *s == 127 ? '?' : *s;
}

static void r_num(rec_t *r, unsigned v, unsigned base, unsigned width) {
    char t[10];
    unsigned i = 0;
    do t[i++] = "0123456789abcdef"[v % base], v /= base;
    while (i < width || v);
    while (i && r->n < CR_SOFT) r->b[r->n++] = t[--i];
}

static void r_head(rec_t *r, unsigned key) {
    r_put(r, "m1plus cover 1\nkey: "), r_num(r, key, 16, 8);
    r_put(r, "\nbuild: "), r_esc(r, M1PLUS_TAG), r_nl(r);
}

static void r_end(rec_t *r) { /* (the room above CR_SOFT) */ memcpy(r->b + r->n, "end\n", 4), r->n += 4; }

/* Up to n - 1 bytes of s, cut before a UTF-8 sequence the limit would split. */
static void cp_str(char *d, unsigned n, const char *s) {
    unsigned i = 0;
    while (s[i] && i < n - 1) d[i] = s[i], ++i;
    if (s[i])
        while (i && ((unsigned char)s[i] & 0xc0) == 0x80) --i;
    d[i] = 0;
}

static int r_write(const char *path, const rec_t *r) {
    void *f = fopen(path, "w");
    int ok;
    if (!f) return 0;
    ok = fwrite(r->b, r->n, 1, f) == 1;
    fclose(f);
    return ok;
}

static void r_bad(rec_t *r, const snap_t *s, const char *result) {
    r->n = 0, r_head(r, s->key);
    r_put(r, "result: "), r_put(r, result), r_put(r, "\nphase: "), r_put(r, ph_name[s->phase]);
    r_put(r, "\ntrack: "), s->pre ? r_pre(r, s->track) : r_esc(r, s->track), r_nl(r);
    if (s->img.path[0]) {
        r_put(r, "image: "), r_esc(r, s->img.path);
        if (s->img.w) r_put(r, " "), r_num(r, s->img.w, 10, 1), r_put(r, "x"), r_num(r, s->img.h, 10, 1);
        if (s->img.kind) r_put(r, s->img.kind == 1 ? " jpeg" : " png");
        if (s->img.kind == 1 && s->img.sof) r_put(r, s->img.sof == 0xc2 ? " progressive" : " baseline");
        r_nl(r);
    }
    r_end(r);
}

/* The phase (and, when img is not NULL, the image: "" clears it) of the card job in flight, for the watchdog. */
static void at(int phase, const char *img, unsigned w, unsigned h, unsigned kind, unsigned sof) {
    pthread_mutex_lock(cb_mutex);
    cb.phase = phase;
    if (img)
        cb.img.w = w, cb.img.h = h, cb.img.kind = kind, cb.img.sof = sof, cp_str(cb.img.path, sizeof cb.img.path, img);
    pthread_mutex_unlock(cb_mutex);
}

/* Whether dir's file system has MIN_FREE_MB free. */
static int card_space(const char *dir) {
    unsigned kb;
    return m1_free_kb(dir, &kb) && kb >= MIN_FREE_MB << 10;
}

/* ---- The extraction: stock's two art calls, with the resize replaced. Stock's calls run under parse_cover_mutex (the whole call, as stock's do: /tmp/.tmp_picture is shared with the
 * stock threads); of ours only taglib_album_picture does, and our resize runs outside it on a private copy. Any failure of ours hands the same album to the stock call, so a cover is never lost; a picture smaller than the size (stock copies it, or encodes it again as it is)
 * and an interlaced PNG are stock's too. docs/modules/covercache.md "Cover resampling". */
#define TAG_TMP \
    "/tmp/.tmp_picture" /* where libtag_c's save_picturefile writes the embedded picture; toolsGetAlbumCover reads and removes it (the string at 0x75c4c4, pinned) */
#define TAG_LIMIT_A \
    0x100000 /* taglib_album_picture's last two arguments, as toolsGetAlbumCover passes them (0x5eed4c, 0x5eed58) */
#define TAG_LIMIT_B 0x600000
#define TAG_COPY \
    "/tmp/.m1plus_art" /* the embedded picture moved out of TAG_TMP while the lock is held, shrunk after it is released */

#define INFLIGHT \
    ART_DIR \
    "/.inflight" /* the text record (r_head, track, end) of the album being extracted: left behind, the run died or hung on it */

/* The start of a job's extraction. The first time for a card job .inflight is written, and only then `began` is set under cb_mutex, so a claim (which needs `began`) always finds the journal
 * and unlinks it. 0 if the set was cancelled. */
static int art_begin(int phase, const char *track) {
    int first = cb.cur && !cb.began && !cb.cancelled;
    if (first) {
        unsigned key = cb.cur;
        rec_t r;
        r.n = 0, r_head(&r, key);
        r_put(&r, "track: "), r_esc(&r, track), r_nl(&r), r_end(&r);
        r_write(INFLIGHT, &r);
    }
    pthread_mutex_lock(cb_mutex);
    if (cb.cancelled) { /* (also claimed while this job waited) */
        pthread_mutex_unlock(cb_mutex);
        if (first) unlink(INFLIGHT);
        return 0;
    }
    if (first) cb.began = 1;
    cb.phase = phase;
    pthread_mutex_unlock(cb_mutex);
    return 1;
}

/* parse_cover_mutex, then art_begin under it: an album that only waited for the lock is not to blame. 0: cancelled, the lock not held. */
static int art_lock(int phase, const char *track) {
    pthread_mutex_lock((void *)PARSE_COVER_MUTEX);
    if (art_begin(phase, track)) return 1;
    pthread_mutex_unlock((void *)PARSE_COVER_MUTEX);
    return 0;
}

/* The FLAC file had no picture for us and taglib is asked: the job is as if it had not begun, so one that only waits
 * for parse_cover_mutex is not blamed (art_lock begins it again). */
static void art_unbegin(void) {
    int was;
    pthread_mutex_lock(cb_mutex);
    was = cb.cur && cb.began && !cb.cancelled;
    if (was) cb.began = 0, cb.phase = PH_NONE;
    pthread_mutex_unlock(cb_mutex);
    if (was) unlink(INFLIGHT);
}

/* An embedded picture. */
typedef struct {
    unsigned off, len; /* its bytes in the FLAC file */
    unsigned w, h, sof;
    int kind; /* 1 JPEG, 2 PNG */
    int rank; /* flac_rank */
    int icon; /* a FLAC file icon */
    int first; /* the file's first picture, the one stock takes */
} art_pic_t;

static unsigned pic_side(const art_pic_t *p) { return p->w > p->h ? p->w : p->h; }

#define FLAC_MAX_AT 0x70000000u /* no metadata block is looked for past this offset */

static unsigned flac_be32(const unsigned char *b) {
    return (unsigned)b[0] << 24 | (unsigned)b[1] << 16 | (unsigned)b[2] << 8 | b[3];
}

int cc_flac_path(const char *path) {
    const char *dot = (const char *)0;
    for (; *path; ++path)
        if (*path == '.') dot = path;
    return dot && !cc_nocase(dot, ".flac");
}

static int flac_read(void *f, unsigned off, void *buf, unsigned n) {
    return !fseek(f, (long)off, 0) && fread(buf, 1, n, f) == n;
}

/* Which picture is the album's cover: the Front Cover (3), then Other (0, what most taggers write), then any other
 * type, then a file icon (1, 2). A Front Cover under ART_SIZE gives way to a larger Other, never to a back cover, a
 * booklet page or a photo of the artist. */
static int flac_rank(unsigned type, int decent) {
    if (type == 3) return decent ? 5 : 3;
    if (type == 0) return decent ? 4 : 2;
    return type != 1 && type != 2;
}

static int flac_better(const art_pic_t *a, const art_pic_t *b) {
    if (a->rank != b->rank) return a->rank > b->rank;
    if (pic_side(a) != pic_side(b)) return pic_side(a) > pic_side(b);
    return (unsigned long long)a->w * a->h > (unsigned long long)b->w * b->h;
}

/* The offset of "fLaC", after an ID3v2 tag if there is one. 0 if this is not a FLAC file. */
static int flac_start(void *f, unsigned *at) {
    unsigned char h[10];
    unsigned n = (unsigned)fread(h, 1, sizeof h, f);
    *at = 0;
    if (n < 4) return 0;
    if (n == sizeof h && h[0] == 'I' && h[1] == 'D' && h[2] == '3' && h[3] < 0xff && h[4] < 0xff &&
        !((h[6] | h[7] | h[8] | h[9]) & 0x80)) {
        *at = 10u + ((unsigned)h[6] << 21 | (unsigned)h[7] << 14 | (unsigned)h[8] << 7 | h[9]) +
              ((h[5] & 0x10) ? 10u : 0u);
        if (!flac_read(f, *at, h, 4)) return 0;
    }
    return h[0] == 'f' && h[1] == 'L' && h[2] == 'a' && h[3] == 'C';
}

/* The PICTURE block whose body is the bytes p..end. 1 if it can be the cover, PV_REFUSED if only its size forbids it, else 0. */
static int flac_picture(void *f, unsigned p, unsigned end, art_pic_t *pic) {
    unsigned char h[20];
    unsigned type, n;
    if (end - p < 8 || !flac_read(f, p, h, 8)) return 0;
    type = flac_be32(h), n = flac_be32(h + 4), p += 8; /* the MIME type */
    if (n > end - p) return 0;
    p += n;
    if (end - p < 4 || !flac_read(f, p, h, 4)) return 0;
    n = flac_be32(h), p += 4; /* the description */
    if (n > end - p) return 0;
    p += n;
    if (end - p < 20 || !flac_read(f, p, h, 20)) return 0;
    n = flac_be32(h + 16), p += 20; /* the picture (the size fields before it are often wrong) */
    if (n > end - p) return 0;
    pic->off = p, pic->len = n;
    pic->kind = pc_pic_info_at(f, p, n, &pic->w, &pic->h, &pic->sof);
    if (!pic->w || !pic->h) return 0;
    if (pic->kind == 1 && pic->sof != 0xc0 && pic->sof != 0xc1 && pic->sof != 0xc2) return 0;
    if (n > (pic->kind == 1 ? TAG_LIMIT_B : TAG_LIMIT_A)) return 0;
    if (pic->sof == 0xc2 && (pic->w > 8192 || pic->h > 8192 || pic->w * pic->h > PV_COVER_PROGRESSIVE_PX))
        return PV_REFUSED;
    pic->icon = type == 1 || type == 2;
    pic->rank = flac_rank(type, pic_side(pic) >= ART_SIZE);
    return 1;
}

/* The best picture of every FLAC METADATA_BLOCK_PICTURE (type 6), by flac_better. Stock's taglib_album_picture only reads
 * pictureList().front() regardless of type or size. 1: found. -1: every block was read and none is a picture
 * (FLAC::File::pictureList has the same blocks). -2: none usable, at least one was refused for its size (PV_REFUSED).
 * 0: taglib may know. */
static int flac_scan_ex(const char *track, art_pic_t *best, int check_cancel) {
    unsigned char h[4];
    unsigned start, at, end;
    int blocks = 0, last = 0, any = 0, n = 0, found = 0, refused = 0;
    void *f = fopen(track, "rb");
    if (!f) return 0;
    if (!flac_start(f, &start)) {
        fclose(f);
        return 0;
    }
    for (at = start + 4; !last && blocks++ < 256 && at <= FLAC_MAX_AT && (!check_cancel || !cb.cancelled); at = end) {
        art_pic_t pic;
        int r;
        if (!flac_read(f, at, h, 4)) break;
        at += 4, end = at + ((unsigned)h[1] << 16 | (unsigned)h[2] << 8 | h[3]);
        if (end > FLAC_MAX_AT) break;
        last = h[0] >> 7;
        if ((h[0] & 0x7f) != 6) continue;
        any = 1;
        if (end - at < 32) continue; /* (taglib drops it too) */
        r = flac_picture(f, at, end, &pic);
        pic.first = !n++;
        if (r == PV_REFUSED) refused = 1;
        if (r == 1 && (!found || flac_better(&pic, best))) *best = pic, found = 1;
    }
    fclose(f);
    if (found) return 1;
    if (refused) return -2;
    return last && !any && !start ? -1 : 0;
}

/* flac_scan_ex as a job that has begun before the file is opened, so a read that hangs is recorded. It stays begun unless
 * taglib is asked next, which waits for parse_cover_mutex. */
static int art_flac_scan(const char *track, art_pic_t *best) {
    int r;
    if (!cc_flac_path(track) || !art_begin(PH_EMB_TAGS, track)) return 0;
    r = flac_scan_ex(track, best, 1);
    if (!r) art_unbegin();
    return r < 0 ? -1 : r;
}

static int art_flac_copy_ex(const char *track, unsigned off, unsigned len, const char *dst, int check_cancel) {
    unsigned char buf[4096];
    void *in = fopen(track, "rb"), *out = (void *)0;
    unsigned left = len;
    int ok = 0;
    if (!in || fseek(in, (long)off, 0)) goto done;
    out = fopen(dst, "wb");
    if (!out) goto done;
    while (left && (!check_cancel || !cb.cancelled)) {
        unsigned take = left < sizeof buf ? left : (unsigned)sizeof buf;
        if (fread(buf, 1, take, in) != take || fwrite(buf, 1, take, out) != take) goto done;
        left -= take;
    }
    ok = !left && (!check_cancel || !cb.cancelled);
done:
    if (out && fclose(out)) ok = 0;
    if (in) fclose(in);
    if (!ok) unlink(dst);
    return ok;
}

static int art_flac_copy(const char *track, unsigned off, unsigned len, const char *dst) {
    return art_flac_copy_ex(track, off, len, dst, 1);
}

/* The embedded picture, left in TAG_COPY for art_make (which removes it): for FLAC the best of all, so a small icon ahead
 * of the front cover is not chosen; otherwise the one taglib_album_picture saves to TAG_TMP (2 JPEG, 1 PNG), moved under
 * the lock. 0 if there is none to use; -1 if there is one that could not be copied now: taglib would give the first one. */
static int art_embedded(const char *track, const char *dst, art_pic_t *pic) {
    int r = art_flac_scan(track, pic);
    if (r < 0) return 0;
    if (r) {
        if (art_flac_copy(track, pic->off, pic->len, TAG_COPY)) return 1;
        if (!pic->first) return -1;
    }
    if (!art_lock(PH_EMB_TAGS, track)) return 0;
    r = taglib_album_picture(track, (char *)dst, TAG_LIMIT_A, TAG_LIMIT_B);
    if ((r == 1 || r == 2) && rename(TAG_TMP, TAG_COPY))
        unlink(TAG_TMP), unlink(TAG_COPY); /* (a stale copy is never shrunk instead: stock is asked) */
    pthread_mutex_unlock((void *)PARSE_COVER_MUTEX);
    if (r != 1 && r != 2) return 0;
    memset(pic, 0, sizeof *pic);
    pc_pic_info(TAG_COPY, &pic->w, &pic->h, &pic->sof);
    pic->kind = r == 2 ? 1 : 2, pic->first = 1;
    return 1;
}

/* Stock's own call for the embedded picture. */
static int art_stock(const char *track, const char *dst, unsigned px) {
    int r;
    if (!art_lock(PH_EMB_STOCK, track)) return 0;
    r = toolsGetAlbumCover(track, dst, px, px) == 1;
    pthread_mutex_unlock((void *)PARSE_COVER_MUTEX);
    return r;
}

#define FL_MAX 48 /* the folder's pictures looked at (a folder of more has its first ones) */
#define FL_NAME 256
#define FL_STOCK_JPEG \
    0x600000 /* toolsGetExternCover (0x5efabc, 0x5efb68) passes a picture file by its size in bytes: a PNG up to 1 MiB, a JPEG up to 6 MiB */
#define FL_STOCK_PNG 0x100000

static int fl_ext(const char *name) { /* the last extension is .jpg, .png or .jpeg, any case */
    const char *dot = (const char *)0;
    for (; *name; ++name)
        if (*name == '.') dot = name;
    return dot && (!cc_nocase(dot, ".jpg") || !cc_nocase(dot, ".png") || !cc_nocase(dot, ".jpeg"));
}

/* Stock's choice of the folder picture (toolsGetExternCover 0x5ef470..0x5ef978): regular .jpg/.png/.jpeg files ranked
 * by <track>.* -> cover.* -> folder.* -> readdir order. Pure helper (no cb.* or locks): returns 1 with out_path/dims
 * filled, 0 when the directory was scanned completely and holds no image candidate, or -1 when a candidate was skipped
 * or the scan hit a limit (caller may fall back to stock). */
static int art_folder_find(const char *track, unsigned min_side, char *out_path, unsigned out_sz, unsigned *ow,
                           unsigned *oh, unsigned *osof, int *okind, void **ofp) {
    static const char *const pri[6] = {"folder.png", "folder.jpg", "folder.jpeg",
                                       "cover.png",  "cover.jpg",  "cover.jpeg"};
    static const char *const ext[3] = {".png", ".jpg", ".jpeg"};
    char dir[FL_NAME], base[FL_NAME], path[FL_NAME * 2 + 2], want[FL_NAME + 8], (*names)[FL_NAME];
    int rank[FL_MAX], n = 0, i, p, found = 0, saw = 0;
    unsigned len = strlen(track), slash = len, dot;
    void *d;
    char *ent;
    while (slash && track[slash - 1] != '/') --slash;
    if (!slash || slash >= sizeof dir || len - slash >= FL_NAME) return -1;
    memcpy(dir, track, slash - 1), dir[slash - 1] = 0;
    memcpy(base, track + slash, len - slash + 1);
    for (dot = strlen(base); dot && base[dot - 1] != '.'; --dot) {
    }
    if (dot) base[dot - 1] = 0; /* the name without its last extension */
    names = calloc(FL_MAX, FL_NAME);
    d = names ? opendir(dir) : (void *)0;
    if (!d) {
        free(names);
        return -1;
    }
    while (n < FL_MAX && (ent = readdir(d)) != (char *)0) {
        const char *name = ent + 11; /* struct dirent: d_type at 10, d_name at 11 */
        if (ent[10] != 8 || strlen(name) >= FL_NAME || !fl_ext(name)) continue;
        memcpy(names[n], name, strlen(name) + 1);
        rank[n] = 9; /* the others */
        for (p = 0; p < 9; ++p) {
            if (p < 6)
                snprintf(want, sizeof want, "%s", pri[p]);
            else
                snprintf(want, sizeof want, "%s%s", base, ext[p - 6]);
            if (!cc_nocase(name, want)) rank[n] = 8 - p;
        }
        ++n;
    }
    if (n >= FL_MAX) saw = 1;
    closedir(d);
    for (p = 0; p < 10 && !found; ++p)
        for (i = 0; i < n && !found; ++i) {
            unsigned w, h, sof, fside;
            long size;
            int kind;
            void *f;
            if (rank[i] != p) continue;
            snprintf(path, sizeof path, "%s/%s", dir, names[i]);
            size = cc_file_size(path);
            if (size <= 0 || size > FL_STOCK_JPEG) {
                saw = 1;
                continue;
            }
            f = fopen(path, "rb");
            if (!f) {
                saw = 1;
                continue;
            }
            kind = pc_pic_info_fp(f, &w, &h, &sof);
            if (!(kind == 1 && (sof == 0xc0 || sof == 0xc1 || sof == 0xc2) && size <= FL_STOCK_JPEG) &&
                !(kind == 2 && size <= FL_STOCK_PNG)) {
                fclose(f);
                saw = 1;
                continue;
            }
            fside = w > h ? w : h;
            if (min_side && fside < min_side) {
                fclose(f);
                saw = 1;
                continue;
            }
            snprintf(out_path, out_sz, "%s", path);
            *ow = w, *oh = h, *osof = sof, *okind = kind;
            if (ofp)
                *ofp = f;
            else
                fclose(f);
            found = 1;
        }
    free(names);
    return found ? 1 : saw ? -1 : 0;
}

static int art_folder(const char *track, const char *dst, unsigned px, int no_stock) {
    char path[FL_NAME * 2 + 2];
    unsigned w = 0, h = 0, sof = 0;
    int kind = 0, r = 0;
    void *f = (void *)0;
    if (!no_stock) at(PH_FOLDER_SCAN, "", 0, 0, 0, 0);
    if (art_folder_find(track, no_stock ? ART_SIZE : 0, path, sizeof path, &w, &h, &sof, &kind, &f) == 1 && f) {
        unsigned fside = w > h ? w : h;
        int own = no_stock && fside < px;
        at(PH_FOLDER_SHRINK, path, w, h, (unsigned)kind, sof);
        r = pv_cover_fp(f, kind, w, h, sof, dst, own ? fside : px, own);
        fclose(f);
    }
    if (r == 1) return 1;
    if (r == PV_REFUSED) return 0; /* no art, as for an embedded one */
    if (no_stock) return 0;
    if (!art_lock(PH_FOLDER_STOCK, track)) return 0;
    r = toolsGetExternCover(track, dst, px, px) == 1;
    pthread_mutex_unlock((void *)PARSE_COVER_MUTEX);
    return r;
}

/* The album's art at px x px into dst: the embedded picture, else the folder's. *other: the picture is not stock's.
 * An embedded picture smaller than ART_SIZE, or a FLAC file icon of any size, gives way to a folder picture of at least
 * ART_SIZE, whatever px is: every page shows the same picture. Without one a cache job keeps a small picture at its own
 * size. Stock's call takes the file's first picture, which may be a back cover or one refused for its size (PV_REFUSED), so
 * it is never made after another one was chosen. 1 made, 0 no art, -1 there is art that could not be read now. */
static int art_make(const char *track, const char *dst, unsigned px, int *other) {
    art_pic_t pic;
    int r;
    *other = 0;
    r = art_embedded(track, dst, &pic);
    if (r == 1) {
        unsigned side = pic_side(&pic);
        int small = pic.icon || (side && side < ART_SIZE), own;
        if (small && !cb.cancelled && art_folder(track, dst, px, 1) == 1) {
            unlink(TAG_COPY);
            *other = 1;
            return 1;
        }
        /* One stock does not show is kept at its own size under px. */
        own = !pic.first && side < px && small;
        at(PH_EMB_SHRINK, "embedded", 0, 0, (unsigned)pic.kind, 0);
        r = own ? pv_cover_aspect(TAG_COPY, dst, side) : pv_cover(TAG_COPY, dst, px);
        unlink(TAG_COPY);
        if (r == 1) {
            *other = !pic.first;
            return 1;
        }
        if (r != PV_REFUSED && pic.first && art_stock(track, dst, px)) return 1;
        r = 0;
    }
    if (!cb.cancelled && art_folder(track, dst, px, 0) == 1) return 1;
    return r;
}

/* ---- Hook 59 (cc_play_embedded / cc_play_folder): parseplaycover_thd's local cover extraction ----
 * Runs on stock's parseplaycover_thd while stock ALREADY holds PARSE_COVER_MUTEX (0x4dfa38..0x4dfa74), so these hooks
 * never lock PARSE_COVER_MUTEX, never touch cb.* and use PLAY_TAG_COPY instead of TAG_COPY (a concurrent cc_build
 * worker shrinks TAG_COPY outside the lock). One decode of the chosen picture writes CC_PLAY_HI_TMP (up to 320 px,
 * aspect kept) and shrinks that small RAM JPEG into stock's 264 px dst (capped under PLAY_HI_SYNC_MAX for SyncLink). */
#define PLAY_TAG_COPY "/tmp/.m1plus_play_art"
#define PLAY_HI_SYNC_MAX 92161 /* SyncLink / phone remote byte cap on /tmp/coverpic.jpg & /tmp/externpic.jpg */

static struct {
    volatile unsigned seq; /* seqlock: odd while parseplaycover_thd writes, even when stable */
    int ours; /* 1 when hook 59 wrote dst (not stock fallback) */
    int has_hi; /* 1 when CC_PLAY_HI_TMP holds a > px cover for track */
    char track[1024]; /* matches COVER_PARSED (0x400) */
} play_cov __attribute__((section(".scratch")));

static void play_cov_set(const char *track, int ours, int has_hi) {
    unsigned n = 0;
    ++play_cov.seq;
    __sync_synchronize();
    play_cov.ours = ours, play_cov.has_hi = has_hi;
    if (track && (ours || has_hi)) {
        for (; track[n] && n < sizeof play_cov.track - 1; ++n) play_cov.track[n] = track[n];
    }
    play_cov.track[n] = 0;
    __sync_synchronize();
    ++play_cov.seq;
}

static int play_cov_match(const char *track, int *has_hi) {
    int src = *(volatile int *)COVER_SRC, ours, hi;
    unsigned s1;
    if (!track || *track != '/' || (src != COVER_SRC_EMBEDDED && src != COVER_SRC_FOLDER)) return 0;
    if (strcmp((const char *)COVER_PARSED, track)) return 0;
    s1 = play_cov.seq;
    if (s1 & 1u) return 0;
    __sync_synchronize();
    ours = play_cov.ours, hi = play_cov.has_hi;
    if (!ours || strcmp(play_cov.track, track)) ours = hi = 0;
    __sync_synchronize();
    if (play_cov.seq != s1) return 0;
    if (has_hi) *has_hi = hi;
    return ours;
}

const char *cc_play_hi_file(const char *track) {
    int hi = 0;
    return play_cov_match(track, &hi) && hi && access(CC_PLAY_HI_TMP, F_OK) == 0 ? CC_PLAY_HI_TMP : (const char *)0;
}

int cc_play_ours(const char *track) { return play_cov_match(track, (int *)0); }

static void play_cap_size(const char *src, const char *dtmp, unsigned px) {
    static const int qs[2] = {PV_QUALITY, 72};
    int i;
    for (i = 0; i < 2 && cc_file_size(dtmp) >= PLAY_HI_SYNC_MAX; ++i) {
        if (pv_cover_q(src, CC_PLAY_HI_TMP ".q", px, qs[i]) == 1 &&
            cc_file_size(CC_PLAY_HI_TMP ".q") < cc_file_size(dtmp))
            rename(CC_PLAY_HI_TMP ".q", dtmp);
        else
            unlink(CC_PLAY_HI_TMP ".q");
    }
}

/* Write dst (fitted inside px x px, keeping aspect, < PLAY_HI_SYNC_MAX) and, when side > px, CC_PLAY_HI_TMP (fitted
 * inside CC_PLAY_HI_PX x CC_PLAY_HI_PX) from one decode of src. Returns 1 ok, PV_REFUSED refused, 0 other error. */
static int play_write_pair(const char *src, unsigned side, const char *dst, unsigned px, int *has_hi) {
    char dtmp[96];
    int r;
    *has_hi = 0;
    if (!side) return 0;
    snprintf(dtmp, sizeof dtmp, "%s.tmp", dst);
    if (side > px) {
        unsigned hi_px = side < CC_PLAY_HI_PX ? side : CC_PLAY_HI_PX;
        r = pv_cover_aspect(src, CC_PLAY_HI_TMP ".tmp", hi_px);
        if (r != 1) {
            unlink(CC_PLAY_HI_TMP ".tmp");
            return r == PV_REFUSED ? PV_REFUSED : 0;
        }
        r = pv_cover_aspect(CC_PLAY_HI_TMP ".tmp", dtmp, px);
        if (r != 1) {
            unlink(CC_PLAY_HI_TMP ".tmp"), unlink(dtmp);
            return 0;
        }
        play_cap_size(CC_PLAY_HI_TMP ".tmp", dtmp, px);
        if (rename(CC_PLAY_HI_TMP ".tmp", CC_PLAY_HI_TMP) || rename(dtmp, dst)) {
            unlink(CC_PLAY_HI_TMP ".tmp"), unlink(CC_PLAY_HI_TMP);
            unlink(dtmp), unlink(dst);
            return 0;
        }
        *has_hi = 1;
        return 1;
    }
    r = pv_cover_aspect(src, dtmp, side);
    if (r != 1) {
        unlink(dtmp);
        return r == PV_REFUSED ? PV_REFUSED : 0;
    }
    play_cap_size(src, dtmp, side);
    if (rename(dtmp, dst)) {
        unlink(dtmp);
        return 0;
    }
    return 1;
}

int cc_play_embedded(const char *track, const char *dst, int w, int h) {
    art_pic_t pic;
    char fpath[FL_NAME * 2 + 2];
    unsigned px, side = 0, fw = 0, fh = 0, fsof = 0;
    int r, fkind = 0, has_hi = 0, small;
    play_cov_set((const char *)0, 0, 0);
    unlink(CC_PLAY_HI_TMP), unlink(CC_PLAY_HI_TMP ".tmp");
    if (!track || !*track || !dst || !*dst || w <= 0 || h <= 0 || home_off() || !home_ready())
        return toolsGetAlbumCover(track, dst, w, h);
    px = (unsigned)(w > h ? w : h);
    memset(&pic, 0, sizeof pic);
    r = cc_flac_path(track) ? flac_scan_ex(track, &pic, 0) : 0;
    if (r == -2) return toolsGetAlbumCover(track, dst, w, h); /* >4 MP progressive JPEG: let stock decode it */
    if (r < 0) return 0; /* FLAC with no picture blocks: let stock try folder */
    if (r == 1) {
        if (!art_flac_copy_ex(track, pic.off, pic.len, PLAY_TAG_COPY, 0))
            return pic.first ? toolsGetAlbumCover(track, dst, w, h) : 0;
    } else {
        /* PARSE_COVER_MUTEX is already held by parseplaycover_thd. */
        r = taglib_album_picture(track, (char *)dst, TAG_LIMIT_A, TAG_LIMIT_B);
        if (r != 1 && r != 2) return 0;
        if (rename(TAG_TMP, PLAY_TAG_COPY)) {
            unlink(TAG_TMP), unlink(PLAY_TAG_COPY);
            return toolsGetAlbumCover(track, dst, w, h);
        }
        memset(&pic, 0, sizeof pic);
        pc_pic_info(PLAY_TAG_COPY, &pic.w, &pic.h, &pic.sof);
        pic.kind = r == 2 ? 1 : 2, pic.first = 1;
    }
    side = pic_side(&pic);
    small = pic.icon || (side && side < ART_SIZE);
    if (small && art_folder_find(track, ART_SIZE, fpath, sizeof fpath, &fw, &fh, &fsof, &fkind, (void **)0) == 1) {
        r = play_write_pair(fpath, fw > fh ? fw : fh, dst, px, &has_hi);
        if (r == 1) {
            unlink(PLAY_TAG_COPY);
            play_cov_set(track, 1, has_hi);
            return 1;
        }
    }
    r = play_write_pair(PLAY_TAG_COPY, side, dst, px, &has_hi);
    unlink(PLAY_TAG_COPY);
    if (r == 1) {
        play_cov_set(track, 1, has_hi);
        return 1;
    }
    return pic.first ? toolsGetAlbumCover(track, dst, w, h) : 0;
}

int cc_play_folder(const char *track, const char *dst, int w, int h) {
    char fpath[FL_NAME * 2 + 2];
    unsigned px, fw = 0, fh = 0, fsof = 0;
    int fr, r, fkind = 0, has_hi = 0;
    play_cov_set((const char *)0, 0, 0);
    unlink(CC_PLAY_HI_TMP), unlink(CC_PLAY_HI_TMP ".tmp");
    if (!track || !*track || !dst || !*dst || w <= 0 || h <= 0 || home_off() || !home_ready())
        return toolsGetExternCover(track, dst, w, h);
    px = (unsigned)(w > h ? w : h);
    fr = art_folder_find(track, 0, fpath, sizeof fpath, &fw, &fh, &fsof, &fkind, (void **)0);
    if (fr == 0) return 0;
    if (fr < 0) return toolsGetExternCover(track, dst, w, h);
    r = play_write_pair(fpath, fw > fh ? fw : fh, dst, px, &has_hi);
    if (r == 1) {
        play_cov_set(track, 1, has_hi);
        return 1;
    }
    return toolsGetExternCover(track, dst, w, h);
}

/* A transient extraction (the Pod's cover pane): the album's art, fitted inside px x px by art_make (never upscaled), into xf.dst through
 * dst.tmp and a rename. A picture whose longer side is under px (a small source) is not kept (unless it is another one than stock's and reaches ART_SIZE), and nothing else is written: no cache file, no marker. */
static void build_file(const job_t *j) {
    char tmp[96];
    unsigned w, h, sof;
    int ok, other;
    snprintf(tmp, sizeof tmp, "%s.tmp", xf.dst);
    if (access(j->track, F_OK)) return;
    ok = art_make(j->track, tmp, xf.px, &other);
    if (cb.cancelled) { /* the pane has gone (and removed xf.dst): publish nothing */
        unlink(tmp);
        return;
    }
    if (ok == 1 && pc_pic_info(tmp, &w, &h, &sof) == 1 && (w > h ? w : h) >= (other ? ART_SIZE : xf.px)) {
        if (rename(tmp, xf.dst)) unlink(tmp);
        return;
    }
    unlink(tmp);
}

/* s<key>-168.jpg.bad, a text record of the job (r_bad): the album is not tried again (until the next Rebuild Covers request, cc_clear_bad; the skip looks only at the file's existence). 1 if it was written. */
static int mark_bad(const snap_t *s, const char *result) {
    char path[72];
    rec_t r;
    r_bad(&r, s, result);
    return r_write(cc_path(path, sizeof path, s->key, ".bad"), &r);
}

/* Rebuild Covers is requested: every .bad goes, so each album gets one more try (a resumed rebuild skips the ones that hang again). */
void cc_clear_bad(void) {
    void *d = opendir(ART_DIR);
    char *ent;
    if (!d) return;
    while ((ent = readdir(d)) != (char *)0) {
        const char *name = ent + 11; /* struct dirent: d_type at 10, d_name at 11 */
        const char *e = name;
        char path[300];
        while (*e) ++e;
        if (ent[10] != 8 || e - name < 5 || e[-4] != '.' || e[-3] != 'b' || e[-2] != 'a' || e[-1] != 'd') continue;
        snprintf(path, sizeof path, ART_DIR "/%s", name);
        unlink(path);
    }
    closedir(d);
}

/* The line `name` (with its colon and space) of the record in b, as a pointer to the value, or NULL. */
static const char *r_field(const char *b, const char *name) {
    unsigned n = strlen(name);
    for (; *b; ++b) {
        unsigned i = 0;
        while (i < n && b[i] == name[i]) ++i;
        if (i == n) return b + n;
        while (*b && *b != '\n') ++b;
        if (!*b) break;
    }
    return (const char *)0;
}

/* A new set begins: an .inflight left by the last run names the album it died or hung on. Two strikes, so a power-off does not blame a healthy album: the first leaves an empty
 * s<key>-168.jpg.try; the second (a .try still there: a finished job for the key removes it) marks it bad ("interrupted twice", the track from the .inflight). A strike that failed to be written leaves .inflight for the next open.
 * The .inflight is read defensively: at most 1 KB, the header and a valid key line required (else it is removed and no one is blamed); a cut one (no track or no end) still strikes its key, with the track unknown. */
static void build_recover(void) {
    char path[72], b[1024];
    snap_t s;
    unsigned n, i;
    const char *k, *t;
    int ok = 1;
    void *f = fopen(INFLIGHT, "rb");
    if (!f) return;
    n = (unsigned)fread(b, 1, sizeof b - 1, f);
    fclose(f);
    b[n] = 0;
    memset(&s, 0, sizeof s);
    k = r_field(b, "key: ");
    if (k && r_field(b, "m1plus cover 1\n") == b + 15) {
        unsigned v = 0;
        for (i = 0; i < 8; ++i) { /* exactly eight hex digits, then the end of the line */
            unsigned c = (unsigned char)k[i], d = c - '0', l = (c | 32) - 'a';
            if (d > 9 && l > 5) break;
            v = v << 4 | (d <= 9 ? d : l + 10);
        }
        if (i == 8 && k[8] == '\n') s.key = v;
    }
    if (s.key) {
        t = r_field(b, "track: ");
        s.pre = 1;
        cp_str(s.track, sizeof s.track, "unknown");
        if (t && r_field(b, "end\n")) {
            for (i = 0; t[i] && t[i] != '\n' && i < sizeof s.track - 1; ++i) s.track[i] = t[i];
            s.track[i] = 0;
        }
        cc_path(path, sizeof path, s.key, ".try");
        if (!access(path, F_OK)) {
            ok = mark_bad(&s, "interrupted twice");
            if (ok) unlink(path);
        } else {
            void *e = fopen(path, "w");
            ok = e != (void *)0;
            if (e) fclose(e);
        }
    }
    if (ok) unlink(INFLIGHT);
}

/* Temporary, for cards last used with 1.14: what the album has under the last letter (r). A cover picked in Find Cover &
 * Lyrics moves over with its marker; any other picture goes, as it is made again. 0: the card refused the move. The picked
 * cover is left for the next try, and nothing may be made in its place. */
static int art_last_letter(unsigned key, const char *dst, const char *pick) {
    char old[72], mark[72];
    snprintf(old, sizeof old, ART_DIR "/r%08x-" CF_STR(ART_SIZE) ".jpg", key);
    snprintf(mark, sizeof mark, "%s.pick", old);
    if (!access(mark, F_OK)) {
        int moved = access(dst, F_OK) && !access(old, F_OK);
        if (moved && rename(old, dst)) return 0;
        if (!access(dst, F_OK) && access(pick, F_OK) && rename(mark, pick)) {
            if (moved) rename(dst, old); /* (so the album is still missing, and asked for again) */
            return 0;
        }
        unlink(mark); /* (also one without a picture: it would pass for a pick of the cover made next) */
    }
    if (!access(old, F_OK)) unlink(old);
    return 1;
}

static void build_art(const job_t *j) {
    char dst[64], tmp[64], pick[72], path[72];
    int ok, other;
    void *f;
    if (!j->key) {
        build_file(j);
        return;
    }
    if (j->sec == CC_ARTIST_JOB) {
        ap_job(j->track, j->key, (int)j->size, &cb.cancelled);
        return;
    }
    if (j->sec == CC_RECHECK_JOB) {
        ap_recheck_job(j->track, j->key, &cb.cancelled);
        return;
    }
    if (access(j->track, F_OK)) return; /* storage gone: no marker, the next open retries */
    cc_path(dst, sizeof dst, j->key, "");
    cc_path(tmp, sizeof tmp, j->key, ".tmp");
    cc_path(pick, sizeof pick, j->key, ".pick");
    if (!art_last_letter(j->key, dst, pick)) {
        cb.missed = 1;
        return;
    }
    if (!access(pick, F_OK) && !access(dst, F_OK))
        return; /* a cover picked in Find Cover & Lyrics (docs/modules/onlineart.md): Rebuild Covers keeps it */
    pthread_mutex_lock(cb_mutex);
    if (cb.cancelled) { /* build_watch claimed the previous job (or the set was stopped): no new job starts */
        pthread_mutex_unlock(cb_mutex);
        return;
    }
    cb.cur = j->key, cb.began = 0, ++cb.seq;
    cb.phase = PH_NONE, cb.img.path[0] = 0, cb.img.w = cb.img.h = cb.img.kind = cb.img.sof = 0;
    pthread_mutex_unlock(cb_mutex);
    ok = art_make(j->track, tmp, ART_SIZE, &other);
    pthread_mutex_lock(cb_mutex);
    cb.cur = 0;
    pthread_mutex_unlock(cb_mutex);
    if (cb.began) unlink(INFLIGHT);
    if (ok != 1 && cb.cancelled) { /* cancelled: no marker (a stalled extraction was marked bad by build_watch) */
        unlink(tmp);
        return;
    }
    unlink(cc_path(path, sizeof path, j->key, ".try")); /* finished: no strike against it */
    if (ok == 1 && cc_file_size(tmp) > 0) {
        if (rename(tmp, dst))
            unlink(tmp), cb.missed = 1; /* extracted but not published: no marker, the next open retries */
        else { /* (a rebuild's rename replaces the old picture or marker) */
            unsigned late;
            pthread_mutex_lock(cb_mutex);
            late = cb.claimed == j->key;
            if (late) cb.claimed = 0; /* acknowledged: build_watch sees it and removes a .bad it writes after this */
            pthread_mutex_unlock(cb_mutex);
            if (late)
                unlink(cc_path(path, sizeof path, j->key,
                               ".bad")); /* claimed as hung, yet it came back and published: not bad */
        }
        return;
    }
    unlink(tmp);
    if (access(j->track, F_OK)) return;
    if (!access(dst, F_OK)) return; /* a rebuild that finds no art keeps the file it has */
    if (ok < 0) { /* not "no art": no marker, the next open retries */
        cb.missed = 1;
        return;
    }
    f = fopen(dst, "w"); /* an empty file marks "no art": the placeholder shows, no retry */
    if (f) fclose(f);
}

/* The worker thread's niceness (docs/modules/covercache.md "The builder"): setpriority(PRIO_PROCESS, 0, CC_NICE), o32 syscall 4097 (no import; as patch/filetime.c's statx). On Linux "who 0" is the calling thread
 * alone, so the UI and the player keep the CPU while covers are built; raising the value needs no privilege, a refused call changes nothing. */
extern int cc_setprio(int which, int who, int prio);
__asm__(".text\n.globl cc_setprio\ncc_setprio:\nli $v0, 4097\nsyscall\njr $ra\nnop\n");
#define CC_NICE 10

static void *cc_worker(void *unused) {
    (void)unused;
    cc_setprio(0, 0, CC_NICE);
    while (cb.done < cb.total && !cb.cancelled) {
        if (cb.mode == CC_DURATIONS)
            cb.jobs[cb.done].sec = (unsigned)dur_probe(cb.jobs[cb.done].track);
        else
            build_art(&cb.jobs[cb.done]);
        ++cb.done;
    }
    cb.exited = 1;
    return (void *)0;
}

static void build_free(void) {
    int i;
    for (i = 0; i < cb.total; ++i)
        if (cb.jobs) free(cb.jobs[i].track);
    free(cb.jobs);
    ap_lib_free();
    cb.jobs = (job_t *)0;
    cb.cap = 0;
    cb.total = cb.done = cb.cancelled = 0;
}

/* An orphaned worker (cc_build_stop found it inside a job) is joined and its set freed once it has exited; never waits. */
static void build_reap(void) {
    if (!cb.orphan || !cb.exited) return;
    pthread_join(cb.thread, (void **)0);
    cb.orphan = 0;
    build_free();
}

int cc_build_open(unsigned capacity, int mode) {
    build_reap();
    if (cb.jobs) return 0;
    build_recover();
    if (capacity > (mode == CC_DURATIONS ? CC_MAX_LEN_JOBS : CC_MAX_JOBS))
        capacity = mode == CC_DURATIONS ? CC_MAX_LEN_JOBS : CC_MAX_JOBS;
    cb.jobs = calloc(capacity ? capacity : 1, sizeof(job_t));
    if (!cb.jobs) return 0;
    ap_lib_free();
    cb.cap = capacity;
    cb.mode = mode;
    cb.done = cb.total = cb.cancelled = cb.stalled = cb.truncated = cb.missed = cb.claimed = 0;
    return 1;
}

int cc_build_add(const char *track, unsigned key) {
    char path[64];
    job_t *j;
    if (!cb.jobs || cb.running || cb.mode == CC_DURATIONS || !key || !track || !*track) return 0;
    if ((cb.mode == CC_MISSING && !access(cc_path(path, sizeof path, key, ""), F_OK)) ||
        !access(cc_path(path, sizeof path, key, ".bad"), F_OK))
        return 0;
    if (cb.mode == CC_MISSING && cb.cap <= 2 * SG_BUILD_N + 1) /* (a list of songs names an album at many of its rows;
                                                                * its set is small, a list of albums needs no look) */
        for (int i = 0; i < cb.total; ++i)
            if (cb.jobs[i].key == key) return 0;
    if ((unsigned)cb.total >= cb.cap) return -1;
    j = &cb.jobs[cb.total];
    j->track = strdup(track);
    if (!j->track) return -1;
    j->key = key;
    ++cb.total;
    return 1;
}

/* An album for the artist photos: its track folder joins the purity snapshot (every album, jobs or not), and the artist gets one job per set when it has no result yet (or force). */
int cc_build_add_artist(const char *track, const char *artist, int force) {
    char path[72], lead[256];
    job_t *j;
    unsigned key;
    if (as_lead(artist, lead, sizeof lead))
        artist =
            lead; /* the artist split is on: the album is the first name's (a folder of collaborations stays pure for the artist it is under) */
    key = ap_key(artist);
    if (!cb.jobs || cb.running || cb.mode == CC_DURATIONS || !track || !*track) return 0;
    if (key == ap_key("Unknown Artist"))
        key = 0; /* no artist: it joins the snapshot (a folder it is in is no artist's own) but gets no job */
    if (!ap_lib_add(track, key) || !key || !ap_first(key)) return 0;
    snprintf(path, sizeof path, AP_DIR "/a%08x-44.jpg", key);
    if (!force && !access(path, F_OK)) return 0;
    if ((unsigned)cb.total >= cb.cap) return -1;
    j = &cb.jobs[cb.total];
    j->track = strdup(track);
    if (!j->track) return -1;
    j->key = key, j->sec = CC_ARTIST_JOB, j->size = (unsigned)(force != 0);
    ++cb.total;
    return 1;
}

int cc_build_artist_ok(void) { return ap_lib_ok(); }

int cc_build_add_recheck(const char *tracks, unsigned key) {
    job_t *j;
    if (!cb.jobs || cb.running || cb.mode == CC_DURATIONS || !key || !tracks || !*tracks) return 0;
    if ((unsigned)cb.total >= cb.cap) return -1;
    j = &cb.jobs[cb.total];
    j->track = strdup(tracks);
    if (!j->track) return -1;
    j->key = key, j->sec = CC_RECHECK_JOB, j->size = 0;
    ++cb.total;
    return 1;
}

int cc_build_add_dur(const char *track, unsigned key, unsigned size) {
    int i;
    job_t *j;
    if (!cb.jobs || cb.running || cb.mode != CC_DURATIONS || !key || !track || !*track) return 0;
    for (i = 0; i < cb.total; ++i)
        if (cb.jobs[i].key == key) return 0; /* one file, one measurement (the tracks of a CUE image) */
    if ((unsigned)cb.total >= cb.cap) return -1;
    j = &cb.jobs[cb.total];
    j->track = strdup(track);
    if (!j->track) return -1;
    j->key = key, j->size = size, j->sec = 0;
    ++cb.total;
    return 1;
}

int cc_build_dur(int i, unsigned *key, unsigned *size, unsigned *sec) {
    if (!cb.jobs || cb.mode != CC_DURATIONS || i < 0 || i >= cb.done) return 0;
    *key = cb.jobs[i].key, *size = cb.jobs[i].size, *sec = cb.jobs[i].sec;
    return 1;
}

int cc_build_add_file(const char *track, const char *dst, unsigned px) {
    unsigned n;
    job_t *j;
    if (!cb.jobs || cb.running || cb.total || !track || !*track || !dst || !*dst || !px) return 0;
    j = &cb.jobs[0];
    j->track = strdup(track);
    if (!j->track) return -1;
    j->key = 0;
    for (n = 0; dst[n] && n < sizeof xf.dst - 5; ++n)
        xf.dst[n] = dst[n]; /* (a path that does not fit is cut: the callers' is short) */
    xf.dst[n] = 0;
    xf.px = px;
    cb.total = 1;
    return 1;
}

void cc_build_stop(void) {
    if (cb.orphan) { /* not the caller's set: the orphan's */
        build_reap();
        return;
    }
    if (cb.running) {
        cb.cancelled = 1;
        cb.running = 0;
        if (!cb.exited &&
            cb.done <
                cb.total) { /* inside a job (stock's parser can take long): the UI thread never waits, the worker keeps the set */
            cb.orphan = 1, cb.orphan_at = (unsigned)time_now_ms();
            return;
        }
        pthread_join(cb.thread, (void **)0);
    }
    build_free();
}

int cc_build_start(void) {
    if (!cb.jobs || cb.running || cb.orphan) return 0;
    if (!cb.total) {
        cc_build_stop(); /* nothing to build: free the job array */
        return 0;
    }
    if (cb.mode != CC_DURATIONS) {
        mkdir(CARD_DIR, 0755); /* the folder, then the cache in it (EEXIST is fine) */
        mkdir(ART_DIR, 0755);
        mkdir(AP_DIR, 0755);
    }
    cb.exited = 0;
    if ((cb.mode != CC_DURATIONS && !card_space(ART_DIR)) ||
        pthread_create(&cb.thread, (void *)0, cc_worker, (void *)0)) {
        cc_build_stop(); /* no card, no space, or no thread: the caller shows what is cached already */
        return 0;
    }
    cb.running = 1;
    cb.seen = 0, cb.seen_seq = cb.seq, cb.at = (unsigned)time_now_ms();
    return 1;
}

/* Polled with cc_build_done: a card job that has made no progress for CC_STALL_MS (time_now_ms, a steady clock) is taken to be hung: the set is stopped (the worker orphaned) and the job, if its extraction had
 * begun, is marked .bad here, as only a worker that came back could write it. A text record (the phase and image the worker last reported, copied with the track under the same mutex hold; nothing live is read after the unlock); its .inflight goes, so the next open takes no strike. The claim (progress re-checked, cancelled set, the key
 * captured) is made under cb_mutex, so the worker cannot start the next job after it, and the .bad can only name the claimed job; a worker that published meanwhile clears `claimed` (its acknowledgement),
 * whichever of the two removes the .bad last: the watchdog re-checks after writing it. The .bad write and the .inflight unlink run on the UI thread: a card that
 * stalls can still block the UI there, for an unbounded time. An orphan need not hold stock's lock (our resize runs outside it); builds stay refused until it exits, as it still owns the set's resources. */
static void build_watch(void) {
    unsigned now = (unsigned)time_now_ms(), key = 0;
    int i = cb.done;
    snap_t
        s; /* the claimed job, copied under cb_mutex: after the unlock only this is read (the worker moves on, and rewrites cb.img) */
    if (!cb.running || cb.mode == CC_DURATIONS || i >= cb.total) return;
    if (i != cb.seen || cb.seq != cb.seen_seq) {
        cb.seen = i, cb.seen_seq = cb.seq, cb.at = now;
        return;
    }
    if (now - cb.at < CC_STALL_MS) return;
    pthread_mutex_lock(cb_mutex);
    if (cb.done != i || cb.seq != cb.seen_seq) { /* progress since the look above */
        pthread_mutex_unlock(cb_mutex);
        return;
    }
    cb.stalled = cb.cancelled = 1;
    if (cb.cur && cb.began) {
        key = s.key = cb.claimed = cb.cur, s.phase = (unsigned)cb.phase, s.pre = 0;
        cp_str(s.track, CR_PATH, cb.jobs[i].track); /* (owned by the set, which the orphaned worker keeps) */
        memcpy(&s.img, &cb.img, sizeof s.img);
    }
    pthread_mutex_unlock(cb_mutex);
    if (key && mark_bad(&s, "timed out")) {
        char path[72];
        int acked;
        unlink(INFLIGHT);
        pthread_mutex_lock(cb_mutex);
        acked = cb.claimed != key;
        pthread_mutex_unlock(cb_mutex);
        if (acked)
            unlink(
                cc_path(path, sizeof path, key,
                        ".bad")); /* the worker published and acknowledged meanwhile: its cover stands, not this .bad */
    }
    cc_build_stop();
}

/* A stalled set reads as finished, so the pages that poll it end; once its worker has exited the set is freed (done = total = 0). */
int cc_build_done(void) {
    build_watch();
    build_reap();
    return cb.orphan && cb.stalled ? cb.total : cb.done;
}
int cc_build_total(void) { return cb.total; }
int cc_build_active(void) {
    return cb.running && !cb.cancelled && cb.done < cb.total && cb.jobs &&
           cb.jobs[0].key; /* (a transient file job, key 0, is the Pod cover pane's: not a build) */
}
int cc_build_busy(void) {
    build_reap();
    return cb.jobs != (job_t *)0;
}
int cc_build_stalled(void) { return cb.stalled; }
int cc_build_missed(void) { return cb.missed; }
int cc_build_truncated(void) { return cb.truncated; }
int cc_build_orphan(void) {
    build_reap();
    return cb.orphan && (unsigned)time_now_ms() - cb.orphan_at <
                            CC_STALL_MS; /* a worker that stays inside its job is not waited for longer */
}

int cc_build_near_step(void *albums, const unsigned *order, const unsigned *keys, unsigned centre, unsigned *cursor,
                       unsigned batch) {
    unsigned n = albums ? deque_size(albums) : 0, c = *cursor, left = batch;
    int full = 0;
    if (centre >= n) centre = n ? n - 1 : 0;
    while ((c >> 1) < n && left) { /* the cursor is 2 x distance + (0 after the centre, 1 before it) */
        unsigned d = c >> 1, k = c & 1, i;
        void *r;
        ++c;
        if (k ? !d || d > centre : centre + d >= n) continue; /* out of range or d = 0 twice: free */
        i = k ? centre - d : centre + d;
        r = cc_row(albums, order, i);
        --left;
        if (I(r, REC_ID) == ID_ALL_SONGS || (keys && !keys[order ? order[i] : i]))
            continue; /* a scoped list's All songs row has no cover */
        if (cc_build_add(cc_str(r, REC_PATH), keys ? keys[order ? order[i] : i] : cc_album_key(r)) < 0) {
            cb.truncated = 1;
            --c; /* full (or out of memory): done, the caller told, and the cursor left on the album that did not fit (a later walk can resume there) */
            full = 1;
            break;
        }
    }
    *cursor = c;
    return full || (c >> 1) >= n;
}

#endif /* CF_HOST */
