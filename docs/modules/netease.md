# NetEase Cloud Music

**Sources:** `patch/necode.c` / `necode.h` (QR encoder), `patch/neparse.c` / `neparse.h` (JSON, rows, artist/hot-song/album scopes and cookie helpers), `patch/neapi.c` / `neapi.h` (worker, session and artist list/albums forms), `patch/nequal.c` / `nequal.h` (quality), `patch/nelogin.c` / `nelogin.h` (sign-in/account page), `patch/nepage.c` / `nepage.h` (browse root, artist filters/levels and row sheet), `patch/nelist.c` / `nelist.h` (list cache), `patch/necover.c` / `necover.h` (cover cache), `patch/neaudio.c` / `neaudio.h` (offline audio cache, index, eviction and download worker), `patch/neplay.c` / `neplay.h` (playback bridge, cache modes, URL keep-alive, Hook 51/16, likes and scrobble calls), `patch/nelyric.c` / `nelyric.h` (synced lyric fetch and cache); shared-UI branches in `patch/m1plus.c`, `patch/libsrc.c`, `patch/nowplaying.c`, `patch/bigcover.c`, `patch/queuepage.c`, `patch/pulldown.c`, `patch/playmore.c`, `patch/onlineart.c`, `patch/lyrics.c`, `patch/radio.c`, `patch/recent.c`, `patch/sbsrc.c`, `patch/scrobble.c`, `patch/setfiles.c`; registries and generated assets in `tools/pod_pages.py`, `tools/pod_ui.py`, `tools/pod_i18n.py`, `tools/pod.py`, `tools/pod_pins.py`, `tools/necode.py`; preview `tools/preview/preview_netease.py`.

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

The server may return another `level` (for example `jyeffect` for a Master request).
`ne_level_label` maps `jyeffect` to **HD Effect**, `sky` **Immersive**, `vivid` **Panorama** and
`dolby` **Dolby**; other values show as returned. Queue items keep the returned level/type and
fresh URL (`ne_rec_level`); Now Playing Info Location appends its label. Settings shows the
requested level; failed/trial items are filtered before playback.

## Sign-in and account

`patch/nelogin.c` owns `m1plus_nelogin` (also **Account** in the root "..." popup): black page,
Sign In navbar, white 288 px rounded card at (16, 54) (`NEQR_CARD`, radius 18) with a 270 x 270
QR view at (9, 9): 6 px modules, 37 modules, 4-module (24 px) quiet zone, painted by
`patch/necode.c` (QR Model 2, version 5, level L, byte mode, up to 106 bytes;
`text = https://music.163.com/login?codekey=<key>`), dark runs merged into rectangles.

- With no saved `MUSIC_U`, opening starts `/api/login/qrcode/unikey` (`type=3`) in
  `KEY_LOADING`; a guard failure shows the reason with retry/import and sends nothing.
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
- With a session the page shows nickname, VIP member/Standard and **Sign Out**. Sign Out asks
  (`Sign out of NetEase Cloud Music?`); Yes calls `/api/logout`, stops active playback, deletes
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
takes results with `ne_api_take` (page commands) or `ne_api_take_kind`, so playback and pages
never consume each other's results. Requests are HTTPS POSTs (form fields `post`/`post_len`)
with the jar cookie header, `os=pc; appver=3.1.17.204416`, iPhone user agent,
`Referer: https://music.163.com`, `NET_FAIL | NET_HTTPS | NET_NODOWNGRADE | NET_NOFOLLOW`,
10 s connect/25 s total, `NE_JSON_MAX` 2 MiB, base `https://interface.music.163.com`, `NE_BATCH`
32 ids; redirects are errors and cookies never go to a new host. Key/poll strip saved login
cookies (device cookies stay); logout identifies the session before clearing the jar. Endpoints:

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
playlists, subscribed albums/podcasts, discover podcasts, podcast programs and artist
list/albums (30 rows for discover podcasts/artist list/albums; others 50). Recently Played is
deduplicated by id in first-seen order. Playlist rows carry grouping bits (`NE_ROW_LIKED`,
`NE_ROW_OWNED`, `NE_ROW_SUBSCRIBED`); `specialType == 5` (liked) is placed first in Created
Playlists; Created keeps owned rows, Subscribed keeps subscribed rows not owned by the account
(using uid when present). URL answers keep only `http(s)` URLs without `|` or `}` under 512
bytes with any present item code 200; trial items are marked and filtered at playback. Results
are claimed by kind and request generation; a full ring evicts the oldest and stale page/login
results drop on navigation/close or generation replacement. `ne_auth_gen` increments on
login/import/logout; `ne_api_cancel_all` drops queued jobs and pending results. Errors map to
`NE_NOWIFI`, `NE_NOCLOCK`, `NE_NOCERT`, `NE_CERT`, `NE_AUTH`, `NE_BLOCKED`
(301/account mismatch and `-462`/`8821`/`8810`) or `NE_ERR`; a guard failure opening the logged
account view shows that reason instead of blank.

