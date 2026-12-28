# NetEase Likes & Favorites Implementation Plan (Phase 1, Slice 1)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make NetEase Cloud Music's liked state visible and consistent everywhere: load the account's liked song ids, show the grey star on liked song rows, add the My Music → Favorites entry, and reflect the real like state in Now Playing and the Queue page.

**Architecture:** Extend `neapi`/`neparse` with a bounded `/api/song/like/get` job and id parser; keep an open-addressed liked-id hash set in `neplay` with optimistic toggle/rollback and auth-generation reset; expose `ne_liked`/`ne_likes_need` and make `ne_rec_liked` read the same state; add the Favorites favorite-playlist resolver in `nepage` and the row/Queue star drawing using the existing `sg_star` bitmap and title-fitting pattern.

**Tech Stack:** C payload (`patch/ne*.c`, `patch/queuepage.c`), Python registry/build tools, Unicorn harness tests (`test/pod/netease.py`), AWK UI harness helpers, `tools/preview/preview_netease.py`.

**Spec:** `docs/superpowers/specs/2026-12-25-netease-ui-management-design.md` (sections 1, 6 and "Limits/known limitations" constraints). This is slice 1 of that spec; view/sort/A-Z, search categories, select mode and Play Next/After follow in separate plans.

## Global Constraints

- NetEase stays isolated: no local library/Favorites (`myfav`)/history/scrobble/Queue History writes or reads for favorites; all data comes from NetEase APIs and NetEase's own caches.
- API traffic only in the `neapi` serial worker; UI/state in `neplay`/`nepage`; worker never touches stock UI/player functions.
- Kill switch `/mnt/mmc/m1plus-off`, guard errors, cookie/redirect/HTTPS/2 MiB rules, and credential privacy stay as in `docs/modules/netease.md`; no new persisted file or setting.
- Bounded state: liked set max `NE_LIKES_MAX` 8192 ids (hash table `NE_LIKES_TABLE` 16384 slots, heap allocated once on need); no per-paint allocation; no new hook or pin.
- All new user-visible words reuse existing `tools/pod_i18n.py` keys (`Favorites`, `Like`, `Unlike`, `Try Again`, etc.). New symbols tests call go in `tools/pod.py` `NE_KEEP`.
- Feature branch leaves `VERSION`, `test/golden.sha256`, `docs/history.md` unchanged; do not stage `AGENTS.md`.
- `docs/modules/netease.md` stays ≤ 40,000 bytes. Run C formatting via `make format` after edits; tests use `LLVM_BIN=/usr/bin LLD_BIN=/usr/bin` on this checkout.

## Review Focus

- A likes fetch arrives after the user toggled Like/Unlike (stale result): it must not overwrite the optimistic state; discard and retry once pending likes clear.
- A likes fetch or like toggle is in flight across login/logout/account change: old-account liked stars or pending states must not leak into the next account.
- Liked rows with very long/UTF-8 titles, VIP/TRIAL badges and the `...` zone: title must be cut to `text_r - x - 16` and the 10 px star drawn after the measured title, clipped to the view, never overlapping the badges/zone; unliked rows keep their current width.
- Favorites entry when the account has no `specialType == 5` row in page 0 of `/api/user/playlist`, an empty liked playlist, or a failed request: loading/`No Results`/error states and retry must work and must not corrupt the playlist track list cache.
- Queue page mixed NetEase / local / Subsonic rows: only NetEase liked Up Next rows get the star; header, History, Subsonic and local rows keep existing rules; no stock `myfav` query and no crash if `sg_star` cannot decode.

---

### Task 1: Likes API job and id parser

**Files:**
- Modify: `patch/neparse.h`, `patch/neparse.c`
- Modify: `patch/neapi.h`, `patch/neapi.c`
- Modify: `tools/pod.py` (`NE_KEEP`)
- Modify: `test/pod/netease.py` (constants, `api_take`, new `likes_api_tests` and `SECTIONS`)

