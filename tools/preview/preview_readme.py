#!/usr/bin/env python3
"""The README's screenshots (docs/screenshots/*.webp): rows of the user manual's shots (preview_manual.py), framed on a clear background.

  uv run python -I tools/preview/preview_readme.py (--build latest|DIR | --tree WORKDIR) [ROW ...]
"""
import argparse, os, sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))
import build, preview_manual, workflow
from PIL import Image, ImageDraw

SHOTS, OUT = Path(build.ROOT) / 'out/readme', Path(build.ROOT) / 'docs/screenshots'
# Each row's shots; a tuple is a column of landscape shots, as wide as a portrait one
ROWS = {'library': ('coverflow', 'albums-grid', 'artist-albums', 'search'),
        'playback': ('now-playing', 'lyrics', 'queue', 'cc-music'),
        'light': ('home-pins-light', 'artist-albums-light', 'now-playing-light', 'control-center-light'),
        'modes': (('cassette', 'cassette-cover'), 'vinyl', 'vu-meter', 'pod-music'),
        'extras': ('daily-mix-home', 'podcasts-home', 'eq-page', 'stats-week'),
        'streaming': ('tidal-for-you', 'subsonic-root', 'radio', 'storage')}
BORDER, RADIUS, GAP, PAD = 8, 14, 32, 24


def framed(im):
    """The screen in a dark rounded frame, its corners smoothed."""
    w, h, k = im.width + 2 * BORDER, im.height + 2 * BORDER, 4
    mask = Image.new('L', (w * k, h * k)); ImageDraw.Draw(mask).rounded_rectangle((0, 0, w * k - 1, h * k - 1), RADIUS * k, fill=255)
    out = Image.new('RGBA', (w, h), (28, 28, 30, 255)); out.paste(im.convert('RGB'), (BORDER, BORDER)); out.putalpha(mask.resize((w, h), Image.LANCZOS))
    return out


def column(ims):
    """Landscape screens one above the other, as wide as a portrait one."""
    w = min(ims[0].size) + 2 * BORDER; ims = [framed(im) for im in ims]; ims = [im.resize((w, round(im.height * w / im.width)), Image.LANCZOS) for im in ims]
    out = Image.new('RGBA', (w, sum(im.height for im in ims) + GAP * (len(ims) - 1))); y = 0
    for im in ims: out.alpha_composite(im, (0, y)); y += im.height + GAP
    return out


def row(ims):
    """The framed screens side by side, a lower one centred on the row."""
    h = max(im.height for im in ims) + 2 * PAD
    out = Image.new('RGBA', (sum(im.width for im in ims) + GAP * (len(ims) - 1) + 2 * PAD, h)); x = PAD
    for im in ims: out.alpha_composite(im, (x, (h - im.height) // 2)); x += im.width + GAP
    return out


def draw(work, name):
    """One shot into SHOTS, in a worker."""
    return preview_manual.draw(work, str(SHOTS), name)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument('--build', help='dev artifact directory or latest'); g.add_argument('--tree', help='a built work tree')
    ap.add_argument('rows', nargs='*', metavar='ROW', help=', '.join(ROWS))
    a = ap.parse_args()
    if unknown := set(a.rows) - set(ROWS): ap.error(f'no such row: {", ".join(sorted(unknown))}')
    work = str(workflow.build_dir(a.build) / 'tree') if a.build else a.tree
    workflow.validate_tree(work, current=False)
    rows = {name: ROWS[name] for name in a.rows or ROWS}; names = [n for shots in rows.values() for s in shots for n in ([s] if isinstance(s, str) else s)]
    SHOTS.mkdir(parents=True, exist_ok=True); OUT.mkdir(parents=True, exist_ok=True)
    with ProcessPoolExecutor(min(8, os.cpu_count() or 1)) as ex:
        failed = [e for e in ex.map(draw, [work] * len(names), names) if e]
    if failed: raise SystemExit('\n'.join(failed))
    shot = lambda n: Image.open(SHOTS / f'{n}.png')
    for name, shots in rows.items():
        path = OUT / f'{name}.webp'; row([framed(shot(s)) if isinstance(s, str) else column([shot(n) for n in s]) for s in shots]).save(path, quality=88, method=6)
        print(f'{path.relative_to(build.ROOT)}: {path.stat().st_size // 1024} KB')


if __name__ == '__main__':
    main()
