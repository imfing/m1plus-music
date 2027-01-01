# The Queue page

**Sources:** `patch/lvqueue.c`, `patch/lvgl/lvque.c`, `patch/queuepage.c`, `patch/queueshare.h`, `patch/upnext.c`,
the queue edits in `patch/shuffle.c`, `QP_*` in `patch/offsets.inc`.

A full-screen LVGL layer over Now Playing: `lvqueue.c` is the controller, `lvque.c` the view, `queuepage.c` the
queue, history, cover and edit helpers. Related: [saving and restoring the queue](queue-restore.md),
[missing files](queue-missing.md). From the Control Center, `lvplay_open_queue()` opens it, falling back to stock's
drawer when our Now Playing cannot open.

## What the stock app does

- Stock's queue button opens `dialog/playqueue_dialog`, a drawer; a row tap calls `start_playqueue(index)`.
- The queue is the deque `PLAY_QUEUE` plus the position `mclGetPlayPos`; every stock reader pairs them.
- Stock cannot remove, clear or reorder; the More sheet's Delete deletes the file. There is no `deque_pop_back`
  import.
- Stock's mode word is 0 List play, 1 Repeat one, 3 Repeat all; [Shuffle](shuffle.md) is our flag.

`lvk_open` refuses when the queue is empty or nothing plays; stock `playing_page` handles stream play types (2, 3,
`0xf0`, `0xf1`).

## Our page

- **Header:** the playing track with Favorite / Saved and a short `"..."` sheet ([playmore](playmore.md)); a tap on
  its cover or title, the grabber, a pull down, or closing Now Playing takes the queue away.
- **Shuffle and Repeat are independent** (`pod_set_shuffle`, `pod_set_repeat`, the same calls stock's handler
  makes). Shuffle reorders the queue in place, so Up Next is always the real order and needs no placeholder. No
  autoplay button (stock has none). `lvk_look` polls mode and flag.
- **Up Next** is the rows after the play position. Favourites have a star ([favset](favset.md)); the text follows
  stock's drawer (`qp_text`).
- **"Queue" line:** remaining count and **Clear**; it sticks under the grabber once Up Next scrolls past, and
  pulling it down dismisses the page.
- A tap plays the row (`start_playqueue`) and stays. A tap must end on the same row or control (`same_hit`).
- **Poll** every `LVK_LOOK_MS`: a moved position, changed block source or replaced queue (`lvk_valid`) reloads.

### Earlier tracks (folder playback)

In folder playback (play type 1; not a podcast episode or audiobook part, which resume at boot as type 1) the block
above the header holds the folder's name (`qp_folder`: the card roots show "SD" / "OTG") and the rows before the
play position, without edit actions. The page opens scrolled past the block; pulling down reveals it, with a snap
back. The Clear slot shows the place, "5 of 17". A reload after an edit or a moved position keeps the scroll place.

### History

Any other local music queue has History in that block instead (`qp_hshow_row`: not streams, podcasts, audiobooks
or server tracks): songs played before, newest next to the header, from the [play log](qhist.md), without the
playing song.

- **Sheet:** the song's rows of [a list](rowmenu.md) (`lvk_sheet`). No Remove. It owns a
  copy of the entry, so a History reload cannot retarget it.
