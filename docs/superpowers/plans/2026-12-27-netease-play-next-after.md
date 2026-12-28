# NetEase Play Next / Play After Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Complete phase 1 sections 5 and the remaining part of section 6: add NetEase row-menu Play Next / Play After, including cached/offline rows, queued URL resolution, queue-only NetEase sessions, refusals, and existing shared Queue/Now Playing behavior.

**Architecture:** Add `ne_queue_add` / `ne_queue_refusal` to `patch/neplay.c`, reusing `upnext_refusal`, `pod_queue_insert`, existing cache lookup and `ne_api_urls` worker pattern. NetEase queue rows use existing `ne_slot_t` records and `REC_ID` slots; cached rows insert immediately, uncached rows use one pending URL request consumed by `ne_play_step`. NetEase page row menu exposes the two rows only when allowed and maps results to existing toasts. No new hook, timer or thread.

**Tech Stack:** C payload (`patch/neplay.c/h`, `patch/nepage.c`), existing stock queue insertion (`patch/shuffle.c` `pod_queue_insert`), Unicorn tests (`test/pod/netease.py`, `test/pod/upnext.py`), preview/docs.

**Spec:** `docs/superpowers/specs/2026-12-25-netease-ui-management-design.md` section 5 and section 6 queue bullet.

## Global Constraints

- API requests only through `neapi` worker; page/session timers consume results.
- Kill switch `/mnt/mmc/m1plus-off` refuses network, queue writes and new page operations, preserving existing fallback.
- Existing stock queue/insertion rules, Shuffle saved order, DLNA locking, 1000-row scan window and 500 NetEase slot/session limits remain intact.
- Do not add new hooks, pins, timers or threads; use existing session timer `ne_play_step` and page timer.
- Queue rows must keep isolation from local library/history/statistics; existing NetEase cache/URL/cover/lyrics rules unchanged.
- User-visible strings use existing `pod_i18n.py` keys; module docs ≤ 40,000 bytes; do not change `VERSION`, `test/golden.sha256`, or `docs/history.md` on the feature branch.
- Tests/builds use `LLVM_BIN=/usr/bin LLD_BIN=/usr/bin`.

## Review Focus

- Play Next on the last song / Play After at end / multiple rows preserving order; Shuffle saved-order permutation and queue length cap.
- Cached rows offline vs uncached rows needing URL; mixed cached/uncached selection; no card/Wi-Fi/kill switch.
- Stale pending URL result after queue replaced/stopped/logout/Radio started/DLNA started; duplicate clicks while a request is pending.
- Queue-only session when current playing queue is local or Subsonic: no `start_player`, no mode change, session cleanup when all inserted rows leave queue.
- NetEase row menu on non-song/program/Downloads rows, queue page/Now Playing recognition, and all refusal toast messages.

---

### Task 1: Queue API and synchronous cached insertion

**Files:**
- Modify: `patch/neplay.h`, `patch/neplay.c`
- Tests: `test/pod/netease.py` (add `upnext_tests` to `SECTIONS`; reuse queue helper style from `test/pod/upnext.py`)

**Interfaces:**
- Produces in `patch/neplay.h`:
  - `#define NE_QUEUE_PENDING 3`
  - `#define NE_QUEUE_BUSY 4`
  - `#define NE_QUEUE_OFF 5`
  - `int ne_queue_refusal(void);` returns 0 when a row menu may offer Play Next/Play After; returns `UPNEXT_STREAM`, `UPNEXT_FOLDER`, `UPNEXT_DLNA`, or `NE_QUEUE_OFF` for Radio/stream/folder/DLNA/kill-switch states.
  - `int ne_queue_add(const ne_row_t *rows, int n, int after);` returns `UPNEXT_ADDED`, `UPNEXT_STARTED`, `NE_QUEUE_PENDING`, or negative `UPNEXT_*`/`NE_QUEUE_*` refusal. `after==0` inserts after current play position, nonzero appends at tail; rows keep order.
- Consumes: `upnext_refusal`, `up_playing` behavior (same refusal rules), `pod_queue_insert`, `ne_cache_lookup`, `ne_next_base_locked`, `ne_lock`, `ne_prep_t`/`ne_slot_t` layout and record-building rules from `prep_finish`.

- [ ] **Step 1: Add failing queue tests**

