# NetEase Search Categories and Root Search Entry Implementation Plan

> **For agent:** Execute task by task with TDD, targeted tests and explicit-path commits. Design source: `/home/deploy/Workspace/m1plus-music/docs/superpowers/specs/2026-12-25-netease-ui-management-design.md` section 3, overridden by the user's UI decisions below.

**Goal:** Implement NetEase search categories (Songs / Playlists / Albums / Artists) on the existing search results page, and replace the navbar Search glass button with a logged-in Root menu row `Search` between `Artists` and `Podcasts`.

**Architecture:** Keep the single `NE_SCOPE_*` row pipeline and `ne_parse_rows` pure parser. Add three search scopes next to `NE_SCOPE_SEARCH` for Playlists/Albums/Artists, with `/api/search/get` `type` mapped from scope, category-specific row parsers and `result.*` arrays. In `nepage.c`, store the selected category in `np_frame_t`, map frame category to scope, include it in the list-cache id, paint/hit-test a wrapped chip row using the existing `label_chip_on`/`label_chip_off` styles and `np_art_layout_group`, and route taps by row kind to existing playlist/album/artist pages.

**User decisions (override design where they differ):**
- Add a logged-in Root row `Search` between `Artists` and `Podcasts`. Do not add a logged-out Root Search row.
- Do not use the navbar Search button anywhere; remove it from `m1plus_nemusic` asset and payload (`btn_search` is gone). Keep `...` and Now Playing in the navbar capsule with the `...` at x 214 (as the Artists page).
- Search results page keeps the existing `...` popup actions, chips, categories and per-category cache/paging/errors; only Songs shows Play/Shuffle and song playback/download actions.
- Scope is section 3 only (not view/sort, selection mode, Play Next/After).

**Tech stack/toolchain:** C payload (`patch/neparse.c`, `patch/neapi.c`, `patch/nepage.c`), Python assets (`tools/pod_ui.py`, `tools/preview/preview_netease.py`), Unicorn tests (`test/pod/netease.py`), docs (`docs/modules/netease.md`, `docs/guide.md`). Run tools via `uv run --locked python -I`; make commands pass `LLVM_BIN=/usr/bin LLD_BIN=/usr/bin` in this worktree.

---

## Task 1: Search-category API scopes and parsers

**Files:**
- `patch/neparse.h`, `patch/neparse.c`
- `patch/neapi.c`
- `test/pod/netease.py`

**Interfaces/constants:**
- Add scopes after `NE_SCOPE_SEARCH`:
  `NE_SCOPE_SEARCH_PLAYLISTS`, `NE_SCOPE_SEARCH_ALBUMS`, `NE_SCOPE_SEARCH_ARTISTS` (values 17, 18, 19).
- `ne_parse_rows` / `ne_parse_rows_uid` for each search scope:
  - arrays: `result.playlists[]`, `result.albums[]`, `result.artists[]`; existing `NE_SCOPE_SEARCH` stays `result.songs[]`.
  - row kinds: `NE_ROW_PLAYLIST`, `NE_ROW_ALBUM`, `NE_ROW_ARTIST`; existing Songs stays `NE_ROW_SONG`.
  - paging boolean from `result.hasMore` / `result.more` for all search scopes.
- New parser helpers in `neparse.c`:
  - `ne_search_playlist_row`: id, name, sub from `creator.nickname` (fallback track count string when creator missing), art from `coverImgUrl` then `picUrl` via `ne_cover_url`; kind playlist, flags 0.
  - Reuse `ne_album_row`, extend cover fallback to `coverImgUrl` after `picUrl`.
  - Reuse `ne_artist_row` (id/name/alias joined `, `/img1v1Url then picUrl).
  - Invalid rows skipped; existing truncation/cap behavior unchanged.
- `ne_scope_paged` includes the three new search scopes.
- `neapi.c`: `ne_rows_request` maps scope to `/api/search/get` form fields `s=<query>`, `type=1|1000|10|100`, `limit=50`, `offset=<offset>` (in that order); `ne_scope_known` covers new scopes because they follow `NE_SCOPE_SEARCH`.

