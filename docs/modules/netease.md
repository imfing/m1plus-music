# NetEase Cloud Music

**Sources:** `patch/necode.c` / `necode.h` (QR encoder), `patch/neparse.c` / `neparse.h` (JSON, rows, artist/hot-song/album scopes and cookie helpers), `patch/neapi.c` / `neapi.h` (worker, session and artist list/albums forms), `patch/nequal.c` / `nequal.h` (quality), `patch/nelogin.c` / `nelogin.h` (sign-in/account page), `patch/nepage.c` / `nepage.h` (browse root, artist filters/levels and row sheet), `patch/necover.c` / `necover.h` (cover cache), `patch/neaudio.c` / `neaudio.h` (offline audio cache, index, eviction and download worker), `patch/neplay.c` / `neplay.h` (playback bridge, cache modes, URL keep-alive, Hook 51/16, likes and scrobble calls), `patch/nelyric.c` / `nelyric.h` (synced lyric fetch and cache); shared-UI branches in `patch/m1plus.c`, `patch/libsrc.c`, `patch/nowplaying.c`, `patch/bigcover.c`, `patch/queuepage.c`, `patch/pulldown.c`, `patch/playmore.c`, `patch/onlineart.c`, `patch/lyrics.c`, `patch/radio.c`, `patch/recent.c`, `patch/sbsrc.c`, `patch/scrobble.c`, `patch/setfiles.c`; registries and generated assets in `tools/pod_pages.py`, `tools/pod_ui.py`, `tools/pod_i18n.py`, `tools/pod.py`, `tools/pod_pins.py`, `tools/necode.py`; preview `tools/preview/preview_netease.py`.

NetEase Cloud Music streams directly from `https://interface.music.163.com` over Wi-Fi (no NAS
or computer proxy). The entry is **Extras → NetEase Cloud Music** (`ACT_NEMUSIC`, window
`m1plus_nemusic`). It is not a local or Subsonic library source: its rows and queue records are
separate, and cached audio stays under `.m1plus/ne-audio/`. Synced line lyrics are cached under
`ne-lyrics/` and audio follows the offline cache modes below. Custom windows: `ui/m1plus_nemusic.bin`
and `ui/m1plus_nelogin.bin`; Settings/Audio Quality/Cache are cards pages `m1plus_neset`,
`m1plus_netquality`, `m1plus_necache`.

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

`patch/nelogin.c` owns `m1plus_nelogin` (also **Account** in the root "..." popup): black page,
Sign In navbar, white 288 px rounded card at (16, 54) (`NEQR_CARD`, radius 18) with a 270 x 270
QR view at (9, 9): 6 px modules, 37 modules and a 4-module (24 px) quiet zone, painted by
`patch/necode.c` (QR Model 2, version 5, level L, byte mode, up to 106 bytes;
`text = https://music.163.com/login?codekey=<key>`), dark runs merged into rectangles.

- With no saved `MUSIC_U`, opening starts `/api/login/qrcode/unikey` (form `type=3`) in
  `KEY_LOADING` ("Loading…"). A guard failure (no Wi-Fi, unset clock, missing CA bundle) shows the
  reason with retry/import and starts no request.
