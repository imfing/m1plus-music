# Subsonic (Navidrome)

**Sources:** `patch/sbnet.c`, `patch/sbparse.c`, `patch/sbapi.c`, `patch/sbdl.c`, `patch/libsrc.c`, `patch/sbsrc.c`,
`patch/lvnd.c` (root and Folders pages), `patch/lvndsrv.c` (Server and Sign In pages), `patch/ndroot.c` /
`ndfolders.c` / `ndserver.c` (entries).

Subsonic (Navidrome, Gonic, Airsonic and any compatible server) is a **library source**: the root page is a menu, and
the library pages are our own Albums, album, Artists, Playlists, Songs and search pages showing the server's music.
Strings say "Subsonic"; card folders and files keep the Navidrome names. Downloads go to `/mnt/mmc/Subsonic` and play
offline. The server directory browser is [Subsonic Folders](subsonic-folders.md).

Playback streams the server's original file (`format=raw` only, no transcoding), so sample rate and bit depth are the
file's. DSD never streams: it plays only after a download.

## What the user sees

- **Root page** (`ACT_SUBSONIC`, `lvnd_root_open`): a status line (synced, syncing with fill progress, downloading,
  or Not Connected), rows Albums, Artists, Songs, Playlists, Folders, Favorites, Downloaded, and a song count.
- The navbar is Search (only with `LS_CAP_SEARCH` and a saved server), "..." (**Sync Now**, **Server Settings**;
  signed out, Server Settings alone) and Now Playing.
- **No server saved:** "Not Connected" with **Add Server** and **Downloaded** (downloads stay after Sign Out).
- **Server page** (`lvndsrv_open`): URL, Username, Password (dots), **Sync Now**, **Sign Out** (asks first). The last
  two are hidden with no server.
- **Sign In page** (`lvndlogin_open`): URL (starts as `http://`), Username, Password; an empty password keeps the
  saved one, but one typed and then emptied does not. Address and password are English-layout, up to 127 bytes.
  - Sign In validates (`sba_conf_check`) and pings with that login (`sba_ping_try`) **before anything is saved**.
    Each ping has its own id and copy of the login, so a second attempt cannot save the wrong fields.
  - Success saves, clears the cache only if server or user differ, goes back and syncs. A failure shows the reason
    and changes nothing.
- **Library pages** show only what `lib_src_t.caps` allows: no Cover Flow, no Select. Recently Added and Year orders
  use the album records' creation time and year.
- **Artists:** the picture is the server's artist image (a `coverArt` id from `getArtists` / `search3`), cropped
  square; the artist page has no circle header until it is there. Until `getArtist` answers, albums come from
  `albums.idx` and tracks from the derived album files.
- **Search** (from Songs, or Albums / Artists "...") is the library's search page ([search](search.md)) with
  `search3` doing the matching by the server's rules: no pinyin or kana folding, no playlists, 20 each. A newer
  query is never overwritten by an older answer. History is `<cache>/search-history`.
- **Row marks:** downloaded, progress ring, waiting, DSD. Marks are not tappable. An undownloaded row offline dims
  its title.
