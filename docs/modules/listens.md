# Listening Stats

**Sources:** `patch/listens.c`, `patch/listens.h` (the writer), `patch/scrobble.c` (the listen, the
setting), `patch/lsstats.c`, `patch/lsstats.h` (the stats reader), `tools/listens_model.py` (the
reader's model), `patch/lspage.c` (the page and the Home card), `tools/lspage_model.py` (their bitmaps and texts);
constants `LS_PATH`, `LS_LINE`, `LS_RETRY`, `LSS_*` and `LSH_*` / `LSC_*` / `LSR_*` / `LHC_*` in `offsets.inc`.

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
  difference plus the time of day, no `tm_gmtoff`), so a reader can rebuild the local hour.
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

`m1plus_listens` (`tools/pod_pages.py` `LISTENS_PAGE`, `patch/lspage.c`), a cards page of three
own card types (`LsHead`, `LsChart`, `LsRow`; geometry `LSH_*`, `LSC_*`, `LSR_*`). Stats only: the
recording switch is on Settings > Library. Opened by the [Home card](#home-card)
(`pod_open_listens`) and by Settings > Library > View Stats, always on Week, this week, whether
recording is on or off; no menu item or Extras row opens it. Back returns to where it was opened
from (`open_page`'s stack).

- **Large title:** the layout's first item is `BigTitle` (`tools/pod_pages.py`; `TITLE_ITEM_H` 60 in
  `tools/pod_settings.py`, in place of the top spacer): the view `pod_title` holding
  "Listening Stats" (`pod_title_t`, `pod_ui.large_title`, the Songs page's heading). The cards
  builder hides the navbar's small title when a page starts with it. `lsp_title_update` (bound to
  the scroll view's `EVT_SCROLL` / `EVT_SCROLL_END` by `grid_scroll_bind`) shows the small title from
  `SG_COLLAPSE` on (`m1_title_gone`) and the fade while the list is scrolled; without the scroll
  events the small title stays shown. The ranking page keeps its small title.

- **Head** (`pod_lshead`, a sensitive view that takes its own touch): Week | Month
  (`m1_segmented`, painted in its `EVT_BEFORE_PAINT`), the stepper (chevrons from
  `m1_make_chevron`, the left one mirrored, `#3A3A3C` and inert when the arrow cannot move) round the
  period's name, then the total (bold numbers, grey units: the translated `%d h %d min` cut at its
  `%d`s, the minutes two digits; `%d min` under an hour), the counts line ("96 plays · 41 songs ·
  17 artists") and the difference to the period before ("… more / less than the week before",
  "The same as …" within a minute, nothing when the period before has no listen).
- **Total's baseline:** the head's `EVT_BEFORE_PAINT` draws the total's runs itself
  (`canvas_draw_text_in_rect` in the styles of the hidden labels `pod_ls_n0/u0/n1/u1`, the numbers'
  face from `ly_title_face`). Each run's rect is its px high, so the label's middle alignment adds
  nothing, and its top is `LSH_NUM_ASC` / `LSH_UNIT_ASC` above `LSH_BASE`. Those are the fonts'
  `trunc(ascender * px / (ascender - descender))`, the same in `default.ttf` and `lyrics.ttf`.
  Labels of two sizes placed by their centres do not share a baseline: a label centres its line
  box, which puts the baseline `trunc(0.769 px) - px / 2` below the centre (+12 at 46 px, +5 at
  20 px).
- **Period's name:** a month from `January %d` … (the year in the language's order); a week from the
  Podcasts dates' `Nov %d` keys: in one month the month text once round both days ("Nov 23 – 29",
  "11月23日 – 29日", "23. – 29. Nov."), else both dates.
