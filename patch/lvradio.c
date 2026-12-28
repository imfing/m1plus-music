/* The LVGL Radio page, stock side: every level of Radio in one LVGL window — root, Radio Browser, Countries/Genres,
 * station list/grid, Search Stations (with embedded LVGL keyboard), My Stations Edit/Reorder, and Add by URL
 * (docs/modules/lvgl.md "Radio"). patch/lvgl/lvlist.c draws it, patch/radio.c is the engine. */
#include "offsets.inc"
#include "stock.h"
#include "i18n.h"
#include "home.h"
#include "common.h"
#include "covercache.h"
#include "grid.h"
#include "azlist.h"
#include "keyboard.h"
#include "podcasts.h"
#include "radio.h"
#include "lvlists.h"

enum { LRD_ROOT, LRD_DIR, LRD_PICK, LRD_LIST, LRD_SEARCH, LRD_ADDURL, LRD_LEVELS };
enum { LRD_BACK = LVL_OWN, LRD_FIND, LRD_TOGGLE, LRD_RETRY };
enum { LRD_EDIT, LRD_ADD, LRD_IMPORT, LRD_CLEAR, LRD_GRID, LRD_AS_LIST, LRD_REMOVE }; /* the card's and the sheet's */

#define LRD_STEP_MS 250 /* a busy fetch is asked again */
#define LRD_LOGO_MS 300
#define LRD_QUERY "order=votes&reverse=true&limit=100&hidebroken=true"
#define LRD_SCHEME "http://"

static struct {
    void *win;
    lvl_model m;
    lvs_t art;
    lvu_nav nav[4];
    az_t az; /* the countries' sections only */
    rd_list_t pick, list, keep;
    int level, from, genre, local, favs, vlist, rows[RR_N], nrows;
    int sel[LRD_LEVELS]; /* the offset each level was left at */
    const char *note; /* a caption over the level: loading or a failure */
    int again, loading, retry, fetched, stale, held, off;
    int want, want_from, want_genre, want_kind; /* the fetch in flight */
    unsigned serial, next, logo_next;
    char caption[72], want_caption[72], want_path[360];
    unsigned char rank[RD_MAX + 1], pend[RD_MAX / 8 + 1]; /* pend: rows in view whose logo is to be fetched */
    unsigned start[2]; /* root gap under Now Playing */
    /* Search Stations (restored on leave) */
    int keep_level, keep_off, keep_from, keep_genre, keep_local, keep_favs;
    char keep_caption[72];
    /* Edit mode (My Stations select + drag reorder) */
    m1_sel_t ms;
    lvs_head selhead;
    int selecting, egrid;
    /* Add by URL + Search keyboard */
    lvk_cfg kb;
    lvl_form form;
    char add_url[KB_MAX_LONG + 1], add_name[KB_MAX + 1];
    int woke, was_shown;
    char saved_kb[KB_MAX_LONG + 1];
    /* Control Center shortcut while already open (1 + RD_AT_*) */
    int want_at;
} lrd __attribute__((section(".scratch")));

static int lrd_start_at __attribute__((section(".scratch"))); /* lvradio_open_at's initial level (1 + RD_AT_*) */

static int lrd_stations(void) { return (lrd.level == LRD_LIST || lrd.level == LRD_SEARCH) && !lrd.note; }
static int lrd_my(void) { return lrd.level == LRD_LIST && lrd.local && lrd.favs && !lrd.note; }

/* ---------------------------------------------------------------------------
 * The model.
 */
static int lrd_logo_of(int i, char fav[RD_FAV_MAX + 1], char path[48]) {
    if (!rd_favicon(rd_info(&lrd.list, i), fav, RD_FAV_MAX + 1)) return -1;
    return rd_logo_file(rd_logo_hash(fav), path, 48);
}

/* As lvs_t.make: the cached logo. One to be fetched is noted for lrd_logos. */
static int lrd_picture(int i, unsigned *px) {
    char fav[RD_FAV_MAX + 1], path[48], url[64];
    int st = lrd_logo_of(i, fav, path);
    if (!st) lrd.pend[i >> 3] |= (unsigned char)(1 << (i & 7));
    if (st != 1 || !pc_cover_ok(path)) return 0;
    snprintf(url, sizeof url, "file://%s", path);
    return cc_decode(lrd.win, url, 1, (unsigned)lrd.art.side, 1, px);
}

