# NetEase Stream Cache Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** While Playing caches NetEase songs by teeing the bytes hciplayer already reads from the playback stream into `.part` files, then adopting complete streams into the existing offline cache without a second download.

**Architecture:** A read-only wrapper around stock `stream_read_internal` (`0x4a6014`) in hciplayer writes URL-hash/generation `.part` files under `/mnt/mmc/.m1plus/ne-stream` when a demo-written `/tmp/m1plus-stream-cache` control file is valid. Demo enables the control per playback session, watches current/next queue slots for `.done` markers, validates and adopts parts through the existing cache index/eviction/cover path, and disables/cleans everything on stop/mode/source/Radio/kill transitions.

**Tech Stack:** MIPS o32 freestanding C payloads (`-Oz`, no `.bss` in hciplayer payload; demo `.scratch` state), Python build/pin tooling, Unicorn payload tests, existing card filesystem mocks.

**Spec:** `docs/superpowers/specs/2026-12-24-netease-stream-cache-design.md`

## Global Constraints

- Never stage `AGENTS.md`; never modify `VERSION`, `test/golden.sha256`, `docs/history.md`; never run `ruff format`.
- Keep crash guard and `/mnt/mmc/m1plus-off` kill switch; never write bootloader/recovery.
- Pin every hciplayer binary edit and fail on mismatch; payload has no non-empty `.bss`.
- `docs/modules/netease.md` ≤ 40,000 bytes; release rootfs ≤ 55,885,824 bytes; new docs ≤ 40,000 bytes.
- Never execute extracted firmware or reference-clone code; clone references outside the repo.
- Run direct Python via `uv run --locked python -I`; pass make vars as make args (`make LLVM_BIN=/usr/bin ...`), not env prefixes in commands unless building via `env` is needed for `tools/build.py`.
- Before `make dev`/`make check`/full tests, wait while `pgrep -f '[t]ools/check.py --dev'` matches.
- Known baseline failures only: `docs` (2 known lines), `webapi`, `bootlogo`, `navbars`, `cardrun`.

## Review Focus

- MPlayer probing reads bytes then seeks back to `pos == 0` before playback: tap must truncate/restart the part and still finalize the full song, not permanently abort.
- Seek forward/backward to a non-zero offset, read-ahead gap, or retry with a mismatched `pos`: delete the partial part, never emit `.done`, and never change stock return/buffer.
- Concurrent preload/crossfade streams and table overflow: separate part files per stream, same `url_hash+gen` collision skipped, oldest slot evicted with part deleted, no fd leak.
- Control disabled/generation changed/kill switch during an active read or EOF: close/unlink old part, write no `.done` after disable; new generation starts cleanly.
- Adoption under full/all-protected cache or bad/truncated/HTML/size-mismatched part/done: obey capacity/protection/reserve, clean part/done on every failure, leave existing protected entries untouched; unknown announced size accepted.

---

### Task 1: Rootfs headroom from lossless PNG packing

**Files:**
- Modify: `tools/mod_icons.py` (`PACKED` tuple and comment)
- Regenerate: `assets/icons/png/tape_hubs_metal.png`, `usb_dac.png`, `usb_storage.png`, `btrecv_icon.png`, `wifits_icon.png`, `ipod_wheel.png`, `pc_atlas.png`, `ipod_wheel_dark.png`, `tape_top.png`

**Interfaces:**
- Consumes: existing `tools/png_pack.py` `pack(im)` and `cmd_generate()` behavior.
- Produces: smaller committed PNGs with identical pixels/size/mode, freeing rootfs margin before new payload code.

- [ ] **Step 1: Extend `PACKED` in `tools/mod_icons.py`**

Add the nine names above to `PACKED` (keep existing `tape_hubs_normal`, `tape_hubs_chrome`); update the comment to say the largest generated pictures are packed losslessly for rootfs headroom.

- [ ] **Step 2: Regenerate committed PNGs**

Run: `uv run --locked python -I tools/mod_icons.py --generate`
Expected: completes; `git status --short assets/icons/png` shows only the nine files changed (other generated PNGs byte-identical). Verify each changed PNG has same size/mode/pixels as HEAD (`git show HEAD:assets/icons/png/<n>.png` vs new via Pillow) and total bytes decreased by > 30,000.

- [ ] **Step 3: Run asset tests**

Run: `make LLVM_BIN=/usr/bin LLD_BIN=/usr/bin test TEST=assets`
Expected: `assets` section passes (no new failures).

- [ ] **Step 4: Commit**

