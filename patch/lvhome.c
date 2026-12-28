/* Home drawn by LVGL, stock side: the model out of Home's modules, and what a tap does (docs/modules/lvgl.md "Home").
 * patch/lvgl/lvhom.c draws and moves it.
 *
 * The view lies over the widgets of Home's own window, which are hidden; their modules (patch/menu.c, pins.c, recent.c,
 * dailymix.c, minibar.c, homecover.c) keep the files, the covers, the timers and the actions. Without LVGL, now or after
 * another page had it, the widgets show. An album and Now Playing open over Home, in its window. The Listening Stats card
 * is the widgets' alone.
 */
#include "offsets.inc"
#include "stock.h"
#include "i18n.h"
#include "home.h"
#include "common.h"
#include "entries.h"
#include "palette.h"
#include "lvhost.h"
#include "lvlists.h"
#include "lvhome.h"

static struct {
    void *win, *last; /* last: the window the widgets show in again (lost) */
    lve_model m;
    int dirty, over; /* the model is old; the modules were told that something is over Home */
    int off; /* where it stood, while another page has LVGL */
    int cell, act; /* what is being opened or played: its cell, -1 the mix; act: the sheet's row, -1 a tap */
    int held; /* the cell the sheet is for */
    void (*open)(void *queue, int idx, int cls); /* Now Playing waits for a queue */
    int began;
} lhe __attribute__((section(".scratch")));

int lvhome_on(void) { return lhe.win != (void *)0; }
void lvhome_changed(void) { lhe.dirty = 1; }

static const unsigned *lhe_pic(int cell) {
    if (cell == LVE_BAR) return minibar_home_pic();
    return cell < LVE_ALBUMS ? pins_home_pic(cell) : recent_home_pic(cell - LVE_ALBUMS);
}

static void lhe_model(void) {
    lhe.dirty = 0;
    memset(&lhe.m, 0, sizeof lhe.m);
    lhe.m.pic = lhe_pic;
    lhe.m.title = lhe.m.artist = "";
    menu_home(&lhe.m);
    pins_home(&lhe.m);
    recent_home(&lhe.m);
    dailymix_home(&lhe.m);
    lshome_home(&lhe.m);
    minibar_home(&lhe.m);
    homecover_home(&lhe.m);
}

static void lhe_refresh(void) {
    lhe_model();
    lve_changed();
}

/* The modules stop and start as if another window were in front: they share the album lists and the cover worker. */
static void lhe_under(int on) {
    if (on == lhe.over) return;
    lhe.over = on;
    pins_home_over(on);
    recent_home_over(on);
    dailymix_home_over(on);
    homecover_home_over(on);
}

/* ---------------------------------------------------------------------------
 * What a tap does.
 */
int lvhome_album(unsigned cls, void *row) {
    const lvd_model *m;
    if (!lhe.win || !m1_is_top(lhe.win) || !lvs_free_to_park()) return 0;
    lhe_under(1);
    m = lvt_load(lhe.win, cls, row);
    if (!m) {
        lhe_under(0);
        return lvt_queried() ? -2 : -1;
    }
    lvt_from(lhe.cell);
    lve_album(lhe.cell, m);
    return 1;
}

int lvhome_play(void *queue, int idx, int cls) {
    if (!lhe.open) return 0;
    lhe.open(queue, idx, cls);
    lhe.began = 1;
    return 1;
}

static void lhe_run(void) {
    if (lhe.cell < 0)
        dailymix_home_tap(1);
    else if (lhe.act < 0)
        pins_home_open(lhe.cell);
    else if (lhe.cell < LVE_ALBUMS)
        pins_home_act(lhe.cell, lhe.act);
    else
        recent_home_act(lhe.cell - LVE_ALBUMS, lhe.act);
}

/* The module makes the queue and gives it to pod_start_player (lvhome_play), or says why not. */
static int lhe_start(int at, int how, void (*open)(void *queue, int idx, int cls)) {
    (void)at;
    (void)how;
    lhe.open = open, lhe.began = 0;
    lhe_run();
    lhe.open = (void (*)(void *, int, int))0;
    return lhe.began ? 0 : -1;
}

static void lhe_play(int cell, int act) {
    lhe.cell = cell, lhe.act = act;
    if (!lvp_play(lhe.win, (void *)0, act < 0 ? cell : -1, lhe_start, 0, 0)) lhe_run();
}

static void lhe_open(int cell) {
    if (cell >= LVE_ALBUMS) {
        lhe.cell = cell;
        recent_home_open(cell - LVE_ALBUMS);
    } else if (pins_home_kind(cell) == 's')
        lhe_play(cell, -1);
    else {
        int kind = pins_home_kind(cell), x, y, side;
        if ((kind == 'r' || kind == 'p' || kind == 'c') && lve_cell_box(cell, &x, &y, &side)) lvh_morph_arm(x, y, side);
        lhe.cell = cell;
        pins_home_open(cell);
        lvh_morph_clear();
    }
    lhe.cell = -1;
}

static void lhe_hold(int cell) {
    rowmenu_row_t rows[RM_ROWS + RM_HAIRS];
    lvl_choice c[LVL_CHOICES];
    int n = cell < LVE_ALBUMS ? pins_home_rows(cell, rows) : recent_home_rows(cell - LVE_ALBUMS, rows), i, k = 0,
        hair = 0;
    for (i = 0; i < n && k < LVL_CHOICES; ++i) {
        if (!rows[i].text) {
            hair = k > 0;
            continue;
        }
        memset(&c[k], 0, sizeof c[k]);
        c[k].label = TR(rows[i].text), c[k].icon = rows[i].glyph, c[k].id = (short)rows[i].act;
        c[k++].hair = (unsigned char)hair, hair = 0;
    }
    lhe.held = cell;
    if (k) lvm_sheet_held(c, k, LVE_PICK);
}

