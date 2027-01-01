"""LVGL Settings / Grouped Cards engine (patch/lvset.c, patch/lvgl/lvcard.c):
   Declarative Settings pages in LVGL, internal stack push/pop, Dark & Light grouped cards,
   animated switches, pickers, continuous sliders (Brightness, Volume, Max/Boot Vol, Balance,
   Crossfade), Wi-Fi Transfer Hero + QR code toggle, and clean bitmap/resource teardown."""
import os
from PIL import Image
from harness import *   # noqa: F401,F403
import pod, pod_pages as P

L = sibling('lvgl')
D = pod.DATA
BIG = 200000000
XX = os.path.join(WORK, 'rootfs', 'release', 'assets', 'default', 'raw', 'images', 'xx')
BG_FILE = '/mnt/data/m1plus/appearance-background'
LIGHTNESS = D['LIGHTNESS'][0]
G_VOLUME = D['G_VOLUME'][0]
MAX_VOLUME = D['MAX_VOLUME'][0]
BOOT_VOLUME = D['BOOT_VOLUME'][0]
BALANCE = D['BALANCE'][0]
HEADSET_OUTPUT = D['HEADSET_OUTPUT'][0]


class LVSET(L.LVN):
    def __init__(self, light=False, net=0):
        super().__init__(albums=2)
        self.net = net
        self.ip = b'192.168.1.42'
        self.ops = []
        self.bt_h = -1
        self.bt_way = 0
        self.handlers[PSYMS['stock_devicevolume_trampoline']] = 'stock_devicevolume'
        self.setword(LIGHTNESS, 50)
        self.setword(G_VOLUME, 35)
        self.setword(MAX_VOLUME, 80)
        self.setword(BOOT_VOLUME, 25)
        self.setword(BALANCE, 10)
        self.setword(HEADSET_OUTPUT, 0)
        if light:
            self.fs[BG_FILE] = b'2\n'
        for p in os.listdir(XX):
            if p.startswith(('ah_nav_', 'pod_c', 'pod_hero_')) and p.endswith('.png'):
                with Image.open(os.path.join(XX, p)) as im:
                    self.images.setdefault(p[:-4], (*im.size, im.convert('RGBA').tobytes()))

    def _hook(self, u, address, size, _):
        name = self.handlers.get(address, '')
        a0, a1, a2 = (u.reg_read(r) for r in (L.UC_MIPS_REG_A0, L.UC_MIPS_REG_A1, L.UC_MIPS_REG_A2))
        if name in ('stop_player', 'switch_wifitransport'):
            self.ops.append((name, a0) if name == 'switch_wifitransport' else (name,))
            u.reg_write(L.UC_MIPS_REG_V0, 0); u.reg_write(L.UC_MIPS_REG_PC, u.reg_read(L.UC_MIPS_REG_RA)); return
        if name == 'stock_devicevolume':
            self.ops.append(('stock_vol', a0))
            u.reg_write(L.UC_MIPS_REG_V0, 0); u.reg_write(L.UC_MIPS_REG_PC, u.reg_read(L.UC_MIPS_REG_RA)); return
        if name == 'btctl_transport_get_volume':
            u.reg_write(L.UC_MIPS_REG_V0, self.bt_h & 0xffffffff); u.reg_write(L.UC_MIPS_REG_PC, u.reg_read(L.UC_MIPS_REG_RA)); return
        if name == 'btctl_transport_set_volume':
            self.ops.append(('bt_set', a0))
            self.bt_h = a0
            u.reg_write(L.UC_MIPS_REG_V0, 0); u.reg_write(L.UC_MIPS_REG_PC, u.reg_read(L.UC_MIPS_REG_RA)); return
        if name == 'mclGetOutputWay':
            u.reg_write(L.UC_MIPS_REG_V0, self.bt_way); u.reg_write(L.UC_MIPS_REG_PC, u.reg_read(L.UC_MIPS_REG_RA)); return
        if name == 'airplayGetFlag':
            u.reg_write(L.UC_MIPS_REG_V0, 0); u.reg_write(L.UC_MIPS_REG_PC, u.reg_read(L.UC_MIPS_REG_RA)); return
        if name in ('image_manager', 'image_manager_unload_all', 'font_manager_shrink_cache'):
            u.reg_write(L.UC_MIPS_REG_V0, 1 if name == 'image_manager' else 0); u.reg_write(L.UC_MIPS_REG_PC, u.reg_read(L.UC_MIPS_REG_RA)); return
        if name in ('toolSetBackLight', 'set_devicevolume'):
            self.ops.append((name, a0))
        elif name == 'timer_add':
            self.ops.append(('timer_add', a0, a2))
        elif name == 'timer_remove':
            self.ops.append(('timer_remove', a0))
        elif name == 'widget_on':
            self.ops.append(('widget_on', a0, a1, a2))
        elif name == 'write_int_config':
            self.ops.append((name, a0, self.read_cstr(a1), self.read_cstr(a2)))
        elif name == 'window_open':
            wname = self.read_cstr(a0)
            self.ops.append(('window_open', wname))
            if getattr(self, 'auto_top', False) and wname in self.windows:
                self.window = self.top_main = self.windows[wname]
        super()._hook(u, address, size, _)

    def open_idx(self, idx):
        self.ops = []
        r = self.call(PSYMS['lvset_open'], a0=idx, count=BIG)
        self.settle()
        return r, list(self.ops)

    def open_rooted(self, idx):
        self.ops = []
        r = self.call(PSYMS['lvset_open_rooted'], a0=idx, count=BIG)
        self.settle()
        return r, list(self.ops)

    def active(self):
        return self.call(PSYMS['lvset_active_page'], count=BIG)


def _lvs_note_text(m, item_idx):
    buf = m.alloc(64)
    m.u.mem_write(buf, bytes(64))
    m.call(PSYMS['lvs_item'], a0=item_idx, a1=buf, count=2000000)
    ptr = m.word(buf + 4)
    return undo(m.read_cstr(ptr)) if ptr else ''


