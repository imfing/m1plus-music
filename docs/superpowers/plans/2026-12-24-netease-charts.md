# NetEase Charts Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add NetEase Cloud Music charts to the logged-in browse flow using the approved Approach A: root **Charts** → category page (**Official Charts** / **Other Charts**) → chart list → existing playlist tracks page.

**Architecture:** Add one non-paged row scope, `NE_SCOPE_TOPLIST`, backed by `POST /api/toplist` with an empty form. Parse the top-level `list[]` into existing `NE_ROW_PLAYLIST` rows and classify on the UI thread: `NP_CHART_MAIN` keeps four fixed official IDs in fixed order; `NP_CHART_OTHER` excludes those IDs and preserves API order. Chart rows push the existing `NP_PLAYLIST_TRACKS` level.

**Tech Stack:** MIPS C payload (`patch/neparse.c`, `patch/neapi.c`, `patch/nepage.c`), existing NetEase API worker/result queue, Unicorn payload tests (`test/pod/netease.py`), i18n string tables (`tools/pod_i18n.py`).

**Spec:** `docs/superpowers/specs/2026-12-24-netease-charts-design.md`

## Global Constraints

- Use the approved Approach A flow: logged-in root **Charts** → category page with **Official Charts** and **Other Charts** → chart list → existing chart songs page.
- Official main charts are exactly these IDs in this order: `19723756` (飙升榜), `3779629` (新歌榜), `2884035` (原创榜), `3778678` (热歌榜). **Other Charts** contains every remaining `/api/toplist` `list` entry in API order.
- Do not include `artistToplist` (“云音乐歌手榜”).
- `NE_SCOPE_TOPLIST` is non-paged: `ne_scope_paged` must remain true only for the existing five scopes (`NE_SCOPE_PLAYLISTS`, `NE_SCOPE_ALBUMS`, `NE_SCOPE_DJ_SUB`, `NE_SCOPE_DJ_HOT`, `NE_SCOPE_DJ_PROGRAMS`). No `limit`/`offset` fields or infinite-scroll footer on chart lists.
- Append `NE_SCOPE_TOPLIST` after `NE_SCOPE_SONG_DETAILS`; do not renumber existing scopes (tests hard-code values `1..11`).
- Reuse existing row widgets, icons, cover cache, API request/result kinds and playlist-detail playback; add no new thread, hook, stock change, asset, persistent setting or chart cache.
- Chart list rows reuse `NE_ROW_PLAYLIST`/`ne_row_t` with `name` → title, `updateFrequency` → sub, `coverImgUrl` → art; `NE_ROWS_MAX` (1000) remains the cap.
- Logged-in root row order is Recommendation, Charts, Podcasts, My Music, Audio Quality; the logged-out root is unchanged.
- Never modify `VERSION`, `test/golden.sha256`, `docs/history.md`, or the unstaged `AGENTS.md` change; never stage `AGENTS.md`.
- Run direct Python with `uv run --locked python -I`; use `make LLVM_BIN=/usr/bin LLD_BIN=/usr/bin ...`; never run `ruff format`.

## Review Focus

1. `np_chart_main` filtering must produce the fixed official order even when `/api/toplist` returns entries scrambled, duplicated or partially present; `np_chart_other` must preserve API order and exclude all four official IDs.
2. Chart list rows are two-line list rows (cover, name, update frequency) and are not track rows: no Play/Shuffle pills or row `...` menu until a chart is opened.
3. `NE_SCOPE_TOPLIST` must show Loading / mapped error with status-line retry / No Results and never trigger paging, a footer, `limit`/`offset`, or a second request on scroll.
4. The chart category page is static and makes no API request. Chart lists request `/api/toplist` on entry and reload on Back, preserving their previous scroll offset after results arrive.
5. Result generations and login/logout reset behavior stay unchanged; a chart request started before Back/logout must not paint into the new level/root.
6. Cover URLs obey the existing bounded URL rule; over-long or non-http(s) covers become empty art while the row survives. Missing `id` or `name` skips that chart.

---

### Task 1: Add `NE_SCOPE_TOPLIST` parser and row mapping

**Files:**
- Modify: `patch/neparse.h`, `patch/neparse.c`
- Test: `test/pod/netease.py` (`parse_tests`)

