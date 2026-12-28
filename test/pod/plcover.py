"""The generated playlist covers (patch/plcover.c, patch/dmart.h, tools/pod_plcover.py, docs/modules/plcover.md).

The compiled plc_art runs under Unicorn on a bare machine (no widget, no stock call: it is a pure function of the tones) against the integer model, pixel for
pixel. The checks:
  tables   patch/offsets.inc PLC_* and the two tables of patch/plcover.c against the Python model
  art      the five styles in C against pod_plcover.art over palettes (warm, blue, green, grey, one tone, no tone), sides (52, 144, 160 and odd ones) and seeds
  look     every pixel opaque and RGB565 expanded, the styles and the seeds differ, a style or side out of range draws nothing, nothing is written past the bitmap
  cost     (PERF=1) the instructions a pixel takes in each style
  file     the stored choice (patch/plcover.c plc_get, tools/pod_plcover.py parse / dump): the model's round trip, every kind of bad line, the reader of the C against the model, the cap, no card
  api      plc_set / plc_get / plc_rename / plc_forget against the model: the file after each call, the seed made once, a stale id, a failing write, a full file
  name     the cover-size threshold keeping list rows out and cover tiles in (LVGL drawing is tested in test/pod/lvgl.py and test/pod/lvextra_pages.py)"""
import os, re, struct
from harness import *   # noqa: F401,F403  (test/patch.py initialises the harness before loading a module)
import pod_plcover as P

REGION, SIZE = 0x30000000, 0x100000
OUT = REGION + 0x100000
PALETTES = [('warm', [(190, 140, 60), (170, 90, 80), (70, 110, 190)]), ('blue', [(70, 110, 190), (50, 90, 170), (110, 130, 150), (60, 40, 110)]),
            ('green', [(90, 160, 110), (190, 140, 60)]), ('grey', [(120, 120, 120), (60, 60, 60)]), ('one', [(170, 90, 80)]), ('none', []),
            ('dark', [(10, 10, 12), (20, 20, 30)]), ('pale', [(250, 245, 235), (255, 255, 255), (240, 240, 250)])]


def word(rgb): return 0xff000000 | rgb[0] | rgb[1] << 8 | rgb[2] << 16


class Plc:
    """plc_art on a bare machine: the tones at the end of one mapped region and the bitmap at the end of another (an unmapped page follows each: a read or write past either faults)."""
    def __init__(self, count=False):
        self.m = Machine()
        if count: self.m.count()
        for base in (REGION, OUT): self.m.u.mem_map(base, SIZE)

    def draw(self, style, tones, seed, side, nt=None, fill=0xdeadbeef):
        m = self.m
        nt = len(tones) if nt is None else nt
        ta = REGION + SIZE - 4 * max(nt, 1)
        m.u.mem_write(ta, b''.join(struct.pack('<I', word(t)) for t in tones[:nt]) or bytes(4))
        oa = OUT + SIZE - 4 * side * side
        m.u.mem_write(oa, struct.pack('<I', fill) * (side * side))
        m.setword(STACK + 16, nt); m.setword(STACK + 20, seed)
        m.call(PSYMS['plc_art'], a0=oa, a1=side, a2=style, a3=ta, count=1 << 40)
        return list(struct.unpack(f'<{side * side}I', bytes(m.u.mem_read(oa, 4 * side * side))))


def words_of(rows): return [word(px) for row in rows for px in row]


def tables_tests(ctx):
    """The numbers the C and the model share."""
    expect = ctx.expect
    names = [n for n in dir(P) if n.startswith('PLC_')]
    bad = [n for n in names if O[n] != getattr(P, n)]
    expect(len(names) >= 20 and not bad, f'patch/offsets.inc PLC_* equal the model\'s ({len(names)} numbers; differing: {bad})')
    expect({n for n in O if n.startswith('PLC_')} == set(names), 'and every PLC_ define of the header is in the model, and the other way round')
    src = open(os.path.join(ROOT, 'patch', 'plcover.c')).read()
    for tab, want in (('plc_atan', P.ATAN), ('plc_rays', P.RAYS)):
        mm = re.search(r'static const unsigned short ' + tab + r'\[(\d+)\] = \{(.*?)\};', src, re.S)
        have = [int(v) for v in re.findall(r'\d+', mm.group(2))] if mm else []
        expect(mm and int(mm.group(1)) == len(want) and have == want, f'the table {tab} of patch/plcover.c is the model\'s (pod_plcover.py --c-tables prints it)')
    expect(P.STRIPE_LEVELS == tuple(int(v) for v in re.search(r'plc_levels\[5\] = \{(.*?)\}', src).group(1).split(',')), 'the Stripes step heights of the C equal the model\'s')
    expect(P.GREY == int(re.search(r'PLC_GREY (0xff[0-9a-f]{6})u', open(os.path.join(ROOT, 'patch', 'plcover.h')).read()).group(1), 16) & 0xffffff, 'the no-tone grey of the header is the model\'s')


