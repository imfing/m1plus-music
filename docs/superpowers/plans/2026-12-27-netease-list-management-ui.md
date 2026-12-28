# NetEase List Management UI (View/Sort/A-Z + Selection Mode) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Complete phase 1 sections 2 and 4: NetEase playlist/album/song lists get Grid/List views, sorting with direction, A-Z sections/rail in list+Title mode, and multi-select Download / Like / Unlike.

**Architecture:** Extend `ne_row_t` and the `M1NL3` list cache with track/play/year metadata. Extend the shared `viewsort` for Default/count direction lines, add the NetEase navbar sort button, view-sort card, A-Z widgets and selection chrome to `m1plus_nemusic`. Keep `np.rows` in API order and add a display-order map in `nepage.c`; all paint/hit/activation/play/select paths work on display positions. Reuse `grid.c`, `azlist.c`, `viewsort.c`, `selmode.c` and the existing cover cache.

**Tech Stack:** C payload (`patch/nepage.c`, `patch/neparse.c`, `patch/nelist.c`, `patch/viewsort.c`), Python AWTK asset builder (`tools/pod_ui.py`, `tools/mod_icons.py`, `tools/pod_i18n.py`), Unicorn tests (`test/pod/netease.py`, existing albums/songs/i18n tests), PIL preview (`tools/preview/preview_netease.py`).

**Spec:** `docs/superpowers/specs/2026-12-25-netease-ui-management-design.md` sections 2 and 4.

## Global Constraints

- API requests still run only in the `neapi` worker; the page learns results only via its timer.
- Kill switch `/mnt/mmc/m1plus-off` refuses network and page mutations and preserves existing fallback behavior.
- Do not widen global paint scope or main-loop scope. New UI widgets start hidden and insensitive.
- User-visible strings go into `tools/pod_i18n.py` in all 13 languages; icons into `tools/mod_icons.py`; no new hook/pin unless explicitly required and documented.
- List cache limits stay 1 MiB/file, 256 files, 16 MiB total. Keep NetEase isolated from local library/Favorites/history/statistics.
- Module docs ≤ 40,000 bytes; update `docs/modules/netease.md` and `docs/guide.md` when behavior changes; do not change `VERSION`, `test/golden.sha256`, or `docs/history.md` on the feature branch.
- Use `uv run --locked python -I` for direct tools; tests/builds use `LLVM_BIN=/usr/bin LLD_BIN=/usr/bin`.

## Review Focus

- Old `M1NL2` cache files, truncated rows, malformed/invalid `trackCount`/`playCount`/`publishTime`, and cache round-trip of the new fields.
- Sorting ties, missing values in both directions, Z-A `#` placement, and A-Z rank/section mapping with Chinese/Japanese initials.
- Empty/single-row lists, cached stale/loading/error lists, paging appends under an active sort, and scroll clamping when switching view/sort.
- View/sort state sharing across Back/subpages and reset on reopen/login/logout; excluded levels (Root, Search results, Cached Songs, Downloads, Podcasts, charts list) must not gain the controls.
- Selection mode with mixed liked/unliked rows, offline/network failure rollback, cancel/Back during batched Like/Unlike, and row/menu/rail hit targets in all languages.

---

### Task 1: Row metadata and `M1NL3` list cache

**Files:**
- Modify: `patch/neparse.h`, `patch/neparse.c`, `patch/nelist.c`
- Tests: `test/pod/netease.py` (`parse_tests`, `list_cache_tests`, `list_cache_ui_tests`)

**Interfaces:**
- Consumes: existing `ne_uint`, `ne_release_year`, `ne_playlist_row`, `ne_album_row`, `ne_search_playlist_row`, `ne_chart_row`, `nelist.c` text row format.
- Produces: `ne_row_t` adds `unsigned track_count, year;`; `ne_parse_rows*` fills them; `nelist.c` format `M1NL3` with row fields `kind flags duration_ms play_count track_count year id title sub album art`.

- [ ] **Step 1: Add failing parser/cache tests**

