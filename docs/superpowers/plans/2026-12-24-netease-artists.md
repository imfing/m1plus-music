# NetEase Artists Page Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a NetEase Cloud Music `歌手` entry between Charts and Podcasts, with a filtered paged artist list and artist hot-songs / albums pages that play through the existing NetEase bridge.

**Architecture:** Extend the existing `m1plus_nemusic` window (`patch/nepage.c`) with new frame kinds and filter/list rendering; extend `patch/neapi.c` with the `/api/v1/artist/list`, `/api/artist/<id>` and `/api/artist/albums/<id>` scopes; extend `patch/neparse.c` with `NE_ROW_ARTIST` and the three response parsers. Reuse existing track/album rows, cover cache, playback preparation, paging and detail navigation. No new UI asset is added.

**Tech Stack:** C payload patches, Python 3.15 tooling/registries, Unicorn payload tests, PIL previews, `png_pack` lossless icon packing, `uv run python -I`, `LLVM_BIN=/usr/bin LLD_BIN=/usr/bin`.

**Spec:** `docs/superpowers/specs/2026-12-24-netease-artists-design.md`

## Global Constraints

- Never edit or stage `AGENTS.md`; do not edit `VERSION`, `test/golden.sha256`, or `docs/history.md`.
- Never run `ruff format`; run `make LLVM_BIN=/usr/bin format` after C edits.
- Always pass `LLVM_BIN=/usr/bin LLD_BIN=/usr/bin` to make/build commands; pass vars as make args.
- Keep `docs/modules/netease.md` and `docs/modules/settings.md` ≤ 40,000 bytes.
- Release rootfs must stay ≤ stock size; use `png_pack` lossless recompression of selected existing mod PNGs and teach `mod_icons.py --generate` the same list; do not remove features.
- Keep NetEase guard/kill-switch behavior, existing playback/cache/settings semantics, and no Bluetooth/`hciplayer` changes.
- Translate every new user-visible key in all 13 languages; no English-only fallbacks.

## Review Focus

- Filter changes while an artist-list request is in flight must discard old-generation results and cannot resurrect wrong rows.
- Artist avatar URLs from `/api/v1/artist/list` are often `http://`; they must be upgraded to `https://` before cover cache use, while streaming/play logic remains unchanged.
- Artist list paging (`more`/`offset`) and hot-songs/albums navigation must restore filter selection and scroll position on Back; rapid Back/next taps must not leak stale results.
- Existing root/NetEase tests, previews and docs that assumed five logged-in rows/old parser enum values must stay consistent; logged-out root remains Cached Songs only.
- Release repack must fit the stock squashfs cap after new code/strings; verify the exact rootfs and package hashes.

---

### Task 1: Parser and API scopes for artists, artist songs and artist albums

**Files:** `patch/neparse.h`, `patch/neparse.c`, `patch/neapi.h`, `patch/neapi.c`, `patch/network` docs only if options change; tests `test/pod/netease.py` (registry/parser/API sections)

**Interfaces:**
- `enum { NE_ROW_ARTIST = 6 }` (append after existing row kinds).
- `NE_SCOPE_ARTISTS`, `NE_SCOPE_ARTIST_SONGS`, `NE_SCOPE_ARTIST_ALBUMS` appended to `ne_scope` enum.
- `int ne_api_artists(int area, int type, int offset, unsigned gen)` in `neapi.h`; add `int area, type;` fields to internal `ne_job_t`.
- `ne_scope_paged(scope)` true for `NE_SCOPE_ARTISTS` and `NE_SCOPE_ARTIST_ALBUMS`; page limit 30 for both.
- `ne_parse_rows_uid` handles `artists` (`NE_SCOPE_ARTISTS`), `hotSongs` (`NE_SCOPE_ARTIST_SONGS`, using `ne_song_row`), `hotAlbums` (`NE_SCOPE_ARTIST_ALBUMS`, using `ne_album_row`).

