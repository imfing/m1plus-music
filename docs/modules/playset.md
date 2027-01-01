# Playback settings

**Sources:** `patch/playset.c` (getters, setters), `patch/lvset.c` (pages and sliders), `tools/pod_pages.py`
(`PLAYSET_PAGE`, `PSVOLUME_PAGE`, `PSOUTPUT_PAGE`, `PSMAXVOL_PAGE`..), `tools/pod_pins.py` (`PLAYSET_PINS`),
`tools/pod.py` (`FUNCTIONS`, `DATA`).

Settings > Playback Settings is our hub page with two sub-pages, **Volume & Sound** and **Output**, replacing
stock's `playset/playset_page` ("All Playback Settings") and its sub-pages. Every row shows stock's own state
word and calls setters that repeat stock's click handler stores in order, store for store and call for call.
Nothing of ours is saved (except Mono, Crossfeed and Crossfade). No hook, nothing boot-reachable.

- **Hub:** Play Mode ([shuffle](shuffle.md)), Continue Playing ([nextalbum](nextalbum.md)), Folder Skip,
  Auto-Resume, Gapless, Crossfade ([crossfade](crossfade.md)) and links to the two sub-pages.
- **Volume & Sound:** Gain, Max Volume, Default Volume, ReplayGain; Channel Balance, Mono Audio, Crossfeed
  ([stereo](stereo.md)).
