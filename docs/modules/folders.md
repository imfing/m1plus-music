# The Folders page

**Sources:** `patch/lvfolders.c` (the page), `patch/folders.c` (`fol_*`: levels, order, play, delete, sheets,
pins), `patch/songops.c`, `patch/rowmenu.c`, `patch/upnext.c` (`upnext_refusal`), `FOLDER_PINS` in
`tools/pod_pins.py`.

The card's folder browser, on stock's folder state.

The Extras Folders row (`ACT_FOLDERS`) opens our page in place of stock's `folder_page`, which is only the
fallback when LVGL cannot open (`folders_open`). No hook.

## What stock does (read from the binary)

- **A filesystem walk, not the database.** `toolsLoadDirectory(path)` lists one directory into the queue deque
  `*0xa08070`: folders first, then audio files (and `.m3u8`). `.`, `..` and junk names (`lost+found`,
  `System Volume Information`) are skipped; other dot names are listed (ours hides them). It never touches
  `*pdeq_showlist`; `folder_enter` copies the queue into it only after a load that returned > 0.
- **The root** (`load_rootfolder`) is three fixed records: `SD` (`/mnt/mmc`), `OTG` (`/mnt/usb`), `CD Library`
  (`/mnt/mmc/Ripper`). Record type (`+0x34`): 1 playlist file, 2 SD, 3 OTG, 4 folder, 8 audio file; CUE start at
  `+0x48`. No tags are read: a file shows its file name.
- **State** is global: layer (0 before the first enter, 1 root, 2.. folders), path, title buffer (`"folder"` at
  the root), stack of scroll offsets, m3u path.