```bash
git add tools/mod_icons.py assets/icons/png/tape_hubs_metal.png assets/icons/png/usb_dac.png assets/icons/png/usb_storage.png assets/icons/png/btrecv_icon.png assets/icons/png/wifits_icon.png assets/icons/png/ipod_wheel.png assets/icons/png/pc_atlas.png assets/icons/png/ipod_wheel_dark.png assets/icons/png/tape_top.png
git commit -m "build: pack more generated icons for rootfs headroom"
```

---

### Task 2: hciplayer read-only stream tap

**Files:**
- Create: `patch/streamtap.h`
- Create: `patch/streamtap_player.c`
- Modify: `tools/mod_player.py`
- Create: `test/pod/streamtap.py`

**Interfaces:**
- Consumes: stock hciplayer `stream_read_internal` `0x4a6014`, `stream_t` fields `+0x18 type`, `+0x30/+0x34 pos` (lo/hi), `+0x48 eof`, `+0x5c url`; hciplayer PLT slots already in `.rel.plt` for `mkdir`, `unlink`, `pthread_mutex_lock`, `pthread_mutex_unlock`.
- Produces (in `patch/streamtap.h`):
  - constants `STREAMTAP_CTL`, `STREAMTAP_DIR`, `STREAMTAP_MAGIC`, `STREAMTAP_DONE_MAGIC`, `STREAMTAP_HOST_MAX`, `STREAMTAP_URL_MAX`, `STREAMTAP_FILE_MAX`, `STREAMTAP_TOTAL_MAX`, `STREAMTAP_KILL`.
  - structs `streamtap_ctl_t { char magic[8]; unsigned gen, max_file, max_total; char host[STREAMTAP_HOST_MAX]; }`, `streamtap_done_t { char magic[8]; unsigned url_hash, gen, size; char url[STREAMTAP_URL_MAX]; }`.
  - inline `unsigned st_url_hash(const char *url)`, `int st_stream_path(char *out, unsigned cap, unsigned hash, unsigned gen, int done)`.
  - under `#ifdef PEQ_PLAYER`: `int streamtap_read(void *s, char *buf, int len);`.
- Produces (in `tools/mod_player.py`): `STREAM_READ`, `STREAM_READ_CALLS` (six `(addr, 0x0c129805, 'streamtap_read')` entries), `PINS` additions for `0x4a6014`/field accesses, manifest `stream_read_calls`, `symbols` regex including `streamtap_`.

- [ ] **Step 1: Write `patch/streamtap.h`**

Implement the exact constants/structs/inline helpers from the spec. `st_stream_path` appends `STREAMTAP_DIR "/"`, 8 lowercase hex digits hash, `'-'`, 8 lowercase hex digits gen, then `done ? ".done" : ".part"` and NUL; return 0 if `cap` too small. `st_url_hash` computes FNV-1a32 with seed `2166136261u` and prime `16777619u` over UTF-8 bytes (same result as `m1_fnv`).

- [ ] **Step 2: Write failing player tests in `test/pod/streamtap.py`**

Define `SECTIONS = [player_tests]` and `player_tests(ctx)` using `import mod_player`, `PEQ = sibling('peq')`, and a `TapPlayer(PEQ.Player)` subclass. In `TapPlayer`, trap `0x4a6014` to simulate stock reads from scripted per-stream chunks (write bytes to `buf`, advance `s->pos` at `+0x30/+0x34`, set `s->eof` at `+0x48`, return `ret`), and implement libc traps for `fopen`/`fread`/`fwrite`/`fclose`/`unlink`/`mkdir`/`pthread_mutex_lock`/`pthread_mutex_unlock`/`clock_gettime` over an in-memory `files` dict (supporting `"wb"`, `"rb"`, append/position; `fwrite` appends bytes and returns item count; `unlink` removes path). Assert:

