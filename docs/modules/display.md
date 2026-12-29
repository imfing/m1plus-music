# Display

**Sources:** `patch/display.c`, `patch/tracklamp.c`, `patch/tracklamp.h`, `patch/lvset.c`
(`lvset_brightness`), `tools/pod_pages.py` (`DISPLAY_PAGE`), `LOCKSCREEN_PINS`. Part of [settings](settings.md).

Settings > Display (`m1plus_display`) replaces stock's Display list and its four pages with one cards page:
brightness, Screen Timeout, Lock Screen (a link to [lockscreen](lockscreen.md)), Screen Rotation and LED Light.
Every state is stock's own; only the Dynamic LED setting is ours. Stock's pages stay under All System Settings
and show the same state. Stored values: [settings-files](settings-files.md#persisted-choices).

Each row repeats what stock's page handlers do, in the same order (value stored, saved, then the dependent
call). `test/pod/display.py` compares ours with stock's handlers in the emulator.

## Brightness

`lvset_brightness` does what stock's slider handlers do: store the word and call `toolSetBackLight` while the
slider moves, save `[SYSSET] LIGHTNESS` on release, restart the screen's countdown. Control Center's slider
uses the same function ([pulldown](pulldown.md)).

## LED Light and Follow Screen

- **LED Light** is stock's lamp mode `[SYSSET] ATMOSPHERELEDMODE`. Stock labels mode 1 orange, but the lamp is
  green, so the picker says Green. The picker (`m1plus_ledlight`: Off, Green, Blue, Dynamic) stores the mode,
  calls `write_int_config` and `reset_atmosphereled_rgb`. Blue from off is one step here.
- **Follow Screen** is stock's `LEDFOLLOWSCREEN` switch ("The light is off while the screen is off"). It stays
  usable while the lamp is off (stock hides it then).

## Screen Timeout

Stock's `[SYSSET] LIGHTTIME` with stock's five choices in stock's order. Choosing one stores, saves and resets
the screen's countdown.

## Screen Rotation

A switch; on = 180 degrees (stock's `ROTATEMODE`).

- A toggle repeats stock's four steps: store the word, save, `tk_set_lcd_orientation(0 or 0xb4)`, set the byte
  `scr_rotateflag`. Boot applies the word, and the boot logo follows it ([boot](boot.md)).
- The rotation is global: pages keep their 320 x 480 coordinates. Cover Flow's volume buttons swap with the
  word, as stock's key handler does.
- A dozen stock dialogs read `scr_rotateflag` and move themselves once. Nothing of ours reads it.

## Sample Rate

The fourth LED Light choice, **Dynamic**: the lamp shows the playing track's sample rate as a colour
(`patch/tracklamp.c`).

- Choosing it saves `led-dynamic` and sets stock's lamp mode to 0, so stock lights nothing. Choosing Off, Green
  or Blue saves `0`, lets the lamp go and then does the stock choice.
- While Dynamic is chosen a **Theme** row opens `m1plus_rgbtheme`: Ambient (Candle, Wave) and Sample Rate
  (Reference, Gentle Breathe, Heartbeat, Lighthouse; default Reference), with a note on the chosen palette.
  The sample-rate themes differ in palette and movement; Candle and Wave do not show the rate. Palettes,
  timings and movements are in `patch/tracklamp.c`. A theme's clock stands still while paused.
- **Opt-in:** off, the feature costs one compare of a cached int on the hook's path: no file, timer or write.
- **Hook 31** ([payload](payload.md)) wraps the idle handler's play-status call, returns its result unchanged
  and starts the module's timer when it is not running. All other work is the timer's (`TL_POLL_MS`,
  `TL_FAST_MS`, `TL_IDLE_MS`).
- **What it shows,** in order: stock's lamp for the radio and for a dark screen with Follow Screen on; the
  host's rate in USB DAC mode; else the player's rate. A DSD stream counts as its rate divided by 16.
- The lamp file is written only when a level differs from stock's lamp state, in stock's format. If stock
  changes the lamp under a playing track, the next tick writes the theme again.
- **Letting go:** when playback stops (after a short grace), shortly after a pause, with the kill switch, the
  radio, a dark screen with Follow Screen on, or another LED choice. The lamp then shows stock's mode-Off rule
  (red while external power is there and the battery is not full). While a track plays the theme wins over
  stock's red charging light.

## Limits

- The landscape Cover Flow and Cassette frames turn inside the portrait bitmap and map touch by hand. Nothing
  there reads the rotation word.
