# TIDAL

**Sources:** `patch/tdapi.h`, `patch/tdnet.h`, `patch/tdparse.c`, `patch/tdnet.c`, `patch/tdapi.c`,
`patch/acache.c` (the shared cache folder),
`patch/tdsrc.h`, `patch/tdsrc.c`, `patch/tdauto.c`, `patch/lvtd.h`, `patch/lvtdshelf.c`, `patch/lvtdfeed.c`, `patch/lvtdhome.c`,
`patch/lvtd.c`, `patch/lvtdpage.c`, `patch/lvtdartist.c`, `patch/lvtdauth.c`, `patch/lvgl/lvcard_tiles.c`, `patch/tidalgen.c`; `TIDAL_CRED_PINS` and `GENRES_PINS` in `tools/pod_pins.py`.

An LVGL TIDAL client that replaces the stock TIDAL entry in M1+ Music (`home_open(HOME_TIDAL)` in
`patch/m1plus.c`) while leaving stock V2.3's TIDAL binary code and UI assets completely untouched
(available via `/mnt/mmc/m1plus-off` or Shanling Home).

## Architecture

```
tdparse  ->  tdnet  ->  tdapi  ->  tdsrc (lib_td)  ->  LVGL pages (lib_src_t)
 JSON,       HTTPS,     worker,    records, queue,     Albums, Album, Artists,
 base64,     OAuth2,    caches,    row state, fav      Songs, Playlists, Search
 covers      tidal.conf covers,                        lvtdhome.c (home), lvtd.c (New, Genres ...)
                        JIT play                       lvtdartist.c (an artist)
                                                       lvtdauth.c (QR Sign-In, Account)
```

- **No new binary hooks in `demo`.** Opening TIDAL routes through `home_open(HOME_TIDAL)` in
  `patch/m1plus.c`; JIT stream playback plugs into the existing playback hooks (`rd_start_player`,
  `rd_auto_change`, `rd_save_stop`, `rd_save_start` in `patch/radio.c`, and `sbs_play_record` in
  `patch/sbsrc.c`).
- **Untouched stock TIDAL UI + Genres crash guard.** The previous stock-Tidal keyboard hook (hook
  27) and `ui/tidal/tidal_serach_page.bin` edit are removed so stock V2.3's TIDAL pages remain
  original for fallback. Hook 50 (`patch/tidalgen.c`, `tidal_genres_parse`) stays active so stock
  TIDAL's Genres page (still reachable via Shanling Home) rejects non-array error JSON cleanly
  instead of crashing `demo` and triggering a watchdog reboot.

## Authentication and persistence

- **OAuth2 Device Authorization (`patch/tdnet.c`, `patch/lvtdauth.c`):** reads stock's official
  TIDAL `client_id` (`0x7541d4`) and `client_secret` (`0x7542fc`) from pinned `demo` rodata at
  runtime (`TIDAL_CRED_PINS`). Requests a device code from
  `https://auth.tidal.com/v1/oauth2/device_authorization`, renders `verificationUriComplete` as a
  QR code via `patch/qr.c` above the short URL (`LVC_CUST_BIGHERO`), and polls
  `https://auth.tidal.com/v1/oauth2/token` until authorized or expired.
- **Stock-compatible `/mnt/data/tidal.conf`:** saved atomically (`.tmp` + `fsync` + `rename`, mode
  `0600`) in stock's exact `0xa44`-byte binary layout (`+0x116` `token_type`, `+0x122`
  `access_token`, `+0x522` `refresh_token`, `+0x929` `sessionId`, `+0x96c` `userId`, `+0x970`
  `countryCode`, `+0x978` `username`, `+0x9b8` `email`, `+0x9f8` `birthday`). Existing stock
  sessions work without signing in again, and signing in here works in stock fallback too.
- **Automatic token refresh:** `tdn_api` refreshes `access_token` once via `refresh_token` on HTTP
  `401` and retries the request. A refresh that got no answer fails as the network does; only a refused one ends the session.
- **Streaming & download quality:** streaming quality aligns with stock's four levels (`0` Low / `LOW`, `1` High /
  `HIGH`, `2` Lossless / `LOSSLESS`, `3` Hi-Res / `HI_RES_LOSSLESS`), synced with `/mnt/data/config.ini` `[SYSSET]
  QUALITY` and `TIDAL_QUALITY_VAL` (`0x981298`). Download quality persists separately in
  `/mnt/data/m1plus/tidal-dl-quality` (`Same as Streaming` or `0..3`); cache promotion only reuses cached audio that
  matches the effective download quality.

## Browsing, search and info

