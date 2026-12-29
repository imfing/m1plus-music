# Shuffle

**Sources:** `patch/shuffle.c`, `patch/lvset.c` + `patch/lvgl/lvcard.c` (the Shuffle page), `tools/pod_pins.py`
(`SETMODE`, `LOADPL`, `MODE_SITES`, `SHUFFLE_PINS`).

Shuffle is a payload flag, not stock's mode 2, and this module owns the queue's locking. Two hooks keep stock's
mode word at 0, 1 or 3. The Shuffle page has **Shuffle Songs** (the library, flag on, random first song),
**Shuffle Albums** and **Shuffle Folders** (groups in random order, each in track or file order), all through
`shuffle_play(kind)` on stock's Songs load path. No timer or thread is left behind.

A missing first file: Songs draws again, Albums and Folders take the next present song ([queue](queue-missing.md)).

## Apple-style Shuffle

Stock's mode 2 draws one unplayed song at each advance: the queue keeps library order, no page can show what is
next and gapless cannot see the next song. So the flag reorders the queue itself and stock plays it in order.
Shuffle and Repeat are independent. The flag is `/mnt/data/m1plus/playback-shuffle`: `1` songs, `2` albums, else
off ([settings](settings.md)).

- **Kinds:** songs and albums (`pod_shuffle_kind`, `pod_set_shuffle_kind`). A request for stock mode 2 keeps the
  kind that is on; a Shuffle button that starts a queue always sets songs.
- **Albums:** the playing song first, then the rest of its album in album order (also tracks before it), then the
  other albums in random order. The permutation is composed into `sh.orig`, so Shuffle off restores it. Changing
  kind restores first, then shuffles; a refusal in between leaves the queue restored and the flag off.
- **On:** the playing song moves to slot 0 and becomes the play position; all others are shuffled behind it.
  Records move whole (`apply_perm`), so every string keeps one owner. `sh.orig` keeps the original positions.
- **Off** (`restore_order`) allocates nothing, so it cannot fail; the position follows the playing song. A queue
  whose size changed has no usable order and keeps its own.
- **A queue about to be replaced is not reordered** (`flag_only`, the `fresh` setters), so an old huge queue does
  not stop Shuffle for a new small one.
- **A queue loaded while on** (tap, Play, folder browser, boot resume, `refresh_playqueue`): `sh_load_playlist`
  lets stock load, then shuffles with the loaded song first. A [restored queue](queue-restore.md) is not
  reshuffled (`pod_shuffle_arm_restore`). Music taps keep the flag. Play buttons, podcasts and audiobooks
  turn it off. In `so_play_with`, a spoken audio tap switches to ordered playback only after the file check
  so a missing episode or chapter cannot start the next one.
- **Shuffle Albums / Folders** build a queue already in play order with the flag off; Repeat all stays, Repeat one
  becomes List play. After a reboot they resume on the same track in Songs order.
- **Inserted rows** (Play Next / Play After, [queue](queue.md)) grow `sh.orig` so it stays a permutation; an order
  of another size is stale and dropped. The array is allocated first, so a refusal changes nothing.
- **Limits:** over `SHUFFLE_MAX` or without memory the queue is untouched, the flag stays off and the stock message
  box says why. From the hooks (mode request, load, DLNA, boot restore) it goes off silently: no dialog there.
- **Gapless:** an open preload names the old next song. `cancel_preload` closes it for reorders, inserts, Clear
  and edits, by calling `mclSetGaplessMode(0)` then `(old)`. A `mclSetPlayMode` pair would leave Repeat one for a
  moment, and a track ending then repeats. Stock does not preload again in that song, so that join has a gap.

## Locking

DLNA calls `mclSetPlayMode` / `mclLoadPlayList` on its own thread, so every queue reorder and every change of
`sh.orig` / `sh.n` runs under one non-recursive payload mutex (`sh_enter` / `sh_leave`, stock libc's, on a
`.scratch` block). Toasts, `announce` and the mode trampoline stay outside it.

