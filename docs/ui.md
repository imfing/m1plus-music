# UI reference

The screen is 320 × 480. Two UIs share it:

- **Our pages** are drawn by LVGL inside a full-screen AWTK page: [LVGL pages](modules/lvgl.md) (engine, page
  table), [lists](modules/lvgl-lists.md).
- **Stock pages** are Shanling's AWTK assets. The `tools/mod_*.py` steps edit them in `tools/build.py` order: they keep
  the widget names and pin the stock bytes that they replace.

Read [UI rules](modules/ui-rules.md) before changing either, then the feature's module doc
([index](architecture.md)). Shared looks: [fonts](modules/fonts.md), [theme](modules/theme.md),
[accent and palette](modules/accent.md), [icons](modules/icons.md), [navbars](modules/navbar.md),
[translations and text sizing](modules/i18n.md).

## Seeing a change

- Our pages: real frames from the built payload, see [recipes](recipes.md#looking-at-a-page).
- Stock Home, lock screen, battery and status bar: PIL mock-ups with sample data (`make preview`,
  `tools/preview/preview_lockscreen.py`, `tools/preview/preview_battery.py`). They are approximate. Text comes from the built tree's
  font through stb_truetype (`tools/stb_raster.py`), as on the device.
- On the player: Settings → Developer → [Screenshot](modules/screenshot.md).

Use the gitignored `out/preview/` for output.
