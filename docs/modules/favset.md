# Favourite star: the favourites set and the star after a title

A favourite song shows a small grey star right after its title in the list rows. The pages ask one shared set, which holds stock's `myfav` table as hashes.

**Sources:** `patch/favset.c` / `favset.h` (the set), the LVGL lists, queue, search and album pages (`patch/lvsongs.c`, `lvfolders.c`, `lvmix.c`, `lvqueue.c`, `lvsearch.c`, `lvalbum.c`), `patch/search.c` (`se_star_w`),
`patch/rowmenu.c` (`rm_favorite`), `patch/picker.c`, `patch/lvcc.c` (the writers that mark the set dirty), `patch/offsets.inc` (`FS_*`),
`tools/mod_icons.py` (`SG_STAR`), `patch/pcmodel.c` (`pq_filter`, the music-only Favourites statement).

## What the user sees

- **The star**: Lucide `star` filled solid, `FS_STAR` 10 px square, `#8E8E93` (`FS_STAR_RGB`). It is always this grey and never takes the accent.
- **Where**: `FS_STAR_GAP` 6 px after the last drawn pixel of the title (after the ellipsis when the title is cut). Its centre is `FS_STAR_DY` -1 px from the middle of the title's text box (1 px above it): on the middle of the capitals and digits, which sit 2 px above it, within half a pixel.
- **Room**: a favourite's title has `FS_STAR_ROOM` 16 px (star plus gap) less room, so only favourite rows are cut earlier. Other rows are unchanged, pixel for pixel.
- **Where it shows**: every list of the Songs page (the library, playlists, genre and artist songs, Recently Added / Played, Most Played, Hi-Res) the album page, Daily Mix, the Queue page (Up Next and the earlier tracks of folder playback, never the playing track's header), Folders (audio files only: no folder, playlist file or storage) and Search (song rows). Not in the Favorites list itself (every
  row would have it), stock's or a source's. A source's row (Subsonic) shows it from `ls_row_t.fav`, the server's star, not from the set; the Queue page has no such flag, so a server track there has none.
- **Which songs**: music favourites only (the Queue page also skips a server track by `qp_srv`). Podcast episodes and audiobook parts saved in the same table are not favourites here.
- **When it changes**: a star toggled from the row sheet (`rm_favorite`) appears or disappears on that row when the sheet closes. A star toggled elsewhere (Now Playing's own star, the pull-down card, the picker's Favourites) shows when the page is in front again.

## The set (`patch/favset.c`)

- **Key**: what stock's `checkFavExist` (0x4ee8d8) matches: file name (`REC_NAME`), path (`REC_PATH`) and both CUE times (`REC_CUE_START`, `REC_CUE_END`). `select * from myfav where filename=... and fileurl=... and time=... and time_end=...`
  is exact (BINARY, case sensitive), so the hash is over the raw strings. A CUE track and its image are different songs.
- **Load**: one `toolsQueryDbTable` call with stock's own `getAllFav` text `select * from myfav` and our row callback. The Library filter (`pq_filter`) rewrites that text to the music-only statement, so no episode or book row is read.
  The callback reads columns 1, 2, 12 and 13 of the table's 18 (the ones the song row callback 0x4e9698 takes as name, path, `time`, `time_end`); no record is built. The call clears `*tools_pdeq_directory`, which nothing of ours keeps;
  `*pdeq_showlist`, which the open page may be showing, is not touched (`loadLocalClassList(0xf00a)` would replace it, so it is never used here).
- **Storage**: an open-addressing table of `FS_SLOTS` 8192 entries of two words (64 KB, from the heap on the first read, kept). Each song is two independent 32-bit hashes of its key (FNV-1a, and a rotate-xor-multiply of its own),
  so a wrong star needs two different songs with the same 64-bit pair. Lookups are O(1)-ish and run no SQL.
- **Cap**: `FS_MAX` 4096 songs. Rows past that, in the table's order, have no star. A failed query, or no memory, leaves the set empty (no stars) and is not asked again until the next `fs_dirty`.
- **Freshness**: `fs_dirty()` marks the set stale; the next `fs_has` reads it again (once). It is called after each of our writers (`rm_favorite`, the Control Center's star `LVCC_MEDIA_FAV` in `patch/lvcc.c`, the picker's Favourites add and remove) and in
  each page's opening and return to the front (`lvk_open`, `lvse_begin` / `lvse_front`, etc.), which covers stock's Now Playing star: the set outlives the pages, and a newly opened window gets no foreground event. Nothing reads the set per paint: a paint after the read is a hash lookup per visible row.
- **Interface**: `fs_has(name, path, cue_start, cue_end)` (needs only those four values), `fs_has_rec(rec)` for a stock record, and `fs_dirty()`.

## How a row is cut

A favourite's title is cut for `FS_STAR_ROOM` less, and the star is placed `FS_STAR_GAP` px after the drawn title,
vertically centred on the title box offset by `FS_STAR_DY`.

- **LVGL pages:** each page's row reader sets its star flag (`lvl_item.star`, `lyq_row.star` in `lvk_row`, `lvsr_row.star` via `se_star_w`, or the album page's track mark) from `fs_has_rec` on the row's stock record, or from
  a source's `ls_row_t.fav`; the LVGL view draws it.

Folders' key is the row's stock record (`REC_NAME`, `REC_PATH`, `REC_CUE_START`, `REC_CUE_END`), the same record stock's favourite call takes on a file of that list.

## Limits

- The set holds `FS_MAX` 4096 songs; rows past the cap have no star.
- A server track in the Queue page has no star (no flag there); a source's own rows (Subsonic) show the server's star.
- A star toggled from the row sheet appears or disappears when the sheet closes, not while it is open.

## Previews

`tools/preview/preview_icons.py` `fav_star` draws the star for the shared previews (Songs, album page, Queue, Folders, Search), from the same geometry.
