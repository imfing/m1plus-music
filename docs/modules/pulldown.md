# Pull-down

**Sources:** `patch/lvcc.c`, `patch/lvcc.h`, `patch/lvgl/lvcc.c`, `patch/lvcc_view.h` (Control Center),
`patch/lvedit.c` + `patch/lvgl/lvlist.c` (editor), `patch/pulldown.c` (hooks, window stack, tile actions, swipe
gates), `tools/mod_pulldown.py`, `tools/mod_icons.py`, `tools/pod.py` (`PULLDOWN_*`), `tools/pod_pins.py`
(`PULLDOWN_PINS`, `PULLDOWN_FLAG_PINS`, `TSDOWN_PINS`, `USBPOLL_PINS`, `USBTAKE_PINS`).

Control Center replaces stock's pull-down (`dialog/dropdown_dialog`), which stays as the fallback with the kill
switch `/mnt/mmc/m1plus-off` or when LVGL cannot open.

## Control Center

Two pages; a horizontal swipe or a tap on the footer dots switches. It opens on the last page visited (memory
only). Swiping up or tapping below the sheet closes it.

- **Page 1:** up to eight tiles (4x2) and the brightness slider (`lvset_brightness`, [display](display.md)).
  **Control Labels** (Settings > Appearance, `pulldown-labels`) hides the captions.
- **Page 2:** a media card (cover, title, favourite star, transport, progress), four action discs and two status
  pills. It refreshes every `LVCC_POLL_MS`, redrawing only when `lvcc_sig` changes. Content follows the source
  (`LVCC_SRC_*`):

  | Source | Card | Discs | Top pill |
  |---|---|---|---|
  | Music | skip, favourite (not for server tracks); tap opens Now Playing | Play Mode, Up Next, Go to Artist, Go to Album | Equalizer |
  | Podcast / audiobook | back 15 s / forward 30 s | Podcasts or Audiobooks, Queue, Notes or Book Info, Next Episode or Part | Speed |
  | Radio | play/stop, LIVE, no star | My Stations, Recently Played, Station Info, Search | Station favourite |
  | Nothing queued | dimmed | dimmed | Equalizer |

  The bottom pill is Sleep.
- Page-opening tiles and discs dismiss first (`lvcc_dismiss_then`) and act once Control Center is gone, so a
  page that will not open leaves nothing on screen.
- The fallback stock dialog is restyled by `tools/mod_pulldown.py` (status bar as in [theme](theme.md), our
  brightness card, discs and captions; the build refuses overflowing captions).

## Tiles: hide, show and reorder

Settings > Appearance > **Control Center** edits the seventeen tiles (8 stock, 9 ours, at most 8 shown): tap to
show or hide, drag a shown row to reorder, saved atomically. A ninth tile is refused with "Up to 8 controls";
the navbar's restore button ([menu](menu.md)) restores the eight stock tiles. Row labels are short texts of ours
(`lve_pd_names`; stock captions did not fit).

**File** `/mnt/data/m1plus/pulldown-tiles`: `<shown ids in order>[-<hidden ids>]`, optional newline. Ids `0`-`7`
are stock's slots in order (Wi-Fi, Bluetooth, button lock, gain, USB mode, output, playback, system); ours are
`8` Sleep Timer, `9` Settings, `a` Equalizer, `b` Power Off, `c` AirPlay, `d` DLNA, `e` Wi-Fi Transfer,
`f` Screenshot, `g` Dark Mode.

- Invalid or missing means the eight stock tiles in stock order: unknown character, duplicate id, second `-`,
  empty file, 21 bytes or more, or more than eight shown. A bare newline or `-` hides every tile.
- Model: `pod_pages.parse_pulldown` / `format_pulldown`.

## The hooks