## Browsing (`m1plus_nemusic`)

`patch/nepage.c` paints one content view in `EVT_AFTER_PAINT`; a 250 ms timer clears expired
lists, takes only its API kinds and repaints. The navbar has Back, small title, "..." capsule
(`btn_more`) and Now Playing; large/small titles use `m1_fit` to cut translated titles to
296/156 px with an ellipsis. The 8-frame level stack holds `kind`, title, id, scroll, generation
and artist `area`/`type`/`initial`. Opening a row pushes a frame; **Back** closes an open
sheet/popup first, otherwise pops a frame, restores scroll (and artist filters) and reloads the
level, closing at root. Menu rows use the 24 px icon at x 16 and text x 56 with hairline and
chevron; cover rows (charts, artists/albums, playlists, podcasts, tracks) use a 40 px tile at
x 8 and text x 56. Track rows use 20 px white title / 18 px grey sub at `LIST_TITLE_Y` /
`LIST_SUB_Y`, 64 px pitch, `VIP`/`TRIAL` badges and the `...` rowmenu zone opening **Play Now** /
**Like** or **Unlike**. Play/Shuffle, scan/import and hidden controls use shared asset rules
(hidden/insensitive together).

- **Logged-out root**: large title, "Sign in to NetEase Cloud Music", **Scan with NetEase Cloud
  Music** / **Import Cookie** pills (both open sign-in) and **Cached Songs**; no account request.
  The "..." popup offers Scan and **Settings**.
- **Logged-in root**: large title, account line (nickname clipped to 190 px, VIP member or
  Standard right-aligned) and six rows: **Recommendations**, **Charts**, **Artists**, **Podcasts**,
  **My Music**, **Cached Songs**. The popup offers **Account** (sign-in), **Refresh Data** (reloads
  account/root) and **Settings**. Account is requested once per page/session change ("Loading…"
  while pending); login/logout resets to root.
- **Settings** (`m1plus_neset`): the popup's **Settings** row opens this cards page in both
  states; **Audio Quality** and **Cache** open their pickers with the note "Caches played songs
  on the card, up to 2 GB.".
- **Cached Songs** (`NP_CACHED`): local rows sorted by `last_used`, no API/spin, cached-cover
  tiles; Play/Shuffle and shared sheet (Offline cache).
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
- **Artists** (`NP_ARTISTS`): three non-sticky filter rows: area All `-1`, Chinese `7`, Western
  `96`, Japanese `8`, Korean `16`, Other `0`; type All `-1`, Male `1`, Female `2`, Group `3`;
  initial `Popular` `-1` (default), `A`–`Z` `65..90`, `#` `0`. Chips: 16 px text, 26 px height,
  28 px pitch, 2 px gaps, x 5..315. Area/type labels use 4 px minimum padding, wrap and stretch
  each multi-chip line to fill the width (singletons compact; some area rows wrap to two lines);
  initials use 12 px padding with compact left-aligned wrapping. Selected chips paint a #2C2C2E
  pill (white `label_chip_on`), others #AAAAAA (`label_chip_off`), both 16 px; `label_badge`
  stays 12 px for VIP/TRIAL badges without mutating paint styles. Artist rows start at
  `54 + (area_rows + type_rows + initial_rows) * 28 + 2`: 52 px single-line rows, 40 px square
  avatar at x 8 (cover cache/placeholder), name x 56, chevron/hairline; loading, "No Results",
  error, retry footer, scroll and paging use that top. Paging is `limit=30` with `initial`,
  cumulative rows capped at 1000. A filter tap resets offset 0, clears rows, drops the old
  generation and keeps the other two filters; reselecting is a no-op. Back restores all three
  filters. An artist opens static L1 (`NP_ART_L1`) titled with its name: **Hot Songs**
  (`pod_ic_songs`) and **Albums** (`pod_ic_albums`).
