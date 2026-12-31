/* M1+ Music Get Info: what the page behind the track rows' "..." sheet shows (docs/modules/songinfo.md); patch/lvextra_pages.c
 * is the page. Everything is read once when it opens: the file's first bytes (one read of 2 KB, a second after an ID3v2 tag:
 * FLAC STREAMINFO, the WAV fmt chunk, the Ogg Vorbis identification header or the first MPEG frame), its size, and the
 * duration (the durations table, else FLAC's own total, else TagLib's length of this one file). Nothing is written.
 */
#include "offsets.inc"
#include "stock.h"
#include "common.h"
#include "covercache.h"
#include "durations.h"
#include "songinfo.h"
#include "sbsrc.h"
#include "tdsrc.h"
#include "lvextra_pages.h"

#define GI_SRC 1100
#define GI_HEAD_BYTES 2048 /* the file's first bytes read, and the bytes after an ID3v2 tag */

/* What the file's first bytes say. */
typedef struct {
    unsigned rate, bits; /* Hz, bits per sample; 0 unknown */
    unsigned hi, lo; /* FLAC: the total samples, 36 bits (hi 4 bits) */
    int flac;
} gi_head_t;

#define GI_I(w, off) (*(int *)((char *)(w) + (off)))

/* ---- the file's first bytes */
static int gi_eq(const unsigned char *b, const char *s, unsigned n) {
    unsigned i;
    for (i = 0; i < n; ++i)
        if (b[i] != (unsigned char)s[i]) return 0;
    return 1;
}

static unsigned gi_be(const unsigned char *p, int n) {
    unsigned v = 0;
    while (n-- > 0) v = v << 8 | *p++;
    return v;
}

static unsigned gi_le(const unsigned char *p, int n) {
    unsigned v = 0;
    p += n;
    while (n-- > 0) v = v << 8 | *--p;
    return v;
}

/* "fLaC", then the STREAMINFO block (type 0, 34 bytes) first: 20 bits of rate, 3 of channels - 1, 5 of bits - 1, 36 of total samples from byte 18. */
static int gi_flac(const unsigned char *b, unsigned n, gi_head_t *h) {
    if (n < 26 || !gi_eq(b, "fLaC", 4) || (b[4] & 0x7f) || gi_be(b + 5, 3) != 34) return 0;
    h->rate = (unsigned)b[18] << 12 | (unsigned)b[19] << 4 | b[20] >> 4;
    h->bits = (((unsigned)b[20] & 1) << 4 | b[21] >> 4) + 1;
    h->hi = b[21] & 15, h->lo = gi_be(b + 22, 4);
    h->flac = 1;
    return h->rate != 0;
}

/* RIFF WAVE: the fmt chunk (tag 2, channels 2, rate 4, byte rate 4, block align 2, bits 2) among the chunks that fit in the bytes read. */
static int gi_wav(const unsigned char *b, unsigned n, gi_head_t *h) {
    unsigned p = 12, sz;
    if (n < 28 || !gi_eq(b, "RIFF", 4) || !gi_eq(b + 8, "WAVE", 4)) return 0;
    while (p + 8 <= n) {
        sz = gi_le(b + p + 4, 4);
        if (gi_eq(b + p, "fmt ", 4)) {
            if (sz < 16 || p + 24 > n) return 0;
            h->rate = gi_le(b + p + 12, 4), h->bits = gi_le(b + p + 22, 2);
            return h->rate != 0;
        }
        if (sz > n) return 0;
        p += 8 + sz + (sz & 1);
    }
    return 0;
}

/* Ogg Vorbis: the first page's first packet is the identification header (0x01 "vorbis", version 4, channels 1, rate 4). */
static int gi_ogg(const unsigned char *b, unsigned n, gi_head_t *h) {
    unsigned p;
    if (n < 40 || !gi_eq(b, "OggS", 4)) return 0;
    p = 27u + b[26];
    if (p + 16 > n || !gi_eq(b + p, "\1vorbis", 7)) return 0;
    h->rate = gi_le(b + p + 12, 4);
    return h->rate != 0;
}

