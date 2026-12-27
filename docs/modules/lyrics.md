# Lyrics page

**Sources:** `patch/lyrics.c`, `patch/lyrics.h`, `patch/lyrtag.c`, `patch/lyrtag.h`, `patch/lvlyr.c`,
`patch/lvgl/lvlyr.c`, `patch/lvplay.c`, `tools/mod_nowplaying.py`, `tools/mod_font.py`,
`tools/font_inter.py`, `tools/pod_pins.py` (`LYRICS_PINS`, `LRCOPEN_PINS`, `LRCACCESS_PINS`).

[LVGL Now Playing](lvgl-player.md#now-playing) shows synchronized lyrics on its second page (with a
highlighted current line, lit word by word when the file times its words, staggered spring scrolling, drag-to-browse, tap-to-seek and intro dots) and
in fullscreen `LVN_IDLE_LYRICS` mode (where a tap exits back to Now Playing). Latin lines use Inter
Bold and other scripts the default
font. Stock still loads and parses `.lrc` files; `patch/lyrics.c` hooks `.lrc` open/access for plain
and embedded lyrics and provides the shared wrapping, spring, opacity and clock math to
`patch/lvlyr.c` and `patch/lvgl/lvlyr.c`.

## Stock integration

- Stock's `mclLoadExLyric` parses `.lrc` files (and, via hooks 43 and 49 in `patch/lyrics.c`,
  embedded or unsynced lyrics) into its local lyric deque. `patch/lvlyr.c` (`lvly_look`,
  `lvly_read`) copies up to `LY_MAX` (400) lines through stock's locked readers (`mclGetLyricSize`,
  `mclGetLyricTime`, `mclGetLyricBuffer`), comparing times against `get_playtime()` interpolated by
  `ly_clock`.
- Stock keeps whole seconds and the text after a line's last `]` as it is, however long, so word tags arrive
  in the text. `lvly_line` reads it (`LY_RAW_BUF`) and `ly_words` takes them out ([word timing](#word-timing)).
- A signature (`lvly_sig`: line count plus first and last line timestamps) detects replacement
  lyrics; on a track change `lvly_track` schedules a settle re-read after `LVLY_SETTLE_MS` (800 ms),
  and returning to foreground (`lvp_front`) forces a re-read (`lvly_look(..., 1)`) so newly saved
  lyrics from Find Lyrics or a changed text size apply immediately.
- `lvly_open` calls `ly_font()` to install coverage gamma on the `lyrics` font ([fonts](fonts.md))
  and resolves `font_manager_get_font(fm, "lyrics", 0)` for `lvly_glyph`.
- A line's text is kept in `LY_BUF` (256) bytes, cut at a UTF-8 character boundary (`ly_words`). Leading blanks are dropped (`ly_lead`: space, tab, U+00A0, U+2000..U+200B, U+202F,
  U+3000, U+FEFF) because stock keeps everything after the timestamp's `]`, so LRCLIB's
  `[00:12.34] text` indented the first row. Blanks inside and at the end stay. See
  [payload](payload.md).

## Full screen and Find Lyrics

- **Full-screen lyrics:** Now Playing's lyrics view and idle display share the same LVGL renderer
  (`patch/lvgl/lvlyr.c`), resizing via `lyv_height` when entering `LVN_IDLE_LYRICS`
  ([idlelyrics](idlelyrics.md)).
- **Find Lyrics link:** when a music track has no lyric rows (`!y->count`), Wi-Fi is connected
  (`get_wifisignal() > 0`) and `onlineart_can()` accepts the track (not a server track), `lvly_look`
  sets `y->find = 1`. `patch/lvgl/lvlyr.c` draws "Find Lyrics" underlined under "No lyrics"
  (`put_link`, `LY_FIND_*`) and hit-tests taps (`on_link` -> `LVN_FIND`), which `patch/lvplay.c`
  handles by calling `onlineart_open_lyrics()` ([Cover & Lyrics](onlineart.md) on its Lyrics tab).
  Saved lyrics reload when Now Playing returns to the foreground (`lvly_look(..., 1)`).

## Word timing

Enhanced LRC puts a time before each word or syllable: `[00:12.30]<00:12.30>Hello <00:12.80>there<00:13.40>`.

- **Tags** (`ly_words`): `<m:ss>` with an optional `.f` or `:f` of up to six digits; anything else in angle
  brackets is text. A blank on both sides of a tag becomes one, syllables and CJK characters stay joined. A
  tag before a blank ends the word before it, so a pause stays a pause. At most `LY_WORDS` (64) pieces a
  line, the last takes the rest. The Pod lyrics view and the Cover & Lyrics preview only take the tags out.
- **Times** (`lvly_times`): a line with tags starts with its first word when that lies within a second or two of
  stock's whole second; other lines start on the second. A last word without an end tag lasts 1.5 times the
  line's average word (`LY_WORD_MIN` .. `LY_WORD_MAX`, a lone word `LY_WORD_MS`), at most to the next line.
- **Sweep** (`sweep_lay`, `sweep`, `put_sung` in `patch/lvgl/lvlyr.c`): the current line is white up to where
  it is sung and `ly_opacity(1)` after that, with a soft edge of `LY_SOFT` px either side. A word that wraps
  is split between its rows by bytes. Looked at every `LY_FRAME_MS` (40 ms); `lyv_step` returns 2 and only the
  changed columns (`lyv_box`) are drawn again. It is no movement for the host, which stays at its resting pace.
- **Clock** (`ly_clock`): demo asks the player for its whole second every 200 ms (pinned), so a new second is
  seen up to `LY_LATE_MS` late, each time by another amount. The clock therefore runs on over the end of a
  second and only moves forward when one is seen earlier than it says. A start, a resume or a jump begins
  anew; a seek starts at the second asked for (`ly_clock_at`).

## Layout and appearance

- The current line's top is anchored at `LYV_ANCHOR` inside the view (`lyv.h`, resized via
  `lyv_height`). A line wraps to up to six rows (`LY_LINES_MAX`), with `L->pitch` px per row and
  `L->gap` px between lines (see "Text size").
