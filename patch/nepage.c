/* NetEase Cloud Music browse pages (patch/nepage.c, docs/modules/netease.md "Browsing"): the main window m1plus_nemusic, its eight-frame levels, the root
 * account / recommendations / podcasts / My Music entries, API lists through patch/neapi.c and the row sheet's Play Now / Like actions. The stock list holds one
 * view the payload paints in EVT_AFTER_PAINT; every API result is taken by the 250 ms page timer on the UI thread and ignored once the page or level is gone. */
#include "offsets.inc"
#include "stock.h"
#include "common.h"
#include "home.h"
#include "i18n.h"
#include "grid.h"
#include "libsrc.h"
#include "keyboard.h"
#include "rowmenu.h"
#include "covercache.h"
#include "fnv.h"
#include "necover.h"
#include "neaudio.h"
#include "neapi.h"
#include "nelist.h"
#include "neplay.h"
#include "nelogin.h"
#include "nepage.h"

#define NE_PAGE_MS 250u
#define NE_LIST_TTL_S 300u
#define NE_LIST_SAVE_MS 2000u
#define NE_PAGE_RETRY_MS 30000u
#define NP_ROW_H POD_ROW_H
#define NP_TRACK_H LIST_ROW_H
#define NP_TOP_MENU 60
#define NP_TOP_ROOT 80
#define NP_TOP_UNLOGGED 220
#define NP_TOP_TRACKS SG_TOP
#define NP_W 320
#define NP_ICON 24
#define NP_ICON_X 16
#define NP_COVER 40
#define NP_COVER_X 8
#define NP_TEXT_X 56
#define NP_TEXT_END RM_MORE_RIGHT
#define NP_BOTTOM 24
#define NP_FRAMES 8
#define NP_TILES 40
#define NP_ROW_LIKED 0x40
#define NP_PAGE_NEAR 160
#define NP_FOOTER_H 24
#define NP_ART_BAR_Y 54
#define NP_ART_CHIP_H 26
#define NP_ART_BAR_PITCH 28
#define NP_ART_AREA_N 6
#define NP_ART_TYPE_N 4
#define NP_ART_INIT_N 28
#define NP_ART_FILTER_STRIDE 32
#define NP_ART_LEFT 5
#define NP_ART_RIGHT 315
#define NP_ART_CHIP_PAD 12
#define NP_ART_PACK_PAD 4
#define NP_ART_CHIP_GAP 2
#define NP_CHIP_ON 0xff2e2c2cu /* #2C2C2E: the raised pill behind a selected artist filter chip */

enum {
    NP_ROOT,
    NP_REC_L1,
    NP_REC_PLAYLISTS,
    NP_REC_DAILY,
    NP_POD_L1,
    NP_POD_SUB,
    NP_POD_HOT,
    NP_POD_PROGRAMS,
    NP_MY_L1,
    NP_MY_RECENT,
    NP_MY_CREATED,
    NP_MY_SUBSCRIBED,
    NP_MY_ALBUMS,
    NP_PLAYLIST_TRACKS,
    NP_ALBUM_TRACKS,
    NP_CHART_L1,
    NP_CHART_MAIN,
    NP_CHART_OTHER,
    NP_CACHED,
    NP_ARTISTS,
    NP_ART_L1,
    NP_ARTIST_SONGS,
    NP_ARTIST_ALBUMS,
    NP_SEARCH_RESULTS
};

typedef struct {
    int kind, title_key;
    char id[NE_ID], title[NE_TITLE], query[KB_MAX + 1];
    int scroll;
    int area, type, initial;
} np_frame_t;

/* NetEase artist filter rows (patch/nepage.c): value keys; the paint and hit tests share the measured geometry. */
static const int np_art_areas[NP_ART_AREA_N] = {-1, 7, 96, 8, 16, 0};
static const char *const np_art_area_keys[NP_ART_AREA_N] = {"All", "Chinese", "Western", "Japanese", "Korean", "Other"};
static const int np_art_types[NP_ART_TYPE_N] = {-1, 1, 2, 3};
static const char *const np_art_type_keys[NP_ART_TYPE_N] = {"All", "Male", "Female", "Group"};
static const int np_art_initials[NP_ART_INIT_N] = {
    -1, 65, 66, 67, 68, 69, 70, 71, 72, 73, 74, 75, 76, 77, 78, 79, 80, 81, 82, 83, 84, 85, 86, 87, 88, 89, 90, 0,
};
static const char *const np_art_init_keys[NP_ART_INIT_N] = {
    "Popular", "A", "B", "C", "D", "E", "F", "G", "H", "I", "J", "K", "L", "M",
    "N",       "O", "P", "Q", "R", "S", "T", "U", "V", "W", "X", "Y", "Z", "#",
};

static unsigned np_seq __attribute__((section(".scratch")));

static struct {
    void *win, *list_w, *sv, *view, *status, *spin, *title, *big, *fade, *st_title, *st_sub, *st_badge, *st_chip_on,
        *st_chip_off, *st_value;
    void *btn_play, *btn_shuffle, *btn_more, *btn_search, *btn_scan, *btn_import;
    rowmenu_t rm, popup;
    grid_t g;
    void *chev;
    ne_rows_t rows;
    np_frame_t stack[NP_FRAMES];
    int depth;
    unsigned gen, req_gen, timer, timer_ms, auth_gen;
    int waiting_kind, loading, account_pending, account_loaded, logged, vip;
    const char *error_key;
    char uid[NE_ID], nick[96];
    int press, down, retry_down;
    m1_tap_t tap;
    int title_on, noscroll, dirty;
    char search[KB_MAX + 1];
    int like_wait, like_idx[8], nlike_idx;
    int cover_wait;
    int page_offset, page_more, page_loading_more, page_error;
    unsigned page_retry_at;
    int refreshing, cache_stale, cache_first_n, cache_first_more, cache_ok, cache_hit, force_refresh, cache_dirty, dark;
    unsigned cache_dirty_ms;
    char cache_key[NE_LIST_KEY_MAX];
    int filter_down;
    int art_area_x[NP_ART_AREA_N], art_area_w[NP_ART_AREA_N];
    int art_type_x[NP_ART_TYPE_N], art_type_w[NP_ART_TYPE_N];
    int art_init_x[NP_ART_INIT_N], art_init_w[NP_ART_INIT_N];
    unsigned char art_area_row[NP_ART_AREA_N];
    unsigned char art_type_row[NP_ART_TYPE_N];
    unsigned char art_init_row[NP_ART_INIT_N];
    int art_area_rows, art_type_rows, art_init_rows, art_layout_ready;
} np __attribute__((section(".scratch")));

static void np_load(int keep);
static int neg_tick(const void *timer);
static void np_redraw(void);
static void np_retry_more(void);
static void np_search_done(const char *text);

static const char *np_art_init_label(int i) { return i == 0 ? TR(np_art_init_keys[i]) : np_art_init_keys[i]; }
static const char *np_art_group_label(const char *const *keys, int init, int i) {
    return init ? np_art_init_label(i) : TR(keys[i]);
}

/* Wrap one filter group into the 5..315 column; multi-chip fill lines share their leftover width, lone chips stay compact. */
static int np_art_layout_group(const char *const *keys, int init, int n, int pad, int fill, int *xs, int *ws,
                               unsigned char *rows) {
    void *style = np.st_chip_on ? np.st_chip_on : (np.st_chip_off ? np.st_chip_off : np.st_badge);
    int row = 0, x = NP_ART_LEFT;
    for (int i = 0; i < n; ++i) {
        const char *label = np_art_group_label(keys, init, i);
        int tw = style ? m1_text_wn(style, 0, label, (unsigned)strlen(label)) : (int)strlen(label) * 8;
        int w = tw + pad;
        if (w > NP_ART_RIGHT - NP_ART_LEFT) w = NP_ART_RIGHT - NP_ART_LEFT;
        if (w < 0) w = 0;
        if (x > NP_ART_LEFT && x + w > NP_ART_RIGHT) {
            ++row;
            x = NP_ART_LEFT;
        }
        xs[i] = x;
        ws[i] = w;
        rows[i] = (unsigned char)row;
        x += w + NP_ART_CHIP_GAP;
    }
    if (fill) {
        for (int i = 0; i < n;) {
            int start = i, end = i;
            while (end + 1 < n && rows[end + 1] == rows[start]) ++end;
            int count = end - start + 1;
            int extra = NP_ART_RIGHT - (xs[end] + ws[end]);
            if (count > 1 && extra > 0) {
                int base = extra / count, rem = extra % count, cx = NP_ART_LEFT;
                for (int j = start; j <= end; ++j) {
                    ws[j] += base + (j - start < rem ? 1 : 0);
                    xs[j] = cx;
                    cx += ws[j] + NP_ART_CHIP_GAP;
                }
            }
            i = end + 1;
        }
    }
    return row + 1;
}

/* Measure the localized chips with the hidden 16 px filter style and wrap all three groups into the 5..315 column. */
static void np_art_layout_chips(void) {
    np.art_area_rows = np_art_layout_group(np_art_area_keys, 0, NP_ART_AREA_N, NP_ART_PACK_PAD, 1, np.art_area_x,
                                           np.art_area_w, np.art_area_row);
    np.art_type_rows = np_art_layout_group(np_art_type_keys, 0, NP_ART_TYPE_N, NP_ART_PACK_PAD, 1, np.art_type_x,
                                           np.art_type_w, np.art_type_row);
    np.art_init_rows = np_art_layout_group(np_art_init_keys, 1, NP_ART_INIT_N, NP_ART_CHIP_PAD, 0, np.art_init_x,
                                           np.art_init_w, np.art_init_row);
    np.art_layout_ready = 1;
}

static void np_art_layout_ensure(void) {
    if (!np.art_layout_ready) np_art_layout_chips();
}

static void np_copy(char *d, unsigned cap, const char *s) {
    unsigned n = 0;
    if (!cap) return;
    if (!s) s = "";
    while (s[n] && n + 1 < cap) d[n] = s[n], ++n;
    d[n] = 0;
}

static int np_is_track_kind(int k) {
    return k == NP_REC_DAILY || k == NP_POD_PROGRAMS || k == NP_MY_RECENT || k == NP_PLAYLIST_TRACKS ||
           k == NP_ALBUM_TRACKS || k == NP_CACHED || k == NP_ARTIST_SONGS || k == NP_SEARCH_RESULTS;
}

static int np_is_chart_list_kind(int k) { return k == NP_CHART_MAIN || k == NP_CHART_OTHER; }

static int np_is_api_menu_kind(int k) {
    return k == NP_REC_PLAYLISTS || k == NP_POD_SUB || k == NP_POD_HOT || k == NP_MY_CREATED || k == NP_MY_SUBSCRIBED ||
           k == NP_MY_ALBUMS || k == NP_ARTIST_ALBUMS;
}

static int np_scope_for(int kind);