/* The first MPEG audio frame header (11 sync bits, a valid version, layer, bitrate and rate index) whose next frame, when it starts inside the bytes read, has a header of the same
 * version, layer and rate: its sample rate. Only for an MPEG file's extension (other containers can hold such bytes in any box). */
static int gi_mpeg(const unsigned char *b, unsigned n, gi_head_t *h) {
    static const unsigned short T[3][3] = {{44100, 48000, 32000}, {22050, 24000, 16000}, {11025, 12000, 8000}};
    static const unsigned short K[5][14] = {/* kbps of bitrate index 1..14: V1 L1, V1 L2, V1 L3, V2 L1, V2 L2/L3 */
                                            {32, 64, 96, 128, 160, 192, 224, 256, 288, 320, 352, 384, 416, 448},
                                            {32, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320, 384},
                                            {32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320},
                                            {32, 48, 56, 64, 80, 96, 112, 128, 144, 160, 176, 192, 224, 256},
                                            {8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160}};
    unsigned i, j, ver, lay, br, sr, rate, kbps, len, pad;
    for (i = 0; i + 4 <= n; ++i) {
        if (b[i] != 0xff || (b[i + 1] & 0xe0) != 0xe0) continue;
        ver = b[i + 1] >> 3 & 3, lay = b[i + 1] >> 1 & 3, br = b[i + 2] >> 4, sr = b[i + 2] >> 2 & 3,
        pad = b[i + 2] >> 1 & 1;
        if (ver == 1 || !lay || !br || br == 15 || sr == 3) continue;
        rate = T[ver == 3 ? 0 : ver == 2 ? 1 : 2][sr];
        kbps = K[ver == 3 ? 3 - lay : lay == 3 ? 3 : 4][br - 1];
        if (lay == 3) /* layer I: 4-byte slots */
            len = (12000 * kbps / rate + pad) * 4;
        else
            len = (lay == 1 && ver != 3 ? 72000 : 144000) * kbps / rate + pad;
        j = i + len;
        if (j + 4 <= n &&
            (b[j] != 0xff || (b[j + 1] & 0xfe) != (b[i + 1] & 0xfe) || (b[j + 2] & 0x0c) != (b[i + 2] & 0x0c)))
            continue;
        h->rate = rate;
        return 1;
    }
    return 0;
}

static int gi_any(const unsigned char *b, unsigned n, int mpeg, gi_head_t *h) {
    return gi_flac(b, n, h) || gi_wav(b, n, h) || gi_ogg(b, n, h) || (mpeg && gi_mpeg(b, n, h));
}

/* mpeg: the file's extension is an MPEG audio one (gi_mpeg). */
static void gi_read_head(const char *path, int mpeg, gi_head_t *h) {
    unsigned char b[GI_HEAD_BYTES];
    int fd, n;
    memset(h, 0, sizeof *h);
    fd = open(path, 0, 0);
    if (fd < 0) return;
    n = read(fd, b, sizeof b);
    if (n >= 10 &&
        gi_eq(
            b, "ID3",
            3)) { /* an ID3v2 tag first: 10 bytes of header, a synchsafe size, a 10 byte footer when flag 0x10 is set */
        long off = 10 +
                   (long)((unsigned)(b[6] & 0x7f) << 21 | (unsigned)(b[7] & 0x7f) << 14 | (unsigned)(b[8] & 0x7f) << 7 |
                          (b[9] & 0x7f)) +
                   (b[5] & 0x10 ? 10 : 0);
        n = lseek(fd, off, 0) == off ? read(fd, b, sizeof b) : 0;
    }
    if (n > 0) gi_any(b, (unsigned)n, mpeg, h);
    close(fd);
}

/* seconds = (hi * 2^32 + lo) / rate by long division (no 64-bit divide in the payload). */
static unsigned gi_div36(unsigned hi, unsigned lo, unsigned rate) {
    unsigned rem = hi % rate, q = 0, i;
    for (i = 0; i < 32; ++i) {
        rem = rem << 1 | (lo >> (31 - i) & 1);
        q <<= 1;
        if (rem >= rate) rem -= rate, q |= 1;
    }
    return q;
}

