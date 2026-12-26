/* The LVGL Queue, stock side: the play queue as the layer's model, what a tap does and the covers (docs/modules/lvgl-player.md
 * "Queue", docs/modules/queue.md). patch/lvgl/lvque.c draws and moves it; the rules are patch/queuepage.c's
 * (patch/queueshare.h).
 *
 * A row's record is read when it is drawn and never kept: a queue that was replaced (another pointer, size or first
 * record) reads as empty rows until the next look, every LVK_LOOK_MS, reads it again. Pictures are tiles keyed by what
 * they are of (an album, a show, a book, a server's track), so that rows share them and a reload moves none.
 */
#include "offsets.inc"
#include "stock.h"
#include "home.h"
#include "common.h"
#include "entries.h"
#include "covercache.h"
#include "favset.h"
#include "grid.h"
#include "i18n.h"
#include "podcasts.h"
#include "books.h"
#include "sbapi.h"
#include "libsrc.h"
#include "sbsrc.h"
#include "picker.h"
#include "rowmenu.h"
#include "qhist.h"
#include "upnext.h"
#include "songops.h"
#include "lvhost.h"
#include "queueshare.h"
#include "fnv.h"

#define LVK_LOOK_MS 500
#define LVK_TILES 16 /* more than the rows that can be in view */
enum { LVK_NONE, LVK_HAS, LVK_WAIT }; /* a tile without a picture, with one, with a server's on its way */
enum { LVK_FAV = 10, LVK_ADD, LVK_ALBUM, LVK_ARTIST }; /* extra Queue / History sheet action ids */

static struct {
    void *win;
    int on;
    void *list, *first;
    unsigned count;
    int row, base, fold; /* the playing row, the first Up Next one */
    int hok; /* the playing track is one History is kept for */
    qh_entry *he; /* History without the playing song, newest first, or NULL */
    char head[200], place[64];
    int mode; /* stock's play mode, plus 0x100 while Shuffle is on */
    unsigned mid; /* the identity of the row the sheet is for: its path string */
    int menu_row, menu_base;
    unsigned grab_mid; /* ... and of the one a finger lifted, Up Next beginning at grab_base */
    int grab_base;
    unsigned next; /* the next look */
    qp_art_t art;
    unsigned *tex; /* the tiles, the placeholder, the header's cover */
    struct {
        unsigned key, used;
        int state;
    } tile[LVK_TILES];
    unsigned clock;
    unsigned hkey, fav_gen;
    int hstate;
    char title[256], artist[256];
    lyq_model m;
} lvk __attribute__((section(".scratch")));

#define LVK_SIDE (LIST_ART * LIST_ART)
static unsigned *lvk_px(int i) { return lvk.tex + i * LVK_SIDE; }
static unsigned *lvk_blank(void) { return lvk_px(LVK_TILES); }
static unsigned *lvk_head(void) { return lvk_px(LVK_TILES + 1); }

static int lvk_valid(void) { return grid_list_same(*(void **)PLAY_QUEUE, lvk.list, lvk.count, lvk.first); }

/* The queue index of row a (negative: the block's earlier tracks). */
static int lvk_at(int a) { return a < 0 ? lvk.row + a : lvk.base + a; }

/* History's entry of the block row a, NULL when the block is not History's. */
static const qh_entry *lvk_hent(int a) {
    return a < 0 && lvk.he && -a <= lvk.m.hist ? &lvk.he[-a - 1] : (const qh_entry *)0;
}

/* Row a's record; NULL when the queue is not the one that was read, and for History's rows. */
static void *lvk_rec(int a) {
    int i = lvk_at(a);
    if ((a < 0 && lvk.he) || !lvk_valid() || i < 0 || (unsigned)i >= lvk.count) return (void *)0;
    return deque_at(lvk.list, (unsigned)i);
}