static int np_paged_kind(int k) { return ne_scope_paged(np_scope_for(k)); }

static int np_is_song_row(const ne_row_t *r) { return r && (r->kind == NE_ROW_SONG || r->kind == NE_ROW_PROGRAM); }
static int np_is_track_row(const ne_row_t *r) { return np_is_song_row(r); }
static int np_row_two_lines(int kind) {
    return np_is_track_kind(kind) || np_is_api_menu_kind(kind) || np_is_chart_list_kind(kind);
}
static int np_row_h(int kind) {
    return np_is_track_kind(kind) || np_is_api_menu_kind(kind) || np_is_chart_list_kind(kind) ? NP_TRACK_H : NP_ROW_H;
}

static int np_rows_top(int kind) {
    if (kind == NP_ROOT) return np.logged ? NP_TOP_ROOT : NP_TOP_UNLOGGED;
    if (kind == NP_ARTISTS) {
        np_art_layout_ensure();
        return NP_ART_BAR_Y + (np.art_area_rows + np.art_type_rows + np.art_init_rows) * NP_ART_BAR_PITCH + 2;
    }
    if (np_is_track_kind(kind)) return NP_TOP_TRACKS;
    return NP_TOP_MENU;
}

/* Static menu levels use the shared 24 px row glyphs at x 16; API cover pages keep 40 px tiles at x 8. */
static int np_menu_kind(int kind) {
    return kind == NP_ROOT || kind == NP_REC_L1 || kind == NP_POD_L1 || kind == NP_MY_L1 || kind == NP_CHART_L1 ||
           kind == NP_ART_L1;
}
static int np_art_side(int kind) { return np_menu_kind(kind) ? NP_ICON : NP_COVER; }
static int np_art_x(int kind) { return np_menu_kind(kind) ? NP_ICON_X : NP_COVER_X; }

static int np_off(void) { return grid_sv_off(np.sv); }

static void np_redraw(void) {
    np.dirty = 0;
    if (np.sv) grid_sv_redraw(np.sv);
}

static void np_clear_rows(void) {
    if (np.rows.v) ne_rows_free(&np.rows);
    memset(&np.rows, 0, sizeof np.rows);
    if (np.g.tiles) grid_drop(&np.g);
}

static const char *np_err_key(int code) {
    if (code == NE_NOWIFI) return "No Wi-Fi";
    if (code == NE_NOCLOCK) return "Set the date first";
    if (code == NE_NOCERT) return "Certificates missing";
    if (code == NE_AUTH) return "Could not sign in";
    if (code == NE_BLOCKED) return "NetEase requested verification. Import a cookie file.";
    return "Can't connect";
}

static void np_show(void *w, int on) {
    if (!w) return;
    widget_set_visible(w, on, 0);
    widget_set_sensitive(w, on);
}

static void np_set_title(void) {
    if (np.depth < 0 || np.depth >= NP_FRAMES) return;
    np_frame_t *f = &np.stack[np.depth];
    const char *title = f->title_key ? TR(f->title) : f->title;
    if (np.big) m1_fit(np.big, title, SG_TITLE_W);
    if (np.title) m1_fit(np.title, title, NAV_CF_X - NAV_TITLE_X);
    if (np.title) widget_set_visible(np.title, 0, 0);
    np.title_on = 0;
}

static void np_title_update(void) {
    int off = np_off();
    if (np.title) {
        int on = np.noscroll || m1_title_gone(off, 0);
        m1_title_set(np.title, &np.title_on, on);
    }
    if (np.fade) grid_fade(np.fade, off > 0);
}

static int np_footer_y(int kind) {
    return np_rows_top(kind) + np.rows.n * np_row_h(kind) + (np.rows.truncated ? 24 : 0);
}

static int np_footer_h(int kind) {
    return np_paged_kind(kind) && (np.page_loading_more || np.page_error) ? NP_FOOTER_H : 0;
}

static int np_content_h(void) {
    int kind = np.depth >= 0 ? np.stack[np.depth].kind : NP_ROOT;
    int h = GRID_VIEW_H;
    int end =
        np_rows_top(kind) + np.rows.n * np_row_h(kind) + NP_BOTTOM + (np.rows.truncated ? 24 : 0) + np_footer_h(kind);
    if (end > h) h = end;
    return h;
}

static void np_update_layout(void) {
    int kind = np.depth >= 0 ? np.stack[np.depth].kind : NP_ROOT;
    int track = np_is_track_kind(kind);
    int h = np_content_h();
    if (np.view) widget_resize(np.view, NP_W, h);
    if (np.sv) widget_set_prop_int(np.sv, "virtual_h", h);
    if (np.sv && !np.loading && !np.page_loading_more && (!np.page_more || np.page_error)) {
        int max = h > GRID_VIEW_H ? h - GRID_VIEW_H : 0;
        if (np_off() > max) {
            widget_set_prop_int(np.sv, "yoffset", max);
            np_title_update();
        }
    }
    int pills = track && np.rows.n > 0 && !np.loading && !np.error_key;
    np_show(np.btn_play, pills);
    np_show(np.btn_shuffle, pills);
    int unlogged = kind == NP_ROOT && !np.logged;
    np_show(np.btn_scan, unlogged);
    np_show(np.btn_import, unlogged);
}

static void np_update_status(void) {
    int kind = np.depth >= 0 ? np.stack[np.depth].kind : NP_ROOT;
    const char *key = 0;
    if (np.loading)
        key = "Loading…";
    else if (np.error_key)
        key = np.error_key;
    else if (np.rows.n == 0 &&
             (np_is_track_kind(kind) || np_is_api_menu_kind(kind) || np_is_chart_list_kind(kind) ||
              kind == NP_ARTISTS) &&
             !(np_paged_kind(kind) && (np.page_more || np.page_loading_more || np.page_error)))
        key = "No Results";
    if (np.status) {
        if (key) {
            widget_set_tr_text(np.status, key);
            widget_set_visible(np.status, 1, 0);
            widget_set_sensitive(np.status, 1);
        } else {
            widget_set_visible(np.status, 0, 0);
            widget_set_sensitive(np.status, 0);
        }
    }
    if (np.spin) widget_set_visible(np.spin, np.loading != 0, 0);
    if (np.view) widget_set_sensitive(np.view, 1);
    np.dirty = 1;
}

static void np_build_root_rows(void) {
    np_clear_rows();
    int n = np.logged ? 6 : 1;
    np.rows.v = (ne_row_t *)calloc((unsigned)n, sizeof *np.rows.v);
    if (!np.rows.v) return;
    np.rows.n = n;
    ne_row_t *r = np.rows.v;
    if (np.logged) {
        r[0].kind = NE_ROW_PLAYLIST;
        np_copy(r[0].id, sizeof r[0].id, "rec");
        np_copy(r[0].title, sizeof r[0].title, TR("Recommendations"));
        np_copy(r[0].art, sizeof r[0].art, "pod_ic_netease");
        r[1].kind = NE_ROW_PLAYLIST;
        np_copy(r[1].id, sizeof r[1].id, "charts");
        np_copy(r[1].title, sizeof r[1].title, TR("Charts"));
        np_copy(r[1].art, sizeof r[1].art, "pod_ic_lsstats");
        r[2].kind = NE_ROW_PLAYLIST;
        np_copy(r[2].id, sizeof r[2].id, "artist");
        np_copy(r[2].title, sizeof r[2].title, TR("Artists"));
        np_copy(r[2].art, sizeof r[2].art, "pod_ic_artists");
        r[3].kind = NE_ROW_PLAYLIST;
        np_copy(r[3].id, sizeof r[3].id, "pod");
        np_copy(r[3].title, sizeof r[3].title, TR("Podcasts"));
        np_copy(r[3].art, sizeof r[3].art, "pod_ic_podcasts");
        r[4].kind = NE_ROW_PLAYLIST;
        np_copy(r[4].id, sizeof r[4].id, "my");
        np_copy(r[4].title, sizeof r[4].title, TR("My Music"));
        np_copy(r[4].art, sizeof r[4].art, "pod_ic_fav");
        r[5].kind = NE_ROW_PLAYLIST;
        np_copy(r[5].id, sizeof r[5].id, "cached");
        np_copy(r[5].title, sizeof r[5].title, TR("Cached Songs"));
        np_copy(r[5].art, sizeof r[5].art, "pod_ic_songs");
    } else {
        r[0].kind = NE_ROW_PLAYLIST;
        np_copy(r[0].id, sizeof r[0].id, "cached");
        np_copy(r[0].title, sizeof r[0].title, TR("Cached Songs"));
        np_copy(r[0].art, sizeof r[0].art, "pod_ic_songs");
    }
}

static void np_build_cached_rows(void) {
    np_clear_rows();
    ne_cache_rows(&np.rows);
}

static void np_build_l1_rows(int kind) {
    np_clear_rows();
    int n = kind == NP_REC_L1 || kind == NP_POD_L1 || kind == NP_CHART_L1 || kind == NP_ART_L1 ? 2 : 4;
    np.rows.v = (ne_row_t *)calloc((unsigned)n, sizeof *np.rows.v);
    if (!np.rows.v) return;
    np.rows.n = n;
    ne_row_t *r = np.rows.v;
    if (kind == NP_ART_L1) {
        np_copy(r[0].id, sizeof r[0].id, "art_songs");
        np_copy(r[0].title, sizeof r[0].title, TR("Hot Songs"));
        np_copy(r[0].art, sizeof r[0].art, "pod_ic_songs");
        np_copy(r[1].id, sizeof r[1].id, "art_albums");
        np_copy(r[1].title, sizeof r[1].title, TR("Albums"));
        np_copy(r[1].art, sizeof r[1].art, "pod_ic_albums");
    } else if (kind == NP_REC_L1) {
        np_copy(r[0].id, sizeof r[0].id, "rec_pl");
        np_copy(r[0].title, sizeof r[0].title, TR("Recommended Playlists"));
        np_copy(r[0].art, sizeof r[0].art, "pod_ic_playlists");
        np_copy(r[1].id, sizeof r[1].id, "rec_daily");
        np_copy(r[1].title, sizeof r[1].title, TR("Daily Recommendations"));
        np_copy(r[1].art, sizeof r[1].art, "pod_ic_recentadd");
    } else if (kind == NP_POD_L1) {
        np_copy(r[0].id, sizeof r[0].id, "pod_sub");
        np_copy(r[0].title, sizeof r[0].title, TR("My Subscriptions"));
        np_copy(r[0].art, sizeof r[0].art, "pod_ic_podcasts");
        np_copy(r[1].id, sizeof r[1].id, "pod_hot");
        np_copy(r[1].title, sizeof r[1].title, TR("Discover Podcasts"));
        np_copy(r[1].art, sizeof r[1].art, "pod_ic_rd_browser");
    } else if (kind == NP_CHART_L1) {
        np_copy(r[0].id, sizeof r[0].id, "chart_main");
        np_copy(r[0].title, sizeof r[0].title, TR("Official Charts"));
        np_copy(r[0].art, sizeof r[0].art, "pod_ic_lsstats");
        np_copy(r[1].id, sizeof r[1].id, "chart_other");
        np_copy(r[1].title, sizeof r[1].title, TR("Other Charts"));
        np_copy(r[1].art, sizeof r[1].art, "pod_ic_playlists");
    } else {
        np_copy(r[0].id, sizeof r[0].id, "my_recent");
        np_copy(r[0].title, sizeof r[0].title, TR("Recently Played"));
        np_copy(r[0].art, sizeof r[0].art, "pod_ic_recent");
        np_copy(r[1].id, sizeof r[1].id, "my_created");
        np_copy(r[1].title, sizeof r[1].title, TR("Created Playlists"));
        np_copy(r[1].art, sizeof r[1].art, "pod_ic_playlists");
        np_copy(r[2].id, sizeof r[2].id, "my_sub");
        np_copy(r[2].title, sizeof r[2].title, TR("Subscribed Playlists"));
        np_copy(r[2].art, sizeof r[2].art, "pod_ic_fav");
        np_copy(r[3].id, sizeof r[3].id, "my_albums");
        np_copy(r[3].title, sizeof r[3].title, TR("Albums"));
        np_copy(r[3].art, sizeof r[3].art, "pod_ic_albums");
    }
    for (int i = 0; i < n; ++i) r[i].kind = NE_ROW_PLAYLIST;
}

