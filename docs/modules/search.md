# Search

**Sources:** `patch/search.c` / `search.h` (folding, pinyin initials, ranking, recent history, title matcher),
`patch/lvsearch.c` + `patch/lvgl/lvsrch.c` (the page), `patch/lvkb.c` (the keyboard), model `tools/pod_search.py`
(reads the `#define`s of `patch/search.h`).

Our library search in the Apple Music manner: a field, chips (Top Results, Artists, Albums, Songs, Playlists), rows with a
thumbnail, live results and our keyboard on the same page. It replaces stock's `search_page` (T9 and `LIKE '%x%'`), which
remains the fallback when LVGL cannot open. A Chinese title also matches its pinyin initials (`zjl` finds 周杰伦). No
hook, no new import, no thread.

## The page

- The x is Back. Chips scroll sideways; a source's search has no Playlists.
- Rows: thumbnail (round for artists), title, a kind line; a chevron on all but songs. A favourite has its
  [star](favset.md).
- The keyboard hides on a list drag and on its Search key; a tap on the field shows it.
- **Thumbnails** come from the cover cache, one decoded per idle tick. A song without its own takes the album's; an
  artist the first album with one, via an in-memory artist-to-album index and per-artist cover key cache built lazily
  on the first fallback lookup.

## Recent searches

The last 5 committed queries, newest first; committed means a tap on a result or the Search key, never typing. A query
that folds the same moves to the top. They show when the field is empty, each with an x; a tap on the row runs it.

`/mnt/data/m1plus/search-history`: UTF-8, one query a line, at most 63 bytes. Oversized, more than 5 lines, an empty or
long line, a control byte or a repeat: **no history at all**, and the file is left until the next save.

## Live search

- Typing debounces; Pinyin still being composed is not searched until a candidate is taken. New results cancel a pending
  tap or hold.
- After the opening frame paints and while the host is idle (`!lvh_busy()`), local Search warms the pinyin engine and
  the four library lists one stage per tick (artists, albums and playlists copied, songs left in `*pdeq_showlist`). An
  early query finishes only the remaining steps. The songs query is last and `g_class_type` is set back to `0xf001`.
  The cover-task list is never touched.
- Another page's query replaces `*pdeq_showlist`, so it is checked on return and on a song tap, and re-read if stale.

## Matching

Query and records are folded the same way, on code points:

- case (ASCII, Latin, Greek, Cyrillic); Latin diacritics and NFD marks dropped, `ß` and ligatures expanded;
- katakana to hiragana, half-width composed with its dakuten, which stays a distinction;
- full-width Latin and digits to ASCII; spaces and typographic quotes and dashes normalised.

The query is up to 8 terms; a record matches when each is a substring of its key (title or name, then artist, album),
never across two fields. Keys are cut at 160 code points. `Unknown Artist` and `Unknown Album` are never results.

**Tiers** (`se_test`): the first field is the query, starts with the first term, or neither.

**Incremental filtering:** a query that extends the previous one tests only its matches; for songs a selective prefix is
also kept so backspacing is cheap.

**Pinyin initials.** Records with a CJK character (U+4E00..U+9FFF) get a second key, built only when the first key found
nothing or only the last tier, so Latin titles rank above it and a library without Chinese pays nothing.

- Initials come from the keyboard's pinyin engine ([keyboard](keyboard.md)), held from the first tick until the page
  closes; only the last `pinyin_release` closes a decoder `pinyin_hold` opened, so a nested prompt keeps the parent's.
- Per character call `get_lemma_id` first (0 = not in the dictionary): **never ask `get_splids_for_hanzi` for one, it
  crashes** (`PINYIN_PINS`).
- **Polyphones: every reading counts** (行 is h and x). Initials only (`zhou` does not find 周); mixed Latin and initials
  does not match.
- Without the dictionary the search runs without initials.

## Rows by chip

Top Results orders by tier, then artists, albums, playlists, songs, each in library order; a type chip shows that type by
tier. Each list is capped. Choosing a chip needs no new query.

| Row | Tap |
|---|---|
| artist | the artist's albums ([albums](albums.md)) |
| album | the album page |
| playlist | the playlist's songs |
| song | that song alone as the queue (`so_play_own`, class `0xf001`, mode kept), under every chip |

A missing file toasts "Storage unavailable". Auto-Resume restores the saved queue; stock's fallback uses library order.

**Long press** (local results only) opens the [sheet](rowmenu.md) for a song, album (not "Unknown Album"), playlist or
artist, with a cover header. A playlist pinned from here has no cover keys, so its tile shows the placeholder. The sheet
reads the record from the loaded lists; reading the library again closes it.

## Entry points

- `search_open_in(scope)` preselects a chip; the others stay usable. Albums, Artists, Songs and Playlists use it on pull
  down (the first three also from "..."); the Songs page searches songs from its own lists and everything from others.
- The Search item of the menu calls `search_open`. Stock's search disc on the stock album page still opens stock's page.

## Over a library source

`search_open_src` keeps the page and lets the server match ([subsonic](subsonic.md)).

- A longer debounce, then `sba_search` (or `tda_search` for TIDAL); rows are the cached server lists in the server's
  order, and Top Results interleaves the returned types round-robin so one type cannot fill the page. A spinner while a
  request is out; "No Results", "Connect to Wi-Fi first" or the source's error line.
- Thumbnail retries: `sba_cover_gen` is sampled before the requests, so a cover arriving between two is seen; only
  pending rows retry.
- An undownloaded DSD track asks `ls_dsd_confirm`. No Playlists scope. History is kept apart, in the source's cache.

## Titles of another list

`search_titles_*` gives [Podcasts](podcasts.md) this folding and initials for a list of titles. It refuses while a Search
page exists, and the page refuses while it is held. A digits-only term is a whole number there (`se_num_find`).

`search_filter_*` gives in-list search ([songs](songs.md), `patch/lvlists.c` for TIDAL Collection lists) the same
folding, multi-field keys and refcounted Pinyin initials in its own struct, so it works even over a parked Search page.
