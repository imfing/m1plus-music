# Recently Played

**Sources:** `patch/recent.c` (recording, file, tiles), `patch/grid.c` (tile covers), `patch/menu.c`,
`patch/lvhome.c` + `patch/lvgl/lvhom.c` (Home), `SH_*`, `RC_*`, `GRID_*` in `patch/offsets.inc`, file model
`tools/pod_recent.py`.

[Home](menu.md#home) shows the last albums played (`RC_MAX`) as a two-column shelf of covers with album and artist, by
default below Daily Mix. No stock hook or address: it uses Home's window events and one page timer. The build fails
(`#error`) if the shelf cannot show every album the file keeps. The header "Recently Played" fits in all 13 languages.

## The list file

`/mnt/mmc/.m1plus/recently-played`:

```
M1R2\n
<id: 8 hex>\t<cover key: 8 hex>\t<0|1>\t<album>\t<artist>\t<path of a track of the album>\n
```

One line per album, most recent first, at most 6.

- **Identity:** the id is FNV-1a of the album title with ASCII letters folded (`rc_id`), not the artist: stock's album
  list groups by title alone, NOCASE, so an album is the same exactly when stock has one row for it.
- **Cover key:** `cc_album_key` of the album row. Until the row is looked up (flag `0`) it is the playing track's own
  key; after (flag `1`) the row's.
- **Strict read** (`rc_load`): exact magic, at most 6 lines of exactly six fields, non-zero id and key, no repeated
  id, flag 0 or 1, non-empty album, no control bytes, every line newline-terminated, `RC_STR`, `RC_PATH` and
  `RC_FILE_MAX` bounds. Anything else, or no file, is an empty list.
- **Writing:** control bytes in tags become spaces and long fields are cut on a UTF-8 boundary, so a tag never makes
  the file invalid.

## Recording

`recent_note` is called by the mini bar (Home in front) and by Now Playing. It compares with the most recent album in
RAM first, so it usually touches no file and calls no stock.

- An empty album tag is not recorded.
- The file is read fresh before writing (`m1_card_write`), so a card swap never carries the old card's list over. No
  card: nothing is recorded. A failed write loses only that entry.
- Recording runs whether or not the shelf is on.

## The shelf

`lvhome_open` calls `recent_start`. It registers window events and a one-shot, then reads the file and the setting;
covers decode one per tick (or within Home's warm-up budget, `recent_home_warm`), never in paint. A tile's picture is
the Cover Flow cache file of its key, else the shared placeholder. Back in front, the file and switch are read again.

- **Resolving the cover key** (`rc_resolve`): matches the album row by title (NOCASE; "Unknown Album" never), then by
  path. Only from Home's to-foreground, one entry per event, no earlier than `RC_RESOLVE_MS` after open. Never at boot,
  in a tick, in paint or from Now Playing: `cc_albums()` leaves the album list in `*pdeq_showlist`, which a stock song
  list under Now Playing would then draw (folder icons, wrong playback). An album with no row stays unresolved.
- **Re-keying** (`recent_rekey`): the [cover build](homecover.md) hands over its album list and every entry takes its
  row's key and artist, so a tile never waits for a key the builder does not make.
- **Failure:** any refusal, a bad file or the switch off leaves Home without the shelf.

## Touch

A tap opens the album (`rc_open`): the row is found by cover key, else title, else track path; a gone album does
nothing, without a toast. A hold opens the album sheet (Play, Shuffle | Pin / Unpin Album, Add to Playlist | Play Next,
Play After), run by `pins_album_act` ([pins](pins.md)).

## Setting

The **Recent Albums** row of the [Sections page](menu.md#sections-page), on by default:
`/mnt/data/m1plus/home-recent-albums` (`0` off; anything else or no file is on). Its label is its own key because
"Recently Played" is too wide for the row in Spanish and Ukrainian.
