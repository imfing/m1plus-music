"""LVGL Listening Stats & Ranking (patch/lvstats.c, patch/lvgl/lvst.c) and LVGL Home Listening Stats card
(patch/lvhome.c, patch/lvgl/lvhom.c, patch/lspage.c): Week/Month dashboard, period stepper, hold-to-inspect Week bar
chart, grouped Most Played card, Light mode, empty period, in-place Ranking level (Songs/Artists/Albums + lazy art +
Back pop), and LVGL Home 7-day Stats card tap."""
import os
from PIL import Image
from harness import *   # noqa: F401,F403

L = sibling('lvgl')
VH = sibling('lvhome')
LS = sibling('listens')
LSP = sibling('lspage')
WIN, BIG = L.WIN, 200000000
XX = os.path.join(WORK, 'rootfs', 'release', 'assets', 'default', 'raw', 'images', 'xx')
BG_FILE = '/mnt/data/m1plus/appearance-background'


class LVST(L.LVN):
    def __init__(self, fixture=None, light=False):
        super().__init__(albums=4)
        self.wall = LSP.NOW
        self.card_mounted = True
        self.dirs.update({'/mnt/mmc', '/mnt/mmc/.m1plus', LS.DIR})
        fs = LS.week_fixture() if fixture is None else fixture
        for k, v in fs.items():
            self.fs[f'{LS.DIR}/{k}'] = v.encode() if isinstance(v, str) else v
        if light:
            self.fs[BG_FILE] = b'2\n'
        self.nav_opened = []
        for fn in ('albums_open_artist', 'cc_open_album', 'pod_toast'):
            if fn in PSYMS:
                self.handlers[PSYMS[fn]] = fn
        for p in os.listdir(XX):
            if p.startswith(('ah_nav_', 'pod_c', 'albumcover_s')) and p.endswith('.png'):
                with Image.open(os.path.join(XX, p)) as im:
                    self.images.setdefault(p[:-4], (*im.size, im.convert('RGBA').tobytes()))

    def _hook(self, u, address, size, _):
        name = self.handlers.get(address, '')
        a0, a1, a2 = (u.reg_read(r) for r in (L.UC_MIPS_REG_A0, L.UC_MIPS_REG_A1, L.UC_MIPS_REG_A2))
        if name in ('albums_open_artist', 'cc_open_album'):
            self.nav_opened.append((name, a0, a1, a2))
            u.reg_write(L.UC_MIPS_REG_V0, 0); u.reg_write(L.UC_MIPS_REG_PC, u.reg_read(L.UC_MIPS_REG_RA)); return
        if name == 'pod_toast':
            self.nav_opened.append(('toast', self.read_cstr(a0)))
            u.reg_write(L.UC_MIPS_REG_V0, 0); u.reg_write(L.UC_MIPS_REG_PC, u.reg_read(L.UC_MIPS_REG_RA)); return
        super()._hook(u, address, size, _)

    def drain_worker(self):
        if self.thread:
            fn, arg = self.thread
            self.thread = None
            self.call(fn, a0=arg, count=400000000)
        self.settle()
        self.tick(4)

    def open_stats(self):
        self.thread = None
        self.calls = []
        assert self.call(PSYMS['pod_open_listens'], count=BIG) == 0
        opened = list(self.calls)
        self.drain_worker()
        return opened


