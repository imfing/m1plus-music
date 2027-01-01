/* TIDAL Autoplay (docs/modules/tidal.md "Playback"): the last song of the queue brings its Track Radio (patch/autoplay.h). */
#include "offsets.inc"
#include "stock.h"
#include "common.h"
#include "covercache.h"
#include "autoplay.h"
#include "tdapi.h"
#include "tdsrc.h"

#define P(r, off) (*(char **)((char *)(r) + (off)))

static ap_state_t ta __attribute__((section(".scratch")));

static const char *ta_rec_id(void *rec) {
    const char *path = P(rec, REC_PATH);
    return td_is_path(path) ? path + 5 : "";
}

static int ta_more(ap_state_t *ap, const char *id, void *q, unsigned size);

static const ap_src_t ta_src = {TD_AUTOPLAY_FILE, '1', ta_rec_id, ta_more};

/* The songs of the radio that are not in the queue yet (the song itself comes first in its own radio) go to its end. */
static int ta_add(void *q, unsigned size, td_tracks_t *t) {
    void *rows;
    int i, n = 0, r;
    for (i = 0; i < t->n && n < AP_ADD; ++i)
        if (t->v[i].id[0] && !ap_queued(&ta_src, q, size, t->v[i].id)) {
            if (i != n) t->v[n] = t->v[i];
            ++n;
        }
    rows = n ? tds_queue_rows(t->v, n) : (void *)0;
    if (!rows) return 0;
    r = ap_append(rows);
    if (!r) tda_queue_trim(n);
    deque_destroy(rows);
    return r;
}

static int ta_more(ap_state_t *ap, const char *id, void *q, unsigned size) {
    int st, code, r;
    char key[TD_ID + 4];
    td_tracks_t t;
    if (!tda_radio_tracks(0, id, &t)) {
        st = tda_radio_state(0, id, &code);
        if (st == TD_ST_LOAD) return AP_WAIT;
        if (st == TD_ST_OK && !strcmp(ap->asked, id)) return AP_NONE; /* a song without a radio */
        td_radio_key(0, id, key, sizeof key);
        if (st == TD_ST_FAIL && !tda_may_fetch(TD_K_RADIO, key)) return AP_WAIT;
        if (tda_fetch_radio(0, id) == TD_OK) td_str_copy(ap->asked, sizeof ap->asked, id);
        return AP_WAIT;
    }
    r = ta_add(q, size, &t);
    tda_free_tracks(&t);
    return r ? AP_ADDED : AP_NONE;
}

int td_autoplay_get(void) { return ap_get(&ta, &ta_src); }
int td_autoplay_set(int on) { return ap_set(&ta, &ta_src, on); }
void td_autoplay_stop(int stop) { ap_stop(&ta, stop); }
void td_autoplay_on_load(void) { ap_on_load(&ta); }
int td_autoplay_tick(void) { return ap_tick(&ta, &ta_src); }
