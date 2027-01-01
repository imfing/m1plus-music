# LVGL pages

**Sources:** `patch/lvhost.c`, `patch/lvhost.h` (stock side), `patch/lvpage.h` (shared),
`patch/lvgl/lvcore.c`, `patch/lvgl/lvcore.h` (LVGL side), `patch/lvgl/lv_conf.h`, `patch/lvgl/lvrt.c`,
`tools/lvgl.py`; cards `patch/lvgl/lvcard.c`, `patch/lvgl/lvcard_extra.c`,
`patch/lvgl/lvcard_tiles.c`, `patch/lvgl/lvcard_tabs.c`, `patch/lvgl/lvpeq_draw.c`.

The mod's own pages, drawn by [LVGL](https://github.com/lvgl/lvgl) v9.6.1 (MIT, Copyright (c) LVGL Kft) inside
one AWTK window (`m1plus_lvgl`; Home in its own). When LVGL cannot open, a page with a stock
equivalent falls back to Shanling's page and any other opens nothing.

## Pages

Each page's own behaviour is in its feature doc. `patch/lv<x>.c` is the stock side (data, actions),
`patch/lvgl/lv<x>.c` the view.

| Page | Stock side and view | Doc |
|---|---|---|
| Home | `patch/lvhome.c`, `patch/lvgl/lvhom.c` | [Menu](menu.md) |
| Extras | `patch/lvextras.c` | [Menu](menu.md) |
| Albums | `patch/lvalbums.c` | [Albums](albums.md) |
| Album page | `patch/lvalbum.c`, `patch/lvgl/lvdet.c` | [Album page](album-page.md) |
| Artists, Genres, Composers | `patch/lvartists.c` | [Artists](artists.md) |
| Songs and playlist contents | `patch/lvsongs.c` | [Songs](songs.md) |
| Playlists, Add to Playlist | `patch/lvplaylists.c`, `patch/lvpick.c` | [Playlists](playlists.md), [picker](picker.md) |
| Folders | `patch/lvfolders.c` | [Folders](folders.md) |
| Storage, Files | `patch/lvstorage.c`, `patch/lvfiles.c` | [Storage and Files](storage.md) |
| Daily Mix | `patch/lvmix.c` | [Daily Mix](dailymix.md) |
| Cover Flow | `patch/lvcover.c`, `patch/lvgl/lvcf.c` | [Cover Flow](coverflow.md) |
| Search | `patch/lvsearch.c`, `patch/lvgl/lvsrch.c` | [Search](search.md) |
| Keyboard | `patch/lvkb.c`, `patch/lvgl/lvkb.c` | [Keyboard](keyboard.md) |
| Now Playing, lyrics, Queue | `patch/lvplay.c`, `patch/lvlyr.c`, `patch/lvqueue.c` | [LVGL Now Playing](lvgl-player.md), [Queue](queue.md) |
| Radio | `patch/lvradio.c` | [Radio](radio.md) |
| Podcasts | `patch/lvpods.c` | [Podcasts](podcasts.md) |
| Audiobooks | `patch/lvbooks.c` | [Audiobooks](audiobooks.md) |
| Subsonic root, genres, folders, server | `patch/lvnd.c`, `patch/lvndsrv.c` | [Subsonic](subsonic.md) |
| Listening Stats | `patch/lvstats.c`, `patch/lvgl/lvst.c` | [Listening Stats](listens.md) |
| Settings | `patch/lvset.c`, `patch/lvgl/lvcard.c` | [Settings](settings.md) |
| Control Center | `patch/lvcc.c`, `patch/lvgl/lvcc.c` | [Pull-down](pulldown.md) |

Lists, touch, scrolling, select mode, menus and the server lists: [LVGL lists](lvgl-lists.md).

## Build

