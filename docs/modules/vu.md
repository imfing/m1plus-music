# VU Meter Mode

**Sources:** `patch/peq_player.c` and `patch/vu.c` (the level tap), `patch/vu.h` (the shared level record),
`patch/vupage.c` (the page), `patch/lvgl/lvpix.c` (LVGL fullscreen pixel view), `tools/vu_art.py` (the art:
drawing code shared by the preview and the build, the reference needle), `VU_*` in `offsets.inc`.

A fullscreen portrait Now Playing page: two needle VU meters (left above right) that follow the playing
audio. Opened from the More sheet's Display Mode page (**VU Meter Mode**, between Vinyl Mode and Lyrics
Mode; [playmore](playmore.md)) or by the Idle Display timer (**VU Meter**; [bigcover](bigcover.md)). No
setting, no hook, no pinned stock word beyond the player tap's.

## Look

Two cream dials in a brushed aluminium faceplate with PEAK lamps, over the Vinyl page's chevron, status line,
text and keys. **0 VU is an automatic reference level** that follows the programme ([below](#automatic-level)).

## The level tap

- In `play()` of `patch/peq_player.c`, after the stages, so the meters show what is sent to the output (after EQ,
  Mono, Crossfeed; before the DAC's hardware volume). Read-only: it never changes a sample. It also measures in
  `pass_native`, on the untouched native integer blocks.
- Peak and sum of squares per block and channel, full scale 1.0. Mono drives both meters. DSD and special formats
  give no levels, and the needles park.
- **Only while watched:** the player measures only while `VU_FILE` (`/tmp/m1plus-vu`) exists and starts with
  `VU_MAGIC`; otherwise the cost is one failed `fopen` per block. The page creates it while it is in front with
  the screen lit and unlinks it otherwise. `vupage_boot` (from `home_boot`) removes a stale one.
- **Timing:** each entry carries `due_us`, the CLOCK_MONOTONIC time its first frame is audible: filter time plus
  the output's delay, read from `mpctx->audio_out` (`mpctx + 8`) `->get_delay` (+0x1c), a `float ()` in seconds,
  the call stock's `playing_audio_pts` (`0x430494`) makes on the same thread. No hciplayer word is edited; seven
  are pinned (`PINS`, `0x4268ac`..`0x43052c`). Not counted: decoder read-ahead and the filters after ours.

### The record (`patch/vu.h`)

`vu_record` / `vu_entry` in `patch/vu.h`, shared by both binaries: a ring of 64 entries in the same file (tmpfs,
never fsynced), rewritten whole by one `fwrite` per block.

- Short blocks are joined, so the ring covers at least 640 ms. It continues across tracks, so the end of a track
  stays until it has played. A stream with no levels writes `rate 0 / channels 0`.
- **Reading:** take the whole record and keep it only when `seq == seq_end`. The audible block is the newest entry
  with `due_us <= now < due_us + dur_us`. A quiet passage still writes entries; a stall shows as `now_us` / `seq`
  standing still.

## The art (`tools/vu_art.py`)

The drawing code is shared by preview and build: the pictures, layout constants, needle law (-20 .. +3 VU) and
the reference needle `draw_needle`, which `vp_needle` ports. The dial print is drawn with Jost (OFL,
`assets/vu/`) at build time only.

## The page (`patch/vupage.c`)

Built like the Vinyl page ([vinyl](vinyl.md#the-page)), with its keys, text, touches and title face: the chevron
or a pull down closes, the keys play / pause, previous and next, a tap above the keys plays / pauses (or closes a page opened by
`vupage_open_idle`). It ticks at `VU_TICK_MS` while anything moves and `VN_IDLE_MS` at rest; with the screen off
it does no visual work. Keep Screen On: [bigcover](bigcover.md#keep-screen-on).

- **No signal** (no file, wrong magic, `rate == 0`, no new block for `VU_STALL_MS`, or not playing): every
  needle goes to rest.
- **RMS:** the levels of all entries audible since the last tick are summed. The needle angle is linear in the rms
  voltage. A full-scale sine is -3 dBFS rms = +11 VU, so it pegs.

### Automatic level

`vp_level`: one reference for both channels, so the L/R relation is kept. It tracks the louder channel's
long-term rms power so the average sits 3 dB below 0 VU (`VP_TAU_SLOW`; `VP_TAU_FAST` while the needle stays
pegged), within `VP_LT_MIN` .. `VP_LT_MAX`. Silence, pause and stop leave it alone. It is kept across track
changes and reset only when the page is opened again.

### Ballistics

A damped second-order needle (`VP_OMEGA`, `VP_ZETA`) integrated by elapsed time, about 300 ms to 99 % of a step.
A needle that has all but arrived is snapped to the target, so the tail never decays into denormals (they trap
on the MIPS FPU). Opening kicks the needles once, like a meter powered up.

The PEAK lamp lights at 8 dB above 0 VU or at digital full scale (`VP_PEAK_FS`), holds `VU_HOLD_MS` and fades.
Each meter invalidates only its own rectangle. The budget is 1.5 M instructions per tick.

## Wiring

Display Mode row "VU Meter Mode" (`lvp_more_act` -> `vupage_open()`); Idle Display picker "VU Meter"
(`ACT_IDLESET` arg 5, saved `4\n` in `nowplaying-idle`; `lvp_idle` -> `vupage_open_idle()`). Both return -1 when
the page cannot open.
