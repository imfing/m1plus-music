/* The pull-down's tiles: which of the eight show and in what order, and the Settings > Appearance > Control Center page that edits it.
 *
 * Copyright (c) 2026 Xin. MIT licence (see LICENSE).
 *
 * The pull-down is the stock dialog/dropdown_dialog (ui/dialog/dropdown_dialog.bin, the status bar swipe): in its view_switchs eight
 * 50 x 50 tile images (img_wifiswitch, img_btswitch, img_keylockswitch, img_gainswitch, img_usbmode, img_outputswitch, img_playset,
 * img_sysset: the tile ids '0'..'7', the stock slot order, four in a row) each with a caption label (label_wifi, label_bt, label_lock,
 * label_gain, label_usbmode, label_outputway, label_playset, label_sysset). The setting is one small file, PULLDOWN_FILE: the shown
 * tiles' ids in order, optionally '-' and the hidden ones ("01234567", all shown in the stock order, is the default; the home-menu
 * file's grammar, tools/pod_pages.py parse_pulldown is the model and test/pod/pulldown_tiles.py fuzzes the two against each other):
 * known characters only, no id twice, '-' at most once, a file shorter than PD_FILE_MAX; anything else, or no file, is the default.
 * Every tile the shown part does not list is hidden.
 *
 * Two hooks: on_wm_tsdown_fun (0x4cd988, tools/pod.py TSDOWN, the swipe's gates, below) and dialog_dropdown_dialog_init (0x476514, tools/pod.py PULLDOWN_INIT): run when the dialog is built (never at boot or in the
 * main loop; the navigator's dialog-init dispatcher is its only caller). m1plus_pulldown_init runs the stock init to completion (it
 * binds the dialog's pointer handlers and, through its widget_foreach visitor, every tile's click: we move tiles, we do not replace
 * behaviour) and returns its result; then, if every tile and caption is found,
 * shown tile k takes the place the stock tile k has (read from the widgets, not hard-coded) with its caption at the same offset,
 * and the other tiles and captions are hidden: visible=false and sensitive=false (a hidden widget would still take touches).
 * Nothing is renamed or deleted, the dialog's size and the brightness slider stay. Everything fallible (the lookups) happens before
 * the first move; the default file moves nothing at all.
 *
 * The Control Center page (ui/m1plus_pulldown.bin, opened by patch/m1plus.c) is the Main Menu page's twin (patch/menu.c "The Main Menu
 * page"): a row per tile with a switch and an up arrow on every shown row but the first, both pictures (insensitive); the row takes
 * every tap and decides by where it is: on the arrow's rectangle it moves the tile one place up, elsewhere it shows or hides it (a
 * tile shown joins the end). The shown tiles come first in order, the hidden ones after them in the stock order. Each change is saved
 * at once; a failed save is undone and the page stays as it was.
 */
#include "offsets.inc"
#include "stock.h"
#include "i18n.h"
#include "home.h"
#include "common.h"
#include "entries.h"
#include "battery.h"
#include "lineout.h"
#include "shot.h"
#include "covercache.h"
#include "radio.h"
#include "podcasts.h"
#include "lvhost.h"
#include "lvcc.h"

#define PD_N 16 /* every tile: the eight stock ones, then ours (ids '8', '9', 'a' ... 'f') */
#define PD_STOCK 8 /* ids 0-7 are the stock tiles: the default shows them in this order */
#define PD_SLOTS 8 /* the pull-down has room for eight tiles: a file that shows more is invalid */
#define PD_FILE_MAX 20 /* tools/pod_pages.py PULLDOWN_FILE_MAX */

enum {
    PD_SLEEP = PD_STOCK,
    PD_SETTINGS,
    PD_EQ,
    PD_POWER,
    PD_AIRPLAY,
    PD_DLNA,
    PD_TRANSFER,
    PD_SHOT
}; /* the ids of our tiles (AirPlay and DLNA are switches, not actions) */

#define PD_ACT_WIFI (PD_N + 0u) /* long press on the Wi-Fi tile */
#define PD_ACT_BT (PD_N + 1u) /* long press on the Bluetooth tile */
#define PD_ACT_NP (PD_N + 2u) /* a tap on page 2's Now Playing card */
#define PD_ACT_QUEUE (PD_N + 3u) /* page 2's Up Next, Go to Artist and Go to Album discs */
#define PD_ACT_ARTIST (PD_N + 4u)
#define PD_ACT_ALBUM (PD_N + 5u)
#define PD_ACT_PODS \
    (PD_N + \
     7u) /* page 2's podcast and audiobook discs: the Podcasts and Audiobooks pages, the episode's notes (the show's or the book's page) */
