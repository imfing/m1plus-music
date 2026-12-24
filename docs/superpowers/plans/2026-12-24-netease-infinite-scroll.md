# NetEase Paginated Lists Infinite Scroll Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make the five NetEase list endpoints that already use `limit`/`offset` fetch subsequent pages on scroll without refreshing the page or clearing loaded rows.

**Architecture:** The existing NetEase API worker parses page metadata (`hasMore`/`more`, raw element count) and computes `next_offset`; the NetEase browse page keeps per-level paging state, requests the next page from its 250 ms timer when near the bottom, appends filtered/deduplicated rows, and paints a loading/error footer.

**Tech Stack:** MIPS C payload (`patch/neparse.c`, `patch/neapi.c`, `patch/nepage.c`), existing NetEase API worker/result queue, Unicorn payload tests (`test/pod/netease.py`).

**Spec:** `docs/superpowers/specs/2026-12-24-netease-infinite-scroll-design.md`

## Global Constraints

- Only the five existing limit/offset scopes are paged: `NE_SCOPE_PLAYLISTS`, `NE_SCOPE_ALBUMS`, `NE_SCOPE_DJ_SUB`, `NE_SCOPE_DJ_HOT`, `NE_SCOPE_DJ_PROGRAMS`.
- Page sizes: 50 for all paginated scopes except `NE_SCOPE_DJ_HOT`, which uses 30.
- Cumulative loaded rows per list remain capped at `NE_ROWS_MAX` (1000); hitting the cap stops more requests and keeps the existing truncated caption behavior.
- Do not add new network paths, threads, hooks, stock calls, widgets, assets, or translation keys.
- All page state and UI operations stay on the UI thread; network and JSON stay on the existing API worker; stale results are rejected by existing generation matching.
- Never modify `VERSION`, `test/golden.sha256`, `docs/history.md`, or the unstaged `AGENTS.md` change.
- Use `make LLVM_BIN=/usr/bin LLD_BIN=/usr/bin test TEST=...`, `make LLVM_BIN=/usr/bin format`; never run `ruff format`. Feature branch commits use explicit paths.

## Review Focus

1. A page shorter than the page size with `hasMore`/`more` true (discover podcasts does this) must keep paging, not mark the list finished.
2. User playlists offset 0 includes an extra specialType 5 liked row; advancing by the raw array length would skip one playlist, so `next_offset` must exclude that extra row.
3. Created/Subscribed filtering can make a page yield zero appended rows while more pages remain; it must auto-request the next page, not show "No Results" or stop.
4. A failed or stale next-page result must preserve loaded rows and scroll position; retry must request the same offset, and Back/close must discard late results.
5. Reaching the 1000-row cap must stop further requests and mark truncation without overflowing the row array.

---

### Task 1: Paged rows API metadata and worker requests

**Files:**
- Modify: `patch/neparse.h`, `patch/neparse.c`
- Modify: `patch/neapi.h`, `patch/neapi.c`
- Modify: `patch/nepage.c` (only the existing `ne_api_rows` call gains offset `0`)
- Test: `test/pod/netease.py` (`parse_tests`, `api_tests`, `review_fix_tests`, struct offsets)

**Interfaces:**
- Produces:
  - `ne_rows_t` gains `int more;` (`-1` unknown, `0` false, `1` true) and `int raw_n;` (raw array elements returned for the page).
  - `int ne_scope_paged(int scope);` (`1` for the five paged scopes).
  - `int ne_api_rows(int scope, const char *id, int offset, unsigned gen);` (replaces the 3-argument signature).
  - `ne_result_t` gains `int next_offset;` after `song_id`; `ne_result_t` layout is 276 bytes: `rows` at 212 (`v,n,truncated,more,raw_n` = 20 bytes), `urls` at 232, `nurls` at 236, `song_id` at 240, `next_offset` at 272.
  - Worker page sizes: `ne_rows_page_limit(scope)` returns 30 for `NE_SCOPE_DJ_HOT`, 50 for the other paged scopes.
- Consumes: existing `ne_parse_rows_uid`, `ne_api_rows` result queue.

- [ ] **Step 1: Add parser metadata fields and paged scope helper in `patch/neparse.h/.c`**

Add to `ne_rows_t` after `truncated`: `int more; int raw_n;`. Declare `int ne_scope_paged(int scope);` and document that paged scopes fill `more`/`raw_n`; initialize `out->more = -1; out->raw_n = 0;` in `ne_parse_rows_uid`, reset `more = -1; raw_n = 0;` in `ne_rows_free`. Add `int raw` to `ne_acc_t` and increment it in `ne_parse_array` once per `pj_next` element before validity filtering. For paged scopes after the array parse, set `out->raw_n = a.raw;` and read top-level booleans `hasMore` then `more` with a helper using `ne_span` (`PJ_M_TRUE` → 1, `PJ_M_FALSE` → 0); leave `-1` when neither exists.