def art_tests(ctx):
    """plc_art against pod_plcover.art, pixel for pixel."""
    expect = ctx.expect
    t = Plc()
    bad, n = [], 0
    cases = [(side, pal) for side in (52, 53, 7) for pal in PALETTES] + [(side, pal) for side in (144, 160, 97) for pal in PALETTES[:6:2] + PALETTES[5:]]
    for k, (side, (name, tones)) in enumerate(cases):
        for style in range(P.SOLID, P.BAND + 1):
            seed = (0x0badf00d * (k + 1) + style) & 0xffffffff if k % 4 else 0
            got = t.draw(style, tones, seed, side)
            n += 1
            if got != words_of(P.art(style, tones, seed, side)): bad.append((P.NAMES[style], side, name, seed))
    expect(not bad, f'plc_art equals the model on {n} renders (5 styles, {len(PALETTES)} palettes, sides 7, 52, 53, 97, 144, 160, seeds): {bad[:6]}')
    got = t.draw(P.MESH, PALETTES[0][1] * 2, 5, 52, nt=6)
    expect(got == words_of(P.art(P.MESH, PALETTES[0][1] * 2, 5, 52)), 'Mesh takes the first four of more tones (as the Daily Mix does)')
    got = t.draw(P.SUNBURST, PALETTES[0][1], 1, P.PLC_MAX)
    expect(got == words_of(P.art(P.SUNBURST, PALETTES[0][1], 1, P.PLC_MAX)), f'the largest side ({P.PLC_MAX}) too')


def look_tests(ctx):
    """What any caller can rely on."""
    expect = ctx.expect
    t = Plc()
    side = 52
    tones = PALETTES[0][1]
    imgs = {s: t.draw(s, tones, 7, side) for s in range(P.SOLID, P.BAND + 1)}
    ok565 = lambda v: v >> 24 == 255 and all((c & 7) == (c >> 5) if i != 1 else (c & 3) == (c >> 6) for i, c in enumerate((v & 255, v >> 8 & 255, v >> 16 & 255)))
    expect(all(ok565(v) for im in imgs.values() for v in im), 'every pixel is opaque and an RGB565 value expanded to 8 bits')
    expect(len({tuple(im) for im in imgs.values()}) == 5, 'the five styles differ')
    expect(t.draw(P.MESH, tones, 8, side) != imgs[P.MESH] and t.draw(P.SUNBURST, tones, 8, side) == imgs[P.SUNBURST], 'the seed shapes Mesh and only Mesh')
    expect(t.draw(P.BAND, [], 0, side) == t.draw(P.BAND, [(0x78, 0x78, 0x78)], 0, side), 'no tone is the grey 0x787878')
    expect(t.draw(P.SOLID, tones[:1], 0, side) == t.draw(P.SOLID, tones, 0, side), 'every style but Mesh draws from the first tone only')
    expect(t.draw(P.BAND, [(0x40, 0x80, 0xc0)], 0, side)[:3] != t.draw(P.BAND, [(0xc0, 0x80, 0x40)], 0, side)[:3], 'another tone, another colour')
    fill = 0xdeadbeef
    for style, sd in ((P.ALBUMS, side), (6, side), (-1, side), (P.SOLID, 0), (P.SOLID, P.PLC_MAX + 1), (P.SOLID, -3)):
        n = side * side
        oa = OUT + SIZE - 4 * n
        t.m.u.mem_write(oa, struct.pack('<I', fill) * n)
        t.m.setword(STACK + 16, 3); t.m.setword(STACK + 20, 1)
        t.m.u.mem_write(REGION + SIZE - 12, b'\0' * 12)
        t.m.call(PSYMS['plc_art'], a0=oa, a1=sd, a2=style, a3=REGION + SIZE - 12, count=1 << 40)
        expect(bytes(t.m.u.mem_read(oa, 4 * n)) == struct.pack('<I', fill) * n, f'style {style}, side {sd}: nothing is drawn')
    for style in range(P.SOLID, P.BAND + 1):
        want = P.art(style, tones, 1, 5)
        expect(t.draw(style, tones, 1, 5) == words_of(want), f'{P.NAMES[style]}: a 5 px side draws and stays inside its bitmap')


