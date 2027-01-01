/* What the pages with a list drawn by LVGL share on the stock side (docs/modules/lvgl.md).
 */
#include "offsets.inc"
#include "stock.h"
#include "home.h"
#include "i18n.h"
#include "common.h"
#include "entries.h"
#include "covercache.h"
#include "grid.h"
#include "lvlists.h"

#define LVS_BUILD_MS 500
#define LVS_SCAN 64 /* files stat'ed a tick */
#define LVS_BURST_MS 12u /* stationary visible-tile decode budget per tick */
#define LVS_BURST_MAX 6 /* cap per tick when stationary */

enum { LVS_IDLE, LVS_SCANNING, LVS_BUILDING, LVS_DONE };

/* The pictures: a tile per item near the view, squared and rounded once. */
static unsigned *lvs_tile(const lvs_t *t, int i) { return t->tex + i * t->side * t->side; }

void lvs_round(const lvs_t *t, unsigned *px) {
    const unsigned char *tab;
    int k, x, y, s = t->side, r = t->radius;
    if (r <= 0 || !(tab = m1_corner_tab((unsigned)r))) return;
    for (k = 0; k < 4; ++k)
        for (y = 0; y < r; ++y)
            for (x = 0; x < r; ++x) {
                unsigned *p = px + (k & 2 ? s - 1 - y : y) * s + (k & 1 ? s - 1 - x : x), a = 255u - tab[y * r + x];
                if (t->fade) /* a pressed row's fill shows behind its cover */
                    *p = (*p & 0xffffff) | a << 24;
                else
                    *p = 0xff000000u | (*p & 255) * a / 255 | ((*p >> 8 & 255) * a / 255) << 8 |
                         ((*p >> 16 & 255) * a / 255) << 16;
            }
}

static void lvs_retry_state(lvs_t *t, int state) {
    char url[80];
    const char *file;
    int i;
    for (i = 0; t->tex && i < t->n; ++i) {
        unsigned *px = lvs_tile(t, i);
        int item = t->slot[i] - 1;
        int made;
        if (item < 0 || item >= t->count || t->art[i] != state) continue;
        file = t->make ? (const char *)0 : t->file(item, url);
        made = t->make ? t->make(item, px) : file && cc_decode(t->win, file, 1, (unsigned)t->side, 1, px);
        if (made == LVS_PENDING) {
            if (state != LVL_ART_PENDING) {
                t->art[i] = LVL_ART_PENDING;
                lvl_cover_ready(item);
            }
            continue;
        }
        if (made < 0 || (!made && state == LVL_ART_NONE)) continue;
        if (made) lvs_round(t, px);
        t->art[i] = made ? LVL_ART_YES : LVL_ART_NONE;
        lvl_cover_ready(item);
    }
}

void lvs_retry(lvs_t *t) { lvs_retry_state(t, LVL_ART_NONE); }
void lvs_retry_pending(lvs_t *t) { lvs_retry_state(t, LVL_ART_PENDING); }

void lvs_empty(lvs_t *t) { memset(t->slot, 0, sizeof t->slot); }

void lvs_drop(lvs_t *t, int item) {
    int i;
    for (i = 0; i < t->n; ++i)
        if (t->slot[i] == item + 1) t->slot[i] = 0, t->art[i] = LVL_ART_SOON;
}

void lvs_drop_missing(lvs_t *t) {
    int i;
    for (i = 0; i < t->n; ++i)
        if (t->slot[i] && t->art[i] != LVL_ART_YES) t->slot[i] = 0, t->art[i] = LVL_ART_SOON;
}

int lvs_alloc(lvs_t *t, int n, int side, int radius, int fade) {
    unsigned *place;
    int i;
    t->rows = fade, t->light = pal_light();
    fade |= t->light;
    free(t->tex);
    t->n = n < LVS_TILES ? n : LVS_TILES, t->side = side, t->radius = radius, t->fade = fade;
    lvs_empty(t);
    t->tex = calloc((unsigned)((t->n + 1) * side * side), 4);
    if (!t->tex) return 0;
    place = lvs_tile(t, t->n);
    if (t->blank)
        t->blank(place);
    else {
        for (i = 0; i < side * side; ++i) place[i] = GRID_GREY;
        cc_decode(t->win, GRID_PLACEHOLDER, 0, (unsigned)side, 1, place);
        lvs_round(t, place);
    }
    return 1;
}