- [ ] **Step 2: Add parser tests for paging metadata**

Update `test/pod/netease.py`: `ROWS_SIZE = 20`; add helper `_rows_meta(m, out)` returning `(_s32(m.word(out + 12)), m.word(out + 16))`. Add assertions in `parse_tests`:
- PLAYLISTS JSON with `"more":true` and 2 playlist rows (one liked specialType 5) → `more == 1`, `raw_n == 2`; same without the boolean → `more == -1`.
- ALBUMS JSON with `"hasMore":true` and 1 row → `more == 1`, `raw_n == 1`; `"hasMore":false` → `more == 0`.
- DJ_HOT JSON with `"hasMore":true` and 1 row → `more == 1`, `raw_n == 1`.
- Non-paged scope leaves `more == -1`, `raw_n == 0`.
- `ne_rows_free` zeroes `n`, `truncated` and clears `more`/`raw_n`.

- [ ] **Step 3: Run parser tests and verify failure**

Run: `make LLVM_BIN=/usr/bin LLD_BIN=/usr/bin test TEST=netease/parse_tests`
Expected: FAIL on missing fields/symbol.

- [ ] **Step 4: Implement worker offset/limit forms, metadata resolution and `next_offset`**

In `patch/neapi.h`, add `int next_offset;` after `song_id`, change `ne_api_rows` signature to `(int scope, const char *id, int offset, unsigned gen)`. In `patch/neapi.c`:
- Add `int offset;` to `ne_job_t`, store/validate `offset >= 0` in `ne_api_rows`.
- Add `ne_rows_page_limit(int scope)` (30 for `NE_SCOPE_DJ_HOT`, 50 otherwise) and a form helper that appends `limit` then `offset` via `ne_u2s` + `ne_form_add`.
- Update the five paged request cases to use the job offset and page limit: PLAYLISTS `uid=<id>&limit=<limit>&offset=<offset>`; ALBUMS, DJ_SUB, DJ_HOT `limit=<limit>&offset=<offset>`; DJ_PROGRAMS `radioId=<id>&limit=<limit>&offset=<offset>`. Leave other scope forms unchanged.
- After row parsing succeeds for paged scopes:
```c
int limit = ne_rows_page_limit(job->scope);
int more = res->rows.more;
if (more < 0) more = res->rows.raw_n >= limit;
if (res->rows.raw_n <= 0) more = 0;
res->rows.more = more ? 1 : 0;
int advance = res->rows.raw_n;
if (job->scope == NE_SCOPE_PLAYLISTS && job->offset == 0 && res->rows.v && res->rows.n > 0 &&
    (res->rows.v[0].flags & NE_ROW_LIKED) && advance > 1)
    --advance;
res->next_offset = job->offset + advance;
```
For non-paged scopes set `res->rows.more = 0; res->rows.raw_n = 0; res->next_offset = 0;`.
- Update the one call in `patch/nepage.c` to pass offset `0`.
- Update test struct constants/helpers: `RES_SIZE = 276`; `api_take` reads `more` at 224, `raw_n` at 228, `urls` at 232/236, `song_id` at 240, `next_offset` at 272, `freed` checks `p==0` and `up==0`. Update all `ne_api_rows` direct test calls (`rows_case`, review tests at ~2510/2517) with the offset before `gen`.

- [ ] **Step 5: Add worker paging tests in `api_tests`**

Extend `rows_case` with `offset=0`, and update existing paged request assertions to the new forms. Add assertions:
- PLAYLISTS offset 50, response `{"code":200,"more":true,"playlist":[... 2 rows ...]}` → request form has `uid=42, limit=50, offset=50`; result `more==1`, `raw_n==2`, `next_offset==52`.
- PLAYLISTS offset 0, response `{"more":true,"playlist":[{"id":9,"specialType":5,...},{"id":1,...},{"id":2,...}]}` → result `next_offset==2` (the liked extra is not counted), `more==1`.
- DJ_HOT offset 25, response `{"hasMore":true,"djRadios":[...1 row...]}` → request `limit=30&offset=25`, result `more==1`, `next_offset==26`.
- ALBUMS offset 0 with 1 row and no boolean → `more==0`, `next_offset==1`; DJ_SUB offset 0 with 1 row no boolean → `more==0`, `next_offset==1`; DJ_PROGRAMS offset 0 with `"more":true` and 1 row → `more==1`, `next_offset==1`, form `radioId=88&limit=50&offset=0`.
- A response whose raw array contains an invalid row and a valid row still advances `next_offset` by raw count 2.

- [ ] **Step 6: Run Task 1 tests**

Run: `make LLVM_BIN=/usr/bin LLD_BIN=/usr/bin test TEST=netease/parse_tests,netease/api_tests,netease/review_fix_tests`
Expected: PASS.

