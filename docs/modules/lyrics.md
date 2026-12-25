# Lyrics page

**Sources:** `patch/lyrics.c`, `patch/lyrics.h`, `patch/lyrtag.c`, `patch/lyrtag.h`, `patch/nowplaying.c`, `tools/mod_nowplaying.py`,
`tools/mod_font.py`, `tools/font_inter.py`, `tools/pod_pages.py`. `LYRICS_PINS` in `tools/pod.py`.

Now Playing shows synchronized lyrics with a highlighted current line, staggered spring scrolling,
drag-to-browse, tap-to-seek and intro dots. Latin lines use Inter Bold and other scripts the
default font. Stock still loads and parses local and online lyrics. No hook of its own: `np_start`
calls `ly_start`, the 500 ms `np_work` tick calls `ly_tick`, `np_stop` calls `ly_stop`.

## Stock integration

- Stock builds children of `scroll_lrc` with text and an integer `lrc_time` property (local:
  `mclLoadExLyric`; online: `online_lyricthd`, `online_loadexlyric`). The payload reads those rows
  and compares their times with `get_playtime()`. It never reads the lyric deque, takes its mutex
  or changes the stock loaders and timers. At most 400 rows are read; a row signature (count, first
  and last handles and times; no text) detects replacement lyrics. Replacement that can keep the
  signature (Save / Replace Lyrics rebuilds the rows with the same handles, count and times) is
  announced by `ly_reload`: the mark waits until stock clears `force_refreshflag` (its rebuild
  ran), then the next tick reads the rows as new lyrics. The mark survives `ly_release` and
  `ly_retarget`; `ly_stop` and `ly_start` drop it.
- `np_lyrics` is a sensitive, non-slidable, clipping `scroll_view` at (28, 28, 264, 308) in
  `view_lyrics`, from just under the grabber pill to the stock list's bottom (stock's `view_lrc` keeps
  (28, 44, 264, 292), clear of the grabber's touch area). The lyrics scrim starts 14 rows above the page
  so the box lies in its full-strength middle. `ly_start` creates 20 reusable labels and a measurement label, hides `view_lrc`
  (`visible=false`, `sensitive=false`) and installs the coverage gamma on the `lyrics` font
  ([fonts](fonts.md)). Stock's no-lyrics message stays stock's. Missing widgets or a failed label leave stock's list in
  place.
- Row text is read with `m1_text_utf8` into `LY_BUF` (256) bytes, cut at a character. Stock's
  `widget_get_text_utf8` ignores its size for wide text and overran the stack (a reboot), so the
  payload never calls it ([payload](payload.md)).
- Leading blanks are dropped (`ly_lead`: space, tab, U+00A0, U+2000..U+200B, U+202F, U+3000,
  U+FEFF) because stock keeps everything after the time stamp's `]`, so LRCLIB's `[00:12.34] text`
  indented the first row. Blanks inside and at the end stay.

## Full screen button

`np_lyrics_full` is a child of `view_lyrics` right after `np_lyrics` (`np_n_scroll` stays last), in the 44 x 44 box where the cover page's "..." sits, drawn as that button: a 14 px Lucide `maximize-2` glyph on the same 32 px translucent disc (`np_lyrfull`, `np_lyrfull_down`). In the asset it is hidden and insensitive. `ly_start` looks it up and binds `EVT_CLICK` (`ly_on_full`: `idlelyrics_open_idle()`, [idlelyrics](idlelyrics.md); -1 does nothing). `ly_tick` shows it (visible and sensitive) only while Now Playing has the engine, the track has lyric rows (`ly_has_rows()`) and the page is not standing down for notes, and sets it only on a change. Otherwise it is hidden and insensitive.

## Find Lyrics link

`np_lyrics_find` is a transparent `button` in `view_lyrics` right after `np_lyrics_full`, in the row under stock's "No lyrics" message (`LY_FIND_*`, `FIND_*`). It holds the label `np_lyrics_find_text` ("Find Lyrics", 16 px, the message's grey `#AAAAAA`) and the 1 px view `np_lyrics_find_line`, its underline. In the asset it is hidden and insensitive.

