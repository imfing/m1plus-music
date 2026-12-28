# NetEase Cloud Music

**Sources:** `patch/necode.c` / `necode.h`, `patch/neparse.c` / `neparse.h`, `patch/neapi.c` / `neapi.h`, `patch/nequal.c` / `nequal.h`, `patch/nelogin.c` / `nelogin.h`, `patch/nepage.c` / `nepage.h`, `patch/nelist.c` / `nelist.h`, `patch/necover.c` / `necover.h`, `patch/neaudio.c` / `neaudio.h`, `patch/nedl.c` / `nedl.h`, `patch/nestream.c` / `nestream.h`, `patch/streamtap.h`, `patch/neplay.c` / `neplay.h`, `patch/nelyric.c` / `nelyric.h`; shared-UI branches in `patch/m1plus.c`, `patch/libsrc.c`, `patch/nowplaying.c`, `patch/bigcover.c`, `patch/queuepage.c`, `patch/pulldown.c`, `patch/playmore.c`, `patch/onlineart.c`, `patch/lyrics.c`, `patch/radio.c`, `patch/recent.c`, `patch/sbsrc.c`, `patch/scrobble.c`, `patch/setfiles.c`; registries and generated assets in `tools/pod_pages.py`, `tools/pod_ui.py`, `tools/pod_i18n.py`, `tools/pod.py`, `tools/pod_pins.py`, `tools/necode.py`; preview `tools/preview/preview_netease.py`.

NetEase Cloud Music streams directly from `https://interface.music.163.com` over Wi-Fi (no proxy),
opened from **Extras → NetEase Cloud Music** (`ACT_NEMUSIC`, window `m1plus_nemusic`). Rows and
queue records are separate from local/Subsonic libraries; cached audio, list cache and lyrics live
under `.m1plus/ne-audio/`, `ne-lists/` and `ne-lyrics/`. Custom windows are
`ui/m1plus_nemusic.bin` and `ui/m1plus_nelogin.bin`; Settings/Audio Quality/Cache are cards pages
`m1plus_neset`, `m1plus_netquality`, `m1plus_necache`.

## Quality

`patch/nequal.c` saves digit `0`..`5` in `/mnt/data/m1plus/netease-quality` (missing/invalid `3`,
Lossless). **Audio Quality** opens `m1plus_netquality` (`Standard`/`Higher`/`Very High`/`Lossless`/
`Hi-Res`/`Master` = `standard`/`higher`/`exhigh`/`lossless`/`hires`/`jymaster`); requests send that
`player/url/v1` level. Returned `level` may differ: `ne_level_label` maps `jyeffect`/**HD Effect**,
`sky`/**Immersive**, `vivid`/**Panorama**, `dolby`/**Dolby**, else returned. Queue items keep
level/type + fresh URL (`ne_rec_level`); Info appends the label; Settings shows requested level;
failed/trial items filter out.

## Sign-in and account

`patch/nelogin.c` owns `m1plus_nelogin` (root "..." Account): black page, Sign In navbar, white
288 px card at (16, 54) (`NEQR_CARD`, radius 18) with 270 px QR at (9, 9) (6 px modules,
37 modules, 24 px quiet zone), painted by `patch/necode.c` (QR Model 2 v5-L byte, <=106 bytes,
`https://music.163.com/login?codekey=<key>`, dark runs merged).

- No saved `MUSIC_U`: opening requests `/api/login/qrcode/unikey` (`type=3`) in `KEY_LOADING`;
  guard failures show the reason with retry/import and send nothing. The 250 ms page timer is
  removed in background and slows to 1 s with no UI/QR work while dark.
- `SHOW_QR` paints the card and "Scan with NetEase Cloud Music". One poll
  (`/api/login/qrcode/client/login`, `key=<unikey>&type=3`) runs at most every 2 s while idle:
  `801` stays, `802` `SCANNED`, `800`/180 s `EXPIRED` clears the code, `-462`/`8821`/`8810`
  `BLOCKED`; a new key/expiry invalidates the old poll generation so late `803` saves nothing.
- `803` needs non-empty `MUSIC_U`, merges the whitelist (`MUSIC_U`, `__csrf`, `MUSIC_A`,
  `MUSIC_A_T`, `MUSIC_R_T`, `MUSIC_R_U`, `MUSIC_SNS`, `NMTID`), writes
  `/mnt/mmc/.m1plus/netease-cookie` atomically (<=2048 B, mounted card), bumps auth and verifies
  the account; failures show the reason with Sign Out; unmounted saves fail (read once mounted);
  a new `MUSIC_U` saves at once, others every 60 s at most.
- **Import Cookie** reads `.m1plus/netease-cookie-import.txt` (<=16 KiB, optional `Cookie:`
  prefix and `;` pairs), extracts keys, verifies via `/api/nuser/account/get` and replaces the
  session/deletes the file only on success; bad/unreadable/oversized files stay and show "Import
  failed" (or the guard/blocked reason).
- A session shows nickname, VIP member/Standard and **Sign Out**. Confirming (`Sign out of NetEase
  Cloud Music?`) calls `/api/logout`, stops playback, clears downloads, deletes cookie/.tmp,
  resets the jar to fresh device cookies, bumps auth and clears the list cache; closing the page
  does not drop this confirmed logout. **Refresh QR Code**/**Scan Again** starts a fresh key;
  import/retry stay on errors.