/* The logos of the rows in view, one worker, a picture at a time. */
static void lrd_logos(void) {
    char fav[RD_FAV_MAX + 1], path[48];
    int i, last, st;
    if (!lrd_stations() || !lrd.list.n || (int)(time_now_ms() - lrd.logo_next) < 0 || lvl_window(&i, &last)) return;
    lrd.logo_next = time_now_ms() + LRD_LOGO_MS;
    for (; i >= 0 && i <= last; ++i) {
        if (!(lrd.pend[i >> 3] >> (i & 7) & 1)) continue;
        st = lrd_logo_of(i, fav, path);
        if (!st) {
            if (!rd_logo_running()) rd_logo_start(fav);
            return;
        }
        lrd.pend[i >> 3] &= (unsigned char)~(1 << (i & 7));
        if (st == 1) lvs_drop(&lrd.art, i);
    }
}

static const unsigned *lrd_cover(int i, int *state) { return lvs_cover(&lrd.art, i, state); }
static int lrd_mark(int i) { return m1_sel_is(&lrd.ms, i); }

static void lrd_item(int i, lvl_item *out) {
    static char sub[96] __attribute__((section(".scratch")));
    sub[0] = 0;
    out->flags = LVL_ROW_NOHOLD;
    if (lrd.level <= LRD_DIR) {
        out->title = rp_row_text(lrd.rows[i]), out->glyph = rp_row_icon(lrd.rows[i]);
    } else if (lrd.level == LRD_PICK) {
        const char *c = rd_info(&lrd.pick, i);
        int v = 0;
        while (*c >= '0' && *c <= '9') v = v * 10 + (*c++ - '0');
        out->title = rd_name(&lrd.pick, i);
        if (lrd.genre) m1_fmt(sub, sizeof sub, TR("%d stations"), v);
    } else {
        out->title = rd_name(&lrd.list, i);
        rd_caption(rd_info(&lrd.list, i), sub, sizeof sub);
        if (lrd.level == LRD_LIST && lrd.local && lrd.favs && !lrd.selecting) out->flags = 0;
    }
    out->sub = sub;
}

static void lrd_heading(int s, char out[32]) { out[0] = (char)lrd.az.sec_letter[s], out[1] = 0; }
static void lrd_rail_text(int i, char out[8]) { out[0] = (char)lrd.az.sec_letter[i], out[1] = 0; }

/* The navbar, as rp_nav has it: Back; Search, the grid / list toggle or "..."; Now Playing. */
static void lrd_nav(void) {
    static const lvu_nav back = {7, 44, LRD_BACK, "ah_nav_back", "ah_nav_back_down"},
                         find = {NAV_VIEW_X, NAV_VIEW_W, LRD_FIND, "pod_nav_search", "pod_nav_search_down"},
                         more = {NAV_VIEW_X, NAV_VIEW_W, LVL_MORE, "pod_nav_more", "pod_nav_more_down"},
                         grid = {NAV_VIEW_X, NAV_VIEW_W, LRD_TOGGLE, "pod_nav_grid", "pod_nav_grid_down"},
                         rows = {NAV_VIEW_X, NAV_VIEW_W, LRD_TOGGLE, "pod_nav_list", "pod_nav_list_down"},
                         right = {260, 60, LVL_PLAYER, "ah_nav_play", "ah_nav_play_down"},
                         disc = {260, 60, LVL_PLAYER, "ah_nav_np", "ah_nav_np_down"};
    int local = lrd.level == LRD_LIST && lrd.local && !lrd.selecting;
    int tog = lrd_stations() && lrd.list.n && !(lrd.level == LRD_LIST && lrd.local);
    int search = (lrd.level == LRD_DIR || lrd.level == LRD_PICK || (lrd.level == LRD_LIST && !lrd.local));
    int n = 0;
    lrd.nav[n++] = back;
    if (search) {
        lrd.nav[n] = find;
        if (tog) lrd.nav[n].x = NAV_CF_X, lrd.nav[n].w = NAV_CF_W;
        ++n;
    }
    if (tog) lrd.nav[n++] = lrd.vlist ? grid : rows;
    if (local) lrd.nav[n++] = more;
    lrd.nav[n++] = search || local || tog ? right : disc;
    lrd.m.nav = lrd.nav, lrd.m.nnav = n, lrd.m.title_end = tog && search ? NAV_CF_X : NAV_VIEW_X;
}