- `SHOW_QR` paints the card and "Scan with NetEase Cloud Music". A poll
  (`/api/login/qrcode/client/login`, form `key=<unikey>&type=3`) runs at most every 2 s, one at a
  time while the worker is idle: `801` stays, `802` enters `SCANNED` ("Scanned, confirm on
  phone"), `800` and a 180 s local timeout enter `EXPIRED` and clear the code; `-462`, `8821`
  and `8810` enter `BLOCKED` with the verification message. A new key flow or expiry invalidates
  the old poll generation, so a late `803` cannot save cookies or bump auth.
- `803` needs a non-empty `MUSIC_U` before merging whitelisted cookies (`MUSIC_U`, `__csrf`,
  `MUSIC_A`, `MUSIC_A_T`, `MUSIC_R_T`, `MUSIC_R_U`, `MUSIC_SNS`, `NMTID`) and verifying the
  account; auth generation increments and the session is written atomically to
  `/mnt/mmc/.m1plus/netease-cookie` (at most 2048 bytes, only with a mounted card). The new jar
  and generation commit only after that write succeeds (failure keeps the old session); a new
  `MUSIC_U` otherwise saves immediately, other refreshes at most once per 60 s.
- **Import Cookie** reads `/mnt/mmc/.m1plus/netease-cookie-import.txt` (at most 16 KiB,
  `Cookie:` prefix and `;` pairs accepted), extracts only the keys above, verifies through
  `/api/nuser/account/get`, and replaces the session and deletes the file only on success; a
  rejected, unreadable or oversized file is kept and the page shows "Import failed" (or the
  guard/blocked reason).
- With a session the page shows the account view: nickname, VIP member / Standard and **Sign
  Out**. Sign Out asks (`Sign out of NetEase Cloud Music?`); Yes calls `/api/logout`, stops
  NetEase playback when it is the active source, deletes `netease-cookie` and its `.tmp`, resets
  the jar to fresh device cookies and increments auth. **Refresh QR Code** / **Scan Again**
  returns to a fresh key flow; import and retry stay available on errors.
- The jar includes generated base device cookies (random `_ntes_nuid`, `deviceId`, `WNMCID`,
  `_ntes_nnid`, `NMTID` and fixed client cookies), created once from `/dev/urandom` when no jar
  exists and kept in `netease-cookie`. `netease-cookie`, the import file and `.m1plus/ne-art/`
  hold private data or fetched media and are plain text; logs and toasts never print cookies or
  signed stream URLs.

## API worker

`patch/neapi.c` runs one detached serial worker on demand: an 8-slot job queue, an 8-slot result
queue and one request at a time. Only the worker calls `net_perform`, libcurl and
`pcjson`/`neparse`; the UI takes results with `ne_api_take` (page commands) or
`ne_api_take_kind` (a kind), so playback and pages cannot consume each other's results. Requests
are HTTPS POSTs with the iPhone user agent, `Referer: https://music.163.com`,
`NET_FAIL | NET_HTTPS | NET_NODOWNGRADE | NET_NOFOLLOW`, 10 s connect / 25 s total, response cap
`NE_JSON_MAX` (2 MiB), base `https://interface.music.163.com`, `NE_BATCH` 32 ids per
detail/URL/scrobble batch; `NET_NOFOLLOW` makes redirects errors and never forwards cookies to a
new host.

They use form fields (`post`/`post_len` in `net_req_t`; no multipart) and the jar cookie header
plus `os=pc; appver=3.1.17.204416`. Key/poll use a jar with saved login cookies stripped (device
cookies stay); logout identifies the session before clearing the jar. Endpoints and parameters:

| Purpose | Endpoint | Form / answer |
|---|---|---|
| QR key | `/api/login/qrcode/unikey` | `type=3`; `unikey` |
| QR poll | `/api/login/qrcode/client/login` | `key=<unikey>&type=3`; `code` 800/801/802/803, cookies on 803 |
| Account / verify | `/api/nuser/account/get` | no fields; `profile.userId`, `nickname`, `vipType`, `account.id` |
| Logout | `/api/logout` | no fields |
| Personalized playlists | `/api/personalized/playlist` | `limit=30&total=true&n=1000` |
| Daily recommendations | `/api/v3/discovery/recommend/songs` | no fields |
| Charts | `/api/toplist` | no fields; `list[]` (`id`, `name`, `updateFrequency`, `coverImgUrl`); `artistToplist` ignored |
| Artist list | `/api/v1/artist/list` | `type=<type>&area=<area>&initial=<initial>&limit=30&offset=<offset>` (paged); `initial` `-1` Popular, `65..90` A–Z, `0` #; `artists[]` (`id`, `name`, `alias[]`, `img1v1Url` / `picUrl`), `more` |
| Artist hot songs | `/api/artist/<enc id>` | no fields; `hotSongs[]` (song rows; non-paged) |
| Artist albums | `/api/artist/albums/<enc id>` | `limit=30&offset=<offset>` (paged); `hotAlbums[]` (album rows, `publishTime` year) |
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
`NE_ART` 256, `NE_URL_MAX` 512), at most `NE_ROWS_MAX` 1000 rows per list, and sets `truncated`
when more rows exist or `trackCount > 1000`. Chart rows map `/api/toplist` `list[]` to playlist
rows; missing `id`/`name` skips the chart, an invalid or too-long `coverImgUrl` leaves art empty,
and `artistToplist` is ignored. Artist rows (`NE_ROW_ARTIST`) join `alias[]` with `", "` (bounded
`NE_SUB`), take `img1v1Url` then `picUrl`, upgrade `http://` covers to `https://` and skip
malformed/no-id entries; artist `hotSongs` reuse the song parser (non-paged), `hotAlbums` the
album parser with 4-digit UTC year from `publishTime` (empty if missing/malformed or outside
1000..2999). Paged scopes are user playlists, subscribed albums/podcasts, discover podcasts,
podcast programs and artist list/albums (30 rows for discover podcasts and artist list/albums;
others 50). Recently Played is deduplicated by id in first-seen order.
Playlist rows carry grouping bits (`NE_ROW_LIKED`, `NE_ROW_OWNED`, `NE_ROW_SUBSCRIBED`);
`specialType == 5` (liked) is placed first in Created Playlists; Created keeps owned rows and
Subscribed keeps subscribed rows not owned by the account (using the account uid when present).
URL answers keep only `http(s)` URLs without `|` or `}` under 512 bytes with any present item code
200; trial items are marked and filtered at playback. Results are claimed by kind and request
generation; a full ring evicts the oldest and stale page/login results drop on navigation/close
or generation replacement. `ne_auth_gen` increments on login/import/logout; `ne_api_cancel_all`
drops queued jobs and pending results. Errors map to `NE_NOWIFI`, `NE_NOCLOCK`, `NE_NOCERT`,
`NE_CERT`, `NE_AUTH`, `NE_BLOCKED` (301/account mismatch and `-462`/`8821`/`8810`) or `NE_ERR`;
a guard failure opening the logged account view shows that reason instead of leaving it blank.