In `parse_tests`, assert:
- playlist row with `trackCount: 12, playCount: 345` produces `track_count == 12`, `play_count == 345`;
- album row with `publishTime: 1577836800000, playCount: 9` produces `year == 2020`, `play_count == 9`;
- search playlist row with `trackCount` fills `track_count`; missing/negative/overflowing values become 0; `publishTime` out of 1000..2999 becomes year 0.

In `list_cache_tests`, update `_list_header` default magic to `M1NL3` and assert:
- round-trip of `play_count`, `track_count`, `year` values (e.g. 345, 12, 2020);
- header starts with `M1NL3` and row fields include the three new values;
- a valid-looking `M1NL2` file is a miss and is unlinked;
- malformed new numeric fields are rejected/unlinked like existing fields.

- [ ] **Step 2: Run failing tests**

Run: `make test TEST=netease/parse_tests,netease/list_cache_tests,netease/list_cache_ui_tests LLVM_BIN=/usr/bin LLD_BIN=/usr/bin`
Expected: FAIL on missing metadata/old magic expectations.

- [ ] **Step 3: Implement parser fields and `M1NL3`**

- Add `track_count`, `year` to `ne_row_t` in `neparse.h`.
- Fill playlist `track_count` from `trackCount` and `play_count` from `playCount` in `ne_playlist_row`, `ne_search_playlist_row` and `ne_chart_row` where present; fill album `play_count` and `year` in `ne_album_row` (including artist albums and search albums); keep defaults 0.
- Change `NE_LIST_MAGIC` to `"M1NL3"` in `nelist.c`; write and parse the new row fields in bounded form; reject/unlink old or malformed files through existing validation paths.
- Update test helpers and expectations for the new magic/field layout.

- [ ] **Step 4: Run passing tests**

Run: `make test TEST=netease/parse_tests,netease/list_cache_tests,netease/list_cache_ui_tests LLVM_BIN=/usr/bin LLD_BIN=/usr/bin`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add patch/neparse.h patch/neparse.c patch/nelist.c test/pod/netease.py
git commit -m "feat(netease): add list row metadata and M1NL3 cache"
```

---

### Task 2: Shared viewsort direction modes and strings

**Files:**
- Modify: `patch/viewsort.h`, `patch/viewsort.c`, `tools/pod_i18n.py`
- Tests: `test/pod/albums.py` (`sort_card_tests`), `i18n`

**Interfaces:**
- Produces:
  - `vs_t` fields `unsigned counts; int plain;`
  - `void vs_counts(vs_t *v, unsigned rows);` bits select rows whose direction is Most First/Fewest First.
  - `void vs_plain(vs_t *v, int row);` row has no direction line (Default; -1 none).
  - Existing `vs_dated`, `vs_menu`, `vs_fit` behavior unchanged for current pages.

- [ ] **Step 1: Add failing viewsort/i18n tests**

Extend `albums/sort_card_tests` (or add a small case there) with a temporary `vs_t`/card: set `vs_counts` on row 2 and `vs_plain` on row 0, open `vs_menu` with row 0 -> no sub visible; row 2 rev 0 -> `vs_sub2` text `Most First`; rev 1 -> `Fewest First`; rows without counts still read `A-Z`/`Z-A`. Add i18n coverage for `Default`, `Tracks`, `Plays`, `Most First`, `Fewest First`.

- [ ] **Step 2: Run failing test**

Run: `make test TEST=albums/sort_card_tests,i18n LLVM_BIN=/usr/bin LLD_BIN=/usr/bin`
Expected: FAIL (`vs_counts`/`vs_plain` undefined; missing translations).

- [ ] **Step 3: Implement viewsort and translations**

- Add fields/functions; in `vs_dir`: plain row returns no line; count row returns `rev ? "Fewest First" : "Most First"`; dated row returns Oldest/Newest; otherwise `Z–A`/`A–Z`.
- In `vs_menu`/`vs_line`, hide the subtitle for the plain row; keep `vs_fit` sizing/positions correct when the line is absent.
- Add the five strings to `pod_i18n.py` for all 13 languages using the existing table style.

- [ ] **Step 4: Run passing tests**

Run: `make test TEST=albums/sort_card_tests,songs/open_and_paint_tests,artists/sort_tests,i18n LLVM_BIN=/usr/bin LLD_BIN=/usr/bin`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add patch/viewsort.h patch/viewsort.c tools/pod_i18n.py test/pod/albums.py
git commit -m "feat(viewsort): add plain and count direction lines"
```

