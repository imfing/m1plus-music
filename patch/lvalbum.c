/* The LVGL album page, stock side: the tracks, the header's texts, the cover, the album's length and what a tap does
 * (docs/modules/lvgl.md). patch/lvgl/lvdet.c draws and moves it.
 *
 * The library album page, on the stock queries, cache files, play calls and menus. LVGL Albums
 * (patch/lvalbums.c) opens it in its own window, so that the cover can grow out of the list; every other page through
 * album_open, in a window of its own. The select mode is the LVGL song list's.
 */
#include "offsets.inc"
#include "stock.h"
#include "i18n.h"
#include "home.h"
#include "common.h"
#include "entries.h"
#include "covercache.h"
#include "durations.h"
#include "favset.h"
#include "grid.h"
#include "libsrc.h"
#include "albums.h"
#include "sbsrc.h"
#include "tdsrc.h"
#include "lvtd.h"
#include "nextalbum.h"
#include "pins.h"
#include "rowmenu.h"
#include "songops.h"
#include "upnext.h"
#include "lvhost.h"
#include "lvhome.h"
#include "lvsrc.h"
#include "songs.h"

#define P(w, off) (*(void **)((char *)(w) + (off)))
#define LVT_POLL_MS 200 /* the cover worker */
#define LVT_PLAYING_MS 500
#define LVT_REST_MS 400 /* the lengths wait this long after the page last moved: they read the card */

enum { LVT_IDLE, LVT_COVER, LVT_LENGTHS }; /* the job set of the cover worker this page holds */

static struct {
    void *win; /* the window the menus are bound to */
    rowmenu_t rm, pop; /* a track's sheet, the "..." popup */
    int on;
    lvd_model m;
    lvd_track *track;
    char *texts, title[256], artist[256], meta[96], foot[128], disc[AB_DISC_MAX][48];
    unsigned *cover; /* AH_ART squared */
    int cls;
    unsigned from; /* the class of the list the album row came out of */
    unsigned char ci[CLASSINFO_SIZE]; /* the browsing record, put back before every query and play */
    void *row, *list, *first; /* our copy of the album's row (a deque of one); the stock list, its first record */
    unsigned key;
    char pname[PIN_STR], ppath[PIN_PATH];
    unsigned char *sel; /* the marks so_add takes */
    int picker;
    char title_save[0x200];
    int job, tried, lheld, lengths; /* lengths: to be looked up */
    unsigned next, look, tone;
    int need_cover; /* cover file missing when loaded: lvt_work retries once the worker is free */
    lsrc_t s; /* a server's album: its list is our own (own), `row` the scope */
    void *own, *na_saved;
    int item, off; /* the item it came out of; where its tracks stood as another page opened over it */
} lvt __attribute__((section(".scratch")));

static unsigned lvt_hint __attribute__((section(".scratch")));
static int lvt_did_query __attribute__((section(".scratch")));
static const lib_src_t *lvt_hsrc __attribute__((section(".scratch")));

void lvt_key_hint(unsigned key) { lvt_hint = key; }
void lvt_src_hint(const lib_src_t *src) { lvt_hsrc = src; }
int lvt_queried(void) { return lvt_did_query; }

static int lvt_valid(void) {
    if (lvt.s.src) return lvt.list != (void *)0; /* our own copy: nothing replaces it */
    return grid_list_same(*(void **)PDEQ_SHOWLIST, lvt.list, (unsigned)lvt.m.count, lvt.first);
}

static void *lvt_rec(int i) { return deque_at(lvt.list, (unsigned)i); }

/* The title: the file name for a CUE track or without a title. */
const char *lvt_name(void *rec) {
    const char *t = I(rec, REC_CUE_START) > 0 || I(rec, REC_CUE_END) > 0 ? "" : cc_str(rec, REC_TITLE);
    return *t ? t : cc_str(rec, REC_NAME);
}

/* The tracks and the texts. */
/* The discs: two or more runs of REC_DISC, all above 0, none twice. */
static void lvt_discs(void) {
    int i, k, n = 0, num = 0, seen[AB_DISC_MAX];
    for (i = 0; i < lvt.m.count; ++i) {
        int d = I(lvt_rec(i), REC_DISC);
        if (d <= 0) break;
        if (!n || d != seen[n - 1]) {
            for (k = 0; k < n && seen[k] != d; ++k) {
            }
            if (k < n || n == AB_DISC_MAX) break;
            seen[n++] = d, num = 0;
        }
        lvt.track[i].disc = (short)n, lvt.track[i].num = (short)++num;
    }
    if (i == lvt.m.count && n > 1) {
        for (k = 0; k < n; ++k)
            snprintf(lvt.disc[k], sizeof lvt.disc[k], TR("Disc %d"), seen[k]), lvt.m.disc[k] = lvt.disc[k];
        return;
    }
    for (i = 0; i < lvt.m.count; ++i) lvt.track[i].disc = 0, lvt.track[i].num = (short)(i + 1);
}

