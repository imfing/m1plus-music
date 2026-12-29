# LVGL Now Playing and Queue

**Sources:** `patch/lvplay.c` + `patch/lvgl/lvnow.c`, `patch/lvgl/lvamb.c`; the lyrics `patch/lvlyr.c`, `patch/lvlyr.h` +
`patch/lvgl/lvlyr.c`; the track information `patch/lvinfo.c` + `patch/lvgl/lvinf.c`; the queue `patch/lvqueue.c` +
`patch/lvgl/lvque.c`, its rules shared with the AWTK page in `patch/queueshare.h`. Layers over an [LVGL page](lvgl.md).

## Now Playing

- The art page of [Now Playing](nowplaying.md) again, by its numbers, pictures, tone and cover file, as a layer over
  the album page or LVGL Albums, in their window. `lvplay.c` follows the player, `lvnow.c` draws and moves the layer.
- It opens from Play, Shuffle or a track of the album page, and from both pages' Now Playing button. The cover leaves
  the header (or its cell) and grows into its place, 160 to 280 px (`NP_ART_TALL`; 264 below the status bar), and goes back on closing: the grabber, or a pull
  down, which moves the page with the finger. One number, `now.p`, places everything, as on the album page.
- A tap starts the player first, then the page opens, so the music does not wait for the cover's way. When nothing
  starts, no page opens. `start_player` returns before the player moves, so the page shows the started track for up to
  `IP_NP_PEND_MS`.
- The small cover (the album page's, else the album's cache file) stays until stock has written the track's cover file
  (`np_cover_file`). Until `savecover_path` is the track's path (`np_cover_parsed`) that file is the last track's, however
  long stock takes; after `LVP_STALE_MS` it is taken anyway. A track without a cover shows so after `LVP_NONE_MS`, or
  once stock was seen at work. Then the large cover takes its place; opened on a playing track it is there at once.
- At another track's picture the old cover leaves to the left, shrinking to 0.92, and the new one follows from the
  right; after **Previous** the other way (`lvn_model.back`). It takes `TURN_MS`, ease-out, and starts when the picture
  is there, not at the title change. Both stay opaque, cut by the screen's edges, so only the leaving one is scaled, and
  only the new one has a shadow. `lvplay.c` decodes into the one of two buffers that is not shown and keeps the
  shown one when the pixels are the same, so an album's next track moves nothing. Nothing moves beside the lyrics, on
  the page's way, or for what changed behind another window (`lvn_snap`).
- The ground (`put_ground`) is the shown cover blurred over the whole screen (`patch/lvgl/lvamb.c`): shrunk to 32 x 45
  colours, three box passes, mixed with the cover's dominant colour (`np_wash`) so a grey or dark foot takes its hue,
  then toned by theme: Dark caps each row's brightness (`NP_CAP_TOP` to `NP_CAP_FOOT`) so `#C8C8C8` keeps 4.5:1 on any
  cover; Light thins into white (`np_pale`) until `#424246` is readable and flips text/controls to `#111111` /
  `#424246`. Scaled up with a 2 x 2 dither into one screen of pixels (614 KB, while open). Another cover's colours mix
  in `FADE_MS`; beside the lyrics and fullscreen idle cover they dim toward black (Dark) or brighten toward white
  (Light) by `SIDE_DIM` / `IDLE_DIM`. At rest the ground is one plain copy. The status bar, when it is on, takes the
  mean of its first row (`lvn_top`). It is black again once nothing is over the page (`lvs_layers`).
