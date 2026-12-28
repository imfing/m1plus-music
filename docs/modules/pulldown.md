# Pull-down

**Sources:** `patch/lvcc.c`, `patch/lvgl/lvcc.c`, `patch/lvcc_view.h` (LVGL Control Center),
`patch/lvedit.c` + `patch/lvgl/lvlist.c` (LVGL Control Center editor), `patch/pulldown.c` (hooks,
window stack, tile actions, swipe gates), `tools/mod_pulldown.py`, `tools/mod_icons.py`,
`tools/pod.py` (`PULLDOWN_*`), `tools/pod_pages.py`, `PULLDOWN_PINS`, `PULLDOWN_FLAG_PINS`,
`TSDOWN_PINS`, `USBPOLL_PINS`, `USBTAKE_PINS` in `tools/pod_pins.py`.

Without `/mnt/mmc/m1plus-off`, `pd_open_dialog` opens the 2-page LVGL Liquid Glass Control Center
(`lvcc_open` in `patch/lvcc.c` + `patch/lvgl/lvcc.c`, [lvgl](lvgl.md#control-center)): 4×2 tiles and
brightness on Page 1, media card, action discs and EQ/Sleep on Page 2, sharing the tile config,
Wi-Fi/BT long-press and actions. On kill switch or LVGL open failure, the restyled stock pull-down
(`dialog/dropdown_dialog`) serves as fallback, with two repairs for a stuck pull-down. One hook on
dialog init and one on touch down ([payload](payload.md)).

## Look (AWTK fallback)

`mod_pulldown.py` runs after the font step on `ui/dialog/dropdown_dialog.bin` for kill-switch and
fallback use.

- Status bar (`view_sysbar`): same table as the real bar ([theme](theme.md) "Status bar"), 12 h/24 h.
- **Panel:** black at 92 % opacity (`mod_pulldown.PANEL_ALPHA`, stock `#141414`); bar copy stays opaque black.
- **Brightness card:** `view_backlight` (300 x 52 `#1C1C1E`, radius 26 at x 10..310, y 265..317),
  holding stock's `image0`, `image1`, `slider_backlight` via `pod_ui.bright_control`
  ([Display](display.md)); pinned by `mod_pulldown.restyle_backlight`.
- **Tiles & art:** 56 x 56 flat discs (26 px glyph, no ring) at stock centres (x 21/95/169/243, y
  11/111 in `view_switchs`). Off `#3A3A3C`/white, on white/`#141414` (accent when set,
  [accent](accent.md)), disabled `#2C2C2E`/`#636366`. Gain uses 2-/5-bar glyphs, Output "PO"/"LO".
- **Captions:** 16 px `#B0B0B0` (disabled `#555555`), 71 x 36 boxes 5 px under discs, 2-line wrap
  with `mod_pulldown.CAP_MARGINS` (left/right/bottom 0); build refuses overflow in en/zh.

## Tiles: hide, show and reorder

Settings > Appearance > **Control Center** (`POD_PULLDOWN_PAGE`) edits all seventeen tiles (8 stock +
9 ours, at most 8 shown). `open_page` opens the LVGL editor (`lvedit_pulldown_open` in
`patch/lvedit.c` + `patch/lvgl/lvlist.c`, using `lvl_view`). Tap toggles show/hide (`lve_pd_toggle`);
dragging a shown row's handle reorders (`lve_pd_drop`, `m1_moved`), saved atomically via
`lve_pd_save`.

- Row labels (`lve_pd_names`) are short texts of ours: Wi-Fi, Bluetooth, Button Lock, Gain, USB Mode,
  Output, Playback, System (stock captions did not fit). Each row has its tile's 24 px glyph
  (`lve_pd_icons`).
- Turning on a ninth tile is refused with the toast "Up to 8 controls".
- The navbar's restore button ([menu](menu.md), `LVE_ACT_RESTORE`) asks "Restore the default
  controls?"; Yes (`lve_pd_restore`) saves the default 8 stock tiles.

**File** `/mnt/data/m1plus/pulldown-tiles` (`PULLDOWN_FILE`): `<shown ids in order>[-<hidden ids>]`,
optional newline. Ids `0`-`7` are the stock slots in order (Wi-Fi, Bluetooth, button lock, gain, USB
mode, output, playback, system); ours are `8` Sleep Timer, `9` Settings, `a` Equalizer, `b` Power
Off, `c` AirPlay, `d` DLNA, `e` Wi-Fi Transfer, `f` Screenshot, `g` Dark Mode.

- Invalid or missing means the default (the eight stock tiles in stock order, ours hidden): an
  unknown character, an id twice, a second `-`, an empty file, 21 bytes or more
  (`PULLDOWN_FILE_MAX` / `PD_FILE_MAX`) or more than eight shown. A bare newline or `-` hides every
  tile.
- The page writes `<shown>-<hidden in id order>` (model: `pod_pages.parse_pulldown` /
  `format_pulldown`). The Settings Files page lists it.

## The hooks

- **Open hook** (`PULLDOWN_DIALOG_SITE`, `pd_open_dialog`): intercepts `on_wm_tsmove_fun`'s
  `navigator_to("dialog/dropdown_dialog")`. Unless `lvcc_is_open()`, a modal dialog is already over
  the main window, or `/mnt/mmc/m1plus-off` exists, it opens LVGL Control Center (`lvcc_open`,
  [lvgl](lvgl.md#control-center)) and returns 0 so stock skips its post-dialog flag checks. On kill
  switch or LVGL open failure it calls `navigator_to(name)` for the stock fallback dialog.
- **Over a stock page** that lies on an LVGL one (Home), Control Center opens over a grab of the
  screen, and the page below stays asleep: its status bar colour is not put back over the stock page.
- **Early pull** (`pd_wait_cb`): while a page is closing or the one in front is still waking
  (`lvh_unready`), an overlay can not open yet. The pull then waits, 16 ms at a time for about a
  second, and opens Control Center when the page is up; the lock page, a dialog, USB storage or a
  dark screen drops it. If the page never comes up, a pull in the next 5 s (`PD_GAVE_MS`) opens the
  stock dialog.
- **Fallback init hook** (`PULLDOWN_INIT`, `m1plus_pulldown_init`, wrapping
  `dialog_dropdown_dialog_init`; pinned prologue, trampoline; never boot-reachable): runs
  `pd_reconcile()`, runs `stock_pulldown_init_trampoline`, binds `pd_on_close` to cancel stock's
  10 ms slide timer, and (without the kill switch) refreshes the fallback bar copy with `bp_pulldown`
  (Battery Percentage), `lo_bar_refresh` (EQ mark and sleep timer icon) and `pd_clock` (12 h format
  `PD_CLOCK_12H` on `bar_dclock` when 24-Hour Time is off).
- **Tile config and labels:** `lvcc_refresh` (`patch/lvcc.c`) reads the tile order through
  `pd_load_order` -> `pd_load` and **Control Labels** (Settings > Appearance,
  `/mnt/data/m1plus/pulldown-labels`, `PDLABELS_FILE`, `0` off, missing/other on) through
  `pd_labels_setting` (`pd_labels_toggle`). Note AWTK hit-tests hidden widgets
  ([ui-rules](ui-rules.md)); LVGL Control Center hides captions cleanly by skipping caption draw and
  re-centring the two rows (`VCC_ROW0_NOLAB`, `VCC_ROW1_NOLAB`).

## Settings tiles and the window stack

Stock marks "inside settings" in two flags (`syssetinto_flag`, `playsetinto_flag`). The page inits
set them to 1, Back clears them and Home's foreground callback clears both. The tile visitor
disables a tile and skips its click while its flag is positive. The Now Playing button opens the
player over the page and closes nothing, so the settings window stays in the stack with its flag
set. Both tiles then stayed disabled everywhere until Home cleared the flags.

- **Reconcile.** `m1plus_pulldown_init` first makes the flags match the window stack
  (`pd_reconcile`). A page is inside settings (flag 1) when its window is in the stack and none of
  `playing_page`, `m1plus_radionp` or `home_page` is above it; otherwise 0. So a page in front is
  stock (its tile disabled), and a page behind the player has its tile enabled.
- **Open.** The two `navigator_to` calls in `on_wm_tsmove_fun` (and LVGL Control Center's deferred
  `PD_ACT_PLAYSET` / `PD_ACT_SYSSET`) run `pd_open_settings` (payload hook 22). If the page's
  window is still in the stack it is brought to the front with `m1_restack_window`
  ([playmore](playmore.md)) and its flag set to 1; otherwise, or if the restack fails, stock's
  `navigator_to` runs, and a failed open clears the flag.
- **The Playback tile opens our page** ([playset](playset.md)): restacked if in the stack, else
  opened like the Settings row (`pod_open_playset`), and stock's list only when ours will not open.
  `pd_reconcile` treats either window as the Playback page; the hub's sub-pages (Volume & Sound,
  Output) and their pickers are windows above it, so the tile is disabled over them too. Before
  restacking, its sub-pages left in the stack are closed (`pd_close_subpages`), because a page of ours
  keeps one window and a second instance would leave the first without its refresh. The System tile
  is unchanged.
- **Opener table & LVGL window reuse** (`pd_op`, `patch/pulldown.c`; `lvh_uncover_match`,
  `patch/lvhost.c`): 16 `(window, opener)` pairs in `.scratch`, no allocation. `pd_window_open` is
  `window_open` plus the opener record (used by `patch/lvhome.c` when opening stock windows from
  Home); the Volume status bar tap and the Equalizer tile record NULL ("rooted": opened by no page).
  An entry is cleared by its window's `EVT_DESTROY`, which also turns the entries opened from it
  into orphans (`PD_ORPHAN`). For LVGL settings/sub-pages (all sharing the `m1plus_lvgl` window
  name), `lvset_open_rooted` / `lvset_open` (`patch/lvset.c`, called via `pd_open_own` /
  `pd_open_page`) match an existing instance by page identity (`lvh_uncover_match` /
  `lvs_match_page`) and pop pages above it (`lvs_apply_pop_to`) rather than stacking a duplicate
  window; stock windows still use `pd_close_children` and restacking via `pd_op`. `pd_open_own` and
  `pd_open_settings` record their pages as rooted.
- No flag is touched on a Now Playing tap, in the main loop or on paint.

## Tiles of ours

Nine tiles can take any of the eight slots (hidden by default): six are actions, three toggle in place.

| Id | Tile | Art (`mod_icons.PD_OWN`) | Action |
|---|---|---|---|
| `8` | Sleep Timer | `drop_sleep` / `drop_sleepopen` (Lucide `moon`) | our Sleep Timer page ([sleeptimer](sleeptimer.md)) via `pd_open_own`; lit (`drop_sleepopen`, in `ACCENT_DISC`) while a timer is running (`SLEEP_FLAG != 0` and `SLEEP_TIME > 0`); a page behind the player is restacked, one in front is left alone |
| `9` | Settings | `drop_settings` (`layout-grid`) | our Settings root (`pod_open_settings`) |
| `a` | Equalizer | `drop_equalizer` / `drop_eqopen` (`sliders-vertical`) | our Equalizer page (`pod_open_peq`); lit while `EQ_FLAG != 0` |
| `b` | Power Off | `drop_power` (`power`) | the power key's long-press confirm, then `poweroff_page` ([Power Off](#power-off)) |
| `c` | AirPlay | `drop_airplay` / `drop_airplayopen` | a switch ([AirPlay and DLNA](#airplay-and-dlna)) |
| `d` | DLNA | `drop_dlna` / `drop_dlnaopen` (Simple Icons mark) | a switch |
| `e` | Wi-Fi Transfer | `drop_transfer` (`folder-sync`) | Wi-Fi Transfer page ([wifi-transfer](wifi-transfer.md)): `ns_transfer_ok()` (a toast "Connect to Wi-Fi first" and nothing else when offline), then `pd_open_page` (rooted) with `pod_open_wifitransfer`, as Network Services' row does, so both open one window; a page behind the player is restacked, and its `EVT_WINDOW_TO_FG` (`wt_front`) restarts the file server without a second `wt_opened` |
| `f` | Screenshot | `drop_shot` (`camera`) | `shot_start()` ([screenshot](screenshot.md)): the same two-step confirm as Settings > Developer > Screenshot, no page; a second tap while counting asks to cancel |
| `g` | Dark Mode | `drop_dark` / `drop_darkon` (custom `dark-mode`), lit in Dark, Auto included | Toggles Light (`2`) and Dark (`0`) in place via `pal_bg_set` and `lvh_relight`, overriding Auto. Control Center also follows Auto at 07:00 and 19:00 (`lvcc_relight`). Once idle, `lvcc_under` compares the backdrop’s theme with the current one. If they differ, it redraws the LVGL page (`lvh_under_relight`) or converts the greys of a stock capture (`lvh_turn`), then refreshes the blur (`lvcc_frost`) and crossfades the screen. |

Captions are keys of ours in 13 languages; AirPlay and DLNA are brand text. Wi-Fi Transfer's caption
is the Network Services row's full text; its row on the Control Center editor is the shorter
`Transfer`. `vcc_label_px` steps caption text down (16, 14, 12 px) so long translations fit two
lines cleanly inside the 71 px box.

- **Tile state & taps (`patch/lvcc.c`):** `lvcc_fill_tile` populates each shown tile's icon, label,
  lit/disabled state and hold flag (`PD_*` in `patch/lvcc.h`). `lvcc_on_tile_tap` checks `pd_is_blocked()` (the
  three stock guards: `DROPDOWN_BUSY == 2`, `POWER_USBSTATE == 2`, `airplayGetFlag() == 2`).
  Switches and toggles act in place (`lvcc_toggle_wifi`, `bs_toggle`, `lvcc_cycle_usb`,
  `lvcc_toggle_output`, `pd_toggle_net`) and refresh the view. Page-opening tiles call
  `lvcc_dismiss_then`, which records `lvcc.pending_act` and dismisses Control Center (`lvh_back`);
  `lvcc_end` schedules `lvcc_defer_cb` -> `lvcc_exec_deferred` -> `pd_exec_action` -> `pd_run` (or
  `pd_open_settings`) once Control Center is gone.
- Because Control Center is already gone when the action runs, **a page that will not open leaves
  nothing on screen**.
- **Adding a tile:** an id in `pod_pages.PULLDOWN_CHARS` and `PULLDOWN_TILES`, `PD_N` and a `PD_*`
  id in `patch/lvcc.h`, a case in `pd_run` (`patch/pulldown.c`) if it runs after dismiss,
  `lvcc_fill_tile` / `lvcc_on_tile_tap` (`patch/lvcc.c`), `lve_pd_names` / `lve_pd_icons`
  (`patch/lvedit.c`), `mod_pulldown.OWN`, a `drop_*` art image, a `POD_ROWS` glyph and a caption
  key in 13 languages.
- **Wi-Fi and Bluetooth long press** (`patch/lvgl/lvcc.c` `vcc_step`, `VCC_HOLD_MS` 500 ms,
  `VCC_DRAG_SLOP` 10 px, matching Home pins [pins](pins.md)): tiles with `t->hold` (`PD_WIFI`,
  `PD_BT`) emit `LVCC_TILE_HOLD` after 500 ms without dragging. `lvcc_act` calls
  `lvcc_dismiss_then(PD_ACT_WIFI / PD_ACT_BT)` -> `pd_run`, which
  opens or restacks our Wi-Fi / Bluetooth page via `pd_open_page` (rooted), falling back to stock's
  page on kill switch or open failure. Short taps stay toggles.

## Power Off

Tile `b`, caption **Power Off** (a key of ours: stock has only "Shutdown" and "Confirm Shutdown?").
The tap (`pd_poweroff`) does what the power key's long press does, minus the key-code test: nothing
happens while `STANDBY_MODE` is nonzero (a confirm is already up) or `POWERKEY_BLOCK` is 2.
Otherwise it wakes the screen (`awake_screen`), sets `STANDBY_MODE` 1, opens the stock confirm
"Confirm Shutdown?" through `pod_confirm_dialog` (so our scrim dims the page below), and on Yes
opens `poweroff_page`, which does the whole stock shutdown (resume record, stop the player, DAC off,
network stop, splash, poweroff). Any other answer, or a `poweroff_page` that will not open, sets
`STANDBY_MODE` back to 0.

**Our code never calls `system()` or `device_reboot`:** every stock shutdown goes through
`poweroff_page`, and a direct call would skip the resume save. Pinned in `PULLDOWN_FLAG_PINS`.

## AirPlay and DLNA

Tiles `c` and `d` are **switches** for the two service settings the Network Services page has
([settings](settings.md)). Captions are the brand texts `AirPlay` and `DLNA`.

- **Stock:** `airplay_switch` and `dlna_switch` only flip a setting byte (`AIRPLAY_FLAG` /
  `DLNA_FLAG`) and save it (`[SYSSET] AIRPLAY` / `DLNA`). Nothing starts or stops: the
  network-status timer starts or stops the services to match the byte, every tick, only while Wi-Fi
  is connected.
- **Tap** (`lvcc_on_tile_tap` -> `pd_toggle_net`): guarded by `pd_is_blocked()`, so **while an
  AirPlay session is playing both tiles refuse taps**, as stock's do. Otherwise it calls the switch
  function and refreshes Control Center in place without dismissing. Our code starts no service.
- If the byte is now on and Wi-Fi is not connected (`networkGetConnectStatus() <= 0`), the toast
  "Connect to Wi-Fi first" says why nothing starts. The byte is still flipped: it is a stored
  preference. Turning off never toasts.
- **Lit look:** `lvcc_fill_tile` reads `AIRPLAY_FLAG` / `DLNA_FLAG`. The on pictures are in
  `ACCENT_DISC`, so with an accent the lit disc is the accent. The picture shows the setting, not
  whether the service is running yet.

## Two pages

LVGL Control Center (`patch/lvcc.c` + `patch/lvgl/lvcc.c`) has two pages; a left / right swipe
slides between them with the finger, and tapping the segmented footer indicator (`VCC_HIT_DOTS`)
also flips pages. It opens on the last page visited (`lvcc.last_page`, memory only: page 1 after
power-on).

- **Page 1** (`vcc_draw_page1`): 4×2 tile grid and the frosted brightness capsule (`VCC_BL_*`,
  `lvcc_apply_bright` updating `LIGHTNESS`, `toolSetBackLight`, and saving on release via
  `LVCC_BRIGHT_END`).
- **Page 2** (`vcc_draw_page2`, refreshed by `lvcc_refresh_media` every `LVCC_POLL_MS` 500 ms in
  `lvcc_work`, redrawing only when `lvcc_sig` changes):
  - **Now Playing card** (`VCC_HIT_MEDIA_*`): 96 px cover (`LVCC_COVER_PX`, `LVCC_COVER_R`,
    `mb_art_t` via `mb_art_cover` / `mb_art_settle` / `mb_radio_art`, freed in `lvcc_end`), title
    and artist, favourite star (`LVCC_MEDIA_FAV`), transport (`LVCC_MEDIA_PREV`, `LVCC_MEDIA_PLAY`,
    `LVCC_MEDIA_NEXT`), and progress bar with elapsed/remaining times (or LIVE divider for Radio).
    - **Local music** (`LVCC_SRC_MUSIC`): title (from tag, `PLAYSONG_ID3INFO` or file name), artist,
      cover, play/pause (`playpause_quick_click`), skip (`next_quick_click` / `prev_quick_click`),
      progress bar (`get_playtimeandlength`), and star (`checkFavExist`, `deleteMusicFromFav` /
      `lvp_fav_add`; hidden for server tracks `lvcc_is_server`). Tapping the card (`LVCC_MEDIA_OPEN`)
      dismisses Control Center and runs `PD_ACT_NP` (`lvh_player()` else `m1_open_now_playing`).
    - **Nothing queued** (`LVCC_SRC_NONE`): "Not Playing", placeholder cover, dimmed transport and
      discs (`drop_cc_*_off`).
    - **Radio** (`LVCC_SRC_RADIO`, `mb_radio_active`): station name (`rd_meta_head`), subtitle
      (`mb_radio_line`), station logo (`mb_radio_art`, re-checked while `lvcc.rpend`), no star or
      skip buttons, single play/stop button (`mb_radio_play_click`), LIVE divider while running. Card
      tap runs `PD_ACT_RD_NP` (`lvh_player_radio()` else `rn_open`).
    - **Episode or book part** (`LVCC_SRC_PODCAST` / `LVCC_SRC_BOOK`, from `pc_is_path` /
      `bk_is_path`): episode/book title and subtitle, no star, skip buttons become back 15 s / forward
      30 s (`drop_cc_back15` / `drop_cc_fwd30`) calling `np_spoken_seek` (`patch/nowplaying.c`) in
      place.
  - **2×2 action discs** (`VCC_HIT_DISC` -> `lvcc_on_disc`; lit discs in `palette.ACCENT_DISC`,
    [accent](accent.md)):
    - **Music:** Play Mode (`pod_play_mode` / `pod_set_mode`, keeping Shuffle [shuffle](shuffle.md),
      with mode toast), Up Next (`PD_ACT_QUEUE`: `lvh_queue()` else
      `lvplay_open_queue()`, fallback `dialog/playqueue_dialog`), Go to Artist / Go to Album
      (`PD_ACT_ARTIST` / `PD_ACT_ALBUM` -> `pm_goto`, "Not found" on miss).
    - **Podcast / Audiobook:** Podcasts / Audiobooks (`PD_ACT_PODS` / `PD_ACT_BOOKS` ->
      `podcasts_goto(0, 0)` / `books_goto(0)`), Queue (`PD_ACT_QUEUE`), Show Notes / Book Info
      (`PD_ACT_NOTES` -> `podcasts_goto(path, 1)` / `books_goto(path)`), Next Episode / Next Part
      (`lvcc_next_raw`, stays open).
    - **Radio:** My Stations, Recently Played, Station Info, Search (`PD_ACT_RD_MY`,
      `PD_ACT_RD_RECENT`, `PD_ACT_RD_INFO`, `PD_ACT_RD_SEARCH` -> `radio_open_at` / `sinfo_open`).
  - **Two right status pills** (`VCC_HIT_PILL` -> `lvcc_on_pill`):
    - Top pill: **Equalizer** (`EQ_FLAG`, preset name via `peq_playing_name` refreshed every 4 ticks
      / 2 s, tap -> `PD_EQ`); for spoken audio, **Speed** (`lvcc_speed`, `LVCC_SPEED_NAME`, tap
      -> `np_speed_step` in place); for Radio, **Station** (`rd_fav_has`, tap -> `rd_fav_toggle` in
      place).
    - Bottom pill: **Sleep** (`SLEEP_FLAG` / `SLEEP_TIME`, `pc_left_text`, tap -> `PD_SLEEP`).
- **Slide and dismiss (`patch/lvgl/lvcc.c` `vcc_on_touch`):**
  - Horizontal drag (`VCC_G_HPAGE`) slides `vcc.page_x` with 1/3 overscroll resistance; on release a
    flick faster than 300 px/s (unless stagnant > 100 ms) or crossing midpoint snaps via
    `vcc_start_page` (`VCC_SNAP_MS`, ease-out cubic `vcc_ease_out3`) and emits `LVCC_PAGE`.
  - Dragging up (`VCC_G_VDISMISS`) past `VCC_DISMISS_PX` (or flicking faster than -350 px/s), or
    tapping below the sheet (`VCC_G_OUTSIDE`), animates closed (`vcc_start_open(0, VCC_CLOSE_MS)`)
    and emits `LVCC_DISMISS` -> `lvh_back`.
  - Brightness drag (`VCC_G_BRIGHT`) captures immediately inside the brightness capsule on Page 1.
- **Fallback:** `/mnt/mmc/m1plus-off` or `lvcc_open` failure falls back to stock
  `dialog/dropdown_dialog`.

## Swipe gates and the window stack

A stale word in stock's state can stop the pull-down opening until a reboot.

**Gates.** `on_wm_tsmove_fun` opens the pull-down only while `lockscreen_pageflag` is not 1 and
`dropdown_menu_state` is 0 (and the press began high on the screen with a move of at least 11 px
down). It stores state 1 before the open. `on_wm_tsdown_fun` stores `pressdown_y` only for state 0
or 3. The lock flag is set by the lock page's init and cleared by its close handler; the state is
set by the dialog's handlers (or `lvcc_open` / `lvcc_end`) and cleared on close. A window that goes
away without its close event leaves its word set for ever.

**A window can go without its close event** (from the disassembly): a close during an animation is
only stored in one pending slot, which a second close replaces; a forced close of the animation's
current window only ends the animation; `dialog_quit` does nothing unless the dialog's stage is
opened. While charging the device never enters standby, so the lock page is opened at wake with a
close animation.

**Rule: payload hook 30, `m1plus_tsdown`** (the prologue of `on_wm_tsdown_fun`, before stock's code
on every touch down) clears a word whose window is gone: `lockscreen_pageflag` when there is no
`screensaver_page`, `dropdown_menu_state` when `!lvcc_is_open()` and there is no `dropdown_dialog`
anywhere in the window stack.

- A window under another page keeps its word: its init does not run again when the page above
  closes, so a word cleared while it was covered would stay 0 once it is in front again (a second
  pull-down over the first). Such a covered window still blocks the swipe above it, as in stock.
- The two words are only cleared, never set; nothing is closed, destroyed or opened.
- Reconciling at touch down makes stock's own tsdown store `pressdown_y` for this touch, so the
  first swipe after a stale word already works.
- **Cost:** both words 0 and no possible lost USB page (the normal case) is at most five loads and
  the stock call, with no window-manager call, file, syscall or allocation. A nonzero word, or state
  2 with the cable in and no page pending (also every touch while USB Storage or USB DAC is open),
  reads the kill switch once and walks the window stack. On the kill switch the hook is stock. Pins:
  `TSDOWN_PINS`.

**The USB gate (third word).** `on_wm_tsmove_fun` also refuses while `usblink_status`
(`POWER_USBSTATE`) is 2, a computer has the card. Stock's card-mount check and auto standby /
power-off countdown skip it too. Only `check_usb_status` writes 0, 1 and 2, and only `usbmode_exit`
writes 3. On the host's answer the poll stores 2 and sets the USB page's pending byte
(`USB_PAGE_PENDING`). The response timer clears the byte, then opens `usbmode_page` and ignores the
result. The page's close runs `usbmode_exit` (state 3). On an unplug the poll resets only states 1
(with `storage_config.sh stop`) and 3, so a page that never opened, or went without its close event,
leaves state 2 for good. The byte can also stay set: Auto Update's modal scan dialog runs inside the
response timer, so a reconnect during the scan leaves state 2 and the byte waiting (the page then
opens late, cable or not).

**Rule: payload hook 38, `pd_usb_poll`** (the idle pass's `check_usb_status` call becomes a call to
it, then stock's poll). With state 2, no cable and no `usbmode_page` anywhere in the stack (also
under the lock page) it clears the byte and stores 1, and the same call runs stock's own unplug
branch for 1: `storage_config.sh stop`, `toolsSetpclinkStatus(0)` (the kernel keeps `pc_check` at 1
after an enumeration until firmware writes 0) and state 0. In USB DAC mode (`POWER_FLAG` 1) it first
calls `config_usbdac_lookback(0)`, `usbmode_exit`'s stop (`killall -9 uac2_loopback`, a no-op
without a loopback); stock's unplug script does not end that process. The swipe, the card-mount
check and auto standby come back without a touch, over the scan dialog too. With `usbmode_page` in
the stack (a normal unplug) the state is left for its own close, `usbmode_exit`.

**Rule: payload hook 39, `pd_usb_take`** (the response timer's read of the byte, through the asm
stub `pod_usb_site`). A request whose cable is gone (`POWER_EXT` 0) is cleared and read as none, so
the timer neither closes a lock page or pull-down for it nor opens USB Storage. With state 2 it then
calls `pd_usb_poll` at once, so a cable back before the next pass meets stock's 0 → 1 → 2. Otherwise
the branch is stock's.

- **Cost:** one load and stock's call per idle pass and per timer pass; while state 2 has no cable
  the kill switch (read once) and a window stack walk per idle pass. Pins: `USBPOLL_PINS`,
  `USBTAKE_PINS`.

With the cable in, the touch hook asks again for a lost page: state 2, no page pending and no
`usbmode_page` in the stack set the byte, so the response timer's next tick opens the page as stock
meant to; the swipe stays refused until it closes. State 3 is not stored instead: stock's unplug
skips `storage_config.sh stop` on 3. A pending page or the page in the stack leaves the state to
stock.

**The slide timer after the close (fallback dialog).** Stock's dialog close handler stores state 0
and removes only the 500 ms refresh timer, leaving the 10 ms slide timer to store state 3 on a late
tick. **Repair:** `m1plus_pulldown_init` binds `pd_on_close` to `EVT_WINDOW_CLOSE` (no new hook) to
cancel `timer_idex` when it is not `0xffffffff`. A refused bind leaves stock's behaviour.

**Limits.** A dialog on top of the stack but off-screen, a lock page on top but not shown, and a
lock page or dialog left under another page (its word stays set and blocks the swipe there) are left
to stock. With the cable in, a response timer held by the scan dialog still delays the USB page, and
the swipe waits for it or the unplug. While the byte at `0xa0a1c6` is set (car mode) stock's poll
returns at once, so a state 2 reset to 1 there waits for car mode to end before stock's unplug runs.
A USB page that opened and then went without its close event leaves the card as `usbmode_exit` would
have found it.