def dash_tests(ctx):
    """LVGL Listening Stats dashboard: opens in LVGL, Week/Month switch, stepper, hold-to-inspect chart, Light mode, empty."""
    expect = ctx.expect
    m = LVST()
    opened = m.open_stats()
    expect(('window_open', 'm1plus_lvgl') in opened, f'pod_open_listens opens LVGL Listening Stats ({opened})')
    # Chart area (VIEW_Y(50) + SG_TITLE_H(52) + LSH_H(208) = 310 .. 460 -> y=310..449) renders card & bars
    chart_lit = sum((m.px(x, y) & 0xffffff) != 0 for x in range(20, 300, 4) for y in range(320, 445, 4))
    expect(chart_lit > 200, f'dashboard draws chart card and bars ({chart_lit})')
    # Hold on Week chart bar >= LSP_HOLD_MS (150ms) inspects that day and changes header/bars; release restores Daily average
    before = m.frame()
    m.point('down', 120, 380)
    m.tick(12)   # 192ms > LSP_HOLD_MS
    held = m.frame()
    expect(held != before, 'holding Week bar chart highlights inspected day and updates header')
    m.point('up', 120, 380); m.settle()
    expect(m.frame() == before, 'releasing bar restores Daily average view')
    # Tap Month segment (right half of segmented control at y = 50 + 52 + 18 = 120, x = 230)
    period = lambda: undo(m.read_cstr(m.word(PSYMS['lst_s'] + 32)))
    for start, end in ((230, 80), (162, 158)):
        m.thread = None
        m.swipe(start, end, 8, y=120)
        expect(not m.thread and m.frame() == before, f'dragging from Month to Week leaves Week selected ({start}, {end})')
    expect(period() == 'Nov 30 \u2013 Dec 6', f'initial period is current week ({period()!r})')
    m.thread = None
    m.tap_at(230, 120)
    if m.thread:
        fn, arg = m.thread
        m.thread = None
        m.call(fn, a0=arg, count=400000000)
    m.tick(2)
    expect(m.call(PSYMS['lvu_moving'], count=10000) == 1, 'Week -> Month animates segmented thumb and chart bars')
    m.settle(); m.tick(4)
    month_frame = m.frame()
    expect(month_frame != before and period() == 'December 2026',
           f'switching to Month from current week shows current month ({period()!r})')
    # Tap Week segment (left half at x = 80, y = 120)
    m.thread = None
    m.tap_at(80, 120); m.drain_worker()
    expect(period() == 'Nov 30 \u2013 Dec 6', f'switching back to Week keeps current week ({period()!r})')
    # Step earlier (< at x = 30, y = 50 + 52 + LSH_STEP_CY(62) = 164)
    m.thread = None
    m.tap_at(30, 164); m.drain_worker()
    earlier = m.frame()
    expect(earlier != before and period() == 'Nov 23 \u2013 29',
           f'stepping to earlier week loads previous period ({period()!r})')
    # Switching to Month from a past week keeps that viewed month (November 2026, not today's December 2026)
    m.thread = None
    m.tap_at(230, 120); m.drain_worker()
    expect(period() == 'November 2026', f'Week -> Month preserves viewed period ({period()!r})')
    # Switching back to Week from a past month keeps that month's first week (Oct 26 - Nov 1, not today)
    m.thread = None
    m.tap_at(80, 120); m.drain_worker()
    expect(period() == 'Oct 26 \u2013 Nov 1', f'Month -> Week preserves viewed period ({period()!r})')
    # Step forward back to current week (> at x = 290, y = 164)
    for _ in range(5):
        m.thread = None
        m.tap_at(290, 164); m.drain_worker()
    expect(m.frame() == before, f'stepping forward returns to current week ({period()!r})')
    # Back closes window cleanly
    calls = m.tap_at(30, 25)
    expect('navigator_back' in [c[0] for c in calls], f'Back at dashboard closes window ({calls})')
    m.destroy()
    expect(not m.bitmaps, f'destroy frees all bitmaps ({m.bitmaps})')

    # Light mode paints #F2F2F7 grouped canvas with #FFFFFF cards (matching Settings)
    ml = LVST(light=True)
    ml.open_stats()
    expect((ml.px(5, 60) & 0xffffff) == 0xf7f2f2 and (ml.px(20, 330) & 0xffffff) == 0xffffff,
           f'Light mode renders #F2F2F7 canvas with #FFFFFF cards ({ml.px(5, 60):#x}, {ml.px(20, 330):#x})')
    ml.destroy()

    # Empty ledger opens cleanly without crashing
    me = LVST(fixture={})
    me.open_stats()
    me.destroy()
    expect(not me.bitmaps, 'empty Listening Stats destroys cleanly')


