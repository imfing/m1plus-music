"""LVGL Equalizer / PEQ / 10-Band EQ / AutoEq suite (patch/lvpeq.c, patch/lvgl/lvpeq_draw.c, patch/pcnet.c):
   Unified single-window LVGL controller: Hub switch & preset selection, Presets library push/pop,
   10-Band EQ live fader drag & real-time curve render, Preset detail & Band editor (Prev/Next band
   navigation, Liquid Glass numeric keypad with Hz/kHz & +/- & clamping, unsaved-changes save sheet),
   keyboard text/visibility preservation across Control Center park/wake, AutoEq index parsing, search
   ranking, naming/stamp/install & failure handling, AutoEq network worker validation/download/cancel,
   and clean resource teardown."""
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

LVEQ_HUB, LVEQ_LIB, LVEQ_AUTOEQ, LVEQ_PRESET, LVEQ_BAND, LVEQ_TENBAND, LVEQ_TENCURVE, LVEQ_TENPREAMP, LVEQ_NAME = range(9)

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
        self.ops = []
        self.card_mounted = True
        self.fs['/tmp/mmc_add'] = b'1'
        self.dirs.update({'/mnt/mmc', '/mnt/data/m1plus', '/mnt/mmc/.m1plus', '/mnt/mmc/.m1plus/autoeq'})
        self.folder(EQ_DIR)
        self.u.mem_write(EQ_FLAG, b'\x00')
        self.setword(EQ_MODE, 0)
        for name, body in (presets or {'Studio.txt': SAMPLE_PRESET}).items():
            self.put(f'{EQ_DIR}/{name}', body)
        for p in os.listdir(XX):
            if (p.startswith(('ah_nav_', 'pod_c', 'pod_nav_')) or p == 'qk_delete.png') and p.endswith('.png'):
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

    def open_hub(self):
        self.ops = []
        r = self.call(PSYMS['lvpeq_open'], count=BIG)
        self.settle()
        return r, list(self.ops)

    def open_tenband(self):
        self.ops = []
        r = self.call(PSYMS['lvpeq_tenband_open'], count=BIG)
        self.settle()
        return r, list(self.ops)

    def open_band(self, band_idx=0):
        self.open_hub()
        self.tap_at(160, 355); self.settle()   # Hub -> Presets
        self.tap_at(160, 176); self.settle()   # Presets -> Studio
        self.tap_at(160, 380 + band_idx * 60); self.settle()   # Studio -> Band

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
                kind=kind, tail=tail, val=val, title_ptr=tp,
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
        mode = struct.unpack_from('<i', raw, 8)[0]
        preset = P.unpack_preset(raw[16:16 + P.PRESET_SIZE])
        name = P.NAME_OF(raw).decode()
        curve, preamp = struct.unpack_from('<ii', raw, 8 + P.CURVE_AT)
        gains = struct.unpack_from('<10f', raw, 8 + P.CURVE_AT + 8)
        return dict(mode=mode, preset=preset, name=name, curve=curve, preamp=preamp, gains=gains)


def hub_tests(ctx):
    """Equalizer Hub opens in LVGL, toggles switch, selects preset, pushes Presets & pops cleanly."""
    expect = ctx.expect
    m = LVPEQ()
    r, ops = m.open_hub()
    expect(r == 0 and ('window_open', 'm1plus_lvgl') in ops and m.view() == LVEQ_HUB,
           f'EQ Hub opens in LVGL ({r}, {ops[:4]}, view={m.view()})')
    hub_items = m.items()
    expect(hub_items[-1] == (2, 'EQ is not applied to DSD.'),
           f'EQ Hub ends with DSD hint note ({hub_items[-1]!r})')

    # Item 0 (Equalizer switch): collapsed large_title y0=60 -> y = 60 + 26 = 86
    before = m.frame()
    m.ops = []
    m.tap_at(160, 86)
    m.tick(14)
    expect(m.eq_flag() == 1 and any(c[0] == 'set_equalizer_value' for c in m.ops) and m.frame() != before,
           f'Hub switch turns EQ_FLAG=1 and updates player ({m.eq_flag()}, {m.ops[:4]})')

    # Item 3 (Studio preset check row): 60 + 52 (sw) + 37 (note) + 60 (10-band) + 26 = 235
    m.tap_at(160, 235)
    m.settle()
    st = m.state()
    expect(st['mode'] == 1 and st['name'] == 'Studio.txt', f'tapping preset selects Studio.txt ({st["mode"]}, {st["name"]})')

    # Item 6 (Presets link row): 60 + 52 + 37 + 60 + 52 + 16 + 52 + 26 = 355
    m.tap_at(160, 355)
    m.settle()
    expect(m.view() == LVEQ_LIB, f'tapping Presets pushes LVEQ_LIB ({m.view()})')

    # Back pops to Hub without closing the LVGL window
    calls = m.tap_at(30, 25)
    m.settle()
    expect(m.view() == LVEQ_HUB and 'navigator_back' not in [c[0] for c in calls],
           f'Back pops to LVEQ_HUB ({m.view()}, {calls})')

    # Back at root closes the LVGL window
    calls = m.tap_at(30, 25)
    expect('navigator_back' in [c[0] for c in calls], f'Back at Hub closes LVGL window ({calls})')
    m.destroy()
    expect(not m.bitmaps, f'destroy frees all bitmaps ({m.bitmaps})')