static void lrd_model(void) {
    static unsigned char every[SG_RAIL_ITEMS + 7] __attribute__((section(".scratch"))); /* a letter is its own entry */
    static const lvl_tool one = LVS_ONE;
    lvl_model *m = &lrd.m;
    int i;
    memset(m, 0, sizeof *m);
    m->title = lrd.level == LRD_ROOT     ? TR("Radio")
               : lrd.level == LRD_DIR    ? TR("Radio Browser")
               : lrd.level == LRD_PICK   ? (lrd.genre ? TR("Genres") : TR("Countries"))
               : lrd.level == LRD_SEARCH ? TR("Search Stations")
               : lrd.level == LRD_ADDURL ? TR("Add by URL")
                                         : lrd.caption;
    m->shape = LVL_NAMES, m->tail = LVL_CHEVRON, m->air = 24, m->foot = "", m->empty = "";
    m->item = lrd_item, m->cover = lrd_cover, m->heading = lrd_heading, m->rail_text = lrd_rail_text;
    m->can_edge_pop = lrd.level != LRD_ROOT && !lrd.selecting;
    lrd_nav();
    if (lrd.level == LRD_ADDURL) {
        m->head = LVL_COMPACT, m->kb = &lrd.kb, m->form = &lrd.form;
        return;
    }
    if (lrd.level == LRD_SEARCH) {
        m->head = LVL_COMPACT, m->kb = &lrd.kb, m->tail = LVL_BARE;
        m->foot = TR("Stations from radio-browser.info");
    }
    if (lrd.note) {
        m->empty = lrd.note, m->empty_ask = lrd.again ? LRD_RETRY : 0, m->spin = lrd.loading;
    } else if (lrd.level <= LRD_DIR) {
        m->count = lrd.nrows, m->text_x = 58;
        if (lrd.level == LRD_ROOT && lrd.nrows > 1 && lrd.rows[0] == RR_NOW)
            lrd.start[0] = 0, lrd.start[1] = 1, m->nsec = 2, m->start = lrd.start, m->sec_gap = 12, m->nopin = 1;
        if (lrd.level == LRD_DIR) m->foot = TR("Stations from radio-browser.info");
    } else if (lrd.level == LRD_PICK) {
        m->count = lrd.pick.n;
        if (lrd.genre) {
            m->shape = LVL_ROWS, m->text_x = 16;
            return;
        }
        for (i = 0; i < SG_RAIL_ITEMS + 7; ++i) every[i] = (unsigned char)i;
        m->nsec = lrd.az.nsec, m->start = lrd.az.sec_start, m->hdr = lrd.az.hdr_h, m->rail = every;
        m->nrail = lrd.az.nsec >= 2 && !lrd.az.norail ? lrd.az.nsec : 0;
    } else {
        m->count = lrd.list.n, m->tail = LVL_BARE;
        m->shape = lrd.vlist ? LVL_ROWS : LVL_GRID, m->cols = 2, m->side = lrd.vlist ? LIST_ART : GRID_COVER;
        m->empty = lrd.level == LRD_SEARCH ? ""
                   : !lrd.local            ? ""
                   : lrd.favs              ? TR("Add stations from Radio Browser or import .m3u files from the card.")
                                           : TR("No recently played stations");
        if (lrd.selecting) {
            lvs_select(m, &lrd.selhead, &lrd.ms, 1, 1);
            m->mark = lrd_mark, m->bar[0] = one, m->bar_on = lrd.ms.nsel != 0;
        }
    }
}

static void lrd_blank(unsigned *px) {
    rp_art_card(lrd.win, px, lrd.art.side);
    lvs_round(&lrd.art, px);
}

static void lrd_art_ready(void) {
    int side = lrd.vlist ? LIST_ART : GRID_COVER;
    if (!lrd.art.tex || lrd.art.side != side)
        lvs_alloc(&lrd.art, lrd.vlist ? 24 : 16, side, lrd.vlist ? LIST_R : GRID_R, lrd.vlist);
    lrd.art.count = lrd.list.n;
}

/* Level `level` with its pictures, its caption gone. */
static void lrd_level(int level) {
    lrd.level = level, lrd.note = (const char *)0, lrd.again = lrd.stale = 0;
    memset(lrd.pend, 0, sizeof lrd.pend);
    lvs_empty(&lrd.art);
    lrd.art.count = 0;
    if (level <= LRD_DIR) {
        lrd.nrows = rp_menu_rows(level == LRD_DIR, lrd.rows);
        if (level == LRD_ROOT) lrd.serial = rd_serial();
    }
    if (level == LRD_PICK && !lrd.genre) {
        lrd.az.count = lrd.pick.n, lrd.az.nsec = 0;
        rp_ranks(&lrd.pick, lrd.pick.n, lrd.rank);
        if (lrd.pick.n) az_sections(&lrd.az, lrd.rank, 1);
    }
    if (level == LRD_LIST || level == LRD_SEARCH) lrd_art_ready();
    lrd_model();
}

/* Another level (or this one anew), standing at `off`, with optional push (+1) / pop (-1) slide. */
static void lrd_show_slide(int level, int off, int dir) {
    int same_search = lrd.level == LRD_SEARCH && level == LRD_SEARCH;
    if (!lrd.note && level != lrd.level) lrd.sel[lrd.level] = lvl_off();
    lrd_level(level);
    if (same_search)
        lvl_changed(off > 0);
    else
        lvl_again_slide(&lrd.m, off, dir);
}

static void lrd_show(int level, int off) { lrd_show_slide(level, off, 0); }