**Interfaces:**
- Produces `NE_SCOPE_TOPLIST` (value `12`) in `patch/neparse.h`; `ne_scope_paged(NE_SCOPE_TOPLIST)` returns `0`.
- Produces `ne_parse_rows_uid(NE_SCOPE_TOPLIST, json, len, out, uid)` support: reads top-level `"list"` array, maps valid entries to `NE_ROW_PLAYLIST` rows, ignores `"artistToplist"`.
- `ne_rows_t` metadata for the non-paged scope remains `more == -1`, `raw_n == 0` from the parser, cleared by `ne_rows_free`.

- [ ] **Step 1: Write failing parser tests in `parse_tests`**

Add cases near the existing row-scope cases in `test/pod/netease.py`:
- Export fixtures with top-level `list` entries containing numeric and string IDs, `name`, `updateFrequency`, `coverImgUrl`, plus an `artistToplist` object. Assert order and fields:
  - `kind == NE_ROW_PLAYLIST`, `id`, `title == name`, `sub == updateFrequency`, `art == coverImgUrl`.
  - A string ID is preserved; an entry with no `updateFrequency` has `sub == ''`.
- Invalid entries:
  - Missing `id` or missing/empty `name` is skipped.
  - `coverImgUrl` that is `ftp://...` or is too long (use `https://img/` plus more than `NE_ART` characters) keeps the row with `art == ''`; a `picUrl` must not substitute for `coverImgUrl`.
- Empty `list: []` returns success with zero rows; missing `list` or malformed JSON returns `0` and frees partial rows.
- 1001 valid chart entries parse to 1000 rows with `truncated == 1` (use a generated JSON array).
- `_rows_meta(m, out) == (-1, 0)` for this non-paged scope.

- [ ] **Step 2: Run parser tests and verify failure**

Run: `make LLVM_BIN=/usr/bin LLD_BIN=/usr/bin test TEST=netease/parse_tests`
Expected: FAIL because `NE_SCOPE_TOPLIST`/toplist parsing is not implemented or unknown scope returns failure.

- [ ] **Step 3: Implement the scope, row parser and dispatch**

In `patch/neparse.h`, append `NE_SCOPE_TOPLIST` after `NE_SCOPE_SONG_DETAILS` without changing existing enum values. Keep `ne_scope_paged`'s five-scope condition unchanged.

In `patch/neparse.c`:
- Add a static forward declaration for the existing `ne_url_ok(const char *url, unsigned len)` before the row helpers (or move its definition before them), so the chart row helper can validate `coverImgUrl`.
- Add `ne_chart_row(const char *o, unsigned ol, ne_row_t *r)` next to the other row helpers:
  - zero `*r`, set `kind = NE_ROW_PLAYLIST`;
  - require `ne_id(o, ol, "id", r->id, sizeof r->id)` and non-empty `ne_str(o, ol, "name", r->title, sizeof r->title)`; otherwise return `0`;
  - copy `updateFrequency` into `r->sub`;
  - inspect `coverImgUrl` with `ne_span` before copying: only for `PJ_M_STRING` whose raw string length is less than `NE_ART` (subtract the two quotes from the span length), copy it into `r->art` and clear `r->art[0]` unless `ne_url_ok(r->art, ne_len(r->art))` accepts it. Do not read `picUrl`.
- In `ne_parse_array`, add a `scope == NE_SCOPE_TOPLIST` branch calling `ne_chart_row(ev, el, &r)`.
- In `ne_parse_rows_uid`, add a `scope == NE_SCOPE_TOPLIST` branch using `ne_arr(j, n, "list", &arr, &al)` and `ne_parse_array(scope, arr, al, &a) > 0`. Missing `list` stays failure; empty array succeeds. Do not inspect `artistToplist`.

- [ ] **Step 4: Run parser tests to verify pass**

Run: `make LLVM_BIN=/usr/bin LLD_BIN=/usr/bin test TEST=netease/parse_tests`
Expected: PASS.

- [ ] **Step 5: Format and commit Task 1**

Run `make LLVM_BIN=/usr/bin LLD_BIN=/usr/bin format`, then:
```bash
git add patch/neparse.h patch/neparse.c test/pod/netease.py docs/superpowers/specs/2026-12-24-netease-charts-design.md docs/superpowers/plans/2026-12-24-netease-charts.md
git commit -m "feat: parse NetEase chart list rows"
```