/* The marks that change while the page is open. 1 when one did. */
static int lvt_marks(void) {
    int i, any = 0, on;
    if (!lvt_valid()) return 0;
    on = mclGetPlayStatus() == MB_PLAYING;
    any |= on != lvt.m.on, lvt.m.on = on;
    for (i = 0; i < lvt.m.count; ++i) {
        void *r = lvt_rec(i);
        const unsigned *marks = (const unsigned *)0;
        unsigned char p, s, off = 0;
        int w = 0;
        if (lvt.s.src) {
            ls_row_t x;
            memset(&x, 0, sizeof x);
            lvt.s.src->row(lvt.s.src, r, &x);
            p = lvt.s.src->playing && lvt.s.src->playing(lvt.s.src, r);
            s = x.fav != 0, off = x.offline != 0;
            marks = lsrc_marks(&lvt.s, lvt.win, &x, &w);
        } else {
            p = is_playing(*(int *)G_CLASS_TYPE, I(r, REC_CUE_START), (const char *)P(r, REC_NAME),
                           (const char *)P(r, REC_PATH)) != 0;
            s = fs_has_rec(r) != 0;
        }
        any |= p != lvt.track[i].playing || s != lvt.track[i].star || off != lvt.track[i].off ||
               marks != lvt.track[i].marks;
        lvt.track[i].playing = p, lvt.track[i].star = s, lvt.track[i].off = off;
        lvt.track[i].marks = marks, lvt.track[i].marks_w = (short)w;
    }
    return any;
}

static void lvt_meta(void) {
    char count[48];
    int i, year = 0;
    unsigned o = 0;
    for (i = 0; i < lvt.m.count && !year; ++i) {
        year = I(lvt_rec(i), REC_YEAR);
        if (year < 1000 || year > 2999) year = 0;
    }
    if (!year && lvt.s.src == &lib_td && lvt.row) { /* a TIDAL track list may carry no dates: the album record's */
        year = I(deque_at(lvt.row, 0), REC_YEAR);
        if (year < 1000 || year > 2999) year = 0;
    }
    lvt.meta[0] = 0;
    if (lvt.s.src && !lvt.m.count) return;
    m1_fmt(count, sizeof count, TR(lvt.m.count == 1 ? "%d track" : "%d tracks"), lvt.m.count);
    if (year) o = (unsigned)snprintf(lvt.meta, sizeof lvt.meta, "%d \302\267 ", year);
    o += (unsigned)snprintf(lvt.meta + o, sizeof lvt.meta - o, "%s", count);
    if (lvt.s.src == &lib_td) {
        int hires = lvt.row && tds_album_hires(deque_at(lvt.row, 0));
        for (i = 0; !hires && i < lvt.m.count; ++i) hires = tds_track_hires(lvt_rec(i));
        if (hires && o < sizeof lvt.meta) snprintf(lvt.meta + o, sizeof lvt.meta - o, " \302\267 MAX");
    }
}

static void lvt_job_end(void) {
    if (lvt.job != LVT_IDLE) cc_build_stop();
    lvt.job = LVT_IDLE;
}

/* The album's tracks: the stock list as loadAlbumdetailList has just left it (fresh), else from the same query, the
 * browsing record put back first. 0, or -1 with none. */
static int lvt_read(int fresh) {
    void *list, *old = lvt.own;
    unsigned n, i, bytes = 0;
    char *t;
    lvt_job_end();
    free(lvt.track);
    free(lvt.texts);
    free(lvt.sel);
    lvt.track = (lvd_track *)0, lvt.texts = (char *)0, lvt.sel = (unsigned char *)0;
    lvt.m.count = 0, lvt.m.track = (lvd_track *)0, lvt.m.foot = "", lvt.tried = 0;
    lvt.list = lvt.first = (void *)0;
    if (lvt.s.src) {
        void *scope = deque_at(lvt.row, 0);
        int st = LS_ST_READY;
        lsrc_mark(&lvt.s);
        list = lvt.own = lvt.s.src->list(lvt.s.src, LS_SONGS, scope);
        if (old) deque_destroy(old);
        if (!list && lvt.s.src->state) st = lvt.s.src->state(lvt.s.src, LS_SONGS, scope);
        n = list ? deque_size(list) : 0;
        lvt.m.spin = st == LS_ST_LOADING;
        lvt.m.empty = TR(ls_empty_key(st, ls_song_key(lvt.s.src, "No songs")));
        lvt_meta();
        if (!n || n > 0x7fff) return 0; /* (the header stays, with the spinner or why) */
    } else {
        if (!fresh) {
            memcpy((void *)CLASSINFO, lvt.ci, CLASSINFO_SIZE);
            fresh = loadLocalClassList(lvt.cls) > 0;
        }
        list = fresh ? *(void **)PDEQ_SHOWLIST : (void *)0;
        n = list ? deque_size(list) : 0;
        if (!n || n > 0x7fff) return -1;
    }
    lvt.list = list, lvt.first = deque_at(list, 0);
    for (i = 0; i < n; ++i) bytes += strlen(lvt_name(deque_at(list, i))) + 1;
    lvt.track = calloc(n, sizeof *lvt.track), lvt.texts = calloc(bytes, 1), lvt.sel = calloc((n + 7) / 8, 1);
    if (!lvt.track || !lvt.texts || !lvt.sel) return -1;
    lvt.m.count = (int)n, lvt.m.track = lvt.track;
    for (i = 0, t = lvt.texts; i < n; ++i) {
        const char *s = lvt_name(deque_at(list, i));
        lvt.track[i].text = memcpy(t, s, strlen(s) + 1);
        t += strlen(s) + 1;
    }
    lvt_discs();
    lvt_marks();
    lvt_meta();
    if (lvt.s.src) { /* the server knows each track's length: the total when every one does */
        unsigned total = 0, v = 1;
        char dur[64];
        for (i = 0; v && i < n; ++i) total += v = lvt.s.src->seconds(lvt.s.src, deque_at(list, i));
        if (v) {
            dur_text(dur, sizeof dur, total);
            dur_subst(lvt.foot, sizeof lvt.foot, TR(n == 1 ? "%d track, %s" : "%d tracks, %s"), (int)n, dur,
                      (const char *)0);
            lvt.m.foot = lvt.foot;
        }
    }
    return 0;
}