#define PD_ACT_BOOKS (PD_N + 8u)
#define PD_ACT_NOTES (PD_N + 10u)
#define PD_ACT_RD_NP \
    (PD_N + \
     20u) /* page 2 for a radio station: its card (Radio Now Playing), the four discs (My Stations, Recently Played, Station Info, Search) */
#define PD_ACT_RD_MY (PD_N + 21u)
#define PD_ACT_RD_RECENT (PD_N + 22u)
#define PD_ACT_RD_INFO (PD_N + 23u)
#define PD_ACT_RD_SEARCH (PD_N + 24u)

static const char *pd_name(void *w);
static void pd_close_subpages(const char *name);
static void pd_close_children(const char *name);
static void *pd_by_name(const char *name);

/* The id of a file character ('0'-'9', 'a'-'f'), or PD_N. */
static unsigned pd_id(char c) {
    return c >= '0' && c <= '9' ? (unsigned)(c - '0') : c >= 'a' && c <= 'f' ? (unsigned)(c - 'a') + 10u : PD_N;
}

/* The shown tiles in order (ord, at least PD_N long) from the saved file; the count. The default: the eight stock tiles in stock order
 * (ord is then every id in order). */
static unsigned pd_load(unsigned char *ord) {
    char buf[PD_FILE_MAX];
    unsigned char tmp[PD_N];
    int fd, n;
    unsigned i, len, part = 0, k = 0, seen = 0;
    for (i = 0; i < PD_N; i++) ord[i] = (unsigned char)i;
    fd = open(PULLDOWN_FILE, 0, 0);
    if (fd < 0) return PD_STOCK;
    n = read(fd, buf, sizeof buf);
    close(fd);
    if (n <= 0 || n >= (int)sizeof buf) return PD_STOCK; /* empty, or too long to be a list */
    len = (unsigned)n - (buf[n - 1] == '\n');
    for (i = 0; i < len; i++) {
        unsigned id;
        if (buf[i] == '-') { /* the hidden part starts: once */
            if (part) return PD_STOCK;
            part = 1;
            continue;
        }
        id = pd_id(buf[i]);
        if (id >= PD_N || (seen >> id & 1)) return PD_STOCK;
        seen |= 1u << id;
        if (!part) {
            if (k >= PD_SLOTS) return PD_STOCK; /* more than the pull-down holds */
            tmp[k++] = (unsigned char)id;
        }
    }
    for (i = 0; i < k; i++) ord[i] = tmp[i];
    return k;
}

/* ---- helpers for LVGL Control Center (patch/lvcc.c) */

static int pd_switch_on(unsigned id) {
    return *(volatile unsigned char *)(id == PD_AIRPLAY ? AIRPLAY_FLAG : DLNA_FLAG) != 0;
}

unsigned pd_load_order(unsigned char *ord) { return pd_load(ord); }

void pd_toggle_net(unsigned id) {
    if (id == PD_AIRPLAY)
        airplay_switch();
    else if (id == PD_DLNA)
        dlna_switch();
    else
        return;
    if (pd_switch_on(id) && networkGetConnectStatus() <= 0) pod_toast(TR("Connect to Wi-Fi first"));
}

/* The three conditions of the stock tile handlers (0x475ad8): a tile does nothing while they hold. */
static int pd_blocked(void) {
    return *(int *)DROPDOWN_BUSY == 2 || *(int *)POWER_USBSTATE == 2 || airplayGetFlag() == 2;
}

int pd_is_blocked(void) { return pd_blocked(); }

/* The window in front is the one called name: it is left alone (window_manager_switch_to with the window itself is not what stock ever does). */
static int pd_front(const char *name) {
    void *wm = window_manager();
    const char *top = wm ? pd_name(window_manager_get_top_window(wm)) : (const char *)0;
    return top && !strcmp(top, name);
}

/* Our own page: when its window is already in the stack its sub-pages are closed and it is brought to the front, else it is opened afresh (a page of ours keeps one window, see pd_close_subpages);
 * a page already in front is left alone. Its callers are tiles: the page is rooted (pd_note_opener), not the sub-page of the window that happened to be in front. */
int pd_open_own(const char *window, int (*open_it)(void)) {
    void *w;
    if (pd_front(window)) return 1;
    pd_close_subpages(window);
    w = m1_restack_window(window);
    if (!w) {
        if (open_it() != 0) return 0;
        w = pd_by_name(window);
    }
    pd_note_opener(w, (void *)0);
    return 1;
}

