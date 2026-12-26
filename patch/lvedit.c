/* LVGL Edit / Reorder pages and Update Library Folder Picker (docs/modules/lvgl.md):
 *   - Main Menu (Settings > Home Screen > Main Menu): toggle show/hide, drag-to-reorder shown items, Restore Defaults,
 *     atomic write to MENU_FILE (exact patch/menu.c grammar).
 *   - Extras (Settings > Home Screen > Extras): grouped toggle show/hide of hidden items, Settings locked ON,
 *     Restore Defaults, atomic write to MENU_FILE.
 *   - Sections (Settings > Home Screen > Sections): Daily Mix, Recent Albums, Listening Stats — toggle + drag-to-reorder,
 *     Restore Defaults, writes SECTIONS_FILE + DAILY_SET_FILE / SHELF_FILE / LSHOME_FILE.
 *   - Control Center (Settings > Appearance > Control Center): 16 tiles (8 stock + 8 ours), max 8 shown with toast
 *     "Up to 8 controls", drag-to-reorder shown tiles, Restore Defaults, atomic write to PULLDOWN_FILE.
 *   - Choose Folders (Update Library > Choose Folders): reads /mnt/mmc directories matching patch/lupick.c, left circle
 *     toggles selection, tapping a folder with subfolders (chevron) enters it, Select All / Deselect All, Scan pill
 *     triggers stock's scanmusic_dialog.
 *
 * Copyright (c) 2026 Xin. MIT licence (see LICENSE). */
#include "offsets.inc"
#include "stock.h"
#include "i18n.h"
#include "home.h"
#include "common.h"
#include "entries.h"
#include "covercache.h"
#include "lift.h"
#include "lvlists.h"
#include "lvhome.h"
#include "lvedit.h"

#define LVE_ACT_RESTORE LVL_OWN
#define LVE_LP_BACK LVL_OWN
#define LVE_TEXT_X 58

static const lvu_nav lve_edit_nav[3] = {
    {7, 44, LVU_BACK, "ah_nav_back", "ah_nav_back_down"},
    {NAV_VIEW_X, NAV_VIEW_W, LVE_ACT_RESTORE, "pod_nav_restore", "pod_nav_restore_down"},
    {260, 60, LVL_PLAYER, "ah_nav_play", "ah_nav_play_down"},
};

/* ===========================================================================
 * Shared MENU_FILE parser / writer (matches patch/menu.c mn_load / mn_save)
 */
static const unsigned char lve_ex_order[POD_MENU_ITEMS] = POD_EXTRAS_ORDER;
static const unsigned char lve_ex_group[POD_MENU_ITEMS] = POD_EXTRAS_GROUP;

static unsigned lve_mn_id(unsigned c) {
    if (c - '0' < 9u) return c - '0';
    if (c - 'a' < 16u) return 9u + c - 'a';
    return 255u;
}

static char lve_mn_char(unsigned id) { return (char)(id < 9u ? '0' + id : 'a' + (id - 9u)); }

static void lve_mn_defaults(unsigned char *order, unsigned *n, unsigned *off) {
    static const unsigned char ids[POD_MENU_DEFAULT] = POD_MENU_DEFAULT_IDS;
    unsigned i;
    for (i = 0; i < POD_MENU_DEFAULT; ++i) order[i] = ids[i];
    *n = POD_MENU_DEFAULT;
    *off = 0;
}

static void lve_mn_load(unsigned char *order, unsigned *n, unsigned *off) {
    char buf[POD_MENU_FILE_MAX];
    unsigned char tmp[POD_MENU_ITEMS];
    int fd, r;
    unsigned i, len, part = 0, k = 0, seen = 0, offb = 0;
    lve_mn_defaults(order, n, off);
    fd = open(MENU_FILE, 0, 0);
    if (fd < 0) return;
    r = read(fd, buf, sizeof buf);
    close(fd);
    if (r <= 0 || r >= (int)sizeof buf) return;
    len = (unsigned)r - (buf[r - 1] == '\n');
    for (i = 0; i < len; ++i) {
        unsigned id;
        if (buf[i] == '-') {
            if (part) return;
            part = 1;
            continue;
        }
        id = lve_mn_id((unsigned char)buf[i]);
        if (id >= POD_MENU_ITEMS || (seen >> id & 1u)) return;
        seen |= 1u << id;
        if (!part)
            tmp[k++] = (unsigned char)id;
        else if (id == POD_SETTINGS_ID)
            return; /* Settings can never be turned off */
        else
            offb |= 1u << id;
    }
    for (i = 0; i < k; ++i) order[i] = tmp[i];
    *n = k;
    *off = offb;
}

static int lve_mn_save(const unsigned char *order, unsigned n, unsigned off) {
    char buf[POD_MENU_ITEMS + 4];
    unsigned i, k = n;
    for (i = 0; i < n; ++i) buf[i] = lve_mn_char(order[i]);
    if (off) {
        buf[k++] = '-';
        for (i = 0; i < POD_MENU_ITEMS; ++i)
            if (off >> lve_ex_order[i] & 1u) buf[k++] = lve_mn_char(lve_ex_order[i]);
    }
    buf[k++] = '\n';
    buf[k] = 0;
    return home_write_atomic(MENU_FILE, buf);
}

static int lve_has_id(const unsigned char *arr, unsigned n, unsigned id) {
    unsigned i;
    for (i = 0; i < n; ++i)
        if (arr[i] == id) return 1;
    return 0;
}

/* ===========================================================================
 * 1. Settings > Home Screen > Main Menu
 */
static struct {
    void *win;
    lvl_model m;
    unsigned char order[POD_MENU_ITEMS]; /* 0..n-1 shown in order, n..total-1 hidden in default order */
    unsigned start[2];
    unsigned char grp[2];
    unsigned n, off_bits;
    int off;
} lve_mm __attribute__((section(".scratch")));

static void lve_mm_heading(int s, char out[32]) {
    if (s >= 0 && s < lve_mm.m.nsec) snprintf(out, 32, "%s", TR(lve_mm.grp[s] ? "In Extras" : "On Home"));
}

static void lve_mm_sync_secs(void) {
    int nsec = 0;
    if (lve_mm.n > 0) lve_mm.start[nsec] = 0, lve_mm.grp[nsec++] = 0;
    if (lve_mm.n < POD_MENU_ITEMS) lve_mm.start[nsec] = lve_mm.n, lve_mm.grp[nsec++] = 1;
    lve_mm.m.nsec = nsec;
}

static void lve_mm_rebuild(void) {
    unsigned i, k = lve_mm.n;
    for (i = 0; i < POD_MENU_ITEMS; ++i)
        if (!lve_has_id(lve_mm.order, lve_mm.n, i)) lve_mm.order[k++] = (unsigned char)i;
    lve_mm_sync_secs();
}

static int lve_mm_mark(int item) { return item >= 0 && item < (int)lve_mm.n ? 1 : 0; }

