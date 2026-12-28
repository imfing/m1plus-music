# Playlists

**Sources:** `patch/playlists.c` (data and actions), `patch/lvplaylists.c` (the page), `patch/lvpick.c` (the picker),
`patch/plmeta.c` (the playlists' times), `patch/songs.c` and `patch/songops.c` (a playlist's edits), `patch/grid.c`
(`grid_mosaic_keys`, `grid_quad`), `tools/pod_pages.py` (`ACT_PLAYLISTS`), `PLAYLIST_PINS`, `PLID_PINS` in
`tools/pod_pins.py`, `tools/plorder.py` (the song order), `tools/plrows.py` (which rows are playlists).

The menu's row (`ACT_PLAYLISTS`, no hook) calls `playlists_open`, which shows the page drawn by LVGL
([lvgl](lvgl.md#playlists)). When it cannot open, the local playlists open on stock `playlist_page`
(`pod_home_open(14)`), and a source's (Navidrome, `playlists_open_src`) open nothing. The Add to Playlist picker
is `playlists_pick` ([picker](picker.md)).

## What the user sees

- "Playlists" as a grid of 2 or a list, each with its name and "N tracks"; "No playlists" when there are none.
  A tap opens the playlist's page ([songs](songs.md)). A long press on a local playlist opens its sheet: Play,
  Shuffle | Pin Playlist / Unpin Playlist, Add to Playlist | Play Next, Play After ([pins](pins.md)).
- The navbar has Back, list-plus, "..." and Now Playing.
- **The picture** is the chosen cover ([plcover](plcover.md)), else a 2 x 2 mosaic of the playlist's albums:
  the first four distinct albums with a cover file among its first `PL_SCAN` (50) songs. Four fill the quadrants
  (A B / C D), three repeat the first (A B / C A), two give A B / B A, one is that cover full size, and none is
  the placeholder.

The view is saved in `/mnt/data/m1plus/playlists-view` (`1` grid, `0` list, else the grid), apart from Albums'
file.

### The two cards

| Card | Button | Rows |
|---|---|---|
| actions | list-plus | New Playlist, Import, Export, Delete Playlists |
| view and order | "..." | View: Grid, List; Order: Title, Date Added, Last Played, Updated (direction under the ticked one). A source's page: Grid, List, Title |

A source's page has no list-plus button, sheet or Delete.

### Order

The "..." card's four sort rows are Title, Date Added, Last Played and Updated. Tapping another row selects
it in its default direction (Title A-Z, the dates Newest First); tapping the ticked row reverses it
(Z-A, Oldest First). The direction line under the tick reads A-Z / Z-A for Title and
Newest First / Oldest First for the dates.

- Saved first in `/mnt/data/m1plus/playlists-sort` (`PLAYLISTS_SORT_FILE`): `0` Title, `1` Date Added,
  `2` Last Played, `3` Updated, or `a`..`d` for the same order reversed (the Albums codes); missing or
  anything else is Title A-Z. A failed save changes nothing. Listed in Settings Files.
- The default is Title A-Z, **not** the stock order. The page, the picker (Favourites and New
  Playlist stay pinned first) and every list follow it. Title is `cc_name_keys` / `cc_key_cmp`, as the
  Artists page ([artists](artists.md)); ties keep the stock order and Z-A is the whole order reversed.
- A date order puts the playlist with the larger time first (Oldest First: the smaller); equal times
  go by Title A-Z. A playlist with no time for the chosen date:
  - **Last Played**: after the others in both directions, by Title A-Z. When no playlist at all has a
    time, picking the order (or reversing it) from the card shows "No playlists played yet" (`playlists_order`'s
    `unplayed`, shown by the card's tap only; opening the page shows nothing) and the order is Title A-Z.
  - **Date Added, Updated**: ranked by a key of stock's `playlist` table (`pl_keys`), below every stamped
    playlist. Key = the lowest (Date Added) or highest (Updated) row id of its songs; an empty playlist
    has its own header id (below every song id for the first 100 playlists, else its place in the table when it was made). Keys compare by value, equal ones by Title A-Z;
    Oldest First is the exact reverse (keys first, smallest first, then the stamped ones oldest first).
    Nothing is written. One statement for all playlists (not run when every playlist has a time),
    `select cd_num,min(id),max(id) from playlist where id<>cd_num group by cd_num`, through the hooked
    `toolsQueryDbTable` with the payload's own row callback (`pl_key_row`, text columns; `sqlite3_exec`'s
    argument is NULL and the tools deque is cleared and left empty); `pq_filter` passes it untouched (not a
    songtable select). A failed statement or no memory: no keys, and the order is Last Played's rule (a
    playlist with no time after the others in both directions, by Title).
- **The stock list is never reordered**: the page holds a copy of the stock rows and `playlists_order` maps
  each displayed position to its stock row. Taps, select marks and the picker follow the order shown; stock
  calls keep stock positions. A new order keeps what is known of each playlist, so no count is read again.
- A source's playlists offer Title only, in either direction, whatever order is saved.
- Number of Tracks is not offered: a playlist's count is known only after its songs are read (one query per
  playlist, each replacing `*pdeq_showlist`), so a count order would have to read every playlist before showing
  a row.

