# LVGL lists

**Sources:** `patch/lvgl/lvlist.c`, `patch/lvgl/lvscroll.c`, `patch/lvlists.c`, `patch/lvlists.h`;
menus `patch/lvgl/lvmenu.c`; server lists `patch/lvsrc.c`.

What every scrolling page drawn by [LVGL](lvgl.md) shares: touch, momentum, cells and covers, select mode, menus.

## Touch

- `lvu_scroll_release` rejects taps after 10 px on either axis, even on release or after returning
  to the start. Pages check the target. Sliders, swipes and filter chips handle their own drags.
- `/etc/ts.conf` averages four samples (`dejitter`), and `gt9xx_touch.ko` reports a contact's first frame with
  pressure 1 and 0, which `pthres` drops. So AWTK's positions are late and slow, and a flick starts one sample
  in.
- `lvh_panel` reads `/dev/input/event3` itself, without blocking, beside stock's reader (which takes no
  grab), with the kernel's times. These are `CLOCK_MONOTONIC`, while `time_now_ms` counts from the UI's
  start, so `lvh.skew` converts them. Its coordinates are the screen's pixels. A contact that starts on the status
  bar, or began under another window, is ignored. While a dialog or a toast is in front the page gets no touch
  (`lvh_covered`): stock's toast is one too, and AWTK shows a dimmed picture of the page under it. Without the device, or its monotonic clock, AWTK's touches
  serve. AWTK's still wake the timer.
- Some contacts' first frame keeps pressure 1. A finger that does not move then sends nothing more until its
  release, so only a first frame that ends with pressure 0 may be a contact without one (`LVH_LONE_MS`).
- The controller sends frames at 0, 12 and about 35 ms, then every 12 ms, drops frames without a change, and
  reports the release about 24 ms after the last. It cuts hard flicks to two or three frames of 4 to 20 px,
  or one of 0 px. So `lvu_touch_speed` takes the speed between samples and allows for the late release.
- A resting finger sends nothing, but shifts a few px on lifting. Past 120 ms, list
  momentum (`lvu_touch_fling`) counts by the way gone in the last 120: none up to 8 px, all from 24.
- On `SYN_DROPPED` or 250 ms of silence while `LVH_ON`, `lvh_panel` polls `EVIOCGABS(ABS_PRESSURE)` (`0x40184558`) to
  abort a stuck contact (`LVU_ABORT`) if the finger is up, keeping real long-presses intact.

## Scrolling

- Lists scroll by the clock, with their own code (`lvu_scroll`): LVGL's fling goes further at a higher
  frame rate. A drag begins past `SLOP` (5 px) and dissolves that offset over the next few samples.
  A quick flick starts up to 1.25 times faster than the finger (`GAIN`), each flick of a series faster again
  (`faster`, up to 2.0× and `TOP_SPEED`); the list slows by 0.26 % a millisecond (`DECAY`), below 420 px a second
  (`SLOW`) by the same amount every millisecond, and bounces softly at the ends.
- It coasts by whole 60 Hz frames (`lvu_paced`), slowly corrected to the clock: the main loop starts
  them 8 to 25 ms apart.
- A flick back from beyond an end is a flick as any other: the spring takes no part in it, and a finger that
  catches the list there continues where it stands (`unrubber`).
- A contact under 80 ms that moved 4 px is a flick of at least `QUICK_SPEED`. In a series (flicks
  within 500 ms) one that moved under 40 px goes on as fast as the flick before it, and a contact under
  100 ms that did not move is a flick the panel missed: a finger that stops the list stays 189 ms or more.
  So a very short touch within 500 ms of a flick does not stop the list.
