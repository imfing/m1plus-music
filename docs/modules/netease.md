# NetEase Cloud Music

**Sources:** `patch/necode.c` / `necode.h`, `patch/neparse.c` / `neparse.h`, `patch/neapi.c` / `neapi.h`, `patch/nequal.c` / `nequal.h`, `patch/nelogin.c` / `nelogin.h`, `patch/nepage.c` / `nepage.h`, `patch/nelist.c` / `nelist.h`, `patch/necover.c` / `necover.h`, `patch/neaudio.c` / `neaudio.h`, `patch/nedl.c` / `nedl.h`, `patch/nestream.c` / `nestream.h`, `patch/streamtap.h`, `patch/neplay.c` / `neplay.h`, `patch/nelyric.c` / `nelyric.h`; shared-UI branches in `patch/m1plus.c`, `patch/libsrc.c`, `patch/nowplaying.c`, `patch/bigcover.c`, `patch/queuepage.c`, `patch/pulldown.c`, `patch/playmore.c`, `patch/onlineart.c`, `patch/lyrics.c`, `patch/radio.c`, `patch/recent.c`, `patch/sbsrc.c`, `patch/scrobble.c`, `patch/setfiles.c`; registries and generated assets in `tools/pod_pages.py`, `tools/pod_ui.py`, `tools/pod_i18n.py`, `tools/pod.py`, `tools/pod_pins.py`, `tools/necode.py`; preview `tools/preview/preview_netease.py`.

NetEase Cloud Music streams directly from `https://interface.music.163.com` over Wi-Fi (no proxy),
opened from **Extras → NetEase Cloud Music** (`ACT_NEMUSIC`, window `m1plus_nemusic`). Rows and
queue records are separate from local/Subsonic libraries; cached audio, list cache and lyrics live
under `.m1plus/ne-audio/`, `ne-lists/` and `ne-lyrics/`. Custom windows are
`ui/m1plus_nemusic.bin` and `ui/m1plus_nelogin.bin`; Settings/Audio Quality/Cache are cards pages
`m1plus_neset`, `m1plus_netquality`, `m1plus_necache`.

## Quality

`patch/nequal.c` saves one digit `0`..`5` in `/mnt/data/m1plus/netease-quality` (Settings Files;
Reset All Settings removes it); missing/invalid reads as `3` (Lossless). **Audio Quality** opens
`m1plus_netquality` (`Standard`..`Master`, check on saved row); requests send that
`player/url/v1` level:

| Saved | Request value | Picker label |
|---|---|---|
| `0` | `standard` | Standard |
| `1` | `higher` | Higher |
| `2` | `exhigh` | Very High |
| `3` | `lossless` | Lossless (default) |
| `4` | `hires` | Hi-Res |
| `5` | `jymaster` | Master |

The server may return another `level`; `ne_level_label` maps `jyeffect`/**HD Effect**, `sky`/**Immersive**,
`vivid`/**Panorama**, `dolby`/**Dolby**, others as returned. Queue items keep returned level/type
and fresh URL (`ne_rec_level`); Now Playing Info Location appends its label; Settings shows the
requested level; failed/trial items are filtered before playback.

## Sign-in and account

`patch/nelogin.c` owns `m1plus_nelogin` (also **Account** in root "..."): black page, Sign In
navbar, white 288 px card at (16, 54) (`NEQR_CARD`, radius 18) with 270 x 270 QR at (9, 9): 6 px
modules, 37 modules, 24 px quiet zone, painted by `patch/necode.c` (QR Model 2 v5-L byte mode,
<=106 bytes; `https://music.163.com/login?codekey=<key>`), dark runs merged.

- With no saved `MUSIC_U`, opening starts `/api/login/qrcode/unikey` (`type=3`) in
  `KEY_LOADING`; a guard failure shows the reason with retry/import and sends nothing. The 250 ms
  page timer is removed in background and slows to 1 s with no UI/QR work while dark.
- `SHOW_QR` paints the card and "Scan with NetEase Cloud Music". One poll
  (`/api/login/qrcode/client/login`, `key=<unikey>&type=3`) runs at most every 2 s while idle:
  `801` stays, `802` `SCANNED`, `800`/180 s timeout `EXPIRED` clears the code,
  `-462`/`8821`/`8810` `BLOCKED`; a new key/expiry invalidates the old poll generation so late
  `803` cannot save cookies or bump auth.
- `803` needs non-empty `MUSIC_U`, merges the cookie whitelist (`MUSIC_U`, `__csrf`, `MUSIC_A`,
  `MUSIC_A_T`, `MUSIC_R_T`, `MUSIC_R_U`, `MUSIC_SNS`, `NMTID`), writes `/mnt/mmc/.m1plus/netease-cookie`
  atomically (<=2048 bytes, mounted card), increments auth and verifies the account; dropped/stale
  polls commit nothing. Failed verification shows the reason with Sign Out; unmounted saves fail
  (file read once the card mounts); a new `MUSIC_U` saves immediately, others every 60 s at most.
- **Import Cookie** reads `/mnt/mmc/.m1plus/netease-cookie-import.txt` (max 16 KiB, optional
  `Cookie:` prefix and `;` pairs), extracts those keys, verifies via `/api/nuser/account/get` and
  replaces the session/deletes the file only on success; rejected/unreadable/oversized files stay
  and show "Import failed" (or the guard/blocked reason).
- With a session the page shows nickname, VIP member/Standard and **Sign Out**. Confirming
  (`Sign out of NetEase Cloud Music?`) calls `/api/logout`, stops active playback, clears downloads,
  deletes `netease-cookie` and `.tmp`, resets the jar to fresh device cookies, increments auth and
  clears the list cache; closing the page does not drop this confirmed logout. **Refresh QR Code**/
  **Scan Again** starts a fresh key flow; import/retry stay on errors.
