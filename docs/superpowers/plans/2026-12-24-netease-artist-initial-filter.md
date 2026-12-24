# NetEase Artist Initial Filter Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add the NetEase-style `Popular` + `A–Z` + `#` initial filter under the artist area/type filters, with width-dependent wrapping and full API/playback integration.

**Architecture:** Extend the existing `m1plus_nemusic` artist page in `patch/nepage.c` with a measured, dynamically wrapped third chip group; extend `ne_api_artists` in `patch/neapi.c` with an `initial` argument validated to `-1`, `0`, or ASCII `65..90`. Reuse existing parser rows, cover cache, paging, generation cancellation, and `Popular` translations.

**Tech Stack:** C fixed-address MIPS payload, Python 3.15 registries/tests/previews, Unicorn harness, PIL previews, `png_pack`, `uv run --locked python -I`.

**Spec:** `docs/superpowers/specs/2026-12-24-netease-artist-initial-filter-design.md`

## Global Constraints

- Never edit or stage `AGENTS.md`; do not edit `VERSION`, `test/golden.sha256`, or `docs/history.md`; never run `ruff format`.
- Pass `LLVM_BIN=/usr/bin LLD_BIN=/usr/bin` to make/build commands; after C edits run `make LLVM_BIN=/usr/bin format`.
- Keep `docs/modules/netease.md` ≤ 40,000 bytes and release rootfs ≤ stock 55,885,824 bytes; pack mod PNGs losslessly only if needed, preserving pixels.
- Keep NetEase guard/kill-switch, existing playback/cache/settings semantics, and no Bluetooth/`hciplayer` changes.
- Keep all existing 13-language UI coverage; `Popular` already exists in all 13 tables, so do not add duplicate translation keys.
- Filters are one logical third group (`initial`): default `-1` (`Popular`), `65..90` (`A..Z`), `0` (`#`); no separate “All” option.

## Review Focus

1. Long `Popular` translations and 28 chips must wrap within 320 px without clipping, overlap, or dropping an option.
2. Taps on wrapped third-row chips must hit exactly the painted chip and never activate an artist row underneath.
3. Changing `initial` resets offset 0 and discards stale in-flight pages; paging and Back must keep the selected `initial`.
4. Invalid `initial` values must be refused before queueing and exact form order/values (`type`, `area`, `initial`, `limit`, `offset`) must reach the API.
5. Dynamic filter height must adjust the list top/content height/scroll restoration across locale widths and screen layouts.

---

### Task 1: Add validated `initial` parameter to the artist API

**Files:**
- Modify: `patch/neapi.h`, `patch/neapi.c`, `patch/nepage.c` (existing calls only), `test/pod/netease.py` (`artist_tests`)
- Test: `test/pod/netease.py`

**Interfaces:**
- Produces: `int ne_api_artists(int area, int type, int initial, int offset, unsigned gen);`
- Produces: `ne_job_t.initial` (`int`), `ne_artist_initial_ok(int initial)` → true only for `-1`, `0`, or `65..90`.
- Consumes: existing `NE_SCOPE_ARTISTS` request/parser path and `ne_rows_page_limit` (30).
- `nepage.c` temporarily passes literal `-1` for `initial`; Task 2 replaces it with frame state.

- [ ] **Step 1: Update API tests first**

In `test/pod/netease.py` `artist_tests`, update the existing `ne_api_artists` calls to the five-argument signature and assert:
- `run_job(mm, PSYMS['ne_api_artists'], 7, 1, 65, 0, 9)` sends body
  `b'type=1&area=7&initial=65&limit=30&offset=0'` and form list
  `[('type','1'),('area','7'),('initial','65'),('limit','30'),('offset','0')]`.