---

### Task 3: NetEase asset controls and selection chrome

**Files:**
- Modify: `tools/pod_ui.py` (`build_nemusic_page`), `tools/mod_icons.py`
- Tests: `test/pod/netease.py` (`ui_tests`), `i18n`, `assets`

**Interfaces:**
- Produces widgets in `m1plus_nemusic`: `btn_sort` (hidden, x=`NAV_CF_X`, 46×50, `pod_nav_sort`/`pod_nav_sort_down`), view-sort card (`vs_*` from `view_sort_card`), A-Z furniture (`sg_rail`, `sg_bubble`, `sg_bubble_letter`, hidden style labels), grid text styles (`label_grid_title` 18 white, `label_grid_sub` 15 `SUB_RGB`), `btn_selall`, selection bar `ne_bar` with buttons `ne_dl` and `ne_like`.

- [ ] **Step 1: Add failing asset assertions**

In `ui_tests` assert:
- `btn_sort` exists at `(168, 0, 46, 50)`, icons `pod_nav_sort`/`pod_nav_sort_down`, hidden and insensitive initially;
- view-sort widgets exist and start hidden; card offers slots for 4 sorts, Grid/List, Select;
- A-Z widgets/styles exist and start hidden;
- `btn_selall` and `ne_bar`/`ne_dl`/`ne_like` exist hidden/insensitive; select-bar images and icons exist in built rootfs.

- [ ] **Step 2: Run failing test**

Run: `make test TEST=netease/ui_tests,assets,i18n LLVM_BIN=/usr/bin LLD_BIN=/usr/bin`
Expected: FAIL on missing widgets/images.

- [ ] **Step 3: Build widgets/icons**

- In `mod_icons.py`, add the `pod_nav_sort` / `pod_nav_sort_down` glass piece at the `NAV_CF_X` slot; add selection-bar glass pieces for Download and Like/Unlike (Lucide `download` and `star`/filled-star, following `SELBAR_PIECES` `_down`/`_off` pattern); export new image names.
- In `build_nemusic_page`:
  - append hidden `btn_sort` button to the navbar (same pattern as `btn_search`/`btn_coverflow`);
  - append `view_sort_card(sort_keys=('Default', 'Title', 'Tracks', 'Plays'), view_keys=('Grid', 'List'), act_keys=(VS_SEARCH_KEY, 'Select'), act_glyphs=('pod_ic_vssearch', 'pod_ic_vsselect'))` (only Select will be offered at runtime; Search stays hidden); update `SELBAR_PIECES`/`select_bar` for the two NetEase action buttons;
  - append `azlist_labels()`, `azlist_rail()`; add hidden grid text style labels to `style_labels`;
  - append hidden `btn_selall` (navbar) and `select_bar('ne_bar', [('ne_dl', 'ne_dl'), ('ne_like', 'ne_like')])` (or asset names matching the new bar pieces).
- Keep all new widgets hidden and insensitive at open.

- [ ] **Step 4: Run passing tests**

