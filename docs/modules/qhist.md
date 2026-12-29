# Queue History

**Sources:** `patch/qhist.c` (log and loader), `patch/scrobble.c` (writer: `sc_qhist`, `sc_unpark_qh`),
`tools/qhist_model.py`, `QH_*` in `offsets.inc`.

The local songs played, on the card, for the [Queue page](queue.md#history). It is its own small file, not the
[Listening Stats](listens.md) ledger, because it needs skipped songs too and must be rewritable by Clear. No
setting.

## What is kept

- A local song once `QH_MIN_S` of it has been heard, skipped or not. No streams, podcasts, audiobooks, Subsonic
  tracks (downloaded included) or songs without a usable path.
- No clock check: the file's order is the history's order.
- A replay writes again; the loader keeps the newest line per song (path and CUE start).
- It works with Scrobbling and Listening Stats off ([scrobble](scrobble.md)).

## File

`/mnt/mmc/.m1plus/queue-history` (on the card because it names library items):

```
M1H1\n
<cover key, 8 hex>\t<CUE start>\t<title>\t<artist>\t<album>\t<path>\n
```

- One line per play, oldest first, no timestamp. Cover key is `cc_album_key` of the playing record. Control bytes
  in tags become spaces.
- Readers take six fields or more: new fields are only appended.
- **Append:** one `O_APPEND` write + fsync. A file not ending in a newline (cut write) gets `\x18\n` first, so
  only the cut line is lost.
- Not written without a card, with the kill switch or on failure; retried after `LS_RETRY` and when the play ends.
- **Compaction:** past `QH_COMPACT` lines the file is rewritten atomically with the newest `QH_MAX`, one per song.
- **Clear** (`qhist_clear`) rewrites it to the magic line only; -1 without a card or with the kill switch.

## Loader

`qhist_load` gives at most `QH_MAX` entries, newest first, a song once; free with `qhist_free`. It skips bad or
cut lines (one never empties History), rejects a file without the magic line and reads only the tail of one over
`QH_READ`. `tools/qhist_model.py` is the model the tests check it against.

## Writer

- `sc_judge` calls `sc_qhist` first, once per play (`SC_DONE_QH`).
- **The tag reader's hook never writes.** A play that crossed the threshold only when `scrobble_started` ends it
  (no poll saw it: a page without a timer, screen off) is parked in `qhp`, filled only while empty with `set`
  stored last behind a compiler barrier, and the next poll writes it once. A second park cannot collide, since
  only a poll adds heard seconds and every poll unparks first.
- A scrobble switch turned on mid-play restarts the play, keeping the written bit (`sc.qkeep`).

## Limits

- A failed parked write is not retried.
- A play no timer ever saw (under a stock page) has no entry.
