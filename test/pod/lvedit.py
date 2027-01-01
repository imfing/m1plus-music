"""LVGL Edit / Reorder pages and Update Library Folder Picker (patch/lvedit.c):
   - lvedit_mainmenu_open: toggle show/hide, drag-to-reorder shown items, Restore Defaults, MENU_FILE persistence.
   - lvedit_extras_open:   grouped toggle show/hide of hidden items, Settings locked ON, MENU_FILE persistence.
   - lvedit_sections_open: toggle + drag-to-reorder + Restore Defaults, SECTIONS_FILE & individual toggle files.
   - lvedit_pulldown_open: 17 tiles, max-8 toast ("Up to 8 controls"), toggle, drag-to-reorder, Restore Defaults,
                           PULLDOWN_FILE persistence.
   - lvlupick_open:        /mnt/mmc directory filtering & sorting, tap toggles checkmark, Select All, Scan pill
                           dispatching stock's dialog/scanmusic_dialog with the selected paths deque."""
import os
from PIL import Image
from harness import *   # noqa: F401,F403

L = sibling('lvgl')
WIN, BIG = L.WIN, 200000000
XX = os.path.join(WORK, 'rootfs', 'release', 'assets', 'default', 'raw', 'images', 'xx')
MENU_FILE = '/mnt/data/m1plus/home-menu'
SECTIONS_FILE = '/mnt/data/m1plus/home-sections'
DAILY_SET_FILE = '/mnt/data/m1plus/home-daily-mix'
SHELF_FILE = '/mnt/data/m1plus/home-recent-albums'
LSHOME_FILE = '/mnt/data/m1plus/home-listening-stats'
PULLDOWN_FILE = '/mnt/data/m1plus/pulldown-tiles'
NAV_H = 50
CAP_H = 40
ROW_H = 52
GRIP_X = O['SG_HANDLE_CX']


