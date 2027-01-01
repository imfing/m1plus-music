# The code payload: segment, trampolines, hooks, the entry

**Sources:** `tools/pod.py` (`SOURCES`, `FUNCTIONS`, `DATA`, `LIBC`, the hook pins), `tools/pod_pins.py`, `patch/link.ld`,
`patch/m1plus.c`.
M1+ Music adds pages through a MIPS payload appended to `/release/bin/demo`. The M1 Plus uses an X2000, Linux 5.10,
Buildroot glibc and AWTK; `demo` has a spare `PT_NULL` program header. All stock addresses and patch words are specific
to the pinned V2.3 binary: the pinned words live in `tools/pod.py` / `tools/pod_pins.py`, the addresses in
[addresses](addresses.md).

## The segment

`pod.py append_payload` pads `demo` to 64 KiB, appends `patch.bin` and rewrites the unused `PT_NULL` (`PH[10]`) into a
file-backed RWX `PT_LOAD` at va `0xb00000`. The mapping is checked not to overlap any segment.

- No `.bss`: writable state is a zero-filled `PROGBITS` `.scratch` section, so `memsz == filesz`; `pod.py` rejects a
  non-empty `.bss` / `.sbss`. LVGL's goes into `.scratch` ([lvgl](lvgl.md)).
- Anything large (frames and textures, job arrays, album copies) is heap, allocated when the page opens and freed on
  close.
- Compilation is non-PIC MIPS32r2 with `-Werror`, linked by `patch/link.ld` with `--gc-sections`. `SOURCES` in
  `tools/pod.py` is the source order.

## $gp and the trampolines

Every stock PIC function starts with three words that set `$gp = 0xa08550`. The payload needs no `$gp` of its own and
reaches stock code and data by absolute address. A hook overwrites the three prologue words with `j hook; nop`; its
trampoline restores `$gp` and resumes the stock function past them. A call-site hook replaces one `jalr` with `jal`.

## Calling stock code and libc

- **Stock functions** are absolute-address macros in the generated `stock.h`; the callee sets up its own `$gp`.
  `FUNCTIONS` in `tools/pod.py` lists every one and checks each against `.dynsym`; `DATA` pins the exported data.
- **libc only through slots `demo` already imports** (`LIBC` in `tools/pod.py`). No import is ever added.
- **Never `widget_get_text_utf8`.** It ignores its size for a wide text, so any text longer than the buffer overruns
  it. It is not in `FUNCTIONS`, so a call does not compile. Read text with `m1_text_utf8` (`patch/common.c`).
- **Stock list queries are page state.** `loadLocalClassList` / `loadAlbumList` replace `*pdeq_showlist` (and may set
  `nagvation_title` and `classinfo`), which every stock list page draws and plays from, and which their to-foreground
  does not re-read while the class is unchanged. Run them only from the page in front (its open, its tap, its own
  to-foreground), never from a timer or tick that runs while another page is in front. A page goes quiet on
  `EVT_WINDOW_TO_BG`.
- **Worker threads** (feeds, downloads, updates, cover jobs) touch no widget and call no stock function. Stock calls
  such as `reset_poweroptions_timer` come from page-scoped timers on the UI thread ([podcasts](podcasts.md),
  [update](update.md), [network](network.md)).

## Hook sites

One table owns the inventory; each site's address and words are in [addresses](addresses.md). "Boot" marks a hook that
stock reaches at boot (`tools/reach.py`): those do only bounded work (no thread, timer, loop over files or network
unless the row says so) and run stock's code on the kill switch or any failure. Every hook is pinned (`pod.py` asserts
the words, checks that no row edit touches a hook site and pins the input `demo` by SHA-256), and every fallback is
stock's own behaviour.