static int np_scope_for(int kind) {
    switch (kind) {
    case NP_REC_PLAYLISTS:
        return NE_SCOPE_PERSONALIZED;
    case NP_REC_DAILY:
        return NE_SCOPE_RECOMMEND;
    case NP_POD_SUB:
        return NE_SCOPE_DJ_SUB;
    case NP_POD_HOT:
        return NE_SCOPE_DJ_HOT;
    case NP_POD_PROGRAMS:
        return NE_SCOPE_DJ_PROGRAMS;
    case NP_MY_RECENT:
        return NE_SCOPE_RECENT;
    case NP_MY_CREATED:
    case NP_MY_SUBSCRIBED:
        return NE_SCOPE_PLAYLISTS;
    case NP_MY_ALBUMS:
        return NE_SCOPE_ALBUMS;
    case NP_PLAYLIST_TRACKS:
        return NE_SCOPE_PLAYLIST_TRACKS;
    case NP_ALBUM_TRACKS:
        return NE_SCOPE_ALBUM_TRACKS;
    case NP_CHART_MAIN:
    case NP_CHART_OTHER:
        return NE_SCOPE_TOPLIST;
    case NP_ARTISTS:
        return NE_SCOPE_ARTISTS;
    case NP_ARTIST_SONGS:
        return NE_SCOPE_ARTIST_SONGS;
    case NP_ARTIST_ALBUMS:
        return NE_SCOPE_ARTIST_ALBUMS;
    case NP_SEARCH_RESULTS:
        return NE_SCOPE_SEARCH;
    }
    return 0;
}

static const char *np_frame_id(int kind) {
    if (np.depth < 0) return (const char *)0;
    if (kind == NP_PLAYLIST_TRACKS || kind == NP_ALBUM_TRACKS || kind == NP_POD_PROGRAMS || kind == NP_ARTIST_SONGS ||
        kind == NP_ARTIST_ALBUMS)
        return np.stack[np.depth].id;
    if (kind == NP_SEARCH_RESULTS) return np.stack[np.depth].query;
    if (kind == NP_MY_CREATED || kind == NP_MY_SUBSCRIBED) return np.uid[0] ? np.uid : (const char *)0;
    return (const char *)0;
}

static void np_request_account(void) {
    np.waiting_kind = NE_KIND_ACCOUNT;
    np.req_gen = np.gen;
    np.account_pending = 1;
    int r = ne_api_account(np.gen);
    if (r != NE_OK) {
        np.account_pending = 0;
        np.waiting_kind = 0;
        np.error_key = np_err_key(r);
    }
}

static int np_cache_account_kind(int kind) {
    return kind == NP_REC_PLAYLISTS || kind == NP_REC_DAILY || kind == NP_POD_SUB || kind == NP_MY_RECENT ||
           kind == NP_MY_CREATED || kind == NP_MY_SUBSCRIBED || kind == NP_MY_ALBUMS;
}

/* Stable printable key for the current list frame: kind/scope/id/artist filters and the account uid only for account lists. */
static int np_cache_key(char *out, unsigned cap) {
    if (np.depth < 0 || np.depth >= NP_FRAMES) return 0;
    np_frame_t *f = &np.stack[np.depth];
    int scope = np_scope_for(f->kind);
    if (!scope) return 0;
    int acct = np_cache_account_kind(f->kind);
    if (acct && !np.uid[0]) return 0;
    const char *id = np_frame_id(f->kind);
    char sid[NE_ID];
    if (f->kind == NP_SEARCH_RESULTS) {
        snprintf(sid, sizeof sid, "search-%08x", m1_fnv(FNV_SEED, f->query));
        id = sid;
    } else if (!id)
        id = "";
    int n = snprintf(out, cap, "kind=%d;scope=%d;id=%s;area=%d;type=%d;init=%d", f->kind, scope, id, f->area, f->type,
                     f->initial);
    if (n < 0 || (unsigned)n >= cap) return 0;
    if (acct) {
        int m = snprintf(out + n, cap - (unsigned)n, ";uid=%s", np.uid);
        if (m < 0 || (unsigned)m >= cap - (unsigned)n) return 0;
        n += m;
    }
    if (n <= 0 || n >= NE_LIST_KEY_MAX) return 0;
    for (int i = 0; i < n; ++i) {
        unsigned char c = (unsigned char)out[i];
        if (c < 0x20 || c > 0x7e) return 0;
    }
    return 1;
}

static int np_cache_save(void) {
    if (!np.cache_ok) return -1;
    unsigned char liked[(NE_ROWS_MAX + 7) / 8];
    memset(liked, 0, sizeof liked);
    for (int i = 0; i < np.rows.n && i < NE_ROWS_MAX; ++i)
        if (np.rows.v[i].flags & NP_ROW_LIKED) {
            liked[i >> 3] |= (unsigned char)(1u << (i & 7));
            np.rows.v[i].flags &= (unsigned char)~NP_ROW_LIKED;
        }
    ne_list_cache_t c;
    memset(&c, 0, sizeof c);
    c.rows.v = np.rows.v;
    c.rows.n = np.rows.n;
    c.rows.truncated = np.rows.truncated ? 1 : 0;
    c.rows.more = np.page_more;
    c.rows.raw_n = np.rows.n;
    c.more = np.page_more;
    c.offset = np.page_offset;
    c.truncated = np.rows.truncated ? 1 : 0;
    c.first_n = np.cache_first_n;
    c.first_more = np.cache_first_more;
    int rc = ne_list_save(np.cache_key, &c);
    for (int i = 0; i < np.rows.n && i < NE_ROWS_MAX; ++i)
        if (liked[i >> 3] & (1u << (i & 7))) np.rows.v[i].flags |= NP_ROW_LIKED;
    if (rc == 0) {
        np.cache_dirty = 0;
        np.cache_dirty_ms = 0;
    } else {
        np.cache_dirty = 1;
        np.cache_dirty_ms = (unsigned)time_now_ms();
    }
    return rc;
}

static void np_cache_defer(void) {
    if (!np.cache_ok) return;
    if (!np.cache_dirty) np.cache_dirty_ms = (unsigned)time_now_ms();
    np.cache_dirty = 1;
}

static void np_cache_flush(void) {
    if (np.cache_dirty) np_cache_save();
}

static int np_cache_str_same(const char *a, const char *b) {
    for (;;) {
        unsigned char ca = (unsigned char)*a++, cb = (unsigned char)*b++;
        if (!ca || !cb) return ca == cb;
        if (ca < 0x20 || ca == 0x7f) ca = ' ';
        if (cb < 0x20 || cb == 0x7f) cb = ' ';
        if (ca != cb) return 0;
    }
}

static int np_row_same(const ne_row_t *a, const ne_row_t *b) {
    unsigned char fa = (unsigned char)(a->flags & ~NP_ROW_LIKED);
    unsigned char fb = (unsigned char)(b->flags & ~NP_ROW_LIKED);
    return a->kind == b->kind && fa == fb && a->duration_ms == b->duration_ms && np_cache_str_same(a->id, b->id) &&
           np_cache_str_same(a->title, b->title) && np_cache_str_same(a->sub, b->sub) &&
           np_cache_str_same(a->album, b->album) && np_cache_str_same(a->art, b->art);
}

/* Fresh first page (already filtered/truncated) matches the cached first page's rows and more flag. */
static int np_cache_same(const ne_rows_t *fresh, int more) {
    if (fresh->n != np.cache_first_n || more != np.cache_first_more) return 0;
    if (fresh->n > np.rows.n || (fresh->n > 0 && (!fresh->v || !np.rows.v))) return 0;
    for (int i = 0; i < fresh->n; ++i)
        if (!np_row_same(&fresh->v[i], &np.rows.v[i])) return 0;
    return 1;
}