class LVE(L.LVN):
    def __init__(self, files=None, listing=None):
        super().__init__(albums=0)
        if files:
            self.fs.update(files)
        if listing:
            self.listing = {k: list(v) for k, v in listing.items()}
        self.toasts, self.confirms, self.pushed, self.scan_ctxs, self.ops = [], [], [], [], []
        self.confirm_answer = 1
        for fn in ('pod_toast', 'pod_confirm'):
            if fn in PSYMS:
                self.handlers[PSYMS[fn]] = fn
        for p in os.listdir(XX):
            if p.startswith(('ah_nav_', 'pod_nav_', 'pod_ic_', 'pod_c', 'sg_')) and p.endswith('.png'):
                with Image.open(os.path.join(XX, p)) as im:
                    self.images.setdefault(p[:-4], (*im.size, im.convert('RGBA').tobytes()))

    def _hook(self, u, address, size, _):
        name = self.handlers.get(address, '')
        a0, a1 = u.reg_read(L.UC_MIPS_REG_A0), u.reg_read(L.UC_MIPS_REG_A1)
        if name == 'pod_toast':
            self.toasts.append(self.read_cstr(a0))
            u.reg_write(L.UC_MIPS_REG_V0, 0); u.reg_write(L.UC_MIPS_REG_PC, u.reg_read(L.UC_MIPS_REG_RA)); return
        if name == 'pod_confirm':
            self.confirms.append(self.read_cstr(a0))
            u.reg_write(L.UC_MIPS_REG_V0, self.confirm_answer)
            u.reg_write(L.UC_MIPS_REG_PC, u.reg_read(L.UC_MIPS_REG_RA)); return
        if name == '_deque_push_back':
            self.pushed.append(self.read_cstr(a1))
        elif name == 'stop_player':
            self.ops.append('stop_player')
            u.reg_write(L.UC_MIPS_REG_V0, 0); u.reg_write(L.UC_MIPS_REG_PC, u.reg_read(L.UC_MIPS_REG_RA)); return
        elif name == 'navigator_to_with_context' and self.read_cstr(a0) == 'dialog/scanmusic_dialog':
            self.scan_ctxs.append([self.word(a1 + 4 * i) for i in range(4)])
            self.ops.append('scanmusic_dialog')
        elif name == 'navigator_back':
            self.ops.append('navigator_back')
        elif name == 'readdir':
            ent = self.open_dirs.get(a0); ret = 0
            if ent:
                nm, typ = ent.pop(0)
                if not hasattr(self, '_dirent'):
                    self._dirent = self.alloc(280)
                self.u.mem_write(self._dirent + 10, bytes([typ]) + nm.encode('latin-1') + b'\0')
                ret = self._dirent
            u.reg_write(L.UC_MIPS_REG_V0, ret); u.reg_write(L.UC_MIPS_REG_PC, u.reg_read(L.UC_MIPS_REG_RA)); return
        super()._hook(u, address, size, _)

    def open_sym(self, sym):
        self.calls = []
        r = self.call(PSYMS[sym], count=BIG)
        opened = list(self.calls)
        self.settle()
        return r, opened

    def drag_row(self, r0, r1, y_base=NAV_H + CAP_H, steps=6):
        off = self.call(PSYMS['lvl_off'], count=100000)
        y0 = y_base + r0 * ROW_H + ROW_H // 2 - off
        y1 = y_base + r1 * ROW_H + ROW_H // 2 - off
        self.point('down', GRIP_X, y0); self.tick(2)
        for i in range(1, steps + 1):
            self.point('move', GRIP_X, y0 + (y1 - y0) * i // steps); self.tick()
        self.point('up', GRIP_X, y1); self.settle()

    def heading_str(self, sym, s):
        buf = self.alloc(64)
        self.u.mem_write(buf, bytes(64))
        self.call(PSYMS[sym], a0=s, a1=buf, count=200000)
        return undo(self.read_cstr(buf))

    def scroll_v(self, y0, y1, steps=8):
        self.point('down', 160, y0); self.tick()
        for i in range(1, steps + 1):
            self.point('move', 160, y0 + (y1 - y0) * i // steps); self.tick()
        self.point('up', 160, y1); self.settle()


def mainmenu_tests(ctx):
    """Main Menu: group captions, toggle show/hide, drag-to-reorder shown items (hidden non-draggable), Restore Defaults."""
    expect = ctx.expect
    m = LVE(files={MENU_FILE: b'12345\n'})
    r, calls = m.open_sym('lvedit_mainmenu_open')
    expect(r == 0 and ('window_open', 'm1plus_lvgl') in calls, f'Main Menu opens in LVGL ({r}, {calls})')
    expect(m.heading_str('lve_mm_heading', 0) == 'On Home' and m.heading_str('lve_mm_heading', 1) == 'In Extras',
           f'Main Menu has On Home / In Extras captions ({m.heading_str("lve_mm_heading", 0)!r}, {m.heading_str("lve_mm_heading", 1)!r})')
    # Checked rows have no grey selection fill box (left edge stays black canvas)
    expect((m.px(2, NAV_H + CAP_H + 10) & 0xffffff) == 0,
           f'checked row has no grey fill box ({m.px(2, NAV_H + CAP_H + 10):#x})')

    # Tap row 0 (id 1 = Cover Flow) -> hides it; shown becomes 2345
    m.tap_at(120, NAV_H + CAP_H + ROW_H // 2); m.settle()
    expect(m.fs.get(MENU_FILE) == b'2345\n', f'tapping shown item hides it ({m.fs.get(MENU_FILE)})')

    # Trying to drag hidden row 4 (under In Extras, second 40 px caption) scrolls instead of lifting (no handle)
    m.drag_row(4, 3, y_base=NAV_H + 2 * CAP_H, steps=16); m.tick(25)
    expect(m.fs.get(MENU_FILE) == b'2345\n', f'hidden row ignores handle drag ({m.fs.get(MENU_FILE)})')

    # Tap row 4 (first hidden item = id 0, Now Playing) at its current scrolled position -> appends to shown: 23450
    off = m.call(PSYMS['lvl_off'], count=100000)
    m.tap_at(120, NAV_H + 2 * CAP_H + 4 * ROW_H + ROW_H // 2 - off); m.settle()
    expect(m.fs.get(MENU_FILE) == b'23450\n', f'tapping hidden item appends to shown ({m.fs.get(MENU_FILE)})')

    # Scroll back to top, then drag row 0 (id 2) down to row 2 -> 34250
    m.scroll_v(120, 380, steps=16); m.tick(25)
    m.drag_row(0, 2)
    expect(m.fs.get(MENU_FILE) == b'34250\n', f'dragging shown item reorders MENU_FILE ({m.fs.get(MENU_FILE)})')

    # Navbar Restore Defaults button (NAV_VIEW_X = 214..260)
    m.confirms.clear()
    m.tap_at(236, 25); m.settle()
    expect(m.confirms == ['Restore the default Main Menu?'] and m.fs.get(MENU_FILE) == b'12345\n',
           f'Restore Defaults confirms and resets MENU_FILE ({m.confirms}, {m.fs.get(MENU_FILE)})')
    m.destroy()
    expect(not m.bitmaps, f'destroy frees all bitmaps ({m.bitmaps})')


def sections_tests(ctx):
    """Sections: Below the Menu caption, toggle Daily Mix / Recent Albums / Listening Stats, drag-to-reorder, and Restore Defaults."""
    expect = ctx.expect
    m = LVE(files={SECTIONS_FILE: b'drl\n'})
    r, calls = m.open_sym('lvedit_sections_open')
    expect(r == 0 and ('window_open', 'm1plus_lvgl') in calls, f'Sections opens in LVGL ({r}, {calls})')
    expect(m.heading_str('lve_sc_heading', 0) == 'Below the Menu',
           f'Sections has Below the Menu caption ({m.heading_str("lve_sc_heading", 0)!r})')

    # Tap row 0 (Daily Mix) -> off; tap row 1 (Recent Albums) -> off
    m.tap_at(120, NAV_H + CAP_H + ROW_H // 2); m.settle()
    expect(m.fs.get(DAILY_SET_FILE) == b'0\n', f'Daily Mix toggle persists ({m.fs.get(DAILY_SET_FILE)})')
    m.tap_at(120, NAV_H + CAP_H + ROW_H + ROW_H // 2); m.settle()
    expect(m.fs.get(SHELF_FILE) == b'0\n', f'Recent Albums toggle persists ({m.fs.get(SHELF_FILE)})')

    # Drag row 2 (Listening Stats) up to row 0 -> "ldr\n"
    m.drag_row(2, 0)
    expect(m.fs.get(SECTIONS_FILE) == b'ldr\n', f'dragging Listening Stats writes SECTIONS_FILE ({m.fs.get(SECTIONS_FILE)})')

    # Restore Defaults turns all back on and restores "drl\n"
    m.confirms.clear()
    m.tap_at(236, 25); m.settle()
    expect(m.confirms == ['Restore the default sections?'] and m.fs.get(SECTIONS_FILE) == b'drl\n'
           and m.fs.get(DAILY_SET_FILE) == b'1\n' and m.fs.get(SHELF_FILE) == b'1\n',
           f'Restore Defaults resets order & switches ({m.confirms}, {m.fs.get(SECTIONS_FILE)})')
    m.destroy()


def pulldown_tests(ctx):
    """Control Center: Included/More Controls captions, 17 tiles, max-8 toast, toggle, drag-to-reorder, and Restore Defaults."""
    expect = ctx.expect
    m = LVE()
    r, calls = m.open_sym('lvedit_pulldown_open')
    expect(r == 0 and ('window_open', 'm1plus_lvgl') in calls, f'Control Center opens in LVGL ({r}, {calls})')
    expect(m.heading_str('lve_pd_heading', 0) == 'Included Controls'
           and m.heading_str('lve_pd_heading', 1) == 'More Controls',
           f'Control Center has Included/More Controls captions ({m.heading_str("lve_pd_heading", 0)!r}, {m.heading_str("lve_pd_heading", 1)!r})')
    # Long UTF-8 headings (>31 bytes, e.g. Thai 57 bytes) must not truncate mid-character
    m.set_language('th_TH')
    want0, want1 = undo(m.tr('Included Controls')), undo(m.tr('More Controls'))
    expect(m.heading_str('lve_pd_heading', 0) == want0 and m.heading_str('lve_pd_heading', 1) == want1
           and len(want0.encode()) > 31,
           f'Thai Control Center headings fit LVL_HDR_MAX without truncation ({m.heading_str("lve_pd_heading", 0)!r})')
    m.set_language('en_US')

    # Scroll down gently (slow drag, no big fling) to expose row 8 (Sleep Timer, under More Controls) cleanly inside viewport
    m.scroll_v(320, 120, steps=16)
    off = m.call(PSYMS['lvl_off'], count=100000)
    y8 = NAV_H + 2 * CAP_H + 8 * ROW_H + ROW_H // 2 - off
    m.toasts.clear()
    m.tap_at(120, y8); m.settle()
    expect(m.toasts == ['Up to 8 controls'] and PULLDOWN_FILE not in m.fs,
           f'9th tile triggers max-8 toast and does not write ({m.toasts}, {m.fs.get(PULLDOWN_FILE)}, off={off}, y8={y8})')

    # Scroll back to top, hide row 0 (id 0 = Wi-Fi) -> 7 shown: 1234567-089abcdefg
    m.scroll_v(120, 380, steps=16)
    m.tap_at(120, NAV_H + CAP_H + ROW_H // 2); m.settle()
    expect(m.fs.get(PULLDOWN_FILE) == b'1234567-089abcdefg\n',
           f'hiding tile 0 updates PULLDOWN_FILE ({m.fs.get(PULLDOWN_FILE)})')

    # Drag row 0 (id 1 = Bluetooth) to row 2 -> 2314567-089abcdefg
    m.drag_row(0, 2)
    expect(m.fs.get(PULLDOWN_FILE) == b'2314567-089abcdefg\n',
           f'reordering shown tiles persists ({m.fs.get(PULLDOWN_FILE)})')

    # Scroll down gently and enable row 8 (id 8 = Sleep Timer; row 7 is hidden id 0) -> 23145678-09abcdefg
    m.scroll_v(320, 120, steps=16)
    off = m.call(PSYMS['lvl_off'], count=100000)
    y8 = NAV_H + 2 * CAP_H + 8 * ROW_H + ROW_H // 2 - off
    m.tap_at(120, y8); m.settle()
    expect(m.fs.get(PULLDOWN_FILE) == b'23145678-09abcdefg\n',
           f'enabling 8th tile appends to shown ({m.fs.get(PULLDOWN_FILE)})')

    # Restore Defaults confirms and resets to 01234567-89abcdefg
    m.confirms.clear()
    m.tap_at(236, 25); m.settle()
    expect(m.confirms == ['Restore the default controls?'] and m.fs.get(PULLDOWN_FILE) == b'01234567-89abcdefg\n',
           f'Restore Defaults resets Control Center ({m.confirms}, {m.fs.get(PULLDOWN_FILE)})')
    m.destroy()


def lupick_tests(ctx):
    """Update Library > Choose Folders: directory filtering/sorting, chevron probe, left-circle toggle vs tap-to-enter subfolder, Select All, and Scan dialog."""
    expect = ctx.expect
    card = {
        '/mnt/mmc': [
            ('Rock', 4), ('Jazz', 4), ('.hidden', 4), ('lost+found', 4),
            ('System Volume Information', 4), ('track.flac', 8),
        ],
        '/mnt/mmc/Rock': [('Classic', 4), ('Indie', 4)],
        '/mnt/mmc/Rock/Classic': [],
        '/mnt/mmc/Rock/Indie': [],
        '/mnt/mmc/Jazz': [],
    }
    m = LVE(listing=card)
    r, calls = m.open_sym('lvlupick_open')
    expect(r == 0 and ('window_open', 'm1plus_lvgl') in calls, f'Choose Folders opens in LVGL ({r}, {calls})')
    # Let work() probe visible folders for subfolders
    m.tick(6)

    # Check item flags: row 0 (Jazz, leaf) has CHECK and no CHEVRON; row 1 (Rock, has subfolders) has CHECK | CHEVRON
    it_buf = m.alloc(64)
    def item_flags(idx):
        m.u.mem_write(it_buf, bytes(64))
        m.call(PSYMS['lve_lp_item'], a0=idx, a1=it_buf, count=2000000)
        return m.word(it_buf + 20)
    f_jazz, f_rock = item_flags(0), item_flags(1)
    expect((f_jazz & 256) != 0 and (f_jazz & 1) == 0 and (f_rock & 256) != 0 and (f_rock & 1) != 0,
           f'leaf folder has CHECK only, parent folder has CHECK | CHEVRON ({f_jazz:#x}, {f_rock:#x})')

    # LVL_COMPACT + pill[0] -> head_end = 8 + SG_PILL_H + 8 (56), rows start at y = 50 + 56 = 106: row 0 = Jazz, row 1 = Rock
    y0 = NAV_H + 8 + O['SG_PILL_H'] + 8
    # Verify chevron pixels are drawn on row 1 (Rock) at LIST_CHEV_X (288..300) and not on row 0 (Jazz)
    chev_jazz = sum(1 for y in range(y0 + 16, y0 + 36) for x in range(286, 302) if (m.px(x, y) & 0xffffff) != 0)
    chev_rock = sum(1 for y in range(y0 + ROW_H + 16, y0 + ROW_H + 36) for x in range(286, 302) if (m.px(x, y) & 0xffffff) != 0)
    expect(chev_jazz == 0 and chev_rock > 0, f'chevron drawn on Rock ({chev_rock} px), absent on leaf Jazz ({chev_jazz} px)')

    # Tapping left checkbox (x=28) on Rock toggles selection WITHOUT entering /mnt/mmc/Rock
    m.tap_at(28, y0 + ROW_H + ROW_H // 2); m.settle()
    expect(m.call(PSYMS['lve_lp_mark'], a0=1, count=200000) == 1
           and undo(m.read_cstr(m.word(PSYMS['lve_lp'] + 4 + 76))) == 'Choose Folders',
           'tapping left circle on parent folder toggles selection without entering it')
    # Deselect Rock via left checkbox
    m.tap_at(28, y0 + ROW_H + ROW_H // 2); m.settle()
    expect(m.call(PSYMS['lve_lp_mark'], a0=1, count=200000) == 0, 'tapping left circle again deselects Rock')

    # Tapping leaf folder Jazz anywhere (x=120) toggles selection
    m.tap_at(120, y0 + ROW_H // 2); m.settle()
    expect(m.call(PSYMS['lve_lp_mark'], a0=0, count=200000) == 1, 'tapping leaf folder toggles selection')
    m.tap_at(120, y0 + ROW_H // 2); m.settle()
    expect(m.call(PSYMS['lve_lp_mark'], a0=0, count=200000) == 0, 'tapping leaf folder again deselects it')

    # Tapping Rock on body/chevron (x=290) enters /mnt/mmc/Rock cleanly (no long-press needed)
    m.tap_at(290, y0 + ROW_H + ROW_H // 2); m.settle()
    expect(undo(m.read_cstr(m.word(PSYMS['lve_lp'] + 4 + 76))) == 'Rock',
           f'tapping parent folder enters subfolder ({undo(m.read_cstr(m.word(PSYMS["lve_lp"] + 4 + 76)))!r})')
    # Inside Rock: row 0 = Classic, row 1 = Indie; select Classic
    m.tap_at(28, y0 + ROW_H // 2); m.settle()
    expect(m.call(PSYMS['lve_lp_mark'], a0=0, count=200000) == 1, 'selecting subfolder Classic inside Rock works')
    # Back returns to root Choose Folders
    m.tap_at(30, 25); m.settle()
    expect(undo(m.read_cstr(m.word(PSYMS['lve_lp'] + 4 + 76))) == 'Choose Folders', 'Back returns from Rock to root')
    # Selecting Rock at root replaces descendant Classic
    m.tap_at(28, y0 + ROW_H + ROW_H // 2); m.settle()

    # Tap Scan pill (y = 50 + 8 = 58..98, center y = 78)
    m.ops.clear(); m.pushed.clear(); m.scan_ctxs.clear()
    m.tap_at(160, NAV_H + 8 + 20); m.settle()
    expect(m.pushed == ['/mnt/mmc/Rock'] and 'stop_player' in m.ops and 'scanmusic_dialog' in m.ops
           and len(m.scan_ctxs) == 1 and m.scan_ctxs[0][0] != 0 and m.scan_ctxs[0][2] == 1,
           f'Scan pill starts scanmusic_dialog with selected folder deque ({m.pushed}, {m.ops}, {m.scan_ctxs})')
    m.call(PSYMS['lvlupick_scan_done'], count=100000)
    m.destroy()


SECTIONS = [mainmenu_tests, sections_tests, pulldown_tests, lupick_tests]
