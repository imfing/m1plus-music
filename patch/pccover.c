/* Cover art shrunk once, in a worker thread: the podcast covers (docs/modules/podcasts-data.md "Network and feeds") and the album covers of the cache (docs/modules/covercache.md "Cover resampling").
 *
 * Podcast art is often 3000 x 3000 (1 MB or more); stock's loader holds the whole bitmap (27 MB and more), so the worker shrinks it itself, with demo's own libjpeg 7 for the output (and
 * for a JPEG input: the library stock's picture decoder 0x5dfcc4 and encoder 0x5e1008 call; the structures are written by offset, every offset and the two sizes pinned by tools/pod.py
 * JPEG_PINS against those stock functions). A JPEG input is decoded at scale 1/d (d = 1, 2, 4 or 8: libjpeg's DCT scaling, the cheap way down) one row at a time; a PNG goes through the
 * streaming decoder of patch/pcpng.c (demo has no png_read_row and no zlib). Either way every row goes into the exact area average of patch/covercache.c (ar_push) to the target width
 * and height, which feeds the encoder row by row. Memory: libjpeg's row buffers (or the PNG state, patch/pcpng.c) and the 14 kB of the average, whatever the picture's size.
 * The album covers use the same path (pv_cover) in place of stock's toolsGetAlbumCover / toolsGetExternCover resize, which decodes the whole picture (up to 1024 x 1024, else at
 * DCT scale 1/2 to 1/8) and maps its pixels by a four-tap bilinear that aliases at 6 : 1: the output size is stock's exactly (cc_stock_fit), only the sampling differs.
 * Errors: libjpeg's error_exit never returns, and its default exits the process; the exit installed is stock's own (0x5de7d0: print the message, longjmp to the jump buffer that follows
 * the 0x88 byte error manager), with our _setjmp before the first libjpeg call. Everything that must be freed afterwards is volatile.
 */
#include "offsets.inc"
#include "stock.h"
#include "common.h"
#include "home.h"
#include "podcasts.h"
#include "covercache.h"
#include "pccover.h"
#include "pcpng.h"

extern int pod_lib__setjmp(void *) __attribute__((returns_twice));

#define PV_ERR_EXIT 0x5de7d0u /* stock's error_exit (JPEG_PINS) */
#define PV_VERSION 70 /* JPEG_LIB_VERSION of demo's libjpeg */
#define PV_DEC_SIZE 0x1d8 /* sizeof (struct jpeg_decompress_struct) */
#define PV_ENC_SIZE 0x1a8 /* sizeof (struct jpeg_compress_struct) */

/* Field offsets of the two structures (libjpeg 7, o32) */
#define JF_WIDTH 0x1c /* image_width (both) */
#define JF_HEIGHT 0x20 /* image_height (both) */
#define JF_COMPONENTS 0x24 /* num_components (decompress), input_components (compress) */
#define JF_COLORSPACE 0x28 /* in_color_space (compress); JCS_RGB = 2 */
#define JF_SCALE_NUM 0x30 /* decompress */
#define JF_SCALE_DEN 0x34
#define JF_OUT_WIDTH 0x70 /* output_width, valid after jpeg_start_decompress */
#define JF_OUT_HEIGHT 0x74

typedef struct {
    unsigned char pub[0x88]; /* struct jpeg_error_mgr: error_exit is its first word */
    unsigned long long jb[32]; /* the jmp_buf stock's error_exit longjmps to */
} pv_err_t;

/* The output side: the area average and the encoder, shared by both inputs. */
typedef struct {
    pv_err_t err;
    unsigned char enc[PV_ENC_SIZE] __attribute__((aligned(8)));
    void *volatile fout;
    volatile int enc_up, made, werr;
    ar_t ar;
    unsigned sq, sq_x0, sq_y0, sq_side,
        sq_y; /* sq: only the square sq_side wide at (sq_x0, sq_y0) of the source goes into the average */
} pv_out_t;

