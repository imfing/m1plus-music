#!/usr/bin/env python3
"""Frames of the Equalizer page (docs/modules/peq.md): the built payload runs in the tests' emulator with the build's own fonts (preview_songinfo.py).

  preview_lvpeq.py WORKDIR OUT.png [SCENE ...]      WORKDIR: a tree built from these sources (work/check/release/work/mod-release)
"""
import os, sys
from concurrent.futures import ProcessPoolExecutor
from PIL import Image, ImageDraw
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.append(os.path.join(ROOT, 'test', 'pod'))   # (last: it has a datetime.py)
sys.path[:0] = [os.path.join(ROOT, 'tools'), os.path.join(ROOT, 'tools', 'preview')]
W, H, PAD, HEAD = 320, 450, 12, 20
HD600 = b'''# AutoEq: oratory1990/over-ear/Sennheiser%20HD%20600
Preamp: -6.4 dB
Filter 1: ON LSC Fc 105 Hz Gain 6.5 dB Q 0.70
Filter 2: ON PK Fc 143 Hz Gain -2.4 dB Q 0.50
Filter 3: ON PK Fc 1262 Hz Gain -1.5 dB Q 1.80
Filter 4: ON PK Fc 2354 Hz Gain -1.9 dB Q 2.50
Filter 5: ON PK Fc 3283 Hz Gain -2.8 dB Q 3.40
Filter 6: ON PK Fc 5400 Hz Gain 1.5 dB Q 4.30
Filter 7: ON PK Fc 6900 Hz Gain -3.6 dB Q 5.00
Filter 8: ON PK Fc 8600 Hz Gain 2.2 dB Q 2.00
Filter 9: ON HSC Fc 10000 Hz Gain -3.0 dB Q 0.70
'''
MINE = HD600.split(b'\n', 1)[1] + b'''Filter 10: ON PK Fc 60 Hz Gain 1 dB Q 1
Filter 11: ON PK Fc 420 Hz Gain -0.5 dB Q 1.2
Filter 12: ON PK Fc 780 Hz Gain 1 dB Q 0.9
'''
FILES = {'Sennheiser HD 600.txt': HD600, 'My HD 600.txt': MINE,
         'Moondrop Blessing 2.txt': b'# AutoEq: Rtings/in-ear/Moondrop%20Blessing%202\nFilter: ON PK Fc 100 Hz Gain 2 dB Q 1\n'}


def hold(m, x, y):
    m.point('down', x, y); m.tick(60); m.point('up', x, y); m.settle()


def curve(m, n):
    st = m.alloc(m.T.P.STATE_BODY)
    m.call(m.T.PSYMS['peq_state_load'], st, count=1 << 30); m.call(m.T.PSYMS['peq_set_curve'], st, n, count=1 << 30); m.call(m.T.PSYMS['peq_commit'], st, count=1 << 30)


def s_hub(m): curve(m, 2); m.open_hub()
def s_drag(m): m.select('Sennheiser HD 600.txt'); m.open_hub(); m.point('down', 160, 308); m.tick(2); m.point('move', 180, 308); m.tick(2); m.point('move', 192, 308); m.tick(60)
def s_off(m): curve(m, 2); m.u.mem_write(m.T.EQ_FLAG, b'\0'); m.open_hub()
def s_lib(m): curve(m, 2); m.open_hub(); m.tap_at(160, 156); m.settle()
def s_lib_end(m): s_lib(m); m.drag(420, 60, 8); m.settle(); m.drag(420, 60, 8); m.settle()
def s_hold(m): s_lib(m); m.call(m.T.PSYMS['lvc_scroll_to'], a0=0, count=1 << 30); m.settle(); hold(m, 120, 330)
def s_sliders(m): curve(m, 2); m.open_hub(); m.tap_at(160, 420); m.settle()
def s_fader(m): s_sliders(m); m.point('down', 65, 330); m.tick(2); m.point('move', 65, 310); m.tick(60)
def s_many(m): m.select('My HD 600.txt'); m.open_hub(); m.tap_at(160, 420); m.settle(); m.tap_at(191, 25); m.settle()
def s_bands(m): m.select('Sennheiser HD 600.txt'); m.open_hub(); m.tap_at(160, 420); m.settle(); m.tap_at(235, 220); m.settle()
def s_bands_end(m): s_bands(m); [(m.drag(420, 60, 8), m.settle()) for _ in range(3)]
def s_band(m): s_bands(m); m.tap_at(160, 330); m.settle()
def s_ask(m): s_band(m); m.point('down', 230, 337); m.tick(2); m.point('up', 230, 337); m.settle(); m.tap_at(30, 25); m.settle(); m.tap_at(30, 25); m.settle()
def s_preamp(m): s_bands_end(m); m.tap_at(160, 190); m.settle()
def s_new(m): s_lib(m); m.tap_item('New Preset')
def s_tone(m): m.select('Sennheiser HD 600.txt'); m.open_hub(); m.slide(308, 160, 179)
def s_heard(m): s_tone(m); m.tap_at(160, 226); m.settle()
def s_heard_fader(m): s_heard(m); m.point('down', 160, 330); m.tick(2); m.point('move', 160, 310); m.tick(60)
def s_plus(m): s_tone(m); m.point('down', 281, 308); m.tick(45)
def s_typed(m): s_tone(m); m.tap_at(260, 280); m.settle()


