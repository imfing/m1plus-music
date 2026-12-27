"""The lyrics hooks and shared LVGL helpers (patch/lyrics.c, patch/lyrtag.c, docs/modules/lyrics.md):
embedded lyrics (lt_read, ly_lrc_access), plain-text .lrc conversion (ly_lrc_open, ly_plain_lines),
pure math/timing/wrapping/sizing helpers (ly_spring, ly_delay, ly_opacity, ly_dot_op, ly_clock,
ly_latin, ly_lead, ly_split, ly_join, ly_metrics, ly_size, ly_size_set, ly_font), m1_text_utf8,
and the built assets & text-size setting."""
import math as _math
import os, struct
from harness import *   # noqa: F401,F403  (test/patch.py initialises the harness before loading a module)
import awtk_ui, mod_font, mod_nowplaying as mn

POOL, ANCHOR, LINE_H, GAP, VIEW_H, W = (O[k] for k in ('LY_POOL', 'LY_ANCHOR', 'LY_LINE_H', 'LY_GAP', 'LY_VIEW_H', 'LY_W'))
PITCH = LINE_H + GAP
FIT, ROW, SNAP, FRAME, SPRING, OFF_MAX = O['LY_FIT_W'], O['LY_ROW_W'], O['LY_SNAP_LINES'], O['LY_FRAME_MS'], O['LY_SPRING_MS'], O['LY_OFF_MAX']
MAXR, AMIN, AROOM, MARK = O['LY_LINES_MAX'], O['LY_ANCHOR_MIN'], O['LY_ANCHOR_ROOM'], '\u2026'
FADE, BROWSE = O['LY_FADE'], O['LY_BROWSE_OP']
DOT, DPITCH, DX, DPAD, DMIN, DMS, DDIM, DFADE, DBR, DBRMIN = (O[k] for k in ('LY_DOT', 'LY_DOT_PITCH', 'LY_DOT_X', 'LY_DOT_PAD', 'LY_DOT_MIN_S', 'LY_DOT_MS', 'LY_DOT_DIM', 'LY_DOT_FADE_MS', 'LY_DOT_BREATH_MS', 'LY_DOT_BREATH_MIN'))
OPACITY = (255, 115, 82, 61, 46)   # 1.0, 0.45, 0.32, 0.24, 0.18 by distance from the current line (4 and further: the last)
BOLD, CJKF = 'np_lyric_style', 'np_lyric_cjk_style'
BOLD_FILE = os.path.join(ROOT, 'assets', 'fonts', 'Inter-Bold-m1plus.ttf')
LYRSIZE = '/mnt/data/m1plus/nowplaying-lyrics-size'
SIZES = {0: (22, 25, 9, '_s'), 1: (26, 29, 10, '_m'), 2: (30, 34, 12, '')}
LRC_TMP = '/tmp/m1plus-plain.lrc'
EMB_TMP = '/tmp/m1plus-embedded.lrc'


def anchor(rows, lh=LINE_H, gap=GAP):
    """Where the top of an anchored line of `rows` rows sits: ANCHOR up to four rows; taller higher, capped at AMIN."""
    a = VIEW_H - AROOM - lh - (rows * lh + gap)
    return ANCHOR if a >= ANCHOR else max(a, AMIN)


def edge(y, rows):
    e = min(y + rows * LINE_H - LINE_H // 2, VIEW_H - (y + LINE_H // 2))
    return 0 if e <= 0 else 255 if e >= FADE else e * 255 // FADE


def bold_cps():
    """The code points the bold face may draw: the Inter Bold subset's cmap, less the combining marks and U+200B (patch/lyrics.c ly_bold)."""
    from fontTools.ttLib import TTFont
    return {c for c in TTFont(BOLD_FILE).getBestCmap() if not 0x2B0 <= c <= 0x36F and c != 0x200B}


BOLD_CPS = bold_cps()


def latin(text): return all(ord(c) in BOLD_CPS for c in text)
def face(text): return BOLD if latin(text) else CJKF


def break_rows(text, measure):
    """The model of ly_split and ly_join: the rows (strings) a line is broken into. The line measures at most FIT: one row. Else greedy at spaces, rows at most ROW wide,
    a word wider than a row by character, at most MAXR rows. The last of MAXR rows keeps room for MARK: what does not fit beside it is cut and MARK ends the row, unless the
    whole rest of the line fits the row without it."""
    if measure(text) <= FIT: return [text]
    sp, mk = measure(' '), measure(MARK)
    rows, cur, x, pos = [], None, 0, 0
    lim = lambda: ROW - mk if len(rows) == MAXR - 1 else ROW
    for wd in text.split(' '):
        tw = measure(wd) if wd else 0
        if cur is not None and x + sp + tw > lim():
            if len(rows) == MAXR - 1:
                rest = text[pos:]
                return rows + [cur + ' ' + rest if x + sp + measure(rest) <= ROW else cur + MARK]
            rows.append(cur); cur, x = None, 0
        if cur is not None: x += sp
        if x + tw <= lim():
            cur = wd if cur is None else cur + ' ' + wd; x += tw
        else:
            cur = ''
            for j, ch in enumerate(wd):
                cw = measure(ch)
                if x and x + cw > lim():
                    if len(rows) == MAXR - 1:
                        rest = text[pos + j:]
                        return rows + [cur + rest if x + measure(rest) <= ROW else cur + MARK]
                    rows.append(cur); cur, x = '', 0
                cur += ch; x += cw
        pos += len(wd) + 1
    rows.append(cur)
    return rows


def rows_of(text, measure): return len(break_rows(text, measure))


def _zeta_table():
    z, wn = 0.72, 12.0
    wd = wn * _math.sqrt(1 - z * z)
    return [round(1024 * _math.exp(-z * wn * t) * (_math.cos(wd * t) + z / _math.sqrt(1 - z * z) * _math.sin(wd * t))) for t in (i * 0.01 for i in range(65))]


TAB = _zeta_table()   # the spring: 1024 x g(t) every 10 ms, zeta 0.72, wn 12 /s


def cdiv(a, b):
    """C integer division: toward zero."""
    q = abs(a) // abs(b)
    return q if (a >= 0) == (b > 0) else -q


def spring(o0, elapsed):
    """The model of ly_spring: the offset of a line whose spring began at o0, `elapsed` ms ago."""
    if elapsed <= 0: return o0
    if elapsed >= SPRING: return 0
    idx, fr = elapsed // 10, elapsed % 10
    g = TAB[idx] + cdiv((TAB[idx + 1] - TAB[idx]) * fr, 10)
    v = cdiv(o0 * g, 1024)
    cap = O['LY_OVERSHOOT_MAX']
    if o0 > 0 and v < -cap: v = -cap
    if o0 < 0 and v > cap: v = cap
    return v


def delay(i, c):
    """The model of ly_delay: 0 for lines above the one before the target c, then 50 ms and each step 20/21 of the one before."""
    r, d, s = min(i - (c - 1), POOL), 0, O['LY_DELAY_MS']
    while r > 0:
        d += s; s = s * 20 // 21; r -= 1
    return d


def dot_op(k, el, ln):
    """The model of ly_dot_op: dim to full as the k-th third of the gap passes, times the breath (triangle from el), times the fade out of the last DFADE ms."""
    if ln <= 0: return 0
    el = max(el, 0)
    fl = max(ln - DFADE, 1)
    f = min(max(el * 3 - k * fl, 0), fl)
    op = DDIM + (255 - DDIM) * f // fl
    tri = el % DBR
    if tri > DBR // 2: tri = DBR - tri
    op = op * (255 - (255 - DBRMIN) * tri // (DBR // 2)) // 255
    left = ln - el
    if left < DFADE: op = 0 if left <= 0 else op * left // DFADE
    return op


class Clock:
    """The model of ly_clock: the player's position in ms from whole seconds and the monotonic clock."""
    def __init__(self): self.ok, self.pos, self.pl, self.t, self.est, self.sure = False, 0, False, 0, 0, False

    def update(self, pos, now, playing):
        dt = now - self.t; self.t = now
        if not self.ok or pos < self.pos or pos > self.pos + 1: self.est, self.sure = pos * 1000 + 500, False
        else:
            was = self.est
            if playing and self.pl and dt > 0: self.est += dt
            if playing and not self.pl: self.sure = False
            if pos == self.pos + 1:
                if not self.sure or self.est < pos * 1000:
                    self.est, self.sure = max(pos * 1000, was), playing
                else:
                    self.sure = playing and self.est <= pos * 1000 + O['LY_LATE_MS']
            lim = pos * 1000 + 999 + (O['LY_LATE_MS'] if self.sure else 0)
            if self.est > lim: self.est = max(lim, was)
        self.ok, self.pos, self.pl = True, pos, playing


class PlainMachine(Machine):
    """Machine whose fwrite keeps written bytes per open file and mocks mclGetLyricSize + optional callbacks."""

    def __init__(self):
        super().__init__()
        self.handlers[pod.FUNCTIONS['mclGetLyricSize'][2]] = 'mclGetLyricSize'
        self.written = {}
        self.lyric_n = 0
        self.time_fn = None

    def _hook(self, u, address, size, _):
        name = self.handlers.get(address, '')
        if name == 'fwrite':
            a0, a1, a2 = (u.reg_read(r) for r in (UC_MIPS_REG_A0, UC_MIPS_REG_A1, UC_MIPS_REG_A2))
            self.written[self.fh[1]] = self.written.get(self.fh[1], b'') + bytes(u.mem_read(a0, a1 * a2)) if a1 * a2 else self.written.get(self.fh[1], b'')
            self.calls.append(('fwrite', self.fh[1]))
            u.reg_write(UC_MIPS_REG_V0, a2); u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))
            return
        if name == 'mclGetLyricSize':
            u.reg_write(UC_MIPS_REG_V0, self.lyric_n & 0xffffffff); u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))
            return
        if name == 'ly_time_cb':
            i = u.reg_read(UC_MIPS_REG_A0)
            u.reg_write(UC_MIPS_REG_V0, self.time_fn(i) & 0xffffffff); u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))
            return
        return super()._hook(u, address, size, _)

    def lrc_open(self, path, data=None):
        """The reader's fopen of path ("r"), the file's bytes data (None: no such file); the FILE (0 for none)."""
        self.written.pop(LRC_TMP, None)
        if data is not None: self.fs[path] = data
        f = self.call(PSYMS['ly_lrc_open'], a0=self.cstr(path), a1=self.cstr('r'), count=20000000)
        self.lyric_n = self.plain_n()
        return f

    def plain_n(self): return struct.unpack('<H', bytes(self.u.mem_read(PSYMS['ly_plain_n'], 2)))[0]
    def opens(self): return [(c[1], c[2]) for c in self.calls if c[0] == 'fopen']


