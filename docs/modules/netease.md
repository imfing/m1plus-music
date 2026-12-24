# NetEase Cloud Music

**Sources:** `patch/necode.c` / `necode.h` (QR encoder), `patch/neparse.c` / `neparse.h` (JSON, rows and cookie helpers), `patch/neapi.c` / `neapi.h` (worker and session), `patch/nequal.c` / `nequal.h` (quality), `patch/nelogin.c` / `nelogin.h` (sign-in/account page), `patch/nepage.c` / `nepage.h` (browse root, levels and row sheet), `patch/necover.c` / `necover.h` (cover cache), `patch/neaudio.c` / `neaudio.h` (offline audio cache, index, eviction and download worker), `patch/neplay.c` / `neplay.h` (playback bridge, cache modes, URL keep-alive, Hook 51/16, likes and scrobble calls), `patch/nelyric.c` / `nelyric.h` (synced lyric fetch and cache); shared-UI branches in `patch/m1plus.c`, `patch/libsrc.c`, `patch/nowplaying.c`, `patch/bigcover.c`, `patch/queuepage.c`, `patch/pulldown.c`, `patch/playmore.c`, `patch/onlineart.c`, `patch/lyrics.c`, `patch/radio.c`, `patch/recent.c`, `patch/sbsrc.c`, `patch/scrobble.c`, `patch/setfiles.c`; registries and generated assets in `tools/pod_pages.py`, `tools/pod_ui.py`, `tools/pod_i18n.py`, `tools/pod.py`, `tools/pod_pins.py`, `tools/necode.py`; preview `tools/preview/preview_netease.py`.

NetEase Cloud Music is a direct-to-device streaming service: the player talks only to
`https://interface.music.163.com` over Wi-Fi, with no NAS or computer proxy. The entry is
**Extras → NetEase Cloud Music** (`ACT_NEMUSIC`, window `m1plus_nemusic`). It is not a local or
Subsonic library source: its rows and queue records are separate, and its cached audio stays under
`.m1plus/ne-audio/` rather than in the local library. Synced line lyrics are cached under `ne-lyrics/`
and audio follows the offline cache modes below. The custom browse and sign-in windows are
`ui/m1plus_nemusic.bin` and `ui/m1plus_nelogin.bin`; the NetEase Settings page and its Audio
Quality and Cache pickers are cards pages `m1plus_neset`, `m1plus_netquality` and `m1plus_necache`.

## Quality

`patch/nequal.c` saves one digit `0`..`5` in `/mnt/data/m1plus/netease-quality` (also listed on
Settings Files; Reset All Settings removes it). Missing or invalid text reads as `3` (Lossless).
The Settings **Audio Quality** row opens the picker (`m1plus_netquality`, rows `Standard` ..
`Master`, a check on the saved row) and shows the saved level. Every URL and song request sends
the matching level to the `player/url/v1` endpoint:

| Saved | Request value | Picker label |
|---|---|---|
| `0` | `standard` | Standard |
| `1` | `higher` | Higher |
| `2` | `exhigh` | Very High |
| `3` | `lossless` | Lossless (default) |
| `4` | `hires` | Hi-Res |
| `5` | `jymaster` | Master |

The server can return another level (`level` in each URL item; for example `jyeffect` for a
Master request on supported tracks). `ne_level_label` maps the returned value for display:
`jyeffect` is **HD Effect**, `sky` **Immersive**, `vivid` **Panorama** and `dolby` **Dolby**;
other values show as returned. Each prepared queue item carries the returned level/type and its
fresh URL; `ne_rec_level` exposes the returned level and Now Playing's Info page appends its
label to the Location value. The Settings row shows the saved request level; a failed or trial item
is filtered out before playback starts.

## Sign-in and account

`patch/nelogin.c` owns `m1plus_nelogin` (also reachable as **Account** in the root page's "..."
menu). The page is black, with the Sign In navbar and a white 288 px rounded card at (16, 54)
(`NEQR_CARD`, radius 18). The QR view is 270 x 270 at (9, 9) inside the card: 6 px modules,
37 modules and a 4-module (24 px) quiet zone each side, painted from `patch/necode.c` (QR Model 2,
version 5, level L, byte mode, up to 106 bytes; `text = https://music.163.com/login?codekey=<key>`).
Only dark module runs are merged into rectangles over the white view.

- Opening with no saved `MUSIC_U` starts a key request (`/api/login/qrcode/unikey`, form `type=3`)
  and enters `KEY_LOADING` ("Loading…"). A guard failure (no Wi-Fi, unset clock, missing CA
  bundle) shows the reason with retry/import and starts no worker request.
