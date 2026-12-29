# Bluetooth AVRCP Metadata

Registers a read-only MPRIS player (`/org/m1plus/player`) with stock `bluetoothd` over system D-Bus
(`org.bluez.Media1.RegisterPlayer` on `/org/bluez/hci0`), so sinks and car units get title, artist, album, track
number, duration and position over AVRCP (`GetElementAttributes`, `GetPlayStatus`) without modifying
`bluetoothd` or `hciplayer`. An approved Bluetooth feature ([bluetooth](bluetooth.md)).

**Sources:** `patch/btavrcp.c` / `btavrcp.h`, `patch/battery.c` (tick), `BTPLAYINFO`, `BTPLAYSTATUS`,
`BTAVRCP_PINS` in `tools/pod_pins.py`, hooks 55 and 56 ([payload](payload.md)), `test/pod/btavrcp.py`.

## Behaviour

- **Read-only:** `CanControl`, `CanPlay`, `CanPause`, `CanGoNext`, `CanGoPrevious` are false, so remote buttons
  still go through stock's uinput path.
- **Lifecycle:** while Bluetooth is on and initialised, no receiver page and no kill switch, the 1 s tick
  connects to the system bus, watches `org.bluez` and registers. Otherwise the socket closes and BlueZ drops the
  player. A `bluetoothd` restart or failed ping re-registers.
- **Metadata** comes from `playsong_id3info` (file name as title fallback) and `get_playtimeandlength`, in
  microseconds. Unknown duration sends 0 so BlueZ clears its cache. Empty artist and album are sent so sinks
  drop stale fields. Strings are UTF-8 sanitised (`wf_utf8`): a malformed tag would make `dbus-daemon`
  disconnect us. `Metadata` precedes `Position`, because BlueZ resets position when parsing it.
- **Ordering:**
  - Hook 55 (`sendBtHeadsetPlayInfo`) emits the metadata and waits for a ping reply from `org.bluez` **before**
    stock's call, so a controller cannot fetch the previous track after "track changed".
  - Hook 56 (`sendBtHeadsetPlayStatus`) calls stock **first**, then emits `PlaybackStatus` when changed.
- A new link gets one refresh while playing or paused (stock sends status only on connect). No periodic
  `Position` (BlueZ would report forward-seek); `Seeked` only when position drifts by `BA_SEEK_THRESH`.

## Constraints

- Both hooks are boot-reachable and fall straight through to stock with no socket I/O while Bluetooth is off or
  unlinked, the receiver page is active or the kill switch is present.
- **No new imports, no heap.** D-Bus wire protocol v1 over demo's own socket imports (MIPS `SOCK_*` values),
  fixed `.scratch` buffers and a shared 100 ms deadline per operation, so the UI thread never blocks long on a
  stalled bus.
- A mutex (`ba_mutex`) guards socket and state across the hooks and tick.

## Stock facts

V2.3 `demo`, `libbtctl.so`, `bluetoothd` (BlueZ 5.66), static.

- `sendBtHeadsetPlayInfo` `0x4d3774` and `sendBtHeadsetPlayStatus` `0x4d36f8` notify `shanling.bluez` inside
  `bluetoothd`, filling `g_track_meta` / `g_play_status` (`avrcp_hciplayer_event` `0x38e2c`).
- The control channel's `GetElementAttributes` (`0x39454`) and `GetPlayStatus` (`0x37324`) read only
  `session->target->player`, never `g_track_meta`: Shanling put its element handler in `browsing_handlers`,
  never reached over Control.
- `bluetoothd` keeps `RegisterPlayer` (`0x2d814`), which attaches to open sessions too, and its D-Bus policy
  permits `org.mpris.MediaPlayer2.Player`.
- Stock's and the player's events share `session + 0x2e` (`registered_events`), so duplicates are suppressed.

## Limits

- Covers local playback (and podcasts, whose tags hook 4 writes into `playsong_id3info`); Internet Radio,
  Audiobooks and Subsonic are not wired in.
- AVRCP button releases, long presses and car head-unit behaviour cannot run in the emulator.