static unsigned *pv_w(void *c, unsigned off) { return (unsigned *)((unsigned char *)c + off); }

static void pv_out_init(pv_out_t *o) {
    jpeg_std_error(&o->err);
    *(void **)o->err.pub = (void *)PV_ERR_EXIT;
    *(void **)o->enc = &o->err;
    o->fout = (void *)0, o->enc_up = o->made = o->werr = 0;
    o->sq = o->sq_x0 = o->sq_y0 = o->sq_side = o->sq_y = 0;
}

/* The square of an ow x oh picture (the short side, centred across a landscape picture, a third of the extra height down a portrait one) and its target side (t, never enlarged). */
static void pv_square_set(pv_out_t *o, unsigned ow, unsigned oh, unsigned t, unsigned *tw, unsigned *th) {
    unsigned side = ow < oh ? ow : oh;
    o->sq = 1, o->sq_side = side, o->sq_y = 0;
    o->sq_x0 = (ow - side) / 2, o->sq_y0 = (oh - side) / 3;
    *tw = *th = side > t ? t : side;
}

/* The podcast size of an ow x oh source: fitted inside PV_SIZE, aspect kept, never upscaled. */
static void pv_pod_fit(unsigned ow, unsigned oh, unsigned *tw, unsigned *th) {
    unsigned m = ow > oh ? ow : oh;
    *tw = ow, *th = oh;
    if (m > PV_SIZE) *tw = ow * PV_SIZE / m, *th = oh * PV_SIZE / m;
    if (!*tw) *tw = 1;
    if (!*th) *th = 1;
}

/* The encoder for an ow x oh source into dst at tw x th. 1, or 0 when dst cannot be opened or the sizes are out of the average's range. */
static int pv_out_begin(pv_out_t *o, unsigned ow, unsigned oh, unsigned tw, unsigned th, int quality, const char *dst) {
    if (o->sq) ow = oh = o->sq_side;
    if (!ar_init(&o->ar, ow, oh, tw, th)) return 0;
    jpeg_CreateCompress(o->enc, PV_VERSION, PV_ENC_SIZE);
    o->enc_up = 1;
    o->fout = fopen(dst, "wb");
    if (!o->fout) return 0;
    o->made = 1;
    jpeg_stdio_dest(o->enc, o->fout);
    *pv_w(o->enc, JF_WIDTH) = tw, *pv_w(o->enc, JF_HEIGHT) = th, *pv_w(o->enc, JF_COMPONENTS) = 3,
                  *pv_w(o->enc, JF_COLORSPACE) = 2;
    jpeg_set_defaults(o->enc);
    jpeg_set_quality(o->enc, quality, 1);
    jpeg_start_compress(o->enc, 1);
    return 1;
}

/* A finished target row to the encoder. */
static void pv_emit(void *user, const unsigned char *rgb) {
    pv_out_t *o = user;
    unsigned char *line[1];
    line[0] = (unsigned char *)rgb;
    if (!o->werr && jpeg_write_scanlines(o->enc, line, 1) != 1) o->werr = 1;
}

/* The next source row (ow pixels of n = 1 or 3 bytes) into the average. 0 on failure. */
static int pv_out_row(pv_out_t *o, const unsigned char *row, unsigned n) {
    if (o->sq) {
        unsigned y = o->sq_y++;
        if (y < o->sq_y0 || y >= o->sq_y0 + o->sq_side) return 1;
        row += o->sq_x0 * n;
    }
    if (o->ar.j >= o->ar.oh) return 0;
    ar_push(&o->ar, row, n, 0, n == 3 ? 1 : 0, n == 3 ? 2 : 0, n, pv_emit, o);
    return !o->werr;
}

static int pv_out_end(pv_out_t *o) {
    if (o->ar.j != o->ar.oh || o->ar.ty != o->ar.th || o->werr) return 0;
    jpeg_finish_compress(o->enc);
    return 1;
}