- **Open hook** (`pd_open_dialog`, for stock's `navigator_to("dialog/dropdown_dialog")` in `on_wm_tsmove_fun`):
  opens Control Center and returns 0, so stock skips its post-dialog flag checks. With the kill switch or a
  failed open it opens the stock dialog. Over a stock page that lies on an LVGL one, Control Center opens over a
  grab of the screen and the page below stays asleep.
- **Early pull** (`pd_wait_cb`): while a page is closing or still waking (`lvh_unready`) the pull waits up to
  about a second; lock page, dialog, USB storage or a dark screen drops it. If the page never comes up, a pull
  within `PD_GAVE_MS` opens the stock dialog.
- **Fallback init hook** (`m1plus_pulldown_init`, wrapping `dialog_dropdown_dialog_init`; pinned prologue, never
  boot-reachable): reconciles the settings flags, runs stock's init, cancels the slide timer on close, and
  without the kill switch refreshes the dialog's status bar copy (percentage, EQ and sleep marks, 12 h clock).
- Note AWTK hit-tests hidden widgets ([ui-rules](ui-rules.md)).

## Settings tiles and the window stack

Stock marks "inside settings" with `syssetinto_flag` and `playsetinto_flag`; page inits set them, Back and
Home clear them, and the tile visitor disables a tile while its flag is set. The Now Playing button opens the
player over the page without closing it, so the tiles would stay disabled everywhere.

- **Reconcile** (`pd_reconcile`): a flag is 1 only when the page's window is in the stack with none of
  `playing_page`, `m1plus_radionp` or `home_page` above it. So a page in front disables its tile and a page
  behind the player does not.
- **Open** (`pd_open_settings`, hook 22 and Control Center): a page still in the stack is restacked
  (`m1_restack_window`, [playmore](playmore.md)); else stock's `navigator_to`, and a failed open clears the
  flag.
- **The Playback tile opens our page** ([playset](playset.md)), stock's list only when ours will not open. Its
  sub-pages left in the stack are closed before restacking (`pd_close_subpages`): a page of ours keeps one
  window.
- **Opener table** (`pd_op`, 16 `(window, opener)` pairs in `.scratch`): tracks which page opened which;
  `pd_window_open` records it. LVGL settings pages all share the window name `m1plus_lvgl`, so
  `lvset_open_rooted` matches an instance by page identity and pops the pages above rather than stacking a
  duplicate.
- No flag is touched on a Now Playing tap, in the main loop or on paint.

## Tiles of ours

Hidden by default. Icons and lit art: `mod_pulldown.OWN`, `mod_icons.PD_OWN`.

| Tile | Action |
|---|---|
| Sleep Timer | our [Sleep Timer](sleeptimer.md) page; lit while a timer runs |
| Settings | our Settings root |
| Equalizer | our Equalizer page; lit while EQ is on |
| Power Off | [confirm, then stock's power-off](#power-off) |
| AirPlay, DLNA | [switches](#airplay-and-dlna) |
| Wi-Fi Transfer | `ns_transfer_ok()` (offline: toast only), then the same single window as [Network Services](wifi-transfer.md) |
| Screenshot | `shot_start()` ([screenshot](screenshot.md)): the same two-step confirm, no page |
| Dark Mode | toggles Light and Dark in place, overriding Auto |

Control Center also follows Auto at 07:00 and 19:00 and repaints the backdrop when the theme changes
(`lvcc_relight`, `lvcc_under`).

- A tap is refused under stock's three guards (`pd_is_blocked`: `DROPDOWN_BUSY == 2`,
  `POWER_USBSTATE == 2`, `airplayGetFlag() == 2`).
- **Wi-Fi and Bluetooth long press:** opens or restacks our page (stock's with the kill switch or when ours
  fails). A short tap toggles.
- Captions are our keys in 13 languages (AirPlay and DLNA are brands).
- **Adding a tile:** an id in `PULLDOWN_CHARS` and `PULLDOWN_TILES`, `PD_*` in `patch/lvcc.h`, `pd_run` if it
  runs after dismiss, `lvcc_fill_tile` / `lvcc_on_tile_tap`, `lve_pd_names` / `lve_pd_icons`,
  `mod_pulldown.OWN`, a `drop_*` image, a `POD_ROWS` glyph and a caption key.

## Power Off

`pd_poweroff` does what the power key's long press does: nothing while `STANDBY_MODE` is nonzero or
`POWERKEY_BLOCK` is 2; else wake the screen, set `STANDBY_MODE` 1, show stock's "Confirm Shutdown?" and on Yes
open `poweroff_page`. Otherwise, or if that fails, set `STANDBY_MODE` back to 0.

**Our code never calls `system()` or `device_reboot`:** every shutdown goes through `poweroff_page`; a direct
call would skip the resume save.

## AirPlay and DLNA

`airplay_switch` / `dlna_switch` only flip a byte and save `[SYSSET] AIRPLAY` / `DLNA`; the network-status timer
starts or stops the service to match while Wi-Fi is connected.

- The tiles refuse taps while an AirPlay session plays, as stock's do. Our code starts no service.
- Turned on without Wi-Fi: toast "Connect to Wi-Fi first"; the byte is still stored.
- The lit look shows the setting, not whether the service runs yet.

## Swipe gates and the window stack

A stale word in stock's state can stop the pull-down opening until a reboot.

**Gates.** `on_wm_tsmove_fun` opens the pull-down only while `lockscreen_pageflag` is not 1 and
`dropdown_menu_state` is 0 (press high on the screen, moved at least 11 px down). `on_wm_tsdown_fun` stores
`pressdown_y` only for state 0 or 3. The lock page and the dialog (or `lvcc_open` / `lvcc_end`) set and clear
the words.

**A window can go without its close event** (from the disassembly): a close during an animation is stored in one
pending slot that a second close replaces; a forced close of the animating window only ends the animation;
`dialog_quit` does nothing unless the dialog's stage is opened. While charging the device never enters standby,
so the lock page is opened at wake with a close animation.

**Hook 30, `m1plus_tsdown`** (prologue of `on_wm_tsdown_fun`, every touch down) clears a word whose window is
gone: `lockscreen_pageflag` without a `screensaver_page`, `dropdown_menu_state` without Control Center or a
`dropdown_dialog` in the stack.

- A window under another page keeps its word (its init does not run again), and still blocks the swipe, as in
  stock.
- The words are only cleared; nothing is closed or opened. Running at touch down, the first swipe after a stale
  word already works.
- **Cost:** in the normal case a few loads and the stock call. Otherwise it reads the kill switch once and walks
  the window stack; with the kill switch the hook is stock.

**The USB gate.** `on_wm_tsmove_fun` also refuses while `usblink_status` (`POWER_USBSTATE`) is 2 (a computer
has the card); card-mount check and standby / power-off countdowns skip it too. Only `check_usb_status` writes
0, 1, 2 and only `usbmode_exit` writes 3. On the host's answer the poll stores 2 and sets `USB_PAGE_PENDING`;
the response timer opens `usbmode_page` and ignores the result. An unplug resets only states 1 and 3, so a page
that never opened or went without its close event leaves state 2 for good. Auto Update's modal scan dialog runs
inside the response timer, so a reconnect during it leaves state 2 and the byte waiting.

- **Hook 38, `pd_usb_poll`** (around the idle pass's `check_usb_status`): with state 2, no cable and no
  `usbmode_page` in the stack it clears the byte, stores 1 and lets stock's own unplug branch run
  (`storage_config.sh stop`, `toolsSetpclinkStatus(0)`: the kernel keeps `pc_check` at 1 until firmware writes
  0). In USB DAC mode it first calls `config_usbdac_lookback(0)`, which stock's unplug does not do.
- **Hook 39, `pd_usb_take`** (the response timer's read of the byte): a request whose cable is gone is cleared
  and read as none, so no lock page is closed and no USB page opens for it; with state 2 it then calls
  `pd_usb_poll` at once.
- With the cable in, the touch hook asks again for a lost page (state 2, nothing pending, no page): it sets the
  byte. State 3 is not stored instead: stock's unplug skips `storage_config.sh stop` on 3.

**The slide timer (fallback dialog).** Stock's close handler stores state 0 but leaves the 10 ms slide timer,
which can store state 3 later. `m1plus_pulldown_init` cancels `timer_idex` on `EVT_WINDOW_CLOSE`.

## Limits

- A dialog on top but off-screen, a lock page on top but not shown, and a lock page or dialog left under another
  page are left to stock.
- With the cable in, a response timer held by the scan dialog still delays the USB page and the swipe.
- In car mode (byte `0xa0a1c6`) stock's poll returns at once, so the unplug reset waits until it ends.
- A USB page that opened and went without its close event leaves the card as `usbmode_exit` would have found it.
