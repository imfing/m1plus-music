# Stream cache tap

**Sources:** `patch/streamtap.h` (shared control/done records and path helpers), `patch/streamtap_player.c`
(hciplayer read-only tap), `patch/nestream.c` / `nestream.h` (demo-side control and lifecycle),
`patch/neaudio.c` / `neaudio.h` (`ne_cache_adopt_stream`), `patch/neplay.c` (While Playing watch/adoption),
`tools/mod_player.py` (`STREAM_READ`, `STREAM_READ_CALLS`, `PINS`, `LIBC`, manifest); tests
`test/pod/streamtap.py` and `test/pod/netease.py`.

The NetEase **While Playing** mode does not start a second full-file download. Instead, hciplayer's
read-only stream tap writes the bytes it actually plays for an allowed NetEase stream URL into
`/mnt/mmc/.m1plus/ne-stream`. On clean EOF the tap publishes a completion record, and the NetEase
demo timer adopts the completed file into the offline audio cache. The user-facing mode is described in
[NetEase Cloud Music](netease.md).

## Shared records and paths

`patch/streamtap.h` is a pure header shared by hciplayer (`PEQ_PLAYER`) and demo:

- `STREAMTAP_CTL "/tmp/m1plus-stream-cache"`, `STREAMTAP_DIR "/mnt/mmc/.m1plus/ne-stream"`,
  `STREAMTAP_MAGIC "M1ST001"`, `STREAMTAP_DONE_MAGIC "M1SD001"`, `STREAMTAP_HOST_MAX 64`,
  `STREAMTAP_URL_MAX 512`, `STREAMTAP_FILE_MAX (512u << 20)`, `STREAMTAP_TOTAL_MAX (2u << 30)` and
  `STREAMTAP_KILL "/mnt/mmc/m1plus-off"` (the player tap's kill switch).
- Control file `streamtap_ctl_t`: `char magic[8]; unsigned gen, max_file, max_total; char host[64];`
  (all 32-bit fields; statically asserted size). `gen` is the current tap generation; `max_file` is the
  per-file cap; `max_total` is the generation-wide budget for newly written stream bytes; `host` is the
  allowed URL host name (non-empty printable ASCII, NUL-terminated).
- Done record `streamtap_done_t`: `char magic[8]; unsigned url_hash, gen, size; char url[512];`.
- `st_url_hash(url)` is FNV-1a32 (seed 2166136261, same hash as `ne_cover_hash`/`m1_fnv`).
- `st_stream_path(out, cap, hash, gen, done)` builds
  `STREAMTAP_DIR/<hash8>-<gen8>.part` or `.done` (lowercase hex); returns 0 if `cap` is too small.
- Under `PEQ_PLAYER` it declares `int streamtap_read(void *s, char *buf, int len)`.

## hciplayer wrapper

`patch/streamtap_player.c` wraps stock `stream_read_internal` (`0x4a6014`, signature
`int (void *s, char *buf, int len)`) and calls stock first, always returning stock's value and buffer
unchanged. `tools/mod_player.py` rewrites the six `jal 0x4a6014` sites (`STREAM_READ_CALLS`) to
`streamtap_read`, pins the wrapper fields in `PINS` (`type +0x18`, 64-bit `pos` at `+0x30/+0x34`,
`eof +0x48`, `url +0x5c`), adds the required libc imports to `LIBC`, links `streamtap_read`, and records
`stream_read_calls` plus `streamtap_*` symbols in the manifest. The wrapper accepts stream types `2`
(native HTTP) and `8` (lavf/FFmpeg HTTPS) only. Its state lives in `.data` (no `.bss`), and a static
mutex serializes tap work.

- **Control reload**: the control file is cached and re-read at most every `STREAMTAP_RECHECK_MS` =
  1000 ms, and forced on a new stream (no active slot and `pos0 == 0`) and on EOF. A missing, short,
  bad-magic, zero-gen/max_file/max_total or bad-host control or an existing kill switch invalidates the
  tap, aborts every active slot (closing and unlinking its `.part`), and resets `used_total`. A valid
  control with a different generation aborts old-generation slots, resets `used_total`, and activates
  the new generation. The same generation only refreshes `max_file`/`max_total`/`host`.
  `max_file` is clamped to `min(max_file, max_total, STREAMTAP_FILE_MAX)` and `max_file`/`max_total`
  must be non-zero.
- **Host gating**: a URL is eligible only when it is `http://` or `https://` (case-insensitive), has a
  non-empty authority host equal to the control `host` or a subdomain of it (case-insensitive, with a
  dot boundary), and its length is below `STREAMTAP_URL_MAX`.
- **Slots**: `STREAMTAP_SLOTS` = 4 slots in `.data`, keyed by `stream *`. Each records stream pointer,
  `FILE *`, active flag, `url_hash`, `gen`, `expected` bytes, `last_used` sequence and URL text.
  When all slots are active, a new stream evicts the least-recently-used slot (closing/unlinking its
  `.part` and subtracting its bytes from `used_total`). A duplicate active `url_hash`+`gen` is ignored.
- **Start and restart**: with no matching slot, writing starts only when `pos0 == 0`, the control is
  valid with a non-zero generation, the URL is eligible, the computed `.done` path does not exist
  (`fopen(done_path, "rb")` fails), and the first read fits `max_file` and `max_total - used_total`.
  This reserves a completed `.part`+`.done` pair until demo adopts or removes it. `mkdir` creates the
  stream directory, the `.part` opens `"wb"`, and the bytes are written. If an active slot sees
  `pos0 == 0` with a different or disallowed URL, the old slot is aborted, the control is reloaded
  (forced), and the read is handled as a new stream start. Otherwise `pos0 == 0` again (a restart from
  the beginning) closes and truncates its `.part`, resets `expected`, returns the old bytes to budget,
  and rewrites from the start. Any other `pos0 != slot->expected` (seek or gap) aborts the slot:
  closes, unlinks `.part`, frees its budget and stops tapping that stream. Budget or `fwrite` failure
  also aborts.
- **EOF**: on `ret == 0` with `eof` set, `expected > 0`, and the control still valid for the same
  generation, the tap closes `.part` and writes a `streamtap_done_t` (`magic M1SD001`, `url_hash`,
  `gen`, `size == expected`, URL) to `.done` via `"wb"`; close/write failure removes `.done` and
  `.part`. `ret < 0`, or `ret == 0` with `eof` set and no bytes (or zero `expected`), aborts the slot.
  A non-EOF `ret == 0` keeps the slot waiting for a retry; an empty/`fwrite` failure aborts.
- **Kill switch**: `/mnt/mmc/m1plus-off` (checked on each control reload and forced reload) invalidates
  the tap and aborts all active slots; stock playback is unaffected.

## Demo control and lifecycle

`patch/nestream.c` publishes the control file for a While Playing session:

- `ne_stream_enable()` requires `ne_cache_mode() == NE_CACHE_BACKGROUND` (While Playing), no kill
  switch (`home_off()`), a mounted card, no active Radio (`rd_running()`), Wi-Fi signal > 0 and
  `ne_api_guard() == NE_OK`; otherwise it disables and returns 0. It creates the cache and stream
  directories, reads free space on `NE_AUDIO_DIR` with `m1_free_kb`, and computes
  `max_total = min(STREAMTAP_TOTAL_MAX, NE_AUDIO_MAX - ne_cache_total(), free_bytes - NET_RESERVE_KB*1024)`.
  Zero budget disables and returns 0. It clears `STREAMTAP_DIR`, increments a separate monotonic
  `next_gen` counter (skipping 0) for the active `gen`, writes `streamtap_ctl_t`
  (`host = "music.126.net"`, `max_file = min(STREAMTAP_FILE_MAX, max_total)`) atomically via
  `m1_save_as(STREAMTAP_CTL, STREAMTAP_CTL ".tmp", 0644)` and records the active generation and budget;
  write failure cleans up and returns 0. `ne_stream_disable()` does not reset `next_gen`, so rapid
  disable/re-enable always gets a fresh non-zero generation.
- `ne_stream_disable()` unlinks the control and `.tmp`, clears `STREAMTAP_DIR` when the card is mounted,
  and resets active/gen/budget (not `next_gen`).
- `ne_stream_gen()` returns the active generation or 0.
- `ne_stream_budget_add(bytes)` raises the active generation's `max_total` (capped at
  `STREAMTAP_TOTAL_MAX`) and rewrites the control file; failures are ignored.
