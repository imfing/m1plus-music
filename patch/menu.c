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
#include "lvhome.h"

#define N POD_MENU_ITEMS
#define CUSTOMIZE POD_SETTINGS_ID

static struct {
    unsigned char order[N]; /* the shown items, in menu order */
    unsigned n;
    unsigned off; /* bit id: the item is turned off (not listed on Extras); never a shown item or Settings */
} mn __attribute__((section(".scratch")));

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

static int mn_shown(unsigned id) {
    unsigned i;
    for (i = 0; i < mn.n; i++)
        if (mn.order[i] == id) return 1;
    return 0;
}

/* The Extras page lists an item the menu does not show and the list did not turn off; never Settings (its button is in the page's navbar). */
static int mn_listed(unsigned id) { return id != CUSTOMIZE && !mn_shown(id) && !(mn.off >> id & 1); }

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

/* Home drawn by LVGL (patch/lvhome.c): the rows and section order from the saved files. */
void menu_home(lve_model *m) {
    unsigned char ord[SC_N];
    unsigned i;
    mn_load();
    for (i = 0; i < mn.n; i++) m->row[i] = pod_menu_word(mn.order[i], &m->icon[i]);
    m->row[i] = pod_menu_word(N, &m->icon[i]);
    m->rows = (int)i + 1;
    mn_sections(ord);
    for (i = 0; i < SC_N; i++) m->sec_order[i] = ord[i];
    for (i = 0; ord[i] != SC_DAILY && ord[i] != SC_SHELF; i++) {
    }
    m->mix_first = ord[i] == SC_DAILY;
}

/* The Extras page drawn by LVGL (patch/lvextras.c): the items it lists, group by group. Returns how many. */
int menu_extras_items(unsigned char id[POD_MENU_ITEMS], unsigned start[POD_EXTRAS_GROUPS],
                      unsigned char group[POD_EXTRAS_GROUPS], int *groups) {
    unsigned g, i;
    int n = 0;
    mn_load();
    for (g = 0, *groups = 0; g < POD_EXTRAS_GROUPS; g++)
        for (i = 0; i < N; i++) {
            unsigned item = EX_ORDER[i];
            if (EX_GROUP[item] != g || !mn_listed(item)) continue;
            if (!*groups || group[*groups - 1] != g)
                start[*groups] = (unsigned)n, group[(*groups)++] = (unsigned char)g;
            id[n++] = (unsigned char)item;
        }
    return n;
}

void menu_home_tap(int row) {
    if (row >= 0 && row <= (int)mn.n) pod_menu_tap(row < (int)mn.n ? mn.order[row] : N);
}
