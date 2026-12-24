# NetEase Settings Entry Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Move NetEase Audio Quality and Cache into a new `m1plus_neset` Settings subpage reached from the NetEase root “...” popup, removing Audio Quality from the root and NetEase Cache from Settings > Library.

**Architecture:** A standard cards page (`m1plus_neset`, title Settings) uses existing value rows and `pick_tab` wiring to display and open the existing `m1plus_netquality` / `m1plus_necache` pickers. `patch/nepage.c` removes the root quality row and adds a Settings row to both popup variants; a new `pod_open_neset()` helper opens the page. Library loses the cache row/note and the note moves to the new page.

**Tech Stack:** Python 3.15 `.venv` tooling (`tools/pod_pages.py`, `tools/pod.py`, `tools/pod_i18n.py`, `tools/mod_icons.py`, preview scripts), C payload patches under `patch/`, Unicorn tests under `test/pod/`, `uv run python -I`, LLVM/LLD with `LLVM_BIN=/usr/bin LLD_BIN=/usr/bin`.

**Spec:** `docs/superpowers/specs/2026-12-24-netease-settings-design.md`

## Global Constraints

- Do not change `/mnt/data/m1plus/netease-quality` or `/mnt/data/m1plus/netease-cache` paths, formats, defaults, or Settings Files entries/order.
- Do not change picker option lists, check behavior, or save semantics for `m1plus_netquality` / `m1plus_necache`.
- Do not touch `VERSION`, `test/golden.sha256`, `docs/history.md`, or stage `AGENTS.md`.
- Never run `ruff format`; use `make format` after C edits.
- Pass `LLVM_BIN=/usr/bin LLD_BIN=/usr/bin` to build/test commands.
- Run builds/tests in foreground; do not edit `hciplayer` or Bluetooth scope.
- `docs/modules/netease.md` and `docs/modules/settings.md` must stay <= 40,000 bytes; keep module-doc budget tests in mind.
- Keep `label_quality_value` in the NetEase asset: it still paints the account VIP/Standard line.

## Review Focus

- Logged-out popup has only two rows yet Settings must use the same action dispatch as logged-in Settings; ensure row count/action mapping cannot open the wrong target.
- The new cards page rows must open their existing picker pages and show the current values after navigating there and back.
- Popup row icon must be the 20 px `pod_ic_vssettings` and new card rows need valid `CARD_GLYPHS` entries and generated images.
- Removing NetEase Cache from Library must update row indices, value labels, note wrap bits, and previews without breaking other Library rows.
- Root row removal must update all NetEase tests/previews that expected six logged-in rows or two logged-out rows, including the quality value text.

---

### Task 1: Add the NetEase Settings cards page, glyphs and open helper

**Files:**
- Modify: `tools/pod_pages.py` (`ACT_*` comments, `LIBRARY_PAGE`, after `NECACHE_PAGE`, `PAGE_ORDER`)
- Modify: `tools/pod.py` (macro tuple)
- Modify: `tools/mod_icons.py` (`CARD_GLYPHS`, `SONGS_IMAGES`)
- Modify: `patch/m1plus.c`, `patch/home.h` (`pod_open_neset`)
- Test: `test/pod/netease.py` (`registry_tests`), `test/pod/settings.py` (`layout_tests`)

**Interfaces:**
- Produces: `pod_pages.NESET_PAGE`, `pod_pages.NESET_PAGE_INDEX`, generated `POD_NESET_PAGE`, `int pod_open_neset(void)`.

- [ ] **Step 1: Write failing registry/layout assertions**

In `test/pod/netease.py` `registry_tests`, update page-order/page assertions and add:

