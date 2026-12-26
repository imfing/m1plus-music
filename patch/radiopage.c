/* Internet Radio: shared rules and actions for the LVGL Radio page (patch/lvradio.c, docs/modules/radio.md).
 *
 * Copyright (c) 2026 Xin. MIT licence (see LICENSE).
 */
#include "offsets.inc"
#include "stock.h"
#include "home.h"
#include "covercache.h"
#include "common.h"
#include "azlist.h"
#include "i18n.h"
#include "radio.h"
#include "palette.h"

#define RP_INK 147 /* its ink's brightest channel (#8E8E93 is 0x93) */
#define RP_CARD 0x2b2b2bu /* THUMB_RGB #2B2B2B, the placeholder grey: the card of a station without a logo */
#define RP_QUERY "order=votes&reverse=true&limit=100&hidebroken=true"

enum { RI_STATIONS, RI_TOP, RI_COUNTRY, RI_GENRE, RI_NOW, RI_RECENT, RI_BROWSER, RI_N };
static const char *const RP_ICON_NAME[RI_N] = {"pod_ic_rd_stations", "pod_ic_rd_top",     "pod_ic_rd_country",
                                               "pod_ic_rd_genre",    "pod_ic_nowplaying", "pod_ic_recent",
                                               "pod_ic_rd_browser"};
static const char *const RP_ROW_TEXT[RR_N] = {"Now Playing",  "My Stations", "Recently Played", "Radio Browser",
                                              "Top Stations", "By Country",  "By Genre"};
static const int RP_ROW_ICON[RR_N] = {RI_NOW, RI_STATIONS, RI_RECENT, RI_BROWSER, RI_TOP, RI_COUNTRY, RI_GENRE};

const char *rp_row_text(int row) { return TR(RP_ROW_TEXT[row]); }
const char *rp_row_icon(int row) { return RP_ICON_NAME[RP_ROW_ICON[row]]; }

/* The rows of the root (dir 0) or of Radio Browser; their count. */
int rp_menu_rows(int dir, int *rows) {
    int i, n = 0;
    if (!dir) {
        if (rd_list()->n) {
            rows[n++] = RR_NOW;
        } else {
            rd_list_t last;
            memset(&last, 0, sizeof last);
            if (rd_last_read(&last)) rows[n++] = RR_NOW; /* the station last played: the first of Recently Played */
            rd_list_free(&last);
        }
    }
    for (i = dir ? RR_TOP : RR_MY; i <= (dir ? RR_GENRE : RR_BROWSER); ++i) rows[n++] = i;
    return n;
}

/* The countries A-Z by name (the directory's own order puts "The United Kingdom ..." under T): an insertion sort of the three offset tables, stable, near-sorted input is cheap. */
void rp_pick_sort(rd_list_t *l) {
    int i, j;
    for (i = 1; i < l->n; ++i) {
        unsigned n = l->name[i], u = l->url[i], f = l->info[i];
        for (j = i; j > 0 && cc_name_cmp(l->buf + l->name[j - 1], l->buf + n) > 0; --j)
            l->name[j] = l->name[j - 1], l->url[j] = l->url[j - 1], l->info[j] = l->info[j - 1];
        l->name[j] = n, l->url[j] = u, l->info[j] = f;
    }
}

/* The sections of the countries: the rank of the first letter of the name (a leading "The " dropped, as the Genres page ranks), az_sections' labelling. */
void rp_ranks(const rd_list_t *l, int n, unsigned char *rank) {
    int i;
    for (i = 0; i < n; ++i) rank[i] = (unsigned char)az_rank_of((unsigned char)*cc_name_key(rd_name(l, i)));
}

const char *rp_err_text(int e) {
    return e == RD_E_WIFI    ? TR("No Wi-Fi")
           : e == RD_E_CLOCK ? TR("Set the date first")
           : e == RD_E_EMPTY ? TR("No stations")
                             : TR("Directory unavailable. Tap to try again.");
}

/* The request of Top Stations (row RR_TOP), By Country, By Genre, or (row 0) of the picked country's or genre's stations: the path and its kind. */
int rp_path(int row, const rd_list_t *pick, int i, int genre, char *path, unsigned n) {
    char key[160];
    if (!row) {
        rd_url_escape(rd_url(pick, i), key, sizeof key);
        snprintf(path, n,
                 genre ? "/csv/stations/bytagexact/%s?" RP_QUERY : "/csv/stations/bycountrycodeexact/%s?" RP_QUERY,
                 key);
        return 1;
    }
    snprintf(path, n, "%s",
             row == RR_TOP     ? "/csv/stations/topvote/100?hidebroken=true"
             : row == RR_GENRE ? "/csv/tags?order=stationcount&reverse=true&limit=60"
                               : "/csv/countries?order=name&hidebroken=true");
    return row == RR_TOP ? 1 : row == RR_GENRE ? 3 : 2;
}