static unsigned lvk_key(void *rec) {
    const char *path = cc_str(rec, REC_PATH);
    unsigned k, h[2];
    if ((k = pc_show_of(path)) != 0 || (k = bk_book_of(path)) != 0) return k | 1;
    if (qp_srv(rec)) return (unsigned)I(rec, REC_ID) * 2654435761u | 1;
    if (!*cc_str(rec, REC_ALBUM)) { /* (no tags: the file's own, or its folder queue would share one) */
        so_song_key(rec, h);
        return h[0] | 1;
    }
    return cc_album_key(rec) | 1;
}

static unsigned lvk_hist_key(const qh_entry *e) {
    const char *p;
    unsigned h = FNV_SEED;
    if (e->ckey) return e->ckey | 1;
    for (p = e->path; *p; ++p) h = (h ^ (unsigned char)*p) * FNV_PRIME;
    return h | 1;
}

static int lvk_find(unsigned key) {
    int i;
    for (i = 0; i < LVK_TILES; ++i)
        if (lvk.tile[i].key == key) return i;
    return -1;
}

static void lvk_row(int a, lyq_row *out) {
    const qh_entry *e = lvk_hent(a);
    void *rec = lvk_rec(a);
    int i;
    out->title = out->sub = "", out->star = 0, out->art = lvk_blank();
    if (e) {
        out->title = qp_htext(e), out->sub = e->artist;
    } else if (rec) {
        out->title = qp_text(rec), out->sub = cc_str(rec, REC_ARTIST);
        out->star = !qp_srv(rec) && !qp_stream() && fs_has_rec(rec);
    } else
        return;
    i = lvk_find(e ? lvk_hist_key(e) : lvk_key(rec));
    if (i < 0) return;
    lvk.tile[i].used = ++lvk.clock;
    if (lvk.tile[i].state == LVK_HAS) out->art = lvk_px(i);
}

/* ---------------------------------------------------------------------------
 * The covers.
 */
/* rec's picture, side x side at px: LVK_HAS, LVK_NONE, or LVK_WAIT while the server's is on its way. */
static int lvk_picture(void *rec, unsigned side, int radius, unsigned *px) {
    const char *path = cc_str(rec, REC_PATH), *file;
    char url[120];
    int r;
    if (pc_is_path(path))
        file = qp_ep_url(&lvk.art, rec);
    else if (bk_is_path(path))
        file = qp_book_url(&lvk.art, rec);
    else if (qp_srv(rec)) {
        memcpy(url, "file://", 8);
        r = sba_rec_cover(rec, url + 7, sizeof url - 7);
        if (r == 0) return LVK_WAIT;
        file = r == 1 ? url : (const char *)0;
    } else if (qp_stream())
        return LVK_NONE;
    else
        file = cc_url(url, qp_key(&lvk.art, rec, lvk.fold));
    if (!file || !cc_decode(lvk.win, file, 1, side, 1, px)) return LVK_NONE;
    lvh_round(px, (int)side, radius);
    return LVK_HAS;
}

static void lvk_placeholder(unsigned side, int radius, unsigned *px) {
    unsigned i;
    for (i = 0; i < side * side; ++i) px[i] = GRID_GREY;
    cc_decode(lvk.win, GRID_PLACEHOLDER, 0, side, 1, px);
    lvh_round(px, (int)side, radius);
}

/* History's picture: its key's cache file, else its album's. */
static int lvk_hist_picture(const qh_entry *e, unsigned *px) {
    char url[80];
    const char *file = cc_url(url, qp_hkey(&lvk.art, e));
    if (!file || !cc_decode(lvk.win, file, 1, LIST_ART, 1, px)) return LVK_NONE;
    lvh_round(px, LIST_ART, LIST_R);
    return LVK_HAS;
}

/* One picture, the first row in view without one, into the tile drawn longest ago. 1 when it did something. */
static int lvk_load(void) {
    int first, last, a, i, old;
    const qh_entry *e;
    unsigned key;
    void *rec;
    if (!lyq_window(&first, &last)) return 0;
    for (a = first; a <= last; ++a) {
        e = lvk_hent(a), rec = lvk_rec(a);
        if (!e && !rec) return 0;
        key = e ? lvk_hist_key(e) : lvk_key(rec);
        if (lvk_find(key) >= 0) continue;
        for (old = 0, i = 1; i < LVK_TILES; ++i)
            if (lvk.tile[i].used < lvk.tile[old].used) old = i;
        lvk.tile[old].key = key, lvk.tile[old].used = ++lvk.clock;
        lvk.tile[old].state = e ? lvk_hist_picture(e, lvk_px(old)) : lvk_picture(rec, LIST_ART, LIST_R, lvk_px(old));
        lyq_redraw();
        return 1;
    }
    return 0;
}

