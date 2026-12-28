# Timed cover page (bigcover_page)

**Sources:** `patch/bigcover.c`, `patch/lvplay.c` (`lvp_idle`), `tools/pod.py` (`BIGCOVER_INIT`,
`COVER_MODE`), `tools/pod_pins.py` (`BIGCOVER_PINS`, `IDLE_SITE`, `IDLE_PINS`),
`tools/mod_polish.py` (`edit_bigcover`), `tools/pod_pages.py` (`IDLE_PAGE`).

Stock opens `bigcover_page` from `playing_page`'s 500 ms timer after a counter runs out (20 ticks,
about ten seconds, with Cover Mode on). On LVGL Now Playing (`patch/lvplay.c`,
[lvgl-player](lvgl-player.md#now-playing)), the timed view is handled natively by `lvp_idle` using
the user's Idle Display choice (including fullscreen 320 px `LVN_IDLE_COVER`, drawing local and
[Subsonic](subsonic.md) cover art via the shared pipeline in [covercache](covercache.md)). Stock `playing_page` (AirPlay, DLNA, HiFi,
Tidal and kill-switch fallback) keeps stock's `bigcover_page` directly.

## Stock fallback and hooks

- **Init hook** (`BIGCOVER_INIT`, payload hook 23, PIC prologue): `m1plus_bigcover_init` passes
  straight through to `stock_bigcover_init_trampoline(win, ctx)`, leaving stock `bigcover_page`
  untouched for AirPlay, DLNA and fallback playback.
- **Timed open hook** (`IDLE_SITE`, payload hook 24, `IDLE_PINS`, not boot-reachable): pinned on
  `playing_page`'s `navigator_to("bigcover_page")` call site. `bc_timed_open(name)` passes straight
  through to stock `navigator_to(name)` so stock `playing_page` opens stock `bigcover_page` without
  extra overlay windows.
- **Artist colour:** `tools/mod_polish.py` (`edit_bigcover`) sets `scrlabel_artist`'s `text_color`
  in `ui/bigcover_page.bin` to `#AAAAAA` (`pod_roles.SUB_RGB`) across `normal`, `disable` and
  `focused` to match Now Playing; stock's shared `srlabel_msgwhite_style` stays white for dialogs.

## Idle view

**Sources:** `patch/bigcover.c` (`bc_timed_open`, `idle_view`, `idle_choice`, `idle_set`,
`idle_cover_mode`), `patch/m1plus.c` (`ACT_IDLE`, `ACT_IDLESET`), `tools/pod.py` (`COVER_MODE`),
`tools/pod_pins.py` (`IDLE_SITE`, `IDLE_PINS`), `tools/pod_pages.py` (`IDLE_PAGE`).

Settings > Now Playing > **Idle Display** chooses where the timed view goes on LVGL Now Playing
(`patch/lvplay.c`, [lvgl-player](lvgl-player.md#now-playing)): **Off**, **Album Cover** (native
320 px fullscreen `LVN_IDLE_COVER`), **Cassette** ([tape](tape.md)), **Vinyl** ([vinyl](vinyl.md)),
**Lyrics** (native `LVN_IDLE_LYRICS`, [idlelyrics](idlelyrics.md), falling back to `LVN_IDLE_COVER`
when the track has no lyrics), or **VU Meter** ([vu](vu.md)). A view opened by the idle timer
closes on a tap (on Vinyl, tapping the record or chevron closes; on VU Meter, the Play/Prev/Next
transport buttons keep working while taps elsewhere close). Pages opened from the
More sheet keep their normal tap-to-pause behaviour.

- **Album Cover.** The whole available picture fits inside a centred 320 × 320 px square over
  the dimmed backdrop. Normal playback keeps its square crop. For non-square art already playing,
  `lvp_cover` reloads the picture once on idle entry. During idle track changes, `cc_decode_cover`
  makes both views from one load. The outgoing picture stays through the turn animation.
  A failed fit uses the square crop. Art already cropped or stretched by the source stays square.
- **Setting.** The last card of Settings > Now Playing is the value row Idle Display (`ACT_IDLE` 82)
  with the note "Shown after 10 seconds on Now Playing." (also on the picker). It opens the picker
  `m1plus_idleview` (`ACT_IDLESET` 83, arg 0 Off, 1 Album Cover, 2 Cassette, 3 Vinyl, 4 Lyrics, 5 VU
  Meter). Two stores make the choice: stock's Cover mode byte `COVER_MODE` (the timed view runs only
  while it is on) for Off or not, and `/mnt/data/m1plus/nowplaying-idle` (`IDLE_FILE`: `0\n` Album
  Cover, `1\n` Cassette, `2\n` Vinyl, `3\n` Lyrics, `4\n` VU Meter; missing or invalid = Album
  Cover). `idle_choice` reads both live, so stock's Cover mode row and ours stay in step.
- **Saving.** Stock flips the byte, then saves `COVERMODE` to `config.ini`. `idle_cover_mode` saves
  first and stores the byte only on success. A destination pick writes the file atomically first
  (`home_set_digit`), then turns the byte on if it was off; if that save fails the file is put back.
  Off only turns the byte off and keeps the destination. A failed save changes neither file, byte
  nor check.
- **Timer.** LVGL Now Playing runs its own idle timer (`lvp_idle` in `patch/lvplay.c`,
  `LVP_IDLE_MS` 10 s) reading `idle_choice()`.

## Keep Screen On

Settings > Now Playing > Display Mode > **Keep Screen On** (`ACT_NPAWAKE`,
`/mnt/data/m1plus/nowplaying-awake`, `NPAWAKE_FILE`, `1\n` on, off by default;
`idle_awake_setting` / `idle_awake_toggle`) resets stock's screen-off countdown
(`reset_poweroptions_timer(0, 0, 1)`) via `idle_keep_awake()` at most once every `IA_POLL_MS` (2 s)
while a display mode page (Album Cover, Cassette, Vinyl, Lyrics or VU Meter) is active, the screen
is lit (`m1_screen_lit`) and playback is running (`mclGetPlayStatus() == MB_PLAYING`). Pausing,
stopping or a dark screen lets stock's screen timeout run as normal.

## Limits

- No delay choice: the inactivity timeout is fixed at 10 seconds (`LVP_IDLE_MS` on LVGL Now Playing;
  20 ticks on stock `playing_page`).
- Stock `bigcover_page` fallback (AirPlay, DLNA, HiFi, Tidal and kill switch) uses stock's 264 px
  cover art scaled to 320 px.