In `netease/upnext_tests` (using `test/pod/upnext.py` style queue machine setup) assert:
- no active queue: `ne_queue_add(rows,1,0)` returns `UPNEXT_STARTED`, starts queue via existing `ne_play_start` path, no extra toast;
- active local/NetEase queue playing at middle: cached row `after=0` lands at pos+1; `after=1` lands at tail; multiple rows preserve order;
- inserted records have unique REC_ID, expected REC_NAME/title/artist/album/path/type 8/class 0, `ne_rec_ours` true, `ne_rec_liked` reflects account, queue page recognizes them;
- queue-only session: active local/Subsonic queue with no NetEase session creates session slots for inserted rows, does not call `start_player`/change mode; when inserted rows leave queue, session cleans up;
- refusal: Radio/stream/folder/DLNA/kill switch returns expected nonzero from `ne_queue_refusal` and `ne_queue_add` leaves queue unchanged; queue length/scan-window/session socket limits return existing `UPNEXT_FULL`/`UPNEXT_MEMORY`/`NE_QUEUE_BUSY` without partial rows.

- [ ] **Step 2: Run failing test**

Run: `make test TEST=netease/upnext_tests,upnext LLVM_BIN=/usr/bin LLD_BIN=/usr/bin`
Expected: FAIL on missing functions.

- [ ] **Step 3: Implement queue API and cached insertion**

- Add `queue_only` state/session creation in `neplay` struct (and reset in `clear_session_locked`/`ne_play_stop`/auth reset) for a queue-only session when no NetEase session is active.
- Factor record/slot creation used by `prep_finish` into a helper for appended queue rows; ensure slot array growth keeps `base + nslots` contiguous REC_ID mapping and respects `NE_QUEUE_MAX`.
- `ne_queue_add`: validate rows/n; return refusal if `ne_queue_refusal()` nonzero; if no active playing queue call `ne_play_start(rows,n,0,0)` and return `UPNEXT_STARTED`; if all rows cached build slots/records, append slots under `ne_lock` (with `queued=0`, `live_idx` resolved by scan), build a `stSongInfo` deque and call `pod_queue_insert(rows, after)`; if insert fails rollback appended slots/records and return mapped code; on success start session timer and return `UPNEXT_ADDED`.
- Keep `ne_lock` order consistent with existing Hook 51/worker rules (`pod_queue_insert` takes stock payload lock; do not hold `ne_lock` across it if that conflicts with existing worker locking; slots appended/copy protected appropriately).

- [ ] **Step 4: Run passing test**

Run: `make test TEST=netease/upnext_tests,upnext LLVM_BIN=/usr/bin LLD_BIN=/usr/bin`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add patch/neplay.h patch/neplay.c test/pod/netease.py
git commit -m "feat(netease): add queue insertion API for cached rows"
```

---

### Task 2: Uncached URL resolution and pending-request lifecycle

**Files:**
- Modify: `patch/neplay.c`, `patch/neplay.h`
- Tests: `test/pod/netease.py` (`upnext_tests`)

**Interfaces:**
- Produces `ne.qpend` single pending queue-add state (rows copy, after flag, target generation/auth, requested ids, result slots) consumed in `process_urls_result`/`ne_play_step`; pending URL request uses `ne_api_urls(ids, n, ne_quality_get(), gen)` and is canceled/cleared by new `ne_play_start`, `ne_play_stop`, auth reset/logout, kill switch, and session replacement.

- [ ] **Step 1: Add failing async tests**

Cover:
- uncached row(s): `ne_queue_add` returns `NE_QUEUE_PENDING`, one URL request is issued with current quality, no queue row appears yet; after URL arrival/ne_play_step, cached/uncached rows insert in order and toast result is delivered by page-facing return/status;
- second call while pending returns `NE_QUEUE_BUSY`, sends no second URL request;
- invalid/trial/missing URL, URL API error, Wi-Fi loss, kill switch, queue replaced by `ne_play_start`, `ne_play_stop`, auth/logout, Radio start before result: discard result, no queue change, clear pending, toast mapped existing key (`Try Again`, `Connect to Wi-Fi first`/`No Wi-Fi`, etc.);
- mixed cached/uncached rows: cached row data comes from cache; all rows inserted together only after URL success and order preserved;
- timeout/result from stale generation ignored.

- [ ] **Step 2: Run failing test**

Run: `make test TEST=netease/upnext_tests,netease/queue_tests,netease/lifecycle_tests LLVM_BIN=/usr/bin LLD_BIN=/usr/bin`
Expected: FAIL on uncached pending behavior.

- [ ] **Step 3: Implement pending URL resolution**

- Add `ne.qpend` struct/state; clear it in `clear_session_locked`/`ne_play_stop`/auth reset/destroy and when `ne_play_start_inner` replaces session; drop or ignore its API gen (`ne_api_drop(NE_KIND_URLS, gen)` where appropriate).
- In `ne_queue_add`, if any row lacks cached entry, require Wi-Fi/guard rules, allocate/copy row metadata (`NE_QUEUE_MAX` bounded), issue one `ne_api_urls` request for the uncached song ids in current quality order, store `await_gen`/row list, return `NE_QUEUE_PENDING`; if request enqueue fails clear state and return mapped error.
- In `process_urls_result`, branch for `qpend.await_gen` before prep/refresh branches: validate result count/URLs/trial; check state still valid (no replacement/stop/Radio/kill switch), build slots/records for all rows (cached from cache, uncached from URL answer), insert via `pod_queue_insert` (after position/tail), rollback on insert failure, clear qpend, update timer. On failure clear qpend and surface mapped refusal/toast to page via a small pending-result accessor (e.g. `int ne_queue_take_result(void)` returning 0/UPNEXT_* and desired `after`), consumed by page timer; do not toast from worker/other thread.

- [ ] **Step 4: Run passing test**

Run: `make test TEST=netease/upnext_tests,netease/queue_tests,netease/lifecycle_tests,netease/isolation_tests LLVM_BIN=/usr/bin LLD_BIN=/usr/bin`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add patch/neplay.c patch/neplay.h test/pod/netease.py
git commit -m "feat(netease): resolve URLs for queued NetEase rows"
```

