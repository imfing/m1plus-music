#include "offsets.inc"
#include "stock.h"
#include "home.h"
#include "common.h"
#include "entries.h"
#include "albums.h"
#include "covercache.h"
#include "grid.h"
#include "songs.h"
#include "i18n.h"
#include "tdsrc.h"
#include "rowmenu.h"
#include "songops.h"
#include "lvhost.h"
#include "lvtdshelf.h"

#define SHELF_PX (LVC_SHELF_SIDE * LVC_SHELF_SIDE)
#define SONG_PX (LIST_ART * LIST_ART)
#define SHELF_POOL 36 /* covers of all the shelves there are, 45 KB each: five shelves in and near the view */
#define SHELF_KEEP_MS 2000 /* a cover worked on this lately is not taken away */
#define SHELF_BEFORE 2 /* cells beside the first in view whose covers are kept too */
#define SHELF_AFTER 3 /* the last in view, and one */
#define OVER_R 6

enum { ART_ASK, ART_WAIT, ART_YES, ART_NONE };

/* The covers all shelves share, given to the cell that needs one from the one unused for longest: a page of many shelves
 * takes no more memory than one of a few. UI thread. */
static struct {
    unsigned *px; /* allocated once, freed with the last shelf */
    lvtd_shelf *of; /* NULL: nobody's */
    int cell;
    unsigned at; /* when it was last worked on */
} pool[SHELF_POOL] __attribute__((section(".scratch")));
static unsigned *place_px __attribute__((section(".scratch"))); /* the placeholder of them all */
static int place_kind __attribute__((section(".scratch"))), shelves __attribute__((section(".scratch")));

/* The picture of what has no cover yet; its kind (cover_place_stale). */
static int placeholder(void *win, unsigned *px, int side, int radius) {
    int i;
    if (px && !cc_decode(win, GRID_PLACEHOLDER, 0, (unsigned)side, 1, px))
        for (i = 0; i < side * side; ++i) px[i] = GRID_GREY;
    if (px) lvh_round(px, side, radius);
    return cover_place_kind();
}

static void shelf_cells(lvtd_shelf *s) {
    int k;
    s->place = place_kind;
    for (k = 0; k < s->data.n; ++k) {
        s->data.cell[k].px = s->art[k] == ART_YES && s->px[k] ? s->px[k] : place_px;
        s->data.cell[k].title = s->album[k].title;
        s->year[k][0] = 0;
        if (s->years && s->album[k].year) snprintf(s->year[k], sizeof s->year[k], "%u", s->album[k].year);
        s->data.cell[k].sub = s->years == LVTD_YEAR_ONLY ? s->year[k] : s->album[k].artist;
        s->data.cell[k].note = s->years == LVTD_YEAR_UNDER ? s->year[k] : (const char *)0;
    }
}

static int pool_of(const lvtd_shelf *s, int cell) {
    int i;
    for (i = 0; i < SHELF_POOL; ++i)
        if (pool[i].of == s && pool[i].cell == cell) return i;
    return -1;
}

/* A picture to be had, -1 none: a free one, or that of the cell not worked on for longest. */
static int pool_pick(void) {
    unsigned now = time_now_ms();
    int i, best = -1;
    for (i = 0; i < SHELF_POOL; ++i) {
        if (!pool[i].of) return i;
        if (now - pool[i].at > SHELF_KEEP_MS && (best < 0 || now - pool[i].at > now - pool[best].at)) best = i;
    }
    return best;
}

static int pool_give(int i, lvtd_shelf *s, int k) {
    lvtd_shelf *was = pool[i].of;
    if (!pool[i].px && !(pool[i].px = calloc(SHELF_PX, 4))) return 0;
    if (was) {
        was->px[pool[i].cell] = (const unsigned *)0, was->art[pool[i].cell] = ART_ASK;
        shelf_cells(was);
    }
    pool[i].of = s, pool[i].cell = k, pool[i].at = time_now_ms();
    return 1;
}

