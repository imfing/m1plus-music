/* The LVGL Folders page, stock side: the stock folder state's level as a list of one-line rows, its covers and what a tap,
 * a hold and the "..." card do (docs/modules/lvgl.md). patch/lvgl/lvlist.c draws it, patch/folders.c has the
 * level, its order and its plays.
 *
 * One window for every level: a tap is stock's folder_enter, Back folder_back, and the page is built again in place.
 */
#include "offsets.inc"
#include "stock.h"
#include "i18n.h"
#include "home.h"
#include "common.h"
#include "entries.h"
#include "covercache.h"
#include "favset.h"
#include "folders.h"
#include "pins.h"
#include "songops.h"
#include "upnext.h"
#include "lvlists.h"

enum { LVO_BACK = LVL_OWN, LVO_SELECT_BUTTON };
enum { LVO_SELECT = VS_SORTS, LVO_PIN }; /* the card's rows: a sort row's id is its number */

#define LVO_CLASS 1 /* the stock folder page's */
#define LVO_ART 40 /* patch/folders.c FO_COVER, FO_COVER_X, FO_TEXT_X, FO_TEXT_END, FO_TITLE_END_NP */
#define LVO_ART_X 8
#define LVO_TEXT_X 56
#define LVO_TEXT_END 256
#define LVO_TITLE_END 260
#define LVO_TOP_PLAIN 60 /* FO_TOP_PLAIN, FO_END */
#define LVO_END 24
#define LVO_TILES 24
#define LVO_LOOK_MS 500 /* how often the wave and the stars are looked at */
#define LVO_DEPTH PIN_PATH

static struct {
    void *win;
    fo_level_t l;
    lvl_model m;
    lvs_t art;
    lvu_nav nav[3];
    cc_cmap_t *cmap;
    int cmap_tried;
    unsigned *cov_keys; /* per-record cover key map built once per directory level */
    unsigned cov_count;
    int cov_state; /* 0 unread, 1 batch map ready, -1 fall back to per-row fo_album_of */
    int cov; /* stock's Folder cover switch as the level was read */
    int nomem;
    int pin_layer; /* the stock layer a Home pin opened the page at: Back there leaves to Home */
    int off; /* where the list stood as another LVGL page came over this one */
    int stale; /* the level is to be read again */
    m1_sel_t sel; /* select mode's marks, by record */
    lvs_head head;
    int selecting;
    int adding; /* in so_add: the picker may open over this page below the root too */
    int picker; /* the stock playlist picker was */
    int gone; /* the page is leaving: nothing of the stock list is read */
    unsigned look, marks;
    char title[256];
    char title_save[0x200]; /* nagvation_title across the picker */
} lvo __attribute__((section(".scratch")));
static const char *lvo_want __attribute__((section(".scratch"))); /* the pinned path begin walks to */
static int lvo_began __attribute__((section(".scratch")));

static int lvo_valid(void) { return !lvo.gone && (!lvo.l.count || fol_valid(&lvo.l)); }
static int lvo_rec(int row) { return row >= 0 && (unsigned)row < lvo.l.nvis && lvo_valid() ? lvo.l.vis[row] : -1; }
static void *lvo_record(int rec) { return deque_at(lvo.l.list, (unsigned)rec); }
static int lvo_type(int rec) { return I(lvo_record(rec), REC_TYPE); }
static int lvo_sheet_type(int type) { return type == T_FILE || type == T_DIR; }

/* The model. */
static const unsigned *lvo_cover(int row, int *state) {
    const unsigned *px;
    *state = LVL_ART_NONE;
    if (!lvo.cov) return (const unsigned *)0;
    px = lvs_cover(&lvo.art, row, state);
    return *state == LVL_ART_YES ? px : (const unsigned *)0; /* (else the row's glyph) */
}

static void lvo_cov_reset(void) {
    free(lvo.cov_keys);
    lvo.cov_keys = (unsigned *)0;
    lvo.cov_count = 0;
    lvo.cov_state = 0;
}

/* A file's cover is its album's, a folder's the album of the first library track under it: one batch prefix query per
 * directory level (fol_dir_covers) maps records to album keys in memory, deferring cache-file checks to visible rows;
 * M3U levels and overly long paths fall back to per-row fo_album_of. */
