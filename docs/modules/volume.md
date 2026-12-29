# Volume page

**Sources:** `patch/volume.c` (hooks, Key HUD), `patch/lvset.c` + `patch/lvgl/lvcard.c` (Volume page),
`patch/lvhost.c` + `patch/lvgl/lvcore.c` (Key HUD over LVGL pages), `tools/pod_pages.py` (`VOLUME_PAGE`),
`tools/mod_icons.py` (`vol_capsule`, `vol_ink`), `tools/pod_pins.py` (`VOLUME_PINS`, `VOLKEY_PINS`),
`tools/pod.py` (hooks 33 and 46).

Our LVGL Volume page replaces stock's full-page volume screen (`dialog/volume_dialog`) on a status bar tap;
stock's dialog opens when ours cannot. The hardware volume keys have their own HUD ([Key HUD](#key-hud)).

## Page

- A volume card (number, -/+, output name, capsule bar) over rows for Max Volume, Equalizer and Volume & Sound.
- "Max N" and the bar's tick show only while Max Volume is below 100 and the output is not Bluetooth: stock
  does not apply Max Volume there.
- The rows, the Settings rows for the same pages, the Control Center Equalizer tile and the status bar tap all
  open through `pd_open_page` (`patch/pulldown.c`), so a picker is never doubled. What a page "opened" is
  recorded (opener table, [pulldown](pulldown.md)), so Back returns to where the user came from.
- **Entry:** a tap on the top 42 px of any page (x 80 .. 269) calls `vol_tap_open` (hook 33, tap only, never
  reads the kill switch). It does nothing while a page draws in the bar's place (`lvh_own_top`) or with
  Settings > Buttons & Power > Tap for Volume off (`volume-tap`, default on). When stock's volume dialog is
  the window in front, stock's call runs.
- **Writes:** keys, buttons and the bar go through `lvs_vol_set` (`patch/lvset.c`), not stock's dialog code.
  It applies Max Volume off Bluetooth and syncs the headset on Bluetooth. A drag saves only when it ends.
- **Keys:** the page hears the hardware volume keys before stock does, so `lvs_on_key` applies the gates of stock's
  dialog itself: `ROTATEMODE` swaps the keys, and Button Lock (Volume or Both) holds them while the screen is off.
- The page polls (`LVSET_POLL_MS`), so a volume change made elsewhere shows.

## Key HUD

Stock's modal strip is not used: its asset has `highlight="default(alpha=0)"`, so AWTK paints a snapshot of
the screen under it (Now Playing's progress, lyrics and the clock freeze) and the dialog grabs input for 3 s.
Hook 46 (`vol_key_open`, `VOLKEY_SITE` `0x4cdee0`, [addresses](addresses.md)) replaces the
`navigator_to_with_context("dialog/volume_dialog", 1)` call of `on_wm_keyup_fun`; the three loads of a0
before it (`0x4cdebc`, `0x4cded4`, delay slot `0x4cdee4`) are nops, so the hook gets the key event. Stock's
backlight / key-lock gates and `ROTATEMODE` key swap have already run. It does not read the kill switch: its
fallback is stock's call.

- **Fallback:** not a volume key, a dialog or popup in front, or no HUD: stock's call. That is decided before
  the step, so a fallback never steps. Our Volume page and Cover Flow (Volume Buttons on) take their keys
  first, so no HUD shows there.
- **Step:** stock's own (`VOLP_ADD` / `VOLP_DEC`, then `VOLP_STOP` to remove the 3 s auto-close timer they
  add), with a view as the "window". Stock's refresh looks up the dialog's widget names (`vol_label`,
  `vol_slider`, ...) in it and finds none; a real page must not be passed, since the Max Volume and Boot
  Volume pages carry those names. `volume_showpage` is not written.
- **Drawing:** over an LVGL page, `lvh_volhud` draws on LVGL's top layer (only with the screen lit). Over an
  AWTK window, the insensitive view `pod_volhud` over the navbar row (`vh_paint`, `VH_*`).
- **AWTK view lifetime:** the timer only hides it; it goes with its window, or is destroyed from the key
  handler (never from its own callbacks) when a press lands on another window. `vh_gone` frees its bitmaps.
- No global paint hook and no main-loop work.

## Constraints

- Stock widget names are kept; hidden widgets are insensitive.
- Round shapes on AWTK views come from baked images (a small or translucent `round_radius` view renders
  square on the device).
- The page is a normal window, not modal: the hook returns at once.

## Stock facts

**Openers of `dialog/volume_dialog`** (name string `0x74df08`; window name `0x74df20`). The status bar tap is
hook 33: `on_wm_tsup_fun` `0x4cdb7c` (`widget_on(wm, 0x103)` from `home_page_init`, every page, not
boot-reachable) calls `navigator_to_with_context(name, 2)` `0x4d207c`, which opens the dialog modally; ours is
a plain `window_open`. Stock's gates: `standby_mode` `0xa0a100` != 2, `boot_guidestep` `0xa0b470` <= 0,
`carmode_startflag` `0xa0a0fc` != 2, event x in 80 .. 269, event y and `pressdown_y` `0xa0a150` < 42. The
volume keys (`0xdc` / `0xdd`, `on_wm_keyup_fun` `0x4cdc4c`, site `0x4cdee0`, hook 46) open it with ctx 1:
stock never steps the volume there, the dialog does when it receives the key (the first press only shows the
strip). `0x4cdfa0` and `0x4e7e28` close it when it is the top window.

**Stepping:** inc `0x47e968` / dec `0x47eacc` step by 1 (guards `volume < 100` and `< max_volume`,
`volume > 0`; on Bluetooth `btsource_volume`, no Max Volume), call `set_devicevolume`, save `VOLUME` /
`BTVOLUME`, refresh, add the dialog's 3 s auto-close timer (`0x47e88c`, callback `0x47e090`; `0x47e458` stops
it) and call `reset_poweroptions_timer`. The refresh `0x47e0c4` looks every widget up by name, null-checked.
The words: `volume` `0x98119c`, `btsource_volume` `0x981198` (used while `headset_output` `0xa0a130` == 2),
`max_volume` `0x981194`.