- The jar includes generated base device cookies (random `_ntes_nuid`, `deviceId`, `WNMCID`,
  `_ntes_nnid`, `NMTID` and fixed client cookies), created once from `/dev/urandom` and kept in
  `netease-cookie`. `netease-cookie`, the import file and `.m1plus/ne-art/` hold private data or
  fetched media in plain text; logs and toasts never print cookies or signed stream URLs.

## API worker

`patch/neapi.c` runs one detached serial worker on demand: 8-slot job/result queues, one request
at a time. Only the worker calls `net_perform`/curl/`pcjson`/`neparse`; UI takes via
`ne_api_take`/`ne_api_take_kind` (`NE_KIND_DL_URLS` for downloads). Requests are HTTPS POSTs with
cookie jar, `os=pc; appver=3.1.17.204416`, iPhone UA, `Referer: https://music.163.com`,
`NET_FAIL | NET_HTTPS | NET_NODOWNGRADE | NET_NOFOLLOW`, 10 s connect/25 s total (8 s scrobble),
`NE_JSON_MAX` 2 MiB, `NE_BATCH` 32 ids; redirects fail, cookies never cross hosts. Ids validate
before queueing; kill switch refuses guard/enqueue/step; `ne_api_drop` removes jobs/results and
cancels in-flight; URL form 4096 bytes. Key/poll strip login cookies (device stay); logout
identifies then clears the jar. Endpoints:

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
| Search | `/api/search/get` | `s=<query>&type=1/1000/10/100&limit=50&offset=<offset>` (paged); `result.songs`/`playlists`/`albums`/`artists[]`, `hasMore`/`more` |
| User playlists | `/api/user/playlist` | `uid=<id>&limit=50&offset=<offset>` (paged) |
| Playlist detail | `/api/v6/playlist/detail` | `id=<id>&n=1000` |
| Recently played | `/api/play-record/song/list` | `limit=1000` |
| Subscribed albums | `/api/album/sublist` | `limit=50&offset=<offset>` (paged) |
| Album subscribe | `/api/album/sub` | `id=<id>&t=1` |
| Album unsubscribe | `/api/album/unsub` | `id=<id>` |
| Album songs | `/api/v1/album/<id>` | no fields |
| Subscribed podcasts | `/api/djradio/get/subed` | `limit=50&offset=<offset>` (paged) |
| Discover podcasts | `/api/djradio/hot/v1` | `limit=30&offset=<offset>` (paged) |
| Podcast programs | `/api/dj/program/byradio` | `radioId=<id>&limit=50&offset=<offset>` (paged) |
| Stream URLs | `/api/song/enhance/player/url/v1` | `ids=<url-encoded json list>&level=<level>&encodeType=flac`; max 32 ids |
| Like | `/api/radio/like` | `alg=itembased&trackId=<id>&like=true|false&time=3` |
| Liked songs | `/api/song/like/get` | `uid=<uid>`; `ids[]` numeric/digit-string ids (0/invalid skipped; cap `NE_LIKES_SET_MAX` 8192) |
| Scrobble | `/api/feedback/weblog` | `logs=<url-encoded json>` (a startplay line then a play line) |
| Synced lyrics | `/api/song/lyric` | `id=<song id>&lv=1&kv=1&tv=-1`; `lrc.lyric` (empty/whitespace-only = no lyrics) |

Row parsing (`neparse.c`) bounds strings (`NE_ID` 32, `NE_TITLE`/`NE_SUB` 128, `NE_ART` 256,
`NE_URL_MAX` 512) and rows (`NE_ROWS_MAX` 1000, `truncated` when more or `trackCount > 1000`).
Chart rows map `/api/toplist` `list[]` to playlist rows (missing id/name skipped; invalid art
emptied; `artistToplist` ignored); artist rows join `alias[]` with `", "`, take `img1v1Url` then
`picUrl`, upgrade `http://` covers, skip malformed ids; `hotSongs` reuse song parsing, `hotAlbums`
album parsing with 4-digit UTC year from `publishTime`. Paged scopes: user playlists, subscribed
albums/podcasts, discover podcasts, programs, artist list/albums and search (30 rows for discover
podcasts/artist list/albums; 50 others). Search uses `result.songs`/`playlists`/`albums`/`artists[]`
and `hasMore`/`more` (playlist rows: `coverImgUrl`/`picUrl`, creator nickname or track count;
album rows: artist and cover; artist rows: alias and `img1v1Url`/`picUrl`); Recently Played
dedupes ids in order. Playlist rows carry `NE_ROW_LIKED`/`OWNED`/`SUBSCRIBED`;
`specialType == 5` first in Created; Created keeps owned rows, Subscribed keeps subscribed
non-owned rows by uid. URL answers keep `http(s)` URLs without controls/whitespace/userinfo/`|`/`{`/`}`/`#`,
under 512 bytes on NetEase hosts (`music.126.net`, `music.163.com`, `126.net`, `163.com`,
`netease.com`) with item code 200; trials filtered at playback. Results are claimed by
kind/generation; a full ring evicts the oldest; stale results drop on navigation/close/generation
change. `ne_auth_gen` increments on login/import/logout; `ne_api_cancel_all` drops queued
jobs/results. Errors map to `NE_NOWIFI`/`NE_NOCLOCK`/`NE_NOCERT`/`NE_CERT`/`NE_AUTH`/`NE_BLOCKED`
(301/account mismatch, `-462`/`8821`/`8810`)/`NE_ERR`; guard failures show that reason.

