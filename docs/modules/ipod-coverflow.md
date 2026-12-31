# The iPod page's Cover Flow screen

**Sources:** `patch/ipod_cf.c` (the screen), level `K_CF` and call-ins in `patch/ipod.c`, the shared renderer
`patch/coverflow.c` / `patch/coverflow.h`, `IPCF_*` in `patch/offsets.inc`.

The Pod's ([ipod](ipod.md)) **Cover Flow** rows open this level of the Pod page, not the full-screen Cover Flow
page ([coverflow](coverflow.md)). It has no timer of its own: the Pod's tick runs `ipcf_tick` at the pace of
`ip_want_ms`. It shares the depth renderer, cover cache files and keys, decode (`cc_decode`), albums query and
play path. The shelf's numbers are tuned against a photo of an iPod classic.

## The screen

The Pod's screen colour ([theme](ipod.md#appearance)) under its own title bar, with the centre cover facing you, turned
covers either side with reflections, and the album and artist below. Geometry is `IPCF_*`. Unlike the
full-screen page it shows seven covers.

Textures are decoded from the cache files shared with Cover Flow and the Albums grid
([covercache](covercache.md)) at `IPCF_ART` with exact area averaging and horizontal 1/2 and 1/4 mipmaps
(`coverflow_mip`), rendered with bilinear filtering (`cfg_t.smooth`). An album without a cached cover shows
the Pod placeholder; this screen never builds the cache. The frame and textures are one allocation made at
entry and freed on leaving; if it fails, the full-screen Cover Flow page opens.

## Albums, wheel and flip

- **Query:** the stock albums list (`loadLocalClassList(0xf003)`), read by the Pod page; paint never queries.
- **Order:** the shared Albums order (`albums-sort`). `ipcf_order_load` sorts a copy once a visit and
  `ipcf_arrange` moves the records of every read of the list into that order in place. A list of another size
  than the sorted copy keeps the stock order.
- **Start:** `ipcf_start` follows Settings > Library > Cover Flow > **Start At** ([coverflow](coverflow.md)
  "Shelf"). The album the shelf stops on is saved on close in the same `coverflow-position` file, so either
  shelf opens where the other was left.
- **Wheel:** the Pod's, with acceleration capped at `IPCF_MAX_TIER`; hard stops at both ends.
- **Centre button:** the album flips (`coverflow_flip`) into a track card; the wheel scrolls it and the centre
  plays. The card's picture for the turn is painted by the card's own code into `ipcf_face`
  (`ip_render_raster`); without it the flip turns a sketch.
- **Play:** the cover travels to Now Playing's place (`coverflow_morph`, `ipcf_go_*`), so MENU from that Now
  Playing runs it back to the covers. Nothing decodes meanwhile. The flip and travel clocks skip stalls
  (`anim_dt`), such as the first play after boot.
- **`>||` on the shelf:** while playing it pauses and stays; paused on the centre album's track it resumes and
  goes to Now Playing without a new start; otherwise it plays the centre album from its first present track.
- **MENU:** on the card flips back to the same album; on the shelf returns to the menu.

## Slide and decoding

The slide is a critically damped spring (`IPCF_TAU_MS`, capped at `IPCF_VMAX`). At burst speed the shelf folds
into a flat deck (`IPCF_FOLD_*`, `IPCF_DECK_Z`); a single step or steady turn stays open. When the finger
leaves the wheel the rest closes quicker (`ipcf_rush`). A gap over `IPCF_NEAR` albums is closed by skipping
whole albums, so decoding stays near the visible shelf.

Decoding is at most one cover per tick while sliding, and bursts up to `IPCF_BURST` within
`IP_DECODE_BUDGET_MS` when stationary, nearest the centre first, then towards the travel; none while flipped
or during a page transition. Paint renders only from resident textures and never decodes, queries or allocates.

## Limits

No search-by-letter, no artist or sort setting.
