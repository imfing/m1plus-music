# The battery art

**Sources:** `tools/battery_art.py`, `tools/mod_battery.py`, `tools/statusbar.py`, `tools/mod_lockscreen.py`;
`patch/battery.c`, `patch/battery.h` (hook 8, [payload](payload.md)); `BATTERY_PINS` in `tools/pod_pins.py`.

The status bar and lock screen battery: the art, the optional percentage, charging and low states. The
[Charge Limit](charging.md), [Battery History](batthist.md) and
[automatic scrobble upload](scrobble.md#automatic-upload) run on the same status bar hook, independently of
Battery Percentage.

## One battery

The app swaps `img_battery`'s image (`bar_power`, `bar_charge`, `bar_lowpower` at capacity 0 only) and feeds
`pgbar_battery` the capacity. The fill is drawn under the image, so the image is only the body's rim and nub.
The look is iOS's solid battery: a grey body with the level in white, green with a bolt while charging, a red
rim and sliver when low. Geometry and colours are in `tools/battery_art.py`. The stock pull-down's bar copy (the
fallback dialog) has the same widgets; Control Center shows no battery.

Stock has no real number: `get_battery_capacity` buckets the voltage into steps of 20.

## The percentage

**Setting:** Settings > Battery > Battery Percentage, off by default (`battery-percentage`,
[settings-files](settings-files.md)). On, the battery shows the AXP2101 gauge's charge as a number, and the
fills use the same value. Accuracy is the gauge's own estimate.

- **Hook 8** replaces the `jalr` of `get_battery_capacity` in the status bar's 1 s timer with `bp_capacity`.
  Stock's function runs first, so its side effects (USB and charge state, power timers, RGB LED) are untouched.
  Then, with the setting on, no kill switch and a valid gauge reading (an integer 0..100), `power_capacity` is
  overwritten. The `platform_init` and power-off calls stay stock.
- **Charging:** stock adds 10 per call to `power_capacity` as an animation; the real value replaces it each
  tick.
- **Cost:** off, one `access` and a cached flag (read once; a hand edit applies after restart). On, one gauge
  read and a few lookups per second. No allocation, timer or thread. Not on the boot path.

## BP_LOW

Stock chooses `bar_lowpower` only for `power_capacity <= 0`. The other readers of 0 (the power-off page's low
battery screen, update and OTG refusals) never shut down or open a page.

- With the setting on, `power_capacity` is stored as 0 at a reading of 5 % or less on battery (`BP_LOW`), and
  whenever stock's bucket is 0. These are stock's low-battery behaviours, from 5 % instead of below 3.535 V.
- The hook stores 0 only when stock would reach that test, so a charging battery keeps the real value. The label
  always shows the real number.

## A zero gauge

An uncalibrated gauge can read `0` on a healthy battery (issue 19). On `0`, `battery_gauge` also reads
`voltage_now` and believes it only below `BP_EMPTY_UV` (stock's bucket-0 level); else the reading is unreadable
(`-1`). `power_capacity` is no witness: while charging it holds stock's animation, which wraps to 0. On `-1`
stock's look stays with the label hidden, the [Charge Limit](charging.md) releases its hold and
[Battery History](batthist.md) records unknown.

## The label and charging

`pod_pct` (and `_dd` on the fallback pull-down, `_lk` on the lock screen) is a hidden, insensitive label over
the body (`battery_parts` in `tools/statusbar.py`). The number has no `%`.

- The digits are black on a lightened body (`pod_pct_bg`); while charging they are white over the darker grey,
  moved left to make room for a small bolt (none for `100`).
- The charging look (`pod_chg_lvl`, `pod_chg_bolt*`) shows with or without the percentage. `bp_charging` repeats
  stock's test: `POWER_EXT` 1, not the USB DAC no-charge case, `PMUCHARGE_STATUS` not 2 (full).
- `bp_face` sets all of this on the status bar tick; `bp_pulldown` and `bp_lock` set their page at init (not
  with the kill switch). The pull-down and lock screen feed their white level on their own timers, so it can lag
  by up to a second.
- With the kill switch a charging battery looks normal.
- On the lock screen the label and grey are children of `view_timeinfo`, so Show Time off hides them with the
  gauge.
- The contrast scan (`tools/mod_theme.py` `DRAWN_OVER`) rates the digits against the lightened body.

## The wake repaint

The framebuffer is blanked while the screen is dark, so what the UI draws then never reaches the panel. In
stock's `screen_action` (`0x4e7630`) the `toolSetBackLight` calls at `0x4e7658` (on) and `0x4e7688` (off)
become `bp_light_on` / `bp_light_off`. On wake (without the kill switch) `bp_light_on` runs
`show_sysbar_face(0)`, invalidates, lays out and paints the window manager, then turns the backlight on, so the
first frame is fresh (about 34 ms per wake). While dark, `bp_capacity` still runs the Charge Limit, history and
scrobble ticks but skips the faces. With the kill switch both hooks are plain `toolSetBackLight` calls.