- **Row sheet:** Play Next, Play After, Download / Cancel / Remove Download, Favorite (the server's star), Get Info
  ([songinfo](songinfo.md), from the cache).
- **DSD confirm:** tapping an undownloaded DSD track asks "Download to Play?".
- **Download** of an album or a playlist (the page's "..."): queues each track neither on the card nor waiting (failed ones
  are retried). A large list is queued across UI ticks, ends in one toast, and Clear, Sign Out or a changed login
  stops it.

### Playback-side pages treat a server track as a source track

A server track (streamed or downloaded; its `REC_ID` is in the queue map, `sba_rec_track`) is never treated as a
local one. Its `REC_PATH` is a stream address carrying the login token: it is **never shown, hashed, looked up or
used as a key**.

- **Cover:** `sba_rec_cover` (file, asked, none), never the library's album key, which would show a same-named local
  album's cover. Pages ask again while pending; the main menu's cover pane skips a server track.
- **Favorite:** Now Playing's star is the server's (`ls_favorite`); stock's handler is kept away with `RET_STOP`
  because it would write the address and token into `myfav`. A refused star puts itself back.
- **Find Cover & Lyrics** is refused ([onlineart](onlineart.md)): there is no file to write beside.
- **Queue page:** `qp_stream` tests the class word for stock streams; a server queue opens from a list class.
- **Info page:** the server size (`sba_rec_size`) and address, never the stream address.
- **Recently Played** (`recent_note`) skips stream addresses.
- **Stock's history:** `add_playrecord` would write the token into `recentplay` and `oftenplay`;
  `jal sbs_play_record` ([payload](payload.md) hook 28) skips any http path, and calls stock otherwise and with the
  kill switch.
- **Reboot:** a stream address fails stock's `access` test, so a stream does not resume; the queue map is memory
  only.

## Architecture

`sbnet` (HTTP, salted-token auth, JSON walker) -> `sbparse` (pure: no network, no files) -> `sbapi` (conf, cache,
metadata worker, queue map, covers) and `sbdl` (downloads) -> `sbsrc` (`lib_nd`: records, queue, row state and
actions) -> pages through `lib_src_t`. Library page entries take a source argument (`albums_open_src` and the like);
NULL is the unchanged stock path.

### The seam

**One `lib_src_t` seam (`patch/libsrc.h`); pages hold a pointer** (NULL = stock) and call it where they called a
stock query. Separate source pages would be copies that drift with every restyle. A source page hides Cover Flow and
Select through `caps`; `lib_nd` has `LS_CAP_SEARCH` only. Row state is read while painting, from memory only.

Source records have a synthetic `REC_ID` <= -3 (-2 is an artist's All Songs row), `REC_PATH` `nd://<id>`, and one
string at `+0x28` with the row's data, so a copied record is still enough to play, download, star, draw or find its
cover. Records stay stock-shaped, so painters and sorts are shared. Pages skip `cc_build_add` and the duration table
when `src` is set.

### Shared source-page behaviour (`patch/libsrc.c`)

- Cover retries are bounded (`ls_cover_due`, `LS_COVER_POLLS`). Lists are re-read only when `gen_rows` moves, not on
  download progress.
- **Loading:** cached rows show at once; `state` is asked only with no rows. `LOADING` shows one spinner, `OFFLINE`
  "Connect to Wi-Fi first", `FAILED` "Can't connect to the server". Artists does not read while touched or flinging.
- **Playlists** reads every playlist for its mosaic and count (`sbs_playlist_scan`), asking the server only for
  uncached ones; opening one refreshes it once per run.
- **Wi-Fi off:** browsing works from the cache; an offline request toasts. Losing Wi-Fi mid-stream is the stock
  player's problem.
- **Sign Out** clears the cache, cancels every download and stops a server stream. **Music files and their manifest
  are kept.** Another address or username does the same; a new password alone cancels nothing. Between
  `sba_dl_hold` and `sba_dl_release` the worker starts nothing, so no old id meets the new login and a refused save
  keeps the queue.

### Cache and requests

| Data | Fetched | Cached |
|---|---|---|
| Albums, Artists, Playlists, Favorites | the sync: root opens with a cache over 15 min old and Wi-Fi up, or Sync Now | `albums.idx`, `artists.idx`, `playlists.idx`, `starred.idx`, replaced whole (`getAlbumList2`, 250 a call) |
| An album's, artist's or playlist's tracks | when its page opens (cache first, refresh follows); an album's also from the Background fill | `al/<id>.idx`, `ar/<id>.idx`, `pl/<id>.idx` |
| Songs | the Background fill (`search3`, empty query, 100 a page); the Songs list also pages as it is scrolled | `songs.idx`, `songs.part` while paging |
| Covers | `getCoverArt` at 320 px (`SBA_COVER_PX`): visible rows, plus every album and artist picture after a sync | `covers/<hash of coverArt id>-320.jpg`; an empty file = no art; a greyscale one is saved again in colour (`pv_colour`); a file of `SBA_COVER_OLD_PX` is shown until then |
| Album cover by id | with the sync | `albcov.idx` (per album: hashes of its id and cover id, its row) |
| Fill cursor | with the fill | `bg.txt` |
| Search | `search3` | `search.idx`, `search-al.idx`, `search-ar.idx`, `search-history` |
| Downloaded tracks | no request | `dl.idx` and the files in `/mnt/mmc/Subsonic` |
| Star / unstar | at once | flag edited in place in `songs.idx`, `search.idx`, the album file; `starred.idx` replaced; all revert on a refusal |

- **A track shows its album's cover** (`sba_track_cover`, through `albcov.idx`): a song's own cover id differs and
  would fetch a file per song. The track's id is used only when the album has none.
- **Sync** needs only `getAlbumList2`: a refused artists, playlists or favourites list keeps the old file. A login,
  certificate, Wi-Fi, network or storage error fails the whole sync.
- **Requests** run on one detached metadata worker (queue of 8, then `SBA_QFULL`; the fill runs behind them). A
  missing list is asked again after 10 s (1.5 s after a full queue); an empty answer is final. A cover moves
  `sba_cover_gen`, not `sba_gen`, or grids would blank while scrolling.
- **Cache writes** are atomic and made only by the metadata worker, never the UI thread; 4 MiB stays free. A star
  goes through a 32-entry **star overlay** so the heart flips at once. **`starred.idx` is the truth for every
  heart**, so a star set from another client shows.

### Background fill

After the sync the same worker loads metadata while nothing else asks, only with Wi-Fi, in stages kept in `bg.txt`:

1. **Songs:** `search3` pages appended to `songs.part` (an fsync a page), ended by an empty page, a repeated first
   song (the server ignores the offset), `SBA_MAX_TRACKS`, or a short page at the sync's song total. An empty first
   page for a library with songs fails the run. Then rename to `songs.idx`, replay the last 16 stars, and **derive**
   `al/<id>.idx` for each album whose rows equal its `songCount`.
2. **Covers**, then 3. **artist pictures** (at most 6,000), one `getCoverArt` a step.
4. **Done** until the library signature in `sync.txt` changes (song count, seconds, album count, newest album time)
   or `SBA_BG_MAX_AGE` (7 days) passes. Another `SBA_COVER_PX` than `bg.txt` names goes back to step 2.

- **Yields to pages:** one bounded step at a time, only with no request waiting; a transfer is cut off when one
  arrives. It waits while a download runs.
- Sign Out or a changed server clears it. Login, certificate, full-card and storage errors end a run; others pause
  10, 20, 40, 60 s, and `SBA_BG_FAILS` (5) in a row end it. A 404, WebP or non-picture leaves the empty marker; a
  cover failing three times is skipped; no answer is never a skip. The next kick continues from the saved state.
- **Navidrome's stand-in picture** is a WebP with status 200, so a WebP body counts as no art. `artistImageUrl` is
  not used (filled for every artist). A JPEG or PNG stand-in cannot be told apart and is shown.
- `getIndexes?ifModifiedSince` and `getScanStatus` are **not used**: they differ between servers and move on scans
  that changed nothing.

### Downloads (`patch/sbdl.c`)

The shared request and file layer is in [network](network.md).

- **One worker, a queue of up to 1024** (`SBA_DLMAX`), oldest first. Rows wait in `dlq.idx` (one `O_APPEND` write,
  no sync: a lost line is a download asked again).
- **The queue is the worker's** (`patch/m1job.h`): only the worker changes slots and `dlq.idx`. The UI posts ordered
  messages (`sbd_post`: add, cancel, cancel all, resume), applied also mid-transfer; it reads the slots with
  unapplied messages laid over them (`sbd_view`). Not a shared state table, which rules out its races.
- **Survives a reboot** but nothing starts by itself: `sba_dl_resume` (root open or tick) or the next add. A cancel
  appends `-=<id>` first; the last line for a track wins. An unreadable `dlq.idx` is `SBA_STORAGE`: fetching stops
  and rows are kept.
- A failure that is not the track's (server, Wi-Fi, clock, certificate, network, login, card, memory) stops the
  worker and leaves the rest waiting, so the device may sleep; resume puts the stopped track last. A track's own
  failure does not stop it.
- **Files:** `/mnt/mmc/Subsonic/<artist>/<album>/<nn> <title>.<suffix>`, artist the ALBUM's, `<disc>-<nn>` from disc
  2. Names are cut and FAT-unsafe characters become `_`. An unknown file of that name is adopted, never overwritten;
  one owned by another track gets ` (2)`. Names compare case-folded (exFAT) and `st_dev` / `st_ino` are checked, so
  a second track never adopts and later deletes the first's file.
- **Safe resume** (`sbn_download`): the first byte saves `<part>.etag` (server, user, track id, strong ETag; without
  one no `.part` is kept). Resume needs it: `Range` + `If-Range`, a 206 from N to the last byte with that ETag, else
  from 0. A text, JSON or XML type or a redirect is `SBA_NOTAUDIO`; the finished file needs the announced length and
  a first byte not `<`, `{` or `[`.
- Failure words are `sbs_message`'s; a failure toasts once.
- **Manifest** `dl.idx`: a line per finished track, replaced atomically; over 4 MiB (`SBD_IDX_MAX`) it reads as
  empty and is never overwritten. A file deleted by hand is dropped when found gone.
- **Downloads join the local library:** the worker calls stock's `scanSpecFolder` per folder. Remove Download does
  not remove it there until the next scan.
- **Downloaded page:** waiting downloads first, under "Downloading" with **Clear**, then the manifest.

### Playback and the queue

A song tap starts at that track and keeps the current [play mode](shuffle.md#apple-style-shuffle).
Play starts in list order from the first playable track.

- Over `SBA_QUEUE_MAX` (500): a 500-row window from the tapped row. Unplayable rows (DSD not on the card, offline
  stream) are left out after the tapped row's own checks. Nothing wraps to the top.
- Shuffle takes up to 500 distinct tracks spread over the list by a coprime stride.
- Records carry the stream address (or the local file) in `REC_PATH` and go through `mclLoadPlayList`. Each id is
  noted in the **queue map** (`sba_queue_note`, `SBA_MAP_MAX` 1024), which finds cover, star and playing marker
  (`REC_PATH` cannot be compared: the address is salted). A failed build calls `sba_queue_undo` so the playing
  stream keeps its map. No stream address or a full map toasts "Can't play".
- **Scrobble** (`nl_scrobble`, `sba_scrobble`): once, after half the length or four minutes (four if unknown), by
  clock time between ticks. A guard refusal retries at the next tick. No offline queue, no "now playing", a repeated
  track counts once.
- **Keep awake** (`nl_awake_tick`): resets stock's power-off timers while a server stream plays or `sba_dl_busy`,
  with a 5 s grace. No hook.

### Songs memory

`songs.idx` rows are 820 bytes (41 MB at 50,000), so Songs reads 32 rows at a time (`sba_songs_window`) and holds the
first `SBS_SONGS_MAX` (10,000, about 3.4 MB). Past the cap the list counts as complete.

## Folders

See [Subsonic Folders](subsonic-folders.md).

## Files on the card

| Path | Content |
|---|---|
| `/mnt/mmc/.m1plus/subsonic.conf` | one line `url\|user\|secret` (salt and token, 48 hex digits; never the password), mode 0600 where the card allows |
| `/mnt/mmc/.m1plus/subsonic/` | the cache: `albums.idx`, `albcov.idx`, `artists.idx`, `playlists.idx`, `starred.idx`, `songs.idx`, `search*.idx`, `sync.txt`, `bg.txt`, `songs.part`, `al/`, `ar/`, `pl/`, `nd/` |
| `.../subsonic/covers/` | covers in the Cover Flow file format, apart from Cover Flow's folder (Rebuild Covers and Developer > Cover Cache do not see them) |
| `.../subsonic/dl.idx`, `dlq.idx` (+ `.tmp`) | the download manifest; the waiting downloads (removed when the queue drains and by Sign Out) |
| `/mnt/mmc/Subsonic/` | downloaded music, `.part` until complete; kept by Sign Out; scanned into the local library |

## Limits

| Limit | Value |
|---|---|
| Songs list | first 10,000 rows held (`SBS_SONGS_MAX`); `songs.idx` cut at 50,000 (`SBA_MAX_TRACKS`) |
| Albums / artists / playlists | 20,000 (`SBA_MAX_ALBUMS`) / 6,000 / 500 |
| Favorites | 3,000 tracks (`SBA_STARRED_MAX`) |
| Playlist / album tracks | 3,000 a list (`SBA_ALBUM_TRACKS`), parsed whole |
| Play queue | 500 tracks; queue map 1,024 ids |
| Response | 4 MiB (`SBN_RESPONSE_MAX`); a larger one fails whole (`getPlaylist` and `getStarred2` have no paging) |
| Download queue | 1,024 files (`SBA_DLMAX`), one at a time |
| Download stall | 512 B/s for 45 s |
| Free-space floor | 32 MiB (`SBA_RESERVE_KB`); the cache keeps 4 MiB |

A server that takes only the plain password (LDAP and the like) cannot be used.

## Credentials and network

**The password is not kept; the token is stored.** Sign In makes the secret once (`sbn_auth_make`): a random salt and
the token MD5(password + salt), sent with every request as `s` and `t`. Whoever reads the card gets a replayable
login for that one server, not the password. The file travels with the card (it is not in `/mnt/data/m1plus`, which
is for small settings). HTTPS verifies against `/etc/m1plus-cacert.pem`; plain HTTP is allowed for a LAN server.
`patch/sbnet.c` holds no page or playback state: callers register hooks through `sbn_init`.