static void shelf_placeholder(lvtd_shelf *s) {
    if (!place_px) place_px = calloc(SHELF_PX, 4);
    if (place_px) place_kind = placeholder(s->win, place_px, LVC_SHELF_SIDE, cover_radius(LVC_SHELF_SIDE));
}

void lvtd_shelf_begin(lvtd_shelf *s, void *win) {
    memset(s, 0, sizeof *s);
    s->win = win;
    ++shelves;
}

void lvtd_shelf_over(lvtd_shelf *s, const char *how, const char *cover) {
    td_str_copy(s->over, sizeof s->over, how);
    if (strcmp(s->over_cover, cover)) s->over_art = ART_ASK;
    td_str_copy(s->over_cover, sizeof s->over_cover, cover);
}

int lvtd_shelf_h(const lvtd_shelf *s) {
    return LVC_SHELF_H + (s->data.over ? LVC_SHELF_OVER_H : 0) + (s->years == LVTD_YEAR_UNDER ? LVC_SHELF_NOTE_H : 0);
}

void lvtd_shelf_set_cells(lvtd_shelf *s, const char *head, const lvtd_cell_t *fresh, const unsigned char *kinds,
                          int n) {
    unsigned char art[LVC_SHELF_MAX], kn[LVC_SHELF_MAX];
    const unsigned *px[LVC_SHELF_MAX];
    int slot[LVC_SHELF_MAX], k, j, used = 0, fresh_ones = 0;
    n = m1_min(n, s->max ? s->max : LVC_SHELF_MAX);
    if (n > 0 && !s->album && !(s->album = calloc(LVC_SHELF_MAX, sizeof *s->album))) n = 0;
    if (n > 0 && !place_px) shelf_placeholder(s);
    memset(art, ART_ASK, sizeof art);
    memset(px, 0, sizeof px);
    memset(kn, 0, sizeof kn);
    for (k = 0; k < n; ++k) kn[k] = kinds ? kinds[k] : TD_REC_ALBUM;
    for (k = 0; k < n; ++k) {
        slot[k] = -1;
        for (j = 0; j < s->data.n; ++j)
            if (!(used & 1 << j) && kn[k] == s->kind[j] && !strcmp(fresh[k].id, s->album[j].id) &&
                !strcmp(fresh[k].cover, s->album[j].cover)) {
                art[k] = s->art[j], px[k] = s->px[j], used |= 1 << j;
                if (px[k]) slot[k] = pool_of(s, j);
                break;
            }
        if (j == s->data.n) ++fresh_ones;
    }
    for (j = 0; j < SHELF_POOL; ++j) /* those of what is gone */
        if (pool[j].of == s && !(used & 1 << pool[j].cell)) pool[j].of = (lvtd_shelf *)0;
    for (k = 0; k < n; ++k)
        if (slot[k] >= 0) pool[slot[k]].cell = k;
    if (n > 0) memcpy(s->album, fresh, (unsigned)n * sizeof *fresh);
    memcpy(s->kind, kn, sizeof kn);
    memcpy(s->art, art, sizeof art);
    memcpy(s->px, px, sizeof px);
    s->data.n = n;
    if (fresh_ones) ls_cover_reset(&s->covers);
    s->data.head = head;
    s->data.over = s->over[0] ? s->over : (const char *)0;
    shelf_cells(s);
}

void lvtd_shelf_set_mixed(lvtd_shelf *s, const char *head, const td_album_t *fresh, const unsigned char *kinds, int n) {
    lvtd_cell_t *c = n > 0 ? calloc(LVC_SHELF_MAX, sizeof *c) : (lvtd_cell_t *)0;
    int k;
    n = c ? m1_min(n, LVC_SHELF_MAX) : 0;
    for (k = 0; k < n; ++k) {
        const td_album_t *a = &fresh[k];
        td_str_copy(c[k].id, sizeof c[k].id, a->id);
        td_str_copy(c[k].title, sizeof c[k].title, a->title);
        td_str_copy(c[k].artist, sizeof c[k].artist, a->artist);
        td_str_copy(c[k].artist_id, sizeof c[k].artist_id, a->artist_id);
        td_str_copy(c[k].cover, sizeof c[k].cover, a->cover);
        c[k].tracks = a->tracks, c[k].seconds = a->seconds, c[k].year = a->year;
        c[k].hires = a->hires, c[k].flags = a->flags;
    }
    lvtd_shelf_set_cells(s, head, c, kinds, n);
    free(c);
}