- **Chart** (`pod_lschart`): a card bitmap with one bar a day (a week 22 px bars 38 apart, a month
  6 px bars 9 apart, centred), the most heard day in the accent fill (white under Neutral), the others `#8A8A8A`, a day without a listen
  a 2 px `#3A3A3C` stub; "Daily average" (the period's seconds over its days) and the weekdays
  (`Mon` …) or 1, 8, 15, 22, 29 under the bars.
- **A day's bar** (a week only; the chart is a sensitive view; `lsp_chart_down` / `_move` / `_up`,
  `EVT_POINTER_ABORT` too): a press arms a `LSP_HOLD_MS` (150 ms) timer and changes nothing, so a
  scroll that starts on the chart does not flash. When it fires (`lsp_hold_tick`), or at once when
  the finger slides sideways past `SC_DRAG_PX`, the bar under the finger is selected: the nearest by
  x anywhere on the card (each bar owns its 38 px pitch; beside the bars the first or last;
  `lsp_bar_at`), following the finger as it slides. While a day is selected, its bar is in the
  accent fill (white under Neutral; a stub too) and every other bar `#8A8A8A` (stubs `#3A3A3C`).
  "Daily average" and its value become the day's date (the lock screen's `W, MMM D` format as
  translated, with the `Sun` and `Nov` names: "Sun, Nov 29", "11月29日 周日") and its time heard
  ("0 min" without a listen). The release, an abort, a mostly vertical move (`SC_DRAG_PX`, the
  list's scroll), the window going to the background (`lsp_on_background`) and every load clear it
  back to the overview (`lsp_chart_end`). Only the header line's two labels and the chart bitmap
  change. A month's chart takes no touch: a press on it only scrolls the list.
- **Most Played** (`pod_sec0`, `pod_lsrow0..2`): song, artist, album, the first of each ranking:
  its 44 px art, the kind over the name, the figure it ranks by (the song's plays, "%d plays";
  the artist's and the album's time heard) and a chevron. A kind with no
  entry hides its row; each row's bitmap has the card's corners where it is the first or last row
  shown and a hairline unless it is the last. A tap opens the ranking page on that kind (below).
- **Pressed row:** from the press to the release, an abort (the list takes the drag) or the
  background, the row's bitmap is baked again (`lsp_press`, `lsp_bake_row`) with the card fill
  `RAISED_RGB` `#2C2C2E` (`LSP_PRESS_GREY`, blue 2 above; the Settings cards' pressed piece and
  `patch/lupick.c`'s), its corners in the alpha and its hairline as at rest. The rows' art is kept
  for the bake in a heap buffer (`lsp.arts`, 3 x 44 px squares, the window's) with each row's
  corners and art result (`rtop`, `rbot`, `rart`). No accent.
- **Art** (UI thread, as a load lands): a song's album from its path (`ls_stats_path` on the worker,
  then `fo_album_of`), then the cover cache (`cc_key_of` the line's artist and album, else
  `cc_album_rep_key`), box-decoded to 44 px and cut with a 4 px radius; the artist's photo from the
  Artists page's `-44` file (`ap_lookup`), cut to a circle in the bitmap's alpha (`ap_circle`), else
  `ap_placeholder`. Without a cover, `albumcover_s` decoded the same way.
- **States:** loading (the layout kept, the period's name, no numbers, a blank chart, rows emptied,
  both arrows dim); data; an empty period (the chart stays with a stub a day and a 0 min average,
  over "No listening this week" / "… this month", `pod_note0` / `pod_note1`, in place of Most
  Played; the total reads 0). The page opens on Week, on
  today's period; the choice is not kept. Week | Month keeps the day shown when its period holds
  today, else its first day.
- **Load:** `lspage_show` (from `page_refresh`: the open and each return to the front) starts a job:
  a `calloc`'d struct (the `ls_stats`, the top song's and album's paths, a generation, two references)
  and a detached `pthread`. The worker fills it, sets `done` and lets go of its reference; a 100 ms
  timer of the page takes the newest job when `done`, renders it and keeps it as the shown one. A
  newer start, or the window's destroy, lets go of the page's reference: whoever is last frees the
  job, so a worker that outlives the page frees its own and touches nothing else. The worker never
  touches a widget. No worker (`pthread_create` failed) leaves the loading state.
- **Bitmaps:** `tools/lspage_model.py` (`chart` with its held day, `bar_at`, `row` with its
  pressed fill, `PRESS`, `HOLD_MS`, and the texts: `name`, `day_name`, `total`, `dur`, `delta`,
  `days_labels`); `test/pod/lspage.py` compares the payload with it (`title_tests` the large title).
  Preview: `preview_settings.py` (`out/preview/listens/page.png`: week with the large title, month,
  a held day, a pressed row, loading, empty).

### Ranking page

`m1plus_lsrank` (`LSRANK_PAGE`, the `lk_*` part of `patch/lspage.c`), titled "Most Played"; a Most
Played row's tap opens it (`lsp_open_rank`, `pod_open_lsrank`; `open_page` calls `lsrank_show`).

- **Head** (`pod_lkhead`, `LKH_*`): the period's name as the dashboard writes it (grey, a group
  caption's size), under it Songs | Artists | Albums (`m1_segmented`, the dashboard's look, at
  `LKH_SEG_Y`), opening on the tapped kind.
- **Rows** (`pod_lklist`, `LKR_*`): the ranking as the reader returns it (up to
  `LSS_TOP`), on black: the rank (the first three in ink, the others grey), the 44 px art, the name
  and the sub line (a song's or an album's artist; an artist's name alone, centred), each cut to the
  room the row's two figures leave: the one its kind ranks by in ink (a song's plays, "%d plays";
  an artist's or an album's time heard) and the other grey under it; a `#333333` hairline
  under each row but the last. No progress bar, no accent colour.
- **Tap:** a release on a row, within `SC_DRAG_PX` of the press (`m1_tap_near`; an abort cancels it), on the row the press began on (`lsk_row_at`, the scroll offset included); no pressed look, no sheet, no long press. A song plays the shown ranking as the queue in ranked order from it (`dailymix_play_paths`, the Daily Mix's start: songs whose file or library row is gone are left out; the paths are the worker's, so a tap before they are read does nothing). An artist opens the library's Albums page of that artist (`artists_find`, `albums_open_artist`, Cover Flow if that window will not open; a joined name Split Artists cuts is not matched). An album opens the library album of that name (`cc_find_album`, `cc_open_album`; the library lists one album a name, so the artist is not used). No match (the tapped song's file gone or never read, a name the library lacks): the toast "Not in Library" and nothing opens.
- **Data:** the tap copies the dashboard's shown `ls_stats` into a job of the page's own (the
  dashboard's job goes with its window). A worker reads the songs' paths again (`ls_stats_path`,
  for their albums' covers); the job is shared as the dashboard's is (two references, the last
  frees it). Switching the kind reads nothing again.
- **Paint:** one view sized to its rows (`virtual_h` set to the visible items' sum, the scroll
  position back at the top on a switch); its `EVT_BEFORE_PAINT` paints only the rows in view, one
  pass per text style (`LK_STYLES`, hidden labels). Names and sub lines are the grid's tiles
  (`grid_set` / `grid_text`: cut once).
- **Art:** `lsp_art` (the dashboard's lookup) on a 30 ms timer, one row a tick, the rows in view
  first, none while the list moves; a song's waits for its path. A song's or album's art is cut
  with a `LSR_ART_R` radius in the alpha (`lsk_round`), an artist's comes round. At most `LSS_TOP`
  bitmaps of 44 px (some 190 KB); a kind's are dropped when another is shown, and made again.
- **Empty kind:** "No listening this week" / "… this month" (`pod_note0` / `pod_note1`) in place
  of the rows.
- **Model and preview:** `rank_alpha`, `rank_rows`, `rank_row_at`, `rank_queue` in `tools/lspage_model.py`;
  `test/pod/lspage.py` `rank_tests`; `out/preview/listens/rank.png`.

## Home card

A "Last 7 Days" card (the seven days ending today, today the rightmost bar; not the calendar week the page opens on), a section of Home's list, by default the last (the `lhc_*` part of `patch/lspage.c`; the
section `pod_lsweek`, `tools/pod_ui.py` `lsweek`, after the Recently Played shelf unless the Sections page ordered it elsewhere; `LHC_*`).

- **Look:** the heading "Stats" (`pod_lw_head`, the Recently Played shelf's label: 20 px
  ink at `SH_HEAD_X`, `SH_HEAD_TOP`, painted by stock in the player's language) in the first
  `LHC_TOP` (44) px, then a 72 px settings card (`#1C1C1E`, `BHC_X` / `BHC_W` /
  `BHC_R`): "Last 7 Days" (15 px grey, `pod_lw_cap`) over their total (22 px, the bold face from
  `ly_title_face`, `pod_lw_total`, the page's `lsp_dur` format: "8 h 53 min"); at the right seven
  bars (8 px, 14 apart from x 168 in the card, 40 px at most, radius 2; the most heard day in the
  accent fill, white under Neutral, the others `#8A8A8A`, a day without a listen a 2 px `#3A3A3C`
  stub) and the shared chevron at `LIST_CHEV_X`. The card and the bars are one `BHC_W` x 72 bitmap
  (`lhc_bake`, the chart's `lsp_daybars`), blitted with the chevron in the section's
  `EVT_BEFORE_PAINT`; the section's background is clear. Under the card 8 px of air (`LHC_SEC_H`
  124), the Daily Mix section's.
- **Pressed:** a press on the card bakes it again in the pressed card fill (`lhc_press`, the
  page's rows' `#2C2C2E`, corners in the alpha, the bars as they were) until the release, an abort
  (the list's scroll) or Home going to the background.
- **Shown** when Settings > Home Screen > Sections > Listening Stats (below) is on
  and the history has a listen, whether recording is on or off, in the last 7 days or before them (`LSS_EARLIER`): an empty window shows 0 min
  with a stub a day. Otherwise hidden and insensitive (`menu_lsweek`, the shelf's `mn_section`),
  so it takes no height.
- **Tap:** a press and a release within `SC_DRAG_PX` (`m1_tap_near`), both on the card, open the
  page (`pod_open_listens`), which opens on Week, this week. Never consumed: the list takes every
  drag.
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
- Ranking rows take no tap.

### Possible improvements

- A ranking row's tap: play the song, or open its album or the artist.
- Albums by album and artist rather than by folder.
