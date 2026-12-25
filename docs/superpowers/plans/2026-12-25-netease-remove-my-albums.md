# NetEase Remove from My Albums Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [x]`) syntax for tracking.

**Goal:** Add a confirmed **Remove from My Albums** popup action on NetEase album pages opened from My Music → Albums, unsubscribing the album and refreshing the My Music → Albums list.

**Architecture:** Extend the existing `neapi` worker with `NE_KIND_ALBUM_UNSUB` posting `id=<albumId>` to `/api/album/unsub`. In `nepage`, show the popup row only on `NP_ALBUM_TRACKS` frames with `from_my_albums = 1`, confirm through `pod_confirm`, consume the async result on the page timer, toast success/failure, and reuse `np_invalidate_my_albums` to clear the targeted list cache.

**Tech Stack:** C payload (MIPS), `uv run python -I tools/check.py`, Unicorn harness tests (`test/pod/netease.py`).

**Spec:** `docs/superpowers/specs/2026-12-25-netease-remove-my-albums-design.md`.

## Global Constraints

- Keep existing NetEase isolation: no local library/history/scrobble writes.
- Never widen paint scope or main-loop scope; keep crash guard and `ne_music_off` kill switch.
- `docs/modules/netease.md` and `docs/modules/settings.md` stay <= 40,000 bytes.
- All new translations need all 13 languages in `tools/pod_i18n.py`.
- Do not stage `AGENTS.md`; do not touch release goldens/history/VERSION for this feature.
- Existing `album_add_tests` assertions for the My Music album popup must be updated because Remove now occupies index 2.

## Review Focus

- Confirm dialog Cancel sends no request, keeps the album page, and leaves the My Music Albums cache intact.
- Failed `/api/album/unsub` toasts Try Again and leaves the My Music Albums list cache intact.
- Duplicate taps while an unsubscribe request is pending queue only one job.
- Non-My-Music album pages (artist → Albums) do not show Remove from My Albums.
- Popup with Remove keeps Settings/Download order, including when Download is hidden.

---

### Task 1: Album unsubscribe API worker

**Files:**
- Modify: `patch/neapi.h`, `patch/neapi.c`, `tools/pod.py`
- Test: `test/pod/netease.py` (new `album_remove_tests` section)

**Interfaces:**
- Produces: `NE_KIND_ALBUM_UNSUB` (next enum value after `NE_KIND_ALBUM_SUB`, i.e. 15);
  `int ne_api_album_unsub(const char *id, unsigned gen)` enqueues the job; worker POSTs
  `/api/album/unsub` form `id=<id>`, returns `NE_OK`/mapped error via `ne_parse_login_code`/`ne_biz_error`.

- [x] **Step 1: Add failing API test** in `album_remove_tests` (register in `SECTIONS` and keep in `PY_SECTIONS`/`NE_KEEP`):
  assert `ne_api_album_unsub('77', 3)` returns `NE_OK`, `ne_api_step` returns 1, result kind `15`,
  gen `3`, code `NE_OK`, freed; request URL `https://interface.music.163.com/api/album/unsub`,
  body `b'id=77'`, `form_dict == {'id': '77'}`, login cookie present. Assert invalid ids
  (`''`, `'1/2'`, `'77?x'`, `'x' * 32`) are refused before queueing and Wi-Fi guard returns `NE_NOWIFI`.
- [x] **Step 2: Run `make test TEST=netease/album_remove_tests LLVM_BIN=/usr/bin LLD_BIN=/usr/bin`** and confirm RED with missing symbol/kind.
- [x] **Step 3: Implement `NE_KIND_ALBUM_UNSUB`, `ne_api_album_unsub`, and `ne_run_album_unsub`**
  using `ne_form_add`, `ne_fetch`, `ne_parse_login_code`/`ne_biz_error`; add the kind to the
  execute switch and add `ne_api_album_unsub` to `NE_KEEP` in `tools/pod.py`.
- [x] **Step 4: Format `patch/neapi.c`, `patch/neapi.h` and rerun `make test TEST=netease/album_remove_tests ...`** until API assertions pass.

### Task 2: Confirmed Remove popup action and feedback

