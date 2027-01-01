"""Home drawn by LVGL (patch/lvhome.c, patch/lvgl/lvhom.c) over the widgets of its window, the real modules under it (docs/modules/lvgl.md)."""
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
    # Overlong Home progress pill text truncates only the label, keeps the trailing count, and never paints into the stop button gap
    m = shown(pins=0, mix=False, recent=0, bar=False)
    pill_in = m.cstr('Very long progress label that exceeds the pill width 4000/4000')
    wait_in = m.cstr('Very long waiting progress message without any count...')
    cur_pill = [pill_in]
    drawn_pills = []
    hc_at, pt_at = PSYMS['homecover_home'], PSYMS['lvu_put_text']
    base_hook = m._hook
    m.handlers[hc_at] = 'pill_test'
    m.watch[pt_at] = 'put_text_spy'
    def _pill_hook(u, address, size, user):
        if address == hc_at:
            a = u.reg_read(UC_MIPS_REG_A0)
            m.setword(a + 480, cur_pill[0]); m.setword(a + 484, O['HC_BW'] // 2)
            u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA)); return
        if address == pt_at:
            a1 = u.reg_read(UC_MIPS_REG_A1); a2 = u.reg_read(UC_MIPS_REG_A2); a3 = u.reg_read(UC_MIPS_REG_A3)
            if a2 == O['HC_X'] + O['HC_TX'] and a3 == O['HC_Y'] + O['HC_TY']:
                drawn_pills.append(undo(m.read_cstr(a1)))
            return
        return base_hook(u, address, size, user)
    m._hook = _pill_hook
    m.call(PSYMS['lvhome_changed'], count=BIG); m.settle()
    expect(drawn_pills and drawn_pills[-1].endswith('\u2026 4000/4000') and len(drawn_pills[-1]) < len('Very long progress label that exceeds the pill width 4000/4000'),
           f'overlong counted Home pill keeps trailing count intact ({drawn_pills[-1:]})')
    # No text pixels bleed past HC_X + HC_TX + HC_BW (260) into the gap before the stop disc (x=274)
    pill_bg = m.px(O['HC_X'] + O['HC_TX'] + O['HC_BW'] + 4, O['HC_Y'] + 2)
    bleed = sum(1 for y in range(O['HC_Y'] + O['HC_TY'], O['HC_Y'] + O['HC_TY'] + O['HC_TH'])
                for x in range(O['HC_X'] + O['HC_TX'] + O['HC_BW'] + 2, O['HC_X'] + O['HC_XX'] + 6)
                if m.px(x, y) != pill_bg)
    expect(bleed == 0, f'overlong Home pill text does not bleed toward stop button ({bleed} px)')
    drawn_pills.clear(); cur_pill[0] = wait_in
    m.call(PSYMS['lvhome_changed'], count=BIG); m.settle()
    expect(drawn_pills and drawn_pills[-1].endswith('\u2026'),
           f'overlong waiting Home pill truncates with ellipsis ({drawn_pills[-1:]})')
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
    # scrolled past the header's cover, the page fades as ever over the pin, which has its picture all along (Dark & Light)
    for label, extra in (('Dark', {}), ('Light', {BACK: b'2\n'})):
        ms = shown(files=extra); sb = cover_box(ms, 1)
        ms.tap_at(*PIN_B); ms.settle()
        for _ in range(3): ms.drag(380, 120, 10, hold=8); ms.settle()
        off = ms.call(PSYMS['lvd_off'], count=1000)
        ms.point('down', 30, 25); ms.tick(3); ms.point('up', 30, 25); ms.tick(2)
        shown_now = ms.call(PSYMS['lvd_shown'], count=1000)
        moving_now, near = ms.moving(), []
        while ms.moving():
            ms.tick(us=16667); c = ms.px(sb[0] + 8, sb[1] + 8)
            near.append(sum(abs((c >> k & 255) - (colour(1) >> k & 255)) for k in (0, 8, 16)))
        ms.settle(); ms.tick(40)
        expect(off >= O['AH_ART'] and shown_now > 0 and moving_now and near[-1] == 0 and all(a >= b for a, b in zip(near, near[1:])) and cover_box(ms, 1) == sb,
               f'{label} pinned album scrolled past its cover closes without a cover in flight ({off}, {shown_now}, {near}, {cover_box(ms, 1)})')
        # scrolling back to the top restores the reverse cover morph
        ms.tap_at(*PIN_B); ms.settle()
        for _ in range(3): ms.drag(380, 120, 10, hold=8); ms.settle()
        for _ in range(3): ms.drag(120, 380, 10, hold=8); ms.settle()
        ms.point('down', 30, 25); ms.tick(3); ms.point('up', 30, 25); ms.tick(3, us=16667)
        still_morph = ms.call(PSYMS['lvd_shown'], count=1000)
        ms.settle()
        expect(still_morph > 0 and cover_box(ms, 1) == sb,
               f'{label} pinned album scrolled back to top still reverse-morphs ({still_morph}, {cover_box(ms, 1)})')
    m.modules(); expect(cover_box(m, 1) == box and m.on(), 'the modules run on under it')
    for i in (2, 0, 2):
        x, y = cover_box(m, i)[:2]; seen = m.tap_at(x + 40, y + 40); m.settle(); expect('navigator_to_with_context' not in [c[0] for c in seen] and m.px(160, 150) == colour(i), f'then another album, {i}'); m.back(); m.tick(40)
    # Recently Played, Daily Mix
    m = shown(files={DMT.MIX: b''}, mix=False)
    for _ in range(2): m.drag(330, 90, 12, hold=10); m.settle(); m.tick(80)
    box = cover_box(m, 6); expect(box and box[2] - box[0] > 130, f'Recently Played is under the menu ({box})')
    m.tap_at(box[0] + 40, box[1] + 60); m.settle(); expect(m.px(160, 150) == colour(6), 'its tap opens the album'); m.back(); expect(cover_box(m, 6) == box, 'and Back returns to it')
    m.tap_at(box[0] + 40, box[1] + 60); m.settle()
    for _ in range(3): m.drag(380, 120, 10, hold=8); m.settle()
    m.point('down', 30, 25); m.tick(3); m.point('up', 30, 25); m.tick(2)
    expect(0 < m.call(PSYMS['lvd_shown'], count=1000) < 256 and m.moving(), 'a scrolled Recently Played album closes at the usual pace')
    m.settle(); m.tick(40); expect(cover_box(m, 6) == box, 'and its cover is in its place')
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
    # Playback card writers (recent_note, qhist, scrobble, listens) defer fsync while Home is busy, then flush once settled
    mb = shown(idle=True, pins=8, files={'/mnt/data/m1plus/scrobbling': b'1\n'})
    mb.handlers.pop(PSYMS['recent_note'], None)
    mb.wall = 1800000000
    tr = mb.record(album='BusyAlbum', artist='BusyArtist', path='/mnt/mmc/Music/busy.flac', title='BusyTrack', name='busy.flac')
    mb.setword(tr + O['REC_TRACK'], 1)
    mb.play([tr], 0); mb.status = 2; mb.pt = (0, 100, 1)
    # Advance to 49 s while at rest so crossing 50 % + pause happens during a single short gesture (< 5 s defer cap)
    mb.call(PSYMS['scrobble_note'], a0=tr, count=4000000)
    for sec in range(1, 50):
        mb.us += 1000000; mb.wall += 1; mb.pt = (sec, 100, 1)
        mb.call(PSYMS['scrobble_note'], a0=tr, count=4000000)
    # Start a flick so Home is coasting (lvh_busy() == 1)
    mb.point('down', 160, 300); mb.tick(2); mb.point('move', 160, 180); mb.tick(2); mb.point('up', 160, 180); mb.tick(2)
    expect(mb.call(PSYMS['lvh_busy'], count=10000) == 1, 'Home is coasting before deferred playback notes')
    busy_fsyncs = []
    mb.us += 1000000; mb.wall += 1; mb.pt = (50, 100, 1)
    mb.call(PSYMS['recent_note'], a0=tr, count=4000000)
    busy_fsyncs += [c for c in mb.calls if c[0] == 'fsync']
    mb.status = 3; mb.us += 1000000; mb.wall += 1
    mb.call(PSYMS['recent_note'], a0=tr, count=4000000)
    busy_fsyncs += [c for c in mb.calls if c[0] == 'fsync']
    expect(not busy_fsyncs and '/mnt/mmc/.scrobbler.log' not in mb.fs and b'BusyAlbum' not in mb.fs.get('/mnt/mmc/.m1plus/recently-played', b''),
           f'recent/qhist/scrobble/listens defer fsync while Home is coasting ({busy_fsyncs})')
    mb.settle()
    expect(mb.call(PSYMS['lvh_busy'], count=10000) == 0, 'Home settles before flushing deferred playback notes')
    mb.us += 1000000; mb.wall += 1; mb.call(PSYMS['recent_note'], a0=tr, count=4000000)
    expect(b'BusyAlbum' in mb.fs.get('/mnt/mmc/.m1plus/recently-played', b'')
           and '/mnt/mmc/.m1plus/queue-history' in mb.fs
           and '/mnt/mmc/.scrobbler.log' in mb.fs
           and any(k.startswith('/mnt/mmc/.m1plus/listens/') for k in mb.fs),
           f'all deferred playback records flush cleanly to the card once Home settles ({sorted(mb.fs)})')
    # Card swap during deferred recent_note must never overwrite the new card's recently-played list
    mb2 = shown(idle=True, pins=8)
    mb2.handlers.pop(PSYMS['recent_note'], None)
    mb2.wall = 1800000000
    tr_old = mb2.record(album='OldCardAlbum', artist='OldArt', path='/mnt/mmc/Music/old.flac', title='OldT', name='old.flac')
    mb2.play([tr_old], 0); mb2.status = 2; mb2.pt = (0, 100, 1)
    mb2.point('down', 160, 300); mb2.tick(2); mb2.point('move', 160, 180); mb2.tick(2); mb2.point('up', 160, 180); mb2.tick(2)
    mb2.call(PSYMS['recent_note'], a0=tr_old, count=4000000)
    other_card = RP.dump([(RP.identity('OtherCardAlbum'), album_key('OtherArt', 'OtherCardAlbum'), 1, 'OtherCardAlbum', 'OtherArt', '/mnt/mmc/other.flac')])
    mb2.fs['/mnt/mmc/.m1plus/recently-played'] = other_card
    mb2.settle()
    mb2.us += 1000000; mb2.wall += 1; mb2.call(PSYMS['recent_note'], a0=0, count=4000000)
    expect(mb2.fs['/mnt/mmc/.m1plus/recently-played'] == other_card,
           'swapping cards while a recent_note write is deferred never clobbers the new card')
    # recent_rekey() during a deferred write + card swap must also check card identity before saving
    mb2b = shown(idle=True, pins=8)
    mb2b.handlers.pop(PSYMS['recent_note'], None)
    mb2b.wall = 1800000000
    tr_rk = mb2b.record(album='OldRekeyAlbum', artist='OldArt', path='/mnt/mmc/Music/oldrk.flac', title='OldT', name='oldrk.flac')
    mb2b.play([tr_rk], 0); mb2b.status = 2; mb2b.pt = (0, 100, 1)
    mb2b.point('down', 160, 300); mb2b.tick(2); mb2b.point('move', 160, 180); mb2b.tick(2); mb2b.point('up', 160, 180); mb2b.tick(2)
    mb2b.call(PSYMS['recent_note'], a0=tr_rk, count=4000000)
    mb2b.fs['/mnt/mmc/.m1plus/recently-played'] = other_card
    deq = mb2b.new_deque([mb2b.record(album='OtherCardAlbum', artist='OtherArt', path='/mnt/mmc/other.flac', rid=1)])
    mb2b.call(PSYMS['recent_rekey'], a0=deq, a1=0, count=4000000)
    expect(b'OldRekeyAlbum' not in mb2b.fs['/mnt/mmc/.m1plus/recently-played'] and b'OtherCardAlbum' in mb2b.fs['/mnt/mmc/.m1plus/recently-played'],
           'recent_rekey after a card swap during deferred recent_note preserves the new card')
    # Crossing threshold while UI is busy then stopping/clearing queue (scrobble_note(NULL)) still flushes all 3 logs once idle
    mb2c = shown(idle=True, pins=8, files={'/mnt/data/m1plus/scrobbling': b'1\n'})
    mb2c.handlers.pop(PSYMS['recent_note'], None)
    mb2c.wall = 1800000000
    tr_null = mb2c.record(album='StopAlbum', artist='StopArt', path='/mnt/mmc/Music/stop.flac', title='StopTrack', name='stop.flac')
    mb2c.setword(tr_null + O['REC_TRACK'], 1)
    mb2c.play([tr_null], 0); mb2c.status = 2; mb2c.pt = (0, 100, 1)
    mb2c.call(PSYMS['scrobble_note'], a0=tr_null, count=4000000)
    for sec in range(1, 50):
        mb2c.us += 1000000; mb2c.wall += 1; mb2c.pt = (sec, 100, 1)
        mb2c.call(PSYMS['scrobble_note'], a0=tr_null, count=4000000)
    mb2c.fs.pop('/mnt/mmc/.m1plus/queue-history', None)
    mb2c.point('down', 160, 300); mb2c.tick(2); mb2c.point('move', 160, 180); mb2c.tick(2); mb2c.point('up', 160, 180); mb2c.tick(2)
    mb2c.us += 1000000; mb2c.wall += 1; mb2c.pt = (50, 100, 1)
    mb2c.call(PSYMS['scrobble_note'], a0=tr_null, count=4000000)
    mb2c.status = 1; mb2c.us += 1000000; mb2c.wall += 1
    mb2c.call(PSYMS['scrobble_note'], a0=0, count=4000000)
    expect('/mnt/mmc/.scrobbler.log' not in mb2c.fs, 'threshold crossed + stopped while busy defers scrobble until idle')
    mb2c.settle()
    mb2c.us += 1000000; mb2c.wall += 1; mb2c.call(PSYMS['scrobble_note'], a0=0, count=4000000)
    expect('/mnt/mmc/.scrobbler.log' in mb2c.fs and any(k.startswith('/mnt/mmc/.m1plus/listens/') for k in mb2c.fs),
           f'scrobble_note(NULL) flushes deferred scrobble and listen records once UI settles ({sorted(mb2c.fs)})')
    # Skipping two 3 s tracks back-to-back within one 5 s busy window defers fsync and preserves both in Queue History
    mb3 = shown(idle=True, pins=8)
    mb3.handlers.pop(PSYMS['recent_note'], None)
    mb3.wall = 1800000000
    t1 = mb3.record(album='SkipA', artist='Art', path='/mnt/mmc/Music/s1.flac', title='Skip1', name='s1.flac')
    t2 = mb3.record(album='SkipB', artist='Art', path='/mnt/mmc/Music/s2.flac', title='Skip2', name='s2.flac')
    t3 = mb3.record(album='SkipC', artist='Art', path='/mnt/mmc/Music/s3.flac', title='Skip3', name='s3.flac')
    mb3.play([t1, t2, t3], 0); mb3.status = 2
    # Reach 2 s of t1 at rest so crossing 3 s on t1 + full 3 s on t2 both fit inside the 5 s deferral cap
    mb3.pt = (0, 100, 1); mb3.call(PSYMS['scrobble_note'], a0=t1, count=4000000)
    for s in (1, 2):
        mb3.pt = (s, 100, 1); mb3.us += 1000000; mb3.wall += 1
        mb3.call(PSYMS['scrobble_note'], a0=t1, count=4000000)
    mb3.point('down', 160, 300); mb3.tick(2); mb3.point('move', 160, 180); mb3.tick(2); mb3.point('up', 160, 180); mb3.tick(2)
    qh_fsyncs = []
    mb3.pt = (3, 100, 1); mb3.us += 1000000; mb3.wall += 1
    mb3.call(PSYMS['scrobble_note'], a0=t1, count=4000000)
    qh_fsyncs += [c for c in mb3.calls if c[0] == 'fsync']
    mb3.pt = (0, 100, 1); mb3.us += 600000; mb3.wall += 1
    mb3.call(PSYMS['scrobble_note'], a0=t2, count=4000000)
    qh_fsyncs += [c for c in mb3.calls if c[0] == 'fsync']
    for s in (1, 2, 3):
        mb3.pt = (s, 100, 1); mb3.us += 1000000; mb3.wall += 1
        mb3.call(PSYMS['scrobble_note'], a0=t2, count=4000000)
        qh_fsyncs += [c for c in mb3.calls if c[0] == 'fsync']
    mb3.pt = (0, 100, 1); mb3.us += 200000; mb3.wall += 1
    mb3.call(PSYMS['scrobble_note'], a0=t3, count=4000000)
    qh_fsyncs += [c for c in mb3.calls if c[0] == 'fsync']
    expect(not qh_fsyncs and '/mnt/mmc/.m1plus/queue-history' not in mb3.fs,
           f'consecutive 3 s skips defer Queue History fsync while coasting ({qh_fsyncs})')
    mb3.settle()
    mb3.us += 1000000; mb3.wall += 1; mb3.call(PSYMS['scrobble_note'], a0=t3, count=4000000)
    qh_text = mb3.fs.get('/mnt/mmc/.m1plus/queue-history', b'')
    expect(b'Skip1' in qh_text and b'Skip2' in qh_text,
           f'consecutive 3 s skips during active UI coast preserve both Queue History entries ({qh_text!r})')
    # Deferred qhd entries are dropped on card unmount/swap so old card plays never append to the new card
    mb4 = shown(idle=True, pins=8)
    mb4.handlers.pop(PSYMS['recent_note'], None)
    mb4.wall = 1800000000
    s1 = mb4.record(album='CardA', artist='Art', path='/mnt/mmc/Music/a.flac', title='FromCardA', name='a.flac')
    s2 = mb4.record(album='CardA2', artist='Art', path='/mnt/mmc/Music/b.flac', title='NextA', name='b.flac')
    mb4.play([s1, s2], 0); mb4.status = 2
    mb4.pt = (0, 100, 1); mb4.call(PSYMS['scrobble_note'], a0=s1, count=4000000)
    for s in (1, 2):
        mb4.pt = (s, 100, 1); mb4.us += 1000000; mb4.wall += 1
        mb4.call(PSYMS['scrobble_note'], a0=s1, count=4000000)
    mb4.point('down', 160, 300); mb4.tick(2); mb4.point('move', 160, 180); mb4.tick(2); mb4.point('up', 160, 180); mb4.tick(2)
    mb4.pt = (3, 100, 1); mb4.us += 1000000; mb4.wall += 1
    mb4.call(PSYMS['scrobble_note'], a0=s1, count=4000000)
    mb4.pt = (0, 100, 1); mb4.us += 600000; mb4.wall += 1
    mb4.call(PSYMS['scrobble_note'], a0=s2, count=4000000)
    mb4.card_mounted = False; mb4.us += 1000000; mb4.wall += 1
    mb4.call(PSYMS['scrobble_note'], a0=0, count=4000000)
    mb4.card_mounted = True; mb4.fs['/mnt/mmc/.m1plus/queue-history'] = b'M1H1\n'
    mb4.settle(); mb4.us += 1000000; mb4.wall += 1
    mb4.call(PSYMS['scrobble_note'], a0=0, count=4000000)
    expect(mb4.fs['/mnt/mmc/.m1plus/queue-history'] == b'M1H1\n',
           'unmounting/swapping cards drops deferred qhd entries instead of writing them to the new card')
    # Holding the screen past the 5 s deferral cap must force-flush pending records instead of restarting a new 5 s window
    mb5 = shown(idle=True, pins=8, files={'/mnt/data/m1plus/scrobbling': b'1\n'})
    mb5.handlers.pop(PSYMS['recent_note'], None)
    mb5.wall = 1800000000
    tr_cap = mb5.record(album='CapAlbum', artist='CapArt', path='/mnt/mmc/Music/cap.flac', title='CapTrack', name='cap.flac')
    mb5.setword(tr_cap + O['REC_TRACK'], 1)
    mb5.play([tr_cap], 0); mb5.status = 2; mb5.pt = (0, 100, 1)
    mb5.call(PSYMS['scrobble_note'], a0=tr_cap, count=4000000)
    for sec in range(1, 50):
        mb5.us += 1000000; mb5.wall += 1; mb5.pt = (sec, 100, 1)
        mb5.call(PSYMS['scrobble_note'], a0=tr_cap, count=4000000)
    mb5.point('down', 160, 300); mb5.tick(2)
    expect(mb5.call(PSYMS['lvh_busy'], count=10000) == 1, 'finger held down keeps lvh_busy active')
    mb5.pt = (50, 100, 1); mb5.us += 1000000; mb5.wall += 1
    mb5.call(PSYMS['scrobble_note'], a0=tr_cap, count=4000000)
    expect('/mnt/mmc/.scrobbler.log' not in mb5.fs, 'initially deferred while finger is held')
    for sec in range(51, 57):
        mb5.pt = (sec, 100, 1); mb5.us += 1000000; mb5.wall += 1
        mb5.call(PSYMS['scrobble_note'], a0=tr_cap, count=4000000)
    expect('/mnt/mmc/.scrobbler.log' in mb5.fs and any(k.startswith('/mnt/mmc/.m1plus/listens/') for k in mb5.fs),
           '5 s deferral cap force-flushes scrobble and listen even while finger remains held')
    mb5.point('up', 160, 300); mb5.settle()
    # After releasing and settling, a subsequent gesture gets a fresh deferral window
    tr_cap2 = mb5.record(album='CapAlbum2', artist='CapArt', path='/mnt/mmc/Music/cap2.flac', title='CapTrack2', name='cap2.flac')
    mb5.play([tr_cap2], 0); mb5.pt = (0, 100, 1); mb5.us += 1000000; mb5.wall += 1
    mb5.call(PSYMS['scrobble_note'], a0=tr_cap2, count=4000000)
    for sec in (1, 2):
        mb5.pt = (sec, 100, 1); mb5.us += 1000000; mb5.wall += 1
        mb5.call(PSYMS['scrobble_note'], a0=tr_cap2, count=4000000)
    mb5.point('down', 160, 300); mb5.tick(2)
    mb5.pt = (3, 100, 1); mb5.us += 1000000; mb5.wall += 1
    mb5.call(PSYMS['scrobble_note'], a0=tr_cap2, count=4000000)
    expect(not any(c[0] == 'fsync' for c in mb5.calls), 'subsequent gesture after settling still defers fsync')
    mb5.point('up', 160, 300); mb5.settle()
    # Seeking back to 0 on the same track after crossing threshold while busy parks the completed listen before restarting
    mb6 = shown(idle=True, pins=8, files={'/mnt/data/m1plus/scrobbling': b'1\n'})
    mb6.handlers.pop(PSYMS['recent_note'], None)
    mb6.wall = 1800000000
    tr_rep = mb6.record(album='RepAlbum', artist='RepArt', path='/mnt/mmc/Music/rep.flac', title='RepTrack', name='rep.flac')
    mb6.setword(tr_rep + O['REC_TRACK'], 1)
    mb6.play([tr_rep], 0); mb6.status = 2; mb6.pt = (0, 100, 1)
    mb6.call(PSYMS['scrobble_note'], a0=tr_rep, count=4000000)
    for sec in range(1, 50):
        mb6.us += 1000000; mb6.wall += 1; mb6.pt = (sec, 100, 1)
        mb6.call(PSYMS['scrobble_note'], a0=tr_rep, count=4000000)
    mb6.point('down', 160, 300); mb6.tick(2)
    mb6.pt = (50, 100, 1); mb6.us += 1000000; mb6.wall += 1
    mb6.call(PSYMS['scrobble_note'], a0=tr_rep, count=4000000)
    mb6.pt = (0, 100, 1); mb6.us += 1000000; mb6.wall += 1
    mb6.call(PSYMS['scrobble_note'], a0=tr_rep, count=4000000)
    mb6.point('up', 160, 300); mb6.settle()
    mb6.us += 1000000; mb6.wall += 1; mb6.call(PSYMS['scrobble_note'], a0=tr_rep, count=4000000)
    expect('/mnt/mmc/.scrobbler.log' in mb6.fs and any(k.startswith('/mnt/mmc/.m1plus/listens/') for k in mb6.fs),
           'restarting the same track from 0 while busy parks and flushes the deferred listen')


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
    m.watch[PSYMS['lvu_blur_2x']] = 'lvu_blur_2x'
    roll_areas = []; roll_blurs = 0
    for _ in range(120):
        m.tick(1, us=16667)
        roll_areas.extend(a for a in m.areas if a is not None)
        roll_blurs += sum(1 for c in m.calls if c[0] == 'lvu_blur_2x')
    expect(bar_strip(m) != first, 'long mini bar title rolls smoothly while playing')
    expect(roll_areas and all(a[2] <= 140 and a[1] >= O['MB_Y'] for a in roll_areas) and roll_blurs == 0,
           f'stationary mini bar marquee blits cached glass with narrow text dirty rects and zero blur ({roll_areas[:3]}, blurs={roll_blurs})')
    # Scrolling Home invalidates the cache and uses the 2x2 downsampled blur
    seen = m.contact([150] * 3, [291, 270, 240]); m.settle()
    expect(any(c[0] == 'lvu_blur_2x' for c in seen), 'scrolling Home runs 2x2 downsampled mini bar blur')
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
