/* M1+ Music's customisable main menu: which items show, in which order, which of the others the Extras page lists, and the
 * Main Menu and Settings > Extras pages that edit it.
 *
 * Copyright (c) 2026 Xin. MIT licence (see LICENSE).
 *
 * The menu's asset (ui/m1plus_menu.bin) holds a stock list row for every item in the default order (the nine
 * menu items, the nine Extras tiles: Favorites ... CD Ripper, then Settings and the Pod: POD_MENU_ITEMS in all), then the Extras row (the
 * last, always shown, never hidden or moved); ui/m1plus_extras.bin holds the same row for every item. The setting is one small file,
 * MENU_FILE: the shown items in menu order, one character each (the item id, its row index: '0'..'8', then 'a'..'i' for ids 9..17,
 * 'j' for Settings, id 18, 'k' for the Pod, id 19), then optionally '-' and the items turned off (the Extras page does not list them), then a newline
 * ("12345\n", Cover Flow ... Playlists, is the default; Now Playing, Shuffle, Settings and the Pod are items that are hidden by default). It is read,
 * strictly, every time the menu, the Extras page or a customise page opens (and when the menu comes back to the foreground):
 * known characters only, no id twice (in either part or across them), '-' at most once, Settings never after it (it stays
 * reachable), a file shorter than POD_MENU_FILE_MAX; anything else, or no file, is the default list with nothing off
 * (tools/pod_pages.py parse_menu_full is the model, test/pod/menu.py fuzzes the two against each other). Nothing here can fail the
 * page open: a row or the list missing from the tree leaves the asset as it is.
 *
 * Arranging is plain widget calls on the stock list: a hidden row is hidden and insensitive (this AWTK
 * hit-tests hidden widgets) and parked at y 0, the shown ones are moved to y = position x ROW_H, and the
 * scroll_view's virtual_h and offset are set for the shown rows (the Artists list does the same for its
 * rows), and the children are stacked in the order they are shown (the stock list_view lays its visible rows out in child
 * order whenever the window is marked for relayout, and its paint hook assumes y order; see menu_arrange). Extras shows the
 * items the menu does not show and the list does not turn off, in a fixed order (tools/pod_pages.py EXTRAS_ORDER): the default
 * four titled groups (Play, Library, Collections, Tools), each with a section header above its first listed row.
 *
 * The Main Menu page (ui/m1plus_mainmenu.bin, opened by patch/m1plus.c) is an Edit-mode list (docs/modules/selmode.md "Reorder"): under the caption "On Home" the shown items in menu order, each with the select mark
 * (on) at the left and the reorder handle at the right; under "In Extras" the hidden ones in the default order, mark off, dimmed, no handle. A tap on a row toggles the item (shown ones join the end of the menu,
 * and an item shown has its off flag cleared); a press in a shown row's handle zone lifts the row at once (patch/lift.c, the lift's view is the "On Home" caption: it stays at y 0, so its local
 * coordinates are the content's), the others close up around the slot, and the drop saves the new order. The settings > Extras page (ui/m1plus_extrascfg.bin): a row (the whole row toggles, the mark at its left,
 * dimmed when off) per item but Settings, only the rows the menu does not show, in the Extras order, no handle; mark on = listed on Extras, off = turned off. Each change is saved at once (a failed save is
 * undone) and the rows move in place; the menu and the Extras page arrange again when they are back in front.
 */
#include "offsets.inc"
#include "stock.h"
#include "i18n.h"
#include "home.h"
#include "common.h"
#include "grid.h"
#include "entries.h"
#include "lift.h"

#define N POD_MENU_ITEMS
#define CUSTOMIZE POD_SETTINGS_ID

static struct {
    unsigned char order[N]; /* the shown items, in menu order */
    unsigned n;
    unsigned off; /* bit id: the item is turned off (not listed on Extras); never a shown item or Settings */
} mn __attribute__((section(".scratch")));