**The times** (`patch/plmeta.c`, `patch/plmeta.h`). Stock's `playlist` table has no time columns and
`createPlayListItem` reuses the lowest free id, so the page keeps its own in
`/mnt/data/m1plus/playlists-meta` (`PLAYLISTS_META_FILE`, device data, not the card; listed in Settings
Files as present or missing). No SQLite writes.

- Format: the line `M1PLMETA 1`, then one line per playlist, `<id> <added> <updated> <played> <name>`
  (decimal seconds, 0 = none; the name is the rest of the line, 1 to 63 bytes, no control byte). At
  most 640 lines.
- **Keyed by id and name**, as the Home pins are (`pn_pl_at`): an entry whose name differs from the
  playlist with that id is stale (the id was reused) and is ignored; the next stamp for that id
  replaces it.
- **Strict.** Every call reads the file, changes it and writes it back (`home_write_atomic`); a failed
  write changes nothing. A file that is there but unreadable or not ours (bad magic, a field out of
  shape, a repeated id, a long name, too many lines) gives no times and is never written over; a
  missing or empty file is no entries.
- **A stamp** is `max(time(NULL), the largest stamp in the file + 1)`, so the order is strict with an
  unsynced clock and with several changes in one second. Limits: a clock that jumped far ahead pins
  every later stamp at +1 from that value until the clock passes it; a playlist made before this file
  existed has no Date Added (and no Last Played or Updated until it is played or changed): it sorts by
  its table key (above) after the stamped ones, and Last Played after the played ones. The key is
  approximate: new song rows take the highest id + 1, so the ids of deleted top rows are reused, and removing
  an old playlist's earliest-added song moves its Date Added key.
- **Stamp points.**

| Time | Where |
|---|---|
| Date Added (and Updated) | `playlists_make` (New Playlist, also from the picker), `dp_save` (Daily Mix's Add), Import (`pl_stamp_imported`: the playlists whose names the page's copy did not have; one write with the replacements below) |
| Updated | `picker_add` (any Add to Playlist; not Favourites) and the picker's removal, Add Songs (`lsg_add_row`), Remove from Playlist (`songs_remove`, `songs_remove_marked`), Reorder (`songs_reorder`), Rename (`songs_rename`: `plm_rename` keeps the times under the new name), Clean Up (`songs_clean`, only when something was repaired or removed), Import of a file named like a playlist (stock deletes it and makes it again, maybe under another id: `plm_imported` moves its times to the new id; only after Yes and an import that ran) |
| Last Played | a row, Play or Shuffle on a stock playlist's page (`songs_play`), Play and Shuffle from the long-press sheet and the Home pins' sheet (`pins_start_playlist`, `pn_start_playlist`), the Pod's playlist tracks (`ip_play`); only when a song started |
| removed | Delete Playlists (`pl_forget_deleted`: `plm_forget_many` for the marked playlists the stock delete took out) |

- A page in front again sorts anew when the order is a date order and the times file changed (`playlists_metasig`).

### Delete Playlists

The card's row starts [select mode](lvgl.md#select-mode) with one Delete button (`playlists_delete`; evidence
below). It exists for deleting (stock's multi-select only exports and deletes; export stays the card's row).
Nothing marked shows `msg_delplaylistfailed`; the stock confirm dialog asks `msg_delplaylist` (Yes = 0xa;
anything else ends it, and the mode stays). Then the stock list is read again and must match what the page
shows (same ids, same order, else nothing is deleted), the stock vector is filled from the marks,
`batch_delete_file(0xf00b, *pdeq_playlist, vector, 0, 0)` runs, the stored covers ([plcover](plcover.md)) and
times of the selected playlists the stock list no longer has are forgotten (`pl_forget_deleted`),
`msg_delplaylistsuccess` shows and the page reads again. A list read with other rows ends the mode, since the
marks were of the old one.

