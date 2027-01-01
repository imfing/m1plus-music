/* Files, stock side: the card's folders as they are, one level at a time, with a sheet per item, a preview of pictures and
 * texts, Get Info, Move, Rename, New Folder and Delete (docs/modules/storage.md). patch/lvgl/lvlist.c draws the levels, patch/lvgl/lvcard.c the
 * picture and Get Info.
 *
 * It reads directories itself: stock's folder state lists only what plays. Sizes and dates are read for the rows in view;
 * a folder's size is the last walk's (patch/storage.c).
 */
#include "offsets.inc"
#include "stock.h"
#include "common.h"
#include "home.h"
#include "i18n.h"
#include "entries.h"
#include "covercache.h"
#include "favset.h"
#include "folders.h"
#include "keyboard.h"
#include "pins.h"
#include "podcasts.h"
#include "pcjson.h"
#include "pcnet.h"
#include "songinfo.h"
#include "songops.h"
#include "lvlists.h"
#include "lvconfirm.h"
#include "lvextra_pages.h"
#include "storage.h"
#include "utf8.h"

enum { LVFI_BACK = LVL_OWN };
enum { LVFI_NAME, LVFI_DATE, LVFI_SIZE, LVFI_SORTS, LVFI_SELECT = LVFI_SORTS, LVFI_FOLDER, LVFI_HIDDEN };
enum { LVFI_PLAY = 16, LVFI_VIEW, LVFI_INFO, LVFI_MOVE, LVFI_RENAME, LVFI_DELETE }; /* the sheet's; LVL_PICK has both */
enum { LVFI_DIR, LVFI_AUDIO, LVFI_PICTURE, LVFI_TEXT, LVFI_FILE };

#define LVFI_MAX 8192 /* entries of a level, and the bytes of their names */
#define LVFI_NAMES (512u << 10)
#define LVFI_STATS 2000 /* a level this large is sorted by name alone: the others read every file's date and size */
#define LVFI_DEPTH 32
#define LVFI_ROW 64 /* patch/lvgl/lvlist.c LIST_ROW */
#define LVFI_ROWS 7
#define LVFI_TEXT_X 58
#define LVFI_LOOK_MS 500 /* what plays, and which card is in */
#define LVFI_MODAL_MS 400 /* a delete that is over sooner shows nothing */
#define LVFI_TEXT_CAP (16u << 10)
#define LVFI_SQL (32u << 10)
#define LVFI_CLAUSES 100

typedef struct {
    unsigned name, kb, items; /* name: its place in lvfi.names */
    int mtime;
    unsigned char dir, stat, sized; /* stat: looked at; sized: kb is known */
} lvfi_ent;

static struct {
    void *win;
    lvl_model m;
    lvu_nav nav[3];
    char path[STORAGE_PATH];
    int depth, off[LVFI_DEPTH], keep;
    lvfi_ent *ent;
    unsigned *ord, n, cap;
    char *names;
    unsigned names_n, names_cap;
    int cut; /* there were more */
    int mtime; /* the folder's, as it was read */
    unsigned card, asked, card_at; /* storage_card: of the level, of the keyboard's question; when to look again */
    m1_sel_t sel;
    lvs_head head;
    int selecting, unsorted; /* unsorted: the sizes are new, the order waits for the marks, the menu or the finger */
    char held[STORAGE_PATH]; /* the sheet's item: rows can change under it */
    /* Choosing where the paths in lvfd.list go: the levels show folders alone. Then back to where they were. */
    int moving, was_depth, was_off[LVFI_DEPTH], was_at;
    char was[STORAGE_PATH];
    lvu_nav way[2];
    int again; /* the level is read again when the page is in front, showing the name in `show` */
    char show[256], renaming[STORAGE_PATH];
    unsigned look, wave;
    char title[256], line[STORAGE_PATH + 64], sub[96], note[96], sh_title[256], sh_sub[96];
    void *queue; /* while a play starts */
    lvl_modal modal;
    char modal_n[40];
} lvfi __attribute__((section(".scratch")));

static struct {
    unsigned char sort, rev, hidden; /* until the player restarts */
} lvfi_set __attribute__((section(".scratch")));

/* The delete or the move, on a thread of its own: list has the paths, each after 'd' or 'f' and with its NUL; what has moved
 * or is gone has 'D' or 'F'. A moved path starts with `to` where it started with `from`. */
static struct {
    char *list;
    unsigned len;
    int run, bad, move, clash;
    unsigned card; /* storage_card of the list */
    int lost; /* the thread's: that card is no longer in */
    char from[STORAGE_PATH], to[STORAGE_PATH];
    volatile int fin, cancel, done, all;
    volatile unsigned files;
    unsigned at;
    unsigned long thread;
    char path[STORAGE_PATH];
} lvfd __attribute__((section(".scratch")));

/* Paths. */
static int lvfi_in(const char *path, const char *dir) { /* dir itself, or in it; as the card compares names */
    unsigned n = strlen(dir), i;
    for (i = 0; i < n; ++i) {
        unsigned a = (unsigned char)path[i], b = (unsigned char)dir[i];
        if (a - 'A' < 26u) a += 32;
        if (b - 'A' < 26u) b += 32;
        if (a != b) return 0;
    }
    return !path[n] || path[n] == '/';
}

static int lvfi_locked(const char *path) { return lvfi_in(path, CARD_DIR); } /* the player's own data */
/* Folders whose place is their meaning. What is in them can go anywhere. */
static int lvfi_fixed(const char *path) {
    static const char *const name[] = {"/Podcasts", "/Audiobooks", "/Subsonic"};
    unsigned i;
    for (i = 0; i < sizeof name / sizeof name[0]; ++i)
        if (!cc_nocase(path + sizeof STORAGE_ROOT - 1, name[i])) return 1;
    return 0;
}

static int lvfi_root(void) { return !strcmp(lvfi.path, STORAGE_ROOT); }
static lvfi_ent *lvfi_at(int row) {
    return row >= 0 && (unsigned)row < lvfi.n ? &lvfi.ent[lvfi.ord[row]] : (lvfi_ent *)0;
}
static const char *lvfi_name(const lvfi_ent *e) { return lvfi.names + e->name; }

static int lvfi_child(const lvfi_ent *e, char out[STORAGE_PATH]) {
    if (strlen(lvfi.path) + strlen(lvfi_name(e)) + 2 > STORAGE_PATH) return 0;
    snprintf(out, STORAGE_PATH, "%s/%s", lvfi.path, lvfi_name(e));
    return 1;
}

static int lvfi_kind(const lvfi_ent *e) {
    const char *name = lvfi_name(e);
    return e->dir                                                                                       ? LVFI_DIR
           : storage_audio(name)                                                                        ? LVFI_AUDIO
           : storage_ext(name, "jpg jpeg png")                                                          ? LVFI_PICTURE
           : storage_ext(name, "txt lrc log cue m3u m3u8 nfo md csv json xml ini cfg conf sh srt opml") ? LVFI_TEXT
                                                                                                        : LVFI_FILE;
}

/* A level. */
static void lvfi_look_at(lvfi_ent *e) {
    char path[STORAGE_PATH];
    unsigned kb = 0, items = 0;
    int dir;
    if (!lvfi_child(e, path)) {
        e->stat = 1;
        return;
    }
    if (!e->stat && storage_stat(path, &dir, &kb, &e->mtime, 0) && !e->dir) e->kb = kb, e->sized = 1;
    if (e->dir) {
        e->sized = (unsigned char)storage_dir(path, &kb, &items);
        e->kb = e->sized ? kb : 0, e->items = items;
    }
    e->stat = 1;
}

static int lvfi_cmp(unsigned a, unsigned b) {
    const lvfi_ent *x = &lvfi.ent[a], *y = &lvfi.ent[b];
    int c = 0;
    if (x->dir != y->dir) return x->dir ? -1 : 1;
    if (lvfi_set.sort == LVFI_DATE) c = x->mtime == y->mtime ? 0 : (unsigned)x->mtime > (unsigned)y->mtime ? -1 : 1;
    if (lvfi_set.sort == LVFI_SIZE) c = x->kb == y->kb ? 0 : x->kb > y->kb ? -1 : 1;
    if (!c) {
        c = cc_key_cmp(lvfi_name(x), lvfi_name(y));
        if (lvfi_set.sort != LVFI_NAME && c) return c;
    }
    if (lvfi_set.rev) c = -c;
    return c ? c : a < b ? -1 : a > b;
}