static m1_wl_t cm __attribute__((section(".scratch"))); /* the Main Menu page while it is open */
_Static_assert(N <= M1_WL_MAX, "the Main Menu page holds at most M1_WL_MAX rows");

static struct { /* the Settings > Extras page while it is open (no row for Settings: row[CUSTOMIZE] is 0) */
    void *row[N], *mark[N], *dim[N], *hdr[POD_EXTRAS_GROUPS], *win,
        *sv; /* hdr: the group section headers (a missing one: 0) */
} xc __attribute__((section(".scratch")));

static const unsigned char EX_ORDER[N] = POD_EXTRAS_ORDER; /* the Extras page's rows (item ids), top to bottom */

static const unsigned char EX_GROUP[N] = POD_EXTRAS_GROUP; /* the Extras group (section header) of each item id */

static void
mn_defaults(void) { /* tools/pod_pages.py DEFAULT_MENU: Cover Flow, Albums, Artists, Songs, Playlists ("12345") */
    static const unsigned char ids[POD_MENU_DEFAULT] = POD_MENU_DEFAULT_IDS;
    unsigned i;
    for (i = 0; i < POD_MENU_DEFAULT; i++) mn.order[i] = ids[i];
    mn.n = POD_MENU_DEFAULT;
    mn.off = 0;
}

/* The item id of a saved character ('0'..'8' the menu items, 'a'..'p' the Extras tiles, ids 9..24), or 255. */
static unsigned mn_id(unsigned c) {
    if (c - '0' < 9) return c - '0';
    if (c - 'a' < 16) return 9 + c - 'a';
    return 255;
}

static char mn_char(unsigned id) { return (char)(id < 9 ? '0' + id : 'a' + (id - 9)); }

/* The saved list, or the defaults. */
static void mn_load(void) {
    char buf[POD_MENU_FILE_MAX];
    int fd, n;
    unsigned i, len, part = 0, k = 0, seen = 0, off = 0;
    unsigned char ord[N];
    mn_defaults();
    fd = open(MENU_FILE, 0, 0);
    if (fd < 0) return;
    n = read(fd, buf, sizeof buf);
    close(fd);
    if (n <= 0 || n >= (int)sizeof buf) return; /* empty, or too long to be a list */
    len = (unsigned)n - (buf[n - 1] == '\n');
    for (i = 0; i < len; i++) {
        unsigned id;
        if (buf[i] == '-') { /* the off part starts: once */
            if (part) return;
            part = 1;
            continue;
        }
        id = mn_id((unsigned char)buf[i]);
        if (id >= N || (seen >> id & 1)) return;
        seen |= 1u << id;
        if (!part)
            ord[k++] = (unsigned char)id;
        else if (id == CUSTOMIZE)
            return; /* Settings can never be turned off */
        else
            off |= 1u << id;
    }
    for (i = 0; i < k; i++) mn.order[i] = ord[i];
    mn.n = k;
    mn.off = off;
}

static int mn_save(void) {
    char buf[N + 4];
    unsigned i, k = mn.n;
    for (i = 0; i < mn.n; i++) buf[i] = mn_char(mn.order[i]);
    if (mn.off) { /* the off items in the Extras order (pod_pages.format_menu) */
        buf[k++] = '-';
        for (i = 0; i < N; i++)
            if (mn.off >> EX_ORDER[i] & 1) buf[k++] = mn_char(EX_ORDER[i]);
    }
    buf[k++] = '\n';
    buf[k] = 0;
    return home_write_atomic(MENU_FILE, buf);
}

static void *mn_find(void *win, const char *base, unsigned i) {
    char name[24];
    snprintf(name, sizeof name, "%s%u", base, i);
    return widget_lookup(win, name, 1);
}

/* Row w at y (shown) or parked at y 0 and hidden. */
static void mn_put(void *w, int y, int on) {
    widget_move(w, 0, on ? y : 0);
    m1_show(w, on);
}

static void mn_place(void *w, unsigned pos, int on) { /* ... at position pos of the 52 px rows */
    mn_put(w, (int)pos * POD_ROW_H, on);
}