/* A caption over the level; again: a tap on it asks the request again. */
static void lrd_note(const char *text, int again) {
    if (!lrd.note) lrd.sel[lrd.level] = lvl_off();
    lrd.note = text, lrd.again = again;
    lrd_model();
    if (lrd.level == LRD_SEARCH)
        lvl_changed(0);
    else
        lvl_again(&lrd.m, 0);
}

static void lrd_read(void) {
    if (lrd.favs)
        rd_favs_read(&lrd.list);
    else
        rd_recent_read(&lrd.list);
    snprintf(lrd.caption, sizeof lrd.caption, "%s", lrd.favs ? TR("My Stations") : TR("Recently Played"));
    lrd.serial = rd_serial();
}

/* ---------------------------------------------------------------------------
 * The directory: rp_fetch's rules, polled by lrd_work.
 */
static void lrd_fail(int e) { lrd_note(rp_err_text(e), e != RD_E_EMPTY); }

static void lrd_fetch(void) {
    int e = rd_fetch(lrd.want_path, lrd.want_kind);
    lrd.fetched = 1;
    if (e && e != RD_E_BUSY && e != RD_E_PODBUSY) {
        lrd_fail(e);
        return;
    }
    lrd.retry = e == RD_E_PODBUSY ? RP_WAIT_POD : e ? RP_WAIT_LOGO : 0;
    lrd.next = time_now_ms() + LRD_STEP_MS;
    lrd.loading = 1;
    lrd_note(TR("Loading…"), 0);
}

static void lrd_want(int kind, int want, int from, int genre, const char *caption) {
    lrd.want_kind = kind, lrd.want = want, lrd.want_from = from, lrd.want_genre = genre;
    snprintf(lrd.want_caption, sizeof lrd.want_caption, "%s", caption);
    lrd_fetch();
}

static int lrd_poll(void) {
    int e = RD_E_OK;
    if (lrd.retry) {
        if ((int)(time_now_ms() - lrd.next) < 0) return 0;
        lrd.next = time_now_ms() + LRD_STEP_MS;
        e = rd_fetch(lrd.want_path, lrd.want_kind);
        if ((e == RD_E_BUSY || e == RD_E_PODBUSY) && --lrd.retry) return 0;
        lrd.retry = 0;
        if (e) lrd.loading = 0, lrd_fail(e);
        return 1;
    }
    if (rd_fetch_state() != RD_F_DONE) return 0;
    lrd.loading = 0;
    if (!rd_fetch_take(lrd.want == LRD_PICK ? &lrd.pick : &lrd.list, &e)) {
        lrd_fail(e);
        return 1;
    }
    lrd.genre = lrd.want_genre, lrd.from = lrd.want_from, lrd.local = 0;
    if (lrd.want == LRD_PICK && !lrd.genre) rp_pick_sort(&lrd.pick);
    if (lrd.want != LRD_SEARCH) snprintf(lrd.caption, sizeof lrd.caption, "%s", lrd.want_caption);
    lrd_show_slide(lrd.want, 0, lrd.want != lrd.level ? 1 : 0);
    return 1;
}

static void lrd_stop_fetch(void) {
    if (lrd.loading) rd_fetch_cancel();
    lrd.loading = lrd.retry = 0;
}

void lvradio_yield(void) {
    if (lrd.win && lrd.loading) {
        rd_fetch_drop();
        lrd.loading = lrd.retry = 0;
        lrd.note = (const char *)0, lrd.stale = 1;
    }
    lrd.fetched = 0;
}

/* ---------------------------------------------------------------------------
 * Search Stations, Edit mode and Add by URL.
 */
static void lrd_search_prep(void) {
    lrd.keep_level = lrd.level, lrd.keep_from = lrd.from, lrd.keep_genre = lrd.genre;
    lrd.keep_local = lrd.local, lrd.keep_favs = lrd.favs;
    snprintf(lrd.keep_caption, sizeof lrd.keep_caption, "%s", lrd.caption);
    rd_list_move(&lrd.keep, &lrd.list);
    lrd.local = 0;
    lvkb_config(&lrd.kb, TR("Search Stations"), TR("Search"), KB_MAX, 0);
}

static void lrd_search_enter(void) {
    if (lrd.level == LRD_SEARCH || lrd.note) return;
    lrd.keep_off = lvl_off();
    lrd_search_prep();
    lrd_show_slide(LRD_SEARCH, 0, 1);
}

static void lrd_search_leave(void) {
    lrd_stop_fetch();
    rd_list_move(&lrd.list, &lrd.keep);
    lrd.from = lrd.keep_from, lrd.genre = lrd.keep_genre, lrd.local = lrd.keep_local, lrd.favs = lrd.keep_favs;
    snprintf(lrd.caption, sizeof lrd.caption, "%s", lrd.keep_caption);
    lrd_show_slide(lrd.keep_level, lrd.keep_off, -1);
}

