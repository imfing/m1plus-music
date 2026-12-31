"""LVGL Liquid Glass Control Center (patch/lvcc.c, patch/lvgl/lvcc.c, patch/pulldown.c):
   Open/dismiss lifecycle, DROPDOWN_STATE/PRESSDOWN_Y invariants, re-entry guard, kill-switch
   fallback, Dark/Light themes, Control Labels toggle, all 17 stock/mod tiles, Wi-Fi/BT 500 ms
   long press, brightness slider, horizontal swipe to Page 2 media/shortcuts/pills, and zero
   bitmap leaks."""
import os, struct
from PIL import Image
from harness import *   # noqa: F401,F403
import pod

L = sibling('lvgl')
D = pod.DATA
BIG = 200000000
XX = os.path.join(WORK, 'rootfs', 'release', 'assets', 'default', 'raw', 'images', 'xx')
BG_FILE = '/mnt/data/m1plus/appearance-background'
PD_FILE = '/mnt/data/m1plus/pulldown-tiles'
LABELS_FILE = '/mnt/data/m1plus/pulldown-labels'
KILL_SD = '/mnt/mmc/m1plus-off'

DROPDOWN_STATE = D['DROPDOWN_STATE'][0]
PRESSDOWN_Y = D['PRESSDOWN_Y'][0]
DROPDOWN_BUSY = D['DROPDOWN_BUSY'][0]
WIFI_FLAG = D['WIFI_FLAG'][0]
BT_FLAG = D['BT_FLAG'][0]
KEY_LOCK_FLAG = D['KEY_LOCK_FLAG'][0]
POWER_FLAG = D['POWER_FLAG'][0]
SAVEUSB_MODE = D['SAVEUSB_MODE'][0]
LINEOUT_FLAG = D['LINEOUT_FLAG'][0]
HEADSET_OUTPUT = D['HEADSET_OUTPUT'][0]
G_VOLUME = D['G_VOLUME'][0]
LIGHTNESS = D['LIGHTNESS'][0]
AIRPLAY_FLAG = D['AIRPLAY_FLAG'][0]
DLNA_FLAG = D['DLNA_FLAG'][0]
SLEEP_FLAG = D['SLEEP_FLAG'][0]
SLEEP_TIME = D['SLEEP_TIME'][0]
EQ_FLAG = D['EQ_FLAG'][0]
PLAYSPEED_MODE = D['PLAYSPEED_MODE'][0]

# Tile grid screen coordinates (VCC_SX=6, VCC_SY=6, COL0=43, STEP=74, ROW0_LAB=44, ROW1_LAB=148)
TILE_XY = [(6 + 43 + (i % 4) * 74, 6 + (44 if i < 4 else 148)) for i in range(8)]
IMAGE_STUBS = ('image_manager', 'image_manager_unload_all', 'font_manager_shrink_cache')


class LVCC(L.LVN):
    def __init__(self, light=False, tiles=None, labels=None, playing=False):
        super().__init__(albums=2)
        self.ops = []
        self.net = 1
        self.gain_mode = 0
        self.confirm_yes = True
        win = self.alloc(0x80)
        self.u.mem_write(win, bytes(0x80))
        self.setword(win + 8, 320); self.setword(win + 12, 450)
        self.window = self.top_main = self.windows['m1plus_lvgl'] = win
        self.setword(DROPDOWN_STATE, 1)
        self.setword(PRESSDOWN_Y, 20)
        self.setword(DROPDOWN_BUSY, 0)
        self.setword(LIGHTNESS, 50)
        self.setword(G_VOLUME, 40)
        self.setword(HEADSET_OUTPUT, 0)
        self.u.mem_write(WIFI_FLAG, b'\0')
        self.u.mem_write(BT_FLAG, b'\0')
        self.u.mem_write(KEY_LOCK_FLAG, b'\0')
        self.u.mem_write(POWER_FLAG, b'\0')
        self.u.mem_write(SAVEUSB_MODE, b'\0')
        self.u.mem_write(LINEOUT_FLAG, b'\0')
        self.u.mem_write(AIRPLAY_FLAG, b'\0')
        self.u.mem_write(DLNA_FLAG, b'\0')
        self.u.mem_write(SLEEP_FLAG, b'\0')
        self.setword(SLEEP_TIME, 0)
        self.u.mem_write(EQ_FLAG, b'\0')
        self.setword(PLAYSPEED_MODE, 0)
        if light:
            self.fs[BG_FILE] = b'2\n'
        if tiles is not None:
            self.fs[PD_FILE] = tiles
        if labels is not None:
            self.fs[LABELS_FILE] = labels
        if playing:
            tracks = [self.record(title='Moonlight', artist='Debussy', album='Suite', path='/mnt/mmc/m/1.flac', rid=1)]
            self.play(tracks, 0)
            self.status = 2
            self.pt = (45, 200, 1)
        for p in os.listdir(XX):
            if (p.startswith('drop_') or p == 'np_fav.png') and p.endswith('.png'):
                with Image.open(os.path.join(XX, p)) as im:
                    self.images.setdefault(p[:-4], (*im.size, im.convert('RGBA').tobytes()))

    def _hook(self, u, address, size, _):
        name = self.handlers.get(address, '')
        a0, a1, a2 = (u.reg_read(r) for r in (L.UC_MIPS_REG_A0, L.UC_MIPS_REG_A1, L.UC_MIPS_REG_A2))
        if name in IMAGE_STUBS:
            u.reg_write(L.UC_MIPS_REG_V0, 1 if name == 'image_manager' else 0)
            u.reg_write(L.UC_MIPS_REG_PC, u.reg_read(L.UC_MIPS_REG_RA)); return
        if name == 'socket':
            u.reg_write(L.UC_MIPS_REG_V0, 0xffffffff); u.reg_write(L.UC_MIPS_REG_PC, u.reg_read(L.UC_MIPS_REG_RA)); return
        if name == 'getFormatString':
            key = self.read_cstr(a0)
            self.ops.append(('getFormatString', key))
            self.u.mem_write(a1, key.encode() + b'\0')
            u.reg_write(L.UC_MIPS_REG_V0, 0); u.reg_write(L.UC_MIPS_REG_PC, u.reg_read(L.UC_MIPS_REG_RA)); return
        if name == 'wifi_switch':
            self.ops.append(('wifi_switch', a0))
            v = self.u.mem_read(WIFI_FLAG, 1)[0] ^ 1
            self.u.mem_write(WIFI_FLAG, bytes([v]))
            u.reg_write(L.UC_MIPS_REG_V0, 0); u.reg_write(L.UC_MIPS_REG_PC, u.reg_read(L.UC_MIPS_REG_RA)); return
        if name == 'switchBluetooth':
            self.ops.append(('switchBluetooth', a0, a1))
            v = self.u.mem_read(BT_FLAG, 1)[0] ^ 1
            self.u.mem_write(BT_FLAG, bytes([v]))
            u.reg_write(L.UC_MIPS_REG_V0, 0); u.reg_write(L.UC_MIPS_REG_PC, u.reg_read(L.UC_MIPS_REG_RA)); return
        if name == 'toolsGpioSetValue':
            self.ops.append(('toolsGpioSetValue', self.read_cstr(a0), a1))
            u.reg_write(L.UC_MIPS_REG_V0, 0); u.reg_write(L.UC_MIPS_REG_PC, u.reg_read(L.UC_MIPS_REG_RA)); return
        if name == 'mclGetGainMode':
            u.reg_write(L.UC_MIPS_REG_V0, self.gain_mode); u.reg_write(L.UC_MIPS_REG_PC, u.reg_read(L.UC_MIPS_REG_RA)); return
        if name == 'mclSetGainMode':
            self.ops.append(('mclSetGainMode', a0, a1))
            if a1:
                self.gain_mode = a0
            u.reg_write(L.UC_MIPS_REG_V0, 0); u.reg_write(L.UC_MIPS_REG_PC, u.reg_read(L.UC_MIPS_REG_RA)); return
        if name in ('airplay_switch', 'dlna_switch'):
            addr = AIRPLAY_FLAG if name == 'airplay_switch' else DLNA_FLAG
            v = self.u.mem_read(addr, 1)[0] ^ 1
            self.u.mem_write(addr, bytes([v]))
            self.ops.append((name,))
            u.reg_write(L.UC_MIPS_REG_V0, 0); u.reg_write(L.UC_MIPS_REG_PC, u.reg_read(L.UC_MIPS_REG_RA)); return
        if name == 'toolSetBackLight':
            self.ops.append(('toolSetBackLight', a0))
        elif name == 'set_devicevolume':
            self.ops.append(('set_devicevolume', a0))
        elif name == 'write_int_config':
            self.ops.append(('write_int_config', a0, self.read_cstr(a1), self.read_cstr(a2)))
        elif name == 'window_open':
            wname = self.read_cstr(a0)
            self.ops.append(('window_open', wname))
            if wname in self.windows:
                self.window = self.top_main = self.windows[wname]
        elif name == 'navigator_to':
            self.ops.append(('navigator_to', self.read_cstr(a0)))
        elif name == 'navigator_back':
            self.ops.append(('navigator_back',))
        elif name in ('playpause_quick_click', 'next_quick_click', 'prev_quick_click', 'addMyFav', 'deleteMusicFromFav'):
            self.ops.append((name,))
        super()._hook(u, address, size, _)

    def open_cc(self):
        self.ops = []
        r = self.call(PSYMS['pd_open_dialog'], a0=self.cstr('dialog/dropdown_dialog'), count=BIG)
        if r == 0 and self.is_open():
            self.settle()
        return r, list(self.ops)

    def is_open(self):
        return self.call(PSYMS['lvcc_is_open'], count=100000)

    def destroy(self):
        self.call(PSYMS['lvh_on_destroy'], a0=self.window, a1=0, count=20000000)

    def fire_deferred(self):
        """Run any 1 ms deferred timer scheduled by lvcc_end()."""
        for fn, _ms in list(self.timers):
            if fn == PSYMS['lvcc_defer_cb']:
                self.call(fn, a0=0, count=BIG)
                return True
        return False


def open_dismiss_tests(ctx):
    """Open via pd_open_dialog, DROPDOWN_STATE/PRESSDOWN_Y, re-entry guard, kill switch, tap-outside, drag-up, Light & no-labels."""
    expect = ctx.expect
    # 1. Normal open via pd_open_dialog -> LVGL Control Center
    m = LVCC()
    r, ops = m.open_cc()
    expect(r == 0 and ('window_open', 'm1plus_lvgl') in ops and ('navigator_to', 'dialog/dropdown_dialog') not in ops,
           f'pd_open_dialog opens LVGL Control Center and skips stock dialog ({r}, {ops[:4]})')
    expect(m.is_open() == 1 and m.word(DROPDOWN_STATE) == 2 and m.word(PRESSDOWN_Y) == 480,
           f'open sets DROPDOWN_STATE=2, PRESSDOWN_Y=480 ({m.is_open()}, {m.word(DROPDOWN_STATE)}, {m.word(PRESSDOWN_Y)})')

    # Re-entry guard: second pd_open_dialog does nothing
    m.ops = []
    r2 = m.call(PSYMS['pd_open_dialog'], a0=m.cstr('dialog/dropdown_dialog'), count=BIG)
    expect(r2 == 0 and not m.ops, f're-entry guard prevents second instance ({r2}, {m.ops})')

    # Tap outside sheet (y=420) animates close and calls navigator_back
    m.ops = []
    m.tap_at(160, 420)
    m.tick(18)
    expect(('navigator_back',) in m.ops, f'tap outside dismisses via navigator_back ({m.ops})')
    m.destroy()
    expect(m.is_open() == 0 and m.word(DROPDOWN_STATE) == 0 and m.word(PRESSDOWN_Y) == 480 and not m.bitmaps,
           f'destroy resets DROPDOWN_STATE=0, PRESSDOWN_Y=480 and frees bitmaps ({m.is_open()}, {m.word(DROPDOWN_STATE)}, {m.bitmaps})')

    # 2. Tap footer segmented bar switches pages; drag up from footer dismisses smoothly (bar y = 6 + 296 = 302)
    m = LVCC()
    m.open_cc()
    m.ops = []
    f_p1 = m.frame()
    m.tap_at(160, 304)
    m.settle()
    f_p2 = m.frame()
    expect(f_p2 != f_p1, 'tapping footer segmented bar toggles to Page 2')
    m.point('down', 160, 304); m.tick(2)
    for y in (284, 254, 224, 194):
        m.point('move', 160, y); m.tick(2)
    m.point('up', 160, 194); m.tick(18)
    expect(('navigator_back',) in m.ops, f'drag up from footer bar dismisses ({m.ops})')
    m.destroy()
    expect(not m.bitmaps, 'drag-up destroy frees bitmaps')

    # 2b. Floating over an LVGL page: captures underlying backdrop, skips horizontal slide, shows dimmed underlying pixels below sheet
    import pod_pages as PP
    mo = LVCC(light=True)
    r_set = mo.call(PSYMS['lvset_open'], a0=PP.SETTINGS_PAGE_INDEX, count=BIG)
    mo.settle()
    under_win = mo.window
    # Give Control Center a second window handle when window_open("m1plus_lvgl") runs
    cc_win = mo.alloc(0x80)
    mo.u.mem_write(cc_win, bytes(0x80))
    mo.setword(cc_win + 8, 320); mo.setword(cc_win + 12, 450)
    mo.windows['m1plus_lvgl'] = cc_win
    mo.ops = []
    r_cc = mo.call(PSYMS['pd_open_dialog'], a0=mo.cstr('dialog/dropdown_dialog'), count=BIG)
    mo.top_main = cc_win
    # BEFORE the first LVGL tick, lvh.bitmap must already be seeded with Light Settings pixels (no black first frame)
    frame0 = mo.px(160, 380)
    expect((frame0 & 0xff) > 200 and ((frame0 >> 8) & 0xff) > 200,
           f'Control Center seeds frame 0 before first tick (no black flash: {frame0:#x})')
    mo.settle()
    expect(r_set == 0 and r_cc == 0 and mo.is_open() == 1, f'Control Center opens floating over LVGL Settings ({r_set}, {r_cc})')
    # Below the 332 px sheet (y=380, x=160), Light Settings card (#FFFFFF) dimmed by ~25% scrim should be bright grey (>140), not black
    below = mo.px(160, 380)
    expect((below & 0xff) > 140 and ((below >> 8) & 0xff) > 140,
           f'floating Control Center shows dimmed live page below sheet ({below:#x})')
    expect(mo.call(PSYMS['lvcc_scrim_opa'], count=10000) == 64,
           f'Control Center scrim opacity reaches Light target 64 ({mo.call(PSYMS["lvcc_scrim_opa"], count=10000)})')
    mo.call(PSYMS['lvh_on_destroy'], a0=cc_win, a1=0, count=20000000)
    mo.window = mo.top_main = under_win
    mo.call(PSYMS['lvh_on_destroy'], a0=under_win, a1=0, count=20000000)
    expect(not mo.bitmaps, f'floating overlay + underlying teardown frees all bitmaps ({mo.bitmaps})')

    # 3. Kill switch falls back to stock navigator_to("dialog/dropdown_dialog")
    mk = LVCC()
    mk.present.add(KILL_SD)
    r, ops = mk.open_cc()
    expect(('navigator_to', 'dialog/dropdown_dialog') in ops and ('window_open', 'm1plus_lvgl') not in ops,
           f'kill switch falls back to stock dialog ({r}, {ops})')

    # 4. Light mode & hidden labels render distinct frames cleanly
    ml = LVCC(light=True)
    ml.open_cc()
    fl = ml.frame()
    ml.destroy()
    md = LVCC(light=False, labels=b'0\n')
    md.open_cc()
    fd_nolab = md.frame()
    md.destroy()
    expect(fl != fd_nolab and not ml.bitmaps and not md.bitmaps, 'Light mode and no-labels mode render and free bitmaps')


