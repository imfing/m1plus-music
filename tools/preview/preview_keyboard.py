#!/usr/bin/env python3
"""Drawing helpers for the AWTK pad that the stock-widget page previews still show (preview_search, preview_radio, preview_autoeq, preview_peqband):
a field with the pad under it, from the styles of tools/pod_ui.py and the key layouts of tools/pod_keyboard.py. Not pixel-exact AWTK.
"""
import os, sys
from PIL import Image, ImageDraw
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pod_keyboard as PK
import pod_ui
import preview_icons as PI

W, H, SS, BAR = 320, 480, 4, 30
GREY = (0x8E, 0x8E, 0x93); WHITE = (255, 255, 255)


def rgb(c): return PI.card_rgba(c)[:3]


def layer(paint):
    """Shapes drawn at SS x by paint(draw, k) (k scales coordinates), returned smoothed at 1 x."""
    big = Image.new('RGBA', (W * SS, H * SS), (0, 0, 0, 0))
    paint(ImageDraw.Draw(big), lambda *v: [int(round(x * SS)) for x in v])
    return big.resize((W, H), Image.LANCZOS)


def page_tree():
    """A window of a search field (kb_capsule, the fill and magnifier, under a transparent kb_field) and the pad."""
    root = pod_ui.Widget('window', 0, 0, 0, 0, [])
    cap = pod_ui.kb_view('kb_capsule', PK.FIELD_X, PK.FIELD_Y, PK.FIELD_W, PK.FIELD_H, PK.KB_BG, PK.FIELD_R)
    cap.children.append(pod_ui.Widget('image', PK.FIELD_MAG_X, (PK.FIELD_H - PK.FIELD_MAG) // 2, PK.FIELD_MAG, PK.FIELD_MAG, [('name', 'kb_mag'), ('image', 'qk_mag'), ('draw_type', 'center')]))
    field = pod_ui.text_field(PK.FIELD_X, PK.FIELD_Y, PK.FIELD_W, PK.FIELD_H, '#00000000', 0, PK.FIELD_TEXT_X, PK.FIELD_TEXT_W, PK.FIELD_PX, PK.KB_GREY, PK.KB_INK, PK.CARET_Y,
                              PK.FIELD_CLEAR_X, PK.FIELD_CLEAR_W, None, True)
    root.children += [cap, field] + pod_ui.keyboard_pad_widgets()
    return root


class Page:
    """The widgets by name with their screen position (the window starts under the 30 px status bar)."""
    def __init__(self, s):
        self.s = s
        self.root = page_tree()
        self.pad = self.root.find('kb_pad'); self.field = self.root.find('kb_field')
        self.fill = lambda n, st='normal': rgb(self.root.find(n).get(f'style:{st}:bg_color'))
    def px(self, n, key='font_size'): return int(self.root.find(n).get(f'style:normal:{key}'))


def keys_of(pg, page, lang=False, zh=False, go=None, fr=False, tag=None):
    """[(name, label, x, y, w, kind)] in window coordinates for a page: char keys k0.., then the function keys that show (lang: the language key; zh: the Chinese layer's letter page)."""
    lay = PK.layout(page, lang=lang, zh=zh, fr=fr)
    up = page == 'ABC'
    out = [(f'kb_k{i}', c, x, y + pg.pad.y, w, 'key') for i, (c, x, y, w) in enumerate(lay['keys'])]
    names = {'shift': ('kb_shifton' if up else 'kb_shift', 'on' if up else 'fn'), 'sym': ('kb_sym', 'fn'), 'del': ('kb_del', 'fn'), 'mode': ('kb_mode', 'fn'), 'lang': ('kb_lang', 'fn'), 'space': ('kb_space', 'key'), 'go': ('kb_go', 'fn')}
    label = {'sym': "'" if zh and page == 'abc' else '#+=' if page == '123' else '123', 'lang': tag or PK.LANG_TAGS[1 if zh else 0], 'mode': 'ABC' if page in ('123', '#+=') else '123', 'space': pg.s.shown(pg.root.find('kb_space')), 'go': go[0] if go else pg.s.shown(pg.root.find('kb_go'))}
    for role, (x, y, w) in lay['fn'].items():
        n, kind = names[role]
        out.append((n, label.get(role, ''), x, y + pg.pad.y, w, kind))
    return out


def keyboard(pg, im, page, held=None, lang=False, zh=False, go=None, fr=False, tag=None, acc=None, trackpad=False, caps=False):
    s = pg.s
    keys = keys_of(pg, page, lang, zh, go, fr, tag)
    top = BAR + pg.pad.y
    def paint(d, k):
        d.rectangle(k(0, top, W, H), fill=pg.fill('kb_pad') + (255,))
        for name, lab, x, y, w, kind in keys:
            node = pg.root.find(name)
            d.rounded_rectangle(k(x, BAR + y, x + w, BAR + y + PK.KB_KH), radius=int(node.get('style:normal:round_radius')) * SS, fill=pg.fill(name) + (255,))
    im.alpha_composite(layer(paint))
    for name, lab, x, y, w, kind in keys:
        node = pg.root.find(name)
        icon = 'qk_shiftlock' if caps and name == 'kb_shifton' else node.get('style:normal:icon')
        cy = BAR + y + PK.KB_KH / 2
        if icon:
            g = s.img(icon); im.alpha_composite(g, (int(x + (w - g.width) // 2), int(cy - g.height / 2)))
        elif lab and not (trackpad and name.startswith('kb_k')):   # (space held: the pad is a trackpad, the char keys are blank)
            px = int(node.get('style:normal:font_size'))
            ink = rgb(PK.KB_DIM if go and go[1] and name == 'kb_go' else node.get('style:normal:text_color'))   # (go = (label, dimmed): the password page's Join)
            s.text(im, x + w / 2, cy - (1 if len(lab) == 1 and lab.islower() else 0), lab, px, ink, 'm')
    if held and acc is not None:   # the long-press accent strip in place of the balloon: variants in slot order (reversed on a right-side key), the selected one on a darker pill
        name, lab, x, y, w, _ = next(kk for kk in keys if kk[1] == held and kk[0].startswith('kb_k'))
        v = PK.accents(held); n = len(v)
        ax, ay, aw, ah, rev = PK.acc_rect(x, w, y - pg.pad.y, n)
        bar, hl, a0 = pg.root.find('kb_acc'), pg.root.find('kb_acc_h'), pg.root.find('kb_a0')
        slot = n - 1 - acc if rev else acc
        def strip_paint(d, k):
            d.rounded_rectangle(k(ax, BAR + ay, ax + aw, BAR + ay + ah), radius=int(bar.get('style:normal:round_radius')) * SS, fill=rgb(bar.get('style:normal:bg_color')) + (255,))
            hx = ax + PK.ACC_PAD + slot * PK.ACC_CELL
            d.rounded_rectangle(k(hx, BAR + ay + PK.ACC_PAD, hx + PK.ACC_CELL, BAR + ay + ah - PK.ACC_PAD), radius=int(hl.get('style:normal:round_radius')) * SS, fill=rgb(hl.get('style:normal:bg_color')) + (255,))
        im.alpha_composite(layer(strip_paint))
        for i in range(n):
            s.text(im, ax + PK.ACC_PAD + i * PK.ACC_CELL + PK.ACC_CELL / 2, BAR + ay + ah / 2, v[n - 1 - i] if rev else v[i], int(a0.get('style:normal:font_size')), WHITE, 'm')
    elif held:   # the key pop-up: the stem over the key, the balloon above it with the letter large
        name, lab, x, y, w, _ = next(kk for kk in keys if kk[1] == held and kk[0].startswith('kb_k'))
        bx, by, sx, sy, sw, sh = PK.pop_rect(x, y - pg.pad.y, w, pg.pad.y)
        stem, pop, glyph = pg.root.find('kb_stem'), pg.root.find('kb_pop'), pg.root.find('kb_pop_l')
        def pops(d, k):
            d.rounded_rectangle(k(sx, BAR + sy, sx + sw, BAR + sy + sh), radius=int(stem.get('style:normal:round_radius')) * SS, fill=rgb(stem.get('style:normal:bg_color')) + (255,))
            d.rounded_rectangle(k(bx, BAR + by, bx + pop.w, BAR + by + pop.h), radius=int(pop.get('style:normal:round_radius')) * SS, fill=rgb(pop.get('style:normal:bg_color')) + (255,))
        im.alpha_composite(layer(pops))
        s.text(im, bx + pop.w / 2, BAR + by + pop.h / 2, lab, int(glyph.get('style:normal:font_size')), WHITE, 'm')


def shown_text(s, text, px):
    """The text, or its end after an ellipsis when it is wider than the room; and its width."""
    off, prefix = 0, ''
    while True:
        t = prefix + text[off:]
        w = s.font.width(t, px)
        if w <= PK.FIELD_TEXT_W or off >= len(text): return t, w
        off += 1; prefix = '…'


def screen(s, pg, text, page=None, hint='Shows, e.g. All-In', title='Search'):
    """Status bar, the navbar (Back chevron, title), the field and, when page is given, the pad."""
    im = Image.new('RGBA', (W, H), (0, 0, 0, 255))
    PI.status_bar(s, im)
    cap, mag, clear = pg.root.find('kb_capsule'), pg.root.find('kb_mag'), pg.root.find('kb_clear')
    fx, fy = pg.field.x, pg.field.y
    def paint(d, k):
        d.line(k(20, BAR + 17, 13, BAR + 25, 20, BAR + 33), fill=WHITE + (255,), width=int(2.5 * SS), joint='curve')   # the navbar's Back chevron (the glass disc is the real asset's)
        d.rounded_rectangle(k(cap.x, BAR + cap.y, cap.x + cap.w, BAR + cap.y + cap.h), radius=int(cap.get('style:normal:round_radius')) * SS, fill=pg.fill('kb_capsule') + (255,))
    im.alpha_composite(layer(paint))
    s.text(im, 36, BAR + 25, title, 22)
    im.alpha_composite(s.img(mag.get('image')), (cap.x + mag.x + (mag.w - 16) // 2, BAR + cap.y + mag.y))
    tx, ty = fx + PK.FIELD_TEXT_X, BAR + fy + PK.FIELD_H / 2
    px = pg.px('kb_text')
    if text:
        t, w = shown_text(s, text, px)
        s.text(im, tx, ty, t, px, rgb(pg.root.find('kb_text').get('style:normal:text_color')))
        c = s.img(clear.get('style:normal:icon')); im.alpha_composite(c, (fx + clear.x + (clear.w - c.width) // 2, int(ty - c.height / 2)))
        cx = tx + w + PK.CARET_GAP
    else:
        s.text(im, tx, ty, hint, px, rgb(pg.root.find('kb_hint').get('style:normal:text_color')))
        cx = tx
    if page:
        car = pg.root.find('kb_caret')
        ImageDraw.Draw(im).rectangle((cx, BAR + fy + car.y, cx + car.w - 1, BAR + fy + car.y + car.h - 1), fill=rgb(car.get('style:normal:bg_color')))
        keyboard(pg, im, page)
    return im
