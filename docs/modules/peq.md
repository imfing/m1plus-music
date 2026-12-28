# Parametric EQ

**Sources:** `patch/peq.c` / `peq.h` (engine, parser, record), `patch/peq_player.c` (hciplayer
filter), `patch/lvpeq.c` / `lvpeq.h` (the Equalizer page) on `patch/lvgl/lvcard.c`,
`patch/lvgl/lvpeq_draw.c` (its curve and faders) and `patch/lvkb.c`, `patch/peq_ui.c` /
`peqpage.c` (choosing, saving and the texts), `AutoEq` in `patch/pcnet.c` (download),
`patch/peqout.c` (per-output EQ); `tools/mod_player.py` (hciplayer patch). Frames of every view:
`tools/preview/preview_lvpeq.py`. User instructions: [equalizer guide](../equalizer-guide.md).

A parametric EQ that runs inside hciplayer as an audio filter: Bass and Treble on top of a preset,
stock's genre curves, APO / AutoEq presets from the card, an editor of 1 to 64 bands, and a
separate setting per output. Based on Diamond Bond's open-source Q2 parametric EQ (MIT): the preset
layout, APO parser, RBJ designs, Auto preamp, ramped engine, DSD pass-through and reload on stock's
gain command are its. The tone and the carried filter memory are ours.

Stock's slider page (All Playback Settings > Equalizer) opens our Equalizer page instead: its one
caller, the list's click handler, is redirected by a pinned two-word edit (`EQ_PINS` in
`tools/pod.py`); the stock page stays in the image, unreachable. Stock's ten gains are not used.

## Engine

