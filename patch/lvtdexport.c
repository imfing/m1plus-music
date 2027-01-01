/* Export: says where the downloads go before patch/tdexport.c copies them, holds the screen while it does and says how
 * it ended. Drawn as the Software Update page is (LVC_CUST_UPDATE). */
#include "offsets.inc"
#include "stock.h"
#include "common.h"
#include "home.h"
#include "i18n.h"
#include "lvhost.h"
#include "lvextra_pages.h"
#include "tdapi.h"
#include "tdexport.h"

#define LVEX_POLL_MS 250
#define LVEX_CHECK_MS 50 /* most are over before the page has come in */

enum { LVEX_CHECK = 0, LVEX_READY, LVEX_RUN, LVEX_DONE, LVEX_ALREADY, LVEX_FULL, LVEX_FAILED };
enum { LVEX_LOOK_NONE = 0, LVEX_LOOK_WAIT /* for an earlier one to end */, LVEX_LOOK_ON };

static struct {
    void *win;
    lvc_model m;
    int off;
    unsigned poll_at;
    int phase, cancelling, done, total, made;
    int look; /* the look-up: LVEX_LOOK_ON in LVEX_CHECK, or behind what the page says until then */
    unsigned gen; /* the downloads it is about */
    int todo, have, of; /* LVEX_READY: to export, exported already, and how many downloads there were then */
    char album[TD_ID]; /* "": every download */
    char title[96], text[192], count[32];
    lvc_update_data ui;
} lvex __attribute__((section(".scratch")));

/* The album asked for last: a page already open is shown again without its begin. */
static char lvex_asked[TD_ID] __attribute__((section(".scratch")));

static const char *lvex_id(const char *album) { return album[0] ? album : (const char *)0; }

/* What is there already is looked up before the page says what it exports. quiet: the page goes on showing what it does,
 * as songs may come in one after the other. */
static void lvex_look(int quiet) {
    int r;
    tdx_check_stop(); /* (one for another album) */
    lvex.of = tdx_count(lvex_id(lvex.album));
    lvex.gen = tda_dl_done_gen(); /* before the look-up takes its list: a song in between is looked up once more */
    r = lvex.of ? tdx_check(lvex_id(lvex.album)) : -1;
    lvex.look = r < 0 ? LVEX_LOOK_NONE : r ? LVEX_LOOK_WAIT : LVEX_LOOK_ON;
    if (!lvex.of)
        lvex.phase = LVEX_FAILED; /* the card or the downloads are gone */
    else if (r < 0)
        lvex.phase = LVEX_READY, lvex.todo = lvex.of, lvex.have = 0;
    else if (!quiet)
        lvex.phase = LVEX_CHECK;
}

/* 1: it is over. */
static int lvex_looked(void) {
    int r, todo = 0, have = 0;
    if (lvex.look == LVEX_LOOK_WAIT) {
        lvex_look(lvex.phase != LVEX_CHECK);
        return !lvex.look;
    }
    if (!(r = tdx_checked(&todo, &have))) return 0;
    lvex.look = LVEX_LOOK_NONE;
    /* When it cannot be told, every download is offered: the export skips what is there. */
    lvex.phase = LVEX_READY, lvex.todo = r < 0 ? lvex.of : todo, lvex.have = r < 0 ? 0 : have;
    if (!lvex.todo) lvex.phase = have ? LVEX_ALREADY : LVEX_FAILED;
    return 1;
}

