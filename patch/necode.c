/* NetEase login QR code (tools/necode.py, docs/modules/netease.md): QR Model 2, version 5, error correction level L, byte mode, at most 106 bytes.
 *
 * One symbol size only (37 x 37, 108 data + 26 error correction codewords, one block): a reduced copy of the ISO/IEC 18004 steps and mask penalty
 * used by patch/qr.c (Project Nayuki's QR Code generator, MIT, as tools/qr.py implements them), so it is a fresh implementation rather than a call
 * into qr.c. Pure: no stock call, no allocation. */
#include "necode.h"

#define NE_N NEQR_SIDE
#define NE_DATA_CW 108
#define NE_EC_CW 26
#define NE_CW (NE_DATA_CW + NE_EC_CW)
#define NE_ALIGN 30

struct neqr {
    unsigned char mod[NE_N][NE_N]; /* 1 dark */
    unsigned char fn[NE_N][NE_N]; /* 1: a function module (finder, timing, alignment, format) */
};

static unsigned ne_gf_mul(unsigned a, unsigned b) {
    unsigned z = 0;
    int i;
    for (i = 7; i >= 0; --i) {
        z = (z << 1) ^ ((z >> 7) * 0x11d);
        z ^= ((b >> i) & 1) * a;
    }
    return z & 0xff;
}

/* The 134 codewords (108 data, 26 error correction) of text (byte mode), or 0 when it is longer than NEQR_MAX bytes. */
static int ne_codewords(const char *text, unsigned char *cw) {
    unsigned char div[NE_EC_CW], rem[NE_EC_CW];
    unsigned bit = 0, root = 1, n = 0, i, j;
    unsigned char pad = 0xec;
    while (text[n]) {
        if (n >= NEQR_MAX) return 0;
        ++n;
    }
    for (i = 0; i < NE_CW; ++i) cw[i] = 0;
#define PUT(v, nb) \
    do { \
        int k_; \
        for (k_ = (nb) - 1; k_ >= 0; --k_, ++bit) \
            if (((v) >> k_) & 1) cw[bit >> 3] |= (unsigned char)(0x80 >> (bit & 7)); \
    } while (0)
    PUT(4u, 4); /* byte mode */
    PUT(n, 8); /* character count (versions 1..9) */
    for (i = 0; i < n; ++i) PUT((unsigned char)text[i], 8);
#undef PUT
    bit += NE_DATA_CW * 8 - bit < 4 ? NE_DATA_CW * 8 - bit : 4; /* the terminator (zeros) */
    for (i = (bit + 7) >> 3; i < NE_DATA_CW; ++i) cw[i] = pad, pad ^= 0xec ^ 0x11;
    /* Reed-Solomon divisor of degree 26 and remainder of the data */
    for (i = 0; i < NE_EC_CW; ++i) div[i] = 0, rem[i] = 0;
    div[NE_EC_CW - 1] = 1;
    for (i = 0; i < NE_EC_CW; ++i) {
        for (j = 0; j < NE_EC_CW; ++j) {
            div[j] = (unsigned char)ne_gf_mul(div[j], root);
            if (j + 1 < NE_EC_CW) div[j] ^= div[j + 1];
        }
        root = ne_gf_mul(root, 2);
    }
    for (i = 0; i < NE_DATA_CW; ++i) {
        unsigned f = cw[i] ^ rem[0];
        for (j = 0; j + 1 < NE_EC_CW; ++j) rem[j] = rem[j + 1];
        rem[NE_EC_CW - 1] = 0;
        for (j = 0; j < NE_EC_CW; ++j) rem[j] ^= (unsigned char)ne_gf_mul(div[j], f);
    }
    for (i = 0; i < NE_EC_CW; ++i) cw[NE_DATA_CW + i] = rem[i];
    return 1;
}

static void ne_fn(struct neqr *q, int x, int y, int dark) {
    q->mod[y][x] = (unsigned char)(dark != 0);
    q->fn[y][x] = 1;
}

static void ne_format(struct neqr *q, int mask) {
    unsigned data = 1u << 3 | (unsigned)mask, rem = data, b; /* level L's bits are 01 */
    int i;
    for (i = 0; i < 10; ++i) rem = (rem << 1) ^ ((rem >> 9) * 0x537);
    b = (data << 10 | rem) ^ 0x5412;
    for (i = 0; i < 6; ++i) ne_fn(q, 8, i, (b >> i) & 1);
    ne_fn(q, 8, 7, (b >> 6) & 1);
    ne_fn(q, 8, 8, (b >> 7) & 1);
    ne_fn(q, 7, 8, (b >> 8) & 1);
    for (i = 9; i < 15; ++i) ne_fn(q, 14 - i, 8, (b >> i) & 1);
    for (i = 0; i < 8; ++i) ne_fn(q, NE_N - 1 - i, 8, (b >> i) & 1);
    for (i = 8; i < 15; ++i) ne_fn(q, 8, NE_N - 15 + i, (b >> i) & 1);
    ne_fn(q, 8, NE_N - 8, 1);
}

static int ne_abs(int v) { return v < 0 ? -v : v; }