- **Pages:** `lvtdhome.c` (`For You`, `Discover` and `Collection` behind a bar, [LVGL pages](lvgl.md)), `lvtd.c`
  (New, Top, Rising and A–Z Genres), `lvtdpage.c` (Moods, Decades, Hi-Res and what their links open), `lvtdauth.c` (QR Sign-In, grouped Settings with Streaming/Download Quality
  pickers, own-playlist picker and ambient-blur Artist/Album Info), and shared
  `lib_src_t` pages via `lib_td` (`patch/tdsrc.c`, including own-playlist create/rename/delete, playlist-style Radio,
  persisted Tracks sort/filter, local pull-down collection filter on Albums, Artists, Tracks and Playlists, `Downloads` with [two views](songs.md#albums-and-songs), offline album browsing and whole-album removal, the queue as `LS_DOWNLOADING`,
  and album `MAX` badges). Track `Get Info` loads TIDAL credits in `patch/lvextra_pages.c`. `Recent Activity` records played albums, playlists, mixes, and artists (not
  page opens). List refresh checks connectivity and card availability so painting a track only reads memory.
- **Add to Playlist** is of a track, or of a whole radio or mix from the page's "...", in the order shown. The tracks go
  in lots (`td_run_pl_add`), as TIDAL limits a request; what the playlist has already is left out. One track TIDAL no
  longer has fails when it is the only one, and is left out of many. So the count of a new playlist is asked for after
  its tracks went. A song someone waits for goes before each lot. Lots that went stay when a later one fails, and so does
  a new playlist: the toast says so, as a second try would make a second playlist. What came in part
  (`tda_cut`: a page failed, or TIDAL gave fewer rows than its total) is loaded again instead of added. All of a radio
  is what its page shows, the first 50 of TIDAL's.
- **Home:** each view keeps its place. It opens on For You, without Wi-Fi on the collection, and never turns by itself
  when the Wi-Fi comes back. Discover is asked for when it is first opened, each of its parts as its place comes near
  the view. The status line shows only what the view does not say itself.
- **TIDAL's own pages (`tdp_feed`, `lvtdfeed.c`):** For You and the staff picks are v2 feeds (`v2/home/feed/static`,
  `v2/home/feed/editorial`), read page by page behind a cursor; Moods, Decades and Hi-Res are v1 `pages/`. TIDAL
  publishes neither. v2 refuses a request without an `x-tidal-client-version` header, and For You falls back to v1's
  `pages/for_you` when v2 gives nothing. The groups, their order and titles are the server's (`td_locale`: Chinese or
  English). A group nothing can be shown of is left out, a track among other kinds stands for its album, and only a
  group of one kind has a list of its own. A v2 list is asked for whole: its paging is unknown.
