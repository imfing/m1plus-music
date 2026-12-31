# Cover Flow

**Sources:** `patch/coverflow.c`, `patch/coverflow.h` (renderer, settings, saved position, artist album lookup),
`patch/lvcover.c`, `patch/lvgl/lvcf.c` (the page), `CF_*` / `CFL_*` in `patch/offsets.inc`.

A cover carousel over the stock Local Music albums, opened from the menu's Cover Flow row and per artist from
the Albums page's button. It is an LVGL page using the `coverflow_render` depth renderer: no hook, only the
page's own window, ticks and cover worker. The cover files and their builder are in
[covercache](covercache.md). The first open builds missing thumbnails on a "Preparing covers... n/m" screen;
Cancel keeps what was built. Rebuild Covers belongs to Home ([homecover](homecover.md#rebuild-covers)).

## Shelf

- One cover per album; every shelf has ends, nothing wraps. The centre cover faces you; neighbours turn
  inward, step back, dim and reflect. After changing geometry constants run `test/coverflow.py`.
- **Renderer:** `coverflow_render`, all integer; the Pod's screen uses it too
  ([ipod-coverflow](ipod-coverflow.md)). A nonzero background blends faded covers towards it so the frame never
  shows as a block.
- **Start:** Settings > Library > Cover Flow > **Start At** (`coverflow_start`): Playing Album (default; else
  last position, else first), Last Position, or First Album. The Pod's shelf follows the same setting. An
  artist's shelf opens on the playing album, else its first.
- **Last position:** `/mnt/mmc/.m1plus/coverflow-position`, the centre key as 8 hex digits and a newline,
  written when the main page or the Pod's shelf closes (card mounted only). A missing, short, junk or all-zero
  file means none. It lives outside the cover cache so a cache wipe keeps it.

## Touch

A drag along the carousel moves the shelf; a mostly vertical gesture does nothing. Tapping the centre cover
opens the [album page](album-page.md) (Back returns); tapping a side cover brings it to the centre. A fling is
limited to a few albums, and a finger that rested has none. Past an end the shelf rubber-bands back, as
Apple's does. A press during the snap stops it. Thresholds and times are in `patch/lvgl/lvcf.c`.

## Textures

- Paint never touches a file: it renders from resident textures, with a placeholder for a cover not decoded yet.
- Each slot stores the `ART_SIZE` base texture plus 1/2 and 1/4 horizontal mipmaps (`coverflow_mip`), sampled with
  bilinear interpolation (`smooth = 2`) for smooth tilted side covers while keeping the centred cover 1:1 at rest.
- `lcf_work` decodes one wanted cover per turn while moving and bursts up to `LCF_BURST` within
  `LCF_DECODE_BUDGET_MS` when stationary (`lcf_tex_step`) on the UI thread (`widget_load_image` is not known to be
  thread-safe, so the worker never decodes).
- Nearest first, then alternately ahead of and behind the travel. A slot is reused from the farthest unwanted
  cover, so recent neighbours survive reversals across the `LCF_SLOTS` pool.

## Landscape

**Settings > Library > Landscape** (file `coverflow-landscape`, read when the covers screen is first built)
turns the page 90 degrees clockwise in the body under the navbar. The renderer writes through a column stride,
so the turn costs no copy; no global LCD orientation changes. Captions, bubble and counter are drawn rotated
into the frame (`lcf_land_overlay`). Drags and flings along the long side behave as in portrait.

## Menu

The main page's "..." opens a floating card ([menus](lvgl-lists.md#menus)): Search Albums, Playing Album (toast
"Not Playing" when none on the shelf is playing), and the shared album order Title / Artist / Recently Added /
Year (`albums-sort`; the ticked row reverses it). The shelf reorders in place on the same album, and the Albums
page and the Pod's shelf follow. An artist's page has no card.

## Scrubber

A band of ticks under the captions spans the whole shelf: only with `CF_SCRUB_MIN` or more albums, never on an
artist's page, and Settings > Library > Cover Flow > Slider turns it off (`coverflow-slider`). A press jumps to
the album under the finger; while down, a bubble shows the section (initial or year; none for Recently Added)
with "n of total". Lifting keeps the album shown, ignoring the release point (a lifting finger slides).

- **Covers load when the shelf rests** (`CF_SCRUB_SETTLE_MS`): a decode stalls the UI thread, usually for a
  cover the shelf has already left.
- **Stock's bottom zone.** The screen's bottom 30 px are stock's swipe-up-to-Home zone and hold the scrubber's
  lower half. Stock's window-manager handlers run before any child: `on_wm_before_tsdown_fun` (`0x4cd8a8`)
  stores the press's y in `beforechild_pressdown_y` (`0xa0a148`); while that is 450 or more
  `on_wm_before_tsmove_fun` (`0x4cd880`) answers `RET_STOP` to every move, and `on_wm_before_tsup_fun`
  (`0x4cd8fc`) goes Home for a release more than 50 px above such a press. A press the scrubber takes clears
  `BEFORE_PRESS_Y` (`lcf_touch_hint`). With no scrubber shown the Home swipe works as in stock.
- **Stock's pull-down.** The landscape band starts at screen y 80, so a press at its first row stores a
  `pressdown_y` (`0xa0a150`, kept by `on_wm_tsdown_fun`, which runs after the children) under 81, and
  `on_wm_tsmove_fun` (`0x4cda28`) opens the pull-down once the finger is 11 px further down. Every landscape
  scrub sets `PRESSDOWN_Y` to 480, as the Control Center's hold does (`patch/pulldown.c`).

## Volume buttons

**Settings > Library > Cover Flow > Volume Buttons** (file `coverflow-volume-keys`, off by default): volume
down steps one album right and volume up one left; quick presses accumulate.

- No hook: the window binds `EVT_KEY_DOWN` / `EVT_KEY_UP` (`0x10f` / `0x113`). `0x110` is long press, not key
  down (`VOLKEYS_PINS` in `tools/pod_pins.py`). Its `RET_STOP` keeps the wm from opening the volume dialog.
  `ROTATEMODE == 1` swaps the keys as stock does.
- Keys are taken only with the switch on, the screen lit, the covers screen in front and no finger down. A
  taken press resets the power timers and its release is swallowed. Everything else, the Pod's Cover Flow and
  the Preparing screen keep stock volume behaviour.

## Artist page

- One Cover Flow page at a time. The shelf follows the Albums card's order and direction ([albums](albums.md)),
  with Artist read as Title; the All albums card stays last.
- **Songs** in the navbar opens our Songs page on all the artist's songs (`songs_open_artist`,
  [songs](songs.md)). The covers and the list are two views of the artist: toggling never stacks pages, and
  Back from either leaves the artist.
- The All albums card opens the same Songs page, falling back to the stock album page if ours will not open.

## Limits

- A library over `LCF_MAX_ALBUMS` shows "Library too large".