static void lvfi_order(void) {
    unsigned i;
    int all = lvfi_set.sort != LVFI_NAME && lvfi.n <= LVFI_STATS, sort = lvfi_set.sort, rev = lvfi_set.rev;
    for (i = 0; i < lvfi.n; ++i) {
        lvfi.ord[i] = i;
        if (all) lvfi_look_at(&lvfi.ent[i]);
    }
    if (!all && sort != LVFI_NAME) lvfi_set.sort = LVFI_NAME, lvfi_set.rev = 0;
    cc_heapsort(lvfi.ord, lvfi.n, lvfi_cmp);
    lvfi_set.sort = (unsigned char)sort, lvfi_set.rev = (unsigned char)rev;
}

static void lvfi_free(void) {
    free(lvfi.ent), free(lvfi.ord), free(lvfi.names);
    lvfi.ent = (lvfi_ent *)0, lvfi.ord = (unsigned *)0, lvfi.names = (char *)0;
    lvfi.n = lvfi.cap = lvfi.names_n = lvfi.names_cap = 0;
    lvfi.cut = 0;
}

/* A buffer twice as large with the old one's bytes; the old one stays when there is no memory. */
static void *lvfi_grow(void *old, unsigned used, unsigned size) {
    void *p = calloc(size, 1);
    if (!p) return p;
    if (old) memcpy(p, old, used);
    free(old);
    return p;
}

static int lvfi_add(const char *name, int dir) {
    unsigned len = strlen(name) + 1;
    lvfi_ent *e;
    if (lvfi.n == lvfi.cap) {
        unsigned cap = lvfi.cap ? lvfi.cap * 2 : 128;
        if (cap > LVFI_MAX || !(e = lvfi_grow(lvfi.ent, lvfi.n * sizeof *e, cap * sizeof *e))) return 0;
        lvfi.ent = e, lvfi.cap = cap;
    }
    if (lvfi.names_n + len > lvfi.names_cap) {
        unsigned cap = lvfi.names_cap ? lvfi.names_cap * 2 : 8192;
        char *p;
        if (cap > LVFI_NAMES || !(p = lvfi_grow(lvfi.names, lvfi.names_n, cap))) return 0;
        lvfi.names = p, lvfi.names_cap = cap;
    }
    e = &lvfi.ent[lvfi.n++];
    memset(e, 0, sizeof *e);
    e->name = lvfi.names_n, e->dir = (unsigned char)dir;
    memcpy(lvfi.names + lvfi.names_n, name, len);
    lvfi.names_n += len;
    return 1;
}

/* A folder that cannot be the target of the move: one of those that move, or the player's own. */
static int lvfi_no_target(const char *name) {
    char path[STORAGE_PATH];
    unsigned at;
    if (strlen(lvfi.path) + strlen(name) + 2 > sizeof path) return 1;
    snprintf(path, sizeof path, "%s/%s", lvfi.path, name);
    for (at = 0; at < lvfd.len; at += strlen(lvfd.list + at + 1) + 2)
        if (lvfd.list[at] == 'd' && !strcmp(lvfd.list + at + 1, path)) return 1;
    return lvfi_locked(path);
}

/* Without a card there is nothing to read: its mount point is a folder of the internal storage then. A folder that this card
 * does not have: its top. */
static void lvfi_read(void) {
    char *ent, full[STORAGE_PATH];
    unsigned kb;
    int dir;
    void *d;
    lvfi_free();
    lvfi.mtime = 0;
    lvfi.card = storage_card(), lvfi.card_at = time_now_ms() + LVFI_LOOK_MS;
    if (!lvfi.card) return;
    if ((!storage_stat(lvfi.path, &dir, &kb, &lvfi.mtime, 0) || !dir) && !lvfi_root()) {
        snprintf(lvfi.path, sizeof lvfi.path, "%s", STORAGE_ROOT);
        lvfi.depth = 0;
        storage_stat(lvfi.path, &dir, &kb, &lvfi.mtime, 0);
    }
    if (!(d = opendir(lvfi.path))) return;
    while ((ent = readdir(d)) != (char *)0) {
        const char *name = ent + 11; /* struct dirent: d_type at 10, d_name at 11 */
        int type = ent[10];
        if (!strcmp(name, ".") || !strcmp(name, "..") || (!lvfi_set.hidden && storage_hidden(name))) continue;
        if (type != 0 && type != 4 && type != 8) continue;
        dir = type == 4;
        if (!type) {
            if (strlen(lvfi.path) + strlen(name) + 2 > sizeof full) continue;
            snprintf(full, sizeof full, "%s/%s", lvfi.path, name);
            if (!storage_stat(full, &dir, &kb, (int *)0, 0)) continue;
        }
        if (lvfi.moving && (!dir || lvfi_no_target(name))) continue;
        if (!lvfi_add(name, dir)) {
            lvfi.cut = 1;
            break;
        }
    }
    closedir(d);
    if (lvfi.n && !(lvfi.ord = calloc(lvfi.n, sizeof *lvfi.ord))) {
        lvfi_free();
        lvfi.cut = 1;
    }
    lvfi_order();
}

/* The model. */
static const char *lvfi_glyph(const lvfi_ent *e) {
    static const char *const glyph[] = {"pod_ic_folders", "fo_ic_file", "fi_ic_image", "fi_ic_text", "fi_ic_file"};
    return glyph[lvfi_kind(e)];
}

static void lvfi_items(char *out, unsigned size, unsigned items) {
    if (items == 1)
        snprintf(out, size, "%s", TR("1 item"));
    else
        pc_fmt(out, size, TR("%d items"), items);
}

/* "28.4 MB · Nov 12", a folder's "340 MB · 6 items" once the card has been walked. */
static void lvfi_sub(const lvfi_ent *e, char *out, unsigned size) {
    char a[24], b[48];
    out[0] = a[0] = b[0] = 0;
    if (!e->stat) return;
    if (e->sized) storage_size(a, sizeof a, e->kb);
    if (e->dir && e->sized)
        lvfi_items(b, sizeof b, e->items);
    else if (e->mtime)
        pc_when((unsigned)e->mtime, (unsigned)time((long *)0), b, sizeof b);
    snprintf(out, size, "%s%s%s", a, a[0] && b[0] ? " \xc2\xb7 " : "", b);
}

static int lvfi_playing(const lvfi_ent *e) {
    char path[STORAGE_PATH];
    void *rec;
    if (e->dir || !storage_audio(lvfi_name(e)) || !(rec = cc_playing())) return 0;
    return lvfi_child(e, path) && !strcmp(cc_str(rec, REC_PATH), path);
}

static void lvfi_item(int row, lvl_item *out) {
    const lvfi_ent *e = lvfi_at(row);
    if (!e) return;
    lvfi_sub(e, lvfi.sub, sizeof lvfi.sub);
    out->title = lvfi_name(e), out->sub = lvfi.sub, out->glyph = lvfi_glyph(e);
    out->flags = (e->dir ? LVL_ROW_CHEVRON : 0) | (lvfi_playing(e) ? LVL_ROW_WAVE : 0);
}

static int lvfi_can(void *ctx, int row) {
    char path[STORAGE_PATH];
    const lvfi_ent *e = lvfi_at(row);
    (void)ctx;
    return e && lvfi_child(e, path) && !lvfi_locked(path);
}

static int lvfi_mark(int row) { return lvfi_can((void *)0, row) ? m1_sel_is(&lvfi.sel, row) : -1; }

/* The model of a level while the target is chosen. */
static void lvfi_moving(void) {
    static const lvu_nav up = {7, 44, LVFI_BACK, "ah_nav_back", "ah_nav_back_down"},
                         out = {7, 44, LVFI_BACK, "ah_nav_close", "ah_nav_close_down"};
    char what[256];
    if (lvfd.all == 1)
        snprintf(what, sizeof what, "%s", strrchr(lvfd.list + 1, '/') + 1);
    else
        lvfi_items(what, sizeof what, (unsigned)lvfd.all);
    snprintf(lvfi.line, sizeof lvfi.line, TR("Move %s"), what);
    lvfi.way[0] = up, lvfi.way[1] = out;
    lvfi.m.nav = &lvfi.way[lvfi_root()], lvfi.m.nnav = 1;
    lvfi.m.title_end = SG_SELALL_X - 34; /* (New Folder is wider than Select All in some languages) */
    lvfi.m.selall = TR("New Folder");
    lvfi.m.bar_word[0] = TR("Cancel"), lvfi.m.bar_word[1] = TR("Move Here");
    lvfi.m.bar_on = 1 | (strcmp(lvfi.path, lvfd.from) ? 2 : 0);
    lvfi.m.can_edge_pop = !lvfi_root() && !lvfd.run;
    if (!lvfi.cut && m1_card_mounted()) lvfi.m.empty = TR("No folders");
}

