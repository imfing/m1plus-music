# Mono Audio and Crossfeed

**Sources:** `patch/stereo.h`, `patch/stereo.c` (the stage and the record reader), `patch/peq_player.c` (where
it runs, `peq_seteq_flag`), `tools/mod_player.py` (hciplayer edits), `patch/stereoset.c` (demo: settings,
effective record, player notice).

Two optional stages in the hciplayer float path, set from Settings > Playback Settings > Volume & Sound. The
crossfeed is Boris Mikhaylov's bs2b (libbs2b 3.1.0, MIT): the one-pole designs, level arithmetic and three
settings are his, rewritten for float blocks (acknowledged in the file headers).

## Behaviour

- **Mono Audio:** L = R = (L + R) / 2 on every output, **before** the EQ cascade (per-side EQ bands still apply
  to the downmix).
- **Crossfeed:** bs2b, **after** the EQ. Low 650 Hz / 9.5 dB, Medium 700 Hz / 6.0 dB, High 700 Hz / 4.5 dB.
- Stereo only, float domain, 8-384 kHz. Never for DSD (DSD256/512 on the jacks reaches it as PCM, decoded by
  stock), a special format, or with the kill switch.
- **All off is bit-exact:** both stages return before touching a block, and with Equalizer off too the native
  format passes through.
- A change while playing ramps over 20 ms. A non-finite input sample counts as 0.
- Denormals trap on the MIPS FPU: the filters flush their tails. No new libc import for the maths.

## The record

`/mnt/data/m1plus/playback-stereo` (`STEREO_FILE`), 16 bytes, little endian: `"M1STR01\0"` (8), `int mono`
(0 or 1), `int crossfeed` (0 off, 1 Low, 2 Medium, 3 High). The player reads it at each REINIT and at each
channel-0 gain command. A missing, short, long, bad-magic or out-of-range record is **both off**. demo writes
it whole (tmp, fsync, rename). `patch/stereo.h` is shared by both sides.

## The player

`stereo_pre` runs before `peq_process`, `stereo_post` after it. State is per instance on the heap; the payload
has no `.bss`. On a gapless join the whole stage (weights and filter memory) is carried to the next instance,
which then ramps to what its own record asks, so a change at the join does not jump.

**EQ off keeps the filter.** Stock removes the hciplayer filter when the Equalizer switch is off (`mcl-seteq`
flag 0), and the stage needs it. So the patched `strtol` call (`SETEQ_CALL`, [peq](peq.md#engine))
answers 2 for an off flag: stock takes its flag-2 path, which adds the filter at each file, sends GAIN SET and
never reads the Equalizer switch. Stock's `set_equalizer_value` still sends flag 0 when the switch is off, so
the takeover is what keeps the filter.

- With `eq_off` the curve is bypassed. With both options off (or a non-stereo track) the native format passes
  through: playback is stock's bit for bit. One exception: a gapless join whose carried stage still has weight
  finishes its fade in float for the rest of that track.
- When the filter must leave native pass-through mid-track, `peq_seteq_flag` calls stock's removal once so the
  filter is rebuilt, and the option ramps in.
- The kill switch gets stock's own flag back.

Pins are in `tools/mod_player.py`; every pin fails the build on a mismatch. `strtol` is the only libc addition.

## Settings and the record

The user's choices are `/mnt/data/m1plus/playback-mono` (`1\n` on) and `playback-crossfeed` (`0\n`..`3\n`);
anything else is off. A failed save changes nothing. Reset All Settings removes the derived record with the
folder.

`stereo_sync(output)` (`patch/stereoset.c`) computes the effective state: Mono on every output; Crossfeed only
when `peqout_current()` is Headphones (jacks and Bluetooth), not on Line Out or USB DAC. The value row still
shows the chosen level there. The record is written only when it differs, and the caller then tells the player
with `set_equalizer_value(equalizer_mode)`. A failed write is retried on the next call; a busy flag keeps two
threads from writing at once.

It runs only inside `peqout_sync`: the status bar timer, the Equalizer page and stock's `save_start_player` and
`mclStartPlayer` hooks (which write the record and send no command, since the player reads it at REINIT), and
on a setting change. No new hook, timer or boot work.