static const char *lvo_file(int row, char url[80]) {
    int rec = lvo_rec(row), type;
    char album[256];
    unsigned key;
    if (rec < 0 || !lvo_sheet_type(type = lvo_type(rec))) return (const char *)0;
    if (!lvo.cmap_tried) lvo.cmap = cc_cmap_build((cc_cmap_stat_t *)0), lvo.cmap_tried = 1;
    if (!lvo.cmap) return (const char *)0;
    if (!lvo.cov_state) {
        lvo.cov_count = lvo.l.count;
        lvo.cov_keys = lvo.l.count ? calloc(lvo.l.count, sizeof(unsigned)) : (unsigned *)0;
        if (lvo.cov_keys && fol_dir_covers(&lvo.l, lvo.cmap, lvo.cov_keys))
            lvo.cov_state = 1;
        else {
            free(lvo.cov_keys);
            lvo.cov_keys = (unsigned *)0;
            lvo.cov_state = -1;
        }
    }
    if (lvo.cov_state == 1) {
        key = lvo.cov_keys[(unsigned)rec];
        if (!key) return (const char *)0;
        if (cc_url(url, key)) return url;
        lvo.cov_keys[(unsigned)rec] = 0;
        return (const char *)0;
    }
    if (!fo_album_of(cc_str(lvo_record(rec), REC_PATH), type == T_DIR, album, sizeof album)) return (const char *)0;
    key = cc_cmap_key(lvo.cmap, album);
    return key ? cc_url(url, key) : (const char *)0;
}

static void lvo_item(int row, lvl_item *out) {
    int rec = lvo_rec(row), type;
    if (rec < 0) return;
    type = lvo_type(rec);
    out->title = cc_str(lvo_record(rec), REC_NAME);
    out->star = type == T_FILE && fs_has_rec(lvo_record(rec));
    out->glyph = fol_glyph(&lvo.l, rec);
    out->flags = (type != T_FILE ? LVL_ROW_CHEVRON : 0) | (fol_playing(&lvo.l, rec) ? LVL_ROW_WAVE : 0) |
                 (fol_root() || !lvo_sheet_type(type) ? LVL_ROW_NOHOLD : 0);
}

static int lvo_can(void *ctx, int rec) {
    (void)ctx;
    return lvo_sheet_type(lvo_type(rec)) && *cc_str(lvo_record(rec), REC_NAME) != '.';
}

static int lvo_mark(int row) {
    int rec = lvo_rec(row);
    return rec < 0 || !lvo_can(0, rec) ? -1 : m1_sel_is(&lvo.sel, rec);
}

static void lvo_model(void);

/* Select mode's navbar and bar over the level's model. */
static void lvo_chrome(void) {
    static const lvl_tool add = LVS_ADD, del = LVS_DEL;
    if (!lvo.selecting) return;
    lvs_select(&lvo.m, &lvo.head, &lvo.sel, 0, 0);
    lvo.m.bar[0] = add, lvo.m.bar[1] = del, lvo.m.bar_on = lvo.sel.nsel ? 3 : 0;
}

/* The navbar, the title and the pills of the level indexed. */
static void lvo_model(void) {
    static const lvu_nav back = {7, 44, LVO_BACK, "ah_nav_back", "ah_nav_back_down"},
                         more = {NAV_VIEW_X, NAV_VIEW_W, LVL_MORE, "pod_nav_more", "pod_nav_more_down"},
                         select = {NAV_VIEW_X, NAV_VIEW_W, LVO_SELECT_BUTTON, "pod_nav_selectl",
                                   "pod_nav_selectl_down"},
                         right = {260, 60, LVL_PLAYER, "ah_nav_play", "ah_nav_play_down"},
                         disc = {260, 60, LVL_PLAYER, "ah_nav_np", "ah_nav_np_down"};
    int root = fol_root(), n = 0;
    lvo.nav[n++] = back;
    if (!root) lvo.nav[n++] = fol_m3u() ? select : more;
    lvo.nav[n++] = root ? disc : right;
    snprintf(lvo.title, sizeof lvo.title, "%s", fol_title());
    memset(&lvo.m, 0, sizeof lvo.m);
    lvo.m.count = (int)lvo.l.nvis, lvo.m.shape = LVL_NAMES, lvo.m.side = lvo.cov ? LVO_ART : 0;
    lvo.m.art_x = LVO_ART_X, lvo.m.text_x = LVO_TEXT_X, lvo.m.text_end = LVO_TEXT_END;
    lvo.m.tail = LVL_BARE, lvo.m.plain_top = LVO_TOP_PLAIN, lvo.m.air = LVO_END;
    lvo.m.cover = lvo_cover, lvo.m.item = lvo_item;
    lvo.m.title = lvo.title, lvo.m.empty = TR(lvo.nomem ? "Not enough memory" : "Empty folder"), lvo.m.foot = "";
    if (lvo.l.nfile) lvo.m.pill[0] = TR("Play"), lvo.m.pill[1] = TR("Shuffle");
    lvo.m.nav = lvo.nav, lvo.m.nnav = n, lvo.m.title_end = root ? LVO_TITLE_END : NAV_VIEW_X;
    lvo.m.mark = lvo_mark;
    lvo.m.can_edge_pop = !root && !lvo.selecting;
    lvo_chrome();
}

