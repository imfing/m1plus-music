"""The view-sort glass PNG assets (tools/mod_icons.py)."""
import os
import mod_icons
from harness import *   # noqa: F401,F403  (test/patch.py initialises the harness before loading a module)


def card_asset_tests(ctx):
    expect = ctx.expect
    for name, (w_, h_, r_) in (('vs_glass7', mod_icons.GLASS_VIEWSORT), ('vs_glass6', mod_icons.GLASS_VIEWSORT6), ('vs_glass5', mod_icons.GLASS_VIEWSORT5)):
        raw = open(os.path.join(WORK, 'rootfs', f'release/assets/default/raw/images/xx/{name}.png'), 'rb').read()
        gen = mod_icons.glass_image(w_, h_, r_, fill=mod_icons.GLASS_SHEET_FILL)
        expect(raw == open(os.path.join(mod_icons.PNG, f'{name}.png'), 'rb').read() and same_pixels(raw, gen) and (w_, r_) == (72, O['PL_CARD_R']),
               f'{name}.png is the generator output pixel for pixel ({w_} x {h_}, r {r_}, the sheet\'s fill)')
    expect(mod_icons.GLASS_VIEWSORT[1] == 7 * 50 and mod_icons.GLASS_VIEWSORT6[1] == 6 * 50 and mod_icons.GLASS_VIEWSORT5[1] == 5 * 50
           and not [n for n in ('vs_glass',) if os.path.exists(os.path.join(mod_icons.PNG, n + '.png')) or os.path.exists(os.path.join(WORK, 'rootfs', f'release/assets/default/raw/images/xx/{n}.png'))],
           'the glasses are seven rows (library), six rows (the scoped page) and five rows (the Songs library) high; the old vs_glass name is gone')
    png = os.path.join(mod_icons.PNG, 'pl_glass.png')
    expect(os.path.exists(png), 'the Playlists glass is still there for its own users')


SECTIONS = [card_asset_tests]