static int lvt_fresh(void) { /* the stock list is the page's */
    if (lvt_valid()) return 1;
    lvt_read(0);
    lvt.lengths = 1;
    lvd_changed(1);
    return 0;
}

/* The cover and the page's colour. */
static void lvt_colour(unsigned tone) {
    lvt.tone = tone & 0xffffff;
    lvt.m.top = lvh_ground(lvt.tone, 0, AH_TINT_A_TOP, AH_TINT_A_BOT, AH_TINT_ROWS);
    lvt.m.bottom = lvh_ground(lvt.tone, AH_TINT_ROWS - 1, AH_TINT_A_TOP, AH_TINT_A_BOT, AH_TINT_ROWS);
}

/* The picture from the cache file. 1: there is one, or never will be; 0: the file is still to be made. */
static int lvt_picture(void) {
    char url[80], path[80];
    unsigned tone, i, n = AH_ART * AH_ART;
    const char *file;
    if (lvt.s.src) {
        int r = lsrc_cover(&lvt.s, deque_at(lvt.row, 0), lvt.key, url);
        file = r == 1 ? url : (const char *)0;
        lvt.m.pending = !r;
    } else
        file = cc_url(url, lvt.key);
    if (file && cc_decode(lvt.win, file, 1, AH_ART, 1, lvt.cover)) {
        lvt_colour(lvh_tone(lvt.key, lvt.cover, (int)n));
        return lvt.m.have = 1;
    }
    for (i = 0; i < n; ++i) lvt.cover[i] = GRID_GREY;
    cc_decode(lvt.win, GRID_PLACEHOLDER, 0, AH_ART, 1, lvt.cover);
    lvt.tone = 0, lvt.m.top = lvt.m.bottom = lvh_paper();
    if (m1_tone_get(lvt.key, &tone)) lvt_colour(tone);
    if (lvt.s.src) return !lvt.m.pending;
    return file || cc_file_size(cc_path(path, sizeof path, lvt.key, "")) == 0;
}

/* The shared worker: the cover that is missing, then the tracks' lengths. */
/* 1 when done or started; 0 when the shared worker is busy/orphaned and lvt_work should retry. */
static int lvt_lengths(void) {
    struct {
        const char *path;
        unsigned size;
    } *pend = (void *)0;
    unsigned size, total = 0, miss = 0;
    char dur[64];
    int i, v, ret = 1;
    if (lvt.s.src || *lvt.m.foot || !m1_card_mounted() || !lvt_valid()) return 1;
    if (!lvt.lheld) dur_acquire(), lvt.lheld = 1;
    for (i = 0; i < lvt.m.count; ++i) {
        void *r = lvt_rec(i);
        v = dur_song(r, &size);
        if (!v) goto out; /* unreadable, or gone: no total */
        if (v < 0) {
            if (!lvt.tried) {
                if (!pend && !(pend = calloc((unsigned)lvt.m.count, sizeof *pend))) {
                    ret = 0;
                    goto out;
                }
                pend[miss].path = cc_str(r, REC_PATH), pend[miss].size = size;
            }
            ++miss;
        } else
            total += (unsigned)v;
    }
    if (!miss) {
        dur_text(dur, sizeof dur, total);
        dur_subst(lvt.foot, sizeof lvt.foot, TR(lvt.m.count == 1 ? "%d track, %s" : "%d tracks, %s"), lvt.m.count, dur,
                  (const char *)0);
        lvt.m.foot = lvt.foot;
        lvd_changed(1);
        goto out;
    }
    if (lvt.tried) goto out;
    if (!cc_build_open(miss, CC_DURATIONS)) {
        ret = 0;
        goto out;
    }
    lvt.job = LVT_LENGTHS, lvt.tried = 1;
    for (i = 0; (unsigned)i < miss; ++i)
        if (cc_build_add_dur(pend[i].path, dur_key(pend[i].path), pend[i].size) < 0) {
            lvt_job_end();
            goto out;
        }
    if (!cc_build_start()) lvt_job_end();
out:
    free(pend);
    return ret;
}

static void lvt_measured(void) {
    int n = cc_build_total(), i, k = 0;
    dur_ent_t *e = calloc((unsigned)(n > 0 ? n : 1), sizeof *e);
    for (i = 0; e && i < n; ++i)
        if (cc_build_dur(i, &e[k].key, &e[k].size, &e[k].sec)) ++k;
    if (e) dur_merge(e, (unsigned)k);
    free(e);
}

static void lvt_cover_job(void) {
    int r;
    if (!lvt_valid()) return;
    if (!cc_build_open(1, CC_MISSING)) return; /* worker busy or orphaned: lvt_work retries */
    lvt.job = LVT_COVER;
    r = cc_build_add(cc_str(lvt_rec(0), REC_PATH), lvt.key);
    if (r <= 0 || !cc_build_start()) lvt_job_end(), lvt.need_cover = 0;
}