/* Station i of l (My Stations) out of the file, with its toast; rd_fav_remove's answer. */
int rp_remove_one(const rd_list_t *l, int i) {
    unsigned char bits[(RD_MAX + 8) / 8];
    int r;
    memset(bits, 0, sizeof bits);
    bits[i >> 3] = (unsigned char)(1 << (i & 7));
    r = rd_fav_remove(l, bits);
    if (r < 0)
        pod_toast(TR("Could not save My Stations"));
    else if (r > 0)
        pod_toast(TR("Removed from My Stations"));
    return r;
}

/* The address's host (no user info, an IPv6 one without its brackets) into out (cut to n - 1 bytes); its length, 0 when there is none. */
unsigned rp_url_host(const char *url, char *out, unsigned n) {
    const char *a = strstr(url, "://"), *e, *h, *t;
    unsigned k;
    a = a ? a + 3 : url;
    for (e = a; *e && !strchr("/?#", *e); ++e) {
    }
    for (h = a, t = a; t < e; ++t)
        if (*t == '@') h = t + 1; /* the host follows the last '@' of the authority */
    if (*h == '[') { /* [v6]: up to the bracket, then the end or a port */
        for (t = ++h; t < e && *t != ']'; ++t) {
        }
        if (t == e || (t + 1 < e && t[1] != ':')) t = h;
    } else
        for (t = h; t < e && *t != ':'; ++t) {
        }
    for (k = 0; n && k + 1 < n && h + k < t; ++k) out[k] = h[k];
    if (n) out[k] = 0;
    return (unsigned)(t - h);
}

/* An address the player can open (rd_playable) with a host, and no space. */
int rp_url_ok(const char *s) {
    return (!strncasecmp(s, "http://", 7) || !strncasecmp(s, "https://", 8)) && rd_playable(s) && !strchr(s, ' ') &&
           rp_url_host(s, (char *)0, 0) > 0;
}

/* Import from Card: the card's playlists appended to favourites.m3u, a toast. */
int rp_import(void) {
    char msg[64];
    int full = 0, r = rd_fav_import(&full);
    if (r == -1)
        pod_toast(TR("Could not save My Stations"));
    else if (r == -2)
        pod_toast(TR("No playlists in the Radio folder"));
    else if (full)
        pod_toast(TR("My Stations is full"));
    else if (!r)
        pod_toast(TR("No new stations"));
    else {
        m1_fmt(msg, sizeof msg, TR(r == 1 ? "Added %d station" : "Added %d stations"), r);
        pod_toast(msg);
    }
    return r;
}

/* Clear Recently Played: radio-recent emptied, a toast. */
int rp_clear_recent(void) {
    int ok = rd_recent_clear();
    pod_toast(TR(ok ? "Cleared Recently Played" : "Could not clear Recently Played"));
    return ok;
}

/* A station without a logo, s x s pixels: a #2B2B2B card with the grey radio glyph, two thirds of it. */
void rp_art_card(void *win, unsigned *px, int s) {
    int gs = s * 2 / 3, i, x, y, o = (s - gs) / 2;
    unsigned card = pal_light() ? 0xeae5e5u : RP_CARD, *gl;
    for (i = 0; i < s * s; ++i) px[i] = 0xff000000u | card;
    gl = calloc((unsigned)(gs * gs), 4);
    if (gl && cc_decode(win, "pod_ic_rd_art", 1, (unsigned)gs, 1, gl)) {
        for (y = 0; y < gs; ++y)
            for (x = 0; x < gs; ++x) {
                unsigned c = gl[y * gs + x], m = c & 255, ch, cov;
                int sh;
                if ((c >> 8 & 255) > m) m = c >> 8 & 255;
                if ((c >> 16 & 255) > m) m = c >> 16 & 255;
                if (!m) continue;
                cov = m * 255 / RP_INK;
                if (cov > 255) cov = 255;
                for (ch = 0, sh = 0; sh < 24; sh += 8)
                    ch |= (((c >> sh & 255) + (card >> sh & 255) * (255 - cov) / 255) & 255) << sh;
                px[(y + o) * s + x + o] = 0xff000000u | ch;
            }
    }
    free(gl);
}

/* The Radio page (Home's menu, Extras and the Pod), drawn by LVGL. */
int radio_open(void) { return lvradio_open(); }

/* The Radio page opened on My Stations, Recently Played or Search (Control Center shortcuts). */
int radio_open_at(int where) { return lvradio_open_at(where); }
