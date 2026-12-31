# Storage and Files

**Sources:** `patch/storage.c` (the walk and its kept result), `patch/lvstorage.c` (the Storage page),
`patch/lvfiles.c` (Files, its Get Info and picture page), `ACT_STORAGE` in `tools/pod_pages.py`.

Settings > General > Storage shows what takes the card's room. Browse Files opens the card as it is, every file and
folder, where [Folders](folders.md) lists only what can be played. No hook.

## The walk

The library has no file sizes, so the card is read: every folder once and one `statx` a file, on a thread below the
player and the UI (`sto_main`). Sizes are the room a file takes (its blocks), so the kinds add up to the used space.

- **Kinds:** sound files are Podcasts, Audiobooks or Subsonic by their folder at the card's root and Music everywhere
  else. Other is the rest of the used space, not a sum of files: covers, texts, our own data, and what the file
  system itself takes.
- **Kept result:** `/mnt/mmc/.m1plus/storage`: a head (`STA1`, folder count, total and free KB, KB per kind) and per
  folder a hash of its path, its KB and its number of items, sorted by the hash. The hash ignores ASCII case, as the
  card's file system does. Folders past the limit (`STO_DIRS`) count in the sums but have no size of their own.
- **Walked again** when there is no result or a damaged one, the card has another size, its free space has moved by
  more than `STO_SLACK_KB` (our own files move it a little all the time), or Files has changed something. The old
  numbers stay on screen meanwhile; the first time the page says "Calculating…" with the files counted.
- **A change made in Files drops the kept result** (`storage_rescan`): a new name or place leaves the free space as it
  is, so the next page could not tell that it is old if this one closes before the new walk ends. A delete or a move
  drops it before it starts, as the card may be pulled halfway, and only ever on its own card.
- **The card is looked for** while such a page is open (`storage_poll`): one put in is read like one that was there.
- **Errors:** a root that cannot be read gives no result, and a folder or file further down one that is shown but not
  kept, so the next page walks again; the folders above the hole have no size. A walk that did not start or gave no
  result is tried again a few times (`STO_TRIES`), then the page says so, below the old numbers when there are any, and a
  tap tries once more.
- **It lives with the pages.** Closing the last page that shows sizes ends the walk and keeps nothing. Standby unmounts
  the card, so `rd_save_stop` calls `storage_halt` first, which waits a bounded time for the walk to let go.

Sizes are binary (1 MB = 1024 KB), as on stock's About page; a song's own [Get Info](songinfo.md) has its length in
decimal MB.

## Which card

A second card can have the same paths, so "mounted" is not enough. `storage_card` gives each mounting a number, from the
inode and the time of `/tmp/mmc_add`: mdev's `add_removesd.sh` removes that file before it unmounts a card and makes it
after it has mounted one, and stock does the same around Standby. The kernel's own ids (`f_fsid`, the mount id) are used
again for the next card. A level, a list of items and a question on the keyboard each keep the number they were made with,
and nothing is done to a card with another one. When the file cannot be read (`STORAGE_UNSURE`) the card can be looked at,
but nothing is written to it: two such cards look the same (`storage_same`). After a change Files drops the marks, the menu and a move in progress and reads the
level again, or the card's top when that folder is not there.

## Storage page

One card with the bar and the kinds that have something, then Browse Files. A kind opens its folder in Files: Music
opens `/Music`, or the card's root when there is no such folder, and Other opens the root. The folder's name is taken
as the card has it: the card's file system ignores case and the library's paths do not.

## Files

One window for all levels, folders first. Below the level it was opened at, Back and the edge swipe go up one.

- **Reading:** one `opendir` a level. A level's dates and sizes are read as its rows come into view, except for the Date
  and Size orders, which need them all: a level of more than `LVFI_STATS` entries is sorted by name whatever was chosen.
- **Rows can change under an open sheet** (a walk ends, the Size order follows), so the sheet acts on a path, not on a
  row, and a new order waits until no menu is open, nothing is being selected and no finger is down.
- **Orders and Show Hidden Files** last until the player restarts. Hidden: dot names and what computers leave on a card
  (`storage_hidden`).
- **A tap:** a sound file plays its folder's sound files in the order shown, as stock's own records. A text (the first
  `LVFI_TEXT_CAP` bytes, UTF-8, or UTF-16 with its byte order mark as rippers write their logs) and a picture are shown.
  Anything else has its sheet, where View as Text shows a file without a NUL byte: much of `.m1plus` has no extension.
- **Pictures** are decoded whole, so those that would not fit in memory are refused by their head (`pc_cover_ok`).

### What stays

- `/mnt/mmc/.m1plus` and what is in it can be looked at only (`lvfi_locked`): the player reads and writes it all the time.
- A file the player is on, or a folder that holds it, is refused: `hciplayer` has it open.
- `Podcasts`, `Audiobooks` and `Subsonic` at the card's root can be deleted but not moved or renamed (`lvfi_fixed`).
- Everything when the card has gone or [another one](#which-card) is in: without a card its mount point is a folder of the
  internal storage. It is looked for before each change, also after the keyboard and the question, and on the thread
  before every single `unlink`, `rmdir` and `rename`. Once it was gone the thread does nothing more, whatever comes back.

### Delete

A single item or the marked ones, after a question, on a thread of its own with a Cancel; a folder goes with all in it.

- The library's rows go with the items that were deleted, by path, a few per statement; one that failed keeps its rows. When the library
  refuses, the page asks for a library update. Stock's delete drops only the direct files of a folder, which leaves songs
  that do not play until the next scan.
- What was deleted before a Cancel stays deleted.
- `readdir` may skip names while others go, so a folder is read again as long as the last pass deleted something. Not a
  fixed number of times: each level would multiply it.

### Move, Rename, New Folder

- **Move** takes one item or the marked ones. The page then shows folders only, without those that move, until Move Here
  or Cancel, and returns to the level it left.
- `rename(2)` replaces a file silently, so every new name is looked for before the first item moves; one that is taken
  stops the whole move and leaves the choice of a folder open. A look that fails for another reason than "no such file"
  stops it too: the name may be taken. It runs on Delete's thread.
- **Rename** edits a file's name without its extension, which stays. Another case of the same name goes through a
  temporary one, as the card's file system keeps the old case otherwise ([Wi-Fi Transfer](wifi-transfer.md)).
- **What follows** (`lvfd_follow`, `pins_moved`): the path in the library, the playlists, Favorites and stock's two
  histories, in one call, and the song, folder and album pins. A failed call leaves the files where they are now and asks
  for a library update.
- **What does not:** the current queue (it skips the file as [missing](queue-missing.md)), and all that is kept per path
  or folder: [listening statistics](listens.md), podcast and audiobook progress, measured durations.
