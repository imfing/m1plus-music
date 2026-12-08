# Menu and Extras layout

**Sources:** `tools/pod_pages.py` (rows, actions), `tools/pod_ui.py` (assets), `patch/menu.c`
(runtime arrangement). User instructions: the
[guide](../guide.md#find-your-way-around).

The M1+ Music Home menu and Extras: which rows exist, their order, and what the user may hide.

## Menu instances

| Instance | Layout |
|---|---|
| Home | No navbar; list y 10–440. Home pins, Daily Mix, Recently Played and the mini player may be shown |
| Normal | 50 px navbar with Back, title and Now Playing; no Home-only sections or mini player |

Both use stock `list_view > scroll_view` with `scroll_bar_m`, 52 px `list_item` rows and the
stock row theme. The asset contains one row per `ITEMS` entry, then Extras. Never hard-code the
row count: Pod, Podcasts, Search, Radio and Audiobooks are items too. Item ids are frozen (`ITEM_IDS`, asserted at build): `home-menu` stores them, so a new item is appended, never inserted, removed or reordered.

Default shown IDs are `12345`: Cover Flow, Albums, Artists, Songs and Playlists. Extras is
always visible and last. Later items are hidden by default and live in Extras:

| ID | Char | Item |
|---|---|---|
| 18 | `j` | Settings (stays reachable from the Extras navbar; cannot be off) |
| 19 | `k` | Pod |
| 20 | `l` | Podcasts |
| 21 | `m` | Search (the library search page, else the stock `search_page`; Library group) |
| 22 | `n` | Radio ([radio](radio.md); Library group after Podcasts) |
| 23 | `o` | Subsonic (Streaming group; [subsonic](subsonic.md)) |
| 24 | `p` | Audiobooks ([audiobooks](audiobooks.md); Library group after Podcasts) |

Their actions and pages are defined once in `pod_pages.py`.

Hidden rows are invisible, insensitive, parked at y 0 and restacked after shown children.
`menu_arrange` sets positions, `virtual_h` and a clamped scroll offset, preserving the user's
place when a page returns to the foreground. The scroll bar and hit tests follow that layout.

## Home content

Child order is the Home pins, shown rows, the three sections, hidden rows, spacer. The sections are the Daily Mix section, the Recently Played shelf and the Listening Stats card (ids `SC_DAILY` 0, `SC_SHELF` 1, `SC_WEEK` 2; letters `SC_CHARS` d, r, l), in that order unless the
Sections page ([below](#sections-page)) saved another; `mn_arrange` reads `SECTIONS_FILE` each time and stacks and places them in that order. The pins are first, so the rows sit below their height (`PIN_H`, 130 or 256 px; [pins](pins.md)).
`menu_pins`, `menu_daily`, `menu_shelf` and `menu_lsweek` share `mn_section` to show/resize/hide their section and
arrange again without losing scroll position. A hidden section contributes no height; each shown one adds its own (the card's is `LHC_SEC_H`), and the spacer follows the last.

The mini player is hidden/insensitive `pod_minibar`, at (8, 384), 304 × 56, followed only by the
Home pins' long press sheet (`rm_scrim`, `rm_card`, [pins](pins.md)); it is the last child apart from those. A queued track shows it and the 64 px `pod_pad` spacer, letting the final list item
scroll above the floating pill. Details: [mini player](minibar.md), [Home pins](pins.md), [Daily Mix](dailymix.md),
[Recently Played](recent.md), the [Listening Stats card](listens.md#home-card) and the [cover build line](homecover.md).

## Sections page

Settings → Home Screen → **Sections** (`m1plus_sections`, kind `sections`, `menu_sections_opened`; the last page in `PAGE_ORDER`) replaces the Recent Albums, Daily Mix and Listening Stats switches. It is the Main Menu page's
look with one caption, `pod_hdr0` "Below the Menu" (`SECTIONS_TITLES`), and three `edit_rows` (ids 0 Daily Mix, 1 Recent Albums, 2 Listening Stats, glyph `pod_ic_lsstats`), each with a handle. The code is the single-list mode of `m1_wl_*` in
`patch/lift.c` (`m1_wl_open_list`: one caption, `n == total`, marks and veils by the `on_bits` of each id, so an off row stays in place and keeps its handle). A tap toggles the row's own
setting (`dailymix_toggle`, `recent_toggle`, `lshome_toggle`; their files `home-daily-mix`, `home-recent-albums`, `home-listening-stats`: [dailymix](dailymix.md), [recent](recent.md), [listens](listens.md#home-card)); a lift by the handle moves the row (`sc_reorder`, `m1_moved`) and
saves the order. The restore button asks "Restore the default sections?" and, on Yes, turns all three on and saves the default order `drl`. Home applies the changes when it is next laid out (to-foreground),
as the switches did. Back on the Home Screen page, **Regenerate Daily Mix** follows the Daily Mix setting (`page_refresh`, [settings](settings.md)).

`/mnt/data/m1plus/home-sections` (`SECTIONS_FILE`) holds the section letters in order (`sc_save` always writes all three and a newline, e.g. `rdl`, default `drl`). `mn_sections` reads the file's letters in turn, skips unknown or repeated ones, then adds the sections it does not name in the default order (Daily Mix, Recent Albums, This Week): no file is `drl`, `r` is `rdl`, `l` is `ldr`, `x` is `drl`. A failed save leaves the file and the rows as they were.

## Saved menu

`/mnt/data/m1plus/home-menu` contains `<shown IDs in order>[-<off IDs>]` with an optional final
newline. Characters are `ID_CHARS` (`0`–`8`, then `a`–`p`); total file length must be nonzero
and less than `MENU_FILE_MAX` (28 bytes: 25 item characters, the `-`, a newline and NUL).

- Each ID may appear once across both parts; at most one `-` is allowed.
- Settings cannot be off. Unknown characters, duplicates or oversized/missing data select
  the default menu with no off items.
- An empty body represented by a newline, or `-`, is valid: only Extras is shown.
- Showing an item clears its off flag; hiding it again returns it to Extras.

`parse_menu_full` and `mn_load` implement the same rules; tests compare a corpus and random
inputs. `format_menu`/`mn_save` serialize off IDs in Extras order. Saves are atomic; failures
restore the prior state.

## Main Menu page

Settings → Home Screen → **Main Menu** (`m1plus_mainmenu`, `menu_custom_opened`) is an Edit-mode list ([selmode](selmode.md)
"Reorder"). The rows, their layout and the lift are `m1_wl_*` in `patch/lift.c` (`m1_wl_t`), shared with the Control Center page
([pulldown](pulldown.md)); `menu.c` keeps the order, the save and the two callbacks (`cm_toggle`, `cm_reorder`). Two captions, `pod_hdr0` "On Home" and `pod_hdr1` "In Extras" (the Extras captions' style, 40 px, insensitive,
`MENUCFG_TITLES`), both always shown, with the shown items in menu order under the first and the hidden ones in
the default order under the second (`m1_wl_layout`; an empty section keeps its caption).

Each row (`edit_rows` in `tools/pod_ui.py`, glyph and label placed by `mod_icons.apply_pod_rows`) has the select mark
`pod_markN` (`selected` / `unselect`, SG_MARK px, its box at `SG_MARK_X` 8 so the ink starts at x 10, the left edge of the Settings cards) at the left, the glyph and label SG_SEL_COL
right, and on a shown row the handle picture `pod_handleN` (`sg_cfghandle`, the grey #8E8E93 twin of `sg_handle`, centred at
SG_HANDLE_CX). A hidden row has no handle and a veil `pod_dimN` (black, alpha #71, over the glyph and the label: ink reads
#8E8E93). Marks, handles and veils are insensitive pictures; the row takes every touch.

- **Tap** anywhere on the row (`wl_on_row`, then `cm_toggle`): show or hide the item (a shown one joins the end of the menu and loses its
  off flag; a hidden one moves to the second section). Saved at once and atomically; a failed save is undone.
- **Lift:** a press in a shown row's handle zone (x SG_HANDLE_X .. + SG_HANDLE_W) lifts the row at once through the shared
  `patch/lift.c` (`wl_start`). The lift's view is the "On Home" caption (it stays at y 0, so its local coordinates are
  the content's); `count` is the number of shown rows, `top` the caption's height. The rows are widgets, so the page places them
  (`wl_float`, after every move and, through `m1_lift_t.moved`, every tick of the edge timer): the lifted row at the finger in
  its pressed look (the stock row's #242426, the same as `SG_FLOAT_BG`) and last in the child order, the others closed up
  around the slot (`m1_lift_vrow`). Stock's press grabs the touch at the row, so `m1_lift_start`'s own grab is refused and a row
  takes no move once the finger is outside it: the moves, the release and the abort are bound on the `pod_scrollview` itself.
  The drop writes the new order (`cm_reorder`, one atomic save; a failed save puts the row back); a release in place, an abort
  or the window's end writes nothing. A lifted row's own click does nothing (`m1_wl_t.skip`). As in Edit mode, a finger within SG_EDGE of the
  list's top or of SG_BAR_H + SG_EDGE above its foot scrolls the list on a timer.
- The list is `2 * HDR_H + 25 * ROW_H` high; the page keeps the changed row in view.

The navbar carries a restore button, `btn_restore` (Lucide `rotate-ccw`, `pod_nav_restore`): the capsule's left cap on the 214 slot with Now
Playing as the right cap, like the Extras page's Settings button but with its own name (`navbar(restore=True)`; the title is an ellipsis label ending at 214). A tap asks "Restore the default Main
Menu?" in the confirm dialog ([overlays](overlays.md)); on Yes (`cm_restore`) the shown list becomes `DEFAULT_MENU` in default order, the Extras off flags stay except
for the items now shown, one atomic save (a failed one is undone), and the page lays out again from the top. No or a dismissal changes nothing.

The Control Center page ([pulldown](pulldown.md)) has the same rows, captions (`PULLDOWN_TITLES`) and restore button through the same code.

## Extras and its settings

`EXTRAS_GROUPS` defines Play, Library, Collections, Streaming (Subsonic, Tidal) and Tools. Extras shows items absent from
the main menu unless they are off; empty groups have no header. Each `pod_hdr0..4` is a 40 px
insensitive view with the group caption (18 px secondary-grey #AAAAAA text ink at x 17, the left of the rows' glyph ink, label box x 14; `pod_roles.CAPTION_*`; on the Main Menu, Settings > Extras and Control Center pages `extras_headers(x=EDIT_HDR_X)` puts the box at x 7 so the ink is at x 10, the line of the Settings cards and the marks), not a clickable row. Shown headers/rows are restacked
in display order; hidden children follow. A missing header only removes that heading.

The navbar's `btn_settings` replaces the menu's Settings row on this page. It opens the
same Settings page, and failure to find it binds nothing. Existing names such as
`pod_rowN`, `pod_listview`, `pod_scrollview` and `scroll_bar_m` remain unchanged.

Settings → Extras lists only items hidden from the main menu, in the Main Menu's row look
(`edit_rows` without a handle: the order is the groups' and fixed): a mark at the left, on when the item appears on Extras; an
off row has the veil. A tap anywhere on the row toggles it. Settings has no row. Rows stay in place while toggled; Extras
rereads the file when foregrounded. Both pages use `extras_display`/`extras_layout` and the C
equivalents; stock relayout is tested with headers and variable-height sections. Its navbar has the same `btn_restore`: "Show all items in Extras?",
then `xc_restore` clears the off list (every item listed again; the Main Menu list is untouched), saves, and lays the page out again from the top.

Stock destinations retain Home-dispatch fallback. Collection rows use the Songs page;
Genres/Composers use the Artists page; Update Library uses [our page](libupdate.md); Tidal and CD Ripper use stock pages.
See [Songs](songs.md), [Artists](artists.md) and [settings](settings.md).

## Other page assets

The navbar, icon slots and title widths follow [navbars](navbar.md). Cover Flow's
`view_covers`, caption/progress/cancel widgets must match `CF_*` in `offsets.inc`; landscape
rotates content inside the body without rotating the navbar. See [Cover Flow](coverflow.md).
Screenshot is a Developer action, not a menu item; its indicator/countdown is documented
in [Screenshot](screenshot.md).