```python
# pins/manifest
stock = open(os.path.join(paths.find_stock(paths.ZIP), 'rootfs', mod_player.REL), 'rb').read()
built = open(os.path.join(WORK, 'rootfs', mod_player.REL), 'rb').read()
manifest = json.load(open(os.path.join(WORK, 'playerbuild', 'manifest.json')))
for addr, old, name in mod_player.STREAM_READ_CALLS:
    fn = manifest['symbols'][name]
    expect(mod_player.word(stock, addr) == old and mod_player.word(built, addr) == (0x0c000000 | fn >> 2), ...)
expect({0x4a6014, 0x4a6058, 0x4a6090, 0x4a622c, 0x4a6234, 0x4a6274, 0x4a5b10, 0x4a68d8} <= {a for a, _, _ in mod_player.PINS}, ...)
# mutating each new pinned word makes check_stock refuse (same pattern as test/pod/radio.py icy_tests)

# wrapper forwarding and gating
# stream s has type=2, url=cstr('http://m7.music.126.net/a.flac'), pos=0, eof=0
# no control / bad magic / kill file / local path / wrong host / http://radio.example -> no files, return exact ret
# valid control gen=7, host='music.126.net', max_file=100, max_total=200:
# read 40 bytes at pos 0 -> STREAMTAP_DIR/<hash8>-00000007.part has those bytes, no .done
# read 60 bytes at pos 40 -> part has 100 bytes
# read 0 with eof=1 -> .done parses as streamtap_done_t (magic M1SD001, hash, gen=7, size=100, url)
# read 0 without eof -> no done, next read continues and writes
# pos0==0 with existing active slot -> part truncated to new bytes and restarts expected
# pos jump 10 when expected 20 -> part unlinked, no done; later pos!=0 reads write nothing
# ret exceeding max_file or remaining max_total -> part unlinked, no done, stock ret returned
# fwrite failure and done write failure -> part/done cleaned, no crash, stock ret returned
# second URL in same generation shares max_total; gen change after clock += 1000 removes old part
# multi-stream: two URLs write separate parts; 5th active stream evicts oldest part; duplicate hash/gen second stream not opened
```

Run: `make LLVM_BIN=/usr/bin LLD_BIN=/usr/bin test TEST=streamtap/player_tests`
Expected: FAIL (new file/tap not built).

- [ ] **Step 3: Implement `patch/streamtap_player.c`**

Include `streamtap.h` then `peq.h` (for generated libc macros and `PEQ_KILL`; or use `STREAMTAP_KILL` from header). Implement `streamtap_read` wrapping `STREAM_READ 0x4a6014u` exactly as spec:

- `.data` static state: `tap_mutex[8]` (`unsigned long long`, 64 zero bytes), control cache (`loaded`, `valid`, `gen`, `max_file`, `max_total`, `used_total`, `last_check_ms`, `host[64]`), `seq`, `slots[4]` (`void *stream`, `FILE *file`, `unsigned active, hash, gen, expected, last_used`, `char url[512]`). No `.bss`.
- Helpers: `now_ms()` with `clock_gettime(1, &ts)` (struct `{int sec, nsec;}`); lock/unlock via `pthread_mutex_lock/unlock((void *)tap_mutex)`; `url_host_ok(url, host)` checking `http://`/`https://`, host boundary suffix; `ctl_load_locked(force)` reading control file, checking `STREAMTAP_KILL`, validating magic/gen/nonzero caps/printable host, clamping `max_file <= min(max_total, STREAMTAP_FILE_MAX)`, resetting `used_total` and aborting active slots on gen change/invalid/disabled; `slot_abort_locked(slot)` closes file and unlinks its part; `slot_finish_locked(slot, s)` on ret==0/eof after forced control check closes file, writes `streamtap_done_t` with slot's stored url/hash/gen/expected, unlinks part if done write fails; `tee(s, buf, ret, pos0)` and `tap_eof(s, ret)`.
- Wrapper captures `pos0` from `s` before stock, calls stock, then if `ret > 0 && buf && ret <= len` calls `tee`; if `ret <= 0` calls `tap_eof`; always returns stock `ret` unchanged.
- On `ret > 0`, active slot with `pos0 == 0` truncates/restarts; `pos0 != expected` aborts; budget/file checks abort on exceed; `fwrite` failure aborts. New slot only when `pos0 == 0`, control valid, URL matches host/len, no duplicate hash+gen active slot, free/evicted slot, and `ret` fits budget.
- On `ret <= 0`, active slot: forced control check first; `ret == 0 && eof && expected > 0` finalizes; `ret < 0` or empty EOF aborts; `ret == 0 && !eof` keeps slot.

- [ ] **Step 4: Update `tools/mod_player.py`**

