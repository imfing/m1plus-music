# Daily Mix

**Sources:** `patch/dailymix.c` (mix, job, art, page data), `patch/lvmix.c` (the page), `patch/lvgl/lvhom.c`
(`put_mix`, the card), `tools/pod_pages.py` (`ACT_REGEN`), models `tools/pod_dailymix.py` and `tools/pod_mix.py`,
`DM_*`, `MIX_*`, `DP_*` in `patch/offsets.inc`, texts in `tools/pod_i18n.py`.

A "Made for You" card on [Home](menu.md#home): generated gradient art, the mix title and artists, and a play disc. A
tap opens the detail page, the disc plays. The mix is a file of song paths, made again once a day from listening
history. It becomes a stock playlist only when the user saves a copy with the page's Add disc. No stock hook and no
boot work.

## The card

LVGL Home draws it from `dailymix_home` and takes its taps (`hit_at`); the geometry is `DM_*`. The section shows when
a mix exists and the setting is on. A busy mark shows while a job replaces a mix (a card's first mix has no section
yet). The artist line names as many top artists as fit whole (at most `DM_MAX_NAMES`). Light Mode has its own art.

## Files

Everything lives under `/mnt/mmc/.m1plus/daily-mix/`, so a mix follows its card.

- **No card, no mix.** `m1_card_mounted` is checked before every read and write and before a job is wanted. A card
  swap shows that card's own mix, or makes one.
- All writes are `m1_card_write` (atomic). The mix file is written before the art file, both in the last phase, so a
  failed or dropped job writes nothing.
- **Nothing Daily Mix writes can be read by the stock playlist Import**, which reads only `/mnt/mmc/_explaylist_data`
  and names ending in `.m3u8` / `.m3u`. Tests collect every path written, renamed or unlinked and assert it.

**`tracks`** (`MIX_FILE`; `dump_mix` / `parse_mix` in `tools/pod_mix.py` is the model, `dm_load` the strict reader):

```
M1X3\n
<day dec>\t<seed hex8>\t<art seed hex8>\t<regen dec>\t<songs dec>\t<made hex8>\n
rrggbb rrggbb [rrggbb [rrggbb]]\n                 (2..4 tones)
<artist>[\t<artist>[\t<artist>]]\n                 (1..3 names, UTF-8, < 96 bytes, no control byte)
<path>\n                                          (<songs> lines, 1..255 bytes each, no control byte, in play order)
```

- Day is days since 1970-01-01 of the local calendar day. Seed is `day * 2654435761 ^ regen * 0x85EBCA6B` (never 0),
  `regen` counting how often today's mix was made again. Songs are 10..25. Made is the commit time in Unix seconds.
- `M1X2` files (no made time) are still read, with made 0, and replaced by the next mix.
- At most `DM_FILE_MAX` bytes. Any deviation is "no mix".

**`art`** (`MIX_ART_FILE`): `M1XA`, width, height (u16), art seed (u32), FNV-1a of the pixels (u32), then RGB565
words of the card without corners. Every field, the size and the mix file's art seed must agree, else the art is made
again from the mix's tones and seed.

**`/mnt/data/m1plus/home-daily-mix`** (`DAILY_SET_FILE`): `0` is off, anything else or no file is on. A device
preference, so not on the card.

## The art

`art()` in `tools/pod_dailymix.py` is the model; it is integer-only and the test compares pixels. Tones of the mix's
top albums are pushed into a readable saturation and lightness range with the hue kept (`dm_prep`), drawn as soft
blobs placed by the art seed, and dithered to RGB565. A black scrim under the text is as light as it can be while the
dimmer ink still reads at 4.7:1, checked on the dithered pixels.

The art seed is `seed ^ FNV(path of the first song)`, so the card changes daily and on Regenerate, not on each visit.
Grey and unreadable covers are skipped while colourful ones can still be found; too few are completed from a fixed
palette.

## The mix

Inputs are the stock lists the Songs page loads (`loadLocalClassList`): library, Most Played, Recently Played and
Favourites, matched by path hash and capped (`DM_LIB_MAX`, `DM_OFT_MAX`, `DM_FAV_MAX`).

`MIX_SONGS` songs fill four slots in this order (`MIX_SLOT_*`; weights are `dm_weigh`, model `weights`):

| slot | who | weighted toward |
|---|---|---|
| favourites | played or a favourite | plays (capped), favourites; the just played less |
| hear again | played, outside the last 100 played | plays |
| new | never played | the artist's plays, recently added files |
| any | every song | nothing |

- **A weighted draw, not a ranking.** Each song gets one exponential variate for the day from (seed, path hash), and
  a slot takes the smallest variate / weight. The same seed and library give the same mix. The hash mixes with
  multiplies: a word linear in path xor seed ties two paths together on every day.
- Songs of the mix on the card when the job starts are left out.
- At most 2 songs of one artist and 2 of one album (ASCII case folded). A short slot leaves its places to the later
  ones. A thin library loosens the limits (`MIX_PER_ARTIST2`, `MIX_PER_ALBUM2`, then none, repeats allowed). A seeded
  shuffle then pulls songs of one artist apart, best effort.
- Stock's play counts count starts (skips too) and have no dates, so "hear again" means "outside the last 100 played".
- An untagged artist or album is the song's folder, so an untagged library is not one capped "artist".
- A library under `MIX_MIN_LIB` playable songs gets no mix. Under `MIX_MIN_SONGS` left after the files are checked on
  the card: no mix, and the day is not tried again.

## The job

The `dm_*` phases run one slice per tick of a page timer on Home, never in paint and never at boot.

- **Start:** Home in front, setting on, `DM_START_MS` after it opened (past the boot guard's window), and today has no
  mix or Regenerate asked. The old mix stays until the new one commits. A failed day is not tried again until tomorrow,
  a restart or Regenerate. A clock before 2020 makes no mix. With the screen off the timer checks at most once a second.
- Every list is checked at every tick: another list loaded in between ends the job. Home going to the background drops
  it, and it restarts from the top. A refused allocation ends it for the day.
- `dailymix_start` only reads the small mix file and registers events; the art is read a moment later.

## The mix as songs and as a queue

- **Storage:** the paths in the mix file. Nothing enters the stock `playlist` table except the Add disc's copy.
- **The mix's rows only** (`dm_rows`): `select * from songtable where fileurl in (...)` through `toolsQueryDbTable`
  (`QUERY_PINS`), so `*pdeq_showlist` is not touched; `dm_rows_done` clears the result deque. The Library filter hook
  ([payload](payload.md) hook 6) leaves a statement over its buffer as it is, which is as correct.
- A path in the mix more than once (two tracks of one CUE image) takes the library's records one by one.
- **Queue** (`dm_play_at`; disc, row, Play, Shuffle): missing files are left out; the kept rows are pushed in mix order
  into a small deque that `*pdeq_showlist` points at for one `loadSongList` call. The start song is found by path and
  CUE start, since names and paths can be shared. The queue has class `0xf001` and the memory-playback record is left
  alone: Auto-Resume restores the saved queue, and stock's fallback uses library order. No `classinfo[1]`, `NAV_TITLE`,
  `allmusic_page` or `0xff13`.
- **Limit:** the mix file has no CUE start, so which tracks of one image are in a mix is the query's order. Keeping the
  builder's pick needs a format change.

## Settings

The on/off setting is the Daily Mix row of the [Sections page](menu.md#sections-page). Off makes nothing, not even for
Regenerate. **Regenerate Daily Mix**, on the Home Screen page, only asks (`dailymix_regen`): Home makes the mix the
next time it is in front, toasting `New mix when Home opens` on the tap. A job cut short restores the request. The row
is hidden while no mix can be made (`dailymix_can_regen`: off, or the last job found too small a library).

## Safety

No hook, no boot or main-loop code. Every failure leaves the plain menu or yesterday's mix: no timer or memory, a
missing, malformed or unwritable file, a list changed under the job, the card not mounted.

The job and card call no stock playlist function. Only the Add disc does (`PLAYLIST_PINS`); `test/pod/dailymix.py`
asserts those names occur in no other function.

## The page

`lvmix_open` draws it; `patch/dailymix.c` (`dp_*`) has its songs, art, colours, lines, play call and playlist. No
navbar: the view is the whole page on one tint, with a floating back disc; the art grows into the gap on a pull down.
Below the art: title, subtitle, Updated line, Shuffle, Play and Add, a two-line description, then the rows. The status
bar takes the art's top row. Vertical spacing follows the album page (`tools/ah_ink.py`).

- **Tint:** the art's last row averaged, then bounded in luminance so white and grey text stay readable, snapped to
  the 565 grid. The art is the card's generator at page size (`pod_dailymix.page_art`).
- **Songs:** the mix's songs that are in the library and on the card, in mix order (`dp_songs`). Rows behave as the
  song lists': a tap plays from there in the current play mode, Now Playing opens over the page, a hold opens the song
  sheet, a swipe is Play Next or Favorite, with the [favourite star](favset.md) and the playing wave.
- **Play** is in order from the first song (`pod_set_in_order`: Shuffle and Repeat one become List play). **Shuffle**
  sets stock Shuffle ([shuffle](shuffle.md)) and a random start.
- **Updated line:** the made time worded like Podcasts dates (`pc_when`), looked at once a second; an `M1X2` file
  falls back to its day.
- With no song left, a tap on the card shows "Storage unavailable". When LVGL cannot open, it does nothing.

### The Add disc

`dp_save` makes a stock playlist named "Daily Mix <the mix's day as YYYY-MM-DD>", once per mix, with no dialog.

1. Rows without a song record or file are dropped; none left: "Storage unavailable", no playlist.
2. The browsing class, `classinfo[0..1]` and `nagvation_title` are saved and later put back.
3. After `loadLocalClassList(0xf00b)`, `createPlayListItem`: exists shows `msg_playlistexist`, full `msg_playlistfull`.
4. Songs are added one by one in mix order as `batch_add_file` adds a row (`checkPlayListExist`, `getPlayListMaxId`,
   `REC_ID` above 100, `REC_DISC` = the playlist, `addPlayList`).

`batch_add_file` itself would add in library order and needs a selection vector over the whole library.

`dp_exists` looks for that exact name each time the page comes to the front: found, the disc is a check. A renamed
playlist gives the plus back.