/* ---- the texts */
/* v in decimal, zero-padded to width digits, at o; the end. */
static char *gi_u(char *o, unsigned v, int width) {
    char t[12];
    int n = 0;
    do t[n++] = (char)('0' + v % 10);
    while ((v /= 10) != 0);
    while (n < width) t[n++] = '0';
    while (n) *o++ = t[--n];
    return o;
}

static char *gi_s(char *o, const char *s) {
    while (*s) *o++ = *s++;
    return o;
}

/* 44100 -> "44.1 kHz", 48000 -> "48 kHz", 22050 -> "22.05 kHz". */
static void gi_rate_text(char *out, unsigned rate) {
    char *o = gi_u(out, rate / 1000, 0);
    unsigned f = rate % 1000;
    if (f) {
        *o++ = '.';
        o = gi_u(o, f, 3);
        while (o[-1] == '0') --o;
    }
    *gi_s(o, " kHz") = 0;
}

/* 3 min 5 s -> "3:05", 1 h 2 min 3 s -> "1:02:03". */
static void gi_time_text(char *out, unsigned sec) {
    char *o = out;
    if (sec >= 3600) {
        o = gi_u(o, sec / 3600, 0);
        *o++ = ':';
        o = gi_u(o, sec / 60 % 60, 2);
    } else
        o = gi_u(o, sec / 60, 0);
    *o++ = ':';
    o = gi_u(o, sec % 60, 2);
    *o = 0;
}

/* Decimal units like the desktop's: "12.3 MB", "1.25 GB", "845 KB". */
void songinfo_size(char out[24], unsigned sz) {
    char *o = out;
    if (sz >= 1000000000u) {
        unsigned t = (sz + 5000000u) / 10000000u; /* hundredths of a GB */
        o = gi_u(o, t / 100, 0), *o++ = '.', o = gi_u(o, t % 100, 2), o = gi_s(o, " GB");
    } else if (sz >= 1000000u) {
        unsigned t = (sz + 50000u) / 100000u; /* tenths of an MB */
        o = gi_u(o, t / 10, 0), *o++ = '.', o = gi_u(o, t % 10, 0), o = gi_s(o, " MB");
    } else if (sz >= 1000u)
        o = gi_u(o, (sz + 500) / 1000, 0), o = gi_s(o, " KB");
    else
        o = gi_u(o, sz, 0), o = gi_s(o, " B");
    *o = 0;
}

void songinfo_place(char *out, unsigned n, const char *path) {
    const char *disk = gi_eq((const unsigned char *)path, "/mnt/mmc/", 9)   ? "SD:"
                       : gi_eq((const unsigned char *)path, "/mnt/usb/", 9) ? "OTG:"
                                                                            : "";
    snprintf(out, n, "%s%s", disk, path + (*disk ? 8 : 0));
}

/* The upper-case extension of the file name ("flac" -> "FLAC"), at most 7 letters; empty when there is none. */
static void gi_format_text(char *out, const char *path) {
    const char *dot = (const char *)0, *p;
    unsigned n = 0;
    out[0] = 0;
    for (p = path; *p; ++p) { /* the last '.' after the last '/' */
        if (*p == '/')
            dot = (const char *)0;
        else if (*p == '.')
            dot = p;
    }
    if (!dot || !dot[1]) return;
    for (++dot; *dot && n < 7; ++dot, ++n) out[n] = (char)(*dot >= 'a' && *dot <= 'z' ? *dot - 32 : *dot);
    out[n] = 0;
    if (*dot) out[0] = 0; /* (a longer one is not an extension) */
}

typedef struct {
    char title[200], artist[200], album[200], path[GI_SRC];
    int cue_start, cue_end;
    int remote; /* a Navidrome track: t is its row, the page takes its facts from the server's data (and the local file once downloaded) */
    char cover[208]; /* the cover's cache file as an image name, "" when there is none */
    sba_track_t t;
    int tidal; /* a TIDAL track: td is its row */
    td_track_t td;
} gi_rec_t;