def tenband_tests(ctx):
    """10-Band EQ pushes from Hub / opens directly, drags vertical fader with live curve & audio update."""
    expect = ctx.expect
    m = LVPEQ()
    r, _ = m.open_hub()
    expect(r == 0 and m.view() == LVEQ_HUB, 'Hub opens')

    # Item 5 (10-Band EQ value row): 60 + 52 + 37 + 60 + 52 + 16 + 26 = 303
    m.tap_at(160, 303)
    m.settle()
    expect(m.view() == LVEQ_TENBAND, f'tapping 10-Band EQ pushes LVEQ_TENBAND ({m.view()})')
    tb_items = m.items()
    expect(tb_items[0] == (0, 'Curve') and tb_items[-1] == (2, 'EQ is not applied to DSD.'),
           f'10-Band EQ starts with Curve and ends with DSD hint note ({tb_items[0]!r}, {tb_items[-1]!r})')

    # Layout: Curve (60..112) + Graph (112..236) + Gap (236..252) + Faders (252..444) — all visible together
    graph_before = m.frame()[112 * 320 * 4:236 * 320 * 4]
    m.ops = []
    # Band 1 (63 Hz): column center x = 62; fader card y=252..444, track ty0=300, span=114, mid=357
    m.point('down', 62, 357); m.tick(2)
    m.point('move', 62, 308); m.tick(4)
    m.point('up', 62, 308); m.settle()

    st = m.state()
    graph_after = m.frame()[112 * 320 * 4:236 * 320 * 4]
    expect(st['mode'] == 0 and st['curve'] == 9 and st['gains'][1] >= 8.0,
           f'fader drag updates 10-Band Custom gain[1]={st["gains"][1]} (mode={st["mode"]}, curve={st["curve"]})')
    expect(any(c[0] == 'set_equalizer_value' for c in m.ops), f'fader drag commits live audio ({m.ops[:4]})')
    expect(graph_after != graph_before, 'live PEQ graph redraws when 10-Band fader moves')
    # 0.5 dB step resolution: dragging to mid-way between +4 and +5 dB produces a half-dB value (e.g. +4.5 dB)
    # mid=357, span=114 -> half=57; +4.5 dB is dy = 9 * 57 / 24 = 21.4 -> y = 336
    m.point('down', 62, 336); m.tick(2); m.point('up', 62, 336); m.settle()
    g1_half = m.state()['gains'][1]
    expect(abs(g1_half - 4.5) < 0.01, f'10-Band fader preserves 0.5 dB step (+4.5 dB, got {g1_half})')

    # Tap Curve directly at top (y=86, no scrolling needed), switch to Rock preset
    m.tap_at(160, 86); m.settle()
    expect(m.view() == LVEQ_TENCURVE, f'tapping Curve pushes LVEQ_TENCURVE ({m.view()})')
    # Item 1 (first non-Flat preset): 60 + 52 + 26 = 138 -> pops back to 10-Band and animates curve + faders
    m.tap_at(160, 138); m.tick(2)
    expect(m.view() == LVEQ_TENBAND and m.call(PSYMS['lvu_moving'], count=10000) == 1,
           f'switching 10-Band preset animates curve and faders ({m.view()})')
    m.settle()
    expect(m.state()['curve'] == 1, f'10-Band preset switched to curve 1 ({m.state()["curve"]})')

    # Back pops to Hub; direct lvpeq_tenband_open re-pushes 10-Band
    m.tap_at(30, 25); m.settle()
    expect(m.view() == LVEQ_HUB, f'Back pops from 10-Band to Hub ({m.view()})')
    r2, _ = m.open_tenband()
    expect(r2 == 0 and m.view() == LVEQ_TENBAND, f'lvpeq_tenband_open enters 10-Band ({r2}, {m.view()})')
    m.destroy()
    expect(not m.bitmaps, f'destroy frees all bitmaps ({m.bitmaps})')