void lvtd_shelf_set(lvtd_shelf *s, const char *head, const td_album_t *fresh, int n) {
    lvtd_shelf_set_mixed(s, head, fresh, (const unsigned char *)0, n);
}

void lvtd_tracks_line(td_album_t *a) {
    m1_fmt(a->artist, sizeof a->artist, TR(a->tracks == 1 ? "%d track" : "%d tracks"), (int)a->tracks);
}

void lvtd_shelf_set_lists(lvtd_shelf *s, const char *head, const td_playlist_t *fresh, int n, int kind) {
    unsigned char kinds[LVC_SHELF_MAX];
    td_album_t *a = calloc(LVC_SHELF_MAX, sizeof *a);
    int k;
    if (!a) n = 0;
    for (k = 0; k < n && k < LVC_SHELF_MAX; ++k) {
        td_str_copy(a[k].id, sizeof a[k].id, fresh[k].id);
        td_str_copy(a[k].title, sizeof a[k].title, fresh[k].title);
        td_str_copy(a[k].cover, sizeof a[k].cover, fresh[k].cover);
        a[k].tracks = fresh[k].tracks;
        if (a[k].tracks)
            lvtd_tracks_line(&a[k]);
        else
            td_str_copy(a[k].artist, sizeof a[k].artist, fresh[k].creator);
    }
    memset(kinds, kind, sizeof kinds);
    lvtd_shelf_set_mixed(s, head, a, kinds, k);
    free(a);
}

void lvtd_shelf_set_recent(lvtd_shelf *s, const char *head, const td_recent_t *fresh, int n) {
    td_album_t *a = calloc(LVC_SHELF_MAX, sizeof *a);
    unsigned char kn[LVC_SHELF_MAX];
    int k;
    memset(kn, 0, sizeof kn);
    if (!a) n = 0;
    for (k = 0; k < n && k < LVC_SHELF_MAX; ++k) {
        td_str_copy(a[k].id, sizeof a[k].id, fresh[k].id);
        td_str_copy(a[k].title, sizeof a[k].title, fresh[k].title);
        td_str_copy(a[k].artist, sizeof a[k].artist, fresh[k].sub);
        td_str_copy(a[k].cover, sizeof a[k].cover, fresh[k].cover);
        if (fresh[k].kind == TD_REC_ARTIST && !a[k].cover[0])
            tda_artist_picture(a[k].id, a[k].cover, sizeof a[k].cover);
        a[k].tracks = fresh[k].tracks;
        a[k].year = fresh[k].year;
        kn[k] = fresh[k].kind;
        if (kn[k] == TD_REC_PLAYLIST && !a[k].artist[0] && a[k].tracks) lvtd_tracks_line(&a[k]);
    }
    lvtd_shelf_set_mixed(s, head, a, kn, k);
    free(a);
}

/* The picture beside the heading: 1, it drew; -1, it is to come. */
static int shelf_over_work(lvtd_shelf *s) {
    char url[80] = "file://";
    int r;
    if (!s->data.over || !s->over_cover[0] || s->over_art != ART_ASK) return 0;
    r = (s->src ? s->src->cover : tda_cover_get)(s->over_cover, url + 7, sizeof url - 7);
    if (!r && ls_cover_wait(&s->covers)) {
        s->over_art = ART_WAIT;
        return -1;
    }
    s->over_art = ART_NONE;
    if (r != 1 || (!s->over_px && !(s->over_px = calloc(LVC_SHELF_OVER * LVC_SHELF_OVER, 4))) ||
        !cc_decode(s->win, url, 1, LVC_SHELF_OVER, 1, s->over_px))
        return -1;
    lvh_round(s->over_px, LVC_SHELF_OVER, OVER_R);
    s->over_art = ART_YES, s->data.over_px = s->over_px;
    return 1;
}