static void lve_mm_item(int item, lvl_item *out) {
    unsigned id;
    if (item < 0 || item >= POD_MENU_ITEMS) return;
    id = lve_mm.order[item];
    out->title = pod_menu_word(id, &out->glyph);
    out->flags = LVL_ROW_NOHOLD | (item >= (int)lve_mm.n ? (LVL_ROW_DIM | LVL_ROW_NOHANDLE) : 0);
}

static int lve_mm_commit(const unsigned char *old, unsigned old_n, unsigned old_off) {
    unsigned i;
    if (lve_mn_save(lve_mm.order, lve_mm.n, lve_mm.off_bits) != 0) {
        for (i = 0; i < old_n; ++i) lve_mm.order[i] = old[i];
        lve_mm.n = old_n;
        lve_mm.off_bits = old_off;
        lve_mm_rebuild();
        return 0;
    }
    lve_mm_rebuild();
    lvhome_changed();
    return 1;
}

static void lve_mm_toggle(int item) {
    unsigned char old[POD_MENU_ITEMS];
    unsigned old_n = lve_mm.n, old_off = lve_mm.off_bits, i, k = 0, id;
    if (item < 0 || item >= POD_MENU_ITEMS) return;
    id = lve_mm.order[item];
    for (i = 0; i < lve_mm.n; ++i) old[i] = lve_mm.order[i];
    if (item < (int)lve_mm.n) {
        for (i = 0; i < old_n; ++i)
            if (old[i] != id) lve_mm.order[k++] = old[i];
        lve_mm.n = k;
    } else if (lve_mm.n < POD_MENU_ITEMS) {
        lve_mm.order[lve_mm.n++] = (unsigned char)id;
        lve_mm.off_bits &= ~(1u << id);
    }
    lve_mm_commit(old, old_n, old_off);
    lvl_changed(1);
}

static void lve_mm_drop(void) {
    int from, to, i;
    unsigned char old[POD_MENU_ITEMS];
    unsigned old_n = lve_mm.n, old_off = lve_mm.off_bits;
    lvl_drag(&from, &to);
    if (from < 0 || from >= (int)lve_mm.n || lve_mm.n <= 1u) {
        lvl_redraw();
        return;
    }
    if (to < 0) to = 0;
    if (to >= (int)lve_mm.n) to = (int)lve_mm.n - 1;
    if (to != from) {
        for (i = 0; i < (int)lve_mm.n; ++i) old[i] = lve_mm.order[i];
        for (i = 0; i < (int)old_n; ++i) lve_mm.order[m1_moved(i, from, to)] = old[i];
        lve_mm_commit(old, old_n, old_off);
    }
    lvl_redraw();
}

static void lve_mm_restore(void) {
    unsigned char old[POD_MENU_ITEMS];
    unsigned old_n = lve_mm.n, old_off = lve_mm.off_bits, i;
    if (!pod_confirm(TR("Restore the default Main Menu?"))) return;
    for (i = 0; i < lve_mm.n; ++i) old[i] = lve_mm.order[i];
    lve_mn_defaults(lve_mm.order, &lve_mm.n, &lve_mm.off_bits);
    lve_mm.off_bits = old_off;
    for (i = 0; i < lve_mm.n; ++i) lve_mm.off_bits &= ~(1u << lve_mm.order[i]);
    if (lve_mm_commit(old, old_n, old_off))
        lvl_changed(0);
    else
        lvl_redraw();
}

static void lve_mm_act(int what, int arg) {
    if (what == LVL_MARK)
        lve_mm_toggle(arg);
    else if (what == LVL_DROP)
        lve_mm_drop();
    else if (what == LVE_ACT_RESTORE)
        lve_mm_restore();
    else if (what == LVL_PLAYER)
        lvs_player(lve_mm.win, -1);
    else
        lvp_act(what, arg);
}

static int lve_mm_work(void) {
    int did;
    return lvs_layers(&did) ? did : 0;
}

static void lve_mm_front(void) { lvs_layers_front(); }

static int lve_mm_park(void) {
    lve_mm.off = lvl_off();
    return lvp_on() ? -1 : 1;
}

static void lve_mm_wake(void) { lvl_give(&lve_mm.m, lve_mm.off); }

static int lve_mm_log(char *line, unsigned size, int part) {
    return part ? lvu_gestures(line, size, part - 1) : lvp_log(line, size);
}

static void lve_mm_end(void) { memset(&lve_mm, 0, sizeof lve_mm); }

static int lve_mm_begin(void *win) {
    lve_mm_end();
    lve_mm.win = win;
    lve_mn_load(lve_mm.order, &lve_mm.n, &lve_mm.off_bits);
    lve_mm_rebuild();
    lve_mm.m.count = POD_MENU_ITEMS;
    lve_mm.m.shape = LVL_NAMES;
    lve_mm.m.head = LVL_COMPACT;
    lve_mm.m.text_x = LVE_TEXT_X;
    lve_mm.m.tail = LVL_BARE;
    lve_mm.m.hdr = 40;
    lve_mm.m.hdr_caption = 1;
    lve_mm.m.nopin = 1;
    lve_mm.m.start = lve_mm.start;
    lve_mm.m.heading = lve_mm_heading;
    lve_mm.m.select = 2;
    lve_mm.m.mark = lve_mm_mark;
    lve_mm.m.item = lve_mm_item;
    lve_mm.m.title = lve_mm.m.seltitle = TR("Main Menu");
    lve_mm.m.empty = lve_mm.m.foot = "";
    lve_mm.m.nav = lve_edit_nav;
    lve_mm.m.nnav = 3;
    lve_mm.m.title_end = NAV_VIEW_X;
    lvl_give(&lve_mm.m, 0);
    return 0;
}

int lvedit_mainmenu_open(void) {
    static const lvh_page page = {"LVGL Main Menu",
                                  &lvl_view,
                                  lve_mm_begin,
                                  lve_mm_act,
                                  lve_mm_work,
                                  lve_mm_front,
                                  lvs_leave,
                                  lve_mm_log,
                                  lve_mm_end,
                                  0,
                                  lvp_dark,
                                  lve_mm_park,
                                  lve_mm_wake,
                                  0,
                                  0,
                                  0,
                                  1};
    return lvh_open(&page);
}

/* ===========================================================================
 * 2. Settings > Home Screen > Extras
 */
static struct {
    void *win;
    lvl_model m;
    unsigned char shown[POD_MENU_ITEMS];
    unsigned nshown, off_bits;
    unsigned char id[POD_MENU_ITEMS], group[POD_EXTRAS_GROUPS];
    unsigned start[POD_EXTRAS_GROUPS];
    int off;
} lve_ex __attribute__((section(".scratch")));

static void lve_ex_heading(int s, char out[32]) {
    static const char *const title[POD_EXTRAS_GROUPS] = POD_EXTRAS_TITLES;
    if (s >= 0 && s < lve_ex.m.nsec) snprintf(out, 32, "%s", TR(title[lve_ex.group[s]]));
}

