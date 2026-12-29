# Buttons & Power

**Sources:** `patch/keyspower.c` (getters, setters, hooks 35, 44, 45), `patch/m1plus.c` (wiring),
`tools/pod_pages.py` (`KEYSPOWER_PAGE`), `tools/pod_pins.py` (`KEYSPOWER_PINS`, `KEYS_PINS`, `TAPWAKE_PINS`,
`HOLDSEEK_PINS`, `HOMESWIPE_PINS`), `tools/pod.py` (`pod_keys_site`), `tools/savepower.py`.

Settings > Buttons & Power (`m1plus_keyspower`) is one cards page replacing four stock controls, as
[Display](display.md) does: stock's state words and config saves, no row opening a stock page. Sleep Timer is
[its own page](sleeptimer.md); Screen Rotation is on [Display](display.md). Stock's pages stay under All System
Settings and show the same state. The emulator tests require the same final state and the same
`write_int_config` / `reset_poweroptions_timer` calls, in order, as stock's handlers.

Every value is read when the page is drawn and when it comes to the front, so changes made by the Control Center
tile or stock's pages show on return.

## Controls

| Control | Stock state (`[SYSSET]`) | Ours |
|---|---|---|
| Button Lock | `LOCKFLAG`, `LOCKMODE` | picker: Off, Volume, Buttons, Both |
| Tap to Wake | `DOUBLEWAKE` | picker: Off, Single Tap, Double Tap; plus `double-tap-wake` |
| Swap Prev / Next | none | `buttons-swap` |
| Hold to Seek | none | `buttons-seek` (default on) |
| Tap for Volume | none | `volume-tap` (default on; [volume](volume.md)) |
| Swipe Up for Home | none | `home-swipe` (default on) |
| Auto-Standby | `STANDBYMODE` | switch (300 s fixed) |
| Auto-Shutdown | `SAVEPOWERMODE` | picker: Off, 1, 3, 5, 10, 20, 30, 60 min |
| Car Mode | `CARMODE` | switch |

Our files are in `/mnt/data/m1plus/` ([settings-files](settings-files.md)).

## Behaviour rules

**Button Lock.** Mode 1 locks volume only, 2 buttons only, 3 both; the word is clamped to 1..3 (default 1).
Locks matter only while the screen is off. Stock's rows are not in key order (choice 1 = Volume, 2 = Buttons,
3 = both). Off is stock's switch (flag 0, save `LOCKFLAG`, mode kept); a mode is stock's two clicks (switch if
off, then the choice). The gates read byte and word on every key, so a change is live. The Control Center tile
`system_keylock` writes the same byte.

**Tap to Wake.**

- **Off:** `DOUBLEWAKE` 0 and `double-tap-wake` 0; `disable_fb` powers the touch IC off.
- **Single Tap:** `DOUBLEWAKE` 1. The touch driver (`/sys/class/tpconfig/ges_control`, `ges_switchflag`) wakes
  the screen on `ges_state`. Whether stock's gesture mode takes one tap or two is decided by the touch IC
  (stock names it from board strap `PA02`). If stock's byte is on, Single Tap wins (`disable_fb` branches on
  `doublewake_flag` first).
- **Double Tap:** software double tap while the screen is off, not in deep standby. `DOUBLEWAKE` stays 0.
  - Hook 44 (`kp_tp_power`, for `tp_power` in `disable_fb` / `enable_fb`) keeps the touch panel powered. With
    `DOUBLEWAKE` 0, `into_standby` still lets `goodix_ts_suspend` power the IC off.
  - Hook 45 (`kp_ts_dispatch`, in the `/dev/input/event3` thread `tslib_run`) passes touches straight through
    while the screen is lit (no file or timer calls). While dark it swallows all pointer events and turns two
    short stationary taps into a synthetic `KEY_POWER`, matching stock's wake path.
  - A press still active when the screen goes off gets an `EVT_POINTER_ABORT` on the UI thread
    (`idle_queue`), so no hold timer or click fires, and its release does not count as a tap.

**Auto-Standby and Auto-Shutdown.**

- Standby: with no playback and Car Mode off, after 300 s. Shutdown: after the chosen time, to the Power Off
  page.
