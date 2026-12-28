/* LVGL Find Cover & Lyrics and Find Artist Photo (docs/modules/onlineart.md, docs/modules/lvgl.md):
 *   Uses lvl_view for all three modes on one LVGL window:
 *     mode 0  Tabs (Covers | Lyrics segmented control, or Artist Photo grid): 3-column cover thumbnails decoded via
 *             lvs_t, lyrics candidate rows with Synced/Saved status, animated spinner while searching, and retryable
 *             empty/error states matching patch/onlineart.c.
 *     mode 1  Cover / Artist Photo preview (LVL_COVER head): full-resolution PH_COVER preview downloaded by
 *             pn_art_fetch, album/artist/source metadata, and Use/Replace pill (pn_art_pick / pn_artist_pick).
 *     mode 2  Lyrics preview (LVL_TITLE head + scrollable stripped text notes): strips [mm:ss.xx] / [tag] prefixes
 *             matching patch/onlineart.c and saves <track>.lrc via pn_lyr_save with live Now Playing lyrics reload.
 *
 * Copyright (c) 2026 Xin. MIT licence (see LICENSE). */
#include "offsets.inc"
#include "stock.h"
#include "i18n.h"
#include "home.h"
#include "common.h"
#include "entries.h"
#include "covercache.h"
#include "grid.h"
#include "lyrics.h"
#include "podcasts.h"
#include "pcjson.h"
#include "pcnet.h"
#include "sbapi.h"
#include "artistphoto.h"
#include "lvlists.h"
#include "lvonlineart.h"

#define LVOA_BACK LVL_OWN
#define LVOA_TILE 94 /* 3 columns with GRID_WALL_GAP3 = 6 -> 294 px centered in 320 */
#define LVOA_TICK_MS 250
#define LVOA_PATH 400
#define LVOA_FRAME_RGB 0xffffffffu
#define LVOA_LY_CAP 24576u

typedef struct {
    const char *glyph, *title, *text;
    int retry;
} lvoa_es_t;

static struct {
    void *win;
    lvl_model m;
    lvl_empty eb;
    lvs_t art;
    unsigned gen, next_poll;
    char artist[256], album[256], title[256];
    char dir[LVOA_PATH], lrc[LVOA_PATH];
    unsigned secs;
    int mode, chip, off[2]; /* mode: 0 tabs, 1 cover confirm, 2 lyrics confirm */
    int want, fail[2];
    int di, pend, fetching, fpend, ready, saving, picked;
    int hint_code, save_failed, exists, replace;
    unsigned saved; /* bitmask of lyrics candidate rows written to .lrc */
    int ar;
    int from_lyrics; /* opened by the lyrics page's Find Lyrics: a save goes back there */
    unsigned akey;
    int drop;
    int retry_row; /* mode 0: 1 when count == 1 is the Try Again action row (keeps seg clickable) */
    const char *retry_glyph;
    unsigned *full_px; /* PH_COVER x PH_COVER RGBA preview for mode 1 */
    char *ly_text; /* stripped lyrics preview text for mode 2 */
    char sub_buf[200];
    char line_buf[256];
    int park_off;
} lvoa __attribute__((section(".scratch")));

/* Pending launch parameters read by lvoa_begin(). */
static struct {
    int chip, ar;
    unsigned akey;
    char artist[256], album[256], title[256];
    char dir[LVOA_PATH], lrc[LVOA_PATH];
    unsigned secs;
} lvoa_req __attribute__((section(".scratch")));

static const char *lvoa_word(int code) {
    switch (code) {
    case PN_NOWIFI:
        return TR("No Wi-Fi");
    case PN_NOCLOCK:
        return TR("Set the date first");
    case PN_NOCERT:
        return TR("Certificates missing");
    case PN_CERT:
        return TR("Certificate problem");
    case PN_HTTP:
    case PN_GONE:
    case PN_NOTFEED:
        return TR("Server error");
    case PN_STORAGE:
        return TR("Storage unavailable");
    case PN_MEM:
        return TR("Not enough memory");
    default:
        return TR("Can't connect");
    }
}

static void lvoa_clock(char *out, unsigned size, unsigned secs) {
    snprintf(out, size, "%u:%02u", secs / 60, secs % 60);
}

static void lvoa_lyr_sub(char *out, unsigned size, const pn_lyr_t *c, int prefix_badge, int is_saved) {
    char clk[16];
    unsigned o = 0;
    const char *part[5];
    int p;
    lvoa_clock(clk, sizeof clk, c->secs);
    part[0] = prefix_badge ? (is_saved ? TR("Saved") : c->synced ? TR("Synced") : "") : "";
    part[1] = c->artist;
    part[2] = c->album;
    part[3] = c->secs ? clk : "";
    part[4] = prefix_badge ? "" : c->src == PN_SRC_NETEASE ? TR("NetEase") : c->src == PN_SRC_KUGOU ? TR("Kugou") : "";
    out[0] = 0;
    for (p = 0; p < 5; ++p) {
        if (!part[p][0]) continue;
        o += (unsigned)snprintf(out + o, o < size ? size - o : 0, "%s%s", o ? " \xc2\xb7 " : "", part[p]);
        if (o >= size) break;
    }
}

