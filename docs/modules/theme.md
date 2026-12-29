# Theme

**Sources:** `tools/mod_theme.py`, `tools/awtk_style.py`, `tools/statusbar.py`, `tools/themeoff.py`.
The static look of the default theme, built at asset time, plus the status bar and the removal of stock's theme1. The
colours are the Black background with the Neutral accent; the run-time mapping is in [accent](accent.md).

## Default theme

`styles/*.bin` is AWTK's compiled theme (all stock theme files round-trip byte-exact). Only the **default theme** is
modded: black rows, white text, grey secondary text, no orange. The values are in `mod_theme.py` (`STYLE_EDITS`).

- Edits are pinned (file SHA-256, the old value and state count per edit).
- **Kept:** red error text, the green/red battery states, the red `icon_playing` disc, and every AWTK light default
  style: stock pages set their dark colours inline, and changing those defaults is how white-on-white happens.
- Two colours exist only for the accent mapping and are one blue level off their neutral (pressed row/key, Now Playing
  progress fill). No other style or source may use them.
- **Contrast gates, every build:** `audit()` checks every state of the row styles against every label style a row can
  hold (worst text at least 4.5:1 at rest and pressed). `page_audit()` checks every text widget of every `ui/*.bin`
  against its nearest opaque ancestor and fails if a pair falls below 4.5:1 and got worse. `mod_theme.py --scan TREE
  STOCK` repeats it on the finished tree.

### Stock art recoloured at build time

The orange left in stock art is recoloured (`ACCENT_ART`, `accent_to`; each file pinned by SHA-256, alpha kept).

### Switches

`sset_on` / `sset_off` are redrawn as a pill with a knob on the stock canvas, so no row moves: on = light track, dark
knob right; off = dark track, grey knob left. `pset_dual` / `pset_high` keep their words.

**Left orange on purpose:** the CD ripper art (its styles hard-code orange text), the Online search button, `chargebg`'s
red bolt, the hidden `p_hr`, and the store and bit-depth badges (brand art).

## Status bar

The layout table is `tools/statusbar.py`; it also lays out the pull-down's own copy of the bar (`view_sysbar`) with the
same widgets and positions, and `test/pod/assets.py` compares the two. The clock is centred; the sync icon and the moon
yield to keep the right group clear of it ([lineout](lineout.md)).

## theme1 is off

The palette ([accent](accent.md)) maps only the modded default theme, so stock's System > Theme choice is gone. Stock
keeps it in `/mnt/data/config.ini [SYSSET] THEME` (0 default, 1 theme1). Pinned word edits in demo
(`tools/themeoff.py`), with no payload code and no boot hook, so the kill switch cannot undo them:

- **The clamp in `config_init`:** any stored THEME other than 0 is read as 0. The file is never rewritten, so a stock
  restore brings theme1 back as it was.
- **The stock System page's row table:** the Theme entry moves to the end and the row count is one less.

The stock `release/assets/theme1` tree is deleted from the rootfs (`tools/mod_space.py`), and no build step or test
handles it. **The clamp must stay:** a demo without it would ask for `theme1` when `THEME=1` is in `config.ini`.
