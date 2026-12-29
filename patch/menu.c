/* M1+ Music's customisable main menu: which items show, in which order, and which of the others the Extras page lists (docs/modules/menu.md).
 * LVGL draws Home and Extras (patch/lvhome.c, lvextras.c); patch/lvedit.c edits the file.
 *
 * MENU_FILE: the shown items in menu order, one character each ('0'..'8', then 'a'..'p' for the ids 9..24; ID_CHARS in tools/pod_pages.py), then
 * optionally '-' and the items turned off (Extras does not list them), then an optional newline. "12345\n" is the default. It is read strictly:
 * known characters only, no id twice (in either part or across them), '-' at most once, Settings never after it (it stays reachable), shorter than
 * POD_MENU_FILE_MAX; anything else, or no file, is the default list with nothing off (tools/pod_pages.py parse_menu_full is the model,
 * test/pod/menu.py fuzzes the two against each other).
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
