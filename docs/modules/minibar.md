# Mini player

**Sources:** `patch/minibar.c`, `patch/minibar.h` (data, actions, the lock screen's blur), `patch/lvgl/lvhom.c`
(`put_bar`, `bar_release`), `tools/pod_blur.py` (blur model), `MB_*` in `offsets.inc`.
Home's floating card shows cover, title, artist, play/pause and next. `patch/minibar.c` follows the player and
gives the texts, the cover and the state (`minibar_home`); LVGL Home draws the card and takes its touches
([lvgl](lvgl.md#home)). No stock hook.

## Layout

| Part | Geometry (card-local unless noted) |
|---|---|
| card | 304 x 56 at window (8, 384), radius 28; 10 px (`HOME_PAD`) above the window's bottom |
| cover | 36 px at (14, 10), corner radius 5 |
| text | x 60..190; title at y 7, artist at y 29 |
| play / pause | 48 x 56 target at x 194 |
| next | 48 x 56 target at x 245 |

- **Glass** is `lvu_put_glass` over what LVGL blurs under the card (radius 10), so a change that touches the
  card redraws it whole (`dirty`). Not tinted by the album.
- Home's content is `MB_PAD` (64 px) longer while the card shows, so the last row scrolls clear of it.
- A long title or artist rolls at most `BAR_ROLL_MAX` rounds while playing, then rests.
- **Touch:** the card opens Now Playing, and so does a pull up of `BAR_UP` (20 px). A swipe of `BAR_SWIPE`
  (56 px) is the next track to the left and the previous one to the right; only the texts move.

## Backdrop blur

The lock screen's mini bar ([lockscreen](lockscreen.md)) is drawn by AWTK, so the payload blurs what is under it
in the card's own `EVT_BEFORE_PAINT` (`mb_blur_paint`), reading and writing the lcd's drawing buffer directly.
`tools/pod_blur.py` is the bit-exact model and `test/pod/minibar.py` runs the compiled code against it.

- **Algorithm:** fixed point, no allocation per frame. The 304 x 56 RGB565 rectangle is reduced 2 x 2 into a
  packed plane (17 KB, allocated once and freed with the page), blurred with two 4-tap box passes along rows and
  two along columns, darkened by 1/8 and written back, only inside the pill's rounded shape. The rounding
  matters: without it the 5-bit red and blue fell behind the 6-bit green.
- **Guards, checked at every call:** the lcd's begin word (only the 565 memory lcd is accepted), a non-null
  aligned buffer, a lcd size, pitch and even x origin that fit, and the pill wholly on screen. A mismatch turns
  the blur off for the page.
- **Switch:** the SD file `/mnt/mmc/m1plus-noblur` turns it off. No memory for the plane leaves it off too.
- **Dirty rectangles:** a partial frame is not blurred (a blur across the clip edge would show a seam).

## Data and timer

`minibar_start(win)` is called as LVGL Home opens. It registers its window events and arms a one-shot
`MB_FIRST_MS` (120 ms), so the first paint at boot is unchanged.

- **Timer:** `mb_first` arms the repeating `mb_tick` (500 ms lit, 1000 ms dark). It runs while the
  window is in front or only a dialog covers it (`mb_live`: the Control Center shows the bar under
  its panel, so a skip from page 2 shows at once). After `EVT_WINDOW_TO_BG` the next tick ends it
  when the top window is not a dialog (read on the tick: the event can come before the new window
  is the top one); `EVT_WINDOW_TO_FG` re-arms the one-shot if none runs, `EVT_DESTROY` removes it and
  frees the cover.
- **`mb_work`:** if nothing is queued (`cc_playing()` is NULL) the card is hidden. Texts and cover are redone only
  when the track changes (a hash of path, title, file name and cue start). The play / pause glyph
  follows `mclGetPlayStatus() == 2` and is swapped only when that changes. A change calls `lvhome_changed`.
- **Cover** is decoded on the timer, never in paint (paint only blits the resident 36 x 36 bitmap).
  Order: the album's Cover Flow cache file; else the `/tmp` picture demo wrote for the playing
  track (demo writes it a little after the track changes, so for `MB_SETTLE` ticks the file's hash
  is read again); else the placeholder, else flat grey.
- **Server track:** the cover is the server's file, the one Now Playing draws (`sba_rec_cover`),
  never the library's album cache file. While it is fetched the card shows the placeholder and
  `mb_art_settle` keeps asking ([subsonic](subsonic.md)).
- **Touch:** the card opens Now Playing; play / pause calls `playpause_quick_click()` and rereads
  the glyph; next calls `next_quick_click(e, 0)` with the click's own event (stock ignores a click
  within 1 s of the last one) and then `mb_work`.
- **Recording and the shelf:** `mb_work` calls `recent_note(track)` ([recent](recent.md)) before the
  labels. When the album changed it records it in `/mnt/mmc/.m1plus/recently-played` and refreshes
  the Recently Played shelf. While dark the timer records album changes and defers visual work.

## Radio mode

Radio plays through hciplayer and never touches stock's play queue, so `mb_work` asks the engine
first (`mb_work_radio`, [radio](radio.md)). The bar shows the station while `rd_running()` and in Error
or Stopped after a session, unless a local song is really playing or paused. Stopped counts only
while the engine owns the bar (`rd_owns_bar`: set when a station starts, cleared when a local track
starts); Idle, and Stopped after a local track, use the local logic.

| | Connecting | Playing | Paused | Error | Stopped |
|---|---|---|---|---|---|
| Title | station name ("Radio" without one) | track title when split ICY metadata, else station name | station name | same | same |
| Second line | Connecting… | artist when split, else ICY text, else Live | Paused | Can't play: <error> | Stopped |
| Glyph | stop | stop | play | play | play |
| Button does | `rd_stop` | `rd_stop` | `rd_resume` | `rd_play` (retry) | `rd_play` |

- A station has no pause: the pause button shows a Stop square and stops. Paused is reached only
  from outside (hardware key, unplugged headphones, an output switch).
- Next is greyed (`mb_next_off`, `#6E6E6E`) and insensitive (no station skipping). The card tap
  opens radio Now Playing in every state.
- Cover: the station's cached logo (`rd_logo_file`; the logo worker starts when it is missing), else
  the radio glyph on Now Playing's card grey, else the stock disc.

## Stock calls relied on

| Function | Use |
|---|---|
| `playpause_quick_click()` | the same entry as the lock screen, Now Playing and the hardware key; it checks the play type, toggles pause and toasts for a non-song list itself |
| `next_quick_click(e, flag)` | reads `e->time` and does nothing within 1000 ms of the last click; `flag` != 0 only sets refresh flags |
| `mclGetPlayStatus()` | 2 = playing, 3 = paused |

Addresses: the `FUNCTIONS` table in `tools/pod.py`.

## Failure behaviour

Every failure leaves the plain menu. A missing widget, a refused `widget_on` or no timer: the bar is
never shown and the list is not moved. No bitmap: the bar shows without a cover. A cover that does
not decode: the placeholder, else grey. Nothing is shown at boot unless a track is queued, and then
only after the one-shot.