static void lvex_sync(void) {
    const char *glyph = "pod_es_download", *text = "", *pill = (const char *)0;
    int running;
    lvex.title[0] = lvex.count[0] = 0;
    if (strcmp(lvex.album, lvex_asked)) {
        memcpy(lvex.album, lvex_asked, sizeof lvex.album);
        lvex_look(0);
    }
    running = lvex.phase == LVEX_RUN;
    switch (lvex.phase) {
    case LVEX_CHECK:
        glyph = (const char *)0; /* the spinner has its place */
        snprintf(lvex.title, sizeof lvex.title, "%s", TR("Checking…"));
        break;
    case LVEX_READY:
        m1_fmt(lvex.title, sizeof lvex.title, TR(lvex.todo == 1 ? "Export %d track" : "Export %d tracks"), lvex.todo);
        text = TR("Songs are copied to the card's TIDAL folder, by artist and album.");
        if (lvex.have) {
            m1_fmt(lvex.text, sizeof lvex.text, TR("%d already in the card's TIDAL folder."), lvex.have);
            text = lvex.text;
        }
        pill = TR("Export");
        break;
    case LVEX_DONE:
    case LVEX_ALREADY:
        glyph = "pod_es_check";
        if (lvex.phase == LVEX_ALREADY)
            snprintf(lvex.title, sizeof lvex.title, "%s", TR("Already exported"));
        else
            m1_fmt(lvex.title, sizeof lvex.title, TR(lvex.made == 1 ? "Exported %d track" : "Exported %d tracks"),
                   lvex.made);
        text = TR("Saved in the card's TIDAL folder.");
        pill = TR("Done");
        break;
    case LVEX_FULL:
        glyph = "pod_es_card";
        snprintf(lvex.title, sizeof lvex.title, "%s", TR("Card is full"));
        text = TR("Free up some space and try again.");
        pill = TR("Try Again");
        break;
    case LVEX_FAILED:
        glyph = "pod_es_info";
        snprintf(lvex.title, sizeof lvex.title, "%s", TR("Export failed"));
        text = TR("Some songs could not be copied.");
        pill = TR("Try Again");
        break;
    default: /* LVEX_RUN: what the popup leaves to be seen behind it */
        if (lvex.cancelling)
            snprintf(lvex.count, sizeof lvex.count, "%s", TR("Cancelling…"));
        else
            snprintf(lvex.count, sizeof lvex.count, "%d / %d", lvex.done, lvex.total);
        break;
    }
    lvex.ui.glyph = glyph;
    lvex.ui.title = lvex.title;
    lvex.ui.text = text;
    lvex.ui.pill = pill;
    lvex.ui.checking = lvex.phase == LVEX_CHECK;
    lvex.ui.popup = running;
    lvex.ui.pct = running && lvex.total > 0 ? lvex.done * 100 / lvex.total : 0;
    lvex.ui.cancelling = lvex.cancelling;
    lvex.ui.pop_title = TR("Exporting…");
    lvex.ui.pop_sub = TR("This may take a few minutes.");
    lvex.ui.pop_count = lvex.count;
    lvex.ui.pop_cancel = TR("Cancel");

    lvex.m.title = TR("Export");
    lvex.m.right_kind = 1;
    lvex.m.count = 1;
    ++lvex.m.rev;
}

/* 1: the job moved on. */
static int lvex_poll(void) {
    int done = 0, total = 0;
    if (tdx_running(&done, &total)) {
        if (lvex.phase == LVEX_RUN && done == lvex.done && total == lvex.total) return 0;
        lvex.phase = LVEX_RUN, lvex.look = LVEX_LOOK_NONE, lvex.done = done, lvex.total = total;
        return 1;
    }
    if (lvex.look) return lvex_looked();
    if ((lvex.phase == LVEX_READY || lvex.phase == LVEX_ALREADY) && lvex.gen != tda_dl_done_gen()) {
        lvex_look(1);
        return !lvex.look;
    }
    if (lvex.phase != LVEX_RUN) return 0;
    lvex.cancelling = 0;
    switch (tdx_ended(&lvex.made)) {
    case TDX_END_DONE:
        lvex.phase = LVEX_DONE;
        break;
    case TDX_END_ALREADY:
        lvex.phase = LVEX_ALREADY;
        break;
    case TDX_END_FULL:
        lvex.phase = LVEX_FULL;
        break;
    case TDX_END_FAILED:
        lvex.phase = LVEX_FAILED;
        break;
    default:
        lvex_look(0); /* a part of them may be there now */
        break;
    }
    return 1;
}

/* The page is back: the card may have gone meanwhile, which the downloads do not tell. */
static void lvex_fresh(void) {
    if (!lvex_poll() && !lvex.look && lvex.phase == LVEX_READY && lvex.of != tdx_count(lvex_id(lvex.album)))
        lvex_look(0);
}

static void lvex_redraw(void) {
    if (!lvex.win || !m1_is_top(lvex.win)) return;
    lvex_sync();
    lvc_redraw();
    if (lvex.phase != LVEX_RUN) tdx_seen();
}