- They are mutually exclusive: turning one on turns the other off, saved in stock's order. Stock's default is
  standby on, shutdown off.
- Setters repeat stock's clicks one at a time (`kp_standby_toggle`, `kp_shutdown_set`). The longer durations
  have no stock click: stored, saved and counted as a stock choice is.
- **Longer durations** (words 5..7: 20, 30, 60 min) are not stock's. `tools/savepower.py` makes demo take them
  with pinned word edits, no payload code, so they work with the kill switch: `setsavepower_time` (`0x4d8134`)
  is rewritten in place (stock's table at `0x74fe6c` cannot grow), `config_init`'s clamp (`0x4e64c0`) keeps
  0..7, and `to_poweroptions` already counts any positive value. Stock's page shows no tick for 5..7. Stock
  firmware reads a saved 5..7 as Off, and Auto-Standby is then off too.

## Car Mode

Stock's byte `car_mode` (the System Settings list's row 6). `kp_car_toggle` stores the byte, saves `CARMODE`
and clears `carmode_startflag`, as stock does. On, the last track resumes at start, and Auto-Standby,
Auto-Shutdown and USB connections are ignored. The byte is read live by the countdowns, `check_usb_status`,
`check_otg_status`, `home_page_init` and memory play.

## Swap Prev / Next

Off by default. On, the physical previous and next buttons trade places.

- **Hook 35.** Stock reads the three track buttons in the input thread of `/dev/input/event1` (`0x63ba70`) and
  maps the Linux code through the table `0x760054` (`KEY_PREVIOUSSONG` to `0xd6`, `KEY_NEXTSONG` to `0xd7`).
  The hook replaces that load and store with `j pod_keys_site`, which calls `kp_key_map` and resumes at
  `0x63bdd0`.
- **One mapping per press.** The mapping is chosen at a key down while neither track button is down and kept
  until both are released, so a toggle mid-press cannot split a press or make both keys send the same code. A
  lost key up keeps the old mapping until that button's next key up.
- Everything after it is stock's (Button Lock, Now Playing). Screen Rotation's own swap still applies on top,
  so the upper button is next in both orientations. Volume keys and Bluetooth / remote controls are not
  swapped.
- **Thread rules.** `kp_key_map` runs on the input thread and calls no stock function. The setting is one word
  (0 unread, 1 off, 2 on) with atomic access; the input thread publishes its first read with a compare-and-swap
  from 0, so a stale read never overwrites a toggle. With the kill switch present the press is stock's.

## Hold to Seek

On by default. Stock's prev/next long-press scrub exists only on `playing_page` and applies at release, so
elsewhere or with the screen off a hold does nothing, then skips.

- `kp_seek_boot` (from `home_boot`, inside the crash guard, no binary hook) registers key down, long press and
  key up handlers on `window_manager()`. A long press seeks with `mclSetSeek` immediately and repeatedly, faster
  after a few ticks. The repeats and the release return `RET_STOP`, so no track is skipped.
- With the screen lit on `playing_page` stock's scrub stays in charge. While dark it respects Button Lock,
  clears stock's long-press flag (`0xa0b6b0`) and needs active playback. Stopped, Internet Radio, DLNA,
  Bluetooth receiver, Power Off, Wi-Fi Transfer and the kill switch pass through.

## Swipe Up for Home

On by default, read once. Stock keeps a press's y in `BEFORE_PRESS_Y`; from 450 down it holds back the moves and
goes Home for an upward lift ([coverflow](coverflow.md)).

- `kp_home_boot` (from `home_boot`, no binary hook) registers `kp_home_drag` for pointer move and up on
  `window_manager()`. This AWTK puts a new handler at the head of the list, so ours runs before stock's. A press
  handler would run before stock stores the y.
- Off clears the word when it is 450 or more, so the bottom edge scrolls and drags like the rest. With the kill
  switch the swipe is stock's.

## Labels

Stock's translations of these rows are unusable (e.g. `keylock_volume` is "album" in Korean), so the rows are
our own keys in `pod_i18n.TEXT`; `Button Lock` and `Off` are stock's. `test/pod/i18n.py` checks that every row,
title and note fits in all 13 languages.
