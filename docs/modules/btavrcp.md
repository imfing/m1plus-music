# Bluetooth AVRCP Metadata

Registers a read-only MPRIS media player (`/org/m1plus/player`) with stock `bluetoothd` over the
system D-Bus (`org.bluez.Media1.RegisterPlayer` on `/org/bluez/hci0`), so Bluetooth sinks and car
head units receive track title, artist, album, track number, duration, and live playback position
over AVRCP Control PDU `0x20` (`GetElementAttributes`) and PDU `0x30` (`GetPlayStatus`) without
modifying `bluetoothd` or `hciplayer`. It is an approved Bluetooth feature ([bluetooth](bluetooth.md)).

**Sources:** `patch/btavrcp.c` / `btavrcp.h`, `patch/battery.c` (the tick), `tools/pod_pins.py`
`BTPLAYINFO`, `BTPLAYSTATUS`, `BTAVRCP_PINS`, payload hooks 55 and 56 ([payload](payload.md)),
`test/pod/btavrcp.py`.

## Behaviour

- **Read-only capabilities.** The player registers with `CanControl`, `CanPlay`, `CanPause`,
  `CanGoNext` and `CanGoPrevious` all `false`. BlueZ's `handle_panel_passthrough` therefore falls
  through to stock uinput handling for remote play/pause/next/previous buttons.
- **Registration and lifecycle.** While Bluetooth is on (`bluetoothflag != 0`, `bt_initstatus == 0`),
  the receiver page is inactive (`btrecv_pageflag != 2`) and the kill switch `/mnt/mmc/m1plus-off` is
  absent, the 1 s status bar tick connects to `/var/run/dbus/system_bus_socket` (`AUTH EXTERNAL`),
  calls `Hello`, watches `NameOwnerChanged` for `org.bluez`, and calls `RegisterPlayer` with the
  current track, status and position (`Metadata` precedes `Position` because BlueZ resets position to
  zero when parsing `Metadata`). When Bluetooth turns off, the receiver page opens, or the kill switch
  appears, the socket closes and BlueZ removes the player via its disconnect watch. A `bluetoothd`
  restart (`NameOwnerChanged`, `Release`, or a failed `Peer.Ping`) clears the registration flag so the
  next tick re-registers.
- **Metadata and units.** Reads local playback metadata from `playsong_id3info` (`title` with
  `REC_NAME` filename fallback, `artist`, `album`), 1-based track number (`REC_TRACK` if set, else
  `mclGetPlayPos() + 1`), and duration/position from `get_playtimeandlength` converted from seconds to
  MPRIS microseconds (BlueZ divides by 1000 for AVRCP milliseconds; unknown duration sends `0` so
  BlueZ clears its cached duration and reports `0xffffffff`). Strings are UTF-8 sanitized via
  `wf_utf8` so malformed ID3 tags cannot cause `dbus-daemon` to disconnect the client. Empty artist
  (`""` inside `as`) and album (`""`) are sent explicitly so sinks clear stale fields.
- **Ordering.**
  - Hook 55 (`btavrcp_play_info` on `sendBtHeadsetPlayInfo` `0x4d3774`) emits
    `PropertiesChanged(Metadata)` (plus `Seeked` when starting mid-track) and waits for a
    `org.freedesktop.DBus.Peer.Ping` reply from `org.bluez` before calling stock's trampoline. BlueZ
    therefore holds the new track and fires `AVRCP_EVENT_TRACK_CHANGED` before Shanling's path runs,
    preventing a controller from fetching the previous track's metadata.
  - Hook 56 (`btavrcp_play_status` on `sendBtHeadsetPlayStatus` `0x4d36f8`) calls stock's trampoline
    first (BlueZ's `GetPlayStatus` reads `g_play_status` from Shanling's path), then emits
    `PropertiesChanged(PlaybackStatus)` when changed so BlueZ's internal `g_timer` starts or freezes
    in step.
