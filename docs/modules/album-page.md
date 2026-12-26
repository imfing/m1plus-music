# Album page

**Sources:** `patch/lvalbum.c` (the data and the acts), `patch/lvgl/lvdet.c` (what is drawn),
`patch/songops.c`, `patch/covercache.c`, `patch/durations.c`.
The library's and a server's album page, drawn by LVGL ([LVGL pages](lvgl.md#album-page): how it opens,
moves and closes). Every list, card, pin and lookup that opens an album comes here through `album_open`,
`album_open_src` or `cc_open_album`. Stock Shanling library pages keep their stock album-details page.

## Opening and fallback

`album_open(class, row)` loads the details of a library album (`0xff10`), an artist's album
(`0xff11`) or a composer's (`0xff14`). The browsing record is copied and put back before each query and
play call.

When the page cannot open (no window, no memory, LVGL will not start), `cc_open_album` opens the stock
`albuminfo_page`; a server's album has no stock page, so nothing opens. Cover Flow's All albums card opens the
artist's Songs page.

The stock page needs `albumcoverinfo_init` followed by
`batchadd_albumcover_task(0, 0)`: initialization parks the cover worker at state 2,
and the batch call releases it to state 1 before the page queues its task.
The relevant state is `albumcover_taskstate` at `0xa0a138`.
Stock album artwork retains its 100 px size.

## Layout

Constants `AH_*` (header) and `AB_*` (rows) in `patch/offsets.inc`. The header is 346 px (372 with a two-line
title), a track row 52 px (`AB_ROW_H`).

| Element | Geometry / appearance |
|---|---|
| Navigation | Back; the capsule "..." \| Now Playing |
| Cover | 160 × 160 at (80, 50), 10 px corners |
| Album | Centered 22 px white at y 224, up to two lines `AH_TITLE_LH` (26) px apart (`m1_wrap2` in `patch/common.c`: the last space that fits line 1, else the last character; line 2 cut with `...`). A second line moves everything under it 26 px down |
| Artist | Centered 18 px grey at y 247 |
| Metadata | 15 px at y 267: year and track count, or track count alone |
| Playback | Shuffle, a 40 px disc in a 44 × 44 target at x 42; Play, a 180 px pill at x 96; y 292. A playlist's page has the same group ([Songs](songs.md)) |
| Tracks | Number column (20 px, 28 from track 100; `ROW_NUM_W`, `ROW_NUM_W3`) in grey at 17 px, the title at 20 px, a grey star after a favourite's ([favset](favset.md)), a hairline. Three moving bars replace the playing track's number |
| Discs | A multi-disc album has a "Disc N" heading (17 px grey in a 44 px band `AB_DISC_H`) before each disc's first row, and the numbers restart at 1 on each disc. A heading takes no tap |
| Footer | `13 tracks, 49 minutes`: 15 px grey at the number column's left edge, 14 px (`AB_FOOT_GAP`) under the last row; only when the length is known |

Each track ends with a grey "..." that opens the track sheet, as a held press on the row does: Pin Song, Add to
Playlist, Favorite, Get Info | Play Next, Play After ([rowmenu](rowmenu.md)).

The navbar's "..." opens a card under the button: **Select** | **Pin Album** / **Unpin Album** (an album with a
title; [pins](pins.md)), **Add to Playlist** (every track, `so_add`) | **Play Next**, **Play After**
(`upnext_add`). Play and Shuffle are not in it: they are on the page. A server's album has **Download Album**
alone, once its tracks are loaded.

Year is the first track year in 1000..2999. CUE titles use the file name.

The numbers are positions in the list (in the disc, for a multi-disc album), not the track tags.
The discs come from each record's `REC_DISC` (`songtable.cd_num`). Stock fills it at scan time:
Shanling's TagLib packs the disc into the high half of `taglib_tag_track` (Xiph `DISCNUMBER` /
`DISC`, ID3v2 `TPOS`, MP4 `disk`, APE `Disc`), and `getMusicByAlbum` and its variants sort by disc,
then track (comparator `0x4e9660`). A server's records carry the server's disc. `lvt_discs` shows
headings only for two or more runs of one disc, every one above 0, none repeated (a list in
another order) and at most `AB_DISC_MAX` (16); anything else is one list numbered through.

## Album length

The database has no duration: `time/time_end` are CUE offsets, 0 for ordinary files. File durations are measured once
through stock's TagLib and kept on the card in `/mnt/mmc/.m1plus/durations` beside the cover cache (`patch/durations.c`, `DUR_FILE`; written by `m1_card_write`; no card or USB mode: no table, nothing measured, no duration shown; a card swapped while a page holds the table is not noticed):
`taglib_file_new(path, 1)`, `taglib_file_audioproperties`, then `AudioProperties::length()` through vtable slot 3
(`+0xc`, what libtag_c's `taglib_audioproperties_length` does; `demo` imports the first, second and `taglib_file_free`, not
that one). `.iso` images are never opened, as stock never reads their properties.
- **File:** 12-byte header (`M1LN`, count, FNV-1a of the entries), then `{key, size, seconds}` entries (12 bytes) sorted by
  key; key = FNV-1a of the path (never 0). It is read whole and searched by bisection. Wrong magic, count, checksum, order
  or size means the file is ignored and the next write replaces it. Writes merge, sort and drop duplicates, go to `.tmp`,
  `fsync`, then `rename`; a failed write keeps the old file. 0 seconds records a file TagLib could not read; it is not
  measured again until its size changes.
