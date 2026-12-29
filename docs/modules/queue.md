# The Queue page

**Sources:** `patch/lvqueue.c`, `patch/lvgl/lvque.c`, `patch/queuepage.c`, `patch/queueshare.h`,
`patch/upnext.c`, `patch/qsave.c`, the queue edits in `patch/shuffle.c`, `patch/rowmenu.c`,
`QP_*` in `patch/offsets.inc`.

Over LVGL Now Playing, the Queue is a full-screen LVGL layer (`patch/lvqueue.c` stock controller +
`patch/lvgl/lvque.c` view, [lvgl](lvgl-player.md#queue)), sharing queue, history, cover and edit
helpers in `patch/queuepage.c` (`patch/queueshare.h`). It shows the playing track (tap cover/title to
close; Star and `"..."` buttons on the right), Shuffle (with Up Next fade-in) and Repeat buttons,
baseline-aligned remaining count beside Queue, and Up Next in real queue order, with Clear (with
Undo), 80 ms drag-to-reorder handles, swipe-left Remove (with Undo toast), swipe-right Play Next, and
a long-press sheet on both Up Next and History rows (Play Next, Play After, Favorite, Add to
Playlist, Go to Album, Go to Artist, plus Remove on Up Next; History Clear with Undo). From Control Center, `lvplay_open_queue()` opens the LVGL Queue layer and
falls back to stock's `dialog/playqueue_dialog` drawer if LVGL Now Playing is unavailable.

## What the stock app does

- Stock's queue button on `playing_page` opens `dialog/playqueue_dialog`, a 240 px drawer: a
  play-mode header, the rows, a bottom button. A row tap calls `start_playqueue(index)` (offline, a
  stream row shows the stock no-network dialog). `playerjumpinfo_page` is not reached from the queue
  button.
- The queue is the deque `PLAY_QUEUE` plus the play position `mclGetPlayPos`; every stock reader
  pairs them.
- Stock cannot remove a track, clear the queue or reorder it. Delete song in the More sheet deletes
  the file. Stock has no `deque_pop_back` import.
- Stock's mode word is 0 List play, 1 Repeat one, 3 Repeat all. Shuffle is our own flag
  ([shuffle](shuffle.md)), not stock's mode 2.

`lvk_open` refuses (leaving stock's drawer on fallback) when the queue is empty or nothing is
playing; stock `playing_page` handles stream play types (2, 3, `0xf0`, `0xf1`) directly.

## Our page

A full-screen LVGL layer (`lyq_show`, `lyq_draw`) sliding over Now Playing under a top grabber pill
(`Q_GRAB_H`). Pulling down on the grabber, header or pills dismisses the layer (`ON_PULL` ->
`lyq_close`); the playing cover morphs back into Now Playing (`morph_active`).

- **Up Next** is the tracks after the play position (`lvk.base = lvk.row + 1`) in queue order, which
  is the real play order. A favourite's row has a grey star after its title (`fs_has_rec`), also on
  the earlier tracks of folder playback ([favset](favset.md)). The playing track is only in the
  header. Row text follows the stock drawer (`qp_text`: CUE track or no title = file name). Empty:
  "No upcoming songs".
- **Decision: no Shuffle placeholder.** Turning Shuffle on shuffles the queue in place
  ([shuffle](shuffle.md)), so Up Next never lies. The page reads the queue again at once (`lvk_act`
  `LYQ_SHUFFLE` -> `lvk_read(0)`) or at its next poll (`lvk_look`).
- **Buttons are independent, as on Apple.** Shuffle toggles the flag (`pod_set_shuffle`). Repeat
  cycles off, all, one (`qp_next_repeat` -> `pod_set_repeat`), whatever the flag is. Over
  `SHUFFLE_MAX` songs or with no memory, Shuffle stays off and the stock message box says why. On is
  a light pill (`#C8C8C8` dark / `#1C1C1E` light) with a contrasting glyph, off is a translucent
  pill (`put_pill`, [accent](accent.md)). Repeat one shows `sg_repeat1` / `sg_repeat1_on`. Neutral
  greys, no accent; no autoplay or infinity button (stock has none).
- **Sync with Now Playing.** Now Playing's button reads the shown mode (`sh_display_mode`: Repeat
  one when stock's mode is 1, else 2 while the flag is on, so it shows Shuffle also with Repeat all;
  its cycle Shuffle -> Repeat all turns the flag off). `lvk_look` polls stock's mode and the flag: a
  flag change reloads the rows from the top (`lvk_read(0)`), a repeat change updates only the pills
  (`lvk_marks`). Our setters repeat stock's click handler calls (`mclSetPlayMode`,
  `write_int_config`, `notifyPlayMode`, `dmrSendPlayMode`) and LVGL Now Playing polls mode live.
- **Tap a row** (`LYQ_ROW` -> `lvk_play`): `start_playqueue(lvk_at(a))`, sets `FORCE_REFRESH`, then
  reloads (`lvk_read(0)`) and stays. A drag, the header and the air play nothing. Earlier rows play
  the same way with their own queue index (`a < 0`).
- **Refresh poll** (`lvk_work`, `LVK_LOOK_MS` 500 ms): a moved play position or changed block source
  reloads (`lvk_read(1)`), a mode change updates pills (`lvk_marks`), and a replaced queue reloads
  (`lvk_valid`, checked via `grid_list_same` on pointer, size and first record).
- **Header:** the track at the play position (`lvk_header_art`, `put_header`), over Now Playing's
  ambient backdrop (`amb_draw`). Its cover, title and artist stand in the rows' columns, the cover a
  row's size (`LYQ_COVER` = `LIST_ART`); the morph takes them from and to Now Playing's places.
- **Sticky "Queue" line** (`head_stuck`, `put_head`): once Up Next scrolls past it, the line (count,
  Clear or the place in the folder) stays under the grabber and the rows are clipped below it. Clear
  works there and a tap elsewhere on it does nothing. Pulling the line down, stuck or still on its way
  up (`on_queue_line`), dismisses the page; with the block in view it scrolls the list.
- **Server, podcast and audiobook tracks** are never looked up as albums (`lvk_picture`). Subsonic
  rows (`qp_srv` -> `sba_rec_track`) show the source's cover (`sba_rec_cover`, see
  [subsonic](subsonic.md)), podcast episodes (`pc_is_path`) the show folder's picture (`qp_ep_url`
  -> `pc_show_cover`, ranked as the Shows page ranks them), audiobook parts (`bk_is_path`) their
  book's cover (`qp_book_url` -> `bk_art_cover`, the one the Audiobooks page shows: the book's
  `cover.*` / `folder.*`, else its art cache file; see [audiobooks](audiobooks.md)). Each is cached
  in `qp_art_t` (`pshow`, `pbook`) while the page is open, and the header uses the same. All get the
  placeholder (`lvk_placeholder`) when there is none; the page never starts the cover worker, so a
  book whose art file is not made yet shows the placeholder. `qp_stream` identifies stock's stream
  classes (2, 3, `0xf0`, `0xf1`).

