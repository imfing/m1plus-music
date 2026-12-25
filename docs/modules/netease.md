# NetEase Cloud Music

**Sources:** `patch/necode.c` / `necode.h` (QR encoder), `patch/neparse.c` / `neparse.h` (JSON, rows, artist/hot-song/album scopes, cookie helpers), `patch/neapi.c` / `neapi.h` (worker, session, artist list/albums forms), `patch/nequal.c` / `nequal.h` (quality), `patch/nelogin.c` / `nelogin.h` (sign-in/account page), `patch/nepage.c` / `nepage.h` (browse root, artist filters, row sheet), `patch/nelist.c` / `nelist.h` (list cache), `patch/necover.c` / `necover.h` (cover cache), `patch/neaudio.c` / `neaudio.h` (offline audio cache, index, eviction, stream adoption), `patch/nestream.c` / `nestream.h`, `patch/streamtap.h` (stream tap control/format), `patch/neplay.c` / `neplay.h` (playback bridge, cache modes, URL keep-alive, Hook 51, likes, scrobble), `patch/nelyric.c` / `nelyric.h` (synced lyric fetch and cache); shared-UI branches in `patch/m1plus.c`, `patch/libsrc.c`, `patch/nowplaying.c`, `patch/bigcover.c`, `patch/queuepage.c`, `patch/pulldown.c`, `patch/playmore.c`, `patch/onlineart.c`, `patch/lyrics.c`, `patch/radio.c`, `patch/recent.c`, `patch/sbsrc.c`, `patch/scrobble.c`, `patch/setfiles.c`; registries and generated assets in `tools/pod_pages.py`, `tools/pod_ui.py`, `tools/pod_i18n.py`, `tools/pod.py`, `tools/pod_pins.py`, `tools/necode.py`; preview `tools/preview/preview_netease.py`.

NetEase Cloud Music streams directly from `https://interface.music.163.com` over Wi-Fi (no NAS
or computer proxy). The entry is **Extras → NetEase Cloud Music** (`ACT_NEMUSIC`, window
`m1plus_nemusic`). It is not a local or Subsonic library source: its rows and queue records are
separate; cached audio, list cache and lyrics live under `.m1plus/ne-audio/`, `ne-lists/` and
`ne-lyrics/` (audio modes below). Custom windows: `ui/m1plus_nemusic.bin` and
`ui/m1plus_nelogin.bin`; Settings/Audio Quality/Cache are cards pages `m1plus_neset`,
`m1plus_netquality`, `m1plus_necache`.

## Quality

`patch/nequal.c` saves one digit `0`..`5` in `/mnt/data/m1plus/netease-quality` (also listed on
Settings Files; Reset All Settings removes it). Missing or invalid text reads as `3` (Lossless).
Settings **Audio Quality** opens the picker (`m1plus_netquality`, rows `Standard`..`Master`, check
on saved row) and shows the saved level. Every URL and song request sends the matching level to
`player/url/v1`:

| Saved | Request value | Picker label |
|---|---|---|
| `0` | `standard` | Standard |
| `1` | `higher` | Higher |
| `2` | `exhigh` | Very High |
| `3` | `lossless` | Lossless (default) |
| `4` | `hires` | Hi-Res |
| `5` | `jymaster` | Master |

The server may return another `level` (e.g. `jyeffect` for Master).
`ne_level_label` maps `jyeffect` to **HD Effect**, `sky` **Immersive**, `vivid` **Panorama** and
`dolby` **Dolby**; others show as returned. Queue items keep the returned level/type and
fresh URL (`ne_rec_level`); Now Playing Info Location appends its label. Settings shows the
requested level; failed/trial items are filtered before playback.

## Sign-in and account

`patch/nelogin.c` owns `m1plus_nelogin` (also **Account** in the root "..." popup): black page,
Sign In navbar, white 288 px rounded card at (16, 54) (`NEQR_CARD`, radius 18) with a 270 x 270
QR view at (9, 9): 6 px modules, 37 modules, 4-module (24 px) quiet zone, painted by
`patch/necode.c` (QR Model 2, version 5, level L, byte mode, up to 106 bytes;
`text = https://music.163.com/login?codekey=<key>`), dark runs merged into rectangles.

- With no saved `MUSIC_U`, opening starts `/api/login/qrcode/unikey` (`type=3`) in
  `KEY_LOADING`; a guard failure shows the reason with retry/import and sends nothing. The 250 ms
  page timer is removed in background and slows to 1 s with no UI/QR work while dark.
- `SHOW_QR` paints the card and "Scan with NetEase Cloud Music". A single poll
  (`/api/login/qrcode/client/login`, `key=<unikey>&type=3`) runs at most every 2 s while idle:
  `801` stays, `802` `SCANNED` ("Scanned, confirm on phone"), `800`/180 s timeout `EXPIRED`
  clearing the code; `-462`/`8821`/`8810` `BLOCKED` with verification text. A new key or expiry
  invalidates the old poll generation, so late `803` cannot save cookies or bump auth.
- `803` needs non-empty `MUSIC_U`, merges whitelisted cookies (`MUSIC_U`, `__csrf`, `MUSIC_A`,
  `MUSIC_A_T`, `MUSIC_R_T`, `MUSIC_R_U`, `MUSIC_SNS`, `NMTID`), verifies the account and increments
  auth. The session writes atomically to `/mnt/mmc/.m1plus/netease-cookie` (max 2048 bytes, mounted
  card only); jar/generation commit only after success (failure keeps the old session). A new
  `MUSIC_U` saves immediately, other refreshes at most once per 60 s.
