# Font

**Sources:** `tools/mod_font.py`, `tools/font_inter.py`, `assets/fonts/`, `patch/fontregion.c`,
`patch/textgamma.c`, `tools/textgamma.py`.
The UI uses one file, `release/assets/default/raw/fonts/default.ttf`, rewritten by code point. Its
unitsPerEm (256), hhea ascender/descender/lineGap and OS/2 metrics stay stock, so every layout sized
from them still adds up. The font step runs first, so every later step measures the new font. A
second file, `lyrics.ttf`, serves the lyric lines only. Text width rules: [ui-rules](ui-rules.md)
"Text width".

## Latin (Inter)

Latin, Greek and Cyrillic come from **Inter Medium**, from the committed subset `assets/fonts/Inter-m1plus.ttf`
(`font_inter.py` regenerates it byte-identically; OFL in `assets/fonts/`).

- Outlines are scaled so the cap height equals Arial's; digits map to the tabular forms so numbers do not jitter.
- Every advance is tightened (tracking 8): demo adds 1 px per glyph, which would otherwise make Inter wider than the
  stock face.
- **Why Medium:** at 16 to 21 px on the unhinted panel Regular's stems read thin on black pages.
- One stock label clips: uk_UK "System Settings" in the navbar title. It is stock's and stays.

## CJK (SHS)

CJK, kana, Hangul and CJK punctuation and fullwidth forms come from **Source Han Sans SC Medium**, placed so the
ideographs' ink centre matches Inter's capitals. Conjoining jamo, halfwidth Hangul, Thai, Arabic, symbols and arrows
keep the stock glyphs.

- **Why Medium:** Regular reads thin, and emboldening it fills in dense ideographs.
- **Fetched, never committed:** the SHS zip is pinned by SHA-256 and fetched by `mod_font.py --fetch`. Committing it
  would be a Modified Version that cannot keep the reserved name "Source". The merged font keeps the stock name table
  and appends the Inter and SHS copyright lines and the OFL.
- **Merge:** the tree font must be the stock SHA-256. `mod_font.verify` checks that metrics stay stock and that every
  stock code point still maps, with ink wherever stock had ink (no tofu).

## Regional forms

One file cannot hold three fonts (a second 10 MB face would not fit the rootfs). So `default.ttf`
carries the SC forms in its Unicode cmap (3, 1), which stb_truetype picks, plus three more format-4
subtables on the Mac platform, which it never picks: (1, 25) SC, (1, 1) JP, (1, 2) TC. Each is the
default map with that region's glyph wherever it differs from SC (`mod_font.REGIONS`).

- Ideographs are limited to the region's common set because of the rootfs size: JP the JIS X 0208
  level-1 kanji, TC the Big5 frequent hanzi. Every differing non-ideograph is included.
- Every regional map gives `—` and `…` SHS's full-width forms, so `——` and `……` run on in Chinese
  and Japanese UIs. The ink of `—` is stretched past both edges because demo's +1 px per glyph would
  leave a gap. The default map keeps Inter's for English and the other Latin UIs.
- Curly quotes stay Inter's in every map, so `Don’t` in a Chinese UI is not split by a full-width
  apostrophe.
- **Runtime:** `patch/fontregion.c` points the live font's `index_map` at the subtable of the UI
  language (`ja` JP; `zh` with `HK` or `TW` TC; other `zh` SC; anything else or the kill switch, the
  default map). It then empties the glyph cache and repaints, only when the choice changes. It runs
  from the boot guard's ready path and from one 10 ms timer after `EVT_LOCALE_CHANGED` or
  `EVT_THEME_CHANGED`. No hook.
- The language picks the forms, not the text: a Japanese title in a Chinese UI uses SC forms. A
  per-text choice would need code at paint.

## Lyrics face

`release/assets/default/raw/fonts/lyrics.ttf` (AWTK font name `lyrics`) is the Inter **Bold** subset
(`font_inter.py --weight Bold`), tracked a little looser (`LYRIC_TRACKING`), with the same vertical metrics as
`default.ttf` so a size is the same number of pixels and the baseline matches.

- **Why a separate file:** AWTK has no per-glyph fallback, so every glyph of a draw comes from one font. A line whose
  code points are all in `lyrics.ttf` (`ly_latin`) takes the bold face; any other line takes the default font
  ([lyrics](lyrics.md)). The Vinyl, VU and Pod titles do the same.
- A font that cannot be loaded falls back to the default font.

## Coverage gamma

stb_truetype blends each glyph's coverage straight into sRGB, so light text on black reads thin. Every freshly
rasterised mask of the default and lyrics fonts is mapped once through a gamma table (`tools/textgamma.py`).

- `tg_apply` swaps the font object's get_glyph slot: a cache hit is already mapped, a miss is rasterised by stock and
  mapped in place, so no glyph is mapped twice.
- Dark text on white (Light Mode, the Pod's Light screen) reads heavy at the normal gamma, so it takes a softer table.
  The Pod in front goes by its own screen, not the system's (`tg_soften`: 1 white, 2 black, 0 hands back). The glyph cache
  key has no gamma, so every change empties both AWTK's cache and LVGL's glyph store (`lvu_glyph_clear`).
- Mono fonts, non-stb fonts, a foreign get_glyph slot and the kill switch leave stock. No hook and no per-paint work.

## Limits

- Rootfs size: stock is the limit (`fwtool` enforces it). The font changes fit, with the regional
  forms and `lyrics.ttf` taking most of the headroom.
- Latin UIs draw CJK ellipsis and dashes with Inter's.
- The colon is not raised between digits (no contextual alternates in AWTK).
- Combining marks are drawn without positioning; the few absent from Inter keep the stock glyph.
- The pull-down's volume label (`100` at 16 px) fits the stock 30 px label; the font step does
  nothing for it.