- **Covers on their way:** a tapped cover or tile becomes the head of the page it opens and goes back on Back
  (`lvtd_tap_from`, [one page over another](lvgl.md#one-page-over-another)); headings, songs and links slide.
- **Shelf covers:** all shelves share a few pictures (`SHELF_POOL`), as a feed has more covers than memory allows. A
  shelf must be worked on (`lvtd_shelf_work_burst`) only near the view, or it takes pictures from those that show.
- **Few requests:** a shelf whose heading opens the whole list holds only the first few (`LVTD_SHELF_FEW`) and asks for
  the covers in view. Of a Discover or genre list only the first page is read; the rest follows when the list is opened
  (`tda_explore_rest`).
- **An artist (`lvtdartist.c`):** `albums_open_src` sends TIDAL's artists there (and Subsonic's, each with its own `lvar_source` table): a card page with the photo over its blur
  (`lvc_model.photo`), Play (the top tracks, in order) and Info, the first top tracks, then the albums and the singles
  as a shelf each. A shelf's heading opens the whole list when there is more. What is under a list still
  loading waits for it, so nothing moves; the pills come with the songs, in the place
  kept for them (Info alone when there are none). Compilations are not asked for.
- **Covers by address:** a mix's picture is a generated one with an address of its own, not an image id. `td_image_note`
  keeps the address under a made-up id, in memory. v2 leaves out the photo of many artists that have one: such a cover
  is asked for by the artist (`TD_PHOTO_ID`), and the worker reads v1's `/artists/<id>` first.
- **Failures:** the collection, For You and Discover retry a network or parse failure by themselves (`tda_may_fetch`), never a
  refused session: that waits for Refresh Session or a new sign-in (`td_stat_clear_unauth`). A collection sync is all or nothing per list; a Discover or detail list keeps the pages before a
  failed one and asks again when reopened (not playlists or artist releases).
- **Old lists:** playlists, mixes, feeds, genres and an artist's page are asked for again when opened after a while
  (`td_keep_s`) or after Refresh (`tda_refresh_lists`), only at an open, so no list changes under a finger. Their age
  is wall-clock time: `time_now_ms` may stand still in standby.
- **On-card persistence (`/mnt/mmc/.m1plus/tidal/`):**
  - `col.idx` / `recent.idx` / `search-history`: synced collection snapshot, recent activity and dedicated search history.
  - `covers/`: 320×320 JPEGs (falls back to `/tmp/m1plus-td/covers/` without an SD card); greyscale covers are
    re-saved in colour (`pv_colour`) because stock's loader rejects single-channel images.
  - `cache/`: abortable background shadow cache & next-track prefetch, the oldest files evicted (`patch/acache.c`, shared) past the size
    chosen in Settings (`/mnt/data/m1plus/tidal-cache-size`, a digit: `ac_mb`). A smaller size is applied at once
    on a thread of its own: evicting gigabytes would hold up the UI, and TIDAL's worker takes no job without Wi-Fi.
  - `downloads/` + `dl.idx` + `lyrics/`: pinned offline downloads (never LRU-evicted, bundled with cover and
    `.lrc` lyrics, clearable in Settings). Downloads verify `Content-Length` and container headers (`.flac` STREAMINFO / `.m4a` `ftyp`)
    before atomic publish. A blocking mutex serializes index writes and rollback. Readers use the short state lock,
    which stays free during card I/O. `dl.idx` belongs to its card: when the file is not the one last read or written
    (`td_dl_moved`), it is read again before anything is written. Loading it lists the folder once and drops missing
    files; a corrupt one is dropped when it is played.
  - `dlq.idx`: the waiting downloads, read together with `dl.idx` and gone when the queue is empty. The worker writes it
    (`td_dlq_save`), so adding a playlist costs the UI thread nothing. They start when TIDAL is first used on Wi-Fi.
    While the card cannot read either file, no download is added or cleared.
- **Downloads give way:** any page or playback request cuts off the running transfer (`td_job_cuts`), which goes on
  from its `.part` file afterwards (a Range, or the DASH segment; `tdn_part_t`, in memory only). There is no time limit
  on a transfer, only on a stall. A download holds off standby, and one that fails is told in a toast. A temporary failure is tried again a few times (`TD_DL_TRIES`); a track
  cut off goes on with the manifest it has, so that a cut costs no new request.
- **The prefetch gives way** to downloads too, and is dropped, not resumed. Both take a cancel token (`patch/m1job.h`)
  before they look for waiting jobs, and `td_enqueue_ver` cancels after its job is waiting, so no request is missed.
  Clear Cache and a stop of the playback drop a waiting prefetch as well (`cache_drop`).
- **Genres safety:** `tdp_genres` requires a JSON array root and rejects non-array error objects without crashing.

## Playback

- Queue records carry synthetic IDs (`<= -0x20000000`) and `REC_PATH` `td://<track_id>`, keeping standard
  Now Playing, Queue, Lock Screen, Display Modes, PEQ, Crossfeed, AVRCP and hardware keys active.
- `td_start_player` prefers verified local files (`downloads/`, then `cache/`) before JIT `playbackinfopostpaywall`
  resolution. Uncached `HI_RES_LOSSLESS` DASH tracks start via `LOSSLESS` BTS for immediate playback; Downloads
  and background prefetch remux DASH FLAC (`dfLa` + `mdat`) into standard `.flac` files (`patch/tdnet.c`,
  `patch/tdparse.c`).
- `td_auto_hold` holds off `mclAutoChange` while resolving or after errors. A track TIDAL refuses is skipped
  (`td_skip_tick`), at most once through the queue; without a network or a session the queue waits. An output change
  goes on at the same position (`td_save_stop`). A 1 s keep-awake timer prevents standby during playback; `sbs_play_record` skips writing `td://` paths into `/mnt/data/database.db`, and `patch/recent.c` skips `td://` paths so TIDAL tracks do not populate Home Recently Played.
- **Gapless and Crossfade:** only into a track whose file is on the card (`td_joinable`); stock would send the player
  `td://<id>`, so `patch/xfadeset.c` swaps in the file's path for the call ([Crossfade](crossfade.md#preload-coordination-and-gapless-bridge-patchxfadesetc)).
- **Autoplay (`tdauto.c`):** while the last song of the queue plays in List play, songs of its Track Radio go to the
  queue's end, a few at a time, so the next lot comes from the last of them. They are added early, not at the end, so
  that Up Next shows them and the first one is fetched ahead. The queue ends as before after Clear (Undo or another
  queue takes that back), without Wi-Fi, when the radio gives nothing, or when the last song is not from TIDAL. Setting:
  `/mnt/data/m1plus/tidal-autoplay`, on unless `0`.
- **Queue length:** as Subsonic's (`SBA_QUEUE_MAX`). A Shuffle of a longer list takes tracks from all over it (`sbs_stride`).
- **Lyrics:** 2-slot in-memory cache (current + prefetched next track) with disk fallback to `lyrics/<id>.lrc`
  for downloaded tracks, read via `tda_lyrics` ([Lyrics](lyrics.md)).

## Limits

- Offline, Play and Shuffle queue only the tracks on the card.
- Live uncached `HI_RES_LOSSLESS` DASH tracks fall back to `LOSSLESS` BTS on first play; prefetched next
  tracks, replays and Downloads play the full remuxed 24-bit `.flac` locally.
- Playlist track reordering is not included; use the TIDAL app or web client for that.