- Add `'streamtap_player.c'` to `SOURCES`; add `'streamtap'` to manifest symbol regex.
- Add `STREAM_READ = 0x4a6014`, `STREAM_READ_CALLS = ((0x4a6308, 0x0c129805, 'streamtap_read'), (0x4a6348, 0x0c129805, 'streamtap_read'), (0x4aac34, 0x0c129805, 'streamtap_read'), (0x4aada4, 0x0c129805, 'streamtap_read'), (0x4ccce4, 0x0c129805, 'streamtap_read'), (0x4ccf68, 0x0c129805, 'streamtap_read'))`.
- Add PINS: `(0x4a6014, 0x27bdffc0, 'stream_read_internal prologue')`, `(0x4a6058, 0x8e020018, 'stream_read_internal: lw type +0x18')`, `(0x4a6090, 0x8e110048, 'stream_read_internal: lw eof +0x48')`, `(0x4a6170, 0xae030048, 'stream_read_internal: sw eof +0x48')`, `(0x4a6228, 0xae030048, 'stream_read_internal: sw eof +0x48')`, `(0x4a622c, 0x8e030030, 'stream_read_internal: lw pos lo +0x30')`, `(0x4a6234, 0x8e050034, 'stream_read_internal: lw pos hi +0x34')`, `(0x4a626c, 0xae060030, 'stream_read_internal: sw pos lo +0x30')`, `(0x4a6270, 0xae030034, 'stream_read_internal: sw pos hi +0x34')`, `(0x4a6274, 0xae000048, 'stream_read_internal: sw zero eof +0x48')`, `(0x4a5b10, 0xae82005c, 'stream_open: sw url +0x5c')`, `(0x4a68c4, 0x8e04005c, 'stream_close: lw url +0x5c')`, `(0x4a68d8, 0x8e04005c, 'stream_close: lw url +0x5c')`.
- Add LIBC entries: `'mkdir': ('int', 'const char *, int', 'mkdir')`, `'unlink': ('int', 'const char *', 'unlink')`, `'pthread_mutex_lock': ('int', 'void *', 'pthread_mutex_lock')`, `'pthread_mutex_unlock': ('int', 'void *', 'pthread_mutex_unlock')`.
- `check_stock`: verify `STREAM_READ_CALLS` words. `compile_payload` link adds `-u streamtap_read`. `patch()` rewrites each call-site word with `0x0c000000 | syms['streamtap_read'] >> 2`. Manifest adds `stream_read_calls` list like `icy_calls`.

- [ ] **Step 5: Run tests and format**

Run: `make LLVM_BIN=/usr/bin format && make LLVM_BIN=/usr/bin LLD_BIN=/usr/bin test TEST=streamtap,peq,radio,crossfade,mqa`
Expected: all listed sections pass (no new failures; `streamtap/player_tests` passes).

- [ ] **Step 6: Commit**

```bash
git add patch/streamtap.h patch/streamtap_player.c tools/mod_player.py test/pod/streamtap.py
git commit -m "feat: add hciplayer stream cache tap"
```

---

### Task 3: Demo stream control and cache adoption API

**Files:**
- Create: `patch/nestream.c`, `patch/nestream.h`
- Modify: `patch/neaudio.c`, `patch/neaudio.h`, `patch/home.c`, `tools/pod.py`
- Modify: `test/pod/netease.py` (new `stream_cache_tests` section appended to `SECTIONS`)

**Interfaces:**
- Consumes: `patch/streamtap.h` structs/helpers; `ne_cache_mode()`, `ne_cache_total()`, `NE_AUDIO_MAX`, `NE_AUDIO_FILE_MAX`, `NE_AUDIO_DIR`, `NET_RESERVE_KB`, `m1_free_kb`, `m1_card_mounted`, `m1_save_as`, `home_off`, `rd_running`, `get_wifisignal`, `ne_api_guard`.
- Produces (`patch/nestream.h`):
  - `void ne_stream_boot(void);`
  - `int ne_stream_enable(void);`
  - `void ne_stream_disable(void);`
  - `unsigned ne_stream_gen(void);`
  - `void ne_stream_budget_add(unsigned bytes);`
- Produces (`patch/neaudio.h`):
  - `int ne_cache_adopt_stream(const ne_cache_ent_t *meta, const char *url, const streamtap_done_t *done, const char *part_path, const char *done_path);`

- [ ] **Step 1: Write failing tests in `test/pod/netease.py`**

Add `stream_cache_tests(ctx)` before `SECTIONS` and append it to `SECTIONS`. Use existing helpers (`_ne_cache_m`, `_cache_index`, `_cache_file`, `_cache_ent`, `_cache_ent_read`, `NE_CACHE_SET`, etc.) and `Machine` card/fs mocks. Assert:

```python
# control file lifecycle
# mode default 1 (While Playing), card mounted, wifi on, CA present, wall set: ne_stream_enable()==1
# control file exists; unpack streamtap_ctl_t (magic b'M1ST001\0', gen nonzero, host b'music.126.net', max_file <= STREAMTAP_FILE_MAX, max_total <= 2<<30)
# ne_stream_gen() == gen; STREAMTAP_DIR created; stale files in STREAMTAP_DIR removed on enable
# ne_stream_budget_add(1000) raises max_total by 1000 same gen (capped at 2<<30) and rewrites control
# ne_stream_disable() unlinks control and every file in STREAMTAP_DIR; gen becomes 0; card unmounted still unlinks control, clears no files
# guards: mode Off/Before Play, no card, kill switch, no wifi, missing CA, wall=0, free_mb too small -> enable returns 0, no control
# ne_stream_boot() unlinks control + .tmp and clears STREAMTAP_DIR when card mounted

# adoption API
# part path = STREAMTAP_DIR/<hash8>-<gen8>.part with b'fLaC'+bytes; done struct with matching magic/hash/gen/size/url
# meta size matches done.size; ne_cache_adopt_stream(...) == 1:
#   final NE_AUDIO_DIR/<id>.flac exists with same bytes, part+done gone, index has entry size/meta,
#   ne_cache_take_saved() returns song id, ne_cache_lookup finds it, ne_cache_rows includes it, cached cover requested
# unknown announced size (meta size 0) accepted; announced mismatch rejected and part+done cleaned
# bad done magic, url_hash, gen 0, size 0, size > NE_AUDIO_FILE_MAX, wrong url text, missing part, empty/HTML/JSON first byte -> 0, no final/index, part+done cleaned
# already cached song -> 0, part+done cleaned, existing entry untouched
# index write failure (fail write NE_AUDIO_INDEX + '.tmp') -> 0, final/part/done removed, no index entry
# cache full with all entries protected -> 0, part+done cleaned, protected entry file stays
# eviction: unprotected old entry evicted by cache_make_room, adoption succeeds and active stream control max_total increased by freed bytes
```

Run: `make LLVM_BIN=/usr/bin LLD_BIN=/usr/bin test TEST=netease/stream_cache_tests`
Expected: FAIL (functions not defined/built).

- [ ] **Step 2: Implement `patch/nestream.h` and `patch/nestream.c`**

- Include `streamtap.h`, `neaudio.h`, `common.h`, `home.h`, `netfile.h`, `neapi.h`, `radio.h` as needed.
- `.scratch` state `{ unsigned gen, max_total, active; }`; `gen` increments on enable, skips 0. `ne_stream_enable()` checks `ne_cache_mode() == NE_CACHE_BACKGROUND`, `!home_off()`, `m1_card_mounted()`, `!rd_running()`, `get_wifisignal() > 0`, `ne_api_guard() == NE_OK`, `m1_free_kb(NE_AUDIO_DIR, &kb)`; creates `CARD_DIR`, `NE_AUDIO_DIR`, `STREAMTAP_DIR`; clears `STREAMTAP_DIR` entries; computes `budget = min(STREAMTAP_TOTAL_MAX, NE_AUDIO_MAX - ne_cache_total())` and `free_budget = kb*1024 > NET_RESERVE_KB*1024 ? kb*1024 - NET_RESERVE_KB*1024 : 0`, `max_total = min(budget, free_budget)`, `max_file = min(STREAMTAP_FILE_MAX, max_total)`; if `max_total == 0` disable/return 0; fills `streamtap_ctl_t` with magic/gen/max_file/max_total/host `"music.126.net"`; writes atomically with `m1_save_as(STREAMTAP_CTL, STREAMTAP_CTL ".tmp", 0644, &ctl, sizeof ctl)`; sets active/gen/max_total on success else unlinks and returns 0.
- `ne_stream_disable()`: unlink `STREAMTAP_CTL` and `.tmp`; if card mounted clear `STREAMTAP_DIR` (opendir/readdir/unlink files, closedir); zero active/gen/max_total.
- `ne_stream_budget_add(bytes)`: if active && bytes: `new_total = min(STREAMTAP_TOTAL_MAX, max_total + bytes)`; if changed, update max_file = min(STREAMTAP_FILE_MAX, new_total), rewrite control same gen atomically, update `ns.max_total` on success (ignore failure).
- `ne_stream_boot()` calls disable (works without card too).
- `home.c` include `nestream.h`, call `ne_stream_boot()` in `home_boot` next to other boot cleanup calls.
- `tools/pod.py`: add `'nestream.c'` to `SOURCES`; add `'ne_stream_enable', 'ne_stream_disable', 'ne_stream_gen', 'ne_stream_budget_add', 'ne_stream_boot', 'ne_cache_adopt_stream'` to `NE_KEEP` (tests call them directly until/after neplay uses them).