- [ ] **Step 1: Write failing parser/API tests** in `test/pod/netease.py` (new `artist_tests` section or `parser_tests` additions):
  - Rows from `{"artists":[{"id":3684,"name":"林俊杰","alias":["JJ Lin","Wayne Lim"],"img1v1Url":"http://p2.music.126.net/a.jpg"}]}` produce `kind == NE_ROW_ARTIST`, id `"3684"`, title `"林俊杰"`, sub contains `JJ Lin`, art upgraded to `https://p2.music.126.net/a.jpg`; `picUrl` fallback also upgrades; malformed/no-id entries skipped; `more`/paged flag from `more:true`.
  - `hotSongs` fixture with `artists`/`album`/`duration`/`fee`/`freeTrialInfo` produces existing `NE_ROW_SONG` rows with title/artist/album/art/duration/badges.
  - `hotAlbums` fixture with `id`,`name`,`picUrl`,`publishTime` produces `NE_ROW_ALBUM` rows; paged `more` behavior.
  - `ne_api_artists(area,type,offset,gen)` builds POST form `type=-1&area=7&initial=-1&limit=30&offset=<off>` (and variants), rejects invalid offset/params; `/api/artist/<id>` GET/POST path and `/api/artist/albums/<id>` form limit/offset are asserted through the scripted `ApiSite` (including order and URL).
- [ ] **Step 2: Run focused tests and verify failure**
  `make LLVM_BIN=/usr/bin LLD_BIN=/usr/bin test TEST=netease/registry_tests,netease/api_tests,netease/parse_tests` (or new artist section) — expect missing scope/row/API failures.
- [ ] **Step 3: Implement parser/API**
  - Add `NE_ROW_ARTIST` and scopes; add `ne_artist_row` with alias join (`", "`), `img1v1Url` then `picUrl`, and helper upgrading `http://` to `https://` while enforcing `NE_ART`/`NE_URL_MAX` bounds.
  - Add scope branches in `ne_scope_paged`, `ne_rows_request` (`/api/v1/artist/list` POST form, `/api/artist/<encoded id>`, `/api/artist/albums/<encoded id>` POST fields `limit`/`offset`), page limit 30, and result parsing.
  - Add `ne_api_artists` + job fields; pass guard=1 through `ne_enqueue`; validate offset like other paged scopes.
  - Update existing parser/API tests that enumerate scopes/row kinds/paged lists.
- [ ] **Step 4: Run focused tests to verify pass**
  `make LLVM_BIN=/usr/bin LLD_BIN=/usr/bin test TEST=netease` (all NetEase sections).

---

### Task 2: Root artist entry and NeTee artist browse UI

**Files:** `patch/nepage.c`, `tools/pod_i18n.py`, tests `test/pod/netease.py` (`ui_tests`, `menu_integration_tests`, `charts_tests`, `cache_tests` and new `artist_tests`/`artist_ui_tests`), `test/pod/i18n.py` if needed.

**Interfaces:**
- `NP_ROOT` logged-in rows: six in order `Recommendations, Charts, Artists, Podcasts, My Music, Cached Songs`; new root row id `"artist"` title key `"Artists"` icon `"pod_ic_artists"`; logged-out root unchanged one row.
- New frame kinds appended: `NP_ARTISTS`, `NP_ART_L1`, `NP_ARTIST_SONGS`, `NP_ARTIST_ALBUMS`.
- `np_frame_t` gains `int area, type;` (artist filter state, defaults `-1/-1` when pushing `NP_ARTISTS`).
- Area values/labels: `-1 All`, `7 Chinese`, `96 Western`, `8 Japanese`, `16 Korean`, `0 Other`; type values/labels: `-1 All`, `1 Male`, `2 Female`, `3 Group`.
- New i18n keys in all 13 locales: `Chinese`, `Western`, `Japanese`, `Korean`, `Other`, `Male`, `Female`, `Group`, `Hot Songs` (reuse `All`, `Artists`, `Albums`).