/* Cell k's cover, if it is to be asked for and a picture is free (pool_pick): 1 it drew, -1 it took this tick. */
static int shelf_cover(lvtd_shelf *s, int k) {
    char url[80] = "file://";
    int r, i;
    if (s->art[k] != ART_ASK || (i = pool_pick()) < 0) return 0;
    r = (s->src ? s->src->cover : tda_cover_get)(s->album[k].cover, url + 7, sizeof url - 7);
    if (r != 1) {
        s->art[k] = !r && ls_cover_wait(&s->covers) ? ART_WAIT : ART_NONE;
        return -1;
    }
    if (!pool_give(i, s, k)) return 0;
    if (!cc_decode(s->win, url, 1, LVC_SHELF_SIDE, 1, pool[i].px)) {
        pool[i].of = (lvtd_shelf *)0, s->art[k] = ART_NONE;
        return -1;
    }
    lvh_round(pool[i].px, LVC_SHELF_SIDE,
              s->kind[k] == TD_REC_ARTIST ? LVC_SHELF_SIDE / 2 : cover_radius(LVC_SHELF_SIDE));
    s->art[k] = ART_YES, s->px[k] = pool[i].px;
    return 1;
}

int lvtd_shelf_work_burst(lvtd_shelf *s, unsigned t0, int *left) {
    int k, r, from, to, did = 0;
    unsigned now;
    if (!s->data.n || *left <= 0 || time_now_ms() - t0 >= LVTD_BURST_MS) return 0;
    if (cover_place_stale(place_kind)) shelf_placeholder(s);
    if (s->place != place_kind) {
        shelf_cells(s);
        lvc_redraw();
        return 1;
    }
    from = lvc_shelf_off(s->data.at) / (LVC_SHELF_SIDE + 10) - SHELF_BEFORE, to = from + SHELF_BEFORE + SHELF_AFTER;
    for (k = 0, now = time_now_ms(); k < SHELF_POOL; ++k)
        if (pool[k].of == s && pool[k].cell >= from && pool[k].cell <= to) pool[k].at = now;
    if (ls_cover_due(&s->covers)) {
        for (k = 0; k < s->data.n; ++k)
            if (s->art[k] == ART_WAIT) s->art[k] = ART_ASK;
        if (s->over_art == ART_WAIT) s->over_art = ART_ASK;
    }
    if ((r = shelf_over_work(s)) != 0) {
        --*left;
        if (r < 0) return 0;
        did = 1;
        if (*left <= 0 || time_now_ms() - t0 >= LVTD_BURST_MS) {
            lvc_redraw();
            return 1;
        }
    }
    for (k = from < 0 ? 0 : from; k < s->data.n && k <= to && *left > 0 && time_now_ms() - t0 < LVTD_BURST_MS; ++k) {
        if ((r = shelf_cover(s, k)) == 0) continue;
        --*left;
        if (r < 0) break;
        did = 1;
    }
    if (did) {
        shelf_cells(s);
        lvc_redraw();
    }
    return did;
}

int lvtd_shelf_work(lvtd_shelf *s) {
    int left = LVTD_BURST_MAX;
    return lvtd_shelf_work_burst(s, time_now_ms(), &left);
}

void lvtd_shelf_retry(lvtd_shelf *s) {
    int k;
    if (!s->win) return;
    ls_cover_reset(&s->covers);
    if (s->over_art == ART_NONE || s->over_art == ART_WAIT) s->over_art = ART_ASK;
    for (k = 0; k < s->data.n; ++k)
        if (s->art[k] == ART_NONE || s->art[k] == ART_WAIT) s->art[k] = ART_ASK;
}