static void lvfi_model(void) {
    static const lvu_nav back = {7, 44, LVFI_BACK, "ah_nav_back", "ah_nav_back_down"},
                         more = {NAV_VIEW_X, NAV_VIEW_W, LVL_MORE, "pod_nav_more", "pod_nav_more_down"},
                         right = {260, 60, LVL_PLAYER, "ah_nav_play", "ah_nav_play_down"};
    static const lvl_tool move = LVS_MOVE, del = LVS_DEL;
    char size[24];
    const char *p;
    unsigned o = 0;
    storage_sum s;
    lvfi.nav[0] = back, lvfi.nav[1] = more, lvfi.nav[2] = right;
    memset(&lvfi.m, 0, sizeof lvfi.m);
    if (lvfi_root()) {
        snprintf(lvfi.title, sizeof lvfi.title, "%s", TR("Files"));
        lvfi.line[0] = 0;
        if (storage_sum_get(&s)) {
            storage_size(size, sizeof size, s.free_kb);
            snprintf(lvfi.line, sizeof lvfi.line, "%s \xc2\xb7 ", TR("microSD Card"));
            o = strlen(lvfi.line);
            snprintf(lvfi.line + o, sizeof lvfi.line - o, TR("%s free"), size);
        }
    } else {
        const char *last = strrchr(lvfi.path, '/');
        snprintf(lvfi.title, sizeof lvfi.title, "%s", last + 1);
        for (p = lvfi.path + sizeof STORAGE_ROOT; p < last && o + 4 < sizeof lvfi.line; ++p) {
            if (*p == '/') lvfi.line[o++] = ' ';
            lvfi.line[o++] = *p;
            if (*p == '/') lvfi.line[o++] = ' ';
        }
        lvfi.line[o] = 0;
        if (!o) snprintf(lvfi.line, sizeof lvfi.line, "%s", TR("microSD Card"));
    }
    lvfi.m.count = (int)lvfi.n, lvfi.m.shape = LVL_ROWS, lvfi.m.text_x = LVFI_TEXT_X;
    lvfi.m.tail = LVL_BARE, lvfi.m.air = 24, lvfi.m.centre = 1;
    lvfi.m.item = lvfi_item, lvfi.m.mark = lvfi_mark;
    lvfi.m.title = lvfi.title, lvfi.m.line = lvfi.line, lvfi.m.foot = "";
    lvfi.m.empty = !m1_card_mounted() ? TR("msg_nottf") : TR(lvfi.cut ? "Not enough memory" : "Empty folder");
    if (lvfi.n && lvfi.cut) pc_fmt(lvfi.note, sizeof lvfi.note, TR("Only the first %d items are shown."), lvfi.n);
    lvfi.m.notes = lvfi.n && lvfi.cut ? lvfi.note : (const char *)0;
    lvfi.m.nav = lvfi.nav, lvfi.m.nnav = 3, lvfi.m.title_end = NAV_VIEW_X;
    lvfi.m.can_edge_pop = lvfi.depth > 0 && !lvfi.selecting && !lvfd.run;
    if (lvfi.selecting) {
        lvs_select(&lvfi.m, &lvfi.head, &lvfi.sel, 0, 0);
        lvfi.m.bar[0] = move, lvfi.m.bar[1] = del, lvfi.m.bar_on = lvfi.sel.nsel ? 3 : 0;
    }
    if (lvfi.moving) lvfi_moving();
    if (lvfi.modal.title) lvfi.m.modal = &lvfi.modal;
}

/* The rows first..last looked at. 1 when one was new. */
static int lvfi_see(int first, int last) {
    int i, did = 0;
    for (i = first < 0 ? 0 : first; i <= last && (unsigned)i < lvfi.n; ++i)
        if (!lvfi_at(i)->stat) lvfi_look_at(lvfi_at(i)), did = 1;
    return did;
}

/* The path's level read, standing at off: the rows it opens on have their second lines. */
static void lvfi_level(int off) {
    lvfi.selecting = lvfi.unsorted = 0;
    m1_sel_reset(&lvfi.sel, 0);
    lvfi_read();
    lvfi_see(off / LVFI_ROW - 1, off / LVFI_ROW + LVFI_ROWS);
    lvfi_model();
}

static void lvfi_go(int off, int dir) {
    lvfi_level(off);
    lvl_again_slide(&lvfi.m, off, dir);
}

static void lvfi_down(const char *path) {
    if (lvfi.depth < LVFI_DEPTH) lvfi.off[lvfi.depth] = lvl_off();
    ++lvfi.depth;
    snprintf(lvfi.path, sizeof lvfi.path, "%s", path);
    lvfi_go(0, 1);
}

static void lvfi_enter(const lvfi_ent *e) {
    char path[STORAGE_PATH];
    if (lvfi_child(e, path)) lvfi_down(path);
}

static void lvfi_move_end(void);

static void lvfi_back(void) {
    char *s = strrchr(lvfi.path, '/');
    if (lvfi.moving && lvfi_root()) {
        lvfi_move_end();
        return;
    }
    if ((!lvfi.depth && !lvfi.moving) || !s) {
        lvh_back();
        return;
    }
    *s = 0;
    if (!lvfi.depth) { /* above where the page was opened: only while a target is chosen */
        lvfi_go(0, -1);
        return;
    }
    --lvfi.depth;
    lvfi_go(lvfi.depth < LVFI_DEPTH ? lvfi.off[lvfi.depth] : 0, -1);
}

/* The level again, with the item of that name in view. */
static void lvfi_show(void) {
    int off = lvl_off(), i, y;
    lvfi.again = 0;
    lvfi_read();
    for (i = 0; lvfi.show[0] && (unsigned)i < lvfi.n; ++i)
        if (!strcmp(lvfi_name(lvfi_at(i)), lvfi.show)) {
            y = i * LVFI_ROW;
            if (y < off || y > off + (LVFI_ROWS - 3) * LVFI_ROW) off = y;
            break;
        }
    lvfi_go(off, 0);
}

static void lvfi_select(int on) {
    lvfi.sel.can = lvfi_can;
    if (on && (!lvfi.n || !m1_sel_reset(&lvfi.sel, lvfi.n) || !lvfi.sel.nmark)) return;
    if (!on) m1_sel_reset(&lvfi.sel, 0);
    lvfi.selecting = on;
    lvfi_model();
    lvl_redraw();
}

/* The stock record of the sound file at path among its folder's (the caller destroys *list), or NULL. */
static void *lvfi_record(const char *path, void **list) {
    unsigned n = 0, i;
    *list = folders_pin_files(lvfi.path, &n);
    for (i = 0; *list && i < n; ++i)
        if (!strcmp(cc_str(deque_at(*list, i), REC_PATH), path)) return deque_at(*list, i);
    return (void *)0;
}

static int lvfi_start(int at, int how, void (*open)(void *queue, int idx, int cls)) {
    return so_play_own(lvfi.queue, at, how, open);
}

/* The folder's sound files in the order shown, from this one. Stock's own records: it reads their tags as they play. */
static void lvfi_play(const lvfi_ent *e) {
    char path[STORAGE_PATH];
    void *list, *queue;
    unsigned i, k, n = 0, next = 0;
    int at = -1;
    if (!lvfi_child(e, path)) return;
    list = folders_pin_files(lvfi.path, &n);
    queue = list ? _create_deque("stSongInfo") : (void *)0;
    if (queue) {
        deque_init(queue);
        for (i = 0; i < lvfi.n; ++i) {
            const lvfi_ent *x = lvfi_at((int)i);
            char full[STORAGE_PATH];
            if (x->dir || !storage_audio(lvfi_name(x)) || !lvfi_child(x, full)) continue;
            for (k = 0; k < n; ++k) { /* (both by name mostly: the next one is where the last was) */
                void *r = deque_at(list, (next + k) % n);
                if (strcmp(cc_str(r, REC_PATH), full)) continue;
                if (x == e) at = (int)deque_size(queue);
                _deque_push_back(queue, r);
                next = (next + k + 1) % n;
                break;
            }
        }
        lvfi.queue = queue;
        if (at >= 0 && !lvp_play(lvfi.win, (void *)0, -1, lvfi_start, at, SO_KEEP))
            lvfi_start(at, SO_KEEP, pod_start_player);
        lvfi.queue = (void *)0;
        deque_destroy(queue);
    }
    if (list) deque_destroy(list);
    if (at < 0) pod_toast(TR("Can't play"));
}

