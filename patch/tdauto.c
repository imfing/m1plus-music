/* TIDAL Autoplay (docs/modules/tidal.md "Playback"): the last song of the queue brings its Track Radio, so the queue goes on with similar songs. */
#include "offsets.inc"
#include "stock.h"
#include "common.h"
#include "home.h"
#include "covercache.h"
#include "upnext.h"
#include "tdapi.h"
#include "tdsrc.h"

#define P(r, off) (*(char **)((char *)(r) + (off)))
#define TA_ADD 20 /* songs added at a time: the next lot comes from the last of them, so the music may move on */
#define TA_QUEUE_MAX 1000 /* a queue this long ends (above SBA_QUEUE_MAX: the longest list played also goes on) */

/* UI thread, but for td_autoplay_on_load, which a DLNA load may call: it writes single bytes only. */
static struct {
    unsigned char loaded, on;
    unsigned char stopped; /* the user ended the queue (Clear): nothing is added until another queue is loaded */
    char asked[TD_ID]; /* the last song whose radio was asked for */
    char done[TD_ID]; /* the last song that is dealt with: its radio is in the queue, or has nothing for it */
} ta __attribute__((section(".scratch")));

int td_autoplay_get(void) {
    if (!ta.loaded) ta.on = set_read(TD_AUTOPLAY_FILE, '1') != '0', ta.loaded = 1;
    return ta.on;
}

int td_autoplay_set(int on) {
    if (home_write_atomic(TD_AUTOPLAY_FILE, on ? "1\n" : "0\n") != 0) return -1;
    ta.on = on != 0, ta.loaded = 1;
    return 0;
}

void td_autoplay_stop(int stop) { ta.stopped = stop != 0; }

void td_autoplay_on_load(void) { ta.stopped = 0, ta.asked[0] = ta.done[0] = 0; }

static int ta_queued(void *q, unsigned size, const char *id) {
    unsigned i;
    for (i = 0; i < size; ++i) {
        const char *path = P(deque_at(q, i), REC_PATH);
        if (td_is_path(path) && !strcmp(path + 5, id)) return 1;
    }
    return 0;
}

/* The songs of the radio that are not in the queue yet (the song itself comes first in its own radio) go to its end. */
static int ta_add(void *q, unsigned size, td_tracks_t *t) {
    void *rows;
    int i, n = 0, r;
    for (i = 0; i < t->n && n < TA_ADD; ++i)
        if (t->v[i].id[0] && !ta_queued(q, size, t->v[i].id)) {
            if (i != n) t->v[n] = t->v[i];
            ++n;
        }
    rows = n ? tds_queue_rows(t->v, n) : (void *)0;
    if (!rows) return 0;
    r = pod_queue_insert(rows, 1);
    if (r != POD_INSERT_OK) tda_queue_trim(n);
    deque_destroy(rows);
    return r == POD_INSERT_OK;
}

int td_autoplay_tick(void) {
    void *q = *(void **)PLAY_QUEUE, *rec;
    unsigned size = q ? deque_size(q) : 0;
    int pos = mclGetPlayPos(), st, code, r;
    char id[TD_ID], key[TD_ID + 4];
    td_tracks_t t;
    if (ta.stopped || !size || pos < 0 || (unsigned)pos + 1 != size || size + TA_ADD > TA_QUEUE_MAX) return 0;
    if (!td_autoplay_get() || home_off() || mclGetPlayMode() != MODE_ORDER) return 0;
    if (*(volatile int *)DMR_SERVERFLAG == 1 || upnext_refusal() || get_wifisignal() <= 0) return 0;
    rec = deque_at(q, (unsigned)pos);
    if (!td_is_path(P(rec, REC_PATH))) return 0;
    td_str_copy(id, sizeof id, P(rec, REC_PATH) + 5);
    if (!id[0] || !strcmp(ta.done, id)) return 0;
    if (!tda_radio_tracks(0, id, &t)) {
        st = tda_radio_state(0, id, &code);
        if (st == TD_ST_LOAD) return 0;
        if (st == TD_ST_OK && !strcmp(ta.asked, id)) { /* a song without a radio */
            td_str_copy(ta.done, sizeof ta.done, id);
            return 0;
        }
        td_radio_key(0, id, key, sizeof key);
        if (st == TD_ST_FAIL && !tda_may_fetch(TD_K_RADIO, key)) return 0;
        if (tda_fetch_radio(0, id) == TD_OK) td_str_copy(ta.asked, sizeof ta.asked, id);
        return 0;
    }
    r = ta_add(q, size, &t);
    tda_free_tracks(&t);
    td_str_copy(ta.done, sizeof ta.done, id);
    return r;
}
