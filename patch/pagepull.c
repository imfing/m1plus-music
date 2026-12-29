/* What the fullscreen display modes share to leave by a pull: Now Playing's frame under them, kept to the playing track (Cassette, Vinyl, VU Meter), and the pull down of a portrait page
 * (Vinyl, VU Meter; the cassette's own is patch/tape.c "deck"). docs/modules/lvgl.md "One page over another" has the behaviour.
 */
#include "offsets.inc"
#include "stock.h"
#include "home.h"
#include "common.h"
#include "entries.h"
#include "pagepull.h"

void pgp_bind(lvpix_model *lv) {
    lv->under = lvh_under_pixels();
    lvh_under_bar(&lv->under_bar_rgb, &lv->under_bar);
}

/* A skip just before the page opened may not be in the frame yet: then `key` is not what it shows. */
void pgp_open(pgp_under *u, unsigned key) { u->key = lvh_under_shows(cc_playing()) ? key : 0; }

/* The theme changed over the page (Control Center) since the frame was drawn. */
static int pgp_aged(const pgp_under *u) { return !u->stuck && lvh_under_aged(); }

int pgp_stale(const pgp_under *u, unsigned key) { return key != u->key || u->pending || pgp_aged(u); }

/* Now Playing under the page shows the track of now (`key`) in the theme of now: the frame it was left with is what a pull uncovers. It takes the time Now Playing takes to come back,
 * so only when nothing moves (`force`: the page is about to go), and once demo has the track's cover. 1: drawn. */
int pgp_refresh(pgp_under *u, lvpix_model *lv, unsigned key, int force) {
    unsigned now = time_now_ms();
    void *t = cc_playing();
    int ready, aged, r;
    if (key != u->want) u->want = key, u->t = 0, u->stuck = 0;
    aged = pgp_aged(u);
    if (key == ~0u || !pgp_stale(u, key) || (!t && !aged)) return 0;
    ready = !t || np_cover_ready(t);
    if (key == u->key && !ready && !aged) return 0; /* already drew the temporary frame */
    if (!u->t) u->t = now | !now;
    if (!force && !ready && now - u->t < TP_UNDER_MS) return 0;
    r = lvh_under_refresh();
    if (!r) return 0;
    u->key = key;
    u->stuck = r < 0;
    u->pending = r > 0 && !ready;
    u->t = 0;
    if (r < 0) return 0;
    pgp_bind(lv);
    return 1;
}

/* The exposed part of Now Playing brightens as the page goes. */
static void pgp_position(lvpix_model *lv, int oy) {
    lv->oy = (short)oy;
    lv->show_under = oy > 0;
    lv->under_dim = (unsigned char)((lv->h - oy) * 176 / lv->h);
    lvpix_full();
}

int pgp_move(pgp_pull *p, lvpix_model *lv, int dx, int dy) {
    if (p->state != PGP_HELD && !pgp_down(dx, dy)) return 0;
    p->state = PGP_HELD;
    pgp_position(lv, pgp_past(dy, lv->h));
    return 1;
}

static void pgp_go(pgp_pull *p, lvpix_model *lv, int state, int dur) {
    p->state = state, p->from = lv->oy, p->dur = dur, p->t = time_now_ms();
}

/* Where it was let go decides, not the last move. */
int pgp_lift(pgp_pull *p, lvpix_model *lv, int dx, int dy) {
    int pull = pgp_down(dx, dy) ? pgp_past(dy, lv->h) : 0, dur;
    if (p->state != PGP_HELD && pull < TP_SWIPE_PX) return 0;
    if (pull < TP_SWIPE_PX) {
        pgp_go(p, lv, PGP_BACK, TP_DECK_BACK_MS);
        return 1;
    }
    dur = TP_DECK_DRAG_OUT_MS * (lv->h - pull) / lv->h;
    pgp_go(p, lv, PGP_OUT, dur < 100 ? 100 : dur);
    return 1;
}

void pgp_let_go(pgp_pull *p, lvpix_model *lv) {
    if (p->state == PGP_HELD) pgp_go(p, lv, PGP_BACK, TP_DECK_BACK_MS);
}

void pgp_rest(pgp_pull *p, lvpix_model *lv) {
    if (p->state != PGP_HELD && p->state != PGP_BACK) return;
    p->state = PGP_NONE;
    pgp_position(lv, 0);
}

int pgp_step(pgp_pull *p, lvpix_model *lv, unsigned now) {
    int out = p->state == PGP_OUT, to = out ? lv->h : 0, left;
    if (p->state == PGP_NONE) return 0;
    if (p->state == PGP_HELD) return 1;
    if (out && lv->oy == to && lvh_is_covered()) return 1; /* a dialog came up on the way: Back would close that */
    left = now - p->t < (unsigned)p->dur ? 256 - (int)((now - p->t) * 256u / (unsigned)p->dur) : 0;
    pgp_position(lv, to + ((p->from - to) * (left * left >> 8)) / 256); /* easing out */
    if (left || (out && lvh_is_covered())) return 1;
    p->state = PGP_NONE;
    if (out) lvh_back();
    return 0;
}