static void np_load(int keep) {
    (void)keep;
    if (np.depth < 0 || np.depth >= NP_FRAMES) return;
    np_cache_flush();
    int force = np.force_refresh;
    np.force_refresh = 0;
    rowmenu_close(&np.rm);
    rowmenu_close(&np.popup);
    if (np.waiting_kind && np.req_gen) ne_api_drop(np.waiting_kind, np.req_gen);
    ne_api_drop(NE_KIND_ROWS, 0);
    np.gen = ++np_seq;
    if (np.gen == 0) np.gen = ++np_seq;
    np.waiting_kind = 0;
    np.req_gen = 0;
    np.loading = 0;
    np.error_key = 0;
    np.press = np.down = np.retry_down = 0;
    np.like_wait = 0;
    np.nlike_idx = 0;
    np.cover_wait = 0;
    np.account_pending = 0;
    np.page_offset = 0;
    np.page_more = 0;
    np.page_loading_more = 0;
    np.page_error = 0;
    np.page_retry_at = 0;
    np.refreshing = 0;
    np.cache_stale = 0;
    np.cache_first_n = 0;
    np.cache_first_more = 0;
    np.cache_ok = 0;
    np.cache_hit = 0;
    np.cache_dirty = 0;
    np.cache_dirty_ms = 0;
    np.cache_key[0] = 0;
    np.filter_down = 0;
    if (np.sv) widget_set_prop_int(np.sv, "yoffset", 0);
    np_clear_rows();
    np_frame_t *f = &np.stack[np.depth];
    if (f->kind == NP_ARTISTS) np_art_layout_chips();
    grid_shape(&np.g, np_art_side(f->kind), np_menu_kind(f->kind) ? 0 : LIST_R, 1);
    np_set_title();
    if (f->kind == NP_ROOT) {
        np_build_root_rows();
        np_update_layout();
        if (np.logged && !np.account_loaded) np_request_account();
    } else if (f->kind == NP_REC_L1 || f->kind == NP_POD_L1 || f->kind == NP_MY_L1 || f->kind == NP_CHART_L1 ||
               f->kind == NP_ART_L1) {
        np_build_l1_rows(f->kind);
        np_update_layout();
    } else if (f->kind == NP_CACHED) {
        np_build_cached_rows();
        np_update_layout();
    } else {
        int hit = 0, fresh = 0;
        if (np_cache_key(np.cache_key, sizeof np.cache_key)) {
            np.cache_ok = 1;
            ne_list_cache_t lc;
            if (ne_list_load(np.cache_key, &lc)) {
                hit = 1;
                np.cache_hit = 1;
                unsigned now = (unsigned)time((long *)0);
                fresh = lc.saved && now >= lc.saved && now - lc.saved < NE_LIST_TTL_S;
                np.rows = lc.rows;
                np.page_offset = lc.offset;
                np.page_more = lc.more;
                np.cache_first_n = lc.first_n;
                np.cache_first_more = lc.first_more;
                np.cache_stale = 1;
                np.loading = 0;
                np.error_key = 0;
            }
        }
        if (hit && fresh && !force) {
            np.waiting_kind = 0;
            np.req_gen = 0;
            np.cache_stale = 0;
        } else {
            if (!hit) np.loading = 1;
            np.waiting_kind = NE_KIND_ROWS;
            np.req_gen = np.gen;
            int r;
            if (f->kind == NP_ARTISTS)
                r = ne_api_artists(f->area, f->type, f->initial, 0, np.gen);
            else {
                int scope = np_scope_for(f->kind);
                r = ne_api_rows(scope, np_frame_id(f->kind), 0, np.gen);
            }
            if (r != NE_OK) {
                np.waiting_kind = 0;
                np.req_gen = 0;
                np.loading = 0;
                if (hit) {
                    np.refreshing = 0;
                    np.error_key = 0;
                    np.cache_stale = 1;
                } else
                    np.error_key = np_err_key(r);
            } else if (hit) {
                np.refreshing = 1;
                np.loading = 0;
            }
        }
        np_update_layout();
    }
    np_update_status();
    np_title_update();
    np.dirty = 1;
    np_redraw();
}

static void np_push(int kind, int title_key, const char *title, const char *id) {
    if (np.depth < 0 || np.depth >= NP_FRAMES - 1) return;
    np.stack[np.depth].scroll = np_off();
    ++np.depth;
    np_frame_t *f = &np.stack[np.depth];
    memset(f, 0, sizeof *f);
    f->kind = kind;
    f->title_key = title_key;
    f->area = -1;
    f->type = -1;
    f->initial = -1;
    np_copy(f->title, sizeof f->title, title);
    np_copy(f->id, sizeof f->id, id ? id : "");
    np_load(0);
}

static void np_search_done(const char *text) {
    if (!np.win || !text || !text[0] || np.depth < 0 || np.depth >= NP_FRAMES - 1) return;
    np_copy(np.search, sizeof np.search, text);
    np.stack[np.depth].scroll = np_off();
    ++np.depth;
    np_frame_t *f = &np.stack[np.depth];
    memset(f, 0, sizeof *f);
    f->kind = NP_SEARCH_RESULTS;
    f->area = f->type = f->initial = -1;
    np_copy(f->title, sizeof f->title, text);
    np_copy(f->query, sizeof f->query, text);
    np_load(0);
}

static void np_open_search(void) {
    if (!np.win) return;
    (void)keyboard_open(TR("Search"), TR("Search"), np.search[0] ? np.search : (const char *)0, np_search_done,
                        (kb_cancel_fn)0, 0);
}

static int np_activate_row(int r) {
    if (r < 0 || r >= np.rows.n || np.depth < 0) return 0;
    ne_row_t *row = &np.rows.v[r];
    int kind = np.stack[np.depth].kind;
    if (kind == NP_ROOT) {
        if (!strcmp(row->id, "cached")) {
            np_push(NP_CACHED, 1, "Cached Songs", "");
            return 1;
        }
        if (np.logged) {
            if (!strcmp(row->id, "rec"))
                np_push(NP_REC_L1, 1, "Recommendations", "");
            else if (!strcmp(row->id, "charts"))
                np_push(NP_CHART_L1, 1, "Charts", "");
            else if (!strcmp(row->id, "artist"))
                np_push(NP_ARTISTS, 1, "Artists", "");
            else if (!strcmp(row->id, "pod"))
                np_push(NP_POD_L1, 1, "Podcasts", "");
            else if (!strcmp(row->id, "my"))
                np_push(NP_MY_L1, 1, "My Music", "");
        }
        return 1;
    }
    if (kind == NP_ARTISTS) {
        if (row->kind == NE_ROW_ARTIST) np_push(NP_ART_L1, 0, row->title, row->id);
        return 1;
    }
    if (kind == NP_ART_L1) {
        char aid[NE_ID];
        np_copy(aid, sizeof aid, np.stack[np.depth].id);
        if (!strcmp(row->id, "art_songs"))
            np_push(NP_ARTIST_SONGS, 1, "Hot Songs", aid);
        else if (!strcmp(row->id, "art_albums"))
            np_push(NP_ARTIST_ALBUMS, 1, "Albums", aid);
        return 1;
    }
    if (kind == NP_REC_L1) {
        if (!strcmp(row->id, "rec_pl"))
            np_push(NP_REC_PLAYLISTS, 1, "Recommended Playlists", "");
        else
            np_push(NP_REC_DAILY, 1, "Daily Recommendations", "");
        return 1;
    }
    if (kind == NP_POD_L1) {
        if (!strcmp(row->id, "pod_sub"))
            np_push(NP_POD_SUB, 1, "My Subscriptions", "");
        else
            np_push(NP_POD_HOT, 1, "Discover Podcasts", "");
        return 1;
    }
    if (kind == NP_MY_L1) {
        if (!strcmp(row->id, "my_recent"))
            np_push(NP_MY_RECENT, 1, "Recently Played", "");
        else if (!strcmp(row->id, "my_created"))
            np_push(NP_MY_CREATED, 1, "Created Playlists", "");
        else if (!strcmp(row->id, "my_sub"))
            np_push(NP_MY_SUBSCRIBED, 1, "Subscribed Playlists", "");
        else
            np_push(NP_MY_ALBUMS, 1, "Albums", "");
        return 1;
    }
    if (kind == NP_CHART_L1) {
        if (!strcmp(row->id, "chart_main"))
            np_push(NP_CHART_MAIN, 1, "Official Charts", "");
        else if (!strcmp(row->id, "chart_other"))
            np_push(NP_CHART_OTHER, 1, "Other Charts", "");
        return 1;
    }
    if (np_is_chart_list_kind(kind)) {
        np_push(NP_PLAYLIST_TRACKS, 0, row->title, row->id);
        return 1;
    }
    if (np_is_api_menu_kind(kind)) {
        if (kind == NP_REC_PLAYLISTS || kind == NP_MY_CREATED || kind == NP_MY_SUBSCRIBED)
            np_push(NP_PLAYLIST_TRACKS, 0, row->title, row->id);
        else if (kind == NP_MY_ALBUMS || kind == NP_ARTIST_ALBUMS)
            np_push(NP_ALBUM_TRACKS, 0, row->title, row->id);
        else
            np_push(NP_POD_PROGRAMS, 0, row->title, row->id);
        return 1;
    }
    if (np_is_track_kind(kind)) {
        if (np_is_track_row(row)) {
            if (kind == NP_CACHED)
                ne_play_start_cached(np.rows.v, np.rows.n, r, 0);
            else
                ne_play_start(np.rows.v, np.rows.n, r, 0);
            return 1;
        }
    }
    return 0;
}

static void np_play_pill(int shuffle) {
    if (np.depth < 0 || !np_is_track_kind(np.stack[np.depth].kind) || np.rows.n <= 0) return;
    if (np.stack[np.depth].kind == NP_CACHED)
        ne_play_start_cached(np.rows.v, np.rows.n, 0, shuffle);
    else
        ne_play_start(np.rows.v, np.rows.n, 0, shuffle);
}

static void np_like_record(const ne_row_t *row, unsigned char *rec) {
    memset(rec, 0, REC_SIZE);
    int id = (int)NE_LIKE_REC_ID;
    memcpy(rec + REC_ID, &id, sizeof id);
    *(char **)(rec + REC_NAME) = (char *)row->id;
    *(char **)(rec + REC_TITLE) = (char *)row->title;
}

static int np_row_liked(const ne_row_t *row) {
    unsigned char rec[REC_SIZE];
    if (!row || !row->id[0]) return 0;
    np_like_record(row, rec);
    return ne_rec_liked(rec);
}

static void np_toggle_like(int r) {
    if (r < 0 || r >= np.rows.n) return;
    ne_row_t *row = &np.rows.v[r];
    if (!np_is_song_row(row)) return;
    unsigned char rec[REC_SIZE];
    np_like_record(row, rec);
    int v = ne_like_toggle(rec);
    if (v >= 0) {
        if (v)
            row->flags |= NP_ROW_LIKED;
        else
            row->flags &= (unsigned char)~NP_ROW_LIKED;
    }
    int found = 0;
    for (int i = 0; i < np.nlike_idx; ++i)
        if (np.like_idx[i] == r) found = 1;
    if (!found && np.nlike_idx < 8) np.like_idx[np.nlike_idx++] = r;
    np.like_wait = 20;
    np.dirty = 1;
}

static int np_is_cached_page(void) {
    return np.depth >= 0 && np.depth < NP_FRAMES && np.stack[np.depth].kind == NP_CACHED;
}

static void np_remove_cached_row(int r) {
    if (r < 0 || r >= np.rows.n) return;
    char id[NE_ID];
    np_copy(id, sizeof id, np.rows.v[r].id);
    if (!ne_cache_remove(id)) {
        pod_toast(TR("Storage unavailable"));
        return;
    }
    if (r + 1 < np.rows.n) memmove(&np.rows.v[r], &np.rows.v[r + 1], (unsigned)(np.rows.n - r - 1) * sizeof *np.rows.v);
    np.rows.n--;
    grid_drop(&np.g);
    grid_placeholder(&np.g);
    np_update_layout();
    np_update_status();
    np_title_update();
    np.dirty = 1;
    np_redraw();
}

static void np_clear_cached(void) {
    if (!pod_confirm(TR("Clear all cached songs?"))) return;
    if (ne_cache_clear() < 0) {
        pod_toast(TR("Storage unavailable"));
        return;
    }
    if (np.sv) widget_set_prop_int(np.sv, "yoffset", 0);
    np_build_cached_rows();
    grid_placeholder(&np.g);
    np_update_layout();
    np_update_status();
    np_title_update();
    np.dirty = 1;
    np_redraw();
}