def tile_bright_tests(ctx):
    """All stock/mod tiles, Wi-Fi/BT long-press, Output confirm, USB cycle, AirPlay/DLNA live toggle, blocked guard, brightness."""
    expect = ctx.expect
    m = LVCC()
    m.open_cc()

    # Tile 0: Wi-Fi tap (ignored while wifi_initstatus != 0, matching stock 0x475568)
    WIFI_INITSTATUS = pod.DATA['WIFI_INITSTATUS'][0]
    m.u.mem_write(WIFI_INITSTATUS, b'\x01')
    m.ops = []
    m.tap_at(*TILE_XY[0]); m.settle()
    expect(('wifi_switch', 1) not in m.ops and m.u.mem_read(WIFI_FLAG, 1)[0] == 0,
           f'Wi-Fi tile does nothing while wifi_initstatus is nonzero ({m.ops})')
    m.u.mem_write(WIFI_INITSTATUS, b'\x00')
    m.ops = []
    m.tap_at(*TILE_XY[0]); m.settle()
    expect(('wifi_switch', 1) in m.ops and m.u.mem_read(WIFI_FLAG, 1)[0] == 1,
           f'Wi-Fi tile toggles Wi-Fi ({m.ops})')

    # Tile 1: Bluetooth tap (while Wi-Fi is on, confirm_yes=True)
    m.ops = []
    m.tap_at(*TILE_XY[1]); m.settle()
    expect(any(c[0] == 'switchBluetooth' for c in m.ops) and m.u.mem_read(BT_FLAG, 1)[0] == 1,
           f'Bluetooth tile toggles Bluetooth ({m.ops})')

    # Tile 2: Button Lock tap
    m.ops = []
    m.tap_at(*TILE_XY[2]); m.settle()
    expect(m.u.mem_read(KEY_LOCK_FLAG, 1)[0] == 1 and ('write_int_config', 1, 'SYSSET', 'LOCKFLAG') in m.ops,
           f'Button Lock flips KEY_LOCK_FLAG and saves ({m.ops})')

    # Tile 3: Gain tap (PO mode -> High)
    m.ops = []
    m.tap_at(*TILE_XY[3]); m.settle()
    expect(('mclSetGainMode', 1, 1) in m.ops and ('write_int_config', 1, 'PLAYSET', 'GAIN') in m.ops,
           f'Gain tile sets High gain ({m.ops})')

    # Tile 4: USB Mode cycle (0 -> 1 -> 2 -> 0)
    for want_m, want_gpio in ((1, 0), (2, 1), (0, 0)):
        m.ops = []
        m.tap_at(*TILE_XY[4]); m.settle()
        expect(m.u.mem_read(POWER_FLAG, 1)[0] == want_m and m.u.mem_read(SAVEUSB_MODE, 1)[0] == want_m
               and ('toolsGpioSetValue', 'PA11', want_gpio) in m.ops
               and ('write_int_config', want_m, 'SYSSET', 'USBMODE') in m.ops,
               f'USB Mode cycles to {want_m} with PA11={want_gpio} ({m.ops})')

    # Tile 5: Output PO -> LO (confirms, sets gain(1,0), LINEOUT_FLAG=1, OUTPUTWAY=1, set_devicevolume)
    m.ops = []
    m.tap_at(*TILE_XY[5]); m.settle()
    expect(m.u.mem_read(LINEOUT_FLAG, 1)[0] == 1 and ('mclSetGainMode', 1, 0) in m.ops
           and ('write_int_config', 1, 'SYSSET', 'OUTPUTWAY') in m.ops
           and ('set_devicevolume', 40) in m.ops,
           f'Output PO->LO confirms and updates hardware/config ({m.ops})')

    # Gain tile is now dimmed & disabled while Line Out is active
    m.ops = []
    m.tap_at(*TILE_XY[3]); m.settle()
    expect(not any(c[0] == 'mclSetGainMode' for c in m.ops), f'Gain tile disabled while Line Out is on ({m.ops})')

    # Output LO -> PO restores saved gain mode (1)
    m.ops = []
    m.tap_at(*TILE_XY[5]); m.settle()
    expect(m.u.mem_read(LINEOUT_FLAG, 1)[0] == 0 and ('mclSetGainMode', 1, 0) in m.ops
           and ('write_int_config', 0, 'SYSSET', 'OUTPUTWAY') in m.ops,
           f'Output LO->PO restores saved gain and clears LINEOUT_FLAG ({m.ops})')

    # Brightness slider drag (VCC_SX=6, VCC_SY=6, BL_Y=228..282 -> y=261, slider x=60..260)
    m.ops = []
    m.point('down', 180, 261); m.tick(2)
    m.point('move', 240, 261); m.tick(2)
    m.point('up', 240, 261); m.settle()
    expect(m.word(LIGHTNESS) >= 85 and any(c[0] == 'toolSetBackLight' for c in m.ops)
           and any(c[0] == 'write_int_config' and c[2:] == ('SYSSET', 'LIGHTNESS') for c in m.ops),
           f'Brightness slider updates LIGHTNESS={m.word(LIGHTNESS)}, backlight and config ({m.ops})')

    # Blocked guard: taps do nothing when DROPDOWN_BUSY == 2
    m.setword(DROPDOWN_BUSY, 2)
    m.ops = []
    m.tap_at(*TILE_XY[2]); m.settle()
    expect(m.u.mem_read(KEY_LOCK_FLAG, 1)[0] == 1 and not m.ops, f'pd_is_blocked ignores tile taps ({m.ops})')
    m.setword(DROPDOWN_BUSY, 0)

    # Wi-Fi 500 ms long press dismisses and runs PD_ACT_WIFI (never calls wifi_switch on release)
    m.ops = []
    m.point('down', *TILE_XY[0])
    m.tick(36)  # 36 * 16 ms = 576 ms > 500 ms
    m.point('up', *TILE_XY[0]); m.tick(4)
    expect(('navigator_back',) in m.ops and not any(c[0] == 'wifi_switch' for c in m.ops),
           f'Wi-Fi long press dismisses without toggling Wi-Fi ({m.ops})')
    m.destroy()
    expect(not m.bitmaps, f'Control Center teardown frees bitmaps ({m.bitmaps})')
    m.ops = []
    expect(m.fire_deferred() and (('window_open', 'm1plus_lvgl') in m.ops or ('navigator_to', 'systemset/wifi_page') in m.ops),
           f'Wi-Fi long press deferred action opens Wi-Fi page ({m.ops})')
    m.destroy()
    expect(not m.bitmaps, f'deferred Wi-Fi page teardown frees bitmaps ({m.bitmaps})')

    # Custom tile order with AirPlay (12='c'), DLNA (13='d'), Settings (9='9'), EQ (10='a')
    m2 = LVCC(tiles=b'cd9a\n')
    m2.net = 0
    m2.open_cc()
    # AirPlay (slot 0) toggles live without dismissing, shows toast when offline
    m2.ops = []
    calls = m2.tap_at(*TILE_XY[0]); m2.settle()
    ap_toasts = [c[1] for c in calls if c[0] == 'toast']
    expect(('airplay_switch',) in m2.ops and m2.u.mem_read(AIRPLAY_FLAG, 1)[0] == 1
           and ('navigator_back',) not in m2.ops and ap_toasts == ['Connect to Wi-Fi first'],
           f'AirPlay toggles live with offline toast ({m2.ops}, {ap_toasts})')
    # DLNA (slot 1) toggles live without dismissing
    m2.ops = []
    m2.tap_at(*TILE_XY[1]); m2.settle()
    expect(('dlna_switch',) in m2.ops and m2.u.mem_read(DLNA_FLAG, 1)[0] == 1
           and ('navigator_back',) not in m2.ops,
           f'DLNA toggles live without dismissing ({m2.ops})')
    # Settings (slot 2) dismisses and runs deferred action
    m2.ops = []
    m2.tap_at(*TILE_XY[2]); m2.tick(4)
    expect(('navigator_back',) in m2.ops, f'Settings tile dismisses Control Center ({m2.ops})')
    m2.destroy()
    expect(not m2.bitmaps, 'custom tiles destroy frees bitmaps')


def page2_media_tests(ctx):
    """Horizontal swipe to Page 2: media transport, favorite, Play Mode disc live toggle, EQ/Sleep pills."""
    expect = ctx.expect
    m = LVCC(playing=True)
    m.open_cc()
    f_p1 = m.frame()

    # Horizontal swipe left (Page 1 -> Page 2)
    m.swipe(260, 40, 8, y=160)
    m.settle()
    f_p2 = m.frame()
    expect(f_p2 != f_p1, 'horizontal swipe transitions smoothly to Page 2')

    # Play/Pause button (VCC_SX=6 + VCC_M_PLAY_X=186 + 22 = 214, VCC_SY=6 + VCC_M_TR_Y=59 + 22 = 87)
    m.ops = []
    m.tap_at(214, 87); m.settle()
    expect(('playpause_quick_click',) in m.ops, f'Page 2 Play/Pause triggers playpause_quick_click ({m.ops})')

    # Next button (6 + 230 + 22 = 258, 87) and Prev button (6 + 142 + 22 = 170, 87)
    m.ops = []
    m.tap_at(258, 87); m.settle()
    m.tap_at(170, 87); m.settle()
    expect(('next_quick_click',) in m.ops and ('prev_quick_click',) in m.ops,
           f'Page 2 Next/Prev trigger stock skip handlers ({m.ops})')

    # Favorite star (6 + 254 + 16 = 276, 6 + 22 + 16 = 44)
    m.ops = []
    m.tap_at(276, 44); m.settle()
    expect(('addMyFav',) in m.ops, f'Page 2 Favorite star toggles myfav ({m.ops})')

    # Disc 0: Play Mode cycles live without dismissing (6 + 47 = 53, 6 + 179 = 185)
    m.ops = []
    m.tap_at(53, 185); m.settle()
    expect(('navigator_back',) not in m.ops and any(c[0] == 'write_int_config' and c[2:] == ('PLAYSET', 'PLAYMODE') for c in m.ops),
           f'Page 2 Play Mode disc cycles mode live ({m.ops})')

    # Pill 1: Sleep Timer dismisses Control Center (6 + 158 + 70 = 234, 6 + 217 + 33 = 256)
    m.ops = []
    m.tap_at(234, 256); m.tick(4)
    expect(('navigator_back',) in m.ops, f'Page 2 Sleep pill dismisses Control Center ({m.ops})')
    m.destroy()
    expect(not m.bitmaps, f'Page 2 destroy frees all bitmaps ({m.bitmaps})')

    # Radio LIVE label uses TR("LIVE") via lvcc_media.live_word (distinct rendered bar in en_US vs zh_CN vs fr_FR)
    def live_bar_frame(lang):
        mr = LVCC()
        mr.set_language(lang)
        for fn, val in (('mb_radio_active', 1), ('mb_radio_playing', 1), ('rd_running', 1), ('rd_state', 2)):
            mr.handlers[PSYMS[fn]] = (fn, val)
        orig = mr._hook

        def radio_hook(u, address, size, user):
            h = mr.handlers.get(address)
            if isinstance(h, tuple):
                u.reg_write(L.UC_MIPS_REG_V0, h[1])
                u.reg_write(L.UC_MIPS_REG_PC, u.reg_read(L.UC_MIPS_REG_RA))
                return
            orig(u, address, size, user)

        mr._hook = radio_hook
        mr.open_cc()
        mr.swipe(260, 40, 8, y=160); mr.settle()
        # LIVE bar region on Page 2: x = 6 + 130..286, y = 6 + 96..120
        raw = mr.frame()
        crop = b''.join(raw[(y * 320 + 136) * 4:(y * 320 + 292) * 4] for y in range(102, 126))
        mr.destroy()
        expect(not mr.bitmaps, f'radio LIVE ({lang}) destroy frees bitmaps')
        return crop

    bar_en = live_bar_frame('en_US')
    bar_zh = live_bar_frame('zh_CN')
    bar_fr = live_bar_frame('fr_FR')
    expect(bar_en != bar_zh and bar_en != bar_fr and bar_zh != bar_fr,
           'Page 2 Radio LIVE indicator renders translated TR("LIVE") across en_US / zh_CN / fr_FR')