def nav_tests(ctx):
    """Settings root opens in LVGL, pushes subpages onto internal stack, pops via Back and edge swipe, renders Dark & Light."""
    expect = ctx.expect
    m = LVSET()
    r, ops = m.open_idx(P.SETTINGS_PAGE_INDEX)
    expect(r == 0 and ('window_open', 'm1plus_lvgl') in ops and m.active() == P.SETTINGS_PAGE_INDEX,
           f'Settings root opens in LVGL ({r}, {ops[:4]}, active={m.active()})')
    # Dark mode canvas is black (#000000); first card top (y=62) is unshaded surface (#1c1c1e = 0x1e1c1c RGBA) at resting off=52
    expect((m.px(2, 80) & 0xffffff) == 0, f'Dark mode canvas is black ({m.px(2, 80):#x})')
    expect((m.px(160, 62) & 0xffffff) == 0x1e1c1c,
           f'collapsed Settings first card top has no dark fade shadow ({m.px(160, 62):#x})')
    expect((m.px(160, 130) & 0xffffff) != 0, f'Dark mode draws grouped card surface ({m.px(160, 130):#x})')

    # Settings opens collapsed (lvc_off() == SG_TITLE_H == 52, small navbar title opaque)
    def nav_title_peak(mach):
        return max((mach.px(x, y) & 0xff) for y in range(12, 38) for x in range(60, 160))

    expect(m.call(PSYMS['lvc_off'], count=10000) == 52 and nav_title_peak(m) > 220,
           f'Settings opens collapsed (off={m.call(PSYMS["lvc_off"], count=10000)}, peak={nav_title_peak(m)})')

    # Top-right Now Playing button opens LVGL Now Playing over Settings without crashing, and drag-down returns cleanly
    tracks = [m.record(title='Moonlight', artist='Debussy', album='Suite', path='/mnt/mmc/m/1.flac', rid=1)]
    m.play(tracks, 0)
    m.status = 2
    m.pt = (15, 180, 1)
    before_np = m.frame()
    m.tap_at(290, 25); m.tick(24)
    expect(m.call(PSYMS['lvp_on'], count=100000) == 1 and m.frame() != before_np,
           'top-right Now Playing opens LVGL player over Settings cleanly')
    m.point('down', 160, 80); m.tick(2)
    for y in (160, 240, 320, 380):
        m.point('move', 160, y); m.tick(2)
    m.point('up', 160, 380); m.tick(24)
    expect(m.call(PSYMS['lvp_on'], count=100000) == 0, 'dragging Now Playing down returns cleanly to Settings')

    # Tap Home Screen row (collapsed y0=60: Wi-Fi=0, BT=1, NetSvc=2, Gap=16, Home Screen -> y = 60 + 3*52 + 16 + 26 = 258)
    m.tap_at(150, 258); m.settle()
    expect(m.active() == P.HOMESET_PAGE_INDEX, f'tapping Home Screen pushes onto internal stack ({m.active()})')
    # Whole-page interactive left-edge drag: partial drag reveals Settings root underneath and snaps back on cancel
    m.point('down', 6, 220); m.tick(1)
    for x in (30, 60, 80):
        m.point('move', x, 220); m.tick(1)
    m.calls = []
    ev = m.alloc(0x40); m.setword(ev + O['EVENT_PAINT_CANVAS'], 0x1234)
    m.call(PSYMS['lvh_on_paint'], a0=m.word(PSYMS['lvh'] + 4), a1=ev, count=100000)
    draws = [c for c in m.calls if c[0] == 'canvas_draw_image']
    expect(len(draws) == 2 and draws[0][1] != draws[1][1],
           f'interactive left-edge drag composites parent snapshot beneath whole page ({len(draws)} blits)')
    m.point('up', 80, 220); m.settle()
    expect(m.active() == P.HOMESET_PAGE_INDEX, f'short left-edge drag cancels back to subpage ({m.active()})')
    m.point('down', 6, 220); m.tick()
    for x in (40, 100, 170):
        m.point('move', x, 220); m.tick()
    m.point('abort', 170, 220); m.settle()
    expect(m.active() == P.HOMESET_PAGE_INDEX, 'losing a full edge drag cancels the pop')
    # Full left-edge drag pops back to Settings root without closing window
    m.calls = []
    m.point('down', 6, 220); m.tick(1)
    for x in (40, 100, 170):
        m.point('move', x, 220); m.tick(1)
    m.point('up', 170, 220); m.settle()
    expect(m.active() == P.SETTINGS_PAGE_INDEX and 'navigator_back' not in [c[0] for c in m.calls],
           f'full left-edge drag pops subpage to Settings root ({m.active()})')
    # Re-push and verify Back button pop
    m.tap_at(150, 258); m.settle()
    calls = m.tap_at(30, 25); m.settle()
    expect(m.active() == P.SETTINGS_PAGE_INDEX and 'navigator_back' not in [c[0] for c in calls],
           f'Back pops internal stack to Settings root ({m.active()}, {calls})')

    # Scroll down and tap navbar title to smoothly scroll back to top
    m.point('down', 160, 360); m.tick(1)
    for y in (280, 200, 120):
        m.point('move', 160, y); m.tick(1)
    m.point('up', 160, 120); m.settle()
    expect(m.call(PSYMS['lvc_off'], count=10000) > 100,
           f'Settings scrolls down ({m.call(PSYMS["lvc_off"], count=10000)})')
    m.tap_at(160, 25); m.settle()
    expect(m.call(PSYMS['lvc_off'], count=10000) == 0,
           f'tapping navbar title scrolls Settings back to top ({m.call(PSYMS["lvc_off"], count=10000)})')

    # Pulling down from collapsed state reveals the large "Settings" title (off=0, small title hidden, real glyphs drawn)
    m.point('down', 160, 140); m.tick(2)
    for y in (165, 195, 225, 250):
        m.point('move', 160, y); m.tick(2)
    m.point('up', 160, 250); m.settle()
    lit_title = sum(1 for y in range(56, 98) for x in range(12, 160) if (m.px(x, y) & 0xff) > 120)
    expect(m.call(PSYMS['lvc_off'], count=10000) == 0 and nav_title_peak(m) < 10 and lit_title > 150,
           f'pulling down reveals large title (off={m.call(PSYMS["lvc_off"], count=10000)}, peak={nav_title_peak(m)}, lit={lit_title})')
    # Back at root closes the LVGL window cleanly
    calls = m.tap_at(30, 25)
    expect('navigator_back' in [c[0] for c in calls], f'Back at depth 0 closes LVGL window ({calls})')
    m.destroy()
    expect(not m.bitmaps, f'destroy frees all bitmaps ({m.bitmaps})')

    # Light mode: grouped canvas is #F2F2F7 (RGBA word low bytes 0xf7f2f2), card surface is #FFFFFF, status bar matches #F2F2F7
    ml = LVSET(light=True)
    r, _ = ml.open_idx(P.SETTINGS_PAGE_INDEX)
    expect(r == 0 and (ml.px(2, 80) & 0xffffff) == 0xf7f2f2,
           f'Light mode uses iOS grouped canvas #F2F2F7 ({ml.px(2, 80):#x})')
    expect((ml.px(160, 130) & 0xffffff) == 0xffffff,
           f'Light mode uses crisp white #FFFFFF cards ({ml.px(160, 130):#x})')
    bars = [c[2] for c in ml.calls if c[0] == 'widget_set_style_int' and c[2] != 0]
    if bars:
        ch = [(bars[-1] >> s) & 255 for s in (0, 8, 16)]
        shown = pod.palette.map_colour((*ch, 255), 'light', 'neutral')[:3]
        expect(all(abs(a - b) <= 2 for a, b in zip(shown, (0xF2, 0xF2, 0xF7))),
               f'Light mode Settings status bar matches #F2F2F7 ({bars[-1]:#x} -> {shown})')
    ml.destroy()

    # Light + Tinted (Teal #0099B8): canvas is mix(#F2F2F7, #0099B8, 9%), cards mix(#FFFFFF, #0099B8, 3%)
    mt = LVSET(light=True)
    mt.fs['/mnt/data/m1plus/appearance-accent'] = b'4\n'
    mt.fs['/mnt/data/m1plus/appearance-tinted'] = b'1\n'
    r, _ = mt.open_idx(P.SETTINGS_PAGE_INDEX)
    canvas_px = mt.px(2, 80) & 0xffffff
    card_px = mt.px(160, 130) & 0xffffff
    expect(r == 0 and canvas_px != 0xf7f2f2 and card_px != 0xffffff and (canvas_px & 0xff) < (canvas_px >> 16 & 0xff),
           f'Light + Tinted Teal applies subtle pastel tint to canvas ({canvas_px:#x}) and cards ({card_px:#x})')
    mt.destroy()


