# NetEase Cached Songs Grouping and Sorting Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [x]`) syntax for tracking.

**Goal:** Show NetEase cached songs as Cached Songs → Artist → Album → Songs, with a sort menu in the ... popup (Recent / Most Played / A–Z with a tick) and persisted per-song play counts.

**Architecture:** Extend the cache index to `M1NA2` with `play_count` and expose it on cache rows. In `nepage.c`, keep `NP_CACHED` as the artist-level root and add `NP_CACHED_ALBUMS` / `NP_CACHED_TRACKS` levels built dynamically from `ne_cache_rows` metadata; add the sort rows to the cached ... popup. Cache files, LRU quota and isolation remain unchanged.

**Tech Stack:** C payload (MIPS), `uv run python -I tools/check.py`, Unicorn harness tests (`test/pod/netease.py`).

**Spec:** `docs/superpowers/specs/2026-12-25-netease-cached-grouping-design.md`.

## Global Constraints

- Keep NetEase isolation: cached songs stay out of local library/Favorites/history/scrobble and cached pages make no API requests.
- Cache files remain `/mnt/mmc/.m1plus/ne-audio/<song_id>.<ext>`; 8 GiB cap, 512 MiB/file, LRU eviction, download queue and cover cache behavior unchanged.
- Existing `M1NA1` index entries migrate to `M1NA2` with `play_count = 0` without losing cached files or metadata.
- All new translation keys have all 13 languages in `tools/pod_i18n.py`; `docs/modules/netease.md` and `docs/modules/settings.md` stay <= 40,000 bytes.
- Do not stage `AGENTS.md`; do not touch `VERSION`, goldens or `docs/history.md`.
- Existing tests assuming a flat Cached Songs page must be updated to navigate the new hierarchy.

## Review Focus

- Old `M1NA1` index loads all valid entries as zero-play `M1NA2`, rewrites once, and corrupt/oversized indexes still read empty and clean orphans.
- Play count increments once per playback start via lazy touch (not per timer tick), persists on flush/stop/background, and does not break LRU protection.
- Removing the last song in an album leaves no stale album/artist group on Back; Clear All behaves from the top level and empty states show No Results.
- Sort selection applies to artist groups, album groups and songs; ties are deterministic, `Unknown` sorts last in A–Z, selection survives Back/levels and resets on reopening NetEase.
- Unlogged/offline Cached Songs works without API/network, album/song covers still use `ne-cache-art`, and Play/Shuffle on all three cached levels queues only that level's scope in the current sort order.

---

### Task 1: Cache index play counts and migration

**Files:**
- Modify: `patch/neaudio.h`, `patch/neaudio.c`, `patch/neparse.h` (add `unsigned play_count` at end of `ne_row_t` and `ne_cache_ent_t`), `test/pod/netease.py`
- Test helper updates: `ROW_SIZE = 684`, `O_PLAY = 680`, `ENT_SIZE = 876`, `_row` returns `plays`, `_cache_ent` accepts `plays`, `_cache_ent_read` returns `plays`, `_cache_index` writes `M1NA2` with a 12th field and supports an explicit old-format option.

**Interfaces:**
- Produces: `ne_cache_ent_t.play_count` and `ne_row_t.play_count`; `ne_cache_rows` copies each entry's count into its row; `M1NA2` header + 12 tab fields (play count last); `ne_cache_touch_lazy` increments `play_count` and `last_used`.
- Consumes: existing `cache_save`, `cache_load`, `cache_parse_line`, `ne_cache_rows`.

- [x] **Step 1: Add failing cache tests** in `cache_tests`:
  - `ne_cache_touch_lazy` on an entry increments `play_count` in memory and only writes the index on flush; flushed index starts `M1NA2 ` and contains the count; direct `ne_cache_touch` keeps its immediate-save behavior.
  - An `M1NA1` index with valid entry/files loads all metadata with `plays == 0`, keeps files, and rewrites as `M1NA2`; existing corrupt/bad-header/oversized cases still produce an empty `M1NA2` index and remove orphans.
  - Update existing index assertions from `M1NA1` to `M1NA2` and exact row dict expectation to include `'plays': 0`.
