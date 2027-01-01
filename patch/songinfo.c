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
#include "podcasts.h"
#include "home.h"
#include "i18n.h"
#include "sorttags.h"
#include "storage.h"
#include "lyrics.h"
#include "lyrtag.h"

#define GI_SRC 1100
#define GI_HEAD_BYTES 2048 /* the file's first bytes read, and the bytes after an ID3v2 tag */

/* What the file's first bytes say. */
typedef struct {
    unsigned rate, bits; /* Hz, bits per sample; 0 unknown */
    unsigned ch; /* channels, 0 unknown */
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
    h->ch = (b[20] >> 1 & 7) + 1;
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
            h->ch = gi_le(b + p + 10, 2), h->rate = gi_le(b + p + 12, 4), h->bits = gi_le(b + p + 22, 2);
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
    h->ch = b[p + 11], h->rate = gi_le(b + p + 12, 4);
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
        h->rate = rate, h->ch = b[i + 3] >> 6 == 3 ? 1 : 2;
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
    int sec, kbps, rate, ch, bits; /* TagLib's audio properties, 0 not read */
} gi_rec_t;

static void gi_copy(char *out, unsigned n, const char *s) { snprintf(out, n, "%s", s ? s : ""); }

/* A text for the page: at most max bytes, cut on a character, no blanks around it; control bytes become spaces, lines stay in
 * Comments. The first one set for an id wins. */
static void gi_put(songinfo_meta_t *o, int id, const char *s, unsigned max) {
    unsigned n = 0, i;
    char *to;
    if (!s || o->at[id]) return;
    while (*s && (unsigned char)*s <= ' ') ++s;
    while (s[n] && n < max) ++n;
    if (s[n])
        while (n && m1_utf8_cont(s, n)) --n;
    while (n && (unsigned char)s[n - 1] <= ' ') --n;
    if (!o->used) o->used = 1; /* (place 0 is the empty text) */
    if (!n || o->used + n + 1 > sizeof o->pool) return;
    to = o->pool + o->used;
    for (i = 0; i < n; ++i) to[i] = (unsigned char)s[i] >= ' ' || (s[i] == '\n' && id == GI_COMMENTS) ? s[i] : ' ';
    to[n] = 0;
    for (i = 0; i + 3 <= n; ++i)
        if (gi_eq((const unsigned char *)to + i, "\xe2\x84\x97", 3))
            memcpy(to + i, "(P)", 3); /* the sound recording sign is not in the fonts */
    o->at[id] = o->used, o->used += n + 1;
}

static int gi_int(const char *s) {
    int v = 0;
    while (*s >= '0' && *s <= '9' && v < 100000) v = v * 10 + (*s++ - '0');
    return v;
}

static void gi_num(songinfo_meta_t *o, int id, int v, int of) {
    char t[32];
    if (v <= 0) return;
    if (of >= v)
        snprintf(t, sizeof t, "%d / %d", v, of);
    else
        snprintf(t, sizeof t, "%d", v);
    gi_put(o, id, t, sizeof t);
}

static void gi_date(songinfo_meta_t *o, int id, unsigned t) {
    char s[64];
    if (t < 473385600u) return; /* (1985: a file with no date reads as 1970 or 1980) */
    pc_when(t, 0, s, sizeof s); /* (now 0: always the date with its year) */
    gi_put(o, id, s, sizeof s);
}

static void gi_channels(songinfo_meta_t *o, int n) {
    if (n == 1 || n == 2)
        gi_put(o, GI_CHANNELS, n == 1 ? TR("Mono") : TR("Stereo"), 64);
    else
        gi_num(o, GI_CHANNELS, n, 0);
}

typedef struct {
    gi_rec_t *r;
    songinfo_meta_t *o;
    int tracks, discs;
} gi_look_t;

/* The open file: its audio properties (stock has them read except for MP3, WMA, AAC, DSD and disc images) and the tags stock's
 * record has no field for. */
