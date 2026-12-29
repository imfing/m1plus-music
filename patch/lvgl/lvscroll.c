/* The scrolling of the lists drawn by LVGL (docs/modules/lvgl.md "Scrolling"), and the log of the last gestures.
 *
 * Copyright (c) 2026 Xin. MIT licence (see LICENSE). Uses LVGL (https://github.com/lvgl/lvgl, MIT, Copyright (c) LVGL Kft).
 *
 * LVGL's fling moves by frames and its speed at the release is a sum of the last moves, so a list jumps ahead as the
 * finger leaves and coasts by the frame rate. Here it goes by the clock: the finger's speed by its samples' own times
 * (lvu_touch_fling), a decay a millisecond, a spring at the ends.
 */
#include "lvcore.h"

#define SLOP 5 /* px a touch moves before it drags (dissolved smoothly back to touch_y) */
#define DECAY 0.9974f /* the speed left after a ms */
#define SPRING 0.020f /* the ends' spring, critically damped, per ms */
#define END_SPEED 4.0f /* the most the list has as it runs past an end */
#define GAIN 1.25f /* a quick flick starts this much faster than the finger; a slow release keeps its speed */
#define GAIN_FROM 0.3f /* px a ms */
#define GAIN_FULL 1.2f
#define TOP_SPEED 9.0f
#define SLOW 0.42f /* below this it loses the same speed every ms: crisp stop without a long crawl */
#define STOP 0.05f /* slower than this the list stands */
#define FRAME (1000.0f / 60) /* the panel's, in ms */
#define QUICK_MS 80 /* the panel cuts a hard flick to two or three samples of a few px: a contact this short ... */
#define QUICK_SPEED 1.45f /* ... that moved STROKE px goes at least this fast */
#define STROKE 4 /* (a tap moves 0 px, rarely up to 3) */
#define CUT 40 /* in a series, such a contact of fewer px goes on as fast as the flick before it */
#define BRUSH_MS 100 /* in a series, so short without a move: a flick the panel missed (stopping takes 189 ms) */
#define STREAK_MS 500 /* flicks at most this far apart are one series */
#define SETTLED_MS 200 /* a touch this soon after a finger moved or stopped the list opens nothing */
#define TAP_V 0.15f /* px a ms: a list slower than this, or the page's own tap_v, stands for a finger that taps */
#define TAP_BACK 0.4f /* ... as is one past an end, on its way back */
#define TAP_MS 30 /* nor does a contact this short: a finger that means it stays 39 ms or more */
#define SOON_MS 300 /* ... or, so soon after a flick, shorter than ... */
#define SOON_TAP 70 /* ... this: flicks the panel missed lasted 39 to 68 ms there, taps 75 */
#define GESTURES 96
#define BAR_MS 700 /* the scroll bar stays this long after the list stands */
#define BAR_FADE 200

void lvu_edge_press(lvu_edge *e, lv_point_t p, unsigned now, int state) {
    e->state = state;
    e->x0 = p.x, e->y0 = p.y, e->dx = 0, e->ms = now;
}

int lvu_edge_move(lvu_edge *e, lv_point_t p, unsigned now) {
    int dx = p.x - e->x0, dy = LV_ABS(p.y - e->y0);
    int start = e->state != LVU_EDGE_DRAG;
    if (start) {
        int horizontal = e->state == LVU_EDGE_RESERVED ? dx : LV_ABS(dx);
        if (horizontal <= 10 && dy <= 10) return 0;
        if (dx <= dy) {
            e->state = LVU_EDGE_IDLE;
            return 0;
        }
        e->state = LVU_EDGE_DRAG;
    }
    e->prev_dx = e->dx, e->prev_ms = e->ms;
    e->dx = dx, e->ms = now;
    return start;
}

int lvu_edge_release(lvu_edge *e, unsigned now, int released) {
    int speed = (e->dx - e->prev_dx) * 1000 / (int)(e->ms > e->prev_ms ? e->ms - e->prev_ms : 12);
    e->state = LVU_EDGE_IDLE;
    return released && (e->dx > LVU_W / 3 || (now - e->ms < 100 && speed > 300 && e->dx > 24));
}

/* The last gestures, for the log: t tap, f flick, d drag, s it stopped the list, b a brush that did not, . neither. */
static struct {
    unsigned t;
    short dy, ms, frames, finger, v; /* speeds in px a second */
    int off, end, y; /* where the list stands of how far it goes, where the finger came down */
    char kind;
} gesture[GESTURES];
static int gestures;

static void note_gesture(const lvu_scroll *s, char kind, int dy, int ms, float finger) {
    int i = gestures++ % GESTURES;
    gesture[i].t = lvu_host.now_ms(), gesture[i].kind = kind;
    gesture[i].dy = (short)dy, gesture[i].ms = (short)LV_MIN(ms, 9999), gesture[i].frames = (short)lvu_touch_frames();
    gesture[i].off = s->off, gesture[i].end = s->end, gesture[i].y = s->touch_y;
    gesture[i].finger = (short)(finger * 1000), gesture[i].v = (short)(s->v * 1000);
}