**TDD tests in `test/pod/netease.py`:**
- Update scope constants to 13..19 and add search scope names.
- API: for each of the four scopes, queue `ne_api_rows(scope, "周 杰伦", 50, gen)`, inspect URL/form (`s`, `type`, `limit`, `offset`) and parsed rows/more/next_offset; test Playlists `coverImgUrl` + `creator.nickname`, Albums `coverImgUrl` + artist, Artists alias + `img1v1Url`; invalid rows skipped.
- Parser: missing/empty expected array returns 0/1 for each search scope with empty array; existing songs test retained.

**Verification:** `make test TEST=netease/search_tests LLVM_BIN=/usr/bin LLD_BIN=/usr/bin`.

**Commit:** `feat(netease): parse search category rows`.

---

## Task 2: Root Search row, remove navbar Search

**Files:**
- `tools/pod_ui.py` (`build_nemusic_page`)
- `patch/nepage.c`
- `test/pod/netease.py`
- `tools/preview/preview_netease.py` (root/nav portion)

**Implementation:**
- `build_nemusic_page`: use `navbar(page.title, more_left=True)` (no `search=True`); let the navbar title end at `NAV_VIEW_X` (156 px) and stop overriding `btn_more` with the middle-piece glyph; keep the large title at 296 px.
- `nepage.c`: remove `btn_search` lookup/binding/show and `grid_title_end(..., NAV_CF_X)`; use title right edge `NAV_VIEW_X` in `np_set_title`/`nemusic_open`. Keep `np_open_search()` for the Root row.
- `np_build_root_rows`:
  - Logged in: 7 + optional Downloads rows: Recommendations, Charts, Artists, Search, Podcasts, My Music, [Downloads], Cached Songs. Search row: id `"search"`, title `TR("Search")`, art `"pod_ic_search"`.
  - Logged out: unchanged (Downloads optional, Cached Songs only; no Search).
- `np_activate_row`: Root row id `"search"` calls `np_open_search()` (also available independently of logged-in branch handling).
- `test/pod/netease.py`: add `pod_ic_search` to `NE_ICON_NAMES`; remove `btn_search` from `PAGE_NAMES`; update `ui_tests` asset/navbar/title-width expectations, root row order/icon counts (7 logged-in, unchanged logged-out), long-title fit; update `search_tests` to open search from Root row and verify no navbar Search.
- Preview root: remove navbar search glass, add Search row in logged-in root.

**Verification:** `make test TEST=netease/search_tests,netease/ui_tests LLVM_BIN=/usr/bin LLD_BIN=/usr/bin`.

**Commit:** `feat(netease): move search entry to root menu`.

---

## Task 3: Search result category chips, state, cache, navigation and paging

**Files:**
- `patch/nepage.c`
- `test/pod/netease.py`

**Model:**
- `np_frame_t`: add `int search_cat;` (0 Songs, 1 Playlists, 2 Albums, 3 Artists). Default 0 on new search frame; preserved on Back.
- Constants/keys: `NP_SEARCH_CAT_N = 4`, keys `{"Songs", "Playlists", "Albums", "Artists"}`; reuse `np_art_layout_group` (`fill=1`, pack pad 4) with hidden 16 px chip styles. Store layout arrays and row count in `np`.
- Add `np_search_scope(cat)` mapping to `NE_SCOPE_SEARCH`, `*_PLAYLISTS`, `*_ALBUMS`, `*_ARTISTS`; add `np_scope_for_frame(const np_frame_t *)`; use it in `np_cache_key_frame` and all request/refresh/paging paths. `np_paged_kind` true for `NP_SEARCH_RESULTS`.
- Cache key for search results: `id=search-<songs|playlists|albums|artists>-<fnv1a32(query)>`, public (no uid), with scope also distinguishing categories.
- `np_rows_top(NP_SEARCH_RESULTS)`: `NP_ART_BAR_Y + search_rows * NP_ART_BAR_PITCH + 2`; paint chips at `NP_ART_BAR_Y` (54), pitch 28, height 26, selected `#2C2C2E` fill and `label_chip_on`, unselected `label_chip_off`, same measure/wrap as Artists; hit-test chips before rows.
- `np_search_cat_pick(cat)`: ignore same; set frame `search_cat`, call `np_load(0)` (clears rows/page state, drops old generation, offset 0, restores per-category cache or shows Loading; normal error/retry/empty rules).
- Row rendering:
  - Search results remain 64 px two-line cover rows with chevron for non-song rows; Songs row menu/dots/likes unchanged.
  - Play/Shuffle visible only when results category is Songs and rows exist/loaded without error; hidden for other categories and `np_play_pill` refuses non-Songs.
  - `...` popup remains; Download action only offered for Songs results (or other existing track pages).
  - `np_update_status` shows `No Results` for empty search categories, Loading/spinner for loading, mapped error/retry.