---

### Task 2: Add `/api/toplist` worker request and result tests

**Files:**
- Modify: `patch/neapi.c`
- Test: `test/pod/netease.py` (`api_tests`)

**Interfaces:**
- `ne_api_rows(NE_SCOPE_TOPLIST, NULL, 0, gen)` enqueues the existing `NE_KIND_ROWS` job, sends `POST https://interface.music.163.com/api/toplist` with an empty form, and returns a `NE_KIND_ROWS` result with parsed rows.
- Non-paged result metadata from the worker: `rows.more == 0`, `rows.raw_n == 0`, `next_offset == 0`.

- [ ] **Step 1: Write failing worker tests in `api_tests`**

Using `rows_case`, add a `NE_SCOPE_TOPLIST` case with a chart `list` containing official and non-official entries. Assert:
- result rows preserve API order and map `id`/`name`/`updateFrequency`/`coverImgUrl`;
- `res['more'] == 0`, `res['raw_n'] == 0`, `res['next_offset'] == 0`;
- the first request URL is exactly `https://interface.music.163.com/api/toplist`, `form_dict(req) == {}` (`req['form'] == []`), `cookie_in(req).get('MUSIC_U') == 'token'`, `hdr(req, 'Referer') == 'https://music.163.com'`, and `req['url'].startswith('https://')`.
Add error cases using `api_m`/`api_take` directly:
- response body `{"code":301}` yields result `code == NE_AUTH` and frees rows;
- response body `{"code":200}` (missing `list`) yields result `code == NE_ERR` and frees rows.
- Keep the existing API assertions, including the five paged forms, unchanged.

- [ ] **Step 2: Run API tests and verify failure**

Run: `make LLVM_BIN=/usr/bin LLD_BIN=/usr/bin test TEST=netease/api_tests`
Expected: FAIL on the unknown `/api/toplist` scope.

- [ ] **Step 3: Add the request case in `ne_rows_request`**

In `patch/neapi.c`, inside the `switch (job->scope)` in `ne_rows_request`, add before `default:`:
```c
case NE_SCOPE_TOPLIST:
    ne_copy(path, sizeof path, "/api/toplist", ne_strlen("/api/toplist"));
    form[0] = 0;
    break;
```
Keep the existing `ne_scope_paged` after-parse branch unchanged; the existing `else` already resets non-paged metadata to `more = 0`, `raw_n = 0`, `next_offset = 0`.

- [ ] **Step 4: Run API tests to verify pass**

Run: `make LLVM_BIN=/usr/bin LLD_BIN=/usr/bin test TEST=netease/api_tests`
Expected: PASS.

- [ ] **Step 5: Format and commit Task 2**

Run `make LLVM_BIN=/usr/bin LLD_BIN=/usr/bin format`, then:
```bash
git add patch/neapi.c test/pod/netease.py
git commit -m "feat: fetch NetEase chart lists"
```

---

### Task 3: Add chart pages, root entry, filtering, navigation and translations

**Files:**
- Modify: `patch/nepage.c`
- Modify: `tools/pod_i18n.py`
- Test: `test/pod/netease.py` (new `charts_tests` section; update `SECTIONS` and existing root assertion)

**Interfaces:**
- New page kinds in `patch/nepage.c`: `NP_CHART_L1` (static category page), `NP_CHART_MAIN`, `NP_CHART_OTHER` (API chart lists).
- Root row id `"charts"` with title `TR("Charts")` and existing icon `pod_ic_lsstats`.
- Category rows ids `"chart_main"` (`TR("Official Charts")`, icon `pod_ic_lsstats`) and `"chart_other"` (`TR("Other Charts")`, icon `pod_ic_playlists`).
- `np_scope_for` maps `NP_CHART_MAIN` and `NP_CHART_OTHER` to `NE_SCOPE_TOPLIST`; `np_frame_id` returns NULL for both.
- `np_filter_rows` handles `NP_CHART_MAIN` fixed order and `NP_CHART_OTHER` exclusion; `np_activate_row` pushes `NP_PLAYLIST_TRACKS` with chart title/id.