def cost_tests(ctx):
    """Instructions a pixel takes (PERF=1)."""
    expect = ctx.expect
    if not PERF: return
    t = Plc(count=True)
    side = 160
    line = []
    for style in range(P.SOLID, P.BAND + 1):
        t.draw(style, PALETTES[0][1], 3, side)
        per = t.m.icount // (side * side)
        line.append(f'{P.NAMES[style]} {per}')
        expect(per < 700, f'{P.NAMES[style]} stays under 700 instructions a pixel ({per})')
    print('  (plcover, instructions a pixel at 160 px: ' + ', '.join(line) + ')')




# ---------------------------------------------------------------------------------------------------------------------------------------------------------
# The stored choice
PLC = '/mnt/mmc/.m1plus/playlist-covers'
TONES = [(190, 140, 60), (70, 110, 190), (90, 160, 110)]
HEX = lambda t: '%02x%02x%02x' % t


def E(pid, style=P.SUNBURST, tones=TONES[:2], name='Road Trip', flags=0, seed=0x1234abcd): return (pid, style, flags, seed, tuple(tones), name)


class FM(Machine):
    COUNT = PERF


def fm(data=None):
    m = FM()
    if data is not None: m.fs[PLC] = data
    return m


def get(m, pid, name):
    """plc_get: None, or (style, flags, seed, tones, sig) from the plc_t it fills."""
    out = m.alloc(40)
    m.u.mem_write(out, b'\xee' * 40)
    r = m.call(PSYMS['plc_get'], a0=pid, a1=m.cstr(name), a2=out, count=40000000)
    if not r: return None
    st, fl, sd, nt, t0, t1, t2, sig = struct.unpack('<8I', bytes(m.u.mem_read(out, 32)))
    tw = [t0, t1, t2][:nt]
    return st, fl, sd, [(w & 255, w >> 8 & 255, w >> 16 & 255) for w in tw], sig, [w >> 24 for w in tw]


def tones_arg(m, tones):
    a = m.alloc(16)
    m.u.mem_write(a, struct.pack('<4I', *([word(t) for t in tones] + [0] * 4)[:4]))
    return a


def setc(m, pid, name, style, flags=0, tones=()):
    """plc_set; its answer as a signed number (the tones and their count are the 5th and 6th argument, on the stack)."""
    m.setword(STACK + 16, tones_arg(m, tones)); m.setword(STACK + 20, len(tones))
    r = m.call(PSYMS['plc_set'], a0=pid, a1=m.cstr(name), a2=style, a3=flags, count=40000000)
    return r - (1 << 32) if r >> 31 else r


def read_back(m, pid, name):
    """What plc_get says about a playlist, as the model's entry (None for none)."""
    g = get(m, pid, name)
    return None if g is None else (pid, g[0], g[1], g[2], tuple(g[3]), name)