## Browsing (`m1plus_nemusic`)

`patch/nepage.c` paints one content view in `EVT_AFTER_PAINT`; a 250 ms timer clears expired
lists, takes only its API kinds and repaints. The navbar has Back, the small title, the "..."
capsule (`btn_more`) and Now Playing; large/small titles use `m1_fit` to cut translated titles to
296/156 px with an ellipsis. The 8-frame level stack holds `kind`, title, id, scroll, generation and artist
`area`/`type`/`initial`. Opening a row pushes a frame; **Back** closes an open sheet/popup
first, otherwise pops a frame, restores scroll (and artist filters) and reloads the level,
closing at the root. Menu rows use the 24 px icon at x 16 and text x 56 with hairline and chevron;
cover rows (charts, artists/albums, playlists, podcasts, tracks) use a 40 px tile at x 8 and
text x 56. Track rows use 20 px white title / 18 px grey sub at `LIST_TITLE_Y` / `LIST_SUB_Y`, a
64 px pitch, `VIP`/`TRIAL` badges and the `...` rowmenu zone opening **Play Now** / **Like** or
**Unlike**. Play/Shuffle, scan/import and hidden controls use the shared asset rules (hidden and
insensitive together).

- **Logged-out root**: large title, "Sign in to NetEase Cloud Music", **Scan with NetEase Cloud
  Music** and **Import Cookie** pills (both open sign-in) and **Cached Songs**; no account
  request. The root "..." popup offers Scan and **Settings**.
- **Logged-in root**: large title, the account line (nickname clipped to 190 px, VIP member or
  Standard right-aligned) and six rows: **Recommendations**, **Charts**, **Artists**, **Podcasts**,
  **My Music**, **Cached Songs**. The popup offers **Account** (sign-in), **Refresh Data**
  (reloads account and root) and **Settings**. The account is requested once per page/session
  change ("Loading…" while pending); login/logout resets to the root.
- **Settings** (`m1plus_neset`): the popup's **Settings** row opens this cards page in both
  states; **Audio Quality** and **Cache** open their pickers, with the note "Caches played songs
  on the card, up to 2 GB.".
- **Cached Songs** (`NP_CACHED`): local rows sorted by `last_used`, no API/spin, cached-cover
  tiles; Play/Shuffle and shared sheet (see Offline cache).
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
- **Artists** (`NP_ARTISTS`): three non-sticky filter rows: row 0 area All `-1`, Chinese `7`,
  Western `96`, Japanese `8`, Korean `16`, Other `0`; row 1 type All `-1`, Male `1`, Female `2`,
  Group `3`; row 2 initial `Popular` `-1` (default), `A`–`Z` `65..90`, `#` `0`. Chips: 16 px
  text, 26 px height, 28 px pitch, 2 px gaps, x 5..315. Area/type labels use 4 px minimum
  padding, wrap when needed, and stretch each multi-chip line to fill the width (singletons
  stay compact; some area rows wrap to two lines); initials use 12 px padding with compact
  left-aligned wrapping. Selected chips paint a #2C2C2E pill (white `label_chip_on`), others
  #AAAAAA (`label_chip_off`), both 16 px; `label_badge` stays 12 px for VIP/TRIAL badges
  without mutating paint styles. Artist rows start at
  `54 + (area_rows + type_rows + initial_rows) * 28 + 2`: 52 px single-line rows, 40 px square
  avatar at x 8 (cover cache/placeholder), name x 56, chevron/hairline; loading, "No Results",
  error, retry footer, scroll and paging use that top. Paging is `limit=30` with `initial`,
  cumulative rows capped at 1000. A filter tap resets offset 0, clears rows, drops the old
  generation and keeps the other two filters; reselecting the same value is a no-op. Back
  restores all three filters. An artist opens static L1 (`NP_ART_L1`) titled with its name and
  rows **Hot Songs** (`pod_ic_songs`) and **Albums** (`pod_ic_albums`).
