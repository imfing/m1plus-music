/* The stock library as a lib_src_t (patch/libsrc.h; docs/modules/subsonic.md "The seam"). Every member wraps the call a page makes today, so a page handed &lib_stock behaves as one handed NULL:
 * list = the stock queries copied (cc_albums, cc_songs, loadLocalClassList / loadAlbumList / loadAlbumdetailList into *pdeq_showlist, cc_copy_list), play = so_play, cover = the cache file
 * the Cover Flow worker makes, seconds = the durations table. Nothing here is a hook or a timer.
 */
#include "offsets.inc"
#include "stock.h"
#include "common.h"
#include "home.h"
#include "covercache.h"
#include "durations.h"
#include "i18n.h"
#include "songops.h"
#include "libsrc.h"
#include "lvconfirm.h"
#include "sbapi.h"
#include "sbcache.h"
#include "sbsrc.h"
#include "tdapi.h"
#include "tdsrc.h"
#include "palette.h"

/* A stock list copied; NULL when empty or the copy failed. */
static void *ls_copy(void *list) {
    void *copy;
    if (!list || !deque_size(list)) return (void *)0;
    copy = cc_copy_list(list);
    if (copy && !deque_size(copy)) {
        deque_destroy(copy);
        copy = (void *)0;
    }
    return copy;
}
#define ls_copy_show() ls_copy(*(void **)PDEQ_SHOWLIST)

/* loadLocalClassList(cls) and the copy of the list it left in `slot` (*pdeq_showlist, or *pdeq_playlist for the playlists). */
static void *ls_class(int cls, int slot) { return loadLocalClassList(cls) > 0 ? ls_copy(*(void **)slot) : (void *)0; }

static void *ls_list(const lib_src_t *s, int which, void *scope) {
    (void)s;
    switch (which) {
    case LS_ALBUMS:
        if (!scope) return cc_albums();
        loadAlbumList(CLASS_ARTISTS, scope); /* an artist's albums (coverflow_artist_albums' query) */
        return ls_copy_show();
    case LS_ARTISTS:
        return scope ? (void *)0 : ls_class(CLASS_ARTISTS, PDEQ_SHOWLIST);
    case LS_SONGS:
        if (!scope) return cc_songs();
        loadAlbumdetailList(I(scope, REC_ID) == ID_ALL_SONGS ? CLASS_ARTIST_ALBUMS : CLASS_ALBUMS,
                            scope); /* the album page's and songs_artist_list's query */
        return ls_copy_show();
    case LS_PLAYLISTS:
        if (!scope) return ls_class(CLASS_PLAYLISTS, PDEQ_PLAYLIST);
        *(int *)(CLASSINFO + CLASSINFO_ARG) = I(scope, REC_DISC); /* classinfo[1] = the playlist id */
        loadLocalClassList(CLASS_PLAYLIST_SONGS);
        return ls_copy_show();
    }
    return (void *)0; /* Favorites, Downloaded: Navidrome's */
}

static const char *ls_rec_id(const lib_src_t *s, void *rec) {
    (void)s, (void)rec;
    return "";
}

static int ls_play(const lib_src_t *s, void *list, int at, int how, void (*open)(void *queue, int idx, int cls),
                   int cls) {
    (void)s;
    return so_play(cls, list, at, how, open); /* LS_PLAY_* are SO_* */
}

static int ls_cover(const lib_src_t *s, void *rec, unsigned key, char *path, unsigned cap) {
    (void)s, (void)rec;
    cc_path(path, cap, key, "");
    return cc_file_size(path) > 0 ? 1 : -1; /* the page's own worker (cc_build_add) makes a missing file */
}

static unsigned ls_seconds(const lib_src_t *s, void *rec) {
    unsigned size;
    int v;
    (void)s;
    v = dur_song(rec, &size);
    return v > 0 ? (unsigned)v : 0; /* -1 (not yet measured) and 0 (unreadable): unknown */
}

static void ls_row(const lib_src_t *s, void *rec, ls_row_t *out) {
    (void)s, (void)rec;
    memset(out, 0, sizeof *out);
}

static int ls_act(const lib_src_t *s, void *rec, int what) {
    (void)s, (void)rec, (void)what;
    return -1; /* the stock row menu has no extra actions */
}

static unsigned ls_gen(const lib_src_t *s) {
    (void)s;
    return 0;
}

