/* The multi-select every page shares: see patch/selmode.h and docs/modules/selmode.md.
 *
 * Copyright (c) 2026 Xin. MIT licence (see LICENSE).
 */
#include "offsets.inc"
#include "stock.h"
#include "common.h"
#include "selmode.h"

static int sm_can(const m1_sel_t *s, int i) { return !s->can || s->can(s->ctx, i); }

void m1_sel_free(m1_sel_t *s) {
    free(s->bits);
    s->bits = (unsigned char *)0, s->count = s->nsel = s->nmark = 0;
}

static void sm_count(m1_sel_t *s) {
    unsigned i;
    s->nsel = s->nmark = 0;
    for (i = 0; i < s->count; ++i)
        if (sm_can(s, (int)i)) ++s->nmark;
}

int m1_sel_reset(m1_sel_t *s, unsigned count) {
    m1_sel_free(s);
    if (!count) return 1;
    s->bits = calloc((count + 7) / 8, 1);
    if (!s->bits) return 0;
    s->count = count;
    sm_count(s);
    return 1;
}

int m1_sel_is(const m1_sel_t *s, int i) {
    return s->bits && i >= 0 && (unsigned)i < s->count && (s->bits[i >> 3] >> (i & 7) & 1);
}

int m1_sel_toggle(m1_sel_t *s, int i) {
    if (!s->bits || i < 0 || (unsigned)i >= s->count || !sm_can(s, i)) return 0;
    s->bits[i >> 3] ^= (unsigned char)(1 << (i & 7));
    s->nsel += m1_sel_is(s, i) ? 1 : (unsigned)-1;
    return 1;
}

int m1_sel_every(const m1_sel_t *s) { return s->nmark && s->nsel >= s->nmark; }

void m1_sel_move(m1_sel_t *s, int from, int to) {
    unsigned char *b = s->bits;
    int i, step = to > from ? 1 : -1, keep;
    if (!b || from < 0 || to < 0 || from >= (int)s->count || to >= (int)s->count) return;
#define SM_BIT(i) ((b[(i) >> 3] >> ((i) & 7)) & 1)
#define SM_SETBIT(i, v) (b[(i) >> 3] = (unsigned char)((b[(i) >> 3] & ~(1 << ((i) & 7))) | ((v) << ((i) & 7))))
    keep = SM_BIT(from);
    for (i = from; i != to; i += step) SM_SETBIT(i, SM_BIT(i + step));
    SM_SETBIT(to, keep);
#undef SM_BIT
#undef SM_SETBIT
}

void m1_sel_toggle_all(m1_sel_t *s) {
    if (!s->bits) return;
    s->nsel = m1_sel_all_can(s->bits, s->count, s->nsel, s->nmark, s->can, s->ctx);
}
