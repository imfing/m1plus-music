# Lock screen

**Sources:** `tools/mod_lockscreen.py`, `tools/mod_wallpaper.py`, `tools/wallpaper_prepare.py`,
`patch/lockscreen.c`, `patch/lvset.c` + `patch/lvgl/lvcard.c` (settings page), `patch/lvextra_pages.c`
(`lvlockwp_open`, `lvtext_open`) + `patch/lvgl/lvcard_extra.c`, `patch/relnotes.c` (`lockinfo_open`); pins
`LOCKSCREEN_PINS`, `LOCKROW_PINS`.

A restyled stock lock screen (large glass card, or a mini player), a short localised date, our own Lock Screen
settings page and wallpaper picker. Payload hook 25 (`screensaver_page_init`, stock-first) and a redirect on the
Display page's Lock Screen row.

## Page asset

`mod_lockscreen.py` rewrites `ui/screensaver_page.bin`, its theme, the battery and swipe images and a few words of
`demo`. Every property is set absolutely, and a second apply is refused.

- The app looks widgets up by name (`img_screensaver`, `view_timeinfo`, `app_gesture`, `btn_play`, `btn_next`,
  `img_battery`, `pgbar_battery`, `view_bottomview`, `view_scrlabel_title` / `artist`, `view_img_icon`), so names
  stay.
- Date, clock, glass card with a square cover and play / next, swipe hint, battery gauge with the
  [Battery Percentage](battery.md) on the date line. With nothing queued the card is hidden and the whole screen
  swipes.
- **Touch:** `app_gesture` parents the page and compares down and up points. `view_img_icon` is insensitive, so a
  swipe over cover, card or text unlocks.
- The cover cannot replace the wallpaper asset-only: `img_screensaver` gets its image once, in the init visitor.

## Glass card

`view_bottomview` draws `lk_card` (`glass_image` in `tools/mod_icons.py`, committed PNG), the same pane as the
[mini player](minibar.md), 1:1. No 9-patch: no stock style selects it and stretching would smear the gradient.

- Title and artist keep 7:1 and 4.5:1 over any wallpaper.
- No baked blur: it would match only the default wallpaper.
- The cover stays square inside the rounded card: a corner mask paints one colour, wrong on a translucent card,
  and AWTK cannot clip an image to a radius.

## Cover size patch

demo's `parseplaycover_thd` writes `/tmp/coverpic.jpg` / `externpic.jpg` fitted to a requested size. Four
immediates become 264 instead of 254 (`patch_cover_src`, pinned), because AWTK scales a smaller picture by nearest
neighbour; lock screen and `img_playcover` are both drawn 1:1. Phone remotes need the file under 92,161 bytes.
DLNA, AirPlay, HiFi, Tidal and `.downpic` art are unchanged.

## Mini player layout

`/mnt/data/m1plus/lockscreen-layout`: `1` mini player, else large card (default). Read once per lock screen init.

The hook runs stock's init fully and returns its result. Only for `RET_OK`, a window, no kill switch and layout
`1` it moves stock's widgets into the Home bar's layout (`LK_*`, `MB_*` in `offsets.inc`). Stock never moves or
restyles them again, so it survives refreshes. Any failure leaves the large card, or stock's cover and glyphs in
the moved widgets.

- **Cover:** the Home bar's `mb_art_*`, our own rounded bitmap, decoded on the timer, never in paint. Stock's
  `view_img_icon` is hidden, again if stock shows it.
- **Glyphs:** stock swaps the play button's style by name only when the name differs from the status, so we never
  rename it: icons are overrides in the widget's own style, remade when stock's style name or the status changes.
- **Labels** never scroll: scrolling over a partly repainted pill would defeat the blur.
- A page timer (fast lit, slow dark) and window events drive it; background stops it, destroy frees bitmap and
  blur plane (`lk_stop`).
- **Stock's 20 ms `timer_idex`** (`0x541868`) is replaced by `lks_tick` in both layouts, to stop 50 FPS no-op and
  dark repaints. While the startup counter (`0x981370`) is positive it delegates to stock, keeping the backlight
  sequence; then it polls slowly, repainting only on battery, track (`0xa0a180`) or cover (`0xa0a17c`) changes
  (`0x541120`, `0x5415b4`), never while dark. `bp_light_on` refreshes before the backlight comes on.

### Backdrop blur

The mini player's card blurs the wallpaper under it in `EVT_BEFORE_PAINT`, on the lcd's drawing buffer
(`mb_blur_*` in `patch/minibar.c`; `tools/pod_blur.py` is the bit-exact model). No per-frame allocation. The large
card has no blur.