/* Row marks */
#define LS_MK_H PA_DSD_H /* both marks sit in a PA_DSD_H high cell: the disc one pixel down */
#define LS_MK_DSD_X (PA_BADGE_PX + 4) /* the DSD tag's x in the bitmap */
#define LS_MK_W (LS_MK_DSD_X + PA_DSD_W)
#define LS_MK_BW \
    (PA_DL_PX * \
     PA_DL_COLS) /* the bitmap: the disc and the DSD tag in the top LS_MK_H rows, the download ring's cells under them (steps, then the marks: the atlas' rows copied as they are) */
#define LS_MK_BH (LS_MK_H + PA_DL_PX * (PA_DL_STOP / PA_DL_COLS + 1))
static void *ls_marks_bmp __attribute__((section(".scratch")));
static unsigned ls_marks_acc __attribute__((section(".scratch"))); /* the accent it was made under (0: Neutral) */

/* Under an accent the download ring's arc is the accent: the ring cells' pixels are the track grey (PA_DL_TRACK_R) to the arc's (PA_DL_ARC_R, the marks' too, which are left alone: they are outside these rows), so
 * a pixel's grey says how much of it is arc; that share goes to the accent. */
static void ls_ring_tint(unsigned *px, unsigned acc) {
    unsigned x, y, s;
    for (y = LS_MK_H; y < LS_MK_H + PA_DL_PX * (PA_DL_N / PA_DL_COLS); ++y)
        for (x = 0; x < PA_DL_PX * PA_DL_COLS; ++x) {
            unsigned *p = px + y * LS_MK_BW + x, g = *p & 255, f;
            if (!(*p >> 24) || g <= PA_DL_TRACK_R) continue;
            f = (g - PA_DL_TRACK_R) * 255 / (PA_DL_ARC_R - PA_DL_TRACK_R);
            if (f > 255) f = 255;
            *p &= 0xff000000u;
            for (s = 0; s < 24; s += 8) *p |= (PA_DL_TRACK_R * (255 - f) + (acc >> s & 255) * f + 127) / 255 << s;
        }
}

/* pc_atlas' disc, DSD tag and download rings copied into one small straight-alpha RGBA bitmap, once (re-made when the accent changed) (the atlas is decoded with its alpha and dropped at once, as the Podcasts page does). NULL when it cannot be made. */
static void *ls_marks_get(void *win) {
    static const unsigned char at[4][4] = BITMAP_RGBA_AT;
    unsigned bitmap[32], format, x, y, *px;
    const unsigned char *data;
    void *b = (void *)0;
    unsigned acc = pal_accent() ? pal_fill() : 0;
    if (ls_marks_bmp && acc == ls_marks_acc) return ls_marks_bmp;
    if (!win) return ls_marks_bmp;
    if (ls_marks_bmp) bitmap_destroy(ls_marks_bmp), ls_marks_bmp = (void *)0;
    memset(bitmap, 0, sizeof bitmap);
    if (widget_load_image(win, "pc_atlas", bitmap)) return (void *)0;
    format = (unsigned)(*(unsigned short *)((char *)bitmap + BITMAP_FORMAT)) - 1u;
    data = format < 4 && bitmap[0] == PA_SIZE && bitmap[1] == PA_SIZE ? bitmap_lock_buffer_for_read(bitmap)
                                                                      : (const unsigned char *)0;
    if (data) b = bitmap_create_ex(LS_MK_BW, LS_MK_BH, LS_MK_BW * 4, BITMAP_RGBA8888);
    px = b ? (unsigned *)bitmap_lock_buffer_for_write(b) : (unsigned *)0;
    if (px && bitmap_get_line_length(b) == LS_MK_BW * 4) {
        unsigned stride = bitmap_get_line_length(bitmap);
        memset(px, 0, LS_MK_BW * LS_MK_BH * 4);
        for (y = 0; y < LS_MK_BH; ++y)
            for (x = 0; x < LS_MK_BW; ++x) {
                unsigned sx, sy;
                const unsigned char *s;
                if (y >= LS_MK_H)
                    sx = PA_DL_X + x, sy = PA_DL_Y + y - LS_MK_H;
                else if (x >= LS_MK_W)
                    continue;
                else if (x >= LS_MK_DSD_X)
                    sx = PA_DSD_X + x - LS_MK_DSD_X, sy = PA_DSD_Y + y;
                else if (x < PA_BADGE_PX && y >= 1 && y <= PA_BADGE_PX)
                    sx = PA_BADGE_X + x, sy = PA_DOTS_Y + y - 1;
                else
                    continue;
                s = data + sy * stride + sx * 4;
                px[y * LS_MK_BW + x] = s[at[format][0]] | s[at[format][1]] << 8 | s[at[format][2]] << 16 |
                                       (unsigned)s[at[format][3]] << 24;
            }
    } else if (b) {
        bitmap_destroy(b);
        b = (void *)0;
    }
    if (px && b && acc) ls_ring_tint(px, acc);
    if (px) bitmap_unlock_buffer(b);
    if (data) bitmap_unlock_buffer(bitmap);
    widget_unload_image(win, bitmap);
    ls_marks_bmp = b;
    ls_marks_acc = acc;
    return b;
}

