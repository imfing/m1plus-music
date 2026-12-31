/* Settings > General > Storage, stock side: the card's room, what fills it (patch/storage.c) and the way into Files
 * (docs/modules/storage.md). Drawn by patch/lvgl/lvcard.c and lvcard_extra.c. */
#include "offsets.inc"
#include "stock.h"
#include "common.h"
#include "home.h"
#include "i18n.h"
#include "entries.h"
#include "podcasts.h"
#include "lvhost.h"
#include "lvextra_pages.h"
#include "storage.h"

#define LVSTO_SEEN_MS 500 /* how often the count of a walk is shown */
#define LVSTO_FILES (-1) /* a row's kind: Browse Files */
#define LVSTO_WAIT (-2)
#define LVSTO_CARD (-3)
#define LVSTO_GAP (-4)
#define LVSTO_FAILED (-5)

static struct {
    void *win;
    lvc_model m;
    int off, card;
    storage_sum s;
    lvc_storage_data head;
    char total[24], left[48], used[48], seen[40], size[STO_KINDS][24];
    signed char row[STO_KINDS + 4]; /* STO_* or LVSTO_* */
    unsigned next;
} lvsto __attribute__((section(".scratch")));

static const char *const lvsto_kind[STO_KINDS] = {"Music", "Podcasts", "Audiobooks", "Subsonic", "Other"};
static const char *const lvsto_dir[STO_KINDS] = {"Music", "Podcasts", "Audiobooks", "Subsonic", ""};

static void lvsto_seen(void) { pc_fmt(lvsto.seen, sizeof lvsto.seen, TR("%d files"), storage_seen()); }

static void lvsto_refresh(void) {
    storage_sum *s = &lvsto.s;
    char size[24];
    int n = 0, k;
    lvsto.card = storage_sum_get(s);
    if (lvsto.card) {
        storage_size(lvsto.total, sizeof lvsto.total, s->total_kb);
        storage_size(size, sizeof size, s->free_kb);
        snprintf(lvsto.left, sizeof lvsto.left, TR("%s free"), size);
        storage_size(size, sizeof size, s->total_kb - s->free_kb);
        snprintf(lvsto.used, sizeof lvsto.used, TR("%s used"), size);
        lvsto.head.name = TR("microSD Card"), lvsto.head.total = lvsto.total;
        lvsto.head.left = lvsto.left, lvsto.head.used = lvsto.used;
        lvsto.head.total_kb = s->total_kb, lvsto.head.parts = s->known;
        lvsto.head.kb[0] = s->total_kb - s->free_kb;
        lvsto.row[n++] = LVSTO_CARD;
        for (k = 0; k < STO_KINDS && s->known; ++k) {
            lvsto.head.kb[k] = s->kb[k];
            if (!s->kb[k]) continue;
            storage_size(lvsto.size[k], sizeof lvsto.size[k], s->kb[k]);
            lvsto.row[n++] = (signed char)k;
        }
        if (!s->known || s->failed) lvsto.row[n++] = storage_busy() ? LVSTO_WAIT : LVSTO_FAILED, lvsto_seen();
        lvsto.row[n++] = LVSTO_GAP, lvsto.row[n++] = LVSTO_FILES;
    }
    lvsto.m.count = lvsto.card ? n : 1;
    ++lvsto.m.rev;
}

static void lvsto_item(int i, lvc_item *out) {
    int k;
    if (!lvsto.card) {
        out->kind = LVC_NOTE, out->flags = LVC_F_CENTER, out->title = TR("msg_nottf");
        return;
    }
    k = lvsto.row[i];
    if (k == LVSTO_CARD) {
        out->kind = LVC_CUSTOM, out->tail = LVC_CUST_STORAGE, out->flags = LVC_F_CARD | LVC_F_NOTAP | LVC_F_NOSEP;
        out->max_v = LVC_STORAGE_H, out->extra = &lvsto.head;
    } else if (k == LVSTO_GAP) {
        out->kind = LVC_GAP;
    } else if (k == LVSTO_WAIT) {
        out->kind = LVC_ROW, out->tail = LVC_TAIL_SPINNER, out->flags = LVC_F_NOTAP;
        out->title = TR("Calculating…"), out->sub = lvsto.seen;
    } else if (k == LVSTO_FAILED) {
        out->kind = LVC_ROW, out->title = TR("Can't read the card"), out->sub = TR("Tap to Retry");
    } else if (k == LVSTO_FILES) {
        out->kind = LVC_ROW, out->tail = LVC_TAIL_CHEVRON;
        out->title = TR("Browse Files"), out->glyph = "pod_ci_folder";
    } else {
        out->kind = LVC_ROW, out->tail = LVC_TAIL_VALUE, out->flags = LVC_F_SWATCH, out->step = 1;
        out->swatch_rgb = lvc_storage_rgb(k), out->title = TR(lvsto_kind[k]), out->value = lvsto.size[k];
    }
}

