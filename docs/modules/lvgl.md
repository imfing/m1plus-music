# LVGL pages

**Sources:** `patch/lvhost.c`, `patch/lvhost.h` (stock side), `patch/lvpage.h` (shared),
`patch/lvgl/lvcore.c`, `patch/lvgl/lvcore.h` (LVGL side), `patch/lvgl/lv_conf.h`, `patch/lvgl/lvrt.c`,
`tools/lvgl.py`; lists `patch/lvgl/lvlist.c`, `patch/lvgl/lvscroll.c`, `patch/lvlists.c`, `patch/lvlists.h`;
menus `patch/lvgl/lvmenu.c`; keyboard `patch/lvkb.c` + `patch/lvgl/lvkb.c`; cards `patch/lvgl/lvcard.c`,
`patch/lvgl/lvcard_extra.c`, `patch/lvgl/lvpeq_draw.c`; per-page controllers named in each section below;
[Now Playing and the queue](lvgl-player.md).
The mod's own pages drawn by [LVGL](https://github.com/lvgl/lvgl) v9.6.1 (MIT, Copyright (c) LVGL Kft) inside
one AWTK window (`m1plus_lvgl`; Home in its own): Home, library and server lists, Playlists, picker, Folders,
Extras, Radio, Audiobooks, Daily Mix, Podcasts, Cover Flow, Search, Subsonic, Listening Stats, the album page,
Now Playing, Control Center, and Settings / Wi-Fi / Bluetooth / EQ / system cards. On open failure, pages with
stock equivalents fall back to Shanling's stock pages; mod-only pages open nothing (retired AWTK UIs removed).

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