- **Output:** Digital Filter, DSD Output Mode, USB Mode (stock's page, [settings](settings.md)), USB Volume,
  Digital Output.
- Settings > Library also gets **Folder Album Cover** (the byte `foldercover_flag`; [folders](folders.md)
  reads it).

Rules shared by the rows:

- A picker's choice is stock's click only when it differs from the state shown. A setter refuses a value stock
  does not have and writes nothing.
- The mcl getters are stock's; words without one (`memory_play`, `digital_flag`, `usbvol_mode`) are read
  directly (`DATA`, checked against dynsym at build). A value out of range shows the first choice.
- `save_stop_player` / `save_start_player` are called at stock's addresses, so [Internet Radio](radio.md)'s
  hooks over them see a DSD change as they see stock's.
- **Gain at Line Out:** the row follows the Line Out byte, dimmed and refused (`ps_gain_locked`); Bluetooth and
  USB do not disable it. The shown value is the stored word.
- **Pull-down:** the Playback Settings tile opens the hub (`pd_open_settings`, [pulldown](pulldown.md)). Our
  pages never set `playsetinto_flag`, so `pd_reconcile` reads it from the hub's window.
- **Not on the page:** EQ (Settings root, [peq](peq.md)), Enlarged album art (Idle Display,
  [bigcover](bigcover.md)) and Single Dual DAC, which stock's builder never lists.

## Loudness pages

Max Volume, Default Volume and Channel Balance open slider pages. Their sliders (`lvs_maxvol_set`,
`lvs_bootvol_set`, `lvs_balance_set` in `patch/lvset.c`) repeat what stock's handlers store, clamp and send to
the device; `PLAYSET_PINS` pins the stock code they follow.

- A slider applies while it moves and saves when let go; the buttons save each step.
- Max Volume lowers `volume` to the new max when it is above (saved; no device call on Bluetooth); a raised max
  never raises it.
- Default Volume applies nothing live: it is a boot-time level. With **Volume Memory** on, its slider is hidden.
  The switch (`ps_bootmem_toggle`) is the one control without stock's code, since stock's click needs its own
  widgets; it repeats the byte xor 1 and the save.

## Labels

Our own short English keys, because stock's translations are partly wrong (French "avoir ralenti" for
ReplayGain, Italian "Modalità di gioco" for Play Mode); all in the 13 languages ([i18n](i18n.md)). Where a name
differs from stock it is to be exact or to fit (Default Volume is stock's "Boot volume", Auto-Resume is "Memory
playback", USB Volume is "USB Audio Output", which sets the DAC's volume mode). D2P, DOP and ReplayGain stay
English (`SAME_AS_ENGLISH`).

## Stock behaviour the rows rely on

All from stock V2.3 `demo` (pins in `PLAYSET_PINS`). Config keys are `write_int_config(value, section, key)`;
"load" is `config_init`'s clamp.

| Row | State | Config key | Load clamp / default | What stock does that we keep |
|---|---|---|---|---|
| Play Mode | mode word + our flag | `PLAYSET PLAYMODE` | >= 4 -> 0; shipped 3 | `mclSetPlayMode`, `notifyPlayMode`, `dmrSendPlayMode`, config; at once, no confirmation |
| Gapless | byte | `PLAYSET GAPLESS` | >= 2 -> 0; 0 | turning off closes an open preload at once |
| Auto-Resume | `memory_play` 0 Off / 1 Track / 2 Location | `PLAYSET MEMORYPLAY` | >= 3 -> 0; 2 | word then config only; no player action |
| Folder Skip | byte | `PLAYSET JUMPFOLDER` | >= 2 -> 0; 1 | read by `change_music` (Next / Previous) |
| Gain | word 0 Low / 1 High | `PLAYSET GAIN` | >= 2 -> 0; 0 | click is a no-op on Line Out; `mclSetGainMode(v, 1)`; no volume change |
| ReplayGain | 0 Off / 1 Track / 2 Album | `PLAYSET REPLAYGAIN` | >= 3 -> 0; 0 | live, hciplayer is told; re-applied by `config_mplayer` |
| Digital Filter | word 0..7 | `PLAYSET FILTER` | >= 8 -> 0; 3 | live (driver ioctl); not re-applied by `config_mplayer` |
| DSD Output Mode | 0 D2P / 1 DOP / 2 Native | `SYSSET DSDMODE` | no clamp, set ignores >= 3; 0 | stop and restart of playback only on USB audio (`mclGetOutputWay() == 2`) |
| Digital Output | byte | `PLAYSET DIGITALMODE` | >= 2 -> 0; "0" | `mclSetLineOut` ioctl; drives the digital-out glyph ([lineout](lineout.md)); unrelated to the Line Out byte |
| USB Volume | `usbvol_mode` 0 Fixed / 1 Variable | `SYSSET USBVOLMODE` | >= 2 -> 1; 1 | then `set_devicevolume(volume)`; only its USB branch reads the word |
| Max Volume | `max_volume` 0..100 | `PLAYSET MAXVOLUME` | >= 101 -> 100; 100 | read by the volume keys, volume dialog, config_init (clamps `volume` at boot) and SyncLink; 0 is allowed |
| Default Volume | `boot_volflag` + `boot_volume` | `BOOTVOLFLAG`, `BOOTVOLUME` | flag >= 2 -> 0; volume >= 101 -> 30 | used at boot only: with the flag 0, `volume = boot_volume`, then clamped by the max |
| Channel Balance | `balance` 0..20, centre 10 | `PLAYSET BALANCE` | >= 21 -> default; 10 | acts only through `set_devicevolume` on built-in and Bluetooth |
| Folder Album Cover | byte | `PLAYSET FOLDERCOVER` | >= 2 -> 0; default on | selects the folder cover on the stock folder row; the cover task skips its folder branch when 0 |

**`set_devicevolume(v)`** is how every volume change reaches the hardware:

1. Line Out byte set and output way 0: `mclSetVol(100, 100)`; level, balance and max are ignored.
2. Output way 2 (USB audio): `mclUsbAudioSetVol` with 100 when Fixed, else `v`.
3. Otherwise (built-in, Bluetooth): apply Balance (`balance < 10` lowers the right level by `10 - balance`,
   `> 10` lowers the left), then `mclSetVol(left, right)`.

`headset_output == 2` is Bluetooth: the Max Volume and Balance handlers then do not call `set_devicevolume`. At
boot with Line Out set, `config_init` forces gain high without changing the word or the saved `GAIN`
(`mclSetGainMode(1, 0)`). The Line Out byte also makes the volume keys inert.

**Other stock writers.** The pull-down Gain and Output tiles and `audiosetting_page` (opened from the AirPlay,
Bluetooth receiver and USB mode pages) still open stock's pages, so stock's `filter_page`, `maxvol_page` and
`balance_page` stay in the asset tree. The Output tile's Line Out toggle asks `msg_lowarn`, then
`mclSetGainMode(1, 0)` going to Line Out and `mclSetGainMode(mclGetGainMode(), 0)` coming back.

## Limits

- `mclSetGainMode(v, 1)` at boot relies on `a1` surviving `atoi`; if not, the word is never loaded from `GAIN`.
- The gain, filter, DAC and digital-output setters do nothing when the mcl driver fd is not open; the config
  save still happens.
- Stock does not clamp the Bluetooth volume to the max, nor does SyncLink's `responseSetVolume`.
- Which hardware effect High gain and the Digital Output ioctl have is not read.
- What Auto-Resume's Track and Location do differently, and Folder Skip's branch in `change_music`, are not traced.