## The stock database calls

- Playlists are rows of the `playlist` table of `/mnt/data/database.db`. A row whose `cd_num` is its own
  `id` is a playlist (`getAllPlayList`: name in `REC_TITLE`, id in `REC_ID` and `REC_DISC`, type 4). Its name
  is in two columns: `createPlayListItem` copies it into the record's `+8` and `+0x10`, which
  `toolsInsertDbTable` writes as `filename` and `name` (`REC_NAME`, `REC_TITLE` when read back). Any
  other row is a song linked by `cd_num` = the playlist id (`getMusicByPlayList`, no ORDER BY:
  insertion order, ascending row id). Rows have the 18 columns of a library song, `REC_ALBUM` and `REC_ARTIST` as when
  added.
- **Which rows are playlists.** Stock asks by number (`id <= 100` a playlist, `id > 100` a song), so it
  holds 100. `createPlayListItem` stores the id in `cd_num` too, and a song's `cd_num` is another row's
  id, so `tools/plrows.py` overwrites the two statement literals in their slots: `id=cd_num`
  (`0x750564`) and `cd_num=%d and id<>cd_num` (`0x750b40`). Rows stock made read the same and nothing
  is renumbered, so song rows and playlists past the first 100 share one id sequence. In a record,
  `PL_SONG_ROW` tells a song's row. Stock firmware, or a build from before this, shows only the playlists with an id
  up to 100; the others stay in the table.
- That album/artist pair gives the Cover Flow key only when the track's artist is the one SQLite
  picked for the album (`getAllAlbum` groups by album), so a compilation track can miss. The page
  then takes the key of the library album of that name (`cc_nocase` over `cc_albums()`).
- `loadLocalClassList(0xf00b)` lists the playlists into `*pdeq_playlist`; with `classinfo[1]` = a
  playlist id, `loadLocalClassList(0xff13)` lists its songs into `*pdeq_showlist`.
- **Song order.** Stock V2.3 loads a playlist's songs (class `0xff13` and the Memory Playback resume
  in `memeory_startplayer`) through `get_sorted_playlist_music` `0x4ee3ec`: `ORDER BY id DESC` (newest
  first), and by name when the stock sort setting (`playlist_sort_by_alphabet`) is on. Reorder,
  Remove, Clean Up and every page here assume insertion order, so `tools/plorder.py` loads
  `getMusicByPlayList` `0x4ee474` (the same arguments and result, no ORDER BY, sort flag 0) at both
  call sites (`0x4eee10`, `0x4e3b80`) with two pinned word edits, no hook; the pins prove the
  arguments (a0 = the id, the same callback and database) and fail the build on a mismatch. The
  stock sort dialog's choice is still saved but no longer affects the order.
- **Opening a playlist.** Stock (`playlist_page_init`, mode 0) copies the name into
  `nagvation_title`, sets `classinfo[1]` = `REC_DISC`, and calls `navigator_to_with_context(
  "allmusic_page", 0xff13)`. `playlists_open_songs` does the same three steps when our Songs page will not open.

### Create

Stock runs `dialog/kbaddplaylist_dialog`, then `createPlayListItem(*pdeq_playlist, buf)` (-1 full:
`msg_playlistfull`; -2 exists: `msg_playlistexist`; else the new id). Ours opens our own keyboard
instead (`playlists_new`, [keyboard](keyboard.md); title `playlist_create`, hint `msg_newplaylists`,
action key **Done**).

- **The id** (payload hook 54, `pl_new_id`; `PLID_PINS`). Stock takes the lowest free id and refuses at 100.
  Below 100 (`PL_STOCK_IDS`) that is still the answer; when those are taken the id is
  `getPlayListMaxId()` + 1, as song rows are numbered. Full (-1) is `PL_MAX` (500) playlists, or a
  highest id that cannot be right. It holds for every caller: New Playlist, Import, Daily Mix's Add.
- The keyboard is not modal. Done with a non-empty trimmed name closes it, then `playlists_make(name)`
  reads the stock list first (`createPlayListItem` needs it for the free id and the duplicate
  check), creates and shows the two messages, and the page reads its list again. Back creates
  nothing. The name is at most 63 bytes.
- A playlist made there (not in the picker) then opens on its own page, empty, with its Add Songs
  row ([songs](songs.md) "A playlist's header"): a timer waits `PL_PICK_MS` for the keyboard to close
  and calls `songs_open_playlist(id, name)` when the Playlists page is the front window.

