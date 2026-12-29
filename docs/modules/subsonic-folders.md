# Subsonic Folders

**Sources:** `patch/lvnd.c` (`lvnd_folders_open`), `patch/ndfolders.c` (`nd_folders_open`), `patch/sbsrc.c`
(`sbs_folder_list`, `LS_FOLDERS`), `patch/sbapi.c` / `sbapi.h` / `sbparse.c` (data).

The server directory browser, the **Folders** row of the [Subsonic](subsonic.md) root. It is offered for every server
type: on Gonic, Airsonic and LMS the levels are real directories, on Navidrome a tag-built artist / album / song
tree.

## Behaviour

- Root: with one music folder (or none listed) its `getIndexes` entries, with A-Z sections and rail (respecting
  Settings > Library > List Navigation); with several, the music folders, each opening its index. Deeper levels are
  plain.
- Directory rows have a cover when the server gives `coverArt`; song rows carry the [Subsonic](subsonic.md) marks and
  "..." sheet. Play / Shuffle pills only on a level with songs, and they queue the songs only.
- The navbar is Back and Now Playing: no level "...", no Download Folder.
- A level shows its cache first and asks a refresh once a run. A song tap plays the level's songs in order from that
  track, with the other source rows' rules (window of `SBA_QUEUE_MAX`, DSD "Download to Play?").
- Rows have no playing wave and offline rows are not dimmed (a tap says "Connect to Wi-Fi first").
- With no rows: spinner, "Connect to Wi-Fi first", "Can't connect to the server" or "Empty folder".

## Data

- A level is named by a **key**: `SBA_FOLDER_ROOT`, `SBA_FOLDER_MF` + a music folder id, or a directory's server id.
  Rows carry the key to pass back.
- `sba_folder_rows` reads the cached level; `sba_fetch_folder` queues a refresh on the metadata worker (never a
  write on the UI thread). Offline with nothing cached the ask returns `SBA_NOWIFI` and the state stays `NONE`: show
  the offline text.
- Rows are `sba_track_t` with `dir` set for a directory. At the root index a directory row's `album` is the server's
  index letter ("The Knife" sits under K on Navidrome): use it for the sections, not the title.
- **Order is the server's, never sorted or regrouped.** Root index: `index[].artist[]`, then `shortcut[]` entries
  the index lacks, then loose `child[]` songs. A directory: `child[]` as sent, which may mix directories and songs.
- A failed refresh writes nothing. A level with no children is a valid empty level.
- Cache: `nd/dir/<key>.idx` under the Subsonic cache (a key with other than letters, digits, `-`, `_` is hashed),
  written by the worker (tmp, fsync, rename). Sign Out and a changed user or address remove it.

## Limits

- `SBA_FOLDER_MAX` (6000) rows a level, held as records (about 350 bytes a row).
- 24 levels deep (`LVF_DEPTH`).
- The small title does not show on a level with no rows.
