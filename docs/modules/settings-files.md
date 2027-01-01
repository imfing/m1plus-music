# Settings files

**Sources:** `patch/home.c`, `patch/home.h`, `patch/setfiles.c`.

What the mod persists on flash and card, the Settings Files and Cache pages, and Reset All Settings.

## Persisted choices

- Switches and pickers save before they update their image or check; a failed save changes neither. Reading
  settings never writes them.
- `set_read(path, default)` (`patch/home.c`) reads every one-character file: the character of a file that is
  exactly `x` or `x\n`, else the default. `home-menu`, `pulldown-tiles`, `search-history`, `m1plus-start` and the
  Songs page's view records have their own parsers.
- Feature settings live in `/mnt/data/m1plus/` (`SET_DIR`). `home_write_atomic` makes the folder when missing
  and fsyncs it after the rename.
- The boot guard's files stay directly in `/mnt/data/` (`m1plus-start`, `m1plus-run`, `m1plus-bad`,
  `m1plus-off`; [home guard](home-guard.md)), so the crash path never depends on the folder.

**Our files under `/mnt/data/m1plus/`.** Every one is listed on Settings Files. "Else" means missing or
anything other than the listed values.

| File | Setting | Values / default |
|---|---|---|
| `albums-sort` | Albums order | `0` Title, `1` Artist, `2` Recently Added, `3` Year, `a`..`d` reversed; else Artist ([albums](albums.md#album-order-and-initial-selection)) |
| `albums-cols` | Albums grid size | `3`, `4` covers a row; else 2 ([albums](albums.md)) |
| `albums-view` | Albums view | `0` list; else grid |
| `appearance-accent` | Accent | index 0 Neutral (default) .. 6 Champagne ([accent](accent.md)) |
| `appearance-background` | Background | `0` Black (default), `2` Light, `3` Auto ([accent](accent.md)) |
| `appearance-headers` | Section Headers | `0` off; else on |
| `appearance-index-rail` | Index Rail | `0` off; else on ([artists](artists.md)) |
| `appearance-tinted` | Tinted | `1` on; else off ([accent](accent.md)) |
| `artists-rebuild`, `covers-rebuild` | Rebuild requests | exist (`1\n`) while requested; removed by Home's pass ([homecover](homecover.md#rebuild-covers)) |
| `artists-sort`, `genres-sort`, `composers-sort` | list order | `a` Name Z-A; else A-Z ([artists](artists.md)) |
| `battery-charge-limit` | Charge Limit | `0` 80 %, `1` 85 %, `2` 90 %, `3` 95 %; else no limit ([charging](charging.md)) |
| `battery-history` | Battery History | `1` on; else off; data in `battery-history.bin` ([batthist](batthist.md)) |
| `battery-percentage` | Battery Percentage | `1` on; else off ([battery](battery.md)) |
| `bluetooth-sync-volume` | Sync Volume | `0` off (Regular), `F` off (Fine), `2` on (Fine); else on (Regular) ([btsync](btsync.md)) |
| `buttons-swap` | Swap Prev / Next | `1` on; else off ([keyspower](keyspower.md#swap-prev--next)) |
| `buttons-seek` | Hold to Seek | `0` off; else on ([keyspower](keyspower.md#hold-to-seek)) |
| `double-tap-wake` | Tap to Wake: Double Tap | `1` on; else stock's `DOUBLEWAKE` decides ([keyspower](keyspower.md)) |
| `volume-tap` | Tap for Volume | `0` off; else on ([volume](volume.md)) |
| `home-swipe` | Swipe Up for Home | `0` off; else on ([keyspower](keyspower.md#swipe-up-for-home)) |
| `cassette-theme` | Cassette theme | `0` Normal, `1` Chrome, `2` Metal, `3` Auto (by track quality), `4` Cover; else Auto ([tape](tape.md)) |
| `coverflow-landscape` | Cover Flow Landscape | `1` landscape; else portrait ([coverflow](coverflow.md)) |
| `coverflow-volume-keys` | Cover Flow Volume Buttons | `1` on; else off |
| `coverflow-start` | Start At | `1` last position, `2` first album; else playing album |
| `coverflow-slider` | Cover Flow Slider | `0` hidden; else shown |
| `folders-sort` | Folders order | `0` Name, `1` Date Modified, `2` Type, `a`..`c` reversed; else Name ([folders](folders.md)) |
| `home-daily-mix` | Daily Mix | `0` off; else on ([dailymix](dailymix.md)) |
| `home-recent-albums` | Recent Albums | `0` off; else on |
| `home-listening-stats` | Listening Stats card | `0` off; else on ([listens](listens.md#home-card)) |
| `home-sections` | Home sections order | letters `d` `r` `l`, the rest follow; default `drl` ([menu](menu.md)) |
| `home-menu` | Main Menu / Extras | item ids in order, optional `-` and hidden ids; invalid = defaults ([menu](menu.md)) |
| `listening-history` | Listening Stats | `0` off; else on ([listens](listens.md)) |
| `keyboard-english` | English keyboard | `0` off; else on ([keyboard](keyboard.md)) |
| `keyboard-french`, `keyboard-pinyin` | French, Chinese keyboard | `1` on; else off |
| `keyboard-last` | last keyboard layer | `0` English, `1` Chinese, `2` French; else the first one on |
| `library-artist-split` | Split Artists | off: missing or unknown, `0`, `o<mask>` (keeps the mask); on: `1` (default separators `;` `/` `&` `feat.`), `m<mask>` (`M1_SPLIT_*` bits; `m0` splits nothing) ([artist-split](artist-split.md)) |
| `library-genre-split` | Split Genres | as above; `1` is `;` alone ([artist-split](artist-split.md#split-genres)) |
| `library-sort-tags` | Use Sort Tags | `1` on; else off ([sorttags](sorttags.md)) |
| `lockscreen-layout` | Lock Screen Player Style | `1` Mini Player; else Large Cover; applies at the next lock ([lockscreen](lockscreen.md)) |
| `nowplaying-idle` | Idle Display | `1` Cassette, `2` Vinyl, `3` Lyrics, `4` VU Meter; else Album Cover ([bigcover](bigcover.md)) |
| `nowplaying-position` | Center Info | `1` Track Position, `2` Audio Quality; else Off |
| `nowplaying-shrink` | Cover Shrink | `0` off; else on |
| `nowplaying-bar` | Status Bar | `1` on; else off ([nowplaying](lvgl-player.md#status-bar)) |
| `nowplaying-awake` | Keep Screen On | `1` on; else off ([bigcover](bigcover.md#keep-screen-on)) |
| `nowplaying-tip` | Now Playing's close tip (no row) | missing or `0`: still to be shown; else shown |
| `nowplaying-lyrics-size` | Lyrics Text Size | `0` Small, `1` Medium, `2` Large; else Large ([lyrics](lyrics.md)) |
| `playback-eq` | Equalizer curve | binary `M1PEQ04` record; missing/invalid: Flat, Auto. The switch is stock's `[PLAYSET] EQFLAG` ([peq](peq.md)) |
| `playback-eq-headphones`, `-lineout`, `-usb`, `-output` | per-output EQ | [peq](peq.md#per-output-eq-patchpeqoutc) |
| `playback-mono` | Mono Audio | `1` on; else off ([stereo](stereo.md)) |
| `playback-crossfeed` | Crossfeed | `0` Off .. `3` High; the player reads the derived `playback-stereo`, which is not listed |
| `playback-crossfade` | Crossfade | `a`..`l` on with 1..12 s, `A`..`L` off keeping the duration; else off, 5 s ([crossfade](crossfade.md)) |
| `playback-crossfade-auto` | Keep Albums Gapless | `0` Always; else Keep Albums Gapless |
| `playback-next-album` | Continue Playing | `1` Next Albums; else Off; `2` reserved for Auto Mix ([nextalbum](nextalbum.md)) |
| `playback-shuffle` | Shuffle (ours; stock's mode is never 2) | `1` songs, `2` albums; else off ([shuffle](shuffle.md)) |
| `playlists-sort` | Playlists order | `0` Title, `1` Date Added, `2` Last Played, `3` Updated, `a`..`d` reversed; else Title ([playlists](playlists.md)) |
| `playlists-meta` | Playlist times | text, one line per playlist (id, three times, name); never overwritten when unreadable |
| `playlists-view` | Playlists view | `0` list; else grid |
| `podcasts-sort` | Podcast shows order | `0` Latest Episode, `1` Title, `2` Last Refreshed, `a`..`c` reversed; else Latest Episode ([podcasts](podcasts.md)) |
| `pod-appearance` | Pod Theme | `1` Dark, `2` System; else Light |
| `podcast-online-search` | Podcast Discover | `0` off; else on |
| `podcast-delete-played` | Auto-Delete Played | `1` on; else off |
| `podcast-directory` | Podcast Directory | `1` Podcast Index; else Apple Podcasts |
| `podcast-region` | Podcast Region | two capital letters and LF (`tools/pcregion.py`); else Automatic |
| `pulldown-labels` | Control Labels | `0` hidden; else shown ([pulldown](pulldown.md)) |
| `pulldown-tiles` | Control Center | [pulldown](pulldown.md#tiles-hide-show-and-reorder) |
| `radio-recent` | Recent stations | `.m3u` of up to 10, newest first ([radio](radio.md)) |
| `radio-view` | Radio view | `1` grid; else list |
| `recently-added-view`, `genre-view`, `hi-res-view`, `tidal-downloads-view`, `subsonic-downloads-view` | Recently Added / Genre / Hi-Res / TIDAL & Subsonic Downloads view | five characters, such as `1g210` ([songs](songs.md#albums-and-songs)) |
| `scrobbling` | Scrobbling | `1` on; else off; read once by the first poll ([scrobble](scrobble.md)) |
| `scrobble-auto` | Auto Upload | `1` on; else off; read once by the first status bar tick |
| `search-history` | Recent searches | up to 5 UTF-8 lines, newest first; malformed = none ([search](search.md)) |
| `songs-sort-rev` | Songs direction | `a` Z-A (Title, File Name, Format); Recently Added uses stock's `sort_flag` 3 / 4 ([songs](songs.md)) |
| `subsonic-autoplay` | Subsonic Autoplay | `1` on; else off ([subsonic](subsonic.md#autoplay-and-artist-radio)) |
| `subsonic-cache-size` | Subsonic Audio Cache Size | a digit, `ac_mb`; missing 1 GB ([subsonic](subsonic.md#playback-and-the-queue)) |
| `subsonic-songs-sort` | Subsonic Songs order | `0` Recently Added, `1` Title, `2` Artist, `3` Album, `a`..`d` reversed; else Title ([songs](songs.md#a-library-source)) |
| `vinyl-base` | Vinyl base | `1` Snow; else Graphite ([vinyl](vinyl.md)) |
| `vinyl-record` | Vinyl record | `1` Cover; else Black |
| `led-dynamic` | Dynamic LED | `1`..`6` theme; `0` or missing off ([display](display.md#sample-rate)) |
| `wifi-networks` | Wi-Fi networks stock cannot read | `network={}` blocks; holds passwords; deleting it forgets those networks only ([wifi](wifi.md)) |

A leftover `album-order` file is moved into `albums-sort` once and deleted (`sort_migrate`,
`patch/covercache.c`).

**Stock state we read and write** (`config.ini`), the way stock's handlers write it:

| Setting | `[SYSSET]` key | Values |
|---|---|---|
| Lock Screen Enable | `SCREENSAVER` | 1 on (default), 0 off ([lockscreen](lockscreen.md)) |
| Lock Screen Wallpaper | `SCREENSAVERPATH` | `screensaver_default` or a picture in `/mnt/mmc/lockscreenimage` |
| Lock Screen Show Time | `SSAVERTIMESHOW` | 1 (default), 0 |
| Brightness | `LIGHTNESS` | 0..100 ([display](display.md)) |
| Screen Timeout | `LIGHTTIME` | 0 never, 1 15 s, 2 30 s, 3 1 min, 4 5 min |
| LED Light | `ATMOSPHERELEDMODE` | 0 off, 1 green, 2 blue |
| Follow Screen | `LEDFOLLOWSCREEN` | 0 / 1 |
| Screen Rotation | `ROTATEMODE` | 0 = 0 degrees, 1 = 180 degrees ([display](display.md#screen-rotation)) |
| Buttons & Power | [keyspower](keyspower.md#controls) | |

## Files on the card

`/mnt/mmc/.m1plus/` is `CARD_DIR`; writers make it only while the card is mounted. Reset All Settings touches
nothing on the card. Each owner's doc has the format.

| Path | Owner |
|---|---|
| `.m1plus/covers/`, `.m1plus/cache-stamp` | [homecover](homecover.md) |
| `.m1plus/artists/` | [artists](artists.md) |
| `.m1plus/durations` | [album-page](album-page.md#album-length) |
| `.m1plus/recently-played` | [recent](recent.md) |
| `.m1plus/home-pins` | [pins](pins.md) |
| `.m1plus/coverflow-position` | [coverflow](coverflow.md) |
| `.m1plus/daily-mix/` | [dailymix](dailymix.md) |
| `.m1plus/library-updated` | [libupdate](libupdate.md#last-updated) |
| `.m1plus/sort-names` | [sorttags](sorttags.md) |
| `.m1plus/scrobble-uploads` | [scrobble](scrobble.md#upload-record) |
| `.m1plus/podcasts/`, the Podcasts folder | [podcasts](podcasts.md) |
| `.m1plus/audiobooks/search/`, `Audiobooks/<book>/.librivox` | [audiobooks](audiobooks.md) |
| `.m1plus/art/` | [onlineart](onlineart.md) |
| `.m1plus/autoeq/`, `EQ/` | [peq](peq.md) |
| `.m1plus/subsonic/`, `subsonic.conf`, `Subsonic/` | [subsonic](subsonic.md) |
| `m1plus-off` | kill switch ([home guard](home-guard.md)) |
| `m1plus-noblur` | [minibar](minibar.md) |
| `m1plus-log`, `m1plus.log` | opt-in log: the empty marker, then the log ([home guard](home-guard.md)) |
| `m1plus-update-url` | [update](update.md) |
| `.scrobbler.log`, `.sent`, `.rejected`, `scrobble.ini` | [scrobble](scrobble.md) |
| `Radio/` | [radio](radio.md) |
| `screenshots/` | [screenshot](screenshot.md) |
| `lockscreenimage/` | [lockscreen](lockscreen.md) |
| `boot-logo.jpg` | [boot](boot.md#card-logo) |

## Cache

Settings > Developer > Tools > **Cache** (`m1plus_cache`) is a read-only page with the cover, artist photo and
track duration counts and the Clear Cover Cache and Clear Track Durations rows
([homecover](homecover.md#cache-page)).

## Rebuild rows

Rebuild Covers and Rebuild Artist Photos ask in the stock confirm dialog; only Yes writes the request file.
Home's background pass does the rest ([homecover](homecover.md#rebuild-covers)). The two are independent.

## Settings Files

Settings > Developer > Tools > **Settings Files** (`m1plus_files`, `patch/setfiles.c`) shows our own files as
raw values under their file names. Everything is read once as the page opens (`setfiles_open`); no timer.

- Card 1: the guard files. Card 2: `m1plus/`, one row per file (binary and long files show present or missing
  or a short summary).
- Only a present setting file is tappable: after a confirm, `setfiles_delete` unlinks that one file. It refuses
  the guard files and folder rows. A value the running player holds stays until it is read again or a restart.
- **Unsupported Files** lists old settings files nothing reads (`sf_retired`, each with its `.tmp`; mirrored as
  `RETIRED_FILES` in `tools/pod_pages.py`), for deletion one by one or all at once. A renamed setting gets its
  old name added to that table, not a migration.

## Reset All Settings

After a confirm, `setfiles_reset_all` unlinks every entry of `/mnt/data/m1plus/` (unknown names and `.tmp`
too; no recursion; the folder stays; at most 256 entries), then every `sf_retired` entry. Kept: the guard files
in `/mnt/data` and everything on the card, including `scrobble.ini`. Nothing reboots or re-applies live.