/* The sheet names a record of the list: closed as that is replaced, and as the page comes back. */
static void lvo_shut(void) {
    rowmenu_t *rm = lvt_sheet(lvo.win);
    if (rm->open) rowmenu_close(rm);
}

/* The stock list as it is now. Nothing of LVGL's: the page may be asleep. keep_cov is 1 only on an in-directory re-sort. */
static void lvo_index(int keep_cov) {
    lvo.nomem = !fol_index(&lvo.l);
    if (!keep_cov || lvo.cov_count != lvo.l.count) lvo_cov_reset();
    lvo.cov = *(unsigned char *)FOLDER_COVER != 0; /* stock's Folder cover switch, read as each level is read */
    lvo.art.still = fol_m3u();
    if (lvo.cov && !lvo.art.tex && !lvs_alloc(&lvo.art, LVO_TILES, LVO_ART, LIST_R, 1)) lvo.cov = 0;
    lvo.art.count = (int)lvo.l.nvis;
    if (lvo.selecting && lvo.sel.count != lvo.l.count) lvo.selecting = 0, m1_sel_reset(&lvo.sel, 0);
    lvo_model();
}

/* Another level, or other rows: built again, standing at `off`, with optional push (+1) / pop (-1) slide. */
static void lvo_redo_slide(int off, int dir) {
    lvo.stale = 0;
    lvo.selecting = 0; /* (the marks were of the old rows) */
    m1_sel_reset(&lvo.sel, 0);
    lvo_shut();
    lvs_empty(&lvo.art);
    lvo_index(0);
    lvl_again_slide(&lvo.m, off, dir);
}

static void lvo_redo(int off) { lvo_redo_slide(off, 0); }

/* The stock level was used for something else, or a load failed: read again. The same rows stay as they stand. */
static void lvo_reload(void) {
    int off = lvl_off(), files = lvo.l.nfile;
    unsigned n = lvo.l.nvis;
    folder_reload();
    lvo_index(0);
    if (n != lvo.l.nvis || files != lvo.l.nfile)
        lvo_redo(off);
    else
        lvl_redraw();
}

/* 1 when the list is the page's; else it is read again and nothing is acted on. */
static int lvo_fresh(void) {
    if (lvo_valid()) return 1;
    lvo.stale = 1;
    return 0;
}

static void lvo_select(int on) {
    if (on && (!lvo.l.nvis || !lvo_fresh() || !m1_sel_reset(&lvo.sel, lvo.l.count)))
        return; /* (an empty level has nothing) */
    if (!on) m1_sel_reset(&lvo.sel, 0);
    lvo.selecting = on;
    lvo_model();
    lvl_redraw();
}

/* Playing and the levels. */
static int lvo_start(int rec, int how, void (*open)(void *queue, int idx, int cls)) {
    if (!lvo_fresh() || (unsigned)rec >= lvo.l.count) return -1;
    return fol_play(&lvo.l, rec, how, open);
}

/* The row whose cover Now Playing comes out of: -1 when it shows none. */
static int lvo_from(int row) {
    int state;
    return lvo_cover(row, &state) ? row : -1;
}

static void lvo_play(int rec, int how, int row) {
    if (rec < 0 || !lvo_fresh()) return;
    if (!lvp_play(lvo.win, lvo_record(rec), lvo_from(row), lvo_start, rec, how)) lvo_start(rec, how, pod_start_player);
}

static void lvo_shuffle(void) { lvo_play(fol_random(&lvo.l), SO_SHUFFLE, -1); }

/* Into record rec: 1 when the level was entered. */
static int lvo_enter(int rec) {
    int r;
    if (!lvo_fresh()) return 0;
    r = fol_enter(&lvo.l, rec, lvl_off());
    if (r == 1) lvo_redo_slide(0, 1);
    if (r == -1) lvo_reload();
    return r == 1;
}