/* A kind's own folder, or the card's top where it has none. Its name as the card has it: "/Music" opens "/music" too, but
 * the library tells them apart, and the paths of a move or a rename start with this one. */
static void lvsto_browse(int kind) {
    char path[40] = STORAGE_ROOT, *ent;
    const unsigned root = sizeof STORAGE_ROOT - 1;
    void *d = kind >= 0 && *lvsto_dir[kind] ? opendir(STORAGE_ROOT) : (void *)0;
    while (d && !path[root] && (ent = readdir(d)) != (char *)0) {
        unsigned kb;
        int dir;
        if (cc_nocase(ent + 11, lvsto_dir[kind])) continue; /* struct dirent: d_name at 11 */
        snprintf(path + root, sizeof path - root, "/%s", ent + 11);
        if (!storage_stat(path, &dir, &kb, (int *)0, 0) || !dir) path[root] = 0;
    }
    if (d) closedir(d);
    lvfiles_open(path);
}

static int lvsto_begin(void *win) {
    memset(&lvsto, 0, sizeof lvsto);
    lvsto.win = win;
    lvsto.m.title = TR("Storage"), lvsto.m.right_kind = 1, lvsto.m.item = lvsto_item;
    lvc_extra_init();
    storage_open();
    lvsto_refresh();
    lvc_give(&lvsto.m, 0);
    return 0;
}

static void lvsto_act(int what, int arg) {
    if (lvp_act(what, arg)) return;
    if (what == LVU_BACK || what == LVC_BACK || what == LVC_BACK_POP)
        lvh_back();
    else if (what == LVC_RIGHT) {
        if (!lvh_player()) m1_open_now_playing();
    } else if (what == LVC_TAP && lvsto.card && arg >= 0 && arg < lvsto.m.count) {
        if (lvsto.row[arg] == LVSTO_FAILED) {
            storage_retry();
            lvsto_refresh();
            lvc_redraw();
        } else if (lvsto.row[arg] >= LVSTO_FILES)
            lvsto_browse(lvsto.row[arg]);
    }
}

static int lvsto_work(void) {
    unsigned now = time_now_ms();
    if (lvp_on()) return lvp_work();
    if (!storage_poll()) {
        if ((int)(now - lvsto.next) < 0) return 0;
        lvsto.next = now + LVSTO_SEEN_MS;
        if (!lvsto.card || (lvsto.s.known && !lvsto.s.failed)) return 0;
        lvsto_seen();
        lvc_redraw();
        return 0;
    }
    lvsto_refresh();
    lvc_redraw();
    return 1;
}

static void lvsto_front(void) {
    if (lvp_front()) return;
    lvsto_refresh();
    lvc_redraw();
}

static void lvsto_suspend(void) { lvsto.off = lvc_off(); }

static void lvsto_wake(void) {
    lvc_extra_init();
    lvc_give(&lvsto.m, lvsto.off);
}

static void lvsto_end(void) {
    lvp_drop();
    storage_close();
    lvsto.win = (void *)0;
}

int lvstorage_open(void) {
    static const lvh_page page = {
        .name = "storage",
        .view = &lvc_view,
        .begin = lvsto_begin,
        .act = lvsto_act,
        .work = lvsto_work,
        .front = lvsto_front,
        .end = lvsto_end,
        .dark = lvp_dark,
        .suspend = lvsto_suspend,
        .wake = lvsto_wake,
        .player = 1,
    };
    return lvh_open(&page);
}
