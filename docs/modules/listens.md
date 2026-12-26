# Listening Stats

**Sources:** `patch/listens.c`, `patch/listens.h` (the writer), `patch/scrobble.c` (the listen, the
setting), `patch/lsstats.c`, `patch/lsstats.h` (the stats reader), `tools/listens_model.py` (the
reader's model), `patch/lspage.c` (shared helpers and Home card), `patch/lvstats.c` + `patch/lvgl/lvst.c`
(LVGL page), `tools/lspage_model.py` (their bitmaps and texts); constants `LS_PATH`, `LS_LINE`,
`LS_RETRY`, `LSS_*` and `LSH_*` / `LSC_*` / `LSR_*` / `LHC_*` in `offsets.inc`.

Every listen of a local song is kept on the card, with the seconds actually heard, as the raw
data for listening stats. The page shows a calendar week's or month's totals, time per day and
top song, artist and album.

No hook of its own. The listen is [Scrobbling](scrobble.md)'s: the same poll, tag-reader start and
rule (a track over 30 s, half or 4 minutes heard), judged separately from the scrobble log.

## Setting

**Settings > Library > Listening Stats** is a switch (`ACT_LISTENS` 227), **on by default**, in a card with the link **View Stats**
(`ACT_PAGE` to the [page](#page)) and the note "Keeps the songs you play on the card, for
listening stats" under them. With the switch off the page and the Home card still show what was
recorded.

- `/mnt/data/m1plus/listening-history` (`LISTENS_FILE`): `0` or `0\n` is off, anything else or no
  file is on. Listed on Settings Files.
- `sc_read` reads both this file and Scrobbling's together, once, by the first call to either
  `sc_on` or `ls_on` (the first poll, a settings page or a switch). The tag reader's hook never
  reads a file, so it never finds only one of them read.
- Off stops recording. The seconds heard while it was on are written first, the time since the
  last look included (as far as the track's end); a write that fails there is not tried again. The
  files already on the card are kept.
- A switch changed during a play (this one or Scrobbling's) leaves that play out of its record:
  its seconds heard count time from before the change, whatever the other switch is. The next
  play is in it. While both are off nothing looks at the player, so a track that started then is
  counted from the first look after one is turned on.

## What is kept

- **Local songs only:** a path starting with `/` that is not a podcast (`pc_is_path`, never polled),
  an audiobook (`bk_is_path`), or a server track (its `REC_ID` in the Subsonic queue map,
  `sba_rec_track`, or a path under the download folder `SBA_MUSIC_DIR`, which the stock library
  scans in: streamed or downloaded). Stream addresses (`http://`, `https://`, `nd://`) fail
  the `/` test. The test runs once per track at the first timer look, because the tag-reader hook
  has no record.
- Kept even though the scrobble log refuses them: an empty or `Unknown` artist.
- Not kept: a track of 30 s or less, and a play under half its length (and under 4 minutes).

## Files

`/mnt/mmc/.m1plus/listens/YYYY-MM` (`LS_DIR`), one file per **local calendar month of the play's
start**, using the time zone in effect when the line is written. The data lives on the card, so it
follows the library.

```
M1L1\n
<start>\t<zone offset, minutes>\t<heard s>\t<length s>\t<artist>\t<album>\t<title>\t<path>\t<track>\t<CUE start>\n
+<start>\t<more heard s>\n
```

- **A listen is a line of eight fields or more.** New fields are only ever added at the end, and a
  reader ignores the ones it does not know, so the magic line stays `M1L1`. Track and CUE start
  default to 0 when missing.

- **start:** the play's second 0 in Unix time (scrobble's pinned start; a clock set later is
  back-computed). **zone offset:** minutes east of UTC at the start, from `localtime` (the day
  difference plus the time of day, without relying on tm_gmtoff), so a reader can rebuild the local hour.
- **The line** is written at the listen with the seconds heard so far. **A `+` line** adds the
  seconds heard since the line or the last `+` line. It is written at the first look that no
  longer sees the player playing (a pause, a stop, no track at the queue's end: `sc_still`) and
  when the play is over (the next track, repeat one, a podcast or stream), so a play has any
  number of them. A play over at the tag reader's start (its hook writes no `+` line, and never
  writes a parked one: the poll runs on another thread) has its `+` line written by the next poll;
  a second one of the same play before that is added to it, one of another play replaces it. They go into the same
  file as their line, even past midnight at the end of a month. A reader adds each to the latest
  line with that start.
- **track:** the record's track number, 0 none. **CUE start:** `REC_CUE_START`, 0 for a plain
  file. The tracks of a CUE image share one path, so path and CUE start together name a song.
- **Tags** are scrobble's copies: control bytes become spaces, cut on a UTF-8 boundary under
  `SC_STR` / `SC_TITLE`. A missing title is the file name. **Path:** up to `LS_PATH` - 1 bytes; a
  longer one, or one with a control byte, is written as an empty field.
- **Write:** `mkdir` of `CARD_DIR` and `LS_DIR`, then one `open(O_APPEND)` + `write` + `fsync` +
  `close`, with the magic line in front when the file is empty. A file that does not end in a
  newline (a cut write) gets `\x18` (no field holds a control byte) and a newline first, so a
  reader drops the cut line, however many fields it kept, and the new line is not lost with it. The files
  are never rewritten. A short write is not repeated.
- **Not written, tried again:** a clock before 2020, no card, the kill switch, a failed open or a
  write of nothing. The listen's line waits `LS_RETRY` seconds between tries, and has a last one when the play is over. The seconds of a failed `+` line go with the next one (the
  next pause, or the play's end).

Size: about 120 bytes per listen plus the path, so 30 listens a day come to roughly 2 MB a year.

## Reader model

`tools/listens_model.py` `parse(data)` returns a month's plays (start, offset, heard with the `+`
lines added, length, tags, path, track, CUE start) and skips a broken line, a line with a control
byte other than the tab (closed after a cut write), a cut last line and a `+` line without its
listen. A cut magic line (the same mark) still lets the lines after it be read. `month_name(start, offset)` names the file. `test/pod/listens.py` checks the payload
against it.

`stats(files, kind, day)` is the stats reader's model on top of `parse`, with `period`, `step`,
`keys` and `cut`; `test/pod/listens.py` (`stats_tests`, `period_tests`, `edge_tests`) compares
`ls_stats_load` with it on generated ledgers.

## Reader

`patch/lsstats.c` turns the files into one period's numbers. It never writes, and like the
writer it returns -1 (nothing read) without a card or with the kill switch.

- **Days** are local day numbers (days since 1970-01-01): a listen counts, whole, on the day of
  its start on its own zone's wall clock, `(start + offset * 60) / 86400`. A play over midnight
  counts on the day it started.
- **Periods:** `LSS_WEEK` is a calendar week from `LSS_WEEK_FIRST` (1, Monday; one constant, the
  model reads it too); `LSS_MONTH` a calendar month; `LSS_LAST7` the seven days ending on the given day (first day - 6; only the Home card uses it, the page's stepper never does). `ls_stats_period(kind, day, &days)` gives the
  first day and the length, `ls_stats_step(kind, day, ±1)` the first day of the period before or
  after, `ls_stats_today()` today's day number from `localtime`.
- **`ls_stats_load(kind, day, &out)`** clears `struct ls_stats` and fills, for the period that
  holds `day`: seconds heard and listens, distinct songs, artists and albums, the period before's
  seconds and listens (for the difference), seconds per day (`day_secs`, 7 or 28 to 31 values),
  `LSS_TOP` (25) entries of each ranking, and `flags`.
- **Files read:** every month file the period and the period before touch, from the month of the
  period before's first day to the month of the period's last day (a week and the week before
  touch two months at most, a month and the one before two). `LSS_EARLIER` is set by a listen
  before the period (the period before included) in those files or an earlier `YYYY-MM` file in
  `LS_DIR`; `LSS_LATER` by a listen after it or a later file. A file counts by its name, even if it
  holds no listen.
- **Lines** are read as `parse` reads them: the magic line or a cut one, whole lines only, a line
  with a control byte other than the tab skipped, `+` lines added (more than 0) to the latest
  listen with that start in the same file. Two differences, which the writer never produces: a `+`
  line finds its listen only among the file's last `LSS_RECENT` (64) listens, and a line of
  `LS_LINE` bytes or more is skipped.
- **Keys:** a song is its path and CUE start, or its artist and title when the path field is
  empty. An artist is its tag. An album is its tag and the path's folder, so a compilation stays
  one album and two albums of one name in two folders stay two (the line has no album artist);
  without a path, its tag and the artist. An empty or `Unknown` artist or album is not counted as
  one or ranked; its seconds are in the totals and its songs in the song ranking. Keys are two
  32-bit hashes (FNV-1a and djb2) of the fields; the model uses the strings.
- **Rankings:** the songs by listens, then seconds heard; the artists and albums by seconds
  heard, then listens; a tie by the first heard. An entry keeps the byte
  offset of the line that added it; after the read only the `LSS_TOP` of each ranking are read
  again for their names: the song's title and artist, the artist, the album and the artist of
  that line, each cut to `LSS_NAME` - 1 bytes on a UTF-8 boundary. `ls_stats_path(&rank, buf, n,
  &cue)` reads that line's path and CUE start again (for a cover); -1 for an empty path field.
- **Caps** (`offsets.inc`): `LSS_SONGS` 4096, `LSS_ARTISTS` 1024, `LSS_ALBUMS` 1024 distinct
  entries a period. Past one, a new key is left out of its table and `LSS_CAPPED` is set: the
  totals, the days and the entries already in stay exact, the distinct count stops at the cap, and
  a late entry cannot be ranked. `LSS_FILE_MAX` (4 MB, some 20000 listens) bytes of a file are
  read at most, and `LSS_DIR_MAX` directory entries looked at.
- **Cost:** one `calloc` of about 176 KB (the tables, their hash slots, a 4 KB read buffer and
  one line), freed before the return; the result struct is about 20 KB, the caller's. Under the
  emulator 1036 lines (79 KB) take 4.7 M instructions, so a month file of a few hundred KB is some
  25 M instructions plus its read from the card, and two files about 100 ms or more.
- **Thread:** that is too long for a tap on the UI thread, so the page runs the load on a worker
  thread of its own (the page-owned worker pattern of [safety](safety.md) "Widgets and windows":
  the worker belongs to the page and follows its lifetime). `ls_stats_load` keeps no static state,
  so it is safe on any one thread at a time per `out`.

## Page

Drawn exclusively by LVGL (`lvstats_open` in `patch/lvstats.c` + `patch/lvgl/lvst.c`,
[lvgl](lvgl.md#listening-stats); opened from `open_page(POD_LISTENS_PAGE)` via the
[Home card](#home-card) or Settings > Library > View Stats; the retired AWTK page UI in
`patch/lspage.c` was removed, leaving shared formatting helpers and the Home card). One LVGL window
hosts both the Dashboard and the Most Played ranking (pushed in place). Stats only: the recording
switch is on Settings > Library. Always opens on Week, this week, whether recording is on or off; no
menu item or Extras row opens it.

- **Large title:** collapsing large title "Listening Stats" on the Dashboard, transitioning into the
  navbar's small title on scroll; the Ranking sub-view keeps a compact small title.
- **Head:** Week | Month segmented control, period stepper chevrons round the period's name, hero
  total (bold numbers, grey units), counts line ("96 plays · 41 songs · 17 artists") and difference
  to the period before ("… more / less than the week before", "The same as …" within a minute,
  nothing when the period before has no listen).
- **Period's name:** a month from `January %d` … (the year in the language's order); a week from the
  Podcasts dates' `Nov %d` keys: in one month the month text once round both days ("Nov 23 – 29",
  "11月23日 – 29日", "23. – 29. Nov."), else both dates.
- **Chart:** one bar a day (a week 22 px bars 38 apart, a month 6 px bars 9 apart, centred), the
  most heard day in the accent fill (white under Neutral), the others `#8A8A8A`, a day without a
  listen a 2 px `#3A3A3C` stub; "Daily average" and the weekdays (`Mon` …) or 1, 8, 15, 22, 29 under
  the bars. Holding or sliding sideways on the Week chart selects the bar under the finger and
  replaces "Daily average" with that day's date and time heard; releasing clears it back to the
  overview. Month charts take no bar inspection.
- **Most Played:** grouped card of Top Song, Top Artist and Top Album (44 px art, kind over name,
  figure ranked by, chevron; empty kinds omitted). Tapping a row pushes the Ranking sub-view in
  place on that kind.
- **States:** loading (layout kept, arrows dim), data, or empty period ("No listening this week" /
  "… this month"). Week | Month keeps the day shown when its period holds today, else its first day.
- **Load:** runs `ls_stats_load` on a page-owned worker thread (reference-counted job freed by
  whichever of worker or page finishes last, never touching UI off the main thread).
- **Model:** `tools/lspage_model.py` (`chart`, `bar_at`, `row`, `name`, `day_name`, `total`, `dur`,
  `delta`, `days_labels`, `rank_rows`, `rank_queue`).

### Ranking sub-view

Pushed in place inside `patch/lvstats.c` + `patch/lvgl/lvst.c` ("Most Played") from any Most Played
row; Back pops back to the Dashboard.

- **Head:** period's name over the **Songs | Artists | Albums** segmented control, opening on the
  tapped kind.
- **Rows:** up to `LSS_TOP` entries with rank (first three in ink), lazily decoded 44 px art
  (rounded for songs/albums, circular for artists), name, artist sub-line and primary/secondary
  figures.
- **Tap:** a song plays the shown ranking as the queue in ranked order from that song directly into
  LVGL Now Playing (`dailymix_play_paths`); an artist opens its library Albums page
  (`artists_find`, `albums_open_artist`); an album opens the library album page (`cc_find_album`,
  `cc_open_album`). A missing library match toasts "Not in Library".
- **Empty kind:** "No listening this week" / "… this month".

## Home card

A "Last 7 Days" card (the seven days ending today, today the rightmost bar; not the calendar week the
page opens on), a section of Home's list, by default the last. Drawn exclusively by LVGL via
`lshome_home` (`patch/lspage.c`) and `put_stats` (`patch/lvgl/lvhom.c`), ordered by `SECTIONS_FILE`
(`menu_home`).

- **Look:** the heading "Stats" (`m->stats_head`, 20 px ink) in the first `LHC_TOP` (44) px, then a
  72 px (`LHC_H`) settings card (`BHC_X` / `BHC_W` / `BHC_R`): "Last 7 Days" (15 px grey, `m->stats_cap`)
  over their total (22 px, `m->stats_total`, formatted by `lsp_dur`: "8 h 53 min"); at the right seven
  bars (8 px, 14 apart, 40 px at most, radius 2; the most heard day in the accent fill, white under Neutral,
  the others `#8A8A8A`, a day without a listen a 2 px `#3A3A3C` stub) and the shared chevron. Under the card
  8 px of air (`LHC_SEC_H` 124), the Daily Mix section's.
- **Pressed:** a press on `HIT_STATS` draws the card in `lvu_pal.press` until release, scroll drag, or
  Home going to the background.
- **Shown** when Settings > Home Screen > Sections > Listening Stats (below) is on
  and the history has a listen, whether recording is on or off, in the last 7 days or before them
  (`LSS_EARLIER`): an empty window shows 0 min with a stub a day. `lhc_apply` updates `lhc.shown` and
  calls `lvhome_changed()`; otherwise `lshome_home` sets `m->stats = 0`, so it takes no height.
- **Tap:** a tap on `HIT_STATS` emits `LVE_STATS` (`patch/lvhome.c`), opening the page
  (`pod_open_listens`) on Week, this week. A drag scrolls Home instead.
- **Data:** `ls_stats_load(LSS_LAST7, today)` on a worker of the card's own, never on the UI
  thread. The section's `LHC_MS` (100 ms) timer starts it (so Home's open never waits) and takes
  the result when done. The worker `calloc`s the `ls_stats` (about 20 KB; the reader's own 176 KB
  is freed inside it), copies the total, the listens and the seven days into the job and frees it.
  The job is shared as the page's (two references, the last frees it): a worker that outlives
  Home frees its own and touches no widget.
- **Cache:** the result is kept in memory across Home windows (`lhc_cache`: today's day number,
  the window's first day (today - 6), the numbers, and `listens_writes()` when the load started). Home's start
  and each return to the front show the cache at once and load again only when it is stale: no
  cache, the writer appended since (`listens_writes`, a counter `patch/listens.c` bumps on every
  append that wrote something, from any thread), or another day. A cache of another seven days is not
  shown. A failed load (no card, the kill switch, no memory) hides the card until the next return
  to the front.
- **Setting:** the **Listening Stats** row of **Settings > Home Screen > Sections** ([menu](menu.md)
  "Sections page"; its mark is the switch, `lshome_toggle`), on by default, saved in
  `/mnt/data/m1plus/home-listening-stats` (`LSHOME_FILE`: `0` off, anything else or no file on;
  listed on Settings Files). The menu reads it at start and at every return to the front.
- **Model and tests:** `home_card` (and `day_bars`, `hot_rgb`) in `tools/lspage_model.py`;
  `test/pod/lspage.py` `home_tests`. Preview: `out/preview/listens/home.png` (`preview_settings.py`
  `ls_home`).

## Limits

- The seconds heard since a play's line or its last `+` line are lost if the player is switched
  off while it is still playing (the line itself is already on the card). A pause or the queue's
  end saves them first.
- At the queue's end the seconds between the last look and the track's end are not counted (at
  most one poll interval).
- Plays below the listen rule (a skip after 20 s) add no seconds anywhere.
- Repeat one: the play before gets the seconds from its last look to its end when the time since
  that look (less the new play's position) reaches the end, within `SC_SLACK_S`. Going back to
  the start mid-track adds nothing after the last look.
- The `+` line of a play that ended at the tag reader's start waits for the next poll, and is lost
  if the player is switched off before it. A play that becomes a listen only then (its end
  extrapolated) has its line written under the hook, as the scrobble log's line is.
- Scrobbling's limits apply: a track that no timer saw has no length and is not kept, and an
  unseen pause in a stretch extrapolated to the track's end counts as heard.
- Genre, album artist and composer are not in the line. They can be looked up from the library by
  path while the file stays where it was.
- The reader counts an album by its folder: a multi-disc album kept in one folder per disc
  counts as one album per disc.
- The Home card's cache follows the writer's counter and the day, not the card: a card swapped
  for another keeps the old week on Home until the next listen, the next day or a restart.
- `Unknown` artists and albums are not ranked.
- A listen over midnight counts all its seconds on the day it started.
- The week starts on Monday (`LSS_WEEK_FIRST`), whatever the language.

### Possible improvements

- Albums by album and artist rather than by folder.