def file_tests(ctx):
    """The file model, and the reader of the C against it."""
    expect = ctx.expect
    good = [E(3, P.SOLID, TONES[:1], 'Late Night'), E(7), E(12, P.MESH, TONES, 'Mix \u00e9\u4e2d', flags=1, seed=1), E(40, P.BAND, (), 'No tones', flags=0x81, seed=0), E(2147483647, P.STRIPES, TONES[:3], 'Big id')]
    data = P.dump(good)
    expect(P.parse(data) == good and P.parse(P.MAGIC) == [] and P.parse(b'') == [] and data.startswith(b'M1PC1\n') and data.count(b'\n') == 6, 'the model round-trips a list (tones 0..3, flags, UTF-8 names); the bare header is an empty list')
    expect(data.split(b'\n')[2] == b'7\t3\t0\t1234abcd\tbe8c3c 466ebe\tRoad Trip' and data.split(b'\n')[3].startswith(b'12\t2\t1\t00000001\tbe8c3c 466ebe 5aa06e\t'),
           'a line is id, style, flags in hex, the seed in 8 hex digits, the tones as rrggbb, the name, tab separated')
    base = [E(7), E(8, P.BAND, (), 'Second')]
    L = lambda e: P.line(e).encode()
    bad = {'id sign': b'-1\t3\t0\t00000001\t\tx\n', 'id zero pad': b'07\t3\t0\t00000001\t\tx\n', 'id too big': b'2147483648\t3\t0\t00000001\t\tx\n', 'id 11 digits': b'10000000000\t3\t0\t00000001\t\tx\n',
           'style 0': b'5\t0\t0\t00000001\t\tx\n', 'style 6': b'5\t6\t0\t00000001\t\tx\n', 'style 2 digits': b'5\t10\t0\t00000001\t\tx\n', 'flags empty': b'5\t3\t\t00000001\t\tx\n',
           'flags upper': b'5\t3\tA\t00000001\t\tx\n', 'flags zero pad': b'5\t3\t01\t00000001\t\tx\n', 'flags three': b'5\t3\t100\t00000001\t\tx\n', 'seed short': b'5\t3\t0\t0001\t\tx\n',
           'seed upper': b'5\t3\t0\t0000000A\t\tx\n', 'seed long': b'5\t3\t0\t000000001\t\tx\n', 'four tones': b'5\t3\t0\t00000001\taaaaaa bbbbbb cccccc dddddd\tx\n', 'tone upper': b'5\t3\t0\t00000001\tAAAAAA\tx\n',
           'tone short': b'5\t3\t0\t00000001\taaaaa\tx\n', 'tone comma': b'5\t3\t0\t00000001\taaaaaa,bbbbbb\tx\n', 'trailing space': b'5\t3\t0\t00000001\taaaaaa \tx\n', 'double space': b'5\t3\t0\t00000001\taaaaaa  bbbbbb\tx\n',
           'empty name': b'5\t3\t0\t00000001\t\t\n', 'control in name': b'5\t3\t0\t00000001\t\ta\x01b\n', 'long name': b'5\t3\t0\t00000001\t\t' + b'n' * 64 + b'\n', 'missing field': b'5\t3\t0\t00000001\tx\n',
           'extra field': b'5\t3\t0\t00000001\t\tx\tz\n', 'cr': b'5\t3\t0\t00000001\t\tx\r\n', 'blank line': b'\n', 'duplicate id': L(base[0]) + b'7\t4\t0\t00000002\t\tOther\n'}
    m = fm()
    for k, line in bad.items():
        m.fs[PLC] = P.MAGIC + L(base[0]) + line + L(base[1])
        want = [e for e in P.parse(m.fs[PLC])]
        got = [read_back(m, e[0], e[5]) for e in base]
        expect(want == base and got == base and (k == 'duplicate id' or read_back(m, 5, 'x') is None), f'a bad line ({k}) is dropped and the lines around it are read (model {len(want)}, C {[g is not None for g in got]})')
    m.fs[PLC] = P.MAGIC + L(base[0]) + L(base[1])[:-1]
    expect(P.parse(m.fs[PLC]) == base[:1] and read_back(m, 7, 'Road Trip') == base[0] and read_back(m, 8, 'Second') is None, 'a last line with no newline is dropped')
    ok = {'name 63 bytes': b'5\t3\t0\t00000001\t\t' + b'n' * 63 + b'\n', 'ff flags': b'5\t3\tff\t00000001\t\tx\n', 'id 0': b'0\t3\t0\t00000001\t\tx\n'}
    for k, line in ok.items():
        e = P.parse(P.MAGIC + line)
        nm = ('n' * 63) if 'name' in k else 'x'
        m.fs[PLC] = P.MAGIC + line
        expect(len(e) == 1 and read_back(m, e[0][0], nm) == e[0], f'{k}: read')
    for k, d in {'magic': b'M1PC2\n' + data[6:], 'no magic': data[6:], 'header only': P.MAGIC, 'empty': b'', 'cut header': data[:4], 'too big': P.MAGIC + L(E(1)) * 200 + b'\n' * P.FILE_MAX}.items():
        m.fs[PLC] = d
        expect(P.parse(d) == [] and all(read_back(m, e[0], e[5]) is None for e in good + [E(1)]), f'{k}: no covers')
    for e in good:
        m.fs[PLC] = data
        g = get(m, e[0], e[5])
        expect(g and (g[0], g[1], g[2], g[3]) == (e[1], e[2], e[3], list(e[4])) and all(a == 255 for a in g[5]) and g[4] not in (0,) , f'plc_get of {e[5]!r}: the style, flags, seed, tones (opaque words 0xffBBGGRR) as the file says')
    m.fs[PLC] = data
    sigs = [get(m, e[0], e[5])[4] for e in good]
    expect(len(set(sigs)) == len(good) and all(sigs) and [get(m, e[0], e[5])[4] for e in good] == sigs and sigs == [P.sig(e[1], e[2], e[3], e[4]) for e in good], 'the sig is the model\'s hash of style, flags, seed and tones (never 0); every cover has its own')
    expect(read_back(m, 7, 'Road Trip ') is None and read_back(m, 7, 'road trip') is None and read_back(m, 8, 'Road Trip') is None and read_back(m, 7, '') is None and read_back(m, -1, 'Road Trip') is None,
           'a playlist is its id and its exact name: another name (a replacement playlist reusing the id), another id, an empty name or a negative id has no cover')
    expect(get(m, 7, 'Road Trip') and m.call(PSYMS['plc_get'], a0=7, a1=m.cstr('Road Trip'), a2=0, count=40000000) == 1, 'plc_get without an out pointer only answers')
    lines = [E(i, P.SOLID, TONES[:1], f'P{i}') for i in range(1, 503)]
    m.fs[PLC] = P.dump(lines)
    got = [read_back(m, e[0], e[5]) is not None for e in lines]
    expect(got == [True] * 500 + [False] * 2 and len(P.parse(m.fs[PLC])) == 500, 'at most PL_MAX (500) covers are read: the first 500 lines')
    m.card_mounted = False
    m.fs[PLC] = data
    expect(read_back(m, 7, 'Road Trip') is None, 'no card: no covers')
    m.card_mounted = True
    expect(read_back(m, 7, 'Road Trip') == E(7)[:5] + ('Road Trip',) or read_back(m, 7, 'Road Trip') is not None, 'and with the card back they are there again')
    m.fs[PLC] = data
    expect(read_back(m, 7, 'Road Trip') is not None and (m.fs.__setitem__(PLC, P.dump([E(7, P.BAND, (), 'Road Trip')])) or True) and read_back(m, 7, 'Road Trip')[1] == P.BAND,
           'the file is read again after it changed (its state follows its text: harness stat_fs)')