```python
expect(P.PAGE_ORDER[-5:] == ['m1plus_nemusic', 'm1plus_nelogin', 'm1plus_netquality', 'm1plus_necache', 'm1plus_neset']
       and P.NESET_PAGE.kind == 'cards' and P.NESET_PAGE.title == 'Settings'
       and [r.label for r in P.NESET_PAGE.rows] == ['Audio Quality', 'Cache']
       and [(r.action, r.arg) for r in P.NESET_PAGE.rows] == [(P.ACT_NEQUAL, P.NEQUAL_PAGE_INDEX), (P.ACT_NECACHE, P.NECACHE_PAGE_INDEX)],
       'the NetEase Settings cards page lists Audio Quality and Cache value rows opening their pickers')
```

In `test/pod/settings.py` `layout_tests`, append `'m1plus_neset'` to the expected cards-page key list.

- [ ] **Step 2: Run focused tests to verify failure**

Run: `make LLVM_BIN=/usr/bin LLD_BIN=/usr/bin test TEST=netease/registry_tests,settings/layout_tests`
Expected: FAIL because `NESET_PAGE` / generated asset does not exist.

- [ ] **Step 3: Implement registry, glyphs, icons and helper**

In `tools/pod_pages.py`:
- Update `ACT_NEQUAL` / `ACT_NECACHE` comments to refer to the NetEase Settings page.
- After `NECACHE_PAGE`, define:

```python
NESET_PAGE = Page('m1plus_neset', 'm1plus_neset_page', 'Settings',
                  layout=[Row('Audio Quality', ACT_NEQUAL, NEQUAL_PAGE_INDEX), Row('Cache', ACT_NECACHE, NECACHE_PAGE_INDEX),
                          Note('Caches played songs on the card, up to 2 GB.', lines=2)])
```

- Append `'m1plus_neset'` to `PAGE_ORDER` after `'m1plus_necache'`; add `NESET_PAGE_INDEX = page_index('m1plus_neset')`.

In `tools/mod_icons.py`:
- `CARD_GLYPHS.update({'Audio Quality': 'sliders-vertical'})` (near the NetEase cache glyph update; `Cache` already maps to `hard-drive`).
- Add `'pod_ic_vssettings': ('sliders-horizontal', WHITE, None, 20)` to `SONGS_IMAGES` near the other `pod_ic_vs*` 20 px icons.

In `tools/pod.py`, add `'NESET'` to the macro tuple after `'NEQUAL'`.

In `patch/m1plus.c` after `pod_open_nequal`:

```c
int pod_open_neset(void) { return open_page(POD_NESET_PAGE, 0); }
```

Declare `extern int pod_open_neset(void);` in `patch/home.h` next to `pod_open_nequal`.

- [ ] **Step 4: Run focused tests to verify pass**

Run: `make LLVM_BIN=/usr/bin LLD_BIN=/usr/bin test TEST=netease/registry_tests,settings/layout_tests`
Expected: PASS.

---

### Task 2: Rewire the NetEase root and both popups

**Files:**
- Modify: `patch/nepage.c` (`np_build_root_rows`, `np_activate_row`, `np_on_popup`, `np_open_popup`, `np_paint`)
- Test: `test/pod/netease.py` (`ui_tests`, `charts_tests`, `cache_tests`)

**Interfaces:**
- Consumes: `pod_open_neset()` from Task 1 and `push`/popup rowmenu actions.
- Produces: logged-in root rows `(Recommendations, Charts, Podcasts, My Music, Cached Songs)`; logged-out root row `(Cached Songs)`; logged-in popup actions `(Account=0, Refresh Data=1, Settings=2)`; logged-out popup actions `(Scan=0, Settings=2)`.

- [ ] **Step 1: Update UI tests first**