- `np_activate_row` on `NP_SEARCH_RESULTS`:
  - Playlists -> `np_push(NP_PLAYLIST_TRACKS, 0, title, id)`.
  - Albums -> `np_push(NP_ALBUM_TRACKS, 0, title, id)` (not from My Albums).
  - Artists -> `np_push(NP_ART_L1, 0, title, id)`.
  - Songs -> existing `ne_play_start`; Back restores search frame category + scroll via cache.
- Update `np_open_search`/`np_search_done` search frame reset `search_cat = 0`; compute chip layout after styles are available (open/load).

**TDD tests in `search_tests` (and related):**
- Open logged in -> tap Root Search -> keyboard -> query; chips `Songs Playlists Albums Artists` at top, default selected Songs pill/style, rows start below chips; Songs Play/Shuffle visible.
- Tap Playlists/Albums/Artists chips: clears old rows, shows Loading/spinner, request form has `type=1000/10/100`, parsed row kinds; Play/Shuffle hidden for non-Songs; only Songs shows Download in `...`.
- Subpage/Back: tap playlist/album/artist row opens existing respective page (requests/rows), Back restores search category selected and cached scroll.
- Per-category cache keys (`id=search-<category>-<hash>`), distinct across categories, public no uid; fresh cache restore on switch/back; paging per category offset 50 with matching `type`; duplicates skipped; error shows mapped status and retry repeats same type/offset; empty shows No Results.
- Chips wrap/measure with long labels (like artist chip tests): x 5..315, 26 px high, no overlap, selected pill fill, styles without paint mutation.
- Update existing search starred row / favorites tests to use Root Search row and logged-in page; logged-out root still no Search.
- Preview: add search Songs and Playlists category panels (chips, rows, pills only on Songs) and update preview docstring.

**Verification:** `make test TEST=netease/search_tests,netease/ui_tests,netease/favorites_ui_tests,netease/artist_ui_tests LLVM_BIN=/usr/bin LLD_BIN=/usr/bin`.

**Commit:** `feat(netease): add search result categories`.

---

## Task 4: Docs, formatting, preview and full verification

**Files:**
- `docs/modules/netease.md` (keep <= 40,000 bytes; merge/replace wording)
- `docs/guide.md`
- `tools/preview/preview_netease.py` (finalize)
- C formatting via `make format LLVM_BIN=/usr/bin LLD_BIN=/usr/bin`

**Docs content:**
- `docs/modules/netease.md` Browsing: navbar has Back/title/`...`/Now Playing (no Search button); logged-in Root order includes Search between Artists/Podcasts, logged-out root has no Search; Search section describes chips/categories, `/api/search/get` type mapping, parser fields, category cache key, per-category paging/errors/back restore, only Songs Play/Shuffle; list cache key note update.
- `docs/guide.md` NetEase section: signed-in Root **Search** between **Artists** and **Podcasts**, categories and only Songs playback; remove navbar Search instruction.
- Run `make test TEST=docs LLVM_BIN=/usr/bin LLD_BIN=/usr/bin`.

**Preview/verification:**
- `make preview LLVM_BIN=/usr/bin LLD_BIN=/usr/bin` and inspect new NetEase panels with `tools/peek.py`.
- Run targeted tests then one `make dev LLVM_BIN=/usr/bin LLD_BIN=/usr/bin` (wait for any `tools/check.py --dev` first); verify `tools/fwtool.py verify` on dev `update.bin` if produced.
- Confirm `VERSION`, `test/golden.sha256`, `docs/history.md` unchanged; leave worktree branch with explicit-path commits.