- A tap opens what is under it while the list still coasts slowly: under `TAP_V` (Home, whose things are large,
  `tap_v`), or past an end on its way back (`TAP_BACK`). On a faster list it only stops it. A touch within 200 ms of
  the finger that moved or stopped the list opens nothing, nor does a contact under 30 ms (`TAP_MS`; under `SOON_TAP`
  up to 300 ms after a flick, where the panel's missed flicks last 39 to 68 ms and taps about 75) or one that moved
  4 px: real taps move 3 px at most.
- Stock's `scroll_view` moves a flick's whole distance in 200 ms, and gives none to a longer gesture
  (0x614b00..0x614c94). Here every release has momentum, unless the finger rested.

## Lists

- `lvlist.c` renders an `lvl_model` as a 2–4 column grid or one- or two-line rows with optional pictures.
  One LVGL object draws the visible cells. Menus, the rail, bubble and buttons have their own objects.
- A page is one file on the stock side: `begin` fills the model and calls `lvl_give`, `act` answers what the list asks
  (`LVL_*`), `work` calls `lvs_work`. The "..." button asks `LVL_MORE`, a held item `LVL_HOLD`: the page answers with
  `lvm_card` or `lvm_sheet` and gets the row taken as `LVL_PICK`. `patch/lvalbums.c` is the example.
- `lvs_t` holds the pictures: nearest to the middle first, bursting visible tiles up to `LVS_BURST_MAX` within
  `LVS_BURST_MS` when stationary (progressive multi-tick tiles like playlist mosaics still advance one step per
  tick). While the list coasts, those where it will stop come first (`lvl_landing`), then the passing ones at one
  a tick below 400 px a second; at rest also one offscreen cover a tick around the view. The shared worker builds
  missing covers, for a long list only those within `reach` of the view.
- An album or Now Playing opens from an item's picture in the same window (`lvs_album`, `lvs_player`, `lvp_play` with
  the page's own way to start the player); `lvs_layers` does their work.
- A press lights a row or shrinks a grid cover to 96%. Dragging cancels taps and holds.
  A long press puts a 44 px thumbnail in the sheet header (`lvm_head`).
- `lvl_cover_ready` tracks the last 32 covers. Visible placeholders fade to the picture over 120 ms. Covers
  decoded off screen or while [scrolling](#scrolling) faster than `LVL_FAST` appear immediately.
- The rail and its touch area fit between the navbar and toolbar. All 27 sections fit at 12 px pitch in select
  mode (normally 13 px). Letters bend left by 14 px under the finger, tapering to zero four entries away.
  The bubble follows the finger. Letters return in 150 ms.
- A pull from rest at the top of a list with `m.search` (Albums, Artists, Songs, Playlists, a non-empty playlist
  or a podcast show) shows a magnifier and Search in the gap, white past 65 px of the band's travel; a release
  there asks `LVL_PICK` with `search_id`. A folded title counts as the top: the same pull brings it, then the
  gap. A release on the way up, short of it, or a fling into the top does nothing.
- Rows of the local song lists and of Albums as a list swipe (`lvl_model.swipe`): right is Play Next, left is
  Favorite / Undo Favorite for a song and Add to Playlist for an album, by the sheet's own code and toasts. More
  than 12 px across, and 1.5 times the travel down, before a drag began makes the contact the row's; the strip
  under it turns white past 96 px, where a release acts. A contact from the left 18 px is the page's pull back.

### Select mode

- `lvl_model.select` puts a mark on each row (`mark`: none, yes, some; a grid's at the cell's foot), with 2 also
  reorder grips. The rows slide right and the bar rises in 200 ms. A tap anywhere on a row asks `LVL_MARK`; swipe,
  hold, "..." and the head's pills do nothing, and the edge pull is refused.
- The page gives the navbar (`lvs_select`: x or check, "N Selected", the Select All capsule) and up to two bar
  pills (`lvl_model.bar`, `bar_on` a bit each). `bar_word` puts words in the bar instead, also outside
  select mode (Files' Cancel and Move Here). The marks are an `m1_sel_t` of [selmode](selmode.md).
- A grip lifts its row, the others stand aside, the list scrolls at either end; letting it go asks `LVL_DROP`
  (`lvl_drag`).
- `lvl_model.edit` puts a badge on the head's picture and a pencil by its name; a tap asks `LVL_HEAD`.

## Menus

`patch/lvgl/lvmenu.c` draws every menu: a card that grows out of the navbar's "..." (`lvm_card`) and a sheet from the
foot of the screen (`lvm_sheet`), over a scrim.

- The sheet follows a finger that pulls it down and the scrim lightens with it. A flick down or a third of its height
  closes it, else it comes back. A row lights under the finger; a finger that leaves it takes nothing.
- A menu on its way out takes no touch.
- A list gets the row taken as `LVL_PICK`. The [row menu](rowmenu.md) keeps its rules and acts and only shows its rows
  here (`rowmenu_bind_view`, `lvt_show`): they come back as `LVM_ROW`, a menu closed without one as `LVM_NONE`.

## A server's lists

The Albums, album, Artists, Songs and Playlists pages take the [library source](subsonic.md#the-seam)
(`songs_open_src_in`, `albums_open_src`, `artists_open_src`, `playlists_open_src`, `album_open_src`). `patch/lvsrc.c` holds what they share, in each page's `lsrc_t`:

- Rows are `src->list`'s deque, which the page destroys. With none, `src->state` picks the spinner (`wf_spin0..7`)
  or the empty, failed or offline text.
- The page's work callback looks at `gen` every `LS_GEN_MS`: the list is read again when `gen_rows` (or the
  Downloaded lists' and a downloaded album's `dl_rows`) moved and the page is at rest, else the rows are repainted.
- `ls_cover_wait` schedules retries every `LS_COVER_MS` up to `LS_COVER_POLLS` per batch.
  Pending covers show a spinner until arrival or timeout. Playlists recheck one cached mosaic per
  idle tick and keep partial artwork until its keys change.
  A row's marks are `ls_marks_px`'s pictures (`lvl_item.marks`). Offline rows are dim.
- A play goes through `so_play_src`; "Download to Play?" is asked from the next tick (`lsrc_confirm`), and
  `lsrc_menu` keeps the dialog's touches from the page.
- A page shows only what `ls_caps` allows: Search, no Cover Flow, no Select, no swipes. A server's playlists have no
  Add Songs row and no sheet, and its albums no sheet.
