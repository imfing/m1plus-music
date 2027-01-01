# A missing file while playing

**Sources:** `patch/songops.c` (hooks 36 and 37).

A queued song whose file is gone (moved or deleted; a playlist or Favorites row keeps the old path) does not stop
the queue.

- **Stock:** hciplayer fails to open it, touches `/tmp/notfile` and exits (`HCI_RUNNING` 0). Home's timer
  (`on_wm_timer_dialogresponse` `0x4cf8b8`) then opens "File Not Found" and calls `mclOrderStop`.
- **Ours:** whoever sees the marker first removes it and toasts: `so_auto_hold` from `rd_auto_change` (hook 36, the
  idle pass, before `mclAutoChange`) or `so_notfile` from `rd_notice` (hook 37, the 500 ms timer, which then sees
  none). The idle pass takes the stopped process as the song's end and calls `mclNextSong(1)`, so Repeat, Shuffle,
  Continue Playing and Crossfade behave as usual. No stock call is added.
- **Both are needed:** several failures can pass between two timer ticks; the idle pass runs between any two, so it
  counts each one.
- **Only** for folder playback (play type 1) and a list's class (`0xf000` and up), with the card in, the player not stopped and the position inside the queue.
- **Bounded:** the same position failing again with nothing played between, or `SO_SKIP_MAX` failures (never more
  than the queue's size), ends the run: stock's dialog and stop follow, and the idle pass starts nothing until the
  player stops or a song starts (`so_started`, hook 16). The running byte cannot be the release: the timer can end
  the run before the failing player's exit clears it.
- **A Subsonic song** with no file and no network is started on a path that is not there (`patch/sbcache.c`), so an
  offline queue goes on to the songs the card has.
- `/tmp/notsupport` and the kill switch stay stock's.
- **Starting over stale rows** (`so_play_with`, `shuffle_play`, `ip_play`; `so_next_present`): a random start
  tries other rows, a Play the rows after, within the same bound. A row tap, or a card that is out, is refused at
  once. Nothing starts and no mode changes unless a start is certain.