static void lve_ex_rebuild(void) {
    unsigned g, i;
    int n = 0, ng = 0;
    for (g = 0; g < POD_EXTRAS_GROUPS; ++g) {
        for (i = 0; i < POD_MENU_ITEMS; ++i) {
            unsigned item = lve_ex_order[i];
            if (item == POD_SETTINGS_ID || lve_ex_group[item] != g || lve_has_id(lve_ex.shown, lve_ex.nshown, item))
                continue;
            if (!ng || lve_ex.group[ng - 1] != g) lve_ex.start[ng] = (unsigned)n, lve_ex.group[ng++] = (unsigned char)g;
            lve_ex.id[n++] = (unsigned char)item;
        }
        /* Settings is locked ON and stays reachable in Tools when not shown on Home. */
        if (g == POD_EXTRAS_GROUPS - 1 && !lve_has_id(lve_ex.shown, lve_ex.nshown, POD_SETTINGS_ID)) {
            if (!ng || lve_ex.group[ng - 1] != g) lve_ex.start[ng] = (unsigned)n, lve_ex.group[ng++] = (unsigned char)g;
            lve_ex.id[n++] = POD_SETTINGS_ID;
        }
    }
    lve_ex.m.count = n;
    lve_ex.m.nsec = ng;
}

static int lve_ex_mark(int item) {
    unsigned id;
    if (item < 0 || item >= lve_ex.m.count) return 0;
    id = lve_ex.id[item];
    if (id == POD_SETTINGS_ID) return 1;
    return (lve_ex.off_bits >> id & 1u) ? 0 : 1;
}

static void lve_ex_item(int item, lvl_item *out) {
    unsigned id;
    int locked, is_off;
    if (item < 0 || item >= lve_ex.m.count) return;
    id = lve_ex.id[item];
    locked = id == POD_SETTINGS_ID;
    is_off = !locked && (lve_ex.off_bits >> id & 1u);
    out->title = pod_menu_word(id, &out->glyph);
    out->flags = LVL_ROW_NOHOLD | LVL_ROW_CHECK | ((locked || is_off) ? LVL_ROW_DIM : 0);
}

static void lve_ex_toggle(int item) {
    unsigned id, old_off = lve_ex.off_bits;
    if (item < 0 || item >= lve_ex.m.count) return;
    id = lve_ex.id[item];
    if (id == POD_SETTINGS_ID) return; /* Settings is locked ON */
    lve_ex.off_bits ^= 1u << id;
    if (lve_mn_save(lve_ex.shown, lve_ex.nshown, lve_ex.off_bits) != 0)
        lve_ex.off_bits = old_off;
    else
        lvhome_changed();
    lvl_redraw();
}

static void lve_ex_restore(void) {
    unsigned old_off = lve_ex.off_bits;
    if (!pod_confirm(TR("Show all items in Extras?"))) return;
    lve_ex.off_bits = 0;
    if (lve_mn_save(lve_ex.shown, lve_ex.nshown, lve_ex.off_bits) != 0)
        lve_ex.off_bits = old_off;
    else
        lvhome_changed();
    lvl_changed(0);
}

static void lve_ex_act(int what, int arg) {
    if (what == LVL_OPEN)
        lve_ex_toggle(arg);
    else if (what == LVE_ACT_RESTORE)
        lve_ex_restore();
    else if (what == LVL_PLAYER)
        lvs_player(lve_ex.win, -1);
    else
        lvp_act(what, arg);
}

static int lve_ex_work(void) {
    int did;
    return lvs_layers(&did) ? did : 0;
}

static void lve_ex_front(void) { lvs_layers_front(); }

static int lve_ex_park(void) {
    lve_ex.off = lvl_off();
    return lvp_on() ? -1 : 1;
}

static void lve_ex_wake(void) { lvl_give(&lve_ex.m, lve_ex.off); }

static int lve_ex_log(char *line, unsigned size, int part) {
    return part ? lvu_gestures(line, size, part - 1) : lvp_log(line, size);
}

static void lve_ex_end(void) { memset(&lve_ex, 0, sizeof lve_ex); }

static int lve_ex_begin(void *win) {
    lve_ex_end();
    lve_ex.win = win;
    lve_mn_load(lve_ex.shown, &lve_ex.nshown, &lve_ex.off_bits);
    lve_ex.m.shape = LVL_NAMES;
    lve_ex.m.head = LVL_COMPACT;
    lve_ex.m.text_x = LVE_TEXT_X;
    lve_ex.m.tail = LVL_BARE;
    lve_ex.m.hdr = 40;
    lve_ex.m.hdr_caption = 1;
    lve_ex.m.nopin = 1;
    lve_ex.m.start = lve_ex.start;
    lve_ex.m.heading = lve_ex_heading;
    lve_ex.m.mark = lve_ex_mark;
    lve_ex.m.item = lve_ex_item;
    lve_ex.m.title = TR("Extras");
    lve_ex.m.empty = lve_ex.m.foot = "";
    lve_ex.m.nav = lve_edit_nav;
    lve_ex.m.nnav = 3;
    lve_ex.m.title_end = NAV_VIEW_X;
    lve_ex_rebuild();
    lvl_give(&lve_ex.m, 0);
    return 0;
}

int lvedit_extras_open(void) {
    static const lvh_page page = {"LVGL Extras Config",
                                  &lvl_view,
                                  lve_ex_begin,
                                  lve_ex_act,
                                  lve_ex_work,
                                  lve_ex_front,
                                  lvs_leave,
                                  lve_ex_log,
                                  lve_ex_end,
                                  0,
                                  lvp_dark,
                                  lve_ex_park,
                                  lve_ex_wake,
                                  0,
                                  0,
                                  0,
                                  1};
    return lvh_open(&page);
}

/* ===========================================================================
 * 3. Settings > Home Screen > Sections
 */
#define LVE_SC_DAILY 0
#define LVE_SC_SHELF 1
#define LVE_SC_WEEK 2
#define LVE_SC_N 3

static const char lve_sc_chars[LVE_SC_N] = {'d', 'r', 'l'};

static struct {
    void *win;
    lvl_model m;
    unsigned char order[LVE_SC_N];
    unsigned start[1];
    int off;
} lve_sc __attribute__((section(".scratch")));

static void lve_sc_heading(int s, char out[32]) {
    if (!s) snprintf(out, 32, "%s", TR("Below the Menu"));
}

static void lve_sc_load(unsigned char order[LVE_SC_N]) {
    char buf[LVE_SC_N + 2];
    unsigned seen = 0, k = 0, i, id;
    int fd = open(SECTIONS_FILE, 0, 0), n = 0;
    if (fd >= 0) {
        n = read(fd, buf, sizeof buf);
        close(fd);
    }
    for (i = 0; n > 0 && i < (unsigned)n; ++i)
        for (id = 0; id < LVE_SC_N; ++id)
            if (buf[i] == lve_sc_chars[id] && !(seen >> id & 1u)) {
                seen |= 1u << id;
                order[k++] = (unsigned char)id;
            }
    for (id = 0; id < LVE_SC_N; ++id)
        if (!(seen >> id & 1u)) order[k++] = (unsigned char)id;
}