**Files:**
- Modify: `patch/nepage.c`, `tools/pod_i18n.py`
- Test: `test/pod/netease.py` (`album_remove_tests` UI assertions; update `album_add_tests` My Music popup labels)

**Interfaces:**
- Consumes: `ne_api_album_unsub(id, gen)`, existing `np_invalidate_my_albums()`.
- Produces: `np_is_my_album_page()` and `np_remove_album()`; page state for pending unsubscribe and generation;
  popup act `6` for Remove from My Albums; result loop on `NE_KIND_ALBUM_UNSUB`.

- [x] **Step 1: Write failing UI assertions** in `album_remove_tests`:
  route returns My Music Album 1 for `/api/album/sublist` while `'5001' in state['subscribed']`, records
  `/api/album/unsub` requests, removes the id on success, and can fail with HTTP 500. Navigate
  My Music → Albums → Album 1; open `...` and expect labels `Account`, `Refresh Data`,
  `Remove from My Albums`, `Settings`, `Download`. With `m.confirm_yes = False`, click `rp_item2`
  and expect no unsubscribe request and still `Song A` on the album page. With `m.confirm_yes = True`,
  reopen and click `rp_item2`; set up pending duplicate tap (reopen menu and click `rp_item2` again
  before stepping) and assert after one `ne_api_step` `state['unsub_reqs'] == [{'id': '5001'}]`.
  `page_tick` then toasts `Removed from My Albums` and stays on the album page. Back to the list
  requests `/api/album/sublist` again and shows `No Results` while the cache is invalidated.
  Failure case: with HTTP 500 and `confirm_yes = True`, toast `Try Again`, keep `Song A`, and returning
  to My Music → Albums does not refetch. Also assert artist album popup label index 2 is
  `Add to My Albums`, not Remove, and update `album_add_tests` lines for My Music album popup to
  expect `Account`, `Refresh Data`, `Remove from My Albums`, `Settings`, `Download`.
- [x] **Step 2: Run `make test TEST=netease/album_remove_tests,netease/album_add_tests LLVM_BIN=/usr/bin LLD_BIN=/usr/bin`** and confirm RED.
- [x] **Step 3: Implement** `np_is_my_album_page()` (logged in, current frame `NP_ALBUM_TRACKS`,
  `from_my_albums`, non-empty id), `np_remove_album()` (`pod_confirm(TR("Remove this album from My Albums?"))`,
  ignore when pending, call `ne_api_album_unsub`, toast `np_err_key(r)` on immediate enqueue/guard failure),
  popup row at index 2 with act `6` only for My Music album pages, and result polling in `neg_tick`
  matching pending gen: on `NE_OK` call `np_invalidate_my_albums()` and toast `Removed from My Albums`,
  else toast `Try Again`; reset/drop pending result in `np_session_reset` and `neg_on_destroy`.
- [x] **Step 4: Add 13-language `Remove from My Albums`, `Removed from My Albums`, and
  `Remove this album from My Albums?` keys** in `tools/pod_i18n.py` (failure reuses `Try Again`).
- [x] **Step 5: Format and run `make test TEST=netease/album_remove_tests,netease/album_add_tests,netease/ui_tests,i18n LLVM_BIN=/usr/bin LLD_BIN=/usr/bin`** until green.

### Task 3: Documentation and full verification

**Files:**
- Modify: `docs/modules/netease.md`, `docs/guide.md`

- [x] **Step 1: Document** the `/api/album/unsub` API table row and Remove from My Albums popup
  behavior/confirmation/cache refresh in `docs/modules/netease.md`; add a brief guide sentence in
  `docs/guide.md`; prune equal bytes so `docs/modules/netease.md` stays <= 40,000.
- [x] **Step 2: Run targeted docs/i18n/NetEase tests** and `make format-check` via
  `make test TEST=docs,i18n,netease/album_remove_tests,netease/album_add_tests,netease/artist_ui_tests,netease/ui_tests LLVM_BIN=/usr/bin LLD_BIN=/usr/bin`.
- [x] **Step 3: Run full `make dev LLVM_BIN=/usr/bin LLD_BIN=/usr/bin`**, verify `update.bin` with
  `uv run python -I tools/fwtool.py verify`, and report the package path, size, and SHA-256.
