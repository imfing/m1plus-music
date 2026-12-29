# Cassette Mode

**Sources:** `patch/tape.c`, `patch/lvgl/lvpix.c` (LVGL fullscreen pixel view), `tools/tape_art.py` (pictures and
Python mirror of the drawing), `tools/mod_icons.py`, `TP_*` in `offsets.inc`.

A fullscreen 480 x 320 cassette-style Now Playing page, opened from Now Playing's More sheet Display Mode page
(`lvp_more_act`) or by the Idle Display timer (`lvp_idle`, [bigcover](bigcover.md)). The art is generic, without
brand names or logos. No hook or boot work.

## Themes and assets

Display Mode > Theme: **Normal, Chrome, Metal, Cover, Auto** (default). The first three show the same cassette
for every track; Auto follows the track's [quality](#quality); Cover uses Auto's tape with the album cover.
`/mnt/data/m1plus/cassette-theme` holds `0\n`..`4\n` (`TP_THEME_*`; anything else is Auto), written atomically and
read once at open. The rebuilt rootfs may not exceed stock size (`fwtool` enforces it).

## Landscape and rotation

The panel is portrait; the page is drawn landscape and turned 90 degrees clockwise into the framebuffer (the
player is held right edge up): landscape (x, y) is framebuffer row x, column 319 - y (`tp_pix`; touch maps back in
`tp_act`). Text is blended from the device font's glyphs into the frame (`tp_draw_text`), since no rotated-text
path exists.

## The page

The page owns the frame buffer and draws only what changes. A missing or wrong-size picture fails the open, except
`tape_badge` (no sticker) and `tape_tex` (smooth shell). The shell's grain and knurl are added at open
(`tp_finish`) because no PNG packs them. The pixel arithmetic is mirrored in `tools/tape_art.py`, which the test
and preview call, so the emulated frame is the payload's to the bit.

- **Reels:** pack radii conserve tape area as the track plays. Hubs turn at constant tape speed, and the tick
  keeps the fastest under half the hub's period, so there is no wagon-wheel effect. Paused, they stand still.
- **Status line:** volume (the status bar's, read only), format, clock, battery; when it does not fit it drops the
  clock first, then the format (`tape_art.status_line`).

### The cover

A track without a cover shows the theme's paper and shell. With one (`tp_cover`, `tp_wash`;
`tape_art.cover_label`), the shell is tinted by the cover's hue, light or dark with the system appearance, and the
label shows the cover blurred, with a sharp strip on the reels and a small stamp; text takes dark or light ink by
the luma under it.

- **Source:** `np_art_load` (`patch/nowplaying.c`, shared with [Vinyl](vinyl.md)). A late cover is looked for for
  a while; until then the last track's stays. The strip is redrawn from the full-size `/tmp` cover when ready.
- Composed once per cover or tape change into the page's own shell. No memory for the cover buffers: the theme's
  paper and shell stay.

### The deck

The cassette slides in over Now Playing, which is dimmed, and slides back out; dragging down follows the finger.
Album or Auto-tape changes crossfade, and a touch ends a running fade. The page under it is `lvhost`'s parked
frame (`lvh_under_pixels`), so a track change redraws it (`tp_under_sync` -> `lvh_under_refresh`,
[LVGL pages](lvgl.md)) while nothing moves or is touched, at the latest at close.

## Touch

`lvpix_view` sends the touches to `tp_act`. Nothing is grabbed, so stock's pull-down and swipe Home see every
drag ([pulldown](pulldown.md)). Gestures are decided where the touch began:

- The top-left screw closes the page. It is inside the pull-down zone, so a drag down from it opens Control Center.
- A tap elsewhere plays / pauses; on a page opened by the timer (`tape_open_idle`) it closes instead.
- A swipe left / right changes the track. A downward drag closes the page.
- No click sound (`hciplayer` owns the PCM).

### The swipe

Title, artist and album follow the finger and the reels wind; distances are the Home bar's
([minibar](minibar.md)). Letting go past the threshold calls `next_quick_click` / `prev_quick_click`; if no other
track comes (stock ignores a click within 1 s of the last) the old text returns. No swipe with nothing playing or
the radio on. Stock's edges are left to stock: a swipe right from the pull-down's edge and one left from the Home
edge do not skip.

## Timer and the page's life

`tp_work` paces `tp_update` at `TP_PLAY_MS` while playing and `TP_IDLE_MS` while paused. With the screen off the
host pauses it and `tp_dark` finishes gestures and notes scrobble progress; the reels do not jump on return. No
wake lock and no input read but the page's own touches. Keep Screen On: [bigcover](bigcover.md#keep-screen-on).
A page that fails to open frees its resources and returns -1.

## Quality

`tp_quality` reads the player's stream record (`mclGetInfo`: bit rate at 0, sample rate at 4, codec name at 0x10,
bits a sample at 0x30, 1 = DSD), the one stock's quality line prints.

| Stream | Status line | Auto's tape | Sticker |
| --- | --- | --- | --- |
| lossy | `MP3 320` | Normal | none |
| lossless up to 16 bit / 48 kHz | `FLAC 16/44.1` | Chrome | none |
| lossless over 48 kHz, or 24 bit from 44.1 kHz (`get_hrflag`'s rule) | `FLAC 24/96` | Metal | `HI-RES` |
| DSD | `DSD64`.. | Metal | `DSD` |

- Lossless is the codec name as `get_hrflag` spells it, or a lossless file extension (so ALAC `.m4a` is lossless,
  AAC not). With no record, everything follows the extension.
- **A change of track is one event.** The player's record trails a change by a poll, so the page holds the old
  text and tape until the record is the new track's (by length or position), with `TP_INFO_MS` as fallback. The
  bit rate is not compared afterwards, so a VBR file shows the first look's rate.
- A chosen theme never changes its tape; format and sticker follow the stream in every theme.

## The cassette

The design (symmetry about the centre, matte knurled shell, screws, label, window) is `tools/tape_art.py`.
Nothing is drawn off the cassette.

## Limits

No control strip, rewind / fast-forward inside a track, lock-screen skin or hardware Back handling. Seek needs a
reviewed stock path; see [virtual iPod limits](ipod.md#playback-limits).