int lvu_gestures(char *line, unsigned size, int part) {
    int i = gestures > GESTURES ? gestures - GESTURES + part - 1 : part - 1;
    if (!line) return gestures = 0; /* a page opens */
    if (!part) return lv_snprintf(line, size, "%d gestures\n", gestures);
    if (i >= gestures) return 0;
    i %= GESTURES;
    return lv_snprintf(line, size,
                       "  %c at %u: %d px in %d ms, %d samples, finger %d, list %d px/s, from y %d, list at %d of %d\n",
                       gesture[i].kind, gesture[i].t, gesture[i].dy, gesture[i].ms, gesture[i].frames,
                       gesture[i].finger, gesture[i].v, gesture[i].y, gesture[i].off, gesture[i].end);
}

/* ---------------------------------------------------------------------------
 * The motion.
 */
static void place(lvu_scroll *s) {
    int off = (int)(s->pos < 0 ? s->pos - 0.5f : s->pos + 0.5f);
    if (off != s->off) s->off = off, s->moved_at = lvu_host.now_ms();
}

void lvu_scroll_to(lvu_scroll *s, int off) {
    s->coast = 0, s->top_go = 0, s->v = 0;
    s->pos = (float)LV_CLAMP(0, off, s->end);
    place(s);
}

void lvu_scroll_top(lvu_scroll *s) {
    if (s->off <= 0) return;
    s->top_go = 1, s->coast = 1, s->v = 0, s->rolling = 0;
}

/* A drag past an end gives less and less. */
static float rubber(const lvu_scroll *s, int raw) {
    int m = s->end, over = raw < 0 ? -raw : raw > m ? raw - m : 0;
    float give = (1.0f - 1.0f / ((float)over * 0.55f / s->view + 1.0f)) * s->view;
    return raw < 0 ? -give : over ? (float)m + give : (float)raw;
}

/* The finger's own way for a list that stands at `off`: rubber, backwards. */
static int unrubber(const lvu_scroll *s, int off) {
    int m = s->end, over = off < 0 ? -off : off > m ? off - m : 0;
    int raw = (int)((float)(s->view * over) / (0.55f * (float)(s->view - LV_MIN(over, s->view - 1))) + 0.5f);
    return off < 0 ? -raw : over ? m + raw : off;
}

static void coast(lvu_scroll *s, unsigned dt) {
    float m = (float)s->end;
    if (s->top_go) {
        for (; dt && s->top_go; --dt) {
            s->pos *= 0.980f;
            if (s->pos < 0.8f) s->pos = 0.0f, s->top_go = 0, s->coast = 0;
        }
        return;
    }
    for (; dt && s->coast; --dt) {
        float d = s->pos < 0 ? s->pos : s->pos > m ? s->pos - m : 0;
        if (d != 0 && (s->v * d > 0 || LV_ABS(s->v) < 1.2f * SPRING * LV_ABS(d))) { /* (faster: a flick back) */
            s->v -= SPRING * SPRING * d + 2 * SPRING * s->v;
            s->pos += s->v;
            if (LV_ABS(d) < 0.5f && LV_ABS(s->v) < STOP) s->pos = d < 0 ? 0 : m, s->coast = 0;
        } else {
            float slower = (1 - DECAY) * LV_MAX(LV_ABS(s->v), SLOW);
            s->v = LV_ABS(s->v) <= slower ? 0 : s->v - (s->v < 0 ? -slower : slower);
            s->pos += s->v;
            if ((s->pos < 0 && s->v < 0) || (s->pos > m && s->v > 0))
                s->v = LV_CLAMP(-END_SPEED, s->v, END_SPEED);
            else if (d == 0 && LV_ABS(s->v) < STOP)
                s->coast = 0;
        }
    }
    if (!s->coast) s->v = 0;
}

/* The panel shows frames evenly, but the main loop starts them 8 to 25 ms apart. So the coasting list goes on by whole
 * frames, and a tenth of what it is off the clock: steps by the clock would be uneven on the screen. */
unsigned lvu_paced(float *behind, unsigned dt) {
    float due = *behind + (float)dt, n = due / FRAME;
    float even = FRAME * (float)(n < 0.35f ? 0 : n < 1.65f ? 1 : (int)(n + 0.5f)); /* one, unless it is far from it */
    unsigned go = even > 0 ? (unsigned)(even + 0.1f * (due - even) + 0.5f) : 0;
    *behind = due - (float)go;
    return go;
}

void lvu_scroll_press(lvu_scroll *s, int y) {
    int slow = LV_ABS(s->v) < (s->pos < 0 || s->pos > (float)s->end ? TAP_BACK : LV_MAX(s->tap_v, TAP_V));
    s->caught = s->coast && !slow && !s->top_go, s->caught_v = s->caught ? s->v : 0;
    s->down = 1, s->drag = 0, s->coast = 0, s->top_go = 0, s->v = 0;
    s->y0 = s->touch_y = y, s->raw0 = unrubber(s, s->off);
}

int lvu_scroll_settled(const lvu_scroll *s) { return !s->caught && lvu_host.now_ms() - s->still_at >= SETTLED_MS; }

