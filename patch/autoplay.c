/* The Autoplay flow shared by the server sources (patch/autoplay.h): when it may add, once per last song. */
#include "offsets.inc"
#include "stock.h"
#include "common.h"
#include "home.h"
#include "upnext.h"
#include "autoplay.h"

#define AP_QUEUE_MAX 1000 /* a queue this long ends (above SBA_QUEUE_MAX: the longest list played also goes on) */

int ap_get(ap_state_t *ap, const ap_src_t *src) {
    if (!ap->loaded) ap->on = set_read(src->file, src->dflt) != '0', ap->loaded = 1;
    return ap->on;
}

int ap_set(ap_state_t *ap, const ap_src_t *src, int on) {
    if (home_write_atomic(src->file, on ? "1\n" : "0\n") != 0) return -1;
    ap->on = on != 0, ap->loaded = 1;
    return 0;
}

void ap_stop(ap_state_t *ap, int stop) { ap->stopped = stop != 0; }

/* A DLNA load may call this: single byte writes only. */
void ap_on_load(ap_state_t *ap) { ap->stopped = 0, ap->asked[0] = ap->done[0] = 0; }

int ap_queued(const ap_src_t *src, void *q, unsigned size, const char *id) {
    unsigned i;
    for (i = 0; i < size; ++i)
        if (!strcmp(src->rec_id(deque_at(q, i)), id)) return 1;
    return 0;
}

int ap_append(void *rows) { return pod_queue_insert(rows, 1) == POD_INSERT_OK; }

int ap_tick(ap_state_t *ap, const ap_src_t *src) {
    void *q = *(void **)PLAY_QUEUE;
    unsigned size = q ? deque_size(q) : 0;
    int pos = mclGetPlayPos(), r;
    char id[AP_ID];
    if (ap->stopped || !size || pos < 0 || (unsigned)pos + 1 != size || size + AP_ADD > AP_QUEUE_MAX) return 0;
    if (!ap_get(ap, src) || home_off() || mclGetPlayMode() != MODE_ORDER) return 0;
    if (*(volatile int *)DMR_SERVERFLAG == 1 || upnext_refusal() || get_wifisignal() <= 0) return 0;
    snprintf(id, sizeof id, "%s", src->rec_id(deque_at(q, (unsigned)pos)));
    if (!id[0] || !strcmp(ap->done, id)) return 0;
    r = src->more(ap, id, q, size);
    if (r != AP_WAIT) snprintf(ap->done, sizeof ap->done, "%s", id);
    return r == AP_ADDED;
}
