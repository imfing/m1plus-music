# NetEase List Cache Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Cache every API-backed NetEase list on the SD card and serve it stale-while-revalidate: offline shows cache; online shows cache immediately, refreshes in the background, keeps cache on equal results, and replaces/refreshes cache on differences.

**Architecture:** Add `patch/nelist.c/.h` for bounded atomic text list-cache files (`/mnt/mmc/.m1plus/ne-lists/<hash>.lst`, owner file, LRU trim) and cache lifecycle/account APIs. Integrate in `patch/nepage.c` with cache keys per page kind/scope/id/filters/account and a background-refresh state path that compares first-page results against cached first page/metadata; hook owner persistence/clearing in `patch/neapi.c`.

**Tech Stack:** C fixed-address MIPS payload, `m1_card_write`/`m1_read_file`, existing `ne_row_t`/`nepage.c` frame stack, Unicorn tests (`test/pod/netease.py`), Python build/test registries (`tools/pod.py`), `uv run --locked python -I`.

**Spec:** `docs/superpowers/specs/2026-12-24-netease-list-cache-design.md`

## Global Constraints

- Never edit or stage `AGENTS.md`; do not edit `VERSION`, `test/golden.sha256`, `docs/history.md`; never run `ruff format`.
- Pass `LLVM_BIN=/usr/bin LLD_BIN=/usr/bin` to make/build commands; run `make LLVM_BIN=/usr/bin format` after C edits.
- Keep `docs/modules/netease.md` ≤ 40,000 bytes (currently 39,998) and release rootfs ≤ stock 55,885,824 bytes.
- Keep NetEase guard/kill-switch, API endpoints/forms, playback/cache/cover/settings behavior; no Bluetooth/`hciplayer` changes.
- Cache dir `NE_LIST_DIR CARD_DIR "/ne-lists"`; files `<fnv1a32(key)>.lst`; max file 1 MiB, max 256 `.lst` entries, max total 16 MiB; no-cache/offline states preserve existing UI error/loading behavior.
- Account keys include uid for account scopes; owner uid persisted and used offline; logout/account change clears old list cache.

## Review Focus

1. Online cache hit displays cached rows immediately with no Loading/spinner overlay; equal background result preserves rows/scroll and does not rewrite cache; different result replaces rows, resets paging metadata, and updates cache; refresh failure/offline keeps cache quietly.
2. While a cached list is stale/refreshing/offline, pagination is suppressed (no row-slot race, no offline footer error); equal refresh resumes cached multi-page paging; page append saves full accumulated cache; malformed/missing cache behaves as miss.
3. Cache serialization preserves UTF-8 and safely sanitizes tabs/newlines/control chars; rejects corrupt/oversized/key-mismatched files; writes atomically; LRU trim enforces file/count/total limits and cleans temp files; no-card paths safe.
4. Account isolation/owner: different uids never collide; account success persists owner even for existing sessions; offline startup reads owner for account keys; owner change/logout clears old cache from API paths and UI fallback.
5. Every API list view gets a distinct stable key covering kind/scope/id/artist filters/account and the correct cache path; static/root/Cached Songs and non-cache features are unchanged; existing list tests updated for cache-first UI/loading changes.

---

### Task 1: `nelist` list-cache storage module and tests

**Files:**
- Create: `patch/nelist.h`, `patch/nelist.c`
- Modify: `tools/pod.py` (`SOURCES` add `nelist.c`; `NE_KEEP` export new public symbols used by tests), `test/pod/netease.py` (new `list_cache_tests` section + register in `SECTIONS`)