static void lvex_start(void) {
    /* The export takes the downloads there are now: not before the page has said how many. */
    if (lvex.phase == LVEX_READY && (lvex.look || lvex.gen != tda_dl_done_gen())) {
        if (lvex.look)
            lvex.phase = LVEX_CHECK;
        else
            lvex_look(0);
        lvex_redraw();
        return;
    }
    lvex.cancelling = 0, lvex.done = 0;
    if (tdx_start(lvex_id(lvex.album)) != 0 && !tdx_running((int *)0, (int *)0))
        lvex.phase = LVEX_FAILED;
    else
        lvex.phase = LVEX_RUN, (void)tdx_running(&lvex.done, &lvex.total);
    lvex_redraw();
}

static void lvex_cancel(void) {
    if (lvex.cancelling) return;
    lvex.cancelling = 1;
    tdx_cancel();
    lvex_redraw();
}

static void lvex_item(int i, lvc_item *out) {
    (void)i;
    out->kind = LVC_CUSTOM;
    out->tail = LVC_CUST_UPDATE;
    out->max_v = 376; /* as on Software Update: the client area, no scroll */
    out->flags = lvex.phase == LVEX_CHECK ? LVC_F_SPIN : 0;
    out->extra = &lvex.ui;
}

static int lvex_begin(void *win) {
    memset(&lvex, 0, sizeof lvex);
    lvex.win = win;
    lvex.m.item = lvex_item;
    lvex.poll_at = time_now_ms();
    memcpy(lvex.album, lvex_asked, sizeof lvex.album);
    lvex.look = LVEX_LOOK_WAIT; /* (none is asked for yet) */
    (void)lvex_poll();
    lvc_extra_init();
    lvex_sync();
    lvc_give(&lvex.m, 0);
    return 0;
}

static void lvex_act(int what, int arg) {
    if (lvp_act(what, arg)) return;
    if (what == LVU_BACK || what == LVC_BACK || what == LVC_BACK_POP) {
        if (lvex.phase == LVEX_RUN)
            lvex_cancel();
        else
            lvh_back();
        return;
    }
    if (what == LVC_RIGHT) {
        if (lvex.phase != LVEX_RUN && !lvh_player()) m1_open_now_playing();
        return;
    }
    if (what != LVC_CUSTOM_TAP || ((arg >> 12) & 0xFF) != 0) return;
    if (lvex.phase == LVEX_RUN) {
        if ((arg & 0xFFF) == 2) lvex_cancel();
    } else if ((arg & 0xFFF) == 0 && lvex.phase != LVEX_CHECK) {
        if (lvex.phase == LVEX_DONE || lvex.phase == LVEX_ALREADY)
            lvh_back();
        else
            lvex_start();
    }
}

static int lvex_work(void) {
    unsigned now = time_now_ms();
    if (lvp_on()) return lvp_work();
    if (now - lvex.poll_at < (lvex.look ? LVEX_CHECK_MS : LVEX_POLL_MS)) return 0;
    lvex.poll_at = now;
    if (!lvex_poll()) return 0;
    lvex_redraw();
    return 1;
}

static void lvex_front(void) {
    if (lvp_front()) return;
    lvex_fresh();
    lvex_redraw();
}

/* While it exports, a pull from the left edge does not take the page away: Back cancels then. */
static lvh_park_mode lvex_park(void) { return lvex.phase == LVEX_RUN || lvp_on() ? LVH_PARK_INTERNAL : LVH_PARK_READY; }

static void lvex_suspend(void) { lvex.off = lvc_off(); }

static void lvex_wake(void) {
    lvex_fresh();
    lvc_extra_init();
    lvex_sync();
    lvc_give(&lvex.m, lvex.off);
}

static void lvex_end(void) {
    lvp_drop();
    tdx_check_stop();
    lvex.win = (void *)0;
}

static const lvh_page lvex_page = {
    .name = "export",
    .view = &lvc_view,
    .begin = lvex_begin,
    .act = lvex_act,
    .work = lvex_work,
    .front = lvex_front,
    .end = lvex_end,
    .dark = lvp_dark,
    .park = lvex_park,
    .suspend = lvex_suspend,
    .wake = lvex_wake,
    .player = 1,
};

int lvtdx_open(const char *album_id) {
    if (!tdx_running((int *)0, (int *)0)) { /* else the page is about the one that runs */
        if (!tdx_count(album_id)) {
            pod_toast(TR("Export failed"));
            return -1;
        }
        snprintf(lvex_asked, sizeof lvex_asked, "%s", album_id ? album_id : "");
    }
    return lvh_open(&lvex_page);
}

int lvtdx_shows(void) { return lvex.win && !lvp_on() && m1_is_top(lvex.win); }