/* The UTF-16 text of b[0..n) as UTF-8 (a ripper's log has it), or NULL. */
static char *lvfi_wide(const unsigned char *b, unsigned n) {
    int be = b[0] == 0xfe;
    unsigned i, k = 0, c, d;
    char *o = calloc(n * 3 / 2 + 8, 1);
    for (i = 2; o && i + 1 < n; i += 2) {
        c = (unsigned)b[i + !be] << 8 | b[i + be];
        d = i + 3 < n ? (unsigned)b[i + 2 + !be] << 8 | b[i + 2 + be] : 0;
        if (c >= 0xd800 && c < 0xdc00 && d >= 0xdc00 && d < 0xe000)
            c = 0x10000 + ((c - 0xd800) << 10) + (d - 0xdc00), i += 2;
        else if (c >= 0xd800 && c < 0xe000)
            c = 0xfffd;
        if (!c) break;
        k += m1_utf8_put(o + k, c);
    }
    return o;
}

/* A text's first part, read as UTF-8, or UTF-16 with its mark. A file that does not say it is one is looked at first. */
static void lvfi_text(const lvfi_ent *e) {
    static const char more[] = "\n\xe2\x80\xa6";
    char path[STORAGE_PATH], name[256], *b, *w;
    const unsigned char *u;
    unsigned n = 0, at;
    int cut;
    void *f;
    if (!lvfi_child(e, path) || !(b = calloc(LVFI_TEXT_CAP + 8, 1))) return;
    if ((f = fopen(path, "rb"))) {
        n = fread(b, 1, LVFI_TEXT_CAP, f);
        fclose(f);
    }
    cut = n == LVFI_TEXT_CAP, u = (const unsigned char *)b;
    if (n >= 2 && ((u[0] == 0xff && u[1] == 0xfe) || (u[0] == 0xfe && u[1] == 0xff))) {
        w = lvfi_wide(u, n);
        free(b);
        if (!(b = w)) return;
        n = strlen(b);
    } else {
        for (at = 0; at < n && b[at]; ++at) {
        }
        if (at < n) {
            free(b);
            pod_toast(TR("Not a text file"));
            return;
        }
        if (cut) { /* before the character that may be split */
            for (at = n; at && ((unsigned char)b[at - 1] & 0xc0) == 0x80; --at) {
            }
            n = at ? at - 1 : 0;
        }
    }
    if (cut) memcpy(b + n, more, sizeof more);
    u = (const unsigned char *)b;
    at = u[0] == 0xef && u[1] == 0xbb && u[2] == 0xbf ? 3 : 0;
    snprintf(name, sizeof name, "%s", lvfi_name(e));
    if (b[at])
        lvtext_open(name, "", b + at, 1);
    else
        pod_toast(TR("Empty file"));
    free(b);
}

static int lvfv_open(const lvfi_ent *e, int picture);

static void lvfi_info(const lvfi_ent *e) {
    char path[STORAGE_PATH];
    void *list = (void *)0, *rec = (void *)0;
    if (!lvfi_child(e, path)) return;
    if (lvfi_kind(e) == LVFI_AUDIO) rec = lvfi_record(path, &list);
    if (!rec || lvsonginfo_open(rec)) lvfv_open(e, 0);
    if (list) deque_destroy(list);
}

static void lvfi_view(const lvfi_ent *e) {
    if (lvfi_kind(e) == LVFI_PICTURE)
        lvfv_open(e, 1);
    else
        lvfi_text(e);
}

/* 1: something has that path. 0: nothing. -1: the card does not say. */
static int lvfi_taken(const char *path) {
    if (!access(path, 0)) return 1;
    return *__errno_location() == 2 /* ENOENT */ ? 0 : -1;
}

/* Asked before every change. Without the card its mount point is a folder of the internal storage, and another card can have
 * the same paths: once it has gone or cannot be told, nothing more is done, whatever is in later. */
static int lvfd_goes(void) {
    if (!lvfd.lost && !storage_same(lvfd.card)) lvfd.lost = 1;
    return !lvfd.cancel && !lvfd.lost;
}

/* Delete lvfd.path (len bytes long). 1: it is gone. */
static int lvfd_rm(unsigned len, int dir, int depth) {
    char *ent;
    void *d;
    unsigned gone = 1;
    if (!dir) {
        if (!lvfd_goes()) return 0;
        ++lvfd.files;
        return !unlink(lvfd.path);
    }
    while (gone && lvfd_goes()) { /* again while some go: readdir may skip names meanwhile */
        gone = 0;
        if (depth > LVFI_DEPTH + 8 || !(d = opendir(lvfd.path))) break;
        while (!lvfd.cancel && !lvfd.lost && (ent = readdir(d)) != (char *)0) {
            const char *name = ent + 11;
            unsigned n = strlen(name), kb;
            int type = ent[10], sub = type == 4;
            if (!strcmp(name, ".") || !strcmp(name, "..") || len + n + 2 > sizeof lvfd.path) continue;
            lvfd.path[len] = '/';
            memcpy(lvfd.path + len + 1, name, n + 1);
            if (type || storage_stat(lvfd.path, &sub, &kb, (int *)0, 0)) gone += lvfd_rm(len + 1 + n, sub, depth + 1);
            lvfd.path[len] = 0;
        }
        closedir(d);
        if (lvfd_goes() && !rmdir(lvfd.path)) return 1;
    }
    return 0;
}

/* Each item under its new path. rename() replaces a file silently, so all the new names are looked for first: nothing moves
 * unless every one of them is known to be free. */
static void lvfd_mv(void) {
    unsigned at, n, from = strlen(lvfd.from);
    int pass;
    for (pass = 0; pass < 2; ++pass)
        for (at = 0; at < lvfd.len; at += n + 2) {
            char *old = lvfd.list + at + 1;
            int taken;
            n = strlen(old);
            if (!lvfd_goes()) return;
            if (strlen(lvfd.to) + n - from + 1 > sizeof lvfd.path) {
                lvfd.bad = 1;
                return;
            }
            snprintf(lvfd.path, sizeof lvfd.path, "%s%s", lvfd.to, old + from);
            taken = lvfi_taken(lvfd.path);
            if (!pass) {
                if (!taken) continue;
                lvfd.clash = taken > 0, lvfd.bad = taken < 0;
                return;
            }
            if (taken || rename(old, lvfd.path))
                lvfd.bad = 1;
            else
                lvfd.list[at] -= 'a' - 'A';
            ++lvfd.done, ++lvfd.files;
        }
}

static void *lvfd_main(void *unused) {
    unsigned at = 0;
    (void)unused;
    if (lvfd.move) lvfd_mv(), at = lvfd.len;
    while (at < lvfd.len && lvfd_goes()) {
        unsigned n = strlen(lvfd.list + at + 1);
        memcpy(lvfd.path, lvfd.list + at + 1, n + 1);
        if (lvfd_rm(n, lvfd.list[at] == 'd', 0))
            lvfd.list[at] -= 'a' - 'A';
        else
            lvfd.bad = 1;
        ++lvfd.done;
        at += n + 2;
    }
    __sync_synchronize();
    lvfd.fin = 1;
    return (void *)0;
}

/* The condition for the library's rows of an item: its own path, or what sorts between "<path>/" and "<path>0". */
static char *lvfd_cond(char *o, const char *path, int dir) {
    if (!dir) {
        memcpy(o, "fileurl=", 8), o += 8;
        return so_quoted(o, path);
    }
    memcpy(o, "(fileurl>=", 10), o += 10;
    o = so_quoted(o, path), o[-1] = '/', *o++ = '\'';
    memcpy(o, " and fileurl<", 13), o += 13;
    o = so_quoted(o, path), o[-1] = '0', *o++ = '\'';
    *o++ = ')';
    return o;
}

static int lvfd_drop(const char *cond) {
    static const char head[] = "delete from songtable where ";
    char *sql = calloc(sizeof head + strlen(cond), 1);
    int ok;
    if (!sql) return 0;
    memcpy(sql, head, sizeof head - 1);
    memcpy(sql + sizeof head - 1, cond, strlen(cond));
    ok = toolsUpdateDbTable(STOCK_DB_PATH, sql) == 1;
    free(sql);
    return ok;
}

/* The rows of every table that keeps a song's path: the library, the playlists, Favorites and stock's two histories. One call, so
 * that all follow or none (docs/modules/playlists.md, Reorder, has why it is a SAVEPOINT). A renamed file's own name follows. */