- Every call checks the lcd (565 memory lcd only), buffer, size, pitch, even x and that the pill is wholly on
  screen; a mismatch turns blur off for the page.
- A partial frame is not blurred (the clip edge would show a seam); the next tick redraws the whole card.
- `/mnt/mmc/m1plus-noblur`, or no memory, leaves the sharp wallpaper.

## Radio mode

While `mb_radio_active()` (and no BT receiver, USB DAC or AirPlay source hides the card), both layouts show the
station and state even with an empty queue: next disabled, play becomes Stop / Play / retry. Our click handlers
return `RET_STOP` while radio owns the card and `RET_OK` once a local track takes over; the tick repairs what
stock's `screensaver_refresh` overwrites. Logos are decoded on the timer.

## The date

A short date in the UI language (`Wed, Nov 11`, `11月11日 周三`). Stock's formatter writes `MMM` through a locale
table no language file fills and `W` as a full English weekday, so (`patch_date_names`, `lk_date`):

- the name strings are shortened in place and translated as i18n keys;
- the weekday path is redirected to the month's locale lookup (`DATE_W_CODE`, `DATE_M_CODE` pinned);
- the format itself is an i18n key (`LOCK_DATE_KEY`), set after stock's init with `digit_clock_set_format`; its
  literal characters must not be format tokens and it stays under 64 bytes.

With the kill switch the asset's format shows.

## The clock

The asset says `hh:mm` and stock's 24-Hour Time switch only changes the status bar, so with it off (`time24hflag`)
`lk_clock` sets `HH:mm` after stock's init: `9:41`, no AM/PM. `HH` is made unpadded everywhere by one word in
`wstr_format_date_time` (`HOUR12_VA` `0x652c60`, `b 0x652d0c` becomes `b 0x652da8`), so the status bar reads `9:41 AM` too. The branch is shared with
`YY`, used only by the unused file browser.

With an accent other than Neutral, `lk_tint` colours clock and date; the page is otherwise exempt from the palette
([accent](accent.md)). The colour is not checked against the wallpaper.

## Settings

The **Lock Screen** row on [our Display page](display.md) opens our page (`POD_LOCK_PAGE`, LVGL), which replaces
stock's: Enable, Wallpaper, Show Time, Player Style (Large Cover / Mini Player, applies at the next lock) and
Custom Wallpaper (instructions). Rows are not dimmed when Enable is off.

- **Enable** and **Show Time** are stock's state. Stock's click handlers only work inside stock's page, so
  `lk_enabled_toggle` / `lk_time_toggle` repeat their two steps in order: the byte (`screensaver_mode`,
  `screensaver_timeshow`), then `write_int_config`. Both take effect at the next screen-off.
- **Player Style** writes the layout file atomically (`lk_layout_set`); it is in Settings Files and Reset All.
- **The Display row:** stock's one click handler picks the page by row name; the case for
  `systemset/screensaver_page` jumps to `pod_lock_site`, which calls `lk_redirect()`. On the kill switch or a
  failed open, stock's words run and stock's page opens. Tap-only hook ([safety](safety.md)).

## Wallpaper

### Default picture

With no custom wallpaper `SCREENSAVERPATH` is `screensaver_default`; a chosen one is `file://` plus its path. We
replace only the default resource with our bokeh field (`assets/bokeh-320x480.png`, drawn by
`wallpaper_prepare.py`; primage needed only to redraw it). The build pins the stock file's hash.

### Wallpaper picker

`lvlockwp_open` shows the pictures in a three-column grid with the chosen one ringed in the accent, and a row
opening the instructions. It **writes what stock writes**, so stock's page, stock's lock screen and ours agree.

- **List:** stock's `get_screensaver_image`: `screensaver_default` first, then at most five `.jpg` / `.jpeg` /
  `.png` of exactly 320x480 and under 1 MiB in `/mnt/mmc/lockscreenimage`. The paths are copied, so a stock page
  rebuilding the deque cannot change what a tap writes.
- **Tap:** sets the global `screensaver_picture` and writes `SYSSET` / `SCREENSAVERPATH` to
  `/mnt/data/config.ini` with `toolsWriteConfig`.
- **Readers:** `config_init` at boot (unreadable: default) and each lock screen build, so a tap is live at once.
- One thumbnail is decoded per tick. A selection matching nothing shows no mark (stock takes it as Default, which
  then could not be chosen).
