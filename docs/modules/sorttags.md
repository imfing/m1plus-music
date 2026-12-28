# Sort tags

**Sources:** `patch/sorttags.c`, `patch/sorttags.h`, `patch/covercache.c` (`so_text`, `so_title`), `patch/artists.c`
(`ar_tag_text`), `patch/lvalbums.c`, `patch/lvcover.c`, `patch/libupdate.c` (`lu_end`), `tools/pod.py` (`TAGC`, `check_libtag_c`), `tools/pod_pins.py`
(`SORTTAGS_PINS`). **Tests:** `test/pod/sorttags.py`.

Settings > Library > **Use Sort Tags** (`library-sort-tags`, `1` on, anything else off, the default) orders artists and
albums by the ARTISTSORT, ALBUMARTISTSORT and ALBUMSORT tags of their files: 米津玄師 with `Yonezu Kenshi` or `よねづけんし`
files under Y, not under M (its pinyin). The names shown never change. A name without a sort tag keeps the
usual order ([artists](artists.md) "Order and the album Artist rule").

It is off by default because taggers write sort names for Western and Chinese artists too
(`Bowie, David`, `Chou, Jay`), which moves them to another letter.

## Where it applies

- Artists and Album Artists: the order and the section letters.
- Albums and Cover Flow: the Title order (sections, Cover Flow's letter) and the Artist order.
- Not: Songs, Genres, Composers, Search, the Pod's lists, and library sources (Subsonic, Tidal), whose names go
  through the same functions with no lookup.

The pages call `st_begin` before they order a list. It reads the switch and the table's 16 byte header, and reads the
table again only when the header differs from the one in memory; with the switch off it frees the table. So
the switch and a new scan both show the next time a list is built. `st_person` and `st_album` then
answer the sort name or the name itself; the answer goes through the name keys as any name does.

## Reading the tags (payload hook 58)

Stock's insert path calls `toolsGetMusicInfo(1, record, path)` at `0x5f1d9c`; its last call is `taglib_file_free` at
`0x5f0dcc`, where the names are in the record and the file is still open.

- `st_scan_info` stands in for the first: it notes its stack frame and the record, then calls stock. With the kill switch
  present (read once a scan, as Auto Update scans on a card insert) it only calls stock, and the table stays as it is.
- `st_tag_close` stands in for the second, for every caller (the player's tag reader at boot too): one comparison, then
  stock's call. `toolsGetMusicInfo` also runs on the UI thread during a scan, so only a call within `ST_FRAME` bytes below
  `st_scan_info`'s frame is the scan's.
- TagLib's property map has one key per tag in every format: ID3v2 `TSOP`, `TSO2`, `TSOA`; MP4 `soar`, `soaa`, `soal`;
  Vorbis `ARTISTSORT`, `ALBUMARTISTSORT`, `ALBUMSORT`. Demo does not import the calls. `st_props` finds
  `taglib_property_keys`, `_get` and `_free` from demo's bound slot of `taglib_file_new`; the build pins the library
  (SHA-256, offsets, first words) and the payload compares the words again, once a scan. Anything else reads no sort tags.
- Cost: nothing for a song whose artist, album artist and album are all known; one property map for a song without sort
  tags; one more for each tag read. The tags are read whether or not the switch is on.
- A CUE track has no file tags in stock's scan, so none here.
- A field of several values (`ARTIST` twice, `ARTISTSORT` twice, the same count) also gives each name its own
  sort name, for Split Artists. The joined name sorts by the first.

The first sort name met for a name wins. It is cut at 96 bytes. A blank tag, or one that differs from the name only in ASCII
case, is not stored.

## The table

`/mnt/mmc/.m1plus/sort-names`: the header (`M1SN`, entries, pool bytes, FNV-1a of the rest), the entries (two FNV-1a of
the kind and the name, ASCII case folded, and an offset; sorted), the pool of sort names. Artists and album artists are one
kind, albums the other. At most 32768 entries and 1 MB. A file with a wrong size, sum or order counts as missing.

- `lu_commit` (Update Now, Auto Update): the table becomes what the scan read; no sort tags at all removes the file.
- `lu_commit_folders` (Choose Folders): the scan's names win, the others stay. The scanner marks each artist,
  album artist and album from the stock record in a private copy of the old table. A marked name loses its old
  entry even if every scanned file omits the sort tag or leaves it blank. A later file can still supply the first
  nonblank tag. Names shared across folders follow the scanned files.
- The scanner skips writing an identical table only if the old body passed validation and the header still matches.
  No card, or no memory (to read the old table too), leaves the old file. `lu_scan_finish` drops what a scan
  without a commit read.

## Limitations

- A library scanned before this version needs one Update Now.
- Two albums with one title share a sort name, as they share a row in the library.
- Sort tags are taken as TagLib gives them: stock's repair of mislabelled encodings covers the names only.
