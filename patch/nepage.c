/* NetEase Cloud Music browse pages (patch/nepage.c, docs/modules/netease.md "Browsing"): the main window m1plus_nemusic, its eight-frame levels, the root
 * account / recommendations / podcasts / My Music entries, API lists through patch/neapi.c and the row sheet's Play Now / Like actions. The stock list holds one
 * view the payload paints in EVT_AFTER_PAINT; every API result is taken by the 250 ms page timer on the UI thread and ignored once the page or level is gone. */
#include "offsets.inc"
#include "stock.h"
#include "common.h"
#include "home.h"
#include "i18n.h"
#include "grid.h"
#include "favset.h"
#include "libsrc.h"
#include "keyboard.h"
#include "rowmenu.h"
#include "upnext.h"
#include "covercache.h"
#include "viewsort.h"
#include "azlist.h"
#include "selmode.h"
#include "fnv.h"
#include "necover.h"
#include "neaudio.h"
#include "nedl.h"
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
#define NP_PAGE_NEAR 240
#define NP_FOOTER_H 24
#define NP_GRID_TILES 12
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
#define NP_SEARCH_CHIP_BG 0xff1e1c1cu /* #1C1C1E: the search field and unselected chip pills */
#define NP_SEARCH_CHIP_ON 0xffeae5e5u /* #E5E5EA: the selected chip pill, as m1plus Search */
#define NP_SEARCH_SEP_BG 0xff2e2c2cu /* #2C2C2E: the line under the search chips */
/* The fixed NetEase search chip strip starts at the top of the content view (window y 50): pills y 0..26, line y 32, rows y 34 (window 84). */
#define NP_SEARCH_CHIPS_Y 0
#define NP_SEARCH_CHIPS_H 30
#define NP_SEARCH_CHIP_Y 0
#define NP_SEARCH_CHIP_H 26
#define NP_SEARCH_CHIP_R 13
#define NP_SEARCH_CHIP_X 12
#define NP_SEARCH_CHIP_PAD 12
#define NP_SEARCH_CHIP_GAP 6
#define NP_SEARCH_SEP_Y 32
#define NP_SEARCH_LIST_Y 34
enum { NP_SCAT_ARTISTS, NP_SCAT_ALBUMS, NP_SCAT_SONGS, NP_SCAT_PLAYLISTS };
#define NP_SEARCH_CAT_N 4

enum { NP_LIST_PLAYLIST, NP_LIST_ALBUM, NP_LIST_SONG, NP_LIST_N };
enum { NP_VIEW_GRID, NP_VIEW_LIST };
/* The NetEase card's action slots (tools/pod_ui.py build_nemusic_page): Select and Add/Remove My Albums. */
#define NP_VS_SELECT VS_SEARCH
#define NP_VS_ALBUM VS_SELECT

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
    NP_DOWNLOADS,
    NP_ARTISTS,
    NP_ART_L1,
    NP_ARTIST_SONGS,
    NP_ARTIST_ALBUMS,
    NP_SEARCH_RESULTS,
    NP_CACHED_ALBUMS,
    NP_CACHED_TRACKS
};

