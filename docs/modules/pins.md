# Home pins

**Sources:** `patch/pins.c` / `pins.h` (file, API, covers, actions), `patch/lvhome.c` + `patch/lvgl/lvhom.c` (grid,
touch, reorder, sheet), `patch/grid.c` (tiles), `patch/rowmenu.c` (sheet rows), `patch/folders.h` (folders),
`patch/podcasts.h` (shows), file model `tools/pod_pins_home.py`, `PIN_*` in `patch/offsets.inc`.

Albums, playlists, songs, artists, folders and podcast shows pinned at the top of [Home](menu.md#home) as a grid of
covers that scrolls with it. No stock hook or address: `pins_start` uses the Home window's events and one decode timer.

## Layout

At most `PIN_MAX` pins in `PIN_COLS` columns, in the user's order (a new pin joins the end). A single row of one or two
is centred, as in Apple Music. Nothing pinned takes no space. Artists are circles; corners are cut in the alpha so a
lifted tile over its neighbours stays clean.

## Covers

Cached covers are pre-decoded within Home's warm-up budget, the rest one per tick, never in paint.

- **Album:** its cover key's cache file; else the shared placeholder.
- **Playlist:** the 2 x 2 mosaic of the album keys stored at pin time, so Home runs no query. A playlist with a chosen
  cover ([plcover](plcover.md#the-stored-choice)) shows that, and follows changes to it.
- **Made while Home is in front:** a tile without all its pictures looks again as the [cover build](homecover.md#the-build)
  goes on (`pins_refresh`) and at every to-foreground. A mosaic is made again in one tick, so it never goes back to the
  placeholder on the way.
- **Folder** and **show:** see [Folder pins](#folder-pins) and [Show pins](#show-pins).

## Touch

- **Tap** (`pn_open`): an album opens the album page, a playlist the Songs page (stock's if ours will not open), a song
  plays. An item the library does not list says "Not found"; the pin stays.
- **Hold:** the sheet, and drag is armed. Album: Play, Shuffle | Unpin Album, Add to Playlist | Play Next, Play After.
  Playlist: the same with Unpin Playlist, acting on its songs in playlist order (`pins_playlist_act`). Artist: Play,
  Shuffle | Unpin Artist. Song: Play | Unpin Song. Play and Shuffle act as the album page's do (`so_play`, Now Playing
  opens); Play Next and Play After go through `upnext_add` ([queue](queue.md), [rowmenu](rowmenu.md)).

## Reorder

Moving a held pin closes the sheet, lifts the tile and moves the others aside. Release inside the grid saves
(`pins_home_move` -> `pn_commit`; a failed save restores the order); outside, or a lost press, puts it back. A scroll
before the hold fires cancels the hold.

## The file

`/mnt/mmc/.m1plus/home-pins` (`PINS_FILE`). On the card: no card, no pins and nothing written.

```
M1P1\n
<kind>\t<key: 8 hex>\t<cover key x 4: 8 hex each, tab-separated>\t<name>\t<path>\n
```

One line per pin, at most 6.

| Kind | Key | Cover keys | Path |
|---|---|---|---|
| `a` album | FNV-1a of the title, ASCII folded (as Recently Played: stock groups by title) | first: the album row's | a track (may be empty) |
| `p` playlist | stock playlist id (from 0) | album keys of its songs, non-zero first | empty |
| `s` song | see [Song pins](#album-long-press-and-song-pins) | first: the album's | the file |
| `r` artist | see [Artist pins](#artist-pins) | first: the photo key | the scope |
| `f` folder | FNV-1a of the full path, case kept | up to four albums under it | the folder |
| `c` show | `pc_hash` of the show's folder name | first: feed url hash | the folder name |

A later kind adds a letter; every older reader then rejects the file.

- **A playlist pin is id and name**: stock reuses the lowest free id after a delete, so both are matched
  (`pn_pl_find`). Pinning a replacement under the same id replaces the stale entry.
- **Strict read** (`pn_load`): exact magic, at most 6 lines of exactly eight fields, known kind, non-zero key (a
  playlist's may be 0), no (kind, key) twice, lowercase hex, non-empty name, no control byte, newline-terminated,
  `PIN_STR`, `PIN_PATH`, `PIN_FILE_MAX` bounds.
- **Read errors never overwrite:** an absent or empty file is an empty list. An open or read error, or a file that does
  not parse, is unreadable: the display keeps its list (read error) or shows none, and every save is refused ("Can't
  update pins"). It is not repaired or backed up: a later version may have written it. The user deletes the file to
  start again.
- **A failed write changes nothing:** the list in memory is restored to the file's.
- Control bytes in tags become spaces and long fields are cut on a UTF-8 boundary (`pn_copy`).

## Interfaces

`patch/pins.h` has the `pins_pin_*`, `pins_unpin_*`, `pins_has_*` and `pins_label_*` calls. Each reads the file fresh
and writes it back; none needs a menu. A seventh pin toasts "Unpin an item first" (`PINS_FULL`). Home shows a change at
its next to-foreground. `pins_rename_playlist` (Rename) and `pins_move_playlist` (Import made it again under another id)
keep the pin's place.

Playlist entries: the playlist page's "..." card (`songs_pin`) and the Playlists long-press sheet
([playlists](playlists.md)).

## Checks against the library

Once per menu, `PIN_CHECK_MS` after it opened and in the foreground (never at boot, in a tick or in paint), an album
pin whose row has another cover key takes it.

**No pin is ever removed for a missing item**, only by Unpin. While Auto Update rebuilds `songtable` (card insert, end
of USB) a list is short but not empty, so gone and not-yet-scanned cannot be told apart. A tap says "Not found", Play
and Shuffle "Can't play", a song whose file is gone "File not found".

## Album long press and song pins

- **Albums pages** (`patch/lvalbums.c`, grid and list) and the **Recently Added album grid**
  ([recent-albums](recent-albums.md)): a hold on an album (not All Songs or "Unknown Album") opens the album sheet, run
  by `pins_album_act`. Add to Playlist marks all the album's tracks and opens the [picker](picker.md).
- **Album page "..."** (`lvt_more`): Select | Pin / Unpin Album, Add to Playlist | Play Next, Play After. No pin row for
  an untitled album; a source's page has [its own rows](album-page.md).
- **Recently Played** on Home has the same sheet ([recent](recent.md)).

**Song pins:** key = FNV-1a of the path, case kept. A CUE image's tracks share the file, so a song is path and
`REC_CUE_START`: a start above 0 is mixed into the key (`(h ^ start) * 16777619`) and the path field is
`<start>@/path` (1 to 9 digits, no leading zero). Name = title. Tap and Play start the album from that track. The album
is found from the song's own library record first (`pn_song_album`), then the saved cover key, title and path, so a
changed representative track or cover key does not break the pin. A record with no album tag is stock's "Unknown
Album" row (`REC_ID` -1). The entry is **Pin Song** / **Unpin Song** on the [track sheet](rowmenu.md)'s second page,
for card songs only.

## Artist pins

Key = FNV-1a of the name as the Artists page lists it (ASCII folded; a name of `PIN_STR` bytes or more, or without a
photo key, cannot be pinned), cover key = `ap_key(name)`, path = the **scope**: `0` Artists or `1` Album Artists (stock's
`artist_type` at pin time; empty tries both). With Split Artists on the name is the row's first name, so the tile opens
the page the row does.

- **Tile:** the artist photo, or the placeholder circle; nothing is fetched from Home, and a photo that appears later
  replaces it.
- **Scope:** `pn_artist_row` sets `artist_type` to the pin's scope for the queries, so a guest artist is found. A tap
  leaves the setting at that scope (saved, as the albums page reads by it); Play and Shuffle put it back.
- **Tap:** the artist's albums, as an Artists row. **Sheet:** Play, Shuffle (`songs_play_artist`), Unpin Artist.
- With no row of that name (gone, mid-scan, or Split Artists turned a joined name into another row) the pin stays.
- **Entries:** the Artists row long press ([artists](artists.md)) and the artist's Albums page "..." ([albums](albums.md)).

## Folder pins

Name = the folder's own name. Cover keys come from one album query over the path range
(`fileurl>='<path>/' and fileurl<'<path>0'`) at pin time; no cover pins all the same. `pins_folder_ok`: absolute, no
trailing slash or empty component, no control byte, at least three components (a storage cannot be pinned).

- **Tile:** mosaic, one cover, or the folder placeholder.
- **Tap:** `folders_open_pin`; Back at that level returns to Home. A gone folder or no card: "Not found".
- **Sheet:** with audio files directly inside: Play, Shuffle | Unpin Folder | Play Next, Play After (those files; left
  out while `upnext_refusal` would refuse). Without: Unpin Folder only.
- **Entries:** the Folders row sheet and the "..." card inside a folder ([folders](folders.md)).

## Show pins

Key = `pc_hash` of the folder name, name = the show's title at pin time (not refreshed), path = the folder name, cover
key = hash of the feed url (0 without one; never a cover).

- **Heal:** an import's first refresh renames its temporary folder. `pins_heal_shows` (UI thread: at a tap or sheet act,
  on opening Podcasts and after its refresh) moves a pin whose folder is gone to the unpinned folder with the same feed
  hash, in one write; a failure stays quiet and is retried. A pin without a feed is never healed.
- **Tile:** the show's picture as the Podcasts page ranks and size-guards it (`pc_show_cover`), decoded one a tick;
  else the placeholder, looked for again when Home comes back.
- **Tap:** `podcasts_open_show`; Back there returns to Home. A gone show: "Not found".
- **Sheet:** Play Latest (`podcasts_play_latest`: the local episodes queued, newest first) | Unpin Show.
- **Entries:** the show sheet ([podcasts](podcasts.md)). Unsubscribing unpins.
