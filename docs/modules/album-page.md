# Album page

**Sources:** `patch/lvalbum.c` (data and acts), `patch/lvgl/lvdet.c` (drawing), `patch/songops.c`,
`patch/covercache.c`, `patch/durations.c`; geometry `AH_*` / `AB_*` in `patch/offsets.inc`.

The library's and a server's album page, drawn by LVGL.

Every list, card, pin and lookup that opens an album comes here through `album_open`, `album_open_src` or
`cc_open_album`. It loads a library album (class `0xff10`), an artist's (`0xff11`) or a composer's (`0xff14`).
The browsing record is copied and put back before each query and play call.

**Fallback.** When the page cannot open (no window, no memory, LVGL will not start), `cc_open_album` opens stock
`albuminfo_page`; a server's album opens nothing. Stock's page needs `albumcoverinfo_init` followed by
`batchadd_albumcover_task(0, 0)`: the first parks the cover worker (`albumcover_taskstate` `0xa0a138` = 2), the
second releases it before the page queues its task.

## Opening and closing

- Over LVGL Albums it is in the same window: the cover grows from its cell into the header and goes back on
  Back (the cell stays empty meanwhile). Out of view it grows in place. From any other page it gets an LVGL
  window of its own (`lvalbum_open`). One spring-driven value drives colour, texts, cover and status bar tint.
- Scrolled, the cover shrinks and the title appears in the navbar; pulled down, the cover grows.
- Cover, lengths and marks are looked up only while the page stands (`lvt_work`). The cover's worker job goes
  before the lengths'; a busy worker is asked again. In front again, the page reads the cover file again and,
  after another window, the favourites. A list that groups albums gives its own cover key (`lvt_key_hint`).

## What it shows

Back and the "..." | Now Playing capsule; cover; title (up to two lines); artist; year and track count; Shuffle
and Play; the tracks (number, title, favourite star, "..."); a footer with the track count and length.

- The playing track (stock `is_playing`, pinned in `SONGS_PINS`) has three moving bars in place of its number.
  Their redraws do not count as motion (`LVU_AMBIENT`), so the host's timer still rests.
- A track's "..." or a long press opens the [row menu](rowmenu.md), without Go to Album.
- The navbar "..." card: **Select**, **Go to Artist** (when the album has an artist) | **Pin Album** /
  **Unpin Album** (an album with a title; [pins](pins.md)), **Add to Playlist** (every track) | **Play Next**,
  **Play After**. A server's album (`lvt_srv_rows`) has **Go to Artist** (when known), **Favorite** | **Play Next**,
  **Play After** (the songs that can play now: all, or offline those on the card) | **Download**, **Album Info**
  (TIDAL) | **Remove Download** (a downloaded album).
- Year is the first track year in 1000..2999. CUE titles use the file name.
- Numbers are positions in the list (in the disc, for a multi-disc album), not track tags. Discs come from
  `REC_DISC` (`songtable.cd_num`): stock's TagLib packs the disc into the high half of `taglib_tag_track` at
  scan time, and `getMusicByAlbum` and its variants sort by disc, then track (comparator `0x4e9660`). "Disc N"
  headings show only for two or more runs, all above 0, none repeated, at most `AB_DISC_MAX` (`lvt_discs`).

## Album length

The database has no duration (`time` / `time_end` are CUE offsets, 0 for ordinary files). File lengths are
measured once through stock's TagLib (`patch/durations.c`; `AudioProperties::length()` through vtable slot
`+0xc`, as `demo` does not import the libtag_c call) and kept in `/mnt/mmc/.m1plus/durations`. `.iso` images are
never opened. No card or USB mode: nothing measured and no duration shown. A card swapped while a page holds the
table is not noticed.

- **File:** 12-byte header (`M1LN`, count, FNV-1a of the entries), then 12-byte `{key, size, seconds}` entries
  sorted by key (FNV-1a of the path, never 0). Bad magic, count, checksum, order or size: ignored, and replaced
  by the next write. Writes merge, then `.tmp`, `fsync`, `rename`. 0 seconds means TagLib could not read the
  file; it is not measured again until its size changes.
- **Track seconds** (`dur_song`): a CUE track with both ends is `end - start` and never measured; otherwise the
  file's length less the CUE start.
- **Page:** with every track known the footer shows; otherwise one `CC_DURATIONS` set measures the missing files
  when the worker is free, and the footer appears. An unreadable or missing file means no footer.
- **Text** (`dur_text`): rounded to the minute, at least one. Each language has its own keys for the joins and
  plurals.
- TagLib's MP3 length is an estimate for constant-bitrate files without a Xing header. Home measures songs ahead
  of the page ([homecover](homecover.md#track-durations)).

## Artwork and tint

The page uses the [cover cache](covercache.md); a missing cover starts one job, with the placeholder until it is
ready. The ground is a gradient of the cover's tone (`lvh_ground`, `AH_TINT_A_*`), which stays while the content
scrolls; the status bar takes its top row. Tones are cached in RAM only, 64 entries by `cc_album_key`
(`m1_tone_get` / `m1_tone_put`). No cover: the plain ground.

## Playback and selection

Track taps, Play and Shuffle use `so_play` inside `na_arm` / `na_disarm` ([nextalbum](nextalbum.md)). A missing
starting file shows "Storage unavailable"; an unresolved queue starts nothing and changes no play mode.

A track tap keeps the play mode. Play sets an in-order mode: Shuffle and Repeat one become List play; List play and
Repeat all are kept. Shuffle picks a random start and sets stock Shuffle mode. **Select** opens the Songs page in
select mode on the album's tracks (`lvsongs_select`, [songs](songs.md)); the album stays under it and is read again
when that list closes.

`pod_open_player` follows the stock row handler's navigation: with `songerinfoflag` (`0xa08e57`) set it removes
windows above an existing `playing_page`, closes that page, then opens Now Playing. The pop loop is bounded at
16. Library and playback windows must not have close animations that defer this stack change.