static int lvoa_lrc_exists(void) {
    char p[LVOA_PATH];
    unsigned n = 0;
    while (lvoa.lrc[n]) ++n;
    if (n + 1 > sizeof p) return 0;
    memcpy(p, lvoa.lrc, n + 1);
    if (!access(p, F_OK)) return 1;
    if (n >= 4) memcpy(p + n - 4, ".LRC", 4);
    return access(p, F_OK) == 0;
}

static int lvoa_covers_ready(void) {
    return !lvoa.fail[0] && !(lvoa.want & PN_PART_COVERS) && pn_art_state() != PN_A_COVERS &&
           pn_art_state() != PN_A_IDLE && pn_art_code() == PN_OK;
}

static int lvoa_rows_ready(void) {
    return !lvoa.fail[1] && !(lvoa.want & PN_PART_LYRICS) && pn_lyr_state() == 1 && pn_lyr_code() == PN_OK;
}

static void lvoa_es_fail(lvoa_es_t *s, int code, int lyr) {
    s->retry = 1;
    switch (code) {
    case PN_OVERLOAD:
        s->glyph = "pod_es_timer";
        s->title = lyr ? TR("Lyrics Service Busy") : lvoa.ar ? TR("Photo Service Busy") : TR("Cover Service Busy");
        s->text = lyr       ? TR("LRCLIB is under heavy load. Try again in a moment.")
                  : lvoa.ar ? TR("The photo service is busy. Try again in a moment.")
                            : TR("The cover services are busy. Try again in a moment.");
        break;
    case PN_NOWIFI:
        s->glyph = "pod_es_wifi";
        s->title = TR("No Wi-Fi");
        s->text = TR("Turn on Wi-Fi to search online.");
        break;
    case PN_NOCLOCK:
        s->glyph = "pod_es_calendar";
        s->title = TR("Set the date first");
        s->text = TR("Secure connections need the right date.");
        break;
    case PN_NOCERT:
        s->glyph = "pod_es_lock";
        s->title = TR("Certificates missing");
        s->text = TR("This device has no certificate bundle.");
        s->retry = 0;
        break;
    case PN_CERT:
        s->glyph = "pod_es_lock";
        s->title = TR("Certificate problem");
        s->text = TR("The server's certificate was not accepted.");
        break;
    case PN_HTTP:
    case PN_GONE:
    case PN_NOTFEED:
        s->glyph = "pod_es_info";
        s->title = TR("Server error");
        s->text = TR("The server could not answer. Try again later.");
        break;
    case PN_STORAGE:
        s->glyph = "pod_es_card";
        s->title = TR("Storage unavailable");
        s->text = TR("The SD card could not be used.");
        break;
    case PN_MEM:
        s->glyph = "pod_es_drive";
        s->title = TR("Not enough memory");
        s->text = TR("There is not enough memory to search.");
        break;
    default:
        s->glyph = "pod_es_plug";
        s->title = TR("Can't connect");
        s->text = TR("Check your Wi-Fi connection.");
        break;
    }
}

/* Returns 0 when results are ready, 1 while searching (spin), 2 for empty/error state in *s. */
static int lvoa_tab_state(lvoa_es_t *s) {
    int lyr = lvoa.chip == 1, code;
    s->glyph = s->title = s->text = "";
    s->retry = 0;
    if (lvoa.fail[lyr]) {
        lvoa_es_fail(s, lvoa.fail[lyr], lyr);
        return 2;
    }
    if (!lyr) {
        int astate = pn_art_state();
        code = pn_art_code();
        if ((lvoa.want & PN_PART_COVERS) || astate == PN_A_COVERS || astate == PN_A_IDLE) {
            s->title = TR("Searching…");
            return 1;
        }
        if (code == PN_CANCELLED) return 0;
        if (code != PN_OK) {
            lvoa_es_fail(s, code, 0);
            return 2;
        }
        if (pn_art_count() > 0) return 0;
        s->glyph = "pod_es_image";
        s->title = lvoa.ar ? TR("No Photos Found") : TR("No Covers Found");
        s->text = lvoa.ar ? TR("No photos online for this artist.") : TR("No covers online for this album.");
        return 2;
    }
    if ((lvoa.want & PN_PART_LYRICS) || pn_lyr_state() == 0) {
        if (!(lvoa.want & PN_PART_LYRICS) && !pn_job_busy()) return 0;
        s->title = TR("Searching…");
        return 1;
    }
    code = pn_lyr_code();
    if (code == PN_OK || code == PN_CANCELLED) return 0;
    if (code == PN_NOLYRICS) {
        s->glyph = "pod_es_music";
        s->title = TR("No Lyrics Found");
        s->text = TR("No lyrics online for this song.");
        return 2;
    }
    lvoa_es_fail(s, code, 1);
    return 2;
}

