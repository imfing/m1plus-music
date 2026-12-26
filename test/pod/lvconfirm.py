"""Shared Liquid Glass confirmation dialog (patch/lvconfirm.c, payload hook 57 on dialog_confirminfo_dialog_init)."""
import struct
from harness import *   # noqa: F401,F403  (test/patch.py initialises the harness before loading a module)


class ConfirmMachine(Machine):
    def __init__(self, light=False, off=False, no_font=False):
        super().__init__()
        self.mem_geometry = True
        self.handlers[pod.CONFIRMINFO_INIT + 12] = 'stock_confirm_resume'
        self.stock_called = 0
        self.quits = []
        self.font_h = 0 if no_font else self.alloc(0x40)
        self.glyph_buf = self.alloc(16 * 16)
        self.u.mem_write(self.glyph_buf, bytes([255] * (16 * 16)))
        self.wm = self.alloc(0x80)
        self.main_win = self.alloc(0x80)
        self.setword(self.main_win + O['W_W'], 320)
        self.setword(self.main_win + O['W_H'], 450)
        self.children[self.wm] = [self.main_win]
        self.top_window = self.main_win
        self.top_main = self.main_win
        self.dlg = self.alloc(0x80)
        self.setword(self.dlg + O['W_W'], 260)
        self.setword(self.dlg + O['W_H'], 180)
        self.btn_cancel = self.alloc(0x80)
        self.btn_enter = self.alloc(0x80)
        self.widgets['btn_cancel'] = self.btn_cancel
        self.widgets['btn_enter'] = self.btn_enter
        self.children[self.dlg] = [self.btn_cancel, self.btn_enter]
        self.props[(self.btn_cancel, 'visible')] = 1
        self.props[(self.btn_enter, 'visible')] = 1
        self.props[(self.btn_cancel, 'sensitive')] = 1
        self.props[(self.btn_enter, 'sensitive')] = 1
        self.clock = 1000
        if light:
            self.fs['/mnt/data/m1plus/appearance-background'] = b'2\n'
        if off:
            self.fs['/mnt/mmc/m1plus-off'] = b''

    def _hook(self, u, address, size, _):
        name = self.handlers.get(address, '')
        a0, a1, a2, a3 = (u.reg_read(r) for r in (UC_MIPS_REG_A0, UC_MIPS_REG_A1, UC_MIPS_REG_A2, UC_MIPS_REG_A3))
        if name == 'stock_confirm_resume':
            self.stock_called += 1
            u.reg_write(UC_MIPS_REG_V0, 0)
            u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))
            return
        if name == 'dialog_quit':
            self.quits.append((a0, a1))
            u.reg_write(UC_MIPS_REG_V0, 0)
            u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))
            return
        if name == 'font_manager':
            u.reg_write(UC_MIPS_REG_V0, self.font_h)
            u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))
            return
        if name == 'font_manager_get_font':
            u.reg_write(UC_MIPS_REG_V0, self.font_h)
            u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))
            return
        if name == 'font_get_glyph':
            # glyph_t: x,y s16, w,h,adv u16, fmt,pitch u8, data u32
            self.u.mem_write(a3, struct.pack('<hhHHHBB I', 0, -10, 8, 12, 9, 0, 8, self.glyph_buf))
            u.reg_write(UC_MIPS_REG_V0, 0)
            u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))
            return
        if name == 'font_get_vmetrics':
            self.u.mem_write(a0, struct.pack('<hhhh', 14, -4, 0, 0))
            u.reg_write(UC_MIPS_REG_V0, 0)
            u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))
            return
        if name == 'widget_to_local':
            # view sits at (0, 0) inside dlg at (dlg.x, dlg.y)
            px = struct.unpack('<i', self.u.mem_read(a1, 4))[0]
            py = struct.unpack('<i', self.u.mem_read(a1 + 4, 4))[0]
            dx = struct.unpack('<i', self.u.mem_read(self.dlg + O['W_X'], 4))[0]
            dy = struct.unpack('<i', self.u.mem_read(self.dlg + O['W_Y'], 4))[0]
            self.u.mem_write(a1, struct.pack('<ii', px - dx, py - dy))
            u.reg_write(UC_MIPS_REG_V0, 0)
            u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))
            return
        if name == 'widget_lookup':
            nm = self.read_cstr(a1)
            if a0 == self.dlg and nm in ('btn_cancel', 'btn_enter'):
                u.reg_write(UC_MIPS_REG_V0, self.widgets[nm])
                u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))
                return
        return super()._hook(u, address, size, _)

    def make_info(self, kind, text, text2=''):
        p = self.alloc(0x410)
        self.u.mem_write(p, bytes(0x410))
        self.setword(p, kind)
        self.u.mem_write(p + 8, text.encode('utf-8')[:0x1ff])
        if text2:
            self.u.mem_write(p + 0x208, text2.encode('utf-8')[:0x1ff])
        return p

    def open_confirm(self, kind, text, text2=''):
        info = self.make_info(kind, text, text2)
        r = self.call(PSYMS['lvconfirm_init'], a0=self.dlg, a1=info, count=20_000_000)
        if len(self.children[self.dlg]) > 2:
            self.setword(self.view() + O['W_PARENT'], self.dlg)
        return r

    def view(self):
        return self.children[self.dlg][-1]

    def dlg_geo(self):
        return tuple(struct.unpack('<i', self.u.mem_read(self.dlg + off, 4))[0] for off in (0, 4, 8, 12))

    def ptr(self, kind, lx, ly):
        dx, dy, _, _ = self.dlg_geo()
        e = self.alloc(0x30)
        self.u.mem_write(e, bytes(0x30))
        self.setword(e, kind)
        self.setword(e + O['PE_X'], (dx + lx) & 0xffffffff)
        self.setword(e + O['PE_Y'], (dy + ly) & 0xffffffff)
        b = self.bound.get((self.view(), kind))
        if b:
            self.call(b[0], a0=b[1], a1=e, count=20_000_000)

    def tap(self, lx, ly):
        self.ptr(O['EVT_POINTER_DOWN'], lx, ly)
        self.ptr(O['EVT_POINTER_UP'], lx, ly)

    def destroy(self):
        b = self.bound.get((self.dlg, O['EVT_DESTROY']))
        if b:
            self.call(b[0], a0=b[1], a1=0, count=5_000_000)