def s_autoeq(m):
    T = m.T
    m.fs[T.AE_INDEX], m.wall = T.AE_INDEX_DATA, T.AE_WALL; m.fs[T.AE_STAMP] = b'%d\n' % T.AE_WALL
    m.select('Sennheiser HD 600.txt'); m.open_hub(); m.tap_at(160, 156); m.settle(); m.tap_at(160, 86); m.settle()
    T.ae_type(m, 'hd 6'); m.settle()


SCENES = [('hub', 'Equalizer'), ('drag', 'dragging Bass'), ('off', 'switched off'), ('lib', 'Presets'), ('lib_end', 'Presets, the end'), ('hold', 'a preset held'), ('sliders', 'Edit Bands: Sliders'), ('fader', 'dragging a fader'),
          ('many', 'over ten bands'), ('bands', 'Edit Bands: Bands'), ('bands_end', 'Bands, the end'), ('band', 'a band'), ('ask', 'Back after an edit'), ('preamp', 'Preamp'), ('new', 'New Preset'), ('tone', 'Bass up'), ('heard', 'Bass up, the editor'), ('heard_fader', 'and a fader dragged'), ('plus', '+ held'), ('typed', 'Bass typed'), ('autoeq', 'Download from AutoEq')]


def shot(job):
    """One scene in a process of its own: (frame, view)."""
    work, name, light = job
    import harness, palette
    harness.init(work)
    from preview_songinfo import real_fonts
    from stb_raster import StbFont
    T = harness.sibling('lvpeq')
    more = {n[:-4]: Image.open(os.path.join(T.XX, n)).convert('RGBA') for n in os.listdir(T.XX) if n.startswith('pod_ic_') and n.endswith('.png')}   # the sheets' glyphs
    real_fonts(harness.Machine, [StbFont(os.path.join(work, 'rootfs/release/assets/default/raw/fonts', n + '.ttf')) for n in ('default', 'lyrics')])
    m = T.LVPEQ(presets=FILES); m.T = T
    if light: m.fs['/mnt/data/m1plus/appearance-background'] = b'2\n'; T.L.named(m)
    for k, im in more.items(): m.images.setdefault(k, (*im.size, im.tobytes()))
    if light:   # the emulator loads theme images as built; the device's image hook flips them first
        for k, (w, h, px) in m.images.items(): m.images[k] = (w, h, palette.render_image(k, Image.frombytes('RGBA', (w, h), px), 'light').tobytes())
    m.u.mem_write(T.EQ_FLAG, b'\1')
    globals()['s_' + name](m)
    return m.frame(), m.view()


def main():
    if len(sys.argv) < 3: raise SystemExit(__doc__)
    work, out = map(os.path.abspath, sys.argv[1:3])
    want = sys.argv[3:]
    jobs = [(work, n, light) for light in (False, True) for n, _ in SCENES if (n + ('@light' if light else '') in want if want else not light)]
    with ProcessPoolExecutor(max_workers=8) as ex: got = list(ex.map(shot, jobs))
    cols = min(5, len(jobs)); rows = -(-len(jobs) // cols)
    sheet = Image.new('RGB', (cols * (W + PAD) + PAD, rows * (H + HEAD + PAD) + PAD), (70, 70, 70)); d = ImageDraw.Draw(sheet)
    for i, ((_, n, _), (px, view)) in enumerate(zip(jobs, got)):
        x, y = PAD + i % cols * (W + PAD), PAD + i // cols * (H + HEAD + PAD)
        d.text((x, y), f'{dict(SCENES)[n]} (view {view})', fill=(230, 230, 230))
        sheet.paste(Image.frombytes('RGBA', (W, H), px).convert('RGB'), (x, y + HEAD))
    sheet.save(out); print('wrote', out, sheet.size)


if __name__ == '__main__': main()
