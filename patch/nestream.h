/* NetEase stream cache demo-side control (patch/nestream.c): writes/removes the hciplayer stream tap control file and
 * keeps the generation and budgets for the current While Playing session.
 *
 * Copyright (c) 2026 Xin. MIT licence (see LICENSE).
 */
#pragma once

/* Boot cleanup: unlink the control file and, when the card is mounted, clear STREAMTAP_DIR. */
void ne_stream_boot(void);
/* Enable stream tap writing for While Playing when the cache/network/card guards pass; 1 and a new gen on success. */
int ne_stream_enable(void);
/* Unlink the control file and clear STREAMTAP_DIR (when mounted); active/gen/budget are reset. */
void ne_stream_disable(void);
/* Current enabled generation, or 0 when not enabled. */
unsigned ne_stream_gen(void);
/* Add freed cache bytes to the active session's total budget, capped at STREAMTAP_TOTAL_MAX; ignores failure. */
void ne_stream_budget_add(unsigned bytes);
/* Reduce the active session's total budget when a download reserves shared cache space; returns the bytes actually removed. */
unsigned ne_stream_budget_shrink(unsigned long long bytes);
/* Total bytes of active .part files left in STREAMTAP_DIR by the player tap (0 without a card/dir). */
unsigned long long ne_stream_disk_bytes(void);