def preset_band_tests(ctx):
    """Preset detail opens from Presets library, Band editor updates segment & slider live, Back prompts Save."""
    expect = ctx.expect
    m = LVPEQ()
    r, _ = m.open_hub()
    expect(r == 0, 'Hub opens')

    # Hub -> Presets (y=355)
    m.tap_at(160, 355); m.settle()
    expect(m.view() == LVEQ_LIB, f'entered Presets ({m.view()})')

    # Presets: Download row y=60..112, "On Card" hdr y=112..146, "Studio" row y=146..206 (center 176)
    m.tap_at(160, 176); m.settle()
    expect(m.view() == LVEQ_PRESET, f'tapping Studio pushes LVEQ_PRESET ({m.view()})')

    # Preset detail: graph(60..196), gap(196..212), Use(212..264), Preamp(264..316), Bands hdr(316..350), Band 0(350..410)
    m.tap_at(160, 380); m.settle()
    expect(m.view() == LVEQ_BAND, f'tapping Band 0 pushes LVEQ_BAND ({m.view()})')
    bd_items = m.items()
    expect(bd_items[-1] == (2, 'Tap a value to type it exactly.'),
           f'PEQ Band editor ends with tap-to-type hint note ({bd_items[-1]!r})')

    graph_before = m.frame()[60 * 320 * 4:196 * 320 * 4]
    # Segment control (y=196..244): Low shelf is middle segment (x=160, y=220)
    m.tap_at(160, 220); m.settle()
    # Gain slider (item 3, y=320..396, track at y=370): drag right to ~+8 dB (x=250)
    m.point('down', 250, 370); m.tick(2)
    m.point('up', 250, 370); m.settle()

    st = m.state()
    b0 = st['preset']['bands'][0]
    graph_after = m.frame()[60 * 320 * 4:196 * 320 * 4]
    expect(b0[1] == 1 and b0[3] > 5.0 and graph_after != graph_before,
           f'Band editor updates type={b0[1]}, gain={b0[3]:.1f} dB and redraws curve')

    # Back opens Save Changes? sheet; tapping Save writes file & pops back to Preset Detail
    m.tap_at(30, 25); m.settle()
    expect(m.view() == LVEQ_BAND and m.menu_up() == 1, f'Back with edits opens save sheet (view={m.view()}, menu={m.menu_up()})')
    m.tap_sheet('save')
    expect(m.view() == LVEQ_PRESET, f'Save pops back to LVEQ_PRESET ({m.view()})')

    # Pop back to Presets, then Hub, then close
    m.tap_at(30, 25); m.settle()
    expect(m.view() == LVEQ_LIB, f'Back pops to LVEQ_LIB ({m.view()})')
    m.tap_at(30, 25); m.settle()
    expect(m.view() == LVEQ_HUB, f'Back pops to LVEQ_HUB ({m.view()})')
    calls = m.tap_at(30, 25)
    expect('navigator_back' in [c[0] for c in calls], f'Back closes EQ window ({calls})')
    # Regression T17: high-Q narrow peak at 1 kHz (Q=10, +12 dB) is sampled at full 252-column resolution (>= 11.5 dB)
    m_q = LVPEQ(presets={'Narrow.txt': b'Filter 1: ON PK Fc 1000 Hz Gain 12.0 dB Q 10.0\n'})
    m_q.open_hub()
    m_q.tap_at(160, 355); m_q.settle()   # Hub -> Presets
    m_q.tap_at(160, 176); m_q.settle()   # Presets -> Narrow
    expect(m_q.view() == LVEQ_PRESET, f'opened Narrow preset ({m_q.view()})')
    ibuf = m_q.alloc(64)
    m_q.u.mem_write(ibuf, bytes(64))
    m_q.call(m_q.word(PSYMS['lveq'] + 4 + 20), a0=0, a1=ibuf, count=2000000)
    g_ptr = m_q.word(ibuf + 48)
    gn = m_q.word(g_ptr + 256 * 4)
    g_dbs = struct.unpack(f'<{gn}f', m_q.u.mem_read(g_ptr, gn * 4))
    expect(gn == 252 and max(g_dbs) >= 11.5,
           f'narrow Q=10 peak at 1 kHz sampled at 252 columns (n={gn}, peak={max(g_dbs):.2f} dB)')
    m_q.destroy()
    expect(not m_q.bitmaps, f'Narrow preset destroy frees all bitmaps ({m_q.bitmaps})')

    m.destroy()
    expect(not m.bitmaps, f'destroy frees all bitmaps ({m.bitmaps})')