/* A section header (a caption, tools/pod_ui.py extras_header): at y or parked, shown or hidden, and never sensitive: a touch on it falls to the list. */
static void mn_header(void *w, int y, int on) {
    widget_move(w, 0, on ? y : 0);
    widget_set_visible(w, on, 0);
    widget_set_sensitive(w, 0);
}

static int mn_shown(unsigned id);
static int mn_listed(unsigned id);

/* Stack the Extras page (cfg 0) or Settings > Extras (cfg 1): per group, in the fixed order, its header (if the asset has it) above the group's first listed row, then
 * its rows; the groups with no listed row have their headers hidden, and the unlisted rows are hidden, last. A row is listed when the menu does not show the item and,
 * on the Extras page, the list did not turn it off (the Settings > Extras page lists the turned-off ones too, and has no row for Settings: row[CUSTOMIZE] is 0).
 * tools/pod_pages.py extras_display / extras_layout are the model. seq gets the children in stacking order; returns their count, and the list's height in *vh. */
static unsigned mn_extras(void *const *row, void *const *hdr, int cfg, void **seq, int *vh) {
    unsigned g, i, k = 0;
    int y = 0, has[POD_EXTRAS_GROUPS];
    for (g = 0; g < POD_EXTRAS_GROUPS; g++) {
        has[g] = 0;
        for (i = 0; i < N; i++) {
            unsigned id = EX_ORDER[i];
            if (EX_GROUP[id] != g || !row[id] || !(cfg ? !mn_shown(id) : mn_listed(id))) continue;
            if (!has[g] && hdr[g]) {
                mn_header(hdr[g], y, 1);
                seq[k++] = hdr[g];
                y += POD_EXTRAS_HDR_H;
            }
            has[g] = 1;
            mn_put(row[id], y, 1);
            seq[k++] = row[id];
            y += POD_ROW_H;
        }
    }
    for (g = 0; g < POD_EXTRAS_GROUPS; g++)
        if (!has[g] && hdr[g]) {
            mn_header(hdr[g], 0, 0);
            seq[k++] = hdr[g];
        }
    for (i = 0; i < N; i++) {
        unsigned id = EX_ORDER[i];
        if (!row[id] || (cfg ? !mn_shown(id) : mn_listed(id))) continue;
        mn_place(row[id], 0, 0);
        seq[k++] = row[id];
    }
    *vh = y;
    return k;
}

static int mn_shown(unsigned id) {
    unsigned i;
    for (i = 0; i < mn.n; i++)
        if (mn.order[i] == id) return 1;
    return 0;
}

/* The Extras page lists an item the menu does not show and the list did not turn off; never Settings (its button is in the page's navbar, its row stays hidden). */
static int mn_listed(unsigned id) { return id != CUSTOMIZE && !mn_shown(id) && !(mn.off >> id & 1); }

/* The stock list_view gives its scroll_view a paint-children hook (list_view_on_add_child, sw 0xf4 @0x610f10, stock
 * function 0x610364) that returns at the first visible child whose top is below the canvas: it takes the children to be
 * in y order. The plain painter (what a scroll_view outside a list_view uses) has no such early exit, so a page whose
 * rows are placed by hand lets the scroll_view use that one. Only the exact stock hook on a real scroll_view is cleared. */
static void mn_plain_paint(void *sv) {
    if (*(unsigned *)((char *)sv + W_VT) == SV_VTABLE && *(unsigned *)((char *)sv + SV_PAINT_CHILDREN) == LV_PAINT_HOOK)
        *(unsigned *)((char *)sv + SV_PAINT_CHILDREN) = 0;
}

void menu_plain_paint(void *sv) { mn_plain_paint(sv); } /* patch/pulldown.c: its page lays its rows out by hand too */