- A tall line is anchored higher (`anchor` in `patch/lvgl/lvlyr.c`): its top sits where the next
  line's first row still ends `LY_ANCHOR_ROOM` (8 px) above the view's bottom, clamped to at least
  `LY_ANCHOR_MIN` (20 px). `nearest` picks the line closest to its anchor at the current scroll
  offset so transitions never jump.
- Only lines within `NEAR` (`LY_POOL / 2`) of the middle line are drawn and animated (`slots`,
  `lyv_draw`), with spring offsets clamped to `4 * LY_VIEW_H`.
- With the intro dots a six-row first line starts one pitch (`L->pitch + L->gap`) lower and its last
  row is clipped until the dots go.
- Line breaking runs in `patch/lyrics.c` (`ly_split` / `ly_join`), called lazily by `lay_out` in
  `patch/lvgl/lvlyr.c` using `lvu_text_w` (`span`) and cached in `lvn_line.brk` / `rows`:
  - A line measuring at most `LY_FIT_W` (260) is one row.
  - Otherwise greedy at spaces, rows at most `LY_ROW_W` (259). A word wider than a row, or text
    without spaces (CJK), breaks by UTF-8 code point. At most six rows.
  - Text beyond six rows is cut and the last row ends in `…` (`LY_MARK`), keeping the mark's width
    free unless the rest of the line fits without it.
- **Bold face:** `ly_latin` selects the Inter Bold subset (`lyrics.ttf`, `LVU_BOLD`) for Latin,
  Greek and Cyrillic lines at Medium and Large sizes; mixed scripts, unsupported code points or
  Small size use the default font.
- Lines are white (`LVU_NP_FG`) with opacities 255, 115, 82, 61, 46 (`ly_opacity`: 1.0, 0.45, 0.32,
  0.24, 0.18) by distance from the current line, multiplied by a `LY_FADE` (56 px) edge fade
  (`edge`) at both ends. While browsing, non-current lines use `LY_BROWSE_OP` before the fade. See
  [Now Playing](nowplaying.md) for the ambient backdrop and scrim.

## Text size

Settings > Now Playing > **Lyrics Text Size** (picker `m1plus_lyrsize`: Small / Medium / Large, see
[settings](settings.md)) is saved atomically by `ly_size_set` in
`/mnt/data/m1plus/nowplaying-lyrics-size` (`LYRSIZE_FILE`: `0\n`, `1\n`, `2\n`; missing or invalid =
Large). `ly_size()` reads it and `ly_metrics` maps it from `ly_sizes`:

| Size | Font | Row pitch (`LY_LINE_H` at Large) | Gap (`LY_GAP` at Large) | Intro pad (`pitch + gap`) |
|---|---|---|---|---|
| Small | 22 | 25 | 9 | 34 |
| Medium | 26 | 29 | 10 | 39 |
| Large | 30 | 34 | 12 | 46 |

- **Face.** Large and Medium use the bold face for Latin, Greek and Cyrillic (`y->bold_font = size > 0`).
  Small uses the default font for every line (bold is too heavy at 22 px). `LYR_BOLD_SIZES` in
  `tools/mod_nowplaying.py` matches this rule.