### Import and Export

Export (`playlists_export`) is the stock row handler (static, `PLAYLIST_PINS`), **called as it is**: it asks with
`confirminfo_dialog`, runs `exportPlayList` into `/mnt/mmc/_explaylist_data` and reports in the stock
message box. It reads `navigation_status` (1 = multi-select) to pick all or selected playlists, so the
page stores 0 there first.

Import runs the stock handler's sequence (@0x53fadc) in our code (`playlists_import`), because the stamps
need to know that Yes was answered: `pl_ask(msg_importplaylist)`, then `importPlayList` (pinned
prologue), then `msg_nottf` (-2), `msg_notplaylist` (-6) or `msg_importsuccess`; an Import that stopped before
the last file says "Imported N of M playlists", with the limit when the list is full. `importPlayList`
takes each regular `.m3u8` / `.m3u` file of that folder, in readdir order, as the playlist named after
the file without its last extension. `createPlayListItem` cuts that name to 63 bytes (an empty one
becomes `Playlist<id>`) and uses the lowest free id. Before that, `checkPlayListByName` deletes the
playlist whose name is the whole uncut one, with its songs. So a name over 63 bytes is never a
replacement: each Import makes another playlist. Import stops at the first file it cannot make a
playlist of (`PL_MAX` playlists) and returns 1 all the same.

`pl_stamp_imported` compares the (id, name) pairs before and after: a pair that is new was made by
Import. It then walks the folder in the same order, and each file takes the row it produced:
- A cut or empty name takes one made row (new: Date Added).
- An uncut name whose old playlist is gone takes one made row of that name. That row is the
  replacement: the times, the stored cover (`plc_move`) and the Home pin (`pins_move_playlist`) move to its id, and it is Updated.
- An uncut name whose old playlist is still there marks it as made again under its own id: Updated.
- Otherwise the file takes a made row (new).

The first file with no playlist of its name (for a cut or empty name: no made row left to take) is
where stock stopped, and the files from there on stamp nothing. It counts them for the message.

### Delete

The stock handler touches no widget. Its sequence: `select_recordempty()`; nothing selected is
`msg_delplaylistfailed`; else a kind 1 confirm (`msg_delplaylist`; the Songs delete uses kind 3 with
a checkbox); then `batch_delete_file(*g_class_type, *pdeq_playlist, *SEL_VEC, 0, 0)` (`delete_file`
0: no file belongs to a playlist); then `msg_delplaylistsuccess`. For class `0xf00b` the loop calls
`deletePlaylist` and `deleteAllMusicByPlaylist` per marked row. The page passes the class itself,
so it does not depend on `g_class_type`. The selection vector is the one the song lists use
([songs](songs.md) "Select mode: stock delete and add").

## Reading a playlist

`playlists_scan` sets `classinfo[1]`, runs `loadLocalClassList(0xff13)`, and takes the count and the mosaic's
album keys (`grid_mosaic_keys`, which a playlist's own page also uses). A playlist is read as its picture is
first wanted, and nothing is read while the list moves. At most `PL_MAX` (500) playlists are shown.

- **Every scan replaces `*pdeq_showlist`**, which a playlist's page draws and plays from. That page reads its
  list again when another query replaced it.
- What is known is **kept** when nothing changed: the same rows (`playlists_same`: ids and names) and the same
  database signature (`playlists_sig`: mtime, nanoseconds and size of `database.db` and its `-wal` / `-journal`).
  Every playlist's songs live in that one file, so any edit changes the signature.
- The cover cache is not in the signature. A playlist read while an album with a key had no cache file is read
  again when the page is back. A chosen or removed cover makes the picture again.
- A source's playlists come from `src->list(LS_PLAYLISTS, row)`; until that is cached the row shows `src->count`,
  and a playlist that is still loading is read again.
- **Pins** (`tools/pod.py`): `createPlayListItem` (named), data words `pdeq_playlist`,
  `nagvation_title`, `navigation_status`, and `PLAYLIST_PINS` for the two static click handlers.

## Pin Playlist (`patch/songs.c` `songs_pin`)

A stock playlist's page also has **Pin Playlist** / **Unpin Playlist** as the last row of its "..." card: the
playlist is pinned to the top of Home ([pins](pins.md)).

## Clean Up Playlist (`patch/songs.c` `songs_clean`, `patch/songops.c`)

**Why.** A playlist song is a row of the `playlist` table with its own copy of the song's columns,
the path (`fileurl`) among them. Stock Update Library rebuilds `songtable` and leaves `playlist`
alone, so a song whose file was deleted or moved stays with a path that no longer exists: the
library shows it at its new place, the playlist row does not play. (A tap, Play Next / After and
Shuffle check the first file with `access` and toast **"File not found"** with the card in, or
"Storage unavailable" without it: `so_missing`.)

**The row.** A stock playlist's "..." card has **Edit** ([songs](songs.md) "A playlist's header") and
**Clean Up**, then **Pin / Unpin Playlist** and **Add to Playlist**, then **Play Next** and **Play After**
(the last three when non-empty). A server playlist's "..." card has **Download Playlist** once its tracks
are loaded. Clean Up works on this playlist only:

1. **Check** (`so_gone_mark`): each row whose path starts with `/mnt/mmc/` is tested
   with `access`. Other paths (USB, none) are never tested, marked or written.
2. **Guards**, nothing written: no card (`/tmp/mmc_add`) shows `msg_nottf`; nothing missing, "All
   songs are on the card"; the card is in but `/mnt/mmc` is not its own file system
   (`m1_card_mounted`), "Card not readable, nothing removed".
3. **Repair**, unasked (`so_relink`): the library is asked for the missing rows' file names (40 a
   query, `SO_RELINK_ROWS`). A library row is the missing row's song when file name, CUE start and
   end, title, album and artist are equal, its path is another one under `/mnt/mmc/` and its file
   exists (`so_same_song`; a USB copy is no twin). The row gets that path through
   `toolsUpdateDbTable` (`so_set_path`) and the page reads again. A re-tagged or renamed song has
   no twin and stays missing.
