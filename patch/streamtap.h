/* M1+ Music stream cache tap: the record and path helpers hciplayer's read-only tap writes and demo reads
 * (docs/modules/streamtap.md).
 *
 * Copyright (c) 2026 Xin. MIT licence (see LICENSE).
 *
 * Shared by hciplayer's payload (PEQ_PLAYER) and demo (stock.h): pure header, only basic types.
 */
#pragma once

#define STREAMTAP_CTL "/tmp/m1plus-stream-cache"
#define STREAMTAP_DIR "/mnt/mmc/.m1plus/ne-stream"
#define STREAMTAP_MAGIC "M1ST001" /* 8 bytes with its NUL */
#define STREAMTAP_DONE_MAGIC "M1SD001" /* 8 bytes with its NUL */
#define STREAMTAP_HOST_MAX 64
#define STREAMTAP_URL_MAX 512
#define STREAMTAP_FILE_MAX (512u << 20)
#define STREAMTAP_TOTAL_MAX (2u << 30)
#define STREAMTAP_KILL "/mnt/mmc/m1plus-off" /* the player tap's kill switch */

typedef struct {
    char magic[8];
    unsigned gen, max_file, max_total;
    char host[STREAMTAP_HOST_MAX];
} streamtap_ctl_t;

typedef struct {
    char magic[8];
    unsigned url_hash, gen, size;
    char url[STREAMTAP_URL_MAX];
} streamtap_done_t;

_Static_assert(sizeof(streamtap_ctl_t) == 8 + 12 + STREAMTAP_HOST_MAX, "streamtap control layout");
_Static_assert(sizeof(streamtap_done_t) == 8 + 12 + STREAMTAP_URL_MAX, "streamtap done layout");

/* FNV-1a32 over the URL's bytes (the same hash as ne_cover_hash / m1_fnv). */
static inline unsigned st_url_hash(const char *url) {
    const unsigned char *p = (const unsigned char *)(url ? url : "");
    unsigned h = 2166136261u;
    while (*p) h = (h ^ (unsigned)*p++) * 16777619u;
    return h;
}

/* STREAMTAP_DIR/<hash8>-<gen8>.part|.done; 0 when cap is too small. */
static inline int st_stream_path(char *out, unsigned cap, unsigned hash, unsigned gen, int done) {
    const char *dir = STREAMTAP_DIR;
    unsigned dl = 0, need, n = 0, i, v;
    if (!out) return 0;
    while (dir[dl]) ++dl;
    need = dl + 1 + 8 + 1 + 8 + 5 + 1;
    if (cap < need) return 0;
    for (i = 0; i < dl; ++i) out[n++] = dir[i];
    out[n++] = '/';
    for (i = 0; i < 8; ++i) {
        v = (hash >> (28 - 4 * i)) & 15u;
        out[n++] = (char)(v < 10 ? '0' + v : 'a' + v - 10);
    }
    out[n++] = '-';
    for (i = 0; i < 8; ++i) {
        v = (gen >> (28 - 4 * i)) & 15u;
        out[n++] = (char)(v < 10 ? '0' + v : 'a' + v - 10);
    }
    if (done) {
        out[n++] = '.';
        out[n++] = 'd';
        out[n++] = 'o';
        out[n++] = 'n';
        out[n++] = 'e';
    } else {
        out[n++] = '.';
        out[n++] = 'p';
        out[n++] = 'a';
        out[n++] = 'r';
        out[n++] = 't';
    }
    out[n] = '\0';
    return 1;
}

#ifdef PEQ_PLAYER
int streamtap_read(void *s, char *buf, int len);
#endif
