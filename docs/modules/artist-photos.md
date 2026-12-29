# Artist photos

**Sources:** `patch/artistphoto.c` (`patch/artistphoto.h`), `pv_square` in `patch/pccover.c`, `cc_build_add_artist`
in `patch/covercache.c`, the artist stage of `hc_on_start` in `patch/homecover.c`.

Round artist pictures for the local library: found beside the music, or picked online.

A photo is a picture the user puts beside the music (found automatically), or one picked online for one artist
with **Find Artist Photo** on the artist's page (`ap_pick`, [onlineart](onlineart.md) "Artist photos"; never
automatic). A server's pages never look for library photo files: their picture is the file `src->cover` names
for the artist record ([subsonic](subsonic.md)).

## Discovery (worker, per artist)

For each album of the artist, from its first track's folder `D` (a disc folder like `CD1` or `disc-03` is stepped
up once, giving the album folder `A` and its parent `P`), in order:

1. `P/artist.jpg|jpeg|png`, 2. `A/artist.*`, 3. `P/folder.*` (never `A/folder.*`: that is the album cover).

Each tier is tried over all the albums before the next, and every matching file of a folder is tried, so a
corrupt `artist.jpg` does not hide a valid `artist.png`. Names match in any case; regular files only; a JPEG over
6 MiB or a PNG over 1 MiB, or one that does not decode, is passed over.

- **Purity**: a folder counts only when every album the library has under it is by that artist, which rejects
  `Various Artists/`, genre and root folders. An album with no artist conflicts with everyone (an `artist.jpg`
  in its own album folder still works).
- Tier 3 also needs the folder's name to give the artist's key.
- An album is located by its first track only.

## Key and cache

**Key** (`ap_key`): `cc_fnv` of the name trimmed, ASCII case folded, without a leading "The "; no accent folding,
no splitting; blank is no key. Artists and Album Artists share by name. `ap_key` is the one entry: no other code
may hash a name differently.

**Cache** (`AP_DIR`, the card's `artists` folder): `a<key>-168.jpg` (header), `a<key>-44.jpg` (rows),
`a<key>.src`, `a<key>.pick`, `a<key>.try`.

- Both pictures are squares from one decode (`pv_square`): a landscape source is cut at the centre, a portrait
  one from a third of the extra height, so a head near the top stays in. A source under 168 px is not enlarged.
  An interlaced PNG cannot be cropped in one pass, so it gives no photo.
- **No photo = an EMPTY `-44` file** (`-168` and `.src` removed). `-44` is published last, so a non-empty one
  means both exist.
- `.src` is text: `m1plus artist 1`, `src: <path>`, `size: <bytes>`, `mtime: <seconds>`, `end`.
- `.pick` marks a picked photo. While it and the `-44` file exist no automatic build touches the artist, so it
  also wins over an `artist.jpg` added later. Removing the marker is the only way back.
- **Publishing** is under `ap_mutex` (never held over a decode), because the cover worker and the network worker
  both write entries. `ap_make` decodes into temporary files first; an automatic build stops if the artist is
  picked by then; a failed publish restores the old files. A save is whole or leaves the artist as it was, and
  only a whole one moves `ap_epoch`.
- `.try` is written before discovery and removed after. One found at the start of a job means the last attempt
  died or hung, so the artist gets the empty marker and one file cannot hang every pass.
- Clear Cover Cache does not touch `AP_DIR`.

## Building

The [Home pass](homecover.md#artist-photos) queues one job per artist without a `-44` file, or for every artist
under [Rebuild Artist Photos](homecover.md#rebuild-artist-photos). Existing results are otherwise only re-checked
for the artist whose page is opened. A library over `AP_LIB_MAX` (8000) albums gets no artist photos; a pass
holds at most `CC_MAX_JOBS` jobs. An artist whose track path no longer exists gets no marker (retried next pass).
Nothing blocks the UI thread.

## Purity map

The worker cannot query the stock database, so the Home pass keeps what the purity check needs in
`AP_DIR/purity`: for each album folder and every folder above it, the one artist key under it (0 = conflict).
`ap_lib_save` writes it once (UI thread, before the worker starts) through `purity.tmp`: magic `0x31555041`,
entry count, check word, then (folder FNV, key) pairs, at most `AP_PUR_MAX` (24576) entries. A pass that cannot
make one removes the old file, so a map never describes another library. It is as old as the last Home pass.

## Re-check on open

`ap_recheck(name, tracks)`: the artist's [Albums page](albums.md#artist-photo-re-check) hands over the first
track of each album (at most 64 folders). It needs the worker free and never waits for it; skipped otherwise.

- `.pick` with a `-44` file: nothing. A `.try` strike: the empty marker.
- A photo: one `stat` of the source in `.src`. Same size and mtime: **nothing else happens** (no folder listed,
  nothing written; a photo with no readable `.src` is left alone). Changed or gone: discover again; if nothing
  is found but the old source is still there, it is made again.
- An empty marker or no `-44` file: discover again.
- **Without a usable map** only the album folders are searched and a miss concludes nothing (no marker, and a
  removed source does not become one), so a later full pass can still find a photo in a parent folder.

A result that made, replaced or removed a photo bumps `ap_epoch`. The Artists page behind decodes every circle
again when in front with a moved epoch; a row whose file was missing while a set ran is looked at again after it.

## Showing the photos

`ap_lookup(name, size, url)` (UI thread, opens files: never from a paint) tries the name's key, then the **lead
artist's** (`ap_lead`, [artist-split](artist-split.md#separators); the cache never holds a file under the full
name). It answers photo, lead's photo, none (the marker) or unknown (the pass has not been there).

Rows are looked up and decoded one a tick, nearest the middle first, not while the list moves. **The decode is on
the UI thread**, because the stock image loader is not thread safe and the cover worker owns no UI objects. The
"Unknown Artist" row is never looked up.

A row without a photo shows the placeholder circle (`ap_placeholder`); the artist's
[page header](albums.md#artist-header) shows nothing. Settings > Developer > Cache counts photos and markers
([homecover](homecover.md#cache-page)).
