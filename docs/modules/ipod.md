# Virtual iPod

**Sources:** `patch/ipod.c`, `patch/ipod_render.c` (display model, slides), `patch/ipod_theme.c` (appearance,
text styles), `patch/ipod_cf.c` ([Cover Flow screen](ipod-coverflow.md)), `tools/mod_icons.py` (`ipod_wheel`,
`ipod_placeholder`, `ipod_podcasts_pane`), `IP_*` in `offsets.inc`.

The optional Pod item opens a fullscreen iPod Classic-style page: a 320 x 240 screen above a touch wheel. Code
keeps the `ipod` and `IP_*` names; the device label is Pod (a brand, plain text in every language).

It is one LVGL host page (`ip_page`, `lvh_open_fullscreen`) on `lvpix_view`: our code paints the whole frame
into a pixel buffer and `ip_act` gets the touches. No stock hook and no boot work.

**The Pod shows only Pod levels.** Every row opens a Pod level, never one of our full pages; a function without
a Pod-designed level is left out.

## Screen

Layout, colours and metrics are the `IP_*` constants and `patch/ipod_theme.c`. The constraints behind them:

- **Dark is dark throughout:** the case, the wheel and the screen ([Appearance](#appearance)).
- All text is the device font (Inter Medium); hierarchy is size and colour only. A list never mixes weights:
  the bold face has no CJK, so row titles are regular and Now Playing uses bold only when the whole string is
  Latin (`ly_latin`). The text gamma goes by the Pod's own screen, not the system's (`tg_soften`,
  [fonts](fonts.md)). Text that does not fit is cut with an ellipsis.
- The title bar has no clock. The battery is read from stock's `*system_bar` widgets (`ip_battery`), so no new
  stock function is needed.
- Albums, an artist's albums, Playlists and Genres have two-line rows; only albums have covers. Genre counts
  come from the hooked `toolsQueryDbTable` on raw tags, whatever Split Genres says.
- **Song lists have no cover**, and the row worker does no cover work for them; a speaker marks the playing
  track.
- A list opened from a record is titled with it.
- The split pages (main, Music, Settings) have the menu on the left and a cover pane on the right.

**Main menu:** Music, Cover Flow, Podcasts, Settings, Shuffle Songs, Now Playing (last, only while something
plays or is paused). The order is the iPod classic's; Cover Flow is also in Music. When the Now Playing row
appears or goes the cursor stays on the same item.

## Now Playing

Placed after Apple's iPod classic screenshot (user guide): the tilted cover with a reflection (`ip_tilt`, one
bitmap per cover or theme change), text column, queue place, play mode mark and progress bar. The rating row stays empty.

- **Never blinks:** while the player changes track it briefly has no time or track, so the last bar, text and
  cover stay for `IP_NP_GONE` looks before `Not Playing` and the placeholder.
- **A song started from a list is shown at once:** `start_player` returns before the player moves, so the
  started record is shown until the player reports that track, at most `IP_NP_PEND_MS`.

## The wheel

`ip_act` gets down / move / up on the whole frame; only touches inside the ring count. Angles are integer code
(`ip_angle`). `IP_*` hold the radii, step angle, dead zones and acceleration.

- The hub is the centre button. Ring taps by sector: top MENU (back; on the main menu it closes the page),
  bottom play/pause, left previous, right next. The skip calls read the event time, as stock ignores a click
  within a second of the last.
- Lists have **hard stops**: no wrap. Only long lists (more than `IP_LONG` rows) accelerate. A drag that began
  on the centre button turns nothing.
- **The fast turn's letter** (`ip_letter_step`, `ip_paint_letter`): on Artists, Albums, Songs, Genres and
  Composers a step that moves the cursor more than one row puts the selected row's letter up in the middle of
  the screen (a turn held against an end moves nothing and shows none). It follows the cursor and goes
  `IP_LETTER_MS` after the last such step, with a level change, or when the list is read again. The letters
  are the full pages' sections ([artists](artists.md), `az_sections` over the stock order), so a row out of
  place keeps the letter around it; they are made on a list's first such step. A list under one letter shows
  none. Songs come in the stock sort the Songs page left (`sort_flag`) and have letters only in its Title
  order. The other lists are not in A-Z order and have none.
- A long press of MENU pops to the main menu. A hold of `|<<` / `>>|` on Now Playing scans.

**Hold-to-scan** (`ip_scan_tick`, `ip_scan_seek`, `ip_scan_commit`): the scan moves a target of its own, never
re-read from the player. It calls `mclSetSeek(target + CUE start)`, which only sends `{mcl-seek%d}` to
hciplayer: no wait, no resume, no DLNA, so a paused player stays paused and the UI never blocks. The Pod never
calls `seek_time`. Stopped, nothing queued, no length, Radio or DLNA: a hold does nothing, not even the tap.

On Now Playing a turn is the volume, and the centre cycles progress bar, scrubber, shuffle slider and lyrics,
skipping a view that cannot come up (`ip_np_can`):

- **Volume:** stock's `VOLP_ADD` / `VOLP_DEC` (`IP_VOL_STEPS` a wheel step) with the Pod window as context,
  then `VOLP_STOP` to remove the 3 s auto-close timer they add ([volume](volume.md)). Cap, Bluetooth,
  `set_devicevolume` and saves stay stock's. Line Out does nothing (fixed level).
- **Scrubber:** offered when a scan could run (`ip_scan_ok`). The knob moves with the wheel and one seek is
  sent on release. It times out back to the bar.
- **Shuffle slider:** Off / Songs / Albums; a step sets it at once (`pod_set_shuffle_kind`,
  [shuffle](shuffle.md)). It times out back to the bar.
- **Lyrics** (`ip_lyr_*`): the `.lrc` / `.LRC` beside the track ([online art](onlineart.md)) or the embedded
  lyrics ([lyrics](lyrics.md#embedded-lyrics)), as plain text the wheel scrolls; time tags are dropped. Read
  whole, capped at `IP_LY_BUF`. No idle end.

## The cover pane

Album art edge to edge under the menu's shadow. All pane work is on the page's tick; paint only copies.

- Up to 8 random albums with a cached cover rotate, panning and cross-fading; the playing album's cover
  replaces them and stays still. No cached covers: the placeholder.
- **Sharp sources:** the playing album uses stock's `/tmp/coverpic.jpg` or `externpic.jpg` as soon as
  `COVER_PARSED` matches (or after the busy/timeout guard). When hook 59 already extracted the playing track
  (`cc_play_ours`, [covercache](covercache.md#playing-cover)), FLAC front covers are already right; only a
  fallback FLAC embedded cover or the next rotation album is extracted into `/tmp/m1plus-pane.jpg` by the shared
  builder's worker, never onto the card. Smaller cache files are enlarged with `cc_smooth` ([covercache](covercache.md)).
- On the main menu's Podcasts row the pane shows `ipod_podcasts` (`No Podcasts` when no show has an episode
  file), after the selection rests there, so a fast turn past does not flash it.

## Levels and the stock library

A stack of at most `IP_DEPTH` levels. Music holds Cover Flow, Playlists, Artists, Albums, Songs, Genres and
Composers; Shuffle Songs is a main menu row. A list level keeps only its cursor; rows are read from the stock
list while it is the one the stock queries last made (`ip_valid`).

| Level | Query |
|---|---|
| Albums | `loadLocalClassList(0xf003)` |
| Artists | `loadLocalClassList(0xf004)` (the stock Artist / Album Artist setting applies) |
| An artist's albums | the artists query, then `loadAlbumList(0xf004, record)`; "All Songs" shown first |
| An album's tracks | the albums query, then `loadAlbumdetailList(0xf003 or 0xff01, record)` |
| Songs | `loadLocalClassList(0xf001)` |
| Genres | `loadLocalClassList(0xf006)` |
| A genre's songs | genres query, `songs_genre_record`, `loadLocalClassList(0xff09)` (stock tags, no genre split) |
| Composers | `loadLocalClassList(0xf005)` |
| A composer's albums | `loadAlbumList(0xf005, record)`; tracks use `loadAlbumdetailList(0xff02, record)` |
| Playlists | `loadLocalClassList(0xf00b)` |
| A playlist's tracks | playlists query, `classinfo[1]` = id, `loadLocalClassList(0xff13)` |

- An artist or composer with exactly one album opens its tracks, titled with the album; MENU skips back over it.
- **Queries run only from the foreground page** (`m1_is_top`, [payload](payload.md)). **Paint never queries and
  never reads a stale list.** Going back runs the chain again, keeping each level's cursor.
- Albums are in the stock query's order, not the Albums "..." card's order.
- **Cover Flow** is the Pod's own screen ([ipod-coverflow](ipod-coverflow.md)); the full page opens only when
  its memory is refused.
- **Play** does what the stock Songs row does (`loadSongList`, `start_player`, `force_refreshflag`) and pushes
  the Pod's Now Playing. A tapped row whose file is missing is refused with `Storage unavailable`; a Play or
  Shuffle Songs skips missing files ([missing files](queue-missing.md)).
- **Shuffle Songs** plays a random song of the Songs query after `pod_set_mode(MODE_SHUFFLE)`
  ([shuffle](shuffle.md)).
- **Podcasts** uses `patch/pcmodel.c`: shows with an episode file, then local episodes in the show's Episode
  Order ([podcasts](podcasts.md)). Play goes through `pg_episode_queue`. Local files only.

## Settings level

Three rows: Shuffle (Off / Songs), Repeat (Off / One / All), Theme (Light / Dark / System). Other settings
are absent: their setters are not pinned.

**Shuffle and Repeat are independent**, as the Queue page's two pills ([queue](queue.md)): the Shuffle row
reads the flag (`pod_shuffle_kind`) and the Repeat row stock's mode (`mclGetPlayMode`), never the combined
`pod_play_mode`, which cannot name Shuffle with Repeat one or all. Albums is chosen only on Now Playing's
shuffle slider.

## Appearance

Light, the default, is a white screen in a silver case; Dark is white text on black in a black case
(`ipod_wheel_dark`). System follows the player's Background, Auto included (`pal_light`,
[accent](accent.md)). The Accent and Tinted do not reach the Pod. `/mnt/data/m1plus/pod-appearance` holds `0` Light,
`1` Dark or `2` System (atomic write; missing or malformed is Light; a failed save leaves the live theme).

- The colours are in `ip_theme_palette`, except the empty progress track (`ip_bar_grey`) and the shuffle
  slider's groove (`ip_shuf_strip`). The selection, the battery's fill, the album card's header and the
  placeholder cover are the same in both.
- `ip_work` calls `ip_theme_sync`, so a Background change reaches the open Pod. `ip_retheme` renews what was made
  in the old colours; the track, the view and the lyrics' place stay. Cover Flow compares the background itself.

## Library artwork

Cover rows use a pool of `IP_ROW_SLOTS` page-owned bitmaps keyed by the record's identity, so a row that stays
on screen or comes back is not decoded again and never shows another row's cover. Visible rows burst within a
tick budget (`IP_DECODE_BUDGET_MS`) before one-per-tick prefetch; paint only copies. Missing covers copy the
pre-decoded placeholder and go to the shared builder for visible rows only when it is idle; the Pod stops only
its own worker ([covercache](covercache.md)). Without card, art or memory the placeholder stays and navigation
works.

The placeholder (`ipod_placeholder`, from `assets/icons/ipod-placeholder-256.png`, supplied by the user: the
classic iTunes Cover Flow note) serves everything without art.

## Page slides (`patch/ipod_render.c`)

Levels push and pop with a slide timed after a real iPod (`SLIDE_MS`, `COVER_MS`, `SPLIT_MS`, `IP_BAR_*`). The
slide starts when the new level's list has loaded, so a slow query does not eat it. Wheel movement, rapid
navigation, appearance changes, background and destroy cancel it. The renderer records a bounded display model
and never samples the framebuffer; overflow or allocation failure falls back to immediate navigation. Paint
never allocates, decodes or queries.

## Entry, exit and pacing

- **Entry:** `ACT_IPOD`, menu item id 19, hidden by default (Settings > Main Menu shows it; the Extras page
  lists it).
- **Exit:** MENU on the main menu. There is no hardware back key in the payload.
- **Pacing:** `ip_work` runs on LVGL's host cadence; `ip_want_ms` picks the step interval (slower at rest, no
  visual work with the screen off). Coming back to the front re-reads the list. State is one struct in
  `.scratch`.

## Playback limits

No rating view (the library has no ratings). Lyrics are read as UTF-8 only (ID3 encoding-0 text in GBK is not
shown) and do not follow the playing line. **The wheel is silent:** `hciplayer` owns the PCM (no dmix); a second
opener can race a track change, give EBUSY or power the DAC/amp.

## Limits

- No search or Folders; no clock in the title bar.
- The cover pane does not follow the row and shows only covers already in the cache.
- The play queue is the stock one: `start_player` copies the shown list, so a Songs list of thousands of rows is
  copied once per play, as the Songs page does.
