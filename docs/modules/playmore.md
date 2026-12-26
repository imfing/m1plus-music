# Now Playing's More menu

**Sources:** `patch/lvplay.c` (`lvp_more`, `lvp_act`), `patch/lvgl/lvmenu.c` (`lvm_sheet`),
`patch/playmore.c` (`pm_goto`, `m1plus_playmore_init`), `tools/pod.py` (`PLAYMORE_PINS`).

Now Playing's `"..."` menu is rendered natively in LVGL as a Liquid Glass bottom sheet (`lvm_sheet`
in `patch/lvgl/lvmenu.c`, driven by `patch/lvplay.c`, [lvgl-player](lvgl-player.md)). Stock
`ui/dialog/playmore_dialog.bin` stays byte-for-byte stock for AirPlay, DLNA, HiFi, Tidal and
fallback.

## LVGL More sheet (`patch/lvplay.c`)

Tapping `"..."` on LVGL Now Playing opens a Liquid Glass bottom sheet (`lvp_build_sheet` / `lvp_more`):

- **Music (2 swipeable pages via `lvm_sheet_pages`, matching Control Center):**
  - **Page 1:** Go to Album (`player_albuminfo`), Go to Artist (`player_songerinfo`), Add to Playlist
    (all three hidden on external streams; Add to Playlist disabled on Subsonic streams), Display Mode
    (chevron), Sleep Timer (`powerm_sleep`, [sleeptimer](sleeptimer.md)).
  - **Page 2:** Playback Speed (in-place value; shows the below-48-kHz guidance on >= 48 kHz tracks),
    A-B Repeat (`player_abrepeat`, in-place value), Cover & Lyrics ([onlineart](onlineart.md), enabled
    for local tracks when Wi-Fi is connected), Get Info (disabled on streams), Delete (red; disabled on
    streams; captures the track key when the sheet opens and guards against spoken audio and track
    changes under the sheet).
- **Display Mode subpage (`lvp_open_modes`):** Cassette Mode ([tape](tape.md)), Vinyl Mode
  ([vinyl](vinyl.md)), VU Meter Mode ([vu](vu.md)), and Lyrics Mode (`LVN_IDLE_LYRICS`, music only,
  dimmed when the track has no lyrics).
- **Podcasts / Audiobooks (1 page):** Go to Podcasts (podcasts) or Display Mode (audiobooks),
  Playback Speed, A-B Repeat, Sleep Timer.
- **Radio (1 page):** Add to / Remove from My Stations, Station Info.
- **Subsonic tracks:** Go to Album and Go to Artist open the Subsonic album/artist pages via `pm_goto`.

## Navigation helper (`patch/playmore.c`)

`pm_goto(int artist)` is shared by LVGL Now Playing and Control Center ([pulldown](pulldown.md)) to
jump from the playing track to its album or artist page:

- For Subsonic tracks (`sbs_playing_ours()`), opens `album_open_src` / `albums_open_src`
  ([subsonic](subsonic.md)); shows "Not found" if absent from cache.
- For local tracks, looks up the album via `cc_find_album` (opening LVGL Album via `cc_open_album`)
  or the artist via `albums_open_artist` ([artists](artists.md)), setting `SONGER_FLAG` so tapping a
  track returns cleanly to the existing Now Playing stack and clearing it on `EVT_DESTROY`.
- Hook 7 (`dialog_playmore_dialog_init` `0x47a2d4`, pinned in `PLAYMORE_PINS`) passes straight through
  to stock `dialog_playmore_dialog_init` on stock `playing_page`.