def rank_tests(ctx):
    """Most Played row tap pushes Ranking level in-place, switches Songs/Artists/Albums, taps rows, Back pops to Dashboard."""
    expect = ctx.expect
    m = LVST()
    m.open_stats()
    dash_frame = m.frame()
    # Scroll down so Most Played rows are in view (rows_y = 52 + 208 + 150 + 36 = 446 -> scroll ~260 px)
    m.swipe(160, 380, 6, y=100)
    # Wait — swipe(x0, x1, steps, y=...) is horizontal; use vertical drag via point()!
    for y in (380, 300, 220, 140, 80):
        m.point('down' if y == 380 else 'move', 160, y); m.tick(1)
    m.point('up', 160, 80); m.settle()
    off = m.call(PSYMS['lvst_off'], count=100000)
    expect(off > 100, f'dashboard scrolls down to Most Played ({off})')
    # Each row's figure is level with its chevron
    shown = m.frame()
    def middle(x0, x1, top):
        ys = [y for y in range(top + 8, top + O['LSR_H'] - 4) for x in range(x0, x1) if shown[(y * L.W + x) * 4 + 1] > 90]
        return (min(ys) + max(ys)) / 2 if ys else -1
    for k in range(3):
        top = 50 + 446 - off + k * O['LSR_H']
        val, chev = middle(250, O['LSR_TIME_R'], top), middle(O['LIST_CHEV_X'], O['LIST_CHEV_X'] + 10, top)
        expect(val > 0 and chev > 0 and abs(val - chev) <= 3, f'Most Played row {k}: figure level with the chevron ({val} vs {chev})')
    # Row 0 (Top Song) screen y = 50 + 446 - off + 32
    ry = 50 + 446 - off + 32
    m.thread = None
    m.tap_at(160, ry); m.drain_worker()
    # Now on Level 1 Ranking (Songs tab): tick a few frames for lazy art decode
    m.tick(8)
    rank_songs = m.frame()
    expect(rank_songs != dash_frame, 'tapping Top Song transitions in-place to Most Played Ranking')
    # Switch to Artists tab (x = 160, y = 50 + LKH_SEG_Y(30) + 18 = 98)
    m.tap_at(160, 98); m.settle(); m.tick(6)
    rank_artists = m.frame()
    expect(rank_artists != rank_songs, 'switching to Artists tab updates ranking list')
    # Tap first artist row (y = 50 + LKH_H(78) + 32 = 160) -> either opens artist or toasts Not in Library
    m.nav_opened.clear()
    m.tap_at(160, 160); m.settle()
    expect(len(m.nav_opened) == 1, f'tapping artist row acts ({m.nav_opened})')
    # Switch to Albums tab (x = 260, y = 98)
    m.tap_at(260, 98); m.settle(); m.tick(6)
    m.nav_opened.clear()
    m.tap_at(160, 160); m.settle()
    expect(len(m.nav_opened) == 1, f'tapping album row acts ({m.nav_opened})')
    # Left-edge swipe right pops Ranking -> Dashboard (no navigator_back!)
    m.calls = []
    m.point('down', 6, 220); m.tick(1)
    for x in (40, 100, 180):
        m.point('move', x, 220); m.tick(1)
    m.point('up', 180, 220); m.settle()
    expect('navigator_back' not in [c[0] for c in m.calls], f'left-edge swipe pops Ranking to Dashboard ({m.calls})')
    # Re-enter Ranking and test Back button pop
    m.thread = None
    m.tap_at(160, ry); m.drain_worker()
    calls = m.tap_at(30, 25); m.settle()
    expect('navigator_back' not in [c[0] for c in calls], f'Back pops Ranking to Dashboard ({calls})')
    # Back again at Dashboard closes window
    calls = m.tap_at(30, 25)
    expect('navigator_back' in [c[0] for c in calls], f'second Back closes Listening Stats ({calls})')
    m.destroy()


def home_card_tests(ctx):
    """LVGL Home shows the Last 7 Days Listening Stats card and tapping it opens LVGL Listening Stats."""
    expect = ctx.expect
    files = {f'{LS.DIR}/{k}': v.encode() for k, v in LS.week_fixture().items()}
    m = VH.LVH(pins=0, mix=False, recent=0, bar=False, start=False, files=files)
    m.wall = LSP.NOW
    m.card_mounted = True
    m.dirs.update({'/mnt/mmc', '/mnt/mmc/.m1plus', LS.DIR})
    # Open LVGL Home (starts all 6 headless modules including lshome_start)
    m.start()
    m.windows['m1plus_lvgl'] = VH.L.LVS.OVER
    # Run lhc_tick to spawn worker, drain worker, run lhc_tick to apply cache -> calls lvhome_changed()
    m.thread = None
    m.call(PSYMS['lhc_tick'], a0=0, count=BIG)
    expect(m.thread is not None, 'lhc_tick spawns last-7-days worker')
    fn, arg = m.thread; m.thread = None
    m.call(fn, a0=arg, count=400000000)
    m.call(PSYMS['lhc_tick'], a0=0, count=BIG)
    m.modules()
    # Scroll down to the bottom of Home so the Stats card is visible, then check pixels & tap it
    for y in (380, 240, 100):
        m.point('down' if y == 380 else 'move', 160, y); m.tick(1)
    m.point('up', 160, 100); m.settle()
    off = m.call(PSYMS['lve_off'], count=100000)
    # Menu has default 6 rows + Extras = 7 rows (7 * 52 = 364) + HOME_PAD(8) = 372 -> card top = 372 + LHC_TOP(44) = 416
    cy = 8 + 7 * 52 + O['LHC_TOP'] - off + O['LHC_H'] // 2
    card_lit = sum((m.px(x, y) & 0xffffff) != 0 for x in range(20, 300, 4) for y in range(max(0, cy - 28), min(449, cy + 28), 4))
    expect(card_lit > 100, f'LVGL Home renders Listening Stats card ({card_lit})')
    calls = m.tap_at(160, cy)
    expect(('window_open', 'm1plus_lvgl') in calls, f'tapping Home Listening Stats card opens LVGL Listening Stats ({calls})')