/* ---------------------------------------------------------------------------
 * Album cache keys and cover pick helpers (matches patch/onlineart.c)
 */
static void lvoa_keys(unsigned *k0, unsigned *k1) {
    void *rec = cc_playing(), *list;
    int row;
    *k0 = rec ? cc_album_key(rec) : 0;
    *k1 = 0;
    if (!rec) return;
    row = cc_find_album(lvoa.album);
    list = *(void **)PDEQ_SHOWLIST;
    if (row >= 0 && list) {
        unsigned k = cc_album_key(deque_at(list, (unsigned)row));
        if (k != *k0) *k1 = k;
    }
}

static int lvoa_has_pick(void) {
    unsigned k[2];
    char p[80];
    int i;
    lvoa_keys(&k[0], &k[1]);
    for (i = 0; i < 2; ++i)
        if (k[i]) {
            cc_path(p, sizeof p, k[i], ".pick");
            if (!access(p, F_OK)) return 1;
        }
    return 0;
}

static void lvoa_frame_px(unsigned *px, int side) {
    int x, y;
    for (y = 0; y < side; ++y)
        for (x = 0; x < side; ++x)
            if (x < 2 || x >= side - 2 || y < 2 || y >= side - 2) px[y * side + x] = LVOA_FRAME_RGB;
}

static int lvoa_make_thumb(int item, unsigned *px) {
    char path[120], url[130];
    int st;
    if (pn_art_state() == PN_A_COVERS || item < 0 || item >= pn_art_count() || item >= PN_ART_MAX) return 0;
    st = pn_art_thumb_state(item);
    if (st != 1) return 0;
    if (!pn_art_thumb(item, path, sizeof path)) return 0;
    snprintf(url, sizeof url, "file://%s", path);
    if (!cc_decode(lvoa.win, url, 1, (unsigned)lvoa.art.side, 1, px)) return 0;
    if (!lvoa.ar && item == lvoa.picked) lvoa_frame_px(px, lvoa.art.side);
    return 1;
}

static const unsigned *lvoa_cover(int item, int *state) { return lvs_cover(&lvoa.art, item, state); }

static void lvoa_item(int item, lvl_item *out) {
    if (lvoa.mode != 0) return;
    if (lvoa.retry_row) {
        out->title = TR("Try Again");
        out->glyph = lvoa.retry_glyph;
        out->flags = LVL_ROW_NOHOLD;
        return;
    }
    if (lvoa.chip == 0) {
        out->title = pn_art_name(item);
        out->flags = LVL_ROW_NOHOLD;
        return;
    }
    {
        const pn_lyr_t *c = pn_lyr_get(item);
        int is_saved = (lvoa.saved >> item & 1u) != 0;
        out->title = c ? c->title : "";
        lvoa.sub_buf[0] = 0;
        if (c) lvoa_lyr_sub(lvoa.sub_buf, sizeof lvoa.sub_buf, c, 1, is_saved);
        out->sub = lvoa.sub_buf;
        out->flags = LVL_ROW_NOHOLD | (is_saved ? LVL_ROW_CHECKED : 0);
    }
}

/* Strip [mm:ss.xx] / [ar:...] tags into clean newline-separated UTF-8 for lvl_model.notes. */
static void lvoa_build_lyrics(const char *text, const char *header) {
    char *out;
    unsigned o = 0, cap = LVOA_LY_CAP;
    int gap = 1;
    free(lvoa.ly_text);
    lvoa.ly_text = (char *)0;
    out = calloc(cap, 1);
    if (!out) return;
    if (header && *header) {
        o += (unsigned)snprintf(out, cap, "%s\n\n", header);
        if (o >= cap) o = cap - 1;
    }
    while (*text && o + 4 < cap) {
        const char *e = text, *s = text;
        unsigned len;
        int tagged = 0;
        while (*e && *e != '\n') ++e;
        for (;;) {
            if (s < e && *s == '[') {
                const char *c = s;
                while (c < e && *c != ']') ++c;
                if (c < e) {
                    s = c + 1;
                    tagged = 1;
                    continue;
                }
            }
            if (s < e && (*s == ' ' || *s == '\t')) {
                ++s;
                continue;
            }
            break;
        }
        len = (unsigned)(e - s);
        while (len && (s[len - 1] == ' ' || s[len - 1] == '\r' || s[len - 1] == '\t')) --len;
        text = *e ? e + 1 : e;
        if (!len) {
            if (!tagged && !gap && o + 2 < cap) out[o++] = '\n', gap = 1;
            continue;
        }
        gap = 0;
        if (o + len + 2 >= cap) len = cap - 2 - o;
        if (!len) break;
        memcpy(out + o, s, len);
        out[o + len] = 0;
        ly_words(out + o, out + o, (int)len + 1, (lvn_word *)0, 0);
        while (out[o]) ++o;
        out[o++] = '\n';
    }
    out[o] = 0;
    lvoa.ly_text = out;
}