/* The same before LVGL is up, for a pin's walk. */
static int lvo_step(int rec) {
    int r = fol_enter(&lvo.l, rec, 0);
    if (r == -1) folder_reload();
    if (r) lvo_index(0);
    return r == 1;
}

static void lvo_back(void) {
    int y = 0, i;
    if (lvo.pin_layer && *(int *)FOLDER_LAYER == lvo.pin_layer) {
        for (i = 0; i < LVO_DEPTH && folder_back(&y); ++i) {
        }
    } else if (folder_back(&y)) {
        lvo_redo_slide(y, -1);
        return;
    }
    lvo.gone = 1; /* nothing of the cleared list is read while the window closes */
    lvh_back();
}

/* The sheets (AWTK's, over LVGL's view) and the card. */
static void lvo_add_one(int rec) {
    unsigned char *bits;
    int r;
    if (!lvo_fresh() || (unsigned)rec >= lvo.l.count || !(bits = calloc((lvo.l.count + 7) / 8, 1))) return;
    bits[rec >> 3] |= (unsigned char)(1 << (rec & 7));
    lvo.adding = 1;
    r = so_add(LVO_CLASS, lvo.l.count, bits, 1, 1, lvo.title_save, &lvo.picker);
    lvo.adding = 0;
    free(bits); /* (the picker and the stock vector have their own copies) */
    if (r < 0) lvo_reload();
}

/* The direct audio files of folder record rec (fol_listed_files), NULL when there are none. The listing takes the stock
 * deque: the level is read again. */
static void *lvo_files(int rec, unsigned *n) {
    void *d;
    *n = 0;
    if (!lvo_fresh() || lvo_type(rec) != T_DIR) return (void *)0;
    d = fol_listed_files(cc_str(lvo_record(rec), REC_PATH), n);
    lvo_reload();
    return d;
}

static void lvo_dir_act(int rec, int act) {
    unsigned n;
    void *files;
    int r;
    if (!lvo.win || !lvo_fresh() || (unsigned)rec >= lvo.l.count || lvo_type(rec) != T_DIR) return;
    if (act == RMA_PIN) {
        const char *url = cc_str(lvo_record(rec), REC_PATH);
        if (pins_folder_ok(url)) fol_pin_toggle(url);
    } else if (act == RMA_ADD) {
        lvo_add_one(rec);
    } else {
        files = lvo_files(rec, &n);
        if (!files) {
            pod_toast(TR("No music in this folder"));
            return;
        }
        if (act == RMA_NEXT || act == RMA_AFTER) {
            r = upnext_add(files, act == RMA_AFTER);
            rowmenu_upnext_toast(r, act == RMA_AFTER);
        }
        deque_destroy(files);
        if ((act == RMA_PLAY || act == RMA_SHUFFLE) && lvo_enter(rec)) {
            if (act == RMA_SHUFFLE)
                lvo_shuffle();
            else
                lvo_play(lvo.l.first_file, SO_IN_ORDER, -1);
        }
    }
}

static void lvo_sheet(int row) {
    int rec = lvo_rec(row), type;
    rowmenu_t *rm = lvt_sheet(lvo.win);
    if (rec < 0 || fol_root() || !rowmenu_on(rm) || !lvo_sheet_type(type = lvo_type(rec))) return;
    rm->no_next = upnext_refusal() != 0;
    if (type == T_FILE) {
        rowmenu_open_src(rm, rec, lvo_record(rec), lvo_add_one, (const lib_src_t *)0);
    } else {
        rowmenu_row_t rows[FOL_DIR_ROWS];
        int n = fol_dir_rows(cc_str(lvo_record(rec), REC_PATH), rm->no_next, rows);
        rowmenu_open_rows(rm, rec, rows, n, lvo_dir_act);
    }
}

static void lvo_card(void) {
    static const char *const word[VS_SORTS] = {"Name", "Date Modified", "Type"};
    lvl_choice c[5];
    char path[PIN_PATH];
    unsigned offers;
    int n = 0, i, first = 1;
    if (fol_root() || fol_m3u() || !lvo_fresh()) return;
    memset(c, 0, sizeof c);
    offers = fol_offers(&lvo.l);
    c[n++] = (lvl_choice)LVS_CHOICE("Select", "pod_ic_vsselect", LVO_SELECT, 0, 0);
    if (fol_level_path(&lvo.l, path, sizeof path))
        c[n++] = (lvl_choice){TR(pins_label_folder(path)),
                              (const char *)0,
                              pins_has_folder(path) ? "pod_ic_vsunpin" : "pod_ic_vspin",
                              LVO_PIN,
                              0,
                              0,
                              0,
                              0};
    for (i = 0; i < 3; ++i) {
        lvl_choice *k = &c[n];
        if (!(offers >> i & 1)) continue;
        k->label = TR(word[i]), k->sub = k->icon = (const char *)0, k->red = 0;
        k->id = (short)i, k->tick = (unsigned char)(1 + (i == lvo.l.eff)), k->red = 0, k->hair = (unsigned char)first;
        if (i == lvo.l.eff)
            k->sub = i == 1 ? (lvo.l.eff_rev ? TR("Oldest First") : TR("Newest First"))
                            : (lvo.l.eff_rev ? TR("Z–A") : TR("A–Z"));
        first = 0, ++n;
    }
    lvm_card(c, n, LVL_PICK);
}