/* The menu (extras 0) or the Extras page (extras 1) as the saved list says. The stock list_view lays its visible rows
 * out again, in child order (children_layouter_list_view @0x60edbc, set_virtual_h @0x60f40c), whenever the window is
 * marked for relayout (widget_set_visible does that, and the main loop lays out before every paint, @0x697bf4): the
 * first frame after the menu comes back from the lock screen showed the asset's order. So the children are stacked in
 * the order they are shown (hidden rows last, they are skipped), and that layout gives the rows the y and the virtual
 * height set here: any relayout leaves the page as it is.
 *
 * The Home pins (patch/pins.c), PIN_H(1 or 2) high, are the first child while visible: the rows start below them (y = the pins' height + row x 52).
 * The menu's list has three more non-row children (the Home instance's): the Daily Mix section (patch/dailymix.c), DM_SEC_H high, which follows the shown rows (below Extras:
 * the rows keep their places, the section sits at y = shown rows x 52 while it is visible), the Recently Played shelf (patch/recent.c), one to three rows of covers high
 * (its own height), right after the section, the Listening Stats card (patch/lspage.c), LHC_SEC_H high (the three in the order of Settings > Home Screen > Sections), and the trailing spacer row pod_pad (the mini player bar's padding), the last child. All four are skipped
 * by the layouter while hidden. The list keeps its scroll position (clamped to the new
 * range): a page just opened is at the top, and the menu back in front (from a page it opened) stays where it was. Returns 0 when
 * the asset is not ours (nothing was changed). */
/* The Home sections (the ids of the Sections page's rows) and their letters in SECTIONS_FILE. */
#define SC_DAILY 0
#define SC_SHELF 1
#define SC_WEEK 2
#define SC_N 3
static const char SC_CHARS[SC_N] = {'d', 'r', 'l'};

/* The Home sections' order (SECTIONS_FILE), first to last: the file's letters in turn (an unknown or repeated one is skipped), then the sections it does not name, in the default order
 * (Daily Mix, Recent Albums, Listening Stats). So "r" is Recent Albums first, and no file the default. */
static void mn_sections(unsigned char order[SC_N]) {
    char buf[SC_N + 2];
    unsigned seen = 0, k = 0, i, id;
    int fd = open(SECTIONS_FILE, 0, 0), n = 0;
    if (fd >= 0) {
        n = read(fd, buf, sizeof buf);
        close(fd);
    }
    for (i = 0; n > 0 && i < (unsigned)n; i++)
        for (id = 0; id < SC_N; id++)
            if (buf[i] == SC_CHARS[id] && !(seen >> id & 1)) {
                seen |= 1u << id;
                order[k++] = (unsigned char)id;
            }
    for (id = 0; id < SC_N; id++)
        if (!(seen >> id & 1)) order[k++] = (unsigned char)id;
}

