# Cassette Mode

**Sources:** `patch/tape.c`, `patch/lvgl/lvpix.c` (LVGL fullscreen pixel view), `tools/tape_art.py`,
`tools/mod_icons.py`, `TP_*` in `offsets.inc`.
A fullscreen 480 x 320 cassette-style Now Playing page, opened from LVGL Now Playing's More sheet
Display Mode page (`lvp_more_act`) or by the Idle Display timer (`lvp_idle`, [bigcover](bigcover.md)). Tap the cassette to pause/resume, swipe
left or right to change the track, swipe down or tap the top-left screw to close. No hook or boot work, hosted by `lvpix_view` (`lvh_open_fullscreen`). The art is generic, without brand
names or logos; the visual references are Sony's NW-A100/NW-ZX500 cassette screen and FiiO Tape mode.

## Themes and assets

Settings > Now Playing > Display Mode > Theme: **Normal, Chrome, Metal, Cover, Auto** (default).
The first three show the same cassette for every track; Auto follows the track's quality (see "Quality").
Cover uses Auto's tape with the album cover on the label and in the shell (see "The cover").
`/mnt/data/m1plus/cassette-theme` stores `0\n`..`4\n` atomically (`TP_THEME_AUTO` 3, `TP_THEME_COVER` 4).
`tape_theme` accepts `0`..`4` with an optional newline; anything else, or no file, is Auto. A failed save
changes neither file nor label. The page reads the setting once at open.

| Theme | Shell | Label | Band | Hub |
| --- | --- | --- | --- | --- |
| Normal | smoky dark grey | off-white paper, dark ink | blue | white |
| Chrome | black-graphite | silver paper | red | silver |
| Metal | black | black label, gold print | dark with gold hairlines | gold |

Each theme also has its own tape colour, text colours and fine print (TYPE I NORMAL, TYPE II CHROME,
TYPE IV METAL). Shared assets: `tape_top`, `tape_top_pill`, `tape_screw`, `tape_tex`, `tape_badge`,
`tape_hubs_big`, `tape_mat_clear_d`, `tape_mat_clear_l`; per theme: `tape_shell_<theme>`, `tape_hubs_<theme>`, `tape_marks_<theme>`. The rebuilt
rootfs may not exceed stock size (`fwtool` enforces it).

## Landscape and rotation

The panel is portrait 320 x 480; the page is drawn landscape 480 x 320 and turned 90 degrees
clockwise into the framebuffer (the player is held with its right edge up). **Landscape pixel (x, y) is framebuffer row x, column 319 - y**
(`tp_pix`; `tools/tape_art.py` `rot`). Touch maps back the same way in `tp_act`: portrait (column c, row r) is
landscape (r, 319 - c). The cassette is 472 x 312 at (4, 4) on a #111 surface.

