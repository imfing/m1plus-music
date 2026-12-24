# NetEase Artist Filter 14 px Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Raise all three NetEase artist filter groups (area, type, initial) from 12 px to 14 px while preserving fit, wrapping, hit-testing, paging and Back behavior.

**Architecture:** Change the existing hidden `label_chip_on` to 14 px, add a hidden 14 px grey `label_chip_off` for unselected filter chips, and generalize `patch/nepage.c`'s measured chip layout so area/type rows also measure at 14 px and stretch to fill 310 px while the initial group keeps compact wrapping. `label_badge` stays 12 px for VIP/TRIAL badges.

**Tech Stack:** C payload patch (`patch/nepage.c`), AWTK asset definitions (`tools/pod_ui.py`), Unicorn tests (`test/pod/netease.py`, `test/pod/i18n.py`), preview generator (`tools/preview/preview_netease.py`), Python 3.15 tooling.

**Spec:** `docs/superpowers/specs/2026-12-24-netease-artist-filter-font-design.md`

## Global Constraints

- Never edit or stage `AGENTS.md`; do not edit `VERSION`, `test/golden.sha256`, or `docs/history.md`; never run `ruff format`.
- Pass `LLVM_BIN=/usr/bin LLD_BIN=/usr/bin` to make/build commands; run `make LLVM_BIN=/usr/bin format` after C edits.
- Keep `docs/modules/netease.md` ≤ 40,000 bytes (currently 39,991) and release rootfs ≤ 55,885,824 bytes.
- Keep NetEase guard/kill-switch, playback/cache/settings semantics, and no Bluetooth/`hciplayer` changes.
- Reuse existing 13-language translations; no new translations keys/assets beyond one hidden style label in the existing `m1plus_nemusic` asset.
- Filter groups remain exactly: area `All/Chinese/Western/Japanese/Korean/Other` (`-1/7/96/8/16/0`), type `All/Male/Female/Group` (`-1/1/2/3`), initial `Popular/A–Z/#` (`-1/65..90/0`).

## Review Focus

1. Long 14 px translations (e.g. Polish/German area labels) must fit within 310 px or wrap without overlap/clipping; area/type must keep full-width layout.
2. The third initial row must continue compact wrapping at 14 px without dropping/clipping chips; hit targets must match painted rects.
3. `label_badge` remains 12 px for VIP/TRIAL; only filter chip text changes to 14 px.
4. Dynamic total filter rows must propagate to list top, content height, footer/error position, paging trigger and Back scroll restoration.
5. `docs/modules/netease.md` must remain ≤ 40,000 bytes after updating filter descriptions; release rootfs must remain within stock after the extra hidden label.

---

### Task 1: 14 px filter styles, measured layout and tests

**Files:**
- Modify: `tools/pod_ui.py` (`m1plus_nemusic` `style_labels`), `patch/nepage.c`, `test/pod/netease.py`, `test/pod/i18n.py`
- Test: `test/pod/netease.py`, `test/pod/i18n.py`

**Interfaces:**
- `tools/pod_ui.py`: `label_chip_on` becomes 14 px white centered; add hidden `label_chip_off` 14 px `SUB_RGB` centered. `label_badge` stays 12 px.
- `patch/nepage.c`: add `void *st_chip_off` lookup (`label_chip_off`); selected filter paint uses `label_chip_on`, unselected uses `label_chip_off` (fallback only if missing). Keep `label_badge` for row VIP/TRIAL.
- Filter geometry for all three rows uses measured widths at the active 14 px chip style:
  - rows 0/1: natural width = measured text width + 6 px minimum total padding (`NP_ART_PACK_PAD`), 2 px gap, line range x 5..315, cap 310; after packing each line, distribute its leftover width evenly across chips on that line so each line fills 5..315; line wraps if still needed.
  - row 2: existing natural width = measured text width + 12 px padding (`NP_ART_CHIP_PAD`), cap 310, compact left-aligned wrapping.
- Total dynamic top = `NP_ART_BAR_Y + (area_rows + type_rows + initial_rows) * NP_ART_BAR_PITCH + 2`; all paint/hit/content/footer/paging/Back paths use it.

- [ ] **Step 1: Update/add failing tests**

In `test/pod/netease.py`:
- Add `label_chip_off` to `PAGE_NAMES` and the page asset shape tests; assert both `label_chip_on` and `label_chip_off` are hidden/insensitive/centered with `font_size == '14'`; assert `label_badge` remains 12 px.
- Update filter paint expectations: selected chips use `label_chip_on`, unselected chips use `label_chip_off`, no mutation/invalidation in paint.
- Add geometry assertions using painted chip rects: at English, area/type rows each stay one line at y 54 and 82, chips start x=5, have 2 px gaps without overlap, and the last chip ends at x+w=315; initial group still wraps, each chip within 5..315, and the list top/content height uses the dynamic total row formula.
- Keep existing filter tap/paging/Back tests and update any expected style-name assertion from `label_badge` to `label_chip_off`.

In `test/pod/i18n.py`:
- Update the NetEase artist chip checks to 14 px.
- For all 13 locales, assert area labels (6) with `width(text,14)+6` and 2 px gaps fit in 310 px, and type labels (4) with the same rule fit in 310 px (so both remain single-line at 14 px).
- Assert `Popular` at 14 px + 12 padding ≤ 310 and simulate packing all 28 initial labels at 14 px + 12 padding within x 5..315, max 310 per chip.

Run focused tests before implementation:
`make LLVM_BIN=/usr/bin LLD_BIN=/usr/bin test TEST=netease/artist_ui_tests,netease/ui_tests,i18n`
Expected: fail on missing `label_chip_off`, 14 px style expectations and/or current 12 px geometry.