static void lvt_worker(void) {
    int job = lvt.job;
    if (job == LVT_IDLE || cc_build_done() < cc_build_total()) return;
    if (job == LVT_LENGTHS) lvt_measured();
    lvt_job_end();
    if (job == LVT_COVER) {
        lvt.need_cover = 0;
        if (lvt_picture()) lvd_changed(0);
    }
    lvt.lengths = 1;
}

void lvt_worker_poll(void) {
    if (lvt.on && lvt.job != LVT_IDLE) lvt_worker();
}

/* The status bar follows the page's colour as it opens. */
static void lvt_bar(int level) { lvh_bar(lvh_mix(lvh_paper(), lvt.m.top, (unsigned)level)); }

int lvt_work(void) {
    unsigned now = time_now_ms();
    if (!lvt.on) return 0;
    if (lvt.s.src && lsrc_confirm(&lvt.s)) return 1;
    lvt_bar(lvt.m.have || lvt.tone ? lvd_shown() : 0);
    if (lvd_moving()) {
        lvt.next = now + LVT_REST_MS;
        return 0;
    }
    if (lvt.s.src) {
        int poll = lsrc_poll(&lvt.s);
        if (poll == LSRC_READ) {
            lvt_read(0);
            lvd_changed(1);
        } else if (poll == LSRC_PAINT && lvt_marks()) {
            lvd_changed(0);
        }
        if (!lvt.need_cover && ls_cover_due(&lvt.s.covers))
            lvt.need_cover = 1; /* keep the budget while decoding is deferred */
    }
    if ((int)(now - lvt.next) >= 0) {
        lvt.next = now + LVT_POLL_MS;
        lvt_worker();
        if (lvt.need_cover && lvt.job == LVT_IDLE) {
            if (lvt_picture()) {
                lvt.need_cover = 0;
                lvd_changed(0);
            } else if (!lvt.s.src)
                lvt_cover_job();
            else
                lvt.need_cover = 0; /* (ls_cover_due says when) */
        }
        if (lvt.lengths && !lvt.need_cover && lvt.job == LVT_IDLE && lvt_lengths()) lvt.lengths = 0;
    }
    if ((int)(now - lvt.look) >= 0) {
        lvt.look = now + LVT_PLAYING_MS;
        if (lvt_marks()) lvd_changed(0);
    }
    return 0;
}

/* Opening and closing. */
void lvt_drop(void) {
    if (!lvt.on) return;
    lvt_job_end();
    lvt_bar(0);
    rowmenu_close(&lvt.rm);
    rowmenu_close(&lvt.pop);
    if (lvt.lheld) dur_release();
    na_src_release(lvt.na_saved);
    lvt.na_saved = (void *)0;
    na_page_close();
    if (lvt.row) deque_destroy(lvt.row);
    if (lvt.own) deque_destroy(lvt.own);
    lsrc_end(&lvt.s);
    free(lvt.track);
    free(lvt.texts);
    free(lvt.sel);
    free(lvt.cover);
    memset(&lvt.on, 0, (unsigned)((char *)(&lvt + 1) - (char *)&lvt.on)); /* (the menus stay bound) */
}

void lvt_shut(void *win) {
    if (!win || lvt.win != win) return;
    rowmenu_close(&lvt.rm);
    rowmenu_close(&lvt.pop);
}

void lvt_end(void *win) {
    if (!win || lvt.win != win) return;
    lvt_drop();
    rowmenu_free(&lvt.rm);
    rowmenu_free(&lvt.pop);
    memset(&lvt, 0, sizeof lvt);
}

/* The row menu's rows in LVGL's menu, or none: it closes. */
static void lvt_show(const rowmenu_row_t *rows, int n, int popup) {
    lvl_choice c[LVL_CHOICES];
    int i, k = 0, hair = 0, split = 0;
    if (!rows) {
        lvm_close();
        return;
    }
    for (i = 0; i < n && k < LVL_CHOICES; ++i) {
        if (!rows[i].text) {
            if (rows[i].act == RM_PAGE) split = k;
            hair = k > split;
            continue;
        }
        memset(&c[k], 0, sizeof c[k]);
        c[k].label = rows[i].text, c[k].icon = rows[i].glyph, c[k].id = (short)rows[i].act;
        c[k].red = (unsigned char)rowmenu_red(rows[i].glyph);
        c[k++].hair = (unsigned char)hair, hair = 0;
    }
    if (popup)
        lvm_card(c, k, LVM_ROW);
    else if (split)
        lvm_sheet_pages(c, split, c + split, k - split, LVM_ROW);
    else
        lvm_sheet(c, k, LVM_ROW);
}

void lvt_pick(int row) {
    rowmenu_t *rm = lvt.pop.open ? &lvt.pop : &lvt.rm;
    if (row == LVM_NONE)
        rowmenu_close(rm);
    else
        rowmenu_tap(rm, row);
}

static void lvt_menus(void *win) {
    if (lvt.win == win) return;
    lvt.win = win;
    rowmenu_bind_view(&lvt.rm, 0, lvt_show);
    rowmenu_bind_view(&lvt.pop, 1, lvt_show);
}

rowmenu_t *lvt_sheet(void *win) {
    lvt_menus(win);
    return &lvt.rm;
}