def band_nav_tests(ctx):
    """Prev / Next band navbar capsule switches bands directly, wraps, and preserves edits across bands."""
    expect = ctx.expect
    m = LVPEQ()
    m.open_band(0)
    expect(m.view() == LVEQ_BAND, f'entered Band 0 ({m.view()})')

    # Edit Band 0: change type to Low shelf (1) and drag Gain slider to ~+8 dB
    m.tap_at(160, 220); m.settle()
    m.point('down', 250, 370); m.tick(2)
    m.point('up', 250, 370); m.settle()
    b0_gain = m.state()['preset']['bands'][0][3]
    frame_b0 = m.frame()
    expect(b0_gain > 5.0, f'Band 0 gain edited to {b0_gain:.1f} dB')

    # Tap Next band (NAV_VIEW_X=214..260 -> x=237, y=25): switches to Band 1 without prompting or discarding Band 0
    m.tap_at(237, 25); m.settle()
    expect(m.view() == LVEQ_BAND and m.menu_up() == 0, f'Next stays in LVEQ_BAND without prompt ({m.view()}, menu={m.menu_up()})')
    expect(m.frame() != frame_b0, 'Next band redraws title, graph highlight ring, and sliders')

    # Edit Band 1: change type to Peak (0, x=60, y=220) and drag Gain slider left to negative (x=80, y=370)
    m.tap_at(60, 220); m.settle()
    m.point('down', 80, 370); m.tick(2)
    m.point('up', 80, 370); m.settle()
    st = m.state()
    b0, b1 = st['preset']['bands'][0], st['preset']['bands'][1]
    expect(b0[1] == 1 and abs(b0[3] - b0_gain) < 0.05, f'Band 0 edit preserved after switching to Band 1 ({b0})')
    expect(b1[1] == 0 and b1[3] < -4.0, f'Band 1 edited in place ({b1})')

    # Tap Prev band (NAV_CF_X=168..214 -> x=191, y=25): returns to Band 0 (verify before 2nd tap!), then wraps to Band 1
    frame_b1 = m.frame()
    m.tap_at(191, 25); m.settle()
    expect(m.frame() != frame_b1, 'first Prev tap moves from Band 1 to Band 0')
    # Touch Band 0 gain slightly and restore to prove Prev landed on Band 0 (not still Band 1)
    m.point('down', 180, 370); m.tick(2); m.point('up', 180, 370); m.settle()
    st_mid = m.state()
    expect(abs(st_mid['preset']['bands'][0][3] - b0_gain) > 1.0 and st_mid['preset']['bands'][1][3] < -4.0,
           f'first Prev tap truly landed on Band 0 ({st_mid["preset"]["bands"][:2]})')
    b0_after = st_mid['preset']['bands'][0][3]
    # Now on Band 0; tap Prev again -> wraps back to Band 1 (2-band preset)
    m.tap_at(191, 25); m.settle()
    # Edit Band 1 gain via slider slightly to confirm we wrapped onto Band 1 (not Band 0)
    m.point('down', 260, 370); m.tick(2)
    m.point('up', 260, 370); m.settle()
    st2 = m.state()
    expect(abs(st2['preset']['bands'][0][3] - b0_after) < 0.05 and st2['preset']['bands'][1][3] > 6.0,
           f'Prev wrapped to Band 1 while preserving Band 0 ({st2["preset"]["bands"][:2]})')
    m.destroy()
    expect(not m.bitmaps, f'destroy frees all bitmaps ({m.bitmaps})')


