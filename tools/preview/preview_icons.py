#!/usr/bin/env python3
"""The shared painters of the look previews: Side (a tree's images, strings and font), the status bars, the stock Home page and the sample covers.
Approximate (PIL, not AWTK). A library; the sheets are made by preview.py and the feature previews."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from PIL import Image, ImageDraw, ImageFont
import mod_icons as M
import awtk_strings
from stb_raster import StbFont

from awtk_ui import RAW
W, BAR = 320, 30
WHITE = (255, 255, 255)
ANN = ImageFont.load_default(13)

class Side:
    def __init__(self, tree, after, locale='en_US'):
        self.tree = tree; self.d = os.path.join(tree, RAW, 'images/xx'); self.after = after
        self.font = StbFont(os.path.join(tree, RAW, 'fonts/default.ttf'))
        self.strings = dict(awtk_strings.load(os.path.join(tree, RAW, 'strings', locale + '.bin')))   # the language shown (a strings table name)
    def shown(self, w):
        """The text of an asset widget as the app shows it: its tr_text key through the language's table (the key itself
        when the table lacks it, as locale_info_tr does), else its text."""
        k = w.get('tr_text')
        return self.strings.get(k, k) if k is not None else w.get('text')
    def title_face(self, text):
        """The face of a title (patch/lyrics.c ly_title_face): the lyrics face (Inter Bold) when every code point is in lyrics.ttf (its cmap; the payload's table also leaves out the combining marks and U+200B),
        else None (the default font)."""
        if not hasattr(self, 'lyric'): self.lyric = StbFont(os.path.join(self.tree, RAW, 'fonts/lyrics.ttf'))
        return self.lyric if all(self.lyric.glyph(c) for c in text) else None
    def clip(self, text, px, room, font=None):
        """An hscroll_label that is not scrolling: the text cut with an ellipsis where it passes its box (font: the label's face, default the UI font)."""
        font = font or self.font
        while font.width(text, px) > room and len(text) > 1: text = text[:-2] + '…' if text.endswith('…') else text[:-1] + '…'
        return text
    def img(self, n): return Image.open(os.path.join(M.PNG if n in M.PREVIEW_ONLY else self.d, n + '.png')).convert('RGBA')
    def text(self, im, x, y_mid, s, px, rgb=WHITE, anchor='l', font=None):
        font = font or self.font
        w = font.width(s, px)
        if anchor == 'm': x -= w // 2
        elif anchor == 'r': x -= w
        font.draw(im, int(x), int(y_mid - px / 2), s, px, rgb + (255,))
    def mark(self, im, name, x, y):
        """C / K marker for custom / kept-stock icons (after side only)."""
        if not self.after: return
        kind = KIND.get(name)
        if kind:
            ImageDraw.Draw(im).text((x, y), kind, fill=(90, 170, 255) if kind == 'C' else (255, 150, 40), font=ANN)

def kinds():
    k = {}
    for n, _, g in M.HOME + M.SETTINGS + M.LISTS:
        if g is None: k[n] = 'K'
        elif M.is_custom(g): k[n] = 'C'; k[n + '_down'] = 'C'
    k['m1plus'] = 'C'
    for n, g in M.PULLDOWN.items():
        if M.is_custom(g): k[n] = 'C'
    for n in M.status_art.images(): k[n] = 'C'      # the status bar: all drawn by tools/status_art.py
    return k
KIND = kinds()

def status_bar(s, im, y0=0, bg=(0, 0, 0), vol='50', pct='86%'):
    ImageDraw.Draw(im).rectangle((0, y0, W - 1, y0 + BAR - 1), fill=bg)
    x = 10
    for n in ('bar_play', 'bar_vol3'):
        ic = s.img(n); im.alpha_composite(ic, (x, y0 + (BAR - ic.height) // 2)); x += ic.width + 4
    s.text(im, x, y0 + BAR / 2, vol, 16); s.text(im, 160, y0 + BAR / 2, '12:59 PM', 18, anchor='m')
    im.alpha_composite(s.img('bar_btcon'), (173, y0 + 5)); im.alpha_composite(s.img('bar_wifi3'), (224, y0 + 7))
    s.text(im, 292, y0 + BAR / 2, pct, 16, anchor='r'); im.alpha_composite(s.img('bar_power'), (296, y0 + 8))

def asset_bar(s, bar, im, y0=0, vol='100', clock='12:59 PM', lo=False, eq=False, sleep=False, shuf=False):
    """A status bar drawn from its asset widgets (the system_bar window or the pull-down's view_sysbar): the left group
    stacked from its children_layout, the clock centred in its box, the right group right-aligned to its view's edge, the
    battery outline over its fill; the bar's own bg_color (black when it has none). Same images, fonts and offsets as the
    device draws, so two bars that differ in the asset differ here."""
    import re
    bg = (bar.get('style:normal:bg_color') or '#000000').lstrip('#')[:6]
    ImageDraw.Draw(im).rectangle((0, y0, W - 1, y0 + BAR - 1), fill=tuple(int(bg[i:i + 2], 16) for i in (0, 2, 4)))
    def group(view, right):
        m = re.search(r'x=(\d+)', view.get('children_layout') or ''); sp = int(re.search(r's=(\d+)', view.get('children_layout')).group(1))
        kids = [c for c in view.children if c.name not in ('img_synclink', 'pod_shot', 'pod_pct', 'pod_pct_dd', 'pod_sync', '' if shuf else 'pod_shuf', '' if sleep else 'pod_sleep', 'img_digital' if eq else 'pod_eq', 'pod_lo' if not lo else 'label_volume')]      # SyncLink is only drawn while connected; the Screenshot camera while it counts down, the Battery Percentage when it is on (preview.shot_bars), the sync icon while a build runs, the shuffle icon while Shuffle is on, the sleep icon while a Sleep Timer runs
        total = sum(c.w for c in kids) + sp * (len(kids) - 1)
        x = view.x + view.w - total if right else view.x + int(m.group(1)) if m else view.x
        for c in kids:
            if c.type == 'image':
                name = {'pod_lo': 'pod_bar_lo', 'pod_shuf': 'pod_bar_shuf', 'pod_sleep': 'pod_bar_sleep', 'img_playstate': 'bar_play', 'img_volume': 'bar_vol3', 'img_digital': 'bar_digital', 'img_btclass': 'bar_btcon', 'img_wifi': 'bar_wifi3'}[c.name]
                ic = s.img(name); im.alpha_composite(ic, (x + (c.w - ic.width) // 2 if c.get('draw_type') in ('icon', 'center') else x, y0 + (BAR - ic.height) // 2))
            elif c.name == 'pod_eq':   # the EQ mark (patch/lineout.c lo_eq): shown while the Equalizer is on, the digital-out glyph hidden
                s.text(im, x + c.w / 2, y0 + BAR / 2, c.get('text'), int(c.get('style:normal:font_size')), anchor='m')
            else:   # label_volume
                s.text(im, x, y0 + BAR / 2, vol, int(c.get('style:normal:font_size')))
            x += c.w + sp
    group(bar.find('view_bar_left'), False); group(bar.find('view_bar_right'), True)
    clk = bar.find('bar_dclock'); s.text(im, clk.x + clk.w / 2, y0 + BAR / 2, clock, int(clk.get('style:normal:font_size')), anchor='m')
    img = bar.find('img_battery'); im.alpha_composite(s.img('bar_power'), (img.x, y0 + img.y))
    pg = bar.find('pgbar_battery'); ImageDraw.Draw(im).rectangle((pg.x, y0 + pg.y, pg.x + pg.w * 86 // 100 - 1, y0 + pg.y + pg.h - 1), fill=WHITE)

def lineout_bars(s):
    """The Line Out pill (patch/lineout.c) as the device shows it, 3x: the real bar with Line Out off (the volume number) and on (the pill in label_volume's place; the digital-out glyph follows it), then the
    pull-down's own bar copy with Line Out on, on the pull-down's #141414 panel."""
    import awtk_ui
    sysbar = awtk_ui.parse(open(os.path.join(s.tree, RAW, 'ui', 'system_bar.bin'), 'rb').read())
    dd = awtk_ui.parse(open(os.path.join(s.tree, RAW, 'ui/dialog/dropdown_dialog.bin'), 'rb').read()).find('view_sysbar')
    rows = []
    for b, lo in ((sysbar, False), (sysbar, True), (dd, True)):
        one = Image.new('RGBA', (W, BAR), (0, 0, 0, 255)); asset_bar(s, b, one, lo=lo, vol='50'); rows.append(one)
    out = Image.new('RGB', (W, len(rows) * BAR + 6 * (len(rows) - 1)), (0x2A, 0x2A, 0x2A))
    for i, one in enumerate(rows): out.paste(one.convert('RGB'), (0, i * (BAR + 6)))
    return out.resize((out.width * 3, out.height * 3), Image.NEAREST)

def eq_bars(s):
    """The EQ mark (patch/lineout.c lo_eq), 3x: the real bar with the Equalizer off, on, and on with Line Out, then the pull-down's bar copy with it on."""
    import awtk_ui
    sysbar = awtk_ui.parse(open(os.path.join(s.tree, RAW, 'ui', 'system_bar.bin'), 'rb').read())
    dd = awtk_ui.parse(open(os.path.join(s.tree, RAW, 'ui/dialog/dropdown_dialog.bin'), 'rb').read()).find('view_sysbar')
    rows = []
    for b, lo, eq in ((sysbar, False, False), (sysbar, False, True), (sysbar, True, True), (dd, False, True)):
        one = Image.new('RGBA', (W, BAR), (0, 0, 0, 255)); asset_bar(s, b, one, lo=lo, eq=eq, vol='50'); rows.append(one)
    out = Image.new('RGB', (W, len(rows) * BAR + 6 * (len(rows) - 1)), (0x2A, 0x2A, 0x2A))
    for i, one in enumerate(rows): out.paste(one.convert('RGB'), (0, i * (BAR + 6)))
    return out.resize((out.width * 3, out.height * 3), Image.NEAREST)

def sleep_bars(s):
    """The Sleep Timer icon (patch/lineout.c lo_sleep), 3x: the real bar off, on, on with EQ and Line Out, then the pull-down's bar copy on."""
    import awtk_ui
    sysbar = awtk_ui.parse(open(os.path.join(s.tree, RAW, 'ui', 'system_bar.bin'), 'rb').read())
    dd = awtk_ui.parse(open(os.path.join(s.tree, RAW, 'ui/dialog/dropdown_dialog.bin'), 'rb').read()).find('view_sysbar')
    rows = []
    for b, lo, eq, sl in ((sysbar, False, False, False), (sysbar, False, False, True), (sysbar, True, True, True), (dd, False, False, True)):
        one = Image.new('RGBA', (W, BAR), (0, 0, 0, 255)); asset_bar(s, b, one, lo=lo, eq=eq, sleep=sl, vol='50'); rows.append(one)
    out = Image.new('RGB', (W, len(rows) * BAR + 6 * (len(rows) - 1)), (0x2A, 0x2A, 0x2A))
    for i, one in enumerate(rows): out.paste(one.convert('RGB'), (0, i * (BAR + 6)))
    return out.resize((out.width * 3, out.height * 3), Image.NEAREST)

def bars_compare(s):
    """The real status bar (system_bar.bin) over the pull-down's bar in the dropdown dialog, 1:1 on the pull-down's
    #141414 panel, then the difference from the real bar (x 16: all black when they match). Returns (image, they match)."""
    import awtk_ui
    from PIL import ImageChops
    sysbar = awtk_ui.parse(open(os.path.join(s.tree, RAW, 'ui', 'system_bar.bin'), 'rb').read())
    bars = [sysbar]
    dd = awtk_ui.parse(open(os.path.join(s.tree, RAW, 'ui/dialog/dropdown_dialog.bin'), 'rb').read())
    bars.append(dd.find('view_sysbar'))
    drawn = []
    for b in bars:
        one = Image.new('RGBA', (W, BAR), (0, 0, 0, 255)); asset_bar(s, b, one); drawn.append(one)
    diffs = [ImageChops.difference(drawn[0].convert('RGB'), o.convert('RGB')).point(lambda v: min(255, v * 16)) for o in drawn[1:]]
    out = Image.new('RGBA', (W, 3 * BAR + 2 * 6), (0x14, 0x14, 0x14, 255))
    for i, one in enumerate(drawn + [d.convert('RGBA') for d in diffs]): out.alpha_composite(one, (0, i * (BAR + 6)))
    return out, all(not d.getbbox() for d in diffs)

def home(s, page):
    """A Home page (English: ids 1..17, 6 per page). The sixth slot of page 3 is the M1+ Music icon patch/home.c adds
    (after side); the stock side shows the HiFi store there (zh_CN only), as the stock page does."""
    im = Image.new('RGBA', (W, 330), (0, 0, 0, 255)); status_bar(s, im)
    tiles = [t for t in M.HOME if t[0] != 'hifimusic'] + [('m1plus' if s.after else 'hifimusic', 'M1+ Music', None)]
    for i, (n, label, g) in enumerate(tiles[page * 6:(page + 1) * 6]):
        cx, cy = 60 + (i % 3) * 100, BAR + 24 + (i // 3) * 140
        if n == 'hifimusic': label = 'HiFi (zh_CN)'
        im.alpha_composite(s.img(n), (cx - 33, cy)); s.mark(im, n, cx - 33, cy)
        px = 18
        while s.font.width(label, px) > 98 and px > 12: px -= 1
        s.text(im, cx, cy + 86, label, px, anchor='m')
    return im

ALBUMS = [('Kind of Blue', 'Miles Davis', (70, 110, 190)), ('A Love Supreme', 'John Coltrane', (190, 140, 60)),
          ('Abbey Road', 'The Beatles', (90, 160, 110)), ('The Dark Side of the Moon', 'Pink Floyd', (60, 40, 110)),
          ('Rumours', 'Fleetwood Mac', (170, 90, 80)), ('Thriller', 'Michael Jackson', None),
          ('OK Computer', 'Radiohead', (110, 130, 150)), ('Blue', 'Joni Mitchell', (50, 90, 170)),
          ('Nevermind', 'Nirvana', (60, 150, 190)), ('Pet Sounds', 'The Beach Boys', (200, 170, 110)),
          ('日本語のアルバム名前', 'ユーミン', (150, 80, 140)), ('Low', 'David Bowie', (120, 120, 90))]

def sample_cover(rgb, size):
    """A stand-in cover: a diagonal gradient of rgb; None is the placeholder (no cache file)."""
    if rgb is None:   # the committed 254 px tile box-reduced, as cc_decode does on the device
        return Image.open(os.path.join(M.PNG, 'p_default.png')).convert('RGBA').resize((size, size), Image.BOX)
    im = Image.new('RGB', (size, size)); d = ImageDraw.Draw(im)
    for y in range(size):
        k = 0.55 + 0.45 * (1 - y / size)
        d.line((0, y, size, y), fill=tuple(int(v * k) for v in rgb))
    d.ellipse((size * 0.25, size * 0.25, size * 0.75, size * 0.75), outline=tuple(min(255, v + 70) for v in rgb), width=max(1, size // 30))
    return im.convert('RGBA')

def save_compact(im, path, colors=128):
    """A palette PNG (median cut, no dither): the previews are flat UI, and docs/ history keeps every regeneration."""
    im.convert('RGB').quantize(colors, Image.Quantize.MEDIANCUT).save(path, optimize=True)

def rounded(c, r, k=4):
    """Cover image c with r px rounded corners (drawn k times larger and reduced), as patch/grid.c rounds the Albums covers."""
    n = c.width
    mask = Image.new('L', (n * k, n * k), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, n * k - 1, n * k - 1), radius=r * k, fill=255)
    c = c.copy(); c.putalpha(mask.resize((n, n), Image.LANCZOS))
    return c
