# Date & Time

**Sources:** `patch/datetime.c` (page), `patch/timezones.c` (zone hooks), `tools/timezones.py` (table, order,
pins), `tools/autotime.py` (RTC edits), `tools/pod.py` (`patch_timezones`), `DATETIME_PINS` in
`tools/pod_pins.py`.

Settings > General > Date & Time is our page for what stock keeps under All System Settings > `system_time`: Set
Automatically, Time Zone, manual date and time, 24-Hour Time. All state is stock's (`[SYSSET] AUTOSYNCTIME`,
`TIMEZONE`, `TIME24H`); stock's pages stay and show the same. No new hook for the page.

## Rules

- The Date and Time sub-pages edit a copy in memory (years 2022 to 2050; the day is clamped to the month); Set
  Date / Set Time write the clock, each keeping the other half, with the five numbers stock passes to
  `set_systime`.
- With Set Automatically on, Date and Time are dimmed and `dt_apply` refuses.
- Time Zone is always live, so someone without Wi-Fi can pick one (stock builds the rows only with auto on, but
  that is layout only). Choosing stores `time_zone`, saves and calls `select_timezone`.
- 24-Hour Time stores the byte, calls `change_time24h_12h` and saves. Lock screen and pull-down read the byte
  when they open ([lockscreen](lockscreen.md#the-clock), [pulldown](pulldown.md#the-hooks)); 12-hour times have
  no leading zero.
- `set_systime` runs `system()` twice, so the page freezes briefly, as stock does.

## Stock flows

- **Set Automatically** stores the byte and the need-sync flag and saves. `networktime_adjust_thd` acts on the
  flag once Wi-Fi is up: `ntpdate` against four servers, clearing the flag even if all fail, then
  `toolsSetRtcTime`.
- **Manual:** `set_systime` calls `date -s` then `hwclock -wu`.
- **Boot:** `platform_init` runs `hwclock -s` after `config_init` exports `TZ`.

## Time zones

43 zones (stock 27), listed west to east; the saved index maps to a `TZ` value from `tools/timezones.py`
(`ORDER`, `TIMEZONES`).

- Indices 0-26 keep stock's order so a saved zone keeps its meaning; 27-42 are added. Some stock zones are
  corrected for current rules; POSIX strings stand in where the rootfs tzdata is out of date.
- Labels are English in every language (stock's translations named the old zones) and show the standard offset.
- Stock's `config_init` turns an index of 27 or more into 22 (Shanghai); ours keeps indices below 43.

### Hooks

`tools/timezones.py` (`PINS`, `edits`) pins and patches: `select_timezone`'s prologue (to `tz_select`), the
config clamp, and the picker's row count, builder, labels and row height.

- `tz_select` uses our table for an index below 43 without the kill switch, else stock's function. It runs at
  boot and after a tap. **With the kill switch, or on a stock build, a saved index of 27 or more is Shanghai.**
- The picker edits are static words; the kill switch affects only `tz_select`.
- No `tzset` follows `setenv`: `localtime` re-reads `TZ`, `localtime_r` does not.

## Clock and RTC

`tools/autotime.py` makes the RTC hold UTC with two same-length string edits (stock bytes and neighbours
pinned): `hwclock -w` to `-wu` (`toolsSetRtcTime`) and `hwclock -s` to `-su` (boot, `toolsGetRtcTime`).

The read must change too: the M1 kernel has no `hctosys`, the player runs `hwclock -s` itself after exporting
`TZ`, and the rootfs has no `adjtime`, so without `-u` a UTC RTC would be read as local time.

`config_init` copies the default `config.ini` (`AUTOSYNCTIME=1`, `TIMEZONE=22`) only when none exists, so a
fresh device has auto time on; a saved 0 or a missing key is off.

## Limits

- An RTC last written by stock holds local time, so after installing the clock is off by the zone offset until
  the next sync or manual set.
- The sync runs once per connection event, not periodically.
- Stock `time_t` is 32-bit (2038).
- BusyBox ash may not support the `&>` in stock's `ntpdate` command; left as in stock.