static void lhe_pick(int act) {
    int kind = lhe.held < LVE_ALBUMS ? pins_home_kind(lhe.held) : 'a';
    if ((act == RMA_PLAY || act == RMA_SHUFFLE) && kind != 'c' && kind != 'f') /* (a folder's page comes first) */
        lhe_play(lhe.held, act);
    else
        lhe.cell = lhe.held, lhe.act = act, lhe_run();
    lhe.cell = -1;
    if (act == RMA_PIN) lhe_refresh();
}

static void lhe_act(int what, int arg) {
    switch (what) {
    case LVE_ROW:
        menu_home_tap(arg);
        break;
    case LVE_OPEN:
        lhe_open(arg);
        break;
    case LVE_HOLD:
        lhe_hold(arg);
        break;
    case LVE_PICK:
        lhe_pick(arg);
        break;
    case LVE_MOVE:
        pins_home_move(arg / LVE_CELLS, arg % LVE_CELLS);
        lhe_refresh();
        break;
    case LVE_MIX:
        dailymix_home_tap(0);
        break;
    case LVE_MIX_PLAY:
        lhe_play(-1, -1);
        break;
    case LVE_BAR_OPEN:
        if (minibar_home_radio() ? !lvp_radio(lhe.win, LVE_BAR) : !lvp_now(lhe.win, LVE_BAR)) minibar_home_card();
        break;
    case LVE_BAR_PLAY:
        minibar_home_play();
        break;
    case LVE_BAR_NEXT:
    case LVE_BAR_PREV:
        minibar_home_skip(what == LVE_BAR_PREV);
        break;
    case LVE_PILL_STOP:
        homecover_home_stop();
        break;
    case LVE_STATS:
        pod_open_listens();
        break;
    case LVD_CLOSED: /* (kept, the next album would not load) */
        lvt_drop();
        break;
    default:
        lvt_act(what, arg);
        break;
    }
}

/* ---------------------------------------------------------------------------
 * The page.
 */
static int lhe_work(void) {
    int did;
    if (lvs_layers(&did)) {
        lhe_under(1);
        if (did || !lhe.dirty || lvd_moving() || (lvp_on() && lvn_holding())) return did;
        lhe_refresh(); /* (the bar has the track that plays when the cover goes back to it) */
        return 1;
    }
    lhe_under(0);
    if (!lhe.dirty || !lve_resting()) return 0;
    lhe_refresh();
    return 1;
}

static void lhe_front(void) {
    lvs_layers_front();
    lhe.over = 0; /* (the modules have had their window's event) */
    lhe.dirty = 1;
}

static void lhe_suspend(void) { lhe.off = lve_off(); }

static void lhe_wake(void) {
    lhe_model();
    lve_give(&lhe.m, lhe.off);
}

static int lhe_log(char *line, unsigned size, int part) {
    return part ? lvu_gestures(line, size, part - 1) : lvp_log(line, size);
}

#define LHE_WARM_MS 90 /* pre-decode budget so Home's fade-in already shows cached covers */

static int lhe_begin(void *win) {
    unsigned t0 = (unsigned)time_now_ms(), elapsed;
    lhe.win = win, lhe.cell = -1;
    pins_home_warm(LHE_WARM_MS);
    elapsed = (unsigned)time_now_ms() - t0;
    if (elapsed < LHE_WARM_MS) recent_home_warm(LHE_WARM_MS - elapsed);
    lhe_model();
    lve_give(&lhe.m, 0);
    return 0;
}

static void lhe_end(void) {
    void *win = lhe.win;
    lvt_end(win);
    memset(&lhe, 0, sizeof lhe);
    lhe.last = win;
}

static void lhe_lost(void) { home_to_grid(); }

int lvhome_open(int as_home) {
    static const lvh_page page = {
        .name = "LVGL Home",
        .view = &lve_view,
        .begin = lhe_begin,
        .act = lhe_act,
        .work = lhe_work,
        .front = lhe_front,
        .leave = lvs_leave,
        .log = lhe_log,
        .end = lhe_end,
        .dark = lvp_dark,
        .suspend = lhe_suspend,
        .wake = lhe_wake,
        .lost = lhe_lost,
        .player = 1,
    };
    static const lvh_page rec_page = {
        .name = "LVGL Home",
        .view = &lve_view,
        .begin = lhe_begin,
        .act = lhe_act,
        .work = lhe_work,
        .front = lhe_front,
        .leave = lvs_leave,
        .log = lhe_log,
        .end = lhe_end,
        .dark = lvp_dark,
        .suspend = lhe_suspend,
        .wake = lhe_wake,
        .player = 1,
    };
    void *win = pd_window_open("m1plus_lvgl");
    if (!win) return -1;
    minibar_start(win);
    pins_start(win);
    recent_start(win);
    dailymix_start(win);
    lshome_start(win);
    homecover_start(win);
    if (lvh_home(as_home ? &page : &rec_page, win) != 0) {
        navigator_back();
        return -1;
    }
    if (as_home) home_menu_opened(win, 0, 1);
    return 0;
}