/* ---- who opened what
 *
 * A page of ours that more than one route opens (the Volume page and its rows, Settings' Gain / Equalizer / Volume & Sound rows, the Equalizer tile) must not close a window it did not open: its sub-pages are not
 * "the windows above it" (a Settings page the Control Center opened over it, or the Equalizer opened from a tile over Volume, sit there too). pd_op records, for a window of ours, the window it was opened from:
 * open_page (patch/m1plus.c) notes the window in front when a page opens (a row tap is on the page in front); the tile and status bar routes (pd_open_page, rooted) note NULL. Entries: 16 in .scratch, no
 * allocation; an entry is cleared by its window's EVT_DESTROY (which also turns the entries opened from it into PD_ORPHAN: a freed address is never taken for an opener), and a full table first drops the
 * entries of windows that are no longer open. A window with no entry (stock's, or a full table) is nobody's child and is never closed by pd_close_children.
 * Reopening a page that is already in the stack: its entry follows the route that reopens it. A row tap makes the page in front its opener (Back returns there); a tile or the status bar makes it rooted. */
#define PD_OPS 16
#define PD_ORPHAN ((void *)1) /* the opener went away */
static struct {
    void *win, *from;
} pd_op[PD_OPS] __attribute__((section(".scratch")));

static int pd_find(void *w) {
    int i;
    for (i = 0; i < PD_OPS; i++)
        if (w && pd_op[i].win == w) return i;
    return -1;
}

void *pd_front_window(void) {
    void *wm = window_manager();
    return wm ? window_manager_get_top_window(wm) : (void *)0;
}

/* w is a window in the manager that is not closing. */
static int pd_alive(void *w) {
    void *wm = window_manager();
    unsigned n;
    if (!wm || !w) return 0;
    for (n = widget_count_children(wm); n--;)
        if (widget_get_child(wm, n) == w) return widget_is_window_opened(w) != 0;
    return 0;
}

static int pd_op_gone(void *ctx, void *e) {
    int i = pd_find(ctx);
    (void)e;
    if (i >= 0) pd_op[i].win = (void *)0;
    for (i = 0; i < PD_OPS; i++)
        if (pd_op[i].win && pd_op[i].from == ctx) pd_op[i].from = PD_ORPHAN;
    return RET_OK;
}

/* win was opened from `from` (NULL: by a tile or the status bar). */
void pd_note_opener(void *win, void *from) {
    int i = pd_find(win);
    if (!win) return;
    if (i < 0) {
        for (i = 0; i < PD_OPS && pd_op[i].win; i++) {
        }
        if (i == PD_OPS) { /* full: the entries of windows that are gone */
            int k;
            for (k = 0; k < PD_OPS; k++)
                if (!pd_alive(pd_op[k].win)) pd_op[k].win = (void *)0;
            for (i = 0; i < PD_OPS && pd_op[i].win; i++) {
            }
            if (i == PD_OPS) return;
        }
        if (!widget_on(win, EVT_DESTROY, pd_op_gone, win)) return;
        pd_op[i].win = win;
    }
    pd_op[i].from = from;
}

/* window_open for a page a row or a button of the page in front opens: that page is recorded as its opener. Every window of ours that can sit above a page pd_open_page reopens is opened through here. */
void *pd_window_open(const char *asset) {
    void *from = pd_front_window(), *win = window_open(asset);
    if (win && from) pd_note_opener(win, from);
    return win;
}

/* w was opened by the window `of` or by a window that was (its chain of openers leads to `of`). */
static int pd_under(void *w, void *of) {
    int i, hops;
    for (hops = 0; hops < PD_OPS; hops++) {
        i = pd_find(w);
        if (i < 0 || !pd_op[i].from || pd_op[i].from == PD_ORPHAN) return 0;
        if (pd_op[i].from == of) return 1;
        w = pd_op[i].from;
    }
    return 0;
}

/* w hangs from a window a tile or the status bar opened (a rooted entry) without passing through `of`. */
static int pd_rooted(void *w, void *of) {
    int i, hops;
    for (hops = 0; hops < PD_OPS; hops++) {
        i = pd_find(w);
        if (i < 0 || pd_op[i].from == PD_ORPHAN) return 0;
        if (!pd_op[i].from) return 1;
        if (pd_op[i].from == of) return 0;
        w = pd_op[i].from;
    }
    return 0;
}

/* The topmost window called name. */
static void *pd_by_name(const char *name) {
    void *wm = window_manager();
    unsigned n;
    if (!wm) return (void *)0;
    for (n = widget_count_children(wm); n--;) {
        const char *nm = pd_name(widget_get_child(wm, n));
        if (nm && !strcmp(nm, name)) return widget_get_child(wm, n);
    }
    return (void *)0;
}