- `ne_stream_boot()` is `ne_stream_disable()` called from `home_boot` to remove a stale control file
  and partial streams left by an earlier run.
- `ne_cache_cancel()` calls `ne_stream_disable()`, so stop, logout, mode/source changes, Radio start,
  kill switch and session deactivation clear the control and stream directory. `prep_finish` calls
  `ne_stream_enable()` before starting the queue when While Playing has uncached remote slots; enable
  failure does not block playback. A new generation on enable also aborts old player slots.

## Adoption into the offline cache

`ne_cache_adopt_stream(meta, url, done, part_path, done_path)` in `patch/neaudio.c` validates and
indexes a completed stream:

- Requires `meta`, non-empty `url`, `done` and both paths, a mounted card, a valid non-empty
  `meta->song_id`, and `ne_cache_path_for(meta->song_id, meta->type, ...)` success.
- Validates `done->magic == STREAMTAP_DONE_MAGIC`, non-zero `done->gen`, `0 < done->size <=
  NE_AUDIO_FILE_MAX`, `done->url_hash == st_url_hash(url)`, `done->url[STREAMTAP_URL_MAX - 1] == 0`
  and `done->url` equal to `url`, and when `meta->size > 0` that `meta->size == done->size`. It refuses
  an already-cached song id, and reads up to the first 32 bytes of `.part` with `m1_read_file`: empty
  data or a first non-whitespace byte `<`, `{` or `[` is rejected as non-media. Before eviction it opens `.part` and gets its
  actual length with `lseek(fd, 0, 2)`; an open/lseek failure or a length different from `done->size`
  rejects the stream.