/* The output side after success or an error exit: the encoder and the file closed, the file removed unless it is a good one. Returns ok, 0 when closing the file failed. */
static int pv_out_close(pv_out_t *o, const char *dst, int ok) {
    if (o->enc_up) jpeg_destroy_compress(o->enc);
    o->enc_up = 0;
    if (o->fout && fclose((void *)o->fout)) ok = 0;
    o->fout = (void *)0;
    if (!ok && o->made) unlink(dst);
    return ok;
}

/* The size of an album cover: stock's (cc_stock_fit); aspect: a picture whose longer side is exactly t keeps its shape too (stock stretches it to t x t). 0: kept as it is (smaller than t). */
static int pv_fit(unsigned w, unsigned h, unsigned t, int aspect, unsigned *tw, unsigned *th) {
    if (aspect && (w > h ? w : h) == t) {
        *tw = w, *th = h;
        return 1;
    }
    return cc_stock_fit(w, h, t, tw, th);
}

/* The JPEG on open stream fin (header already parsed) into dst. cover = 0: a podcast cover (PV_SIZE, quality PV_QUALITY, a progressive picture held to PC_COVER_MAX_PX). cover = the size t of an album cover: stock's size and
 * quality 90, the decode scale the smallest picture that still has both target sides; a picture stock keeps as it is (smaller than t) is not touched: -1. Else 1 or 0. Caller closes fin. */
static int pv_jpeg_fp(void *fin, const char *dst, unsigned w, unsigned h, unsigned sof, unsigned cover, int aspect,
                      int square, int quality) {
    unsigned char dec[PV_DEC_SIZE] __attribute__((aligned(8)));
    pv_out_t o;
    unsigned char *volatile row = (unsigned char *)0;
    volatile int dec_up = 0, ok = 0, keep = 0;
    unsigned side, d, ow, oh, n, y, tw = 0, th = 0;
    unsigned char *line[1];
    if (!fin || (sof != 0xc0 && sof != 0xc1 && sof != 0xc2) || !w || !h) return 0;
    if (cover && sof == 0xc2 && (w > 8192 || h > 8192 || w * h > PV_COVER_PROGRESSIVE_PX)) return PV_REFUSED;
    if (w > 8192 || h > 8192 ||
        w * h > (sof != 0xc2 ? PV_BASELINE_MAX_PX
                 : cover     ? PV_COVER_PROGRESSIVE_PX
                             : PC_COVER_MAX_PX))
        return 0;
    if (fseek(fin, 0, 0) != 0) return 0;
    side = w > h ? w : h;
    pv_out_init(&o);
    *(void **)dec = &o.err;
    if (_setjmp(o.err.jb)) goto done; /* a libjpeg error lands here */
    jpeg_CreateDecompress(dec, PV_VERSION, PV_DEC_SIZE);
    dec_up = 1;
    jpeg_stdio_src(dec, fin);
    if (jpeg_read_header(dec, 1) != 1) goto done;
    n = *pv_w(dec, JF_COMPONENTS);
    if (n != 1 && n != 3) goto done; /* gray or colour; CMYK is refused */
    if (square) {
        unsigned sh = w < h ? w : h;
        for (d = 8; d > 1 && (sh + d - 1) / d < cover; d >>= 1) {
        } /* the largest reduction that keeps the short side at the target or more */
    } else if (cover) {
        unsigned sw, sh;
        cc_stock_dims(w, h, n, &sw, &sh);
        if (!pv_fit(sw, sh, cover, aspect, &tw, &th)) {
            keep = 1;
            goto done;
        }
        for (d = 8; d > 1 && ((w + d - 1) / d < tw || (h + d - 1) / d < th); d >>= 1) {
        } /* the largest reduction that keeps both target sides */
    } else
        for (d = 8; d > 1 && (side + d - 1) / d < PV_SIZE; d >>= 1) {
        } /* the largest reduction that keeps the longer side at PV_SIZE or more */
    *pv_w(dec, JF_SCALE_NUM) = 1;
    *pv_w(dec, JF_SCALE_DEN) = d;
    if (!jpeg_start_decompress(dec)) goto done;
    ow = *pv_w(dec, JF_OUT_WIDTH), oh = *pv_w(dec, JF_OUT_HEIGHT);
    if (!ow || !oh || ow > 8192) goto done;
    if (square)
        pv_square_set(&o, ow, oh, cover, &tw, &th);
    else if (!cover)
        pv_pod_fit(ow, oh, &tw, &th);
    row = calloc(ow * n, 1);
    if (!row || !pv_out_begin(&o, ow, oh, tw, th, quality ? quality : (cover ? CV_QUALITY : PV_QUALITY), dst))
        goto done;
    for (y = 0; y < oh; ++y) {
        line[0] = (unsigned char *)row;
        if (jpeg_read_scanlines(dec, line, 1) != 1 || !pv_out_row(&o, (unsigned char *)row, n)) goto done;
        if (square && y + 1 >= o.sq_y0 + o.sq_side) break; /* the rest is below the square */
    }
    ok = pv_out_end(&o);
done:
    if (dec_up) jpeg_destroy_decompress(dec);
    free((void *)row);
    ok = pv_out_close(&o, dst, ok);
    return keep ? -1 : ok;
}