static int mn_arrange(void *win, int extras) {
    void *sv = widget_lookup(win, "pod_scrollview", 1), *row[POD_MENU_ROWS], *hdr[POD_EXTRAS_GROUPS],
         *seq[POD_MENU_ROWS + POD_EXTRAS_GROUPS + 4];
    void *pins = extras ? (void *)0
                        : widget_lookup(win, "pod_pins", 1); /* the Home pins (patch/pins.c), if the asset has them */
    void *pad = extras
                    ? (void *)0
                    : widget_lookup(
                          win, "pod_pad",
                          1); /* the menu's trailing spacer row (the mini player bar's padding), if the asset has it */
    void *shelf =
        extras ? (void *)0 : widget_lookup(win, "pod_shelf", 1); /* the Recently Played shelf, if the asset has it */
    void *daily =
        extras ? (void *)0
               : widget_lookup(win, "pod_daily", 1); /* the Daily Mix section (patch/dailymix.c), if the asset has it */
    void *week = extras ? (void *)0
                        : widget_lookup(win, "pod_lsweek",
                                        1); /* the Listening Stats card (patch/lspage.c), if the asset has it */
    unsigned total = extras ? POD_EXTRAS_ROWS : POD_MENU_ROWS, i, pos = 0, k = 0;
    int vh, max, shelf_h, daily_h, week_h, rows_h, pins_h;
    if (!sv) return 0;
    for (i = 0; i < total; i++) {
        row[i] = mn_find(win, "pod_row", i);
        if (!row[i]) return 0; /* not our asset: leave it as it is */
    }
    mn_load();
    pins_h = pins && widget_get_visible(pins) ? widget_get_prop_int(pins, "h", PIN_HMAX)
                                              : 0; /* the pins' own height: one or two rows of tiles */
    shelf_h = shelf && widget_get_visible(shelf)
                  ? widget_get_prop_int(shelf, "h", SH_HMAX)
                  : 0; /* its own height: one to three rows of covers (patch/recent.c sets it) */
    daily_h = daily && widget_get_visible(daily) ? widget_get_prop_int(daily, "h", DM_SEC_H)
                                                 : 0; /* the card's section: a fixed DM_SEC_H */
    week_h =
        week && widget_get_visible(week) ? LHC_SEC_H : 0; /* the Listening Stats card's section: a fixed LHC_SEC_H */
    if (extras) { /* the rows the menu does not show and the list did not turn off, in the fixed Extras order, under the headers of their groups; the others hidden, last */
        for (i = 0; i < POD_EXTRAS_GROUPS; i++)
            hdr[i] = mn_find(win, "pod_hdr", i); /* (a missing header: that group has none) */
        k = mn_extras(row, hdr, 0, seq, &vh);
        for (i = 0; i < k; i++) widget_restack(seq[i], i);
        rows_h = vh;
    } else {
        if (pins) {
            widget_move(pins, 0, 0);
            seq[k++] = pins; /* first: above every row (hidden, the layouter skips it) */
        }
        for (i = 0; i < mn.n; i++) {
            seq[k++] = row[mn.order[i]];
            mn_put(row[mn.order[i]], pins_h + (int)pos++ * POD_ROW_H, 1);
        }
        seq[k++] = row[N];
        mn_put(row[N], pins_h + (int)pos++ * POD_ROW_H, 1); /* Extras: always shown, always the last row */
        rows_h = pins_h + (int)pos * POD_ROW_H;
        {
            /* the sections below the rows (hidden, the layouter skips them), in the order of Settings > Home Screen > Sections */
            unsigned char ord[SC_N];
            void *sec[SC_N] = {daily, shelf, week};
            int h[SC_N] = {daily_h, shelf_h, week_h}, y = rows_h, j;
            mn_sections(ord);
            for (j = 0; j < SC_N; j++)
                if (sec[ord[j]]) {
                    widget_move(sec[ord[j]], 0, y);
                    seq[k++] = sec[ord[j]];
                    y += h[ord[j]];
                }
        }
        for (i = 0; i < N; i++)
            if (!mn_shown(i)) {
                seq[k++] = row[i];
                mn_place(row[i], 0, 0);
            }
        if (pad) seq[k++] = pad; /* last: after the shown rows (the layouter skips the hidden ones in between) */
        for (i = 0; i < k; i++) widget_restack(seq[i], i);
    }
    mn_plain_paint(sv);
    /* the spacer row is visible only while the mini player bar shows (patch/minibar.c mb_pad); then it is the last row, MB_PAD high, and the
     * stock layout, which sums the heights of the visible children, keeps it */
    if (pad) widget_move(pad, 0, rows_h + daily_h + shelf_h + week_h);
    vh = rows_h + daily_h + shelf_h + week_h + (pad && widget_get_visible(pad) ? MB_PAD : 0);
    widget_set_prop_int(sv, "virtual_h", vh);
    max = vh - widget_get_prop_int(sv, "h", 0); /* a shorter list may not stay scrolled past its end */
    if (max < 0) max = 0;
    if (widget_get_prop_int(sv, "yoffset", 0) > max) widget_set_prop_int(sv, "yoffset", max);
    widget_invalidate_force(sv, (void *)0);
    return 1;
}

void menu_arrange(void *win, int extras) { mn_arrange(win, extras); }

/* A section of the Home list (the Recently Played shelf, patch/recent.c; the Daily Mix card, patch/dailymix.c) shows or hides: visible and sensitive together;
 * the list keeps its place. Nothing changes when the asset has no such section or is not ours. */