/* ---------------------------------------------------------------------------
 * Model builder for modes 0, 1, 2
 */
static const lvu_nav lvoa_nav[2] = {
    {7, 44, LVOA_BACK, "ah_nav_back", "ah_nav_back_down"},
    {260, 60, LVL_PLAYER, "ah_nav_np", "ah_nav_np_down"},
};

static void lvoa_sync_model(void) {
    memset(&lvoa.m, 0, sizeof lvoa.m);
    lvoa.retry_row = 0;
    lvoa.retry_glyph = (const char *)0;
    lvoa.m.nav = lvoa_nav;
    lvoa.m.nnav = 2;
    lvoa.m.title_end = 260;
    lvoa.m.empty = "";
    lvoa.m.foot = "";
    lvoa.m.item = lvoa_item;

    if (lvoa.mode == 0) {
        lvoa_es_t es;
        int st = lvoa_tab_state(&es);
        lvoa.m.head = LVL_COMPACT;
        lvoa.m.title = lvoa.ar ? TR("Artist Photo") : TR("Cover & Lyrics");
        if (lvoa.ar) {
            lvoa.m.line = lvoa.artist;
        } else {
            lvoa.m.seg[0] = TR("Covers");
            lvoa.m.seg[1] = TR("Lyrics");
            lvoa.m.seg_at = lvoa.chip;
        }
        if (st == 1) { /* searching */
            lvoa.m.shape = LVL_NAMES;
            lvoa.m.count = 0;
            lvoa.m.spin = 1;
            lvoa.m.empty = TR("Searching…");
            if (!lvoa.ar) lvoa.m.notes = " "; /* keep segmented control clickable while count == 0 */
        } else if (st == 2) { /* empty or error */
            if (lvoa.ar) {
                memset(&lvoa.eb, 0, sizeof lvoa.eb);
                lvoa.eb.icon = es.glyph && *es.glyph ? es.glyph : (const char *)0;
                lvoa.eb.title = es.title;
                lvoa.eb.text = es.text;
                lvoa.eb.pill[0] = es.retry ? TR("Try Again") : (const char *)0;
                lvoa.m.shape = LVL_NAMES;
                lvoa.m.count = 0;
                lvoa.m.empty_box = &lvoa.eb;
            } else {
                lvoa.m.shape = LVL_NAMES;
                lvoa.m.text_x = 58;
                lvoa.m.line = es.title;
                lvoa.m.notes = es.text && *es.text ? es.text : " ";
                if (es.retry) {
                    lvoa.retry_row = 1;
                    lvoa.retry_glyph = es.glyph && *es.glyph ? es.glyph : "pod_ic_vsrefresh";
                    lvoa.m.count = 1;
                } else {
                    lvoa.m.count = 0;
                }
            }
        } else if (lvoa.chip == 0) {
            int n = lvoa_covers_ready() ? pn_art_count() : 0;
            if (n > PN_ART_MAX) n = PN_ART_MAX;
            lvoa.m.shape = LVL_GRID;
            lvoa.m.cols = 3;
            lvoa.m.side = LVOA_TILE;
            lvoa.m.count = lvoa.art.count = n;
            lvoa.m.cover = lvoa_cover;
            lvoa.m.air = 12;
        } else {
            int n = lvoa_rows_ready() ? pn_lyr_count() : 0;
            if (n > PN_LYR_MAX) n = PN_LYR_MAX;
            lvoa.m.shape = LVL_ROWS;
            lvoa.m.side = 0;
            lvoa.m.text_x = 16;
            lvoa.m.tail = LVL_CHEVRON;
            lvoa.m.count = n;
            lvoa.m.air = 12;
        }
    } else if (lvoa.mode == 1) {
        const char *name = pn_art_name(lvoa.di);
        const char *artist = pn_art_artist(lvoa.di);
        int src = pn_art_source(lvoa.di);
        const char *sname = src == PN_SRC_NETEASE  ? TR("NetEase")
                            : src == PN_SRC_KUGOU  ? TR("Kugou")
                            : src == PN_SRC_DEEZER ? "Deezer"
                                                   : "iTunes";
        if (artist && *artist)
            snprintf(lvoa.line_buf, sizeof lvoa.line_buf, "%s \xc2\xb7 %s", artist, sname);
        else
            snprintf(lvoa.line_buf, sizeof lvoa.line_buf, "%s", sname);
        lvoa.m.head = LVL_COVER;
        lvoa.m.shape = LVL_NAMES;
        lvoa.m.title = name && *name ? name : (lvoa.ar ? lvoa.artist : lvoa.album);
        lvoa.m.line = lvoa.line_buf;
        lvoa.m.pic = lvoa.full_px;
        lvoa.m.pill_icon = "";
        if (lvoa.ready) {
            lvoa.m.pill[0] = lvoa.saving || lvoa.pend >= 0 ? TR("Saving…")
                             : lvoa.ar                     ? (lvoa.replace ? TR("Replace Photo") : TR("Use This Photo"))
                             : lvoa.replace                ? TR("Replace Cover")
                                                           : TR("Use This Cover");
            lvoa.m.pill_light = !(lvoa.saving || lvoa.pend >= 0);
            if (lvoa.saving || lvoa.pend >= 0) lvoa.m.pill_ring = -1;
        } else if (lvoa.hint_code) {
            lvoa.m.pill[0] = TR("Try Again");
            lvoa.m.pill_light = 1;
        } else {
            lvoa.m.pill[0] = TR("Searching…");
            lvoa.m.pill_ring = -1;
        }
        lvoa.m.notes =
            (!lvoa.saving && !(lvoa.pend >= 0 && lvoa.ready) && lvoa.hint_code) ? lvoa_word(lvoa.hint_code) : " ";
    } else {
        const pn_lyr_t *c = pn_lyr_get(lvoa.di);
        lvoa.m.head = LVL_COMPACT;
        lvoa.m.shape = LVL_NAMES;
        lvoa.m.title = c ? c->title : lvoa.title;
        lvoa.m.pill_icon = "";
        if (lvoa.ly_text && *lvoa.ly_text) {
            lvoa.m.pill[0] = lvoa.exists ? TR("Replace Lyrics") : TR("Save Lyrics");
            lvoa.m.pill_light = 1;
        }
        lvoa.m.line = lvoa.save_failed ? lvoa_word(PN_STORAGE) : (const char *)0;
        lvoa.m.notes = lvoa.ly_text && *lvoa.ly_text ? lvoa.ly_text : " ";
        lvoa.m.air = 24;
    }
}