- **Artist pages**: **Hot Songs** (`NP_ARTIST_SONGS`) is a non-paged track list from
  `/api/artist/<id>` with Play/Shuffle pills, VIP/TRIAL badges, row sheet, likes and
  `ne_play_start`. **Albums** (`NP_ARTIST_ALBUMS`) is a paged `limit=30` two-line 64 px list of
  40 px covers with album name and release year (blank if absent); tapping opens
  `NP_ALBUM_TRACKS`. `ne_api_artists` refuses invalid filter codes; song/album paths URL-encode
  the id.
- **Lists** (API levels): cache-first (see List cache); a miss requests on load with
  `label_status` "Loading…" and spinner `ne_spin`. Empty lists show "No Results", failure the
  mapped reason (guard/CA/auth/blocked or "Can't connect"); tapping the status retries. A playlist
  > 1000 tracks (or cut to `NE_ROWS_MAX`) shows **Showing first 1000 tracks**; a chart cut shows
  **Showing first 1000 charts** (Official Charts keeps four rows without caption). Track lists
  show Play/Shuffle pills (`ne_play_start` at the selected row or shuffle); row taps start in
  order. Failed/pending results are ignored after Back/close or generation replacement. Paged
  scopes fetch `limit/offset` pages (50 rows; 30 for discover podcasts/artist list/albums); the
  timer requests the next page within 160 px of the end or when content is shorter than a screen,
  one at a time. Rows append without clearing rows/scroll, duplicate ids skip, filtered
  Created/Subscribed pages auto-advance on empty pages, and the footer paints `Loading…` or the
  mapped error; tapping retries the same offset. `hasMore`/`more` or a short page ends paging;
  cumulative rows stop at 1000. Chart lists and artist hot songs are non-paged, no footer;
  `np_load`, Back and level changes reload from offset 0 and restore saved scroll, clamped when
  catch-up fails or ends short. Cached lists suppress paging while stale/refreshing.
- **Cover files**: row art (`https://...`) is fetched through `necover.c` and decoded into the
  tile with a placeholder until it lands; menu rows show a bundled `pod_ic_*` icon.
- **Row menu / popup**: `rowmenu_bind_album` / `rowmenu_bind_popup` build the sheet and account
  popup. **Play Now** calls `ne_play_start` for that row; **Like/Unlike** optimistically toggles
  `ne_like_toggle` for a browse row using temporary `REC_ID = NE_LIKE_REC_ID` (`0x7e000000`) with
  the song id in `REC_NAME`; the pending table keeps up to 8 browses and rolls back with "Try
  Again" on failure. The sheet label uses `ne_rec_liked`; the first successful toggle appears
  after the page timer runs.

## List cache

`patch/nelist.c` caches API list pages under `/mnt/mmc/.m1plus/ne-lists/<fnv1a32(key)>.lst`
(atomic `m1_card_write`, card required). Files start with
`M1NL1\t<first_n>\t<first_more>\t<more>\t<offset>\t<truncated>\t<row_count>\t<key>\n` then
tab-separated rows (`kind`, `flags`, `duration_ms`, `id`, `title`, `sub`, `album`, `art`);
control bytes save as spaces, UTF-8 bytes stay. Limits: 1 MiB/file, 256 files, 16 MiB total;
saves trim oldest mtime and remove stale `.lst.tmp`. A mutex serializes calls; invalid,
oversized, wrong-key or corrupt files are deleted (cache miss). No card or write failure stays
memory-only; separate from audio/cover caches and scans.

