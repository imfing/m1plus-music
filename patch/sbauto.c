/* Subsonic Autoplay (docs/modules/subsonic.md "Autoplay"): the last song of the queue brings similar songs (patch/autoplay.h). */
#include "offsets.inc"
#include "stock.h"
#include "common.h"
#include "autoplay.h"
#include "sbauto.h"
#include "sbsrc.h"

#define SB_AUTOPLAY_FILE "/mnt/data/m1plus/subsonic-autoplay" /* 1 on, else off */

_Static_assert(AP_ID >= SBA_ID, "a whole id");

static ap_state_t sbau __attribute__((section(".scratch")));

static int sbau_more(ap_state_t *ap, const char *id, void *q, unsigned size);

static const ap_src_t sbau_src = {SB_AUTOPLAY_FILE, '0', sbs_queue_id, sbau_more};

static int sbau_add(void *q, unsigned size, const sba_tracks_t *t) {
    void *rows = _create_deque("stSongInfo");
    int i, j, r = 0, mark = sba_queue_mark();
    unsigned n = 0;
    if (!rows) return 0;
    deque_init(rows);
    for (i = 0; i < t->n && n < AP_ADD; ++i) {
        if (!t->v[i].id[0] || ap_queued(&sbau_src, q, size, t->v[i].id)) continue;
        for (j = 0; j < i && strcmp(t->v[j].id, t->v[i].id); ++j) { /* (the random fallback may name a song twice) */
        }
        if (j == i) n += (unsigned)sbs_push_track(rows, &t->v[i]);
    }
    if (n) r = ap_append(rows);
    if (!r) sba_queue_cut(mark);
    deque_destroy(rows);
    return r;
}

/* A failed or empty list is final for this song: it is not asked for again until another song ends the queue. */
static int sbau_more(ap_state_t *ap, const char *id, void *q, unsigned size) {
    int st, code, r;
    sba_tracks_t t;
    if (sba_similar_tracks(id, &t) <= 0) {
        sba_free_tracks(&t);
        st = sba_state(SBA_K_SIMILAR, id, &code);
        if (st == SBA_ST_LOAD) return AP_WAIT;
        if (st != SBA_ST_NONE && !strcmp(ap->asked, id)) return AP_NONE;
        if (sba_fetch_similar(id) == SBA_OK) snprintf(ap->asked, sizeof ap->asked, "%s", id);
        return AP_WAIT;
    }
    r = sbau_add(q, size, &t);
    sba_free_tracks(&t);
    return r ? AP_ADDED : AP_NONE;
}

int sb_autoplay_get(void) { return ap_get(&sbau, &sbau_src); }
int sb_autoplay_set(int on) { return ap_set(&sbau, &sbau_src, on); }
void sb_autoplay_stop(int stop) { ap_stop(&sbau, stop); }
void sb_autoplay_on_load(void) { ap_on_load(&sbau); }
int sb_autoplay_tick(void) { return ap_tick(&sbau, &sbau_src); }