/* The windows the page `name` opened (the chain of openers leads to it), wherever they are in the stack, are closed, the topmost first; nothing else is. */
static void pd_close_children(const char *name) {
    void *wm = window_manager(), *page = pd_by_name(name), *sub[8];
    unsigned n, i, k = 0;
    if (!wm || !page) return;
    n = widget_count_children(wm);
    for (i = 0; i < n && k < 8; i++) {
        void *w = widget_get_child(wm, i);
        if (w && pd_under(w, page) && widget_is_window_opened(w)) sub[k++] = w;
    }
    while (k--) window_close(sub[k]);
}

/* A page of ours that more than one route opens: left alone in front; else the windows it opened are closed (pd_close_children), and it is restacked, else open_it()ed. Every route goes through here: the
 * Control Center Equalizer tile and the Volume status bar tap (rooted), the Volume page's rows and Settings' Gain / Equalizer / Volume & Sound rows (not: the page in front is the opener). 1 when it is up. */
int pd_open_page(const char *window, int (*open_it)(void), int rooted) {
    void *from, *w;
    if (pd_front(window)) return 1;
    from = rooted ? (void *)0 : pd_front_window();
    pd_close_children(window);
    w = m1_restack_window(window);
    if (!w) {
        if (open_it() != 0) return 0;
        w = pd_by_name(window);
    }
    if (rooted)
        pd_note_opener(w, (void *)0);
    else if (pd_alive(from))
        pd_note_opener(w, from);
    return 1;
}

/* Power Off: what the power key's long press does (on_wm_keylong_fun 0x4ce03c), without the key: ignored while standby_mode is nonzero (a confirm is up, or poweroff_page has run) or the key's own
 * block word is 2; then the screen is lit, standby_mode = 1, the stock confirm (kind 1, the text of "msg_poweroff", modal, over the page like our confirms); Yes (CONFIRM_YES) opens poweroff_page,
 * whose init does the whole stock shutdown (resume record, stop, DAC off, splash, poweroff after ~2 s); any other answer sets standby_mode back to 0. This code never calls system() or reboots
 * (that would skip the resume save); the key-only byte stock also sets (0xa088d8) is not needed. */
static void pd_poweroff(void) {
    struct {
        int kind, ms;
        char text[MSGINFO_TEXT], text2[MSGINFO_TEXT];
    } info;
    if (*(int *)STANDBY_MODE != 0 || *(int *)POWERKEY_BLOCK == 2) return;
    awake_screen();
    *(int *)STANDBY_MODE = 1;
    memset(&info, 0, sizeof info);
    info.kind = MSGINFO_KIND;
    getFormatString("msg_poweroff", info.text, sizeof info.text);
    if (pod_confirm_dialog(&info) == CONFIRM_YES && navigator_to("poweroff_page") == RET_OK) return;
    *(int *)STANDBY_MODE = 0; /* No, Back, or a page that will not open */
}

/* The action of tile id (PD_SLEEP ..): our Sleep Timer page (as Now Playing's Sleep Timer row opens it), the Settings root and the Equalizer page the All Playback Settings row opens, or the Power Off
 * confirm. A page that will not open leaves nothing to show (the dialog is gone by now, as stock's own tile when navigator_to fails). */