/* The download ring a row shows: its step 0..PA_DL_N - 1 (the arc step / PA_DL_N of the circle, rounded to the nearest), 0 (no arc) for a queued track or an unknown progress; -1 when the row is not downloading. */
int ls_ring_step(const ls_row_t *r) {
    int p, k;
    if (r->dl != LS_DL_ACTIVE && r->dl != LS_DL_WAIT) return -1;
    if (r->dl == LS_DL_WAIT || r->pct < 0) return 0;
    p = r->pct > 100 ? 100 : r->pct;
    k = (p * PA_DL_N + 50) / 100;
    return k > PA_DL_N - 1 ? PA_DL_N - 1 : k;
}

int ls_marks_w(const ls_row_t *r) {
    int w = 0;
    if (r->dl == LS_DL_DONE) w += PA_BADGE_PX;
    if (ls_ring_step(r) >= 0) w += PA_DL_PX;
    if (r->dsd) w += (w ? LS_MK_GAP : 0) + PA_DSD_W;
    return w;
}

static void ls_mark_copy(unsigned *out, int w, int x, const unsigned *s, int sx, int sy, int cw, int ch) {
    int i, j, top = (PA_DSD_H - ch) / 2;
    for (j = 0; j < ch; ++j)
        for (i = 0; i < cw; ++i) {
            unsigned p = s[(sy + j) * LS_MK_BW + sx + i];
            if (p >> 24) out[(top + j) * w + x + i] = p;
        }
}

int ls_marks_px(void *win, const ls_row_t *r, unsigned *out) {
    int w = ls_marks_w(r), x = 0, ring = ls_ring_step(r), k;
    void *bmp = w ? ls_marks_get(win) : (void *)0;
    const unsigned *s = bmp ? (const unsigned *)bitmap_lock_buffer_for_read(bmp) : (const unsigned *)0;
    if (!s) return 0;
    if (r->dl == LS_DL_DONE) ls_mark_copy(out, w, x, s, 0, 0, PA_BADGE_PX, LS_MK_H), x += PA_BADGE_PX + LS_MK_GAP;
    if (ring >= 0) {
        for (k = 0; k < 2; ++k) {
            int cell = !k ? ring : r->dl == LS_DL_ACTIVE ? PA_DL_STOP : PA_DL_ARROW;
            ls_mark_copy(out, w, x, s, cell % PA_DL_COLS * PA_DL_PX, LS_MK_H + cell / PA_DL_COLS * PA_DL_PX, PA_DL_PX,
                         PA_DL_PX);
        }
        x += PA_DL_PX + LS_MK_GAP;
    }
    if (r->dsd) ls_mark_copy(out, w, x, s, LS_MK_DSD_X, 0, PA_DSD_W, LS_MK_H);
    bitmap_unlock_buffer(bmp);
    return 1;
}

const lib_src_t lib_stock = {"stock",
                             ls_list,
                             ls_rec_id,
                             ls_play,
                             ls_cover,
                             ls_seconds,
                             ls_row,
                             ls_act,
                             ls_gen,
                             (int (*)(const lib_src_t *, int))0,
                             (int (*)(const lib_src_t *, void *))0,
                             (void *(*)(const lib_src_t *, void *))0,
                             LS_CAP_ALL,
                             (int (*)(const lib_src_t *, int, void *))0,
                             (int (*)(const lib_src_t *, int, void *))0,
                             (unsigned (*)(const lib_src_t *))0,
                             (unsigned (*)(const lib_src_t *, int *))0};