### Earlier tracks (folder playback)

`qp_fold_row` (stored in `lvk.fold`) is true while `mclGetPlayType() == 1` and the playing track is
not a podcast episode or an audiobook part (`pc_is_path`, `bk_is_path`: one resumed at boot plays as
type 1 and keeps the page as it is). Every other play type is the page above, unchanged, except that
a local music queue can have History in the same block (next section).

- **Block.** Above the header (`que.h = block_h()`): the sticky folder heading (`Q_HIST_H`,
  `put_chrome`), then the queue rows before the play position, index 0 to position - 1, in queue
  order, in the Up Next row style without drag handles or long-press edit. Height is 0 when the
  first track plays.
- **Opens scrolled past it.** `lyq_show` opens at scroll offset `que.h` so the header sits at the
  top; pulling down reveals the block, with magnetic snap-back (`que.snap`, `SNAP_W`) near the
  boundary. A reload after a track tap or Shuffle toggle re-anchors at the header (`lvk_read(0)`); a
  reload that keeps the place (`lvk_read(1)`: replaced queue, edit action, play position moving)
  preserves the distance from the header (`lyq_changed(1)`). `total()` ensures at least a screen of
  content below `que.h` so the offset is always reachable.
- **Rows.** Row `a`: `0..m->n - 1` Up Next, `-m->hist..-1` earlier tracks (`lvk_at(a)` gives the
  queue index). They share the tile cache (`lvk.tile`, `LVK_TILES` 16) and viewport loader
  (`lvk_load`, `lyq_window`) with Up Next, so covers decode only once in view.