static void gi_copy(char *out, unsigned n, const char *s) { snprintf(out, n, "%s", s ? s : ""); }

/* Track strings, remote/CUE fields and the cover's file from rec. */
static void gi_extract(void *rec, gi_rec_t *r) {
    char file[200];
    gi_copy(r->path, sizeof r->path, cc_str(rec, REC_PATH));
    gi_copy(r->title, sizeof r->title, cc_str(rec, REC_TITLE)[0] ? cc_str(rec, REC_TITLE) : cc_str(rec, REC_NAME));
    gi_copy(r->artist, sizeof r->artist, cc_str(rec, REC_ARTIST));
    gi_copy(r->album, sizeof r->album, cc_str(rec, REC_ALBUM));
    r->cue_start = GI_I(rec, REC_CUE_START), r->cue_end = GI_I(rec, REC_CUE_END);
    if (sbs_track(
            rec, &r->t)) { /* a Navidrome track: its path is the local file (when downloaded), nothing else is a file */
        r->remote = 1;
        if (!sba_dl_path(r->t.id, r->path, sizeof r->path)) r->path[0] = 0;
        if (sba_track_cover(r->t.album_id, r->t.cover, file, sizeof file, 0) == 1) /* (the album's file; never asks) */
            snprintf(r->cover, sizeof r->cover, "file://%s", file);
    } else if (tds_track(rec, &r->td)) { /* (no file: its path means nothing to the user) */
        r->tidal = 1, r->path[0] = 0;
        if (tda_cover_get(r->td.cover, file, sizeof file) >= 0) /* (0: asked for, the page waits for the file) */
            snprintf(r->cover, sizeof r->cover, "file://%s", file);
    } else {
        /* the cover: the file of the track's own artist and album, else the library album record of that name's (a collab shows the album's cover): one targeted query, none when the
         * own file is there or the track has no album tag; a record with no file shows the placeholder like the own key */
        if (!cc_url(r->cover, cc_album_key(rec))) {
            unsigned rep = cc_album_rep_key(cc_str(rec, REC_ALBUM));
            if (!rep || !cc_url(r->cover, rep)) r->cover[0] = 0;
        }
    }
}

/* The specs of the file on the card, else of the stream once played at the current quality, else what the chosen
 * Streaming Quality implies. */
static void gi_tidal_fields(const td_track_t *t, char fmt[16], char rate[32], char bits[16], char br[24]) {
    td_stream_info_t info;
    int q = tda_quality_get();
    if (tda_stream_info(t->id, &info)) {
        int aac = !strcmp(info.codec, "AAC") || !strcmp(info.quality, "LOW") || !strcmp(info.quality, "HIGH");
        gi_copy(fmt, 16, info.codec[0] ? info.codec : (aac ? "AAC" : "FLAC"));
        if (info.sample_rate) gi_rate_text(rate, info.sample_rate);
        if (info.bit_depth && info.bit_depth <= 32) *gi_s(gi_u(bits, info.bit_depth, 0), "-bit") = 0;
        if (aac) {
            if (!strcmp(info.quality, "LOW"))
                gi_copy(br, 24, "96 kbps");
            else if (!strcmp(info.quality, "HIGH"))
                gi_copy(br, 24, "320 kbps");
        }
        if (aac || rate[0] || bits[0]) return;
    }
    if (q < TD_Q_LOSSLESS) {
        gi_copy(fmt, 16, "AAC"), gi_copy(br, 24, q == TD_Q_LOW ? "96 kbps" : "320 kbps");
        return;
    }
    gi_copy(fmt, 16, "FLAC");
    if (q == TD_Q_LOSSLESS || !t->hires) gi_copy(rate, 32, "44.1 kHz"), gi_copy(bits, 16, "16-bit");
}

