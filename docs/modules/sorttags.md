# Sort tags

**Sources:** `patch/sorttags.c`, `patch/sorttags.h`, `patch/covercache.c` (`so_text`, `so_title`),
`patch/artists.c` (`ar_tag_text`), `patch/songs.c` (`sg_text`, `songs_title_rank`), `patch/lvsongs.c`,
`patch/libupdate.c`, `tools/pod.py` (`check_libtag_c`), `SORTTAGS_PINS` in `tools/pod_pins.py`.

Settings > Library > **Use Sort Tags** (`library-sort-tags`, off by default) orders artists, albums and songs by
their ARTISTSORT, ALBUMARTISTSORT, ALBUMSORT and TITLESORT tags: 米津玄師 tagged `Yonezu Kenshi` files under Y, not
under its pinyin M. Shown names never change; a name without a tag keeps the usual order ([artists](artists.md)). It
is off by default because taggers write sort names for other names too (`Bowie, David`), which moves them.

## Where it applies

Artists and Album Artists (order and section letters); Albums and Cover Flow (Title and Artist orders); Songs
(Title order and section letters, using our name order from [artists](artists.md) whenever Use Sort Tags is on);
a genre's, Hi-Res's and a local playlist's songs (Title, Artist and Album orders) and albums. Not the Genres and
Composers lists, Search, the Pod's lists or library sources (Subsonic, Tidal).

Pages call `st_begin` before ordering: it reads the switch and the table's header and reloads the table only when
the header changed, so the switch and a new scan show at the next list build. `st_person`, `st_album` and
`st_title` answer the sort name or the name.

## Reading the tags (payload hook 58)

Stock's insert path calls `toolsGetMusicInfo(1, record, path)` at `0x5f1d9c`; its last call is `taglib_file_free`
at `0x5f0dcc`, where the names are in the record and the file is still open.

- `st_scan_info` stands in for the first: it notes its stack frame and record, then calls stock. With the kill
  switch (read once a scan) it only calls stock and the table stays.
- `st_tag_close` stands in for the second, for every caller (also the boot-time tag reader): two compares, then
  stock. The second serves `st_look`, which hands the open file to [Get Info](songinfo.md#the-tags) on the UI thread. `toolsGetMusicInfo` also runs on the UI thread during a scan, so only a call within `ST_FRAME` bytes
  below the scan's frame counts.
- TagLib's property map has one key per tag in every format. Demo does not import the calls; `st_props` finds
  them from the bound `taglib_file_new` slot. The build pins the library (SHA-256, offsets, first words) and the
  payload compares the words once a scan.
- Tags are read whether or not the switch is on. CUE tracks have none. Multi-value fields pair each name with its
  own sort name (for Split Artists).
- The first sort name met for a name wins. A blank one, or one differing only in ASCII case, is not stored.

## The table

`/mnt/mmc/.m1plus/sort-names`: header (`M1SN`, entries, pool bytes, FNV-1a of the rest), sorted entries (two
FNV-1a of kind and case-folded name, offset), string pool. Artists and album artists are one kind, albums the
second, song titles the third. Size is bounded; a file with wrong size, sum or order counts as missing.

- `lu_commit` (Update Now, Auto Update): the table becomes what the scan read; none found removes the file.
- `lu_commit_folders` (Choose Folders): scanned names win, others stay. A scanned name loses its old entry even
  if every scanned file omits the tag.
- No card or no memory leaves the old file. A scan without a commit is dropped.

## Limits

- A library scanned before this feature needs one Update Now.
- Two albums or songs with one title share a sort name.
- Stock's repair of mislabelled encodings covers names only, not sort tags.