Run: `make test TEST=netease/ui_tests,assets,i18n LLVM_BIN=/usr/bin LLD_BIN=/usr/bin`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add tools/pod_ui.py tools/mod_icons.py test/pod/netease.py
git commit -m "feat(netease): add list management asset controls"
```

---

### Task 4: Display order, sort/view state, and navbar card binding

**Files:**
- Modify: `patch/nepage.c`, `patch/nepage.h` (if declarations needed)
- Tests: `test/pod/netease.py` (add `view_sort_tests` to `SECTIONS`)

**Interfaces:**
- Produces:
  - `enum { NP_LIST_PLAYLIST, NP_LIST_ALBUM, NP_LIST_SONG, NP_LIST_N };`
  - `int np_list_group(int kind);` returns the group or -1 for excluded levels.
  - Per-page arrays `int view[NP_LIST_N], sort[NP_LIST_N], rev[NP_LIST_N];` defaults: playlists/albums Grid+Default, songs List+Default.
  - Display map helpers `np_display_raw(i)`, `np_row_at(i)`, `np_order_sync(int reset_scroll)`, `np_order_free(void)`; all UI indices (paint/hit/press/menu/activation/play/select) use display positions.
  - Card handlers `np_card_open/close`, `np_on_vs_item`, `np_sort_pick`, `np_view_pick`; `np_show_sort_controls` manages `btn_sort`, title width (`NAV_CF_X - NAV_TITLE_X` when sort offered, else `NAV_VIEW_X - NAV_TITLE_X`) and hidden card on excluded/search frames.
  - Play/Shuffle uses a temporary display-ordered row copy when starting playback.

- [ ] **Step 1: Add failing `view_sort_tests`**

Cover:
- applicable kinds show `btn_sort` and title width 110; excluded levels hide it and restore title width 156 (search results hide title/field as already defined);
- card labels for playlist/album/song groups and tick/direction lines; `vs_counts` used for Tracks/Plays, `vs_plain` for Default; albums Year dated; songs only sorts+Select;
- playlist sort Title/Tracks/Plays, album Title/Artist/Year, song Title/Artist/Album with reverse and missing-last rules; stable ties per spec;
- state shared between groups across Back/subpage and reset on reopen/login/logout; switching sort resets scroll; switching view preserves first visible logical row;
- `np_row_at`/order affects paint, hit, activation, row menu target, Play/Shuffle start order; paging append rebuilds order.

- [ ] **Step 2: Run failing test**

Run: `make test TEST=netease/view_sort_tests,netease/ui_tests LLVM_BIN=/usr/bin LLD_BIN=/usr/bin`
Expected: FAIL on missing state/button/card behavior.

- [ ] **Step 3: Implement order model and card**

- Implement group classification and defaults in `nepage.c`; reset state in `np_session_reset`/open.
- Add `order` storage and helpers; rebuild after `np_load`, `np_handle_rows`, append, filter/prune, and cache hit; free on clear/destroy.
- Migrate row painting, `np_row_at`, `np_on_down/up`, `np_activate_row`, `np_toggle_like`, `np_open_rowmenu`, download/remove actions and Play/Shuffle to display indices; keep raw row access through the map.
- Bind `btn_sort`, `vs_bind`/`vs_menu`, scrim; close card before row menu/popup opens and close card first in `np_on_back`; update labels by group; apply `vs_counts`/`vs_dated`/`vs_plain`; update title width and button visibility in frame/load/title sync.
- Implement comparators with `cc_name_keys`/`cc_key_cmp`/`cc_name_initial`; missing values last in both directions; reverse only non-missing ordering; stable ties.

- [ ] **Step 4: Run passing test**

Run: `make test TEST=netease/view_sort_tests,netease/ui_tests,netease/paging_tests LLVM_BIN=/usr/bin LLD_BIN=/usr/bin`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add patch/nepage.c patch/nepage.h test/pod/netease.py
git commit -m "feat(netease): add list display order and view-sort state"
```

---

### Task 5: Grid view, list layout, and A-Z sections/rail

**Files:**
- Modify: `patch/nepage.c`, `patch/nepage.h`
- Tests: `test/pod/netease.py` (add `az_view_tests`), collateral `albums/az_tests`, `songs/rail_tests`

**Interfaces:**
- Produces `grid_t gg` grid tile ring (bounded 144 px tiles, e.g. `NP_GRID_TILES 12`, initialized lazily/freed in destroy) for playlist/album grids, and `az_t az` bound to the A-Z widgets. Grid/list paint and hit paths choose grid when `view[group]==NP_VIEW_GRID` (playlist/album only); A-Z sections/rail enabled only in list view + Title sort + rows.

- [ ] **Step 1: Add failing `az_view_tests`**

Cover:
- playlist/album Grid renders two 144 px columns, title/sub text, cover loads via existing cover path, grid tap opens the correct display row; List switch preserves first visible logical row and scroll clamp;
- song lists never show grid; Grid hides A-Z;
- list+Title produces sections/rail/pinned header, row positions use `az_row_y`, content height `az_rows_end`, rows shrink right by `az_inset`; rail tap/drag jumps to section; header/pinned band taps do not open rows; `az_prefs` switches respected; Z-A mirrored sections/labels; long translations and empty list safe.