4. **Removal**, asked: `pod_confirm` "Remove N missing song(s) from this playlist?". Yes: rows are
   marked again from what is missing now and cut down to the ids the dialog counted
   (`so_marked_ids`, `so_keep_ids`: a file that went missing under the dialog stays for the next
   run; one that came back keeps its row). Each leaves by its own id through
   `toolsDeleteItemById("playlist", db, id)` (`so_clean`), then stock's `delete_flag` is set as
   `batch_delete_file` leaves it, "Playlist cleaned up". No removes nothing.
5. Repaired rows with nothing removed: "N song(s) updated".

**Stock calls** (pinned in `PLAYLIST_PINS`). A playlist song's `REC_ID` is its own row id; the
columns are `songtable`'s and only `fileurl` holds the path. `so_row_id` gives no id for a
playlist's own row (`PL_SONG_ROW`). `toolsUpdateDbTable` runs `sqlite3_exec` (1 ran, -1 not).
`toolsDeleteItemById` formats `delete from %s where id=%d`. Neither takes a lock; both run on the UI
thread from a tap, as stock's do.

**Why not the stock delete.** `batch_delete_file(0xff13, ...)` runs `deleteMusicFromPlaylist`, whose
WHERE has `filename`, `fileurl`, `time`, `time_end` and no id or `cd_num`: it removes the song from
every playlist that holds it. The clean-up removes this playlist's row alone.

## Remove from Playlist (`patch/songs.c` `songs_remove`, `songs_remove_marked`)

Only on a stock playlist's page (not Favorites, other lists or a server
playlist). Both take this playlist's rows out by their own row ids through `so_remove_ids`
(`toolsDeleteItemById("playlist", db, id)`, ids over 100 only, then stock's `delete_flag`), as the
clean-up does. No file is ever deleted and no other playlist's copy of the song goes.

- **Row sheet**: **Remove from Playlist** (red icon and label), last and in a group of its own
  ([rowmenu](rowmenu.md)). It removes the row the menu's record copy is of (its `REC_ID`, refused when its
  `REC_DISC` is not this playlist), without a dialog, toasts "Removed from Playlist" and reads the list again
  where it stands. A list read again under the sheet closes it, so a stale row is never removed by index.
- **Edit mode's Delete**: `pod_confirm` "Remove N song(s) from this playlist?" (the key by 1 / more),
  the marked rows' ids taken before the dialog (`so_marked_ids`), then "Removed from Playlist", and the list
  is read again with the marks cleared. Edit mode stays. No keeps the marks. Every other list's Delete is
  `so_delete`.
- A statement that removed nothing toasts "Can't remove from playlist".
- A pinned playlist keeps the cover keys it was pinned with; the Playlists page sees the changed
  database and reads its list and mosaics again when it is back in front.

