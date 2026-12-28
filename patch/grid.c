/* Cover tiles: the ring, the loader and the bitmaps (patch/grid.h has the design).
 *
 * Copyright (c) 2026 Xin. MIT licence (see LICENSE).
 */
#include "offsets.inc"
#include "stock.h"
#include "covercache.h"
#include "common.h"
#include "grid.h"
#include "palette.h"

void grid_shape(grid_t *g, int side, int round, int blend) {
    if (round > GRID_MAX_ROUND) round = GRID_MAX_ROUND;
    if (round < 0) round = 0;
    g->side = side, g->round = round, g->blend = blend;
    if (round) m1_corner_fill(g->corner, (unsigned)round);
}

int grid_init(grid_t *g, void *win, int n, int side, int round) {
    memset(g, 0, sizeof *g);
    g->win = win, g->n = n;
    grid_shape(g, side, round, 0);
    g->tiles = calloc((unsigned)n, sizeof(grid_tile_t));
    return g->tiles != (grid_tile_t *)0;
}

void grid_free_art(grid_tile_t *t) {
    if (t->bmp) bitmap_destroy(t->bmp);
    t->bmp = (void *)0;
    t->nm = 0;
}

void grid_drop(grid_t *g) {
    int i;
    for (i = 0; g->tiles && i < g->n; ++i) grid_free_art(&g->tiles[i]);
    if (g->tiles) memset(g->tiles, 0, (unsigned)g->n * sizeof(grid_tile_t));
    if (g->placeholder) bitmap_destroy(g->placeholder);
    g->placeholder = (void *)0;
}

void grid_free(grid_t *g) {
    grid_drop(g);
    free(g->tiles);
    g->tiles = (grid_tile_t *)0;
}

/* A side x side RGBA bitmap, its pixels locked in *px for the caller to fill (then bitmap_unlock_buffer), flagged opaque (a plain blit: the
 * rounded corners are blended into black in the pixels, grid_round) unless the corners are cut in the alpha (g->blend); NULL if it cannot be made. */
static void *grid_bitmap(grid_t *g, unsigned **px) {
    void *b = bitmap_create_ex(g->side, g->side, g->side * 4, BITMAP_RGBA8888);
    unsigned *d = b ? (unsigned *)bitmap_lock_buffer_for_write(b) : (unsigned *)0;
    if (b && (!d || bitmap_get_line_length(b) != (unsigned)g->side * 4)) {
        if (d) bitmap_unlock_buffer(b);
        bitmap_destroy(b);
        return (void *)0;
    }
    if (b && !(g->blend && g->round)) *(unsigned short *)((char *)b + BITMAP_FLAGS) |= 1; /* OPAQUE: every pixel is */
    *px = d;
    return b;
}

/* The four corners blended into black, the colour both grids lie on (the Albums view, the menu's list): each channel keeps 255 less the
 * coverage outside the arc, alpha stays 255. Done once per tile, so a frame blits opaque tiles and blends nothing. Pixels the arc leaves
 * whole are skipped; v * a / 255 is (t + 1 + (t >> 8)) >> 8 with t = v * a, exact for every t up to 255 * 255 (no division). */
#define GRID_DIV255(t) (((t) + 1 + ((t) >> 8)) >> 8)
static void grid_round(grid_t *g, unsigned *px) {
    unsigned k, x, y, r = (unsigned)g->round, s = (unsigned)g->side;
    for (k = 0; r && k < 4; ++k)
        for (y = 0; y < r; ++y)
            for (x = 0; x < r; ++x) {
                unsigned *p = px + (k & 2 ? s - 1 - y : y) * s + (k & 1 ? s - 1 - x : x),
                         a = 255u - g->corner[y * r + x];
                if (a == 255) continue;
                if (g->blend)
                    *p = (*p & 0xffffff) | a << 24; /* cut in the alpha: whatever lies behind shows */
                else
                    *p = 0xff000000u | GRID_DIV255((*p & 255) * a) | GRID_DIV255((*p >> 8 & 255) * a) << 8 |
                         GRID_DIV255((*p >> 16 & 255) * a) << 16;
            }
}

void grid_placeholder(grid_t *g) {
    unsigned *px;
    int i;
    g->placeholder = grid_bitmap(g, &px);
    if (!g->placeholder) return;
    for (i = 0; i < g->side * g->side; ++i) px[i] = GRID_GREY;
    cc_decode(g->win, GRID_PLACEHOLDER, 0, (unsigned)g->side, 1, px);
    grid_round(g, px);
    bitmap_unlock_buffer(g->placeholder);
}

grid_tile_t *grid_tile(grid_t *g, int a, int lo, int hi, int *fresh) {
    grid_tile_t *t = g->tiles, *victim = (grid_tile_t *)0, *any = g->tiles;
    int i;
    *fresh = 0;
    for (i = 0; i < g->n; ++i, ++t) {
        if (t->album == a + 1) {
            t->stamp = ++g->clock;
            return t;
        }
        if (!t->album) {
            if (!victim || victim->album) victim = t;
        } else {
            if (t->stamp < any->stamp || !any->album) any = t;
            if ((t->album - 1 < lo || t->album - 1 > hi) && (!victim || (victim->album && t->stamp < victim->stamp)))
                victim = t;
        }
    }
    t = victim ? victim : any;
    grid_free_art(t);
    memset(t, 0, sizeof *t);
    t->album = a + 1;
    t->stamp = ++g->clock;
    *fresh = 1;
    return t;
}

