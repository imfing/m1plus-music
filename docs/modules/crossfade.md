# Crossfade

**Sources:** `patch/xfade.h`, `patch/xfade.c` (engine), `patch/xfsrc.c` (kept output, resampling), `patch/xfadeset.c`
(demo side), `patch/peq_player.c`, `patch/lvset.c` (the page), `tools/mod_player.py` (hciplayer edits),
`tools/pod_pins.py` (`XFADE_PINS`).

True overlapping crossfade between consecutive tracks using `hciplayer`'s second `MPContext` (`next_mpctx`,
`0xafad90`), populated by stock `PreInitNextSong`. Track B is decoded in lockstep with Track A during the final
seconds and mixed before Mono Audio, EQ, Crossfeed and the VU tap. With Crossfade off or outside the transition,
samples pass bit-exact.

## Behaviour

Settings > Playback Settings > **Crossfade**: a switch (default off), a duration slider (1 to 12 s, default 5;
`LVP_XFADE`) and **Keep Albums Gapless** (default on: tracks sharing a non-empty album tag join gapless).

- **Never faded:** DSD (`.dsf`, `.dff`, `.iso`, `dsdiff`, `ffdsd*`), pass-through codecs (`hwac3`, `hwmpa`,
  `spdif`), MQA (`MQA_MODE == 2`), CUE tracks, Podcasts, Audiobooks, HTTP/HTTPS streams (any ASCII case), Repeat
  Track, tracks under 10 s and the kill switch.
- **Short tracks:** `demo` and `hciplayer` each clamp the duration to `(length - 4) / 2`, `hciplayer` against
  both tracks, so fade-in and fade-out never collide.

## Dual-decoder engine (`patch/xfade.c`)

Stock `PreInitNextSong` (`0x42b930`) opens the next file's stream, demuxer, `d_audio` and `sh_audio` into
`next_mpctx` and sets `NEXT_STATE` (`0xb11fe8`) to 2. Stock `ad_ffmpeg` gives each `sh_audio->context` (`+0x28`)
its own `AVCodecContext`, but its decode path also checks global player exit flags, so independent contexts alone
do not prove concurrent decoding works for every format.

- **FLAC seek isolation:** the vendor FLAC decoder reads a global seek threshold at `0xb26450`, set by a seek and
  cleared when that demuxer closes. Crossfade saves it, zeroes it around Track B's init and decode (also on
  failure), and restores it before returning to Track A, or B would inherit A's seek position.
- **Stage placement:** first in `play()` (`patch/peq_player.c`). That filter stays in the chain even with EQ off,
  so Crossfade works in native PCM too.
- **Idle cost:** until `NEXT_STATE == 2` nothing is opened; then `/tmp/m1plus-xfade` is re-read at most every
  0.5 s until the fade starts, so late setting changes count.
- **Codec init and handoff:** `try_start()` calls stock `init_best_audio_codec` (`0x47fa20`) on
  `next_mpctx->sh_audio` and sets `NEXT_CODEC_INITED` (`0xb11f70`) = 1. Stock's gapless swap (`0x4222e8`) then
  skips re-initialising the codec and keeps the unconsumed bytes, so Track B resumes sample-accurately.
- **Mix:** equal power (cos / sin). On integer output, summed peaks are soft clipped so two loud tracks never
  wrap.
- **Rate and channels:** a Track B at another rate is converted by hciplayer's libswresample (`patch/xfsrc.c`);
  the converter goes with Track B's filter instance, so the join is continuous.
- **ReplayGain:** stock's `replaygain` filter is upstream of ours, so Track A already carries it while Track B is
  raw PCM. `next_rg_gain()` reads B's tags (`0xb0d990`; mode `RG_MODE` `0xb12048`) and applies stock's
  conversion and peak limit (`0x428394`).

## Edge cases and aborts

- **Early end of Track A** (VBR): the fade's progress is carried across the swap (`xfade_carry`) and Track B
  finishes its fade-in.
- **Late end of Track A:** when the fade completes first, `force_eof()` ends Track A so the swap happens. This
  skips stock's end-of-track drain (see `flush_tail` below).
