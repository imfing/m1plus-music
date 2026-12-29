# Search

**Sources:** `patch/search.c`, `patch/search.h` (engine, folding, pinyin initials, ranking, recent history,
title matcher), `patch/lvsearch.c` + `patch/lvgl/lvsrch.c` (LVGL page), `patch/lvkb.c` + `patch/lvgl/lvkb.c`
(LVGL keyboard); layout model `tools/pod_search.py` (parses the `#define`s of `patch/search.h`, shared by
the preview and the tests).
Our own library search in the Apple Music manner: a rounded field, a row of chips (Top Results,
Artists, Albums, Songs, Playlists; exactly one selected), rows with a thumbnail, a title and a grey
line, results that follow the typing, and our keyboard embedded at the bottom of the same page. It
replaces stock's `search_page` (a T9 dialog and SQL `LIKE '%x%'`). A Chinese title also matches the
initials of its pinyin (`zjl` finds 周杰伦).

No hook, no new import, no thread. One page-scoped timer; nothing runs outside the page's widgets.

## The page

Drawn exclusively by LVGL (`lvsearch_open` in `patch/lvsearch.c` + `patch/lvgl/lvsrch.c`, with
embedded LVGL keyboard `patch/lvkb.c` + `patch/lvgl/lvkb.c`, [lvgl](lvgl.md#keyboard-and-search);
the retired AWTK Search UI was removed from `patch/search.c`). Window 320 x 450 (numbers in
`patch/search.h`).

- **Field** (x 12, y 8, 250 x 36, radius 18): rendered with `lvkb` (`lvkb_config`, `lvkb_text`,
  `lvkb_set_text`). Placeholder `Search`. A tap on the field shows the keyboard (`lvkb_show(1)`).
- **X** (x 270): a 36 px glass disc with a white x. Back, as the hardware Back key.
- **Chips** (row y 48, 30 high; pills 26 high, 6 px under the field and 6 px over the line): each as
  wide as its text plus 12 px a side, 6 px apart. Five English chips are wider than the screen, so
  the row scrolls sideways (a tap selects). Every chip is a pill with neutral highlighting for the
  selected chip. Local searches offer all five chips. Remote searches omit Playlists.
- **List** (y 84 down): LVGL scrollable result list (`patch/lvgl/lvsrch.c`), padded by the keyboard
  height while the keyboard is shown.
- **Rows** (60 px, no headers): 44 px thumbnail at x 12 (round for an artist, 4 px corners
  otherwise), title 21 px and grey line 18 px from x 68, chevron on artists, albums and playlists
  (none on songs). Grey line: `Artist`, `Album · <artist>`, `Song · <artist>`, `Playlist`.
- **Empty state**: keyboard up, the recent searches or a blank list. `No Results` for a query with
  no match.

**Thumbnails** use the cover cache, decoded lazily in `patch/lvsearch.c` (168 px cache file
box-reduced to 44 px, one per tick while idle).

- Album and song: the cache file of artist + album (`cc_album_key`); a song without one takes the
  library album's (`cc_page_cover`). Artist: the first of their albums that has a cover. Playlist
  or no file: the placeholder.

## Recent searches

The last 5 queries the user committed to, newest first. Committed means a tap on a result or the
keyboard's action key with a non-empty field. Typing saves nothing.

- Trimmed; an empty query is ignored. A query that folds the same (`se_fold`) moves to the top.
  The file is written only when the list changed.
- File `/mnt/data/m1plus/search-history`: UTF-8, one query per line, newest first, at most 63 bytes
  a line. Read once at open. A file that is oversized, has more than 5 lines, an empty line, a
  long line, a control character or a repeat is **no history at all** and is left alone until the
  next save (all or nothing). A failed write keeps the old file.
- Shown when the field has no terms and nothing is listed: header `Recently Searched`, then 50 px
  rows with the query and an x. Nothing is shown with no history. No Clear button.
- A tap on the x (44 x 50 zone) removes the entry. A tap elsewhere on a row puts the query into the
  field and applies it at once, without saving or reordering. Crossing the x boundary cancels both actions.
- With the payload off the page does not open, so the file is neither read nor written.

## Live search

`lvsearch_open` embeds the LVGL keyboard (`patch/lvkb.c`) directly in the page's window, so nothing
flashes when the page opens or the user types.

1. `search_open()` calls `lvsearch_open` (`se_eng_open` loads the matcher state). It returns -1 when
   LVGL cannot open; callers then fall back to stock's `search_page`.
2. Committed text changes set a 200 ms debounce; Pinyin still being composed is not searched until a
   candidate is taken.
3. The page tick applies pending queries after debounce and decodes one cover per idle tick.
   Replacing results cancels a pending tap or long press. Cover updates preserve it.
4. The library is read once at open: artists (`0xf004`), albums (`cc_albums`), playlists (`0xf00b`),
   copied; songs (`0xf001`) left in `*pdeq_showlist`, not copied. The songs query is last and
   `g_class_type` is set back to `0xf001`. Search never touches the cover-task list.
5. Another page's query replaces `*pdeq_showlist`. Validity is checked on return and on song tap; a
   stale list is re-read and searched again.
6. The keyboard hides on a list drag and on the action key (`Search`); tapping the field shows it
   again.

## Matching

Everything works on code points; the query and each record are folded the same way.

- Case: ASCII, Latin, Greek and Cyrillic.
- Latin diacritics through one range table: `é ü` give `e u`, `ß` gives `ss`, `ø` `o`, `æ œ þ ĳ`
  give `ae oe th ij`. NFD marks are dropped.
- Kana: katakana becomes hiragana; half-width katakana is composed with its dakuten. A dakuten
  stays a distinction (`か` is not `が`).
- Full-width Latin and digits become ASCII; all spaces `' '`; typographic quotes and dashes ASCII.

The query splits at spaces into at most 8 terms. A record matches when every term is a substring of
its key: the folded fields joined by a space, so a term cannot match across two fields. Keys are
cut at 160 code points.

| Type | Key fields |
|---|---|
| song | title (file name when none), artist, album |
| album | album, artist |
| artist, playlist | name |

`Unknown Artist` and `Unknown Album` are never results.

**Quality tiers** (`se_test`): 0 when the key's first field is the whole query, 1 when the key
starts with the first term, 2 otherwise.

**Incremental filtering.** Matches are kept per type, in library order, with their quality. A new
query that starts with the previous one can only match what matched before, so only those are
tested. For songs, a selective prefix (up to 4096 matches and at most half the list) is also
copied to the unused end of the candidate array. Backspacing within that prefix rechecks those
songs and ranks them again. Leaving the prefix or reloading the library discards the copy.

**Pinyin initials.** For records with a character in U+4E00..U+9FFF a second key is built where each
such character is the set of its readings' initials. The better quality of the two keys is kept.
It is built only when the first key found nothing or only quality 2, so a Latin title that is the
query ranks above 周杰伦, and a library without Chinese costs nothing extra.

- The initials come from the keyboard's pinyin engine ([keyboard](keyboard.md) "Hanzi to pinyin").
  The matcher holds the decoder (1 MB) from the first tick until the page closes. A keyboard
  view takes a separate hold on first use of Chinese. Only the last `pinyin_release` closes a
  decoder opened by `pinyin_hold`, so a nested prompt can close without losing the parent's dictionary.
  Per character: `get_lemma_id` first (0 = not in the dictionary; never ask `get_splids_for_hanzi`,
  it crashes), then the splids, then the first letter of each spelling (Zh, Ch, Sh are z, c, s).
  The three members are pinned in `PINYIN_PINS` (`tools/pod_pins.py`).
- **Polyphones: every reading counts.** 行 gives h and x, so `yh` and `yx` both find 银行. More
  matches than the right reading, never fewer; the engine has no frequency to pick one.
- A term is initials only: `zhou` does not find 周. A term of 1 letter matches any character with
  that initial. A mixed Latin and initials query (`jay zjl`) does not match: accepted.
- Memory: a 20,992 byte table (one byte per character) and a palette of at most 254 initial sets,
  freed with the page. Without the dictionary or with an engine that fails to open, the search runs
  as before.

## Rows by chip

A favourite song's row has a grey star after its title ([favset](favset.md)).

- **Top Results** (30 rows): best quality first, then types in the order artists, albums,
  playlists, songs, each in library order.
- **A type chip** (Artists 100, Albums 100, Songs 200, Playlists 100): that type's matches, best
  quality first. Selecting a chip builds its rows from the matches already known (no query), resets
  the list to the top and scrolls the chip row so the chip shows.

| Row | Tap |
|---|---|
| artist | `albums_open_artist`: the Artists page's tap ([albums](albums.md)) |
| album | `cc_open_album(NULL, 0, stock row)`, our album page |
| playlist | `songs_open_playlist(id, name)` |
| song | the tapped song alone as the queue (`lvse_play_start`): its record copied into a temporary deque and played by `so_play_own` at index 0 (class `0xf001`, no `loadSongList`, mode kept), the same under every chip. A missing file toasts `Storage unavailable`. Resume restores the saved queue. Stock's fallback uses library order |

A tap is a press and lift within `SC_DRAG_PX` on the same row. Back returns to Search.

**Long press.** A press held `RM_LONG_MS` on a result row opens an LVGL `lvm_sheet` with compact
cover header over the page (only on local library results, never on recent searches or a server
source's results); the release afterwards opens nothing. There is no "..." glyph.

| Row | Sheet |
|---|---|
| song | the track sheet of the Songs page (`rowmenu_open_src`; Add to Playlist is `picker_open_rec` on the record) |
| album | the album sheet (`rowmenu_open_album`, acts `pins_album_act`, key `cc_album_key`); not for "Unknown Album" |
| playlist | the playlist sheet (`rowmenu_open_playlist`, acts `pins_playlist_act`); Pin Playlist writes no cover keys, so the Home tile shows the placeholder |
| artist | Play, Shuffle \| Pin Artist / Unpin Artist (`rowmenu_open_rows`; `songs_play_artist`); the pin row only for a name the Artists page can pin |

The sheet's `row` is the record's place in `se.lists[kind]` and the acts read the record from there,
so a rebuilt row list changes nothing. `se_free_data` (the library read again) closes the sheet, and
a stale song list (`se_valid`) leaves Add to Playlist doing nothing.

## Entry points

- **`search_open_in(scope)`**: `SEARCH_ALL`, `_ARTISTS`, `_ALBUMS`, `_SONGS`, `_PLAYLISTS` (0..4,
  the chip order); another value returns -1. All five scope chips stay visible with `scope`
  pre-selected so the user can switch tabs at any time. Recent searches are shared. Albums,
  Artists, Songs and Playlists use it on pull-down. Albums, Artists and Songs also use it from "…".
- **Songs page**: its Search calls `search_open_in(SEARCH_SONGS)`. The stock page opens when it returns < 0.
  Other lists on that page search the whole library.
- **Menu and Extras**: the Search item (ID 21, `ACT_SEARCH`; hidden by default, listed on Extras, movable to the Main Menu in Settings)
  calls `search_open()`, falling back to the stock page. Back returns to the menu at the same place.
- **Album page**: untouched. Stock's own search disc there still opens the stock page.

## Over a library source

`search_open_src(src)` / `search_open_src_in(src, scope)` (`NULL` or `&lib_stock` = the local
search; Navidrome: [subsonic](subsonic.md) "What the user sees") keep the page but let the server match.

- The debounced text (480 ms) calls `sba_search`; rows are the cached `LS_SEARCH_*` lists in the
  server's order, all one quality. `lvse_work` loads them when the request leaves LOAD.
- `lvse_sync_model` resets the shared retry budget and samples `sba_cover_gen` before requesting
  thumbnails. All pending rows share that value so a cover arriving between two requests is seen.
  The page checks the generation on idle ticks when `ls_cover_due` fires. Only pending slots
  retry on a change. Decoded artwork stays visible.
- A spinner shows while a request is out. An empty answer
  says `No Results`, offline (`SBA_NOWIFI`) "Connect to Wi-Fi first", a failure the source's line.
- Taps: artist `albums_open_src`, album `album_open_src`, song `so_play_src` (an undownloaded DSD
  track asks `ls_dsd_confirm`). A remote open with `SEARCH_PLAYLISTS` returns -1.
- Recent searches live in `<Navidrome cache>/search-history`, apart from the local file.

## Titles of another list

`search_titles_open / _hold / _query / _match / _close` give the Podcasts search inside a show
([podcasts](podcasts.md) "Search inside a show") this page's folding, terms and pinyin initials
for a list of titles: one key per title, no page, no library. It refuses while a Search page
exists, and the Search page refuses while it is held. The initials engine is held only on request.
A term of only digits is a whole number there (`se_num_find`); the library search keeps the plain
substring test.
