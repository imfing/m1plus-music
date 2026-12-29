# Battery History

**Sources:** `patch/batthist.c`, `patch/batthist.h`, `patch/power.c` (external power), `patch/battery.c` (the
start), `patch/lvextra_pages.c` (`lvbh_open`), `patch/lvgl/lvcard_extra.c` (charts).

Records the last 24 hours of battery level and what the player was doing. **Setting:** Settings > Battery >
Battery History opens its own page whose switch is off by default (`battery-history`,
[settings-files](settings-files.md)). Nothing is recorded, started or kept while it is off; turning it off
deletes the history.

## Recorder

- One detached thread, `bh_main`, exists only while the setting is on. It is not the status bar tick, which
  does not run in stock's standby. `bp_capacity` ([battery](battery.md)) calls `bh_poll`, which makes the thread
  when none runs (not with the kill switch; a failed create is retried). The thread ends when the setting file
  says off, after clearing the ring and unlinking the data.
- It samples every `BH_PERIOD`, waiting in 1 s `sleep` steps because `sleep` does not count a kernel suspend.
- `bh_request()` (the page) asks for a sample within a second; `bh_seq()` is the sample counter the page
  follows. There is one sampler: the UI thread never calls `bh_sample`.
- Inputs: wall clock (before 2020 is an unset RTC: nothing recorded), `CLOCK_MONOTONIC` and `CLOCK_BOOTTIME`,
  the backlight byte, `mclGetPlayStatus() == 2` (word `0xa0f354`), external power and the gauge
  (`battery_gauge`, every `BH_GAUGE`).
- External power is `pwr_external()` ([charging](charging.md#external-power)), not the `POWER_EXT` word, which
  is only updated on the status bar tick. `Not charging` counts as external, so a Charge Limit hold stays "on
  the charger".

## Time

On external power there is no kernel suspend. Per step, suspended time is the BOOTTIME delta minus the
MONOTONIC delta. Awake time gets the sample's state (screen on, playing with the screen off, idle). Suspended
time is idle known time spread over the buckets it covered, so unsampled buckets still say standby.

- Wall clock set forward by more than `BH_JUMP`: the skipped buckets stay gaps. Set back by more, or a bucket
  two or more behind the newest: the history is dropped. A small step back is ignored.
- Clocks going backwards or an unset RTC: a new baseline, no time made up. A reboot shows as gaps; a newest
  bucket in the future drops the file.

## Drops

On battery the seconds per state are summed since the last drop; a lower gauge reading gives the whole drop to
the state with the most (screen on, then playing, then idle on a tie). After a long enough standby
(`BH_SUSP_DROP`) the drop is idle's. On external power the sums are cleared, nothing is attributed and the
bucket is flagged charging.

## Ring and file

96 buckets of 900 s of wall clock (`struct bh_bucket`: level, charging / gap flags, known, screen-on and
playing time, drop per state). `/mnt/data/m1plus/battery-history.bin` (`BH_DATA`, magic `BHS1`, version 4) is a
header with the [since-charge](#since-last-charge) run and a checksum, then the ring; always 820 bytes. Written
with `m1_save` when a bucket opens (at most every 15 minutes; a power loss costs that much). Read once at thread
start; any failed check, including an older version, discards the file (no migration).

## Since last charge

A run kept in the file header, independent of the ring, so it can be longer than a day: when the charger was
removed, the gauge then, seconds playing (screen off), screen on and total (including standby), and the drop per
kind.

- A new run starts on the external-to-battery step. With no run yet, a baseline or a later sample that
  positively says Discharging starts one ("Recording since").
- On external power the run stands still and keeps its values. A reboot does not count off time. A clock set
  back drops the ring but not the run (the counters are durations). A bad file or the setting off clears it.

## Snapshot

`bh_snapshot` (`patch/batthist.h`) returns a copy of the ring (oldest first) and the run, or 0 while off or
with no open bucket. The ring is copied under a spin lock with no I/O inside.

## History page

`lvbh_open` draws the grouped-card page from `bh_snapshot`: the switch and note, a Since Last Charge summary
(only with a run), a Last 24 Hours level chart and an hourly Activity chart; press or drag a chart to inspect.
Before the first closed bucket it says history appears after 15 minutes. No widget is touched from the recorder
thread.

- The three kinds (Screen On, Playing / Screen Off, Standby) are exclusive. Standby is the rest of the total, so
  awake idle counts as standby, as in the ring.
- While the last sample says external power the summary is captioned Charging and shows the frozen last run.

**Cost:** off, one cached compare per tick. On, a few reads every 15 s, a gauge read per minute, one small write
per quarter hour.
