# Card script runner

**Sources:** `tools/mod_cardrun.py`, `assets/cardrun/m1plus-run`, `patch/cardrun.c`, `patch/lvset.c` (Card Script
page), `patch/lvextra_pages.c` (`lvtext_open`, script and log viewer), `patch/radio.c` (`rd_dac_take`,
`cr_ext_yield` calls).

The stock rootfs has no network shell (no `telnetd`, `nc`, `tcpsvd` or dropbear) and the UART pads are not
located ([firmware](../firmware.md)). A look at the running system is therefore a shell script on the card,
started by hand from the Card Script page. Nothing runs at boot.

## Runner

`/usr/bin/m1plus-run` is the one file added (mode 755, pinned by SHA-256); no stock file changes. It runs
`/mnt/mmc/m1plus-run.sh` once, as root, from a copy in `/tmp` (no file on the card stays open, so USB storage
and Standby can unmount it), with output in `/tmp/m1plus-run.log`, exit status in `/tmp/m1plus-run.exit` and one
run at a time (`/tmp/m1plus-run.pid`). TERM ends the script and the exit status is still written.

- Writes nothing to the card or flash.
- The kill switch `/mnt/mmc/m1plus-off` is not read: the file is the switch (delete `m1plus-run.sh` to stop),
  and a script must run with the payload off too.
- No checks on the script: whoever can write the card root can run anything, as with `update.bin`.

## Developer page

Settings > Developer > Tools > **Card Script** (`POD_CARDRUN_PAGE`) shows the status and has Run Now / Stop,
View Script and View Log. It is a Developer tool: not in the Control Center or elsewhere. It refreshes by
itself while a run is alive.

- **Run Now:** `cr_spawn` forks twice. The UI process holds open files (the playing track, sockets, input
  devices), which a `system()` child would inherit and keep the card busy. The runner gets its own session,
  so its pid is its group, and all descriptors closed.
- **Stop** is a SIGTERM to the group: a script that ignores it keeps running.
- The viewers show the first 16 KiB of the script and the last 16 KiB of the log. `/tmp` is memory: a reboot
  clears the status and the log.

## External audio hold

A card script can play straight to the DAC with stock `aplay`. The 500 ms UI timer started by Run Now
(`cr_tick`) runs while the script's process is alive or the want file exists. The protocol in `/tmp` is fixed:

- `m1plus-extaudio`: the script wants the DAC; it creates the file and removes it when done.
- `m1plus-extaudio.ready`: the payload creates it once the DAC is readied, and removes it when the hold ends.
- `m1plus-extaudio.yield`: the payload creates it when local music or a station is about to start during a
  hold; the script kills its `aplay` and removes `m1plus-extaudio`. The payload removes it when the hold ends.

Taking the DAC stops a station and local playback, then readies the output as a station start does
(`rd_dac_take`). While held, the power-off timers are kept reset. When the hold ends the DAC is left as it is.

`cr_ext_yield` runs at the start of the `mclStartPlayer` hook (`rd_start_player`, possibly off the UI thread:
no widgets, no timers) and of `rd_begin`. With a hold it writes `.yield` and waits up to 2 s for the script to
let go, then carries on whatever happened; without one it is one `access`. No `hciplayer`, stock file, boot
path or kill switch is involved.