static int lve_sc_save(const unsigned char order[LVE_SC_N]) {
    char buf[LVE_SC_N + 2];
    unsigned i;
    for (i = 0; i < LVE_SC_N; ++i) buf[i] = lve_sc_chars[order[i]];
    buf[LVE_SC_N] = '\n';
    buf[LVE_SC_N + 1] = 0;
    return home_write_atomic(SECTIONS_FILE, buf);
}

static int lve_sc_get(unsigned id) {
    return id == LVE_SC_DAILY ? dailymix_setting() : id == LVE_SC_SHELF ? recent_setting() : lshome_setting();
}

static int lve_sc_flip(unsigned id) {
    return id == LVE_SC_DAILY ? dailymix_toggle() : id == LVE_SC_SHELF ? recent_toggle() : lshome_toggle();
}

static int lve_sc_mark(int item) {
    if (item < 0 || item >= LVE_SC_N) return 0;
    return lve_sc_get(lve_sc.order[item]) ? 1 : 0;
}

static void lve_sc_item(int item, lvl_item *out) {
    static const char *const names[LVE_SC_N] = {"Daily Mix", "Recent Albums", "Listening Stats"};
    static const char *const icons[LVE_SC_N] = {"pod_ic_shuffle", "pod_ic_recent", "pod_ic_lsstats"};
    unsigned id;
    if (item < 0 || item >= LVE_SC_N) return;
    id = lve_sc.order[item];
    out->title = TR(names[id]);
    out->glyph = icons[id];
    out->flags = LVL_ROW_NOHOLD | (!lve_sc_get(id) ? LVL_ROW_DIM : 0);
}

static void lve_sc_toggle(int item) {
    if (item < 0 || item >= LVE_SC_N) return;
    if (lve_sc_flip(lve_sc.order[item]) >= 0) lvhome_changed();
    lvl_redraw();
}

static void lve_sc_drop(void) {
    int from, to, i;
    unsigned char now[LVE_SC_N];
    lvl_drag(&from, &to);
    if (from >= 0 && from < LVE_SC_N && to >= 0 && to < LVE_SC_N && from != to) {
        for (i = 0; i < LVE_SC_N; ++i) now[m1_moved(i, from, to)] = lve_sc.order[i];
        if (lve_sc_save(now) == 0) {
            for (i = 0; i < LVE_SC_N; ++i) lve_sc.order[i] = now[i];
            lvhome_changed();
        }
    }
    lvl_redraw();
}

static void lve_sc_restore(void) {
    static const unsigned char def[LVE_SC_N] = {LVE_SC_DAILY, LVE_SC_SHELF, LVE_SC_WEEK};
    unsigned id;
    if (!pod_confirm(TR("Restore the default sections?"))) return;
    for (id = 0; id < LVE_SC_N; ++id)
        if (!lve_sc_get(id)) lve_sc_flip(id);
    if (lve_sc_save(def) == 0) {
        for (id = 0; id < LVE_SC_N; ++id) lve_sc.order[id] = def[id];
    }
    lvhome_changed();
    lvl_changed(0);
}

static void lve_sc_act(int what, int arg) {
    if (what == LVL_MARK)
        lve_sc_toggle(arg);
    else if (what == LVL_DROP)
        lve_sc_drop();
    else if (what == LVE_ACT_RESTORE)
        lve_sc_restore();
    else if (what == LVL_PLAYER)
        lvs_player(lve_sc.win, -1);
    else
        lvp_act(what, arg);
}

static int lve_sc_work(void) {
    int did;
    return lvs_layers(&did) ? did : 0;
}

static void lve_sc_front(void) { lvs_layers_front(); }

static int lve_sc_park(void) {
    lve_sc.off = lvl_off();
    return lvp_on() ? -1 : 1;
}

static void lve_sc_wake(void) { lvl_give(&lve_sc.m, lve_sc.off); }

static int lve_sc_log(char *line, unsigned size, int part) {
    return part ? lvu_gestures(line, size, part - 1) : lvp_log(line, size);
}

static void lve_sc_end(void) { memset(&lve_sc, 0, sizeof lve_sc); }

static int lve_sc_begin(void *win) {
    lve_sc_end();
    lve_sc.win = win;
    lve_sc_load(lve_sc.order);
    lve_sc.m.count = LVE_SC_N;
    lve_sc.m.shape = LVL_NAMES;
    lve_sc.m.head = LVL_COMPACT;
    lve_sc.m.text_x = LVE_TEXT_X;
    lve_sc.m.tail = LVL_BARE;
    lve_sc.m.hdr = 40;
    lve_sc.m.hdr_caption = 1;
    lve_sc.m.nopin = 1;
    lve_sc.start[0] = 0;
    lve_sc.m.nsec = 1;
    lve_sc.m.start = lve_sc.start;
    lve_sc.m.heading = lve_sc_heading;
    lve_sc.m.select = 2;
    lve_sc.m.mark = lve_sc_mark;
    lve_sc.m.item = lve_sc_item;
    lve_sc.m.title = lve_sc.m.seltitle = TR("Sections");
    lve_sc.m.empty = lve_sc.m.foot = "";
    lve_sc.m.nav = lve_edit_nav;
    lve_sc.m.nnav = 3;
    lve_sc.m.title_end = NAV_VIEW_X;
    lvl_give(&lve_sc.m, 0);
    return 0;
}

int lvedit_sections_open(void) {
    static const lvh_page page = {"LVGL Sections",
                                  &lvl_view,
                                  lve_sc_begin,
                                  lve_sc_act,
                                  lve_sc_work,
                                  lve_sc_front,
                                  lvs_leave,
                                  lve_sc_log,
                                  lve_sc_end,
                                  0,
                                  lvp_dark,
                                  lve_sc_park,
                                  lve_sc_wake,
                                  0,
                                  0,
                                  0,
                                  1};
    return lvh_open(&page);
}

/* ===========================================================================
 * 4. Settings > Appearance > Control Center (matches patch/pulldown.c)
 */
#define LVE_PD_N 16
#define LVE_PD_STOCK 8
#define LVE_PD_SLOTS 8
#define LVE_PD_FILE_MAX 20

static const char *const lve_pd_names[LVE_PD_N] = {
    "Wi-Fi",       "Bluetooth", "Button Lock", "Gain",      "USB Mode", "Output", "Playback", "System",
    "Sleep Timer", "Settings",  "Equalizer",   "Power Off", "AirPlay",  "DLNA",   "Transfer", "Screenshot",
};

static const char *const lve_pd_icons[LVE_PD_N] = {
    "pod_ic_wifi",    "pod_ic_bt",     "pod_ic_lock",     "pod_ic_gain",       "pod_ic_usbmode", "pod_ic_output",
    "pod_ic_prefs",   "pod_ic_sysset", "pod_ic_sleep",    "pod_ic_ccsettings", "pod_ic_eq",      "pod_ic_poweroff",
    "pod_ic_airplay", "pod_ic_dlna",   "pod_ic_transfer", "pod_ic_shot",
};

static struct {
    void *win;
    lvl_model m;
    unsigned char order[LVE_PD_N]; /* 0..n-1 shown in order, n..15 hidden in stock order */
    unsigned start[2];
    unsigned char grp[2];
    unsigned n;
    int off;
} lve_pd __attribute__((section(".scratch")));