- **Artist pages**: **Hot Songs** (`NP_ARTIST_SONGS`) is a non-paged track list from
  `/api/artist/<id>` with Play/Shuffle pills, VIP/TRIAL badges, row sheet, likes and
  `ne_play_start`. **Albums** (`NP_ARTIST_ALBUMS`) is a paged `limit=30` two-line 64 px list of
  40 px covers with album name and release year (blank when absent); tapping an album opens
  `NP_ALBUM_TRACKS`. Invalid filter codes are refused by `ne_api_artists`; song/album paths
  URL-encode the id.
- **Lists** (API levels): the list is requested on load; while waiting `label_status` shows
  "Loading…" and spinner `ne_spin`; an empty track/API list shows "No Results", failure shows the
  mapped reason (guard/CA/auth/blocked or "Can't connect"). Tapping the status line retries. A
  playlist > 1000 tracks (or list cut to `NE_ROWS_MAX`) shows **Showing first 1000 tracks**; a
  chart list cut shows **Showing first 1000 charts** (Official Charts keeps its four rows without
  caption). Track lists show Play/Shuffle pills (calling `ne_play_start` at the selected row or
  shuffle); a row tap starts from it in order. Failed/pending results are ignored after Back/close
  or when their generation is replaced. Paged scopes (user playlists, subscribed albums/podcasts,
  discover podcasts, podcast programs, artist list, artist albums) fetch `limit/offset` pages (50
  rows; 30 for discover podcasts, artist list, artist albums); the timer requests the next page
  within 160 px of the content end or when content is shorter than a screen, one request at a
  time. Rows append without clearing loaded rows or scroll, duplicate ids are skipped, filtered
  Created/Subscribed pages auto-advance on empty pages, and the footer paints `Loading…` or the
  mapped error; tapping it retries the same offset. `hasMore`/`more` or a short page ends paging;
  cumulative rows stop at 1000. Chart lists and artist hot songs are fetched once, non-paged, no
  footer; `np_load`, Back and level changes reload from offset 0 and restore saved scroll,
  clamped to loaded rows when catch-up fails or ends short.
- **Cover files**: row art (`https://...`) is fetched through `necover.c` and decoded into the
  row tile with a placeholder until it lands; menu rows show a bundled `pod_ic_*` icon.
- **Row menu / popup**: `rowmenu_bind_album` / `rowmenu_bind_popup` build the sheet and account
  popup. The track sheet's **Play Now** calls `ne_play_start` for that row; **Like/Unlike**
  optimistically toggles `ne_like_toggle` for a browse row using temporary `REC_ID =
  NE_LIKE_REC_ID` (`0x7e000000`) with the song id in `REC_NAME`; the pending table keeps up to 8
  browses and rolls back with a "Try Again" toast on failure. The sheet label is drawn
  from `ne_rec_liked`; the first successful toggle is reflected after the page timer runs.

## Covers

`patch/necover.c` stores general covers as `/mnt/mmc/.m1plus/ne-art/<fnv1a32>-250.jpg` or
`-500.jpg`. `ne_cover_get(url, big, path, cap)` returns `1` cached (writing path), `0` queued,
`-1` invalid/non-HTTPS or 60 s backoff after failure. URLs fetch over HTTPS (`NET_NODOWNGRADE`,
no Cookie/Referer) with `param=250y250`/`500y500` (`?` or `&`); one detached serial worker queues
8 covers, caps 512 KiB/2 MiB, rejects `text/html`, writes atomically (`m1_card_write`). A mounted
card trims it to 32 MiB (oldest first); `ne_cover_get` needs the card.
`ne_rec_cover`/`ne_rec_thumb` map slot art to big/small files; cached slots use the cached cover,
others `ne_cover_get`.
Cached song covers use `/mnt/mmc/.m1plus/ne-cache-art/<fnv1a32(url)>.jpg`: one 500 px file per
cached song art URL, shared by entries with that URL, via the same worker (cached-target flag,
separate backoff, 2 MiB cap, no `ne-art` trim). `ne_cached_cover_get(url, path, cap)` mirrors
`ne_cover_get`; `ne_cached_cover_remove(url)` deletes one file and
`ne_cached_cover_prune(urls, n)` drops unreferenced `.jpg`/`.jpg.tmp` at load.

