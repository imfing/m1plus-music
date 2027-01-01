# Cover cache

**Sources:** `patch/covercache.c`, `patch/covercache.h`, `patch/pccover.c` (shrink), `patch/pcpng.c` (PNG);
`COVER_PINS` in `tools/pod_pins.py`.

The shared album-cover thumbnail cache, the one worker that builds it, and hook 59 for the playing cover.

## Files

- `/mnt/mmc/.m1plus/covers/s<key>-168.jpg`: one 168 px thumbnail per album, made from the album's first track
  (the album row is its first track by the query filter, [payload](payload.md) hook 6). Key = FNV-1a of artist
  then album, never 0 (`cc_path`, `cc_album_key`).
- An empty file is a "no art" marker: both extractors failed, not retried. None is written over an existing
  file, for a vanished track, or when the rename failed (the next open retries).
- Every file is written to `.tmp` and renamed. Nothing is written outside the card. Clear Cover Cache
  ([homecover](homecover.md)) or deleting the folder from a computer clears it.
- Stock's `/mnt/mmc/.downpic` is keyed by an MD5 we cannot reproduce and holds 90 px images, so it is never read.
- One size only. The [Pod](ipod.md)'s larger pane uses `demo`'s playing-cover file for the playing track and a
  transient extraction to `/tmp` (`cc_build_add_file`: no cache file, no marker).
- A song whose own key has no file takes the library album's of that name (`cc_page_cover`; misses are
  remembered for the last `CC_RECENT_ALBUMS` names, and the files are checked again each time).

## Playing cover

Hook 59 (`cc_play_embedded`, `cc_play_folder`; `PLAYCOVER_PINS`) replaces the two local cover calls inside stock's
`parseplaycover_thd`, keeping stock's queue, `.downpic` lookup, streaming branches and `parse_cover_mutex` intact.

- One decode of the chosen source (FLAC front cover via `flac_scan_ex`, tiny embedded art `< 168 px` or FLAC icon
  falling back to a folder image `>= 168 px`, or folder scan via `art_folder_find`) writes up to `CC_PLAY_HI_PX`
  (320 px) into `CC_PLAY_HI_TMP` (`/tmp/m1plus-npcover.jpg`) and shrinks it to stock's destination (`dst`, capped
  below 92,161 bytes for SyncLink). Pictures no larger than `dst` write native size to `dst` only.
- Uses a private temp file (`/tmp/.m1plus_play_art`), never locks `parse_cover_mutex` (stock already holds it), and
  never touches the builder's state. A seqlock-protected slot publishes the path to [Now Playing](lvgl-player.md)
  (`cc_play_hi_file`) and [Pod](ipod.md) (`cc_play_ours`).
- Falls back to stock before `home_ready()`, on `/mnt/mmc/m1plus-off`, or on unsupported, oversize progressive JPEG, or
  corrupt input.

## The builder

One job set and one pthread for the whole app (`cc_build_*`).

Modes: `CC_MISSING` (only missing covers), `CC_REBUILD` (extract every album again and rename over the file; an
album that now yields nothing keeps what it has), `CC_DURATIONS` (track lengths, [album-page](album-page.md)).

