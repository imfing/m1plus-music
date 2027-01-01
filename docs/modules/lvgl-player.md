# Now Playing

**Sources:** `patch/lvplay.c` + `patch/lvgl/lvnow.c`, `patch/lvgl/lvamb.c`; track information `patch/lvinfo.c` +
`patch/lvgl/lvinf.c`; shared helpers and the redirect hook `patch/nowplaying.c`, `patch/radionp.c`; assets
`tools/mod_nowplaying.py`, `patch/common.c`.

Our Now Playing is an LVGL layer. It opens over the album page or Albums, over other [LVGL pages](lvgl.md), and
standalone (`lvplay_open_page`, `lvplay_open_radio`). Stock `playing_page` and its styles stay byte-for-byte stock
for AirPlay, DLNA, HiFi, Tidal, the kill switch and the crash guard.

## Hook and lifecycle

`m1plus_playing_init` (hook 3, `playing_page_init` `0x53ede4`) redirects local and Subsonic playback to our page.

- **Gate:** a window, `home_ready()` (crash marker armed or proven), no kill switch, a plausible `ctx`.
- **Re-entry** (`ctx->cls == 0xff`): the four stream play types stay stock; an active radio or `cc_playing()` opens
  ours, and the empty stock page is closed.
- **New playback:** streams stay stock. Else `start_player`, then our page. If ours fails to open, stock's init runs
  with `cls = 0xff`, so `start_player` is not called twice.
- **Boot resume** (Memory Playback, Car Mode): stock opens `playing_page` before the crash marker exists, so stock
  runs first; once `hm_arm()` writes the marker, `hm_swap_player` ([home-guard](home-guard.md)) swaps in ours
  unless the play type is a stream.
- **Stock's back-to-player button** (hook 17, `on_backtoplayer_onclick` `0x4cd82c`, `patch/radionp.c`): same gate,
  same routing, stock's handler as the fallback.

Both hooks resume stock through PIC-prologue trampolines.

## Now Playing

- `lvplay.c` follows the player, `lvnow.c` draws and moves the layer. One number, `now.p`, places everything, so the
  cover grows from the header or cell and goes back on closing (grabber, or a pull down that follows the finger).
- A tap starts the player first and then opens the page, so the music does not wait for the animation. If nothing
  starts, no page opens. `start_player` returns before the player moves, so the page shows the asked track for up
  to `IP_NP_PEND_MS`.
- **Cover:** on opening, the small cover stays until stock has written the track's cover file (`np_cover_file`). On a
  local track change to another album while stock is still parsing (`COVER_SRC_BUSY` or `savecover_path` not yet on
  this track), `lvp_preview` decodes that album's 168 px cache file (`cc_url`, falling back to `cc_album_rep_key`)
  with Catmull-Rom upscaling so the cover turn and ambient fade start at once; the sharp picture replaces
  the preview in place without a second turn. Same-album skips keep the already-shown sharper cover. After
  `LVP_STALE_MS` the file is taken anyway, and `LVP_NONE_MS` decides "no cover". `np_cover_file` handles server,
  `/tmp` and audiobook covers. A server track looks again when a cover was fetched (`sba_cover_gen`) and swaps in place.
- **Sharper cover:** where the page shows a local cover larger than stock's file (Status Bar off, Idle Display's Album
  Cover, or a stock file smaller than the cover slot), or stock's may be the wrong picture (a FLAC file's embedded
  one), `lvp_hi_poll` extracts one as wide as the screen from the
  track's own source (`LVP_HI_TMP`) on the shared [worker](covercache.md) and swaps it in place. While the album's
  small picture is up (the preview, or the one a tap opened with), `lvp_hold` skips stock's file and waits for ours, for
  each change of picture shows; the file is shown when ours is late (`LVP_HI_HOLD_MS`) or does not come, and at once
  when the page opens on what plays. Stock's resize is aligned by the corners, so its file is enlarged with that undone
  (`cc_smooth_stock`), or the picture would move when ours replaces it. Tracks with the same
  cover share it, or share that the source has none (only within an album when it is not the picture stock shows:
  albums may start with the same icon); a track that did not get the worker in time, or whose extraction
  hung, keeps stock's, and the next asks again. So a page that opens Now Playing lets go of the worker first. Of players
  over each other the last to extract has the file (`lvp_hi_owner`); the one below extracts again when it is back.
