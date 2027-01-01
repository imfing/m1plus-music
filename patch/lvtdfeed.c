#include "offsets.inc"
#include "stock.h"
#include "home.h"
#include "common.h"
#include "entries.h"
#include "albums.h"
#include "playlists.h"
#include "covercache.h"
#include "grid.h"
#include "i18n.h"
#include "tdsrc.h"
#include "lvtd.h"
#include "lvtdfeed.h"

#define FEED_NEAR 150 /* px out of view where the covers are loaded already */
#define FEED_GAP 12 /* under what has no room of its own below */
#define PIC_PX (LVC_PIC_H * LVC_PIC_H)

enum { ROW_GAP, ROW_HEAD, ROW_SHELF, ROW_SONGS, ROW_TILES, ROW_LINK };
enum { ART_ASK, ART_WAIT, ART_DONE };

static const td_group_t *group_of(const lvtd_feed *f, int row) { return &f->feed.group[f->row[row].group]; }

static void add_row(lvtd_feed *f, int what, int group, int k) {
    if (f->rows >= LVTD_FEED_ROWS) return;
    f->row[f->rows].what = (unsigned char)what, f->row[f->rows].group = (short)group, f->row[f->rows].k = (short)k;
    ++f->rows;
}

void lvtd_feed_begin(lvtd_feed *f, void *win, const char *key, int at, int max) {
    memset(f, 0, sizeof *f);
    f->win = win, f->at = at, f->max = max;
    td_str_copy(f->key, sizeof f->key, key);
    f->shelf = calloc((unsigned)max, sizeof *f->shelf);
}

int lvtd_feed_ask(lvtd_feed *f) {
    if (tda_may_fetch(TD_K_FEED, f->key)) tda_fetch_feed(f->key);
    return tda_state(TD_K_FEED, f->key, (int *)0);
}

/* The picture's corners are the tile's: only those on the left are cut. */
static void pic_corners(unsigned *px) {
    static unsigned keep[PIC_PX] __attribute__((section(".scratch")));
    int y;
    memcpy(keep, px, sizeof keep);
    lvh_round(px, LVC_PIC_H, LVC_PIC_R);
    for (y = 0; y < LVC_PIC_H; ++y)
        memcpy(px + y * LVC_PIC_H + LVC_PIC_H / 2, keep + y * LVC_PIC_H + LVC_PIC_H / 2, LVC_PIC_H / 2 * sizeof *px);
}

static void tiles_place(lvtd_feed *f) {
    unsigned *px = f->pic + TD_GROUP_MAX * PIC_PX;
    int i;
    if (!cc_decode(f->win, GRID_PLACEHOLDER, 0, LVC_PIC_H, 1, px))
        for (i = 0; i < PIC_PX; ++i) px[i] = GRID_GREY;
    pic_corners(px);
    f->place = cover_place_kind();
}

static void read_tiles(lvtd_feed *f, int g) {
    const td_group_t *gr = &f->feed.group[g];
    int k, n = gr->n > 1 ? gr->n & ~1 : gr->n; /* (whole lines of two) */
    if (!f->pic) f->pic = calloc((TD_GROUP_MAX + 1) * PIC_PX, 4);
    memset(f->art, ART_ASK, sizeof f->art);
    ls_cover_reset(&f->covers);
    if (f->pic) tiles_place(f);
    f->tiles.tile = f->tile, f->tiles.n = n, f->tiles.pics = 1;
    for (k = 0; k < n; ++k) {
        memset(&f->tile[k], 0, sizeof f->tile[k]);
        f->tile[k].name = f->feed.item[gr->first + k].title;
        f->tile[k].px = f->pic ? f->pic + TD_GROUP_MAX * PIC_PX : (const unsigned *)0;
    }
    add_row(f, ROW_TILES, g, 0);
    add_row(f, ROW_GAP, g, 0);
}

static void read_songs(lvtd_feed *f, int g) {
    const td_group_t *gr = &f->feed.group[g];
    lvtd_songs *s = &f->songs[f->nsongs];
    if (f->nsongs >= LVTD_FEED_SONGS) return;
    if (!s->win) lvtd_songs_begin(s, f->win), s->max = LVTD_FEED_ROOM;
    lvtd_songs_set(s, gr->title, tds_tracks_list(&f->feed.track[gr->first], gr->n));
    s->data.no_all = !gr->more[0];
    if (s->data.n) add_row(f, ROW_SONGS, g, f->nsongs++);
}

