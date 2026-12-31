/* The LVGL Now Playing page's track information, stock side (docs/modules/lvgl-player.md "Now Playing"): what the stock-drawn page
 * has on its third page, from the player's stream record, the tags demo has read and the file. patch/lvgl/lvinf.c draws it. */
#include "offsets.inc"
#include "stock.h"
#include "i18n.h"
#include "common.h"
#include "covercache.h"
#include "entries.h"
#include "fnv.h"
#include "podcasts.h"
#include "sbapi.h"
#include "libsrc.h"
#include "tdapi.h"
#include "sbnet.h"
#include "songinfo.h"
#include "xfade.h"
#include "lvlyr.h"

static struct {
    unsigned sig, track;
    long size; /* the file's bytes */
    unsigned used;
    char text[1536]; /* the values */
} lvin __attribute__((section(".scratch")));

static const char *lvin_put(const char *s) {
    char *at = lvin.text + lvin.used;
    unsigned room = sizeof lvin.text - lvin.used, n = 0;
    while (s[n] && n + 1 < room) ++n;
    while (n && s[n] && ((unsigned char)s[n] & 0xc0) == 0x80) --n; /* (whole characters) */
    memcpy(at, s, n);
    at[n] = 0;
    lvin.used += n + (n + 1 < room);
    return at;
}

static void lvin_row(lvn_info *i, const char *key, const char *val) {
    if (*val && i->n < LVI_ROWS) i->key[i->n] = key, i->val[i->n++] = lvin_put(val);
}

/* The file's folder as stock writes it: "SD:/Music/...". */
static const char *lvin_place(const char *path) {
    char dir[512];
    unsigned n, cut = 0;
    songinfo_place(dir, sizeof dir, path);
    n = (unsigned)strlen(dir);
    while (n && !cut)
        if (dir[--n] == '/') cut = n;
    dir[cut && dir[cut - 1] == ':' ? cut + 1 : cut] = 0;
    return lvin_put(dir);
}

static const char *lvin_srv_host(void) {
    const char *u = sba_url(), *auth = u, *e, *at, *host;
    char out[128];
    unsigned n;
    while (*auth && !(auth[0] == ':' && auth[1] == '/' && auth[2] == '/')) ++auth;
    auth = *auth ? auth + 3 : u;
    for (e = auth; *e && *e != '/'; ++e) {
    }
    for (host = at = auth; at < e; ++at)
        if (*at == '@') host = at + 1;
    if (host == e) return lvin_put(TR("Unknown"));
    n = (unsigned)(e - host);
    if (n >= sizeof out) n = sizeof out - 1;
    memcpy(out, host, n);
    out[n] = 0;
    return lvin_put(out);
}

static void lvin_look(lvn_info *i, void *rec, int again, const int *in) {
    const char *id3 = (const char *)PLAYSONG_ID3INFO, *path = cc_str(rec, REC_PATH);
    int rec_id = I(rec, REC_ID), td_stream = td_is_path(path) || tda_rec_track(rec_id)[0] != 0,
        srv_stream = rec_id <= -2 && sbn_http_url(path) && sba_rec_track(rec_id)[0] != 0;
    int rate, bits, kbps, out = xfade_out_rate(), tags = !strcmp(id3, path), k;
    const char *codec = (const char *)in + PLAYINFO_FMT;
    char t[48], full[48], alt[24];
    td_stream_info_t tdinfo;
    unsigned sig, track = cc_fnv(FNV_SEED, path);
    rate = in[PLAYINFO_RATE / 4], bits = in[PLAYINFO_BITS / 4], kbps = in[PLAYINFO_BITRATE / 4] / 1000;
    if (td_stream && (rate <= 0 || bits <= 0)) {
        const char *tid = td_is_path(path) ? path + 5 : tda_rec_track(rec_id);
        if (tda_stream_info(tid, &tdinfo)) {
            if (rate <= 0 && tdinfo.sample_rate) rate = (int)tdinfo.sample_rate;
            if (bits <= 0 && tdinfo.bit_depth) bits = (int)tdinfo.bit_depth;
            if (!*codec && tdinfo.codec[0]) codec = tdinfo.codec;
        }
    }
    sig = cc_fnv(track, codec);
    {
        int part[5] = {rate, bits, kbps, out, tags};
        for (k = 0; k < 5; ++k) sig = (sig ^ (unsigned)part[k]) * FNV_PRIME;
    }
    if (sig == lvin.sig && !again) return;
    if (track != lvin.track) lvin.track = track, lvin.size = *path == '/' ? cc_file_size(path) : 0;
    lvin.sig = sig, lvin.used = 0;
    i->track = track, i->n = 0, i->alt = i->place = (const char *)0, i->badge = 0, ++i->gen;
    if (rate > 0) {
        lvin_row(i, TR("Format"), codec);
        if (i->n) i->badge = tape_badge(rec, in); /* (it stands on the first row) */
        k = (rate + 50) / 100;
        snprintf(t, sizeof t, k % 10 ? "%d.%d kHz" : "%d kHz", k / 10, k % 10);
        k = np_resampled(t, out, full, alt);
        if (k) i->alt = lvin_put(alt), i->alt_row = i->n;
        lvin_row(i, TR("Sample Rate"), k ? full : t);
        if (bits > 0) snprintf(t, sizeof t, "%d-bit", bits), lvin_row(i, TR("Bit Depth"), t);
        if (kbps > 0) snprintf(t, sizeof t, "%d kbps", kbps), lvin_row(i, TR("Bitrate"), t);
    }
    {
        const char *alb = cc_str(rec, REC_ALBUM);
        if (!alb[0] && tags) alb = id3 + 0x404; /* PLAYSONG_ID3INFO album for Folder tracks */
        lvin_row(i, TR("album"), alb);
    }
    if (tags && !pc_spoken_path(path)) {
        int year = *(const int *)(id3 + ID3_YEAR);
        lvin_row(i, TR("Genre"), id3 + ID3_GENRE);
        if (year > 0) snprintf(t, sizeof t, "%d", year), lvin_row(i, TR("Year"), t);
    }
    if (td_stream) {
        i->place_key = TR("player_location"), i->place = "TIDAL"; /* (its size is not known) */
    } else if (srv_stream) {
        unsigned bytes = sba_rec_size(rec_id);
        if (bytes) {
            songinfo_size(t, bytes);
            lvin_row(i, TR("File Size"), t);
        } else
            lvin_row(i, TR("File Size"), TR("Unknown"));
        i->place_key = TR("player_location"), i->place = lvin_srv_host();
    } else {
        if (lvin.size > 0) {
            songinfo_size(t, (unsigned)lvin.size);
            lvin_row(i, TR("File Size"), t);
        }
        if (*path == '/') i->place_key = TR("player_location"), i->place = lvin_place(path);
    }
}