- **Key and owner**: key is `kind`, API scope, frame id, artist `area/type/initial`, plus `uid`
  for the seven account kinds (Recommended Playlists, Daily Recommendations, My Subscriptions,
  Recently Played, Created/Subscribed Playlists, Albums); public lists (Charts, Artists/Hot
  Songs/Albums, Podcasts Discover/Programs, Playlist/Album Tracks) omit uid. Account responses and
  login/import persist `/ne-lists/owner`; a different existing owner clears the cache first.
  Account-key saves require a matching owner, so a page with no memory uid and no owner is a miss
  until account data arrives. Sign Out clears in `neapi`; the browsing page also clears when
  logged state turns false.
- **Open and refresh**: a hit fills rows/paging immediately (no Loading/spinner) and still
  requests page 0 in the background. Offline/guard or request failure keeps cached rows quietly
  (no error); a miss keeps the Loading/error flow. A successful refresh is filtered/truncated like
  a first page then compared with cached `first_n`/`first_more` rows and `more`: equal keeps cached
  rows (including extra pages), scroll and file; different replaces rows, resets paging and
  rewrites cache. Empty cached rows are valid.
- **Paging**: while a cached view is stale/refreshing or offline, `np_request_more` is suppressed,
  so refresh and paging never race and no error footer appears. Equal refresh resumes cached
  paging; different refresh restarts from the new first page. Loading a next page appends
  deduplicated rows and rewrites the full loaded list, keeping `first_n`/`first_more`.
  Back/close/generation rules still drop stale results. Likes are not persisted.

## Covers

`patch/necover.c` stores general covers as `/mnt/mmc/.m1plus/ne-art/<fnv1a32>-250.jpg` or
`-500.jpg`. `ne_cover_get(url, big, path, cap)` returns `1` cached (writing path), `0` queued,
`-1` invalid/non-HTTPS or 60 s backoff. HTTPS fetches (`NET_NODOWNGRADE`, no Cookie/Referer) use
`param=250y250`/`500y500` (`?` or `&`); one detached serial worker queues 8 covers, caps
512 KiB/2 MiB, rejects `text/html` and writes atomically (`m1_card_write`). A mounted card trims
to 32 MiB (oldest first); `ne_cover_get` needs the card. `ne_rec_cover`/`ne_rec_thumb` map slot
art to big/small files; cached slots use the cached cover, others `ne_cover_get`.
Cached song covers use `/mnt/mmc/.m1plus/ne-cache-art/<fnv1a32(url)>.jpg`: one 500 px file per
cached art URL, shared by entries, via the same worker (cached-target flag, separate backoff,
2 MiB cap, no `ne-art` trim). `ne_cached_cover_get(url, path, cap)` mirrors `ne_cover_get`;
`ne_cached_cover_remove(url)` deletes one file and `ne_cached_cover_prune(urls, n)` drops
unreferenced `.jpg`/`.jpg.tmp` at load.

## Offline cache

`patch/neaudio.c` owns the card audio cache, atomic index, LRU eviction and one detached serial
HTTPS download worker. `ne_cache_mode()`, `ne_cache_set(mode)` and `ne_cache_mode_key(mode)`
back Settings > **Cache** (`ACT_NECACHE`) and its check picker `m1plus_necache`
(`ACT_NECACHESET`: While Playing default `1`, Before Play `2`, Off `0`);
`/mnt/data/m1plus/netease-cache` holds one digit (Settings Files; missing/invalid reads While
Playing). Mode changes save, cancel an unfinished download and keep files.

