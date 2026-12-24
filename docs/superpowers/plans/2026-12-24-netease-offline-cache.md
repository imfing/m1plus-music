# NetEase Cloud Music Offline Audio Cache Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a 2 GiB automatic offline audio cache for NetEase Cloud Music with three playback cache modes, a Cached Songs page, and strict isolation from local library/history.

**Architecture:** `patch/neaudio.c` owns the card cache directory, atomic text index, LRU eviction, one detached HTTPS download worker, and the UI-side step that applies results. `patch/neplay.c` maps cached songs to local paths in playback slots, drives background/Before Play downloads, and extends the existing queue/player hooks to wait for missing Before Play files. `patch/nepage.c` adds a local `NP_CACHED` page and root entries; Settings gains a three-choice value/picker page. Shared history/playback code recognizes NetEase cache paths as server tracks.

**Tech Stack:** C payload (`patch/ne*.c`), Unicorn/stock mocked tests (`test/pod/netease.py`, `test/pod/settings.py`, `i18n`, `docs`), Python registries/previews (`tools/pod_pages.py`, `tools/pod_i18n.py`, `tools/preview/`).

**Spec:** `docs/superpowers/specs/2026-12-24-netease-offline-cache-design.md`

## Global Constraints

- Cache root is `/mnt/mmc/.m1plus/ne-audio/`; audio cache never enters local library, Favorites, Recent Played, Queue History, Listening Stats, or Scrobble log.
- Maximum cache size is 2 GiB including complete files plus active `.part` bytes; keep `NET_RESERVE_KB` 32 MiB free; single file max 512 MiB; index max 2048 entries / 2 MiB.
- Evict lowest persistent access sequence first, protecting current playing song and current NetEase queue; no eviction when none unprotected.
- Setting file `/mnt/data/m1plus/netease-cache`: `0` Off, `1` While Playing (default), `2` Before Play.
- Keep kill switch, card mount checks, source isolation, no NAS/proxy, no stock library writes, no `ruff format`, no `VERSION`/`test/golden.sha256`/`docs/history.md` edits, never stage `AGENTS.md`.
- Run C formatting with `make LLVM_BIN=/usr/bin format`; commands use `LLVM_BIN=/usr/bin LLD_BIN=/usr/bin` for builds/tests.

## Review Focus

- Interrupted/cancelled download while switching tracks, modes, stopping playback, or kill switch: `.part` must not survive or count toward cache; late result must not add stale entry.
- Cache index write failure or corrupted/oversized index during init: deterministic cleanup of orphans, no partial manifest, no crash.
- Before Play transition/queue jump when target file disappears or download stalls: hook must fall back/defer safely and never start a remote stream, with bounded wait and "Try Again" on failure.
- Local cached NetEase file playing through stock local playback paths: no writes to recentplay/oftenplay/Home Recently Played/Queue History/Listening Stats/Scrobble log, and More sheet still blocks Add/Delete.
- 2 GiB boundary with announced size missing or actual size larger than announced, and all entries protected: worker must stop at hard cap and never exceed 2 GiB.

---

### Task 1: Settings mode and cache module foundation

**Files:**
- Create: `patch/neaudio.h`, `patch/neaudio.c`
- Modify: `tools/pod.py`, `patch/home.h` if needed, `tools/pod_pages.py`, `patch/m1plus.c`, `patch/setfiles.c`, `tools/pod_i18n.py`, `test/pod/netease.py`, `test/pod/settings.py`, `tools/preview/preview_settings.py`
- Test: `test/pod/netease.py` `cache_tests`, `test/pod/settings.py` `layout_tests`, `i18n`, `docs`