int lvin_update(lvn_model *m, int mode, char codec[24], char val[32], void *rec, int again) {
    char nc[24] = "", nv[32] = "";
    int in[PLAYINFO_SIZE / 4], ng = 0, nl = 0;
    if (rec || mode == 2) {
        memset(in, 0, sizeof in);
        mclGetInfo(in);
        ((char *)in)[PLAYINFO_BITS - 1] = 0;
        if (rec) lvin_look(&m->info, rec, again, in);
    }
    if (mode == 1) {
        int pos = mclGetPlayPos();
        void *q = *(void **)PLAY_QUEUE;
        unsigned n = q ? deque_size(q) : 0;
        if (n >= 2 && pos >= 0 && (unsigned)pos < n) snprintf(nv, sizeof nv, "%u/%u", (unsigned)pos + 1, n);
    } else if (mode == 2) {
        int rate, bits, kbps, dsd, lossless;
        char *fmt = (char *)in + PLAYINFO_FMT, n[32] = "";
        unsigned rk;
        rate = in[PLAYINFO_RATE / 4], bits = in[PLAYINFO_BITS / 4], kbps = in[PLAYINFO_BITRATE / 4] / 1000;
        if (!*fmt) return 0; /* keep previous while player transitions */
        rk = rate > 0 ? (unsigned)((rate + 50) / 100) : 0;
        dsd = bits == 1 || sbn_prefix(fmt, "DSD") || !strcmp(fmt, "DSF") || !strcmp(fmt, "DFF");
        lossless = dsd || tape_lossless(fmt);
        if (bits == 1 && rk) {
            unsigned k = rk + 500;
            snprintf(n, sizeof n, "%u.%u MHz", k / 10000, k / 1000 % 10);
        } else if (bits > 0 && rk && lossless) {
            if (rk % 10)
                snprintf(n, sizeof n, "%d/%u.%u", bits, rk / 10, rk % 10);
            else
                snprintf(n, sizeof n, "%d/%u", bits, rk / 10);
        } else if (kbps > 0)
            snprintf(n, sizeof n, "%d kbps", kbps);
        else if (rk) {
            if (rk % 10)
                snprintf(n, sizeof n, "%u.%u kHz", rk / 10, rk % 10);
            else
                snprintf(n, sizeof n, "%u kHz", rk / 10);
        }
        if (*n)
            snprintf(nc, sizeof nc, "%s", fmt), snprintf(nv, sizeof nv, "%s", n);
        else
            snprintf(nv, sizeof nv, "%s", fmt);
        ng = dsd || (lossless && (rk > 480 || (bits >= 24 && rk >= 441)));
        nl = 1;
    }
    if (!strcmp(codec, nc) && !strcmp(val, nv) && m->idx_gold == ng && m->idx_lit == nl) return 0;
    memcpy(codec, nc, sizeof nc);
    memcpy(val, nv, sizeof nv);
    m->idx_gold = ng, m->idx_lit = nl;
    return 1;
}

void *lvin_data(unsigned *size) {
    *size = sizeof lvin;
    return &lvin;
}

void lvin_drop(void) { memset(&lvin, 0, sizeof lvin); }
