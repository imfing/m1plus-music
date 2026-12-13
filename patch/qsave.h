/* M1+ Music Persisted Queue (patch/qsave.c, docs/modules/queue.md "Persisted queue"):
 * keeps the active local play queue and position on the card across restarts, Auto-Shutdown,
 * Standby and reboots.
 *
 * Copyright (c) 2026 Xin. MIT licence (see LICENSE).
 */
#pragma once

/* Mark the queue dirty (contents or order changed). Lock-free and side-effect-free: safe to call
 * from any queue mutator or hook without extra I/O or stock calls. */
void qsave_mark_dirty(void);

/* Non-restore mclLoadPlayList: queue was replaced, so any pending boot-resume offset is invalid. */
void qsave_on_load(void);

/* Status-bar 1 s tick (patch/battery.c bp_capacity): debounced write of dirty queue snapshots,
 * periodic 16-byte position/elapsed checkpoints, and hash check for unhooked stock queue edits. */
void qsave_tick(void);

/* Immediate flush (Standby before umount /mnt/mmc, Power Off, Reboot): writes pending dirty
 * snapshot or updated checkpoint now, ignoring debounce timers. */
void qsave_flush(void);

/* Payload hooks (51..53): memeory_startplayer, save_memoryplay_info, device_reboot. */
int qsave_restore(void *out);
int qsave_poweroff(void);
int qsave_reboot(void);

/* Shuffle helpers (patch/shuffle.c) used by patch/qsave.c. */
void pod_queue_lock(void);
void pod_queue_unlock(void);
const unsigned *pod_shuffle_orig(unsigned *n); /* with pod_queue_lock held */
void pod_shuffle_arm_restore(unsigned n, unsigned *orig);
