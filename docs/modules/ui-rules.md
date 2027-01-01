# UI rules

**Sources:** `tools/pod_roles.py` (colour and size roles), `tools/awtk_text.py` (text model), `patch/lvgl/lvcore.c`
(shared LVGL drawing), `tools/pod_ui.py`, `patch/common.c`. **Tests:** `test/pod/` (hit tests in `test/pod/harness.py`,
widths in `test/pod/i18n.py`).

## Widgets and layout (AWTK assets and stock pages)

- **Preserve names.** Restyle, move or hide named widgets; never rename or delete. `widget_lookup(win, name, TRUE)` is
  recursive, so reparenting is safe.
- **Hit testing ignores `visible`.** Hide = `visible=false` + `sensitive=false`; decorative overlays `sensitive=false`.
  AWTK takes the first child (from the top) that is enabled, sensitive and contains the point. Every control's centre
  must reach it, at least 44 px each way.
- **A button inside an insensitive parent never gets its touch.** Page tests ask the hit test on the page as the payload
  left it; paint order proves nothing.
- **Trailing controls of a card are one column; a control with nothing to do is hidden.**
- **Normal windows are 450 px tall** (under the 30 px `system_bar`); only fullscreen pages take 480. Lists use stock
  structure `list_view` > `scroll_view` + `scroll_bar_m` with stock `list_item` rows; bare `list_item`s fall to the
  light default theme (white on white).
- **Window theme first.** A widget's style resolves in its window's theme (`styles/<window name>.bin`, or its `theme`
  property) before `styles/default.bin`. Page-local styles change one page only.
- **No close animation on windows a "play from here" loop can pop** ([slide safety rule](boot.md#slide-safety-rule)).
- **Naming:** the user sees "M1+ Music"; internal names are `m1plus`.
- Rebuilt rootfs must not exceed stock (`fwtool` enforces); one change per package where possible.
- **The Pod is its own view:** every Pod row opens a Pod level, never one of our full pages. A function without a
  Pod-designed level is left out of the Pod ([ipod](ipod.md)).

## Text width

`demo` links AWTK statically with stb_truetype; no FreeType. `canvas_draw_text` draws glyph by glyph and
`canvas_measure_text` adds the same.

- **Width = truncated glyph advance + 1 px per glyph.** Scale = `font_size / (hhea ascender - descender)`.
- No hinting, kerning, OpenType features or per-glyph fallback (one font file covers every script). Composite glyphs
  only with plain offsets.
- A glyph the font lacks counts as 4 px. Only `glyf` outlines; cmap format 4 is searched trusting its header fields
  (`mod_boot.stb_lookup` is a port used by font checks).
- Use `StbText` (`tools/awtk_text.py`) to model widths, always with the font of the tree being built.
  `tools/stb_raster.py` rasterises the same way for previews.

## Text and colour roles

Values and names are in `tools/pod_roles.py` (assets) and `lvu_pal` (LVGL, `patch/lvgl/lvcore.c`). Rules:

- One secondary grey everywhere; a darker grey only for the muted partner of a label.
- One red, for a row or action that deletes or loses data (label and glyph).
- Pressed list rows and keys share one grey, stored one blue level off so the accent can map it
  ([accent](accent.md)). A row on a card presses to the raised surface.
- Text must pass 4.5:1 on a pressed row ([theme](theme.md)).
- **Toggles:** on = light grey pill with black knob; off = dark grey with white or grey knob. Read by brightness and
  knob side, not hue.
- **Action pill:** the one action a page's head offers is a solid pill (`pill_light` in LVGL), whatever its state
  (download, pause, retry, play). A pill that only reports ("Searching…") stays grey. On an empty page the first pill
  is solid, a second one grey.
- **Play / Shuffle pair:** equal actions, so one colour for both (`lvu_pal.pair`); one solid beside one grey reads as a
  toggle.

## Headings

- **Group caption** names a group of rows (Settings, Wi-Fi, Search, Extras): small grey.
- **Content section title** heads the content (A-Z letters, Podcasts sections, Home shelves): larger white.
- Never mix: a new heading takes one of the two.

## Empty and loading states

A page with no rows shows one grey line or its loading spinner, centred across the page and in the room between the
kept header and the window bottom. Keyboard pages centre it between field and keyboard. A status belonging to a row
stays in the row (Sync Now, Wi-Fi rows, a Connecting line).

## Bottom sheets and menus

- **Scrims** dim the status bar too: it is a window of its own above the page (`m1_bar_scrim`,
  [accent](accent.md#background)).
- **Item sheets** (an item's actions, [rowmenu](rowmenu.md)) are in groups, top to bottom, each only when the item has
  it: Play, Shuffle | Go to, Pin, Add to Playlist, Favorite | Play Next, Play After | Download, Info | Select | what
  removes something, last and red. One hairline between two groups, none inside a group. A song has two pages
  ([rowmenu](rowmenu.md#what-the-user-sees)).
- A long press or a row's "..." opens a bottom sheet; a navbar "..." opens a floating card under the button (Select
  first) unless its rows do not fit there.

## Segmented control

One look with Search's chips, painted by `lvu_put_seg`: a neutral glass rail with a raised selected pill, no accent fill,
no hairlines. Segments are equal and fill the width; Search's chips are as wide as their text and scroll. The box given
stays the touch area.

## Confirm dialog

Yes/no questions use the confirm dialog: [overlays](overlays.md#confirm-dialog).