**Interfaces:**
- `#define NE_LIST_DIR CARD_DIR "/ne-lists"`, `NE_LIST_FILE_MAX (1u << 20)`, `NE_LIST_MAX_ENTRIES 256`, `NE_LIST_MAX_TOTAL (16u << 20)`.
- `typedef struct { ne_rows_t rows; int more, offset, truncated, first_n, first_more; } ne_list_cache_t;`
- `int ne_list_load(const char *key, ne_list_cache_t *out);` → 1 valid cache loaded (even empty rows), 0 miss/corrupt/invalid; zero `out` on miss; corrupt file unlinked; verifies card mounted, key printable ASCII (no tab/newline/control, nonempty, bounded) and header key exact.
- `int ne_list_save(const char *key, const ne_list_cache_t *in);` → 0 success, -1 invalid/no card/over file cap/write fail; atomic via `m1_card_write(NE_LIST_DIR, path,...)`; path `NE_LIST_DIR "/%08x.lst"`; saves even empty rows; metadata bounds checked.
- `void ne_list_free(ne_list_cache_t *c);`
- `int ne_list_owner_get(char *uid, unsigned cap);` → 1 nonempty persisted uid read from `NE_LIST_DIR "/owner"` (validated), 0 absent/invalid/no card.
- `int ne_list_owner_set(const char *uid);` → if existing valid owner differs, call `ne_list_clear()` first; write new owner atomically; 0 success, -1 invalid/no card/write fail. Same uid no rewrite needed.
- `void ne_list_clear(void);` → remove all files in `NE_LIST_DIR` (list files, owner, temp) when mounted; no-op otherwise.

**Serialization format (pinned):**
- First line: `M1NL1\t<first_n>\t<first_more>\t<more>\t<offset>\t<truncated>\t<row_count>\t<key>\n`
- Row lines: `<kind>\t<flags>\t<duration_ms>\t<id>\t<title>\t<sub>\t<album>\t<art>\n`
- Save sanitizes bytes `<0x20`, `0x7f`, `\t`, `\r`, `\n` in string fields to space (preserve UTF-8 bytes ≥0x80); fields bounded by `NE_ID`/`NE_TITLE`/`NE_SUB`/`NE_ART`; load rejects out-of-range kind/flags/duration/metadata, overlong fields, wrong row count/magic/key, and files > `NE_LIST_FILE_MAX`.
- Trim scan after save: ignore `owner`; remove `*.lst.tmp`; count `.lst` files and total sizes; if >256 entries or >16 MiB delete oldest by mtime until under limits (follow `nelyric.c` trim style with `readdir` `e + 11`).

- [ ] **Step 1: Write failing list-cache tests**

In `test/pod/netease.py` add `list_cache_tests` (register in `SECTIONS`):
- Round-trip save/load for nonempty rows with UTF-8 titles/artists/albums/art (safe control/tab/newline sanitization), flags/kinds/durations, pagination metadata (`first_n`, `first_more=-1/0/1`, `more`, `offset`, `truncated`), and empty rows list; exact loaded rows/metadata.
- Key separation: two keys produce distinct files; key mismatch in header rejected; malformed magic/fields/too-large/overlong/bad counts rejected and corrupt file removed; non-printable key rejected; save file cap rejection (`>NE_LIST_FILE_MAX` or invalid input) leaves no partial file.
- No-card (`card_mounted=False`) load/save/owner/clear are safe/fail as specified; `ne_list_free` releases rows.
- Owner persistence get/set round-trip; changing owner clears old `.lst` files/owner then writes new; invalid/same owner behavior.
- Trim: create >256 `.lst` files / >16 MiB total with mtime values, save one and assert oldest evicted until limits, `owner` kept, `.lst.tmp` removed, referenced/newest kept.
- `ne_list_clear` removes files/owner/temp; card unmounted no-op.

Use existing `Machine` card mocks (`_ne_cache_m`/`Machine`, `m.fs`, `m.present`, `os`/stat mock patterns from `lyric_tests`/`cache_tests`). Add public symbols to `NE_KEEP`.

Run focused RED:
`make LLVM_BIN=/usr/bin LLD_BIN=/usr/bin test TEST=netease/list_cache_tests`
Expected: fail for missing symbols/files.

- [ ] **Step 2: Implement `nelist`**

Create `patch/nelist.h/.c` per interfaces/format above. Use `fnv.h` `m1_fnv`, `covercache.h` `CARD_DIR/m1_card_mounted`, `common.h` read/write helpers, `neparse.h` rows/constants; follow existing bounded code style, no UI/stock calls except card/file helpers. Add `nelist.c` to `tools/pod.py` `SOURCES` in a sensible order before modules using it; add functions to `NE_KEEP`.

- [ ] **Step 3: Verify focused GREEN and format**

Run:
`make LLVM_BIN=/usr/bin format`
`make LLVM_BIN=/usr/bin LLD_BIN=/usr/bin test TEST=netease/list_cache_tests`
Expected: PASS.

- [ ] **Step 4: Commit Task 1**