The filter runs in hciplayer at every sample rate (stock's skipped anything above 48 kHz) and on
every output, since it sits before ALSA. **DSD passes untouched** (stock decodes DSD256 and DSD512 on the
jacks to PCM, so those pass the filter chain); the Equalizer page and the editor end with the note
"EQ is not applied to DSD."

- **A filter, not a rewrite:** `peq_open` replaces stock's equalizer filter. A change to the
  playback loop's insert gate and the rate gate of `mcl-seteq` lets it run at any rate.
  `tools/mod_player.py` pins the binary, its words and the facts the C reads.
  The payload is `peq.c` + `stereo.c` + `peq_player.c`, linked into a spare segment at `0xe20000`
  (stock's `.bss` ends at `0xe14cf8`), with no `.bss`; per-instance state is heap.
- **EQ off keeps the filter.** With stock's switch off the filter stays in the chain and passes
  the native format and every block through, so playback is stock's, bit for bit (unless Mono
  Audio or Crossfeed is on, [stereo](stereo.md)). The engine ramps in and out of bypass in 20 ms,
  so a mid-track switch is smooth. Switching EQ on, or a stereo option on with EQ off, while the
  filter passes the native format would leave it unable to work until the next file, so only then
  the filter is removed once and the loop adds a new instance.
- **Rate and format:** a DSD codec, a rate outside 8-384 kHz or a special format is accepted as it
  comes and played untouched. Otherwise the curve is compiled for the rate and channel count and
  the chain asks for float.
- **Reload:** stock's gain command (channel 0) makes the filter read the curve again. A different
  one crossfades over 20 ms. Control runs on the playback loop, never in the PCM callback.
- **Kill switch:** with `/mnt/mmc/m1plus-off` present the filter passes everything through.
- **Carried filter memory (gapless join).** hciplayer rebuilds the filter chain for every file,
  so the old instance is gone before the new one opens. An instance that is going away at a
  natural end of file copies its filter state, with the preset, rate, channel count and time. The
  next instance adopts it once on its first block if the rate, channels and whole preset match
  and the join is under 3 s old. A skip, stop, pause, rate change, different preset, DSD,
  bypass or the kill switch starts from zero memory and clears the carry. The demuxer's EOF flag
  tells a natural end from a skip.
- **Engine:** up to 64 bands (`PEQ_BANDS`), each on both channels or one side; RBJ peak and
  shelves in double; preamp after the cascade; balance turns one side down. **Auto preamp** (a file
  without a `Preamp:` for both sides) is minus the largest response of either side at the rate playing,
  never a boost, at most 60 dB; the balance stays on top of it.
- **Bass and Treble** are two shelves in the engine's first two slots (`PEQ_TONE`), before the
  preset's bands: low 100 Hz and high 10 kHz, Q 0.7, +-12 dB. They are the record's, not a
  preset's, so they stay when the preset changes. Auto covers them; under a given preamp, made for
  the preset alone, what a boost adds to the response's peak comes off the level (`prepare`).
- **Limits of the maths:** a band at or past Nyquist is skipped at that rate. Denormals are flushed,
  non-finite input becomes 0, and samples above 1.0 are kept for stock's volume, bounded at +-1000 (+60 dBFS, `PEQ_OUT_MAX`) so
  a stack of large boosts never reaches infinity.

### The record

`/mnt/data/m1plus/playback-eq` (`M1PEQ04\0`, 4248 bytes, `peq_state`): the mode (a built-in curve or
a preset file), `curve` (Flat .. Jazz, Custom), `preset` (the bands that play, whatever the mode),
`custom` (the user's own bands, kept while another preset plays), the preset file's name,
`bass` / `treble` in tenths of a dB, and `edited` (a file's bands with a change the file does not have). Written whole by demo (temp file, fsync, rename), read by both
binaries; `peq_playing` puts the tone into the preset. A missing or invalid record (bad magic, size,
mode or range) plays Flat with Auto preamp and no tone. The record of 1.9 to 1.13 (`M1PEQ03\0`,
2248 bytes, `peq_state_03`: a curve as ten gains, no tone) reads as the same choice and is written
as `M1PEQ04` on the next save (temporary: dropped a few releases after 1.13), or as none when a field is
outside 1.13's own ranges; older versions are not read. Stock's `equalizer_flag` stays the on/off switch.

### Built-in curves

Flat, Pop, Rock, Dance, Blues, Metal, Vocal, Classical and Jazz: ten RBJ peaking bands at 31 Hz -
16 kHz, Q 1.41, Auto preamp (`peq_tenband`). The gains are stock's own table copied into the payload
(checked against the `demo` binary by `parser_tests`); Flat is zero and bit-exact.

### The parser (`patch/peq.c`)

APO / AutoEq text, at most 16384 bytes with lines of 512: `Preamp:`, `Channel: L|R|all`, `Filter:
ON|OFF PK|PEQ|LS|LSC|HS|HSC Fc .. Gain .. [Q ..]`, comments, a BOM, CRLF, a decimal comma. OFF
filters are skipped. LS and HS without Q use slope 0.9, and with Q the corner moves to the centre
(Equalizer APO's rules). Ranges: 20-20000 Hz, +-24 dB, Q 0.1-10, preamp -60..24 dB, 64 bands.

**Lenient:** what the engine has no band for is skipped and counted (`peq_error.skipped`), not
refused: other commands (`Device:`, `Include:`, `GraphicEQ:` ...), ON filters of another type
(`LP`, `HP`, `BP`, `NO`, `AP` ...), and a `Channel:` that names a channel other than L, R, all (its
filters are skipped until the next `Channel:`, never applied to the wrong side). **Still
refused:** a malformed number on a supported line, a value out of range on an ON filter, over 64
bands, an oversized file, and a file with no usable ON band. The parser is demo's only: the player
reads the parsed record.

## Equalizer page (`patch/lvpeq.c`)

**Settings > Playback > EQ** (its value is Off, or what plays), Control Center's Equalizer tile and
stock's All Playback Settings > Equalizer open one LVGL window (`lvpeq_open`,
[lvgl](lvgl.md#settings-and-grouped-cards)) with its own stack of views (`LVEQ_*`).
`lveq.st` is the record: the page and its editor always work on what plays, and every change goes
through `lveq_commit` (save, then stock's gain command), so it is heard at once. A drag is sent every
150 ms and at its release. A change in the presets or the editor turns stock's Equalizer on if it was off. A failed save says
"Not saved" and the page returns to the record.

- **The switch**, with the output it is for in grey ("For Headphones", "For Line Out", "For USB
  DAC").
- **Preset**, with what plays (`Rock`, `Custom`, a file's name, "(Edited)" after a changed file), and
  the curve that plays under it (`LVC_CUST_PEQGRAPH`, `mini`): Bass and Treble included, the preset
  alone in grey under them, dim with the switch off. A tap on the curve opens the editor.
- **Bass** and **Treble** (`LVC_SL_FINE` sliders): +-12 dB on top of any preset. A drag moves in 0.5 dB
  steps, **-** and **+** by 0.1 dB (held 0.4 s, every 80 ms), and a tap on the label or value opens the
  number keypad. Dim and without touch while the switch is off.
- **Edit Bands**, with the number of bands. The DSD note ends the page.

The page reads the folder, the record and the switch again when it comes back in front.

### Presets

One list to choose from; the check marks what plays. It opens with that row in the middle, or at the
top when the first screen shows it (`lvc_show_item`); Back from a view over it finds it where it was.

- **Download from AutoEq** (below) and **New Preset**: a name, then ten flat bands in a new file,
  which plays, with its editor open over the first view.
- **My Presets:** Custom, then every `.txt` in `/mnt/mmc/EQ` by name (at most 64, `PQ_ROWS`). The grey
  line is `Source · Kind` from the AutoEq stamp in the file's first line, else "On card".
- **Built-in:** the nine curves. A note ends the list (how to rename and delete, or with no files
  where they go).
- **A tap** chooses and returns. A file is parsed first: "Cannot read this preset" changes nothing.
- **Touch and hold** a file (0.5 s, `lvc_model.hold`): a sheet with **Rename Preset** and **Delete
  Preset**. Delete asks (stock's confirm); if the file plays, the last built-in curve comes back with
  stock's Equalizer off. A rename is followed by the record and the slots.

### Edit Bands

The same curve as on the first view, large: what is heard, with Bass and Treble, over the preset alone in
grey (one curve while both are 0). Both are without the preamp (the left channel at 48 kHz, 20 Hz - 20 kHz,
252 points, +-12 dB widening to 18 and 24). Then **Sliders** or **Bands** (the choice stays while the page is open):

- **Sliders** (`LVC_CUST_FADERS`): one vertical fader per band, up to ten, 0.5 dB steps, +-12 dB (a
  larger gain shows its number with the thumb at the end). The band dragged shows its value in a pill,
  a ring on the curve and a line with its region (`Sub bass · rumble`, `Mid bass · punch and warmth`,
  `Lower mids · body and fullness`, `Upper mids · shouty if too much`, `Treble · detail and sparkle`,
  `Air · openness`). Over ten bands, the navbar's < and > turn them ten at a time.
- **Bands:** a row per band (frequency; "Peak · Q 1.41" with " · L" / " · R" for one side; the gain),
  and **Add Band** (1 kHz, 0 dB, Q 1.41; dim at 64).
- **A band:** the type, Frequency (log), Gain (+-12 dB) and Q (log) sliders, < and > to its neighbours,
  **Delete Band** (not the last one). A tap on a label or value opens the number keypad
  (`lvc_numpad_open`; clamped to 20 Hz - 20 kHz, -24 to +24 dB, Q 0.1 - 10; Cancel or the dim changes
  nothing). Bands are kept in order of frequency (`peq_tidy`), at the release of a drag, and the page
  stays on its band.
- **Preamp:** **Auto** with the cut it makes now (at 48 kHz, the tone included, the balance not), the preset's own value
  when it is not one of the rows, and 0 to -12 dB. A choice returns; the row already ticked changes nothing.
- "N lines not supported were skipped." when the parser skipped lines of the file.
- **Save as New Preset** (toast "Saved as Preset"; the new file plays, with the bands only: Bass and
  Treble stay the output's), and for a file **Rename Preset** and **Delete Preset**, for Custom **Reset** (asks, then ten flat bands with Auto).

**What an edit does:** a built-in curve becomes **Custom**, silently overwriting the previous one, and is
kept at once. A file's edit plays and stays in the record, with the file untouched, until **Save** or
**Don't Save** (rows in the editor while it is changed). Back from the editor, and choosing another
preset, New Preset or the download, ask "Save Changes?": **Save**, **Save As** (the name starts as
"<name> (Edited)"), **Don't Save**, **Cancel** (or a tap beside it). A file that is gone or damaged is
asked about too (the record's `edited`), and Save writes it again. Its unchanged bands are known only
until the page closes; after that there is no Don't Save row, and Back does not ask. The band page, Now Playing, the pull-down, the power key
and the hardware keys do not ask: the page shows "(Edited)" when it is next opened.

- **Save:** writes APO text to a temp file, parses it back (a file the parser would refuse is never
  renamed in), then renames over. A new file's name is cleaned for the card, a typed `.txt` dropped,
  cut at 59 bytes plus `.txt`; "Name already in use" and a 65th file ("Preset limit reached") are
  refused.
- **Applying a file:** `peq_apply_file` commits the verified bands while the page holds the output.
  Selecting a preset, creating one or playing an AutoEq download turns EQ on. Save and Save As keep
  the switch as it was. The editor keeps the parsed bands as its saved copy and reloads the record
  if the commit fails.
- **Format written:** the `# AutoEq edited:` stamp only when saving over an AutoEq file; `Preamp:` only
  when the preset has one; centre-form shelves with Q; `Channel:` wherever the side changes (a
  balance is written as the other side's `Channel:` preamp; alone, it reads back as Auto); numbers to 4 decimals, zeros trimmed.
  **Not preserved:** lines the parser skipped (`Device:`, `LP` / `HP`, OFF filters, other
  channels, comments except the stamp).
- **The output switches while the page is open** (`lvpeq_output_changed`): the other output's EQ loads,
  a drag ends without being written, and a band, Preamp, Save As or New Preset view closes. A download
  that is running is kept in the list but not played, and the search closes when the new output has an
  unsaved change. Everything that writes the record goes through `lveq_take`, which holds the output
  until the write is done; when the page still shows the old output, it follows instead and the action is
  dropped. Rename and Delete go through `lveq_take_file`, which holds the output too but goes on after a
  switch: the file is the same one on every output. `lveq_reload` follows a switch when the page comes
  back to the front or a file was renamed or deleted: it looks for one and reads the record under one hold.

### AutoEq download

Data is [AutoEq](https://github.com/jaakkopasanen/AutoEq) (MIT, Jaakko Pasanen): `results/INDEX.md`
from `raw.githubusercontent.com` (about 0.85 MB, 22 sources), and a result's
`<Name> ParametricEQ.txt` (about 500 bytes). There is **no source filter**: results show every
source, and the grey line says which. The request layer and job slot are in
[network](network.md); `PN_KIND_EQ` uses the one job slot.

- **Page:** a search field with the keyboard and one list of two-line rows (name,
  `Source · Kind[ · Target]`) with a trailing plus, a spinning ring or a check. A new query scrolls to
  the top; dragging the list hides the keyboard.
- **The list on the card:** `/mnt/mmc/.m1plus/autoeq/index.md` plus an `updated` stamp. A list that
  is there is used offline and never fetched on a keystroke. A missing one is downloaded when
  the page opens ("Downloading List…"). One older than 30 days, undated or future-dated is
  refreshed in the background (a failure is silent). Only a body that starts with `# Index` and is
  at most 3 MB replaces the list. A failure shows its word with **Try Again**.
- **Rows:** a result shows the ring and "Downloading…" while it fetches, then "Saved to EQ · Tap to
  use"; the grey line's kind is Over-ear, In-ear or Earbud (else the source alone).
- **Search:** the file is scanned again for each query (nothing of the index is held in memory).
  Every word (at most 4) must be a case-insensitive substring of the name, from any source. Results
  rank by exact name, then prefix, then the rest, at most 20.
- **Download:** a tap on an unsaved result fetches the file to a part file (at most 16 KB). The path
  is checked first because the index came off the network. **Only a file that parses** is renamed
  into `/mnt/mmc/EQ`; otherwise "Cannot read this preset" and nothing is kept. Back or Now Playing
  cancels a running job.
- **Names:** the first line of a downloaded file is the comment `# AutoEq: <path>`. A Save over it
  rewrites it as `# AutoEq edited: <path>`, so an edited file is no longer "saved" for that result
  and a tap downloads the original to the next free name. Saved means a file with exactly that
  stamp exists under `<Name>.txt`, `<Name> (<Source>).txt`, `<Name> (<Source> 2).txt` ... up to 9. A
  user's unstamped file is never overwritten, so each source and target gets its own file. Names
  are cleaned for the card and cut under 64 bytes. With all nine taken, a tap says "Storage
  unavailable".
- **Tap to use** on a saved result is the same as a tap on its row on the Presets page. A finished
  download is selected at once. The playing row says "In use".

## Per-output EQ (`patch/peqout.c`)

Headphones, Line Out and a USB DAC each keep their own EQ (Off or on, the preset, Custom, Bass and
Treble). It switches by itself when the output changes, also while a track
plays. The Equalizer page names the output under its switch. Bluetooth is not an output of its own: it keeps the
headphone EQ.

- **Design:** the player still reads one record, `playback-eq` (the playing record), unchanged.
  Beside it are per-output slots `playback-eq-headphones`, `-lineout`, `-usb` and
  `playback-eq-output` (the output the playing record belongs to, and each output's setting of
  stock's Equalizer switch). On an output change `peqout_sync` files the playing record in the old
  output's slot, loads the new output's slot (if any) as the playing record, sets the switch to
  what that output had, and writes the owner last. An output with no slot keeps what plays. A
  failure stops before anything changed and is retried at the next call, so one output's curve is
  never attributed to another. Until then the old output's EQ plays: the page names that output
  (`peqout_owner`, read with the record) and refuses every change (`peqout_failed`), a preset file's
  rename or deletion too, with "Not saved" ("Failed To Delete Preset").
- **Hold:** `peqout_hold` / `peqout_release` around a read, change and write of the playing record on the
  UI thread. Meanwhile the player's thread does not switch: `peqout_sync` returns, and the timer does it
  within a second.
- **Who hears of a switch:** the player and the page, each by its own way. `peqout_sync(1)` (the UI thread)
  tells the player to reread, once, after both this record and the Mono / Crossfeed one are in place;
  `peqout_sync(0)` does not, so it is only for a caller that starts the player next. The page keeps the `peqout_switches` count its copy was read at and follows when that moved: each
  second (`peqout_tick`), when it comes to the front and before it writes.
- **First run:** the first sync only records the owner, so the same EQ plays on every output until
  one is edited.
- **Switch rule:** Save, Save As and Don't Save never switch the Equalizer on by themselves. On an
  output change the switch follows that output's last setting, both ways.
- **Detection:** USB audio is the USB DAC; the built-in DAC with stock's Line Out byte set is Line
  Out; else Headphones (including Bluetooth).
- **Where it runs** (no new hook): the status bar's one-second timer, the start-player and
  save-start paths, and the Equalizer page when it opens or returns. Each has a one-int-compare
  early exit. The kill switch makes it do nothing. It is not on the boot path.
- **Files:** Rename and Delete Preset rewrite every slot that names the file (a deleted file's slots
  play their last built-in curve with the switch off). Open pages reload when the output changes.

## Limits

- At most 64 preset files are listed; 1 to 64 bands per preset.
- A Save drops lines the parser skipped.
- Another output's slot that names a saved file keeps the bands it had until the file is chosen there.
- A file changed on a computer shows as edited while the record plays its old bands.
- No per-device USB profile.
- **Settings Files** (Developer > Tools) lists the record `playback-eq` only; Reset All Settings
  removes the per-output files with the rest of the folder.