static void lrd_search_go(void) {
    const char *text = lvkb_text();
    char key[200];
    if (!text[0]) return;
    lvkb_show(0);
    rd_url_escape(text, key, sizeof key);
    snprintf(lrd.want_path, sizeof lrd.want_path, "/csv/stations/byname/%s?" LRD_QUERY, key);
    lrd_want(1, LRD_SEARCH, lrd.from, 0, "");
}

/* My Stations' Edit mode: multi-select and drag-to-reorder, always in list layout. */
static void lrd_select(int on) {
    int off;
    if (on == lrd.selecting) return;
    if (on && (!lrd_my() || !lrd.list.n || !m1_sel_reset(&lrd.ms, (unsigned)lrd.list.n))) return;
    off = lvl_off();
    if (on) {
        lrd.egrid = !lrd.vlist;
        if (lrd.egrid) lrd.vlist = 1;
        lrd.selecting = 1;
        lrd_art_ready();
        lvs_empty(&lrd.art);
        lrd_model();
        lvl_changed(1);
        return;
    }
    if (lrd.egrid) lrd.vlist = 0;
    lrd.selecting = lrd.egrid = 0;
    lrd_show(LRD_LIST, off);
}

static void lrd_reread(void);

static void lrd_edit_delete(void) {
    char q[160];
    int r;
    if (!lrd.selecting || !lrd.ms.nsel) return;
    m1_fmt(q, sizeof q,
           TR(lrd.ms.nsel == 1 ? "Remove %d station from My Stations?" : "Remove %d stations from My Stations?"),
           (int)lrd.ms.nsel);
    if (!pod_confirm(q)) return;
    r = rd_fav_remove(&lrd.list, lrd.ms.bits);
    if (r < 0) {
        pod_toast(TR("Could not save My Stations"));
        return;
    }
    lrd_read();
    if (lrd.list.n && m1_sel_reset(&lrd.ms, (unsigned)lrd.list.n)) {
        lrd_art_ready();
        lvs_empty(&lrd.art);
        lrd_model();
        lvl_changed(1);
    } else {
        lrd_select(0);
        lrd_reread();
    }
}

static void lrd_edit_drop(void) {
    int from, to;
    lvl_drag(&from, &to);
    if (!lrd.selecting || !lrd_my()) return;
    if (rd_fav_move(&lrd.list, from, to) <= 0) {
        pod_toast(TR("Could not save My Stations"));
    } else {
        lrd.serial = rd_serial();
        m1_sel_move(&lrd.ms, from, to);
        lvs_empty(&lrd.art);
    }
    lvl_redraw();
}

/* Add by URL: two-row form (0: Stream URL, 1: Station Name). */
static void lrd_add_step(int step) {
    char host[KB_MAX + 1];
    const char *init;
    lrd.form.hint[0] = TR("Stream URL"), lrd.form.hint[1] = TR("Station Name");
    lrd.form.val[0] = lrd.add_url, lrd.form.val[1] = lrd.add_name;
    lrd.form.active = step;
    if (step == 0) {
        lvkb_config(&lrd.kb, TR("Stream URL"), TR("Next"), KB_MAX_LONG, KB_PASSWORD | LVK_NOMASK);
        lrd.kb.clear_val = LRD_SCHEME;
        init = lrd.add_url[0] ? lrd.add_url : LRD_SCHEME;
        lrd.kb.go_off = !rp_url_ok(init);
    } else {
        lvkb_config(&lrd.kb, TR("Station Name"), TR("Done"), KB_MAX, 0);
        init = lrd.add_name;
        if (!init[0]) rp_url_host(lrd.add_url, host, sizeof host), init = host;
        lrd.kb.go_off = !init[0];
    }
    int entering = lrd.level != LRD_ADDURL;
    lrd_level(LRD_ADDURL);
    lvl_again_slide(&lrd.m, 0, entering ? 1 : 0);
    lvkb_set_text(init);
}

static void lrd_add_enter(void) {
    if (!lrd.local || !lrd.favs) return;
    if (!lrd.note) lrd.sel[LRD_LIST] = lvl_off();
    lrd.add_url[0] = lrd.add_name[0] = 0;
    lrd_add_step(0);
}

static void lrd_add_change(void) {
    const char *t = lvkb_text();
    lvkb_set_go(lrd.form.active == 0 ? TR("Next") : TR("Done"), lrd.form.active == 0 ? rp_url_ok(t) : t[0] != 0);
}

