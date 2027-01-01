# Icons

**Sources:** `tools/mod_icons.py`, `tools/mod_icons_pins.txt`, `tools/status_art.py`, `tools/audit_images.py`,
`assets/icons/`.

`mod_icons.py` draws every replaced image at its exact stock size and mode. The build only copies the committed PNGs
(`assets/icons/png/`), so there is no rasteriser in the build and it stays deterministic. Which glyph goes where is in
the tables of `mod_icons.py`.

- `--generate` re-renders the PNGs (`rsvg-convert` + Pillow); `--pins` writes the stock SHA-256 pins; `--check
  [WORKDIR]` verifies pins, size and mode.
- `--fetch TGZ` adds the used SVGs the folder lacks from a pinned npm tarball (parsed as data: whitelisted tags and
  attributes). It never overwrites or deletes a committed SVG: some are hand-edited or kept as drawing references. Wire
  the glyph into a table first, then fetch and `--generate`.
- Text badges are drawn with Pillow, so a regenerate on another Pillow/FreeType can shift their pixels; commit only the
  PNGs you meant to change.

## Sources

| set | where | licence |
|---|---|---|
| Lucide (`lucide-static`, pinned tarball) | `assets/icons/lucide/svg/` | ISC, `assets/icons/lucide/LICENSE` |
| Tabler (`@tabler/icons`), `T:` prefix, only where Lucide lacks one | `assets/icons/tabler/svg/` | MIT, `assets/icons/tabler/LICENSE` |
| custom, drawn in Lucide's style (24 grid, 2 px stroke, round caps) | `assets/icons/custom/` | ours |
| `radio-set.svg` (Radio's placeholder): IconPark `radio` redrawn | `assets/icons/custom/` | Apache-2.0, Copyright ByteDance (https://github.com/bytedance/IconPark), noted in the file |
| service marks `dlna`, `lastdotfm` (Simple Icons), `musicbrainz` (Wikimedia Commons) | `assets/icons/custom/` | CC0-1.0; public domain. Trademarks of their owners, noted in the files |
| the Shanling mark, cut from stock `shutdown.png` (SHA-256 pinned) | stock art | |

**Rule:** an icon gets a real Lucide glyph (Tabler where Lucide has none), or is drawn in Lucide's style, or keeps its
stock image when that is decent. Lucide has no filled style: `name:filled` fills the outline; `ellipsis` is always
filled.

## Style

- 2 px strokes, thinner for small glyphs; glyphs are fitted to the stock canvas by ink size.
- List icons are bare white glyphs, no disc; only the Home grid keeps grey discs. The `icons` step runs late in the
  build, so it overrides the theme step's grey discs.
- One shared list chevron (`mod_icons.pod_chevron`), placed so every list's chevron lands on the same column.
- The status bar is one filled set (`status_art.py`), drawn at each stock canvas size.
- **Every touch target is unchanged.**

## Menus

The two kinds of menu draw their icons at different sizes, so a row names an icon of its own menu's family:

- A "..." card: `pod_ic_vs*` in `SONGS_IMAGES` or `pl_ic_*`, drawn by `menu_icon`.
- A bottom sheet: `SHEET_ICONS`, by name or through the map in `lvmenu.c`.

## No-cover placeholder

Every picture that stands for missing art is one tile (`mod_icons.nocover`, `NOCOVER_*`): an opaque grey gradient with
the filled `music-note`, at each stock size.

- `p_default` is the one the payload decodes by name (grids, Cover Flow, Now Playing, bars, headers).
- `defaultcover` and `scover_default` are stock's: the lock screen's last fallback blows up the small one
  ([lockscreen](lockscreen.md)). `albumcover_*` are the stock list rows'.
- Not this tile: the artist photo placeholder (a circle drawn by `ap_placeholder`, `ARTIST_ART`) and the Pod's own
  `ipod_placeholder` ([ipod](ipod.md)).

## Audit

`tools/audit_images.py STOCK [TREE]` lists referenced images still byte-identical to stock. All of those are kept on
purpose: keyboard keys; backgrounds, scroll arrows and unused AWTK check/radio art; brand, codec and protocol badges;
Tidal / HiFi store / purchase / guide images; CD ripper images; already neutral or white art.

`test/navbars-stock.sha256` holds the digest of the images directory, so an intended image change updates it.