- Variants cover `initial=-1` (default hot), `initial=65` (A), `initial=90` (Z), `initial=0` (#), paged offsets, and expected `next_offset`.
- Invalid calls (`initial=-2`, `1`, `64`, `91`, `256`, plus existing invalid area/type/offset) return `NE_ERR`, queue nothing, and the guard path (`wifi=-1`) returns `NE_NOWIFI` with `initial=-1`.
- Existing UI tests that rely on the default form still expect `initial=-1`; update any direct symbol calls for the new arity.

Run focused:
`make LLVM_BIN=/usr/bin LLD_BIN=/usr/bin test TEST=netease/artist_tests,netease/api_tests`
Expected: fail on the signature/initial assertions before implementation.

- [ ] **Step 2: Implement the API parameter**

- Add `int initial;` next to `area`/`type` in `ne_job_t`; default `j.initial = -1` in `ne_api_rows` and all other job setup where needed (at least `ne_api_artists`).
- Add `static int ne_artist_initial_ok(int initial)` accepting only `initial == -1 || initial == 0 || (initial >= 65 && initial <= 90)`.
- In `NE_SCOPE_ARTISTS`, validate `initial` with `ne_artist_initial_ok` and format:
  `type=%d&area=%d&initial=%d&limit=%d&offset=%d` in that exact order.
- Change `ne_api_artists` to `(area, type, initial, offset, gen)`, validate `initial` with the same helper, assign `j.initial`, and preserve existing `area`/`type`/offset validation and guard `ne_enqueue(&j, 1)`.
- Update `patch/neapi.h` prototype and the two existing `nepage.c` calls (`np_load` in `NP_ARTISTS` and `np_request_more`) to pass `-1`.

- [ ] **Step 3: Verify focused tests**

Run:
`make LLVM_BIN=/usr/bin format`
`make LLVM_BIN=/usr/bin LLD_BIN=/usr/bin test TEST=netease/artist_tests,netease/api_tests`
Expected: PASS with all new invalid/valid `initial` cases.

- [ ] **Step 4: Commit Task 1**

Stage explicit files (`patch/neapi.h`, `patch/neapi.c`, `patch/nepage.c`, `test/pod/netease.py`) and commit:
`feat: pass initial filter to NetEase artist API`

---

### Task 2: Add wrapped Popular/A–Z/# filter group and dynamic artist layout

**Files:**
- Modify: `patch/nepage.c`, `test/pod/netease.py`, `test/pod/i18n.py`
- Test: `test/pod/netease.py` (`artist_ui_tests`), `test/pod/i18n.py`

**Interfaces:**
- Consumes: `ne_api_artists(f->area, f->type, f->initial, offset, gen)` from Task 1.
- Adds `int initial;` to `np_frame_t`, defaulted to `-1` by `np_push` and reset paths.
- Filter dimensions: field `0=area`, `1=type`, `2=initial`; `np_filter_pick` handles all three.
- Initial option values in order: `{-1, 65, 66, ..., 90, 0}`; labels: `TR("Popular")`, `"A".."Z"`, `"#"` (28 chips).
- `np_filter_at`/`np_filter_value` encode chip row with stride `32` (`1 + row * 32 + i`) so all 28 initial chips are distinct.
- Dynamic geometry: chips are 26 px high, 28 px row pitch, 2 px gap, measured with the existing 12 px hidden `label_chip_on`/`label_badge` style and `m1_text_wn`, width = measured text width + 12 px horizontal padding, left x 5, right limit 315, wrapping to additional lines; a chip wider than the row is capped to 310 px and never dropped.
- `np_rows_top(NP_ARTISTS)` uses the computed dynamic top: `NP_ART_BAR_Y + (2 + art_initial_rows) * NP_ART_BAR_PITCH + 2`.

- [ ] **Step 1: Write failing UI/i18n tests**

In `test/pod/netease.py` `artist_ui_tests`:
- Extend the chip helper so row 2 means y ≥ 110 (row 0 area y 54..80, row 1 type y 82..108), and assert default `Popular` is selected while `All` is selected in rows 0 and 1.
- Assert all 28 labels (`Popular`, `A`–`Z`, `#`) paint, each chip’s painted x/y/w/h fits within `[5, 315]` and the 320 px width, no chips overlap, and at least one letter wraps to a second y line (for English at 8 px/char or measured harness width, the 28 chips cannot fit in one 310 px line).
- Assert row 2 can use multiple lines and the first artist row/title starts below the last filter line; scroll/content height uses that dynamic top.
- Tap `C` (or `A`) on row 2 and assert request form `initial='67'` (respectively `65`), `offset='0'`, existing area/type preserved, list clears and stale queued pages are discarded; tap `#` → `initial='0'`; tap `Popular` → `initial='-1'`; tapping already selected does nothing.
- With a selected letter, scroll near bottom and assert the next page request carries the same `initial`; change area/type and assert `initial` stays; Back restores the selected initial chip and saved scroll; logout resets the frame as before.
- Keep the existing assertion that painting chips uses `label_chip_on`/`label_badge` with no `widget_set_style`/`value_set_uint32` calls during paint.

In `test/pod/i18n.py`, extend the NetEase artist filter checks:
- All 13 `Popular` translations exist and `width(tr_text(loc, 'Popular'), 12) + 12 <= 310` (reachable in one row with padding).
- Simulate packing the 28 labels using `width(label, 12) + 12`, 2 px gaps, left 5/right 315, for all 13 locales; assert no label is wider than the 310 px cap and every row stays within bounds.

Run focused:
`make LLVM_BIN=/usr/bin LLD_BIN=/usr/bin test TEST=netease/artist_ui_tests,netease/ui_tests,netease/charts_tests,netease/cache_tests,i18n`
Expected: fail on missing row-2 labels/requests and missing layout behavior.

- [ ] **Step 2: Implement dynamic third filter row**

In `patch/nepage.c`:
- Add constants/arrays for initial values/keys and dynamic geometry; keep the first two rows’ existing geometry.
- Compute the 28 initial chip positions/sizes from measured localized labels with `m1_text_wn` using an available hidden 12 px style (`np.st_chip_on`, fallback `np.st_badge`); wrap by row at right limit 315 and derive `np_init_rows`/dynamic top. Make sure geometry is computed before layout, paint, hit testing, and scroll calculations, and remains in sync when paintings/taps run.
- Extend `np_filter_rect`, `np_filter_at`, `np_filter_value`, and `np_paint_filter_row` for three rows; paint all wrapped initial rows with selected `label_chip_on` white pill and unselected `label_badge` grey text, without style mutation during paint.
- Extend `np_filter_pick` to update `f->initial`; update `np_load` and `np_request_more` to pass `f->initial`; add `f->initial = -1` in `np_push` and root/state reset paths.
- Replace the `NP_ART_TOP` constant use for `np_rows_top(NP_ARTISTS)` with the dynamic computed top so row painting, `np_row_at`, content height, footer/error position, paging trigger, and Back scroll restoration all agree.
- Keep the existing non-sticky filter behavior and existing loading/error/paging behavior.

- [ ] **Step 3: Verify focused tests and format**

Run:
`make LLVM_BIN=/usr/bin format`
`make LLVM_BIN=/usr/bin LLD_BIN=/usr/bin test TEST=netease,i18n`
Expected: all focused sections pass, including new wrapped filter/tap/paging/Back tests.

- [ ] **Step 4: Commit Task 2**

Stage explicit files (`patch/nepage.c`, `test/pod/netease.py`, `test/pod/i18n.py`) and commit:
`feat: add wrapped artist initial filter row`

---

### Task 3: Update previews, docs and release rootfs budget

**Files:**
- Modify: `tools/preview/preview_netease.py`, `docs/modules/netease.md`, `docs/guide.md`; if release rootfs exceeds stock, modify `tools/mod_icons.py` and selected `assets/icons/png/*.png` losslessly.
- Test: preview script import/run, docs tests, assets tests, release build check.

- [ ] **Step 1: Update preview mockups**

In `tools/preview/preview_netease.py`, add the third wrapped filter group to the artists and filtered variants:
- Use `Popular` (localized via existing `tr`) plus `A`–`Z` and `#`.
- Measure text at 12 px with the shared preview font and wrap using the same width/gap/left/right rules as the payload; selected `Popular`/letter pill matches the existing preview chip styling.
- Move the sample artist rows below the computed filter height and include a long-translation check if practical.
- Run `uv run --locked python -I -m py_compile tools/preview/preview_netease.py` and invoke the preview script against `work/mod-release` into a temp directory to verify all panels render.

- [ ] **Step 2: Update docs within byte budget**

- Update `docs/modules/netease.md` API table for `/api/v1/artist/list` to show `initial=<initial>` with values `-1` Popular, `65..90` A–Z, `0` #, and update artist browsing text for the wrapped third row, dynamic filter height, and preserved initial filter on paging/Back. Condense redundant existing prose so the file stays ≤ 40,000 bytes (previous size 39,877).
- Update `docs/guide.md` artist entry description to mention Popular/A–Z/# selection.
- Do not edit `docs/modules/settings.md`; do not edit `VERSION`, `test/golden.sha256`, or `docs/history.md`.

- [ ] **Step 3: Check rootfs cap and pack only if needed**

Run release check/build with:
`env LLVM_BIN=/usr/bin LLD_BIN=/usr/bin uv run --locked python -I tools/build.py`
and inspect the emitted rootfs squashfs size against stock 55,885,824 bytes. If it exceeds stock, repack additional mod-owned PNGs with existing `png_pack`/`mod_icons.py` `PACKED` mechanism, verify decoded RGBA pixels are identical, and rebuild until ≤ stock. Do not remove assets/features.

- [ ] **Step 4: Run focused checks and commit**

Run:
`make LLVM_BIN=/usr/bin LLD_BIN=/usr/bin test TEST=docs,assets,tools`
(Accepted known baseline docs failures: `docs/recipes.md: commit 2ef3283a exists` and the pre-existing 63,447-byte NetEase spec; no new failures.)
Commit explicit changed paths:
`docs: document and preview NetEase artist initial filter`

---

### Task 4: Full verification, release verification and final commit

**Files:**
- Verify all changed files; commit only the spec/plan if still untracked and explicit implementation files not yet committed.

- [ ] **Step 1: Format and focused tests**

Run:
`make LLVM_BIN=/usr/bin format`
`make LLVM_BIN=/usr/bin LLD_BIN=/usr/bin test TEST=netease,settings/layout_tests,menu/settings_tests,i18n,assets`
Expected: all focused sections pass.

- [ ] **Step 2: Full development build/test**

Ensure no `tools/check.py --dev` is running, then run:
`make LLVM_BIN=/usr/bin LLD_BIN=/usr/bin dev`
Expected: only the five known baseline failures (`docs`, `webapi`, `bootlogo`, `navbars`, `cardrun`), 0 crashes; no new failures.

- [ ] **Step 3: Release build and verify**

Run:
`env LLVM_BIN=/usr/bin LLD_BIN=/usr/bin uv run --locked python -I tools/build.py`
`uv run --locked python -I tools/fwtool.py verify out/M1Plus-V2.1-1.13.0-release-update.bin`
Record rootfs size ≤ 55,885,824, package size and SHA-256.

- [ ] **Step 4: Commit remaining explicit paths**

Stage the new spec/plan and any remaining changed files explicitly (never `git add -A`, never stage `AGENTS.md`), commit:
`feat: add NetEase artist initial filter`
Confirm `git status --short` leaves only the pre-existing `AGENTS.md` modification.