static int lvt_has_artist(void) {
    if (!lvt.on) return 0;
    if (!lvt.s.src) return *lvt.artist != 0;
    if (lvt.s.src == &lib_td) return lvt.row && tds_album_has_artist(deque_at(lvt.row, 0));
    if (lvt.s.src == &lib_nd) return lvt.row && sbs_album_has_artist(deque_at(lvt.row, 0));
    return 0;
}

const lvd_model *lvt_load(void *win, unsigned cls, void *row) {
    const char *t, *q;
    unsigned hint = lvt_hint;
    const lib_src_t *src = lvt_hsrc;
    int n;
    lvt_hint = 0, lvt_did_query = 0, lvt_hsrc = (const lib_src_t *)0;
    if (lvt.on && !lvd_shown()) lvt_drop(); /* (a closed view whose LVD_CLOSED has not arrived yet) */
    if (lvt.on || !row || I(row, REC_ID) == ID_ALL_SONGS) return (const lvd_model *)0;
    lvt_menus(win);
    lvt.on = 1;
    lvt.from = cls;
    lvt.key = hint ? hint : cc_album_key(row);
    t = cc_str(row, REC_ALBUM), q = cc_str(row, REC_PATH);
    if (!src && I(row, REC_ID) != -1 && *t && strlen(t) < PIN_STR && strlen(q) < PIN_PATH)
        memcpy(lvt.pname, t, strlen(t) + 1), memcpy(lvt.ppath, q, strlen(q) + 1);
    lvt.row = so_row_deque(row);
    lvt.cover = calloc(AH_ART * AH_ART, 4);
    if (!lvt.row || !lvt.cover) {
        lvt_drop();
        return (const lvd_model *)0;
    }
    if (src) {
        lvt.s.src = src, lvt.s.which = LS_SONGS;
        lvt.s.dls = (src == &lib_td && tds_is_dl_album(deque_at(lvt.row, 0))) ||
                    (src == &lib_nd && sbs_is_dl_album(deque_at(lvt.row, 0)));
        lvt.cls = CLASS_ALBUM_TRACKS; /* (what Now Playing is opened with; a source ignores it) */
        snprintf(lvt.title, sizeof lvt.title, "%s", cc_str(deque_at(lvt.row, 0), REC_ALBUM));
        snprintf(lvt.artist, sizeof lvt.artist, "%s", cc_str(deque_at(lvt.row, 0), REC_ARTIST));
        na_page_open(lvt.key);
        if (src == &lib_td) tds_on_open(LS_SONGS, deque_at(lvt.row, 0));
        lvt_read(0);
    } else {
        n = loadAlbumdetailList((int)cls, row); /* (from here on the list `row` is in may be gone) */
        lvt_did_query = 1;
        lvt.cls = *(int *)CLASSINFO;
        memcpy(lvt.ci, (void *)CLASSINFO, CLASSINFO_SIZE);
        na_page_open(lvt.key);
        if (n <= 0 || lvt_read(1)) {
            lvt_drop();
            return (const lvd_model *)0;
        }
        *(int *)G_CLASS_TYPE = lvt.cls;
        snprintf(lvt.title, sizeof lvt.title, "%s", (const char *)lvt.ci + CLASSINFO_ALBUM);
        snprintf(lvt.artist, sizeof lvt.artist, "%s",
                 (const char *)lvt.ci + (lvt.cls == CLASS_14 ? CLASSINFO_ARTIST_14 : CLASSINFO_ARTIST));
    }
    lvt.m.title = lvt.title, lvt.m.artist = lvt.artist, lvt.m.meta = lvt.meta, lvt.m.play = TR("Play");
    lvt.m.cover = lvt.cover;
    lvt.m.swipe = lvt.s.src ? 2 : 3;
    lvt.m.no_more = lvt.s.src && !(lvt.s.src->caps & (LS_CAP_DOWNLOAD | LS_CAP_FAV_ITEM)) && !lvt_has_artist();
    lvt.m.sw_next = TR("Play Next"), lvt.m.sw_fav = TR(ls_fav_swipe_word(lvt.s.src, 0)),
    lvt.m.sw_unfav = TR(ls_fav_swipe_word(lvt.s.src, 1));
    if (!lvt_picture() && !lvt.s.src) lvt.need_cover = 1, lvt_cover_job();
    lvt.next = time_now_ms() + LVT_REST_MS, lvt.lengths = 1;
    return &lvt.m;
}

/* In front again. 1: the album has no tracks any more. */
int lvt_front(void) {
    if (!lvt.on) return 0;
    fs_check();
    if (lvt.s.src)
        lvt_read(0);
    else if (lvt.picker) { /* the picker put its own title and class there */
        lvt.picker = 0;
        *(int *)G_CLASS_TYPE = lvt.cls;
        memcpy((void *)NAV_TITLE, lvt.title_save, sizeof lvt.title_save);
        lvt_read(0);
    } else if (!lvt_valid())
        lvt_read(0);
    else
        lvt_marks();
    lvt.m.have = 0;
    lvt.need_cover = !lvt_picture() && !lvt.s.src;
    lvt.lengths = 1;
    lvd_changed(1);
    return !lvt.s.src && !lvt.m.count;
}

void lvt_from(int item) { lvt.item = item; }

void *lvt_data(unsigned *size) {
    *size = sizeof lvt;
    return &lvt;
}