## Offline cache

`patch/neaudio.c` owns the card audio cache, atomic text index, LRU eviction and one detached
serial HTTPS download worker. `ne_cache_mode()`, `ne_cache_set(mode)` and `ne_cache_mode_key(mode)`
back NetEase Settings > **Cache** (`ACT_NECACHE`) and its check picker `m1plus_necache`
(`ACT_NECACHESET`: While Playing default `1`, Before Play `2`, Off `0`). `/mnt/data/m1plus/netease-cache`
holds one digit (Settings Files; missing/invalid reads While Playing). Mode changes save, cancel an
unfinished download and keep existing files.

- **Files and index**: `/mnt/mmc/.m1plus/ne-audio/<song_id>.<ext>` (safe ASCII id, lowercased type
  sanitized 1..7 chars or `mp3`; `ne_cache_path_for`, `ne_cache_path_ours`). `index` is rewritten
  atomically via `m1_card_write`: header `M1NA1 <next_seq>` then tab-separated `last_used`,
  `saved_seq`, `size`, `duration_ms`, `song_id`, `title`, `sub`, `album`, `art`, `level`, `type`
  (max 2048 entries / 2 MiB). Malformed lines/duplicates are skipped, missing files dropped, bad
  header or oversized index reads empty; load removes `.part`, orphan audio and unreferenced
  cached covers/temp; a failed index rewrite deletes the new file. `ne_cache_lookup`,
  `ne_cache_touch`, `ne_cache_rows`, `ne_cache_remove` and `ne_cache_total` expose the manifest on
  the UI thread; an unmounted card reads empty and deletes nothing.
- **Capacity and eviction**: `NE_AUDIO_MAX` 2 GiB, `NE_AUDIO_FILE_MAX` 512 MiB,
  `NE_AUDIO_MAX_ENTRIES` 2048; complete files plus active `.part` stay under 2 GiB and `net_room`
  keeps `NET_RESERVE_KB` (32 MiB) free. `cache_make_room` uses announced size (0 unknown) and evicts
  lowest `last_used` then `saved_seq`, protecting the playing song and live queue ids
  (`ne_cache_protect_set`); no unprotected candidate refuses the request. The worker's
  `net_file_t.cap` is `min(512 MiB, 2 GiB - total)`, so missing/underreported sizes stop at the
  hard limit and delete their `.part`. Sequences are persistent monotonic counters, not wall
  clock; completion or playing a cached song advances them (`ne_cache_touch`).
- **Download worker**: `ne_cache_request(meta, url, type, url_size, priority)` refuses Off, kill
  switch, unmounted card, Wi-Fi/API guard failure, non-http(s)/over-long URLs, > 512 MiB or cached
  ids; plain HTTP upgrades to HTTPS. Priority 1 preempts a lower/equal job, priority 0
  prefetches behind it. It uses `net_perform` (`NET_FAIL | NET_HTTPS | NET_NODOWNGRADE`, 3
  redirects, 10 s connect, `low_limit=1`/`low_time=60`, no total timeout, no Cookie/Referer),
  rejects non-media types, HTTP != 200, empty bodies, length mismatches and first byte `<`, `{` or
  `[`; bytes write `<final>.part` through `net_file_t`. `ne_cache_step` renames (`net_sync_dir`),
  indexes actual size/metadata or deletes and reports failure (`ne_cache_take_failed`).
  `ne_cache_cancel` bumps the generation, clears pending work/failures and unlinks running/waiting
  parts; late old-generation results are ignored and unlinked. A save requests the entry's cached
  cover (`ne_cached_cover_get`); bad/empty/non-HTTPS art does not block it. Drop, removal,
  eviction or missing-audio cleanup calls `ne_cached_cover_remove` unless another entry shares that
  `art`. UI state `cw`/`cs` lives in `.scratch`; the worker touches no UI/stock state.
- **Playback modes** (`patch/neplay.c`): slots add cache flags/path/loaded metadata; cached starts work
  offline (`ne_rec_size`/`ne_rec_level`, URL keep-alive skips local hits); all-cached starts need no
  Wi-Fi, uncached targets offline keep "Connect to Wi-Fi first".
  - **While Playing**: stream uncached rows immediately, cache the playing current song in background
    (priority 1); on completion its live queue row and slot switch to the local file (same-queue replays and
    jumps use it); later plays use the local file; track change cancels an unfinished download.
  - **Before Play**: rows get local cache paths; the target downloads before `prep_finish` opens the
    player ("Downloading…"), failure toasts "Try Again". Playing prefetches the next uncached queue
    row (priority 0). Hook 51 jumps and Hook 16 starts wait for missing files, refreshing stale URLs
    (see Playback); failure, 5 s deadline or position change clears the wait with "Try Again"; never
    remote fallback.
  - **Off**: normal lists stream remote and ignore cached files; Cached Songs still explicitly plays
    local files via `ne_play_start_cached`.
  - Stop, logout, mode/source changes, Radio start, kill switch and session deactivation cancel the
    worker and unlink `.part`; switching/killing during preparation fails it with "Try Again".
