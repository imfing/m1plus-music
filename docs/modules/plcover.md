# Generated playlist covers

**Sources:** `patch/plcover.c` / `plcover.h` (`plc_art` and the stored choice), `patch/lvextra_pages.c`
(`lvplcover_open`), `patch/lvgl/lvcard_extra.c` (the Cover page card), `patch/dmart.h` (art pieces shared with Daily Mix,
defined in `patch/dailymix.c`), `tools/pod_plcover.py` (integer model and tables), `tools/preview/preview_plcover.py`,
`PLC_*` in `patch/offsets.inc`.

A playlist cover drawn from colours of the playlist's albums: a style, a palette and for Mesh a seed. `plc_art` is a pure
function: no file, no widget, no allocation. Styles are `PLC_STYLE_*` (Albums, which is the mosaic and is not drawn here,
Solid, Mesh, Sunburst, Stripes, Band); **their numbers are stored, so they never change.** The palette and each style are
defined by `tools/pod_plcover.py`, which the test compares pixels with. No style has a hard curved edge, so nothing is
anti-aliased; `side` is at most `PLC_MAX`.

## The stored choice

`/mnt/mmc/.m1plus/playlist-covers` (`PLC_FILE`; on the card like other state that references library items). A playlist is
its stock id **and** name, as a Home pin is, because ids are reused. A source's playlist never looks it up. Tones and seed
are frozen when the style is chosen, so the cover does not change with the songs.

```
M1PC1\n
<id>\t<style 1..5>\t<flags hex>\t<seed hex8>\t<0..3 tones rrggbb, a space between>\t<name>\n
```

- A bad header, a file over `PLC_FILE_MAX` or an unmounted card is no covers. A line that does not read is dropped; the
  first line of an id stays; at most `PL_MAX` lines. Names are cleaned and cut at 63 bytes as pins do.
- `flags` bit 0 (`PLC_FLAG_NAME`) draws the name on the cover; other bits are kept as read.
- The buffer is edited in place and written atomically; it is read again when mtime or size changed (one stat a call).
  A failed write keeps the file. Nothing is written without a card.
- `plc_get`'s `sig` hashes style, flags, seed and tones: a rename keeps it, any change to the picture changes it. Owners
  compare it, so a change shows at the next return to the front and an unchanged cover keeps its bitmap.
- `plc_set` with style 0 removes the entry; the seed is made once from id and name. `plc_rename` follows Rename,
  `plc_move` an Import that changed the id, `plc_forget` Delete.

## Where it is drawn

The Playlists page, the playlist's header and its Home pin (`grid_plc` in `patch/grid.c`, for pins) call `plc_art`
instead of the mosaic. **Name on Cover** draws the playlist's current name, white, up to two lines, on the header, the
Playlists grid (not list rows) and Home pins (`put_name` in `patch/lvgl/lvlist.c` and `lvhom.c`). No shadow: the styles'
tops are dark enough.

## Cover page

Opened from the header cover in the playlist's Edit mode ([songs](songs.md)) by `lvplcover_open`; local stock playlists
only, and not part of the Settings page tree. Six thumbnails with the chosen one ringed, the **Name on Cover** switch
(inert for Albums) and the note "Colours come from the albums in this playlist.".

- Tones come from the first album keys (tone cache or one cover decode); thumbnails are built a step a tick and show
  what a tap would store.
- A tap stores at once and the page stays; tapping the chosen one again takes the playlist's current colours. Albums
  removes the entry. A failed store toasts "Can't change cover".

## Cost

A tile is a few million instructions (`make test TEST=plcover PERF=1`), one a tick. The stack holds about 5 KB.

## Preview

`uv run python -I tools/preview/preview_plcover.py WORKDIR` writes the styles over six palettes, and names, under
`out/preview/`.