/* ---------------------------------------------------------------------------
 * Worker orchestration (matches patch/onlineart.c)
 */
static void lvoa_start(void) {
    int rc, part = lvoa.want;
    if (!part) return;
    if (pn_busy() || pn_job_busy()) return;
    rc = lvoa.ar                                     ? pn_artist(lvoa.artist)
         : part == (PN_PART_COVERS | PN_PART_LYRICS) ? pn_art(lvoa.artist, lvoa.album, lvoa.title, lvoa.secs)
                                                     : pn_art_again(part);
    if (rc == PN_BUSY) return;
    lvoa.want = 0;
    if (part & PN_PART_COVERS) {
        lvoa.fail[0] = rc;
        lvs_empty(&lvoa.art);
    }
    if (part & PN_PART_LYRICS) lvoa.fail[1] = rc;
    lvoa.gen = pn_art_gen() - 1;
}

static void lvoa_fetch_start(void) {
    int rc;
    if (pn_job_busy() || pn_busy()) {
        lvoa.fpend = 1;
        return;
    }
    rc = pn_art_fetch(lvoa.di);
    if (rc == PN_BUSY) {
        lvoa.fpend = 1;
        return;
    }
    lvoa.fpend = 0;
    if (rc) {
        lvoa.hint_code = rc;
        return;
    }
    lvoa.fetching = 1;
}

static void lvoa_full_blank(void) {
    int i;
    if (!lvoa.full_px) return;
    for (i = 0; i < PH_COVER * PH_COVER; ++i) lvoa.full_px[i] = GRID_GREY;
    cc_decode(lvoa.win, GRID_PLACEHOLDER, 0, PH_COVER, 1, lvoa.full_px);
    if (lvoa.ar)
        ap_circle(lvoa.full_px, PH_COVER);
    else
        lvh_round(lvoa.full_px, PH_COVER, PH_COVER_R);
}

static void lvoa_dc_decode(void) {
    char path[120], url[130];
    if (!lvoa.full_px || !pn_art_full_path(lvoa.di, path, sizeof path)) {
        lvoa.hint_code = PN_NOTFEED;
        return;
    }
    snprintf(url, sizeof url, "file://%s", path);
    if (!cc_decode(lvoa.win, url, 1, PH_COVER, 1, lvoa.full_px)) {
        lvoa.hint_code = PN_NOTFEED;
        return;
    }
    if (lvoa.ar)
        ap_circle(lvoa.full_px, PH_COVER);
    else
        lvh_round(lvoa.full_px, PH_COVER, PH_COVER_R);
    lvoa.ready = 1;
}