static void lrd_add_go(void) {
    const char *t = lvkb_text();
    int r;
    if (lrd.form.active == 0) {
        if (!rp_url_ok(t)) return;
        if (strcmp(lrd.add_url, t)) {
            char host[KB_MAX + 1];
            rp_url_host(lrd.add_url, host, sizeof host);
            if (!strcmp(lrd.add_name, host)) lrd.add_name[0] = 0;
        }
        snprintf(lrd.add_url, sizeof lrd.add_url, "%s", t);
        lrd_add_step(1);
        return;
    }
    if (!t[0]) return;
    r = rd_fav_add(t, lrd.add_url);
    pod_toast(TR(r == 1    ? "Added to My Stations"
                 : r == 0  ? "Already in My Stations"
                 : r == -2 ? "My Stations is full"
                           : "Could not save My Stations"));
    lrd_read();
    lrd_show_slide(LRD_LIST, r == 1 ? (1 << 20) : lrd.sel[LRD_LIST], -1);
}

/* Jump to a Control Center target (RD_AT_MY, RD_AT_RECENT, RD_AT_SEARCH). init: inside lrd_begin before lvl_give. */
static void lrd_jump(int where, int init) {
    lrd_stop_fetch();
    if (lrd.selecting) {
        if (lrd.egrid) lrd.vlist = 0;
        lrd.selecting = lrd.egrid = 0;
    }
    rd_list_free(&lrd.keep);
    memset(lrd.sel, 0, sizeof lrd.sel);
    if (where == RD_AT_MY || where == RD_AT_RECENT) {
        lrd.from = LRD_ROOT, lrd.local = 1, lrd.favs = where == RD_AT_MY;
        lrd_read();
        lrd_level(LRD_LIST);
    } else {
        lrd.level = LRD_DIR, lrd.keep_off = 0;
        lrd_search_prep();
        lrd_level(LRD_SEARCH);
    }
    if (!init) lvl_again(&lrd.m, 0);
}

/* ---------------------------------------------------------------------------
 * The taps, the card and the sheet.
 */
static void lrd_back(void) {
    int up = lrd.level == LRD_LIST ? lrd.from : lrd.level == LRD_PICK ? LRD_DIR : LRD_ROOT;
    if (lrd.selecting) {
        lrd_select(0);
    } else if (lrd.level == LRD_ADDURL) {
        lrd_read();
        lrd_show_slide(LRD_LIST, lrd.sel[LRD_LIST], -1);
    } else if (lrd.level == LRD_SEARCH) {
        if (lrd.note) {
            lrd_stop_fetch();
            lrd.note = (const char *)0, lrd.again = 0;
            lrd_model();
            lvl_changed(0);
        } else
            lrd_search_leave();
    } else if (lrd.note) { /* the transfer stops and the level it covered is back */
        lrd_stop_fetch();
        lrd_show(lrd.level, lrd.sel[lrd.level]);
    } else if (lrd.level == LRD_ROOT) {
        lvh_back();
    } else
        lrd_show_slide(up, lrd.sel[up], -1);
}

static void lrd_row(int row) {
    if (row == RR_NOW) {
        if (rd_running()) {
            if (!lvp_radio(lrd.win, -1)) rn_open();
        } else
            pod_toast(TR("No radio is playing")); /* never starts a station */
    } else if (row == RR_BROWSER) {
        lrd_show_slide(LRD_DIR, 0, 1);
    } else if (row == RR_MY || row == RR_RECENT) {
        lrd.from = LRD_ROOT, lrd.local = 1, lrd.favs = row == RR_MY;
        lrd_read();
        lrd_show_slide(LRD_LIST, 0, 1);
    } else {
        int kind = rp_path(row, (const rd_list_t *)0, 0, 0, lrd.want_path, sizeof lrd.want_path);
        lrd_want(kind, row == RR_TOP ? LRD_LIST : LRD_PICK, LRD_DIR, row == RR_GENRE,
                 row == RR_TOP ? TR("Top Stations") : "");
    }
}

static void lrd_open(int i) {
    if (i < 0 || i >= lrd.m.count) return;
    if (lrd.level <= LRD_DIR) {
        lrd_row(lrd.rows[i]);
    } else if (lrd.level == LRD_PICK) {
        rp_path(0, &lrd.pick, i, lrd.genre, lrd.want_path, sizeof lrd.want_path);
        lrd_want(1, LRD_LIST, LRD_PICK, lrd.genre, rd_name(&lrd.pick, i));
    } else {
        rd_play(&lrd.list, i);
        if (!lvp_radio(lrd.win, i)) rn_open();
    }
}

/* The other mode, the first station in view staying at the top, saved. */
static void lrd_view(int list) {
    int off = lvl_off(), first, last;
    if (!lrd_stations() || list == lrd.vlist) return;
    if (off > SG_TITLE_H) {
        lvl_window(&first, &last);
        off = SG_TITLE_H + (list ? first * LIST_ROW_H : first / GRID_COLS * GRID_PITCH);
    }
    lrd.vlist = list;
    home_write_atomic(RD_VIEW_FILE, list ? "0\n" : "1\n");
    lrd_show(lrd.level, off);
}

