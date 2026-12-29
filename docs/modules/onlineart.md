# Find Cover & Lyrics

**Sources:** `patch/lvonlineart.c` + `patch/lvgl/lvlist.c` (the page), `patch/onlineart.c` (entries), the lookup in
`patch/pcnet.c`, `patch/pcjson.c`, `patch/artistphoto.c`.

An online lookup for the playing track: the album's cover (iTunes, Deezer, NetEase, Kugou) and its lyrics
(LRCLIB, else NetEase or Kugou). From an artist's page the same page finds the artist's photo. Stock's hidden
"Online search" row (plain HTTP) stays hidden and unused. The network is the Podcasts worker's libcurl client
([network](network.md)). No hook of its own.

## What the user sees

- **Cover & Lyrics** on page 2 of Now Playing's [More sheet](playmore.md) (`MORE_ART` in `patch/lvplay.c`), before
  Get Info and Delete. Dimmed without Wi-Fi, on streams and for server tracks: those have no local album key to
  write a cover under and no file to put `.lrc` and `folder.jpg` beside (`onlineart_can`, `lvoa_open_track`).
  Podcasts and audiobooks have no such row.
- **Find Lyrics** under "No lyrics" opens the same page on the Lyrics tab ([lyrics](lyrics.md)).
- **The page:** Covers | Lyrics tabs; both lookups start at once. Back cancels what runs; from a detail or
  confirmation it returns to the tabs first.
- **Covers:** a grid, at most `PN_ART_MAX`. **A tap saves nothing:** it shows the larger picture (never an upscaled
  thumbnail) with **Use This Cover** (**Replace Cover** with a `.pick` marker). Back writes nothing and removes the
  download.
- **Lyrics:** one row per candidate, exact match first, then by closeness of length, synced first among equals. A
  tap shows the full text with **Save Lyrics** (**Replace Lyrics** if `.lrc` / `.LRC` exists); no existing file is
  touched before that. Opened from the link, a save returns straight to the lyrics.
- Empty and failed states are a glyph, title, explanation and sometimes **Try Again**, which restarts only that tab
  (`pn_art_again`).
- A 503 or 429 shows "busy" with no automatic retry (LRCLIB answers uncached queries with 503 under load, so a
  busy `get` skips `search`): failing fast with a manual retry beats waiting.

## Services

All HTTPS with `/etc/m1plus-cacert.pem`; verification is never off. User agent
`M1PlusMusic/1.0 (https://github.com/imfing/m1plus-mod)`. URLs and limits are in `patch/pcnet.c`.

- The search term is artist and album (else title), cut per field on a character boundary. Answers go into the
  Podcasts buffer and the bounded extractors of `patch/pcjson.c` (no recursion or allocation).
- **Independent:** a failing or slow cover service is skipped silently; an error shows only when none answers, and
  a plain refusal gives way to another's more telling reason (`pn_art_bad`). Each fills the list up to its own
  mark, so unused places go to later ones.
- **Order** (`pn_art_rank`): the artist's album of that name, the artist's others, same name by others, the rest.
  Matching is containment in any case (`pn_like`), so different scripts do not match (周杰倫 / 周杰伦).
- NetEase and Kugou are the sites' own undocumented searches and answer almost anything, so `pn_art_take` filters
  them. Their `http` picture URLs are fetched over https; Kugou's `mobilecdn` host (stock's) has no valid
  certificate, `msearch` has.
- Deezer ends open API access in January 2027; it then drops out like any failed service.
- **Lyrics:** when LRCLIB has a synced text within `PN_LYR_NEAR` of the track's length, nobody else is asked.
  Otherwise NetEase, then Kugou, a few requests each (`pn_lyr_site`, `pn_song_rank`); their failures are silent.
  Their "no words" notes (纯音乐, 暂无歌词) and Kugou texts without time tags or not UTF-8 are refused.

## The worker

- One job slot in `patch/pcnet.c` (`PN_KIND_ART`, `PN_KIND_PICK`), `PN_BUSY` for a second; a Podcasts download is
  not a job and runs beside it. `pn_art` checks card, Wi-Fi, clock and CA bundle and starts one detached thread.
- The thread touches no widget or stock function; it writes a record the page polls, with a store barrier before
  every counter. The UI never waits on it.
- `pn_cancel` stops the transfer from libcurl's info callback; a page destroy leaves the worker to end.

## Where things are saved

- **Cover** (`pn_art_pick`, only from the pill): `r<key>-168.jpg` plus `r<key>-168.jpg.pick` in
  `/mnt/mmc/.m1plus/covers`, for the track's album key and the library's Albums row of that name. Our pages read
  the cache first and it survives a rescan; Rebuild Covers leaves a `.pick` album alone.
- **Folder picture:** the original JPEG also goes into the track's folder, replacing the first of `folder.jpg`,
  `folder.jpeg`, `cover.jpg`, `cover.jpeg`, else `cover.jpg` (`folder.png` wins in stock's order and is never
  touched). Stock Now Playing, lock screen and Cover Flow use it for tracks without embedded art. Not for the
  card's root; PNG answers go to the cache only.
- **Lyrics:** `<track>.lrc`, UTF-8, `.tmp` + fsync + rename (`pn_lyr_save`); plain ones show
  [unsynced](lyrics.md#unsynced-lyrics). If the playing track is still the same, the page reloads them as stock
  does after its own download: `mclLoadExLyric()` (safe on the UI thread) and `FORCE_REFRESH`.
- Scratch files in `/mnt/mmc/.m1plus/art/` go with the next lookup or page destroy.

Stock limit, no hook: a track with embedded art keeps it on stock pages and the lock screen.

## Artist photos (Find Artist Photo)

From a library artist's "..." card ([albums](albums.md); not composers, sources or Unknown Artist). It needs no
playing track and never touches covers, folders or lyrics. A grid of photos and the same confirmation (**Use This
Photo** / **Replace Photo**).

- **Deezer and NetEase are both asked** (no setting): Deezer needs no key and matches across scripts (周杰伦 finds
  Jay Chou) but misses some CJK artists, which NetEase covers. NetEase's search is undocumented and fails quietly.
- Same-name artists come first (`ap_key` ignores case, spaces and a leading "The "), then a few others, because
  the same artist under another spelling or script is among them (`pn_artist`).
- **Save** (`ap_pick`): square `a<key>-168.jpg`, `a<key>-44.jpg` and `a<key>.pick` in `/mnt/mmc/.m1plus/artists`,
  all or nothing, then `ap_epoch` is bumped. The marker keeps automatic builds off ([artists](artists.md)).
