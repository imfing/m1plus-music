/* The multi-select every list page shares (patch/selmode.c, docs/modules/selmode.md): the marks bitset and its counts. The chrome is LVGL's.
 *
 * Copyright (c) 2026 Xin. MIT licence (see LICENSE).
 */
#pragma once

typedef struct {
    unsigned char *bits; /* (count + 7) / 8 bytes, bit i = row i marked */
    unsigned count; /* rows the bits cover */
    unsigned nsel; /* rows marked */
    unsigned nmark; /* rows that can be marked (can() true), counted by m1_sel_reset */
    int on; /* the mode is on */
    int (*can)(void *ctx, int i); /* NULL: every row can be marked */
    void *ctx;
} m1_sel_t;

void m1_sel_free(m1_sel_t *s); /* the bits */
/* A new list of count rows, nothing marked. 0 when there was no memory (count 0 then). */
int m1_sel_reset(m1_sel_t *s, unsigned count);
int m1_sel_is(const m1_sel_t *s, int i);
int m1_sel_toggle(m1_sel_t *s, int i); /* 1 when row i could be marked (and flipped) */
void m1_sel_toggle_all(m1_sel_t *s); /* every markable row, unless all are: then none */
int m1_sel_every(const m1_sel_t *s); /* every markable row is marked (and there is one) */
/* Row `from` was moved to `to` (an Edit mode's reorder, patch/lift.c): its mark goes with it, the marks between shift by one. */
void m1_sel_move(m1_sel_t *s, int from, int to);