static void np_on_rowmenu(int row, int act) {
    if (act == 0)
        np_activate_row(row);
    else if (act == 1)
        np_toggle_like(row);
    else if (act == 2)
        np_remove_cached_row(row);
}

static void np_open_rowmenu(int r) {
    if (r < 0 || r >= np.rows.n || !rowmenu_on(&np.rm) || !np_is_track_row(&np.rows.v[r])) return;
    int liked = np_row_liked(&np.rows.v[r]);
    rowmenu_row_t rows[3] = {
        {"Play Now", "rm_ic_pplay", 0},
        {liked ? "Unlike" : "Like", "rm_ic_fav", 1},
        {"Remove", "pod_ic_remove_red", 2},
    };
    rowmenu_open_rows(&np.rm, r, rows, np_is_cached_page() ? 3 : 2, np_on_rowmenu);
    np.dirty = 1;
}

static void np_on_popup(int row, int act) {
    (void)row;
    if (act == 0)
        nelogin_open();
    else if (act == 1) {
        np.force_refresh = 1;
        np.account_loaded = 0;
        np_load(0);
    } else if (act == 2)
        pod_open_neset();
    else if (act == 3)
        np_clear_cached();
}

static void np_open_popup(void) {
    if (!rowmenu_on(&np.popup)) return;
    if (np_is_cached_page()) {
        if (np.rows.n > 0) {
            rowmenu_row_t rows[2] = {
                {"Clear All", "pod_ic_remove_red", 3},
                {"Settings", "pod_ic_vssettings", 2},
            };
            rowmenu_open_rows(&np.popup, 0, rows, 2, np_on_popup);
        } else {
            rowmenu_row_t rows[1] = {{"Settings", "pod_ic_vssettings", 2}};
            rowmenu_open_rows(&np.popup, 0, rows, 1, np_on_popup);
        }
        return;
    }
    if (np.logged) {
        rowmenu_row_t rows[3] = {
            {"Account", "pod_ic_vsserver", 0},
            {"Refresh Data", "pod_ic_vsrefresh", 1},
            {"Settings", "pod_ic_vssettings", 2},
        };
        rowmenu_open_rows(&np.popup, 0, rows, 3, np_on_popup);
    } else {
        rowmenu_row_t rows[2] = {
            {"Scan with NetEase Cloud Music", "pod_ic_netease", 0},
            {"Settings", "pod_ic_vssettings", 2},
        };
        rowmenu_open_rows(&np.popup, 0, rows, 2, np_on_popup);
    }
}

static void np_sync_likes(void) {
    int changed = 0;
    for (int i = 0; i < np.nlike_idx; ++i) {
        int r = np.like_idx[i];
        if (r < 0 || r >= np.rows.n) continue;
        ne_row_t *row = &np.rows.v[r];
        if (!np_is_song_row(row)) continue;
        int liked = np_row_liked(row);
        unsigned char old = row->flags & NP_ROW_LIKED;
        if (liked && !old) row->flags |= NP_ROW_LIKED, changed = 1;
        if (!liked && old) row->flags &= (unsigned char)~NP_ROW_LIKED, changed = 1;
    }
    if (changed) np.dirty = 1;
}

/* ---------------------------------------------------------------------------
 * Cover / icon tiles
 */
static int np_is_icon(const char *s) { return s && (s[0] == 'p' && s[1] == 'o' && s[2] == 'd' && s[3] == '_'); }

static int np_cover_path(const ne_row_t *row, char *path, unsigned cap) {
    if (np.depth >= 0 && np.depth < NP_FRAMES && np.stack[np.depth].kind == NP_CACHED)
        return ne_cached_cover_get(row->art, path, cap);
    return ne_cover_get(row->art, 0, path, cap);
}

static void np_prep_tile(grid_tile_t *t, int r) {
    if (!t || r < 0 || r >= np.rows.n) return;
    ne_row_t *row = &np.rows.v[r];
    grid_set(t, row->title, np_row_two_lines(np.stack[np.depth].kind) ? row->sub : "", 0);
    t->load = 0;
    if (row->art[0] && np_is_icon(row->art)) {
        grid_art_res(&np.g, t, row->art);
        return;
    }
    if (row->art[0]) {
        char path[96];
        int c = np_cover_path(row, path, sizeof path);
        if (c == 1) {
            char url[112];
            snprintf(url, sizeof url, "file://%s", path);
            grid_art_url(&np.g, t, url);
            return;
        }
        if (c == 0) {
            t->load = 1;
            np.cover_wait = 2;
        }
    }
    grid_art_res(&np.g, t, "pod_ic_netease");
}

static grid_tile_t *np_tile(int r, int r0, int r1, int *fresh) {
    grid_tile_t *t = grid_tile(&np.g, r, r0 - 2, r1 + 2, fresh);
    if (t && *fresh) np_prep_tile(t, r);
    return t;
}

static void np_cover_tick(void) {
    for (int i = 0; i < np.g.n && np.g.tiles; ++i) {
        grid_tile_t *t = &np.g.tiles[i];
        if (!t->album || !t->load) continue;
        int r = t->album - 1;
        if (r < 0 || r >= np.rows.n) {
            t->load = 0;
            continue;
        }
        ne_row_t *row = &np.rows.v[r];
        if (!row->art[0] || np_is_icon(row->art)) {
            t->load = 0;
            continue;
        }
        char path[96];
        int c = np_cover_path(row, path, sizeof path);
        if (c == 1) {
            char url[112];
            snprintf(url, sizeof url, "file://%s", path);
            grid_art_url(&np.g, t, url);
            t->load = 0;
            np.dirty = 1;
        } else if (c < 0) {
            grid_art_res(&np.g, t, "pod_ic_netease");
            t->load = 0;
            np.dirty = 1;
        } else if (c == 0)
            np.cover_wait = 2;
    }
}

/* ---------------------------------------------------------------------------
 * Paint
 */
static void np_fill(void *canvas, int x, int y, int w, int h, unsigned c) {
    if (w <= 0 || h <= 0) return;
    canvas_set_fill_color(canvas, c);
    canvas_fill_rect(canvas, x, y, w, h);
}

static void np_wide_text(void *canvas, void *style, const char *s, int x, int y, int w, int h) {
    unsigned wide[160];
    unsigned n = 0;
    if (!canvas || !style || !s || !s[0] || w <= 0 || h <= 0) return;
    tk_utf8_to_utf16_ex(s, strlen(s), wide, sizeof wide / sizeof wide[0] - 1);
    while (n + 1 < sizeof wide / sizeof wide[0] && wide[n]) ++n;
    if (!n) return;
    int rect[4];
    rect[0] = x, rect[1] = y, rect[2] = w, rect[3] = h;
    canvas_draw_text_in_rect(canvas, wide, n, rect);
}

static int np_filter_count(int row) { return row == 0 ? NP_ART_AREA_N : row == 1 ? NP_ART_TYPE_N : NP_ART_INIT_N; }

static const char *np_filter_label(int row, int i) {
    if (row == 0) return TR(np_art_area_keys[i]);
    if (row == 1) return TR(np_art_type_keys[i]);
    return np_art_init_label(i);
}

static int np_filter_value_at(int row, int i) {
    return row == 0 ? np_art_areas[i] : row == 1 ? np_art_types[i] : np_art_initials[i];
}

static void np_filter_rect(int row, int i, int *x, int *y, int *w, int *h) {
    np_art_layout_ensure();
    int start = 0, chip_row;
    if (row == 0) {
        *x = np.art_area_x[i];
        *w = np.art_area_w[i];
        chip_row = np.art_area_row[i];
    } else if (row == 1) {
        start = np.art_area_rows;
        *x = np.art_type_x[i];
        *w = np.art_type_w[i];
        chip_row = np.art_type_row[i];
    } else {
        start = np.art_area_rows + np.art_type_rows;
        *x = np.art_init_x[i];
        *w = np.art_init_w[i];
        chip_row = np.art_init_row[i];
    }
    *y = NP_ART_BAR_Y + (start + chip_row) * NP_ART_BAR_PITCH;
    *h = NP_ART_CHIP_H;
}

/* 1 + row * 32 + i when (x, y) is within one of the artist filter chips (coordinates of the content view), else 0. */
static int np_filter_at(int x, int y) {
    for (int row = 0; row < 3; ++row) {
        int n = np_filter_count(row);
        for (int i = 0; i < n; ++i) {
            int cx, cy, cw, ch;
            np_filter_rect(row, i, &cx, &cy, &cw, &ch);
            if (x >= cx && x < cx + cw && y >= cy && y < cy + ch) return 1 + row * NP_ART_FILTER_STRIDE + i;
        }
    }
    return 0;
}

static int np_filter_value(int code, int *field, int *value) {
    if (code <= 0) return 0;
    int z = code - 1, row = z / NP_ART_FILTER_STRIDE, i = z % NP_ART_FILTER_STRIDE;
    if (row < 0 || row > 2 || i >= np_filter_count(row)) return 0;
    *field = row;
    *value = np_filter_value_at(row, i);
    return 1;
}

static void np_paint_filter_row(void *canvas, int row, int selected, int off) {
    int n = np_filter_count(row);
    void *on_style = np.st_chip_on ? np.st_chip_on : np.st_badge;
    void *off_style = np.st_chip_off ? np.st_chip_off : np.st_badge;
    for (int i = 0; i < n; ++i) {
        int x, y, w, h;
        np_filter_rect(row, i, &x, &y, &w, &h);
        if (np_filter_value_at(row, i) == selected) np_fill(canvas, x + 1, y - off + 1, w - 2, h - 2, NP_CHIP_ON);
    }
    if (on_style) widget_prepare_text_style(on_style, canvas);
    for (int i = 0; i < n; ++i) {
        int x, y, w, h;
        np_filter_rect(row, i, &x, &y, &w, &h);
        if (np_filter_value_at(row, i) == selected)
            np_wide_text(canvas, on_style, np_filter_label(row, i), x, y - off, w, h);
    }
    if (off_style) widget_prepare_text_style(off_style, canvas);
    for (int i = 0; i < n; ++i) {
        int x, y, w, h;
        np_filter_rect(row, i, &x, &y, &w, &h);
        if (np_filter_value_at(row, i) != selected)
            np_wide_text(canvas, off_style, np_filter_label(row, i), x, y - off, w, h);
    }
}

