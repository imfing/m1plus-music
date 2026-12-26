# The Folders page

**Sources:** `patch/lvfolders.c` (the page), `patch/folders.c` (`fol_*`: levels, order, play, delete,
the folder sheet, pins), `patch/viewsort.h` (row masks), `patch/songops.c` (`so_play_with`,
`so_selection`, `so_add`), `tools/pod_pages.py` (`ACT_FOLDERS`), `tools/pod_pins.py` (`FOLDER_PINS`),
`patch/rowmenu.c` (the long press sheets), `patch/upnext.c` (`upnext_refusal`).

The Extras Folders row (`ACT_FOLDERS`, arg `HOME_FOLDER`) opens our page in place of stock's
`folder_page`. LVGL draws it ([lvgl](lvgl.md#folders)). The stock page ([navbar](navbar.md),
[rows](rows.md) restyle it) is only the fallback when LVGL cannot open (`folders_open` returns through
`pod_home_open(HOME_FOLDER)`). No hook.

## What stock does (read from the binary)

- **A filesystem walk, not the database.** `toolsLoadDirectory(path)` lists one directory into the
  queue deque `*0xa08070`: folders first, then files with an audio extension (and `.m3u8`). `.`,
  `..` and junk names (`lost+found`, `System Volume Information`) are skipped; every other dot name
  is listed (ours hides them). It never touches `*pdeq_showlist`; `folder_enter` copies the queue
  into it only after a load that returned > 0.
- **The root** (`load_rootfolder`) is three fixed records: `SD` (`/mnt/mmc`), `OTG` (`/mnt/usb`),
  `CD Library` (`/mnt/mmc/Ripper`). Record type (`+0x34`): 1 playlist file, 2 SD, 3 OTG, 4 folder,
  8 audio file; cue start at `+0x48`. No tags are read: a file shows its file name.
- **State** is global: the layer (0 before the first enter, 1 the root, 2.. folders), the path, the
  title buffer (`"folder"` at the root), the stack of scroll offsets, the m3u path.
- **`folder_enter(index, yoffset)`**: index < 0 resets to the root; a tap on a storage checks the
  mount (-2 "No TF Card Found", -3 "No OTG Found"); a type 4 record appends `/name` and loads it; a
  type 1 record parses the playlist file; a type 8 record returns 8 and changes nothing.
- **Return -1 ("File Not Found") is mostly an empty load**: the directory held nothing stock lists.
  The path is cut back and the layer, offset stack, title and shown list stay as they were. It also
  comes from a folder that is gone or an unparsable playlist file. So a failed enter leaves the
  shown list valid and only the queue deque empty; ours calls `folder_reload` (`lvo_reload`,
  keeping the offset) after every -1.
- **`folder_back(&yoffset)`**: layer - 1, pops the offset; at the root it clears state and returns 0
  (the stock page then calls `navigator_back`). `folder_reload()` loads the current level again.
- **A file's tap**: `loadSongList(queue, name, cue, 1)` on the folder's files, then
  `navigator_to_with_context("playing_page", {queue, index, 1, 2})`. `g_class_type` is 1.
- **Select mode and its calls** (class 1 for both; pinned in `FOLDER_PINS`):
  - Delete: `batch_delete_file(1, ...)`. A folder is read with `toolsLoadDirectory` and each audio
    file in it leaves the library (direct children only; sub-folder files stay in the table until
    the next scan), then `remove_file` runs `rm -rf` on a directory, so **a folder goes
    recursively**.
  - Add: `batch_add_file(1, ...)` on a folder adds its **direct** audio files only. Playlist files
    and storages add nothing.

Both work on folder records, so our page passes them through `so_selection` unchanged.

## Our page

One window for every level: Back, the small title, "..." and Now Playing; the large title; Play and
Shuffle pills when the folder holds an audio file; one-line rows.

- At the root there is no "...". On a playlist file's tracks a Select button takes its place.
- The root title says "Folders" (stock's is singular); a folder shows its name.

### Rows

- A 24 px glyph at x 16: folder, storage (SD, USB, CD Library), playlist file or audio file
  (`fol_glyph`, `mod_icons.FOLDER_ROWS`).
- The name at x 56. A file shows its file name with the extension.
- A folder, storage and playlist file end in a chevron. The now-playing wave marks what plays (the
  playing file, a folder or storage holding the playing file of a folder queue, the playing playlist
  file; stock's `is_folderplaying` / `is_playing`). A favourite file has a star ([favset](favset.md)).
- Names starting with `.` are not shown. A folder with only such names shows "Empty folder".

### Covers

Stock's Folder cover switch (`foldercover_flag`, `FOLDER_COVER`) is read as each level is read and when
the window comes back. Off: glyphs, and the library is never asked.

- On: a row with a cover shows a 40 px picture at x 8 in place of the glyph. A row without one (storage,
  playlist file, a path the library lacks, an album with no cache file) keeps its glyph.
- A file's cover is its library track's album cache file; a folder's is the album of the first library
  track under it in path order. Our cache only: nothing is queued for stock's workers or built from this
  page.
- **Lookup cost.** No library list is copied. One row a tick, rows in view only, nearest the middle
  first, never while the list moves. One lookup (`fo_album_of`) is one `toolsQueryDbTable` (file:
  `fileurl='<path>' limit 1`; folder: `fileurl>='<path>/' and fileurl<'<path>0' order by fileurl limit 1`;
  a path over 300 bytes is not asked). So cost does not grow with the level's size.
- The album cover map (`cc_cmap_build`, one `getAllAlbum` query) is made on the first lookup and freed
  with the page. No map leaves every glyph.

### Levels and play

- A tap on a folder is `folder_enter`; a folder or storage with nothing to list toasts "No music in this
  folder" and stays; a failed playlist file keeps `msg_notfile`. Back is `folder_back`; at the root the
  window closes. So Back and Now Playing behave as stock and no window stack is kept.
- On return to the front the list is read again if another query replaced it (pointer, size, first
  record, as on Songs).
- **Play** is the first audio file in order (`SO_IN_ORDER`); **Shuffle** a random file with Shuffle on
  (`SO_SHUFFLE`, [shuffle](shuffle.md)). Both use `so_play_with` (class 1). A file's tap is
  `SO_ROW_ORDER` (in order from it, as an album page's track tap; a playlist file's track keeps the
  mode, `SO_KEEP`).

### Order

The "..." card ([lvgl](lvgl.md#menus)): **Select** and **Pin Folder** / **Unpin Folder** above **Name,
Date Modified, Type**. The pin row pins the folder the level lists: the parent directory of the first
record's url (`fol_level_path`; the stock path buffer is not read). There is none at the root, on a
playlist file's tracks, on a storage's own listing (not pinnable) or on a level with no record. The
ticked row is the order, its second line A-Z / Z-A (Date Modified: Newest First / Oldest First). A row
not ticked starts in its default direction; a tap on the ticked row reverses it.

- Saved first in `folders-sort` (`FOLDERS_SORT_FILE`): `0` Name, `1` Date Modified, `2` Type, `a`
  `b` `c` the same reversed; missing or anything else is Name A-Z; a failed save changes nothing.
  One order for every level, read at open; the level is read again from the top.
- **Folders come before files in every order and direction.** The stock list is never reordered:
  `vis` is sorted in place (`cc_heapsort`, ties by record), so rows, taps, Play / Shuffle's first
  file and Select All follow the rows shown. Marks stay by stock record.
- Name is `cc_key_cmp` (digit runs by value, case folded, no pinyin); Type is the text after the
  last dot (case folded), then the name (Z-A reverses the extension only; folders have no type and
  stay by name); Date Modified is the mtime from one
  `statx` per entry (`ft_statx`) taken when the level is read, newest first, ties by name.
- Stock records carry no mtime, so Date Modified costs one syscall per entry. It is offered only on
  levels of at most `FO_STAT_MAX` (2000) entries; a bigger level shows by Name and the card has no
  Date Modified row.
- The storages list has no card and is not sorted. A playlist file's tracks keep the file's order
  and have no card.
- **Play order.** The queue `loadSongList` builds is put in the order shown by `fo_reorder`
  (`so_play_with`: each queue record takes the rank of the row with its path, then the permutation
  is applied in place). Files the page does not show go last. **Add to Playlist** appends in the
  folder's listing order, not the order shown.
- **CUE images.** Stock lists one record per TRACK of a `.cue`, all with the image file's path
  (`+0x48` / `+0x4c` hold the start and end). So anything matching a record uses the path **and the
  CUE start** (`fo_reorder`, `so_play_with`, and the twins in `ipod.c`, `search.c`, `shuffle.c`).
  In every order the tracks of one image stay together in the CUE's order and are placed as the
  image file would be. Stock's comparator does the same.

### Select

- The card's Select row, or the navbar button on a playlist file's tracks ([lvgl](lvgl.md#select-mode),
  [selmode](selmode.md)). Not at the root.
- Marks are a bitset by record on folders and audio files (not storages, not `.m3u8` files, not dot
  names). A tap on a row toggles its mark instead of entering. Marks drop when the level is read again.
- **Delete** follows the stock handler: a kind 1 confirm with `msg_delfile`, or, when any marked
  record is a folder (stock removes it with `rm -rf`), "Delete folder and everything in it?"; the
  m3u check; `batch_delete_file(1, list, vector, 0, 1)` on the stock vector filled by
  `so_selection`; `msg_delfilesuccess`.
- **Add** is `so_add(1, ...)`: the stock playlist picker with `0x10001`. The stock Favourites
  question is not asked, as on the Songs page.

### Long press

A long press on a row opens its sheet (`rowmenu`, [rowmenu](rowmenu.md)). Rows have no "..." button.

- **No hold** in select mode, at the root (the storages) or on a playlist file's row (`.m3u8`). Rows
  inside a playlist file's tracks are audio files and get the track sheet.
- **An audio file** opens the Songs page's track sheet (`rowmenu_open_src`): Pin Song, Add to
  Playlist, Favorite, Get Info | Play Next, Play After. The record has a file name and no tags.
  Pin Song, Favorite (`checkFavExist` / `addMyFav` key on the file name, url and CUE times, as
  Now Playing's star does on a folder-played song) and Get Info (title falls back to the file name,
  the facts come from the file) all work on it. Add to Playlist is `so_add` on a one-bit selection of
  the record (`lvo_add_one`).
- **A folder** opens six rows: Play, Shuffle | Pin Folder / Unpin Folder, Add to Playlist | Play Next, Play After
  (`rowmenu_open_rows`, the album sheet's words and glyphs; the pin row only where `pins_folder_ok` of the record's url, glyph `rm_ic_pin` / `rm_ic_unpin`, acts silently), on its **direct** audio files only, as
  stock's Add does for a marked folder.
  - The files come from stock's `toolsLoadDirectory(url)` (`fol_listed_files`; pinned in `FOLDER_PINS`): it
    fills the folder deque with the child's records, so the type 8 records not starting with `.` are
    copied into a new deque, then the current level is read again (`lvo_reload`).
    The page's list and the stock state are as they were. Files come in the listing order, as Add's do.
  - **Play / Shuffle** go into the folder (`fol_enter`, the stock enter) and then do what the Play and
    Shuffle pills there do (`SO_IN_ORDER`, or a random file with `SO_SHUFFLE`), so the queue is the
    folder's files in the order shown and the stock folder state is the folder's. `loadSongList`
    builds a class 1 queue from the shown list and stock rebuilds a folder queue at its end
    ([queue](queue.md)), so a queue is only ever built from a list the stock state describes (a
    copied deque played without entering would not be). The page stays in the folder afterwards.
  - **Add to Playlist** is `lvo_add_one` on the folder's record: stock's Add expands it.
  - **Play Next / Play After** pass the copied deque to `upnext_add` and toast its answer
    (`rowmenu_upnext_toast`); the page does not move.
  - A folder with no direct audio file (nothing, or dot names only) toasts "No music in this folder"
    for Play, Shuffle, Play Next and Play After; the page stays.
- **Play Next / Play After are left out** while `upnext_add` would refuse for the playback state
  alone (`upnext_refusal()`, [queue](queue.md): folder playback, a stream, Radio): a file's sheet is
  Pin Song, Add to Playlist, Favorite, Get Info (`rowmenu_t.no_next`, no break), a folder's is
  Play, Shuffle | Pin Folder, Add to Playlist. The state is read at each hold. Other pages' sheets keep the rows
  and toast the refusal.
- A level read again and a return to the front close an open sheet; the sheet's row is a record index
  of the list it was opened on.

### Home pins

A Home pin of a folder ([pins](pins.md) "Folder pins") calls `patch/folders.h`; the page need not be open.

- **Open at a path** (`folders_open_pin`): a path that is gone (`open()` says `ENOENT` / `ENOTDIR`, or
  the card is out for a path on `/mnt/mmc`), or a page that cannot open, answers -1. Else the page opens
  with the stock state at the root (layer 1), and `fol_walk` enters the storage whose url is the longest
  prefix of the path, then each component as the folder record of that name, each by `folder_enter`. A
  complete walk keeps the stock layer as the pin layer. A storage stock cannot enter says its own message,
  a component the level lacks says "Not found", and an empty folder says "No music in this folder": the
  page stays on the deepest level reached with no pin layer.
- **Back at the pin layer** leaves to Home: `folder_back` until it returns 0, which clears the stock state
  exactly as at the root, then the window closes. Deeper levels go up normally.
- **Play / Shuffle** (`folders_play_pin`): the walk, then what the Play or Shuffle pill does; no direct
  audio file toasts "No music in this folder". The page stays under Now Playing, so Back from it lands on
  the page at the pin layer.
- **Files without the page** (`folders_pin_files`): `fol_listed_files` of `toolsLoadDirectory(path)`. An
  open page reads its level again (`lvfolders_relisted`). With the page closed there is nothing to
  restore: the listing only replaces the tools deque (`*0xa08070`, scratch every query clears first and
  the page's Delete and Add read only while it is open); stock's layer, path and shown list are not
  touched. A playing folder queue is unaffected.

### Texts

Translated: "Date Modified", "Type", "Pin Folder", "Unpin Folder", "Empty folder", "No music in this folder", "Delete folder and
everything in it?" (that one wraps to at most three lines in all 13 languages). Stock keys:
`msg_delfile`, `msg_delfilefailed`, `msg_delfilesuccess`, `msg_notsupportdel`, `msg_nottf`,
`msg_nototg`, `msg_notfile`.

## Limits

- Covers come from our cache only, never stock's `.downpic` pipeline: a `cover.jpg` or embedded art
  that the library's album covers lack does not show, and nothing is made for a path the library
  does not hold (SD / USB files outside the scan, playlist files, storages).
- No tags: a file shows its file name.
- A marked folder: Add takes only its direct audio files and Delete leaves library rows of
  sub-folder files until the next scan (stock's loops read one level).
- A window left by anything but Back at the root leaves stock's layer and offset stack behind. The next
  open resets the layer, and the offset stack grows by one per such open (stock does the same).