/* The playing track's cover. */
static void lvk_header_art(void *rec) {
    unsigned key = rec ? lvk_key(rec) : 0;
    if (key == lvk.hkey && lvk.hstate != LVK_WAIT) return;
    lvk.hkey = key;
    lvk.hstate = rec ? lvk_picture(rec, LYQ_COVER, LYQ_COVER_R, lvk_head()) : LVK_NONE;
    if (lvk.hstate != LVK_HAS) lvk_placeholder(LYQ_COVER, LYQ_COVER_R, lvk_head());
}

/* ---------------------------------------------------------------------------
 * Reading the queue.
 */
static int lvk_playing_row(void) {
    int pos = mclGetPlayPos();
    return pos >= 0 && (unsigned)pos < lvk.count ? pos : -1;
}

static int lvk_mode(void) { return mclGetPlayMode() | (pod_shuffle_on() ? 0x100 : 0); }

/* Clear and the edits, the pills: what can change without the queue. 1 when the model changed. */
static int lvk_marks(void) {
    int on = qp_can_edit((unsigned)lvk.m.n), mode = mclGetPlayMode(), shuffle = pod_shuffle_on(),
        repeat = mode == MODE_REPEAT_ALL   ? 1
                 : mode == MODE_REPEAT_ONE ? 2
                                           : 0;
    int changed = on != lvk.m.clear || shuffle != lvk.m.shuffle || repeat != lvk.m.repeat;
    lvk.m.clear = lvk.m.edit = on, lvk.m.shuffle = shuffle, lvk.m.repeat = repeat;
    lvk.mode = lvk_mode();
    return changed;
}

static void lvk_hfree(void) {
    if (lvk.he) qhist_free(lvk.he);
    lvk.he = (qh_entry *)0;
}

/* The block above the header: folder playback's earlier tracks under the folder's name, else History. */
static void lvk_block(void) {
    int n = 0;
    lvk_hfree();
    lvk.hok = qp_hshow_row(lvk.list, lvk.row, lvk.fold);
    if (lvk.hok) lvk.he = qp_hread(lvk.list, lvk.row, &n);
    lvk.m.history = lvk.he != (qh_entry *)0;
    lvk.m.hist = lvk.fold ? lvk.row : n;
    lvk.head[0] = lvk.place[0] = 0;
    lvk.m.head = lvk.head, lvk.m.place = (const char *)0;
    if (lvk.m.history)
        snprintf(lvk.head, sizeof lvk.head, "%s", TR("History"));
    else if (lvk.fold) {
        if (lvk.m.hist) qp_folder(cc_str(deque_at(lvk.list, (unsigned)lvk.row), REC_PATH), lvk.head, sizeof lvk.head);
        snprintf(lvk.place, sizeof lvk.place, TR("%d of %d"), lvk.row + 1, (int)lvk.count);
        lvk.m.place = lvk.place;
    }
}

