"""The Equalizer page (docs/modules/peq.md; patch/lvpeq.c, patch/lvgl/lvpeq_draw.c, patch/pcnet.c) in LVGL: Bass and Treble, the presets and their
   sheet, the editor's faders and bands, typed values, the Save question, the output switching under it, the keyboard across the
   pull-down; AutoEq's index parsing, search ranking, naming, install and failures, and its network worker."""
import os, struct
from urllib.parse import quote
from PIL import Image
from harness import *   # noqa: F401,F403
import pod

L = sibling('lvgl')
P = sibling('peq')
PCN = sibling('pcnet')
D = pod.DATA
BIG = 200000000
XX = os.path.join(WORK, 'rootfs', 'release', 'assets', 'default', 'raw', 'images', 'xx')
EQ_FLAG = D['EQ_FLAG'][0]
EQ_MODE = D['EQ_MODE'][0]
EQ_DIR = '/mnt/mmc/EQ'
EQ_STATE = '/mnt/data/m1plus/playback-eq'
AE_DIR = '/mnt/mmc/.m1plus/autoeq'
AE_INDEX = AE_DIR + '/index.md'
AE_PART = AE_DIR + '/index.part'
AE_STAMP = AE_DIR + '/updated'
AE_PRESET = AE_DIR + '/preset.part'
AE_BASE = 'https://raw.githubusercontent.com/jaakkopasanen/AutoEq/master/results/'
AE_DATA = os.path.join(ROOT, 'test', 'data', 'autoeq')
AE_INDEX_DATA = open(os.path.join(AE_DATA, 'INDEX.md'), 'rb').read()
AE_WALL = 1_800_000_000
AE_ENT = struct.Struct('<64s24s24sBB200s')   # lveq_ae_ent: name, src, tgt, form, tier, path
AE_PN = dict(PCN.PN, CANCELLED=12, CARDFULL=13, NOFEED=16)
AE_E = dict(IDLE=0, RUNNING=1, DONE=2, FAILED=3)
HD600 = 'oratory1990/over-ear/Sennheiser%20HD%20600'
HD600_CRINACLE = 'crinacle/GRAS%2043AG-7%20over-ear/Sennheiser%20HD%20600'
HD600_RTINGS = 'Rtings/Bruel%20&%20Kjaer%205128%20over-ear/Sennheiser%20HD%20600'
LVK_CHANGE, LVK_GO, LVC_TAP = 160, 161, 210
LVC_ROW, LVC_HDR, LVC_NOTE, LVC_GAP, LVC_PILL, LVC_FIELD = 0, 1, 2, 3, 7, 10
LVC_TAIL_CHECK, LVC_TAIL_SPINNER, LVC_TAIL_PLUS = 4, 6, 8
LVC_F_DIM = 2
BASS_Y, TREBLE_Y, MINUS_X, PLUS_X = 308, 366, 39, 281   # the hub's sliders, and their - / +

LVEQ_HUB, LVEQ_LIB, LVEQ_AUTOEQ, LVEQ_EDIT, LVEQ_BAND, LVEQ_PREAMP, LVEQ_NAME = range(7)

SAMPLE_PRESET = b'''Preamp: -4.0 dB
Filter 1: ON PK Fc 250 Hz Gain 4.0 dB Q 1.41
Filter 2: ON HSC Fc 8000 Hz Gain 2.5 dB Q 0.70
'''

SAMPLE_AE_INDEX = b'''# Index
- [Sennheiser HD 600](./oratory1990/over-ear/Sennheiser%20HD%20600) by oratory1990 on Harman over-ear 2018
- [Sennheiser HD 650](./oratory1990/over-ear/Sennheiser%20HD%20650) by oratory1990 on Harman over-ear 2018
'''

# Numeric keypad sheet screen coordinates (NP_X=8, NP_Y=104, cols 53/124/195/266, rows 255/307/359/411)
NP_XY = {
    'cancel': (58, 135), 'done_top': (262, 135), 'scrim': (160, 40),
    '1': (53, 255), '2': (124, 255), '3': (195, 255), 'del': (266, 255),
    '4': (53, 307), '5': (124, 307), '6': (195, 307), 'sign': (266, 307),
    '7': (53, 359), '8': (124, 359), '9': (195, 359), 'unit': (266, 359),
    '0': (89, 411), '.': (195, 411), 'done': (266, 411),
}

# Unsaved-changes centered Liquid Glass alert (lvm_alert: y=86, h=278, by0=84, pills 40 px + 8 px gap)
SHEET_XY = {
    'save': (160, 190),
    'saveas': (160, 238),
    'dont': (160, 286),
    'cancel': (160, 334),
    'scrim': (160, 40),
}