static void gi_seen(void *file, const st_prop_t *p, void *arg) {
    enum { TRACKS = GI_TEXTS, DISCS };
    static const struct {
        const char *key;
        unsigned char id;
    } want[] = {{"LYRICIST", GI_LYRICIST},
                {"CONDUCTOR", GI_CONDUCTOR},
                {"PRODUCER", GI_PRODUCER},
                {"REMIXER", GI_REMIXER},
                {"BPM", GI_BPM},
                {"GROUPING", GI_GROUPING},
                {"COMPILATION", GI_COMPILATION},
                {"LABEL", GI_LABEL},
                {"ORGANIZATION", GI_LABEL},
                {"TITLESORT", GI_SORT_TITLE},
                {"ARTISTSORT", GI_SORT_ARTIST},
                {"ALBUMSORT", GI_SORT_ALBUM},
                {"ALBUMARTISTSORT", GI_SORT_ALBUM_ARTIST},
                {"COMPOSERSORT", GI_SORT_COMPOSER},
                {"COMMENT", GI_COMMENTS},
                {"DESCRIPTION", GI_COMMENTS}, /* (Vorbis comments) */
                {"COPYRIGHT", GI_COPYRIGHT},
                {"TRACKNUMBER", TRACKS}, /* "6/10" */
                {"TRACKTOTAL", TRACKS},
                {"TOTALTRACKS", TRACKS},
                {"DISCNUMBER", DISCS},
                {"DISCTOTAL", DISCS},
                {"TOTALDISCS", DISCS}};
    gi_look_t *g = arg;
    void *a;
    char **keys, **v, text[640];
    unsigned i, k, j, n;
    if (!p) return; /* (not the pinned library: its objects may differ too) */
    a = taglib_file_audioproperties(file);
    if (a) { /* the getters libtag_c's taglib_audioproperties_* call: bitspersample is Shanling's own addition */
        int (*const *f)(void *) = *(int (*const **)(void *))a;
        g->r->sec = f[3](a), g->r->kbps = f[5](a), g->r->rate = f[6](a), g->r->ch = f[7](a), g->r->bits = f[8](a);
    }
    if (!(keys = p->keys(file))) return;
    for (i = 0; keys[i]; ++i) {
        for (k = 0; k < sizeof want / sizeof want[0] && strcmp(keys[i], want[k].key); ++k) {
        }
        if (k == sizeof want / sizeof want[0] || !(v = p->get(file, keys[i]))) continue;
        for (j = n = 0, text[0] = 0; v[j] && n < sizeof text - 1; ++j)
            n += snprintf(text + n, sizeof text - n, "%s%s", j ? ", " : "", v[j]);
        p->free(v);
        if (want[k].id == TRACKS || want[k].id == DISCS) {
            const char *of = strchr(text, '/');
            int c = of ? gi_int(of + 1) : strcmp(keys[i] + (want[k].id == DISCS ? 4 : 5), "NUMBER") ? gi_int(text) : 0;
            if (c) *(want[k].id == DISCS ? &g->discs : &g->tracks) = c;
        } else if (want[k].id != GI_COMPILATION)
            gi_put(g->o, want[k].id, text, want[k].id == GI_COMMENTS ? sizeof text : 256);
        else if (gi_int(text))
            gi_put(g->o, GI_COMPILATION, TR("Yes"), 64);
    }
    p->free(keys);
}

static void gi_same(songinfo_meta_t *o, int id, const char *name) {
    if (!strcmp(songinfo_text(o, id), name)) o->at[id] = 0;
}

/* The file's own tags, one TagLib open by stock's reader. A folder listing's record has only the file's name: its title,
 * artist and album come from here too. A CUE track's file has the disc's tags, not the track's. */