/* The queue again. keep: the page stays where it is from the header. */
static void lvk_read(int keep) {
    void *list = *(void **)PLAY_QUEUE, *rec;
    lvk.list = lvk.first = (void *)0, lvk.count = 0;
    if (list) lvk.count = deque_size(list);
    if (lvk.count) lvk.list = list, lvk.first = deque_at(list, 0);
    lvk.row = lvk_playing_row();
    lvk.base = lvk.row + 1;
    lvk.art.queued = lvk.count;
    lvk.fold = qp_fold_row(lvk.list, lvk.row);
    lvk.m.n = lvk.count > (unsigned)lvk.base ? (int)lvk.count - lvk.base : 0;
    lvk_block();
    lvk_marks();
    rec = lvk.list && lvk.row >= 0 ? deque_at(lvk.list, (unsigned)lvk.row) : cc_playing();
    lvk.m.fav = lvp_fav(rec);
    lvk.m.podcast = rec && pc_is_path(cc_str(rec, REC_PATH));
    lvk.m.more = rec && !bk_is_path(cc_str(rec, REC_PATH)) && !qp_stream();
    lvk.fav_gen = sba_gen();
    snprintf(lvk.title, sizeof lvk.title, "%s", rec ? qp_text(rec) : "");
    snprintf(lvk.artist, sizeof lvk.artist, "%s", rec ? cc_str(rec, REC_ARTIST) : "");
    lvk_header_art(rec);
    lyq_changed(keep);
}

/* What the player does under the page. */
static void lvk_look(void) {
    int i, any = 0;
    if (!lvk_valid())
        lvk_read(1);
    else if (((lvk.mode ^ lvk_mode()) & 0x100) != 0)
        lvk_read(0); /* (Shuffle reorders the queue) */
    else if (lvk_playing_row() != lvk.row || qp_fold_row(lvk.list, lvk.row) != lvk.fold ||
             qp_hshow_row(lvk.list, lvk.row, lvk.fold) != lvk.hok)
        lvk_read(1);
    else if (lvk_marks())
        lyq_changed(1);
    for (i = 0; i < LVK_TILES; ++i) /* a server's cover may be there now */
        if (lvk.tile[i].key && lvk.tile[i].state == LVK_WAIT) lvk.tile[i].key = 0, any = 1;
    if (lvk.fav_gen != sba_gen()) {
        void *rec = lvk.list && lvk.row >= 0 ? deque_at(lvk.list, (unsigned)lvk.row) : cc_playing();
        int pod = rec && pc_is_path(cc_str(rec, REC_PATH)), nf = lvp_fav(rec);
        lvk.fav_gen = sba_gen();
        if (nf != lvk.m.fav || pod != lvk.m.podcast) lvk.m.fav = nf, lvk.m.podcast = pod, any = 1;
    }
    if (lvk.hstate == LVK_WAIT) lvk_header_art(cc_playing()), any = 1;
    if (any) lyq_redraw();
}

int lvk_work(void) {
    unsigned now;
    if (!lvk.on) return 0;
    if (!lyq_up()) {
        lvk_drop();
        return 0;
    }
    now = time_now_ms();
    if ((int)(now - lvk.next) >= 0) {
        lvk.next = now + LVK_LOOK_MS;
        lvk_look();
    }
    return lvk_load();
}

void lvk_front(void) {
    if (!lvk.on) return;
    lvk_read(1);
}

int lvk_on(void) { return lvk.on; }

static struct {
    void *q; /* backup deque of removed/cleared stSongInfo records */
    int at, base, single;
} lvk_undo __attribute__((section(".scratch")));

static void lvk_undo_drop(void) {
    if (lvk_undo.q) deque_destroy(lvk_undo.q);
    memset(&lvk_undo, 0, sizeof lvk_undo);
}

static int lvk_undo_save(unsigned from, unsigned n, int single) {
    void *q;
    unsigned i;
    lvk_undo_drop();
    if (!lvk.list || !n || from + n > lvk.count) return 0;
    q = _create_deque("stSongInfo");
    if (!q) return 0;
    deque_init(q);
    for (i = 0; i < n; ++i) {
        _deque_push_back(q, deque_at(lvk.list, from + i));
        if (deque_size(q) != i + 1) break;
    }
    if (deque_size(q) != n) {
        deque_destroy(q);
        return 0;
    }
    lvk_undo.q = q, lvk_undo.at = (int)from, lvk_undo.base = lvk.base, lvk_undo.single = single;
    return 1;
}