static int lvfd_follow(const char *cond) {
    static const char *const table[] = {"songtable", "playlist", "myfav", "recentplay", "oftenplay"};
    static const char open[] = "SAVEPOINT lvfi;", end[] = "RELEASE lvfi;";
    const char *from = strrchr(lvfd.from, '/') + 1, *to = strrchr(lvfd.to, '/') + 1;
    unsigned i, one = strlen(cond) + 4 * (strlen(lvfd.from) + strlen(lvfd.to)) + 256;
    int file = !strcmp(lvfd.list + 1, lvfd.from) && lvfd.list[0] == 'F', ok;
    char *sql = calloc(2 * one * (sizeof table / sizeof table[0]) + sizeof open + sizeof end, 1), *o = sql;
    if (!sql) return 0;
    memcpy(o, open, sizeof open - 1), o += sizeof open - 1;
    for (i = 0; i < sizeof table / sizeof table[0]; ++i) {
        if (file) {
            o += snprintf(o, 64, "update %s set filename=", table[i]);
            o = so_quoted(o, to);
            memcpy(o, " where filename=", 16), o += 16;
            o = so_quoted(o, from);
            o += snprintf(o, 8, " and ");
            memcpy(o, cond, strlen(cond)), o += strlen(cond);
            *o++ = ';';
        }
        o += snprintf(o, 64, "update %s set fileurl=", table[i]);
        o = so_quoted(o, lvfd.to);
        memcpy(o, "||substr(fileurl,length(", 24), o += 24;
        o = so_quoted(o, lvfd.from);
        memcpy(o, ")+1) where ", 11), o += 11;
        memcpy(o, cond, strlen(cond)), o += strlen(cond);
        *o++ = ';';
    }
    memcpy(o, end, sizeof end - 1);
    ok = toolsUpdateDbTable(STOCK_DB_PATH, sql) == 1;
    free(sql);
    return ok;
}

/* The library's rows of what is gone or has moved, a statement for some of them at a time. Stock's own delete drops a folder's
 * direct files alone. A folder that is still there keeps its rows: a library update drops those without a file. */
static int lvfd_library(void) {
    char *cond = calloc(LVFI_SQL, 1), *o = cond;
    unsigned at, n, k = 0;
    int did = 0, ok = cond != (char *)0;
    for (at = 0; cond && at < lvfd.len; at += n + 2) {
        char *path = lvfd.list + at + 1;
        int dir = lvfd.list[at] == 'd' || lvfd.list[at] == 'D';
        n = strlen(path);
        if ((dir || storage_audio(path)) && lvfd.list[at] < 'a') {
            if (k) memcpy(o, " or ", 4), o += 4;
            o = lvfd_cond(o, path, dir);
            *o = 0, ++k;
        }
        if (k && (k == LVFI_CLAUSES || o - cond > (int)(LVFI_SQL - 4 * STORAGE_PATH - 128) || at + n + 2 >= lvfd.len)) {
            if (lvfd.move ? lvfd_follow(cond) : lvfd_drop(cond))
                did = 1;
            else
                ok = 0;
            o = cond, k = 0;
        }
    }
    free(cond);
    if (did) *(volatile unsigned char *)DELETE_FLAG = 1; /* as batch_delete_file leaves it */
    return ok;
}

/* Where a path is after the move; 0: it has not moved. */
static int lvfd_new_path(const char *path, char *out, unsigned size) {
    unsigned at, n, from = strlen(lvfd.from);
    for (at = 0; at < lvfd.len; at += n + 2) {
        const char *old = lvfd.list + at + 1;
        n = strlen(old);
        if (lvfd.list[at] >= 'a' || !lvfi_in(path, old) || (path[n] && lvfd.list[at] == 'F')) continue;
        if (strlen(lvfd.to) + strlen(path) - from + 1 > size) return 0;
        snprintf(out, size, "%s%s", lvfd.to, path + from);
        return 1;
    }
    return 0;
}

/* The files have changed: everything that knows them. 0: the library did not take it. */
static int lvfd_changed(void) {
    int ok = lvfd_library();
    if (lvfd.move && storage_same(lvfd.card)) pins_moved(lvfd_new_path); /* (the pins are on the card) */
    fs_dirty();
    pn_files_changed();
    lvfolders_relisted();
    storage_rescan(lvfd.card);
    return ok;
}

static void lvfd_free(void) {
    free(lvfd.list);
    memset(&lvfd, 0, sizeof lvfd);
}

/* The thread has ended, or ends now. */
static int lvfd_end(void) {
    pthread_join(lvfd.thread, (void **)0);
    lvfd.run = 0;
    return lvfd.clash || lvfd_changed();
}

/* 1 when the track the player is on is in the list: hciplayer has the file open, and the queue would stop on it. */
static int lvfd_plays(const char *list, unsigned len) {
    void *rec = cc_playing();
    const char *now = rec ? cc_str(rec, REC_PATH) : "";
    unsigned at;
    for (at = 0; *now && at < len; at += strlen(list + at + 1) + 2)
        if (lvfi_in(now, list + at + 1)) return 1;
    return 0;
}

/* 1 when that card is no longer in, or cannot be told from another, and it was said. */
static int lvfi_no_card(unsigned card) {
    unsigned now = storage_card();
    if (storage_same(card)) return 0;
    pod_toast(TR(!now ? "msg_nottf" : now == STORAGE_UNSURE ? "Can't write to the card" : "The card was changed"));
    return 1;
}

static int lvfd_refused(void) {
    if (lvfi_no_card(lvfd.card)) return 1;
    if (!lvfd_plays(lvfd.list, lvfd.len)) return 0;
    pod_toast(TR("This file is playing"));
    return 1;
}

/* The marked rows, or that one, into lvfd.list. */
static int lvfd_take(int row, int *dirs) {
    char path[STORAGE_PATH];
    unsigned i, cap = 0;
    lvfd_free();
    lvfd.card = lvfi.card;
    *dirs = 0;
    for (i = row < 0 ? 0 : (unsigned)row; i < (row < 0 ? lvfi.n : (unsigned)row + 1); ++i) {
        const lvfi_ent *e = lvfi_at((int)i);
        unsigned n;
        if ((row < 0 && !m1_sel_is(&lvfi.sel, (int)i)) || !lvfi_can((void *)0, (int)i) || !lvfi_child(e, path))
            continue;
        n = strlen(path);
        if (lvfd.len + n + 2 > cap) {
            char *p = lvfi_grow(lvfd.list, lvfd.len, cap = cap * 2 + 2 * STORAGE_PATH);
            if (!p) {
                lvfd_free();
                return 0;
            }
            lvfd.list = p;
        }
        lvfd.list[lvfd.len] = e->dir ? 'd' : 'f';
        memcpy(lvfd.list + lvfd.len + 1, path, n + 1);
        lvfd.len += n + 2, *dirs |= e->dir, ++lvfd.all;
    }
    return lvfd.all;
}

static int lvfd_start(int move) {
    lvfd.move = move, lvfd.at = time_now_ms();
    lvfd.fin = lvfd.cancel = lvfd.done = lvfd.bad = lvfd.clash = lvfd.lost = 0, lvfd.files = 0;
    storage_rescan(lvfd.card); /* now: when the card is pulled halfway, its kept sizes are old and out of reach */
    if (pthread_create(&lvfd.thread, (const void *)0, lvfd_main, (void *)0)) return 0;
    return lvfd.run = 1;
}

static void lvfi_delete(int row) {
    int dirs, ok;
    if (!lvfd_take(row, &dirs)) return;
    if (!lvfd_refused()) {
        lvconfirm_labels(TR("Cancel"), TR("Delete"), 1);
        ok = pod_confirm(TR(dirs ? "Delete folder and everything in it?" : "msg_delfile"));
        if (ok && lvfi.win && m1_is_top(lvfi.win) && !lvfd_refused()) {
            if (lvfd_start(0)) return;
            pod_toast(TR("msg_delfilefailed"));
        }
    }
    lvfd_free();
}

/* 1 when one of them cannot have another place or name, and it was said why. */
static int lvfd_stays(void) {
    unsigned at;
    for (at = 0; at < lvfd.len; at += strlen(lvfd.list + at + 1) + 2)
        if (lvfi_fixed(lvfd.list + at + 1)) {
            pod_toast(TR("This folder can't be moved or renamed"));
            return 1;
        }
    return lvfd_refused();
}

static void lvfi_move(int row) {
    int dirs;
    if (!lvfd_take(row, &dirs)) return;
    if (lvfd_stays()) {
        lvfd_free();
        return;
    }
    snprintf(lvfd.from, sizeof lvfd.from, "%s", lvfi.path);
    snprintf(lvfi.was, sizeof lvfi.was, "%s", lvfi.path);
    memcpy(lvfi.was_off, lvfi.off, sizeof lvfi.off);
    lvfi.was_depth = lvfi.depth, lvfi.was_at = lvl_off();
    lvfi.moving = 1;
    lvfi_go(0, 0);
}