int lvu_scroll_holding(const lvu_scroll *s) { return s->down && !s->drag && !lvu_touch_dragged(); }

int lvu_scroll_move(lvu_scroll *s, int y) {
    int starts = !s->drag && LV_ABS(y - s->y0) >= (s->caught ? 1 : SLOP);
    if (starts) {
        s->drag = 1;
        if (!s->caught) s->y0 += y > s->y0 ? SLOP : -SLOP; /* it starts under the finger, without a jump */
    } else if (s->drag && s->y0 != s->touch_y) {
        int d = s->touch_y - s->y0; /* dissolve the initial slop over the next few samples */
        if ((d > 0 && y < s->y0) || (d < 0 && y > s->y0)) s->y0 += LV_CLAMP(-2, d, 2);
    }
    if (s->drag) s->pos = rubber(s, s->raw0 + s->y0 - y), place(s);
    return starts;
}

/* The finger left: how the list goes on. 1 when that was a tap. */
int lvu_scroll_release(lvu_scroll *s) {
    static const float faster[] = {1, 1.25f, 1.55f, 1.8f, 2.0f}; /* the flicks of a series */
    unsigned now = lvu_host.now_ms();
    int same = now - s->flick_at < STREAK_MS, out = s->pos < 0 || s->pos > (float)s->end, dy = lvu_touch_dy(),
        ms = lvu_touch_ms(), tap = 0;
    float v = lvu_touch_fling(), finger = v;
    char kind = '.';
    if (!s->drag && ms < QUICK_MS && LV_ABS(dy) >= STROKE) s->drag = 1; /* a flick cut short */
    s->coast = out, s->v = 0;
    if (s->drag) {
        if (v * (s->pos < 0 ? 1.0f : -1.0f) > 0) out = 0; /* back from beyond an end: a flick as any other */
        if (ms < QUICK_MS && LV_ABS(v) < QUICK_SPEED && LV_ABS(dy) >= STROKE) v = dy < 0 ? -QUICK_SPEED : QUICK_SPEED;
        same = same && v * s->flick_v > 0;
        s->streak = same ? s->streak + 1 : 0;
        if (!out) {
            float fast = (LV_ABS(v) - GAIN_FROM) / (GAIN_FULL - GAIN_FROM);
            v *= 1 + (GAIN - 1) * LV_CLAMP(0.0f, fast, 1.0f);
            v *= faster[LV_MIN(s->streak, 4)];
            if (same && ms < QUICK_MS && LV_ABS(dy) < CUT && LV_ABS(v) < LV_ABS(s->flick_v)) v = s->flick_v;
        }
        s->v = LV_CLAMP(-TOP_SPEED, v, TOP_SPEED);
        if (out) s->v = LV_CLAMP(-END_SPEED, s->v, END_SPEED);
        s->coast |= LV_ABS(s->v) > 0.08f;
        if (LV_ABS(finger) > 0.5f || ms < QUICK_MS) s->flick_at = now, s->flick_v = s->v;
        kind = s->coast ? 'f' : 'd';
    } else if (s->caught) {
        kind = 's';
        if (!out && same && LV_ABS(dy) < STROKE && ms < BRUSH_MS && LV_ABS(s->caught_v) > 0.5f) {
            s->v = s->streak ? s->flick_v : s->caught_v, s->coast = 1, kind = 'b';
            s->flick_at = now;
        }
    } else if (lvu_scroll_holding(s) && ms >= ((int)(now - s->flick_at) - ms < SOON_MS ? SOON_TAP : TAP_MS) &&
               LV_ABS(dy) < STROKE)
        tap = 1, kind = 't';
    if (s->drag || s->caught) s->still_at = now;
    note_gesture(s, kind, dy, ms, finger);
    if (!s->coast) s->v = 0;
    s->down = s->drag = 0;
    return tap;
}

void lvu_scroll_step(lvu_scroll *s, unsigned dt) {
    if (s->coast) {
        if (!s->rolling) s->behind = FRAME - (float)dt; /* the first step is a whole frame */
        coast(s, lvu_paced(&s->behind, dt)), place(s);
    }
    s->rolling = s->coast;
}

int lvu_scroll_landing(const lvu_scroll *s) {
    float v = LV_ABS(s->v), way = LV_MAX(v - SLOW, 0) / (1 - DECAY);
    v = LV_MIN(v, SLOW), way += v * v / (2 * SLOW * (1 - DECAY));
    return LV_CLAMP(0, (int)(s->pos + (s->v < 0 ? -way : way)), s->end);
}

/* The scroll bar's opacity: it stays BAR_MS after the list stands. */
int lvu_scroll_bar(const lvu_scroll *s) {
    unsigned idle = lvu_host.now_ms() - s->moved_at;
    return !s->moved_at                           ? 0
           : s->drag || s->coast || idle < BAR_MS ? 130
           : idle < BAR_MS + BAR_FADE             ? 130 - (int)(idle - BAR_MS) * 130 / BAR_FADE
                                                  : 0;
}
