# Lyrics page

**Sources:** `patch/lyrics.c`, `patch/lyrics.h`, `patch/lyrtag.c`, `patch/lvlyr.c`, `patch/lvgl/lvlyr.c`,
`patch/lvplay.c`, `tools/mod_nowplaying.py`, `tools/mod_font.py`, `tools/font_inter.py`, `tools/pod_pins.py`
(`LYRICS_PINS`, `LRCOPEN_PINS`, `LRCACCESS_PINS`).

Synced lyrics on [Now Playing](lvgl-player.md#now-playing)'s second side and in the
[idle view](bigcover.md#idle-view): word-by-word highlight when the file times its words, spring scrolling,
drag to browse, tap to seek, intro dots. Stock loads and parses `.lrc`; we hook its open and access for plain and
embedded lyrics. `patch/lyrics.c` has the wrapping, spring, opacity and clock math.

## Stock integration

- Stock's `mclLoadExLyric` fills its local lyric deque as a track starts. `lvly_read` copies up to `LY_MAX` lines
  through the locked readers `mclGetLyricSize` / `mclGetLyricTime` / `mclGetLyricBuffer`.
- The deque is read once per track, again after `LVLY_SETTLE_MS`, and on return to the foreground, so lyrics
  saved by Find Lyrics or a new text size apply at once. `lvly_sig` detects a replacement.
- `lvly_glyph` asks `ly_font()` for the font at each new glyph and never keeps it ([fonts](fonts.md)).
- A line is cut at `LY_BUF` bytes on a UTF-8 boundary. Leading blanks, including no-break and full-width spaces,
  are dropped (`ly_lead`): stock keeps everything after the timestamp's `]`. See [payload](payload.md).

## Full screen and Find Lyrics

- The disc at the `"..."` button's place gives the lines the whole screen; a tap, or a track without lyrics, brings
  the controls back. It is the same renderer as the idle view (`lyv_height`).
- With no lines the side shows "No lyrics". For music with Wi-Fi up and a track `onlineart_can()` accepts, it also
  shows the **Find Lyrics** link, which opens [Cover & Lyrics](onlineart.md) on its Lyrics tab.
- Podcasts and audiobooks show [episode notes](lvgl-player.md#episode-notes-page) instead.
- Subsonic: a stream shows the server's lyrics ([subsonic](subsonic.md)), else its cached file's tags; a download has a
  file of its own.

## Word timing

Enhanced LRC puts a time before each word or syllable: `[00:12.30]<00:12.30>Hello <00:12.80>there<00:13.40>`.
Stock keeps the text after a line's last `]` as it is, so the tags arrive in the line (`ly_words` takes them out).

- A tag is `<m:ss>` with an optional `.f` or `:f`; anything else in angle brackets is text. At most `LY_WORDS`
  pieces a line. A tag before a blank ends the word before it, so a pause stays a pause.
- A line with tags starts with its first word when that is close to stock's whole second (`lvly_times`).
- The sweep redraws only the changed columns and does not count as movement for the host's frame pace.
- **Clock** (`ly_clock`): stock gives whole seconds, polled by demo every 200 ms (pinned), so a new second is seen
  late by a varying amount. The clock runs on past the second and only moves forward when one is seen early. Pause
  freezes it; a start, resume or seek begins anew.

## Layout and motion

- The current line is anchored at `LYV_ANCHOR`; tall lines sit higher so the next one still shows.
- A line wraps to at most `LY_LINES_MAX` rows (greedy at spaces, by code point for CJK), then ends in `…`. Lines are
  broken lazily (`ly_split`, `lay_out`).
- Inter Bold (`ly_latin`, subset `lyrics.ttf`) for Latin, Greek and Cyrillic lines at Medium and Large; other
  scripts, mixed lines and Small use the default font (bold is too heavy when small).
- Opacity falls with distance from the current line and fades at both edges.
- Motion is an anchored, staggered spring in integer math, without blur (`ly_spring`, `ly_delay`, `follow`). Large jumps and new lyrics snap.
- A vertical drag browses (`lvu_scroll`, [Scrolling](lvgl-lists.md#scrolling)); after `LY_IDLE_MS` the lines return.
- A tap seeks to the line, except when stopped, on unsynced lyrics or just after a spring starts. `LY_HOLD_MS` and
  `LVLY_SEEK_MS` stop the player's lagging position from pulling the highlight back.
- **Intro dots:** shown when the first line starts at `LY_DOT_MIN_S` or later.

## Text size

Settings > Now Playing > **Lyrics Text Size**: Small, Medium, Large (default), in
`/mnt/data/m1plus/nowplaying-lyrics-size` (`0\n`, `1\n`, `2\n`). `ly_sizes` holds the metrics. A change re-breaks
the lines when the page returns to the foreground.

## Unsynced lyrics

Stock's `.lrc` reader (`0x5d3598`, tail-called by `mclLoadExLyric`) skips lines without a time tag
(`0x5d3dec`), so plain lyrics gave no rows.

- **Hook 43** (the reader's `fopen`, `ly_lrc_file`): a file up to `LY_LRC_CAP` with text and no time tag
  (`[ar:…]` and `[Chorus]` are not tags) is opened as a copy in `/tmp/m1plus-plain.lrc`, unlinked at once. Each
  line gets `[mm:ss.00]` with its index as seconds, so keys are distinct and the reader's sort keeps the order.
  `[` and `]` in the text become `(` and `)`, because the reader takes text after the last `]` (`0x5d3df8`). Line
  length and count are capped (`LY_LRC_LINE`, `LY_LRC_LINES`). Stock converts UTF-16 and GB18030 before this
  `fopen`. On any failure, a timed file or the kill switch: stock's `fopen`.
- **The page** treats the lines as plain when count and timestamps match what was written (`ly_plain_lines`): all
  white, no current line, no motion with the song, no seeking.

## Embedded lyrics

Stock never reads lyrics from tags: the reader tries `<track>.lrc`, then `<track>.LRC`, and gives up.

- **Hook 49** (the reader's `.LRC` `access`, `ly_lrc_access`): stock's `access` first, so a file beside the track
  wins. Otherwise the playing track's tags are read and written to `/tmp/m1plus-embedded.lrc`, whose path replaces
  the reader's (a 0x400-byte buffer); hook 43 then runs. UTF-8 gets a BOM so stock does not take it for GB18030;
  GBK bytes get none so stock converts them. Nothing embedded, a CUE track (the tags are the image's), a relative
  path, a failed write or the kill switch: stock's result.
- **Tag reader** (`patch/lyrtag.c`, own code from the public specs): headers only, every length checked against
  parent and file, bounded headers and text, never the cover art.
  - ID3v2.2-2.4 at the file start (`USLT` / `ULT`); compressed and encrypted frames skipped. Latin-1-marked text
    may really be UTF-8 or GBK (`lt_enc0`).
  - FLAC Vorbis comment `LYRICS` or `UNSYNCEDLYRICS`; MP4 `moov.udta.meta.ilst.©lyr`.
- The Pod lyrics view uses the same text ([iPod](ipod.md)); GBK bytes do not show there. [Get Info](songinfo.md#lyrics)
  reads it too and converts them.
- Not read: Ogg / Opus, DSF, APE, WMA, ID3 `SYLT`, ID3 at the end of a file, online and streamed tracks
  (TIDAL's come from [its server](tidal.md#playback)).

## Pins and safety

`LYRICS_PINS` covers stock's loader, `LRCOPEN_PINS` hook 43 and the reader steps the copy relies on,
`LRCACCESS_PINS` hook 49, its path buffer and record. Both hooks run on the UI thread, where `mclLoadExLyric`
runs the reader. No thread or lock is added.

## Limits

- No blur, translation or larger current line; no dots between lines.
- Word timing follows the player's position, without Bluetooth headphone delay.
- Every lyric line is broken at the first look, so long CJK lyrics cost more there.