static void gi_tags(void *rec, gi_rec_t *r, songinfo_meta_t *out) {
    gi_look_t g = {r, out, 0, 0};
    const char *aa;
    char *t;
    if (!r->path[0] || r->cue_start > 0 || r->cue_end > r->cue_start || pc_spoken_path(r->path) ||
        cc_file_size(r->path) <= 0)
        return;
    gi_copy(out->file, sizeof out->file, r->path);
    t = calloc(1, TAGINFO_SIZE);
    if (!t) return;
    st_look(r->path, t, gi_seen, &g);
    if (!cc_str(rec, REC_TITLE)[0] && t[TAGINFO_TITLE]) gi_copy(r->title, sizeof r->title, t + TAGINFO_TITLE);
    if (!r->artist[0]) gi_copy(r->artist, sizeof r->artist, t + TAGINFO_ARTIST);
    if (!r->album[0]) gi_copy(r->album, sizeof r->album, t + TAGINFO_ALBUM);
    aa = t + TAGINFO_ALBUM_ARTIST;
    gi_put(out, GI_ALBUM_ARTIST, aa, 128);
    gi_put(out, GI_COMPOSER, t + TAGINFO_COMPOSER, 256);
    gi_put(out, GI_GENRE, t + TAGINFO_GENRE, 128);
    gi_num(out, GI_YEAR, GI_I(t, TAGINFO_YEAR), 0);
    gi_num(out, GI_TRACK, GI_I(t, TAGINFO_TRACK), g.tracks);
    gi_num(out, GI_DISC, GI_I(t, TAGINFO_DISC), g.discs);
    gi_same(out, GI_SORT_TITLE, r->title), gi_same(out, GI_SORT_ARTIST, r->artist),
        gi_same(out, GI_SORT_ALBUM, r->album);
    gi_same(out, GI_SORT_ALBUM_ARTIST, aa), gi_same(out, GI_SORT_COMPOSER, t + TAGINFO_COMPOSER);
    gi_same(out, GI_SORT_ALBUM_ARTIST, songinfo_text(out, GI_SORT_ARTIST));
    gi_same(out, GI_ALBUM_ARTIST, r->artist);
    free(t);
}

static void gi_modified(const gi_rec_t *r, songinfo_meta_t *out) {
    int dir, mt = 0;
    unsigned kb;
    if (r->path[0] && storage_stat(r->path, &dir, &kb, &mt, 0)) gi_date(out, GI_MODIFIED, (unsigned)mt);
}

