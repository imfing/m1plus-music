# Vinyl Mode

**Sources:** `patch/vinyl.c`, `patch/lvgl/lvpix.c` (LVGL fullscreen pixel view), `tools/vinyl_art.py` (design,
installed layers, Python mirror of the drawing), `tools/mod_icons.py`, `VN_*` in `offsets.inc`.

A fullscreen portrait turntable Now Playing page, opened from Now Playing's More sheet Display Mode page
(`lvp_more_act`) or by the Idle Display timer (`lvp_idle`, [bigcover](bigcover.md)). The label is the playing
track's cover and turns at 33 1/3 rpm; the tonearm follows the track and parks when paused. Three keys: previous,
play / pause, next. Neutral greys only; no brand marks. No hook, no boot work, no new pin.

## The page

- The page owns a 320 x 480 RGBA frame composed from installed layers (`vinyl_*` pictures) and four LVGL text
  labels. Only what changed is redrawn (`vn_compose`, `lvpix_dirty`). `test/` compares whole frames with the
  Python mirror pixel for pixel, so both change together.
- Film grain is noise no PNG packs, so it is added once at load (`vn_grain`, `vinyl_art.grain_apply`). The asset
  loader (`m1_asset_rgba`) needs four channels (`tools/png_pack.py`).
- **Label source**, in order: a server track's own cover (never the library album of the same name,
  [subsonic](subsonic.md)), the album's cached cover, the track's `/tmp` cover once demo has written it, else
  `vinyl_label`.
- **Title face:** the title is bold (Inter Bold, the `lyrics` face) only when every code point is in it
  (`ly_latin`), as the [lyrics](lyrics.md) page picks its style; a font that cannot load falls back to the default
  ([fonts](fonts.md)).
- The volume in the status line is the status bar's, read only. No battery: 20 % steps would read as false
  precision. The build's contrast scan wants 4.5:1 for the status colour.
- The arm never swings while the record is still turning down, so the two never share a tick.

## Record colours

Settings > Now Playing > Vinyl Mode > **Record**: **Black** (default) or **Cover** (tinted from the cover; black
for a grey or missing cover). `0` / `1` in `/mnt/data/m1plus/vinyl-record`, read once at page open. Black is the
installed base, and `vinyl_rec` is then not loaded.

Cover composes `vinyl_rec` (one 8-bit shading map, theme-independent) through a colour ramp into the page's own
base (`vn_recolour`, on each cover change); a `vinyl_rec` that will not load leaves the page Black. The tint is
`vn_tint` (mirror: `vinyl_art.cover_tint_px`).

## Themes

**Base:** **Graphite** (default) or **Snow**, `0` / `1` in `/mnt/data/m1plus/vinyl-base`, read once at open. A
theme swaps the plinth, lid, arm, shadow, cap and keys pictures (Snow's end in `_white`) and the text colours
(`vn_lab_rgb`); no run-time cost. The designs are `vinyl_art.THEMES`.

## Touch

`lvpix_view` sends the touches to `vn_act`; nothing is grabbed, so stock's pull-down works ([tape](tape.md#touch)). A
tap must begin and end on the same target (`vn_hit`): the chevron closes; the keys play / pause, previous and next with stock's
button functions (stock ignores a click within 1 s of the last); a tap on the record plays / pauses. A page
opened by the Idle Display timer (`vinyl_open_idle`) closes on a record tap instead. A pull down closes the page ([one page over another](lvgl.md#one-page-over-another)),
unless it began on a key or above `VN_PULL_Y`, which is Control Center's. Other drags and aborts do nothing. No
click sound.

## Timer and idle power

`vn_work` paces redraws at `VN_PLAY_MS` while anything moves and `VN_IDLE_MS` at rest. With the screen off the
host pauses it and only notes scrobble progress; the step on return is capped (`VN_DT_MAX`), which also covers
stock's `play_pause_music` sleeping 150 ms on the UI thread. Keep Screen On: [bigcover](bigcover.md#keep-screen-on).

**Cost.** `vn_arm_draw` composes each row once over the columns the old or new arm can touch, so arm swings stay
under the playing tick.

A page that fails to open frees its resources and returns -1.

## Limits

No arm-drag seek, scratch gesture, picture-disc record, 45 rpm choice, lock-screen skin or hardware Back handling.