- With the status bar off (the default, [Status bar](nowplaying.md#status-bar)) the page has the whole 480 px. LVGL's
  bitmap begins at y 30, so its places are `BY(under the bar, whole screen)` and the 30 rows above it are a second
  drawing: `lvu_draw_over` draws y -30 to -1 through a layer of their own whenever a frame began at y 0, `lvn_over`
  gives them to `lvp_strip`, and that puts them on the bar's place. The Queue and a menu's scrim are drawn there too.
- A tap on those rows is the page's (`lvh.nap`, with a y below 0) and opens no Volume (`lvh_own_top`); a pull from
  them is the Control Center's.
- Without the memory for that the ground is the page's two colours, top to bottom, which go from the shown ones to the
  model's in `HUE_MS`. A new shown picture passes `cover_shown`.
- A drag on the bar seeks once, on release. A paused cover shrinks by the Shrink on Pause setting. The shadow is drawn
  at full size from the cover's corners, only where the cover does not hide it.
- A title or an artist longer than its room goes round (`lvu_roll`, `patch/lvgl/lvcore.c`): always to the left, a second
  copy 40 px behind it, `ROLL_SPEED` in between and a smooth start and stop of `ROLL_RAMP`, its ends faded, at rest for
  `ROLL_REST` before each round. The two start together and wait for each other. They run while the cover's side stands
  still, stop where they are during a pull and begin again after another side.
- The page calls `recent_note` twice a second, and about once with the screen off (`lvh_page.dark`), for Recently
  Played, scrobbles and the listening stats.
- The [lyrics](lyrics.md) are the page's second side: a swipe to the left brings them in,
  one to the right takes them out. The sides follow the finger and settle by its speed (`FLICK`), else to the nearer
  one. The bar, times, dots and buttons stay; the page dots follow. The ground is the cover side's, darker.
- The cover does not leave with its side: it shrinks to 44 px at the top left, where it stays with the title and the
  artist beside it (also with the lines on the whole screen), and closing the page from there takes it from that place.
  At rest it is a box-filtered copy, made once a picture (`make_thumb`). The lines' view begins below it (`LYV_Y`).
- Their geometry, text sizes, line breaks, opacities, anchor, staggered spring, 3 s return, tap to seek, intro dots,
  unsynced and embedded lyrics are the stock-drawn page's (the current line at its place on the screen, `LYV_ANCHOR`);
  breaking, spring, delays and opacities are the same
  functions (`patch/lyrics.c`, given to `patch/lvgl/lvlyr.c` in the model). One draw event draws the lines in view with
  per-row edge fading. Browsing scrolls with `lvu_scroll` ([Scrolling](lvgl.md#scrolling)), coasting included.
- The lines are stock's local lyric deque, which the player fills as it starts a track, copied once per track through
  `mclGetLyricSize` / `mclGetLyricTime` / `mclGetLyricBuffer` (each takes the deque's lock). They are copied again
  `LVLY_SETTLE_MS` later, when the deque's count or end times change, and in front again after another window.
- The disc at the "..." button's place gives the lines the whole screen: the controls sink and fade while the view
  grows down (`lyv_height`), the lines in place. A tap brings the controls back, and so does a track without lyrics; a
  vertical drag browses.
- Without lines the side shows "No lyrics" and, as the stock-drawn page, the **Find Lyrics** link.
- The track information is the third side, one more swipe to the left: Format (with the `HI-RES` or `DSD` badge), Sample
  Rate, Bit Depth, Bitrate, Album, Genre, Year, File Size and the file's folder (or sanitized server host for Subsonic
  tracks, never leaking credentials), under the small cover and the title. A row without a value is left
  out. They come from `mclGetInfo`, `playsong_id3info` (once its path is the track's), `sba_rec_size`/`sba_url`, and the
  file's size, looked at every `LVP_NOTE_MS`. The rows scroll with `lvu_scroll` and begin at the top for another track;
  a pull down from their top closes the page.
- Subsonic tracks stay in LVGL for both Lyrics (`mclGetLyric*` for downloaded files, `"No lyrics"` for streams) and
  Track Info.
- A pull down closes the page from the cover side anywhere, beside the lyrics from above the lines (the grabber's strip
  and the small cover's); in the lines a vertical drag scrolls them.
- A pull that begins on the grabber moves the page: each move sets `PRESSDOWN_Y` out of the Control Center's reach.
- Spoken audio (podcasts and audiobooks) runs in the same layer: the left button steps playback speed (`np_speed0`..`3`,
  `np_speed_step`), previous/next skip back 15 s / forward 30 s (`np_spoken_seek`), the queue button wears `np_playlist`,
  and podcast episodes show a bookmark (`np_save`/`np_unsave`) in the star slot while audiobooks hide it. Side 1 shows
  scrollable episode show notes (`.notes` / `ep.desc`, or `"No description"`), side 2 omits Genre and Year, and the `"..."`
  sheet offers Go to Podcasts / Display Mode, Playback Speed, AB Repeat and Sleep Timer.
- Radio runs in the same layer (`lvp_radio`, `LVN_RADIO`): a single side with the station logo on a rounded white card (or
  `pod_ic_rd_art` on `#2C2C2E`) feeding the blurred background, the `LIVE` divider while running, a single center
  Stop / Play button (matching Control Center), and `"..."` for Add/Remove My Stations and Station Info.
- DLNA and other streams (`QP_STREAM_*`) run in the same layer with `fav = -1`, a trimmed `"..."` menu, and placeholder
  art. When `PLAY_QUEUE` is empty and no radio is active, navbar Now Playing buttons are disabled (`lvp_has_now`); a
  direct `lvp_now` opens a single-page `"Not Playing"` placeholder with controls and side swipes disabled.
- **Idle Display**: after `LVP_IDLE_MS` (10 s) of touch inactivity during lit playback (reset on any touch via
  `lvn_touched`), `lvp_work` dispatches `idle_choice()`: `LVN_IDLE_COVER` (native 320 px fullscreen cover inside
  `lvnow.c`), `LVN_IDLE_LYRICS` (native fullscreen synced lyrics with drag browsing), or `tape_open_idle`,
  `vinyl_open_idle` and `vupage_open_idle`, calling `idle_keep_awake()` while in a native idle mode. Tap anywhere to
  exit (`LVN_IDLE_EXIT`).
- The `"..."` sheet uses the shared glass sheet (`patch/lvgl/lvmenu.c`). For music it has two swipeable pages with
  page dots directly under the top grabber: Page 1 holds Look up Album, Look up Artist, Add to Playlist (enabled for
  downloaded Subsonic tracks), Display Mode (sub-sheet with Cassette, Vinyl, VU Meter and Lyrics Mode) and Sleep Timer;
  Page 2 holds Playback Speed (cycles `1×`–`2×` in place via `lvp_set_speed` / `np_speed_set`), AB Repeat (persistent
  `lvp_ab` state backed by a 250 ms `lvp_ab_tick` timer and `lvp_dark` so looping survives closing Now Playing and
  screen sleep, cleared on track change, empty queue or radio), Cover & Lyrics, Get Info and Delete.

## Queue

Now Playing's queue button raises a layer over it (`lvk_open`, `lvgl/lvque.c`): no window, reusing Now Playing's
blurred cover ground (`amb_draw`) with a subtle Dark/Light wash (including read-only DLNA/stream queues, with an
offline tap guard). Without memory it falls back to the stock `dialog/playqueue_dialog` drawer.

- One number, `que.p`, places the page `1 - p` screens lower; a spring takes it up or down. Tapping the top
  grabber bar or the playing-track header (cover/title), pulling down from the top grabber/header block or the
  "Queue" line that stays under the grabber while Up Next is scrolled, or
  closing Now Playing takes it down; taps respond once `que.p >= 0.97`. Once it stands, Now Playing is hidden
  (`lvn_under`) and not drawn; the status bar follows the blurred ground's top wash.
- A tap must end on the same row or control. `same_hit` also rejects a drag when only the press
  and release reached the queue, including on both Clear buttons.
- It has the playing track (cover, title, artist, plus Favorite/Saved star `LYQ_FAV` and `"..."` More `LYQ_MORE`
  buttons on the right, opening a trimmed single-page song sheet: Go to Album, Go to Artist and Add to Playlist for
  music; Go to Podcasts for podcasts; hidden for audiobooks and streams), translucent Shuffle (fades Up Next in via `lyq_fade`) and Repeat
  pills, the "Queue" line with baseline-aligned remaining count and **Clear** (with Undo), and Up Next in 64 px
  rows with the favourite's star. The block above the header (folder playback's earlier tracks with "5 of 17", else
  History with its own sticky `History` + **Clear** with Undo under the grabber) opens scrolled past it; swiping
  back from History past a speed/distance threshold magnetically springs the playing track back to the top.
- A tap plays the row (horizontal displacement > 12 px cancels tap). Holding an Up Next row opens the sheet
  (`lvm_sheet`: Play Next, Play After, Favorite / Undo Favorite, Add to Playlist, Go to Album, Go to Artist, Remove
  from Queue) when `qp_can_edit`; holding a History row opens the same sheet without Remove (`qp_hist_find_quiet`
  for the Favorite label, `qp_hist_find` + `upnext_add` / `picker_open_rec` / `pm_goto_names` on pick) without
  interrupting playback.
- **Sort.** A row ends with a handle. Holding it 80 ms (`HANDLE_MS`) lifts the row while fast vertical flicks on
  the handle scroll the list instead; it follows the finger, the rows between stand one pitch aside on a spring
  and the list runs on near the header and the foot, not into the block. The drop calls `pod_queue_move` once, on
  the track that was lifted if it is still Up Next, and the row settles into its place; a refusal brings it back,
  with the DLNA toast.
- **Swipe.** Dragging an editable row left past 96 px removes it (`pod_queue_remove` with Undo toast; consecutive
  left swipes work even while the previous fly-out animation is running); dragging row > 0 right past 96 px moves
  it to Play Next (`LYQ_NEXT` -> `RMQ_NEXT`). Short of 96 px the row springs back.
- The stock side reads a record when it is drawn and keeps none. It looks at the player every 500 ms (position,
  queue pointer, size and first record, Shuffle and Repeat, a server cover on its way) while nothing moves and no
  finger is down, so the rows do not change under one.
- Covers are 16 tiles keyed by what they show (album, show, book, server track), so rows share them and a reload
  keeps them; one is decoded a tick, only for rows in view. Closing the page frees everything.
