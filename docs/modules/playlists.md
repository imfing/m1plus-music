# Playlists

**Sources:** `patch/playlists.c` (data and actions), `patch/lvplaylists.c` (the page), `patch/lvpick.c` (the picker),
`patch/plmeta.c` (times), `patch/songs.c` and `patch/songops.c` (a playlist's edits), `patch/grid.c`, `PLAYLIST_PINS`
and `PLID_PINS` in `tools/pod_pins.py`, `tools/plorder.py` (song order), `tools/plrows.py` (which rows are playlists).

The menu row calls `playlists_open` (no hook), which opens our LVGL page. When it cannot, local playlists open on stock
`playlist_page`; a source's (Navidrome) open nothing. Add to Playlist is the [picker](picker.md).

## What the user sees

- "Playlists" as a grid of 2 or a list, each with name and track count. A tap opens the playlist ([songs](songs.md)); a
  hold on a local one opens Play, Shuffle | Pin / Unpin Playlist, Add to Playlist | Play Next, Play After
  ([pins](pins.md)). Sheet Play and Shuffle open Now Playing from nowhere.
- Navbar: Back, list-plus (New Playlist, Import, Export, Delete Playlists), "..." (Grid, List, and the order) and Now
  Playing. A source's page has no list-plus, sheet or Delete.
- **The picture** is the chosen cover ([plcover](plcover.md)), else a mosaic of the first four distinct albums with a
  cover file among the first `PL_SCAN` songs.
- The view is saved in `/mnt/data/m1plus/playlists-view` (`1` grid, `0` list, else grid).
- New, Import and Export run over the page with the keyboard and stock dialogs. A dialog is no main window, so the page
  still ticks under it and takes no touch then (`lvh_page.menu`).

### Order

Title, Date Added, Last Played, Updated; a tap on the ticked row reverses it.

- `/mnt/data/m1plus/playlists-sort` (`PLAYLISTS_SORT_FILE`): `0`..`3` in that order, `a`..`d` reversed; missing or else
  is Title A-Z, which is **not** the stock order. A failed save changes nothing.
- The picker follows it, with New Playlist and Favorites pinned first. Title compares as the [Artists](artists.md) page;
  ties keep stock order.
- A date order puts the newest first, ties by title. Without a time:
  - **Last Played:** after the others in both directions, by title. If none has a time, picking it toasts "No playlists
    played yet" and the order stays Title A-Z.
  - **Date Added, Updated:** ranked below every stamped playlist by the lowest or highest row id of its songs (an empty
    playlist by its own header id); Oldest First is the exact reverse. One read-only statement for all
    (`pl_key_row`); if it fails, the Last Played rule applies.
- **The stock list is never reordered:** the page maps display positions to stock rows; stock calls keep stock
  positions.
- A source offers Title only. There is no Number of Tracks order: a count costs one query per playlist.

**The times** (`patch/plmeta.c`). Stock's table has no time columns and reuses ids, so we keep our own in
`/mnt/data/m1plus/playlists-meta` (device data; no SQLite writes).

- `M1PLMETA 1`, then `<id> <added> <updated> <played> <name>` per line (seconds, 0 = none; name is the rest, 1..63
  bytes). At most 640 lines.
- **Keyed by id and name:** an entry whose name differs is stale and ignored, and replaced by the next stamp.
- **Strict:** read, change, write back atomically. An unreadable or foreign file gives no times and is never written
  over; a missing or empty one is no entries.
- **A stamp** is `max(time(NULL), largest stamp + 1)`, so order holds with an unsynced clock. A clock that jumped ahead
  pins later stamps just above it until time catches up.
- The id-based fallback is approximate: ids of deleted top rows are reused.

| Time | Stamped by |
|---|---|
| Date Added (and Updated) | New Playlist (also from the picker), Daily Mix's Add, Import of a new name |
| Updated | picker add and remove (not Favorites), Add Songs, Remove, Reorder, Rename (keeps times), Clean Up when it changed something, Import replacing a playlist (times move to the new id) |
| Last Played | play or Shuffle from the playlist page, the sheet, a Home pin or the Pod, only when a song started |
| removed | Delete Playlists |

A date order is sorted again when the page returns and the file changed.

### Delete Playlists

[Select mode](lvgl-lists.md#select-mode) on the page with one Delete button (`playlists_delete`). After stock's confirm
(`msg_delplaylist`), the stock list is read again and must have the same ids in the same order, else nothing is deleted.
Then the stock selection vector is filled from the marks and `batch_delete_file(0xf00b, ..., 0, 0)` runs (no file
belongs to a playlist; it calls `deletePlaylist` and `deleteAllMusicByPlaylist` per marked row). Stored covers and times
of the ids gone are forgotten. Passing the class itself, the call does not depend on `g_class_type`.

## The stock database calls

- Playlists are rows of the `playlist` table of `/mnt/data/database.db`. A row whose `cd_num` is its own `id` is a
  playlist (name in two columns, `filename` and `name`); any other row is a song linked by `cd_num` = playlist id, with
  the library's columns copied.
- **Which rows are playlists.** Stock asks by number (`id <= 100` a playlist), so holds 100. `tools/plrows.py` overwrites
  the two statement literals: `id=cd_num` (`0x750564`) and `cd_num=%d and id<>cd_num` (`0x750b40`). Nothing is
  renumbered; song rows and playlists share one id sequence (`PL_SONG_ROW` tells a song row). Stock firmware shows only
  ids up to 100.
- A playlist song's album and artist give the cover key only when the artist is the one SQLite picked for the album, so
  compilation tracks fall back to the library album of that name.
- `loadLocalClassList(0xf00b)` lists playlists into `*pdeq_playlist`; with `classinfo[1]` = id, `0xff13` lists songs into
  `*pdeq_showlist`.
- **Song order.** Stock V2.3 loads songs (class `0xff13` and the Memory Playback resume) through
  `get_sorted_playlist_music` `0x4ee3ec` (newest first, or by name). Everything here assumes insertion order, so
  `tools/plorder.py` loads `getMusicByPlayList` `0x4ee474` (no ORDER BY) at both call sites (`0x4eee10`, `0x4e3b80`) with
  two pinned word edits. Stock's sort dialog no longer affects the order.
- **Opening on stock** (when our Songs page will not): name into `nagvation_title`, id into `classinfo[1]`,
  `navigator_to_with_context("allmusic_page", 0xff13)`, as `playlist_page_init` does.

### Create

Our [keyboard](keyboard.md) (action Done), then `playlists_make`: it reads the stock list first (`createPlayListItem`
needs it for the free id and duplicate check), creates, and shows stock's `msg_playlistfull` / `msg_playlistexist`. The
name is at most 63 bytes. A playlist made on the Playlists page then opens with its Add Songs row ([songs](songs.md)).

**The id** (payload hook 54, `pl_new_id`; `PLID_PINS`): stock takes the lowest free id below 100 and refuses at 100.
Past that the id is `getPlayListMaxId()` + 1, and full is `PL_MAX` playlists. It holds for every caller.

### Import and Export

Export calls stock's row handler as it is (static, `PLAYLIST_PINS`): it writes to `/mnt/mmc/_explaylist_data`. It reads
`navigation_status` (1 = multi-select) to choose selected or all, so the page stores 0 first.

Import runs the stock handler's sequence (`0x53fadc`) in our code (`playlists_import`), to know that Yes was answered. An
Import that stopped early says "Imported N of M playlists". Stock `importPlayList` takes each `.m3u8` / `.m3u` file in
readdir order as a playlist named after it:

- the name is cut to 63 bytes (empty becomes `Playlist<id>`) and gets the lowest free id;
- first `checkPlayListByName` deletes the playlist with the whole uncut name, so a longer name never replaces and each
  Import adds another;
- it stops at the first file it cannot make (`PL_MAX`) and still returns 1.

`pl_stamp_imported` compares (id, name) pairs before and after and walks the folder in the same order to tell new from
replaced; a replacement's times, stored cover and Home pin move to the new id.

## Reading a playlist

A playlist is read (one query) when its picture is first wanted, a mosaic decodes one source a tick, and nothing is read
while the list moves. At most `PL_MAX` playlists show.

- **Every scan replaces `*pdeq_showlist`**; a playlist page reads its list again when another query replaced it.
- What is known is kept while ids, names and the database signature (`playlists_sig`: `database.db`, `-wal`, `-journal`)
  are unchanged. A playlist that lacked a cover file is read again, and a changed cover or order redraws.
- A source's playlists come from `src->list`; until cached the row shows `src->count`.
- **Pins:** `createPlayListItem`, `pdeq_playlist`, `nagvation_title`, `navigation_status` and the two static handlers
  (`tools/pod.py`, `PLAYLIST_PINS`, which also pins the song row callback, the name copies and the insert statement).

## Clean Up Playlist

A playlist song keeps its own copy of the path, and stock's Update Library rebuilds only `songtable`, so a moved or
deleted file leaves a dead row. Playing one toasts "File not found" ("Storage unavailable" without a card).

**Clean Up** in the playlist's "..." card (`songs_clean`) works on that playlist only:

1. Only paths under `/mnt/mmc/` are tested with `access`; others are never touched.
2. Nothing is written with no card (`msg_nottf`), nothing missing, or a card that is in but not mounted ("Card not
   readable, nothing removed").
3. **Repair**, unasked (`so_relink`): a library row with equal file name, CUE span, title, album and artist, another path
   under `/mnt/mmc/` and an existing file (`so_same_song`) gives the row its path. A re-tagged or renamed file has no twin.
4. **Removal**, asked: only rows still missing among those the dialog counted are deleted, by their own id
   (`toolsDeleteItemById`), then stock's `delete_flag` is set.

Not `batch_delete_file(0xff13)`: its `deleteMusicFromPlaylist` has no id or `cd_num` in the WHERE and removes the song
from every playlist. `toolsUpdateDbTable` and `toolsDeleteItemById` take no lock and run on the UI thread from a tap, as
stock's do.

## Remove from Playlist

Stock playlists only (not Favorites or a server's). Rows leave by their own ids (`so_remove_ids`); no file is deleted and
no other playlist's copy goes.

- **Row sheet** (`songs_remove`): no dialog; refused when the record's `REC_DISC` is not this playlist. A list read again
  under the sheet closes it, so a stale index is never used.
- **Edit mode's Delete** (`songs_remove_marked`): confirmed, with the ids taken before the dialog. Edit mode stays.
- A pinned playlist keeps the cover keys it was pinned with.

## Reorder

Dragging a row in Edit mode ([songs](songs.md)). Stock reads songs without ORDER BY, so they come in `id` order (the
rowid): the order is the ids. Only rows between the two indexes change; their ids stay in the table and are handed round
(`so_reorder_rows`; ids over 100, ascending).

The write rules, on stock's shared handle:

- `toolsUpdateDbTable` closes the handle on a failed statement (rolling back) and clears it (`0xa0f3e4`).
- Stock's scan insert keeps a transaction open between `BEGIN` and a `COMMIT` every 100 rows, counted in `DB_TX`
  (`0xa0f7f0`). While it is above 0 nothing is sent, but the worker can `BEGIN` right after the check.
- So the whole move is **one** `toolsUpdateDbTable` call: `SAVEPOINT`, set each id negative, set the new ids, `RELEASE`.
  SQLite 3.19.3 is built `THREADSAFE=1`, so no other thread's statement runs inside it, and a `SAVEPOINT` nests inside
  the scan's transaction instead of failing as a `BEGIN` would.
- Any failure toasts "Can't reorder playlist". Nothing else depends on a song row's id.

## Rename Playlist

A tap on the name in Edit mode (`songs_rename`). Same name: nothing. A taken name (`REC_TITLE` or `REC_NAME`): stock's
`msg_playlistexist` (the check rewrites `nagvation_title`, which is put back). Else one update of both name columns,
quotes doubled. The title, Home pin and stored cover follow.

**Add Songs** and **Pin Playlist** are on the playlist's page ([songs](songs.md), [pins](pins.md)).

## Limits

- Clean Up while Update Library runs is not guarded (the shared handle has no lock).
- A check is one `access` per row on the UI thread, slow for thousands of rows.
