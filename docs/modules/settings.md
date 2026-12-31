# Settings and launcher

**Sources:** `patch/m1plus.c`, `patch/lvset.c`, `patch/lvgl/lvcard.c`, `tools/pod_pages.py`,
`tools/pod_settings.py`. User instructions are in the [manual](../manual/chapters/11-settings-and-reference.md).

Settings is main-menu item 18 (`j`), hidden by default. The Extras navbar always reaches it and it cannot
be turned off. It is an iOS-style page of grouped cards. This doc owns the page tree, the card pages and the
stock pages we open; what we persist is in [settings-files](settings-files.md). A page with its own doc is a
pointer row.

## Page tree

| Group | Row | Opens | Doc |
|---|---|---|---|
| top | Wi-Fi | our Wi-Fi page | [wifi](wifi.md) |
| | Bluetooth | our Bluetooth page | [bluetooth](bluetooth.md) |
| | Network Services | AirPlay and DLNA switches, SyncLink, Wi-Fi Transfer | [wifi-transfer](wifi-transfer.md) |
| | Home Screen | Main Menu / Sections / Extras, Regenerate Daily Mix | [dailymix](dailymix.md), [menu](menu.md) |
| | Library | Update Library, Rebuild rows, Split Artists, Split Genres, List Navigation, Folders, Cover Flow, Podcasts, Scrobbling | [Page notes](#page-notes) |
| | Now Playing | Display Mode, Idle Display, Lyrics Text Size, Cover Shrink, Status Bar, Center Info | [Page notes](#page-notes) |
| Playback | EQ | our Equalizer page | [peq](peq.md) |
| | Playback Settings | hub `m1plus_playset` with sub-pages Volume & Sound and Output | [playset](playset.md), [crossfade](crossfade.md), [nextalbum](nextalbum.md) |
| (card) | General | About, Software Update, Storage; Date & Time, Keyboards, Language | [General](#general), [storage](storage.md) |
| | Display | our page | [display](display.md) |
| | Buttons & Power | our page | [keyspower](keyspower.md) |
| | Appearance | Background, Accent, Tinted, Control Center, Control Labels | [accent](accent.md), [pulldown](pulldown.md) |
| | Battery | Battery Percentage, Charge Limit, Battery History | [battery](battery.md), [charging](charging.md), [batthist](batthist.md) |
| (last card) | All System Settings | stock's list (no Theme row), the fallback to every stock page | [theme](theme.md) |
| Developer | Startup | Boot to M1+ Music, Open Shanling Home | [home guard](home-guard.md) |
| | Tools | Screenshot, Cache, Settings Files, Card Script | [screenshot](screenshot.md), [settings-files](settings-files.md), [Card Script](cardrun.md#developer-page) |
| | Reset | Reset All Settings | [settings-files](settings-files.md#reset-all-settings) |

## Cards

Card pages are declared in `tools/pod_pages.py` (`Page(layout=[Row, Hdr, Note, GAP ...])`), compiled into
`POD_LVSET_PAGES[]` (`lvpages.h`, by `tools/pod.py`) and drawn by `lvset_open` (`patch/lvset.c`,
`patch/lvgl/lvcard.c`) in one stack with collapsing large titles and left-edge swipe back. Custom cards and
editors have their own controllers (`patch/lvedit.c`, `patch/lvextra_pages.c`, `patch/lvpeq.c`,
`patch/lvwifi.c`, `patch/lvbt.c`, `patch/lvndsrv.c`, `patch/lvstats.c`). `open_page` (`patch/m1plus.c`) has no
second renderer: it returns -1 when a page cannot open.

## Page notes

- **Home Screen.** Regenerate Daily Mix (own card) requests a new seed. The row and its note are hidden while
  no mix can be made (`dailymix_can_regen`: Daily Mix off, or a library under `MIX_MIN_LIB`). Main Menu,
  Sections and Extras: [menu](menu.md).
- **Battery.** [Battery Percentage](battery.md), [Charge Limit](charging.md), [Battery History](batthist.md).
- **Library.**
  - [Update Library](libupdate.md), Rebuild Covers and Rebuild Artist Photos
    ([rebuild rows](settings-files.md#rebuild-rows)).
  - Split Artists and Split Genres: [artist-split](artist-split.md). Use Sort Tags: [sorttags](sorttags.md).
  - List Navigation (Index Rail, Section Headers): [songs](songs.md), [artists](artists.md).
  - Cover Flow: [coverflow](coverflow.md). Podcasts: [podcasts](podcasts.md#settings-rows).
  - Scrobbling: [scrobble](scrobble.md#settings). The account pages are read-only; the accounts live in
    `scrobble.ini` on the card.
  - Album order is on the Albums and Cover Flow "..." cards ([albums](albums.md)).
- **Now Playing.** In order:
  - Display Mode (`m1plus_dispmode`): Keep Screen On ([bigcover](bigcover.md#keep-screen-on)), the Cassette
    theme ([tape](tape.md)) and the Vinyl record and base ([vinyl](vinyl.md)).
  - Idle Display: Off, Album Cover, Cassette, Vinyl, Lyrics, VU Meter. Off is stock's Cover mode byte
    ([bigcover](bigcover.md)).
  - Lyrics Text Size: Small, Medium, Large ([lyrics](lyrics.md)).
  - Cover Shrink (on by default: the cover shrinks while paused) and Status Bar (off by default)
    ([nowplaying](lvgl-player.md#status-bar)).
  - Center Info: Off, Track Position (e.g. 5/10) or Audio Quality, between the Now Playing times.
- **Display, Buttons & Power, Sleep Timer, Language, Equalizer:** own docs ([display](display.md),
  [keyspower](keyspower.md), [sleeptimer](sleeptimer.md), [language](language.md), [peq](peq.md)). Each reads
  stock's state when it opens and when it is back in front. The Sleep Timer page is not a Settings row: Now
  Playing's More sheet and the Control Center tile open it.

## Stock pages and state

Stock rows are `ACT_STOCK` (`pod_pages.STOCK_PAGES`): `m1_open_stock` is stock's plain `navigator_to`, unless a
window of that page is still in the stack, which is then brought to the front. Back returns to our page.
`SETTINGS_PINS` (`tools/pod.py`) and `STOCKROWS_PINS` (`tools/pod_pins.py`) pin the call sites.

- **Restack.** The Now Playing button leaves a page in the stack under the player, so a plain `navigator_to`
  would stack a second window. Restacking sends `EVT_WINDOW_TO_BG` / `TO_FG` and does not run the page's init.
  A restacked page names its window (third field of `STOCK_PAGES`); USB Mode and SyncLink have no window
  events.
- **Wi-Fi and Bluetooth stock pages are opened afresh, never restacked:** their inits start the scan and list
  timer and their to-background handlers stop them.
- The stock Settings init sets `syssetinto_flag` (and `playsetinto_flag`), which the pull-down reads. Our pages
  set nothing; the payload derives both ([pulldown](pulldown.md#settings-tiles-and-the-window-stack)).
- Row values come from the words the stock UI reads (stock tr keys, so they follow Language). No row toggles
  Wi-Fi or Bluetooth: `wifi_switch` sleeps on the UI thread.
- There is no Play Mode row on the Settings root: the mode is reached from Now Playing, the More sheet, the
  Queue header and Playback Settings.

| Row | Stock fallback |
|---|---|
| Wi-Fi, Bluetooth | stock's page when ours will not open; the hub rows are hooks 21 and 32 and honour the kill switch |
| Lock Screen | `systemset/screensaver_page` with the kill switch or when ours will not open ([lockscreen](lockscreen.md)) |
| Firmware Update, Regulatory, Format Storage, Reset | not linked: only under All System Settings |
| Power (stock's sleep page) | not linked: the Sleep Timer page is ours; stock's shows the same state |
| EQ | stock's Playback Settings EQ row opens our [Equalizer](peq.md) too |

## General

`m1plus_general` is two cards: About, Software Update ([update](update.md)) and Storage
([storage](storage.md)), with the free space as its value; Date & Time
([datetime](datetime.md)), Keyboards and Language ([language](language.md)). USB Mode (on Playback Settings,
`systemset/usbset_page`) and SyncLink (on [Network Services](wifi-transfer.md), `systemset/synclink_page`) are
direct `ACT_STOCK` rows with stock's words.

## About

`m1plus_about` shows stock's About values plus the build tag. Rows are `ACT_INFO`: label and grey value,
insensitive, read on open and on return to the front, no hook or write. Library counts are not shown (they
would need a query). An empty value reads "-".

- Sections: **M1+ Music** (build tag) and Firmware; **Device**: Model, Serial Number, Wi-Fi MAC, IP Address;
  **Storage**: Capacity, Available.
- Sources are stock's own (`SETTINGS_PINS`). Model and Firmware are stock's literals: Firmware is never
  patched, only the updater's compare is repointed ([version](version.md)).

## Keyboards

Three switch rows ([keyboard](keyboard.md)): English (on by default), French (AZERTY), Chinese (Pinyin). Each
is read each time the keyboard opens. The last one on cannot be turned off (`kb_only_on`, `kb_toggle`).
Turning one off also forgets it as the saved layer (`keyboard-last`).
