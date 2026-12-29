# Menu, Home and Extras

**Sources:** `tools/pod_pages.py` (rows, actions), `patch/menu.c` (saved menu and section order), `patch/lvhome.c` +
`patch/lvgl/lvhom.c` (Home), `patch/lvextras.c` (Extras), `patch/lvedit.c` (the Main Menu, Extras and Sections
editors), `patch/lvgl/lvlist.c` (their lists), `patch/lift.h` (`m1_moved`). User instructions: the
[guide](../manual/chapters/02-home-and-control-center.md).

The M1+ Music Home menu and Extras: which rows exist, their order, and what the user may hide.

## Menu items

`ITEMS` in `tools/pod_pages.py` defines every row, with its action; Extras is always visible and last. Never
hard-code the row count. Item ids are frozen (`ITEM_IDS`, asserted at build): `home-menu` stores them, so a new item
is appended, never inserted, removed or reordered. A new item is hidden by default and lives in Extras (the default
menu is `DEFAULT_MENU`). Settings cannot be off, so it stays reachable.

## Home

`lvhome_open` opens the LVGL window and starts the Home modules: `pins.c`, `recent.c`, `dailymix.c`, `minibar.c`,
`homecover.c`, `lspage.c` (`lshome_start`). `home_menu_opened` (`patch/home.c`) only records the entry window and
hides the stock grid. The modules own their files, covers, timers and actions: each fills its part of an `lve_model`
(`lvhome.h`), answers a tap and calls `lvhome_changed` when it has something new; the next tick at rest reads it.
`lay_out` (`patch/lvgl/lvhom.c`) places, top to bottom: the [cover build pill](homecover.md), [pins](pins.md), the menu
rows, then [Daily Mix](dailymix.md), [Recently Played](recent.md) and the [Listening Stats card](listens.md#home-card)
in the order of `SECTIONS_FILE`. A hidden section has no height. The [mini player](minibar.md) floats over the bottom.

- Boot has no hard cut or white flash: cached pin and recent covers are decoded within a budget (`LHE_WARM_MS`)
  before frame 0, and the page fades in from black.
- Under the fullscreen `screensaver_page`, Home keeps the status bar colour, so unlocking never flashes a black bar.
- Without memory, at open or on the way back from another page, the Home instance falls back to Shanling's stock grid
  (`lvh_page.lost`). The user reaches it on purpose from [Settings > Developer](home-guard.md).
- An album's cover (a pin, Recently Played) flies into the album page and back, the mini player's to Now Playing.
  Both are layers in Home's window; meanwhile the modules are told that another window is in front (`*_home_over`),
  as they share the album lists and the cover worker.
- The mini player blurs what is under it, so a change that touches it redraws it whole. A pull up opens Now
  Playing; a swipe is the next or previous track.
- A held cover rises over its sheet. A pin that then moves closes the sheet and follows the finger
  ([pins](pins.md#reorder)).
- LVGL stops in Home while another page is in front; its frame and place stay. A new accent or background restarts
  it. Home's log block is written without `fsync` as another page takes its place.

## Sections page

Settings > Home Screen > **Sections** (`lvedit_sections_open`): Daily Mix, Recent Albums and Listening Stats under
"Below the Menu". A tap toggles the section's own setting ([dailymix](dailymix.md), [recent](recent.md),
[listens](listens.md#home-card)); the handle reorders. Restore turns all three on in the default order. Every
committed change calls `lvhome_changed`.

`/mnt/data/m1plus/home-sections` (`SECTIONS_FILE`) holds the section letters `d` (Daily Mix), `r` (Recent Albums), `l`
(Listening Stats) in order, then a newline. A reader skips unknown or repeated letters and adds the unnamed sections
in the default order `drl`. A failed save changes nothing.

## Saved menu

`/mnt/data/m1plus/home-menu` (`MENU_FILE`) is `<shown ids in order>[-<off ids>]` with an optional final newline, one
character per id (`ID_CHARS`), shorter than `MENU_FILE_MAX`.

- Each id appears at most once across both parts, with at most one `-`. Settings cannot be off.
- Unknown characters, duplicates, a missing or oversized file: the default menu with nothing off.
- A lone newline or `-` is valid: only Extras shows.
- Showing an item clears its off flag; hiding it returns it to Extras.

`parse_menu_full` and `mn_load` / `lve_mn_load` implement the same rules; tests compare a corpus and random inputs.
Saves are atomic (`home_write_atomic`); a failure restores the prior state.

## Main Menu page

Settings > Home Screen > **Main Menu** (`lvedit_mainmenu_open`): "On Home" (menu order, drag handles) above "In
Extras" (default order). A tap shows an item (at the end of the menu) or hides it; a drag reorders; each is saved at
once. Restore Defaults asks, then resets the shown list and keeps the off flags of items still hidden.

## Extras and its settings

Extras (`lvextras_open`) lists the items that are neither on Home nor off, as rows under the group headings of
`EXTRAS_GROUPS` (empty groups have none), which stick while scrolling. It opens with the small title; pulling down
shows the large one. The navbar has Settings and Now Playing. Back in front, the list is read again.

Settings > Home Screen > **Extras** (`lvedit_extras_open`) lists the items hidden from the main menu in group order,
checked when Extras shows them. Settings stays checked and dimmed when it is not on Home. A tap flips the off flag.
Restore shows all of them and leaves the main menu alone.

Stock destinations keep their Home-dispatch fallback. Collection rows use the [Songs](songs.md) page, Genres and
Composers the [Artists](artists.md) page, Update Library [our page](libupdate.md); Tidal and CD Ripper use stock pages.
Screenshot is a Developer action, not a menu item ([screenshot](screenshot.md)).
