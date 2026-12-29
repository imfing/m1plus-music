# Podcasts data and downloads

**Sources:** `patch/pcmodel.c` / `podcasts.h` (model), `patch/pcnet.c` / `pcnet.h` / `curlopts.h` (network worker),
`patch/pcfeed.c` / `pcjson.c` (feed and JSON), `patch/pccover.c` / `pcpng.c` (covers), `patch/pcnotes.c` (notes).

The card files, episode model, feeds and downloads behind [Podcasts](podcasts.md). Shared request and download rules
are in [network](network.md).

## Files and model

Shows are folders under `/mnt/mmc/Podcasts/` (root matched case-insensitively). Audio: mp3, m4a, m4b, aac, ogg,
opus, flac, wav, wma. A show can supply `cover.*` or `folder.*`.

| File | Contract |
|---|---|
| `.show` | UTF-8 `M1PLUS-SHOW 1`; key=value lines for title, feed, image, checked, modified, author, category and desc |
| `.episodes` | UTF-8 `M1PLUS-EPISODES 1`; tab-separated key=value fields: g guid, p epoch date, d duration seconds, l bytes, f filename, t title, u enclosure URL, x short description, i=1 (the item has its own image) |
| `.archive` | The complete list: the `.episodes` format, newest first, at most 2000 lines and 1.5 MiB |
| `.notes` | Long descriptions keyed by episode identity (`patch/pcnotes.c`) |
| `<filename>.part` | Incomplete download, kept for resume |
| `.m1plus/podcasts/resume` | PCR1 ring: count plus 16-byte hash/position/length/flags slots, most recent first |
| `.m1plus/podcasts/episodes/<key>.jpg` | An episode's own cover ("Episode covers"), 320 px |
| `.m1plus/podcasts/speed` | PCS1: count plus show-hash/mode pairs |
| `.m1plus/podcasts/order` | PCO1: count plus show-hash/value pairs (0 newest first, 1 oldest first). Keyed by the show folder's hash, so a rename resets it. 64 slots, evicted as speed |

- Metadata permits LF or CRLF, ignores unknown fields and strips tabs and newlines from values.
- `pc_load_show` reads at most 64 KB of `.episodes` and keeps the newest 300 entries, then returns them in the
  show's order, so every reader and the queue agree; the order never changes which episodes are listed. A missing
  or bad order value is newest first. With no memory no list is returned (never an unsorted one).
- `pc_ep_of` looks up one playing episode in `.episodes`, else `.archive`, by file name; it reads files, so call it
  on a track change only.
- `pm_merge` combines feed entries and files into local, partial or remote episodes; without metadata the title is
  the file name and the date the mtime. Newest first is date, then file name (digit runs by value, case ignored),
  then entry order; Oldest First is the exact reverse. A show with no metadata (copied files) sorts by natural file
  name alone; a feed show by publication date.
- Refresh preserves old entries whose completed or partial file is on the card.
- Titles fit 95 bytes, file names 127, URLs 320, short descriptions 200 UTF-8 bytes, notes 4096.
- State writes require `m1_card_mounted` and use temporary file, fsync, rename. An unmounted card directory never
  receives persistent writes.

## The complete archive

A subscription keeps the 20 newest feed items in `.episodes` (`PF_KEEP`; entries with a file stay too). That is the
**recent** window read by the Show page, every cross-show reader and the queue. `.archive` is the **complete** list,
read whole only by All Episodes, the search inside a show and Unsubscribe (which must find every `.part`); the Show
page's count reads it once.

- **Memory:** one list at a time: room for 700 episodes, 2700 with an archive. The complete list exists only while
  All Episodes or a search with an archive is open.
- The complete list is `.episodes`, then archive entries not already there (guid, else file name), merged with the
  files. Past 2700 it keeps the newest feed-only episodes, then those with a file, then the rest by date.
- `.archive` is also read when a file or `.part` has no `.episodes` entry, so an old download keeps its title, date,
  place and URL.
- **Refresh keeps it complete:** missing refreshed lines are placed by date, written to a temp file and committed;
  the oldest drop past the limits. A failure leaves it unchanged and the refresh still succeeds. A show with no
  archive gets none.
- **Job** (`pn_arch_*`): one job in the shared slot, up to three tries one second apart for network errors,
  time-outs, stalls, 5xx, 408 and 429; 300 s and 60 s per-attempt limit, 32 MiB decoded cap, newest 2000 items.
  Refresh and Unsubscribe are refused while it runs. No long descriptions are written for archive items.

## Network and feeds

Two lanes (`patch/pcnet.h`), each a detached thread that never touches widgets; the UI reads generation and status
records.

- **Jobs:** refresh, search, preview, chart, archive fetch, the LibriVox catalog ([audiobooks](audiobooks.md)) and
  other pages' jobs share one slot; `PN_BUSY` to the next. A book download has its own thread. The Radio directory
  fetch ([radio](radio.md)) is refused while a job runs; the reverse is not checked.
