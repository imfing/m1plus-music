/* A server's list on the pages drawn by LVGL (docs/modules/lvgl.md "A server's lists"). */
#include "offsets.inc"
#include "stock.h"
#include "common.h"
#include "songops.h"
#include "covercache.h"
#include "lvsrc.h"

static int lsrc_busy __attribute__((section(".scratch"))); /* the confirm is up */
static int lsrc_drop __attribute__((section(".scratch"))); /* the touches it left go */

static unsigned lsrc_dl(const lsrc_t *s) {
    return s->which == LS_DOWNLOADED && s->src->dl_rows ? s->src->dl_rows(s->src, (int *)0) : 0;
}

void lsrc_mark(lsrc_t *s) {
    s->gen = s->src->gen(s->src);
    s->rows = ls_gen_rows(s->src);
    s->dl = lsrc_dl(s);
    s->look = time_now_ms() + LS_GEN_MS;
}

int lsrc_poll(lsrc_t *s) {
    unsigned now = time_now_ms(), gen;
    if ((int)(now - s->look) < 0) return LSRC_SAME;
    s->look = now + LS_GEN_MS;
    gen = s->src->gen(s->src);
    if (gen == s->gen) return LSRC_SAME;
    if (ls_gen_rows(s->src) == s->rows && lsrc_dl(s) == s->dl) {
        s->gen = gen;
        return LSRC_PAINT;
    }
    return lvu_busy() || lvm_up() ? LSRC_SAME : LSRC_READ;
}

int lsrc_cover_wait(lsrc_t *s) {
    if (s->polls >= LS_COVER_POLLS) return 0;
    if (!s->pend) s->pend = 1, s->cover = time_now_ms() + LS_COVER_MS;
    return 1;
}

int lsrc_cover(lsrc_t *s, void *rec, unsigned key, char url[80]) {
    int r;
    memcpy(url, "file://", 8);
    r = s->src->cover(s->src, rec, key, url + 7, 73);
    if (!r && !lsrc_cover_wait(s)) return -1;
    return r;
}

int lsrc_tile(lsrc_t *s, lvs_t *t, void *rec, unsigned key, unsigned *px) {
    char url[80];
    int r = lsrc_cover(s, rec, key, url);
    if (!r) return LVS_PENDING;
    return r == 1 && cc_decode(t->win, url, 1, (unsigned)t->side, s->which == LS_ARTISTS ? 2 : 1, px);
}

int lsrc_covers(lsrc_t *s) {
    if (!s->pend) { /* the last retry asked for nothing more */
        s->polls = 0;
        return 0;
    }
    if ((int)(time_now_ms() - s->cover) < 0) return 0;
    s->pend = 0;
    return ++s->polls <= LS_COVER_POLLS;
}

const unsigned *lsrc_marks(lsrc_t *s, void *win, const ls_row_t *r, int *w) {
    int ring = ls_ring_step(r), k;
    *w = ls_marks_w(r);
    if (!*w) return (const unsigned *)0;
    k = r->dl == LS_DL_DONE ? 1 : ring < 0 ? 0 : (r->dl == LS_DL_ACTIVE ? 2 : 14) + ring;
    k = 2 * k + (r->dsd != 0);
    if (!s->marks[k]) {
        unsigned *px = calloc((unsigned)(*w * PA_DSD_H), 4);
        if (px && !ls_marks_px(win, r, px)) free(px), px = (unsigned *)0;
        s->marks[k] = px;
    }
    if (!s->marks[k]) *w = 0;
    return s->marks[k];
}

int lsrc_play(lsrc_t *s, int cls, void *list, int at, int how, void (*open)(void *queue, int idx, int cls)) {
    int r = so_play_src(s->src, cls, list, at, how, open);
    if (r == -2) s->dsd = list, s->dsd_at = at;
    return r;
}

int lsrc_confirm(lsrc_t *s) {
    void *list = s->dsd;
    if (!list || lsrc_busy) return lsrc_busy;
    s->dsd = (void *)0;
    lsrc_busy = 1;
    ls_dsd_confirm(s->src, list, s->dsd_at);
    lsrc_busy = 0, lsrc_drop = 1;
    return 1;
}

int lsrc_menu(void) {
    if (lsrc_busy) return 1;
    if (!lsrc_drop) return 0;
    lsrc_drop = 0;
    return 1;
}

void lsrc_end(lsrc_t *s) {
    int k;
    for (k = 0; k < LSRC_MARKS; ++k) free(s->marks[k]), s->marks[k] = (unsigned *)0;
}
