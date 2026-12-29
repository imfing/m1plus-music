# Keyboard in the stock Tidal > Search page (and the Genres guard)

**Sources:** `patch/tidalkb.c` (`tidal_kb_focus`), `patch/tidalkb.h`; `add_tidal_keyboard` in
`tools/pod_ui.py` (the asset edit); `TIDALKB_SITE`, `TIDALKB_SEARCH`, `TIDALKB_PINS` in `tools/pod.py`. Genres guard:
`patch/tidalgen.c` (`tidal_genres_parse`), `GENRES_SITE`, `GENRES_PINS` in `tools/pod_pins.py`.
Stock's Tidal > Search page has one edit, `search_edit`, and used to pop stock's T9 for it. We embed
our pad **inside the stock page** with `keyboard_attach` ([keyboard](keyboard.md)): Tidal's toolbar
and search bar stay, the pad sits at the bottom over the history and results, and the typed text
shows in the bar. No page of ours opens (a separate keyboard page would change the navbar style). One call-site hook ([payload](payload.md) hook 27); no ACT id, page id or
settings file; nothing at boot.

## Stock behaviour we rely on

- The page init focuses `search_edit` with `edit_set_focus(edit, 1)`, which pops T9. The hook sits on
  that call.
- Stock's search routine (`stock_tidal_search`) reads only the edit's text, writes the 5-entry
  history, shows the waiting state and starts the search; an empty text shows a warning.
- A tap on a history row writes its text into the edit and searches, without telling us.
- The search threads only download; a timer parses the answer onto the result deques and rebuilds the
  list from the whole deque. Stock clears the deques only in the tab buttons and the page init.
- AWTK's `edit` never emits a click. Only the bar's `list_item` turns a tap into `EVT_CLICK`, and
  only if no child answers `RET_STOP`. A `view` has no on_event, so a touch on our field passes on
  to the `list_item`.

## The asset

`add_tidal_keyboard` (build time) adds our field and the shared pad to `ui/tidal/tidal_serach_page.bin`
and asserts the stock layout: the field sits in the search bar's `list_item` beside stock's
`search_edit` (kept, because stock looks it up, but hidden and insensitive at run time). Taking our
widgets out gives the stock bytes.

## Hook

`jalr edit_set_focus` in the page init becomes `jal tidal_kb_focus`. Everything is decided once, in the
init, before anything is changed.

- `keyboard_attach` runs in the init (it only looks widgets up by name). **Any failure** (a keyboard
  already up, an asset without our widgets, a handler that will not bind, no navbar button) detaches,
  hides our widgets (else the unbound pad covers the page and the field takes the edit's taps) and runs
  stock's `edit_set_focus`: **T9 as before**. A second Tidal search page gets T9 too.
- Every change is written into the stock edit, because stock's search reads only that.
- The action key runs stock's search on a non-empty trimmed text and hides the pad. A tap on the bar
  shows it again.
- A history tap writes the edit without telling anyone, so a page-scoped poll (`tk_tick`) copies a
  changed edit into the bar and hides the pad.
- The navbar Search button is bound by stock before the hook, and AWTK runs the newest handler first:
  ours commits pending pinyin and answers `RET_STOP`.
- Destroy removes the poll and detaches.

No kill-switch check: a tap-only hook on a stock page relies on its stock fallback.

## Two constraints

- `EVT_CLICK` must be bound on the edit's parent `list_item`: an AWTK `edit` never emits a click, only
  the bar's `list_item` does, and only if no child answers `RET_STOP`.
- Stock clears the result deques only in the tab buttons and the page init, and its timer rebuilds the
  list from the whole deque. So a new search from our key first resets limit, offset, deques and scroll
  for all three result kinds (`tk_reset_results`). This runs on the UI thread, so it is safe with a
  download in flight.

## Genres guard

Stock's Tidal > Genres page downloads `https://api.tidal.com/v1/genres` in a thread
(`tidalGenresThd`). The page's timer (`0x4b9224`) then calls `parseTidalGenresJson`. The parser
walks the root as an array whatever its type and pushes a `{ name, path, image }` record onto
`*deqTidalGenre` for each child. It stores a field only when that child holds a string of that name.
An error answer is a JSON object (`{"status":401,"subStatus":11003,"userMessage":…}` for an expired
token), so each member becomes a record with every field NULL. The list build then calls
`strlen(name)` (`0x4b95f8`) with no check, demo dies and the watchdog reboots the player. The row tap
has the same flaw: `strcpy(.., path)` at `0x4b98e8`.

Hook 50 turns the timer's `jalr parseTidalGenresJson` into `jal tidal_genres_parse`. Stock's parser
runs first. If any record lacks its name or path, the hook clears the deque and returns -1, so the
timer takes its own failure path: back to the Tidal page and the "Load Failure / Please check the
network" dialog, the same as for an answer that does not parse. A good or empty list passes through
untouched. The hook is tap-only and has no kill-switch check.