int lvt_sleep(void) {
    if (!lvt.on) return 0;
    lvt.off = lvd_off();
    if (lvt.off < 0) { /* (it was closing) */
        lvt_drop();
        return 0;
    }
    if (lvt.job == LVT_LENGTHS) lvt.tried = 0; /* interrupted before completing: allow retry on return */
    lvt_job_end();
    if (lvt.lheld) dur_release(), lvt.lheld = 0;
    na_src_release(lvt.na_saved);
    lvt.na_saved = na_page_detach();
    return 1;
}

int lvt_wake(void) {
    if (!lvt.on) return 0;
    na_page_attach(lvt.na_saved);
    lvt.na_saved = (void *)0;
    lvu_album(lvt.item, &lvt.m);
    lvd_stand(lvt.off);
    return 1;
}

int lvt_menu(void) { return lvt.rm.open || lvt.pop.open; }

int lvt_on(void) { return lvt.on; }
int lvt_home(void *rec) { return lvt.on && !strcmp(cc_str(rec, REC_ALBUM), lvt.title); }
unsigned lvt_top(void) { return lvt.on ? lvt.m.top : 0; }
const unsigned *lvt_cover(void) { return lvt.on && lvt.m.have ? lvt.cover : (const unsigned *)0; }

/* What a tap does. */
int lvt_start(int at, int how, void (*open)(void *queue, int idx, int cls)) {
    int r;
    if (!lvt.on || !lvt.m.count || !lvt_fresh()) return -1;
    if (lvt.s.src) {
        if (lvt.s.src == &lib_td && lvt.row) tds_recent_next(TD_REC_ALBUM, deque_at(lvt.row, 0));
        return lsrc_play(&lvt.s, lvt.cls, lvt.list, at, how, open);
    }
    memcpy((void *)CLASSINFO, lvt.ci, CLASSINFO_SIZE);
    na_arm();
    r = so_play(lvt.cls, lvt.list, at, how, open);
    na_disarm();
    return r;
}

/* Now Playing comes up first and starts the player once it stands; without it, stock's page does both. */
static void lvt_play(int at, int how) {
    if (!lvt.m.count || !lvt_fresh()) return;
    if (!lvp_play(lvt.win, at < 0 || lvt.s.src ? (void *)0 : lvt_rec(at), -1, lvt_start, at, how))
        lvt_start(at, how, pod_open_player);
}

static void lvt_add(unsigned n) { /* the n tracks marked in lvt.sel */
    int r = so_add(lvt.cls, (unsigned)lvt.m.count, lvt.sel, n, lvt_valid(), lvt.title_save, &lvt.picker);
    memset(lvt.sel, 0, ((unsigned)lvt.m.count + 7) / 8);
    if (r < 0) lvt_fresh();
}

static void lvt_add_one(int i) {
    if (i < 0 || i >= lvt.m.count) return;
    lvt.sel[i >> 3] |= (unsigned char)(1 << (i & 7));
    lvt_add(1);
}

/* The LVGL song list on the album's tracks, in select mode, over this page. */
static void lvt_select(void) {
    void *row = so_row_deque(deque_at(lvt.row, 0));
    unsigned char ci[CLASSINFO_SIZE];
    char name[sizeof lvt.title];
    songs_list_t l;
    memset(&l, 0, sizeof l);
    memcpy(ci, lvt.ci, sizeof ci); /* (lvt is put away as that page opens) */
    memcpy(name, lvt.title, sizeof name);
    if (row) {
        l.cls = lvt.cls, l.album = deque_at(row, 0), l.from = lvt.from, l.name = name, l.ci = ci;
        lvsongs_select(&l);
        deque_destroy(row);
    }
}

#define LVT_IC_UNFAV (RMA_EXPORT + 1)
static const char *const lvt_card_ic[LVT_IC_UNFAV + 1] = {
    [RMA_ARTIST] = "pod_ic_vsartist", [RMA_FAV] = "pod_ic_vsfav",     [LVT_IC_UNFAV] = "pod_ic_vsunfav",
    [RMA_NEXT] = "pod_ic_vsnext",     [RMA_AFTER] = "pod_ic_vsafter", [RMA_SELECT] = "pod_ic_vsdownload",
    [RMA_EXPORT] = "pod_ic_vsexport", [RMA_INFO] = "pod_ic_vsinfo",   [RMA_DELETE_DL] = RM_TRASH_CARD_GLYPH,
};
static const char *const lvt_sheet_ic[LVT_IC_UNFAV + 1] = {
    [RMA_ARTIST] = "player_songerinfo", [RMA_FAV] = "rm_ic_fav",     [LVT_IC_UNFAV] = "rm_ic_unfav",
    [RMA_NEXT] = "rm_ic_next",          [RMA_AFTER] = "rm_ic_after", [RMA_SELECT] = "rm_ic_dl",
    [RMA_EXPORT] = "pod_ic_export",     [RMA_INFO] = "rm_ic_info",   [RMA_DELETE_DL] = RM_TRASH_GLYPH,
};