static void read_shelf(lvtd_feed *f, int g) {
    const td_group_t *gr = &f->feed.group[g];
    lvtd_shelf *s = &f->shelf[f->nshelf];
    int k;
    if (!f->shelf || f->nshelf >= f->max) return;
    if (!s->win) lvtd_shelf_begin(s, f->win), s->data.at = f->at + f->nshelf;
    if (s->data.head && strcmp(f->shelf_title[f->nshelf], gr->title)) lvc_shelf_to(s->data.at, 0);
    td_str_copy(f->shelf_title[f->nshelf], sizeof f->shelf_title[0], gr->title);
    s->max = gr->more[0] ? LVTD_SHELF_FEW : 0;
    lvtd_shelf_over(s, gr->about[0] ? gr->title : "", gr->about_cover);
    for (k = gr->first; k < gr->first + gr->n; ++k)
        if (f->feed.kind[k] == TD_REC_PLAYLIST && !f->feed.item[k].artist[0] && f->feed.item[k].tracks)
            lvtd_tracks_line(&f->feed.item[k]);
    lvtd_shelf_set_mixed(s, gr->about[0] ? gr->about : gr->title, &f->feed.item[gr->first], &f->feed.kind[gr->first],
                         gr->n);
    s->data.no_all = !gr->more[0];
    add_row(f, ROW_SHELF, g, f->nshelf++);
}

void lvtd_feed_read(lvtd_feed *f) {
    unsigned ver = tda_feed_ver(f->key);
    int g, k, st = tda_state(TD_K_FEED, f->key, (int *)0);
    td_feed_t was = f->feed;
    if (st != TD_ST_LOAD) f->whole = 1;
    if (!ver || ver == f->ver) return;
    if (!tda_feed(f->key, &f->feed) && was.groups) { /* no memory for it: the old one stays */
        f->feed = was;
        return;
    }
    f->ver = ver, f->rows = f->nshelf = f->nsongs = 0;
    for (g = 0; g < f->feed.groups; ++g) {
        const td_group_t *gr = &f->feed.group[g];
        if (gr->look == TD_FG_TILES) {
            read_tiles(f, g);
        } else if (gr->look == TD_FG_TRACKS) {
            read_songs(f, g);
        } else if (gr->look == TD_FG_LINKS) {
            if (gr->title[0]) add_row(f, ROW_HEAD, g, 0);
            for (k = 0; k < gr->n; ++k) add_row(f, ROW_LINK, g, k);
        } else
            read_shelf(f, g);
    }
    for (k = f->nshelf; f->shelf && k < f->max; ++k) lvtd_shelf_end(&f->shelf[k]);
    for (k = f->nsongs; k < LVTD_FEED_SONGS; ++k)
        if (f->songs[k].win) lvtd_songs_end(&f->songs[k]);
    tda_free_feed(&was);
}

void lvtd_feed_item(const lvtd_feed *f, int row, lvc_item *out) {
    int k;
    if (row < 0 || row >= f->rows) return;
    k = f->row[row].k;
    out->kind = LVC_CUSTOM;
    switch (f->row[row].what) {
    case ROW_GAP:
        out->kind = LVC_GAP, out->max_v = FEED_GAP;
        break;
    case ROW_HEAD:
        out->kind = LVC_HDR, out->title = group_of(f, row)->title;
        break;
    case ROW_LINK:
        out->kind = LVC_ROW, out->tail = LVC_TAIL_CHEVRON;
        out->title = f->feed.item[group_of(f, row)->first + k].title;
        break;
    case ROW_SHELF:
        out->tail = LVC_CUST_SHELF, out->max_v = lvtd_shelf_h(&f->shelf[k]), out->extra = &f->shelf[k].data;
        break;
    case ROW_SONGS:
        out->tail = LVC_CUST_SONGS, out->max_v = LVC_SONGS_H(f->songs[k].data.n), out->extra = &f->songs[k].data;
        break;
    case ROW_TILES:
        out->tail = LVC_CUST_TILES, out->max_v = LVC_PICS_H(f->tiles.n), out->extra = &f->tiles;
        break;
    }
}

void lvtd_list_open(int ex, const char *path, const char *title) {
    void *scope = tds_explore_scope(ex, path, title);
    if (!scope) return;
    switch (ex) {
    case TD_EX_NEW_ALBUMS:
    case TD_EX_TOP_ALBUMS:
    case TD_EX_RISING_ALBUMS:
    case TD_EX_GENRE_ALBUMS:
    case TD_EX_MORE_ALBUMS:
        albums_open_src(&lib_td, deque_at(scope, 0));
        break;
    case TD_EX_NEW_TRACKS:
    case TD_EX_TOP_TRACKS:
    case TD_EX_RISING_TRACKS:
    case TD_EX_GENRE_TRACKS:
    case TD_EX_MORE_TRACKS:
        songs_open_src_in(&lib_td, LS_SONGS, deque_at(scope, 0), title);
        break;
    default:
        playlists_open_src_in(&lib_td, deque_at(scope, 0));
    }
    deque_destroy(scope);
}