A plain mutex is enough because `mclLoadPlayList`, which runs inside it, calls only libcstl deque functions with
stock's record callbacks and reaches no hooked address. A new hook on a `deque_*` caller there must revisit this.

**Stock has no play-queue lock** (its mcl mutex guards a command mailbox), so only our writers are serialized.

| Stock writer of the queue | Covered? |
|---|---|
| `start_player`, `refresh_playqueue`, boot resume (`networkinit_thread`) | yes, all via `mclLoadPlayList` |
| `dmr_serverstart`'s `deque_clear` | yes, patched to `sh_clear_queue` (`CLEAR_SITE`, `SHUFFLE_PINS`) |
| `init_usersetting`'s `deque_clear` | no, harmless: single-threaded boot |
| `autochange_updateplayqueue`, `change_music`, `mclNextSong` / `mclPrevSong` | only move the position |
| `player_addplayList` | edits the playing record's strings in place |

**Remaining gap.** Stock readers on other threads (DLNA's controls and reporters, `get_id3info`, the UI) take no
lock. A track start during a reorder can mix two songs' path and CUE offset; no pointer is freed by a reorder.
Clear, insert and remove are refused while DLNA runs (`dmr_serverflag`) because they free or reallocate rows.
Auto-advance and the Next / Previous keys run on the UI thread. Only a lock around all stock readers would close it.

## The hooks

Both are PIC-prologue hooks with trampolines (`SHUFFLE_PINS`), bounded, falling back to stock on the kill switch
(checked each call). Both are boot-reachable, so they read the flag file once and never touch the UI.

- **`mclSetPlayMode`** (`sh_set_mode`), the one choke point: mode 2 means "Shuffle on, stock mode 0"; any other
  mode turns Shuffle off. The flag is kept for a Repeat one request while already in it (`config_mplayer`
  re-applying), the Queue page's Repeat, and the session's first call (stock's boot restore).
- **`mclLoadPlayList`** (`sh_load_playlist`): see above.
- `mclNextSong`, `mclPrevSong` and the next-index function read the mode raw, so the core only sees 0, 1, 3.
  `mclGetPlayMode` is not hooked.

### Where the mode is shown

Stock's UI and remote call sites of `mclGetPlayMode` (`MODE_SITES`) call `sh_display_mode`: Repeat one when stock's
mode is 1, else Shuffle while the flag is on. These are Now Playing's button and its 4-step cycle, Play settings,
the Play More dialog, `config_mplayer` and DLNA's replies. From a shown Repeat one with the flag on, Shuffle ends
in List play with the flag on; List play or Repeat all turns it off. The Queue page, the Cassette page and the
Pod's Settings rows read Repeat and the flag separately.

## Albums, Folders

- Albums group by name with ASCII case folded (no album: one group), folders by parent path. Inside an album: disc,
  track, path, CUE start; inside a folder: path, CUE start. Sorted by heapsort over a small index, permuted in
  place.
- **Mode setters** write what Play settings writes (mode, remotes, config), only when it changes.
  `pod_set_in_order` turns the flag off and maps Repeat one to List play; `pod_set_mode(MODE_SHUFFLE)` (the
  pickers) turns it on over List play; `pod_set_mode_for_queue(MODE_SHUFFLE)` (buttons that start a queue) keeps
  Repeat all or List play.
- **Errors** (stock message box, nothing played, mode untouched): empty library, file or storage missing, too many
  songs, no memory.

## Limits

- Stock pages that map a queue position back to a library row point at the wrong row in a shuffled queue.
- Queues over `QSAVE_MAX` are not persisted; stock resume reshuffles with the resumed song first.
- Shuffle off cannot restore after the queue's size changed (a deleted song). Only our insert and edits keep
  `orig` in step; no other writer may change the size without `drop_order`.
- `refresh_playqueue` (after a library change) counts as a new queue and reshuffles.
- A late Play Next or reorder loses gapless in that song.
