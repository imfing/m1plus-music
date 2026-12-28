/* The LVGL Daily Mix page, stock side: the songs, the art, the play call and the Add disc are patch/dailymix.c's
 * (docs/modules/lvgl.md "Daily Mix"). patch/lvgl/lvlist.c draws it (head LVL_ART), patch/lvlists.c has its
 * covers. */
#include "offsets.inc"
#include "stock.h"
#include "i18n.h"
#include "home.h"
#include "common.h"
#include "entries.h"
#include "covercache.h"
#include "favset.h"
#include "grid.h"
#include "lvhome.h"
#include "palette.h"
#include "picker.h"
#include "libsrc.h"
#include "rowmenu.h"
#include "songops.h"
#include "dailymix.h"
#include "lvlists.h"

enum { LMX_BACK = LVL_OWN };

#define LMX_LINE_MS 1000 /* the Updated line and the playing track are looked at this often */

static struct {
    void *win;
    pick_t *rows;
    unsigned n, day, made;
    unsigned key[DP_ROWS_MAX];
    dp_art_t look;
    unsigned *bar;
    lvl_art head;
    lvl_model m;
    lvs_t art;
    int stale, sheet, off, playing, light; /* playing: its row + 1, 0 none */
    unsigned next;
    char upd[96];
    lvu_nav nav;
} lmx __attribute__((section(".scratch")));

static void *lmx_rec(int i) { return i >= 0 && (unsigned)i < lmx.n ? lmx.rows[i].raw : (void *)0; }

static const char *lmx_file(int i, char url[80]) {
    return lmx_rec(i) && lmx.key[i] ? cc_url(url, lmx.key[i]) : (const char *)0;
}

static const unsigned *lmx_cover(int i, int *state) { return lvs_cover(&lmx.art, i, state); }

static void lmx_item(int i, lvl_item *out) {
    void *r = lmx_rec(i);
    if (!r) return;
    out->title = *cc_str(r, REC_TITLE) ? cc_str(r, REC_TITLE) : cc_str(r, REC_NAME);
    out->sub = cc_str(r, REC_ARTIST);
    out->star = fs_has_rec(r);
    out->flags = i + 1 == lmx.playing ? LVL_ROW_WAVE : 0;
}

/* The playing track's row + 1, or 0. */
static int lmx_playing(void) {
    void *t = cc_playing();
    unsigned i;
    for (i = 0; t && i < lmx.n; ++i) {
        void *r = lmx.rows[i].raw;
        if (I(r, REC_CUE_START) == I(t, REC_CUE_START) && !strcmp(cc_str(r, REC_PATH), cc_str(t, REC_PATH)))
            return (int)i + 1;
    }
    return 0;
}

/* The Updated line and the wave as they are now. */
static void lmx_look(void) {
    char line[sizeof lmx.upd];
    int playing = lmx_playing();
    lmx.next = time_now_ms() + LMX_LINE_MS;
    dp_updated(line, sizeof line, lmx.day, lmx.made);
    if (playing == lmx.playing && !strcmp(line, lmx.upd)) return;
    lmx.playing = playing;
    memcpy(lmx.upd, line, sizeof line);
    lvl_redraw();
}

/* ---------------------------------------------------------------------------
 * Playing and the sheet.
 */
static int lmx_start(int at, int how, void (*open)(void *queue, int idx, int cls)) {
    void *r = how == SO_KEEP ? lmx_rec(at) : (void *)0;
    return dp_play(lmx.rows, lmx.n, r ? cc_str(r, REC_PATH) : (const char *)0, r ? I(r, REC_CUE_START) : 0,
                   how == SO_SHUFFLE, open);
}

/* Row `at` (-1: the pills), Now Playing over the list, its cover out of the row. */
static void lmx_play(int at, int how) {
    char url[80] = "";
    if (lmx_rec(at) && lmx.key[at]) cc_url(url, lmx.key[at]);
    lvp_lend(url);
    if (!lvp_play(lmx.win, lmx_rec(at), at, lmx_start, at, how)) lmx_start(at, how, pod_open_player);
}