- A new picture slides in (the other way after Previous) once it is decoded, not at the title change. The same
  pixels move nothing, so an album's next track is still. Nothing moves beside the lyrics or behind another window.
- **Ground:** the cover blurred over the whole screen (`lvamb.c`), toned by theme so text and controls stay at 4.5:1
  on any cover, dimmed beside the lyrics and in idle views. Without its memory (one screen of pixels) the ground is
  a two-colour gradient.
- **Status bar off** (the default): the page has all 480 px. LVGL's bitmap starts at y 30, so the top 30 rows are
  drawn a second time (`lvu_draw_over`, `lvn_over`, `lvp_strip`) and put on the bar; the Queue and menu scrims
  too. A tap there is the page's and opens no Volume; a pull from there is the Control Center's.
- A drag on the bar seeks once, on release. A pull that begins on the page moves it: each move resets
  `PRESSDOWN_Y` out of the Control Center's reach. One that begins on the status bar keeps it: stock sends a move to
  whatever is under the finger, so those reach the page as well.
- Long titles and artists roll (`lvu_roll`), both together, only while the cover side stands still.
- `recent_note` runs twice a second, about once with the screen off, for Recently Played, scrobbles and stats.
- **Sides:** swipe left for the [lyrics](lyrics.md), again for track information. The cover shrinks to the top
  left and stays; the bar, times and buttons stay. A pull down closes from the cover side anywhere, beside the
  lyrics only from above the lines.
- **Track information:** format, audio figures, tags, file size and folder; a Subsonic track shows the sanitized
  server host, never credentials. Rows without a value are left out. Size and place come from `songinfo_size` /
  `songinfo_place` ([Get Info](songinfo.md)).
- **Spoken audio:** the same layer. The left button steps playback speed, previous / next skip -15 / +30 s, podcasts
  get a bookmark in the star slot (audiobooks none). The lyrics side shows [episode notes](#episode-notes-page),
  track information omits Genre and Year.
- **Radio** (`lvp_radio`): one side with the station logo, a `LIVE` divider, one Stop / Play button.
- **Other streams** (DLNA and the rest): no favourite, a trimmed `"..."` menu, placeholder art.
- With nothing queued and no radio, Now Playing buttons are disabled (`lvp_has_now`); a direct `lvp_now` shows a
  "Not Playing" page with controls and swipes off.
- **Idle Display** ([bigcover](bigcover.md#idle-view)) takes over after `LVP_IDLE_MS` without a touch.
- The `"..."` sheet is [Now Playing's More menu](playmore.md). A-B repeat lives in `lvp_ab`, so it keeps looping
  with the page closed or the screen off; a track change, an empty queue or radio clears it.
- The queue button opens the [Queue](queue.md).

## Queue

`lvk_open` raises the queue as a layer over Now Playing: no window, the same blurred ground, and once it stands Now
Playing is not drawn. The page is described in [queue](queue.md).

## Episode notes page

While a podcast episode or audiobook part plays, the lyrics side is the episode or chapter notes
(`patch/pcnotes.c`, drawn by `patch/lvgl/lvlyr.c`; [podcasts](podcasts.md)).

## Settings

Settings > Now Playing; files and values are in [settings](settings.md).

### Center info

Center Info puts the queue position or the audio quality between the times (`np_pos_setting`, `lvin_update`); Off
by default. After a [Crossfade](crossfade.md) resample the rate reads `44.1 → 96 kHz` (`np_resampled`).

### Paused cover

With Cover Shrink on (the default) a paused cover shrinks (`np_shrink_setting`).

### Status bar

Status Bar (off by default, `np_bar_setting`) shows the system bar instead of giving Now Playing the top 30 px.

### Close tip

The first time, a toast says "Tap the bar to go back" (`lvp_tip_poll`); `nowplaying-tip` records it.