**Interfaces:**
- `patch/neaudio.h`: `#define NE_CACHE_FILE "/mnt/data/m1plus/netease-cache"`, enum `NE_CACHE_OFF=0, NE_CACHE_BACKGROUND=1, NE_CACHE_BEFORE=2`; `int ne_cache_mode(void)`, `int ne_cache_set(int mode)`, `const char *ne_cache_mode_key(int mode)`.
- `tools/pod_pages.py`: `ACT_NECACHE=233` value row in `VALUE_ACTIONS` with `VALUE_INIT='While Playing'`; `ACT_NECACHESET=234` in `CHECK_ACTIONS`; `NECACHE_PAGE = Page('m1plus_necache', ..., layout=[Row('While Playing', ACT_NECACHESET, 1), Row('Before Play', ACT_NECACHESET, 2), Row('Off', ACT_NECACHESET, 0)])` appended after `m1plus_netquality` in `PAGE_ORDER`; `NETEASE_CACHE_MODE_LABELS=('While Playing','Before Play','Off')`; row `Row('NetEase Cache', ACT_NECACHE, NECACHE_PAGE_INDEX)` plus note in `LIBRARY_PAGE`; `'netease-cache'` in `SETTING_FILES`; raise `INFO_DUR`/`INFO_SFOLD` consistently per recipes.
- `patch/m1plus.c`: `VK_NECACHE` value text from `ne_cache_mode_key`; row table entry `{ACT_NECACHE, VK_NECACHE, ACT_NECACHESET, ne_cache_mode, ne_cache_set}` (or existing value/picker mechanism). `patch/setfiles.c`: `{NE_CACHE_FILE, K_CHAR}` bump count.
- `tools/pod.py`: add `'neaudio.c'` to `SOURCES`.
- i18n keys: `NetEase Cache`, `While Playing`, `Before Play`, note `Caches played songs on the card, up to 2 GB.` (all 13 languages). `Off` already exists.

Tests:
- `cache_tests`: default mode is While Playing; missing/invalid file reads default; `ne_cache_set(0/1/2)` saves `0`/`1`/`2`; invalid refused; `ne_cache_mode_key` maps labels; Settings Library contains NetEase Cache row, picker page has 3 rows/checks, tapping saves and updates row; `SETTING_FILES` contains `netease-cache` and Settings Files page reflects it.
- `settings/layout_tests` page list includes `m1plus_necache`; preview state added.
- Run: `make LLVM_BIN=/usr/bin LLD_BIN=/usr/bin test TEST=netease/cache_tests,settings/layout_tests,i18n,docs` (docs expected only 2 baseline failures).

### Task 2: Cache paths, index, rows, lookup/touch and LRU eviction

**Files:**
- Modify: `patch/neaudio.h`, `patch/neaudio.c`, `test/pod/netease.py`
- Test: `cache_tests` sections for pure index/path/eviction.

**Interfaces:**
- Constants: `NE_AUDIO_DIR CARD_DIR "/ne-audio"`, `NE_AUDIO_INDEX NE_AUDIO_DIR "/index"`, `NE_AUDIO_MAX (2u<<30)`, `NE_AUDIO_FILE_MAX (512u<<20)`, `NE_AUDIO_MAX_ENTRIES 2048`, `NE_AUDIO_INDEX_MAX (2u<<20)`.
- `typedef struct { char song_id[NE_ID], title[NE_TITLE], sub[NE_SUB], album[NE_SUB], art[NE_ART], file[64], level[16], type[8], path[96]; unsigned size, duration_ms, last_used, saved_seq; } ne_cache_ent_t;`
- `int ne_cache_path_for(const char *song_id, const char *type, char *out, unsigned cap)` (validate ASCII safe id, lowercase type 1..7 chars fallback `mp3`, max path fits 96).
- `int ne_cache_lookup(const char *song_id, ne_cache_ent_t *out)` verifies file exists, removes missing entries from index, fills path.
- `int ne_cache_touch(const char *song_id)` updates `last_used` to `++next_seq`, saves index.
- `int ne_cache_rows(ne_rows_t *out)` fills `NE_ROW_SONG` rows from valid index sorted by `last_used` descending; caller frees with `ne_rows_free`.
- `int ne_cache_total(unsigned long long *out)` and internal eviction `ne_cache_make_room(unsigned need, const char *protect_current, const char *const *protect_ids, int nprotect, unsigned long long *out_cap)`.
- Index format: `M1NA1 <next_seq>\n` then tab-separated sanitized fields `last_used\tsaved_seq\tsize\tduration_ms\tsong_id\tfile\ttitle\tsub\talbum\tart\tlevel\ttype\n`; sanitize control/tab/newline to spaces on write, reject malformed lines, skip duplicates, remove missing files; write atomically through `m1_card_write(NE_AUDIO_DIR, NE_AUDIO_INDEX, ...)`; remove `.part` and files not referenced by valid index on init; if index write fails after adding a file, unlink new file.