static void lve_pd_heading(int s, char out[32]) {
    if (s >= 0 && s < lve_pd.m.nsec) snprintf(out, 32, "%s", TR(lve_pd.grp[s] ? "More Controls" : "Included Controls"));
}

static void lve_pd_sync_secs(void) {
    int nsec = 0;
    if (lve_pd.n > 0) lve_pd.start[nsec] = 0, lve_pd.grp[nsec++] = 0;
    if (lve_pd.n < LVE_PD_N) lve_pd.start[nsec] = lve_pd.n, lve_pd.grp[nsec++] = 1;
    lve_pd.m.nsec = nsec;
}

static unsigned lve_pd_id(char c) {
    return c >= '0' && c <= '9' ? (unsigned)(c - '0') : c >= 'a' && c <= 'f' ? (unsigned)(c - 'a') + 10u : LVE_PD_N;
}

static char lve_pd_char(unsigned id) { return (char)(id < 10u ? '0' + id : 'a' + id - 10u); }

static unsigned lve_pd_load(unsigned char *ord) {
    char buf[LVE_PD_FILE_MAX];
    unsigned char tmp[LVE_PD_N];
    int fd, n;
    unsigned i, len, part = 0, k = 0, seen = 0;
    for (i = 0; i < LVE_PD_N; ++i) ord[i] = (unsigned char)i;
    fd = open(PULLDOWN_FILE, 0, 0);
    if (fd < 0) return LVE_PD_STOCK;
    n = read(fd, buf, sizeof buf);
    close(fd);
    if (n <= 0 || n >= (int)sizeof buf) return LVE_PD_STOCK;
    len = (unsigned)n - (buf[n - 1] == '\n');
    for (i = 0; i < len; ++i) {
        unsigned id;
        if (buf[i] == '-') {
            if (part) return LVE_PD_STOCK;
            part = 1;
            continue;
        }
        id = lve_pd_id(buf[i]);
        if (id >= LVE_PD_N || (seen >> id & 1u)) return LVE_PD_STOCK;
        seen |= 1u << id;
        if (!part) {
            if (k >= LVE_PD_SLOTS) return LVE_PD_STOCK;
            tmp[k++] = (unsigned char)id;
        }
    }
    for (i = 0; i < k; ++i) ord[i] = tmp[i];
    return k;
}

static void lve_pd_rebuild(void) {
    unsigned i, k = lve_pd.n;
    for (i = 0; i < LVE_PD_N; ++i)
        if (!lve_has_id(lve_pd.order, lve_pd.n, i)) lve_pd.order[k++] = (unsigned char)i;
    lve_pd_sync_secs();
}

static int lve_pd_save(void) {
    char buf[LVE_PD_N + 4];
    unsigned i, k = 0;
    for (i = 0; i < lve_pd.n; ++i) buf[k++] = lve_pd_char(lve_pd.order[i]);
    if (lve_pd.n < LVE_PD_N) {
        buf[k++] = '-';
        for (i = lve_pd.n; i < LVE_PD_N; ++i) buf[k++] = lve_pd_char(lve_pd.order[i]);
    }
    buf[k++] = '\n';
    buf[k] = 0;
    return home_write_atomic(PULLDOWN_FILE, buf);
}

static int lve_pd_commit(const unsigned char *old, unsigned old_n) {
    unsigned i;
    if (lve_pd_save() != 0) {
        for (i = 0; i < old_n; ++i) lve_pd.order[i] = old[i];
        lve_pd.n = old_n;
        lve_pd_rebuild();
        return 0;
    }
    return 1;
}

static int lve_pd_mark(int item) { return item >= 0 && item < (int)lve_pd.n ? 1 : 0; }

static void lve_pd_item(int item, lvl_item *out) {
    unsigned id;
    if (item < 0 || item >= LVE_PD_N) return;
    id = lve_pd.order[item];
    out->title = TR(lve_pd_names[id]);
    out->glyph = lve_pd_icons[id];
    out->flags = LVL_ROW_NOHOLD | (item >= (int)lve_pd.n ? (LVL_ROW_DIM | LVL_ROW_NOHANDLE) : 0);
}

static void lve_pd_toggle(int item) {
    unsigned char old[LVE_PD_N];
    unsigned old_n = lve_pd.n, i, k = 0, id;
    if (item < 0 || item >= LVE_PD_N) return;
    id = lve_pd.order[item];
    for (i = 0; i < lve_pd.n; ++i) old[i] = lve_pd.order[i];
    if (item < (int)lve_pd.n) {
        for (i = 0; i < old_n; ++i)
            if (old[i] != id) lve_pd.order[k++] = old[i];
        lve_pd.n = k;
    } else if (lve_pd.n < LVE_PD_SLOTS) {
        lve_pd.order[lve_pd.n++] = (unsigned char)id;
    } else {
        pod_toast(TR("Up to 8 controls"));
        return;
    }
    lve_pd_rebuild();
    lve_pd_commit(old, old_n);
    lvl_changed(1);
}

static void lve_pd_drop(void) {
    int from, to, i;
    unsigned char old[LVE_PD_N];
    unsigned old_n = lve_pd.n;
    lvl_drag(&from, &to);
    if (from < 0 || from >= (int)lve_pd.n || lve_pd.n <= 1u) {
        lvl_redraw();
        return;
    }
    if (to < 0) to = 0;
    if (to >= (int)lve_pd.n) to = (int)lve_pd.n - 1;
    if (to != from) {
        for (i = 0; i < (int)lve_pd.n; ++i) old[i] = lve_pd.order[i];
        for (i = 0; i < (int)old_n; ++i) lve_pd.order[m1_moved(i, from, to)] = old[i];
        lve_pd_commit(old, old_n);
    }
    lvl_redraw();
}

static void lve_pd_restore(void) {
    unsigned char old[LVE_PD_N];
    unsigned old_n = lve_pd.n, i;
    if (!pod_confirm(TR("Restore the default controls?"))) return;
    for (i = 0; i < LVE_PD_N; ++i) old[i] = lve_pd.order[i];
    for (i = 0; i < LVE_PD_N; ++i) lve_pd.order[i] = (unsigned char)i;
    lve_pd.n = LVE_PD_STOCK;
    lve_pd_sync_secs();
    if (lve_pd_commit(old, old_n))
        lvl_changed(0);
    else
        lvl_redraw();
}

static void lve_pd_act(int what, int arg) {
    if (what == LVL_MARK)
        lve_pd_toggle(arg);
    else if (what == LVL_DROP)
        lve_pd_drop();
    else if (what == LVE_ACT_RESTORE)
        lve_pd_restore();
    else if (what == LVL_PLAYER)
        lvs_player(lve_pd.win, -1);
    else
        lvp_act(what, arg);
}

static int lve_pd_work(void) {
    int did;
    return lvs_layers(&did) ? did : 0;
}

static void lve_pd_front(void) { lvs_layers_front(); }

static int lve_pd_park(void) {
    lve_pd.off = lvl_off();
    return lvp_on() ? -1 : 1;
}

