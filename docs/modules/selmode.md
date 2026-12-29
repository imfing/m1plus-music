# Select mode (shared)

**Sources:** `patch/selmode.c` / `selmode.h` (the marks), `m1_sel_all_can` in `patch/common.c`, `patch/lvlists.c`
(`lvs_select`), `patch/lift.h`.

One multi-select for every list page: `m1_sel_t` holds the marks, and the look is
[LVGL's select mode](lvgl-lists.md#select-mode). Songs, a playlist's Edit, Folders, Playlists, Podcasts and My Stations
use it. New pages with a select mode use it too; stock multi-select stays only on stock fallback pages.

## API

The `m1_sel_*` calls are declared in `patch/selmode.h`. A page gives a predicate for which rows can be marked, and runs
its actions on the marks.

- `m1_sel_reset` is called for every new list, **after** the list the predicate reads is set.
- `m1_sel_move` keeps the marks with a dragged row; `m1_moved` (`patch/lift.h`) maps any index through a move.

The Update Library folder picker (`patch/lupick.c`) keeps its own path set instead: folders are chosen across levels and
a chosen folder covers its children.