static void mn_section(void *win, const char *name, int on) {
    void *sec = widget_lookup(win, name, 1);
    int was;
    if (!sec) return;
    was = widget_get_visible(sec);
    if (!was && !on)
        return; /* still hidden: nothing to do (a visible section is arranged again: its height may have changed) */
    m1_show(sec, on);
    if (!mn_arrange(win, 0)) m1_show(sec, was);
}

void menu_shelf(void *win, int on) { mn_section(win, "pod_shelf", on); }
void menu_daily(void *win, int on) { mn_section(win, "pod_daily", on); }
void menu_lsweek(void *win, int on) { mn_section(win, "pod_lsweek", on); }
void menu_pins(void *win, int on) { mn_section(win, "pod_pins", on); }

/* ---- the Main Menu page (the rows, their layout and the lift are patch/lift.c m1_wl_*) */

static void cm_rebuild(void) {
    unsigned i, k = mn.n;
    for (i = 0; i < mn.n; i++) cm.order[i] = mn.order[i];
    for (i = 0; i < N; i++)
        if (!mn_shown(i)) cm.order[k++] = (unsigned char)i;
    cm.n = mn.n;
}

/* Keep the change if it saved (1), else put the list back (and leave the page as it is). */
static int cm_commit(const unsigned char *old, unsigned old_n, unsigned old_off, unsigned id) {
    unsigned i;
    if (mn_save() != 0) {
        mn.off = old_off;
        for (i = 0; i < old_n; i++) mn.order[i] = old[i];
        mn.n = old_n;
        return 0;
    }
    cm_rebuild();
    m1_wl_layout(&cm, id);
    return 1;
}

static void cm_toggle(unsigned id) {
    unsigned i, k = 0;
    unsigned char old[N];
    unsigned old_n = mn.n, old_off = mn.off;
    for (i = 0; i < mn.n; i++) old[i] = mn.order[i];
    if (mn_shown(id)) { /* hidden: it shows on Extras (its off flag was clear while it was shown) */
        for (i = 0; i < old_n; i++)
            if (old[i] != id) mn.order[k++] = old[i];
        mn.n = k;
    } else if (mn.n < N) { /* shown again at the end of the menu: no longer turned off */
        mn.order[mn.n++] = (unsigned char)id;
        mn.off &= ~(1u << id);
    }
    cm_commit(old, old_n, old_off, id);
}

/* The shown item at position from goes to position to (the others close up); saved at once. 1 when it saved. */
static int cm_reorder(int from, int to) {
    unsigned char old[N], id = mn.order[from];
    unsigned old_n = mn.n, old_off = mn.off;
    int i;
    for (i = 0; i < (int)mn.n; i++) old[i] = mn.order[i];
    for (i = 0; i < (int)old_n; i++) mn.order[m1_moved(i, from, to)] = old[i];
    return cm_commit(old, old_n, old_off, id);
}

/* The navbar's restore button, after the confirm: the shown list is the default one, in the default order; the Extras off list stays, but for the items now shown. Saved like any change
 * (a failed save puts the list back); the page lays out again and scrolls to the top. */
static int cm_restore(void *ctx, void *e) {
    unsigned i, old_n = mn.n, old_off = mn.off;
    unsigned char old[N];
    (void)ctx;
    (void)e;
    if (!cm.win || !pod_confirm(TR("Restore the default Main Menu?"))) return RET_OK;
    for (i = 0; i < mn.n; i++) old[i] = mn.order[i];
    mn_defaults();
    mn.off = old_off;
    for (i = 0; i < mn.n; i++) mn.off &= ~(1u << mn.order[i]);
    if (cm_commit(old, old_n, old_off, 255)) widget_set_prop_int(cm.sv, "yoffset", 0);
    return RET_OK;
}