- The jar includes base device cookies (`_ntes_nuid`, `deviceId`, `WNMCID`, `_ntes_nnid`,
  `NMTID`, client cookies), created once. Cookie/import/ne-art hold private data/media in
  plain text; logs/toasts never print cookies/signed URLs.

## API worker

`patch/neapi.c` runs one detached serial worker on demand (8-slot job/result queues, one request
at a time); only it calls `net_perform`/curl/`pcjson`/`neparse`, UI takes via `ne_api_take`/
`ne_api_take_kind` (`NE_KIND_DL_URLS` for downloads). HTTPS POSTs use the cookie jar,
`os=pc; appver=3.1.17.204416`, iPhone UA, `Referer: https://music.163.com`,
`NET_FAIL | NET_HTTPS | NET_NODOWNGRADE | NET_NOFOLLOW`, 10 s connect/25 s total (8 s scrobble),
2 MiB JSON, 32 ids/batch; redirects fail, cookies stay on host. Kill switch refuses
guard/enqueue/step; `ne_api_drop` cancels jobs/results/in-flight; URL form 4096 B; key/poll strip
login cookies (device stay); logout identifies then clears the jar. `ne_auth_gen` bumps on
login/import/logout; `ne_api_cancel_all` drops queued jobs; results claim by kind/generation
(ring evicts oldest; stale results drop on navigation/close/generation change). Errors map to
`NE_NOWIFI`/`NE_NOCLOCK`/`NE_NOCERT`/`NE_CERT`/`NE_AUTH`/`NE_BLOCKED` (301/account mismatch,
`-462`/`8821`/`8810`)/`NE_ERR`, guards show that reason. Endpoints:

| Purpose | Endpoint | Form / answer |
|---|---|---|
| QR key | `/api/login/qrcode/unikey` | `type=3`; `unikey` |
| QR poll | `/api/login/qrcode/client/login` | `key=<unikey>&type=3`; `code` 800/801/802/803, cookies on 803 |
| Account / verify | `/api/nuser/account/get` | no fields; `profile.userId`, `nickname`, `vipType`, `account.id` |
| Logout | `/api/logout` | no fields |
| Personalized playlists | `/api/personalized/playlist` | `limit=30&total=true&n=1000` |
| Daily recommendations | `/api/v3/discovery/recommend/songs` | no fields |
| Charts | `/api/toplist` | no fields; `list[]` (`id`, `name`, `updateFrequency`, `coverImgUrl`); `artistToplist` ignored |
| Artist list | `/api/v1/artist/list` | `type/area/initial` + `limit=30&offset=<offset>` (paged; `initial` `-1` Popular, `65..90` A–Z, `0` #); `artists[]`, `more` |
| Artist hot songs | `/api/artist/<enc id>` | no fields; `hotSongs[]` |
| Artist albums | `/api/artist/albums/<enc id>` | `limit=30&offset=<offset>` (paged); `hotAlbums[]` |
| Search | `/api/search/get` | `s=<query>&type=1/1000/10/100&limit=50&offset=<offset>` (paged); `result`, `hasMore`/`more` |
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
| Playlist edit | `/api/playlist/manipulate/tracks` | `op=add|del&pid=<id>&trackIds=<json array>&imme=true` (+ `csrf_token` from `__csrf` cookie); 32 ids/batch |
| Scrobble | `/api/feedback/weblog` | `logs=<url-encoded json>` (a startplay line then a play line) |
| Synced lyrics | `/api/song/lyric` | `id=<song id>&lv=1&kv=1&tv=-1`; `lrc.lyric` (empty/whitespace-only = no lyrics) |

Row parsing (`neparse.c`) bounds strings (`NE_ID` 32, `NE_TITLE`/`NE_SUB` 128, `NE_ART` 256,
`NE_URL_MAX` 512) and rows (`NE_ROWS_MAX` 1000, `truncated`), skipping invalid ones. Chart rows
map `list[]` (`artistToplist` ignored); artist rows join `alias[]`, `img1v1Url` then `picUrl`;
`hotSongs` use song parsing, `hotAlbums` album parsing with 4-digit UTC year (`publishTime`);
playlists carry `playCount`/`trackCount`, albums `playCount`/`year` (bounded, invalid 0). Search
uses `result.songs`/`playlists`/`albums`/`artists[]` and `hasMore`/`more` (playlist
`coverImgUrl`/`picUrl`, creator/track count; album artist/cover; artist alias/`img1v1Url` or
`picUrl`); Recently Played dedupes ids. Playlist rows carry `NE_ROW_LIKED`/`OWNED`/`SUBSCRIBED`
(`specialType == 5` first in Created; Created keeps owned, Subscribed keeps subscribed by uid).
URLs stay validated `http(s)` on NetEase hosts (`music.126.net`, `music.163.com`, `126.net`,
`163.com`, `netease.com`), no controls/whitespace/userinfo/`|`/`{`/`}`/`#`, <512 B, item code 200;
trials filter at playback.

## Browsing (`m1plus_nemusic`)

`patch/nepage.c` paints in `EVT_AFTER_PAINT`; a 250 ms timer (background off; 1 s dark, no UI
work) clears lists, takes its API kinds and repaints (session timer drives `ne_play_step` while
active, else page timer). Navbar: Back, small title, `...` (`btn_more`), Now Playing; `m1_fit`
cuts titles to 296/156 px. 8-frame stack: kind/title/id/query/scroll/gen/area/type/initial;
**Back** closes sheet/popup first, else pops, restores scroll/filters, reloads (root closes). Menu
rows: 24 px icon x 16, text x 56, hairline/chevron; cover rows: 40 px tile x 8, text x 56. Track
rows: 20 px white title/18 px grey sub at `LIST_TITLE_Y`/`LIST_SUB_Y`, 64 px pitch, `VIP`/`TRIAL`
badges, `...` sheet zone. Liked song rows (track/API-menu, not Favorites) reserve 16 px and paint
10 px grey `sg_star` after fitted title; `np_likes_step` syncs/repaints on `ne_likes_gen`.
Play/Shuffle, scan/import and hidden controls follow shared asset rules.

- **Roots**: logged out: large title, "Sign in to NetEase Cloud Music", **Scan with NetEase
  Cloud Music**/**Import Cookie** pills (sign-in), **Cached Songs**, popup Scan/Settings, no
  account request. Logged in: account line (nickname clipped 190 px, VIP member/Standard right),
  **Recommendations**, **Charts**, **Artists**, **Search**, **Podcasts**, **My Music**, **Cached
  Songs**, popup **Account**/**Refresh Data**/**Settings**. Search
  opens the keyboard (no row signed out); account loads once per session; login/logout resets root.
- **Settings** (`m1plus_neset`): both states open it; **Audio Quality** and **Cache** pickers note
  "Caches played songs on the card, up to 8 GB.".
- **Search** (signed in): Root row opens keyboard with last query; navbar field 201 px radius-18
  capsule 9 px from Back/Now Playing (18 px text/placeholder, magnifier, inner clear with text);
  title/`...` hide, Now Playing standalone. Fixed 26 px pills (**Artists** default/**Albums**/
  **Songs**/**Playlists**, pad 12, gap 6, selected #E5E5EA/dark, unselected #1C1C1E/white;
  line 82, list 84). `/api/search/get` `type=1/1000/10/100`, `result.*`, 50 paged/cap 1000;
  keys `id=search-<category>-<fnv1a32(query)>`; switching clears rows/offset/generation (cache
  or Loading), errors retry, empty `No Results`; Back restores; only Songs shows Play/Shuffle,
  `ne_select`, sheet/likes.
- **Cached Songs** (`NP_CACHED`→`NP_CACHED_ALBUMS`→`NP_CACHED_TRACKS`): artist→album→song groups
  from `ne_cache_rows`, no API/spin; **...** has Settings/Clear All (non-empty root)/Recent/Most
  Played/A–Z (shared across levels/Back, reset on reopen), ordering `last_used`/`play_count`/
  case-insensitive name (`Unknown` last); counts/cover cache; Play/Shuffle follows sort, Remove
  updates groups; footer `N songs · M MB`.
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
- **Charts L1** (`NP_CHART_L1`): static **Official Charts**/**Other Charts** open non-paged
  `/api/toplist` (Official fixed IDs `19723756`/`3779629`/`2884035`/`3778678`; Other excludes
  them); rows open playlist tracks; Back reloads/restores/caches.
- **Artists** (`NP_ARTISTS`): non-sticky filters area (`-1` All, 7/96/8/16/0 Chinese/Western/
  Japanese/Korean/Other), type (`-1` All, 1/2/3 Male/Female/Group), initial (`-1` Popular,
  65..90 A–Z, 0 #); 16 px chips 26 high 28 pitch x 5..315, `label_chip_on` #2C2C2E/`label_chip_off`
  #AAAAAA, `label_badge` 12 px; area/type stretch, initials wrap compactly. Rows start
  `54+rows*28+2`: 52 px, 40 px cover x 8, name x 56, chevron/hairline. Paged `limit=30` cap 1000;
  filter tap clears/resets/keeps other filters (reselect no-op), Back restores; artist opens
  static L1 (`NP_ART_L1`) **Hot Songs**/**Albums**; `ne_api_artists` refuses bad filters.
- **Artist pages**: **Hot Songs** (`NP_ARTIST_SONGS`) non-paged `/api/artist/<id>` tracks with
  pills/badges/sheet/likes/`ne_play_start`. **Albums** (`NP_ARTIST_ALBUMS`) paged `limit=30`
  rows name/release year (blank if absent) opening `NP_ALBUM_TRACKS`.
- **Lists** (API levels): cache-first; miss shows `label_status` "Loading…" + `ne_spin`; empty
  "No Results", failure mapped (tap retries). >1000 rows show **Showing first 1000 tracks**
  (charts: **Showing first 1000 charts**; Official four rows no caption). Track lists show Play/
  Shuffle in display order; stale results drop on Back/close/gen change. Paged scopes fetch
  `limit/offset` (50; 30 for discover podcasts/artist list/albums), near bottom or short content,
  one at a time; append keeps scroll/dedupes; Created/Subscribed empty pages auto-advance; footer
  Loading/error (tap retries); `hasMore`/`more` or short page ends; cap 1000. Chart lists/hot
  songs non-paged; load/Back/level changes reset offset and restore clamped scroll; stale/
  refreshing/offline cached lists suppress paging.
- **View, sort and A-Z** (playlist/album/song lists; not Root, search, charts, podcasts, Cached
  Songs, Downloads): `...` (x 214) opens the shared view-sort card (`patch/viewsort.c`) like local
  pages; non-sortable pages keep its popup and the small title ends at 214. Playlists/albums
  offer Grid/List + Default, Title, Tracks, Plays (albums: Default, Title, Artist, Year;
  Artist→Albums hides Artist); song lists offer Select + Default, Title, Artist, Album; album
  tracks add Select + Add/Remove My Albums (2 action slots, no card Download). Add/Remove uses
  `/api/album/sub`/`unsub`, toasts and clears that cache.
  Default is API order with no direction line; Title/Artist/Album toggle A–Z↔Z–A, Tracks/Plays
  Most↔Fewest First (missing 0), Year Newest↔Oldest First; missing text/year last both ways;
  count/year ties use Title A–Z then API order, song ties API order. View/sort per group is page
  memory only, shared across Back/subpages, reset on reopen/login/logout. `np.rows` stays API
  order; `np.order` maps display positions for paint/hit/press/menu/activation/like/Play/Shuffle/
  selection and playback gets a display-ordered copy; sort resets scroll, paging re-sorts and keeps
  it. Playlist/album Grid is the default: two 144 px covers (8 px corners, x 12/164, 190 px cell,
  200 px pitch, `SG_TITLE_H + GRID_ROW_GAP` top), localized `%d track(s)` sub when playlist
  `track_count > 0` else `sub` (album `sub` unchanged); a 12-tile ring decodes one cover per page
  tick (placeholders in paint, nothing in paint), background drops queued general covers; cell taps
  open that display row. Grid↔List keeps the first visible row under the header/top (clamped).
  List+Title (A–Z/Z–A) enables A-Z sections, pinned header, rail and bubble via `patch/azlist.c`
  using `cc_name_initial` (Z–A mirrored, `#` last), reading Index Rail/Section Headers on open;
  rows use `az_row_y`, content `az_rows_end` +24, text/`...`/hairline shrink by `az_inset` (26 px
  with rail); headers/pinned band are dead taps; rail tap/drag jumps to the section header (or
  first row with headers off); Grid has none.
- **Selection mode** (cloud song/program lists only: playlist/Favorites/chart, album, artist hot,
  daily, Recently Played, podcast programs, search Songs; not Cached Songs/Downloads): Select
  (card, Recently Played/podcast popup, search `ne_select`) enters `m1_sel`: close ×, title
  `Select Items`/`%d Selected`, Select All/Deselect All pill, bottom `ne_bar` 5 slots
  Download/Next/After/Add/Remove (dim/insensitive until marked; N/A hidden/disabled; Remove only
  owned/Favorites); sort/`...`/Now Playing/pills hide, menus close, paging pauses. Song/program
  rows get 26 px marks (others/headers
  unmarkable), selected rows a faint fill, content shifts by `SG_SEL_COL`; taps toggle, Select
  All marks loaded, Back/× restores chrome/layout/scroll; actions exit. **Download** skips
  TRIAL rows (`Skipped 1 song`/`Skipped %d songs`) and queues the rest in display order via
  `ne_dl_add`; **Play Next**/**Play After** call `ne_queue_add` in display order. **Add to
  Playlist** opens uncached `NP_MY_CREATED` picker (`pick=1`, owned created only, no `...`);
  target POSTs `/api/playlist/manipulate/tracks` `op=add` in 32-id batches
  (`ne_api_playlist_edit`), toasts `Added to Playlist`/`Try Again`, invalidates cache.
  **Remove from Playlist** POSTs `op=del`, toasts `Removed from Playlist`/`Try Again`, refreshes
  playlist, and in Favorites clears likes via `ne_likes_forget`. Like/Unlike stays single-row/Now
  Playing; state memory-only.
- **Cover files**: row art comes through `necover.c` into the tile (placeholder until it lands);
  menu rows use a bundled `pod_ic_*` icon.
- **Row menu / popup**: `rowmenu_bind_album`/`rowmenu_bind_popup` build the sheet/account popup
  (6-row asset, 2 group hairlines). **Play Now** calls `ne_play_start`; **Like/Unlike** toggles
  `ne_like_toggle` (`REC_ID = NE_LIKE_REC_ID` `0x7e000000`, song id in `REC_NAME`, pending <=8,
  rollback "Try Again"; unified with account liked set, see Playback). Song/program rows on
  browse/search/Cached Songs add **Play Next**/**Play After** between Like and Download when
  `ne_queue_refusal()==0`; Downloads stays Pause/Resume/Retry + Cancel. **Download** state row
  and **Cancel Download** follow state; label uses `ne_rec_liked`; first success shows on the
  page timer tick. Page timer takes async queue results; destroy/logout/auth reset cancel.

## List cache

`patch/nelist.c` caches API list pages at `/mnt/mmc/.m1plus/ne-lists/<fnv1a32(key)>.lst` (atomic
`m1_card_write`, card required): `M1NL3\t<first_n>\t<first_more>\t<more>\t<offset>\t<truncated>\t<row_count>\t<saved>\t<key>\n`
then tab rows (`kind`, `flags`, `duration_ms`, `play_count`, `track_count`, `year`, `id`, `title`,
`sub`, `album`, `art`); old `M1NL2`/invalid/empty/wrong-key/corrupt files delete (miss); control
bytes become spaces, UTF-8 stays. Limits: 1 MiB/file, 256 files, 16 MiB; saves trim oldest mtime,
remove stale `.lst.tmp`, count bytes; mutex-serialized; unreadable files miss; failed writes write
nothing; separate from audio/cover caches.

- **Key and owner**: key = `kind`, API scope, frame id (search: category+query), artist
  `area/type/initial`, plus `uid` for 7 account kinds (Recommended Playlists, Daily, My
  Subscriptions, Recently Played, Created/Subscribed, Albums); public lists omit uid. Login/
  import persist `/ne-lists/owner`; another owner clears cache; account saves need matching
  owner (no uid/owner misses until account arrives). Sign Out clears in `neapi`; page also clears
  on logout.
- **Open and refresh**: hit fills rows/paging at once; saved within 300 s serves cache
  (**Refresh Data** forces page 0), older hits refresh page 0 in background. Offline/guard/
  failure keeps cached rows quietly; miss keeps Loading/error. Refresh compares filtered/
  truncated page 0 with `first_n`/`first_more`/`more`: equal keeps rows/scroll/file, different
  replaces/resets/rewrites; empty cached rows valid.
- **Paging**: stale/refreshing cached views suppress `np_request_more`; equal refresh resumes,
  different restarts. Cached offline guard paging errors quiet/retry after 30 s; misses show error
  footer tap retry. Next pages append deduped; saves defer 2 s and flush on leave/background/close
  (failed saves dirty/retry), keeping first-page fields. Back/close/gen drops stale results; likes
  not persisted.

## Covers

`patch/necover.c` caches covers at `/mnt/mmc/.m1plus/ne-art/<fnv1a32>-250.jpg`/`-500.jpg`;
`ne_cover_get(url, big, path, cap)` returns `1` cached (path), `0` queued, `-1` invalid/non-HTTPS
or 60 s backoff. HTTPS fetches (`NET_NODOWNGRADE`, no Cookie/Referer) use `param=250y250`/
`500y500` (`?`/`&`); one detached serial worker queues 8, caps 512 KiB/2 MiB, rejects
`text/html`, writes atomically; mounted card trims to 32 MiB/1024 files (oldest first, counts
rescanned once per boot/limit); background/dark/close drop queued general covers (cached stay).
`ne_rec_cover`/`ne_rec_thumb` map slot art to big/small files; cached slots use cached cover,
others `ne_cover_get`. Cached covers use `/mnt/mmc/.m1plus/ne-cache-art/<fnv1a32(url)>.jpg`: one
500 px file per art URL shared by entries (cached-target flag, own backoff, 2 MiB cap, no
`ne-art` trim). `ne_cached_cover_get` mirrors `ne_cover_get`; missing 500 px covers copy without
fetch; `remove` deletes one; `prune(urls,n)` drops unreferenced `.jpg`/`.jpg.tmp` at load; dark
While Playing requests the cached cover first.

## Offline cache

`patch/neaudio.c` owns the card audio cache, atomic index, LRU eviction and stream adoption.
`ne_cache_mode()/ne_cache_set(mode)/ne_cache_mode_key(mode)` back Settings > **Cache**
(`ACT_NECACHE`, picker `m1plus_necache`/`ACT_NECACHESET`: Playing default `1`, Off `0`);
`/mnt/data/m1plus/netease-cache` holds one digit (Settings Files; missing/invalid/old `2` read
While Playing); mode changes save, disable the tap and keep files.

- **Files and index**: `/mnt/mmc/.m1plus/ne-audio/<song_id>.<ext>` (safe ASCII id, lowercased
  type sanitized 1..7 chars or `mp3`). `index` (`M1NA2 <next_seq>` plus tab fields `last_used`,
  `saved_seq`, `size`, `duration_ms`, song id/metadata/art, `level`, `type`, `play_count`;
  <=2048 entries/2 MiB) rewrites via `m1_card_write`; old `M1NA1` loads with `play_count = 0`
  and upgrades; malformed/duplicate lines, missing/mismatched entries and bad/oversized headers
  drop; read/OOM failure keeps files; valid loads remove orphans; failed rewrite deletes the
  new file. `ne_cache_*` runs on the UI thread; unmounted card reads empty and deletes nothing.
  Lazy touches flush every 60 s (stop/background/mode change force; adoption writes once);
  direct touches write at once; failed writes retry after 5 s.
- **Capacity**: `NE_AUDIO_MAX` 8 GiB, `NE_AUDIO_FILE_MAX` 512 MiB, `NE_AUDIO_MAX_ENTRIES` 2048;
  complete files, stream `.part` and download parts share 8 GiB while the stream control keeps
  `NET_RESERVE_KB` (32 MiB); downloads shrink and refund stream budget. `cache_make_room` drops
  lowest `last_used` then `saved_seq`, protecting current/queue ids; no candidate refuses.
  `ne_cache_rows` heapsorts; sequences persist monotonically.
- **Adoption**: `ne_cache_adopt_stream(meta,url,done,part,done_path)` checks `.done`, URL/hash/
  generation, known size, `.part` length, duplicate and first 32 bytes after whitespace (`<`/`{`/
  `[` rejected); `ne_cache_adopt_download(meta,part)` likewise. Eviction, `rename`, `fsync`
  (`net_sync_dir`), index save and `ne_cached_cover_get` follow; failures delete part/done
  (refunding stream budget), failed index saves delete final file, short `.done` retries a few
  ticks. `ne_cache_cancel` clears id/API tap; cleanup calls `ne_cached_cover_remove` unless
  another entry shares `art`. UI state in `.scratch`; tap touches no stock state.
- **Playback modes** (`patch/neplay.c`): slots add cache flags/path/metadata; cached starts work
  offline (`ne_rec_size`/`ne_rec_level`, URL keep-alive skips local hits); all-cached starts need
  no Wi-Fi, uncached offline targets keep "Connect to Wi-Fi first".
  - **While Playing**: stream uncached rows while hciplayer's read-only tap copies played bytes
    via the control file into `ne-stream/*.part` ([Stream cache](streamtap.md)); complete EOF
    `.done` is auto-adopted, switching row/slot to it; reused watch entries adopt/clean;
    skipped/stopped partials clean on disable.
  - **Off**: lists play cached rows, stream uncached rows remotely with no tap/new cache; played
    cached rows advance LRU; Cached Songs uses `ne_play_start_cached`.
  - Stop, logout, mode/source changes, Radio start, kill switch and session deactivation flush
    lazy LRU, disable tap and clear partials.
- **Cached Songs**: Browsing above reads `ne_cache_rows` (max 2048).
- **Isolation**: session records stay server tracks even with a cache `REC_PATH`.
  `sbs_playing_stream` is true for `ne_rec_ours`/cache paths; `sbs_play_record`/`recent_note` skip
  HTTP/NetEase/cache paths; scrobble notes are non-local (no log, listens or Queue History);
  online scrobbles still call `ne_api_scrobble`; dot folders skipped by `m1_scan_dir`.

## Downloads

`patch/nedl.c` owns the explicit offline download queue (`NE_DL_MAX` 500 entries). A track row
sheet adds **Download**/**Pause Download**/**Resume Download**/**Retry**/**Cancel Download** by
state; selection mode **Download** queues marked rows, skipping TRIAL rows with a skip-count
toast; a non-sortable track popup **Download** queues every playable row; root **Downloads**
(before Cached Songs while non-empty) opens `NP_DOWNLOADS` showing `Waiting`, `Downloading N%`,
`Paused`/`Failed: <reason>` with the same actions. Adding skips cached/queued ids and toasts
"Downloading 1 song"/"Downloading %d songs".

- **Queue and resume**: `/mnt/mmc/.m1plus/ne-dl/index` (`M1DL1 1`, atomic `m1_card_write`; active
  reloads queued via `ne_dl_boot`) persists state. One worker transfers one file; `ne_dl_step`
  takes `NE_KIND_DL_URLS` fresh URLs at saved quality, updates progress and adopts completions.
  Files stay outside `ne-audio`: `<song_id>.part` and `.part.etag` (`NEDLRS1\0`: song id +
  quoted/unquoted ETag). Resume sends `Range: <offset>-`/`If-Range`; 206 continues, 200/416/bad
  headers/ETag mismatch/changed size/type restart from zero. Pre-body failures keep part/ETag;
  partial failures keep `.part` for Retry; Pause/Resume continues; Cancel deletes both;
  completion adopts via `ne_cache_adopt_download` into `ne-audio` index/cover/LRU. Corrupt index
  keeps partials; valid empty 8-byte index loads empty, clearing orphans. Guard failures
  (`NE_NOWIFI`/`NE_NOCLOCK`/`NE_NOCERT`) stay queued and retry after 5 s; cancel/re-add/pause
  keeps new state when an old worker exits; unknown-size resumes cap at `NE_AUDIO_FILE_MAX`
  including offset.
- **Quota and guards**: `.part` bytes and known remaining size share 8 GiB `NE_AUDIO_MAX`/512 MiB
  `NE_AUDIO_FILE_MAX` with cache/stream; `ne_cache_download_cap` evicts unprotected LRU for room
  or refuses ("Card is full"); 32 MiB `NET_RESERVE_KB` floor checked before start; card operations
  need mounted card; `ne_cache_clear`/eviction leave `.part` files; kill switch pauses active
  transfer and blocks new starts; Sign Out (`ne_dl_clear`) clears queue/parts; completed downloads
  stay isolated (no library/history/scrobble/Subsonic writes).

## Playback

`patch/neplay.c` bridges NetEase songs to the stock player without changing stock's queue format.
A bounded `.scratch` session table (freed at end) holds stable slot ids (`NE_REC_ID_BASE =
0x60000000`, stride `0x100000`, rotated base, up to `NE_QUEUE_MAX = 500`), each with song id,
title, artist, album, art URL (`NE_ART`), URL (`NE_URL_MAX` 512), cache path/local flags, level,
type, size, expiry and like state. `ne_rec_ours(rec)` recognizes only the active session's ids.

- **Start**: `ne_play_start`/`ne_play_start_cached` refuse on kill switch/unmounted card; offline
  uncached targets keep "Connect to Wi-Fi first" (`-1`), cached starts work offline. Keeps <=500
  candidates wrapping from `start`, fills cache hits/metadata; uncached rows request the first
  8-row URL window (saved quality), later rows stay placeholders until refresh. Trial/invalid URLs
  drop; none means "Could not prepare stream queue" and no page. Resolved windows apply Play/
  Shuffle (`MODE_SHUFFLE`), set `G_CLASS_TYPE = CLASS_ALL_SONGS`, target by stable `REC_ID` and
  call `pod_start_player(queue, target, CLASS_ALL_SONGS)` with a copied `stSongInfo` deque. New
  generation/stop/other source/kill switch drops preparation (silent for legit source change).
- **Session timer**: a timer (500 ms playing/preparing/Hook 51, 1 s paused, 5 s dark) runs only
  while preparing/active (`ne_play_step`) and is the only driver while armed; it takes
  `NE_KIND_URLS`/`NE_KIND_LIKE`/`NE_KIND_LIKES`/`NE_KIND_SCROBBLE` (`NE_KIND_LYRIC`), keeps the
  session while any NetEase `REC_ID` remains through pause/stop, and ends it (freeing state/timer)
  when another source replaces the queue, all NetEase rows disappear, Radio starts (`rd_running`)
  or the kill switch is present; `ne_play_stop` ends it explicitly.
- **URL keep-alive**: while playing (or Hook 51 target, even paused), the timer refreshes the next
  8 future slots (2 dark) pending or older than `min(expi_sec*500 ms, 600000 ms)` via
  `ne_api_urls`, nearest first (<=32), one in flight, >=1.5 s apart; failed/429 backs off
  3/8/20/60 s, 301 stops and asks to sign in. Each tick applies `NE_APPLY_MAX = 4` replacements by
  `REC_ID`/live index via `pod_queue_replace_netease` (swaps path/name, cancels preload when
  `pos+1` changes). Missing rows/playing row/old generations ignore; missing/trial refresh removes
  via `pod_queue_remove_netease` and skips ahead; replacing old URLs drops stock gapless preload.
- **Hook 51** (`ne_start_playqueue`, stock `start_playqueue` `0x4e4c00`; pinned in
  `tools/pod_pins.py` `START_PLAYQUEUE`/prologue `(0x3c1c0052, 0x279c3950, 0x0399e021)`;
  trampoline `tools/pod.py` `stock_start_playqueue_trampoline` at `START_PLAYQUEUE+12`): runs
  stock unchanged for kill switch/bad index/non-NetEase/local cached/fresh URL. Stale/DIRTY
  remote rows record `(hook_gen, expected REC_ID, 5 s deadline)`, force URL refresh and return
  `1`; the UI timer finds that `REC_ID`, calls the trampoline at its live index and notifies
  Queue (`queuepage_netease_jump_complete`) when fresh. Invalid/trial targets are removed and
  jump ahead; failure/expiry toasts "Try Again"; Radio/source change/cancel/stop clear it.
  Hook 51 only reads + takes the session lock; never calls UI.
- **Hook 16** (`rd_start_player`, stock `mclStartPlayer` `START_PLAYER`, pinned in
  `tools/pod.py`): stops Radio for local music, clears Radio failure markers and calls
  `so_started()` before stock `start_player`.
- **Scrobble**: the UI timer accumulates continuous play seconds; after 30 s it requests
  `ne_api_scrobble(song_id, gen)` (startplay then play weblog posts), once per play and >=10 s
  after the previous report; pause/switch resets. Failures are silent with no local history/URL/
  cookie. `scrobble.c` treats it non-local (`sc.local = 0`): only title/artist/album are logged,
  no listens or Queue History (`sbs_play_record` skips streams).
- **Queue insert**: `ne_queue_add(rows,n,after)` inserts after the current song (`after=0`) or tail
  (`after=1`) via `pod_queue_insert` in order (idle starts via `ne_play_start`); cached rows build
  slots/records synchronously. Uncached rows queue one bounded URL request (`ne_api_urls`, <=32/
  batch, saved quality) and return `NE_QUEUE_PENDING`; another call returns `NE_QUEUE_BUSY`.
  Completion validates auth/generation/queue/guard/refusal, inserts all rows together, else rolls
  back with a mapped `ne_queue_take_result` toast; `ne_queue_refusal` rejects Radio/stream/folder/
  DLNA (`UPNEXT_*`) and kill switch (`NE_QUEUE_OFF`). Queue-only sessions create slots without
  mode/start changes and end as rows leave; slots <=500, insert length <=1000, no partial rows;
  full/memory/busy refuse. Existing timer only; isolated from local library/history/scrobble/
  Subsonic.
- **Likes**: `NE_KIND_LIKES` (`ne_api_likes(uid, gen)`, `/api/song/like/get`) loads liked ids
  (`ne_parse_likes`, deduped, <=`NE_LIKES_SET_MAX` 8192) into an open-addressed `neplay` hash set.
  `ne_likes_need(uid)` fetches once when unloaded, idle and `ne_like_pending() == 0`; failures
  back off 30 s, stale fetches (toggle during) are discarded and retried once pending clears,
  dropped pending fetches time out at 60 s; kill switch/no Wi-Fi sends nothing. `ne_liked`/
  `ne_rec_liked` treat unknown as not liked; slots initialize from the set; auth-generation
  changes clear set/pending/uid/retry state. `ne_like_toggle` updates set/slots/browse rows
  optimistically, queues `/api/radio/like` (`like=true|false`), and rolls matching state back with
  "Try Again" on immediate/API failure (separate 8-entry playback/browse pending tables; browse
  rollback survives session end). `ne_likes_gen` bumps on visible changes so pages repaint.
  Offline/blocked/no slot refuses.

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

- **libsrc**: `ls_rec_server` covers NetEase/Subsonic; `ls_rec_cover` serves `ne_rec_cover` as
  `file://<path>` (`*server = 1`, no album cache) for Mini bar, lock screen, Vinyl and Control
  Center.
- **Now Playing**: `np_cover_file` uses `ne_now_cover` (`ne_rec_cover`, NULL uncached);
  `np_server_art`/`np_on_art_paint` draw positive NetEase ids; `np_prefetch` asks once for the
  next cover; `np_is_server` stays Subsonic-only, `np_is_ne` marks NetEase. Favourite style follows
  `ne_rec_liked`; `np_on_fav` calls `ne_like_toggle` and returns `RET_STOP`. File Size uses
  `ne_rec_size` (`N.NN MB`/"Unknown"); Location shows `NetEase Cloud Music (<short song id>)` +
  `, <level>` via `ne_rec_level` (no URL/token).
- **Big cover / Queue page**: `bc_server`/`qp_srv` include NetEase; `bc_server_art` uses
  `ne_rec_cover` (no worker/fallback), waits pending; Queue tiles/header use `ne_rec_thumb` (no
  album cache); liked NetEase Up Next rows paint grey star from `ne_rec_liked` (other rules
  unchanged).
- **Control Center**: `cc2_server` includes NetEase, hides star, blocks `checkFavExist`/myfav
  writes (`cc2_on_fav` returns).
- **More sheet / Online Art**: `pm.srv` disables **Find Cover & Lyrics**; `sbs_playing_stream`
  refuses Add/Delete for NetEase/cache; `onlineart.c` refuses NetEase and `http(s)` paths
  (`ne_rec_ours`/`sbn_http_url`), no local key/folder.
- **Play history**: hook 28 (`sbs_play_record`) skips `http(s)`/NetEase/cache paths from
  `recentplay`/`oftenplay`; `recent_note`/`scrobble.c` exclude Home/local scrobble/listens/Queue
  History.

## Limits and known limitations

- Lists: <=1000 rows/tracks (`NE_ROWS_MAX`), paged scopes 50-row pages (30 discover podcasts/
  artist list/albums), playlist detail 32-id batches, chart/hot songs non-paged; artist filters
  and search (50/category, `type=1/1000/10/100`) cached per key; leaving/Back/close cancels old
  jobs and matching in-flight requests.
- Queue: <=500 NetEase tracks/start (`NE_QUEUE_MAX`), <=1000-row insert window; 512-byte URLs,
  2 MiB JSON, 32 ids/batch, 512 KiB/2 MiB covers, 8 queued covers, 32 MiB cover cache, 2048
  lyrics / 128 MiB lyrics; list cache 1 MiB/file, 256 files, 16 MiB; page stack 8 frames.
- Likes: max 8192 ids (hash table 16384 slots; ids beyond ignored), not persisted; Favorites
  resolves only page 0 of `/api/user/playlist`; loading/failure shows no liked marks;
  risk-controlled songs can still fail Like (`524/405`).
- Offline cache: 8 GiB shared with download `.part`, 512 MiB/file, 2048 entries, 2 MiB index,
  32 MiB reserve; downloads cap 500 entries; files stay out of the library and survive Sign Out.
- Only plain HTTPS form POSTs are used; quality is a request preference; Info shows the returned
  level.
- Stream URLs expire; the session timer refreshes only while playing (or Hook 51 target, even
  paused), prefetching 8 queue rows (2 dark); preparation fetches 8. A stale row waits up to 5 s,
  then toasts "Try Again"; replacing the next URL cancels stock gapless preload.
- NetEase playback/cached files never enter local library, Favorites, Recently Played,
  recentplay/oftenplay, Queue History or listening history. Verification is Unicorn with scripted
  servers, not device timing, audio continuity, long URL keep-alive or download throughput; one
  transfer at a time.
- `netease-cookie` and the import file are plain text on the card; the import file is removed only
  after verified import. Signing out deletes the cookie but not network logs; cached audio remains
  until evicted/removed.


## Possible improvements

- Keep response compatibility/quality fallback; hardware-check playback/URL rotation/throughput/
  Bluetooth; lyrics line-synced, downloads serial, stream rows out of gapless preload.

**Known gaps:** partial downloads resume while running/after boot reload; list cache trims by
mtime; liked set is memory-only per account.
