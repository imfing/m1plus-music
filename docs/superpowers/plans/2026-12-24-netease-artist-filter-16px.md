# NetEase Artist Filter 16 px Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Raise all three NetEase artist filter groups from 14 px to 16 px while keeping area/type fit, dynamic wrapping, hit testing, paging and Back behavior correct.

**Architecture:** Change hidden filter styles `label_chip_on`/`label_chip_off` from 14 to 16 px (leave `label_badge` 12 px for VIP/TRIAL), reduce area/type minimum padding from 6 to 4 px so English/German fit one line, and stretch only multi-chip lines so a wrapped single chip is not stretched across 310 px. Reuse the existing measured layout and dynamic top.

**Tech Stack:** C payload patch (`patch/nepage.c`), AWTK asset definition (`tools/pod_ui.py`), Unicorn tests (`test/pod/netease.py`, `test/pod/i18n.py`), PIL preview (`tools/preview/preview_netease.py`), Python 3.15 tooling.

**Spec:** `docs/superpowers/specs/2026-12-24-netease-artist-filter-16px-design.md`

## Global Constraints

- Never edit or stage `AGENTS.md`; do not edit `VERSION`, `test/golden.sha256`, or `docs/history.md`; never run `ruff format`.
- Pass `LLVM_BIN=/usr/bin LLD_BIN=/usr/bin` to make/build commands; run `make LLVM_BIN=/usr/bin format` after C edits.
- Keep `docs/modules/netease.md` ≤ 40,000 bytes and release rootfs ≤ 55,885,824 bytes.
- Keep NetEase guard/kill-switch, playback/cache/settings semantics, no Bluetooth/`hciplayer` changes.
- No new translations or assets; `label_badge` stays 12 px for VIP/TRIAL; all 3 filter groups use 16 px; x 5..315, chip height 26, row pitch 28, gap 2.

## Review Focus

1. English/German area and all type rows stay single-line at 16 px with 4 px minimum padding; Polish/other longer locales may wrap without clipping or overlap.
2. A wrapped line with a single chip must not be stretched to 310 px; multi-chip lines fill x 5..315 with exact gaps.
3. Initial Popular/A–Z/# wrapping at 16 px stays inside bounds and hit targets still match painted rects.
4. Dynamic total filter height and list top/scroll/Back/paging remain consistent when area/type rows wrap.
5. `docs/modules/netease.md` stays ≤ 40,000 bytes and release rootfs stays ≤ stock after the font size change.

---

### Task 1: 16 px filter styles, layout adjustment, tests and preview

**Files:**
- Modify: `tools/pod_ui.py`, `patch/nepage.c`, `test/pod/netease.py`, `test/pod/i18n.py`, `tools/preview/preview_netease.py`
- Test: `test/pod/netease.py`, `test/pod/i18n.py`

**Interfaces:**
- `tools/pod_ui.py` `m1plus_nemusic` `style_labels`: `label_chip_on` and `label_chip_off` font size 14 → 16; `label_badge` remains 12.
- `patch/nepage.c`: `NP_ART_PACK_PAD` 6 → 4; in `np_art_layout_group` fill/stretch a line only when `count > 1`; update comments from 14 px to 16 px. Keep `NP_ART_CHIP_PAD` 12 and chip/pitch/gap constants unchanged.
- `test/pod/netease.py`: asset style assertions and real-font `StbText` measurement 14 → 16; keep English area/type one-line geometry assertions; update style messages to 16 px.
- `test/pod/i18n.py`: all NetEase filter width checks use 16 px and 4 px area/type padding; simulate packing for area/type allowing line wrap within x 5..315, plus initial 16 px +12 padding packing; assert every label width ≤310 and row bounds.
- `tools/preview/preview_netease.py`: `ART_FONT_PX` 14 → 16, `ART_PACK_PAD` 6 → 4; `_art_group` stretches only multi-chip lines; update docstring/comments to 16 px; verify preview compile/run and visually inspect English/Russian/filtered panels.