- `tools/lvgl.py --fetch` stores the release tarball, pinned by SHA-256, in `work/cache/lvgl/`. A
  worktree also reads the main checkout's copy. `pod.py` calls `lvgl.build`, which compiles LVGL and
  `patch/lvgl/*.c` into `liblvgl.a`, cached by the sources and flags. The software renderer is `-O2`,
  the rest `-Oz`. `--gc-sections` drops what the pages do not reach.
- LVGL's `.bss` goes into the payload's `.scratch` (`patch/link.ld`). `lvrt.c` has the 64-bit divisions
  the compiler calls.
- `patch/lvgl/` includes no stock header and the stock side no LVGL header: `stock.h` renames libc's
  functions. Static names there must not repeat another payload static's: the tests look symbols up by name.

## Host

- Each page pairs an `lvh_page` (data, actions, work, logs) with an `lvu_view` (objects, step, moving).
  Only the [foreground page](#one-page-over-another) runs LVGL.
- LVGL renders in direct mode into one 320x450 RGBA8888 AWTK bitmap, the dirty areas only.
  `lvh_on_paint` draws that bitmap on `lv_view`, and only the box LVGL drew is invalidated.
- LVGL's pixels are B, G, R. The pages give it colours and covers with red in the low byte (`lvu_rgb`), so
  the frame needs no swap.
- Stock glyphs (`font_get_glyph`) use two 1024-glyph, 256 KB caches. When one fills the older clears.
  `LVU_BOLD` selects the lyrics face (`lvu_bold_font`). `lvu_icon` uses theme images. Both caches persist across
  stacked LVGL pages and flush on theme/language changes (`lvh_relight`, `lvh_look`) or when the last LVGL window closes.
  Language changes free all fonts, so `lvh_font` keeps no pointers and `fr_changes` restarts LVGL.
  Stock reports a glyph without ink as missing, except U+0020; `lvh_glyph` passes U+00A0, U+2000-200A and
  U+3000 on as blanks with their advance, or LVGL draws its missing-glyph box.
- **Palette & Light:** `lvu_open` fills `lvu_pal` (`bg`, `surface`, `surface2`, `press`, `pill_down`, `pair`, `pair_down`,
  `hair`, `text`, `text2`, `text3`, `red`, `accent`, `rail`, `rail_disc`, `scroll`). Dark surfaces use `lvu_ink`
  (`pal_map`, [accent](accent.md)); Light uses `#FFFFFF`/`#F2F2F7`/`#E5E5EA` and `#111111`/`#6E6E73`, with
  `lvu_rgb` swapping RGB to BGR. Theme icons flip in the image manager; `'!'` (`lvh_pic`) keeps white art on
  dark pills (`sg_play`, `qk_shifton`). On Light: frosted blur Now Playing (`np_pale`), pale artists
  (`amb_pale`), white-tinted album headers (`lvh_ground`), frosted white menus. Look changes restart LVGL in
  place (`lvh_look`); a parked stale page shows a plain bar until `work` and refreshes `p_default` on `wake`.
- LVGL's callbacks only ask for an action (`lvu_ask`); `lvh_tick` makes the stock call after LVGL returned.
- One 8 ms timer drives input, animation and drawing: the main loop sleeps in steps of up to 8 ms, and a
  longer period often misses its step. LVGL draws at every tick (`LV_DEF_REFR_PERIOD` 1): with a longer
  period a tick could move the list and leave it to the next to draw. It slows to 20 ms at rest and to
  250 ms, drawing nothing, with the screen off or another window on top.
- **Wake & unlock snap:** `bp_light_off`/`bp_light_on` call `lvh_on_dark`/`lvh_on_wake`, and non-fullscreen
  windows bind `EVT_WINDOW_TO_FG` (`lvh_on_fg`). Returning from another window (e.g. lock screen) runs `front()`,
  `lvu_refr_now()`, and syncs the status bar before paint; direct wake snaps only active Now Playing (`lvp_front`).
- LVGL's own image scaling costs about 100 instructions a pixel. `lvu_put_cover` scales a square cover along
  its lines and then between them into one buffer, for under half of that, and draws it unscaled.
- LVGL's heap is one 64 KB block. With the bitmap, Albums holds 1.1 to 2.1 MB of heap by its shape while it is
  open. Closing the last LVGL window frees all of it.

## One page over another

- `park` is a read-only check for edge pulls, appearance changes and opening a window. A page with
  `wake` defaults to ready. `LVH_PARK_INTERNAL` keeps its edge gesture and `LVH_PARK_BLOCKED` refuses coverage.
  Only after the new window opens, or when rebuilding the view for a new appearance, does `suspend` save
  view state and release resources. `lvh_sleep` keeps the page's data and frame for a return.
- Pages with `lvh_page.data`/`size` can stack (`lvh_swap`). Opening a live singleton again closes what is above
  it (`m1_uncover`; not Idle Display) and the player on it (`lvh_bare`).
- `lvh_paint_two` composites two finished frames. The new page slides in from the right and the old
  one moves a third as far. Closing reverses the slide from its current position. `lvh.leaving` keeps
  the departing frame until stock ends it.
- On return, `lvh_awake` restarts LVGL. `wake` restores the model and position before `front`.
- During a slide a contact counts on Back, or where the page is near its place (`lvh_shows`). A tap waits
  for LVGL (`lvh_nap`).
- With panel events and another LVGL page below, a right drag from the left `LVH_EDGE` px pulls the page away.
  A fast release or travel past one third commits. Taps and scrolls reach the page.
- Home closes the windows in any order; each one that waits frees its own data.
- `lvh_under_refresh` lends LVGL to Now Playing for one frame (34 M instructions + cover decode) while touches queue.
  After a theme change, `lvh_under_relight` waits for queued actions, then redraws the page under Control Center
  (`wake`, `front`, a frame, `suspend`). `drawn` tracks the frame’s theme. The old `look` triggers a fresh draw on wake.
- Cassette, Vinyl and VU Meter follow a pull and uncover Now Playing's parked frame, dimmed. A change of track or
  theme, or a skip it had not drawn when the mode opened (`lvh_under_shows`), redraws that frame (`pgp_refresh`,
  `patch/pagepull.c`) while nothing moves or is touched, once the track's cover is ready or after
  `TP_UNDER_MS`; the page stands still for that long. The portrait pages share the pull itself (`pgp_pull`): the frame and its
  labels move by `lvpix_model.oy`, the page's own drawing waits, and where the finger lifts decides. Covered or dark, a held
  page goes back at once, and one on its way out leaves when it is in front again
  with no dialog over it: `navigator_back` would close the dialog and leave the page without its timer.
- A page can come out of a picture of the one below instead of sliding: `lvh_morph_arm` before the open, `lvh_morph_clear`
  after it, for an open that failed or was no LVGL page. A page without a head picture slides as ever. The frame of the page
  below is a still, so the caller says what is left under the picture and which bar lies over it (`lvu_morph`;
  `lvc_cell_box` for a card page's pictures). On Back the last frame must show that still until the window goes.
  With the head scrolled away Back runs the same close without the flight: the picture below is there from the start.
- `lvu_ask` queues actions in order until one leaves the page. Close with `lvh_back` to avoid flashing the page below.

## Frames

- Stock's swap copies the frame, calls `FBIOPAN_DISPLAY`, then `FBIO_WAITFORVSYNC` (0x63cce8..0x63cd08). The
  second does nothing in `soc_fb.ko` (`jzfb_ioctl` returns 0). The first waits until the panel has the frame,
  about 17 ms at its 60 Hz, because the driver is loaded with `pan_display_sync=1` (`soc_fb.sh`). So drawing
  and sending take turns: a frame took the page's work plus about 19 ms, 37 to 41 frames a second.
- While a page moves, `lvh_async` writes 0 to `/sys/module/soc_fb/parameters/pan_display_sync` (mode 0644):
  the next frame is drawn while the panel gets the last one, and the next pan waits for it in the driver
  (`lcdc_pan_display`). The two frame buffers keep the one being sent apart from the one being drawn. At rest,
  before an action, with another window in front and on close it is 1 again. No other page is affected.

## Settings and Grouped Cards

`patch/lvgl/lvcard.c` (`lvc_view`) renders grouped iOS cards in Dark, Tinted and Light themes (collapsing titles,
switches, sliders, segmented controls, QR, progress bars, embedded `lvkb` fields, chunked text (`LVC_F_CARD`: on a card), internal push/pop,
custom cards via `lvc_register_custom`):

Rows replaced by scans supply a tap key (row type and up to 32 bytes plus mode and ID).
The view copies it on press and cancels the tap if a refresh replaces the target. Signal bars
can update without interrupting a press. Step buttons require release on the same control.

- **Settings (`patch/lvset.c`, `lvpages.h`)**: generated from `tools/pod_pages.py` (`POD_LVSET_PAGES[]`), running the
  Settings tree (`open_page` -> `lvset_open`) in one 10-level stack (Brightness, Volume/Balance/Crossfade, Wi-Fi
  Transfer + QR, Sleep Timer, Scrobbling, Cache, Card Scripts).
- **Cards, Update & Info (`patch/lvextra_pages.c`, `patch/lvgl/lvcard_extra.c`)**: Battery History (`lvbh_open`),
  Playlist Cover (`lvplcover_open`), Lock Wallpaper (`lvlockwp_open`), Update (`lvupdate_open`), Text Reader
  (`lvtext_open`), Station Info (`lvradioinfo_open`), Song Info (`lvsonginfo_open`) and Cover/File lists
  (`lvcovlist_open`).
- **Edit & Online Art (`patch/lvedit.c`, `patch/lvonlineart.c`)**: Main Menu/Extras/Sections/Control Center editors,
  Folder Picker (`lvlupick_open`) and Cover/Lyrics/Artist Photo search (`lvonlineart_open*`).
- **TIDAL (`patch/lvtdhome.c`, `patch/lvtdartist.c`, `patch/lvtdauth.c`, `patch/lvgl/lvcard_tiles.c`)**: status line, cover shelf, tiles, chips, sign-in
  hero. The bar that switches the home's views (`lvc_model.tabs`, `patch/lvgl/lvcard_tabs.c`) is the glass of Home's
  mini player (`lvu_put_glass_2x`), only as wide as its words need; beside it the page takes the touch. It leaves on the way down and is back on the way up. The shelf is an `lvu_scroll` with `across` set, so it moves as the lists do. An artist's page
  has its photo blurred behind it (`lvc_model.photo`); another photo needs another buffer or a new page.
- **Wi-Fi, Bluetooth, Subsonic & EQ (`patch/lvwifi.c`, `patch/lvbt.c`, `patch/lvndsrv.c`, `patch/lvpeq.c`,
  `patch/lvgl/lvpeq_draw.c`)**: single-window suites with scan spinners, `lvkb` forms, live PEQ curve
  (`LVC_CUST_PEQGRAPH`), band faders (`LVC_CUST_FADERS`) and AutoEq.

## Measurements

When `/mnt/mmc/m1plus-log` exists on the card (off by default, same opt-in marker as [home-guard](home-guard.md)),
closing a page appends one block to `/mnt/mmc/m1plus.log` (capped at 512 KiB): the opening time, LVGL's heap, the cover
decodes, the drawing time, AWTK's blit time and the gaps between frames (average, maximum, over 20 and
33 ms, and when the last 16 of these were), the time spent outside LVGL, for Albums the time to
read an album, how often Now Playing opened and how long the player's start and the covers took, and for the lists
the last 96 gestures. Cover Flow has a set for each mode and also shows its frame rate on the page.
Only frames drawn while something moves count.

## Limits

- No landscape (except Cover Flow).
- The edge pull is for a page over another LVGL page only: there is no frame of any other page.
