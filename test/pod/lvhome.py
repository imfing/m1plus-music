"""Home drawn by LVGL (patch/lvhome.c, patch/lvgl/lvhom.c) over the widgets of its window, the real modules under it (docs/modules/lvgl.md "Home")."""
import os
from PIL import Image
from harness import *   # noqa: F401,F403
import pod_pins_home as HP, pod_recent as RP
L = sibling('lvgl')
globals().update({k: v for k, v in vars(L).items() if k in ('WIN', 'BIG', 'W', 'H', 'LVN', 'menu', 'pick', 'colour', 'cover_box')})
DMT = sibling('dailymix')
XX = os.path.join(WORK, 'rootfs/release/assets/default/raw/images/xx')


class LVH(LVN):
    """Home with albums 0.. pinned, albums 6.. played last, the day's mix and the player on a track of album 3 (docs: the default menu)."""
    def __init__(self, pins=4, mix=True, recent=6, bar=True, start=True, files=(), **kw):
        super().__init__(**kw)
        self.window = self.top_main = WIN
        for p in os.listdir(XX):
            if p.startswith(('mb_', 'dm_', 'pod_c', 'pod_ic_', 'rm_', 'p_')) and p.endswith('.png'):
                with Image.open(os.path.join(XX, p)) as im: self.images.setdefault(p[:-4], (*im.size, im.convert('RGBA').tobytes()))
        self.titles = [tuple(self.read_cstr(self.word(r + O[k])) for k in ('REC_ARTIST', 'REC_ALBUM')) for r in self.showlist]
        path = lambda i: f'/mnt/mmc/m/{i}/1.flac'
        if pins: self.fs[L.PINS] = HP.dump([('a', RP.identity(self.titles[i][1]), (album_key(*self.titles[i]), 0, 0, 0), self.titles[i][1], path(i)) for i in range(pins)])
        if recent: self.fs['/mnt/mmc/.m1plus/recently-played'] = RP.dump([(RP.identity(t), album_key(a, t), 1, t, a, path(i)) for i, (a, t) in list(enumerate(self.titles))[6:6 + recent]])
        if mix: self.fs[DMT.MIX], self.fs[DMT.ART] = DMT.mix_file(), DMT.art_file()
        self.fs.update(dict(files))
        if bar: self.reports(0)
        if start: self.start()

    def _hook(self, u, address, size, _):
        ret = {'pal_one': 1, 'image_manager': 1, 'image_manager_unload_all': 0}.get(self.handlers.get(address))
        if ret is None: return super()._hook(u, address, size, _)
        u.reg_write(UC_MIPS_REG_V0, ret); u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))

    def start(self):
        prev = self.windows.get('m1plus_lvgl')
        self.windows['m1plus_lvgl'] = WIN
        r = self.call(PSYMS['lvhome_open'], a0=1, count=BIG)
        if prev is None: self.windows.pop('m1plus_lvgl', None)
        else: self.windows['m1plus_lvgl'] = prev
        assert r == 0 and self.on(), f'LVGL did not take Home (r={r})'
        self.calls.clear()
        self.modules()

    def modules(self):
        """The modules' own timers until their pictures are made."""
        for n in ('mb_first', 'pn_first', 'rc_first', 'dm_tick'): self.call(PSYMS[n], count=BIG)
        for _ in range(8): self.call(PSYMS['pn_tick'], count=BIG); self.call(PSYMS['rc_tick'], count=BIG)
        self.settle(); self.tick(40)

    def on(self): return self.call(PSYMS['lvhome_on'], count=1000)

    def back(self):
        """Back of the album page over Home; the calls."""
        seen = self.tap_at(30, 25); self.settle(); return seen

    def contact(self, xs, ys, lift=True, us=16000):
        """A contact through those points, a tick each; the calls."""
        self.point('down', xs[0], ys[0]); self.tick(); seen = []
        for x, y in zip(xs[1:], ys[1:]): self.point('move', x, y); self.tick(us=us); seen += self.calls
        if lift:
            self.point('up', xs[-1], ys[-1])
            for _ in range(4): self.tick(); seen += self.calls
        return seen

    def order(self): return [self.read_cstr(self.word(PSYMS['lhe'] + 276 + 12 * i)) for i in range(self.word(PSYMS['lhe'] + 12))]   # (lhe.m.cell, lhe.m.pins)