## Reorder (`patch/songs.c` `songs_reorder`, `patch/songops.c` `so_reorder_rows`)

Dragging a row by its handle in Edit mode ([songs](songs.md) "Reorder"). Stock reads a playlist's
songs with `select * from playlist where cd_num=%d and id<>cd_num` and no ORDER BY, so they come back in
`id` order (`id` is `INTEGER PRIMARY KEY`, the rowid): the order is the ids'. Only the rows between the
drag's two indexes change. Their ids (`REC_ID`, taken from the list, strictly ascending and over 100)
stay in the table; the moved row takes the id of the slot it lands in and the rows between shift by one.
`toolsUpdateDbTable` runs `sqlite3_exec` on the shared handle, and when a statement fails it closes
the handle (`sqlite3_close`, which rolls back whatever is open on it) and clears it (`0xa0f3e4`).
Stock's scan insert keeps its own transaction open there between its `BEGIN` and the `COMMIT` every
100 rows, counting the rows in `DB_TX` (`0xa0f7f0`; it sends `BEGIN` only while the word is 0).
While `DB_TX` is above 0 nothing is sent, so a move does not ride in the scan's transaction. That
check is only a preference: the worker can `BEGIN` right after it is read. What makes the write safe
is one `toolsUpdateDbTable` call for the whole move: `SAVEPOINT so_reorder;`, per row `update
playlist set id=-OLD where id=OLD and cd_num=N;` (negative ids are never used, so no PRIMARY KEY
clash), per row `update playlist set id=NEW where id=-OLD;`, then `RELEASE so_reorder;`.
- SQLite 3.19.3 is built `THREADSAFE=1` and demo opens with plain `sqlite3_open` (serialized), so no
  other thread's statement runs inside one `sqlite3_exec`.
- `SAVEPOINT` is never refused for an open transaction (a `BEGIN` was, and its failure closed the
  handle under the scan). Alone it begins a transaction and `RELEASE` commits it. Inside the scan's
  it nests, and `RELEASE` leaves the rows to the scan's `COMMIT` (a scan that rolls back later
  takes the move with it).
- The string is built in a `calloc`ed buffer (O(rows); no memory: nothing changes). A statement that
  failed closed the handle, which rolled ours back; no `ROLLBACK` is sent.

Playlist inserts (`toolsInsertDbTable`, Add Songs) run without a transaction and never move `DB_TX`.
Any failure toasts "Can't reorder playlist". Nothing else depends on a playlist row's id: resume matches name and path, the stock delete
matches columns and Remove reads the list fresh.

## Rename Playlist (`patch/songs.c` `songs_rename`, `patch/songops.c` `so_rename_pl`)

In Edit mode on a stock playlist, a tap on the header's name (a pencil after it says so; the
card has no Rename row). It opens our keyboard as New Playlist does (title "Rename Playlist", hint
`msg_newplaylists`, action key **Done**, the current name in the field). The keyboard is not modal;
`songs_rename` runs on Done while the page is still in Edit mode, with the name trimmed and 1 to 63 bytes:

- The same name changes nothing. A name another playlist has (`REC_TITLE` or `REC_NAME` of the
  stock list `loadLocalClassList(0xf00b)` reads) shows stock's `msg_playlistexist`. That read
  writes "Playlists" into `nagvation_title`; `sg_pl_taken` puts the title back.
- Else one statement through `toolsUpdateDbTable`:
  `update playlist set filename='..',name='..' where id=N and id=cd_num`, quotes doubled. A statement
  that did not run toasts "Can't rename playlist" and changes nothing.
- Then the page's name, stock's `nagvation_title` when it held the old name, a Home pin of this playlist
  (`pins_rename_playlist`: same place and cover keys) and its stored cover (`plc_rename`) take the new name.
  The Playlists page reads the list again when it is back in front. Edit mode and its marks stay.

**Add Songs.** The + in Edit mode adds library songs to this playlist, one tap each, through the stock
`batch_add_file` (appended at the end, duplicates skipped); see [songs](songs.md) "Add Songs".

**Pins** (`PLAYLIST_PINS`): `getMusicByPlayList` passes the song row callback (a song record's
`REC_DISC` is its `cd_num`, the playlist id); `createPlayListItem`'s two name copies and
`toolsInsertDbTable`'s loads and value order for `filename` and `name`, and its insert statement.

## Limits

- A clean-up while Update Library runs is not guarded (the shared database handle has no lock).
- A check is one `access` per row on the UI thread, so a playlist of thousands of rows takes a
  while.