**Interfaces:**
- Consumes: existing `ne_fetch`, `ne_form_add`, `ne_parse_login_code`, `ne_biz_error`, `pj_next`/`ne_arr`, `api_m`, `api_take`, `NE_KEEP`.
- Produces:
  - `#define NE_LIKES_MAX 8192` in `neparse.h`.
  - `int ne_parse_likes(const char *j, unsigned n, unsigned long long *ids, int max);` returns stored count (`0..max`) when a top-level `"ids"` array exists, or `-1` when missing/malformed/`ids==NULL`/`max<0`; skips zero, negative, non-integer, non-digit string and >uint64 values; stops storing at `max`.
  - `NE_KIND_LIKES = 16` and `int ne_api_likes(const char *uid, unsigned gen);` in `neapi.h`.
  - `ne_result_t` adds `unsigned long long *likes; int nlikes;` after `int next_offset` (offsets 276/280; `RES_SIZE` becomes 284 in tests); `ne_result_free` and the worker error path free `likes`.
  - `tools/pod.py` `NE_KEEP` gains `ne_parse_likes`, `ne_api_likes`.

- [ ] **Step 1: Write failing API/parser tests** in `test/pod/netease.py`.
  - Add `K_LIKES = 16`, `RES_SIZE = 284`; update `api_take` to read `likes`:
    ```python
    lp, ln = m.word(out + 276), m.word(out + 280)
    likes = list(struct.unpack(f'<{ln}Q', m.u.mem_read(lp, 8 * ln))) if lp and ln else []
    # add 'likes': likes to res
    res['freed'] = m.word(out + 212) == 0 and m.word(out + 232) == 0 and m.word(out + 276) == 0 and m.word(out + 280) == 0
    ```
  - Add `likes_api_tests(ctx)` and append it to `SECTIONS`; assertions:
    ```python
    m = Machine(); buf = m.alloc(8 * 8)
    def parse(j, max_=8):
        m.call(PSYMS['ne_parse_likes'], a0=m.cstr(j), a1=len(j.encode()), a2=buf, a3=max_, count=20_000_000)
        # count is return value; read stored ids via struct.unpack(f'<{max_}Q', m.u.mem_read(buf, 8 * max_))
        return count, ids
    expect(parse('{"code":200,"ids":[1001,"1002",1234567890123]}') == (3, [1001, 1002, 1234567890123]), 'numeric and string ids')
    expect(parse('{"code":200,"ids":[]}') == (0, []), 'empty ids array succeeds')
    expect(parse('{"code":200,"ids":[0,-5,12.5,"7x","",null,true,"0008",1e3]}') == (1, [8]), 'invalid ids skipped, leading-zero digits accepted')
    expect(parse('{"code":200,"ids":[1,2,3,4,5]}', 3)[0] == 3, 'parser stops storing at max')
    expect(all(parse(j)[0] == -1 for j in ('{"code":200}', '{"code":200,"ids":{}}', 'not json', '{"ids":[1')), 'missing/malformed ids array fails')
    ```
    Then an `api_m` worker case with `_body({'code': 200, 'ids': [1001, '1002']})`: `ne_api_likes(m.cstr('42'), 7)` returns `NE_OK`, `ne_api_step` returns 1, result kind `K_LIKES`, gen 7, `code==NE_OK`, `likes == [1001, 1002]`, freed; request URL `https://interface.music.163.com/api/song/like/get`, form `{'uid': '42'}`, cookie `MUSIC_U=token`, Referer `https://music.163.com`. Assert invalid uids (`''`, `'1/2'`, `'77?x'`, `'x' * 32`) return `NE_ERR` before queueing and `wifi=-1` returns `NE_NOWIFI`; bodies `{"code":301}` → `NE_AUTH`, `{"code":-462}` → `NE_BLOCKED`, missing `ids` / HTTP 500 → `NE_ERR`, empty `ids` → `NE_OK` with `likes == []`, all freed.

- [ ] **Step 2: Run tests to verify RED**
  Run: `make test TEST=netease/likes_api_tests LLVM_BIN=/usr/bin LLD_BIN=/usr/bin`
  Expected: FAIL with missing `ne_parse_likes`/`ne_api_likes` symbol or result mismatch.