- `SHOW_QR` paints the card and "Scan with NetEase Cloud Music". A poll
  (`/api/login/qrcode/client/login`, form `key=<unikey>&type=3`) runs at most every 2 s, one at a
  time while the worker is idle. `801` stays on the QR; `802` enters `SCANNED` ("Scanned, confirm
  on phone"); `800` enters `EXPIRED`; a local 180 s timeout also enters `EXPIRED`, and the code is
  cleared. `-462`, `8821` and `8810` enter `BLOCKED` with the verification message. Starting a new
  key flow or expiring the code invalidates the old poll generation, so a late `803` cannot save
  cookies or bump the auth generation.
- `803` requires a non-empty `MUSIC_U` in the returned cookies before merging the whitelisted
  cookies (`MUSIC_U`, `__csrf`, `MUSIC_A`, `MUSIC_A_T`, `MUSIC_R_T`, `MUSIC_R_U`, `MUSIC_SNS`,
  `NMTID`) and verifying the account; the auth generation increments and the session cookie file
  is written atomically to `/mnt/mmc/.m1plus/netease-cookie` (at most 2048 bytes, only while the
  card is mounted). The new jar and generation are committed only after that card write succeeds;
  a failed write keeps the old session. A new `MUSIC_U` otherwise saves immediately; other cookie
  refreshes are written at most once per 60 s.
- **Import Cookie** reads `/mnt/mmc/.m1plus/netease-cookie-import.txt` (at most 16 KiB,
  `Cookie:` prefix and semicolon-separated pairs accepted). It extracts only the whitelisted keys
  above, verifies them through `/api/nuser/account/get`, and only on success replaces the saved
  session and deletes the import file. A rejected, unreadable or oversized file is kept and the
  page shows "Import failed" (or the guard/blocked reason).
- With a session, the page opens the account view: nickname, VIP member / Standard, and **Sign
  Out**. Sign Out asks first (`Sign out of NetEase Cloud Music?`); Yes calls `/api/logout`, stops
  NetEase playback when it is the active source, deletes `netease-cookie` and its `.tmp`, resets
  the jar to fresh device cookies and increments the auth generation. **Refresh QR Code** /
  **Scan Again** returns to a fresh key flow. Import and retry stay available on error states.
- The session jar also holds generated base device cookies (random `_ntes_nuid`, `deviceId`,
  `WNMCID`, `_ntes_nnid`, `NMTID` and the fixed client cookies); these are generated once from
  `/dev/urandom` when no jar exists and kept in `netease-cookie`. `netease-cookie`,
  `netease-cookie-import.txt` and `.m1plus/ne-art/` contain private data or media fetched for the
  account; `netease-cookie` is plain text on the card. Logs and toasts never print the cookie or a
  signed stream URL.

## API worker

`patch/neapi.c` runs one detached serial worker on demand, with an 8-slot job queue, an 8-slot
result queue and one request at a time. Only the worker calls `net_perform`, libcurl and
`pcjson`/`neparse` helpers; the UI takes results with `ne_api_take` for page commands or
`ne_api_take_kind` for a specific kind, so playback and page results cannot consume each other.
All requests are HTTPS POSTs with the iPhone user agent, `Referer: https://music.163.com`,
`NET_FAIL | NET_HTTPS | NET_NODOWNGRADE | NET_NOFOLLOW`, 10 s connect / 25 s total, and the
response cap `NE_JSON_MAX` (2 MiB). `NET_NOFOLLOW` means an HTTP redirect is an error and
credentials/cookies are never forwarded to a new host. Base URL is
`https://interface.music.163.com`; `NE_BATCH` is 32 ids per detail/URL/scrobble batch.

Every request uses form fields (`post`/`post_len` in `net_req_t`; no multipart) and the cookie
header built from the jar plus `os=pc; appver=3.1.17.204416`. Login key and poll requests use a
jar with the saved login cookies stripped (device cookies stay); logout requests identify the
session before clearing the jar. Endpoints and parameters:

| Purpose | Endpoint | Form / answer |
|---|---|---|
| QR key | `/api/login/qrcode/unikey` | `type=3`; `unikey` |
| QR poll | `/api/login/qrcode/client/login` | `key=<unikey>&type=3`; `code` 800/801/802/803, cookies on 803 |
| Account / verify | `/api/nuser/account/get` | no fields; `profile.userId`, `nickname`, `vipType`, `account.id` |
| Logout | `/api/logout` | no fields |
| Personalized playlists | `/api/personalized/playlist` | `limit=30&total=true&n=1000` |
| Daily recommendations | `/api/v3/discovery/recommend/songs` | no fields |
| Charts | `/api/toplist` | no fields; `list[]` (`id`, `name`, `updateFrequency`, `coverImgUrl`); `artistToplist` ignored |
| User playlists | `/api/user/playlist` | `uid=<id>&limit=50&offset=<offset>` (paged) |
| Playlist detail | `/api/v6/playlist/detail` | `id=<id>&n=1000`; missing rows fetched from `/api/v3/song/detail` in 32-id `c=<json>` batches |
| Recently played | `/api/play-record/song/list` | `limit=1000` |
| Subscribed albums | `/api/album/sublist` | `limit=50&offset=<offset>` (paged) |
| Album songs | `/api/v1/album/<id>` | no fields (single song-detail batch endpoint `/api/v3/song/detail` serves missing tracks) |
| Subscribed podcasts | `/api/djradio/get/subed` | `limit=50&offset=<offset>` (paged) |
| Discover podcasts | `/api/djradio/hot/v1` | `limit=30&offset=<offset>` (paged) |
| Podcast programs | `/api/dj/program/byradio` | `radioId=<id>&limit=50&offset=<offset>` (paged) |
| Stream URLs | `/api/song/enhance/player/url/v1` | `ids=<url-encoded json list>&level=<level>&encodeType=flac`; max 32 ids |
| Like | `/api/radio/like` | `alg=itembased&trackId=<id>&like=true|false&time=3` |
| Scrobble | `/api/feedback/weblog` | `logs=<url-encoded json>` (a startplay line then a play line) |
| Synced lyrics | `/api/song/lyric` | `id=<song id>&lv=1&kv=1&tv=-1`; `lrc.lyric` (empty/whitespace-only = no lyrics) |

Row parsing (`neparse.c`) has bounded strings (`NE_ID` 32, `NE_TITLE` 128, `NE_SUB` 128,
`NE_ART` 256, `NE_URL_MAX` 512), at most `NE_ROWS_MAX` 1000 rows per list, and stops with
`truncated` when more rows exist or `trackCount > 1000`. Chart rows map `/api/toplist` `list[]`
entries to playlist rows; missing `id`/`name` skips the chart, an invalid or too-long `coverImgUrl`
leaves art empty, and `artistToplist` is ignored. Recently Played is deduplicated by id in
first-seen order. Playlist rows carry grouping bits (`NE_ROW_LIKED`, `NE_ROW_OWNED`,
`NE_ROW_SUBSCRIBED`); `specialType == 5` (liked) is placed first in Created Playlists, Created
keeps owned rows and Subscribed keeps subscribed rows not owned by the account (classification
uses the account uid when present). URL answers keep only `http(s)` URLs without `|` or `}` under
512 bytes and with any present item code equal to 200; trial items are marked and filtered at
playback. Results are claimed by kind and request generation, so page, login and playback
consumers cannot steal each other's results; a full result ring evicts the oldest result rather
than dropping the newest, and stale page/login results are dropped on navigation/close or when
their generation is replaced. `ne_auth_gen` increments on login/import/logout, and
`ne_api_cancel_all` drops queued jobs and pending results. Errors map to `NE_NOWIFI`, `NE_NOCLOCK`,
`NE_NOCERT`, `NE_CERT`, `NE_AUTH`, `NE_BLOCKED` (301/account mismatch and `-462`/`8821`/`8810`)
or `NE_ERR`. Starting the logged account view with a guard failure shows that reason instead of
leaving the view blank.

## Browsing (`m1plus_nemusic`)

`patch/nepage.c` draws the page in one content view's `EVT_AFTER_PAINT`; a 250 ms page timer
clears expired lists, takes only its own API kinds and repaints. The navbar has Back, the small
title and the "..." capsule (`btn_more`) and Now Playing. The large title (`nemusic_title`) and
small title use `m1_fit` to cut translated titles to their 296 px / 156 px rooms with an ellipsis.
The page has an 8-frame level stack (`kind`, title, id, scroll offset, generation). Opening a
row pushes a frame; **Back** closes an open sheet/popup first, otherwise pops a frame and restores
its scroll offset, closing the page at the root. Menu rows use the shared 24 px icon at x 16 and
text from x 56, with a hairline and chevron; cover rows (chart lists, playlists, albums, podcasts
and tracks) keep a 40 px tile at x 8, with text from x 56. Track rows use title 20 px white and
sub 18 px grey at `LIST_TITLE_Y` / `LIST_SUB_Y`, a 64 px pitch and `VIP` / `TRIAL` badges at the
right.
The `...` zone on track rows is the shared rowmenu zone; it opens the two-row sheet **Play Now** /
**Like** or **Unlike**.

- **Logged-out root**: large title, "Sign in to NetEase Cloud Music", the **Scan with NetEase
  Cloud Music** and **Import Cookie** pills (both open the sign-in page) and **Cached Songs**; no
  account request is made. The root "..." popup offers Scan and **Settings**.
- **Logged-in root**: large title, the account line (nickname clipped to 190 px, then VIP member
  or Standard right-aligned), and five rows: **Recommendations**, **Charts**, **Podcasts**, **My
  Music** and **Cached Songs**. The popup offers **Account** (sign-in page), **Refresh
  Data** (reloads account and root) and **Settings**. The account is requested once
  per page/session change; while it loads the line reads "Loading…". A login/logout seen by the
  timer resets the stack to the root and reloads.
- **Settings** (`m1plus_neset`): the popup's **Settings** row opens this standard cards page in
  both states; **Audio Quality** and **Cache** open their pickers, with the note "Caches played
  songs on the card, up to 2 GB.".
- **Cached Songs** (`NP_CACHED`): local song rows from `ne_cache_rows`, sorted by `last_used`
  descending with no API request or spin; an empty cache shows "No Results". It has Play / Shuffle
  pills and the shared track sheet, and tapping a row starts `ne_play_start_cached` from that row in
  order (wrapping at the 500-row `NE_QUEUE_MAX` window). Playback uses local cache files offline and
  even in Off mode; missing files are dropped when the list is built.
- **Recommendations L1** (`NP_REC_L1`): **Recommended Playlists** (personalized playlists; title
  and copywriter/count sub) and **Daily Recommendations** (recommended songs).
- **Podcasts L1** (`NP_POD_L1`): **My Subscriptions** (`djradio/get/subed`) and **Discover
  Podcasts** (`djradio/hot/v1`). A podcast opens its programs (`dj/program/byradio`); a program's
  playable id is `mainTrackId` (or its `mainSong.id`), never a direct URL.
- **My Music L1** (`NP_MY_L1`): **Recently Played**, **Created Playlists**, **Subscribed
  Playlists** and **Albums**; a playlist opens its tracks and an album opens its songs.
- **Charts L1** (`NP_CHART_L1`): static category page with **Official Charts** and **Other
  Charts** (no API request). Each opens a non-paged chart list from `/api/toplist`: Official
  shows the four fixed IDs `19723756`, `3779629`, `2884035`, `3778678` in that order; Other
  excludes them and keeps API order. A chart row opens the existing playlist tracks page (same
  playback and likes); Back reloads the chart list and restores its scroll offset. There is no
  chart cache or automatic refresh.
- **Lists** (API levels): the list is requested when the level loads; while waiting,
  `label_status` shows "Loading…" and the spinner (`ne_spin`) is visible; an empty track/API list
  shows "No Results", a failure shows the mapped reason ("No Wi-Fi", "Set the date first",
  "Certificates missing", "Could not sign in", the blocked verification message, or "Can't
  connect"). Tapping the status line retries a failed list. A playlist claiming more than 1000 tracks
  (or a list cut to `NE_ROWS_MAX`) shows **Showing first 1000 tracks** under the rows; a chart list cut to
  `NE_ROWS_MAX` shows **Showing first 1000 charts** (Official Charts keeps its four fixed rows without a
  caption). Track lists show the
  Play / Shuffle pills (calling `ne_play_start` at the selected row / shuffle); a row tap starts
  from that row in order. A failed/pending API result is ignored after Back/close by generation.
  The five paged scopes (user playlists, subscribed albums, subscribed podcasts, discover podcasts
  and podcast programs) fetch `limit/offset` pages (50 rows, 30 for discover podcasts); the page
  timer requests the next page when the scroll offset is within 160 px of the content end or the
  content is shorter than a screen, one request at a time. The rows append without clearing the
  loaded rows or resetting the scroll offset, filtered Created/Subscribed pages auto-advance when
  a page yields no rows, and the footer paints `Loading…` or the mapped error; tapping a failed
  footer retries the same offset. `hasMore`/`more` metadata or a short page marks the end; the
  cumulative loaded rows stop at 1000. Chart lists are fetched once from `/api/toplist`, are not
  paged and have no footer; `np_load`, Back and level changes still reload that level from offset
  0 and restore its saved scroll offset, clamped to the loaded rows when catch-up fails or ends
  short.
- **Cover files**: each row's art is `https://...` fetched through `necover.c` and decoded into
  the row's tile with a placeholder until it lands, or a bundled `pod_ic_*` icon for menu rows.
- **Row menu / popup**: `rowmenu_bind_album` / `rowmenu_bind_popup` build the sheet and account
  popup on the shared widgets. The track sheet's **Play Now** calls `ne_play_start` for that row;
  **Like/Unlike** optimistically toggles `ne_like_toggle` for a browse row using a temporary
  `REC_ID = NE_LIKE_REC_ID` (`0x7e000000`) with the song id in `REC_NAME`; the pending table keeps
  up to 8 browses and rolls back with a "Try Again" toast on failure. The sheet label is drawn
  from `ne_rec_liked`; the first successful toggle is reflected after the page timer runs.

The Play/Shuffle pill glyphs, scan/import pills and hidden controls all use the shared asset
rules: conditional controls start hidden and insensitive and are shown/sensitive together.

## Covers

`patch/necover.c` stores covers as `/mnt/mmc/.m1plus/ne-art/<fnv1a32>-250.jpg` or `-500.jpg`
depending on size. `ne_cover_get(url, big, path, cap)` returns `1` when cached (writing the file
path), `0` when queued/downloading, `-1` when missing/non-HTTPS or when that URL/size has failed
recently (a bounded 60 s failure backoff, so a bad cover is not retried every tick). URLs are
fetched over HTTPS with `NET_NODOWNGRADE`, no Cookie or Referer, with `?param=250y250` or
`?param=500y500` (or `&param=` when a query exists). The single detached serial worker keeps a
queue of at most 8 covers; downloads are capped at 512 KiB (250 px) / 2 MiB (500 px), reject
`text/html` bodies and write atomically through `m1_card_write`. On a mounted card the folder is
trimmed to 32 MiB by deleting the oldest files when it exceeds that limit. `ne_cover_get` never
runs without the card. `ne_rec_cover` and `ne_rec_thumb` map a queue record's slot art URL to the
big/small cache file for the playback UI.

## Offline cache

`patch/neaudio.c` owns the card audio cache, atomic text index, LRU eviction and one detached
serial HTTPS download worker. `ne_cache_mode()`, `ne_cache_set(mode)` and `ne_cache_mode_key(mode)`
back NetEase Settings > **Cache** (`ACT_NECACHE`) and its check picker `m1plus_necache`
(`ACT_NECACHESET`: While Playing default `1`, Before Play `2`, Off `0`). `/mnt/data/m1plus/netease-cache`
holds one digit (Settings Files; missing/invalid reads While Playing). Changing the mode saves first,
cancels an unfinished download and keeps existing files.

- **Files and index**: `/mnt/mmc/.m1plus/ne-audio/<song_id>.<ext>` (safe ASCII id, lowercased type
  sanitized 1..7 chars or `mp3`; `ne_cache_path_for`, `ne_cache_path_ours`). `index` is rewritten
  atomically through `m1_card_write`: header `M1NA1 <next_seq>` then tab-separated `last_used`,
  `saved_seq`, `size`, `duration_ms`, `song_id`, `title`, `sub`, `album`, `art`, `level`, `type`
  (bounded 2048 entries / 2 MiB). Malformed lines/duplicates are skipped, missing files dropped, bad
  header or oversized index reads empty. Load removes `.part` files and unreferenced orphans; a failed
  index write after rename deletes the new file. `ne_cache_lookup`, `ne_cache_touch`, `ne_cache_rows`,
  `ne_cache_remove` and `ne_cache_total` expose the manifest on the UI thread; an unmounted card reads
  empty and deletes nothing.
- **Capacity and eviction**: `NE_AUDIO_MAX` 2 GiB (2,147,483,648 bytes), `NE_AUDIO_FILE_MAX` 512 MiB,
  `NE_AUDIO_MAX_ENTRIES` 2048; complete files plus active `.part` stay under 2 GiB and `net_room`
  keeps `NET_RESERVE_KB` (32 MiB) free. `cache_make_room` uses announced size (0 unknown) and evicts
  lowest `last_used` then `saved_seq`, protecting the playing song and live queue IDs
  (`ne_cache_protect_set`); no unprotected candidate refuses the request. The worker's
  `net_file_t.cap` is `min(512 MiB, 2 GiB - total)`, so missing/underreported sizes stop at the hard
  limit and delete their `.part`. Sequences are persistent monotonic counters, not wall clock;
  completion or playing a cached song advances them (`ne_cache_touch`).
- **Download worker**: `ne_cache_request(meta, url, type, url_size, priority)` refuses Off, kill
  switch, unmounted card, Wi-Fi/API guard failure, non-HTTPS/over-long URLs, > 512 MiB or cached ids.
  Priority 1 preempts a lower/equal running job; priority 0 prefetches behind it. The worker uses
  `net_perform` (`NET_FAIL | NET_HTTPS | NET_NODOWNGRADE`, 3 redirects, 10 s connect,
  `low_limit=1`/`low_time=60`, no total timeout, no Cookie/Referer), rejects non-media types, HTTP !=
  200, empty bodies, length mismatches and first byte `<`, `{` or `[`; bytes write `<final>.part`
  through `net_file_t`. The UI `ne_cache_step` renames (`net_sync_dir`), indexes actual size/metadata,
  or deletes and reports failure (`ne_cache_take_failed`). `ne_cache_cancel` bumps the generation,
  clears pending work/failures and unlinks running/waiting parts; late results of old generations are
  ignored and unlinked. UI state `cw`/`cs` lives in `.scratch`; the worker touches no UI/stock state.
- **Playback modes** (`patch/neplay.c`): slots add cache flags/path/loaded metadata; cached starts work
  offline (`ne_rec_size`/`ne_rec_level`, URL keep-alive skips local hits); all-cached starts need no
  Wi-Fi, uncached targets offline keep "Connect to Wi-Fi first".
  - **While Playing**: stream uncached rows immediately, cache the playing current song in background
    (priority 1); on completion its live queue row and slot switch to the local file (same-queue replays and
    jumps use it); later plays use the local file; track change cancels an unfinished download.
  - **Before Play**: rows get local cache paths; the target downloads before `prep_finish` opens the
    player ("Downloading…"), failure toasts "Try Again". Playing prefetches the next uncached queue
    row (priority 0). Hook 51 queue jumps and Hook 16 starts wait for missing local files, refreshing
    stale URLs; Hook 16 `ne_cache_before_start()` records `start_wait` and returns without the stock
    trampoline, and the UI resumes `rd_start_player()` when the file lands. Failure, 5 s no-download
    deadline or queue-position change clears the wait with "Try Again"; never remote fallback.
  - **Off**: normal lists stream remote and ignore cached files; Cached Songs still explicitly plays
    local files via `ne_play_start_cached`.
  - Stop, logout, mode/source changes, Radio start, kill switch and session deactivation cancel the
    worker and unlink `.part`; switching/killing during preparation fails it with "Try Again".
- **Cached Songs** root uses `pod_ic_songs` (last row on both roots). `NP_CACHED` lists local rows
  only (`ne_cache_rows`, max 2048), no API/spin, "No Results" when empty, Play/Shuffle and 500-row
  wrapping queues from the tapped row, cover cache when online, Back to root.
- **Isolation**: session records stay server tracks even with a cache `REC_PATH`.
  `sbs_playing_stream` is true for `ne_rec_ours`/cache paths (More sheet disables Add/Delete);
  `sbs_play_record` skips HTTP records and cache paths; `recent_note` skips both; `scrobble_started` /
  `scrobble_note` treat cache paths/NetEase records as non-local (no log, listens/Listening Stats or
  Queue History). Online NetEase scrobbles still call `ne_api_scrobble`; offline cache playback is
  silent. Dot folders are skipped by `m1_scan_dir`, so the cache never enters Songs/Albums.

## Playback

`patch/neplay.c` bridges NetEase songs to the stock player without touching stock's queue format.
A playback session is a bounded session table in `.scratch` (heap allocations freed on session
end), with stable slot ids: `NE_REC_ID_BASE = 0x60000000`, slot stride `0x100000`, rotated base
per session; up to `NE_QUEUE_MAX = 500` rows. Each slot keeps song id, title, artist, album, art
URL (up to `NE_ART`), resolved URL (`NE_URL_MAX` 512), cache path/local flags, level, type, size,
expiry and like state. `ne_rec_ours(rec)` recognizes only records whose `REC_ID` belongs to the
current active session (checked without taking the session lock while inactive).

- **Start**: `ne_play_start(rows, n, start, shuffle)` (and `ne_play_start_cached` from Cached
  Songs) rejects when the kill switch is present or the card is unmounted; an uncached target with
  no Wi-Fi keeps "Connect to Wi-Fi first" (toasting or returning `-1`), while all-cached or
  cached-target queues may start offline. It keeps at most 500 candidates starting at `start`,
  wrapping in list order, fills cache hits (local path, cached metadata) and copies row metadata;
  only uncached rows ask `ne_api_urls` in 32-id batches at the saved quality. Trial or invalid URL
  answers are excluded; if none remain, "Could not prepare stream queue" is toasted and no page
  opens. In Before Play every playable row gets its local cache path and the target waits for its
  cache download before finishing (`prep_maybe_finish`); preparation clears pending cache waits and
  cancels stale workers. When all batches are resolved it applies Play (stock mode in order) or
  Shuffle (`MODE_SHUFFLE`), sets `G_CLASS_TYPE = CLASS_ALL_SONGS`, computes the target index by
  stable `REC_ID` and calls `pod_start_player(queue, target, CLASS_ALL_SONGS)` with a deep-copied
  `stSongInfo` deque. Queue records have real `REC_TITLE`/`REC_ARTIST`/`REC_ALBUM`, a generated
  file name in `REC_NAME`, `REC_PATH` = fresh stream URL (While Playing/Off) or local cache path
  (Before Play/cached hit), `REC_ID` = stable slot id and zeroed numeric fields. If the page is left
  during preparation the pending start continues; a new generation, explicit stop, another source
  starting or the kill switch drops it (with no toast for a legitimate source change).
- **Session timer**: a 500 ms payload timer exists only while a preparation or session is active
  (`ne_play_step`). It takes `NE_KIND_URLS`/`NE_KIND_LIKE`/`NE_KIND_SCROBBLE` results (and its
  lyric step takes `NE_KIND_LYRIC`), keeps the session while any NetEase `REC_ID` remains in the
  live queue through pause/stop, and ends it (freeing slots/pending entries and stopping the
  timer) when the queue is replaced by another source, all NetEase rows disappear, Radio starts
  (`rd_running`) or the kill switch is present. `ne_play_stop` ends it explicitly.
- **URL keep-alive**: when a future slot's URL is older than `min(expi_sec * 500 ms, 600000 ms)`
  (the half-life, capped at 10 minutes), the timer requests up to 32 ids (nearest to the play
  position first) via `ne_api_urls`, at most one request in flight and no more often than 1.5 s;
  failed/429 responses back off 3, 8, 20 or 60 s, and 301 stops refreshes and asks to sign in
  again. Each tick applies at most `NE_APPLY_MAX = 4` pending URL replacements: the slot is
  looked up by `REC_ID`, its live queue index is checked, and `pod_queue_replace_path` swaps the
  path in the stock record (cancelling preload when it changes the `pos + 1` row). Records that
  disappeared, the playing row, and a superseded generation are ignored. A missing/trial refresh
  removes the row through `pod_queue_remove_netease`; the refreshed URL is used for the next
  track, and stock gapless preload is not preserved when the old URL is replaced.
- **Hook 51** (`ne_start_playqueue`, stock `start_playqueue` `0x4e4c00`; `tools/pod_pins.py`
  `START_PLAYQUEUE`, prologue `(0x3c1c0052, 0x279c3950, 0x0399e021)`; trampoline in
  `tools/pod.py` `stock_start_playqueue_trampoline`; pinned at `START_PLAYQUEUE + 12`): if the
  kill switch is present, the index is invalid, the row is not a NetEase slot, or its URL is fresh
  (and, in Before Play, its local cache file exists), the trampoline runs stock `start_playqueue`
  unchanged. For a stale/DIRTY row or a missing Before Play cache file it records `(hook_gen,
  expected REC_ID, deadline 5 s)`, forces refresh/download and returns `1` without blocking. The UI
  timer later checks the live queue for that `REC_ID`: a fresh URL (or existing local cache file)
  calls the trampoline with its current index and notifies the Queue page
  (`queuepage_netease_jump_complete`); a Before Play download failure or expiry clears the wait and
  toasts "Try Again". Radio start, source change and cancel/stop clear the wait. Hook 51 takes only
  reads and the session lock; it never calls UI.
- **Hook 16** (`rd_start_player`, stock `mclStartPlayer` `START_PLAYER`, pinned in `tools/pod.py`):
  after the radio/output checks it calls `ne_cache_before_start()`. For a record in the current
  NetEase session whose Before Play local cache file is missing, that records the pending start and
  returns `1` (hook returns 0, no trampoline); a later UI tick requests the download and calls the
  hook again when the file exists, which resumes stock `start_player` through the trampoline. Other
  records fall through to stock unchanged. Failure/timeout/queue position change clears the wait
  with "Try Again" (see Offline cache).
- **Scrobble**: while the player status is playing, the UI timer accumulates continuous play
  seconds for the current NetEase song; after 30 s it requests `ne_api_scrobble(song_id, gen)`
  (two `/api/feedback/weblog` posts: startplay and play), at most once per play and no sooner
  than 10 s after the previous report; pausing or switching resets the timer. The request is
  silent on failure, keeps no local listening history or Queue History and contains no URL or
  cookie. `scrobble.c`'s own local logic sees the session record as non-local (`sc.local = 0`):
  its log line contains only the record's `REC_TITLE` / `REC_ARTIST` / `REC_ALBUM` (no URL or
  `MUSIC_U`) and it writes no local listens file or Queue History (the same HTTP check in
  `sbs_play_record` stops the recent-play database writer for stream paths).
- **Likes**: `ne_like_toggle` toggles a playback slot or browse row optimistically and queues
  `/api/radio/like` with `like=true|false`; a failed result rolls that state back and toasts
  "Try Again". Playback-slot and browse pending tables are separate (a browse rollback survives a
  playback session end); `ne_rec_liked` reads the slot or browse table, up to 8 pending entries
  and 8 browse entries. Browse liked state and pending entries are scoped to the current auth
  generation and cleared on logout/login. While offline/blocked or with no slot it refuses.

## Lyrics

`patch/nelyric.c` adds line-synced lyrics from the same NetEase API worker. The session's 500 ms
`ne_play_step` timer calls `ne_lyric_step` for the playing NetEase record's song id. A cache hit at
`/mnt/mmc/.m1plus/ne-lyrics/<fnv1a32>.lrc` (reached by hook 49 in `patch/lyrics.c`, on the UI
thread) needs no request. Otherwise `ne_api_lyric` queues one `NE_KIND_LYRIC` job, at most one in
flight per song; the worker requests `/api/song/lyric`, decodes `lrc.lyric` to UTF-8 with line
feeds kept, rejects whitespace-only/missing lyric text as `NE_NOLYRICS`, caps text at 65,532 bytes
before the 3-byte UTF-8 BOM (the stock local reader's 64 KiB limit) and writes the cache file
atomically through `m1_card_write` while the card is mounted. `ne_lyric_trim` keeps the cache under
2048 files (same as `NE_AUDIO_MAX_ENTRIES`) and 128 MiB by deleting the oldest half, looping over larger directories, using nanosecond
mtimes and never deleting the file just written (`ne_lyric_trim_keep`). The cache directory requires
the card; without one `ne_lyric_step` schedules a retry without queueing a job and no cache is
served.

- **States and retries**: `NE_NOLYRICS` and `NE_AUTH`/`NE_BLOCKED` mark the song done for that play
  (no cache, no retry until the track changes, stock's "No lyrics" message stays); network, guard,
  certificate and cache-write errors retry after 5 s, 15 s, then 60 s while the Wi-Fi/clock/CA
  guard allows. Results carry the generation and song id on success and errors, so a late error or
  result for another track is ignored; a late success for the still-playing song reloads from its
  cache.
- **Reading and reload**: hook 49 serves the cache path to stock's existing local `.lrc` reader for
  a NetEase session record (without the embedded-tag or online-art path; the kill switch keeps
  stock's answer), so the existing [lyrics page](lyrics.md) handles highlighting, scrolling, seek,
  full-screen and plain fallback. When a fetched result lands for the still-playing song,
  `ne_lyric_step` does the same reload as stock after a downloaded lyric: `mclLoadExLyric()`,
  `force_refreshflag = 1`, then `ly_reload()`.
- **Scope**: only the line-synced `lrc.lyric` is used; NetEase's translation (`tlyric`) and
  word-level lyrics are ignored. The lyric cache holds text only, contains no cookie or stream URL,
  and is never a local library `REC_PATH`.

## Shared playback UI and isolation

NetEase queue records have positive `REC_ID`s (unlike Subsonic's negative queue-map ids), so
every shared surface explicitly recognizes `ne_rec_ours` before the Subsonic/local paths:

- **libsrc**: `ls_rec_server` is true for NetEase and Subsonic; `ls_rec_cover` serves a NetEase
  record from `ne_rec_cover` as `file://<path>` with `*server = 1` (never the Subsonic or album
  cache path). Mini bar, lock screen, Vinyl and Control Center use `ls_rec_cover`.
- **Now Playing**: `np_cover_file` prefers `ne_now_cover` (backed by `ne_rec_cover`) and returns
  NULL while no NetEase cover is cached instead of falling back to stock `/tmp/coverpic.jpg`;
  `np_server_art` decodes the NetEase cover into its 264 px bitmap, and `np_on_art_paint` draws it
  for positive NetEase ids; `np_prefetch` asks `ne_rec_cover` for the next NetEase track once.
  `np_is_server` remains Subsonic-only; `np_is_ne` identifies NetEase. The favourite button's
  style follows `ne_rec_liked`; `np_on_fav` calls `ne_like_toggle` for a NetEase record and
  returns `RET_STOP`, so stock `checkFavExist` / `addMyFav` / `deleteMusicFromFav` and
  `ls_favorite` never run. The info page's File Size row uses `ne_rec_size` (`N.NN MB` or
  "Unknown"); Location shows `NetEase Cloud Music (<short song id>)` and, when the URL result
  carried a level, `NetEase Cloud Music (<short song id>, <returned level label>)` via
  `ne_rec_level` (no URL or token).
- **Big cover**: `bc_server` includes NetEase; `bc_server_art` uses `ne_rec_cover` (no worker
  job, no Subsonic/local fallback) and waits for a pending file.
- **Queue page**: `qp_srv` includes NetEase; NetEase tiles/header use `ne_rec_thumb` and the
  library album cache is never consulted; History/Queue editing star rules treat NetEase as a
  server track.
- **Control Center**: `cc2_server` includes NetEase, hiding the star and preventing `checkFavExist`
  / myfav writes (`cc2_on_fav` returns early).
- **More sheet**: `pm.srv` is set for NetEase, disabling **Find Cover & Lyrics**; Add to playlist
  and Delete are refused by `sbs_playing_stream` for any NetEase session record or cache-owned
  path (also what protects streams), so no stream or cached record is copied or deleted as a local
  file.
- **Find Cover & Lyrics / Online Art**: `onlineart.c` refuses NetEase records and any `http(s)`
  path (`ne_rec_ours` / `sbn_http_url`), because there is no local album key or folder to write
  beside.
- **Play history**: hook 28 (`sbs_play_record`) returns `0` without writing for an `http(s)`
  stream track, a NetEase session record or a cache path, so stream addresses and cached NetEase
  tracks never enter `recentplay` or `oftenplay`; `recent_note` and `scrobble.c` apply the same
  exclusion to the Home shelf, local scrobble log, listens and Queue History.

## Limits and known limitations

- Lists: at most 1000 rows / tracks per list (`NE_ROWS_MAX`), with truncation; the five paged
  scopes fetch 50-row pages (30 for discover podcasts) on scroll, cumulative rows stop at 1000,
  and playlist detail resolves missing song metadata in 32-id batches using `/api/v3/song/detail`;
  chart lists are non-paged (one `/api/toplist` request per entry); the UI shows the first 1000
  tracks and the caption when truncated.
- Queue: at most 500 NetEase tracks per start (`NE_QUEUE_MAX`); URL/response limits are 512 bytes
  per URL, 2 MiB JSON, 32 ids per batch, 512 KiB / 2 MiB covers, 8 queued covers, 32 MiB cover
  cache, and at most 2048 lyric files / 128 MiB lyric cache. The page stack is 8 frames deep.
- Offline cache: at most 2 GiB complete audio plus the active `.part`, 512 MiB per file, 2048
  entries and 2 MiB index; one serial download worker (no parallel downloads, no resume/range, no
  total timeout) and a 60 s low-speed stall rule; the card keeps 32 MiB free. Cache files are not
  scanned into the local library and are not removed by Sign Out.
- Only NetEase's plain HTTPS form POST endpoints are used; no WeAPI/EAPI encryption, or account
  switching beyond Sign Out / Import Cookie is implemented. The quality picker is a request
  preference: the server may return a lower or different level, shown on the Info page from the
  returned URL item.
- Stream URLs expire; URL refresh runs on the session's 500 ms timer while a preparation/session
  is active (the open page timer also calls `ne_play_step`). A stale row tapped in the queue can
  wait up to 5 s for a fresh URL and then toasts "Try Again"; a URL that expires during playback
  is not resumed from an old link. Stock gapless preload is cancelled when the next URL is
  replaced.
- NetEase playback and cached local NetEase files are not written to the local library, Favorites,
  Recently Played, recentplay/oftenplay, Queue History or listening history. Verified behavior is
  in the Unicorn payload harness with scripted servers, not proof of real-device timing, audio
  continuity, long-duration URL keep-alive or download throughput.
- `netease-cookie` and the cookie import file are plain text on the card and readable by anyone
  with the card; the import file is removed only after a verified import. Signing out deletes the
  saved cookie file but cannot erase data already logged by the network path; cached audio remains
  until evicted or removed from the card.

## Possible improvements

- Show the returned level on the Settings page and queue rows.
- Keep a small verified compatibility table for NetEase response code changes and make the
  quality fallback visible in the picker.
- Add a hardware check list for long playback, URL rotation, download throughput and Bluetooth
  output timing; consider a manual cache size/clear row.
- NetEase lyrics are line-synced only (no translation or word-by-word highlighting) and need the
  card for their cache; the cached-audio worker is serial and has no resume, and the stream record
  is not queued for stock gapless preload; source-queue handling is bounded by the 500-slot session
  window.

**Known gaps:** the offline cache's real-device timing and storage-card behavior are verified only
with mocked stock calls in Unicorn; cache eviction is automatic (no manual clear/size setting), and
`.part` data is not resumed across a restart.