/* The bar's Add and Delete, on the marked records. */
static void lvo_bar(int which) {
    int r, off;
    if (!lvo.selecting || !lvo_fresh()) return;
    if (which) {
        if (!fol_delete(&lvo.l, lvo.sel.bits, lvo.sel.nsel)) return;
    } else {
        lvo.adding = 1;
        r = so_add(LVO_CLASS, lvo.l.count, lvo.sel.bits, lvo.sel.nsel, lvo_valid(), lvo.title_save, &lvo.picker);
        lvo.adding = 0;
        if (r >= 0) return; /* (select mode ends as the page is in front again) */
    }
    off = lvl_off();
    folder_reload();
    lvo_redo(off);
}

static void lvo_pick(int id) {
    char path[PIN_PATH];
    if (id == LVO_SELECT) {
        lvo_select(1);
    } else if (id == LVO_PIN) {
        if (lvo_fresh() && fol_level_path(&lvo.l, path, sizeof path)) fol_pin_toggle(path);
    } else if (lvo_fresh() && !fol_root() && fol_sort_pick(&lvo.l, id)) { /* from the top; the card closes as it does */
        lvs_empty(&lvo.art);
        lvo_index(1);
        lvl_changed(0);
    }
}

static int lvo_playing_row(void) {
    int i;
    for (i = 0; lvo_valid() && i < (int)lvo.l.nvis; ++i)
        if (lvo_type(lvo.l.vis[i]) == T_FILE && fol_playing(&lvo.l, lvo.l.vis[i])) return i;
    return -1;
}

static void lvo_act(int what, int arg) {
    int rec;
    switch (what) {
    case LVO_BACK:
        lvo_back();
        break;
    case LVL_PLAYER:
        lvs_player(lvo.win, lvo_from(lvo_playing_row()));
        break;
    case LVL_MORE:
        lvo_card();
        break;
    case LVO_SELECT_BUTTON:
        lvo_select(1);
        break;
    case LVL_MARK:
        if (lvo.selecting && (rec = lvo_rec(arg)) >= 0 && m1_sel_toggle(&lvo.sel, rec)) lvo_chrome(), lvl_redraw();
        break;
    case LVL_SELALL:
        if (lvo.selecting) m1_sel_toggle_all(&lvo.sel), lvo_chrome(), lvl_redraw();
        break;
    case LVL_SELEND:
        if (lvo.selecting) lvo_select(0);
        break;
    case LVL_BAR:
        lvo_bar(arg);
        break;
    case LVL_OPEN:
        if ((rec = lvo_rec(arg)) < 0)
            lvo.stale = 1;
        else if (lvo_type(rec) == T_FILE)
            lvo_play(rec, SO_KEEP, arg);
        else
            lvo_enter(rec);
        break;
    case LVL_HOLD:
        lvo_sheet(arg);
        break;
    case LVL_PILL:
        if (arg)
            lvo_shuffle();
        else
            lvo_play(lvo.l.first_file, SO_IN_ORDER, -1);
        break;
    case LVL_PICK:
        lvo_pick(arg);
        break;
    default:
        lvp_act(what, arg);
        break;
    }
}

/* The wave and the stars of the rows in view: the player goes on to another track, Now Playing's star is tapped. */
static void lvo_look(void) {
    int first, last, i;
    unsigned sum = 2166136261u;
    if ((int)(time_now_ms() - lvo.look) < 0 || lvl_window(&first, &last)) return;
    lvo.look = time_now_ms() + LVO_LOOK_MS;
    for (i = first; i <= last; ++i) {
        int rec = lvo_rec(i);
        if (rec < 0) return;
        sum = (sum ^
               (unsigned)(fol_playing(&lvo.l, rec) * 2 + (lvo_type(rec) == T_FILE && fs_has_rec(lvo_record(rec))))) *
              16777619u;
    }
    if (sum != lvo.marks) lvo.marks = sum, lvl_redraw();
}