- **Initial link and seeking.** On a new Bluetooth link (`bt_linkstatus` and `bt_showcoding`), if the
  player is playing or paused, the tick queues a stock `sendBtHeadsetPlayInfo` refresh once
  registration succeeds (stock only sends status on connect). During steady playback no `Position`
  updates are emitted (BlueZ's `set_position` would emit `forward-seek` events); `Seeked` is sent
  only when the player's position drifts from the anchored estimate by at least `BA_SEEK_THRESH` (3 s),
  including across pause/seek/resume status transitions.

## Interfaces

- `btavrcp_play_info` (hook 55): prologue hook on `sendBtHeadsetPlayInfo` `0x4d3774`, resuming via
  `stock_btplayinfo_trampoline` at `0x4d3780`. Boot-reachable; falls straight through to stock with no
  socket I/O while Bluetooth is off or unlinked, the receiver page is active, or `/mnt/mmc/m1plus-off`
  is present.
- `btavrcp_play_status` (hook 56): prologue hook on `sendBtHeadsetPlayStatus` `0x4d36f8`, resuming via
  `stock_btplaystatus_trampoline` at `0x4d3704`. Boot-reachable; same fast fallback.
- `btavrcp_tick(killed)`: called from `bp_capacity` ([battery](battery.md)), gated to once per
  `time()` second; one compare while Bluetooth is off and disconnected.

## Constraints

- **No new imports, no heap allocation.** Speaks little-endian D-Bus wire protocol v1 over `demo`'s
  existing `socket`/`connect`/`send`/`recv`/`select`/`clock_gettime`/`__errno_location` slots
  (`AF_UNIX = 1`, MIPS `SOCK_STREAM = 2`, `SOCK_NONBLOCK = 0x80`, `SOCK_CLOEXEC = 0x80000`,
  `MSG_NOSIGNAL = 0x4000`) using fixed `.scratch` buffers (`BA_BUF_MAX` 2048 B) and a shared 100 ms
  monotonic deadline per operation so the UI thread never blocks indefinitely on a stalled bus.
- **Thread safety.** A zero-initialized `pthread_mutex_t` (`ba_mutex`) guards the socket and D-Bus
  state across the two hooks and the status bar tick.

## Stock facts

Static disassembly of V2.3 `demo`, `libbtctl.so`, and `bluetoothd` (BlueZ 5.66).

- `sendBtHeadsetPlayInfo` `0x4d3774` and `sendBtHeadsetPlayStatus` `0x4d36f8` call
  `btctl_notify_track_changed` / `btctl_notify_playback_status_changed`, which send `NotifyChanged`
  to `shanling.bluez` (`/shanling/bluez`) inside `bluetoothd`, populating `g_track_meta` and
  `g_play_status` and calling `avrcp_hciplayer_event` `0x38e2c`.
- In `bluetoothd`, Control channel `GetElementAttributes` (`0x20`, `0x12f698` -> `0x39454`) and
  `GetPlayStatus` (`0x30`, `0x12f6d0` -> `0x37324`) read track attributes and position/duration only
  from `session->target->player`, never from `g_track_meta`. Shanling placed its `g_track_meta`
  element handler (`0x3bb7c`) under PDU `0x20` in `browsing_handlers` (`0x13346c`), which is never
  reached over Control.
- `bluetoothd` retains unmodified `org.bluez.Media1.RegisterPlayer` (`0x2d814`) and
  `avrcp_register_player` (`0x3edec`, which attaches to already-open sessions as well as new ones),
  and `/etc/dbus-1/system.d/bluetooth.conf` permits `org.mpris.MediaPlayer2.Player`.
- `avrcp_hciplayer_event` (`0x38eec`/`0x39060`) and `avrcp_player_event` (`0x3e934`/`0x3e974`) share
  `session + 0x2e` (`registered_events`), suppressing duplicate notifications for the same
  registration.

## Limits

- Covers local playback metadata (and podcasts whose tags hook 4 writes into `playsong_id3info`);
  other mod sources (Internet Radio, Audiobooks, Subsonic) are not yet wired into this player.
- AVRCP button releases/long-presses and real car head-unit interoperability cannot be exercised in
  the emulator and require hardware validation.
