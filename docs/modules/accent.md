# Accent and the palette

**Sources:** `patch/palette.c`, `patch/palette.h`, `tools/palette.py` (the model and name lists), `tools/palette_audit.py`,
`tools/pod.py` (`STYLE_COLOR`, `IMAGE_ADD`, `STYLE_GRADIENT`, `LIGHT_PINS`), `patch/offsets.inc` (`ROLE_*`, `ACC_*`,
`LIGHT_*`). **Test:** `test/pod/palette.py` runs the compiled `pal_map` against the model.

The user picks a system accent colour, a page background (Black, Light or Auto) and whether the accent tints it
(Tinted). All go through **one palette layer**: every colour the stock painter gets passes `pal_map(colour)`, and LVGL
pages take the same settings (`lvu_relight`). Black + Neutral is the identity: every hook is a pass-through and the
device renders as stock. Three hooks serve the layer ([payload](payload.md) hooks 10 - 12). Stock's theme1 is forced
off, so the palette maps only the modded default theme ([theme](theme.md)).

## Settings

Settings > Appearance holds Background, Accent and Tinted. The files are under `/mnt/data/m1plus/`, written atomically
(`home_write_atomic`); a failed save changes nothing.

| File | Values |
|---|---|
| `appearance-accent` | one digit 0..6 (Neutral, Red, Orange, Green, Teal, Purple, Champagne); else Neutral |
| `appearance-background` | `0` Black, `2` Light, `3` Light Auto (Light 07:00 to 18:59); else Black. A `1` (written up to 1.13) reads as Black with Tinted on |
| `appearance-tinted` | `1` on, `0` off; missing is off, or on while the background file still holds `1` |

Tinted does nothing under Neutral.

## Accents

**Neutral is the default and looks as it always did; no default is ever blue.** With an accent:

- pressed rows, cards and Play / Shuffle buttons take a soft tint of it (text stays white); the white Play pill presses
  to the solid accent;
- row glyphs, switches that are on, slider and progress fills, picker checks and the playing marker take the accent;
- a glyph on an accent disc stays dark (white on Orange or Teal would be about 2:1);
- **never accent:** chevrons, secondary text, the navbar, body text, card backgrounds.

Cover-tinted pages keep their cover background; their controls may take the accent, in Light too.

## How the mapping works

**Role colours are unique** (`ROLE_*` in `offsets.inc`) so `pal_map` can tell them from the greys and whites that stay:
each is one blue level off such a neutral. `roles_tests` scans every built style, page and source: role colours appear
only where defined. A cover-derived colour equal to a role colour is moved one level (`pal_not_role`).

**Order:** `pal_map` looks for a role colour first; only then applies the background. A role colour is neutral, so the
background step would change it before the accent could find it.

**Images** are tinted by exact name or name prefix at decode, never swapped at press time. The lists and their kinds
(fill, switch, press, disc, glyph, tile ...) are `ACCENT_*` in `tools/palette.py`, generated into `stock.h`;
`palette_audit.py WORKDIR` lists what is tinted. A tinted name is tinted *instead of* flipped, so the accent wins over
Light. Glyphs are matched by prefix where possible, because many exact names cost the hook on every untinted image.
Images are global, so cover-tinted pages get the tinted images too.

**Exempt windows** (`EXEMPT` in `tools/palette.py`: lock screen, full-screen cover, power-off splash, Pod, Cassette,
Vinyl, VU Meter, LVGL fullscreen pages), and Home while its grid is blank, keep their colours under any setting: the
style hooks pass through while one is the top main window. Their own pictures are in `KEEP`. One exception: the lock
screen's clock and date take the accent, set by the payload itself ([lock screen](lockscreen.md#the-clock)).

**Own drawing** asks the palette itself: `ui_ink` / `ui_fill_color` for the payload's canvas drawing, `pal_fill()`
(`lvu_pal.accent` in LVGL) for an accent fill. A colour baked into our own bitmap follows a change only at the next
bake.

## Background

**Black** is the default. **Tinted** washes dark neutrals and the images in `TINT_SURFACE` with the accent
(`pal_wash`); covers, `KEEP` and exempt windows are not washed, nor the black fades over a cover.

- **Cover-tinted pages are left by window, not by colour:** while the top main window is one of `COVER_PAGES`, the wash
  applies to no colour (`pal_cover_page`). A window opened over a page follows its own name.
- **The status bar follows the window in front.** It is a window of its own and is repainted only when invalidated, so
  `pal_bar_follow` (the bar's 1 s tick) repaints it once when its last paint was made under another answer. It can lag
  the page by up to a second. Black + Neutral and the kill switch add no listener.
- **The status bar dims with a page's scrim.** A scrim is a widget of the page's window, below the bar, so
  `m1_bar_scrim` notes it and the bar's `EVT_AFTER_PAINT` fills over itself once per shown scrim. Window and scrim
  pointers are only compared, and each window's `EVT_DESTROY` forgets them before an address can be reused.

## Light background

The UI is dark by construction, so Light flips colours where the painter gets them instead of editing assets.

- **The flip:** a neutral colour (channels within `LIGHT_SPREAD`) flips between `LIGHT_PAPER` and `LIGHT_INK`. A coloured
  colour and a clear one stay.
- **`style_get_color`** maps every style colour, only on the outermost call because the flip is not idempotent;
  `selected_text_color` is never mapped. **`style_get_gradient`** maps gradient stops. **`image_manager_add`** maps a
  decoded theme image by the rules of `KEEP`, `WHOLE` and `GLASS` in `tools/palette.py`: plates and capsules flip whole,
  otherwise an image with no colour that is mostly glyph flips.
- Album art, covers, wallpapers, photos and videos never change.
- AWTK's cover-tinted pages have no tint in Light: the tone becomes the neutral page colour and black fades become paper
  fades. A pastel tint would need a marker the hooks respect. LVGL pages have a pale one ([lvgl](lvgl.md#host)).
- Stock pages with colours of their own (Tidal, Hi-Res store, guides) keep their hues; their neutral parts flip.

## The timer

One UI-thread timer (`LIGHT_TICK_MS`) exists while the background is not Black or the accent is not Neutral. Each tick
re-evaluates Auto's hour, the kill switch and the bad-boot note. A change goes through `pal_apply`: cached images
dropped, open tinted pages relit, the window manager repainted. Nothing runs per paint but a flag test. This is the
payload's one global timer.

## Other accent users

Pages that bake or paint their own accent parts do so in their own module with `pal_fill()`: the clock
([lockscreen](lockscreen.md#the-clock)), Listening Stats ([listens](listens.md#page)), EQ, index rail, Cover Flow's
slider, selection marks and progress rings.

## Safety

- Hooks 10 - 12 are the accepted relaxation of "nothing at paint". They are pinned (`LIGHT_PINS`), fall back to stock
  (the gradient hook reimplements the leaf exactly) and are pass-throughs while the palette is inactive.
- The palette is inactive under the **kill switch** (either file) and the **bad-boot note** `/mnt/data/m1plus-bad`. The
  setting is read at the first paint, the kill switch again at each tick.
- A crash in a hook before the boot guard arms is not covered by the guard: the SD kill switch is the way out.