def regression_tests(ctx):
    """Regressions: Light theme menu UAF, confirm dialog tap-through, and Control Center over Now Playing on Cover Flow/Subsonic/Home."""
    expect = ctx.expect
    import struct
    import pod_pages as PP

    # 1. Light theme pull-down over a page that built lvm (Settings) must clear mnu.scrim so lvm_shade() does not UAF
    ml = LVCC(light=True)
    r_set = ml.call(PSYMS['lvset_open'], a0=PP.SETTINGS_PAGE_INDEX, count=BIG)
    ml.settle()
    under_win = ml.window
    expect(r_set == 0 and ml.word(PSYMS['mnu'] + 252) != 0, 'Settings page builds lvm (mnu.scrim non-NULL)')
    cc_win = ml.alloc(0x80)
    ml.u.mem_write(cc_win, bytes(0x80))
    ml.setword(cc_win + 8, 320); ml.setword(cc_win + 12, 450)
    ml.windows['m1plus_lvgl'] = cc_win
    r_cc, _ = ml.open_cc()
    expect(r_cc == 0 and ml.is_open() == 1 and ml.word(PSYMS['mnu'] + 252) == 0
           and ml.call(PSYMS['lvm_shade'], count=100000) == 0
           and ml.call(PSYMS['lvm_moving'], count=100000) == 0,
           f'Light Control Center clears mnu.scrim on lvu_close and lvm_shade()==0 ({r_cc}, scrim={ml.word(PSYMS["mnu"] + 252):#x})')
    ml.call(PSYMS['lvh_on_destroy'], a0=cc_win, a1=0, count=20000000)
    ml.window = ml.top_main = under_win
    ml.call(PSYMS['lvh_on_destroy'], a0=under_win, a1=0, count=20000000)
    expect(not ml.bitmaps, f'Light theme UAF test frees all bitmaps ({ml.bitmaps})')

    # 2. Confirm dialog tap-through: evdev tap queued during pod_confirm_dialog & peq_ask must not hit underlying tiles
    mt = LVCC()
    mt.fs[L.PANEL] = b''
    mt.fs[L.SYNC] = b'1\n'
    mt.setword(mt.widgets['lv_view'] + 4, 30)

    def ev_tap(x, y):
        t0 = mt.us // 1000 + 4
        for at, evs in ((t0, ((3, 0, x), (3, 1, y + 30), (3, 24, 1))), (t0 + 24, ((3, 24, 0),))):
            mt.fs[L.PANEL] += b''.join(struct.pack('<IIHHi', at // 1000, at % 1000 * 1000, *e) for e in (*evs, (0, 0, 0)))

    mt.open_cc()
    # Inject a tap on TILE_XY[2] (Button Lock) while pod_confirm_dialog runs for Output PO->LO
    mt.on_confirm = lambda _m: ev_tap(*TILE_XY[2])
    ev_tap(*TILE_XY[5])
    mt.us += 40000
    mt.tick(6)
    expect(mt.u.mem_read(LINEOUT_FLAG, 1)[0] == 1 and mt.u.mem_read(KEY_LOCK_FLAG, 1)[0] == 0,
           f'evdev tap during pod_confirm_dialog does not tap through to Button Lock (LO={mt.u.mem_read(LINEOUT_FLAG, 1)[0]}, lock={mt.u.mem_read(KEY_LOCK_FLAG, 1)[0]})')
    # Also verify peq_ask() calls lvh_after_modal() and drains buffered evdev tap
    mt.on_confirm = lambda _m: ev_tap(*TILE_XY[2])
    mt.call(PSYMS['peq_ask'], a0=mt.cstr('Delete?'), count=BIG)
    mt.us += 40000
    mt.tick(6)
    expect(mt.u.mem_read(KEY_LOCK_FLAG, 1)[0] == 0,
           f'evdev tap during peq_ask does not tap through (lock={mt.u.mem_read(KEY_LOCK_FLAG, 1)[0]})')
    mt.destroy()
    expect(not mt.bitmaps, f'confirm tap-through test frees bitmaps ({mt.bitmaps})')

    # 3a. Control Center opens over Cover Flow while Now Playing is active
    cf_mod = sibling('lvcover')
    mc = cf_mod.LVCF(albums=6)
    mc.open_cf()
    mc.songs = [mc.showlist[0]]
    mc.play(mc.songs, 0)
    mc.reports(0)
    mc.tap_at(290, 25); mc.settle()
    expect(mc.call(PSYMS['lvp_on'], count=10000) == 1, 'Now Playing opens over Cover Flow')
    cc_win = mc.alloc(0x80)
    mc.u.mem_write(cc_win, bytes(0x80))
    mc.setword(cc_win + 8, 320); mc.setword(cc_win + 12, 450)
    mc.windows['m1plus_lvgl'] = cc_win
    mc.calls = []
    r_cc = mc.call(PSYMS['pd_open_dialog'], a0=mc.cstr('dialog/dropdown_dialog'), count=BIG)
    mc.top_main = cc_win
    mc.settle()
    expect(r_cc == 0 and mc.call(PSYMS['lvcc_is_open'], count=10000) == 1
           and ('navigator_to', 'dialog/dropdown_dialog') not in mc.calls,
           f'Control Center opens over Cover Flow + Now Playing ({r_cc})')
    mc.call(PSYMS['lvh_on_destroy'], a0=cc_win, a1=0, count=20000000)
    mc.window = mc.top_main = L.WIN
    mc.settle()
    expect(mc.call(PSYMS['lvp_on'], count=10000) == 1, 'Now Playing stays active after Control Center closes over Cover Flow')
    mc.destroy()
    expect(not mc.bitmaps, f'Cover Flow + NP + CC frees bitmaps ({mc.bitmaps})')

    # 3b. Control Center opens over Subsonic Root while Now Playing is active
    nd_mod = sibling('lvnd')
    mn = nd_mod.LVND(configured=True, wifi=4)
    mn.open_root()
    mn.songs = [mn.record(title='Moonlight', artist='Debussy', album='Suite', path='/mnt/mmc/m/1.flac', rid=1)]
    mn.play(mn.songs, 0)
    mn.reports(0)
    mn.tap_at(290, 25); mn.settle()
    expect(mn.call(PSYMS['lvp_on'], count=10000) == 1, 'Now Playing opens over Subsonic Root')
    cc_win = mn.alloc(0x80)
    mn.u.mem_write(cc_win, bytes(0x80))
    mn.setword(cc_win + 8, 320); mn.setword(cc_win + 12, 450)
    mn.windows['m1plus_lvgl'] = cc_win
    mn.calls = []
    r_cc = mn.call(PSYMS['pd_open_dialog'], a0=mn.cstr('dialog/dropdown_dialog'), count=BIG)
    mn.top_main = cc_win
    mn.settle()
    expect(r_cc == 0 and mn.call(PSYMS['lvcc_is_open'], count=10000) == 1
           and ('navigator_to', 'dialog/dropdown_dialog') not in mn.calls,
           f'Control Center opens over Subsonic Root + Now Playing ({r_cc})')
    mn.call(PSYMS['lvh_on_destroy'], a0=cc_win, a1=0, count=20000000)
    mn.window = mn.top_main = L.WIN
    mn.settle()
    expect(mn.call(PSYMS['lvp_on'], count=10000) == 1, 'Now Playing stays active after Control Center closes over Subsonic Root')
    mn.destroy()
    expect(not mn.bitmaps, f'Subsonic + NP + CC frees bitmaps ({mn.bitmaps})')

    # 3c. Control Center opens over LVGL Home while Now Playing is active
    hm_mod = sibling('lvhome')
    mh = hm_mod.shown()
    base_bmps = set(mh.bitmaps)
    home_fb = mh.word(PSYMS['lvh'] + 12)
    mh.tap_at(100, hm_mod.BAR_Y); mh.settle()
    expect(mh.up() == 1, 'Now Playing opens over LVGL Home')
    cc_win = mh.alloc(0x80)
    mh.u.mem_write(cc_win, bytes(0x80))
    mh.setword(cc_win + 8, 320); mh.setword(cc_win + 12, 450)
    mh.windows['m1plus_lvgl'] = cc_win
    mh.calls = []
    r_cc = mh.call(PSYMS['pd_open_dialog'], a0=mh.cstr('dialog/dropdown_dialog'), count=BIG)
    mh.top_main = cc_win
    mh.settle()
    expect(r_cc == 0 and mh.call(PSYMS['lvcc_is_open'], count=10000) == 1
           and ('navigator_to', 'dialog/dropdown_dialog') not in mh.calls,
           f'Control Center opens over LVGL Home + Now Playing ({r_cc})')
    mh.call(PSYMS['lvh_on_destroy'], a0=cc_win, a1=0, count=20000000)
    mh.window = mh.top_main = L.WIN
    mh.settle()
    expect(mh.up() == 1, 'Now Playing stays active after Control Center closes over LVGL Home')
    mh.destroy()
    expect(home_fb not in mh.bitmaps and set(mh.bitmaps) == base_bmps - {home_fb},
           f'Home + NP + CC frees all LVGL/CC bitmaps ({set(mh.bitmaps) - base_bmps})')

    # 4. Long-pressing Wi-Fi over an LVGL page waits for !lvh_unready() and opens LVGL Wi-Fi (not stock/AWTK fallback)
    mw = LVCC()
    r_set = mw.call(PSYMS['lvset_open'], a0=PP.SETTINGS_PAGE_INDEX, count=BIG)
    mw.settle()
    under_win = mw.window
    cc_win = mw.alloc(0x80)
    mw.u.mem_write(cc_win, bytes(0x80))
    mw.setword(cc_win + 8, 320); mw.setword(cc_win + 12, 450)
    mw.windows['m1plus_lvgl'] = cc_win
    r_cc, _ = mw.open_cc()
    expect(r_set == 0 and r_cc == 0 and mw.is_open() == 1, 'Control Center opens over LVGL Settings for Wi-Fi long-press')
    # Long-press Wi-Fi tile (>500 ms) -> dismisses Control Center and arms deferred PD_ACT_WIFI
    mw.ops = []
    mw.point('down', *TILE_XY[0])
    mw.tick(36)
    mw.point('up', *TILE_XY[0]); mw.tick(4)
    expect(('navigator_back',) in mw.ops, f'Wi-Fi long-press dismisses Control Center ({mw.ops})')
    # Destroy CC window: underlying LVGL Settings is restored asleep (lvh_unready() == 1)
    mw.call(PSYMS['lvh_on_destroy'], a0=cc_win, a1=0, count=20000000)
    mw.window = mw.top_main = under_win
    expect(mw.call(PSYMS['lvh_unready'], count=10000) == 1, 'underlying LVGL page is asleep right after CC destroy')
    # Early defer_cb tick while asleep must return RET_REPEAT and NOT fall back to stock/AWTK Wi-Fi
    mw.ops = []
    r_early = mw.call(PSYMS['lvcc_defer_cb'], a0=0, count=BIG)
    expect(r_early == O['RET_REPEAT'] and not mw.ops,
           f'lvcc_defer_cb waits while lvh_unready()==1 (ret={r_early}, ops={mw.ops})')
    # Wake underlying LVGL page via lvh_tick -> lvh_unready() becomes 0
    mw.tick(4)
    expect(mw.call(PSYMS['lvh_unready'], count=10000) == 0, 'underlying LVGL page wakes cleanly')
    # Next defer_cb tick opens LVGL Wi-Fi (m1plus_lvgl), NOT stock systemset/wifi_page or AWTK m1plus_wifi
    wifi_win = mw.alloc(0x80)
    mw.u.mem_write(wifi_win, bytes(0x80))
    mw.setword(wifi_win + 8, 320); mw.setword(wifi_win + 12, 450)
    mw.windows['m1plus_lvgl'] = wifi_win
    mw.ops = []
    r_done = mw.call(PSYMS['lvcc_defer_cb'], a0=0, count=BIG)
    mw.settle()
    expect(r_done == 0 and ('window_open', 'm1plus_lvgl') in mw.ops
           and ('navigator_to', 'systemset/wifi_page') not in mw.ops
           and ('window_open', 'm1plus_wifi') not in mw.ops
           and ('navigator_to', 'm1plus_wifi') not in mw.ops,
           f'Wi-Fi long-press opens LVGL Wi-Fi after wake without stock/AWTK fallback (ret={r_done}, ops={mw.ops})')
    mw.call(PSYMS['lvh_on_destroy'], a0=wifi_win, a1=0, count=20000000)
    mw.window = mw.top_main = under_win
    mw.call(PSYMS['lvh_on_destroy'], a0=under_win, a1=0, count=20000000)
    expect(not mw.bitmaps, f'Wi-Fi long-press over LVGL frees all bitmaps ({mw.bitmaps})')

    # 5. Control Center -> Up Next from a non-LVGL (stock) window opens standalone LVGL Queue instead of stock playqueue_dialog
    mq = LVCC(playing=True)
    mq.u.hook_add(UC_HOOK_CODE, lambda u, a, s, _: (u.reg_write(L.UC_MIPS_REG_V0, 1), u.reg_write(L.UC_MIPS_REG_PC, u.reg_read(L.UC_MIPS_REG_RA))),
                  begin=PSYMS['home_ready'], end=PSYMS['home_ready'])
    mq.open_cc()
    mq.swipe(260, 40, 8, y=160); mq.settle()
    # Disc 1 (Up Next): VCC_SX=6 + 118 = 124, VCC_SY=6 + 179 = 185
    mq.ops = []
    mq.tap_at(124, 185); mq.tick(4)
    expect(('navigator_back',) in mq.ops, f'Page 2 Up Next disc dismisses Control Center ({mq.ops})')
    mq.destroy()
    q_win = mq.alloc(0x80)
    mq.u.mem_write(q_win, bytes(0x80))
    mq.setword(q_win + 8, 320); mq.setword(q_win + 12, 450)
    mq.windows['m1plus_lvgl'] = q_win
    mq.ops = []
    expect(mq.fire_deferred() and ('window_open', 'm1plus_lvgl') in mq.ops
           and ('navigator_to', 'dialog/playqueue_dialog') not in mq.ops
           and mq.call(PSYMS['lyq_up'], count=10000) == 1,
           f'Control Center Up Next from stock window opens LVGL Queue ({mq.ops}, lyq_up={mq.call(PSYMS["lyq_up"], count=10000)})')
    mq.call(PSYMS['lvh_on_destroy'], a0=q_win, a1=0, count=20000000)
    expect(not mq.bitmaps, f'Control Center standalone Queue frees all bitmaps ({mq.bitmaps})')

    # 6. German and Russian Control Center tile captions render cleanly with adaptive font scaling
    for lang in ('de_DE', 'ru_RU'):
        ml2 = LVCC()
        ml2.set_language(lang)
        r_l, _ = ml2.open_cc()
        expect(r_l == 0 and ml2.is_open() == 1, f'Control Center renders captions cleanly in {lang}')
        ml2.destroy()
        expect(not ml2.bitmaps, f'{lang} Control Center frees bitmaps')

    # 7. Idle 500 ms poll does not redraw when nothing changed, and DOES redraw when state or in-place cover changes
    mi = LVCC(playing=True)
    mi.status = 0  # paused so playback timer doesn't advance
    mi.setword(D['COVER_SRC'][0], O['COVER_SRC_BUSY'])
    mi.open_cc()
    mi.swipe(260, 40, 8, y=160); mi.settle()
    # Two ticks per poll: tick 1 runs lvcc_work() after lvu_tick(), tick 2 renders any invalidation
    mi.us += 600_000
    mi.calls = []
    mi.tick(1); a1 = list(mi.areas); c1 = list(mi.calls)
    mi.tick(1); a2 = list(mi.areas); c2 = list(mi.calls)
    poll_opens = [c[1] for c in c1 + c2 if c[0] == 'open' and c[1] in (PD_FILE, LABELS_FILE)]
    expect(not a1 and not a2 and not poll_opens,
           f'idle 500 ms Control Center poll draws nothing and reads no tile/label config ({a1}, {a2}, {poll_opens})')
    mi.u.mem_write(WIFI_FLAG, b'\x01')
    mi.us += 600_000
    mi.tick(1); mi.tick(1)
    expect(bool(mi.areas), 'Control Center poll redraws when Wi-Fi state changes')
    mi.settle()
    # Returning to front re-reads Control Center config once
    mi.fs[LABELS_FILE] = b'0\n'
    mi.calls = []
    mi.call(PSYMS['lvcc_front'], count=BIG)
    front_opens = [c[1] for c in mi.calls if c[0] == 'open' and c[1] in (PD_FILE, LABELS_FILE)]
    expect(LABELS_FILE in front_opens, f'lvcc_front re-reads Control Center config ({front_opens})')
    # Late cover arrives in-place into the same lvcc.art.bmp while paused -> art_gen bumps and poll redraws
    mi.files['/tmp/coverpic.jpg'] = 1024
    mi.setword(D['COVER_SRC'][0], O['COVER_SRC_EMBEDDED'])
    mi.us += 600_000
    mi.tick(1); mi.tick(1)
    expect(bool(mi.areas), 'Control Center poll redraws when cover settles in-place while paused')
    mi.destroy()
    expect(not mi.bitmaps, f'idle poll Control Center frees bitmaps ({mi.bitmaps})')

    # 8. Active Favorite star on Control Center Page 2 uses accented np_fav when Accent != Neutral (and drop_cc_fav_on when Neutral)
    ma = LVCC(playing=True)
    ma.fs['/mnt/data/m1plus/appearance-accent'] = b'1\n'   # Red accent
    with Image.open(os.path.join(XX, 'np_fav.png')) as im:
        tinted = pod.palette.render_image('np_fav', im.convert('RGBA'), 'black', 'red')
        ma.images['np_fav'] = (*tinted.size, tinted.tobytes())
    ma.open_cc()
    ma.swipe(260, 40, 8, y=160); ma.settle()
    # Tap Favorite star at (6 + 254 + 16, 6 + 22 + 16) = (276, 44) to favourite the playing track
    ma.tap_at(276, 44); ma.settle()
    px_star = ma.px(276, 44)
    r_s, b_s = px_star & 0xff, (px_star >> 16) & 0xff
    expect(r_s > b_s + 80, f'Control Center active Favorite star renders accented np_fav ({px_star:#x})')
    ma.destroy()
    expect(not ma.bitmaps, f'accented Favorite star Control Center frees bitmaps ({ma.bitmaps})')


def over_stock_tests(ctx):
    """A stock page over LVGL Home: Control Center opens, again and again, and its close leaves the stock page, its status bar and what is open on Home alone."""
    expect = ctx.expect
    hm = sibling('lvhome')
    look = '/mnt/data/m1plus/appearance-'
    tinted = {hm.BACK: b'2\n', look + 'accent': b'1\n', look + 'tinted': b'1\n'}

    def window(m):
        win = m.alloc(0x80)
        m.u.mem_write(win, bytes(0x80))
        m.setword(win + 8, 320); m.setword(win + 12, 450)
        return win

    def on(m, name): return m.call(PSYMS[name], count=10000)

    for what, over_home in (('Home', None), ('Now Playing on Home', 'lvp_on'), ('an album on Home', 'lvt_on')):
        m = hm.shown(files=dict(tinted))
        home = m.top_main

        def front(win): m.window = m.top_main = m.top_window = win

        front(home)
        if over_home:
            m.tap_at(*((100, hm.BAR_Y) if over_home == 'lvp_on' else (57, 60))); m.settle()
            expect(on(m, over_home) == 1, f'{what} is open')
        expect(any(c & 0xffffff for c in m.bar_styles()), f'{what}: the bar of the page below has a colour of its own')
        before = set(m.bitmaps)
        stock = window(m)
        front(stock)
        m.tick(2)   # Home sees that it is covered
        for n in ('first', 'second'):
            m.windows['m1plus_lvgl'] = over = window(m)
            m.setword(DROPDOWN_STATE, 1)
            r = m.call(PSYMS['pd_open_dialog'], a0=m.cstr('dialog/dropdown_dialog'), count=BIG)
            expect(r == 0 and on(m, 'lvcc_is_open') == 1 and m.word(DROPDOWN_STATE) == 2,
                   f'{what}: the {n} pull over a stock page opens Control Center ({r}, state={m.word(DROPDOWN_STATE)})')
            front(over)
            m.settle()
            seen = len(m.bar_styles())
            m.call(PSYMS['lvh_on_destroy'], a0=over, a1=0, count=20000000)
            front(stock)
            m.tick(2)
            tail = m.bar_styles()[seen:]
            expect(m.word(DROPDOWN_STATE) == 0 and all(c & 0xffffff == 0 for c in tail),
                   f'{what}: the {n} close puts no colour of the page below on the bar ({[hex(c) for c in tail]})')
            expect(on(m, 'lvh_unready') == 0, f'{what}: asleep under a stock page keeps no action waiting')
        front(home)
        m.settle()
        expect(on(m, 'lvh_unready') == 0 and (not over_home or on(m, over_home) == 1),
               f'{what} is there again when the stock page closes')
        expect(len(m.bitmaps) == len(before), f'{what}: no bitmap left ({set(m.bitmaps) ^ before})')


def early_pull_tests(ctx):
    """A pull while the page in front is not up yet (Back to it just now) waits for it; stock's dialog only when it never comes up."""
    expect = ctx.expect
    import pod_pages as PP
    stock = ('navigator_to', 'dialog/dropdown_dialog')

    def window(m):
        win = m.alloc(0x80)
        m.u.mem_write(win, bytes(0x80))
        m.setword(win + 8, 320); m.setword(win + 12, 450)
        return win

    def pull(m):
        m.setword(DROPDOWN_STATE, 1); m.setword(PRESSDOWN_Y, 20)   # as on_wm_tsmove_fun does before the call
        m.ops = []
        return m.call(PSYMS['pd_open_dialog'], a0=m.cstr('dialog/dropdown_dialog'), count=BIG)

    def waiting(m): return any(fn == PSYMS['pd_wait_cb'] for fn, _ms in m.timers)

    def wait(m): return m.call(PSYMS['pd_wait_cb'], a0=0, count=BIG)

    def settings_asleep():
        """Settings in front again, LVGL not up: Control Center over it has just closed."""
        m = LVCC()
        assert m.call(PSYMS['lvset_open'], a0=PP.SETTINGS_PAGE_INDEX, count=BIG) == 0
        m.settle()
        under, over = m.window, window(m)
        m.windows['m1plus_lvgl'] = over
        m.open_cc()
        m.call(PSYMS['lvh_on_destroy'], a0=over, a1=0, count=20000000)
        m.window = m.top_main = under
        m.windows['m1plus_lvgl'] = window(m)
        m.timers = []
        return m, under

    def close(m, under):
        if m.is_open():
            m.call(PSYMS['lvh_on_destroy'], a0=m.windows['m1plus_lvgl'], a1=0, count=20000000)
            m.window = m.top_main = under
        m.call(PSYMS['lvh_on_destroy'], a0=under, a1=0, count=20000000)
        return not m.bitmaps

    # 1. Asleep: nothing opens at once, Control Center does once the page is up
    m, under = settings_asleep()
    r = pull(m)
    expect(m.call(PSYMS['lvh_unready'], count=10000) == 1 and r == 0 and stock not in m.ops and waiting(m) and not m.is_open(),
           f'a pull over a page that is not up waits, no stock dialog ({r}, {m.ops})')
    expect(wait(m) == O['RET_REPEAT'] and not m.is_open(), 'it keeps waiting while the page is asleep')
    m.tick(4)
    r = wait(m)
    expect(r != O['RET_REPEAT'] and m.is_open() == 1 and stock not in m.ops and m.word(DROPDOWN_STATE) == 2,
           f'Control Center opens once the page is up ({r}, {m.ops}, {m.word(DROPDOWN_STATE)})')
    expect(close(m, under), f'the wait leaves no bitmap ({m.bitmaps})')

    # 2. The page over it is still closing (lvh.leaving)
    m, under = LVCC(), None
    m.call(PSYMS['lvset_open'], a0=PP.SETTINGS_PAGE_INDEX, count=BIG); m.settle()
    under = m.window
    m.call(PSYMS['lvh_back'], count=BIG)
    m.timers = []
    r = pull(m)
    expect(r == 0 and stock not in m.ops and waiting(m), f'a pull while a page closes waits ({r}, {m.ops})')
    m.call(PSYMS['lvh_on_destroy'], a0=under, a1=0, count=20000000)
    m.window = m.top_main = m.windows['m1plus_lvgl'] = window(m)
    wait(m)
    expect(m.is_open() == 1 and stock not in m.ops, f'and opens Control Center when it is gone ({m.ops})')
    m.destroy()

    # 3. The lock page came meanwhile: the pull is dropped and the next one is not blocked
    m, under = settings_asleep()
    pull(m); m.tick(4)
    m.setword(D['LOCK_PAGEFLAG'][0], 1)
    wait(m)
    expect(not m.is_open() and stock not in m.ops and m.word(DROPDOWN_STATE) == 0, f'the lock page drops the pull ({m.ops})')
    m.setword(D['LOCK_PAGEFLAG'][0], 0)
    close(m, under)

    # 4. A page that never comes up: the wait ends, the next pull is stock's
    m, under = settings_asleep()
    pull(m)
    n = 0
    while wait(m) == O['RET_REPEAT'] and n < 200: n += 1
    expect(20 < n < 200 and stock not in m.ops and m.word(DROPDOWN_STATE) == 0, f'the wait is bounded ({n}, {m.ops})')
    m.timers = []
    pull(m)
    expect(stock in m.ops and not waiting(m), f'then the next pull opens the stock dialog ({m.ops})')
    close(m, under)

    # 5. The page comes up after the wait has ended: an early pull much later waits again
    m, under = settings_asleep()
    pull(m)
    while wait(m) == O['RET_REPEAT']: pass
    m.tick(4)
    m.us += 20 * 1000000
    m.call(PSYMS['lvh_back'], count=BIG)
    m.timers = []
    pull(m)
    expect(stock not in m.ops and waiting(m), f'an old wait that ran out sends no later pull to the stock dialog ({m.ops})')

    # 6. A computer took the card meanwhile: the pull is dropped, as on_wm_tsmove_fun refuses it
    m, under = settings_asleep()
    pull(m); m.tick(4)
    m.setword(D['POWER_USBSTATE'][0], 2)
    wait(m)
    expect(not m.is_open() and stock not in m.ops and m.word(DROPDOWN_STATE) == 0, f'USB storage drops the pull ({m.ops})')
    m.setword(D['POWER_USBSTATE'][0], 0)
    close(m, under)

    # 7. A row menu is open on the page in front: Control Center opens over it
    m = L.album_shown(); m.settle(); m.tick(20)
    m.tap_at(290, O['AH_HDR_H'] + O['AB_ROW_H'] + 20); m.tick(20)
    expect(m.call(PSYMS['lvt_menu'], count=10000) == 1, "a track's row menu is open")
    m.windows['m1plus_lvgl'] = window(m)
    m.calls = []
    r = m.call(PSYMS['pd_open_dialog'], a0=m.cstr('dialog/dropdown_dialog'), count=BIG)
    expect(r == 0 and stock not in m.calls and m.call(PSYMS['lvcc_is_open'], count=10000) == 1,
           f'a pull over a row menu opens Control Center, not the stock dialog ({r})')


def theme_toggle_tests(ctx):
    """Dark Mode tile ('g'): the other tiles' disc, in-place Dark <-> Light switch while Control Center stays open,
    Auto override, live LVGL relight, and underlying LVGL page wake in new theme."""
    expect = ctx.expect
    import pod_pages as PP

    # 1. Start in Dark mode with the Dark Mode tile ('g') in slot 0 -> tap toggles to Light in place
    m = LVCC(light=False, tiles=b'g1234567\n')
    m.open_cc()
    expect(m.is_open() == 1 and m.call(PSYMS['pal_light'], count=10000) == 0, 'starts in Dark mode with CC open')
    expect(m.call(PSYMS['lvcc_scrim_opa'], count=10000) == 112, 'Dark scrim opacity is 112')
    f_dark = m.frame()
    # The disc is the other switches' (AirPlay, 'c', in the same slot; lit in Dark): the same pixels on its rim and outside it, no other shape
    def rim(f): return [f[(y * 320 + x) * 4:(y * 320 + x) * 4 + 4] for y in range(TILE_XY[0][1] - 32, TILE_XY[0][1] + 29) for x in range(TILE_XY[0][0] - 36, TILE_XY[0][0] + 37)
                        if (x - TILE_XY[0][0]) ** 2 + (y - TILE_XY[0][1]) ** 2 > 20 ** 2]
    def beside(on):
        o = LVCC(light=not on, tiles=b'c1234567\n'); o.u.mem_write(AIRPLAY_FLAG, bytes([on])); o.open_cc(); f = o.frame(); o.destroy()
        return rim(f)
    expect(rim(f_dark) == beside(True) and m.px(TILE_XY[0][0], TILE_XY[0][1] - 24) & 0xffffff == 0xffffff, 'Dark: the tile is lit, with the disc of a lit AirPlay tile')

    # Tap it -> switches to Light mode immediately while keeping Control Center open
    m.ops = []
    m.tap_at(*TILE_XY[0])
    m.settle()
    expect(m.is_open() == 1 and ('navigator_back',) not in m.ops,
           f'the Dark Mode tile keeps Control Center open ({m.is_open()}, {m.ops})')
    expect(m.call(PSYMS['pal_light'], count=10000) == 1 and m.fs.get(BG_FILE) == b'2\n',
           f'Dark -> Light saves BG_FILE=2 and flips pal_light() ({m.fs.get(BG_FILE)})')
    expect(m.call(PSYMS['lvcc_scrim_opa'], count=10000) == 64,
           f'Live relight updates scrim opacity to Light 64 ({m.call(PSYMS["lvcc_scrim_opa"], count=10000)})')
    f_light = m.frame()
    expect(f_light != f_dark, 'Control Center is drawn in the Light theme')
    expect(rim(f_light) == beside(False), 'Light: the tile is not lit, with the disc of an unlit AirPlay tile')

    # Tap again -> toggles Light -> Dark in place
    m.tap_at(*TILE_XY[0])
    m.settle()
    expect(m.is_open() == 1 and m.call(PSYMS['pal_light'], count=10000) == 0 and m.fs.get(BG_FILE) == b'0\n',
           f'Light -> Dark saves BG_FILE=0 and flips pal_light() ({m.fs.get(BG_FILE)})')
    expect(m.call(PSYMS['lvcc_scrim_opa'], count=10000) == 112, 'scrim opacity returns to Dark 112')
    m.destroy()
    expect(not m.bitmaps, f'in-place theme toggles leak no bitmaps ({m.bitmaps})')

    # 2. From Auto mode (BG_FILE == 3): tapping overrides Auto to the opposite explicit theme
    ma = LVCC(light=False, tiles=b'g1234567\n')
    ma.fs[BG_FILE] = b'3\n'
    ma.open_cc()
    was_light = ma.call(PSYMS['pal_light'], count=10000)
    expect(ma.call(PSYMS['pal_bg_mode'], count=10000) == 3, 'starts in Auto mode')
    ma.tap_at(*TILE_XY[0])
    ma.settle()
    want_mode, want_bytes = (0, b'0\n') if was_light else (2, b'2\n')
    expect(ma.call(PSYMS['pal_bg_mode'], count=10000) == want_mode
           and ma.call(PSYMS['pal_light'], count=10000) == (0 if was_light else 1)
           and ma.fs.get(BG_FILE) == want_bytes,
           f'tapping from Auto switches to opposite explicit theme ({ma.fs.get(BG_FILE)}, was_light={was_light})')
    ma.destroy()
    expect(not ma.bitmaps, 'Auto override teardown frees bitmaps')

    # 3. Over an LVGL page (Settings): toggle Dark -> Light inside CC, dismiss CC -> Settings wakes in Light with clean teardown
    mo = under_cc(L.LVN(), tiles=b'g1234567\n')
    r_set = mo.call(PSYMS['lvset_open'], a0=PP.SETTINGS_PAGE_INDEX, count=BIG)
    mo.settle()
    under_win = mo.window
    bg_before = mo.px(160, 420)
    cc_over(mo)
    expect(r_set == 0 and mo.call(PSYMS['lvcc_is_open'], count=10000) == 1, 'CC opens over Dark Settings')
    mo.tap_at(*TILE_XY[0])
    mo.settle()
    expect(light_on(mo) == 1 and mo.call(PSYMS['lvcc_is_open'], count=10000) == 1, 'toggles Dark -> Light while over Settings')
    cc_leave(mo, under_win)
    mo.settle()
    for _ in range(30):
        mo.us += 16000
        mo.tick(1)
    bg_after = mo.px(160, 420)
    expect((bg_before & 0xff) < 40 and (bg_after & 0xff) > 200,
           f'underlying Settings wakes in Light theme after CC closes (before={bg_before:#x}, after={bg_after:#x})')
    mo.call(PSYMS['lvh_on_destroy'], a0=under_win, a1=0, count=20000000)
    expect(not mo.bitmaps, f'overlay + theme-changed wake teardown frees all bitmaps ({mo.bitmaps})')


LUMA = lambda c: (299 * (c & 255) + 587 * (c >> 8 & 255) + 114 * (c >> 16 & 255)) // 1000
FLAT = lambda c: [c >> s & 255 for s in (0, 8, 16)]


def under_cc(m, tiles=b'g1234567\n'):
    """m (any LVGL page's machine), ready for Control Center over it: the tiles, their art and what a theme change calls."""
    base = m._hook

    def hook(u, address, size, user):
        name = m.handlers.get(address, '')
        if name not in IMAGE_STUBS: return base(u, address, size, user)
        u.reg_write(L.UC_MIPS_REG_V0, 1 if name == 'image_manager' else 0)
        u.reg_write(L.UC_MIPS_REG_PC, u.reg_read(L.UC_MIPS_REG_RA))

    m._hook = hook
    m.fs[PD_FILE] = tiles
    m.setword(LIGHTNESS, 50)
    for p in os.listdir(XX):
        if p.startswith('drop_') and p.endswith('.png'):
            with Image.open(os.path.join(XX, p)) as im: m.images.setdefault(p[:-4], (*im.size, im.convert('RGBA').tobytes()))
    return m


def tile(rgb): return (16, 16, bytes((*rgb, 255)) * 256)   # p_default as patch/palette.c hands it out in one theme


def light_on(m): return m.call(PSYMS['pal_light'], count=10000)


def cc_over(m):
    """Control Center over the page in front, at rest; the page's window."""
    under, win = m.top_main, m.alloc(0x80)
    m.u.mem_write(win, bytes(0x80))
    m.setword(win + 8, 320); m.setword(win + 12, 450)
    m.windows['m1plus_lvgl'] = win
    r = m.call(PSYMS['pd_open_dialog'], a0=m.cstr('dialog/dropdown_dialog'), count=BIG)
    assert r == 0 and m.call(PSYMS['lvcc_is_open'], count=10000) == 1, f'Control Center did not open ({r})'
    m.window = m.top_main = win
    m.settle()
    return under


def cc_leave(m, under):
    """A tap beside the tiles closes it as on the device: its scrim goes first, then its window; the page below is not awake yet."""
    win = m.top_main
    m.tap_at(160, 440)
    for _ in range(80):
        if any(c[0] == 'navigator_back' for c in m.calls): break
        m.tick()
    m.call(PSYMS['lvh_on_destroy'], a0=win, a1=0, count=20000000)
    m.window = m.top_main = under


def toggle_under(m):
    """Control Center over the page, its Dark Mode tile tapped, closed again."""
    under = cc_over(m)
    m.tap_at(*TILE_XY[0]); m.settle()
    cc_leave(m, under)


def bar_shown(m):
    """The status bar's colour on the screen, 0xBBGGRR: what its paint puts under the icons (patch/common.c bar_under_paint), else its own colour through the palette;
    -1 for the stock colour it fills in while the strip belongs to a window that is gone."""
    hook = m.bound.get((m.bar, O['EVT_BEFORE_PAINT']))
    if hook:
        e = m.alloc(0x40); m.u.mem_write(e, bytes(0x40)); m.setword(e + O['EVENT_PAINT_CANVAS'], 0x22000000)
        m.fills.clear()
        m.call(hook[0], a0=hook[1], a1=e, count=400000)
        if m.fills: return -1
        put = [c[1] for c in m.calls if c[0] == 'canvas_draw_image']
        if put: return m.word(m.bitmaps[put[-1]][0] + (15 * 320 + 160) * 4) & 0xffffff
    c = (m.bar_styles() or [0])[-1]
    rgb = pod.palette.map_colour((*FLAT(c), 255), 'light' if light_on(m) else 'black', 'neutral')[:3]
    return rgb[0] | rgb[1] << 8 | rgb[2] << 16


def bar_way(m, n=40):
    """The status bar as the page below comes to the front, a colour a tick."""
    way = [bar_shown(m)]
    for _ in range(n): m.tick(); way.append(bar_shown(m))
    return way


def theme_bar_tests(ctx):
    """Appearance over a page with a colour of its own: the status bar has the new theme's colour at once, and goes to the page's without a flash or a jump."""
    expect = ctx.expect
    hx = lambda way: [hex(c) for c in way]
    mix = sibling('lvmix')
    import pod_pages as PP

    def settings():
        m = L.LVN(); assert m.call(PSYMS['lvset_open'], a0=PP.SETTINGS_PAGE_INDEX, count=BIG) == 0
        m.settle(); return m

    for what, make in (('Settings', settings), ('an album', lambda: L.LVN().album()), ('Now Playing', L.playing), ('Daily Mix', mix.LMX)):
        m = under_cc(make())
        m.settle()
        dark = bar_shown(m)
        expect(LUMA(dark) < 100, f'{what}: a dark bar to begin with ({dark:#x})')
        under = cc_over(m)
        m.tap_at(*TILE_XY[0]); m.settle()
        now = bar_shown(m)
        floor = 130 if what == 'Now Playing' else 150   # (its own strip of the cover, under the scrim)
        expect(light_on(m) == 1 and LUMA(now) >= floor, f'{what}: the bar is light under the dark clock while Control Center is open ({now:#x})')
        cc_leave(m, under)
        way = bar_way(m)
        end = way[-1]
        expect(-1 not in way, f'{what}: the bar is never left to the closed window ({hx(way)})')
        expect(min(map(LUMA, way)) >= 135, f'{what}: and never dark again ({hx(way)})')
        far = lambda c: max(abs(a - b) for a, b in zip(FLAT(c), FLAT(end)))
        steps = [max(abs(a - b) for a, b in zip(FLAT(p), FLAT(q))) for p, q in zip(way, way[1:])]
        if what != 'Daily Mix':   # (its strip comes whole, as when it opens)
            expect(max(steps) <= 48 and all(far(b) <= far(a) + 6 for a, b in zip(way, way[1:])),
                   f"{what}: it goes to the page's colour by steps, never back ({steps}, {hx(way)})")
        # and back: the old colour is the page's own again
        toggle_under(m); way = bar_way(m)
        expect(light_on(m) == 0 and -1 not in way and max(map(LUMA, way)) < 100, f'{what}: Light -> Dark, a dark bar all the way ({hx(way)})')
        expect(max(abs(a - b) for a, b in zip(FLAT(way[-1]), FLAT(dark))) <= 6, f'{what}: the colour it had ({way[-1]:#x}, {dark:#x})')

    # There and back while it is open: the page's own colour is good again
    m = under_cc(L.LVN().album()); own = bar_shown(m)
    under = cc_over(m); first = bar_shown(m)
    m.tap_at(*TILE_XY[0]); m.settle(); m.tap_at(*TILE_XY[0]); m.settle()
    expect(bar_shown(m) == first, f'Dark -> Light -> Dark in place: the bar as it was ({bar_shown(m):#x}, {first:#x})')
    cc_leave(m, under); way = bar_way(m)
    expect(way[-1] == own and light_on(m) == 0, f'and the page is not touched ({hx(way)}, {own:#x})')


def theme_mode_tests(ctx):
    """Appearance over a display mode that lies over Now Playing: what a pull uncovers is in the new theme too (patch/pagepull.c pgp_refresh)."""
    for name in ('vinyl', 'vu', 'tape'):
        m, below = L.over_playing(name); m.tick(90); under_cc(m)
        fs_win, was = m.top_main, below()
        for light in (1, 0):
            toggle_under(m); m.tick(120); f = below(); n = len(m.redrawn); m.tick(120)
            ctx.expect(light_on(m) == light and n == 2 - light and len(m.redrawn) == n, f'{name}: drawn again once for the theme ({n}, {len(m.redrawn)})')
            lum = LUMA(struct.unpack_from('<I', f, (440 * 320 + 4) * 4)[0])
            ctx.expect(lum > 140 if light else lum < 100, f'{name}: Now Playing under it is {"light" if light else "dark"} ({lum})')
            if light: lit = f
        ctx.expect(f == was, f'{name}: and back as it was')
        toggle_under(m); m.tick(120); f = below(); m.top_main = m.window = L.WIN
        m.call(PSYMS['lvh_on_destroy'], a0=fs_win, a1=0, count=20000000); way = bar_way(m, 60); m.settle()
        ctx.expect(m.up() and m.frame()[:320 * 330 * 4] == f[:320 * 330 * 4] and f == lit, f'{name}: Now Playing comes back as it was uncovered')
        ctx.expect(-1 not in way and min(map(LUMA, way)) >= 130, f'{name}: with a light status bar all the way ({[hex(c) for c in way[:6]]})')
        m.destroy(); ctx.expect(not m.bitmaps, f'{name}: every bitmap is freed')


def theme_tile_tests(ctx):
    """Appearance and the no-cover tile: every picture of it on the screen or under Control Center is the new theme's."""
    expect = ctx.expect
    DARK, LIGHT = (40, 44, 48), (200, 204, 208)
    want = {n: rgb[0] | rgb[1] << 8 | rgb[2] << 16 | 0xff000000 for n, rgb in (('dark', DARK), ('light', LIGHT))}

    def flip(m):
        m.images['p_default'] = tile(LIGHT)
        toggle_under(m); m.tick(40); m.settle()

    # Control Center's own cover
    m = LVCC(playing=True, tiles=b'g1234567\n')
    m.images['p_default'] = tile(DARK); m.load_image = 0
    m.open_cc()
    m.swipe(260, 40, 8, y=160); m.settle()
    was = m.px(70, 70)
    m.swipe(40, 260, 8, y=160); m.settle()
    m.images['p_default'] = tile(LIGHT)
    m.tap_at(*TILE_XY[0]); m.settle()
    m.swipe(260, 40, 8, y=160); m.settle()
    expect(was == want['dark'] and m.px(70, 70) == want['light'], f'Control Center page 2 ({was:#x}, {m.px(70, 70):#x})')
    m.destroy(); expect(not m.bitmaps, 'and nothing is left')

    # Now Playing
    m = L.LVN(); m.images['p_default'] = tile(DARK); m.album()
    m.setword(D['COVER_SRC'][0], 0)   # (demo found none)
    m.tap_at(120, L.NP_ROW); m.settle(); m.play(m.songs, 1); m.status, m.pt = 2, (0, 200, 1); m.tick(400); m.settle()
    was = m.px(160, 160); under_cc(m); flip(m)
    expect(m.up() == 1 and was == want['dark'] and m.px(160, 160) == want['light'], f'Now Playing without a cover ({was:#x}, {m.px(160, 160):#x})')

    # Cover Flow
    cf = sibling('lvcover')
    m = cf.LVCF(albums=6)
    for p in [p for p in m.images if p.startswith('file://')]: m.images.pop(p)
    m.images['p_default'] = tile(DARK); m.open_cf()
    was = m.px(160, 150)
    under_cc(m); flip(m)
    expect(was == want['dark'] and m.px(160, 150) == want['light'], f'Cover Flow, an album without a cover ({was:#x}, {m.px(160, 150):#x})')

    # Audiobooks: a book's page, and the shelf's cover
    bk = sibling('lvbooks')
    m = bk.machine(); m.images['p_default'] = tile(DARK); m.load_image = 0
    assert m.call(PSYMS['books_open'], count=BIG) == 0
    m.settle(); m.row('Gamma'); m.settle()
    spot = next(((x, y) for y in range(60, 220, 8) for x in range(20, 300, 8) if m.px(x, y) == want['dark']), None)
    under_cc(m); flip(m)
    expect(m.level() == 1 and spot and m.px(*spot) == want['light'], f"a book's page ({spot}, {spot and hex(m.px(*spot))})")

    # Podcasts: a show's and an episode's head; on Auto's turn too, with the page in front
    po = sibling('lvpods')
    find = lambda m: next(((x, y) for y in range(60, 260, 8) for x in range(20, 300, 8) if m.px(x, y) == want['dark']), None)
    for name, row in (("a podcast show's head", None), ("an episode's head", 'Bravo 1')):
        m = po.machine(); m.images['p_default'] = tile(DARK); po.open_show(m)
        if row: m.act(po.OPEN, m.row(row)); m.settle()
        spot = find(m); under_cc(m); flip(m)
        expect(spot and m.px(*spot) == want['light'], f'{name} without a cover ({spot}, {spot and hex(m.px(*spot))})')
    m.images['p_default'] = tile(DARK); m.call(PSYMS['pal_bg_set'], a0=0, count=BIG); m.tick(40); m.settle()
    expect(m.px(*spot) == want['dark'], f'and as the theme turns in front ({m.px(*spot):#x})')

    # A playlist whose songs have no covers
    m = sibling('lvgl').LVG()
    for p in [p for p in m.images if p.startswith('file://')]: m.images.pop(p)
    m.images['p_default'] = tile(DARK); m.playlist()
    spot = find(m); under_cc(m); flip(m)
    expect(spot and m.px(*spot) == want['light'], f"a playlist's head without covers ({spot}, {spot and hex(m.px(*spot))})")

    # Empty Now Playing (Not Playing): lvp.small holds p_default
    m = L.LVN(); m.images['p_default'] = tile(DARK); m.open(); m.settle()
    assert m.call(PSYMS['lvp_now'], a0=m.window, a1=0xffffffff, count=BIG) == 1
    m.settle()
    spot = find(m); under_cc(m); flip(m)
    expect(m.up() == 1 and spot and m.px(*spot) == want['light'], f'empty Now Playing ({spot}, {spot and hex(m.px(*spot))})')
    m.images['p_default'] = tile(DARK); m.call(PSYMS['pal_bg_set'], a0=0, count=BIG); m.tick(40); m.settle()
    expect(m.px(*spot) == want['dark'], f'empty Now Playing on Auto turn in front ({m.px(*spot):#x})')

    # Home's mini player without a cover
    lh = sibling('lvhome')
    m = lh.LVH(start=False)
    for p in [p for p in m.images if p.startswith('file://')]: m.images.pop(p)
    m.images['p_default'] = tile(DARK); m.start()
    m.call(PSYMS['homecover_home_stop'], count=BIG); m.settle()
    art_x, art_y = O['MB_X'] + O['MB_ART_X'] + 12, O['MB_Y'] + O['MB_ART_Y'] + 12
    was = m.px(art_x, art_y)
    under_cc(m); flip(m)
    expect(was == want['dark'] and m.px(art_x, art_y) == want['light'],
           f"Home's mini player without a cover ({was:#x}, {m.px(art_x, art_y):#x})")
    m.images['p_default'] = tile(DARK); m.call(PSYMS['pal_bg_set'], a0=0, count=BIG); m.modules(); m.tick(40); m.settle()
    expect(m.px(art_x, art_y) == want['dark'], f"Home's mini player on Auto turn in front ({m.px(art_x, art_y):#x})")

    # Song Info without a cover
    ex = sibling('lvextra_pages'); SI = sibling('songinfo')
    path = '/mnt/mmc/Music/NoCover/01 Track.flac'
    m = ex.LVEX(); m.images['p_default'] = tile(DARK)
    m.fs[path] = SI.flac(rate=44100, bits=16, total=44100 * 180); m.files[path] = 10_000_000
    rec = m.record(path=path, title='Track', artist='Artist', album='Album')
    assert m.call(PSYMS['lvsonginfo_open'], a0=rec, count=BIG) == 0
    m.settle()
    was = m.px(64, 108); under_cc(m); flip(m)
    expect(was == want['dark'] and m.px(64, 108) == want['light'], f'Song Info without a cover ({was:#x}, {m.px(64, 108):#x})')
    m.images['p_default'] = tile(DARK); m.call(PSYMS['pal_bg_set'], a0=0, count=BIG); m.tick(40); m.settle()
    expect(m.px(64, 108) == want['dark'], f'Song Info on Auto turn in front ({m.px(64, 108):#x})')

    # Playlist Cover (Albums thumbnail without covers)
    m = ex.LVEX(); m.images['p_default'] = tile(DARK)
    assert m.call(PSYMS['lvplcover_open'], a0=9, a1=m.cstr('Empty List'), a2=0, a3=0, count=BIG) == 0
    m.tick(18); m.settle()
    spot = find(m); under_cc(m); flip(m)
    expect(spot and m.px(*spot) == want['light'], f'Playlist Cover without covers ({spot}, {spot and hex(m.px(*spot))})')
    m.images['p_default'] = tile(DARK); m.call(PSYMS['pal_bg_set'], a0=0, count=BIG); m.tick(40); m.settle()
    expect(m.px(*spot) == want['dark'], f'Playlist Cover on Auto turn in front ({m.px(*spot):#x})')


def theme_stack_tests(ctx):
    """Stacked pages & morph return after theme switch:
    1. Albums -> Radio -> CC Light -> Back button: zero-copy fade.old adopts Radio's bitmap, never flashes stale black.
    2. Albums -> Radio -> CC Light -> left-edge drag commit at x=278: keeps gesture offset instead of snapping back to x=0.
    3. Cover Flow -> Album Detail (hero morph) -> CC Light -> Back: stale morph disabled, never flashes black Cover Flow."""
    expect = ctx.expect

    def open_dark_stack():
        m = under_cc(L.LVS())
        m.settle()
        alb_win = m.window
        alb_bmp = m.word(PSYMS['lvh'] + 12)
        expect(LUMA(m.px(160, 420)) < 40, f'Albums starts dark ({m.px(160, 420):#x})')
        assert m.above() == 0
        m.window = m.OVER
        m.settle()
        rad_bmp = m.word(PSYMS['lvh'] + 12)
        under = cc_over(m)
        t_cc = m.us // 1000 + 4
        tx, ty = TILE_XY[0]
        m.report(t_cc, (3, 0, tx), (3, 1, ty + 30), (3, 24, 1), (3, 24, 0))
        m.tick(us=12000); m.tick(us=48000); m.settle()
        cc_leave(m, under); m.tick(40); m.settle()
        expect(light_on(m) == 1 and LUMA(m.px(160, 420)) > 200, f'Radio wakes in Light ({light_on(m)}, {m.px(160, 420):#x})')
        return m, alb_win, alb_bmp, rad_bmp

    # 1. Left-edge drag cancel + Back button tap (zero-copy fade.old adoption)
    m, alb_win, alb_bmp, rad_bmp = open_dark_stack()
    t0 = m.us // 1000 + 4
    for i, x in enumerate((4, 30, 80, 140)):
        m.report(t0 + 12 * i, (3, 0, x), (3, 1, 200), *([(3, 24, 1), (3, 24, 0)] if not i else [(3, 24, 1)] if i == 1 else []))
        m.tick(us=12000)
    m.fills = []
    put = m.painted(m.OVER)
    expect(len(put) == 1 and put[0][0] != alb_bmp and put[0][2] > 100
           and any(LUMA(c & 0xffffff) > 200 and w == put[0][2] for c, x, y, w, h in m.fills),
           f'left-edge drag over stale Dark Albums fills exposed strip with Light paper, not stale bitmap (put={put}, fills={[(hex(c), x, y, w, h) for c, x, y, w, h in m.fills]})')
    # Cancel drag back to Radio
    m.report(t0 + 60, (3, 0, 20), (3, 1, 200))
    m.tick(us=12000)
    m.report(t0 + 72, (3, 24, 0))
    m.tick(40); m.settle()

    # Go Back from Radio -> Albums: must adopt rad_bmp directly as fade.old (strict zero-copy check)
    m.call(PSYMS['lvh_back'], count=BIG)
    m.leave()
    m.window = m.top_main = alb_win
    pre = m.painted(alb_win)
    expect(len(pre) == 1 and pre[0][0] == rad_bmp,
           f'Back adopts Radio bitmap directly as fade.old without copying (painted={pre}, rad_bmp={rad_bmp}, alb_bmp={alb_bmp})')
    fade_old_px = m.word(m.bitmaps[pre[0][0]][0] + (420 * 320 + 160) * 4)
    expect(LUMA(fade_old_px) > 200, f'adopted fade.old holds Light outgoing frame ({fade_old_px:#x})')
    m.tick(2)
    expect(LUMA(m.px(160, 420)) > 200, f'Albums wakes immediately in Light mode ({m.px(160, 420):#x})')
    for _ in range(30):
        m.us += 16000
        m.tick(1)
    expect(LUMA(m.px(160, 420)) > 200, f'Albums stays Light after crossfade ({m.px(160, 420):#x})')
    m.call(PSYMS['lvh_on_destroy'], a0=alb_win, a1=0, count=20000000)
    expect(not m.bitmaps, f'stacked back transition leaks no bitmaps ({m.bitmaps})')

    # 2. Left-edge drag COMMITTED past threshold (x=278 -> only ~42 px visible): keeps gesture offset, never snaps back to x=0
    m, alb_win, alb_bmp, rad_bmp = open_dark_stack()
    t0 = m.us // 1000 + 4
    xs = (4, 60, 140, 220, 278)
    for i, x in enumerate(xs):
        m.report(t0 + 12 * i, (3, 0, x), (3, 1, 200), *([(3, 24, 1), (3, 24, 0)] if not i else [(3, 24, 1)] if i == 1 else []))
        m.tick(us=12000)
    m.report(t0 + 12 * len(xs), (3, 24, 0))
    m.tick(us=12000)
    m.leave()
    m.window = m.top_main = alb_win
    post = m.painted(alb_win)
    # Must continue sliding rad_bmp off from x>=240 over Light-filled alb_bmp (never jump back to x=0, width=320)
    ghost_put = [p for p in post if p[0] == rad_bmp]
    expect(len(ghost_put) == 1 and ghost_put[0][2] >= 240 and ghost_put[0][3] <= 80,
           f'committed left-edge drag preserves slide offset instead of snapping to full screen (post={post}, rad_bmp={rad_bmp})')
    expect(LUMA(m.px(40, 420)) > 200, f'exposed lower bitmap under continuing slide is Light paper, not stale black ({m.px(40, 420):#x})')
    for _ in range(40):
        m.us += 16000
        m.tick(1)
    expect(LUMA(m.px(160, 420)) > 200, f'Albums wakes in Light after committed drag slide completes ({m.px(160, 420):#x})')
    m.call(PSYMS['lvh_on_destroy'], a0=alb_win, a1=0, count=20000000)
    expect(not m.bitmaps, f'committed drag back leaks no bitmaps ({m.bitmaps})')

    # 3. Cover Flow -> Album Detail (cross-window hero morph) -> CC Light -> Back: stale morph disabled, never flashes black
    cf = sibling('lvcover')
    m = under_cc(cf.LVCF(albums=6))
    m.open_cf()
    cf_win = m.window
    expect(LUMA(m.px(160, 420)) < 40, f'Cover Flow starts dark ({m.px(160, 420):#x})')
    # Real LVGL Album Detail open over Cover Flow -> armed with cross-window hero morph
    m.handlers.pop(PSYMS['cc_open_album'], None)
    det_win = 0x24311000
    m.windows['m1plus_lvgl'] = det_win
    calls = m.tap_at(160, 200)
    m.window = m.top_main = det_win
    m.settle()
    expect(('window_open', 'm1plus_lvgl') in calls and m.call(PSYMS['lvu_morphed'], count=50000) == 1,
           f'Album Detail opened over Cover Flow with hero morph ({calls})')
    # Open Control Center over Album Detail, switch Dark -> Light, dismiss CC -> Album Detail wakes in Light (stale morph cleared)
    toggle_under(m); m.tick(40); m.settle()
    expect(light_on(m) == 1 and m.call(PSYMS['lvu_morphed'], count=50000) == 0,
           f'Album Detail woke in Light with stale hero morph disabled ({light_on(m)})')
    # Tap Back on Album Detail -> must NOT morph back over stale dark Cover Flow snapshot
    m.calls = []
    m.point('down', 28, 25); m.tick(3); m.point('up', 28, 25)
    min_luma = 255
    for _ in range(30):
        m.tick(1)
        min_luma = min(min_luma, LUMA(m.px(315, 420)))
        if any(c[0] == 'navigator_back' for c in m.calls):
            break
    expect(any(c[0] == 'navigator_back' for c in m.calls) and min_luma > 180,
           f'Back from Album Detail over stale Cover Flow skips dark morph and stays Light (min_luma={min_luma})')
    fn, cx = m.bound[(det_win, O['EVT_DESTROY'])]
    m.call(fn, a0=cx, a1=0, count=L.BIG)
    m.window = m.top_main = cf_win
    for _ in range(30):
        m.us += 16000
        m.tick(1)
        min_luma = min(min_luma, LUMA(m.px(315, 420)))
    expect(LUMA(m.px(315, 420)) > 200 and min_luma > 180,
           f'Cover Flow wakes in Light without flashing dark ({m.px(315, 420):#x}, min_luma={min_luma})')
    m.destroy()
    expect(not m.bitmaps, f'Cover Flow -> Album Detail back leaks no bitmaps ({m.bitmaps})')


def backdrop_pages(ctx, names):
    """The tile over a page: what shows round and through the panel is that page in the new theme at once, by a crossfade, and the page itself comes back unharmed."""
    expect = ctx.expect
    import pod_pages as PP
    under_px = lambda m: bytes(m.u.mem_read(m.call(PSYMS['lvh_under_pixels'], count=100000) & 0xffffffff, 320 * 450 * 4))
    luma = lambda f: sum(LUMA(c) for (c,) in struct.iter_unpack('<I', f)) // (len(f) // 4)
    beside = lambda m: LUMA(m.px(2, 300))   # left of the panel: the page, blurred, under the scrim
    differ = lambda a, b: sum(a[i:i + 4] != b[i:i + 4] for i in range(0, len(a), 4))

    def settings():
        m = L.LVN(); assert m.call(PSYMS['lvset_open'], a0=PP.SETTINGS_PAGE_INDEX, count=BIG) == 0
        m.settle(); return m

    def home():
        m = sibling('lvhome').LVH(); m.settle(); return m

    def albums():
        m = L.LVN(); assert m.open() == 0
        m.settle(); return m

    for what, make in (('Home', home), ('Settings', settings), ('Albums', albums), ('an album', lambda: L.LVN().album()), ('Now Playing', L.playing),
                       ('Daily Mix', sibling('lvmix').LMX), ('Audiobooks', sibling('lvbooks').machine), ('Podcasts', sibling('lvpods').machine)):
        if what not in names: continue
        m = make()
        if what == 'Audiobooks': assert m.call(PSYMS['books_open'], count=BIG) == 0
        if what == 'Podcasts': sibling('lvpods').open_show(m)
        under_cc(m); m.tick(40); m.settle()
        maps = len(m.bitmaps)
        under = cc_over(m)
        was, side = under_px(m), beside(m)
        m.tap_at(*TILE_XY[0])
        opa = []
        for _ in range(30): m.tick(); opa.append(m.call(PSYMS['lvcc_scrim_opa'], count=10000))
        m.settle()
        now = under_px(m)
        expect(luma(was) < 110 and luma(now) > luma(was) + 40, f'{what}: the page under Control Center is drawn in Light ({luma(was)}, {luma(now)})')
        expect(side < 60 and beside(m) > 100, f'{what}: and shows so beside the panel ({side}, {beside(m)})')
        expect(set(opa) == {64} and m.call(PSYMS['lvcc_is_open'], count=10000) == 1, f'{what}: Control Center stays open, it does not slide in again ({opa})')
        cc_leave(m, under); m.tick(40); m.settle()
        d = differ(now, m.frame())
        expect(d < 320 * 450 // 50, f'{what}: the page in front again is that picture ({d} pixels differ)')
        # there and back: the page as it was
        cc_over(m); m.tap_at(*TILE_XY[0]); m.settle()
        expect(light_on(m) == 0 and differ(under_px(m), was) < 320 * 450 // 50, f'{what}: Light -> Dark, the page as it was ({differ(under_px(m), was)} pixels differ)')
        cc_leave(m, under); m.tick(40); m.settle()
        expect(len(m.bitmaps) <= maps + 1, f'{what}: no pictures left behind ({maps}, {len(m.bitmaps)})')


def theme_home_tests(ctx): backdrop_pages(ctx, ('Home', 'Settings'))


def theme_lists_tests(ctx): backdrop_pages(ctx, ('Albums', 'an album', 'Daily Mix'))


def theme_player_tests(ctx): backdrop_pages(ctx, ('Now Playing', 'Audiobooks', 'Podcasts'))


def theme_kept_tests(ctx):
    """The page below has LVGL for a frame while the theme changes: the words typed there stay, and a full-screen page keeps its picture."""
    expect = ctx.expect
    # Search, with something typed; the tile twice, then closed
    se = sibling('lvsearch')
    m = se.open_search(songs=[('Jazz Blues', 'Miles', 'Jazz Album')], albums=[('Jazz Album', 'Miles')])
    m.call(PSYMS['lvkb_set_text'], a0=m.cstr('Jazz'), count=BIG)
    m.call(PSYMS['lvse_act'], a0=160, a1=0, count=BIG)   # LVK_CHANGE
    m.wait_debounce(); m.settle()
    rows, shown = m.nrows(), m.kb_shown()
    under = cc_over(under_cc(m))
    for _ in range(2): m.tap_at(*TILE_XY[0]); m.settle()
    m.tap_at(*TILE_XY[0]); m.settle()
    cc_leave(m, under); m.tick(40); m.settle()
    expect(light_on(m) == 1 and m.kb_text() == 'Jazz' and m.nrows() == rows > 0 and m.kb_shown() == shown,
           f'Search keeps its words, results and keyboard ({m.kb_text()!r}, {m.nrows()}/{rows}, {m.kb_shown()}/{shown})')

    # Cassette, 320 x 480 over Now Playing
    tape = sibling('tape'); fs_win = 0x24320000
    m = L.playing(); m.handlers.pop(PSYMS['tape_open'], None)
    for n in tape.tape_art.NAMES: im = tape.asset_image(n); m.images[n] = (*im.size, im.tobytes())
    m.windows['m1plus_lvgl_fs'] = fs_win
    assert m.call(PSYMS['tape_open'], count=BIG) == 0
    m.window = m.top_main = fs_win; m.tick(90)
    under_cc(m); cc_over(m)
    look = lambda: bytes(m.u.mem_read(m.call(PSYMS['lvh_under_pixels'], count=100000) & 0xffffffff, 320 * 450 * 4))
    was = look()
    m.tap_at(*TILE_XY[0]); m.settle()
    now = look(); d = sum(was[i:i + 4] != now[i:i + 4] for i in range(0, len(was), 4))
    expect(light_on(m) == 1 and any(was) and d < 320 * 450 // 10, f'Cassette is still there under Control Center ({d} pixels differ)')
    cc_leave(m, fs_win); m.tick(20)
    expect(m.word(PSYMS['lvh'] + 4) == fs_win, 'and in front again when it closes')


def theme_backdrop_tests(ctx):
    """The change is a crossfade, over a stock page too, whose picture is turned."""
    expect = ctx.expect
    m = LVCC(tiles=b'g1234567\n'); m.open_cc()

    def pictures():
        """How many pictures the paint of Control Center puts on the screen: 1 at rest, a strip after the other while it blends."""
        e = m.alloc(0x40); m.u.mem_write(e, bytes(0x40)); m.setword(e + O['EVENT_PAINT_CANVAS'], 0x22000000)
        m.call(PSYMS['lvh_on_paint'], a0=m.window, a1=e, count=BIG)
        return sum(c[0] == 'canvas_draw_image' for c in m.calls)

    m.tap_at(*TILE_XY[0])
    seen = []
    for _ in range(30): seen.append(pictures()); m.tick()
    expect(sum(n > 1 for n in seen) >= 4 and seen[-1] == 1, f'the old picture and the new one are blended for some frames ({seen})')
    m.tap_at(*TILE_XY[0]); m.settle(); m.tick(30)

    # Over a stock page there is nothing to draw again: its picture is turned
    px = [0xff000000, 0xffffffff, 0xff2040e0]
    buf = m.alloc(12)
    for i, c in enumerate(px): m.setword(buf + 4 * i, c)
    m.tap_at(*TILE_XY[0]); m.settle()
    m.call(PSYMS['lvh_turn'], a0=buf, a1=3, count=10000)
    light = [m.word(buf + 4 * i) & 0xffffffff for i in range(3)]
    expect(LUMA(light[0]) > 230 and LUMA(light[1]) < 40 and light[2] == px[2], f'greys turn, a colour stays ({[hex(c) for c in light]})')
    m.tap_at(*TILE_XY[0]); m.settle(); m.call(PSYMS['lvh_turn'], a0=buf, a1=3, count=10000)
    expect([m.word(buf + 4 * i) & 0xffffffff for i in range(3)] == px, 'and back')
    m.destroy(); expect(not m.bitmaps, 'and nothing is left')


def theme_deferred_tests(ctx):
    """The volume HUD delays the stock backdrop update. A view rebuild must also wait for queued taps."""
    expect = ctx.expect
    for taps in (1, 2):
        m = LVCC(tiles=b'g1234567\n')
        sibling('shot').set_fb(m, 320, 480, 'rgb565')
        m.fb['mem'] = bytes(len(m.fb['mem']))  # a black stock page
        m.open_cc()
        m.call(PSYMS['lvh_volhud'], a0=12, a1=60, a2=900, count=BIG)
        m.tick(12)
        for _ in range(taps): m.tap_at(*TILE_XY[0])
        m.tick(100)  # let the HUD and crossfade finish without touching the panel
        before = LUMA(m.px(2, 300))
        m.call(PSYMS['lvcc_redraw'], count=BIG); m.tick(2)
        after = LUMA(m.px(2, 300))
        action = 'One tap' if taps == 1 else 'Two taps'
        expect(light_on(m) == taps % 2 and (after > 150 if taps == 1 else after == 0),
               f'{action} during the HUD: the stock backdrop matches the final theme ({after})')
        expect(before == after, f'{action}: the backdrop updated without an extra redraw ({before}, {after})')
        m.destroy()

    m = under_cc(L.LVN()); assert m.open() == 0
    m.settle(); under = cc_over(m)
    for _ in range(2):
        m.point('down', *TILE_XY[0]); m.point('up', *TILE_XY[0])
    m.tick(30)
    expect(light_on(m) == 0 and m.fs.get(BG_FILE) == b'0\n', 'Albums: both theme taps in one tick take effect')
    cc_leave(m, under); m.settle()


def theme_auto_tests(ctx):
    """Auto passes 07:00 with Control Center open: it is drawn in the new theme at once, and the next tap changes it."""
    expect = ctx.expect
    m = LVCC(tiles=b'g1234567\n'); m.fs[BG_FILE] = b'3\n'
    m.wall = 1800000000 // 86400 * 86400 + 6 * 3600 + 59 * 60
    m.open_cc()
    opa = lambda: m.call(PSYMS['lvcc_scrim_opa'], count=10000)
    expect(light_on(m) == 0 and opa() == 112, f'06:59, Dark ({light_on(m)}, {opa()})')
    before = LUMA(m.px(86, 50))
    m.wall += 120
    m.call(PSYMS['pal_tick'], a0=0, count=1000000)
    m.settle()
    expect(light_on(m) == 1 and opa() == 64, f'07:01, Light: Control Center follows ({light_on(m)}, {opa()})')
    after = LUMA(m.px(86, 50))
    expect(before < 90 and after > 165, f'and so does its panel, between two tiles ({before}, {after})')
    m.tap_at(*TILE_XY[0]); m.settle()
    expect(light_on(m) == 0 and opa() == 112 and m.fs[BG_FILE] == b'0\n', f'a tap goes to Dark ({light_on(m)}, {opa()}, {m.fs[BG_FILE]})')
    m.destroy(); expect(not m.bitmaps, 'and nothing is left')


def player_over_tests(ctx):
    """Now Playing opened from a page is a layer over it: that page's own tile takes the layer away, it does not stay under it."""
    expect = ctx.expect
    top = lambda m: m.word(PSYMS['lvh'] + 4)
    LVEQ = sibling('lvpeq')

    def tile(m, order, hold):
        """The first tile of Control Center over the page in front, up to the page it asks for."""
        m.fs[PD_FILE] = order
        under = cc_over(m); win = m.top_main
        m.point('down', *TILE_XY[0]); m.tick(36 if hold else 3); m.point('up', *TILE_XY[0]); m.tick(4)
        m.call(PSYMS['lvh_on_destroy'], a0=win, a1=0, count=20000000)
        m.window = m.top_main = under
        m.tick(4); m.calls = []
        fn = PSYMS['lvcc_defer_cb']
        assert any(f == fn for f, _ms in m.timers) and m.call(fn, a0=0, count=BIG) != O['RET_REPEAT']

    def covered(m):
        """Now Playing over the page in front; the page's window and its picture."""
        page, win = m.frame(), top(m)
        assert m.call(PSYMS['lvh_player'], count=BIG) == 1
        m.tick(40); m.settle()
        assert m.up() == 1 and m.frame() != page
        return win, page

    differ = lambda a, b: sum(a[i:i + 4] != b[i:i + 4] for i in range(0, len(a), 4))
    for what, make, open_it, order, hold in (
            ('Equalizer', LVEQ.LVPEQ, 'lvpeq_open', b'a1234567\n', 0),
            ('Wi-Fi', LVCC, 'lvwifi_open', b'01234567\n', 1),
            ('Bluetooth', LVCC, 'lvbt_open', b'10234567\n', 1)):
        m = under_cc(make())
        m.handlers[pod.FUNCTIONS['btStopSearch'][2]] = 'player_timer_clear'   # (nothing to do here)
        assert m.call(PSYMS[open_it], count=BIG) == 0
        m.tick(40); m.settle(); win, page = covered(m)
        tile(m, order, hold); m.tick(40); m.settle()
        expect(top(m) == win and m.up() == 0 and differ(m.frame(), page) < 320 * 450 // 50,
               f'{what}: its tile shows the page again, not the player (up={m.up()}, {differ(m.frame(), page)} pixels differ)')
        m.destroy()
        expect(not m.bitmaps, f'{what}: no pictures left behind ({m.bitmaps})')

    m = under_cc(LVEQ.LVPEQ()); m.open_hub(); hub = m.frame(); m.tap_at(160, 156); m.settle()
    covered(m); tile(m, b'a1234567\n', 0)
    way, ev = [], m.alloc(0x40); m.setword(ev + O['EVENT_PAINT_CANVAS'], 0x1234)
    for _ in range(12):
        m.tick(); m.calls = []; m.call(PSYMS['lvh_on_paint'], a0=top(m), a1=ev, count=100000)
        way.append(sum(c[0] == 'canvas_draw_image' for c in m.calls))
    expect(way == [1] * 12, f'the player closes, no page slides with it ({way})')
    m.tick(40); m.settle()
    expect(m.view() == LVEQ.LVEQ_HUB and m.up() == 0 and differ(m.frame(), hub) < 320 * 450 // 50, f'from Presets under the player: the first page ({m.view()}, up={m.up()})')

    # a page over the player: it closes, and the player under it with it; from Presets the first page too
    def shown(m, win):
        """What the paint of that window draws: its pictures, or the plain ground."""
        m.calls = []; m.fills.clear(); m.call(PSYMS['lvh_on_paint'], a0=win, a1=ev, count=100000)
        return [c[1] for c in m.calls if c[0] == 'canvas_draw_image'] or ['plain'] * bool(m.fills)

    def radio(m):
        """Radio in a window of its own over the page in front."""
        over = m.alloc(0x80)
        m.u.mem_write(over, bytes(0x80)); m.setword(over + 8, 320); m.setword(over + 12, 450)
        m.windows['m1plus_lvgl'] = over
        assert m.call(PSYMS['lvradio_open'], count=BIG) == 0
        m.window = m.top_main = over; m.tick(40); m.settle()
        return over

    for presets in (0, 1):
        if presets: m.tap_at(160, 156); m.settle()
        eq, _ = covered(m); np = m.word(PSYMS['lvh'] + 12); over = radio(m); rd = m.word(PSYMS['lvh'] + 12)
        m.children[m.wm] = [eq, over]; m.types[eq] = m.types[over] = 'window'
        r = m.call(PSYMS['pod_open_peq'], count=BIG)
        expect(r == 0 and ('window_close', over) in m.calls, 'the Equalizer under another page: that one closes')
        got = shown(m, eq); expect(got == [rd], f'until it is gone its picture stays, not the player\'s ({got}, {np}, {rd})')
        m.call(PSYMS['lvh_on_destroy'], a0=over, a1=0, count=20000000); m.window = m.top_main = eq
        got = shown(m, eq); expect(got == [rd], f'nor before the page wakes ({got})')
        m.tick(60); m.settle()
        expect(top(m) == eq and m.up() == 0 and m.view() == LVEQ.LVEQ_HUB and differ(m.frame(), hub) < 320 * 450 // 50,
               f'and the Equalizer\'s first page shows, not the player (from Presets {presets}, view {m.view()}, up={m.up()}, {differ(m.frame(), hub)} pixels differ)')

    # two pages over it: the one between never shows the player either
    eq, _ = covered(m); over = radio(m); last = m.alloc(0x80)
    m.u.mem_write(last, bytes(0x80)); m.setword(last + 8, 320); m.setword(last + 12, 450)
    m.windows['m1plus_lvgl'] = last
    assert m.call(PSYMS['lvextras_open'], count=BIG) == 0
    m.window = m.top_main = last; m.tick(40); m.settle()
    m.children[m.wm] = [eq, over, last]; m.types[last] = 'window'
    assert m.call(PSYMS['pod_open_peq'], count=BIG) == 0
    m.call(PSYMS['lvh_on_destroy'], a0=last, a1=0, count=20000000)
    got = shown(m, eq); expect(got == ['plain'], f'the last one gone, the next asleep: plain ({got})')
    m.call(PSYMS['lvh_on_destroy'], a0=over, a1=0, count=20000000); m.window = m.top_main = eq
    m.tick(60); m.settle()
    expect(m.up() == 0 and differ(m.frame(), hub) < 320 * 450 // 50, 'then the Equalizer')
    m.destroy()
    expect(not m.bitmaps, f'no pictures left behind ({m.bitmaps})')

    # a stock page over the player: Control Center over that one put LVGL away, so the page is asleep under it
    m = under_cc(LVEQ.LVPEQ()); m.open_hub(); m.tap_at(160, 156); m.settle(); eq, _ = covered(m); np = m.frame()
    stock = 0x23000000; m.top_main = stock; m.tick(2)
    tile(m, b'a1234567\n', 0)
    expect(m.up() == 0 and m.frame() != np, 'the Equalizer under a stock page: the player and its picture go at once')
    m.window = m.top_main = eq; m.tick(60); m.settle()
    expect(m.view() == LVEQ.LVEQ_HUB and differ(m.frame(), hub) < 320 * 450 // 50, f'and its first page shows ({m.view()})')
    m.destroy()

    # the same without Control Center: the page sleeps awake, and opens its first page as it comes to the front
    m = under_cc(LVEQ.LVPEQ()); m.open_hub(); m.tap_at(160, 156); m.settle(); eq = top(m); m.top_main = stock; m.tick(2)
    assert m.call(PSYMS['pod_open_peq'], count=BIG) == 0
    m.top_main = eq; m.tick(60); m.settle()
    expect(m.view() == LVEQ.LVEQ_HUB and differ(m.frame(), hub) < 320 * 450 // 50, f'from a stock page: the first page ({m.view()})')
    m.destroy()

    # Settings, found by the page asked for (lvh_uncover_match): the same, from its own page and from one inside it
    LVSET = sibling('lvset'); PG = LVSET.P
    ask = lambda m: m.call(PSYMS['lvset_open_rooted'], a0=PG.SETTINGS_PAGE_INDEX, count=BIG)
    near = lambda m, page: differ(m.frame(), page) < 320 * 450 // 50
    for inside in (0, 1):
        m = under_cc(LVSET.LVSET(net=1)); m.open_idx(PG.SETTINGS_PAGE_INDEX); m.tick(40); m.settle(); home = m.frame()
        ev = m.alloc(0x40); m.setword(ev + O['EVENT_PAINT_CANVAS'], 0x1234)

        def cover(m):
            if inside:
                m.tap_at(150, 258); m.tick(40); m.settle()
                assert m.active() == PG.HOMESET_PAGE_INDEX
            return covered(m)[0]

        what = f'Settings (from a page inside it: {inside})'
        win = cover(m); np = m.word(PSYMS['lvh'] + 12); over = radio(m); rd = m.word(PSYMS['lvh'] + 12)
        m.children[m.wm] = [win, over]; m.types[win] = m.types[over] = 'window'; m.calls = []
        expect(ask(m) == 0 and ('window_close', over) in m.calls, f'{what} under another page: that one closes')
        got = shown(m, win); expect(got == [rd], f'{what}: until it is gone its picture stays, not the player\'s ({got}, {np}, {rd})')
        m.call(PSYMS['lvh_on_destroy'], a0=over, a1=0, count=20000000); m.window = m.top_main = win
        got = shown(m, win); expect(got == [rd], f'{what}: nor before it wakes ({got})')
        m.tick(60); m.settle()
        expect(m.up() == 0 and m.active() == PG.SETTINGS_PAGE_INDEX and near(m, home), f'{what}: then its page ({m.active()}, up={m.up()}, {differ(m.frame(), home)} pixels differ)')

        win = cover(m); expect(ask(m) == 0, f'{what} in front'); m.tick(60); m.settle()
        expect(m.up() == 0 and m.active() == PG.SETTINGS_PAGE_INDEX and near(m, home), f'{what} in front: the player closes ({m.active()}, up={m.up()}, {differ(m.frame(), home)} pixels differ)')

        win = cover(m); m.top_main = stock; m.tick(2)
        assert ask(m) == 0
        m.window = m.top_main = win; m.tick(60); m.settle()
        expect(m.up() == 0 and m.active() == PG.SETTINGS_PAGE_INDEX and near(m, home), f'{what} under a stock page: its page ({m.active()}, up={m.up()})')
        m.destroy()
        expect(not m.bitmaps, f'{what}: no pictures left behind ({m.bitmaps})')

    # Back from that page, not asked for the Equalizer: the player is there as it was
    m = under_cc(LVEQ.LVPEQ()); m.open_hub(); eq, _ = covered(m); np = m.frame(); over = radio(m)
    m.call(PSYMS['lvh_on_destroy'], a0=over, a1=0, count=20000000)
    m.window = m.top_main = eq; m.tick(60); m.settle()
    expect(m.up() == 1 and differ(m.frame(), np) < 320 * 450 // 50, 'Back over the player leaves it')
    m.destroy()


def asked_tap_tests(ctx):
    """A page under another is asked for and comes back on its first view: what it showed before is never on the screen again, and no tap lands on a view not seen yet."""
    expect = ctx.expect
    LVEQ, LVSET = sibling('lvpeq'), sibling('lvset'); PG = LVSET.P

    def over(m, fn, *a):
        """Another page in a window of its own over the page in front; both windows."""
        win, w = m.word(PSYMS['lvh'] + 4), m.alloc(0x80)
        m.u.mem_write(w, bytes(0x80)); m.setword(w + 8, 320); m.setword(w + 12, 450)
        m.windows['m1plus_lvgl'] = w
        assert m.call(PSYMS[fn], **{f'a{i}': v for i, v in enumerate(a)}, count=BIG) == 0
        m.window = m.top_main = w; m.tick(40); m.settle()
        m.children[m.wm] = [win, w]; m.types[win] = m.types[w] = 'window'
        return win, w

    def back(m, win, w):
        m.call(PSYMS['lvh_on_destroy'], a0=w, a1=0, count=20000000); m.window = m.top_main = win

    def tap(m, y, after, held=3):
        m.tick(after); m.point('down', 160, y); m.tick(held); m.point('up', 160, y); m.tick(60); m.settle()

    def drawn(m, win, ev):
        m.calls = []; m.fills.clear(); m.call(PSYMS['lvh_on_paint'], a0=win, a1=ev, count=100000)
        return [c[1] for c in m.calls if c[0] == 'canvas_draw_image']

    m = under_cc(LVEQ.LVPEQ()); m.open_hub()
    ev = m.alloc(0x40); m.setword(ev + O['EVENT_PAINT_CANVAS'], 0x1234)
    for player in (0, 1):
        for after, held in ((0, 1), (0, 3), (1, 3), (4, 3), (8, 3)):
            m.tap_at(160, 156); m.settle(); assert m.view() == LVEQ.LVEQ_LIB
            if player: assert m.call(PSYMS['lvh_player'], count=BIG) == 1; m.tick(40); m.settle()
            old = m.word(PSYMS['lvh'] + 12); win, w = over(m, 'lvset_open_rooted', PG.SETTINGS_PAGE_INDEX)
            assert m.call(PSYMS['pod_open_peq'], count=BIG) == 0
            got = drawn(m, win, ev); expect(got and old not in got, f'the Equalizer asked for, player {player}: Presets are not drawn before the other page is gone ({got}, {old})')
            back(m, win, w); got = drawn(m, win, ev); expect(old not in got, f'nor after ({got}, {old})')
            tap(m, 86, after, held)
            expect(m.eq_flag() == 0 and m.view() == LVEQ.LVEQ_HUB, f'a tap {after} frames into its return, player {player}: nothing is switched (flag {m.eq_flag()}, view {m.view()})')
    m.tap_at(160, 86); m.tick(14)
    expect(m.eq_flag() == 1, 'once it stands, the switch takes a tap'); m.tap_at(160, 86); m.tick(14)
    # asked for while it is in front, then left on Presets under another page: Back returns to them
    assert m.call(PSYMS['pod_open_peq'], count=BIG) == 0 and m.call(PSYMS['lvpeq_open'], count=BIG) == 0
    m.tick(20); m.settle(); m.tap_at(160, 156); m.settle(); win, w = over(m, 'lvset_open_rooted', PG.SETTINGS_PAGE_INDEX)
    back(m, win, w); m.tick(60); m.settle()
    expect(m.view() == LVEQ.LVEQ_LIB, f'Back leaves the view that was there ({m.view()})')
    assert m.call(PSYMS['lvpeq_open'], count=BIG) == 0; m.tick(40); m.settle()
    expect(m.view() == LVEQ.LVEQ_HUB, f'asked for in front: the first view ({m.view()})')
    # already on its first view: it slides back, and a tap counts once it is there under the finger
    for after, counts in ((0, 0), (1, 0), (3, 0), (10, 0), (12, 1)):
        win, w = over(m, 'lvset_open_rooted', PG.SETTINGS_PAGE_INDEX); flag = m.eq_flag()
        assert m.call(PSYMS['pod_open_peq'], count=BIG) == 0
        back(m, win, w); tap(m, 86, after)
        expect((m.eq_flag() != flag) == counts, f'it slides back, a tap after {after} frames: {counts} ({flag}, {m.eq_flag()})')
    m.u.mem_write(LVEQ.EQ_FLAG, b'\0')
    # asked for while its Presets are in front: they slide away in the same window
    for after, counts in ((0, 0), (1, 0), (2, 0), (4, 0), (12, 1)):
        m.tap_at(160, 156); m.settle(); m.tick(40); assert m.view() == LVEQ.LVEQ_LIB; flag = m.eq_flag()
        assert m.call(PSYMS['pod_open_peq'], count=BIG) == 0
        tap(m, 86, after)
        expect(m.view() == LVEQ.LVEQ_HUB and (m.eq_flag() != flag) == counts, f'from Presets in front, a tap after {after} frames: {counts} (view {m.view()}, {flag}, {m.eq_flag()})')
    m.u.mem_write(LVEQ.EQ_FLAG, b'\0')
    # its Presets slide in: the row under the finger is not theirs yet
    for after in (0, 2):
        m.tap_at(160, 156); seen = m.view(); m.tick(after) if after else None
        assert seen == LVEQ.LVEQ_LIB
        m.point('down', 160, 86); m.tick(3); m.point('up', 160, 86); m.tick(60); m.settle()
        expect(m.view() == LVEQ.LVEQ_LIB, f'Presets slide in, a tap after {after} frames more opens nothing ({m.view()})')
        assert m.call(PSYMS['lvpeq_open'], count=BIG) == 0; m.tick(40); m.settle()
    m.destroy()

    # the Equalizer opened for the first time, over Settings; AWTK's touches, then the panel's own events
    class Panel(LVEQ.LVPEQ):
        report, touch, waits = L.LVP.report, L.LVP.play, L.LVP.waits

        def __init__(self):
            super().__init__()
            self.fs[L.PANEL], self.fs[L.SYNC] = b'', b'1\n'; self.setword(self.widgets['lv_view'] + 4, 30); self.sync, self.seen = set(), []

    class Brush(Panel): pass

    class Rest(Panel): pass

    def press(m, y, after):
        if make is Brush:   # one frame and no release as it slides, then a tap whose first frame keeps the pressure
            m.tick(after); m.touch([(0, y + 30)], None, x=160, wait=400); return m.touch([(0, y + 30)], 73, x=160, wait=60, held=True)
        if make is Rest:   # a finger that came down as it slid and rests there is no new one when it stirs
            return m.touch([(0, y + 30), (12, y + 30), (400, y + 31)], 440, x=160, wait=60)
        if not isinstance(m, Panel): return tap(m, y, after)
        m.tick(after); m.touch([(0, y + 30), (12, y + 30), (24, y + 30)], 36, x=160, wait=40); m.tick(60); m.settle()

    for make, after, counts in ((LVEQ.LVPEQ, 0, 0), (LVEQ.LVPEQ, 1, 0), (LVEQ.LVPEQ, 3, 0), (LVEQ.LVPEQ, 13, 0), (LVEQ.LVPEQ, 15, 1), (Panel, 0, 0), (Panel, 2, 0), (Panel, 20, 1), (Brush, 0, 1), (Brush, 2, 1), (Rest, 0, 0)):
        m = under_cc(make()); assert m.call(PSYMS['lvset_open_rooted'], a0=PG.SETTINGS_PAGE_INDEX, count=BIG) == 0
        m.tick(40); m.settle(); w = m.alloc(0x80)
        m.u.mem_write(w, bytes(0x80)); m.setword(w + 8, 320); m.setword(w + 12, 450); m.windows['m1plus_lvgl'] = w
        assert m.call(PSYMS['pod_open_peq'], count=BIG) == 0
        m.window = m.top_main = w; press(m, 86, after)
        expect(m.view() == LVEQ.LVEQ_HUB and m.eq_flag() == counts, f'the Equalizer slides in ({make.__name__}), a tap after {after} frames: {counts} (view {m.view()}, flag {m.eq_flag()})')
        m.destroy()

    m = under_cc(LVSET.LVSET(net=1)); m.open_idx(PG.SETTINGS_PAGE_INDEX); m.tick(40); m.settle()
    ev = m.alloc(0x40); m.setword(ev + O['EVENT_PAINT_CANVAS'], 0x1234)
    for after in (0, 4):
        m.tap_at(150, 258); m.tick(40); m.settle(); assert m.active() == PG.HOMESET_PAGE_INDEX
        old = m.word(PSYMS['lvh'] + 12); win, w = over(m, 'lvradio_open')
        assert m.call(PSYMS['lvset_open_rooted'], a0=PG.SETTINGS_PAGE_INDEX, count=BIG) == 0
        got = drawn(m, win, ev); expect(got and old not in got, f'Settings asked for: the page inside it is not drawn ({got}, {old})')
        back(m, win, w); tap(m, 258, after)
        expect(m.active() == PG.SETTINGS_PAGE_INDEX, f'Settings, a tap {after} frames into its return opens nothing ({m.active()})')
    for after in (0, 2):
        m.tap_at(150, 258); m.tick(40); m.settle(); assert m.active() == PG.HOMESET_PAGE_INDEX
        assert m.call(PSYMS['lvset_open_rooted'], a0=PG.SETTINGS_PAGE_INDEX, count=BIG) == 0
        tap(m, 258, after)
        expect(m.active() == PG.SETTINGS_PAGE_INDEX, f'Settings from the page inside it, a tap after {after} frames opens nothing ({m.active()})')
    m.destroy()


SECTIONS = [open_dismiss_tests, player_over_tests, asked_tap_tests, over_stock_tests, early_pull_tests, tile_bright_tests, theme_toggle_tests, theme_bar_tests, theme_mode_tests, theme_tile_tests, theme_stack_tests, theme_home_tests, theme_lists_tests, theme_player_tests, theme_kept_tests, theme_backdrop_tests, theme_deferred_tests, theme_auto_tests, page2_media_tests, regression_tests]