static void lvoa_cover_open(int i) {
    lvoa.off[0] = lvl_off();
    lvoa.mode = 1;
    lvoa.di = i;
    lvoa.ready = lvoa.saving = lvoa.fetching = lvoa.fpend = 0;
    lvoa.pend = -1;
    lvoa.hint_code = 0;
    lvoa.replace = lvoa.ar ? ap_picked(lvoa.akey) : lvoa_has_pick();
    if (!lvoa.full_px) lvoa.full_px = calloc(PH_COVER * PH_COVER, 4);
    lvoa_full_blank();
    lvoa_fetch_start();
    lvoa_sync_model();
    lvl_again(&lvoa.m, 0);
}

static void lvoa_pick_start(void) {
    unsigned k0, k1;
    int rc;
    if (lvoa.ar)
        rc = pn_artist_pick(lvoa.di, lvoa.akey);
    else {
        lvoa_keys(&k0, &k1);
        rc = pn_art_pick(lvoa.di, lvoa.dir[0] ? lvoa.dir : (const char *)0, k0, k1);
    }
    if (rc == PN_BUSY) {
        lvoa.pend = lvoa.di;
        return;
    }
    lvoa.pend = -1;
    lvoa.hint_code = rc;
    if (rc) return;
    lvoa.saving = 1;
}

static void lvoa_lyrics_open(int r) {
    const pn_lyr_t *c = pn_lyr_get(r);
    char sub[200], *text;
    unsigned n = 0;
    if (!c) return;
    lvoa.off[1] = lvl_off();
    lvoa.mode = 2;
    lvoa.di = r;
    lvoa.save_failed = 0;
    lvoa.exists = lvoa_lrc_exists();
    lvoa_lyr_sub(sub, sizeof sub, c, 0, 0);
    text = pn_lyr_text(r, &n);
    if (text && *text)
        lvoa_build_lyrics(text, sub);
    else {
        free(lvoa.ly_text);
        lvoa.ly_text = (char *)0;
    }
    free(text);
    lvoa_sync_model();
    lvl_again(&lvoa.m, 0);
}

static void lvoa_leave(void) {
    int was = lvoa.mode;
    if (was == 0) return;
    lvoa.mode = 0;
    if (was == 1) {
        if (lvoa.fetching || lvoa.saving) pn_cancel(PN_K_ART);
        lvoa.fetching = lvoa.fpend = lvoa.saving = lvoa.ready = 0;
        lvoa.pend = -1;
        lvoa.hint_code = 0;
        free(lvoa.full_px);
        lvoa.full_px = (unsigned *)0;
        lvoa.drop = 1;
    } else {
        free(lvoa.ly_text);
        lvoa.ly_text = (char *)0;
    }
    lvoa_sync_model();
    lvl_again(&lvoa.m, lvoa.off[lvoa.chip]);
}

static void lvoa_retry(void) {
    int part = 1 << lvoa.chip;
    if (lvoa.mode != 0 || (lvoa.want & part)) return;
    lvoa.want |= part;
    lvoa.fail[lvoa.chip] = 0;
    lvoa_start();
    lvoa_sync_model();
    lvl_again(&lvoa.m, 0);
}

static int lvoa_lrc_playing(void) {
    void *rec = cc_playing();
    const char *path;
    unsigned k = 0, n = 0;
    if (!rec) return 0;
    path = cc_str(rec, REC_PATH);
    while (lvoa.lrc[n + 4]) ++n;
    while (k < n && path[k] == lvoa.lrc[k]) ++k;
    if (k < n) return 0;
    if (path[k] == '.')
        ++k;
    else if (path[k])
        return 0;
    for (; path[k]; ++k)
        if (path[k] == '.') return 0;
    return 1;
}

static void lvoa_save_lyrics(void) {
    if (lvoa.mode != 2 || !lvoa.ly_text || !*lvoa.ly_text) return;
    if (pn_lyr_save(lvoa.di, lvoa.lrc)) {
        int playing = lvoa_lrc_playing();
        if (playing) {
            mclLoadExLyric();
            *(unsigned char *)FORCE_REFRESH = 1;
        }
        lvoa.saved |= 1u << lvoa.di;
        lvoa.save_failed = 0;
        if (playing && lvoa.from_lyrics)
            lvh_back();
        else
            lvoa_leave(); /* (another track's lyrics page would not show them) */
    } else {
        lvoa.save_failed = 1;
        lvoa_sync_model();
        lvl_changed(1);
    }
}

/* ---------------------------------------------------------------------------
 * LVGL page callbacks
 */
