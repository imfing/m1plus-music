#!/usr/bin/env python3
"""The ui/*.bin assets M1+ Music adds and the widgets it adds to the stock status bar.

LVGL draws our pages (docs/modules/lvgl.md), so a page's asset is an empty window: one for the pages under the status bar, one for the fullscreen ones. They are new files, not edits of
stock ones (fwtool repack --allow-added lists them).

Usage: pod_ui.py WORKDIR   (writes ui/*.bin into WORKDIR/rootfs; prints the files)
"""
import argparse, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import awtk_ui
from awtk_ui import Widget
import pod_i18n, pod_pages
from pod_roles import INK_RGB

UI = 'release/assets/default/raw/ui'   # relative to a rootfs dir
UI_MODE = 0o744         # stock ui/*.bin mode
UI_MTIME = 1750924035   # a stock ui/*.bin mtime (2025-06-26); fixed so added assets build deterministically
SCREEN_W, SCREEN_H, WIN_H = 320, 480, 450   # a normal window is under the 30 px status bar
STATES = ('normal', 'pressed', 'over', 'focused', 'disable', 'selected')
KINDS = {'lvgl': False, 'lvgl_fs': True}   # the page kinds that have an asset: fullscreen or not
SYSTEM_BAR = f'{UI}/system_bar.bin'
SHOT_WIDGET = 'pod_shot'      # patch/shot.h SHOT_IND
SHOT_IMAGE, SHOT_W = 'pod_bar_shot', 16   # the 16 px camera tools/mod_icons.py adds to images/xx


def styled(w, states, prop, value):
    for st in states: w.set(f'style:{st}:{prop}', value)


def hidden(w):
    """Start hidden *and* insensitive. This demo's AWTK hit test (widget_find_target_default
    0x6789d4) checks only enable and sensitive, never visible, so a merely hidden widget still
    swallows every touch over its rectangle; the payload keeps the two in step at runtime."""
    w.set('visible', 'false')
    w.set('sensitive', 'false')
    return w


def build_page(page):
    """The window of the pages drawn by LVGL (patch/lvhost.c): one view, the window's size, that the payload paints and that takes every touch;
    LVGL draws the navbar too. label_title is never seen (it names the page, as on a stock page)."""
    fullscreen = KINDS[page.kind]
    props = [('name', page.name)] + ([('fullscreen', 'true')] if fullscreen else [])
    root = Widget('window', 0, 0, 0, 0, props)
    styled(root, STATES, 'bg_color', '#000000')
    view = Widget('view', 0, 0, SCREEN_W, SCREEN_H if fullscreen else WIN_H, [('name', 'lv_view')])
    styled(view, ('normal',), 'bg_color', '#000000')
    title = hidden(Widget('label', 36, 14, 200, 22, [('name', 'label_title'), ('style', 'navbar_label_white'), pod_i18n.text_prop(page.title)]))
    styled(title, ('normal', 'disable', 'focused'), 'text_color', INK_RGB)
    root.children = [view, title]
    return root


def emitted(pages):
    """The pages that have an asset."""
    return [p for p in list(pages) + list(pod_pages.EXTRA_PAGES) if p.kind in KINDS]


def write_assets(rootfs, pages):
    out = []
    for page in emitted(pages):
        root = build_page(page)
        data = awtk_ui.serialize(root)
        assert awtk_ui.parse(data).name == page.name, 'round-trip name mismatch'
        assert awtk_ui.serialize(awtk_ui.parse(data)) == data, 'asset does not round-trip byte-exact'
        rel = f'{UI}/{page.key}.bin'
        path = os.path.join(rootfs, rel)
        with open(path, 'wb') as f: f.write(data)
        os.chmod(path, UI_MODE)
        os.utime(path, (UI_MTIME, UI_MTIME))   # deterministic build: fixed mtime on added files
        out.append((rel, len(data)))
    return out


def add_shot_indicator(rootfs):
    """The Screenshot countdown's camera: one hidden, insensitive image, the last child of the status bar's right-aligned
    icon group (view_bar_right, so after the Wi-Fi icon and next to the battery outline). The group's layouter skips
    an invisible child (widget_get_children_for_layout 0x65b394, keep_invisible off), so while it is hidden the bar is
    laid out as stock; patch/shot.c shows it for the countdown, and the group then makes room for it: the icons to its
    left move 16 + 4 px left, the clock and the left group stay put."""
    def edit(root):
        right = root.find('view_bar_right')
        assert right is not None and root.find(SHOT_WIDGET) is None, 'unexpected system_bar layout'
        right.children.append(hidden(Widget('image', 0, 0, SHOT_W, 0, [('name', SHOT_WIDGET), ('image', SHOT_IMAGE), ('draw_type', 'center')])))
    from modlib import edit_ui
    edit_ui(os.path.join(rootfs, SYSTEM_BAR), edit)


def add_battery_label(rootfs):
    """The Battery Percentage's number (patch/battery.c): hidden, in the battery's body, in the status bar and in the pull-down's own bar (tools/statusbar.py battery_parts;
    the lock screen's is tools/mod_lockscreen.py). The payload sets its text."""
    import statusbar
    from modlib import edit_ui
    edit_ui(os.path.join(rootfs, SYSTEM_BAR), lambda root: statusbar.battery_parts(root))
    edit_ui(os.path.join(rootfs, 'release/assets/default/raw/ui/dialog/dropdown_dialog.bin'), lambda root: statusbar.battery_parts(root, '_dd'))


def asset_rels(pages):
    return [f'{UI}/{p.key}.bin' for p in emitted(pages)]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('workdir')
    a = ap.parse_args()
    rootfs = os.path.join(a.workdir, 'rootfs') if os.path.isdir(os.path.join(a.workdir, 'rootfs')) else a.workdir
    for rel, n in write_assets(rootfs, pod_pages.PAGES):
        print(f'wrote {rel} ({n} bytes)')


if __name__ == '__main__': main()
