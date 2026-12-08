#!/usr/bin/env python3
"""Settings > Home Screen (the page, and Sections: Daily Mix, Recent Albums and Listening Stats as three rows), > Main Menu and > Extras, drawn from the built tree's own pages (ui/m1plus_mainmenu.bin, ui/m1plus_extrascfg.bin): the Edit-mode look (docs/modules/menu.md) with the select mark
at the left, the reorder handle on the shown rows and the captions On Home / In Extras; a row being dragged (the lifted row on SG_FLOAT_BG, the others closed up around the empty slot); Settings > Extras
(the same rows, no handle, off rows dimmed); Settings > Appearance > Control Center (ui/m1plus_pulldown.bin: the same rows under Included Controls / More Controls). Approximate (PIL, not AWTK).

Usage: uv run python -I tools/preview/preview_menucfg.py WORKDIR [OUT.png]     (out/preview/menucfg-mock.png)
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import build, preview, preview_icons as PI, preview_settings as PSET
import pod_pages as P

ROW, TOP, SCREEN = 52, 50, 450
DEFAULT = b'12345\n'          # Cover Flow, Albums, Artists, Songs, Playlists
EXTRAS = b'12345-6a\n'        # Shuffle and Favorites turned off Extras


def abgr(word):
    return (word & 0xFF, word >> 8 & 0xFF, word >> 16 & 0xFF, 255)


def dragging(s, ids, item, slot):
    """The Main Menu with `item` (one of the shown ids) lifted over slot `slot` of the shown rows: the others close up around the empty slot, the lifted row on SG_FLOAT_BG at the finger (20 px above the slot)."""
    order, rest = preview.mainmenu_rows(ids)
    shown = [i for i in ids if i != item]
    names = ['pod_hdr0'] + [f'pod_row{i}' for i in shown] + ['pod_hdr1'] + [f'pod_row{i}' for i in rest]
    kw = dict(marks={f'pod_mark{i}': i in ids for i in range(len(P.ITEMS))}, show={f'pod_dim{i}' for i in rest}, hide={f'pod_handle{i}' for i in rest})
    base = PI.pod_page(s, 'm1plus_mainmenu', 9, order=names, **kw)
    y0 = TOP + P.HDR_H + slot * ROW                                  # the empty slot
    im = base.copy(); im.paste((0, 0, 0, 255), (0, y0, base.width, y0 + ROW)); im.paste(base.crop((0, y0, base.width, SCREEN - ROW)), (0, y0 + ROW))
    lifted = PI.pod_page(s, 'm1plus_mainmenu', 1, order=[f'pod_row{item}'], fill=abgr(PI.offsets()['SG_FLOAT_BG']), **kw).crop((0, TOP, base.width, TOP + ROW - 1))
    im.paste(lifted, (0, y0 - 20))
    return im.crop((0, 0, base.width, SCREEN)).convert('RGB')


def main():
    if len(sys.argv) < 2: sys.exit(__doc__)
    s = PI.Side(sys.argv[1], True, 'en_US'); s.mark = lambda *a: None
    out = sys.argv[2] if len(sys.argv) > 2 else os.path.join(build.ROOT, 'out', 'preview', 'menucfg-mock.png')
    ids = P.parse_menu_full(DEFAULT)[0]
    crop = lambda im: im.crop((0, 0, 320, SCREEN))
    PSET.sheet([('Main Menu', crop(preview.mainmenu_page(s, DEFAULT))),
                ('Dragging Songs up', dragging(s, ids, 4, 1)),
                ('Home Screen', crop(PSET.draw_page(s, 'm1plus_homeset'))),
                ('Sections', crop(preview.sections_page(s))),
                ('Sections, swapped, Daily Mix off', crop(preview.sections_page(s, (1, 0, 2), (1, 2)))),
                ('Settings > Extras', crop(preview.extrascfg_page(s, EXTRAS))),
                ('Control Center', crop(preview.pulldown_page(s, b'2063-1457\n')))], out)
    print(out)


if __name__ == '__main__':
    main()
