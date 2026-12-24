# NetEase Cached Song Covers Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Cache one local 500 px cover for every cached NetEase song, serve it offline in Cached Songs, Now Playing, Big Cover and queue thumbnails, and remove cached covers in lockstep with cached audio entries.

**Architecture:** Extend `patch/necover.c` with a dedicated cached-song cover directory `/mnt/mmc/.m1plus/ne-cache-art/` and a target flag in its existing download queue/worker, storing `<fnv1a32(url)>.jpg` with one 500 px fetch and no general `ne-art` trim. `patch/neaudio.c` requests/removes/prunes cached covers as cache entries change; `patch/nepage.c` and `patch/neplay.c` route cached-song cover lookups to the new API while non-cached flows keep `ne_cover_get`.

**Tech Stack:** C fixed-address MIPS payload, `necover.c`/`neaudio.c`/`neplay.c`/`nepage.c`, Unicorn tests (`test/pod/netease.py`), Python registries (`tools/pod.py`), `uv run --locked python -I`.

**Spec:** `docs/superpowers/specs/2026-12-24-netease-cache-covers-design.md`

## Global Constraints

- Never edit or stage `AGENTS.md`; do not edit `VERSION`, `test/golden.sha256`, or `docs/history.md`; never run `ruff format`.
- Pass `LLVM_BIN=/usr/bin LLD_BIN=/usr/bin` to make/build commands; run `make LLVM_BIN=/usr/bin format` after C edits.
- Keep `docs/modules/netease.md` ≤ 40,000 bytes (currently 39,995; condense prose as needed) and release rootfs ≤ stock 55,885,824 bytes.
- Keep NetEase guard/kill-switch, playback/cache-mode/settings semantics and no Bluetooth/`hciplayer` changes.
- Do not change general `ne-art` cover cache behavior, size limits or UI layout/translations. New cached cover directory is `/mnt/mmc/.m1plus/ne-cache-art/`; one 500 px cover per unique art URL, shared by cached songs with the same URL.

## Review Focus

1. Empty/non-HTTPS/invalid art or cover download failure must not block or fail audio caching; cached songs remain playable and show placeholders.
2. Cached cover files must live only in `ne-cache-art` (never general `ne-art` trimming) and use one 500 px file per URL; general cover requests/backoff must not be affected by cached-cover entries.
3. Deleting/evicting/removing/missing-audio entries must delete cached covers only when no remaining cached entry references the same art URL; shared art stays until the last referencing entry is removed.
4. Cache load must remove unreferenced cached covers and leftover temp files; it must not remove covers referenced by current cache entries.
5. Offline Cached Songs rows, Now Playing, Big Cover and queue thumbnails must resolve cached covers with no network; non-cached playback/browse paths must still use `ne_cover_get` and `ne-art`.

---

### Task 1: Cached cover target API in `necover`

**Files:**
- Modify: `patch/necover.h`, `patch/necover.c`, `test/pod/netease.py` (`cover_tests`/`review_fix_tests`), `tools/pod.py` (`NE_KEEP` exports for new public functions if needed by tests)

**Interfaces:**
- `#define NE_CACHE_ART_DIR CARD_DIR "/ne-cache-art"`
- `int ne_cached_cover_get(const char *url, char *path, unsigned cap);` — same semantics as `ne_cover_get` (`1` cached, `0` queued/downloading, `-1` invalid/card/failed) but always fetches a single 500 px cover (`?param=500y500` / `&param=500y500`) into `NE_CACHE_ART_DIR/<fnv1a32(url)>.jpg`, no 32 MiB trim.
- `void ne_cached_cover_remove(const char *url);` — unlink the cached cover file for `url` when mounted.
- `void ne_cached_cover_prune(const char *const *urls, int n);` — scan `NE_CACHE_ART_DIR`, delete `.jpg` files whose hash is not among non-empty `urls[]`, and delete leftover `.jpg.tmp` temp files; ignore other entries.
- Queue/bad-backoff entries in `necover.c` gain a cached-target flag; duplicate detection, path selection, bad backoff keys, and worker dispatch distinguish cached vs general targets. General `ne_cover_get` still uses `ne-art` with `-250.jpg`/`-500.jpg`, existing trim, caps, and URL checks.