def open_cc_and_dismiss(m):
    """Open LVGL Control Center overlay over Listening Stats, then dismiss it and wake Listening Stats."""
    cc_win = m.alloc(0x80)
    m.u.mem_write(cc_win, bytes(0x80))
    m.setword(cc_win + 8, 320)
    m.setword(cc_win + 12, 450)
    m.windows['m1plus_lvgl'] = cc_win
    r = m.call(PSYMS['pd_open_dialog'], a0=m.cstr('dialog/dropdown_dialog'), count=BIG)
    m.top_main = cc_win
    m.settle()
    cc_up = m.call(PSYMS['lvcc_is_open'], count=100000)
    m.call(PSYMS['lvh_on_destroy'], a0=cc_win, a1=0, count=20000000)
    m.window = m.top_main = WIN
    m.tick(3)
    m.settle()
    return r, cc_up


def regression_tests(ctx):
    """Parkability with Now Playing open and scroll offset preservation across return and background refresh."""
    expect = ctx.expect
    # 1. Scroll position preserved across Control Center park/wake + background refresh and Ranking Back
    m = LVST()
    m.open_stats()
    for y in (380, 300, 220, 140, 80):
        m.point('down' if y == 380 else 'move', 160, y); m.tick(1)
    m.point('up', 160, 80); m.settle()
    off = m.call(PSYMS['lvst_off'], count=100000)
    expect(off > 100, f'Dashboard scrolled down ({off})')
    # Control Center park/wake triggers lvst_front() -> background refresh; scroll must stay at off before & after worker
    m.thread = None
    r, cc_up = open_cc_and_dismiss(m)
    expect(r == 0 and cc_up == 1, f'Control Center opened over Stats Dashboard ({r}, {cc_up})')
    expect(m.call(PSYMS['lvst_off'], count=100000) == off,
           f'Dashboard scroll preserved immediately on wake ({m.call(PSYMS["lvst_off"], count=100000)} vs {off})')
    m.drain_worker()
    expect(m.call(PSYMS['lvst_off'], count=100000) == off,
           f'Dashboard scroll preserved after background refresh completes ({m.call(PSYMS["lvst_off"], count=100000)} vs {off})')
    # Push Ranking (level 1) and Back to Dashboard (level 0) preserves scroll offset
    ry = 50 + 446 - off + 32
    m.thread = None
    m.tap_at(160, ry); m.drain_worker()
    m.tap_at(30, 25); m.settle()
    expect(m.call(PSYMS['lvst_off'], count=100000) == off,
           f'Dashboard scroll preserved returning from Ranking ({m.call(PSYMS["lvst_off"], count=100000)} vs {off})')

    # 2. Parkability when LVGL Now Playing is open over Listening Stats
    rec = m.record(album='Kind of Blue', artist='Miles Davis', path='/mnt/mmc/m/0.flac', title='So What')
    m.songs = [rec]; m.play([rec], 0); m.reports(0, at=(30, 200))
    m.tap_at(290, 25); m.settle(); m.tick(4)
    expect(m.call(PSYMS['lvp_on'], count=1000) == 1, 'Now Playing opened over Stats')
    expect(m.call(PSYMS['lvst_park'], count=10000) == 0xffffffff, 'lvst_park returns -1 when Now Playing is open')
    r, cc_up = open_cc_and_dismiss(m)
    expect(r == 0 and cc_up == 1 and m.call(PSYMS['lvp_on'], count=1000) == 1,
           f'Control Center opens and wakes cleanly over Stats + Now Playing ({r}, {cc_up})')
    m.destroy()

    # 3. Light Mode scrolled top fade blends seamlessly with #F2F2F7 canvas (no white nb_fade stripe at y=50)
    ml = LVST()
    ml.fs['/mnt/data/m1plus/appearance-background'] = b'2\n'
    ml.open_stats()
    for y in (320, 270, 230):
        ml.point('down' if y == 320 else 'move', 160, y); ml.tick(1)
    ml.point('up', 160, 230); ml.settle()
    # y=49 is navbar canvas, y=50..54 is top of view where empty canvas sits at x=160 -> must stay #F2F2F7 (0xfff7f2f2)
    above, seam = ml.px(160, 49) & 0xffffff, ml.px(160, 50) & 0xffffff
    expect(ml.call(PSYMS['lvst_off'], count=100000) > 20 and above == 0xf7f2f2 and seam == 0xf7f2f2,
           f'Light Mode Listening Stats top fade matches #F2F2F7 canvas without a white seam (above={above:#x}, seam={seam:#x})')
    ml.destroy()


SECTIONS = [dash_tests, rank_tests, home_card_tests, regression_tests]