static void lve_pd_wake(void) { lvl_give(&lve_pd.m, lve_pd.off); }

static int lve_pd_log(char *line, unsigned size, int part) {
    return part ? lvu_gestures(line, size, part - 1) : lvp_log(line, size);
}

static void lve_pd_end(void) { memset(&lve_pd, 0, sizeof lve_pd); }

static int lve_pd_begin(void *win) {
    lve_pd_end();
    lve_pd.win = win;
    lve_pd.n = lve_pd_load(lve_pd.order);
    lve_pd_rebuild();
    lve_pd.m.count = LVE_PD_N;
    lve_pd.m.shape = LVL_NAMES;
    lve_pd.m.head = LVL_COMPACT;
    lve_pd.m.text_x = LVE_TEXT_X;
    lve_pd.m.tail = LVL_BARE;
    lve_pd.m.hdr = 40;
    lve_pd.m.hdr_caption = 1;
    lve_pd.m.nopin = 1;
    lve_pd.m.start = lve_pd.start;
    lve_pd.m.heading = lve_pd_heading;
    lve_pd.m.select = 2;
    lve_pd.m.mark = lve_pd_mark;
    lve_pd.m.item = lve_pd_item;
    lve_pd.m.title = lve_pd.m.seltitle = TR("Control Center");
    lve_pd.m.empty = lve_pd.m.foot = "";
    lve_pd.m.nav = lve_edit_nav;
    lve_pd.m.nnav = 3;
    lve_pd.m.title_end = NAV_VIEW_X;
    lvl_give(&lve_pd.m, 0);
    return 0;
}

int lvedit_pulldown_open(void) {
    static const lvh_page page = {"LVGL Control Center",
                                  &lvl_view,
                                  lve_pd_begin,
                                  lve_pd_act,
                                  lve_pd_work,
                                  lve_pd_front,
                                  lvs_leave,
                                  lve_pd_log,
                                  lve_pd_end,
                                  0,
                                  lvp_dark,
                                  lve_pd_park,
                                  lve_pd_wake,
                                  0,
                                  0,
                                  0,
                                  1};
    return lvh_open(&page);
}

/* ===========================================================================
 * 5. Update Library > Choose Folders (matches patch/lupick.c)
 */
#define LVE_LP_ROOT "/mnt/mmc"
#define LVE_LP_MAX 1500
#define LVE_LP_SELMAX 256
#define LVE_LP_PATH 512
#define LVE_LP_NAME 256
#define LVE_LP_DEPTH 24
#define LVE_LP_PROBE_MAX 4000
#define LVE_LP_NAMES_MAX (256 * 1024)

enum { LVE_SA_NONE, LVE_SA_ADD, LVE_SA_CLEAR };

static const char *const lve_lp_junk[] = {
    "lost+found", "System Volume Information", "RECYCLER", "$RECYCLE.BIN",    ".LOST.DIR",
    ".fseventsd", ".Spotlight-V100",           ".Trashes", "lockscreenimage",
};

static struct {
    void *win;
    lvl_model m;
    char path[LVE_LP_PATH];
    int depth;
    int offs[LVE_LP_DEPTH];
    char *names;
    unsigned names_n, names_cap;
    unsigned *off_tbl;
    unsigned n;
    unsigned char *sub;
    char *selp[LVE_LP_SELMAX];
    int nsel;
    char pill_buf[96];
    int park_off;
    void *pending; /* scan deque kept alive until scanSpecFolder returns (lvlupick_scan_done) */
} lve_lp __attribute__((section(".scratch")));

static const char *lve_lp_dir_name(const char *parent, char *ent) {
    const char *name = ent + 11; /* struct dirent: d_type at 10, d_name at 11 */
    unsigned i;
    char full[LVE_LP_PATH];
    if (name[0] == '.' || name[0] == 0 || strlen(name) >= LVE_LP_NAME) return (const char *)0;
    if (ent[10] != 4) {
        void *d;
        if (ent[10] != 0 && ent[10] != 10) return (const char *)0;
        if (strlen(parent) + 1 + strlen(name) >= sizeof full) return (const char *)0;
        snprintf(full, sizeof full, "%s/%s", parent, name);
        d = opendir(full);
        if (!d) return (const char *)0;
        closedir(d);
    }
    for (i = 0; i < sizeof lve_lp_junk / sizeof lve_lp_junk[0]; ++i)
        if (strcmp(name, lve_lp_junk[i]) == 0) return (const char *)0;
    return name;
}

static int lve_lp_blocked(const char *path) { return strcmp(path, "/mnt/mmc/Android/data") == 0; }

static int lve_lp_holds(const char *path) {
    void *d;
    char *ent;
    int cnt = 0, found = 0;
    if (lve_lp_blocked(path) || !(d = opendir(path))) return 0;
    while (!found && (ent = readdir(d)) != (char *)0)
        if (cnt++ >= LVE_LP_PROBE_MAX || lve_lp_dir_name(path, ent)) found = 1;
    closedir(d);
    return found;
}

static const char *lve_lp_name(unsigned i) { return lve_lp.names + lve_lp.off_tbl[i]; }

static int lve_lp_cmp(unsigned a, unsigned b) {
    int c = cc_key_cmp(lve_lp_name(a), lve_lp_name(b));
    return c ? c : a < b ? -1 : a > b;
}

static void lve_lp_free_level(void) {
    free(lve_lp.names);
    free(lve_lp.off_tbl);
    free(lve_lp.sub);
    lve_lp.names = (char *)0;
    lve_lp.off_tbl = (unsigned *)0;
    lve_lp.sub = (unsigned char *)0;
    lve_lp.names_n = lve_lp.names_cap = lve_lp.n = 0;
}

static void lve_lp_read(void) {
    void *d;
    char *ent;
    unsigned *ord, i, sn = 0;
    char *sorted;
    lve_lp_free_level();
    if (lve_lp_blocked(lve_lp.path) || !(d = opendir(lve_lp.path))) return;
    lve_lp.off_tbl = calloc(LVE_LP_MAX, sizeof(unsigned));
    if (!lve_lp.off_tbl) {
        closedir(d);
        return;
    }
    while (lve_lp.n < LVE_LP_MAX && (ent = readdir(d)) != (char *)0) {
        const char *name = lve_lp_dir_name(lve_lp.path, ent);
        unsigned len;
        if (!name) continue;
        len = (unsigned)strlen(name) + 1;
        if (strlen(lve_lp.path) + 1 + len > LVE_LP_PATH) continue;
        if (lve_lp.names_n + len > lve_lp.names_cap) {
            unsigned cap = lve_lp.names_cap ? lve_lp.names_cap * 2 : 4096;
            char *p;
            if (cap > LVE_LP_NAMES_MAX || lve_lp.names_n + len > cap) break;
            p = calloc(cap, 1);
            if (!p) break;
            if (lve_lp.names) memcpy(p, lve_lp.names, lve_lp.names_n);
            free(lve_lp.names);
            lve_lp.names = p;
            lve_lp.names_cap = cap;
        }
        memcpy(lve_lp.names + lve_lp.names_n, name, len);
        lve_lp.off_tbl[lve_lp.n++] = lve_lp.names_n;
        lve_lp.names_n += len;
    }
    closedir(d);
    if (!lve_lp.n) return;
    ord = calloc(lve_lp.n, sizeof(unsigned));
    sorted = calloc(lve_lp.names_n, 1);
    if (ord && sorted) {
        for (i = 0; i < lve_lp.n; ++i) ord[i] = i;
        cc_heapsort(ord, lve_lp.n, lve_lp_cmp);
        for (i = 0; i < lve_lp.n; ++i) {
            const char *nm = lve_lp_name(ord[i]);
            unsigned len = (unsigned)strlen(nm) + 1;
            memcpy(sorted + sn, nm, len);
            ord[i] = sn;
            sn += len;
        }
        memcpy(lve_lp.names, sorted, sn);
        memcpy(lve_lp.off_tbl, ord, lve_lp.n * sizeof(unsigned));
    }
    free(ord);
    free(sorted);
    lve_lp.sub = calloc(lve_lp.n, 1);
}