- **Track seconds** (`dur_song`): a CUE track with both ends is `end - start` and is never measured; otherwise the file's
  length less the CUE start (the last CUE track). A start at or past the length, a missing file, an unreadable file or a
  size different from the entry's is unusable (0) or missing (-1, to be measured).
- **Page:** `lvt_lengths` looks up every track (a `stat` per track; the album is small). With all known, `dur_text`
  makes the total. Otherwise, when the worker is free, one `CC_DURATIONS` set of this album's missing files runs (after the
  cover's), the results are merged into the table and the footer appears; the content grows at the bottom and the
  scroll offset stays. A busy worker is asked again. An unreadable track or a missing file shows no footer. The page keeps
  the table until it closes, which also stops its set.
- **Text:** rounded to the minute, at least one: `49 minutes`, `1 hour, 12 minutes`, `2 hours`; singular and plural by
  count. Parts are keys (`%d minute(s)`, `%d hour(s)`), hours with minutes one key per singular/plural pair so each language
  controls its own join (Chinese and Korean a space, Japanese none), and the line is `%d track(s), %s` as one key per language
  (`13 首歌，1 小时 12 分钟`, `13曲、1時間12分`, `13곡, 1시간 12분`). Russian, Polish and Ukrainian abbreviate the units.
  The widest case (`999 tracks, 24 hours, 59 minutes`, Spanish) fits the line.
- **Limits:** TagLib's MP3 length is an estimate for constant-bitrate files without a Xing header, otherwise exact to the
  second. Home measures songs ahead of the page ([homecover](homecover.md#track-durations)).

## Artwork and shared tint

The page uses the 168 px Cover Flow cache; a missing cover starts one job of the shared cache worker, with the
placeholder until it is ready.
`m1_tone_get/put` supplies a 64-entry RAM-only LRU cache keyed by
`cc_album_key` (artist + album FNV-1a). Each entry holds key, tone and use stamp:
768 bytes total, no card writes.

A cache miss averages the cover and applies `m1_tone`. The page's ground is the tone under black of alpha 64 at
the top (`AH_TINT_A_TOP`), rising to 200 (`AH_TINT_A_BOT`) at row 345 and held below it (`lvh_ground`); the
gradient stays while the content scrolls. No cover: the plain ground. The status bar takes the ground's top row.

At rest, the header contrast is at least 8.59:1 for the title, 4.06:1 for the artist and 3.78:1 for metadata.
Track numbers keep 3.31:1 on a pressed row. Rows passing over the brighter top of the gradient have lower
transient contrast.

## Playback and selection

Track taps, Play and Shuffle use `so_play` in `patch/songops.c`, inside `na_arm` / `na_disarm`
([nextalbum](nextalbum.md)).
A missing starting file shows Storage unavailable. An unresolved queue starts nothing
and changes no play mode.

Play and track taps set an in-order mode: Shuffle and Repeat one become List play;
List play and Repeat all are retained.
Shuffle chooses a random starting track and sets the stock
Shuffle mode for this album queue. Mode changes use the stock notification/config path.
Select opens the song list on the album's tracks (`lvsongs_select`), with the Add and Delete of
[Songs](songs.md) and the chrome of every list ([lvgl](lvgl.md#select-mode)).

`pod_open_player` follows the stock row handler's navigation sequence. With
`songerinfoflag` (`0xa08e57`) set, it removes windows above an existing
`playing_page`, closes that page, then opens Now Playing with the new queue/context.
The pop loop is bounded at 16; a window that does not close cannot cause an infinite loop.
Library and playback windows must not have close animations that defer this stack change.

## Stock pages

Stock artist, genre and composer rows hide their placeholder icon and use the freed width, and the
playing row reserves space for the wave marker ([rows](rows.md)). Stock playlist songs keep the
common 64 px library rows; our Playlists entry opens [Songs](songs.md).

The fallback queue drawer (`dialog/playqueue_dialog.bin`, see [queue](queue.md)) has 44 px rows,
muted 18 px non-playing text and white 20 px playing text, a mode-header hairline and a left border;
no added playing image or header count. Stock's `playerjumpinfo_page` uses the shared wave marker
and a 20 px navbar title.

## Pins and validation

`SONGS_PINS` checks `is_playing` (`0x4da5d0`) and album row-builder calls
at `0x5267f0..0x526854`. The page adds no hook.