def numpad_tests(ctx):
    """Numeric keypad enters Frequency (Hz & kHz), negative Gain, and Q with engine range clamping."""
    expect = ctx.expect
    m = LVPEQ()
    m.open_band(0)

    # 1. Frequency header tap (item 2 y=244..320, header y=244..278 -> tap y=260)
    m.tap_at(240, 260); m.settle()
    expect(m.numpad_up() == 1, 'tapping Frequency header opens numeric keypad')
    m.np_clear(5)
    for k in ('1', '.', '5', 'unit', 'done'):   # initial 250 Hz -> unit toggles to kHz -> 1500 Hz
        m.tap_np(k)
    expect(m.numpad_up() == 0, 'Done closes numeric keypad')
    f0 = m.state()['preset']['bands'][0][2]
    expect(abs(f0 - 1500.0) < 0.01, f'Frequency kHz entry commits 1500 Hz (got {f0})')

    # Frequency upper clamp (>20000 Hz -> 20000 Hz) and lower clamp (<20 Hz -> 20 Hz)
    m.tap_at(240, 260); m.settle()   # now 1.5 kHz (starts in kHz!)
    m.np_clear(5)
    for k in ('5', '0', 'done'):   # 50 kHz -> clamps to 20000 Hz
        m.tap_np(k)
    expect(abs(m.state()['preset']['bands'][0][2] - 20000.0) < 0.01,
           f'Frequency clamps high to 20000 Hz (got {m.state()["preset"]["bands"][0][2]})')

    m.tap_at(240, 260); m.settle()   # starts in kHz; toggle to Hz and enter 5 -> clamps to 20 Hz
    m.np_clear(5)
    for k in ('unit', '5', 'done'):
        m.tap_np(k)
    expect(abs(m.state()['preset']['bands'][0][2] - 20.0) < 0.01,
           f'Frequency clamps low to 20 Hz (got {m.state()["preset"]["bands"][0][2]})')

    # 2. Gain header tap (item 3 y=320..396, header y=320..354 -> tap y=336): negative value beyond slider +-12
    m.tap_at(240, 336); m.settle()
    expect(m.numpad_up() == 1, 'tapping Gain header opens numeric keypad')
    m.np_clear(6)
    for k in ('1', '8', '.', '5', 'sign', 'done'):
        m.tap_np(k)
    g0 = m.state()['preset']['bands'][0][3]
    expect(abs(g0 - (-18.5)) < 0.01, f'Gain +/- negative entry commits -18.5 dB (got {g0})')

    # Gain clamp beyond engine +-24 dB -> +24 dB
    m.tap_at(240, 336); m.settle()
    m.np_clear(8)   # clears digits AND negative sign
    for k in ('3', '5', 'done'):
        m.tap_np(k)
    expect(abs(m.state()['preset']['bands'][0][3] - 24.0) < 0.01,
           f'Gain clamps high to +24 dB (got {m.state()["preset"]["bands"][0][3]})')

    # 3. Q header tap (item 4 y=396..472, header y=396..430 -> tap y=412): decimal and clamping
    m.tap_at(240, 412); m.settle()
    expect(m.numpad_up() == 1, 'tapping Q header opens numeric keypad')
    m.np_clear(6)
    for k in ('2', '.', '5', 'done'):
        m.tap_np(k)
    q0 = m.state()['preset']['bands'][0][4]
    expect(abs(q0 - 2.5) < 0.01, f'Q entry commits 2.5 (got {q0})')

    m.tap_at(240, 412); m.settle()
    m.np_clear(6)
    for k in ('0', '.', '0', '1', 'done'):
        m.tap_np(k)
    expect(abs(m.state()['preset']['bands'][0][4] - 0.1) < 0.01,
           f'Q clamps low to 0.1 (got {m.state()["preset"]["bands"][0][4]})')

    m.tap_at(240, 412); m.settle()
    m.np_clear(6)
    for k in ('2', '5', 'done'):
        m.tap_np(k)
    expect(abs(m.state()['preset']['bands'][0][4] - 10.0) < 0.01,
           f'Q clamps high to 10.0 (got {m.state()["preset"]["bands"][0][4]})')

    # 4. Cancel and scrim tap change nothing
    m.tap_at(240, 412); m.settle()
    m.np_clear(6)
    m.tap_np('3')
    m.tap_np('cancel')
    expect(m.numpad_up() == 0 and abs(m.state()['preset']['bands'][0][4] - 10.0) < 0.01,
           'Cancel leaves Q unchanged at 10.0')

    m.destroy()
    expect(not m.bitmaps, f'destroy frees all bitmaps ({m.bitmaps})')