static int lve_lp_root(void) { return strcmp(lve_lp.path, LVE_LP_ROOT) == 0; }

static int lve_lp_child(unsigned r, char *out, unsigned n) {
    if (strlen(lve_lp.path) + 1 + strlen(lve_lp_name(r)) >= n) return 0;
    snprintf(out, n, "%s/%s", lve_lp.path, lve_lp_name(r));
    return 1;
}

static int lve_lp_under(const char *path, const char *dir) {
    unsigned n = (unsigned)strlen(dir), i;
    for (i = 0; i < n; ++i)
        if (path[i] != dir[i]) return 0;
    return path[n] == '/';
}

static int lve_lp_find(const char *path) {
    int i;
    for (i = 0; i < lve_lp.nsel; ++i)
        if (strcmp(lve_lp.selp[i], path) == 0) return i;
    return -1;
}

static int lve_lp_covered(const char *path) {
    int i;
    for (i = 0; i < lve_lp.nsel; ++i)
        if (lve_lp_under(path, lve_lp.selp[i])) return 1;
    return 0;
}

static void lve_lp_drop(int i) {
    free(lve_lp.selp[i]);
    lve_lp.selp[i] = lve_lp.selp[--lve_lp.nsel];
}

static int lve_lp_select(const char *path) {
    int i, dropped = 0;
    char *c;
    for (i = 0; i < lve_lp.nsel; ++i)
        if (lve_lp_under(lve_lp.selp[i], path)) ++dropped;
    if (lve_lp.nsel - dropped >= LVE_LP_SELMAX) return 0;
    c = calloc(strlen(path) + 1, 1);
    if (!c) return -1;
    for (i = lve_lp.nsel - 1; i >= 0; --i)
        if (lve_lp_under(lve_lp.selp[i], path)) lve_lp_drop(i);
    memcpy(c, path, strlen(path) + 1);
    lve_lp.selp[lve_lp.nsel++] = c;
    return 1;
}

static int lve_lp_state(unsigned r) {
    char full[LVE_LP_PATH];
    if (!lve_lp_child(r, full, sizeof full)) return 2;
    if (lve_lp_covered(full)) return 2;
    return lve_lp_find(full) >= 0;
}

static int lve_lp_below(unsigned r) {
    char full[LVE_LP_PATH];
    int i, n = 0;
    if (!lve_lp_child(r, full, sizeof full)) return 0;
    for (i = 0; i < lve_lp.nsel; ++i)
        if (lve_lp_under(lve_lp.selp[i], full)) ++n;
    return n;
}

static int lve_lp_selall_action(void) {
    unsigned r;
    int plain = 0, held = 0, fits = 0;
    for (r = 0; r < lve_lp.n; ++r) {
        int st = lve_lp_state(r);
        if (st == 1) held = 1;
        if (st != 0) continue;
        plain = 1;
        if (!fits && lve_lp.nsel - lve_lp_below(r) < LVE_LP_SELMAX) fits = 1;
    }
    if (plain && (fits || !held)) return LVE_SA_ADD;
    return held ? LVE_SA_CLEAR : LVE_SA_NONE;
}

static void lve_lp_sync_model(void) {
    const char *s = strrchr(lve_lp.path, '/');
    int act = lve_lp_selall_action();
    if (lve_lp.nsel == 0)
        snprintf(lve_lp.pill_buf, sizeof lve_lp.pill_buf, "%s", TR("Scan Folders"));
    else if (lve_lp.nsel == 1)
        snprintf(lve_lp.pill_buf, sizeof lve_lp.pill_buf, "%s", TR("Scan 1 Folder"));
    else
        m1_fmt(lve_lp.pill_buf, sizeof lve_lp.pill_buf, TR("Scan %d Folders"), lve_lp.nsel);
    lve_lp.m.count = (int)lve_lp.n;
    lve_lp.m.title = lve_lp_root() ? TR("Choose Folders") : s ? s + 1 : lve_lp.path;
    lve_lp.m.pill[0] = lve_lp.n || lve_lp.nsel ? lve_lp.pill_buf : (const char *)0;
    lve_lp.m.pill_icon = "";
    lve_lp.m.pill_light = lve_lp.nsel != 0;
    lve_lp.m.selall = act == LVE_SA_NONE ? (const char *)0 : TR(act == LVE_SA_ADD ? "Select All" : "Deselect All");
    lve_lp.m.title_end = lve_lp.m.selall ? SG_SELALL_X : LVU_W - 16;
    lve_lp.m.empty = TR("No folders");
    lve_lp.m.notes = lve_lp.n ? TR("Choose Folders only adds new music. To remove deleted songs, use Update Now.") : "";
}

static int lve_lp_mark(int item) {
    if (item < 0 || (unsigned)item >= lve_lp.n) return 0;
    return lve_lp_state((unsigned)item) != 0;
}

static void lve_lp_item(int item, lvl_item *out) {
    int st;
    if (item < 0 || (unsigned)item >= lve_lp.n) return;
    st = lve_lp_state((unsigned)item);
    out->title = lve_lp_name((unsigned)item);
    out->flags = LVL_ROW_CHECK | LVL_ROW_NOHOLD | (st == 2 ? LVL_ROW_DIM : 0) |
                 (lve_lp.sub && lve_lp.sub[item] == 1 ? LVL_ROW_CHEVRON : 0);
}

static int lve_lp_probe(unsigned r) {
    char full[LVE_LP_PATH];
    if (r >= lve_lp.n || !lve_lp.sub) return 2;
    if (!lve_lp.sub[r]) lve_lp.sub[r] = lve_lp_child(r, full, sizeof full) && lve_lp_holds(full) ? 1 : 2;
    return lve_lp.sub[r];
}

static void lve_lp_toggle(unsigned r) {
    char full[LVE_LP_PATH];
    int i;
    if (r >= lve_lp.n || !lve_lp_child(r, full, sizeof full) || lve_lp_covered(full)) return;
    i = lve_lp_find(full);
    if (i >= 0)
        lve_lp_drop(i);
    else if (lve_lp_select(full) == 0)
        pod_toast(TR("You can choose up to 256 folders."));
}