- **One worker at a time, app-wide.** A page that finds the set taken starts nothing. A stopped worker still
  inside its last job is orphaned: it keeps the set (`cc_build_busy`) and a later call joins it.
  `cc_build_stop` never waits for it (stock's art call cannot be interrupted). Users: Cover Flow, the lists and
  grids (`lvlists.c`), the album page, Audiobooks, the Pod, [Home](homecover.md) and the
  [artist photos](artist-photos.md). It runs at nice 10 (`setpriority`, o32 syscall, no import).
- The worker touches only its jobs (strings copied on the UI thread), its `volatile` counters, the card cache
  folders and the stock art calls under `parse_cover_mutex` (the lock every stock caller holds). Never a widget,
  a deque or the image manager. `art_lock` checks the cancel flag, so a Back that waited behind a stock parse
  skips the extraction and writes no marker.
- The shared `/tmp/.tmp_picture` is renamed to `/tmp/.m1plus_art` under the lock and shrunk after the unlock.
- A progressive JPEG over 4 MP (`PV_COVER_PROGRESSIVE_PX`) or 8192 px on a side is refused (`PV_REFUSED`;
  libjpeg buffers all its coefficients) and stock is not asked for it; after an embedded one the folder is still tried.
- No build below 16 MB free, without a card, or if `pthread_create` fails.

### Hung jobs

A cover that hangs the worker must not hang the boot or the pages.

- `covers/.inflight` records the job, written once `art_lock` holds the lock (or before the FLAC scan, which needs
  none) and removed after the extraction. A job that only waits for the lock has no record.
  `cc_build_open` turns a leftover one into a strike (`s<key>-168.jpg.try`; a power-off is no proof) and a second
  strike into `s<key>-168.jpg.bad`. No set queues a key with a `.bad`.
- Rebuild Covers removes every `.bad` once (`cc_clear_bad`), so each album gets one retry.
- `.bad` and `.inflight` are text, one field per line, ending with `end`: `m1plus cover 1`, `key`, `build`,
  `track`, and in a `.bad` also `result`, `phase` (where progress stopped, not proof the file is corrupt) and the
  image's path, size and format when known. A bad `.inflight` is removed and no one is blamed.
- **Stall watchdog.** `cc_build_done` stops a set whose counter has not moved for `CC_STALL_MS`: the worker is
  orphaned, the set reads as finished, `cc_build_stalled` stays true until the next open, and a pending Rebuild
  Covers request is kept. The watchdog writes the `.bad` itself (on the UI thread, so a stalling card can still
  block it) and removes the `.inflight`. A job that still returns and publishes its cover clears its `.bad`.
  `CC_DURATIONS` sets are not watched.

### Page rules

- A page stops only a set it started; leaving a page stops its worker.
- Cover Flow scans synchronously before its Preparing screen (that screen has no scan state). When refused only
  because an orphan is finishing, it retries (`lcf_work`).

## Cover resampling

Both steps are exact area averages: stock's four-tap bilinear skips pixels on a 6:1 reduction and aliases.

- **Extraction** (`art_make`, worker thread). For FLAC, `art_flac_scan` reads every `METADATA_BLOCK_PICTURE` and
  takes the album's cover (`flac_rank`), where stock takes the first picture whatever it is. A file whose blocks hold no
  picture goes straight to the folder (taglib reads the same blocks). Other formats use `taglib_album_picture` to `/tmp/.tmp_picture` (2 JPEG, 1 PNG,
  0 none). `art_folder` reproduces stock `toolsGetExternCover`'s folder-image choice (`folder.*`, `cover.*`,
  `<track>.*` first; JPEG at most 6 MiB, PNG 1 MiB). When the embedded picture is under `168 px`, or a FLAC icon
  of any size, a folder image `>= 168 px` is preferred, at every output size. `pv_cover` shrinks with libjpeg DCT scaling and one row at a
  time, so no full bitmap of a large picture is held. Output size is stock's (`cc_stock_fit`).
- **Everything else is stock's own call:** a picture smaller than the request, an interlaced PNG, a progressive
  JPEG over 4.2 MP, CMYK, any decode or write error, an unreadable candidate.
- **Cache name:** the leading letter of `s<key>-168.jpg` (`ART_LETTER`) changes whenever the way a cover is made
  changes, so old files are never read again and every cover is rebuilt once. [Home's stamp](homecover.md) carries it
  too. Covers the user picked move to the new letter (`art_last_letter`).
- `cc_box` (grid tiles, mini player, album page) averages the centred square. `cc_smooth` / `cc_smooth_rect` use
  area averaging when shrinking or 1:1 and Catmull-Rom bicubic when enlarging (Pod cover pane, Now Playing, Idle
  Cover, radio logos). `cc_sample` is the nearest sampler. `cc_decode` and `cc_decode_cover` decode cached JPEGs
  across album, artist, Subsonic, radio, podcast, audiobook and `/tmp` cover paths directly through libjpeg with
  DCT scaling (`pv_decode_cover_jpeg`), falling back to `widget_load_image` for PNGs or unsupported inputs.
- `tools/preview/preview_cover_resample.py` compares stock's output with ours.
