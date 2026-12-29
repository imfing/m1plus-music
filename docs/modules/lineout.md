# The Line Out pill, the EQ mark, the sync icon and the sleep icon

**Sources:** `patch/lineout.c`, `patch/lineout.h`, `tools/statusbar.py`, `tools/status_art.py`, `LINEOUT_PINS` in
`tools/pod_pins.py`; hook 20 in [payload](payload.md).

Status bar marks, in the real bar and the pull-down's own copy (`view_sysbar`). No settings. `statusbar.apply` adds
the widgets to both assets identically; a bar without a widget (older asset) is left as it is. The kill switch
leaves stock's bar. Hidden marks are also insensitive.

## Line Out pill

While Line Out is on (stock's byte `0xa0a1c7`) an amber "LO" pill replaces stock's white "LO" text. The volume
number, the Output tile and the "Line Out sets max volume" confirm stay stock.

- **Stock:** `show_sysbar_face` (`0x546748`, 1 s timer) and `dropdown_showface` (`0x47624c`, its own timer) show
  `label_volume` (`0x546990` /
  `0x475ee8`), fill a buffer with `"LO"` (`0x546b7c` / `0x4760d4`) or the volume, and call `widget_set_text_utf8` (`0x546b90` /
  `0x4760e8`, the only two "LO" sites).
- **Hook 20:** both `jalr` words become `jal lo_set_text`, which runs stock's call and then swaps label and pill
  `pod_lo`. Being in the same call, there is no frame with both or neither. The same hook drives the other marks
  and, on the real bar, `pal_bar_follow` and the scrim ([accent](accent.md#background)). Not on the boot path; no
  allocation, state or thread. `LINEOUT_PINS` fail the build on a mismatch.
- The pill (`pod_bar_lo`) takes the label's width, is not the accent orange and is never tinted or flipped.
- **Limit:** the pull-down's bar can lag a second, as stock's text did.

## EQ mark

While stock's `equalizer_flag` is on ([Equalizer](peq.md)) a white "EQ" (`pod_eq`) follows the volume number or
pill (`lo_eq`, after `peqout_tick`). It follows the switch, not the sound: DSD plays without EQ and the mark stays.
It gives way to stock's digital-out glyph, or the group would overlap the clock; stock sets that glyph later in the
tick, so the mark follows one tick late. Not accent-tinted.

## Sync icon

While the shared cover worker has work left (`cc_build_active()` in `patch/covercache.c`: cover or duration builds,
not the Pod cover pane's job; volatile reads, no lock) a static sync glyph (`pod_sync`) shows in the right group,
between Bluetooth and Wi-Fi. It cannot go left of Bluetooth: stock's `img_btclass` box reaches the clock.
The worker's priority is in [cover cache](covercache.md).

## Sleep Timer icon

While a [Sleep Timer](sleeptimer.md) runs (`sleepflag` set and `sleep_time > 0`, ours or stock's) a crescent
(`pod_sleep`) shows beside `pod_sync`. `lo_bar_refresh` draws it, like the EQ mark, in the pull-down's first frame.

## Room

The clock is centred, so the right group is short, narrower under a 12-hour clock. Marks yield in rank order
(`lo_fits`, `BAR_ROOM_12H` / `BAR_ROOM_24H`): Bluetooth and Wi-Fi never; then SyncLink, the screenshot camera, the
sync icon, and the moon first. The Bluetooth box counts only the ink of its current codec image.

- SyncLink is stock's: hook 40 (`lo_link_show`) hides it only when Bluetooth, Wi-Fi and SyncLink would reach the
  clock.
- The camera is shown by `patch/shot.c` (`lo_shot_fits`) and hidden by the bar tick if the room goes.
- [Battery Percentage](battery.md) takes no room.
- Stock sets the Bluetooth image and SyncLink after hook 20 in the same tick, so our marks follow one tick late.
