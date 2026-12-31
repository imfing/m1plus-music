# Get Info

**Sources:** `patch/lvextra_pages.c` (`lvsonginfo_open`), `patch/lvgl/lvcard.c`, `patch/lvgl/lvcard_extra.c`
(`LVC_CUST_SONGHEAD`), `patch/songinfo.c` (`songinfo_probe`).

A track's details page, from a track row's "..." sheet ([rowmenu](rowmenu.md)) and Now Playing's More sheet.

`songinfo_open(rec)` copies what it needs, so the caller may destroy the record at once. No timer, nothing
written; -1 on no record or a failed open; a second open while the page is on top does nothing.

## Content

- **Head:** cover, title, artist and album. The cover is the Cover Flow cache file of the track's own album key,
  else that of the library's album record of the same name (`cc_album_rep_key`), else the placeholder: the cache is
  named after the row `getAllAlbum` lists, so a collab "A; B" has no file under its own artist. The fallback is one
  targeted query (the Library filter applies); no album list is loaded and no cache job starts.
- **Details:** format, sample rate, bit depth, bitrate, duration, file size; a row without a value is left out.
- **Location:** `SD:/...` or `OTG:/...`.

## Sources of the figures

One small read of the file's head (a second past an ID3v2 tag): FLAC STREAMINFO, WAV `fmt `, the Ogg Vorbis
identification header, or for MPEG extensions the first frame header whose successor matches. The duration comes
from a CUE track's own span, else the durations table ([album page](album-page.md)), FLAC's total, or one TagLib
open on the UI thread (`dur_probe`, not stored).

## A Navidrome track

An `nd://` record is not a file, so `sbs_track(rec)` supplies the figures from the source's row, with a downloaded
file's head as fallback. Location shows only for a downloaded track (the server's path is not kept). Nothing is
requested, TagLib is not used and an undownloaded track is not read ([subsonic](subsonic.md)).

## A TIDAL track

A `td://` record (`tds_track`) is no file either: no Location. Once the track has played at the current Streaming
Quality, `tda_stream_info` supplies the actual format, sample rate and bit depth (or AAC bitrate) returned by
`playbackinfopostpaywall`; before playback it falls back to what the chosen Streaming Quality implies (for a hi-res
track at Hi-Res, format only). The cover is TIDAL's; one still on its way is waited for. TIDAL's date of a track is
when it was added there, not its release, so no year shows ([tidal](tidal.md)).

## Limits

- Bitrate is the file's average including tags and art; hidden for a CUE track.
- No sample rate or depth for M4A/AAC/ALAC, Opus, APE, DSD, WMA and other formats; no bit depth for lossy.
- A missing file shows Format and Location only.