static void pd_run(unsigned id) {
    if (id == PD_POWER)
        pd_poweroff();
    else if (id == PD_SLEEP) {
        pd_open_own("m1plus_sleeptimer_page", pod_open_sleeptimer);
    } else if (id == PD_SETTINGS)
        pd_open_own("m1plus_settings_page", pod_open_settings);
    else if (id == PD_EQ)
        pd_open_page("m1plus_peq_page", pod_open_peq, 1);
    else if (id == PD_TRANSFER && ns_transfer_ok())
        pd_open_page("m1plus_wifitransfer_page", pod_open_wifitransfer, 1); /* one window with Network Services' row */
    else if (id == PD_SHOT)
        shot_start(); /* the Developer > Screenshot row's confirm */
    else if (id == PD_ACT_WIFI) {
        if (access(KILL_SD, F_OK) == 0 || !pd_open_page("m1plus_wifi_page", wifipage_open, 1))
            navigator_to("systemset/wifi_page");
    } else if (id == PD_ACT_BT) {
        if (access(KILL_SD, F_OK) == 0 || !pd_open_page("m1plus_bluetooth_page", btpage_open, 1))
            navigator_to("systemset/bluetooth_page");
    } else if (id == PD_ACT_NP) {
        if (!lvh_player()) m1_open_now_playing();
    } else if (id == PD_ACT_QUEUE) {
        if (!lvh_queue() && lvplay_open_queue() != 0) navigator_to("dialog/playqueue_dialog");
    } else if (id == PD_ACT_ARTIST || id == PD_ACT_ALBUM) {
        if (!pm_goto(id == PD_ACT_ARTIST)) pod_toast(TR("Not found")); /* the More sheet's Look up rows */
    } else if (id == PD_ACT_PODS)
        podcasts_goto((const char *)0, 0);
    else if (id == PD_ACT_BOOKS)
        books_goto((const char *)0);
    else if (
        id ==
        PD_ACT_NOTES) { /* the playing episode's show and notes, the playing part's book (its page is its info too) */
        void *t = cc_playing();
        const char *path = t ? cc_str(t, REC_PATH) : "";
        if (bk_is_path(path))
            books_goto(path);
        else if (pc_is_path(path))
            podcasts_goto(path, id == PD_ACT_NOTES);
        else
            pod_toast(TR("Not found"));
    } else if (id == PD_ACT_RD_NP) {
        if (!lvh_player_radio()) rn_open(); /* the Home bar's card for a station (a stopped one too) */
    } else if (id == PD_ACT_RD_MY || id == PD_ACT_RD_RECENT || id == PD_ACT_RD_SEARCH)
        radio_open_at(id == PD_ACT_RD_MY ? RD_AT_MY : id == PD_ACT_RD_RECENT ? RD_AT_RECENT : RD_AT_SEARCH);
    else if (id == PD_ACT_RD_INFO && sinfo_open() != 0)
        pod_toast(TR("Not found")); /* Radio Now Playing's sheet row */
}

void pd_exec_action(unsigned id) { pd_run(id); }

static int pd_dialog_over(void) { /* a dialog, toast or modal is over the page in front */
    void *wm = window_manager(), *top, *main_w;
    if (!wm) return 0;
    top = window_manager_get_top_window(wm), main_w = window_manager_get_top_main_window(wm);
    return top && main_w && top != main_w;
}

#define PD_WAIT_MS 16
#define PD_WAIT_TRIES 60 /* about a second */
#define PD_GAVE_MS 5000
static struct {
    unsigned timer, gave_at; /* gave_at: when a wait ran out; a pull soon after it is stock's */
    int tries, gave;
} pd_wait __attribute__((section(".scratch")));

/* A pull that came before the page in front was up (Back to it a moment ago): Control Center once it is, or nothing. */
static int pd_wait_cb(const void *info) {
    int busy = lvh_unready();
    (void)info;
    if (busy && ++pd_wait.tries < PD_WAIT_TRIES) return RET_REPEAT;
    pd_wait.timer = 0;
    pd_wait.gave = busy, pd_wait.gave_at = time_now_ms();
    if (lvcc_is_open()) return RET_OK;
    if (busy || *(volatile int *)LOCK_PAGEFLAG || *(volatile int *)POWER_USBSTATE == 2 || !m1_screen_lit() ||
        pd_dialog_over() || lvcc_open() != 0)
        *(volatile int *)DROPDOWN_STATE = 0;
    return RET_OK;
}

/* The hook at on_wm_tsmove_fun's navigator_to("dialog/dropdown_dialog") (tools/pod.py PULLDOWN_DIALOG_SITE): tries LVGL Control Center first (when the kill switch is absent), falling back to stock
 * navigator_to(name). Returning 0 skips stock's post-dialog flag checks cleanly. */
int pd_open_dialog(const char *name) {
    if (lvcc_is_open() || pd_dialog_over()) return 0;
    if (access(KILL_SD, F_OK) != 0) {
        int gave = pd_wait.gave && time_now_ms() - pd_wait.gave_at < PD_GAVE_MS;
        if (!pd_wait.timer && !gave && lvh_unready())
            pd_wait.tries = 0, pd_wait.timer = timer_add(pd_wait_cb, (void *)0, PD_WAIT_MS);
        if (pd_wait.timer) {
            *(volatile int *)PRESSDOWN_Y = 480; /* this touch is used up, as after an open */
            return 0;
        }
        pd_wait.gave = 0;
        if (lvcc_open() == 0) return 0;
    }
    return navigator_to(name);
}

/* The Control Labels switch (Settings > Appearance): on by default; "0" hides every tile caption while keeping the discs in place. */
int pd_labels_setting(void) { return set_read(PDLABELS_FILE, '1') != '0'; }

int pd_labels_toggle(void) {
    int next = !pd_labels_setting();
    return home_write_atomic(PDLABELS_FILE, next ? "1\n" : "0\n") != 0 ? -1 : next;
}