**Rotated text.** `tp_draw_text` blends the device font's glyph bitmaps
(`font_manager_get_font`, `font_get_glyph`, `font_get_vmetrics`, already pinned for Cover Flow's landscape captions) into its
own frame through `tp_pix`, using the font's advance and vertical metrics.

## The page

- **Window:** fullscreen LVGL host (`lvh_open_fullscreen(&tp_page)` on `lvpix_view` in `patch/lvgl/lvpix.c`),
  displaying the 320 x 480 RGBA frame buffer (`tp.frame`, freed in `tp_end`). It starts as
  the shell, and only what changes is drawn; `tp_flush` marks the changed rectangle dirty via `lvpix_dirty`.
- **Pictures** are built by `tools/tape_art.py`, installed as PNGs and decoded once at open. A missing
  or wrong-size picture fails the open.

  | Picture | Holds |
  | --- | --- |
  | `tape_shell_<theme>` 320 x 480 opaque | the cassette, smooth (the page adds grain and knurl); no text, tape, rings or hubs |
  | `tape_top` 74 x 280 | the reel sockets' lips, the window's scale and bevel (what lies over the tape) |
  | `tape_hubs_<theme>` 56 x 1344 | the 6-tooth + 3-spoke reel hub in 24 frames 5 degrees apart; the picture repeats every 120 degrees |
  | `tape_marks_<theme>` 26 x 78 | play mark, pause mark and repeat arrow in the band ink |
  | `tape_tex` 320 x 480 | red = knurl strength, green = grain amplitude; same for every theme |
  | `tape_badge` 24 x 52 | the quality sticker (gold foil, no text); missing = no sticker |
  | `tape_screw` 26 x 26 | the close screw pressed |

- **Reels** (`tp_reel_px`): per landscape pixel, the shell, then the tape packs (seen only through the
  two holes and the window), then `tape_top`, then the hub sprite. Pack radii follow the position
  with `r_supply^2 + r_takeup^2 = 66^2 + 16^2` (tape area conserved), the take-up's area growing
  linearly with `pos / len` (`tp_radii`). A pack is redrawn when its radius changes by 1/4 px, a hub
  when its 5 degree frame changes.
- **Hubs turn while playing**, counterclockwise at constant tape speed: angular speed x pack radius is
  `TP_SPIN`. A 70 ms tick turns the fastest reel under half the 60 degree period, so no wagon wheel.
  Paused, they stand still. A late tick turns them as 250 ms would.
- **Marks:** the play triangle or pause bars (`mclGetPlayStatus`) and the repeat arrow
  (`mclGetPlayMode` 1 or 3).
- **Text** is drawn by the paint. Each field restores its rectangle from the shell, clips its glyphs
  and ends in an ellipsis when too long.

  | Field | Where (landscape) | Source |
  | --- | --- | --- |
  | title | x 40, middle 49, 22 px | title, else file name; `Not Playing` |
  | artist, album | 40 / 70 at 16 px; 40 / 89 at 13 px | the tags |
  | bias line | right end 435, 70, 11 px | fixed per theme (`NORMAL BIAS · 120µs EQ`, `HIGH BIAS · 70µs EQ`, `METAL BIAS · 70µs EQ`) |
  | sticker | lower left, 11 px bold | `HI-RES` or `DSD`, else none |
  | elapsed, -remaining | right end 428, 89, 12 px | `get_playtimeandlength` |
  | A, fine print | 58 / 146 bold 54 px; 40 / 206 12 px | fixed per theme |
  | status line | right end 428, 206, 12 px (else 11), 212 px room | below |

  The status line is `VOL 42 | FLAC 16/44.1 | 21:07 | 60%`. Volume is the status bar's
  `label_volume` text, read only, never set. Format: see "Quality". Clock: `localtime` `HH:MM`.
  Battery: read as the Pod does (20 % steps, `+` while charging). A missing status bar gives
  `VOL 0`. If it does not fit 212 px it drops
  the clock first, then the format (`tape_art.status_line`, shared with the mock and the test).
- **Refresh only on change:** each tick compares track, position, play state, repeat, battery, volume
  text and clock minute, and redraws only what differs.

### Grain and knurl

The shell pictures are smooth: grain and knurl are texture no PNG packs, so the page lays them on its
own copy of the shell once at open (`tp_finish`; `tape_art.finish` is the same integer arithmetic and
the test's reference).

- **Grain:** per pixel a hash byte moves it towards white or black by `|n - 128| * amplitude >> 7`,
  the amplitude from `tape_tex`'s green. The generator uses 42% of the measured grain on the shell,
  paper and print. Screws, holes and the transparent window stay smooth.
- **Knurl:** a 4 x 4 cell at the landscape place (groove, lit top/left edge, shaded bottom/right edge,
  face), scaled by `tape_tex`'s red (18% of the original gain, quantised in steps of four).
- One map serves every theme; the knurl is masked off the label, screws and holes.
- A missing or wrong-size `tape_tex` leaves the shell smooth; the page still opens.

### The cover

A track without a cover shows the theme's paper and shell. With one (`tp_cover`, `tp_wash`;
`tape_art.cover_label`):

- **Light or dark**. The label and shell share the system appearance (`tp.light`, from `pal_light()`). Light mode uses
  the pale frosted shell (`tape_mat_clear_l`) and pastel wash, and Dark mode uses the deeper smoked shell
  (`tape_mat_clear_d`) and deep vivid wash.
- **Shell** (`tp_tint_mat`): a luma picture, `tape_mat_clear_d` or `tape_mat_clear_l`, tinted by the cover's hue
  (`tp_cover_hue`: the average of its 18 x 18 cells with the vivid ones counting most, its chroma capped). The
  tape packs show half transparent between the `r = 49` bosses, which are plain fixed rings (`TP_STAMP_WIN_*`,
  `tape_top_pill`); the hubs are 6-tooth ones tinted the same (`tape_hubs_big`, 12 frames).
- **Label** (`tp_label`): all of the shell's recess (`TP_SLABEL_*`, 412 x 192), with a rounded 54 px stamp of the
  whole cover at `(44, 44)`, a bold title, a 44 px `A`, one play / pause mark in the middle (two stacked with
  Repeat), and a quality-matched bottom-left mark (`DIGITAL AUDIO` / `LOSSLESS AUDIO`, or the gold `HI-RES` /
  `DSD` badge in the same slot so the clear shell stays unobstructed). The cover lies on it
  blurred evenly under the text, and as a 100 px sharp strip centred on the reels (`TP_PRINT_*`,
  `tp_strip_scale`; `tape_art.print_strip`) with a 12 px smoothstep feather (`TP_PRINT_FADE`) blending top and
  bottom into the blur. The `A` and the marks take the dark or the light ink by the strip's
  luma under them (`tp_strip_ink`), with a 1 px shade in the other ink.
- **Blur** (`tp_blur`): the 18 x 18 cells (`cc_box`) are vividness-boosted and luminance-shaped for Dark (capped
  at 128) or Light (paled to 196), blurred by 1.45 cells, then stretched over the label with cubic weights
  (`wash_tint`, `wash_base`) and light paper grain (`tp_grain`).
- **Source:** `np_art_load` (`patch/nowplaying.c`, shared with [Vinyl](vinyl.md)): a server track's own file, else
  the album's cached cover, else the `/tmp` one. A late cover is looked for every `NP_ART_MS`, `NP_ART_SETTLE`
  times; until then the last track's stays. The strip comes from the 168 px cover at once and again from the
  full-size `/tmp` cover when that is ready (`tp_hd_poll`); only the strip, the reels, the `A` and the marks are
  drawn again then.
- It is made in the page's own shell (`tp.base`) once per cover or tape change; tracks with the same cover reuse
  it. A change of cover takes two looks: the cover is read, reduced, blurred and scaled, then the shell, the
  label and everything on them change at once (the first look of the page does both in one).
  `tp.pic` and `tp.strip` (one allocation, about 147 KB) are made for the Cover theme only; no memory for them:
  the paper and the theme's shell stay.

### The deck

- **Deck insert, eject & crossfade**: uses `lvhost`'s parked lower-page frame (`lvh_under_pixels` /
  `lvh_under_bar`, drawn only across the exposed strip in `lvpix.c` with zero overdraw). Opening starts
  timing only after the first frame is ready, sliding the cassette in (portrait left-to-right / landscape
  upward) over Now Playing while dimming it (`TP_DECK_IN_MS` 280 ms weighted curve + `TP_DECK_BOUNCE_MS`
  80 ms 4 px settle bounce), then ramps reel rotation up over `TP_DECK_RAMP_MS` (300 ms). Exiting reverses
  that direction (portrait right-to-left / landscape downward) while brightening Now Playing back to full:
  screw / idle close stops the reels, nudges 4 px for 50 ms and slides out (`TP_DECK_OUT_MS` 240 ms);
  dragging down follows the finger 1:1 (`DK_DRAG`), committing out (`DK_DRAG_OUT`) past `TP_SWIPE_PX` or
  springing back (`DK_DRAG_BACK`). Album / Auto-tape changes crossfade smoothly in place (`DK_SWAP`,
  `TP_DECK_SWAP_MS` 220 ms) via `lvpix_model.fade_from` / `fade_opa`. A touch ends a running fade.
  During a touch, or if the second frame cannot be allocated, changes draw in place.