def control_tests(ctx):
    """Switches, pickers, sliders (Brightness, Volume, Max Volume, Balance, Crossfade) and Wi-Fi Transfer QR work in LVGL."""
    expect = ctx.expect
    # 1. Switch toggle (Battery > Battery Percentage): iOS 26 elongated pill knob is crisp white when OFF (Dark & Light)
    m = LVSET()
    r, _ = m.open_idx(P.BATTERY_PAGE_INDEX)
    expect(r == 0 and m.active() == P.BATTERY_PAGE_INDEX, 'Battery page opens in LVGL')
    # Switch sits at x=242..295 (w=54), y=74..97 (h=24); OFF pill knob spans x=244..275 (kw=32), track exposed at x=285
    knob_d, trk_d = m.px(260, 86), m.px(285, 86)
    expect(knob_d == 0xffffffff and (trk_d & 0xffffff) == 0x3d3939,
           f'Dark OFF switch draws crisp white pill knob on #39393D track (knob={knob_d:#x}, trk={trk_d:#x})')
    before = m.frame()
    # Row 0 (Battery Percentage): collapsed y0=60 -> y = 60 + 26 = 86
    m.swipe(80, 230, 8, y=86); m.tick(14)
    expect(m.frame() == before and '/mnt/data/m1plus/battery-percentage' not in m.fs,
           'a horizontal swipe over the switch row leaves Battery Percentage off')
    m.tap_at(160, 86); m.tick(14)   # let 150ms switch animation finish
    expect(m.fs.get('/mnt/data/m1plus/battery-percentage') == b'1\n' and m.frame() != before,
           f'switch tap persists battery-percentage=1 and animates ({m.fs.get("/mnt/data/m1plus/battery-percentage")})')
    m.destroy()
    ml = LVSET()
    ml.fs['/mnt/data/m1plus/appearance-background'] = b'2\n'
    r, _ = ml.open_idx(P.BATTERY_PAGE_INDEX)
    knob_l, trk_l = ml.px(260, 86), ml.px(285, 86)
    expect(r == 0 and knob_l == 0xffffffff and (trk_l & 0xffffff) == 0xe0dddd,
           f'Light OFF switch draws crisp white pill knob on #DDDDE0 track (knob={knob_l:#x}, trk={trk_l:#x})')
    ml.destroy()

    # 2. Picker (Charge Limit -> 85%)
    m = LVSET()
    r, _ = m.open_idx(P.CHGLIMIT_PAGE_INDEX)
    expect(r == 0, 'Charge Limit picker opens in LVGL')
    # Compact navbar (large_title=0): top pad 10 -> row 0 (80%) y=60..112, row 1 (85%) y=112..164
    m.tap_at(160, 136); m.settle()
    expect(m.fs.get('/mnt/data/m1plus/battery-charge-limit') == b'1\n',
           f'picker tap writes charge limit 85% ({m.fs.get("/mnt/data/m1plus/battery-charge-limit")})')
    m.destroy()

    # 3. Brightness slider on Display page (collapsed large_title=1 -> slider y = 60..114, center 87)
    m = LVSET()
    r, _ = m.open_idx(P.DISPLAY_PAGE_INDEX)
    expect(r == 0, 'Display page opens in LVGL')
    m.ops = []
    m.point('down', 220, 87); m.tick(2)
    m.point('up', 220, 87); m.settle()
    expect(m.word(LIGHTNESS) > 65 and any(c[0] == 'toolSetBackLight' for c in m.ops)
           and any(c[0] == 'write_int_config' and c[2:] == ('SYSSET', 'LIGHTNESS') for c in m.ops),
           f'Brightness slider updates LIGHTNESS={m.word(LIGHTNESS)}, calls toolSetBackLight and saves ({m.ops[:6]})')
    m.destroy()

    # 4. Volume page slider + -/+ stepper buttons + Max Volume cap
    m = LVSET()
    r, _ = m.open_idx(P.VOLUME_PAGE_INDEX)
    expect(r == 0, 'Volume page opens in LVGL')
    # Top-right round buttons at y=105: '-' at x=230, '+' at x=280 (initial volume 35)
    for x, y in [(230, 105), (280, 300)]:
        m.ops = []
        m.point('down', 280, 105); m.tick(2)
        m.point('move', x, y); m.tick(2)
        m.point('up', x, y); m.settle()
        expect(m.word(G_VOLUME) == 35 and not any(c[0] in ('set_devicevolume', 'write_int_config') for c in m.ops),
               f'drag off + to ({x}, {y}) cancels volume change and save ({m.ops[:6]})')
    # Pulling down also reveals the large title. Reopen at the original button coordinates.
    m.destroy()
    m = LVSET()
    m.open_idx(P.VOLUME_PAGE_INDEX)
    m.ops = []
    m.tap_at(280, 105); m.settle()
    expect(m.word(G_VOLUME) == 36 and ('set_devicevolume', 36) in m.ops
           and ('write_int_config', 36, 'PLAYSET', 'VOLUME') in m.ops,
           f'Volume + button steps volume 35 -> 36 ({m.word(G_VOLUME)}, {m.ops[:6]})')
    m.ops = []
    m.tap_at(230, 105); m.settle()
    expect(m.word(G_VOLUME) == 35 and ('set_devicevolume', 35) in m.ops
           and ('write_int_config', 35, 'PLAYSET', 'VOLUME') in m.ops,
           f'Volume - button steps volume 36 -> 35 ({m.word(G_VOLUME)}, {m.ops[:6]})')
    # Full-width 276x52 volume capsule spans x=22..298, y=164..216 -> tap far right (x=290, y=190) caps at max_volume=80
    m.ops = []
    m.point('down', 290, 190); m.tick(2)
    m.point('up', 290, 190); m.settle()
    expect(m.word(G_VOLUME) == 80 and any(c[0] == 'set_devicevolume' and c[1] == 80 for c in m.ops),
           f'Volume slider caps at max_volume=80 ({m.word(G_VOLUME)}, {m.ops[:6]})')
    # Tapping '+' at max_volume stays capped at 80
    m.ops = []
    m.tap_at(280, 105); m.settle()
    expect(m.word(G_VOLUME) == 80, f'Volume + button respects max_volume=80 ({m.word(G_VOLUME)})')
    m.destroy()

    # 4b. The hardware volume keys keep the two gates of stock's dialog (0x47ed90): Screen Rotation swaps the keys, and Button Lock
    # holds them while the screen is off (mode 1 volume, 3 both; 2 locks the other keys only)
    UP, DOWN, STOP = O['KEY_VOL_UP'], O['KEY_VOL_DOWN'], 0xb
    for rot, lit, lock, mode, key, want in (
            (0, 1, 0, 1, UP, 36), (0, 1, 0, 1, DOWN, 34), (1, 1, 0, 1, UP, 34), (1, 1, 0, 1, DOWN, 36),
            (0, 1, 1, 1, UP, 36), (0, 0, 0, 1, UP, 36), (0, 0, 1, 2, UP, 36), (1, 0, 1, 2, UP, 34),
            (0, 0, 1, 1, UP, 35), (0, 0, 1, 3, DOWN, 35), (1, 0, 1, 1, UP, 35)):
        m = LVSET()
        m.open_idx(P.VOLUME_PAGE_INDEX)
        m.setword(D['ROTATEMODE'][0], rot)
        m.setword(D['KEY_LOCK_MODE'][0], mode)
        m.u.mem_write(D['KEY_LOCK_FLAG'][0], bytes([lock]))
        m.u.mem_write(D['BACKLIGHT_STATUS'][0], bytes([lit]))
        ev = m.alloc(0x40)
        m.setword(ev + O['EV_KEY'], key)
        kfn, kcx = m.bound[(L.WIN, O['EVT_KEY_UP'])]
        m.ops = []
        ret = m.call(kfn, a0=kcx, a1=ev, count=2000000)
        vols = [c for c in m.ops if c[0] in ('set_devicevolume', 'write_int_config')]
        done = [] if want == 35 else [('set_devicevolume', want), ('write_int_config', want, 'PLAYSET', 'VOLUME')]
        expect(m.word(G_VOLUME) == want and vols == done and ret == (STOP if done else 0) and m.word(ev + O['EV_KEY']) == key,
               f'volume key {key:#x}, rotation {rot}, lit {lit}, lock {lock} mode {mode}: 35 -> {want} ({m.word(G_VOLUME)}, {ret}, {vols})')
        m.destroy()

    # 5. Channel Balance stepper (+ button at right of stepper card: compact navbar y = 60 + 54..90 -> y=132, x=280)
    m = LVSET()
    r, _ = m.open_idx(P.PSBAL_PAGE_INDEX)
    expect(r == 0, 'Channel Balance opens in LVGL')
    m.tap_at(280, 132); m.settle()
    expect(m.word(BALANCE) == 11, f'Balance R button increments balance to 11 ({m.word(BALANCE)})')
    m.destroy()

    # 5b. Crossfade Duration slider sets LVC_F_TICKS (12 ticks + 1 s / 12 s labels) and updates duration on drag
    m = LVSET()
    r, _ = m.open_idx(P.PSXFADE_PAGE_INDEX)
    expect(r == 0 and m.active() == P.PSXFADE_PAGE_INDEX, 'Crossfade page opens in LVGL')
    m.tap_at(160, 86); m.tick(14)   # toggle Crossfade switch on so Duration card is visible
    item_buf = m.alloc(128)
    m.u.mem_write(item_buf, bytes(128))
    m.call(PSYMS['lvs_item'], a0=2, a1=item_buf, count=200000)
    flags = struct.unpack_from('<H', m.u.mem_read(item_buf + 2, 2))[0]
    expect((flags & (1 << 15)) != 0, f'Crossfade Duration item sets LVC_F_TICKS ({flags:#x})')
    m.destroy()

    # 6. Wi-Fi Transfer starts server, renders address + QR toggle, stops server on close
    m = LVSET(net=1)
    r, ops = m.open_idx(P.WIFITRANSFER_PAGE_INDEX)
    expect(r == 0 and ('switch_wifitransport', 1) in ops,
           f'Wi-Fi Transfer opens in LVGL and starts thttpd ({ops[:6]})')
    m.ops = []
    m.destroy()
    expect(('switch_wifitransport', 0) in m.ops and not m.bitmaps,
           f'closing Wi-Fi Transfer stops thttpd and frees bitmaps ({m.ops[:6]})')


