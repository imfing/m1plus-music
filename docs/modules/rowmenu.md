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
- Track sheet ([ui-rules](ui-rules.md)), two swipeable pages, the same in every list: **Go to Album**, **Go to Artist**,
  **Add to Playlist**, **Favorite** / **Undo Favorite** | **Play Next**, **Play After** (not "Play Last"); then
  **Pin / Unpin Song**, **Get Info** | **Remove from Playlist**. A row the song cannot have is missing, its page stays:
  the break is fixed (`RM_PAGE`), not by the count. A server's song has [a few other rows](#a-library-sources-rows).
- Destructive rows are red, and no accent tints their glyph.

## Actions

Go to Album and Go to Artist need the tag, and inside an album page there is no Go to Album (`no_album`); they open what
Now Playing's do ([playmore](playmore.md#go-to-album--artist)). Pin shows for card songs only ([pins](pins.md#album-long-press-and-song-pins)). Remove from Playlist shows only on a page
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
[tidal](tidal.md)), from the same `rm_track_rows`. Add to Playlist is the server's own playlists and Favorite the
server's star, no stock call. The second page has **Go to Track Radio** (TIDAL only) and **Download** / **Cancel Download** in place
of Pin; **Remove Download** is at its end, red, above Remove from Playlist (an own playlist). On TIDAL the star's words
are **Add to Collection** / **Remove from Collection**, as its page is called, in every menu and toast
(`ls_fav_word`). Play Next / After pass the source's
queue record to `upnext_add`, which skips the file test for a known stream address; an undownloaded DSD track
asks `ls_dsd_confirm`, and Remove Download asks first everywhere (`ls_remove_dl`). Get Info reads the source's data for a
server record.

## Sheets from a table

`rowmenu_open_rows` opens a bound menu from a table of rows; the callback runs once the sheet has closed. The album and
playlist forms (`rowmenu_album_rows`, `rowmenu_playlist_rows`) are Play, Shuffle | Pin, Add to Playlist | Play Next, Play
After, run by `pins_album_act` / `pins_playlist_act` ([pins](pins.md)). Artist, song and folder pins, and Folders rows,
have their own shorter tables. A server's album has one table for its page's card and a hold on it in TIDAL's or Subsonic's Downloads
(`lvt_srv_rows`, `lvt_srv_act`).

`rowmenu_t.no_next` (Folders, while `upnext_refusal` would refuse) leaves Play Next and Play After out. The Queue page
builds its own sheet in the same order ([queue](queue.md)).