- **Now Playing under it** is a frame, so a change of track draws it again (`tp_under_sync` ->
  `lvh_under_refresh`, [LVGL pages](lvgl.md)): once nothing moves or is touched (after any crossfade
  finishes, while the reels stand still for that long); at the latest when the screw closes the page.
  It waits up to `TP_UNDER_MS` for the track's cover, then draws a temporary frame if needed.
  When the cover is ready it redraws once more. A drag reveals the most recent completed frame.

## Touch

`lvpix_view` delivers `LVPIX_DOWN`, `LVPIX_MOVE`, `LVPIX_UP` and `LVPIX_ABORT` to `tp_act`. Nothing is
grabbed, so stock's pull-down and swipe Home see every drag ([pulldown](pulldown.md)). A tap or a swipe
down is decided on `LVPIX_UP` from where the touch began:

| Touch (landscape) | Does |
| --- | --- |
| began on the top-left screw (50 x 50 area) and ends in it | `lvh_back()` |
| began on the screw and left it before lifting | nothing |
| a move under 14 px anywhere else, page opened from the More sheet | `playpause_quick_click` |
| the same tap, page opened by Now Playing's timer (`tape_open_idle`) | `lvh_back()`; nothing plays or pauses |
| a swipe left / right, on either page | the next / previous track, see "The swipe" |
| down from outside the screw, more down than 3 : 2, on either page | follows the finger past 14 px, closes on release at 70 px or more (`TP_TAP_PX` + `TP_SWIPE_PX`), otherwise springs back |
| anything else, an abort | nothing |

