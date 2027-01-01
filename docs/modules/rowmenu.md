# Item sheets: the track rows' "..." menu and its forms

**Sources:** `patch/rowmenu.c` / `rowmenu.h` (rows, actions), `patch/lvgl/lvmenu.c` (the sheet and card),
`patch/songinfo.c` ([Get Info](songinfo.md)), `patch/upnext.c` ([queue](queue.md)), `patch/songops.c`, `patch/picker.c`,
`RM_*` in `patch/offsets.inc`.

A grey "..." at the end of every track row opens a bottom sheet in the look of Now Playing's [More](playmore.md) sheet.
`rowmenu.c` decides the rows and acts; the page's view draws [the menu](lvgl-lists.md#menus) (`rowmenu_bind_view`) and
returns the tapped row (`rowmenu_tap`).

## What the user sees

- The "..." is grey, never accented, left of an A-Z rail when there is one. Select mode has none: a tap marks.
- A hold (`RM_LONG_MS`) opens the same menu with the finger still down; the release does nothing. Folders has the hold
  only ([folders](folders.md)). Podcasts and Audiobooks have their own sheets ([podcasts](podcasts.md),
  [audiobooks](audiobooks.md)).
- Track sheet ([ui-rules](ui-rules.md)): **Pin / Unpin Song**, **Add to Playlist**, **Favorite** / **Undo Favorite**,
  **Get Info** | **Play Next**, **Play After** (not "Play Last") | **Remove from Playlist**. No Go to Album or Artist.
- Destructive rows are red, and no accent tints their glyph.

## Actions

Pin shows for card songs only ([pins](pins.md#album-long-press-and-song-pins)). Remove from Playlist shows only on a page
that registered it (`rowmenu_set_remove`) for a playlist song record (`REC_ID` over 100).

- **The menu works on a copy of the row's record**, so a list read again under it cannot pull the row away. It also
  closes when the page reads its list again (the row index is old), goes behind another window or is destroyed.
- **Play Next / After:** `upnext_add` on a one-row deque; the toasts per status are in
  [queue](queue.md#up-next-play-next--play-after).
- **Add to Playlist:** marks that one row in the page's selection and calls `so_add` ([picker](picker.md)).
- **Favorite:** stock's `manage_myfav` (`0x4eff4c`), the table Now Playing's star uses. The state is read at every open and
  again after the call: unchanged toasts "Adding Failed". An open Favorites list refreshes on return.

## A library source's rows

`rowmenu_open_src` with a source shows the same sheet for a Navidrome or TIDAL track ([subsonic](subsonic.md),
[tidal](tidal.md)): Download / Cancel Download / Remove Download (for sources with `LS_CAP_DOWNLOAD`),
TIDAL's own-playlist `Add to Playlist` (and `Remove from Playlist` inside owned TIDAL playlists), the
server's favourite (no stock call), no Pin, `Go to Track Radio` on TIDAL tracks, and `Go to Album`
(omitted inside an album page via `no_album`) / `Go to Artist` when known. Play Next / After pass the source's
queue record to `upnext_add`, which skips the file test for a known stream address; an undownloaded DSD track
asks `ls_dsd_confirm`, and Remove Download asks first everywhere (`ls_remove_dl`). Get Info reads the source's data for a
server record.

## Sheets from a table

`rowmenu_open_rows` opens a bound menu from a table of rows; the callback runs once the sheet has closed. The album and
playlist forms (`rowmenu_album_rows`, `rowmenu_playlist_rows`) are Play, Shuffle | Pin, Add to Playlist | Play Next, Play
After, run by `pins_album_act` / `pins_playlist_act` ([pins](pins.md)). Artist, song and folder pins, and Folders rows,
have their own shorter tables.

`rowmenu_t.no_next` (Folders, while `upnext_refusal` would refuse) leaves Play Next and Play After out. The Queue page
builds its own sheet ([queue](queue.md)).