static void lvk_undo_run(void) {
    void *q = lvk_undo.q;
    int at = lvk_undo.at, single = lvk_undo.single, r;
    lvk_undo.q = (void *)0;
    if (!q) return;
    r = pod_queue_insert(q, 0);
    if (r == POD_INSERT_OK && single) {
        int pos = mclGetPlayPos();
        void *pq = *(void **)PLAY_QUEUE;
        unsigned sz = pq ? deque_size(pq) : 0;
        if (pos >= 0 && at > pos + 1 && (unsigned)at < sz) pod_queue_move((unsigned)(pos + 1), (unsigned)at);
    } else if (r != POD_INSERT_OK) {
        const char *msg = r == POD_INSERT_FULL     ? "Queue is full"
                          : r == POD_INSERT_MEMORY ? "Not enough memory"
                          : r == POD_INSERT_DLNA   ? "Not available while DLNA is on"
                                                   : (const char *)0;
        if (msg) lvh_toast(TR(msg), 2500);
    }
    deque_destroy(q);
    if (lvk.on) lvk_read(single ? 1 : 0);
}

static struct {
    char *raw;
    unsigned len;
} lvk_hundo __attribute__((section(".scratch")));

static void lvk_hundo_drop(void) {
    free(lvk_hundo.raw);
    lvk_hundo.raw = (char *)0, lvk_hundo.len = 0;
}

static void lvk_hundo_run(void) {
    char *raw = lvk_hundo.raw;
    unsigned len = lvk_hundo.len;
    lvk_hundo.raw = (char *)0, lvk_hundo.len = 0;
    if (!raw) return;
    qhist_restore(raw, len);
    free(raw);
    if (lvk.on) lvk_read(1);
}

void lvk_drop(void) {
    lvk_undo_drop();
    lvk_hundo_drop();
    if (!lvk.on) return;
    free(lvk.tex);
    lvk_hfree();
    cc_cmap_free(lvk.art.map);
    memset(&lvk, 0, sizeof lvk);
}

int lvk_open(void *win) {
    void *list = *(void **)PLAY_QUEUE;
    if (!list || !deque_size(list) || !cc_playing()) return -1;
    lvk_drop();
    lvk.tex = calloc((LVK_TILES + 1) * LVK_SIDE + LYQ_COVER * LYQ_COVER, 4);
    if (!lvk.tex) return -1;
    lvk.win = win, lvk.on = 1;
    lvk.next = time_now_ms() + LVK_LOOK_MS;
    fs_dirty(); /* (Now Playing's own star changes the favourites without calling us) */
    lvk_placeholder(LIST_ART, LIST_R, lvk_blank());
    lvk.m.title = lvk.title, lvk.m.artist = lvk.artist, lvk.m.cover = lvk_head();
    lvk.m.queue_word = TR("Queue"), lvk.m.clear_word = TR("Clear"), lvk.m.empty_word = TR("No upcoming songs");
    lvk.m.row = lvk_row;
    lvk_read(0);
    lyq_show(&lvk.m);
    return 0;
}

/* ---------------------------------------------------------------------------
 * What a tap does.
 */
static void lvk_play(int a) {
    const qh_entry *e = lvk_hent(a);
    if (e) {
        if (qp_hist_play(lvk.list, lvk.count, e)) lvk_read(0);
        return;
    }
    if (!lvk_rec(a)) return;
    if (qp_stream() && get_wifisignal() <= 0) {
        pod_toast(TR("Connect to Wi-Fi first"));
        return;
    }
    start_playqueue(lvk_at(a));
    *(unsigned char *)FORCE_REFRESH = 1;
    lvk_read(0);
}

static void lvk_add_choice(lvl_choice *c, int *n, const char *label, const char *icon, int id, int hair, int red) {
    lvl_choice *k = &c[(*n)++];
    memset(k, 0, sizeof *k);
    k->label = label, k->icon = icon, k->id = (short)id, k->hair = (unsigned char)hair, k->red = (unsigned char)red;
}