- [ ] **Step 3: Implement `ne_cache_adopt_stream` in `patch/neaudio.c` / `patch/neaudio.h`**

Include `streamtap.h`, `nestream.h`, `netfile.h` (already `net.h`/`netfile.h` present). Implement exact validation/order from spec:
- Require `meta`, `url`, `done`, `part_path`, `done_path`, `m1_card_mounted()`, `c_id_ok(meta->song_id)`, `meta->song_id[0]`, `ne_cache_path_for(meta->song_id, meta->type, path, sizeof path)`.
- Validate done magic/url hash/gen/size/url text/announced size (`meta->size == 0 || meta->size == done->size`), `done->size <= NE_AUDIO_FILE_MAX`.
- If `ne_cache_lookup(meta->song_id, 0)` already cached: unlink part+done, return 0.
- Read first 4 bytes with `m1_read_file(part_path, 4, &n)`; reject `n == 0` or first byte `<`/`{`/`[`; free head.
- `cache_load()`; record `before = ne_cache_total()`; `cache_make_room(done->size, 1, &cap)`; if fail or `done->size > cap`: cleanup part+done, return 0. If `before > ne_cache_total()` call `ne_stream_budget_add((unsigned)(before - after))`.
- `rename(part_path, path)`; on fail cleanup part+done return 0; `net_sync_dir(NE_AUDIO_DIR)` (ignore return like worker).
- Ensure `ce && cn < NE_AUDIO_MAX_ENTRIES`; fill entry like worker (`ent=*meta`, size=done->size, saved_seq/last_used = next_seq++, file basename/path, c_copy sanitized fields, level/type); `cache_save()`; on fail `cn--`, unlink(path), cleanup done, return 0.
- On success: set `cw.saved_id` under `cw.mu` to song id; call `ne_cached_cover_get(e->art, cover_path, sizeof cover_path)`; unlink(done_path); return 1.
- Every failure path unlinks both `part_path` and `done_path`.

- [ ] **Step 4: Run tests and format**

Run: `make LLVM_BIN=/usr/bin format && make LLVM_BIN=/usr/bin LLD_BIN=/usr/bin test TEST=netease/stream_cache_tests,netease/cache_tests,streamtap,assets`
Expected: pass (existing `cache_tests` still passes because While Playing flow not yet switched in Task 4).

- [ ] **Step 5: Commit**

```bash
git add patch/nestream.c patch/nestream.h patch/neaudio.c patch/neaudio.h patch/home.c tools/pod.py test/pod/netease.py
git commit -m "feat: add NetEase stream control and cache adoption"
```

---

### Task 4: Switch While Playing to stream tap in playback

**Files:**
- Modify: `patch/neplay.c`
- Modify: `patch/neaudio.c` only if a helper is needed for budget/cleanup (no worker behavior change for Before Play)
- Modify: `test/pod/netease.py` (`cache_tests` Background section updated; add `stream_play_tests` section to `SECTIONS`)

**Interfaces:**
- Consumes: Task 3 `ne_stream_enable/disable/gen/budget_add`, `ne_cache_adopt_stream`, `streamtap_done_t`, `st_url_hash`, `st_stream_path`.
- Produces: While Playing sessions enable the tap before player start, adopt current/next complete streams, clean skipped partials, and disable via `ne_cache_cancel`.

- [ ] **Step 1: Update `cache_tests` Background expectations and add failing `stream_play_tests`**

Update the Background mode block in `cache_tests` (currently around "Background: stream first, cache the current track in the background") to expect:
- after `ne_play_start` + URL step + `ne_play_step(1000)`: `m.played` remote URL, `STREAMTAP_CTL` exists, `ne_stream_gen() != 0`, no `m.thread` and no CDN request (`state.get('cdn') is None`).
- simulate hciplayer completion: compute `h = st_url_hash(url)` via Python FNV or call `ne_cover_hash`; path `f'{STREAMTAP_DIR}/{h:08x}-{gen:08x}'`; write `part` bytes `state['audio']`, write `done` struct `struct.pack('<8sIII512s', b'M1SD001\0', h, gen, len(audio), url.encode())`; call `ne_play_step(2000)`; expect `NE_AUDIO_INDEX` and final `ne_audio/1101.flac` equal audio, part/done gone, no CDN request; offline cached playback uses local path/size and no URL request.
- `cache_tests` existing Before Play/Off worker tests unchanged.

