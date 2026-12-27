# Albums

**Sources:** `patch/lvalbums.c` (the page), `patch/lvlists.c` (covers), `patch/albums.c` (openers, artist
photo rules), `patch/covercache.c` (lists and orders), `patch/azlist.c` (sections and rail),
`patch/grid.h` (wall sizes), `patch/viewsort.c` and `tools/pod_ui.py` `view_sort_card` (the AWTK "..."
card of other pages).

Albums opens a grid or list in the last selected mode. LVGL draws it ([lvgl](lvgl.md#albums),
[lists](lvgl.md#lists)). A tap on an album opens the [album page](album-page.md) over it, and Back
returns to the same place. If LVGL cannot open the page, `albums_open` opens stock Albums. A server's
list (`albums_open_src`) has no stock page and opens nothing. No hook.

**"Unknown Album" row.** Stock `getAllAlbum` appends a last row (`REC_ID` -1, "Unknown Album" /
"Unknown Artist") to every non-empty list, whether or not a track lacks an album tag. The library
list (`cc_albums`, so Albums, Cover Flow, Home, Daily Mix and the rest, and the Pod's Albums rows
and cover pane) keeps it only when one query finds such a track:
`select * from songtable where album is null or album = '' limit 1`, run through the hooked
`toolsQueryDbTable` (the Library filter applies) by `cc_drop_unknown_album`. Otherwise the row is
popped with libcstl's `deque_pop_back` (`cstl_pop_back`, [queue](queue.md) "Clear"). A failed query
or an unpinned libcstl keeps the row. An artist's or composer's list never has the row (stock adds
only its "All songs" row).

## Scoped to an artist

A tap on a row of the Artists page (`albums_open_artist(list, row, scope)`) opens the same kind of page
on that artist's or composer's albums. It opens over the library's Albums page too, and each keeps its
own state. When it cannot open (-1), the caller opens Cover Flow on the artist.

- The page holds a copy of the artist's row, and the album list and cache keys from
  `coverflow_artist_albums` (`loadAlbumList(0xf004 / 0xf005, artist)`; each album is keyed like the
  library album of the same name; the case-insensitive index from 24 albums is shared with Cover
  Flow's scoped page, [artists](artists.md)).
- **"All songs" item.** The stock trailing "All songs" row (id -2) stays last with two albums or more,
  and is dropped with one. It has the placeholder (no cache file, never scanned or built) and the title
  `local_allsong`. A tap opens the Songs page on every song of the artist
  (`songs_open_artist(row, scope)`; a composer's on class `0xff14`, [songs](songs.md)).
- An album tap opens the artist's album: class `0xff01`, or `0xff02` for a composer.
- The Cover Flow button opens Cover Flow scoped to the same artist (`coverflow_reopen`), closing a Cover
  Flow page already in the stack first. The mode file is shared with Home > Albums, a switch writes it,
  and Cover Flow is never stored.
- The cache scan uses the scoped keys and skips the All songs row.
- The title is the artist's name. An empty list says "No albums".
- **Play** and **Shuffle** pills: Play is every song of the artist in order, Shuffle the same list in
  stock Shuffle mode from a random song (`songs_play_artist_to`, `patch/songs.c`: the two stock queries
  of `songs_open_artist`, then `so_play`). A composer's page plays class `0xff14`. A server's artist
  plays the All Songs record's songs.
- The second line of each album is its **year**. `songs_artist_list` reads the artist's songs once and
  `cc_album_years` takes the earliest year tag among each album's songs. An album with no year has no
  second line. An album shared with other artists takes the earliest year among this artist's tracks,
  which can differ from the library-wide year of the Year order.

### Artist header

An artist's or composer's page has a head with the name and the pills; the library page has the large
title "Albums".

- An artist's page shows a round photo (`AL_PHOTO_D` 88 px) over the name when the cache has one: the
  artist's -168 photo, or the lead artist's (`ap_lookup`, [artists](artists.md) "Artist photos"). A
  portrait file is cut from its top third (`cc_decode` box 2), then made a circle (`ap_circle`).
- Without a photo, or with one that does not decode, the head has no circle and no placeholder. A
  composer's page never has one.
- A server's artist page asks `src->cover` for the artist record (key 0). The circle appears when the
  picture arrives. There is no cache worker re-check.

## Long press and swipe

A held local album opens the album sheet: Play, Shuffle | Pin Album, Add to Playlist | Play Next, Play
After ([pins](pins.md)). In list mode a swipe is Play Next or Add to Playlist
([lvgl](lvgl.md#lists)). Both work on the library's and an artist's page. A server's albums, "Unknown
Album" and All songs have neither.

## Layout and state

| Element | Contract |
|---|---|
| Views | list, grid of 2, walls of 3 and 4 covers a row |
| Navbar | Back, Cover Flow, "...", Now Playing. A server's page has no Cover Flow |
| Empty | "Update Library first" on the library page, "No albums" on an artist's; a server's page shows its state ([lvgl](lvgl.md#a-servers-lists)) |
| Mode files | `/mnt/data/m1plus/albums-view`: `0` list, `1` grid; anything else is `ALBUMS_DEFAULT_GRID`. `/mnt/data/m1plus/albums-cols`: the grid's covers a row, `3` / `4` the wall, anything else 2; written only by the ticked Grid row, so the list keeps the size |
| Order file | `/mnt/data/m1plus/albums-sort`: one character, `0` Title, `1` Artist, `2` Recently Added, `3` Year, or `a`..`d` for the same reversed; missing or anything else is Artist, not reversed. The retired `album-order` file is moved into it once and deleted by `cc_sort_mode` ([settings](settings.md)) |

**Wall (3 and 4 a row).** Covers only, with no album or artist text. The side and gap come from
`GRID_WALL_*` (`patch/offsets.inc`): 94 px with a 6 px gap, or 71 px with 4 px. A cover without a
picture shows the album's title on the placeholder.

## A-Z list (list mode, Title order)

The same rules as the Songs page ([songs](songs.md) "The A-Z rail", `patch/azlist.c`), on the Albums
page, not an artist's.

- Sections are the initial of the title by the name order ("The " and leading punctuation skipped):
  `cc_name_initial`, CJK by pinyin initial, kana by Hepburn initial. "#" first holds digit and symbol
  titles; Z-A mirrors. A stray stays in the section around it.
- The rail needs two sections or more.
- The Artist and Recently Added orders, the grid and an artist's albums are plain lists.
- **Index Rail** and **Section Headers** (Settings > Library) are read at open (`az_prefs`).

## Year

On the library's Albums page. An artist's page and a server's have no year sections.

**Year list** (list mode): years in place of letters (`az_year_sections`).

- One scan gives the order and the years: `cc_album_order_years` also hands back the earliest year tag
  1000..2999 of each album (0 none).
- A section is a run of equal years, newest first (reversed: oldest first). Albums with no year (and
  "Unknown Album", when kept) form one last section headed "Unknown"; no such albums, no section.
- The rail has an entry per decade that has albums, labelled by its first year ("2020", "2010", ...),
  and one per century before 1900; an entry jumps to the first section of its decade. The Unknown
  section has none. With fewer than two entries there is no rail (headers stay).
- At most `SG_RAIL_ITEMS` 20 entries; surplus oldest centuries belong to the last one. More than
  `SG_MAX_SEC` 128 distinct years, or no memory, gives a plain list.

### Year grid (grid mode)

Headers are **by decade, not by year**: one album per year must not put a header over every half-empty
row.

- A section is a run of equal `az_year_key` values (a decade from 1900, a century before: "2020s" ..
  "1900s", "1800s" ..; no year is "Unknown", last) and starts a grid row of its own.
- It applies to 2, 3 and 4 covers a row. There is no rail.
- Section Headers off, the other orders or no memory leave the plain grid.

## View sort card

**This page's card** ([lvgl](lvgl.md#menus)):

1. **Search Albums**: `search_open_in(SEARCH_ALBUMS)` ([search](search.md)), the library search if that
   will not open. A server's page has the row only with `LS_CAP_SEARCH`.
2. **Grid**, **List**, a tick on the current view. While the grid is shown the Grid row has a second line,
   "2 Columns" / "3 Columns" / "4 Columns" (`%d Columns`). **A tap on the ticked Grid row is the next
   size**, 2, 3, 4, 2. A switch keeps the top album and writes the choice with `home_write_atomic`.
3. **Sort**: Title, Artist, Recently Added, Year, a tick on the current one with its direction line
   (A-Z / Z-A, or Newest First / Oldest First).

**Order and direction.** A sort row saves `albums-sort` (`cc_sort_mode_set(mode, rev)`, atomic; a failed
save changes nothing), sorts again and goes to the top. A row not ticked starts in the order's default
direction; **tapping the ticked row reverses it**. Defaults: Title and Artist A-Z, Recently Added and
Year newest first. Cover Flow's card saves the same file, and this page reads it when in front again.

`cc_album_order_mode` (`patch/covercache.c`) builds `order[]`, an array of stock row numbers, by
`cc_heapsort`; the stock deque is unchanged. This page, Cover Flow and Home's cover scan use the same
order.

- **Title**: an explicit order over album titles by the name rule (`cc_name_keys` / `cc_key_cmp`: white
  space and "The " dropped, CJK by initial, kana as romaji, accented Latin by base letter, digit runs by value,
  symbols and scripts with no initial first under "#"; ties keep the stock position; with no memory for
  the keys, the stock list, backwards for Z-A). Stock's own title comparator puts symbol-led titles after
  Z and kana after Latin, which no section labelling can show.
- **Artist**: the album row's artist, then title, each by the name order ([artists](artists.md) "Order
  and the album Artist rule").
- **Recently Added** ranks each album by its newest song (`time_create`), **Year** by the earliest year
  tag (1000..2999) among its tracks, newest first, albums with no year last. Both read the library song
  list once (`loadLocalClassList(0xf001)` under `sort_flag` 3; the flag and browsing class are put back).
  A song with no album is ignored. A server's albums carry their own year and creation time
  (`cc_album_order_src`).
- Reversed, the key comparison flips. "Unknown Album" (-1), the scoped All Songs row (-2), albums with no
  year and albums with no song stay last in either direction. Recently Added and Year depend on
  `time_create`, which a rescan rewrites ([recent-albums](recent-albums.md)).
- `songtable.year` is the file's tag (`taglib_tag_year`); an untagged album sorts last.

**Scoped artist page.** One shared order (`albums-sort`, direction included); the All Songs row stays
last. There is no Search Albums row (it searches every album) and no Artist row.

| Page | Card |
|---|---|
| a library artist (`albums_can_find`: not Unknown Artist; not a composer or a server's) | Find Artist Photo, Pin Artist / Unpin Artist ([pins](pins.md)), Grid, List, Title, Recently Added, Year |
| a composer, or a server's artist | the same without the two action rows |

- Find Artist Photo calls `onlineart_open_artist(name)` ([onlineart](onlineart.md) "Artist photos"). Back
  in front, a picked photo (`ap_epoch` moved) switches the head in place.
- When the saved order is Artist the page shows Title order and ticks Title (`cc_scoped_sort`); a tap on
  that ticked row reverses the direction and saves Title. A row of this card writes `albums-sort`, so it
  changes the library Albums page too.
- The artist-scoped Cover Flow reads the same order (Artist as Title), so the shelf and the grid list
  albums alike. Its cache keys stay by stock row.

### The AWTK card

Cover Flow ([coverflow](coverflow.md) "Menu"), [Radio](radio.md)'s AWTK page and a server's root page use
`patch/viewsort.c` (`vs_bind`, `vs_menu`, `vs_offer`, `vs_dated`) over `tools/pod_ui.py`
`view_sort_card`. It is a grouped menu on its own glass: a scrim `#00000082` that closes it, right edge
311, top y 52, 50 px rows, pressed 6 % white, hairlines between groups only.

- The asset appends the card last (names `vs_*`, the same in every window). It has four sort rows, two
  view rows, the Search row and the Select row (`VS_SORTS` 4, `VS_ROWS`). `vs_bind`'s mask offers rows
  (`VS_WITH_VIEWS`, `VS_WITH_SEARCH`, `VS_WITH_SELECT`); sort row 0 must stay. `vs_offer` changes the
  mask later and repacks an open card. A row not offered is hidden and insensitive.
- A card of action rows only has no tick column: its glyphs move to x 14 and labels to x 42.
- The card is as wide as its widest label plus `VS_TEXT_SLACK` and the margin (a label exactly as wide as
  its text gets an ellipsis on the device), within `VS_CARD_MIN` and `PL_CARD_MAX`, measured at every
  open.
- Glass is height-specific (`VS_GLASS_FMT`, `mod_icons.GLASS_VIEWSORT*`); another height needs its own
  picture.
- `vs_dated(v, mask)` picks which sort rows read Newest First / Oldest First.
- `VS_TAIL` in the mask moves slot 9 after the view rows as the last row (Radio's Clear History).
- A page with its own order file lists it in `pod_pages.SETTING_FILES` and `patch/setfiles.c`, in the
  same order.

## Album order and initial selection

The Albums page opens at the top, in the saved order. Its Now Playing button takes the cover of the
playing track's album (`cc_album_key`). Cover Flow picks its first album itself (`find_playing`,
`pick_start` in `patch/coverflow.c`; [coverflow](coverflow.md)): the playing album (by key, then title
ignoring ASCII case, for compilations), the saved centre album (`coverflow-position`) or the first, as
its Start At setting says. An artist's shelf starts on the playing album.

## Covers and cache building

Covers come from `r<album-key>-168.jpg`, the centred square. An absent file or an empty "no art" marker
shows the placeholder. A `.bad` marker (an album whose extraction hung, [coverflow](coverflow.md)) also
keeps it out of the missing set. Drawing and decoding are in [lvgl](lvgl.md#lists).

The page uses the shared cover worker ([covercache](covercache.md)). It scans 64 albums a step
(`LVS_SCAN`), nearest the view first, then looks every 500 ms for new files. Only one owner at a time has
the worker, so the page stops its build before an album opens, before Cover Flow and on an order change.
A refused timer or thread, a busy worker or too little free space (`MIN_FREE_MB`) leaves placeholders.
`cc_build_stop` never waits for a thread inside a job (stock's art call cannot be interrupted): it is
orphaned, `cc_build_open` refuses until it exits, and the page asks again. A server's page builds
nothing.

## Artist photo re-check

The head is chosen when the page opens, from the cache. Once the page's own cover build is over
(`lvs_built`), it asks the cover worker to look at this artist again (`albums_recheck`, `ap_recheck`,
[artists](artists.md) "Re-check on open"): the job holds the first track of each of the artist's albums,
with no library query. A page that leaves stops it and asks again later. A busy worker means no
re-check. When the job is over, a photo that appeared, went or changed (`ap_epoch`) updates the head in
place.

## Returning to the page

The local lists are read at open and again each time the page is in front (`lvb_front`): the library's
(`cc_albums`) or the artist's (albums, cache keys and years). Songs deleted on an album page remove that
album, so an item never opens a stale row. The same albums in the same order keep their covers. A failed
read of the library list keeps the page. A server's page reloads by its `gen` count
([lvgl](lvgl.md#a-servers-lists)).