- **Tap.** `lvk_play(a)` calls `start_playqueue(lvk_at(a))` and reloads at the header.
- **Folder name.** The last part of the playing track's directory (`qp_folder` in `lvk_block`);
  `/mnt/mmc` and `/mnt/usb` show "SD" and "OTG", as the Folders page lists them. A queue from a
  playlist file shows the playing track's directory.
- **Position.** "5 of 17" (`TR("%d of %d")`: play position + 1 of the queue size) formatted into
  `lvk.place` by `lvk_block` and drawn in Clear's slot by `lyq_draw` (Clear is hidden in folder
  playback). It shows even when the first track plays and there is no block.
- **Shuffle** needs no case: turning it on keeps the slots before the playing song, turning it off
  restores them ([shuffle](shuffle.md)), and either reloads the page at the header.

### History (the block's other source)

A local music queue (album, playlist, Songs, Daily Mix, ...) has History in the block above the
header: the songs played before, from the play log ([qhist](qhist.md)). It is one block with two
sources: `lvk.fold` (the queue's own earlier tracks, folder name, position) or `lvk.he` (History).
The geometry, opening at the header, row numbering (`a < 0`), tile cache and loader are identical.

- **When.** `qp_hshow_row`: not folder playback, not a stream (`qp_stream`), the playing record not
  a podcast episode, an audiobook part or a server track (`pc_is_path`, `bk_is_path`, `qp_srv`:
  History holds local songs only). `lvk.hok` caches the answer; `lvk_look` reloads when it changes.
- **Entries.** `qp_hread` (called from `lvk_block` on every `lvk_read`) takes `qhist_load`'s
  entries, newest first, and drops the one whose path and CUE start match the playing record (it is
  written at 3 s into the play, not History while playing). They stay in `lvk.he`, freed by
  `lvk_hfree` on reload and in `lvk_drop`. None left: no block (`que.h == 0`).
- **Rows.** Row `-1` (next to the header) is entry 0, the newest; the oldest is at the top. Cover,
  title (`qp_htext`, else file name) and artist as an Up Next row, with no drag handle or swipe;
  long-pressing opens the History sheet (`lvk_menu`: **Play Next**, **Play After**, **Favorite** /
  **Undo Favorite**, **Add to Playlist**, **Go to Album**, **Go to Artist**). The sheet owns a copy
  of the entry and path across History reloads. Track actions resolve the path and CUE start in
  the queue or library even if the song has become the playing track. The cover key is the
  entry's `ckey`; when its cache file is missing, `qp_hkey` checks the album name in the cover map
  (see "Covers"), so there is no query per row; no match is the placeholder.
- **Heading.** "History" (`TR`, 20 px) in the sticky title bar (`put_chrome`), with **Clear**
  right-aligned on the same line (`H_HCLEAR`, `QP_CLEAR_X`). Tapping Clear snapshots the raw log
  (`qhist_raw`), empties it (`qhist_clear`), reloads (`lvk_read(1)`), and offers a 4 s Undo toast
  (`lvk_hundo_run` -> `qhist_restore`, writing the snapshot plus any newly appended plays back in
  one atomic write). The Queue line's Clear is separate and clears Up Next.
- **Tap.** `qp_hist_play` (`patch/queuepage.c`). A song already in the queue (path and
  `REC_CUE_START` both match) plays with `start_playqueue(index)`. Otherwise the library's row is
  queried by path (`select * from songtable where fileurl='<path>'`, quotes doubled by `so_quoted`,
  no `limit 1`: CUE tracks share a path, so the row with matching `REC_CUE_START` is taken), copied
  into a one-row deque (`so_row_deque`) and inserted after the playing song with `upnext_add(one, 0)`
  (Play Next: Up Next continues after it, Shuffle's order is kept in step); the answer is cleared
  (`deque_clear`) and the copy destroyed. That slot, `play position + 1`, then plays
  (`start_playqueue`), and the page reloads at the header. A missing file toasts "Not found"; an
  `upnext_add` refusal uses `rowmenu_upnext_toast`.

### Covers

A row shows the Cover Flow cache file of its own artist and album (`cc_album_key`; see
[covercache](covercache.md)), decoded one per tick (`lvk_load`) into the `LVK_TILES` LRU cache. A
miss with an album tag asks the **cover map** (`cc_cmap_*` in `patch/covercache.c`, via `qp_key` /
`qp_key_of`), because the cache is keyed by the library's album record, so a collab ("A; B") or a
feature has no file under its own artist.

- One query per page, on its first miss: getAllAlbum's own statement through `toolsQueryDbTable`
  (pinned in `QUERY_PINS`), so the Library filter applies and the keys are the ones the Albums page
  and Cover Flow use. `cc_albums` is not used: it replaces the list under Now Playing. A queue with
  a file for every track runs no query.
- The map is an array of `{hash, key}` sorted by hash (FNV-1a of the album name, ASCII case folded
  as SQLite NOCASE does). A hash shared by two keys is dropped (placeholder, never the wrong cover).
  At most `CC_CMAP_MAX` 4096 albums are kept (the first by name); rows past the cap are still
  checked for a shared hash, so an album beyond the cap never gets a kept album's cover.
- Whether an entry's cache file holds a picture is checked lazily, once per album shown.
- The map is freed in `lvk_drop` (`cc_cmap_free`). An empty library, a failed query or no memory is
  not retried. The query's records (about 300 bytes an album) are freed as soon as the map is built.
- With the opt-in log (`m1plus-log` on the card), `qp_log` writes
  `queue: cover map <ms> ms, <rows> albums, <kept> kept, <ambiguous> ambiguous, <n> queued`.

In folder playback (`lvk.fold`) a record with no album tag (a folder queue's records carry a path
and a file name until they play) asks the library for the track at its path (`fo_album_of`, one
targeted query from the loader, never in paint), and the album it finds goes through the map; no
track in the library is the placeholder.

Get Info does not use the map ([songinfo](songinfo.md)).

### Clear

**Clear** (`H_CLEAR`, `QP_CLEAR_X`, right-aligned on the "Queue" line) is shown only while
`qp_can_edit(n)` holds (Up Next is not empty, the play type is neither a stream nor folder playback,
and `pod_clear_ready()` holds: libcstl as pinned, no DLNA service running). `lvk_marks` re-reads
this on every poll.

- **Decision: no confirmation, with Undo toast.** A tap (`LYQ_CLEAR`) calls `qp_do_clear` ->
  `pod_clear_upnext`, reloads (`lvk_read(0)`), and offers Undo for 4 s when the backup succeeded.
  Clear and Remove copy the rows they are about to delete under the payload lock (`undo_save`).
  `lvk_undo_run` calls `pod_queue_undo` to restore the records at their original slots under that
  lock. A different queue, size, first slot, play position or revision cancels Undo. Loads, edits
  and shuffle changes advance the revision even when stock reuses the same deque.
  An invalidated restore shows **Queue changed**. History and playlist write failures show **Undo failed**.
  The host releases each unused backup when the banner expires, is replaced, cannot appear or loses
  its window. The button carries the banner generation so a queued tap cannot undo a later edit.
- **Hidden in folder playback** (play type 1; its slot shows the position): stock rebuilds a folder
  queue at its end, so a cleared Up Next would come back on the next Next. Podcasts and Audiobooks
  play as class `0xf001` ([podcasts](podcasts.md) "Playback, resume and speed"), so Clear shows for
  them; an episode resumed at boot is a folder queue again until it is played from its page.
- **Decision: hidden while DLNA runs.** The UPnP threads read the queue without a lock, so a freed
  tail record would be a use-after-free. The gate is stock's `dmr_serverflag` (1 while the service
  runs), read again under the lock. Clear shows with the DLNA switch off or Wi-Fi off.
- **Clear drops Shuffle's active order** and keeps the flag. Undo also restores the saved
  permutation from before Clear or Remove, so Shuffle off can recover the original order even
  with duplicate tracks. A missing or stale permutation leaves no order to restore.
- **Clear drops the Next Album source** ([nextalbum](nextalbum.md)): `qp_do_clear` calls
  `na_drop_source` after `pod_clear_upnext` returns 1, outside the payload lock. Removing the last
  Up Next row (`qp_row_act`) does the same. A refused or empty Clear, a Remove that leaves rows, a
  move, Play Next and Play After keep it.
- **Engine** (`pod_clear_upnext`): under the payload lock it re-reads position and size, closes an
  open gapless preload (`cancel_preload`), then calls libcstl's `deque_pop_back` until the size is
  `pos + 1`. Records `0..pos` are never moved or copied. If the backup fails or the queue exceeds
  `SHUFFLE_MAX`, the edit proceeds without Undo. Answers 1 cleared, 0 nothing after the position,
  -1 refused.
- **libcstl as pinned:** demo does not import `deque_pop_back`, so `cstl_pop_back` resolves it from
  demo's `deque_size` GOT slot and refuses unless the library's words match the pins (`LIBCSTL*` /
  `CSTL_*` in `tools/pod.py`; `check_libcstl` fails the build otherwise).
- **No hook on `mclNextSong` / `mclPrevSong`:** holding the lock there would need a recursive lock
  (`mclNextSong` can reach our `sh_load_playlist`) and would stall the UI thread across
  `mclStartPlayer`'s sleeps and `mclStop`'s wait (up to 1.5 s).
- **Locking:** the lock excludes our other writers ([shuffle](shuffle.md) "Locking"). Stock's
  unlocked readers are the remaining gap, see [shuffle](shuffle.md) "Remaining gap". Transitions run
  on the UI thread, which is also the thread of the tap.

## Up Next: Play Next / Play After

`upnext_add` (called by the row menu, [rowmenu](rowmenu.md)) inserts rows into the playing queue.
Stock plays the queue in order in every mode, so an inserted row plays when its turn comes, with no
pool or `mclNextSong` hook.

- **Play Next** inserts at pos+1; several stack newest first, the rows of one call keep their order.
  **Play After** appends. Same in List play, Repeat all, Repeat one and Shuffle. The class
  (`REC_CLASS`) is stamped from the playing row. Stock readers read the queue live, so the Queue
  page, lock screen, counts and Previous follow without a hook.
- **The insert** (`pod_queue_insert(rows, after)`): under the payload lock it `_deque_push_back`-copies
  each row, rotates the new rows into place with row swaps (no whole-deque rebuild, so no O(queue)
  allocation) and grows Shuffle's saved order ([shuffle](shuffle.md) "Rows inserted into the
  queue"). Answers `POD_INSERT_OK`, `_IDLE`, `_FULL` (over `SHUFFLE_MAX` 65536), `_MEMORY`; every
  non-OK answer changes nothing.
- **Gapless:** an insert at pos+1 with an open preload calls `cancel_preload`. The cancel leaves no
  preload in that song, so the join into the inserted song has a gap (accepted). An add more than
  about 6 s before the end is gapless. A Play After in the middle leaves the open preload alone. Why
  `mclSetGaplessMode(0)` and not a `mclSetPlayMode` pair: [shuffle](shuffle.md) "Gapless".
- **Refusals** (checked before anything is touched): no rows; Radio running (`rd_running`); a
  podcast episode; a row with no file; a stream play type (2, 3, `0xf0`, `0xf1`); folder playback
  (play type 1: stock rebuilds a folder queue at its end, which drops inserted rows); over 65536
  songs; no memory for the order; the DLNA renderer service running (checked under the lock).
- **State-only refusal**: `upnext_refusal()` answers what the playback state alone decides, with no
  rows: Radio running or a stream play type is `UPNEXT_STREAM`, folder playback `UPNEXT_FOLDER`,
  otherwise 0. The play type counts only while a queue plays (as `upnext_add` asks); with nothing
  playing the rows start a queue and it answers 0. `upnext_add` uses the same two helpers. The
  Folders page hides Play Next / Play After on it ([folders](folders.md) "Long press").
- **Nothing playing:** the rows become the queue as other play paths start one (class of the first
  row or `0xf001`, `start_player`), answer `UPNEXT_STARTED`. The Shuffle flag and repeat mode are
  kept (with Shuffle on, `sh_load_playlist` shuffles the rows with the first row first). The caller
  may open Now Playing.
- **Persisted:** saved on the card while Memory Playback or Car Mode is on (see "Persisted queue"
  below).

```c
int upnext_add(void *rows, int after);   /* rows: a deque_t of stSongInfo, copied; 0 = Play Next */
```

| Status | Value | Meaning | Toast |
|---|---|---|---|
| `UPNEXT_ADDED` | 1 | rows are in the queue | "Playing Next" / "Added to Queue" |
| `UPNEXT_STARTED` | 2 | nothing was playing: the rows are the queue | none |
| `UPNEXT_EMPTY` | -1 | no rows | none |
| `UPNEXT_STREAM` | -2 | stream playing, or Radio running | "Not available while streaming" |
| `UPNEXT_FOLDER` | -3 | folder playback (play type 1) | "Not available for folder playback" |
| `UPNEXT_PODCAST` | -4 | a podcast episode among the rows | "Not available for podcasts" |
| `UPNEXT_MISSING` | -5 | a row has no file | "File not found" / "Storage unavailable" (`so_missing`) |
| `UPNEXT_FULL` | -6 | queue would pass 65536 songs | "Queue is full" |
| `UPNEXT_MEMORY` | -7 | no memory for Shuffle's order | "Not enough memory" |
| `UPNEXT_DLNA` | -8 | DLNA renderer service runs | "Not available while DLNA is on" |

Refusals change nothing; check the answer, not the queue. Rows are any `stSongInfo` the library
lists; an album or artist is a deque of its tracks. Call from the UI thread. The album long-press
sheet (Albums, Home pins, Recently Played; [pins](pins.md)) passes every track
of the album in order to `upnext_add`. Continue with Next Album also uses `upnext_add(rows, 1)`
([nextalbum](nextalbum.md)); only `UPNEXT_ADDED` counts.

### Edit engine: move / remove

- `pod_queue_move(from, to)`: the row at absolute index `from` goes to `to`, the rows between shift
  by one. `pod_queue_remove(i)`: the row is rotated to the last slot and libcstl's `deque_pop_back`
  destroys it (never erasing in place). Rotation is the insert's `row_swap`: no allocation, every
  string stays owned by one slot.
- Up Next only: every index must be above the play position and below the size; rows `0..pos` and
  the position are never touched. `from == to` is OK and changes nothing. Codes: `POD_EDIT_OK` (1),
  `POD_EDIT_RANGE` (-1), `POD_EDIT_DLNA` (-2), `POD_EDIT_LIBCSTL` (-3, remove only). Refusals change
  nothing. The queue, size and position are re-read under the lock.
- Shuffle's saved order: a move rotates `orig` with the rows, so Shuffle off restores the original
  order (the manual order is dropped by Shuffle off, by design). A remove deletes the entry and
  lowers the positions above it, in place.
- Gapless: `cancel_preload` runs when the row at pos+1 changes; a remove also resets a remembered
  preload target at or past the new end.
- `pod_clear_ready()` is the readiness test for both Clear and the edit actions.

### Row edit (drag handle, swipe and long-press sheet)

- **When enabled (`lvk.m.edit`):** `qp_can_edit(n)` (Up Next non-empty, not stream or folder
  playback, `pod_clear_ready()`). Editable Up Next rows show a right-side drag handle (`sg_handle`,
  `SG_HANDLE_X`).
- **Drag to reorder** (`H_HANDLE`, `ON_SORT`, `LYQ_GRAB` -> `lvk_grab`, `LYQ_MOVE` -> `lvk_move`):
  holding a handle 80 ms (`HANDLE_MS`, or dragging downward on a handle when already at the top of
  the list, `que.s.off <= 0`) lifts the row and shifts neighbours aside (`shift_step`),
  auto-scrolling near `EDGE_UP` / `EDGE_DOWN`; fast vertical flicks starting on a handle scroll the
  list instead (including pulling down into History when `que.s.off == que.h > 0`). On drop,
  `lvk_move` verifies identity (`lvk_held`), runs `pod_queue_move`, and settles the row
  (`lyq_dropped`).
- **Swipe left to remove / swipe right to Play Next** (`ON_SWIPE`, `SWIPE_PX` 96, `LYQ_REMOVE` ->
  `lvk_remove`, `LYQ_NEXT` -> `lvk_next`): swiping left reveals a red remove strip (`put_swiped`);
  releasing past `SWIPE_PX` calls `qp_row_act(..., RMQ_REMOVE)` to back up and remove the row,
  closes the gap (`lyq_removed`), and offers a 4 s Undo toast (`lvk_undo_run`). Swiping row > 0
  right past `SWIPE_PX` moves it to Play Next (`RMQ_NEXT`, toast "Playing Next").
- **Long-press sheet** (`LYQ_MENU` -> `lvk_menu` -> `lvm_sheet`, `LYQ_PICK` -> `lvk_pick`): **Play
  Next** (`RMQ_NEXT`), **Play After** (`RMQ_AFTER`), then for local music rows **Favorite** /
  **Undo Favorite** (`LVK_FAV`), **Add to Playlist** (`LVK_ADD`), **Go to Album** (`LVK_ALBUM`),
  **Go to Artist** (`LVK_ARTIST`), and for Up Next rows **Remove from Queue** (`RMQ_REMOVE`, red).
  `lvk_pick` runs `qp_row_act` / `lvk_fav_toggle` / `picker_open_rec` / `pm_goto_names` and reloads
  (`lvk_read(1)`). `qp_edit_toast` shows "Not available while DLNA is on" on `POD_EDIT_DLNA`.
- **Row identity:** both the sheet (`lvk.mid`, `lvk.menu_base`) and drag/swipe (`lvk.grab_mid`,
  `lvk.grab_base`, checked by `lvk_held`) remember the row's `REC_PATH` pointer and play position so
  a stale gesture never edits a different track.

## A missing file while playing (`patch/songops.c`, hooks 36 and 37)

A queue song whose file is gone (moved, renamed or deleted, the playlist or Favorites row keeping
the old path) does not stop the queue.

- **Stock.** hciplayer cannot open the file: it touches `/tmp/notfile` and ends (the running byte
  `HCI_RUNNING` 0). Home's timer (`on_wm_timer_dialogresponse`, `0x4cf8b8`) then opens the modal
  `msg_notfile` ("File Not Found") and calls `mclOrderStop`, whatever the dialog returns: the queue
  stops there.
- **Ours.** The marker is taken (removed, `so_missing` "File not found" toasted, counted) by
  whichever sees it first: `so_auto_hold` from `rd_auto_change` (hook 36, the idle pass, before
  stock's `mclAutoChange`, only with the running byte 0 and the player not stopped) or `so_notfile`
  from `rd_notice` (hook 37, the 500 ms home timer, which then reports it absent: no dialog, no
  stop). The idle pass then reads the running byte 0 as the song's end and calls `mclNextSong(1)`,
  as at any song's end: the queue's end, Repeat, Shuffle, Continue with Next Album and Crossfade
  behave as there. No stock call is added.
- **Why both.** The idle pass starts the next song itself and can run many times between two timer
  ticks, so several failures can come and go while the timer sees one marker. The idle pass runs
  between any two failures, so taking the marker there counts each one.
- **Only when** the play type is 0 (list) or 1 (folder; the stream types are not advanced by
  `mclAutoChange` that way), the card is in (`/tmp/mmc_add`), the player is not stopped
  (`mclGetPlayStatus` 1) and the play position is inside the queue.
- **Bounded run** (`so_skip` in `.scratch`): the same position failing again with nothing played
  between (Repeat one, a one-song queue), or `SO_SKIP_MAX` (20) failures, never more than the
  queue's size, ends the run: the marker is left, the timer's access finds it (stock's dialog and
  stop), and `so_auto_hold` keeps the idle pass from starting a song (also while the dialog is up)
  until the player stops (`mclGetPlayStatus` 1) or a song starts (`so_started` from
  `rd_start_player`, hook 16). The running byte cannot release it: the timer can end the run before
  the failing player's exit clears it. `mclGetHciplayerStatus` reporting playing on a timer pass
  without a marker starts a new run.
- `/tmp/notsupport` (an unsupported file) and the kill switch stay stock's.
- **Starting a play over stale rows** (`so_play_with`, `shuffle_play`, `ip_play`;
  `so_next_present`): when the song a start would open is gone and the card is in, a random pick
  (Shuffle buttons, Shuffle Songs, Albums, Folders, the Pod's shuffle) tries the other rows from a
  random place on, and a Play (`SO_IN_ORDER`, and the Shuffle Albums / Folders queues) the rows
  after it, at most `SO_SKIP_MAX` tries in all and no more than the queue has rows. A row tap
  (`SO_KEEP`, `SO_ROW_ORDER`: the song asked for) and a card that is out are refused at once, as
  when every try fails ("File not found" / "Storage unavailable", nothing starts, no mode change);
  the mode setters run only after a start is certain.

## Persisted queue (`patch/qsave.c`, hooks 51 - 53)

While Memory Playback (`memory_play` 1 or 2) or Car Mode (`car_mode`) is on, the active local play
queue (play type `1` or `0xf000..0xffff`, up to `QSAVE_MAX` 4096 songs) is persisted on the SD card
so custom queues (Play Next / Play After, Queue move / remove / Clear, Shuffle order, Shuffle
Albums / Folders, Daily Mix, Split Artist / Genre, Continue Playing, Podcasts and Audiobooks)
survive restarts, Auto-Shutdown, Standby power loss and reboots.

- **Files:** `/mnt/mmc/.m1plus/queue` (`M1Q1` header, FNV-1a checksum, optional `sh.orig`
  permutation, and `(path, cue_start, cue_end)` per track; written atomically via `m1_card_write`)
  and `/mnt/mmc/.m1plus/queue-pos` (16-byte `{checksum, snapshot, pos, elapsed}` checkpoint).
- **When saved:** queue mutators (`sh_load_playlist`, `pod_queue_insert`, `pod_queue_move`,
  `pod_queue_remove`, `pod_clear_upnext`, `sh_clear_queue`, `flag_set`) mark the queue dirty
  (written after `QSAVE_DIRTY_MS` 3 s on the status-bar tick `bp_capacity`, which runs on the UI
  thread: the writes are synchronous); a track change updates only the 16-byte checkpoint, once the
  position has been unchanged for `QSAVE_POS_MS` (3 s, seen on the 5 s poll), so holding Next does
  not write; so does 30 s of steady playback; a 5 s hash check catches unhooked stock edits (More
  sheet Delete song). A write is skipped while the card is not mounted (USB mode) and retried every
  `QSAVE_RETRY_MS`; a failed snapshot write keeps the queue marked dirty. Standby (`rd_save_stop`,
  before `umount /mnt/mmc`), Power Off (`qsave_poweroff`, hook 52 on `save_memoryplay_info`, which
  still writes stock's `/mnt/data/memoryfile`) and Restart (`qsave_reboot`, hook 53 on
  `device_reboot`) flush at once. Radio leaves the dormant local snapshot untouched. An emptied
  queue (a DLNA push clears it), a non-local play type and a queue over `QSAVE_MAX` delete both
  files, so boot falls back to stock resume; a mixed queue (local and Subsonic rows) keeps only its
  local rows. The kill switch leaves the snapshot and checkpoint untouched. It gates the tick in
  `bp_capacity`, immediate flushes, the extra save before Restart and the boot restore.
- **Boot restore (`qsave_restore`, hook 51 on `memeory_startplayer` `0x4e390c`):** validates both
  files, queries `songtable` in batches of `QSAVE_BATCH` (160) paths, groups unresolved files
  (Podcasts, Audiobooks, unscanned folders) by parent folder for at most `QSAVE_DIR_MAX` (32)
  `toolsLoadDirectory` scans and falls back to synthetic records beyond that, skips missing files
  and Audiobooks files the [MP4 guard](audiobooks.md#the-mp4-memory-guard) refuses (`qs_playable`;
  a skipped playing track advances to the next survivor at 0 s), loads stock's memoryfile record
  into `g_memory_info` the way stock does (`read_memory_from_file` `0x4e36b0`, 0xd94 bytes, kept
  only when stock's two name checks pass) so stock's own later save still writes its browse record,
  then sets `g_memory_info[0]` and `mclSetStartSeekTime` (for Location / Car Mode), and arms
  `sh_load_playlist` so the restored queue keeps its exact order (and `sh.orig` when all tracks
  survived and Shuffle is on). Any error, empty survivor set, Memory Playback Off or kill switch
  falls back to stock `memeory_startplayer`, except that after a refused file nothing resumes:
  stock could load the same file.

## Limits

- Earlier tracks (folder playback) have no drag handles, swipe or long-press menu; History rows have
  no drag handles, swipe or per-row Remove (they open the long-press action sheet, and Clear
  empties History with Undo).
- A song played from History moves to the front of the log once it has played 3 s; History holds
  local songs only, so a server queue shows none.
- The block is arithmetic like the rows, so its size is bounded by the queue, not by memory; a
  folder of tens of thousands of files makes a list tens of thousands of rows high (untested beyond
  3,000 rows).
- The playing track's `/tmp` cover is not used when the cache has no file.
- Stock's unlocked readers on other threads can see a row mid-swap ([shuffle](shuffle.md)).

Pinned stock: `tools/pod.py` `SONGS_PINS` (the queue button's handler, the drawer's row handler,
prologues of `start_playqueue`, `mclGetPlayType`, `mclGetPlayPos`), `SHUFFLE_PINS`
(`mclSetGaplessMode` words, `dmr_serverflag` reader and setter) and `QSAVE_PINS`
(`memeory_startplayer`, `save_memoryplay_info`, `device_reboot`, `home_page_init`, `into_poweroff`,
`mclSetStartSeekTime`).