- **Cached Songs** root uses `pod_ic_songs` (last row on both roots). `NP_CACHED` lists local rows
  only (`ne_cache_rows`, max 2048), no API/spin, "No Results" when empty, Play/Shuffle and 500-row
  wrapping queues from the tapped row, cached cover tiles (queued online, offline file/placeholder),
  Back to root.
- **Isolation**: session records stay server tracks even with a cache `REC_PATH`.
  `sbs_playing_stream` is true for `ne_rec_ours`/cache paths (More sheet disables Add/Delete);
  `sbs_play_record` skips HTTP records and cache paths; `recent_note` skips both; `scrobble_started`/
  `scrobble_note` treat cache paths/NetEase records as non-local (no log, listens or Queue
  History). Online NetEase scrobbles still call `ne_api_scrobble`; offline cache playback is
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
  Songs) rejects with the kill switch present or the card unmounted; an uncached target with no
  Wi-Fi keeps "Connect to Wi-Fi first" (toast or `-1`), while all-cached or cached-target queues
  may start offline. It keeps at most 500 candidates starting at `start`, wrapping in order, fills
  cache hits (local path, cached metadata) and copies row metadata; only uncached rows ask
  `ne_api_urls` in 32-id batches at the saved quality. Trial/invalid URL answers are excluded; if
  none remain, "Could not prepare stream queue" is toasted and no page opens. In Before Play every
  playable row gets its local cache path and the target waits for the download before finishing
  (`prep_maybe_finish`); preparation clears pending cache waits and cancels stale workers. When all
  batches resolve it applies Play (stock mode in order) or Shuffle (`MODE_SHUFFLE`), sets
  `G_CLASS_TYPE = CLASS_ALL_SONGS`, computes the target index by stable `REC_ID` and calls
  `pod_start_player(queue, target, CLASS_ALL_SONGS)` with a deep-copied `stSongInfo` deque. Queue
  records have real `REC_TITLE`/`REC_ARTIST`/`REC_ALBUM`, a generated `REC_NAME`, `REC_PATH` = fresh
  stream URL (While Playing/Off) or local cache path (Before Play/cached hit), `REC_ID` = stable
  slot id and zeroed numeric fields. Leaving the page during preparation lets the pending start
  continue; a new generation, explicit stop, another source starting or the kill switch drops it
  (no toast for a legitimate source change).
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
- **Hook 51** (`ne_start_playqueue`, stock `start_playqueue` `0x4e4c00`; pinned in
  `tools/pod_pins.py` `START_PLAYQUEUE` / prologue `(0x3c1c0052, 0x279c3950, 0x0399e021)`;
  trampoline `tools/pod.py` `stock_start_playqueue_trampoline` at `START_PLAYQUEUE + 12`): with
  kill switch, invalid index, non-NetEase row or fresh URL (and existing Before Play cache file)
  the trampoline runs stock unchanged. For a stale/DIRTY row or missing Before Play file it
  records `(hook_gen, expected REC_ID, deadline 5 s)`, forces refresh/download and returns `1`
  without blocking; the UI timer later finds that `REC_ID` in the live queue, calls the
  trampoline with its current index and notifies the Queue page
  (`queuepage_netease_jump_complete`) when fresh/local. Before Play failure or expiry clears the
  wait and toasts "Try Again"; Radio start, source change and cancel/stop clear it. Hook 51 only
  reads and takes the session lock; it never calls UI.
- **Hook 16** (`rd_start_player`, stock `mclStartPlayer` `START_PLAYER`, pinned in
  `tools/pod.py`): after radio/output checks it calls `ne_cache_before_start()`; for a current
  NetEase session before its Before Play file exists it records the pending start and returns
  `1` (hook returns 0, no trampoline). A later UI tick downloads and calls the hook again when
  the file exists to resume stock `start_player`; failures/timeout/position change clear the wait
  with "Try Again" (Offline cache).