- **Downloads:** the episode queue has its own thread, one episode at a time, beside a job. No page pauses it. A
  download stops only when its row cancels it (`.part` stays) or removes it (Remove Download, Delete, Unsubscribe).
  32 entries in RAM; a reboot leaves partial files paused.

**A download's life is its slot's state**, and every move is one row of this table, made under one mutex:

| Event | Who | From → to |
|---|---|---|
| ADD | page | FREE → WAIT (the look in the queue, the RESUME below and the new entry are one hold of the mutex) |
| CLAIM | thread | WAIT → ACTIVE |
| CANCEL | page | WAIT → FREE; ACTIVE → STOPPING |
| DROP | page | WAIT → FREE; ACTIVE, STOPPING → DROPPING |
| RESUME (an add of one being paused) | page | STOPPING → ACTIVE |
| PUBLISH (the rename) | thread | ACTIVE, STOPPING → PUBLISHED |
| END (done or failed) | thread | ACTIVE, STOPPING, DROPPING, PUBLISHED → FREE |
| HALT (the thread stopped its transfer for a pause or a drop) | thread | STOPPING, DROPPING → FREE; ACTIVE → WAIT |

- **STOPPING is a pause:** held bytes are flushed and the `.part` stays. A tap again is kept both before the run's
  end (HALT requeues it) and after (the add finds the slot free).
- **DROPPING is a cancel that leaves nothing:** the page unlinks the `.part` at once; the thread writes nothing,
  never renames and keeps no failure. The only way out is END; a new add queues behind it.
- **PUBLISHED** is downloaded: no cancel or drop moves it. Delete and Remove Download unlink the file; Unsubscribe
  keeps it.
- An episode queued while the thread ends is taken up by it; the downloads' timer starts a queue whose thread could
  not be made.

**Requests** verify against the firmware CA bundle, with bounded redirects and connect and transfer guards. Missing
Wi-Fi, an invalid clock or missing certificates give explicit errors. Feeds: 8 MiB cap, 120 s. **Conditional
requests use the server's Last-Modified, never the device clock.** A 304 keeps the episodes; a missing episodes file
forces an unconditional retry.

**Feed parser:** streaming RSS (**no Atom**) keeping the 20 newest enclosed items. Descriptions, titles, author and
category are entity-decoded a second time (`pf_unent`) because some feeds escape twice. The show title is kept after
the first refresh unless the stored one, decoded again, is the feed's (`pf_title_healed`). Local file names keep the
old text. Episodes are written before show metadata. Cover failures do not fail the feed or replace user art. Large
JPEG and PNG art is reduced to 192 px by bounded-memory decoders; display decoding refuses over 2.1 million pixels.

**Episode covers** (`pn_ep_cover`, `lpc_ep_cover`): cached art first. Only an Apple Podcasts directory searches for
missing art, by title and show in the region's store; Podcast Index and offline visits use the cache alone.

- A record must have the show's name or feed URL (shows share simple guids like "1"): matched by guid, then title
  without a leading number.
- `pn_ep_prune` keeps `PN_EP_KEEP` (200) files named `<key>.jpg` or `.src`; the key is feed URL and guid. Previews
  open by row. Repeated guids key by enclosure URL and title, and match by title and show.
- One lookup per visit when the job slot is free; leaving cancels it. Only an item with `i=1` shows the show cover
  while waiting. No full-size RSS image is fetched.
- Nothing is asked while Podcast Discover is off, for a show without a feed address, or for one titled by its
  address (a private feed's address holds its key; `pn_ep_private`).

## Download safety

The shared rules (`.part`, rename, reserve, Range, If-Range) are in [network](network.md).

- Requests use the stored enclosure URL, not an expiring redirect. Data is flushed in 512 KB chunks, then the
  folder is synced.
- A partial asks `Range: N-`: 206 appends, 200 restarts, 416 or a range error restarts once. A 206 starting
  elsewhere than N is a refused range.
- Within one run a strong ETag makes the next attempt send `If-Range`. No record is kept on the card: a `.part` of
  an earlier run resumes on its size alone.
- A `text/*`, JSON or XML type is no episode. `NET_RESERVE_KB` (32 MiB) stays free (`net_room`). Bodies over 2 GiB
  and paths over 240 bytes are refused.
- Transient failures retry after 10, 20 and 40 s; certificate, storage and terminal HTTP errors fail at once. A
  non-empty partial survives errors and cancellation.
- There is no automatic new-episode download or persistent retry queue.
- Active transfers hold the stock power timer so standby (which stops Wi-Fi) does not happen; the screen may go off.

## Limits

- 100 shows ("Too many shows"; the first 100 folders are read), 300 feed entries per show (an archive 2000), 2700
  episodes in a list, 400 examined files (2400 with an archive), 4096 resume slots, 64 speed and 64 order records.
- A recent list is cut at 300 entries, so a show with more than 300 downloaded old episodes shows the newest 300.
- A refresh that adds an item whose file name equals an older archive item's does not number it "(2)" as the full
  fetch does.
- No cover of its own for an episode Apple does not list, even if the feed names one (often 3000 px progressive,
  which the decoders refuse). A show without an Apple id whose feed image is a progressive JPEG gets no cover.
