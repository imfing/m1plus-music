# Subsonic downloads

**Sources:** `patch/sbdl.c`, `patch/sbsrc.c` (the rows, Download All), `patch/sbapi.c` (the lyrics request).

Downloading songs from a [Subsonic](subsonic.md) server to the card: the queue, the files and their manifest.

The shared request and file layer is in [network](network.md).

- **One worker, a queue of up to 1024** (`SBA_DLMAX`), oldest first. Rows wait in `dlq.idx` (one `O_APPEND` write,
  no sync: a lost line is a download asked again).
- **The queue is the worker's** (`patch/m1job.h`): only the worker changes slots and `dlq.idx`. The UI posts ordered
  messages (`sbd_post`: add, cancel, cancel all, resume), applied also mid-transfer; it reads the slots with
  unapplied messages laid over them (`sbd_view`). Not a shared state table, which rules out its races.
- **Survives a reboot** but nothing starts by itself: `sba_dl_resume` (root open or tick) or the next add. A cancel
  appends `-=<id>` first; the last line for a track wins. An unreadable `dlq.idx` is `SBA_STORAGE`: fetching stops
  and rows are kept.
- A failure that is not the track's (server, Wi-Fi, clock, certificate, network, login, card, memory) stops the
  worker and leaves the rest waiting, so the device may sleep; resume puts the stopped track last. A track's own
  failure does not stop it.
- **Files:** `/mnt/mmc/Subsonic/<artist>/<album>/<nn> <title>.<suffix>`, artist the ALBUM's, `<disc>-<nn>` from disc
  2. Names are cut and FAT-unsafe characters become `_`. An unknown file of that name is adopted, never overwritten;
  one owned by another track gets ` (2)`. Names compare case-folded (exFAT) and `st_dev` / `st_ino` are checked, so
  a second track never adopts and later deletes the first's file.
- **Safe resume** (`sbn_download`): the first byte saves `<part>.etag` (server, user, track id, strong ETag; without
  one no `.part` is kept). Resume needs it: `Range` + `If-Range`, a 206 from N to the last byte with that ETag, else
  from 0. A text, JSON or XML type or a redirect is `SBA_NOTAUDIO`; the finished file needs the announced length and
  a first byte not `<`, `{` or `[`.
- Failure words are `sbs_message`'s; a failure toasts once.
- **Manifest** `dl.idx`: a line per finished track, replaced atomically; over 4 MiB (`SBD_IDX_MAX`) it reads as
  empty and is never overwritten, nor is one that was not read whole. A file deleted by hand is dropped when found
  gone.
- **A row is its account's** (`u`, `sba_account`: server address and user), since ids mean nothing to another server.
  Another account's downloads are neither listed, played nor removed, and its files keep their names; they are back
  when it is. Signed out, all are listed. The same server at another address is another account. Rows from before `u`
  are given the account when it is about to change (`sba_dl_claim`, temporary).
- **Downloads join the local library:** the worker calls stock's `scanSpecFolder` per folder. Remove Download does
  not remove it there until the next scan.
- **Downloads page:** Songs and Albums views ([songs](songs.md#albums-and-songs)), remembered in `subsonic-downloads-view`. Songs view shows waiting downloads first under "Downloading" with **Clear**, then finished downloads; Albums view groups finished downloads by album offline, with whole-album removal, and shows a **Downloading** link while downloads wait.
- **Lyrics:** a finished song gets `<name>.lrc` beside it, from the cache or asked for on the same worker. A file that
  is there, or comes meanwhile, stays (`O_EXCL`), a failure is no failure of the download. The manifest row keeps a hash of what was written (`k`), and Remove
  Download takes the lyrics along only while the file is still that.

## Limits

1,024 files (`SBA_DLMAX`), one at a time; a stall is under 512 B/s for 45 s; 32 MiB of the card stay free
(`SBA_RESERVE_KB`).