- **`folder_enter(index, yoffset)`**: index < 0 resets to the root; a storage checks the mount (-2 "No TF Card
  Found", -3 "No OTG Found"); a type 4 record appends `/name` and loads it; type 1 parses the playlist file;
  type 8 returns 8 and changes nothing.
- **Return -1 is mostly an empty load** (also a folder gone or an unparsable playlist). The path is cut back and
  layer, offsets, title and shown list stay, but the queue deque is left empty, so ours calls `folder_reload`
  (`lvo_reload`) after every -1.
- **`folder_back(&yoffset)`**: layer - 1, pops the offset; at the root it clears state and returns 0.
- **A file's tap**: `loadSongList(queue, name, cue, 1)` on the folder's files, then `playing_page` with
  `{queue, index, 1, 2}`. `g_class_type` is 1.
- **Select calls** (class 1): `batch_delete_file(1, ...)` reads a folder with `toolsLoadDirectory`, drops its
  direct audio files from the library (sub-folder files stay until the next scan), then `remove_file` runs
  `rm -rf`, so **a folder goes recursively**. `batch_add_file(1, ...)` on a folder adds its **direct** audio
  files only; playlist files and storages add nothing.

## Our page

All levels share one window. Tapping a folder calls `folder_enter`. Back calls `folder_back` and restores the
parent's scroll position, or closes the window at the root or a pin's starting level. Below the root, a swipe
from the left edge does the same as Back unless selection is active. Other LVGL pages can open over any level.
No landscape. The small title does not show on an empty level.

The page has Back, title ("Folders" at the root), "..." and Now Playing, Play and Shuffle pills when the folder
holds an audio file, and one-line rows. At the root there is no "..."; a playlist file's tracks have a Select
button in its place.

- Rows: glyph or cover, name (files with extension), a chevron on folders, storages and playlist files, the wave
  on what plays (stock `is_folderplaying` / `is_playing`), a favourite's star ([favset](favset.md)).
- Names starting with `.` are not shown. A folder with only such names shows "Empty folder".

### Covers

With stock's Folder cover switch on (`foldercover_flag`) a row with a cover shows it in place of the glyph: a
file's is its library album's cache file, a folder's the album of the first library track under it in path order.
Only our [cache](covercache.md) is used and nothing is built: a `cover.jpg` or embedded art the library's covers
lack, and files the library does not hold, show the glyph.

Each directory level runs one `toolsQueryDbTable` prefix query (`fol_dir_covers`) on `fileurl` to map its direct
files and folders to their album cover keys in memory without touching cover files (cache-file checks are deferred
to visible rows; paths over 300 bytes and `.m3u8` levels fall back to per-row `fo_album_of`), so no library list
is copied and scrolling triggers no further SQLite scans.

### Levels and play

- A folder or storage with nothing to list toasts "No music in this folder" and stays; a failed playlist file
  keeps `msg_notfile`.
- On return to the front the list is read again if another query replaced it.
- **Play** is the first audio file in order; **Shuffle** a random file with Shuffle on ([shuffle](shuffle.md)).
  A tap starts at that file. Music keeps the play mode. [Spoken audio](shuffle.md#apple-style-shuffle) starts in order.

### Order

The "..." card: **Select** and **Pin Folder** / **Unpin Folder**, then **Name, Date Modified, Type**. The pin row
pins the parent directory of the level's first record (`fol_level_path`; the stock path buffer is not read); none
at the root, on a playlist file's tracks, on a storage's own listing or on an empty level.

- Saved in `folders-sort`: `0` Name, `1` Date Modified, `2` Type, `a` `b` `c` reversed; else Name A-Z. One order
  for every level. A tap on the ticked row reverses it.
- **Folders come before files in every order and direction.** The stock list is never reordered: `vis` is sorted,
  and marks stay by stock record. Name uses `cc_key_cmp` (no pinyin); Type is extension, then name.
- Stock records carry no mtime, so Date Modified costs one `statx` per entry and is offered only on levels of at
  most `FO_STAT_MAX` entries.
- The storages list is not sorted. A playlist file's tracks keep the file's order.
- **Play order.** The queue `loadSongList` builds is put in the order shown (`fo_reorder`). **Add to Playlist**
  appends in the folder's listing order, not the order shown.
- **CUE images.** Stock lists one record per `.cue` TRACK, all with the image's path (`+0x48` / `+0x4c` hold
  start and end), so anything matching a record uses the path **and the CUE start** (also in `ipod.c`,
  `search.c`, `shuffle.c`). An image's tracks stay together in CUE order.

### Select

[Select mode](lvgl-lists.md#select-mode), not at the root. Folders and audio files can be marked (not storages,
`.m3u8` or dot names). Marks drop when the level is read again.

- **Delete** follows the stock handler; with a folder marked it asks "Delete folder and everything in it?"
  (stock removes it with `rm -rf`). It calls `batch_delete_file` on the vector filled by `so_selection`.
- **Add** is `so_add(1, ...)`: the stock playlist picker with `0x10001`. The stock Favourites question is not
  asked.

### Long press

A held row opens its sheet ([rowmenu](rowmenu.md)). No hold in select mode, at the root or on a playlist file's
row; rows inside a playlist file get the track sheet.

- **An audio file**: the track sheet (Pin Song, Add to Playlist, Favorite, Get Info | Play Next, Play After).
  The record has a file name and no tags; Favorite keys on file name, url and CUE times.
- **A folder**: Play, Shuffle | Pin Folder / Unpin Folder (only where `pins_folder_ok`), Add to Playlist | Play
  Next, Play After, on its **direct** audio files only, as stock's Add does.
  - The files come from stock's `toolsLoadDirectory` (`fol_listed_files`), which fills the folder deque; they are
    copied, then the current level is read again. None: "No music in this folder".
  - **Play / Shuffle** enter the folder first. `loadSongList` builds a class 1 queue from the shown list and
    stock rebuilds a folder queue at its end ([queue](queue.md)), so a queue is only built from a list the stock
    state describes. The page stays in the folder.
  - **Play Next / Play After** pass the copied list to `upnext_add`; the page does not move.
- **Play Next / Play After are left out** while `upnext_add` would refuse for the playback state alone
  (`upnext_refusal`: folder playback, a stream, Radio), read at each hold.
- A level read again or a return to the front closes an open sheet (its row is a record index).

### Home pins

[Folder pins](pins.md#folder-pins) own the tile and its sheet; `patch/folders.h` is what they call.

- **Open at a path** (`folders_open_pin`): a gone path, or a page that cannot open, answers -1. Else it starts at
  the root and `fol_walk` enters the storage with the longest matching prefix, then each component by
  `folder_enter`. If a step fails, the page stays on the deepest level reached with no pin layer.
- **Back at the pin layer** leaves to Home: `folder_back` until it returns 0, which clears the stock state.
- **Files without the page** (`folders_pin_files`): with the page closed the listing only replaces the scratch
  tools deque (`*0xa08070`); stock's layer, path, shown list and a playing folder queue are not touched.

A window left by anything but Back at the root leaves stock's layer and offset stack behind. The next open resets
the layer, and the offset stack grows by one per such open (stock does the same).