In `test/pod/netease.py`:
- Add `'pod_ic_vssettings'` to `NE_ICON_NAMES`.
- In `ui_tests` unlogged root: assert prompt and `Cached Songs` appear, `Audio Quality` and `Lossless` do not; popup `rp_label0 == 'Scan with NetEase Cloud Music'`, `rp_label1 == 'Settings'`, clicking `rp_item1` opens `m1plus_neset` (or trap `PSYMS['pod_open_neset']`).
- Logged-in root: assert the five rows and no `Audio Quality`/`Lossless`; icons count 5 at y spacing 52; popup has three labels `Account`, `Refresh Data`, `Settings` and clicking `rp_item2` opens `m1plus_neset`; existing Account/Refresh actions remain rows 0/1.
- Remove root quality row tap traps from unlogged and logged root sections.
- Update `charts_tests` root names to the five rows and unlogged assertion to require `Cached Songs` with no `Audio Quality`/`Charts`.
- In `cache_tests`, remove `Audio Quality` ordering checks; assert unlogged root lists `Cached Songs`, logged-in root lists `Cached Songs` last with no Audio Quality.

- [ ] **Step 2: Run focused tests to verify failure**

Run: `make LLVM_BIN=/usr/bin LLD_BIN=/usr/bin test TEST=netease/ui_tests,netease/charts_tests,netease/cache_tests`
Expected: FAIL on old root rows/values and two-row popup.

- [ ] **Step 3: Implement root/popup changes in `patch/nepage.c`**

- Set root allocation count to `np.logged ? 5 : 1`; remove the `quality` rows from both branches.
- Remove the `quality` branch in `np_activate_row` (record tap path).
- In `np_paint`, delete the `if (!strcmp(row->id, "quality"))` value-painting block (and its unused `ne_quality_label` call); keep `st_value` for account VIP/Standard.
- In `np_open_popup`:
  - logged-in: rows `{"Account","pod_ic_vsserver",0}`, `{"Refresh Data","pod_ic_vsrefresh",1}`, `{"Settings","pod_ic_vssettings",2}`, count 3.
  - logged-out: rows `{"Scan with NetEase Cloud Music","pod_ic_netease",0}`, `{"Settings","pod_ic_vssettings",2}`, count 2.
- In `np_on_popup`, handle `act == 2` by calling `pod_open_neset()` (keep acts 0/1 unchanged).

- [ ] **Step 4: Run focused tests to verify pass**

Run: `make LLVM_BIN=/usr/bin LLD_BIN=/usr/bin test TEST=netease/ui_tests,netease/charts_tests,netease/cache_tests`
Expected: PASS.

---

### Task 3: Remove NetEase Cache from Library, update previews and docs

**Files:**
- Modify: `tools/pod_pages.py` (`LIBRARY_PAGE`)
- Modify: `test/pod/menu.py` (`settings_tests` Library assertions)
- Modify: `tools/preview/preview_netease.py`, `tools/preview/preview_settings.py`
- Modify: `docs/modules/netease.md`, `docs/modules/settings.md`, `docs/settings-guide.md`

**Interfaces:**
- Consumes: new `m1plus_neset` asset and root/popup changes from Tasks 1–2.
- Produces: Library ends at `Scrobbling`; cache note only on NetEase Settings page; previews/docs match.

- [ ] **Step 1: Update failing Library tests first**

In `test/pod/menu.py` `settings_tests`:
- Remove `('NetEase Cache', P.ACT_NECACHE)` from expected Library rows; assert Library ends `... ('Podcasts', P.ACT_PAGE), ('Scrobbling', P.ACT_SCROBPAGE)`.
- Update row-count/value-label assertions (no `pod_value` for NetEase Cache; four value labels remain for Split Artists, Split Genres, Start At, Scrobbling) and the comment/description; update `P.LIBRARY_PAGE.wrap_notes()` expected bits (two notes remain; verify actual `wrap_notes()` value).
- Update `NETEASE` page tests in `test/pod/netease.py` if they reference the Library cache row.

Run: `make LLVM_BIN=/usr/bin LLD_BIN=/usr/bin test TEST=menu/settings_tests`
Expected: FAIL on old Library row expectations.

- [ ] **Step 2: Remove Library row/note**

