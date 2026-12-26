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
#include "sbnet.h"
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
    const char *disk = sbn_prefix(path, "/mnt/mmc/") ? "SD:" : sbn_prefix(path, "/mnt/usb/") ? "OTG:" : "";
    n = (unsigned)snprintf(dir, sizeof dir, "%s%s", disk, path + (*disk ? 8 : 0));
    if (n >= sizeof dir) n = sizeof dir - 1;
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

int lvin_look(lvn_info *i, void *rec, int again) {
    const char *id3 = (const char *)PLAYSONG_ID3INFO, *path = cc_str(rec, REC_PATH);
    int rec_id = I(rec, REC_ID), srv_stream = rec_id <= -2 && sbn_http_url(path) && sba_rec_track(rec_id)[0] != 0;
    int in[PLAYINFO_SIZE / 4], rate, bits, kbps, out = xfade_out_rate(), tags = !strcmp(id3, path), k;
    char *codec = (char *)in + PLAYINFO_FMT, t[48], full[48], alt[24];
    unsigned sig, track = cc_fnv(FNV_SEED, path);
    memset(in, 0, sizeof in);
    mclGetInfo(in);
    codec[PLAYINFO_BITS - PLAYINFO_FMT - 1] = 0;
    rate = in[PLAYINFO_RATE / 4], bits = in[PLAYINFO_BITS / 4], kbps = in[PLAYINFO_BITRATE / 4] / 1000;
    sig = cc_fnv(track, codec);
    {
        int part[5] = {rate, bits, kbps, out, tags};
        for (k = 0; k < 5; ++k) sig = (sig ^ (unsigned)part[k]) * FNV_PRIME;
    }
    if (sig == lvin.sig && !again) return 0;
    if (track != lvin.track) lvin.track = track, lvin.size = *path == '/' ? cc_file_size(path) : 0;
    lvin.sig = sig, lvin.used = 0;
    i->track = track, i->n = 0, i->alt = i->place = (const char *)0, i->badge = 0, ++i->gen;
    if (rate > 0) {
        lvin_row(i, TR("Format"), codec);
        if (i->n) i->badge = tape_badge(rec); /* (it stands on the first row) */
        k = (rate + 50) / 100;
        snprintf(t, sizeof t, k % 10 ? "%d.%d kHz" : "%d kHz", k / 10, k % 10);
        k = np_resampled(t, out, full, alt);
        if (k) i->alt = lvin_put(alt), i->alt_row = i->n;
        lvin_row(i, TR("Sample Rate"), k ? full : t);
        if (bits > 0) snprintf(t, sizeof t, "%d bit", bits), lvin_row(i, TR("Bit Depth"), t);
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
    if (srv_stream) {
        unsigned bytes = sba_rec_size(rec_id), mb = bytes >> 20,
                 hundredths = (((bytes & 0xfffffu) * 100u) + 524288u) >> 20;
        if (hundredths >= 100) ++mb, hundredths -= 100;
        if (bytes) {
            snprintf(t, sizeof t, "%u.%02d MB", mb, (int)hundredths);
            lvin_row(i, TR("File Size"), t);
        } else
            lvin_row(i, TR("File Size"), TR("Unknown"));
        i->place_key = TR("player_location"), i->place = lvin_srv_host();
    } else {
        if (lvin.size > 0) {
            unsigned kb = (unsigned)lvin.size >> 10, c = ((kb & 1023) * 100 + 512) >> 10; /* hundredths of a MB */
            snprintf(t, sizeof t, "%u.%02d MB", (kb >> 10) + c / 100, (int)(c % 100));
            lvin_row(i, TR("File Size"), t);
        }
        if (*path == '/') i->place_key = TR("player_location"), i->place = lvin_place(path);
    }
    return 1;
}

int lvin_center(int mode, char codec[24], char val[32], int *gold, int *lit) {
    char nc[24] = "", nv[32] = "";
    int ng = 0, nl = 0;
    if (mode == 1) {
        int pos = mclGetPlayPos();
        void *q = *(void **)PLAY_QUEUE;
        unsigned n = q ? deque_size(q) : 0;
        if (n >= 2 && pos >= 0 && (unsigned)pos < n) snprintf(nv, sizeof nv, "%u/%u", (unsigned)pos + 1, n);
    } else if (mode == 2) {
        int in[PLAYINFO_SIZE / 4], rate, bits, kbps, dsd, lossless;
        char *fmt = (char *)in + PLAYINFO_FMT, n[32] = "";
        unsigned rk;
        memset(in, 0, sizeof in);
        mclGetInfo(in);
        fmt[PLAYINFO_BITS - PLAYINFO_FMT - 1] = 0;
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
    if (!strcmp(codec, nc) && !strcmp(val, nv) && *gold == ng && *lit == nl) return 0;
    memcpy(codec, nc, sizeof nc);
    memcpy(val, nv, sizeof nv);
    *gold = ng, *lit = nl;
    return 1;
}

void *lvin_data(unsigned *size) {
    *size = sizeof lvin;
    return &lvin;
}

void lvin_drop(void) { memset(&lvin, 0, sizeof lvin); }
