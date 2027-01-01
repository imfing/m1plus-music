# Podcasts

**Sources:** `patch/lvpods.c` (the page, all levels), `patch/podcasts.c` / `podcasts.h` (shared helpers, entries,
settings), `patch/pcmodel.c` (model, resume, speed, order), `patch/pcregion.c` + `tools/pcregion.py`,
`patch/pcdetail.h` (episode page layout).

The pages, their controls and playback. The card files, feeds, the network worker and downloads are in
[podcasts data](podcasts-data.md). The Pod interface exposes Podcasts too.

## Pages and controls

All levels are one LVGL window with a stack of levels and their offsets (`podcasts_open`, `podcasts_goto`). A show
or episode that is gone leaves for the level under it. Below the root, a swipe from the left edge goes back one
level unless selection is active. In front, the page reads the card again when the network worker moved on.

- **Shows:** the refresh line, Continue Listening, a grid of the first 10 shows (**See All (N)** opens all), and
  rows for Discover (while Podcast Discover is on), Downloaded, Subscriptions and Saved.
- **Refresh:** the line is a status only. **Refresh All** is the first row of the Shows "..." card (then Import from
  Card while there is something to import, then the order). While refreshing, that row is **Cancel**
  (`pn_cancel(PN_K_REFRESH)`), a banner also offers Cancel, and the result is a toast.
- **Captions** (`pg_caption`): "Updated 2d ago" is the newest episode's date, never the refresh's; "Refreshed" is
  used by the Last Refreshed order or with no episode. A never-refreshed subscription shows this session's failure;
  a show with no feed is "Local".
- **Order** (from two shows): Latest Episode (default), Title, Last Refreshed; the ticked one again reverses.
  `pc_scan_shows` applies it (`podcasts-sort`), so every list and the iPod level agree; Export OPML is by title. A
  show without the date is last both ways.
- **Show page:** metadata, a Latest Episode pill (always the newest), then 20 episodes in the show's order and a
  **See All** row. A body tap opens the episode; the pill plays, downloads, pauses, resumes or retries by state.
  Lengths come from the feed's `d=`, minutes rounded up, and are left out without one.
- **Episode page:** date, title, the show row (back to the show; a preview's episode returns to the preview), the
  action pill with progress ring, notes, and a "..." with Save, Mark, Play, Remove Download.
- **Show "..." sheet** (`pg_rows_show`, eight rows at most): Playback Speed, **Episode Order** (saved at once; a
  failed save toasts `Storage unavailable`), **Filter**, Refresh Feed, Select Episodes, Mark All as Played,
  Pin / Unpin Show (not in a preview), Unsubscribe.
- **Select mode** ([selmode](selmode.md)): Show and All Episodes, Downloaded (Delete) and Subscriptions
  (Unsubscribe). The playing file is kept. Deleting clears resume and played state; unsubscribing keeps local files.
- **Long press** (`lpc_hold`) opens a sheet on an episode cell (`lpc_ep_sheet`), an In Progress row, a Downloaded,
  Saved or Continue Listening item (the episode-file sheet, `lpc_dl_sheet` / `lpc_cont_sheet`) and a show tile or
  row (`lpc_tile_sheet`, `pg_rows_tile`; Play Latest is the newest episode on the card whatever the order).
  - None in select mode, in a preview, on the episode page, while a sheet or banner is up, or on Discover and
    search levels.
  - A sheet keeps its subject by show hash and episode key, not row index, and finds it again at the act and after a
    confirm, so a list moving under it cannot redirect the act.
  - Remove Download asks, but not for the playing file, which it keeps (toast); it forgets resume and played state.
- **Home pin** ([pins](pins.md) "Show pins"): `podcasts_open_show(hash)` opens the show, Back leaving to Home; a
  show that is gone answers -1. `podcasts_play_latest(hash)` plays without the page. Unsubscribing drops the pin.
- **Saved episodes** are stock `myfav` records, with no separate database. Now Playing's favourite is that bookmark
  for podcast paths.
- **Subscriptions** import and export OPML and `Podcasts/subscriptions.txt` (one http(s) feed URL per line, `#`
  comments).

### Search level

Only while Podcast Discover is on: the Shows globe, Discover's magnifier, or pulling down on Shows or Discover. It
takes directory terms, feed URLs and Apple Podcasts links. A result with no feed is "Not available". Results open a
preview; previews do not play remote episodes. Subscribe creates the show folder and metadata. Back returns where
the search was entered, with its results.

The preview's picture is the feed's channel image as a thumbnail; if that cannot be fetched or decoded, the store's
`artworkUrl600` (a typed feed address, OPML or Deezer result has no fallback). Subscribe keeps it as `cover.jpg`; a
later refresh never replaces a cover.

## Discover

Apple's top 25 charts for the Podcast Region (`rss.marketingtools.apple.com`), Shows | Episodes by a segmented
control.

- Charts are kept in memory for the session only; a region change asks again. A **404 or empty answer for a region
  other than the United States silently asks the US chart**, and the grey line names the storefront shown. A failed
  chart is asked again only by a tap or re-entry.
- A row opens the show's preview (iTunes lookup of the id in the chart's store, then the feed). A show with no feed
  is remembered for the session as Not available; other failures toast "Can't subscribe: why".
