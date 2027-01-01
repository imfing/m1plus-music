# Persisted queue

**Sources:** `patch/qsave.c` (hooks 51-53), `QSAVE_PINS` in `tools/pod.py`.

While Memory Playback (`memory_play` 1 or 2) or Car Mode (`car_mode`) is on, the local play queue (play type 1 or
`0xf000..0xffff`, at most `QSAVE_MAX` songs) is saved on the card, so custom queues (edits, Shuffle order, Daily
Mix, podcasts and the rest) survive restarts, Auto-Shutdown, Standby power loss and reboots.

## Files

- `/mnt/mmc/.m1plus/queue`: `M1Q1` header, FNV-1a checksum, optional `sh.orig` permutation, then
  `(path, cue_start, cue_end)` per track; written atomically (`m1_card_write`).
- `/mnt/mmc/.m1plus/queue-pos`: 16-byte `{checksum, snapshot, pos, elapsed}` checkpoint.

## When saved

- Queue mutators mark it dirty; the status-bar tick (`bp_capacity`, UI thread, synchronous writes) writes after
  `QSAVE_DIRTY_MS`. A 5 s hash check catches unhooked stock edits (More sheet Delete). Tick-driven writes defer while
  the screen is lit and an LVGL page is actively moving (`m1_screen_lit() && lvh_busy()`, capped at `QS_DEFER_MS`) and
  flush on the next idle tick.
- A track change writes only the checkpoint, after the position is stable (`QSAVE_POS_MS`, so holding Next writes
  nothing); so does steady playback every 30 s.
- A write is skipped while the card is unmounted (USB) and retried (`QSAVE_RETRY_MS`).
- Flushed at once: Standby (`rd_save_stop`, before `umount /mnt/mmc`), Power Off (hook 52 on
  `save_memoryplay_info`, which still writes stock's `/mnt/data/memoryfile`), Restart (hook 53 on
  `device_reboot`).
- Radio leaves the snapshot alone. An emptied queue, a non-local play type or an oversize queue delete both files,
  so boot falls back to stock resume. A mixed queue keeps only its local rows.
- The kill switch stops all saving and the restore, and leaves the files.

## Boot restore

`qsave_restore`, hook 51 on `memeory_startplayer` `0x4e390c`:

- Validates both files and queries `songtable` in batches (`QSAVE_BATCH`). Unresolved files (podcasts, audiobooks,
  unscanned folders) are found by at most `QSAVE_DIR_MAX` `toolsLoadDirectory` scans, then built synthetically.
- Skips missing files and those the [MP4 guard](audiobooks.md#the-mp4-memory-guard) refuses (`qs_playable`); a
  skipped playing track advances to the next survivor at 0 s.
- Loads stock's memoryfile record into `g_memory_info` as stock does (`read_memory_from_file` `0x4e36b0`, 0xd94
  bytes, only if stock's two name checks pass), so stock's later save keeps its browse record, sets the start seek
  for Location / Car Mode, and keeps [Shuffle](shuffle.md) from reshuffling (`sh.orig` kept when all survived).
- Any error, no survivor, Memory Playback off or the kill switch runs stock's `memeory_startplayer`, except after
  a refused file, when nothing resumes: stock could load that same file.