| # | Stock site | Payload function | Owner | Fallback and boot |
|---|---|---|---|---|
| 1 | Home icon click dispatcher | `m1plus_home_click` | [menu](menu.md), below | stock click |
| 2 | `home_page_init` (boot guard) | `m1plus_home_init` | [home-guard](home-guard.md) | stock init (boot) |
| 3 | `playing_page_init` | `m1plus_playing_init` | [lvgl-player](lvgl-player.md) | pure stock `playing_page` for AirPlay, DLNA, a pre-boot or tripped guard, the kill switch and an open failure |
| 4 | tag copy in `get_id3info` | `pc_id3_path` | [podcasts](podcasts.md), [scrobble](scrobble.md) | stock copy (boot) |
| 5 | library scan folder test | `m1_scan_dir` (`patch/common.c`): a directory named `.*` is neither listed nor walked, so `/mnt/mmc/.m1plus/` audio stays out of Songs | here | stock `strcmp`; no I/O |
| 6 | `toolsQueryDbTable`, `...AndSort` | `pc_library_query`, `pc_sorted_query` | [songs](songs.md), [albums](albums.md), [podcasts](podcasts.md), below | stock SQL (boot) |
| 7 | `dialog_playmore_dialog_init` | `m1plus_playmore_init` | [playmore](playmore.md) | stock init |
| 8 | status bar battery call | `bp_capacity` | [battery](battery.md), [charging](charging.md), [scrobble](scrobble.md#automatic-upload), [btsync](btsync.md), [btavrcp](btavrcp.md) | stock value; a cached flag when off |
| 9 | `select_timezone` | `tz_select` | [datetime](datetime.md) | stock function (boot) |
| 10 | `style_get_color` | `m1plus_style_color` | [accent](accent.md) | stock answer while the palette is inactive |
| 11 | `style_get_gradient` (leaf, no trampoline) | `m1plus_style_gradient` | [accent](accent.md) | the same function in the payload |
| 12 | `image_manager_add` | `m1plus_image_add` | [accent](accent.md) | stock while the palette is inactive |
| 13 | `mclSetPlayMode` | `sh_set_mode` | [shuffle](shuffle.md) | stock function (boot) |
| 14 | `mclLoadPlayList` | `sh_load_playlist` | [shuffle](shuffle.md) | queue as loaded (boot) |
| 15 | `dialog_dropdown_dialog_init` | `m1plus_pulldown_init` | [pulldown](pulldown.md) | stock runs first; stock tiles |
| 16 | `mclStartPlayer` | `rd_start_player` | [radio](radio.md), [queue](queue.md), [podcasts](podcasts.md) | flag and prefix checks for music; spoken paths also read the speed table and send `mclSetPlaySpeed`, skipped on kill switch (boot) |
| 17 | `on_backtoplayer_onclick` | `rn_backtoplayer` | [radio](radio.md), [lvgl-player](lvgl-player.md) | stock handler |
| 18 | `save_stop_player` / `save_start_player` | `rd_save_stop`, `rd_save_start` | [radio](radio.md) | one comparison, then stock |
| 19 | `toolsGetFileCreateTime` | `ft_created` | [songs](songs.md) | stock date (boot) |
| 20 | Line Out text | `lo_set_text` | [lineout](lineout.md) | stock text |
| 21 | Wi-Fi row of the All System Settings hub | `wifi_hub_open` | [wifi](wifi.md) | stock `navigator_to` |
| 22 | pull-down: the open, the Playback / System tiles | `pd_open_dialog`, `pd_open_settings` | [pulldown](pulldown.md) | stock `navigator_to` |
| 23 | `bigcover_page_init` | `m1plus_bigcover_init` | [bigcover](bigcover.md) | stock page |
| 24 | timed open in Now Playing's timer | `bc_timed_open` | [bigcover](bigcover.md) | stock `navigator_to` |
| 25 | `screensaver_page_init` | `m1plus_lockscreen_init` | [lockscreen](lockscreen.md) | stock lock screen |
| 26 | `mclNextSong` List-play end branch (mid-function) | `pod_na_site` | [nextalbum](nextalbum.md) | stock's end |
| 28 | play-history call in `on_wm_idle_status` | `sbs_play_record` | [subsonic](subsonic.md), [tidal](tidal.md) | stock `add_playrecord` |
| 29 | `loadLocalClassList` and its tail `deque_assign` | `ll_load`, `ll_assign` | [libload](libload.md) | stock copy (boot) |
| 30 | `on_wm_tsdown_fun` (every touch down) | `m1plus_tsdown` | [pulldown](pulldown.md) | a few loads, then stock; only clears a stale word or asks again for a lost USB page |
| 31 | play-status call in `on_wm_idle_status` | `tl_play_status` | [display](display.md) | stock `mclGetPlayStatus` |
| 32 | Bluetooth row of the All System Settings hub | `bt_hub_open` | [bluetooth](bluetooth.md) | stock `navigator_to` |
| 33 | status bar tap's open of the volume dialog | `vol_tap_open` | [volume](volume.md) | stock `navigator_to_with_context` |
| 34 | library scan: finish refresh, commits, batch COMMIT, folder line | `lu_scan_finish`, `lu_commit`, `lu_commit_folders`, `lu_batch_exec`, `lu_scan_path` | [libupdate](libupdate.md) | stock refresh and commit, no record; stock's folder text |
| 35 | event1 input thread's key table load (asm stub) | `pod_keys_site` | [keyspower](keyspower.md) | stock's key (boot) |
| 36 | end-of-track call in `on_wm_idle_status` | `rd_auto_change` | [radio](radio.md), [queue](queue.md) | stock `mclAutoChange` |
| 37 | home timer's checks of hciplayer's failure markers | `rd_notice` | [radio](radio.md), [queue](queue.md) | stock `access` |
| 38 | USB poll call in `on_wm_idle_status` | `pd_usb_poll` | [pulldown](pulldown.md) | stock `check_usb_status` |
| 39 | read of the USB page request (asm stub) | `pod_usb_site` | [pulldown](pulldown.md) | stock's read; drops the request when the cable is gone |
| 40 | SyncLink shown | `lo_link_show` | [lineout](lineout.md) | stock `widget_set_visible` |
| 41 | `check_cpumem` | `m1plus_check_cpumem` | `patch/power.c`: skips the 6 s `drop_caches=3` thread unless `/mnt/mmc/m1plus-off` exists (checked at boot and once after 15 s, for the async SD mount) | stock `check_cpumem` (boot) |
| 42 | `mclGetPlayType` call in `save_memoryplay_info` | `pc_mem_type` | [podcasts](podcasts.md) | stock type; one compare, a record read only for type `0xf001` |
| 43 | stock local .lrc reader's `fopen` | `ly_lrc_open` | [lyrics](lyrics.md) | stock `fopen` (boot: the Tidal player start from `platform_init` reaches it); one bounded file read |
| 44 | `tp_power` calls of `disable_fb` / `enable_fb` | `kp_tp_power` | [keyspower](keyspower.md) | stock `tp_power` (boot) |
| 45 | `tslib_run`'s input dispatch call | `kp_ts_dispatch` | [keyspower](keyspower.md) | stock dispatch (boot); touches pass at once while the screen is lit |
| 46 | volume keys' open of the volume dialog | `vol_key_open` | [volume](volume.md) | stock dialog (a key press, not boot) |
| 47 | `set_devicevolume` | `btsync_devicevolume` | [btsync](btsync.md) | stock function (boot) |
| 48 | power-off page's `img_shutdown` lookup | `pwr_shutdown_image` | [boot](boot.md) | stock lookup and picture |
| 49 | .lrc reader's `access` of `<track>.LRC` | `ly_lrc_access` | [lyrics](lyrics.md#embedded-lyrics) | stock `access` (boot, as 43); one bounded tag read after it fails |
| 50 | Tidal Genres timer's `parseTidalGenresJson` | `tidal_genres_parse` | [tidal](tidal.md) | stock parse |
| 51 | `memeory_startplayer` (boot resume) | `qsave_restore` | [queue restore](queue-restore.md) | stock resume (boot); its bounded boot work is listed there |
| 52 | `save_memoryplay_info` | `qsave_poweroff` | [queue restore](queue-restore.md) | always continues into stock |
| 53 | `device_reboot` (also factory reset and update reboots) | `qsave_reboot` | [queue restore](queue-restore.md) | always continues into stock |
| 54 | `createPlayListItem`'s two tests against 100 (asm stub) | `pod_plid_site` | [playlists](playlists.md#create) | stock's lowest free id; -1 is stock's "full" (a tap, not boot) |
| 55 | `sendBtHeadsetPlayInfo` | `btavrcp_play_info` | [btavrcp](btavrcp.md) | stock function (boot) |
| 56 | `sendBtHeadsetPlayStatus` | `btavrcp_play_status` | [btavrcp](btavrcp.md) | stock function (boot), run first |
| 57 | `dialog_confirminfo_dialog_init` | `lvconfirm_init` | [overlays](overlays.md) | stock confirm dialog (not boot) |
| 58 | the scan's tag read and the `taglib_file_free` in it | `st_scan_info`, `st_tag_close` | [sorttags](sorttags.md) | stock's calls (the second also at boot: two comparisons) |
| 59 | `parseplaycover_thd` local cover calls (`toolsGetAlbumCover`, `toolsGetExternCover`) | `cc_play_embedded`, `cc_play_folder` | [covercache](covercache.md) | stock calls (boot: `platform_init` spawns the thread); passes through before `home_ready()` or on kill switch |

Sites without a number:

| Site | Owner | Fallback |
|---|---|---|
| Display page Lock Screen row (asm stub `pod_lock_site`) | [lockscreen](lockscreen.md) | stock page |
| `screen_action` backlight calls (`bp_light_on`, `bp_light_off`) | [battery](battery.md) | stock `toolSetBackLight` |
| All Playback Settings Equalizer row (asm stub `pod_eq_site`) | [peq](peq.md) | stock page |
| `mclGetPlayMode` display sites (`sh_display_mode`) | [shuffle](shuffle.md) | stock mode |
| `scroll_view` before-children slot, a data word (empty in stock) | [gestures](gestures.md) | empty slot |
| hciplayer (second binary, own payload through its spare `PT_NULL`, `tools/mod_player.py`): a data word and branch words, no prologue hook | [peq](peq.md), [stereo](stereo.md) | filter passes audio through (also with `/mnt/mmc/m1plus-off`) |

Rules:

- Library rows use call-site and immediate edits, not extra prologue hooks.
- Page-owned paint events and timers follow their feature's lifetime; no global paint or main-loop hook beyond the
  table. Hooks 10 - 12 are the one accepted relaxation of the no-paint-hook rule.
- Hooks on the main loop's idle path or the home timer (26, 28, 31, 36 - 39) do a few loads or compares before stock;
  anything more runs only on an album end, a track start or while the radio owns the player.
- Kill switch `/mnt/mmc/m1plus-off`: scope in [safety](safety.md#kill-switch). Hooks 5, 6, 22 and 33 never read it
  (bounded work or tap-only, stock fallback); 43 reads it on every call, before the file; 49 only after stock's
  `access` failed; 13 and 14 use stock's own switch; 16, 36 and 37 read both switch files (`home_off`) only while the
  radio owns the player; 30, 38 and 39 read them once (cached) at the first stale word or USB state.
- `tools/reach.py` decides boot reachability; hooks not marked "boot" are reached only through the navigator's
  page-init dispatcher, a tap or the status bar, never from `main` / `platform_init`.

## Hook 4 and hook 6 detail

**Hook 4** (`pc_id3_path`): stock's path copy runs, then for a path under `/mnt/mmc/Podcasts/` (and no kill switch)
the episode, show and album are written into the struct and stock builds `song_name` / `song_artist` from them. Any
other path calls `scrobble_started` ([scrobble](scrobble.md)). Boot-safe: no allocation, and no file I/O beyond the
kill-switch check for a podcast path.

**Hook 6** (`pc_library_query` / `pc_sorted_query`): a `select` from `songtable` gets a filter that leaves out
`/mnt/mmc/podcasts/` and `/mnt/mmc/audiobooks/` (ASCII case-insensitive; `Podcasts Extra/` stays), applied before
stock's grouping, so an album shared by music and an episode keeps the music row and artwork and untagged episodes add
no Unknown rows.

- **An album is its first track:** lowest `track` (NULL or <= 0 after the tagged), then lowest `fileurl`. Album lists
  and album track queries are rewritten to that order, so `deque_at(list, 0)` is the first. The rewrite leaves stock's
  column list alone, because stock's row callbacks check the column count.
- Cover cache files carry a leading `f` so covers made from an older query's first track are never read.
- `getAllFav`'s query excludes the Podcasts and Audiobooks paths; with `pc_saved_scope` set it lists only them, last
  saved first (the Saved page).
- Any other text, a missing SQL pointer or a rewrite over 1 KB (stack buffer) goes to stock untouched. The filter is
  not scoped to a page. Test: `test/pod/scan.py`.

## The entry (`patch/m1plus.c`)

`m1plus_home_click` reads the icon's name (stock stores the Home id as a decimal string). It opens the entry menu for
icon id 99 (`POD_ENTRY_ID`), and for id 1 (Tidal) while `/mnt/data/m1plus-bad` exists ([home-guard](home-guard.md)
"Recovery"); the Update Library tile opens our page ([libupdate](libupdate.md)). On the kill switch, any other id or a
page that fails to open, stock's click runs through the trampoline.

`open_page` returns an LVGL page's `lv*_open` result or -1; there is no AWTK page behind it. Adding a page:
[recipes](../recipes.md).

The entry is an icon of its own, id 99 ("M1+ Music"), which `patch/home.c` adds to the stock grid; Tidal opens Tidal.
The icon has no stock id, so Home customisation cannot hide it (the grid rebuild drops it; `hm_fg` puts it back), and
the dispatcher sends an id outside 0..17 to its default (nothing), so a tap that reaches stock with the kill switch on
is harmless. The HiFi store (id 0) is not in `main_allmenu` (ids 1..17), so no icon of it exists to reuse.
