# Radio

**Sources:** `patch/radio.c` / `radio.h` (parsers, card files, playback state machine, directory worker),
`patch/icy.h` / `icy.c` (read-only ICY metadata tap), `patch/radiopage.c` (shared helpers and entries),
`patch/lvradio.c` (stations page), `patch/lvplay.c` + `patch/lvgl/lvnow.c` (Radio Now Playing),
`patch/lvextra_pages.c` (`lvradioinfo_open`, Station Info); hooks `START_PLAYER`, `SAVE_STOP`, `SAVE_START` in
`tools/pod.py`; `ICY_CALLS` in `tools/mod_player.py`; pins `RADIO_PINS`, `AUTOCHANGE_SITE`, `NOTICE_SITES` in
`tools/pod_pins.py`.

Internet radio: My Stations (one saved list), Recently Played and the
[radio-browser.info](https://api.radio-browser.info) directory on one stations page, plus a Now Playing page of its
own. **Stock's hciplayer plays the stream**, so the DAC, wheel volume, pause and screen-off playback are stock's.

## Entries

Menu item 22, hidden by default; Extras lists it in Library. The Pod has no Radio row: its main menu never opens a
page of ours. The kill switch (`/mnt/mmc/m1plus-off` or `/mnt/data/m1plus-off`, `home_off`) is read by the menu
entry and, only while the radio owns the player, by hooks 16, 36 and 37 ([Hand-over](#hand-over)); with it they run
stock.

## Stations page

All levels share one LVGL window (`lvradio_open` / `lvradio_open_at`; the latter is Control Center's way to My
Stations, Recently Played or Search). Back stops a fetch, returns from a caption, then goes up a level to its saved
offset, and closes at the root. Below the root, a swipe from the left edge acts as Back unless selection is active.
Other LVGL pages can open over any level.

| Level | Rows |
|---|---|
| Radio | Now Playing, My Stations, Recently Played, Radio Browser |
| Radio Browser | Top Stations, By Country, By Genre; credited "Stations from radio-browser.info" (as are search results) |
| Countries / Genres | A-Z countries with stations; the 60 most used tags with their counts |
| My Stations, Recently Played (last 10), Search | station list or grid |

Search fetches `byname` once per action key, no live search. A failure caption (No Wi-Fi, Set the date first,
Directory unavailable) is a button that fetches again; "No stations" is final.

- **Now Playing row:** opens Radio Now Playing while a station is connecting, playing or paused; otherwise it
  toasts "No radio is playing" and starts nothing.
- **List or grid** is one choice for all station lists, `/mnt/data/m1plus/radio-view` (`1` grid). Online levels
  toggle it in the navbar; My Stations and Recently Played in their "..." card.
- **My Stations** is `favourites.m3u` in file order, new stations appended. Its "..." card has **Edit**, **Add by
  URL**, **Import from Card**, Grid / List. A long press offers **Remove from My Stations**.
- **Edit** is [select mode](lvgl-lists.md#select-mode) with `m1_sel_t` ([selmode](selmode.md)), a Delete pill and a
  reorder grip per row. It shows the list and returns to the grid without writing the view file.
- **Reorder** writes on drop (`rd_fav_move`), only if the file still equals the shown list; a failed write restores
  the row.
- **Delete** asks, then removes per marked row the file row of the same name, address, info and occurrence, so an
  unmarked twin stays. A replaced file whose folder sync failed counts as written. A list changed from outside (Now
  Playing's sheet) ends the mode.
- **Add by URL:** an `http(s)://` address with a valid host and no `|`, `}` or space (`rd_playable`), then a name
  (default: the host). Full at 300 stations or `RD_FETCH_MAX` bytes.
- **Import from Card** appends the stations of every `.m3u`, `.m3u8` and `.pls` in `/mnt/mmc/Radio` (64 files at
  most) not yet listed, up to 300, in one write. The user's files are never modified.
- **Recently Played**'s "..." has Grid / List and **Clear History** (asks first).

## Directory

`rd_fetch` runs one libcurl worker, ended by Back through a cancel flag, against
`https://all.api.radio-browser.info` with the Podcasts CA bundle: 10 s to connect, 30 s in all, 256 KB cap (a cut
answer is used up to its last whole row). See [network](network.md).

- **Guards**, in order: Wi-Fi, a valid clock, the CA file. The radio's own logo job is ended first. A podcast
  refresh, search or art job is never cut short (the page waits about 20 s, then "Directory unavailable"). A podcast
  download is no job and runs beside it.
- **Retries:** network or TLS failures and HTTP 5xx twice more, 1 s then 2 s later, each on a fresh handle so the
  round-robin name can reach another mirror. 4xx, the size cap and a cancel are final. The opt-in log
  `/mnt/mmc/m1plus-log` records a failed fetch.
- **Endpoints** are CSV, not m3u, which has no country, codec or bitrate. Station lists are ordered by votes,
  100 rows, broken ones hidden; `url_resolved` is preferred.
- Lists hold at most 300 rows; names are cut at 120 bytes.

## Card files

| File | Contents |
|---|---|
| `/mnt/mmc/Radio/favourites.m3u` | My Stations: `#EXTM3U`, per station `#EXTINF:-1,NAME`, optional `#M1+:country<TAB>codec<TAB>bitrate`, the address. Rewritten whole and atomically; never when it would hold over 300 rows |
| `/mnt/mmc/Radio/*.m3u`, `*.m3u8`, `*.pls` | the user's own playlists, read only by Import from Card; `.pls` `FileN=` / `TitleN=` match by N |
| `/mnt/mmc/Radio/.logos/<hash>.jpg` | a station's logo (hash of its favicon address), at most 192 px; `<hash>.no` means none to be had; past 400 files the folder is emptied |
| `/mnt/data/m1plus/radio-recent` | the last 10 stations, newest first |

## Station logos

The page starts the logo worker for rows in view, one at a time, never beside the directory fetch or a podcast job.
It shrinks JPEG and PNG through the Podcasts cover code and renames the result into place. Other formats, errors and
oversized answers leave `<hash>.no`; a card that refuses the marker stops new logo downloads for the session.

## Playing

`rd_play` refuses addresses that are not `http(s)://` or contain `|` or `}` (hciplayer splits its fields on them).
It copies the list (previous and next step along it) and stops stock's player unless the radio already runs (local
music holds the PCM).

The start (`rd_begin`) does what stock's own start does:

1. Ready the output as stock does. The built-in DAC also needs power, PCM mode, mute off and the device volume, or
   hciplayer is silent. A USB DAC keeps its own; Bluetooth needs only the output selector.
2. If stock's Multiple Speed is not 1x, send 1x (a live stream). The mode is never written, and is sent back after
   the stop. A podcast's speed override writes the same variable; the radio only reads it.
3. Keep the start from asking the play queue, send the URL, unmute again.

**Stop, not Pause:** a live stream cannot hold a position, so Stop is `mclStop()`, which waits for hciplayer's exit
reply and is safe in any state.

### ICY metadata

Stock hciplayer already requests `Icy-MetaData: 1` over HTTP and HTTPS. The tap hooks two pinned calls, MPlayer's
`mp_msg("\nICY Info: %s\n", ...)` (`0x4bfb80`) and FFmpeg's `av_opt_set(..., "icy_metadata_packet", ...)`
(`0x50379c`), copies the raw packet to `/tmp/m1plus-icy` (`icy_record`) and always forwards to stock unchanged.

- **Only while radio plays:** `rd_begin` writes a fresh mark (new `gen`); stop, error, local handover and boot
  unlink it. Local playback pays zero writes, and the kill switch skips publishing.
- The reader retries while `seq != seq_end` and ignores a stale `gen`. `rd_icy_parse` handles unescaped
  apostrophes and CP1252 fallback, ignores empty titles and the station's name, and splits "Artist - Title". A
  packet with no `StreamTitle` keeps the track; an empty one clears it.
- Split metadata shows the title over the artist; otherwise the station's name over the text, on Now Playing, the
  mini bar and the lock screen (`rd_meta_head` / `rd_meta_sub`). State words take precedence.

### What the tick reads

`rd_poll` is the engine's own timer (500 ms, 2 s with the screen off), alive only while a station is connecting,
playing or paused. It holds standby and auto power-off (paused lets the player sleep, as paused music does) and
reconciles with stock: hciplayer's running flag, its socket (gone or changed means a restart), stock's play status
and whether hciplayer answers `playing`. The first 1.5 s after a start are not read.

### State table

The table is `RD_TABLE`, a pure function `rd_step(state, event, tries, wifi)`. Running means Connecting, Playing or
Paused.

| Event | Idle | Connecting | Playing | Paused | Error | Stopped |
|---|---|---|---|---|---|---|
| Play (tap, station switch, previous / next) | Connecting | Connecting, restart | Connecting, restart | Connecting, restart | Connecting | Connecting |
| Bad address ("Unsupported address") | Error | Error, stop | Error, stop | Error, stop | Error | Error |
| Start failed ("Player not ready", "Could not start") | Error, stop | Error, stop | Error, stop | Error, stop | Error, stop | Error, stop |
| Stop | stays | Stopped | Stopped | Stopped | Stopped | stays |
| Local track starts | stays | Stopped | Stopped | Stopped | stays | stays |
| Reroute (output changed) | stays | Connecting, restart | Connecting, restart | Paused, restart | stays | stays |
| Reroute paused | stays | Paused, restart | Paused, restart | Paused, restart | stays | stays |
| Heard (hciplayer playing) | stays | Playing | stays | Playing | stays | stays |
| Paused (stock status) | stays | Paused | Paused | stays | stays | stays |
| Resumed | stays | stays | stays | Playing | stays | stays |
| Ended (flag cleared, socket gone) | stays | Connecting once per play, retry after 1 s; else Error "Could not connect" | Error "Playback ended" | Error "Playback ended" | stays | stays |
| Stall (not playing for 10 s) | stays | stays | Connecting once per play; else Error "Stream stalled" | stays | stays | stays |
| Time-out (Connecting 20 s) | stays | Error "No response" | stays | stays | stays | stays |
| No Wi-Fi | Error | Error, stop | Error, stop | Error, stop | Error | Error, stop |

- **Start with Wi-Fi down** makes no attempt and no stop, so local music keeps playing; list and position are kept.
  Ended, Stall and Time-out with Wi-Fi down also give "No Wi-Fi".
- **Restart allowance:** one per play, reset by a new Play and after 60 s of playing. A Reroute never counts.
- A hardware or stock Stop key looks like Ended ("Playback ended"; Play retries). If stock says stopped while
  hciplayer says playing, the audio wins.
- Screen off, a closed page and sleep change nothing.
- Invariants (tested): Stop works from every state and is idempotent; every running state has an exit; a play tap
  works from every state; local playback always wins without waiting for the timer; never two streams.

## Output changes

Stock stops and restarts its player around every output change (jacks, USB, Bluetooth, standby wake). Hook 18
([payload](payload.md)) turns that pair into a Reroute:

- **Stop half:** with a station running, only `mclStop()`; stock's saved status and notifications are skipped, so
  nothing of stock's restarts later.
- **Start half:** the same station restarts on the new output. Stock restarts local music paused after a switch
  (ear safety), so the station is then left Paused. A plain Reroute keeps it playing and re-pauses a paused one.
- After a standby wake the restart probably precedes the network, so the retry and error words apply. A stop with
  no start (Bluetooth linking) reads as Ended at the next tick, as does a reconfigured hciplayer.

## Hand-over

Hook 16 ([payload](payload.md)) intercepts every local track's start: with the radio running it sends `mclStop()`,
sets Stopped and resumes stock, with no widget or timer call (it may run off the UI thread). Our own play paths
reach it too.

Hook 36: `mcl_tidalStartPlayer` leaves stock's play type and position on the local queue, so when hciplayer exits,
stock's idle pass (`mclAutoChange`) would take it for the local track's end and play the next queue song, one per
failed station. `rd_auto_change` skips that while the radio owns the player (any state but Idle, no local track
since).

Hook 37: hciplayer touches `/tmp/notfile` or `/tmp/notsupport` when a stream does not open, and home's timer turns
it into a modal "File Not Found"; retries stacked dialogs that could stick. `rd_notice` removes the marker under
hook 36's condition, and the radio shows its own words. A leftover marker is removed when a local track takes over.
Hooks 36 and 37 run stock with a kill switch present; outside the radio they also serve
[the queue](queue-missing.md).

## Now Playing entries

While a station connects or plays or is paused, every Now Playing entry opens Radio Now Playing: our navbar buttons
and mini bar, the Home menu row, stock pages' button (hook 17, `rn_backtoplayer`) and hook 10
([payload](payload.md)). A failed open gives stock's player. The Home mini bar keeps a stopped station: a tap on
play restarts it. The Pod's own tracks open its own screen.

## Radio Now Playing

A mode of LVGL Now Playing (`LVN_RADIO`, [lvgl-player](lvgl-player.md#now-playing)). The second line shows the
state or error, ICY text, or country, codec and bitrate. The "..." sheet has **Add to / Remove from My Stations** and
**Station Info**. There is a LIVE divider and one button (Stop while connecting or playing, else Play; a tap while
Paused resumes), no volume slider, elapsed time or star. The page owns no playback.

## Station Info

The sheet's **Station Info** (`sinfo_open` -> `lvradioinfo_open`): the addresses, directory fields, source ("Radio
Browser" with `#M1+:` info, else "Imported"), status and live ICY title. The station is the engine's when the page
opens. Read only; Back returns to Now Playing.

## Safety

- The engine's timer is the only one outside a page and exists only while a station runs.
- No process is started; nothing goes to `/tmp` but the logo download and `/tmp/m1plus-icy`.
- Stock calls are pinned in `RADIO_PINS` with a stock fallback; the two ICY calls always call stock.
- The volume is the DAC's own; there is no soft volume.
- `mclStop` blocks the calling thread until hciplayer answers, as stock's own stop does.

## Limits

- Media keys outside our pages act on stock's player; a hardware Play/Pause while the radio plays may start a track,
  which stops the radio.
- Non-ICY metadata (chained Ogg comments, HLS ID3) is not read.
- A local song's position is not kept once the radio starts.
- A caption keeps the large title.