- [ ] **Step 3: Implement**
  - In `neparse.h/.c`: add `NE_LIKES_MAX` and `ne_parse_likes`. Use `ne_arr(j, n, "ids", &arr, &len)` and `pj_next` per element; trim whitespace, accept `"..."` string or bare token, digits only, overflow-check uint64, skip 0, stop at `max`, return stored count; return `-1` on missing/non-array.
  - In `neapi.h/.c`: add enum value, result fields, free in `ne_result_free` and `ne_execute` error cleanup; add `ne_api_likes(uid, gen)` validating `ne_id_ok(uid, NE_ID)` and enqueueing with guard; add `ne_run_likes` (form `uid=<uid>` via `ne_form_add`, `ne_fetch(job, "/api/song/like/get", form, 0, 1, 0, 0, &body, &len)`, `ne_parse_login_code`/`ne_biz_error`, allocate `NE_LIKES_MAX * 8` via `calloc`, parse, keep/realloc exact count or free for 0, assign `res->likes/nlikes`), switch case in `ne_execute`.
  - Add exports to `tools/pod.py` `NE_KEEP`.

- [ ] **Step 4: Rebuild/run and format**
  Run: `make format && make test TEST=netease/likes_api_tests LLVM_BIN=/usr/bin LLD_BIN=/usr/bin`
  Expected: PASS.

- [ ] **Step 5: Commit**
  `git add patch/neparse.h patch/neparse.c patch/neapi.h patch/neapi.c tools/pod.py test/pod/netease.py && git commit -m "feat: add NetEase liked-songs API and parser"`

---

### Task 2: Liked-state set in `neplay`

**Files:**
- Modify: `patch/neplay.h`, `patch/neplay.c`
- Modify: `tools/pod.py` (`NE_KEEP`)
- Modify: `test/pod/netease.py` (new `likes_state_tests`, `SECTIONS`)

**Interfaces:**
- Consumes: `NE_KIND_LIKES`, `ne_api_likes`, `NE_LIKES_MAX`, existing `ne_like_toggle`/`process_like_result`/`ne_browse_sync`/`prep_finish`/`ne_play_step_inner`, `ne_api_take_kind`, `ne_result_free`.
- Produces:
  - `int ne_liked(const char *song_id);` in `neplay.h` — membership in the current account's liked set (0 when unset/unknown/absent).
  - `void ne_likes_need(const char *uid);` — idempotent UI-thread trigger: syncs auth generation, stores uid, and queues one `/api/song/like/get` job when not loaded/pending/backing off and `ne_like_pending()==0`; retries failed/stale fetches no sooner than `NE_LIKES_RETRY_MS` (30000 ms) after the last attempt; no request under kill switch or no Wi-Fi (schedule retry).
  - `unsigned ne_likes_gen(void);` — monotonic version incremented whenever the liked set or its optimistic state changes (successful load, toggle, rollback, auth reset); the page compares it to decide when to repaint.
  - `NE_KEEP` gains `ne_liked`, `ne_likes_need`, `ne_likes_gen`.

- [ ] **Step 1: Write failing state tests** in `likes_state_tests(ctx)` (register in `SECTIONS`):
  - `m = api_m([_body({'code': 200, 'ids': [1001, '1002']})], jar=JAR)`; `ne_likes_need('42')`; before consuming `ne_liked('1001')==0`; `ne_api_step`=1; `ne_play_step(a0=1000)`; assert `ne_liked('1001')==1`, `'1002'==1`, `'1003'==0`, `'abc'==0`, request count stays 1 after a second `ne_likes_need('42')`.
  - Retry: load a failed response (HTTP 500) → no likes, no new request before 30000 ms; `m.clock += 30000`, `ne_likes_need('42')` queues the next answer.
  - Stale fetch: answers `[likes(1001), like OK, likes(1001, 1003)]`; after first `ne_api_step` but before `ne_play_step`, call `ne_like_toggle` on browse rec `m.record(rid=0x7e000000, name='1003')`; then `ne_play_step` discards stale likes (`ne_liked('1001')==0`, `ne_liked('1003')==1`); complete like job (`ne_api_step`+`ne_play_step`), then next `ne_likes_need` fetches the new set and `ne_liked('1001')==1`.
  - Rollback: load `[1001]`, toggle unlike on browse rec `1001` with server 500 → `ne_liked('1001')==1`, `ne_rec_liked(rec)==1`, toast `Try Again`.
  - Slot initialization: `play_m(route, jar=JAR)` with route serving likes `[1001]` and URL answers; load likes, start `_specs([1001, 1002])` session via `ne_play_start`/`_prep_run`; assert `ne_rec_liked(recs[0])==1`, `ne_rec_liked(recs[1])==0`; toggling one updates `ne_liked`.
  - Auth reset: after loaded likes, `ne_api_logout` + `ne_api_step` + `ne_play_step` → `ne_liked('1001')==0` and no stale set after a new login uid.