static void np_paint(void *canvas, int off) {
    int kind = np.depth >= 0 ? np.stack[np.depth].kind : NP_ROOT;
    int top = np_rows_top(kind), h = np_row_h(kind), n = np.rows.n, side = np_art_side(kind), ix = np_art_x(kind);
    int x = NP_TEXT_X;
    if (kind == NP_ARTISTS) {
        np_paint_filter_row(canvas, 0, np.stack[np.depth].area, off);
        np_paint_filter_row(canvas, 1, np.stack[np.depth].type, off);
        np_paint_filter_row(canvas, 2, np.stack[np.depth].initial, off);
    }
    if (kind == NP_ROOT) {
        widget_prepare_text_style(np.st_sub, canvas);
        if (!np.logged) {
            np_wide_text(canvas, np.st_sub, TR("Sign in to NetEase Cloud Music"), SG_TITLE_X, 52 - off, SG_TITLE_W, 20);
        } else if (np.account_loaded) {
            np_wide_text(canvas, np.st_sub, np.nick[0] ? np.nick : TR("Account"), SG_TITLE_X, 52 - off, 190, 20);
            widget_prepare_text_style(np.st_value, canvas);
            np_wide_text(canvas, np.st_value, TR(np.vip ? "VIP member" : "Standard"), 200, 52 - off, SG_TITLE_W - 190,
                         20);
        } else {
            np_wide_text(canvas, np.st_sub, TR("Loading…"), SG_TITLE_X, 52 - off, SG_TITLE_W, 20);
        }
    }
    int r0 = 0, r1 = -1;
    if (n > 0) {
        r0 = (off - top) / h;
        if (r0 < 0) r0 = 0;
        r1 = (off + GRID_VIEW_H - top) / h;
        if (r1 >= n) r1 = n - 1;
        if (r1 < r0) r1 = r0 - 1;
    }
    for (int r = r0; r <= r1; ++r) {
        int y = top + r * h - off, fresh = 0;
        ne_row_t *row = &np.rows.v[r];
        grid_tile_t *t = np_tile(r, r0, r1, &fresh);
        if (!t) continue;
        if (np.press == r + 1) np_fill(canvas, 0, y, NP_W, h - 1, LIST_PRESS);
        grid_blit(canvas, &np.g, t, ix, y + (h - side) / 2, GRID_VIEW_H);
        int track = np_is_track_row(row) && np_is_track_kind(kind);
        int menu = !track && np_is_track_kind(kind);
        (void)menu;
        if (!np_is_track_kind(kind) || !np_is_track_row(row)) {
            if (np.chev)
                grid_blit_from(canvas, np.chev, 0, 0, POD_CHEV_W, POD_CHEV_H, LIST_CHEV_X, y + (h - POD_CHEV_H) / 2,
                               GRID_VIEW_H);
        } else if (rowmenu_on(&np.rm)) {
            rowmenu_paint(canvas, &np.rm, RM_MORE_RIGHT, 0, y, h, GRID_VIEW_H);
        }
        np_fill(canvas, x, y + h - 1, (np_is_track_kind(kind) ? NP_TEXT_END : LIST_HAIR_END) - x, 1, LIST_HAIR);
        int right = np_is_track_kind(kind) && np_is_track_row(row)
                        ? (rowmenu_on(&np.rm) ? rowmenu_text_end(RM_MORE_RIGHT, 0) : NP_TEXT_END)
                        : (LIST_CHEV_X - 10);
        int badges = 0;
        if (np_is_track_kind(kind) && np_is_song_row(row)) {
            if (row->flags & NE_BADGE_VIP) badges += 30;
            if (row->flags & NE_BADGE_TRIAL) badges += 42;
        }
        int text_r = right - (badges ? badges + 4 : 0);
        if (track || (np_is_song_row(row) && np_is_track_kind(kind))) {
            widget_prepare_text_style(np.st_title, canvas);
            grid_text(canvas, t, 0, x, y + LIST_TITLE_Y, text_r - x, LIST_TITLE_H, 0);
            widget_prepare_text_style(np.st_sub, canvas);
            grid_text(canvas, t, 1, x, y + LIST_SUB_Y, text_r - x, LIST_SUB_H, 0);
        } else if (np_row_two_lines(kind)) {
            widget_prepare_text_style(np.st_title, canvas);
            grid_text(canvas, t, 0, x, y + LIST_TITLE_Y, text_r - x, LIST_TITLE_H, 0);
            widget_prepare_text_style(np.st_sub, canvas);
            grid_text(canvas, t, 1, x, y + LIST_SUB_Y, text_r - x, LIST_SUB_H, 0);
        } else {
            widget_prepare_text_style(np.st_title, canvas);
            grid_text(canvas, t, 0, x, y + (h - LIST_TITLE_H) / 2, text_r - x, LIST_TITLE_H, 0);
        }
        if (np_is_track_kind(kind) && np_is_song_row(row)) {
            int bx = right - badges;
            if (np.st_badge && (row->flags & NE_BADGE_VIP)) {
                widget_prepare_text_style(np.st_badge, canvas);
                np_wide_text(canvas, np.st_badge, "VIP", bx, y + (h - 16) / 2, 30, 16);
                bx += 30;
            }
            if (np.st_badge && (row->flags & NE_BADGE_TRIAL)) {
                widget_prepare_text_style(np.st_badge, canvas);
                np_wide_text(canvas, np.st_badge, "TRIAL", bx, y + (h - 16) / 2, 42, 16);
            }
        }
    }
    if (kind == NP_CACHED && n > 0) {
        char count[48], size[32], line[96];
        unsigned long long total = ne_cache_total();
        m1_fmt(count, sizeof count, TR(n == 1 ? "%d song" : "%d songs"), n);
        m1_fmt(size, sizeof size, TR("%d MB"), (int)((total + 1048575ull) >> 20));
        snprintf(line, sizeof line, "%s · %s", count, size);
        widget_prepare_text_style(np.st_sub, canvas);
        np_wide_text(canvas, np.st_sub, line, x, top + n * h + 4 - off, 260, 20);
    }
    if (np.rows.truncated && n > 0) {
        widget_prepare_text_style(np.st_sub, canvas);
        np_wide_text(canvas, np.st_sub,
                     TR(np_is_chart_list_kind(kind) ? "Showing first 1000 charts" : "Showing first 1000 tracks"), x,
                     top + n * h + 4 - off, 260, 20);
    }
    if (np_paged_kind(kind) && (np.page_loading_more || np.page_error)) {
        widget_prepare_text_style(np.st_sub, canvas);
        np_wide_text(canvas, np.st_sub, TR(np.page_loading_more ? "Loading…" : np_err_key(np.page_error)), x,
                     top + n * h + 4 + (np.rows.truncated ? 24 : 0) - off, 260, 20);
    }
}

static int np_on_paint(void *ctx, void *e) {
    (void)ctx;
    void *canvas = e ? *(void **)((char *)e + EVENT_PAINT_CANVAS) : (void *)0;
    int off = np_off();
    if (!canvas || !np.view || !np.g.tiles) return RET_OK;
    I(canvas, CANVAS_OY) += off;
    np_paint(canvas, off);
    I(canvas, CANVAS_OY) -= off;
    return RET_OK;
}

/* ---------------------------------------------------------------------------
 * Touch and actions
 */
static int np_row_at(void *e) {
    int pt[2];
    if (!e || !np.view) return -1;
    grid_ev_local(np.view, e, pt);
    int kind = np.depth >= 0 ? np.stack[np.depth].kind : NP_ROOT;
    int top = np_rows_top(kind), h = np_row_h(kind);
    int y = pt[1] - top; /* (widget_to_local includes the scroll offset) */
    if (y < 0) return -1;
    int r = y / h;
    return r >= 0 && r < np.rows.n ? r : -1;
}

static int np_tap_retry(void) {
    int kind = np.depth >= 0 ? np.stack[np.depth].kind : NP_ROOT;
    if (np_paged_kind(kind) && np.page_error) {
        np_retry_more();
        return 1;
    }
    if (np.error_key) {
        np.force_refresh = 1;
        np_load(1);
        return 1;
    }
    return 0;
}

static int np_in_footer(void *e) {
    if (!e || !np.view || np.depth < 0 || np.depth >= NP_FRAMES) return 0;
    int kind = np.stack[np.depth].kind;
    if (!np_paged_kind(kind) || !np.page_error) return 0;
    int pt[2];
    grid_ev_local(np.view, e, pt);
    int y = np_footer_y(kind);
    return pt[1] >= y && pt[1] < y + NP_FOOTER_H;
}

static void np_filter_pick(int field, int value) {
    if (np.depth < 0 || np.depth >= NP_FRAMES) return;
    np_frame_t *f = &np.stack[np.depth];
    if (f->kind != NP_ARTISTS) return;
    if (field == 0) {
        if (f->area == value) return;
        f->area = value;
    } else if (field == 1) {
        if (f->type == value) return;
        f->type = value;
    } else if (field == 2) {
        if (f->initial == value) return;
        f->initial = value;
    } else
        return;
    np_load(1);
}

static int np_on_down(void *ctx, void *e) {
    (void)ctx;
    np.down = 0;
    np.retry_down = 0;
    np.filter_down = 0;
    if (!e || !np.view) return RET_OK;
    if (np_in_footer(e)) {
        np.retry_down = 1;
        m1_tap_at(&np.tap, e);
        return RET_OK;
    }
    if (np.depth >= 0 && np.depth < NP_FRAMES && np.stack[np.depth].kind == NP_ARTISTS) {
        int pt[2];
        grid_ev_local(np.view, e, pt);
        int code = np_filter_at(pt[0], pt[1]);
        if (code) {
            np.filter_down = code;
            m1_tap_at(&np.tap, e);
            return RET_OK;
        }
    }
    int r = np_row_at(e);
    if (r >= 0) {
        np.down = r + 1;
        m1_tap_at(&np.tap, e);
        grid_set_press(&np.press, r + 1, np.sv);
    }
    return RET_OK;
}

static int np_on_up(void *ctx, void *e) {
    (void)ctx;
    int r = np.down - 1, retry = np.retry_down, fdown = np.filter_down;
    grid_press_end(&np.down, &np.press, np.sv);
    np.retry_down = 0;
    np.filter_down = 0;
    if (!e || !np.view) return RET_OK;
    if (retry) {
        if (np_in_footer(e) && m1_tap_near(&np.tap, e)) np_retry_more();
        return RET_OK;
    }
    if (fdown) {
        if (m1_tap_near(&np.tap, e)) {
            int pt[2], field = 0, value = 0;
            grid_ev_local(np.view, e, pt);
            int code = np_filter_at(pt[0], pt[1]);
            if (code == fdown && np_filter_value(code, &field, &value)) np_filter_pick(field, value);
        }
        return RET_OK;
    }
    if (r < 0) return RET_OK;
    if (m1_tap_near(&np.tap, e) && np_row_at(e) == r) {
        int kind = np.stack[np.depth].kind;
        if (np_is_track_kind(kind) && np_is_track_row(&np.rows.v[r])) {
            int pt[2];
            grid_ev_local(np.view, e, pt);
            if (rowmenu_on(&np.rm) && pt[0] >= rowmenu_zone_x(RM_MORE_RIGHT)) {
                np_open_rowmenu(r);
                return RET_OK;
            }
        }
        np_activate_row(r);
    }
    return RET_OK;
}