- **Scrobble**: while playing, the UI timer accumulates continuous play seconds for the current
  NetEase song; after 30 s it requests `ne_api_scrobble(song_id, gen)` (two
  `/api/feedback/weblog` posts: startplay then play), at most once per play and at least 10 s after
  the previous report; pausing or switching resets the timer. The request is silent on failure,
  keeps no local listening history/Queue History and contains no URL or cookie. `scrobble.c`'s
  local logic sees the session record as non-local (`sc.local = 0`): its log line holds only
  `REC_TITLE`/`REC_ARTIST`/`REC_ALBUM` (no URL or `MUSIC_U`) and no local listens file or Queue
  History is written (the `sbs_play_record` HTTP check also stops the recent-play writer for
  stream paths).
- **Likes**: `ne_like_toggle` toggles a playback slot or browse row optimistically and queues
  `/api/radio/like` with `like=true|false`; a failed result rolls that state back and toasts
  "Try Again". Playback-slot and browse pending tables are separate (a browse rollback survives a
  playback session end); `ne_rec_liked` reads the slot or browse table, up to 8 pending entries
  and 8 browse entries. Browse liked state and pending entries are scoped to the current auth
  generation and cleared on logout/login. While offline/blocked or with no slot it refuses.

## Lyrics

`patch/nelyric.c` adds line-synced lyrics through the API worker. The session's 500 ms
`ne_play_step` timer calls `ne_lyric_step` for the playing NetEase song id. A cache hit at
`/mnt/mmc/.m1plus/ne-lyrics/<fnv1a32>.lrc` (hook 49 in `patch/lyrics.c`, UI thread) needs no
request; otherwise `ne_api_lyric` queues one `NE_KIND_LYRIC` job (one in flight per song) to
`/api/song/lyric`. The worker decodes `lrc.lyric` to UTF-8 keeping line feeds, rejects
whitespace-only/missing text as `NE_NOLYRICS`, caps text at 65,532 bytes before the 3-byte UTF-8
BOM (stock reader 64 KiB) and writes atomically via `m1_card_write` with a mounted card.
`ne_lyric_trim` keeps max 2048 files/128 MiB by deleting the oldest half (looping on larger
dirs, nanosecond mtimes, never the just-written file via `ne_lyric_trim_keep`). Without the card
`ne_lyric_step` schedules a retry without queueing and no cache is served.

