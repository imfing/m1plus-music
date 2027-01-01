# Payload safety

## Entry points

Entry points = the hooks in [payload](payload.md) (inventory, fallbacks, boot reachability). Each is
pinned, falls back to stock, and passes through while the palette is inactive (Black + Neutral) or
`/mnt/mmc/m1plus-off` exists. No global paint or main-loop work outside that set.

Adding a hook:

- **Pin every edit.** Check stock SHA-256, words, symbols, `$gp`, offsets before writing. Mismatch
  fails the build; a hook error falls back to stock.
- **Boot-reachable hooks are a paved path.** A new pinned prologue or call-site hook on a stock
  function that also runs at boot (e.g. `select_timezone` from `config_init`) needs no separate
  approval if it falls back to stock on kill switch, invalid input or any error, and does only
  bounded work (no thread, timer, file loop, network). Check reachability with `tools/reach.py`;
  list the hook in [payload](payload.md).
- **Startup is critical.** Home init needs the crash marker. Hooks Memory Playback reaches at boot
  (tag reader, `mclStartPlayer`, library queries, player EQ filter) run stock's work first or pass
  through, and touch nothing else. EQ filter: one flash file read per track; passes DSD and kill
  switch through. `mclStartPlayer` with no radio running: for music without an active speed override,
  a prefix check and flag checks only; for a resumed podcast or audiobook (kill switch absent), one
  bounded speed-table read and `mclSetPlaySpeed`.
- **Keep each hook in scope:**
  - Tidal-icon recovery: only while `/mnt/data/m1plus-bad` exists.
  - Home ready path: changes the language's CJK cmap field and glyph-cache size, repeated by a timer
    after language or theme changes ([home-guard](home-guard.md), [fonts](fonts.md)).
  - Podcast tags: only under `/mnt/mmc/Podcasts/`, after stock's path copy.
  - Library query hooks: rewrite only the documented songtable / myfav cases, pass other SQL
    untouched; album queries use track order so the first track supplies row and cover.
  - Scan hook: skips dot-folders (not on the boot path).
  - Scan's tag read (`st_scan_info`, `st_tag_close`): stock's calls alone with the kill switch present, read once a scan;
    outside a scan and [Get Info](songinfo.md#the-tags) the second is two comparisons, also at boot ([sorttags](sorttags.md)).
  - Scan finish hook: runs stock's refresh first, then writes one small record when the scan was not
    cancelled ([libupdate](libupdate.md)); not on the boot path.
  - Battery hook: runs stock first from the first status refresh. Only an enabled percentage setting
    changes capacity and label; only a set Charge Limit writes the charger switch, releasing only its
    own hold ([charging](charging.md)). Both off: one `access` and two cached flags.
  - Sync Volume hook (`set_devicevolume`, boot-reachable): acts only for demo's own callers other than `config_init`,
    with Bluetooth way 1 as the output, the setting on and the kill switch absent; a caller's value goes to
    stock otherwise ([btsync](btsync.md)). Its tick runs on hook 8 only while the output is Bluetooth.
  - AVRCP metadata hooks (`sendBtHeadsetPlayInfo`, `sendBtHeadsetPlayStatus`, boot-reachable): pass straight
    through to stock with no I/O while Bluetooth is off or unlinked, the receiver page is active or the kill
    switch is present ([btavrcp](btavrcp.md)). Its tick runs on hook 8 (one compare while Bluetooth is off).
  - Now Playing entry hooks (`playing_page_init`, `on_backtoplayer_onclick`): gated on `home_ready()`
    and `!home_off()`; AirPlay, DLNA, pre-boot Memory Playback / Car Mode, tripped crash guard, kill
    switch and LVGL open failures run pure stock `playing_page` with stock layouts and styles.
  - Pull-down hook: runs stock's init first (fallback when LVGL Control Center is unavailable or kill
    switch is on), after writing the "inside settings" flags (`syssetinto_flag`, `playsetinto_flag`)
    from the window stack.
  - Playing cover hooks (`cc_play_embedded`, `cc_play_folder`, boot-reachable): pass straight to stock
    before `home_ready()` or on kill switch; never lock `parse_cover_mutex` (stock already holds it),
    use a private temp file and fall back to stock on unsupported or corrupt input
    ([covercache](covercache.md)).

## Bluetooth and hciplayer

Approved changes to `hciplayer`: the [equalizer](peq.md), [Mono and Crossfeed](stereo.md),
[Crossfade](crossfade.md), the read-only [VU tap](vu.md), the read-only [radio metadata tap](radio.md), the
[non-MQA probe skip](mqa.md) and the Bluetooth skip drop ([Bluetooth](bluetooth.md)). `bluealsa` and the rest of the
Bluetooth stack change only for the features in [Bluetooth](bluetooth.md). Anything else needs a decision first.

## Kill switch

`/mnt/mmc/m1plus-off` disables the payload only on the path rollback needs: menu entry and boot guard
(`m1plus.c`, `home.c`), boot-reachable hooks, hooks on every screen (paint, status bar, list
gesture; the list-gesture hook reads it once per session) and the scan's tag read, which Auto Update runs
unasked. Hooks on tap-only stock screens (Now
Playing, More dialog, pull-down, library rows, Radio Now Playing) and everything reached from the
menu do not check it; they rely on stock fallback.

## Widgets and windows

- **Preserve widget names.** Restyle, move or hide looked-up widgets; never rename or delete. Hide
  with `visible=false` and `sensitive=false`; decorative overlays insensitive ([ui-rules](ui-rules.md)).
- Normal windows 450 px below the status bar; fullscreen 480 px.
- Feature timers, workers and paint events belong to their page and follow its lifetime. Sole
  exception: the radio engine's 500 ms timer lives from station start to stop, error or hand-over,
  holds standby and the DAC timer, and ends itself ([radio](radio.md)).

## Updates

Package only kernel and rootfs. Never write the bootloader or recovery kernel. Rebuilt rootfs must
not exceed stock size.
