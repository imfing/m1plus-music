# Select mode (shared)

**Sources:** `patch/selmode.c` / `selmode.h` (the marks), `m1_sel_all_can` in `patch/common.c`,
`patch/lvgl/lvlist.c` and `lvs_select` in `patch/lvlists.c` (the chrome), `LIST_SEL_FILL` and `SG_SELALL_*` in
`offsets.inc`, `SELBAR_*` in `tools/mod_icons.py`.
**Preview:** `tools/preview/preview_selmode.py` (the album page's select mode).

## Purpose

One multi-select for every list page: `m1_sel_t` holds the marks, LVGL draws the mode
([lvgl](lvgl.md#select-mode)). Every page:

- nothing marked: the title reads "Select Items"; else "%d Selected";
- Select All reads "Deselect All" while every markable row is marked;
- Select All / Deselect All is a glass pill at the navbar's right (y 4, 42 high, right edge `SG_SELALL_R` 311),
  as wide as its 17 px label plus `SG_SELALL_PAD` 14 px each side; the title ends at `SG_SELALL_X`, the pill's
  left edge at its widest label (every language fits);
- the bar holds one centred glass capsule of icon-only buttons, floating over the rows: Add to Playlist and
  Delete, or one (Playlists, Podcasts: Delete, Unsubscribe). They are dim while nothing is marked;
- a marked row has a faint fill: the text colour at alpha `0x12` (`LIST_SEL_FILL`), the window's full width
  under mark, cover and text, not over the hairline.

## API

`m1_sel_t` (in the page's static struct): `bits`, `count`, `nsel`, `nmark`, `on`, `can`, `ctx`. `can(ctx, i)`
says whether row i can be marked (NULL: all rows).

| call | does |
|---|---|
| `m1_sel_reset(s, count)` | new list: nothing marked, `nmark` recounted through `can` (call after the list the predicate reads is set); 0 without memory |
| `m1_sel_free(s)` | the bits |
| `m1_sel_is`, `m1_sel_every` | row i is marked; every markable row is (and there is one) |
| `m1_sel_toggle(s, i)` | flips a markable row; 1 when it did |
| `m1_sel_toggle_all(s)` | all markable rows, unless all are: then none |
| `m1_sel_move(s, from, to)` | the marks follow a row moved from `from` to `to` (the rows between shift by one) |

The page runs Add / Delete on `bits` / `nsel`. `m1_sel_all_can` is the Select All on a bitset.

Songs, a playlist's Edit, Folders, Playlists, Podcasts and My Stations use it. The Update Library folder picker
(`patch/lupick.c`, `patch/lvedit.c`) keeps its own path set (folders across levels; a chosen folder covers its
children).

## Reorder

Reorder on playlists, My Stations and settings editors is handled natively by LVGL ([lvgl](lvgl.md)).
`patch/lift.h` provides the `static inline int m1_moved(int r, int from, int to)` index-remapping helper
used by `patch/lvedit.c`, `patch/radio.c` and `patch/songs.c` (computing where row `r` lands after moving
`from` to `to`).

## Notes

- New pages with a select mode use this module; stock multi-select stays only on the stock fallback pages.