/* The Main Menu page is up (patch/m1plus.c open_page): lay it out from the saved list and bind its rows. */
void menu_custom_opened(void *win) {
    if (!m1_wl_open(&cm, win, N)) return;
    mn_plain_paint(cm.sv);
    cm.reorder = cm_reorder;
    cm.toggle = cm_toggle;
    mn_load();
    cm_rebuild();
    m1_wl_layout(&cm, 255);
    m1_wl_bind(&cm);
    m1_bind(win, "btn_restore", cm_restore,
            (void *)0); /* the navbar's restore button (a missing one: nothing happens) */
}

/* ---- the Settings > Home Screen > Sections page: Daily Mix, Recent Albums and Listening Stats (the Listening Stats card) as Edit-mode rows of one list (ids SC_*; m1_wl_open_list). A tap on a row
 * flips its setting (dailymix_toggle, recent_toggle, lshome_toggle: the files stay as they are); a lift by the handle moves it, the order saved as SECTIONS_FILE. An off row stays in place with its handle. */

static m1_wl_t sc __attribute__((section(".scratch"))); /* the Sections page while it is open */

static void sc_layout(unsigned focus) {
    mn_sections(sc.order);
    sc.on_bits = (unsigned)(dailymix_setting() ? 1 << SC_DAILY : 0) | (unsigned)(recent_setting() ? 1 << SC_SHELF : 0) |
                 (unsigned)(lshome_setting() ? 1 << SC_WEEK : 0);
    m1_wl_layout(&sc, focus);
}

static int sc_set(unsigned id) {
    return id == SC_DAILY ? dailymix_setting() : id == SC_SHELF ? recent_setting() : lshome_setting();
}

static int sc_flip(unsigned id) {
    return id == SC_DAILY ? dailymix_toggle() : id == SC_SHELF ? recent_toggle() : lshome_toggle();
}

static void sc_toggle(unsigned id) {
    if (sc_flip(id) < 0) return; /* not saved: unchanged */
    sc_layout(id);
}

/* Save an order: its sections' letters, first to last. */
static int sc_save(const unsigned char order[SC_N]) {
    char buf[SC_N + 2];
    unsigned i;
    for (i = 0; i < SC_N; i++) buf[i] = SC_CHARS[order[i]];
    buf[SC_N] = '\n', buf[SC_N + 1] = 0;
    return home_write_atomic(SECTIONS_FILE, buf);
}

static int sc_reorder(int from, int to) {
    unsigned char now[SC_N], id = sc.order[from];
    int i;
    for (i = 0; i < SC_N; i++) now[m1_moved(i, from, to)] = sc.order[i];
    if (sc_save(now) != 0) return 0; /* not saved: the rows stay as they were */
    sc_layout(id);
    return 1;
}

/* The navbar's restore button, after the confirm: every section on, in the default order. */
static int sc_restore(void *ctx, void *e) {
    static const unsigned char def[SC_N] = {SC_DAILY, SC_SHELF, SC_WEEK};
    unsigned id;
    (void)ctx;
    (void)e;
    if (!sc.win || !pod_confirm(TR("Restore the default sections?"))) return RET_OK;
    for (id = 0; id < SC_N; id++)
        if (!sc_set(id)) sc_flip(id);
    sc_save(def);
    sc_layout(255);
    widget_set_prop_int(sc.sv, "yoffset", 0);
    return RET_OK;
}

void menu_sections_opened(void *win) {
    if (!m1_wl_open_list(&sc, win, SC_N)) return;
    mn_plain_paint(sc.sv);
    sc.reorder = sc_reorder;
    sc.toggle = sc_toggle;
    sc_layout(255);
    m1_wl_bind(&sc);
    m1_bind(win, "btn_restore", sc_restore,
            (void *)0); /* the navbar's restore button (a missing one: nothing happens) */
}

/* ---- the Settings > Extras page */

/* An item's mark and veil: on = listed on Extras. */
static void xc_look(unsigned id) {
    int off = mn.off >> id & 1;
    image_base_set_image(xc.mark[id], off ? "unselect" : "selected");
    widget_set_visible(xc.dim[id], off, 0);
    widget_set_sensitive(xc.dim[id], 0);
}