Add `stream_play_tests(ctx)` and append to `SECTIONS`; use `play_m`/`_cache_play_route` helpers; assert:
- While Playing two-song session: control enabled before `m.played` set; current slot watched; writing `.part` only keeps remote; writing `.done` adopts, `pod_queue_replace_cache_path`/record path becomes local, slot cached, Cached Songs row appears, cached cover queued; second tick does not re-adopt.
- skip: current partial `.part` without `.done`, play next (`m.play(recs,1); m.play_status=2; step`), previous part deleted, new current watch works and adopts on `.done`.
- preload: next song `.done` while current still playing gets adopted and its queue record becomes local.
- invalid done/hash/size/HTML first byte cleaned; unknown meta size 0 accepted; announced size mismatch rejected.
- stop (`ne_play_stop`), logout (`ne_play_stop` from nelogin or API logout path), mode change `ne_cache_set(0/2)`, Radio (`rd_running`/`ne_play_step` deact), kill switch (`home_off`), queue replacement deactivate: control unlinked, `STREAMTAP_DIR` files cleared, watch cleared.
- Off/Before Play: Off streams remote with no control; Before Play still uses worker and never enables tap; all-cached session no control; cached current touch still updates last_used.
- capacity: adoption evicts oldest unprotected entry and raises control max_total via budget add; all protected refuses adoption and deletes part/done.

Run: `make LLVM_BIN=/usr/bin LLD_BIN=/usr/bin test TEST=netease/stream_play_tests`
Expected: FAIL (tap not wired).

- [ ] **Step 2: Wire lifecycle and watch/adoption in `patch/neplay.c`**

- Include `nestream.h` and `streamtap.h`.
- In `neaudio.c` `ne_cache_cancel()` call `ne_stream_disable()` (include `nestream.h`) so every existing cancel path (mode change, stop, new start, prep stolen, deactivation, Radio/kill through `ne_play_step`) disables tap and clears stream files.
- `cache_play_tick`: remove `do_cancel` for `NE_CACHE_BACKGROUND` and remove the `else if (mode == NE_CACHE_BACKGROUND)` background `ne_cache_request` branch; keep cached current `touch` and all Before Play branches/prefetch unchanged.
- `prep_finish`: after setting active slots and before `pod_start_player`, if `p->mode == NE_CACHE_BACKGROUND` and any active slot has `!s->local && s->has_url && s->url[0]`, call `ne_stream_enable()` (ignore failure; playback continues remote).
- Add watch state to `ne` `.scratch`: `unsigned stream_watch[4]; int nstream_watch;` cleared in `clear_session_locked` and `prep_finish`. Add static `stream_tick(unsigned now)`:
  - if `ne_stream_gen() == 0` or `ne_cache_mode() != NE_CACHE_BACKGROUND` or `home_off()` or `!m1_card_mounted()` or `ne_radio_active()`: if gen nonzero call `ne_stream_disable()`, clear watch, return.
  - determine current rec (`rec_id_at(PLAY_QUEUE, mclGetPlayPos())`) and next rec (`pos+1`); mark watch entries keep if equal to either; add current/next if slot exists, `!local`, `has_url`, `url[0]` and not already watched (evict oldest non-keep or oldest when full). For each watch entry: get slot via `slot_of(rec_id)`; if gone/local/cached or no url -> drop; compute hash/gen paths; if `.done` exists (`access` or `m1_read_file`): read up to `sizeof(streamtap_done_t)+1` bytes with `m1_read_file`; if exact struct and magic, call `cache_meta_from_slot`, `ne_cache_adopt_stream(meta, url, &done, part_path, done_path)`; on success or failure drop entry (adopt handles cleanup on failure; on success saved_id updates slot later); if no `.done`: if `keep` and `.part` exists or not yet started -> keep; if `!keep` -> unlink part/done, drop.
- `ne_play_step_inner`: call `stream_tick(now_ms)` after `ne_cache_step(now_ms)` and before `ne_cache_take_saved` / `cache_slot_from_cache`; keep `cache_protect_now()` before `ne_cache_step`.
- Ensure `ne_play_start_inner` still calls `ne_cache_cancel()` (now disables old tap) before prep; `prep_finish` enables new tap only for While Playing remote sessions.
- `tools/pod.py` `NE_KEEP` already includes stream helpers.

- [ ] **Step 3: Run focused tests and format**

