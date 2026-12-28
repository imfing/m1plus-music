# Songs

**Sources:** `patch/songs.c` / `songs.h` (lists, order, play, playlist edits, openers), `patch/lvsongs.c`
(the page), `patch/songops.c`, `patch/azlist.c` / `azlist.h` (sections and rail), `patch/filetime.c`,
`SG_*` and `PH_*` in `patch/offsets.inc`.

The Songs page lists the library and every other song list ([The other lists](#the-other-lists)). LVGL
draws it ([lvgl](lvgl.md) "Songs", "Lists"). It has no hook. The menu's kill-switch check keeps it
closed while disabled. When LVGL cannot open a local list, Shanling's stock page opens. A server's list
opens nothing.

## What the user sees

- **Navbar**: Back, `"..."` and Now Playing (Search on the library Songs list is folded into the `"..."`
  card and pull-down-from-top gesture; non-library lists with search keep a navbar Search button).
  - A genre's, a playlist's and an artist's songs have no Search. An artist's or composer's songs have a
    Cover Flow button in its place.
  - A list whose `"..."` card would hold Select alone has a Select button instead. That is every list but
    the library, Recently Added and a playlist.
- **Content**: a large title (a playlist has [its header](#a-playlists-header)), Play and Shuffle pills,
  the songs, then the song count. A favourite song has a star after its title ([favset](favset.md)),
  except in Favorites.
- A row's "..." and a long press open the [row menu](rowmenu.md). Rows of the local lists also swipe.
- **Sections** and the rail show only in the library in Title order (`sort_flag` 0), A-Z or Z-A.
- **Z-A is the stock list reversed in place** (`songs_reverse`), so rows, Select, Delete, Add to Playlist
  and a row's menu use the order shown. The section ranks are mirrored (Z 0 .. A 25, `#` last). The play
  queue comes from `loadSongList` in stock order, so `so_play_dir(.., rev)` reverses it the same way.
  After a restart the memory-playback record resumes in stock order.
- **Search**: `search_open()` ([search](search.md)), or the stock `search_page` when that fails.
- **Playing**: a tap plays the list shown from that row. **Play** starts at the first song in an
  in-order mode. A row tap keeps the play mode. **Shuffle** on the library is
  [Shuffle Songs](shuffle.md). On any other list it plays that list in Shuffle mode from a random song.

### The "..." card

| List | Rows |
|---|---|
| Songs (library) | Search, Select, Title, File Name, Format, Recently Added |
| Recently Added, songs view | Select, Albums, Songs (ticked) |
| Recently Added, albums view | Albums (ticked), Songs |
| a stock playlist | Edit, Clean Up \| Pin / Unpin Playlist, Add to Playlist \| Play Next, Play After (Add to Playlist, Play Next and Play After when non-empty; [playlists](playlists.md)) |

Albums / Songs switches Recently Added to a newest-first Albums grid and back
([recent-albums](recent-albums.md)).

**Sort** (library only): a tick marks the current order, with the direction under it: A-Z / Z-A, or
Newest First / Oldest First for Recently Added. Another row sets `sort_flag` 0, 1, 2 or 3 as the stock
sort dialog does, and clears the direction file. **A tap on the ticked row reverses it.** Recently Added
flips `sort_flag` 3 and 4. Title, File Name and Format flip A-Z / Z-A, saved first in `songs-sort-rev`
(`SONGS_SORT_FILE`: `a` Z-A, else A-Z; ignored while `sort_flag` is 3 or 4). A failed save changes
nothing. `sort_flag` stays 0..4, so stock and `config.ini` stay consistent.

### Select

Select is the card's row or the navbar button ([lvgl](lvgl.md) "Select mode", [selmode](selmode.md)).
The bar has **Add to Playlist** and **Delete**, dead until a row is marked. A playlist has
[Edit mode](#edit-mode) instead. The album page's Select opens this page on the album's tracks
(`lvsongs_select`), and it closes with the mode.

## The A-Z rail

The rail and bubble show with Settings > Library > **Index Rail** on, the headers with **Section
Headers** on (both default on, read when a page opens, `az_prefs`; [settings](settings.md)). The LVGL
rail has one entry a section ([lvgl](lvgl.md) "Lists"). While it shows, rows give up `SG_RAIL_INSET`
26 px on the right.

`patch/azlist.c` also paints a rail for the AWTK pages that use it:

- At most `SG_RAIL_ITEMS` 20 items, `SG_RAIL_PITCH` 13 px apart, centred on the list
  (`az_rail_plan`). With more than 20 sections, every k-th letter is drawn (k the smallest from 2 that
  fits), with a dot between each pair. The first and last are always drawn.
- A finger maps to every section, not only the drawn letters: the drawn span is split into equal shares,
  one a section.

### Alignment

For the AWTK rail, letters and dots share one centre line, taken from the font's own ink.
`pod_ui.rail_metrics` derives `SG_RAIL_INK2` (twice the cap ink's centre) and `SG_RAIL_DX` (a shift of
0 or +1 per letter, which centres the ink rather than the advance) from the tree's `default.ttf`.
`tools/pod.py` writes them into the generated `stock.h`, so another font gives new numbers at the next
build.

### Sections

`az_sections` is the shared non-decreasing labelling ("#" 0, A..Z 1..26) that puts the most rows
under their own letter. A stray stays in the section around it and cannot open one early (a 'Y'
title between C and D does not swallow D..X). The list keeps its order (the play queue), there are
at most 27 sections, and no memory means a plain list.

### The Initial

Stock's section letter lives in `songtable` column 15 (`stSongInfo + 0x54`, `REC_INITIAL`), computed
at scan time from the title through `utf8_to_pinyin`: a digit gives `'*'`, a letter its upper case,
anything else `'#'`. The page's section letter is that byte folded to `A..Z` or `#` (digits and
symbols are one section); 0 (a database older than the column) takes the title's first character.

Stock's own order is the title comparator `0x5e44d8`: digits first, then ASCII letters and CJK (by
pinyin), then other non-ASCII, kana and CJK punctuation, Hangul, then symbol classes. So a
symbol-led title sits after Z and `az_sections` folds that tail into the last section. The rail
cannot reorder the list. The Albums Title order does not have this problem: it uses our name keys
([albums](albums.md)). A name's key and initial are in [artists](artists.md) "Order and the album
Artist rule".

### Stock's own index (the evidence)

The stock Songs page draws a collapsed index from the image `search_icon.png` (16 x 400): `* A . . F .
. K . . P . . U . . Z #`, a letter every five with two dots between. It is destroyed in select mode.
Its touch handler (only for `sort_flag` 0) maps y - 80 in 12 px bands to all 28 letters
(`getsidebarbyoffset`), scrolls to that row and shows `view_letter`. So the shape is sparse picture,
dense touch map, as ours.

## The other lists

The stock app shows every song list in one page, `allmusic_page`, with the class as context. Ours does
the same.

| From | Call | Class | Title | When it cannot open |
|---|---|---|---|---|
| menu / Extras rows (`ACT_LIST`) | `songs_open_list(home)` (`SG_LISTS`): Favorites, Recently Added, Recently Played, Most Played, Hi-Res | `0xf00a`, `0xf009`, `0xf007`, `0xf008`, `0xf002` | the row's key | the tile's stock page |
| Playlists, Search, Home pins | `songs_open_playlist(id, name)` | `0xff13`, id in `classinfo[1]` | the name | the caller opens the stock songs page |
| Genres tap | `songs_open_genre(name, unknown)` | `0xff09`, name at `classinfo + 0x30d`, Unknown byte at `+0xc` | the genre | the stock tap's sequence |
| Cover Flow's Songs button and All albums card, the scoped Albums All Songs tile | `songs_open_artist(row, CLASS_ARTISTS)` | `0xff11`, the whole browsing record | the artist | the caller opens the stock album page |
| the same on a composer | `songs_open_artist(row, CLASS_COMPOSERS)` | `0xff14` | the composer | the same |

`songs_artist_list(artist, scope)` is the two stock queries without a page. `songs_play_artist(artist,
scope, SO_IN_ORDER / SO_SHUFFLE)` plays that list as this page's pills do.

- **The browsing record** is put back (`songs_classinfo`) before every query and `loadSongList`, because
  another page's query may have changed it: a playlist's id, a genre's name, or an artist's whole record.
- **Order**: the query's own (Recently Played newest first, Most Played by plays, a playlist in insertion
  order), with no sections or rail.
- **Most Played**: the grey line is `N plays · Artist` (N = `REC_TRACK` + 1), the count first so that a
  long artist is what is cut. Keys `%d play` / `%d plays`.
- **Read again when back in front**: Recently Played, Most Played and Favorites always (a play, Now
  Playing's star). Other lists only after Search or the picker, a rename, a sort change, or when another
  query replaced the stock list. Covers stay when the rows are the same.
- **Empty**: "No songs"; the library says "Update Library first".

### A genre's songs

Class `0xff09`. The stock row tap sets `classinfo[0]`, copies the genre name into `classinfo + 0x30d`
and the Unknown byte (`+0xc`, row id -1) and opens `allmusic_page`. `loadLocalClassList(0xff09)` reads
that record (`songs_genre_record` writes it). Delete and Add to Playlist pass `0xff09` through the
generic library path. There is **no Search**, as in stock.

With Split Genres on, a split name's list is `gs_fill` (`songs_open_genre_split`). Delete and Add pass
`0xf001`, and the rows are the play queue themselves (`so_play_own`; [artists](artists.md#split-genres)).
It has no stock fallback: the stock query on a split name finds nothing.

### An artist's songs and a composer's

This is the other view of Cover Flow's artist page. The Cover Flow button closes the list, so the covers
page under it is on top again. Back closes the list and the artist's covers page too.

The state is the whole 0x390 byte browsing record `CLASSINFO`. `songs_artist_list` builds it as the stock
artist page does: `loadAlbumList(0xf004, artist)` (the albums go to `*pdeq_showlist`, the All songs row
last, `REC_ID` -2), then `loadAlbumdetailList(0xff01, that row)` (class becomes `0xff11`). The page lists
it with `loadLocalClassList(0xff11)`. A row's grey line is its **album**. Delete and Add use `0xff11`
through the generic songtable path.

A **composer's** songs are class `0xff14`: `loadAlbumList(0xf005)` and `loadAlbumdetailList(0xff02, ...)`
build the record. The grey line stays the **artist**. `batch_add_file` sends every class it does not
name, `0xff14` included, to the generic path.

With Split Artists on, an artist's list comes from `as_fill` instead of the stock query
([artists](artists.md) "Split index").

## A playlist's header

A playlist (class `0xff13`) has a header in place of the large title: its **2 x 2 mosaic** (or a local
playlist's chosen cover, [plcover](plcover.md)) and its **name**, on up to two lines, then the pills and
rows. The song count is the footer only: there is no change time for an "Updated" line.

The mosaic is the Playlists page's: `grid_mosaic_keys` picks the first four distinct albums of the first
`PL_SCAN` 50 songs that have a cache file (a song's own key, else the library album's), and `grid_mosaic`
composes the tile ([playlists](playlists.md)). With no cover it is the placeholder. A tap on the header
does nothing outside Edit mode.

**An empty stock playlist** keeps its header and shows one **Add Songs** row, with no pills or footer. A
tap opens [Add Songs](#add-songs). A new playlist made on the Playlists page opens here.

### Edit mode

The card's Edit row on a stock playlist is select mode, plus:

- Play and Shuffle are gone, and the navbar's cancel is a check.
- A tap on the name opens the rename keyboard (`songs_rename`; [playlists](playlists.md) "Rename
  Playlist"). The name follows to the playlist's times, Home pin and cover. A name another playlist has
  is refused.
- A tap on the cover opens the [Cover page](plcover.md). The mosaic does not change until Edit ends.
- The bar has **Delete** and **+** (Add Songs). Delete removes the marked rows from this playlist after a
  confirm (`songs_remove_marked`), and Edit stays on.
- Edit is allowed on an empty playlist. Every action commits at once; there is no save or cancel.

Outside Edit, the row menu of a stock playlist has **Remove from Playlist** (`songs_remove`, no confirm).

### Add Songs

Edit's **+** and the Add Songs row turn the page into the library, titled "Add to <name>", with the
library's `sort_flag` order (the saved Z-A direction is not applied). Each row has a plus, or a check when
the song is already in the playlist. A song is its path and CUE span (`so_song_key`): a CUE image's tracks
share one path, and stock's duplicate check compares the times too.

A tap on a plus adds that song at once with the stock engine (`so_add_row`: the vector holds the row
alone, `batch_add_file(class, CLASS_PLAYLISTS, list, vector, id)`, which appends and skips duplicates). A
checked row does nothing, and a long press does nothing. The navbar's check goes back to the playlist,
with the new songs at the end.

### Reorder

Edit mode's rows have a grip ([lvgl](lvgl.md) "Select mode"). A drop on a new slot writes the new order
(`songs_reorder`, `so_reorder_rows`; [playlists](playlists.md) "Reorder"), and the marks move with their
rows. A write that did not run toasts "Can't reorder playlist" and changes nothing.

## The data

- **The stock list**: `loadLocalClassList(class)` into `*pdeq_showlist`; for the library (`0xf001`,
  `getAllMusic` in the order of `sort_flag`) it is what `allmusic_page_init` runs. **It is not copied**:
  the page reads title and artist from it as rows are drawn.
- **The next stock query replaces it** (another page's, Search's, Shuffle's). The page checks the list
  pointer, its size and its first record every tick while it is in front, and reads again. A tap on rows
  that are no longer the page's plays nothing.
- **Sort order**: `sort_flag` (0 alphabetical, 1 file name, 2 format, 3 newest first, 4 oldest first) is
  persisted by the stock sort row handler as `write_int_config(.., "SYSSET", "SORTSELECT")` into
  `/mnt/data/config.ini`; the page does the same two writes. It affects class `0xf001` only, which is why
  sections and the rail exist only in order 0.
- **Covers**: a song's key is `cc_album_key`. A song whose own key has no cache file takes the library
  album's (`cc_page_cover`). The [background build](covercache.md) makes missing covers for the songs
  within `SG_BUILD_N` 64 of the view.
- **The song count**: "25 songs" / "1 song" (keys `%d song` / `%d songs`; pl, ru, uk use a label form).
  No duration: the song table has none.

## Select mode: stock delete and add

Stock's multi-select **Add to Playlist** and **Delete** are called with a selection made on OUR page
(pins: `SONGS_PINS` in `tools/pod.py`).

- **The selection** is the global vector `*0xa08d00` (`SEL_VEC`), indexed by the row of
  `*pdeq_showlist`, 1 = selected, tied to no page. Our page keeps marks in its own bitset and fills the
  stock vector **at the moment of the action** (`select_recordinit(count)`, then `set_selectindex(i)` per
  marked row, once the list is checked to be the stock one).
- **A stock playlist's trash** is not the stock delete, which would take each song out of every playlist
  and offer to delete the file ([Edit mode](#edit-mode)). Every other list uses the stock delete.
- **Delete** (`so_delete`): nothing selected shows `msg_delsongfailed`; else `confirminfo_dialog` (kind 3,
  a checkbox "also delete the file"; returns 0xa library only, 0x14 with the file); then
  `batch_delete_file(class, *pdeq_showlist, vector, 0, delete_file)`: per marked row
  `deleteMusicFromMusicDb`, and `remove_file` when flagged; the "library changed" flag is set; then
  `msg_delsongsuccess` ([addresses](addresses.md) "Deleting by class"). Favorites lose the song from
  `myfav`, Most Played from `oftenplay`, Recently Played from `recentplay`, Hi-Res and Recently Added from
  the library. It touches no widget and does not remove rows from the deque, so the page reads again. It
  runs on the UI thread (a database open per song and `sync`), so a big multi-delete blocks, as in stock.
- **Add to Playlist** (`so_add`): our own picker ([picker](picker.md)) with `PICKER_ADD | class`; where
  ours cannot open, the stock picker with the stock vector filled. `batch_add_file` takes the generic path
  for the library class (rows of type 8; duplicates skipped; it writes new ids into the source records in
  place). The picker sets the browsing class to `0xf00b` and never puts it back, so the page saves
  `nagvation_title`, and on return restores it, sets the class back, ends select mode and reads the list
  again. The Favorites path of the stock dialog is not offered.

## Recently Added dates (`patch/filetime.c`, payload hook 19)

Recently Added orders by `songtable.time_create`, which the library scan takes from stock's
`toolsGetFileCreateTime` (`0x5e85d4`). Stock returns `st_ctime` (the creation time on FAT) but
`st_atime` when the filesystem byte `0xa0f3ec` says exFAT or NTFS, where `stat` has no creation
time. Reads move the access time, so on an exFAT card a rescan dated the whole library to the update
day.

- `ft_created` replaces the function's prologue. It calls `statx(AT_FDCWD, path, 0, STATX_BTIME)`
  through the o32 syscall (4366; demo imports no `statx`) and returns `stx_btime.tv_sec`, which reads
  never move. A copy gets the time of the copy on Windows and Linux; a Mac keeps the file's date.
- Stock's function runs (through `stock_file_created_trampoline`) for a null path, with
  `/mnt/mmc/m1plus-off`, when the call fails, when the mask lacks `STATX_BTIME`, or when the stamp is
  0. FAT32 is unchanged in effect. Cost: one `access` and one `statx` per file, 256 bytes of stack.
- Existing dates change only after a rescan: Update Library rebuilds the table, so the first full
  update re-dates the library by creation stamp.

## A library source

`songs_open_src(src, which, title)` (`LS_SONGS`, `LS_FAVORITES`, `LS_DOWNLOADED`; `patch/libsrc.h`) opens
this page on a non-stock source, and `songs_open_src_in` on one of its playlists' tracks or artists' songs.
[lvgl](lvgl.md) "A server's lists" has what source pages share.

- The class is `0xf001` with the source set, so the sort card, `*pdeq_showlist`, delete and add do not
  apply. There is no Select button; a source playlist's "..." card has **Download Playlist** once its tracks
  are loaded. Search needs `LS_CAP_SEARCH` and is not on a playlist's or an artist's songs.
- The source's Songs list has sections and the rail when `src->complete` is NULL or 1. A paged list has
  neither, and no song count while it grows.
- `LS_DOWNLOADED` with `dl_rows`: rows still to download form a "Downloading" section with a Clear text
  button above "Downloaded" ([subsonic](subsonic.md) "Downloads").
- A source playlist gets the playlist header. A source artist's All Songs has the album as the grey line.
- `src` NULL or `&lib_stock` is `songs_open()` (Songs), `songs_open_list(HOME_FAV)` (Favorites), -1
  (Downloaded).