static int ls_same_str(const char *a, const char *b) {
    while (*a && *a == *b) ++a, ++b;
    return *a == *b;
}

/* The list just read has the rows the page shows, in the same order: the same address (REC_PATH), title and artist in each (the page's tiles and scroll stay as they are). */
int ls_same_list(void *old, unsigned oldn, void *fresh, unsigned n) {
    unsigned i;
    if (!old || !fresh || oldn != n) return 0;
    for (i = 0; i < n; ++i) {
        void *a = deque_at(old, i), *b = deque_at(fresh, i);
        if (!ls_same_str(cc_str(a, REC_PATH), cc_str(b, REC_PATH)) ||
            !ls_same_str(cc_str(a, REC_TITLE), cc_str(b, REC_TITLE)) ||
            !ls_same_str(cc_str(a, REC_ARTIST), cc_str(b, REC_ARTIST)))
            return 0;
    }
    return 1;
}

void ls_cover_reset(ls_cpoll_t *p) { memset(p, 0, sizeof *p); }

int ls_cover_wait(ls_cpoll_t *p) {
    if (p->polls >= LS_COVER_POLLS) return 0;
    if (!p->pending) p->pending = 1, p->due = time_now_ms() + LS_COVER_MS;
    return 1;
}

int ls_cover_due(ls_cpoll_t *p) {
    if (!p->pending) { /* The last batch asked for nothing more. */
        p->polls = 0;
        return 0;
    }
    if ((int)(time_now_ms() - p->due) < 0) return 0;
    p->pending = 0;
    ++p->polls;
    return 1;
}

const lib_src_t *ls_rec_source(void *rec) {
    int rid;
    if (!rec) return (const lib_src_t *)0;
    if (td_is_path(cc_str(rec, REC_PATH))) return &lib_td;
    if (sbc_is_path(cc_str(rec, REC_PATH))) return &lib_nd;
    rid = *(int *)((char *)rec + REC_ID);
    if (tda_rec_track(rid)[0]) return &lib_td;
    if (sba_rec_track(rid)[0]) return &lib_nd;
    return (const lib_src_t *)0;
}

static int ls_td_queued(int r) {
    if (r != TD_OK) pod_toast(TR(r == TD_NOWIFI ? "Connect to Wi-Fi first" : "Failed"));
    return r == TD_OK ? 0 : -1;
}
static int ls_td_list(ls_plrow_t **out) {
    td_playlists_t pls;
    ls_plrow_t *v;
    int i, n;
    memset(&pls, 0, sizeof pls);
    tda_own_playlists(&pls);
    v = pls.n ? calloc((unsigned)pls.n, sizeof *v) : (ls_plrow_t *)0;
    n = v ? pls.n : 0;
    for (i = 0; i < n; ++i) {
        td_str_copy(v[i].id, sizeof v[i].id, pls.v[i].id);
        td_str_copy(v[i].name, sizeof v[i].name, pls.v[i].title);
        v[i].songs = pls.v[i].tracks;
    }
    tda_free_playlists(&pls);
    *out = v;
    return n;
}
static int ls_td_create(const char *name, const char *ids) { return ls_td_queued(tda_playlist_create(name, ids)); }
static int ls_td_add(const char *id, const char *ids) { return ls_td_queued(tda_playlist_add_tracks(id, ids)); }
static int ls_td_rename(const char *id, const char *name) { return ls_td_queued(tda_playlist_rename(id, name)); }
static int ls_td_del(const char *id) { return ls_td_queued(tda_playlist_delete(id)); }
static int ls_td_remove(void *scope, void *rec, unsigned ver) {
    const char *pl = scope ? lib_td.rec_id(&lib_td, scope) : "";
    const char *track = rec ? lib_td.rec_id(&lib_td, rec) : "";
    if (!pl[0] || !track[0]) return -1;
    return ls_td_queued(tda_playlist_remove_track(pl, tds_track_place(rec), track, ver));
}
static const ls_pl_t ls_td_pl = {tds_is_own_playlist, ls_td_list, ls_td_create, ls_td_add,
                                 ls_td_rename,        ls_td_del,  ls_td_remove};

const ls_pl_t *ls_pl(const lib_src_t *src) {
    return src == &lib_td ? &ls_td_pl : src == &lib_nd ? &sbs_pl : (const ls_pl_t *)0;
}
int ls_pl_own(const lib_src_t *src, void *scope) {
    const ls_pl_t *pl = ls_pl(src);
    return pl && scope && pl->own(scope);
}

