# Audiobooks

**Sources:** `patch/bkmodel.c` / `books.h` (books, parts, progress, MP4 guard), `patch/bkpage.c` / `bkpage.h`
(shared helpers, entries, play and queue acts), `patch/bkfind.c` (LibriVox text), `patch/lvbooks.c` (the page),
`patch/bknet.c` (catalog), `patch/bkdl.c` (manifest, folder, downloads), `pc_recent_rank` in `patch/pcmodel.c`.

The Extras item **Audiobooks** (menu item 24, `ACT_BOOKS`, hidden by default, after Podcasts) lists the books in
`/mnt/mmc/Audiobooks`, plays them with resume, and finds and downloads public-domain books from LibriVox into the
same folder. Progress lives in the Podcasts resume ring, so there is no new state file and no hook. With the kill
switch `/mnt/mmc/m1plus-off` the entries do nothing.

## What a book is on the card

The root is `/mnt/mmc/Audiobooks`, or any folder of `/mnt/mmc` named `audiobooks` in any case.

- A **book** is a subfolder with audio directly in it or in an immediate subfolder (`CD1/`); deeper folders do not
  count. A **loose audio file** in the root is a one-part book. A subfolder with a readable `.librivox` manifest is
  a book even with no part yet. `.part` files are never parts.
- Audio extensions are Podcasts' list, any case. Dot files and folders, names of 128 bytes or more or with a control
  byte, and part paths of 192 bytes or more are skipped.
- **Cover:** `cover.*` or `folder.*` (jpg, png, jpeg) in the book folder; a loose file has none.
- **Title** is the folder name; books sort by it, ASCII case-insensitive, a leading "The " aside.
- **Key:** `pc_hash("audiobooks/" + folder name)` (the file name for a loose book); the player side (`bk_book_of`)
  computes the same, so progress and speed are per book. A part's ring key is `pc_hash(full path)`.
- **Parts** are in natural order (`bk_natcmp`: digit runs by value, so `Part 2` before `Part 10`).
- **Progress** (`bk_progress`): the current part is the most recently touched, or the next undone one if that is
  done. A part counts as played within 30 s of its end (no 95 % rule); positions are saved at any length. Speed is
  per book, in the Podcasts speed records.
- Limits: 100 books, 300 parts per book, both silently cut.

## The MP4 memory guard

FFmpeg's mov demuxer indexes every sample (28 bytes each) in RAM while a file is open. A long single-file `.m4b`
can exhaust the 128 MiB and stall the player, and Memory Playback would open it again at boot: a boot loop. So the
page asks before any play.

- `bk_mp4_index_kb` sums the `stsz` / `stz2` sample counts of `.m4b` / `.m4a` / `.mp4`. `bk_mp4_fits` requires the
  index plus 16 MiB spare to fit in `MemAvailable`; other formats pass.
- **It fails closed:** an unreadable, empty, 2 GiB or larger, malformed or truncated file, or a missing
  `/proc/meminfo`, is refused.
- It is asked of **every part of the queue** before anything starts: an oversized later part would stall when the
  player reached it. A refusal starts nothing, marks nothing and toasts `Too long. Split it into parts.` A first
  part missing from the card toasts `Storage unavailable`. A refused queue is never loaded, so Memory Playback never
  holds it.
- Boot restore asks again for each saved Audiobooks file, since the file or free memory may have changed
  ([queue restore](queue-restore.md)).
- The page is the only way to a new queue of `.m4b`: stock's folder listing and library scan do not accept it. A
  too-long `.m4a` played from stock Folders is stock behaviour, unchanged.

## The page

All levels share one LVGL window (`lvbooks_open`). Below the Library, including in See All, Back and a swipe
from the left edge both return to the previous level at its saved scroll position.
`books_open` (menu, Control Center) and `books_goto` (the book a path is in) are the entries.

- **Library:** Continue Listening (the book in progress touched most recently; a tap resumes), **Books** (20, then
  See All) and **Discover** with the LibriVox row. With no book the LibriVox row stays, the only way to get one.
  A book that leaves the card sends the page back to the Library.
- **Book:** cover, title, progress line, one pill (Play / Resume / Play Again), a row per part. A played part is
  grey, the playing one has the wave, a LibriVox part not on the card shows its manifest time and size.
- **Long press** (`lbk_hold`; not on the LibriVox levels or rows). The sheet names its book and part by key, so a
  list moving under it is safe. Rows come from `bk_book_rows` (Library, See All, Continue Listening: play, Play from
  Beginning, Mark as Finished / Unplayed, download control, Delete Book) and `bk_part_rows` (Play and the played
  mark, or Download for a part not on the card). There is no Playback Speed row on either. Marks are the resume
  ring's.
- **"..."** (Book level): **Playback Speed** (a tap cycles and the sheet returns; applied to a playing part) and,
  for a book with a manifest, **Pause / Resume Download** and **Delete Book**.
