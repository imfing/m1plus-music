# Recently Played

**Sources:** `patch/recent.c` (recording, file, tiles), `patch/grid.c` / `grid.h` (cells),
`patch/menu.c` (`menu_home`, `mn_sections`), `patch/lvhome.c` + `patch/lvgl/lvhom.c` (LVGL Home rendering),
constants `SH_*`, `RC_*`, `GRID_*` in `offsets.inc`, file model `tools/pod_recent.py`.
The Home menu shows up to six recent albums in a two-column shelf below Daily Mix by default (the Sections page can reorder them). The covers use
the shared Albums grid, with album and artist labels. The shelf scrolls with LVGL Home. No stock hook or address: it uses Home's own window events
and one page timer.

## Layout

In LVGL Home (`patch/lvgl/lvhom.c`), the shelf sits at `hom.albums_y`, sized to `ceil(albums / 2)`
rows (`SH_TOP` + row pitch `GRID_CELL_H` 190 + `GRID_ROW_GAP` 10).

| part | geometry |
|---|---|
| header | "Recently Played" (`m->albums_head`), 20 px white, never scrolls (ellipsis), in all 13 languages |
| cell | the Albums grid's own: `GRID_COVER` 144 at x 12 and 164 (`GRID_GAP` 8), first row at y 44 (`SH_TOP`), pitch `GRID_CELL_H` 190 + `GRID_ROW_GAP` 10 |
| cover | 144 x 144, four 8 px (`GRID_R`) corners cut in the alpha (a held cover lies on others) |
| album line | 4 px under the cover, 144 x 22, 18 px white, one line, ellipsis |
| artist line | directly under, 144 x 20, 15 px `#AAAAAA`, one line, ellipsis |
| below | none (`SH_BOTTOM` 0): scrolled to the end with the bar up, the last line is `MB_GAP` (8) above the pill |

Cells fill row by row. `SH_TILES` = `GRID_COLS` x `SH_ROWS` (3) = `RC_MAX` = 6, so the shelf shows every
album the file keeps (`recent.c` `#error`s if they differ). LVGL Home draws the header, covers and text lines
from `recent_home` and `recent_home_pic`. The widest header translation fits the label in all 13 languages.

## The list file

`/mnt/mmc/.m1plus/recently-played` (model: `tools/pod_recent.py`):

```
M1R2\n
<id: 8 hex>\t<cover key: 8 hex>\t<0|1>\t<album>\t<artist>\t<path of a track of the album>\n
```

One line per album, most recent first, at most 6.

- **Identity:** the id is FNV-1a of the album title with ASCII letters folded to lower case
  (`rc_id`), and not the artist. Stock's album list (`getAllAlbum`) groups by album title alone,
  NOCASE. An album is therefore the same album exactly when stock has one row for both: a
  compilation is one entry, and two albums of one title are one entry (a tap opens that row).
- **Cover key:** the Cover Flow cache key (`cc_album_key`) of the album row. Until the row is
  looked up (flag `0`) it is the playing track's own key; after (flag `1`, `rc_resolve`) the row's.
- **Strict read** (`rc_load`): exact magic line, at most 6 lines of exactly six tab-separated
  fields, non-zero id and key, no repeated id, flag 0 or 1, non-empty album, no control bytes,
  every line newline-terminated, album/artist under `RC_STR` (96) bytes, path under `RC_PATH`
  (256), file under `RC_FILE_MAX` (3072). Anything else, or no file, is an empty list.
- **Writing:** control bytes in tags become spaces and over-long fields are cut on a UTF-8
  boundary, so a tag can never make the file invalid. The path is the last way to find the stock
  album row.

## Recording

`recent_note(track)` is the shared helper. Callers are the mini bar's `mb_work` (`patch/minibar.c`, Home in
front, every 500 ms) and LVGL Now Playing's `lvp_look` / `lvp_work` (`patch/lvplay.c`, every `LVP_NOTE_MS`). It compares the album key with the most recent
one held in RAM first and returns without touching a file or calling stock.