- [ ] **Step 1: Add i18n keys**

In `tools/pod_i18n.py`, in the `TEXT.update` NetEase browse block near `Recommendations`/`My Music`, add these complete `_t` rows (key, then 12 locale columns in `_L` order):
```python
_t('Charts', '排行榜', '排行榜', 'ランキング', '차트', 'Classements', 'Ranglisten', 'Listas', 'Classifiche', 'ชาร์ต', 'Listy', 'Чарты', 'Чарти'),
_t('Official Charts', '官方主榜', '官方主榜', '公式ランキング', '공식 차트', 'Classements officiels', 'Offizielle Charts', 'Listas oficiales', 'Classifiche ufficiali', 'ชาร์ตทางการ', 'Oficjalne listy', 'Официальные чарты', 'Офіційні чарти'),
_t('Other Charts', '其他榜单', '其他榜單', 'その他のランキング', '기타 차트', 'Autres classements', 'Weitere Charts', 'Otras listas', 'Altre classifiche', 'ชาร์ตอื่น ๆ', 'Inne listy', 'Другие чарты', 'Інші чарти'),
```
Ensure every non-English text differs from its English key where the i18n test expects a real translation (German `Charts` uses `Ranglisten`).

- [ ] **Step 2: Write failing `charts_tests` UI tests**

Add `def charts_tests(ctx):` to `test/pod/netease.py` and register it in `SECTIONS`. Add a chart-aware scripted route helper (for example `_charts_route(state=None)` that wraps `_page_route`):
- `/api/toplist` returns a fixture with the four official entries scrambled among several non-official entries plus `artistToplist`; include a missing `updateFrequency` on one non-official entry.
- Let tests override the toplist response or fail the next request through a mutable `state` dict; record toplist request forms/counts.
- `/api/v6/playlist/detail` continues to use the existing `_page_route` responses.

Cover these assertions:
1. **Root placement/state:** logged-in root paints `Recommendations`, `Charts`, `Podcasts`, `My Music`, `Audio Quality` in that top-to-bottom order (use `text_y`); unlogged root still paints only `Audio Quality` and no `Charts`.
2. **Static category page:** tapping `Charts` paints `Official Charts` then `Other Charts`; it adds no API request and a `page_tick`/`ne_api_step` does not run a job. Tapping a category row shows `Loading…` and the spinner before the worker runs.
3. **Official main list:** after stepping the worker and `page_tick`, paint order is `飙升榜`, `新歌榜`, `原创榜`, `热歌榜` (fixed order despite scrambled API input); update frequencies are painted; non-official names and `云音乐歌手榜` are absent; status is hidden. Assert the request was `/api/toplist` with no `limit`/`offset` form fields, and a scroll-to-bottom + `page_tick` queues no further request or footer. Verify the row cover URL is passed through the existing cover path (for example the queued cover request uses `?param=250y250`).
4. **Other list/order/non-paging:** Back to the category page and open `Other Charts`; after the new `/api/toplist` result, non-official rows paint in API order, official names are absent, and a missing frequency paints no subtext error. Scrolling to the bottom and ticking queues no second request and paints no footer.
5. **Chart → songs:** tap a chart row, assert `NP_PLAYLIST_TRACKS` loading then `/api/v6/playlist/detail` with `id=<chart id>&n=1000`, the song rows paint, Play/Shuffle pills appear, a track tap calls `ne_play_start` for that row, and the existing row `...` / Like request still works for the chart songs level.
6. **Back and scroll:** on `Other Charts`, scroll to a non-zero offset (enough fixture rows to make it scrollable), tap a row, then `btn_return` from songs → chart list (reload `/api/toplist`, then restore the saved scroll offset after the result), `btn_return` → category page, `btn_return` → root. Assert no stale rows leak across levels.
7. **Empty/error/retry:** a toplist response with `"list": []` paints `No Results` and does not page. A `{"code":301}` response paints `Could not sign in`; tapping the status line queues a fresh `/api/toplist` request, and a successful retry replaces it with chart rows. A malformed/missing `list` maps to `Can't connect` the same way.
8. **Stale/generation and login switch:** queue an official-list request, press Back to the category page before stepping it, then run the old job and `page_tick`; the category page must remain painted with no chart rows. Separately, while on a chart page/logged-in root, run a logout result and `page_tick`; the page resets to the unlogged root with no `Charts` entry.

