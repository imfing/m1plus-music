# Navbars: one reference, every page on it

**Sources:** `patch/lvgl/lvlist.c` (LVGL navbar, `collapse_at`, `put_title`), `patch/lvgl/lvcore.c` (glass pieces),
`tools/mod_icons.py` (`glass_piece`, `capsule_piece`), `tools/mod_ipodrows.py`, `tools/mod_polish.py`,
`patch/rows.json`, `tools/mod_lists.py`.
Moving between pages never makes Back, the title or the right-hand icons jump. LVGL pages and the stock pages we keep
share one set of slots.

## Slots and glyphs

In the 50 px bar: Back at the left (stock's 80 px button), the title 20 px and left aligned, up to three action slots and
Now Playing at the right edge. Glyph centres of the right side are 46 px apart, ending at Now Playing's x 290
(`NAV_CF_X`, `NAV_VIEW_X`, `NAV_VIEW_W` in `patch/offsets.inc`). A page with fewer buttons leaves the left slots empty.

## Glass pieces

Our pages show a glass Back disc and the right-hand actions as **one glass capsule**, Now Playing included. The images
(`ah_nav_*`, `pod_nav_*`) are slices of one capsule, so adjacent pieces abut exactly.

- **Whole capsules.** A visible piece with a cut side always has a piece flush against that side. A page with nothing
  beside Now Playing shows the disc `ah_nav_np`.
- A pressed lone disc is lighter glass; a capsule piece keeps the rest glass with a round highlight on its glyph, so the
  capsule stays one pane.
- Every slot's glyph is drawn right of its button's centre so that all glyphs are evenly spaced while the touch targets
  stay on stock's slots.

## Small titles

On lists with a large heading, `collapse_at` sets the scroll offset at which the small navbar title appears
(`SG_COLLAPSE`; cover and artist headers have their own). `put_title` gives it the space up to the leftmost button and
ellipsizes. In select mode the selection title takes its place ([selmode](selmode.md)).

## Stock pages

Stock pages keep their title bars on stock's slots. The changes are pinned:

- **Assets:** stock settings pages with a stock Back get the glass Back and Now Playing discs
  (`mod_ipodrows.glass_navbar`, `NAVBAR_UI_EDITS`, stock rectangles asserted).
- **Code-built bars:** button positions are immediates in `patch/rows.json` `immediates`, applied by
  `tools/pod.py patch_rows`; titles are made 20 px by the `navtitle` recipe (`tools/mod_lists.py`) and `mod_polish`.
  Title widths stay stock: they only decide where a long title ends.
- `navbar_btnbackplayer_style` draws its glyph 2 px left of an `img_btn_style` button of the same box (measured on the
  device), so a stock Now Playing sits 2 px further right. The shift is per style, not a rule of `icon_at`.

Left alone:

- The equalizer and screen-saver / Atmosphere LED switches in the bar (they would overlap Now Playing).
- Select mode of the stock lists, a transient mode with its own buttons.
- Search's Back is narrower: the stock edit field starts beside it.
- Now Playing's own header, the dialogs, the stock Home, Tidal, the HiFi store, AirPlay, DLNA and the CD ripper.