static void lrd_card(void) {
    lvl_choice c[5];
    int n = 0, views = lrd_stations() && lrd.list.n;
    if (lrd.favs) {
        if (views) c[n++] = (lvl_choice)LVS_CHOICE("Edit", "pod_ic_vsrename", LRD_EDIT, 0, 0);
        c[n++] = (lvl_choice)LVS_CHOICE("Add by URL", "pod_ic_vslink", LRD_ADD, 0, 0);
        c[n++] = (lvl_choice)LVS_CHOICE("Import from Card", "pod_ic_vsimport", LRD_IMPORT, 0, 0);
    }
    if (views) {
        c[n] = (lvl_choice)LVS_CHOICE("Grid", "pod_ic_vsgrid", LRD_GRID, 1 + !lrd.vlist, 0);
        c[n++].hair = lrd.favs != 0;
        c[n++] = (lvl_choice)LVS_CHOICE("List", "pod_ic_vslist", LRD_AS_LIST, 1 + lrd.vlist, 0);
    }
    if (!lrd.favs) {
        c[n] = (lvl_choice)LVS_CHOICE("Clear History", "pod_ic_vstrash", LRD_CLEAR, 0, views != 0);
        c[n++].red = 1;
    }
    lvm_card(c, n, LVL_PICK);
}

static void lrd_sheet(int i) {
    lvl_choice c = LVS_CHOICE("Remove from My Stations", "pod_ic_trash_red", LRD_REMOVE, 0, 0);
    if (!lrd_my() || lrd.selecting || i < 0 || i >= lrd.list.n) return;
    lrd.held = i, c.red = 1;
    lvm_sheet(&c, 1, LVL_PICK);
}

/* My Stations or Recently Played anew, where it stands. */
static void lrd_reread(void) {
    int off = lvl_off();
    lrd_read();
    lrd_show(LRD_LIST, off);
}

static void lrd_pick(int id) {
    if (id == LRD_EDIT)
        lrd_select(1);
    else if (id == LRD_ADD)
        lrd_add_enter();
    else if (id == LRD_GRID || id == LRD_AS_LIST)
        lrd_view(id == LRD_AS_LIST);
    else if ((id == LRD_IMPORT && rp_import() > 0) || (id == LRD_CLEAR && rp_clear_recent()))
        lrd_reread();
    else if (id == LRD_REMOVE && lrd.held < lrd.list.n && rp_remove_one(&lrd.list, lrd.held) >= 0) {
        lvl_removing(lrd.held);
        lrd_read();
        lrd_art_ready();
        lvs_empty(&lrd.art);
        lrd_model();
        lvl_changed(1);
    }
}

static void lrd_act(int what, int arg) {
    switch (what) {
    case LRD_BACK:
        lrd_back();
        break;
    case LRD_FIND:
        lrd_search_enter();
        break;
    case LRD_TOGGLE:
        lrd_view(!lrd.vlist);
        break;
    case LRD_RETRY:
        lrd_fetch();
        break;
    case LVL_PLAYER:
        lvs_player(lrd.win, -1);
        break;
    case LVL_MORE:
        lrd_card();
        break;
    case LVL_OPEN:
        lrd_open(arg);
        break;
    case LVL_HOLD:
        lrd_sheet(arg);
        break;
    case LVL_PICK:
        lrd_pick(arg);
        break;
    case LVL_MARK:
        if (lrd.selecting && m1_sel_toggle(&lrd.ms, arg)) lrd_model(), lvl_redraw();
        break;
    case LVL_SELALL:
        if (lrd.selecting) m1_sel_toggle_all(&lrd.ms), lrd_model(), lvl_redraw();
        break;
    case LVL_SELEND:
        if (lrd.selecting) lrd_select(0);
        break;
    case LVL_BAR:
        if (lrd.selecting) lrd_edit_delete();
        break;
    case LVL_DROP:
        lrd_edit_drop();
        break;
    case LVL_FORM:
        if (lrd.level == LRD_ADDURL) {
            if (arg == 1)
                lrd_add_go();
            else {
                snprintf(lrd.add_name, sizeof lrd.add_name, "%s", lvkb_text());
                lrd_add_step(0);
            }
        }
        break;
    case LVK_CHANGE:
        if (lrd.level == LRD_ADDURL) lrd_add_change();
        break;
    case LVK_GO:
        if (lrd.level == LRD_SEARCH)
            lrd_search_go();
        else if (lrd.level == LRD_ADDURL)
            lrd_add_go();
        break;
    case LVK_HIDE:
        break;
    default:
        lvp_act(what, arg);
        break;
    }
}

/* ---------------------------------------------------------------------------
 * The page.
 */
