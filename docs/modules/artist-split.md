# Artist and genre splitting

**Sources:** `m1_artist_split` in `patch/common.c`, `patch/artsplit.c` (split artists), `patch/genresplit.c`
(split genres).

How one tag field that names several artists or genres is split into one row each.

## Separators

`m1_artist_split(field, out, max, opts)` returns the names in order. `opts` is a bitmask of `M1_SPLIT_*`
(default `M1_SPLIT_DEFAULT`: semicolon, slash, ampersand, feat) plus names that never split; a separator whose
bit is off is plain text.

| Kind | Rule |
|---|---|
| Symbols `;` `/` `&` `,` `+` | split with or without spaces; full-width and CJK forms (`、` too) count; `×` is `_X` |
| Words | need a space or an opening bracket before and a space after |
| `feat`, `ft`, `featuring`, `vs`, `versus` | any case, may end in a full stop |
| `x` | lower case only, so `Malcolm X` stays whole |
| `with`, `and` | any case |
| inside `()` / `[]` | only feat/ft/featuring/vs/versus split; a symbol only after one of those in the same brackets |
| each part | trimmed of spaces and unmatched brackets; empty parts and repeats dropped |
| exceptions | never split (`m1_artist_split_exceptions()`: `AC/DC`, `Simon & Garfunkel`, ...) |

`ap_lead` is the first name, through its own mask (semicolon, slash, ampersand, comma, feat, x) and the built-in
exceptions; none for a field with one name or one starting with a separator. The
[photo](artist-photos.md#showing-the-photos) fallback and every later consumer read this one rule.

## Split index

Artists mode only (not Album Artists, Genres, Composers or a server). **Off by default, and then no line of it
runs**: the page and an artist's albums and songs are the stock queries.

Setting: `/mnt/data/m1plus/library-artist-split` (`AS_FILE`, [settings](settings.md)). Missing, `0` or
unrecognised: off; `1`: on with the default mask; `m<decimal>`: on with that mask (`m0` splits nothing);
`o<decimal>`: off, keeping the mask. Extra never-split names come from `/mnt/mmc/artist-exceptions.txt`: one per
line, `#` lines and blanks skipped, at most 64 names and the first 4096 bytes.

- **Rows** (`as_rows`): one pass over the library's songs; names merge ASCII case-insensitively, **the first
  spelling seen** staying. A blank field is the "Unknown Artist" row (id -1, last). Rows are page-owned records
  marked `REC_CLASS` = `AS_MARK` `0x41535031`, which stock rows leave 0 (`as_is_row`). Order, sections, photos
  and the card work on them as on stock rows. Without songs or memory the page falls back to the stock query.
- **Albums** (`as_albums`, through `coverflow_artist_albums`): library albums holding one of the artist's songs,
  then the All songs record, **always last**; it counts as a tile with 2+ albums or with none. A song with no
  album tag is in All songs only. An album tap opens the whole library album (class `0xf003`).
- **Songs** (`as_fill`, `as_load`): copies of the library records whose field splits to the name. `as_load`
  first runs the two stock queries so the browsing record is as the stock artist page leaves it (class `0xff11`);
  Delete and Add to Playlist then work unchanged.
- **Play** (`so_play_own`) copies the page's list into the queue as All Songs (`0xf001`) without `loadSongList`,
  since a split name may match no `songer` field. Auto-Resume and Car Mode restore the
  [saved queue](queue-restore.md); without a snapshot stock's
  `memeory_startplayer` can find the track by name and path in All Songs.
- **Search** finds split names, and **Go to Artist** opens the first name of the playing track's field, never
  the joined name's empty page.
- **Photos**: the Home pass keys each album by the **first name** of its artist field (`as_lead`), for the
  snapshot, purity and job. A name that only appears later gets no automatic photo (a shared folder cannot be
  attributed to it); Find Artist Photo still works. Use Rebuild Artist Photos after changing the setting.
- A row marker, not a `lib_src_t`: a non-NULL source means a server page (no cover worker, Select or Cover
  Flow, synthetic ids).

**Limits:** an Artists page already open keeps its rows until opened again; Next Album's artist order and the
Pod's Artists menu use the stock queries and show no albums for a secondary name; names beyond 20,000 are not
listed. Building rows takes at most 256 KB of hash table and 160 KB of name spans over the library records.

## Split Genres

Genres page only (not albums' genre, Search or a server). Based on a contribution by powkakashi (GitHub issue
18). **Off by default, and then no line of it runs.**

Setting: `/mnt/data/m1plus/library-genre-split` (`GS_FILE`), the format of the artist one. A genre splits only
on the punctuation `;` `/` `&` `,` `+` (`GS_ALL`); the word separators join artists (`and` would cut
`Drum and Bass`), so other mask bits are dropped. **The default mask (`GS_DEFAULT`) is the semicolon alone**, so
`Rock/Pop` and `Jazz, Blues` stay whole until the user turns `/` or `,` on.

Names never split, whatever the mask (an exception protects only its own bytes: `R&B/Soul` still gives two):

- **Built in** (`gs_builtin`): names from published genre lists with a part that is not a genre by itself
  (`R&B`, `Rock & Roll`, `Drum & Bass`, `Singer/Songwriter`). A name joining two genres (`Pop/Rock`) is not in
  it. A possible improvement is letting the card file take one out.
- **The card file** `/mnt/mmc/genre-exceptions.txt` adds to them, with the artist file's rule.

- **Rows** (`gs_rows`): each stock genre tag is split and names merge ASCII case-insensitively, first spelling
  staying, sorted by our name order so the A-Z sections stay in order. "Unknown Genre" (id -1) is last, present
  when stock has it or a tag names nothing. Rows are marked `GS_MARK` `0x47535031`.
- **Songs** (`gs_fill`): every tag that splits to the name is replayed through the stock class `0xff09` query
  and concatenated in stock order. Stock's statement is `select * from songtable where style like '<tag cut to
  127 bytes>'` (`_` and `%` are wildcards), so while it runs `pc_genre_exact` points at the raw tag and
  `pq_filter` ([payload](payload.md) hook 6) asks `style='<tag>' COLLATE NOCASE` instead. The Unknown row asks
  stock's Unknown row and every tag that names nothing. At most 512 tags answer one name.
- **Play** is `so_play_own` as for artists. **Delete and Add** pass class `0xf001`, never `0xff09` keyed on the
  split name; both work from the selected records, which are the real songs.
- **Limits:** 20,000 names; a name beyond `GS_NAME` (255 bytes) is dropped from its tag, and a tag beyond
  `GS_TAG_MAX` (300 bytes) names nothing. An index that leaves no row is an empty page, never the stock rows.
  An open page keeps its rows until opened again. Names differing only in non-ASCII case are two rows. Auto-Resume
  restores the split queue as for Split Artists.