## Browsing (`m1plus_nemusic`)

`patch/nepage.c` paints one content view in `EVT_AFTER_PAINT`; a 250 ms timer (removed in
background; 1 s with no UI work while dark) clears expired lists, takes only its API kinds and
repaints (session timer drives `ne_play_step` while active, else page timer). The navbar has Back,
small title, "..." (`btn_more`) and Now Playing; `m1_fit` cuts translated titles to 296/156 px. The
8-frame stack holds `kind`, title, id/query, scroll, generation and artist
`area`/`type`/`initial`; **Back** closes a sheet/popup first, else pops, restores scroll/filters
and reloads (closing at root). Menu rows use the 24 px icon at x 16, text x 56, hairline and
chevron; cover rows use a 40 px tile at x 8, text x 56. Track rows use 20 px white title / 18 px
grey sub at `LIST_TITLE_Y`/`LIST_SUB_Y`, 64 px pitch, `VIP`/`TRIAL` badges and the `...` zone
opening the row sheet. Liked song rows (track/API-menu kinds) reserve 16 px and paint the 10 px
grey `sg_star` after the fitted title, except on Favorites; `np_likes_step` syncs likes and
repaints when `ne_likes_gen` changes. Play/Shuffle, scan/import and hidden controls follow shared
asset rules.

- **Roots**: logged out shows the large title, "Sign in to NetEase Cloud Music", **Scan with
  NetEase Cloud Music** / **Import Cookie** pills (open sign-in), **Cached Songs** and popup
  Scan/Settings, no account request. Logged in shows the account line (nickname clipped 190 px,
  VIP member/Standard right-aligned), **Recommendations**, **Charts**, **Artists**, **Search**,
  **Podcasts**, **My Music**, **Cached Songs** and popup **Account**, **Refresh Data** (reloads
  root), **Settings** and track-list **Download**; **Downloads** precedes Cached Songs while
  non-empty. **Search** opens the keyboard; signed out has no row. Account loads once per
  session; login/logout resets to root.
- **Settings** (`m1plus_neset`): both states open it; **Audio Quality** and **Cache** pickers note
  "Caches played songs on the card, up to 8 GB.".