static int lvo_work(void) {
    int did;
    if (lvs_layers(&did)) return did;
    if (lvo.gone) return 0;
    if (lvo.stale || !lvo_valid()) {
        int off = lvl_off();
        folder_reload();
        lvo_redo(off);
        return 1;
    }
    lvo_look();
    return lvs_work(&lvo.art);
}

static void lvo_front(void) {
    int all = lvo.picker;
    fs_check();
    lvo_shut();
    if (lvs_layers_front() || lvo.gone) return; /* (the work reads it once they have closed) */
    if (lvo.picker) { /* its title and class there */
        *(int *)G_CLASS_TYPE = LVO_CLASS;
        memcpy((void *)NAV_TITLE, lvo.title_save, sizeof lvo.title_save);
    }
    lvo.picker = 0;
    if (all || lvo.stale || !lvo_valid() || lvo.cov != (*(unsigned char *)FOLDER_COVER != 0)) {
        int off = lvl_off();
        folder_reload();
        lvo_redo(off);
    } else
        lvl_redraw();
}

/* The page. */
/* Below the root the stock state is in a folder: the edge pull, which closes the whole window, is refused there. */
static lvh_park_mode lvo_park(void) { return fol_root() ? LVH_PARK_READY : LVH_PARK_INTERNAL; }

static void lvo_suspend(void) { lvo.off = lvl_off(); }

static void lvo_wake(void) {
    if (!lvo_valid()) {
        folder_reload();
        lvs_empty(&lvo.art);
        lvo_index(0);
    }
    lvl_give(&lvo.m, lvo.off);
}

static int lvo_log(char *line, unsigned size, int part) {
    if (part == 1) return lvp_log(line, size);
    if (part) return lvu_gestures(line, size, part - 2);
    return lvs_log(&lvo.art, line, size);
}

static void lvo_end(void) {
    lvs_free(&lvo.art);
    m1_sel_free(&lvo.sel);
    lvt_end(lvo.win);
    lvo_cov_reset();
    fol_free(&lvo.l);
    cc_cmap_free(lvo.cmap);
    memset(&lvo, 0, sizeof lvo);
}

static int lvo_begin(void *win) {
    const char *want = lvo_want;
    lvo_began = 1, lvo_want = (const char *)0;
    memset(&lvo, 0, sizeof lvo);
    lvo.win = lvo.art.win = win, lvo.art.file = lvo_file;
    lvo.art.nobuild = 1;
    lvo.l.first_file = -1, lvo.sel.can = lvo_can;
    fol_sort_load(&lvo.l);
    fs_check();
    folder_enter(-1, 0); /* as the stock folder_page_init: the root list of storages */
    *(int *)G_CLASS_TYPE = LVO_CLASS;
    lvo_index(0);
    if (want && fol_walk(&lvo.l, want, lvo_step)) lvo.pin_layer = *(int *)FOLDER_LAYER;
    lvl_give(&lvo.m, 0);
    return 0;
}

int lvfolders_open(const char *pin) {
    static const lvh_page page = {
        .name = "LVGL Folders",
        .view = &lvl_view,
        .begin = lvo_begin,
        .act = lvo_act,
        .work = lvo_work,
        .front = lvo_front,
        .leave = lvs_leave,
        .log = lvo_log,
        .end = lvo_end,
        .dark = lvp_dark,
        .park = lvo_park,
        .suspend = lvo_suspend,
        .wake = lvo_wake,
        .player = 1,
    };
    lvo_want = pin, lvo_began = 0;
    return lvh_open(&page) || (pin && !lvo_began) ? -1 : 0;
}

int lvfolders_play_pin(int shuffle) {
    if (!lvo.win || !m1_is_top(lvo.win)) return 0;
    if (!lvo.pin_layer) return 1; /* the walk stopped short and said why */
    if (lvo.l.first_file < 0)
        pod_toast(TR("No music in this folder"));
    else if (shuffle)
        lvo_shuffle();
    else
        lvo_play(lvo.l.first_file, SO_IN_ORDER, -1);
    return 1;
}

/* The listing of a pin's files took the stock deque: the page open, in front or not, reads its level again. */
void lvfolders_relisted(void) {
    if (!lvo.win || lvo.gone) return;
    folder_reload();
    lvo_index(0);
    lvo.stale = 1;
}
