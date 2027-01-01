# Home cover build

**Sources:** `patch/homecover.c`, `patch/durations.c`, `patch/lvset.c` (the Cache page), `patch/lvextra_pages.c`
(`lvcovlist_open`), `patch/lvgl/lvhom.c` (`put_pill`), `HC_*` in `patch/offsets.inc`.

[Home](menu.md#home) builds the missing album cover files in the background with the shared worker
([covercache](covercache.md)) and shows a progress pill at its top. The same pass measures track durations and fetches
artist photos. No hook and nothing at boot: `lvhome_open` calls `homecover_start`, which registers window events and
arms a one-shot (`HC_START_MS`, never in the boot window) only when work is expected.

## The pill

LVGL Home draws it from `homecover_home`: a label with `done/total`, a progress bar and a stop button, and the content
below moves down by `HC_H`. It shows only when the worker has a job, so a complete library never sees it. It goes when
done, in the background and on destroy. A sync icon in the status bar shows on every page while any set runs
([lineout](lineout.md)).

**The x** stops Home's work for the session: timers go, finished durations are saved, a set Home owns is cancelled
(never joined here). Home starts nothing again until a reboot or Rebuild Covers. It writes nothing, so after a reboot
the pill comes back. A set another page owns is never touched.

## The check and the stamp

Whether Home has work is decided before anything is queried or scanned (`hc_expect`).

`/mnt/mmc/.m1plus/cache-stamp` has one line per part: `covers <albums> <hash>`, `tracks <albums> <hash>`,
`artists <albums> <hash>` (decimal count, 8 hex digits: the stock Albums count and the order-independent sum of
`cc_album_key`; the covers line ends with `ART_LETTER`). A line is written (atomically) only when its part ran to the end; otherwise it stays as it was.

| Case | Line written |
|---|---|
| covers: every album has a file or marker (also an empty library) | covers |
| covers: set ended by a stall (the hung album has its `.bad`) | none; the next foreground scans again and skips it |
| covers: truncated (more missing than `CC_MAX_JOBS`, or a path copy failed) | none; the next chunk is chained |
| covers: an album left without a file although it may have art (`cc_build_missed`, in any chunk) | none, and one that was there goes; the next foreground tries it again |
| failed list copy | none; Home asks again |
| tracks: table complete (also no songs) | tracks |
| no songs although there are albums (stock reports a failed query as empty) | none; Home asks again |
| artists: set finished unstalled, untruncated, every artist fitted | artists (also when nothing was queued) |
| empty album list (may be a failed query) | written as 0, never trusted: every foreground asks again |

Clear Cover Cache drops the covers line, Clear Track Durations the tracks line. The database files' state
(`hc_dbsig`: `database.db`, `-wal`, `-journal`) is remembered in memory with the last signature.

On Home open and every foreground:

- a missing stamp line or a pending rebuild request: work is certain (with no card: nothing). The pill shows at once
  in a waiting state ("Checking library…" or "Rebuilding …", animated dots); the albums are queried after the delay;
- else, the database changed (a play changes it too) or no signature since boot: a silent probe queries the library
  once, and shows the pill only if it differs from the stamp;
- else nothing: no pill, no timer, no query.

Coming back to Home with the pill up restarts sooner (`HC_RESUME_MS`).

**Known limit:** a song added to an existing album changes neither count nor key sum, so Home does not see it; the
album page measures its duration. After a reboot, or a database change, the first Home open costs one album query.

## The build

- If the worker is held (`cc_build_busy`), nothing happens until the next foreground. Otherwise the albums are copied
  (`cc_albums`; `recent_rekey` corrects Recently Played's keys from them), a `CC_MISSING` set is scanned in steps of
  `HC_BATCH` so input is served between them, then `cc_build_start` runs (nothing missing, no card, under 16 MB or no
  thread: nothing shows).
- The pins' albums go first, then Recently Played's (`hc_order`), so Home's own placeholders are filled first.
- A poll updates the pill and calls `recent_refresh` and `pins_refresh`. An orphaned worker still in its last album is retried.
- The background ends the pass and stops a set Home owns, so the worker never runs beside Cover Flow's or the Albums
  page's build; the foreground checks again.

## Chunks

A library with more missing covers than one set holds (`CC_MAX_JOBS`) is built in chunks, each resuming where the last
scan stopped: the worker leaves no file for an album whose track is gone, so rescanning from 0 would queue the same
albums for ever.

- The resume record (static, outlives the window) holds the signature, mode, cursor, an order-sensitive hash of the
  cover keys and the rows put first. It is written when a chunk's set finished; a chunk Home leaves is redone. A chunk
  resumes only if signature, mode and hash match.
- The scan runs in stored order (the Artist order would sort the library on the UI thread at every chunk), after those
  rows. If the order cannot be allocated the pass is deferred.
- Only a scan that reaches the end with no stall writes the covers line and deletes a rebuild request. Starting a
  truncated chunk drops a covers line, so it can never skip an interrupted chain. The durations start after the last
  chunk.

## Track durations

After the covers, the pill shows "Measuring tracks" while the worker measures the songs the durations table lacks
([album-page](album-page.md#album-length)).

- Runs when Home owns no set and the worker is free: a `CC_DURATIONS` set (up to `CC_MAX_LEN_JOBS`; a longer library
  takes more passes), walked in steps. CUE tracks with both ends and repeated paths are not queued. Songs already in
  the table are not `stat`ed: a replaced file is re-measured when its album page opens.
- Entries the song list does not name are pruned; an empty list prunes nothing.
- Results are saved every `HC_LSAVE` songs and when the pass ends or is stopped.
- A complete pass is not repeated until the signature changes or the durations are cleared, and writes the tracks line.
- Needs the card (table `/mnt/mmc/.m1plus/durations`) but not 16 MB free.

## Rebuild Covers

Settings > Library > Rebuild Covers asks in the [confirm dialog](ui-rules.md#confirm-dialog); Yes writes
`/mnt/data/m1plus/covers-rebuild` (`REBUILD_FILE`, survives a reboot), clears the stop flag and toasts "Covers will
rebuild on Home" ("Storage unavailable" if the write fails).

With the file present the set opens in `CC_REBUILD` mode (every album with a track path), also chunk by chunk. The
request is removed only when the scan reached the end and the set completed, or at once when no album has a path. An
interruption leaves it, and the next foreground redoes the unfinished chunk; files are replaced atomically.

## Rebuild Artist Photos

Settings > Library > Rebuild Artist Photos writes `/mnt/data/m1plus/artists-rebuild` (`AREBUILD_FILE`) the same way. Home
then forces every artist; cover files, `.bad` files and the covers request are untouched. Before the worker starts, a
complete walk saves the purity map (`ap_lib_save`). Details: [artist photos](artist-photos.md).

## Artist photos

After the covers of the last chunk the same album copy is walked again (`cc_build_add_artist`); the artists without a
result become jobs in the same set, after the covers.

The artists line is separate from the covers line. It is written when the set finished unstalled, the cover pass was
not truncated and every artist fitted (a library over `AP_LIB_MAX` albums has no artist photos and is stamped at once).
With only this line stale the cover scan is skipped. A library change makes both stale; the Clear actions do not drop
it. Discovery rules and cache: [artist-photos](artist-photos.md).

## Cache page

Settings > Developer > Tools > **Cache** (`POD_CACHE_PAGE`, drawn by `lvset_open`,
[lvgl](lvgl.md#settings-and-grouped-cards)) is a read-only card page: cover counts and size (Albums, Covers, No art,
Missing by the `CC_MISSING` rule, Old files), worker Status, Artist Photos, measured Track Durations, and the two Clear
actions.

- Counting runs only while the page is open (`homecover_cache_open`), a few entries per tick; unknown values are an
  ellipsis.
- **No art** and **Missing** open a list when above 0 (`lvcovlist_open`); a row opens the album. No art counts marker
  files (also of albums no longer there), the list shows albums, so they can differ.
- **Clear Track Durations:** after a confirm, `dur_clear` deletes the table and makes Home measure again.

### Clear Cover Cache

Refused with "Covers are being made, try later" while the worker is held (a set may belong to Albums or Cover Flow).
After a confirm, `homecover_clear` drops a pending rebuild request and deletes every regular file in
`/mnt/mmc/.m1plus/covers` a few per tick. Cover Flow's position file is outside that folder ([coverflow](coverflow.md)).
Leaving Settings lets it finish; a build that starts meanwhile stops it. The next Home open queues every album.