- An empty album tag is not recorded.
- A new album goes to the front; one already in the list moves there; the list is capped at six.
- The file is written by `m1_card_write` after a fresh read (a card swap never carries the old
  card's list over). With no card nothing is recorded. That is one write per change of the most
  recent album.
- A failed write loses only that entry.
- When `recent_note` returns 1, the bar's tick calls `recent_refresh()`, so a new album shows at
  once.
- Recording runs whether or not the shelf is switched on.

## The shelf

`home_menu_opened` (`patch/home.c`) calls `recent_start(win)` after `minibar_start`, for the Home
instance only.

- **Start:** registers `EVT_DESTROY`, `EVT_WINDOW_TO_BG` and `EVT_WINDOW_TO_FG` on `win`, arms a one-shot
  `RC_FIRST_MS` (30 ms), initializes the grid (`grid_init` + `grid_shape` with alpha corners), then reads the
  file and the setting and notifies LVGL Home (`lvhome_changed`). Nothing is decoded at first paint (LVGL Home
  can pre-warm cached tiles within a short budget via `recent_home_warm`). Any refused registration or timer
  means the shelf is not shown.
- **Cells** (`patch/grid.c`, shared with the Albums page): 144 x 144 RGBA bitmaps, 81 KB each,
  plus one shared placeholder when some tile has no picture. The cover is the Cover Flow
  cache file of the entry's cover key, box-reduced to 144 px, corners blended once. No file or
  undecodable picture gives the shared disc.
- **Resolving the cover key** (`rc_resolve`): `cc_albums()` loads the stock album list and matches
  the row by title (NOCASE; "Unknown Album" never), then by the recorded path. It runs only from
  Home's to-foreground, one unresolved entry per event, at least `RC_RESOLVE_MS` (5000 ms)
  after Home opened. It never runs at boot, in a tick or in paint, and never from Now Playing's
  tick: the query leaves the album list in `*pdeq_showlist`, which a stock song list under Now
  Playing would then draw (folder icons, wrong playback). An album the library has no row for is
  asked once and stays unresolved.
- **Re-keying** (`recent_rekey`): the Home cover build ([homecover.md](homecover.md)) hands over its
  album list, and every entry takes its row's key and artist again, so the tile never keeps a disc
  for a key the builder does not make.
- **Lazy decode:** `rc_tick` decodes one pending cover per `RC_TICK_MS` (16 ms) tick via `rc_make`,
  calling `lvhome_changed()` as each cover lands, never in paint. `EVT_WINDOW_TO_BG` removes the timer;
  destroy frees the grid.
- **Paint:** `patch/lvhome.c` populates `lve_model` via `recent_home` and exposes pixels via `recent_home_pic`;
  `patch/lvgl/lvhom.c` draws the resident covers and text lines without allocating or decoding.
- **Refresh:** `EVT_WINDOW_TO_FG` re-reads the file and the switch and rebuilds the tiles (`rc_tiles`). A tile
  whose album moved to another cell keeps its cover; the rest are made again.

## Touch

`patch/lvgl/lvhom.c` hit-tests each recent-album cell (`LVE_ALBUMS + i`) and routes taps and holds through `patch/lvhome.c`:

- **Tap** (`LVE_OPEN` -> `recent_home_open` -> `rc_open`): opens that album. A drag scrolls Home instead of opening a cell.
- **Long press** (`RM_LONG_MS`, `LVE_HOLD` -> `lhe_hold` in `patch/lvhome.c`): queries `recent_home_rows` (`rowmenu_album_rows`) and opens the LVGL sheet (`lvm_sheet_held`) for the tile's album: **Play**, **Shuffle** | **Pin Album** / **Unpin Album**, **Add to Playlist** | **Play Next**, **Play After** ([pins](pins.md)). Choosing a row runs `recent_home_act` -> `pins_album_act` (`patch/pins.c`).
- A touch that stops a coasting list presses nothing (`lvu_scroll_settled`).

**Opening** (`rc_open`, on a tap only): `cc_albums()` loads the stock album list. The row is found
by the entry's cover key, else by album title (NOCASE; "Unknown Album" never), else by the
recorded track path. Then `cc_open_album(NULL, 0, row)` runs the Albums grid's own sequence. If the
album is gone, nothing happens and there is no toast.

## Menu order (`patch/menu.c`)

`menu_home` reads `SECTIONS_FILE` (`mn_sections`) into `lve_model.sec_order`, ordering the Home
sections (Daily Mix [dailymix.md](dailymix.md), Recent Albums, Listening Stats [listens.md](listens.md#home-card))
below the menu rows; `patch/lvgl/lvhom.c` lays them out in that order. When the shelf is hidden (no album or
switch off), `recent_home` sets `m->albums = 0` so it takes no height or hit area.

## Setting

**Settings > Home Screen > Sections > Recent Albums** is a row of the Sections page ([menu](menu.md) "Sections page"; its mark is the switch),
on by default, saved in `/mnt/data/m1plus/home-recent-albums` (`0` off, `1` on; no file or
anything but `0` is on). The menu reads it at start and at every to-foreground. The label is its
own key "Recent Albums", because "Recently Played" is too wide for the row in Spanish and
Ukrainian. The shelf sits below the Daily Mix section unless the Sections page reordered the sections.

## Failure behaviour

Every failure gives the plain menu: a missing widget, a refused `widget_on`, no timer, a foreign
asset, an unreadable or malformed file, or the switch off. A cover that does not decode shows the
placeholder or grey. A gone album does nothing on tap.

## Limits

The shelf checks once per second while covers are pending and the screen is off, resumes on its
first lit check, and stops when the covers are loaded.