typedef struct {
    int kind, title_key;
    char id[NE_ID], title[NE_TITLE], query[KB_MAX + 1];
    int scroll;
    int area, type, initial;
    int search_cat;
    int from_my_albums;
    int favorites;
    int owned; /* a playlist the signed-in user owns: its tracks can be removed */
    int pick; /* NP_MY_CREATED used as the Add to Playlist target picker */
    char cache_artist[NE_SUB], cache_album[NE_SUB];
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
static const char *const np_search_cat_keys[NP_SEARCH_CAT_N] = {"Artists", "Albums", "Songs", "Playlists"};
static const char *const np_search_cat_slugs[NP_SEARCH_CAT_N] = {"artists", "albums", "songs", "playlists"};

static unsigned np_seq __attribute__((section(".scratch")));

static struct {
    void *win, *list_w, *sv, *view, *status, *spin, *title, *big, *fade, *st_title, *st_sub, *st_badge, *st_chip_on,
        *st_chip_off, *st_value, *st_search, *st_search_hint, *st_schip, *st_schip_on, *st_gtitle, *st_gsub;
    void *btn_play, *btn_shuffle, *btn_more, *btn_scan, *btn_import, *np_btn, *ne_select;
    void *btn_return, *btn_selall, *ne_bar, *ne_dl, *ne_next, *ne_after, *ne_pladd, *ne_pldel;
    void *sfield, *sfield_text, *sfield_hint, *sfield_clear;
    rowmenu_t rm, popup;
    m1_sel_t sel;
    int select;
    char (*pick_ids)[NE_ID]; /* Add to Playlist: selected song ids while the target picker is open */
    int pick_n;
    int edit_active, edit_add, edit_failed, edit_favorites, edit_batch;
    char edit_pid[NE_ID], edit_src_id[NE_ID];
    char (*edit_ids)[NE_ID];
    int edit_n, edit_pos, edit_src_kind, edit_src_cat, edit_src_qlen;
    unsigned edit_gen, edit_at, edit_src_qhash;
    vs_t vs;
    az_t az;
    int az_ok;
    int lview[NP_LIST_N], lsort[NP_LIST_N], lrev[NP_LIST_N];
    unsigned *order;
    int order_n;
    const char **ord_key, **ord_tkey;
    int ord_field, ord_group, ord_sort, ord_rev;
    grid_t g, gg;
    int gt_lo, gt_hi;
    void *chev;
    ne_rows_t rows;
    np_frame_t stack[NP_FRAMES];
    int depth;
    unsigned gen, req_gen, timer, timer_ms, auth_gen;
    int waiting_kind, loading, account_pending, account_loaded, logged, vip;
    const char *error_key;
    char uid[NE_ID], nick[96];
    char fav_id[NE_ID];
    int fav_resolve, fav_prune;
    int press, down, retry_down;
    m1_tap_t tap;
    int title_on, noscroll, dirty;
    char search[KB_MAX + 1];
    int search_cat;
    int like_wait, like_idx[8], nlike_idx;
    int qpending;
    int album_sub_pending;
    unsigned album_sub_gen, album_sub_at;
    int album_unsub_pending;
    unsigned album_unsub_gen, album_unsub_at;
    unsigned account_gen, account_deadline, wait_deadline;
    int cover_wait;
    int page_offset, page_more, page_loading_more, page_error;
    unsigned page_retry_at, refresh_retry_at, dl_ver, dl_struct_ver;
    int dl_shown;
    int refreshing, cache_stale, cache_first_n, cache_first_more, cache_ok, cache_hit, cache_pick, force_refresh,
        cache_dirty, dark;
    unsigned cache_dirty_ms;
    char cache_key[NE_LIST_KEY_MAX];
    int filter_down, search_down;
    int cache_sort, cache_count;
    int art_area_x[NP_ART_AREA_N], art_area_w[NP_ART_AREA_N];
    int art_type_x[NP_ART_TYPE_N], art_type_w[NP_ART_TYPE_N];
    int art_init_x[NP_ART_INIT_N], art_init_w[NP_ART_INIT_N];
    unsigned char art_area_row[NP_ART_AREA_N];
    unsigned char art_type_row[NP_ART_TYPE_N];
    unsigned char art_init_row[NP_ART_INIT_N];
    int art_area_rows, art_type_rows, art_init_rows, art_layout_ready;
    int search_cat_x[NP_SEARCH_CAT_N], search_cat_w[NP_SEARCH_CAT_N];
    int search_chip_end, search_chip_sx, search_chip_down, search_chip_dx, search_chip_sx0, search_chip_drag;
    int search_layout_ready;
    int pill_y;
    unsigned likes_ver;
} np __attribute__((section(".scratch")));

static void np_filter_rows(ne_rows_t *rows, int kind);
static void np_load(int keep);
static int np_favorites_prune(void);
static int neg_tick(const void *timer);
static void np_redraw(void);
static void np_retry_more(void);
static void np_search_done(const char *text);
static void np_open_search(void);
static void np_search_chip_reveal(int cat);
static int np_on_back(void *ctx, void *e);
static void np_cache_sort_pick(int value);
static void np_order_free(void);
static void np_card_close(void);
static void np_show_sort_controls(void);
static void np_update_layout(void);
static void np_update_status(void);
static void np_title_update(void);
static void np_order_sync(int reset_scroll);
static void np_select_enter(int on);
static void np_select_toggle(int row);
static int np_sel_can(void *ctx, int i);
static int np_sel_kind(int kind);
static int np_select_available(int kind);
static int np_can_remove_playlist(void);
static void np_sel_sync_actions(void);
static void np_sel_queue(int after);
static void np_pick_free(void);
static void np_pick_playlists(void);
static void np_pick_target(const ne_row_t *row);
static void np_edit_free(void);
static void np_edit_start(const char *pid, char (*ids)[NE_ID], int n, int add, int favorites);
static void np_edit_finish(void);
static void np_edit_tick(void);
static void np_invalidate_playlist_cache(const char *id);
static void np_queue_toast(int r, int after);
static int np_row_liked(const ne_row_t *row);
static int np_is_addable_album_page(void);
static int np_is_my_album_page(void);
static void np_download_all_rows(void);
static void np_add_album(void);
static void np_remove_album(void);
static int np_toggle_like(int r);
static void np_dl_toast_add(int added, const ne_row_t *row);
static void np_dl_refresh(void);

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

/* One horizontally scrolling row of content-width search chips, as m1plus Search lays them out. */
static void np_search_layout_chips(void) {
    void *style = np.st_schip ? np.st_schip : (np.st_chip_on ? np.st_chip_on : np.st_badge);
    int x = NP_SEARCH_CHIP_X;
    for (int i = 0; i < NP_SEARCH_CAT_N; ++i) {
        const char *label = TR(np_search_cat_keys[i]);
        int tw = style ? m1_text_wn(style, 0, label, (unsigned)strlen(label)) : (int)strlen(label) * 8;
        int w = tw + 2 * NP_SEARCH_CHIP_PAD;
        np.search_cat_x[i] = x;
        np.search_cat_w[i] = w;
        x += w + NP_SEARCH_CHIP_GAP;
    }
    np.search_chip_end = x - NP_SEARCH_CHIP_GAP + NP_SEARCH_CHIP_X;
    int max = np.search_chip_end > NP_W ? np.search_chip_end - NP_W : 0;
    if (np.search_chip_sx > max) np.search_chip_sx = max;
    if (np.search_chip_sx < 0) np.search_chip_sx = 0;
    np.search_layout_ready = 1;
}

static void np_search_layout_ensure(void) {
    if (!np.search_layout_ready) np_search_layout_chips();
}

enum { NP_CACHE_SORT_RECENT = 0, NP_CACHE_SORT_PLAYED, NP_CACHE_SORT_AZ, NP_CACHE_SORT_N };

static void np_copy(char *d, unsigned cap, const char *s) {
    unsigned n = 0;
    if (!cap) return;
    if (!s) s = "";
    while (s[n] && n + 1 < cap) d[n] = s[n], ++n;
    d[n] = 0;
}

static int np_is_cache_kind(int k) { return k == NP_CACHED || k == NP_CACHED_ALBUMS || k == NP_CACHED_TRACKS; }
static int np_is_cache_group_kind(int k) { return k == NP_CACHED || k == NP_CACHED_ALBUMS; }
static int np_is_track_kind(int k) {
    return k == NP_REC_DAILY || k == NP_POD_PROGRAMS || k == NP_MY_RECENT || k == NP_PLAYLIST_TRACKS ||
           k == NP_ALBUM_TRACKS || k == NP_CACHED_TRACKS || k == NP_DOWNLOADS || k == NP_ARTIST_SONGS ||
           k == NP_SEARCH_RESULTS;
}

/* The list views that share View & Sort state (docs/superpowers/specs design section 2): playlist lists, album lists and song lists;
 * the Root, search, charts, podcasts, Cached Songs and Downloads levels have no card (-1). */
int np_list_group(int kind) {
    switch (kind) {
    case NP_REC_PLAYLISTS:
    case NP_MY_CREATED:
    case NP_MY_SUBSCRIBED:
        return NP_LIST_PLAYLIST;
    case NP_MY_ALBUMS:
    case NP_ARTIST_ALBUMS:
        return NP_LIST_ALBUM;
    case NP_PLAYLIST_TRACKS:
    case NP_ALBUM_TRACKS:
    case NP_ARTIST_SONGS:
    case NP_REC_DAILY:
        return NP_LIST_SONG;
    default:
        return -1;
    }
}

/* The cloud song/program lists that offer multi-select: playlist/album/artist/daily, recently played,
 * podcast episodes and search Songs. Cached Songs and Downloads are local pages and stay out. */
static int np_sel_kind(int kind) {
    switch (kind) {
    case NP_PLAYLIST_TRACKS:
    case NP_ALBUM_TRACKS:
    case NP_ARTIST_SONGS:
    case NP_REC_DAILY:
    case NP_MY_RECENT:
    case NP_POD_PROGRAMS:
        return 1;
    case NP_SEARCH_RESULTS:
        return np.depth >= 0 && np.depth < NP_FRAMES && np.stack[np.depth].search_cat == NP_SCAT_SONGS;
    default:
        return 0;
    }
}

static int np_select_available(int kind) { return np_sel_kind(kind) && np.rows.n > 0 && !np.loading && !np.error_key; }

static int np_can_remove_playlist(void) {
    if (!np.logged || np.depth < 0 || np.depth >= NP_FRAMES) return 0;
    np_frame_t *f = &np.stack[np.depth];
    return f->kind == NP_PLAYLIST_TRACKS && f->owned && f->id[0];
}

static void np_view_reset(void) {
    memset(np.lview, 0, sizeof np.lview);
    memset(np.lsort, 0, sizeof np.lsort);
    memset(np.lrev, 0, sizeof np.lrev);
    np.lview[NP_LIST_SONG] = NP_VIEW_LIST;
}
static int np_display_raw(int i) {
    if (!np.order || i < 0 || i >= np.order_n) return i;
    return (int)np.order[i];
}
static int np_raw_display(int raw) {
    if (!np.order) return raw;
    for (int i = 0; i < np.order_n; ++i)
        if ((int)np.order[i] == raw) return i;
    return -1;
}
static void np_order_free(void) {
    free(np.order);
    np.order = (unsigned *)0;
    np.order_n = 0;
}

static int np_is_chart_list_kind(int k) { return k == NP_CHART_MAIN || k == NP_CHART_OTHER; }

static int np_is_api_menu_kind(int k) {
    return k == NP_REC_PLAYLISTS || k == NP_POD_SUB || k == NP_POD_HOT || k == NP_MY_CREATED || k == NP_MY_SUBSCRIBED ||
           k == NP_MY_ALBUMS || k == NP_ARTIST_ALBUMS;
}

static int np_search_songs(int kind) {
    if (kind != NP_SEARCH_RESULTS) return 1;
    return np.depth >= 0 && np.depth < NP_FRAMES && np.stack[np.depth].search_cat == NP_SCAT_SONGS;
}

static int np_search_header_h(void) { return NP_SEARCH_LIST_Y; }

static int np_scope_for(int kind);

static int np_paged_kind(int k) { return ne_scope_paged(np_scope_for(k)); }
static int np_sort_effective(int kind, int group) {
    int s = np.lsort[group];
    return group == NP_LIST_ALBUM && kind == NP_ARTIST_ALBUMS && s == 2 ? 0 : s;
}
static int np_is_grid_kind(int kind) {
    int group = np_list_group(kind);
    return (group == NP_LIST_PLAYLIST || group == NP_LIST_ALBUM) && np.lview[group] == NP_VIEW_GRID;
}
static int np_is_grid_active(void) {
    int kind = np.depth >= 0 && np.depth < NP_FRAMES ? np.stack[np.depth].kind : NP_ROOT;
    return np_is_grid_kind(kind);
}

static int np_is_song_row(const ne_row_t *r) { return r && (r->kind == NE_ROW_SONG || r->kind == NE_ROW_PROGRAM); }
static int np_is_favorites_page(void) {
    if (np.depth < 0 || np.depth >= NP_FRAMES) return 0;
    np_frame_t *f = &np.stack[np.depth];
    if (f->kind != NP_PLAYLIST_TRACKS) return 0;
    return f->favorites || (f->id[0] && np.fav_id[0] && !strcmp(f->id, np.fav_id));
}
static int np_is_track_row(const ne_row_t *r) { return np_is_song_row(r); }
static int np_row_two_lines(int kind) {
    return np_is_track_kind(kind) || np_is_api_menu_kind(kind) || np_is_chart_list_kind(kind) ||
           np_is_cache_group_kind(kind);
}
static int np_row_h(int kind) {
    return np_is_track_kind(kind) || np_is_api_menu_kind(kind) || np_is_chart_list_kind(kind) ||
                   np_is_cache_group_kind(kind)
               ? NP_TRACK_H
               : NP_ROW_H;
}

static int np_rows_top(int kind) {
    if (kind == NP_ROOT) return np.logged ? NP_TOP_ROOT : NP_TOP_UNLOGGED;
    if (kind == NP_ARTISTS) {
        np_art_layout_ensure();
        return NP_ART_BAR_Y + (np.art_area_rows + np.art_type_rows + np.art_init_rows) * NP_ART_BAR_PITCH + 2;
    }
    if (kind == NP_SEARCH_RESULTS) return NP_SEARCH_LIST_Y + (np_search_songs(kind) ? 8 + SG_PILL_H + 12 : 0);
    if (np_is_cache_kind(kind)) return NP_TOP_TRACKS;
    if (np_is_track_kind(kind)) return NP_TOP_TRACKS;
    return NP_TOP_MENU;
}

static void np_az_sync_geom(int kind) {
    np.az.win = np.win;
    np.az.sv = np.sv;
    np.az.top = np_rows_top(kind);
    np.az.row = np_row_h(kind);
    np.az.count = np.rows.n;
}
static int np_grid_origin(void) { return SG_TITLE_H + GRID_ROW_GAP; }
static int np_rows_end(int kind) {
    if (np_is_grid_kind(kind)) {
        int rows = (np.rows.n + GRID_COLS - 1) / GRID_COLS;
        return np_grid_origin() + rows * GRID_PITCH;
    }
    np_az_sync_geom(kind);
    return az_rows_end(&np.az);
}
static void np_rail_update(void) {
    if (!np.az_ok) return;
    az_rail_fit(&np.az, GRID_VIEW_H - (np.select ? SG_BAR_H : 0));
    m1_show(np.az.bubble, 0);
}
static void np_az_rebuild(void) {
    int kind = np.depth >= 0 && np.depth < NP_FRAMES ? np.stack[np.depth].kind : NP_ROOT;
    int group = np_list_group(kind);
    np_az_sync_geom(kind);
    np.az.nsec = np.az.years = np.az.nrail = 0;
    az_rail_end(&np.az);
    if (np.az_ok && group >= 0 && !np_is_grid_kind(kind) && np.rows.n > 0 && np_sort_effective(kind, group) == 1) {
        unsigned char *rank = (unsigned char *)calloc((unsigned)np.rows.n, 1);
        if (rank) {
            int rev = np.lrev[group];
            for (int i = 0; i < np.rows.n; ++i) {
                int raw = np_display_raw(i);
                const char *title = raw >= 0 && raw < np.rows.n ? np.rows.v[raw].title : "";
                int k = az_rank_of(cc_name_initial(title));
                rank[i] = (unsigned char)(rev ? az_flip_rank(k) : k);
            }
            az_sections(&np.az, rank, 1);
            free(rank);
            if (rev) az_flip_letters(&np.az);
        }
    }
    np_rail_update();
}
static int np_grid_ensure(void) {
    if (np.gg.tiles) return 1;
    if (!grid_init(&np.gg, np.win, NP_GRID_TILES, GRID_COVER, GRID_R)) {
        grid_free(&np.gg);
        return 0;
    }
    np.gg.st_title = np.st_gtitle ? np.st_gtitle : np.st_title;
    np.gg.st_sub = np.st_gsub ? np.st_gsub : np.st_sub;
    grid_placeholder(&np.gg);
    return 1;
}
static void np_tiles_drop(void) {
    if (np.g.tiles) {
        grid_drop(&np.g);
        grid_placeholder(&np.g);
    }
    if (np.gg.tiles) {
        grid_drop(&np.gg);
        grid_placeholder(&np.gg);
    }
}

/* Static menu levels use the shared 24 px row glyphs at x 16; API cover pages keep 40 px tiles at x 8. */
static int np_menu_kind(int kind) {
    return kind == NP_ROOT || kind == NP_REC_L1 || kind == NP_POD_L1 || kind == NP_MY_L1 || kind == NP_CHART_L1 ||
           kind == NP_ART_L1 || kind == NP_CACHED;
}
static int np_art_side(int kind) { return np_menu_kind(kind) ? NP_ICON : NP_COVER; }
static int np_art_x(int kind) { return np_menu_kind(kind) ? NP_ICON_X : NP_COVER_X; }

static int np_off(void) { return grid_sv_off(np.sv); }

static void np_redraw(void) {
    np.dirty = 0;
    if (np.sv) grid_sv_redraw(np.sv);
}

/* ---------------------------------------------------------------------------
 * Display order (patch/nepage.c, docs chapters "Browsing"): np.rows stays in API order; np.order maps display positions to raw rows.
 */
enum { NP_KEY_TITLE, NP_KEY_SUB, NP_KEY_ALBUM };

static const char *np_name_field(const void *ctx, unsigned i) {
    const ne_row_t *rows = np.rows.v;
    (void)ctx;
    if (np.ord_field == NP_KEY_SUB) return rows[i].sub;
    if (np.ord_field == NP_KEY_ALBUM) return rows[i].album;
    return rows[i].title;
}
static int np_text_missing(const char *s) {
    const char *k = cc_name_key(s ? s : "");
    return !k || !k[0];
}
static int np_title_tie(unsigned a, unsigned b) {
    const ne_row_t *ra = &np.rows.v[a], *rb = &np.rows.v[b];
    int ma = np_text_missing(ra->title), mb = np_text_missing(rb->title), d;
    if (ma != mb) return ma - mb;
    d = cc_key_cmp(np.ord_tkey[a], np.ord_tkey[b]);
    if (d) return d;
    return a < b ? -1 : a > b;
}
static int np_ord_cmp(unsigned a, unsigned b) {
    const ne_row_t *ra = &np.rows.v[a], *rb = &np.rows.v[b];
    int rev = np.ord_rev, sort = np.ord_sort, d = 0;
    if (np.ord_group == NP_LIST_PLAYLIST) {
        if (sort == 1) {
            int ma = np_text_missing(ra->title), mb = np_text_missing(rb->title);
            if (ma != mb) return ma - mb;
            d = cc_key_cmp(np.ord_key[a], np.ord_key[b]);
            if (d) return rev ? -d : d;
        } else {
            unsigned va = sort == 2 ? ra->track_count : ra->play_count;
            unsigned vb = sort == 2 ? rb->track_count : rb->play_count;
            if (va != vb) {
                d = va < vb ? -1 : 1;
                return rev ? d : -d;
            }
            d = np_title_tie(a, b);
            if (d) return d;
        }
    } else if (np.ord_group == NP_LIST_ALBUM) {
        if (sort == 1) {
            int ma = np_text_missing(ra->title), mb = np_text_missing(rb->title);
            if (ma != mb) return ma - mb;
            d = cc_key_cmp(np.ord_key[a], np.ord_key[b]);
            if (d) return rev ? -d : d;
        } else if (sort == 2) {
            int ma = np_text_missing(ra->sub), mb = np_text_missing(rb->sub);
            if (ma != mb) return ma - mb;
            d = cc_key_cmp(np.ord_key[a], np.ord_key[b]);
            if (d) return rev ? -d : d;
            d = np_title_tie(a, b);
            if (d) return d;
        } else {
            unsigned ya = ra->year, yb = rb->year;
            int ma = ya < 1000 || ya > 2999, mb = yb < 1000 || yb > 2999;
            if (ma != mb) return ma - mb;
            if (!ma && ya != yb) {
                d = ya < yb ? -1 : 1;
                return rev ? d : -d;
            }
            d = np_title_tie(a, b);
            if (d) return d;
        }
    } else if (np.ord_group == NP_LIST_SONG) {
        const char *sa = sort == 2 ? ra->sub : sort == 3 ? ra->album : ra->title;
        const char *sb = sort == 2 ? rb->sub : sort == 3 ? rb->album : rb->title;
        int ma = np_text_missing(sa), mb = np_text_missing(sb);
        if (ma != mb) return ma - mb;
        d = cc_key_cmp(np.ord_key[a], np.ord_key[b]);
        if (d) return rev ? -d : d;
    }
    return a < b ? -1 : a > b;
}

/* Rebinds the display order to the current rows and sort state. Frees old keys; drops list tiles and closes the row menu
 * when the mapping changed. reset_scroll puts the list back at the top (sort change). */
static void np_order_sync(int reset_scroll) {
    int n = np.rows.n, kind = np.depth >= 0 && np.depth < NP_FRAMES ? np.stack[np.depth].kind : NP_ROOT;
    int group = np_list_group(kind), sort = group >= 0 ? np.lsort[group] : 0;
    int rev = group >= 0 ? np.lrev[group] : 0;
    if (group == NP_LIST_ALBUM && kind == NP_ARTIST_ALBUMS && sort == 2) sort = 0;
    unsigned *nv = (unsigned *)0;
    const char **key = (const char **)0, **tkey = (const char **)0;
    int changed = 0, ok = 1;
    if (n > 0) {
        nv = (unsigned *)calloc((unsigned)n, sizeof *nv);
        if (!nv)
            ok = 0;
        else
            for (int i = 0; i < n; ++i) nv[i] = (unsigned)i;
    }
    if (nv && group >= 0 && sort > 0) {
        int primary = -1, need_title = 0;
        if (group == NP_LIST_PLAYLIST) {
            if (sort == 1)
                primary = NP_KEY_TITLE;
            else
                need_title = 1;
        } else if (group == NP_LIST_ALBUM) {
            if (sort == 1)
                primary = NP_KEY_TITLE;
            else if (sort == 2)
                primary = NP_KEY_SUB;
            need_title = sort != 1;
        } else if (group == NP_LIST_SONG) {
            primary = sort == 1 ? NP_KEY_TITLE : sort == 2 ? NP_KEY_SUB : sort == 3 ? NP_KEY_ALBUM : -1;
        }
        if (primary >= 0 && ok) {
            np.ord_field = primary;
            key = cc_name_keys((unsigned)n, np_name_field, (const void *)0);
            if (!key) ok = 0;
        }
        if (need_title && ok) {
            np.ord_field = NP_KEY_TITLE;
            tkey = cc_name_keys((unsigned)n, np_name_field, (const void *)0);
            if (!tkey) ok = 0;
        }
        if (ok) {
            np.ord_key = key, np.ord_tkey = tkey;
            np.ord_group = group, np.ord_sort = sort, np.ord_rev = rev;
            cc_heapsort(nv, (unsigned)n, np_ord_cmp);
            np.ord_key = np.ord_tkey = (const char **)0;
        } else {
            free(key);
            free(tkey);
            key = tkey = (const char **)0;
        }
    }
    if (nv) {
        changed = !np.order || np.order_n != n;
        if (!changed)
            for (int i = 0; i < n; ++i)
                if (np.order[i] != nv[i]) {
                    changed = 1;
                    break;
                }
        if (changed) {
            free(np.order);
            np.order = nv;
            np.order_n = n;
        } else
            free(nv);
    } else {
        changed = np.order != (unsigned *)0 || n != 0;
        np_order_free();
    }
    if (changed) {
        np_tiles_drop();
        np.down = 0;
        grid_press_end(&np.down, &np.press, np.sv);
        if (rowmenu_on(&np.rm) && np.rm.open) rowmenu_close(&np.rm);
        np.dirty = 1;
    }
    np_az_rebuild();
    if (reset_scroll && np.sv) widget_set_prop_int(np.sv, "yoffset", 0);
    if (reset_scroll) np.dirty = 1;
}

static int np_likes_step(void) {
    if (np.logged && np.uid[0]) ne_likes_need(np.uid);
    int changed = 0;
    unsigned v = ne_likes_gen();
    if (v != np.likes_ver) {
        np.likes_ver = v;
        np.fav_prune = 1;
        changed = 1;
    }
    if (np_is_favorites_page() && (np.fav_prune || changed)) {
        if (ne_likes_ready() && ne_like_pending() == 0) {
            np.fav_prune = 0;
            if (np_favorites_prune()) changed = 1;
        } else
            np.fav_prune = 1;
    }
    if (changed) np.dirty = 1;
    return changed;
}

static void np_clear_rows(void) {
    if (np.rows.v) ne_rows_free(&np.rows);
    memset(&np.rows, 0, sizeof np.rows);
    np_order_free();
    np_tiles_drop();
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

static void np_sync_search_ui(void) {
    int on = np.depth >= 0 && np.depth < NP_FRAMES && np.stack[np.depth].kind == NP_SEARCH_RESULTS;
    int pick = np.depth >= 0 && np.depth < NP_FRAMES && np.stack[np.depth].pick;
    int search_on = on && !np.select;
    const char *q = on ? np.stack[np.depth].query : "";
    np_show(np.sfield, search_on);
    np_show(np.sfield_clear, search_on && q[0]);
    if (np.sfield_text) {
        widget_set_text_utf8(np.sfield_text, q);
        widget_set_visible(np.sfield_text, q[0] != 0, 0);
    }
    if (np.sfield_hint) {
        widget_set_text_utf8(np.sfield_hint, TR("Search"));
        widget_set_visible(np.sfield_hint, q[0] == 0, 0);
    }
    np_show(np.btn_more, !on && !np.select && !pick);
    if (np.np_btn) {
        const char *icon = (on || pick) ? "ah_nav_np" : "ah_nav_play";
        char down[40];
        snprintf(down, sizeof down, "%s_down", icon);
        widget_set_prop_str(np.np_btn, "style:normal:icon", icon);
        widget_set_prop_str(np.np_btn, "style:over:icon", icon);
        widget_set_prop_str(np.np_btn, "style:pressed:icon", down);
    }
    if (search_on && np.title) {
        widget_set_visible(np.title, 0, 0);
        np.title_on = 0;
    }
}

static int np_title_room(void) {
    int kind = np.depth >= 0 && np.depth < NP_FRAMES ? np.stack[np.depth].kind : NP_ROOT;
    (void)kind;
    return NAV_VIEW_X - NAV_TITLE_X;
}

static void np_card_close(void) {
    if (!np.vs.card || !np.vs.on) return;
    vs_menu(&np.vs, 0, np.vs.sort, np.vs.rev, 0);
}

static void np_vs_action(int slot, const char *label, const char *glyph) {
    if (np.vs.label[slot]) widget_set_tr_text(np.vs.label[slot], label);
    if (slot >= VS_SORTS && np.vs.glyph[slot - VS_SORTS])
        widget_set_prop_str(np.vs.glyph[slot - VS_SORTS], "image", glyph);
}

/* The card's action rows, labels and the direction modes of its sort rows for the page's group (docs/modules/netease.md "View & Sort": the
 * "..." button opens the same shared card as M1+ Music's own pages; song cards carry Select and an album's Add/Remove row). */
static void np_card_config(int kind, int group) {
    static const char *const LABELS[NP_LIST_N][4] = {
        {"Default", "Title", "Tracks", "Plays"},
        {"Default", "Title", "Artist", "Year"},
        {"Default", "Title", "Artist", "Album"},
    };
    unsigned mask, dated = 0, counts = 0;
    int add_album = group == NP_LIST_SONG && np_is_addable_album_page();
    int remove_album = group == NP_LIST_SONG && np_is_my_album_page();
    for (int i = 0; i < 4; ++i)
        if (np.vs.label[i]) widget_set_tr_text(np.vs.label[i], LABELS[group][i]);
    np_vs_action(NP_VS_SELECT, "Select", "pod_ic_vsselect");
    np_vs_action(NP_VS_ALBUM, remove_album ? "Remove from My Albums" : "Add to My Albums",
                 remove_album ? "pod_ic_vstrash" : "pod_ic_vsadd");
    if (group == NP_LIST_PLAYLIST) {
        mask = VS_ALL_SORTS | VS_WITH_VIEWS;
        counts = (1u << 2) | (1u << 3);
    } else if (group == NP_LIST_ALBUM) {
        mask = VS_ALL_SORTS | VS_WITH_VIEWS;
        if (kind == NP_ARTIST_ALBUMS) mask &= ~(1u << 2);
        dated = 1u << 3;
    } else {
        mask = VS_ALL_SORTS;
        if (np_select_available(kind)) mask |= VS_WITH_SEARCH;
        if (add_album || remove_album) mask |= VS_WITH_SELECT;
    }
    vs_counts(&np.vs, counts);
    vs_dated(&np.vs, dated);
    vs_plain(&np.vs, 0);
    vs_offer(&np.vs, mask);
}
static void np_show_sort_controls(void) {
    int kind = np.depth >= 0 && np.depth < NP_FRAMES ? np.stack[np.depth].kind : NP_ROOT;
    int pick = np.depth >= 0 && np.depth < NP_FRAMES && np.stack[np.depth].pick;
    int group = np_list_group(kind), on = group >= 0;
    if (np.title) grid_title_end(np.title, NAV_VIEW_X);
    if (!on || pick) {
        np_card_close();
        return;
    }
    np_card_config(kind, group);
}

static void np_set_title(void) {
    if (np.depth < 0 || np.depth >= NP_FRAMES) return;
    np_frame_t *f = &np.stack[np.depth];
    const char *title = f->title_key ? TR(f->title) : f->title;
    if (np.big) {
        m1_fit(np.big, title, SG_TITLE_W);
        widget_set_visible(np.big, f->kind != NP_SEARCH_RESULTS, 0);
    }
    if (np.title) m1_fit(np.title, title, np_title_room());
    if (np.title) widget_set_visible(np.title, 0, 0);
    np.title_on = 0;
    np_sync_search_ui();
    np_show_sort_controls();
}

static void np_title_update(void) {
    int off = np_off();
    int kind = np.depth >= 0 ? np.stack[np.depth].kind : NP_ROOT;
    if (np.title) {
        int on = (kind != NP_SEARCH_RESULTS || np.select) && (np.select || np.noscroll || m1_title_gone(off, 0));
        m1_title_set(np.title, &np.title_on, on);
    }
    if (np.fade) grid_fade(np.fade, off > 0);
}

static int np_footer_y(int kind) { return np_rows_end(kind) + (np.rows.truncated ? 24 : 0); }

static int np_footer_h(int kind) {
    return np_paged_kind(kind) && (np.page_loading_more || np.page_error) ? NP_FOOTER_H : 0;
}

static int np_content_h(void) {
    int kind = np.depth >= 0 ? np.stack[np.depth].kind : NP_ROOT;
    int h = GRID_VIEW_H;
    int end =
        np_rows_end(kind) + NP_BOTTOM + (np.rows.truncated ? 24 : 0) + np_footer_h(kind) + (np.select ? SG_BAR_H : 0);
    if (end > h) h = end;
    return h;
}

static void np_place_pills(int kind) {
    int y = SG_PILL_Y;
    if (kind == NP_SEARCH_RESULTS && np_search_songs(kind)) y = NP_SEARCH_LIST_Y + 8;
    if (np.pill_y == y) return;
    np.pill_y = y;
    if (np.btn_play) widget_move(np.btn_play, SG_PILL_X0, y);
    if (np.btn_shuffle) widget_move(np.btn_shuffle, SG_PILL_X1, y);
    if (np.ne_select) widget_move(np.ne_select, 278, y);
}

static void np_update_layout(void) {
    int kind = np.depth >= 0 ? np.stack[np.depth].kind : NP_ROOT;
    int track = np_is_track_kind(kind);
    int h = np_content_h();
    np.az.content = h;
    np_place_pills(kind);
    if (np.view) widget_resize(np.view, NP_W, h);
    if (np.sv) widget_set_prop_int(np.sv, "virtual_h", h);
    if (np.sv && !np.loading && !np.page_loading_more) {
        int max = h > GRID_VIEW_H ? h - GRID_VIEW_H : 0;
        if (np_off() > max) {
            widget_set_prop_int(np.sv, "yoffset", max);
            np_title_update();
        }
    }
    int pills =
        np_search_songs(kind) && !np.select &&
        ((track && kind != NP_DOWNLOADS) || (np_is_cache_kind(kind) && (kind != NP_CACHED || np.cache_count > 0))) &&
        np.rows.n > 0 && !np.loading && !np.error_key;
    np_show(np.btn_play, pills);
    np_show(np.btn_shuffle, pills);
    np_show(np.ne_select,
            kind == NP_SEARCH_RESULTS && np_search_songs(kind) && !np.select && np_select_available(kind));
    int unlogged = kind == NP_ROOT && !np.logged;
    np_show(np.btn_scan, unlogged);
    np_show(np.btn_import, unlogged);
}

static void np_card_refresh(void) {
    if (!np.vs.card || !np.vs.on) return;
    int kind = np.depth >= 0 && np.depth < NP_FRAMES ? np.stack[np.depth].kind : NP_ROOT;
    int group = np_list_group(kind);
    if (group < 0) return;
    vs_menu(&np.vs, 1, np_sort_effective(kind, group), np.lrev[group], np.lview[group] == NP_VIEW_LIST);
}

static void np_card_open(void) {
    if (!np.win || !np.vs.card || np.select) return;
    int kind = np.depth >= 0 && np.depth < NP_FRAMES ? np.stack[np.depth].kind : NP_ROOT;
    int group = np_list_group(kind);
    if (group < 0) return;
    rowmenu_close(&np.rm);
    rowmenu_close(&np.popup);
    np_card_config(kind, group);
    vs_menu(&np.vs, 1, np_sort_effective(kind, group), np.lrev[group], np.lview[group] == NP_VIEW_LIST);
}

/* A sort row: an unselected row sets its default direction, the selected row reverses it (Default stays plain and cannot reverse).
 * The card closes, the order is rebuilt and the list returns to the top. */
static void np_sort_pick(int row) {
    int kind = np.depth >= 0 && np.depth < NP_FRAMES ? np.stack[np.depth].kind : NP_ROOT;
    int group = np_list_group(kind), changed = 0;
    if (group < 0 || row < 0 || row >= VS_SORTS || !(np.vs.sorts >> row & 1)) return;
    if (row == 0) {
        if (np.lsort[group] != 0 || np.lrev[group] != 0) np.lsort[group] = 0, np.lrev[group] = 0, changed = 1;
    } else if (np.lsort[group] == row) {
        np.lrev[group] = !np.lrev[group];
        changed = 1;
    } else {
        np.lsort[group] = row;
        np.lrev[group] = 0;
        changed = 1;
    }
    np_card_close();
    if (!changed) return;
    np_order_sync(1);
    np_update_layout();
    np_update_status();
    np_title_update();
    np.dirty = 1;
    np_redraw();
}

/* A view row: switches Grid/List in place, keeping the first visible logical row on screen (to its top) and the card open. */
static void np_view_pick(int view) {
    int kind = np.depth >= 0 && np.depth < NP_FRAMES ? np.stack[np.depth].kind : NP_ROOT;
    int group = np_list_group(kind);
    if (group < 0 || group == NP_LIST_SONG) return;
    int v = view == NP_VIEW_LIST ? NP_VIEW_LIST : NP_VIEW_GRID;
    if (np.lview[group] == v) {
        np_card_refresh();
        return;
    }
    int off = np_off(), raw = 0, first = 0;
    np_az_sync_geom(kind);
    if (np.rows.n > 0) {
        if (np_is_grid_kind(kind)) {
            int row = off <= np_grid_origin() ? 0 : (off - np_grid_origin()) / GRID_PITCH;
            first = row * GRID_COLS;
        } else {
            int hh = np.az.nsec ? np.az.hdr_h : 0;
            first = az_row_from(&np.az, off + hh);
        }
        if (first >= np.rows.n) first = np.rows.n - 1;
        if (first < 0) first = 0;
        raw = np_display_raw(first);
    }
    np.lview[group] = v;
    az_rail_end(&np.az);
    np_tiles_drop();
    grid_press_end(&np.down, &np.press, np.sv);
    np_az_rebuild();
    np_update_layout();
    int idx = np.rows.n > 0 ? np_raw_display(raw) : 0;
    if (idx < 0) idx = 0;
    int new_off;
    if (v == NP_VIEW_GRID)
        new_off = idx / GRID_COLS == 0 ? 0 : SG_TITLE_H + (idx / GRID_COLS) * GRID_PITCH;
    else if (idx == 0)
        new_off = 0;
    else {
        int hh = np.az.nsec ? np.az.hdr_h : 0;
        new_off = az_row_y(&np.az, idx) - hh;
        if (new_off < 0) new_off = 0;
    }
    int max = np_content_h() - GRID_VIEW_H;
    if (max < 0) max = 0;
    if (new_off > max) new_off = max;
    if (np.sv) widget_set_prop_int(np.sv, "yoffset", new_off);
    np_card_refresh();
    np_title_update();
    np.dirty = 1;
    np_redraw();
}

static int np_on_vs_item(void *ctx, void *e) {
    (void)e;
    if (!np.win) return RET_OK;
    int k = (int)(long)ctx;
    if (np.select) return RET_OK;
    if (k == VS_SORTS)
        np_view_pick(NP_VIEW_GRID);
    else if (k == VS_SORTS + 1)
        np_view_pick(NP_VIEW_LIST);
    else if (k == NP_VS_SELECT) {
        np_card_close();
        np_select_enter(1);
    } else if (k == NP_VS_ALBUM) {
        np_card_close();
        if (np_is_my_album_page())
            np_remove_album();
        else
            np_add_album();
    } else if (k >= 0 && k < VS_SORTS)
        np_sort_pick(k);
    return RET_OK;
}

static int np_on_vs_scrim(void *ctx, void *e) {
    (void)ctx;
    (void)e;
    np_card_close();
    return RET_OK;
}

static int np_on_rail(void *ctx, void *e) {
    (void)ctx;
    if (!np.az_ok) return RET_OK;
    az_rail_event(&np.az, e);
    np_title_update();
    return RET_OK;
}

static int np_on_rail_paint(void *ctx, void *e) {
    (void)ctx;
    if (np.az_ok) az_rail_paint(&np.az, e);
    return RET_OK;
}

static void np_update_status(void) {
    int kind = np.depth >= 0 ? np.stack[np.depth].kind : NP_ROOT;
    const char *key = 0;
    if (np.loading)
        key = "Loading…";
    else if (np.error_key)
        key = np.error_key;
    else if (np.rows.n == 0 && kind == NP_DOWNLOADS)
        key = "No downloads";
    else if (np.rows.n == 0 &&
             (np_is_track_kind(kind) || np_is_api_menu_kind(kind) || np_is_chart_list_kind(kind) ||
              np_is_cache_kind(kind) || kind == NP_ARTISTS) &&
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
    int group = np_list_group(kind);
    if (group >= 0) np_card_config(kind, group);
    np.dirty = 1;
}

static int np_sel_can(void *ctx, int i) {
    (void)ctx;
    int kind = np.depth >= 0 && np.depth < NP_FRAMES ? np.stack[np.depth].kind : NP_ROOT;
    if (!np_sel_kind(kind) || i < 0 || i >= np.rows.n) return 0;
    int raw = np_display_raw(i);
    return raw >= 0 && raw < np.rows.n && np_is_song_row(&np.rows.v[raw]);
}

static void np_sel_set(void *w, int on) {
    if (!w) return;
    widget_set_prop_int(w, "enable", on);
    widget_set_sensitive(w, on);
}

static void np_sel_sync_actions(void) {
    int marked = 0, songs = 0, kind = np.depth >= 0 && np.depth < NP_FRAMES ? np.stack[np.depth].kind : NP_ROOT;
    if (np.select && np.sel.bits)
        for (int i = 0; i < np.rows.n; ++i) {
            if (!m1_sel_is(&np.sel, i) || !np_sel_can((void *)0, i)) continue;
            int raw = np_display_raw(i);
            if (raw < 0 || raw >= np.rows.n) continue;
            ++marked;
            if (np.rows.v[raw].kind == NE_ROW_SONG) ++songs;
        }
    int can_queue = marked > 0 && ne_queue_refusal() == 0;
    int can_add = songs > 0 && np.logged;
    int can_del = songs > 0 && np_can_remove_playlist();
    np_show(np.ne_pladd, kind != NP_POD_PROGRAMS);
    np_show(np.ne_pldel, np_can_remove_playlist());
    np_sel_set(np.ne_dl, marked > 0);
    np_sel_set(np.ne_next, can_queue);
    np_sel_set(np.ne_after, can_queue);
    np_sel_set(np.ne_pladd, can_add);
    np_sel_set(np.ne_pldel, can_del);
}

static void np_select_count_changed(void) {
    if (!np.select) return;
    m1_sel_head(&np.sel);
    np_sel_sync_actions();
    np_redraw();
}

static void np_select_toggle(int row) {
    if (!np.select || !np.sel.bits || np.edit_active) return;
    if (m1_sel_toggle(&np.sel, row)) np_select_count_changed();
}

static int np_on_selall(void *ctx, void *e) {
    (void)ctx;
    (void)e;
    if (!np.select || !np.sel.bits || np.edit_active) return RET_OK;
    m1_sel_toggle_all(&np.sel);
    np_select_count_changed();
    return RET_OK;
}

static int np_on_sel_dl(void *ctx, void *e) {
    (void)ctx;
    (void)e;
    if (!np.select || np.edit_active) return RET_OK;
    int marked = 0;
    for (int i = 0; i < np.rows.n; ++i)
        if (m1_sel_is(&np.sel, i) && np_sel_can((void *)0, i)) ++marked;
    if (marked <= 0) return RET_OK;
    ne_row_t *q = (ne_row_t *)calloc((unsigned)marked, sizeof *q);
    if (!q) return RET_OK;
    int k = 0, skipped = 0;
    for (int i = 0; i < np.rows.n; ++i)
        if (m1_sel_is(&np.sel, i) && np_sel_can((void *)0, i)) {
            int raw = np_display_raw(i);
            if (raw < 0 || raw >= np.rows.n) continue;
            ne_row_t *row = &np.rows.v[raw];
            if (row->flags & NE_BADGE_TRIAL) {
                ++skipped;
                continue;
            }
            q[k++] = *row;
        }
    if (k > 0) {
        int added = ne_dl_add(q, k);
        np_dl_toast_add(added, k == 1 ? &q[0] : (const ne_row_t *)0);
    }
    if (skipped > 0) {
        if (skipped == 1)
            pod_toast(TR("Skipped 1 song"));
        else {
            char buf[64];
            m1_fmt(buf, sizeof buf, TR("Skipped %d songs"), skipped);
            pod_toast(buf);
        }
    }
    free(q);
    np_dl_refresh();
    if (np.select) np_select_enter(0);
    return RET_OK;
}

static void np_sel_queue(int after) {
    if (!np.select || np.edit_active) return;
    int marked = 0;
    for (int i = 0; i < np.rows.n; ++i)
        if (m1_sel_is(&np.sel, i) && np_sel_can((void *)0, i)) ++marked;
    if (marked <= 0) return;
    ne_row_t *q = (ne_row_t *)calloc((unsigned)marked, sizeof *q);
    if (!q) return;
    int k = 0;
    for (int i = 0; i < np.rows.n; ++i)
        if (m1_sel_is(&np.sel, i) && np_sel_can((void *)0, i)) {
            int raw = np_display_raw(i);
            if (raw >= 0 && raw < np.rows.n) q[k++] = np.rows.v[raw];
        }
    if (k > 0) {
        int qr = ne_queue_add(q, k, after);
        if (qr == NE_QUEUE_PENDING)
            np.qpending = 1;
        else {
            np.qpending = 0;
            np_queue_toast(qr, after);
        }
    }
    free(q);
    if (np.select) np_select_enter(0);
}

static int np_sel_song_ids(char (**out)[NE_ID]) {
    char (*ids)[NE_ID] = (char (*)[NE_ID])calloc((unsigned)(np.rows.n > 0 ? np.rows.n : 1), NE_ID);
    if (!ids) return 0;
    int n = 0;
    for (int i = 0; i < np.rows.n; ++i)
        if (m1_sel_is(&np.sel, i) && np_sel_can((void *)0, i)) {
            int raw = np_display_raw(i);
            if (raw < 0 || raw >= np.rows.n || np.rows.v[raw].kind != NE_ROW_SONG) continue;
            np_copy(ids[n], NE_ID, np.rows.v[raw].id);
            if (ids[n][0]) ++n;
        }
    if (!n) {
        free(ids);
        return 0;
    }
    *out = ids;
    return n;
}

static int np_on_sel_next(void *ctx, void *e) {
    (void)ctx;
    (void)e;
    np_sel_queue(0);
    return RET_OK;
}

static int np_on_sel_after(void *ctx, void *e) {
    (void)ctx;
    (void)e;
    np_sel_queue(1);
    return RET_OK;
}

static int np_on_sel_pladd(void *ctx, void *e) {
    (void)ctx;
    (void)e;
    if (!np.select || np.edit_active) return RET_OK;
    char (*ids)[NE_ID] = (char (*)[NE_ID])0;
    int n = np_sel_song_ids(&ids);
    if (!n) return RET_OK;
    np_pick_free();
    np.pick_ids = ids;
    np.pick_n = n;
    np_select_enter(0);
    np_pick_playlists();
    return RET_OK;
}

static int np_on_sel_pldel(void *ctx, void *e) {
    (void)ctx;
    (void)e;
    if (!np.select || np.edit_active || !np_can_remove_playlist()) return RET_OK;
    char (*ids)[NE_ID] = (char (*)[NE_ID])0;
    int n = np_sel_song_ids(&ids);
    if (!n) return RET_OK;
    char pid[NE_ID];
    np_copy(pid, sizeof pid, np.stack[np.depth].id);
    int fav = np_is_favorites_page();
    np_select_enter(0);
    np_edit_start(pid, ids, n, 0, fav);
    return RET_OK;
}

static void np_select_enter(int on) {
    int kind = np.depth >= 0 && np.depth < NP_FRAMES ? np.stack[np.depth].kind : NP_ROOT;
    if (on == np.select) return;
    if (on) {
        if (np.edit_active) return;
        np_card_close();
        if (!np_select_available(kind)) return;
        rowmenu_close(&np.rm);
        rowmenu_close(&np.popup);
        if (!m1_sel_reset(&np.sel, (unsigned)np.rows.n)) return;
        np.select = 1;
        np.down = np.press = 0;
        grid_press_end(&np.down, &np.press, np.sv);
        m1_sel_enter(&np.sel, 1, NAV_VIEW_X);
        np_show(np.ne_select, 0);
        np_show(np.btn_more, 0);
        np_show(np.np_btn, 0);
        np_show(np.btn_play, 0);
        np_show(np.btn_shuffle, 0);
        np.title_on = -1;
        np_sync_search_ui();
        np_sel_sync_actions();
        np_update_layout();
        np_rail_update();
        np_title_update();
        np.dirty = 1;
        np_redraw();
    } else {
        np.select = 0;
        np.down = np.press = 0;
        grid_press_end(&np.down, &np.press, np.sv);
        m1_sel_enter(&np.sel, 0, NAV_VIEW_X);
        m1_sel_reset(&np.sel, 0);
        np_show(np.np_btn, 1);
        np_sync_search_ui();
        np_set_title();
        np_update_layout();
        np_rail_update();
        np_title_update();
        np.dirty = 1;
        np_redraw();
    }
}

static void np_build_root_rows(void) {
    np_clear_rows();
    int has_dl = ne_dl_count() > 0 ? 1 : 0;
    int n = (np.logged ? 7 : 1) + has_dl;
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
        np_copy(r[3].id, sizeof r[3].id, "search");
        np_copy(r[3].title, sizeof r[3].title, TR("Search"));
        np_copy(r[3].art, sizeof r[3].art, "pod_ic_search");
        r[4].kind = NE_ROW_PLAYLIST;
        np_copy(r[4].id, sizeof r[4].id, "pod");
        np_copy(r[4].title, sizeof r[4].title, TR("Podcasts"));
        np_copy(r[4].art, sizeof r[4].art, "pod_ic_podcasts");
        r[5].kind = NE_ROW_PLAYLIST;
        np_copy(r[5].id, sizeof r[5].id, "my");
        np_copy(r[5].title, sizeof r[5].title, TR("My Music"));
        np_copy(r[5].art, sizeof r[5].art, "pod_ic_fav");
        int at = 6;
        if (has_dl) {
            r[at].kind = NE_ROW_PLAYLIST;
            np_copy(r[at].id, sizeof r[at].id, "downloads");
            np_copy(r[at].title, sizeof r[at].title, TR("Downloads"));
            np_copy(r[at].art, sizeof r[at].art, "pod_ic_songs");
            ++at;
        }
        r[at].kind = NE_ROW_PLAYLIST;
        np_copy(r[at].id, sizeof r[at].id, "cached");
        np_copy(r[at].title, sizeof r[at].title, TR("Cached Songs"));
        np_copy(r[at].art, sizeof r[at].art, "pod_ic_songs");
    } else {
        int at = 0;
        if (has_dl) {
            r[at].kind = NE_ROW_PLAYLIST;
            np_copy(r[at].id, sizeof r[at].id, "downloads");
            np_copy(r[at].title, sizeof r[at].title, TR("Downloads"));
            np_copy(r[at].art, sizeof r[at].art, "pod_ic_songs");
            ++at;
        }
        r[at].kind = NE_ROW_PLAYLIST;
        np_copy(r[at].id, sizeof r[at].id, "cached");
        np_copy(r[at].title, sizeof r[at].title, TR("Cached Songs"));
        np_copy(r[at].art, sizeof r[at].art, "pod_ic_songs");
    }
    np.dl_ver = ne_dl_version();
    np.dl_struct_ver = ne_dl_struct_version();
    np.dl_shown = has_dl;
}

typedef struct {
    const char *key, *art, *artist;
    unsigned plays;
    int songs, albums, recent, rank;
} np_cache_group_t;
typedef struct {
    const ne_row_t *r;
    const int *map;
} np_cache_row_ctx_t;
typedef int (*np_cache_cmp_fn)(unsigned, unsigned, const void *);

static unsigned np_str_hash(const char *s) {
    unsigned h = 2166136261u;
    while (*s) h = (h ^ (unsigned char)*s++) * 16777619u;
    return h;
}

static int np_cache_name_cmp(const char *a, const char *b) {
    for (;;) {
        unsigned char ca = (unsigned char)*a++, cb = (unsigned char)*b++;
        if (ca >= 'A' && ca <= 'Z') ca = (unsigned char)(ca + 32);
        if (cb >= 'A' && cb <= 'Z') cb = (unsigned char)(cb + 32);
        if (ca != cb) return ca < cb ? -1 : 1;
        if (!ca) return 0;
    }
}

static void np_cache_sift(unsigned *v, int n, int i, np_cache_cmp_fn cmp, const void *ctx) {
    for (;;) {
        int c = 2 * i + 1;
        if (c >= n) break;
        if (c + 1 < n && cmp(v[c], v[c + 1], ctx) < 0) ++c;
        if (cmp(v[i], v[c], ctx) >= 0) break;
        unsigned t = v[i];
        v[i] = v[c];
        v[c] = t;
        i = c;
    }
}

static void np_cache_sort_idx(unsigned *v, int n, np_cache_cmp_fn cmp, const void *ctx) {
    if (n < 2) return;
    for (int i = n / 2 - 1; i >= 0; --i) np_cache_sift(v, n, i, cmp, ctx);
    for (int end = n - 1; end > 0; --end) {
        unsigned t = v[0];
        v[0] = v[end];
        v[end] = t;
        np_cache_sift(v, end, 0, cmp, ctx);
    }
}

static int np_cache_grp_cmp(unsigned a, unsigned b, const void *ctx) {
    const np_cache_group_t *g = (const np_cache_group_t *)ctx;
    if (np.cache_sort == NP_CACHE_SORT_AZ) {
        int ea = !g[a].key[0], eb = !g[b].key[0];
        if (ea != eb) return ea ? 1 : -1;
        if (!ea) {
            int c = np_cache_name_cmp(g[a].key, g[b].key);
            if (c) return c;
        }
    } else if (np.cache_sort == NP_CACHE_SORT_PLAYED) {
        if (g[a].plays != g[b].plays) return g[a].plays > g[b].plays ? -1 : 1;
    }
    if (g[a].recent != g[b].recent) return g[a].recent < g[b].recent ? -1 : 1;
    return a < b ? -1 : a > b ? 1 : 0;
}

static int np_cache_row_cmp(unsigned a, unsigned b, const void *ctx) {
    const np_cache_row_ctx_t *c = (const np_cache_row_ctx_t *)ctx;
    const ne_row_t *ra = &c->r[c->map[a]], *rb = &c->r[c->map[b]];
    if (np.cache_sort == NP_CACHE_SORT_PLAYED && ra->play_count != rb->play_count)
        return ra->play_count > rb->play_count ? -1 : 1;
    if (np.cache_sort == NP_CACHE_SORT_AZ) {
        int z = np_cache_name_cmp(ra->title, rb->title);
        if (z) return z;
    }
    return c->map[a] < c->map[b] ? -1 : c->map[a] > c->map[b] ? 1 : 0;
}

static int np_cache_make_groups(const ne_rows_t *all, int kind, const char *artist, np_cache_group_t *g, int maxg) {
    int ng = 0, seen_n = 0;
    int *seen_g = (int *)0;
    const char **seen_a = (const char **)0;
    int *gmap = (int *)calloc(4096, sizeof *gmap);
    int *smap = (int *)0;
    if (!gmap) return 0;
    if (kind == NP_CACHED) {
        seen_g = (int *)calloc((unsigned)all->n, sizeof *seen_g);
        seen_a = (const char **)calloc((unsigned)all->n, sizeof *seen_a);
        smap = (int *)calloc(4096, sizeof *smap);
        if (!seen_g || !seen_a || !smap) {
            if (seen_g) free(seen_g);
            if (seen_a) free(seen_a);
            if (smap) free(smap);
            free(gmap);
            return 0;
        }
    }
    for (int i = 0; i < all->n; ++i) {
        const ne_row_t *r = &all->v[i];
        const char *ar = r->sub[0] ? r->sub : "";
        if (kind == NP_CACHED_ALBUMS && (!artist || strcmp(ar, artist))) continue;
        const char *key = kind == NP_CACHED ? ar : (r->album[0] ? r->album : "");
        unsigned h = np_str_hash(key) & 4095u;
        int gi = -1;
        while (gmap[h]) {
            int k = gmap[h] - 1;
            if (strcmp(g[k].key, key) == 0) {
                gi = k;
                break;
            }
            h = (h + 1) & 4095u;
        }
        if (gi < 0) {
            if (ng >= maxg) continue;
            gi = ng++;
            memset(&g[gi], 0, sizeof g[gi]);
            g[gi].key = key;
            g[gi].recent = i;
            g[gi].art = r->art;
            gmap[h] = gi + 1;
        }
        if (!g[gi].art[0] && r->art[0]) g[gi].art = r->art;
        g[gi].songs++;
        if (g[gi].plays > 0xffffffffu - r->play_count)
            g[gi].plays = 0xffffffffu;
        else
            g[gi].plays += r->play_count;
        if (kind == NP_CACHED) {
            const char *al = r->album[0] ? r->album : "";
            unsigned sh = (np_str_hash(al) ^ ((unsigned)gi * 2654435761u)) & 4095u;
            int dup = 0;
            while (smap[sh]) {
                int k = smap[sh] - 1;
                if (seen_g[k] == gi && strcmp(seen_a[k], al) == 0) {
                    dup = 1;
                    break;
                }
                sh = (sh + 1) & 4095u;
            }
            if (!dup && seen_n < all->n) {
                seen_g[seen_n] = gi;
                seen_a[seen_n] = al;
                smap[sh] = seen_n + 1;
                ++seen_n;
                g[gi].albums++;
            }
        }
    }
    free(gmap);
    if (smap) free(smap);
    if (seen_g) free(seen_g);
    if (seen_a) free(seen_a);
    return ng;
}

static void np_cache_sort_groups(const np_cache_group_t *g, int ng, unsigned *order) {
    for (int i = 0; i < ng; ++i) order[i] = (unsigned)i;
    np_cache_sort_idx(order, ng, np_cache_grp_cmp, g);
}

static void np_cache_count_sub(char *out, unsigned cap, int albums, int songs, int with_albums) {
    if (!out || !cap) return;
    char a[64], s[64];
    a[0] = 0;
    if (with_albums) m1_fmt(a, sizeof a, TR(albums == 1 ? "%d Album" : "%d Albums"), albums);
    m1_fmt(s, sizeof s, TR(songs == 1 ? "%d song" : "%d songs"), songs);
    if (with_albums)
        snprintf(out, cap, "%s · %s", a, s);
    else
        np_copy(out, cap, s);
}

static int np_cache_match(const ne_row_t *r, const char *artist, const char *album) {
    const char *ar = r->sub[0] ? r->sub : "";
    const char *al = r->album[0] ? r->album : "";
    return (!artist || strcmp(ar, artist) == 0) && (!album || strcmp(al, album) == 0);
}

static void np_cache_collect_songs(const ne_rows_t *all, const char *artist, const char *album, ne_row_t *dst,
                                   int *pos) {
    int n = 0;
    for (int i = 0; i < all->n; ++i)
        if (np_cache_match(&all->v[i], artist, album)) ++n;
    if (n <= 0) return;
    int *map = (int *)calloc((unsigned)n, sizeof *map);
    unsigned *ord = (unsigned *)calloc((unsigned)n, sizeof *ord);
    if (!map || !ord) {
        if (map) free(map);
        if (ord) free(ord);
        return;
    }
    int k = 0;
    for (int i = 0; i < all->n; ++i)
        if (np_cache_match(&all->v[i], artist, album)) {
            map[k] = i;
            ord[k] = (unsigned)k;
            ++k;
        }
    np_cache_row_ctx_t ctx = {all->v, map};
    np_cache_sort_idx(ord, n, np_cache_row_cmp, &ctx);
    for (k = 0; k < n; ++k) dst[(*pos)++] = all->v[map[ord[k]]];
    free(map);
    free(ord);
}

typedef struct {
    const ne_row_t *r;
    const int *rank;
} np_qrow_ctx_t;

static int np_qrow_cmp(unsigned a, unsigned b, const void *ctx) {
    const np_qrow_ctx_t *c = (const np_qrow_ctx_t *)ctx;
    if (c->rank[a] != c->rank[b]) return c->rank[a] < c->rank[b] ? -1 : 1;
    const ne_row_t *ra = &c->r[a], *rb = &c->r[b];
    if (np.cache_sort == NP_CACHE_SORT_PLAYED && ra->play_count != rb->play_count)
        return ra->play_count > rb->play_count ? -1 : 1;
    if (np.cache_sort == NP_CACHE_SORT_AZ) {
        int z = np_cache_name_cmp(ra->title, rb->title);
        if (z) return z;
    }
    return a < b ? -1 : a > b ? 1 : 0;
}

static int np_album_cmp(unsigned a, unsigned b, const void *ctx) {
    const np_cache_group_t *g = (const np_cache_group_t *)ctx;
    if (g[a].rank != g[b].rank) return g[a].rank < g[b].rank ? -1 : 1;
    return np_cache_grp_cmp(a, b, ctx);
}

static unsigned np_pair_hash(const char *a, const char *b) { return (np_str_hash(a) * 16777619u) ^ np_str_hash(b); }

static int np_cache_build_queue(ne_rows_t *out) {
    if (!out) return 0;
    memset(out, 0, sizeof *out);
    if (np.depth < 0 || np.depth >= NP_FRAMES) return 0;
    int kind = np.stack[np.depth].kind;
    if (!np_is_cache_kind(kind) || np.rows.n <= 0) return 0;
    if (kind == NP_CACHED_TRACKS) {
        out->v = (ne_row_t *)calloc((unsigned)np.rows.n, sizeof *out->v);
        if (!out->v) return 0;
        for (int i = 0; i < np.rows.n; ++i) out->v[i] = np.rows.v[i];
        out->n = np.rows.n;
        return out->n;
    }
    ne_rows_t all;
    memset(&all, 0, sizeof all);
    ne_cache_rows(&all);
    if (all.n <= 0) {
        if (all.v) ne_rows_free(&all);
        return 0;
    }
    out->v = (ne_row_t *)calloc((unsigned)all.n, sizeof *out->v);
    if (!out->v) {
        ne_rows_free(&all);
        return 0;
    }
    int pos = 0;
    np_frame_t *f = &np.stack[np.depth];
    np_cache_group_t *albums = (np_cache_group_t *)calloc((unsigned)all.n, sizeof *albums);
    unsigned *aord = (unsigned *)calloc((unsigned)all.n, sizeof *aord);
    int *row_album = (int *)calloc((unsigned)all.n, sizeof *row_album);
    int *row_rank = (int *)calloc((unsigned)all.n, sizeof *row_rank);
    unsigned *ridx = (unsigned *)calloc((unsigned)all.n, sizeof *ridx);
    int *amap = (int *)calloc(4096, sizeof *amap);
    if (!albums || !aord || !row_album || !row_rank || !ridx || !amap) goto done;
    int nrows = 0;
    if (kind == NP_CACHED) {
        np_cache_group_t *ag = (np_cache_group_t *)calloc((unsigned)all.n, sizeof *ag);
        unsigned *ord = (unsigned *)calloc((unsigned)all.n, sizeof *ord);
        int *arank = (int *)calloc(4096, sizeof *arank);
        if (!ag || !ord || !arank) {
            if (ag) free(ag);
            if (ord) free(ord);
            if (arank) free(arank);
            goto done;
        }
        int ng = np_cache_make_groups(&all, NP_CACHED, (const char *)0, ag, all.n);
        np_cache_sort_groups(ag, ng, ord);
        for (int k = 0; k < ng; ++k) {
            const char *key = ag[ord[k]].key;
            unsigned h = np_str_hash(key) & 4095u;
            while (arank[h]) h = (h + 1) & 4095u;
            arank[h] = k + 1;
        }
        int na = 0;
        for (int i = 0; i < all.n; ++i) {
            const ne_row_t *r = &all.v[i];
            const char *ar = r->sub[0] ? r->sub : "";
            const char *al = r->album[0] ? r->album : "";
            unsigned ah = np_str_hash(ar) & 4095u;
            int rank = ng;
            while (arank[ah]) {
                int k = arank[ah] - 1;
                if (strcmp(ag[ord[k]].key, ar) == 0) {
                    rank = k;
                    break;
                }
                ah = (ah + 1) & 4095u;
            }
            unsigned ph = np_pair_hash(ar, al) & 4095u;
            int gi = -1;
            while (amap[ph]) {
                int k = amap[ph] - 1;
                if (strcmp(albums[k].artist, ar) == 0 && strcmp(albums[k].key, al) == 0) {
                    gi = k;
                    break;
                }
                ph = (ph + 1) & 4095u;
            }
            if (gi < 0) {
                if (na >= all.n) continue;
                gi = na++;
                memset(&albums[gi], 0, sizeof albums[gi]);
                albums[gi].key = al;
                albums[gi].artist = ar;
                albums[gi].recent = i;
                albums[gi].art = r->art;
                albums[gi].rank = rank;
                amap[ph] = gi + 1;
            }
            if (!albums[gi].art[0] && r->art[0]) albums[gi].art = r->art;
            albums[gi].songs++;
            if (albums[gi].plays > 0xffffffffu - r->play_count)
                albums[gi].plays = 0xffffffffu;
            else
                albums[gi].plays += r->play_count;
            row_album[i] = gi;
        }
        for (int k = 0; k < na; ++k) aord[k] = (unsigned)k;
        np_cache_sort_idx(aord, na, np_album_cmp, albums);
        int *album_rank = (int *)calloc((unsigned)na, sizeof *album_rank);
        if (!album_rank) {
            free(ag);
            free(ord);
            free(arank);
            goto done;
        }
        for (int k = 0; k < na; ++k) album_rank[aord[k]] = k;
        for (int i = 0; i < all.n; ++i) {
            row_rank[i] = row_album[i] >= 0 ? album_rank[row_album[i]] : na;
            ridx[i] = (unsigned)i;
        }
        nrows = all.n;
        free(album_rank);
        free(ag);
        free(ord);
        free(arank);
    } else {
        int ang = np_cache_make_groups(&all, NP_CACHED_ALBUMS, f->cache_artist, albums, all.n);
        np_cache_sort_groups(albums, ang, aord);
        for (int k = 0; k < ang; ++k) {
            const char *key = albums[aord[k]].key;
            unsigned h = np_str_hash(key) & 4095u;
            while (amap[h]) h = (h + 1) & 4095u;
            amap[h] = k + 1;
        }
        for (int i = 0; i < all.n; ++i) {
            const ne_row_t *r = &all.v[i];
            const char *ar = r->sub[0] ? r->sub : "";
            if (strcmp(ar, f->cache_artist)) continue;
            const char *al = r->album[0] ? r->album : "";
            unsigned h = np_str_hash(al) & 4095u;
            int rank = -1;
            while (amap[h]) {
                int k = amap[h] - 1;
                if (strcmp(albums[aord[k]].key, al) == 0) {
                    rank = k;
                    break;
                }
                h = (h + 1) & 4095u;
            }
            if (rank < 0) continue;
            row_rank[i] = rank;
            ridx[nrows++] = (unsigned)i;
        }
    }
    if (nrows > 1) {
        np_qrow_ctx_t ctx = {all.v, row_rank};
        np_cache_sort_idx(ridx, nrows, np_qrow_cmp, &ctx);
    }
    for (int k = 0; k < nrows; ++k) out->v[pos++] = all.v[ridx[k]];
done:
    if (albums) free(albums);
    if (aord) free(aord);
    if (row_album) free(row_album);
    if (row_rank) free(row_rank);
    if (ridx) free(ridx);
    if (amap) free(amap);
    ne_rows_free(&all);
    out->n = pos;
    return pos;
}

static void np_build_cached_rows(void) {
    np_clear_rows();
    np.like_wait = 0;
    np.nlike_idx = 0;
    np.cache_count = 0;
    if (np.depth < 0 || np.depth >= NP_FRAMES) return;
    int kind = np.stack[np.depth].kind;
    ne_rows_t all;
    memset(&all, 0, sizeof all);
    ne_cache_rows(&all);
    np.cache_count = all.n;
    if (all.n <= 0) {
        if (all.v) ne_rows_free(&all);
        return;
    }
    np_frame_t *f = &np.stack[np.depth];
    if (kind == NP_CACHED_TRACKS) {
        int n = 0;
        for (int i = 0; i < all.n; ++i)
            if (np_cache_match(&all.v[i], f->cache_artist, f->cache_album)) ++n;
        if (n > 0) {
            np.rows.v = (ne_row_t *)calloc((unsigned)n, sizeof *np.rows.v);
            if (np.rows.v) {
                int pos = 0;
                np_cache_collect_songs(&all, f->cache_artist, f->cache_album, np.rows.v, &pos);
                np.rows.n = pos;
            }
        }
    } else {
        np_cache_group_t *g = (np_cache_group_t *)calloc((unsigned)all.n, sizeof *g);
        unsigned *ord = (unsigned *)calloc((unsigned)all.n, sizeof *ord);
        if (g && ord) {
            int ng = np_cache_make_groups(&all, kind, f->cache_artist, g, all.n);
            np_cache_sort_groups(g, ng, ord);
            if (ng > 0) {
                np.rows.v = (ne_row_t *)calloc((unsigned)ng, sizeof *np.rows.v);
                if (np.rows.v) {
                    np.rows.n = ng;
                    for (int k = 0; k < ng; ++k) {
                        const np_cache_group_t *gr = &g[ord[k]];
                        ne_row_t *r = &np.rows.v[k];
                        memset(r, 0, sizeof *r);
                        r->kind = NE_ROW_PLAYLIST;
                        np_copy(r->title, sizeof r->title, gr->key[0] ? gr->key : TR("Unknown"));
                        np_copy(r->album, sizeof r->album, gr->key);
                        if (kind == NP_CACHED) {
                            np_cache_count_sub(r->sub, sizeof r->sub, gr->albums, gr->songs, 1);
                            np_copy(r->art, sizeof r->art, "pod_ic_artists");
                        } else {
                            np_cache_count_sub(r->sub, sizeof r->sub, 0, gr->songs, 0);
                            if (gr->art[0]) np_copy(r->art, sizeof r->art, gr->art);
                        }
                        r->play_count = gr->plays;
                    }
                }
            }
        }
        if (g) free(g);
        if (ord) free(ord);
    }
    if (all.v) ne_rows_free(&all);
}

static void np_build_downloads_rows(void) {
    np_clear_rows();
    ne_dl_rows(&np.rows);
    np.dl_ver = ne_dl_version();
    np.dl_struct_ver = ne_dl_struct_version();
}

static void np_build_l1_rows(int kind) {
    np_clear_rows();
    int n = kind == NP_REC_L1 || kind == NP_POD_L1 || kind == NP_CHART_L1 || kind == NP_ART_L1 ? 2 : 5;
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
        np_copy(r[0].id, sizeof r[0].id, "my_fav");
        np_copy(r[0].title, sizeof r[0].title, TR("Favorites"));
        np_copy(r[0].art, sizeof r[0].art, "pod_ic_fav");
        np_copy(r[1].id, sizeof r[1].id, "my_recent");
        np_copy(r[1].title, sizeof r[1].title, TR("Recently Played"));
        np_copy(r[1].art, sizeof r[1].art, "pod_ic_recent");
        np_copy(r[2].id, sizeof r[2].id, "my_created");
        np_copy(r[2].title, sizeof r[2].title, TR("Created Playlists"));
        np_copy(r[2].art, sizeof r[2].art, "pod_ic_playlists");
        np_copy(r[3].id, sizeof r[3].id, "my_sub");
        np_copy(r[3].title, sizeof r[3].title, TR("Subscribed Playlists"));
        np_copy(r[3].art, sizeof r[3].art, "pod_ic_fav");
        np_copy(r[4].id, sizeof r[4].id, "my_albums");
        np_copy(r[4].title, sizeof r[4].title, TR("Albums"));
        np_copy(r[4].art, sizeof r[4].art, "pod_ic_albums");
    }
    for (int i = 0; i < n; ++i) r[i].kind = NE_ROW_PLAYLIST;
}

static int np_search_scope(int cat) {
    switch (cat) {
    case NP_SCAT_ARTISTS:
        return NE_SCOPE_SEARCH_ARTISTS;
    case NP_SCAT_ALBUMS:
        return NE_SCOPE_SEARCH_ALBUMS;
    case NP_SCAT_PLAYLISTS:
        return NE_SCOPE_SEARCH_PLAYLISTS;
    default:
        return NE_SCOPE_SEARCH;
    }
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

static int np_scope_for_frame(const np_frame_t *f) {
    if (!f) return 0;
    if (f->kind == NP_SEARCH_RESULTS) return np_search_scope(f->search_cat);
    return np_scope_for(f->kind);
}

static const char *np_frame_id(const np_frame_t *f) {
    if (!f) return (const char *)0;
    if (f->kind == NP_PLAYLIST_TRACKS || f->kind == NP_ALBUM_TRACKS || f->kind == NP_POD_PROGRAMS ||
        f->kind == NP_ARTIST_SONGS || f->kind == NP_ARTIST_ALBUMS)
        return f->id;
    if (f->kind == NP_SEARCH_RESULTS) return f->query;
    if (f->kind == NP_MY_CREATED || f->kind == NP_MY_SUBSCRIBED) return np.uid[0] ? np.uid : (const char *)0;
    return (const char *)0;
}

static void np_request_account(void) {
    np.waiting_kind = NE_KIND_ACCOUNT;
    np.req_gen = np.gen;
    np.account_gen = np.gen;
    np.account_pending = 1;
    np.account_deadline = (unsigned)time_now_ms() + NE_PAGE_RETRY_MS;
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

/* Stable printable key for a list frame: kind/scope/id/artist filters and the account uid only for account lists. */
static int np_cache_key_frame(const np_frame_t *f, char *out, unsigned cap) {
    int scope = np_scope_for_frame(f);
    if (!scope) return 0;
    int acct = np_cache_account_kind(f->kind);
    if (acct && !np.uid[0]) return 0;
    const char *id = np_frame_id(f);
    char sid[NE_ID];
    if (f->kind == NP_SEARCH_RESULTS) {
        int cat = f->search_cat >= 0 && f->search_cat < NP_SEARCH_CAT_N ? f->search_cat : NP_SCAT_SONGS;
        snprintf(sid, sizeof sid, "search-%s-%08x", np_search_cat_slugs[cat], m1_fnv(FNV_SEED, f->query));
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

static int np_cache_key(char *out, unsigned cap) {
    if (np.depth < 0 || np.depth >= NP_FRAMES) return 0;
    return np_cache_key_frame(&np.stack[np.depth], out, cap);
}

static void np_note_liked_playlist(const ne_rows_t *rows) {
    if (!rows || !rows->v) return;
    for (int i = 0; i < rows->n; ++i)
        if (rows->v[i].kind == NE_ROW_PLAYLIST && (rows->v[i].flags & NE_ROW_LIKED) && rows->v[i].id[0]) {
            np_copy(np.fav_id, sizeof np.fav_id, rows->v[i].id);
            return;
        }
}

/* The liked playlist row from the cached Created Playlists page 0 (same /api/user/playlist answer and key). */
static int np_fav_from_cache(void) {
    if (!np.uid[0]) return 0;
    np_frame_t f;
    memset(&f, 0, sizeof f);
    f.kind = NP_MY_CREATED;
    f.area = f.type = f.initial = -1;
    char key[NE_LIST_KEY_MAX];
    if (!np_cache_key_frame(&f, key, sizeof key)) return 0;
    ne_list_cache_t lc;
    memset(&lc, 0, sizeof lc);
    if (!ne_list_load(key, &lc)) return 0;
    np_note_liked_playlist(&lc.rows);
    ne_list_free(&lc);
    return np.fav_id[0] != 0;
}

static void np_invalidate_my_albums(void) {
    np_frame_t f;
    memset(&f, 0, sizeof f);
    f.kind = NP_MY_ALBUMS;
    f.area = f.type = f.initial = -1;
    char key[NE_LIST_KEY_MAX];
    if (np_cache_key_frame(&f, key, sizeof key)) ne_list_remove(key);
}

static void np_pick_free(void) {
    free(np.pick_ids);
    np.pick_ids = (char (*)[NE_ID])0;
    np.pick_n = 0;
}

static void np_edit_free(void) {
    free(np.edit_ids);
    np.edit_ids = (char (*)[NE_ID])0;
    np.edit_n = np.edit_pos = np.edit_batch = 0;
    np.edit_failed = np.edit_active = np.edit_add = np.edit_favorites = 0;
    np.edit_pid[0] = np.edit_src_id[0] = 0;
    np.edit_src_kind = np.edit_src_cat = np.edit_src_qlen = 0;
    np.edit_gen = np.edit_at = np.edit_src_qhash = 0;
}

static void np_invalidate_playlist_cache(const char *id) {
    if (!id || !id[0]) return;
    np_frame_t f;
    memset(&f, 0, sizeof f);
    f.kind = NP_PLAYLIST_TRACKS;
    f.area = f.type = f.initial = -1;
    np_copy(f.id, sizeof f.id, id);
    char key[NE_LIST_KEY_MAX];
    if (np_cache_key_frame(&f, key, sizeof key)) ne_list_remove(key);
}

/* Playlist grids show track counts from these cached list pages; an edit makes them stale. */
static void np_invalidate_playlist_lists(void) {
    static const int kinds[3] = {NP_REC_PLAYLISTS, NP_MY_CREATED, NP_MY_SUBSCRIBED};
    for (int i = 0; i < 3; ++i) {
        np_frame_t f;
        memset(&f, 0, sizeof f);
        f.kind = kinds[i];
        f.area = f.type = f.initial = -1;
        char key[NE_LIST_KEY_MAX];
        if (np_cache_key_frame(&f, key, sizeof key)) ne_list_remove(key);
    }
}

static int np_edit_source_current(void) {
    if (np.depth < 0 || np.depth >= NP_FRAMES) return 0;
    const np_frame_t *f = &np.stack[np.depth];
    if (f->kind != np.edit_src_kind || strcmp(f->id, np.edit_src_id)) return 0;
    if (f->kind == NP_SEARCH_RESULTS &&
        (f->search_cat != np.edit_src_cat || (int)strlen(f->query) != np.edit_src_qlen ||
         m1_fnv(FNV_SEED, f->query) != np.edit_src_qhash))
        return 0;
    return 1;
}

static void np_restore_selection(const char (*ids)[NE_ID], int n) {
    int any = 0;
    for (int i = 0; i < np.rows.n && !any; ++i) {
        if (!np_sel_can((void *)0, i)) continue;
        int raw = np_display_raw(i);
        if (raw < 0 || raw >= np.rows.n) continue;
        for (int j = 0; j < n; ++j)
            if (!strcmp(np.rows.v[raw].id, ids[j])) {
                any = 1;
                break;
            }
    }
    if (!any) return;
    np_select_enter(1);
    if (!np.select || !np.sel.bits) return;
    int matched = 0;
    for (int i = 0; i < np.rows.n; ++i) {
        if (!np_sel_can((void *)0, i)) continue;
        int raw = np_display_raw(i);
        if (raw < 0 || raw >= np.rows.n) continue;
        for (int j = 0; j < n; ++j)
            if (!strcmp(np.rows.v[raw].id, ids[j])) {
                if (m1_sel_toggle(&np.sel, i)) ++matched;
                break;
            }
    }
    if (matched)
        np_select_count_changed();
    else
        np_select_enter(0);
}

static void np_edit_finish(void) {
    if (!np.edit_active) return;
    int failed = np.edit_failed, add = np.edit_add, fav = np.edit_favorites, n = np.edit_n;
    char pid[NE_ID];
    np_copy(pid, sizeof pid, np.edit_pid);
    char (*ids)[NE_ID] = np.edit_ids;
    int restore = failed && ids && n > 0 && np_edit_source_current();
    np.edit_ids = (char (*)[NE_ID])0;
    np.edit_active = 0;
    np.edit_n = np.edit_pos = np.edit_batch = 0;
    np.edit_failed = np.edit_add = np.edit_favorites = 0;
    np.edit_pid[0] = np.edit_src_id[0] = 0;
    np.edit_src_kind = np.edit_src_cat = np.edit_src_qlen = 0;
    np.edit_gen = np.edit_at = np.edit_src_qhash = 0;
    if (!add && fav && !failed && ids && n > 0)
        for (int i = 0; i < n; i += NE_BATCH) {
            const char *p[NE_BATCH];
            int k = n - i < NE_BATCH ? n - i : NE_BATCH;
            for (int j = 0; j < k; ++j) p[j] = ids[i + j];
            ne_likes_forget(p, k);
        }
    if (ids) {
        np_invalidate_playlist_cache(pid);
        np_invalidate_playlist_lists();
    }
    int on_page = np.depth >= 0 && np.depth < NP_FRAMES && np.stack[np.depth].kind == NP_PLAYLIST_TRACKS &&
                  !strcmp(np.stack[np.depth].id, pid);
    if (failed)
        pod_toast(TR("Try Again"));
    else
        pod_toast(TR(add ? "Added to Playlist" : "Removed from Playlist"));
    if (on_page && !failed) {
        np.force_refresh = 1;
        np_load(0);
    } else if (restore)
        np_restore_selection(ids, n);
    free(ids);
}

static void np_edit_send_next(void) {
    if (!np.edit_active || np.edit_pos >= np.edit_n) return;
    int batch = np.edit_n - np.edit_pos;
    if (batch > NE_BATCH) batch = NE_BATCH;
    const char *ids[NE_BATCH];
    for (int i = 0; i < batch; ++i) ids[i] = np.edit_ids[np.edit_pos + i];
    unsigned gen = ++np_seq;
    if (!gen) gen = ++np_seq;
    int r = ne_api_playlist_edit(np.edit_pid, np.edit_add, ids, batch, gen);
    if (r != NE_OK) {
        np.edit_failed = 1;
        np_edit_finish();
        return;
    }
    np.edit_gen = gen;
    np.edit_batch = batch;
    np.edit_at = (unsigned)time_now_ms() + NE_PAGE_RETRY_MS;
}

static void np_edit_tick(void) {
    if (!np.edit_active) return;
    for (;;) {
        ne_result_t r;
        if (!ne_api_take_kind(NE_KIND_PLAYLIST_EDIT, &r)) break;
        if (!np.edit_active || r.gen != np.edit_gen) {
            ne_result_free(&r);
            continue;
        }
        np.edit_at = 0;
        if (r.code == NE_OK) {
            np.edit_pos += np.edit_batch;
            np.edit_batch = 0;
            ne_result_free(&r);
            if (np.edit_pos >= np.edit_n) {
                np_edit_finish();
                return;
            }
            np_edit_send_next();
            return;
        }
        np.edit_failed = 1;
        ne_result_free(&r);
        np_edit_finish();
        return;
    }
    if (np.edit_active && np.edit_at && (int)((unsigned)time_now_ms() - np.edit_at) >= 0) {
        ne_api_drop(NE_KIND_PLAYLIST_EDIT, np.edit_gen);
        np.edit_at = 0;
        np.edit_failed = 1;
        np_edit_finish();
    }
}

static void np_edit_start(const char *pid, char (*ids)[NE_ID], int n, int add, int favorites) {
    if (!pid || !pid[0] || !ids || n <= 0 || np.edit_active) {
        free(ids);
        return;
    }
    np_edit_free();
    np.edit_ids = ids;
    np.edit_n = n;
    np.edit_pos = 0;
    np.edit_add = add ? 1 : 0;
    np.edit_favorites = favorites ? 1 : 0;
    np.edit_active = 1;
    np_copy(np.edit_pid, sizeof np.edit_pid, pid);
    if (np.depth >= 0 && np.depth < NP_FRAMES) {
        np_frame_t *src = &np.stack[np.depth];
        np.edit_src_kind = src->kind;
        np.edit_src_cat = src->search_cat;
        np.edit_src_qlen = (int)strlen(src->query);
        np.edit_src_qhash = m1_fnv(FNV_SEED, src->query);
        np_copy(np.edit_src_id, sizeof np.edit_src_id, src->id);
    } else {
        np.edit_src_kind = NP_ROOT;
    }
    np_edit_send_next();
}

static void np_pick_playlists(void) {
    if (np.depth < 0 || np.depth >= NP_FRAMES - 1) {
        np_pick_free();
        return;
    }
    np.stack[np.depth].scroll = np_off();
    ++np.depth;
    np_frame_t *f = &np.stack[np.depth];
    memset(f, 0, sizeof *f);
    f->kind = NP_MY_CREATED;
    f->title_key = 1;
    f->area = f->type = f->initial = -1;
    f->pick = 1;
    np_copy(f->title, sizeof f->title, "Add to Playlist");
    np_load(0);
}

static void np_pick_target(const ne_row_t *row) {
    if (!row || row->kind != NE_ROW_PLAYLIST || !row->id[0] || !np.pick_ids || np.pick_n <= 0) return;
    char pid[NE_ID];
    np_copy(pid, sizeof pid, row->id);
    char (*ids)[NE_ID] = np.pick_ids;
    int n = np.pick_n;
    np.pick_ids = (char (*)[NE_ID])0;
    np.pick_n = 0;
    int off = np.depth > 0 ? np.stack[np.depth - 1].scroll : 0;
    if (np.depth > 0) --np.depth;
    np_load(0);
    int max = np_content_h() - GRID_VIEW_H;
    if (max < 0) max = 0;
    if (off > max) off = max;
    if (off > 0 && np.sv) {
        widget_set_prop_int(np.sv, "yoffset", off);
        np_title_update();
        np.dirty = 1;
    }
    np_edit_start(pid, ids, n, 1, 0);
}

static int np_cache_save(void) {
    if (!np.cache_ok || np.cache_pick) return -1;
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
    if (!np.cache_ok || np.cache_pick) return;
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
    if (np.select) np_select_enter(0);
    np_cache_flush();
    int force = np.force_refresh;
    np.force_refresh = 0;
    np_card_close();
    rowmenu_close(&np.rm);
    rowmenu_close(&np.popup);
    int keep_account = np.account_pending;
    if (np.waiting_kind && np.req_gen && np.waiting_kind != NE_KIND_ACCOUNT) ne_api_drop(np.waiting_kind, np.req_gen);
    ne_api_drop(NE_KIND_ROWS, 0);
    np.gen = ++np_seq;
    if (np.gen == 0) np.gen = ++np_seq;
    np.waiting_kind = 0;
    np.req_gen = 0;
    np.wait_deadline = 0;
    np.loading = 0;
    np.error_key = 0;
    np.press = np.down = np.retry_down = 0;
    np.like_wait = 0;
    np.nlike_idx = 0;
    np.cover_wait = 0;
    if (!keep_account) {
        np.account_pending = 0;
        np.account_deadline = 0;
    }
    np.page_offset = 0;
    np.page_more = 0;
    np.page_loading_more = 0;
    np.page_error = 0;
    np.page_retry_at = 0;
    np.refresh_retry_at = 0;
    np.refreshing = 0;
    np.fav_resolve = 0;
    np.cache_stale = 0;
    np.cache_first_n = 0;
    np.cache_first_more = 0;
    np.cache_ok = 0;
    np.cache_hit = 0;
    np.cache_dirty = 0;
    np.cache_dirty_ms = 0;
    np.cache_key[0] = 0;
    np.filter_down = 0;
    np.search_down = 0;
    np.search_chip_down = 0;
    np.search_chip_drag = 0;
    if (np.sv) widget_set_prop_int(np.sv, "yoffset", 0);
    np_clear_rows();
    np_frame_t *f = &np.stack[np.depth];
    np.cache_pick = f->pick ? 1 : 0;
    if (f->kind == NP_ARTISTS)
        np_art_layout_chips();
    else if (f->kind == NP_SEARCH_RESULTS)
        np_search_layout_chips();
    grid_shape(&np.g, np_art_side(f->kind), np_menu_kind(f->kind) ? 0 : LIST_R, 1);
    np_set_title();
    if (f->kind == NP_ROOT) {
        np_build_root_rows();
        np_update_layout();
        if (np.logged && !np.account_loaded && !np.account_pending) np_request_account();
    } else if (f->kind == NP_REC_L1 || f->kind == NP_POD_L1 || f->kind == NP_MY_L1 || f->kind == NP_CHART_L1 ||
               f->kind == NP_ART_L1) {
        np_build_l1_rows(f->kind);
        np_update_layout();
    } else if (np_is_cache_kind(f->kind)) {
        np_build_cached_rows();
        np_update_layout();
    } else if (f->kind == NP_DOWNLOADS) {
        np_build_downloads_rows();
        np_update_layout();
    } else if (f->kind == NP_SEARCH_RESULTS && !f->query[0]) {
        np_update_layout();
    } else if (f->kind == NP_PLAYLIST_TRACKS && f->favorites && !f->id[0]) {
        if (!np.fav_id[0] && np_fav_from_cache()) {
            np_copy(f->id, sizeof f->id, np.fav_id);
            np_load(0);
            return;
        }
        if (!np.uid[0]) {
            np.loading = 1;
            np.waiting_kind = 0;
            np.req_gen = 0;
            np.wait_deadline = 0;
            np.fav_resolve = 0;
            if (!np.account_pending) np_request_account();
            if (!np.account_pending) np.loading = 0;
        } else {
            np.loading = 1;
            np.waiting_kind = NE_KIND_ROWS;
            np.req_gen = np.gen;
            np.fav_resolve = 1;
            np.wait_deadline = (unsigned)time_now_ms() + NE_PAGE_RETRY_MS;
            int r = ne_api_rows(NE_SCOPE_PLAYLISTS, np.uid, 0, np.gen);
            if (r != NE_OK) {
                np.waiting_kind = 0;
                np.req_gen = 0;
                np.wait_deadline = 0;
                np.fav_resolve = 0;
                np.loading = 0;
                np.error_key = np_err_key(r);
            }
        }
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
                np_filter_rows(&np.rows, f->kind);
                np_note_liked_playlist(&np.rows);
                np.page_offset = lc.offset;
                np.page_more = lc.more;
                np.cache_first_n = lc.first_n;
                np.cache_first_more = lc.first_more;
                np.cache_stale = 1;
                np.loading = 0;
                np.error_key = 0;
            }
        }
        if ((f->kind == NP_MY_CREATED || f->kind == NP_MY_SUBSCRIBED) && np.logged && !np.uid[0]) {
            if (!np.account_pending) np_request_account();
            np.loading = 1;
            np.waiting_kind = 0;
            np.req_gen = 0;
            np.wait_deadline = 0;
        } else if (hit && fresh && !force) {
            np.waiting_kind = 0;
            np.req_gen = 0;
            np.cache_stale = 0;
        } else {
            if (!hit) np.loading = 1;
            np.waiting_kind = NE_KIND_ROWS;
            np.req_gen = np.gen;
            np.wait_deadline = (unsigned)time_now_ms() + NE_PAGE_RETRY_MS;
            int r;
            if (f->kind == NP_ARTISTS)
                r = ne_api_artists(f->area, f->type, f->initial, 0, np.gen);
            else {
                int scope = np_scope_for_frame(f);
                r = ne_api_rows(scope, np_frame_id(f), 0, np.gen);
            }
            if (r != NE_OK) {
                np.waiting_kind = 0;
                np.req_gen = 0;
                np.wait_deadline = 0;
                np.loading = 0;
                if (hit) {
                    np.refreshing = 0;
                    np.error_key = 0;
                    np.cache_stale = 1;
                    np.refresh_retry_at = (unsigned)time_now_ms() + NE_PAGE_RETRY_MS;
                } else
                    np.error_key = np_err_key(r);
            } else if (hit) {
                np.refreshing = 1;
                np.loading = 0;
                np.refresh_retry_at = 0;
            }
        }
        np_update_layout();
    }
    np_order_sync(0);
    if (np_favorites_prune()) np_update_layout();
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
    if (!np.win || !text || !text[0] || np.depth < 0) return;
    np_copy(np.search, sizeof np.search, text);
    int cat = np.search_cat >= 0 && np.search_cat < NP_SEARCH_CAT_N ? np.search_cat : NP_SCAT_ARTISTS;
    np_frame_t *f;
    if (np.stack[np.depth].kind == NP_SEARCH_RESULTS) {
        f = &np.stack[np.depth];
    } else {
        if (np.depth >= NP_FRAMES - 1) return;
        np.stack[np.depth].scroll = np_off();
        ++np.depth;
        f = &np.stack[np.depth];
        memset(f, 0, sizeof *f);
    }
    f->kind = NP_SEARCH_RESULTS;
    f->title_key = 0;
    f->area = f->type = f->initial = -1;
    f->search_cat = cat;
    np_copy(f->title, sizeof f->title, text);
    np_copy(f->query, sizeof f->query, text);
    np_search_chip_reveal(cat);
    np_load(0);
}

static void np_search_clear(void) {
    if (np.depth < 0 || np.depth >= NP_FRAMES) return;
    np_frame_t *f = &np.stack[np.depth];
    if (f->kind != NP_SEARCH_RESULTS) return;
    np.search[0] = 0;
    np.search_cat = f->search_cat;
    f->title_key = 1;
    f->area = f->type = f->initial = -1;
    np_copy(f->title, sizeof f->title, "Search");
    f->query[0] = 0;
    np_load(0);
    np_open_search();
}

static void np_search_cat_cb(int cat) {
    if (cat >= 0 && cat < NP_SEARCH_CAT_N) np.search_cat = cat;
}

static int np_on_sfield(void *ctx, void *e) {
    (void)ctx;
    (void)e;
    if (np.depth >= 0 && np.depth < NP_FRAMES && np.stack[np.depth].kind == NP_SEARCH_RESULTS) np_open_search();
    return RET_OK;
}

static int np_on_sfield_clear(void *ctx, void *e) {
    (void)ctx;
    (void)e;
    np_search_clear();
    return RET_OK;
}

static void np_open_search(void) {
    if (!np.win) return;
    if (keyboard_open(TR("Search"), TR("Search"), np.search[0] ? np.search : (const char *)0, np_search_done,
                      (kb_cancel_fn)0, 0) == 0)
        (void)keyboard_set_categories(np.search_cat, np_search_cat_cb);
}

static void np_open_favorites(void) {
    if (np.depth < 0 || np.depth >= NP_FRAMES - 1) return;
    np.stack[np.depth].scroll = np_off();
    ++np.depth;
    np_frame_t *f = &np.stack[np.depth];
    memset(f, 0, sizeof *f);
    f->kind = NP_PLAYLIST_TRACKS;
    f->title_key = 1;
    f->area = f->type = f->initial = -1;
    f->favorites = 1;
    f->owned = 1;
    np_copy(f->title, sizeof f->title, "Favorites");
    np_copy(f->id, sizeof f->id, np.fav_id);
    np_load(0);
}

static int np_play_display(int start, int shuffle, int cached) {
    int n = np.rows.n;
    if (n <= 0) return -1;
    ne_row_t *q = (ne_row_t *)calloc((unsigned)n, sizeof *q);
    if (!q) return -1;
    for (int i = 0; i < n; ++i) q[i] = np.rows.v[np_display_raw(i)];
    int r = cached ? ne_play_start_cached(q, n, start, shuffle) : ne_play_start(q, n, start, shuffle);
    free(q);
    return r;
}

static int np_activate_row(int r) {
    if (np.select || r < 0 || r >= np.rows.n || np.depth < 0) return 0;
    int raw = np_display_raw(r);
    if (raw < 0 || raw >= np.rows.n) return 0;
    ne_row_t *row = &np.rows.v[raw];
    int kind = np.stack[np.depth].kind;
    if (np.stack[np.depth].pick) {
        np_pick_target(row);
        return 1;
    }
    if (kind == NP_SEARCH_RESULTS) {
        if (row->kind == NE_ROW_PLAYLIST) {
            np_push(NP_PLAYLIST_TRACKS, 0, row->title, row->id);
            np.stack[np.depth].owned = 0;
            return 1;
        }
        if (row->kind == NE_ROW_ALBUM) {
            np_push(NP_ALBUM_TRACKS, 0, row->title, row->id);
            return 1;
        }
        if (row->kind == NE_ROW_ARTIST) {
            np_push(NP_ART_L1, 0, row->title, row->id);
            return 1;
        }
        if (row->kind == NE_ROW_SONG && np_search_songs(kind)) {
            np_play_display(r, 0, 0);
            return 1;
        }
        return 1;
    }
    if (kind == NP_ROOT) {
        if (!strcmp(row->id, "downloads")) {
            np_push(NP_DOWNLOADS, 1, "Downloads", "");
            return 1;
        }
        if (!strcmp(row->id, "cached")) {
            np_push(NP_CACHED, 1, "Cached Songs", "");
            return 1;
        }
        if (!strcmp(row->id, "search")) {
            np_open_search();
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
        if (!strcmp(row->id, "my_fav"))
            np_open_favorites();
        else if (!strcmp(row->id, "my_recent"))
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
        if (kind == NP_REC_PLAYLISTS || kind == NP_MY_CREATED || kind == NP_MY_SUBSCRIBED) {
            np_push(NP_PLAYLIST_TRACKS, 0, row->title, row->id);
            np.stack[np.depth].owned =
                (kind == NP_MY_CREATED || (row->flags & NE_ROW_OWNED)) && !(row->flags & NE_ROW_SUBSCRIBED);
        } else if (kind == NP_MY_ALBUMS || kind == NP_ARTIST_ALBUMS) {
            np_push(NP_ALBUM_TRACKS, 0, row->title, row->id);
            np.stack[np.depth].from_my_albums = kind == NP_MY_ALBUMS;
        } else
            np_push(NP_POD_PROGRAMS, 0, row->title, row->id);
        return 1;
    }
    if (kind == NP_CACHED) {
        if (np.depth >= NP_FRAMES - 1) return 1;
        char key[NE_SUB];
        np_copy(key, sizeof key, row->album);
        np.stack[np.depth].scroll = np_off();
        ++np.depth;
        np_frame_t *f = &np.stack[np.depth];
        memset(f, 0, sizeof *f);
        f->kind = NP_CACHED_ALBUMS;
        f->area = f->type = f->initial = -1;
        np_copy(f->title, sizeof f->title, key[0] ? key : TR("Unknown"));
        np_copy(f->cache_artist, sizeof f->cache_artist, key);
        np_load(0);
        return 1;
    }
    if (kind == NP_CACHED_ALBUMS) {
        if (np.depth >= NP_FRAMES - 1) return 1;
        char artist[NE_SUB], key[NE_SUB];
        np_copy(artist, sizeof artist, np.stack[np.depth].cache_artist);
        np_copy(key, sizeof key, row->album);
        np.stack[np.depth].scroll = np_off();
        ++np.depth;
        np_frame_t *f = &np.stack[np.depth];
        memset(f, 0, sizeof *f);
        f->kind = NP_CACHED_TRACKS;
        f->area = f->type = f->initial = -1;
        np_copy(f->title, sizeof f->title, key[0] ? key : TR("Unknown"));
        np_copy(f->cache_artist, sizeof f->cache_artist, artist);
        np_copy(f->cache_album, sizeof f->cache_album, key);
        np_load(0);
        return 1;
    }
    if (np_is_track_kind(kind)) {
        if (np_is_track_row(row) && kind != NP_DOWNLOADS) {
            np_play_display(r, 0, kind == NP_CACHED_TRACKS);
            return 1;
        }
    }
    return 0;
}

static void np_play_pill(int shuffle) {
    if (np.depth < 0 || np.depth >= NP_FRAMES) return;
    int kind = np.stack[np.depth].kind;
    if (!np_search_songs(kind)) return;
    if (np_is_cache_kind(kind)) {
        ne_rows_t q;
        memset(&q, 0, sizeof q);
        if (!np_cache_build_queue(&q) || q.n <= 0) {
            if (q.v) ne_rows_free(&q);
            return;
        }
        ne_play_start_cached(q.v, q.n, 0, shuffle);
        if (q.v) ne_rows_free(&q);
        return;
    }
    if (!np_is_track_kind(kind) || np.rows.n <= 0) return;
    np_play_display(0, shuffle, 0);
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

/* Drop rows a settled Favorites list no longer has in the account's liked set (unlike from here or Now Playing). */
static int np_favorites_prune(void) {
    if (!np_is_favorites_page() || !ne_likes_ready() || ne_like_pending() != 0 || np.rows.n <= 0) return 0;
    int keep = 0;
    for (int i = 0; i < np.rows.n; ++i) {
        ne_row_t *row = &np.rows.v[i];
        if (np_is_song_row(row) && !np_row_liked(row)) continue;
        if (keep != i) np.rows.v[keep] = *row;
        ++keep;
    }
    if (keep == np.rows.n) return 0;
    np.rows.n = keep;
    rowmenu_close(&np.rm);
    np.press = np.down = 0;
    np.like_wait = 0;
    np.nlike_idx = 0;
    if (np.g.tiles) {
        grid_drop(&np.g);
        grid_placeholder(&np.g);
    }
    np_order_sync(0);
    return 1;
}

static int np_row_star_w(int kind, const ne_row_t *row) {
    if (!row || row->kind != NE_ROW_SONG || !np_is_song_row(row)) return 0;
    if (!(np_is_track_kind(kind) || np_is_api_menu_kind(kind))) return 0;
    if (np_is_favorites_page()) return 0;
    return np_row_liked(row) ? FS_STAR_ROOM : 0;
}

static int np_toggle_like(int r) {
    if (r < 0 || r >= np.rows.n) return -1;
    int raw = np_display_raw(r);
    if (raw < 0 || raw >= np.rows.n) return -1;
    ne_row_t *row = &np.rows.v[raw];
    if (!np_is_song_row(row)) return -1;
    unsigned char rec[REC_SIZE];
    np_like_record(row, rec);
    int v = ne_like_toggle(rec);
    if (v < 0) return -1;
    if (v)
        row->flags |= NP_ROW_LIKED;
    else
        row->flags &= (unsigned char)~NP_ROW_LIKED;
    int found = 0;
    for (int i = 0; i < np.nlike_idx; ++i)
        if (np.like_idx[i] == raw) found = 1;
    if (!found && np.nlike_idx < 8) np.like_idx[np.nlike_idx++] = raw;
    np.like_wait = 20;
    np.dirty = 1;
    return v;
}

static int np_is_cached_page(void) {
    return np.depth >= 0 && np.depth < NP_FRAMES && np_is_cache_kind(np.stack[np.depth].kind);
}

static int np_is_cache_root_page(void) {
    return np.depth >= 0 && np.depth < NP_FRAMES && np.stack[np.depth].kind == NP_CACHED;
}

static int np_is_downloads_page(void) {
    return np.depth >= 0 && np.depth < NP_FRAMES && np.stack[np.depth].kind == NP_DOWNLOADS;
}

static const char *np_dl_err_key(int code) {
    if (code == NE_NOWIFI) return "No Wi-Fi";
    if (code == NE_NOCLOCK) return "Set the date first";
    if (code == NE_NOCERT) return "Certificates missing";
    if (code == NE_AUTH) return "Could not sign in";
    if (code == NE_BLOCKED) return "NetEase requested verification. Import a cookie file.";
    if (code == NE_DL_ERR_SPACE) return "Card is full";
    if (code == NE_DL_ERR_STORAGE || code == NE_DL_ERR_MEM || code == NE_DL_ERR_IO) return "Storage unavailable";
    if (code == NE_DL_ERR_NOTMEDIA) return "Not audio";
    if (code == NE_DL_ERR_PLAY) return "Not available";
    if (code == NE_DL_ERR_NET) return "Download interrupted";
    return "Can't connect";
}

static void np_dl_status(const ne_row_t *row, char *out, unsigned cap) {
    if (!out || !cap) return;
    out[0] = 0;
    if (!row) return;
    int st = ne_dl_state(row->id);
    if (st == NE_DL_ACTIVE) {
        unsigned got = 0, total = 0;
        ne_dl_progress(row->id, &got, &total);
        int pct = 0;
        if (total > 0) {
            if (got >= total)
                pct = 100;
            else {
                unsigned g = got >> 4, t = total >> 4;
                pct = t ? (int)((g * 100u) / t) : 0;
                if (pct > 99) pct = 99;
            }
        }
        snprintf(out, cap, "%s %d%%", TR("Downloading"), pct);
    } else if (st == NE_DL_QUEUED)
        snprintf(out, cap, "%s", TR("Waiting"));
    else if (st == NE_DL_PAUSED)
        snprintf(out, cap, "%s", TR("Paused"));
    else if (st == NE_DL_FAILED)
        snprintf(out, cap, "%s: %s", TR("Failed"), TR(np_dl_err_key(ne_dl_error(row->id))));
    else
        snprintf(out, cap, "%s", row->sub);
}

static void np_dl_toast_add(int added, const ne_row_t *row) {
    if (added > 0) {
        if (added == 1)
            pod_toast(TR("Downloading 1 song"));
        else {
            char buf[64];
            m1_fmt(buf, sizeof buf, TR("Downloading %d songs"), added);
            pod_toast(buf);
        }
    } else if (added == 0) {
        if (ne_dl_count() >= NE_DL_MAX)
            pod_toast(TR("Queue is full"));
        else if (row && (ne_cache_lookup(row->id, (ne_cache_ent_t *)0) || ne_dl_state(row->id)))
            pod_toast(TR("Already downloaded"));
        else if (!row)
            pod_toast(TR("Already downloaded"));
        else
            pod_toast(TR("Queue is full"));
    } else
        pod_toast(TR("Storage unavailable"));
}

static void np_dl_refresh(void) {
    np.dl_ver = ne_dl_version();
    if (np_is_downloads_page()) {
        if (rowmenu_on(&np.rm) && np.rm.open) rowmenu_close(&np.rm);
        np_build_downloads_rows();
        np_update_layout();
        np_update_status();
        np_title_update();
    } else if (np.depth == 0) {
        np_build_root_rows();
        np_update_layout();
        np_update_status();
    }
    np.dirty = 1;
    np_redraw();
}

static void np_dl_toggle(const ne_row_t *row) {
    if (!row) return;
    int st = ne_dl_state(row->id);
    if (st == NE_DL_QUEUED || st == NE_DL_ACTIVE) {
        ne_dl_pause(row->id);
        np_dl_refresh();
    } else if (st == NE_DL_PAUSED || st == NE_DL_FAILED) {
        ne_dl_resume(row->id);
        np_dl_refresh();
    } else {
        ne_row_t copy = *row;
        int added = ne_dl_add(&copy, 1);
        np_dl_toast_add(added, &copy);
        np_dl_refresh();
    }
}

static void np_dl_cancel(const char *id) {
    if (!id || !id[0]) return;
    ne_dl_cancel(id);
    np_dl_refresh();
}

static void np_download_all_rows(void) {
    if (!np.rows.v || np.rows.n <= 0) return;
    if (np.depth >= 0 && np.depth < NP_FRAMES && !np_search_songs(np.stack[np.depth].kind)) return;
    int n = np.rows.n, ordered = 0;
    ne_row_t *q = (ne_row_t *)calloc((unsigned)n, sizeof *q);
    if (q) {
        ordered = 1;
        for (int i = 0; i < n; ++i) q[i] = np.rows.v[np_display_raw(i)];
    } else
        q = np.rows.v;
    int added = ne_dl_add(q, n);
    np_dl_toast_add(added, n == 1 ? &q[0] : (const ne_row_t *)0);
    if (ordered) free(q);
    np_dl_refresh();
}

static void np_remove_cached_row(int r) {
    if (r < 0 || r >= np.rows.n) return;
    r = np_display_raw(r);
    if (r < 0 || r >= np.rows.n) return;
    char id[NE_ID];
    np_copy(id, sizeof id, np.rows.v[r].id);
    if (!ne_cache_remove(id)) {
        pod_toast(TR("Storage unavailable"));
        return;
    }
    np_build_cached_rows();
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

enum {
    NP_RM_PLAY = 0,
    NP_RM_LIKE = 1,
    NP_RM_REMOVE = 2,
    NP_RM_DL = 3,
    NP_RM_DLCANCEL = 4,
    NP_RM_NEXT = 5,
    NP_RM_AFTER = 6,
};

static void np_queue_toast(int r, int after) {
    if (r == UPNEXT_ADDED) {
        pod_toast(TR(after ? "Added to Queue" : "Playing Next"));
        return;
    }
    if (!r || r == UPNEXT_STARTED || r == NE_QUEUE_PENDING) return;
    if (r == NE_QUEUE_NOWIFI) {
        pod_toast(TR("Connect to Wi-Fi first"));
        return;
    }
    if (r == NE_QUEUE_NOCLOCK) {
        pod_toast(TR("Set the date first"));
        return;
    }
    if (r == NE_QUEUE_NOCERT) {
        pod_toast(TR("Certificates missing"));
        return;
    }
    if (r == NE_QUEUE_AUTH) {
        pod_toast(TR("Could not sign in"));
        return;
    }
    if (r == NE_QUEUE_BLOCKED) {
        pod_toast(TR("NetEase requested verification. Import a cookie file."));
        return;
    }
    if (r == NE_QUEUE_FAILED || r == NE_QUEUE_BUSY || r == NE_QUEUE_OFF) {
        pod_toast(TR("Try Again"));
        return;
    }
    rowmenu_upnext_toast(r, after);
}

static void np_on_rowmenu(int row, int act) {
    if (row < 0 || row >= np.rows.n) return;
    int raw = np_display_raw(row);
    if (raw < 0 || raw >= np.rows.n) return;
    ne_row_t copy = np.rows.v[raw];
    if (act == NP_RM_PLAY)
        np_activate_row(row);
    else if (act == NP_RM_LIKE)
        np_toggle_like(row);
    else if (act == NP_RM_REMOVE)
        np_remove_cached_row(row);
    else if (act == NP_RM_DL)
        np_dl_toggle(&copy);
    else if (act == NP_RM_DLCANCEL)
        np_dl_cancel(copy.id);
    else if (act == NP_RM_NEXT || act == NP_RM_AFTER) {
        if (!np_is_song_row(&copy) || np_is_downloads_page()) return;
        int after = act == NP_RM_AFTER ? 1 : 0;
        int qr = ne_queue_add(&copy, 1, after);
        if (qr == NE_QUEUE_PENDING)
            np.qpending = 1;
        else {
            np.qpending = 0;
            np_queue_toast(qr, after);
        }
    }
}

static void np_open_rowmenu(int r) {
    if (np.select) return;
    np_card_close();
    if (r < 0 || r >= np.rows.n || !rowmenu_on(&np.rm)) return;
    int raw = np_display_raw(r);
    if (raw < 0 || raw >= np.rows.n || !np_is_track_row(&np.rows.v[raw])) return;
    ne_row_t *cur = &np.rows.v[raw];
    int liked = np_row_liked(cur);
    int can_queue = ne_queue_refusal() == 0 && np_is_song_row(cur);
    rowmenu_row_t brk = RM_GROUP;
    if (np_is_cached_page()) {
        rowmenu_row_t rows[8];
        int n = 0;
        rows[n++] = (rowmenu_row_t){"Play Now", "rm_ic_pplay", NP_RM_PLAY};
        rows[n++] = (rowmenu_row_t){liked ? "Unlike" : "Like", "rm_ic_fav", NP_RM_LIKE};
        if (can_queue) {
            rows[n++] = brk;
            rows[n++] = (rowmenu_row_t){"Play Next", "rm_ic_next", NP_RM_NEXT};
            rows[n++] = (rowmenu_row_t){"Play After", "rm_ic_after", NP_RM_AFTER};
        }
        rows[n++] = brk;
        rows[n++] = (rowmenu_row_t){"Remove", "pod_ic_remove_red", NP_RM_REMOVE};
        rowmenu_open_rows(&np.rm, r, rows, n, np_on_rowmenu);
        np.dirty = 1;
        return;
    }
    int st = ne_dl_state(cur->id);
    if (np_is_downloads_page()) {
        const char *text = "Download", *icon = "rm_ic_dl";
        if (st == NE_DL_QUEUED || st == NE_DL_ACTIVE) {
            text = "Pause Download";
            icon = "pod_ic_pause";
        } else if (st == NE_DL_PAUSED) {
            text = "Resume Download";
            icon = "pod_ic_play";
        } else if (st == NE_DL_FAILED) {
            text = "Retry";
            icon = "rm_ic_dl";
        }
        rowmenu_row_t rows[2] = {
            {text, icon, NP_RM_DL},
            {"Cancel Download", "rm_ic_cxdl", NP_RM_DLCANCEL},
        };
        rowmenu_open_rows(&np.rm, r, rows, 2, np_on_rowmenu);
        np.dirty = 1;
        return;
    }
    rowmenu_row_t rows[8];
    int n = 0;
    rows[n++] = (rowmenu_row_t){"Play Now", "rm_ic_pplay", NP_RM_PLAY};
    rows[n++] = (rowmenu_row_t){liked ? "Unlike" : "Like", "rm_ic_fav", NP_RM_LIKE};
    if (can_queue) {
        rows[n++] = brk;
        rows[n++] = (rowmenu_row_t){"Play Next", "rm_ic_next", NP_RM_NEXT};
        rows[n++] = (rowmenu_row_t){"Play After", "rm_ic_after", NP_RM_AFTER};
    }
    rows[n++] = brk;
    const char *text = "Download", *icon = "rm_ic_dl";
    int downloading = 0;
    if (st == NE_DL_QUEUED || st == NE_DL_ACTIVE) {
        text = "Pause Download";
        icon = "pod_ic_pause";
        downloading = 1;
    } else if (st == NE_DL_PAUSED) {
        text = "Resume Download";
        icon = "pod_ic_play";
        downloading = 1;
    } else if (st == NE_DL_FAILED) {
        text = "Retry";
        icon = "rm_ic_dl";
        downloading = 1;
    }
    rows[n++] = (rowmenu_row_t){text, icon, NP_RM_DL};
    if (downloading) rows[n++] = (rowmenu_row_t){"Cancel Download", "rm_ic_cxdl", NP_RM_DLCANCEL};
    rowmenu_open_rows(&np.rm, r, rows, n, np_on_rowmenu);
    np.dirty = 1;
}

static int np_is_addable_album_page(void) {
    if (!np.logged || np.depth < 0 || np.depth >= NP_FRAMES) return 0;
    np_frame_t *f = &np.stack[np.depth];
    return f->kind == NP_ALBUM_TRACKS && !f->from_my_albums && f->id[0];
}

static void np_add_album(void) {
    if (!np_is_addable_album_page() || np.album_sub_pending) return;
    unsigned gen = ++np_seq;
    if (!gen) gen = ++np_seq;
    int r = ne_api_album_sub(np.stack[np.depth].id, gen);
    if (r != NE_OK) {
        pod_toast(TR(np_err_key(r)));
        return;
    }
    np.album_sub_pending = 1;
    np.album_sub_gen = gen;
    np.album_sub_at = (unsigned)time_now_ms() + NE_PAGE_RETRY_MS;
}

static int np_is_my_album_page(void) {
    if (!np.logged || np.depth < 0 || np.depth >= NP_FRAMES) return 0;
    np_frame_t *f = &np.stack[np.depth];
    return f->kind == NP_ALBUM_TRACKS && f->from_my_albums && f->id[0];
}

static void np_remove_album(void) {
    if (!np_is_my_album_page() || np.album_unsub_pending) return;
    if (!pod_confirm(TR("Remove this album from My Albums?"))) return;
    unsigned gen = ++np_seq;
    if (!gen) gen = ++np_seq;
    int r = ne_api_album_unsub(np.stack[np.depth].id, gen);
    if (r != NE_OK) {
        pod_toast(TR(np_err_key(r)));
        return;
    }
    np.album_unsub_pending = 1;
    np.album_unsub_gen = gen;
    np.album_unsub_at = (unsigned)time_now_ms() + NE_PAGE_RETRY_MS;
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
    else if (act == 4)
        np_download_all_rows();
    else if (act >= 7 && act <= 9)
        np_cache_sort_pick(act - 7);
    else if (act == 10) {
        rowmenu_close(&np.popup);
        np_select_enter(1);
    }
}

static void np_open_popup(void) {
    if (np.select) return;
    np_card_close();
    if (!rowmenu_on(&np.popup)) return;
    if (np_is_cached_page()) {
        const char *t0 = np.cache_sort == 0 ? "sg_tick" : "";
        const char *t1 = np.cache_sort == 1 ? "sg_tick" : "";
        const char *t2 = np.cache_sort == 2 ? "sg_tick" : "";
        if (np_is_cache_root_page() && np.cache_count > 0) {
            rowmenu_row_t rows[7] = {
                {"Settings", "pod_ic_vssettings", 2},
                RM_GROUP,
                {"Clear All", "pod_ic_remove_red", 3},
                RM_GROUP,
                {"Recent", t0, 7},
                {"Most Played", t1, 8},
                {"A–Z", t2, 9},
            };
            rowmenu_open_rows(&np.popup, 0, rows, 7, np_on_popup);
        } else {
            rowmenu_row_t rows[5] = {
                {"Settings", "pod_ic_vssettings", 2},
                RM_GROUP,
                {"Recent", t0, 7},
                {"Most Played", t1, 8},
                {"A–Z", t2, 9},
            };
            rowmenu_open_rows(&np.popup, 0, rows, 5, np_on_popup);
        }
        return;
    }
    if (np.logged) {
        int kind = np.depth >= 0 && np.depth < NP_FRAMES ? np.stack[np.depth].kind : NP_ROOT;
        int can_dl = np_is_track_kind(kind) && np_search_songs(kind) && kind != NP_CACHED && kind != NP_DOWNLOADS &&
                     np.rows.n > 0;
        int can_sel = np_list_group(kind) < 0 && np_select_available(kind);
        rowmenu_row_t rows[5];
        int n = 0;
        rows[n++] = (rowmenu_row_t){"Account", "pod_ic_vsserver", 0};
        rows[n++] = (rowmenu_row_t){"Refresh Data", "pod_ic_vsrefresh", 1};
        rows[n++] = (rowmenu_row_t){"Settings", "pod_ic_vssettings", 2};
        if (can_sel) rows[n++] = (rowmenu_row_t){"Select", "pod_ic_vsselect", 10};
        if (can_dl) rows[n++] = (rowmenu_row_t){"Download", "rm_ic_dl", 4};
        rowmenu_open_rows(&np.popup, 0, rows, n, np_on_popup);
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
    if (np.depth >= 0 && np.depth < NP_FRAMES && np_is_cache_kind(np.stack[np.depth].kind))
        return ne_cached_cover_get(row->art, path, cap);
    return ne_cover_get(row->art, 0, path, cap);
}

static void np_prep_tile(grid_tile_t *t, int r) {
    if (!t || r < 0 || r >= np.rows.n) return;
    int raw = np_display_raw(r);
    if (raw < 0 || raw >= np.rows.n) return;
    ne_row_t *row = &np.rows.v[raw];
    grid_set(t, row->title, np_row_two_lines(np.stack[np.depth].kind) ? row->sub : "", 0);
    t->load = 0;
    if (np.depth >= 0 && np.depth < NP_FRAMES && np.stack[np.depth].kind == NP_DOWNLOADS) {
        grid_art_res(&np.g, t, "pod_ic_netease");
        return;
    }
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
        if (c == 0 || c == -2) {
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

static void np_copy_text(char *d, unsigned cap, const char *s) {
    unsigned n = 0;
    if (!cap) return;
    if (!s) s = "";
    while (s[n] && n + 1 < cap) d[n] = s[n], ++n;
    d[n] = 0;
}
/* A Grid cell's text and cover state: the title, the playlist's localized track count (or its existing sub), the album's
 * existing sub. Paint only sets this up and queues the cover fetch; np_grid_cover_tick decodes one tile per tick. */
static void np_prep_gtile(grid_tile_t *t, int a) {
    if (!t || a < 0 || a >= np.rows.n || np.depth < 0 || np.depth >= NP_FRAMES) return;
    int raw = np_display_raw(a);
    if (raw < 0 || raw >= np.rows.n) return;
    ne_row_t *row = &np.rows.v[raw];
    int group = np_list_group(np.stack[np.depth].kind);
    char sub[NE_SUB];
    if (group == NP_LIST_PLAYLIST && row->track_count > 0)
        m1_fmt(sub, sizeof sub, TR(row->track_count == 1 ? "%d track" : "%d tracks"), (int)row->track_count);
    else
        np_copy_text(sub, sizeof sub, row->sub);
    grid_set(t, row->title, sub, 0);
    t->load = 0;
    t->art = 0;
    if (row->art[0]) {
        t->load = 1;
        np.cover_wait = 2;
    }
}
static grid_tile_t *np_gtile_of(void *ctx, int a) {
    (void)ctx;
    if (!np.gg.tiles) return (grid_tile_t *)0;
    int fresh = 0;
    grid_tile_t *t = grid_tile(&np.gg, a, np.gt_lo, np.gt_hi, &fresh);
    if (t && fresh) np_prep_gtile(t, a);
    return t;
}
static void np_grid_cover_tick(void) {
    if (!np.gg.tiles) return;
    int off = np_off(), origin = np_grid_origin(), n = np.rows.n;
    if (n <= 0) return;
    int rows = (n + GRID_COLS - 1) / GRID_COLS;
    int r0 = off <= origin ? 0 : (off - origin) / GRID_PITCH;
    int r1 = off + GRID_VIEW_H - 1 < origin ? -1 : (off + GRID_VIEW_H - 1 - origin) / GRID_PITCH;
    if (r0 < 0) r0 = 0;
    if (r1 >= rows) r1 = rows - 1;
    int lo = r0 > 0 ? (r0 - 1) * GRID_COLS : 0, hi = (r1 + 3) * GRID_COLS - 1;
    if (hi > n - 1) hi = n - 1;
    for (int i = 0; i < np.gg.n; ++i) {
        grid_tile_t *t = &np.gg.tiles[i];
        if (!t->album || !t->load) continue;
        int r = t->album - 1;
        if (r < lo || r > hi) continue; /* off-screen tiles wait until they return to the window */
        int raw = np_display_raw(r);
        if (r < 0 || r >= np.rows.n || raw < 0 || raw >= np.rows.n) {
            t->load = 0;
            continue;
        }
        ne_row_t *row = &np.rows.v[raw];
        if (!row->art[0]) {
            t->load = 0;
            continue;
        }
        if (np_is_icon(row->art)) {
            grid_art_res(&np.gg, t, row->art);
            t->load = 0;
            np.dirty = 1;
            np.cover_wait = 2;
            return;
        }
        char path[96];
        int c = np_cover_path(row, path, sizeof path);
        if (c == 1) {
            char url[112];
            snprintf(url, sizeof url, "file://%s", path);
            grid_art_url(&np.gg, t, url);
            t->load = 0;
            np.dirty = 1;
            np.cover_wait = 2;
            return;
        }
        if (c == 0 || c == -2) {
            np.cover_wait = 2;
            continue;
        }
        grid_art_res(&np.gg, t, "pod_ic_netease");
        t->load = 0;
        np.dirty = 1;
        np.cover_wait = 2;
        return;
    }
}

static void np_cover_tick(void) {
    if (np_is_grid_active()) {
        np_grid_cover_tick();
        return;
    }
    for (int i = 0; i < np.g.n && np.g.tiles; ++i) {
        grid_tile_t *t = &np.g.tiles[i];
        if (!t->album || !t->load) continue;
        int r = t->album - 1;
        if (r < 0 || r >= np.rows.n) {
            t->load = 0;
            continue;
        }
        int raw = np_display_raw(r);
        if (raw < 0 || raw >= np.rows.n) {
            t->load = 0;
            continue;
        }
        ne_row_t *row = &np.rows.v[raw];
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
            if (c == -2) {
                t->load = 1;
                np.cover_wait = 2;
            } else {
                grid_art_res(&np.g, t, "pod_ic_netease");
                t->load = 0;
                np.dirty = 1;
            }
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

static void np_paint_search_header(void *canvas, int selected) {
    void *off_style = np.st_schip ? np.st_schip : (np.st_chip_on ? np.st_chip_on : np.st_badge);
    void *on_style = np.st_schip_on ? np.st_schip_on : off_style;
    np_search_layout_ensure();
    np_fill(canvas, 0, 0, NP_W, np_search_header_h(), 0xff000000u);
    for (int i = 0; i < NP_SEARCH_CAT_N; ++i) {
        int x = np.search_cat_x[i] - np.search_chip_sx, w = np.search_cat_w[i];
        if (x + w <= 0 || x >= NP_W) continue;
        m1_capsule(canvas, GRID_VIEW_H, x, NP_SEARCH_CHIP_Y, w, NP_SEARCH_CHIP_H, NP_SEARCH_CHIP_R,
                   i == selected ? NP_SEARCH_CHIP_ON : NP_SEARCH_CHIP_BG);
    }
    widget_prepare_text_style(on_style, canvas);
    for (int i = 0; i < NP_SEARCH_CAT_N; ++i) {
        if (i != selected) continue;
        int x = np.search_cat_x[i] - np.search_chip_sx;
        np_wide_text(canvas, on_style, TR(np_search_cat_keys[i]), x, NP_SEARCH_CHIP_Y, np.search_cat_w[i],
                     NP_SEARCH_CHIP_H);
    }
    widget_prepare_text_style(off_style, canvas);
    for (int i = 0; i < NP_SEARCH_CAT_N; ++i) {
        if (i == selected) continue;
        int x = np.search_cat_x[i] - np.search_chip_sx;
        np_wide_text(canvas, off_style, TR(np_search_cat_keys[i]), x, NP_SEARCH_CHIP_Y, np.search_cat_w[i],
                     NP_SEARCH_CHIP_H);
    }
    np_fill(canvas, 0, NP_SEARCH_SEP_Y, NP_W, 1, NP_SEARCH_SEP_BG);
}

/* The search category index at content-view coordinates, or -1; the chips stay fixed under the search field. */
static int np_search_chip_at(int x, int y) {
    np_search_layout_ensure();
    int sy = y - np_off();
    if (sy < NP_SEARCH_CHIPS_Y || sy >= NP_SEARCH_CHIPS_Y + NP_SEARCH_CHIPS_H) return -1;
    for (int i = 0; i < NP_SEARCH_CAT_N; ++i) {
        int cx = np.search_cat_x[i] - np.search_chip_sx;
        if (x >= cx && x < cx + np.search_cat_w[i]) return i;
    }
    return -1;
}

static void np_paint_grid(void *canvas, int off) {
    int n = np.rows.n;
    if (n <= 0 || !np_grid_ensure()) return;
    int origin = np_grid_origin(), rows = (n + GRID_COLS - 1) / GRID_COLS;
    int r0 = off <= origin ? 0 : (off - origin) / GRID_PITCH;
    int r1 = off + GRID_VIEW_H - 1 < origin ? -1 : (off + GRID_VIEW_H - 1 - origin) / GRID_PITCH;
    if (r0 < 0) r0 = 0;
    if (r1 >= rows) r1 = rows - 1;
    if (r1 < r0) return;
    np.gt_lo = r0 > 0 ? (r0 - 1) * GRID_COLS : 0;
    np.gt_hi = (r1 + 3) * GRID_COLS - 1;
    if (np.gt_hi > n - 1) np.gt_hi = n - 1;
    int first = r0 * GRID_COLS, last = (r1 + 1) * GRID_COLS;
    if (last > n) last = n;
    grid_paint(canvas, &np.gg, first, last, origin - off, GRID_VIEW_H, np_gtile_of, (void *)0);
    for (int i = 0; i < np.gg.n; ++i)
        if (np.gg.tiles[i].album && np.gg.tiles[i].load) {
            int a = np.gg.tiles[i].album - 1;
            if (a >= np.gt_lo && a <= np.gt_hi) {
                np.cover_wait = 2;
                break;
            }
        }
}

static void np_paint(void *canvas, int off) {
    int kind = np.depth >= 0 ? np.stack[np.depth].kind : NP_ROOT;
    int top = np_rows_top(kind), h = np_row_h(kind), n = np.rows.n, side = np_art_side(kind), ix = np_art_x(kind);
    int grid = np_is_grid_kind(kind), group = np_list_group(kind);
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
    if (grid) {
        np_paint_grid(canvas, off);
    } else {
        int r0 = 0, r1 = -1, inset = 0;
        if (n > 0) {
            if (group >= 0) {
                np_az_sync_geom(kind);
                az_span(&np.az, &r0, &r1);
                inset = az_inset(&np.az);
            } else {
                r0 = (off - top) / h;
                if (r0 < 0) r0 = 0;
                r1 = (off + GRID_VIEW_H - top) / h;
                if (r1 >= n) r1 = n - 1;
                if (r1 < r0) r1 = r0 - 1;
            }
        }
        int shift = np.select ? SG_SEL_COL : 0, tx = NP_TEXT_X + shift, ixr = ix + shift;
        for (int r = r0; r <= r1; ++r) {
            int y = (group >= 0 ? az_row_y(&np.az, r) : top + r * h) - off, fresh = 0;
            int raw = np_display_raw(r);
            if (raw < 0 || raw >= np.rows.n) continue;
            ne_row_t *row = &np.rows.v[raw];
            grid_tile_t *t = np_tile(r, r0, r1, &fresh);
            if (!t) continue;
            if (np.press == r + 1 && !np.select) np_fill(canvas, 0, y, NP_W, h - 1, LIST_PRESS);
            m1_sel_paint(&np.sel, canvas, r, y, h, NP_W, SG_MARK_X, GRID_VIEW_H);
            grid_blit(canvas, &np.g, t, ixr, y + (h - side) / 2, GRID_VIEW_H);
            int track = np_is_track_row(row) && np_is_track_kind(kind);
            int menu = !track && np_is_track_kind(kind);
            (void)menu;
            if (!np_is_track_kind(kind) || !np_is_track_row(row)) {
                if (np.chev)
                    grid_blit_from(canvas, np.chev, 0, 0, POD_CHEV_W, POD_CHEV_H, LIST_CHEV_X - inset,
                                   y + (h - POD_CHEV_H) / 2, GRID_VIEW_H);
            } else if (!np.select && rowmenu_on(&np.rm)) {
                rowmenu_paint(canvas, &np.rm, RM_MORE_RIGHT - inset, 0, y, h, GRID_VIEW_H);
            }
            np_fill(canvas, tx, y + h - 1, (np_is_track_kind(kind) ? NP_TEXT_END : LIST_HAIR_END) - inset - tx, 1,
                    LIST_HAIR);
            int right = np_is_track_kind(kind) && np_is_track_row(row)
                            ? (np.select            ? NP_TEXT_END - inset
                               : rowmenu_on(&np.rm) ? rowmenu_text_end(RM_MORE_RIGHT - inset, 0)
                                                    : NP_TEXT_END - inset)
                            : (LIST_CHEV_X - 10 - inset);
            int badges = 0;
            if (np_is_track_kind(kind) && np_is_song_row(row)) {
                if (row->flags & NE_BADGE_VIP) badges += 30;
                if (row->flags & NE_BADGE_TRIAL) badges += 42;
            }
            int text_r = right - (badges ? badges + 4 : 0);
            int fw = np_row_star_w(kind, row);
            if (t->favw != fw) {
                grid_set(t, row->title, np_row_two_lines(kind) ? row->sub : "", 0);
                t->fit = 0;
                t->favw = fw;
            }
            if (track || (np_is_song_row(row) && np_is_track_kind(kind))) {
                widget_prepare_text_style(np.st_title, canvas);
                grid_text(canvas, t, 0, tx, y + LIST_TITLE_Y, text_r - tx - fw, LIST_TITLE_H, 0);
                if (fw) fs_star_after(canvas, np.win, t, tx, y + LIST_TITLE_Y, LIST_TITLE_H, GRID_VIEW_H);
                widget_prepare_text_style(np.st_sub, canvas);
                if (kind == NP_DOWNLOADS) {
                    char sub[160];
                    np_dl_status(row, sub, sizeof sub);
                    np_wide_text(canvas, np.st_sub, sub, tx, y + LIST_SUB_Y, text_r - tx, LIST_SUB_H);
                } else
                    grid_text(canvas, t, 1, tx, y + LIST_SUB_Y, text_r - tx, LIST_SUB_H, 0);
            } else if (np_row_two_lines(kind)) {
                widget_prepare_text_style(np.st_title, canvas);
                grid_text(canvas, t, 0, tx, y + LIST_TITLE_Y, text_r - tx - fw, LIST_TITLE_H, 0);
                if (fw) fs_star_after(canvas, np.win, t, tx, y + LIST_TITLE_Y, LIST_TITLE_H, GRID_VIEW_H);
                widget_prepare_text_style(np.st_sub, canvas);
                grid_text(canvas, t, 1, tx, y + LIST_SUB_Y, text_r - tx, LIST_SUB_H, 0);
            } else {
                widget_prepare_text_style(np.st_title, canvas);
                grid_text(canvas, t, 0, tx, y + (h - LIST_TITLE_H) / 2, text_r - tx - fw, LIST_TITLE_H, 0);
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
    }
    int end_y = np_rows_end(kind);
    if (kind == NP_CACHED && np.cache_count > 0) {
        char count[48], size[32], line[96];
        unsigned long long total = ne_cache_total();
        m1_fmt(count, sizeof count, TR(np.cache_count == 1 ? "%d song" : "%d songs"), np.cache_count);
        m1_fmt(size, sizeof size, TR("%d MB"), (int)((total + 1048575ull) >> 20));
        snprintf(line, sizeof line, "%s · %s", count, size);
        widget_prepare_text_style(np.st_sub, canvas);
        np_wide_text(canvas, np.st_sub, line, x, end_y + 4 - off, 260, 20);
    }
    if (np.rows.truncated && n > 0) {
        widget_prepare_text_style(np.st_sub, canvas);
        np_wide_text(canvas, np.st_sub,
                     TR(np_is_chart_list_kind(kind) ? "Showing first 1000 charts" : "Showing first 1000 tracks"), x,
                     end_y + 4 - off, 260, 20);
    }
    if (np_paged_kind(kind) && (np.page_loading_more || np.page_error)) {
        widget_prepare_text_style(np.st_sub, canvas);
        np_wide_text(canvas, np.st_sub, TR(np.page_loading_more ? "Loading…" : np_err_key(np.page_error)), x,
                     end_y + 4 + (np.rows.truncated ? 24 : 0) - off, 260, 20);
    }
    if (kind == NP_SEARCH_RESULTS && np.depth >= 0 && np.depth < NP_FRAMES)
        np_paint_search_header(canvas, np.stack[np.depth].search_cat);
    if (!grid && np.az.nsec) az_paint_heads(&np.az, canvas);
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
    if (np_is_grid_kind(kind)) return np.rows.n > 0 ? grid_cell_at(pt[0], pt[1], np_grid_origin(), np.rows.n) : -1;
    if (np_list_group(kind) >= 0) {
        np_az_sync_geom(kind);
        if (az_pin_hit(&np.az, pt[1])) return -1;
        return az_at(&np.az, pt[1]);
    }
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

static void np_search_chip_reveal(int cat) {
    if (cat < 0 || cat >= NP_SEARCH_CAT_N) return;
    np_search_layout_ensure();
    int max = np.search_chip_end > NP_W ? np.search_chip_end - NP_W : 0;
    int sx = np.search_chip_sx;
    if (np.search_cat_x[cat] - sx < NP_SEARCH_CHIP_X)
        sx = np.search_cat_x[cat] - NP_SEARCH_CHIP_X;
    else if (np.search_cat_x[cat] + np.search_cat_w[cat] - sx > NP_W - NP_SEARCH_CHIP_X)
        sx = np.search_cat_x[cat] + np.search_cat_w[cat] - (NP_W - NP_SEARCH_CHIP_X);
    if (sx < 0) sx = 0;
    if (sx > max) sx = max;
    np.search_chip_sx = sx;
}

static void np_search_cat_pick(int cat) {
    if (np.depth < 0 || np.depth >= NP_FRAMES) return;
    np_frame_t *f = &np.stack[np.depth];
    if (f->kind != NP_SEARCH_RESULTS || cat < 0 || cat >= NP_SEARCH_CAT_N || f->search_cat == cat) return;
    f->search_cat = cat;
    np.search_cat = cat;
    np_search_chip_reveal(cat);
    np_load(0);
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

static void np_cache_sort_pick(int value) {
    if (value < 0 || value >= NP_CACHE_SORT_N || np.cache_sort == value) return;
    np.cache_sort = value;
    if (np.sv) widget_set_prop_int(np.sv, "yoffset", 0);
    np_build_cached_rows();
    grid_placeholder(&np.g);
    np_update_layout();
    np_update_status();
    np_title_update();
    np.dirty = 1;
    np_redraw();
}

static int np_on_down(void *ctx, void *e) {
    (void)ctx;
    np.down = 0;
    np.retry_down = 0;
    np.filter_down = 0;
    np.search_down = 0;
    np.search_chip_down = 0;
    np.search_chip_drag = 0;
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
    if (np.depth >= 0 && np.depth < NP_FRAMES && np.stack[np.depth].kind == NP_SEARCH_RESULTS) {
        int pt[2];
        grid_ev_local(np.view, e, pt);
        int sy = pt[1] - np_off();
        if (sy >= NP_SEARCH_CHIPS_Y && sy < NP_SEARCH_CHIPS_Y + NP_SEARCH_CHIPS_H) {
            np.search_chip_down = 1;
            np.search_chip_drag = 0;
            np.search_chip_dx = pt[0];
            np.search_chip_sx0 = np.search_chip_sx;
            return RET_OK;
        }
    }
    int r = np_row_at(e);
    if (r >= 0) {
        np.down = r + 1;
        m1_tap_at(&np.tap, e);
        if (!np.select) grid_set_press(&np.press, r + 1, np.sv);
    }
    return RET_OK;
}

static int np_on_move(void *ctx, void *e) {
    (void)ctx;
    if (!e || !np.view || np.depth < 0 || np.depth >= NP_FRAMES || np.stack[np.depth].kind != NP_SEARCH_RESULTS ||
        !np.search_chip_down)
        return RET_OK;
    int pt[2];
    grid_ev_local(np.view, e, pt);
    int dx = pt[0] - np.search_chip_dx;
    if (!np.search_chip_drag && (dx >= 6 || dx <= -6)) np.search_chip_drag = 1;
    if (np.search_chip_drag) {
        int max = np.search_chip_end > NP_W ? np.search_chip_end - NP_W : 0;
        int sx = np.search_chip_sx0 - dx;
        if (sx < 0) sx = 0;
        if (sx > max) sx = max;
        if (sx != np.search_chip_sx) {
            np.search_chip_sx = sx;
            np.dirty = 1;
            np_redraw();
        }
    }
    return RET_OK;
}

static int np_on_up(void *ctx, void *e) {
    (void)ctx;
    int r = np.down - 1, retry = np.retry_down, fdown = np.filter_down, sdown = np.search_down,
        cdown = np.search_chip_down, cdrag = np.search_chip_drag;
    grid_press_end(&np.down, &np.press, np.sv);
    np.retry_down = 0;
    np.filter_down = 0;
    np.search_down = 0;
    np.search_chip_down = 0;
    np.search_chip_drag = 0;
    if (!e || !np.view) return RET_OK;
    if (cdown) {
        if (!cdrag) {
            int pt[2];
            grid_ev_local(np.view, e, pt);
            int cat = np_search_chip_at(pt[0], pt[1]);
            if (cat >= 0) np_search_cat_pick(cat);
        }
        return RET_OK;
    }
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
    if (sdown) {
        if (m1_tap_near(&np.tap, e)) {
            int pt[2];
            grid_ev_local(np.view, e, pt);
            int cat = np_search_chip_at(pt[0], pt[1]);
            if (cat == sdown - 1) np_search_cat_pick(cat);
        }
        return RET_OK;
    }
    if (r < 0) return RET_OK;
    if (m1_tap_near(&np.tap, e) && np_row_at(e) == r) {
        if (np.select) {
            np_select_toggle(r);
            return RET_OK;
        }
        int kind = np.stack[np.depth].kind;
        int raw = np_display_raw(r);
        if (raw < 0 || raw >= np.rows.n) raw = r;
        if (np_is_track_kind(kind) && np_is_track_row(&np.rows.v[raw])) {
            int pt[2];
            grid_ev_local(np.view, e, pt);
            int inset = np_list_group(kind) >= 0 ? az_inset(&np.az) : 0;
            if (rowmenu_on(&np.rm) && pt[0] >= rowmenu_zone_x(RM_MORE_RIGHT - inset)) {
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
    np.search_down = 0;
    np.search_chip_down = 0;
    np.search_chip_drag = 0;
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

static int np_on_select(void *ctx, void *e) {
    (void)ctx;
    (void)e;
    np_select_enter(1);
    return RET_OK;
}

static int np_on_more(void *ctx, void *e) {
    (void)ctx;
    (void)e;
    if (!np.win || np.select) return RET_OK;
    int kind = np.depth >= 0 && np.depth < NP_FRAMES ? np.stack[np.depth].kind : NP_ROOT;
    if (np_list_group(kind) >= 0) {
        if (np.vs.on)
            np_card_close();
        else
            np_card_open();
    } else
        np_open_popup();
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
    if (np.select) {
        np_select_enter(0);
        return RET_OK;
    }
    if (np.vs.card && np.vs.on) {
        np_card_close();
        return RET_OK;
    }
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
    if (np.stack[np.depth].pick) np_pick_free();
    --np.depth;
    int off = np.stack[np.depth].scroll;
    np_load(0);
    int max = np_content_h() - GRID_VIEW_H;
    if (max < 0) max = 0;
    if (off > max) off = max;
    if (off > 0 && np.sv) {
        widget_set_prop_int(np.sv, "yoffset", off);
        np_title_update();
        np.dirty = 1;
        np_redraw();
    }
    return RET_OK;
}

static void np_session_reset(int clear) {
    np_view_reset();
    np.qpending = 0;
    ne_queue_cancel();
    np_pick_free();
    if (np.edit_active) ne_api_drop(NE_KIND_PLAYLIST_EDIT, np.edit_gen);
    np_edit_free();
    if (clear) {
        np.cache_dirty = 0;
        np.cache_ok = 0;
        np.cache_pick = 0;
        np.cache_key[0] = 0;
        ne_list_clear();
        ne_dl_clear();
    }
    if (np.album_sub_pending) ne_api_drop(NE_KIND_ALBUM_SUB, np.album_sub_gen);
    np.album_sub_pending = 0;
    np.album_sub_gen = 0;
    if (np.album_unsub_pending) ne_api_drop(NE_KIND_ALBUM_UNSUB, np.album_unsub_gen);
    np.album_unsub_pending = 0;
    np.album_unsub_gen = 0;
    if (np.account_pending) ne_api_drop(NE_KIND_ACCOUNT, np.account_gen);
    np.account_pending = 0;
    np.cache_sort = NP_CACHE_SORT_RECENT;
    np.search_cat = NP_SCAT_ARTISTS;
    np.cache_count = 0;
    np.account_loaded = 0;
    np.nick[0] = np.uid[0] = 0;
    np.fav_id[0] = 0;
    np.fav_resolve = 0;
    np.fav_prune = 0;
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
        if (np.depth >= 0 && np.depth < NP_FRAMES && np.stack[np.depth].kind == NP_SEARCH_RESULTS)
            np_search_layout_chips();
        np.dirty = 1;
        np_update_layout();
        np_update_status();
        np_title_update();
        np_redraw();
    }
    if (np_likes_step() && np.win) {
        np_update_layout();
        np_update_status();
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
    az_rail_end(&np.az);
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
    ne_api_drop(NE_KIND_ALBUM_SUB, 0);
    ne_api_drop(NE_KIND_ALBUM_UNSUB, 0);
    ne_api_drop(NE_KIND_PLAYLIST_EDIT, 0);
    m1_timer_stop(&np.timer);
    ne_cover_cancel_queued();
    rowmenu_free(&np.rm);
    rowmenu_free(&np.popup);
    if (np.rows.v) ne_rows_free(&np.rows);
    np_order_free();
    np_pick_free();
    np_edit_free();
    np.qpending = 0;
    ne_queue_cancel();
    m1_sel_free(&np.sel);
    grid_free(&np.g);
    grid_free(&np.gg);
    az_free(&np.az);
    if (np.chev) bitmap_destroy(np.chev);
    np_seq++;
    memset(&np, 0, sizeof np);
    return RET_OK;
}

static void np_handle_account(ne_result_t *r) {
    if (np.waiting_kind == NE_KIND_ACCOUNT) {
        np.waiting_kind = 0;
        np.req_gen = 0;
    }
    np.account_pending = 0;
    np.account_deadline = 0;
    if (r->code != NE_OK) {
        np.error_key = np_err_key(r->code);
        if (np.loading) np.loading = 0;
        np_update_layout();
        np_update_status();
        np.dirty = 1;
        return;
    }
    if (np.uid[0] && strcmp(np.uid, r->uid) != 0) {
        np.fav_id[0] = 0;
        np.fav_resolve = 0;
    }
    np_copy(np.uid, sizeof np.uid, r->uid);
    np_copy(np.nick, sizeof np.nick, r->nick);
    np.vip = r->vip ? 1 : 0;
    np.account_loaded = 1;
    np.error_key = 0;
    np_likes_step();
    int acct_kind =
        np.depth > 0 && np.depth < NP_FRAMES &&
        (np_cache_account_kind(np.stack[np.depth].kind) ||
         (np.stack[np.depth].kind == NP_PLAYLIST_TRACKS && np.stack[np.depth].favorites && !np.stack[np.depth].id[0]));
    if (np.loading && acct_kind) {
        np_load(0);
        return;
    }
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
    if (kind == NP_MY_CREATED && np.depth >= 0 && np.depth < NP_FRAMES && np.stack[np.depth].pick) {
        int pout = 0;
        for (int i = 0; i < rows->n; ++i) {
            unsigned char fl = rows->v[i].flags;
            if ((fl & NE_ROW_OWNED) && !(fl & (NE_ROW_LIKED | NE_ROW_SUBSCRIBED))) {
                if (pout != i) rows->v[pout] = rows->v[i];
                ++pout;
            }
        }
        rows->n = pout;
        return;
    }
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
    if (np.depth < 0 || np.depth >= NP_FRAMES || np.select) return 0;
    int kind = np.stack[np.depth].kind;
    if (!np_paged_kind(kind) || !np.page_more || np.loading || np.waiting_kind || np.page_loading_more ||
        np.page_error || np.cache_stale || np.refreshing || np.rows.n >= NE_ROWS_MAX)
        return 0;
    np_frame_t *f = &np.stack[np.depth];
    int scope = np_scope_for_frame(f);
    if (!scope) return 0;
    np.waiting_kind = NE_KIND_ROWS;
    np.req_gen = np.gen;
    np.wait_deadline = (unsigned)time_now_ms() + NE_PAGE_RETRY_MS;
    np.page_loading_more = 1;
    int r;
    if (kind == NP_ARTISTS)
        r = ne_api_artists(f->area, f->type, f->initial, np.page_offset, np.gen);
    else
        r = ne_api_rows(scope, np_frame_id(f), np.page_offset, np.gen);
    if (r != NE_OK) {
        np.page_loading_more = 0;
        np.waiting_kind = 0;
        np.req_gen = 0;
        np.wait_deadline = 0;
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
    np.wait_deadline = 0;
    int kind = np.stack[np.depth].kind;
    np_note_liked_playlist(&r->rows);
    if (np.fav_resolve) {
        np.fav_resolve = 0;
        np.waiting_kind = 0;
        np.req_gen = 0;
        np.loading = 0;
        if (r->code != NE_OK) {
            np_clear_rows();
            np.error_key = np_err_key(r->code);
            np_update_layout();
            np_update_status();
            np_title_update();
            np.dirty = 1;
            return;
        }
        np.error_key = 0;
        np_frame_t *f = &np.stack[np.depth];
        if (f->kind == NP_PLAYLIST_TRACKS && f->favorites && np.fav_id[0]) {
            np_copy(f->id, sizeof f->id, np.fav_id);
            np_load(0);
            return;
        }
        np_clear_rows();
        np_update_layout();
        np_update_status();
        np_title_update();
        np.dirty = 1;
        return;
    }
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
                np_order_sync(0);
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
            np.refresh_retry_at = (unsigned)time_now_ms() + NE_PAGE_RETRY_MS;
            np_update_layout();
            np_update_status();
            np_title_update();
            np.dirty = 1;
            return;
        }
        np.refresh_retry_at = 0;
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
        rowmenu_close(&np.rm);
        np.press = np.down = 0;
        np.like_wait = 0;
        np.nlike_idx = 0;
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
        np_order_sync(0);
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
    np_order_sync(0);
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
    {
        int qafter = 0;
        int qr = ne_queue_take_result(&qafter);
        if (qr) {
            np.qpending = 0;
            np_queue_toast(qr, qafter);
            np.dirty = 1;
        }
    }
    if (np.account_pending && np.account_deadline && (int)(now - np.account_deadline) >= 0) {
        ne_api_drop(NE_KIND_ACCOUNT, np.account_gen);
        np.account_pending = 0;
        np.account_deadline = 0;
        if (np.waiting_kind == NE_KIND_ACCOUNT) {
            np.waiting_kind = 0;
            np.req_gen = 0;
        }
        if (np.loading) {
            np.loading = 0;
            np.error_key = np_err_key(NE_ERR);
        }
        np.dirty = 1;
    }
    if (np.account_pending && np.waiting_kind != NE_KIND_ACCOUNT) {
        ne_result_t r;
        while (np.account_pending && ne_api_take_match(NE_KIND_ACCOUNT, np.account_gen, &r)) {
            np_handle_account(&r);
            ne_result_free(&r);
        }
    }
    if (np.waiting_kind && np.waiting_kind != NE_KIND_ACCOUNT && np.wait_deadline &&
        (int)(now - np.wait_deadline) >= 0) {
        int k = np.waiting_kind;
        ne_api_drop(k, np.req_gen);
        np.waiting_kind = 0;
        np.req_gen = 0;
        np.wait_deadline = 0;
        if (np.fav_resolve) np.fav_resolve = 0;
        if (np.page_loading_more) {
            np.page_loading_more = 0;
            np.page_error = NE_ERR;
        } else if (np.refreshing) {
            np.refreshing = 0;
            np.loading = 0;
            np.cache_stale = 1;
            np.refresh_retry_at = now + NE_PAGE_RETRY_MS;
        } else if (np.loading) {
            np.loading = 0;
            if (np.cache_hit) {
                np.cache_stale = 1;
                np.refresh_retry_at = now + NE_PAGE_RETRY_MS;
            } else {
                np.error_key = np_err_key(NE_ERR);
            }
        }
        np.dirty = 1;
    }
    while (np.waiting_kind) {
        ne_result_t r;
        if (!ne_api_take_match(np.waiting_kind, np.req_gen, &r)) break;
        if (np.waiting_kind == NE_KIND_ACCOUNT)
            np_handle_account(&r);
        else if (np.waiting_kind == NE_KIND_ROWS)
            np_handle_rows(&r);
        ne_result_free(&r);
    }
    if (np.album_sub_pending && np.album_sub_at && (int)(now - np.album_sub_at) >= 0) {
        ne_api_drop(NE_KIND_ALBUM_SUB, np.album_sub_gen);
        np.album_sub_pending = 0;
        pod_toast(TR("Try Again"));
    }
    if (np.album_unsub_pending && np.album_unsub_at && (int)(now - np.album_unsub_at) >= 0) {
        ne_api_drop(NE_KIND_ALBUM_UNSUB, np.album_unsub_gen);
        np.album_unsub_pending = 0;
        pod_toast(TR("Try Again"));
    }
    for (;;) {
        ne_result_t r;
        if (!ne_api_take_kind(NE_KIND_ALBUM_SUB, &r)) break;
        if (np.album_sub_pending && r.gen == np.album_sub_gen) {
            np.album_sub_pending = 0;
            if (r.code == NE_OK) {
                np_invalidate_my_albums();
                pod_toast(TR("Added to My Albums"));
            } else
                pod_toast(TR("Try Again"));
        }
        ne_result_free(&r);
    }
    for (;;) {
        ne_result_t r;
        if (!ne_api_take_kind(NE_KIND_ALBUM_UNSUB, &r)) break;
        if (np.album_unsub_pending && r.gen == np.album_unsub_gen) {
            np.album_unsub_pending = 0;
            if (r.code == NE_OK) {
                np_invalidate_my_albums();
                if (np.depth >= 0 && np.depth < NP_FRAMES && np.stack[np.depth].kind == NP_MY_ALBUMS) {
                    np.force_refresh = 1;
                    np_load(0);
                }
                pod_toast(TR("Removed from My Albums"));
            } else
                pod_toast(TR("Try Again"));
        }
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
    np_likes_step();
    if (np.like_wait > 0) {
        np_sync_likes();
        --np.like_wait;
        if (!np.like_wait) {
            if (ne_like_pending() == 0)
                np.nlike_idx = 0;
            else
                np.like_wait = 2;
        }
    }
    np_edit_tick();
    if (np.cover_wait > 0) {
        np_cover_tick();
        if (--np.cover_wait == 0) np.cover_wait = 0;
    }
    unsigned dv = ne_dl_version(), dsv = ne_dl_struct_version();
    if (np.dl_ver != dv || np.dl_struct_ver != dsv) {
        if (np_is_downloads_page()) {
            if (np.dl_struct_ver != dsv) {
                if (!(rowmenu_on(&np.rm) && np.rm.open)) {
                    np_build_downloads_rows();
                    np_update_layout();
                    np_update_status();
                    np_title_update();
                    np.dirty = 1;
                }
            } else {
                np.dl_ver = dv;
                np.dirty = 1;
            }
        } else if (np.depth == 0) {
            int has = ne_dl_count() > 0 ? 1 : 0;
            if (has != np.dl_shown) {
                np_build_root_rows();
                np_update_layout();
                np_update_status();
                np_title_update();
                np.dirty = 1;
            } else {
                np.dl_ver = dv;
                np.dl_struct_ver = dsv;
            }
        } else {
            np.dl_ver = dv;
            np.dl_struct_ver = dsv;
        }
    }
    if (np.cache_dirty && (int)(now - np.cache_dirty_ms) >= (int)NE_LIST_SAVE_MS) np_cache_flush();
    if (np.depth >= 0 && np.cache_ok && np.cache_stale && !np.loading && !np.waiting_kind && !np.refreshing &&
        (!np.refresh_retry_at || (int)(now - np.refresh_retry_at) >= 0)) {
        np_frame_t *f = &np.stack[np.depth];
        int kind = f->kind, r;
        np.waiting_kind = NE_KIND_ROWS;
        np.req_gen = np.gen;
        if (kind == NP_ARTISTS)
            r = ne_api_artists(f->area, f->type, f->initial, 0, np.gen);
        else
            r = ne_api_rows(np_scope_for_frame(f), np_frame_id(f), 0, np.gen);
        if (r == NE_OK) {
            np.refreshing = 1;
            np.refresh_retry_at = 0;
            np.wait_deadline = now + NE_PAGE_RETRY_MS;
        } else {
            np.waiting_kind = 0;
            np.req_gen = 0;
            np.refresh_retry_at = now + NE_PAGE_RETRY_MS;
        }
    }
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
    np_view_reset();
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
    np.btn_return = m1_bind(np.win, "btn_return", np_on_back, (void *)0);
    np.np_btn = m1_bind(np.win, "btn_backtoplayer", m1_on_player, (void *)0);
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
    np.st_gtitle = widget_lookup(np.win, "label_grid_title", 1);
    np.st_gsub = widget_lookup(np.win, "label_grid_sub", 1);
    np.st_badge = widget_lookup(np.win, "label_badge", 1);
    np.st_chip_on = widget_lookup(np.win, "label_chip_on", 1);
    np.st_chip_off = widget_lookup(np.win, "label_chip_off", 1);
    np.st_value = widget_lookup(np.win, "label_quality_value", 1);
    np.st_search = widget_lookup(np.win, "label_search_text", 1);
    np.st_search_hint = widget_lookup(np.win, "label_search_hint", 1);
    np.st_schip = widget_lookup(np.win, "label_search_chip", 1);
    np.st_schip_on = widget_lookup(np.win, "label_search_chip_on", 1);
    np.sfield = widget_lookup(np.win, "ne_sfield", 1);
    np.sfield_text = widget_lookup(np.win, "ne_sfield_text", 1);
    np.sfield_hint = widget_lookup(np.win, "ne_sfield_hint", 1);
    np.sfield_clear = widget_lookup(np.win, "ne_sfield_clear", 1);
    np_art_layout_chips();
    np_search_layout_chips();
    np.az.win = np.win;
    np.az.sv = np.sv;
    az_prefs(&np.az);
    np.az_ok = az_bind(&np.az, np.win);
    if (np.az_ok) {
        az_make_disc(&np.az);
        az_bind_rail(&np.az, np_on_rail, np_on_rail_paint);
    }
    np.btn_play = m1_bind(np.win, "ne_play", neg_on_play, (void *)0);
    np.btn_shuffle = m1_bind(np.win, "ne_shuffle", np_on_shuffle, (void *)0);
    np.btn_more = m1_bind(np.win, "btn_more", np_on_more, (void *)0);
    np.ne_select = m1_bind(np.win, "ne_select", np_on_select, (void *)0);
    np.btn_scan = m1_bind(np.win, "ne_scan", np_on_scan, (void *)0);
    np.btn_import = m1_bind(np.win, "ne_import", np_on_import, (void *)0);
    np.btn_selall = m1_bind(np.win, "btn_selall", np_on_selall, (void *)0);
    np.ne_bar = widget_lookup(np.win, "ne_bar", 1);
    np.ne_dl = m1_bind(np.win, "ne_dl", np_on_sel_dl, (void *)0);
    np.ne_next = m1_bind(np.win, "ne_next", np_on_sel_next, (void *)0);
    np.ne_after = m1_bind(np.win, "ne_after", np_on_sel_after, (void *)0);
    np.ne_pladd = m1_bind(np.win, "ne_pladd", np_on_sel_pladd, (void *)0);
    np.ne_pldel = m1_bind(np.win, "ne_pldel", np_on_sel_pldel, (void *)0);
    if (vs_bind(&np.vs, np.win, np_on_vs_item, np_on_vs_scrim, VS_ALL_SORTS | VS_WITH_VIEWS) != 0) {
        navigator_back();
        return -1;
    }
    if (np.sfield) widget_on(np.sfield, EVT_POINTER_UP, np_on_sfield, (void *)0);
    if (np.sfield_clear) widget_on(np.sfield_clear, EVT_CLICK, np_on_sfield_clear, (void *)0);
    if (!np.list_w || !np.sv || !np.view || !np.status || !np.title || !np.big || !np.st_title || !np.st_sub ||
        !np.btn_play || !np.btn_shuffle || !np.btn_return || !np.btn_selall || !np.ne_bar || !np.ne_dl || !np.ne_next ||
        !np.ne_after || !np.ne_pladd || !np.ne_pldel || !np.ne_select) {
        navigator_back();
        return -1;
    }
    m1_sel_init(&np.sel, np.win, np.btn_return, np.title, np.btn_selall, np.ne_bar, (void *)0, (void *)0, np_sel_can,
                (void *)0);
    m1_show(np.btn_selall, 0);
    m1_show(np.ne_bar, 0);
    if (np.btn_more) grid_title_end(np.title, NAV_VIEW_X);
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
    widget_on(np.view, EVT_POINTER_MOVE, np_on_move, (void *)0);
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
