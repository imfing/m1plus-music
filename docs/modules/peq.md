# Parametric EQ

**Sources:** `patch/peq.c` / `peq.h` (engine, parser, record), `patch/peq_player.c` (hciplayer filter),
`patch/lvpeq.c`, `patch/lvgl/lvpeq_draw.c` (the Equalizer page), `patch/peq_ui.c` / `peqpage.c` (choosing and
saving), `AutoEq` in `patch/pcnet.c` (download), `patch/peqout.c` (per-output EQ), `tools/mod_player.py`
(hciplayer patch). User instructions: [manual](../manual/chapters/07-equalizer-and-audio.md).

A parametric EQ that runs inside hciplayer as an audio filter: Bass and Treble on top of a preset, built-in
curves, APO / AutoEq presets from the card, a band editor and a separate setting per output.

Stock's slider page (All Playback Settings > Equalizer) opens our page instead: its one caller is redirected by a
pinned two-word edit (`EQ_PINS` in `tools/pod.py`). Stock's ten gains are not used.

## Engine

The filter runs at every sample rate (stock's skipped anything above 48 kHz) and on every output, since it sits
before ALSA. **DSD passes untouched** (DSD256 and DSD512 on the jacks are decoded to PCM by stock, so those are
filtered).

- `peq_open` replaces stock's equalizer filter; `tools/mod_player.py` opens the insert and rate gates and pins
  the binary. The payload is `peq.c` + `stereo.c` + `peq_player.c`, in a spare segment at `0xe20000` (stock's
  `.bss` ends at `0xe14cf8`), with no `.bss`; per-instance state is heap.
- **EQ off keeps the filter**, passing the native format bit for bit ([stereo](stereo.md) "The player").
- **Rate and format:** a DSD codec, a rate outside 8-384 kHz or a special format is played untouched; otherwise
  the chain asks for float.
- **Reload:** stock's gain command (channel 0) makes the filter read the record again and crossfade to a changed
  curve. Control runs on the playback loop, never in the PCM callback.
- **Kill switch:** the filter passes everything through.
- **Gapless join:** hciplayer rebuilds the filter chain for every file, so an instance ending at a natural end
  leaves its filter memory for the next, which adopts it only if rate, channels and the whole preset match and
  the join is recent. A skip, stop, pause, DSD, bypass or kill switch starts from zero. The demuxer's EOF flag
  tells a natural end from a skip.
- **Bands and preamp:** up to `PEQ_BANDS`, each on both channels or one side. **Auto preamp** (a file without a
  `Preamp:` for both sides) is minus the largest response of either side at the rate playing, never a boost.
- **Bass and Treble** are two shelves before the preset's bands (`PEQ_TONE`). They belong to the record, not a
  preset, so they stay when the preset changes. Auto covers them; under a given preamp, made for the preset
  alone, what a boost adds to the peak comes off the level.
- A band at or past Nyquist is skipped. Denormals are flushed, non-finite input becomes 0, and samples above 1.0
  are kept for stock's volume, bounded by `PEQ_OUT_MAX`.

### The record

`/mnt/data/m1plus/playback-eq` (`M1PEQ04\0`, `peq_state`): the mode (built-in curve or preset file), the curve,
the bands that play, the user's own Custom bands (kept while another preset plays), the file name, Bass and
Treble in tenths of a dB, and `edited` (a file's bands with a change the file does not have). demo writes it
whole (temp, fsync, rename); both binaries read it. A missing or invalid record plays Flat. The record of 1.9 to
1.13 (`M1PEQ03\0`, `peq_state_03`) still reads and is written as `M1PEQ04` on the next save (temporary).
Stock's `equalizer_flag` stays the on/off switch.

### Built-in curves

Flat and eight genre curves as ten RBJ peaking bands (`peq_tenband`), with stock's own gain table, checked
against `demo` by `parser_tests`. Flat is bit-exact.

### The parser (`patch/peq.c`)

APO / AutoEq text: `Preamp:`, `Channel: L|R|all`, `Filter: ON|OFF PK|PEQ|LS|LSC|HS|HSC Fc .. Gain .. [Q ..]`,
comments, BOM, CRLF, decimal comma. LS and HS without Q use slope 0.9, and with Q the corner moves to the centre
(Equalizer APO's rules). Size, line and value limits are in `peq.c` / `peq.h`.

**Lenient:** what the engine has no band for is skipped and counted, not refused: other commands, ON filters of
another type, and an unknown `Channel:` (its filters are skipped, never applied to the wrong side). **Refused:** a
malformed number on a supported line, an out-of-range value on an ON filter, too many bands, an oversized file
and a file with no usable band. The parser is demo's only: the player reads the parsed record.

## Equalizer page (`patch/lvpeq.c`)

Settings > Playback > EQ, the Control Center tile and stock's Equalizer row open one LVGL window with its own
stack of views (first view, Presets, Edit Bands, a band). `lveq.st` is the record: every change goes through
`lveq_commit` (save, then stock's gain command), so it is heard at once. A change in the presets or editor turns
stock's Equalizer on; Save and Save As keep the switch as it was.

- Bass and Treble are dim and dead while the switch is off. The reset glyph by a value off 0 resets that one only.
- Presets are Custom, the `.txt` files in `/mnt/mmc/EQ` (at most `PQ_ROWS`) and the built-ins. A file is parsed
  before it is chosen; an unreadable one changes nothing. Deleting the playing file falls back to the last
  built-in curve with the Equalizer off; a rename is followed by the record and the slots.
- The editor has a Sliders view and a Bands view; the graph is without the preamp.

**What an edit does:** a built-in curve becomes **Custom**, silently overwriting the previous one, and is kept at
once. A file's edit plays and stays in the record, with the file untouched, until **Save** or **Don't Save**.
Leaving the editor or choosing something else asks "Save Changes?"; Now Playing, the pull-down and the hardware
keys do not ask. Once the page has closed the unchanged bands are unknown, so there is no Don't Save and Back
does not ask.

**Save** writes APO text to a temp file, parses it back (a file the parser would refuse is never renamed in), then
renames over. **Not preserved:** lines the parser skipped and comments other than the AutoEq stamp.

**The output switches while the page is open** (`lvpeq_output_changed`): the other output's EQ loads, an
unfinished drag is not written and views tied to the old preset close. Every write of the record goes through
`lveq_take`, which holds the output until it is done; if the page still shows the old output, the action is
dropped. Rename and Delete (`lveq_take_file`) go on after a switch: the file is the same on every output.

### AutoEq download

Data is [AutoEq](https://github.com/jaakkopasanen/AutoEq) (MIT, Jaakko Pasanen): `results/INDEX.md` and a
result's `<Name> ParametricEQ.txt` from `raw.githubusercontent.com`. There is no source filter. It uses the one
network job slot (`PN_KIND_EQ`, [network](network.md)).

- **The list on the card:** `/mnt/mmc/.m1plus/autoeq/index.md` plus an `updated` stamp. A list that is there is
  used offline and never fetched on a keystroke; an old one is refreshed in the background. Only a body that
  starts with `# Index` within the size cap replaces it. Search scans the file per query; nothing of the index is
  held in memory.
- **Download:** the path is checked first because the index came off the network, and **only a file that parses**
  is renamed into `/mnt/mmc/EQ`.
- **Names:** a downloaded file starts with `# AutoEq: <path>`. A Save over it writes `# AutoEq edited: <path>`,
  so it no longer counts as that result and a tap downloads the original to the next free name. A user's
  unstamped file is never overwritten.

## Per-output EQ (`patch/peqout.c`)

Headphones, Line Out and a USB DAC each keep their own EQ (on/off, preset, Custom, Bass and Treble), switching
automatically, also mid-track. Bluetooth keeps the headphone EQ. USB audio is the USB DAC; the built-in DAC with
stock's Line Out byte set is Line Out; else Headphones.

- The player still reads one record, `playback-eq`. Beside it are slots `playback-eq-headphones`, `-lineout`,
  `-usb` and `playback-eq-output` (the output the playing record belongs to, and each output's Equalizer switch).
  `peqout_sync` files the playing record in the old slot, loads the new slot (if any), sets the switch and writes
  the owner last. An output with no slot keeps what plays, so the first sync only records the owner.
- A failure stops before anything changes and is retried, so one output's curve is never attributed to another.
  Until then the page names the old owner and refuses every change with "Not saved".
- **Hold:** `peqout_hold` / `peqout_release` around a read-change-write on the UI thread; meanwhile the player's
  thread does not switch.
- `peqout_sync(1)` tells the player to reread; `peqout_sync(0)` is only for a caller that starts the player next.
  The page follows `peqout_switches`.
- **Where it runs** (no new hook, not on the boot path): the status bar's one-second timer, the start-player and
  save-start paths, and the Equalizer page. The kill switch makes it do nothing.
- Rename and Delete rewrite every slot that names the file.

## Limits

- Another output's slot that names a saved file keeps the bands it had until the file is chosen there.
- A file changed on a computer shows as edited while the record plays its old bands.
- No per-device USB profile.
- **Settings Files** lists only `playback-eq`; Reset All Settings removes the per-output files with the folder.