def hook_tests(ctx):
    expect = ctx.expect
    built = built_demo_bytes()
    word = lambda a: struct.unpack_from('<I', built, pod.fileoff(built, a))[0]
    w0, w1, w2, w3 = (word(pod.CONFIRMINFO_INIT + 4 * i) for i in range(4))
    expect(pod.CONFIRMINFO_INIT == 0x4732fc
           and pod.CONFIRMINFO_INIT_PROLOGUE == (0x3c1c0059, 0x279c5254, 0x0399e021)
           and w0 == pod.j(PSYMS['lvconfirm_init']) and w1 == 0
           and w2 == pod.CONFIRMINFO_INIT_PROLOGUE[2] and w3 == 0x27bdff80,
           'hook 57 patches dialog_confirminfo_dialog_init prologue cleanly')
    expect(MANIFEST['hook_confirm'] == {'addr': pod.CONFIRMINFO_INIT, 'target': PSYMS['lvconfirm_init']},
           'manifest records hook_confirm')

    # Trampoline restores $gp and resumes at +12
    gp = []
    m = ConfirmMachine(off=True)
    m.u.hook_add(UC_HOOK_CODE, lambda u, a, s, _: gp.append(u.reg_read(UC_MIPS_REG_GP)),
                 begin=pod.CONFIRMINFO_INIT + 12, end=pod.CONFIRMINFO_INIT + 12)
    r = m.open_confirm(O['CONFIRM_KIND_WRAP'], 'Delete item?')
    expect(r == 0 and m.stock_called == 1 and gp == [pod.GP],
           f'kill switch falls back via trampoline with stock $gp ({r}, stock={m.stock_called}, gp={gp})')


