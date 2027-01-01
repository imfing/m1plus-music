# Favourite star: the favourites set and the star after a title

**Sources:** `patch/favset.c` / `favset.h`, the LVGL list pages (`patch/lv*.c`), `patch/pcmodel.c` (`pq_filter`), `FS_*`
in `patch/offsets.inc`.

A favourite song shows a small grey star right after its title in list rows. The pages ask one shared set of stock's
`myfav` table as hashes.

## What the user sees

- Always grey, never the accent. A favourite's title is cut earlier to make room; other rows are unchanged.
- Shown on song lists, the album page, Daily Mix, the Queue page (not the playing track's header), Folders (audio files)
  and Search. Not in Favorites itself, nor on stock's pages.
- A source's rows show the server's star; the Queue page has no such flag, so server tracks there have none.
- Music only: episodes and audiobook parts in the same table are not favourites here.

## The set

- **Key:** what stock's `checkFavExist` (`0x4ee8d8`) matches: file name, path and both CUE times, case sensitive, so a CUE
  track and its image differ.
- **Load:** one `toolsQueryDbTable` call with stock's `getAllFav` text `select * from myfav` and our row callback (columns
  1, 2, 12, 13); the Library filter makes it music only. `loadLocalClassList(0xf00a)` is never used: it would replace
  `*pdeq_showlist` under the open page.
- **Storage:** an open-addressing table of `FS_SLOTS` pairs of independent 32-bit hashes, allocated on first use and
  kept; lookups run no SQL. At most `FS_MAX` songs; later rows have no star. A failed query or no memory leaves it empty
  until the next `fs_dirty`.
- **Freshness:** `fs_dirty` marks it stale and advances `fs_epoch`, and the next `fs_has` reads again. Call
  `fs_dirty` after each writer of ours (row sheet, Now Playing, Control Center, Queue, picker, Files, Delete).
  Pages call `fs_check` on open and return to the front: it marks stale only when `lib_db_sig` moved (covering
  stock's own star and database writes) or was not recorded, skipping `select * from myfav` on unchanged returns.

Pages call `fs_has` / `fs_has_rec` when they read a row; paint never reads the table from stock.
`tools/preview/preview_icons.py` (`fav_star`) draws the star for previews.