static const char *grid_url(grid_t *g, char *out, unsigned key) { return g->url ? g->url(out, key) : cc_url(out, key); }

void grid_art(grid_t *g, grid_tile_t *t) {
    char url[80];
    grid_art_url(g, t, grid_url(g, url, t->ckey));
}

void grid_art_url(grid_t *g, grid_tile_t *t, const char *file) {
    unsigned *px;
    void *b;
    t->art = 2;
    if (!file || !(b = grid_bitmap(g, &px))) return;
    if (cc_decode(g->win, file, 1, (unsigned)g->side, 1, px)) {
        grid_round(g, px);
        t->bmp = b, t->art = 1;
    }
    bitmap_unlock_buffer(b);
    if (!t->bmp) bitmap_destroy(b);
}

void grid_art_res(grid_t *g, grid_tile_t *t, const char *name) {
    unsigned *px;
    void *b;
    t->art = 2;
    if (!(b = grid_bitmap(g, &px))) return;
    if (cc_decode(g->win, name, 0, (unsigned)g->side, 1, px)) {
        grid_round(g, px);
        t->bmp = b, t->art = 1;
    }
    bitmap_unlock_buffer(b);
    if (!t->bmp) bitmap_destroy(b);
}

int grid_quad(void *win, const char *file, unsigned *px, int side, int nq, int i, unsigned *tmp) {
    static const unsigned char QUAD[5][4] = {{0, 0, 0, 0},
                                             {0, 0, 0, 0},
                                             {0, 1, 1, 0},
                                             {0, 1, 2, 0},
                                             {0, 1, 2, 3}}; /* the source in each quadrant (row-major) */
    int half = side / 2, q, r, ok = 0;
    if (!file || !cc_decode(win, file, 1, (unsigned)half, 1, tmp))
        for (r = 0; r < half * half; ++r) tmp[r] = GRID_GREY;
    else
        ok = 1;
    for (q = 0; q < 4; ++q) {
        if (QUAD[nq][q] != i) continue;
        for (r = 0; r < half; ++r)
            memcpy(px + ((q >> 1) * half + r) * side + (q & 1) * half, tmp + r * half, (unsigned)half * 4);
    }
    return ok;
}

void grid_mosaic(grid_t *g, grid_tile_t *t, unsigned *tmp) {
    int side = g->side, r, i = t->qi;
    char url[80];
    unsigned *px;
    if (t->nq < 2) { /* no cover: the placeholder; one: the cover itself */
        t->ckey = t->nq ? t->qkey[0] : 0;
        grid_art(g, t);
        return;
    }
    if (t->nq > 4) t->nq = 4;
    if (!t->bmp) {
        int k;
        t->bmp = grid_bitmap(g, &px);
        if (!t->bmp) {
            t->art = 2;
            return;
        }
        for (k = 0; k < side * side; ++k) px[k] = GRID_GREY;
        t->qok = 0;
    } else
        px = (unsigned *)bitmap_lock_buffer_for_write(t->bmp);
    r = grid_quad(g->win, grid_url(g, url, t->qkey[i]), px, side, t->nq, i, tmp);
    t->qok += r;
    t->qi = ++i;
    if (i >= t->nq) {
        grid_round(g, px);
        t->art = 1;
    }
    bitmap_unlock_buffer(t->bmp);
    if (t->art == 1 && !t->qok) { /* no source decoded: the placeholder, not a grey square */
        grid_free_art(t);
        t->art = 2;
    }
}

void grid_plc(grid_t *g, grid_tile_t *t, const plc_t *c) {
    unsigned *px;
    void *b = grid_bitmap(g, &px);
    if (!b) {
        t->art = 2;
        return;
    }
    plc_art(px, g->side, c->style, c->tones, c->nt, c->seed);
    t->nm = (c->flags & PLC_FLAG_NAME) != 0;
    grid_round(g, px);
    bitmap_unlock_buffer(b);
    t->bmp = b, t->art = 1;
}

int grid_mosaic_keys(void *songs, void *albums, unsigned *key, int *miss) {
    unsigned tried[16];
    char url[80];
    int n = songs ? (int)deque_size(songs) : 0, k, i, ntried = 0, nk = 0, nofile = 0;
    for (k = 0; k < n && k < PL_SCAN && nk < 4; ++k) {
        void *r = deque_at(songs, (unsigned)k);
        unsigned own = cc_album_key(r), c;
        for (i = 0; i < ntried && tried[i] != own; ++i) {
        }
        if (i < ntried) continue; /* a later song of an album looked at: its cover is in, or there is none */
        if (ntried < 16) tried[ntried++] = own;
        c = cc_cover_key(albums, own, cc_str(r, REC_ALBUM),
                         url); /* its own file, else the library album of that name's */
        if (!*url) {
            if (own) nofile = 1; /* a key without a file: the file may be written later */
            continue;
        }
        for (i = 0; i < nk && key[i] != c; ++i) {
        }
        if (i == nk) key[nk++] = c;
    }
    if (miss) *miss = nofile;
    return nk;
}
