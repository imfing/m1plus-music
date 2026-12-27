# Get Info

**Sources:** `patch/lvextra_pages.c` (`lvsonginfo_open`, the page) on `lvc_view` (`patch/lvgl/lvcard.c`,
[lvgl](lvgl.md#settings-and-grouped-cards)), `patch/lvgl/lvcard_extra.c` (`LVC_CUST_SONGHEAD`, the head),
`patch/songinfo.c` / `songinfo.h` (`songinfo_probe`, the facts).
A track's details page, opened by the Get Info row of the track rows' "..." sheet
([rowmenu](rowmenu.md)).

`songinfo_open(rec)` copies the title (the file name when empty), artist, album, path and CUE start/end of
the row's `stSongInfo`, so the caller may destroy the record at once; no timer, nothing written. It returns
-1 with no record or failed open, and a second open while the page is on top opens nothing.

## Content

- **Head** (no card): the cover, 96 px at x 16 with 8 px corners, then the title (22 px, at most three
  lines), artist and album (16 px grey, one line each, left out when empty) at x 124, 184 px wide,
  centred on the cover's height. With three title lines and both names the head is 120 px high.
- **Cover:** the Cover Flow cache file of the track's own album key, else the file of the library's
  album record of that name (`cc_album_rep_key`), else the placeholder. A collab "A; B" has no
  file under its own artist, because the cache is named after the row `getAllAlbum` lists. That is
  one targeted query at open, none when the own file exists or the track has no album tag: stock's
  album statement filtered by name (`COLLATE NOCASE`, quotes doubled, a name over 250 bytes asks
  nothing). The Library filter rewrites it like every album list, so the record is the one the full
  list has, whatever order SQLite scans in. No album list is loaded, `*pdeq_showlist` is untouched
  and no cache job is started.
- **Details card**, a label (21 px) and its value at the right (18 px grey) per row, a row with no value
  left out, in order: **Format** (the extension upper-cased), **Sample Rate** (`44.1 kHz`), **Bit Depth**
  (`16-bit`), **Bitrate** (`N kbps`), **Duration** (`m:ss`, `h:mm:ss`), **File Size** (decimal units:
  `845 KB`, `36.4 MB`, `1.23 GB`).
- **Location**, a caption over a card with the file's place, wrapped: `SD:/Music/...` or `OTG:/...`.

Now Playing's track information ([lvgl-player](lvgl-player.md)) writes the size and the place with the same
`songinfo_size` and `songinfo_place`.

## Sources

One read of the file's first 2 KB (a second after an ID3v2 tag, skipped by its synchsafe size):

- FLAC STREAMINFO (rate, bits, total samples), a WAV `fmt ` chunk, an Ogg Vorbis identification
  header (rate);
- for an MPEG extension only (MP3, MP2, MP1, MPA, MPGA), the first MPEG audio frame header whose
  next frame, when inside the bytes read, has a matching header (rate).

The size comes from `cc_file_size`. The duration comes from, in order: a CUE track's own end minus
start, the durations table ([album page](album-page.md)), FLAC's total, else TagLib's length of
this file (`dur_probe`, one open on the UI thread, not stored).

## Limits

- Bitrate is the file's average (bytes over seconds, including tags and art), not a stream value.
  It is hidden for a CUE track.
- Sample rate and depth of M4A/AAC/ALAC, Opus, APE, DSD, WMA and other formats are not readable, so
  their rows are hidden. The bit depth of every lossy format is hidden too.
- A missing file shows Format and Location only.

## A Navidrome track

`songinfo_open` asks `sbs_track(rec)` first. A Navidrome record (`nd://`) is not a file, so the
page takes its facts from the source's row: Format (the suffix), Sample Rate / Bit Depth (what the
server sent, else the downloaded file's first bytes), Bitrate (the server's figure), Duration, Size
(the server's, else the file's), and **Location only for a downloaded track** (the local file; the
server's own path is not kept). The cover is the cached Navidrome picture, else the placeholder;
nothing is requested. No file is read for an undownloaded track and TagLib is never used
([subsonic](subsonic.md)).