- **Shown** by `ly_tick` (`ly_find_update`, set only on a change) while Now Playing has the engine, the page does not stand down, the track has no lyric rows (`ly_has_rows()`: stock shows its message in the call that leaves the rows empty), the Wi-Fi is connected (`get_wifisignal() > 0`, as the More sheet's row) and `onlineart_can()` takes the track (not a server track). The Wi-Fi and the track are asked only while there are no rows.
- **Placed** once per page (`ly_find_place`): the text is measured in the label's resolved style (not before the window opens; the link waits), the button becomes the text plus `LY_FIND_PAD` (16) each side, centred in the row, and the underline gets the text's width, 2 px under it.
- **A tap** (`ly_on_find`) asks the same conditions again and calls `onlineart_open_lyrics()`: [Cover & Lyrics](onlineart.md) on its Lyrics tab. Saved lyrics come back through `ly_reload`, the rows appear and the link hides.
- A missing part, a refused text or listener: the link stays hidden.

## Layout and appearance

- The current line's top is anchored at 118 px of the 308 px view (window y 146). A label has up to six
  wrapped rows (`LY_LINES_MAX`), `LYH` px per row and a `LYG` px gap (see "Text size").
- A line of more than four rows is anchored higher (`ly_anchor`): its top sits where the next
  line's first row still ends 8 px (`LY_ANCHOR_ROOM`) above the view's bottom, not above 20 px
  (`LY_ANCHOR_MIN`). At Large that is 118 px up to four rows, 84 for five and 50 for six.
  Why: LRC files with several sentences under one time stamp lost everything after row three.
- `ly.man` counts from the anchored line's own anchor; `ly_move` adds the two anchors' difference
  to a move and `ly_rebase` picks the line nearest the 118 px anchor, so nothing jumps.
- Lines up to `LY_OFF_MAX` (1232 px, 4 x the view, also the cap of a spring's offset) outside the
  view stay laid out. The longest move that does not snap is 929 px, and a line on screen must stay
  laid out until its spring has taken it out.
- With the intro dots a six-row first line starts one pitch (`LYH + LYG`) lower and its last row
  is clipped until the dots go.
- The page breaks lines itself (`ly_break`) and sets the label text with explicit `\n`s. Rows,
  label height and breaks come from that one result, cached per line (`ly.brk`). Why: stock's
  wrap puts the text's last character on the row and clips it when it overflows the 260 px content
  width ("Time is a valuable thing" lost the end of its `g`). Breaking ourselves means rows that fit
  never reach that check. A trailing space (can hide a word) and wider margins were rejected.
- `ly_break`:
  - A line measuring at most `LY_FIT_W` (260) is one row, left to stock.
  - Otherwise greedy at spaces, rows at most `LY_ROW_W` (259, stock adds 1 px). A word wider than a
    row, or text without spaces (CJK), breaks by code point. At most six rows.
  - Text beyond six rows is cut and the last row ends in `…` (`LY_MARK`), keeping the mark's width
    free unless the rest of the line fits without it.
  - Widths add up (no kerning). Each line is measured once and cached, except a measure of 0 for
    non-empty text: that line stays one row, uncached, and is retried on later ticks (at most 20
    failed layouts per lyrics load, then one row is kept).
  - A label's text is set again when its row count changes.
- The measuring label measures only in its resolved style, and a window resolves styles at
  `EVT_WINDOW_WILL_OPEN`. Nothing is measured before that stage (those lines are retried), and the
  probe calls `widget_update_style` before each measure, so a face switch during the open animation
  is measured in the new face.
- `np_lyric_style` selects `lyrics.ttf` (the Inter Bold subset). `np_lyric_cjk_style` uses the
  default font for mixed scripts, unsupported characters or malformed UTF-8. AWTK has no per-glyph
  font fallback.
- Lines are white with opacities 1.0, 0.45, 0.32, 0.24, 0.18 by distance from the current line, with
  a 56 px edge fade at both ends. While browsing, non-current lines use 0.6 before the fade.
- `np_scrim_lyrics.png` is 27% black (alpha 68) with eased 44 px edges. See
  [Now Playing](nowplaying.md) for the tint and scrim assets.

## Text size

Settings > Now Playing > **Lyrics Text Size** (picker `m1plus_lyrsize`: Small / Medium / Large, see
[settings](settings.md)) is saved atomically by `ly_size_set` in `/mnt/data/m1plus/nowplaying-lyrics-size`
(`0\n`, `1\n`, `2\n`; missing or invalid = Large).

| Size | Font | Row pitch `LYH` (font + `spacer`) | Gap `LYG` | Intro pad `LYH + LYG` |
|---|---|---|---|---|
| Small | 22 | 25 (3) | 9 | 34 |
| Medium | 26 | 29 (3) | 10 | 39 |
| Large | 30 | 34 (4) | 12 | 46 |

- **Face.** Large and Medium use the bold face for Latin, Greek and Cyrillic. Small uses the
  default font for every line (bold is too heavy at 22 px). `LYR_BOLD_SIZES` in
  `tools/mod_nowplaying.py` lists the bold sizes.
- **Styles, not a runtime override.** Each size has a style pair (`np_lyric_style[_m|_s]`,
  `np_lyric_cjk_style[_m|_s]`; tables `LYRIC_SIZE_STYLES`, `LYR_SIZES`, `LYR_GAPS`, and `ly_sizes`
  in `patch/lyrics.c`). Every `widget_use_style` call takes the name from `LYSTYLE(face)`, so the
  probe measures in the size it draws in. `LYH` is the font plus `spacer`, which AWTK's label paint
  uses, so layout and paint agree.
- **Follows the size:** pitch, gap, intro pad, dot centring, `ly_anchor`, edge-fade row centres,
  the tap map and label heights. Fixed: the 118 px anchor, the 6-row cap, `LY_ANCHOR_MIN/ROOM`,
  `LY_OFF_MAX`, the pool of 20 labels and the 259 / 260 px row widths.
- **When read.** `ly_start` reads the file. `ly_refresh` (from `np_on_foreground`) takes a changed
  size when Now Playing is in front again: it resets every label's style, height and place and drops
  the break cache, then lays out from the current line. No label is recreated.
- **Vertical margins.** Stock's label paint draws a wrapped row only while `y + font size` is at
  most the content area's bottom, so the last row shows only if both margins fit in the spacer.
  Large (spacer 4) keeps the default 2 + 2. Medium and Small (spacer 3) set `margin_top` and
  `margin_bottom` to 1 (`lyr_vmargin`); with the defaults every wrapped line lost its last row.
- **Side margins.** Stock paints a one-row label through `widget_draw_icon_text`, whose `margin`
  defaults to 0, and a wrapped one through the content area, whose default is 2. Every style sets
  `margin_left` 0 and `margin_right` 4 (`LYR_MARGIN_L/R`), so both start at the page's 28 px edge,
  in line with the progress bar and the intro dots (`LY_DOT_X` 0), and keep 260 px of width.
  Without them a one-row line sat 2 px left of a wrapped one.

## Second view

**Stand-down.** While spoken audio plays, Now Playing shows its [episode notes page](nowplaying.md#episode-notes-page)
in the lyrics slot and calls `ly_standdown(1)`; `ly_standdown(0)` returns the page to lyrics. The
flag is only a wish: `ly_tick` applies it (`ly_stand`). Standing down hides `np_lyrics` (and makes it
insensitive) and `img_np_scrim_lyrics`, makes stock's `label_lyricmsg` transparent (opacity 0), and the
tick does no other work. The message's visible flag stays stock's, set as each track loads, so
standing up (opacity 255) shows it exactly when stock has it for the track playing then. Standing up
also shows the box and scrim and lays the lines out from the stock rows. While the idle page has the engine the flag is not
applied.


The engine is one static state bound to one view at a time. `ly_start(win)` binds it to Now
Playing's `np_lyrics`; the [idle lyrics page](idlelyrics.md) takes it with `ly_retarget(win, box, h)`
and gives it back with `ly_release()`. Decision: rebind rather than run two instances, since the
state is large and the lines, clock and timers would each need an owner.

- `ly_retarget` makes the 20 labels, the probe and the three dots in the page's box first (a refused
  label returns -1 with the engine untouched), then parks Now Playing's widgets (hidden, alive) and
  restarts the state on the new box, keeping `src` (Now Playing's `scroll_lrc`) and the stock list.
- `ly_release` stops the timers, restores the parked widgets hidden and forgets every cached fact
  about them, so the next tick lays out from the stock rows. It is idempotent and also runs at the
  top of `ly_refresh`, so Now Playing never ticks an engine bound to a closing page. `ly_stop` clears
  the parked widgets too.
- **Follows the view's height** (`ly.vh`): the anchor (`ly.anc`: 118 on Now Playing, 130 on the page),
  `ly_anchor`'s limit, `ly_edge`'s bottom, the laid-out windows, `ly_rebase` and the offset bound
  (4 x the height: 1232, and 1488 on the page). Fixed: the pool of 20 labels and the row widths.
- **Source rows.** The page reads Now Playing's `scroll_lrc` while another window covers it. Now
  Playing's own `np_tick` does no work then (`np.fg`), so the page timer calls `ly_tick` itself.
  See [idlelyrics](idlelyrics.md) for the page.

## Motion and touch

The motion is inspired by amll-dev/applemusic-like-lyrics (anchor, falloff, staggered spring), in
integer arithmetic without blur.

- A 640 ms damped spring (zeta 0.72, wn 12/s, 65-entry table), 6 px overshoot cap.
- Lines start in sequence with delays of 50, 97, 141, 182 ms and so on.
- One 40 ms timer moves visible labels while needed. Moves of more than four lines, the first move
  of new lyrics (a track, a reload, the engine handed to or back from the full-screen page) and
  refused timers snap into place.
- Pointer listeners on `np_lyrics` return `RET_OK`, leaving sideways swipes to the slide view. Labels
  are insensitive. A vertical move over 10 px starts browsing, and after 3 s without touches the
  lines return. The highlight keeps following playback.
- **Direction lock.** Once a drag is vertical, each of its MOVEs returns `RET_STOP`. Stock's
  `widget_on_pointer_move` (`0x6758f8`) then sends the slide view an ABORT in place of the move, so
  a finger that drifts sideways turns no page. The slide view starts a page drag only at 11 px
  sideways (`0x61cf38`), later than the 10 px that decides the direction here. Same rule on the
  information page ([nowplaying](nowplaying.md)).
- A tap seeks with stock `seek_time(seconds)`. It is ignored while stopped or within the first
  200 ms of an animation, and a 1 s hold lets the player catch up. The stock seek can block the UI thread for up to 2 s.
- **Idle countdown.** Stock restarts Now Playing's ten idle seconds only from its button handlers
  (`NP_IDLE_COUNT`, [bigcover](bigcover.md)), never for a touch, so the Idle Display view opened in
  the middle of a drag. `ly_awake` stores 20 for every pointer event on the lines, and `ly_tick`
  does while the finger is down or the lines are scrolled away.
- The pointer listeners carry their view as context and ignore events when it is not the engine's
  current one. `ly.noseek` makes taps seek nothing (idle page).

## Intro dots

Three 10 px image dots appear at the anchor when the first line starts at 4 s or later. Upcoming
lines sit one pitch lower. The dots keep 18 px spacing, fill by thirds, breathe over 2.4 s and fade
over the final 500 ms, then the lines spring into the anchor. An 80 ms timer runs only while the
dots show, playback is active and the screen is lit (it ends itself in the dark; the lit page tick starts it again).

`ly_clock` interpolates whole-second playback readings with the monotonic clock, bounded within the
reported second. Pauses freeze it and seeks reset it. Dots move with the lines during a drag.

## NetEase lyrics

A NetEase session record gets line-synced LRC from [NetEase](netease.md)'s lyric cache instead of
a `.lrc` beside the file or embedded tags. Hook 49's NetEase branch (`ne_rec_ours`) returns the
cached `/mnt/mmc/.m1plus/ne-lyrics/<hash>.lrc` path when present, after stock's `.lrc` attempt
failed and unless the kill switch is present; no tag read happens for a stream record. The cache
file is written by the API worker with a UTF-8 BOM and timestamped lines, so the stock local
reader parses it and this engine's highlight, scrolling, seek, full-screen and unsynced-copy paths
apply as for a local file. The NetEase session timer fetches missing lyrics asynchronously
when hook 49 asks for the `.lrc`, the lyrics page is visible, or dark While Playing playback
caches the current song; clearing the page's wish stops its retries ([netease](netease.md)
"Lyrics"); when the result arrives for the still-playing track,
`ne_lyric_step` calls `mclLoadExLyric()`, sets `force_refreshflag = 1` and calls `ly_reload()`, so
the same-signature reload mark reads the rebuilt rows. Without a cached or fetched lyric stock's
"No lyrics" stays; a NetEase record has no embedded fallback or **Find Lyrics** link.

## Unsynced lyrics

Stock's `.lrc` reader (`0x5d3598`, tail-called by `mclLoadExLyric`) keeps only lines with a time
tag: a line without `[` is skipped (`0x5d3dec`). Plain lyrics (LRCLIB's `plainLyrics`, which
[Cover & Lyrics](onlineart.md) saves as given, or a text file of the user's) gave no rows.

- **The reader's `fopen`** (hook 43, `ly_lrc_open`): a file of at most 64 KB (a BOM not counted) with no time tag
  (`[`, one to three digits, `:`, a digit; `[ar:…]`, `[Chorus]` are not tags) and some text is
  handed over as a copy in `/tmp/m1plus-plain.lrc`, opened, then unlinked (the reader's `fclose`
  frees it). Each line gets `[mm:ss.00]` with its index in whole seconds, the unit of `lrc_time`,
  so the keys are distinct and the reader's sort keeps the order. The BOM and blank lines at the
  ends go, and a run of blank lines becomes one blank row (the reader stores `" "`, `ly_lead`
  strips it). The reader takes the text after a line's last `]` (`0x5d3df8`), so `[` and `]`
  become `(` and `)`. A line is cut at 1000 bytes on a character, at most 5999 lines (99:59).
  Encodings are stock's: it converts UTF-16 and GB18030 files before this `fopen`. Any failure,
  a file with a tag, or the kill switch `/mnt/mmc/m1plus-off` (checked before the file is read):
  stock `fopen` on the path. `ly_plain_n` keeps the copy's line count (0 otherwise).
- **The page**: `ly.plain` is set for new rows when their count is `ly_plain_n` (or `LY_MAX` for
  a longer copy), the local lyric deque still holds the copy's lines (`mclGetLyricSize`) and the
  rows' times are 0, 1, 2 and so on. `mclLoadExLyric` empties that deque for every track, also
  one whose `.lrc` is missing (the reader returns before its `fopen`, so `ly_plain_n` stays),
  and online lyrics have their own deque: neither a short synced file nor online rows after a
  plain file pass. Then no line is current, every line is white (only the edge
  fades), the first line's row centre sits where the top fade ends (`LY_PLAIN_TOP`, `ly_anchor`),
  the lines never move with the song, a tap seeks nothing and the lines stay where a drag leaves
  them (`browse` still ends after 3 s, so the idle countdown is stock's again). `ly_norm` picks
  the anchored line around `LY_PLAIN_TOP` instead of `LY_ANCHOR`, so a drag stops at
  the first line's place and when the last line is whole above the bottom fade
  (`ly_plain_floor`); lines shorter than the view stay at the top. The idle page reads them the
  same way.

## Embedded lyrics

Stock never reads lyrics from a track's tags. The reader builds `<track>.lrc` in its 0x400-byte
path buffer, tries `access`, then `<track>.LRC`, and returns with no lyrics when neither exists.

- **The reader's `.LRC` access** (hook 49, `ly_lrc_access`): stock's `access` first, so a file
  beside the track always wins. When it fails and the playing record (`cc_playing`, the record the
  reader itself used) is a NetEase session record, the cached lyric path is returned when present
  and stock's result otherwise (no tag read, including under either kill switch). For any other
  record the track is read with
  `lt_track`; its lyrics are written to `/tmp/m1plus-embedded.lrc` and that path is copied into the
  buffer, so the reader opens it as a `.lrc`, then hook 43 runs, so timed text shows synced and
  text without time tags unsynced. UTF-8 text is written after a BOM: without one the reader
  guesses (`mclIsUtf8WithoutBOM`), and the guess sends some valid UTF-8 through its GB18030
  `iconv`. GBK bytes are written without a BOM, so that check and `iconv` convert them. The file is
  unlinked once the reader's `fopen` (hook 43) has run, or at the next call. Nothing embedded, a CUE
  track (`REC_CUE_START` or `REC_CUE_END` set: the tags are the image's), a path not starting with
  `/`, a failed write or the kill switch (read only after stock's `access` failed): stock's
  result.
- **The tag reader** (`patch/lyrtag.c`, `lt_read`, own code from the public specifications, no
  libtag): open / read / lseek of headers only, every length checked against its parent and the
  file, at most 512 headers a file, a text read of at most 128 KB, never the cover art.
  - ID3v2.2 / 2.3 / 2.4 at the file start: the first `USLT` (`ULT`) with text. Syncsafe sizes (a
    v2.4 size with a high bit set is read as v2.3's), the extended header, v2.4 frame
    unsynchronisation and data length, group bytes. A v2.2 / 2.3 tag unsynchronised as a whole is
    read through (at most 256 KB). Compressed and encrypted frames are passed. Encodings 1 and 2
    (UTF-16) become UTF-8, 3 is kept. Encoding 0 is Latin-1 by the specification but often holds
    something else, so it is judged (`lt_enc0`): valid UTF-8 is kept; bytes that all form GB18030
    characters, most with a second byte over 0x7f, are handed over as they are (the reader
    converts them as it does a GBK `.lrc`); anything else is decoded as Latin-1. The judgement is
    a guess: short Latin-1 text made only of accented pairs can read as GBK.
  - FLAC (also behind an ID3v2 tag without lyrics): the Vorbis comment `LYRICS` or
    `UNSYNCEDLYRICS`, any case; each comment's key is read, the rest passed.
  - MP4: `moov.udta.meta.ilst.©lyr.data`, type 1 (UTF-8) or 2 (UTF-16BE); 64-bit sizes; `meta`
    with or without version and flags.
  - CR and CR LF become `\n`, a UTF-8 BOM and blank lines at the end go, a text over 64 KB
    (`LT_CAP`), or one the 128 KB read cut short, ends at its last whole line.
- **Pod lyrics view** (`ip_lyr_load`, [iPod](ipod.md)): with no `.lrc` / `.LRC`, the same
  `lt_track` text; encoding-0 text kept as GBK bytes is not shown there.

Not read: Ogg / Opus, DSF, APE, WMA, ID3 `SYLT`, ID3 tags at the end of a file, online and
streamed tracks.

## Pins and safety

`LYRICS_PINS` checks the row properties, stock timer reads, row-click flag accesses, font fallback,
label pitch instructions and style resolution. `LRCOPEN_PINS` checks hook 43's site and the
reader's steps the copy relies on. `LRCACCESS_PINS` checks hook 49's site, its delay slot, the
path buffer (frame, `memset` of 0x400), the record the reader names it from and the branch to the
`fopen`. Called functions are checked against `FUNCTIONS`.

All work runs on the UI thread from page timers and listeners (hooks 43 and 49 in the reader, which
`mclLoadExLyric` runs there; `ne_lyric_step` from the NetEase session timer only checks the cache
and takes a worker result). No stock code word is written but hook 43's and 49's sites; the
one stock data word written is Now Playing's idle countdown, with the value stock's own handlers
store, plus `force_refreshflag` after a NetEase lyric arrives, as stock does after a downloaded
lyric. No stock widget is renamed or removed, and the lyrics engine adds no thread or lock (the
NetEase lyric fetch uses that service's existing API worker). Startup failures keep the stock list;
animation failures snap. Destroy removes timers and ignores stray events.

## Limits

Blur, line translation, per-word fill and a larger current line are not implemented. NetEase's
translation and word-level lyrics are not fetched or shown; only its line-synced `lrc.lyric` is
cached. Dots between lyric lines are not enabled.