- [ ] **Step 1: Write failing cover tests**

In `test/pod/netease.py` `cover_tests`/focused sections:
- Call `ne_cached_cover_get('https://p1.music.126.net/c.jpg', path, 128)` before worker run: returns `0`, path equals `/mnt/mmc/.m1plus/ne-cache-art/<hash8>.jpg`, queues worker; run worker with a JPEG answer and assert URL ends `?param=500y500`, no Cookie/Referer, saved file in `ne-cache-art`, not in `ne-art`; second call returns `1`.
- Same URL can also use general `ne_cover_get` 250/500 independently; cache dirs and bad-backoff entries do not collide. Test cached cover failure marks only cached bad state (does not suppress general 250/500 retry, and vice versa).
- `ne_cached_cover_remove` deletes the cached file; `ne_cached_cover_prune` keeps hashes in `urls[]`, deletes unreferenced `.jpg` and `.jpg.tmp` files, ignores non-jpg, and does nothing when card unmounted.
- General `ne_cover_trim` only touches `ne-art` and leaves `ne-cache-art` files intact.
- Add new exported symbols to `test/pod/netease.py` `PSYMS`/`NE_KEEP` path as needed.

Run focused:
`make LLVM_BIN=/usr/bin LLD_BIN=/usr/bin test TEST=netease/cover_tests`
Expected: fail for missing functions/queue target/path before implementation.

- [ ] **Step 2: Implement target in `necover`**

Update `patch/necover.h`/`necover.c` as defined above: add target bit to queue/bad structs, `cov_path(..., cached)`, cached path `<hash8>.jpg`, cached fetch always 500 px, skip `ne_cover_trim` for cached, add wrapper functions, and implement remove/prune. Keep general API behavior and bounds.

- [ ] **Step 3: Verify focused GREEN and format**

Run:
`make LLVM_BIN=/usr/bin format`
`make LLVM_BIN=/usr/bin LLD_BIN=/usr/bin test TEST=netease/cover_tests,netease/review_fix_tests`
Expected: PASS, existing cover tests still green.

- [ ] **Step 4: Commit Task 1**

Stage explicit files (`patch/necover.h`, `patch/necover.c`, `test/pod/netease.py`, `tools/pod.py`) and commit:
`feat: add cached NetEase cover target`

---

### Task 2: Sync cached covers with audio cache, list and playback

**Files:**
- Modify: `patch/neaudio.c`, `patch/nepage.c`, `patch/neplay.c`, `test/pod/netease.py` (`cache_tests`, `ui_tests`, playback/cache fixtures as needed)

**Interfaces:**
- Consumes `ne_cached_cover_get`, `ne_cached_cover_remove`, `ne_cached_cover_prune` from Task 1.
- `neaudio.c`: on successful cache entry save request `ne_cached_cover_get(entry.art, path, sizeof path)`; when dropping an entry (`cache_drop`, used by remove/eviction/missing audio/lookup/rows) copy/remove entry and if no remaining `ce[]` entry has the same non-empty `art`, call `ne_cached_cover_remove(art)`; after load/save cleanup call `ne_cached_cover_prune` with all current non-empty `ce[].art` URLs.
- `nepage.c`: `np_prep_tile` for `NP_CACHED` rows uses `ne_cached_cover_get(row->art, path, sizeof path)` instead of `ne_cover_get(row->art, 0, ...)`; other kinds unchanged.
- `neplay.c`: `ne_rec_cover` and `ne_rec_thumb` capture `slot->cached`; when cached use `ne_cached_cover_get(art, path, cap)` (both use the single cached 500 px file), otherwise keep `ne_cover_get(art, big, ...)`.

- [ ] **Step 1: Write failing integration tests**