static void *lvk_hist_rec(const qh_entry *e) {
    unsigned i;
    for (i = 0; lvk_valid() && i < lvk.count; ++i) {
        void *qrec = deque_at(lvk.list, i);
        if (I(qrec, REC_CUE_START) == e->cue && !strcmp(cc_str(qrec, REC_PATH), e->path)) {
            void *one = so_row_deque(qrec);
            if (!one) pod_toast(TR("Not enough memory"));
            return one;
        }
    }
    return qp_hist_find(e);
}

static void lvk_fav_toggle(void *rec) {
    int was = fs_has_rec(rec) != 0;
    if (was)
        deleteMusicFromFav(rec);
    else
        lvp_fav_add(rec);
    fs_dirty();
    lvh_toast(TR(was ? "Removed from Favorites" : "Added to Favorites"), 1500);
}

static void lvk_menu(int a) {
    static lvl_choice c[8] __attribute__((section(".scratch")));
    int n = 0;
    if (a < 0) {
        const qh_entry *e = lvk_hent(a);
        int fav = 0;
        if (!e) {
            lvk_read(1);
            return;
        }
        if (qp_stream() || !pod_clear_ready()) {
            qp_edit_toast(!pod_clear_ready() ? POD_EDIT_DLNA : POD_EDIT_OK);
            return;
        }
        lvk.menu_row = a, lvk.menu_base = lvk.base, lvk.mid = lvk_hist_key(e);
        {
            unsigned i;
            int found = 0;
            for (i = 0; lvk_valid() && i < lvk.count; ++i) {
                void *qrec = deque_at(lvk.list, i);
                if (I(qrec, REC_CUE_START) == e->cue && !strcmp(cc_str(qrec, REC_PATH), e->path)) {
                    fav = fs_has_rec(qrec) != 0, found = 1;
                    break;
                }
            }
            if (!found) {
                void *one = qp_hist_find_quiet(e);
                if (one) {
                    fav = fs_has_rec(deque_at(one, 0)) != 0;
                    deque_destroy(one);
                }
            }
        }
        lvk_add_choice(c, &n, TR("Play Next"), "rm_ic_next", RMQ_NEXT, 0, 0);
        lvk_add_choice(c, &n, TR("Play After"), "rm_ic_after", RMQ_AFTER, 0, 0);
        lvk_add_choice(c, &n, TR(fav ? "Undo Favorite" : "Favorite"), fav ? "rm_ic_unfav" : "rm_ic_fav", LVK_FAV, 1, 0);
        lvk_add_choice(c, &n, TR("Add to Playlist"), "rm_ic_add", LVK_ADD, 0, 0);
        if (e->album[0]) lvk_add_choice(c, &n, TR("player_albuminfo"), "player_albuminfo", LVK_ALBUM, 1, 0);
        if (e->artist[0])
            lvk_add_choice(c, &n, TR("player_songerinfo"), "player_songerinfo", LVK_ARTIST, !e->album[0], 0);
        lvm_sheet(c, n, LYQ_PICK);
        return;
    }
    {
        void *rec = lvk_rec(a);
        const char *path, *alb, *art;
        int srv, spoken, fav, nav_hair = 1;
        if (!rec) {
            lvk_read(1);
            return;
        }
        if (lvk_marks()) lyq_changed(1); /* (the DLNA service may have started since the look) */
        if (!lvk.m.edit || a >= lvk.m.n) return;
        lvk.mid = (unsigned)I(rec, REC_PATH), lvk.menu_row = a, lvk.menu_base = lvk.base;
        path = cc_str(rec, REC_PATH), alb = cc_str(rec, REC_ALBUM), art = cc_str(rec, REC_ARTIST);
        srv = qp_srv(rec), spoken = pc_is_path(path) || bk_is_path(path);
        fav = !srv && !spoken && !qp_stream() && fs_has_rec(rec) != 0;
        lvk_add_choice(c, &n, TR("Play Next"), "rm_ic_next", RMQ_NEXT, 0, 0);
        lvk_add_choice(c, &n, TR("Play After"), "rm_ic_after", RMQ_AFTER, 0, 0);
        if (!srv && !spoken && !qp_stream()) {
            lvk_add_choice(c, &n, TR(fav ? "Undo Favorite" : "Favorite"), fav ? "rm_ic_unfav" : "rm_ic_fav", LVK_FAV, 1,
                           0);
            lvk_add_choice(c, &n, TR("Add to Playlist"), "rm_ic_add", LVK_ADD, 0, 0);
            if (*alb)
                lvk_add_choice(c, &n, TR("player_albuminfo"), "player_albuminfo", LVK_ALBUM, nav_hair, 0), nav_hair = 0;
            if (*art) lvk_add_choice(c, &n, TR("player_songerinfo"), "player_songerinfo", LVK_ARTIST, nav_hair, 0);
        }
        lvk_add_choice(c, &n, TR("Remove from Queue"), RM_RED_GLYPH, RMQ_REMOVE, 1, 1);
        lvm_sheet(c, n, LYQ_PICK);
    }
}