static void open_more(const td_group_t *g) {
    int ex = g->look == TD_FG_TRACKS          ? TD_EX_MORE_TRACKS
             : g->kinds == 1u << TD_REC_ALBUM ? TD_EX_MORE_ALBUMS
             : g->kinds == 1u << TD_REC_MIX   ? TD_EX_MORE_MIXES
                                              : TD_EX_MORE_PLAYLISTS;
    if (g->more[0]) lvtd_list_open(ex, g->more, g->about[0] ? g->about : g->title);
}

int lvtd_feed_tap(lvtd_feed *f, int row, int sub) {
    int k, at;
    if (row < 0 || row >= f->rows) return 0;
    k = f->row[row].k, at = group_of(f, row)->first;
    if (f->row[row].what == ROW_LINK) {
        lvtd_page_open(f->feed.item[at + k].artist, f->feed.item[at + k].title);
    } else if (sub < 0) {
        return 0;
    } else if (f->row[row].what == ROW_TILES && sub < f->tiles.n) {
        lvtd_open_rec(&f->feed.item[at + sub], f->feed.kind[at + sub]);
    } else if (sub == LVC_SHELF_ALL) {
        open_more(group_of(f, row));
    } else if (f->row[row].what == ROW_SHELF) {
        lvtd_shelf_open(&f->shelf[k], sub);
    } else if (f->row[row].what == ROW_SONGS) {
        return lvtd_songs_tap(&f->songs[k], sub, (lvp_start_t)0);
    }
    return 0;
}

static int tiles_work(lvtd_feed *f, const td_album_t *a, unsigned t0, int *left) {
    int k, got, did = 0;
    if (!f->pic || *left <= 0 || time_now_ms() - t0 >= LVTD_BURST_MS) return 0;
    if (cover_place_stale(f->place)) {
        tiles_place(f);
        lvc_redraw();
        return 1;
    }
    if (ls_cover_due(&f->covers))
        for (k = 0; k < f->tiles.n; ++k)
            if (f->art[k] == ART_WAIT) f->art[k] = ART_ASK;
    for (k = 0; k < f->tiles.n && *left > 0 && time_now_ms() - t0 < LVTD_BURST_MS; ++k) {
        char url[80] = "file://";
        unsigned *px = f->pic + k * PIC_PX;
        if (f->art[k] != ART_ASK) continue;
        got = tda_cover_get(a[k].cover, url + 7, sizeof url - 7);
        f->art[k] = !got && ls_cover_wait(&f->covers) ? ART_WAIT : ART_DONE;
        --*left;
        if (got != 1 || !cc_decode(f->win, url, 1, LVC_PIC_H, 1, px)) break;
        pic_corners(px);
        f->tile[k].px = px;
        did = 1;
    }
    if (did) lvc_redraw();
    return did;
}

int lvtd_feed_work_burst(lvtd_feed *f, int first, unsigned t0, int *left) {
    int i, did = 0;
    for (i = 0; i < f->rows && *left > 0 && time_now_ms() - t0 < LVTD_BURST_MS; ++i) {
        int what = f->row[i].what, k = f->row[i].k;
        if ((what != ROW_SHELF && what != ROW_SONGS && what != ROW_TILES) || !lvc_item_near(first + i, FEED_NEAR))
            continue;
        if (what == ROW_SHELF   ? lvtd_shelf_work_burst(&f->shelf[k], t0, left)
            : what == ROW_SONGS ? lvtd_songs_work_burst(&f->songs[k], t0, left)
                                : tiles_work(f, &f->feed.item[group_of(f, i)->first], t0, left))
            did = 1;
    }
    return did;
}

int lvtd_feed_work(lvtd_feed *f, int first) {
    int left = LVTD_BURST_MAX;
    return lvtd_feed_work_burst(f, first, time_now_ms(), &left);
}

void lvtd_feed_retry(lvtd_feed *f) {
    int k;
    if (!f->win) return;
    ls_cover_reset(&f->covers);
    for (k = 0; k < f->tiles.n; ++k)
        if (f->art[k] == ART_WAIT || (f->art[k] == ART_DONE && f->pic && f->tile[k].px != f->pic + k * PIC_PX))
            f->art[k] = ART_ASK;
    for (k = 0; k < f->nshelf; ++k) lvtd_shelf_retry(&f->shelf[k]);
    for (k = 0; k < f->nsongs; ++k) lvtd_songs_retry(&f->songs[k]);
}

void lvtd_feed_end(lvtd_feed *f) {
    int k;
    for (k = 0; f->shelf && k < f->max; ++k) lvtd_shelf_end(&f->shelf[k]);
    for (k = 0; k < LVTD_FEED_SONGS; ++k)
        if (f->songs[k].win) lvtd_songs_end(&f->songs[k]);
    free(f->shelf), free(f->pic);
    tda_free_feed(&f->feed);
    memset(f, 0, sizeof *f);
}