- **When read.** `lvly_read` reads `ly_size()` and sets `y->font`, `y->pitch`, `y->gap` and
  `y->bold_font`. Returning to foreground (`lvly_look(..., 1)`) detects a font size change, bumps
  `y->gen`, and `lyv_step` calls `restart()` to re-break and re-layout from the current line.

## Spoken audio notes

While spoken audio plays (`is_spoken`: `LVN_PODCAST` or `LVN_BOOK`), Now Playing's lyrics slot shows
the [episode notes page](nowplaying.md#episode-notes-page) (`nt_fit`, `nt_walk` in
`patch/lvgl/lvlyr.c`) instead of lyrics, scrolling the formatted notes (`lvp.notes` in
`patch/lvplay.c`) through the same `lvu_scroll` view.

## Motion and touch

The motion is inspired by amll-dev/applemusic-like-lyrics (anchor, falloff, staggered spring), in
integer arithmetic without blur.

- `ly_spring`: a 640 ms (`LY_SPRING_MS`) damped spring (zeta 0.72, wn 12/s, 65-entry `ly_tab`),
  `LY_OVERSHOOT_MAX` (6 px) cap.
- `ly_delay`: lines start in sequence with `LY_DELAY_MS` (50 ms) decaying by 20/21 per line.
- `follow`: moves of more than `LY_SNAP_LINES` (4) lines or fresh lyrics snap into place; otherwise
  each slot in `LY_POOL` starts its staggered spring from its current screen position.
- Vertical drags scroll via `lvu_scroll` (`lyv_press`, `lyv_move`, `lyv_release`, `lyv_cancel`) and
  set `lyv.browse = 1`; after `LY_IDLE_MS` (3 s) without touches or coasting, lines return to the
  current line while highlight continues following playback.
- A tap (`tap` -> `LVN_SEEK` -> `seek_time`, `lvly_seek`) seeks to the tapped line. It is ignored
  while stopped, on unsynced lyrics, or within `LY_COAST_MS` (200 ms) of a spring start; `LY_HOLD_MS`
  (1 s) and `LVLY_SEEK_MS` (1.5 s) prevent the player's laggy position report from pulling the
  highlight back.
- LVGL Now Playing's idle timer (`lvp_idle`, [bigcover](bigcover.md)) resets on touch activity
  (`lvn_touched`), so dragging lyrics does not trigger the Idle Display view mid-scroll.

## Intro dots

Three `LY_DOT` (10 px) dots appear at the anchor when the first synced line starts at `LY_DOT_MIN_S`
(4 s) or later (`gap_ms`). Upcoming lines sit one pitch (`L->pitch + L->gap`) lower. The dots keep
`LY_DOT_PITCH` (18 px) spacing, fill by thirds, breathe over `LY_DOT_BREATH_MS` (2.4 s) and fade
over `LY_DOT_FADE_MS` (500 ms) via `ly_dot_op`, then the lines spring into the anchor.

