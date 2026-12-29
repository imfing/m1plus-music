# Albums

**Sources:** `patch/lvalbums.c` (the page), `patch/lvlists.c` (covers), `patch/albums.c` (openers, artist photo
rules), `patch/covercache.c` (lists and orders), `patch/azlist.c` (sections and rail), `patch/grid.h` (wall sizes).

The library's albums, and one artist's or composer's, as a list or a cover grid.

LVGL draws the page ([lists](lvgl-lists.md#lists)). A tap on an album opens the [album page](album-page.md) over
it, and Back returns to the same place. If LVGL cannot open the page, `albums_open` opens stock Albums; a
server's list (`albums_open_src`) has no stock page and opens nothing. No hook. The library's page and an
artist's each keep their own state, so one opens over the other, as can a second artist over the first. A change
of shape keeps the top album, a change of order goes to the top. No landscape.

**"Unknown Album" row.** Stock `getAllAlbum` appends a last row (`REC_ID` -1, "Unknown Album" / "Unknown Artist")
to every non-empty list, whether or not a track lacks an album tag. The library list (`cc_albums`, so everything
built on it, including the Pod) keeps it only when a query finds such a track (`cc_drop_unknown_album`, through
the hooked `toolsQueryDbTable`, so the Library filter applies). A failed query or an unpinned libcstl
(`cstl_pop_back`, [queue](queue.md) "Clear") keeps the row. An artist's or composer's list never has it (stock
adds only its "All songs" row).

## Scoped to an artist

A tap on an [Artists](artists.md) row (`albums_open_artist`) opens this page on that artist's or composer's
albums. When it cannot open, the caller opens Cover Flow on the artist.

- Albums come from `coverflow_artist_albums` (`loadAlbumList(0xf004 / 0xf005, artist)`), shared with Cover
  Flow's artist page. Each album takes the cache key of the library album of the same name, so both pages show
  the same files.
- **"All songs" item.** Stock's trailing row (id -2, `local_allsong`) stays last with two albums or more and is
  dropped with one. It has no cover, and opens the Songs page on the artist's songs (`songs_open_artist`,
  [songs](songs.md)).
- An album tap opens the album of class `0xff01` (composer: `0xff02`).
- The Cover Flow button opens Cover Flow on the same artist (`coverflow_reopen`).
- **Play** and **Shuffle**: every song of the artist, in order or in stock Shuffle mode from a random song
  (`songs_play_artist_to`).
- The second line of an album is its **year**: the earliest year tag among this artist's songs on it
  (`cc_album_years`), which can differ from the library-wide year of the Year order. None: no line.
- An empty list says "No albums".

### Artist header

The head has the artist's name and the pills; the library page has the large title "Albums".

- A round photo shows over the name when the cache has one, the artist's own or the lead artist's
  ([artist photos](artist-photos.md#showing-the-photos)). Without one (or if it does not decode) there is no
  circle and no placeholder. A composer's page never has one.
- A server's artist page asks `src->cover` for the artist record; the circle appears when the picture arrives.

## Long press and swipe

A held local album opens the album sheet: Play, Shuffle | Pin Album, Add to Playlist | Play Next, Play After
([pins](pins.md)). In list mode a swipe is Play Next or Add to Playlist ([lists](lvgl-lists.md#lists)). Both
work on the library's and an artist's page. A server's albums, "Unknown Album" and All songs have neither.

## Views and state

`patch/lvalbums.h` (`lva_t`, `lva_*`) has the list or grid, the order, the sections and the card's rows of a list
of albums. This page and the albums view of [songs](songs.md#albums-and-songs) each keep one, with their own
settings files.

The views are list, grid of 2 and walls of 3 or 4 covers a row (covers only; a cover without a picture shows
the album's title on the placeholder). The navbar is Back, Cover Flow (not on a server's page), "...", Now
Playing. Empty: "Update Library first"; a server's page shows its state
([lvgl](lvgl-lists.md#a-servers-lists)).

Files in `/mnt/data/m1plus/` ([settings](settings.md)):

| File | Content |
|---|---|
| `albums-view` | `0` list, `1` grid; anything else is `ALBUMS_DEFAULT_GRID` |
| `albums-cols` | `3` / `4` the wall, anything else 2; written only by the ticked Grid row, so the list keeps the size |
| `albums-sort` | `0` Title, `1` Artist, `2` Recently Added, `3` Year, `a`..`d` the same reversed; else Artist |

`cc_sort_mode` moves the old `album-order` file into `albums-sort` once and deletes it.

## A-Z list (list mode, Title order)

The rules of the Songs page ([songs](songs.md#the-a-z-rail)), on the library's page only. Sections are the
initial of the title by the name order (`cc_name_initial`, [artists](artists.md) "Order and the album Artist
rule"); "#" holds digit and symbol titles. The rail needs two sections. The other orders, the grid and an
artist's albums have no letter sections.

## Year

On the library's page only, with years in place of letters (`az_year_sections`). Albums with no year (and
"Unknown Album") form one last section headed "Unknown".

- **Year list:** a section per year, newest first (reversed: oldest first). The rail has an entry per decade,
  and per century before 1900, up to `SG_RAIL_ITEMS` (20); the Unknown section has none. Under two entries
  there is no rail. More than `SG_MAX_SEC` (128) years, or no memory, gives a plain list.
- **Year grid:** headers are **by decade** (`az_year_key`; by century before 1900), because one album a year
  must not put a header over every half-empty row. A section starts a grid row. No rail. Section Headers off or
  no memory leaves the plain grid.

## Album order and initial selection

The "..." card ([menus](lvgl-lists.md#menus)) has **Search Albums** (`SEARCH_ALBUMS`, [search](search.md); on a
server's page only with `LS_CAP_SEARCH`), **Grid** / **List** and the sort rows. A tap on the ticked Grid row is
the next size (2, 3, 4, 2). A sort row saves `albums-sort` atomically (a failed save changes nothing) and goes
to the top; a tap on the ticked row reverses it. Title and Artist start A-Z, Recently Added and Year newest
first. Cover Flow's card saves the same file.

`cc_album_order_mode` orders stock row numbers; the stock deque is unchanged. This page, Cover Flow and Home's
cover scan use the same order.

- **Title**: our name rule (`cc_name_keys` / `cc_key_cmp`, [artists](artists.md)). Stock's title comparator
  puts symbol-led titles after Z and kana after Latin, which no section labelling can show.
- **Artist**: the album row's artist, then title.
- **Recently Added**: each album's newest song (`time_create`, which a rescan rewrites,
  [recent-albums](recent-albums.md)). **Year**: the earliest year tag (1000..2999, `songtable.year`, the file's
  tag) among its tracks. A server's albums carry their own.
- "Unknown Album", All songs, and albums with no year or no song stay last in either direction.

**Scoped artist page.** It shares `albums-sort`, so a sort row here changes the library page too, and the
artist-scoped Cover Flow reads the same order. It has no Search row and no Artist sort: a saved Artist order
shows and ticks as Title (`cc_scoped_sort`). A local artist in the library (`albums_can_find`; not Unknown
Artist, a composer or a server's) also has **Find Artist Photo** ([onlineart](onlineart.md) "Artist photos";
a picked photo shows on return) and **Pin Artist** / **Unpin Artist** ([pins](pins.md)).

The page opens at the top. Cover Flow picks its first album itself ([coverflow](coverflow.md)).

## Covers and cache building

Covers come from the shared [cover cache](covercache.md). A missing or empty file shows the placeholder; a
`.bad` marker also keeps the album out of the missing set. The page builds missing covers nearest the view
first. Only one owner has the worker at a time, so the page stops its build before an album opens, before Cover
Flow and on an order change. A refused timer or thread, a busy worker or too little free space leaves
placeholders. A server's page builds nothing.

## Artist photo re-check

The head is chosen at open from the cache. Once the page's own cover build is over, it asks the worker to check
this artist again (`albums_recheck`, [artist photos](artist-photos.md#re-check-on-open)) and updates the head in
place when the photo appeared, went or changed (`ap_epoch`).

## Returning to the page

The list is read again each time the page is in front, so songs deleted on an album page remove that album and
an item never opens a stale row. The same albums in the same order keep their covers. A failed read of the
library list keeps the page. A server's page reloads by its `gen` count ([lvgl](lvgl-lists.md#a-servers-lists)).