Extend `test/pod/netease.py` cache/UI/playback tests:
- After a successful audio cache save with art URL, a cached cover request is made for that art (`param=500y500`) and cover file lands in `ne-cache-art`; when audio save has empty/non-HTTPS/invalid art or cover fetch fails, audio entry still saved/playable and no fake cover file.
- Cached Songs list paints rows using cached cover files offline (no network cover request needed when file exists); If cover missing and worker/network available, it queues via cached target; general chart/browse cover paths still use `ne-art` 250/500.
- Cached playback (`ne_play_start_cached` and cached slot from mode) `ne_rec_cover`/`ne_rec_thumb`/Now Playing/Big Cover/queue thumb resolve cached cover file offline; non-cached playback keeps general cover cache behavior.
- Remove/eviction/missing-audio cleanup deletes cached cover; two cached entries sharing same art keep cover when one is removed and delete it when last is removed; load prunes unreferenced cached covers/temp files and keeps referenced ones; general `ne-art` trim doesn't remove cached covers.
- Update existing `cache_tests` fixtures to account for the extra cover queue/worker/network answer where needed; keep all existing cache mode/worker/capacity assertions.

Run focused RED:
`make LLVM_BIN=/usr/bin LLD_BIN=/usr/bin test TEST=netease/cache_tests,netease/cover_tests,netease/ui_tests`
Expected: fail for missing cache-cover sync/uses.

- [ ] **Step 2: Implement integration**

Implement `neaudio.c`, `nepage.c`, `neplay.c` changes as defined above; keep all cache paths/guard/worker lock semantics and existing general cover paths unchanged. Avoid network/card failures affecting audio cache success.

- [ ] **Step 3: Format and verify focused tests**

Run:
`make LLVM_BIN=/usr/bin format`
`make LLVM_BIN=/usr/bin LLD_BIN=/usr/bin test TEST=netease`
Expected: all NetEase sections pass, including existing cache and playback tests.

- [ ] **Step 4: Commit Task 2**

Stage explicit files (`patch/neaudio.c`, `patch/nepage.c`, `patch/neplay.c`, `test/pod/netease.py`) and commit:
`feat: cache NetEase song covers with audio`

---

### Task 3: Docs, release check and full verification

**Files:**
- Modify: `docs/modules/netease.md`; commit new spec/plan if still untracked.

- [ ] **Step 1: Update docs within budget**

Update `docs/modules/netease.md` Covers/Offline cache sections: new `ne-cache-art` directory, one 500 px `<fnv1a32(url)>.jpg` per cached song art URL, shared by cached songs with same URL, requested on cache save/looked up offline for Cached Songs/Now Playing/Big Cover/queue thumb, removed when last referencing cache entry is dropped, orphan/temp prune on load; general `ne-art` unchanged. Condense nearby prose so file remains ≤ 40,000 bytes (currently 39,995; 5 bytes headroom).

Run `make LLVM_BIN=/usr/bin LLD_BIN=/usr/bin test TEST=docs,assets,tools` (only the two known baseline docs failures allowed).

- [ ] **Step 2: Full verification and release validation**

Run `make LLVM_BIN=/usr/bin format`; focused `TEST=netease,settings/layout_tests,menu/settings_tests,i18n,assets`; wait until no `tools/check.py --dev`, then full `make LLVM_BIN=/usr/bin LLD_BIN=/usr/bin dev` (only five known baseline failures acceptable, 0 crashes). Run `env LLVM_BIN=/usr/bin LLD_BIN=/usr/bin uv run --locked python -I tools/build.py`; verify `out/M1Plus-V2.1-1.13.0-release-update.bin` with `tools/fwtool.py verify`; record rootfs ≤ 55,885,824 and SHA-256. If rootfs exceeds stock, losslessly pack additional mod-owned PNGs via existing `png_pack`/`PACKED` mechanism; do not remove features.

- [ ] **Step 3: Commit docs and remaining explicit files**

Stage explicit changed paths (`docs/modules/netease.md`, new spec/plan, any remaining tool/test/doc change; never stage `AGENTS.md`, never `git add -A`) and commit:
`docs: document cached NetEase song covers`
Confirm `git status --short` leaves only pre-existing `AGENTS.md` modification.