- **Files and index**: `/mnt/mmc/.m1plus/ne-audio/<song_id>.<ext>` (safe ASCII id, lowercased type
  sanitized 1..7 chars or `mp3`; `ne_cache_path_for`, `ne_cache_path_ours`). `index` is rewritten
  atomically via `m1_card_write`: header `M1NA1 <next_seq>` then tab-separated `last_used`,
  `saved_seq`, `size`, `duration_ms`, `song_id`, `title`, `sub`, `album`, `art`, `level`, `type`
  (max 2048 entries / 2 MiB). Malformed lines/duplicates skip, missing files drop, bad header or
  oversized index reads empty; load removes `.part`, orphan audio and unreferenced cached
  covers/temp; a failed rewrite deletes the new file. `ne_cache_lookup`, `ne_cache_touch`,
  `ne_cache_rows`, `ne_cache_remove`, `ne_cache_total` expose the manifest on the UI thread; an
  unmounted card reads empty and deletes nothing.
- **Capacity and eviction**: `NE_AUDIO_MAX` 2 GiB, `NE_AUDIO_FILE_MAX` 512 MiB,
  `NE_AUDIO_MAX_ENTRIES` 2048; complete files plus `.part` stay under 2 GiB and `net_room` keeps
  `NET_RESERVE_KB` (32 MiB) free. `cache_make_room` uses announced size (0 unknown), evicts lowest
  `last_used` then `saved_seq`, protects the playing song and live queue ids
  (`ne_cache_protect_set`); no unprotected candidate refuses. `net_file_t.cap` is
  `min(512 MiB, 2 GiB - total)`, so missing/underreported sizes stop at the hard limit and delete
  `.part`. Sequences are persistent monotonic counters, not wall clock; completion or playing a
  cached song advances them (`ne_cache_touch`).
- **Download worker**: `ne_cache_request(meta, url, type, url_size, priority)` refuses Off, kill
  switch, unmounted card, Wi-Fi/API guard failure, non-http(s)/over-long URLs, > 512 MiB or cached
  ids; plain HTTP upgrades to HTTPS. Priority 1 preempts lower/equal jobs, priority 0 prefetches
  behind. It uses `net_perform` (`NET_FAIL | NET_HTTPS | NET_NODOWNGRADE`, 3 redirects, 10 s
  connect, `low_limit=1`/`low_time=60`, no total timeout, no Cookie/Referer), rejects non-media
  types, HTTP != 200, empty bodies, length mismatches and first byte `<`, `{` or `[`; bytes write
  `<final>.part` through `net_file_t`. `ne_cache_step` renames (`net_sync_dir`), indexes actual
  size/metadata or deletes and reports failure (`ne_cache_take_failed`). `ne_cache_cancel` bumps
  the generation, clears pending work/failures and unlinks running/waiting parts; late
  old-generation results are ignored and unlinked. A save requests the entry's cached cover
  (`ne_cached_cover_get`); bad/empty/non-HTTPS art does not block it. Drop, removal, eviction or
  missing-audio cleanup calls `ne_cached_cover_remove` unless another entry shares that `art`. UI
  state `cw`/`cs` lives in `.scratch`; the worker touches no UI/stock state.
- **Playback modes** (`patch/neplay.c`): slots add cache flags/path/loaded metadata; cached starts
  work offline (`ne_rec_size`/`ne_rec_level`, URL keep-alive skips local hits); all-cached starts
  need no Wi-Fi, uncached targets offline keep "Connect to Wi-Fi first".
  - **While Playing**: stream uncached rows immediately, cache the playing song in background
    (priority 1); on completion its live queue row and slot switch to the local file (same-queue
    replays/jumps use it); later plays use it; track change cancels an unfinished download.
  - **Before Play**: rows get local cache paths; the target downloads before `prep_finish` opens the
    player ("Downloading…"), failure toasts "Try Again". Playing prefetches the next uncached queue
    row (priority 0). Hook 51 jumps and Hook 16 starts wait for missing files (see Playback);
    failures/timeout clear the wait with "Try Again"; never remote fallback.
  - **Off**: normal lists stream remote and ignore cached files; Cached Songs still plays local
    files via `ne_play_start_cached`.
  - Stop, logout, mode/source changes, Radio start, kill switch and session deactivation cancel the
    worker and unlink `.part`; switching/killing during preparation fails with "Try Again".