---

### Task 3: Row menu integration, preview, docs, and verification

**Files:**
- Modify: `patch/nepage.c` (row sheet/menu actions), `tools/preview/preview_netease.py`, `docs/modules/netease.md`, `docs/guide.md`
- Tests: `test/pod/netease.py` (`upnext_tests`, `favorites_queue_tests`, `review_fix_tests`, `isolation_tests`), `docs`

**Interfaces:**
- Consumes `ne_queue_refusal`/`ne_queue_add` and existing `rowmenu_open_rows` 6-row layout/group markers and `rowmenu_upnext_toast`-equivalent toast mapping. Produces menu actions in `np_on_rowmenu` (e.g. ids 5 = Play Next, 6 = Play After) with copied `ne_row_t` passed to `ne_queue_add`, plus page-timer handling of pending result.

- [ ] **Step 1: Add failing row-menu tests**

Cover:
- browse song lists, Search Songs and Cached Songs show Play Next / Play After in the row sheet when `ne_queue_refusal()==0`; Downloads, non-song/program rows and refused states hide/omit both; menu grouping/hairlines and 6-row asset layout fit all languages;
- tapping Play Next/Play After closes sheet, calls `ne_queue_add` with after=0/1, updates queue, toasts `Playing Next` / `Added to Queue`; failures map refusal keys; pending async shows no duplicate request and later completes/rolls back; kill switch/Radio/DLNA hide items and reject direct path with existing toast;
- inserted NetEase rows remain recognized in Queue/Now Playing with likes/cover/lyrics behavior unchanged; no local library/history/statistics writes.

- [ ] **Step 2: Run failing test**

Run: `make test TEST=netease/upnext_tests,netease/favorites_queue_tests,netease/review_fix_tests,netease/isolation_tests LLVM_BIN=/usr/bin LLD_BIN=/usr/bin`
Expected: FAIL on missing menu rows/actions.

- [ ] **Step 3: Implement menu/action integration**

- In `np_open_rowmenu`, build the sheet rows dynamically to include Play Next/Play After as a group between Like and Download when the row is a NetEase song on browse/search/cached lists and `ne_queue_refusal()==0`; keep existing download state combos and group separators; keep max 6 rows.
- Add `np_on_rowmenu` handling for both actions: copy the `ne_row_t`, close sheet, call `ne_queue_add(&copy,1,after)`, map return codes to existing toast keys (`UPNEXT_ADDED` Playing Next/Added to Queue, `UPNEXT_STARTED` silent, negative refusals), and on `NE_QUEUE_PENDING` leave completion toast to page timer via `ne_queue_take_result()`; ensure only logged/valid song rows and no stale index; reset pending UI state on destroy/logout.
- Update preview sheet panel and docs (`docs/modules/netease.md` Row menu/Playback/Limits, `docs/guide.md` NetEase section) while keeping module doc ≤ 40,000 bytes.

- [ ] **Step 4: Run passing test**

Run: `make test TEST=netease/upnext_tests,netease/favorites_queue_tests,netease/review_fix_tests,netease/isolation_tests,netease/queue_tests,docs LLVM_BIN=/usr/bin LLD_BIN=/usr/bin`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add patch/nepage.c tools/preview/preview_netease.py docs/modules/netease.md docs/guide.md test/pod/netease.py
git commit -m "feat(netease): add Play Next and Play After row actions"
```

- [ ] **Step 6: Full branch verification**

Run: `make dev LLVM_BIN=/usr/bin LLD_BIN=/usr/bin`
Expected: full suite passes and verified dev package is produced. Fix failures with targeted sections and one final `make dev`.