static int pv_jpeg(const char *src, const char *dst, unsigned cover, int aspect, int square) {
    unsigned w, h, sof;
    void *fin = fopen(src, "rb");
    int r = 0;
    if (!fin) return 0;
    if (pc_pic_info_fp(fin, &w, &h, &sof) == 1) r = pv_jpeg_fp(fin, dst, w, h, sof, cover, aspect, square, 0);
    fclose(fin);
    return r;
}

int pv_shrink(const char *src, const char *dst) { return pv_jpeg(src, dst, 0, 0, 0); }

static int pv_png_row(void *user, const unsigned char *rgb, unsigned w) {
    (void)w;
    return pv_out_row(user, rgb, 3);
}

static int pv_png_fp(void *fin, const char *dst, unsigned cover, int aspect, int square, int quality) {
    pv_out_t o;
    pp_t *volatile pp = (pp_t *)0;
    volatile int ok = 0,
                 keep =
                     0; /* keep: not a picture this can shrink in one pass (interlaced), or one stock keeps as it is */
    pp_t *opened = (pp_t *)0;
    unsigned w, h, tw = 0, th = 0;
    int r;
    if (!fin || fseek(fin, 0, 0) != 0) return 0;
    pv_out_init(&o);
    if (_setjmp(o.err.jb)) goto done; /* a libjpeg error (the encoder's) lands here */
    r = pp_open(fin, &opened, &w, &h);
    pp = opened;
    if (r <= 0) {
        keep = r < 0;
        goto done;
    }
    if (square)
        pv_square_set(&o, w, h, cover, &tw, &th);
    else if (cover) {
        if (!pv_fit(w, h, cover, aspect, &tw, &th)) { /* stock keeps a picture smaller than the request */
            keep = 1;
            goto done;
        }
    } else
        pv_pod_fit(w, h, &tw, &th);
    if (!pv_out_begin(&o, w, h, tw, th, quality ? quality : (cover ? CV_QUALITY : PV_QUALITY), dst) ||
        !pp_run(pp, pv_png_row, &o))
        goto done;
    ok = pv_out_end(&o);
done:
    pp_free((pp_t *)pp);
    ok = pv_out_close(&o, dst, ok);
    return ok ? 1 : -keep;
}

static int pv_png(const char *src, const char *dst, unsigned cover, int aspect, int square) {
    void *fin = fopen(src, "rb");
    int r;
    if (!fin) return 0;
    r = pv_png_fp(fin, dst, cover, aspect, square, 0);
    fclose(fin);
    return r;
}