class LVPEQ(L.LVN, P.PODCASTS.PM):
    def __init__(self, presets=None):
        super().__init__(albums=1)
        self.u.reg_write(P.UC_MIPS_REG_CP0_STATUS, self.u.reg_read(P.UC_MIPS_REG_CP0_STATUS) | P.FR)
        self.ops, self.toasts = [], []
        self.card_mounted = True
        self.fs['/tmp/mmc_add'] = b'1'
        self.dirs.update({'/mnt/mmc', '/mnt/data/m1plus', '/mnt/mmc/.m1plus', '/mnt/mmc/.m1plus/autoeq'})
        self.folder(EQ_DIR)
        self.u.mem_write(EQ_FLAG, b'\x00')
        self.setword(EQ_MODE, 0)
        for name, body in (presets or {'Studio.txt': SAMPLE_PRESET}).items():
            self.put(f'{EQ_DIR}/{name}', body)
        for p in os.listdir(XX):
            if (p.startswith(('ah_nav_', 'pod_c', 'pod_nav_')) or p in ('qk_delete.png', 'pod_ic_sh_undo.png')) and p.endswith('.png'):
                with Image.open(os.path.join(XX, p)) as im:
                    self.images.setdefault(p[:-4], (*im.size, im.convert('RGBA').tobytes()))

    def _hook(self, u, address, size, _):
        name = self.handlers.get(address, '')
        a0, a1, a2 = (u.reg_read(r) for r in (L.UC_MIPS_REG_A0, L.UC_MIPS_REG_A1, L.UC_MIPS_REG_A2))
        if name == 'set_equalizer_value':
            self.ops.append(('set_equalizer_value', a0))
            u.reg_write(L.UC_MIPS_REG_V0, 0)
            u.reg_write(L.UC_MIPS_REG_PC, u.reg_read(L.UC_MIPS_REG_RA))
            return
        if name == 'write_int_config':
            self.ops.append((name, a0, self.read_cstr(a1), self.read_cstr(a2)))
        elif name == 'window_open':
            wname = self.read_cstr(a0)
            self.ops.append(('window_open', wname))
            if wname in self.windows:
                self.window = self.top_main = self.windows[wname]
        super()._hook(u, address, size, _)

    def call(self, *a, **k):
        r = super().call(*a, **k); self.toasts += toasts(self)   # (each call starts its own list)
        return r

    def open_hub(self):
        self.ops = []
        r = self.call(PSYMS['lvpeq_open'], count=BIG)
        self.settle()
        return r, list(self.ops)

    def select(self, file): return P.select_file(self, file)

    def pick_curve(self, n):
        """What peq_set_curve leaves in the record, before the page opens."""
        st = self.alloc(P.STATE_BODY)
        self.call(PSYMS['peq_state_load'], st, count=BIG); self.call(PSYMS['peq_set_curve'], st, n, count=BIG); self.call(PSYMS['peq_commit'], st, count=BIG)

    def open_presets(self): self.open_hub(); self.tap_at(160, 156); self.settle()

    def open_edit(self, file='Studio.txt'):
        """The editor's Bands, on a preset file (None: on what plays)."""
        if file: self.select(file)
        self.open_hub(); self.tap_at(160, 420); self.settle(); self.tap_at(235, 220); self.settle()

    def open_band(self, i=0): self.open_edit(); self.tap_at(160, 274 + 60 * i); self.settle()

    def tap_item(self, title):
        """A row's tap by its title, on the screen or below it."""
        self.call(PSYMS['lveq_act'], a0=LVC_TAP, a1=[t for _, t in self.items()].index(title), count=BIG); self.settle()

    def confirm(self, yes):
        """The answer the confirm dialogs get (they size their scrim by the window)."""
        if not getattr(self, 'mapped', 0): self.u.mem_map(L.WIN, 0x1000); self.mapped = 1
        self.confirm_yes, self.closes = yes, getattr(self, 'closes', None) or self.bound[(L.WIN, L.O['EVT_DESTROY'])]   # (a dialog's own handler takes this place)

    def destroy(self):
        if getattr(self, 'closes', None): self.bound[(L.WIN, L.O['EVT_DESTROY'])] = self.closes
        super().destroy()

    def slide(self, y, x0, x1):
        self.point('down', x0, y); self.tick(2)
        for i in range(1, 5): self.point('move', x0 + (x1 - x0) * i // 4, y); self.tick(2)
        self.point('up', x1, y); self.settle()

    def hold(self, x, y): self.point('down', x, y); self.tick(50); self.point('up', x, y); self.settle()

    def under(self):
        """The page the left edge uncovers; the finger goes back and nothing closes."""
        self.point('down', 6, 220); self.tick()
        for x in (30, 60, 80): self.point('move', x, 220); self.tick()
        self.calls = []; ev = self.alloc(0x40); self.setword(ev + L.O['EVENT_PAINT_CANVAS'], 0x1234)
        self.call(PSYMS['lvh_on_paint'], a0=self.word(PSYMS['lvh'] + 4), a1=ev, count=100000)
        data, w, h = self.bitmaps[next(c[1] for c in self.calls if c[0] == 'canvas_draw_image')]
        got = bytes(self.u.mem_read(data, w * h * 4))
        self.point('up', 80, 220); self.settle()
        return got

    def value(self, title): return next(i['value'] for i in self.full_items() if i['title'] == title)

    def title(self): return undo(self.read_cstr(self.word(PSYMS['lveq'] + 4)))

    def extra(self, i):
        """An item's data (lvc_item.extra)."""
        buf = self.alloc(64); self.u.mem_write(buf, bytes(64))
        self.call(self.word(PSYMS['lveq'] + 4 + 20), a0=i, a1=buf, count=2000000)
        return self.word(buf + 48)

    def faders(self):
        """The faders as drawn (lvc_faders_data): their labels and gains in tenths of a dB."""
        at = self.extra(2); n = self.word(at + 100)
        return [self.read_cstr(at + 20 + 8 * i) for i in range(n)], list(struct.unpack(f'<{n}h', self.u.mem_read(at, 2 * n)))

    def graph(self, i):
        """The curve card as drawn (lvc_peqgraph_data): what is heard and the grey one under it (None: none) in dB, the range, the mark."""
        at = self.extra(i); n, dbs, band, base = struct.unpack('<iiiI', self.u.mem_read(at + 1024, 16))
        db = lambda p: struct.unpack(f'<{n}f', self.u.mem_read(p, 4 * n))
        return db(at), db(base) if base else None, dbs, band

    def view(self):
        return self.call(PSYMS['lvpeq_active_view'], count=BIG)

    def eq_flag(self):
        return self.u.mem_read(EQ_FLAG, 1)[0]

    def items(self):
        """Return (kind, title) for every item in the current lveq.m model."""
        maddr = PSYMS['lveq'] + 4
        count = self.word(maddr + 16)
        fn = self.word(maddr + 20)
        buf = self.alloc(64)
        out = []
        for i in range(count):
            self.u.mem_write(buf, bytes(64))
            self.call(fn, a0=i, a1=buf, count=2000000)
            kind = self.u.mem_read(buf, 1)[0]
            tp = self.word(buf + 4)
            out.append((kind, undo(self.read_cstr(tp)) if tp else ''))
        return out

    def full_items(self):
        """Return dicts (kind, tail, val, title_ptr, title, sub, value) for every item in lveq.m."""
        maddr = PSYMS['lveq'] + 4
        count = self.word(maddr + 16)
        fn = self.word(maddr + 20)
        buf = self.alloc(64)
        out = []
        for i in range(count):
            self.u.mem_write(buf, bytes(64))
            self.call(fn, a0=i, a1=buf, count=2000000)
            kind, tail = self.u.mem_read(buf, 2)
            tp, sp, vp = self.word(buf + 4), self.word(buf + 8), self.word(buf + 12)
            val = struct.unpack('<i', bytes(self.u.mem_read(buf + 24, 4)))[0]
            out.append(dict(
                kind=kind, tail=tail, flags=struct.unpack('<H', bytes(self.u.mem_read(buf + 2, 2)))[0], val=val, title_ptr=tp,
                title=undo(self.read_cstr(tp)) if tp else '',
                sub=undo(self.read_cstr(sp)) if sp else '',
                value=undo(self.read_cstr(vp)) if vp else '',
            ))
        return out

    def kb_text(self):
        return self.read_cstr(self.call(PSYMS['lvkb_text'], count=100000))

    def kb_shown(self):
        return self.call(PSYMS['lvkb_shown'], count=100000)

    def numpad_up(self):
        return self.call(PSYMS['lvc_numpad_up'], count=100000)

    def menu_up(self):
        return self.call(PSYMS['lvm_up'], count=100000)

    def tap_np(self, key):
        x, y = NP_XY[key]
        self.tap_at(x, y)
        self.settle()

    def np_clear(self, n=8):
        for _ in range(n):
            self.tap_np('del')

    def tap_sheet(self, key):
        x, y = SHEET_XY[key]
        self.tap_at(x, y)
        self.settle()

    def park_and_wake(self):
        """Park the active LVGL EQ window by opening Control Center overlay, then dismiss it and wake."""
        under_win = self.window
        cc_win = self.alloc(0x80)
        self.u.mem_write(cc_win, bytes(0x80))
        self.setword(cc_win + 8, 320); self.setword(cc_win + 12, 450)
        self.windows['m1plus_lvgl'] = cc_win
        r = self.call(PSYMS['pd_open_dialog'], a0=self.cstr('dialog/dropdown_dialog'), count=BIG)
        self.settle()
        self.call(PSYMS['lvh_on_destroy'], a0=cc_win, a1=0, count=20000000)
        self.window = self.top_main = self.windows['m1plus_lvgl'] = under_win
        self.tick(30)
        self.settle()
        return r

    def state(self):
        raw = self.fs.get(EQ_STATE)
        assert raw and len(raw) == P.STATE_SIZE, f'unexpected PEQ state ({len(raw) if raw else None})'
        (mode, curve), (bass, treble) = P.MODE_OF(raw), P.TONE_OF(raw)
        return dict(mode=mode, curve=curve, preset=P.unpack_preset(P.PRESET_OF(raw)), custom=P.unpack_preset(P.CUSTOM_OF(raw)), name=P.NAME_OF(raw).decode(), bass=bass, treble=treble)


def timer(m, nested=False):
    """The status bar's one second timer (patch/lineout.c), nested: under a dialog the page waits on."""
    return m.nested(PSYMS['peqout_tick']) if nested else m.call(PSYMS['peqout_tick'], count=BIG)


def names(m): return [t for _, t in m.items()]
def eq_files(m): return sorted(k.rsplit('/', 1)[1] for k in m.fs if k.startswith(EQ_DIR + '/'))
def gains(st): return [round(b[3], 2) for b in st['preset']['bands']]


def watch_imports(m):
    """Count full preset parses separately from reads of AutoEq stamps."""
    paths = []
    def record(u, address, size, _):
        paths.append(m.read_cstr(u.reg_read(L.UC_MIPS_REG_A0)))
    at = PSYMS['peq_import_file']
    m.u.hook_add(L.UC_HOOK_CODE, record, begin=at, end=at)
    m.u.ctl_flush_tb()
    return paths


def hub_tests(ctx):
    """The Equalizer page: the switch, the preset with its curve, Bass and Treble, Edit Bands; where each leads."""
    expect = ctx.expect
    m = LVPEQ()
    r, ops = m.open_hub()
    expect(r == 0 and ('window_open', 'm1plus_lvgl') in ops and m.view() == LVEQ_HUB, f'the page opens in LVGL ({r}, {ops[:4]}, view={m.view()})')
    its = [i for i in m.full_items() if i['kind'] != LVC_GAP]
    expect([i['title'] for i in its] == ['Equalizer', 'Preset', '', 'Bass', 'Treble', 'Edit Bands', 'EQ is not applied to DSD.']
           and [i['value'] for i in its] == ['', 'Flat', '', '0.0 dB', '0.0 dB', '10 bands', ''], f'the rows, on Flat ({[(i["title"], i["value"]) for i in its]})')
    before = m.frame()
    m.ops = []; m.tap_at(160, 86); m.tick(14)
    expect(m.eq_flag() == 1 and any(c[0] == 'set_equalizer_value' for c in m.ops) and m.frame() != before, f'the switch turns stock\'s flag on and tells the player ({m.ops[:4]})')
    for what, y, view in (('Preset', 156, LVEQ_LIB), ('its curve', 226, LVEQ_EDIT), ('Edit Bands', 420, LVEQ_EDIT)):
        m.tap_at(160, y); m.settle()
        expect(m.view() == view, f'{what} opens view {view} ({m.view()})')
        calls = m.tap_at(30, 25); m.settle()
        expect(m.view() == LVEQ_HUB and 'navigator_back' not in [c[0] for c in calls], f'Back from {what} returns to the page')
    m.tap_at(160, 156); m.settle(); m.tap_at(160, 86); m.settle()
    expect(m.view() == LVEQ_AUTOEQ, 'two views deep')
    m.call(PSYMS['lvpeq_open'], count=BIG); m.settle()
    expect(m.view() == LVEQ_HUB, 'opening the page again while it shows goes back to its first view')
    calls = m.tap_at(30, 25)
    expect('navigator_back' in [c[0] for c in calls], f'Back on the first view closes the window ({calls})')
    m.destroy()
    expect(not m.bitmaps, f'destroy frees all bitmaps ({m.bitmaps})')


def tone_tests(ctx):
    """Bass and Treble dragged: half dB steps, heard as they go, on top of any preset; still with the switch off."""
    expect = ctx.expect
    m = LVPEQ(); m.pick_curve(2)
    m.open_hub()
    rock = m.state()['preset']
    graph = lambda: m.frame()[182 * 320 * 4:258 * 320 * 4]
    g0 = graph()
    m.point('down', 160, BASS_Y); m.tick(2)
    saves = 0
    for x in range(162, 194, 3):
        old = m.fs.get(EQ_STATE); m.point('move', x, BASS_Y); m.tick(1); saves += m.fs.get(EQ_STATE) != old
    expect(1 <= saves <= 3 and m.state()['bass'] > 0, f'a 200 ms drag is heard as it goes, sent every 150 ms ({saves} saves)')
    m.point('move', 192, BASS_Y); m.tick(1); m.point('up', 192, BASS_Y); m.settle()
    st = m.state()
    expect((st['bass'], st['treble']) == (50, 0) and st['curve'] == 2 and st['preset'] == rock and m.value('Bass') == '+5.0 dB', f'Bass +5: the preset stays what it is ({st["bass"]}, {st["curve"]}, {m.value("Bass")})')
    expect(graph() != g0 and m.value('Preset') == 'Rock', 'the curve on the page follows; still Rock')
    m.slide(TREBLE_Y, 160, 100)
    st = m.state()
    expect(st['bass'] == 50 and st['treble'] < 0 and st['treble'] % 5 == 0, f'Treble moves alone ({st["treble"]})')
    treble = st['treble']
    m.tap_at(160, 156); m.settle(); m.tap_item('Studio')
    st = m.state()
    expect(m.view() == LVEQ_HUB and st['mode'] == 1 and (st['bass'], st['treble']) == (50, treble) and m.value('Bass') == '+5.0 dB', 'another preset: Bass and Treble stay')
    m.slide(BASS_Y, 192, 318); m.slide(TREBLE_Y, 160, 2)
    st = m.state()
    expect((st['bass'], st['treble']) == (120, -120), f'the ends are 12 dB either way ({st["bass"]}, {st["treble"]})')
    # the switch off: both are dim and take no touch
    lit = m.frame()
    m.tap_at(160, 86); m.settle()
    expect(m.eq_flag() == 0, 'switched off')
    was, row = m.fs[EQ_STATE], lambda px: px[268 * 320 * 4:384 * 320 * 4]
    dim = [i for i in m.full_items() if i['title'] in ('Bass', 'Treble')]
    expect(all(i['flags'] & LVC_F_DIM for i in dim) and max(row(m.frame())) and row(m.frame()) != row(lit), 'switched off: Bass and Treble are dim')
    for y in (BASS_Y, TREBLE_Y):
        m.slide(y, 200, 120); m.tap_at(160, y); m.settle(); m.tap_at(PLUS_X, y); m.settle(); m.tap_at(MINUS_X, y); m.settle(); m.tap_at(260, y - 28); m.settle()
    expect(m.fs[EQ_STATE] == was and m.eq_flag() == 0 and not m.numpad_up(), 'and a touch neither moves them nor turns the Equalizer on')
    m.tap_at(160, 86); m.settle()
    expect(m.eq_flag() == 1 and row(m.frame()) == row(lit), 'switched on: as they were')
    m.slide(BASS_Y, 237, 200)
    expect(0 < m.state()['bass'] < 120, f'and Bass moves ({m.state()["bass"]})')
    # the record cannot be written: the slider goes back to what plays
    was = m.state()['bass']
    m.fail = {('write', EQ_STATE + '.tmp')}; m.toasts = []
    m.slide(BASS_Y, 200, 100)
    m.fail = set()
    expect(set(m.toasts) == {'Not saved'}, f'a toast says so ({m.toasts})')
    expect(m.state()['bass'] == was and m.value('Bass') == f'+{was / 10:.1f} dB', f'not saved: Bass stays {was} ({m.value("Bass")})')
    m.destroy()
    expect(not m.bitmaps, f'destroy frees all bitmaps ({m.bitmaps})')


def heard_tests(ctx):
    """One curve everywhere: what is heard, with Bass and Treble, and the preset alone in grey under it; the preset file has only its own bands."""
    expect = ctx.expect
    near = lambda a, b: a is not None and b is not None and len(a) == len(b) and max(abs(x - y) for x, y in zip(a, b)) < 0.01
    m = LVPEQ(); m.select('Studio.txt'); m.open_hub()
    preset, base, _, _ = m.graph(3)
    expect(base is None and max(preset) > 2, 'no Bass or Treble: one curve')
    m.tap_at(160, 420); m.settle()
    expect(m.graph(0)[:2] == (preset, None), 'and the same one in the editor')
    m.tap_at(30, 25); m.settle(); m.slide(BASS_Y, 160, 192)
    heard, base, _, _ = m.graph(3)
    expect(near(base, preset) and heard[20] - preset[20] > 3, f'Bass +5: the curve rises over the grey preset ({heard[20]:.1f}, {preset[20]:.1f})')
    m.tap_at(160, 226); m.settle(); at = m.graph(0)
    expect(m.view() == LVEQ_EDIT and near(at[0], heard) and near(at[1], preset), f'the editor shows the two of the first page ({at[0][20]:.1f}, {at[1] and at[1][20]})')
    # a fader moves both by the same; the ring's place is on the band
    tone = [a - b for a, b in zip(heard, preset)]
    m.point('down', 138, 330); m.tick(2); m.point('move', 138, 311); m.tick(4); at = m.graph(0)
    expect(near([a - b for a, b in zip(at[0], at[1] or at[0])], tone) and not near(at[1], preset) and at[3] >= 0, f'a fader dragged: both follow, Bass stays on top (mark {at[3]})')
    m.point('up', 138, 311); m.settle()
    m.tap_at(235, 220); m.settle(); m.tap_at(160, 274); m.settle(); band = m.graph(0)
    expect(m.view() == LVEQ_BAND and near(band[0], at[0]) and near(band[1], at[1]), 'and a band\'s page shows them too')
    m.tap_at(30, 25); m.settle(); m.tap_item('Save')
    expect(b'Fc 105 ' not in m.fs[EQ_DIR + '/Studio.txt'] and m.fs[EQ_DIR + '/Studio.txt'].count(b'Filter') == 2 and m.state()['bass'] == 50, f'Save: the preset\'s own bands; Bass stays ({m.fs[EQ_DIR + "/Studio.txt"]})')
    m.destroy()
    # the grey curve is as tall as it is, also where Bass takes away from it
    m = LVPEQ(presets={'Tall.txt': b'Filter: ON LSC Fc 105 Hz Gain 17 dB Q 0.7\n'}); m.select('Tall.txt'); m.open_hub(); m.slide(BASS_Y, 160, 40)
    heard, base, dbs, _ = m.graph(3)
    expect(max(heard) < 12 < max(base) <= dbs == 18, f'the range holds both ({max(heard):.1f}, {max(base):.1f}, {dbs})')
    m.destroy()
    expect(not m.bitmaps, f'destroy frees all bitmaps ({m.bitmaps})')


def tone_fine_tests(ctx):
    """Bass and Treble set finely: - and + by 0.1 dB, held they repeat; the value typed."""
    expect = ctx.expect
    m = LVPEQ(); m.pick_curve(2); m.open_hub()
    rock, tone = m.state()['preset'], lambda: (m.state()['bass'], m.state()['treble'])
    for _ in range(3): m.tap_at(PLUS_X, BASS_Y); m.settle()
    for _ in range(2): m.tap_at(MINUS_X, TREBLE_Y); m.settle()
    expect(tone() == (3, -2) and m.value('Bass') == '+0.3 dB' and m.value('Treble') == '\u22120.2 dB', f'three taps of +, two of -: 0.1 dB each ({tone()}, {m.value("Bass")}, {m.value("Treble")})')
    expect(m.state()['preset'] == rock and m.value('Preset') == 'Rock', 'the preset stays what it is')
    # held: it goes on by itself, is heard as it goes, and stops where it is at the release
    m.point('down', PLUS_X, BASS_Y); saves, seen = 0, []
    for _ in range(120):
        old = m.fs[EQ_STATE]; m.tick(1); saves += m.fs[EQ_STATE] != old; seen.append(m.value('Bass'))
    m.point('up', PLUS_X, BASS_Y); m.settle()
    n = tone()[0] - 3
    expect(5 <= n <= 40 and seen[5] == '+0.3 dB' and m.value('Bass') == seen[-1], f'+ held: {n} steps, none more at the release ({seen[-1]}, {m.value("Bass")})')
    expect(1 <= saves <= n and seen[0] != seen[-1], f'heard as it goes ({saves} saves)')
    # a drag is back on half dB steps, and the ends hold
    m.slide(BASS_Y, 160, 190)
    expect(tone()[0] % 5 == 0 and tone()[0] > 0, f'a drag moves in half dB steps ({tone()[0]})')
    m.slide(BASS_Y, 190, 318); was = m.fs[EQ_STATE]
    m.tap_at(PLUS_X, BASS_Y); m.settle(); m.hold(PLUS_X, BASS_Y)
    expect(tone()[0] == 120 and m.fs[EQ_STATE] == was, f'+ at +12 dB does nothing ({tone()[0]})')
    # a finger that leaves the button before it repeats takes the press back; one that goes up scrolls the page
    off = lambda: m.call(PSYMS['lvc_off'], count=100000)
    was, rest = m.fs[EQ_STATE], off()
    for x, y in ((PLUS_X - 60, TREBLE_Y), (PLUS_X, TREBLE_Y - 90)):
        m.point('down', PLUS_X, TREBLE_Y); m.tick(3); m.point('move', x, y); m.tick(60); at = off(); m.point('up', x, y); m.settle()
        expect(m.fs[EQ_STATE] == was and tone()[1] == -2, f'+ left for ({x}, {y}): nothing changes ({tone()[1]})')
        if y != TREBLE_Y: expect(at > rest, f'and the page scrolls ({rest}, {at})')
        m.call(PSYMS['lvc_scroll_to'], a0=rest, count=BIG); m.settle()
    # while it repeats the finger is the button's, wherever it goes; a lost touch ends it as the release does
    for end in ('up', 'abort'):
        old = tone()[1]
        m.point('down', PLUS_X, TREBLE_Y); m.tick(50); m.point('move', 200, TREBLE_Y - 90); mid = m.value('Treble'); m.tick(20)
        seen, at = m.value('Treble'), off(); m.point(end, 200, TREBLE_Y - 90); m.settle()
        expect(tone()[1] > old and mid != seen == m.value('Treble') and at == rest, f'held + goes on under a finger that moved, and stays at the {end} ({old}, {mid}, {seen}, {tone()[1]}, {at})')
    m.tap_at(MINUS_X, TREBLE_Y); m.settle()
    expect(m.value('Treble') != seen, 'the next tap counts again')

    # the glyph by a value off 0 takes that one back to 0; with nothing to reset, and beside it, the pad opens
    def glyph(i): return 294 - m.call(PSYMS['lvu_text_w'], a0=m.cstr(m.value(('Bass', 'Treble')[i])), a1=18, count=BIG) - 8 - 7
    treble, x = tone()[1], glyph(0)
    expect(tone()[0] == 120 and treble, f'both are off 0 ({tone()})')
    band = lambda: m.frame()[320 * 4 * (BASS_Y - 10):320 * 4 * (BASS_Y + 10)]
    def ink(m, x):
        f = m.frame(); px = [f[(y * 320 + i) * 4:(y * 320 + i) * 4 + 3] for y in range(BASS_Y - 34, BASS_Y - 20) for i in range(x - 7, x + 7)]
        return sum(p != px[0] for p in px)
    drawn = ink(m, x)
    m.point('down', x, BASS_Y - 28); m.tick(8); m.point('up', x, BASS_Y - 28); m.tick(3); mid = band(); m.settle()
    expect(drawn > 30 and not ink(m, x), f'the glyph is drawn, and gone at 0 ({drawn}, {ink(m, x)})')
    expect(tone() == (0, treble) and m.value('Bass') == '0.0 dB' and not m.numpad_up() and m.state()['preset'] == rock, f'the glyph resets Bass alone ({tone()}, {m.value("Bass")})')
    expect(mid != band(), 'the thumb glides to the centre')
    m.tap_at(x, BASS_Y - 28); m.settle(); up = m.numpad_up(); m.tap_np('cancel')
    expect(up == 1 and tone() == (0, treble), f'at 0 there is no glyph: the pad opens ({up})')
    x = glyph(1); m.tap_at(x + 24, TREBLE_Y - 28); m.settle(); up = m.numpad_up(); m.tap_np('cancel')
    expect(up == 1 and tone() == (0, treble), f'the value beside the glyph opens the pad ({up})')
    m.point('down', x, TREBLE_Y - 28); m.tick(8); m.point('move', x - 70, TREBLE_Y - 28); m.tick(2); m.point('up', x - 70, TREBLE_Y - 28); m.settle()
    expect(tone() == (0, treble) and not m.numpad_up(), f'a finger that leaves the glyph takes the press back ({tone()})')
    m.tap_at(x, TREBLE_Y - 28); m.settle()
    expect(tone() == (0, 0), f'and Treble has its own ({tone()})')
    # a drag right after the reset: the glide is over, the thumb stays where the finger left it
    m.slide(BASS_Y, 160, 230); x = glyph(0)
    m.tap_at(x, BASS_Y - 28); m.point('down', 160, BASS_Y); m.tick(1); m.point('move', 130, BASS_Y); m.tick(1); m.point('move', 110, BASS_Y); m.tick(1)
    m.point('up', 110, BASS_Y); m.tick(1); mid = band(); m.settle()
    expect(tone()[0] < 0 and mid == band(), f'the thumb does not go back to the glide after a drag ({tone()})')
    m.tap_at(glyph(0), BASS_Y - 28); m.settle()
    # without its image there is nothing to touch either
    bare = LVPEQ(); del bare.images['pod_ic_sh_undo']; bare.pick_curve(2); bare.open_hub(); bare.slide(BASS_Y, 160, 318)
    x = 294 - bare.call(PSYMS['lvu_text_w'], a0=bare.cstr(bare.value('Bass')), a1=18, count=BIG) - 8 - 7
    blank = ink(bare, x); bare.tap_at(x, BASS_Y - 28); bare.settle()
    expect(not blank and bare.state()['bass'] == 120 and bare.numpad_up() == 1, f'no image, no reset: the pad opens ({blank}, {bare.state()["bass"]}, {bare.numpad_up()})')

    # typed: a tap on the label or the value
    def typed(y, keys):
        m.tap_at(260, y - 28); m.settle(); up = m.numpad_up()
        m.np_clear(6)
        for k in keys: m.tap_np(k)
        return up == 1 and not m.numpad_up()
    for keys, i, want in ((('3', '.', '4', 'done'), 0, 34), (('1', '5', 'done'), 0, 120), (('2', '.', '7', 'sign', 'done'), 1, -27), (('0', 'done'), 1, 0)):
        ok = typed((BASS_Y, TREBLE_Y)[i], keys)
        expect(ok and tone()[i] == want, f'typed {"".join(keys[:-1])}: {want / 10} dB ({tone()})')
    was = m.fs[EQ_STATE]
    m.tap_at(60, BASS_Y - 28); m.settle(); up = m.numpad_up(); m.tap_np('done')
    m.tap_at(60, BASS_Y - 28); m.settle(); m.np_clear(6); m.tap_np('5'); m.tap_np('cancel')
    expect(up == 1 and m.fs[EQ_STATE] == was and m.state()['preset'] == rock and m.value('Preset') == 'Rock', 'Done on the value as it stands, and Cancel, change nothing')
    m.destroy()
    expect(not m.bitmaps, f'destroy frees all bitmaps ({m.bitmaps})')


def presets_tests(ctx):
    """The Presets page: one list to choose from, New Preset."""
    expect = ctx.expect
    m = LVPEQ(presets={'Studio.txt': SAMPLE_PRESET, 'HD 600.txt': P.AUTOEQ, 'Broken.txt': b'Filter: ON PK Fc 1000 Hz Gain 3 dB\n'})
    m.open_presets()
    expect(names(m) == ['Download from AutoEq', 'New Preset', 'My Presets', 'Custom', 'Broken', 'HD 600', 'Studio', 'Built-in', 'Flat', 'Pop', 'Rock', 'Dance', 'Blues', 'Metal', 'Vocal', 'Classical', 'Jazz',
                        'Hold a preset to rename or delete it.'], f'the list ({names(m)})')
    checked = lambda: [i['title'] for i in m.full_items() if i['tail'] == LVC_TAIL_CHECK and i['val']]
    expect(checked() == ['Flat'], f'what plays is ticked ({checked()})')
    imports = watch_imports(m)
    m.tap_item('HD 600')
    expect(imports == [EQ_DIR + '/HD 600.txt'], f'select parses the preset once ({imports})')
    st = m.state()
    expect(m.view() == LVEQ_HUB and (st['mode'], st['name']) == (1, 'HD 600.txt') and m.eq_flag() == 1 and m.value('Preset') == 'HD 600' and m.value('Edit Bands') == '4 bands',
           f'a tap plays the file and returns ({st["name"]}, {m.value("Preset")}, {m.value("Edit Bands")})')
    expect([b[2] for b in st['preset']['bands']] == [105, 140, 2000, 10000], f'its bands are kept in order of frequency ({st["preset"]["bands"]})')
    m.tap_at(160, 156); m.settle()
    expect(checked() == ['HD 600'], f'ticked ({checked()})')
    m.u.mem_write(EQ_FLAG, b'\0'); rec = m.fs[EQ_STATE]
    m.tap_item('HD 600')
    expect(m.view() == LVEQ_HUB and m.fs[EQ_STATE] == rec and m.eq_flag() == 1, 'the ticked one again with the switch off: turned on, the record untouched')
    m.tap_at(160, 156); m.settle(); m.tap_item('Broken')
    expect(m.view() == LVEQ_LIB and m.fs[EQ_STATE] == rec, f'a file that cannot be read changes nothing and stays on the list ({m.view()})')
    m.tap_item('Jazz')
    expect((m.state()['mode'], m.state()['curve'], m.state()['name']) == (0, 8, '') and m.value('Preset') == 'Jazz', 'a built-in curve')
    # New Preset: a name, then its editor; Back is the first view
    m.tap_at(160, 156); m.settle(); m.tap_item('New Preset')
    expect(m.view() == LVEQ_NAME and m.kb_text() == 'New Preset', f'New Preset asks for a name ({m.view()}, {m.kb_text()!r})')
    m.call(PSYMS['lvkb_set_text'], a0=m.cstr('Studio'), count=100000); m.tap_at(285, 25); m.settle()
    expect(m.view() == LVEQ_NAME and m.fs[EQ_DIR + '/Studio.txt'] == SAMPLE_PRESET, 'a name in use: the file is not touched, the entry stays')
    m.u.mem_write(EQ_FLAG, b'\0'); imports.clear()
    m.call(PSYMS['lvkb_set_text'], a0=m.cstr('Mine'), count=100000); m.tap_at(285, 25); m.settle()
    expect(m.eq_flag() == 1 and imports == [EQ_DIR + '/.save.tmp'],
           f'New Preset enables EQ and reuses the verified bands ({imports})')
    st = m.state()
    expect(m.view() == LVEQ_EDIT and st['name'] == 'Mine.txt' and st['preset']['count'] == 10 and gains(st) == [0] * 10 and 'Mine.txt' in eq_files(m), f'ten flat bands in a new file, which plays, in the editor ({st["name"]}, {gains(st)})')
    m.tap_at(30, 25); m.settle()
    expect(m.view() == LVEQ_HUB and m.menu_up() == 0, 'Back: the first view, nothing to ask')
    m.destroy()
    m = LVPEQ(); m.fs.pop(EQ_DIR + '/Studio.txt'); m.open_presets()
    expect(names(m)[-1] == 'Copy APO .txt files into EQ on the card to add presets.' and names(m)[3] == 'Custom', 'no files: the note says where they go')
    m.destroy()
    expect(not m.bitmaps, f'destroy frees all bitmaps ({m.bitmaps})')


def presets_place_tests(ctx):
    """The Presets page opens where what plays is seen: in the middle, or at the top when it is on the first screen; Back finds it as it was."""
    expect = ctx.expect
    files = {f'IEM {i:02d}.txt': SAMPLE_PRESET for i in range(30)}
    m = LVPEQ(presets=files); off = lambda: m.call(PSYMS['lvc_off'], count=100000)
    mid, top = 250, 198   # the middle of the view, and Custom's top at rest: a file is 60 px, a built-in curve 52
    m.pick_curve(2); m.open_presets(); rec = m.fs[EQ_STATE]
    want = top + 60 * 31 + 34 + 52 * 2 + 26 - mid
    expect(abs(off() - want) <= 1, f'30 files and Rock: Rock is in the middle ({off()}, {want})')
    m.tap_at(160, mid); m.settle()
    expect(m.view() == LVEQ_HUB and m.fs[EQ_STATE] == rec, 'a tap there is Rock itself')
    m.tap_at(160, 156); m.settle(); m.tap_at(160, mid - 52); m.settle()
    expect(m.value('Preset') == 'Pop', f'the row above it is Pop ({m.value("Preset")})')
    m.select('IEM 12.txt'); m = reopened(m); m.tap_at(160, 156); m.settle()
    want = top + 60 * 13 + 30 - mid
    expect(abs(off() - want) <= 1, f'a file in the middle of the list ({off()}, {want})')
    # from here to a page over it and back; then a new visit starts at what plays again
    m.call(PSYMS['lvc_scroll_to'], a0=300, count=BIG); m.settle(); m.tap_item('New Preset'); m.tap_at(30, 25); m.settle()
    expect(m.view() == LVEQ_LIB and off() == 300, f'Back from New Preset: the list where it was ({off()})')
    m.park_and_wake()
    expect(m.view() == LVEQ_LIB and off() == 300, f'and after the pull-down ({off()})')
    m.tap_at(30, 25); m.settle(); m.tap_at(160, 156); m.settle()
    expect(abs(off() - want) <= 1, f'opened again: what plays ({off()})')
    m.destroy()
    # seen without scrolling, at the end, and not on the list at all
    for file, curve, want in (('IEM 02.txt', None, 0), ('IEM 03.txt', None, top + 60 * 4 + 30 - mid), (None, 9, 0), (None, 8, None)):
        m = LVPEQ(presets=files)
        if file: m.select(file)
        else: m.pick_curve(curve)
        m.open_presets(); at = off()
        if want is None:
            m.call(PSYMS['lvc_scroll_to'], a0=99999, count=BIG); m.settle(); want = off()
        expect(abs(at - want) <= 1 and (want == 0) == (at == 0), f'{file or curve}: at {want} ({at})')
        m.destroy()
    m = LVPEQ(presets=files); m.select('IEM 20.txt'); m.fs.pop(EQ_DIR + '/IEM 20.txt'); m.open_presets()
    expect(m.view() == LVEQ_LIB and off() == 0, f'the playing file is gone from the card: the top ({off()})')
    m.destroy()
    expect(not m.bitmaps, f'destroy frees all bitmaps ({m.bitmaps})')


def hold_tests(ctx):
    """Touch and hold a preset file: Rename Preset, Delete Preset."""
    expect = ctx.expect
    m = LVPEQ(presets={'Studio.txt': SAMPLE_PRESET, 'Travel.txt': P.AUTOEQ})
    m.select('Travel.txt'); m.open_presets()
    for what, y in (('Custom', 228), ('New Preset', 138)):
        m.point('down', 160, y); m.tick(50)
        expect(m.menu_up() == 0, f'holding {what} opens nothing')
        m.point('cancel' if 'cancel' in L.EVENTS else 'move', 160, y); m.point('move', 160, y - 40); m.point('up', 160, y - 40); m.settle(); m.call(PSYMS['lvc_scroll_to'], a0=0, count=BIG); m.settle()
    m.hold(160, 288)   # Studio
    expect(m.view() == LVEQ_LIB and m.menu_up() == 1 and m.state()['name'] == 'Travel.txt', 'half a second on a file opens its sheet; the release chooses nothing')
    m.tap_at(160, 368); m.settle()
    expect(m.view() == LVEQ_NAME and m.kb_text() == 'Studio', f'Rename Preset ({m.view()}, {m.kb_text()!r})')
    m.call(PSYMS['lvkb_set_text'], a0=m.cstr('Travel'), count=100000); m.tap_at(285, 25); m.settle()
    expect(m.view() == LVEQ_NAME and eq_files(m) == ['Studio.txt', 'Travel.txt'], 'a name in use is refused')
    m.call(PSYMS['lvkb_set_text'], a0=m.cstr('Desk'), count=100000); m.tap_at(285, 25); m.settle()
    expect(m.view() == LVEQ_LIB and eq_files(m) == ['Desk.txt', 'Travel.txt'] and names(m)[4:6] == ['Desk', 'Travel'] and m.state()['name'] == 'Travel.txt', f'renamed ({eq_files(m)})')
    m.hold(160, 348); m.tap_at(160, 368); m.settle()   # Travel, which plays
    m.call(PSYMS['lvkb_set_text'], a0=m.cstr('Bus'), count=100000); m.tap_at(285, 25); m.settle()
    expect(eq_files(m) == ['Bus.txt', 'Desk.txt'] and m.state()['name'] == 'Bus.txt', 'renaming the playing file: the record follows')
    m.confirm(False)
    m.hold(160, 348); m.tap_at(160, 412); m.settle()   # Desk
    expect(eq_files(m) == ['Bus.txt', 'Desk.txt'], 'Delete Preset asks first')
    m.confirm(True)
    m.hold(160, 348); m.tap_at(160, 412); m.settle()
    expect(m.view() == LVEQ_LIB and eq_files(m) == ['Bus.txt'] and names(m)[4:6] == ['Bus', 'Built-in'] and m.state()['name'] == 'Bus.txt' and m.eq_flag() == 1, f'deleted; what plays is untouched ({eq_files(m)})')
    m.hold(160, 288); m.tap_at(160, 412); m.settle()   # Bus plays
    expect(eq_files(m) == [] and (m.state()['mode'], m.state()['curve']) == (0, 0) and m.eq_flag() == 0, 'deleting the playing file: Flat, and the switch goes off')
    m.destroy()
    expect(not m.bitmaps, f'destroy frees all bitmaps ({m.bitmaps})')


def faders_tests(ctx):
    """Edit Bands, Sliders: a built-in curve becomes Custom, a file's bands move, ten at a time."""
    expect = ctx.expect
    m = LVPEQ(presets={'Studio.txt': SAMPLE_PRESET, 'Many.txt': b''.join(b'Filter: ON PK Fc %d Hz Gain 1 dB Q 1\n' % (100 * i) for i in range(1, 14))}); m.pick_curve(2)
    m.open_hub(); m.tap_at(160, 420); m.settle()
    rock = P.CURVES[2]
    expect(m.view() == LVEQ_EDIT and m.title() == 'Rock' and m.faders() == (['31', '63', '125', '250', '500', '1k', '2k', '4k', '8k', '16k'], [10 * g for g in rock]), f'Rock on ten faders ({m.title()}, {m.faders()})')
    graph = lambda: m.frame()[60 * 320 * 4:196 * 320 * 4]
    g0 = graph()
    m.point('down', 62, 349); m.tick(2); m.point('move', 62, 311); m.tick(4)
    expect(m.title() == 'Custom' and m.state()['preset']['bands'][1][3] == 8.0, f'heard while it is dragged, as Custom ({m.title()}, {gains(m.state())})')
    m.point('up', 62, 311); m.settle()
    st = m.state(); want = [-2, 8] + rock[2:]
    expect((st['mode'], st['curve']) == (0, 9) and gains(st) == want and st['custom'] == st['preset'] and graph() != g0, f'Custom: Rock with 63 Hz at +8 ({gains(st)})')
    m.point('down', 62, 328); m.tick(2); m.point('up', 62, 328); m.settle()
    expect(m.state()['preset']['bands'][1][3] == 4.5, f'half dB steps ({m.state()["preset"]["bands"][1][3]})')
    m.tap_at(30, 25); m.settle()
    expect(m.view() == LVEQ_HUB and m.menu_up() == 0 and m.value('Preset') == 'Custom', 'Back asks nothing: Custom keeps itself')
    m.tap_at(160, 156); m.settle(); m.tap_item('Rock')
    expect(gains(m.state()) == rock, 'Rock is what it was')
    m.tap_at(160, 156); m.settle(); m.tap_item('Custom')
    expect(gains(m.state()) == [-2, 4.5] + rock[2:], 'and Custom comes back')
    # a file with fewer bands, and one with more than ten: the navbar's < and > turn the page
    m.tap_at(160, 156); m.settle(); m.tap_item('Studio'); m.tap_at(160, 420); m.settle()
    expect(m.faders() == (['250', '8k'], [40, 25]), f'two bands, two faders ({m.faders()})')
    for x in (30, 102, 218, 300): m.tap_at(x, 311); m.settle()
    expect(m.faders()[1] == [40, 25], f'beside them the card takes no gain ({m.faders()})')
    m.tap_at(112, 349); m.settle()
    expect(m.faders()[1] == [0, 25], f'a finger just beside the first one has it ({m.faders()})')
    m.tap_item("Don't Save")
    m.tap_at(30, 25); m.settle(); m.tap_at(160, 156); m.settle(); m.tap_item('Many'); m.tap_at(160, 420); m.settle()
    first, last = ['100', '200', '300', '400', '500', '600', '700', '800', '900', '1k'], ['400', '500', '600', '700', '800', '900', '1k', '1.1k', '1.2k', '1.3k']
    seen = [m.faders()[0]]
    for x in (237, 237, 191, 191): m.tap_at(x, 25); m.settle(); seen.append(m.faders()[0])
    expect(seen == [first, last, first, last, first], f'13 bands: >, > (round), <, < ({seen})')
    m.tap_at(237, 25); m.settle()
    m.point('down', 290, 349); m.tick(2); m.point('move', 290, 330); m.tick(2); m.point('up', 290, 330); m.settle()
    g = gains(m.state())
    expect(g[:12] == [1] * 12 and g[12] == 4 and m.value('Save') == '', f'the last page\'s last fader is band 13 ({g})')
    m.destroy()
    expect(not m.bitmaps, f'destroy frees all bitmaps ({m.bitmaps})')


def bands_tests(ctx):
    """Edit Bands, Bands: the list, Add Band, Delete Band, Save, Reset."""
    expect = ctx.expect
    m = LVPEQ(); m.open_edit()
    expect(names(m) == ['', 'Sliders', '250 Hz', '8 kHz', 'Add Band', '', 'Preamp', '', 'Save as New Preset', 'Rename Preset', 'Delete Preset', 'EQ is not applied to DSD.'], f'a file\'s editor ({names(m)})')
    its = m.full_items()
    expect([(i['sub'], i['value']) for i in its[2:4]] == [('Peak · Q 1.41', '+4.0 dB'), ('High shelf · Q 0.7', '+2.5 dB')] and m.value('Preamp') == '\u22124.0 dB', f'each band in a row ({its[2:4]}, {m.value("Preamp")})')
    m.tap_at(160, 390); m.settle()   # Add Band
    expect(m.view() == LVEQ_BAND and m.title() == 'Band 2' and [b[2] for b in m.state()['preset']['bands']] == [250, 1000, 8000], f'Add Band: 1 kHz, 0 dB, in its place, opened ({m.title()})')
    m.tap_at(30, 25); m.settle()
    expect(m.view() == LVEQ_EDIT and m.menu_up() == 0 and names(m)[9:12] == ['Save', "Don't Save", 'Save as New Preset'], f'Back to the list asks nothing; Save and Don\'t Save appear ({names(m)})')
    m.tap_item('Save')
    expect(m.fs[EQ_DIR + '/Studio.txt'].count(b'Filter') == 3 and 'Save' not in names(m), 'Save writes three bands')
    m.tap_at(160, 334); m.settle(); m.tap_item('Delete Band')
    expect(m.view() == LVEQ_EDIT and [b[2] for b in m.state()['preset']['bands']] == [250, 8000], 'Delete Band returns to the list')
    m.tap_item("Don't Save")
    expect(m.state()['preset']['count'] == 3 and 'Save' not in names(m), 'Don\'t Save: the file\'s three bands again')
    m.tap_item('Rename Preset')
    expect(m.view() == LVEQ_NAME and m.kb_text() == 'Studio', 'Rename Preset')
    m.call(PSYMS['lvkb_set_text'], a0=m.cstr('Desk'), count=100000); m.tap_at(285, 25); m.settle()
    expect(m.view() == LVEQ_EDIT and m.title() == 'Desk' and eq_files(m) == ['Desk.txt'], f'the editor has the new name ({m.title()})')
    m.confirm(True); m.tap_item('Delete Preset')
    expect(m.view() == LVEQ_HUB and eq_files(m) == [] and m.eq_flag() == 0, 'Delete Preset leaves the editor')
    m.destroy()
    # one band cannot be deleted, 64 not added to
    m = LVPEQ(presets={'One.txt': b'Filter: ON PK Fc 1000 Hz Gain 3 dB Q 1\n'}); m.open_edit('One.txt'); m.tap_at(160, 274); m.settle()
    expect(m.view() == LVEQ_BAND and 'Delete Band' not in names(m), 'the last band stays')
    m.destroy()
    m = LVPEQ(presets={'Full.txt': b''.join(b'Filter: ON PK Fc %d Hz Gain 1 dB Q 1\n' % (100 + i) for i in range(64))}); m.open_edit('Full.txt')
    m.tap_item('Add Band')
    expect(m.view() == LVEQ_EDIT and m.state()['preset']['count'] == 64 and len(m.items()) == 74, f'64 bands is the most ({m.state()["preset"]["count"]}, {len(m.items())} rows)')
    m.destroy()
    # a built-in curve takes an eleventh band as Custom; Reset is Custom's
    m = LVPEQ(); m.pick_curve(8); m.open_edit(None)
    expect('Reset' not in names(m) and 'Rename Preset' not in names(m), 'a built-in curve has neither Rename, Delete nor Reset')
    m.tap_item('Add Band'); m.tap_at(30, 25); m.settle()
    st = m.state()
    expect(m.title() == 'Custom' and (st['curve'], st['preset']['count'], st['custom']['count']) == (9, 11, 11) and 'Save' not in names(m), 'Jazz and an eleventh band is Custom')
    m.confirm(True); m.tap_item('Reset')
    st = m.state()
    expect(m.view() == LVEQ_EDIT and st['preset']['count'] == 10 and gains(st) == [0] * 10 and st['custom'] == st['preset'], 'Reset: ten flat bands')
    m.destroy()
    expect(not m.bitmaps, f'destroy frees all bitmaps ({m.bitmaps})')


def band_tests(ctx):
    """A band's page: the type, the three sliders, the curve, and < > to its neighbours."""
    expect = ctx.expect
    m = LVPEQ(); m.open_band(0)
    expect(m.view() == LVEQ_BAND and m.title() == 'Band 1' and names(m)[-1] == 'Tap a value to type it exactly.', f'Band 1 ({m.title()}, {names(m)})')
    graph = lambda: m.frame()[60 * 320 * 4:196 * 320 * 4]
    g0 = graph()
    m.tap_at(160, 220); m.settle()   # Low shelf
    m.slide(333, 250, 250)
    b0 = m.state()['preset']['bands'][0]
    expect(b0[1] == 1 and b0[3] > 5.0 and graph() != g0, f'the type and the gain, and the curve with them ({b0})')
    frame_b0 = m.frame()
    m.tap_at(237, 25); m.settle()
    expect(m.view() == LVEQ_BAND and m.menu_up() == 0 and m.title() == 'Band 2' and m.frame() != frame_b0, '> is Band 2, nothing asked')
    m.tap_at(60, 220); m.settle(); m.slide(333, 80, 80)
    st = m.state()['preset']['bands']
    expect(st[0] == b0 and st[1][1] == 0 and st[1][3] < -4.0, f'Band 2 changed, Band 1 as it was ({st})')
    seen = []
    for x in (237, 191, 191): m.tap_at(x, 25); m.settle(); seen.append(m.title())
    expect(seen == ['Band 1', 'Band 2', 'Band 1'], f'they go round ({seen})')
    # past its neighbour's frequency the band changes places, and the page stays on it
    m.slide(281, 160, 288)
    st = m.state()['preset']['bands']
    expect(st[1][1:2] == b0[1:2] and st[1][3] == b0[3] and st[1][2] > 8000 and m.title() == 'Band 2', f'Band 1 dragged past Band 2 is Band 2 ({st}, {m.title()})')
    m.destroy()
    # a narrow peak is not missed between the graph's 252 columns
    m = LVPEQ(presets={'Narrow.txt': b'Filter 1: ON PK Fc 1000 Hz Gain 12.0 dB Q 10.0\n'}); m.open_edit('Narrow.txt')
    ptr = m.extra(0); n = m.word(ptr + 256 * 4); dbs = struct.unpack(f'<{n}f', m.u.mem_read(ptr, n * 4))
    expect(n == 252 and max(dbs) >= 11.5, f'Q 10 at 1 kHz (n={n}, peak={max(dbs):.2f} dB)')
    m.destroy()
    expect(not m.bitmaps, f'destroy frees all bitmaps ({m.bitmaps})')


def numpad_tests(ctx):
    """A value typed: the frequency in Hz or kHz, a gain with its sign, Q, each held to the engine's range."""
    expect = ctx.expect
    m = LVPEQ(presets={'Studio.txt': b'Filter: ON PK Fc 250 Hz Gain 4 dB Q 1.41\n'})
    m.open_band(0)
    band = lambda: m.state()['preset']['bands'][0]

    def typed(y, keys, clear=8):
        m.tap_at(240, y); m.settle(); up = m.numpad_up()
        m.np_clear(clear)
        for k in keys: m.tap_np(k)
        return up == 1 and m.numpad_up() == 0
    for what, y, keys, i, want in (('1.5 kHz', 256, ('1', '.', '5', 'unit', 'done'), 2, 1500.0), ('50 kHz: 20 kHz at most', 256, ('5', '0', 'done'), 2, 20000.0), ('5 Hz: 20 Hz at least', 256, ('unit', '5', 'done'), 2, 20.0),
                                   ('\u221218.5 dB', 308, ('1', '8', '.', '5', 'sign', 'done'), 3, -18.5), ('35 dB: 24 at most', 308, ('3', '5', 'done'), 3, 24.0),
                                   ('Q 2.5', 360, ('2', '.', '5', 'done'), 4, 2.5), ('Q 0.01: 0.1 at least', 360, ('0', '.', '0', '1', 'done'), 4, 0.1), ('Q 25: 10 at most', 360, ('2', '5', 'done'), 4, 10.0)):
        ok = typed(y, keys)
        expect(ok and abs(band()[i] - want) < 0.01, f'typed {what} ({band()})')
    m.tap_at(240, 360); m.settle(); m.np_clear(6); m.tap_np('3'); m.tap_np('cancel')
    expect(m.numpad_up() == 0 and band()[4] == 10.0, 'Cancel changes nothing')
    m.destroy()
    m = LVPEQ(presets={'Studio.txt': b'Filter: ON PK Fc 1005 Hz Gain 4 dB Q 1.41\n'}); m.open_band(0)
    for y in (256, 308, 360): m.tap_at(240, y); m.settle(); m.tap_np('done')
    m.tap_at(30, 25); m.settle()
    expect(band()[2] == 1005 and 'Save' not in names(m), f'Done on the values as they stand changes nothing ({band()})')
    m.destroy()
    expect(not m.bitmaps, f'destroy frees all bitmaps ({m.bitmaps})')


def edit(m, keys):
    """In the editor: Band 1's gain typed, and back to the list."""
    m.tap_at(235, 220); m.settle(); m.tap_at(160, 274); m.settle(); m.tap_at(240, 308); m.settle(); m.np_clear(6)
    for k in keys: m.tap_np(k)
    m.tap_at(30, 25); m.settle()


def leave_tests(ctx):
    """A changed file asks before its editor closes. The band page and Now Playing do not ask."""
    expect = ctx.expect
    gain = lambda: m.state()['preset']['bands'][0][3]
    m = LVPEQ(presets={'Studio.txt': SAMPLE_PRESET, 'HD 600.txt': P.AUTOEQ}); m.open_edit()
    m.tap_at(30, 25); m.settle()
    expect(m.view() == LVEQ_HUB and m.menu_up() == 0, 'nothing changed: Back just goes')
    m.tap_at(160, 420); m.settle(); edit(m, ('9', '.', '5', 'done'))
    expect(m.view() == LVEQ_EDIT and m.menu_up() == 0 and gain() == 9.5, 'the band page closes without a question')
    m.tap_at(30, 25); m.settle()
    expect(m.view() == LVEQ_EDIT and m.menu_up() == 1, 'Back from the editor asks')
    m.tap_sheet('cancel')
    expect(m.view() == LVEQ_EDIT and m.menu_up() == 0 and gain() == 9.5, 'Cancel stays')
    m.fail = {('write', EQ_STATE + '.tmp')}
    m.tap_at(30, 25); m.settle(); m.tap_sheet('dont')
    expect(m.view() == LVEQ_EDIT and gain() == 9.5, 'Don\'t Save with a record that cannot be written stays, the change kept')
    m.fail = {('rename', EQ_DIR + '/Studio.txt')}
    m.tap_at(30, 25); m.settle(); m.tap_sheet('save')
    expect(m.view() == LVEQ_EDIT and gain() == 9.5 and m.fs[EQ_DIR + '/Studio.txt'] == SAMPLE_PRESET, 'Save with a file that cannot be written stays, the change kept')
    m.fail = set()
    m.tap_at(30, 25); m.settle(); m.tap_sheet('dont')
    expect(m.view() == LVEQ_HUB and gain() == 4.0 and m.value('Preset') == 'Studio', 'Don\'t Save: the file\'s bands again')
    m.tap_at(160, 420); m.settle(); edit(m, ('6', '.', '5', 'sign', 'done'))
    imports = watch_imports(m)
    m.tap_at(30, 25); m.settle(); m.tap_sheet('save')
    expect(imports == [EQ_DIR + '/.save.tmp'], f'Save reuses the verified bands ({imports})')
    expect(m.view() == LVEQ_HUB and b'Gain -6.5 dB' in m.fs[EQ_DIR + '/Studio.txt'] and gain() == -6.5, f'Save writes the file ({m.fs[EQ_DIR + "/Studio.txt"]})')
    # Now Playing leaves without a question: the change plays on, and the page says so when it is back
    m.tap_at(160, 420); m.settle(); edit(m, ('3', 'done'))
    m.tap_at(290, 25); m.settle()
    m.call(PSYMS['lvpeq_open'], count=BIG); m.settle()
    m = reopened(m)
    expect(gain() == 3 and m.value('Preset') == 'Studio (Edited)', f'an unsaved change survives the page ({gain()}, {m.value("Preset")})')
    m.destroy()
    expect(not m.bitmaps, f'destroy frees all bitmaps ({m.bitmaps})')


def leave_pick_tests(ctx):
    """Another preset, New Preset and the download ask too when the playing file is changed."""
    expect = ctx.expect
    gain = lambda: m.state()['preset']['bands'][0][3]
    m = LVPEQ(presets={'Studio.txt': SAMPLE_PRESET, 'HD 600.txt': P.AUTOEQ}); m.open_edit(); edit(m, ('3', 'done'))
    m = reopened(m)
    m.tap_at(160, 156); m.settle(); m.tap_item('HD 600')
    expect(m.view() == LVEQ_LIB and m.menu_up() == 1 and m.state()['name'] == 'Studio.txt', 'choosing another preset asks')
    m.tap_sheet('cancel')
    expect(m.view() == LVEQ_LIB and m.state()['name'] == 'Studio.txt', 'Cancel stays on the list')
    m.tap_item('Studio')
    expect(m.view() == LVEQ_HUB and m.menu_up() == 0 and gain() == 3, 'the playing one itself: nothing to ask')
    m.tap_at(160, 156); m.settle(); m.tap_item('HD 600'); m.tap_sheet('dont')
    expect(m.view() == LVEQ_HUB and m.state()['name'] == 'HD 600.txt' and m.fs[EQ_DIR + '/Studio.txt'] == SAMPLE_PRESET, 'Don\'t Save, then the chosen one plays')
    m.tap_at(160, 420); m.settle(); edit(m, ('5', 'done')); m = reopened(m)
    for what in ('New Preset', 'Download from AutoEq'):
        m.tap_at(160, 156); m.settle(); m.tap_item(what)
        expect(m.view() == LVEQ_LIB and m.menu_up() == 1, f'{what} asks')
        m.tap_sheet('cancel'); m.tap_at(30, 25); m.settle()
    m.destroy()
    expect(not m.bitmaps, f'destroy frees all bitmaps ({m.bitmaps})')


def save_as_tests(ctx):
    """Save As from the question, and Save as New Preset."""
    expect = ctx.expect
    m = LVPEQ(presets={'HD 600.txt': P.AUTOEQ}); m.open_edit('HD 600.txt'); m.tap_at(30, 25); m.settle()
    # Save As from the question: the name, then where it was going
    m.tap_at(160, 420); m.settle(); edit(m, ('1', 'done'))
    m.tap_at(30, 25); m.settle(); m.tap_sheet('saveas')
    expect(m.view() == LVEQ_NAME and m.kb_text() == 'HD 600 (Edited)', f'Save As names it ({m.view()}, {m.kb_text()!r})')
    m.call(PSYMS['lveq_park'], count=200000)   # (a touch at the left edge prepares the pop: the question is not forgotten)
    m.tap_at(285, 25); m.settle()
    expect(m.view() == LVEQ_HUB and m.state()['name'] == 'HD 600 (Edited).txt' and m.fs[EQ_DIR + '/HD 600.txt'] == P.AUTOEQ and m.value('Preset') == 'HD 600 (Edited)', f'saved beside the first, and out of the editor ({m.view()}, {eq_files(m)})')
    m.tap_at(160, 420); m.settle(); edit(m, ('2', 'done')); m.tap_at(30, 25); m.settle(); m.tap_sheet('dont')
    m.tap_at(160, 420); m.settle(); edit(m, ('2', 'done')); m.tap_at(30, 25); m.settle(); m.tap_sheet('saveas')
    m.call(PSYMS['lvkb_set_text'], a0=m.cstr('Sleep'), count=100000)
    m.park_and_wake(); m.tap_at(285, 25); m.settle()
    expect(m.view() == LVEQ_EDIT and 'Sleep.txt' in eq_files(m) and m.title() == 'Sleep', f'the pull-down over the name entry: saved, and still in the editor ({m.view()})')
    m.tap_item('Save as New Preset')
    expect(m.view() == LVEQ_NAME and m.kb_text() == 'Sleep 2', f'Save as New Preset offers a free name ({m.kb_text()!r})')
    m.u.mem_write(EQ_FLAG, b'\0'); imports = watch_imports(m)
    m.tap_at(285, 25); m.settle()
    expect(m.eq_flag() == 0 and imports == [EQ_DIR + '/.save.tmp'],
           f'Save As keeps EQ off and reuses the verified bands ({imports})')
    expect(m.view() == LVEQ_EDIT and m.state()['name'] == 'Sleep 2.txt' and m.fs[EQ_DIR + '/Sleep.txt'] == m.fs[EQ_DIR + '/Sleep 2.txt'], 'a copy, which plays')
    m.tap_item('Save as New Preset')
    before = eq_files(m), m.fs[EQ_STATE]
    m.fail.add(('write', EQ_STATE + '.tmp')); m.tap_at(285, 25); m.settle()
    expect((eq_files(m), m.fs[EQ_STATE]) == before and 'Not saved' in m.toasts, 'failed Save As removes the copy and keeps the playing record')
    m.destroy()
    expect(not m.bitmaps, f'destroy frees all bitmaps ({m.bitmaps})')


def scrolled_presets(changed):
    """The Presets list at 40 px, Studio playing (changed: with an unsaved gain)."""
    m = LVPEQ(presets={'Studio.txt': SAMPLE_PRESET, 'HD 600.txt': P.AUTOEQ}); m.open_edit()
    if changed: edit(m, ('3', 'done'))
    m = reopened(m); m.put(AE_INDEX, SAMPLE_AE_INDEX); m.put(AE_STAMP, b'2000000000\n')
    m.tap_at(160, 156); m.settle(); m.call(PSYMS['lvc_scroll_to'], a0=40, count=BIG); m.settle()
    return m


def pick_save_as(m, what):
    """A row chosen and Save As answered, with the keyboard down at the Done; the page that was under the name entry."""
    m.tap_item(what); m.tap_sheet('saveas')
    m.call(PSYMS['lvkb_set_text'], a0=m.cstr('A'), count=100000); m.call(PSYMS['lvkb_show'], a0=0, count=100000); m.settle()
    under = m.under(); m.tap_at(285, 25); m.settle()
    return under


def name_over_tests(ctx):
    """What opens from the name entry is as if the list had opened it: its keyboard, the list's offset, the page under its left edge."""
    expect = ctx.expect
    off = lambda m: m.call(PSYMS['lvc_off'], count=100000)
    page = lambda m: m.frame()[50 * 320 * 4:]   # (below "Saved as Preset")
    for what, view in (('Download from AutoEq', LVEQ_AUTOEQ), ('New Preset', LVEQ_NAME)):
        a, b = scrolled_presets(False), scrolled_presets(True)
        a.tap_item(what); under = pick_save_as(b, what)
        expect(b.view() == a.view() == view and 'A.txt' in eq_files(b), f'{what}: Save As, then it opens ({b.view()}, {eq_files(b)})')
        expect(b.kb_shown() == 1 and b.kb_text() == a.kb_text() and page(b) == page(a), f'{what} after Save As looks as it does from the list ({b.kb_text()!r}, shown={b.kb_shown()})')
        expect(b.under() == under, f'{what}: the list is under its left edge')
        a.destroy(); m = b; m.tap_at(30, 25); m.settle()
        expect(m.view() == LVEQ_LIB and off(m) == 40, f'and Back is the list where it was ({m.view()}, {off(m)})')
        m.destroy()
        expect(not m.bitmaps, f'destroy frees all bitmaps ({m.bitmaps})')


def name_close_tests(ctx):
    """The list under the name entry closes with it: for the preset chosen before, and under a new preset's editor."""
    expect = ctx.expect
    m = scrolled_presets(True); pick_save_as(m, 'HD 600')
    expect(m.view() == LVEQ_HUB and m.state()['name'] == 'HD 600.txt', f'Save As, then the chosen preset plays ({m.view()}, {m.state()["name"]})')
    m.tap_at(160, 156); m.settle(); hub = m.under(); m.tap_item('New Preset'); m.tap_at(285, 25); m.settle()
    expect(m.view() == LVEQ_EDIT and m.state()['name'] == 'New Preset.txt' and m.under() == hub, f'New Preset: its editor, over the first page ({m.view()}, {m.state()["name"]})')
    m.tap_at(30, 25); m.settle()
    expect(m.view() == LVEQ_HUB, f'Back is the first page ({m.view()})')
    m.destroy()
    expect(not m.bitmaps, f'destroy frees all bitmaps ({m.bitmaps})')


def reopened(m):
    """The page opened again in a new window by a new machine on the same files."""
    m.destroy()
    n = LVPEQ(presets={}); n.fs.pop(EQ_DIR + '/Studio.txt', None)
    n.fs.update({k: v for k, v in m.fs.items() if k.startswith((EQ_DIR + '/', EQ_STATE))})
    n.u.mem_write(EQ_FLAG, bytes([m.eq_flag()]))
    n.open_hub()
    return n


def preamp_tests(ctx):
    """The Preamp page: Auto, the file's own, 0 to -12 dB."""
    expect = ctx.expect
    m = LVPEQ(presets={'Studio.txt': SAMPLE_PRESET, 'HD 600.txt': P.AUTOEQ}); m.open_edit()
    ticked = lambda: [i['title'] for i in m.full_items() if i['tail'] == LVC_TAIL_CHECK and i['val']]
    cuts = ['0 dB'] + [f'\u2212{k} dB' for k in range(1, 13)]
    m.tap_item('Preamp')
    expect(m.view() == LVEQ_PREAMP and names(m) == ['Auto', 'Auto reduces the level to help prevent distortion from EQ boosts.'] + cuts and ticked() == ['\u22124 dB'], f'-4 dB is one of the rows ({names(m)[:4]}, {ticked()})')
    m.tap_item('\u22126 dB')
    p = m.state()['preset']
    expect(m.view() == LVEQ_EDIT and (p['automatic'], p['preamp']) == (2, -6.0) and m.value('Preamp') == '\u22126.0 dB' and 'Save' in names(m), f'-6 dB ({p["automatic"]}, {p["preamp"]}, {m.value("Preamp")})')
    m.tap_item('Preamp'); m.tap_item('Auto')
    expect(m.state()['preset']['automatic'] == 1 and m.value('Preamp').startswith('Auto'), f'Auto ({m.value("Preamp")})')
    m.tap_item("Don't Save"); m.tap_at(30, 25); m.settle()
    m.tap_at(160, 156); m.settle(); m.tap_item('HD 600'); m.tap_at(160, 420); m.settle(); m.tap_item('Preamp')
    expect(names(m)[2] == '\u22126.2 dB' and ticked() == ['\u22126.2 dB'], f'a file\'s own -6.2 dB has a row ({names(m)[:4]}, {ticked()})')
    m.tap_item('Auto'); m.tap_item('Preamp')
    expect(ticked() == ['Auto'] and names(m)[2] == '\u22126.2 dB', 'and keeps it while Auto is chosen')
    m.tap_item('\u22126.2 dB')
    expect(m.state()['preset']['preamp'] == -6.2 and 'Save' not in names(m), 'chosen again, the file is unchanged')
    m.destroy()
    # the row already ticked: nothing changes, so the last Custom stays and the EQ stays off
    for what, row in (('Rock', 'Auto'), ('Studio', '\u22124 dB')):
        m = LVPEQ(); m.select('Studio.txt')
        if what == 'Rock': m.pick_curve(2)
        m.u.mem_write(EQ_FLAG, b'\0'); rec = m.fs[EQ_STATE]
        m.open_hub(); m.tap_item('Edit Bands'); m.tap_item('Preamp')
        expect(ticked() == [row], f'{what}: {row} is ticked ({ticked()})')
        m.tap_item(row)
        expect(m.view() == LVEQ_EDIT and m.title() == what and m.fs[EQ_STATE] == rec and m.eq_flag() == 0, f'{what}: its own preamp again changes nothing ({m.title()}, EQ {m.eq_flag()})')
        m.destroy()
    expect(not m.bitmaps, f'destroy frees all bitmaps ({m.bitmaps})')


def switch_tests(ctx):
    """The output switches under the page: the other output's EQ loads and what was open on the old bands closes."""
    expect = ctx.expect
    m = LVPEQ()
    pop = P.tenband(P.CURVES[1], -1, 1)
    m.fs[P.SLOT[2]] = pop
    m.open_band(0)
    timer(m)
    studio = m.fs[EQ_STATE]
    m.out_way = 2; timer(m); m.settle()
    expect(m.fs[EQ_STATE] == pop and m.fs[P.SLOT[0]] == studio and m.view() == LVEQ_EDIT and m.title() == 'Pop', f'USB while a band is open: the editor, on Pop ({m.view()}, {m.title()})')
    m.tap_at(30, 25); m.settle()
    expect(m.full_items()[0]['sub'] == 'For USB DAC' and m.value('Preset') == 'Pop', f'the first row names the output ({m.full_items()[0]["sub"]})')
    # in the middle of a drag: the change is not written into the other output's record
    m.point('down', 160, BASS_Y); m.tick(2); m.point('move', 200, BASS_Y)
    m.out_way = 0
    m.tick(3); m.point('up', 200, BASS_Y); m.settle()
    expect(m.fs[EQ_STATE] == studio and m.state()['bass'] == 0 and m.value('Bass') == '0.0 dB' and m.value('Preset') == 'Studio', f'switched back while Bass is dragged: Headphones\' own ({m.state()["bass"]}, {m.value("Preset")})')
    # and while + is held
    m.point('down', PLUS_X, BASS_Y); m.tick(60); m.out_way = 2; m.tick(60); m.point('up', PLUS_X, BASS_Y); m.settle()
    expect(m.fs[EQ_STATE] == pop and m.state()['bass'] == 0, f'switched while + is held: the other output keeps its Bass ({m.state()["bass"]})')
    m.out_way = 0; timer(m); m.settle()
    # and a fader's: the next change glides again
    m.tap_at(160, 420); m.settle(); m.tap_at(85, 220); m.settle()
    m.point('down', 138, 330); m.tick(2); m.out_way = 2; m.point('move', 138, 311)
    m.tick(10); m.point('up', 138, 311); m.settle()
    expect(m.fs[EQ_STATE] == pop and m.title() == 'Pop' and m.word(PSYMS['vpeq_s']) == 0xffffffff, f'switched while a fader is dragged: no fader is held ({m.title()}, {m.word(PSYMS["vpeq_s"]):#x})')
    m.destroy()
    expect(not m.bitmaps, f'destroy frees all bitmaps ({m.bitmaps})')


def output_write_tests(ctx):
    """The output switches and the page has not heard yet: what it writes next leaves the other output's EQ alone."""
    expect = ctx.expect
    usb = P.tenband(P.CURVES[1], -1, 1, bass=32)
    def page():
        m = LVPEQ(presets={'Studio.txt': SAMPLE_PRESET, 'HD 600.txt': P.AUTOEQ}); m.fs[P.SLOT[2]] = usb
        m.open_edit(); edit(m, ('9', '.', '5', 'done'))
        return m, m.fs[EQ_STATE], eq_files(m)
    def back(m): m.tap_at(30, 25); m.settle()
    for what, before, act in (('Save', None, lambda m: m.tap_item('Save')), ('Don\'t Save', None, lambda m: m.tap_item("Don't Save")),
                              ('Save in the question', back, lambda m: m.tap_sheet('save')), ('Don\'t Save in the question', back, lambda m: m.tap_sheet('dont')),
                              ('Save as New Preset', lambda m: m.tap_item('Save as New Preset'), lambda m: (m.tap_at(285, 25), m.settle()))):
        m, rec, files = page()
        if before: before(m)
        m.out_way = 2; act(m)
        expect(m.fs[EQ_STATE] == usb and m.fs[P.SLOT[0]] == rec, f'{what}: USB keeps Pop and its Bass, Headphones the change ({m.state()["name"]!r}, {m.state()["bass"]})')
        expect(eq_files(m) == files and m.fs[EQ_DIR + '/Studio.txt'] == SAMPLE_PRESET, f'{what}: no file is written ({eq_files(m)})')
        expect(m.view() == LVEQ_EDIT and m.menu_up() == 0 and m.title() == 'Pop', f'{what}: the editor shows USB\'s ({m.view()}, {m.title()})')
        m.destroy()
    m = LVPEQ(presets={'Studio.txt': SAMPLE_PRESET, 'HD 600.txt': P.AUTOEQ}); m.fs[P.SLOT[2]] = usb; m.select('Studio.txt'); m.open_presets()
    m.out_way = 2; m.tap_item('HD 600')
    expect(m.fs[EQ_STATE] == usb and m.view() == LVEQ_LIB, f'a preset file chosen: USB keeps Pop, and the list shows it ({m.view()}, {m.state()["name"]!r})')
    m.destroy()
    # the switch while a question's dialog is up
    def switch(m): m.out_way = 2; timer(m, nested=True)
    m = LVPEQ(); m.fs[P.SLOT[2]] = usb; m.fs[EQ_STATE] = mine = P.tenband([3.0] * 10); m.open_edit(None)
    m.confirm(True); m.on_confirm = switch; m.tap_item('Reset')
    expect(m.fs[EQ_STATE] == usb and m.fs[P.SLOT[0]] == mine, f'Reset asked on Headphones, answered on USB: neither is reset ({gains(m.state())})')
    m.destroy()
    m = LVPEQ(presets={'Studio.txt': SAMPLE_PRESET, 'HD 600.txt': P.AUTOEQ}); m.select('HD 600.txt'); m.fs[P.SLOT[2]] = m.fs[EQ_STATE]; m.open_edit()
    m.confirm(True); m.on_confirm = switch; m.tap_item('Delete Preset')
    expect(eq_files(m) == ['HD 600.txt'] and m.state()['name'] == 'HD 600.txt', f'Delete Preset asked for Studio, answered on USB: Studio goes, not what USB plays ({eq_files(m)})')
    m.destroy()
    expect(not m.bitmaps, f'destroy frees all bitmaps ({m.bitmaps})')


def missing_file_tests(ctx):
    """The playing preset's file is gone or damaged: a change to its bands is still known, and asked about."""
    expect = ctx.expect
    gain = lambda: m.state()['preset']['bands'][0][3]
    studio = EQ_DIR + '/Studio.txt'
    for what, left in (('gone', None), ('damaged', b'Preamp: x dB\n')):
        def lose():
            m.fs.pop(studio, None)
            if left: m.put(studio, left)
        m = LVPEQ(presets={'Studio.txt': SAMPLE_PRESET, 'HD 600.txt': P.AUTOEQ}); m.select('Studio.txt'); lose()
        m.open_hub()
        expect(m.value('Preset') == 'Studio', f'{what}, no change: not edited ({m.value("Preset")})')
        m.tap_at(160, 420); m.settle(); edit(m, ('9', '.', '5', 'done'))
        expect('Save' in names(m) and "Don't Save" in names(m), f'{what}: a change can be saved, or undone ({names(m)[-7:]})')
        m.tap_at(30, 25); m.settle()
        expect(m.view() == LVEQ_EDIT and m.menu_up() == 1, f'{what}: Back asks')
        m.tap_sheet('dont')
        expect(m.view() == LVEQ_HUB and gain() == 4.0 and m.value('Preset') == 'Studio', f'{what}: Don\'t Save brings back the bands it had ({gain()}, {m.value("Preset")})')
        m.tap_at(160, 420); m.settle(); edit(m, ('9', '.', '5', 'done'))
        # after a restart the bands before the change are not known any more, the change is
        m = reopened(m)
        expect(m.value('Preset') == 'Studio (Edited)', f'{what}, opened again: still edited ({m.value("Preset")})')
        m.tap_at(160, 420); m.settle()
        expect('Save' in names(m) and "Don't Save" not in names(m), f'{what}: nothing to go back to, so no Don\'t Save row ({names(m)[-6:]})')
        m.tap_at(30, 25); m.settle()
        expect(m.view() == LVEQ_HUB and m.menu_up() == 0, f'{what}: Back loses nothing, so it does not ask')
        m.tap_at(160, 156); m.settle(); m.tap_item('HD 600')
        expect(m.view() == LVEQ_LIB and m.menu_up() == 1 and m.state()['name'] == 'Studio.txt' and gain() == 9.5, f'{what}: another preset asks')
        m.tap_sheet('save')
        expect(m.view() == LVEQ_HUB and m.state()['name'] == 'HD 600.txt' and b'Gain 9.5 dB' in m.fs[studio], f'{what}: Save writes the file again, then the chosen one plays ({eq_files(m)})')
        m.select('Studio.txt'); lose(); m = reopened(m)
        m.tap_at(160, 156); m.settle(); m.tap_item('HD 600')
        expect(m.view() == LVEQ_HUB and m.state()['name'] == 'HD 600.txt', f'{what}, no change: another preset does not ask')
        m.destroy()
    expect(not m.bitmaps, f'destroy frees all bitmaps ({m.bitmaps})')


def dismiss_tests(ctx):
    """Save Changes? closed by a tap beside it: where it was going is forgotten."""
    expect = ctx.expect
    m = LVPEQ(presets={'Studio.txt': SAMPLE_PRESET, 'HD 600.txt': P.AUTOEQ}); m.open_edit(); edit(m, ('3', 'done')); m = reopened(m)
    m.tap_at(160, 156); m.settle(); m.tap_item('HD 600'); m.tap_sheet('scrim')
    expect(m.view() == LVEQ_LIB and m.menu_up() == 0 and m.state()['name'] == 'Studio.txt', 'a tap beside the question stays on the list')
    m.tap_at(30, 25); m.settle(); m.tap_at(160, 420); m.settle(); m.tap_item('Save as New Preset'); m.tap_at(285, 25); m.settle()
    expect(m.view() == LVEQ_EDIT and m.state()['name'] == 'Studio (Edited).txt', f'a later Save as New Preset plays the new file, not the preset chosen before ({m.view()}, {m.state()["name"]})')
    m.destroy()
    expect(not m.bitmaps, f'destroy frees all bitmaps ({m.bitmaps})')


def balance_tests(ctx):
    """A preset with its own balance between the sides keeps it whatever the preamp, in the record and in the file."""
    expect = ctx.expect
    own = b'Preamp: -4 dB\nChannel: L\nPreamp: -2 dB\nChannel: all\nFilter 1: ON PK Fc 250 Hz Gain 4 dB Q 1.41\n'
    def shown():
        p = m.state()['preset']
        return p['automatic'], p['preamp'], p['balance']
    def choose(row): m.tap_item('Preamp'); m.tap_item(row)
    m = LVPEQ(presets={'Studio.txt': own}); m.open_edit()
    expect(shown() == (2, -4, 2), f'the file: -4 dB, the left 2 dB lower ({shown()})')
    choose('Auto')
    expect(shown() == (1, 0, 2), f'Auto keeps the balance ({shown()})')
    choose('\u22124 dB')
    expect(shown() == (2, -4, 2) and 'Save' not in names(m), f'-4 dB again: as the file ({shown()})')
    choose('Auto'); m.tap_item('Save')
    expect(m.fs[EQ_DIR + '/Studio.txt'] == own.split(b'\n', 1)[1] and shown() == (1, 0, 2) and 'Save' not in names(m), f'saved with Auto: the balance alone, read back as Auto ({m.fs[EQ_DIR + "/Studio.txt"]}, {shown()})')
    choose('\u22124 dB'); m.tap_item('Save')
    expect(m.fs[EQ_DIR + '/Studio.txt'] == own, f'saved with -4 dB: the first file ({m.fs[EQ_DIR + "/Studio.txt"]})')
    m.destroy()
    # Auto's number is the cut of both sides, not the side the balance turns down
    for side in ('L', 'R'):
        m = LVPEQ(presets={'Studio.txt': own.split(b'\n', 1)[1].replace(b'Channel: L', b'Channel: ' + side.encode())}); m.open_edit()
        got = m.value('Preamp'); m.tap_item('Preamp')
        expect(got == 'Auto \u00b7 \u22124.0 dB' and m.full_items()[0]['sub'] == '\u22124.0 dB', f'{side} 2 dB lower: Auto is -4.0 dB ({got}, {m.full_items()[0]["sub"]})')
        m.destroy()
    expect(not m.bitmaps, f'destroy frees all bitmaps ({m.bitmaps})')


def on_write(m, run):
    """run(m) at every fsync, as the player's thread gets its turn while the card or the settings are written."""
    def fire(_):
        m.on_fsync = None; run(m); m.on_fsync = fire
    m.on_fsync = fire


def player_switch(m):
    """The player's thread starts a track on USB (patch/radio.c): peqout_sync without the page being told."""
    m.out_way = 2; m.nested(PSYMS['peqout_sync'], 0)


def before_hold(m, run):
    """run(m) once, where the page is about to take the output (peqout_hold): the player's thread was first."""
    def fire(*_):
        if m.at_hold: m.at_hold = 0; run(m)
    m.at_hold = 1; at = PSYMS['peqout_hold']; m.u.hook_add(L.UC_HOOK_CODE, fire, begin=at, end=at); m.u.ctl_flush_tb()   # (it ran already: its translation has no hook)


def write_race_tests(ctx):
    """The player's thread switches to USB while the page writes: the change stays Headphones', and USB's EQ is as it was."""
    expect = ctx.expect
    usb = P.tenband(P.CURVES[1], -1, 1, bass=32)
    slot = lambda m: dict(name=P.NAME_OF(m.fs[P.SLOT[0]]).decode(), gain=P.unpack_preset(P.PRESET_OF(m.fs[P.SLOT[0]]))['bands'][0][3], bass=P.TONE_OF(m.fs[P.SLOT[0]])[0])
    done = lambda m: (m.tap_at(285, 25), m.settle())
    for what, before, act, want in (('Save', None, lambda m: m.tap_item('Save'), dict(name='Studio.txt', gain=9.5, bass=0)),
                                    ('Don\'t Save', None, lambda m: m.tap_item("Don't Save"), dict(name='Studio.txt', gain=4, bass=0)),
                                    ('Save as New Preset', lambda m: m.tap_item('Save as New Preset'), done, dict(name='Studio (Edited).txt', gain=9.5, bass=0)),
                                    ('a band\'s type', lambda m: (m.tap_at(160, 274), m.settle()), lambda m: (m.tap_at(160, 220), m.settle()), dict(name='Studio.txt', gain=9.5, bass=0))):
        m = LVPEQ(presets={'Studio.txt': SAMPLE_PRESET, 'HD 600.txt': P.AUTOEQ}); m.fs[P.SLOT[2]] = usb
        m.open_edit(); edit(m, ('9', '.', '5', 'done'))
        if before: before(m)
        on_write(m, player_switch); act(m); m.on_fsync = None
        timer(m); m.settle()
        expect(m.fs[EQ_STATE] == usb and slot(m) == want, f'{what}: USB keeps Pop and its Bass ({m.state()["name"]!r}, {m.state()["bass"]}), Headphones has the change ({slot(m)})')
        expect(m.view() == LVEQ_EDIT and m.title() == 'Pop', f'{what}: then the page shows USB\'s ({m.view()}, {m.title()})')
        m.destroy()
    def page():
        m = LVPEQ(presets={'Studio.txt': SAMPLE_PRESET, 'HD 600.txt': P.AUTOEQ}); m.fs[P.SLOT[2]] = usb; m.select('Studio.txt'); m.open_hub()
        return m
    presets = lambda m: (m.tap_at(160, 156), m.settle())
    for what, before, act, want in (('Bass', None, lambda m: (m.tap_at(PLUS_X, BASS_Y), m.settle()), dict(name='Studio.txt', gain=4, bass=1)),
                                    ('another preset', presets, lambda m: m.tap_item('HD 600'), dict(name='HD 600.txt', gain=5.5, bass=0)),
                                    ('a built-in curve', presets, lambda m: m.tap_item('Rock'), dict(name='', gain=-2, bass=0)),
                                    ('New Preset', lambda m: (presets(m), m.tap_item('New Preset')), done, dict(name='New Preset.txt', gain=0, bass=0))):
        m = page()
        if before: before(m)
        on_write(m, player_switch); act(m); m.on_fsync = None
        timer(m); m.settle()
        expect(m.fs[EQ_STATE] == usb and slot(m) == want, f'{what}: USB keeps Pop and its Bass ({m.state()["name"]!r}, {m.state()["bass"]}), Headphones has the change ({slot(m)})')
        m.destroy()
    # the player's thread is in the middle of its switch when Save is tapped: the page waits for it, and writes nothing
    m = LVPEQ(); m.fs[P.SLOT[2]] = usb; m.open_edit(); edit(m, ('9', '.', '5', 'done')); rec = m.fs[EQ_STATE]
    def finish(n): m.setword(PSYMS['po'] + 8, 0); m.on_usleep = None; player_switch(m)
    m.out_way = 2; m.setword(PSYMS['po'] + 8, 1); m.on_usleep = finish; m.tap_item('Save')
    expect(m.fs[EQ_STATE] == usb and m.fs[P.SLOT[0]] == rec and m.fs[EQ_DIR + '/Studio.txt'] == SAMPLE_PRESET, f'Save during the switch: nothing is written ({m.state()["name"]!r})')
    timer(m); m.settle()
    expect(m.title() == 'Pop' and m.word(PSYMS['po'] + 8) == 0, f'and the page follows ({m.title()})')
    m.destroy()
    expect(not m.bitmaps, f'destroy frees all bitmaps ({m.bitmaps})')


def first_look_tests(ctx):
    """The page finds the switch before the timer does: the player is told once. The player's thread found it: the page's first tap counts."""
    expect = ctx.expect
    usb = P.tenband(P.CURVES[1], -1, 1, bass=32)
    told = lambda m: [o for o in m.ops if o[0] == 'set_equalizer_value']
    def page():
        m = LVPEQ(); m.fs[P.SLOT[2]] = usb; m.select('Studio.txt'); timer(m)
        return m
    def later(m, what):
        n = len(told(m))
        for _ in range(3): timer(m); m.settle()
        expect(n == 1 and len(told(m)) == 1, f'{what}: the player rereads the record once ({n}, then {len(told(m))})')
    m = page(); m.open_hub(); on_write(m, player_switch); m.tap_at(PLUS_X, BASS_Y); m.settle(); m.on_fsync = None
    m.ops = []; m.park_and_wake()
    expect(m.fs[EQ_STATE] == usb and m.value('Preset') == 'Pop' and m.full_items()[0]['sub'] == 'For USB DAC', f'a switch during a write, then Control Center: the page shows USB\'s ({m.value("Preset")})')
    later(m, 'Control Center opened and closed first'); m.destroy()
    m = page(); m.out_way = 2; m.open_hub()
    expect(m.fs[EQ_STATE] == usb and m.value('Preset') == 'Pop', f'the page opened first shows USB\'s ({m.value("Preset")})')
    later(m, 'the page opened first'); m.destroy()
    m = page(); m.open_hub(); m.out_way = 2; m.ops = []; m.tap_at(PLUS_X, BASS_Y); m.settle()
    expect(m.fs[EQ_STATE] == usb and m.value('Bass') == '+3.2 dB', f'+ tapped first, on Headphones\' Bass: USB\'s stays ({m.value("Bass")})')
    later(m, '+ tapped first'); m.destroy()
    # Crossfeed is off on USB (patch/stereoset.c): its record goes the same way, the Equalizer off
    m = LVPEQ(); m.fs['/mnt/data/m1plus/playback-crossfeed'] = b'3\n'; timer(m); on = m.fs['/mnt/data/m1plus/playback-stereo']; m.out_way = 2; m.open_hub()
    expect(m.fs['/mnt/data/m1plus/playback-stereo'] != on and m.eq_flag() == 0, 'Crossfeed: the page opened first writes its record for USB')
    later(m, 'Crossfeed'); m.destroy()
    # the player's thread switched, and the track it starts reads the record: nothing is sent, the page is up to date from its first look
    for what, before, look in (('opened', lambda m: None, lambda m: m.open_hub()), ('back from Control Center', lambda m: m.open_hub(), lambda m: m.park_and_wake())):
        m = page(); before(m); m.ops = []; m.out_way = 2; m.call(PSYMS['peqout_sync'], 0, count=BIG); look(m)
        expect(m.value('Bass') == '+3.2 dB' and not told(m), f'{what}: USB\'s Bass, nothing sent ({m.value("Bass")}, {told(m)})')
        m.tap_at(PLUS_X, BASS_Y); m.settle()
        expect(m.value('Bass') == '+3.3 dB' and m.state()['bass'] == 33, f'{what}: the first + counts ({m.value("Bass")}, {m.state()["bass"]})')
        timer(m); m.settle()
        expect(m.value('Bass') == '+3.3 dB' and m.state()['bass'] == 33 and m.state()['name'] == '', f'{what}: and stays after the timer ({m.value("Bass")})')
        m.destroy()
    expect(not m.bitmaps, f'destroy frees all bitmaps ({m.bitmaps})')


def front_race_tests(ctx):
    """The player's thread switches to USB as the page comes back from Control Center, before it reads the record: what was open closes."""
    expect = ctx.expect
    changed = P.pack_state(1, P.pack_preset([(1, 0, 250, 7.0, 1.41)], -4.0), b'Studio.txt', edited=1)
    for what, title, left in (('New Preset', None, LVEQ_LIB), ('Save as New Preset', 'Save as New Preset', LVEQ_EDIT), ('Preamp', 'Preamp', LVEQ_EDIT), ('a band', '250 Hz', LVEQ_EDIT)):
        m = LVPEQ(); m.fs[P.SLOT[2]] = changed
        if title: m.open_edit(); m.tap_item(title)
        else: m.open_presets(); m.tap_item('New Preset')
        timer(m); m.settle(); was = m.view(); before_hold(m, player_switch); m.park_and_wake()
        expect(m.at_hold == 0, f'{what}: the switch came as the page took the output'); expect(was != left and m.view() == left, f'{what}: it closes, on USB\'s ({was}, {m.view()})')
        if m.view() == LVEQ_NAME: m.tap_at(285, 25); m.settle()
        expect(m.fs[EQ_STATE] == changed and eq_files(m) == ['Studio.txt'], f'{what}: USB\'s change stays ({m.state()["name"]!r}, {eq_files(m)})')
        m.destroy()
    expect(not m.bitmaps, f'destroy frees all bitmaps ({m.bitmaps})')


def failed_switch_tests(ctx):
    """USB is plugged in and Headphones' EQ cannot be filed: it plays on and the page says so, and nothing changes it until the switch is done."""
    expect = ctx.expect
    usb = P.tenband(P.CURVES[1], -1, 1, bass=32)
    out = '/mnt/data/m1plus/playback-eq-output'
    def page():
        m = LVPEQ(presets={'Studio.txt': SAMPLE_PRESET, 'HD 600.txt': P.AUTOEQ}); m.fs[P.SLOT[2]] = usb; m.select('Studio.txt'); m.open_hub(); timer(m)
        return m
    plus = lambda m: (m.tap_at(PLUS_X, BASS_Y), m.settle())
    back = lambda m, n: [(m.tap_at(30, 25), m.settle()) for _ in range(n)]
    done = lambda m, name: (m.call(PSYMS['lvkb_set_text'], a0=m.cstr(name), count=100000), m.tap_at(285, 25), m.settle())
    sheet = lambda m, y: (m.tap_item('Preset'), m.hold(160, 348), m.tap_at(160, y), m.settle())   # Studio's
    acts = (('+', plus, 0), ('a drag', lambda m: m.slide(BASS_Y, 160, 230), 0), ('the switch', lambda m: m.tap_item('Equalizer'), 0),
            ('a preset', lambda m: (m.tap_item('Preset'), m.tap_item('HD 600')), 1), ('a curve', lambda m: (m.tap_item('Preset'), m.tap_item('Rock')), 1),
            ('New Preset', lambda m: (m.tap_item('Preset'), m.tap_item('New Preset'), m.tap_at(285, 25), m.settle()), 2),
            ('a band', lambda m: (m.tap_item('Edit Bands'), m.tap_at(235, 220), m.settle(), m.tap_item('Add Band')), 1),
            ('Rename Preset', lambda m: (m.tap_item('Edit Bands'), m.tap_item('Rename Preset'), done(m, 'Desk')), 2), ('a held file, Rename Preset', lambda m: (sheet(m, 368), done(m, 'Desk')), 2),
            ('Delete Preset', lambda m: (m.tap_item('Edit Bands'), m.confirm(True), m.tap_item('Delete Preset')), 1), ('a held file, Delete Preset', lambda m: (m.confirm(True), sheet(m, 412)), 1))
    for where, fail in (('Headphones\' slot', P.SLOT[0]), ('the owner', out)):
        m = page(); mine = m.fs[EQ_STATE]; m.fail = {('rename', fail)}; m.out_way = 2; timer(m); m.settle()
        hub = lambda: (m.full_items()[0]['sub'], m.value('Preset'), m.value('Bass'), m.eq_flag())
        for what, act, views in acts:
            m.toasts = []; act(m); m.settle()
            said = 'Failed To Delete Preset' if 'Delete' in what else 'Not saved'
            expect(m.fs[EQ_STATE] == mine and m.eq_flag() == 1 and set(m.toasts) == {said} and eq_files(m) == ['HD 600.txt', 'Studio.txt'], f'{where} fails, {what}: refused ({m.state()["name"]!r}, {m.state()["bass"]}, {m.toasts}, {eq_files(m)})')
            back(m, views); expect(hub() == ('For Headphones', 'Studio', '0.0 dB', 1), f'{what}: the page shows what plays, and whose it is {hub()}')
        m.fail = set(); timer(m); m.settle()
        expect(m.fs[EQ_STATE] == usb and m.fs[P.SLOT[0]] == mine and hub()[:3] == ('For USB DAC', 'Pop', '+3.2 dB'), f'{where}: written later, USB has its own and Headphones is as it was {hub()}, {P.TONE_OF(m.fs[P.SLOT[0]])[0]}')
        m.destroy()
    m = page(); m.fail = {('rename', P.SLOT[0])}; m.out_way = 2; timer(m); m.settle(); m.fail = set(); m.toasts = []; plus(m)
    expect(m.fs[EQ_STATE] == usb and m.full_items()[0]['sub'] == 'For USB DAC' and m.value('Bass') == '+3.2 dB' and not m.toasts, f'the tap itself finds the storage back: the page follows ({m.full_items()[0]["sub"]}, {m.value("Bass")}, {m.toasts})')
    plus(m); expect(m.state()['bass'] == 33 and P.TONE_OF(m.fs[P.SLOT[0]])[0] == 0, f'and the next + is USB\'s ({m.state()["bass"]})')
    m.destroy()
    m = page(); m.fail = {('rename', P.SLOT[0])}; m.out_way = 2; timer(m); m.out_way = 0; timer(m); m.settle(); m.toasts = []; plus(m)
    expect(m.state()['bass'] == 1 and not m.toasts, f'USB unplugged again: Headphones\' Bass moves ({m.state()["bass"]}, {m.toasts})')
    m.destroy()
    # the switch fails while Delete Preset asks
    def switch(m): m.fail = {('rename', P.SLOT[0])}; m.out_way = 2; timer(m, nested=True)
    m = page(); mine = m.fs[EQ_STATE]; m.tap_item('Edit Bands'); m.confirm(True); m.on_confirm = switch; m.tap_item('Delete Preset')
    expect(m.fs[EQ_STATE] == mine and m.eq_flag() == 1 and eq_files(m) == ['HD 600.txt', 'Studio.txt'], f'it fails under Delete Preset\'s question: refused ({eq_files(m)}, {m.eq_flag()})')
    m.destroy()
    # a switch that is done does not stop either: the file is the one that was asked for, whatever output plays
    for what, act, files in (('Rename Preset', lambda m: done(m, 'Desk'), ['Desk.txt', 'HD 600.txt']), ('Delete Preset', lambda m: (m.confirm(True), m.tap_item('Delete Preset')), ['HD 600.txt'])):
        m = page(); m.tap_item('Edit Bands')
        if 'Rename' in what: m.tap_item(what)
        m.out_way = 2; m.toasts = []; act(m); m.settle(); slot = (P.MODE_OF(m.fs[P.SLOT[0]])[0], P.NAME_OF(m.fs[P.SLOT[0]]).decode())
        expect(eq_files(m) == files and m.fs[EQ_STATE] == usb and not m.toasts, f'{what}, the first thing on USB: done ({eq_files(m)}, {m.toasts})')
        expect(slot == ((1, 'Desk.txt') if 'Rename' in what else (0, '')), f'{what}: Headphones\' slot follows {slot}')
        m.destroy()
    expect(not m.bitmaps, f'destroy frees all bitmaps ({m.bitmaps})')


def pick_switch_tests(ctx):
    """New Preset's name or a download is open when the output switches: it does not play on the new output, whose unsaved change stays."""
    expect = ctx.expect
    changed = P.pack_state(1, P.pack_preset([(1, 0, 250, 7.0, 1.41)], -4.0), b'Studio.txt', edited=1)
    pop = P.tenband(P.CURVES[1], -1, 1)
    def switch(m, told): m.out_way = 2; timer(m) if told else m.call(PSYMS['peqout_sync'], 0, count=BIG); m.settle()
    def back(m): m.tap_at(285, 25); m.settle()
    for told in (1, 0):   # the page was told, or the player's thread switched and the page finds out at Done
        m = LVPEQ(); m.fs[P.SLOT[2]] = changed; m.open_presets(); m.tap_item('New Preset'); switch(m, told)
        if not told: back(m)
        expect(m.view() == LVEQ_LIB and m.fs[EQ_STATE] == changed and eq_files(m) == ['Studio.txt'], f'New Preset, told={told}: its name entry closes, USB\'s change stays ({m.view()}, {eq_files(m)})')
        m.tap_item('New Preset')
        expect(m.view() == LVEQ_LIB and m.menu_up() == 1, f'told={told}: New Preset again asks about USB\'s change')
        m.destroy()
    site = lambda: ae_site(presets={ae_purl(HD600): {'body': P.AUTOEQ}})
    name = 'Sennheiser HD 600.txt'
    for told in (1, 0):
        m = ae_open(site()); m.fs[P.SLOT[2]] = changed; ae_type(m, 'hd 600'); ae_tap(m, 0); switch(m, told); ae_settle(m)
        expect(m.view() == LVEQ_LIB and m.fs[EQ_STATE] == changed, f'a download, told={told}: the search closes, USB\'s change stays ({m.view()}, {m.state()["name"]!r})')
        m.destroy()
        m = ae_open(site()); m.fs[P.SLOT[2]] = pop; ae_type(m, 'hd 600'); ae_tap(m, 0); switch(m, told); ae_settle(m)
        expect(m.view() == LVEQ_AUTOEQ and m.fs[EQ_STATE] == pop and eq_files(m) == [name] and ae_rows(m)[0][1:] != ('In use', LVC_TAIL_CHECK), f'nothing unsaved on USB, told={told}: the file is kept and does not play ({m.view()}, {eq_files(m)}, {ae_rows(m)[0]})')
        ae_tap(m, 0); ae_settle(m)
        expect(m.state()['name'] == name and ae_rows(m)[0][1] == 'In use', f'told={told}: a tap plays it there ({m.state()["name"]!r}, {ae_rows(m)[0]})')
        m.destroy()
    expect(not m.bitmaps, f'destroy frees all bitmaps ({m.bitmaps})')


def same_name_tests(ctx):
    """Two outputs play the same file, which is gone: one's bands are never the way back for the other's change."""
    expect = ctx.expect
    changed = P.pack_state(1, P.pack_preset([(1, 0, 250, 7.0, 1.41), (1, 0, 900, 2.0, 1.41)], -4.0), b'Studio.txt', edited=1)
    for told in (1, 0):
        m = LVPEQ(); m.select('Studio.txt'); m.fs.pop(EQ_DIR + '/Studio.txt'); m.fs[P.SLOT[2]] = changed
        m.open_hub(); m.tap_at(160, 420); m.settle(); edit(m, ('9', '.', '5', 'done'))
        expect("Don't Save" in names(m), 'Headphones: its change can be undone')
        m.out_way = 2
        if told: timer(m); m.settle()
        else: m.tap_item("Don't Save")
        expect(m.fs[EQ_STATE] == changed and gains(m.state()) == [7.0, 2.0] and m.value('Preamp') == '\u22124.0 dB', f'told={told}: USB has its own bands ({gains(m.state())})')
        expect('Save' in names(m) and "Don't Save" not in names(m), f'told={told}: and no Don\'t Save, for what it had before is not known ({names(m)[-6:]})')
        m.destroy()
    expect(not m.bitmaps, f'destroy frees all bitmaps ({m.bitmaps})')


def kb_park_wake_tests(ctx):
    """The keyboard's text and state survive the pull-down on the name entry and on the AutoEq search."""
    expect = ctx.expect
    m = LVPEQ()
    m.put(AE_INDEX, SAMPLE_AE_INDEX)
    m.put(AE_STAMP, b'2000000000\n')   # fresh stamp so no background download triggers
    m.open_presets(); m.hold(160, 288); m.tap_at(160, 368); m.settle()   # Studio: Rename Preset
    expect(m.view() == LVEQ_NAME, f'the name entry ({m.view()})')
    m.call(PSYMS['lvkb_set_text'], a0=m.cstr('MyCustomEQ'), count=100000); m.tick(4)
    expect(m.kb_text() == 'MyCustomEQ' and m.kb_shown() == 1, f'typed ({m.kb_text()!r}, shown={m.kb_shown()})')
    r = m.park_and_wake()
    expect(r == 0 and m.view() == LVEQ_NAME and m.kb_text() == 'MyCustomEQ' and m.kb_shown() == 1, f'the name entry keeps its text and keyboard (r={r}, {m.kb_text()!r}, shown={m.kb_shown()})')
    m.call(PSYMS['lvkb_show'], a0=0, count=100000); m.settle()
    expect(m.kb_shown() == 0, 'keyboard hidden before second park')
    r2 = m.park_and_wake()
    expect(r2 == 0 and m.kb_text() == 'MyCustomEQ' and m.kb_shown() == 0, f'and a hidden keyboard stays hidden (r={r2}, {m.kb_text()!r}, shown={m.kb_shown()})')
    m.tap_at(30, 25); m.settle(); m.tap_at(160, 86); m.settle()   # Back, then Download from AutoEq
    expect(m.view() == LVEQ_AUTOEQ, f'entered LVEQ_AUTOEQ ({m.view()})')
    m.call(PSYMS['lvkb_set_text'], a0=m.cstr('hd 600'), count=100000); m.tick(4)
    r3 = m.park_and_wake()
    expect(r3 == 0 and m.view() == LVEQ_AUTOEQ and m.kb_text() == 'hd 600' and m.kb_shown() == 1, f'the search keeps its text and keyboard (r={r3}, {m.kb_text()!r}, shown={m.kb_shown()})')
    m.destroy()
    expect(not m.bitmaps, f'destroy frees all bitmaps ({m.bitmaps})')


def ae_purl(path):
    return AE_BASE + path + '/' + path.rsplit('/', 1)[1] + '%20ParametricEQ.txt'


def ae_site(index=AE_INDEX_DATA, presets=None, log=None, index_over=None):
    """Scripted AutoEq site: results/INDEX.md, presets by url, 404 for anything else."""
    presets = presets or {}

    def f(url, o):
        if log is not None: log.append((url, dict(o)))
        if url == AE_BASE + 'INDEX.md': return {'body': index, **(index_over or {})}
        if url in presets:
            v = presets[url]
            return v if isinstance(v, dict) else {'body': v}
        return {'rc': 22, 'code': 404}
    return f


def ae_jobs(m):
    """Run any pending worker thread started by the payload to completion."""
    n = 0
    while m.thread and n < 4:
        th, m.thread = m.thread, None
        PCN.work(m, th); n += 1
    return n


def ae_st(m):
    return (m.call(PSYMS['pn_eq_state'], count=1 << 30),
            m.call(PSYMS['pn_eq_code'], count=1 << 30),
            m.call(PSYMS['pn_eq_mode'], count=1 << 30))


def ae_start_index(m):
    m.thread = None
    return m.call(PSYMS['pn_eq_index'], count=1 << 30)


def ae_start_get(m, path, stamp='# AutoEq: x'):
    m.thread = None
    return m.call(PSYMS['pn_eq_get'], a0=m.cstr(path), a1=m.cstr(stamp), count=1 << 30)


def ae_cut(name):
    """Name kept by lveq_ae_parse: at most 63 UTF-8 bytes, cut on a character boundary."""
    return name.encode()[:63].decode('utf-8', 'ignore')


def ae_py_parse(line):
    """Python oracle for a single AutoEq INDEX.md line."""
    name, rest = line[3:].split('](./', 1)
    path, by = rest.split(') by ', 1)
    src, _, tgt = by.partition(' on ')
    kind = path.split('/')[1]
    form = 1 if kind.endswith('over-ear') else 2 if kind.endswith('in-ear') else 3 if kind.endswith('earbud') else 0
    return ae_cut(name), src, tgt, form, path


def ae_oracle(lines, query, cap=20):
    """Expected search rows: every word a case-insensitive substring of name, ordered by tier then file order."""
    words = query.lower().split()
    out = []
    for l in lines:
        name, src, tgt, form, path = ae_py_parse(l)
        n = name.lower()
        if not words or not all(w in n for w in words): continue
        tier = 0 if n == ' '.join(words) else 1 if n.startswith(words[0]) else 2
        out.append((tier, len(out), name, src, tgt, form, path))
    out.sort(key=lambda t: (t[0], t[1]))
    return [(name, src, tgt, form, path) for _, _, name, src, tgt, form, path in out[:cap]]


def ae_sub_of(src, tgt, form):
    return ' · '.join([src] + ([{1: 'Over-ear', 2: 'In-ear', 3: 'Earbud'}[form]] if form else []) + ([tgt] if tgt else []))


def ae_enc(s):
    return quote(s, safe='&()+,-._')


def ae_line(name, src='oratory1990', kind='over-ear', tgt=''):
    return f'- [{name}](./{ae_enc(src)}/{ae_enc((tgt + " " if tgt else "") + kind)}/{ae_enc(name)}) by {src}' + (f' on {tgt}' if tgt else '')


def ae_synth(lines, eol='\n'):
    return (eol.join(['# Index', 'This is a list.', ''] + lines) + eol).encode()


def ae_rows(m):
    """Result rows currently in the LVEQ_AUTOEQ model: [(title, sub, tail)]."""
    its = m.full_items()
    if len(its) < 2 or its[1]['kind'] != LVC_HDR:
        return []
    return [(it['title'], it['sub'], it['tail']) for it in its[2:]]


def ae_open(site_=None, index=AE_INDEX_DATA, stamp=AE_WALL, eq_files=None, wall=AE_WALL, wifi=4, auto_settle=False):
    """Open LVPEQ and navigate Hub -> Presets -> AutoEq with configured index, stamp, EQ files, and site."""
    m = LVPEQ()
    m.present.add(PCN.CA)
    m.curl_site = site_ or (lambda url, o: {'rc': 6})
    m.wall = wall
    m.wifi = wifi
    m.dirs.update({'/mnt/mmc', '/mnt/mmc/.m1plus', AE_DIR, EQ_DIR})
    if index is not False and index is not None:
        m.fs[AE_INDEX] = index
        if stamp is not None:
            m.fs[AE_STAMP] = f'{stamp}\n'.encode()
    m.open_hub()
    m.tap_at(160, 156); m.settle()   # Hub -> Presets
    # Configure EQ folder contents cleanly before entering AutoEq
    for k in [p for p in m.fs if p.startswith(EQ_DIR + '/')]:
        del m.fs[k]
    for name, body in (eq_files or {}).items():
        m.put(f'{EQ_DIR}/{name}', body)
    m.tap_at(160, 86)                # Presets -> Download from AutoEq
    if auto_settle:
        ae_settle(m)
    else:
        m.tick(4)
    return m


def ae_settle(m, limit=40):
    """Advance LVGL ticks and run any spawned AutoEq worker until all pending work completes."""
    seen = []
    for _ in range(limit):
        m.us += 200000
        m.tick(1); seen += m.calls
        if m.thread:
            ae_jobs(m)
        else:
            still = m.call(PSYMS['lveq_work'], count=BIG); seen += m.calls
            if not still and not m.thread:
                m.tick(1); seen += m.calls
                if not m.thread:
                    m.calls = seen
                    return
    raise AssertionError('AutoEq work did not settle')


def ae_type(m, text, go=False):
    """Type query text into the LVGL AutoEq keyboard and let the debounced (or Go) search apply."""
    m.call(PSYMS['lvkb_set_text'], a0=m.cstr(text), count=200000)
    m.call(PSYMS['lveq_act'], a0=LVK_GO if go else LVK_CHANGE, a1=0, count=BIG)
    ae_settle(m)


def ae_tap(m, row):
    """Tap AutoEq result row `row` (0-based) via lveq_act(LVC_TAP, 2 + row)."""
    m.call(PSYMS['lveq_act'], a0=LVC_TAP, a1=2 + row, count=BIG)


def ae_parse_one(m, row0_addr, raw):
    """Run lveq_ae_consider on `raw` with empty terms (exercising lveq_ae_parse directly) and unpack lveq_ae_ent."""
    m.call(PSYMS['lveq_ae_apply'], count=BIG)   # resets ae_nres = 0 with empty ae_typed
    buf = m.alloc(len(raw) + 1)
    m.u.mem_write(buf, raw + b'\0')
    m.u.mem_write(row0_addr, b'\xaa' * AE_ENT.size)
    m.call(PSYMS['lveq_ae_consider'], a0=buf, a1=len(raw), count=2000000)
    blob = bytes(m.u.mem_read(row0_addr, AE_ENT.size))
    if blob == b'\xaa' * AE_ENT.size:
        return 0, None
    name, src, tgt, form, _tier, path = AE_ENT.unpack(blob)
    cs = lambda b: b.split(b'\0')[0].decode('utf-8')
    return 1, (cs(name), cs(src), cs(tgt), form, cs(path))


def ae_net_machine(site_=None, index=True, stamp=AE_WALL, **kw):
    """Lightweight PCN.NM machine for direct pn_eq_* worker tests (no LVGL window overhead)."""
    m = PCN.NM()
    m.u.reg_write(P.UC_MIPS_REG_CP0_STATUS, m.u.reg_read(P.UC_MIPS_REG_CP0_STATUS) | P.FR)
    m.dirs.update({'/mnt/mmc', '/mnt/mmc/.m1plus', AE_DIR, EQ_DIR})
    m.present.add(PCN.CA)
    m.curl_site = site_ or (lambda url, o: {'rc': 6})
    m.jinit()
    m.wall = AE_WALL
    if index is True: index = AE_INDEX_DATA
    if index is not False and index is not None: m.fs[AE_INDEX] = index
    if index is not False and index is not None and stamp is not None: m.fs[AE_STAMP] = f'{stamp}\n'.encode()
    for k, v in kw.items(): setattr(m, k, v)
    return m


def autoeq_parse_install_tests(ctx):
    """AutoEq index parsing, search ranking/tiers, LVGL result rows, naming/stamp rules, install & failures."""
    expect = ctx.expect
    ae_presets = {ae_purl(p_): P.AUTOEQ for p_ in (HD600, HD600_RTINGS, HD600_CRINACLE)}
    lines = [l for l in AE_INDEX_DATA.decode().split('\n') if l.startswith('- [')]

    # 1. Index line parsing (lveq_ae_parse via lveq_ae_consider): all 60 real fixture lines + edge & invalid cases
    m = ae_open(ae_site())
    expect(m.view() == LVEQ_AUTOEQ and m.kb_shown() == 1, f'AutoEq opens ready with keyboard up (view={m.view()}, kb={m.kb_shown()})')
    its0 = m.full_items()
    expect(its0[0]['kind'] == LVC_FIELD and its0[2] == dict(kind=LVC_NOTE, tail=0, flags=its0[2]['flags'], val=0, title_ptr=its0[2]['title_ptr'], title='Search', sub='', value=''),
           f'initial empty AutoEq model shows search field + Search note ({its0})')
    # Discover lveq.ae_rows[0].e address cleanly via model item pointer (zero hardcoded lveq struct offsets)
    ae_type(m, 'hd 600')
    row0_addr = m.full_items()[2]['title_ptr']
    ae_type(m, '')
    bad = []
    for l in lines:
        r, got = ae_parse_one(m, row0_addr, l.encode())
        if r != 1 or got != ae_py_parse(l):
            bad.append((l[:60], got))
    expect(len(lines) == 60 and not bad, f'all 60 real INDEX.md lines parse as expected (bad={bad[:2]})')
    r_cr, got_cr = ae_parse_one(m, row0_addr, lines[0].encode() + b'\r')
    expect(r_cr == 1 and got_cr == ae_py_parse(lines[0]), 'CRLF line ending stripped by lveq_ae_parse')
    # Parentheses in name & path, ampersand in target, 63-byte cut
    l_par = '- [Fischer Audio Oldskool RPM 33 1-3 (Zeppelin & Co Limited Edition)](./crinacle/GRAS%2043AG-7%20over-ear/Fischer%20Audio%20Oldskool%20RPM%2033%201-3%20(Zeppelin%20&%20Co%20Limited%20Edition)) by crinacle on GRAS 43AG-7'
    r_p, got_p = ae_parse_one(m, row0_addr, l_par.encode())
    expect(r_p == 1 and got_p[0] == ae_cut('Fischer Audio Oldskool RPM 33 1-3 (Zeppelin & Co Limited Edition)')
           and got_p[1:3] == ('crinacle', 'GRAS 43AG-7') and got_p[4].endswith('%20(Zeppelin%20&%20Co%20Limited%20Edition)'),
           f'name with parens/& and path with "): cut at 63 bytes ({got_p})')
    l_amp = '- [Sennheiser HD 25](./Rtings/Bruel%20&%20Kjaer%205128%20over-ear/Sennheiser%20HD%2025) by Rtings on Bruel & Kjaer 5128'
    expect(ae_parse_one(m, row0_addr, l_amp.encode())[1][1:3] == ('Rtings', 'Bruel & Kjaer 5128'), 'target with ampersand parsed')
    for kind, form in (('over-ear', 1), ('in-ear', 2), ('earbud', 3), ('HMS%20II.3%20earbud', 3), ('711%20in-ear', 2), ('misc', 0), ('over-earx', 0)):
        r_k, got_k = ae_parse_one(m, row0_addr, f'- [N](./S/{kind}/N) by S'.encode())
        expect(r_k == 1 and got_k[3] == form, f'form directory "{kind}" -> {form}')
    for what, raw in (('heading', '# Index'), ('prose', 'This is a list of all equalization profiles.'), ('empty', ''),
                      ('no source', '- [N](./S/over-ear/N)'), ('empty name', '- [](./S/over-ear/N) by S'),
                      ('1-level path', '- [N](./S/N) by S'), ('3-level path', '- [N](./S/a/b/N) by S'),
                      ('empty source', '- [N](./S/over-ear/N) by '), ('200-byte path', f'- [N](./S/over-ear/{"x" * 190}) by S'),
                      ('24-byte source', f'- [N](./S/over-ear/N) by {"s" * 24}'), ('24-byte target', f'- [N](./S/over-ear/N) by S on {"t" * 24}'),
                      ('no link', '- N by S'), ('no ./', '- [N](S/over-ear/N) by S'), ('too short', '- [a](./b)')):
        expect(ae_parse_one(m, row0_addr, raw.encode())[0] == 0, f'lveq_ae_parse rejects {what}')
    expect(ae_parse_one(m, row0_addr, f'- [N](./S/over-ear/{"x" * 180}) by S'.encode())[0] == 1, '188-byte path accepted')
    cjk = '周杰倫' * 30
    r_c, got_c = ae_parse_one(m, row0_addr, f'- [{cjk}](./S/over-ear/N) by S'.encode())
    expect(r_c == 1 and cjk.startswith(got_c[0]) and 60 <= len(got_c[0].encode()) <= 63,
           f'UTF-8 name > 63 bytes cut cleanly at character boundary ({len(got_c[0].encode())} bytes)')

    # 2. Search ranking / tier matching against oracle on real 60-line INDEX.md + synthetic edge cases
    queries = ('hd 600', 'HD 6', 'sennheiser hd 650', 'airpods pro', 'k371', 'zeppelin', '2020',
               '  hd   600 ', 'hd', 'aero', 'sennheiser', 'hd 600 (2020)', 'SENNHEISER HD 600', 'sennheiser hd 600')
    bad_q = []
    for q in queries:
        ae_type(m, q)
        want = ae_oracle(lines, q)
        got = ae_rows(m)
        if len(got) != len(want) or not all(g == (w[0], ae_sub_of(*w[1:4]), LVC_TAIL_PLUS) for g, w in zip(got, want)):
            bad_q.append((q, got[:2], want[:2]))
    expect(not bad_q, f'all {len(queries)} real INDEX.md queries match oracle tiers/order/subtitles ({bad_q[:2]})')
    # Debounce + Go key behaviour
    m.call(PSYMS['lvkb_set_text'], a0=m.cstr('k371'), count=200000)
    m.call(PSYMS['lveq_act'], a0=LVK_CHANGE, a1=0, count=BIG)
    m.tick(1)   # only 16 ms elapsed < 160 ms debounce
    expect(ae_rows(m)[0][0] == 'Sennheiser HD 600', 'LVK_CHANGE debounces before 160 ms')
    ae_settle(m)
    expect(ae_rows(m)[0][0] == 'AKG K371' and m.kb_shown() == 1, 'debounced search updates rows while keeping keyboard open')
    ae_type(m, 'airpods pro', go=True)
    expect(ae_rows(m)[0][0] == 'Apple AirPods Pro' and m.kb_shown() == 0, 'LVK_GO searches immediately and hides keyboard')
    # Regression T17: dragging AutoEq result list dismisses keyboard, and changing query resets scroll to top
    ae_type(m, 'sennheiser')
    m.call(PSYMS['lvkb_show'], a0=1, count=100000); m.settle()
    expect(m.kb_shown() == 1 and len(ae_rows(m)) >= 6, f'sennheiser shows scrollable list with keyboard up ({len(ae_rows(m))})')
    m.point('down', 160, 190); m.tick(2)
    for y_ in (170, 140, 110, 80): m.point('move', 160, y_); m.tick(2)
    m.point('up', 160, 80); m.settle()
    expect(m.kb_shown() == 0 and m.call(PSYMS['lvc_off'], count=10000) > 0,
           f'dragging AutoEq list dismisses keyboard and scrolls (kb={m.kb_shown()}, off={m.call(PSYMS["lvc_off"], count=10000)})')
    ae_type(m, 'hd 600')
    expect(m.call(PSYMS['lvc_off'], count=10000) == 0,
           f'changing AutoEq query resets scroll offset to 0 (off={m.call(PSYMS["lvc_off"], count=10000)})')
    m.destroy()

    # Synthetic search2 edge cases: tiers, multi-word order, empty/no results, cap 20 & displacement, >255B line, CRLF, >4 words, subtitles
    m = ae_open(index=ae_synth([ae_line('Zed Foo'), ae_line('Foo Bar'), ae_line('Foo'), ae_line('Bar Foo'),
                                ae_line('foo', src='Rtings'), ae_line('FOO BAR 2'), ae_line('Fool')]))
    ae_type(m, 'foo')
    expect([r[0] for r in ae_rows(m)] == ['Foo', 'foo', 'Foo Bar', 'FOO BAR 2', 'Fool', 'Zed Foo', 'Bar Foo'],
           f'tier 0 (exact) -> tier 1 (prefix) -> tier 2 (substring) preserving file order ({[r[0] for r in ae_rows(m)]})')
    ae_type(m, 'FOO bar')
    expect([r[0] for r in ae_rows(m)] == ['Foo Bar', 'FOO BAR 2', 'Bar Foo'], 'multi-word match: exact first, then prefix of first word, then rest')
    ae_type(m, 'bar foo')
    expect([r[0] for r in ae_rows(m)] == ['Bar Foo', 'Foo Bar', 'FOO BAR 2'], 'reversed multi-word changes exact match tier')
    ae_type(m, '')
    expect(ae_rows(m) == [] and m.full_items()[2]['title'] == 'Search', 'empty query restores Search note')
    ae_type(m, 'nothing')
    expect(ae_rows(m) == [] and m.full_items()[2]['title'] == 'No Results', 'unmatched query shows No Results')
    m.fs[AE_INDEX] = ae_synth([ae_line(f'Foo {i:02d}') for i in range(100)])
    ae_type(m, 'foo')
    expect([r[0] for r in ae_rows(m)] == [f'Foo {i:02d}' for i in range(20)], '100 matches capped at first 20')
    m.fs[AE_INDEX] = ae_synth([ae_line(f'X Foo {i:02d}') for i in range(30)] + [ae_line('Foo Late'), ae_line('Foo')])
    ae_type(m, 'foo')
    expect([r[0] for r in ae_rows(m)] == ['Foo', 'Foo Late'] + [f'X Foo {i:02d}' for i in range(18)],
           'late tier 0 & tier 1 displace tier 2 entries when 20 rows are full')
    long_line = ae_line('Foo Long ' + 'x' * 260)
    m.fs[AE_INDEX] = ae_synth([ae_line('Foo A'), long_line, ae_line('Foo B')]).rstrip(b'\n')
    ae_type(m, 'foo')
    expect(len(long_line) > 255 and [r[0] for r in ae_rows(m)] == ['Foo A', 'Foo B'],
           'lines over 255 bytes skipped cleanly; final line without trailing LF still parsed')
    m.fs[AE_INDEX] = ae_synth([ae_line('Foo A'), ae_line('Foo B', src='Rtings')], eol='\r\n')
    ae_type(m, 'foo')
    expect([(r[0], r[1]) for r in ae_rows(m)] == [('Foo A', 'oratory1990 · Over-ear'), ('Foo B', 'Rtings · Over-ear')], 'CRLF index parsed cleanly')
    m.fs[AE_INDEX] = ae_synth([ae_line('a b c d e')])
    ae_type(m, 'a b c d zzz')
    expect([r[0] for r in ae_rows(m)] == ['a b c d e'], 'terms past the 4th (LVEQ_AE_TERMS) ignored')
    m.fs[AE_INDEX] = ae_synth([ae_line('H1', kind='in-ear', tgt='711'), ae_line('H2', src='Rtings', kind='earbud'), ae_line('H3', kind='misc')])
    ae_type(m, 'h')
    expect([r[1] for r in ae_rows(m)] == ['oratory1990 · In-ear · 711', 'Rtings · Earbud', 'oratory1990'],
           'row subtitle formats Source · Kind · Target, omitting unknown kind or empty target')
    m.destroy()

    # 3. Missing index download on open, failure + Try Again retry, stale background refresh, missing index on search
    log = []
    m = ae_open(ae_site(log=log), index=False)
    its = m.full_items()
    expect(its[2]['title'] == 'Downloading List…' and its[2]['tail'] == LVC_TAIL_SPINNER and m.kb_shown() == 0,
           f'missing index shows Downloading List… spinner and hides keyboard ({its[2]})')
    ae_settle(m)
    expect([u for u, _ in log] == [AE_BASE + 'INDEX.md'] and m.fs.get(AE_INDEX) == AE_INDEX_DATA and m.kb_shown() == 1,
           'list download completes, saves index.md, and shows keyboard')
    ae_type(m, 'hd 600')
    expect(len(ae_rows(m)) == 13, 'downloaded index searchable immediately (13 HD 600 entries)')
    # Index deleted from card while page is open -> next search re-downloads it
    del m.fs[AE_INDEX]
    ae_type(m, 'k371')
    expect(m.fs.get(AE_INDEX) == AE_INDEX_DATA and len(ae_rows(m)) == 6, 'deleted index re-downloaded automatically on search')
    m.destroy()

    # List download failure states + Try Again pill retry
    for what, resp, word in (('Wi-Fi off', None, 'No Wi-Fi'), ('no network', {'rc': 6}, "Can't connect"),
                             ('cert error', {'rc': 60}, 'Certificate problem'), ('HTTP 404', {'rc': 22, 'code': 404}, 'Server error')):
        m = ae_open(ae_site(index_over=resp or {}), index=False, wifi=-1 if resp is None else 4, auto_settle=True)
        its = m.full_items()
        expect(len(its) == 4 and its[2]['kind'] == LVC_NOTE and its[2]['title'] == word
               and its[3]['kind'] == LVC_PILL and its[3]['title'] == 'Try Again' and m.kb_shown() == 0,
               f'list failure ({what}) shows "{word}" + Try Again pill ({its[2:]})')
        m.wifi, m.curl_site = 4, ae_site()
        m.call(PSYMS['lveq_act'], a0=LVC_TAP, a1=3, count=BIG)   # tap Try Again pill
        ae_settle(m)
        expect(m.fs.get(AE_INDEX) == AE_INDEX_DATA and m.kb_shown() == 1, f'Try Again recovers from {what}')
        m.destroy()

    # Stale index background refresh (lveq_ae_stale): >30d / missing stamp / future stamp refresh silently; <=30d / unset clock skip
    new_idx = AE_INDEX_DATA + ae_line('Zzz Brand New').encode() + b'\n'
    for what, stp, wall, again in (('30d + 1s', AE_WALL - 30 * 86400 - 1, AE_WALL, True),
                                   ('exact 30d', AE_WALL - 30 * 86400, AE_WALL, False),
                                   ('no stamp', None, AE_WALL, True),
                                   ('future stamp', AE_WALL + 5000, AE_WALL, True),
                                   ('clock unset', None, 1000, False)):
        log = []
        m = ae_open(ae_site(index=new_idx, log=log), stamp=stp, wall=wall)
        expect(m.kb_shown() == 1 and m.full_items()[2]['title'] == 'Search', f'{what}: opens ready immediately with old index')
        ae_type(m, 'zzz')
        expect(bool(log) == again and ([r[0] for r in ae_rows(m)] == ['Zzz Brand New']) == again,
               f'stale check ({what}): refresh={again}')
        if again:
            expect(m.fs[AE_INDEX] == new_idx and m.fs[AE_STAMP] == f'{wall}\n'.encode(), f'{what}: new index and stamp persisted')
        m.destroy()
    # Failed background refresh is silent and preserves old index
    m = ae_open(ae_site(index_over={'rc': 6}), stamp=None, auto_settle=True)
    ae_type(m, 'hd 600')
    expect(m.fs[AE_INDEX] == AE_INDEX_DATA and len(ae_rows(m)) == 13 and m.kb_shown() == 1, 'failed background refresh is silent')
    m.destroy()

    # 4. Tap to install, AutoEq stamp tracking, reuse/select saved, edited stamp, gap variant, multi-source naming
    log = []
    m = ae_open(ae_site(presets=ae_presets, log=log))
    ae_type(m, 'hd 600', go=True)
    imports = watch_imports(m)
    # Real screen tap on row 0: field(60..112=52) + hdr(112..146=34) + row0(146..206=60 -> y=176)
    m.point('down', 160, 176); m.tick(2); m.point('up', 160, 176); m.tick(1)
    expect(ae_rows(m)[0] == ('Sennheiser HD 600', 'Downloading…', LVC_TAIL_SPINNER) and not log,
           f'screen tap on row 0 shows Downloading… immediately ({ae_rows(m)[0]})')
    # Second tap while downloading (same row and another row) does nothing
    ae_tap(m, 0); ae_tap(m, 5)
    ae_settle(m)
    expect(imports == [AE_PRESET], f'AutoEq plays the validated download without parsing it again ({imports})')
    expect([u for u, _ in log] == [ae_purl(HD600)] and eq_files(m) == ['Sennheiser HD 600.txt'] and AE_PRESET not in m.fs,
           f'downloaded and installed Sennheiser HD 600.txt with no leftover preset.part ({eq_files(m)})')
    expect(m.fs[EQ_DIR + '/Sennheiser HD 600.txt'] == b'# AutoEq: ' + HD600.encode() + b'\n' + P.AUTOEQ,
           'installed file starts with # AutoEq: <path> stamp followed by preset text')
    st = m.state()
    expect(st['mode'] == 1 and st['name'] == 'Sennheiser HD 600.txt' and st['preset']['count'] == 4
           and abs(st['preset']['preamp'] + 6.2) < 1e-9,
           f'installed preset auto-selected into active PEQ state ({st["mode"]}, {st["name"]}, count={st["preset"]["count"]})')
    expect(ae_rows(m)[0] == ('Sennheiser HD 600', 'In use', LVC_TAIL_CHECK) and toasts(m) == [],
           f'row transitions to In use checkmark with no toast ({ae_rows(m)[0]}, toasts={toasts(m)})')

    # Same headphone from Rtings and crinacle -> source-suffixed names, stamps keep them distinct
    ae_tap(m, 5); ae_settle(m)
    expect(eq_files(m) == ['Sennheiser HD 600 (Rtings).txt', 'Sennheiser HD 600.txt']
           and ae_rows(m)[5][1] == 'In use' and ae_rows(m)[0][1] == 'Saved to EQ · Tap to use',
           f'second source gets (Rtings) suffix and becomes In use ({eq_files(m)})')
    ae_tap(m, 1); ae_settle(m)
    expect('Sennheiser HD 600 (crinacle).txt' in eq_files(m), 'third source gets (crinacle) suffix')
    # Re-searching finds all 3 saved copies by stamp without any extra network request
    ae_type(m, 'hd 650'); ae_type(m, 'hd 600')
    subs = [r[1] for r in ae_rows(m)[:6]]
    expect(subs == ['Saved to EQ · Tap to use', 'In use', 'Super Review · Over-ear',
                    'Auriculares Argentina · Over-ear', 'Filk · Over-ear', 'Saved to EQ · Tap to use']
           and len(log) == 3, f're-search recognizes stamped files without re-downloading ({subs}, reqs={len(log)})')
    # Tap a saved row -> switches active preset locally without downloading
    ae_tap(m, 0)
    expect(m.state()['name'] == 'Sennheiser HD 600.txt' and ae_rows(m)[0][1] == 'In use'
           and ae_rows(m)[1][1] == 'Saved to EQ · Tap to use' and len(log) == 3,
           'tapping a saved row reuses it via peq_select with zero network requests')
    # Corrupted saved file on card -> toast "Cannot read this preset", active state unchanged
    prev_state = m.fs[EQ_STATE]
    m.fs[EQ_DIR + '/Sennheiser HD 600 (Rtings).txt'] = b'# AutoEq: ' + HD600_RTINGS.encode() + b'\nnot a preset\n'
    m.calls = []
    ae_tap(m, 5)
    expect(toasts(m) == ['Cannot read this preset'] and m.fs[EQ_STATE] == prev_state,
           f'corrupt saved preset shows toast and keeps state intact ({toasts(m)})')
    # Edited stamp (# AutoEq edited: ...) is no longer matched -> re-download goes to next free name, edited file untouched
    edited = b'# AutoEq edited: ' + HD600.encode() + b'\nPreamp: -1 dB\n' + P.AUTOEQ
    m.fs[EQ_DIR + '/Sennheiser HD 600.txt'] = edited
    ae_type(m, 'hd 650'); ae_type(m, 'hd 600')
    expect(ae_rows(m)[0][1] == 'oratory1990 · Over-ear', f'edited stamp not treated as saved ({ae_rows(m)[0]})')
    before = set(eq_files(m))
    ae_tap(m, 0); ae_settle(m)
    added = sorted(set(eq_files(m)) - before)
    expect(len(added) == 1 and added[0].startswith('Sennheiser HD 600 (')
           and m.fs[EQ_DIR + '/Sennheiser HD 600.txt'] == edited
           and m.fs[EQ_DIR + '/' + added[0]] == b'# AutoEq: ' + HD600.encode() + b'\n' + P.AUTOEQ,
           f're-download preserves edited file and installs under next free variant ({added})')
    # Stamped file sitting past a free variant slot (gap) is still discovered and reused
    for n in added:
        del m.fs[EQ_DIR + '/' + n]
    far = EQ_DIR + '/Sennheiser HD 600 (oratory1990 3).txt'
    m.fs[far] = b'# AutoEq: ' + HD600.encode() + b'\n' + P.AUTOEQ
    ae_type(m, 'hd 650'); ae_type(m, 'hd 600')
    expect(ae_rows(m)[0][1] == 'Saved to EQ · Tap to use', f'stamped copy past a free slot recognized ({ae_rows(m)[0]})')
    reqs_before = len(log)
    ae_tap(m, 0); ae_settle(m)
    expect(len(log) == reqs_before and m.state()['name'] == 'Sennheiser HD 600 (oratory1990 3).txt',
           'tapping gap-found stamped copy selects it without re-downloading')
    m.destroy()

    # 5. File naming rules: unstamped user preset never overwritten, numbered variants, FAT sanitization, 9-slot limit, mkdir EQ
    nlines = [ae_line('Foo'), ae_line('Foo', src='Rtings', tgt='HMS II.3'),
              ae_line('Foo', src='Rtings', tgt='GRAS RA0045'), ae_line('Foo', src='Rtings', tgt='711'),
              ae_line('A/B: C*?"<>|', src='x'), ae_line('.Hidden'), ae_line('Bar.  '),
              ae_line('a' * 58 + 'é' * 3, src='x'), ae_line('X' * 70, src='Super Review')]
    npre = {ae_purl(l.split('](./')[1].split(') by ')[0]): P.AUTOEQ for l in nlines}
    # Never overwrite an unstamped user preset with the same plain name
    user_body = b'Filter: ON PK Fc 100 Hz Gain 1 dB Q 1\n'
    m = ae_open(ae_site(presets=npre), index=ae_synth([ae_line('Foo')]), eq_files={'Foo.txt': user_body})
    ae_type(m, 'foo'); ae_tap(m, 0); ae_settle(m)
    expect(m.fs[f'{EQ_DIR}/Foo.txt'] == user_body and f'{EQ_DIR}/Foo (oratory1990).txt' in m.fs,
           f'unstamped user Foo.txt preserved; AutoEq installs as Foo (oratory1990).txt ({eq_files(m)})')
    m.destroy()

    # Numbered source variants + FAT-safe sanitization + UTF-8 truncation
    m = ae_open(ae_site(presets=npre), index=ae_synth(nlines))
    ae_type(m, 'foo')
    for r in range(4):
        ae_tap(m, r); ae_settle(m)
    expect(eq_files(m) == ['Foo (Rtings 2).txt', 'Foo (Rtings 3).txt', 'Foo (Rtings).txt', 'Foo.txt'],
           f'same-name multi-target variants numbered cleanly ({eq_files(m)})')
    for q in ('a/b', 'hidden', 'bar', 'aaaaa', 'xxx'):
        ae_type(m, q); ae_tap(m, 0); ae_settle(m)
    san = [n for n in eq_files(m) if not n.startswith('Foo')]
    expect(all(len(n.encode()) < 64 and n.endswith('.txt') and not n.startswith('.') and not any(c in n for c in '/\\:*?"<>|') for n in san)
           and {'A-B- C------.txt', '_Hidden.txt', 'Bar.txt', 'a' * 58 + '.txt', 'X' * 59 + '.txt'} == set(san),
           f'FAT-safe sanitization and UTF-8 boundary cut ({san})')
    m.destroy()

    # All 9 variant slots taken by unstamped files -> Storage unavailable toast, no network request
    taken9 = {n: user_body for n in (['Foo.txt', 'Foo (oratory1990).txt'] + [f'Foo (oratory1990 {k}).txt' for k in range(2, 9)])}
    m = ae_open(ae_site(presets=npre), index=ae_synth([ae_line('Foo')]), eq_files=taken9)
    ae_type(m, 'foo'); m.calls = []
    ae_tap(m, 0)
    expect(toasts(m) == ['Storage unavailable'] and not m.thread and ae_rows(m)[0][1] == 'oratory1990 · Over-ear',
           f'9 occupied variant slots refuse download with Storage unavailable ({toasts(m)})')
    m.destroy()

    # Missing EQ folder created on first install
    m = ae_open(ae_site(presets=npre), index=ae_synth([ae_line('Foo')]))
    m.dirs.discard(EQ_DIR); m.present.discard(EQ_DIR)
    ae_type(m, 'foo'); ae_tap(m, 0); ae_settle(m)
    expect(f'{EQ_DIR}/Foo.txt' in m.fs, 'missing /mnt/mmc/EQ folder created on preset install')
    m.destroy()

    # 6. Preset download & install failure message handling + query change mid-download + leave cancels active job
    m = ae_open(ae_site(presets=ae_presets))
    ae_type(m, 'hd 600', go=True)
    for what, resp, word in (('no network', {'rc': 6}, "Can't connect"),
                             ('timeout', {'rc': 28}, "Can't connect"),
                             ('TLS cert', {'rc': 60}, 'Certificate problem'),
                             ('HTTP 404', {'rc': 22, 'code': 404}, 'Server error'),
                             ('empty file', {'body': b''}, 'Server error'),
                             ('Wi-Fi off', None, 'No Wi-Fi')):
        for k in [p for p in m.fs if p.startswith(EQ_DIR + '/')]:
            del m.fs[k]
        m.wifi = -1 if resp is None else 4
        m.curl_site = ae_site(presets={ae_purl(HD600): resp or P.AUTOEQ})
        ae_type(m, 'hd 600', go=True)
        ae_tap(m, 0); ae_settle(m)
        expect(toasts(m) == [word] and eq_files(m) == [] and AE_PRESET not in m.fs
               and ae_rows(m)[0][1] == 'oratory1990 · Over-ear',
               f'preset failure ({what}): toast "{word}", nothing installed, row restored ({toasts(m)})')
        # Retry after recovery succeeds
        m.wifi, m.curl_site = 4, ae_site(presets=ae_presets)
        ae_tap(m, 0); ae_settle(m)
        expect(eq_files(m) == ['Sennheiser HD 600.txt'], f'row retry succeeds after {what}')

    # Unparseable preset bodies rejected with "Cannot read this preset"; lenient preset with skipped filter accepted
    for k in [p for p in m.fs if p.startswith(EQ_DIR + '/')]:
        del m.fs[k]
    ae_type(m, 'hd 600', go=True)
    for what, body in (('plain text', b'hello\n'),
                       ('unsupported LP/HP only', b'Filter 1: ON LP Fc 12000 Hz\nFilter 2: ON HP Fc 20 Hz\n'),
                       ('out-of-range freq', b'Filter: ON PK Fc 30000 Hz Gain 3 dB Q 1\n'),
                       ('only OFF filters', b'Filter: OFF PK Fc 100 Hz Gain 3 dB Q 1\n')):
        m.curl_site = ae_site(presets={ae_purl(HD600): body})
        ae_tap(m, 0); ae_settle(m)
        expect(toasts(m) == ['Cannot read this preset'] and eq_files(m) == [] and AE_PRESET not in m.fs
               and ae_rows(m)[0][1] == 'oratory1990 · Over-ear', f'bad preset ({what}): toast and clean rollback')

    # Rename failure into EQ folder -> "Storage unavailable", preset.part removed
    m.curl_site = ae_site(presets=ae_presets)
    m.fail.add(('rename', EQ_DIR + '/Sennheiser HD 600.txt'))
    ae_tap(m, 0); ae_settle(m)
    m.fail.discard(('rename', EQ_DIR + '/Sennheiser HD 600.txt'))
    expect(toasts(m) == ['Storage unavailable'] and eq_files(m) == [] and AE_PRESET not in m.fs,
           f'EQ rename failure shows Storage unavailable and unlinks preset.part ({toasts(m)})')

    lenient = b'Preamp: -3 dB\nDevice: x\nFilter 1: ON PK Fc 100 Hz Gain 2 dB Q 1\nFilter 2: ON LP Fc 12000 Hz\n'
    m.curl_site = ae_site(presets={ae_purl(HD600): lenient})
    ae_tap(m, 0); ae_settle(m)
    expect(eq_files(m) == ['Sennheiser HD 600.txt'] and toasts(m) == [], 'lenient preset with skipped line accepted')
    m.destroy()

    # Query change mid-download still completes install and updates matching row
    m = ae_open(ae_site(presets=ae_presets))
    ae_type(m, 'hd 600'); ae_tap(m, 0)
    ae_type(m, 'sennheiser hd 600')
    expect(eq_files(m) == ['Sennheiser HD 600.txt'] and ae_rows(m)[0][1] == 'In use',
           'changing query during download still installs and marks row In use')
    m.destroy()

    # Leaving AutoEq (Back) while download is in flight cancels the worker cleanly
    m = ae_open(ae_site(presets={ae_purl(HD600): {'body': P.AUTOEQ, 'xfer': lambda u, s, t: None}}))
    ae_type(m, 'hd 600'); ae_tap(m, 0)
    m.tick(1)   # lveq_work spawns worker thread (not run yet)
    th, m.thread = m.thread, None
    expect(th is not None, 'worker spawned before Back')
    m.tap_at(30, 25); m.settle()   # Back pops AutoEq -> lveq_leave calls pn_cancel(PN_K_EQ)
    expect(m.view() == LVEQ_LIB, f'Back pops from AutoEq to Presets ({m.view()})')
    PCN.work(m, th)
    expect(eq_files(m) == [] and AE_PRESET not in m.fs and ae_st(m)[:2] == (AE_E['FAILED'], AE_PN['CANCELLED']),
           f'leaving AutoEq cancels in-flight preset download ({ae_st(m)})')
    m.destroy()
    expect(not m.bitmaps, f'destroy frees all bitmaps ({m.bitmaps})')


def autoeq_net_tests(ctx):
    """AutoEq network worker (patch/pcnet.c): pn_eq_path_ok, pn_eq_index/pn_eq_get, atomic rename, errors, limits, cancel."""
    expect = ctx.expect

    # 1. Index download: URL, HTTPS-only, TLS verification on, atomic .part -> index.md rename, stamp written
    log = []
    m = ae_net_machine(ae_site(log=log), index=False)
    r = ae_start_index(m)
    expect(r == 0 and ae_st(m) == (AE_E['RUNNING'], 0, 0) and m.thread, 'pn_eq_index starts worker in RUNNING mode 0')
    ae_jobs(m)
    o = log[0][1]
    expect(len(log) == 1 and log[0][0] == AE_BASE + 'INDEX.md'
           and o[181] == 2 and o[182] == 2 and o[10065] == PCN.CA
           and 64 not in o and 81 not in o and o[10018].startswith('M1PlusMusic/') and o[45] == 1,
           f'index request uses HTTPS-only, CA bundle, TLS verification enabled, app User-Agent ({log[0][0]})')
    expect(ae_st(m) == (AE_E['DONE'], 0, 0) and m.fs.get(AE_INDEX) == AE_INDEX_DATA
           and AE_PART not in m.fs and m.fs.get(AE_STAMP) == f'{AE_WALL}\n'.encode(),
           'index.part atomically renamed to index.md, no .part left, updated stamp written')
    expect(m.call(PSYMS['pn_job_busy'], count=1 << 30) == 0, 'job slot released after completion')
    m.call(PSYMS['pn_eq_reset'], count=1 << 30)
    expect(ae_st(m)[0] == AE_E['IDLE'], 'pn_eq_reset returns finished job to IDLE')

    # 2. Index download failures leave previous index.md untouched, no .part, no stamp
    old = b'# Index\nprevious list\n'
    for what, resp, code in (('no network', {'rc': 6}, 'NET'),
                             ('TLS certificate error', {'rc': 60}, 'CERT'),
                             ('timeout', {'rc': 28}, 'NET'),
                             ('HTTP 404', {'rc': 22, 'code': 404}, 'GONE'),
                             ('HTTP 500', {'rc': 22, 'code': 500}, 'HTTP'),
                             ('HTML page', {'body': b'<html>Not the list</html>'}, 'NOTFEED'),
                             ('empty body', {'body': b''}, 'NOTFEED'),
                             ('truncated body', {'body': AE_INDEX_DATA[:2000], 'rc': 18, 'partial': True}, 'NET'),
                             ('over 3 MB cap', {'body': AE_INDEX_DATA + b'x' * 3200000}, 'NOTFEED')):
        m = ae_net_machine(ae_site(index=b'', index_over=resp), index=old, stamp=None)
        r = ae_start_index(m); ae_jobs(m)
        expect(r == 0 and ae_st(m) == (AE_E['FAILED'], AE_PN[code], 0)
               and m.fs.get(AE_INDEX) == old and AE_PART not in m.fs and AE_STAMP not in m.fs,
               f'index failure ({what}) -> {code}, old index preserved, no .part/stamp')

    # 3. Streaming # Index heading check across chunk splits
    for what, sizes in (('1+6', [1, 6, 16384]), ('3+4', [3, 4, 16384]), ('1-byte', [1])):
        m = ae_net_machine(ae_site(index=b'', index_over={'body': AE_INDEX_DATA, 'chunk': sizes}), index=old, stamp=None)
        ae_start_index(m); ae_jobs(m)
        expect(ae_st(m) == (AE_E['DONE'], 0, 0) and m.fs.get(AE_INDEX) == AE_INDEX_DATA and AE_PART not in m.fs,
               f'split heading ({what}) accepted')
    for what, body, sizes in (('bad 2nd chunk 1+6', b'# Indey' + AE_INDEX_DATA[7:], [1, 6, 16384]),
                              ('bad 2nd chunk 3+4', b'# I' + b'NDEX' + AE_INDEX_DATA[7:], [3, 4, 16384]),
                              ('bad 1st chunk', b'<ht' + AE_INDEX_DATA[3:], [3, 16384]),
                              ('EOF mid-heading', b'# Ind', [16384]),
                              ('EOF mid-heading split', b'# Ind', [2, 3])):
        m = ae_net_machine(ae_site(index=b'', index_over={'body': body, 'chunk': sizes}), index=old, stamp=None)
        ae_start_index(m); ae_jobs(m)
        expect(ae_st(m) == (AE_E['FAILED'], AE_PN['NOTFEED'], 0)
               and m.fs.get(AE_INDEX) == old and AE_PART not in m.fs and AE_STAMP not in m.fs,
               f'invalid heading ({what}) rejected with NOTFEED')

    # 4. Guards, busy slot, storage errors, and cancel handling
    m = ae_net_machine(ae_site(), index=False, wifi=-1)
    expect(ae_start_index(m) == AE_PN['NOWIFI'] and ae_st(m) == (AE_E['FAILED'], AE_PN['NOWIFI'], 0) and not m.thread, 'Wi-Fi off -> PN_NOWIFI')
    m = ae_net_machine(ae_site(), index=False, wall=1000)
    expect(ae_start_index(m) == AE_PN['NOCLOCK'], 'unset clock -> PN_NOCLOCK')
    m = ae_net_machine(ae_site(), index=False); m.present.discard(PCN.CA)
    expect(ae_start_index(m) == AE_PN['NOCERT'], 'missing CA bundle -> PN_NOCERT')
    m = ae_net_machine(ae_site(), index=False, card_mounted=False)
    expect(ae_start_index(m) == AE_PN['STORAGE'], 'unmounted card -> PN_STORAGE')

    m = ae_net_machine(ae_site(), index=False)
    ae_start_index(m); th = m.thread
    expect(ae_start_index(m) == AE_PN['BUSY'] and not m.thread and ae_st(m)[0] == AE_E['RUNNING']
           and ae_start_get(m, HD600) == AE_PN['BUSY'], 'single worker slot rejects concurrent job with PN_BUSY')
    m.thread = th; ae_jobs(m)

    # Cancel with PN_K_EQ (1 << 9) aborts; cancelling an unrelated kind (PN_K_REFRESH = 1 << 1) leaves AutoEq running
    m = ae_net_machine(ae_site(index_over={'xfer': lambda u, s, t: None}), index=False)
    ae_start_index(m)
    m.call(PSYMS['pn_cancel'], a0=1 << 1, count=1 << 30)   # PN_K_REFRESH: must NOT cancel EQ
    ae_jobs(m)
    expect(ae_st(m) == (AE_E['DONE'], 0, 0) and m.fs.get(AE_INDEX) == AE_INDEX_DATA, 'pn_cancel for another kind does not abort AutoEq')

    m = ae_net_machine(ae_site(index_over={'xfer': lambda u, s, t: None}), index=False)
    ae_start_index(m)
    m.call(PSYMS['pn_cancel'], a0=1 << 9, count=1 << 30)   # PN_K_EQ
    ae_jobs(m)
    expect(ae_st(m) == (AE_E['FAILED'], AE_PN['CANCELLED'], 0) and AE_INDEX not in m.fs and AE_PART not in m.fs,
           'pn_cancel(PN_K_EQ) aborts index download cleanly with no leftover files')

    m = ae_net_machine(ae_site(), index=False)
    m.fail.add(('open', AE_PART))
    ae_start_index(m); ae_jobs(m)
    expect(ae_st(m) == (AE_E['FAILED'], AE_PN['STORAGE'], 0) and AE_INDEX not in m.fs, 'open failure on index.part -> PN_STORAGE')

    m = ae_net_machine(ae_site(), index=old, stamp=None)
    m.fail.add(('rename', AE_INDEX))
    ae_start_index(m); ae_jobs(m)
    expect(ae_st(m) == (AE_E['FAILED'], AE_PN['STORAGE'], 0) and m.fs.get(AE_INDEX) == old and AE_PART not in m.fs,
           'rename failure preserves old index.md and unlinks index.part')

    m = ae_net_machine(ae_site(), index=False)
    m.fail.add(('write', AE_PART))
    ae_start_index(m); ae_jobs(m)
    expect(ae_st(m)[0] == AE_E['FAILED'] and ae_st(m)[1] in (AE_PN['STORAGE'], AE_PN['CARDFULL'])
           and AE_PART not in m.fs and AE_INDEX not in m.fs, 'write failure on index.part cleans up .part')

    # 5. Preset download (pn_eq_get): URL construction, stamp prefix, size limit (16 KB), failures, cancel
    log = []
    m = ae_net_machine(ae_site(presets={ae_purl(HD600): P.AUTOEQ}, log=log), index=False)
    r = ae_start_get(m, HD600, '# AutoEq: ' + HD600)
    expect(r == 0 and ae_st(m) == (AE_E['RUNNING'], 0, 1), 'pn_eq_get starts worker in RUNNING mode 1')
    ae_jobs(m)
    expect(log[0][0] == ae_purl(HD600) and log[0][0].endswith('Sennheiser%20HD%20600/Sennheiser%20HD%20600%20ParametricEQ.txt')
           and log[0][1][181] == 2 and 64 not in log[0][1] and 81 not in log[0][1],
           f'preset URL and HTTPS/TLS options verified ({log[0][0]})')
    expect(ae_st(m) == (AE_E['DONE'], 0, 1) and m.fs.get(AE_PRESET) == b'# AutoEq: ' + HD600.encode() + b'\n' + P.AUTOEQ
           and AE_INDEX not in m.fs, 'preset.part written with stamp line + LF + body, index untouched')

    log = []
    m = ae_net_machine(ae_site(presets={ae_purl(HD600_RTINGS): P.AUTOEQ}, log=log), index=False)
    ae_start_get(m, HD600_RTINGS); ae_jobs(m)
    expect(log[0][0] == AE_BASE + 'Rtings/Bruel%20&%20Kjaer%205128%20over-ear/Sennheiser%20HD%20600/Sennheiser%20HD%20600%20ParametricEQ.txt'
           and ae_st(m)[0] == AE_E['DONE'], 'preset path containing "&" downloaded intact')

    for what, resp, code in (('HTTP 404', {'rc': 22, 'code': 404}, 'GONE'),
                             ('no network', {'rc': 6}, 'NET'),
                             ('TLS cert', {'rc': 60}, 'CERT'),
                             ('empty body', {'body': b''}, 'NOTFEED'),
                             ('over 16 KB cap (16385 B incl stamp)', {'body': b'x' * 16373}, 'NOTFEED')):
        m = ae_net_machine(ae_site(presets={ae_purl(HD600): resp}), index=False)
        ae_start_get(m, HD600); ae_jobs(m)
        expect(ae_st(m)[:2] == (AE_E['FAILED'], AE_PN[code]) and AE_PRESET not in m.fs,
               f'preset failure ({what}) -> {code}, no preset.part left')

    m = ae_net_machine(ae_site(presets={ae_purl(HD600): {'body': b'x' * 16372}}), index=False)
    ae_start_get(m, HD600); ae_jobs(m)
    expect(ae_st(m)[0] == AE_E['DONE'], 'preset of exact 16384 B (12 B stamp + 16372 B body) accepted')

    m = ae_net_machine(ae_site(presets={ae_purl(HD600): P.AUTOEQ}), index=False)
    m.fail.add(('write', AE_PRESET))
    ae_start_get(m, HD600); ae_jobs(m)
    expect(ae_st(m)[:2] in ((AE_E['FAILED'], AE_PN['STORAGE']), (AE_E['FAILED'], AE_PN['CARDFULL']))
           and AE_PRESET not in m.fs, 'preset write failure unlinks preset.part')

    m = ae_net_machine(ae_site(presets={ae_purl(HD600): {'body': P.AUTOEQ, 'xfer': lambda u, s, t: None}}), index=False)
    ae_start_get(m, HD600)
    m.call(PSYMS['pn_cancel'], a0=1 << 9, count=1 << 30)
    ae_jobs(m)
    expect(ae_st(m) == (AE_E['FAILED'], AE_PN['CANCELLED'], 1) and AE_PRESET not in m.fs,
           'pn_cancel(PN_K_EQ) aborts preset download and removes preset.part')

    # 6. Worker path validation (pn_eq_path_ok via pn_eq_get) + stamp cap + guard
    for what, path in (('empty', ''), ('parent traversal', '../x/y/z'), ('two levels', 'a/b'),
                       ('four levels', 'a/b/c/d'), ('http URL', 'http://x/y/z'), ('https URL', 'https://x/y/z'),
                       ('space', 'a/b c/d'), ('dot segment', 'a/./c'), ('double dot', 'a/b/..'),
                       ('empty segment', 'a//c'), ('query', 'a/b/c?x=1'), ('fragment', 'a/b/c#x'),
                       ('quote', 'a/b/c"d'), ('backslash', 'a/b/c\\d'), ('control char', 'a/b/c\x01'),
                       ('leading slash', '/a/b/c'), ('trailing slash', 'a/b/c/'), ('leading colon', ':a/b/c'),
                       ('non-ASCII', 'a/b/c\u00e9'), ('overlong path', 'a/b/' + 'c' * 400)):
        m = ae_net_machine(ae_site(), index=False)
        r = ae_start_get(m, path)
        expect(r == AE_PN['NOFEED'] and not m.thread, f'pn_eq_path_ok rejects {what} (PN_NOFEED, no thread)')
    for ok_path in ('a/.b/c', 'a/b/c.d', 'a/..b/c', 'oratory1990/over-ear/Foo%20(2020,%20worn)'):
        m = ae_net_machine(ae_site(), index=False)
        expect(ae_start_get(m, ok_path) == 0 and m.thread, f'pn_eq_path_ok accepts {ok_path!r}')
    m = ae_net_machine(ae_site(), index=False)
    expect(ae_start_get(m, HD600, 'x' * 400) == AE_PN['NOFEED'] and not m.thread, 'overlong stamp rejected (PN_NOFEED)')
    m = ae_net_machine(ae_site(), index=False, wifi=-1)
    expect(ae_start_get(m, HD600) == AE_PN['NOWIFI'] and ae_st(m) == (AE_E['FAILED'], AE_PN['NOWIFI'], 1),
           'pn_eq_get with Wi-Fi off -> PN_NOWIFI in return and state')


SECTIONS = [hub_tests, tone_tests, heard_tests, tone_fine_tests, presets_tests, presets_place_tests, hold_tests, faders_tests, bands_tests, band_tests, numpad_tests, leave_tests, leave_pick_tests, save_as_tests, name_over_tests, name_close_tests, preamp_tests, balance_tests, switch_tests, output_write_tests, write_race_tests, first_look_tests, front_race_tests, failed_switch_tests, pick_switch_tests, same_name_tests, missing_file_tests, dismiss_tests, kb_park_wake_tests,
            autoeq_parse_install_tests, autoeq_net_tests]
