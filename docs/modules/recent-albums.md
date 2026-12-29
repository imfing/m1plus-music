# Recently Added albums

**Sources:** `patch/songs.c` (`songs_recent_albums`), `patch/lvsongs.c`, `patch/covercache.c`, `patch/rowmenu.c`, `patch/home.h` (`RECENTADD_VIEW_FILE`),
`patch/setfiles.c`.
The Albums view of the Recently Added list.

The Recently Added list ([songs](songs.md#the-other-lists), class `0xf009`) has **Albums** and **Songs** rows in
its "..." card, and no other list does. The page stays the Songs page and switches in place.

## What the user sees

- **Songs view** (default): the page as usual.
- **Album view:** a 2-column [Albums](albums.md) grid, newest first, with no Select, pills or song count. A tap
  opens the album page; a long press opens the album sheet ([pins](pins.md) "Album long press and song pins").
  With no albums it says "No albums".
- The choice is kept in `/mnt/data/m1plus/recently-added-view` (`RECENTADD_VIEW_FILE`; `1` is albums, anything
  else songs).

## Data

- **Query:** the full `time_create desc` list (stock `sort_time_desc`), not class `0xf009`'s query, which stops
  at 100 songs and would give too few albums. `songs_recent_albums` sets `sort_flag` 3, runs
  `loadLocalClassList(0xf001)` and restores the flag at once, so the library's order is untouched.
- **Grouping:** each song resolves to the library album row of its album name (NOCASE), so a compilation is one
  tile; a song with no album is skipped. The first `SONGS_RV_MAX` distinct albums become tiles.
- The query replaces `*pdeq_showlist`, so the album view copies row numbers and never depends on the stock list.
  Going back to Songs reads class `0xf009` again.

## Recently Added dates (`patch/filetime.c`, payload hook 19)

Recently Added orders by `songtable.time_create`, which the library scan takes from stock's
`toolsGetFileCreateTime` (`0x5e85d4`). Stock returns `st_ctime` (the creation time on FAT) but `st_atime` when
the filesystem byte `0xa0f3ec` says exFAT or NTFS, where `stat` has no creation time. Reads move the access
time, so on an exFAT card a rescan dated the whole library to the update day.

- `ft_created` replaces the function's prologue. It returns `stx_btime` from `statx` through the o32 syscall
  (4366; `demo` imports no `statx`), which reads never move. A copy gets the time of the copy on Windows and
  Linux; a Mac keeps the file's date.
- Stock's function runs (through `stock_file_created_trampoline`) for a null path, with `/mnt/mmc/m1plus-off`,
  when the call fails, when the mask lacks `STATX_BTIME`, or when the stamp is 0.
- Existing dates change only after Update Library, which rebuilds the table.