/* ---- the Playback / System Settings tiles
 *
 * Stock marks "inside settings" in two words: syssetinto_flag (SYSSET_FLAG) and playsetinto_flag (PLAYSET_FLAG), which the page inits set to 1 and the Back handlers clear. The top-right Now Playing button
 * opens the player over the page without clearing either (the page stays in the window stack behind it), and the tile visitor of the stock pull-down init disables a tile and skips its click bind while its flag
 * is positive, so both tiles stay dead until Home clears the flags. Before the stock init runs the flags are made to say whether the page is where the user can be: a page that is gone, or has the player (Now
 * Playing, Radio Now Playing) or Home above it, is not inside settings (flag 0: the tile is enabled and bound as stock does, and its handler does what it always does, store 2 and quit the dialog); a page that is
 * in the stack with none of those above it is (flag 1; so a page the user returns to has its tile disabled again, as stock). Windows between the page and the front are its sub-pages. */
static const struct {
    const char *window, *nav; /* the page's window name (the asset's root) and the name navigator_to opens it by */
    const char *own; /* the window of our own page that replaces it (its sub-pages are windows above it), or none */
    volatile int *flag;
} PD_SET[2] = {{"sysset_page", "systemset/sysset_page", (const char *)0, (volatile int *)SYSSET_FLAG},
               {"playset_page", "playset/playset_page", "m1plus_playset_page", (volatile int *)PLAYSET_FLAG}};

static const char *pd_name(void *w) { return w ? *(const char **)((char *)w + WIDGET_NAME) : (const char *)0; }

/* A window that leaves settings: the player, Radio Now Playing, Home. */
static int pd_leaves(const char *nm) {
    return !strcmp(nm, "playing_page") || !strcmp(nm, "m1plus_radionp") || !strcmp(nm, "home_page");
}

/* The named window in the manager and whether a window that leaves settings is above it; 0 when there is none. */
static void *pd_window(void *wm, const char *name, int *above) {
    unsigned n = widget_count_children(wm);
    *above = 0;
    while (n--) {
        void *w = widget_get_child(wm, n);
        const char *nm = pd_name(w);
        if (!nm) continue;
        if (!strcmp(nm, name)) return w;
        if (pd_leaves(nm)) *above = 1;
    }
    return (void *)0;
}

/* Our page's sub-pages left in the stack (the windows right above it, up to the first that leaves settings: a picker or a slider page the top-right Now Playing button covered) are closed before the page is
 * restacked. A page of ours keeps one window (pod_fg, the slider pages' widgets): a sub-page left under the restacked page and opened again from it would be a second instance, and closing that one would
 * leave the first with no refresh and with the pointers of a destroyed window. A window that hangs from one a tile or the status bar opened (pd_rooted: the Volume page and the Equalizer, Gain and Volume & Sound
 * pages reached by those routes, with what they opened) is not closed: the user came to it by another route, and Back must return to it. */
static void pd_close_subpages(const char *name) {
    void *wm = window_manager(), *sub[8], *page;
    unsigned n, i, k = 0;
    if (!wm) return;
    n = widget_count_children(wm);
    for (i = 0; i < n && (!pd_name(widget_get_child(wm, i)) || strcmp(pd_name(widget_get_child(wm, i)), name)); i++) {
    }
    page = i < n ? widget_get_child(wm, i) : (void *)0;
    for (i++; i < n && k < 8; i++) {
        void *w = widget_get_child(wm, i);
        const char *nm = pd_name(w);
        if (nm && pd_leaves(nm)) break;
        if (w && !pd_rooted(w, page) && widget_is_window_opened(w)) sub[k++] = w;
    }
    while (k--) window_close(sub[k]); /* (the topmost first) */
}

static void pd_reconcile(void) {
    void *wm = window_manager();
    unsigned i;
    if (!wm) return;
    for (i = 0; i < 2; i++) {
        int above, above_own = 1;
        void *win = pd_window(wm, PD_SET[i].window, &above);
        void *own = PD_SET[i].own ? pd_window(wm, PD_SET[i].own, &above_own) : (void *)0;
        *PD_SET[i].flag = (win && widget_is_window_opened(win) && !above) ||
                          (own && widget_is_window_opened(own) && !above_own); /* (a page that is closing is gone) */
    }
}

/* The hook at the two navigator_to calls of on_wm_tsmove_fun that open the page a tile chose (flag 2): the page when it is still in the stack is brought to the front the way stock brings the player back
 * (window_manager_switch_to, nothing closed, Back returns to where the user came from); otherwise (or if that fails) stock's call. The page's own init sets the flag when it opens; a restacked page runs no
 * init, so the flag is set here; a page that will not open leaves no flag of 2. Any other name is the stock call. A tap only. The Playback name opens our Playback Settings page (m1plus_playset_page: restacked
 * when in the stack, else pod_open_playset), the stock list only when ours will not open; either window keeps the Playback flag (pd_reconcile). */