static int lvs_slot(const lvs_t *t, int item) {
    int i;
    if (item < 0) return -1;
    for (i = 0; i < t->n; ++i)
        if (t->slot[i] == item + 1) return i;
    return -1;
}

const unsigned *lvs_cover(const lvs_t *t, int item, int *state) {
    int i = lvs_slot(t, item);
    *state = i < 0 ? LVL_ART_SOON : t->art[i];
    return *state == LVL_ART_YES ? lvs_tile(t, i) : t->tex ? lvs_tile(t, t->n) : (const unsigned *)0;
}

/* The nearest item of first..last without a tile, into the tile farthest from the middle, but none of keep..keep_to;
 * 0 when none is missing or no tile is free for it. */
static int lvs_load(lvs_t *t, int first, int last, int keep, int keep_to) {
    char url[80];
    const char *file;
    unsigned us, *px;
    int c, k, i, a = -1, far = -1, slot = 0, made = 0;
    if (last >= t->count) last = t->count - 1;
    if (first < 0) first = 0;
    if (first > last) return 0;
    c = (first + last) / 2;
    for (k = 0; k <= 2 * (last - first) + 2; ++k) {
        a = c + (k & 1 ? (k + 1) / 2 : -(k / 2));
        if (a >= first && a <= last && lvs_slot(t, a) < 0) break;
        a = -1;
    }
    if (a < 0) return 0;
    for (i = 0; i < t->n; ++i) {
        int d = t->slot[i] ? m1_abs(t->slot[i] - 1 - c) : 0x7fffffff;
        if (t->slot[i] > keep && t->slot[i] <= keep_to + 1) continue;
        if (d > far) far = d, slot = i;
    }
    if (far <= m1_abs(a - c)) return 0;
    us = lvh_us();
    px = lvs_tile(t, slot);
    t->slot[slot] = a + 1, t->art[slot] = LVL_ART_NONE;
    file = t->make ? (const char *)0 : t->file(a, url);
    if (t->make) made = t->make(a, px);
    if (made == LVS_PENDING) {
        t->art[slot] = LVL_ART_PENDING;
        lvl_cover_ready(a);
        return 1;
    }
    if (made < 0) { /* not finished: still missing (progressive multi-tick tile) */
        t->slot[slot] = 0;
        return 2;
    }
    if (t->make ? made : file && cc_decode(t->win, file, 1, (unsigned)t->side, 1, px)) {
        lvs_round(t, px);
        t->art[slot] = LVL_ART_YES;
        us = lvh_us() - us;
        ++t->decodes, t->decode_sum += us;
        if (us > t->decode_max) t->decode_max = us;
    }
    lvl_cover_ready(a);
    return 1;
}

/* The shared cover worker makes the files that are missing: a scan in steps, then a look every half second. */
int lvs_built(const lvs_t *t) { return t->build == LVS_DONE; }

void lvs_build_stop(lvs_t *t) {
    if (t->build == LVS_SCANNING || t->build == LVS_BUILDING) cc_build_stop();
    t->build = LVS_IDLE, t->next = time_now_ms() + 50;
}

static void lvs_build(lvs_t *t, int first, int moving) {
    unsigned now = time_now_ms();
    char url[80];
    int i, d;
    if (t->nobuild || !t->list || moving || (int)(now - t->next) < 0) return;
    if (t->build == LVS_DONE) { /* a list too long for one scan: the rest as the view gets there */
        if (!t->reach || m1_abs(first - (int)t->centre) <= t->reach / 2) return;
        t->build = LVS_IDLE;
    }
    if (t->build == LVS_IDLE) {
        t->next = now + LVS_BUILD_MS;
        if (cc_build_open((unsigned)(t->reach ? 2 * t->reach + 1 : t->count), CC_MISSING))
            t->build = LVS_SCANNING, t->cursor = 0, t->centre = (unsigned)first, t->next = now;
        else if (!cc_build_orphan()) /* (a stopped worker still inside a job: ask again) */
            t->build = LVS_DONE, t->centre = (unsigned)first;
    } else if (t->build == LVS_SCANNING) {
        if (!cc_build_near_step(t->list, t->order, t->keys, t->centre, &t->cursor, LVS_SCAN) &&
            !(t->reach && t->cursor >= 2 * (unsigned)t->reach))
            return;
        t->build = cc_build_start() ? LVS_BUILDING : LVS_DONE; /* (nothing missing: the set is already freed) */
        t->done = 0, t->next = now + LVS_BUILD_MS;
    } else {
        t->next = now + LVS_BUILD_MS;
        d = cc_build_done();
        if (d != t->done)
            for (i = 0; i < t->n; ++i)
                if (t->slot[i] && t->art[i] == LVL_ART_NONE && (t->make || t->file(t->slot[i] - 1, url)))
                    t->slot[i] = 0; /* its file is there now */
        t->done = d;
        if (d >= cc_build_total()) cc_build_stop(), t->build = LVS_DONE;
    }
}