- **Import Cookie** reads `/mnt/mmc/.m1plus/netease-cookie-import.txt` (max 16 KiB, optional
  `Cookie:` prefix and `;` pairs), extracts those keys, verifies via `/api/nuser/account/get` and
  replaces the session/deletes the file only on success; rejected/unreadable/oversized files stay
  and show "Import failed" (or the guard/blocked reason).
- With a session the page shows nickname, VIP member/Standard and **Sign Out**. Confirming
  (`Sign out of NetEase Cloud Music?`) calls `/api/logout`, stops active playback, deletes
  `netease-cookie` and `.tmp`, resets the jar to fresh device cookies, increments auth and clears
  the list cache. **Refresh QR Code**/**Scan Again** starts a fresh key flow; import/retry stay
  on errors.
- The jar includes generated base device cookies (random `_ntes_nuid`, `deviceId`, `WNMCID`,
  `_ntes_nnid`, `NMTID` and fixed client cookies), created once from `/dev/urandom` and kept in
  `netease-cookie`. `netease-cookie`, the import file and `.m1plus/ne-art/` hold private data or
  fetched media in plain text; logs and toasts never print cookies or signed stream URLs.

## API worker

`patch/neapi.c` runs one detached serial worker on demand: 8-slot job/result queues, one
request at a time. Only the worker calls `net_perform`, libcurl and `pcjson`/`neparse`; the UI
takes `ne_api_take` (page commands) or `ne_api_take_kind`, keeping playback and page results
separate. Requests are HTTPS POSTs (form fields `post`/`post_len`)
with the jar cookie header, `os=pc; appver=3.1.17.204416`, iPhone user agent,
`Referer: https://music.163.com`, `NET_FAIL | NET_HTTPS | NET_NODOWNGRADE | NET_NOFOLLOW`,
10 s connect/25 s total, `NE_JSON_MAX` 2 MiB, base `https://interface.music.163.com`, `NE_BATCH`
32 ids; redirects are errors and cookies never go to a new host. Safe ids are validated before
queueing (song-detail lists <=32), the kill switch refuses guard/enqueue/step, and `ne_api_drop`
removes matching queued jobs/results and cancels an in-flight request via the transfer callback;
URL form 4096 bytes, overflow-checked. Key/poll strip saved login cookies (device
cookies stay); logout identifies the session before clearing the jar. Endpoints:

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
| Artist hot songs | `/api/artist/<enc id>` | no fields; `hotSongs[]` |
| Artist albums | `/api/artist/albums/<enc id>` | `limit=30&offset=<offset>` (paged); `hotAlbums[]` |
| Search | `/api/search/get` | `s=<query>&type=1&limit=50&offset=<offset>` (paged); `result.songs[]`, `result.hasMore` |
| User playlists | `/api/user/playlist` | `uid=<id>&limit=50&offset=<offset>` (paged) |
| Playlist detail | `/api/v6/playlist/detail` | `id=<id>&n=1000` |
| Recently played | `/api/play-record/song/list` | `limit=1000` |
| Subscribed albums | `/api/album/sublist` | `limit=50&offset=<offset>` (paged) |
| Album songs | `/api/v1/album/<id>` | no fields |
| Subscribed podcasts | `/api/djradio/get/subed` | `limit=50&offset=<offset>` (paged) |
| Discover podcasts | `/api/djradio/hot/v1` | `limit=30&offset=<offset>` (paged) |
| Podcast programs | `/api/dj/program/byradio` | `radioId=<id>&limit=50&offset=<offset>` (paged) |
| Stream URLs | `/api/song/enhance/player/url/v1` | `ids=<url-encoded json list>&level=<level>&encodeType=flac`; max 32 ids |
| Like | `/api/radio/like` | `alg=itembased&trackId=<id>&like=true|false&time=3` |
| Scrobble | `/api/feedback/weblog` | `logs=<url-encoded json>` (a startplay line then a play line) |
| Synced lyrics | `/api/song/lyric` | `id=<song id>&lv=1&kv=1&tv=-1`; `lrc.lyric` (empty/whitespace-only = no lyrics) |

Row parsing (`neparse.c`) bounds strings (`NE_ID` 32, `NE_TITLE` 128, `NE_SUB` 128, `NE_ART` 256,
`NE_URL_MAX` 512) and rows (`NE_ROWS_MAX` 1000), setting `truncated` when more rows exist or
`trackCount > 1000`. Chart rows map `/api/toplist` `list[]` to playlist rows; missing `id`/`name`
skips the chart, invalid/too-long `coverImgUrl` leaves art empty, `artistToplist` is ignored.
Artist rows (`NE_ROW_ARTIST`) join `alias[]` with `", "` (bounded `NE_SUB`), take `img1v1Url`
then `picUrl`, upgrade `http://` covers to `https://` and skip malformed/no-id entries; artist
`hotSongs` reuse the song parser (non-paged), `hotAlbums` the album parser with 4-digit UTC year
from `publishTime` (empty if missing/malformed or outside 1000..2999). Paged scopes: user
playlists, subscribed albums/podcasts, discover podcasts, podcast programs, artist list/albums
and search (30 rows for discover podcasts/artist list/albums; others 50). Search parses
`result.songs[]` as song rows with `result.hasMore`/`more`. Recently Played is deduplicated by
id in first-seen order. Playlist rows carry grouping bits (`NE_ROW_LIKED`, `NE_ROW_OWNED`,
`NE_ROW_SUBSCRIBED`); `specialType == 5` (liked) is placed first in Created Playlists; Created
keeps owned rows, Subscribed keeps subscribed rows not owned by the account (using uid when
present). URL answers keep only `http(s)` URLs without controls, whitespace, userinfo, `|`,
`{`, `}` or `#`, under 512 bytes on NetEase hosts (`music.126.net`, `music.163.com`, `126.net`,
`163.com`, `netease.com`) with any present item code 200; trial items are marked and filtered at
playback. Results are claimed by kind and request generation; a full ring evicts the oldest and
stale page/login results drop on navigation/close or generation replacement. `ne_auth_gen`
increments on login/import/logout; `ne_api_cancel_all` drops queued jobs and pending results.
Errors map to
`NE_NOWIFI`, `NE_NOCLOCK`, `NE_NOCERT`, `NE_CERT`, `NE_AUTH`, `NE_BLOCKED`
(301/account mismatch and `-462`/`8821`/`8810`) or `NE_ERR`; a guard failure opening the logged
account view shows that reason instead of blank.

## Browsing (`m1plus_nemusic`)

`patch/nepage.c` paints one content view in `EVT_AFTER_PAINT`; a 250 ms timer (removed in
background; 1 s with no UI work while dark) clears expired lists, takes only its API kinds and
repaints. The session timer alone drives `ne_play_step` while active; the page timer calls it
otherwise. The navbar has Back, small title, Search
(`btn_search`) and "..." (`btn_more`) capsule and Now Playing; large/small titles use `m1_fit`
to cut translated titles to 296/110 px with an ellipsis. The 8-frame level stack holds `kind`,
title, id/query, scroll, generation and artist `area`/`type`/`initial`. Opening a row pushes a
frame; **Back** closes an open
sheet/popup first, otherwise pops a frame, restores scroll (and artist filters) and reloads the
level, closing at root. Menu rows use the 24 px icon at x 16 and text x 56 with hairline and
chevron; cover rows (charts, artists/albums, playlists, podcasts, tracks) use a 40 px tile at
x 8 and text x 56. Track rows use 20 px white title / 18 px grey sub at `LIST_TITLE_Y` /
`LIST_SUB_Y`, 64 px pitch, `VIP`/`TRIAL` badges and the `...` rowmenu zone opening **Play Now** /
**Like** or **Unlike**. Play/Shuffle, scan/import and hidden controls use shared asset rules
(hidden/insensitive together).

- **Logged-out root**: large title, "Sign in to NetEase Cloud Music", **Scan with NetEase Cloud
  Music** / **Import Cookie** pills (both open sign-in) and **Cached Songs**; no account request.
  Popup: Scan and **Settings**.
- **Logged-in root**: large title, account line (nickname clipped to 190 px, VIP member or
  Standard right-aligned) and six rows: **Recommendations**, **Charts**, **Artists**, **Podcasts**,
  **My Music**, **Cached Songs**. Popup: **Account** (sign-in), **Refresh Data** (reloads
  account/root) and **Settings**. Account is requested once per page/session change ("Loading…"
  while pending); login/logout resets to root.
- **Settings** (`m1plus_neset`): the popup's **Settings** row opens this cards page in both
  states; **Audio Quality** and **Cache** open their pickers with the note "Caches played songs
  on the card, up to 2 GB.".
- **Search** (`btn_search`): opens our keyboard with the last query; done pushes
  `NP_SEARCH_RESULTS` (paged 50-row `result.songs`, query title, Play/Shuffle, sheet/likes).
  Its list key hashes the query (`id=search-<fnv1a32>`), so any language caches; Back returns.
- **Cached Songs** (`NP_CACHED`): local rows sorted by `last_used`, no API/spin, cached covers;
  Play/Shuffle and sheet with **Remove** (file, entry, unused cover), refreshing the `N songs ·
  M MB` footer; popup **Clear All** confirms and calls `ne_cache_clear` (empty index).
- **Recommendations L1** (`NP_REC_L1`): **Recommended Playlists** (personalized; title and
  copywriter/count sub) and **Daily Recommendations** (recommended songs).
- **Podcasts L1** (`NP_POD_L1`): **My Subscriptions** (`djradio/get/subed`) and **Discover
  Podcasts** (`djradio/hot/v1`); a podcast opens programs (`dj/program/byradio`), playable id
  `mainTrackId` (or `mainSong.id`), never a direct URL.
- **My Music L1** (`NP_MY_L1`): **Recently Played**, **Created Playlists**, **Subscribed
  Playlists**, **Albums**; playlists open tracks, albums open songs.
- **Charts L1** (`NP_CHART_L1`): static category page with **Official Charts** and **Other
  Charts** (no API request). Each opens a non-paged `/api/toplist` list: Official shows four fixed
  IDs `19723756`, `3779629`, `2884035`, `3778678` in that order; Other excludes them in API order.
  A chart row opens playlist tracks (same playback/likes); Back reloads the chart list, restores
  scroll and uses the list cache.
- **Artists** (`NP_ARTISTS`): non-sticky filter rows area (`-1` All, `7` Chinese, `96` Western,
  `8` Japanese, `16` Korean, `0` Other), type (`-1` All, `1` Male, `2` Female, `3` Group), initial
  (`-1` Popular, `65..90` A–Z, `0` #). Chips use 16 px text, 26 px height, 28 px pitch and x
  5..315, selected via hidden `label_chip_on` (#2C2C2E pill) or `label_chip_off` (#AAAAAA) without
  mutating paint styles; `label_badge` stays 12 px. Area/type lines stretch multi-chip rows (some
  area rows wrap); initials use compact wrapping. Artist rows start at
  `54 + (area_rows + type_rows + initial_rows) * 28 + 2`: 52 px rows, 40 px cover at x 8, name x
  56, chevron/hairline. Paging `limit=30`, cap 1000; a filter tap resets offset 0, clears rows,
  drops the old generation and keeps the other filters (reselect no-op); Back restores all three.
  An artist opens static L1 (`NP_ART_L1`) with **Hot Songs** and **Albums**.
- **Artist pages**: **Hot Songs** (`NP_ARTIST_SONGS`) is a non-paged track list from
  `/api/artist/<id>` with Play/Shuffle pills, VIP/TRIAL badges, row sheet, likes and
  `ne_play_start`. **Albums** (`NP_ARTIST_ALBUMS`) is a paged `limit=30` two-line 64 px list of
  40 px covers with album name and release year (blank if absent); tapping opens
  `NP_ALBUM_TRACKS`. `ne_api_artists` refuses invalid filter codes; song/album paths URL-encode
  the id.
- **Lists** (API levels): cache-first (see List cache); a miss uses `label_status` "Loading…" and
  `ne_spin`; empty lists show "No Results", failure the mapped status (guard/CA/auth/blocked or
  "Can't connect"; tap retries). A playlist > 1000 tracks (or cut to `NE_ROWS_MAX`) shows **Showing
  first 1000 tracks** (charts: **Showing first 1000 charts**; Official keeps four rows without
  caption). Track lists show Play/Shuffle (`ne_play_start` at row or shuffle); row taps start in
  order; stale results drop after Back/close or generation replacement. Paged scopes fetch
  `limit/offset` (50 rows; 30 for discover podcasts/artist list/albums) near the end (160 px) or
  short content, one at a time; rows append without clearing scroll, duplicates skip,
  Created/Subscribed empty pages auto-advance and the footer shows `Loading…`/error (tap retries
  the same offset). `hasMore`/`more` or a short page ends; cap 1000. Chart lists and artist hot
  songs are non-paged; `np_load`, Back and level changes start at offset 0 and restore clamped
  scroll. Cached lists suppress paging while stale/refreshing/offline.
- **Cover files**: row art (`https://...`) is fetched through `necover.c` and decoded into the
  tile with a placeholder until it lands; menu rows show a bundled `pod_ic_*` icon.
- **Row menu / popup**: `rowmenu_bind_album` / `rowmenu_bind_popup` build the sheet and account
  popup. **Play Now** calls `ne_play_start` for that row; **Like/Unlike** optimistically toggles
  `ne_like_toggle` for a browse row using temporary `REC_ID = NE_LIKE_REC_ID` (`0x7e000000`) with
  the song id in `REC_NAME`; the pending table keeps up to 8 browses and rolls back with "Try
  Again" on failure. The sheet label uses `ne_rec_liked`; the first successful toggle appears
  on the page timer tick.

## List cache

`patch/nelist.c` caches API list pages under `/mnt/mmc/.m1plus/ne-lists/<fnv1a32(key)>.lst`
(atomic `m1_card_write`, card required). Files start with
`M1NL2\t<first_n>\t<first_more>\t<more>\t<offset>\t<truncated>\t<row_count>\t<saved>\t<key>\n` then
tab-separated rows (`kind`, `flags`, `duration_ms`, `id`, `title`, `sub`, `album`, `art`);
control bytes save as spaces, UTF-8 bytes stay. Limits: 1 MiB/file, 256 files, 16 MiB total;
saves trim oldest mtime and remove stale `.lst.tmp`; after a scan, saves track the count/bytes
and skip rescans while under limits. A mutex serializes calls; invalid, oversized, wrong-key or
corrupt files are deleted (cache miss). No card or write failure stays memory-only; separate
from audio/cover caches and scans.

- **Key and owner**: key is `kind`, API scope, frame id, artist `area/type/initial`, plus `uid`
  for the seven account kinds (Recommended Playlists, Daily Recommendations, My Subscriptions,
  Recently Played, Created/Subscribed Playlists, Albums); public lists (Charts, Artists/Hot
  Songs/Albums, Podcasts Discover/Programs, Playlist/Album Tracks) omit uid. Account responses and
  login/import persist `/ne-lists/owner`; a different existing owner clears the cache first.
  Account-key saves require a matching owner, so a page with no memory uid and no owner is a miss
  until account data arrives. Sign Out clears in `neapi`; the browsing page also clears when
  logged state turns false.
- **Open and refresh**: a hit fills rows/paging immediately (no Loading/spinner). A saved time
  within 300 s serves the cache without a request (paging stays on demand; **Refresh Data** forces
  page 0); older hits request page 0 in the background. Offline/guard or request failure keeps
  cached rows quietly; a miss keeps the Loading/error flow. A successful refresh is
  filtered/truncated like a first page then compared with cached `first_n`/`first_more` rows and
  `more`: equal keeps cached rows (including extra pages), scroll and file; different replaces
  rows, resets paging and rewrites cache. Empty cached rows are valid.
- **Paging**: while a cached view is stale/refreshing, `np_request_more` is suppressed so
  refresh/paging never race; equal refresh resumes, different restarts. A cached hit's offline
  paging guard error is quiet and retries after 30 s; a miss shows the error footer for tap retry.
  Loading a next page appends deduplicated rows; saves are deferred 2 s and flushed on
  leaving/background/close (failed saves keep dirty and retry), keeping `first_n`/`first_more`.
  Back/close/generation drop stale results; likes are not persisted.

## Covers

`patch/necover.c` stores general covers as `/mnt/mmc/.m1plus/ne-art/<fnv1a32>-250.jpg` or
`-500.jpg`. `ne_cover_get(url, big, path, cap)` returns `1` cached (writing path), `0` queued,
`-1` invalid/non-HTTPS or 60 s backoff. HTTPS fetches (`NET_NODOWNGRADE`, no Cookie/Referer) use
`param=250y250`/`500y500` (`?` or `&`); one detached serial worker queues 8 covers, caps
512 KiB/2 MiB, rejects `text/html` and writes atomically (`m1_card_write`). A mounted card trims
to 32 MiB or 1024 files (oldest first); stores keep in-memory counts and rescan only once per
boot and after crossing a limit; `ne_cover_get` needs the card. Queued general covers are dropped on page
background/dark/close (cached covers stay). `ne_rec_cover`/`ne_rec_thumb` map slot art to
big/small files; cached slots use the cached cover, others `ne_cover_get`.
Cached song covers use `/mnt/mmc/.m1plus/ne-cache-art/<fnv1a32(url)>.jpg`: one 500 px file per
cached art URL, shared by entries, via the same worker (cached-target flag, separate backoff,
2 MiB cap, no `ne-art` trim). `ne_cached_cover_get(url, path, cap)` mirrors `ne_cover_get`;
missing cached/general 500 px covers copy from the other folder without a fetch;
`ne_cached_cover_remove(url)` deletes one file and `ne_cached_cover_prune(urls, n)` drops
unreferenced `.jpg`/`.jpg.tmp` at load. Dark While Playing playback requests the current cached cover before adoption.

## Offline cache

`patch/neaudio.c` owns the card audio cache, atomic index, LRU eviction and stream adoption.
`ne_cache_mode()`, `ne_cache_set(mode)` and `ne_cache_mode_key(mode)` back Settings > **Cache**
(`ACT_NECACHE`) and its check picker `m1plus_necache` (`ACT_NECACHESET`: While Playing default
`1`, Off `0`); `/mnt/data/m1plus/netease-cache` holds one digit (Settings Files; missing/invalid
reads While Playing, and a released `2` also reads While Playing). Mode changes save, disable the
stream tap and keep files.

- **Files and index**: `/mnt/mmc/.m1plus/ne-audio/<song_id>.<ext>` (safe ASCII id, lowercased type
  sanitized 1..7 chars or `mp3`; `ne_cache_path_for`, `ne_cache_path_ours`). `index` is rewritten
  atomically via `m1_card_write`: header `M1NA1 <next_seq>` then tab-separated `last_used`,
  `saved_seq`, `size`, `duration_ms`, `song_id`, `title`, `sub`, `album`, `art`, `level`, `type`
  (max 2048 entries / 2 MiB). Malformed lines/duplicates skip, missing files drop, bad header or
  oversized index reads empty (valid files load without rewrite); load removes `.part`, orphan
  audio and unreferenced cached covers/temp; a failed rewrite deletes the new file.
  The manifest API (`ne_cache_*`) runs on the UI thread; an unmounted card reads empty and
  deletes nothing. Playback lazy touches flush every 60 s (stop/background/mode change force it;
  adoption writes once with pending LRU); direct touch writes at once. Failed writes keep dirty
  and retry after 5 s.
- **Capacity and eviction**: `NE_AUDIO_MAX` 2 GiB, `NE_AUDIO_FILE_MAX` 512 MiB,
  `NE_AUDIO_MAX_ENTRIES` 2048; complete files plus stream `.part` stay under 2 GiB and the stream
  control keeps `NET_RESERVE_KB` (32 MiB). `cache_make_room` tracks the total while swap-dropping
  lowest `last_used` then `saved_seq`, protecting current/queue ids (`ne_cache_protect_set`); no
  candidate refuses. `ne_cache_rows` heapsorts an index array; sequences are persistent monotonic
  counters advanced by adoption or playback.
- **Stream adoption**: `ne_cache_adopt_stream(meta, url, done, part, done_path)` validates the
  `.done` record, URL/hash/generation, size when known, actual `.part` length, cached duplicate
  and first byte (`<`, `{`, `[` rejected); `cache_make_room` evicts, `rename` moves the part to
  the final path (`net_sync_dir`), the index saves its actual size and a cached cover is requested
  (`ne_cached_cover_get`); failures delete part/done and a failed index save deletes the final
  file. `ne_cache_cancel` clears the pending saved id and disables the stream tap. Drop, removal,
  eviction or missing-audio cleanup calls `ne_cached_cover_remove` unless another entry shares
  that `art`. UI state `cw`/`cs` lives in `.scratch`; the stream tap touches no UI/stock state.
- **Playback modes** (`patch/neplay.c`): slots add cache flags/path/loaded metadata; cached starts
  work offline (`ne_rec_size`/`ne_rec_level`, URL keep-alive skips local hits); all-cached starts
  need no Wi-Fi, uncached targets offline keep "Connect to Wi-Fi first".
  - **While Playing**: stream uncached rows immediately while hciplayer's read-only stream tap
    copies played bytes through the control file into `ne-stream/*.part`
    ([Stream cache](streamtap.md)); a complete EOF `.done` is auto-adopted by the watch table,
    switching its live queue row/slot to the local file (later plays/same-queue jumps use it);
    skipped or stopped partials clean up on disable.
  - **Off**: normal lists still play cached rows and stream uncached rows remotely, with no
    stream tap/new cache; played cached rows still advance LRU. Cached Songs still uses
    `ne_play_start_cached`.
  - Stop, logout, mode/source changes, Radio start, kill switch and session deactivation flush
    lazy LRU writes, disable the stream tap and clear its partial files.
- **Cached Songs** root uses `pod_ic_songs` (last row on both roots). `NP_CACHED` lists local rows
  only (`ne_cache_rows`, max 2048), no API/spin, "No Results" when empty, `N songs · M MB`
  footer, Play/Shuffle and 500-row wrapping queues, cached cover tiles, Remove/Clear All, Back.
- **Isolation**: session records stay server tracks even with a cache `REC_PATH`.
  `sbs_playing_stream` is true for `ne_rec_ours`/cache paths (More sheet disables Add/Delete);
  `sbs_play_record` skips HTTP records and cache paths; `recent_note` skips both;
  `scrobble_started`/`scrobble_note` treat cache paths/NetEase records as non-local (no log,
  listens or Queue History). Online scrobbles still call `ne_api_scrobble`; offline playback is
  silent. Dot folders are skipped by `m1_scan_dir`, so cache never enters Songs/Albums.

## Playback

`patch/neplay.c` bridges NetEase songs to the stock player without touching stock's queue format.
A session is a bounded `.scratch` table (freed at end) with stable slot ids:
`NE_REC_ID_BASE = 0x60000000`, slot stride `0x100000`, rotated base per session; up to
`NE_QUEUE_MAX = 500` rows. Each slot keeps song id, title, artist, album, art URL (`NE_ART`),
resolved URL (`NE_URL_MAX` 512), cache path/local flags, level, type, size, expiry and like state.
`ne_rec_ours(rec)` recognizes only records whose `REC_ID` belongs to the active session (checked
without the session lock while inactive).

- **Start**: `ne_play_start(rows, n, start, shuffle)` (and `ne_play_start_cached` from Cached
  Songs) rejects with the kill switch or unmounted card; an uncached target with no Wi-Fi keeps
  "Connect to Wi-Fi first" (toast or `-1`), while all-cached or cached-target queues may start
  offline. It keeps at most 500 candidates from `start`, wrapping in order, fills cache hits
  (local path, cached metadata) and copies row metadata; uncached rows ask `ne_api_urls` at the
  saved quality only for the first 8-row window, while later rows stay pending placeholder records
  (empty `REC_PATH`) until URL refresh fills them and updates `REC_NAME`/type. Trial/invalid
  fetched URL answers are excluded; if none remain, "Could not prepare stream queue" is toasted
  and no page opens. When the window
  resolves it applies Play (stock mode in order) or Shuffle (`MODE_SHUFFLE`), sets
  `G_CLASS_TYPE = CLASS_ALL_SONGS`, computes the target index by stable `REC_ID` and calls
  `pod_start_player(queue, target, CLASS_ALL_SONGS)` with a deep-copied `stSongInfo` deque. Queue
  records have real `REC_TITLE`/`REC_ARTIST`/`REC_ALBUM`, generated `REC_NAME`, `REC_PATH` = fresh
  stream URL (While Playing/Off) or local cache path (cached hit), `REC_ID` = stable slot id and
  zeroed numeric fields. Leaving the page during preparation lets the pending start continue; a
  new generation, explicit stop, another source or the kill switch drops it (no toast for a
  legitimate source change).
- **Session timer**: a timer (500 ms playing/preparing/Hook 51, 1 s paused, 5 s dark) runs only
  while preparation or a session is active (`ne_play_step`) and is the only driver while armed. It takes
  `NE_KIND_URLS`/`NE_KIND_LIKE`/`NE_KIND_SCROBBLE` (lyric step: `NE_KIND_LYRIC`), keeps the session
  while any NetEase `REC_ID` stays in the live queue through pause/stop, and ends it (freeing
  slots/pending entries and stopping the timer) when another source replaces the queue, all
  NetEase rows disappear, Radio starts (`rd_running`) or the kill switch is present.
  `ne_play_stop` ends it explicitly.
- **URL keep-alive**: only while playing (or for Hook 51's target, even paused) and when one of
  the next 8 future slots (2 while dark) is pending or older than `min(expi_sec * 500 ms, 600000 ms)`
  (half-life capped at 10 minutes), the timer requests those ids (nearest to play first; at most 32) via
  `ne_api_urls`, at most one request in flight and no more often than 1.5 s; failed/429 responses
  back off 3, 8, 20 or 60 s, and 301 stops refreshes and asks to sign in again. Each tick applies
  at most `NE_APPLY_MAX = 4` replacements: look up the slot by `REC_ID`, check its live queue
  index, and `pod_queue_replace_netease` swaps the stock record path/name (cancelling preload
  when it changes `pos + 1`). Records that disappeared, the playing row and superseded
  generations are ignored. A missing/trial refresh removes the row via
  `pod_queue_remove_netease` and skips to the next playable row; replacing an old URL drops stock
  gapless preload.
- **Hook 51** (`ne_start_playqueue`, stock `start_playqueue` `0x4e4c00`; pinned in
  `tools/pod_pins.py` `START_PLAYQUEUE` / prologue `(0x3c1c0052, 0x279c3950, 0x0399e021)`;
  trampoline `tools/pod.py` `stock_start_playqueue_trampoline` at `START_PLAYQUEUE + 12`): with
  kill switch, invalid index, non-NetEase row, local cached row or fresh URL the trampoline runs
  stock unchanged. For a stale/DIRTY remote row it records `(hook_gen, expected REC_ID, deadline
  5 s)`, forces a URL refresh and returns `1` without blocking; the UI timer later finds that
  `REC_ID` in the live queue, calls the trampoline with its current index and notifies the Queue
  page (`queuepage_netease_jump_complete`) when fresh. An invalid/trial target is removed and
  jumps to the next playable row immediately. Failure/expiry clears the wait and toasts "Try
  Again"; Radio start, source change and cancel/stop clear it. Hook 51 only reads and takes the
  session lock; it never calls UI.
- **Hook 16** (`rd_start_player`, stock `mclStartPlayer` `START_PLAYER`, pinned in `tools/pod.py`):
  stops Radio for local music, clears Radio failure markers and calls `so_started()` before stock
  `start_player` (used by Radio hand-over, Card Script and song operations).
- **Scrobble**: the UI timer accumulates continuous play seconds for the current NetEase song;
  after 30 s it requests `ne_api_scrobble(song_id, gen)` (two `/api/feedback/weblog` posts:
  startplay then play), at most once per play and at least 10 s after the previous report; pause or
  switch resets it. Failure is silent, with no local history and no URL or cookie. `scrobble.c`'s
  local logic treats it as non-local (`sc.local = 0`): its log line holds only
  `REC_TITLE`/`REC_ARTIST`/`REC_ALBUM` and writes no listens file or Queue History (the
  `sbs_play_record` HTTP check stops recent-play writes for stream paths).
- **Likes**: `ne_like_toggle` toggles a playback slot or browse row optimistically and queues
  `/api/radio/like` with `like=true|false`; failure rolls that state back and toasts "Try Again".
  Playback-slot and browse pending tables are separate (a browse rollback survives a playback
  session end); `ne_rec_liked` reads the slot or browse table, up to 8 pending entries and 8
  browse entries. Browse liked state and pending entries are scoped to the auth generation and
  cleared on logout/login. Offline/blocked or with no slot it refuses.

## Lyrics

`patch/nelyric.c` fetches line-synced lyrics through the API worker. The session timer calls
`ne_lyric_step`; a song is fetched after hook 49 asks for its `.lrc`, the visible lyrics page
(Now Playing's lyrics slot or the idle lyrics page) marks it wanted, or dark While Playing
playback wants the current song. Clearing the wish stops retries until asked again. A cache hit at
`/mnt/mmc/.m1plus/ne-lyrics/<fnv1a32>.lrc` (hook 49 in `patch/lyrics.c`, UI thread) needs no
request; otherwise `ne_api_lyric` queues one `NE_KIND_LYRIC` job (one in flight per song) to
`/api/song/lyric`. The worker decodes `lrc.lyric` to UTF-8 keeping line feeds, rejects
whitespace-only/missing text as `NE_NOLYRICS`, caps text at 65,532 bytes before the 3-byte UTF-8
BOM (stock reader 64 KiB) and writes atomically via `m1_card_write` with a mounted card.
`ne_lyric_trim` keeps max 2048 files/128 MiB by deleting the oldest half (looping on larger
dirs, nanosecond mtimes, never the just-written file via `ne_lyric_trim_keep`); without the card
`ne_lyric_step` retries without queueing and serves no cache.

- **States and retries**: `NE_NOLYRICS` and `NE_AUTH`/`NE_BLOCKED` mark the song done for that
  play (no cache/retry until the track changes; stock's "No lyrics" stays); network, guard,
  certificate and cache-write errors retry after 5 s, 15 s, then 60 s while the guard allows.
  Results carry generation and song id, so late results for another track are ignored; a late
  success for the still-playing song reloads from cache.
- **Reading and reload**: hook 49 serves the cache path to stock's local `.lrc` reader for a
  NetEase session record (no embedded-tag/online-art path; the kill switch keeps stock's answer),
  so [lyrics](lyrics.md) handles highlighting, scrolling, seek, full-screen and plain fallback.
  When a fetched result lands for the still-playing song, `ne_lyric_step` reloads as stock does
  after a downloaded lyric (`mclLoadExLyric()`, `force_refreshflag = 1`, `ly_reload()`).
- **Scope**: only line-synced `lrc.lyric` is used; `tlyric` and word-level lyrics are ignored.
  The cache holds text only (no cookie/URL) and is never a local library `REC_PATH`.

## Shared playback UI and isolation

NetEase queue records have positive `REC_ID`s (unlike Subsonic's negative queue-map ids), so
each shared surface checks `ne_rec_ours` before Subsonic/local paths:

- **libsrc**: `ls_rec_server` covers NetEase and Subsonic; `ls_rec_cover` serves NetEase via
  `ne_rec_cover` as `file://<path>` with `*server = 1` (no Subsonic/album cache) for Mini bar,
  lock screen, Vinyl and Control Center.
- **Now Playing**: `np_cover_file` uses `ne_now_cover` (`ne_rec_cover`) and returns NULL while
  uncached instead of `/tmp/coverpic.jpg`; `np_server_art`/`np_on_art_paint` decode and draw it
  for positive NetEase ids; `np_prefetch` asks once for the next track's cover; `np_is_server`
  stays Subsonic-only, `np_is_ne` identifies NetEase. Favourite style follows `ne_rec_liked`;
  `np_on_fav` calls `ne_like_toggle` and returns `RET_STOP` (stock favourite calls never run).
  File Size uses `ne_rec_size` (`N.NN MB` or "Unknown"); Location shows
  `NetEase Cloud Music (<short song id>)` plus `, <level>` when present via `ne_rec_level` (no
  URL/token).
- **Big cover**: `bc_server` includes NetEase; `bc_server_art` uses `ne_rec_cover` (no worker or
  local fallback) and waits for a pending file.
- **Queue page**: `qp_srv` includes NetEase; tiles/header use `ne_rec_thumb` (never album cache);
  History/Queue star rules treat it as a server track.
- **Control Center**: `cc2_server` includes NetEase, hides the star and prevents
  `checkFavExist`/myfav writes (`cc2_on_fav` returns early).
- **More sheet / Online Art**: `pm.srv` disables **Find Cover & Lyrics**; `sbs_playing_stream`
  refuses Add/Delete for any NetEase record or cache path; `onlineart.c` refuses NetEase records
  and `http(s)` paths (`ne_rec_ours`/`sbn_http_url`), with no local album key/folder to write.
- **Play history**: hook 28 (`sbs_play_record`) writes nothing for an `http(s)` stream, NetEase
  session record or cache path, so streams/cached tracks never enter `recentplay`/`oftenplay`;
  `recent_note` and `scrobble.c` exclude them from Home, local scrobble log, listens and Queue
  History.

## Limits and known limitations

- Lists: at most 1000 rows/tracks (`NE_ROWS_MAX`), truncated; paged scopes fetch 50-row pages
  (30 for discover podcasts/artist list/albums) on scroll, deduplicate ids and stop at 1000;
  playlist detail resolves missing metadata in 32-id `/api/v3/song/detail` batches; chart lists and
  artist hot songs are non-paged; truncation shows the caption. Artist filter changes/Back reload
  `/api/v1/artist/list` at offset 0 with saved filters (cached per key); hot songs cut at 1000.
  Search is paged 50 rows (`result.songs`, query hash cache key). Leaving a level, Back or closing
  cancels queued old jobs and in-flight matching requests.
- Queue: at most 500 NetEase tracks per start (`NE_QUEUE_MAX`); limits are 512-byte URLs, 2 MiB
  JSON, 32 ids/batch, 512 KiB/2 MiB covers, 8 queued covers, 32 MiB cover cache, 2048 lyric files
  / 128 MiB lyrics. List cache: 1 MiB/file, 256 files, 16 MiB total. Page stack: 8 frames.
- Offline cache: see Offline cache for limits (2 GiB, 512 MiB/file, 2048 entries, 2 MiB index,
  32 MiB reserve); files stay out of the library and survive Sign Out.
- Only plain HTTPS form POST endpoints are used (no WeAPI/EAPI, no account switching beyond Sign
  Out / Import Cookie); quality is a request preference and the returned level shows on Info.
- Stream URLs expire; URL refresh runs on the session timer only while playing (or for Hook 51's
  target, even paused), prefetching 8 queue rows (2 while dark); preparation fetches the first 8. A
  stale row waits up to 5 s for a fresh URL then toasts "Try Again"; expired playback URLs are
  not resumed. Replacing the next URL cancels stock gapless preload.
- NetEase playback and cached files are not written to the local library, Favorites, Recently
  Played, recentplay/oftenplay, Queue History or listening history. Behavior is verified in the
  Unicorn payload harness with scripted servers, not real-device timing, audio continuity,
  long-duration URL keep-alive or download throughput.
- `netease-cookie` and the import file are plain text on the card, readable by anyone with the
  card; the import file is removed only after a verified import. Signing out deletes the cookie
  but cannot erase data already logged by the network path; cached audio remains until
  evicted/removed.

## Possible improvements

- Keep response-code compatibility and quality fallback.
- Add hardware checks for playback, URL rotation, throughput and Bluetooth timing.
- Lyrics are line-synced only; lyric cache needs the card; downloads are serial with no resume;
  stream records are not queued for stock gapless preload; queues cap at 500 slots.

**Known gaps:** caches are verified only with mocked stock calls in Unicorn; `.part` data is not
resumed across restarts, list cache trims by mtime and likes are not persisted.