static void lvoa_act(int what, int arg) {
    if (what == LVOA_BACK) {
        if (lvoa.mode)
            lvoa_leave();
        else
            lvh_back();
    } else if (what == LVL_SEG && lvoa.mode == 0 && !lvoa.ar && (arg == 0 || arg == 1) && arg != lvoa.chip) {
        lvoa.off[lvoa.chip] = lvl_off();
        lvoa.chip = arg;
        lvoa_sync_model();
        lvl_again(&lvoa.m, lvoa.off[lvoa.chip]);
    } else if (what == LVL_OPEN && lvoa.mode == 0) {
        if (lvoa.retry_row) {
            lvoa_retry();
        } else if (!lvoa.fail[lvoa.chip] && !(lvoa.want >> lvoa.chip & 1)) {
            if (lvoa.chip == 0)
                lvoa_cover_open(arg);
            else
                lvoa_lyrics_open(arg);
        }
    } else if (what == LVL_PILL && arg == 0) {
        if (lvoa.mode == 0) {
            lvoa_retry();
        } else if (lvoa.mode == 1) {
            if (lvoa.ready && !lvoa.saving && lvoa.pend < 0) {
                lvoa.hint_code = 0;
                lvoa_pick_start();
                lvoa_sync_model();
                lvl_redraw();
            } else if (!lvoa.ready && lvoa.hint_code) {
                lvoa.hint_code = 0;
                lvoa_fetch_start();
                lvoa_sync_model();
                lvl_redraw();
            }
        } else if (lvoa.mode == 2) {
            lvoa_save_lyrics();
        }
    } else if (what == LVL_PLAYER) {
        lvs_player(lvoa.win, -1);
    } else {
        lvp_act(what, arg);
    }
}

static int lvoa_work(void) {
    int did = 0, changed = 0, structural = 0;
    unsigned now;
    if (lvs_layers(&did)) return did;
    if (lvoa.mode == 0 && lvoa.chip == 0 && lvoa.m.count > 0 && lvs_work(&lvoa.art)) did = 1;
    now = time_now_ms();
    if ((int)(now - lvoa.next_poll) < 0) return did;
    lvoa.next_poll = now + LVOA_TICK_MS;

    if (lvoa.want) {
        lvoa_start();
        changed = structural = 1;
    }
    if (lvoa.mode == 1 && lvoa.fpend) {
        lvoa_fetch_start();
        changed = 1;
    }
    if (lvoa.mode == 1 && lvoa.pend >= 0) {
        lvoa_pick_start();
        changed = 1;
    }
    if (lvoa.mode == 1 && lvoa.fetching && pn_pick_state() == 2) {
        lvoa.fetching = 0;
        if (pn_pick_code() == PN_OK)
            lvoa_dc_decode();
        else
            lvoa.hint_code = pn_pick_code();
        changed = 1;
    }
    if (lvoa.mode == 1 && lvoa.saving && pn_pick_state() == 2) {
        lvoa.saving = 0;
        if (pn_pick_code() == PN_OK) {
            int old_picked = lvoa.picked;
            lvoa.picked = lvoa.di;
            if (old_picked >= 0) lvs_drop(&lvoa.art, old_picked);
            lvs_drop(&lvoa.art, lvoa.picked);
            lvoa_leave();
            return 1;
        }
        lvoa.hint_code = pn_pick_code();
        changed = 1;
    }
    if (lvoa.drop && !pn_job_busy()) {
        pn_art_full_drop();
        lvoa.drop = 0;
    }
    if (lvoa.gen != pn_art_gen()) {
        lvoa.gen = pn_art_gen();
        changed = 1;
        if (lvoa.mode == 0) structural = 1;
        if (lvoa.mode == 0 && lvoa.chip == 0) lvs_retry(&lvoa.art);
    }
    if (changed) {
        int old_shape = lvoa.m.shape, old_count = lvoa.m.count, old_spin = lvoa.m.spin, old_retry = lvoa.retry_row;
        lvoa_sync_model();
        if (structural && (lvoa.m.shape != old_shape || lvoa.m.count != old_count || lvoa.m.spin != old_spin ||
                           lvoa.retry_row != old_retry))
            lvl_again(&lvoa.m, 0);
        else
            lvl_redraw();
        did = 1;
    }
    return did;
}

static void lvoa_front(void) { lvs_layers_front(); }

static lvh_park_mode lvoa_park(void) {
    return lvoa.mode > 0 || !lvs_free_to_park() ? LVH_PARK_INTERNAL : LVH_PARK_READY;
}

static void lvoa_suspend(void) { lvoa.park_off = lvl_off(); }

static void lvoa_wake(void) { lvl_give(&lvoa.m, lvoa.park_off); }

static int lvoa_log(char *line, unsigned size, int part) {
    return part ? lvu_gestures(line, size, part - 1) : lvp_log(line, size);
}

static void lvoa_end(void) {
    if (pn_job_busy())
        pn_cancel(PN_K_ART);
    else
        pn_art_clean();
    lvs_free(&lvoa.art);
    free(lvoa.full_px);
    free(lvoa.ly_text);
    memset(&lvoa, 0, sizeof lvoa);
}