`tape_open_idle` (called by `lvp_idle` in `patch/lvplay.c`) is `tape_open` with `tp.idle = 1`. The flag lives
in the page state, so `tp_end` clears it. A timed open on a page that already exists leaves its flag as
it was. While the finger is on the screw it is drawn darker and turned (`tape_screw`). The screw's
corner is inside the pull-down zone, so a drag down from it opens the control centre. There is no
click sound (`hciplayer` owns the PCM).

### The swipe

`tp.sw` holds its state, `tp.off` how far the title, artist and album are from their place; the other
fields stay. Directions and distances are the Home bar's ([minibar](minibar.md)).

| State | Text | Reels |
| --- | --- | --- |
| `SW_DRAG`: moved 14 px, more across than 3 : 2 | follows the finger, less the 14 px | a pixel of tape for a pixel of finger; left is forward |
| `SW_BACK`: let go under `TP_SWIPE_PX`, or an abort | back in `TP_BACK_MS` | follow it |
| `SW_OUT`: let go past it, `next_quick_click` / `prev_quick_click` called | leaves in `TP_OUT_MS`, then none | wind that way at `TP_WIND` times the playing speed |
| `SW_IN`: the page shows the new track (see "Quality") | comes in from the other side in `TP_IN_MS` | slow to the playing speed, or to a stop |

- A fast swipe can cross both thresholds on release. The animation and the wait start at release.
- No other track within `TP_WAIT_MS` (stock ignores a click within 1 s of the last): the old text comes
  back the same way. A swipe during `SW_OUT` is not taken; a tap is.
- Another cover or tape ends the swipe: the new cassette comes in with its text in place (`tp_update`).
- Moving text fades over the last 16 px at the edge it goes to (`tp_field`).
- A winding step stays under 30 degrees, half a tooth of the hub's ring, so the reels never seem to
  turn the other way.
- **Stock's edges:** a swipe right from x under `TP_PULL_X` is the pull-down's and one left from
  `TP_HOME_X` on goes Home, so neither skips.
- Not taken with nothing playing or the radio on (`mb_radio_active`).
- Screen off, another window in front, or the page parked puts the text back at once (`tp_still`).

## Timer and the page's life

`tp_begin` loads the layers and registers `tp.lv` with `lvpix_give`. `tp_work` runs the first full draw
(`tp.first_done`) and paces subsequent `tp_update` calls at `TP_PLAY_MS` (70 ms) while playing and
`TP_IDLE_MS` (500 ms) while paused; a swipe is drawn at every host tick (`tp_slide`). `tp_front` triggers a fresh draw on return to the foreground, `tp_suspend`
releases any held touch and ends a swipe, and `tp_end` frees the frame, bitmaps and distance table and clears state.