/* Lay the rows out: the items the menu does not show, in the Extras order, the others hidden (last); each mark is on when the
 * Extras page lists the item. The list is scrolled to the top when the page opens, and clamped later. */
static void xc_layout(void) {
    unsigned i, k;
    void *seq[N + POD_EXTRAS_GROUPS];
    int vh, max;
    for (i = 0; i < N; i++) {
        unsigned id = EX_ORDER[i];
        if (id != CUSTOMIZE && !mn_shown(id)) xc_look(id);
    }
    k = mn_extras(xc.row, xc.hdr, 1, seq, &vh); /* the rows under their group's header, the others hidden last */
    for (i = 0; i < k; i++) widget_restack(seq[i], i);
    widget_set_prop_int(xc.sv, "virtual_h", vh);
    max = vh - widget_get_prop_int(xc.sv, "h", 0);
    if (max < 0) max = 0;
    if (widget_get_prop_int(xc.sv, "yoffset", 0) > max) widget_set_prop_int(xc.sv, "yoffset", max);
    widget_invalidate_force(xc.win, (void *)0);
}

/* A tap on a row: turn the item off the Extras page or back on, saved at once (a failed save is undone). */
static int xc_on_row(void *ctx, void *e) {
    unsigned id = (unsigned)(long)ctx, old_off = mn.off;
    (void)e;
    if (id == CUSTOMIZE || mn_shown(id)) return RET_OK;
    mn.off ^= 1u << id;
    if (mn_save() != 0) mn.off = old_off;
    xc_look(id);
    widget_invalidate_force(xc.win, (void *)0);
    return RET_OK;
}

/* The navbar's restore button, after the confirm: every item is listed on Extras again (the off list cleared); the shown Main Menu list is untouched. */
static int xc_restore(void *ctx, void *e) {
    unsigned old_off = mn.off;
    (void)ctx;
    (void)e;
    if (!xc.win || !pod_confirm(TR("Show all items in Extras?"))) return RET_OK;
    mn.off = 0;
    if (mn_save() != 0) mn.off = old_off;
    xc_layout();
    widget_set_prop_int(xc.sv, "yoffset", 0);
    widget_invalidate_force(xc.win, (void *)0);
    return RET_OK;
}

static int xc_on_destroy(void *ctx, void *e) {
    (void)ctx;
    (void)e;
    memset(&xc, 0, sizeof xc);
    return RET_OK;
}

/* The Settings > Extras page is up (patch/m1plus.c open_page): lay it out from the saved list and bind its rows. */
void menu_extras_opened(void *win) {
    unsigned i;
    memset(&xc, 0, sizeof xc);
    for (i = 0; i < N; i++) {
        if (i == CUSTOMIZE) continue; /* Settings has no row: it is never turned off */
        xc.row[i] = mn_find(win, "pod_row", i);
        xc.mark[i] = mn_find(win, "pod_mark", i);
        xc.dim[i] = mn_find(win, "pod_dim", i);
        if (!xc.row[i] || !xc.mark[i] || !xc.dim[i]) { /* not our asset: leave it as it is */
            memset(&xc, 0, sizeof xc);
            return;
        }
    }
    for (i = 0; i < POD_EXTRAS_GROUPS; i++) xc.hdr[i] = mn_find(win, "pod_hdr", i);
    xc.win = win;
    xc.sv = widget_lookup(win, "pod_scrollview", 1);
    if (!xc.sv) {
        memset(&xc, 0, sizeof xc);
        return;
    }
    mn_plain_paint(xc.sv);
    mn_load();
    xc_layout();
    for (i = 0; i < N; i++)
        if (xc.row[i]) widget_on(xc.row[i], EVT_CLICK, xc_on_row, (void *)(long)i);
    widget_on(win, EVT_DESTROY, xc_on_destroy, (void *)0);
    m1_bind(win, "btn_restore", xc_restore,
            (void *)0); /* the navbar's restore button (a missing one: nothing happens) */
}
