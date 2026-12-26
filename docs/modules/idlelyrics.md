# Idle lyrics

**Sources:** `patch/lvplay.c` (`lvp_idle`), `patch/lvgl/lvnow.c` (`lvn_idle_set`, `LVN_IDLE_LYRICS`,
`LVN_IDLE_COVER`), `patch/lvgl/lvlyr.c`, `patch/lvlyr.c`, `patch/bigcover.c` (`idle_choice`,
`idle_keep_awake`).

Fullscreen idle lyrics are rendered natively inside LVGL Now Playing as `LVN_IDLE_LYRICS`
([lvgl-player](lvgl-player.md#now-playing)) when Settings > Now Playing > **Idle Display** is set to
**Lyrics** ([bigcover](bigcover.md#idle-view)). No separate AWTK window or hook is used.

## Behaviour

- **Entry.** After 10 seconds of uninterrupted playback on LVGL Now Playing with no touch, menu or
  queue open (`lvp_idle`), `idle_choice() == 4` checks the current track's lyrics (`lvly_look`).
  If the track has lyric lines, `lvn_idle_set(LVN_IDLE_LYRICS)` switches Now Playing into fullscreen
  lyrics; if the track has no lyrics (or is spoken audio), it falls back to `LVN_IDLE_COVER` (square
  320 x 320 fullscreen cover).
- **Screen-off timer reset.** `lvp_dark()` resets `lvp.idle_at` while the screen is off so waking
  the screen does not immediately trigger Idle Display.
- **Track changes.** Once in `LVN_IDLE_LYRICS`, a track change to a song without lyrics stays cleanly
  in idle lyrics showing the stock `player_nolyric` string (`patch/lvlyr.c`); tapping exits back to
  normal cover view.
- **Exit and browsing.** Tapping exits idle lyrics back to Now Playing; dragging vertically browses
  lyrics and resumes auto-follow after 3 seconds. `idle_keep_awake()` runs while Keep Screen On is
  enabled and playback is active.
- **Stock Now Playing.** Stock `playing_page` (AirPlay, DLNA, HiFi, Tidal and fallback) keeps stock's
  `bigcover_page` directly.
