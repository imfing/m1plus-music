# Listening Stats

**Sources:** `patch/listens.c` / `.h` (writer), `patch/scrobble.c` (the listen, the setting), `patch/lsstats.c` /
`.h` (reader), `patch/lvstats.c` + `patch/lvgl/lvst.c` (the page), `patch/lspage.c` (shared helpers, Home card),
`tools/listens_model.py`, `tools/lspage_model.py`; `LS*` constants in `offsets.inc`.

Every listen of a local song is kept on the card, with the seconds actually heard. The page shows a calendar
week's or month's totals, time per day and top songs, artists and albums. No hook of its own: the listen is
[Scrobbling](scrobble.md#a-listen)'s poll and rule, judged separately from the scrobble log.

## Setting

Settings > Library > **Listening Stats** switch (`ACT_LISTENS`), on by default, with **View Stats**.
`/mnt/data/m1plus/listening-history`: `0` is off, anything else or no file on (listed on Settings Files). Off
stops recording after writing the seconds heard so far; kept files stay and the page and Home card still show
them. Read and switch-change rules: [scrobble](scrobble.md#settings).

## What is kept

- **Local songs only:** a path starting with `/` that is not a podcast, an audiobook or a server track (in the
  Subsonic queue map, or under the download folder, streamed or downloaded).
- Unlike the scrobble log, an empty or `Unknown` artist is kept.

## Files

`/mnt/mmc/.m1plus/listens/YYYY-MM`, one file per **local** calendar month of the play's start, so the data
follows the library.

```
M1L1\n
<start>\t<zone offset, minutes>\t<heard s>\t<length s>\t<artist>\t<album>\t<title>\t<path>\t<track>\t<CUE start>\n
+<start>\t<more heard s>\n
```

- **A listen is a line of eight fields or more.** New fields go only at the end and a reader ignores what it does
  not know, so the magic stays `M1L1`. Missing track and CUE start are 0.
- **start** is Unix time (scrobble's pinned start); **zone offset** is minutes east of UTC at the start.
- The line is written at the listen with the seconds heard so far; a **`+` line** adds later seconds, at a pause,
  stop or end of the play, into the same file even across a month boundary. A reader adds each to the latest line
  with that start. The tag-reader hook writes no file: a play that ends there has its `+` line written by the
  next poll.
- **path and CUE start** together name a song (a CUE image's tracks share one path). An over-long path, or one
  with a control byte, is an empty field. Tags are scrobble's copies.
- **Write:** one `open(O_APPEND)` + `write` + `fsync` + `close`; files are never rewritten. A file not ending in a
  newline (a cut write) first gets `\x18` and a newline, so a reader drops the cut line and keeps the new one.
- **Not written, tried again:** unset clock, no card, kill switch, failed write.

## Reader

`patch/lsstats.c` turns the files into one period's numbers (`ls_stats_load`, `lsstats.h`). It never writes, and
returns -1 without a card or with the kill switch. `tools/listens_model.py` is its model (`parse`, `stats`), and
the test compares the two on generated ledgers.

- A listen counts whole on the day of its start on its own zone's clock. Weeks start on Monday
  (`LSS_WEEK_FIRST`); `LSS_LAST7` (the seven days ending today) is used only by the Home card.
- **Keys:** a song is path and CUE start (artist and title without a path); an artist is its tag; an album is
  its tag plus the path's folder, so compilations stay one and same-named albums in two folders stay two. Empty or
  `Unknown` artists and albums are not ranked, though their seconds count.
- **Rankings:** songs by listens then seconds; artists and albums by seconds then listens.
- **Caps** (`LSS_*` in `offsets.inc`): past the entry caps a new key is left out and `LSS_CAPPED` is set; totals
  stay exact. A `+` line finds its listen only among the last `LSS_RECENT`, and file size and line length are
  bounded.
- **Thread:** a load is too slow for a tap, so the page and the card each run it on a worker thread of their own
  ([safety](safety.md) "Widgets and windows"). `ls_stats_load` keeps no static state.

## Page

An LVGL page (`lvstats_open`), from the [Home card](#home-card) or View Stats; no menu or Extras row. It always
opens on this week. It holds a Week | Month switch, a period stepper, the total with counts and the difference
from the period before, a bar per day (holding the Week chart inspects a day) and a Most Played card. A row there
pushes the ranking in the same window (Songs | Artists | Albums); a song plays the ranking as the queue from
that song (`dailymix_play_paths`), an artist or album opens its library page, and a missing match toasts "Not in
Library". The job is reference counted and the worker never touches UI.

## Home card

A "Last 7 Days" card on Home (`lshome_home`, `put_stats` in `patch/lvgl/lvhom.c`): total and seven bars; a tap
opens the page.

- **Shown** when Settings > Home Screen > Sections > Listening Stats is on (`home-listening-stats`, `0` off,
  default on; [menu](menu.md)) and the history has any listen up to now, so an empty week shows 0.
- The load runs on a worker started by the section's timer, never delaying Home's open. A worker that outlives
  Home frees its own job and touches no widget.
- The result is cached across Home windows and reloaded only when the writer appended (`listens_writes`) or the
  day changed. A failed load hides the card until the next return to the front.

## Limits

- Seconds since a play's last line are lost if the player is switched off while still playing, and up to one poll
  interval at the queue's end. A `+` line waiting for the next poll is lost likewise.
- A skipped play below the listen rule adds no seconds.
- Scrobbling's limits apply: a track no timer saw is not kept, and an unseen pause can count as heard.
- Genre, album artist and composer are not in the line.
- An album is counted per folder, so a disc-per-folder album counts once per disc.
- The Home card's cache does not notice a swapped card until the next listen, day or restart.
- Possible improvement: albums by album and artist rather than folder.
