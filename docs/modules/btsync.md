# Bluetooth Sync Volume

With a headset that reports AVRCP absolute volume, the volume keys, slider and DLNA volume requests set the
headset's own volume while the player's digital volume stays at unity. The shown number and saved `BTVOLUME` are
the headset's level as 0..100.

**Sources:** `patch/btsync.c` / `btsync.h`, `patch/lvbt.c` (the row), `patch/battery.c` (tick), `DEVVOL` and
`BTSYNC_PINS` in `tools/pod_pins.py`, hook 47 ([payload](payload.md)), `test/pod/btsync.py`.

Settings > Bluetooth > **Sync Volume** (default on, Regular step, `bluetooth-sync-volume`) switches it and picks
its step size. It is an approved Bluetooth feature ([bluetooth](bluetooth.md)); `hciplayer` is not touched.

## Behaviour

- **Active** when the setting is on, `headset_output` 2, output way 1, no receiver page or AirPlay, no kill
  switch and a readable transport Volume. It adopts the headset's level and goes to unity only at: the connect,
  the first caller or tick that finds Volume readable, and switching the setting on. Until then stock's
  attenuation stands.
- **Keys** step from the level last asked for, capped at Max Volume (stock applies it to the jacks only); a level
  already above it stays. **Regular** steps 8 of 127 (16 steps, so a headset that rounds to 16 steps still moves
  on every press). **Fine** starts at 2 of 127 and accelerates through 4 to 8 on sustained same-direction turns,
  resetting on pauses or direction reversals (`BSY_STEP_*`, `BSY_ACCEL_*` in `btsync.h`).
- **Slider and DLNA** requests are converted to a headset level; one that maps to the shown number writes
  nothing (no rounding ping-pong).
- **Other stock callers** write nothing: the number is the level and volume stays unity.
- The 1 s tick copies the headset's own changes into the number when no write of ours is pending.
- **Handing back:** when the setting is turned off, or the kill switch, receiver page, AirPlay or a vanished
  Volume appears, stock gets the shown level as digital attenuation, so loudness can only fall. In every
  inactive case stock's function runs with the caller's value.

## Interfaces

- Hook 47 (`btsync_devicevolume`) on `set_devicevolume`'s prologue; dispatch is by caller return address
  (`btsync.h`: key up / down, slider, DLNA are explicit, connect adopts, boot is stock's, the rest restore).
  Boot-reachable (`config_init` calls it): bounded, stock on any doubt, one compare while the output is not
  Bluetooth.
- `btsync_tick` from `bp_capacity` ([battery](battery.md)), only while `headset_output` is 2.
- libbtctl through demo's imports: `btctl_transport_get_volume` (-1 without a transport),
  `btctl_transport_set_volume` (asynchronous).

## Constraints

- **The write is asynchronous and the cache lags.** Our value stays pending (and shown) until the cache equals it
  or `BSY_CONFIRM` ticks pass; a cache read after our write is never a headset change. Keys step from the pending
  target.
- The key handlers store the number before the call and read it back after (pinned); the hook rewrites
  `btsource_volume`.
- Sync mode ends at every stock call the hook passes on while the output is Bluetooth; the tick adopts again.
- A refused write falls to stock with the request as attenuation; nothing is raised.

## Stock facts

V2.3 `demo` and `libbtctl.so`, static.

- `set_devicevolume` `0x4d75f0` applies every volume. Output 2 way 1 ends in `mclSetVol(vol, vol)`; Bluetooth
  has no balance. `mclSetVol(100, 100)` is unity.
- `btsource_volume` `0x981198` is what displays read while output is 2; `max_volume` `0x981194` applies to
  `volume` only.
- Keys `0x47e968` / `0x47eacc`, slider `0x47ec18`; each saves `BTVOLUME` from `btsource_volume`.
  `responseSetVolume` `0x50f59c` stores DLNA's request into `volume`.
- BlueZ exposes `Volume` only with AVRCP absolute volume, so a readable value is the capability test.
- The connect (`checkBluetoothStatus`) sets output 2 and calls `set_devicevolume(btsource_volume)` between save
  stop and start.

## Limits

- A DLNA request above the controller's limit is ignored by stock but reaches the hook with the old `volume`.
- DLNA's own volume notification reports `volume`, not the headset level.
- The Volume page hides its Max mark on Bluetooth ([volume](volume.md)); Max Volume still caps the headset.
- Adoption raises loudness to the headset's level when stock's attenuation was in force.
- AVRCP and headset rounding cannot run in the emulator; the test mocks libbtctl.