- [ ] **Step 2: Run RED**
  Run: `make test TEST=netease/likes_state_tests LLVM_BIN=/usr/bin LLD_BIN=/usr/bin`
  Expected: FAIL missing `ne_liked`/`ne_likes_need`.

- [ ] **Step 3: Implement in `neplay.c/.h`**
  - Add state to the `ne` struct: liked table pointer (`unsigned long long *`), `likes_pending`, `likes_loaded`, `likes_req_gen`, `unsigned likes_req_seq`, `unsigned like_edit_seq`, `unsigned likes_ver`, `char likes_uid[NE_ID]`, `unsigned likes_auth`, `unsigned likes_retry_ms`. Use open addressing table size `NE_LIKES_TABLE` 16384 with `0` empty and `~0ULL` tombstone; helpers `like_set_has_locked`, `like_set_set_locked`, `like_reset_locked` (clear table + pending/loaded/uid/retry state; called from `ne_browse_sync` on auth-gen change alongside existing browse/blikes clear; bump `likes_ver` when the visible state changes). Expose `ne_likes_gen()` returning `likes_ver` under lock.
  - `ne_likes_need(uid)`: `ne_browse_sync()` first; validate uid; if `home_off()` return; lock check loaded/pending/retry deadline/whether `ne_like_pending()>0` (unlock before checking if needed); allocate table if null; bump `ne.req_seq` for gen, store pending/req_gen/auth/seq and copy uid; unlock; call `ne_api_likes(uid, gen)`; on non-`NE_OK` clear pending and set retry deadline.
  - Consume in `ne_play_step_inner`: `while (ne_api_take_kind(NE_KIND_LIKES, &r)) { process_likes_result(&r); ne_result_free(&r); }`. `process_likes_result`: call `ne_browse_sync`; lock; match current pending gen/auth; if error set retry deadline; if `r->gen` valid but `likes_req_seq != like_edit_seq` discard and set retry to now; else clear table, insert `r->likes[0..nlikes-1]` up to `NE_LIKES_MAX`, mark loaded; update all active slot `liked` fields from set and bump `likes_ver`.
  - Unify like state: initialize `active[out].liked = like_set_has_locked(song_id)` in `prep_finish`; change `ne_rec_liked` browse path to return the existing browse entry if the song has one, otherwise `ne_liked(song)`; slot path returns `slot->liked`; expose `ne_liked` reading the hash set under lock. Update `like_toggle_browse` and slot branch of `ne_like_toggle`: compute `old` from the same current state, optimistically insert/remove set, bump `like_edit_seq`, update browse entry / all matching slots, send `ne_api_like`; store `song_id` in the slot pending entry; on immediate failure restore set + states; in `process_like_result` failure restore set to pending `old` for that song and sync all matching slot/browse states, toast `Try Again`. Ensure `ne_like_pending` still counts both pending tables.

- [ ] **Step 4: Run tests/format**
  Run: `make format && make test TEST=netease/likes_state_tests,netease/lifecycle_tests,netease/review_fix_tests LLVM_BIN=/usr/bin LLD_BIN=/usr/bin`
  Expected: PASS (existing like rollback/auth tests adjusted only if assertions depended on `ne_rec_liked` not consulting the set).

