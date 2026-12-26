# Battery History

**Sources:** `patch/batthist.c`, `patch/batthist.h`, `patch/power.c` (external power), `patch/battery.c` (the start); the page: [History
page](#history-page). **Setting:** Settings > Battery > **Battery History**, a row (On or Off, chevron; `ACT_BHPAGE` 190) opening its own page, whose first card is the switch, **off by
default**, `/mnt/data/m1plus/battery-history` (`1` on; [settings](settings.md)); note "Keeps the
last 24 hours of battery level and use. Turning it off deletes them." while it is off and "Turning it off deletes the history." while it is on (`ACT_BATTHIST` 188; `m1plus_batthist`, `BATTHIST_PAGE`).

Records the last 24 hours of battery level and what the player was doing, for the History page
(below). Nothing is recorded, started or kept while the setting is off.

## Recorder

One detached thread, `bh_main`, exists only while the setting is on. It is **not** the status bar
tick: `show_sysbar_face` (hook 8) returns early in stock's standby (with the screen merely dark it keeps
ticking, as the wake probe's logs show). `bp_capacity` (hook 8, [battery](battery.md)) calls `bh_poll` after the
Charge Limit's tick, only without the kill switch: a cached state compare while off, otherwise it
makes the thread when none runs (a failed `pthread_create` is retried after 30 ticks). The switch
starts it too. The thread ends when the setting file says off (the switch, or Reset All Settings
deleting it), after clearing the ring and unlinking the data; a switch turned on again meanwhile
is seen under the lock that ends the thread.

The thread waits `BH_PERIOD` (15) s between samples in 1 s `sleep` steps: `sleep` does not count a kernel
suspend, so one long sleep would end up to 15 s late after a wake. `bh_request()` (the History page, never a
sampler of its own) sets a flag the wait checks at each step: the next sample is taken within a second
instead of at the end of the period, and the wait starts over after it. `bh_sample` bumps a sample counter
(`bh_seq()`, under the lock) that the page's timer follows. There is one sampler: the UI thread never
calls `bh_sample`.

Every sample (`bh_sample`) reads:

| Input | Source |
|---|---|
| Wall clock | `time()`; before 2020-01-01 it is an unset RTC: nothing recorded |
| `CLOCK_MONOTONIC` (1), `CLOCK_BOOTTIME` (7) | `clock_gettime`; without BOOTTIME it stands in for it (a long step is then a clock jump, never standby) |
| Screen | `m1_screen_lit()`, the backlight byte (`backlight_status`, [addresses](addresses.md)) |
| Playing | `mclGetPlayStatus() == 2`: `lw v0, 0xa0f354` (pinned in `tools/pod_pins.py`, `0x5d6018`), a plain word load, also read by the lock screen, VU page and tracklamp; radio's status is reconciled into it ([radio](radio.md)) |
| External power | `pwr_external()` ([charging](charging.md#external-power), `patch/power.c`): `battery/status` (`Charging`, `Full`, `Not charging` = external, `Discharging` = battery), `usb` / `ac` `online`, and the raw PD17 level; any source saying external wins, no answer at all (`Unknown` status and nothing else) keeps the last one |
| Gauge | `battery_gauge()` (`/sys/class/power_supply/battery/capacity`), every `BH_GAUGE` (60) s of BOOTTIME and at once after a standby |

External power is not the `POWER_EXT` word (`0xa0a118`): that word is only updated by
`get_battery_capacity` on the status bar tick, which does not run in standby. The shared reading
looks at every source, so an `Unknown` status text with another source saying external is still a
charge. `Not charging` counts, so the Charge Limit's hold stays "on the charger".

### Time

On external power `CLOCK_BOOTTIME` equals `CLOCK_MONOTONIC` (no kernel suspend).

Per step: `awake` = BOOTTIME delta minus `suspended`; `suspended` = BOOTTIME delta minus
MONOTONIC delta (MONOTONIC stops in suspend; at least `BH_SUSP` 5 s counts). The awake part gets
the sample's state (screen on over playing with the screen off over idle) and goes into the bucket
of the wall clock now. The suspended part is idle known time, spread over the buckets of the wall
span it covered (anchored at the sample), so buckets nobody sampled still say "standby". Times
are stored in units of 8 s with the remainder carried.

- Wall minus BOOTTIME more than `BH_JUMP` (120) s ahead: the clock was set forward; the buckets in
  between stay gaps and only the BOOTTIME delta counts. More than that behind, or a bucket number
  two or more behind the newest: the history is dropped (a small step back is ignored).
- MONOTONIC or BOOTTIME going backwards (not the same run) or an unset RTC: a new baseline, no time
  made up. The first sample of every baseline opens its bucket and reads the gauge.
- A reboot is found from the file: its newest bucket is older than now, the buckets between are
  gaps (`BH_F_GAP`); a newest bucket in the future drops the file.

### Drops

On battery the seconds per state (screen on, playing, idle) are summed since the last drop. A gauge
read lower than the last gives the whole drop to the state with the most seconds (screen on, then
playing, then idle on a tie), and clears the sums. With `BH_SUSP_DROP` (30) s or more of standby
since the last gauge read the drop is the standby's (idle). On external power (any sample of the
bucket, or the charger having ended inside the interval's first bucket) the sums are cleared,
nothing is attributed and the bucket gets `BH_F_CHG`; a rise is just a new level.

## Ring and file

96 buckets of 900 s of wall clock (UTC; number = wall / 900, slot = number % 96), 8 bytes
(`struct bh_bucket`):

| Byte | Field |
|---|---|
| 0 | `level`: the gauge at the end of the bucket, 0..100, `0xff` unknown (a new bucket starts with the last level) |
| 1 | `flags`: 1 `BH_F_CHG` charging seen, 2 `BH_F_GAP` no data (power off, clock jump, not recorded yet) |
| 2 | `on`: screen on, units of 8 s |
| 3 | `play`: playing with the screen off |
| 4 | `cov`: known time (sampled or standby seen); `on` and `play` are parts of it, the rest is idle / standby |
| 5, 6, 7 | `d_on`, `d_play`, `d_idle`: percent the gauge fell, attributed to the screen on / playing / idle and standby |

`/mnt/data/m1plus/battery-history.bin` (`BH_DATA`): `magic "BHS1"`, `version` 4 and `count` 96
(u16 each), `head` (the newest bucket's number), the [since-charge](#since-last-charge) fields
(`unplug_at`, `unplug_lvl`, `sc_play`, `sc_on`, `sc_total`, `sc_d_on`, `sc_d_play`, `sc_d_idle`, `since_on`, u32 each), a checksum, then the ring in slot
order: **820 bytes, always** (a 52 byte header; an older version, such as the 804 byte version 3, is discarded like any bad file, no migration). Written with `m1_save` (tmp, fsync, rename) when a bucket has just
been opened, so at most every 15 minutes; a power loss costs the open bucket and up to 15 minutes of the
since-charge counters. Read once at the
thread's start; magic, version, size, checksum, head not before 2020 (`unplug_at` may be after it: a clock set back keeps the run),
`unplug_lvl` 0..100 or unknown, `sc_play` + `sc_on` not above `sc_total`, `since_on` 0 or 1, each `sc_d_*` at most 100, no counters (or `since_on`) without an `unplug_at`
and every bucket value are checked, otherwise the file is discarded. A write that finishes after
the setting went off deletes its file again.

## Since last charge

The 24 hour charts cannot say how much was played since the player was unplugged, which may be longer than
a day, so the file header keeps a run that is independent of the ring:

| Field | Meaning |
|---|---|
| `unplug_at` | wall time the charger was last removed; 0 = no run yet (no removal seen and recording did not start on battery: nothing counts) |
| `unplug_lvl` | the gauge then (the last reading when that sample did not read it; `BH_NONE` unknown) |
| `sc_play` | seconds on battery since then with the player playing and the screen off (same precedence as the bucket's state: screen on, then playing, then idle; the three kinds never overlap) |
| `sc_on` | seconds with the screen on |
| `sc_total` | all known seconds on battery: awake plus standby, so idle and standby are in it |
| `sc_d_on`, `sc_d_play`, `sc_d_idle` | percent the gauge fell since `unplug_at`, attributed exactly as the buckets' drops are (screen on / playing with the screen off / idle and standby), each capped at 100 |
| `since_on` | 0 = the run began when the charger was removed; 1 = it began at the first sample that said Discharging with no run (recording started on battery) |

The external power to battery step (`bh.chg` 1 to 0, in `bh_account`) starts a new run: the counters (the three times and the three drops) go
to 0, `since_on` is 0 and `unplug_at` / `unplug_lvl` are set (that step's own time is still the charger's). A baseline (the first sample, a reboot, a clock rebase) with no run and a status text that positively
says Discharging (not unreadable, not external power) starts one too: `unplug_at` is that sample's wall time,
`unplug_lvl` its gauge, counters 0, `since_on` 1. So does a later sample that is the first to say Discharging
while there is no run (the status was unreadable until then): the run begins after that step, with the last gauge
reading. Every run's start clears the seconds summed for the [drops](#drops), so only the run's own time attributes them. A sample that already has an `unplug_at` leaves the run untouched. Awake time follows
the sample's state (`playing`, `lit`), the suspended part goes into `sc_total` only. On external power they stand
still and keep their values. They are saved with the bucket-open write and read back with the ring; a reboot does
not count the time the player was off, and a reboot on the charger keeps the old run until the next unplug. A clock
set back drops the ring but **not** the run (`bh_clear_ring`: the counters are seconds, not wall time); a missing or
bad file and the setting off clear it (`bh_clear`).

## Snapshot

`int bh_snapshot(struct bh_view *out)` (`patch/batthist.h`): 1 and the view, or 0 with `out`
zeroed when the setting is off or no bucket is open. The ring is copied under a spin lock (a few
instructions, no I/O inside; the thread's end reads the setting file under it). The view has the
96 buckets oldest first (`b[95]` is the open one, `head` its number) and the run: `unplug_at`, `unplug_lvl`, `level`
(the gauge now, the open bucket's), `since_on`, `sc_play` / `sc_on` / `sc_total` and `sc_d_on` / `sc_d_play` / `sc_d_idle`. `lvbh_refresh`
(`patch/lvextra_pages.c`) is its caller. `unsigned bh_seq(void)` is the number of samples taken (a plain read).

## Cost

Setting off: one cached compare per status bar tick. On: the thread's wakeup every 15 s, in 1 s sleep steps (two
`clock_gettime`, one status read, the backlight byte and play word), a gauge read per minute, a
820-byte write per quarter hour; ring and state about 1 KB of `.scratch`.

## History page

**Sources:** `patch/lvextra_pages.c` (`lvbh_open`) + `patch/lvgl/lvcard.c` + `patch/lvgl/lvcard_extra.c`
(`LVC_CUST_BHSUM`, `LVC_CUST_BHLVL`, `LVC_CUST_BHACT`).

The page (`POD_BATTHIST_PAGE`) is opened by the Battery page's Battery History row (a value row like
Charge Limit: `row_value` writes On or Off, and the Battery page refreshes as it comes back in front).
`lvbh_open` opens the LVGL grouped-card page ([lvgl](lvgl.md#settings-and-grouped-cards)), which draws
the Since Last Charge summary card (`LVC_CUST_BHSUM`), the interactive 48-bar level chart
(`LVC_CUST_BHLVL`) and the 24-bar activity chart (`LVC_CUST_BHACT`) from `bh_snapshot`, calling
`bh_request()` on open/foreground and polling `bh_seq()`. No widget is touched from the recorder thread.

| State | Shown |
|---|---|
| Setting off | the switch and long explanation note |
| On, no closed bucket with data (`b[0..94]`; the open one does not count) | the switch, short note and "Battery history appears after the first 15 minutes." |
| On, data | everything below; the Since Last Charge header, card and note only with an `unplug_at` |

Items, in page order: the switch row and its note; header "Since Last Charge", its custom summary
card (`LVC_CUST_BHSUM`, 256 px) and note "Estimated from the battery gauge." (only when `unplug_at`
is set); "Last 24 Hours" and the 48-bar level chart (`LVC_CUST_BHLVL`, 166 px, press/drag inspects
a 30-minute bucket with clock and percentage); "Activity" and the 24-bar stacked hourly chart
(`LVC_CUST_BHACT`, 176 px, with translated `TR("%dm")` 60m / 30m right-axis labels and press/drag
hourly inspection).

**The three kinds** (Screen On, Playing / Screen Off, Standby) are exclusive everywhere: light,
mid/accent and dark fills in the summary bar, legend and hourly bars. Standby is the rest:
`sc_total - sc_on - sc_play` (awake idle counts as standby, as in the ring).

**Since Last Charge card:** caption ("Unplugged …", "Recording since …" or "Charging …"), total on
battery `sc_total` formatted via `TR("%d h %d min")` / `TR("%d h")` / `TR("%d min")`, right-aligned
battery remaining (`%s left`), stacked horizontal breakdown bar, and three breakdown rows (Screen On,
Playing / Screen Off, Standby) showing duration and estimated gauge drop (`~%u%%`).

While the last sample says external power (`bh_view.chg`) the caption is "Charging, 72%" (or
"Charging" when `BH_NONE`) and the rest of the card stays as the frozen last run. Otherwise the
caption is "Unplugged 21:25, 100%" or "Recording since 14:05, 85%" (`since_on == 1`). Local clocks
follow 24-Hour Time, using "yesterday %s" for the previous local day and `MM-DD` earlier.

| Chart | Bars | Colours |
|---|---|---|
| Level | 48 of two buckets (`b[2j]`, `b[2j+1]`), 5 px apart, 3 wide; later bucket's level, else earlier's | neutral grey; green when charging (`BH_F_CHG`); red at 20 % or less on battery |
| Activity | 24 of four buckets, 10 px apart, 8 wide; Screen On bottom, Playing Screen Off top | charging buckets count |

Axis labels: level 100% / 50% / 0%; activity `TR("%dm")` for 60 and 30 plus `0`. Four evenly spaced
hour ticks (`0, 24, 48, 72`) use local clock labels (`HH:MM` or `h:mm AM/PM`). The page refreshes on
open, foreground, toggle, and whenever `bh_seq()` advances.
