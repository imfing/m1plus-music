#!/usr/bin/env python3
"""The release sheet (out/preview/release-preview.png, gitignored): PIL mock-ups of the stock screens this build changes (docs/ui.md), drawn by the look previews from one
finished tree. Approximate, not AWTK; sample data. Our own pages are real frames: tools/preview/preview_manual.py.

  Home pages 1 and 3 (Tabler icons, the M1+ Music icon) + status bar                   preview_icons.home
  lock screen over the default wallpaper, unified battery (playing, idle + charging)   preview_lockscreen
  status bar / lock screen battery at 8x                                               preview_battery
  and beside it in out/preview/: the EQ, Sleep Timer and Line Out marks of the status bar, the lock screen's mini layout

Usage: uv run python -I tools/preview/preview.py WORKDIR [OUT.png]     (default out/preview/release-preview.png, gitignored)
       uv run python -I tools/preview/preview.py --build latest|DIR   (a dev build's tree, sheet in its previews/; `make preview`)
"""
import argparse, os, subprocess, sys, tempfile
from PIL import Image, ImageDraw
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))
import build, workflow, preview_icons as PI

from awtk_ui import RAW


def run(script, *args):
    subprocess.run([sys.executable, '-I', os.path.join(HERE, script), *args], check=True, stdout=subprocess.DEVNULL)