static int np_on_abort(void *ctx, void *e) {
    (void)ctx;
    (void)e;
    np.retry_down = 0;
    np.filter_down = 0;
    grid_press_end(&np.down, &np.press, np.sv);
    return RET_OK;
}

static int neg_on_play(void *ctx, void *e) {
    (void)ctx;
    (void)e;
    np_play_pill(0);
    return RET_OK;
}

static int np_on_shuffle(void *ctx, void *e) {
    (void)ctx;
    (void)e;
    np_play_pill(1);
    return RET_OK;
}

static int np_on_scan(void *ctx, void *e) {
    (void)ctx;
    (void)e;
    nelogin_open();
    return RET_OK;
}

static int np_on_import(void *ctx, void *e) {
    (void)ctx;
    (void)e;
    nelogin_open();
    return RET_OK;
}

static int np_on_more(void *ctx, void *e) {
    (void)ctx;
    (void)e;
    np_open_popup();
    return RET_OK;
}

static int np_on_search(void *ctx, void *e) {
    (void)ctx;
    (void)e;
    np_open_search();
    return RET_OK;
}

static int np_on_retry_click(void *ctx, void *e) {
    (void)ctx;
    (void)e;
    np_tap_retry();
    return RET_OK;
}

static int np_on_scroll(void *ctx, void *e) {
    (void)ctx;
    (void)e;
    if (np.win) np_title_update();
    return RET_OK;
}

static int np_on_back(void *ctx, void *e) {
    (void)ctx;
    (void)e;
    if (rowmenu_on(&np.rm) && np.rm.open) {
        rowmenu_close(&np.rm);
        return RET_OK;
    }
    if (rowmenu_on(&np.popup) && np.popup.open) {
        rowmenu_close(&np.popup);
        return RET_OK;
    }
    if (np.depth <= 0) {
        navigator_back();
        return RET_OK;
    }
    --np.depth;
    int off = np.stack[np.depth].scroll;
    np_load(0);
    if (off > 0 && np.sv) {
        widget_set_prop_int(np.sv, "yoffset", off);
        np_title_update();
        np.dirty = 1;
        np_redraw();
    }
    return RET_OK;
}

static void np_session_reset(int clear) {
    if (clear) ne_list_clear();
    np.account_loaded = 0;
    np.nick[0] = np.uid[0] = 0;
    np.vip = 0;
    np.depth = 0;
    memset(&np.stack[0], 0, sizeof np.stack[0]);
    np.stack[0].kind = NP_ROOT;
    np.stack[0].title_key = 1;
    np.stack[0].area = np.stack[0].type = np.stack[0].initial = -1;
    np_copy(np.stack[0].title, sizeof np.stack[0].title, "NetEase Cloud Music");
    np_load(0);
}

static unsigned np_want_ms(void) { return m1_screen_lit() ? NE_PAGE_MS : POD_DARK_MS; }

static void np_retime(unsigned want) {
    if (np.timer && np.timer_ms != want && timer_modify(np.timer, want) == RET_OK) np.timer_ms = want;
}

static int np_arm(void) {
    if (!np.win) return 0;
    if (!np.timer) {
        np.timer_ms = np_want_ms();
        np.timer = timer_add(neg_tick, (void *)0, np.timer_ms);
    }
    return np.timer != 0;
}

static int np_on_fg(void *ctx, void *e) {
    (void)ctx;
    (void)e;
    if (!np.win) return RET_OK;
    np_arm();
    int logged = ne_api_logged_in() ? 1 : 0;
    unsigned ag = ne_auth_gen();
    if (logged != np.logged || ag != np.auth_gen) {
        int was = np.logged;
        np.logged = logged;
        np.auth_gen = ag;
        np_session_reset(was && !logged);
    } else if (np.depth == 0) {
        if (np.logged && !np.account_loaded)
            np.account_loaded = 0, np_load(0);
        else
            np_load(0);
    } else {
        if (np.depth >= 0 && np.depth < NP_FRAMES && np.stack[np.depth].kind == NP_ARTISTS) np_art_layout_chips();
        np.dirty = 1;
        np_update_layout();
        np_update_status();
        np_title_update();
        np_redraw();
    }
    return RET_OK;
}

static int neg_on_bg(void *ctx, void *e) {
    (void)ctx;
    (void)e;
    if (!np.win) return RET_OK;
    m1_timer_stop(&np.timer);
    np.timer_ms = 0;
    np.dark = 0;
    np_cache_flush();
    ne_cache_flush((unsigned)time_now_ms(), 1);
    ne_cover_cancel_queued();
    rowmenu_close(&np.rm);
    rowmenu_close(&np.popup);
    grid_press_end(&np.down, &np.press, np.sv);
    np.retry_down = np.filter_down = 0;
    return RET_OK;
}

static int neg_on_destroy(void *ctx, void *e) {
    (void)e;
    if (ctx != np.win || !ctx) return RET_OK;
    np_cache_flush();
    if (np.waiting_kind && np.req_gen) ne_api_drop(np.waiting_kind, np.req_gen);
    ne_api_drop(NE_KIND_ROWS, 0);
    m1_timer_stop(&np.timer);
    ne_cover_cancel_queued();
    rowmenu_free(&np.rm);
    rowmenu_free(&np.popup);
    if (np.rows.v) ne_rows_free(&np.rows);
    grid_free(&np.g);
    if (np.chev) bitmap_destroy(np.chev);
    np_seq++;
    memset(&np, 0, sizeof np);
    return RET_OK;
}

static void np_handle_account(ne_result_t *r) {
    np.waiting_kind = 0;
    np.account_pending = 0;
    np.req_gen = 0;
    if (r->code != NE_OK) {
        np.error_key = np_err_key(r->code);
        np_update_layout();
        np_update_status();
        np.dirty = 1;
        return;
    }
    np_copy(np.uid, sizeof np.uid, r->uid);
    np_copy(np.nick, sizeof np.nick, r->nick);
    np.vip = r->vip ? 1 : 0;
    np.account_loaded = 1;
    np.error_key = 0;
    ne_list_owner_set(np.uid);
    np_update_layout();
    np_update_status();
    np.dirty = 1;
}

static int np_main_chart_rank(const char *id) {
    if (!id) return -1;
    if (!strcmp(id, "19723756")) return 0;
    if (!strcmp(id, "3779629")) return 1;
    if (!strcmp(id, "2884035")) return 2;
    if (!strcmp(id, "3778678")) return 3;
    return -1;
}

static void np_filter_rows(ne_rows_t *rows, int kind) {
    if (!rows || !rows->v || !rows->n) return;
    if (kind == NP_CHART_MAIN) {
        int out = 0;
        for (int rank = 0; rank < 4; ++rank) {
            int found = -1;
            for (int i = out; i < rows->n; ++i)
                if (np_main_chart_rank(rows->v[i].id) == rank) {
                    found = i;
                    break;
                }
            if (found < 0) continue;
            if (found != out) {
                ne_row_t tmp = rows->v[out];
                rows->v[out] = rows->v[found];
                rows->v[found] = tmp;
            }
            ++out;
        }
        rows->n = out;
        rows->truncated = 0;
        return;
    }
    if (kind == NP_CHART_OTHER) {
        int out = 0;
        for (int i = 0; i < rows->n; ++i)
            if (np_main_chart_rank(rows->v[i].id) < 0) {
                if (out != i) rows->v[out] = rows->v[i];
                ++out;
            }
        rows->n = out;
        return;
    }
    unsigned char want = kind == NP_MY_CREATED ? NE_ROW_OWNED : kind == NP_MY_SUBSCRIBED ? NE_ROW_SUBSCRIBED : 0;
    if (!want) return;
    int out = 0;
    for (int i = 0; i < rows->n; ++i)
        if (rows->v[i].flags & want) {
            if (out != i) rows->v[out] = rows->v[i];
            ++out;
        }
    rows->n = out;
}

static int np_append_rows(ne_rows_t *add, int kind) {
    if (!add || !add->v || add->n <= 0) return 0;
    np_filter_rows(add, kind);
    int oldn = np.rows.n, room = NE_ROWS_MAX - oldn;
    if (room <= 0 || add->n <= 0) return 0;
    int maxnew = add->n < room ? add->n : room;
    ne_row_t *nv = (ne_row_t *)calloc((unsigned)(oldn + maxnew), sizeof *nv);
    if (!nv) return -1;
    if (oldn && np.rows.v) memcpy(nv, np.rows.v, (unsigned)oldn * sizeof *nv);
    int kept = 0, leftover = 0;
    for (int i = 0; i < add->n; ++i) {
        int dup = 0;
        for (int j = 0; j < oldn + kept; ++j)
            if (!strcmp(nv[j].id, add->v[i].id)) {
                dup = 1;
                break;
            }
        if (dup) continue;
        if (kept >= room) {
            leftover = 1;
            break;
        }
        nv[oldn + kept++] = add->v[i];
    }
    if (!kept) {
        free(nv);
        return 0;
    }
    if (np.rows.v) free(np.rows.v);
    np.rows.v = nv;
    np.rows.n = oldn + kept;
    if (np.rows.n >= NE_ROWS_MAX && (np.page_more || add->truncated || leftover)) {
        np.rows.truncated = 1;
        np.page_more = 0;
    }
    return 0;
}

static int np_request_more(void) {
    if (np.depth < 0 || np.depth >= NP_FRAMES) return 0;
    int kind = np.stack[np.depth].kind;
    if (!np_paged_kind(kind) || !np.page_more || np.loading || np.waiting_kind || np.page_loading_more ||
        np.page_error || np.cache_stale || np.refreshing || np.rows.n >= NE_ROWS_MAX)
        return 0;
    int scope = np_scope_for(kind);
    if (!scope) return 0;
    np.waiting_kind = NE_KIND_ROWS;
    np.req_gen = np.gen;
    np.page_loading_more = 1;
    int r;
    if (kind == NP_ARTISTS) {
        np_frame_t *f = &np.stack[np.depth];
        r = ne_api_artists(f->area, f->type, f->initial, np.page_offset, np.gen);
    } else
        r = ne_api_rows(scope, np_frame_id(kind), np.page_offset, np.gen);
    if (r != NE_OK) {
        np.page_loading_more = 0;
        np.waiting_kind = 0;
        np.req_gen = 0;
        if (np.cache_hit && (r == NE_NOWIFI || r == NE_NOCLOCK || r == NE_NOCERT))
            np.page_retry_at = (unsigned)time_now_ms() + NE_PAGE_RETRY_MS;
        else
            np.page_error = r;
    }
    return 1;
}

static void np_retry_more(void) {
    np.page_error = 0;
    np.page_retry_at = 0;
    np_request_more();
    np_update_layout();
    np_update_status();
    np.dirty = 1;
}