- [ ] **Step 2: Run failing test**

Run: `make test TEST=netease/az_view_tests,albums/az_tests,songs/rail_tests LLVM_BIN=/usr/bin LLD_BIN=/usr/bin`
Expected: FAIL on grid/A-Z behavior.

- [ ] **Step 3: Implement grid and A-Z**

- Add grid tile ring and cover loader reusing existing `np_prep_tile`/`necover` logic; paint grid with `grid_paint`/`grid_cell_at` or equivalent existing grid helper; show placeholder until cover lands; decode bounded per tick; cancel/queue off-screen and background like existing list cover loading.
- Implement grid/list selection in paint/hit/layout; grid click maps cell -> display row -> existing activation; playlist/album grid subtitle uses localized `%d track`/`%d tracks` when `track_count > 0`, otherwise existing `sub`; album sub unchanged.
- Bind `az_bind`, `az_prefs`, `az_bind_rail`; build ranks using `cc_name_initial`/`az_rank_of` (mirror ranks for Z-A), call `az_sections`, `az_flip_letters` as needed; paint `az_paint_heads`; use `az_row_from/az_at/az_span/az_pin_hit/az_inset/az_end/az_rail_fit`; pause row menu/taps on headers/pinned band; reset/recompute on sort/view/rows/paging changes; update content height/scroll clamp.

- [ ] **Step 4: Run passing test**

Run: `make test TEST=netease/az_view_tests,netease/view_sort_tests,albums/az_tests,songs/rail_tests LLVM_BIN=/usr/bin LLD_BIN=/usr/bin`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add patch/nepage.c patch/nepage.h test/pod/netease.py
git commit -m "feat(netease): add grid view and A-Z navigation"
```

---

### Task 6: Selection mode entry, row painting, and cancel/select-all

**Files:**
- Modify: `patch/nepage.c`, `patch/nepage.h`
- Tests: `test/pod/netease.py` (add `selection_tests` to `SECTIONS`)

**Interfaces:**
- Produces `m1_sel_t sel; int select;` in `np`, initialized with `m1_sel_init` using `btn_return`, `label_title`, `btn_selall`, `ne_bar`, `ne_dl`, `ne_like`; `np_select_enter(int on)`, `np_select_toggle(int display_row)`, `np_select_count_changed`; selection bits indexed by display positions; only markable song rows.

- [ ] **Step 1: Add failing `selection_tests`**

Cover:
- Select card row appears only on applicable song lists, closes card and enters selection mode; Back becomes glass ×, title `Select Items` / `%d Selected`, `Select All`/`Deselect All`, bar shown, navbar sort/more/NowPlaying and pills hidden/disabled;
- row mark/tint layout shifts cover/text, row taps toggle mark instead of playing/opening menu; non-song rows not markable; Select All toggles all markable; Back/cancel exits and restores chrome/title width/row layout;
- paging paused while selecting; leaving search/login/reset safe.

- [ ] **Step 2: Run failing test**

Run: `make test TEST=netease/selection_tests,netease/ui_tests LLVM_BIN=/usr/bin LLD_BIN=/usr/bin`
Expected: FAIL on missing selection mode.

- [ ] **Step 3: Implement selection chrome and painting**

- Bind `btn_selall`, `ne_dl`, `ne_like`; initialize `m1_sel_t` in `nemusic_open`, free in destroy; reset/bind bits with row changes only outside select mode where appropriate.
- Wire card Select row to enter mode; implement `np_select_enter` to hide/show controls, call `m1_sel_enter` with correct off-end width, update layout/scroll clamp; handle Back/cancel before popup/menu.
- Paint marks/fill via `m1_sel_paint` and shift row content; hit test rows in select mode; disable menu/activation; `btn_selall` handler; `m1_sel_head` on count changes; pause paging.

- [ ] **Step 4: Run passing test**

Run: `make test TEST=netease/selection_tests,netease/ui_tests LLVM_BIN=/usr/bin LLD_BIN=/usr/bin`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add patch/nepage.c patch/nepage.h test/pod/netease.py
git commit -m "feat(netease): add song list selection mode"
```