int pd_open_settings(const char *name) {
    unsigned i;
    int ret;
    for (i = 0; i < 2 && strcmp(name, PD_SET[i].nav); i++) {
    }
    if (i < 2 && PD_SET[i].own) pd_close_subpages(PD_SET[i].own);
    if (i < 2 && PD_SET[i].own && (m1_restack_window(PD_SET[i].own) || pod_open_playset() == 0)) {
        pd_note_opener(pd_by_name(PD_SET[i].own), (void *)0); /* a tile's page is rooted, as pd_open_own's */
        *PD_SET[i].flag = 1; /* our page replaces stock's list: restacked, else opened as the Settings row opens it */
        return RET_OK;
    }
    if (i < 2 && m1_restack_window(PD_SET[i].window)) {
        *PD_SET[i].flag = 1;
        return RET_OK;
    }
    ret = navigator_to(name);
    if (i < 2 && ret != RET_OK) *PD_SET[i].flag = 0;
    return ret;
}

/* The dialog's EVT_WINDOW_CLOSE, after stock's own handler (0x4756fc: dropdown_menu_state = 0, the 500 ms refresh timer removed, nothing else): the 10 ms slide timer (callback 0x47596c, its id in the property
 * "timer_idex", 0xffffffff for none) is cancelled as stock's pointer-down handler 0x47575c cancels it. Widget destruction is deferred to an idle, so a tick after the close would store state 3 (0x475ad4) with no
 * dialog and the swipe would be refused for ever. Writes no global; the state is stock's handler's. */
static int pd_on_close(void *dlg, void *evt) {
    unsigned v[4]; /* value_t: type at 0, the uint32 at 8 */
    (void)evt;
    if (!dlg || widget_get_prop(dlg, "timer_idex", v) != RET_OK) return RET_OK;
    if (value_uint32(v) == 0xffffffffu || !timer_count()) return RET_OK;
    widget_remove_timer(dlg, value_uint32(v));
    value_set_uint32(v, 0xffffffffu);
    widget_set_prop(dlg, "timer_idex", v);
    return RET_OK;
}

/* The bar copy's clock follows 24-Hour Time as the real bar does: stock's switch (change_time24h_12h) re-formats only the real bar's bar_dclock, so the copy kept the asset's
 * "hh:mm" (24 h) whatever the setting. With the switch off it takes the real bar's 12 h format. The dialog is built each time it opens, so a change shows the next time. */
static void pd_clock(void *dlg) {
    void *w = *(volatile unsigned char *)TIME_24H ? 0 : widget_lookup(dlg, PD_CLOCK_NAME, 1);
    if (w) digit_clock_set_format(w, PD_CLOCK_12H);
}

/* The hook (tools/pod.py PULLDOWN_INIT): reconcile flags, run stock, guard the slide timer and refresh the status bar copy on fallback. */
int m1plus_pulldown_init(void *dlg, void *ctx) {
    int ret;
    pd_reconcile();
    ret = stock_pulldown_init_trampoline(dlg, ctx);
    if (ret == RET_OK && dlg) {
        widget_on(dlg, EVT_WINDOW_CLOSE, pd_on_close, dlg); /* a refused bind leaves stock's behaviour */
        if (access(KILL_SD, F_OK) != 0) {
            bp_pulldown(dlg);
            lo_bar_refresh(dlg);
            pd_clock(dlg);
        }
    }
    return ret;
}