- [ ] **Step 5: Commit**
  `git add patch/neplay.h patch/neplay.c tools/pod.py test/pod/netease.py && git commit -m "feat: track NetEase liked songs for playback and browse"`

---

### Task 3: Load likes from the page and paint the song-row star

**Files:**
- Modify: `patch/nepage.c` (`np_frame_t.favorites` flag, page sync/tick/foreground, row paint/title fitting)
- Modify: `test/pod/netease.py` (route helper `/api/song/like/get`, open-helper draining, new `favorites_ui_tests` star assertions and SECTIONS)

**Interfaces:**
- Consumes: `ne_likes_need`, `ne_liked`, `ne_likes_gen`, `ne_rec_liked`, `FS_STAR_ROOM`/`FS_STAR*`, `grid_tile_t.favw`, `fs_star_after` (existing star bitmap/geometry), `grid_set`/`grid_text` fit cache.
- Produces: `NP_PLAYLIST_TRACKS`/other track pages show a 10 px grey star after a liked song's fitted title (except the Favorites list itself); `np_frame_t` gains `int favorites;`.

- [ ] **Step 1: Write failing UI tests**
  - In `_page_route(state)` add:
    ```python
    if url.endswith('/api/song/like/get'):
        return _body({'code': 200, 'ids': state.get('likes', [])})
    ```
    and update other route wrappers that do not delegate to `_page_route` to answer it. In `page_m`, add a helper to install `sg_star` (use `mod_icons.songs_images()['sg_star'].getchannel('A')` into a 10x10 RGBA image) for the new tests only.
  - Update `_open_logged`/other logged-in open helpers to drain the likes job queued after the account result (one `ne_api_step` + `page_tick`), and fix any direct `page_m(..., logged=True)` sequences exposed by running the whole module later.
  - In `favorites_ui_tests(ctx)` (register in `SECTIONS`):
    - Open logged with `state['likes']=['1001']`, route Daily Recommendations yielding `SONG_A` (1001) and `SONG_B` (1002); navigate and paint. Assert `page_paint` contains a 10x10 star blit (`dst[2:]==(10,10)`) on Song A's row and none on Song B; Song A's title rect width is 16 px narrower than an unliked row's room.
    - Paint same rows after toggling Like on Song B (row sheet `rm_item1` → `ne_api_step` + `page_tick`) and assert both rows have stars; failing like rolls back to no star.
    - Cached Songs: use existing `_cache_file`/`_cache_index` helpers with a liked id and assert its row shows a star.
    - Search Songs results (existing search route) show the star for a liked id.
  - Long/UTF-8 title with VIP/TRIAL badge and the `...` zone: assert title is cut to the reduced room and the star is drawn after the title and left of badges/zone; unliked rows unchanged.

- [ ] **Step 2: Run RED**
  Run: `make test TEST=netease/favorites_ui_tests LLVM_BIN=/usr/bin LLD_BIN=/usr/bin`
  Expected: FAIL (no star blit / helper request mismatch).