static int lvoa_begin(void *win) {
    lvs_free(&lvoa.art);
    free(lvoa.full_px);
    free(lvoa.ly_text);
    memset(&lvoa, 0, sizeof lvoa);
    lvoa.win = win;
    lvoa.chip = lvoa.from_lyrics = lvoa_req.chip;
    lvoa.ar = lvoa_req.ar;
    lvoa.akey = lvoa_req.akey;
    lvoa.secs = lvoa_req.secs;
    snprintf(lvoa.artist, sizeof lvoa.artist, "%s", lvoa_req.artist);
    snprintf(lvoa.album, sizeof lvoa.album, "%s", lvoa_req.album);
    snprintf(lvoa.title, sizeof lvoa.title, "%s", lvoa_req.title);
    snprintf(lvoa.dir, sizeof lvoa.dir, "%s", lvoa_req.dir);
    snprintf(lvoa.lrc, sizeof lvoa.lrc, "%s", lvoa_req.lrc);
    lvoa.pend = -1;
    lvoa.picked = -1;
    lvoa.want = lvoa.ar ? PN_PART_COVERS : (PN_PART_COVERS | PN_PART_LYRICS);
    lvoa.art.win = win;
    lvoa.art.make = lvoa_make_thumb;
    lvoa.art.nobuild = 1;
    if (!lvs_alloc(&lvoa.art, PN_ART_MAX, LVOA_TILE, lvoa.ar ? LVOA_TILE / 2 : cover_radius(LVOA_TILE), 1)) return -1;
    lvoa_start();
    lvoa_sync_model();
    lvoa.next_poll = time_now_ms() + LVOA_TICK_MS;
    lvl_give(&lvoa.m, 0);
    return 0;
}

/* ---------------------------------------------------------------------------
 * Entry points (matching patch/onlineart.c)
 */
static int lvoa_fill_track(void) {
    void *rec = cc_playing();
    const char *path, *slash, *dot;
    unsigned n = 0, k;
    if (!rec) return 0;
    if (sba_rec_track(I(rec, REC_ID))[0]) return 0;
    path = cc_str(rec, REC_PATH);
    if (!*path) return 0;
    while (path[n] && n + 5 < LVOA_PATH) ++n;
    if (path[n]) return 0;
    slash = path;
    for (k = 0; path[k]; ++k)
        if (path[k] == '/') slash = path + k;
    dot = (const char *)0;
    for (k = (unsigned)(slash - path); path[k]; ++k)
        if (path[k] == '.') dot = path + k;
    k = dot ? (unsigned)(dot - path) : n;
    memcpy(lvoa_req.lrc, path, k);
    memcpy(lvoa_req.lrc + k, ".lrc", 5);
    k = (unsigned)(slash - path);
    if (*slash == '/' && k > 0 && k < n) {
        memcpy(lvoa_req.dir, path, k);
        lvoa_req.dir[k] = 0;
        if (!strcmp(lvoa_req.dir, "/mnt/mmc")) lvoa_req.dir[0] = 0;
    } else
        lvoa_req.dir[0] = 0;
    snprintf(lvoa_req.artist, sizeof lvoa_req.artist, "%s", cc_str(rec, REC_ARTIST));
    snprintf(lvoa_req.album, sizeof lvoa_req.album, "%s", cc_str(rec, REC_ALBUM));
    snprintf(lvoa_req.title, sizeof lvoa_req.title, "%s", cc_str(rec, REC_TITLE));
    if (!lvoa_req.title[0]) snprintf(lvoa_req.title, sizeof lvoa_req.title, "%s", cc_str(rec, REC_NAME));
    {
        int pos = 0, len = 0;
        lvoa_req.secs = get_playtimeandlength(&pos, &len) == 1 && len > 0 ? (unsigned)len : 0;
    }
    return 1;
}

static int lvoa_open_page(void) {
    static const lvh_page page = {
        .name = "LVGL Online Art",
        .view = &lvl_view,
        .begin = lvoa_begin,
        .act = lvoa_act,
        .work = lvoa_work,
        .front = lvoa_front,
        .leave = lvs_leave,
        .log = lvoa_log,
        .end = lvoa_end,
        .dark = lvp_dark,
        .park = lvoa_park,
        .suspend = lvoa_suspend,
        .wake = lvoa_wake,
        .player = 1,
    };
    return lvh_open(&page);
}

static int lvoa_open_track(int chip) {
    memset(&lvoa_req, 0, sizeof lvoa_req);
    if (!lvoa_fill_track()) return -1;
    lvoa_req.chip = chip;
    return lvoa_open_page();
}

int lvonlineart_open(void) { return lvoa_open_track(0); }

int lvonlineart_open_lyrics(void) { return lvoa_open_track(1); }

int lvonlineart_open_artist(const char *name) {
    unsigned key = ap_key(name);
    if (!key) return -1;
    memset(&lvoa_req, 0, sizeof lvoa_req);
    lvoa_req.ar = 1;
    lvoa_req.akey = key;
    snprintf(lvoa_req.artist, sizeof lvoa_req.artist, "%s", name);
    return lvoa_open_page();
}