**Idle power.** While the screen is off, the LVGL host pauses `tp_work` and calls `tp_dark` to finish
gestures and transitions and note scrobble progress. The first lit `tp_work` catches up without a jump
(the reel step is capped at 250 ms). Stock's screen-off runs unless Settings > Now Playing > Display Mode > Keep Screen On is on while
playing (`idle_keep_awake`, [bigcover](bigcover.md#keep-screen-on)): no wake lock, no input read but the page's
own touches.

## Safety and fallbacks

- No hook, no patched word: every stock call is already pinned by the payload.
- A page that fails to open in `tp_begin` frees its resources in `tp_end` and returns -1. `lvp_more_act`
  (`patch/lvplay.c`) opens `tape_open()` from the Display Mode sheet.

## Quality

The page reads the player's stream record via `mclGetInfo` (bit rate at 0, sample rate at 4, codec
name at 0x10, bits a sample at 0x30; 1 = DSD), the record stock's own quality line prints.
`tp_quality` turns it into:

| Stream | Status line | Auto's tape | Sticker |
| --- | --- | --- | --- |
| lossy (MP3, AAC, OGG ...) | `MP3 320` | Normal | none |
| lossless up to 16 bit / 48 kHz | `FLAC 16/44.1` | Chrome | none |
| lossless over 48 kHz, or 24 bit from 44.1 kHz (`get_hrflag`'s rule) | `FLAC 24/96` | Metal | `HI-RES` |
| DSD (1 bit) | `DSD64`, `DSD128` .. | Metal | `DSD` |

- Lossless is the codec name as `get_hrflag` spells it, or a lossless file extension, so an ALAC
  `.m4a` is lossless and an AAC one is not.
- With no record (nothing playing, a stream the player does not describe), everything follows the
  file extension: `FLAC` alone, Chrome for a lossless extension, Metal and `DSD` for `.dsf` / `.dff`,
  Normal otherwise.
- **A change of track is one event.** The page holds the last track's title, artist, album, time,
  packs, format, sticker and tape until the record is the new track's, then changes everything in one
  update. The record is the new track's when it has a stream, a length, and that length differs from
  the last track's or its position is below the last one's. `TP_INFO_MS` (600 ms) is the fallback.
  Not held: the first look, a full redraw, nothing playing, the same file (the next CUE track). A
  second change inside the hold restarts it for the newest track; the skipped one is never shown.
  (The player's record trails a track change by a 200 ms poll.)
- The bit rate is not compared after the hold, so a VBR file shows the first look's rate. Exception:
  a record that may still be the last track's (`tp.unsure`) also compares the bit rate.
- **Auto** (`tp.automatic`): the page opens with the playing track's tape (nothing playing: Normal).
  When the tape changes, `tp_theme_load` loads the new shell, hubs and marks and the page redraws
  everything. A theme whose pictures will not load is not retried for that track. A chosen theme never
  changes its tape; the format and sticker follow the stream in every theme.

## The cassette

- **Symmetry:** everything static is symmetric about x 240 (cassette 5..475, label 37..443, panel 94..386,
  reels 138 / 342, screws 24 / 456). The intended asymmetries are the light (shadow
  right and down, bevels and hubs lit from the top left).
- **Shell:** matte moulded plastic with a crisp knurl of raised squares on a 4 px pitch laid on at 1:1
  on the pixel grid (never downsampled), a smooth rim band, fine grain, a bevel, a moulded step and
  one soft light from the top left that falls off across the shell (`shell_parts`). The label has
  paper grain and shadows. No brand mark.
- **Screws:** four recessed Phillips screws in the corners and one at the bottom centre, each with its
  own slot angle (`SCREW_TURN`; the close screw's is 0).
- **Label:** paper on a raised frame with index lines for title, artist and album, elapsed and
  -remaining on the album line, a colour band with a big "A", the fine print, a printed direction
  arrow (`foil()`) and the status line. Play / pause and repeat are printed marks at the band's right
  end.
- **Window:** a black inner panel with two round reel holes (28 px radius, six-tooth hub) and a dark
  smoked window set into the panel between them, with a fine grey centre scale and no reflection.
  Fixed bevels surround the reels. Concentric cuts on each hub catch the light at the same angles as it turns. The packs show progress.
- **Depth:** the label is set into the shell. The raised trapezoid has grip ribs either side of the
  centre screw, pinch-roller holes, two small square holes and the head opening.
- Nothing off the cassette: no LED, no counter box. Paused, the reels stand still and the label shows
  the pause mark.

### The pack

Tape packs are drawn at run time per pixel by `tp_pack`; the arithmetic is `pack_rgb` in
`tools/tape_art.py`, which the test and preview call, so the emulated frame is the payload to the
bit. The visual target is a smooth near-black brown (#22150E) with a static bow-tie sheen towards
#6C4F38 and fine windings; the sheen does not turn with the reel. The tape's colour follows the theme
(`theme_pack`): ferric brown for Normal, greyer brown for Chrome, blue-black for Metal.

## Limits

A control strip, rewind/fast-forward inside a track, a lock-screen skin
and hardware Back handling are not implemented. Seek needs a reviewed stock path; see
[virtual iPod limits](ipod.md#playback-limits).

Background: Sony picks its tape from codec and bitrate; our Auto uses three tapes for the same idea
(lossy, lossless, hi-res / DSD).