def api_tests(ctx):
    """plc_set / plc_get / plc_rename / plc_forget against the model."""
    expect = ctx.expect
    TMP = PLC + '.tmp'
    m = fm()
    expect(read_back(m, 7, 'Road Trip') is None and PLC not in m.fs, 'no file: no cover, nothing written by a read')
    r = setc(m, 7, 'Road Trip', P.SUNBURST, 0, TONES[:2])
    want = [(7, P.SUNBURST, 0, P.make_seed(7, 'Road Trip'), tuple(TONES[:2]), 'Road Trip')]
    expect(r == 0 and m.fs[PLC] == P.dump(want) and TMP not in m.fs and read_back(m, 7, 'Road Trip') == want[0], f'the first set writes the file (atomically): the seed made from the id and the name ({r}, {m.fs.get(PLC)})')
    seed = want[0][3]
    expect(seed and P.make_seed(8, 'Road Trip') != seed and P.make_seed(7, 'Road Trips') != seed, 'the seed depends on the id and the name, never 0')
    expect(setc(m, 7, 'Road Trip', P.MESH, 1, TONES) == 0 and P.parse(m.fs[PLC]) == [(7, P.MESH, 1, seed, tuple(TONES), 'Road Trip')], 'set again: the style, flags and tones change; the seed is kept')
    expect(setc(m, 3, 'Late Night', P.SOLID, 0, ()) == 0 and [e[0] for e in P.parse(m.fs[PLC])] == [7, 3] and P.parse(m.fs[PLC])[1][4] == (), 'a second playlist goes to the end; no tones is a line with an empty tone field')
    expect(setc(m, 3, 'Late Night', P.BAND, 0xff, TONES * 2) == 0 and P.parse(m.fs[PLC])[1][4] == tuple(TONES) and P.parse(m.fs[PLC])[1][2] == 0xff, 'more than three tones: the first three; flags are one byte')
    expect(setc(m, 3, 'Late Night', P.BAND, 0x1ff, TONES[:1]) == 0 and P.parse(m.fs[PLC])[1][2] == 0xff, 'flags beyond a byte are cut to it')
    before = m.fs[PLC]
    expect(setc(m, 3, 'Late Night', 6, 0, ()) == -1 and setc(m, 3, 'Late Night', -1, 0, ()) == -1 and setc(m, 3, '', P.SOLID, 0, ()) == -1 and setc(m, -1, 'x', P.SOLID, 0, ()) == -1 and m.fs[PLC] == before,
           'a style out of range, an empty name or a negative id: -1, nothing written')
    expect(setc(m, 7, 'Other Name', P.SOLID, 0, TONES[:1]) == 0 and [(e[0], e[5]) for e in P.parse(m.fs[PLC])] == [(3, 'Late Night'), (7, 'Other Name')] and read_back(m, 7, 'Road Trip') is None,
           'a stale entry of the same id under another name (the id was reused) is replaced')
    expect(setc(m, 7, 'Other Name', P.ALBUMS, 0, ()) == 0 and [e[0] for e in P.parse(m.fs[PLC])] == [3] and read_back(m, 7, 'Other Name') is None, 'style 0 (Albums) removes the entry')
    before = m.fs[PLC]
    expect(setc(m, 7, 'Other Name', P.ALBUMS, 0, ()) == 0 and setc(m, 3, 'Late', P.ALBUMS, 0, ()) == 0 and m.fs[PLC] == before and m.fs.get(TMP) is None, 'removing what is not there (or under another name) writes nothing')
    # a long or odd name
    nm = 'x' * 70
    setc(m, 20, nm, P.SOLID, 0, ()); setc(m, 21, 'a\tb\x01c', P.SOLID, 0, ())
    got = {e[0]: e[5] for e in P.parse(m.fs[PLC])}
    expect(got.get(20) == 'x' * 63 and got.get(21) == 'a b c' and read_back(m, 20, nm) is not None and read_back(m, 21, 'a\tb\x01c') is not None, f'a name is kept as the pins keep it: cut at 63 bytes, control bytes as spaces ({got})')
    u = '\u4e2d' * 30
    setc(m, 22, u, P.SOLID, 0, ())
    cut = {e[0]: e[5] for e in P.parse(m.fs[PLC])}.get(22)
    expect(cut == '\u4e2d' * 21 and read_back(m, 22, u) is not None, 'a cut never splits a UTF-8 character')
    # rename and forget
    m = fm(P.dump([E(3, P.SOLID, TONES[:1], 'Late Night'), E(7, P.MESH, TONES, 'Road Trip', seed=0x55)]))
    rn = lambda pid, old, new: m.call(PSYMS['plc_rename'], a0=pid, a1=m.cstr(old), a2=m.cstr(new), count=40000000)
    fg = lambda pid, name: m.call(PSYMS['plc_forget'], a0=pid, a1=m.cstr(name), count=40000000)
    expect(rn(7, 'Road Trip', 'Drive') == 1 and P.parse(m.fs[PLC]) == [E(3, P.SOLID, TONES[:1], 'Late Night'), E(7, P.MESH, TONES, 'Drive', seed=0x55)] and read_back(m, 7, 'Drive')[1:4] == (P.MESH, 0, 0x55), 'rename: the entry follows with its style, tones and seed')
    sig0 = get(m, 7, 'Drive')[4]
    rn(7, 'Drive', 'Drive 2')
    expect(get(m, 7, 'Drive 2')[4] == sig0, 'a rename keeps the cover\'s sig (the pictures of the tiles stay)')
    before = m.fs[PLC]
    expect(rn(7, 'Nope', 'X') == 0 and rn(9, 'Drive 2', 'X') == 0 and rn(7, 'Drive 2', '') == 0 and rn(-1, 'a', 'b') == 0 and m.fs[PLC] == before, 'renaming what has no cover (another name, another id) or to an empty name does nothing')
    expect(fg(7, 'Drive') == 0 and fg(9, 'Drive 2') == 0 and m.fs[PLC] == before, 'forgetting another name or id does nothing')
    expect(fg(7, 'Drive 2') == 1 and P.parse(m.fs[PLC]) == [E(3, P.SOLID, TONES[:1], 'Late Night')] and fg(3, 'Late Night') == 1 and m.fs[PLC] == P.MAGIC and P.parse(m.fs[PLC]) == [], 'forget removes the entry; the last one leaves the header alone')
    expect(setc(m, 4, 'Again', P.STRIPES, 0, TONES[:1]) == 0 and len(P.parse(m.fs[PLC])) == 1, 'and a header-only file takes a cover again')
    # no card, a failing write, the caps
    m = fm(P.dump([E(7)])); m.card_mounted = False
    expect(setc(m, 3, 'Late', P.SOLID, 0, ()) == -1 and m.fs[PLC] == P.dump([E(7)]) and fg(7, 'Road Trip') == 0 and rn(7, 'Road Trip', 'X') == 0, 'no card: set answers -1, forget and rename 0, nothing is written')
    m = fm(P.dump([E(7)])); m.fail.add(('rename', PLC))
    expect(setc(m, 3, 'Late', P.SOLID, 0, ()) == -1 and m.fs[PLC] == P.dump([E(7)]) and read_back(m, 3, 'Late') is None and read_back(m, 7, 'Road Trip') is not None, 'a write that fails: -1, the file and what is read from it are as they were')
    expect(rn(7, 'Road Trip', 'X') == 0 and fg(7, 'Road Trip') == 0 and read_back(m, 7, 'Road Trip') is not None and read_back(m, 7, 'X') is None, 'a failing rename and forget answer 0 and change nothing')
    m.fail.clear()
    expect(setc(m, 3, 'Late', P.SOLID, 0, ()) == 0 and len(P.parse(m.fs[PLC])) == 2, 'and the same call works once the card writes again')
    m = fm(P.dump([E(i, P.SOLID, (), f'P{i}') for i in range(1, 501)]))
    expect(setc(m, 900, 'One too many', P.SOLID, 0, ()) == -1 and len(P.parse(m.fs[PLC])) == 500, 'a 501st cover is refused')
    expect(setc(m, 50, 'P50', P.BAND, 0, ()) == 0 and len(P.parse(m.fs[PLC])) == 500 and P.find(P.parse(m.fs[PLC]), 50, 'P50')[1] == P.BAND, 'but a cover that is there can change at 500')
    m = fm(P.dump([E(999999000 + i, P.SOLID, TONES, 'n' * 63) for i in range(1, 500)]))
    expect(len(m.fs[PLC]) < P.FILE_MAX and setc(m, 999999500, 'n' * 63, P.SOLID, 0, TONES) == 0 and len(m.fs[PLC]) <= P.FILE_MAX, 'a file of 500 of the longest lines fits its size cap')


def name_tests(ctx):
    """Name on Cover threshold: keeps the 52 px list rows out and every cover tile in (LVGL rendering: test/pod/lvgl.py, test/pod/lvextra_pages.py)."""
    expect = ctx.expect
    COVER, LART, PHC, PIN = O['GRID_COVER'], O['LIST_ART'], O['PH_COVER'], O['PIN_COVER']
    expect(LART < 64 <= min(O['PLP_T'], PIN, COVER, PHC), 'the threshold keeps the 52 px list rows out and every cover tile in')


SECTIONS = [tables_tests, art_tests, look_tests, cost_tests, file_tests, api_tests, name_tests]