/* Back to the level the items were taken from. */
static void lvfi_move_end(void) {
    lvfd_free();
    lvfi.moving = 0;
    snprintf(lvfi.path, sizeof lvfi.path, "%s", lvfi.was);
    memcpy(lvfi.off, lvfi.was_off, sizeof lvfi.off);
    lvfi.depth = lvfi.was_depth;
    lvfi_go(lvfi.was_at, 0);
}

static void lvfi_move_here(void) {
    if (!strcmp(lvfi.path, lvfd.from) || lvfd_refused()) return;
    snprintf(lvfd.to, sizeof lvfd.to, "%s", lvfi.path);
    if (!lvfd_start(1)) pod_toast(TR("Can't move everything"));
}

/* A name the card's file system takes. */
static int lvfi_name_ok(const char *name, int dot) {
    unsigned i, n = strlen(name);
    if (!n || n > 255 || name[n - 1] == '.' || name[n - 1] == ' ' || (name[0] == '.' && !dot)) return 0;
    for (i = 0; i < n; ++i)
        if ((unsigned char)name[i] < 0x20 || strchr("\"*/:<>?\\|", name[i])) return 0;
    return 1;
}

static const char *lvfi_ext(const char *name) { /* with its dot; "" for none */
    const char *dot = strrchr(name, '.');
    return dot && dot != name ? dot : "";
}

/* Another case of the same name goes through a third one: the file system takes them for one name and keeps the old case. */
static int lvfi_rename_to(const char *from, const char *to) {
    static const char name[] = ".rename.tmp";
    char mid[STORAGE_PATH + sizeof name];
    if (cc_nocase(from, to)) return !rename(from, to);
    snprintf(mid, sizeof mid, "%s", from);
    memcpy(strrchr(mid, '/') + 1, name, sizeof name);
    if (lvfi_taken(mid) || rename(from, mid)) return 0;
    if (!rename(mid, to)) return 1;
    rename(mid, from);
    return 0;
}

/* The keyboard's answer; the page comes to the front after it. A file keeps its extension. */
static void lvfi_renamed(const char *name) {
    const char *old = lvfi.renaming, *base = strrchr(old, '/') + 1, *ext;
    int dir, ok, taken;
    unsigned kb, n = strlen(old);
    if (!lvfi.win || lvfd.run || lvfi.moving || lvfi_no_card(lvfi.asked) || !storage_stat(old, &dir, &kb, (int *)0, 0))
        return;
    ext = dir ? "" : lvfi_ext(base);
    lvfd_free();
    if (!(lvfd.list = calloc(n + 2, 1))) return;
    lvfd.list[0] = dir ? 'd' : 'f';
    memcpy(lvfd.list + 1, old, n + 1);
    lvfd.len = n + 2, lvfd.all = 1, lvfd.move = 1, lvfd.card = lvfi.asked;
    snprintf(lvfi.show, sizeof lvfi.show, "%s%s", name, ext);
    snprintf(lvfd.from, sizeof lvfd.from, "%s", old);
    ok = strlen(name) + strlen(ext) < 256 && lvfi_name_ok(lvfi.show, base[0] == '.') &&
         (unsigned)(base - old) + strlen(lvfi.show) < sizeof lvfd.to;
    if (ok) {
        memcpy(lvfd.to, old, (unsigned)(base - old));
        memcpy(lvfd.to + (base - old), lvfi.show, strlen(lvfi.show) + 1);
    }
    if (!ok)
        pod_toast(TR("This name can't be used"));
    else if (!strcmp(lvfd.to, old) || lvfd_refused()) {
    } else if (cc_nocase(old, lvfd.to) && (taken = lvfi_taken(lvfd.to)))
        pod_toast(TR(taken > 0 ? "Name already in use" : "Can't write to the card"));
    else if (!lvfi_rename_to(old, lvfd.to))
        pod_toast(TR("Can't write to the card"));
    else {
        lvfd.list[0] -= 'a' - 'A';
        if (!lvfd_changed()) pod_toast(TR("Update the library to find the songs again"));
        lvfi.again = 1;
    }
    lvfd_free();
}

static void lvfi_rename(int row) {
    char name[256];
    const lvfi_ent *e = lvfi_at(row);
    int dirs, ok;
    unsigned ext, n;
    if (!e || !lvfd_take(row, &dirs)) return;
    ok = !lvfd_stays();
    lvfd_free();
    if (!ok || !lvfi_child(e, lvfi.renaming)) return;
    n = strlen(lvfi_name(e)), ext = e->dir ? 0 : strlen(lvfi_ext(lvfi_name(e)));
    if (n > KB_MAX_LONG) {
        pod_toast(TR("This name can't be used"));
        return;
    }
    memcpy(name, lvfi_name(e), n - ext);
    name[n - ext] = 0;
    lvfi.asked = lvfi.card;
    lvkb_prompt_open(TR("Rename"), TR("Name"), name, TR("Done"), (int)(KB_MAX_LONG - ext), lvfi_renamed);
}

static void lvfi_foldered(const char *name) {
    char path[STORAGE_PATH];
    if (!lvfi.win || lvfd.run || lvfi_no_card(lvfi.asked)) return;
    if (!lvfi_name_ok(name, 0) || strlen(lvfi.path) + strlen(name) + 2 > sizeof path) {
        pod_toast(TR("This name can't be used"));
        return;
    }
    snprintf(path, sizeof path, "%s/%s", lvfi.path, name);
    if (lvfi_taken(path) > 0)
        pod_toast(TR("Name already in use"));
    else if (mkdir(path, 0755))
        pod_toast(TR("Can't write to the card"));
    else {
        snprintf(lvfi.show, sizeof lvfi.show, "%s", name);
        lvfi.again = 1;
        storage_rescan(lvfi.asked);
    }
}

static void lvfi_folder(void) {
    lvfi.asked = lvfi.card;
    lvkb_prompt_open(TR("New Folder"), TR("Name"), (const char *)0, TR("Done"), KB_MAX_LONG, lvfi_foldered);
}

/* A move is over. A name that is there already stopped it before anything moved: another folder can be taken. */
static void lvfd_moved(int known) {
    int bad = lvfd.bad || lvfd.done < lvfd.all, clash = lvfd.clash;
    if (clash) {
        lvfi_model();
        lvl_redraw();
    } else
        lvfi_move_end();
    pod_toast(TR(clash    ? "Name already in use"
                 : bad    ? "Can't move everything"
                 : !known ? "Update the library to find the songs again"
                          : "Moved"));
}

/* While it runs: the modal, once it takes a while. Then the level is read again where it stood. */
static int lvfd_work(void) {
    if (!lvfd.run) return 0;
    if (lvfd.fin) {
        int off = lvl_off(), known = lvfd_end(), bad = lvfd.bad || lvfd.done < lvfd.all;
        memset(&lvfi.modal, 0, sizeof lvfi.modal);
        if (lvfi.moving) {
            lvfd_moved(known);
            return 1;
        }
        lvfd_free();
        lvfi_go(off, 0);
        pod_toast(TR(bad      ? "msg_delfilefailed"
                     : !known ? "Update the library to remove the songs"
                              : "msg_delfilesuccess"));
        return 1;
    }
    if ((int)(time_now_ms() - lvfd.at) < LVFI_MODAL_MS) return 1;
    lvfd.at = time_now_ms();
    pc_fmt(lvfi.modal_n, sizeof lvfi.modal_n, TR("%d files"), lvfd.files);
    lvfi.modal.title = TR(lvfd.move ? "Moving…" : "Deleting…"), lvfi.modal.sub = "";
    lvfi.modal.count = lvfd.cancel ? TR("Cancelling…") : lvfi.modal_n;
    lvfi.modal.cancel = TR("Cancel"), lvfi.modal.cancelling = lvfd.cancel;
    lvfi.modal.pct = lvfd.done * 1000 / lvfd.all;
    lvfi_model();
    lvl_redraw();
    return 1;
}

/* The menus. */
static void lvfi_card(void) {
    static const char *const word[LVFI_SORTS] = {"Name", "Date Modified", "Size"};
    static const char *const way[LVFI_SORTS][2] = {
        {"A–Z", "Z–A"}, {"Newest First", "Oldest First"}, {"Largest First", "Smallest First"}};
    lvl_choice c[LVFI_SORTS + 3];
    int n = 0, i, sorts = lvfi.n <= LVFI_STATS ? LVFI_SORTS : 1;
    memset(c, 0, sizeof c);
    if (lvfi.n && !lvfi_locked(lvfi.path))
        c[n++] = (lvl_choice)LVS_CHOICE("Select", "pod_ic_vsselect", LVFI_SELECT, 0, 0);
    if (m1_card_mounted() && !lvfi_locked(lvfi.path))
        c[n++] = (lvl_choice)LVS_CHOICE("New Folder", "pod_ic_vsfolder", LVFI_FOLDER, 0, 0);
    for (i = 0; i < sorts; ++i, ++n) {
        int on = sorts == 1 || i == lvfi_set.sort;
        c[n].label = TR(word[i]), c[n].id = (short)i;
        c[n].tick = (unsigned char)(1 + on), c[n].hair = !i && n;
        if (on) c[n].sub = TR(way[i][lvfi_set.rev && i == lvfi_set.sort]);
    }
    c[n].label = TR("Show Hidden Files"), c[n].id = LVFI_HIDDEN;
    c[n].tick = (unsigned char)(1 + lvfi_set.hidden), c[n].hair = 1;
    lvm_card(c, n + 1, LVL_PICK);
}

