#!/usr/bin/env python3
"""Frames of Get Info (docs/modules/songinfo.md): the built payload runs in the tests' emulator, its glyphs from the build's own fonts (tools/stb_raster.py).

  preview_songinfo.py WORKDIR OUT.png      WORKDIR: a tree built from these sources (work/check/release/work/mod-release)
"""
import os, struct, sys
from PIL import Image
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.append(os.path.join(ROOT, 'test', 'pod'))   # (last: it has a datetime.py)
sys.path[:0] = [os.path.join(ROOT, 'tools')]
import harness, palette
from stb_raster import StbFont
from unicorn.mips_const import UC_MIPS_REG_A0, UC_MIPS_REG_A1, UC_MIPS_REG_A2, UC_MIPS_REG_A3, UC_MIPS_REG_PC, UC_MIPS_REG_RA, UC_MIPS_REG_V0

W, H, BOLD = 320, 450, 0x24400200
SAMPLES = [   # title, artist, album (B01 has a cover file), file name, light, scrolled to the end
    ('So What', 'Artist 98', 'B01', 'Miles Davis/Kind of Blue/01 So What.flac', False, False),
    ('Wish You Were Here (2011 Remastered Version)', 'Pink Floyd', 'Wish You Were Here', 'Pink Floyd/Wish You Were Here/05 Wish You Were Here.flac', False, False),
    ('Wish You Were Here (2011 Remastered Version)', 'Pink Floyd', 'Wish You Were Here', 'Pink Floyd/Wish You Were Here/05 Wish You Were Here.flac', False, True),
    ('Untitled', '', '', 'untitled.flac', True, False),
]


def real_fonts(machine, fonts):
    """font_get_glyph and font_get_vmetrics answered from the fonts, in place of the tests' blocks."""
    old = machine._hook

    def hook(self, u, address, size, data):
        name = self.handlers.get(address, '')
        a0, a1, a2, a3 = (u.reg_read(r) for r in (UC_MIPS_REG_A0, UC_MIPS_REG_A1, UC_MIPS_REG_A2, UC_MIPS_REG_A3))
        if name == 'font_manager_get_font' and self.read_cstr(a1) == 'lyrics': ret = BOLD
        elif name == 'font_get_vmetrics':
            f = fonts[a1 == BOLD]; u.mem_write(a0, struct.pack('<hhi', f.baseline(a2), int(f.desc * f.scale(a2)), 2)); ret = a0
        elif name == 'font_get_glyph':
            f = fonts[a0 == BOLD]; g = f.glyph(chr(a1)); ret = 0 if g else 0x10
            if g:
                x, y, w, h, rows = f.bitmap(g, a2)
                px = self.malloc(max(1, w * h)); u.mem_write(px, bytes(v for r in rows for v in r) or b'\0')
                u.mem_write(a3, struct.pack('<hhHHHBBI', x, y, w, h, f.step(g, a2) - 1, 0, 0, px))
        else: return old(self, u, address, size, data)
        u.reg_write(UC_MIPS_REG_V0, ret); u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))
    machine._hook = hook


def main():
    if len(sys.argv) != 3: raise SystemExit(__doc__)
    work, out = map(os.path.abspath, sys.argv[1:])
    harness.init(work)
    pages, facts = harness.sibling('lvextra_pages'), harness.sibling('songinfo')
    real_fonts(harness.Machine, [StbFont(os.path.join(work, 'rootfs/release/assets/default/raw/fonts', n + '.ttf')) for n in ('default', 'lyrics')])
    sheet = Image.new('RGB', (len(SAMPLES) * (W + 10) + 10, H + 20), (70, 70, 70))
    for i, (title, artist, album, name, light, end) in enumerate(SAMPLES):
        m = pages.LVEX(light=light); path = '/mnt/mmc/Music/' + name
        if light:   # the emulator loads theme images as built; the device's image hook flips them first
            for k, (w, h, px) in m.images.items(): m.images[k] = (w, h, palette.render_image(k, Image.frombytes('RGBA', (w, h), px), 'light').tobytes())
        m.fs[path], m.files[path] = facts.flac(total=44100 * 334), 36_400_000
        m.call(harness.PSYMS['lvsonginfo_open'], a0=m.record(path=path, title=title, artist=artist, album=album), count=pages.BIG); m.settle()
        if end: m.point('down', 160, 400); m.tick(2); m.point('move', 160, 80); m.tick(2); m.point('up', 160, 80); m.settle()
        sheet.paste(Image.frombytes('RGBA', (W, H), m.frame()).convert('RGB'), (10 + i * (W + 10), 10))
    sheet.save(out); print('wrote', out, sheet.size)


if __name__ == '__main__': main()