- [ ] **Step 2: Implement 14 px styles and generalized measured layout**

- Update `tools/pod_ui.py` `m1plus_nemusic` `style_labels`: `label_chip_on` 14 px white, add `label_chip_off` 14 px grey; leave `label_badge` 12 px.
- In `patch/nepage.c`:
  - Add `NP_ART_PACK_PAD 6`, keep `NP_ART_CHIP_PAD 12` for initial group; add `st_chip_off` and lookup `label_chip_off`.
  - Generalize geometry for all three groups: measure each localized label with the 14 px active chip style (`st_chip_on` else `st_chip_off` else `st_badge`), compute widths/pack rows/wrap as specified, and stretch rows 0/1 to fill 5..315 by distributing line remainder across chips. Store each group's rect arrays and row counts; total rows drives `np_rows_top(NP_ARTISTS)` and the dynamic top.
  - Update `np_filter_rect` to serve all groups from computed geometry at absolute `bar_y + (group_start_row + chip_row) * pitch`.
  - Paint selected with `st_chip_on`, unselected with `st_chip_off`; no `widget_set_style` or invalidation in paint. Keep `label_badge` for row badges elsewhere.
  - Keep `np_art_layout_chips` call sites (open/load/foreground) and existing frame state/paging/Back logic unchanged.

- [ ] **Step 3: Format and verify focused tests**

Run:
`make LLVM_BIN=/usr/bin format`
`make LLVM_BIN=/usr/bin LLD_BIN=/usr/bin test TEST=netease,i18n`
Expected: all NetEase and i18n sections pass with 14 px geometry.

- [ ] **Step 4: Commit Task 1**

Stage explicit paths (`tools/pod_ui.py`, `patch/nepage.c`, `test/pod/netease.py`, `test/pod/i18n.py`) and commit:
`feat: enlarge NetEase artist filter text to 14 px`

---

### Task 2: Preview, docs and rootfs check

**Files:**
- Modify: `tools/preview/preview_netease.py`, `docs/modules/netease.md`
- Test: preview script run; `TEST=docs,assets,tools`; release build/rootfs check.

- [ ] **Step 1: Update preview**

In `tools/preview/preview_netease.py`:
- Render all three filter groups at 14 px using the same measured layout rules: area/type measured with +6 minimum padding and leftover width distributed to fill 5..315; initial measured with +12 padding and compact wrapping; selected pill style remains `#2C2C2E` with white 14 px text.
- Update helper constants/geometry and ensure the existing filtered/Russian variants show the 14 px rows and the artist list starts below computed total filter height.
- Run `uv run --locked python -I -m py_compile tools/preview/preview_netease.py` and run the preview script against `work/mod-release` into a temp dir; confirm all panels render.

- [ ] **Step 2: Update docs within budget**

- Update `docs/modules/netease.md` artist filter description to 14 px text, measured/stretched area/type (6 px minimum padding), compact initial wrapping (12 px padding), and dynamic total-row top; mention `label_chip_off`/`label_badge` unchanged for badges.
- Condense unrelated redundant prose as needed so `docs/modules/netease.md` stays ≤ 40,000 bytes (currently 39,991).
- Do not edit `docs/modules/settings.md`, `VERSION`, goldens or history.

- [ ] **Step 3: Focused checks and release rootfs**

Run:
`make LLVM_BIN=/usr/bin LLD_BIN=/usr/bin test TEST=docs,assets,tools`
(allow only the two known baseline docs failures)
Run:
`env LLVM_BIN=/usr/bin LLD_BIN=/usr/bin uv run --locked python -I tools/build.py`
Check released rootfs squashfs ≤ 55,885,824 bytes; if needed pack mod-owned PNGs losslessly only, preserving pixels. Run `uv run --locked python -I tools/fwtool.py verify out/M1Plus-V2.1-1.13.0-release-update.bin`.

- [ ] **Step 4: Commit Task 2**

Stage explicit paths (`tools/preview/preview_netease.py`, `docs/modules/netease.md`) and commit:
`docs: update NetEase artist filter preview and 14 px docs`

---

### Task 3: Full verification, release validation and final commit

**Files:**
- Verify all changed files; commit spec/plan if still untracked.

- [ ] **Step 1: Format and focused tests**

Run:
`make LLVM_BIN=/usr/bin format`
`make LLVM_BIN=/usr/bin LLD_BIN=/usr/bin test TEST=netease,settings/layout_tests,menu/settings_tests,i18n,assets`
Expected: all pass.

- [ ] **Step 2: Full development build/test**

Ensure no `tools/check.py --dev` is running, then run:
`make LLVM_BIN=/usr/bin LLD_BIN=/usr/bin dev`
Expected: only the five known baseline failures (`docs`, `webapi`, `bootlogo`, `navbars`, `cardrun`), no new failures, 0 crashes.

- [ ] **Step 3: Release build and verify**

Run `env LLVM_BIN=/usr/bin LLD_BIN=/usr/bin uv run --locked python -I tools/build.py` and `uv run --locked python -I tools/fwtool.py verify out/M1Plus-V2.1-1.13.0-release-update.bin`; record rootfs size ≤ stock and package size/SHA-256.

- [ ] **Step 4: Commit remaining explicit paths**

Stage spec/plan and any remaining changed files explicitly (never stage `AGENTS.md`) and commit with:
`docs: add NetEase artist filter font design and plan`
Confirm `git status --short` leaves only the pre-existing `AGENTS.md` modification.