int lvs_work(lvs_t *t) {
    int first, last, to, to_last, speed, room, did;
    if (!t->count || !t->tex) return 0;
    if (t->light != pal_light() && !lvs_alloc(t, t->n, t->side, t->radius, t->rows)) return 0;
    speed = lvl_window(&first, &last);
    lvs_build(t, first, speed != 0);
    if (t->still) return speed || lvl_landing(&to, &to_last) ? 0 : lvs_load(t, first, last, 0, -1) != 0;
    if (lvl_landing(&to, &to_last)) { /* where a flick ends comes first, then what passes */
        did = lvs_load(t, to, to_last, 0, -1) != 0;
        return did || speed > LVL_FAST ? did : lvs_load(t, first, last, to, to_last) != 0;
    }
    if (speed > LVL_FAST) return 0;
    {
        unsigned t0 = speed ? 0 : time_now_ms();
        int n = 0;
        did = lvs_load(t, first, last, 0, -1);
        if (speed) return did != 0; /* only what is in view while the list moves */
        while (did == 1 && ++n < LVS_BURST_MAX && time_now_ms() - t0 < LVS_BURST_MS) {
            int r = lvs_load(t, first, last, 0, -1);
            if (r != 1) break;
        }
        if (did) return 1;
    }
    room = (t->n - (last - first + 1)) / 2; /* a screen's worth around the view */
    if (room <= 0) return 0;
    first = first > room ? first - room : 0;
    last = last + room < t->count ? last + room : t->count - 1;
    return lvs_load(t, first, last, 0, -1) != 0;
}

void lvs_free(lvs_t *t) {
    if (t->build == LVS_SCANNING || t->build == LVS_BUILDING) cc_build_stop();
    t->build = LVS_IDLE;
    free(t->tex);
    t->tex = (unsigned *)0;
}

int lvs_log(const lvs_t *t, char *line, unsigned size) {
    return snprintf(line, size, "%d items, covers decoded %u: avg %u us, max %u us\n", t->count, t->decodes,
                    t->decodes ? t->decode_sum / t->decodes : 0, t->decode_max);
}

/* Select mode. */
void lvs_select(lvl_model *m, lvs_head *h, const m1_sel_t *s, int grips, int done) {
    if (s->nsel)
        m1_fmt(h->title, sizeof h->title, TR("%d Selected"), (int)s->nsel);
    else
        snprintf(h->title, sizeof h->title, "%s", TR("Select Items"));
    h->nav = (lvu_nav){7, 44, LVL_SELEND, done ? "ah_nav_done" : "ah_nav_close",
                       done ? "ah_nav_done_down" : "ah_nav_close_down"};
    m->select = grips ? 2 : 1;
    m->seltitle = h->title;
    m->selall = TR(m1_sel_every(s) ? "Deselect All" : "Select All");
    m->nav = &h->nav, m->nnav = 1, m->title_end = SG_SELALL_X;
}

/* The pages over a list. */
static int lvs_over __attribute__((section(".scratch")));

int lvs_layers(int *did) {
    if (!lvp_on() && !lvd_shown()) {
        if (lvs_over) lvs_over = 0, lvh_bar(0); /* closed between two ticks: clear the layer's colour once */
        return 0;
    }
    lvs_over = 1;
    if (lvp_on()) lvt_worker_poll();
    *did = lvp_on() ? lvp_work() : lvt_work();
    return 1;
}

int lvs_layers_front(void) {
    int over = lvp_front();
    if (!lvd_shown()) return over;
    if (lvt_front()) lvd_close();
    return 1;
}

int lvs_free_to_park(void) { return !lvp_on() && !lvd_shown(); }

void lvs_player(void *win, int item) {
    if (!lvp_now(win, item)) m1_open_now_playing();
}

int lvs_album(void *win, unsigned cls, void *row, int item) {
    const lvd_model *m = lvt_load(win, cls, row);
    if (m) lvt_from(item), lvl_open(item, m);
    return m != 0;
}

void lvs_leave(void) {
    lvs_over = 0;
    lvp_drop();
    lvt_drop();
}