`ly_clock` interpolates whole-second playback readings with `time_now_ms()` ([word timing](#word-timing)).
Pauses freeze it and seeks reset it. Dots move with the lines during a drag.

## Unsynced lyrics

Stock's `.lrc` reader (`0x5d3598`, tail-called by `mclLoadExLyric`) keeps only lines with a time
tag: a line without `[` is skipped (`0x5d3dec`). Plain lyrics (LRCLIB's `plainLyrics`, which
[Cover & Lyrics](onlineart.md) saves as given, or a text file of the user's) gave no rows.

- **The reader's `fopen`** (hook 43, `ly_lrc_open` -> `ly_lrc_file`): a file of at most `LY_LRC_CAP`
  (64 KB, a BOM not counted) with no time tag (`ly_lrc_tag`: `[`, one to three digits, `:`, a digit;
  `[ar:…]`, `[Chorus]` are not tags) and some text is handed over as a copy in `LY_LRC_TMP`
  (`/tmp/m1plus-plain.lrc`), opened, then unlinked (the reader's `fclose` frees it). Each line gets
  `[mm:ss.00]` (`ly_lrc_stamp`) with its index in whole seconds, so the keys are distinct and the
  reader's sort keeps order. The BOM and blank lines at the ends go, and a run of blank lines
  becomes one blank row (`ly_lrc_copy`). The reader takes text after a line's last `]` (`0x5d3df8`),
  so `[` and `]` become `(` and `)`. Lines are cut at `LY_LRC_LINE` (1000) bytes on a UTF-8 boundary,
  at most `LY_LRC_LINES` (5999) lines (99:59). Encodings are stock's: it converts UTF-16 and GB18030
  files before this `fopen`. Any failure, a file with a tag, or the kill switch `/mnt/mmc/m1plus-off`
  (checked before reading): stock `fopen` on the path. `ly_plain_n` keeps the copy's line count (0
  otherwise).
- **The page** (`ly_plain_lines`): `y->plain` is set when line count matches `ly_plain_n` (or
  `LY_MAX` for a longer copy), `mclGetLyricSize()` equals `ly_plain_n`, and line timestamps are
  0, 1, 2, ... Then no line is current, every line is white (only the edge fades), the first line's
  row top sits at `LY_FADE - L->pitch / 2` (`anchor`), lines never move with the song, taps seek
  nothing, and `range()` stops scrolling when the last line sits above the bottom fade; lyrics
  shorter than the view stay at the top.

## Embedded lyrics

Stock never reads lyrics from a track's tags. The reader builds `<track>.lrc` in its 0x400-byte path
buffer, tries `access`, then `<track>.LRC`, and returns with no lyrics when neither exists.

- **The reader's `.LRC` access** (hook 49, `ly_lrc_access`): stock's `access` first, so a file
  beside the track always wins. When it fails, the playing track (`cc_playing`, the record the
  reader itself used) is read with `lt_track`; its lyrics are written to `LY_EMB_TMP`
  (`/tmp/m1plus-embedded.lrc`) and that path is copied into the buffer, so the reader opens it as a
  `.lrc`, then hook 43 runs, so timed text shows synced and text without time tags unsynced. UTF-8
  text is written after a BOM so stock does not misclassify valid UTF-8 as GB18030; GBK bytes are
  written without a BOM so stock's converter handles them. The file is unlinked once `ly_lrc_open`
  runs (`ly_emb_drop`), or at the next call. Nothing embedded, a CUE track (`REC_CUE_START` or
  `REC_CUE_END` set: the tags are the image's), a path not starting with `/`, a failed write or the
  kill switch (read only after stock's `access` failed): stock's result.
- **The tag reader** (`patch/lyrtag.c`, `lt_read`, own code from the public specifications, no
  libtag): open / read / lseek of headers only, every length checked against its parent and the
  file, at most 512 headers a file, a text read of at most 128 KB, never the cover art.
  - ID3v2.2 / 2.3 / 2.4 at the file start: the first `USLT` (`ULT`) with text. Syncsafe sizes (a
    v2.4 size with a high bit set is read as v2.3's), extended header, v2.4 frame unsynchronisation
    and data length, group bytes. A v2.2 / 2.3 tag unsynchronised as a whole is read through (at
    most 256 KB). Compressed and encrypted frames are skipped. Encodings 1 and 2 (UTF-16) become
    UTF-8, 3 is kept. Encoding 0 is judged by `lt_enc0`: valid UTF-8 is kept; bytes that all form
    GB18030 characters (most with a second byte over 0x7f) are handed over raw for stock's GBK
    converter; anything else is decoded as Latin-1.
  - FLAC (also behind an ID3v2 tag without lyrics): the Vorbis comment `LYRICS` or `UNSYNCEDLYRICS`,
    any case; each comment's key is read, the rest skipped.
  - MP4: `moov.udta.meta.ilst.©lyr.data`, type 1 (UTF-8) or 2 (UTF-16BE); 64-bit sizes; `meta` with
    or without version and flags.
  - CR and CR LF become `\n`, a UTF-8 BOM and trailing blank lines go, text over `LT_CAP` (64 KB) or
    cut by the 128 KB read ends at its last whole line.
- **Pod lyrics view** (`ip_lyr_load`, [iPod](ipod.md)): with no `.lrc` / `.LRC`, the same `lt_track`
  text; encoding-0 text kept as GBK bytes is not shown there.

Not read: Ogg / Opus, DSF, APE, WMA, ID3 SYLT, ID3 tags at the end of a file, online and streamed
tracks.

## Pins and safety

`LYRICS_PINS` checks the stock lyric loader and properties. `LRCOPEN_PINS` checks hook 43's site and
the reader's steps the copy relies on. `LRCACCESS_PINS` checks hook 49's site, its delay slot, the
path buffer (frame, `memset` of 0x400), the record the reader names it from and the branch to
`fopen`. Called functions are checked against `FUNCTIONS`.

All work runs on the UI thread (hooks 43 and 49 in the reader, which `mclLoadExLyric` runs there).
No stock code word is written except hook 43's and 49's sites; no thread or lock is added.

## Limits

Blur, line translation and a larger current line are not implemented. Word timing follows the player's position,
without the delay of Bluetooth headphones. Dots between
lyric lines are not enabled.