/* The track the sheet opened for must still be in its place, the play position where it was. */
static void lvk_pick(int act) {
    int a = lvk.menu_row, r = 0, saved = 0;
    if (a < 0) {
        const qh_entry *e = lvk_hent(a);
        if (e && lvk_hist_key(e) == lvk.mid) {
            if (act == LVK_ALBUM || act == LVK_ARTIST) {
                if (!pm_goto_names(e->album, e->artist, act == LVK_ARTIST)) pod_toast(TR("Not found"));
                return;
            }
            {
                void *one = lvk_hist_rec(e);
                if (one) {
                    if (act == LVK_FAV) {
                        lvk_fav_toggle(deque_at(one, 0));
                        deque_destroy(one);
                    } else if (act == LVK_ADD) {
                        int ok = picker_open_rec(CLASS_ALL_SONGS, deque_at(one, 0));
                        deque_destroy(one);
                        if (ok > 0) return;
                    } else {
                        int after = act == RMQ_AFTER;
                        r = upnext_add(one, after);
                        deque_destroy(one);
                        rowmenu_upnext_toast(r, after);
                    }
                }
            }
        }
        lvk_read(1);
        return;
    }
    {
        void *rec = lvk_rec(a);
        if (rec && lvk.base == lvk.menu_base && mclGetPlayPos() + 1 == lvk.base && a >= 0 && a < lvk.m.n &&
            (unsigned)I(rec, REC_PATH) == lvk.mid) {
            if (act == LVK_FAV) {
                lvk_fav_toggle(rec);
            } else if (act == LVK_ADD) {
                if (picker_open_rec(CLASS_ALL_SONGS, rec) > 0) return;
            } else if (act == LVK_ALBUM || act == LVK_ARTIST) {
                if (!pm_goto_names(cc_str(rec, REC_ALBUM), cc_str(rec, REC_ARTIST), act == LVK_ARTIST))
                    pod_toast(TR("Not found"));
                return;
            } else {
                if (act == RMQ_REMOVE) saved = lvk_undo_save((unsigned)(lvk.base + a), 1, 1);
                r = qp_row_act((unsigned)(lvk.base + a), (unsigned)lvk.base, lvk.count, (unsigned)lvk.m.n, act);
                if (act == RMQ_REMOVE && r == POD_EDIT_OK && saved)
                    lvh_toast_undo(TR("Removed from Queue"), TR("Undo"), 4000, lvk_undo_run);
                else if (saved)
                    lvk_undo_drop();
            }
        }
        lvk_read(1);
    }
}

static void lvk_grab(int a) {
    void *rec = lvk_rec(a);
    lvk.grab_mid = rec ? (unsigned)I(rec, REC_PATH) : 0, lvk.grab_base = lvk.base;
}

/* The lifted row is still the one that was lifted, and both places are still Up Next (the player may have gone on). */
static int lvk_held(int a, int to) {
    int pos = mclGetPlayPos(), from = lvk.grab_base + a;
    return lvk.grab_mid && lvk_valid() && from > pos && to > pos && from < (int)lvk.count && to < (int)lvk.count &&
           (unsigned)I(deque_at(lvk.list, (unsigned)from), REC_PATH) == lvk.grab_mid;
}