- [ ] **Step 3: Implement page sync and star drawing**
  - Add `np_likes_sync()` calling `ne_likes_need(np.uid)` when logged in with non-empty uid; call it in `np_handle_account` after storing uid, in `neg_tick` while logged in (cheap when satisfied/backing off), and in `np_on_fg` after auth/foreground handling.
  - Add `static int np_is_favorites_page(void)` (`NP_PLAYLIST_TRACKS` frame with `favorites` flag); add `np_frame_t.favorites`.
  - Add `static int np_row_star_w(int kind, const ne_row_t *row)`: returns `FS_STAR_ROOM` only for `np_is_song_row(row)` with `row->kind == NE_ROW_SONG`, on track/API-menu list kinds, when not `np_is_favorites_page()` and `np_row_liked(row)` is true; else 0.
  - In `np_paint` per row: compute sub text, `fw = np_row_star_w(kind, row)`; if `t->favw != fw`, refit (`grid_set(t, row->title, sub, 0); t->fit = 0; t->favw = fw;`); paint title with width `text_r - x - fw`; while title style is active and `fw` is nonzero call `fs_star_after(canvas, np.win, t, x, y + LIST_TITLE_Y, LIST_TITLE_H, GRID_VIEW_H)`; paint sub unchanged. (Keep `np_prep_tile` `grid_set` for fresh tiles; `favw` zero from tile allocation.)
  - Add `np.likes_ver`; after calling `np_likes_sync()` in account handling/foreground/tick, compare `ne_likes_gen()` with `np.likes_ver`; when different store it, set `np.dirty = 1` and call `np_redraw()` (tick's existing dirty block then repaints stars; tile refit happens in paint via `favw`).

- [ ] **Step 4: Run tests/format**
  Run: `make format && make test TEST=netease/favorites_ui_tests,netease/ui_tests LLVM_BIN=/usr/bin LLD_BIN=/usr/bin`
  Then run the full module `make test TEST=netease LLVM_BIN=/usr/bin LLD_BIN=/usr/bin` and update test helpers for the extra likes request where the account flow changed (no product behavior changes for those expectations).

- [ ] **Step 5: Commit**
  `git add patch/nepage.c test/pod/netease.py && git commit -m "feat: paint liked stars on NetEase song rows"`

---

### Task 4: Favorites entry in My Music

**Files:**
- Modify: `patch/nepage.c` (L1 rows/activation, favorites resolution state/frame handling, timeout/reset)
- Modify: `test/pod/netease.py` (`favorites_ui_tests` additions, update `ui_tests` My Music expectations)

**Interfaces:**
- Consumes: `NE_ROW_LIKED` flags, existing `/api/user/playlist` (`NE_SCOPE_PLAYLISTS`) rows/paging/cache, `NP_PLAYLIST_TRACKS`, `np_load`/`np_handle_rows`/`np_tap_retry`, `Favorites` i18n key, `pod_ic_fav` icon.
- Produces: My Music L1 row id `"my_fav"` titled `Favorites` first; `np.fav_id[NE_ID]`, `np.fav_resolve`; clicking resolves the liked playlist id from page 0 of `/api/user/playlist` when unknown and opens its tracks as title `Favorites` in `NP_PLAYLIST_TRACKS`.

- [ ] **Step 1: Write failing UI tests**
  - Update `ui_tests` My Music assertions to expect five rows (`Favorites`, `Recently Played`, `Created Playlists`, `Subscribed Playlists`, `Albums`) and five 24 px icons at x16.
  - In `favorites_ui_tests`:
    - Open logged, tap My Music → Favorites: expect loading and a `/api/user/playlist` request with form `{'uid': '42', 'limit': '50', 'offset': '0'}`; run `ne_api_step` + `page_tick`; expect playlist detail request for the flagged id (9 in `_page_route`); run it; expect `Song A`/`Song B` painted and page title `Favorites`; no star blit on those rows even with `state['likes']=['1001']`.
    - Visit Created Playlists first then Back and Favorites: assert no additional `/api/user/playlist` request (id captured from the flag row).
    - `/api/user/playlist` fails (HTTP 500): status shows `Can't connect`; tapping `label_status` retries and success loads tracks. Empty/no flagged row: status shows `No Results` and no playlist-detail request.
    - After logout/auth reset, Favorites resolution starts again for the next account.

- [ ] **Step 2: Run RED**
  Run: `make test TEST=netease/favorites_ui_tests,netease/ui_tests LLVM_BIN=/usr/bin LLD_BIN=/usr/bin`
  Expected: FAIL (no Favorites row / wrong icon count).

- [ ] **Step 3: Implement**
  - `np_build_l1_rows`: for `NP_MY_L1` allocate 5 rows; row 0 id `my_fav`, title `TR("Favorites")`, art `pod_ic_fav`; shift current four rows.
  - `np_activate_row` `NP_MY_L1`: handle `my_fav` via a helper `np_open_favorites()` that pushes a `NP_PLAYLIST_TRACKS` frame with `title_key=1`, title `"Favorites"`, id `np.fav_id` (possibly empty), `favorites=1`, then loads.
  - Add `np.fav_id`, `np.fav_resolve` state; clear both in `np_session_reset` (and on auth change); clear `fav_resolve` in `np_load` and destroy/drop.
  - `np_load`: if current frame is `favorites` with empty id, set loading and request `/api/user/playlist` page 0 via `ne_api_rows(NE_SCOPE_PLAYLISTS, np.uid, 0, np.gen)` (`waiting_kind=NE_KIND_ROWS`, `req_gen=np.gen`, `fav_resolve=1`, deadline `now + NE_PAGE_RETRY_MS`); on immediate enqueue failure clear state/show mapped error.
  - Add `np_note_liked_playlist(const ne_rows_t *rows)` scanning for `kind == NE_ROW_PLAYLIST && (flags & NE_ROW_LIKED)` and copying id to `np.fav_id`; call at start of `np_handle_rows` for all row results.
  - In `np_handle_rows`, handle `fav_resolve` before paging/refresh branches: clear resolve/loading/waiting; on error set `np.error_key`; if `fav_id` found copy into current frame id and `np_load(0)`, else clear rows and update status (`No Results`); update layout/status/title/dirty/redraw. In `neg_tick` timeout branch for `waiting_kind == NE_KIND_ROWS` when `np.fav_resolve`, clear `fav_resolve` so retry works.
  - On Favorites track list cache key, ensure the usual playlist-tracks key uses the resolved id (no new cache kind).

- [ ] **Step 4: Run tests/format**
  Run: `make format && make test TEST=netease/favorites_ui_tests,netease/ui_tests,netease/album_remove_tests LLVM_BIN=/usr/bin LLD_BIN=/usr/bin`
  Expected: PASS.

- [ ] **Step 5: Commit**
  `git add patch/nepage.c test/pod/netease.py && git commit -m "feat: add NetEase Favorites entry and liked playlist resolver"`

---

### Task 5: Queue page star for NetEase Up Next rows and playback-state test

**Files:**
- Modify: `patch/queuepage.c` (`qp_star_w`)
- Modify: `test/pod/netease.py` (`isolation_tests` queuepage/nowplaying assertions, or a new `favorites_queue_tests` section registered in `SECTIONS`)

**Interfaces:**
- Consumes: `ne_rec_ours`, `ne_rec_liked`, `FS_STAR_ROOM`, existing `qp_star_w`/paint refit and `fs_star_after`; existing `ne_stubs` isolation harness in `test/pod/netease.py`.
- Produces: NetEase queue rows identified by `ne_rec_ours` use `ne_rec_liked` for their grey star; local favset and Subsonic rules unchanged.

- [ ] **Step 1: Write failing test**
  - In `isolation_tests` queuepage subsection (or a new section using `qpmod.queue_machine` + `ne_stubs`): build a 3-track NetEase queue at pos 0, set `liked=1`, install `sg_star` image (using `mod_icons.songs_images()['sg_star']`), open Queue page, paint rows, and assert a 10x10 star blit on the Up Next NetEase row's title line, none on the header; set `liked=0` / call `ne_rec_liked` mock accordingly and assert no star. Also assert no `checkFavExist`/myfav calls; with a local row (no `ne_rec_ours`) favset still follows existing `fs_has_rec`.
  - Ensure any isolation strict-call assertions that assumed `ne_rec_liked` was never called by queuepage are updated to expect it for NetEase rows only.

- [ ] **Step 2: Run RED**
  Run: `make test TEST=netease/isolation_tests,queuepage/fav_star_tests LLVM_BIN=/usr/bin LLD_BIN=/usr/bin`
  Expected: FAIL (no star / unexpected `ne_rec_liked` calls).

- [ ] **Step 3: Implement `qp_star_w`**
  - Include `neplay.h` if not already; in `qp_star_w(a)` after obtaining `rec`:
    ```c
    if (ne_rec_ours(rec)) return ne_rec_liked(rec) ? FS_STAR_ROOM : 0;
    ```
    keep the existing `!qp_srv(rec) && fs_has_rec(rec)` branch for local rows; fold existing `qp_srv` guard so Subsonic still returns 0. No change to header/History filters.

- [ ] **Step 4: Run tests/format**
  Run: `make format && make test TEST=netease/isolation_tests,queuepage/fav_star_tests LLVM_BIN=/usr/bin LLD_BIN=/usr/bin`, then `make test TEST=netease LLVM_BIN=/usr/bin LLD_BIN=/usr/bin`.
  Expected: PASS (local/Subsonic star rules unchanged, NetEase Up Next liked row gets a star, header/History none).

- [ ] **Step 5: Commit**
  `git add patch/queuepage.c test/pod/netease.py && git commit -m "feat: show NetEase liked stars in the queue page"`

---

### Task 6: Previews and documentation

**Files:**
- Modify: `tools/preview/preview_netease.py`
- Modify: `docs/modules/netease.md`
- Modify: `docs/modules/queue.md` (NetEase liked star / no favourite flag note)
- Modify: `docs/guide.md`

**Interfaces:**
- Consumes: built NetEase screens/geometry; existing preview helpers (`preview_songs`, `preview_icons`, asset model); docs size limit.
- Produces: previews of liked rows/Favorites entry/Queue NetEase star; current-behaviour docs.

- [ ] **Step 1: Add previews**
  - In `tools/preview/preview_netease.py` add/extend panels: `_mymusic(s)` includes the Favorites row first; `_tracks(s)`/`_cached(s)` draw the 10 px grey star after a liked row's fitted title (room cut by 16 px) on sample liked rows and none on unliked rows (add a small `_star(s, im, x, y)` drawn from `PI` star icon or draw the existing icon bitmap positioned like `fs_star_after`); add a panel showing Favorites track list without stars. Keep existing panels and names unchanged; run the script against an existing built tree and inspect the PNG with `tools/peek.py`.

- [ ] **Step 2: Update docs**
  - `docs/modules/netease.md`: add `/api/song/like/get` row to the API endpoints table (`uid=<uid>`; `ids[]` numeric/id strings, cap `NE_LIKES_MAX` 8192); describe the liked set/state rules (`ne_liked`/`ne_likes_need`, 30 s retry, stale-fetch discard, unknown=unliked, auth-gen reset, optimistic toggle and rollback), star painting/fitting and hiding on the Favorites list, My Music → Favorites resolution from page 0 `/api/user/playlist` (`specialType == 5`) with loading/error/No Results/retry, Now Playing/Queue star sync; update "Limits and known limitations" (8192 cap, first-page resolution, no persistence/offline markers) and keep ≤ 40,000 bytes by editing existing prose instead of appending duplicates.
  - `docs/modules/queue.md`: note NetEase Up Next rows use `ne_rec_liked` for the grey liked star (header/History/Subsonic unchanged); `docs/guide.md`: mention Favorites entry, liked stars, and Queue star in the NetEase section; no new settings/persistence.

- [ ] **Step 3: Verify docs/previews**
  Run: `make test TEST=docs LLVM_BIN=/usr/bin LLD_BIN=/usr/bin` and `uv run python -I tools/preview/preview_netease.py <built-work-tree> /tmp/opencode/ne-preview`, then inspect with `uv run python -I tools/peek.py` on a generated panel. Expected: docs checks pass, previews generated without errors.

- [ ] **Step 4: Commit**
  `git add tools/preview/preview_netease.py docs/modules/netease.md docs/modules/queue.md docs/guide.md && git commit -m "docs: document NetEase liked state and Favorites"`

---

## Self-Review Notes

- Spec coverage for this slice: likes fetch/state/unknown/stale/retry/auth reset/cap; row star + title fit + hide in Favorites; Favorites entry/resolution/error/retry; Now Playing/Queue star and no local writes; previews/docs. Phase 1 slices not in this plan: view/sort/A-Z, search categories, select mode/batch actions, Play Next/After (separate plans per spec).
- All test-visible symbols (`ne_parse_likes`, `ne_api_likes`, `ne_liked`, `ne_likes_need`) are in `NE_KEEP`; result size/offset update is limited to test helpers.
- No new persisted files, settings rows, hooks or pins; `VERSION`/goldens/`docs/history.md` untouched.
