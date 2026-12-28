# Item sheets: the track rows' "..." menu and its forms

A grey "..." at the right end of every track row opens a bottom sheet in the look of Now Playing's More sheet ([playmore](playmore.md)).

`patch/rowmenu.c` decides the rows and does what they say; the page's view draws them. A page calls
`rowmenu_bind_view(rm, popup, show)`: `show` is given the rows and draws [the menu](lvgl.md#menus), and a tapped
row comes back through `rowmenu_tap`. Albums and Playlists give the menu the album and playlist rows
(`rowmenu_album_rows`, `rowmenu_playlist_rows`) and act on `RMA_*` themselves.

**Sources:** `patch/rowmenu.c` / `rowmenu.h` (rows, open, close, the actions), `patch/lvalbum.c` (`lvt_show`),
`patch/lvgl/lvmenu.c` (the sheet and the card), `patch/songinfo.c` (Get Info, [songinfo](songinfo.md)),
`patch/upnext.c` (`upnext_add`, [queue](queue.md)), `patch/songops.c` (`so_add`), `patch/picker.c`,
`tools/mod_icons.py` (`RM_MENU_ICONS`, `RM_DOTS`), `patch/offsets.inc` (`RM_*`), `tools/pod_i18n.py`.

## What the user sees

- **The "..."**: the Lucide ellipsis (24 px, `rm_dots`) in grey, no accent, in a `RM_MORE_W` 44 px tap zone ending
  at `RM_MORE_RIGHT` 310, or beside an A-Z rail at `RM_MORE_RIGHT_RAIL` 284. The title ends `RM_INK_GAP` 10 px
  before the glyph's ink. A tap there opens the menu. Select mode has no "...": a tap marks the row.
- **Long press**: a row held `RM_LONG_MS` 500 ms opens the same menu while the finger is still down; the release
  afterwards does nothing. Folders ([folders](folders.md) "Long press") has it with no "..." on its rows: an audio
  file opens the track sheet, a folder the sheet below. The Podcasts and Audiobooks pages have their own sheets
  ([podcasts](podcasts.md) "Pages and controls", [audiobooks](audiobooks.md) "The page").
- **The sheet**: full-width 50 px rows at the window's foot over a scrim whose tap closes it, a bare 24 px Lucide
  glyph at x 14 (the accent with one picked, [accent](accent.md)) and the 18 px label from x 48.
- **Groups** ([ui-rules](ui-rules.md) "Item sheets"): one hairline between two groups, none inside a group or above
  the first row. The track sheet, top to bottom:
  **Pin Song** / **Unpin Song** (`pin` / `pin-off`; a song of the card only), **Add to Playlist** (`list-plus`), **Favorite** (`star`; "Undo Favorite" with the filled star `rm_ic_unfav` when the track is a favourite), **Get Info** (`info`) |
  **Play Next** (`list-start`), **Play After** (`list-end`) | **Remove from Playlist** (a stock playlist's songs page only). The label is "Play After", not "Play Last". No Go to Album / Go to Artist.
- **Destructive rows** (Remove from Playlist, Remove from Queue) have the red label `RED_RGB` and the red `list-x` glyph `pod_ic_remove_red` (in `ACCENT_GLYPH_NOT`: no accent tints it), as the other sheets' Delete rows.

## Actions

**Pin Song** / **Unpin Song** shows for a song of the card (not a source's row); see `docs/modules/pins.md`. **Remove from Playlist** shows only on a page that registered it with `rowmenu_set_remove` (a stock playlist's songs page) for a playlist song record (`REC_ID` over 100). `rm_track_rows` decides both at every open (five to seven rows). The row calls the page's function with the menu's record copy after the sheet closed ([playlists](playlists.md) "Remove from Playlist").


| Row | What it does |
|---|---|
| Play Next / Play After | `rowmenu_open_src` copies the row's `stSongInfo` into a one-row deque (`_create_deque("stSongInfo")`, `_deque_push_back`, as `albums_open_artist` builds its carrier), so a list read again under the open menu cannot pull the row away. The row calls `upnext_add(rows, after)` (0 Play Next, 1 Play After), destroys the deque, closes the menu, then toasts with `pod_toast`. |
| Add to Playlist | closes the menu, then the page's `*_add_one(row)`: a bit for that row in the page's own select bitset , `so_add(cls, count, sel, 1, valid, ...)` (our picker, `patch/picker.c`, or where it cannot open the stock one with the stock selection vector filled with that row), the bitset cleared again. |
| Favorite | stock's own star calls on the row's copy (`manage_myfav` 0x4eff4c: `checkFavExist`, then `deleteMusicFromFav` or `addMyFav`; the table Now Playing's star and the Playlists page's Favorites read). The state is read at every open (`rowmenu_open_src` sets the label and the glyph's image) and again after the call: a call that changed nothing toasts "Adding Failed", else "Added to Favorites" / "Removed from Favorites". An open Favourites list is not read again until its page returns to the front. |
| Get Info | closes the menu, `songinfo_open(rec)` on the row's copy, frees the copy ([songinfo](songinfo.md)). |
| a tap beside it | closes the menu (and drops the copy). |

The menu also closes when the page reads its list again (the row is an index into the old list), when the window goes behind another and when the page is destroyed.

| `upnext_add` | Toast (13 languages in `tools/pod_i18n.py`) |
|---|---|
| `UPNEXT_ADDED` | "Playing Next" (Play Next), "Added to Queue" (Play After) |
| `UPNEXT_STARTED` | none: nothing was playing, the row is the queue and plays; the page stays (opens nothing, unlike a row tap, which opens Now Playing) |
| `UPNEXT_EMPTY` | "Adding Failed" (the stock `msg_addfailed`; cannot happen from a row) |
| `UPNEXT_STREAM` (also while a Radio station connects, plays or is paused) | "Not available while streaming" |
| `UPNEXT_FOLDER` | "Not available for folder playback" |
| `UPNEXT_PODCAST` | "Not available for podcasts" |
| `UPNEXT_MISSING` | "File not found" with the card in, "Storage unavailable" without it (`so_missing`) |
| `UPNEXT_FULL` | "Queue is full" |
| `UPNEXT_MEMORY` | "Not enough memory" |
| `UPNEXT_DLNA` | "Not available while DLNA is on" |

## A library source's rows

`rowmenu_open_src(rm, row, rec, add, src)` (the pages pass their `src`, NULL for the card's library) shows the same sheet for a Navidrome track ([subsonic](subsonic.md) "Row sheet"), five rows (Download, Favorite, Get Info | Play Next, Play After): the Add to Playlist row is **Download**
(`rm_ic_dl`), **Cancel Download** (`rm_ic_cxdl`, waiting or running) or **Remove Download** (`pc_ic_trash`, on the card) from `src->row` (`ls_row_t.dl`), in place of Add to Playlist; Favorite / **Undo Favorite** follows `ls_row_t.fav`
and goes through `src->act(LS_ACT_FAVORITE)` (no stock myfav call); the words and glyph of the third row are set at every open (Add to Playlist and `rm_ic_add` again for the stock library). Download, Cancel and Remove are
`src->act` (`LS_ACT_DOWNLOAD`, `LS_ACT_CANCEL_DL`, `LS_ACT_DELETE_DL`); the row re-paints when `src->gen` moves. Play Next / Play After hand `src->queue_row(rec)` (a stock queue record: the stream address or the local file, its
synthetic id added to the queue map by `sba_queue_add`) to `upnext_add`, which skips the file test for a stream address whose id the map knows; the source shows why when it cannot (offline and not downloaded). An undownloaded DSD
row asks `ls_dsd_confirm` instead ("Download to Play?"). Get Info is `songinfo_open` (it reads the source's data for an `nd://` record).

## Sheets from a table

`rowmenu_open_rows(rm, row, rows, n, fn)` opens a bound menu with a table of `rowmenu_row_t` (words, glyph, act) and
`RM_GROUP` breaks; a tapped row calls `fn(row, act)` once the sheet has closed. The next `rowmenu_open_src` puts the
track words back. Users:

| Sheet | Rows (act) |
|---|---|
| Album (`rowmenu_open_album`: Albums long press, a Search album result, the Recently Added album grid, Home's Recently Played, an album pin on Home) | Play, Shuffle \| Pin Album / Unpin Album, Add to Playlist \| Play Next, Play After (`RMA_*`) |
| Album page "..." (the library's, [album-page](album-page.md)): under the button | Select \| Pin Album / Unpin Album (a titled album), Add to Playlist \| Play Next, Play After (20 px `pod_ic_vs*` glyphs) |
| Playlist (`rowmenu_open_playlist`: the library's Playlists long press, a playlist pin on Home, a Search result) | The album sheet's six rows with Pin Playlist / Unpin Playlist |
| Home: a pinned artist, a Search artist result | Play, Shuffle \| Unpin Artist (Search: Pin Artist when not pinned) |
| Home: a pinned song | Play \| Unpin Song |
| Folders: a folder row | Play, Shuffle \| Add to Playlist \| Play Next, Play After (`RMA_*`); the last group is left out while `upnext_refusal()` is not 0 |

**`rowmenu_t.no_next`** (set by the page before each `rowmenu_open_src`; the Folders page sets it from `upnext_refusal()`) leaves Play Next, Play After and the break before them out of the track sheet: Pin Song, Add to Playlist, Favorite, Get Info. Any other page leaves it 0.

The Queue page ([queue](queue.md) "Row edit") builds its own sheet (`patch/lvqueue.c`) with the `RMQ_*` acts: Play Next, Play After | Remove from Queue (red).

The album sheet's rows go to `pins_album_act` ([pins](pins.md)) on the Albums page, the Recently Added grid and Recently Played; the playlist sheet's go to `pins_playlist_act` (the Playlists page and the Home pin). `rowmenu_upnext_toast` formats the toast of any `upnext_add` status.