- **Clear** (History's own) empties the log with a 4 s Undo that restores the snapshot plus newer plays in one
  atomic write.
- **Tap** (`qp_hist_play`): a song already queued (path and CUE start) plays there; else its library row is
  inserted as Play Next and played. CUE tracks share a path, so the CUE start picks the row.

### Covers

One cover is decoded per tick, for rows in view only, into an `LVK_TILES` LRU; all freed on close.

- Local rows use the Cover Flow cache file of their own artist and album ([covercache](covercache.md)). A miss asks
  the **cover map** (`cc_cmap_*`), since the cache is keyed by the library's album record and a collab has no file
  under its own artist.
- One query per queue page, on the first miss: getAllAlbum's statement through `toolsQueryDbTable`
  (`QUERY_PINS`), so the Library filter applies and keys match the Albums page. `cc_albums` is not used: it
  replaces the list under Now Playing.
- The map hashes album names (NOCASE as SQLite), drops a hash shared by two keys (placeholder, never a wrong
  cover) and keeps at most `CC_CMAP_MAX`. A failure is not retried.
- A record without tags (folder playback, Browse Files, or a queued folder's tracks) asks the library by path
  (`fo_album_of`), from the loader, never in paint.
- When the cache has no file for the playing local track, the header falls back to stock's parsed `/tmp` cover for
  that path (`lvk_playing_art`), waiting while stock parses.
- Server rows use the source's cover ([subsonic](subsonic.md)), episodes the show's, audiobook parts the book's
  ([audiobooks](audiobooks.md)). The page never starts the cover worker.

### Clear

Clear shows while `qp_can_edit(n)`: Up Next not empty, not a stream or folder playback, `pod_clear_ready()`
(libcstl as pinned, no DLNA service).

- No confirmation: a 4 s Undo toast. Clear and Remove back the rows up under the payload lock (`undo_save`);
  `pod_queue_undo` restores them only if queue, size, first slot, position and revision are unchanged, else
  "Queue changed". A failed backup, or over `SHUFFLE_MAX`, edits without Undo.
- Hidden in folder playback: stock rebuilds a folder queue at its end, so cleared rows would return. Podcasts and
  audiobooks play as class `0xf001` and have it (an episode resumed at boot is a folder queue until replayed).
- Hidden while DLNA runs (`dmr_serverflag`, re-read under the lock): its threads read unlocked, so a freed tail
  record is a use-after-free.
- Clear drops Shuffle's saved order and keeps the flag; Undo restores the permutation too.
- Clear, or removing the last Up Next row, drops the [Next Album](nextalbum.md) source (`na_drop_source`, outside
  the lock). Other edits keep it.
- **Engine** (`pod_clear_upnext`): under the lock, re-read position and size, `cancel_preload`, then pop rows
  after the position. Rows up to it are never moved.
- demo does not import `deque_pop_back`: `cstl_pop_back` resolves it from the `deque_size` GOT slot and refuses
  unless libcstl matches the pins (`check_libcstl` also fails the build).
- No hook on `mclNextSong` / `mclPrevSong`: it would need a recursive lock and stall the UI thread for up to 1.5 s.
  Unlocked stock readers remain the gap ([shuffle](shuffle.md#locking)).

## Up Next: Play Next / Play After

`int upnext_add(rows, after)` copies `rows` (a deque of `stSongInfo`) into the playing queue; callers are the row
menu ([rowmenu](rowmenu.md)), album sheets ([pins](pins.md)) and [Next Album](nextalbum.md). UI thread only.
Stock plays in order in every mode, so no `mclNextSong` hook is needed.

- **Play Next** inserts after the playing song (later calls go in front; one call keeps its order); **Play After**
  appends. `REC_CLASS` is copied from the playing row.
- `pod_queue_insert` pushes and rotates rows under the lock and grows Shuffle's order; every failure changes
  nothing.
- **Gapless:** inserting next to an open preload cancels it, so that one join has a gap
  ([shuffle](shuffle.md)).
- **Nothing playing:** the rows become the queue (`UPNEXT_STARTED`), keeping Shuffle and Repeat.
- `upnext_refusal()` answers what the playback state alone decides; the Folders page hides the actions on it
  ([folders](folders.md)).
- With Memory Playback or Car Mode on, the result is [persisted](queue-restore.md).

Check the returned status, not the queue. `rowmenu_upnext_toast` owns the texts:

| Status | Meaning | Toast |
|---|---|---|
| `UPNEXT_ADDED` | inserted | "Playing Next" / "Added to Queue" |
| `UPNEXT_STARTED` | the rows are the queue | none |
| `UPNEXT_EMPTY` | no rows | none |
| `UPNEXT_STREAM` | stream or Radio playing | "Not available while streaming" |
| `UPNEXT_FOLDER` | folder playback | "Not available for folder playback" |
| `UPNEXT_PODCAST` | a podcast episode among the rows | "Not available for podcasts" |
| `UPNEXT_MISSING` | a row has no file | "File not found" / "Storage unavailable" |
| `UPNEXT_FULL` | over 65536 songs | "Queue is full" |
| `UPNEXT_MEMORY` | no memory for Shuffle's order | "Not enough memory" |
| `UPNEXT_DLNA` | DLNA renderer running | "Not available while DLNA is on" |

### Edit engine: move / remove

- `pod_queue_move` and `pod_queue_remove` touch Up Next only, re-read queue, size and position under the lock, and
  change nothing on refusal (`POD_EDIT_*`). Rows move by swaps without allocation; Remove rotates the row to the
  end and pops it, never erasing in place.
- A move rotates Shuffle's saved order with the rows, so Shuffle off drops the manual order (by design).
- `cancel_preload` runs when the next row changes.

### Row edit (drag handle, swipe, long-press sheet)

- On editable rows (`qp_can_edit`): hold the handle (`HANDLE_MS`) to drag and reorder, with auto-scroll; a fast
  flick on the handle scrolls instead. Swipe left removes (with Undo), swipe right is Play Next.
- Long press: Go to Album, Go to Artist, Add to Playlist, Favorite | Play Next, Play After | Remove from Queue. A
  server's song leads to the server's pages, playlists and star; spoken audio and streams have the last three only. A
  DLNA refusal toasts.
- **Row identity:** drag, swipe and sheet remember the row's `REC_PATH` pointer and the play position
  (`lvk_held`), so a stale gesture never edits another track.

## Limits

- Earlier tracks have no edit actions; History rows have only the sheet.
- History holds local songs only; a song played from it moves to the front once it has played 3 s.
- A huge folder makes a very tall list (untested beyond 3,000 rows).

Stock pins: `SONGS_PINS` and `SHUFFLE_PINS` in `tools/pod.py`.