Also update the existing `ui_tests` root assertion/comment to expect the five-row logged-in root including `Charts` (keep unlogged assertions unchanged).

- [ ] **Step 3: Run charts tests and verify failure**

Run: `make LLVM_BIN=/usr/bin LLD_BIN=/usr/bin test TEST=netease/charts_tests,netease/ui_tests`
Expected: FAIL because the chart pages/navigation/filtering do not exist yet.

- [ ] **Step 4: Implement chart page kinds and root entry in `patch/nepage.c`**

- Add `NP_CHART_L1`, `NP_CHART_MAIN`, `NP_CHART_OTHER` to the page-kind enum after `NP_ALBUM_TRACKS` (do not reorder existing kinds).
- Add helper `static int np_is_chart_list_kind(int k) { return k == NP_CHART_MAIN || k == NP_CHART_OTHER; }`.
- Include `np_is_chart_list_kind(kind)` in `np_row_two_lines` and `np_row_h` (chart list rows are `NP_TRACK_H`/`LIST_ROW_H` two-line rows). Add it to the `No Results` predicate in `np_update_status` alongside track/API menu kinds. Do not add chart kinds to `np_is_api_menu_kind` or `np_is_track_kind`.
- In `np_build_root_rows`, set logged count to `5`; keep row 0 as `rec`, insert row 1 id `charts`, title `TR("Charts")`, art `pod_ic_lsstats`; shift `pod`, `my`, and `quality` to rows 2, 3, 4. Logged-out branch stays one `quality` row.
- In `np_build_l1_rows`, make the row count 2 for `NP_CHART_L1` and add a branch before the My Music fallback:
  - row 0 id `chart_main`, title `TR("Official Charts")`, art `pod_ic_lsstats`;
  - row 1 id `chart_other`, title `TR("Other Charts")`, art `pod_ic_playlists`;
  - the final loop sets both rows `kind = NE_ROW_PLAYLIST`.
- In `np_load`, include `f->kind == NP_CHART_L1` in the static L1 branch that calls `np_build_l1_rows` and does not request an API list.
- In `np_scope_for`, add `case NP_CHART_MAIN: case NP_CHART_OTHER: return NE_SCOPE_TOPLIST;`.
- In `np_activate_row`:
  - root branch: if logged and `row->id` is `"charts"`, `np_push(NP_CHART_L1, 1, "Charts", "")`;
  - `NP_CHART_L1` branch: `chart_main` pushes `NP_CHART_MAIN` with title `"Official Charts"`; otherwise `chart_other` pushes `NP_CHART_OTHER` with title `"Other Charts"`;
  - chart list branch before API-menu handling: `np_push(NP_PLAYLIST_TRACKS, 0, row->title, row->id)`.

- [ ] **Step 5: Implement chart row filtering**

In `np_filter_rows`, after the early return and before the existing created/subscribed flag filter:
- Add `static int np_main_chart_rank(const char *id)` mapping the four fixed IDs to ranks `0..3` and other IDs to `-1`.
- For `NP_CHART_MAIN`, compact/reorder in place using the swap algorithm:
  - `out = 0`; for rank `0..3`, search `rows->v[out..rows->n-1]` for a row whose rank matches; if found, swap it to `rows->v[out]` and increment `out`; finally set `rows->n = out`.
  - This preserves fixed order, handles missing/duplicate official entries, and works without allocating.
- For `NP_CHART_OTHER`, compact in place keeping rows whose `np_main_chart_rank(id) < 0` in first-seen API order, then set `rows->n = out`.
- Leave the existing created/subscribed filtering path unchanged for other list kinds.

- [ ] **Step 6: Run charts, UI and i18n tests to verify pass**

Run: `make LLVM_BIN=/usr/bin LLD_BIN=/usr/bin test TEST=netease/charts_tests,netease/ui_tests,i18n`
Expected: PASS.

- [ ] **Step 7: Format and commit Task 3**

Run `make LLVM_BIN=/usr/bin LLD_BIN=/usr/bin format`, then:
```bash
git add patch/nepage.c tools/pod_i18n.py test/pod/netease.py
git commit -m "feat: add NetEase chart browsing pages"
```