- An episode row also opens the episode over the preview. The store record is matched to a kept feed item by
  enclosure URL, else publish minute, else title (leading number and case ignored). `episodeGuid` is not the feed's
  guid. Only the 20 kept items can match; no match leaves the preview.

## Region

`patch/pcregion.c`: 34 storefronts, saved as two capital letters in `/mnt/data/m1plus/podcast-region` (anything else
is Automatic). Automatic takes the UI language's country, and for English and Spanish the Settings time zone's,
unless that is stock's default (Shanghai), else the US. The region drives the directory search (`country=`) and
charts; a typed Apple link's lookup has no country, a chart row's uses the chart's store.

## Podcast Directory

Where search and the lookup by id go: **Apple Podcasts** (default) or **Podcast Index** (`ACT_PCDIR` 137, picker
`m1plus_podcastdirectory`, file `/mnt/data/m1plus/podcast-directory`, `1` is Podcast Index). Both keyless; exactly
one is asked.

- **Search:** `https://api.podcastindex.org/search?limit=25&term=<term>`, the store's shape; no region.
- **Pictures:** Podcast Index names the feed's own picture (up to 3000 px, 2 MB), fetched up to 2 MiB and shrunk, so
  a search downloads a few MB. Lookup by id is `.../lookup?entity=podcast&id=<id>` of the chosen directory.
- **Charts stay Apple's** (Podcast Index has no keyless chart), with their lookups and episode match.
- After a change of choice the search level shows the new directory's rows or none (`lpc_srch_dir_sync`).
- Both refuse a User-Agent that does not name the application, so requests carry `NET_AGENT`.

## Settings rows

**Library > Podcasts** (`PCSET_PAGE`). Every tap saves first and only then changes the control.

- **Podcast Discover** (`ACT_PCSEARCH` 34, `/mnt/data/m1plus/podcast-online-search`, `0` off, default **on**): off
  hides Discover and the globe and closes those levels.
- **Auto-Delete Played** (`ACT_PCDEL` 229, `/mnt/data/m1plus/podcast-delete-played`, `1` on, default **off**). The
  Downloads sheet's manual **Delete Played Episodes** is separate.
- **Podcast Directory** and **Podcast Region** (`ACT_REGION` 55, picker `m1plus_podcastregion`; Automatic removes
  the file) are dimmed while Discover is off. The directory never dims the Region, which also decides the charts.

## Search inside a show

The magnifier on the Show page, or pulling down on Show or All Episodes, for a subscribed or copied show with
episodes (not a preview or select mode). Local, independent of Podcast Discover.

- Matching is the library search's engine ([search](search.md)) on titles: every term must match; a digits-only
  term is a **whole number** (`37` finds "EP037" and "第37集", not "137"); Chinese titles match pinyin initials.
  Results are in the show's order, at most 2000. A reload of the list reruns the query.
