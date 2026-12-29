# Add to Playlist picker

**Sources:** `patch/picker.c` / `picker.h` (the add and the copies), `patch/lvpick.c` (the page), `patch/playlists.c` (the
list and order), `patch/songops.c` (`so_add`, `so_song_key`), `PICKER_PINS` in `tools/pod.py`.

Our picker replaces stock's for Add on the song lists (`so_add`) and Add to Playlist on Now Playing's More sheet
(`picker_open_rec`, [More menu](playmore.md)).

## The page

An LVGL page titled "Add to Playlist": New playlist, Favorites, then the playlists in the Playlists page's saved order
([playlists](playlists.md#order)), always as a list with mosaic, name, count and a check circle. A list, not a sheet,
because it holds up to `PL_MAX` playlists. It opens over an LVGL page, which waits under it; Search keeps its text,
scroll and keyboard meanwhile (`lvse_suspend`).

- Back becomes an x and a check appears once anything is pending; x asks "Discard changes?".
- New playlist opens our keyboard; the new one is checked, and the user can adjust other rows before the check.

## Membership

- `picker_open` keys the marked songs with `so_song_key` (path and CUE span, what stock's duplicate check compares). A
  marked row that is not a song (folders, playlist files, storages) has no key; then every row starts unchecked and can
  only be added to.
- Each playlist, and Favorites, is scanned one a tick: all there is checked, some a minus, none empty. An unscanned row
  is blank; a tap on it scans first, so a tap never queues a blind removal.
- A tap changes a pending edit only: add or remove; a partial row cycles add the rest, remove, unchanged.
- Pending edits survive the list being read again, by playlist id.

## Done

- **Add:** stock's `batch_add_file` on the copy (duplicates skipped) and a stamp. Its prologue and the handler's class,
  call and fifth-argument words are pinned.
- **Remove:** Favorites by `deleteMusicFromFav` per row; a playlist by the matching rows' own ids (`so_remove_ids`), never
  stock's `deleteMusicFromPlaylist`, which deletes from every playlist.
- One toast sums it up and the page closes. A failed edit stays pending with the picker open.

## State it must keep

- **The copies.** Reading a playlist replaces `*pdeq_showlist`, which the add needs, so `picker_open` copies the list and
  marks at open. It refuses if the page's count is not the stock list's. `batch_add_file` writes new ids into the copy.
- **One record.** `picker_open_rec` takes a record that is in no shown list (the playing row) as a one-row copy.
- **The browsing record.** The queries set `classinfo[0..1]` and the navigation title: saved at open, put back after every
  query and when the page goes, so the caller's to-foreground reload works.

**Fallback.** When `picker_open` returns -1 (stale list, no copy, LVGL page refused, a picker already open) `so_add` runs
the stock path: the stock selection vector and `playlist_page` in picker mode. With the kill switch only stock's exists.