def modal_tests(ctx):
    expect = ctx.expect
    # 1. Dark mode basic Yes / No modal: hides stock buttons, renders card, buttons return 4 and 0xa
    m = ConfirmMachine(light=False)
    r = m.open_confirm(O['CONFIRM_KIND_WRAP'], 'Rebuild all covers? This may take a few minutes.')
    dx, dy, dw, dh = m.dlg_geo()
    expect(r == 0 and m.stock_called == 0 and dw == 304 and dh > 110,
           f'Dark modal builds concentric 304x{dh} window ({dx},{dy},{dw},{dh})')
    expect(m.props[(m.btn_cancel, 'visible')] == 0 and m.props[(m.btn_cancel, 'sensitive')] == 0
           and m.props[(m.btn_enter, 'visible')] == 0 and m.props[(m.btn_enter, 'sensitive')] == 0,
           'stock btn_cancel and btn_enter are hidden and insensitive')
    expect(m.props.get((m.dlg, 'highlight')) == '' and m.props.get((m.dlg, 'style:normal:bg_image')) == '',
           'dialog highlight and stock bg_image are cleared')
    # Bitmap rendered non-transparent pixels in center of card and right pill
    bmp_h = list(m.bitmaps)[0]
    px = m.u.mem_read(m.word(bmp_h + 0x14), dw * dh * 4)
    center = struct.unpack_from('<I', px, ((dh // 2) * dw + dw // 2) * 4)[0]
    btn_y = dh - 12 - 10 - 20
    right_pill = struct.unpack_from('<I', px, (btn_y * dw + (12 + 10 + 126 + 8 + 63)) * 4)[0]
    expect((center >> 24) >= 220 and (right_pill >> 24) == 255,
           f'Dark card center and primary pill rendered opaque ({center:#010x}, {right_pill:#010x})')

    # Dragging off right button cancels without quitting
    m.ptr(O['EVT_POINTER_DOWN'], 220, btn_y)
    m.ptr(O['EVT_POINTER_MOVE'], 150, 20)
    m.ptr(O['EVT_POINTER_UP'], 150, 20)
    expect(not m.quits, 'dragging off button does not quit dialog')

    # Tap left pill -> quit 4; tap right pill -> quit 0xa
    m.tap(85, btn_y)
    expect(m.quits == [(m.dlg, 4)], f'left pill quits with 4 ({m.quits})')
    m.quits = []
    m.tap(220, btn_y)
    expect(m.quits == [(m.dlg, O['CONFIRM_YES'])], f'right pill quits with CONFIRM_YES ({m.quits})')
    m.destroy()
    expect(not m.bitmaps, 'destroy frees modal bitmap')

    # 2. Light mode + custom labels (Download / Cancel)
    m = ConfirmMachine(light=True)
    m.call(PSYMS['lvconfirm_labels'], a0=m.cstr('Cancel'), a1=m.cstr('Download'), a2=0, count=500_000)
    r = m.open_confirm(O['CONFIRM_KIND_WRAP'], 'Download V2.3 (55 MB)?')
    dx, dy, dw, dh = m.dlg_geo()
    bmp_h = list(m.bitmaps)[0]
    px = m.u.mem_read(m.word(bmp_h + 0x14), dw * dh * 4)
    # Top card edge (row 16, col 152) should be bright white (>240 RGB) in Light Mode
    top_px = struct.unpack_from('<I', px, (16 * dw + dw // 2) * 4)[0]
    expect(r == 0 and (top_px & 255) >= 240 and ((top_px >> 8) & 255) >= 240 and ((top_px >> 16) & 255) >= 240,
           f'Light modal renders bright frosted white glass ({top_px:#010x})')
    wtxt = {c[1]: c[2] for c in m.calls if c[0] == 'widget_set_text_utf8'}
    expect(wtxt.get(m.btn_cancel) == 'Cancel' and wtxt.get(m.btn_enter) == 'Download',
           f'custom labels applied immediately on frame 0 ({wtxt.get(m.btn_cancel)}, {wtxt.get(m.btn_enter)})')
    m.destroy()

    # 3. Delete dialog (kind == 3): unchecked -> 0xa, toggle checkbox -> 0x14, destructive red right pill
    m = ConfirmMachine(light=True)
    r = m.open_confirm(O['CONFIRM_KIND_DELETE'], 'Delete this song?')
    dx, dy, dw, dh = m.dlg_geo()
    btn_y = dh - 12 - 10 - 20
    chk_y = dh - 12 - 10 - 40 - 14 - 17
    bmp_h = list(m.bitmaps)[0]
    px = m.u.mem_read(m.word(bmp_h + 0x14), dw * dh * 4)
    # Right pill in destructive mode should be iOS red (R > 220, G < 90, B < 90)
    rpill = struct.unpack_from('<I', px, ((btn_y - 12) * dw + (12 + 10 + 126 + 8 + 100)) * 4)[0]
    expect((rpill & 255) > 220 and ((rpill >> 8) & 255) < 90 and ((rpill >> 16) & 255) < 90,
           f'delete dialog right pill is destructive red ({rpill:#010x})')
    m.tap(220, btn_y)
    expect(m.quits == [(m.dlg, O['CONFIRM_YES'])], f'unchecked delete returns 0xa ({m.quits})')
    m.quits = []
    m.tap(100, chk_y)
    # P1: pressing confirm and releasing over Cancel without an intervening MOVE must not delete the file
    m.ptr(O['EVT_POINTER_DOWN'], 220, btn_y)
    m.ptr(O['EVT_POINTER_UP'], 85, btn_y)
    expect(not m.quits, f'release on Cancel without MOVE does not trigger delete ({m.quits})')
    m.tap(220, btn_y)
    expect(m.quits == [(m.dlg, O['CONFIRM_DELETE_FILE'])], f'checked delete returns 0x14 ({m.quits})')
    m.destroy()

    # 4. Warning dialog (kind == 7) + unknown kind / widget_on / font failure fallbacks
    m = ConfirmMachine(light=False)
    r = m.open_confirm(7, 'Reset device?', 'All local settings will be erased.')
    expect(r == 0 and m.stock_called == 0, 'kind 7 warning modal builds cleanly')
    m.destroy()

    m = ConfirmMachine(light=False)
    r = m.open_confirm(99, 'Unknown')
    expect(r == 0 and m.stock_called == 1, 'unknown kind falls back to stock')

    # P2: widget_on failure on EVT_POINTER_UP cleans up view/bitmap, leaves stock buttons visible, and falls back to stock
    m = ConfirmMachine(light=False)
    m.widget_on_fail = {O['EVT_POINTER_UP']}
    r = m.open_confirm(O['CONFIRM_KIND_DELETE'], 'Delete this song?')
    expect(r == 0 and m.stock_called == 1 and not m.bitmaps
           and m.props[(m.btn_cancel, 'visible')] == 1 and m.props[(m.btn_enter, 'visible')] == 1
           and len(m.children[m.dlg]) == 2,
           f'EVT_POINTER_UP bind failure cleans up and falls back to stock (stock={m.stock_called}, bmps={len(m.bitmaps)}, children={len(m.children[m.dlg])})')

    # P2: font load failure falls back cleanly to stock before hiding buttons
    m = ConfirmMachine(light=False, no_font=True)
    r = m.open_confirm(O['CONFIRM_KIND_DELETE'], 'Delete this song?')
    expect(r == 0 and m.stock_called == 1 and not m.bitmaps
           and m.props[(m.btn_cancel, 'visible')] == 1 and m.props[(m.btn_enter, 'visible')] == 1,
           f'missing font falls back to stock (stock={m.stock_called}, bmps={len(m.bitmaps)})')

    # 5. Long message (> 6 lines) keeps viewport capped at 6 lines and scrolls vertically on drag
    m = ConfirmMachine(light=False)
    long_text = '\n'.join(f'Line {i:02d}: a very long track filename segment' for i in range(1, 11))
    r = m.open_confirm(O['CONFIRM_KIND_DELETE'], long_text)
    dx, dy, dw, dh = m.dlg_geo()
    bmp_h = list(m.bitmaps)[0]
    px_before = bytes(m.u.mem_read(m.word(bmp_h + 0x14), dw * dh * 4))
    # Drag upward inside the message area (y=120 -> y=40) to scroll down; must not quit dialog
    m.ptr(O['EVT_POINTER_DOWN'], 150, 120)
    m.ptr(O['EVT_POINTER_MOVE'], 150, 40)
    m.ptr(O['EVT_POINTER_UP'], 150, 40)
    px_after = bytes(m.u.mem_read(m.word(bmp_h + 0x14), dw * dh * 4))
    expect(r == 0 and dh <= 320 and not m.quits and px_after != px_before,
           f'long confirm caps height ({dh}) and scrolls text on drag without quitting')
    m.destroy()


SECTIONS = [hook_tests, modal_tests]