def regression_tests(ctx):
    """Reproducers: (1) Scrobbling note 256-byte buffer with long UTF-8, (2) nested rooted Settings opens,
    (3) Open Shanling Home from LVGL Settings."""
    expect = ctx.expect
    UP = '/mnt/mmc/.m1plus/scrobble-uploads'
    BASE = P.LB_AUTO_NOTE
    rec = '2027-01-15T09:10:00Z auto fail listenbrainz=123 lastfm=456 rejected=0\n'
    note_idx = len(P.SCROBBLING_PAGE.layout) - 1

    # 1a. Scrobbling note >96 bytes fits untruncated in 256-byte scrob_note buffer
    m = LVSET()
    m.wall = 1800099999   # 2027-01-16 UTC -> 2027-01-15 is Yesterday
    m.card_mounted = True
    m.fs[UP] = rec.encode()
    r, _ = m.open_idx(P.SCROBBLING_PAGE_INDEX)
    expect(r == 0 and m.active() == P.SCROBBLING_PAGE_INDEX, 'Scrobbling page opens in LVGL')
    got = _lvs_note_text(m, note_idx)
    want_en = BASE + ' Last upload: Yesterday 09:10 \u00b7 Failed, 123 sent to ListenBrainz, 456 sent to Last.fm'
    expect(len(got.encode()) > 96 and got == want_en,
           f'LVGL Scrobbling note keeps full >96B text ({len(got.encode())}B, {got!r})')
    m.destroy()

    # 1b. Scrobbling note in Thai (>256B UTF-8): clamped cleanly within 255 bytes, zero overrun
    m = LVSET()
    m.wall = 1800099999
    m.card_mounted = True
    m.set_language('th_TH')
    m.fs[UP] = rec.encode()
    r, _ = m.open_idx(P.SCROBBLING_PAGE_INDEX)
    expect(r == 0, 'Thai Scrobbling page opens in LVGL without overflow')
    got_th = _lvs_note_text(m, note_idx)
    expect(0 < len(got_th.encode('utf-8', 'replace')) <= 255,
           f'Thai Scrobbling note stays within 255 bytes ({len(got_th.encode("utf-8", "replace"))}B)')
    m.destroy()

    # 2. Nested lvset_open_rooted (Status Bar Volume / Control Center Sleep Timer) over an open Settings window
    W1, W2, W3 = L.WIN, L.WIN + 0x1000, L.WIN + 0x2000
    m = LVSET()
    r, _ = m.open_idx(P.SETTINGS_PAGE_INDEX)
    expect(r == 0 and m.active() == P.SETTINGS_PAGE_INDEX, 'first Settings window opens on Settings root')
    m.windows['m1plus_lvgl'] = W2
    r, ops = m.open_rooted(P.VOLUME_PAGE_INDEX)
    m.top_main = W2; m.settle()
    expect(r == 0 and ('window_open', 'm1plus_lvgl') in ops and m.active() == P.VOLUME_PAGE_INDEX,
           f'nested lvset_open_rooted(VOLUME) opens Volume in LVGL ({r}, active={m.active()})')
    m.windows['m1plus_lvgl'] = W3
    r, ops = m.open_rooted(P.SLEEPTIMER_PAGE_INDEX)
    m.top_main = W3; m.settle()
    expect(r == 0 and ('window_open', 'm1plus_lvgl') in ops and m.active() == P.SLEEPTIMER_PAGE_INDEX,
           f'3rd-level lvset_open_rooted(SLEEPTIMER) opens Sleep Timer in LVGL ({r}, active={m.active()})')
    # Pop W3 -> returns cleanly to W2 (Volume)
    fn, cx = m.bound[(W3, O['EVT_DESTROY'])]
    m.call(fn, a0=cx, a1=0, count=20000000); m.top_main = W2; m.tick(40); m.settle()
    expect(m.active() == P.VOLUME_PAGE_INDEX, f'closing W3 restores W2 Volume ({m.active()})')
    # Pop W2 -> returns cleanly to W1 (Settings)
    fn, cx = m.bound[(W2, O['EVT_DESTROY'])]
    m.call(fn, a0=cx, a1=0, count=20000000); m.top_main = W1; m.tick(40); m.settle()
    expect(m.active() == P.SETTINGS_PAGE_INDEX, f'closing W2 restores W1 Settings ({m.active()})')
    # Nested lvset_open() (e.g. from Control Center while Settings is parked under another LVGL window)
    m.windows['m1plus_lvgl'] = W2
    r, _ = m.open_idx(P.SLEEPTIMER_PAGE_INDEX)
    m.top_main = W2; m.settle()
    expect(r == 0 and m.active() == P.SLEEPTIMER_PAGE_INDEX,
           f'nested lvset_open(SLEEPTIMER) opens Sleep Timer ({r}, active={m.active()})')
    fn, cx = m.bound[(W2, O['EVT_DESTROY'])]
    m.call(fn, a0=cx, a1=0, count=20000000); m.top_main = W1; m.tick(40); m.settle()
    expect(m.active() == P.SETTINGS_PAGE_INDEX, f'closing nested Sleep Timer restores Settings ({m.active()})')
    m.destroy()
    expect(not m.bitmaps, f'nested Settings destroy frees all bitmaps ({m.bitmaps})')

    # 3. Open Shanling Home tapped from LVGL Settings > Developer closes Settings, Extras, and Home entry
    HOME_WIN, ENTRY_WIN, EXTRAS_WIN, SYSBAR = 0x23000000, 0x20001000, 0x20002000, 0x23009000
    m = LVSET()
    grid_w = Machine.widget(m, 'app_gesture')
    fm, top = m.fm, m.top_main
    m.fm = 0
    m.top_main = 0
    m.call(PSYMS['home_boot'], a0=HOME_WIN, count=3000000)
    m.fm, m.top_main = fm, top
    m.windows['m1plus_lvgl'] = L.WIN
    r, _ = m.open_idx(P.DEVELOPER_PAGE_INDEX)
    expect(r == 0 and m.active() == P.DEVELOPER_PAGE_INDEX, 'Developer page opens in LVGL')
    m.children[m.wm] = [HOME_WIN, ENTRY_WIN, EXTRAS_WIN, L.WIN, SYSBAR]
    for w in (HOME_WIN, ENTRY_WIN, EXTRAS_WIN, L.WIN): m.types[w] = 'window'
    m.types[SYSBAR] = 'system_bar'
    # Open Shanling Home on Developer page: collapsed y0=60 + Hdr 'Startup' (34) + Row 0 (52) + 26 = 172
    calls = m.tap_at(160, 172)
    closed = [c[1] for c in calls if c[0] == 'window_close']
    expect(closed == [L.WIN, EXTRAS_WIN, ENTRY_WIN]
           and ('widget_set_visible', grid_w, 1) in calls
           and ('widget_set_sensitive', grid_w, 1) in calls
           and m.call(PSYMS['home_restore']) == 1,
           f'Open Shanling Home closes LVGL Settings, Extras, Home and reveals stock grid ({closed})')
    m.destroy()
    expect(not m.bitmaps, f'Shanling Home destroy frees all bitmaps ({m.bitmaps})')

    # 4. Re-opening an already-open Settings or Wi-Fi Transfer page via lvset_open_rooted reuses the existing
    #    LVGL window instead of stacking duplicates (and never kills an active Wi-Fi Transfer server).
    m = LVSET(net=1)
    r, _ = m.open_idx(P.SETTINGS_PAGE_INDEX)
    expect(r == 0 and m.active() == P.SETTINGS_PAGE_INDEX, 'Settings opens for dedup test')
    # Push a child page (Home Screen) inside the same lvset window, then re-open Settings rooted -> pops back, no new window
    m.tap_at(150, 258); m.settle()
    expect(m.active() == P.HOMESET_PAGE_INDEX, f'pushed Home Screen ({m.active()})')
    r, ops = m.open_rooted(P.SETTINGS_PAGE_INDEX); m.settle()
    expect(r == 0 and ('window_open', 'm1plus_lvgl') not in ops and m.active() == P.SETTINGS_PAGE_INDEX,
           f'lvset_open_rooted(SETTINGS) pops front lvset back to Settings without opening a 2nd window ({ops[:4]}, active={m.active()})')
    # Open Volume (W2) over Settings (W1), then re-open Settings rooted -> closes W2 and wakes W1 (no W3)
    m.children[m.wm] = [W1, W2]
    m.types[W1] = m.types[W2] = 'window'
    m.windows['m1plus_lvgl'] = W2
    r, _ = m.open_rooted(P.VOLUME_PAGE_INDEX); m.top_main = W2; m.settle()
    expect(r == 0 and m.active() == P.VOLUME_PAGE_INDEX, 'Volume stacks over Settings')
    m.calls = []
    m.ops = []
    m.windows['m1plus_lvgl'] = W3
    r = m.call(PSYMS['lvset_open_rooted'], a0=P.SETTINGS_PAGE_INDEX, count=BIG)
    closed_u = [c[1] for c in m.calls if c[0] == 'window_close']
    expect(r == 0 and ('window_open', 'm1plus_lvgl') not in m.ops and closed_u == [W2],
           f'lvset_open_rooted(SETTINGS) while parked uncovers W1 by closing W2 ({closed_u}, {m.ops[:4]})')
    fn, cx = m.bound[(W2, O['EVT_DESTROY'])]
    m.call(fn, a0=cx, a1=0, count=20000000); m.top_main = W1; m.tick(40); m.settle()
    expect(m.active() == P.SETTINGS_PAGE_INDEX, f'W1 wakes cleanly on Settings ({m.active()})')
    m.destroy()
    # Wi-Fi Transfer parked under Volume -> lvset_open_rooted(WIFITRANSFER) uncovers it without stopping thttpd
    m = LVSET(net=1)
    r, ops = m.open_idx(P.WIFITRANSFER_PAGE_INDEX)
    expect(r == 0 and ('switch_wifitransport', 1) in ops, 'Wi-Fi Transfer opens with thttpd running')
    m.children[m.wm] = [W1, W2]
    m.types[W1] = m.types[W2] = 'window'
    m.windows['m1plus_lvgl'] = W2
    m.open_rooted(P.VOLUME_PAGE_INDEX); m.top_main = W2; m.settle()
    m.ops = []
    m.windows['m1plus_lvgl'] = W3
    r, ops = m.open_rooted(P.WIFITRANSFER_PAGE_INDEX)
    expect(r == 0 and ('window_open', 'm1plus_lvgl') not in ops and ('switch_wifitransport', 0) not in ops,
           f're-opening parked Wi-Fi Transfer uncovers W1 without duplicate or stop ({ops[:6]})')
    fn, cx = m.bound[(W2, O['EVT_DESTROY'])]
    m.call(fn, a0=cx, a1=0, count=20000000); m.top_main = W1; m.tick(40); m.settle()
    expect(m.active() == P.WIFITRANSFER_PAGE_INDEX and ('switch_wifitransport', 0) not in m.ops,
           f'W1 Wi-Fi Transfer stays active and thttpd was never stopped ({m.active()}, {m.ops[:4]})')
    m.destroy()

    # 5. Info rows cache pod_info_str per (win, page, m.rev) instead of re-querying on every repaint/item read
    m = LVSET(net=1)
    ip_hits = [0]
    orig_hook = m._hook
    def count_ip(u, address, size, user_data):
        if m.handlers.get(address) == 'networkGetIPAddr':
            ip_hits[0] += 1
        return orig_hook(u, address, size, user_data)
    m._hook = count_ip
    r, _ = m.open_idx(P.ABOUT_PAGE_INDEX)
    expect(r == 0 and m.active() == P.ABOUT_PAGE_INDEX, 'About page opens in LVGL')
    after_open = ip_hits[0]
    ibuf = m.alloc(128)
    for _ in range(5):
        for row_i in range(len(P.ABOUT_PAGE.layout)):
            m.u.mem_write(ibuf, bytes(128))
            m.call(PSYMS['lvs_item'], a0=row_i, a1=ibuf, count=200000)
    expect(after_open == 1 and ip_hits[0] == 1,
           f'About info rows query networkGetIPAddr once per rev, not on every item read ({after_open}, {ip_hits[0]})')
    m.call(PSYMS['lvset_refresh'], a0=P.ABOUT_PAGE_INDEX, count=2000000)
    m.tick(4)
    expect(ip_hits[0] == 2, f'lvset_refresh invalidates info cache and re-queries once ({ip_hits[0]})')
    m.destroy()
    expect(not m.bitmaps, f'About destroy frees all bitmaps ({m.bitmaps})')


    # 4. Max Volume slider drag below current volume saves BOTH VOLUME and MAXVOLUME on release
    m = LVSET()
    m.setword(MAX_VOLUME, 80)
    m.setword(G_VOLUME, 60)
    r, _ = m.open_idx(P.PSMAXVOL_PAGE_INDEX)
    expect(r == 0 and m.active() == P.PSMAXVOL_PAGE_INDEX, 'Max Volume page opens in LVGL')
    # Stepper slider bar on compact navbar: y = 50 + 10 + 54 + 18 = 132, x = 70..250 (inset 19 px -> 89..231 for 0..100)
    # Drag from x=196 (~75) down to x=132 (30): LVC_SLIDE clamps volume_word=30, LVC_SLIDE_END saves both
    m.ops = []
    m.point('down', 196, 132); m.tick(2)
    m.point('move', 132, 132); m.tick(2)
    m.point('up', 132, 132); m.settle()
    saves = [c for c in m.ops if c[0] == 'write_int_config']
    nv = m.word(MAX_VOLUME)
    expect(nv == 30 and m.word(G_VOLUME) == 30
           and ('write_int_config', 30, 'PLAYSET', 'VOLUME') in saves
           and ('write_int_config', 30, 'PLAYSET', 'MAXVOLUME') in saves
           and saves.index(('write_int_config', 30, 'PLAYSET', 'VOLUME'))
               < saves.index(('write_int_config', 30, 'PLAYSET', 'MAXVOLUME')),
           f'Max Volume drag below volume saves VOLUME then MAXVOLUME ({nv}, vol={m.word(G_VOLUME)}, {saves})')
    m.destroy()

    # 5. Wi-Fi Transfer: opening LVGL Now Playing stops server, closing it restarts server on work()
    m = LVSET(net=1)
    tracks = [m.record(title='Moonlight', artist='Debussy', album='Suite', path='/mnt/mmc/m/1.flac', rid=1)]
    m.play(tracks, 0)
    m.status = 2
    m.pt = (15, 180, 1)
    r, ops = m.open_idx(P.WIFITRANSFER_PAGE_INDEX)
    expect(r == 0 and ('switch_wifitransport', 1) in ops, f'Wi-Fi Transfer starts server ({ops[:6]})')
    # Press top-right Now Playing (LVC_RIGHT) -> stops server and opens in-window LVGL Now Playing
    m.ops = []
    m.tap_at(290, 25); m.tick(24)
    expect(m.call(PSYMS['lvp_on'], count=100000) == 1 and ('switch_wifitransport', 0) in m.ops,
           f'Now Playing from Wi-Fi Transfer stops thttpd ({m.ops})')
    # Drag Now Playing down to dismiss overlay -> work() restarts server automatically
    m.ops = []
    m.point('down', 160, 80); m.tick(2)
    for y in (160, 240, 320, 380):
        m.point('move', 160, y); m.tick(2)
    m.point('up', 160, 380); m.tick(28)
    expect(m.call(PSYMS['lvp_on'], count=100000) == 0 and ('switch_wifitransport', 1) in m.ops
           and ('stop_player',) not in m.ops,
           f'closing Now Playing over Wi-Fi Transfer restarts thttpd without stopping playback ({m.ops})')
    m.ops = []
    m.destroy()
    expect(('switch_wifitransport', 0) in m.ops and not m.bitmaps,
           f'closing Wi-Fi Transfer after restart stops thttpd cleanly ({m.ops})')

    # 6. Non-lvc_view Settings rows (Main Menu, Sections, Extras, Control Center, Listening Stats) open without UAF and return cleanly
    OVER = L.WIN + 0x1000
    cases = (
        ('Main Menu', P.HOMESET_PAGE_INDEX, 0, 86, PSYMS['lvl_view']),
        ('Sections', P.HOMESET_PAGE_INDEX, 0, 175, PSYMS['lvl_view']),
        ('Extras', P.HOMESET_PAGE_INDEX, 0, 264, PSYMS['lvl_view']),
        ('Control Center', P.APPEARANCE_PAGE_INDEX, 0, 258, PSYMS['lvl_view']),
        ('Listening Stats', P.LIBRARY_PAGE_INDEX, 5, 238, PSYMS['lvst_view']),
    )
    for label, parent_idx, scroll_drags, tap_y, want_view in cases:
        m = LVSET()
        m.auto_top = True
        m.card_mounted = True
        m.dirs.update({'/mnt/mmc', '/mnt/mmc/.m1plus', '/mnt/data/m1plus'})
        r, _ = m.open_idx(parent_idx)
        expect(r == 0 and m.active() == parent_idx, f'{label}: parent Settings page opens ({r}, {m.active()})')
        for _ in range(scroll_drags):
            m.point('down', 160, 380); m.tick(2)
            for y in (300, 220, 140):
                m.point('move', 160, y); m.tick(2)
            m.point('up', 160, 140); m.settle()
        m.windows['m1plus_lvgl'] = OVER
        m.ops = []
        m.thread = None
        m.tap_at(160, tap_y)
        if m.thread:
            fn, arg = m.thread
            m.thread = None
            m.call(fn, a0=arg, count=400000000)
        m.settle()
        got_view = m.word(PSYMS['lvu_host'])
        # Calling lvc_redraw() while another LVGL view is active must be a safe no-op (no UAF)
        m.call(PSYMS['lvc_redraw'], count=100000)
        expect(('window_open', 'm1plus_lvgl') in m.ops and got_view == want_view,
               f'{label}: opens expected LVGL view cleanly (ops={m.ops[:4]}, view={got_view:#x} want={want_view:#x})')
        back_calls = m.tap_at(30, 25)
        expect('navigator_back' in [c[0] for c in back_calls], f'{label}: Back closes sub-window ({back_calls[:4]})')
        fn, cx = m.bound[(OVER, O['EVT_DESTROY'])]
        m.call(fn, a0=cx, a1=0, count=20000000)
        m.window = m.top_main = m.windows['m1plus_lvgl'] = L.WIN
        m.tick(40); m.settle()
        expect(m.word(PSYMS['lvu_host']) == PSYMS['lvc_view'] and m.active() == parent_idx,
               f'{label}: closing returns cleanly to Settings (view={m.word(PSYMS["lvu_host"]):#x}, active={m.active()})')
        m.destroy()
        expect(not m.bitmaps, f'{label}: destroy frees all bitmaps ({m.bitmaps})')

    # 7. Bluetooth Sync Volume: slider & hardware keys route through btsync_dispatch (headset volume, unity digital)
    m = LVSET()
    m.setword(HEADSET_OUTPUT, 2)
    m.setword(D['BT_VOLUME'][0], 50)
    m.setword(D['BT_RECV_PAGE'][0], 0)
    m.setword(MAX_VOLUME, 100)
    m.bt_way = 1
    m.bt_h = 64   # 50% of 127
    r, _ = m.open_idx(P.VOLUME_PAGE_INDEX)
    expect(r == 0 and m.active() == P.VOLUME_PAGE_INDEX, 'Volume page opens in BT mode')
    m.ops = []
    # Slider tap around 75% (x = 22 + 0.75 * 276 = 229, y = 190)
    m.point('down', 229, 190); m.tick(2)
    m.point('up', 229, 190); m.settle()
    expect(any(c[0] == 'bt_set' and c[1] > 64 for c in m.ops)
           and all(c[1] == 100 for c in m.ops if c[0] == 'stock_vol')
           and not any(c[0] == 'set_devicevolume' for c in m.ops),
           f'BT Sync slider updates headset volume with unity digital gain ({m.ops})')
    # Stepper '+' and '-' buttons on BT Sync Volume route through LVC_SLIDE_END -> btsync_dispatch
    v_before = m.word(D['BT_VOLUME'][0])
    m.ops = []
    m.tap_at(280, 105); m.settle()
    expect(m.word(D['BT_VOLUME'][0]) == v_before + 1
           and any(c[0] == 'bt_set' for c in m.ops)
           and ('stock_vol', 100) in m.ops
           and ('write_int_config', v_before + 1, 'PLAYSET', 'BTVOLUME') in m.ops,
           f'BT Sync + button steps BT_VOLUME and routes through btsync_dispatch ({m.word(D["BT_VOLUME"][0])}, {m.ops})')
    m.ops = []
    m.tap_at(230, 105); m.settle()
    expect(m.word(D['BT_VOLUME'][0]) == v_before
           and any(c[0] == 'bt_set' for c in m.ops)
           and ('stock_vol', 100) in m.ops,
           f'BT Sync - button steps BT_VOLUME down through btsync_dispatch ({m.word(D["BT_VOLUME"][0])}, {m.ops})')
    # Hardware Volume Up (0xdc) steps headset by BSY_STEP (8) and keeps digital gain at 100
    h_before = m.bt_h
    m.ops = []
    ev = m.alloc(0x40)
    m.setword(ev + O['EV_KEY'], 0xdc)
    kfn, kcx = m.bound[(L.WIN, O['EVT_KEY_UP'])]
    m.call(kfn, a0=kcx, a1=ev, count=2000000)
    expect(('bt_set', min(127, h_before + 8)) in m.ops and ('stock_vol', 100) in m.ops,
           f'BT Sync Volume Up key steps headset by BSY_STEP with unity digital gain ({m.ops})')
    # Hardware Volume Down (0xdd) steps headset down by BSY_STEP (8)
    h_up = m.bt_h
    m.ops = []
    m.setword(ev + O['EV_KEY'], 0xdd)
    m.call(kfn, a0=kcx, a1=ev, count=2000000)
    expect(('bt_set', max(0, h_up - 8)) in m.ops and ('stock_vol', 100) in m.ops,
           f'BT Sync Volume Down key steps headset down by BSY_STEP with unity digital gain ({m.ops})')
    m.destroy()

    # 8. Cache timers stop when navigating back within Settings, and re-entering does not stack event listeners
    m = LVSET()
    m.card_mounted = True
    r, _ = m.open_idx(P.DEVELOPER_PAGE_INDEX)
    expect(r == 0 and m.active() == P.DEVELOPER_PAGE_INDEX, 'Developer Settings opens')
    # Push Cache page internally via real row tap (item 6: Cache under Tools)
    m.ops = []
    m.call(PSYMS['lvs_act'], a0=210, a1=6, count=BIG); m.settle()   # LVC_TAP = 210
    expect(m.active() == P.CACHE_PAGE_INDEX, f'Cache subpage active ({m.active()})')
    cp_added = [c for c in m.ops if c[0] == 'timer_add' and c[1] in (PSYMS['cp_tick'], PSYMS['cp_poll'])]
    cp_bound = [c for c in m.ops if c[0] == 'widget_on' and c[1] == L.WIN]
    expect(len(cp_added) == 2 and len(cp_bound) == 3 and m.word(PSYMS['cp']) == L.WIN,
           f'Cache starts cp_tick/cp_poll and binds window events once (added={cp_added}, bound={cp_bound})')
    # Pop back to Developer inside the same Settings window -> timers must stop immediately
    m.ops = []
    m.tap_at(30, 25); m.settle()
    cp_removed = [c for c in m.ops if c[0] == 'timer_remove']
    expect(m.active() == P.DEVELOPER_PAGE_INDEX and len(cp_removed) >= 2 and m.word(PSYMS['cp']) == 0,
           f'leaving Cache stops cp_tick and cp_poll (active={m.active()}, removed={cp_removed}, cp.win={m.word(PSYMS["cp"]):#x})')
    # Re-enter Cache in same window -> starts timers again without stacking duplicate widget_on listeners
    m.ops = []
    m.call(PSYMS['lvs_act'], a0=210, a1=6, count=BIG); m.settle()
    cp_rebound = [c for c in m.ops if c[0] == 'widget_on' and c[1] == L.WIN]
    expect(m.active() == P.CACHE_PAGE_INDEX and not cp_rebound,
           f're-entering Cache in same window does not re-bind window events ({cp_rebound})')
    m.destroy()

    # 9. Non-player pages (lvkb_prompt_open, lvpick_open) refuse lvh_player() and lvh_queue()
    m = LVSET()
    tracks = [m.record(title='Moonlight', artist='Debussy', album='Suite', path='/mnt/mmc/m/1.flac', rid=1)]
    m.play(tracks, 0)
    m.status = 2
    m.pt = (15, 180, 1)
    r = m.call(PSYMS['lvkb_prompt_open'], a0=m.cstr('New'), a1=m.cstr('Name'), a2=0, a3=m.cstr('Done'), count=BIG)
    m.settle()
    expect(r == 0 and m.call(PSYMS['lvh_player'], count=100000) == 0 and m.call(PSYMS['lvh_queue'], count=100000) == 0,
           'lvkb_prompt_open refuses lvh_player() and lvh_queue()')
    m.destroy()

    # 10. Already-active LVGL Now Playing: lvh_player() and lvh_player_radio() return 1 (no fallback to stock)
    m = LVSET()
    tracks = [m.record(title='Moonlight', artist='Debussy', album='Suite', path='/mnt/mmc/m/1.flac', rid=1)]
    m.play(tracks, 0)
    m.status = 2
    m.pt = (15, 180, 1)
    r, _ = m.open_idx(P.SETTINGS_PAGE_INDEX)
    expect(r == 0, 'Settings opens for active-player check')
    m.tap_at(290, 25); m.tick(24)
    expect(m.call(PSYMS['lvp_on'], count=100000) == 1
           and m.call(PSYMS['lvh_player'], count=100000) == 1
           and m.call(PSYMS['lvh_player_radio'], count=100000) == 1,
           'lvh_player() and lvh_player_radio() return 1 while LVGL Now Playing is already active')
    m.destroy()

    # 11. Nested Settings windows visiting Cache: closing second restores Cache backend for original without re-binding
    m = LVSET()
    m.auto_top = True
    m.card_mounted = True
    r, _ = m.open_idx(P.CACHE_PAGE_INDEX)
    expect(r == 0 and m.active() == P.CACHE_PAGE_INDEX and m.word(PSYMS['cp']) == L.WIN,
           f'original Cache window owns cp ({m.word(PSYMS["cp"]):#x})')
    # Open a second nested Settings window (e.g. via Control Center) and navigate to Cache
    W2 = L.WIN + 0x2000
    m.windows['m1plus_lvgl'] = W2
    r2, _ = m.open_rooted(P.DEVELOPER_PAGE_INDEX)
    m.call(PSYMS['lvs_act'], a0=210, a1=6, count=BIG); m.settle()
    expect(r2 == 0 and m.active() == P.CACHE_PAGE_INDEX and m.word(PSYMS['cp']) == W2,
           f'nested Cache window takes over cp ({m.word(PSYMS["cp"]):#x})')
    # Close second window -> run both lvh_on_destroy and cp_on_destroy on W2, then wake W1
    m.ops = []
    m.call(PSYMS['lvh_on_destroy'], a0=W2, a1=0, count=20000000)
    m.call(PSYMS['cp_on_destroy'], a0=W2, a1=0, count=20000000)
    m.window = m.top_main = m.windows['m1plus_lvgl'] = L.WIN
    m.tick(40); m.settle()
    w1_rebound = [c for c in m.ops if c[0] == 'widget_on' and c[1] == L.WIN]
    w1_timers = [c for c in m.ops if c[0] == 'timer_add' and c[1] in (PSYMS['cp_tick'], PSYMS['cp_poll'])]
    expect(m.active() == P.CACHE_PAGE_INDEX and m.word(PSYMS['cp']) == L.WIN
           and len(w1_timers) == 2 and not w1_rebound,
           f'original Cache wakes with cp restored and no duplicate bindings (cp={m.word(PSYMS["cp"]):#x}, timers={w1_timers}, rebound={w1_rebound})')
    m.destroy()

    # 12. Out-of-order Cache teardown: destroying lower Settings window W1 must not clear upper W2's active Cache backend
    m = LVSET()
    m.auto_top = True
    m.card_mounted = True
    r, _ = m.open_idx(P.CACHE_PAGE_INDEX)
    W2 = L.WIN + 0x2000
    m.windows['m1plus_lvgl'] = W2
    r2, _ = m.open_rooted(P.DEVELOPER_PAGE_INDEX)
    m.call(PSYMS['lvs_act'], a0=210, a1=6, count=BIG); m.settle()
    expect(r == 0 and r2 == 0 and m.word(PSYMS['cp']) == W2, f'W2 owns Cache backend ({m.word(PSYMS["cp"]):#x})')
    m.call(PSYMS['lvh_on_destroy'], a0=L.WIN, a1=0, count=20000000)
    expect(m.word(PSYMS['cp']) == W2 and m.call(PSYMS['homecover_cache_for'], a0=W2, count=10000) == 1,
           f'destroying lower W1 leaves W2 Cache backend intact (cp={m.word(PSYMS["cp"]):#x})')
    m.call(PSYMS['lvh_on_destroy'], a0=W2, a1=0, count=20000000)
    expect(m.word(PSYMS['cp']) == 0, 'destroying W2 clears Cache backend')

    # 13. Scrobbling lifecycle: repeated visits inside the shared Settings window clear lbs.pages and do not leak EVT_DESTROY handlers
    m = LVSET()
    r, _ = m.open_idx(P.LIBRARY_PAGE_INDEX)
    expect(r == 0 and m.active() == P.LIBRARY_PAGE_INDEX, 'Library opens for Scrobbling lifecycle check')
    scrob_i = next(i for i, it in enumerate(P.LIBRARY_PAGE.layout) if getattr(it, 'label', None) == 'Scrobbling')
    m.ops = []
    for _ in range(3):
        m.call(PSYMS['lvs_act'], a0=210, a1=scrob_i, count=BIG); m.settle()
        expect(m.active() == P.SCROBBLING_PAGE_INDEX and m.word(PSYMS['lbs'] + 8) == 1,
               f'lbs.pages set while Scrobbling open (active={m.active()}, pages={m.word(PSYMS["lbs"] + 8)})')
        m.tap_at(30, 25); m.settle()
        expect(m.active() == P.LIBRARY_PAGE_INDEX and m.word(PSYMS['lbs'] + 8) == 0,
               f'lbs.pages cleared after popping back to Library (active={m.active()}, pages={m.word(PSYMS["lbs"] + 8)})')
    lb_binds = [c for c in m.ops if c[0] == 'widget_on' and c[2] == O['EVT_DESTROY'] and c[3] == PSYMS['lb_on_destroy']]
    expect(not lb_binds, f'LVGL Settings never leaks lb_on_destroy handlers ({lb_binds})')
    m.destroy()

    # 14. Keyboards page rows omit repetitive language icons; Light -> Dark switch crossfades smoothly and resets status bar
    m = LVSET()
    m.fs['/mnt/data/m1plus/appearance-background'] = b'2\n'
    sysbar = Machine.widget(m, 'sysbar_test')
    m.types[sysbar] = 'system_bar'
    m.children[m.wm] = [L.WIN, sysbar]
    r, _ = m.open_idx(P.BG_PAGE_INDEX)
    expect(r == 0 and m.active() == P.BG_PAGE_INDEX, 'Background page opens in Light Mode')
    expect(m.px(3, 300) == 0xff000000 | 0xF7F2F2, f'Settings Light background is #F2F2F7 ({m.px(3, 300):#x})')
    expect(m.word(PSYMS['bar_owner']) == L.WIN, 'Settings tints status bar to #F2F2F7 in Light Mode')
    # Tap "Black" (row 0, y = 60 + 26 = 86) -> triggers smooth crossfade and restores Dark status bar
    m.tap_at(160, 86)
    m.tick(4)
    # Mid-fade: paint runs cleanly (blending old Light -> new Dark via strip) and bar_under animates bar color
    ev = m.alloc(0x30); m.u.mem_write(ev, bytes(0x30)); m.setword(ev + O['EVENT_PAINT_CANVAS'], 0x22000000)
    m.call(PSYMS['lvh_on_paint'], a0=L.WIN, a1=ev, count=BIG)
    m.tick(26); m.settle()
    expect(m.px(3, 300) == 0xff000000 and m.call(PSYMS['pal_light'], count=10000) == 0,
           f'switching Light -> Dark switches Settings to Black ({m.px(3, 300):#x})')
    expect(m.word(PSYMS['bar_owner']) == 0,
           f'Light -> Dark clears Light status bar tint (bar_owner={m.word(PSYMS["bar_owner"]):#x})')
    m.destroy()
    expect(not m.bitmaps, f'theme crossfade frees all temporary bitmaps ({m.bitmaps})')

    # Keyboards page has no glyph on English / French / Chinese rows
    m = LVSET()
    r, _ = m.open_idx(P.KEYBOARDS_PAGE_INDEX)
    expect(r == 0 and m.active() == P.KEYBOARDS_PAGE_INDEX, 'Keyboards page opens in LVGL')
    item_buf = m.alloc(128)
    for idx in range(3):
        m.u.mem_write(item_buf, bytes(128))
        m.call(PSYMS['lvs_item'], a0=idx, a1=item_buf, count=200000)
        expect(m.word(item_buf + 16) == 0, f'Keyboards row {idx} has no glyph ({m.word(item_buf + 16):#x})')
    m.destroy()

    # 15. Card note wrapping pulls CJK closing punctuation down with its preceding character (kinsoku)
    m = LVSET()
    r, _ = m.open_idx(P.SETTINGS_PAGE_INDEX)
    expect(r == 0, 'Settings opens for kinsoku wrap check')
    # LVN synthetic font has 16 px glyph step at 15 px; 2 chars + '。' is 48 px, max_w 42 puts '。' at the break
    sample = 'ああ。'
    lines = []
    pt_at = PSYMS['lvu_put_text']
    base_hook = m._hook
    m.handlers[pt_at] = 'put_text_kinsoku'
    def _kin_hook(u, address, size, user):
        if address == pt_at:
            lines.append(undo(m.read_cstr(u.reg_read(L.UC_MIPS_REG_A1))))
            u.reg_write(L.UC_MIPS_REG_PC, u.reg_read(L.UC_MIPS_REG_RA)); return
        return base_hook(u, address, size, user)
    m._hook = _kin_hook
    # lvc_put_wrapped(layer, text, x, y, w, px, line_h, colour, align, max_lines)
    for k, val in enumerate((42, 15, 21, 0xffffff, 0, 8)):
        m.setword(STACK + 16 + 4 * k, val)
    m.call(PSYMS['lvc_put_wrapped'], a0=0, a1=m.cstr(sample), a2=0, a3=0, count=200000)
    expect(lines == ['あ', 'あ。'], f'vc_wrap_line pulls closing full stop with preceding glyph ({lines})')
    m.destroy()