def unsaved_prompt_tests(ctx):
    """Back with unsaved edits prompts Save / Save As / Don't Save / Cancel and never silently drops edits."""
    expect = ctx.expect
    m = LVPEQ()
    m.open_band(0)

    # Back with NO edits pops immediately without sheet
    m.tap_at(30, 25); m.settle()
    expect(m.view() == LVEQ_PRESET and m.menu_up() == 0, f'Back with no edits pops immediately ({m.view()})')

    # Re-enter Band 0 and edit Gain to +9.5 dB via numpad
    m.tap_at(160, 380); m.settle()
    m.tap_at(240, 336); m.settle()
    m.np_clear(6)
    for k in ('9', '.', '5', 'done'):
        m.tap_np(k)
    expect(abs(m.state()['preset']['bands'][0][3] - 9.5) < 0.01, 'edited gain to +9.5 dB')

    # 1. Back opens sheet; Cancel stays on LVEQ_BAND and keeps edit intact
    m.tap_at(30, 25); m.settle()
    expect(m.view() == LVEQ_BAND and m.menu_up() == 1, 'Back opens unsaved-changes sheet')
    m.tap_sheet('cancel')
    expect(m.view() == LVEQ_BAND and m.menu_up() == 0 and abs(m.state()['preset']['bands'][0][3] - 9.5) < 0.01,
           'Cancel stays on LVEQ_BAND with edits preserved')

    # 2. Regression T11: Back -> Don't Save with state write failure stays on LVEQ_BAND, keeps edits, and toasts
    m.fail = {('write', EQ_STATE + '.tmp')}
    m.calls = []
    m.tap_at(30, 25); m.settle()
    m.tap_sheet('dont')
    expect(m.view() == LVEQ_BAND and abs(m.state()['preset']['bands'][0][3] - 9.5) < 0.01,
           f"Don't Save write failure stays on LVEQ_BAND with edit preserved (view={m.view()}, g={m.state()['preset']['bands'][0][3]})")
    m.fail = set()

    # 2b. Back -> Don't Save with writable state reverts preset to disk (+4.0 dB) and pops to LVEQ_PRESET
    m.tap_at(30, 25); m.settle()
    m.tap_sheet('dont')
    expect(m.view() == LVEQ_PRESET and abs(m.state()['preset']['bands'][0][3] - 4.0) < 0.01,
           f"Don't Save reverts to 4.0 dB and pops to LVEQ_PRESET ({m.view()}, {m.state()['preset']['bands'][0][3]})")

    # 3. Re-enter Band 0, edit Gain to -6.5 dB, Back -> Save writes Studio.txt and pops
    m.tap_at(160, 380); m.settle()
    m.tap_at(240, 336); m.settle()
    m.np_clear(6)
    for k in ('6', '.', '5', 'sign', 'done'):
        m.tap_np(k)
    m.tap_at(30, 25); m.settle()
    m.tap_sheet('save')
    saved_txt = m.fs.get(f'{EQ_DIR}/Studio.txt', b'').decode()
    expect(m.view() == LVEQ_PRESET and '-6.5 dB' in saved_txt,
           f'Save writes -6.5 dB to Studio.txt and pops ({m.view()}, {saved_txt!r})')

    # 4. Re-enter Band 0, edit Q to 3.2, Back -> Save As pushes LVEQ_NAME; Done writes new file and pops back to LVEQ_PRESET
    m.tap_at(160, 380); m.settle()
    m.tap_at(240, 412); m.settle()
    m.np_clear(6)
    for k in ('3', '.', '2', 'done'):
        m.tap_np(k)
    m.tap_at(30, 25); m.settle()
    m.tap_sheet('saveas')
    expect(m.view() == LVEQ_NAME, f'Save As pushes LVEQ_NAME ({m.view()})')
    # Regression S13: speculative lveq_park() (from left-edge touch) must NOT clear leave_how
    m.call(PSYMS['lveq_park'], count=200000)
    # Tap top-right Done pill (x=285, y=25) to save as "Studio (Edited).txt"
    m.tap_at(285, 25); m.settle()
    new_path = f'{EQ_DIR}/Studio (Edited).txt'
    expect(m.view() == LVEQ_PRESET and new_path in m.fs and b'Q 3.2' in m.fs[new_path],
           f'Save As writes {new_path} and returns to LVEQ_PRESET (view={m.view()}, files={[k for k in m.fs if EQ_DIR in k]})')

    # Regression S13: real sleep (Control Center over LVEQ_NAME) runs lveq_sleep() and clears leave_how
    m.tap_at(160, 380); m.settle()
    m.tap_at(240, 412); m.settle()
    m.np_clear(6)
    for k in ('2', '.', '8', 'done'):
        m.tap_np(k)
    m.tap_at(30, 25); m.settle()
    m.tap_sheet('saveas')
    expect(m.view() == LVEQ_NAME, f'Save As pushes LVEQ_NAME for sleep test ({m.view()})')
    m.call(PSYMS['lvkb_set_text'], a0=m.cstr('Studio Sleep'), count=100000)
    m.park_and_wake()
    m.tap_at(285, 25); m.settle()
    expect(m.view() == LVEQ_BAND and f'{EQ_DIR}/Studio Sleep.txt' in m.fs,
           f'real sleep cleared leave_how so Done pops only to LVEQ_BAND (view={m.view()})')

    m.destroy()
    expect(not m.bitmaps, f'destroy frees all bitmaps ({m.bitmaps})')


