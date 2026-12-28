#!/usr/bin/env python3
"""out/preview/listens/*.png: concept mocks from before the Listening Stats page (the built page is drawn by preview_settings.py: docs/modules/listens.md "Page"). Sample data; drawn with the built
tree's font and images and the shared text model, the colours tools/pod_roles.py's. Approximate (PIL, not AWTK); the variants here are not the shipped page.

Usage: uv run python -I tools/preview/preview_listens.py WORKDIR [OUTDIR]     (WORKDIR: a built release tree; default OUTDIR out/preview/listens)
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from PIL import Image, ImageDraw
import awtk_ui, build, preview_icons as PI, preview_dailymix as PD, pod_pages as P, pod_settings as ST
from pod_roles import INK_RGB, SURFACE_RGB, RAISED_RGB, LINE_RGB, SUB_RGB, CHEV_RGB, DIM_RGB

RAW, W, BAR, NAV = PI.RAW, 320, 30, 50
rgb = lambda c: c if isinstance(c, tuple) else tuple(int(c.lstrip('#')[i:i + 2], 16) for i in (0, 2, 4))
INK, SURF, RAISED, LINE, SUB, CHEV, DIM = (rgb(c) for c in (INK_RGB, SURFACE_RGB, RAISED_RGB, LINE_RGB, SUB_RGB, CHEV_RGB, DIM_RGB))
THUMB, BARC, TRACK = (0xD1, 0xD1, 0xD6), (0x8A, 0x8A, 0x8A), (0x3A, 0x3A, 0x3C)
CM, CW, CR = ST.CM, ST.CARD_W, ST.CARD_R

SONGS = [('Teardrop', 'Massive Attack', (60, 140, 150), 23, 126), ('Everything In Its Right Place', 'Radiohead', (190, 90, 120), 19, 79), ('Hyperballad', 'Björk', (70, 110, 190), 17, 92),
         ('Sour Times', 'Portishead', (150, 120, 70), 14, 59), ('Alone in Kyoto', 'Air', None, 12, 58), ('Windowlicker', 'Aphex Twin', (110, 90, 130), 11, 67),
         ('ルージュの伝言', 'ユーミン', (150, 80, 140), 9, 27), ('So What', 'Miles Davis', (70, 110, 190), 8, 74)]
ARTISTS = [('Radiohead', (110, 130, 150), 61, 262), ('Massive Attack', (60, 140, 150), 44, 231), ('Björk', (70, 110, 190), 38, 171), ('Portishead', (150, 120, 70), 29, 124), ('Miles Davis', (190, 140, 60), 21, 190)]
ALBUMS = [('Mezzanine', 'Massive Attack', (60, 140, 150), 41, 224), ('Kid A', 'Radiohead', (190, 90, 120), 37, 168), ('Post', 'Björk', (70, 110, 190), 30, 139), ('Dummy', 'Portishead', (150, 120, 70), 26, 109),
          ('Kind of Blue', 'Miles Davis', (70, 110, 190), 17, 151)]
DAYS = [42, 95, 20, 0, 61, 130, 185, 77, 48, 12, 66, 90, 150, 176, 30, 55, 71, 0, 18, 84, 122, 160, 64, 40, 88, 51, 97, 143, 110, 38]      # minutes a day, a 30-day month
WEEKD = DAYS[22:29]                                                                                                                      # Monday Nov 23 to Sunday Nov 29


def dur(m): return f'{m // 60} h {m % 60:02d} min' if m >= 60 else f'{m} min'


class Page:
    """A page body drawn top down: y is the next free line."""
    def __init__(self, s, h=1400, bg=(0, 0, 0)):
        self.s, self.im, self.y = s, Image.new('RGBA', (W, h), bg + (255,)), 0
        self.d = ImageDraw.Draw(self.im)

    def t(self, x, ymid, text, px, c=INK, a='l', bold=False, room=None):
        f = self.s.title_face(text) if bold else None
        if room: text = self.s.clip(text, px, room, f)
        self.s.text(self.im, x, ymid, text, px, c, a, f)
        return (f or self.s.font).width(text, px)

    def fill(self, box, c, r=0, alpha=255):
        """A rounded fill, drawn four times larger and reduced."""
        x0, y0, x1, y1 = box; w, h = x1 - x0, y1 - y0
        m = Image.new('L', (w * 4, h * 4), 0); ImageDraw.Draw(m).rounded_rectangle((0, 0, w * 4 - 1, h * 4 - 1), radius=r * 4, fill=alpha)
        tile = Image.new('RGBA', (w, h), c + (255,)); tile.putalpha(m.resize((w, h), Image.LANCZOS)); self.im.alpha_composite(tile, (x0, y0))

    def card(self, h): self.fill((CM, self.y, CM + CW, self.y + h), SURF, CR); y = self.y; self.y += h; return y
    def gap(self, n): self.y += n
    def caption(self, text, right=None):
        self.t(24, self.y + 25, text, 18, SUB)
        if right: self.t(296, self.y + 25, right, 15, SUB, 'r')
        self.y += 40

    def chevron(self, x, ymid, c=CHEV, left=False, n=6):
        k = -1 if left else 1
        self.d.line([(x - k * n // 2, ymid - n), (x + k * n // 2, ymid), (x - k * n // 2, ymid + n)], fill=c, width=2, joint='curve')

    def segmented(self, labels, sel, h=36):
        """The segmented control: the #1C1C1E track, the #D1D1D6 thumb 3 px inside with a black label."""
        y = self.y; self.fill((CM, y, CM + CW, y + h), SURF, h // 2)
        sw = CW // len(labels)
        for i, lab in enumerate(labels):
            x = CM + i * sw
            if i == sel: self.fill((x + 3, y + 3, x + sw - 3, y + h - 3), THUMB, (h - 6) // 2)
            elif i and i - 1 != sel: self.d.line((x, y + h // 4, x, y + h - h // 4), fill=TRACK)
            self.t(x + sw // 2, y + h / 2, lab, 16, (0, 0, 0) if i == sel else INK, 'm')
        self.y += h

    def stepper(self, text, last=True):
        y = self.y + 22
        self.chevron(28, y, CHEV, True); self.t(160, y, text, 20, INK, 'm'); self.chevron(292, y, TRACK if last else CHEV)
        self.y += 44

    def bars(self, vals, x0, y0, bw, pitch, hmax, hot=None, c=BARC, r=2):
        """Bars on a base line at y0 + hmax; `hot` (an index) is drawn in ink. A zero keeps a 2 px stub."""
        top = max(vals) or 1
        for i, v in enumerate(vals):
            h = max(2, round(hmax * v / top)); x = x0 + i * pitch
            self.fill((x, y0 + hmax - h, x + bw, y0 + hmax), INK if i == hot else (c if v else TRACK), min(r, h // 2))

    def cover(self, x, y, n, c, r=4, round_=False): self.im.alpha_composite(PI.rounded(PI.sample_cover(c, n), n // 2 if round_ else r), (x, y))

    def hero(self, mins, sub, delta):
        """The big total: bold numbers, small grey units."""
        y = self.y + 38; x = 24
        for num, unit in ((str(mins // 60), 'h'), (f'{mins % 60:02d}', 'min')):
            x += self.t(x, y, num, 46, INK, bold=True) + 5
            x += self.t(x, y + 10, unit, 20, SUB) + 10
        self.t(24, y + 42, sub, 16, SUB); self.t(24, y + 66, delta, 15, SUB)
        self.y += 124

    def ranked(self, y, items, n):
        """n ranked rows from y: the rank, the art (an artist's is round), the name, the time heard on the right."""
        for i, (name, sub, c, plays, mins, disc) in enumerate(items[:n]):
            ry = y + i * 60; v = dur(mins); room = 296 - self.s.font.width(v, 15) - 12 - 106
            self.t(32, ry + 30, str(i + 1), 18, SUB, 'm', bold=True)
            self.cover(50, ry + 8, 44, c, round_=disc)
            if sub: self.t(106, ry + 20, name, 19, INK, room=room); self.t(106, ry + 42, sub, 16, SUB, room=room)
            else: self.t(106, ry + 30, name, 19, INK, room=room)
            self.t(296, ry + 30, v, 15, SUB, 'r')
            self.d.line((106, ry + 59, CM + CW - 1, ry + 59), fill=LINE)
        self.t(24, y + n * 60 + 24, 'Show All', 19, INK); self.chevron(292, y + n * 60 + 24)

    def top_card(self, title, items, n=3):
        """A caption and a card of ranked rows ending in a Show All row."""
        if title: self.caption(title)
        self.ranked(self.card(n * 60 + 48), items, n)

    def rows_card(self, rows, chev=False):
        y = self.card(len(rows) * 52)
        for i, (k, v) in enumerate(rows):
            ry = y + i * 52
            self.t(24, ry + 26, k, 19, INK); self.t(278 if chev else 296, ry + 26, v, 16, SUB, 'r', room=(252 if chev else 270) - self.s.font.width(k, 19) - 16)
            if chev: self.chevron(292, ry + 26)
            if i < len(rows) - 1: self.d.line((24, ry + 51, CM + CW - 1, ry + 51), fill=LINE)


def frame(s, p, title, view=None, back='ah_nav_back'):
    """The status bar, the navbar with `title` and the body down to p.y (view: cut to one screen)."""
    h = max(BAR + NAV + p.y + 16, 480) if not view else 480
    out = Image.new('RGBA', (W, h), (0, 0, 0, 255))
    PI.status_bar(s, out, 0)
    out.alpha_composite(p.im.crop((0, 0, W, h - BAR - NAV)), (0, BAR + NAV))
    if title is not None:
        tpx = PI.title_px(s.tree); s.text(out, TITLE_X, BAR + NAV / 2, title, tpx, INK)
        for name, bx, bw in ((back, 7, 44), ('ah_nav_np', 260, 60)):
            g = s.img(name); out.alpha_composite(g, (bx + (bw - g.width) // 2, BAR + (NAV - g.height) // 2))
    return out.convert('RGB')


def tops(week):
    """The three rankings by time heard, as (name, sub line, colour, plays, minutes, round art); a week's are the month's scaled."""
    k = 0.24 if week else 1
    mk = lambda rows, disc: sorted(((r[0], None if disc else r[1], r[-3], max(1, round(r[-2] * k)), max(1, round(r[-1] * k)), disc) for r in rows), key=lambda r: -r[4])
    return mk(SONGS, False), mk(ARTISTS, True), mk(ALBUMS, False)


def overview(s, week=False, top='seg'):
    """The dashboard: Week | Month, the period stepper, the total, a chart of the period's days, then the top lists in one of the variants `top`."""
    p = Page(s); p.gap(6)
    p.segmented(['Week', 'Month'], 0 if week else 1); p.gap(4)
    p.stepper('Nov 23 – 29' if week else 'November 2026', last=False)
    if week:
        p.hero(sum(WEEKD), '96 plays · 41 songs · 17 artists', '1 h 20 min more than the week before')
        y = p.card(150); p.t(24, y + 22, 'Daily average', 15, SUB); p.t(296, y + 22, dur(sum(WEEKD) // 7), 15, INK, 'r')
        p.bars(WEEKD, 31, y + 42, 22, 38, 76, hot=WEEKD.index(max(WEEKD)), r=4)
        for i, lab in enumerate('MTWTFSS'): p.t(31 + i * 38 + 11, y + 134, lab, 13, SUB, 'm')
    else:
        p.hero(sum(DAYS), '412 plays · 96 songs · 31 artists', '6 h 10 min more than October')
        y = p.card(150); p.t(24, y + 22, 'Daily average', 15, SUB); p.t(296, y + 22, dur(sum(DAYS) // 30), 15, INK, 'r')
        p.bars(DAYS, 25, y + 42, 6, 9, 76, hot=DAYS.index(max(DAYS)))
        for dnum in (1, 8, 15, 22, 29): p.t(25 + (dnum - 1) * 9 + 3, y + 134, str(dnum), 13, SUB, 'm')
    songs, artists, albums = tops(week)
    kinds = (('Top Song', songs), ('Top Artist', artists), ('Top Album', albums))
    if top == 'stack':        # three cards, three rows each
        for (title, items) in kinds: p.top_card(title + 's', items)
    elif top == 'seg':        # one card, the kind chosen on a segmented control
        p.gap(16); p.segmented(['Songs', 'Artists', 'Albums'], 0); p.gap(8); p.top_card(None, songs, 5)
    elif top == 'songs':      # the songs as a list, the other two as link rows naming their first
        p.top_card('Top Songs', songs, 5); p.gap(12)
        p.rows_card([('Top Artists', artists[0][0]), ('Top Albums', albums[0][0])], chev=True)
    elif top == 'links':      # one row a kind: its first with the art, the ranking behind it
        p.caption('Most Played')
        y = p.card(3 * 64)
        for i, (title, items) in enumerate(kinds):
            ry = y + i * 64; name, sub, c, plays, mins, disc = items[0]
            p.cover(24, ry + 10, 44, c, round_=disc); p.t(80, ry + 21, title, 15, SUB); p.t(80, ry + 43, name, 19, INK, room=130)
            p.t(278, ry + 32, dur(mins), 15, SUB, 'r'); p.chevron(292, ry + 32)
            if i < 2: p.d.line((80, ry + 63, CM + CW - 1, ry + 63), fill=LINE)
    elif top == 'tiles':      # the three firsts side by side, each opening its ranking
        p.caption('Most Played')
        for i, (title, items) in enumerate(kinds):
            x = 14 + i * 100; name, sub, c, plays, mins, disc = items[0]
            p.cover(x, p.y, 92, c, r=6, round_=disc)
            p.t(x, p.y + 106, title, 13, SUB); p.t(x, p.y + 126, name, 17, INK, room=92); p.t(x, p.y + 146, dur(mins), 13, SUB)
        p.y += 160
    return frame(s, p, 'Listening Stats')


def toplist(s, sel=0):
    """Show All: a whole ranking by time heard. The time on the right, the plays under it."""
    p = Page(s); p.gap(6)
    p.segmented(['Songs', 'Artists', 'Albums'], sel); p.gap(2)
    p.caption('November 2026')
    for i, (title, artist, c, plays, mins, disc) in enumerate(tops(False)[0]):
        y = p.y
        p.t(20, y + 32, str(i + 1), 18, INK if i < 3 else SUB, 'm', bold=True)
        p.cover(36, y + 6, 52, c)
        p.t(100, y + 22, title, 21, INK, room=128); p.t(100, y + 45, artist, 18, SUB, room=128)
        p.t(308, y + 22, dur(mins), 16, INK, 'r'); p.t(308, y + 45, f'{plays} plays', 14, SUB, 'r')
        p.d.line((100, y + 63, 319, y + 63), fill=LINE)
        p.y += 64
    return frame(s, p, 'Top Songs', view=True)


def entries(s):
    """E: where the stats could be reached from, and where single numbers could surface."""
    p = Page(s)
    p.caption('Settings > Library')
    p.rows_card([('Listening Stats', '38 h this month')], chev=True)
    p.caption('Song Info')
    p.rows_card([('Plays', '23'), ('Last Played', 'Yesterday'), ('First Played', 'Mar 3, 2026')])
    return frame(s, p, 'Entry points', view=True)


def home(s, kind):
    """The bottom of Home (the end of the Recently Played shelf) with a This Week block under it. kind: 'card' (label and total left, bars right), 'row' (one menu-like row),
    'top' (the card with the week's top artist), 'strip' (a caption with the total and a bar strip with weekday letters)."""
    p = Page(s); mins = sum(WEEKD); hot = WEEKD.index(max(WEEKD))
    p.gap(8); p.t(16, p.y + 16, 'Recently Played', 22, INK, bold=True); p.gap(40)
    for i, (name, sub, c, *_) in enumerate(ALBUMS[:2]):
        x = 16 + i * 152; p.cover(x, p.y, 136, c, r=8); p.t(x, p.y + 152, name, 16, INK, room=136); p.t(x, p.y + 172, sub, 14, SUB, room=136)
    p.gap(200)
    if kind == 'card':
        y = p.card(72)
        p.t(24, y + 24, 'This Week', 15, SUB); p.t(24, y + 48, dur(mins), 22, INK, bold=True)
        p.bars(WEEKD, 178, y + 16, 8, 14, 40, hot); p.chevron(292, y + 36)
    elif kind == 'row':
        y = p.card(52)
        p.t(24, y + 26, 'This Week', 19, INK); p.bars(WEEKD, 128, y + 14, 5, 9, 24, hot)
        p.t(278, y + 26, dur(mins), 16, SUB, 'r'); p.chevron(292, y + 26)
    elif kind == 'top':
        y = p.card(72); name, c = ARTISTS[0][0], ARTISTS[0][1]
        p.cover(24, y + 14, 44, c, round_=True)
        p.t(80, y + 24, dur(mins), 19, INK, bold=True, room=110); p.t(80, y + 48, 'Mostly ' + name, 15, SUB, room=110)
        p.bars(WEEKD, 196, y + 18, 7, 12, 36, hot); p.chevron(292, y + 36)
    else:
        p.t(16, p.y + 16, 'This Week', 22, INK, bold=True); p.t(278, p.y + 16, dur(mins), 16, SUB, 'r'); p.chevron(292, p.y + 16); p.gap(40)
        y = p.card(84); p.bars(WEEKD, 36, y + 12, 22, 38, 44, hot, r=3)
        for i, d in enumerate('MTWTFSS'): p.t(36 + i * 38 + 11, y + 70, d, 13, SUB, 'm')
    p.gap(24)
    out = Image.new('RGBA', (W, BAR + p.y), (0, 0, 0, 255)); PI.status_bar(s, out, 0); out.alpha_composite(p.im.crop((0, 0, W, p.y)), (0, BAR))
    return out.convert('RGB')


def main():
    if len(sys.argv) < 2: sys.exit(__doc__)
    global TITLE_X
    out = sys.argv[2] if len(sys.argv) > 2 else os.path.join(build.ROOT, 'out', 'preview', 'listens')
    os.makedirs(out, exist_ok=True)
    s = PI.Side(sys.argv[1], True, 'en_US'); s.mark = lambda *a: None
    TITLE_X = awtk_ui.parse(open(os.path.join(s.tree, RAW, 'ui', P.BATTERY_PAGE.key + '.bin'), 'rb').read()).find('label_title').x
    shots = [('top-1-segmented', '1  One card, Songs | Artists | Albums', overview(s, True, 'seg')), ('top-2-songs-links', '2  Songs list + two link rows', overview(s, True, 'songs')),
             ('top-3-rows', '3  One row a kind', overview(s, True, 'links')), ('top-4-tiles', '4  Three tiles', overview(s, True, 'tiles')),
             ('before-stack', 'Before: three cards', overview(s, True, 'stack')), ('month', 'Month, variant 1', overview(s)), ('toplist', 'Show All: by time, no bar', toplist(s)), ('entries', 'Entry points', entries(s))]
    for name, cap, im in shots:
        im.save(os.path.join(out, name + '.png')); print('wrote', os.path.join(out, name + '.png'), im.size)
    PD.labelled([(cap, im) for _, cap, im in shots if _ != 'entries'][:4] + [(cap, im) for n, cap, im in shots if n in ('before-stack', 'toplist')], 6).save(os.path.join(out, 'sheet.png')); print('wrote', os.path.join(out, 'sheet.png'))
    homes = [('A  Card: total + bars', home(s, 'card')), ('B  One row', home(s, 'row')), ('C  Card with the top artist', home(s, 'top')), ('D  Section + bar strip', home(s, 'strip'))]
    PD.labelled(homes, 4).save(os.path.join(out, 'home-sheet.png')); print('wrote', os.path.join(out, 'home-sheet.png'))

if __name__ == '__main__':
    main()