static void ne_patterns(struct neqr *q) {
    static const unsigned char fc[3][2] = {{3, 3}, {NE_N - 4, 3}, {3, NE_N - 4}};
    int i, k, dx, dy;
    for (i = 0; i < NE_N; ++i) ne_fn(q, 6, i, !(i & 1)), ne_fn(q, i, 6, !(i & 1));
    for (k = 0; k < 3; ++k)
        for (dy = -4; dy <= 4; ++dy)
            for (dx = -4; dx <= 4; ++dx) {
                int x = fc[k][0] + dx, y = fc[k][1] + dy, d = ne_abs(dx) > ne_abs(dy) ? ne_abs(dx) : ne_abs(dy);
                if (x >= 0 && x < NE_N && y >= 0 && y < NE_N) ne_fn(q, x, y, d != 2 && d != 4);
            }
    for (dy = -2; dy <= 2; ++dy)
        for (dx = -2; dx <= 2; ++dx)
            ne_fn(q, NE_ALIGN + dx, NE_ALIGN + dy, (ne_abs(dx) > ne_abs(dy) ? ne_abs(dx) : ne_abs(dy)) != 1);
    ne_format(q, 0);
}

static void ne_place(struct neqr *q, const unsigned char *cw) {
    int right, vert, j, i = 0;
    for (right = NE_N - 1; right >= 1; right -= 2) {
        if (right == 6) right = 5;
        for (vert = 0; vert < NE_N; ++vert)
            for (j = 0; j < 2; ++j) {
                int x = right - j, y = ((right + 1) & 2) == 0 ? NE_N - 1 - vert : vert;
                if (!q->fn[y][x] && i < NE_CW * 8) {
                    q->mod[y][x] = (unsigned char)((cw[i >> 3] >> (7 - (i & 7))) & 1);
                    ++i;
                }
            }
    }
}

static int ne_masked(int m, int x, int y) {
    switch (m) {
    case 0:
        return (x + y) % 2 == 0;
    case 1:
        return y % 2 == 0;
    case 2:
        return x % 3 == 0;
    case 3:
        return (x + y) % 3 == 0;
    case 4:
        return (x / 3 + y / 2) % 2 == 0;
    case 5:
        return x * y % 2 + x * y % 3 == 0;
    case 6:
        return (x * y % 2 + x * y % 3) % 2 == 0;
    default:
        return ((x + y) % 2 + x * y % 3) % 2 == 0;
    }
}

static void ne_apply(struct neqr *q, int m) {
    int x, y;
    for (y = 0; y < NE_N; ++y)
        for (x = 0; x < NE_N; ++x)
            if (!q->fn[y][x] && ne_masked(m, x, y)) q->mod[y][x] ^= 1;
}

static void ne_hist(int run, int *h) {
    int i;
    if (h[0] == 0) run += NE_N; /* the light border before the first run */
    for (i = 6; i > 0; --i) h[i] = h[i - 1];
    h[0] = run;
}

static int ne_finders(const int *h) {
    int n = h[1], core = n > 0 && h[2] == n && h[4] == n && h[5] == n && h[3] == n * 3;
    return (core && h[0] >= n * 4 && h[6] >= n) + (core && h[6] >= n * 4 && h[0] >= n);
}

#define NE_AT(q, k, i) ((k) < NE_N ? (q)->mod[k][i] : (q)->mod[i][(k) - NE_N])

static int ne_penalty(const struct neqr *q) {
    int score = 0, k, i, x, y, dark = 0, total = NE_N * NE_N, d;
    for (k = 0; k < 2 * NE_N; ++k) {
        int color = 0, run = 0, h[7] = {0, 0, 0, 0, 0, 0, 0};
        for (i = 0; i < NE_N; ++i) {
            int v = NE_AT(q, k, i);
            if (v == color) {
                ++run;
                if (run == 5)
                    score += 3;
                else if (run > 5)
                    ++score;
            } else {
                ne_hist(run, h);
                if (!color) score += ne_finders(h) * 40;
                color = v, run = 1;
            }
        }
        if (color) ne_hist(run, h), run = 0;
        ne_hist(run + NE_N, h);
        score += ne_finders(h) * 40;
    }
    for (y = 0; y + 1 < NE_N; ++y)
        for (x = 0; x + 1 < NE_N; ++x) {
            int c = q->mod[y][x];
            if (c == q->mod[y][x + 1] && c == q->mod[y + 1][x] && c == q->mod[y + 1][x + 1]) score += 3;
        }
    for (y = 0; y < NE_N; ++y)
        for (x = 0; x < NE_N; ++x) dark += q->mod[y][x];
    d = dark * 20 - total * 10;
    return score + ((ne_abs(d) + total - 1) / total - 1) * 10;
}

int neqr_make(const char *text, unsigned char *bits) {
    struct neqr q;
    unsigned char cw[NE_CW];
    int x, y, m, best = -1, best_p = 0;
    if (!text || !bits || !ne_codewords(text, cw)) return 0;
    for (y = 0; y < NE_N; ++y)
        for (x = 0; x < NE_N; ++x) q.mod[y][x] = 0, q.fn[y][x] = 0;
    ne_patterns(&q);
    ne_place(&q, cw);
    for (m = 0; m < 8; ++m) {
        int p;
        ne_apply(&q, m);
        ne_format(&q, m);
        p = ne_penalty(&q);
        if (best < 0 || p < best_p) best = m, best_p = p;
        ne_apply(&q, m);
    }
    ne_apply(&q, best);
    ne_format(&q, best);
    for (x = 0; x < NEQR_BYTES; ++x) bits[x] = 0;
    for (y = 0; y < NE_N; ++y)
        for (x = 0; x < NE_N; ++x)
            if (q.mod[y][x]) bits[(y * NE_N + x) >> 3] |= (unsigned char)(0x80 >> ((y * NE_N + x) & 7));
    return NEQR_SIDE;
}