void lvtd_open_rec(const td_album_t *a, int kind) {
    void *q;
    if (kind == TD_REC_MIX) {
        tds_open_mix(a->id, a->title, a->artist, a->cover);
        return;
    }
    q = kind == TD_REC_ARTIST     ? tds_artist_row(a->id, a->title, a->cover)
        : kind == TD_REC_PLAYLIST ? tds_playlist_row(a)
                                  : tds_album_row(a);
    if (!q) return;
    if (kind == TD_REC_ARTIST)
        albums_open_src(&lib_td, deque_at(q, 0));
    else if (kind == TD_REC_PLAYLIST)
        songs_open_src_in(&lib_td, LS_PLAYLISTS, deque_at(q, 0), a->title);
    else
        album_open_src(&lib_td, 0, deque_at(q, 0));
    deque_destroy(q);
}

void lvtd_shelf_open(const lvtd_shelf *s, int cell) {
    const lvtd_cell_t *c;
    td_album_t a;
    if (cell < 0 || cell >= s->data.n) return;
    c = &s->album[cell];
    if (s->src) {
        s->src->open(c, s->kind[cell]);
        return;
    }
    memset(&a, 0, sizeof a);
    td_str_copy(a.id, sizeof a.id, c->id);
    td_str_copy(a.title, sizeof a.title, c->title);
    td_str_copy(a.artist, sizeof a.artist, c->artist);
    td_str_copy(a.artist_id, sizeof a.artist_id, c->artist_id);
    td_str_copy(a.cover, sizeof a.cover, c->cover);
    a.tracks = c->tracks, a.seconds = c->seconds, a.year = c->year;
    a.hires = c->hires, a.flags = c->flags;
    lvtd_open_rec(&a, s->kind[cell]);
}

void lvtd_tap_from(int arg) {
    lvu_morph from;
    if (lvc_cell_box(arg, &from)) lvh_morph_arm_from(&from);
}

void lvtd_shelf_end(lvtd_shelf *s) {
    int i;
    if (!s->win) return; /* never begun, or ended */
    for (i = 0; i < SHELF_POOL; ++i)
        if (pool[i].of == s) pool[i].of = (lvtd_shelf *)0;
    free(s->album);
    free(s->over_px);
    memset(s, 0, sizeof *s);
    if (--shelves > 0) return;
    for (i = 0; i < SHELF_POOL; ++i) free(pool[i].px);
    free(place_px), place_px = (unsigned *)0;
    memset(pool, 0, sizeof pool);
}

/* The songs. */
static unsigned *song_px(const lvtd_songs *s, int k) { return s->px ? s->px + k * SONG_PX : (unsigned *)0; }

static void songs_rows(lvtd_songs *s) {
    int k;
    s->data.playing = -1;
    for (k = 0; k < s->data.n; ++k) {
        void *r = lvtd_songs_row(s, k);
        ls_row_t x;
        memset(&x, 0, sizeof x);
        s->s.src->row(s->s.src, r, &x);
        s->data.row[k].px = song_px(s, s->art[k] == ART_YES ? k : LVC_SONGS_MAX);
        s->data.row[k].title = songs_name(r);
        s->data.row[k].sub = cc_str(r, REC_ARTIST);
        s->data.row[k].star = x.fav;
        if (s->s.src->playing(s->s.src, r)) s->data.playing = k;
    }
}

void lvtd_songs_begin(lvtd_songs *s, void *win) {
    memset(s, 0, sizeof *s);
    s->win = win, s->s.src = &lib_td, s->s.which = LS_SONGS;
}

void lvtd_songs_set(lvtd_songs *s, const char *head, void *fresh) {
    unsigned n = fresh ? deque_size(fresh) : 0, was = s->list ? deque_size(s->list) : 0;
    if (n && !s->px) {
        s->px = calloc((LVC_SONGS_MAX + 1) * SONG_PX, 4);
        s->place = placeholder(s->win, song_px(s, LVC_SONGS_MAX), LIST_ART, LIST_R);
    }
    if (!n || !ls_same_list(s->list, was, fresh, n))
        memset(s->art, ART_ASK, sizeof s->art), ls_cover_reset(&s->s.covers);
    if (s->list) deque_destroy(s->list);
    s->list = fresh;
    s->data.n = m1_min((int)n, s->max ? s->max : LVC_SONGS_MAX);
    s->data.head = head;
    songs_rows(s);
}