class Relocale(LVSET):
    """switch_language as stock does it: the strings table and every font object are freed (0x65cae4, 0x67b4dc); the windows close later, from an idle."""
    def __init__(self, word=2):
        super().__init__()
        self.dead, self.stale, self.drawn = set(), [], []   # (drawn: the font and the character of each glyph)
        self.font = self.alloc(0x400)   # (no stb font: fontregion.c leaves it as it is)
        for n in ('switch_language', 'navigator_back_to_home'): self.handlers[pod.FUNCTIONS[n][2]] = n
        self.setword(D['LANGUAGE_WORD'][0], word)

    def _hook(self, u, address, size, _):
        name = self.handlers.get(address, '')
        if name in ('switch_language', 'navigator_back_to_home'):
            self.ops.append((name,))
            if name == 'switch_language':
                title = self.word(PSYMS['lvs_s'] + 4)
                self.u.mem_write(title, 'Ж'.encode() * 3 + b'\0')   # (the old table's block, used again)
                self.dead.add(self.font); self.font += 0x100
                self.set_language('ja_JP'); self.strings['system_language'] = '言語'   # (stock's own key: not in pod_i18n.TEXT)
            u.reg_write(L.UC_MIPS_REG_V0, 0); u.reg_write(L.UC_MIPS_REG_PC, u.reg_read(L.UC_MIPS_REG_RA)); return
        if name in ('font_get_glyph', 'font_get_vmetrics'):
            f = u.reg_read(L.UC_MIPS_REG_A0 if name == 'font_get_glyph' else L.UC_MIPS_REG_A1)
            if f in self.dead: self.stale.append(name)
            if name == 'font_get_glyph': self.drawn.append((f, chr(u.reg_read(L.UC_MIPS_REG_A1))))
        super()._hook(u, address, size, _)


