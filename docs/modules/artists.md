# Artists

**Sources:** `patch/artists.c` (rows, order, sections), `patch/lvartists.c` (the page), `patch/azlist.c`,
`cc_name_keys` / `cc_key_cmp` in `patch/covercache.c`.

The Artists page, with Album Artists, Genres and Composers on the same code, and the name order it shares.

LVGL draws it. No hook. When LVGL cannot open, `artists_open` falls back to the stock page through the Home
dispatcher; a source's list (`artists_open_src`) then opens nothing. Split names are
[artist-split](artist-split.md); pictures are [artist-photos](artist-photos.md).

## Genres and Composers are the same page

`ACT_ARTISTS` with the row's Home tile as argument: `artists_open(0)` Artists, `HOME_GENRE`, `HOME_COMPOSER`.
The stock class listed is `0xf004`, `0xf006` (`getAllGenre`) or `0xf005` (`getAllComposer`).

- Their "..." card has Name alone: no Search row (`search_open_in` has no genre or composer scope) and no Show
  group. Empty says "Update Library first".
- Our name keys are **not** applied. A-Z is stock's order (comparator `0x5e44d8`; the "Unknown Genre / Composer"
  row, id -1, last) and Z-A is that reversed with the Unknown row still last.

## The page

- **Rows**: the name and a chevron; Artists and Album Artists also a round photo or placeholder. No playing
  marker.
- A tap on an artist or composer opens the [albums scoped to them](albums.md#scoped-to-an-artist) (Cover Flow if
  that window will not open); on a genre, [its songs](songs.md#a-genres-songs); on a source's artist,
  `albums_open_src`.
- **The "..." card** on Artists: **Search Artists** (`SEARCH_ARTISTS`), the **Show** group Artists / Album
  Artists (follows `artist_type`) and the **Name** sort, A-Z / Z-A. A source has Search, where it can, and Name.
  Show does what the stock switch does (`artists_set_type`: `artist_type`, `PLAYSET/ARTISTTYPE`, the stock
  page's reload flag), without its toast.
- **Order files** in `/mnt/data/m1plus/`: `artists-sort`, `genres-sort`, `composers-sort`; `a` is Z-A, anything
  else A-Z.
- **No count sorts**: stock rows are one representative song each and carry no counts.
- **Long press** (local Artists and Album Artists only): Play, Shuffle, Pin Artist / Unpin Artist
  ([pins](pins.md)). The Unknown Artist row has none, nor do genres and composers. `artists_find(name)` gives
  the row for a name as the page lists it, shared with Look up artist and the Home pins.
- The list is asked again when the page is in front (`artists_changed`), so songs deleted above never leave a
  stale row.

### Sections

Each row takes the rank of `cc_name_initial(name)`, then `az_sections` ([songs](songs.md#sections)). Genres and
Composers keep the stock order with the same labelling. Z-A mirrors the ranks, "#" last. The "Unknown ..." row
takes the rank of the row before it, so it cannot swallow that section. The rail needs two sections.

`az_prefs` reads the two Settings > Library switches once when a page opens: `appearance-index-rail` and
`appearance-headers`, each on unless the file is `0`.

## Order and the album Artist rule

Our name order (`artists_order`, also the Albums Title and Artist orders). One key per name (`cc_name_keys`):

- Leading white space and "The " are dropped.
- A CJK character becomes its pinyin initial (stock's `utf8_to_pinyin`).
- Kana becomes Hepburn romaji (`kc_romaji`), so ヨルシカ sorts as YORUSHIKA.
- With [Use Sort Tags](sorttags.md) on, a name's sort tag stands in for the name.
- An accented Latin letter (U+00C0..U+017F) becomes its base letter (`kc_latin`).

`cc_key_cmp`: digit runs by value, then per byte digits before symbols (every non-ASCII byte is one) before
letters, ASCII case folded; a prefix first; ties by stock position. Stock's full-pinyin second key is not
reproduced. `cc_name_cmp` (Radio, podcast and country lists) takes the same class rule.

Unknown rows keep their stock positions, and no stock row moves (the page orders row numbers; no memory gives
stock order). At most `MAX_ARTISTS` (20000) rows.