Stage explicit files (`patch/nelist.h`, `patch/nelist.c`, `tools/pod.py`, `test/pod/netease.py`) and commit:
`feat: add NetEase list cache storage`

---

### Task 2: Page cache integration, refresh/paging state and account hooks

**Files:**
- Modify: `patch/nepage.c`, `patch/neapi.c`, `test/pod/netease.py`
- Test: `test/pod/netease.py` (`ui_tests`, `charts_tests`, `artist_ui_tests`, `cache_tests`, new list cache UI tests as needed)

**Interfaces:**
- `nepage.c` includes `nelist.h`; add `np` state: background refresh flag, `cache_stale`, `cache_first_n`, `cache_first_more` (plus any needed cache-allowed flag) distinguishing normal loading from cached-first refresh.
- Key helper in `nepage.c`: stable printable string combining page kind, `np_scope_for(kind)`, frame id (if any), `uid` for account kinds, and artist `area/type/initial`. Account kinds: `NP_REC_PLAYLISTS`, `NP_REC_DAILY`, `NP_POD_SUB`, `NP_MY_RECENT`, `NP_MY_CREATED`, `NP_MY_SUBSCRIBED`, `NP_MY_ALBUMS`; public kinds omit uid. If account kind has no uid (memory/owner), disable cache read/write for that load (miss).
- On `nemusic_open` when logged, load persisted owner into `np.uid` if memory uid empty; `np_handle_account` on success calls `ne_list_owner_set(r->uid)` and keeps uid updated. In `neapi.c`, `ne_run_account` (both ACCOUNT and ACCOUNT_LOGIN) and `ne_run_import` on successful uid call `ne_list_owner_set(res->uid)`; `ne_run_logout` success calls `ne_list_clear()`. Include `nelist.h`.
- `np_load` for API list frames (all `scope != 0`/NP_ARTISTS kinds except static/local):
  - Try `ne_list_load(key, &lc)`. On hit: take `lc.rows` into `np.rows`, set `page_more/offset/truncated` from lc, `cache_first_n/first_more`, `cache_stale=1`, `loading=0`, `error_key=0`; render immediately.
  - Queue API request (artists route passes filters; rows route passes scope/id). If queued: with cache hit set `refreshing=1` and keep `loading=0`; without cache keep existing `loading=1`; waiting/regen as now. If queue returns non-NE_OK (guard/error): with cache hit keep cache quietly (no error, `refreshing=0`, `cache_stale=1`); without cache keep existing error path.
  - On cache miss always use existing loading/error/paging behavior.
- `np_handle_rows`:
  - Paging append path (`page_loading_more`) unchanged plus after successful append save full current cache (rows, page state, preserved `first_n/first_more`); failures keep existing footer/row behavior and do not erase cache.
  - Background refresh path (`refreshing`): clear waiting/refresh flags. On `r->code != NE_OK`: keep cached rows/page state and scroll, `cache_stale=1`, no error/empty status. On success: apply `np_filter_rows` to fresh result, compute fresh `more/next/truncated`; compare fresh rows (`n == cache_first_n`, each row fields equal) and `more == cache_first_more` against cached first page. If equal: free fresh, keep cached rows/page state/scroll, do not save cache, set `cache_stale=0`. If different: replace rows with fresh filtered page, reset paging to fresh `more/offset/truncated`, set `cache_first_n/first_more` from fresh, save cache, set `cache_stale=0`, update layout/status/title/dirty (preserve scroll clamped by existing layout logic).
  - Normal initial load: existing behavior, then set `cache_first_n=rows.n`, `cache_first_more=more`, `cache_stale=0`, and save cache on success (`r->code==NE_OK`) including empty results. Error path unchanged for cache miss.
- `np_request_more`: return 0 (suppress paging) whenever `cache_stale || refreshing`; ensure offline/stale cached list does not queue paging or show footer errors. Once refresh equal/different sets `cache_stale=0`, paging resumes from appropriate state.
- Existing generation/Back/close/row filter/paging rules must remain; cache load/save uses current frame key; old results dropped on navigation/filter changes as before.

- [ ] **Step 1: Write failing integration tests**