int pv_shrink_png(const char *src, const char *dst) { return pv_png(src, dst, 0, 0, 0); }

int pv_cover_fp(void *fin, int kind, unsigned w, unsigned h, unsigned sof, const char *dst, unsigned size, int aspect) {
    return kind == 1   ? pv_jpeg_fp(fin, dst, w, h, sof, size, aspect, 0, 0)
           : kind == 2 ? pv_png_fp(fin, dst, size, aspect, 0, 0)
                       : 0;
}

static int pv_pick(const char *src, const char *dst, unsigned size, int aspect, int square, int quality) {
    unsigned w, h, sof;
    void *fin = fopen(src, "rb");
    int kind, r = 0;
    if (!fin) return 0;
    kind = pc_pic_info_fp(fin, &w, &h, &sof);
    if (kind == 1)
        r = pv_jpeg_fp(fin, dst, w, h, sof, size, aspect, square, quality);
    else if (kind == 2)
        r = pv_png_fp(fin, dst, size, aspect, square, quality);
    fclose(fin);
    return r;
}

int pv_cover(const char *src, const char *dst, unsigned size) { return pv_pick(src, dst, size, 0, 0, 0); }
int pv_cover_aspect(const char *src, const char *dst, unsigned size) { return pv_pick(src, dst, size, 1, 0, 0); }
int pv_cover_q(const char *src, const char *dst, unsigned size, int quality) {
    return pv_pick(src, dst, size, 1, 0, quality);
}
int pv_square(const char *src, const char *dst, unsigned size) { return pv_pick(src, dst, size, 0, 1, 0); }

typedef struct {
    unsigned *out, size;
} pv_dec_out_t;

static void pv_dec_emit(void *user, const unsigned char *rgb) {
    pv_dec_out_t *o = user;
    unsigned x;
    for (x = 0; x < o->size; ++x, rgb += 3) *o->out++ = 0xff000000u | rgb[0] | rgb[1] << 8 | rgb[2] << 16;
}

static void pv_row_rgba(const unsigned char *src, unsigned n, unsigned count, unsigned *dst) {
    unsigned x;
    if (n == 3) {
        for (x = 0; x < count; ++x, src += 3) dst[x] = 0xff000000u | src[0] | src[1] << 8 | src[2] << 16;
    } else {
        for (x = 0; x < count; ++x) {
            unsigned v = src[x];
            dst[x] = 0xff000000u | v | v << 8 | v << 16;
        }
    }
}