def shot_bars(work):
    """The status bar while a Screenshot is pending (the camera shown, Wi-Fi and a connected Bluetooth lit), with the 12 h and the 24 h
    clock, then the same bar as it is for the capture (the camera hidden), then with Battery Percentage on (100%, 87%, 5%, 87% with the
    camera too, and 87% with the Sleep Timer's moon), drawn from the tree's own system_bar.bin; 3x."""
    import preview_theme as PT
    t = PT.Tree(work)
    rows = []
    P, C, L = 'bar_power', 'bar_charge', 'bar_lowpower'
    # (clock, camera, percentage text (None: the setting off), fill level, battery picture, SyncLink lit); the last row also shows the Sleep Timer's moon
    cases = (('12:59 PM', True, None, 86, P, False), ('12:59', True, None, 86, P, False), ('12:59 PM', False, None, 86, P, False),
                                                ('12:59 PM', False, 100, 100, P, False), ('12:59', False, 87, 87, P, False), ('12:59 PM', False, 5, 5, P, False),
                                                ('12:59 PM', False, 63, 63, C, False), ('12:59 PM', False, 0, 0, L, False), ('12:59 PM', False, 100, 100, P, True),
                                                ('12:59 PM', True, 87, 87, P, True), ('12:59 PM', False, 87, 87, P, False))
    for i, (clock, shot, pct, fill, state, sync) in enumerate(cases):
        im = Image.new('RGBA', (320, PT.BAR), (0, 0, 0, 255))
        PT.status_bar(im, t, pct=fill, shot=shot, clock=clock, label=None if pct is None else f'{pct}%', state=state, synclink=sync, sleep=i == len(cases) - 1); rows.append(im)
    sheet = Image.new('RGB', (320, len(rows) * PT.BAR + 6 * (len(rows) - 1)), (0x2A, 0x2A, 0x2A))
    for i, im in enumerate(rows): sheet.paste(im.convert('RGB'), (0, i * (PT.BAR + 6)))
    return sheet.resize((sheet.width * 3, sheet.height * 3), Image.NEAREST)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('work', nargs='?'); ap.add_argument('out', nargs='?')
    ap.add_argument('--build', help='dev artifact directory or latest')
    a = ap.parse_args()
    if bool(a.work) == bool(a.build): ap.error('give a tree path or --build, not both')
    if a.build:
        directory = workflow.build_dir(a.build)
        work = str(directory / 'tree'); record = workflow.validate_tree(work, current=False)
        out = a.out or str(directory / 'previews/sheet.png')
    else:
        work = a.work; record = workflow.validate_tree(work, current=False)
        out = a.out or os.path.join(build.ROOT, 'out/preview/release-preview.png')
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    raw = os.path.join(work, RAW)
    outdir = os.path.dirname(os.path.abspath(out))
    s = PI.Side(work, True); s.mark = lambda *a: None   # no C/K markers here
    PI.eq_bars(s).save(os.path.join(outdir, 'eqmark.png'))   # the EQ mark: off, on, on with Line Out, the pull-down's bar
    PI.sleep_bars(s).save(os.path.join(outdir, 'sleepbar.png'))   # the Sleep Timer icon: off, on, on with EQ and Line Out, the pull-down's bar
    PI.lineout_bars(s).save(os.path.join(outdir, 'lineout.png'))   # the Line Out pill: bar off / on, then the pull-down's bar copies on
    with tempfile.TemporaryDirectory() as t:
        p = lambda n: os.path.join(t, n)
        run('preview_lockscreen.py', raw, p('lock.png'), f'release={raw}/ui/screensaver_page.bin',
            f'release={raw}/ui/screensaver_page.bin,idle,charging,pct=40', '--wallpaper', 'stock')
        run('preview_lockscreen.py', raw, os.path.join(outdir, 'lock-mini.png'), f'large={raw}/ui/screensaver_page.bin', f'mini={raw}/ui/screensaver_page.bin,mini',
            f'mini idle={raw}/ui/screensaver_page.bin,mini,idle', '--wallpaper', 'stock')
        run('preview_lockscreen.py', raw, os.path.join(outdir, 'lock-mini-busy.png'), f'mini={raw}/ui/screensaver_page.bin,mini', '--wallpaper', 'busy')
        run('preview_battery.py', work, p('bat.png'))
        lock, bat = (Image.open(p(n + '.png')).convert('RGB') for n in ('lock', 'bat'))
    home, home3 = PI.home(s, 0).convert('RGB'), PI.home(s, 2).convert('RGB')
    bars, bars_same = PI.bars_compare(s); bars = bars.convert('RGB')
    cols = [('Home page 1', home), ('Home page 3: the M1+ Music icon', home3)]
    cols += [('Status bar: real (top), pull-down; below, their difference x16 (' + ('identical' if bars_same else 'DIFFER') + ')', bars),
             ('Lock screen over the default wallpaper (playing, idle + charging)', lock)]
    pad, lab = 12, 20
    # rows of panels, packed left to right
    rows = [cols[i:i + 3] for i in range(0, len(cols), 3)]
    wid = max(sum(i.width for _, i in r) + pad * (len(r) + 1) for r in rows)
    wid = max(wid, bat.width + 2 * pad)
    hei = sum(max(i.height for _, i in r) + lab + pad for r in rows) + bat.height + 2 * pad + 40
    sh = Image.new('RGB', (wid, hei), (0x2A, 0x2A, 0x2A)); d = ImageDraw.Draw(sh)
    d.text((pad, 6), f'{record["tag"]} {record["mode"]} (approximate; 1:1 device pixels)',
           fill=(255, 255, 255), font=PI.ANN)
    y = 30
    for r in rows:
        x = pad
        for title, im in r:
            d.text((x, y), title, fill=(0xAA,) * 3, font=PI.ANN); sh.paste(im, (x, y + lab)); x += im.width + pad
        y += max(i.height for _, i in r) + lab + pad
    d.text((pad, y), 'Battery, status bar and lock screen, 8x', fill=(0xAA,) * 3, font=PI.ANN)
    sh.paste(bat, (pad, y + lab))
    sb = shot_bars(work)
    sh2 = Image.new('RGB', (wid, sh.height + sb.height + lab + pad), (0x2A, 0x2A, 0x2A))
    sh2.paste(sh.crop((0, 0, wid, y + lab + bat.height + pad)), (0, 0))
    y2 = y + lab + bat.height + pad
    ImageDraw.Draw(sh2).text((pad, y2), 'Status bar while a Screenshot is pending: 12 h clock, 24 h clock, then as captured (camera hidden); then Battery Percentage on: 100%, 87%, 5%, with the camera too; 3x', fill=(0xAA,) * 3, font=PI.ANN)
    sh2.paste(sb, (pad, y2 + lab))
    PI.save_compact(sh2.crop((0, 0, wid, y2 + lab + sb.height + pad)), out); print('wrote', out, sh2.size)


if __name__ == '__main__':
    main()