static int lrd_work(void) {
    int did;
    if (lvs_layers(&did)) {
        if (lrd.want_at) lvn_close();
        return did;
    }
    if (lrd.want_at) {
        int where = lrd.want_at - 1;
        lrd.want_at = 0;
        lrd_jump(where, 0);
        return 1;
    }
    if (lrd.stale) {
        lrd_show(lrd.level, lrd.sel[lrd.level]);
        return 1;
    }
    if (!lrd.note && rd_serial() != lrd.serial) {
        if (lrd.level == LRD_LIST && lrd.local) {
            if (lrd.selecting) lrd_select(0);
            lrd_reread();
            return 1;
        }
        if (lrd.level == LRD_ROOT) {
            lrd_show(LRD_ROOT, lvl_off());
            return 1;
        }
    }
    if (lrd.loading) return lrd_poll();
    lrd_logos();
    return lvs_work(&lrd.art);
}

/* In front again: Radio Now Playing or its sheet may have changed what shows. */
static void lrd_front(void) {
    if (lrd.woke) {
        lrd.woke = 0;
        if (lrd.level == LRD_SEARCH || lrd.level == LRD_ADDURL) {
            lvkb_set_text(lrd.saved_kb);
            if (lrd.level == LRD_ADDURL) lrd_add_change();
            lvl_redraw();
        }
    }
    if (lvs_layers_front()) return;
    if (lrd.note || lrd.level == LRD_ADDURL) return;
    if (lrd.level == LRD_LIST && lrd.local && lrd.favs && rd_serial() != lrd.serial) {
        if (lrd.selecting) lrd_select(0);
        lrd_reread();
    } else if (lrd.stale || lrd.level == LRD_ROOT)
        lrd_show(lrd.level, lrd.stale ? lrd.sel[lrd.level] : lvl_off());
    else
        lvl_redraw();
}

/* Another LVGL page opens over the root alone: below it the edge pull, which closes the window, is refused. */
static lvh_park_mode lrd_park(void) {
    return lrd.level != LRD_ROOT || lrd.note || lrd.selecting ? LVH_PARK_INTERNAL : LVH_PARK_READY;
}

static void lrd_suspend(void) {
    lrd.off = lvl_off();
    if (lrd.level == LRD_SEARCH || lrd.level == LRD_ADDURL) {
        snprintf(lrd.saved_kb, sizeof lrd.saved_kb, "%s", lvkb_text());
        lrd.was_shown = lvkb_shown();
    }
}

static void lrd_wake(void) {
    if (lrd.level == LRD_SEARCH || lrd.level == LRD_ADDURL) {
        lrd.woke = 1;
        lvkb_sync_layer(&lrd.kb);
        lrd.kb.start_hidden = !lrd.was_shown;
    }
    lvl_give(&lrd.m, lrd.off);
}

static int lrd_log(char *line, unsigned size, int part) {
    if (part == 1) return lvp_log(line, size);
    if (part) return lvu_gestures(line, size, part - 2);
    return lvs_log(&lrd.art, line, size);
}

static void lrd_end(void) {
    if (lrd.fetched) rd_fetch_drop();
    m1_sel_free(&lrd.ms);
    lvs_free(&lrd.art);
    lvt_end(lrd.win);
    rd_list_free(&lrd.pick);
    rd_list_free(&lrd.list);
    rd_list_free(&lrd.keep);
    memset(&lrd, 0, sizeof lrd);
}

static int lrd_begin(void *win) {
    int at = lrd_start_at;
    lrd_start_at = 0;
    memset(&lrd, 0, sizeof lrd);
    lrd.win = lrd.art.win = win, lrd.art.make = lrd_picture, lrd.art.blank = lrd_blank;
    lrd.art.nobuild = lrd.art.still = 1;
    lrd.vlist = set_read(RD_VIEW_FILE, '0') != '1';
    az_prefs(&lrd.az);
    if (at)
        lrd_jump(at - 1, 1);
    else
        lrd_level(LRD_ROOT);
    lvl_give(&lrd.m, 0);
    return 0;
}

int lvradio_open(void) {
    static const lvh_page page = {
        .name = "LVGL Radio",
        .view = &lvl_view,
        .begin = lrd_begin,
        .act = lrd_act,
        .work = lrd_work,
        .front = lrd_front,
        .leave = lvs_leave,
        .log = lrd_log,
        .end = lrd_end,
        .dark = lvp_dark,
        .park = lrd_park,
        .suspend = lrd_suspend,
        .wake = lrd_wake,
        .player = 1,
    };
    return lvh_open(&page);
}

int lvradio_open_at(int where) {
    if (lrd.win) {
        m1_uncover(lrd.win);
        lrd.want_at = 1 + where;
        return 0;
    }
    lrd_start_at = 1 + where;
    return lvradio_open();
}
