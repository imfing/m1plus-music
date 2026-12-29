# Continue Playing: Next Albums

**Sources:** `patch/nextalbum.c` (prefix `na_`), callers `patch/lvalbum.c`, `lvalbums.c`, `coverflow.c`,
`shuffle.c`; `tools/pod.py` (`NEXTALBUM_SITE`, `NEXTALBUM_PINS`).

Settings > Playback > **Continue Playing**: Off (default) or Next Albums. When a List play queue started from an
album ends, the next album plays, in the order of the page it was opened from. The order is kept in memory and the
queue's end is hook 26. The row's value reads "Albums" because "Next Albums" does not fit in every language.

## Setting

`/mnt/data/m1plus/playback-next-album`: `1` on, else off (`na_setting`, `na_set`; atomic). It is in
`SETTING_FILES`, so Reset All Settings covers it. Turning Off drops the source; Off or the kill switch records and
allocates nothing.

## The order

A source is a reference-counted block: the album keys as shown (at most `CC_CMAP_MAX`), the artist / composer scope
and the current album. It passes through three slots (pending, open page, active queue), so nothing frees what
plays:

- The Albums page (library or artist / composer), Cover Flow and the [albums view](songs.md#albums-and-songs) of a
  genre or Hi-Res note their shown order (`na_note_albums`; All Songs and Unknown Album left out).
- The album page takes it (`na_page_open`); Play, Shuffle and row taps arm it around the load (`na_arm` /
  `na_disarm`).
- `na_on_load`, called from hook 14 (`sh_load_playlist`), drops the source for any queue load that is not armed.
- The Queue's Clear, or removing its last row, drops it ([queue](queue.md#clear)). Other edits keep it.

Other starts (Recently Added, Search, Look up Album, Songs, playlists, folders, Daily Mix, podcasts, DLNA, radio,
Pod mode) are not sources. There is no wrap at the end.

No lock: the flags are single bytes touched on the UI thread, and arm to `mclLoadPlayList` runs in one call. A
DLNA load on another thread drops the source, which is right.

## The hook

Hook 26, `na_end` ([payload](payload.md)). `mclNextSong` is stock's Next (auto-advance and the Next key); at the
end of List play it stops. The two words of that branch jump to `pod_na_site`; on 1 it re-runs the end test, which
now finds a longer queue, else stock's words run. `$a1` is live there (Folder Skip uses it), so the stub keeps it
in `$s0`. `NEXTALBUM_PINS` fail the build on a mismatch. Not boot-reachable but on the idle path, so work is
bounded ([safety](safety.md)).

`na_end` continues only with the setting on, no kill switch, a source, no DLNA (`dmr_serverflag`, whose threads
also reach `mclNextSong`), Shuffle off, stock mode 0, the position at the last row and a next key; else it changes
nothing.

- The album's name comes from the source's own list query, and its tracks from the album page's own getter, so
  order and SQL are the page's (getter prologues are pinned). Neither touches `*pdeq_showlist` or browsing state.
- Rows are appended with `upnext_add(rows, 1)`; only `UPNEXT_ADDED` counts, then the chain moves on (A, B, C).
- `na_end` holds no lock; the insert takes the payload mutex once, after the queries.

## Limits

- A gap between albums: not gapless.
- The source is lost on reboot and on any other queue load.
- The appended album appears in Up Next once its first song plays; Previous goes back into the old album.