- **Cached Songs** root uses `pod_ic_songs` (last row on both roots). `NP_CACHED` lists local rows
  only (`ne_cache_rows`, max 2048), no API/spin, "No Results" when empty, Play/Shuffle and 500-row
  wrapping queues from the tapped row, cached cover tiles (queued online, offline
  file/placeholder), Back to root.
- **Isolation**: session records stay server tracks even with a cache `REC_PATH`.
  `sbs_playing_stream` is true for `ne_rec_ours`/cache paths (More sheet disables Add/Delete);
  `sbs_play_record` skips HTTP records and cache paths; `recent_note` skips both;
  `scrobble_started`/`scrobble_note` treat cache paths/NetEase records as non-local (no log,
  listens or Queue History). Online scrobbles still call `ne_api_scrobble`; offline playback is
  silent. Dot folders are skipped by `m1_scan_dir`, so cache never enters Songs/Albums.

## Playback

`patch/neplay.c` bridges NetEase songs to the stock player without touching stock's queue format.
A playback session is a bounded `.scratch` table (heap freed on session end) with stable slot ids:
`NE_REC_ID_BASE = 0x60000000`, slot stride `0x100000`, rotated base per session; up to
`NE_QUEUE_MAX = 500` rows. Each slot keeps song id, title, artist, album, art URL (`NE_ART`),
resolved URL (`NE_URL_MAX` 512), cache path/local flags, level, type, size, expiry and like state.
`ne_rec_ours(rec)` recognizes only records whose `REC_ID` belongs to the active session (checked
without the session lock while inactive).

- **Start**: `ne_play_start(rows, n, start, shuffle)` (and `ne_play_start_cached` from Cached
  Songs) rejects with the kill switch or unmounted card; an uncached target with no Wi-Fi keeps
  "Connect to Wi-Fi first" (toast or `-1`), while all-cached or cached-target queues may start
  offline. It keeps at most 500 candidates from `start`, wrapping in order, fills cache hits
  (local path, cached metadata) and copies row metadata; only uncached rows ask `ne_api_urls` in
  32-id batches at the saved quality. Trial/invalid URL answers are excluded; if none remain,
  "Could not prepare stream queue" is toasted and no page opens. In Before Play every playable row
  gets its local cache path and the target waits for the download before finishing
  (`prep_maybe_finish`); preparation clears pending cache waits and cancels stale workers. When
  batches resolve it applies Play (stock mode in order) or Shuffle (`MODE_SHUFFLE`), sets
  `G_CLASS_TYPE = CLASS_ALL_SONGS`, computes the target index by stable `REC_ID` and calls
  `pod_start_player(queue, target, CLASS_ALL_SONGS)` with a deep-copied `stSongInfo` deque. Queue
  records have real `REC_TITLE`/`REC_ARTIST`/`REC_ALBUM`, generated `REC_NAME`, `REC_PATH` = fresh
  stream URL (While Playing/Off) or local cache path (Before Play/cached hit), `REC_ID` = stable
  slot id and zeroed numeric fields. Leaving the page during preparation lets the pending start
  continue; a new generation, explicit stop, another source or the kill switch drops it (no toast
  for a legitimate source change).
- **Session timer**: a 500 ms timer runs only while preparation or a session is active
  (`ne_play_step`). It takes `NE_KIND_URLS`/`NE_KIND_LIKE`/`NE_KIND_SCROBBLE` (lyric step:
  `NE_KIND_LYRIC`), keeps the session while any NetEase `REC_ID` stays in the live queue through
  pause/stop, and ends it (freeing slots/pending entries and stopping the timer) when another
  source replaces the queue, all NetEase rows disappear, Radio starts (`rd_running`) or the kill
  switch is present. `ne_play_stop` ends it explicitly.