def kb_park_wake_tests(ctx):
    """Keyboard text and shown state survive Control Center pull-down (park/wake) on LVEQ_NAME and LVEQ_AUTOEQ."""
    expect = ctx.expect
    m = LVPEQ()
    m.put(AE_INDEX, SAMPLE_AE_INDEX)
    m.put(AE_STAMP, b'2000000000\n')   # fresh stamp so no background download triggers

    # 1. LVEQ_NAME (Rename Preset) with keyboard shown
    m.open_hub()
    m.tap_at(160, 355); m.settle()   # Hub -> Presets
    m.tap_at(160, 176); m.settle()   # Presets -> Studio
    # Scroll down to Rename Preset row (y=436..488, end=164 -> screen y=348)
    m.drag(380, 140, 8); m.settle()
    m.tap_at(160, 348); m.settle()
    expect(m.view() == LVEQ_NAME, f'entered LVEQ_NAME ({m.view()})')

    # Set custom text and verify it survives Control Center park/wake (keyboard shown)
    m.call(PSYMS['lvkb_set_text'], a0=m.cstr('MyCustomEQ'), count=100000)
    m.tick(4)
    expect(m.kb_text() == 'MyCustomEQ' and m.kb_shown() == 1, f'LVEQ_NAME initial kb ({m.kb_text()!r}, shown={m.kb_shown()})')
    r = m.park_and_wake()
    expect(r == 0 and m.view() == LVEQ_NAME and m.kb_text() == 'MyCustomEQ' and m.kb_shown() == 1,
           f'LVEQ_NAME preserves text & shown=1 across park/wake (r={r}, txt={m.kb_text()!r}, shown={m.kb_shown()})')

    # Hide keyboard, park/wake again, verify hidden state AND text still preserved
    m.call(PSYMS['lvkb_show'], a0=0, count=100000)
    m.settle()
    expect(m.kb_shown() == 0, 'keyboard hidden before second park')
    r2 = m.park_and_wake()
    expect(r2 == 0 and m.kb_text() == 'MyCustomEQ' and m.kb_shown() == 0,
           f'LVEQ_NAME preserves text & shown=0 across park/wake (r={r2}, txt={m.kb_text()!r}, shown={m.kb_shown()})')

    # Pop back to Presets -> enter LVEQ_AUTOEQ (row 0 at y=86)
    m.tap_at(30, 25); m.settle()   # NAME -> PRESET
    m.tap_at(30, 25); m.settle()   # PRESET -> LIB
    m.tap_at(160, 86); m.settle()  # LIB -> AUTOEQ
    expect(m.view() == LVEQ_AUTOEQ, f'entered LVEQ_AUTOEQ ({m.view()})')

    m.call(PSYMS['lvkb_set_text'], a0=m.cstr('hd 600'), count=100000)
    m.tick(4)
    expect(m.kb_text() == 'hd 600' and m.kb_shown() == 1, f'LVEQ_AUTOEQ initial kb ({m.kb_text()!r}, shown={m.kb_shown()})')
    r3 = m.park_and_wake()
    expect(r3 == 0 and m.view() == LVEQ_AUTOEQ and m.kb_text() == 'hd 600' and m.kb_shown() == 1,
           f'LVEQ_AUTOEQ preserves text & shown=1 across park/wake (r={r3}, txt={m.kb_text()!r}, shown={m.kb_shown()})')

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