In `tools/pod_pages.py` `LIBRARY_PAGE`, delete `Row('NetEase Cache', ACT_NECACHE, NECACHE_PAGE_INDEX)` and its trailing `Note('Caches played songs on the card, up to 2 GB.', lines=2)`; keep `NECACHE_PAGE`, its actions, and `SETTING_FILES` entry.

Run focused test again until PASS.

- [ ] **Step 3: Update previews**

In `tools/preview/preview_netease.py`:
- Update module docstring for five logged-in rows / one logged-out row and add Settings page preview.
- Logged-out root rows: only `Cached Songs` with `pod_ic_songs`; remove Audio Quality row/value painting.
- Logged-in root rows list: `Recommendations`, `Charts`, `Podcasts`, `My Music`, `Cached Songs` (remove Audio Quality).
- Add `m1plus_neset` card preview using `PST.draw_page` with values `Audio Quality` = `Lossless`, `Cache` = `While Playing`; include in outputs.

In `tools/preview/preview_settings.py`:
- Update Library values dict to remove `pod_value16` (NetEase Cache), adjust labels/output names.
- Add `'m1plus_neset'` values state and preview output for `NetEase Settings`.

- [ ] **Step 4: Update docs**

Update:
- `docs/modules/netease.md`: root logged-out/logged-in descriptions, popup rows, new Settings page description and cache note location; cache section references `NetEase Settings > Cache`; remove Library row references; keep size <= 40,000 bytes.
- `docs/modules/settings.md`: Library description no longer lists NetEase Cache; setting table row says `NetEase Cloud Music > Settings > Cache`; any Settings Files row wording remains accurate; keep size <= 40,000 bytes.
- `docs/settings-guide.md`: NetEase settings path is **Extras → NetEase Cloud Music → root “...” → Settings → Audio Quality / Cache** (or equivalent wording matching the guide's style), and explain the cache row there.

Check sizes with `wc -c docs/modules/netease.md docs/modules/settings.md`.

---

### Task 4: Full verification, rebuild release package and commit

**Files:**
- Stage only: `patch/nepage.c`, `patch/m1plus.c`, `patch/home.h`, `tools/pod_pages.py`, `tools/pod.py`, `tools/mod_icons.py`, previews, tests, docs modules/guide/spec/plan (never `AGENTS.md`).

- [ ] **Step 1: Format C and run focused tests**

Run: `make format`
Run focused sections: `make LLVM_BIN=/usr/bin LLD_BIN=/usr/bin test TEST=netease,menu/settings_tests,settings/layout_tests,i18n,assets`
Expected: all pass (if `netease` includes long tests, run all its sections).

- [ ] **Step 2: Run full development build/test**

Wait while `pgrep -f '[t]ools/check.py --dev'` matches if needed, then run:
`make LLVM_BIN=/usr/bin LLD_BIN=/usr/bin dev`
Expected: only known baseline failures remain (`docs`, `webapi`, `bootlogo`, `navbars`, `cardrun`); no new failures.

- [ ] **Step 3: Rebuild and verify release package**

Run the release build in foreground with `LLVM_BIN=/usr/bin LLD_BIN=/usr/bin`, then verify `out/M1Plus-V2.1-1.13.0-release-update.bin` using `tools/fwtool.py verify`; note new size and SHA-256.

- [ ] **Step 4: Commit explicit paths**

```bash
git add patch/nepage.c patch/m1plus.c patch/home.h tools/pod_pages.py tools/pod.py tools/mod_icons.py tools/preview/preview_netease.py tools/preview/preview_settings.py test/pod/netease.py test/pod/menu.py test/pod/settings.py docs/modules/netease.md docs/modules/settings.md docs/settings-guide.md docs/superpowers/specs/2026-12-24-netease-settings-design.md docs/superpowers/plans/2026-12-24-netease-settings.md
git commit -m "feat: move NetEase settings into a Settings page"
```

Do not stage `AGENTS.md`; confirm `git status` leaves only the pre-existing `AGENTS.md` modification.