int ls_rec_server(void *rec) { return ls_rec_source(rec) != (const lib_src_t *)0; }

int ls_rec_cover(void *rec, char *url, unsigned cap, int *server) {
    const lib_src_t *src = ls_rec_source(rec);
    *server = src != (const lib_src_t *)0;
    if (!src) return -1;
    memcpy(url, "file://", 8);
    if (src == &lib_td) return tda_rec_cover(rec, url + 7, cap - 7);
    return sba_rec_cover(rec, url + 7, cap - 7);
}

const char *ls_now_cover(void *rec) {
    static char td_path[128] __attribute__((section(".scratch")));
    if (!rec) return (const char *)0;
    if (ls_rec_source(rec) == &lib_td)
        return tda_rec_cover(rec, td_path, sizeof td_path) == 1 ? td_path : (const char *)0;
    return sba_now_cover(rec);
}

const char *ls_song_key(const lib_src_t *src, const char *key) {
    static const char *const word[][2] = {{"Song", "Track"},
                                          {"Songs", "Tracks"},
                                          {"No songs", "No tracks"},
                                          {"%d song", "%d track"},
                                          {"%d songs", "%d tracks"}};
    unsigned k;
    for (k = 0; src == &lib_td && k < sizeof word / sizeof *word; ++k)
        if (!strcmp(key, word[k][0])) return word[k][1];
    return key;
}

const char *ls_empty_key(int st, const char *empty) {
    return st == LS_ST_LOADING   ? "Loading…"
           : st == LS_ST_OFFLINE ? "Connect to Wi-Fi first"
           : st == LS_ST_FAILED  ? "Can't connect to the server"
                                 : empty;
}

unsigned ls_gen_rows(const lib_src_t *src) { return src->gen_rows ? src->gen_rows(src) : src->gen(src); }

unsigned ls_caps(const lib_src_t *src) { return !src || src == &lib_stock ? LS_CAP_ALL : src->caps; }

/* Favorite / Undo Favorite through the source (LS_ACT_FAVORITE): the source toasts a refusal, a success toasts "Added to Favorites" or "Removed from Favorites" by `was` (the state the caller showed). The row sheet and Now Playing's star share it. The act result: 0 done. */
int ls_favorite(const lib_src_t *src, void *rec, int was) {
    int r = src->act(src, rec, was ? LS_ACT_UNFAVORITE : LS_ACT_FAVORITE);
    if (r == 0)
        pod_toast(TR(src == &lib_td ? (was ? "Removed from Collection" : "Added to Collection")
                                    : (was ? "Removed from Favorites" : "Added to Favorites")));
    return r;
}

const char *ls_fav_word(const lib_src_t *src, int on) {
    if (src == &lib_td) return on ? "Remove from Collection" : "Add to Collection";
    return on ? "Undo Favorite" : "Favorite";
}

const char *ls_fav_swipe_word(const lib_src_t *src, int on) {
    if (src == &lib_td) return on ? "Remove" : "Add";
    return ls_fav_word(src, on);
}

int ls_pl_pick_rec(void *rec) {
    const lib_src_t *src = ls_rec_source(rec);
    return src ? ls_pl_pick(src, src == &lib_td ? lib_td.rec_id(&lib_td, rec) : sbs_queue_id(rec), "") : -1;
}

void *ls_queue_list(const lib_src_t *src, void *list) {
    return src == &lib_td ? tds_queue_list(list) : src == &lib_nd ? sbs_queue_list(list) : (void *)0;
}

int ls_remove_dl(const lib_src_t *src, void *rec) {
    int album = (src == &lib_td && tds_is_dl_album(rec)) || (src == &lib_nd && sbs_is_dl_album(rec)), r = -1;
    void *one = _create_deque("stSongInfo"); /* the page may read its list again while the question is up */
    if (!one) return -1;
    deque_init(one);
    _deque_push_back(one, rec);
    if (deque_size(one) == 1 &&
        lvconfirm_ask(TR(album ? "Remove this album's downloads?" : "Remove this download?"), TR("Remove")))
        r = src->act(src, deque_at(one, 0), LS_ACT_DELETE_DL);
    deque_destroy(one);
    return r;
}