int lvt_srv_rows(const lib_src_t *src, void *rec, int songs, int sheet, rowmenu_row_t *rows) {
    const char *const *ic = sheet ? lvt_sheet_ic : lvt_card_ic;
    int n = 0, dl = songs && ((src == &lib_td && tds_is_dl_album(rec)) || (src == &lib_nd && sbs_is_dl_album(rec)));
    ls_row_t x;
    memset(&x, 0, sizeof x);
    if (src->row) src->row(src, rec, &x);
    if (src == &lib_td ? tds_album_has_artist(rec) : src == &lib_nd && sbs_album_has_artist(rec))
        rows[n++] = (rowmenu_row_t){"Go to Artist", ic[RMA_ARTIST], RMA_ARTIST};
    if (src->caps & LS_CAP_FAV_ITEM && x.fav >= 0)
        rows[n++] = (rowmenu_row_t){ls_fav_word(src, x.fav), ic[x.fav ? LVT_IC_UNFAV : RMA_FAV], RMA_FAV};
    if (songs && (src == &lib_td || src == &lib_nd)) {
        if (n) rows[n++] = (rowmenu_row_t)RM_GROUP;
        rows[n++] = (rowmenu_row_t){"Play Next", ic[RMA_NEXT], RMA_NEXT};
        rows[n++] = (rowmenu_row_t){"Play After", ic[RMA_AFTER], RMA_AFTER};
    }
    if (n) rows[n++] = (rowmenu_row_t)RM_GROUP;
    if (dl && src == &lib_td)
        rows[n++] = (rowmenu_row_t){"Export", ic[RMA_EXPORT], RMA_EXPORT};
    else if (!dl && songs && src->caps & LS_CAP_DOWNLOAD)
        rows[n++] = (rowmenu_row_t){"Download", ic[RMA_SELECT], RMA_SELECT};
    if (src == &lib_td) rows[n++] = (rowmenu_row_t){"Album Info", ic[RMA_INFO], RMA_INFO};
    if (dl) {
        if (n && rows[n - 1].text) rows[n++] = (rowmenu_row_t)RM_GROUP;
        rows[n++] = (rowmenu_row_t){"Remove Download", ic[RMA_DELETE_DL], RMA_DELETE_DL};
    }
    return n && !rows[n - 1].text ? n - 1 : n;
}

static void lvt_srv_queue(const lib_src_t *src, void *list, int after) {
    void *q;
    int r = upnext_refusal();
    if (!r) {
        q = ls_queue_list(src, list);
        if (!q) return;
        r = upnext_add(q, after);
        deque_destroy(q);
    }
    rowmenu_upnext_toast(r, after);
}

int lvt_srv_act(const lib_src_t *src, void *rec, void *list, int act) {
    ls_row_t x;
    if (act == RMA_ARTIST) {
        void *d = src == &lib_td ? tds_album_artist(rec) : src == &lib_nd ? sbs_album_artist(rec) : (void *)0;
        if (d)
            albums_open_src(src, deque_at(d, 0)), deque_destroy(d);
        else
            pod_toast(TR("Not found"));
    } else if (act == RMA_FAV) {
        memset(&x, 0, sizeof x);
        src->row(src, rec, &x);
        ls_favorite(src, rec, x.fav > 0);
    } else if (act == RMA_NEXT || act == RMA_AFTER) {
        lvt_srv_queue(src, list, act == RMA_AFTER);
    } else if (act == RMA_SELECT) {
        if (list) src->act(src, list, LS_ACT_DOWNLOAD_ALL);
    } else if (act == RMA_EXPORT) {
        src->act(src, rec, LS_ACT_EXPORT);
    } else if (act == RMA_DELETE_DL) {
        return ls_remove_dl(src, rec) == 0;
    } else if (act == RMA_INFO) {
        char cov[TD_COVER];
        tds_album_cover(rec, cov, sizeof cov);
        lvtd_info_open(1, src->rec_id(src, rec), cc_str(rec, REC_ALBUM), cc_str(rec, REC_ARTIST), cov);
    }
    return 0;
}

static void lvt_more_act(int row, int act) {
    int r;
    (void)row;
    if (!lvt.on) return;
    if (lvt.s.src) {
        void *rec = lvt.row ? deque_at(lvt.row, 0) : (void *)0;
        int gone = rec && ((lvt.s.src == &lib_td && tds_is_dl_album(rec)) ||
                           (lvt.s.src == &lib_nd &&
                            sbs_is_dl_album(rec))); /* (asked first: the page may drop the row with the download) */
        if (rec && lvt_srv_act(lvt.s.src, rec, lvt.m.count ? lvt.list : (void *)0, act) && gone) lvh_back();
        return;
    }
    if (act == RMA_ARTIST) {
        char name[sizeof lvt.artist];
        memcpy(name, lvt.artist, sizeof name);
        if (*name && !pm_goto_names((const char *)0, name, 1)) pod_toast(TR("Not found"));
        return;
    }
    if (!lvt.m.count) return;
    if (act == RMA_SELECT) {
        lvt_select();
        return;
    }
    if (!lvt_fresh()) return;
    if (act == RMA_PIN && *lvt.pname) {
        if (pins_has_album(lvt.pname))
            pins_unpin_album(lvt.pname);
        else
            pins_pin_album(lvt.pname, lvt.key, lvt.ppath);
    } else if (act == RMA_ADD) {
        memset(lvt.sel, 0xff, ((unsigned)lvt.m.count + 7) / 8);
        lvt_add((unsigned)lvt.m.count);
    } else if (act == RMA_NEXT || act == RMA_AFTER) {
        r = upnext_add(lvt.list, act == RMA_AFTER);
        rowmenu_upnext_toast(r, act == RMA_AFTER);
    }
}