- **States and retries**: `NE_NOLYRICS` and `NE_AUTH`/`NE_BLOCKED` mark the song done for that
  play (no cache/retry until the track changes; stock's "No lyrics" stays); network, guard,
  certificate and cache-write errors retry after 5 s, 15 s, then 60 s while the guard allows.
  Results carry generation and song id on success/errors, so late errors/results for another
  track are ignored; a late success for the still-playing song reloads from cache.
- **Reading and reload**: hook 49 serves the cache path to stock's local `.lrc` reader for a
  NetEase session record (no embedded-tag or online-art path; the kill switch keeps stock's
  answer), so the existing [lyrics page](lyrics.md) handles highlighting, scrolling, seek,
  full-screen and plain fallback. When a fetched result lands for the still-playing song,
  `ne_lyric_step` reloads as stock does after a downloaded lyric (`mclLoadExLyric()`,
  `force_refreshflag = 1`, `ly_reload()`).
- **Scope**: only line-synced `lrc.lyric` is used; `tlyric` and word-level lyrics are ignored.
  The lyric cache holds text only, no cookie or stream URL, and is never a local library
  `REC_PATH`.

## Shared playback UI and isolation

NetEase queue records have positive `REC_ID`s (unlike Subsonic's negative queue-map ids), so
each shared surface checks `ne_rec_ours` before Subsonic/local paths:

- **libsrc**: `ls_rec_server` covers NetEase and Subsonic; `ls_rec_cover` serves a NetEase record
  from `ne_rec_cover` as `file://<path>` with `*server = 1` (never Subsonic/album cache). Mini
  bar, lock screen, Vinyl and Control Center use it.
- **Now Playing**: `np_cover_file` uses `ne_now_cover` (backed by `ne_rec_cover`) and returns
  NULL while uncached instead of stock `/tmp/coverpic.jpg`; `np_server_art` decodes the cover to
  its 264 px bitmap and `np_on_art_paint` draws it for positive NetEase ids; `np_prefetch` asks
  for the next NetEase track's cover once. `np_is_server` stays Subsonic-only, `np_is_ne`
  identifies NetEase. The favourite style follows `ne_rec_liked`; `np_on_fav` calls
  `ne_like_toggle` and returns `RET_STOP` (stock `checkFavExist`/`addMyFav`/`deleteMusicFromFav`
  and `ls_favorite` never run). The info File Size row uses `ne_rec_size` (`N.NN MB` or
  "Unknown"); Location shows `NetEase Cloud Music (<short song id>)`, plus `, <returned level
  label>` when the URL answer carried a level, via `ne_rec_level` (no URL/token).
- **Big cover**: `bc_server` includes NetEase; `bc_server_art` uses `ne_rec_cover` (no worker
  job or Subsonic/local fallback) and waits for a pending file.
- **Queue page**: `qp_srv` includes NetEase; tiles/header use `ne_rec_thumb` (never the library
  album cache); History/Queue editing star rules treat it as a server track.
- **Control Center**: `cc2_server` includes NetEase, hiding the star and preventing
  `checkFavExist`/myfav writes (`cc2_on_fav` returns early).
- **More sheet**: `pm.srv` disables **Find Cover & Lyrics**; `sbs_playing_stream` refuses Add to
  playlist/Delete for any NetEase session record or cache-owned path, so no stream/cached record
  is copied or deleted as a local file.
- **Find Cover & Lyrics / Online Art**: `onlineart.c` refuses NetEase records and any `http(s)`
  path (`ne_rec_ours`/`sbn_http_url`); there is no local album key or folder to write beside.
- **Play history**: hook 28 (`sbs_play_record`) returns `0` without writing for an `http(s)`
  stream, NetEase session record or cache path, so streams/cached NetEase tracks never enter
  `recentplay`/`oftenplay`; `recent_note` and `scrobble.c` apply the same exclusion to the Home
  shelf, local scrobble log, listens and Queue History.

## Limits and known limitations

- Lists: at most 1000 rows/tracks per list (`NE_ROWS_MAX`), truncated; the seven paged scopes
  fetch 50-row pages (30 for discover podcasts, artist list/albums) on scroll, deduplicate ids and
  stop at 1000 cumulative rows; playlist detail resolves missing metadata in 32-id batches via
  `/api/v3/song/detail`; chart lists and artist hot songs are non-paged (one request per level);
  truncation shows the caption. Artist browsing has no cache: filter changes/Back request
  `/api/v1/artist/list` at offset 0 with saved area/type/initial; hot songs are one list cut at
  1000 rows.
- Queue: at most 500 NetEase tracks per start (`NE_QUEUE_MAX`); limits are 512 bytes per URL,
  2 MiB JSON, 32 ids per batch, 512 KiB/2 MiB covers, 8 queued covers, 32 MiB cover cache, 2048
  lyric files / 128 MiB lyric cache. The page stack is 8 frames deep.
- Offline cache: limits in Offline cache (2 GiB audio, 512 MiB/file, 2048 entries, 2 MiB index,
  serial worker, 60 s low-speed stall, 32 MiB card reserve); files stay out of the library and
  survive Sign Out.
- Only NetEase's plain HTTPS form POST endpoints are used; no WeAPI/EAPI encryption or account
  switching beyond Sign Out / Import Cookie. The quality picker is a request preference: the
  server may return a lower/different level, shown on the Info page from the returned URL item.
- Stream URLs expire; URL refresh runs on the session's 500 ms timer while a preparation/session
  is active (the open page timer also calls `ne_play_step`). A stale queue row can wait up to 5 s
  for a fresh URL and then toasts "Try Again"; a URL expiring during playback is not resumed from
  an old link. Stock gapless preload is cancelled when the next URL is replaced.
- NetEase playback and cached files are not written to the local library, Favorites, Recently
  Played, recentplay/oftenplay, Queue History or listening history. Behavior is verified in the
  Unicorn payload harness with scripted servers, not real-device timing, audio continuity,
  long-duration URL keep-alive or download throughput.
- `netease-cookie` and the import file are plain text on the card and readable by anyone with
  the card; the import file is removed only after a verified import. Signing out deletes the
  cookie but cannot erase data already logged by the network path; cached audio remains until
  evicted or removed from the card.

## Possible improvements

- Show the returned level on the Settings page and queue rows.
- Keep a compatibility table for NetEase response code changes and show the quality fallback in
  the picker.
- Add hardware checks for long playback, URL rotation, download throughput and Bluetooth timing;
  consider a manual cache size/clear row.
- Lyrics are line-synced only; the lyric cache needs the card, the cached-audio worker is serial
  with no resume, and the stream record is not queued for stock gapless preload; queues are
  bounded by the 500-slot session window.

**Known gaps:** offline cache timing and storage-card behavior are verified only with mocked
stock calls in Unicorn; eviction is automatic (no manual clear/size setting), and `.part` data
is not resumed across restarts.