- **Track position:** `track_a_pos()` is stock's `calc_a_pts` (`0x44693c`) less what the decoder's buffer still
  holds; for a decoder without timestamps, the demuxer's packet position is used.
- **Track B runs out** during the overlap (truncated or overestimated file): Track A ramps back to full over
  20 ms, `next_mpctx` is freed and `NEXT_FLAG = 1` re-preloads B for a normal gapless join; that preload
  (`bad_seq`) never fades.
- **Backward seek** mid-fade: the same ramp, then stock `uninit_next_song` (`0x42aa0c`), clear
  `NEXT_CODEC_INITED` / `NEXT_STATE`, `NEXT_FLAG = 1`.
- **Queue edit or cancel** (`mcl-closegapless`): the same ramp without `uninit_next_song`.

## Preload coordination and Gapless bridge (`patch/xfadeset.c`)

`demo` drives Crossfade with no new hook, from Hook 36 (`rd_auto_change` -> `xfade_auto_change` -> stock
`mclAutoChange`).

- **Runtime record:** `/tmp/m1plus-xfade` (see [Settings and files](#settings-and-files)). `seconds` is 0
  whenever the coming join must not fade, and is rewritten when a preload is cancelled, so no track inherits the
  previous one's duration.
- **`keep`** tells "Crossfade is off or stays out of this join" (0) from "this join does not fade" (1 with
  `seconds == 0`): same-album joins and tracks under 10 s between music tracks. The player reads it only in
  `xf_uninit_player`: a session already kept in another format goes on across a `keep` join; with 0 stock reopens
  the output.
- **Early preload:** stock preloads only about 5 s before the end, too late for a long fade. `xfade_auto_change()`
  writes the record and calls stock `mcl_gapless_preload` (`0x5d2a9c`, pinned) earlier. It checks often enough
  near the end that a seek into the last seconds is seen before stock's own preload opens without the duration.
- **TIDAL and Subsonic tracks:** stock's preload sends the next record's path as it is, and `hciplayer` cannot open
  `td://<id>` or `ndq://<id>`.
  `preload()` sends the track's file on the card instead. Without one it sets `MCL_PRELOAD` to -1, stock's own state for
  a track it does not preload (DSD), so the track starts through `mclStartPlayer`. With Crossfade off `preload_streamed()`
  does this just before stock's own window (6 s).
- **Speed changes:** with Gapless on and the next queued track wanting a different playback speed (podcast or
  audiobook to/from music, or another show's speed), `block_speed_preload()` sets `MCL_PRELOAD` to -1 in the last
  6 s (skipped on kill switch) so stock does not preload at the old speed and starts the track through
  `mclStartPlayer` (`pc_speed_sync`, [podcasts](podcasts.md)).
- **Gapless-off bridge:** with the user's Gapless (`MCL_GAPLESS`, `0xa0f2fc`) off, it is set to 1 only across the
  preload call and restored. Turning Crossfade off while such a preload is open calls `mclSetGaplessMode(0)`.
- **Handoff:** with a preload open (`MCL_PRELOAD == 1`) `hciplayer` swaps on its own, so when Track A ends
  `xfade_auto_change()` always runs `mclAutoChange()` with `MCL_GAPLESS = 1`, which takes `mclNextSong(1)`'s
  handoff and sends nothing. The other path, `mclStartPlayer`, must not run under a playing `hciplayer`: its
  sender (`0x5d6d08`) mutes the DAC and sends `{set-songurl\...}`, which `hciplayer` only stores for its wait
  between files (`0xb12034`), and stock unmutes only at an output open, resume or seek. With the output kept
  open, playback would run on in silence.
- **Play time at the handoff:** `mclAutoChange` (`0x5d8944`) copies `(cur, total)` before `mclNextSong(1)`
  (`0x5d8b40`) and then runs its preload test on that stale copy (`0x5d8b58`..`0x5d8bc4`), which after a faded
  end can preload Track C while the record is still A to B's. So before the call, `xfade_auto_change()` zeroes the
  shared play time (`MCL_PLAYINFO + 8` / `+ 12`, under `MCL_TIME_MUTEX`); the early preload then handles C.

## Settings and files

| Path | Kind | Values / default |
|---|---|---|
| `/mnt/data/m1plus/playback-crossfade` | flash setting | one character: `a`..`l` on with 1..12 s; `A`..`L` off with 1..12 s kept; missing or other: off, 5 s |
| `/mnt/data/m1plus/playback-crossfade-auto` | flash setting | `0` Always; missing or `1` Keep Albums Gapless |
| `/tmp/m1plus-xfade` | tmpfs | 20-byte `xfade_record`: `M1XFD01\0`, `int seconds`, `int seq`, `int keep` |
| `/tmp/m1plus-xfout` | tmpfs | 8-byte `xfout_record`: `XFO1`, `int rate` the output is kept at, 0 when it is a track's own |

The player writes `xfout`; `xfade_boot()` removes both files. Now Playing's info page reads the rate
(`xfade_out_rate()`) to show Sample Rate as `44.1 → 96 kHz` ([Now Playing](lvgl-player.md)); it is 0 when
`hciplayer` is not running, since a player that went away leaves its record.

## Kept output and conversion (`patch/xfsrc.c`)

Stock closes and reopens ALSA at every track change: the end-of-track cleanup (`0x421864`) calls
`uninit_player(0xff7a)`, whose mask includes the audio output (`0x2`), and reopening takes about 16 ms at the same
format and 180 to 530 ms at another. A crossfade into another rate would end in that gap, so while Crossfade has a
part in a join the output stays open and Track B is converted to its rate. A session whose output is kept in
another format than the track's is **sticky**.

- **`xf_uninit_player`** replaces the `jal` at `0x421864` (the only wrapped `uninit_player` site). It drops bit
  `0x2` and hands `audio_out` to `next_mpctx` only for an automatic gapless change in which crossfade has a part
  and the filter can convert (neither track DSD; for another format, 8-384 kHz, 1 or 2 channels, plain PCM).
  Otherwise the mask is stock's. A skip, a stop, Crossfade off and a join into a podcast, audiobook or stream are
  all stock.
- **A manual change on Bluetooth drops the queue** (`drop_skipped`, any Crossfade setting). A skip leaves the PCM
  open (ao_alsa closes it only for a stop or an error), and Track B's init then drains it, so up to half a second
  of Track A played after Next. The wrapper calls `snd_pcm_drop` first, which leaves the PCM in SETUP; libasound's
  drain then returns at once, with no `Drain` and no 200 ms sleep. Drop and prepare would not do this: ioplug
  drains a PREPARED playback PCM by starting it. bluealsa streams silence until Track B's first frames and keeps
  the transport ([Bluetooth](bluetooth.md#keep-alive-and-silence-fill)). Packets already sent and the headset's
  buffer still play.
- **`xf_ao_init`** (ao_alsa's init slot) clears the sticky state: every real open is native.
- **`xf_reinit_chain`** wraps the swap's `reinit_audio_chain` call (`0x421de8`). With the output open, stock sends
  a control to `sh_audio->afilter` before allocating it, and a preloaded track has none, so the wrapper allocates
  it. In a sticky session it also keeps stock from inserting its own resampler, sets the chain's target rate
  (`af_stream + 0x28`) to the output's (else `af_add`'s check at `0x44ccac` removes our filter) and fills the
  bits a sample (`sh_audio + 0xd8`) that only stock's open path sets, or `{media-info}` reports a wrong format.
- **The filter converts** (`patch/peq_player.c`): at `REINIT` with a kept rate it forces float and runs Mono, EQ,
  Crossfeed, VU and Crossfade after conversion. The `af_format` after it rewrites the `af_data` it is handed, so
  rate, channels, format and bps are restated on every block. The converter passes to the next instance when
  rates and channels match (`leave` / `adopt`).
- **`flush_tail`:** ao_alsa writes whole 4096-byte bursts and the remainder stays in `sh_audio->a_out_buffer`
  (`+0x78`, length `+0x7c`), which `uninit_player` frees. The crossfade ends Track A itself, so before a kept swap
  the wrapper writes it as the final chunk; otherwise a few ms of Track B are lost (a tick).
- **Pause returns to the track's own format** (`xf_ao_pause`, `xf_ao_resume`): in a sticky session with no fade
  running, pause lets the queue play out, and resume runs `uninit_player(2)`, `reinit_audio_chain` and the
  driver's resume, as stock does on an output change (`0x4303f0`).

## Stock `hciplayer` reference

Verified in the disassembly of stock `hciplayer` (mplayer 1.3 with vendor changes).

- **Globals:** `mpctx` pointer `0xafb030`, `next_mpctx` `0xafad90` (`0x2a0` bytes), `NEXT_STATE`
  `0xb11fe8`, `NEXT_CODEC_INITED` `0xb11f70`, player flags `0xb1208c` (`0x2` output, `0x40`
  stream, `0x200` demuxer, `0x400` codec), gapless switch `0xb12058`, `ao_data` rate / channels /
  format `0xafb3a0` / `0xafb3a4` / `0xafb3a8`, buffersize `0xafb3b4`, outburst `0xafb3b0`. The
  skip flag `0xb1206c` and the close flag `0xb12070` are read inside the stall helper (below),
  at `0x42b758` and `0x42b748`; the payload pins those two words.
- **Time budget:** the player loop calls a helper (`0x42b710`) every pass, which sets a byte (`0xb12068`) that
  the command thread clears; after six misses at least 1000 ms apart it calls `exit(1)`, so a player thread away
  from the loop for about 6 s is killed. Everything the payload does on that thread stays far under it.
- **Swap** (`0x422278`): copies `next_mpctx` over `mpctx`, clears `NEXT_STATE`, sets flags
  `0x240` (`0x640` when the codec was initialised), then `reinit_audio_chain` (`0x42e894`) at
  `0x421de8`. With flag `0x2` clear it initialises the filters at the native format and opens the
  output (`0x42ea20`); with it set it rebuilds only the chain against the current `ao_data`.
- **ao_alsa** driver table `0x8908f4`: control `+4`, init `+8` (`0x4389e8`), uninit `+0xc`
  (`0x4386ec`), reset `+0x10` (`0x439c60`), get_space `+0x14` (`0x4381bc`), play `+0x18`
  (`0x43b3f4`), pause `+0x20` (`0x4385c4`), resume `+0x24` (`0x43884c`). Init reuses an open PCM
  when the gapless switch is on and rate, channels and format equal the remembered ones (`0xafb364`
  to `0xafb36c`, set to -1 at a file start without a preload request); otherwise it drains (not on
  USB) and closes it, then reopens. Uninit closes it only when `[0xb12070] == 1`. ALSA's own resampling is off
  (`set_rate_resample(0)`), so the hardware rate must exist. The buffer is 16384 frames. The
  device is `plug:bluealsa` on Bluetooth, `hw:1,0` on USB and `plughw:1,0` on hardware types 14 and 15.
- **Chain negotiation** (`0x44d040`): for a rate mismatch stock asks the filters, last to first,
  with `control(af, 0x40000100, &rate)`, and inserts `resample` or `lavcresample` when none
  accepts. Our filter is added later by the playback loop (`af_add`, `0x44d5b8`), so it is not in
  the chain to answer at that point.
- **FLAC seek threshold:** the float at `0xb26450`, written by `demux_audio`'s seek and cleared
  when that demuxer closes; `flac_decode_frame` rejects every frame that starts before it. It is
  global, not per decoder.
- **libswresample:** `swr_alloc_set_opts` `0x724c8c`, `swr_init` `0x41e38c`, `swr_convert`
  `0x726210`, `swr_free` `0x41e330`, `av_opt_set_int` `0x6fae40`; plain O32 calls, 64-bit
  arguments in even register pairs. `tools/mod_player.py` pins each prologue.

## Known limitations

- Automatic transitions only; Next / Previous cut as in stock.
- A sticky session keeps the first track's rate and resamples later tracks until a pause, a skip or a join that
  crossfade stays out of. Its pause takes effect up to about 0.4 s late, and resume reopens the output.
- Outside a sticky session, a join into another format that does not fade reopens the output as stock does. DSD,
  more than two channels and rates over 384 kHz reopen it in any session.
- The kill switch is not looked at when the output is kept: created mid-session, it stops the conversion while
  the output stays at the other rate, so the next joined track plays at the wrong speed until a reopen.
- Tracks under 10 s are not faded.