BACK = '/mnt/data/m1plus/appearance-background'
BAR_Y, PIN_B = 412, (155, 60)
line = lambda a, b, n: [a + (b - a) * i // n for i in range(n + 1)]
windows = lambda calls: [c[1] for c in calls if c[0] == 'window_open']


def shown(idle=True, **kw):
    """Home at rest, the pill of the cover worker stopped."""
    m = LVH(**kw)
    if idle: m.call(PSYMS['homecover_home_stop'], count=BIG)
    m.settle(); return m


def open_tests(ctx):
    """LVGL Home opens directly on m1plus_lvgl, or closes and falls back to Shanling Home on failure."""
    expect = ctx.expect
    m = shown(); still = m.frame()
    expect(m.on(), 'LVGL Home is active')
    expect(m.order() == ['A00', 'B01', 'C02', 'D03'], f'the pins stand on top ({m.order()})')
    expect([m.px(57 + 98 * i, 60) == colour(i) for i in range(3)] == [True] * 3, 'with their covers')
    if PERF: m.count()
    m.tick()
    expect(not m.areas, 'at rest a tick draws nothing')
    if PERF: expect(m.icount < 100000, f'idle tick costs {m.icount} instructions')
    m.modules(); expect(m.frame() == still, "and the modules' own ticks change nothing")
    m = LVH(start=False); m.windows['m1plus_lvgl'] = WIN; m.handlers[PSYMS['lvu_open']] = 'refused'
    ret = m.call(PSYMS['lvhome_open'], a0=1, count=BIG); calls = list(m.calls)
    expect(ret == 0xffffffff and not m.on() and any(c[0] == 'navigator_back' for c in calls), f'LVGL without memory: fails and backs out ({ret:#x}, {calls})')
    # lvh_run failures (paint/touch handler registration or timer_add) must fail lvhome_open and unwind cleanly
    for label, setup in (
        ('EVT_AFTER_PAINT registration fails', lambda mm: setattr(mm, 'widget_on_fail', frozenset({O['EVT_AFTER_PAINT']}))),
        ('EVT_POINTER_DOWN registration fails', lambda mm: setattr(mm, 'widget_on_fail', frozenset({O['EVT_POINTER_DOWN']}))),
        ('timer_add fails', lambda mm: setattr(mm, 'timer_fail', True)),
    ):
        m = LVH(start=False); m.windows['m1plus_lvgl'] = WIN; setup(m)
        ret = m.call(PSYMS['lvhome_open'], a0=1, count=BIG); calls = list(m.calls)
        expect(ret == 0xffffffff and not m.on() and m.word(PSYMS['lvh'] + 4) == 0 and any(c[0] == 'navigator_back' for c in calls),
               f'{label}: lvhome_open fails, unwinds lvh, and backs out ({ret:#x}, lvh.win={m.word(PSYMS["lvh"] + 4):#x})')
    m = LVH(files={BACK: b'2\n'}); m.settle(); paper = 0xff000000 | O['LIGHT_PAPER'] * 0x10101
    expect(m.on() and m.px(3, 300) == paper and any(m.px(x, 300) & 255 < 0x40 for x in range(60, 160)), f'Light: LVGL too, dark words on paper ({m.px(3, 300):x})')
    # Boot fade-in from black + pre-decoded covers on frame 0 (before any pn_first/rc_first timer runs)
    m = LVH(start=False, files={BACK: b'2\n'}); m.windows['m1plus_lvgl'] = WIN
    m.watch[PSYMS['m1_bar_under']] = 'm1_bar_under'
    r = m.call(PSYMS['lvhome_open'], a0=1, count=BIG)
    bmps_during = len(m.bitmaps)
    expect(any(c[0] == 'm1_bar_under' for c in m.calls),
           'Light Home starts boot fade-in with status bar bound to black fade strip')
    m.tick(1)
    boxes = [cover_box(m, i) for i in range(3)]
    expect(r == 0 and all(b and b[2] - b[0] >= 80 for b in boxes),
           f'Home pre-decodes cached pin covers before frame 0 (no 150 ms pop-in wait; boxes={boxes})')
    seen = []
    for _ in range(25): m.tick(); seen += m.calls
    expect(len(m.bitmaps) == bmps_during - 2 and any(c[0] == 'm1_bar_under' for c in seen),
           f'boot fade-in completes, frees old+strip ({bmps_during} -> {len(m.bitmaps)}), and restores normal status bar')
    m = shown(bar=False); expect(m.px(160, 440) == 0xff000000, 'nothing plays: no mini player')
    m = shown(); frame, held = m.word(PSYMS['lvh'] + 12), len(m.owned); m.destroy(); expect(frame not in m.bitmaps and len(m.owned) < held and not m.on(), 'the window closes: LVGL ends')


def tap_tests(ctx):
    """What a tap on LVGL Home does."""
    expect = ctx.expect
    m = shown(); seen = m.contact([80, 130, 180, 230, 80], [291] * 5)
    expect(not windows(seen), 'a horizontal drag returning to its start does not open Cover Flow')
    m = shown(); seen = m.tap_at(150, 291); expect(windows(seen) == ['m1plus_lvgl'], f'the first row: Cover Flow ({windows(seen)})')
    m = shown(); seen = m.tap_at(150, 343); expect(windows(seen) == ['m1plus_lvgl'], f'the second: Albums ({windows(seen)})')
    m = shown(); still = m.frame(); seen = m.contact([150] * 3, [291, 270, 240]); m.settle(); expect(not windows(seen) and m.frame() != still, 'a drag scrolls and opens nothing')
    # an album out of a pin and back
    m = shown(); box = cover_box(m, 1); seen = m.tap_at(*PIN_B); way = [cover_box(m, 1)]
    while m.moving(): m.tick(us=16667); way.append(cover_box(m, 1))
    expect(not windows(seen) and way[-1][2] - way[-1][0] > 150 and all(a[1] <= b[1] + 40 for a, b in zip(way, way[1:])), f"a pinned album's cover flies into the header ({box}, {way[-1]})")
    seen = m.back(); expect(cover_box(m, 1) == box and 'navigator_back' not in [c[0] for c in seen], f'Back brings it home ({cover_box(m, 1)})')
    m.modules(); expect(cover_box(m, 1) == box and m.on(), 'the modules run on under it')
    for i in (2, 0, 2):
        x, y = cover_box(m, i)[:2]; seen = m.tap_at(x + 40, y + 40); m.settle(); expect('navigator_to_with_context' not in [c[0] for c in seen] and m.px(160, 150) == colour(i), f'then another album, {i}'); m.back(); m.tick(40)
    # Recently Played, Daily Mix
    m = shown(files={DMT.MIX: b''}, mix=False)
    for _ in range(2): m.drag(330, 90, 12, hold=10); m.settle(); m.tick(80)
    box = cover_box(m, 6); expect(box and box[2] - box[0] > 130, f'Recently Played is under the menu ({box})')
    m.tap_at(box[0] + 40, box[1] + 60); m.settle(); expect(m.px(160, 150) == colour(6), 'its tap opens the album'); m.back(); expect(cover_box(m, 6) == box, 'and Back returns to it')
    m = shown(); m.drag(330, 60, 12, hold=10); m.settle(); m.tick(80); m.drag(330, 80, 12, hold=10); m.settle(); m.tick(80)
    seen = m.tap_at(100, 200); expect([c for c in seen if c[0] == 'toolsQueryDbTable' and '/p00.flac' in c[2]], 'the mix card opens the mix')


def coast_tests(ctx):
    """A tap while LVGL Home still coasts, or springs back at its end (patch/lvgl/lvscroll.c)."""
    expect = ctx.expect
    def after(ticks, points):
        """A flick to the end of the page, then a contact of 16 ms a point; the album opened?"""
        m = shown(pins=8); m.contact([20] * 6, [380, 360, 330, 295, 255, 215]); m.tick(ticks); going = m.moving()
        m.contact([90] * points, [230] * points); return m, going, m.call(PSYMS['lvd_shown'], count=1000) > 0
    m, going, opened = after(4, 6); expect(going and not opened, 'a tap on the fast list stops it and opens nothing')
    m.settle(); m.contact([90] * 6, [230] * 6); expect(m.call(PSYMS['lvd_shown'], count=1000) > 0, 'the next one opens')
    for ticks in (22, 28): expect(after(ticks, 6)[1:] == (1, True), f'one as it springs back opens the album ({ticks})')
    expect(not after(12, 3)[2], 'a short contact right after the flick is a flick the panel missed')
    expect(after(26, 4)[2], 'later the same one is a tap')
    # Home background timers yield while LVGL Home is being dragged / coasting
    m = shown(idle=False, pins=8); m.settle()
    expect(m.call(PSYMS['lvh_busy'], count=10000) == 0, 'lvh_busy is 0 while Home is at rest')
    m.point('down', 160, 300); m.tick(2)
    expect(m.call(PSYMS['lvh_busy'], count=10000) == 1, 'lvh_busy is 1 while finger is down on Home')
    m.point('move', 160, 180); m.tick(2); m.point('up', 160, 180); m.tick(2)
    expect(m.call(PSYMS['lvh_busy'], count=10000) == 1, 'lvh_busy stays 1 while Home coasts')
    m.calls.clear(); m.call(PSYMS['hc_on_start'], a0=0, count=100000)
    expect(('loadLocalClassList', O['CLASS_ALBUMS']) not in m.calls and ('timer_add', PSYMS['hc_on_start']) in [c[:2] for c in m.calls],
           f'hc_on_start defers while lvh_busy() is true ({m.calls[:4]})')
    m.calls.clear(); m.call(PSYMS['dm_tick'], a0=0, count=100000)
    expect(('timer_add', PSYMS['dm_tick']) in [c[:2] for c in m.calls] and not any(c[0] == 'toolsQueryDbTable' for c in m.calls),
           f'dm_tick defers while lvh_busy() is true ({m.calls[:4]})')
    m.settle()
    expect(m.call(PSYMS['lvh_busy'], count=10000) == 0, 'lvh_busy returns to 0 once coast settles')


def bar_tests(ctx):
    """The mini player on LVGL Home."""
    expect = ctx.expect
    m = shown(); still = m.frame()
    m.tap_at(226, BAR_Y); m.modules(); expect([d[0] for d in m.did] == ['playpause_quick_click'] and m.frame() != still, f'its button pauses ({m.did})')
    m.did.clear(); m.tap_at(277, BAR_Y); expect([d[0] for d in m.did] == ['next_quick_click'] and not m.up(), f'the next one skips ({m.did})')
    for x0, x1, want in ((200, 60, ['next_quick_click']), (80, 190, ['prev_quick_click']), (120, 150, [])):
        m = shown(); still = m.frame(); m.contact(line(x0, x1, 6), [BAR_Y] * 7); m.tick(120); m.settle()
        expect([d[0] for d in m.did] == want and not m.up() and m.frame() == still, f'a swipe {x0} to {x1}: {want}, and the name is back in its place ({m.did})')
    # During a mini player swipe, the cover art stays anchored while only the title/artist text slides
    m = shown(); art_x, art_y = O['MB_X'] + O['MB_ART_X'] + 12, O['MB_Y'] + O['MB_ART_Y'] + 12
    art0 = m.px(art_x, art_y)
    m.point('down', 190, BAR_Y); m.tick(2); m.point('move', 140, BAR_Y); m.tick(2)
    expect(m.px(art_x, art_y) == art0, f'mini player swipe keeps cover art stationary ({m.px(art_x, art_y):x} vs {art0:x})')
    m.point('up', 140, BAR_Y); m.settle()
    for name, go in (('a tap', lambda m: m.tap_at(100, BAR_Y)), ('a pull up', lambda m: m.contact([120] * 7, line(BAR_Y, 360, 6)))):
        m = shown(); still = m.frame(); go(m); m.settle(); up = m.up()
        m.tick(100); m.tap_at(160, 20); m.settle(); expect(up and not m.up() and not m.did and m.frame() == still, f'{name} opens Now Playing, its grabber brings Home back')
    black = O['NP_BAR_STOCK'] & 0xffffff
    for us in (16000, 60000):   # (slow frames: the last one but one is far from closed)
        m = shown(); m.tap_at(100, BAR_Y); m.settle(); m.tick(100); up = m.bar_styles()[-1:]; m.point('down', 160, 20); m.point('up', 160, 20)
        for _ in range(60): m.tick(us=us)
        expect(up and up[0] & 0xffffff != black and not m.up() and m.bar_styles()[-1] & 0xffffff == black, f'closed, the status bar is black again ({[hex(c) for c in m.bar_styles()[-3:]]})')
    m = shown(); m.contact([120] * 7, line(300, 260, 6)); m.settle(); expect(not m.up(), 'a drag on the list does not')
    m = shown(); still = m.frame(); m.install_libcstl(); m.tap_at(100, BAR_Y); m.settle(); m.tick(60); m.tap_at(288, 420); m.settle(); up = m.call(PSYMS['lyq_up'], count=1000)
    m.tick(60); m.tap_at(160, 12); m.settle(); np = m.up(); m.tick(60); m.tap_at(160, 20); m.settle(); expect(up and np and not m.up() and m.frame() == still, 'the Queue over that, and all the way back')
    # another track
    m = shown(); still = m.frame(); m.reports(1); m.modules(); expect(m.frame() != still, 'another track: its name')
    # long title marquee-scrolls while playing (up to 2 rounds, then rests) and stays still when paused
    m = shown(); still = m.frame(); m.tick(240, us=16667)
    expect(m.frame() == still, 'short mini bar title stays still')
    long_rec = m.record(album='D03', artist='Artist Name', path='/mnt/mmc/m/3/1.flac', title='A Very Long Song Title That Overflows The Mini Bar')
    m.songs = [long_rec]; m.play([long_rec], 0); m.reports(0); m.status = 3; m.modules()
    bar_strip = lambda mm: mm.frame()[O['MB_Y'] * W * 4 : (O['MB_Y'] + O['MB_H']) * W * 4]
    paused = bar_strip(m)
    m.tick(240, us=16667); expect(bar_strip(m) == paused, 'paused long mini bar title does not roll')
    m.reports(0); m.modules()
    first = bar_strip(m)
    m.tick(90, us=16667); expect(bar_strip(m) == first, 'long mini bar title rests before rolling')
    m.tick(120, us=16667); expect(bar_strip(m) != first, 'long mini bar title rolls smoothly while playing')
    for _ in range(40): m.tick(50, us=60000)   # finish 2 rounds (~30 s) and settle back at off=0
    done = bar_strip(m)
    m.tick(240, us=16667); expect(bar_strip(m) == done, 'long mini bar title stops rolling after 2 rounds')


def hold_tests(ctx):
    """The long press on LVGL Home: the sheet, and a pin that goes with the finger."""
    expect = ctx.expect
    def held(at=PIN_B, **kw):
        m = shown(**kw); m.point('down', *at); m.tick(45); return m
    m = shown(); m.contact([155, 175, 155], [60] * 3, lift=False); m.tick(45)
    expect(not menu(m), 'a horizontal drag over a pin cancels its long press')
    m.point('up', *PIN_B); m.settle()
    m = held(); m.settle(); top = H - 8 - (14 + 56 + len(menu(m)) * 44 + 6)
    expect(menu(m)[:3] == ['Play', 'Shuffle', 'Unpin Album'] and abs(cover_box(m, 1)[1] - (top + 26)) <= 4, f'a pin shows its rounded thumbnail in the sheet header ({menu(m)}, {cover_box(m, 1)}, top={top})')
    m.point('up', *PIN_B); m.settle(); expect(menu(m), 'which stays when the finger leaves')
    pick(m, 'Unpin Album'); m.settle(); m.modules(); expect(m.order() == ['A00', 'C02', 'D03'] and b'B01' not in m.fs[L.PINS], f'Unpin Album ({m.order()})')
    m = shown(pins=3); m.point('down', 253, 60); m.tick(45); m.point('up', 253, 60); m.settle()
    pick(m, 'Unpin Album'); m.settle(); m.modules(); expect(m.order() == ['A00', 'B01'] and not m.moving(), f'unpinning the last pin drops its lifted cover cleanly ({m.order()})')
    m = held(); m.point('up', *PIN_B); m.settle(); pick(m, 'Play'); m.settle(); expect(m.played and len(m.played[0]) == 12 and m.up(), 'Play: its tracks, in Now Playing')
    m = held(); m.point('up', *PIN_B); m.settle(); pick(m, 'Play Next'); m.settle(); expect(len(m.up_calls) == 1 and not m.up(), f'Play Next queues them ({len(m.up_calls)})')
    m = shown(); still = m.frame(); m.point('down', *PIN_B); m.tick(45); m.point('up', *PIN_B); m.settle(); m.tap_at(150, 100); m.settle(); expect(m.frame() == still, 'a tap beside the sheet puts the cover back')
    # reorder
    m = held(); before = m.fs[L.PINS]
    for i in range(1, 9): m.point('move', 155 + 12 * i, 60 + 9 * i); m.tick()
    m.tick(20); expect(not menu(m) and m.px(155, 60) == colour(2) and m.px(57, 190) == colour(3), 'the sheet is gone, the others close up')
    expect(m.fs[L.PINS] == before, 'nothing is written meanwhile')
    m.point('up', 251, 132); m.settle(); m.modules(); expect(m.order() == ['A00', 'C02', 'B01', 'D03'], f'the release orders them ({m.order()})')
    text = m.fs[L.PINS]; at = [text.index(n.encode()) for n in m.order()]; expect(at == sorted(at), 'and the file has it')
    m = held(); m.point('move', 155, 300); m.tick(10); m.point('up', 155, 300); m.settle(); expect(m.order() == ['A00', 'B01', 'C02', 'D03'], 'let go below the pins it goes back')
    # Regression S1: dragging a row-2 pin into an off-screen row-1 slot makes lift_down() call drop() (hom.held = 0);
    # hand_release must snapshot `from` before lift_down() so pn_commit never gets a negative index
    m = shown(pins=4); m.drag(360, 230, 8, hold=8); m.settle(); m.tick(40)
    off = m.call(PSYMS['lve_off'], count=10000)
    expect(106 <= off <= 135, f'Home scrolled so row 1 is off-screen while row 2 is visible (off={off})')
    box_buf = m.alloc(12)
    def cell_box(idx):
        ok = m.call(PSYMS['lve_cell_box'], a0=idx, a1=box_buf, a2=box_buf + 4, a3=box_buf + 8, count=10000)
        return (m.word(box_buf), m.word(box_buf + 4), m.word(box_buf + 8)) if ok else None
    b3 = cell_box(3)
    expect(b3 is not None, f'pin 3 visible after scroll (off={off}, b3={b3})')
    bx, by = b3[0], b3[1]
    m.point('down', bx + 38, by + 38); m.tick(45)
    expect(menu(m)[:3] == ['Play', 'Shuffle', 'Unpin Album'], f'long press lifts row-2 pin ({menu(m)[:3]})')
    for x_, y_ in ((120, 40), (200, 20), (250, 5)): m.point('move', x_, y_); m.tick(5)
    m.tick(60)   # let pins_step ease hom.py[3] up into row-1 slot (slot_y=6 -> 6 - off + 90 <= 0, so place(3) == 0)
    b3_drag = cell_box(3)
    expect(b3_drag is None, f'dragged pin target slot is scrolled off-screen before release (off={off}, b3={b3}, drag={b3_drag})')
    m.point('up', 250, 5); m.settle(); m.modules()
    expect(m.order() == ['A00', 'B01', 'D03', 'C02'],
           f'off-screen pin drop moves cleanly without OOB write ({m.order()})')
    m = held((150, 291)); expect(not menu(m), 'a menu row has no sheet')


def life_tests(ctx):
    """LVGL Home under other pages, and after them."""
    expect = ctx.expect
    OVER = L.LVS.OVER
    def above(m):
        m.windows['m1plus_lvgl'] = OVER; ret = m.call(PSYMS['lvradio_open'], count=BIG); m.top_main = OVER; m.tick(40); return ret
    def leave(m):
        fn, cx = m.bound[(OVER, O['EVT_DESTROY'])]; m.call(fn, a0=cx, a1=0, count=BIG); m.top_main = WIN
    m = shown(); m.contact([150] * 5, line(330, 290, 4)); m.settle(); m.tick(80); still = m.frame()
    expect(above(m) == 0 and m.frame() != still, 'an LVGL page opens over it'); leave(m); m.tick(40); m.settle(); m.tick(80)
    expect(m.frame() == still, 'and Home stands where it was')
    m.top_main = 0x20001000; m.tick(3); expect(above(m) == 0, 'with a page drawn by widgets between them too'); leave(m); m.tick(3); m.top_main = WIN; m.tick(40); m.settle(); m.tick(80); expect(m.frame() == still, 'the same')
    m = shown(); above(m); m.handlers[PSYMS['lvu_open']] = 'refused'; m.u.ctl_flush_tb(); leave(m); seen = []
    for _ in range(40): m.tick(); seen += m.calls
    expect(not m.on() and any(c[0] == 'navigator_back' for c in seen), f'no memory on the way back: falls back to Shanling Home ({seen})')

    m = shown(files={'/mnt/data/m1plus/appearance-background': b'1\n'}); black = m.px(3, 300); m.u.mem_map(WIN, 0x1000); m.top_main = 0x20001000; m.tick(2); m.call(PSYMS['pal_accent_set'], a0=4, count=BIG); m.tick(3); m.top_main = WIN; m.tick(5); m.settle()
    want = struct.unpack('<I', bytes((*pod.palette.map_colour((0, 0, 0, 255), 'tinted', 'teal')[:3], 255)))[0]
    expect(black == 0xff000000 != want == m.px(3, 300) and m.on() and m.order()[0] == 'A00', f'another accent in Settings: Home is drawn again in it ({m.px(3, 300):x}, {want:x})')
    m.top_main = 0x20001000; m.tick(2); m.call(PSYMS['pal_bg_set'], a0=2, count=BIG); m.top_main = WIN; m.tick(4)
    expect(m.on() and m.px(3, 300) == 0xfffdfcf7, f'and in Light + Tinted once Light is chosen ({m.px(3, 300):x})')
    m.settle(); m.call(PSYMS['pal_bg_set'], a0=0, count=BIG); m.tick(4); expect(m.on() and m.px(3, 300) == want, f'switching back to Black keeps Tinted Teal ({m.px(3, 300):x})')
    m.settle(); m.call(PSYMS['pal_tint_toggle'], count=BIG); m.tick(4); expect(m.on() and m.px(3, 300) == 0xff000000, f'toggling Tinted off returns to pure black ({m.px(3, 300):x})')
    # Lock screen on top (LOCK_PAGEFLAG == 1) keeps the underlying LVGL status bar intact so unlock has no black flash; other windows still reset it
    m = shown(files={BACK: b'2\n'}); m.watch[PSYMS['m1_bar_black']] = 'm1_bar_black'
    lock_flag = pod.DATA['LOCK_PAGEFLAG'][0]
    m.setword(lock_flag, 1); m.top_main = 0x20001000; m.calls.clear(); m.tick(2)
    expect(not any(c[0] == 'm1_bar_black' for c in m.calls), 'lock screen on top preserves status bar colour')
    m.setword(lock_flag, 0); m.calls.clear(); m.tick(2)
    expect(any(c[0] == 'm1_bar_black' for c in m.calls), 'non-lock window on top resets status bar as before')
    # Light + Tinted LVGL -> LVGL push & pop (e.g. Settings > General -> Software Update): status bar is tinted
    # synchronously inside lvh_open and lvh_wake so neither open nor the 200 ms slide-back flashes white
    m = shown(files={BACK: b'2\n', '/mnt/data/m1plus/appearance-accent': b'1\n', '/mnt/data/m1plus/appearance-tinted': b'1\n'})
    m.watch[PSYMS['m1_bar_tint']] = 'm1_bar_tint'
    m.watch[PSYMS['m1_bar_black']] = 'm1_bar_black'
    m.windows['m1plus_lvgl'] = OVER
    m.calls.clear()
    ret = m.call(PSYMS['lvupdate_open'], count=BIG)
    bar_ops = [c[0] for c in m.calls if c[0] in ('m1_bar_tint', 'm1_bar_black')]
    expect(ret == 0 and bar_ops and bar_ops[-1] == 'm1_bar_tint',
           f'Light + Tinted LVGL open applies tinted status bar before first paint ({bar_ops})')
    m.top_main = OVER; m.tick(40)
    m.calls.clear()
    leave(m)
    bar_ops = [c[0] for c in m.calls if c[0] in ('m1_bar_tint', 'm1_bar_black')]
    expect(bar_ops and bar_ops[-1] == 'm1_bar_tint',
           f'Light + Tinted LVGL back restores parent tinted status bar synchronously during slide-back ({bar_ops})')
    m.calls.clear(); m.tick(4)
    expect(not any(c[0] == 'm1_bar_black' for c in m.calls),
           f'status bar stays tinted throughout slide-back ticks ({m.calls})')


SECTIONS = [open_tests, tap_tests, coast_tests, bar_tests, hold_tests, life_tests]
