# Idle Display (timed cover page)

**Sources:** `patch/bigcover.c`, `patch/lvplay.c` (`lvp_idle`), `patch/lvgl/lvnow.c` (`lvn_idle_set`),
`patch/m1plus.c` (`ACT_IDLE`, `ACT_IDLESET`), `tools/pod.py` (`BIGCOVER_INIT`, `COVER_MODE`), `tools/pod_pins.py`
(`BIGCOVER_PINS`, `IDLE_SITE`, `IDLE_PINS`), `tools/mod_polish.py` (`edit_bigcover`).

After a while without a touch, Now Playing changes to a fullscreen view of the user's choice.

## Stock page and hooks

Stock opens `bigcover_page` from `playing_page`'s 500 ms timer after about ten seconds with Cover Mode on. Stock
`playing_page` (AirPlay, DLNA, HiFi, Tidal, kill switch) keeps doing that.

- **Hook 23** (`BIGCOVER_INIT`, PIC prologue) and **hook 24** (`IDLE_SITE`, the `navigator_to("bigcover_page")`
  call site, not boot-reachable) both pass straight through to stock.
- `edit_bigcover` sets the artist label of `ui/bigcover_page.bin` to Now Playing's grey; stock's shared white
  style stays for dialogs.

## Idle view

Settings > Now Playing > **Idle Display**: Off, Album Cover, [Cassette](tape.md), [Vinyl](vinyl.md), Lyrics, or
[VU Meter](vu.md). `lvp_idle` waits `LVP_IDLE_MS` of lit playback with no touch, menu or queue open (not on radio).
A screen-off restarts the wait, so waking does not jump into the view; so does dragging the lyrics.

A view opened by the timer closes on a tap (Vinyl: the record or chevron; VU Meter: the transport buttons keep
working, taps elsewhere close). Pages opened from the More sheet keep their tap-to-pause.

- **Album Cover** (`LVN_IDLE_COVER`): the whole picture fits a full-width square over the dimmed ground, with the
  centred title and artist below it (rolling when wider than the line). A local cover is drawn 1:1 from Now Playing's
  [sharper picture](lvgl-player.md). Normal playback keeps its square crop; `lvp_cover` loads the full picture once on
  entry. A failed fit uses the crop; art the source already cropped or stretched stays square.
- **Lyrics** (`LVN_IDLE_LYRICS`): the [lyrics](lyrics.md) on the whole screen, in the same page, no window or hook.
  A track without lines, or spoken audio, gets Album Cover instead. Once in the view, a next track without lyrics
  stays there with stock's `player_nolyric` text. A tap leaves; a vertical drag browses and follow resumes.
- **Setting.** Two stores make the choice: stock's Cover Mode byte `COVER_MODE` (the timed view runs only while it
  is on) says Off or not, and `/mnt/data/m1plus/nowplaying-idle` (`0\n` Album Cover, `1\n` Cassette, `2\n` Vinyl,
  `3\n` Lyrics, `4\n` VU Meter; else Album Cover) says which. `idle_choice` reads both live, so stock's Cover Mode
  row and ours stay in step.
- **Saving.** `idle_cover_mode` saves `COVERMODE` to `config.ini` first and stores the byte only on success. A pick
  writes the file first, then turns the byte on; if that fails the file is put back. Off keeps the destination.

## Keep Screen On

Settings > Now Playing > Display Mode > **Keep Screen On** (`/mnt/data/m1plus/nowplaying-awake`, `1\n` on, off by
default). `idle_keep_awake()` restarts stock's screen-off countdown (`reset_poweroptions_timer`), rate-limited by
`IA_POLL_MS`, only while a display mode (Album Cover, Cassette, Vinyl, Lyrics, VU Meter) is active, the screen is
lit and playback runs. Paused, stopped or dark: stock's timeout applies. No wake lock is taken.

## Limits

- The delay is fixed: `LVP_IDLE_MS` on our page, stock's 20 ticks on stock `playing_page`.
- Stock's `bigcover_page` scales its 264 px cover to 320 px.