- Calls `cache_make_room_other(done->size, 1, &cap, disk - done->size)` (other on-disk stream parts
  count against the 8 GiB cache quota) to evict existing entries when needed; if eviction freed
  bytes, `ne_stream_budget_add` returns that capacity to the active tap. Requires room and
  `done->size <= cap`.
- Renames `.part` to the final `<song_id>.<ext>` path, `open(O_RDWR)` + `fsync` flushes the audio,
  calls `net_sync_dir(NE_AUDIO_DIR)`, appends a cache index entry copying `song_id`, `title`, `sub`,
  `album`, `art`, `level`, `type`, `path`, `file`, `size = done->size`, `duration_ms`, with monotonic
  `saved_seq`/`last_used` from `next_seq`, then `cache_save()`. Index save failure removes the final
  file and fails.
- On success updates `cw.saved_id` (so `ne_cache_take_saved` lets `patch/neplay.c` call
  `cache_slot_from_cache` and switch matching live queue rows/slots to the local file), requests the
  cached cover via `ne_cached_cover_get(e->art, ...)` and unlinks `.done`, returning 1.
- Any failure calls `cache_adopt_cleanup` to unlink both `.part` and `.done`, adds the freed part
  bytes back to the stream budget, and returns 0, leaving no half-adopted file. Demo successful
  adoption and cleanup also return freed part bytes to the budget; a short/partially-written `.done`
  is retried for up to 5 ticks before it is treated as corrupt.

## While Playing watch and cleanup

`patch/neplay.c` owns a `.scratch` watch table `ne.stream_watch[4]` of `REC_ID`s with each entry's URL
hash and retry count, driven by the session timer (`stream_tick` inside `ne_play_step`):

- Each tick reads the live queue's current and next record ids (`mclGetPlayPos`). If the mode is not
  While Playing, the kill switch is set, the card is unmounted, or Radio is active, it clears the watch
  table and calls `ne_stream_disable` only when a generation is active; when the tap is not enabled it
  only clears the watch table.
- Current and next remote, uncached NetEase slots with a stored URL are added to the watch table if not
  already watched (up to 4 entries; when full, a current/next watch is kept and a non-current/non-next
  entry is reused). An overwritten entry is still processed in the same tick (adopted on `.done` or
  discarded) so its files never become orphans. A still current/next watch is retained so an auto-next
  can finish adopting the previous track's `.done`.
- For each watched entry it derives `.part` and `.done` from its stored URL hash and the active `gen`.
  If `.done` exists it reads it (exact struct size), checks magic and calls `ne_cache_adopt_stream`;
  unreadable/invalid records and failed adoptions unlink `.part` and `.done`. A `.done` is adopted even
  after auto-next made the slot non-keep, because playback can advance before the next UI tick. If no
  `.done` exists, a `.part` for a slot that is no longer current/next is unlinked; a current/next
  `.part` waits for playback to reach EOF. Slots that became local/cached or lost their URL discard
  their files and drop from the watch table; when a slot's URL changes, the old hash files are cleaned
  and the watch follows the new URL.
- While Playing `cache_play_tick` only touches the current cached entry; it no longer queues a second
  background download. Off mode streams remote without enabling the tap; the old background download
  worker and Before Play mode are removed.

## Limits and known gaps

- Streams are cached only when played through hciplayer's types `2` and `8`, only for URLs under
  `music.126.net` (or its subdomains), and only during the current generation; a generation change,
  disable or kill switch discards partial files.
- No seek resume: a `pos0 != expected` read aborts the slot. A restart from position 0 truncates and
  rewrites from the start; there is no byte-range resume or retry of failed HTTP reads.
- The tap does not know the announced remote size: `.done.size` is the number of bytes read at EOF.
  Adoption compares `meta->size` only when known, so an unknown size accepts an EOF-truncated stream as
  complete. Content sniffing is limited to the first 32 bytes after leading whitespace (`<`, `{`, `[`).
- Budgets: 4 player slots, per-file cap `min(STREAMTAP_FILE_MAX, max_total)` (512 MiB), generation
  total `min(STREAMTAP_TOTAL_MAX, cache room, card free - 32 MiB reserve)` (2 GiB cap), and the same
  disk/index limits as the offline cache. Control reload is at most every 1000 ms, with forced reloads
  at stream start and EOF.
- `.part`/`.done` live untracked under `ne-stream`; boot cleanup removes stale files. Streaming remains
  serialized by the static tap mutex inside hciplayer; no stock return value or buffer is changed.
- Behavior is verified in the Unicorn harness with mocked stock calls, not on hardware audio/timing.