static void lvt_more(void) {
    int pinned = *lvt.pname && pins_has_album(lvt.pname), n = 0;
    rowmenu_row_t rows[LVT_SRV_ROWS];
    if (lvt.s.src) {
        if (lvt.row) n = lvt_srv_rows(lvt.s.src, deque_at(lvt.row, 0), lvt.m.count, 0, rows);
        if (n) rowmenu_open_rows(&lvt.pop, 0, rows, n, lvt_more_act);
        return;
    }
    rows[n++] = (rowmenu_row_t){"Select", "pod_ic_vsselect", RMA_SELECT};
    if (*lvt.artist) rows[n++] = (rowmenu_row_t){"Go to Artist", "pod_ic_vsartist", RMA_ARTIST};
    rows[n++] = (rowmenu_row_t)RM_GROUP;
    if (*lvt.pname)
        rows[n++] =
            (rowmenu_row_t){pinned ? "Unpin Album" : "Pin Album", pinned ? "pod_ic_vsunpin" : "pod_ic_vspin", RMA_PIN};
    rows[n++] = (rowmenu_row_t){"Add to Playlist", "pod_ic_vsadd", RMA_ADD};
    rows[n++] = (rowmenu_row_t)RM_GROUP;
    rows[n++] = (rowmenu_row_t){"Play Next", "pod_ic_vsnext", RMA_NEXT};
    rows[n++] = (rowmenu_row_t){"Play After", "pod_ic_vsafter", RMA_AFTER};
    rowmenu_open_rows(&lvt.pop, 0, rows, n, lvt_more_act);
}

void lvt_act(int what, int arg) {
    if (lvp_act(what, arg) || !lvt.on) return;
    if (what == LVD_PLAY)
        lvt_play(0, SO_IN_ORDER);
    else if (what == LVD_SHUFFLE)
        lvt_play(-1, SO_SHUFFLE);
    else if (what == LVD_TRACK)
        lvt_play(arg, SO_KEEP);
    else if (what == LVD_MORE)
        lvt_more();
    else if (what == LVD_PLAYER) {
        if (!lvp_now(lvt.win, -1)) m1_open_now_playing();
    } else if (what == LVD_MENU && arg >= 0 && arg < lvt.m.count && lvt_fresh()) {
        lvt.rm.no_album = 1;
        rowmenu_open_src(&lvt.rm, arg, lvt_rec(arg), lvt_add_one, lvt.s.src);
        lvt.rm.no_album = 0;
    } else if (what == LVD_SWIPE_R && !lvt.s.src && arg >= 0 && arg < lvt.m.count && lvt_fresh()) {
        rowmenu_song_next(lvt_rec(arg));
    } else if (what == LVD_SWIPE_L && arg >= 0 && arg < lvt.m.count && lvt_fresh()) {
        void *rec = lvt_rec(arg);
        if (lvt.s.src)
            ls_favorite(lvt.s.src, rec, lvt.track[arg].star);
        else
            rowmenu_song_favorite(rec);
        lvt_marks();
        lvd_changed(0);
    }
}

/* The page in a window of its own. */
static struct {
    unsigned cls;
    void *row;
    const lib_src_t *src;
    int tried, gone;
} lvo __attribute__((section(".scratch")));

static int lvo_begin(void *win) {
    const lvd_model *m;
    lvo.tried = 1;
    fs_check();
    lvt_src_hint(lvo.src);
    m = lvt_load(win, lvo.cls, lvo.row);
    if (!m) return -1;
    lvd_give(m);
    return 0;
}

static int lvo_work(void) {
    int did;
    if (lvo.gone) {
        lvo.gone = 0;
        lvh_back();
        return 1;
    }
    if (lvp_on()) {
        lvt_worker_poll();
        return lvp_work();
    }
    did = lvt_work();
    lvo.gone = lvt.s.dls && !lvt.m.count; /* (the last download of the album was removed) */
    return did;
}

static void lvo_front(void) {
    lvp_front();
    lvo.gone = lvt_front(); /* (its tracks were all deleted) */
}

static void lvo_leave(void) {
    lvp_drop();
    lvt_drop();
}

static int lvo_log(char *line, unsigned size, int part) {
    return part ? lvu_gestures(line, size, part - 1) : lvp_log(line, size);
}

static void lvo_end(void) { lvt_end(lvt.win); }
static void lvo_wake(void) { lvd_give(&lvt.m); }

static int lvo_open(const lib_src_t *src, unsigned cls, void *row) {
    static int none __attribute__((section(".scratch"))); /* (what it has is lvt_data's) */
    static const lvh_page page = {
        .name = "LVGL album",
        .view = &lvd_view,
        .begin = lvo_begin,
        .act = lvt_act,
        .work = lvo_work,
        .front = lvo_front,
        .leave = lvo_leave,
        .log = lvo_log,
        .end = lvo_end,
        .menu = lsrc_menu,
        .dark = lvp_dark,
        .wake = lvo_wake,
        .data = &none,
        .size = sizeof none,
        .player = 1,
    };
    int r;
    lvo.cls = cls, lvo.row = row, lvo.src = src, lvo.tried = 0;
    r = lvh_open(&page);
    lvo.row = (void *)0;
    return !r ? 0 : lvo.tried ? -2 : -1;
}

int lvalbum_open(unsigned cls, void *row) {
    int r = lvhome_album(cls, row);
    if (r) return r > 0 ? 0 : r;
    return lvo_open((const lib_src_t *)0, cls, row);
}

int lvalbum_open_src(const lib_src_t *src, void *row) { return lvo_open(src, CLASS_ALBUMS, row); }