- The 1 MB pinyin engine is held only for a CJK list and only while the page is open. The page does not open while a
  library Search page exists (they share the matcher's state).
- A tap opens the episode and closes the search; Back reopens it with text and scroll. Playing queues from that
  episode down.
- A show with an archive searches the complete list. A subscription with none gets a **Search All Episodes** row
  that starts the archive job (`lpc_find_more`); the query reruns when it arrives.
- The search ignores the Filter.

## All episodes

The Show page ends with one row:

| Show | Row | A tap |
|---|---|---|
| subscription with no `.archive` | "See All" | fetches the [archive](podcasts-data.md#the-complete-archive) (survives leaving the page); opens All Episodes if the page is still in front |
| show with `.archive` | "See All (N)", hidden when N is not more than the rows shown and no Filter is on | opens All Episodes, no request |
| show with no feed, over 20 rows | "See All (N)" | opens All Episodes over the local list |
| preview | none | |

**All Episodes** is the Show level over the complete list, with no header (no Refresh Feed or Unsubscribe in its
sheet). Filter and Episode Order are the show's. Mark All as Played marks the complete list; a play queues the
page's local files.

## Filter

A show sheet row: **All**, **Unplayed** (a partly played one is unplayed), **Downloaded**.

- An index array over the list, held only while on (no memory: All, with a toast). Row acts map through it; acts on
  an episode (episode page, sheet, Latest Episode, Unsubscribe, search) use the whole list.
- Page state, not saved: leaving the Show level or opening another show resets it. A mark does not move a row until
  the list is made again.
- A play queues the rows shown (from the search, the whole list); Mark All as Played marks the rows shown.
- Latest Episode, Continue Listening, the iPod level, Downloaded, the Shows counts and search ignore it.

## The Downloaded page

A storage line, then **In Progress** (the worker's entries, then failed and paused) and **Downloaded** (newest
first, at most 300).

- In Progress rows show a progress ring like [Subsonic](subsonic.md)'s; a failed or paused one says why. A tap
  toggles; the "..." offers Pause, Resume or Retry, and **Cancel Download** (unlinks the `.part`, no confirm). The
  sheet keeps the download's key. Downloaded rows have no "...".
- Selection is tracked by directory and filename as the scan adds files. A newer file can displace an older one even
  at the same row count; displaced rows lose their marks. If the selection cannot be saved before a row change,
  select mode closes.

## Playback, resume and speed

- Episodes and book parts play as class `0xf001` (All Songs, as Daily Mix) with copied song records, no library
  scan. Not folder playback (class 1): stock rebuilds a folder queue at its end, so the Queue page's Clear and row
  actions would not hold.
- **Boot resume:** stock's Memory Playback reloads class 1's folder from disk but runs `getAllMusic` for `0xf001`,
  which never lists spoken audio. Hook 42 `pc_mem_type` ([payload](payload.md)) saves type 1 when the type is
  `0xf001` and the path is spoken audio, so a resumed track is a folder queue until played from its page.
- The tag-reader hook supplies show and episode text for podcast paths only. Library queries drop podcast and
  audiobook paths from music lists, Favourites, Daily Mix, Recently Played and custom Shuffle; Folders and stock
  history can still contain them.
- [Audiobooks](audiobooks.md) share the resume ring and speed records, with their own played threshold; a book's
  speed key never collides with a show's.
- `pc_note` records positions only while Now Playing, the mini player or the Podcasts page tick: from 30 s;
  within 30 s of the end or past 95 % is played. Writes are every 30 s, and at once on pause, track change, page
  actions and backgrounding.
- A saved position resumes once playback reaches 1..4 s and is abandoned after 15 s. Played episodes restart at
  zero. Restarting the current episode (`pc_restart`) resumes its place unless it was marked since.
- **Auto-Delete Played** (`pc_autodel`), at a track change, unlinks the episode left only if all hold: it was heard
  to the end in this play (a mark from a page never deletes); the switch is on; it is a podcast episode and
  `PC_DONE`; the card is mounted; its metadata has an enclosure URL (copied files are kept); and it is not Saved.
  The played mark stays. `pn_files_changed` makes open levels read the card again. `pc_restart` clears the ring key,
  so a restart never deletes.
- **Speeds** 1x, 1.25x, 1.5x, 2x per show change RAM and player state without writing stock's PLAYSPEED; `pc_speed_sync`
  in the `mclStartPlayer` hook ([payload](payload.md)) applies the show's speed for spoken audio and restores the
  previous mode before `hciplayer` opens music (and blocks gapless preload across a speed change). A sheet change
  applies at the next track open without disturbing playing music; Now Playing's speed button restarts the player so it
  is heard at once ([Now Playing](lvgl-player.md)).

## Pins

`PODCAST_PINS` in `tools/pod.py` pins the stock seek and play-speed calls, the speed variable and the tag-reader
hook. Library query hooks are in [payload](payload.md). Every hook keeps stock behaviour outside its podcast path.

## Limits

- Auto-Delete Played acts only on what `pc_note` saw: an episode ending with the screen off may be neither marked
  nor deleted. A deleted episode stays in the queue ([queue](queue-missing.md)). A Show
  level in select mode reloads only after it ends.
- A subscribed show's chart row opens the show only; an episode beyond the 20 kept falls back to the preview.
- A show set to Oldest First with no archive has See All at the list's end, and nothing fetches it automatically;
  leaving the page, Discover or search cancels the fetch.
- A chart's country shows only on its grey line; a failed chart has no Try Again. Country names stay English.

Model and cover limits are in [podcasts data](podcasts-data.md#limits).