def language_tests(ctx):
    """Settings > General > Language: the picker is drawn until the idle that closes it, with the new font and table."""
    expect = ctx.expect
    m = Relocale()
    r, _ = m.open_idx(P.LANGUAGE_PAGE_INDEX)
    expect(r == 0 and m.active() == P.LANGUAGE_PAGE_INDEX, 'the picker opens in LVGL')
    old = m.font; m.drawn = []
    m.tap_at(160, 62 + 3 * 52 + 26); m.tick(6)
    expect(('switch_language',) in m.ops and ('navigator_back_to_home',) in m.ops and m.word(D['LANGUAGE_WORD'][0]) == 3, f'the tap chooses Japanese ({m.word(D["LANGUAGE_WORD"][0])})')
    expect(not m.stale, f'no freed font is used after the change ({len(m.stale)} calls)')
    expect(m.font != old and {(m.font, '言'), (m.font, '語')} <= set(m.drawn), f'the new title is drawn with the new font ({m.drawn[-4:]})')
    title = m.read_cstr(m.word(PSYMS['lvs_s'] + 4))
    expect(title == m.tr('system_language'), f'the title is read again from the new table ({title!r})')
    m.destroy()
    expect(not m.bitmaps, 'closing the picker frees its bitmaps')
    # a page that stays: the new font is ready (fontregion's timer), so LVGL starts again and asks for its glyphs anew
    m = Relocale(); m.open_idx(P.LANGUAGE_PAGE_INDEX); m.glyphs.clear(); m.tick(4)
    expect(not m.glyphs, 'at rest no glyph is asked for')
    m.call(PSYMS['fr_tick'], count=2000000); m.tick(4); m.settle()
    expect(len(m.glyphs) > 20 and m.active() == P.LANGUAGE_PAGE_INDEX, f'a new font: LVGL drops the old glyphs ({len(m.glyphs)} asked for)')
    m.destroy()


SECTIONS = [nav_tests, control_tests, regression_tests, language_tests]
