# Network

**Sources:** `patch/net.c`, `patch/net.h`, `patch/netfile.c`, `patch/netfile.h`.

`patch/net.c` runs one HTTP request: `net_perform` makes, sets up, runs and frees a libcurl easy handle.
Podcasts and its worker's jobs (`patch/pcnet.c`), the radio (`patch/radio.c`) and Subsonic (`patch/sbnet.c`)
fill a `net_req_t` and call it on their own thread. The one other curl user is the scrobble upload
(`su_http`, `patch/scrobup.c`), which makes its own handle and sets the verify options itself.

The firmware imports libcurl's easy interface only (no multi handle), so a request blocks its thread and two
requests at once mean two threads.

## What the layer owns

- **The handle** never reaches a caller; `net_status` and `net_type` read status and Content-Type from a
  callback.
- **Every request:** no signals, http(s) only (a redirect to `file://` or `ftp://` is refused), the app's user
  agent, the CA bundle `M1_CA`. Verification is on: `net.c` sets no `SSL_VERIFYPEER` / `SSL_VERIFYHOST` option,
  so libcurl's defaults check peer and host name.
- **Request options and results** are in `patch/net.h`. The progress callback's non-zero return is Cancel. An
  option libcurl refuses fails the request before anything is sent.
- **`net_init`** (libcurl's global state) is called on the UI thread before a request's thread is made.

## Shared rules for a file download

Downloads (episode, audiobook part, Subsonic track, update package) write a `.part` file and rename it when
done. `patch/netfile.c` holds the shared rules (TLS failure and passing HTTP statuses are in `patch/net.c`):
response headers and Range resume, strong ETag / If-Range, the card reserve `NET_RESERVE_KB` (checked before the
file and as it grows), `fsync` then `rename` then folder `fsync`.

What differs:

- **Podcasts** writes 512 KB chunks with open, append, `fsync`, close (the card is rarely held open), retries
  with waits and resumes a `.part` on its size alone.
- **Subsonic** writes through one descriptor and resumes only with the `<part>.etag` record
  ([subsonic](subsonic.md)).
- **Audiobooks** download on their own thread (`patch/bkdl.c`, one book at a time) with the episode policy
  (`pnw_download`).
- **Software Update** never resumes and checks the package is the offered version before the rename
  ([update](update.md)).

The two ways of writing stay separate: merging them would change how long the card is held and when bytes are
durable. `sbn_download` drops the `.part` on a connection reset (curl 56) and keeps it on a timeout or short
body.

## Whose job it is

`pcnet.c`'s job slot (`pn_slot` over `m1_task_t` in `patch/m1job.h`, mirrored in `pn.busy` / `pn.kind`) runs one job
at a time for Find Cover & Lyrics / Find Artist Photo, Software Update, AutoEq, the Podcasts page and refresh, and
the Audiobooks catalog. A page cancels only its own kinds: `pn_cancel(kinds)` with the `PN_K_*` masks. Downloads are
not jobs: `pn_dl_cancel` (pause) and `pn_dl_drop` take an episode's key, `bd_pause` stops a book's download, Subsonic
and the radio have their own.

Each caller sets its own time-outs, redirect limits, flags and error mapping, and owns its threads, queues and
Cancel ([podcasts](podcasts.md), [subsonic](subsonic.md), [radio](radio.md), [update](update.md)).

## Where it stops

- `net.c` is one request; `netfile.c` is a file on the card. Neither holds a queue, thread or page state.
- Download queues use two models: episodes are a state table under one mutex, changed by pages and thread; Subsonic
  (`patch/sbdl.c`) and Audiobooks (`patch/bkdl.c`) queues are owned by their worker and fed by ordered messages
  (`patch/m1job.h`).
- AutoEq's list and the radio's logo write their small files themselves. The radio has no download queue.
- Pages read status records on their own timers.
- Bulk downloads run at the same time, each on its own thread, beside one job; there is no limit on them.
