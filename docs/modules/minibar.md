# Mini player

**Sources:** `patch/minibar.c`, `patch/minibar.h` (data and actions), `patch/lvgl/lvhom.c` (`put_bar`,
`bar_release`), `MB_*` in `offsets.inc`.

Home's floating card: cover, title, artist, play / pause and next. `minibar.c` follows the player and gives texts,
cover and state (`minibar_home`); LVGL Home draws it and takes its touches ([lvgl](lvgl.md)). No stock hook. The
[lock screen](lockscreen.md) reuses its cover, radio and blur code.

- Home's content is longer by `MB_PAD` while the card shows, so the last row clears it. It is glass, not tinted by
  the album.
- A tap or pull up opens Now Playing; a swipe sideways changes track.
- Long text rolls a few times (`BAR_ROLL_MAX`), then rests.

## Data and timer

`minibar_start(win)` runs as Home opens; the first tick is delayed (`MB_FIRST_MS`) so the boot paint is unchanged.

- The tick runs while Home is in front or only a dialog covers it, so a Control Center skip shows at once
  (`mb_live`). The top window is checked on the tick, because `EVT_WINDOW_TO_BG` can come before the new window
  is on top.
- `mb_work`: nothing queued hides the card; texts and cover are redone only when the track changes. It calls
  `recent_note` ([recent](recent.md)); while dark it records album changes and defers drawing.
- **Cover** is decoded on the timer, never in paint: the album's Cover Flow cache file, else demo's `/tmp` picture
  (written a little after the track changes, so re-read for `MB_SETTLE` ticks), else placeholder or grey. A server
  track uses the server's cover (`sba_rec_cover`), never the library cache ([subsonic](subsonic.md)).

## Radio mode

Radio plays through hciplayer and never touches stock's queue, so `mb_work` asks the radio engine first
(`mb_work_radio`, [radio](radio.md)). The bar shows the station while it runs, or in Error or Stopped while the
engine owns the bar (`rd_owns_bar`), unless a local song plays.

- Title: station name, or the split ICY title when playing. Second line: Connecting…, artist / ICY text / Live,
  Paused, Can't play, or Stopped.
- A station has no pause: the button stops (`rd_stop`), resumes (`rd_resume`, after an outside pause: hardware
  key, unplugged headphones, output switch) or retries (`rd_play`). Next is disabled. A tap opens radio Now
  Playing.

## Stock calls relied on

| Function | Behaviour |
|---|---|
| `playpause_quick_click()` | the lock screen's, Now Playing's and the key's entry; checks play type and toasts itself |
| `next_quick_click(e, flag)` | ignores a click within 1000 ms of the last by `e->time`; `flag` only sets refresh flags |
| `mclGetPlayStatus()` | 2 playing, 3 paused |

Any failure (registration, timer) leaves Home without the card.