Tests:
- Path sanitization/normalization (`../`, slash, weird type fallback, long input rejected); lookup missing/corrupt/oversized index; rows sorted and missing files dropped; touch increases sequence and survives reload; eviction by lowest `last_used`/saved tie, protects current and queued IDs; no unprotected candidate returns 0; 2048 entry cap evicts oldest unprotected; `.part`/orphan cleanup; 2 GiB cap arithmetic includes part/complete and index limit.
- Run: `make LLVM_BIN=/usr/bin LLD_BIN=/usr/bin test TEST=netease/cache_tests,netease/parse_tests`.

### Task 3: Background/download worker and UI step

**Files:**
- Modify: `patch/neaudio.h`, `patch/neaudio.c`, `test/pod/netease.py`

**Interfaces:**
- `int ne_cache_request(const ne_cache_ent_t *meta, const char *url, const char *level, const char *type, unsigned url_size, unsigned priority)` (priority 0 prefetch, 1 current); returns 1 accepted/active, 0 refused/invalid/mode Off/guard failure/card absent.
- `void ne_cache_step(unsigned now_ms)` UI poll/apply; `void ne_cache_cancel(void)` cancel running+pending and remove `.part`; `int ne_cache_take_failed(char *song_id, unsigned cap)` once.
- `void ne_cache_protect_set(const char *current_id, const char *const *ids, int n)` store current+queue IDs for eviction.
- Worker uses `net_req_t` GET HTTPS-only `NET_FAIL|NET_HTTPS|NET_NODOWNGRADE` (no Cookie/Referer, 3 redirects, connect 10s, no total limit, low-speed stall 1 B/s 60s), write callback via `net_file_t` with cap `min(FILE_MAX, 2GiB - total_other)` and reserve `NET_RESERVE_KB`, reject non-200/text/html/JSON/XML/empty/mismatched announced length/first byte `<`/`{`/`[`, write `<final>.part`, success result handed to UI; UI renames, updates index; cancellation/failure unlinks part. One detached serial thread; UI only touches manifest/index/eviction; worker never calls widgets/stock.

Tests:
- `cache_tests`: request accepted in Background/Before modes, rejected Off/offline/no card/kill switch/invalid URL; worker executes scripted GET (HTTPS options, no Cookie/Referer, stall/low-speed, cap); success writes file via rename, index entry contains metadata/size/level/type; result not applied twice; cancel mid-transfer removes part and ignores late result; HTTP 500/HTML/oversized/cap failure does not add index and reports failure; queue/prefetch priority cancels lower priority; network guard retries/no crash.
- Run: `make LLVM_BIN=/usr/bin LLD_BIN=/usr/bin test TEST=netease/cache_tests`.

### Task 4: Playback integration, three modes and hook deferral + isolation

**Files:**
- Modify: `patch/neplay.c`, `patch/neplay.h`, `patch/neaudio.c`, `patch/radio.c` (hook 16 extension), `patch/sbsrc.c`, `patch/recent.c`, `patch/scrobble.c`, `test/pod/netease.py` (paging/ui/cache tests), `test/pod/menu.py` if settings interactions.
- Keep existing Hook 51 `ne_start_playqueue` and Hook 16 `rd_start_player` pinned behavior.

**Interfaces:**
- `ne_slot_t` adds `char cache_path[96]; unsigned char from_cache, cache_requested, cache_wait, cache_fail;` (or equivalent).
- `ne_play_start`: before rejecting Wi-Fi, lookup cache for candidates; cached slots get local path + cached metadata (`level/type/size/duration`), are fresh; only uncached rows request URL batches. All-cached/offline allowed; target uncached offline keeps "Connect to Wi-Fi first".
- Background mode: cached hits local; uncached stream remote and `ne_play_step` requests worker for current song (priority 1), cancels on track change/stop/mode off; no remote fallback in Before Play.
- Before Play mode: queue rows use local cache paths; target missing waits worker before `prep_finish`, toast "Downloading…"; while playing, request next uncached queue row prefetch (priority 0); when stepping/jumping to missing local path, defer until worker completes. Hook 51 waits for cache file (extends existing fresh-URL wait); Hook 16 (`rd_start_player`) checks `ne_cache_before_start()` for missing Before Play local path, records pending start and returns without trampoline; `ne_play_step` calls `stock_start_player_trampoline()` once completed; failure/timeout/queue change clears pending and toasts "Try Again". Cache existing local file passes through stock.
- `ne_rec_size/level` use cached metadata; URL keep-alive skips cache-backed slots; `ne_start_playqueue` passes when cache file exists.
- Isolation: `sbs_playing_stream()` returns true when `ne_rec_ours(rec)` (or cached path); `sbs_play_record()` skips `ne_rec_ours(rec)`; `recent_note()` skips `ne_rec_ours` / `ne_cache_path_ours`; `scrobble_started`/`scrobble_note` treat cache path/NetEase rec as non-local (no local log/history/listens/qhist); `playmore` Add/Delete disabled; no local scan of `.m1plus/ne-audio`.