void *lvtd_songs_row(const lvtd_songs *s, int row) {
    return row >= 0 && row < s->data.n ? deque_at(s->list, (unsigned)row) : (void *)0;
}

static lvtd_songs *tapped __attribute__((section(".scratch"))); /* the list tapped_start plays from */

static int tapped_start(int at, int how, void (*open)(void *queue, int idx, int cls)) {
    return lsrc_play(&tapped->s, CLASS_ALL_SONGS, tapped->list, at, how, open);
}

int lvtd_songs_tap(lvtd_songs *s, int sub, lvp_start_t start) {
    int k = sub & ~LVC_SONGS_DOTS;
    void *rec = lvtd_songs_row(s, k);
    char url[80];
    if (!rec) return 0;
    if (!start) tapped = s, start = tapped_start;
    if (sub & LVC_SONGS_DOTS) {
        rowmenu_t *rm = lvt_sheet(s->win);
        rowmenu_set_remove(rm, (rowmenu_remove_fn)0);
        return rowmenu_open_src(rm, k, rec, (rowmenu_add_fn)0, s->s.src);
    }
    if (lsrc_cover(&s->s, rec, cc_album_key(rec), url) != 1) url[0] = 0;
    lvp_lend(url);
    if (!lvp_play(s->win, (void *)0, -1, start, k, SO_KEEP)) start(k, SO_KEEP, pod_start_player);
    return 0;
}

int lvtd_songs_work_burst(lvtd_songs *s, unsigned t0, int *left) {
    int k, was = s->data.playing, did = 0;
    if (!s->data.n || *left <= 0 || time_now_ms() - t0 >= LVTD_BURST_MS) return 0;
    if (cover_place_stale(s->place)) {
        s->place = placeholder(s->win, song_px(s, LVC_SONGS_MAX), LIST_ART, LIST_R);
        lvc_redraw();
        return 1;
    }
    songs_rows(s);
    if (s->data.playing != was) {
        lvc_redraw();
        return 1;
    }
    if (ls_cover_due(&s->s.covers))
        for (k = 0; k < s->data.n; ++k)
            if (s->art[k] == ART_WAIT) s->art[k] = ART_ASK;
    for (k = 0; s->px && k < s->data.n && *left > 0 && time_now_ms() - t0 < LVTD_BURST_MS; ++k) {
        void *r = lvtd_songs_row(s, k);
        char url[80];
        int got;
        if (s->art[k] != ART_ASK) continue;
        got = lsrc_cover(&s->s, r, cc_album_key(r), url);
        s->art[k] = !got ? ART_WAIT : ART_NONE;
        --*left;
        if (got != 1 || !cc_decode(s->win, url, 1, LIST_ART, 1, song_px(s, k))) break;
        lvh_round(song_px(s, k), LIST_ART, LIST_R);
        s->art[k] = ART_YES;
        did = 1;
    }
    if (did) {
        songs_rows(s);
        lvc_redraw();
    }
    return did;
}

int lvtd_songs_work(lvtd_songs *s) {
    int left = LVTD_BURST_MAX;
    return lvtd_songs_work_burst(s, time_now_ms(), &left);
}

void lvtd_songs_retry(lvtd_songs *s) {
    int k;
    if (!s->win) return;
    ls_cover_reset(&s->s.covers);
    for (k = 0; k < s->data.n; ++k)
        if (s->art[k] == ART_NONE || s->art[k] == ART_WAIT) s->art[k] = ART_ASK;
}

void lvtd_songs_end(lvtd_songs *s) {
    if (s->list) deque_destroy(s->list);
    lsrc_end(&s->s);
    free(s->px);
    memset(s, 0, sizeof *s);
}