- [ ] **Step 7: Format and commit Task 1**

Run `make LLVM_BIN=/usr/bin format`, then:
```bash
git add patch/neparse.h patch/neparse.c patch/neapi.h patch/neapi.c patch/nepage.c test/pod/netease.py docs/superpowers/specs/2026-12-24-netease-infinite-scroll-design.md docs/superpowers/plans/2026-12-24-netease-infinite-scroll.md
git commit -m "feat: add paged NetEase row requests and metadata"
```

---

### Task 2: Incremental scroll loading in the NetEase page

**Files:**
- Modify: `patch/nepage.c`
- Test: `test/pod/netease.py` (new `paging_tests` section; register in `SECTIONS`)

**Interfaces:**
- Consumes: Task 1 `ne_api_rows(scope,id,offset,gen)`, `ne_rows_t.more/raw_n`, `ne_result_t.next_offset`.
- Produces: `paging_tests(ctx)` section; page state fields on `np`:
  `int page_offset, page_more, page_loading_more, page_error;`
  and static helpers `np_paged_kind(int kind)`, `np_filter_rows(ne_rows_t *rows, int kind)`, `np_append_rows(ne_rows_t *add, int kind)`, `np_request_more(void)`, `np_retry_more(void)`.

- [ ] **Step 1: Write failing `paging_tests` in `test/pod/netease.py`**

Add a scripted route that reads `offset`/`limit` from row requests and returns controlled pages; use `scroll_to`/`m.setword(m.sv + O['SC_YOFF'], ...)` then `page_tick` to trigger. Assertions to include:
- My Music → Created Playlists initial request has `limit=50&offset=0`; with 50 rows and no scroll, a timer tick queues no second request.
- Scrolling near the bottom (`yoffset` within 160 px of content end) then `page_tick` queues offset 50; while pending, painting includes `Loading…`; after `ne_api_step` + `page_tick`, rows append, first page’s painted text remains, `yoffset` stays unchanged, `virtual_h` grows, and loading footer disappears.
- A short page (`raw_n < limit`) with `hasMore:true` keeps `page_more` and loads the next page on the next near-bottom tick; a page with `more:false` stops and no further request is queued.
- A duplicate id in the appended page is skipped while `next_offset` still advances; the row count reflects deduplication.
- Created/Subscribed filtering: a Created list whose offset-0 page contains only subscribed rows and `more:true` auto-requests the next offset on the same timer chain, shows no "No Results", then paints the owned rows from page 2; Subscribed filters the opposite flags similarly.
- Page-2 failure: route returns HTTP 500; existing rows remain painted, scroll offset is unchanged, footer paints `Can't connect`; extra ticks queue no retry; tapping the footer (a view tap outside rows at the footer text y) retries the same offset; success appends and clears the footer.
- Stale result: start page-2 request, press Back (or close/reopen), then complete the old API job; `page_tick` on the root/new level does not append old rows or change the new content.
- Cap: loop pages of 50 rows all claiming `more:true` until 1000 rows are loaded; assert 20 row requests total, the 21st is not queued, `Showing first 1000 tracks` is painted, and further ticks do nothing.
- Non-paged lists (e.g. Daily Recommendations) never issue an offset request beyond page 0.

- [ ] **Step 2: Run paging tests to verify failure**

Run: `make LLVM_BIN=/usr/bin LLD_BIN=/usr/bin test TEST=netease/paging_tests`
Expected: FAIL before the page implementation.

- [ ] **Step 3: Implement page paging state, layout and footer paint**

In `patch/nepage.c`:
- Add `NP_PAGE_NEAR 160` and `NP_FOOTER_H 24`; add the `np` paging fields.
- `np_paged_kind(kind)` is true for `NP_REC_PLAYLISTS`, `NP_POD_SUB`, `NP_POD_HOT`, `NP_POD_PROGRAMS`, `NP_MY_CREATED`, `NP_MY_SUBSCRIBED`, `NP_MY_ALBUMS`.
- `np_load`: reset `page_offset=0`, `page_more=0`, `page_loading_more=0`, `page_error=0`; initial request `ne_api_rows(scope, id, 0, np.gen)`; existing loading/error behavior unchanged.
- `np_update_layout`: compute content end as `rows_top + n*row_h + NP_BOTTOM + (truncated?24:0) + footer_h`, where `footer_h = (np_paged_kind(kind) && (page_loading_more || page_error)) ? NP_FOOTER_H : 0`.
- `np_paint`: when paged and `(page_loading_more || page_error)`, paint with `np.st_sub` at `rows_top + n*row_h + 4 + (truncated?24:0) - off` the text `TR(page_loading_more ? "Loading…" : np_err_key(page_error))`, within 260 px.
- `np_update_status`: suppress `"No Results"` while paged and `(page_more || page_loading_more || page_error)`.