Tests:
- `cache_tests`: Background plays remote then worker completes and next play uses local path, no URL request for cached song; offline playback of cached rows works without Wi-Fi; Before Play delays player start until download completes (state/toasts) and builds local path queue; queue jump waits for missing cache; auto/manual next/prev missing cache defers Hook 16 then starts via trampoline; failure/timeout clears waiting and toasts Try Again; Off mode streams remote and creates no request; mode switch cancels download; kill switch logout stop cancel; isolation assertions: no recentplay/oftenplay/Home recent/Queue History/Listening Stats/scrobble file writes while playing cached local path, More sheet blocks Add/Delete, lyrics/cover still work; `ne_rec_size/level` cached info.
- Run: `make LLVM_BIN=/usr/bin LLD_BIN=/usr/bin test TEST=netease` (all sections), plus targeted `menu,queuepage` if needed.

### Task 5: Cached Songs page, root entry and preview

**Files:**
- Modify: `patch/nepage.c`, `tools/pod_i18n.py`, `tools/preview/preview_netease.py`, `test/pod/netease.py`
- Test: `test/pod/netease.py` `cache_tests`, `ui_tests`, `charts_tests` root expectations, `i18n`.

**Interfaces:**
- Add `NP_CACHED` frame kind; `np_is_track_kind` includes it for track painting/menus/Play/Shuffle; `np_load` builds rows from `ne_cache_rows` without API request, `np_update_status` shows No Results when empty.
- Root rows add `Cached Songs` (icon `pod_ic_songs`) in logged root between My Music and Audio Quality (6 rows) and in unlogged root after pills (2 rows); root activation pushes `NP_CACHED` title `Cached Songs`. Cached page row tap calls `ne_play_start` with cached rows (force local cache playback even in Off mode via flag/function `ne_play_start_cached` or parameter).
- Preview: logged root 6 rows, add `netease-cached` panel from sample cache rows (or empty/with rows), update sheet.
- i18n `Cached Songs` translations.

Tests:
- `cache_tests`/`ui_tests`: logged/unlogged root order and icons; tap Cached Songs opens local list with manifest metadata sorted last_used; empty shows No Results; Back returns root; Play/Shuffle/tap row builds local paths and works offline with Wi-Fi off; Off mode cached page still local; missing row dropped; preview panel generated.
- Run: `make LLVM_BIN=/usr/bin LLD_BIN=/usr/bin test TEST=netease, i18n` and preview inspect.

### Task 6: Docs, previews and final verification

**Files:**
- Modify: `docs/modules/netease.md`, `docs/modules/settings.md`, `docs/settings-guide.md`, `docs/guide.md`, `docs/architecture.md`, maybe `docs/modules/network.md`, `tools/preview/preview_settings.py`, `test/pod/settings.py`, `test/pod/i18n.py` if needed.
- Spec/plan already in `docs/superpowers/`.

**Steps:**
- Update browse section with `Cached Songs`, cache mode, cache directory/index/cap/eviction, Before Play behavior/hook extension, isolation and limits; remove “offline audio downloads are intentionally out of scope”; update Settings Persisted choices and guide.
- Add preview states for `m1plus_necache` picker and Library row; inspect root/logged/unlogged/cached/settings previews.
- Run focused tests, then final `make LLVM_BIN=/usr/bin LLD_BIN=/usr/bin dev` (known 5 pre-existing baseline failures docs/webapi/bootlogo/navbars/cardrun), rebuild release `uv run --locked python -I tools/build.py` with `LLVM_BIN=/usr/bin LLD_BIN=/usr/bin`, verify with fwtool, record artifact/hash, commit explicitly (never AGENTS.md).
