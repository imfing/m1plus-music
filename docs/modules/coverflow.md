# Cover Flow

**Sources:** `patch/coverflow.c`, `patch/coverflow.h` (renderer, settings, saved position, artist album lookup),
`patch/lvcover.c`, `patch/lvgl/lvcf.c` (LVGL page).
A cover carousel over the stock Local Music albums, after q2-pod's Cover Flow design, for the
320x480 touchscreen (wheel-only parts left out). Opened from the menu's Cover Flow row (`coverflow_open`
-> `lvcover_open`), and per artist from the artist's Albums page button (`coverflow_artist` ->
`lvcover_artist`). Drawn exclusively by LVGL (`patch/lvcover.c` + `patch/lvgl/lvcf.c`,
[lvgl](lvgl.md#cover-flow); the retired AWTK Cover Flow UI and `slide_menu` fallback were removed)
using the shared `coverflow_render` depth renderer. No hook: everything runs from the page's own
LVGL window, ticks and worker thread. The cover files and their builder are in [covercache](covercache.md).

The first open builds the missing thumbnails (`CC_MISSING`) on a "Preparing covers... n/m" screen
with Cancel (a cancelled build resumes). A 250 ms timer polls the counters; Cancel, Back and closing
stop it (`cc_build_stop`), and `EVT_DESTROY` removes the timer and stops the worker. Rebuild Covers
is not this page's: it is Home's job ([homecover](homecover.md#rebuild-covers)).

Not ported from q2-pod: the Refresh card, the rated scope, the album split by album-artist/folder,
the audiobook filter, the ffmpeg WebP fallback, wheel/ringnav. The sort and the jump are this page's
own: the "..." card and the scrubber below.

## Shelf

- One cover per album; every shelf has ends, nothing wraps. The centre cover faces you at 168 px
  (`ART_SIZE`); the neighbours turn 60 degrees inward, step back and dim (`CF_BRIGHT1` 192,
  `CF_BRIGHT2` 128 of 256, gone three out), each with a 26 px reflection. Geometry is in
  `offsets.inc` (`CF_*`, `DRAG_PX`): change the constants together and re-run `test/coverflow.py`.
- **Renderer:** `coverflow_render` (after Rockbox PictureFlow via q2-pod), all integer, declared in
  `coverflow.h`; the iPod page's screen uses it too ([ipod-coverflow](ipod-coverflow.md)). `bg` is
  the page background (black, the washed black on Tinted with an accent, paper in Light): 0
  composites over black, nonzero blends faded covers towards it so the frame never shows as a block.
- One 320x276 RGBA frame (or 320x400 in landscape), 9 textures of 168^2 and a placeholder: about
  1.48 MB of heap while open. `patch/lvgl/lvcf.c` blits the rendered frame directly inside LVGL;
  an unchanged position reuses it.
- **Position:** depth mode owns it directly (committed album and fractional offset) with no
  per-album widget allocation. Ends, captions and last-album memory follow position updates.
- **Start:** the page always sets its start album (stock's `slide_menu` starts on item 1), where
  **Settings > Library > Cover Flow > Start At** says (`coverflow_start`, file
  `/mnt/data/m1plus/coverflow-start`): `0` or missing **Playing Album** (the playing track's album,
  else the last position, else the first), `1` **Last Position** (else the first), `2` **First
  Album**. The Pod's Cover Flow opens by the same setting ([ipod-coverflow](ipod-coverflow.md)). An
  artist's shelf always opens on the playing album, else its first.
- **Last position:** `/mnt/mmc/.m1plus/coverflow-position`, the centre key as 8 hex digits and a
  newline, written when the main page or the Pod's shelf closes (`coverflow_position_save`,
  `m1_card_write`, card mounted only). A missing, short, junk or all-zero file means none. It lives
  outside the cover cache so a cache wipe keeps it.
- **Captions:** album title (22 px) and artist (18 px grey), centred below the shelf in portrait or
  drawn rotated into the landscape frame by `patch/lvgl/lvcf.c`, with rolling text for long titles.

## Touch

A transparent full-size touch layer takes pointer down, move, up and abort, and grabs the pointer.

- A horizontal drag starts after `DRAG_START` 5 px along the carousel and no more across; a mostly
  vertical gesture moves nothing.
- A release is a tap only if no drag started, no animation was interrupted and the excursion stayed
  within `TAP_SLOP` 12 px. The centre cover (`|x - 160| < 84`) opens the album; a side cover comes
  to the centre.
- **Fling:** velocity from the oldest sample in the last `FLING_WINDOW` 80 ms, coasting
  `FLING_MS` 120, at most 3 albums; a finger that rested has none.
- **Snap:** eases `1 - (1 - p)^3` by elapsed time (`SNAP_BASE_MS` 120 + 60 ms per album, at most
  360) on a 16 ms one-shot timer, exactly on target when time is up. A refused timer commits at
  once. A press during the snap stops the shelf where it is.
- **End stops, rubber band:** the shelf stops at the first and last album, as Apple's does. Past an
  end only the finger goes: the shelf follows at half speed and saturates at 2/5 of a cover
  (`cfv_rubber`), and the release eases back to the end cover. A press on a stretched shelf takes the
  drag up from where it is, no jump (`cfv_unrubber`). Fling and tap are clamped by `cfv_bound`. A
  one-album shelf is both ends.
- The thresholds and times are trials to tune.

## Textures

- Paint never touches a file: it renders from resident textures, a placeholder standing in for a
  cover not decoded yet.
- `lcf_work` decodes one wanted cover per LVGL host turn via `lcf_tex_step` on the UI thread
  (`widget_load_image` is not known to be thread-safe, so the worker never decodes).
- **Nearest first:** the centre, then the ring alternately ahead of and behind the travel, then the
  next cover ahead (`lcf_wanted`). A slot is reused from the cover farthest from the centre that is not wanted, so
  the one just left behind survives a reversal. Nothing past the ends is wanted.
- Building the shelf decodes only the centre cover; the ring follows one per turn.
- A decode blocks the UI thread for its length.

## Landscape

**Settings > Library > Landscape** (a switch in `m1plus_library`; the file
`/mnt/data/m1plus/coverflow-landscape`, `1` = landscape, written atomically, read when the covers
screen is first built) turns the page, main or per artist, into a landscape presentation in the
320x400 body under the navbar. The presentation does not change while the page is open, and no
global LCD orientation changes.

- The content is turned 90 degrees clockwise (the player held turned counter-clockwise). The
  renderer writes the logical frame through a column stride, so the turn costs no copy and no second
  bitmap. `cfg_t` (`cf_portrait`, `cf_land`) holds each shelf's geometry (`CFL_*`).
- The centre cover stays 168 px, two covers show either side, the outer ones cut by the edge. A tap
  beyond the first side cover's outer edge brings the second in.
- The frame is the body (500 KB); textures are shared.
- In landscape, portrait caption rollers are hidden and `lcf_land_overlay` draws the captions
  rotated directly into the frame in the page's font.
- The scrubber's band is the logical rows 280..319 ([Scrubber](#scrubber)); the covers start
  at `CFL_TOP` (14) and the album and artist lines at `CFL_ALBUM_Y` and `CFL_ARTIST_Y`, above the band.
- `cfv_where` turns the pointer back, so drags and flings along the long side behave as in portrait.
- A tap on the centre cover (`|x - 200| < 84`) opens the album; a side tap brings that cover in.

## Menu

The main page's navbar has **... | Now Playing**; the "..." opens an LVGL floating card
([lvgl](lvgl.md#menus)) with six rows:

- **Search Albums** (slot 6) opens the Search page scoped to albums, else the library search.
- **Playing Album** (slot 7, `pod_ic_vslocate`) jumps the shelf to the playing album
  (`lcf_find_playing`); with nothing on the shelf playing, the toast "Not Playing".
- **Title, Artist, Recently Added, Year** are the shared order (`cc_sort_mode`, `albums-sort`): the
  ticked row reverses it, another sets its default direction. The shelf is reordered in place on
  the same album (`lcf_resort`: the textures are by position, so they load again). The Albums page
  follows on return, and the Pod's shelf reads the same file.

Back closes an open card first; the volume buttons pass to stock while it is open. An artist's
page has no card (its left cap is Songs).

## Scrubber

The scrubber band under the captions (`CF_SCRUB_Y`, to the screen's bottom) spans the
shelf from its first album to its last. `CF_SCRUB_MIN` (10) albums or more only,
portrait or landscape; never on an artist's page. **Settings > Library > Cover Flow > Slider** turns it off
(`coverflow_bar`, `/mnt/data/m1plus/coverflow-slider`: `0` off, anything else or missing on);
`lcf_enter_covers` and `lcf_front` read the switch into `lcf.m.has_scrub`, and with it off the band is
not drawn and takes no touch.

- **Landscape:** the band is the frame's logical rows `CFL_SCRUB_Y` .. + `CFL_SCRUB_H` (280..319),
  its full width, which on the screen is the body's left 40 px (`cfv_in_scrub`).
  The ticks run `CFL_TICK_X0` .. `CFL_TICK_X1` on the line `CFL_TICK_Y`, with the same count, heights,
  alphas, sigmas, needle and dot as portrait (the dot `CFL_DOT_DY` above the line, to fit the band).
  `cfv_band_fill` turns each rectangle. A pointer's x along the band is `p.y - CFL_Y`, so a press maps
  by the same `cfv_index_at`; the finger's distance across the band does not matter.
- **Paint:** `cfv_draw_scrubber` draws `CF_TICKS` (46) ticks, 2 px wide, as opaque blends of
  the page background and the ink (Light and Tinted included). The ticks are a whole number of px
  apart (6 portrait, 8 landscape; a compile-time check holds `CF_TICKS - 1` dividing each span) and
  centred in the band. A tick's height and brightness follow a Gaussian of its distance from the
  tick nearest the shelf's position (`cfv_bell`, a byte table of exp(-u) in eighths), so the
  swell is mirrored wherever the albums fall between ticks and steps tick by tick: at rest a low
  swell (`CF_REST_*`), with a finger on it a taller, brighter one (`CF_DRAG_*`), a 2 x 32 px needle
  on the exact position in the ink (as wide as a tick, drawn the same way, so it covers a tick it is
  on) and (outside Recently Added) a 4 px dot over the playing album. Under an accent the dragged
  swell turns from the ink to the accent by the same Gaussian, so its peak tick is the accent and
  the white needle stands out of it; the resting ticks stay grey ([accent](accent.md)). The position is the visual one, so
  the swell follows a drag of the covers.
- **Touch:** down in `cfv_in_scrub` jumps the shelf to the album under the finger (`cfv_index_at`,
  no easing) and emits `LVCF_SCRUB_START`. The playing album is looked up once, at down.
- **Moves** are handled per LVGL input tick in `cfv_on_root` (`LV_EVENT_PRESSING` -> `LVCF_SCRUB_MOVE`),
  updating the shelf index, captions, bubble and counter when the album changes.
- **Up** (`LV_EVENT_RELEASED` / `LV_EVENT_PRESS_LOST` -> `LVCF_SCRUB_END`) leaves the shelf on the
  album it shows without applying the release point's own x (a lifting finger slides a few px).
- **Stock's bottom zone.** The screen's bottom 30 px are stock's swipe-up-to-Home zone, and the
  scrubber's lower half is in it: the window starts under the 30 px status bar, so view y 36 is
  screen y 450, two px under the ticks. Stock's handlers on the window manager run before any
  child: `on_wm_before_tsdown_fun` (`0x4cd8a8`) stores the press's y in
  `beforechild_pressdown_y` (`0xa0a148`, `BEFORE_PRESS_Y`); while that is 450 or more
  `on_wm_before_tsmove_fun` (`0x4cd880`) answers `RET_STOP` to every move, so no child sees one;
  `on_wm_before_tsup_fun` (`0x4cd8fc`) goes Home for a release more than 50 px above such a press.
  A press the scrubber takes clears `BEFORE_PRESS_Y` (`lcf_touch_hint`), so
  its moves come and its release is no Home swipe. A page with no scrubber shown takes no press, and
  the Home swipe works there as in stock. In landscape the band's logical x from 370 is in that zone.
- **Stock's pull-down.** The landscape band starts at screen y 80, so a press at its first row
  stores a `pressdown_y` (`PRESSDOWN_Y`, `0xa0a150`, kept by `on_wm_tsdown_fun`, which runs after
  the children) under 81, and `on_wm_tsmove_fun` (`0x4cda28`) opens the pull-down for such a press once the
  finger is 11 px further down. Every landscape scrub sets `PRESSDOWN_Y` to 480 (`lcf_touch_hint`),
  as the Control Center's hold does (`patch/pulldown.c`).
- **Covers load when the shelf rests.** A decode stalls the UI thread, and the next move waits
  for it, usually for a cover the shelf has already left. While a finger is down, `lcf_work` waits
  until the shelf has stayed on one album `CF_SCRUB_SETTLE_MS` (60), then decodes one wanted cover
  per turn as at any other time.
- **Bubble and counter:** while a finger is down, `cfv_on_draw` draws a glass bubble (`SG_BUBBLE` 110 px, over
  the centre cover) showing the section of the current order: the title's or the artist's initial
  (`cc_name_initial`, `#` for a non-letter), or the year (from `cc_album_order_years`, set
  smaller); none in the Recently Added order. Below the ticks it shows "%d of %d".
  `lcf_set_scrub_labels` keeps their text in `lcf.bub_txt` / `lcf.cnt_txt` (and `lcf.bub_small`).
  In landscape, `lcf_land_overlay` draws both rotated into `lcf.frame` (clearing `lcf.drawn` when they change):
  the `SG_BUBBLE` square (fill #262626, rim #3A3A3A through the palette, corners `CFL_BUBBLE_R`,
  edge coverage by `lcf_round_cov`) centred on the centre cover, and the counter at `CFL_COUNT_Y`,
  centred, `CF_COUNT_PX` px #AAAAAA, under the centre cover.

## Volume buttons

**Settings > Library > Cover Flow > Volume Buttons** (off by default; file
`/mnt/data/m1plus/coverflow-volume-keys`, `1` = on). On the main and artist shelves, volume down
steps one album right and volume up one left, also in landscape. Quick presses accumulate from the
running snap's destination; the ends stop.

- No hook: the window binds `EVT_KEY_DOWN` / `EVT_KEY_UP` (`0x10f` / `0x113`). `0x110` is long
  press, not key down (evidence: `VOLKEYS_PINS` in `tools/pod_pins.py`).
- The window's `RET_STOP` keeps the wm from opening the volume dialog. `ROTATEMODE == 1` swaps the
  keys as stock does.
- Keys are taken only with the switch on, the backlight lit, the covers screen built and no finger
  down. A taken down resets the power timers; its release is swallowed. Everything else goes to
  stock. The Pod's Cover Flow and the Preparing screen keep stock volume behaviour.

## Artist page

The page is a singleton (`lcf.win` until `lcf_end` has run). `coverflow_reopen` (the Albums page's Cover Flow button) delegates directly to `lvcover_artist` / `lvcover_open`.

- **Order:** the artist's shelf follows the Albums "..." card's order ([albums](albums.md)), with
  Artist read as Title, and the saved direction. The All albums card stays last; cache keys are
  indexed through `lcf.order`.
- **Navbar:** one glass capsule, **Songs | Now Playing**, for one album or many. On a composer's page
  too. Not shown while preparing or for "No albums".
- **Songs toggle:** Songs opens our Songs page on all the artist's songs (`songs_open_artist`; see
  [songs](songs.md)). The covers and the list are two views of the artist: the list stays its own
  window over the covers, and its capsule's left cap closes it again. One list window at a time, so
  toggling never stacks pages. Back from either view leaves the artist, to the scoped Albums page it
  came from, or to Now Playing from Look up artist.
- The All albums card on the shelf is not an album: it opens the same Songs page, and falls back to
  the stock page on the All songs row if ours will not open.
- The title ends at x 214 on both pages (the capsule's left cap).

## Album open

Tapping the centre cover opens the LVGL [album page](album-page.md) (`lvalbum_open` / `cc_open_album`).
Back returns to the covers.