/* In-list search (pull-down local filter over a loaded collection). */
void lvs_find_close(lvs_find_t *f) {
    search_filter_close(&f->filt);
    free(f->rows);
    memset(f, 0, sizeof *f);
}

void lvs_find_hold(lvs_find_t *f, void *list, unsigned count, int kind) {
    unsigned i;
    int hz = 0;
    if (!list) return;
    for (i = 0; i < count && !hz; ++i) {
        void *r = deque_at(list, i);
        if (!r) continue;
        if (kind == LVS_FIND_ALBUM)
            hz = search_titles_hanzi(cc_str(r, REC_ALBUM)) || search_titles_hanzi(cc_str(r, REC_TITLE)) ||
                 search_titles_hanzi(cc_str(r, REC_ARTIST));
        else
            hz = search_titles_hanzi(cc_str(r, REC_TITLE));
    }
    if (hz) search_filter_hold(&f->filt);
}

int lvs_find_match(lvs_find_t *f, void *list, const unsigned *order, unsigned count, int kind) {
    unsigned i;
    f->n = 0;
    f->nterms = search_filter_query(&f->filt, f->q);
    if (f->nterms && list && count) {
        if (count > f->cap) {
            unsigned *g = calloc(count, sizeof *g);
            if (g) free(f->rows), f->rows = g, f->cap = count;
        }
        if (f->rows)
            for (i = 0; i < count && i < f->cap; ++i) {
                void *r = deque_at(list, order ? order[i] : i);
                int ok =
                    r && (kind == LVS_FIND_ALBUM ? search_filter_album(&f->filt, r) : search_filter_name(&f->filt, r));
                if (ok) f->rows[f->n++] = i;
            }
    }
    return f->nterms ? (int)f->n : (int)count;
}

int lvs_find_idx(const lvs_find_t *f, int item) {
    if (f->on && f->nterms) return item >= 0 && (unsigned)item < f->n ? (int)f->rows[item] : -1;
    return item;
}

int lvs_find_enter(lvs_find_t *f, lvl_model *m, lvs_t *art, void *list, unsigned count, int kind,
                   const char *placeholder, int back_ask) {
    if (f->on || !list || !count) return 0;
    if (count > f->cap) {
        unsigned *g = calloc(count, sizeof *g);
        if (!g) {
            pod_toast(TR("Not enough memory"));
            return 0;
        }
        free(f->rows);
        f->rows = g, f->cap = count;
    }
    f->off = lvl_off();
    f->on = 1, f->q[0] = 0, f->n = 0, f->nterms = 0;
    lvs_find_hold(f, list, count, kind);
    lvkb_config(&f->kb, placeholder, TR("Search"), KB_MAX, 0);
    f->nav[0] = (lvu_nav){7, 44, back_ask, "ah_nav_back", "ah_nav_back_down"};
    f->nav[1] = (lvu_nav){260, 60, LVL_PLAYER, "ah_nav_np", "ah_nav_np_down"};
    m->kb = &f->kb, m->can_edge_pop = 1, m->head = LVL_COMPACT;
    m->search = (const char *)0, m->search_id = 0;
    m->nav = f->nav, m->nnav = 2, m->title_end = 260;
    m->nsec = 0, m->nrail = 0;
    m->count = art->count = (int)count;
    lvs_empty(art);
    lvl_again_slide(m, 0, 1);
    return 1;
}

void lvs_find_change(lvs_find_t *f, lvl_model *m, lvs_t *art, void *list, const unsigned *order, unsigned count,
                     int kind, const char *empty) {
    if (!f->on) return;
    snprintf(f->q, sizeof f->q, "%s", lvkb_text());
    m->count = art->count = lvs_find_match(f, list, order, count, kind);
    m->empty = f->nterms ? TR("No results") : empty;
    lvs_empty(art);
    lvl_changed(0);
}

void lvs_find_suspend(lvs_find_t *f) {
    if (!f->on) return;
    snprintf(f->saved, sizeof f->saved, "%s", lvkb_text());
    snprintf(f->q, sizeof f->q, "%s", f->saved);
    f->was_shown = lvkb_shown();
}

void lvs_find_wake(lvs_find_t *f) {
    if (!f->on) return;
    f->woke = 1;
    lvkb_sync_layer(&f->kb);
    f->kb.start_hidden = !f->was_shown;
}

void lvs_find_front(lvs_find_t *f) {
    if (!f->woke) return;
    f->woke = 0;
    if (f->on) {
        lvkb_set_text(f->saved);
        lvl_redraw();
    }
}
