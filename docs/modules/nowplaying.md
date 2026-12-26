# Now Playing

**Sources:** `patch/nowplaying.c`, `patch/radionp.c`, `tools/mod_nowplaying.py`, `patch/common.c`.
Now Playing is drawn by LVGL ([lvgl-player](lvgl-player.md)); `patch/nowplaying.c` owns the shared
Now Playing helpers (tone, cover lookup, time formatting, resampling, spoken-audio controls, settings)
and the `playing_page_init` redirect hook, while stock `ui/playing_page.bin`, `styles/playing_page.bin`,
and `demo` A-B markers stay byte-for-byte stock for AirPlay, DLNA, HiFi, Tidal, kill-switch and crash-guard fallback.

## Hook and lifecycle

`m1plus_playing_init` (hook 3 on `playing_page_init` `0x53ede4`) redirects local and Subsonic playback
from stock lists into standalone LVGL Now Playing (`lvplay_open_page` / `lvplay_open_radio`):

- **Gate.** Redirect runs only when `win != NULL`, `home_ready()` is true (crash marker armed or proven),
  `!home_off()` (kill switch absent), and `ctx` is an aligned pointer `>= 0x10000`.
- **Re-entry (`ctx->cls == 0xff`).** Checks `mclGetPlayType()`: AirPlay (`QP_STREAM_A`), DLNA
  (`QP_STREAM_B`), HiFi (`QP_STREAM_C`) and Tidal (`QP_STREAM_D`) pass through to stock; active radio opens `lvplay_open_radio()`, active music with
  `cc_playing()` opens `lvplay_open_page(0)`. On success `np_finish_redirect` closes the empty stock
  `playing_page` (immediately if opened, else on `EVT_WINDOW_OPEN`).
- **New playback (`ctx->cls != 0xff`).** AirPlay, DLNA, HiFi and Tidal pass through to stock. Otherwise calls
  `start_player(ctx->dq, ctx->idx, ctx->cls, ctx->mode)` and opens `lvplay_open_page(1)`. On LVGL open
  failure, falls back to `stock_playing_init_trampoline` with `cls = 0xff` so `start_player` is not
  called twice.
- **Boot resume (Memory Playback / Car Mode).** `stock_home_init_trampoline` opens `playing_page`
  before `home_boot()` writes the crash marker, so `home_ready()` is 0 and stock `playing_page` runs
  first. Once `hm_arm()` writes the marker, `hm_swap_player` ([home-guard](home-guard.md)) checks if
  the top main window is `playing_page` (and not AirPlay, DLNA, HiFi or Tidal), opens standalone LVGL Now Playing,
  and closes the stock page under the crash guard.
- **Stock Now Playing buttons (`patch/radionp.c`, hook 17).** `rn_backtoplayer` and `rn_open` are gated
  on the same `home_ready() && !home_off()` check: radio opens `lvplay_open_radio()`, active local /
  Subsonic playback opens `lvplay_open_page(0)`, and AirPlay, DLNA, HiFi, Tidal, kill switch, unready/tripped crash
  guard or open failure fall through to stock `on_backtoplayer_onclick`.

## Shared helpers and assets

`tools/mod_nowplaying.py` writes the `np_*` / `rn_live_*` PNG assets (`NP_IMAGES`) consumed by LVGL Now
Playing (`patch/lvgl/lvnow.c`, `patch/lvgl/lvinf.c`) and the Lock Screen (`patch/lockscreen.c`), and
provides the reference tone, cover corner, scrim and formatting models tested against C. Stock
`ui/playing_page.bin`, `styles/playing_page.bin` and `ui/dialog/playmore_dialog.bin` are unmodified.

`patch/nowplaying.c` provides:

- **Tone and cover lookup:** `np_tone` (`m1_tone`), `np_bar_color` (`m1_bar_color` over `m1_shade`),
  `np_hash`, `np_file_key`, `np_cover_file` (server, `/tmp/coverpic.jpg`, `/tmp/externpic.jpg`,
  audiobook fallback `np_book_cover`), `np_cover_parsed`, `np_cover_sig`.
- **Formatting and metadata:** `np_format_clock`, `np_format_remaining`, `np_stream_text` (Subsonic
  file size and redacted server host), `np_resampled` (Crossfade output rate `44.1 → 96 kHz`).
- **Spoken audio controls:** `np_speed_set`, `np_speed_step` (persists per-show/book speed and restarts
  player while active), `np_spoken_seek` (-15 s / +30 s clamped 5 s before end).
- **Settings:** `np_shrink_setting` / `np_shrink_toggle` (`nowplaying-shrink`, default on),
  `np_bar_setting` / `np_bar_toggle` (`nowplaying-bar`, default off), `np_pos_setting` / `np_pos_set`
  (`nowplaying-position`: 0 Off, 1 Track Position, 2 Audio Quality).

## Status bar

Settings > Now Playing > Status Bar (`nowplaying-bar`, `1` on, default off) controls whether LVGL Now
Playing shows the system status bar or claims the top 30 px (`lvn_over` in [lvgl-player](lvgl-player.md)).

## Episode notes page

While a podcast episode or audiobook part plays, LVGL Now Playing replaces the lyrics page with the
episode/chapter notes view driven by `patch/pcnotes.c` ([lvgl-player](lvgl-player.md),
[podcasts](podcasts.md)).

## Pins and safety

- Hook 3 pins `playing_page_init`'s three-word PIC prologue (`0x53ede4`) and resumes stock via
  `stock_playing_init_trampoline`.
- Hook 17 pins `on_backtoplayer_onclick`'s PIC prologue (`0x4cd82c`) and resumes stock via
  `stock_backtoplayer_trampoline`.
- AirPlay, DLNA, `/mnt/mmc/m1plus-off`, pre-boot/tripped crash guard (`!home_ready()`), and any LVGL
  open failure leave stock `playing_page` untouched with its original stock layout and styles.