Run: `make LLVM_BIN=/usr/bin format && make LLVM_BIN=/usr/bin LLD_BIN=/usr/bin test TEST=netease,streamtap,peq,radio,crossfade,mqa`
Expected: all pass.

- [ ] **Step 4: Commit**

```bash
git add patch/neplay.c patch/neaudio.c test/pod/netease.py
git commit -m "feat: cache NetEase playback streams while playing"
```

---

### Task 5: Documentation, full verification and release package

**Files:**
- Create: `docs/modules/streamtap.md`
- Modify: `docs/architecture.md`, `docs/modules/netease.md`, `docs/recipes.md`
- Add: `docs/superpowers/specs/2026-12-24-netease-stream-cache-design.md` (already untracked; commit with plan)
- Add: `docs/superpowers/plans/2026-12-24-netease-stream-cache.md` (this plan; commit)

**Interfaces:**
- Consumes: Tasks 1–4 behavior/tests/pins.
- Produces: accurate module docs within budgets, updated recipe/module index, full dev/release verification.

- [ ] **Step 1: Write `docs/modules/streamtap.md`**

Document current behavior concisely (< 40,000 bytes): control file struct/fields/paths, `.part`/`.done` naming and `streamtap_done_t`, hciplayer wrapper pin/calls/fields, control cache/re-read 500 ms/force on new stream+EOF, URL host gating, slot lifecycle (start pos0, restart pos0 truncate, mismatch abort, EOF finalize, ret<=0 non-EOF, slot table eviction, kill switch), budget `max_file/max_total` + `used_total`, demo `ne_stream_*` enable/disable/budget/boot lifecycle, `ne_cache_adopt_stream` validation/eviction/index/cover/saved_id and failure cleanup, watch table current/next adoption/cleanup, limits/known gaps (no seek resume, no byte-range retry, unknown size accepts truncated EOF, host `music.126.net` only, HTTP/HTTPS streaming paths).

- [ ] **Step 2: Update existing docs**

- `docs/architecture.md`: add row `| [Stream cache](../../modules/streamtap.md) | Read-only hciplayer playback stream tee and NetEase While Playing cache adoption |` near NetEase/Radio rows.
- `docs/modules/netease.md`: update Offline cache While Playing bullet (tap/control/auto-adopt/cleanup; link streamtap.md), Sources list add `patch/nestream.c`, `patch/nestream.h`, `patch/streamtap.h`; keep file ≤ 40,000 bytes (condense other text as needed). Update Playback if it mentions background download/While Playing worker cancellation.
- `docs/recipes.md`: add row in "Where things live": `| hciplayer stream tap (STREAM_READ_CALLS, PINS, LIBC, streamtap_player.c) | tools/mod_player.py; patch/streamtap_player.c; [Stream cache](../../modules/streamtap.md) |` and note rootfs PACKED headroom in "Rootfs binary patch" or collateral if useful; keep docs test budget/paths satisfied.

- [ ] **Step 3: Run docs-focused tests and full dev**

Run: `make LLVM_BIN=/usr/bin LLD_BIN=/usr/bin test TEST=docs,assets,tools`
Expected: only the two known baseline `docs` failures (`docs/recipes.md: commit 2ef3283a exists`, `docs/superpowers/specs/2026-12-23-netease-cloud-music-design.md: 63447 bytes > 40000`); verify `wc -c docs/modules/netease.md` ≤ 40000.

Wait while `pgrep -f '[t]ools/check.py --dev'` matches, then run:
`make LLVM_BIN=/usr/bin LLD_BIN=/usr/bin dev`
Expected: only the five known baseline failures (`docs`, `webapi`, `bootlogo`, `navbars`, `cardrun`), 0 crashed.

- [ ] **Step 4: Build and verify release package**

Run: `env LLVM_BIN=/usr/bin LLD_BIN=/usr/bin uv run --locked python -I tools/build.py` (log to `/tmp/opencode/stream-cache-build.log`), check `rootfs.squashfs` size ≤ 55,885,824; run `uv run --locked python -I tools/fwtool.py verify out/M1Plus-V2.1-1.13.0-release-update.bin`, record size and SHA-256.

- [ ] **Step 5: Commit docs, spec and plan**

```bash
git add docs/modules/streamtap.md docs/architecture.md docs/modules/netease.md docs/recipes.md docs/superpowers/specs/2026-12-24-netease-stream-cache-design.md docs/superpowers/plans/2026-12-24-netease-stream-cache.md
git commit -m "docs: document NetEase stream cache"
```
