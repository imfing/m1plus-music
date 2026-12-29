/* What the fullscreen display modes share to leave by a pull (patch/pagepull.c, docs/modules/lvgl.md "One page over another").
 */
#pragma once

#include "common.h"
#include "lvhost.h"

/* Now Playing's frame under a display mode: the track it shows, and the wait for the next one's cover */
typedef struct {
    unsigned key, want, t; /* t: when the wait for `want` began, 0 not yet */
    int pending; /* it was drawn before the track's cover was ready */
    int stuck; /* it cannot be drawn again for `want` */
} pgp_under;

enum { PGP_NONE, PGP_HELD, PGP_OUT, PGP_BACK }; /* at rest; under the finger; let go, it leaves or goes back */

/* A portrait page pulled down: it follows the finger (lvpix oy) and uncovers Now Playing */
typedef struct {
    pgp_under under;
    int state, from, dur; /* PGP_*; where it was let go, and how long the rest of the way takes */
    unsigned t;
} pgp_pull;

/* More down than 3 : 2, and past a tap; how far past the tap. */
static inline int pgp_down(int dx, int dy) { return dy >= TP_TAP_PX && 2 * dy > 3 * m1_abs(dx); }
static inline int pgp_past(int d, int limit) {
    d -= TP_TAP_PX;
    return d < 0 ? 0 : d > limit ? limit : d;
}

void pgp_bind(lvpix_model *lv); /* the page underneath in the model: at begin and at every wake */
void pgp_open(pgp_under *u, unsigned key); /* key: the playing track's, as the page counts it */
int pgp_stale(const pgp_under *u, unsigned key); /* the frame is of another track or theme */
int pgp_refresh(pgp_under *u, lvpix_model *lv, unsigned key, int force);

int pgp_move(pgp_pull *p, lvpix_model *lv, int dx, int dy); /* 1: the finger holds the page */
int pgp_lift(pgp_pull *p, lvpix_model *lv, int dx, int dy); /* 1: the touch was a pull */
void pgp_let_go(pgp_pull *p, lvpix_model *lv); /* the touch was taken away: it goes back */
void pgp_rest(pgp_pull *p, lvpix_model *lv); /* back in place at once; a page on its way out still leaves */
int pgp_step(pgp_pull *p, lvpix_model *lv, unsigned now); /* a tick: 1 while pulled or moving */