static void lvfi_sheet(int row) {
    lvfi_ent *e = lvfi_at(row);
    lvl_choice c[5];
    int n = 0, kind;
    if (!e) return;
    if (!e->stat) lvfi_look_at(e);
    kind = lvfi_kind(e);
    if (!lvfi_child(e, lvfi.held)) return;
    snprintf(lvfi.sh_title, sizeof lvfi.sh_title, "%s", lvfi_name(e));
    lvfi_sub(e, lvfi.sh_sub, sizeof lvfi.sh_sub);
    if (kind == LVFI_AUDIO)
        c[n++] = (lvl_choice)LVS_CHOICE("Play", "rm_ic_pplay", LVFI_PLAY, 0, 0);
    else if (kind == LVFI_PICTURE || kind == LVFI_TEXT)
        c[n++] = (lvl_choice)LVS_CHOICE("View", "pod_ic_sh_view", LVFI_VIEW, 0, 0);
    else if (kind == LVFI_FILE)
        c[n++] = (lvl_choice)LVS_CHOICE("View as Text", "pod_ic_sh_view", LVFI_VIEW, 0, 0);
    c[n++] = (lvl_choice)LVS_CHOICE("Get Info", "rm_ic_info", LVFI_INFO, 0, 0);
    if (lvfi_can((void *)0, row)) {
        c[n++] = (lvl_choice)LVS_CHOICE("Move", "pod_ic_sh_move", LVFI_MOVE, 0, 0);
        c[n++] = (lvl_choice)LVS_CHOICE("Rename", "pod_ic_sh_rename", LVFI_RENAME, 0, 0);
        c[n] = (lvl_choice)LVS_CHOICE("Delete", "pod_ic_trash_red", LVFI_DELETE, 0, 1);
        c[n++].red = 1;
    }
    lvm_head(lvfi.sh_title, lvfi.sh_sub, (const unsigned *)0, 0);
    lvm_sheet_held(c, n, LVL_PICK);
}

static void lvfi_resort(int id) {
    if (id == LVFI_HIDDEN)
        lvfi_set.hidden ^= 1;
    else if (id == lvfi_set.sort)
        lvfi_set.rev ^= 1;
    else
        lvfi_set.sort = (unsigned char)id, lvfi_set.rev = 0;
    lvfi_go(0, 0);
}

/* The sheet's item where it is now; -1: no longer in the level. */
static int lvfi_held(void) {
    char path[STORAGE_PATH];
    int i;
    for (i = 0; (unsigned)i < lvfi.n; ++i)
        if (lvfi_child(lvfi_at(i), path) && !strcmp(path, lvfi.held)) return i;
    return -1;
}

static void lvfi_pick(int id) {
    int row = id > LVFI_HIDDEN ? lvfi_held() : -1;
    const lvfi_ent *e = lvfi_at(row);
    if (id < 0) return;
    if (id == LVFI_SELECT)
        lvfi_select(1);
    else if (id == LVFI_FOLDER)
        lvfi_folder();
    else if (id <= LVFI_HIDDEN)
        lvfi_resort(id);
    else if (e && id == LVFI_PLAY)
        lvfi_play(e);
    else if (e && id == LVFI_VIEW)
        lvfi_view(e);
    else if (e && id == LVFI_INFO)
        lvfi_info(e);
    else if (e && id == LVFI_MOVE)
        lvfi_move(row);
    else if (e && id == LVFI_RENAME)
        lvfi_rename(row);
    else if (e && id == LVFI_DELETE)
        lvfi_delete(row);
}

static void lvfi_open(int row) {
    const lvfi_ent *e = lvfi_at(row);
    if (!e) return;
    switch (lvfi_kind(e)) {
    case LVFI_DIR:
        lvfi_enter(e);
        break;
    case LVFI_AUDIO:
        lvfi_play(e);
        break;
    case LVFI_FILE:
        lvfi_sheet(row);
        break;
    default:
        lvfi_view(e);
        break;
    }
}

/* Another card is in than the one the level was read from, or none: what was marked, asked or about to move is dropped, and the
 * level is read again. */
static int lvfi_swapped(void) {
    if (storage_card() == lvfi.card) return 0;
    if (lvm_up()) lvm_close();
    lvfi.held[0] = 0, lvfi.again = 0;
    if (lvfi.moving)
        lvfi_move_end();
    else {
        lvfd_free();
        lvfi_go(0, 0);
    }
    return 1;
}

static void lvfi_act(int what, int arg) {
    if (lvfd.run) {
        if (what == LVL_MODAL_CANCEL) lvfd.cancel = 1;
        return;
    }
    if (what != LVFI_BACK && what != LVL_PLAYER && lvfi_swapped())
        return; /* (the row or the word was the old card's) */
    switch (what) {
    case LVFI_BACK:
        lvfi_back();
        break;
    case LVL_PLAYER:
        lvs_player(lvfi.win, -1);
        break;
    case LVL_MORE:
        if (!lvfi.moving) lvfi_card();
        break;
    case LVL_OPEN:
        lvfi_open(arg);
        break;
    case LVL_HOLD:
        if (!lvfi.moving) lvfi_sheet(arg);
        break;
    case LVL_PICK:
        lvfi_pick(arg);
        break;
    case LVL_MARK:
        if (lvfi.selecting && m1_sel_toggle(&lvfi.sel, arg)) lvfi_model(), lvl_redraw();
        break;
    case LVL_SELALL:
        if (lvfi.moving)
            lvfi_folder();
        else if (lvfi.selecting)
            m1_sel_toggle_all(&lvfi.sel), lvfi_model(), lvl_redraw();
        break;
    case LVL_SELEND:
        if (lvfi.selecting) lvfi_select(0);
        break;
    case LVL_BAR:
        if (lvfi.moving)
            arg ? lvfi_move_here() : lvfi_move_end();
        else if (lvfi.selecting && lvfi.sel.nsel)
            arg ? lvfi_delete(-1) : lvfi_move(-1);
        break;
    default:
        lvp_act(what, arg);
        break;
    }
}

/* A new walk: the folders' sizes, and the order when it goes by them. */
static void lvfi_sized(void) {
    unsigned i;
    for (i = 0; i < lvfi.n; ++i)
        if (lvfi.ent[i].dir && lvfi.ent[i].stat) lvfi_look_at(&lvfi.ent[i]);
    lvfi.unsorted = lvfi_set.sort == LVFI_SIZE;
    lvl_redraw();
}

static int lvfi_work(void) {
    int did, first, last, i;
    unsigned wave = 0;
    if (lvs_layers(&did)) return did;
    if (lvfd_work()) return 1;
    if ((int)(time_now_ms() - lvfi.card_at) >= 0) {
        lvfi.card_at = time_now_ms() + LVFI_LOOK_MS;
        if (lvfi_swapped()) return 1;
    }
    if (lvfi.again) {
        lvfi_show();
        return 1;
    }
    if (storage_poll()) {
        lvfi_sized();
        return 1;
    }
    /* A marked row, or one under a finger or a sheet, stays where it is. */
    if (lvfi.unsorted && !lvfi.selecting && !lvm_up() && !lvu_busy()) {
        lvfi.unsorted = 0;
        lvfi_order(), lvl_redraw();
        return 1;
    }
    if (lvl_window(&first, &last) > LVL_FAST) return 0;
    if (lvfi_see(first, last)) {
        lvl_redraw();
        return 1;
    }
    if ((int)(time_now_ms() - lvfi.look) < 0) return 0;
    lvfi.look = time_now_ms() + LVFI_LOOK_MS;
    for (i = first < 0 ? 0 : first; i <= last && (unsigned)i < lvfi.n; ++i)
        if (lvfi_playing(lvfi_at(i))) wave = (unsigned)i + 1;
    if (wave != lvfi.wave) lvfi.wave = wave, lvl_redraw();
    return 0;
}