int pv_decode_cover_jpeg(const char *path, unsigned size, int box, unsigned *out, unsigned fit, cc_picture_t *pic) {
    static const unsigned char rgba[4] = {0, 1, 2, 3};
    unsigned char dec[PV_DEC_SIZE] __attribute__((aligned(8)));
    pv_err_t err;
    void *volatile fin = (void *)0;
    unsigned char *volatile row = (unsigned char *)0;
    unsigned *volatile tmp = (unsigned *)0;
    ar_t *volatile ar = (ar_t *)0;
    volatile int dec_up = 0, ok = 0;
    unsigned w, h, sof, sh, lg, d, ow, oh, n, side, sx0, sy0, y;
    int want_pic, want_fit;
    unsigned char *line[1];
    if (!path || box == 3) return 0;
    if (out && (!size || size > AR_MAX)) return 0;
    if (!out && (!pic || !fit || fit > AR_MAX)) return 0;
    fin = fopen(path, "rb");
    if (!fin) return 0;
    if (pc_pic_info_fp((void *)fin, &w, &h, &sof) != 1 || (sof != 0xc0 && sof != 0xc1 && sof != 0xc2) || !w || !h ||
        w > 8192 || h > 8192 || w * h > (sof == 0xc2 ? PC_COVER_MAX_PX : AR_LIMIT) || fseek((void *)fin, 0, 0) != 0)
        goto done;
    want_pic = pic && (w != h || w > size);
    want_fit = want_pic && fit && fit <= AR_MAX;
    jpeg_std_error(&err);
    *(void **)err.pub = (void *)PV_ERR_EXIT;
    *(void **)dec = &err;
    if (_setjmp(err.jb)) goto done;
    jpeg_CreateDecompress(dec, PV_VERSION, PV_DEC_SIZE);
    dec_up = 1;
    jpeg_stdio_src(dec, fin);
    if (jpeg_read_header(dec, 1) != 1) goto done;
    n = *pv_w(dec, JF_COMPONENTS);
    if (n != 1 && n != 3) goto done;
    sh = w < h ? w : h;
    lg = w > h ? w : h;
    for (d = 8; d > 1; d >>= 1) {
        if (out && (sh + d - 1) / d < size) continue;
        if (want_fit && (lg + d - 1) / d < fit) continue;
        break;
    }
    *pv_w(dec, JF_SCALE_NUM) = 1;
    *pv_w(dec, JF_SCALE_DEN) = d;
    if (!jpeg_start_decompress(dec)) goto done;
    ow = *pv_w(dec, JF_OUT_WIDTH), oh = *pv_w(dec, JF_OUT_HEIGHT);
    if (!ow || !oh || ow > 4096 || oh > 4096) goto done;
    side = ow < oh ? ow : oh;
    sx0 = (ow - side) / 2;
    sy0 = (oh - side) / (box == 2 ? 3u : 2u);
    row = calloc(ow * n, 1);
    if (!row) goto done;
    if (want_fit) {
        if (!out) {
            unsigned long_s = ow > oh ? ow : oh;
            unsigned tw = (ow * fit + long_s / 2) / long_s, th = (oh * fit + long_s / 2) / long_s;
            if (!tw) tw = 1;
            if (!th) th = 1;
            pic->w = tw, pic->h = th;
            if (tw == ow && th == oh) {
                pic->pixels = calloc(ow * oh, 4);
                if (!pic->pixels) goto done;
                for (y = 0; y < oh; ++y) {
                    line[0] = (unsigned char *)row;
                    if (jpeg_read_scanlines(dec, line, 1) != 1) goto done;
                    pv_row_rgba((unsigned char *)row, n, ow, pic->pixels + y * ow);
                }
                ok = 1;
            } else if ((tw > ow || th > oh) && ow >= 2 && oh >= 2 && tw <= AR_MAX && th <= AR_MAX) {
                tmp = calloc(ow * oh, 4);
                pic->pixels = calloc(tw * th, 4);
                if (!tmp || !pic->pixels) goto done;
                for (y = 0; y < oh; ++y) {
                    line[0] = (unsigned char *)row;
                    if (jpeg_read_scanlines(dec, line, 1) != 1) goto done;
                    pv_row_rgba((unsigned char *)row, n, ow, (unsigned *)tmp + y * ow);
                }
                cc_smooth_rect((const unsigned char *)tmp, ow, oh, ow * 4, rgba, tw, th, pic->pixels);
                ok = 1;
            } else {
                pv_dec_out_t o;
                ar = calloc(1, sizeof *ar);
                pic->pixels = calloc(tw * th, 4);
                if (!ar || !pic->pixels || !ar_init((ar_t *)ar, ow, oh, tw, th)) goto done;
                o.out = pic->pixels, o.size = tw;
                for (y = 0; y < oh; ++y) {
                    line[0] = (unsigned char *)row;
                    if (jpeg_read_scanlines(dec, line, 1) != 1) goto done;
                    ar_push((ar_t *)ar, (unsigned char *)row, n, 0, n == 3 ? 1 : 0, n == 3 ? 2 : 0, n, pv_dec_emit, &o);
                }
                ok = ((ar_t *)ar)->ty == th;
            }
        } else {
            if (ow * oh > 512u * 512u) goto done;
            tmp = calloc(ow * oh, 4);
            if (!tmp) goto done;
            for (y = 0; y < oh; ++y) {
                line[0] = (unsigned char *)row;
                if (jpeg_read_scanlines(dec, line, 1) != 1) goto done;
                pv_row_rgba((unsigned char *)row, n, ow, (unsigned *)tmp + y * ow);
            }
            (box == 4 ? cc_smooth
             : box    ? cc_box
                      : cc_sample)((const unsigned char *)tmp, ow, oh, ow * 4, rgba, size, out);
            pic->w = w, pic->h = h;
            cc_fit_rgba((const unsigned char *)tmp, ow, oh, ow * 4, rgba, fit, pic);
            ok = 1;
        }
    } else if (out) {
        if (side == size) {
            for (y = 0; y < sy0 + side; ++y) {
                line[0] = (unsigned char *)row;
                if (jpeg_read_scanlines(dec, line, 1) != 1) goto done;
                if (y >= sy0) pv_row_rgba((unsigned char *)row + sx0 * n, n, size, out + (y - sy0) * size);
            }
            ok = 1;
        } else if (box == 4 && size > side) {
            tmp = calloc(side * side, 4);
            if (!tmp) goto done;
            for (y = 0; y < sy0 + side; ++y) {
                line[0] = (unsigned char *)row;
                if (jpeg_read_scanlines(dec, line, 1) != 1) goto done;
                if (y >= sy0) pv_row_rgba((unsigned char *)row + sx0 * n, n, side, (unsigned *)tmp + (y - sy0) * side);
            }
            cc_smooth((const unsigned char *)tmp, side, side, side * 4, rgba, size, out);
            ok = 1;
        } else if (box == 0) {
            unsigned ty = 0, x;
            for (y = 0; y < sy0 + side && ty < size; ++y) {
                line[0] = (unsigned char *)row;
                if (jpeg_read_scanlines(dec, line, 1) != 1) goto done;
                while (ty < size && sy0 + ty * side / size == y) {
                    const unsigned char *base = (unsigned char *)row + sx0 * n;
                    unsigned *dst = out + ty * size;
                    for (x = 0; x < size; ++x) {
                        const unsigned char *p = base + (x * side / size) * n;
                        dst[x] = n == 3 ? (0xff000000u | p[0] | p[1] << 8 | p[2] << 16)
                                        : (0xff000000u | p[0] | p[0] << 8 | p[0] << 16);
                    }
                    ++ty;
                }
            }
            ok = ty == size;
        } else {
            pv_dec_out_t o;
            ar = calloc(1, sizeof *ar);
            if (!ar || !ar_init((ar_t *)ar, side, side, size, size)) goto done;
            o.out = out, o.size = size;
            for (y = 0; y < sy0 + side; ++y) {
                line[0] = (unsigned char *)row;
                if (jpeg_read_scanlines(dec, line, 1) != 1) goto done;
                if (y >= sy0)
                    ar_push((ar_t *)ar, (unsigned char *)row + sx0 * n, n, 0, n == 3 ? 1 : 0, n == 3 ? 2 : 0, n,
                            pv_dec_emit, &o);
            }
            ok = ((ar_t *)ar)->ty == size;
        }
        if (ok && want_pic) pic->w = w, pic->h = h;
    } else {
        ok = 1;
    }
done:
    if (dec_up) jpeg_destroy_decompress(dec);
    free((void *)ar);
    free((void *)tmp);
    free((void *)row);
    if (fin) fclose((void *)fin);
    if (!ok && pic) {
        free(pic->pixels);
        memset(pic, 0, sizeof *pic);
    }
    return ok;
}