- [ ] **Step 1: Update failing tests first**

In `test/pod/netease.py` update style assertions to expect `font_size == '16'` for `label_chip_on`/`label_chip_off`, `label_badge` still 12; update `StbText(font, 14)` to `16`; update geometry/line assertions as needed for English 16 px.

In `test/pod/i18n.py` update 14→16, 6→4 for area/type, and replace the all-single-line assertion with a pack simulation: area/type labels with `width(...,16)+4`, 2 px gap, x 5..315 wrap to new lines when needed, every chip ≤310 and within row bounds; assert English/German area fits one line and Polish wraps (or equivalent deterministic check); initial pack uses `width(...,16)+12`; Popular cap uses 16 px.

Run focused RED:
`make LLVM_BIN=/usr/bin LLD_BIN=/usr/bin test TEST=netease/artist_ui_tests,netease/ui_tests,i18n`
Expected: fail on 14 vs 16 style/geometry assertions.

- [ ] **Step 2: Implement 16 px and preview update**

Change `tools/pod_ui.py` chip styles to 16 px; adjust `patch/nepage.c` padding/fill rule and comments; update `tools/preview/preview_netease.py` constants/layout/docstring to mirror payload. Do not change API, filter values, or `label_badge`.

- [ ] **Step 3: Verify focused tests and preview**

Run `make LLVM_BIN=/usr/bin format`.
Run `make LLVM_BIN=/usr/bin LLD_BIN=/usr/bin test TEST=netease/artist_ui_tests,netease/ui_tests,netease/charts_tests,netease/cache_tests,i18n`.
Run `uv run --locked python -I -m py_compile tools/preview/preview_netease.py` and run preview script against `work/mod-release` into `/tmp/opencode/netease-preview`; inspect English/Russian/filtered panels for 16 px text and wrapping.
Expected: all focused sections pass.

- [ ] **Step 4: Commit Task 1**

Stage explicit paths (`tools/pod_ui.py`, `patch/nepage.c`, `test/pod/netease.py`, `test/pod/i18n.py`, `tools/preview/preview_netease.py`) and commit:
`feat: enlarge NetEase artist filter text to 16 px`

---

### Task 2: Docs, release check and final verification

**Files:**
- Modify: `docs/modules/netease.md`; commit new spec/plan if untracked.

- [ ] **Step 1: Update docs within budget**

Update `docs/modules/netease.md` artist filter description from 14 px to 16 px, area/type minimum padding 6→4, note multi-chip line stretch / compact singleton lines, and confirm `label_badge` stays 12 px. Condense nearby prose as needed to keep `docs/modules/netease.md` ≤ 40,000 bytes.

Run `make LLVM_BIN=/usr/bin LLD_BIN=/usr/bin test TEST=docs,assets,tools` (allow only the two known baseline docs failures).

- [ ] **Step 2: Full verification and release build**

Run `make LLVM_BIN=/usr/bin format`; focused `TEST=netease,settings/layout_tests,menu/settings_tests,i18n,assets`; wait for no `tools/check.py --dev`, then full `make LLVM_BIN=/usr/bin LLD_BIN=/usr/bin dev` (only five known baseline failures acceptable, 0 crashes). Run `env LLVM_BIN=/usr/bin LLD_BIN=/usr/bin uv run --locked python -I tools/build.py`; verify `out/M1Plus-V2.1-1.13.0-release-update.bin` with `tools/fwtool.py verify`, record rootfs ≤ stock and SHA-256. If rootfs exceeds stock, losslessly pack additional mod-owned PNGs through existing `png_pack`/`PACKED` mechanism; do not remove features.

- [ ] **Step 3: Commit docs and remaining files**

Stage explicit paths (`docs/modules/netease.md`, design/plan files if untracked, and any doc/test change not already committed; never `AGENTS.md`) and commit:
`docs: document 16 px NetEase artist filters`
Confirm `git status --short` leaves only the pre-existing `AGENTS.md` modification.