static void lvfi_front(void) {
    unsigned kb;
    int dir, mtime = 0;
    fs_check();
    if (lvs_layers_front() || lvfd.run || lvfi_swapped()) return;
    storage_stat(lvfi.path, &dir, &kb, &mtime, 0);
    if (mtime != lvfi.mtime)
        lvfi_go(lvl_off(), 0);
    else
        lvfi_sized(); /* Get Info may have taken the end of a walk */
}

static lvh_park_mode lvfi_park(void) {
    return lvfd.run                                      ? LVH_PARK_BLOCKED
           : lvfi.depth || lvfi.selecting || lvfi.moving ? LVH_PARK_INTERNAL
                                                         : LVH_PARK_READY;
}

static void lvfi_suspend(void) { lvfi.keep = lvl_off(); }
static void lvfi_wake(void) { lvl_give(&lvfi.m, lvfi.keep); }

static int lvfi_log(char *line, unsigned size, int part) {
    if (!part) return lvp_log(line, size);
    return lvu_gestures(line, size, part - 1);
}

static void lvfi_end(void) {
    if (lvfd.run) {
        lvfd.cancel = 1;
        lvfd_end();
    }
    lvfd_free();
    lvt_end(lvfi.win);
    m1_sel_free(&lvfi.sel);
    lvfi_free();
    storage_close();
    memset(&lvfi, 0, sizeof lvfi);
}

static const char *lvfi_want __attribute__((section(".scratch")));

static int lvfi_begin(void *win) {
    memset(&lvfi, 0, sizeof lvfi);
    lvfi.win = win;
    snprintf(lvfi.path, sizeof lvfi.path, "%s", lvfi_want ? lvfi_want : STORAGE_ROOT);
    storage_open();
    lvfi_level(0);
    lvl_give(&lvfi.m, 0);
    return 0;
}

int lvfiles_open(const char *path) {
    static const lvh_page page = {
        .name = "LVGL Files",
        .view = &lvl_view,
        .begin = lvfi_begin,
        .act = lvfi_act,
        .work = lvfi_work,
        .front = lvfi_front,
        .leave = lvs_leave,
        .log = lvfi_log,
        .end = lvfi_end,
        .dark = lvp_dark,
        .park = lvfi_park,
        .suspend = lvfi_suspend,
        .wake = lvfi_wake,
        .player = 1,
    };
    int r;
    lvfi_want = path;
    r = lvh_open(&page);
    lvfi_want = (const char *)0;
    return r;
}

/* One file or folder: its picture, or Get Info. */
static struct {
    void *win;
    lvc_model m;
    int off, dir, known;
    lvc_picture_data pic;
    unsigned *px;
    char path[STORAGE_PATH], place[STORAGE_PATH], name[256], size[32], items[40], when[48], note[96];
} lvfv __attribute__((section(".scratch")));

static struct {
    const lvfi_ent *e;
    int picture;
} lvfv_want __attribute__((section(".scratch")));

static void lvfv_picture(int i, lvc_item *out) {
    if (i) {
        out->kind = LVC_NOTE, out->flags = LVC_F_CENTER, out->title = lvfv.note;
        return;
    }
    out->kind = LVC_CUSTOM, out->tail = LVC_CUST_PICTURE, out->flags = LVC_F_NOTAP;
    out->max_v = lvfv.pic.h + 8, out->extra = &lvfv.pic;
}

static void lvfv_info(int i, lvc_item *out) {
    if (i >= 3 && !lvfv.dir) ++i; /* (a file has no Items) */
    out->flags = LVC_F_NOTAP;
    out->kind = LVC_ROW, out->tail = LVC_TAIL_INFO;
    if (i == 0)
        out->kind = LVC_TEXT, out->tail = 0, out->flags |= LVC_F_CARD, out->sub = lvfv.name;
    else if (i == 1)
        out->kind = LVC_GAP;
    else if (i == 2)
        out->title = TR("Size"), out->value = lvfv.size;
    else if (i == 3)
        out->title = TR("Items"), out->value = lvfv.items;
    else if (i == 4)
        out->title = TR("Modified"), out->value = lvfv.when;
    else if (i == 5)
        out->kind = LVC_HDR, out->title = TR("player_location");
    else
        out->kind = LVC_TEXT, out->tail = 0, out->flags |= LVC_F_CARD, out->sub = lvfv.place;
}

/* A folder's size comes with the walk. */
static void lvfv_size(unsigned kb) {
    unsigned items = 0;
    lvfv.known = !lvfv.dir || storage_dir(lvfv.path, &kb, &items);
    if (lvfv.known)
        storage_size(lvfv.size, sizeof lvfv.size, kb);
    else
        snprintf(lvfv.size, sizeof lvfv.size, "%s", storage_busy() ? TR("Calculating…") : "\xe2\x80\x93");
    if (lvfv.known)
        pc_fmt(lvfv.items, sizeof lvfv.items, "%d", items);
    else
        snprintf(lvfv.items, sizeof lvfv.items, "\xe2\x80\x93");
}

static int lvfv_decode(void) {
    char url[STORAGE_PATH + 8], size[32];
    unsigned w = 0, h = 0, sof, side;
    cc_picture_t pic;
    if (!pc_pic_info(lvfv.path, &w, &h, &sof) || !w || !h) return 0;
    snprintf(url, sizeof url, "file://%s", lvfv.path);
    side = w > h ? w : h;
    if (side > LVU_W) side = LVU_W;
    memset(&pic, 0, sizeof pic);
    if (!cc_decode_cover(lvfv.win, url, 0, (unsigned *)0, side, &pic) || !pic.pixels) return 0;
    lvfv.px = pic.pixels;
    lvfv.pic.px = pic.pixels, lvfv.pic.w = (int)pic.w, lvfv.pic.h = (int)pic.h;
    snprintf(size, sizeof size, "%s", lvfv.size);
    snprintf(lvfv.note, sizeof lvfv.note, "%d \xc3\x97 %d \xc2\xb7 %s", (int)w, (int)h, size);
    return 1;
}

static int lvfv_begin(void *win) {
    const lvfi_ent *e = lvfv_want.e;
    memset(&lvfv, 0, sizeof lvfv);
    lvfv.win = win;
    if (!e || !lvfi_child(e, lvfv.path)) return -1;
    snprintf(lvfv.name, sizeof lvfv.name, "%s", lvfi_name(e));
    songinfo_place(lvfv.place, sizeof lvfv.place, lvfv.path);
    lvfv.dir = e->dir;
    if (e->mtime) pc_when((unsigned)e->mtime, (unsigned)time((long *)0), lvfv.when, sizeof lvfv.when);
    lvfv_size(e->kb);
    if (lvfv_want.picture && !lvfv_decode()) return -1;
    lvc_extra_init();
    lvfv.m.title = lvfv_want.picture ? lvfv.name : TR("Get Info");
    lvfv.m.right_kind = 1, lvfv.m.rev = 1;
    lvfv.m.count = lvfv_want.picture ? 2 : 6 + lvfv.dir;
    lvfv.m.item = lvfv_want.picture ? lvfv_picture : lvfv_info;
    lvc_give(&lvfv.m, 0);
    return 0;
}

static void lvfv_act(int what, int arg) {
    if (lvp_act(what, arg)) return;
    if (what == LVU_BACK || what == LVC_BACK || what == LVC_BACK_POP)
        lvh_back();
    else if (what == LVC_RIGHT && !lvh_player())
        m1_open_now_playing();
}

static int lvfv_work(void) {
    if (lvp_on()) return lvp_work();
    if (lvfv.known || !storage_poll()) return 0;
    lvfv_size(0);
    ++lvfv.m.rev;
    lvc_redraw();
    return 1;
}

static void lvfv_front(void) { lvp_front(); }
static void lvfv_suspend(void) { lvfv.off = lvc_off(); }

static void lvfv_wake(void) {
    lvc_extra_init();
    lvc_give(&lvfv.m, lvfv.off);
}

static void lvfv_end(void) {
    lvp_drop();
    free(lvfv.px), lvfv.px = (unsigned *)0;
    lvfv.win = (void *)0;
}

static int lvfv_open(const lvfi_ent *e, int picture) {
    static const lvh_page page = {
        .name = "file",
        .view = &lvc_view,
        .begin = lvfv_begin,
        .act = lvfv_act,
        .work = lvfv_work,
        .front = lvfv_front,
        .end = lvfv_end,
        .dark = lvp_dark,
        .suspend = lvfv_suspend,
        .wake = lvfv_wake,
        .player = 1,
    };
    char path[STORAGE_PATH];
    if (picture && (!lvfi_child(e, path) || !pc_cover_ok(path))) {
        pod_toast(TR("This picture can't be shown"));
        return -1;
    }
    lvfv_want.e = e, lvfv_want.picture = picture;
    return lvh_open(&page);
}