static void lmx_add(int row) {
    void *r = lmx_rec(row);
    if (r && picker_open_rec(CLASS_ALL_SONGS, r) < 0) pod_toast(TR("msg_addfailed"));
}

static void lmx_menu(int i) {
    rowmenu_t *rm = lvt_sheet(lmx.win);
    void *r = lmx_rec(i);
    if (!r) return;
    rowmenu_set_remove(rm, (rowmenu_remove_fn)0);
    lmx.sheet = rowmenu_open_src(rm, i, r, lmx_add, (const lib_src_t *)0);
}

static void lmx_act(int what, int arg) {
    switch (what) {
    case LMX_BACK:
        if (!lvl_morph_close()) lvh_back();
        break;
    case LVL_PLAYER:
        lvs_player(lmx.win, lmx_playing() - 1);
        break;
    case LVL_OPEN:
        if (lmx_rec(arg)) lmx_play(arg, SO_KEEP);
        break;
    case LVL_HOLD:
        lmx_menu(arg);
        break;
    case LVL_SWIPE_RIGHT:
        if (lmx_rec(arg)) rowmenu_song_next(lmx_rec(arg));
        break;
    case LVL_SWIPE_LEFT:
        if (lmx_rec(arg)) rowmenu_song_favorite(lmx_rec(arg)), lvl_redraw();
        break;
    case LVL_PILL:
        if (arg < 2)
            lmx_play(-1, arg ? SO_SHUFFLE : SO_IN_ORDER);
        else if (dp_save(lmx.rows, lmx.n, lmx.day, lmx.head.added))
            lmx.head.added = 1, lvl_redraw();
        break;
    default:
        lvp_act(what, arg);
        break;
    }
}

static int lmx_swipe(int i, lvl_swipe *out) {
    void *r = lmx_rec(i);
    int fav;
    if (!r) return 0;
    fav = fs_has_rec(r);
    out->icon[0] = "rm_ic_next", out->word[0] = TR("Play Next");
    out->icon[1] = fav ? "rm_ic_unfav" : "rm_ic_fav", out->word[1] = fav ? TR("Undo Favorite") : TR("Favorite");
    return 1;
}

/* ---------------------------------------------------------------------------
 * The page.
 */
/* In front again, nothing over the list: the playlist may be gone, a star changed, the day passed. */
static void lmx_again(void) {
    lmx.head.added = dp_exists(lmx.day);
    lmx_look();
    lvl_redraw();
}

static void lmx_front(void) {
    fs_dirty(); /* (Now Playing's own star changes the favourites without calling us) */
    if (lvs_layers_front())
        lmx.stale = 1;
    else
        lmx_again();
}

static int lmx_work(void) {
    int did;
    if (!lvs_free_to_park()) {
        lvs_layers(&did);
        return did;
    }
    {
        const unsigned *bp = lvl_bar_px();
        if (bp)
            lvh_bar_px_gen(bp, lvl_bar_gen());
        else if (lmx.bar && (!lvu_morphed() || lvl_bar()))
            lvh_bar_px(lmx.bar);
        else if (!lvu_morphed() || lvl_bar())
            lvh_bar(lvh_rgb(lmx.look.barc));
    }
    if (lmx.stale) {
        lmx.stale = 0;
        lmx_again();
        return 1;
    }
    if (lmx.sheet && !lvt_menu()) { /* the sheet has closed: a star may have changed */
        lmx.sheet = 0;
        lvl_redraw();
    }
    if ((int)(time_now_ms() - lmx.next) >= 0) lmx_look();
    return lvs_work(&lmx.art);
}

static void lmx_suspend(void) {
    rowmenu_close(lvt_sheet(lmx.win));
    lmx.off = lvl_off();
}