static void np_handle_rows(ne_result_t *r) {
    int kind = np.stack[np.depth].kind;
    int more = r->rows.more && r->rows.raw_n > 0;
    int next = r->next_offset;
    if (np.page_loading_more) {
        np.waiting_kind = 0;
        np.req_gen = 0;
        np.page_loading_more = 0;
        if (r->code != NE_OK) {
            np.page_error = r->code;
        } else {
            np.page_error = 0;
            int old_off = np.page_offset, old_more = np.page_more;
            np.page_offset = next;
            np.page_more = more;
            if (np_append_rows(&r->rows, kind) < 0) {
                np.page_offset = old_off;
                np.page_more = old_more;
                np.page_error = NE_ERR;
            } else {
                np.cache_hit = 0;
                np_cache_defer();
            }
        }
        np_update_layout();
        np_update_status();
        np_title_update();
        np.dirty = 1;
        return;
    }
    if (np.refreshing) {
        np.refreshing = 0;
        np.waiting_kind = 0;
        np.req_gen = 0;
        np.loading = 0;
        if (r->code != NE_OK) {
            np.error_key = 0;
            np.page_loading_more = 0;
            np.cache_stale = 1;
            np_update_layout();
            np_update_status();
            np_title_update();
            np.dirty = 1;
            return;
        }
        int rtrunc = r->rows.truncated;
        np_filter_rows(&r->rows, kind);
        if (r->rows.n >= NE_ROWS_MAX && (more || rtrunc)) {
            r->rows.truncated = 1;
            more = 0;
        }
        if (np_cache_same(&r->rows, more)) {
            ne_rows_free(&r->rows);
            np.cache_hit = 0;
            np.cache_stale = 0;
            np.error_key = 0;
            np.page_error = 0;
            np_update_layout();
            np_update_status();
            np_title_update();
            np.dirty = 1;
            return;
        }
        np_clear_rows();
        np.rows = r->rows;
        r->rows.v = (ne_row_t *)0;
        r->rows.n = 0;
        r->rows.truncated = 0;
        np.page_offset = next;
        np.page_more = more;
        np.page_error = 0;
        np.error_key = 0;
        np.cache_first_n = np.rows.n;
        np.cache_first_more = more;
        np.cache_hit = 0;
        np.cache_stale = 0;
        np_cache_save();
        np_update_layout();
        np_update_status();
        np_title_update();
        np.dirty = 1;
        return;
    }
    np.waiting_kind = 0;
    np.loading = 0;
    np.req_gen = 0;
    np.refreshing = 0;
    if (r->code != NE_OK) {
        np_clear_rows();
        np.page_offset = 0;
        np.page_more = 0;
        np.page_error = 0;
        np.cache_first_n = 0;
        np.cache_first_more = 0;
        np.cache_stale = 0;
        np.error_key = np_err_key(r->code);
        np_update_layout();
        np_update_status();
        np.dirty = 1;
        return;
    }
    int rtrunc = r->rows.truncated;
    np_clear_rows();
    np.rows = r->rows;
    r->rows.v = (ne_row_t *)0;
    r->rows.n = 0;
    r->rows.truncated = 0;
    np.page_offset = next;
    np.page_more = more;
    np.page_error = 0;
    np_filter_rows(&np.rows, kind);
    if (np.rows.n >= NE_ROWS_MAX && (np.page_more || rtrunc)) {
        np.rows.truncated = 1;
        np.page_more = 0;
    }
    np.error_key = 0;
    np.cache_first_n = np.rows.n;
    np.cache_first_more = np.page_more;
    np.cache_hit = 0;
    np.cache_stale = 0;
    np_cache_save();
    np_update_layout();
    np_update_status();
    np_title_update();
    np.dirty = 1;
}

static int neg_tick(const void *timer) {
    (void)timer;
    if (!np.win) return RET_OK;
    if (!m1_screen_lit()) {
        if (!np.dark) {
            np.dark = 1;
            np_cache_flush();
            ne_cache_flush((unsigned)time_now_ms(), 1);
            ne_cover_cancel_queued();
        }
        np_retime(POD_DARK_MS);
        return RET_REPEAT;
    }
    if (np.dark) {
        np.dark = 0;
        np.dirty = 1;
    }
    np_retime(NE_PAGE_MS);
    unsigned now = (unsigned)time_now_ms();
    if (!ne_play_timer_active()) ne_play_step(now);
    while (np.waiting_kind) {
        ne_result_t r;
        if (!ne_api_take_match(np.waiting_kind, np.req_gen, &r)) break;
        if (np.waiting_kind == NE_KIND_ACCOUNT)
            np_handle_account(&r);
        else if (np.waiting_kind == NE_KIND_ROWS)
            np_handle_rows(&r);
        ne_result_free(&r);
    }
    int logged = ne_api_logged_in() ? 1 : 0;
    unsigned ag = ne_auth_gen();
    if (logged != np.logged || ag != np.auth_gen) {
        int was = np.logged;
        np.logged = logged;
        np.auth_gen = ag;
        np_session_reset(was && !logged);
    }
    if (np.like_wait > 0) {
        np_sync_likes();
        --np.like_wait;
        if (!np.like_wait) np.nlike_idx = 0;
    }
    if (np.cover_wait > 0) {
        np_cover_tick();
        if (--np.cover_wait == 0) np.cover_wait = 0;
    }
    if (np.cache_dirty && (int)(now - np.cache_dirty_ms) >= (int)NE_LIST_SAVE_MS) np_cache_flush();
    if (np.depth >= 0 && np_paged_kind(np.stack[np.depth].kind) && np.page_more && !np.loading && !np.waiting_kind &&
        !np.page_loading_more && !np.page_error && (int)(now - np.page_retry_at) >= 0 && !np.cache_stale &&
        !np.refreshing && np.rows.n < NE_ROWS_MAX && np_off() + GRID_VIEW_H + NP_PAGE_NEAR >= np_content_h()) {
        if (np_request_more()) np.dirty = 1;
    }
    if (np.dirty) {
        np_update_layout();
        np_update_status();
        np_redraw();
    }
    return RET_REPEAT;
}

int nemusic_active(void) { return np.win != 0; }

int nemusic_open(void) {
    if (np.win) {
        m1_restack_window("m1plus_nemusic");
        return 0;
    }
    memset(&np, 0, sizeof np);
    np.logged = ne_api_logged_in() ? 1 : 0;
    np.auth_gen = ne_auth_gen();
    if (np.logged) ne_list_owner_get(np.uid, sizeof np.uid);
    np.win = window_open("m1plus_nemusic");
    if (!np.win) {
        memset(&np, 0, sizeof np);
        return -1;
    }
    widget_on(np.win, EVT_DESTROY, neg_on_destroy, np.win);
    widget_on(np.win, EVT_WINDOW_TO_FG, np_on_fg, (void *)0);
    widget_on(np.win, EVT_WINDOW_TO_BG, neg_on_bg, (void *)0);
    m1_bind(np.win, "btn_return", np_on_back, (void *)0);
    m1_bind(np.win, "btn_backtoplayer", m1_on_player, (void *)0);
    np.list_w = widget_lookup(np.win, "nemusic_listview", 1);
    np.sv = widget_lookup(np.win, "nemusic_scrollview", 1);
    np.view = widget_lookup(np.win, "nemusic_view", 1);
    np.status = widget_lookup(np.win, "label_status", 1);
    np.spin = widget_lookup(np.win, "ne_spin", 1);
    np.title = widget_lookup(np.win, "label_title", 1);
    np.big = widget_lookup(np.win, "nemusic_title", 1);
    np.fade = widget_lookup(np.win, "img_nb_fade", 1);
    np.st_title = widget_lookup(np.win, "label_row_title", 1);
    np.st_sub = widget_lookup(np.win, "label_row_sub", 1);
    np.st_badge = widget_lookup(np.win, "label_badge", 1);
    np.st_chip_on = widget_lookup(np.win, "label_chip_on", 1);
    np.st_chip_off = widget_lookup(np.win, "label_chip_off", 1);
    np.st_value = widget_lookup(np.win, "label_quality_value", 1);
    np_art_layout_chips();
    np.btn_play = m1_bind(np.win, "ne_play", neg_on_play, (void *)0);
    np.btn_shuffle = m1_bind(np.win, "ne_shuffle", np_on_shuffle, (void *)0);
    np.btn_more = m1_bind(np.win, "btn_more", np_on_more, (void *)0);
    np.btn_search = m1_bind(np.win, "btn_search", np_on_search, (void *)0);
    np.btn_scan = m1_bind(np.win, "ne_scan", np_on_scan, (void *)0);
    np.btn_import = m1_bind(np.win, "ne_import", np_on_import, (void *)0);
    if (!np.list_w || !np.sv || !np.view || !np.status || !np.title || !np.big || !np.st_title || !np.st_sub ||
        !np.btn_play || !np.btn_shuffle) {
        navigator_back();
        return -1;
    }
    if (np.btn_search) np_show(np.btn_search, 1);
    if (np.btn_more) {
        grid_icons(np.btn_more, "pod_nav_moremid", "pod_nav_moremid_down");
        grid_title_end(np.title, NAV_CF_X);
    }
    if (np.status) widget_on(np.status, EVT_CLICK, np_on_retry_click, (void *)0);
    m1_centre_pill(np.btn_play, SG_PILL_W);
    m1_centre_pill(np.btn_shuffle, SG_PILL_W);
    rowmenu_bind_album(&np.rm, np.win);
    if (np.rm.win && np.rm.card && np.rm.item[0] && np.rm.item[1]) np.rm.on = 1;
    rowmenu_bind_popup(&np.popup, np.win);
    if (!grid_init(&np.g, np.win, NP_TILES, NP_ICON, 0)) {
        navigator_back();
        return -1;
    }
    grid_shape(&np.g, NP_ICON, 0, 1);
    grid_placeholder(&np.g);
    np.chev = m1_make_chevron();
    widget_on(np.view, EVT_POINTER_DOWN, np_on_down, (void *)0);
    widget_on(np.view, EVT_POINTER_UP, np_on_up, (void *)0);
    widget_on(np.view, EVT_POINTER_ABORT, np_on_abort, (void *)0);
    widget_on(np.view, EVT_AFTER_PAINT, np_on_paint, (void *)0);
    np.noscroll = grid_scroll_bind(np.sv, np_on_scroll, np.title, &np.title_on);
    np.depth = 0;
    np.stack[0].kind = NP_ROOT;
    np.stack[0].title_key = 1;
    np.stack[0].area = np.stack[0].type = np.stack[0].initial = -1;
    np_copy(np.stack[0].title, sizeof np.stack[0].title, "NetEase Cloud Music");
    if (!np_arm()) {
        navigator_back();
        return -1;
    }
    np_load(0);
    return 0;
}