- **Search** (signed in): Root row opens our keyboard with the last query; done pushes
  `NP_SEARCH_RESULTS` with sticky chips **Artists**/**Albums**/**Songs**/**Playlists** (16 px, 26
  high, 28 pitch, x 5..315, selected #1C1C1E rounded Play/Shuffle pill, #AAAAAA unselected,
  wrapped like Artists; default Artists). `/api/search/get` uses `type=1/1000/10/100`,
  `result.*` (50 paged, cap 1000); playlist row creator/track-count sub, album artist, artist
  alias. Categories cache publicly by `id=search-<category>-<fnv1a32(query)>`; switching clears
  rows/offset and drops old generation (fresh cache restores, else Loading), errors retry same
  type/offset, empty shows `No Results`. Result rows open existing pages; Back restores
  category. Only Songs shows Play/Shuffle (below chips) and Download; sheet/likes and `...` stay.
- **Cached Songs** (`NP_CACHED` → `NP_CACHED_ALBUMS` → `NP_CACHED_TRACKS`): local artist → album
  → song groups from `ne_cache_rows`, no API/spin; **...** has **Settings** / **Clear All**
  (non-empty root) / **Recent**, **Most Played**, **A–Z** (tick; shared across levels/Back, reset
  on reopen), ordering by `last_used`, `play_count` sum/count or case-insensitive name (`Unknown`
  last); counts and cached covers. Scoped Play/Shuffle follows sort order; song **Remove** updates
  groups; footer `N songs · M MB`.
- **Recommendations L1** (`NP_REC_L1`): **Recommended Playlists** (personalized; title and
  copywriter/count sub) and **Daily Recommendations** (recommended songs).
- **Podcasts L1** (`NP_POD_L1`): **My Subscriptions** (`djradio/get/subed`) and **Discover
  Podcasts** (`djradio/hot/v1`); a podcast opens programs (`dj/program/byradio`), playable id
  `mainTrackId` (or `mainSong.id`), never a direct URL.
- **My Music L1** (`NP_MY_L1`): **Favorites**, **Recently Played**, **Created Playlists**,
  **Subscribed Playlists**, **Albums**. **Favorites** opens the `specialType == 5` playlist: an id
  seen on a `/api/user/playlist` page opens its tracks directly; otherwise it shows Loading,
  requests page 0 (`uid`) and resolves the `NE_ROW_LIKED` row, opening tracks as title `Favorites`;
  errors show mapped status (tap retries), no row shows `No Results`; the
  Favorites list paints no row stars and prunes unliked rows when the liked set loaded (a failed
  unlike rolls back).
- **Charts L1** (`NP_CHART_L1`): static **Official Charts** / **Other Charts** (no API request)
  open a non-paged `/api/toplist` list: Official keeps fixed IDs `19723756`, `3779629`, `2884035`,
  `3778678` in order; Other excludes them. A chart row opens playlist tracks (same playback/likes);
  Back reloads the chart list, restores scroll and uses the list cache.
- **Artists** (`NP_ARTISTS`): non-sticky filters area (`-1` All, `7` Chinese, `96` Western, `8`
  Japanese, `16` Korean, `0` Other), type (`-1` All, `1` Male, `2` Female, `3` Group), initial
  (`-1` Popular, `65..90` A–Z, `0` #); 16 px chips, 26 high, 28 pitch, x 5..315, `label_chip_on`
  (#2C2C2E)/`label_chip_off` (#AAAAAA), `label_badge` 12 px. Area/type stretch multi-chip rows;
  initials wrap compactly. Rows start at `54 + sum(rows) * 28 + 2`: 52 px, 40 px cover x 8, name
  x 56, chevron/hairline. Paging `limit=30`, cap 1000; filter tap resets offset 0, clears rows,
  drops old generation and keeps other filters (reselect no-op); Back restores all three. Artist
  opens static L1 (`NP_ART_L1`): **Hot Songs** and **Albums**.
- **Artist pages**: **Hot Songs** (`NP_ARTIST_SONGS`) is a non-paged `/api/artist/<id>` track list
  with pills, badges, sheet, likes and `ne_play_start`. **Albums** (`NP_ARTIST_ALBUMS`) is a paged
  `limit=30` 64 px cover list with name/release year (blank if absent); tapping opens
  `NP_ALBUM_TRACKS`; its popup offers **Add to My Albums** (`/api/album/sub`) outside My Music →
  Albums and confirmed **Remove from My Albums** (`/api/album/unsub`) inside, toasting
  success/**Try Again** and clearing that cache. `ne_api_artists` refuses invalid filters.
- **Lists** (API levels): cache-first (List cache); miss shows `label_status` "Loading…" and
  `ne_spin`; empty "No Results", failure mapped status (tap retries). >1000-track playlists (or
  `NE_ROWS_MAX`) show **Showing first 1000 tracks** (charts: **Showing first 1000 charts**;
  Official keeps four rows without caption). Track lists show Play/Shuffle (`ne_play_start` at row
  or shuffle) in order; stale results drop after Back/close or generation replacement. Paged
  scopes fetch `limit/offset` (50; 30 for discover podcasts/artist list/albums) 160 px from the end
  or on short content, one at a time; rows append without clearing scroll, duplicates skip,
  Created/Subscribed empty pages auto-advance, footer shows `Loading…`/error (tap retries same
  offset). `hasMore`/`more` or a short page ends; cap 1000. Chart lists/hot songs are non-paged;
  `np_load`, Back and level changes start at offset 0 and restore clamped scroll; cached lists
  suppress paging while stale/refreshing/offline.
- **Cover files**: row art comes through `necover.c` into the tile (placeholder until it lands);
  menu rows use a bundled `pod_ic_*` icon.
- **Row menu / popup**: `rowmenu_bind_album` / `rowmenu_bind_popup` build the sheet and account
  popup. **Play Now** calls `ne_play_start`; **Like/Unlike** toggles `ne_like_toggle` for a browse
  row using `REC_ID = NE_LIKE_REC_ID` (`0x7e000000`) and song id in `REC_NAME`; the pending table
  keeps up to 8 and rolls back with "Try Again" on failure (unified with the account liked set;
  see Playback). The sheet adds **Download** (or Pause/Resume Download, Retry)/**Cancel Download** by
  state; its label uses `ne_rec_liked`; the
  first success shows on the page timer tick.

## List cache

`patch/nelist.c` caches API list pages under `/mnt/mmc/.m1plus/ne-lists/<fnv1a32(key)>.lst`
(atomic `m1_card_write`, card required): `M1NL2\t<first_n>\t<first_more>\t<more>\t<offset>\t<truncated>\t<row_count>\t<saved>\t<key>\n`
then tab-separated rows (`kind`, `flags`, `duration_ms`, `id`, `title`, `sub`, `album`, `art`);
control bytes become spaces, UTF-8 stays. Limits: 1 MiB/file, 256 files, 16 MiB total; saves trim
oldest mtime, remove stale `.lst.tmp` and cache scan counts/bytes; mutex-serialized.
Invalid/empty/wrong-key/corrupt files are deleted (miss); unreadable ones miss. No card/write failure writes;
separate from audio/cover caches and scans.

- **Key and owner**: key is `kind`, API scope, frame id (search id carries category + query),
  artist `area/type/initial`, plus `uid` for the seven account kinds (Recommended Playlists, Daily
  Recommendations, My Subscriptions, Recently Played, Created/Subscribed Playlists, Albums);
  public lists (Charts, Artists/Hot Songs/Albums, Podcasts Discover/Programs, Search, Playlist/Album
  Tracks) omit uid. Account/login/import persist `/ne-lists/owner`; a different owner clears the
  cache first. Account-key saves require a matching owner, so a page with no memory uid and no
  owner misses until account data arrives. Sign Out clears in `neapi`; the browsing page also
  clears when logged state turns false.
- **Open and refresh**: a hit fills rows/paging immediately (no Loading/spinner). A saved time
  within 300 s serves the cache without a request (paging stays on demand; **Refresh Data** forces
  page 0); older hits request page 0 in the background. Offline/guard or request failure keeps
  cached rows quietly; a miss keeps the Loading/error flow. A successful refresh is
  filtered/truncated like a first page then compared with cached `first_n`/`first_more`/`more`:
  equal keeps rows (including extra pages), scroll and file; different replaces rows, resets
  paging and rewrites cache. Empty cached rows are valid.
- **Paging**: while a cached view is stale/refreshing, `np_request_more` is suppressed so
  refresh/paging never race; equal refresh resumes, different restarts. A cached hit's offline
  paging guard error is quiet and retries after 30 s; a miss shows the error footer for tap retry.
  Next-page loads append deduplicated rows; saves defer 2 s and flush on
  leaving/background/close (failed saves stay dirty and retry), keeping `first_n`/`first_more`.
  Back/close/generation drop stale results; likes are not persisted.

## Covers

`patch/necover.c` stores general covers as `/mnt/mmc/.m1plus/ne-art/<fnv1a32>-250.jpg` or
`-500.jpg`; `ne_cover_get(url, big, path, cap)` returns `1` cached (with path), `0` queued, `-1`
invalid/non-HTTPS or 60 s backoff. HTTPS fetches (`NET_NODOWNGRADE`, no Cookie/Referer) use
`param=250y250`/`500y500` (`?` or `&`); one detached serial worker queues 8 covers, caps
512 KiB/2 MiB, rejects `text/html`, writes atomically (`m1_card_write`). A mounted card trims to
32 MiB/1024 files (oldest first); counts rescan once per boot and after crossing a limit;
background/dark/close drop queued general covers (cached stay). `ne_rec_cover`/`ne_rec_thumb` map
slot art to big/small files; cached slots use the cached cover, others `ne_cover_get`. Cached
covers use `/mnt/mmc/.m1plus/ne-cache-art/<fnv1a32(url)>.jpg`: one 500 px file per art URL shared
by entries (cached-target flag, separate backoff, 2 MiB cap, no `ne-art` trim).
`ne_cached_cover_get(url, path, cap)` mirrors `ne_cover_get`; missing 500 px covers copy across
without fetch; `ne_cached_cover_remove(url)` deletes one and `ne_cached_cover_prune(urls, n)`
drops unreferenced `.jpg`/`.jpg.tmp` at load. Dark While Playing requests the cached cover first.

## Offline cache

`patch/neaudio.c` owns the card audio cache, atomic index, LRU eviction and stream adoption.
`ne_cache_mode()/ne_cache_set(mode)/ne_cache_mode_key(mode)` back Settings > **Cache**
(`ACT_NECACHE`, picker `m1plus_necache`/`ACT_NECACHESET`: Playing default `1`, Off `0`);
`/mnt/data/m1plus/netease-cache` holds one digit (Settings Files; missing/invalid/old `2` read
While Playing); mode changes save, disable the tap and keep files.

- **Files and index**: `/mnt/mmc/.m1plus/ne-audio/<song_id>.<ext>` (safe ASCII id, lowercased type
  sanitized 1..7 chars or `mp3`). `index` (`M1NA2 <next_seq>`, tab-separated `last_used`,
  `saved_seq`, `size`, `duration_ms`, `song_id`, `title`, `sub`, `album`, `art`, `level`, `type`,
  `play_count`; max 2048 entries/2 MiB) rewrites via `m1_card_write`; old `M1NA1` loads with
  `play_count = 0` and upgrades; malformed/duplicate lines, missing/mismatched entries and
  bad/oversized headers drop; read/OOM failure keeps files; valid loads remove orphan
  `.part`/audio/covers/temp; failed rewrite deletes the new file. `ne_cache_*` runs on the UI
  thread; unmounted card reads empty and deletes nothing. Lazy touches flush every 60 s
  (stop/background/mode change force; adoption writes once); direct touches write at once; failed
  writes retry after 5 s.
- **Capacity**: `NE_AUDIO_MAX` 8 GiB, `NE_AUDIO_FILE_MAX` 512 MiB, `NE_AUDIO_MAX_ENTRIES` 2048;
  complete files, stream `.part` and download parts share 8 GiB while the stream control keeps
  `NET_RESERVE_KB` (32 MiB); downloads shrink and refund stream budget. `cache_make_room` tracks
  total, swap-dropping lowest `last_used` then `saved_seq`, protecting current/queue ids; no
  candidate refuses. `ne_cache_rows` heapsorts; sequences persist monotonically.
- **Adoption**: `ne_cache_adopt_stream(meta, url, done, part, done_path)` checks `.done`,
  URL/hash/generation, known size, `.part` length, duplicate and first 32 bytes after whitespace
  (`<`/`{`/`[` rejected); `ne_cache_adopt_download(meta, part)` likewise. `cache_make_room`
  evicts, `rename` moves, `fsync` flushes (`net_sync_dir`), index saves actual size and
  `ne_cached_cover_get` requests the cover; failures delete part/done (refunding stream budget)
  and failed index saves delete the final file. A short `.done` retries a few ticks.
  `ne_cache_cancel` clears the saved id and disables the tap. Drop/remove/evict/missing cleanup
  calls `ne_cached_cover_remove` unless another entry shares `art`. UI state lives in `.scratch`;
  the tap touches no stock state.
- **Playback modes** (`patch/neplay.c`): slots add cache flags/path/metadata; cached starts
  work offline (`ne_rec_size`/`ne_rec_level`, URL keep-alive skips local hits); all-cached starts
  need no Wi-Fi, uncached targets offline keep "Connect to Wi-Fi first".
  - **While Playing**: stream uncached rows while hciplayer's read-only tap copies played bytes
    via the control file into `ne-stream/*.part` ([Stream cache](streamtap.md)); complete EOF
    `.done` is auto-adopted, switching row/slot to it; reused watch entries adopt/clean;
    skipped/stopped partials clean up on disable.
  - **Off**: lists play cached rows, stream uncached rows remotely with no tap/new cache; played
    cached rows advance LRU; Cached Songs uses `ne_play_start_cached`.
  - Stop, logout, mode/source changes, Radio start, kill switch and session deactivation flush
    lazy LRU, disable tap and clear partials.
- **Cached Songs**: Browsing above reads `ne_cache_rows` (max 2048).
- **Isolation**: session records stay server tracks even with a cache `REC_PATH`.
  `sbs_playing_stream` is true for `ne_rec_ours`/cache paths; `sbs_play_record`/`recent_note` skip
  HTTP/NetEase/cache paths; `scrobble_started`/`scrobble_note` are non-local (no log, listens or
  Queue History); online scrobbles still call `ne_api_scrobble`; dot folders skipped by
  `m1_scan_dir`.

## Downloads

`patch/nedl.c` owns the explicit offline download queue (`NE_DL_MAX` 500 entries). A track row
sheet adds **Download**/**Pause Download**/**Resume Download**/**Retry**/**Cancel Download** by
state; a track list popup **Download** queues every playable row; root **Downloads** (before
Cached Songs while non-empty) opens `NP_DOWNLOADS` showing `Waiting`, `Downloading N%`,
`Paused`/`Failed: <reason>` with the same actions. Adding skips cached/queued ids and toasts
"Downloading 1 song"/"Downloading %d songs".

- **Queue and resume**: state persists in `/mnt/mmc/.m1plus/ne-dl/index` (`M1DL1 1`, atomic
  `m1_card_write`; active reloads as queued via `ne_dl_boot` after the boot guard accepts payload).
  One worker runs one transfer; `ne_dl_step` on the UI timer takes `NE_KIND_DL_URLS` fresh URLs at
  saved quality, starts the worker, updates progress and adopts completions. Files stay outside
  `ne-audio`: `<song_id>.part` and `.part.etag` (`NEDLRS1\0` record: song id and quoted/unquoted
  ETag). Resume needs ETag: sends `Range: <offset>-`/`If-Range`; matching 206 continues;
  200/416/bad headers/ETag mismatch/changed size or type restarts from zero. Pre-body failures
  keep part/ETag; partial failures keep `.part` for Retry; Pause keeps and Resume continues;
  Cancel deletes both; complete part adopts via `ne_cache_adopt_download` into normal `ne-audio`
  index/cover/LRU. Corrupt index keeps partial files; valid empty 8-byte index loads empty and
  cleans orphans. Guard failures (`NE_NOWIFI`/`NE_NOCLOCK`/`NE_NOCERT`) keep queued and retry
  after 5 s; cancel/re-add/pause keeps new state when an old worker exits; unknown-size resumes
  cap at `NE_AUDIO_FILE_MAX` including offset.
- **Quota and guards**: `.part` bytes and known remaining size share 8 GiB `NE_AUDIO_MAX`/512 MiB
  `NE_AUDIO_FILE_MAX` with cache/stream; `ne_cache_download_cap` evicts unprotected LRU for room
  and refuses otherwise ("Card is full"); 32 MiB `NET_RESERVE_KB` floor checked before start;
  card operations need mounted card; `ne_cache_clear`/eviction leave `.part` files; kill switch
  pauses active transfer and blocks new starts; Sign Out (`ne_dl_clear`) clears queue/parts;
  completed downloads stay isolated (no library/history/scrobble/Subsonic writes).

## Playback

`patch/neplay.c` bridges NetEase songs to the stock player without touching stock's queue format.
A session is a bounded `.scratch` table (freed at end) with stable slot ids:
`NE_REC_ID_BASE = 0x60000000`, slot stride `0x100000`, rotated base per session; up to
`NE_QUEUE_MAX = 500` rows. Each slot keeps song id, title, artist, album, art URL (`NE_ART`),
resolved URL (`NE_URL_MAX` 512), cache path/local flags, level, type, size, expiry and like state.
`ne_rec_ours(rec)` recognizes only records whose `REC_ID` belongs to the active session (checked
without the session lock while inactive).

- **Start**: `ne_play_start(rows, n, start, shuffle)` (and `ne_play_start_cached`) rejects on the
  kill switch or unmounted card; an uncached target with no Wi-Fi keeps "Connect to Wi-Fi first"
  (toast or `-1`), cached starts work offline. It keeps <= 500 candidates from `start` wrapping in
  order, fills cache hits and copies metadata; uncached rows ask `ne_api_urls` for the first 8-row
  window at saved quality, later rows stay pending placeholders (empty `REC_PATH`) until refresh.
  Trial/invalid URLs are excluded; none leaves "Could not prepare stream queue" with no page.
  Resolved windows apply Play (order) or Shuffle (`MODE_SHUFFLE`), set `G_CLASS_TYPE =
  CLASS_ALL_SONGS`, compute target by stable `REC_ID` and call `pod_start_player(queue, target,
  CLASS_ALL_SONGS)` with a deep-copied `stSongInfo` deque. Records keep title/artist/album,
  generated `REC_NAME`, `REC_PATH` (fresh URL or cache path), stable `REC_ID` and zeroed numeric
  fields. A new generation, stop, other source or kill switch drops preparation (no toast for a
  legitimate source change).
- **Session timer**: a timer (500 ms playing/preparing/Hook 51, 1 s paused, 5 s dark) runs only
  while preparing or active (`ne_play_step`) and is the only driver while armed. It takes
  `NE_KIND_URLS`/`NE_KIND_LIKE`/`NE_KIND_LIKES`/`NE_KIND_SCROBBLE` (lyric step: `NE_KIND_LYRIC`),
  keeps the session while any NetEase `REC_ID` remains in the live queue through pause/stop, and
  ends it (freeing slots/pending entries, stopping the timer) when another source replaces the
  queue, all NetEase rows disappear, Radio starts (`rd_running`) or the kill switch is present;
  `ne_play_stop` ends it explicitly.
- **URL keep-alive**: while playing (or Hook 51's target, even paused), the timer refreshes the
  next 8 future slots (2 dark) that are pending or older than `min(expi_sec * 500 ms, 600000 ms)`
  via `ne_api_urls`, nearest first (<= 32), one in flight, >= 1.5 s apart; failed/429 backs off
  3/8/20/60 s, 301 stops and asks to sign in. Each tick applies `NE_APPLY_MAX = 4` replacements
  by `REC_ID` and live queue index via `pod_queue_replace_netease` (swapping path/name; cancelling
  preload when `pos + 1` changes). Missing rows, the playing row and old generations are ignored;
  a missing/trial refresh removes via `pod_queue_remove_netease` and skips ahead; replacing old
  URLs drops stock gapless preload.
- **Hook 51** (`ne_start_playqueue`, stock `start_playqueue` `0x4e4c00`; pinned in
  `tools/pod_pins.py` `START_PLAYQUEUE` / prologue `(0x3c1c0052, 0x279c3950, 0x0399e021)`;
  trampoline `tools/pod.py` `stock_start_playqueue_trampoline` at `START_PLAYQUEUE + 12`): with
  kill switch, invalid index, non-NetEase row, local cached row or fresh URL it runs stock
  unchanged. For a stale/DIRTY remote row it records `(hook_gen, expected REC_ID, deadline 5 s)`,
  forces URL refresh and returns `1`; the UI timer finds that `REC_ID` in the live queue, calls
  the trampoline with its current index and notifies Queue (`queuepage_netease_jump_complete`)
  when fresh. Invalid/trial targets are removed and jump ahead immediately. Failure/expiry clears
  the wait and toasts "Try Again"; Radio start, source change and cancel/stop clear it. Hook 51
  only reads and takes the session lock; it never calls UI.
- **Hook 16** (`rd_start_player`, stock `mclStartPlayer` `START_PLAYER`, pinned in `tools/pod.py`):
  stops Radio for local music, clears Radio failure markers and calls `so_started()` before stock
  `start_player` (used by Radio hand-over, Card Script, song ops).
- **Scrobble**: the UI timer accumulates continuous play seconds; after 30 s it requests
  `ne_api_scrobble(song_id, gen)` (two `/api/feedback/weblog` posts, startplay then play), once
  per play and >= 10 s after the previous report; pause/switch resets. Failure is silent with no
  local history/URL/cookie. `scrobble.c` treats it non-local (`sc.local = 0`): the log line holds
  only title/artist/album and writes no listens or Queue History (`sbs_play_record` skips streams).
- **Likes**: `NE_KIND_LIKES` (`ne_api_likes(uid, gen)`, `/api/song/like/get`) loads liked ids
  (`ne_parse_likes`, deduped, up to `NE_LIKES_SET_MAX` 8192) into an open-addressed `neplay` hash
  set (0/tombstone slots). `ne_likes_need(uid)` fetches once when unloaded, idle and
  `ne_like_pending() == 0`; failures back off 30 s, stale fetches (a toggle happened during them)
  are discarded and retried once pending clears, dropped pending fetches time out after 60 s;
  kill switch/no Wi-Fi sends nothing. `ne_liked`/`ne_rec_liked` treat unknown as not liked; slots
  initialize `liked` from the set; auth-generation changes clear set, pending, uid and retry state.
  `ne_like_toggle` updates set/slots/browse rows optimistically, queues `/api/radio/like`
  (`like=true|false`), and rolls matching state back with "Try Again" on immediate or API failure
  (separate 8-entry playback/browse pending tables; browse rollback survives session end).
  `ne_likes_gen` bumps on visible changes so the page repaints. Offline/blocked or with no slot it refuses.

## Lyrics

`patch/nelyric.c` fetches line-synced lyrics through the API worker (`ne_lyric_step`): requested
by hook 49 (`.lrc`), the visible lyrics page, or dark While Playing; clearing the wish stops
retries. A cache hit at `/mnt/mmc/.m1plus/ne-lyrics/<fnv1a32>.lrc` (hook 49, UI thread) needs no
request; else `ne_api_lyric` queues `NE_KIND_LYRIC` to `/api/song/lyric`. Worker decodes
`lrc.lyric` to UTF-8 keeping line feeds, rejects whitespace/missing as `NE_NOLYRICS`, caps 65,532
bytes before the 3-byte BOM (stock reader 64 KiB), writes atomically (`m1_card_write`, mounted
card). `ne_lyric_trim` keeps max 2048 files/128 MiB, deleting the oldest half (looping mtimes,
never the just-written file via `ne_lyric_trim_keep`); without card retries without queueing/cache.

- **States and retries**: `NE_NOLYRICS`/`NE_AUTH`/`NE_BLOCKED` mark done for that play (no
  cache/retry until track change; stock's "No lyrics" stays); network/guard/cert/cache-write
  errors retry after 5, 15, then 60 s while guard allows. Generation/song id ignore late results;
  a late success for the playing song reloads from cache.
- **Reading and reload**: hook 49 serves the cache path to stock's local `.lrc` reader for a
  NetEase session record (no embedded-tag/online-art; kill switch keeps stock), so
  [lyrics](lyrics.md) handles highlighting, scrolling, seek, full-screen and fallback; a fetched
  result for the playing song reloads as after a downloaded lyric (`mclLoadExLyric()`,
  `force_refreshflag = 1`, `ly_reload()`).
- **Scope**: only line-synced `lrc.lyric`; `tlyric`/word-level ignored. Cache holds text only (no
  cookie/URL) and is never a library `REC_PATH`.

## Shared playback UI and isolation

NetEase queue records have positive `REC_ID`s (unlike Subsonic's negative queue-map ids), so
each shared surface checks `ne_rec_ours` before Subsonic/local paths:

- **libsrc**: `ls_rec_server` covers NetEase/Subsonic; `ls_rec_cover` serves NetEase via
  `ne_rec_cover` as `file://<path>` (`*server = 1`, no Subsonic/album cache) for Mini bar, lock
  screen, Vinyl and Control Center.
- **Now Playing**: `np_cover_file` uses `ne_now_cover` (`ne_rec_cover`, NULL while uncached);
  `np_server_art`/`np_on_art_paint` draw it for positive NetEase ids; `np_prefetch` asks once for
  the next cover; `np_is_server` stays Subsonic-only, `np_is_ne` identifies NetEase. Favourite
  style follows `ne_rec_liked`; `np_on_fav` calls `ne_like_toggle` and returns `RET_STOP` (stock
  favourite never runs). File Size uses `ne_rec_size` (`N.NN MB`/"Unknown"); Location shows
  `NetEase Cloud Music (<short song id>)` + `, <level>` via `ne_rec_level` (no URL/token).
- **Big cover / Queue page**: `bc_server`/`qp_srv` include NetEase; `bc_server_art` uses
  `ne_rec_cover` (no worker/fallback) and waits for a pending file; Queue tiles/header use
  `ne_rec_thumb` (never album cache); liked NetEase Up Next rows paint the grey star from
  `ne_rec_liked` (header/History/Subsonic/local rules unchanged).
- **Control Center**: `cc2_server` includes NetEase, hides the star and prevents
  `checkFavExist`/myfav writes (`cc2_on_fav` returns early).
- **More sheet / Online Art**: `pm.srv` disables **Find Cover & Lyrics**; `sbs_playing_stream`
  refuses Add/Delete for NetEase/cache records; `onlineart.c` refuses NetEase records and
  `http(s)` paths (`ne_rec_ours`/`sbn_http_url`), with no local album key/folder to write.
- **Play history**: hook 28 (`sbs_play_record`) skips `http(s)`, NetEase session records and
  cache paths, so they never enter `recentplay`/`oftenplay`; `recent_note` and `scrobble.c`
  exclude them from Home, local scrobble log, listens and Queue History.

## Limits and known limitations

- Lists: at most 1000 rows/tracks (`NE_ROWS_MAX`), truncated; paged scopes fetch 50-row pages
  (30 for discover podcasts/artist list/albums), deduplicate and stop at 1000; playlist detail
  refills in 32-id batches; chart and artist hot-song lists are non-paged. Artist filter
  changes/Back reload `/api/v1/artist/list` at offset 0 with saved filters (cached per key).
  Search is paged 50 rows per category (`type=1/1000/10/100`, category+query hash). Leaving, Back
  or closing cancels old jobs and matching in-flight requests.
- Queue: at most 500 NetEase tracks per start (`NE_QUEUE_MAX`); 512-byte URLs, 2 MiB JSON, 32
  ids/batch, 512 KiB/2 MiB covers, 8 queued covers, 32 MiB cover cache, 2048 lyrics / 128 MiB
  lyrics; list cache 1 MiB/file, 256 files, 16 MiB; page stack 8 frames.
- Likes: max 8192 ids (hash table 16384 slots; ids beyond the cap are ignored), not persisted;
  Favorites resolves only page 0 of `/api/user/playlist` (a liked playlist beyond it is not found);
  loading/failure shows no liked marks; risk-controlled songs can still fail Like (`524/405`).
- Offline cache: 8 GiB shared with download `.part`, 512 MiB/file, 2048 entries, 2 MiB index,
  32 MiB reserve; downloads cap 500 entries; files stay out of the library and survive Sign Out.
- Only plain HTTPS form POST endpoints are used; quality is a request preference, returned level
  shown on Info.
- Stream URLs expire; the session timer refreshes only while playing (or Hook 51's target, even
  paused), prefetching 8 queue rows (2 dark); preparation fetches 8. A stale row waits up to 5 s,
  then toasts "Try Again"; replacing the next URL cancels stock gapless preload.
- NetEase playback/cached files never enter local library, Favorites, Recently Played,
  recentplay/oftenplay, Queue History or listening history. Verification is the Unicorn harness
  with scripted servers, not real-device timing, audio continuity, long URL keep-alive or
  download throughput; one transfer runs at a time.
- `netease-cookie` and the import file are plain text on the card; the import file is removed only
  after verified import. Signing out deletes the cookie but not network logs; cached audio remains
  until evicted/removed.

## Possible improvements

- Keep response compatibility/quality fallback; hardware-check playback, URL rotation,
  throughput/Bluetooth timing; lyrics line-synced, downloads serial, stream rows out of gapless
  preload, queues capped at 500.

**Known gaps:** partial downloads resume only while running and after boot reload; list cache
trims by mtime; liked set is memory-only per account.
