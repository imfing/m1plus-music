# Library rows

**Sources:** `patch/rows.c`, `patch/rows.json` (pinned demo edits), `tools/mod_ipodrows.py` (row assets),
`tools/mod_lists.py` (page themes).

A compact row look for **stock's own** list pages (the fallbacks and stock's jump list; our library pages are LVGL):
taller art, one-line titles that end in an ellipsis instead of all scrolling at once.

Demo's row constructors hold their sizes as `addiu` immediates and an asset can only choose the pitch, so the geometry is
pinned edits (`patch/rows.json`; the build refuses a mismatch) plus a small payload function. Folders divides `yoffset`
by the new pitch; the stock `>> 6` divisions stay pinned.

## The demo edits

- Immediates: pitch, body, rebind size, cover width, text boxes, Playlists labels, cover batch, the cover thread's
  thumbnail size and the album page header cover. Navbar builders: [album-page](album-page.md), [navbar](navbar.md).
- Each ordinary row constructor's `widget_set_children_layout` call becomes `compact_set_row_layout`; the layout string
  stays in the delay slot.
- The Folders, Artists and Songs rebinds' title `widget_resize` calls are nops.

## The row fit

`compact_set_row_layout` calls the stock function, then, only if the layouter is the pinned stock default, points it at a
copy of its vtable whose layout slot is `compact_row_layout`: it gives the text the remaining width, calls the stock
layout, and places the cover and last label. Anything unexpected is left to stock. It does not relayout: every pass
computes the same values and `widget_resize` / `widget_move` return early.

## The repeated disc

`rows_track_icon` replaces the icon call in the Songs and queue rebinds: the file-format disc is hidden, place icons and
`icon_playing` stay. The playing row keeps the widget as its marker (`np_row_playing`), restacked at the row's end, and a
recycled row restacks it back. Folders, Search and Playlists are untouched.

## Safety

`tools/reach.py` walks an over-approximate call graph from `main` and `platform_init`, except through the navigator's
open-by-name dispatcher. No function holding an edit is reachable, except `parse_albumcovertask_thd`, which starts at
boot and sleeps until a task arrives; its only edit is the thumbnail size, and its producers are not reachable at boot.

- No prologue is rewritten; the payload runs only where the patched instruction ran.
- Every patched caller reloads `$gp` from its stack slot.
- The fit hides and shows nothing, so hit testing is unchanged.
- The immediates and nops are static: the way back is a stock re-flash.

## Row assets and page themes

`tools/mod_ipodrows.py` sets the new row height in the row `ui/*.bin` files and the jump list's template row.
`tools/mod_lists.py` writes a theme for each page in `PAGES` (library lists, the jump list, the queue drawer, Search),
derived from the tree's `default.bin` so lists follow the theme. `srlabel_item_gray26_style` is defined there because
stock names it for the artist line and no theme does. Page slide transitions are left alone (loop hazard), and so is the
confirm dialog's two-row layout (its `confirminfo_bg` image draws the divider).