static void lvk_move(int a) {
    int from = lvk.grab_base + a, to = lvk.grab_base + lyq_drop_to(), r = 0;
    if (lvk_held(a, to)) {
        r = pod_queue_move((unsigned)from, (unsigned)to);
        qp_edit_toast(r);
    }
    lvk_read(1);
    lyq_dropped((r == POD_EDIT_OK ? to : from) - lvk.base, r == POD_EDIT_OK);
}

static void lvk_remove(int a) {
    int at = lvk.grab_base + a, r = 0, saved = 0;
    if (lvk_held(a, at)) {
        saved = lvk_undo_save((unsigned)at, 1, 1);
        r = qp_row_act((unsigned)at, (unsigned)lvk.base, lvk.count, (unsigned)lvk.m.n, RMQ_REMOVE);
        if (r == POD_EDIT_OK && saved)
            lvh_toast_undo(TR("Removed from Queue"), TR("Undo"), 4000, lvk_undo_run);
        else if (saved)
            lvk_undo_drop();
    }
    lvk_read(1);
    lyq_removed(r == POD_EDIT_OK);
}

static void lvk_next(int a) {
    int at = lvk.grab_base + a, r = 0;
    if (lvk_held(a, lvk.base)) {
        r = qp_row_act((unsigned)at, (unsigned)lvk.base, lvk.count, (unsigned)lvk.m.n, RMQ_NEXT);
        if (r == POD_EDIT_OK) lvh_toast(TR("Playing Next"), 1200);
    }
    lvk_read(1);
}

void lvk_act(int what, int arg) {
    if (!lvk.on) return;
    if (what == LYQ_MOVE) {
        lvk_move(arg);
        return;
    }
    if (what == LYQ_REMOVE) {
        lvk_remove(arg);
        return;
    }
    if (what == LYQ_NEXT) {
        lvk_next(arg);
        return;
    }
    if (!lvk_valid()) {
        lvk_read(1);
        return;
    }
    if (what == LYQ_ROW)
        lvk_play(arg);
    else if (what == LYQ_MENU)
        lvk_menu(arg);
    else if (what == LYQ_PICK)
        lvk_pick(arg);
    else if (what == LYQ_SHUFFLE) {
        int on = !pod_shuffle_on(), ok = pod_set_shuffle(on);
        if (ok) lvh_toast(TR(on ? "Shuffle On" : "Shuffle Off"), 1000);
        lvk_read(0);
        if (ok) lyq_fade();
    } else if (what == LYQ_REPEAT) {
        int rm;
        qp_next_repeat();
        lvk_marks();
        lyq_changed(1);
        rm = mclGetPlayMode();
        lvh_toast(TR(rm == MODE_REPEAT_ALL   ? "Repeat All"
                     : rm == MODE_REPEAT_ONE ? "Repeat Track"
                                             : "Repeat Off"),
                  1000);
    } else if (what == LYQ_HCLEAR) {
        unsigned rlen = 0;
        char *bak = qhist_raw(&rlen);
        if (qhist_clear() == 0 && bak && rlen > 0) {
            lvk_hundo_drop();
            lvk_hundo.raw = bak, lvk_hundo.len = rlen;
            lvk_read(1);
            lvh_toast_undo(TR("History Cleared"), TR("Undo"), 4000, lvk_hundo_run);
        } else {
            free(bak);
            lvk_read(1);
        }
    } else if (what == LYQ_GRAB)
        lvk_grab(arg);
    else if (what == LYQ_CLEAR) {
        int saved;
        lvk_marks(); /* (the button's own condition, read now) */
        if (!lvk.m.clear) return;
        saved = lvk_undo_save((unsigned)lvk.base, (unsigned)lvk.m.n, 0);
        qp_do_clear();
        lvk_read(0);
        if (saved && !lvk.m.n)
            lvh_toast_undo(TR("Queue Cleared"), TR("Undo"), 4000, lvk_undo_run);
        else {
            if (saved) lvk_undo_drop();
            if (!lvk.m.n) lvh_toast(TR("Queue Cleared"), 2000);
        }
    }
}
