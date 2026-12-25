# NetEase Add to My Albums Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [x]`) syntax for tracking.

**Goal:** Add an "Add to My Albums" popup action on NetEase album pages reached outside My Music → Albums, subscribing the album and refreshing the My Music → Albums list.

**Architecture:** Extend the existing `neapi` async worker with a `NE_KIND_ALBUM_SUB` job posting `id` and `t=1` to `/api/album/sub`. In `nepage`, record whether an `NP_ALBUM_TRACKS` frame came from `NP_MY_ALBUMS`, add a popup row only for other album pages, consume the result on the page timer, toast success/failure, and remove the cached My Music → Albums list key via a targeted `ne_list_remove` helper.

**Tech Stack:** C payload (MIPS), `uv run python -I tools/check.py`, Unicorn harness tests (`test/pod/netease.py`).

**Spec:** Approved short design in conversation on 2026-12-25 (popup row only outside My Music; `/api/album/sub`; targeted list-cache invalidation).

## Global Constraints

- Keep existing NetEase isolation: no local library/history/scrobble writes.
- Never widen paint scope or main-loop scope; keep crash guard and `ne_music_off` kill switch.
- `docs/modules/netease.md` and `docs/modules/settings.md` stay <= 40,000 bytes.
- All new translations need all 13 languages in `tools/pod_i18n.py`.
- Do not stage `AGENTS.md`; do not touch release goldens/history/VERSION for this feature.

## Review Focus

- Non-My-Music album page popup row visibility vs My Music album page (must be hidden there).
- Subscribe job failure/guard errors produce a toast and leave the page usable.
- Adding an album invalidates only the My Music → Albums cached list, not all lists.
- Pending subscribe ignores duplicate taps without wedging the popup.
- Album page opened from future non-My-Music sources defaults to showing the action.

---

### Task 1: Album subscribe API worker

**Files:**
- Modify: `patch/neapi.h`, `patch/neapi.c`, `tools/pod.py`
- Test: `test/pod/netease.py` (`album_add_tests` API assertions)

**Interfaces:**
- Produces: `int ne_api_album_sub(const char *id, unsigned gen)` enqueues `NE_KIND_ALBUM_SUB`; worker POSTs `/api/album/sub` form `id=<id>&t=1`, returns `NE_OK` or mapped error.

- [x] **Step 1: Write failing API test** in `album_add_tests`: assert request URL/form/cookie, result kind `14`, generation, invalid-id refusal, and guard refusal.
- [x] **Step 2: Run `make test TEST=netease/album_add_tests`** (fails with missing symbol/kind).
- [x] **Step 3: Implement `NE_KIND_ALBUM_SUB`, `ne_api_album_sub`, `ne_run_album_sub`** using `ne_form_add`, `ne_fetch`, `ne_parse_login_code`/`ne_biz_error`; export symbol in `NE_KEEP`.
- [x] **Step 4: Run `make test TEST=netease/album_add_tests`** and verify API assertions pass.

### Task 2: Targeted My Music Albums list-cache invalidation

**Files:**
- Modify: `patch/nelist.h`, `patch/nelist.c`
- Test: `test/pod/netease.py` (`album_add_tests` UI cache-refresh assertion)

**Interfaces:**
- Produces: `void ne_list_remove(const char *key)` removes `NE_LIST_DIR/<fnv1a32(key)>.lst` while mounted and invalidates the scan count.

- [x] **Step 1: Add failing UI assertion** that My Music → Albums requests `/api/album/sublist` again after add and shows the album.
- [x] **Step 2: Implement `ne_list_remove`** with `list_path`, mount guard, unlink, `nl_cap.valid=0` under `nl_lock`.
- [x] **Step 3: Run `make test TEST=netease/album_add_tests`** after UI wiring in Task 3.

### Task 3: Album page popup action and feedback

**Files:**
- Modify: `patch/nepage.c`, `tools/pod_i18n.py`
- Test: `test/pod/netease.py` (`album_add_tests` UI assertions)

**Interfaces:**
- Consumes: `ne_api_album_sub(id, gen)`, `ne_list_remove(key)`.
- Produces: `np_frame_t.from_my_albums`; `np_is_addable_album_page()`; popup act 5 calls `np_add_album()`; page timer handles `NE_KIND_ALBUM_SUB`.

- [x] **Step 1: Run failing UI test** (`album_add_tests` already asserts popup labels, request, toast, cache refresh, hidden on My Music page, failure toast).
- [x] **Step 2: Add `from_my_albums` flag** when pushing `NP_ALBUM_TRACKS` from `NP_MY_ALBUMS`; default false for other sources.
- [x] **Step 3: Add popup row** `Add to My Albums` with existing icon for logged-in addable album pages, order Account / Refresh Data / Add to My Albums / Settings / Download; keep other popups unchanged.
- [x] **Step 4: Implement pending state/result handling** with generation matching; success removes My Music Albums cache key and toasts `Added to My Albums`; failure toasts `Try Again`; drop pending result on destroy/logout reset.
- [x] **Step 5: Add 13-language `Add to My Albums` / `Added to My Albums` keys** in `tools/pod_i18n.py`.
- [x] **Step 6: Run `make test TEST=netease/album_add_tests,netease/ui_tests,i18n`**.

### Task 4: Docs and full verification

**Files:**
- Modify: `docs/modules/netease.md`, `docs/guide.md`

- [x] **Step 1: Document `/api/album/sub` table row and popup action** within 40,000-byte cap (prune equal bytes).
- [x] **Step 2: Format C** (`make format CLANG_FORMAT=/usr/bin/clang-format`, format untracked headers as needed).
- [x] **Step 3: Run targeted tests** (`netease/album_add_tests,netease/artist_ui_tests,netease/ui_tests,netease/api_tests,docs,i18n`).
- [x] **Step 4: Run full `make dev`** and report the new update.bin.