- **URL keep-alive**: when a future slot's URL is older than `min(expi_sec * 500 ms, 600000 ms)`
  (half-life capped at 10 minutes), the timer requests up to 32 ids (nearest to play first) via
  `ne_api_urls`, at most one request in flight and no more often than 1.5 s; failed/429 responses
  back off 3, 8, 20 or 60 s, and 301 stops refreshes and asks to sign in again. Each tick applies
  at most `NE_APPLY_MAX = 4` replacements: look up the slot by `REC_ID`, check its live queue
  index, and `pod_queue_replace_path` swaps the stock record path (cancelling preload when it
  changes `pos + 1`). Records that disappeared, the playing row and superseded generations are
  ignored. A missing/trial refresh removes the row via `pod_queue_remove_netease`; the refreshed
  URL is used for the next track, and stock gapless preload is not preserved when the old URL is
  replaced.
- **Hook 51** (`ne_start_playqueue`, stock `start_playqueue` `0x4e4c00`; pinned in
  `tools/pod_pins.py` `START_PLAYQUEUE` / prologue `(0x3c1c0052, 0x279c3950, 0x0399e021)`;
  trampoline `tools/pod.py` `stock_start_playqueue_trampoline` at `START_PLAYQUEUE + 12`): with
  kill switch, invalid index, non-NetEase row or fresh URL (and existing Before Play file) the
  trampoline runs stock unchanged. For a stale/DIRTY row or missing Before Play file it records
  `(hook_gen, expected REC_ID, deadline 5 s)`, forces refresh/download and returns `1` without
  blocking; the UI timer later finds that `REC_ID` in the live queue, calls the trampoline with
  its current index and notifies the Queue page (`queuepage_netease_jump_complete`) when
  fresh/local. Before Play failure/expiry clears the wait and toasts "Try Again"; Radio start,
  source change and cancel/stop clear it. Hook 51 only reads and takes the session lock; it never
  calls UI.
- **Hook 16** (`rd_start_player`, stock `mclStartPlayer` `START_PLAYER`, pinned in `tools/pod.py`):
  after radio/output checks it calls `ne_cache_before_start()`; for a current NetEase session
  before its Before Play file exists it records the pending start and returns `1` (hook returns 0,
  no trampoline). A later UI tick downloads and calls the hook again when the file exists to
  resume stock `start_player`; failures/timeout/position change clear the wait with "Try Again"
  (Offline cache).
- **Scrobble**: the UI timer accumulates continuous play seconds for the current NetEase song;
  after 30 s it requests `ne_api_scrobble(song_id, gen)` (two `/api/feedback/weblog` posts:
  startplay then play), at most once per play and at least 10 s after the previous report; pause or
  switch resets it. Failure is silent, with no local history and no URL or cookie. `scrobble.c`'s
  local logic sees the session record as non-local (`sc.local = 0`): its log line holds only
  `REC_TITLE`/`REC_ARTIST`/`REC_ALBUM` and writes no local listens file or Queue History (the
  `sbs_play_record` HTTP check also stops recent-play writes for stream paths).
- **Likes**: `ne_like_toggle` toggles a playback slot or browse row optimistically and queues
  `/api/radio/like` with `like=true|false`; failure rolls that state back and toasts "Try Again".
  Playback-slot and browse pending tables are separate (a browse rollback survives a playback
  session end); `ne_rec_liked` reads the slot or browse table, up to 8 pending entries and 8
  browse entries. Browse liked state and pending entries are scoped to the auth generation and
  cleared on logout/login. Offline/blocked or with no slot it refuses.

## Lyrics

`patch/nelyric.c` fetches line-synced lyrics through the API worker. The session's 500 ms
`ne_play_step` timer calls `ne_lyric_step` for the playing NetEase song id. A cache hit at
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

- **libsrc**: `ls_rec_server` covers NetEase and Subsonic; `ls_rec_cover` serves a NetEase record
  from `ne_rec_cover` as `file://<path>` with `*server = 1` (never Subsonic/album cache). Mini
  bar, lock screen, Vinyl and Control Center use it.