- [ ] **Step 1: Write failing UI/i18n tests**
  - Root logged-in has 6 ordered rows, 6 root icons at x16 with 52 px pitch; Artists row tap opens `Artists` page; logged-out root still only Cached Songs; popup/Settings still correct.
  - Artist page paint includes both filter row labels and selected `All`; tapping `Chinese`/`Male` (via painted text coordinates or filter hit helper) starts a new `/api/v1/artist/list` request with `area=7`, `type=-1` / `type=1`, resets offset 0 and drops stale result; Back restores filter and scroll.
  - Artist list rows use 40 px cover at x8, title at x56, chevron, 52 px single-line pitch; empty/error/loading states and paging near bottom (`offset=30`, no duplicate/stale rows).
  - Tap artist row opens static artist L1 page titled artist name with rows `Hot Songs` and `Albums`; icons `pod_ic_songs` and `pod_ic_albums`; heading has 2 rows at menu pitch.
  - `Hot Songs` pushes track list scope `/api/artist/<id>`; Play/Shuffle pills visible, tapping song calls `ne_play_start` with parsed song rows; row menu Like/Unlike works; `Albums` pushes paged `/api/artist/albums/<id>`, tapping an album opens existing `NP_ALBUM_TRACKS` and parsed songs; Back chain preserves filters/scroll.
  - All new keys have 13-language entries and fit the custom filter chip boxes/row text width tests.
- [ ] **Step 2: Run focused tests and verify failure**
  `make LLVM_BIN=/usr/bin LLD_BIN=/usr/bin test TEST=netease/ui_tests,netease/charts_tests,netease/cache_tests` plus new sections.
- [ ] **Step 3: Implement UI and translations**
  - Add root row and activation.
  - Add frame kinds, `area/type`, scope mapping, paging calls (`ne_api_artists` for `NP_ARTISTS`, `ne_api_rows` for songs/albums), static L1 rows and navigation.
  - Add filter chip paint/hit handling in `np_paint`/`np_on_down`/`np_on_up`; use `np_filter_at` bounds shared with paint; prevent filter taps from triggering rows; reset scroll/load on change; cancel/drop stale generation via `np_load`.
  - Render artist rows with existing cover-row geometry (40 px tile, x8; title x56; chevron; 52 px row height); ensure track/album row kinds keep their existing two-line 64 px geometry.
  - Add all new i18n translations in `tools/pod_i18n.py`; keep text short enough for 6/4 chip rows and menu/list labels.
- [ ] **Step 4: Run focused tests to verify pass**
  `make LLVM_BIN=/usr/bin LLD_BIN=/usr/bin test TEST=netease` plus `i18n`.

---

### Task 3: Previews, docs and rootfs budget

**Files:** `tools/preview/preview_netease.py`, `tools/mod_icons.py` (+ selected `assets/icons/png/*`), `docs/modules/netease.md`, `docs/guide.md`, optional `docs/modules/network.md`, plan/spec.

- [ ] **Step 1: Update previews** (`tools/preview/preview_netease.py` root six rows, artists list page with filter bars/rows, artist hot songs/albums mockups if layout needed) and verify script imports/runs.
- [ ] **Step 2: Reclaim rootfs budget losslessly** if release repack exceeds stock: pack selected existing mod PNGs with `png_pack` via `tools/mod_icons.py` generation list and update only those committed PNGs (same pixels); validate `work/mod-release` squashfs ≤ stock.
- [ ] **Step 3: Update docs** `docs/modules/netease.md` (sources, API table, browsing artist levels/filters/paging, limits/known limitations; ≤40,000 bytes) and `docs/guide.md` (root entry/artist browsing); run `make test TEST=docs` (only the 2 known baseline docs failures).

---

### Task 4: Full verification, release package and commit

- [ ] **Step 1: Format and run focused tests**
  `make LLVM_BIN=/usr/bin format`
  `make LLVM_BIN=/usr/bin LLD_BIN=/usr/bin test TEST=netease,settings/layout_tests,menu/settings_tests,i18n,assets`
- [ ] **Step 2: Full development build/test**
  Wait for `pgrep -f '[t]ools/check.py --dev'`, then `make LLVM_BIN=/usr/bin LLD_BIN=/usr/bin dev`; expect 1225/1230 plus only known baseline failures (`docs`, `webapi`, `bootlogo`, `navbars`, `cardrun`), no new failures.
- [ ] **Step 3: Release build and verify**
  `env LLVM_BIN=/usr/bin LLD_BIN=/usr/bin uv run --locked python -I tools/build.py`; verify `out/M1Plus-V2.1-1.13.0-release-update.bin` with `tools/fwtool.py verify`, record size/SHA-256.
- [ ] **Step 4: Commit explicit paths**
  Stage only changed payload/tool/test/doc/preview/spec/plan/icon files (never `AGENTS.md`); commit with message `feat: add NetEase artists browsing`; confirm status leaves only `AGENTS.md`.