static void lve_lp_enter(unsigned r) {
    char full[LVE_LP_PATH];
    if (r >= lve_lp.n || !lve_lp.sub || !lve_lp_child(r, full, sizeof full)) return;
    if (lve_lp_probe(r) != 1) return;
    if (lve_lp.depth < LVE_LP_DEPTH) lve_lp.offs[lve_lp.depth] = lvl_off();
    ++lve_lp.depth;
    memcpy(lve_lp.path, full, strlen(full) + 1);
    lve_lp_read();
    lve_lp_sync_model();
    lvl_again(&lve_lp.m, 0);
}

static void lve_lp_selall(void) {
    unsigned r;
    int pass, act = lve_lp_selall_action(), capped = 0, oom = 0;
    if (!lve_lp.n) return;
    if (act == LVE_SA_ADD) {
        for (pass = 0; pass < 2 && !oom; ++pass)
            for (r = 0; r < lve_lp.n && !oom; ++r) {
                char full[LVE_LP_PATH];
                int got;
                if (lve_lp_state(r) != 0 || !lve_lp_child(r, full, sizeof full)) continue;
                if (pass == 0 && !lve_lp_below(r)) continue;
                got = lve_lp_select(full);
                if (got == 0)
                    capped = 1;
                else if (got < 0)
                    oom = 1;
            }
        if (capped) pod_toast(TR("You can choose up to 256 folders."));
    } else if (act == LVE_SA_CLEAR) {
        for (r = 0; r < lve_lp.n; ++r) {
            char full[LVE_LP_PATH];
            int i;
            if (lve_lp_state(r) != 1 || !lve_lp_child(r, full, sizeof full)) continue;
            i = lve_lp_find(full);
            if (i >= 0) lve_lp_drop(i);
        }
    }
    lve_lp_sync_model();
    lvl_redraw();
}

/* Matches stock btn_startscan (0x4ad458) and patch/lupick.c lp_on_scan. */
static void lve_lp_scan(void) {
    char buf[0x400];
    int i, ctxw[4];
    void *dq;
    if (!lve_lp.nsel) return;
    stop_player();
    dq = _create_deque("char*");
    if (!dq) return;
    deque_init(dq);
    for (i = 0; i < lve_lp.nsel; ++i) {
        memset(buf, 0, sizeof buf);
        snprintf(buf, sizeof buf, "%s", lve_lp.selp[i]);
        _deque_push_back(dq, buf);
    }
    if (lve_lp.pending) deque_destroy(lve_lp.pending);
    lve_lp.pending = dq;
    lvh_back(); /* close picker first so scanmusic_dialog returns to Update Library */
    ctxw[0] = (int)dq;
    ctxw[1] = 0;
    ctxw[2] = 1;
    ctxw[3] = 0;
    navigator_to_with_context("dialog/scanmusic_dialog", ctxw);
}

void lvlupick_scan_done(void) {
    if (lve_lp.pending) deque_destroy(lve_lp.pending);
    lve_lp.pending = (void *)0;
}

static void lve_lp_back(void) {
    char *s;
    int at;
    if (lve_lp.depth == 0 || lve_lp_root()) {
        lvh_back();
        return;
    }
    s = strrchr(lve_lp.path, '/');
    if (s) *s = 0;
    --lve_lp.depth;
    at = lve_lp.depth < LVE_LP_DEPTH ? lve_lp.offs[lve_lp.depth] : 0;
    lve_lp_read();
    lve_lp_sync_model();
    lvl_again(&lve_lp.m, at);
}

static void lve_lp_act(int what, int arg) {
    if (what == LVE_LP_BACK)
        lve_lp_back();
    else if (what == LVL_MARK && arg >= 0 && (unsigned)arg < lve_lp.n) {
        lve_lp_toggle((unsigned)arg);
        lve_lp_sync_model();
        lvl_redraw();
    } else if (what == LVL_OPEN && arg >= 0 && (unsigned)arg < lve_lp.n) {
        if (lve_lp_probe((unsigned)arg) == 1) {
            lve_lp_enter((unsigned)arg);
        } else {
            lve_lp_toggle((unsigned)arg);
            lve_lp_sync_model();
            lvl_redraw();
        }
    } else if (what == LVL_SELALL) {
        lve_lp_selall();
    } else if (what == LVL_PILL && arg == 0) {
        lve_lp_scan();
    }
}

static int lve_lp_work(void) {
    int first, last, r;
    if (!lve_lp.n || !lve_lp.sub) return 0;
    if (lvl_window(&first, &last) > LVL_FAST) return 0;
    if (first < 0) first = 0;
    if (last >= (int)lve_lp.n) last = (int)lve_lp.n - 1;
    for (r = first; r <= last; ++r) {
        if (!lve_lp.sub[r]) {
            if (lve_lp_probe((unsigned)r) == 1) lvl_redraw();
            return 1;
        }
    }
    return 0;
}

static int lve_lp_park(void) {
    lve_lp.park_off = lvl_off();
    return lve_lp.depth > 0 ? -1 : 1;
}

static void lve_lp_wake(void) { lvl_give(&lve_lp.m, lve_lp.park_off); }

static int lve_lp_log(char *line, unsigned size, int part) { return lvu_gestures(line, size, part); }

static void lve_lp_end(void) {
    int i;
    void *keep = lve_lp.pending;
    for (i = 0; i < lve_lp.nsel; ++i) free(lve_lp.selp[i]);
    lve_lp_free_level();
    memset(&lve_lp, 0, sizeof lve_lp);
    lve_lp.pending = keep; /* scanSpecFolder worker may still read it until lvlupick_scan_done */
}

static int lve_lp_begin(void *win) {
    static const lvu_nav nav[1] = {{7, 44, LVE_LP_BACK, "ah_nav_back", "ah_nav_back_down"}};
    lve_lp_end();
    lve_lp.win = win;
    snprintf(lve_lp.path, sizeof lve_lp.path, "%s", LVE_LP_ROOT);
    lve_lp.m.shape = LVL_NAMES;
    lve_lp.m.head = LVL_COMPACT;
    lve_lp.m.text_x = LVE_TEXT_X;
    lve_lp.m.tail = LVL_BARE;
    lve_lp.m.mark = lve_lp_mark;
    lve_lp.m.item = lve_lp_item;
    lve_lp.m.foot = "";
    lve_lp.m.nav = nav;
    lve_lp.m.nnav = 1;
    lve_lp_read();
    lve_lp_sync_model();
    lvl_give(&lve_lp.m, 0);
    return 0;
}

int lvlupick_open(void) {
    static const lvh_page page = {"LVGL Choose Folders",
                                  &lvl_view,
                                  lve_lp_begin,
                                  lve_lp_act,
                                  lve_lp_work,
                                  0,
                                  0,
                                  lve_lp_log,
                                  lve_lp_end,
                                  0,
                                  0,
                                  lve_lp_park,
                                  lve_lp_wake,
                                  0,
                                  0,
                                  0,
                                  0};
    return lvh_open(&page);
}
