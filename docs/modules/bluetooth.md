# Bluetooth

**Sources:** `patch/btset.c` / `btset.h` (control layer), `patch/lvbt.c` + `patch/lvgl/lvcard.c` (pages),
`patch/btpage.c` (entry, hub hook), `BLUETOOTH_PINS` in `tools/pod_pins.py`, `tools/coex.py`,
`tools/mod_bluealsa.py`, `patch/btstream.c`.

Settings > Bluetooth is our own page on stock's own state and calls. `btset.c` repeats stock's handler sequences
without widgets; `lvbt.c` draws the list, device and codec views. The radio is stock's (`libbtctl`,
`bluetoothd`, `bluealsa`): we add no backend and change no capability (except [AAC at 48 kHz](#aac-at-48-khz)).
Hook 32 sends the All System Settings Bluetooth row to our page ([payload](payload.md)).

Approved Bluetooth features: [btsync](btsync.md) (headset volume), [btavrcp](btavrcp.md) (track metadata) and
the kept output, which drops the old track on a manual skip ([crossfade](crossfade.md)).

## Stock behaviour relied on

From stock `systemset/bluetooth_page` and its sub-pages.

- **State words:** `bluetoothflag` (saved as `[SYSSET] BLUETOOTH` by `switchBluetooth`), `btcoding` (0..7,
  `BTCODING`, the preferred codec, not the one in use). `BTLINKMAC` drives auto-reconnect.
- **Init:** `switchBluetooth(on_now, scan)` starts a detached thread; `bt_initstatus != 0` while it runs. The
  function has no guard of its own.
- **Scan:** `btStartSearch` sets a 10 s count-down (`bt_searchtime`) and is ignored while non-zero. Only the
  page's 200 ms timer decrements it, so a scan with no timer never stops.
- **Connect and pair** run in a detached thread (`bluetoothLink`); `bt_connectstatus != 0` meanwhile.
- **Idle handler:** `checkBluetoothStatus` runs on every idle pass, finishes links, refreshes the lists and name
  and sets `wifiset_refreshflag` (shared with the Wi-Fi page).
- **Lists** (`pdeq_btshowlist`, paired first, etc.) are refilled by `getSearchResult`, so an index from an
  earlier draw can name another device.
- **Codec priority:** `switchBtPriority` maps the eight values to three `libbtctl` calls (LDAC HQ and Standard
  are the same); it applies to links made afterwards.
- **Volume:** `adjustA2dpVolume(up)` steps by 10/127 and acts only when on, linked with a known codec and no
  receiver page; it answers 1 either way.
- The Control Center tile and SyncLink call `switchBluetooth` too, changing the words while our page is up.

## Control layer

`btset.c` (`bs_*`); actions answer whether to re-read and lay out.

- A device is named by MAC; the show-list index is looked up right before each call. No index is kept.
- Actions stock guards toast "Bluetooth Starting" while initialising; device taps and the codec choice are
  ignored while connecting.
- `bs_toggle`: off to on with Wi-Fi on asks the [coexistence warning](#wi-fi-and-bluetooth-together).
- `bs_codec_set`: when connected it asks "Reconnect Bluetooth?", stops the player, zeroes the link words and
  restores the output; then sets `btcoding`, `switchBtPriority`, saves, and reconnects.
- Output restore is stock's (`judge_outputdevice` / `set_outputchannel`, not while playback is saved). Confirms
  and toasts are stock's dialogs and are modal.

Rules:

- **Stop the scan on every exit** (back, Now Playing, sleep, dark, end, switch off, device tap), or no later scan
  starts.
- **UI-thread blocking:** `switchBluetooth` (off), `handleBluetoothLink`, `handleBluetoothPair`,
  `getSearchResult` and `bluetoothInit` block as in stock.
- **Order matters:** `btcoding` before `switchBtPriority`; a connected codec change re-routes the output before
  reconnecting; forget disconnects before removing.

`BLUETOOTH_PINS` pins every repeated stock sequence, data word and the codec table.

## The page

`btpage_open` is `lvbt_open`; if it cannot open, stock's page opens.

- **List:** the switch; when on, Audio Codec, Sync Volume (opens the Sync Volume view: switch and Volume Step),
  a note with this player's name, **My Devices**, **Other Devices** (tap = pair and connect) and Search Again. A
  scan starts on open. The info glyph on a paired row opens the device view.
- **Polling:** the list runs `bs_tick` (stock's timer without widgets) and rebuilds on change. Taps and polls
  pause under a modal dialog.
- **Device view:** Connect / Disconnect, Headset Volume (only for the connected device when `bs_volume_ok`) and
  Forget This Device. It keeps the MAC and re-reads by it; it never calls `bs_tick` or clears
  `wifiset_refreshflag`, so the list's refresh is not starved. It returns to the list when the device is gone or
  unpaired, or Bluetooth goes off.
- **Audio Codec view:** eight check rows in `btcoding` order; the check moves only if the codec changed. The LDAC
  rows use our short keys (stock's do not fit).
- **Entries:** Settings row and hub row (stock's with the kill switch or when ours will not open); a long press
  on the Control Center tile ([pulldown](pulldown.md)).

Unlike stock: no Bluetooth Name or Search row, and Forget and Headset Volume are on the device view.

## Wi-Fi and Bluetooth together

Stock keeps the radios exclusive in the UI only: they are one RTL8733BS combo chip with BTCoex, and the switch
functions never touch the other radio. Turning one on while the other is on asks a confirm; stock's OK switched
the other off. Here the confirm is a warning ("Bluetooth audio may stutter while Wi-Fi is on.", `COEX_TEXT`) and
OK leaves the other radio on.

`tools/coex.py` pins four words in demo (no code, nothing boot-reachable, no kill-switch wiring):

| Caller | Change | Skips after OK |
|---|---|---|
| Control Center Bluetooth tile | `beqz` becomes `b` | `wifi_switch(1)` |
| Bluetooth settings switch | `beqz` becomes `b` | `wifi_switch(1)` |
| Control Center Wi-Fi tile | branch to the `wifi_switch(1)` setup | the whole Bluetooth cancellation |
| Wi-Fi settings switch (stock page) | same | same |

The Wi-Fi side must skip the whole preamble: it cancels a Bluetooth start in progress (`bt_exit_init`,
`switchBluetooth(1, 0)`), and skipping only the switch-off left Bluetooth "on" but dead. Audio stutter on
2.4 GHz is the expected risk.

## AAC at 48 kHz

The player feeds bluealsa 48 kHz. Stock's AAC source capability (file offset `0x317b7`) already clears 44.1 kHz,
so a link a headset opens itself cannot pick 44.1 kHz, which bluealsa would resample by dropping frames.
`tools/mod_bluealsa.py` pins that byte and the stock SHA-256. SBC offers 48 kHz only too (`0x31507`).

## Keep-alive and silence fill

A manual skip closes hciplayer's PCM; stock bluealsa then released and restarted the transport, and the sink
starved. `tools/mod_bluealsa.py` fixes this:

- `/usr/bin/bluealsa2` (pinned) gains `--keep-alive=5`.
- `patch/btstream.c`, linked at `0x450000` and appended to the bluealsa ELF (no libc, no `.bss`), replaces the
  poll, read and flush calls in stock's `io_poll_and_read_pcm` (`0x4145b0`, shared by every A2DP encoder) with
  `bs_poll`, `bs_read`, `bs_flush`. All patched words and what they rely on are pinned.
- After a DROP or an expired Drain it feeds up to 2 s of silence instead of blocking. Real PCM, a pending signal
  or an error takes stock's path.
- One state serves all encoder threads. It is not the player's payload: the kill switch does not restore it.

## Limits

- Radio, pairing, codec negotiation and AVRCP volume cannot run in the emulator; tests mock the backend and
  compare our sequences with stock's handlers.
- `libbtctl` status codes beyond 3 (connected), 4 (disconnected) and 5 (remote connect), and the thread of its
  callbacks, are inferred.
- The remote-disconnect, AirPods retry and receiver-page paths of `checkBluetoothStatus` are not traced.