- [x] **Step 2: Run `make test TEST=netease/cache_tests LLVM_BIN=/usr/bin LLD_BIN=/usr/bin`** and confirm RED.
- [x] **Step 3: Implement** `play_count` in both structs, 12-field V2 save/parse, one-time V1 parse (`play_count = 0`, `dirty = 1`), and `ne_cache_touch_lazy` increment with saturating `0xffffffff` cap; update `neaudio.h` comments.
- [x] **Step 4: Run the same test** until green, then format `patch/neaudio.c`, `patch/neaudio.h`, `patch/neparse.h`.

### Task 2: Cache hierarchy, sorting and play-count UI

**Files:**
- Modify: `patch/nepage.c`, `tools/pod_i18n.py`
- Test: `test/pod/netease.py` (update existing Cached Songs tests; add `cached_group_tests` section and register it in `SECTIONS`)

**Interfaces:**
- Consumes: `ne_cache_rows` rows now carrying `play_count`; existing cached cover helpers.
- Produces: `NP_CACHED` (artists), `NP_CACHED_ALBUMS`, `NP_CACHED_TRACKS`; frame fields for raw artist/album keys; `np.cache_sort` (0 Recent, 1 Most Played, 2 A–Z); chip bar layout/hit/paint; `Recent` translation key (13 languages).

- [x] **Step 1: Add failing UI/grouping tests** in `cached_group_tests` and update existing cache-page tests:
  - Top Cached Songs lists cached artist groups (title, album/song counts, `pod_ic_artists` 24 px rows) ordered by Recent; tap opens albums with cached cover tiles and song count; tap opens songs. Play/Shuffle pills show on all three levels when their scope is non-empty and each builds an independent queue: top = all cached songs, artist = that artist's cached songs, album = that album's cached songs, all in the current sort/group order; tapping a song still starts the album queue at that row.
  - Three chips `Recent`, `Most Played`, `A–Z` show on all cached levels; selecting each reorders artists, albums and songs per spec (group play sum, last_used/saved_seq ties, case-insensitive UTF-8 names, `Unknown` last in A–Z); selection survives level navigation/Back and resets to Recent on page reopen; switching resets scroll to top.
  - `Unknown` groups for empty `sub`/`album`; missing metadata has no crash and counts stay correct.
  - Remove a song via row sheet rebuilds the album page and count; removing the last song shows No Results; Back to album/artist levels omits the empty group; Clear All from top removes all and shows No Results/Settings-only popup; subpages show Settings-only popup.
  - Play count test: play a cached song through `ne_play_step` lazy touch, return to Cached Songs, switch Most Played and verify order/count persistence; loading a `M1NA1` index in the page still works.
  - Update existing `cache_tests`/`ui_tests`/cover tests that currently expect flat Cached Songs rows and 40 px covers on the first page to navigate artist → album first; offline no-API assertions remain.
- [x] **Step 2: Run `make test TEST=netease/cached_group_tests,netease/cache_tests,netease/ui_tests,netease/stream_cache_tests,netease/dark_cache_tests LLVM_BIN=/usr/bin LLD_BIN=/usr/bin`** and confirm RED.
- [x] **Step 3: Implement** cached kind helpers, grouping builders (artist/album/song filtering and comparators), scoped Play/Shuffle queue builders for all three levels, navigation/Back/popup/title changes, sort chip layout/paint/hit handling, footer count from total valid cached songs, play/remove/clear behavior, and reset of sort on session reset.
- [x] **Step 4: Add `Recent` to `tools/pod_i18n.py`** in all 13 languages (reuse existing `Most Played`, `A–Z`, `Unknown`, count keys).
- [x] **Step 5: Format `patch/nepage.c` and run** the focused command from Step 2 plus `i18n` until green.

### Task 3: Documentation and full verification

**Files:**
- Modify: `docs/modules/netease.md`, `docs/guide.md`

- [x] **Step 1: Update docs** for the three-level Cached Songs hierarchy, sort chips/default/persistence, `M1NA2` play counts/migration, and unchanged file/quota/isolation behavior. Prune `docs/modules/netease.md` so it stays <= 40,000 bytes; update the Cached Songs paragraph in `docs/guide.md`.
- [x] **Step 2: Run targeted tests** (`docs,i18n,netease/cached_group_tests,netease/cache_tests,netease/ui_tests,netease/stream_cache_tests,netease/stream_play_tests,netease/dark_cache_tests,netease/download_tests,netease/download_ui_tests`) and format check.
- [x] **Step 3: Run full `make dev LLVM_BIN=/usr/bin LLD_BIN=/usr/bin`**, verify the new `update.bin` with `uv run python -I tools/fwtool.py verify`, and report path, size, and SHA-256.