- [ ] **Step 4: Implement result append/error handling and scroll-triggered requests**

- Refactor `np_filter_rows(ne_rows_t *rows, int kind)` to filter a row set; initial handling calls it on `&np.rows`, page handling on `&r->rows`.
- Add `np_append_rows(ne_rows_t *add, int kind)`: capacity `NE_ROWS_MAX - np.rows.n`; skip ids already present in `np.rows` or earlier in the same appended page; allocate a new `ne_row_t` array of `old_n + kept`, copy old then kept rows, free old, update `np.rows.n`; if `np.rows.n >= NE_ROWS_MAX` set `np.rows.truncated = 1` and `np.page_more = 0`.
- `np_handle_rows`: read `more = r->rows.more && r->rows.raw_n > 0` and `next = r->next_offset` before consuming. If `np.page_loading_more`: clear loading/waiting/req_gen; on error set `np.page_error = r->code` without clearing rows; on success clear `page_error`, set `page_offset = next`, `page_more = more`, filter `r->rows`, append, keep `r->rows.v` owned by result for `ne_result_free`; update layout/status/dirty. Initial path keeps existing replace behavior but sets `page_offset=next`, `page_more=more`.
- `np_request_more`: only for paged kind; require `page_more`, `!loading`, `!waiting_kind`, `!page_loading_more`, `!page_error`, `rows.n < NE_ROWS_MAX`; set `waiting_kind=NE_KIND_ROWS`, `req_gen=np.gen`, `page_loading_more=1`; call `ne_api_rows(scope, frame_id, page_offset, np.gen)`; on enqueue failure restore flags and set `page_error`.
- `np_retry_more`: clear `page_error`, call `np_request_more`, update layout/status/dirty. In `np_tap_retry`, if paged and `page_error` call `np_retry_more` before the existing reload/retry logic.
- In `neg_tick`, after result handling and login-state handling, call `np_request_more` when the page is not dirty-blocked and `np_off() + GRID_VIEW_H + NP_PAGE_NEAR >= content_end` (including empty filtered pages so they auto-advance). Mark dirty/layout/status after queueing so the footer paints.
- `np_load`/Back/level changes already drop pending row results by generation; ensure resets clear all paging fields.

- [ ] **Step 5: Run Task 2 tests and existing UI tests**

Run: `make LLVM_BIN=/usr/bin LLD_BIN=/usr/bin test TEST=netease/paging_tests,netease/ui_tests,netease/parse_tests,netease/api_tests,netease/review_fix_tests`
Expected: PASS.

- [ ] **Step 6: Format and commit Task 2**

Run `make LLVM_BIN=/usr/bin format`, then:
```bash
git add patch/nepage.c test/pod/netease.py
git commit -m "feat: load NetEase list pages on scroll"
```

---

### Task 3: Update docs and run full targeted verification

**Files:**
- Modify: `docs/modules/netease.md`, `docs/guide.md`

**Interfaces:**
- Consumes: Task 1/2 behavior; no new registry or test section beyond `netease/paging_tests`.

- [ ] **Step 1: Update module and user docs**

In `docs/modules/netease.md`:
- Endpoint table: update the five rows to document paging (`limit/offset`; page sizes 50/30/50).
- Browsing “Lists” bullet: document near-bottom incremental loading, append without clearing/scroll reset, footer `Loading…` / mapped error retry, filtered-list auto-advance, end/truncated behavior, and that `np_load`/Back still reloads a level from page 0.
- Limits: update list row cap description to cumulative 1000 with paged requests for those five scopes.

In `docs/guide.md` NetEase section: mention long lists load more rows as you scroll near the bottom; loaded rows stay in place, and a failed page can be retried at the bottom.

- [ ] **Step 2: Run docs and targeted tests**

Run: `make LLVM_BIN=/usr/bin LLD_BIN=/usr/bin test TEST=docs` (expected: only the two known pre-existing failures: missing `2ef3283a` commit and the waived 63 KB spec budget).
Run: `make LLVM_BIN=/usr/bin LLD_BIN=/usr/bin test TEST=netease,nowplaying,bigcover,queuepage,minibar,vinyl,lockscreen,playmore,onlineartpage,sbsrc,pcnet,scrobup,radio,menu,i18n,assets,rows,lyrics,demo_diff,settings`
Expected: PASS.

- [ ] **Step 3: Final `make dev` and commit**

Ensure no other `tools/check.py --dev` process is running, then run `make LLVM_BIN=/usr/bin LLD_BIN=/usr/bin dev`. Expected: all new tests pass; only the five known pre-existing failures remain (docs two assertions, navbars, bootlogo, cardrun, webapi).
```bash
git add docs/modules/netease.md docs/guide.md
git commit -m "docs: describe NetEase list paging"
```