/* Track strings, remote/CUE fields and the cover's file from rec. */
static void gi_extract(void *rec, gi_rec_t *r, songinfo_meta_t *out) {
    char file[200];
    gi_copy(r->path, sizeof r->path, cc_str(rec, REC_PATH));
    gi_copy(r->title, sizeof r->title, cc_str(rec, REC_TITLE)[0] ? cc_str(rec, REC_TITLE) : cc_str(rec, REC_NAME));
    gi_copy(r->artist, sizeof r->artist, cc_str(rec, REC_ARTIST));
    gi_copy(r->album, sizeof r->album, cc_str(rec, REC_ALBUM));
    r->cue_start = GI_I(rec, REC_CUE_START), r->cue_end = GI_I(rec, REC_CUE_END);
    if (sbs_track(
            rec, &r->t)) { /* a Navidrome track: its path is the local file (when downloaded), nothing else is a file */
        r->remote = 1;
        gi_put(out, GI_SOURCE, "Navidrome", 64);
        if (!sba_dl_path(r->t.id, r->path, sizeof r->path)) r->path[0] = 0;
        gi_tags(rec, r, out); /* (first: the file says more than the server) */
        gi_modified(r, out);
        gi_num(out, GI_YEAR, (int)r->t.year, 0), gi_num(out, GI_TRACK, (int)r->t.track, 0),
            gi_num(out, GI_DISC, (int)r->t.disc, 0);
        gi_date(out, GI_ADDED, r->t.created);
        if (sba_track_cover(r->t.album_id, r->t.cover, file, sizeof file, 0) == 1) /* (the album's file; never asks) */
            snprintf(r->cover, sizeof r->cover, "file://%s", file);
    } else if (tds_track(rec, &r->td)) { /* (no file: its path means nothing to the user) */
        r->tidal = 1, r->path[0] = 0;
        gi_put(out, GI_SOURCE, "TIDAL", 64);
        gi_num(out, GI_YEAR, r->td.year, 0), gi_num(out, GI_TRACK, r->td.track, 0), gi_num(out, GI_DISC, r->td.disc, 0);
        if (tda_cover_get(r->td.cover, file, sizeof file) >= 0) /* (0: asked for, the page waits for the file) */
            snprintf(r->cover, sizeof r->cover, "file://%s", file);
    } else {
        gi_tags(rec, r, out);
        gi_date(out, GI_ADDED, (unsigned)GI_I(rec, REC_TIME_CREATE));
        gi_modified(r, out);
        /* the cover: the file of the track's own artist and album, else the library album record of that name's (a collab shows the album's cover): one targeted query, none when the
         * own file is there or the track has no album tag; a record with no file shows the placeholder like the own key */
        if (!cc_url(r->cover, cc_key_of(r->artist, r->album))) {
            unsigned rep = cc_album_rep_key(r->album);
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

/* TagLib's depth means nothing for a lossy file, and 16 for an .m4a can be AAC or ALAC. */
static int gi_real_bits(const char *fmt, int bits) {
    static const char *const whole[] = {"APE", "WV", "AIFF", "AIF", "AIFC", "TTA"};
    unsigned i;
    for (i = 0; i < sizeof whole / sizeof whole[0]; ++i)
        if (!strcmp(fmt, whole[i])) return bits;
    return !strcmp(fmt, "M4A") && bits > 16 ? bits : 0;
}

/* Probe format, sample rate, bit depth, bitrate, duration and file size from r into formatted strings. */
static void gi_probe_fields(const gi_rec_t *r, char fmt[16], char rate[32], char bits[16], char br[24], char dur[16],
                            char size[24], songinfo_meta_t *out) {
    gi_head_t h;
    unsigned sec = 0;
    long sz;
    int whole = r->cue_start <= 0 && r->cue_end <= r->cue_start, cue_dur = r->cue_end > r->cue_start;
    fmt[0] = rate[0] = bits[0] = br[0] = dur[0] = size[0] = 0;
    memset(&h, 0, sizeof h);
    if (r->tidal) {
        gi_tidal_fields(&r->td, fmt, rate, bits, br);
        if (r->td.seconds) gi_time_text(dur, r->td.seconds);
        return;
    }
    if (r->remote) { /* the server's data; the file's own bytes only when it is on the card (what the server leaves out) */
        const sba_track_t *t = &r->t;
        unsigned k;
        for (k = 0; t->suffix[k] && k < 7; ++k)
            fmt[k] = (char)(t->suffix[k] >= 'a' && t->suffix[k] <= 'z' ? t->suffix[k] - 32 : t->suffix[k]);
        fmt[k] = 0;
        h.rate = t->sample_rate, h.bits = t->bit_depth;
        sz = t->size;
        if (r->path[0]) { /* downloaded */
            gi_head_t fh;
            gi_read_head(r->path, !strcmp(fmt, "MP3") || !strcmp(fmt, "MP2"), &fh);
            if (!h.rate) h.rate = fh.rate, h.bits = fh.bits;
            h.ch = fh.ch;
            if (!sz) sz = cc_file_size(r->path);
            if (sz < 0 || sz > 0x7fffffff) sz = 0;
        }
        sec = t->seconds ? t->seconds : r->sec > 0 ? (unsigned)r->sec : 0;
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
            if (v < 0)
                v = h.flac && h.rate ? (int)gi_div36(h.hi, h.lo, h.rate) : r->sec > 0 ? r->sec : dur_probe(r->path);
            sec = v > start ? (unsigned)(v - start) : 0;
        }
    }
    if (!h.rate && r->rate > 0) h.rate = r->rate, h.bits = gi_real_bits(fmt, r->bits);
    if (!h.ch && r->ch > 0) h.ch = r->ch;
    if (h.rate) {
        gi_rate_text(rate, h.rate);
        if (h.bits && h.bits <= 32) *gi_s(gi_u(bits, h.bits, 0), "-bit") = 0;
    }
    if (r->remote && r->t.bitrate)
        *gi_s(gi_u(br, r->t.bitrate, 0), " kbps") = 0; /* (the server's own figure) */
    else if (r->kbps > 0)
        *gi_s(gi_u(br, (unsigned)r->kbps, 0), " kbps") = 0;
    else if (whole && sec &&
             sz) { /* the file's average: its bytes over its length (a CUE track's length is not the file's) */
        *gi_s(gi_u(br, (((unsigned)sz / sec) * 8 + 500) / 1000, 0), " kbps") = 0;
    }
    gi_channels(out, (int)h.ch);
    if (sec) gi_time_text(dur, sec);
    if (sz) songinfo_size(size, (unsigned)sz);
}

int songinfo_probe(void *rec, songinfo_meta_t *out) {
    gi_rec_t *r;
    if (!rec || !out) return -1;
    memset(out, 0, sizeof *out);
    r = (gi_rec_t *)calloc(1, sizeof *r);
    if (!r) return -1;
    gi_extract(rec, r, out);
    gi_copy(out->title, sizeof out->title, r->title);
    gi_copy(out->artist, sizeof out->artist, r->artist);
    gi_copy(out->album, sizeof out->album, r->album);
    songinfo_place(out->path, sizeof out->path, r->path);
    gi_copy(out->cover, sizeof out->cover, r->cover);
    gi_probe_fields(r, out->fmt, out->rate, out->bits, out->br, out->dur, out->size, out);
    free(r);
    return 0;
}

/* GBK / GB18030 text as UTF-8, a few lines (or a part of a long one) at a time: stock's converter takes three times the text on
 * the stack. Frees t. */
static char *gi_gbk(char *t, unsigned n) {
    enum { PIECE = 1024 };
    const unsigned char *b = (const unsigned char *)t;
    char *o = calloc(3, n + PIECE + 1), *to = o;
    unsigned i, k, w, line;
    for (i = 0; o && i < n; i += k) {
        for (k = line = 0; i + k < n; k += w) {
            w = b[i + k] < 0x80 || i + k + 1 >= n ? 1 : b[i + k + 1] >= '0' && b[i + k + 1] <= '9' ? 4 : 2;
            if (w > n - i - k) w = n - i - k;
            if (k + w > PIECE) break;
            if (b[i + k] == '\n') line = k + 1;
        }
        if (i + k < n && line) k = line;
        memcpy(to, t + i, k), to[k] = 0;
        toolsIconvConvertNew(to, "UTF-8", "GB18030");
        to += strlen(to);
    }
    free(t);
    return o;
}

/* The words of a text as lt_read gives it, which is freed. */
static char *gi_words(char *t, unsigned bytes, int raw) {
    enum { ROWS = 1000 };
    ly_row *row;
    char *o = (char *)0, *to, *p, *q;
    unsigned len = 1;
    int i, n, plain, gap = 0;
    if (raw) t = gi_gbk(t, bytes);
    if (!t) return t;
    row = calloc(ROWS, sizeof *row);
    for (p = q = t; *p; ++p) /* (ly_lrc_rows takes a CR LF for two line ends) */
        if (*p != '\r') *q++ = *p;
    *q = 0;
    n = row ? ly_lrc_rows(t, row, ROWS, &plain) : 0;
    for (i = 0; i < n; ++i) len += strlen(row[i].text) + 2;
    to = o = n ? calloc(len, 1) : (char *)0;
    for (i = 0; o && i < n; ++i) {
        char *at = to > o ? to + 1 + gap : to; /* (one blank line, however many there are) */
        ly_words(row[i].text, at, (int)strlen(row[i].text) + 1, (lvn_word *)0, 0);
        if (!*at) {
            gap = to > o;
            continue;
        }
        while (to < at) *to++ = '\n';
        to += strlen(to), gap = 0;
    }
    free(row);
    free(t);
    if (o && !*o) free(o), o = (char *)0;
    return o;
}

char *songinfo_lyrics(const char *path) {
    unsigned n = 0;
    int raw = 0;
    char *t = lt_beside(path, &n, &raw);
    if (!t) t = lt_read(path, &n, &raw);
    return t ? gi_words(t, n, raw) : (char *)0;
}

char *songinfo_sent(void *rec, int own) {
    sba_track_t s;
    td_track_t d;
    unsigned n = 0;
    int raw = 0;
    char *t = (char *)0;
    if (sbs_track(rec, &s)) /* (by its id: lt_track knows the path of a queue's record, not of a list's) */
        t = sba_lyrics(s.id, &n);
    else if (tds_track(rec, &d))
        t = tda_lyrics(d.id, &n);
    if (!t && !own) t = lt_track(rec, &n, &raw); /* (a cached song's own) */
    return t ? gi_words(t, n, raw) : (char *)0;
}

int songinfo_open(void *rec) { return rec ? lvsonginfo_open(rec) : -1; }