- A page gives an `lvh_page` (stock side: data, actions, a tick's work, its log lines) and an `lvu_view`
  (LVGL side: objects, step, moving). LVGL's state is one, so it runs in the page in front only
  ([below](#one-page-over-another)).
- LVGL renders in direct mode into one 320x450 RGBA8888 AWTK bitmap, the dirty areas only.
  `lvh_on_paint` draws that bitmap on `lv_view`, and only the box LVGL drew is invalidated.
- LVGL's pixels are B, G, R. The pages give it colours and covers with red in the low byte (`lvu_rgb`), so
  the frame needs no swap.
- Text uses the stock font's glyphs (`font_get_glyph`): no second font file, and the same languages. They are
  kept in two stores of 1024 glyphs and 128 KB; the older one is emptied when the newer is full, so what is on
  the screen stays however many characters go by. A size with `LVU_BOLD` added uses the face `lvu_bold_font` gave (the lyrics'
  bold one). Icons are the theme's images (`lvu_icon`). No font pointer is kept (`lvh_font`): a language
  change frees all fonts; `fr_changes` restarts LVGL.
- **Palette & Light:** `lvu_open` fills `lvu_pal` (`bg`, `surface`, `surface2`, `press`, `pill_down`, `hair`,
  `text`, `text2`, `text3`, `red`, `accent`, `rail`, `rail_disc`, `scroll`). Dark surfaces come from `lvu_ink`
  (`pal_map`, [accent](accent.md)); Light uses a white palette (`#FFFFFF`, `#F2F2F7`, `#E5E5EA`, `#111111` /
  `#6E6E73`) while `lvu_rgb` swaps RGB to BGR. Theme icons are flipped by the image manager; `'!'` (`lvh_pic`)
  keeps white art on dark pills (`sg_play`, `qk_shifton`). On Light, Now Playing uses frosted blur (`np_pale`),
  artists stay pale (`amb_pale`), album headers tint into white (`lvh_ground`), and menus are frosted white glass.
  Theme or accent changes restart LVGL in place (`lvh_look`).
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
  open. Closing frees all of it.

## One page over another

- `lvh_open` over an LVGL page: when that page's `park` says it can wait, LVGL goes down in it (`lvh_sleep`), its data
  and its last frame stay, and the new page gets a window of its own. The open fails when `park` says no and when
  `LVH_UNDER` pages wait already.
- A page that names its state (`lvh_page.data`, `size`: the song lists, albums, artists, playlists, the album page) can be open more than once:
  the lower one's state is set aside (`lvh_swap`) until the upper one closes. Opening any other page that is open closes what covers it.
- The new page slides in from the right over the old one, which moves a third of the way. This is done as the
  window is painted (`lvh_paint_two`): two pieces of finished frames, as many pixels as one frame, nothing is drawn again.
- When the page in front closes, its last frame slides away over the one under it. LVGL starts there after that
  (`lvh_awake`): `wake` gives the view its model and place back, then `front` runs as after any window.
- Closed while it still slides in, it goes back from where it is. Stock takes a closed window out at once and ends it from
  an idle; a paint of the lower page before that still shows the leaving one over it (`lvh.leaving`).
- A tap during the slide waits (`lvh_nap`) and is given to LVGL after its first frame.
- A contact that begins in the left `LVH_EDGE` px and goes to the right pulls the page away with the finger. Let go
  past a third of the screen, or quickly, it leaves; else it goes back. A contact that turns out to be a tap or a
  scroll is given to the page. It needs the panel's own events, and an LVGL page underneath.
- Home closes the windows in any order; each one that waits frees its own data.
- What the page asks for in a tick (`lvu_ask`) is a queue of 8, done in order; it ends when an action opens another page or
  leaves this one. A page closes itself with `lvh_back`, not `navigator_back`, so that no frame of the lower one shows.

## Frames

- Stock's swap copies the frame, calls `FBIOPAN_DISPLAY`, then `FBIO_WAITFORVSYNC` (0x63cce8..0x63cd08). The
  second does nothing in `soc_fb.ko` (`jzfb_ioctl` returns 0). The first waits until the panel has the frame,
  about 17 ms at its 60 Hz, because the driver is loaded with `pan_display_sync=1` (`soc_fb.sh`). So drawing
  and sending take turns: a frame took the page's work plus about 19 ms, 37 to 41 frames a second.
- While a page moves, `lvh_async` writes 0 to `/sys/module/soc_fb/parameters/pan_display_sync` (mode 0644):
  the next frame is drawn while the panel gets the last one, and the next pan waits for it in the driver
  (`lcdc_pan_display`). The two frame buffers keep the one being sent apart from the one being drawn. At rest,
  before an action, with another window in front and on close it is 1 again. No other page is affected.

## Touch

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
  or one of 0 px. `lvu_touch_speed` therefore takes the speed between samples and allows for the late release.
- On `SYN_DROPPED` or 250 ms of silence while `LVH_ON`, `lvh_panel` polls `EVIOCGABS(ABS_PRESSURE)` (`0x40184558`) to
  abort a stuck contact (`LVU_ABORT`) if the finger is up, keeping real long-presses intact.

## Home

- `patch/lvhome.c`, `patch/lvhome.h` + `patch/lvgl/lvhom.c`. `lvhome_open` opens `m1plus_lvgl` directly and starts the Home modules (`pins`, `recent`, `dailymix`, `minibar`, `homecover`, `lshome`). `lhe_begin` pre-decodes cached pin and recent covers within a 90 ms budget (`pins_home_warm`, `recent_home_warm`) before frame 0, and `lvh_home` fades both the page and status bar in from black (`LVH_BOOT_FADE_MS = 260` ms) so boot has no hard cut or white flash. While fullscreen `screensaver_page` is on top, `lvh_tick` preserves the underlying status bar colour so lock-screen unlock never flashes a black bar. Without memory, now or on the way back from another page, Home falls back to Shanling's stock grid (`lvh_page.lost`). The way back to the stock Home is [Settings > Developer](home-guard.md).
- The modules stay the owners of their files, covers, timers and actions: `patch/menu.c` (rows, sections),
  `pins.c`, `recent.c`, `dailymix.c`, `minibar.c`, `homecover.c`, `lspage.c` (`lshome_home`). Each fills its part of an `lve_model`
  (`lvhome.h`), answers a tap and calls `lvhome_changed` when something of it is new; the next tick at rest reads
  it. Places and sizes are the widget page's constants, and `put_stats` (`patch/lvgl/lvhom.c`) draws the Listening Stats card.
- An album's cover (a pin, Recently Played) flies into the album page and back; the mini player's flies to
  Now Playing. Both are layers in Home's window. Meanwhile the modules hear that another window is in front
  (`*_home_over`): they share the album lists and the cover worker.
- The mini player: LVGL blurs what is under it (`lv_draw_blur`, radius 10), so a change that touches it redraws
  it whole (`dirty`). A pull up of 20 px opens Now Playing. A swipe of 56 px is the next or the previous track: the name leaves,
  and comes in from the other side with the new one or after 1.5 s.
- A held cover rises over its sheet. A pin that then moves 10 px closes the sheet and follows the finger, the
  others move to the slots they would have; the release writes the order (`pins_home_move`), outside the pins it
  changes nothing.
- Home's log block is written as another page takes its place, after 60 new frames, without `fsync`.
- LVGL stops in Home while another page is in front; its frame (576 KB) and its place stay. A new accent or
  background restarts it.

## Lists

- `lvlist.c` draws every list from an `lvl_model`: a grid of 2, walls of 3 and 4, rows of a cover and two lines, rows of
  one line with or without a picture; sections with headings, the rail and its bubble; the head (large title, or a
  picture and a name), two pills, a line under the last row; a chevron or "..." at a row's end, a favourite's star.
- The list is one LVGL object whose draw event draws the cells in view, so the cost does not grow with the
  library. The card, the sheet, the rail, the bubble and the buttons are LVGL objects.
- A page is one file on the stock side: `begin` fills the model and calls `lvl_give`, `act` answers what the list asks
  (`LVL_*`), `work` calls `lvs_work`. The "..." button asks `LVL_MORE`, a held item `LVL_HOLD`: the page answers with
  `lvl_card` or `lvl_sheet` and gets the row taken as `LVL_PICK`. `patch/lvalbums.c` is the example.
- `lvs_t` holds the pictures: one is decoded a tick (two small ones at rest in a wall), nearest to the middle
  first. While the list coasts, those where it will stop come first (`lvl_landing`), then the passing ones below
  400 px a second; at rest also a screen's worth around the view. The shared worker builds missing covers, for a
  long list only those within `reach` of the view.
- An album or Now Playing opens from an item's picture in the same window (`lvs_album`, `lvs_player`, `lvp_play` with
  the page's own way to start the player); `lvs_layers` does their work.
- The lists scroll as described in [Scrolling](#scrolling).
- A grid's pressed cover shrinks to 0.96 of its side about its centre where a row lights up, and grows back on release
  or when a drag starts; only its cell is drawn.
- A cover decoded while its placeholder is on the screen fades in over 120 ms (`lvl_cover_ready`; the last 32 and
  their times). One decoded before it came into view, or while the list moves faster than `LVL_FAST`, shows at once.
  Decoding is not held up: it looks at the list's speed only.
- Under a finger on the rail the letters near it bend left, 14 px at the finger and none 4 entries away, and the
  bubble goes up and down beside them with the finger. Let go, they are back in 150 ms.
- A grid's held cover rises to 1.05 above the sheet's scrim, moved (and shrunk, under a tall sheet) to stand clear
  of the sheet (`lvm_sheet_top`), and settles into its cell when the sheet closes. Rows have no such effect.
- A pull from rest at the top of a list whose "..." card has Search (the library's Albums, Artists) shows a
  magnifier and Search in the gap, white past 65 px of the band's travel; a release there opens the card's Search.
  A release on the way up, short of it, or a fling into the top does nothing.
- Rows of the local song lists and of Albums as a list swipe (`lvl_model.swipe`): right is Play Next, left is
  Favorite / Undo Favorite for a song and Add to Playlist for an album, by the sheet's own code and toasts. More
  than 12 px across, and 1.5 times the travel down, before a drag began makes the contact the row's; the strip
  under it turns white past 96 px, where a release acts. A contact from the left 18 px is the page's pull back.

### Select mode

- `lvl_model.select` puts a mark on each row (`mark`: none, yes, some; a grid's at the cell's foot), with 2 also
  reorder grips. The rows slide right and the bar rises in 200 ms. A tap anywhere on a row asks `LVL_MARK`; swipe,
  hold, "..." and the head's pills do nothing, and the edge pull is refused.
- The page gives the navbar (`lvs_select`: x or check, "N Selected", the Select All capsule) and up to two bar
  pills (`lvl_model.bar`, `bar_on` a bit each). The marks are an `m1_sel_t` of [selmode](selmode.md).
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

## Albums

- `patch/lvalbums.c`: the [Albums](albums.md) page on the rules of `patch/albums.c`, `viewsort.c` and `azlist.c`: list, grid of 2 and walls of 3 and 4, the "..." card (Search, Grid, List, four orders and their
  reverse), headings, A-Z and decade rail, the album sheet, the Cover Flow and Now Playing buttons.
- A change of shape keeps the top album, a change of order goes to the top. In front again after another
  window, the page reads the list again.

## Scrolling

- Albums and the album page scroll by the clock, with their own code (`lvu_scroll`): LVGL's fling
  moves by frames and starts from the sum of the last moves, so it goes further at a higher frame rate. A drag
  begins past `SLOP` (5 px) and smoothly dissolves that offset back to the original press over the next few samples.
  A quick flick starts up to 1.25 times faster than the finger (`GAIN`), each flick of a series faster again
  (`faster`, up to 2.0× and `TOP_SPEED`); the list slows by 0.26 % a millisecond (`DECAY`), below 420 px a second
  (`SLOW`) by the same amount every millisecond, and bounces softly at the ends.
- While it coasts it goes on by whole 60 Hz frames (`lvu_paced`), corrected slowly to the clock: the main loop
  starts frames 8 to 25 ms apart, the panel shows them evenly.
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
- Stock's `scroll_view` moves a flick's whole distance in 200 ms, and gives none to a gesture longer than
  200 ms (0x614b00..0x614c94). Here every release has momentum.

## Album page

- `patch/lvalbum.c` + `patch/lvgl/lvdet.c`: the [album page](album-page.md), by its numbers (`AH_*`, `AB_*`). `lvt_load` reads the album and `lvt_act` does what a
  tap asks for; `lvdet.c` draws everything in one object's draw event.
- Over LVGL Albums it is in the same window. The cover leaves its cell, grows into the header, and goes back to
  the cell on Back; the cell stays empty meanwhile (`lst.out`). Out of view, it grows in place.
- One number, `det.p` from 0 to 1, says how far the page is open. A critically damped spring moves it, and the
  page's colour, its texts, the cover's place and the status bar's tint follow it, so Back on the way turns the
  cover round. From `SOLID` on the page hides Albums, which is then not drawn.
- Scrolled, the cover shrinks and fades and the title appears in the navbar; pulled down, the cover grows.
- An album opens with one query: `loadAlbumdetailList` on Albums' own copy of the row leaves the tracks in the
  stock list. The favourites are read again only after another window was in front (`fs_dirty`).
- Cover, lengths and marks are looked up only while the page stands (`lvt_work`), the lengths after 400 ms at
  rest. The cover's worker job goes before the lengths'; a busy worker is asked again. In front again, the page reads the
  cover file again. A list that groups albums gives its own cover key (`lvt_key_hint`).
- The playing track has three 2 px bars in place of its number (`lvu_put_bars`), moving while the player plays and
  standing low otherwise. `lvdet.c` `beat` invalidates only their 12 px box every 80 ms, while the page stands, no
  finger holds it and the row is on the screen; they count as no motion. That tick's draw is marked `LVU_AMBIENT`, so
  the host's timer still rests: there the bars step every second 50 ms tick, about 10 a second.
- The track sheet and the "..." popup are the [row menu](rowmenu.md)'s rows in LVGL's [menu](#menus).
- **Select** opens the LVGL song list over this page on the album's tracks in select mode (`lvsongs_select`). The
  album stays under it and is read again when that list closes.
- From any other page the album gets an LVGL window of its own (`lvalbum_open`) and grows in place.

## Measurements

When `/mnt/mmc/m1plus-log` exists on the card (off by default, same opt-in marker as [home-guard](home-guard.md)),
closing a page appends one block to `/mnt/mmc/m1plus.log` (capped at 512 KiB): the opening time, LVGL's heap, the cover
decodes, the drawing time, AWTK's blit time and the gaps between frames (average, maximum, over 20 and
33 ms, and when the last 16 of these were), the time spent outside LVGL, for Albums the time to
read an album, how often Now Playing opened and how long the player's start and the covers took, and for the lists
the last 96 gestures. Cover Flow has a set for each mode and also shows its frame rate on the page.
Only frames drawn while something moves count.

## Playlists

- The [Playlists](playlists.md) page: grid of 2 and list, the "..." card (Grid, List, Title, Date Added, Last Played, Updated), the list-plus card
  (New Playlist, Import, Export, Delete Playlists), the long press sheet, the Now Playing button. The data and the actions are `patch/playlists.c`'s; `patch/lvplaylists.c` gives the list its model.
- A playlist is read (one query) as its picture is first wanted, then a mosaic takes one source a tick (`lvs_t.make`
  answers < 0 until it is whole). Nothing is read while the list moves. A chosen cover with Name on Cover has the
  name drawn over it in the grid (`lvl_item.named`).
- In front again the list is read again. The same database and rows keep what is known of each playlist and the
  place; a playlist that lacked a cover file is read again, and a changed cover or order makes the pictures again.
- Delete Playlists is [select mode](#select-mode) on this page, deleting by `playlists_delete`.
  New Playlist, Import and Export run over this page with the keyboard and the stock dialogs. A dialog is no main
  window, so the page still ticks under it: it takes no touch then (`lvh_page.menu`).
- The sheet's Play and Shuffle open Now Playing from nowhere.
- The Add to Playlist picker (`patch/lvpick.c`) opens inside `playlists_pick` over an LVGL page that can wait under
  it: New Playlist, Favorites, then the playlists in the saved order, each with the [picker](picker.md)'s mark; x and
  the check once something is asked. Where it cannot open, stock's picker does.

## Artists

- The [Artists](artists.md) page (`patch/lvartists.c`), with Album Artists, Genres and Composers. Artists have a round photo or its placeholder.
- A tap on an artist opens the [albums scoped to it](albums.md#scoped-to-an-artist) on the Albums list
  (`lvalbums_artist_open`): the photo and name, Play and Shuffle, years, All Songs last, the scoped order and card.
- The library's Albums page and an artist's each keep their own state, so one can open over the other, as can a second artist over the first.
- Holding a genre, a composer or a row that cannot be pinned does nothing.

## Songs

`patch/lvsongs.c` draws the local song lists and a playlist's contents (Songs, Favorites, Recently Added,
Recently Played, Most Played, Hi-Res, a genre's and an artist's or composer's songs). The query, order,
grey line, play, card actions and Recently Added's albums are functions of `patch/songs.c`
(`patch/songs.h`, [Songs](songs.md)).

The sheets are the row menu's, as on the album page. A tap or a pill opens
Now Playing over the list, its cover out of the row. A playlist's head is the chosen cover or the mosaic,
one source a tick, under a name of up to two lines. The stock list is checked every tick and read again
when another query replaced it; the tiles stay when the rows are the same.

Select and a playlist's Edit are [select mode](#select-mode) here, with the deletes,
reorder, rename and Cover page (`songs_remove_marked`, `songs_reorder`, `songs_rename`). Edit's Add Songs, and the
empty playlist's row, turn the same page into the library with a plus or a check a row; its check goes back.

## Folders

`patch/lvfolders.c`: the [Folders](folders.md) page on stock's folder state, with the order, pins and sheet
rows of `patch/folders.c` (`fol_*`). `folders_open` and `folders_open_pin` open it.

- One window for every level. A tap is stock's `folder_enter`, Back `folder_back`; the page is built again in
  place (`lvl_again`), from the top going in, at the offset the level was left at going back. Back at the root, or
  at a pin's level, closes the window.
- Rows are one line: a glyph at x 16, or with the Folder cover switch on a 40 px cover at x 8; a chevron on
  folders, storages and playlist files; the wave on what plays; a favourite's star. The wave and stars of the rows
  in view are looked at twice a second.
- A cover is one library query: one a tick, rows in view only, nearest the middle first, never while the list
  moves (`lvs_t.still`). The cover worker is not used.
- The "..." card, the Play / Shuffle pills and the hold sheets are drawn by LVGL.
- **Select** (the card's row; on a playlist file's tracks a navbar button) is [select mode](#select-mode) here,
  with Add to Playlist and Delete (`fol_delete`).
- A list replaced by another query is read again when the page is in front.
- The left-edge pull is refused below the root: it closes the whole window, with the stock state still in a
  folder. So no other LVGL page opens over such a level either, but the Add to Playlist picker.

## A server's lists

The Albums, album, Artists, Songs and Playlists pages take the [library source](subsonic.md#the-seam)
(`songs_open_src_in`, `albums_open_src`, `artists_open_src`, `playlists_open_src`, `album_open_src`). `patch/lvsrc.c` holds what they share, in each page's `lsrc_t`:

- Rows are `src->list`'s deque, which the page destroys. With none, `src->state` picks the spinner (`wf_spin0..7`)
  or the empty, failed or offline text.
- The page's work callback looks at `gen` every `LS_GEN_MS`: the list is read again when `gen_rows` (or the
  Downloaded list's `dl_rows`) moved and the page is at rest, else the rows are repainted.
- Covers come from `src->cover`, polled every `LS_COVER_MS`. A row's marks are `ls_marks_px`'s pictures
  (`lvl_item.marks`); offline rows are dim.
- A play goes through `so_play_src`; "Download to Play?" is asked from the next tick (`lsrc_confirm`), and
  `lsrc_menu` keeps the dialog's touches from the page.
- A page shows only what `ls_caps` allows: Search, no Cover Flow, no Select, no swipes. A server's playlists have no
  Add Songs row and no sheet, and its albums no sheet.

## Extras

- The items Home does not show ([menu](menu.md#extras-and-its-settings)), as rows of a glyph, a name and a chevron under their groups'
  headings, which stay at the top as they scroll. It opens collapsed at `SG_TITLE_H` (the small title in the navbar), and pulling down reveals the large title. `menu_extras_items` has the list, `pod_menu_tap` does what a row does.
- The navbar has Settings and Now Playing. In front again, the list is read again: Settings may have changed it.

## Radio

`patch/lvradio.c`: the [Radio](radio.md) stations page, on the engine (`patch/radio.c`) and shared helpers of
`patch/radiopage.c` (menu rows, requests, country sections, captions, view file, station card acts). `radio_open` and
`radio_open_at` open it directly.

- One window for every level: root, Radio Browser, Countries, Genres, station lists/grids, **Search Stations** (embedded
  LVGL keyboard), **Edit** (multi-select and drag-to-reorder on My Stations) and **Add by URL** (2-row form with embedded
  keyboard). Back goes up a level to its saved offset and closes at the root. A `Now Playing` row on the root is separated
  by a section gap.
- Stations are rows or a grid of 2 with their cached logos (and light-aware placeholder card); a row in view without one asks the logo worker.
- The directory is polled in the page's tick. Loading shows a spinner over the caption; failures are tappable captions that ask again, Back drops the request.
- `radio_open_at` (Control Center) opens or uncovers LVGL Radio directly at My Stations, Recently Played or Search Stations.
- Another LVGL page opens, and the edge pull works, at the root alone.

## Audiobooks

`patch/lvbooks.c`: the [Audiobooks](audiobooks.md) page for local books and LibriVox. `books_open` and the
Control Center's shortcuts open it directly. The model, texts and acts are `patch/bkpage.c`'s, on a `bk_t` of the
page's own.

- One window for the Library, See All (`LVL_COMPACT`), Book, **LibriVox** (Popular), **LibriVox Search** (embedded LVGL
  keyboard) and **LibriVox Preview** (download / open book) levels (`lvl_again`). Back goes up a level to its saved offset.
  Below the Library the left-edge pull is refused.
- Library: horizontal Continue Listening card (`shelf_mask`, 92 px cover with play disc; a tap plays), Books (20, then plain left-aligned See All) and Discover with the LibriVox row (`pod_ic_discovertile` glyph). With no
  book the hint stands below LibriVox (`notes`). Sections scroll naturally (`nopin`, `sec_gap`).
- A book: its cover, title and grey line (`lvl_model.line`), one centred auto-sized pill, a row per part. The playing part has the
  wave at the row's end; a played one has a grey title (`LVL_ROW_DIM`). Active downloads show inline progress rings
  (`lvl_item.ring` / `lvl_model.pill_ring`, drawn by `put_ring` in `lvlist.c`).
- "..." and the hold sheets are LVGL's. A tap on Playback Speed brings the sheet again with the next speed.
- Place, marks and download are looked at once a second while the page is in front.
- A book without a cover file gets its own art from the cover worker, for the books in view.
- Books and parts play directly in LVGL Now Playing (`LVN_BOOK`).

## Daily Mix

- The [Daily Mix](dailymix.md#the-page) page, with the songs, art, tint, Updated line, Add disc and play call of
  `patch/dailymix.h`.
- A list with the head `LVL_ART` (`lvl_art`): no navbar, the view is the whole page on the tint, the back disc floats.
  Pulled down past the top, the art grows into the gap. The Add disc asks `LVL_PILL` 2.
- Rows are the song lists': a tap plays from that song in the play mode kept, Now Playing over the page; a held row
  has the song sheet, a swipe is Play Next or Favorite, a favourite has its star, the playing row the wave.
- The status bar takes the art's top row. The Updated line and the wave are looked at once a second.

## Podcasts

`patch/lvpods.c`: the full [Podcasts](podcasts.md) experience on the model, texts, sheet rows and acts
(`patch/podcasts.h`, `pg_*`). `podcasts_open` (including with 0 shows), `podcasts_goto` and a Home pin
(`podcasts_open_show`, Back leaves) open it directly.

- One window, built again in place (`lvl_again`), with a stack of the levels under the one in front and their
  offsets. A show or an episode that is gone leaves for the level under it.
- Shows: a grid with a horizontal Continue Listening shelf (`shelf_mask`, up to 3 × 92 px cards with play disc) and Library rows (`rows_mask`, including Discover's `"Apple Podcasts"` sub and plain left-aligned `See All (N)`), the refresh line under the title (`line`), and an empty-state hint when no shows exist.
- A show: cover-tinted gradient (`bg_top`/`bg_bot` and status bar), cover head with centred auto-sized Latest Episode pill, 2-line show description (`desc`) and category/author (`line`), `"Episodes"` heading, and 173 px episode cards (`LVL_CARDS`: played/local badges, date/length, 2-line title, 2-line summary, inline play/download pill with progress ring asking `LVL_ITEM_PILL`, and `"..."`), followed by plain `See All`.
  A subscription with no archive fetches it first, its row counting.
- All Episodes: compact navbar title (`LVL_COMPACT`) with the complete `LVL_CARDS` list. The Filter holds for it and the show's page.
- The episode page (`LVL_EPISODE`): date/length/size with badges, up to 5-line left-aligned title, tappable 32 px show row (`LVL_HEAD`), left-aligned action pill with progress ring, paragraph-spaced show notes (`notes`), and navbar `"..."` for Save, Mark, Play and Remove Download.
- All Shows and Subscriptions: rows of cover, title and caption, a held one the show sheet.
- Downloaded and Saved: the card is read a show a tick (with played check badges on played rows). The rows stay under an episode page; a later read
  replaces them when it is done. In Progress rows show their progress ring and a sheet.
- **Discover**, **Directory Search**, **Show Preview & Subscribe**, **In-Show Search**, **Import from Card**, and all three
  **Select** modes (Show/All Episodes, Downloaded, Subscriptions) run inside LVGL using the embedded keyboard (`lvl_model.kb`),
  segmented control (`lvl_model.seg`) and card/row selection (`lvl_model.select`). Pulling down from the top opens Directory Search on Shows and Discover (while Discover is on) and In-Show Search on Show and All Episodes (non-preview with episodes).
- Sheets are LVGL's; Playback Speed, Episode Order and Filter open theirs again with the new value.
- Refresh and Refresh All run here, their progress (with spinner `line_icon`) on the refresh line; while refreshing, the
  `"..."` menu turns Refresh into red **Cancel** (`pn_cancel(PN_K_REFRESH)`, then dimmed `Cancelling…`); the result is a toast.
- In front, once a second: the card again when the network worker moved on, else the words and marks.
- The left-edge pull is refused on a level over another.

## Cover Flow

`patch/lvcover.c` + `patch/lvgl/lvcf.c`: the full [Cover Flow](coverflow.md) carousel (`coverflow_open` and
`coverflow_artist`), sharing `coverflow_render` (`patch/coverflow.c`), sort orders, Start At and saved position.

- Portrait and 90-degree rotated landscape shelves with rubber-band drag, velocity fling, cubic-ease snap, tap-to-open
  (into LVGL Album Detail) and tap-side-to-centre, plus a preparing screen with Cancel when covers are missing.
- Gaussian tick scrubber (`coverflow_bar()`) with smooth bloom/release animation, bubble/counter overlay, playing-album
  dot, `"..."` menu (Search Albums, Playing Album, Sort), hardware volume button stepping (`coverflow_volkeys()`), and
  LVGL Now Playing layer.

## Keyboard and Search

`patch/lvkb.c` + `patch/lvgl/lvkb.c` (reusable keyboard) and `patch/lvsearch.c` + `patch/lvgl/lvsrch.c` (Search page):

- **Keyboard (`lvkb_*`)**: pure-LVGL iOS QWERTY / AZERTY / Pinyin keyboard matching `patch/keyboard.h` proportions, with
  native Dark and Light palettes, smooth spring show/hide, nearest-key gap resolution, pop-up balloon, caps lock (two taps on shift), long-press accent
  strip (`a/e/i/o/u/c/n/y`), spacebar 1:1 caret trackpad, delete repeat, and stock Google Pinyin candidate/prediction strip.
- **Search (`lvsearch_open`)**: `search_open` / `search_open_in` / `search_open_src` open LVGL Search directly, sharing
  `patch/search.c`'s folding, Pinyin-initials matching, Navidrome query and recent-search history (`se_eng_*`). Includes
  scrollable filter chips, live debounced results with lazy 44 px covers, Recent Searches empty state, drag-to-hide
  keyboard, song playback directly into LVGL Now Playing, and long-press `lvm_sheet` with compact cover header.

## Subsonic Root and Folders

`patch/lvnd.c`: the [Subsonic](subsonic.md) root menu (`lvnd_root_open`) and server directory browser
(`lvnd_folders_open`), drawn by `lvl_view` (`patch/lvgl/lvlist.c`).

- **Root**: large title with live status line and icon/spinner (`line_icon`), seven rows (Albums, Artists, Songs,
  Playlists, Folders, Favorites, Downloaded), synced song-count footer, Search button, `"..."` card (Sync Now dimmed
  while syncing, Server Settings), and a centred signed-out empty state (`empty_box`: Add Server, Downloaded).
- **Folders**: one window for every level with a 24-deep level stack and saved offsets, A-Z headings and rail on index
  levels, lazy 40 px directory covers, server song marks right-aligned on `LVL_NAMES` rows, `"..."` track sheet,
  Play/Shuffle pills, and direct playback into LVGL Now Playing.

## Listening Stats

`patch/lvstats.c` + `patch/lvgl/lvst.c`: the [Listening Stats](listens.md) dashboard and Most Played ranking in one
LVGL window (`lvstats_open`, called from `open_page(POD_LISTENS_PAGE)`), plus the 7-day Stats card on LVGL Home
(`lshome_home` in `patch/lspage.c`, `put_stats` in `patch/lvgl/lvhom.c`, honouring Settings > Home Screen > Sections).

- **Dashboard**: collapsing large title, Week | Month segmented control, period stepper, hero total, counts and delta,
  daily bar chart with hold-to-inspect on Week, empty period notes, and grouped Most Played card (Top Song, Top Artist,
  Top Album).
- **Ranking**: pushed in-place from any Most Played row (`Songs | Artists | Albums`), lazy 44 px art decoding, direct
  song playback into LVGL Now Playing, and artist/album navigation; Back pops back to the Dashboard.

## Settings and Grouped Cards

`patch/lvgl/lvcard.c` (`lvc_view`) renders grouped iOS cards in Dark, Tinted and Light themes (collapsing titles,
switches, sliders, segmented controls, QR, progress bars, embedded `lvkb` fields, chunked text (`LVC_F_CARD`: on a card), internal push/pop,
custom cards via `lvc_register_custom`):

- **Settings (`patch/lvset.c`, `lvpages.h`)**: generated from `tools/pod_pages.py` (`POD_LVSET_PAGES[]`), running the
  Settings tree (`open_page` -> `lvset_open`) in one 10-level stack (Brightness, Volume/Balance/Crossfade, Wi-Fi
  Transfer + QR, Sleep Timer, Scrobbling, Cache, Card Scripts).
- **Cards, Update & Info (`patch/lvextra_pages.c`, `patch/lvgl/lvcard_extra.c`)**: Battery History (`lvbh_open`),
  Playlist Cover (`lvplcover_open`), Lock Wallpaper (`lvlockwp_open`), Update (`lvupdate_open`), Text Reader
  (`lvtext_open`), Station Info (`lvradioinfo_open`), Song Info (`lvsonginfo_open`) and Cover/File lists
  (`lvcovlist_open`).
- **Edit & Online Art (`patch/lvedit.c`, `patch/lvonlineart.c`)**: Main Menu/Extras/Sections/Control Center editors,
  Folder Picker (`lvlupick_open`) and Cover/Lyrics/Artist Photo search (`lvonlineart_open*`).
- **Wi-Fi, Bluetooth, Subsonic & EQ (`patch/lvwifi.c`, `patch/lvbt.c`, `patch/lvndsrv.c`, `patch/lvpeq.c`,
  `patch/lvgl/lvpeq_draw.c`)**: single-window suites with scan spinners, `lvkb` forms, live PEQ curve
  (`LVC_CUST_PEQGRAPH`), 10-band faders (`LVC_CUST_TENBAND`) and AutoEq.

## Control Center

`patch/lvcc.c` + `patch/lvgl/lvcc.c` (`lvcc_view.h`): Liquid Glass 2-page Control Center opened from `pd_open_dialog`
when `/mnt/mmc/m1plus-off` is absent (else stock `dialog/dropdown_dialog`): 4×2 tiles (`PULLDOWN_FILE`,
`PDLABELS_FILE`, Wi-Fi/BT long-press) + brightness slider on Page 1; media card, action discs and EQ/Sleep on Page 2.

## Limits

- No landscape (except Cover Flow).
- Folders: the small title does not show on a level with no rows.
- Radio: a caption keeps the large title.
- Songs: Add Songs does not slide in as a page of its own.
- The edge pull is for a page over another LVGL page only: there is no frame of any other page.
- Now Playing: no close tip. Every lyric line is broken at the first look, so long CJK lyrics cost more there.