int pv_decode_jpeg(const char *path, unsigned size, int box, unsigned *out) {
    return pv_decode_cover_jpeg(path, size, box, out, 0, (cc_picture_t *)0);
}

static int pv_gray(const unsigned char *d, unsigned n) {
    unsigned i = 2;
    if (n > 26 && d[0] == 0x89 && d[1] == 'P') return d[25] == 0 || d[25] == 4; /* IHDR's colour type */
    if (n < 4 || d[0] != 0xff || d[1] != 0xd8) return 0;
    while (i + 9 < n && d[i] == 0xff) {
        unsigned m = d[i + 1];
        if (m == 0xff) {
            ++i;
            continue;
        }
        if (m >= 0xc0 && m <= 0xc2) return d[i + 9] == 1; /* the frame header's component count */
        i += 2 + (d[i + 2] << 8 | d[i + 3]);
    }
    return 0;
}

void pv_colour(const char *path, const void *data, unsigned n, unsigned size) {
    char tmp[HOME_TMP_MAX];
    if (!pv_gray(data, n) || home_tmp_path(tmp, path)) return;
    if (pv_square(path, tmp, size) == 1 && rename(tmp, path)) unlink(tmp);
}

int pv_decode_rect_jpeg(const char *path, unsigned tw, unsigned th, unsigned *out) {
    unsigned char dec[PV_DEC_SIZE] __attribute__((aligned(8)));
    pv_err_t err;
    void *volatile fin = (void *)0;
    unsigned char *volatile row = (unsigned char *)0;
    ar_t *volatile ar = (ar_t *)0;
    volatile int dec_up = 0, ok = 0;
    unsigned w, h, sof, d, ow, oh, n, y;
    unsigned char *line[1];
    pv_dec_out_t o;
    if (!path || !out || !tw || !th || tw > AR_MAX || th > AR_MAX) return 0;
    fin = fopen(path, "rb");
    if (!fin) return 0;
    if (pc_pic_info_fp((void *)fin, &w, &h, &sof) != 1 || (sof != 0xc0 && sof != 0xc1 && sof != 0xc2) || !w || !h ||
        w > 4096 || h > 4096 || (sof == 0xc2 && w * h > PC_COVER_MAX_PX) || fseek((void *)fin, 0, 0) != 0)
        goto done;
    jpeg_std_error(&err);
    *(void **)err.pub = (void *)PV_ERR_EXIT;
    *(void **)dec = &err;
    if (_setjmp(err.jb)) goto done;
    jpeg_CreateDecompress(dec, PV_VERSION, PV_DEC_SIZE);
    dec_up = 1;
    jpeg_stdio_src(dec, fin);
    if (jpeg_read_header(dec, 1) != 1) goto done;
    n = *pv_w(dec, JF_COMPONENTS);
    if (n != 1 && n != 3) goto done;
    for (d = 8; d > 1 && ((w + d - 1) / d < tw || (h + d - 1) / d < th); d >>= 1) {
    }
    *pv_w(dec, JF_SCALE_NUM) = 1;
    *pv_w(dec, JF_SCALE_DEN) = d;
    if (!jpeg_start_decompress(dec)) goto done;
    ow = *pv_w(dec, JF_OUT_WIDTH), oh = *pv_w(dec, JF_OUT_HEIGHT);
    if (!ow || !oh || ow > 4096 || oh > 4096) goto done;
    row = calloc(ow * n, 1);
    ar = calloc(1, sizeof *ar);
    if (!row || !ar || !ar_init((ar_t *)ar, ow, oh, tw, th)) goto done;
    o.out = out, o.size = tw;
    for (y = 0; y < oh; ++y) {
        line[0] = (unsigned char *)row;
        if (jpeg_read_scanlines(dec, line, 1) != 1) goto done;
        ar_push((ar_t *)ar, (unsigned char *)row, n, 0, n == 3 ? 1 : 0, n == 3 ? 2 : 0, n, pv_dec_emit, &o);
    }
    ok = ((ar_t *)ar)->ty == th;
done:
    if (dec_up) jpeg_destroy_decompress(dec);
    free((void *)ar);
    free((void *)row);
    if (fin) fclose((void *)fin);
    return ok;
}
