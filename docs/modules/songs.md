# Songs

**Sources:** `patch/songs.c` / `songs.h` (lists, order, play, playlist edits, openers), `patch/lvsongs.c` (the
page), `patch/songops.c`, `patch/azlist.c` (sections and rail), `patch/filetime.c`, `SG_*` / `PH_*` in
`patch/offsets.inc`.

The library's songs and every other song list: Favorites, Recently Added, Recently Played, Most Played, Hi-Res,
a playlist's, a genre's, an artist's or composer's songs.

LVGL draws it ([lists](lvgl-lists.md#lists)). No hook. The menu's kill-switch check keeps it closed while
disabled. When LVGL cannot open a local list, Shanling's stock page opens; a server's list opens nothing.

## What the user sees

- **Navbar**: Back, Now Playing, and "..." on the library, a playlist and the lists with [two views](#albums-and-songs); other lists have a
  **Select** button instead. An artist's or composer's songs also have a Cover Flow button. A server's list has a
  Search button where it can search.
- **Search**: pulling down from the top of a non-empty playlist (or of TIDAL's and Subsonic's Songs/Tracks and downloaded songs) opens in-list search with the embedded
  keyboard (`search_filter_*`, [search](search.md)), filtering live by title, artist, album and Pinyin initials.
  Other lists that can search (not a genre's or artist's songs), and Songs' "..." card, open [search](search.md)
  (or stock `search_page` if that fails).
- **Content**: large title (a playlist has [its header](#a-playlists-header)), Play and Shuffle pills, songs,
  and a footer: song count, plus total duration on playlists once every track's length is known
  ([album length](album-page.md#album-length) for local playlists, `src->seconds` for a server's; hidden while
  measuring or when a track is missing or unreadable). A favourite has a star ([favset](favset.md)), except in
  Favorites.
- A row's "..." and a long press open the [row menu](rowmenu.md). Rows of local lists also swipe. A tap or a
  pill opens Now Playing over the list.
- **Playing**: a tap plays the list shown from that row and keeps the play mode. **Play** starts at the first
  song in an in-order mode. **Shuffle** on the library is [Shuffle Songs](shuffle.md); on other lists it is
  Shuffle mode from a random song.
- No landscape. Add Songs does not slide in as a page of its own.

### The "..." card

| List | Rows |
|---|---|
| Songs (library) | Search, Select, Title, File Name, Format, Recently Added |
| a genre, Hi-Res: songs view | Albums, Songs \| Title, Artist, Album \| Select |
| a genre, Hi-Res: albums view | Albums, Songs \| Grid, List \| Title, Artist, Recently Added, Year |
| Recently Added | the same without the order rows |
| a stock playlist | Edit, Clean Up \| Sort \| Pin / Unpin Playlist, Add to Playlist \| Play Next, Play After ([playlists](playlists.md); Sort and the last three only when non-empty) |

**Sort** (library) sets `sort_flag` 0..3 as the stock sort dialog does. A tap on the ticked row reverses
it: Recently Added flips `sort_flag` 3 and 4; the others flip A-Z / Z-A, saved first in `songs-sort-rev`
(`a` Z-A, else A-Z; ignored while `sort_flag` is 3 or 4; a failed save changes nothing). `sort_flag` stays 0..4,
so stock and `config.ini` stay consistent.

**Z-A is the stock list reversed in place** (`songs_reverse`), so rows, Select, Delete, Add and the row menu use
the order shown. The play queue comes from `loadSongList` in stock order, so `so_play_dir` reverses it the same
way. With [Use Sort Tags](sorttags.md) on, Title order sorts the stock list in place (`songs_sort`, using our name order
from [artists](artists.md), ignoring a leading "The"), plays as shown (`songs_list_t.own`), and takes its section
letters from `songs_title_rank`. After a restart the memory-playback record resumes in stock order.

### Albums and Songs

A genre, Hi-Res and Recently Added (`lsg_view_file`) show their songs or their albums. The rows under the view in
the card belong to that view alone. Recently Added's own rules: [recent-albums](recent-albums.md). TIDAL's and
Subsonic's Downloads have both views too: their albums are the source's, not the library's, and their songs have two
orders more, Release Date and Recently Added (their default). Their orders are behind the card's **Sort**: the card has
no room for them.

- **Songs view** (default): `songs_sort` orders a genre and Hi-Res in place in the stock list, so Select, Delete
  and Add to Playlist use the order shown.
  - Title is the name order of the lists ([artists](artists.md) "Order and the album Artist rule"). Artist is
    artist, then album, so an album by several artists is split. Album keeps it whole. Within an album both follow
    disc and track, and Z-A turns only the artists or the albums round. A song without the name comes last.
  - The sorted list is the play queue itself (`songs_list_t.own`, `so_play_own`; class All Songs).
  - Without memory the stock order shows: a genre's songs unsorted, Hi-Res by title.
- **Albums view**: the albums that hold at least one song of the list, with no pills and no count. They are rows
  of the library's album list (`as_album_rows`), so an album's page has all its songs. A song with no album is in
  the songs view only.
  - Layout, orders, headings and rail are the [Albums](albums.md#views-and-state) page's. The order shown is also a
    genre's and Hi-Res's Continue Playing order ([nextalbum](nextalbum.md)).
  - In front again it is read again when the database was written (`playlists_sig`): a song can leave the list
    while its album stays in the library. A failed read of the library keeps the old albums. An empty view is read
    again each time, as it may have been short of memory.
  - Only the view shown is in memory.
- **Remembered** in `genre-view` (one for every genre), `hi-res-view`, `recently-added-view`,
  `tidal-downloads-view` and `subsonic-downloads-view` (`lsg_view_read`)
  as five characters: `0` Songs or `1` Albums; `g` grid or `l` list; the columns `2`..`4`; the albums' order as in
  `albums-sort`; the songs' order `0` Title, `1` Artist, `2` Album, in Downloads also `3` Release
  Date and `4` Recently Added, reversed from `a`. A missing or unknown
  character is its default. A failed save changes no order.

### Select

The card's row or the navbar button ([select mode](lvgl-lists.md#select-mode), [selmode](selmode.md)). The bar
has **Add to Playlist** and **Delete**. A playlist has [Edit mode](#edit-mode) instead. The album page's Select
opens this page on the album's tracks, and it closes with the mode.

## The A-Z rail

The library in Title order only. Settings > Library > **Index Rail** and **Section Headers** (both default on,
read when a page opens, `az_prefs`; [settings](settings.md)).

### Sections

`az_sections` is the shared labelling ("#", A..Z) that never goes backwards and puts the most rows under their
own letter. A stray stays in the section around it and cannot open one early (a 'Y' title between C and D does
not swallow D..X). The list keeps its order (the play queue), and no memory means a plain list. Z-A mirrors the
ranks, `#` last.

### The Initial

Stock's section letter is `songtable` column 15 (`stSongInfo + 0x54`, `REC_INITIAL`), computed at scan time from
the title through `utf8_to_pinyin`: digit `'*'`, letter its upper case, else `'#'`. The page folds it to `A..Z`
or `#`; 0 (a database older than the column) takes the title's first character.

Stock's order is the title comparator `0x5e44d8`: digits, then ASCII letters and CJK (by pinyin), then other
non-ASCII, kana and CJK punctuation, Hangul, then symbols. So a symbol-led title sits after Z and `az_sections`
folds that tail into the last section; the rail cannot reorder the list. Stock's own index maps touches by
`getsidebarbyoffset` and applies to `sort_flag` 0 only.

## The other lists

Stock shows every song list in `allmusic_page`, with the class as context. Ours does the same.

| Opener | List | Class |
|---|---|---|
| `songs_open_list` (menu / Extras rows, `SG_LISTS`) | Favorites, Recently Added, Recently Played, Most Played, Hi-Res | `0xf00a`, `0xf009`, `0xf007`, `0xf008`, `0xf002` |
| `songs_open_playlist` | a playlist (id in `classinfo[1]`) | `0xff13` |
| `songs_open_genre` | a genre | `0xff09` |
| `songs_open_artist` | an artist's / composer's songs | `0xff11` / `0xff14` |

- **The browsing record** (`CLASSINFO`, 0x390 bytes) is put back (`songs_classinfo`) before every query and
  `loadSongList`, because another page's query may have changed it.
- **Order** is the query's own (Recently Played newest first, Most Played by plays, a playlist in insertion
  order by default), except a genre's and Hi-Res's ([Albums and Songs](#albums-and-songs)). A playlist's **Sort**
  sub-card offers Playlist Order (tap again to reverse), Title, Artist, Album and Release Date (`songs_sort`,
  `songs_sort_playlist`, `SONGS_BY_YEAR`; local playlists read real disc numbers from `songtable` since
  `playlist.cd_num` holds the playlist id; in-memory view order, played as shown, without altering the header
  mosaic; Edit temporarily restores Playlist Order for drag-to-reorder). No sections or rail.
- **Most Played**: the grey line is `N plays · Artist` (N = `REC_TRACK` + 1), count first so a long artist is
  what is cut.
- **Read again when back in front**: Recently Played, Most Played, Favorites and playlists check `lib_db_sig`
  (plus `fs_epoch` for Favorites) and skip re-querying and re-sorting when unchanged; others only after Search
  or the picker, a rename, a sort change, or when another query replaced the stock list.
- **Empty**: "No songs"; the library says "Update Library first".

### A genre's songs

The stock row tap copies the genre name into `classinfo + 0x30d` and the Unknown byte to `+0xc` (row id -1);
`loadLocalClassList(0xff09)` reads that record (`songs_genre_record`). Delete and Add pass `0xff09` through the
generic library path. There is **no Search**, as in stock. A split genre is [Split Genres](artist-split.md#split-genres):
it has no stock fallback, as the stock query on a split name finds nothing.

### An artist's songs and a composer's

This is the other view of Cover Flow's artist page: the Cover Flow button closes the list so the covers under it
are on top; Back closes both. `songs_artist_list` builds the browsing record as the stock artist page does
(`loadAlbumList(0xf004 / 0xf005)`, then `loadAlbumdetailList(0xff01 / 0xff02, All songs row)`). An artist's grey
line is the **album**, a composer's the **artist**. `batch_add_file` sends every class it does not name,
`0xff14` included, to the generic path. With [Split Artists](artist-split.md#split-index) on, the songs come from
`as_fill`.

## A playlist's header

A 2 x 2 mosaic ([playlists](playlists.md); or a local playlist's chosen cover, [plcover](plcover.md)) and the
name on up to two lines replace the large title. A tap on it does nothing outside Edit mode.

**An empty stock playlist** shows one **Add Songs** row, with no pills or footer. A new playlist made on the
Playlists page opens here.

### Edit mode

The card's Edit row on a stock playlist is select mode, plus:

- Play and Shuffle are gone, and the navbar's cancel is a check.
- A tap on the name renames it (`songs_rename`; [playlists](playlists.md) "Rename Playlist"). The name follows to
  the playlist's times, Home pin and cover; a name another playlist has is refused.
- A tap on the cover opens the [Cover page](plcover.md). The mosaic does not change until Edit ends.
- The bar has **Delete** and **+** (Add Songs). Delete removes the marked rows from this playlist after a
  confirm (`songs_remove_marked`).
- Edit is allowed on an empty playlist. Every action commits at once; there is no save or cancel.

Outside Edit, the row menu of a stock playlist has **Remove from Playlist** (`songs_remove`, no confirm).

### Add Songs

The page turns into the library, titled "Add to <name>", in `sort_flag` order (the saved Z-A is not applied).
Each row has a plus, or a check when already in the playlist. A song is its path and CUE span (`so_song_key`):
a CUE image's tracks share one path, and stock's duplicate check compares the times too. A plus adds at once
with stock's `batch_add_file` (`so_add_row`; appends, skips duplicates). A checked row and a long press do
nothing.

### Reorder

Edit mode's rows have a grip. A drop on a new slot writes the order (`songs_reorder`,
[playlists](playlists.md) "Reorder"), and marks move with their rows. A write that did not run toasts "Can't
reorder playlist" and changes nothing.

## The data

- **The stock list**: `loadLocalClassList(class)` into `*pdeq_showlist`, **not copied**: the page reads title
  and artist from it as rows are drawn.
- **The next stock query replaces it** (another page's, Search's, Shuffle's). The page checks the list pointer,
  size and first record every tick while in front and reads again. A tap on rows that are no longer the page's
  plays nothing.
- **Sort order**: `sort_flag` (0 title, 1 file name, 2 format, 3 newest, 4 oldest), persisted as stock does
  (`SYSSET` / `SORTSELECT` in `/mnt/data/config.ini`). It affects class `0xf001` only.
- **Covers**: a song's key is `cc_album_key`; with no file under it, the library album's (`cc_page_cover`). The
  [background build](covercache.md) makes missing covers for songs near the view.

## Select mode: stock delete and add

Stock's multi-select **Add to Playlist** and **Delete** run on a selection made on our page (`SONGS_PINS`).

- **The selection** is the global vector `*0xa08d00` (`SEL_VEC`), indexed by row of `*pdeq_showlist`, tied to no
  page. We keep marks in our own bitset and fill the vector **at the moment of the action**
  (`select_recordinit`, `set_selectindex`), after checking the list is still the stock one.
- **A stock playlist's trash** is not the stock delete, which would take each song out of every playlist and
  offer to delete the file ([Edit mode](#edit-mode)). Every other list uses the stock delete.
- **Delete** (`so_delete`): `confirminfo_dialog` kind 3 with "also delete the file" (returns 0xa library only,
  0x14 with the file), then `batch_delete_file(class, ...)` ([addresses](addresses.md) "Deleting by class"):
  Favorites lose the song from `myfav`, Most Played from `oftenplay`, Recently Played from `recentplay`, Hi-Res
  and Recently Added from the library. It does not remove rows from the deque, so the page reads again. It runs
  on the UI thread (a database open per song and `sync`), so a big delete blocks, as in stock.
- **Add to Playlist** (`so_add`): our [picker](picker.md) with `PICKER_ADD | class`, else the stock picker.
  `batch_add_file` writes new ids into the source records in place. The picker sets the browsing class to
  `0xf00b` and never puts it back, so the page saves `nagvation_title` and restores both on return. The stock
  dialog's Favorites path is not offered.

## A library source

`songs_open_src` / `songs_open_src_in` (`patch/libsrc.h`) open this page on a server's songs, favorites,
downloads, or a playlist's or artist's tracks ([server lists](lvgl-lists.md#a-servers-lists)). The class is
`0xf001` with the source set, so the stock sort card, `*pdeq_showlist`, delete and add do not apply, and there is no
Select. Both TIDAL's Tracks and Subsonic's Songs offer **Search** and persisted order (**Recently Added**, **Title**,
**Artist**, **Album**; `tidal-tracks-sort` / `subsonic-songs-sort`) in their "..." card and pull-down filtering.
A source playlist's "..." card has **Download** once loaded. Sections and the rail show only
when `src->complete` is NULL or 1 (and in Title order for Songs/Tracks); a growing paged list has no song count either. Subsonic Downloads' rows still to
download form a "Downloading" section with a Clear button ([subsonic-downloads](subsonic-downloads.md)). A source artist's
All Songs has the album as the grey line. Server `LVL_TITLE` lists open with the title folded into the navbar.