- **Now Playing**: `np_cover_file` uses `ne_now_cover` (backed by `ne_rec_cover`) and returns
  NULL while uncached instead of `/tmp/coverpic.jpg`; `np_server_art` decodes the cover to its
  264 px bitmap and `np_on_art_paint` draws it for positive NetEase ids; `np_prefetch` asks for
  the next track's cover once. `np_is_server` stays Subsonic-only, `np_is_ne` identifies NetEase.
  The favourite style follows `ne_rec_liked`; `np_on_fav` calls `ne_like_toggle` and returns
  `RET_STOP` (stock `checkFavExist`/`addMyFav`/`deleteMusicFromFav`/`ls_favorite` never run). The
  info File Size row uses `ne_rec_size` (`N.NN MB` or "Unknown"); Location shows
  `NetEase Cloud Music (<short song id>)`, plus `, <returned level label>` when present, via
  `ne_rec_level` (no URL/token).
- **Big cover**: `bc_server` includes NetEase; `bc_server_art` uses `ne_rec_cover` (no worker
  job or local fallback) and waits for a pending file.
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
  `recentplay`/`oftenplay`; `recent_note` and `scrobble.c` exclude them from the Home shelf,
  local scrobble log, listens and Queue History.

## Limits and known limitations

- Lists: at most 1000 rows/tracks (`NE_ROWS_MAX`), truncated; paged scopes fetch 50-row pages
  (30 for discover podcasts/artist list/albums) on scroll, deduplicate ids and stop at 1000;
  playlist detail resolves missing metadata in 32-id `/api/v3/song/detail` batches; chart lists and
  artist hot songs are non-paged; truncation shows the caption. Artist filter changes/Back request
  `/api/v1/artist/list` at offset 0 with saved area/type/initial (cached per key); hot songs cut
  at 1000 rows.
- Queue: at most 500 NetEase tracks per start (`NE_QUEUE_MAX`); limits are 512-byte URLs, 2 MiB
  JSON, 32 ids/batch, 512 KiB/2 MiB covers, 8 queued covers, 32 MiB cover cache, 2048 lyric files
  / 128 MiB lyrics. List cache: 1 MiB/file, 256 files, 16 MiB total. Page stack: 8 frames.
- Offline cache: limits in Offline cache (2 GiB, 512 MiB/file, 2048 entries, 2 MiB index, serial
  worker, 60 s stall, 32 MiB reserve); files stay out of the library and survive Sign Out.
- Only NetEase's plain HTTPS form POST endpoints are used; no WeAPI/EAPI encryption or account
  switching beyond Sign Out / Import Cookie. Quality is a request preference: the server may
  return a different level, shown on Info.
- Stream URLs expire; URL refresh runs on the session's 500 ms timer while preparation/session is
  active (the open page timer also calls `ne_play_step`). A stale queue row can wait up to 5 s for
  a fresh URL then toasts "Try Again"; a URL expiring during playback is not resumed from an old
  link. Stock gapless preload is cancelled when the next URL is replaced.
- NetEase playback and cached files are not written to the local library, Favorites, Recently
  Played, recentplay/oftenplay, Queue History or listening history. Behavior is verified in the
  Unicorn payload harness with scripted servers, not real-device timing, audio continuity,
  long-duration URL keep-alive or download throughput.
- `netease-cookie` and the import file are plain text on the card, readable by anyone with the
  card; the import file is removed only after a verified import. Signing out deletes the cookie
  but cannot erase data already logged by the network path; cached audio remains until
  evicted/removed.

## Possible improvements

- Show the returned level on Settings and queue rows.
- Keep a compatibility table for response code changes and show quality fallback in the picker.
- Add hardware checks for long playback, URL rotation, download throughput and Bluetooth timing;
  consider a manual cache size/clear row.
- Lyrics are line-synced only; lyric cache needs the card, the audio worker is serial with no
  resume, stream records are not queued for stock gapless preload, and queues are bounded by 500
  slots.

**Known gaps:** offline cache and list cache behavior are verified only with mocked stock calls in
Unicorn; eviction is automatic (no manual clear/size setting), `.part` data is not resumed across
restarts, list cache trims by mtime and list likes are not persisted.