Extend `test/pod/netease.py`:
- Online miss→response saves cache file; reopen page shows cached rows immediately without Loading/spinner and sends background request; equal response keeps rows and scroll, leaves cache bytes unchanged, no cache rewrite; different response replaces rows and cache content (including filtered pages/artist filters/My created vs subscribed/chart main vs other).
- Offline (guard/Wi-Fi or request error) with cache: rows display, no Loading or error status; no paging request/footer while stale; without cache existing error/empty behavior remains.
- Paged cached list: load two pages online → cache has accumulated rows/first_n/first_more/offset/more; reopen offline shows both pages; online equal first-page response preserves both cached pages and allows paging from cached offset; different first page replaces with fresh page and resets paging/cache.
- Paging append updates cache; failed append preserves cached rows and existing footer retry; stale refresh blocks concurrent page requests.
- Account owner: account success (including existing session/import path) writes owner; offline startup with owner loads account-scoped cache; different uid does not hit old cache; logout/clear removes cache+owner (API path even with no browse window open as possible in harness); owner change clears old list files.
- Corrupt/missing cache = miss/current behavior; existing static/Cached Songs/local behavior unchanged.
- Update existing NetEase UI tests whose assumptions change because a previously loaded list now reopens cache-first (no Loading/spinner on Back/reload; rows may appear before worker response; adjust where appropriate without weakening assertions).

Run focused RED:
`make LLVM_BIN=/usr/bin LLD_BIN=/usr/bin test TEST=netease/list_cache_tests,netease/ui_tests,netease/artist_ui_tests,netease/cache_tests`
Expected: fail for missing cache behavior/hooks before implementation.

- [ ] **Step 2: Implement integration hooks and page state machine**

Implement `nepage.c` cache key/load/save/refresh compare/paging suppression/owner/account handling and `neapi.c` owner/logout hooks as specified. Keep final cache writes atomic via `nelist`; ignore cache failures without breaking online lists.

- [ ] **Step 3: Format and verify focused/full NetEase tests**

Run `make LLVM_BIN=/usr/bin format`; focused tests above; then:
`make LLVM_BIN=/usr/bin LLD_BIN=/usr/bin test TEST=netease`
Expected: all pass, existing behavior changes covered.

- [ ] **Step 4: Commit Task 2**

Stage explicit files (`patch/nepage.c`, `patch/neapi.c`, `test/pod/netease.py`, plus `tools/pod.py` only if needed) and commit:
`feat: serve cached NetEase lists while refreshing`

---

### Task 3: Documentation, release rootfs and full verification

**Files:**
- Modify: `docs/modules/netease.md`; update `docs/guide.md` only if relevant; commit new spec/plan if still untracked.

- [ ] **Step 1: Update docs within byte budget**

Add a Lists cache section to `docs/modules/netease.md` covering directory/file format and bounds, key/account owner + logout clearing, cache-first offline/online stale-while-revalidate, equal/different refresh behavior, paging suppression/accumulated pages, corrupt/miss behavior; update Sources/Limits/Known gaps. Condense existing prose aggressively to keep ≤40,000 bytes (currently 39,998).

Run `make LLVM_BIN=/usr/bin LLD_BIN=/usr/bin test TEST=docs,assets,tools` (only two known baseline docs failures allowed).

- [ ] **Step 2: Full verification and release build**

Run `make LLVM_BIN=/usr/bin format`; focused `TEST=netease,settings/layout_tests,menu/settings_tests,i18n,assets`; wait for no `tools/check.py --dev`, then full `make LLVM_BIN=/usr/bin LLD_BIN=/usr/bin dev` (only five known baseline failures acceptable, 0 crashes). Run `env LLVM_BIN=/usr/bin LLD_BIN=/usr/bin uv run --locked python -I tools/build.py`; verify `out/M1Plus-V2.1-1.13.0-release-update.bin` with `tools/fwtool.py verify`; record rootfs ≤ stock and SHA-256. If rootfs exceeds stock, losslessly pack additional mod-owned PNGs via `png_pack`/`PACKED`; do not remove features.

- [ ] **Step 3: Commit docs and remaining explicit files**

Stage explicit changed paths (`docs/modules/netease.md`, new spec/plan, any remaining test/doc/tool path; never stage `AGENTS.md`, never `git add -A`) and commit:
`docs: document NetEase list cache`
Confirm `git status --short` leaves only pre-existing `AGENTS.md` modification.