/* ---- the swipe's two gates (docs/modules/pulldown.md "Swipe gates and the window stack")
 *
 * on_wm_tsmove_fun opens the pull-down only while lockscreen_pageflag is not 1 (set by the lock page's init, cleared by its EVT_WINDOW_CLOSE) and dropdown_menu_state is 0 (its 0 is the dialog's own
 * EVT_WINDOW_CLOSE). A window that goes away without that event (stock's window manager can drop a close that arrives during an animation) leaves the word set for ever and the swipe dead until a reboot.
 * The hook runs before stock's on_wm_tsdown_fun and only clears: a flag is zeroed when no window of its name is in the window stack (a window under another page keeps its flag); nothing is closed, destroyed or opened, and
 * a flag is never set. With both words 0 (always, but for a lock screen or a pull-down on the way) it is two loads and the stock call.
 *
 * The third gate is usblink_status 2 (a computer has the card). check_usb_status stores it with the USB page's pending byte; the response timer clears the byte and opens usbmode_page (its result ignored), whose
 * close (usbmode_exit) stores 3. On an unplug the idle poll resets only 1 and 3, so a page that never opened or closed without its event leaves 2 for ever: no swipe, no card mount check, no auto standby.
 * The byte can also stay 1: Auto Update's modal scan dialog runs inside that timer, which does not fire again until the scan returns (then it opens the page, cable or not). Two hooks: pd_usb_poll wraps
 * the idle poll's call and, with state 2, the cable gone and no usbmode_page in the stack, drops the byte and stores 1, so the same call runs stock's own unplug (storage_config.sh stop, pc_check 0, state 0),
 * over the scan dialog too (stock's own scan runs with the state already 0 or 3). pd_usb_take is the timer's read of the byte: a request whose cable is gone is dropped, and its state 2 unplugged at once.
 * The touch hook covers a page lost with the cable never out: state 2, no page pending and no usbmode_page set the byte again. */
static int pd_off_state __attribute__((section(".scratch"))); /* 0 not read yet, 1 on, 2 kill switch */

static int pd_off(void) {
    if (!pd_off_state) pd_off_state = home_off() ? 2 : 1;
    return pd_off_state != 1;
}

/* true: a window of that name is in the stack, wherever. A window under another page keeps its word: its init does not run again when the page above closes, so a word cleared now would be wrong then (the
 * pull-down over the lock screen, a second pull-down). */
static int pd_present(void *wm, const char *name) {
    unsigned n = widget_count_children(wm);
    while (n--) {
        const char *nm = pd_name(widget_get_child(wm, n));
        if (nm && !strcmp(nm, name)) return 1;
    }
    return 0;
}

/* The hook (tools/pod.py TSDOWN): the two words made true, a lost USB page asked for again, then stock. */
int m1plus_tsdown(void *ctx, void *e) {
    volatile int *lock = (volatile int *)LOCK_PAGEFLAG, *state = (volatile int *)DROPDOWN_STATE;
    volatile unsigned char *pending = (volatile unsigned char *)USB_PAGE_PENDING;
    int lost = *(volatile int *)POWER_USBSTATE == 2 && *(volatile int *)POWER_EXT &&
               !*pending; /* host has the card, no page on the way */
    if ((*lock || *state || lost) && !pd_off()) {
        void *wm = window_manager();
        if (wm) {
            if (*lock && !pd_present(wm, "screensaver_page")) *lock = 0;
            if (*state && !lvcc_is_open() && !pd_present(wm, "dropdown_dialog")) *state = 0;
            if (lost && !pd_present(wm, "usbmode_page")) *pending = 1; /* the response timer opens the page */
        }
    }
    return stock_tsdown_trampoline(ctx, e);
}

/* The hook (tools/pod_pins.py USBPOLL_SITE): a USB state 2 whose cable is gone, with no usbmode_page left to run usbmode_exit, made stock's 1, then stock's poll, whose unplug branch runs
 * storage_config.sh stop, clears pc_check and stores 0. In USB DAC mode (POWER_FLAG 1) it first runs usbmode_exit's own stop, config_usbdac_lookback(0): the unplug's script does not end uac2_loopback,
 * and a page that went without its close event never ran the stop (a no-op when no loopback runs). */
int pd_usb_poll(void) {
    volatile int *usb = (volatile int *)POWER_USBSTATE;
    if (*usb == 2 && !*(volatile int *)POWER_EXT && !pd_off()) {
        void *wm = window_manager();
        if (wm && !pd_present(wm, "usbmode_page")) {
            if (*(volatile unsigned char *)POWER_FLAG == 1)
                config_usbdac_lookback(0); /* usbmode_exit's stop, which this page never ran */
            *usb = 1;
            *(volatile unsigned char *)USB_PAGE_PENDING = 0;
        }
    }
    return check_usb_status();
}

/* The hook (tools/pod_pins.py USBTAKE_SITE, the pod_usb_site stub): the response timer's USB page request, 0 for none. A request whose cable is gone is dropped, and a state 2 unplugged at once
 * (pd_usb_poll), so a cable back before the next idle pass meets stock's 0 -> 1 -> 2, not a stale 2. */
int pd_usb_take(void) {
    volatile unsigned char *pending = (volatile unsigned char *)USB_PAGE_PENDING;
    if (*pending && !*(volatile int *)POWER_EXT && !pd_off()) {
        *pending = 0;
        if (*(volatile int *)POWER_USBSTATE == 2) pd_usb_poll();
    }
    return *pending;
}
