# Menu and Extras layout

**Sources:** `tools/pod_pages.py` (rows, actions), `tools/pod_ui.py` (assets), `patch/menu.c` (saved
menu and section order for Home and Extras), `patch/lvhome.c` + `patch/lvgl/lvhom.c` (LVGL Home),
`patch/lvextras.c` + `patch/lvgl/lvlist.c` (LVGL Extras), `patch/lvedit.c` + `patch/lvgl/lvlist.c`
(LVGL Main Menu, Extras and Sections editors), `patch/lift.h` (`m1_moved`). User instructions: the
[guide](../guide.md#find-your-way-around).

The M1+ Music Home menu and Extras: which rows exist, their order, and what the user may hide. Home
([lvgl](lvgl.md#home)), Extras ([lvgl](lvgl.md#extras)) and the Settings > Home Screen editors
([lvgl](lvgl.md#settings-and-grouped-cards)) are drawn by LVGL from `patch/menu.c` and
`patch/lvedit.c`.

## Menu items

| Instance | Layout |
|---|---|
| Home | Full-height LVGL list (`lvhome_open`); Home pins, Daily Mix, Recently Played, Listening Stats and the mini player may be shown |
| Normal | 50 px navbar with Back, title and Now Playing; no Home-only sections or mini player |

`ITEMS` in `tools/pod_pages.py` defines all 25 rows plus Extras (always visible and last). Never
hard-code the row count: Pod, Podcasts, Search, Radio, Subsonic and Audiobooks are items too. Item
ids are frozen (`ITEM_IDS`, asserted at build): `home-menu` stores them, so a new item is appended,
never inserted, removed or reordered.

Default shown IDs are `12345`: Cover Flow, Albums, Artists, Songs and Playlists. Extras is always
visible and last. Later items are hidden by default and live in Extras:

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

`menu_home` (`patch/menu.c`) reads `MENU_FILE` and `SECTIONS_FILE` into `lve_model`, filling shown
rows (followed by Extras) via `pod_menu_word`; `menu_home_tap` dispatches row taps to `pod_menu_tap`.

## Home content

`patch/lvhome.c` (`lhe_model`) populates `lve_model` from Home's modules (`menu_home`, `pins_home`,
`recent_home`, `dailymix_home`, `lshome_home`, `minibar_home`, `homecover_home`) and
`patch/lvgl/lvhom.c` (`lay_out`, `on_draw`) places them top to bottom: optional cover build pill,
Home pins (`PIN_H`, 130 or 256 px; [pins](pins.md)), shown menu rows (`AB_ROW_H`), and the three
sections below the menu — Daily Mix (`SC_DAILY` 0), Recent Albums (`SC_SHELF` 1) and Listening Stats
(`SC_WEEK` 2; letters `SC_CHARS` d, r, l) — in the order `mn_sections` reads from `SECTIONS_FILE`
([below](#sections-page)). A hidden section contributes no height; each shown one adds its own
(`DM_SEC_H`, shelf height, `LHC_SEC_H`).

The floating Liquid Glass mini player (`put_bar`) sits at `(MB_X, MB_Y)` over the bottom of the list
and adds `MB_PAD` to the scroll height so the final item scrolls clear of it. Details:
[mini player](minibar.md), [Home pins](pins.md), [Daily Mix](dailymix.md),
[Recently Played](recent.md), the [Listening Stats card](listens.md#home-card) and the
[cover build line](homecover.md).

## Sections page

Settings → Home Screen → **Sections** (`POD_SECTIONS_PAGE`) opens in LVGL via `lvedit_sections_open`
(`patch/lvedit.c` + `patch/lvgl/lvlist.c`). It shows three reorderable rows (`LVE_SC_DAILY`,
`LVE_SC_SHELF`, `LVE_SC_WEEK`: Daily Mix, Recent Albums, Listening Stats) under "Below the Menu".
A tap (`lve_sc_toggle`) toggles the row's own setting (`dailymix_toggle`, `recent_toggle`,
`lshome_toggle`; their files `home-daily-mix`, `home-recent-albums`, `home-listening-stats`:
[dailymix](dailymix.md), [recent](recent.md), [listens](listens.md#home-card)); dragging by the
handle (`lve_sc_drop`, using `lvl_drag` and `m1_moved`) reorders and saves via `lve_sc_save`. The
restore button (`LVE_ACT_RESTORE` -> `lve_sc_restore`) asks "Restore the default sections?" and, on
Yes, turns all three on and saves the default order `"drl"`. Every committed change calls
`lvhome_changed()` so Home updates on return. Back on the Home Screen page, **Regenerate Daily Mix**
follows the Daily Mix setting ([settings](settings.md)).

`/mnt/data/m1plus/home-sections` (`SECTIONS_FILE`) holds the section letters in order (`lve_sc_save`
always writes all three and a newline, e.g. `"rdl"`, default `"drl"`). `mn_sections` / `lve_sc_load`
read the file's letters in turn, skip unknown or repeated ones, then add any unnamed sections in the
default order (Daily Mix, Recent Albums, Listening Stats): no file is `"drl"`, `"r"` is `"rdl"`,
`"l"` is `"ldr"`, `"x"` is `"drl"`. A failed save leaves the file and the rows as they were.

## Saved menu

`/mnt/data/m1plus/home-menu` (`MENU_FILE`) contains `<shown IDs in order>[-<off IDs>]` with an
optional final newline. Characters are `ID_CHARS` (`0`–`8`, then `a`–`p`); total file length must be
nonzero and less than `MENU_FILE_MAX` (28 bytes: 25 item characters, the `-`, a newline and NUL).

- Each ID may appear once across both parts; at most one `-` is allowed.
- Settings (`POD_SETTINGS_ID`) cannot be off. Unknown characters, duplicates or oversized/missing
  data select the default menu (`DEFAULT_MENU`) with no off items.
- An empty body represented by a newline, or `-`, is valid: only Extras is shown.
- Showing an item clears its off flag; hiding it again returns it to Extras.

`parse_menu_full` and `mn_load` / `lve_mn_load` implement the same rules; tests compare a corpus and
random inputs. `format_menu` / `lve_mn_save` serialize off IDs in Extras order (`POD_EXTRAS_ORDER`).
Saves are atomic (`home_write_atomic`); failures restore the prior state.

## Main Menu page

Settings → Home Screen → **Main Menu** (`POD_MENUCFG_PAGE`) opens in LVGL via `lvedit_mainmenu_open`
(`patch/lvedit.c` + `patch/lvgl/lvlist.c`). Two sections, "On Home" and "In Extras"
(`lve_mm_heading`), show the shown items in menu order above the hidden ones in default order, with
toggle marks (`lve_mm_mark`), drag-to-reorder handles on shown rows (`LVL_ROW_NOHANDLE` and
`LVL_ROW_DIM` on hidden rows), and a Restore Defaults navbar button (`LVE_ACT_RESTORE`,
`pod_nav_restore`).

- **Tap** (`lve_mm_toggle`): show or hide the item (a shown one joins the end of the menu and clears
  its off bit; a hidden one moves to "In Extras"). Saved at once and atomically (`lve_mm_commit` ->
  `lve_mn_save`); a failed save restores the prior order and off bits.
- **Reorder** (`lve_mm_drop`): dragging a shown row's handle in `lvl_view` (`patch/lvgl/lvlist.c`)
  moves the row live; on drop (`LVL_DROP`), `lvl_drag` supplies `(from, to)`, `m1_moved` (`patch/lift.h`)
  computes the new order, and `lve_mm_commit` writes it atomically (restoring the old order on
  failure) and notifies Home (`lvhome_changed()`).
- **Restore** (`lve_mm_restore`): asks "Restore the default Main Menu?" via `pod_confirm`
  ([overlays](overlays.md)); on Yes, resets the shown list to `lve_mn_defaults` (`DEFAULT_MENU`),
  keeps Extras off bits for items still hidden, saves atomically, and resets scroll to top.

The Control Center page ([pulldown](pulldown.md)) uses the same `lvl_view` editor in `patch/lvedit.c`
(`lvedit_pulldown_open`).

## Extras and its settings

Extras (`POD_EXTRAS_PAGE`) opens in LVGL via `lvextras_open` (`patch/lvextras.c` +
`patch/lvgl/lvlist.c`, [lvgl](lvgl.md#extras)). Settings → Home Screen → **Extras**
(`POD_EXTRASCFG_PAGE`) opens in LVGL via `lvedit_extras_open` (`patch/lvedit.c` +
`patch/lvgl/lvlist.c`).

`EXTRAS_GROUPS` (`POD_EXTRAS_TITLES`) defines Play, Library, Collections, Streaming (Subsonic,
Tidal) and Tools. `menu_extras_items` (`patch/menu.c`) lists items absent from the main menu unless
turned off; empty groups have no header. The Extras navbar includes `LVX_SETTINGS`
(`pod_nav_settings`) to open Settings (`pod_open_settings`) in place of a menu row.

Settings → Extras (`lvedit_extras_open`) lists items hidden from the main menu in their fixed group
order (`lve_ex_rebuild`, `LVL_ROW_CHECK`, no reorder handles): checked when shown in Extras, dimmed
when off. Settings (`POD_SETTINGS_ID`) stays locked on and dimmed in Tools when not on Home. A tap
(`lve_ex_toggle`) flips the item's off bit and saves atomically (`lve_mn_save`); Extras re-reads the
file when foregrounded (`lvx_front` / `lvx_work`). Its navbar restore button (`lve_ex_restore`) asks
"Show all items in Extras?", clears all off bits (leaving the Main Menu list untouched), saves, and
resets scroll to top.

Stock destinations retain Home-dispatch fallback. Collection rows use the Songs page;
Genres/Composers use the Artists page; Update Library uses [our page](libupdate.md); Tidal and CD
Ripper use stock pages. See [Songs](songs.md), [Artists](artists.md) and [settings](settings.md).

## Other page assets

The navbar, icon slots and title widths follow [navbars](navbar.md). Cover Flow's `view_covers`,
caption/progress/cancel widgets must match `CF_*` in `offsets.inc`; landscape rotates content inside
the body without rotating the navbar. See [Cover Flow](coverflow.md). Screenshot is a Developer
action, not a menu item; its indicator/countdown is documented in [Screenshot](screenshot.md).