static void lmx_art(void) {
    if (lmx.look.art) bitmap_destroy(lmx.look.art);
    free(lmx.bar), lmx.bar = (unsigned *)0;
    dp_art(&lmx.look);
    lmx.bar = dp_art_bar(lmx.look.art);
    lmx.light = pal_light();
    lmx.head.pic = lvh_pixels(lmx.look.art);
    lmx.head.ground = lvh_rgb(lmx.look.tint);
    lmx.head.ground_foot = lvh_rgb(lmx.look.tint_foot);
    lmx.head.bar_top = lvh_rgb(lmx.look.barc);
    lmx.head.grey = lvh_rgb(lmx.look.grey);
    lmx.head.accent = lvh_rgb(lmx.look.accent);
}

static void lmx_wake(void) {
    if (lmx.light != pal_light()) lmx_art();
    lvl_give(&lmx.m, lmx.off);
}

static int lmx_log(char *line, unsigned size, int part) {
    if (part == 1) return lvp_log(line, size);
    if (part) return lvu_gestures(line, size, part - 2);
    return lvs_log(&lmx.art, line, size);
}

static void lmx_end(void) {
    lvs_free(&lmx.art);
    lvt_end(lmx.win);
    if (lmx.look.art) bitmap_destroy(lmx.look.art);
    free(lmx.bar), lmx.bar = (unsigned *)0;
    dp_rows_free(lmx.rows, lmx.n);
    memset(&lmx, 0, sizeof lmx);
}

static int lmx_gone __attribute__((section(".scratch"))); /* the last opening found no song of the mix */

static int lmx_begin(void *win) {
    memset(&lmx, 0, sizeof lmx);
    lmx.win = lmx.art.win = win, lmx.art.file = lmx_file;
    if (!dp_mix(&lmx.day, &lmx.made)) return -1;
    lmx.n = dp_songs(&lmx.rows);
    lmx_gone = !lmx.n && lmx.rows; /* (no rows: no memory) */
    if (!lmx.n || lmx.n > DP_ROWS_MAX) return -1;
    fs_dirty();
    dp_keys(lmx.rows, lmx.n, lmx.key);
    lmx_art();
    lmx.art.count = (int)lmx.n, lmx.art.nobuild = 1;
    if (!lvs_alloc(&lmx.art, 24, LIST_ART, LIST_R, 1)) return -1;
    lmx.art.next = time_now_ms() + 50;
    lmx.head.sub = TR("Made for You"), lmx.head.about = dp_about(), lmx.head.upd = lmx.upd;
    lmx.head.added = dp_exists(lmx.day);
    dp_updated(lmx.upd, sizeof lmx.upd, lmx.day, lmx.made);
    lmx.playing = lmx_playing();
    lmx.next = time_now_ms() + LMX_LINE_MS;
    lmx.nav = (lvu_nav){7, 44, LMX_BACK, "ah_nav_back", "ah_nav_back_down"};
    lmx.m.nav = &lmx.nav, lmx.m.nnav = 1, lmx.m.title_end = LVU_W;
    lmx.m.head = LVL_ART, lmx.m.art = &lmx.head, lmx.m.title = TR("Daily Mix"), lmx.m.pill[0] = TR("Play");
    lmx.m.count = (int)lmx.n, lmx.m.shape = LVL_ROWS, lmx.m.side = LIST_ART, lmx.m.tail = LVL_BARE;
    lmx.m.air = DP_BOTTOM, lmx.m.empty = lmx.m.foot = "";
    lmx.m.cover = lmx_cover, lmx.m.item = lmx_item, lmx.m.swipe = lmx_swipe;
    lvl_give(&lmx.m, 0);
    return 0;
}

int lvmix_open(void) {
    static const lvh_page page = {
        .name = "LVGL Daily Mix",
        .view = &lvl_view,
        .begin = lmx_begin,
        .act = lmx_act,
        .work = lmx_work,
        .front = lmx_front,
        .leave = lvs_leave,
        .log = lmx_log,
        .end = lmx_end,
        .dark = lvp_dark,
        .suspend = lmx_suspend,
        .wake = lmx_wake,
        .player = 1,
    };
    lmx_gone = 0;
    return lvh_open(&page) ? lmx_gone ? 1 : -1 : 0;
}