---

### Task 7: Batch Download and Like/Unlike actions

**Files:**
- Modify: `patch/nepage.c`, `patch/neplay.c`, `patch/neplay.h` (only if a targeted set-like helper is needed)
- Tests: `test/pod/netease.py` (`selection_tests`, `likes_state_tests`, `download_ui_tests`)

**Interfaces:**
- Produces selection batch state in `np` (marked raw song ids in display order, target like state, pending/completed/failed counters); Download calls `ne_dl_add`; Like/Unlike sequentially calls existing `ne_api_like` path (one in flight), optimistic updates and rollback, cancel/back stops unsent rows and restores them, completion exits selection mode with `Try Again` toast on any failure.

- [ ] **Step 1: Add failing batch tests**

Cover:
- Download marked rows queues in display order, reuses `ne_dl_add`/toasts/limits, exits mode;
- mixed Like/Unlike: target is Unlike only when all marked rows liked, otherwise Like; only differing rows are sent, one at a time via timer; optimistic stars update immediately; failed request rolls back that row while previously succeeded rows stay; completion exits mode; failure toasts `Try Again`;
- Back/× during pending batch cancels unsent rows, restores their visual state, lets in-flight request finish/rollback by existing rules; duplicate actions ignored; logout/kill switch cleanup.

- [ ] **Step 2: Run failing test**

Run: `make test TEST=netease/selection_tests,netease/likes_state_tests,netease/download_ui_tests LLVM_BIN=/usr/bin LLD_BIN=/usr/bin`
Expected: FAIL on missing batch actions.

- [ ] **Step 3: Implement batch actions**

- Download handler builds a bounded ordered row copy of marked rows and calls `ne_dl_add`, toast helper, refresh, exit selection mode.
- Like/Unlike handler computes target over marked rows; stores song ids/current raw rows; optimistic update via existing `np_toggle_like` path; page timer advances one pending request when `ne_like_pending()==0`; track failures/rollback using `np_sync_likes`; cancel clears unsent and restores; toast once at end if failed.

- [ ] **Step 4: Run passing test**

Run: `make test TEST=netease/selection_tests,netease/likes_state_tests,netease/download_ui_tests LLVM_BIN=/usr/bin LLD_BIN=/usr/bin`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add patch/nepage.c patch/nepage.h patch/neplay.c patch/neplay.h test/pod/netease.py
git commit -m "feat(netease): add selection batch download and likes"
```

---

### Task 8: Preview, docs, and branch verification

**Files:**
- Modify: `tools/preview/preview_netease.py`, `docs/modules/netease.md`, `docs/guide.md`
- Tests: `docs`, `netease/ui_tests`, full feature sections

**Interfaces:**
- Consumes all prior tasks; produces preview panels for playlist/album Grid/List, sorted/A-Z list, and selection mode; module/guide documentation describing new behavior and limits.

- [ ] **Step 1: Update preview and docs**

- `preview_netease.py`: draw playlist/album grid vs list, sorted/A-Z sections/rail, navbar sort button, view-sort card, selection marks/bar; update docstring.
- `docs/modules/netease.md` (≤40,000 bytes) and `docs/guide.md`: describe applicable lists, view/sort behavior, A-Z, selection Download/Like/Unlike, reset/persistence limits and isolation.
- Run preview and inspect with `peek.py`.

- [ ] **Step 2: Run feature and collateral tests**

Run: `make test TEST=netease,albums/sort_card_tests,albums/az_tests,songs/open_and_paint_tests,songs/rail_tests,i18n,assets,docs LLVM_BIN=/usr/bin LLD_BIN=/usr/bin`
Expected: PASS.

- [ ] **Step 3: Commit**

```bash
git add tools/preview/preview_netease.py docs/modules/netease.md docs/guide.md test/pod/netease.py
git commit -m "docs: describe NetEase list management UI"
```

- [ ] **Step 4: Full branch verification**

Run: `make dev LLVM_BIN=/usr/bin LLD_BIN=/usr/bin`
Expected: full suite passes and verified dev package is produced. If any section fails, fix and run only failed sections before one final `make dev`.