def ae_eq_files(m):
    return sorted(k.rsplit('/', 1)[1] for k in m.fs if k.startswith(EQ_DIR + '/'))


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
    m.tap_at(160, 355); m.settle()   # Hub -> Presets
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
    expect(its0[0]['kind'] == LVC_FIELD and its0[2] == dict(kind=LVC_NOTE, tail=0, val=0, title_ptr=its0[2]['title_ptr'], title='Search', sub='', value=''),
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
    # Real screen tap on row 0: field(60..112=52) + hdr(112..146=34) + row0(146..206=60 -> y=176)
    m.point('down', 160, 176); m.tick(2); m.point('up', 160, 176); m.tick(1)
    expect(ae_rows(m)[0] == ('Sennheiser HD 600', 'Downloading…', LVC_TAIL_SPINNER) and not log,
           f'screen tap on row 0 shows Downloading… immediately ({ae_rows(m)[0]})')
    # Second tap while downloading (same row and another row) does nothing
    ae_tap(m, 0); ae_tap(m, 5)
    ae_settle(m)
    expect([u for u, _ in log] == [ae_purl(HD600)] and ae_eq_files(m) == ['Sennheiser HD 600.txt'] and AE_PRESET not in m.fs,
           f'downloaded and installed Sennheiser HD 600.txt with no leftover preset.part ({ae_eq_files(m)})')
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
    expect(ae_eq_files(m) == ['Sennheiser HD 600 (Rtings).txt', 'Sennheiser HD 600.txt']
           and ae_rows(m)[5][1] == 'In use' and ae_rows(m)[0][1] == 'Saved to EQ · Tap to use',
           f'second source gets (Rtings) suffix and becomes In use ({ae_eq_files(m)})')
    ae_tap(m, 1); ae_settle(m)
    expect('Sennheiser HD 600 (crinacle).txt' in ae_eq_files(m), 'third source gets (crinacle) suffix')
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
    before = set(ae_eq_files(m))
    ae_tap(m, 0); ae_settle(m)
    added = sorted(set(ae_eq_files(m)) - before)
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
           f'unstamped user Foo.txt preserved; AutoEq installs as Foo (oratory1990).txt ({ae_eq_files(m)})')
    m.destroy()

    # Numbered source variants + FAT-safe sanitization + UTF-8 truncation
    m = ae_open(ae_site(presets=npre), index=ae_synth(nlines))
    ae_type(m, 'foo')
    for r in range(4):
        ae_tap(m, r); ae_settle(m)
    expect(ae_eq_files(m) == ['Foo (Rtings 2).txt', 'Foo (Rtings 3).txt', 'Foo (Rtings).txt', 'Foo.txt'],
           f'same-name multi-target variants numbered cleanly ({ae_eq_files(m)})')
    for q in ('a/b', 'hidden', 'bar', 'aaaaa', 'xxx'):
        ae_type(m, q); ae_tap(m, 0); ae_settle(m)
    san = [n for n in ae_eq_files(m) if not n.startswith('Foo')]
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
        expect(toasts(m) == [word] and ae_eq_files(m) == [] and AE_PRESET not in m.fs
               and ae_rows(m)[0][1] == 'oratory1990 · Over-ear',
               f'preset failure ({what}): toast "{word}", nothing installed, row restored ({toasts(m)})')
        # Retry after recovery succeeds
        m.wifi, m.curl_site = 4, ae_site(presets=ae_presets)
        ae_tap(m, 0); ae_settle(m)
        expect(ae_eq_files(m) == ['Sennheiser HD 600.txt'], f'row retry succeeds after {what}')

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
        expect(toasts(m) == ['Cannot read this preset'] and ae_eq_files(m) == [] and AE_PRESET not in m.fs
               and ae_rows(m)[0][1] == 'oratory1990 · Over-ear', f'bad preset ({what}): toast and clean rollback')

    # Rename failure into EQ folder -> "Storage unavailable", preset.part removed
    m.curl_site = ae_site(presets=ae_presets)
    m.fail.add(('rename', EQ_DIR + '/Sennheiser HD 600.txt'))
    ae_tap(m, 0); ae_settle(m)
    m.fail.discard(('rename', EQ_DIR + '/Sennheiser HD 600.txt'))
    expect(toasts(m) == ['Storage unavailable'] and ae_eq_files(m) == [] and AE_PRESET not in m.fs,
           f'EQ rename failure shows Storage unavailable and unlinks preset.part ({toasts(m)})')

    lenient = b'Preamp: -3 dB\nDevice: x\nFilter 1: ON PK Fc 100 Hz Gain 2 dB Q 1\nFilter 2: ON LP Fc 12000 Hz\n'
    m.curl_site = ae_site(presets={ae_purl(HD600): lenient})
    ae_tap(m, 0); ae_settle(m)
    expect(ae_eq_files(m) == ['Sennheiser HD 600.txt'] and toasts(m) == [], 'lenient preset with skipped line accepted')
    m.destroy()

    # Query change mid-download still completes install and updates matching row
    m = ae_open(ae_site(presets=ae_presets))
    ae_type(m, 'hd 600'); ae_tap(m, 0)
    ae_type(m, 'sennheiser hd 600')
    expect(ae_eq_files(m) == ['Sennheiser HD 600.txt'] and ae_rows(m)[0][1] == 'In use',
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
    expect(ae_eq_files(m) == [] and AE_PRESET not in m.fs and ae_st(m)[:2] == (AE_E['FAILED'], AE_PN['CANCELLED']),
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


SECTIONS = [hub_tests, tenband_tests, preset_band_tests, band_nav_tests, numpad_tests, unsaved_prompt_tests, kb_park_wake_tests,
            autoeq_parse_install_tests, autoeq_net_tests]