---

### Task 4: Update docs/preview, verify the full branch and rebuild the release

**Files:**
- Modify: `docs/modules/netease.md`
- Modify: `docs/guide.md`
- Modify: `tools/preview/preview_netease.py` (reflect the five-row logged-in root and draw chart category/list preview panels)
- Test/verify: `test/pod/netease.py`, docs/i18n checks, release artifact

- [ ] **Step 1: Update `docs/modules/netease.md`**

Update the endpoint table with a row for charts:
- `/api/toplist` — no form fields; top-level `list[]` maps to playlist rows with `id`, `name`, `updateFrequency`, `coverImgUrl`; `artistToplist` is ignored; non-paged.

Update the parsing/browsing text:
- mention `NE_SCOPE_TOPLIST`, non-paged single request, 4 fixed official IDs and fixed order, other entries keep API order, invalid id/name skipped, invalid cover becomes empty art, cap 1000;
- describe the logged-in root **Charts** row between **Recommendations** and **Podcasts**, the static category page, chart list loading/empty/error retry, no paging footer, row tap reusing the existing playlist tracks page/playback/likes, Back reloads chart list and restores its offset;
- note `artistToplist` is not shown and no chart cache/automatic refresh exists.

Update `docs/modules/netease.md` "Limits and known limitations" if needed to mention chart lists are non-paged and use `/api/toplist` once per entry.

- [ ] **Step 2: Update `docs/guide.md`**

In the NetEase section's browsing paragraph, add **Charts** to the logged-in browsing sequence: **Charts** → **Official Charts** / **Other Charts** → chart list → tap a chart to play its songs. Keep the existing streaming/offline/library/no-proxy wording intact and avoid duplicating text.

- [ ] **Step 3: Update the NetEase preview**

In `tools/preview/preview_netease.py`:
- add the logged-in root row (`Charts`, `pod_ic_lsstats`) between `Recommendations` and `Podcasts`;
- add preview helpers/panels for the chart category page and a chart list showing chart name and update frequency (with covers), and include them in the generated `netease-*.png` panels; update the module docstring panel list.
- Run `make preview` (uses the built tree) and visually check the generated chart/root previews with `tools/peek.py` if trimming/inspection is needed.

- [ ] **Step 4: Format and run focused tests**

Run:
```bash
make LLVM_BIN=/usr/bin LLD_BIN=/usr/bin format
make LLVM_BIN=/usr/bin LLD_BIN=/usr/bin test TEST=netease/parse_tests,netease/api_tests,netease/charts_tests,netease/ui_tests,i18n
make LLVM_BIN=/usr/bin LLD_BIN=/usr/bin test TEST=docs
```
Expected: NetEase/i18n tasks pass. `docs` may report only the pre-existing branch baseline failures (`docs/recipes.md: commit 2ef3283a exists` and the waived spec byte-budget failure); do not fix unrelated baseline failures and report any new failure.

- [ ] **Step 5: Run one final `make dev`**

After the last edit, run:
```bash
make LLVM_BIN=/usr/bin LLD_BIN=/usr/bin dev
```
Report the full result. Known unrelated baseline failures observed on this branch before this feature (`docs` bad commit/waived spec budget, `navbars`, `bootlogo`, `cardrun`, `webapi`) should be reported as pre-existing if still present; fix any failure caused by charts before rerunning once.

- [ ] **Step 6: Rebuild and verify the release package**

Run:
```bash
uv run --locked python -I tools/build.py
uv run --locked python -I tools/fwtool.py verify out/M1Plus-V2.1-1.13.0-release-update.bin
```
Record the artifact path, byte size, verified result and SHA-256 in the final report.

- [ ] **Step 7: Commit docs/preview and finalize explicitly**

Stage only the intended files (never `AGENTS.md`, `VERSION`, `test/golden.sha256`, or `docs/history.md`):
```bash
git add docs/modules/netease.md docs/guide.md tools/preview/preview_netease.py
git commit -m "docs: describe NetEase charts"
```
If any test-driven fixes changed C/test files after Task 3, stage those explicit paths in the same feature commit series. Finish with the release rebuild/verification result and a concise status summary.
