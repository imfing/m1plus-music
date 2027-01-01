# Get Info

**Sources:** `patch/lvextra_pages.c` (`lvsonginfo_open`), `patch/lvgl/lvcard.c`, `patch/lvgl/lvcard_extra.c`
(`LVC_CUST_SONGHEAD`), `patch/songinfo.c` (`songinfo_probe`, `songinfo_lyrics`, `songinfo_sent`), `patch/sorttags.c` (`st_look`),
`patch/lyrtag.c` (`lt_beside`).

A track's details page, from a track row's "..." sheet ([rowmenu](rowmenu.md)), Now Playing's More sheet and a song in
Files ([storage](storage.md)). Every caller gets the same page.

`songinfo_open(rec)` copies what it needs, so the caller may destroy the record at once. Nothing is written; -1 on no
record or a failed open; a second open while the page is on top does nothing.

## Content

- **Head:** cover, title, artist and album. The cover is the Cover Flow cache file of the track's own album key,
  else that of the library's album record of the same name (`cc_album_rep_key`), else the placeholder: the cache is
  named after the row `getAllAlbum` lists, so a collab "A; B" has no file under its own artist. The fallback is one
  targeted query (the Library filter applies); no album list is loaded and no cache job starts.
- **Details:** the tags (`GI_*` in `patch/songinfo.h`), TIDAL's credits, the sort names, comments and copyright.
- **Lyrics:** the words without times. The file is read when the tab is first chosen, once a page.
- **File:** the audio figures, dates and the place, `SD:/...` or `OTG:/...`.

A row without a value is left out; a value too long for its row stands under its label.

`lvsi_pick_tabs` gives a track only the tabs it can fill, and no pills when one is left:

| Track | Tabs |
|---|---|
| a file with tags, a downloaded Navidrome track | Details, Lyrics, File |
| a file without tags | File, Lyrics |
| a TIDAL or streamed Navidrome track | one page; Details, Lyrics when the player already has its lyrics |
| a CUE track, a podcast or an audiobook | one page |

Whether a file has lyrics is not known before it is read, so its Lyrics tab always stands. A server is never asked for
lyrics here.

## The tags

Stock's `toolsGetMusicInfo` opens the file once on the UI thread. `st_look` calls it and gets the file back while it is
still open, at the close payload hook 58 already stands in for ([sorttags](sorttags.md#reading-the-tags-payload-hook-58)),
so the tags stock's record has no field for and the audio properties need no second open.

- The library's title, artist and album win; the tags fill what a record lacks (Files has only the file's name).
- An album artist like the artist, and a sort name like its name, are not repeated.
- A CUE track's file has the disc's tags and spoken audio has its show's page, so neither is read.
- Without the pinned library (`st_find_props`) none of the file's objects is called: stock's own fields stay.
- U+2117 is not in the fonts and becomes `(P)`.

## Lyrics

What the server sent for a TIDAL or Navidrome track (`songinfo_sent`, by the track's id: a list's record has no queue
path), also for a downloaded one. Else the `.lrc` beside the song (`lt_beside`), else the song's own
([lyrics](lyrics.md#embedded-lyrics)). GBK text goes through stock's `toolsIconvConvertNew` in pieces, because it takes
three times the text on the stack. `lvtext_split_para` cuts the words into blocks the page shows whole.

## Sources of the figures

One small read of the file's head (a second past an ID3v2 tag): FLAC STREAMINFO, WAV `fmt `, the Ogg Vorbis
identification header, or for MPEG extensions the first frame header whose successor matches. What the head does not
say comes from TagLib's properties. The duration comes from a CUE track's own span, else the durations table
([album page](album-page.md)), FLAC's total, TagLib's length, or one more TagLib open (`dur_probe`, not stored).

TagLib's depth counts only for lossless containers (`gi_real_bits`): an `.m4a` at 16 bits can be AAC or ALAC.

## A Navidrome track

An `nd://` record is not a file, so `sbs_track(rec)` supplies the figures from the source's row. A downloaded track's
tags and file come first and the server fills the rest; an undownloaded one has no Location (the server's path is not
kept) and nothing is read or requested ([subsonic](subsonic.md)).

## A TIDAL track

A `td://` record (`tds_track`) is no file either: no Location. Once the track has played at the current Streaming
Quality, `tda_stream_info` supplies the actual format, sample rate and bit depth (or AAC bitrate) returned by
`playbackinfopostpaywall`; before playback it falls back to what the chosen Streaming Quality implies (for a hi-res
track at Hi-Res, format only). The cover is TIDAL's; one still on its way is waited for. TIDAL's date of a track is
when it was added there, so Year is the album's release ([tidal](tidal.md)).

## Limits

- Without TagLib's figure the bitrate is the file's average including tags and art; hidden for a CUE track.
- Stock has TagLib skip the audio properties of MP3, WMA, AAC, DSD and disc images: no sample rate or depth for those
  whose head is not read either.
- The page shows a bounded amount of lyrics (`LVSI_VERSES`).
- A missing file shows its format and place only.