/* Probe format, sample rate, bit depth, bitrate, duration and file size from r into formatted strings. */
static void gi_probe_fields(const gi_rec_t *r, char fmt[16], char rate[32], char bits[16], char br[24], char dur[16],
                            char size[24]) {
    gi_head_t h;
    unsigned sec = 0;
    long sz;
    int whole = r->cue_start <= 0 && r->cue_end <= r->cue_start, cue_dur = r->cue_end > r->cue_start;
    fmt[0] = rate[0] = bits[0] = br[0] = dur[0] = size[0] = 0;
    if (r->tidal) {
        gi_tidal_fields(&r->td, fmt, rate, bits, br);
        if (r->td.seconds) gi_time_text(dur, r->td.seconds);
        return;
    }
    if (r->remote) { /* the server's data; the file's own bytes only when it is on the card (what the server leaves out) */
        const sba_track_t *t = &r->t;
        unsigned k;
        memset(&h, 0, sizeof h);
        for (k = 0; t->suffix[k] && k < 7; ++k)
            fmt[k] = (char)(t->suffix[k] >= 'a' && t->suffix[k] <= 'z' ? t->suffix[k] - 32 : t->suffix[k]);
        fmt[k] = 0;
        h.rate = t->sample_rate, h.bits = t->bit_depth;
        sz = t->size;
        if (r->path[0]) { /* downloaded */
            gi_head_t fh;
            gi_read_head(r->path, !strcmp(fmt, "MP3") || !strcmp(fmt, "MP2"), &fh);
            if (!h.rate) h.rate = fh.rate, h.bits = fh.bits;
            if (!sz) sz = cc_file_size(r->path);
            if (sz < 0 || sz > 0x7fffffff) sz = 0;
        }
        sec = t->seconds;
    } else {
        gi_format_text(fmt, r->path);
        gi_read_head(r->path,
                     !strcmp(fmt, "MP3") || !strcmp(fmt, "MP2") || !strcmp(fmt, "MP1") || !strcmp(fmt, "MPA") ||
                         !strcmp(fmt, "MPGA"),
                     &h);
        sz = cc_file_size(r->path);
        if (sz < 0 || sz > 0x7fffffff) sz = 0;
        if (cue_dur) { /* a CUE track with both ends: nothing to measure */
            sec = (unsigned)(r->cue_end - r->cue_start);
        } else if (
            sz) { /* the table (this size), else FLAC's own total, else TagLib's length of this one file; less a CUE track's start */
            int v, start = r->cue_start > 0 ? r->cue_start : 0;
            dur_acquire();
            v = dur_file(r->path, (unsigned)sz);
            dur_release();
            if (v < 0) v = h.flac && h.rate ? (int)gi_div36(h.hi, h.lo, h.rate) : dur_probe(r->path);
            sec = v > start ? (unsigned)(v - start) : 0;
        }
    }
    if (h.rate) {
        gi_rate_text(rate, h.rate);
        if (h.bits && h.bits <= 32) *gi_s(gi_u(bits, h.bits, 0), "-bit") = 0;
    }
    if (r->remote && r->t.bitrate)
        *gi_s(gi_u(br, r->t.bitrate, 0), " kbps") = 0; /* (the server's own figure) */
    else if (whole && sec &&
             sz) { /* the file's average: its bytes over its length (a CUE track's length is not the file's) */
        *gi_s(gi_u(br, (((unsigned)sz / sec) * 8 + 500) / 1000, 0), " kbps") = 0;
    }
    if (sec) gi_time_text(dur, sec);
    if (sz) songinfo_size(size, (unsigned)sz);
}

int songinfo_probe(void *rec, songinfo_meta_t *out) {
    gi_rec_t *r;
    if (!rec || !out) return -1;
    memset(out, 0, sizeof *out);
    r = (gi_rec_t *)calloc(1, sizeof *r);
    if (!r) return -1;
    gi_extract(rec, r);
    gi_copy(out->title, sizeof out->title, r->title);
    gi_copy(out->artist, sizeof out->artist, r->artist);
    gi_copy(out->album, sizeof out->album, r->album);
    songinfo_place(out->path, sizeof out->path, r->path);
    gi_copy(out->cover, sizeof out->cover, r->cover);
    gi_probe_fields(r, out->fmt, out->rate, out->bits, out->br, out->dur, out->size);
    free(r);
    return 0;
}

int songinfo_open(void *rec) { return rec ? lvsonginfo_open(rec) : -1; }