- **Delete Book** is refused (`This book is playing`) while the player is on a file of the book, and otherwise asks.
  A running download is paused first and the files are deleted only once the thread lets go, never under the writer.
  It unlinks only what the manifest names, its `.part` files and `cover.jpg` / `.png`, then the manifest, then
  `rmdir`; a folder with anything else stays. A failed unlink keeps the manifest (`Storage unavailable`).

**Playing** (`bk_play`) queues the parts from the chosen one to the end, so Previous never goes before it; a played
part restarts, and Play Again forgets every mark. A LibriVox book with parts to come queues only those on the card.
Parts open in Now Playing, where the play mode button is the speed button and the More sheet drops Delete, Look up
and Add to playlist ([Now Playing](lvgl-player.md), [playmore](playmore.md)).

**The book's own art.** A book with no usable cover file shows its first part's embedded picture, else a picture in
that file's folder. The cover worker ([covercache](covercache.md)) builds it once into a cache file keyed
`"\x01audiobooks/" + dir` (the control byte keeps it apart from album keys); only Clear Cover Cache rebuilds it,
and Delete Book leaves it. `bk_art_cover` gives a book's cover to the [Queue](queue.md) (it never starts the worker)
and, only for a part stock has no picture of, to Now Playing.

## LibriVox

- **LibriVox level:** the **Popular** list, held for the session. The magnifier opens search (keyboard up, the text
  is not kept between visits). Status words are Podcasts'.
- **Preview:** author, parts, time, size, a **Download** or **Open Book** pill, plain part rows. An item with no MP3
  part is `Not available` for the session. A new question drops a pending preview.
- **Download** makes the folder, queues the parts and opens the Book level; a book already downloading is queued
  behind it. A book with parts missing lists every part the manifest names; a tap on a missing one queues the
  download. A file the manifest does not name is not listed while parts are missing.

### The catalog

The Internet Archive's `librivoxaudio` collection (LibriVox's own API matches only a title's start and has no
ranking). No key, HTTPS only.

- **Popular / search:** `/advancedsearch.php`, 25 rows by downloads, matching `title` or `creator`. `bn_clean_term`
  neutralises Lucene operators. A doc with no title or an unsafe identifier is skipped.
- **Cover:** `/services/img/<identifier>`, checked by `pc_cover_ok` before decoding.
- **Parts:** `/metadata/<identifier>/files` (110 KB or more) is streamed to a file and scanned object by object,
  never held whole. Only `"format":"64Kbps MP3"` counts; the first 300 in natural order. Cut JSON is a failure.
  Nothing checks a download is MP3 beyond refusing a text answer.

Catalog and preview jobs use Podcasts' one worker slot ([podcasts data](podcasts-data.md), [network](network.md)).

### On the card

Download makes `Audiobooks/<title>/`; the title goes through `bd_fat`, then ` (2)` .. ` (99)` while another book has
the name. A folder whose manifest names the identifier is reused whatever it is called.

- **`.librivox`**, the manifest, is written last and atomically, so a folder with one is whole. Line 1
  `M1PLUS-LIBRIVOX 1`, then `i=`, `t=`, `a=`, then a line per part of five tab-separated fields (local name,
  seconds, bytes, archive name, title). `bd_open` refuses anything malformed or unsafe (bad magic or id, a name with
  `/`, `\`, a control byte or a leading dot, a duplicate local file, over 300 parts or 128 KiB). `t=` is not used:
  the folder name is the title.
- **Parts** are `NNN <title>.mp3`, numbered in natural order of the archive names so reading order holds. A part is
  written as `.part` and renamed when whole.

### The download queue

The transfer policy (`pnw_download`: resume, free margin, retries, refused answers) is Podcasts'
([podcasts data](podcasts-data.md), [network](network.md)). Book-specific:

- One thread, **one book at a time in the order asked**, parts in manifest order. A book stops at the first part
  that does not come; fetched parts stay. The running book and 16 waiting (`BD_QMAX`), then `Queue is full`.
- The thread has its own slot: it runs beside the job slot and the episode queue. The page cancels only its own
  jobs (`pn_cancel(PN_K_BOOKS)`).
- `bd_pause` stops the running book (the `.part` stays) or removes a waiting one. A failure every book would meet
  (Wi-Fi, certificate, storage, card full, memory) pauses the whole queue; a book's own failure does not.
- Every queue move is one hold of `bq.mutex`. Nothing runs after a reboot: the manifest and files are the state.
- While the page is open a 1 s timer keeps standby off during a download. With the Audiobooks and Podcasts pages
  closed nothing does, so the device may sleep and the download ends with a network error; a tap on a missing part
  continues from the `.part`.

## Limits

- 100 books, 300 parts, 2 MiB files answer, 128 KiB manifest, 240-byte download path.
- One book transfer at a time (16 waiting); searches, previews and Podcasts jobs share the card and link.
- Delete Book is for LibriVox downloads; delete a copied folder from a computer.
- No language filter, book description, streaming, simultaneous downloads, setting to hide the LibriVox row, or
  automatic resume after a reboot.
