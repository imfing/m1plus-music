"""LVGL Liquid Glass Control Center (patch/lvcc.c, patch/lvgl/lvcc.c, patch/pulldown.c):
   Open/dismiss lifecycle, DROPDOWN_STATE/PRESSDOWN_Y invariants, re-entry guard, kill-switch
   fallback, Dark/Light themes, Control Labels toggle, all 16 stock/mod tiles, Wi-Fi/BT 500 ms
   long press, brightness slider, horizontal swipe to Page 2 media/shortcuts/pills, and zero
   bitmap leaks."""
import os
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
    mi.tick(1); a1 = list(mi.areas)
    mi.tick(1); a2 = list(mi.areas)
    expect(not a1 and not a2, f'idle 500 ms Control Center poll draws nothing when unchanged ({a1}, {a2})')
    mi.u.mem_write(WIFI_FLAG, b'\x01')
    mi.us += 600_000
    mi.tick(1); mi.tick(1)
    expect(bool(mi.areas), 'Control Center poll redraws when Wi-Fi state changes')
    mi.settle()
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


SECTIONS = [open_dismiss_tests, over_stock_tests, early_pull_tests, tile_bright_tests, page2_media_tests, regression_tests]