def plain_copy(data):
    """The model of ly_lrc_copy: the timed copy's lines of a file with no time tag."""
    import re
    if data.startswith(b'\xef\xbb\xbf'): data = data[3:]
    out, blank = [], False
    for ln in re.split(rb'\r\n|\r|\n', data):
        ln = ln.rstrip(b' \t')
        if len(ln) > 1000:
            n = 1000
            while n > 0 and ln[n] & 0xc0 == 0x80: n -= 1
            ln = ln[:n]
        if not ln.strip(b' \t'):
            blank = bool(out); continue
        if blank: out.append(b'')
        blank = False
        out.append(ln.replace(b'[', b'(').replace(b']', b')'))
    return b''.join(b'[%02d:%02d.00]' % (k // 60, k % 60) + t + b'\n' for k, t in enumerate(out))


def asset_tests(ctx):
    expect = ctx.expect
    raw = os.path.join(WORK, 'rootfs', 'release/assets/default/raw')
    stock = open(os.path.join(paths.find_stock() or os.path.join(os.path.dirname(WORK), 'stock'), 'rootfs', pod.DEMO), 'rb').read()
    built = built_demo_bytes()
    word = lambda b, a: struct.unpack_from('<I', b, pod.fileoff(b, a))[0]
    ui = awtk_ui.parse(open(os.path.join(raw, 'ui', 'playing_page.bin'), 'rb').read())
    f = ui.find
    expect(f('np_lyrics') is None and all(f(n) is not None for n in ('view_lrc', 'scroll_lrc', 'label_lyricmsg')),
           'playing_page.bin stays stock (no legacy AWTK np_lyrics overlay; all stock widgets present)')
    expect(W == mn.W - 2 * mn.M and VIEW_H == mn.LYR_H and mn.LYR_Y + ANCHOR == 146, f'the payload constants are the asset\'s: {W} px wide, {VIEW_H} high, anchor {ANCHOR}')
    expect(LINE_H == O['LY_FONT'] + mn.LYR_SPACER and 1.1 <= LINE_H / O['LY_FONT'] <= 1.15,
           f'tight leading: {O["LY_FONT"]} + {mn.LYR_SPACER} = {LINE_H} px')
    expect(GAP == 12 and PITCH == LINE_H + GAP, f'{GAP} px between lines (pitch {PITCH})')
    import io
    from fontTools.ttLib import TTFont
    lyr = open(os.path.join(raw, 'fonts', 'lyrics.ttf'), 'rb').read()
    dflt = open(os.path.join(raw, 'fonts', 'default.ttf'), 'rb').read()
    a, b = TTFont(io.BytesIO(lyr)), TTFont(io.BytesIO(dflt))
    vm = lambda f: (f['head'].unitsPerEm, f['hhea'].ascent, f['hhea'].descent, f['hhea'].lineGap)
    expect(vm(a) == vm(b) and vm(a)[0] == 256, f'lyrics.ttf has default.ttf\'s vertical metrics {vm(a)}')
    expect(set(a.getBestCmap()) >= BOLD_CPS and all(a['hmtx'][a.getBestCmap()[c]][0] > 0 or 0x483 <= c <= 0x489 for c in BOLD_CPS),
           f'it has every code point the payload sends to it ({len(BOLD_CPS)}) with an advance')
    expect(lyr == mod_font.lyric_face(open(BOLD_FILE, 'rb').read(), dflt, mod_font.LYRIC_TRACKING) and mod_font.LYRIC_TRACKING == 16,
           'and is the committed Inter Bold subset tracked 16 units')
    expect(len(lyr) < 200000 and a['name'].getDebugName(1) == 'Inter', f'{len(lyr)} bytes, Inter name table')
    from awtk_text import Ttf, StbText
    fonts = {BOLD: Ttf(os.path.join(raw, 'fonts', 'lyrics.ttf')), CJKF: Ttf(os.path.join(raw, 'fonts', 'default.ttf'))}
    meas = lambda t: StbText(fonts[face(t)], O['LY_FONT']).layout(t)[1]
    expect(ANCHOR + 3 * LINE_H + GAP + LINE_H <= VIEW_H - 8 and AROOM == 8, f'three-row current line and next row end at {ANCHOR + 3 * LINE_H + GAP + LINE_H} <= {VIEW_H - 8}')
    expect([anchor(r) for r in (1, 2, 3, 4, 5, 6)] == [118, 118, 118, 118, 84, 50] and MAXR == 6 and AMIN == 20, f'anchors by rows: {[anchor(r) for r in range(1, MAXR + 1)]}')
    expect(all(anchor(r) + r * LINE_H + GAP + LINE_H <= VIEW_H - AROOM for r in (4, 5)) and AMIN + MAXR * LINE_H <= VIEW_H - AROOM and edge(AMIN, MAXR) == 255,
           f'four and five rows keep the next line\'s row {AROOM} px inside the view; {MAXR} rows fit inside')
    samples = {'Latin, one row': ('Be what you want', 1), 'Latin, 263 px': ('Be what you want to be', 2), 'Latin, 61 characters': ('I got a feeling that tonight is going to be the night that I', 3),
               'Chinese, 26 characters': ('我想要有一天能够和你一起走遍这个世界上所有美丽的地方看遍所', 4),
               'Japanese, 26 characters': ('あなたと一緒に歩いた道を今でも覚えているよ夢のように', 3), 'Latin with one CJK character': ('Hello 你好 there', 1)}
    for name, (s, want) in samples.items():
        rows = rows_of(s, meas)
        expect(rows == want and (want == 1) == (meas(s) <= FIT), f'{name} ({face(s)}) at {O["LY_FONT"]} px: {meas(s)} px = {rows} rows (cap {MAXR})')
    grid = [(r, g, b) for r in range(0, 256, 51) for g in range(0, 256, 51) for b in range(0, 256, 51)] + [(255, 255, 255)]
    col = lambda s: tuple(int(s[k:k + 2], 16) for k in (1, 3, 5))
    white = col(mn.LYR_WHITE)
    worst = {k: 99 for k in range(5)}
    for c in grid:
        t = mn.tone(*c)
        for y in range(mn.LYR_Y + 16, mn.LYR_Y + mn.LYR_H, 4):
            keep, sk = 255 - mn.tint_alpha(y), 255 - mn.lscrim_alpha(y - mn.LSCRIM[1])
            bg = tuple(v * keep // 255 * sk // 255 for v in t)
            for k in worst:
                mix = tuple((f * OPACITY[k] + b * (255 - OPACITY[k])) // 255 for f, b in zip(white, bg))
                worst[k] = min(worst[k], contrast(mix, bg))
    FLOOR = (4.5, 2.3, 1.8, 1.55, 1.4)
    expect(all(worst[k] >= FLOOR[k] for k in worst) and white == (255, 255, 255),
           'contrast under the scrim over every tone: ' + ', '.join(f'{worst[k]:.2f}:1' for k in worst))
    sc = mn.scrim_image(True)
    SW, SH = mn.LSCRIM[2:]
    al = [sc.getpixel((7, y))[3] for y in range(SH)]
    expect(sc.size == (SW, SH) and {sc.getpixel((x, y))[:3] for x in (0, 160, 319) for y in (0, 100, SH - 1)} == {(0, 0, 0)} and al == [mn.lscrim_alpha(y) for y in range(SH)],
           'lyrics scrim model: black, alpha rows as lscrim_alpha')
    dt = mn.dot_image()
    da = [[dt.getpixel((x, y))[3] for x in range(DOT)] for y in range(DOT)]
    expect(dt.size == (DOT, DOT) == (mn.DOT, mn.DOT) and {dt.getpixel((x, y))[:3] for x in range(DOT) for y in range(DOT) if da[y][x]} == {(255, 255, 255)} and da[0][0] == 0 and da[DOT // 2][DOT // 2] == 255
           and all(da[y][x] == da[x][y] == da[y][DOT - 1 - x] == da[DOT - 1 - y][x] for x in range(DOT) for y in range(DOT)),
           f'interlude dot model: a {DOT} px white disc, anti-aliased, symmetric')
    expect(all(word(stock, a) == w for a, w, _ in pod.LYRICS_PINS) and all(word(built, a) == w for a, w, _ in pod.LYRICS_PINS), 'the stock words patch/lyrics.c relies on are pinned and untouched')
    expect(pod.FUNCTIONS['get_playtime'][2] == 0x4e0b50, 'get_playtime is the stock position call')
    expect(not any(a for a in (MANIFEST.get('hook_lyrics'),)), 'no new hook: the manifest has none for the lyrics')


def follow_tests(ctx):
    """Pure motion & opacity helpers: ly_spring, ly_tab, ly_delay, ly_opacity."""
    expect = ctx.expect
    mm = Machine()
    cs = lambda v, t: struct.unpack('<i', struct.pack('<I', mm.call(PSYMS['ly_spring'], a0=v & 0xffffffff, a1=t & 0xffffffff, count=50000)))[0]
    pts = [(100, 0), (100, 10), (100, 55), (100, 380), (100, 639), (100, 640), (100, 900), (-100, 380), (-100, 55), (48, 123), (116, 380), (300, 380), (-300, 380), (500, -20), (0, 100)]
    got = [cs(v, t) for v, t in pts]
    expect(got == [spring(v, t) for v, t in pts], f'ly_spring equals the model (damped spring table, linear between entries, cut at the cap) ({got})')
    expect(got[0] == 100 and got[5] == got[6] == 0 and got[3] < 0 and -4 <= got[3] and got[11] == -O['LY_OVERSHOOT_MAX'] and got[12] == O['LY_OVERSHOOT_MAX'] and got[13] == 500,
           f'it starts at the offset, overshoots a few percent, is cut at {O["LY_OVERSHOOT_MAX"]} px, ends at 0, and a line not yet started keeps all of it')
    expect(min(TAB) == -39 and TAB[0] == 1024 and TAB[-1] == -1 and max(TAB[30:]) < 0 and 100 * min(TAB) // 1024 == -4, 'the table: peak overshoot 3.8 %, settled to -0.1 % at 640 ms')
    tab = [struct.unpack('<h', mm.u.mem_read(PSYMS['ly_tab'] + 2 * k, 2))[0] for k in range(65)]
    expect(tab == TAB, 'the payload\'s table is the one the model computes from the formula')
    dpts = ((0, 1), (1, 1), (2, 1), (3, 1), (4, 1), (9, 1), (0, 5), (4, 5), (5, 5), (6, 5), (7, 5), (30, 5))
    got = [mm.call(PSYMS['ly_delay'], a0=i & 0xffffffff, a1=c & 0xffffffff, count=50000) for i, c in dpts]
    expect(got == [delay(i, c) for i, c in dpts] and got[:5] == [0, 50, 97, 141, 182] and got[6] == 0 and got[7] == 0 and got[8] == 50,
           f'ly_delay: lines above the one before the target start at once, then 50 ms and each step 20/21 ({got})')
    got = [mm.call(PSYMS['ly_opacity'], a0=d & 0xffffffff, count=50000) for d in (0, 1, 2, 3, 4, 40, -1, -2, -3, -9)]
    expect(got == [255, 115, 82, 61, 46, 46, 115, 82, 61, 46] and got[:5] == list(OPACITY), f'ly_opacity by distance: 1.0, 0.45, 0.32, 0.24, 0.18 ({got})')


def dots_tests(ctx):
    """Intro dots opacity (ly_dot_op) and interpolated playback clock (ly_clock)."""
    expect = ctx.expect
    mm = Machine()
    pts = [(k, el, ln) for ln in (4000, 10000, 24000, 90000) for k in range(3) for el in (-5, 0, 1, 700, 1200, 2400, 3333, 4000, ln // 2, ln - 600, ln - 500, ln - 499, ln - 250, ln - 1, ln, ln + 10)]
    got = [mm.call(PSYMS['ly_dot_op'], a0=k, a1=el & 0xffffffff, a2=ln, count=50000) for k, el, ln in pts]
    expect(got == [dot_op(k, el, ln) for k, el, ln in pts] and mm.call(PSYMS['ly_dot_op'], a0=0, a1=5, a2=0, count=50000) == 0, f'ly_dot_op equals the model on {len(pts)} points (dim to full by thirds, breath, fade out)')
    ln = 24000
    peaks = [[dot_op(k, el, ln) for el in range(0, ln - DFADE, DBR)] for k in range(3)]
    expect(peaks[0][0] == peaks[1][0] == peaks[2][0] == DDIM == 64 and all(a <= b for p in peaks for a, b in zip(p, p[1:])) and peaks[0][4] == 255 and peaks[1][8] == 255
           and peaks[2][-1] >= 200 and peaks[0][2] > peaks[1][2] >= peaks[2][2] == DDIM and dot_op(2, 23400, ln) > dot_op(2, 20000, ln) > peaks[2][3],
           f'every dot starts at {DDIM}, fills to 255 in its own third of the gap, in order')
    brs = [dot_op(0, el, ln) for el in range(15000, 15000 + DBR, 50)]
    expect(max(brs) == 255 and min(brs) == 255 * DBRMIN // 255 and DBRMIN / 255 >= 0.6 and (15000 + brs.index(min(brs)) * 50) % DBR in range(DBR // 2 - 100, DBR // 2 + 100)
           and all(abs(a - b) <= 8 for a, b in zip(brs, brs[1:])), f'the breath: {min(brs)}..255 over {DBR} ms')
    fd = [dot_op(0, 9500 + d, 10000) for d in range(0, 500, 50)]
    expect(fd[0] > fd[-1] >= 0 and all(a >= b for a, b in zip(fd, fd[1:])) and dot_op(0, 10000, 10000) == 0 and dot_op(2, 9999, 10000) <= 1, f'fades out over the last {DFADE} ms ({fd})')
    expect(DOT == 10 and DPAD == LINE_H + GAP and DMIN == 4 and 50 <= DMS <= 100 and DDIM == 64 and DFADE == 500 and 1500 <= DBR <= 4000 and DX + 2 * DPITCH + DOT <= W and DPITCH > DOT,
           f'{DOT} px dots, {DPITCH} px apart, {DPAD} px lower while showing, min {DMIN} s, {DMS} ms timer')
    # ly_clock: matches Clock model across init, steady play, 999 ms cap, +1 s step, pause/resume, forward/backward seeks, zero/negative dt
    clk = mm.alloc(24); mm.u.mem_write(clk, bytes(24))
    mdl = Clock()
    steps = [
        (0, 5000, 1),    # first call -> 500
        (0, 5080, 1),    # playing +80 -> 580
        (0, 5600, 1),    # playing +520 -> 999 (capped at pos*1000+999)
        (0, 5700, 1),    # still capped at 999
        (1, 5800, 1),    # pos == old + 1 -> 1000
        (1, 5880, 1),    # playing +80 -> 1080
        (1, 5960, 0),    # paused -> stays 1080
        (1, 6500, 0),    # still paused -> stays 1080
        (1, 6600, 1),    # resume (prev playing was 0) -> stays 1080
        (1, 6680, 1),    # playing again +80 -> 1160
        (1, 6680, 1),    # dt == 0 -> stays 1160
        (5, 6760, 1),    # jump forward > 1 s -> 5500
        (3, 6840, 1),    # seek backward -> 3500
    ]
    c_ests, m_ests = [], []
    for pos, now, pl in steps:
        mm.call(PSYMS['ly_clock'], a0=clk, a1=pos & 0xffffffff, a2=now & 0xffffffff, a3=pl, count=50000)
        mdl.update(pos, now, bool(pl))
        ok, cpos, cpl, est, ct, sure = struct.unpack('<iiiiIi', bytes(mm.u.mem_read(clk, 24)))
        c_ests.append((ok, cpos, cpl, est, ct, sure))
        m_ests.append((1, mdl.pos, int(mdl.pl), mdl.est, mdl.t, int(mdl.sure)))
    expect(c_ests == m_ests, f'ly_clock equals the Clock model across all transitions ({c_ests[:4]} vs {m_ests[:4]})')
    # the player as demo sees it, a look every 210 ms: the clock is never ahead, and soon within a tick or two of it, never stepping back
    def run(first, start, ms, was=None):
        off = []
        for t in range(0, ms, 20):
            true = start + t; seen = (true - (t + first) % 210) // 1000
            mm.call(PSYMS['ly_clock'], a0=clk, a1=max(seen, 0), a2=100000 + t, a3=1, count=50000)
            off.append(struct.unpack('<i', bytes(mm.u.mem_read(clk + 12, 4)))[0] - true)
        return off
    for first in (0, 50, 130, 200):
        mm.u.mem_write(clk, bytes(24)); off = run(first, 7000, 12000)
        late = off[6000 // 20:]
        expect(max(off[1300 // 20:]) <= 0 and min(late) >= -60 and all(b >= a for a, b in zip(off[1300 // 20:], off[1300 // 20 + 1:])), f'the clock settles on the player\'s position, first look {first} ms late ({min(late)}..{max(late)} ms)')
    # a seek: from the second itself
    mm.call(PSYMS['ly_clock_at'], a0=clk, a1=40, a2=5000, count=50000); mm.call(PSYMS['ly_clock'], a0=clk, a1=40, a2=5100, a3=1, count=50000)
    expect(struct.unpack('<i', bytes(mm.u.mem_read(clk + 12, 4)))[0] == 40100, 'after a seek it starts at the second asked for')
    # a late poll past LY_LATE_MS and a pause/resume during overrun never step backwards
    est_of = lambda: struct.unpack('<i', bytes(mm.u.mem_read(clk + 12, 4)))[0]
    mm.u.mem_write(clk, bytes(24))
    late_ests = []
    for pos, now, pl in ((10, 1000, 1), (11, 1500, 1), (11, 2740, 1), (12, 2760, 1), (12, 3760, 1), (13, 3800, 1)):
        mm.call(PSYMS['ly_clock'], a0=clk, a1=pos, a2=now, a3=pl, count=50000)
        late_ests.append(est_of())
    expect(all(b >= a for a, b in zip(late_ests, late_ests[1:])) and late_ests[-1] == 13000,
           f'a poll past LY_LATE_MS never steps back and re-locks on the next second ({late_ests})')
    mm.u.mem_write(clk, bytes(24))
    pr_ests = []
    for pos, now, pl in ((10, 1000, 1), (11, 1500, 1), (11, 2650, 1), (11, 2670, 0), (11, 5000, 1), (11, 5020, 1), (12, 5100, 1)):
        mm.call(PSYMS['ly_clock'], a0=clk, a1=pos, a2=now, a3=pl, count=50000)
        pr_ests.append(est_of())
    expect(all(b >= a for a, b in zip(pr_ests, pr_ests[1:])), f'pause/resume during overrun never steps back ({pr_ests})')


def words_tests(ctx):
    """Word tags (<mm:ss.xx>): the clean text and its timed pieces (ly_words)."""
    expect = ctx.expect
    mm = Machine(); out, w = mm.alloc(1100), mm.alloc(12 * 80)
    def words(raw, cap=256, top=64, same=False):
        src = mm.cstr(raw); to = src if same else out
        mm.setword(STACK + 16, top); n = mm.call(PSYMS['ly_words'], a0=src, a1=to, a2=cap, a3=w, count=2000000)
        text = bytes(mm.u.mem_read(to, 1100)).split(b'\0')[0]
        ps = [struct.unpack('<HHii', bytes(mm.u.mem_read(w + 12 * k, 12))) for k in range(n)]
        return text.decode(), [(text[a:b].decode(), t0, t1) for a, b, t0, t1 in ps]
    for same in (False, True):
        for raw, text, want in (
                ('<00:12.34>Hello <00:12.80>from <00:13.5>here<00:14.250>', 'Hello from here', [('Hello', 12340, 12800), ('from', 12800, 13500), ('here', 13500, 14250)]),
                ('<00:12.34> Hello <00:12.80> from ', 'Hello from', [('Hello', 12340, 12800), ('from', 12800, -1)]),
                ('Oh <1:02:03>Hel<1:02:50>lo', 'Oh Hello', [('Oh', -1, 62030), ('Hel', 62030, 62500), ('lo', 62500, -1)]),
                ('<00:01>夜<00:02>晚<00:03>', '夜晚', [('夜', 1000, 2000), ('晚', 2000, 3000)]),
                ('<00:01.0>one<00:01.5> <00:04.0>two<00:05.0>', 'one two', [('one', 1000, 1500), ('two', 4000, 5000)]),
                ('  plain  text ', 'plain  text ', []), ('', '', []), ('<00:01.00>', '', []),
                ('<guitar> a <3 <00:99.00> <1:2.> <00:01.00', '<guitar> a <3 <00:99.00> <1:2.> <00:01.00', [])):
            got = words(raw, same=same); expect(got == (text, want), f'{raw!r}: {got}')
    text, ps = words(''.join(f'<00:{k // 2:02d}.{k % 2 * 5}0>w{k:02d} ' for k in range(70)))
    expect(len(ps) == 64 and len(text) <= 255 and ps[62][0] == 'w62' and ps[63][1] == 31500 and ps[63][0] == text[4 * 63:], f'more pieces than {64}: the last takes the rest ({len(ps)}, {ps[-1]})')
    text, ps = words('<00:01.00>' + '夜' * 100 + '<00:02.00>晚')
    expect(text == '夜' * 85 and len(ps) == 1, f'cut at a character ({len(text)}, {len(ps)})')


def face_tests(ctx):
    """ly_latin: exactly the code points of the bold Inter subset."""
    expect = ctx.expect
    mm = Machine()
    buf = mm.alloc(0x4000)

    def latin_c(s):
        mm.u.mem_write(buf, (s.encode('utf-8', 'surrogatepass') if isinstance(s, str) else s) + b'\0')
        return mm.call(PSYMS['ly_latin'], a0=buf, count=8000000)
    every = ''.join(chr(c) for c in sorted(BOLD_CPS))
    expect(latin_c(every) == 1 and latin_c('') == 1, f'a text of all {len(BOLD_CPS)} code points of the bold face is Latin, and so is an empty one')
    edges = sorted({c + d for c in BOLD_CPS for d in (-1, 0, 1) if c - 1 not in BOLD_CPS or c + 1 not in BOLD_CPS} | set(range(0x20, 0x3000, 5)) | set(range(0x3000, 0xD800, 97)) | set(range(0xE000, 0x10000, 97)))
    bad = [c for c in edges if 0 <= c < 0x110000 and not 0xD800 <= c < 0xE000 and latin_c(chr(c)) != (c in BOLD_CPS)]
    expect(not bad, f'ly_latin equals the bold file\'s cmap at every range boundary and on a stride over the BMP ({len(edges)} code points checked; wrong: {[hex(c) for c in bad[:8]]})')
    cases = [('Hello, world', 1), ('Héllo — “quoted” … Привет Ελληνικά ₹ €5', 1), ('Hello 世界', 0), ('ひらがな', 0), ('조용히', 0), ('♪ music', 0), ('日本語', 0),
             ('smile \U0001F600'.encode(), 0), (b'caf\xc3', 0), (b'\xc0\x80', 0), (b'a\x80b', 0), (b'\xe0\x80\x80', 0), (b'\xf8\x88\x80\x80\x80', 0), (b'\xe4\xb8', 0), ('Ａ', 0)]
    got = [latin_c(s) for s, _ in cases]
    expect(got == [w for _, w in cases], f'a line of Latin, Greek and Cyrillic is the bold face\'s; CJK, kana, Hangul, symbols, emoji and malformed UTF-8 are not ({got})')


def wrap_tests(ctx):
    """Leading blanks (ly_lead) and line wrapping / joining (ly_split, ly_join) against break_rows."""
    expect = ctx.expect
    raw = os.path.join(WORK, 'rootfs', 'release/assets/default/raw')
    from awtk_text import Ttf, StbText
    fonts = {BOLD: Ttf(os.path.join(raw, 'fonts', 'lyrics.ttf')), CJKF: Ttf(os.path.join(raw, 'fonts', 'default.ttf'))}
    real = lambda s: StbText(fonts[face(s)], O['LY_FONT']).layout(s)[1] if s else 0

    class SplitMachine(Machine):
        def __init__(self):
            super().__init__()
            self.span_fn = lambda s: 10 * len(s)
            self.span_ctxs = []
            self.cb = self.alloc(16); self.u.mem_write(self.cb, bytes(16))
            self.handlers[self.cb] = 'ly_span_cb'

        def _hook(self, u, address, size, _):
            if self.handlers.get(address) == 'ly_span_cb':
                a0, a1, a2 = (u.reg_read(r) for r in (UC_MIPS_REG_A0, UC_MIPS_REG_A1, UC_MIPS_REG_A2))
                self.span_ctxs.append(a0)
                s = bytes(self.u.mem_read(a1, a2)).decode('utf-8') if a2 else ''
                u.reg_write(UC_MIPS_REG_V0, self.span_fn(s) & 0xffffffff)
                u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))
                return
            return super()._hook(u, address, size, _)

        def split_join(self, text, measure, tag=0x1234):
            self.span_fn = measure; self.span_ctxs.clear()
            sbuf = self.cstr(text)
            bk = self.alloc(MAXR); self.u.mem_write(bk, b'\xaa' * MAXR)
            rows = self.call(PSYMS['ly_split'], a0=sbuf, a1=bk, a2=self.cb, a3=tag, count=4000000)
            if not rows: return 0, None
            out = self.alloc(len(text.encode('utf-8')) + MAXR + 16)
            self.call(PSYMS['ly_join'], a0=sbuf, a1=bk, a2=rows, a3=out, count=4000000)
            return rows, bytes(self.u.mem_read(out, len(text.encode('utf-8')) + MAXR + 16)).split(b'\0', 1)[0].decode('utf-8')

    m = SplitMachine()
    # ly_lead: strips ASCII spaces/tabs, NBSP, U+2000..U+200B, NNBSP U+202F, IDSP U+3000, BOM U+FEFF
    for lead in ('', ' ', '   ', '\t', '\xa0', '\u2000', '\u2003', '\u200b', '\u202f', '\u3000', '\ufeff', ' \u3000\t\xa0 '):
        for body in ('Be what you want', '你好，世界', 'Keep  inner ', ''):
            full = lead + body
            p = m.call(PSYMS['ly_lead'], a0=m.cstr(full), count=200000)
            expect(p == len(lead.encode('utf-8')), f'ly_lead({full!r}): {p} == {len(lead.encode("utf-8"))}')

    # ly_split + ly_join: 10 px/char boundaries and MAXR truncation
    m10 = lambda s: 10 * len(s)
    for n, want_rows in ((1, 1), (26, 1), (27, 2), (50, 2), (51, 3), (75, 3), (76, 4), (125, 5), (126, 6), (150, 6), (151, 6), (200, 6)):
        text = 'x' * n
        rows, joined = m.split_join(text, m10, tag=0x42 + n)
        want = '\n'.join(break_rows(text, m10))
        expect(rows == want_rows and joined == want and all(c == 0x42 + n for c in m.span_ctxs),
               f'{n} chars: {rows} rows, joined matches model ({joined[-20:]!r})')

    # real font cases (including final-glyph fit, CJK, 255-byte full line, The Lie Eternal)
    sentence = 'Everybody knows that the time is a valuable thing so we all keep watching the clock '
    cases = [('time is a valueble thing', None), ('Time is a valueble thing', ['Time is a valueble', 'thing']), ('Time is a valuable thing', ['Time is a valuable', 'thing']),
             ('Unforgettable me Time is a valuable thing', None), ('time is a beautiful thing', None), ('Supercalifragilisticexpialidocious', None),
             ('这是一个没有空格的很长的中文歌词用来测试换行的效果', None), (sentence * 3, None), ('word ' * 60, None), ('a' * 26, None),
             ('To up the stakes, you will be like me in time. So let me come inside, your heart, your mind.', None),
             ('Hell, I dare you to see yourself in a different light, where my hungry desire finds oblivion in your embrace', None),
             ("I'm here, I'm now, arrived I fell in to your love, I fell in to your lie eternal.", None),
             (('word ' * 60)[:255], None)]
    for text, rows_want in cases:
        # truncate at 255 bytes like ly_buf if longer (ly_split stores break offsets in unsigned char)
        raw_b = text.encode('utf-8')
        if len(raw_b) > 255:
            k = 255
            while k > 0 and raw_b[k] & 0xc0 == 0x80: k -= 1
            text = raw_b[:k].decode('utf-8')
        rows, joined = m.split_join(text, real)
        want = break_rows(text, real)
        expect(rows == len(want) <= MAXR and joined.split('\n') == want and all(real(r) <= FIT for r in joined.split('\n')) and (rows_want is None or joined.split('\n') == rows_want),
               f'{text[:28]!r} ({real(text)} px): {rows} rows matching break_rows ({joined.split(chr(10))})')

    # MAXR cut edge cases: last word fits without mark vs cut with mark; CJK 60 chars at 30 px
    for text, last in ((' '.join(['w' * 24] * 6), 'w' * 24), (' '.join(['w' * 24] * 5 + ['w' * 25]), 'w' * 25), (' '.join(['w' * 24] * 5 + ['w' * 20, 'abc']), 'w' * 20 + ' abc'),
                       (' '.join(['w' * 24] * 5 + ['w' * 20, 'abcd']), 'w' * 20 + ' abcd'), (' '.join(['w' * 24] * 5 + ['w' * 20, 'abc', 'd']), 'w' * 20 + ' abc' + MARK),
                       (' '.join(['w' * 24] * 5 + ['w' * 20, 'ab', 'cd', 'ef']), 'w' * 20 + ' ab' + MARK), (' '.join(['w' * 24] * 5) + ' ' + 'v' * 60, 'v' * 24 + MARK),
                       (' '.join(['w' * 24] * 5) + ' ' + 'v' * 25 + ' z', 'v' * 24 + MARK)):
        rows, joined = m.split_join(text, m10)
        got = joined.split('\n')
        expect(rows == MAXR and got[-1] == last and got == break_rows(text, m10) and m10(got[-1]) <= ROW,
               f'{len(text)} chars ending {text[-12:]!r}: last row {got[-1]!r}')
    cjk = '歌' * 60
    rows, joined = m.split_join(cjk, lambda u: 30 * len(u))
    expect(rows == MAXR and joined.split('\n') == ['歌' * 8] * 5 + ['歌' * 7 + MARK], f'60 CJK chars of 30 px: {joined.split(chr(10))[-1]!r}')

    # span returning 0 -> ly_split returns 0 (whole string, space, word, char)
    expect(m.split_join('hello', lambda s: 0)[0] == 0, 'span returning 0 for whole string -> 0')
    expect(m.split_join('x' * 40, lambda s: 0 if s == ' ' else 10 * len(s))[0] == 0, 'span returning 0 for space -> 0')
    expect(m.split_join('a ' + 'x' * 40, lambda s: 0 if s == 'a' else 10 * len(s))[0] == 0, 'span returning 0 for a word -> 0')
    expect(m.split_join('x' * 40, lambda s: 0 if len(s) == 1 else 10 * len(s))[0] == 0, 'span returning 0 for a char -> 0')


def size_tests(ctx):
    """Lyrics size settings, ly_size, ly_size_set and ly_metrics."""
    expect = ctx.expect
    expect(all(mn.LYR_GAPS[sf] == gap and mn.LYR_SIZES[sf] == (px, lh - px) for px, lh, gap, sf in SIZES.values()), 'LYR_SIZES and LYR_GAPS match payload sizes')
    expect(SIZES[2][:3] == (O['LY_FONT'], O['LY_LINE_H'], O['LY_GAP']) and all(1.1 <= lh / px <= 1.15 for px, lh, *_ in SIZES.values()),
           'Small 22/25, Medium 26/29, Large 30/34 px')
    expect(all(AMIN <= anchor(r, lh, gap) and anchor(r, lh, gap) + r * lh <= VIEW_H - AROOM for px, lh, gap, _ in SIZES.values() for r in range(1, MAXR + 1)),
           'at every size MAXR rows end inside the view')

    # ly_size and ly_size_set
    mm = Machine()
    got = []
    for data in (None, b'0\n', b'0', b'1\n', b'2\n', b'3\n', b'x', b'', b'12'):
        mm.fs.pop(LYRSIZE, None)
        if data is not None: mm.fs[LYRSIZE] = data
        got.append(mm.call(PSYMS['ly_size'], count=200000))
    expect(got == [2, 0, 0, 1, 2, 2, 2, 2, 2], f'ly_size: Small "0", Medium "1", Large "2"; missing/invalid is Large ({got})')
    mm.fs.pop(LYRSIZE, None); mm.calls = []
    r = [mm.call(PSYMS['ly_size_set'], a0=v & 0xffffffff, count=400000) for v in (0, 1, 2)]
    expect(r == [0, 1, 2] and mm.fs.get(LYRSIZE) == b'2\n' and ('rename', LYRSIZE + '.tmp', LYRSIZE) in mm.calls and mm.call(PSYMS['ly_size'], count=200000) == 2, 'ly_size_set saves atomically and returns it')
    expect(mm.call(PSYMS['ly_size_set'], a0=3, count=400000) == 0xffffffff and mm.call(PSYMS['ly_size_set'], a0=0xffffffff, count=400000) == 0xffffffff and mm.fs.get(LYRSIZE) == b'2\n', 'out-of-range size refused')

    # ly_metrics(size, &font, &pitch, &gap)
    pf, pp, pg = mm.alloc(4), mm.alloc(4), mm.alloc(4)
    for sz, want in ((0, (22, 25, 9)), (1, (26, 29, 10)), (2, (30, 34, 12)), (-1, (30, 34, 12)), (3, (30, 34, 12)), (99, (30, 34, 12))):
        mm.call(PSYMS['ly_metrics'], a0=sz & 0xffffffff, a1=pf, a2=pp, a3=pg, count=50000)
        got_m = (mm.word(pf), mm.word(pp), mm.word(pg))
        expect(got_m == want, f'ly_metrics({sz}): {got_m} == {want}')


def size_setting_tests(ctx):
    """Settings > Now Playing > Lyrics Text Size and its picker (m1plus_lyrsize): the saved size, read live; a pick saves it atomically."""
    expect, P = ctx.expect, pod_pages
    N, L = P.NPSET_PAGE, P.LYRSIZE_PAGE
    labels = [(r.label, r.action, r.arg) for r in N.rows]
    expect(labels.index(('Lyrics Text Size', P.ACT_LYRSIZE, P.LYRSIZE_PAGE_INDEX)) == labels.index(('Idle Display', P.ACT_IDLE, P.IDLE_PAGE_INDEX)) + 1 == labels.index(('Cover Shrink', P.ACT_NPSHRINK, 0)) - 1 and P.ACT_LYRSIZE in P.VALUE_ACTIONS
           and P.ACT_LYRSIZESET in P.CHECK_ACTIONS and P.VALUE_INIT[P.ACT_LYRSIZE] == 'Large', 'Settings > Now Playing: Lyrics Text Size value row sits between Idle Display and Cover Shrink')
    expect([(r.label, r.action, r.arg) for r in L.rows] == [('Small', P.ACT_LYRSIZESET, 0), ('Medium', P.ACT_LYRSIZESET, 1), ('Large', P.ACT_LYRSIZESET, 2)] and L.title == 'Lyrics Text Size'
           and L.key == 'm1plus_lyrsize' and P.LYRSIZE_VALUES == ('Small', 'Medium', 'Large') and P.PAGES[P.LYRSIZE_PAGE_INDEX] is L, 'the picker: Small, Medium, Large, titled Lyrics Text Size')
    expect(LYRSIZE.rsplit('/', 1)[1] in P.SETTING_FILES and LYRSIZE.rsplit('/', 1)[1] == 'nowplaying-lyrics-size' and LYRSIZE.rsplit('/', 1)[1] not in ' '.join(P.RETIRED_FILES), 'the file is a Settings Files row')
    ids = [v for k, v in vars(P).items() if k.startswith('ACT_')]
    expect(len(set(ids)) == len(ids) and P.ACT_LYRSIZE == 135 and P.ACT_LYRSIZESET == 136, 'the action ids are distinct')

    def mk(data=None):
        m = Machine()
        if data is not None: m.fs[LYRSIZE] = data
        return m

    def checks(m): return [m.call(PSYMS['pod_pick_checked'], a0=P.ACT_LYRSIZESET, a1=i, count=2000000) for i in range(3)]

    def val(m):
        buf = m.alloc(64); m.u.mem_write(buf, bytes(64))
        ok = m.call(PSYMS['pod_value_str'], a0=P.ACT_LYRSIZE, a1=P.LYRSIZE_PAGE_INDEX, a2=buf, a3=64, count=2000000)
        return ok, m.read_cstr(buf)

    m = mk()
    expect(checks(m) == [0, 0, 1] and val(m) == (1, 'Large') and LYRSIZE not in m.fs, 'with no file the check is on Large, value is Large, and reading writes nothing')
    expect([checks(mk(d)) for d in (b'0\n', b'1\n', b'2\n', b'7', b'')] == [[1, 0, 0], [0, 1, 0], [0, 0, 1], [0, 0, 1], [0, 0, 1]], 'a saved Small or Medium has the check; invalid is Large')
    expect(m.call(PSYMS['pod_pick_choose'], a0=P.ACT_LYRSIZESET, a1=0, count=3000000) != 0xffffffff and m.fs.get(LYRSIZE) == b'0\n' and LYRSIZE + '.tmp' not in m.fs and ('rename', LYRSIZE + '.tmp', LYRSIZE) in m.calls and checks(m) == [1, 0, 0] and val(m) == (1, 'Small'),
           'Small: written atomically and check and value follow')
    expect(m.call(PSYMS['pod_pick_choose'], a0=P.ACT_LYRSIZESET, a1=1, count=3000000) != 0xffffffff and m.fs.get(LYRSIZE) == b'1\n' and checks(m) == [0, 1, 0] and val(m) == (1, 'Medium'), 'Medium')
    m.fail.add(('write', LYRSIZE + '.tmp'))
    expect(m.call(PSYMS['pod_pick_choose'], a0=P.ACT_LYRSIZESET, a1=2, count=3000000) == 0xffffffff and m.fs.get(LYRSIZE) == b'1\n' and checks(m) == [0, 1, 0], 'a save that fails changes neither file nor check')


def overflow_tests(ctx):
    """m1_text_utf8 (patch/common.c) encodes a widget's wide text bounded to buffer size on whole UTF-8 character boundaries."""
    expect = ctx.expect

    def want(t, size):
        out = ''
        for c in t:
            if len((out + c).encode('utf-8')) >= size: break
            out += c
        return out

    class TextMachine(Machine):
        def __init__(self):
            super().__init__()
            self.texts, self.wide = {}, {}

        def _hook(self, u, address, size, _):
            if self.handlers.get(address) == 'widget_get_text':
                a0 = u.reg_read(UC_MIPS_REG_A0)
                ret = 0
                if a0 in self.wide:
                    cps = self.wide[a0]; ret = self.alloc(4 * len(cps) + 4)
                    self.u.mem_write(ret, struct.pack(f'<{len(cps) + 1}I', *cps, 0))
                elif a0 in self.texts:
                    t = self.texts[a0]; ret = self.alloc(4 * len(t) + 4)
                    self.u.mem_write(ret, struct.pack(f'<{len(t) + 1}I', *map(ord, t), 0))
                u.reg_write(UC_MIPS_REG_V0, ret & 0xffffffff); u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))
                return
            return super()._hook(u, address, size, _)

    m = TextMachine(); h = m.widget('probe_text')

    def run_(text=None, size=256, cps=None, pad=8):
        m.wide.pop(h, None)
        if text is not None: m.texts[h] = text
        if cps is not None: m.wide[h] = cps
        buf = m.alloc(size + 2 * pad); m.u.mem_write(buf, b'\xaa' * (size + 2 * pad))
        r = m.call(PSYMS['m1_text_utf8'], h, buf + pad, a2=size, count=200000)
        raw = bytes(m.u.mem_read(buf, size + 2 * pad)); body = raw[pad:pad + size]
        z = body.find(b'\0')
        return (r if r < 1 << 31 else r - (1 << 32)), (body[:z] if z >= 0 else None), raw[:pad] + raw[pad + size:] == b'\xaa' * (2 * pad)

    cases = [('x' * 700, 256), ('x' * 255, 256), ('x' * 256, 256), ('a' + '我' * 300, 256), ('ab' + '😀' * 100, 256), ('é' * 300, 256), ('', 256), ('hello', 3), ('歌歌', 3), ('歌歌', 4), ('歌歌', 7), ('歌歌', 6), ('x', 1)]
    for text, size in cases:
        r, got, safe = run_(text, size)
        w = want(text, size)
        expect(r == len(text.encode('utf-8')) and got == w.encode('utf-8') and safe,
               f'{len(text.encode("utf-8"))} bytes into {size}: needs {len(text.encode("utf-8"))}, buffer holds {len(w.encode("utf-8"))} bytes whole chars, canaries intact')
    r, got, safe = run_('a' + '我' * 300)
    expect(len(got) == 253 and got.decode('utf-8') == 'a' + '我' * 84 and safe, 'a CJK line cut in the middle of a character ends on the one before')
    r, got, safe = run_('ab' + '😀' * 100)
    expect(len(got) == 254 and got.decode('utf-8') == 'ab' + '😀' * 63 and safe, 'an emoji line (4 bytes each) too')
    buf = m.alloc(8); m.u.mem_write(buf, b'\xaa' * 8)
    expect((m.call(PSYMS['m1_text_utf8'], h, buf, a2=0) == 0xffffffff) and bytes(m.u.mem_read(buf, 8)) == b'\xaa' * 8, 'a size of 0: -1, nothing written')
    m.u.mem_write(buf, b'\xaa' * 8)
    expect(m.call(PSYMS['m1_text_utf8'], m.alloc(8), buf, a2=8) == 0xffffffff and bytes(m.u.mem_read(buf, 2)) == b'\0\xaa', 'a widget without text: -1, empty string')
    m.u.mem_write(buf, b'\xaa' * 8)
    expect(m.call(PSYMS['m1_text_utf8'], 0, buf, a2=8) == 0xffffffff and bytes(m.u.mem_read(buf, 2)) == b'\0\xaa', 'no widget: -1, empty string')
    r, got, safe = run_(cps=[0x41, 0xd800, 0x110000, 0xffffffff, 0x10ffff], size=64)
    expect(got == b'A' + '\ufffd'.encode() * 3 + '\U0010ffff'.encode() and r == 1 + 9 + 4 and safe, 'a surrogate or a code point beyond U+10FFFF is U+FFFD')


def font_tests(ctx):
    """ly_font installs the coverage gamma (patch/textgamma.c) on the lyrics face: first call maps it and shrinks cache, second is a no-op, kill switch leaves stock slot, no font manager is a no-op."""
    expect = ctx.expect
    FM, KILL, STB, TG = 0x24000000, '/mnt/mmc/m1plus-off', O['STB_GET_GLYPH'], PSYMS['tg_get_glyph']

    def lyrics_face(m):
        f = m.malloc(0xd4); m.u.mem_write(f, bytes(0xd4))
        m.setword(f + O['FONT_MATCH'], O['STB_MATCH']); m.setword(f + O['FONT_GET_GLYPH'], STB)
        m.u.mem_write(f + O['FONT_MONO'], bytes([0]))
        m.fm, m.font = FM, f
        return f

    m = Machine(); lyrics_face(m)
    m.call(PSYMS['ly_font'], count=400000)
    expect(('font_manager_get_font', FM, 'lyrics', 0) in m.calls and m.word(m.font + O['FONT_GET_GLYPH']) == TG,
           'ly_font asks for the lyrics font and installs tg_get_glyph in its get_glyph slot')
    expect(('font_manager_shrink_cache', FM, 0) in m.calls, 'the install empties the glyph cache (keep 0)')
    m.calls = []
    m.call(PSYMS['ly_font'], count=400000)
    expect(m.word(m.font + O['FONT_GET_GLYPH']) == TG and not any(c[0] == 'font_manager_shrink_cache' for c in m.calls),
           'a second call is a no-op: the wrapper stays, the cache is not emptied again')

    expect(m.call(PSYMS['ly_font'], count=400000) == m.font and not any(c[0] == 'access' for c in m.calls), 'it answers with the font, and looks for no kill switch file once the gamma is on')
    out = m.alloc(0x40)
    for sym in ('lvly_glyph', 'lvh_bold_glyph'):
        calls = []
        for ch in 'Abc': m.call(PSYMS[sym], a0=ord(ch), a1=26, a2=out, count=400000); calls += m.calls
        n = [sum(c[0] == k for c in calls) for k in ('font_manager_get_font', 'access')]
        expect(n == [3, 0], f'{sym}: a new glyph is one font lookup and no file check ({n} for 3)')
    was = m.font; lyrics_face(m)   # (a language change: a new font object)
    m.call(PSYMS['lvly_glyph'], a0=ord('A'), a1=26, a2=out, count=400000)
    expect(m.font != was and m.word(m.font + O['FONT_GET_GLYPH']) == TG, 'a new font object gets the gamma at its first glyph')

    m = Machine(); lyrics_face(m); m.present.add(KILL)
    m.call(PSYMS['ly_font'], count=400000)
    expect(m.word(m.font + O['FONT_GET_GLYPH']) == STB and not any(c[0] == 'font_manager_shrink_cache' for c in m.calls),
           'the kill switch: the stock slot stays')

    m = Machine()
    m.call(PSYMS['ly_font'], count=400000)
    expect(not any(c[0] == 'font_manager_get_font' for c in m.calls), 'no font manager: no font is asked for')


def plain_tests(ctx):
    """Hook 43 (ly_lrc_open) plain-text .lrc conversion and ly_plain_lines."""
    expect = ctx.expect
    pins = {a: w for a, w, _ in pod.LRCOPEN_PINS}
    expect(pins.get(pod.LRCOPEN_SITE) == 0x0320f809 and pod.LRCOPEN_SITE == 0x5d3adc,
           'the hook replaces the stock .lrc reader\'s `jalr fopen` (0x5d3adc, pinned in LRCOPEN_PINS)')
    song = '七色の黄昏降りて来て\n風はなんだか涼しげ\n\nDown townへ くりだそう\n'.encode()
    m = PlainMachine()
    f = m.lrc_open('/mnt/mmc/a/02 - DOWN TOWN.lrc', song)
    got = m.written.get(LRC_TMP, b'')
    expect(f and got == b'[00:00.00]\xe4\xb8\x83\xe8\x89\xb2\xe3\x81\xae\xe9\xbb\x84\xe6\x98\x8f\xe9\x99\x8d\xe3\x82\x8a\xe3\x81\xa6\xe6\x9d\xa5\xe3\x81\xa6\n'
           b'[00:01.00]' + '風はなんだか涼しげ'.encode() + b'\n[00:02.00]\n[00:03.00]' + 'Down townへ くりだそう'.encode() + b'\n',
           f'plain lyrics: one tag a line, whole seconds from 0, blank line between stanzas kept ({got[:80]!r})')
    expect(m.opens() == [(LRC_TMP, 'w'), (LRC_TMP, 'r')] and ('unlink', LRC_TMP) in m.calls and m.calls.index(('unlink', LRC_TMP)) > [c[:2] for c in m.calls].index(('fopen', LRC_TMP)) and LRC_TMP not in m.files,
           f'the copy is written in /tmp, opened for the reader and unlinked while open ({m.opens()})')
    expect(m.plain_n() == 4, f'ly_plain_n is the copy\'s line count ({m.plain_n()})')
    data = b'\xef\xbb\xbf\r\n \n[Chorus]  \r\nla la\t\r\r\n\n\n a [b] c\r' + ('あ' * 400).encode() + b'\n\n  \n'
    m = PlainMachine()
    f = m.lrc_open('/mnt/mmc/b.lrc', data)
    got, want = m.written.get(LRC_TMP, b''), plain_copy(data)
    expect(f and got == want and got.startswith(b'[00:00.00](Chorus)\n[00:01.00]la la\n[00:02.00]\n[00:03.00] a (b) c\n[00:04.00]') and len(got.split(b'\n')[4]) == 10 + 999,
           f'BOM dropped, CRLF/CR end lines, blanks collapsed, [ ] -> ( ), line cut at 1000 bytes on char boundary ({got[:90]!r})')
    expect(m.plain_n() == 5, 'five lines (one blank)')
    for name, data, why in (('synced', b'[ar:Someone]\nintro text\n[00:12.34]la\n', 'a time tag anywhere'),
                            ('short tag', b'words\n[1:02]x\n', 'a one-digit-minute tag'),
                            ('blank', b'\n \r\n\t\n', 'only blank lines'),
                            ('big', b'x' * 65537, 'over 64 KB'),
                            ('big BOM', b'\xef\xbb\xbf' + b'x' * 65537, 'over 64 KB after BOM')):
        m = PlainMachine(); m.setword(PSYMS['ly_plain_n'], 7)
        f = m.lrc_open('/mnt/mmc/c.lrc', data)
        expect(f and m.opens() == [('/mnt/mmc/c.lrc', 'r')] and LRC_TMP not in m.written and m.plain_n() == 0, f'{name}: {why} is stock\'s fopen ({m.opens()})')
    for name, data in (('64 KB', b'line\n' * 13107 + b'x'), ('a BOM and 64 KB', b'\xef\xbb\xbf' + b'line\n' * 13107 + b'x')):
        assert len(data.lstrip(b'\xef\xbb\xbf')) == 65536
        m = PlainMachine()
        f = m.lrc_open('/mnt/mmc/c.lrc', data)
        expect(f and m.written.get(LRC_TMP, b'').startswith(b'[00:00.00]line\n') and m.plain_n() > 0, f'{name} of plain text: copied ({m.plain_n()} lines)')
    m = PlainMachine(); m.present.add('/mnt/mmc/m1plus-off'); m.setword(PSYMS['ly_plain_n'], 7)
    f = m.lrc_open('/mnt/mmc/k.lrc', b'one\ntwo\n')
    expect(f and m.opens() == [('/mnt/mmc/k.lrc', 'r')] and LRC_TMP not in m.written and m.plain_n() == 0 and not any(c[0] == 'read' for c in m.calls),
           f'the kill switch: file not read, stock\'s fopen ({m.opens()})')
    m = PlainMachine()
    expect(m.lrc_open('/mnt/mmc/none.lrc') == 0 and m.opens() == [('/mnt/mmc/none.lrc', 'r')], 'no file: stock\'s fopen')
    for fail, why in ((('fopen', LRC_TMP), 'the copy cannot be made'), (('read', '/mnt/mmc/d.lrc'), 'the file cannot be read')):
        m = PlainMachine(); m.fail.add(fail)
        f = m.lrc_open('/mnt/mmc/d.lrc', b'one\ntwo\n')
        expect(m.opens()[-1] == ('/mnt/mmc/d.lrc', 'r') and m.plain_n() == 0, f'{why}: stock\'s fopen ({m.opens()})')

    # ly_plain_lines(n, time_cb): identifies rows produced by the last plain copy
    m = PlainMachine()
    cb = m.alloc(16); m.u.mem_write(cb, bytes(16)); m.handlers[cb] = 'ly_time_cb'
    def check_plain(n, fn):
        m.time_fn = fn
        return m.call(PSYMS['ly_plain_lines'], a0=n, a1=cb, count=500000)
    m.lyric_n = 4
    expect(check_plain(4, lambda i: i) == 0, 'no plain copy (ly_plain_n == 0): 0')
    m.lrc_open('/mnt/mmc/e.lrc', b'One\nTwo\nThree\nFour\n')
    expect(m.plain_n() == 4 and m.lyric_n == 4 and check_plain(4, lambda i: i) == 1, 'matching count, mclGetLyricSize and 0..n-1 timestamps: 1')
    expect(check_plain(3, lambda i: i) == 0 and check_plain(5, lambda i: i) == 0, 'different row count: 0')
    expect(check_plain(4, lambda i: i if i != 2 else 99) == 0, 'non-sequential timestamp: 0')
    m.lyric_n = 0
    expect(check_plain(4, lambda i: i) == 0, 'mclGetLyricSize mismatch (online lyrics after plain file): 0')
    # copy exceeding LY_MAX lines: n == LY_MAX still recognised as plain
    big_plain = b''.join(f'line {i}\n'.encode() for i in range(O['LY_MAX'] + 5))
    m.lrc_open('/mnt/mmc/many.lrc', big_plain)
    expect(m.plain_n() == O['LY_MAX'] + 5 and check_plain(O['LY_MAX'], lambda i: i) == 1 and check_plain(O['LY_MAX'] - 1, lambda i: i) == 0,
           f'plain file longer than LY_MAX ({O["LY_MAX"]}): capped count still matches')


def syncsafe(n): return bytes([(n >> 21) & 0x7f, (n >> 14) & 0x7f, (n >> 7) & 0x7f, n & 0x7f])
def unsync(b): return b.replace(b'\xff', b'\xff\x00')


def id3_frame(ver, fid, body, flags=0):
    if ver == 2: return fid + len(body).to_bytes(3, 'big') + body
    return fid + (syncsafe(len(body)) if ver == 4 else len(body).to_bytes(4, 'big')) + b'\0' + bytes([flags]) + body


def id3_tag(ver, frames, flags=0, pad=64, raw_body=None):
    body = raw_body if raw_body is not None else b''.join(frames) + b'\0' * pad
    return b'ID3' + bytes([ver, 0, flags]) + syncsafe(len(body)) + body


def uslt(enc, text, desc='', lang=b'eng'):
    codec = {0: 'latin-1', 1: 'utf-16', 2: 'utf-16-be', 3: 'utf-8'}[enc]
    data = text if isinstance(text, bytes) else text.encode(codec)
    return bytes([enc]) + lang + desc.encode(codec) + (b'\0\0' if enc in (1, 2) else b'\0') + data


def flac_file(blocks):
    out = b'fLaC'
    for i, (t, d) in enumerate(blocks): out += bytes([t | (0x80 if i == len(blocks) - 1 else 0)]) + len(d).to_bytes(3, 'big') + d
    return out + b'\xff\xf8' + bytes(200)


def vorbis(comments, vendor=b'reference libFLAC'):
    d = len(vendor).to_bytes(4, 'little') + vendor + len(comments).to_bytes(4, 'little')
    for c in comments: d += len(c).to_bytes(4, 'little') + c
    return d


def atom(t, d): return (8 + len(d)).to_bytes(4, 'big') + t + d


def m4a_file(text, kind=1, qt_meta=False):
    ilst = atom(b'ilst', atom(b'\xa9nam', atom(b'data', b'\0\0\0\1\0\0\0\0Title')) + atom(b'\xa9lyr', atom(b'data', b'\0' + kind.to_bytes(3, 'big') + b'\0\0\0\0' + text)))
    meta = atom(b'meta', (b'' if qt_meta else b'\0\0\0\0') + atom(b'hdlr', bytes(25)) + ilst)
    return atom(b'ftyp', b'M4A \0\0\0\0M4A mp42isom') + atom(b'mdat', bytes(300000)) + atom(b'moov', atom(b'mvhd', bytes(100)) + atom(b'trak', atom(b'tkhd', bytes(80))) + atom(b'udta', meta))


EMB_SONG = '[00:01.00]七色の黄昏\n[00:03.50]Down townへ\n'
APIC = b'\0image/jpeg\0\3\0' + bytes(range(256)) * 1200


def emb_read(m, path, data):
    """lt_read of a file holding data: (text bytes or None, raw flag, read calls)."""
    m.fs[path] = data
    np_, rp = m.alloc(4), m.alloc(4)
    p = m.call(PSYMS['lt_read'], a0=m.cstr(path), a1=np_, a2=rp, count=200000000)
    reads = sum(1 for c in m.calls if c[0] == 'read')
    if not p: return None, 0, reads
    return bytes(m.u.mem_read(p, m.word(np_))), m.word(rp), reads


def embedded_tests(ctx):
    expect = ctx.expect
    pins = {a: w for a, w, _ in pod.LRCACCESS_PINS}
    expect(pins.get(pod.LRCACCESS_SITE) == 0x0320f809 and pod.LRCACCESS_SITE == 0x5d38b8 and pins.get(0x5d38bc) == 0x02002025 and pins.get(0x5d35b4) == 0x27b01240,
           'hook 49 replaces the reader\'s `jalr access` of "<track>.LRC" (0x5d38b8, pinned in LRCACCESS_PINS)')
    m = PlainMachine()
    want = EMB_SONG.rstrip('\n').encode()
    for enc in (1, 2, 3):
        got, raw, _ = emb_read(m, f'/mnt/mmc/e{enc}.mp3', id3_tag(3, [id3_frame(3, b'TIT2', b'\3Title'), id3_frame(3, b'USLT', uslt(enc, EMB_SONG, desc='desc'))]) + bytes(500))
        expect(got == want and raw == 0, f'ID3v2.3 USLT encoding {enc}: the text in UTF-8 ({got!r})')
    gbk = '[00:01.00]七色\n[00:02.00]黄昏'.encode('gbk')
    got, raw, _ = emb_read(m, '/mnt/mmc/e0.mp3', id3_tag(3, [id3_frame(3, b'USLT', uslt(0, gbk))]))
    expect(got == gbk and raw == 1, f'encoding 0 that reads as GBK: bytes as-is, marked raw ({got!r})')
    for text in ('café', 'naïve\ncafé au lait', 'Señor, ¿dónde está?\nÀ bientôt', 'ÿ'):
        got, raw, _ = emb_read(m, '/mnt/mmc/l1.mp3', id3_tag(3, [id3_frame(3, b'USLT', uslt(0, text))]))
        expect(got == text.encode() and raw == 0, f'encoding 0 Latin-1 {text!r}: decoded to UTF-8 ({got!r}, raw {raw})')
    got, raw, _ = emb_read(m, '/mnt/mmc/u0.mp3', id3_tag(3, [id3_frame(3, b'USLT', uslt(0, EMB_SONG.encode()))]))
    expect(got == want and raw == 0, f'encoding 0 holding valid UTF-8: kept, not raw ({got!r}, raw {raw})')
    for enc, desc in ((1, 'd' * 100), (3, 'd' * 70000), (0, 'd' * 70000)):
        lines = [f'[00:{i % 60:02d}.00]{"x" if enc == 1 else "行"} {i:05d}' for i in range(8000)]
        text = '\n'.join(lines) if enc else '\n'.join(lines).encode('gbk')
        full = '\n'.join(lines).encode('utf-8' if enc else 'gbk')
        assert len(uslt(enc, text, desc=desc)) > 2 * 65536 + 64
        got, raw, _ = emb_read(m, '/mnt/mmc/cut.mp3', id3_tag(3, [id3_frame(3, b'USLT', uslt(enc, text, desc=desc))]))
        expect(got and len(got) < 65536 and full.startswith(got + b'\n') and raw == (enc == 0), f'encoding {enc} frame cut by read limit: whole lines only ({len(got or b"")} bytes)')
    got, raw, _ = emb_read(m, '/mnt/mmc/emoji.mp3', id3_tag(3, [id3_frame(3, b'USLT', uslt(1, 'a \U0001f3b5 b\r\nc\rd\r\n\r\n'))]))
    expect(got == 'a \U0001f3b5 b\nc\nd'.encode(), f'UTF-16 pairs become one char; CR LF and CR -> \\n; trailing blanks dropped ({got!r})')
    long = '\n'.join(f'[00:{i:02d}.00]ÿ line {i}' for i in range(20))
    body = uslt(1, long)
    fr = b'USLT' + syncsafe(len(unsync(body)) + 4) + b'\0\x03' + syncsafe(len(body)) + unsync(body)
    got, _, _ = emb_read(m, '/mnt/mmc/v4.mp3', id3_tag(4, [id3_frame(4, b'TIT2', b'\3T'), fr], flags=0))
    expect(got == long.encode(), f'ID3v2.4: syncsafe size, unsynchronised frame ({got[:40]!r})')
    ext = syncsafe(6) + b'\x01\x00'
    got, _, _ = emb_read(m, '/mnt/mmc/v4x.mp3', id3_tag(4, None, flags=0x40, raw_body=ext + id3_frame(4, b'USLT', uslt(3, EMB_SONG)) + bytes(20)))
    expect(got == want, f'ID3v2.4 extended header skipped ({got!r})')
    frames = id3_frame(3, b'APIC', APIC[:20000]) + id3_frame(3, b'USLT', uslt(1, 'ÿÿ ' + EMB_SONG))
    got, _, _ = emb_read(m, '/mnt/mmc/v3u.mp3', id3_tag(3, None, flags=0x80, raw_body=unsync(frames)))
    expect(got == ('ÿÿ ' + EMB_SONG).rstrip('\n').encode(), f'ID3v2.3 unsynchronised tag ({got[:30]!r})')
    got, _, _ = emb_read(m, '/mnt/mmc/v3x.mp3', id3_tag(3, None, flags=0x40, raw_body=(6).to_bytes(4, 'big') + bytes(6) + id3_frame(3, b'USLT', uslt(3, EMB_SONG))))
    expect(got == want, f'ID3v2.3 extended header skipped ({got!r})')
    got, _, _ = emb_read(m, '/mnt/mmc/v2.mp3', id3_tag(2, [id3_frame(2, b'TT2', b'\0T'), id3_frame(2, b'ULT', uslt(0, b'plain words\nmore'))]))
    expect(got == b'plain words\nmore', f'ID3v2.2 ULT ({got!r})')
    got, _, reads = emb_read(m, '/mnt/mmc/apic.mp3', id3_tag(3, [id3_frame(3, b'APIC', APIC), id3_frame(3, b'USLT', uslt(3, EMB_SONG))]) + bytes(1000))
    expect(got == want and reads <= 6, f'300 KB cover before USLT passed with lseek ({reads} reads)')
    got, _, _ = emb_read(m, '/mnt/mmc/skip.mp3', id3_tag(3, [id3_frame(3, b'USLT', uslt(3, 'zipped'), flags=0x80), id3_frame(3, b'USLT', uslt(3, ' \n ')), id3_frame(3, b'USLT', uslt(3, EMB_SONG))]))
    expect(got == want, f'compressed and blank USLT frames skipped ({got!r})')
    pic = b'\0\0\0\3' + bytes(200000)
    for name, keys in (('LYRICS', b'lyrics='), ('UNSYNCEDLYRICS', b'UnsyncedLyrics=')):
        got, _, reads = emb_read(m, f'/mnt/mmc/{name}.flac', flac_file([(0, bytes(34)), (6, pic), (4, vorbis([b'TITLE=x', b'ARTIST=y', keys + want]))]))
        expect(got == want and reads <= 16, f'FLAC {name} after PICTURE block ({got!r}, {reads} reads)')
    got, _, _ = emb_read(m, '/mnt/mmc/id3.flac', id3_tag(3, [id3_frame(3, b'TIT2', b'\3T')]) + flac_file([(0, bytes(34)), (4, vorbis([b'LYRICS=' + want]))]))
    expect(got == want, f'FLAC behind ID3v2 tag ({got!r})')
    got, _, _ = emb_read(m, '/mnt/mmc/none.flac', flac_file([(0, bytes(34)), (4, vorbis([b'TITLE=x', b'LYRICIST=z']))]))
    expect(got is None, 'FLAC without lyrics comment: none (LYRICIST is not LYRICS)')
    got, _, reads = emb_read(m, '/mnt/mmc/a.m4a', m4a_file(want))
    expect(got == want and reads <= 16, f'M4A (c)lyr with moov after mdat ({got!r}, {reads} reads)')
    got, _, _ = emb_read(m, '/mnt/mmc/q.m4a', m4a_file(want, qt_meta=True))
    expect(got == want, 'M4A meta without version and flags')
    got, _, _ = emb_read(m, '/mnt/mmc/u.m4a', m4a_file(EMB_SONG.encode('utf-16-be'), kind=2))
    expect(got == want, 'M4A data of type 2 (UTF-16BE)')
    big = ''.join(f'[{i // 6000:02d}:{i // 100 % 60:02d}.{i % 100:02d}]line {i}\n' for i in range(4000))
    assert len(big) > 70000
    got, _, _ = emb_read(m, '/mnt/mmc/big.mp3', id3_tag(3, [id3_frame(3, b'USLT', uslt(3, big))]))
    expect(got and len(got) <= 65536 and big.encode().startswith(got + b'\n') and len(got) > 65000, f'over 64 KB: cut at last line break ({len(got or b"")} bytes)')
    for name, data in (('frame past tag', id3_tag(3, None, raw_body=b'USLT' + (10 ** 6).to_bytes(4, 'big') + b'\0\0' + uslt(3, EMB_SONG))),
                       ('truncated', id3_tag(3, [id3_frame(3, b'USLT', uslt(3, EMB_SONG))])[:30]),
                       ('bad frame id', id3_tag(3, None, raw_body=b'us\x01T' + (20).to_bytes(4, 'big') + bytes(30))),
                       ('flac block past file', b'fLaC' + bytes([4]) + (10 ** 6).to_bytes(3, 'big') + vorbis([b'LYRICS=x'])),
                       ('vorbis count', flac_file([(4, (3).to_bytes(4, 'little') + b'abc' + (0xffffffff).to_bytes(4, 'little') + (0xfffffff0).to_bytes(4, 'little') + b'LYRICS=x')])),
                       ('atom past parent', atom(b'ftyp', b'M4A ') + (0x7fffffff).to_bytes(4, 'big') + b'moov' + bytes(40)),
                       ('atom size 4', atom(b'ftyp', b'M4A ') + (4).to_bytes(4, 'big') + b'moov' + bytes(40)),
                       ('plain mp3', b'\xff\xfb\x90\x00' + bytes(4000))):
        got, _, _ = emb_read(m, '/mnt/mmc/bad.bin', data)
        expect(got is None, f'{name}: none ({got!r})')

    def hook(m, buf_path):
        buf = m.alloc(0x400); m.u.mem_write(buf, buf_path.encode() + b'\0')
        r = m.call(PSYMS['ly_lrc_access'], a0=buf, a1=4, count=200000000)
        return r if r < 0x80000000 else r - (1 << 32), m.read_cstr(buf)
    mp3 = id3_tag(3, [id3_frame(3, b'USLT', uslt(1, EMB_SONG))])
    m = PlainMachine()
    rec = m.record(path='/mnt/mmc/a/1.mp3'); m.setword(pod.DATA['PLAY_QUEUE'][0], m.new_deque([rec])); m.play_pos = 0
    m.fs['/mnt/mmc/a/1.mp3'] = mp3; m.fs['/mnt/mmc/a/1.LRC'] = b'[00:01.00]side\n'
    r, b = hook(m, '/mnt/mmc/a/1.LRC')
    expect(r == 0 and b == '/mnt/mmc/a/1.LRC' and not any(c[0] == 'open' for c in m.calls) and not m.opens(), f'a .LRC beside the track: untouched ({r}, {b})')
    del m.fs['/mnt/mmc/a/1.LRC']
    r, b = hook(m, '/mnt/mmc/a/1.LRC')
    expect(r == 0 and b == EMB_TMP and m.written.get(EMB_TMP) == b'\xef\xbb\xbf' + want and m.opens() == [(EMB_TMP, 'w')], f'no .LRC: written as UTF-8 with BOM to {EMB_TMP} ({r}, {b})')
    gbk = '[00:01.00]七色\n[00:02.00]黄昏'.encode('gbk')
    m.fs['/mnt/mmc/a/1.mp3'] = id3_tag(3, [id3_frame(3, b'USLT', uslt(0, gbk))])
    m.written.clear(); r, b = hook(m, '/mnt/mmc/a/1.LRC')
    expect(r == 0 and m.written.get(EMB_TMP) == gbk, f'GBK bytes written without BOM ({m.written.get(EMB_TMP)!r})')
    m.fs['/mnt/mmc/a/1.mp3'] = mp3
    m.written.clear(); r, b = hook(m, '/mnt/mmc/a/1.LRC')
    m.fs[EMB_TMP] = m.written[EMB_TMP]
    f = m.lrc_open(EMB_TMP)
    expect(f and ('unlink', EMB_TMP) in m.calls and m.plain_n() == 0, f'hook 43 opens synced text and unlinks it ({m.calls[-3:]})')
    m.fs['/mnt/mmc/a/1.mp3'] = id3_tag(3, [id3_frame(3, b'USLT', uslt(3, 'one\ntwo\n\nthree'))])
    m.written.clear(); r, b = hook(m, '/mnt/mmc/a/1.LRC')
    m.fs[EMB_TMP] = m.written.get(EMB_TMP, b'')
    f = m.lrc_open(EMB_TMP)
    expect(r == 0 and f and m.plain_n() == 4 and m.written.get(LRC_TMP, b'').startswith(b'[00:00.00]one\n') and ('unlink', EMB_TMP) in m.calls, f'plain embedded lyrics: timed copy ({m.plain_n()})')
    r, b = hook(m, '/mnt/mmc/a/1.LRC')
    m.fs['/mnt/mmc/a/1.LRC'] = b'[00:01.00]side\n'
    r, b = hook(m, '/mnt/mmc/a/1.LRC')
    expect(r == 0 and b == '/mnt/mmc/a/1.LRC' and ('unlink', EMB_TMP) in m.calls, 'leftover temp file unlinked at next call')
    del m.fs['/mnt/mmc/a/1.LRC']
    for name, setup in (('nothing embedded', lambda m, rec: m.fs.__setitem__('/mnt/mmc/a/1.mp3', b'\xff\xfb' + bytes(3000))),
                        ('a CUE track', lambda m, rec: m.setword(rec + O['REC_CUE_END'], 180000)),
                        ('no track', lambda m, rec: setattr(m, 'play_pos', -1)),
                        ('the kill switch', lambda m, rec: m.present.add('/mnt/mmc/m1plus-off')),
                        ('the write fails', lambda m, rec: m.fail.add(('fopen', EMB_TMP)))):
        m = PlainMachine()
        rec = m.record(path='/mnt/mmc/a/1.mp3'); m.setword(pod.DATA['PLAY_QUEUE'][0], m.new_deque([rec])); m.play_pos = 0; m.fs['/mnt/mmc/a/1.mp3'] = mp3
        setup(m, rec)
        r, b = hook(m, '/mnt/mmc/a/1.LRC')
        expect(r == -1 and b == '/mnt/mmc/a/1.LRC' and EMB_TMP not in m.written, f'{name}: -1, buffer untouched ({r}, {b})')
        if name in ('a CUE track', 'the kill switch', 'no track'):
            expect(not any(c[0] == 'open' for c in m.calls), f'{name}: audio file not opened')


SECTIONS = [embedded_tests, plain_tests, asset_tests, size_tests, size_setting_tests, follow_tests, dots_tests, words_tests, face_tests, wrap_tests, overflow_tests, font_tests]
