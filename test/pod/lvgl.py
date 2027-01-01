"""The LVGL pages (patch/lvhost.c, patch/lvgl/* with LVGL itself), the real compiled payload under Unicorn.
What is proved: the m1plus_lvgl asset; LVGL Albums (four shapes, orders and their files,
headings, rail and card; the list follows the finger, a flick goes as far at any frame rate, ends spring back, a touch
that stops the list opens nothing; taps, the sheet, the buttons; the list is read again in front; one LVGL page over
another), Album page, Now Playing, Queue, Playlists, Artists, Songs and Folders."""
import os, struct
from PIL import Image
from harness import *   # noqa: F401,F403  (test/patch.py initialises the harness before loading a module)
from unicorn.mips_const import UC_MIPS_REG_A0, UC_MIPS_REG_A1, UC_MIPS_REG_A2, UC_MIPS_REG_PC, UC_MIPS_REG_RA, UC_MIPS_REG_V0

W, H, ART = 320, 450, O['ART_SIZE']
WIN = 0x24300000
UI_START = 3000   # ms: the UI's clock (time_now_ms) counts from its own start
LOG = '/mnt/mmc/m1plus.log'
PANEL, SYNC = '/dev/input/event3', '/sys/module/soc_fb/parameters/pan_display_sync'
IRQS = '/proc/interrupts'
UI = os.path.join('rootfs', 'release/assets/default/raw/ui/m1plus_lvgl.bin')
EVENTS = {'down': O['EVT_POINTER_DOWN'], 'move': O['EVT_POINTER_MOVE'], 'up': O['EVT_POINTER_UP'], 'abort': O['EVT_POINTER_ABORT']}
BIG = 400000000   # LVGL's first frame and opening take millions of instructions

def art(i):
    """Album i's picture: one colour, with a white band across its top."""
    c = bytes((40 + 37 * i % 200, 40 + 91 * i % 200, 40 + 13 * i % 200, 255))
    return b'\xff\xff\xff\xff' * (ART * 20) + c * (ART * (ART - 20))

def colour(i): return struct.unpack('<I', art(i)[-4:])[0]

class LVM(Machine):
    def __init__(self, albums=12, arts=None):
        super().__init__()
        self.fs[SORT_FILE] = b'0\n'
        self.fs['/mnt/data/m1plus/nowplaying-tip'] = b'1\n'
        self.window = self.top_main = self.windows['m1plus_lvgl'] = WIN
        self.widget('lv_view')
        for off, v in ((0, 0), (4, 0), (8, W), (0xc, H), (0x44, 0)): self.setword(self.widgets['lv_view'] + off, v)
        self.showlist = [self.record(album=f'Album {i}', artist=f'Artist {i}', path=f'/mnt/mmc/m/{i}/1.flac', rid=i + 1) for i in range(albums)]
        self.load_image = 0
        for i, p in enumerate(cache_paths(self, albums)):
            self.present.add(p); self.files[p] = 4096
            self.images['file://' + p] = (ART, ART, (arts or art)(i))
        self.us, self.areas, self.asked, self.owned = 5000000, [], [], {}   # (the payload's own callocs, and those not freed yet)
        self.fm, self.font = 0x24400000, 0x24400100   # (opaque to the page: the glyphs come from the harness's font_get_glyph)
        self.handlers[PSYMS['ly_font']] = 'ly_font'   # (the fake font has no gamma to install)
        self.handlers[pod.FUNCTIONS['mclGetLyricSize'][2]] = 'mclGetLyricSize'   # (Now Playing from the album page: no lines)
        self.handlers[pod.FUNCTIONS['mclGetPlayType'][2]] = 'mclGetPlayType'
        self.screen(True)

    def _hook(self, u, address, size, _):
        name = self.handlers.get(address, '')
        a0, a1 = u.reg_read(UC_MIPS_REG_A0), u.reg_read(UC_MIPS_REG_A1)
        ret = None
        if name == 'mclGetLyricSize': ret = 0
        elif name == 'ly_font': ret = self.font
        elif name == 'mclGetPlayType': ret = getattr(self, 'kind', 0)
        elif name == 'clock_gettime': self.u.mem_write(a1, struct.pack('<ii', self.us // 1000000, self.us % 1000000 * 1000)); ret = 0
        elif name == 'time_now_ms': ret = self.us // 1000 - UI_START   # (not the kernel's clock, which the panel's times have)
        elif name == 'ioctl' and a0 in self.fds and self.fds[a0][0] == PANEL and a1 == 0x800445a0: ret = 0
        elif name == 'ioctl' and a0 in self.fds and self.fds[a0][0] == PANEL and a1 == 0x40184558:
            a2 = u.reg_read(UC_MIPS_REG_A2)
            self.u.mem_write(a2, struct.pack('<6i', getattr(self, 'panel_press', 0), 0, 1, 0, 0, 0))
            ret = 0
        elif name == 'widget_invalidate_force': self.areas.append(struct.unpack('<4i', self.u.mem_read(a1, 16)) if a1 else None); ret = 0
        elif name == 'timer_add' and a0 == PSYMS['lvh_tick']: self._lvh_period = u.reg_read(UC_MIPS_REG_A2)
        elif name == 'timer_modify': self._lvh_period = a1
        elif name == 'free': self.owned.pop(a0, None)
        elif name == 'calloc':
            super()._hook(u, address, size, _)
            self.asked.append(a0 * a1); self.owned[u.reg_read(UC_MIPS_REG_V0)] = a0 * a1
            return None
        if ret is None: return super()._hook(u, address, size, _)
        u.reg_write(UC_MIPS_REG_V0, ret & 0xffffffff)
        u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))

    def open(self): return self.call(PSYMS['lvalbums_open'], count=BIG)

    def tick(self, n=1, us=16000):
        """n timer ticks; the instructions of the last, on a machine that counts."""
        for _ in range(n):
            self.us += us; self.areas = []
            self.ret = self.call(PSYMS['lvh_tick'], count=BIG)
        return self.icount if self.counting else None

    def point(self, kind, x, y):
        e = self.alloc(0x30); self.u.mem_write(e, bytes(0x30))
        self.setword(e, EVENTS[kind]); self.setword(e + O['PE_X'], x); self.setword(e + O['PE_Y'], y)
        return self.call(PSYMS['lvh_on_touch'], a0=0, a1=e, count=2000000)

    def tap_at(self, x, y):
        """A tap; every call the ticks made."""
        seen = []
        self.point('down', x, y); self.tick(3); self.point('up', x, y)
        for _ in range(3): self.tick(); seen += self.calls
        return seen

    def swipe(self, x0, x1, steps, y=190, release=True):
        self.point('down', x0, y); self.tick()
        for i in range(1, steps + 1): self.point('move', x0 + (x1 - x0) * i // steps, y); self.tick()
        if release: self.point('up', x1, y); self.tick()

    def settle(self, limit=200):
        """Until the shelf stands still and two ticks running drew nothing (or lvh entered rest with ambient animation)."""
        still = 0
        for i in range(limit):
            self.tick()
            resting = not self.moving() and (not self.areas or getattr(self, '_lvh_period', 8) >= 20)
            still = still + 1 if resting else 0
            if still == 2: return i - 1
        raise AssertionError('the page never rests')

    def moving(self): return self.call(PSYMS['lvu_moving'], count=100000)

    def frame(self):
        data, w, h = self.bitmaps[self.word(PSYMS['lvh'] + 12)]
        return bytes(self.u.mem_read(data, w * h * 4))

    def px(self, x, y): return struct.unpack_from('<I', self.frame(), (y * W + x) * 4)[0]

    def destroy(self):
        fn, cx = self.bound[(WIN, O['EVT_DESTROY'])]
        self.call(fn, a0=cx, a1=0, count=20000000)

def page_tests(ctx):
    expect = ctx.expect
    tree = awtk_ui.parse(open(os.path.join(WORK, UI), 'rb').read())
    by = {w.name: w for w in tree.walk() if w.name}
    v = by['lv_view']
    expect(tree.name == 'm1plus_lvgl_page' and (v.x, v.y, v.w, v.h) == (0, 0, W, H) and by['label_title'].get('visible') == 'false', 'one view covers the window; the title label is hidden')
    expect(stock_target(Machine(), asset_tree(os.path.join(WORK, UI)), 160, 225)[-1] == 'lv_view', 'a touch reaches lv_view')
    expect(pod_pages.PAGE_ORDER[-1] == 'm1plus_lvgl' and [p.key for p in pod_pages.EXTRA_PAGES] == ['m1plus_lvgl_fs'], 'm1plus_lvgl is last in PAGE_ORDER and m1plus_lvgl_fs is in EXTRA_PAGES')
    fs_ui = os.path.join('rootfs', 'release/assets/default/raw/ui/m1plus_lvgl_fs.bin')
    fs_tree = awtk_ui.parse(open(os.path.join(WORK, fs_ui), 'rb').read())
    fs_by = {w.name: w for w in fs_tree.walk() if w.name}
    fs_v = fs_by['lv_view']
    expect(fs_tree.name == 'm1plus_lvgl_fs_page' and fs_tree.get('fullscreen') == 'true' and (fs_v.x, fs_v.y, fs_v.w, fs_v.h) == (0, 0, W, 480) and fs_by['label_title'].get('visible') == 'false',
           'm1plus_lvgl_fs is fullscreen 320 x 480 with one lv_view')
    m = LVA(3)
    expect(m.open() == 0 and ('window_open', 'm1plus_lvgl') in m.calls and ('timer_add', PSYMS['lvh_tick'], 8) in m.calls, 'opening the page starts its one timer')
    m.settle()
    m.screen(False); m.point('move', 10, 10); m.point('down', 150, 200); m.point('move', 150, 100); m.tick()
    expect(not m.areas and m.timers[-1][1] == 4000, 'screen off: nothing is drawn, the timer is slow')
    m.screen(True); m.top_main = 0x20001000; m.tick()
    expect(not m.areas, 'nor with another window on top')
    m.top_main = WIN; m.tick()
    expect(bool(m.areas), 'in front again it goes on')
    m.destroy()

# LVGL Albums (patch/lvalbums.c, patch/lvgl/lvalb.c)
VIEW, COLS, RAIL = '/mnt/data/m1plus/albums-view', '/mnt/data/m1plus/albums-cols', '/mnt/data/m1plus-rail'
LIST = {VIEW: b'0\n'}
HEAD, ROW, TOP = O['SG_HDR_H'], O['LIST_ROW_H'], 50 + O['SG_TITLE_H']

NAV_PICS = [n + d for n in ('ah_nav_back', 'pod_nav_coverflow', 'pod_nav_moremid', 'ah_nav_play') for d in ('', '_down')]

class LVA(LVM):
    """Album i is the i-th by title (A00, B01, ...) and the last but i by artist; its one song has year years[i]."""
    def __init__(self, albums=26, files=(), years=(), arts=None, missing=()):
        super().__init__(0)
        names = [(f'Artist {99 - i}', f'{chr(65 + i % 26)}{i:02d}') for i in range(albums)]
        self.showlist = [self.record(album=t, artist=a, path=f'/mnt/mmc/m/{i}/1.flac', rid=i + 1) for i, (a, t) in enumerate(names)]
        self.class_lists[O['CLASS_ALL_SONGS']] = songs = []
        for i, y in enumerate(years):
            songs.append(self.record(album=names[i][1], artist='x', path=f'/mnt/mmc/s/{i}.flac', rid=100 + i)); self.setword(songs[-1] + O['REC_YEAR'], y)
        for i, k in enumerate(names):
            if i in missing: continue
            p = art_file(album_key(*k)); self.present.add(p); self.files[p] = 4096
            self.images['file://' + p] = (ART, ART, (arts or art)(i))
        self.fs.update(dict(files))
        for name in NAV_PICS:
            with Image.open(os.path.join(WORK, 'rootfs/release/assets/default/raw/images/xx', name + '.png')) as im: self.images[name] = (*im.size, im.convert('RGBA').tobytes())

    def open(self): return self.call(PSYMS['lvalbums_open'], count=BIG)

    def span(self):
        """The first and last album in view and the speed."""
        p = self.alloc(8)
        speed = self.call(PSYMS['lvl_window'], a0=p, a1=p + 4, count=100000)
        return self.word(p), self.word(p + 4), speed

    def drag(self, y0, y1, steps, x=150, hold=0, release=True):
        self.point('down', x, y0); self.tick()
        for i in range(1, steps + 1): self.point('move', x, y0 + (y1 - y0) * i // steps); self.tick()
        self.tick(hold)
        if release: self.point('up', x, y1); self.tick()

    def menu(self, row):
        """The "..." card's row, from the top: Search, Grid, List, Title, Artist, Recently Added, Year."""
        self.tap_at(237, 25); self.settle()
        calls = self.tap_at(200, card_y(self, row)); self.settle()
        return calls

def album_page(albums=26, **kw):
    m = LVA(albums, **kw)
    assert m.open() == 0
    m.settle(); m.tick(60)
    return m

def shows(m, x, y, album): return m.px(x, y) == colour(album)

def grid_box(m, i, cols=2):
    """A grid's cell i while the list is at the top: its picture's x, y and side."""
    side = {2: 144, 3: 94, 4: 71}[cols]; colp = {2: 152, 3: 100, 4: 75}[cols]; gap = {2: 10, 3: 6, 4: 4}[cols]
    pitch = {2: 200, 3: 100, 4: 75}[cols]
    return (W - cols * side - (cols - 1) * (colp - side)) // 2 + i % cols * colp, TOP + gap + i // cols * pitch, side

def shrunk(m, i, cols=2):
    """How many px of cell i's left edge are not its cover (on its line at three quarters)."""
    x, y, side = grid_box(m, i, cols)
    return next(d for d in range(side) if m.px(x + d, y + side * 3 // 4) == colour(i))

def lists_press_tests(ctx):
    """A grid's pressed cover shrinks and comes back; a row only lights."""
    expect = ctx.expect
    m = LVD(files={VIEW: b'1\n'}); with_queue(m)
    assert m.open() == 0
    m.settle(); m.tick(60)
    m.swipe(80, 230, 8, y=330); m.tick(30)
    expect(not m.call(PSYMS['lvd_shown'], count=10000), 'dragging across two covers opens neither album')
    m.swipe(80, 230, 8, y=330, release=False)
    m.point('move', 80, 330); m.tick(40)
    expect(not menu(m) and shows(m, 12, 360, 2), 'returning to the pressed cover cannot revive its hold or highlight')
    m.point('up', 80, 330); m.tick(30)
    expect(not m.call(PSYMS['lvd_shown'], count=10000), 'returning to the cover cannot revive its tap')
    m = album_page(files={VIEW: b'1\n'})
    x, y, side = grid_box(m, 2)
    m.point('down', x + 70, y + 70); m.tick(2)
    expect(shrunk(m, 2) == 0, 'a touch shorter than the press delay changes nothing')
    m.tick(4); areas = []
    for _ in range(8): m.tick(); areas += m.areas
    expect(shrunk(m, 2) == 3 and m.px(x + 3, y + side * 3 // 4) == colour(2) and shrunk(m, 1) == 0, f'pressed, it is 0.96 of its side about its centre ({shrunk(m, 2)} px in)')
    expect(areas and all(a[2] <= side and a[3] <= side for a in areas), f'only its cell is drawn ({areas[:3]})')
    m.point('up', x + 70, y + 70); m.settle()
    expect(shrunk(m, 2) == 0, 'and back on release')
    m = album_page(files={VIEW: b'1\n'})
    m.point('down', x + 70, y + 70); m.tick(20); expect(shrunk(m, 2) == 3, 'pressed again')
    m.point('move', x + 70, y + 40); m.tick(); m.point('move', x + 70, y + 70); m.tick(10)
    expect(shrunk(m, 2) == 0 and m.moving(), 'a drag puts it back while the finger is still down')
    m = album_page(files={**LIST, SORT_FILE: b'1\n'}); m.point('down', 150, TOP + 30); m.tick(20)
    expect(m.px(300, TOP + 2) == 0xff343333 and m.px(14, TOP + 30) == colour(25), 'a row lights and its cover keeps its size')

def lists_fade_tests(ctx):
    """A cover ready over its placeholder fades in; one that scrolls in already decoded does not."""
    expect = ctx.expect
    for files, at, what in (({VIEW: b'1\n'}, (220, TOP + 110), 'a grid'), ({**LIST, SORT_FILE: b'1\n'}, (36, TOP + 30), 'rows')):
        first = 1 if VIEW in files and files[VIEW] == b'1\n' else 25
        m = LVA(files=files); assert m.open() == 0
        seen = []
        for _ in range(60): m.tick(); seen.append(m.px(*at))
        steps = sorted(set(seen), key=seen.index)
        expect(seen[-1] == colour(first) and len(steps) >= 6 and seen.index(colour(first)) - seen.index(steps[-2]) <= 2 and 100 <= (seen.index(colour(first)) - seen.index(steps[1])) * 16 <= 140,
               f'{what}: the cover comes in over 120 ms ({len(steps)} shades)')
        expect(not m.moving(), 'then the page rests')
    m = album_page(files={VIEW: b'1\n'})
    n = len(m.loads)
    m.drag(400, 250, 15, hold=10, release=False)
    x, y, side = grid_box(m, 4)
    expect(len(m.loads) == n and m.px(x + 70, y - 142 + 30) == colour(4), 'a cover decoded before it came into view shows whole')

def inked(m, y0, y1, x0=250, x1=320):
    """The leftmost column of x0..x1 with something drawn in rows y0..y1 (a letter's ink; 320 none)."""
    f = m.frame()
    return next((x for x in range(x0, x1) if any(f[(y * W + x) * 4] > 150 for y in range(y0, y1))), 320)

def lists_rail_tests(ctx):
    """The rail's letters bend away from the finger, the bubble follows it, both relax."""
    expect = ctx.expect
    m = album_page(files=LIST)
    top = (H + 50) // 2 - (26 * 13 + 24) // 2 + 12   # the first letter's top
    line = lambda i: (top + 13 * i + 1, top + 13 * i + 12)
    rest = [inked(m, *line(i), x0=290) for i in range(26)]
    m.point('down', 310, top + 13 * 6 + 6); m.tick(3)
    bent = [rest[i] - inked(m, *line(i), x0=240 if i != 6 else 270) for i in range(26)]
    expect(bent[6] >= 12 and bent[5] >= 8 and bent[5] > bent[3] > 0 and not any(bent[i] for i in (0, 1, 11, 12, 20)), f'the letters near the finger bend left, fewer farther off ({bent[:12]})')
    bubble = lambda: [y for y in range(50, H) if m.px(180, y) == 0xff262626]
    a = bubble(); m.point('move', 310, top + 13 * 18 + 6); m.tick(3); b = bubble()
    mid = lambda ys: (ys[0] + ys[-1]) // 2
    expect(a and b and abs(mid(a) - (top + 84)) <= 3 and abs(mid(b) - mid(a) - 156) <= 3, f'the bubble goes down with the finger ({a[:1]}, {b[:1]})')
    m.point('move', 310, H - 1); m.tick(3); c = bubble()
    expect(c and c[-1] <= H - 1 and c[-1] >= H - 20, 'and stops at the foot of the view')
    m.point('up', 310, H - 1); m.tick(2)
    expect(m.moving(), 'on release it relaxes')
    m.settle(); m.tick(20); m.settle()
    last = [inked(m, *line(i), x0=290) for i in range(26)]
    expect(not bubble() and not m.moving() and all(inked(m, *line(i), x0=270) >= 290 for i in range(26)), f'back in line, the bubble gone ({last[:8]})')

def lists_lift_tests(ctx):
    """A grid's long-press sheet shows a compact 44 px rounded cover in its header without lifting/morphing the cell."""
    expect = ctx.expect

    def held(cols=2, i=3):
        m = LVD(files={VIEW: b'1\n', COLS: b'%d\n' % cols}); with_queue(m); assert m.open() == 0; m.settle(); m.tick(60)
        x, y, side = grid_box(m, i, cols)
        m.point('down', x + side // 2, y + side // 2); m.tick(45); m.point('up', x + side // 2, y + side // 2); m.tick(30)
        return m, x, y, side

    def cover(m, i):
        at = cover_box(m, i)
        return at and (at[0], at[1], at[2] - at[0] + 1, at[3] - at[1] + 1)

    sheet_top = lambda m: H - 8 - (14 + 56 + len(menu(m)) * 44 + 6)

    for cols, i in ((2, 3), (3, 1), (4, 5)):
        m, x, y, side = held(cols, i)
        top = sheet_top(m)
        cx, cy, w, h = cover(m, i)
        # (art(i) has a 20/168 white band across its top, so colour(i) starts ~6 px below the cover's top)
        expect(menu(m) and abs(w - 44) <= 3 and abs(h - 38) <= 3 and abs(cx - 20) <= 3 and abs(cy - (top + 26)) <= 3,
               f'{cols} a row: 44 px rounded header thumbnail at ({cx},{cy},{w}x{h}), sheet top {top}')
        expect(m.px(20, top + 20 + 43) != colour(i), f'{cols} a row: header thumbnail has rounded corners')
        expect(not m.moving(), 'and it rests there')
        m.tap_at(160, 60)
        m.settle()
        expect(not menu(m) and abs(cover(m, i)[0] - x) <= 1 and abs(cover(m, i)[2] - side) <= 2 and m.px(x + 2, y + side * 3 // 4) == colour(i),
               f'a touch beside the sheet: the grid cell is intact ({cover(m, i)})')
    m, x, y, side = held()
    top = sheet_top(m)
    m.drag(top + 8, H - 2, 8); m.settle()
    expect(not menu(m) and m.px(x + 2, y + side * 3 // 4) == colour(3), 'and after a pull down')
    m, x, y, side = held()
    pick(m, 'Play Next'); m.settle()
    expect(not menu(m) and m.px(x + 2, y + side * 3 // 4) == colour(3), 'and after a row')
    m = LVD(files={**LIST, SORT_FILE: b'1\n'}); with_queue(m); assert m.open() == 0; m.settle(); m.tick(60); m.point('down', 150, TOP + 30); m.tick(45); m.point('up', 150, TOP + 30); m.tick(30)
    expect(menu(m) and len([1 for y in range(TOP - 50, TOP + 90, 2) if m.px(20, y) == colour(25)]) == 0, 'a row is not raised')

def lists_pull_tests(ctx):
    """A pull from rest at the top past 65 px opens the card's Search; nothing else does."""
    expect = ctx.expect
    opens = lambda seen: [c for c in seen if c[0] in ('navigator_to_with_context', 'window_open')]

    def pulled(ys, files=LIST, **kw):
        m = album_page(files=files, **kw); seen = []
        m.point('down', 150, ys[0]); m.tick()
        for y in ys[1:]: m.point('move', 150, y); m.tick(3); seen += m.calls
        return m, seen

    def lit(m, y1=200):
        f = m.frame()
        return max(f[(y * W + x) * 4] for y in range(52, y1) for x in range(90, 230))

    def release(m, y, seen):
        m.point('up', 150, y)
        for _ in range(6): m.tick(); seen += m.calls
        m.settle()
        return opens(seen)

    m, seen = pulled([150, 170, 190, 210])
    dim = lit(m, 50 + 40)
    expect(0 < dim < 180, f'short of the threshold the word is dim ({dim}, finger 60 px)')
    expect(not release(m, 210, seen), 'and releasing there opens nothing')
    m, seen = pulled([150, 200, 250, 300, 340])
    expect(lit(m, 50 + 60) == 255 and not opens(seen), 'past it the word is white, and nothing opens while the finger is down')
    m.point('up', 150, 340)
    m.tick(1); seen += m.calls
    expect(m.call(PSYMS['lvl_off'], count=10000) == 0,
           f'pull-to-search snaps offset back to 0 immediately on release (off={m.call(PSYMS["lvl_off"], count=10000)})')
    for _ in range(5): m.tick(); seen += m.calls
    m.settle()
    expect(opens(seen), f'releasing opens Search ({seen[-4:]})')
    m, seen = pulled([150, 250, 340, 300, 230, 180])
    expect(not release(m, 180, seen), 'moving back up first: nothing')
    m, seen = pulled([150, 250, 340]); m.point('move', 150, 320); m.tick()
    expect(not release(m, 300, seen), 'nor a release on the way up')
    m, seen = pulled([150, 230, 300, 374])
    for y in (370, 366, 362): m.point('move', 150, y); m.tick(); seen += m.calls
    expect(not release(m, 362, seen), 'nor one only 12 px back up, in 48 ms')
    m = album_page(files={**LIST, SORT_FILE: b'1\n'}, albums=100)
    m.drag(400, 200, 20, hold=10); m.settle(); seen = []
    m.drag(100, 420, 4, release=True)
    for _ in range(200): m.tick(); seen += m.calls
    expect(m.span()[0] == 0 and not opens(seen), 'a fling that arrives at the top opens nothing')
    m.drag(400, 200, 20, hold=10); m.settle(); seen = []
    m.point('down', 150, 100); m.tick()
    for y in (200, 300, 400, 440): m.point('move', 150, y); m.tick(3); seen += m.calls
    expect(not release(m, 440, seen), 'nor a pull that began further down the list')

def lists_swipe_tests(ctx):
    """A song row and an album row swiped: the sheet's actions past 96 px, nothing short of it or for a scroll."""
    expect = ctx.expect
    y = 50 + O['SG_TOP'] + 30 + ROW   # row 1
    strip = 0xff2e2c2c

    def songs(xs, dy=0, y=y):
        m = LVG(); m.show(); m.up_calls.clear(); m.calls = []; seen = []
        m.point('down', xs[0], y); m.tick()
        for k, x in enumerate(xs[1:], 1): m.point('move', x, y + dy * k // (len(xs) - 1)); m.tick(3); seen += m.calls
        return m, seen

    def release(m, x, seen):
        m.point('up', x, y)
        for _ in range(4): m.tick(); seen += m.calls
        m.settle(); m.tick(3)
        return seen

    bright = lambda m, x0, x1: max(m.frame()[(yy * W + x) * 4] for yy in range(y - 28, y + 28) for x in range(x0, x1))
    m, seen = songs([60, 80, 110, 140])
    expect(m.px(3, y - 28) == strip and m.px(75, y) != strip and 60 < bright(m, 20, 68) < 200 and not m.up_calls, 'to the right the row follows the finger, over a dim strip')
    release(m, 140, seen)
    expect(not m.up_calls and m.row(1) == colour(1) and not m.played, 'short of 96 px it springs back and does nothing')
    m, seen = songs([60, 70, 100, 140, 200])
    expect(bright(m, 20, 76) == 255, 'past it the strip is white')
    release(m, 200, seen)
    expect(len(m.up_calls) == 1 and m.up_calls[0][0] == [m.songs[1]] and m.row(1) == colour(1) and not m.played, f'and a release plays it next ({m.up_calls})')
    m, seen = songs([250, 200, 150, 100])
    expect(m.px(W - 30, y - 28) == strip, 'to the left the strip is on the right')
    seen = release(m, 100, seen)
    expect((any(c[0] == 'addMyFav' for c in seen) or m.fav_rows) and not m.up_calls and not m.shown_rm(), 'a release there is Favorite')
    m, seen = songs([10, 60, 120, 200]); release(m, 200, seen)
    expect(not m.up_calls, 'a contact from the left edge is not a swipe')
    m, seen = songs([60, 80, 100, 180], dy=-150)
    expect(m.px(3, y - 28) != strip, 'a vertical drag moves no row')
    release(m, 180, seen); expect(not m.up_calls, 'and acts on nothing')
    m, seen = songs([60, 80]); m.point('move', 80, y + 90); m.tick(3); m.point('move', 200, y + 90); m.tick(3)
    expect(m.px(3, y - 28) == strip and m.px(3, y + 40) != strip, 'once across, the list does not scroll in that contact')
    release(m, 200, seen)
    m, seen = songs([60, 90, 120]); release(m, 120, seen)
    expect(not m.up_calls and not m.played, 'a flick short of the threshold: nothing')
    # albums as a list
    m = LVD(files={**LIST, SORT_FILE: b'1\n'}); with_queue(m); assert m.open() == 0; m.settle(); m.tick(60)
    y = TOP + 30; asked = []
    for xs in ((60, 120, 200), (250, 180, 100)):
        m.point('down', xs[0], y); m.tick()
        for x in xs[1:]: m.point('move', x, y); m.tick(3)
        m.calls = []; m.pk_calls.clear(); m.up_calls.clear(); m.point('up', xs[-1], y); m.tick(4)
        asked.append((len(m.up_calls), len(m.pk_calls))); m.settle(); m.top_main = WIN; m.tick(3); m.settle()
    expect(asked[0][0] == 1 and asked[1] == (0, 1), f'an album row: Play Next to the right, Add to Playlist to the left ({asked})')
    m = album_page(files={VIEW: b'1\n'}); x, by, side = grid_box(m, 0)
    m.point('down', x + 60, by + 60); m.tick(); m.point('move', x + 200, by + 60); m.tick(3)
    expect(m.px(3, by + 3) != strip, 'a grid has no swipes')

def albums_shape_tests(ctx):
    expect = ctx.expect
    for cols, side, colp, pitch, gap in ((2, 144, 152, 200, 10), (3, 94, 100, 100, 6), (4, 71, 75, 75, 4)):
        m = album_page(files={VIEW: b'1\n', COLS: b'%d\n' % cols})
        x0 = (W - cols * side - (cols - 1) * (colp - side)) // 2
        at = [(x0 + i % cols * colp + side // 2, TOP + gap + i // cols * pitch + side * 3 // 4) for i in range(cols * 4)]
        at = [(i, p) for i, p in enumerate(at) if p[1] < H]
        expect(len(at) >= 4 and all(shows(m, *p, i) for i, p in at), f'{cols} covers a row, {side} px, album by album')
        expect(all(a == 255 for a in m.frame()[3::4]), 'every pixel is opaque')
        expect(m.px(x0, TOP + gap) & 0xffffff == 0, 'a cover has round corners')
        expect(all(m.px(x, 40) & 0xffffff for x in range(190, 300)), 'the three buttons are one capsule, without gaps')
        if PERF: m.count()
        m.tick()
        expect(not m.areas, 'at rest a tick draws nothing')
        if PERF: expect(m.icount < 200000, f'idle tick costs {m.icount} instructions')
    m = album_page(files=LIST)
    rows = [TOP + HEAD * (i + 1) + ROW * i + 45 for i in range(3)]
    expect(all(shows(m, 36, y, i) for i, y in enumerate(rows)), 'the list: 52 px covers under their letters')
    expect({ch for ch, px in m.glyphs if px == 12} >= set(map(ord, 'ABCXYZ')), 'the rail has every letter')
    m = album_page(files={**LIST, SORT_FILE: b'1\n'})
    expect(all(shows(m, 36, TOP + ROW * i + 45, 25 - i) for i in range(4)), 'by artist: another order and no headings')
    m = album_page(files={VIEW: b'1\n', COLS: b'3\n'}, missing=(0,))
    expect({ch for ch, px in m.glyphs if px == 15} >= set(map(ord, 'A0')) and shows(m, 160, TOP + 80, 1), 'the wall writes the title on a cover that has no picture')
    m = LVA(26); m.open()
    n = [len(m.loads)]
    for _ in range(6): m.tick(); n.append(len(m.loads))
    deltas = [b - a for a, b in zip(n, n[1:])]
    expect(n[0] >= 2 and max(deltas) <= 6 and deltas[-1] <= 1,
           f'stationary grid bursts visible tiles then prefetches at most one a tick ({n})')
    # While actively scrolling, decoding stays capped at one cover a tick
    m.point('down', 150, 380); m.tick()
    drag_deltas = []
    for y in (330, 280, 230, 180):
        b0 = len(m.loads)
        m.point('move', 150, y); m.tick()
        drag_deltas.append(len(m.loads) - b0)
    m.point('up', 150, 180); m.settle()
    expect(max(drag_deltas) <= 1, f'while scrolling, at most one cover a tick ({drag_deltas})')
    # Switching Grid -> List starts a 150 ms crossfade and preserves scrolled position; tapping navbar title scrolls to top
    m = album_page(files={VIEW: b'1\n', COLS: b'2\n'})
    m.drag(400, 120, 6); m.settle()
    expect(m.call(PSYMS['lvl_off'], count=10000) > 100, 'albums grid scrolls down')
    m.tap_at(237, 25); m.settle()
    m.tap_at(200, card_y(m, 2))
    expect(m.moving() and m.call(PSYMS['lvl_off'], count=10000) > 50,
           f'Grid -> List starts crossfade and keeps position (moving={m.moving()}, off={m.call(PSYMS["lvl_off"], count=10000)})')
    m.settle()
    m.tap_at(160, 25); m.settle()
    expect(m.call(PSYMS['lvl_off'], count=10000) == 0,
           f'tapping navbar title scrolls Albums list to top ({m.call(PSYMS["lvl_off"], count=10000)})')

def albums_order_tests(ctx):
    expect = ctx.expect
    m = album_page(files={VIEW: b'1\n'}, years=[1990 + i for i in range(26)])
    first = lambda side=144, gap=10: next((i for i in range(26) if shows(m, 60, TOP + gap + side * 3 // 4, i)), -1)
    m.menu(4)
    expect(m.fs[SORT_FILE] == b'1\n' and first() == 25, 'the Artist row sorts by artist and is kept')
    m.menu(4)
    expect(m.fs[SORT_FILE] == b'b\n' and first() == 0, 'the ticked row turns the order round')
    m.menu(6)
    expect(m.fs[SORT_FILE] == b'3\n' and first(gap=HEAD) == 25, 'Year: the newest first, under its decade')
    expect({ch for ch, px in m.glyphs if px == 20} >= set(map(ord, '2010s')), 'the heading is the decade')
    m.menu(3)
    expect(m.fs[SORT_FILE] == b'0\n' and first() == 0, 'Title again')
    seen = []
    for _ in range(3): m.menu(1); seen.append((m.fs[VIEW], m.fs[COLS]))
    expect(seen == [(b'1\n', b'3\n'), (b'1\n', b'4\n'), (b'1\n', b'2\n')], f'the ticked Grid row goes through 3, 4 and 2 a row ({seen})')
    m.tap_at(237, 25); m.settle(); m.tap_at(200, 56 + 44 + 50); m.settle()
    expect((m.fs[VIEW], m.fs[COLS]) == (b'1\n', b'3\n'), f'the foot of the ticked Grid row, with its second line, is still Grid ({m.fs[VIEW]}, {m.fs[COLS]})')
    m.menu(1); m.menu(1)
    m.menu(2)
    expect(m.fs[VIEW] == b'0\n' and shows(m, 36, TOP + HEAD + 45, 0), 'the List row')
    m.drag(400, 100, 10, hold=8); m.settle(); a = m.span()[0]
    m.menu(1); b = m.span()
    expect(a > 1 and shows(m, 60, 50 + 10 + 108, a // 2 * 2) and m.fs[COLS] == b'2\n', f'back to the grid: the same size, and the same album at the top ({a}, {b})')
    m.drag(400, 100, 10, hold=8); m.settle(); g = m.span()[0]; m.menu(2); back = m.span()[0]
    expect(g >= 4 and abs(back - g) <= 2 and back < 20, f'grid to list keeps the top album instead of jumping to the end ({g}, {back})')
    calls = m.menu(0)
    expect(('window_open', 'm1plus_lvgl') in calls and m.call(PSYMS['se_eng_lo'], count=1000) == 0
           and m.call(PSYMS['se_eng_hi'], count=1000) == 5 and m.call(PSYMS['se_eng_chip_now'], count=1000) == 2,
           'the Search row opens unified LVGL Search with Albums pre-selected')
    m = album_page(files={**LIST, SORT_FILE: b'3\n'}, years=[1960 + 2 * i for i in range(25)])
    expect(shows(m, 36, TOP + HEAD + 45, 24) and shows(m, 36, TOP + 2 * HEAD + ROW + 45, 23), 'the list by year: a heading a year')
    m.point('down', 310, 280); m.tick(2); m.point('up', 310, 280); m.settle()
    expect(m.span()[0] > 0, 'its rail goes by decades')

def albums_motion_tests(ctx):
    expect = ctx.expect
    gone = []
    for steps in (40, 4):   # 200 px in 640 ms, in 64 ms
        m = album_page(files={**LIST, SORT_FILE: b'1\n'}, albums=100); m.drag(400, 200, steps); m.settle(); gone.append(m.span()[0] * ROW)
    expect(gone[0] < 400 and gone[1] > 1400, f'a slow release goes on for a little, a quick flick for screens ({gone} px)')
    m = album_page(files={**LIST, SORT_FILE: b'1\n'}, albums=100)
    m.drag(400, 200, 20, hold=10, release=False); m.tick()
    moved = next(d for d in range(230) if m.px(36, TOP + 45 - d + 3 * ROW) == colour(96))   # row 3 is album 96 (by artist)
    moved += 12   # (the cover's colour starts 12 px down its row)
    expect(moved == 200, f'the list catches up to the finger 1:1 once dragging ({moved})')
    m.point('up', 150, 200); m.settle(); a = m.span()[0]
    expect(a == (moved - O['SG_TITLE_H']) // ROW, 'let go at rest it stays')
    m.drag(400, 200, 4); n = m.span()
    expect(n[2] > 500, f'a flick goes on ({n[2]} px a second)')
    m.settle(); b = m.span()[0]
    expect(b > a + 5, f'and far past the finger (row {b} from {a})')
    m.drag(400, 100, 3, release=False); m.point('up', 150, 100); m.tick()
    p = m.alloc(8); m.call(PSYMS['lvl_landing'], a0=p, a1=p + 4, count=100000); to = m.word(p); n = len(m.loads)
    while m.moving(): m.tick()
    a = m.span()[0]
    expect(abs(a - to) <= 1 and all(shows(m, 36, TOP - O['SG_TITLE_H'] + ROW * i + 45 - off, 99 - a - i) for off in [next(d for d in range(ROW) if m.px(74, 50 + 2 * ROW - 1 - d) == 0xff222222)] for i in range(1, 5)),
           f'it stops where it said, and the covers are there when it does (row {a}, said {to})')
    m.drag(400, 200, 4); m.tick(4); before = m.span()[0]
    m.point('down', 150, 300); m.tick(14); m.point('up', 150, 300); m.tick(2); calls = m.calls; m.settle()
    expect(m.span()[0] - before <= 2 and not any(c[0] == 'navigator_to_with_context' for c in calls), 'a touch stops it and opens nothing')
    for _ in range(9): m.drag(400, 100, 3)
    m.settle()
    expect(m.span()[1] == 99 and shows(m, 36, H - ROW + 45, 0), 'it stops with the last row at the bottom')
    m.drag(380, 130, 10, release=False)
    expect(m.px(36, H - ROW + 45) != colour(0), 'past the end it gives'); m.point('up', 150, 130); m.settle()
    expect(shows(m, 36, H - ROW + 45, 0), 'and comes back')
    # the same flick at another frame rate
    far = []
    for us in (16000, 32000):
        m = album_page(files={**LIST, SORT_FILE: b'1\n'}, albums=100); m.point('down', 150, 400); m.tick(us=16000)
        for i in range(1, 6): m.point('move', 150, 400 - 40 * i); m.tick(us=16000)
        m.point('up', 150, 200); m.tick(us=16000)
        for _ in range(4000000 // us): m.tick(us=us)
        far.append(m.span()[0])
    expect(abs(far[0] - far[1]) <= 1, f'a flick goes as far at half the frame rate ({far})')
    m = album_page(files=LIST)
    for y, album in ((90, 0), (249, 12), (420, 25)):
        m.point('down', 310, y); m.tick(3)
        first = m.span()
        expect(first[0] <= album <= first[1], f'the rail at y {y} shows album {album} ({first})')
    m.point('up', 310, 420); m.settle()
    expect(shows(m, 36, H - ROW + 45, 25), 'the last letter: the end of the list')

def irqs(n):
    return f'           CPU0       CPU1\n  2:      49488      40807   XBurst2   2  intc\n103:  {n - 30}  30      GPIO  10 goodix,gt9xx\nERR:          0\n'.encode()

class LVP(LVA):
    """The page with the panel's own events: play() gives a contact as the driver reports one."""
    def __init__(self, **kw):
        super().__init__(files={**LIST, SORT_FILE: b'1\n', PANEL: b'', SYNC: b'1\n'}, albums=100, **kw)
        self.setword(self.widgets['lv_view'] + 4, 30)   # (the window is under the status bar)
        self.sync, self.seen = set(), []
        assert self.open() == 0
        self.settle(); self.tick(60)

    def report(self, at, *events):
        self.fs[PANEL] += b''.join(struct.pack('<IIHHi', at // 1000, at % 1000 * 1000, *e) for e in (*events, (0, 0, 0)))

    def play(self, samples, lift, x=150, wait=0, held=False):
        """samples: (ms, screen y); lift: the ms of the release, None: the driver reports none. Then `wait` ms.
        held: the first frame leaves the pressure at 1 (the driver does either)."""
        t0 = self.us // 1000 + 4
        due = [(t0 + ms, y, i) for i, (ms, y) in enumerate(samples)] + ([(t0 + lift, None, 0)] if lift is not None else [])
        end = max(d[0] for d in due) + wait
        while due or self.us // 1000 < end:
            self.us += 8000   # the page's own period: the first two frames come in different ticks
            while due and due[0][0] <= self.us // 1000:
                at, y, i = due.pop(0)
                if y is None: self.report(at, (3, 24, 0))
                elif i == 0: self.report(at, (3, 0, x), (3, 1, y), (3, 24, 1), *([] if held else [(3, 24, 0)]))   # the first frame: mostly pressure 1 and 0
                else: self.report(at, (3, 1, y), *([(3, 24, 1)] if i == 1 else []))
            self.us -= 8000; self.tick(us=8000); self.seen += self.calls; self.sync.add(self.waits())

    def waits(self):
        """The driver's parameter: the last value written."""
        return self.fs[SYNC].split()[-1][-1:]

    def off(self):
        """The first row in view."""
        return self.span()[0]

def albums_panel_tests(ctx):
    expect = ctx.expect
    pages = lambda m: [c for c in m.seen if c[0] == 'navigator_to_with_context']
    m = LVP()
    expect(m.waits() == b'1', 'at rest the panel is waited for, as stock does')
    m.play([(0, 330), (12, 330), (34, 324)], 58); m.settle(); one = m.off()
    expect(one >= 8 and not pages(m), f'a hard flick the panel cut to three samples and 6 px goes on for more than a screen ({one} rows) and opens nothing')
    m.tick(40)
    expect(b'0' in m.sync and m.waits() == b'1', f'while the list moves the panel is not waited for, at rest it is again ({m.sync})')
    m = LVP(); m.play([(0, 330), (12, 318), (34, 296), (46, 284)], 70); m.settle(); slow = m.off()
    m = LVP()
    for i in range(5): m.play([(0, 330), (12, 330)] if i == 3 else [(0, 330), (12, 318), (34, 296), (46, 284)], 40 if i == 3 else 70, wait=150)
    v = m.span()[2]; m.settle()
    expect(m.off() > 3 * slow and v > 1000 and not pages(m), f'flick after flick adds up, and a brush of 0 px between them does not stop it ({m.off()} rows, one flick {slow})')
    m = LVP(); m.play([(0, 300), (12, 300)], 73, wait=60)
    expect(len(pages(m)) == 1, 'a tap opens the album'); expect(m.waits() == b'1', 'with the panel waited for')
    m = LVP(); m.play([(0, 300)], None, wait=120)
    expect(not pages(m), 'one of a single frame, shorter than any tap, does not')
    m = LVP(); m.play([(0, 300)], 73, wait=60, held=True)
    expect(len(pages(m)) == 1, 'a tap of one frame that keeps the pressure does: a finger that does not move sends no more')
    m = LVP(); m.play([(0, 300)], None, wait=200, held=True); early = pages(m); m.play([], 0, wait=60)
    expect(not early and len(pages(m)) == 1, f'when it is let go ({early})')
    m = LVP(); m.play([(0, 300), (12, 300)], None, wait=200); early = pages(m); m.play([], 0, wait=60)
    expect(not early and len(pages(m)) == 1, f'nor does a finger that is still down: its release does ({early})')
    m = LVP(); m.play([(0, 300), (12, 300), (60, 294)], 120, wait=60); expect(not pages(m), 'nor does one that moved 6 px, too slow for a flick')
    m = LVP(); m.play([(0, 330), (12, 318), (34, 296), (46, 284)], 70, wait=100); going = m.moving(); m.play([(0, 300), (12, 300)], 200, wait=60)
    expect(going and not m.moving() and not pages(m), 'a finger on the moving list stops it and opens nothing')
    m.play([(0, 300), (12, 300)], 73, wait=60); expect(not pages(m), 'nor does a second one right after')
    m.play([(0, 300), (12, 300)], 73, wait=60); expect(len(pages(m)) == 1, 'a later one opens')
    m = LVP(); m.play([(0, 330), (12, 320), (34, 300), (46, 280), (58, 260), (70, 240)], 300, wait=60)
    expect(not m.moving() and m.off() <= 1, 'a finger that stood still before it left does not throw the list')
    m = LVP(); m.play([(0, 10), (12, 40), (34, 90), (46, 140)], 70, wait=60)
    expect(m.off() == 0 and not m.moving(), "a pull from the status bar is not the page's")
    m.play([(0, 330), (12, 318), (34, 296), (46, 284)], 70); m.settle()
    expect(m.off() == slow, 'the next contact is')
    # one frame there and no release, then a tap whose first frame keeps the pressure
    m = LVP(); m.play([(0, 10)], None, wait=120); m.play([(0, 300)], 73, wait=60, held=True)
    expect(len(pages(m)) == 1, "nor does a brush of it take the page's next tap")
    m = LVP(); m.top_main = 0x20001000; m.play([(0, 300)], None, wait=50); m.top_main = WIN; m.tick(5); m.play([(0, 300)], 73, wait=60, held=True)
    expect(len(pages(m)) == 1, 'or one of another window')
    m = LVP(); m.top_main = 0x20001000; m.play([(0, 330), (12, 300), (34, 250)], 70, wait=50); m.top_main = WIN; m.tick(5)
    expect(m.off() == 0 and not m.moving(), 'nor is one another window had')
    m.top_window = 0x20002000; m.play([(0, 330), (12, 300), (34, 250)], 70, wait=50); m.top_window = 0; m.tick(5)
    expect(m.off() == 0 and not m.moving() and not pages(m), 'nor is one a dialog over the page had')
    # A Back tap on an AWTK window above us (still unread in /dev/input/event3 when it closes) must not leak to us
    m.top_main = 0x20001000; m.tick(1)
    t0 = m.us // 1000 + 4
    m.report(t0, (3, 0, 30), (3, 1, 55), (3, 24, 1)); m.report(t0 + 40, (3, 24, 0)); m.us += 50000
    m.top_main = WIN; m.seen.clear(); m.tick(5); m.seen += m.calls
    expect('navigator_back' not in [c[0] for c in m.seen], f'stale Back tap from closed AWTK window is dropped ({m.seen})')
    # Same for a tap that just dismissed a dialog over us before our next tick ran
    m.top_window = 0x20002000; m.tick(1)
    t0 = m.us // 1000 + 4
    m.report(t0, (3, 0, 30), (3, 1, 55), (3, 24, 1)); m.report(t0 + 40, (3, 24, 0)); m.us += 50000
    m.top_window = 0; m.seen.clear(); m.tick(5); m.seen += m.calls
    expect('navigator_back' not in [c[0] for c in m.seen], f'stale tap from dismissed dialog is dropped ({m.seen})')
    # Holding an album row while a dialog appears must abort (LVU_ABORT), not activate the row behind the dialog
    m.seen.clear()
    t0 = m.us // 1000 + 4
    m.report(t0, (3, 0, 100), (3, 1, 150), (3, 24, 1)); m.us += 16000; m.tick(2); m.seen += m.calls
    m.top_window = 0x20002000; m.us += 16000; m.tick(3); m.seen += m.calls
    expect(not pages(m) and not any(c[0] in ('navigator_to_with_context', 'window_open') for c in m.seen),
           f'dialog interrupting a held row cancels via LVU_ABORT without opening behind dialog ({m.seen})')
    m.report(t0 + 60, (3, 24, 0)); m.us += 50000; m.top_window = 0; m.seen.clear(); m.tick(5); m.seen += m.calls
    expect(not pages(m), f'releasing after dialog dismisses does not activate the cancelled row ({m.seen})')
    # EV_SYN / SYN_DROPPED (evdev overflow) aborts stuck contact and lets the next flick scroll cleanly
    m.seen.clear(); m.panel_press = 0
    t0 = m.us // 1000 + 4
    m.report(t0, (3, 0, 100), (3, 1, 200), (3, 24, 1)); m.us += 16000; m.tick(2)
    m.fs[PANEL] += struct.pack('<IIHHi', (t0 + 20) // 1000, (t0 + 20) % 1000 * 1000, 0, 3, 0)  # EV_SYN, SYN_DROPPED
    m.us += 24000; m.tick(2); m.seen += m.calls
    expect(not pages(m), f'SYN_DROPPED aborts without opening a row ({m.seen})')
    m.play([(0, 330), (12, 300), (34, 260)], 70); m.settle()
    expect(m.off() > 0, f'touch recovers immediately after SYN_DROPPED ({m.off()})')
    # Silent lost release (stuck LVH_ON > 250 ms with kernel ABS_PRESSURE == 0) recovers via EVIOCGABS without locking screen
    m = LVP(); m.panel_press = 1
    t0 = m.us // 1000 + 4
    m.report(t0, (3, 0, 100), (3, 1, 200), (3, 24, 1)); m.us += 16000; m.tick(2)
    # Real long-press: pressure stays 1 for > 300 ms -> must NOT falsely abort
    m.tick(20, us=16000)
    expect(m.word(PSYMS['lvh'] + 0) != 0 and not pages(m), 'held finger with ABS_PRESSURE=1 stays active across EVIOCGABS poll')
    # Now drop release silently (kernel pressure becomes 0 without an event) -> recovers after 250 ms
    m.panel_press = 0; m.tick(20, us=16000)
    m.play([(0, 330), (12, 300), (34, 260)], 70); m.settle()
    expect(m.off() > 0, f'stuck-down touch recovers via EVIOCGABS(ABS_PRESSURE) when kernel reports released ({m.off()})')
    # Regression S3: Screen Rotation (ROTATEMODE == 1) rotates raw /dev/input/event3 coordinates by 180 deg
    m = LVP(); m.setword(pod.DATA['ROTATEMODE'][0], 1); m.seen.clear()
    # Raw (319 - 30, 479 - 55) = (289, 424) rotates 180 deg -> (30, 55) -> local (30, 25) = Back button!
    m.play([(0, 424)], 40, x=289, wait=20, held=True)
    m.setword(pod.DATA['ROTATEMODE'][0], 0)
    expect('navigator_back' in [c[0] for c in m.seen],
           f'ROTATEMODE=1 rotates evdev raw (289, 424) -> Back (30, 25) ({m.seen})')
    m.destroy()
    expect(not [f for f in m.fds.values() if f[0] == PANEL] and m.waits() == b'1', 'closing the page closes the panel')
    # back from an end
    far = {}
    for wait in (0, 80, 1000):
        m = LVP()
        for _ in range(9): m.play([(0, 300), (12, 270), (34, 240), (46, 210), (58, 180), (70, 150)], 94, wait=60)
        while m.span()[1] < 99: m.tick(us=8000)
        m.tick(wait // 8 + 1, us=8000); m.play([(0, 300), (12, 312), (34, 325)], 52); m.settle(); far[wait] = m.off()
    expect(max(far.values()) - min(far.values()) <= 4 and max(far.values()) < 86, f'a flick back goes as far while the list still springs back from its end as at rest ({far})')
    # the feel, a series the panel cuts short, and the log
    flick, stub, none = [(0, 330), (12, 306), (34, 262), (46, 238)], [(0, 330), (12, 318), (34, 305)], [(0, 330), (12, 330)]
    m = LVP(); m.fs[IRQS] = irqs(100); m.tick(10); m.play(flick, 70); v = m.span()[2]
    expect(2200 <= v <= 2700, f"a quick flick leaves faster than the finger's 2000 px a second ({v})")
    m.play(flick, 70, wait=150); m.play(flick, 70); fast = m.span()[2]; m.tick(9); m.play(stub, 58); cut = m.span()[2]
    expect(v < fast <= 9000 and cut >= fast * 0.95, f'a series goes faster, and a stroke the panel cut short does not slow it ({v}, {fast}, {cut})')
    m.tick(9); m.play(none, 80); brush = m.span()[2]
    expect(brush >= fast * 0.9 and not pages(m), f'nor does one of which it saw no movement ({brush})')
    m.tick(9); m.play(none, 200, wait=20)
    expect(not m.moving() and not pages(m), 'a finger that stays stops the list')
    # Default (no /mnt/mmc/m1plus-log): closing page must NOT write any log file and never reads /proc/interrupts
    m_nolog = LVP(); m_nolog.play(none, 73, wait=0); m_nolog.destroy()
    expect(LOG not in m_nolog.fs and '/mnt/mmc/m1plus-lvgl.log' not in m_nolog.fs,
           'without /mnt/mmc/m1plus-log, closing LVGL page writes no log file')
    expect(not any(c[0] == 'open' and c[1] == IRQS for c in m_nolog.calls),
           'touch handling never reads /proc/interrupts')
    # Opt-in (/mnt/mmc/m1plus-log present): closing page appends to shared /mnt/mmc/m1plus.log (no separate lvgl log)
    m.present.add('/mnt/mmc/m1plus-log')
    m.play(none, 73, wait=0)
    m.destroy(); log = m.fs[LOG].decode()
    expect('/mnt/mmc/m1plus-lvgl.log' not in m.fs and 'touch from the panel' in log and '  f at ' in log and '  b at ' in log and 'set 0: ' in log,
           'the shared log has the gestures and where the touches came from (no separate m1plus-lvgl.log)')
    # Size cap: once /mnt/mmc/m1plus.log reaches 512 KiB, lvh_log stops appending
    m_cap = LVP(); m_cap.present.add('/mnt/mmc/m1plus-log'); m_cap.fs[LOG] = b'x' * (512 * 1024)
    m_cap.destroy()
    expect(len(m_cap.fs[LOG]) == 512 * 1024, f'log stops appending at 512 KiB cap ({len(m_cap.fs[LOG])})')
    # Action queue (lvu_ask): continuous slider moves coalesce in place and never drop terminal release/save actions
    mq = LVP()
    for v in range(50):
        mq.call(PSYMS['lvu_ask'], a0=211, a1=(1 << 12) | v, count=100000)  # LVC_SLIDE (item 1)
    mq.call(PSYMS['lvu_ask'], a0=212, a1=(1 << 12) | 50, count=100000)     # LVC_SLIDE_END (item 1)
    argp = mq.alloc(4)
    got = []
    for _ in range(10):
        w = mq.call(PSYMS['lvu_acted'], a0=argp, count=100000)
        if w == 0xffffffff: break
        got.append((w, mq.word(argp)))
    expect(got == [(211, (1 << 12) | 49), (212, (1 << 12) | 50)],
           f'50 LVC_SLIDE + LVC_SLIDE_END coalesce to 2 actions without dropping release ({got})')
    # Extreme stall overflow (> ACTS distinct actions): terminal release is preserved, never dropped
    for k in range(40):
        mq.call(PSYMS['lvu_ask'], a0=1000 + k, a1=k, count=100000)
    mq.call(PSYMS['lvu_ask'], a0=212, a1=99, count=100000)  # LVC_SLIDE_END
    got = []
    for _ in range(40):
        w = mq.call(PSYMS['lvu_acted'], a0=argp, count=100000)
        if w == 0xffffffff: break
        got.append((w, mq.word(argp)))
    expect(got and got[-1] == (212, 99), f'overflowing queue preserves newest terminal action ({got[-3:]})')
    mq.destroy()

AP = sibling('albumpage')
TITLES = ['So What', 'Freddie Freeloader', 'Blue in Green', 'All Blues', 'A title much too long for the row it is in, live', 'Flamenco Sketches']

class LVD(LVA, AP.AM):
    """LVGL Albums with tracks in every album: the album page over it (patch/lvalbum.c), or alone."""
    free_row = False   # (the machine's lists share their records; Albums has its own on the device)

    def __init__(self, albums=26, tracks=12, files=None, discs=None, **kw):
        super().__init__(albums, files=LIST if files is None else files, **kw)
        self.setword(AP.SEL_VEC, self.alloc(8))
        self.real_album = self.stock_songlist = True
        self.class_lists[O['CLASS_ALBUMS']] = self.showlist
        self.album_tracks = {}
        for i, row in enumerate(self.showlist):
            album, artist = (self.read_cstr(self.word(row + O[k])) for k in ('REC_ALBUM', 'REC_ARTIST'))
            recs = self.album_tracks[album] = []
            for t in range(tracks):
                path = f'/mnt/mmc/m/{i}/{t + 1}.flac'
                recs.append(self.record(album=album, artist=artist, path=path, title=TITLES[t % len(TITLES)], name=f'{t}.flac', rid=5000 + 100 * i + t))
                self.setword(recs[-1] + O['REC_YEAR'], 1959); self.present.add(path)
                if discs: self.setword(recs[-1] + O['REC_DISC'], discs[t])
        self.songs = self.album_tracks.get('D03', [])
        for name in ('pod_nav_more', 'ah_pill', 'ah_pill_down', 'ah_shuffle', 'ah_shuffle_down', 'ah_play', 'ah_wave', 'rm_dots', 'sg_star'):
            with Image.open(os.path.join(WORK, 'rootfs/release/assets/default/raw/images/xx', name + '.png')) as im: self.images[name] = (*im.size, im.convert('RGBA').tobytes())
        self.with_bar()

def albums_coast_tests(ctx):
    """How the list comes to rest: soon, and by even steps though the frames start unevenly."""
    expect = ctx.expect

    def line(m):
        """Where the first line between two rows is, in px down the view."""
        data = m.frame()
        return next(d for d in range(ROW) if struct.unpack_from('<I', data, ((50 + ROW + d) * W + 74) * 4)[0] == 0xff222222)

    def coast(slowly):
        """The px of each frame after a release, the main loop starting frames 8 to 25 ms apart, and the ms until it stands."""
        m = LVP(); m.play([(0, 330), (12, 318), (34, 296), (46, 284)], 70); m.settle()   # (away from the top and its title)
        m.tick(40); m.play([(i * 12, 330 - i * slowly) for i in range(12)], 156)
        steps, ms, was, gaps = [], 0, line(m), (17, 10, 24, 16, 9, 25, 16)
        while m.moving():
            gap = gaps[len(steps) % len(gaps)]; m.tick(us=gap * 1000); ms += gap
            now = line(m); steps.append((was - now) % ROW); was = now
        return steps, ms
    steps, ms = coast(5)
    expect(180 <= ms <= 450 and sum(steps) > 40, f'a slow release comes to rest crisply ({ms} ms, {sum(steps)} px)')
    expect(all(b <= a + 1 for a, b in zip(steps, steps[1:])), f'and no frame moves it more than a px further than the one before ({steps})')

    def lifted(tail, lift):
        """The frames that still move the list after a drag of 100 px, a rest (the panel reports none) and `tail`."""
        m = LVP(); m.play([(0, 330), (12, 318), (34, 296), (46, 284)], 70); m.settle(); m.tick(40); m.panel_press = 1
        m.play([(i * 12, 330 - i * 10) for i in range(11)] + tail, lift); was, moved = line(m), 0
        while m.moving(): m.tick(us=16667); now = line(m); moved += now != was; was = now
        return moved
    for name, tail in (('on', [(500, 228), (512, 225), (524, 220)]), ('back', [(500, 232), (512, 236)]), ('soon', [(270, 227), (282, 222)])):
        n = lifted(tail, tail[-1][0] + 24); expect(n == 0, f'a finger that rested and shifts as it lifts leaves the list where it is ({name}: {n} frames)')
    n = lifted([(500, 220), (512, 200), (524, 180)], 548); expect(n > 10, f'a flick after a rest still flings ({n} frames)')

class LVDP(LVP, LVD):
    """The album page (D03's) with the panel's own events, and its menus."""
    def __init__(self):
        LVD.__init__(self, files={VIEW: b'1\n', PANEL: b'', SYNC: b'1\n'})
        self.setword(self.widgets['lv_view'] + 4, 30)
        self.sync, self.seen = set(), []
        with_queue(self); assert self.open() == 0
        self.settle(); self.tick(60); self.play([(0, 360), (12, 360)], 73, x=230, wait=60); self.settle(); self.tick(60)

def with_queue(m):
    """What the row menu's acts call (Play Next, the picker), and the page's widgets."""
    sibling('rowmenu').with_menu(m)
    for n in AP.WIDGETS: m.widget(n)

def menu(m):
    """The words of LVGL's active menu page, [] while none is open (patch/lvgl/lvmenu.c mnu)."""
    at = PSYMS['mnu']
    if not m.word(at + 244): return []
    if m.word(at + 548) > 1 and m.word(at + 552) == 1:
        return [m.read_cstr(m.word(at + 304 + 20 * i)) for i in range(m.word(at + 544))]
    return [m.read_cstr(m.word(at + 20 * i)) for i in range(m.word(at + 240))]

def card_y(m, row):
    """The middle of the open "..." card's row: a row with a second line is taller."""
    high = [52 if m.word(PSYMS['mnu'] + 20 * i + 4) else 44 for i in range(row + 1)]
    return 56 + sum(high[:-1]) + high[-1] // 2

def pick(m, word):
    """Taps that row of the open menu once it stands; the calls."""
    m.tick(20); words = menu(m); at = PSYMS['mnu']
    if m.word(at + 244) == 2:
        top = H - 8 - m.word(at + 268) + 14 + (12 if m.word(at + 548) > 1 else 0) + (56 if m.word(at + 292) else 0)
        y = top + 44 * words.index(word) + 22
    else:
        y = card_y(m, words.index(word))
    return m.tap_at(280, y)

def sheet_page(m):
    """The open sheet's second page."""
    m.tick(20); m.swipe(270, 50, 5, y=360); m.settle(); m.tick(20)

def cover_box(m, album):
    """Where that album's colour is: its box on the screen."""
    data, want = m.frame(), struct.pack('<I', colour(album))
    at = [(x, y) for y in range(0, H, 2) for x in range(0, W, 2) if data[(y * W + x) * 4:][:4] == want]
    return at and (min(p[0] for p in at), min(p[1] for p in at), max(p[0] for p in at), max(p[1] for p in at))

def album_shown(files={VIEW: b'1\n'}, at=(230, 330), **kw):
    """LVGL Albums as a grid, album D03 tapped: its page is on the way."""
    m = LVD(files=files, **kw); with_queue(m)
    assert m.open() == 0
    m.settle(); m.tick(60); m.start = cover_box(m, 3); m.opening = [c[0] for c in m.tap_at(*at)]; return m

SHUFFLED = '/mnt/data/m1plus/playback-shuffle'

def play_mode(m):
    """(stock's mode, the Shuffle flag as saved)."""
    return m.mode, m.fs.get(SHUFFLED)

def album_way_tests(ctx):
    """The album page over LVGL Albums: the cover's way there and back (patch/lvgl/lvdet.c)."""
    expect = ctx.expect
    names = lambda m: [c[0] for c in m.calls]
    cover, shown = cover_box, album_shown
    white = lambda m, x, y: m.px(x, y) & 0xffffff == 0xffffff

    m = shown(); way = []
    while m.moving(): m.tick(us=16667); way.append(cover(m, 3))
    expect(not [c for c in m.calls if c[0] in ('window_open', 'navigator_to_with_context')], 'the album opens in the same window')
    expect(m.opening.count('loadAlbumdetailList') == 1 and not {'loadAlbumList', 'loadLocalClassList'} & set(m.opening), 'with one query, its tracks')
    expect(m.start[0] > 160 and 80 <= way[-1][0] <= 84 and way[-1][3] in (208, 209), f'its cover goes from its cell to the header ({m.start}, {way[-1]})')
    expect(all(a[0] >= b[0] and a[1] >= b[1] for a, b in zip(way, way[1:])) and len(way) <= 20, f'without a step back, in a third of a second ({way})')
    expect(white(m, 120, 314) and white(m, 260, 314), 'the Play pill is there')
    bar = m.bar_styles(); expect(bar and bar[-1] & 0xffffff, f'the status bar takes its colour ({bar[-1:]})')
    m.point('down', 30, 25); m.tick(3); m.point('up', 30, 25)
    m.tick(7, us=16667); mid_closing = m.moving()
    # By mid-close (det.p < TEXT_FROM), Album Detail's nav controls are already gone while the cover is still flying
    expect(mid_closing and m.call(PSYMS['lvd_shown'], count=1000) < 90, 'Album Detail nav fades out before close morph finishes')
    m.settle()
    expect(cover(m, 3) == m.start and 'navigator_back' not in names(m), 'Back takes the cover to its cell, in the same window')
    m.tick(3); expect(m.bar_styles()[-1] & 0xffffff == O['NP_BAR_STOCK'] & 0xffffff, 'and the status bar is black again')
    m.tap_at(230, 330); m.settle(); expect(80 <= cover(m, 3)[0] <= 84, 'it opens again'); m.destroy()
    kept = dict(m.owned)   # (the favourites' table, patch/favset.c: one for the session)
    expect(list(kept.values()) == [65536] and not m.bitmaps, f'closed with the album open, the page frees every block ({list(kept.values())})')
    m.open(); m.settle(); m.tap_at(230, 330); m.settle(); m.destroy(); expect(m.owned == kept, 'every time')
    m = shown(); m.tick(2); half = cover(m, 3); m.point('down', 30, 25); m.tick(1); m.point('up', 30, 25); m.settle()
    expect(half != m.start and cover(m, 3) == m.start, 'Back on the way turns it round')
    # Scrolled past the header's cover, the page closes at the pace it always does, but no cover flies to the cell
    def closing(drags):
        m = shown(); m.settle()
        for _ in range(drags): m.drag(380, 120, 10, hold=8); m.settle()
        off, seen, pace, cell = m.call(PSYMS['lvd_off'], count=1000), [], [], []
        m.point('down', 30, 25); m.tick(3); m.point('up', 30, 25)
        for _ in range(60):
            m.tick(us=16667); seen += names(m)
            pace.append(m.call(PSYMS['lvd_shown'], count=1000)); cell.append(m.px(m.start[0] + 8, m.start[1] + 8))
        return m, off, seen, pace, cell
    top, off0, _, pace0, _ = closing(0)
    m, off, seen, pace, cell = closing(3)
    expect(off0 == 0 and off >= O['AH_ART'] and pace == pace0 and len(set(pace)) > 6, f'a scrolled album closes as one at its top does ({off}, {pace[:24]}, {pace0[:24]})')
    near = [sum(abs((c >> k & 255) - (colour(3) >> k & 255)) for k in (0, 8, 16)) for c in cell]
    expect(near[-1] == 0 and all(a >= b for a, b in zip(near, near[1:])), f'its cell has its picture all along, coming out under the page ({near[:24]})')
    expect(cover(m, 3) == m.start and 'navigator_back' not in seen, f'and the page below is as it was ({cover(m, 3)})')
    expect(m.bar_styles()[-1] & 0xffffff == O['NP_BAR_STOCK'] & 0xffffff, 'with a black status bar')
    top.destroy()
    # A track tap queued in the same tick right after Back on a scrolled album must not start playback
    mp = LVDP()
    for _ in range(3): mp.play([(0, 400), (16, 320), (32, 220), (48, 120)], 64, x=160, wait=200); mp.settle()
    off2 = mp.call(PSYMS['lvd_off'], count=1000)
    mp.played = None
    t0 = mp.us // 1000 + 4
    mp.report(t0, (3, 0, 30), (3, 1, 55), (3, 24, 1))
    mp.report(t0 + 20, (3, 24, 0))
    mp.report(t0 + 100, (3, 0, 120), (3, 1, 380), (3, 24, 1))
    mp.report(t0 + 160, (3, 24, 0))
    mp.us = (t0 + 170) * 1000; mp.tick(1)
    lvp1 = mp.call(PSYMS['lvp_on'], count=1000)
    mp.settle(); mp.tick(20)
    expect(off2 >= O['AH_ART'] and mp.played is None and lvp1 == 0 and mp.call(PSYMS['lvd_shown'], count=1000) == 0,
           f'track tap queued in the same tick after Back does not play (off={off2}, played={mp.played}, lvp1={lvp1})')
    mp.destroy()
    m.destroy()

def album_page_tests(ctx):
    """What the album page does (patch/lvalbum.c)."""
    expect = ctx.expect
    cover, shown = cover_box, album_shown
    m = shown(); m.settle(); m.tick(20); m.drag(400, 320, 8, hold=8); m.settle(); small = cover(m, 3)
    expect(small is None or small == [] or small[2] - small[0] < 150, f'scrolled, the cover is smaller ({small})')
    m = shown(); m.settle(); m.tick(20); m.drag(150, 260, 8, release=False); big = cover(m, 3)
    expect(big[2] - big[0] > 170, f'pulled down, it grows ({big})'); m.point('up', 150, 260); m.settle(); expect(cover(m, 3)[2] - cover(m, 3)[0] < 160, 'and comes back')
    row = O['AH_HDR_H'] + 20
    for what, (x, y), at in (('Play', (180, 314), 0), ('a track', (120, row + O['AB_ROW_H']), 1)):
        m = shown(files={VIEW: b'1\n', SHUFFLED: b'1\n'}); m.mode = O['MODE_REPEAT_ONE']; m.settle(); m.tick(20); m.tap_at(x, y); m.settle(); m.tick(2)
        expect(m.played and m.played[1] == at, f'{what} plays track {at} ({m.played})')
        want = (O['MODE_REPEAT_ONE'], b'1\n') if at else (O['MODE_ORDER'], b'0\n')
        expect(play_mode(m) == want, f'{what}: Shuffle and Repeat one {"stay on" if at else "go off"} ({play_mode(m)})')
    m = shown(); m.settle(); m.tick(20); m.tap_at(63, 314); m.settle(); m.tick(2); expect(m.played, 'so does Shuffle')
    m = shown(); m.windows['playing_page'] = 0x24700000; m.settle(); m.tick(20); to = [c for c in m.tap_at(180, 314) if c[0] == 'navigator_to_with_context']
    expect(to and to[0][1] == 'playing_page' and to[0][2] == 0, f'with a stock-drawn Now Playing page underneath, that one ({to})')
    m = shown(); m.settle(); m.tick(20); m.playing = ('0.flac', '/mnt/mmc/m/3/1.flac', 0); m.tick(80)
    data = m.frame(); expect(any(data[(y * W + x) * 4 + 1] > 120 for y in range(O['AH_HDR_H'] + 20, O['AH_HDR_H'] + 32) for x in range(20, 32)), 'the playing track has the wave')
    m = LVD(files={VIEW: b'1\n'}); with_queue(m)
    for rec in m.album_tracks['D03'] + [m.showlist[3]]: m.setword(rec + O['REC_ARTIST'], m.cstr('An artist with a name that is much too long for one line of the page'))
    m.open(); m.settle(); m.tick(60); m.tap_at(230, 330); m.settle(); m.tick(20); data = m.frame(); y0 = O['AH_ARTIST_Y']
    ink = [x for x in range(W) if any(data[(y * W + x) * 4 + 1] > 120 for y in range(y0, y0 + O['AH_ARTIST_H']))]
    expect(ink and ink[0] >= O['AH_TEXT_X'] and ink[-1] < O['AH_TEXT_X'] + O['AH_TEXT_W'], f'a long artist is cut to its line ({ink[:1]}, {ink[-1:]})')

def glyph_store_tests(ctx):
    """More characters than one glyph store holds go by: what is on the screen is never asked for again (patch/lvgl/lvcore.c)."""
    expect = ctx.expect
    m = LVA(130, files=LIST)
    for i, rec in enumerate(m.showlist): m.setword(rec + O['REC_ALBUM'], m.cstr(''.join(chr(0x4e00 + 10 * i + k) for k in range(10))))
    asked = {}; m.glyphs = []; assert m.open() == 0
    def note():
        for g in m.glyphs: asked[g] = asked.get(g, 0) + 1
        m.glyphs = []
    m.settle(); note()
    for _ in range(26):
        m.drag(420, 80, 8, hold=8)
        note()
    cjk = {g: n for g, n in asked.items() if g[0] >= 0x4e00}
    expect(len(cjk) > 1100 and max(cjk.values()) == 1, f'each of {len(cjk)} characters is rasterized once while the list goes by (most: {max(cjk.values())})')
    expect(list(m.owned.values()).count(256 * 1024) == 2,
           f'both glyph stores allocate 256 KB mask buffers ({sorted(m.owned.values())})')
    m.destroy()
    expect(256 * 1024 not in m.owned.values() and not m.bitmaps, f'glyph stores freed on destroy ({list(m.owned.values())})')
    # Cross-page persistence: switching between LVGL pages keeps cached glyphs and UI icons until theme/language change or full exit
    m = LVS()
    for extra in ('pod_chev', 'pod_nav_more', 'pod_nav_more_down'):
        with Image.open(os.path.join(WORK, 'rootfs/release/assets/default/raw/images/xx', extra + '.png')) as im:
            m.images[extra] = (*im.size, im.convert('RGBA').tobytes())
    m.settle(); m.tick(10)
    m.glyphs = []; seen = []
    m.above()
    for _ in range(30): m.tick(); seen += m.calls
    m.settle()
    m.glyphs = []; seen = []
    m.leave()
    for _ in range(40): m.tick(); seen += m.calls
    m.settle()
    woke_icons = [c[1] for c in seen if c[0] == 'widget_load_image' and not str(c[1]).startswith('file://')]
    expect(not m.glyphs and not woke_icons,
           f'returning to a parked LVGL page reuses cached glyphs and UI icons (glyphs={len(m.glyphs)}, icons={woke_icons})')
    # Live relight flushes both caches so icons and glyphs re-render for the new theme
    m.glyphs = []; seen = []
    m.call(PSYMS['lvh_relight'], count=BIG); m.tick(); seen += m.calls
    relight_icons = [c[1] for c in seen if c[0] == 'widget_load_image' and not str(c[1]).startswith('file://')]
    expect(bool(m.glyphs) and bool(relight_icons),
           f'lvh_relight invalidates persistent glyph and icon caches (glyphs={len(m.glyphs)}, icons={len(relight_icons)})')
    m.destroy()
    expect(not m.owned and not m.bitmaps, f'closing the last LVGL window frees persistent caches ({list(m.owned.values())})')

def album_tracks_tests(ctx):
    """The album page's tracks: discs, the length, a list read again (patch/lvalbum.c)."""
    expect = ctx.expect
    cover, shown = cover_box, album_shown
    m = shown(discs=[1] * 6 + [2] * 6); m.settle(); m.tick(20)
    m.tap_at(120, O['AH_HDR_H'] + 20); m.settle(); m.tick(2); expect(not m.played, 'a disc heading takes no tap')
    m.tap_at(120, O['AH_HDR_H'] + O['AB_DISC_H'] + 20); m.settle(); m.tick(2); expect(m.played and m.played[1] == 0, 'the row under it does')
    # Album page track swipe: right -> Play Next, left -> Favorite
    m = shown(); m.settle(); m.tick(20)
    ry = O['AH_HDR_H'] + O['AB_ROW_H'] + 20
    m.up_calls.clear()
    m.point('down', 40, ry); m.tick(1)
    for x in (90, 140, 190): m.point('move', x, ry); m.tick(1)
    m.point('up', 190, ry); m.settle(); m.tick(5)
    expect(len(m.up_calls) == 1 and m.up_calls[0][0] == [m.songs[1]],
           f'swiping album track right queues Play Next ({m.up_calls})')
    m.fav_rows.clear(); m.calls = []
    m.point('down', 260, ry); m.tick(1)
    for x in (200, 140, 100): m.point('move', x, ry); m.tick(1)
    m.point('up', 100, ry); m.settle(); m.tick(5)
    expect(bool(m.fav_rows) or any(c[0] == 'addMyFav' for c in m.calls),
           f'swiping album track left toggles Favorite ({len(m.fav_rows)})')
    # the album's length, from the card's table
    DU = sibling('durations'); ends = []
    for known in (0, 1):
        paths = [f'/mnt/mmc/m/3/{t + 1}.flac' for t in range(12)]; m = LVD(files={VIEW: b'1\n', **({DU.DUR: DU.table([(p, 900, 200) for p in paths])} if known else {})})
        m.files.update(dict.fromkeys(paths, 900)); m.open(); m.settle(); m.tick(60); m.tap_at(230, 330); at = []
        for i in range(80): m.tick(); at += [(i, m.moving())] if DU.DUR in str(m.calls) else []
        m.drag(400, 60, 6); m.settle(); m.drag(400, 60, 6); m.settle(); m.tick(60); ends.append(m.frame())
        if known: expect(at and at[0][0] >= 30 and not at[0][1], f'its table is read once the page has stood for a while ({at[:3]})')
    expect(ends[0] != ends[1], 'and the line with it is under the tracks')
    # in front again: another query replaced the list, then the album is empty
    m = shown(); m.settle(); m.tick(20); m.top_main = 0x20001000; m.tick(2); m.setword(AP.SHOWLIST, m.new_deque([])); m.top_main = WIN; m.tick(4)
    expect(80 <= cover(m, 3)[0] <= 84 and not m.moving(), 'in front again the page reads its tracks again')
    m.top_main = 0x20001000; m.tick(2); m.setword(AP.SHOWLIST, m.new_deque([])); m.album_tracks = {}; m.top_main = WIN; m.settle(); m.tick(4)
    expect(cover(m, 3) == m.start, 'an album without tracks closes')

def album_menu_tests(ctx):
    """The track sheet and the "..." popup: the row menu's rows in LVGL's menu (patch/rowmenu.c, patch/lvgl/lvmenu.c)."""
    expect = ctx.expect
    row = O['AH_HDR_H'] + O['AB_ROW_H'] + 20
    m = album_shown(); m.settle(); m.tick(20); still = m.frame()
    m.swipe(290, 80, 8, y=row); m.tick(20)
    expect(not menu(m) and not m.played, 'dragging off the dots neither opens the track sheet nor plays')
    edge = O['RM_MORE_RIGHT'] - O['RM_MORE_W']
    m.swipe(edge + 2, edge - 2, 4, y=row); m.tick(10)
    expect(not menu(m) and not m.played, 'even a short tap must end on the same control')
    calls = m.tap_at(290, row)
    expect('Play Next' in menu(m) and 'navigator_to_with_context' not in [c[0] for c in calls], f'the "..." of a track opens its sheet and plays nothing ({menu(m)})')
    m.up_calls.clear(); pick(m, 'Play Next')
    expect(len(m.up_calls) == 1 and m.up_calls[0][0] == [m.songs[1]] and not menu(m), f'Play Next queues that track and closes the sheet ({m.up_calls})')
    m.settle(); m.us += 2200000; m.tick(4)
    expect(all(abs(a - b) <= 1 for a, b in zip(m.frame(), still)), 'the page is as it was')
    m.tap_at(290, row); m.pk_calls.clear(); pick(m, 'Add to Playlist')
    expect([c[1:] for c in m.pk_calls] == [(12, b'\x02\0')] and not menu(m), f'Add to Playlist opens the picker with that track alone ({m.pk_calls})'); m.settle()
    # closed without a choice: beside it, or pulled down; then it opens again
    sheet = lambda: (m.tap_at(290, row), m.tick(20), H - 8 - m.word(PSYMS['mnu'] + 268))[-1]
    top = sheet(); m.up_calls.clear(); m.tap_at(160, top - 60); m.settle(); expect(not menu(m) and m.frame() == still and not m.up_calls, 'a touch beside it closes it')
    for how, y1, steps, stays in (('a short slow pull comes back', 40, 20, True), ('a flick down closes it', 60, 3, False), ('so does a long pull', 220, 40, False)):
        top = sheet(); full = m.frame(); m.point('down', 160, top + 20); m.tick(2)
        for i in range(1, steps + 1): m.point('move', 160, top + 20 + y1 * i // steps); m.tick()
        moved = m.frame() != full
        if steps > 10: m.tick(8)
        m.point('up', 160, top + 20 + y1); m.tick(20)
        expect(moved and bool(menu(m)) == stays and (m.frame() == full) == stays and not m.up_calls, f'{how} ({menu(m)})')
        if stays: m.tap_at(160, 60); m.tick(20)
    top = sheet(); full = m.frame(); m.point('down', 160, top + 70); m.tick(2); lit = m.frame(); m.point('move', 160, top + 160); m.tick(2); m.point('up', 160, top + 160); m.tick(20)
    expect(lit != full and not m.up_calls, 'a row under the finger is lit, and one that is left is not taken')
    m = album_shown(); m.settle(); m.tick(20)
    m.point('down', 120, row); m.tick(50); m.point('up', 120, row); m.tick(3)
    expect('Play Next' in menu(m), 'a long press opens it too, and its release takes no row')
    m = album_shown(); m.settle(); m.tick(20); m.tap_at(237, 25)
    expect(menu(m) == ['Select', 'Go to Artist', 'Pin Album', 'Add to Playlist', 'Play Next', 'Play After'], f'the navbar\'s "...": the popup ({menu(m)})')
    pick(m, 'Pin Album'); m.tick(20); m.tap_at(237, 25)
    expect('Unpin Album' in menu(m), 'Pin Album pins it')
    m.up_calls.clear(); pick(m, 'Play After')
    expect(len(m.up_calls) == 1 and m.up_calls[0][1] == 1 and len(m.up_calls[0][0]) == 12, 'Play After queues every track')
    m.tick(20); m.tap_at(237, 25); m.pk_calls.clear(); pick(m, 'Add to Playlist')
    expect(len(m.pk_calls) == 1 and m.pk_calls[0][1] == 12, f'Add to Playlist opens the picker with them ({m.pk_calls})')
    m.tick(20); m.tap_at(237, 25); m.watch[PSYMS['pm_goto_names']] = 'pm_goto_names'; m.watch[PSYMS['artists_find']] = 'artists_find'
    ga_calls = pick(m, 'Go to Artist')
    expect(('pm_goto_names', 0) in ga_calls and any(c[0] == 'artists_find' for c in ga_calls), f'Go to Artist calls pm_goto_names -> artists_find ({ga_calls})')
    m.watch.pop(PSYMS['pm_goto_names'], None); m.watch.pop(PSYMS['artists_find'], None)
    sv = m.widgets['songs_scrollview'] = m.alloc(0x180); m.u.mem_write(sv, bytes(0x180))
    for off, v in ((8, 310), (0xc, H)): m.setword(sv + off, v)
    m.tick(20); m.tap_at(237, 25); calls = pick(m, 'Select')
    expect(('window_open', 'm1plus_album') not in calls and selected(m) == (1, 'Select Items'), f"Select: the album's tracks in the list's select mode ({selected(m)})")
    tap(m, 30, 25); m.tick(40); m.settle()
    expect('Play Next' not in menu(m) and ('window_open', 'm1plus_album') not in m.calls, 'and the x brings the album back')

def album_alone_tests(ctx):
    """The album page opened by another page: album_open, a window of its own."""
    expect = ctx.expect
    m = LVD(); m.free_row = True; m.present.add('/mnt/mmc/m1plus-log')
    r = m.call(PSYMS['cc_open_album'], a0=0, a1=0, a2=2, count=BIG); calls = list(m.calls)
    expect(r == 0 and ('window_open', 'm1plus_lvgl') in calls and ('window_open', 'm1plus_album') not in calls, f'an album opens in an LVGL window ({r})')
    m.settle(); expect(m.px(100, 150) == colour(2) and m.px(180, 300) & 0xffffff == 0xffffff, 'with its cover and the Play pill')
    expect('navigator_back' in [c[0] for c in m.tap_at(30, 25)], 'Back leaves it'); m.destroy()
    expect(list(m.owned.values()) == [65536] and not m.bitmaps and '== LVGL album, build' in m.fs[LOG].decode(), f'closed it frees every block ({list(m.owned.values())})')
    m = LVD(); m.windows['m1plus_lvgl'] = 0
    m.call(PSYMS['cc_open_album'], a0=0, a1=0, a2=2, count=BIG)
    expect(('navigator_to_with_context', 'albuminfo_page', O['CLASS_ALBUMS'], 2) in m.calls, f"without the window, the stock album page ({[c for c in m.calls if 'open' in c[0] or 'navigator' in c[0]]})")
    m = LVD(missing=(2,)); m.call(PSYMS['cc_open_album'], a0=0, a1=0, a2=2, count=BIG); m.settle()
    expect(m.px(100, 150) != colour(2) and m.px(180, 300) & 0xffffff == 0xffffff, 'an album without a cover file shows the placeholder')
    m.tap_at(180, 300); m.settle(); expect(m.call(PSYMS['lvn_up'], count=1000) == 1, 'playing a coverless standalone album opens Now Playing')

class LVDB(LVD):
    """The album page with a player state and a stand-in for the cover worker (patch/covercache.c): it is done at once."""
    BUILD = ('cc_build_open', 'cc_build_start', 'cc_build_done', 'cc_build_total', 'cc_build_stop')

    def __init__(self, **kw):
        super().__init__(files={VIEW: b'1\n'}, **kw)
        self.status = 2
        self.handlers[pod.FUNCTIONS['mclGetPlayStatus'][2]] = 'mclGetPlayStatus'
        for n in self.BUILD: self.handlers[PSYMS[n]] = n
        with_queue(self)

    def _hook(self, u, address, size, _):
        name = self.handlers.get(address, '')
        if name != 'mclGetPlayStatus' and name not in self.BUILD: return super()._hook(u, address, size, _)
        ret = 1
        if name == 'mclGetPlayStatus': ret = self.status
        elif name == 'cc_build_stop': ret = 0
        u.reg_write(UC_MIPS_REG_V0, ret)
        u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))

    def show(self):
        assert self.open() == 0
        self.settle(); self.tick(60); self.tap_at(230, 330); self.settle(); self.tick(40)
        return self

def album_bars_tests(ctx):
    """The playing track's three bars (patch/lvgl/lvdet.c beat, patch/lvgl/lvcore.c lvu_put_bars)."""
    expect = ctx.expect
    box = (O['AB_NUM_X'] + O['ROW_NUM_W'] - O['AB_WAVE'], O['AH_HDR_H'] + O['AB_WAVE_Y'], O['AB_WAVE'], O['AB_WAVE'])
    m = LVDB().show(); m.playing = ('0.flac', '/mnt/mmc/m/3/1.flac', 0); m.tick(60)

    def look(f): return [f[((box[1] + y) * W + box[0]) * 4:][:box[2] * 4] for y in range(box[3])]

    def watch(n=60):
        seen, areas, moving, modes = [], [], 0, []
        for _ in range(n):
            m.tick(); areas += [a for a in m.areas if a]; moving |= m.moving(); seen.append(b''.join(look(m.frame())))
            modes += [c[2] for c in m.calls if c[0] == 'timer_modify']
        return seen, areas, moving, modes
    before = m.frame(); seen, areas, moving, modes = watch(); after = m.frame()
    expect(set(areas) == {box}, f'playing, only their box is redrawn ({set(areas)})')
    expect(len(set(seen)) >= 5 and 9 <= len(areas) <= 14, f'they move, about 12 times a second ({len(set(seen))} shapes, {len(areas)} redraws in 0.96 s)')
    outside = lambda f: bytearray(f)
    a, b = outside(before), outside(after)
    for y in range(box[1], box[1] + box[3]):
        for f in (a, b): f[(y * W + box[0]) * 4:(y * W + box[0] + box[2]) * 4] = bytes(box[2] * 4)
    expect(a == b, 'nothing else changes')
    expect(not moving, 'and they count as no motion')
    expect(modes[-1:] != [8], f'nor do they keep the timer fast ({modes})')
    lit = lambda shot: sum(shot[y * box[2] * 4 + x * 4 + 1] > 120 for y in range(box[3]) for x in range(box[2]))
    m.status = 3; m.tick(60); seen, areas, _, _ = watch()
    expect(not areas and len(set(seen)) == 1 and lit(seen[0]) == 3 * 2 * (box[3] // 3), f'paused they stand, low ({lit(seen[0])} px lit)')
    m.status = 2; m.tick(60); m.point('down', 160, 300); m.tick(2)
    seen = []
    for y in range(300, 220, -10): m.point('move', 160, y); m.tick(); seen += [a for a in m.areas if a]
    for _ in range(20): m.tick(); seen += [a for a in m.areas if a]
    expect(seen and not [a for a in seen if a[2] <= box[2]], f'none while the page scrolls or the finger holds it ({seen[:3]})')
    m.point('up', 160, 220); m.settle(); m.drag(420, 40, 8); m.settle(); m.drag(420, 40, 8); m.settle(); m.tick(60)
    _, areas, _, _ = watch()
    expect(not areas, f'none with the row off the screen ({areas[:3]})')

def album_cover_tests(ctx):
    """The header's cover: a tap on it does nothing; one that is missing, or was replaced, is read again."""
    expect = ctx.expect
    green = struct.unpack('<I', bytes((10, 200, 30, 255)))[0]
    m = LVDB().show(); still = m.frame(); m.tap_at(160, 130); m.settle(); m.tick(10)
    expect(m.frame() == still, 'a tap on the cover does nothing')
    # cover missing at open while the shared worker is orphaned/busy: retries once free and loads the cover
    class LVDBRetry(LVDB):
        BUILD = LVDB.BUILD + ('cc_build_add',)
        def __init__(self, **kw):
            self.refuse_open, self.built = 1, 0
            super().__init__(**kw)
        def _hook(self, u, address, size, _):
            name = self.handlers.get(address, '')
            if name == 'cc_build_open':
                u.reg_write(UC_MIPS_REG_V0, 0 if self.refuse_open else 1); u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))
                return None
            if name == 'cc_build_add':
                self.built = u.reg_read(UC_MIPS_REG_A1)
                p = f'/mnt/mmc/.m1plus/covers/s{self.built:08x}-168.jpg'; self.present.add(p); self.files[p] = 4096
                self.images['file://' + p] = (168, 168, bytes((10, 200, 30, 255)) * (168 * 168))
                u.reg_write(UC_MIPS_REG_V0, 1); u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))
                return None
            return super()._hook(u, address, size, _)
    m = LVDBRetry(missing=(3,)).show()
    expect(m.px(160, 150) != green and not m.built, 'worker busy at open: placeholder stays')
    m.refuse_open = 0; m.tick(60); expect(m.built and m.px(160, 150) == green, f'once the worker is free, the cover retries and shows ({m.built:x})')
    # returning from another window refreshes a changed cover
    red = struct.unpack('<I', bytes((220, 30, 30, 255)))[0]
    m.images[f'file:///mnt/mmc/.m1plus/covers/s{m.built:08x}-168.jpg'] = (168, 168, bytes((220, 30, 30, 255)) * (168 * 168))
    m.top_main = 0x20001000; m.tick(2); m.top_main = WIN; m.tick(10)
    expect(m.px(160, 150) == red, 'in front again after another window, a replaced cover is read again')

    # Regression T13: duration scan interrupted by lvt_sleep() clears lvt.tried and retries on return
    class LVDBDurSleep(LVDB):
        BUILD = LVDB.BUILD + ('cc_build_add_dur', 'cc_build_dur', 'dur_song')
        def __init__(self, **kw):
            self.dur_opens, self.dur_done = 0, 0
            super().__init__(**kw)
            self.card_mounted = True
            self.present.add('/tmp/mmc_add')
        def _hook(self, u, address, size, _):
            name = self.handlers.get(address, '')
            if name == 'dur_song':
                u.reg_write(UC_MIPS_REG_V0, 0xffffffff); u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))
                return None
            if name == 'cc_build_open':
                if u.reg_read(UC_MIPS_REG_A1) == 2:   # CC_DURATIONS
                    self.dur_opens += 1
                u.reg_write(UC_MIPS_REG_V0, 1); u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))
                return None
            if name == 'cc_build_add_dur':
                u.reg_write(UC_MIPS_REG_V0, 1); u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))
                return None
            if name == 'cc_build_done':
                u.reg_write(UC_MIPS_REG_V0, self.dur_done); u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))
                return None
            if name == 'cc_build_total':
                u.reg_write(UC_MIPS_REG_V0, 1); u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))
                return None
            return super()._hook(u, address, size, _)
    md = LVDBDurSleep().show()
    md.tick(60)
    expect(md.dur_opens == 1, f'album starts duration scan while unmeasured ({md.dur_opens})')
    md.call(PSYMS['lvt_sleep'], count=BIG)
    md.call(PSYMS['lvt_wake'], count=BIG)
    md.call(PSYMS['lvt_front'], count=BIG)
    md.tick(60)
    expect(md.dur_opens == 2, f'interrupted duration scan retries on return after lvt_sleep ({md.dur_opens})')
    md.destroy()

NPBAR = '/mnt/data/m1plus/nowplaying-bar'   # Settings > Now Playing > Status Bar; the machines have it on: the places are then the stock-drawn page's

class LVN(LVD):
    """LVGL Albums with a player behind it (patch/lvplay.c). start_player only notes the queue; reports() is the player on a track of it."""
    TRAPS = ('recent_note', 'pm_goto', 'm1_open_now_playing', 'pod_open_sleeptimer', 'tape_open', 'vinyl_open', 'vupage_open', 'rd_running',
             'onlineart_can', 'onlineart_open', 'onlineart_open_lyrics', 'sba_rec_track')
    STOCK = ('mclGetPlayStatus', 'playpause_quick_click', 'next_quick_click', 'prev_quick_click', 'seek_time', 'mclGetPlayType', 'get_playtime', 'mclGetLyricSize', 'mclGetLyricBuffer', 'mclGetLyricTime', 'start_playqueue', 'mclSetGaplessMode', 'mclGetInfo',
             'mclSetPlaySpeed', 'write_int_config', 'save_stop_player', 'save_start_player', 'mclGetSavePlayStatus', 'delete_playqueue_file')
    info = dict(br=912000, rate=44100, fmt='FLAC', bits=16)   # the player's stream record
    info_reads = 0
    lines = ()   # the player's lyric deque: (second, text)
    COVER = '/tmp/externpic.jpg'

    def __init__(self, bare=False, **kw):
        super().__init__(files={VIEW: b'1\n', NPBAR: b'01'[not bare:][:1] + b'\n'}, **kw)
        self.art = O['NP_ART_TALL' if bare else 'NP_ART']
        for n in self.TRAPS: self.handlers[PSYMS[n]] = n
        for n in self.STOCK: self.handlers[pod.FUNCTIONS[n][2]] = n
        self.status, self.kind, self.radio, self.did, self.notes, self.can = 1, 0, 0, [], 0, 1
        self.server, self.ids = False, (self.alloc(8), self.alloc(8))
        self.u.mem_write(self.ids[0], b'\0'); self.u.mem_write(self.ids[1], b'x\0')
        xx = os.path.join(WORK, 'rootfs/release/assets/default/raw/images/xx')
        for f in os.listdir(xx):
            if f.startswith('np_') and f.endswith('.png'):
                with Image.open(os.path.join(xx, f)) as im: self.images[f[:-4]] = (*im.size, im.convert('RGBA').tobytes())
        with_queue(self)

    def _hook(self, u, address, size, _):
        name = self.handlers.get(address, '')
        if name not in self.TRAPS and name not in self.STOCK: return super()._hook(u, address, size, _)
        a0 = u.reg_read(UC_MIPS_REG_A0)
        if name == 'sba_rec_track':
            u.reg_write(UC_MIPS_REG_V0, self.ids[self.server]); u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA)); return
        if name == 'mclGetLyricBuffer' and 0 <= a0 < len(self.lines):
            self.u.mem_write(u.reg_read(UC_MIPS_REG_A1), self.lines[a0][1].encode()[:u.reg_read(UC_MIPS_REG_A2) - 1] + b'\0')
        if name == 'start_playqueue': self.calls.append((name, a0)); self.play_pos = a0
        if name == 'mclGetInfo':
            self.info_reads += 1
            i = self.info; self.u.mem_write(a0, struct.pack('<iiii32si', i['br'], i['rate'], 0, 0, i['fmt'].encode(), i['bits']))
        ret = {'start_playqueue': 0, 'mclSetGaplessMode': 0, 'mclGetInfo': 1, 'mclGetPlayStatus': self.status, 'mclGetPlayType': self.kind, 'rd_running': self.radio, 'get_playtime': self.pt[0] if name == 'get_playtime' else 0,
               'mclGetLyricSize': len(self.lines), 'mclGetLyricBuffer': 0, 'onlineart_can': self.can,
               'mclGetLyricTime': self.lines[a0][0] if name == 'mclGetLyricTime' and a0 < len(self.lines) else 0}.get(name)
        if ret is None:
            ret = 0
            if name == 'recent_note': self.notes += 1
            else: self.did.append((name, self.word(a0 + 8)) if name in ('next_quick_click', 'prev_quick_click') else (name, a0) if name in ('seek_time', 'pm_goto') else (name,))
            if name == 'playpause_quick_click': self.status = 5 - self.status
            if name == 'seek_time': self.pt = (a0, *self.pt[1:])
        u.reg_write(UC_MIPS_REG_V0, ret); u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))

    def reports(self, i, rgb=(10, 200, 30), at=(0, 200)):
        """The player plays track i of the album, whose cover file demo has written."""
        self.play(self.songs, i); self.status, self.pt = 2, (*at, 1)
        self.setword(pod.DATA['COVER_SRC'][0], O['COVER_SRC_FOLDER']); self.parsed(i)
        self.files[self.COVER] = 5000 + sum(rgb); self.present.add(self.COVER)
        self.images['file://' + self.COVER] = (self.art, self.art, bytes((*rgb, 255)) * self.art ** 2)

    def parsed(self, i):
        """demo is done with the cover of track i (savecover_path)."""
        self.u.mem_write(pod.DATA['COVER_PARSED'][0], self.read_cstr(self.word(self.songs[i] + O['REC_PATH'])).encode() + b'\0')

    def names(self): return [d[0] for d in self.did]
    def up(self): return self.call(PSYMS['lvp_on'], count=1000)
    def album(self): self.open(); self.settle(); self.tick(60); self.tap_at(230, 330); self.settle(); self.tick(20); return self

    def until(self, done, limit=80):
        for i in range(limit):
            if done(): return i
            self.tick()
        raise AssertionError('never')

class LVNP(LVN):
    """Now Playing without the status bar, the panel's own events; y is the page's, below 0 on the bar."""
    def __init__(self, **kw):
        super().__init__(bare=True, **kw)
        self.fs[PANEL], self.fs[SYNC] = b'', b'1\n'; self.setword(self.widgets['lv_view'] + 4, 30)
        self.sync, self.seen = set(), []

    report, touch, waits = LVP.report, LVP.play, LVP.waits
    def tap_at(self, x, y): self.touch([(0, y + 30), (12, y + 30), (24, y + 30)], 36, x=x, wait=40)
    def pull(self, y0, y1, x=160): self.touch([(12 * i, y0 + 30 + (y1 - y0) * i // 6) for i in range(7)], 84, x=x, wait=40)

NP_ROW = O['AH_HDR_H'] + 20 + O['AB_ROW_H']   # the album's second track

def kept(m):
    """The sizes of the blocks still held, but for one job set: an unfinished cover job keeps it for its thread, which never runs here."""
    left = sorted(m.owned.values())
    if 16 in left: left.remove(16)
    return left

def playing(server=False, lines=(), **kw):
    """The page, open from the album's second track, the player on it."""
    m = LVN(**kw); m.server, m.lines = server, list(lines); m.album(); m.tap_at(120, NP_ROW); m.settle(); m.reports(1); m.tick(80); m.did.clear()
    return m

def np_way_tests(ctx):
    """LVGL Now Playing: the way there from the album and back (patch/lvplay.c, patch/lvgl/lvnow.c)."""
    expect = ctx.expect
    starts = lambda calls: [c for c in calls if c[0] == 'start_player']
    m = LVN().album(); m.present.add('/mnt/mmc/m1plus-log'); before = cover_box(m, 3); calls = m.tap_at(120, NP_ROW); way = [cover_box(m, 3)]
    expect(len(starts(calls)) == 1 and m.played and m.played[1] == 1 and len(m.played[0]) == 12 and way[0][2] - way[0][0] < 200, f'the tap starts the player: the album, on that track, the cover still in the header ({m.played and m.played[1]}, {way[0]})')
    calls = []
    while m.moving(): m.tick(us=16667); calls += m.calls; way.append(cover_box(m, 3))
    expect(not starts(calls) and not [c for c in calls if c[0] in ('navigator_to_with_context', 'window_open', 'loadLocalClassList')], 'then the cover travels: no query, no window meanwhile')
    expect(before[2] - before[0] < 160 and way[-1][0] == O['NP_ART_X'] and way[-1][2] >= 286, f'from the header to its place on the page ({before}, {way[-1]})')
    expect(all(a[0] >= b[0] and a[2] <= b[2] + 2 for a, b in zip(way, way[1:])) and len(way) <= 20, f'without a step back, in a third of a second ({len(way)}, {way})')
    expect(m.word(pod.DATA['FORCE_REFRESH'][0]) & 255 == 1, "and stock's play button is told")
    m.tick(30); expect(m.up() == 1 and cover_box(m, 3)[0] == O['NP_ART_X'], 'until the player reports the track the page stays on it')
    m.reports(1); m.tick(70)
    green = struct.unpack('<I', bytes((10, 200, 30, 255)))[0]
    expect(m.px(160, 200) == green, f"the player's own cover replaces the small one ({m.px(160, 200):x})")
    bar = m.bar_styles(); expect(bar[-1] & 0xffffff not in (0, O['NP_BAR_STOCK'] & 0xffffff), 'the status bar has the colour of the page')
    m.tap_at(160, 20); m.settle(); expect(m.up() == 0 and cover_box(m, 3) == before, f'the grabber takes the cover back to the header ({cover_box(m, 3)})')
    m.point('down', 30, 25); m.tick(3); m.point('up', 30, 25); m.settle()
    m.destroy(); expect(list(m.owned.values()) == [65536] and not m.bitmaps, f'every block is freed ({list(m.owned.values())})')
    expect('Now Playing opened 1 times; the player started 1' in m.fs[LOG].decode(), 'the visit is in the log')
    m = playing(); m.destroy(); expect(list(m.owned.values()) == [65536] and not m.bitmaps, f'also with the page up ({list(m.owned.values())})')
    m = LVN().album(); m.tap_at(120, NP_ROW); m.tick(1); m.point('down', 160, 200); m.tick(1)
    for y in (230, 280, 340): m.point('move', 160, y); m.tick(1)
    m.point('up', 160, 340); m.settle(); m.tick(3)
    expect(m.up() == 0 and m.played and m.played[1] == 1, 'pulled down on its way the page goes back, and the track plays')
    m = LVN().album(); m.tap_at(180, 314); m.settle(); m.tick(2); expect(m.played and m.played[1] == 0 and m.up(), 'Play: the first track')
    m = LVN().album(); m.tap_at(63, 314); m.settle(); m.tick(2); expect(m.played and m.up(), 'Shuffle')

def np_stale_tests(ctx):
    """LVGL Now Playing never shows the last track's cover as this one's (patch/lvplay.c lvp_cover, lvp_first)."""
    expect = ctx.expect; old, new = rgba(200, 20, 30), rgba(20, 30, 220)
    shows = lambda m, c: any(box(f, c) for f in [m.frame()])

    def before():   # another page's song plays, demo has its cover
        m = LVN().album(); m.reports(5, (200, 20, 30)); m.tick(20); m.did.clear(); return m
    # a track of the album: the player is on it, demo starts on its cover only two seconds later
    m = before(); m.tap_at(120, NP_ROW); m.settle(); m.play(m.songs, 1); m.pt = (0, 200, 1); seen = []
    for _ in range(40): m.tick(6); seen.append(shows(m, old))
    expect(m.up() and not any(seen), f'started from the album, the last song\'s cover is not taken for this one\'s ({seen.count(True)} of {len(seen)})')
    m.setword(pod.DATA['COVER_SRC'][0], O['COVER_SRC_BUSY']); m.tick(20); m.reports(1, (20, 30, 220)); m.tick(80); m.settle()
    expect(shows(m, new), 'its own comes when demo has it')
    # the Now Playing button just after another page started a song
    m = before(); m.play(m.songs, 2); m.pt = (0, 200, 1); m.tap_at(290, 25); m.settle(); seen = []
    for _ in range(20): m.tick(6); seen.append(shows(m, old))
    expect(m.up() and not any(seen), f'opened on a song demo has no cover of yet, too ({seen.count(True)} of {len(seen)})')
    m.reports(2, (20, 30, 220)); m.tick(80); m.settle(); expect(shows(m, new), 'and then its own')
    # ... and when demo has it, it is there from the first frame, though the album's is another picture
    m = before(); m.tap_at(290, 25); expect(m.up() and shows(m, old), 'a cover demo has is there at once'); m.settle(); expect(shows(m, old), 'and stays')
    # Active skip while waiting for start_player (lvp.expect) cancels the 3 s wait immediately instead of stalling on the old track
    m = before(); m.tap_at(120, NP_ROW); m.settle()   # starts song 1 (expect = song 1), player still reports song 5 (was = song 5)
    m.did.clear(); m.tap_at(225, 420)                 # user taps Next before song 1 reports
    m.play(m.songs, 2); m.tick(15)                    # player moves to song 2 (< 300 ms, well under IP_NP_PEND_MS = 3000 ms)
    expect(m.read_cstr(m.word(PSYMS['lvp'] + 8)) == 'Blue in Green',
           f'tapping Next cancels stale lvp.expect and shows Blue in Green immediately ({m.read_cstr(m.word(PSYMS["lvp"] + 8))!r})')
    # Hardware / auto skip while waiting on lvp.expect (player jumps straight from old track to a third track) also ends wait immediately
    m = before(); m.tap_at(120, NP_ROW); m.settle()   # starts song 1 (expect = song 1, was = song 5)
    m.play(m.songs, 3); m.tick(15)                    # player reports song 3 (neither song 5 nor song 1)
    expect(m.read_cstr(m.word(PSYMS['lvp'] + 8)) == 'All Blues',
           f'track change away from pre-start track ends lvp.expect wait immediately ({m.read_cstr(m.word(PSYMS["lvp"] + 8))!r})')

def np_touch_tests(ctx):
    """LVGL Now Playing: buttons, the progress bar, the pull and the swipe, and what follows the player."""
    expect = ctx.expect
    red = struct.unpack('<I', bytes((200, 20, 30, 255)))[0]
    m = playing(); full = m.frame()
    m.tap_at(160, 420); m.tick(40); small = m.frame()
    expect(m.names() == ['playpause_quick_click'] and m.px(O['NP_ART_X'] + 6, 160) != m.px(160, 160) and full != small, f'pause: the cover shrinks ({m.did})')
    m.tap_at(160, 420); m.settle(); m.tick(20); expect(m.names() == ['playpause_quick_click'] * 2 and m.px(O['NP_ART_X'] + 6, 160) == m.px(160, 160), 'play: it grows back')
    m.did.clear(); now = m.us // 1000 - UI_START; m.tap_at(225, 420); m.tap_at(94, 420)
    expect(m.names() == ['next_quick_click', 'prev_quick_click'] and all(d[1] >= now for d in m.did), f'next and previous, with the time stock compares ({m.did}, {now})')
    m.did.clear(); modes = [m.mode]; toasts = []
    for _ in range(4):
        m.tap_at(32, 420); m.tick(5); modes.append(m.mode)
        toasts.append(m.read_cstr(PSYMS['lvh_tst']))
    expect(modes == [0, 1, 2, 3, 0], f'the mode button goes round ({modes})')
    expect(toasts == ['Repeat Track', 'Shuffle', 'Repeat All', 'List Play'],
           f'switching play mode shows brief toast ({toasts})')
    m.install_libcstl(); m.tap_at(288, 420); m.settle(); expect(qup(m) == 1, 'the queue button'); m.tap_at(160, 12); m.settle(); m.did.clear()
    m.tap_at(232, 328); expect(len(m.fav_rows) == 1, 'the star adds the track'); m.tick(5); m.tap_at(232, 328); expect(not m.fav_rows, 'and takes it out')
    # the bar
    m.point('down', 60, 363); m.tick(2); thin = m.frame(); m.point('move', 160, 363); m.tick(20); thick = m.frame()
    lit = lambda f: sum(f[(y * W + 40) * 4] > 200 for y in range(350, 376))
    expect(not m.did and lit(thick) > lit(thin) >= 5, f'a finger on the bar makes it thick and seeks nothing yet ({lit(thin)}, {lit(thick)})')
    at = lambda: max((x for x in range(28, 292) if m.px(x, 363) & 255 > 200), default=0)
    m.point('up', 160, 363); m.tick(1); first_up = at(); m.tick(2)
    expect(first_up >= 155 and m.did == [('seek_time', 100)], f'its release does, once, without flashing back ({first_up}, {m.did})')
    m.settle(); m.pt = (150, 200, 1); m.tick(30); m.point('down', 60, 363); m.tick(3); m.point('up', 60, 363); m.tick(3); m.pt = (151, 200, 1); m.tick(30)
    late = at(); m.pt = (25, 200, 1); m.tick(40); expect(late < 66 and abs(at() - 61) < 5, f'the bar stays at the new place while the player still reports the old one ({late}, {at()})')
    m.point('down', 60, 363); m.tick(3); m.point('up', 60, 363); m.tick(3); m.pt = (150, 200, 1); m.tick(130); expect(at() > 200, f'but not for ever ({at()})')
    m.pt = (100, 200, 1); m.tick(30); m.point('down', 32, 420); m.tick(2); dim = m.frame(); m.point('move', 32, 330); m.tick(2); m.point('up', 32, 330); m.settle(); expect(dim != m.frame(), 'the mode button shows the finger')
    m.did.clear()
    # a server track's lyrics & info stay in LVGL (never bouncing to stock playing_page)
    s = playing(server=True); s.settle(); s.lines = [(1, 'Server line one'), (8, 'Server line two')]; s.tick(70)
    s.swipe(250, 90, 6, y=200); s.settle()
    expect('m1_open_now_playing' not in s.names() and s.up() == 1, f"a swipe to the left on a server track stays in LVGL lyrics ({s.did})")
    # DLNA / stream playback opens directly in LVGL Now Playing and LVGL Queue (read-only)
    st = LVN(); st.album(); st.play_type = O['QP_STREAM_A']; st.play(st.songs, 1); st.install_libcstl()
    st.tap_at(295, 25); st.settle()
    expect(st.up() == 1 and 'm1_open_now_playing' not in st.names(), f"stream opens LVGL Now Playing ({st.did})")
    st.tap_at(288, 420); st.settle()
    expect(qup(st) == 1, f"stream opens LVGL Queue ({st.did})")
    st.tap_at(25, 25); st.settle(); st.destroy()
    at = pod.DATA['PRESSDOWN_Y'][0]
    for v, held in ((playing(), 480), (LVN().album(), 50)):
        v.point('down', 160, 20); v.setword(at, 50); v.point('move', 160, 40)
        expect(v.word(at) == held, f"a pull from the grabber's place opens the Control Center: {held == 50}")
    # the pull and the swipe
    m.did.clear(); m.settle(); m.point('down', 160, 150); m.tick()
    for y in range(160, 320, 20): m.point('move', 160, y); m.tick()
    m.tick(10); still = m.moving(); m.point('move', 160, 160); m.tick(12); m.point('up', 160, 160); m.settle()
    expect(still and m.up() and not m.did, 'pulled down and up again it stays'); m.point('down', 160, 150); m.tick()
    for y in range(160, 380, 20): m.point('move', 160, y); m.tick()
    m.point('up', 160, 370); m.settle(); expect(m.up() == 0, 'pulled down it closes')
    # the player goes on by itself
    m = playing(); shown = m.frame(); m.setword(pod.DATA['COVER_SRC'][0], O['COVER_SRC_BUSY']); m.play_pos = 2; m.tick(20)
    expect(m.px(160, 200) != red and m.frame() != shown, 'the next track: its title at once, the cover stays while demo makes the new one')
    m.reports(2, (200, 20, 30)); m.tick(30); expect(m.px(160, 200) == red, 'and then the new one')
    a = m.frame(); m.pt = (90, 200, 1); m.tick(20); b = m.frame(); same = [y for y in range(H) if a[y * W * 4:(y + 1) * W * 4] != b[y * W * 4:(y + 1) * W * 4]]
    expect(same and 340 <= min(same) and max(same) < 400, f'a second later only the bar and the times change ({same[:1]}, {same[-1:]})')
    m.tick(20); m.areas = []; quiet = 0
    for _ in range(10): m.tick(); quiet += not m.areas
    expect(quiet == 10 and not m.moving(), 'between two seconds the page rests')
    m.play([], 0); m.tick(20); m.settle(); expect(m.up() == 0, 'an empty queue closes it')
    # the screen off: the listen's clock goes on
    m = playing(); m.notes = 0; m.tick(63); lit, m.notes = m.notes, 0; m.screen(False); m.tick(20, us=250000)
    expect(lit == 2 and 4 <= m.notes <= 5, f'the listen is noted twice a second, once with the screen off ({lit}, {m.notes})')

def rgba(*rgb): return struct.unpack('<I', bytes((*rgb, 255)))[0]

def box(f, c):
    """The box of the pixels of colour c in frame f: left, top, right, bottom; () none."""
    want, at = struct.pack('<I', c), []
    i = f.find(want)
    while i >= 0:
        if not i % 4: at.append((i // 4 % W, i // 4 // W))
        i = f.find(want, i + 1)
    return (min(x for x, _ in at), min(y for _, y in at), max(x for x, _ in at), max(y for _, y in at)) if at else ()

def alone(m, i):
    """Track i on no album: the page takes its colours from the cover's own pixels, not the album's known ones."""
    m.setword(m.songs[i] + O['REC_ALBUM'], m.alloc(4))

def change(m, i, rgb):
    """The player goes on to track i, and demo is done with its cover a moment later."""
    m.setword(pod.DATA['COVER_SRC'][0], O['COVER_SRC_BUSY']); m.play(m.songs, i); m.pt = (0, 200, 1); m.tick(60)
    before = m.frame(); m.reports(i, rgb); return before

def way_of(m, limit=80):
    """Every frame until the page rests."""
    frames = []
    for i in range(limit):
        m.tick()
        if m.areas: frames.append(m.frame())
        elif frames and not m.moving(): return frames
    return frames

def np_flow_tests(ctx):
    """LVGL Now Playing: a change of the page's colours flows, the status bar with it."""
    expect = ctx.expect
    m = playing(); alone(m, 2); was = change(m, 2, (200, 20, 30)); m.styled.clear()
    top, bar = [was[:3]], []
    for _ in range(80):
        m.tick(); top.append(m.frame()[:3]); bar += m.bar_styles()[len(bar):]
    steps = [c for i, c in enumerate(top) if not i or c != top[i - 1]]
    expect(len(steps) > 8 and all(sorted(v) in (list(v), list(v)[::-1]) for v in zip(*steps)) and steps[-1] != steps[0], f'the top colour goes from one to the other by steps, never back ({len(steps)}, {steps[0]}, {steps[-1]})')
    flat = lambda c: tuple(c.to_bytes(4, 'little')[:3]); row = m.frame()[:W * 4]; mean = [sum(row[k::4]) / W for k in range(3)]
    expect(len({c & 0xffffff for c in bar}) > 8 and max(abs(a - b) for a, b in zip(flat(bar[-1]), mean)) <= 2, f'the status bar flows with it, on the mean of the first row ({len(bar)}, {flat(bar[-1]) if bar else None}, {mean})')
    f = m.frame(); m.styled.clear(); m.tick(20); expect(not m.moving() and m.frame() == f, 'and the page rests')
    n = playing(); alone(n, 2); n.reports(2, (200, 20, 30)); n.tick(80); n.settle()
    expect(n.frame()[:W * 4 * 28] == f[:W * 4 * 28], 'it ends exactly on the colour of that track')

def named(m):
    """The window in front has a name to read (patch/palette.c pal_look)."""
    m.u.mem_map(WIN & ~0xfff, 0x1000); m.setword(WIN + O['W_NAME'], m.cstr('m1plus_lvgl'))

def accent_tests(ctx):
    """The Accent and the Tinted background on the LVGL pages (patch/lvhost.c lvh_ink; tools/palette.py is the model)."""
    expect = ctx.expect; P = pod.palette; S = '/mnt/data/m1plus/appearance-'
    word = lambda c: struct.unpack('<I', bytes((*c[:3], 255)))[0]
    for bg, files in (('black', {S + 'accent': b'4\n'}), ('tinted', {S + 'accent': b'4\n', S + 'background': b'1\n'}), ('black', {})):
        ac = 'teal' if files else 'neutral'; at = lambda *c: word(P.map_colour((*c, 255), bg, ac))
        m = LVA(files={**LIST, **files}); named(m); m.open(); m.settle(); m.tick(60); y = TOP + HEAD
        expect(m.px(250, y - 8) == at(0, 0, 0) and m.px(120, y + ROW - 1) == at(0x22, 0x22, 0x22), f'{bg}, {ac}: the page and its lines ({m.px(250, y - 8):x}, {m.px(120, y + ROW - 1):x})')
        m.point('down', 150, y + 30); m.tick(12); expect(m.px(230, y + 3) == at(0x33, 0x33, 0x34), f'{bg}, {ac}: a pressed row ({m.px(230, y + 3):x})')
        m = LVN(); m.fs.update(files); named(m); m.album(); m.tap_at(120, NP_ROW); m.settle(); m.reports(1, at=(100, 200)); m.tick(80); m.settle()
        fill = tuple((m.px(60, 362) >> s & 255) for s in (0, 8, 16)); acc = P.map_colour((255, 255, 254, 255), bg, ac)[:3]
        expect(all(abs(a - b) <= 24 for a, b in zip(fill, acc)), f'{bg}, {ac}: the bar on Now Playing ({fill}, {acc})')

def light_tests(ctx):
    """The Light background: native Apple Music semantic palette (white paper, crisp greys, light-blurred Now Playing)."""
    expect = ctx.expect; S = '/mnt/data/m1plus/appearance-'; y = TOP + HEAD
    pxw = lambda r, g, b: struct.unpack('<I', bytes((r, g, b, 255)))[0]
    teal_press = pxw(*[(255 * 86 + c * 14 + 50) // 100 for c in (0x00, 0x99, 0xB8)])
    for ac, extra, press in (('neutral', {}, pxw(0xE5, 0xE5, 0xEA)), ('teal', {S + 'accent': b'4\n'}, teal_press)):
        m = LVA(files={**LIST, S + 'background': b'2\n', **extra}); named(m); m.open(); m.settle(); m.tick(60)
        expect(m.px(250, y - 8) == pxw(0xFF, 0xFF, 0xFF) and m.px(120, y + ROW - 1) == pxw(0xE5, 0xE5, 0xEA), f'{ac}: white paper and subtle hairlines ({m.px(250, y - 8):x}, {m.px(120, y + ROW - 1):x})')
        words = {m.px(x, y0) & 255 for x in range(75, 160) for y0 in range(y, y + 30)}; expect(min(words) <= 0x11 + 8, f'{ac}: dark words ({min(words)})')
        expect(m.px(36, y + 30) in [colour(i) for i in range(12)] and m.px(O['LIST_ART_X'], y + O['LIST_ART_Y']) == 0xffffffff, f'{ac}: a cover keeps its colours, its corners show white paper ({m.px(O['LIST_ART_X'], y + O['LIST_ART_Y']):x})')
        m.point('down', 150, y + 30); m.tick(12); expect(m.px(230, y + 3) == press, f'{ac}: a pressed row ({m.px(230, y + 3):x}, want {press:x})')
    m = LVN(); m.fs[S + 'background'] = b'2\n'; named(m); m.album(); m.settle(); m.tick(60)
    top, foot, bar = m.px(4, 60), m.px(4, 440), m.bar_styles()[-1]
    ch = lambda c: [c >> s & 255 for s in (0, 8, 16)]
    expect(min(ch(top)) >= 140 and max(ch(top)) - min(ch(top)) > 16 and foot != 0xffffffff and min(ch(foot)) >= 190 and sum(ch(foot)) > sum(ch(top)),
           f'the album page has a rich pastel top fading into a softer pastel ground below ({top:x}, {foot:x})')
    bar_shown = pod.palette.map_colour((*ch(bar), 255), 'light', 'neutral')[:3]
    expect(min(bar_shown) >= 135, f'the status bar goes with it, not darkened ({bar:x} -> {bar_shown})')
    m.tap_at(120, NP_ROW); m.settle(); m.reports(1, at=(100, 200)); m.images['file://' + m.COVER] = (264, 264, bytes((200, 40, 30, 255)) * 264 * 264); m.tick(80); m.settle()
    f = [ch(m.px(x, 310)) for x in (4, 316)]
    expect(all(c[0] > c[1] and min(c) >= 150 for c in f), f'Now Playing uses light frosted blur in Light Mode ({f})')
    np_bar = pod.palette.map_colour((*ch(m.bar_styles()[-1]), 255), 'light', 'neutral')[:3]
    expect(min(np_bar) >= 140 and np_bar[0] > np_bar[1], f'Now Playing status bar follows light blur top colour ({np_bar})')
    m = LVD(missing=(2,), files={S + 'background': b'2\n'}); m.call(PSYMS['cc_open_album'], a0=0, a1=0, a2=2, count=BIG); m.settle()
    expect(m.px(4, 60) == 0xffffffff and m.px(4, 440) == 0xffffffff, f'a coverless album on Light sits on pure white paper ({m.px(4, 60):x}, {m.px(4, 440):x})')
    m = LVN(); m.fs[S + 'background'] = b'2\n'; named(m); m.open(); m.settle(); m.tap_at(243, 25); m.settle(); expect(ch(m.px(290, 320)) > [0xE0] * 3 and ch(m.px(20, 440)) < [0xD8] * 3, f'a menu is frosted light glass, the page under it dimmed ({m.px(290, 320):x}, {m.px(20, 440):x})')
    m.call(PSYMS['lvh_bar_off']); expect((m.bar_styles()[-1] & 0xffffff) == 0, f'leaving a Light menu resets status bar cleanly ({m.bar_styles()[-1]:x})')

def np_blur_tests(ctx):
    """LVGL Now Playing's ground: the cover blurred, darker below and beside the lyrics (Dark) or pale-frosted (Light) (patch/lvgl/lvamb.c)."""
    expect = ctx.expect; n = O['NP_ART']; size = W * (H + 30) * 4; S = '/mnt/data/m1plus/appearance-'
    at = lambda f, x, y: tuple(f[(y * W + x) * 4:][:3]); grounds = [(x, y) for y in (300, 372, 398, 446) for x in (4, 160, 315)]

    def halves(m, i, left, right):
        m.reports(i, (sum(left) % 200, 7, i)); m.images['file://' + m.COVER] = (n, n, (bytes((*left, 255)) * (n // 2) + bytes((*right, 255)) * (n // 2)) * n)
    m = playing(lines=LINES); alone(m, 2); m.setword(pod.DATA['COVER_SRC'][0], O['COVER_SRC_BUSY']); m.play(m.songs, 2); m.tick(60); halves(m, 2, (220, 30, 20), (20, 40, 220)); m.tick(80); m.settle()
    f = m.frame(); left, mid, right = (at(f, x, 10) for x in (20, 100, 300))
    expect(left[0] > 2 * left[2] and right[2] > 2 * right[0], f'each side has its side of the cover ({left}, {right})')
    row = [at(f, x, 3) for x in range(W)]; jump = max(abs(a - b) for p, q in zip(row, row[1:]) for a, b in zip(p, q))
    expect(jump <= 4, f'and no edge shows between them ({jump})')
    expect(max(at(f, 20, 10)) > max(at(f, 20, 200)) > max(at(f, 4, 440)), 'darker towards the foot')
    m.swipe(250, 90, 6, y=200); m.settle(); g = m.frame()
    expect(all(a < b for x in (20, 300) for a, b in zip([max(at(g, x, 10))], [max(at(f, x, 10))])), f'darker beside the lyrics ({at(g, 20, 10)}, {at(f, 20, 10)})')
    m.swipe(60, 250, 6, y=200); m.settle(); expect(m.frame() == f, 'and as before back at the cover')
    m = playing(); alone(m, 2); m.setword(pod.DATA['COVER_SRC'][0], O['COVER_SRC_BUSY']); m.play(m.songs, 2); m.tick(60); halves(m, 2, (255, 255, 255), (255, 255, 255)); m.tick(80); m.settle(); f = m.frame()
    top = max(max(at(f, x, y)) for x, y in grounds)
    expect(top <= 84, f'under the texts even a white cover stays dark enough for them ({top})')
    # dark cover with a narrow vivid accent (e.g. Dark Side of the Moon): glow radiates out while keeping black dark and text legible
    dark_cover = bytearray(bytes((4, 4, 6, 255)) * n * n)
    for yy in range(n // 2 - 6, n // 2 + 6):
        for xx in range(n // 2, n):
            dark_cover[(yy * n + xx) * 4:(yy * n + xx) * 4 + 4] = bytes((240, 120, 20, 255))
    m.reports(2, (4, 4, 6)); m.images['file://' + m.COVER] = (n, n, bytes(dark_cover)); m.call(PSYMS['lvp_front'], count=BIG); m.tick(80); m.settle(); f = m.frame()
    right_glow, left_dark = at(f, 305, 340), at(f, 15, 340)
    expect(right_glow[0] >= 24 and right_glow[0] - right_glow[2] >= 12 and max(left_dark) < right_glow[0], f'dark cover radiates vivid accent while black stays dark ({right_glow}, {left_dark})')
    expect(max(max(at(f, x, y)) for x, y in grounds) <= 84, 'dark cover still obeys text legibility cap')
    # pitch-black cover: subtle studio sheen floor so it is not flat zero
    m.reports(2, (2, 2, 2)); m.images['file://' + m.COVER] = (n, n, bytes((2, 2, 2, 255)) * n * n); m.call(PSYMS['lvp_front'], count=BIG); m.tick(80); m.settle(); f = m.frame()
    expect(8 <= max(at(f, 160, 10)) <= 32, f'pitch-black cover gets a subtle top sheen ({at(f, 160, 10)})')
    m.calls = []; m.tap_at(160, 20); m.settle(); m.tick(10); expect(not m.up() and size not in m.owned.values(), f'its pixels go with the page ({list(m.owned.values())})')
    m = LVN(); m.calloc_fail_size = size; m.album(); m.tap_at(120, NP_ROW); m.settle(); m.reports(1); m.tick(80); f = m.frame()
    expect(m.up() and len({at(f, x, 10) for x in range(W) if not 130 < x < 190}) == 1 and max(at(f, 4, 10)) > max(at(f, 4, 440)), 'without the memory for it, the two colours of the page')
    # Light Mode: light frosted blur with >= 4.5:1 contrast for #424246, lyrics brightens toward white, OOM fallback is pale
    rel_lum = lambda c: sum(w * ((v / 255.0) ** 2.2) for w, v in zip((0.2126, 0.7152, 0.0722), c))
    sub_lum = rel_lum((0x42, 0x42, 0x46))
    contrast = lambda c: (rel_lum(c) + 0.05) / (sub_lum + 0.05)
    m = LVN(); m.lines = list(LINES); m.fs[S + 'background'] = b'2\n'; named(m); m.album(); m.tap_at(120, NP_ROW); m.settle()
    for tag, col in (('red', (200, 30, 25)), ('black', (2, 2, 2)), ('white', (255, 255, 255))):
        m.reports(1, col); m.images['file://' + m.COVER] = (n, n, bytes((*col, 255)) * n * n); m.call(PSYMS['lvp_front'], count=BIG); m.tick(80); m.settle(); f = m.frame()
        worst = min(contrast(at(f, x, y)) for x, y in grounds)
        expect(worst >= 4.5, f'Light Now Playing {tag} cover keeps >= 4.5:1 contrast for #424246 ({worst:.2f})')
    # Light Mode lyrics dim brightens toward white
    m.reports(1, (200, 30, 25)); m.images['file://' + m.COVER] = (n, n, bytes((200, 30, 25, 255)) * n * n); m.call(PSYMS['lvp_front'], count=BIG); m.tick(80); m.settle(); f = m.frame()
    m.swipe(250, 90, 6, y=200); m.settle(); g = m.frame()
    expect(all(sum(at(g, x, 10)) > sum(at(f, x, 10)) for x in (20, 300)), f'Light lyrics brightens ground toward white ({at(g, 20, 10)}, {at(f, 20, 10)})')
    # Light Mode OOM fallback stays pale (never dark-on-dark)
    m = LVN(); m.fs[S + 'background'] = b'2\n'; named(m); m.calloc_fail_size = size; m.album(); m.tap_at(120, NP_ROW); m.settle(); m.reports(1); m.tick(80); f = m.frame()
    top_c, foot_c = at(f, 4, 10), at(f, 4, 440)
    expect(m.up() and min(top_c) >= 170 and min(foot_c) >= min(top_c), f'Light OOM fallback is pale and lighter at foot ({top_c}, {foot_c})')
    # Artist page blurred background keeps its own amb_pale (unchanged by np_wash/np_pale)
    art = LVA(files={**LIST, S + 'background': b'2\n'}); named(art); art.open(); art.settle()
    ap = (bytes((200, 40, 30, 255)) * 64 * 64)
    art.images['file:///mnt/mmc/art.jpg'] = (64, 64, ap)
    buf = art.alloc(64 * 64 * 4); art.u.mem_write(buf, ap)
    art.call(PSYMS['amb_bg_give'], a0=buf, a1=64)
    top_bg = art.call(PSYMS['amb_bg_top'])
    bg_ch = [(top_bg >> s) & 255 for s in (16, 8, 0)]
    expect(bg_ch[0] > bg_ch[1] and 130 <= min(bg_ch) <= 145, f'Artist Light amb_bg stays on exact amb_pale ({bg_ch})')

def np_turn_tests(ctx):
    """LVGL Now Playing: another track's cover moves in once it is there."""
    expect = ctx.expect
    green, red, blue = rgba(10, 200, 30), rgba(200, 20, 30), rgba(20, 30, 220)
    art_rows = lambda f: f[28 * W * 4:292 * W * 4]
    m = playing(); alone(m, 2); was = change(m, 2, (200, 20, 30))
    expect(box(was, green) and not box(was, red), 'the title changes first, the cover stays')
    frames = way_of(m); both = [(box(f, green), box(f, red)) for f in frames]; both = [b for b in both if b[0] and b[1]]
    expect(len(both) >= 6 and all(g[2] < r[0] for g, r in both), f'the old one leaves to the left, the new one comes from the right ({len(both)}, {both[:1]})')
    expect(all(a[1][0] >= b[1][0] and a[0][2] >= b[0][2] for a, b in zip(both, both[1:])) and min(g[3] - g[1] for g, _ in both) < 252, f'by even steps, the old one a little smaller ({[g[3] - g[1] + 1 for g, _ in both]})')
    m.settle(); end = m.frame()
    n = LVN(); n.open(); n.settle(); n.tick(60); n.songs = n.album_tracks['D03']; alone(n, 2); n.reports(2, (200, 20, 30)); n.tap_at(290, 25); n.settle(); n.tick(80); n.settle()
    expect(n.up() and end == n.frame(), 'and it ends as a page opened on that track')
    # previous: the other way round
    m.tap_at(94, 420); alone(m, 1); change(m, 1, (20, 30, 220)); frames = way_of(m)
    both = [(box(f, blue), box(f, red)) for f in frames]; both = [b for b in both if b[0] and b[1]]
    expect(len(both) >= 6 and all(new[2] < old[0] for new, old in both), f'after Previous the new one comes from the left ({len(both)}, {both[:1]})')
    # the same picture again
    m.settle(); change(m, 0, (20, 30, 220)); m.files[m.COVER] += 1; still = art_rows(m.frame()); seen = []
    for _ in range(60): m.tick(); seen.append(art_rows(m.frame()) == still or box(m.frame(), blue))
    full = (O['NP_ART_X'], O['NP_ART_Y'])
    expect(all(s is True or (s[:2] >= full and s[2] - s[0] == O['NP_ART'] - 1) for s in seen), f'the same picture moves nothing ({[s for s in seen if s is not True][:2]})')
    m.destroy(); expect(list(m.owned.values()) == [65536] and not m.bitmaps, f'both pictures are freed ({list(m.owned.values())})')

def np_small_tests(ctx):
    """LVGL Now Playing's lyrics: the cover small at the top left, the title and the artist beside it."""
    expect = ctx.expect
    green = rgba(10, 200, 30); small = (28, 28, 71, 71)
    brightest = lambda f, x0, y0, x1, y1: max(min(f[(y * W + x) * 4:(y * W + x) * 4 + 3]) for y in range(y0, y1) for x in range(x0, x1))
    m = playing(lines=LINES); m.pt = (23, 200, 1); m.tick(40); m.settle(); big = box(m.frame(), green)
    m.point('down', 280, 200); m.tick(); ways = []
    for x in (250, 200, 150, 100, 40):
        m.point('move', x, 200); m.tick(); ways.append(box(m.frame(), green))
    sides = [b[2] - b[0] + 1 for b in ways]
    expect(all(a > b for a, b in zip(sides, sides[1:])) and 44 < sides[-1] < 140 and all(a[1] == b[1] == 28 for a, b in zip(ways, ways[1:])) and ways[-1][0] == 28, f'under the finger the cover shrinks to the top left ({big}, {ways})')
    for x in (100, 200): m.point('move', x, 200); m.tick()
    expect(box(m.frame(), green) == ways[1], 'and grows back with it')
    m.point('move', 40, 200); m.tick(20); m.point('up', 40, 200); m.settle(); f = m.frame()
    title, artist = brightest(f, 84, 28, 292, 52), brightest(f, 84, 52, 292, 72)
    expect(box(f, green) == small and title > 220 and 90 < artist <= 0xc8, f'at rest it is 44 px at the top left, the title white and the artist grey beside it ({box(f, green)}, {title}, {artist})')
    head = lambda f: f[28 * W * 4:72 * W * 4]
    m.tap_at(276, 328); m.settle(); expect(head(m.frame()) == head(f), 'with the lines on the whole screen the header stays')
    m.tap_at(160, 420); m.settle(); m.swipe(60, 250, 6, y=200); m.settle(); expect(box(m.frame(), green) == big, f'a swipe back: the cover is where it was ({box(m.frame(), green)})')
    m.swipe(250, 90, 6, y=200); m.settle(); m.point('down', 160, 20); m.tick(); m.point('up', 160, 20); ways = []
    for _ in range(60):
        m.tick(); ways.append(box(m.frame(), green))
    ways = [b for b in ways if b]; wide = [b[2] - b[0] + 1 for b in ways]
    expect(m.up() == 0 and wide and wide[0] < 60 and wide[-1] > 130 and wide == sorted(wide), f'closed from there the cover goes from the small place to the header ({ways[:2]}, {ways[-1:]})')
    m = lyrics(); drag(m, 160, 60, 420); m.point('up', 160, 420); m.settle(); expect(m.up() == 0, 'a pull down on the header closes the page')

LINES = [(2 + 10 * i, 'M' * (2 + i % 7)) for i in range(16)]   # a line's width tells which it is
LY_TOP = 28 + O['LY_ANCHOR']   # the current line's top on the screen
LYV_Y = 78   # the lines' view begins below the small cover (patch/lvgl/lvcore.h)
PITCH = O['LY_LINE_H'] + O['LY_GAP']

def white(f, y0, y1):
    """The white pixels (the current line's ink) in rows y0..y1: how far right of the text's left edge the last one is, 0 none."""
    xs = [x for y in range(y0, y1) for x in range(28, 292) if min(f[(y * W + x) * 4:(y * W + x) * 4 + 3]) > 240]
    return max(xs) - 27 if xs else 0

def current(m): return white(m.frame(), LY_TOP, LY_TOP + O['LY_LINE_H'])

def lyrics(lines=LINES, at=23, **kw):
    """The page on its lyrics, `at` seconds into the track."""
    m = playing(lines=lines, **kw); m.pt = (at, 200, 1); m.tick(40); m.settle(); m.swipe(250, 90, 6, y=200); m.settle(); m.did.clear(); return m

def drag(m, x, y0, y1):
    m.point('down', x, y0); m.tick()
    for i in range(1, 6): m.point('move', x, y0 + (y1 - y0) * i // 5); m.tick()

def np_lyrics_tests(ctx):
    """LVGL Now Playing's lyrics: the second side of the page (patch/lvlyr.c, patch/lvgl/lvlyr.c)."""
    expect = ctx.expect
    green = struct.unpack('<I', bytes((10, 200, 30, 255)))[0]
    m = playing(lines=LINES); m.pt = (23, 200, 1); m.tick(40); m.settle()
    m.swipe(250, 90, 6, y=200, release=False); half = (m.px(100, 120), m.px(250, 200)); m.point('up', 90, 190); m.settle()
    expect(half[0] == green and half[1] != green and m.px(160, 200) != green and not m.did, f'a swipe to the left brings the lyrics under the finger, the cover shrinking to the top left ({m.did})')
    widths = {}
    for i in (2, 3, 4):
        m.pt = (LINES[i][0] + 1, 200, 1); m.tick(20); m.settle(); widths[i] = current(m)
    expect(0 < widths[2] < widths[3] < widths[4], f'the line of get_playtime is at the anchor, white, and follows it ({widths})')
    m.pt = (LINES[9][0], 200, 1); m.tick(20); m.settle(); expect(current(m) == widths[2], f'a long way at once ({current(m)})')
    m.pt = (23, 200, 1); m.tick(20); m.settle()
    m.pt = (LINES[3][0], 200, 1); m.tick(14); on_way = m.moving(); m.settle()
    expect(on_way and current(m) == widths[3], 'a move to the next line is a spring')
    m.swipe(60, 250, 6, y=200); m.settle(); expect(m.px(160, 200) == green and m.up(), 'a swipe to the right brings the cover back')
    m.swipe(250, 90, 6, y=200); m.settle()
    # browsing, and back
    before = m.frame(); drag(m, 160, 280, 130); moved = m.frame(); m.point('up', 160, 130)
    for _ in range(100): m.tick()
    away = m.frame()
    expect(moved != before and away != before and m.up() and not m.did, f'a vertical drag in the lines scrolls them and leaves them there ({m.did})')
    for _ in range(150): m.tick()
    m.settle(); expect(current(m) == widths[3], f'three seconds after, back to the current line ({current(m)})')
    drag(m, 160, 280, 130); m.point('up', 160, 130); m.tick(2); m.settle()
    m.tick(40); m.did.clear(); y = LY_TOP + 10
    m.tap_at(100, y); m.tick(5); m.settle()
    expect(len(m.did) == 1 and m.did[0][0] == 'seek_time' and m.did[0][1] in [t for t, _ in LINES[4:]] and current(m), f'a tap on a line seeks to its time ({m.did})')
    # the drags: in the lines they scroll, from above they close
    drag(m, 160, 120, 330); m.point('up', 160, 330); m.tick(5); m.settle(); expect(m.up() == 1, 'a pull down in the lines scrolls them')
    drag(m, 160, 20, 390); m.point('up', 160, 390); m.settle(); expect(m.up() == 0, 'from the grabber it closes the page, from the lyrics too')
    m.destroy(); expect(list(m.owned.values()) == [65536] and not m.bitmaps, f'every block is freed, the lines with them ({list(m.owned.values())})')
    m = lyrics(); m.destroy(); expect(list(m.owned.values()) == [65536], f'also on the lyrics ({list(m.owned.values())})')
    m = lyrics(); m.tap_at(160, 20); m.settle(); expect(m.up() == 0, 'the grabber closes it from the lyrics')
    # another track: its lines
    m = lyrics(); first = current(m); m.lines = [(t, 'M' * 9) for t, _ in LINES]; m.play_pos = 2; m.reports(2, at=(23, 200)); m.tick(80); m.settle()
    expect(current(m) > first, f"another track's lines are read ({first}, {current(m)})")
    # the intro's dots
    m = lyrics([(10, 'MMMM'), (20, 'MM')], at=1)
    a = m.frame(); m.tick(30); b = m.frame()
    expect(a != b and current(m) == 0 and white(m.frame(), LY_TOP + PITCH, LY_TOP + PITCH + 34) == 0, 'before a first line at 10 s the dots breathe, the lines a pitch lower')
    m.pt = (10, 200, 1); m.tick(20); m.settle(); expect(current(m) > 0, 'and it takes the anchor when it starts')
    # unsynced
    plain = [(i, 'M' * (2 + i % 7)) for i in range(20)]
    m = playing(lines=plain); m.u.mem_write(PSYMS['ly_plain_n'], struct.pack('<H', 20)); m.pt = (3, 200, 1); m.play_pos = 2; m.reports(2, at=(3, 200)); m.tick(80); m.settle()
    m.swipe(250, 90, 6, y=200); m.settle(); top = O['LY_FADE'] - O['LY_LINE_H'] // 2 + LYV_Y; f = m.frame()
    expect(all(white(f, top + k * PITCH, top + k * PITCH + 34) for k in range(3)), 'plain lyrics: from the top, every line white')
    m.pt = (9, 200, 1); m.tick(40); expect(m.frame()[: 336 * W * 4] == f[: 336 * W * 4], 'they do not move with the song')
    m.did.clear(); m.tap_at(100, top + 10); expect(not m.did, f'a tap seeks nothing ({m.did})')
    drag(m, 160, 300, 100); m.point('up', 160, 100)
    for _ in range(300): m.tick()
    expect(m.frame()[: 336 * W * 4] != f[: 336 * W * 4], 'and stay where a drag leaves them')
    # no lyrics, and the link
    m = lyrics([]); ink = lambda y0, y1: sum(m.frame()[(y * W + x) * 4] > 120 for y in range(y0, y1) for x in range(60, 260))
    expect(ink(168, 196) and ink(200, 228), 'a track without lyrics says so, with Find Lyrics under it')
    m.tap_at(160, O['LY_FIND_Y'] + 18); m.tick(3); expect(m.names() == ['onlineart_open_lyrics'], f'which opens Cover & Lyrics ({m.did})')
    m.top_main = 0x20001000; m.tick(3); m.lines = list(LINES); m.top_main = WIN; m.tick(10); m.settle()
    expect(current(m) > 0, 'back from it the lines are read again')
    for what in ('can', 'wifi'):
        m = playing(); m.can, m.wifi = (0, 4) if what == 'can' else (1, -1); m.settle(); m.swipe(250, 90, 6, y=200); m.settle()
        expect(ink(168, 196) and not ink(200, 228), f'no link without {what}')
    # full-screen lyrics via Display Mode -> Lyrics Mode keeps screen awake and suppresses Idle Display timeout
    m = playing(lines=LINES); m.fs['/mnt/data/m1plus/idle-display'] = b'1\n'
    m.tap_at(276, 328); pick(m, 'Display Mode'); pick(m, 'Lyrics Mode'); m.tick(5); m.settle()
    expect(m.call(PSYMS['lvn_full'], count=1000) == 1 and m.px(160, 200) != green, 'Display Mode -> Lyrics Mode enters full-screen lyrics')
    m.us += 15000000; m.tick(10)
    expect(m.call(PSYMS['lvn_full'], count=1000) == 1, 'full-screen lyrics suppresses Idle Display cover timeout')

def np_sung_tests(ctx):
    """Lyrics with word tags: the current line turns white as it is sung (patch/lvgl/lvlyr.c)."""
    expect = ctx.expect
    line = lambda at: f'<00:{at}.00>MMM <00:{at + 1}.00>MMM<00:{at + 2}.00>'
    m = lyrics([(2, 'MM'), (20, line(20)), (30, line(30).replace('MMM', 'M' * 14)), (40, 'MMMM'), (45, '<00:45.80>MMM <00:47.00>MMM')], at=17)
    def run(to):   # the player goes on to the ms `to`: demo sees it every 208 ms
        while run.at < to:
            run.at += 16
            if run.at // 16 % 13 == 0: m.pt = (run.at // 1000, 200, 1)
            m.tick(); run.most = max(run.most, sum(w * h for _, y, w, h in m.areas if 78 <= y < 330))   # (not the times under them)
        return current(m)
    run.at, run.most = 17000, 0
    run(19000); before = current(m); run(20450); a, dim = current(m), m.frame(); run(20800); b = current(m); run(21500); c = current(m); run(23000); d = current(m)
    expect(before and 0 < a < b < c < d, f'the line is white as far as it is sung ({a}, {b}, {c}, {d})')
    lit = lambda f, x0, x1: max(f[(y * W + x) * 4] for y in range(LY_TOP, LY_TOP + 34) for x in range(28 + x0, 28 + x1))
    expect(60 < lit(dim, b, d) < 200, f'the rest is dim ({lit(dim, b, d)})')
    run(24000); run.most = 0; still = [run(24400), run.most]
    expect(still == [d, 0], f'sung to its end it draws nothing more ({still})')
    run(29000); run(30800); row = lambda k: white(m.frame(), LY_TOP + k * O['LY_LINE_H'], LY_TOP + k * O['LY_LINE_H'] + 30)
    one = (row(0), row(1)); run.most = 0; run(30990); small = run.most; run(31600); two = (row(0), row(1))
    expect(one[0] and not one[1] and two[0] > one[0] and two[1], f'over two rows, one after the other ({one}, {two})')
    expect(0 < small < 60 * 50, f'only the part that changes is drawn ({small} px a tick)')
    run(31900); rest_p = getattr(m, '_lvh_period', 0)
    expect(rest_p >= 20, f'the sweep keeps the host at its resting pace ({rest_p} ms)')
    m.status = 3; m.tick(30); f = m.frame(); m.tick(40); expect(m.frame() == f, 'paused it stands still'); m.status = 2
    run(39000); run(40600); expect(current(m) > 0 and row(0) == current(m), 'a line without tags is white at once'); plain = current(m)
    run(45500); expect(m.frame() and current(m) == plain, f"a line begins with its first word, not at the file's whole second ({current(m)}, {plain})")
    run(46500); part = current(m); run(48500); expect(0 < part < current(m), f'its last word ends without a tag ({part}, {current(m)})')
    m.did.clear(); m.tap_at(100, LY_TOP - 20); m.tick(3); expect(m.did == [('seek_time', 40)], f'a tap seeks to the line ({m.did})')
    # a tap back to a timed line: its first frame, before the seek, is as dim as the next one (a fading row, so by its peak)
    m.pt = (40, 200, 1); m.settle(); m.did.clear(); peaks = []
    m.point('down', 100, LY_TOP - 20); m.tick(3); m.point('up', 100, LY_TOP - 20)
    for _ in range(2):
        m.tick(); f = m.frame(); peaks.append(max(f[(y * W + x) * 4] for y in range(LY_TOP - 66, LY_TOP - 12) for x in range(28, 292)))
    expect(m.did == [('seek_time', 30)] and 0 < peaks[0] <= peaks[1] + 8, f'a tap back to a timed line does not flash it ({m.did}, {peaks})')
    m.destroy(); expect(list(m.owned.values()) == [65536], f'the words are freed too ({list(m.owned.values())})')
    # what the page is given: words before the first tag keep the line's second, a character the raw buffer cuts is left out
    m = lyrics([(0, 'MM <00:01.00>MMM'), (10, '<00:10.000000>夜' * 58 + 'x' * 36 + '夜'), (30, 'MM')], at=5)
    block = m.word(PSYMS['lvly']); size = 16 + (O['LY_LINES_MAX'] + 3) // 4 * 4   # lvn_line
    got = [struct.unpack('<iIIH', bytes(m.u.mem_read(block + i * size, 14))) for i in range(3)]
    text = block + 3 * size + 12 * (got[2][2] + got[2][3])
    cut = bytes(m.u.mem_read(text + got[1][1], got[2][1] - got[1][1] - 1))
    expect([g[0] for g in got] == [0, 10000, 30000], f'untagged words first: the line starts on its second ({[g[0] for g in got]})')
    expect(cut == ('夜' * 58 + 'x' * 36).encode(), f'a line cut in a character ends on the one before ({cut[-8:]})')

def tagged(m, genre='Folk Rock', year=1971):
    """demo has read the playing file's tags (playsong_id3info)."""
    at = pod.DATA['PLAYSONG_ID3INFO'][0]; path = m.read_cstr(m.word(m.songs[m.play_pos] + O['REC_PATH'])).encode()
    m.u.mem_write(at, path + b'\0'); m.u.mem_write(at + O['ID3_GENRE'], genre.encode() + b'\0'); m.setword(at + O['ID3_YEAR'], year)

def info_rows(m, y0=LYV_Y, y1=330):
    """The rows of the information page with a value: the tops of the runs of white at its right."""
    f = m.frame(); lit = [any(min(f[(y * W + x) * 4:(y * W + x) * 4 + 3]) > 200 for x in range(200, 293)) for y in range(y0, y1)]
    return [y0 + i for i, on in enumerate(lit) if on and not (i and lit[i - 1])]

def np_info_tests(ctx):
    """LVGL Now Playing's third side: the track information (patch/lvinfo.c, patch/lvgl/lvinf.c)."""
    expect = ctx.expect; green = rgba(10, 200, 30); left = lambda m: (m.swipe(250, 90, 6, y=200), m.settle()); right = lambda m: (m.swipe(60, 250, 6, y=200), m.settle())
    m = lyrics(); tagged(m); m.tick(60); words = m.frame(); left(m); page = m.frame(); rows = info_rows(m)
    expect(page != words and box(page, green) == (28, 28, 71, 71) and len(rows) >= 6 and all(30 < b - a < 36 for a, b in zip(rows, rows[1:])) and not m.did, f'a second swipe to the left: the rows under the small cover ({rows}, {m.did})')
    left(m); expect(m.frame() == page, 'it is the last side'); right(m); expect(white(m.frame(), LY_TOP, LY_TOP + O['LY_LINE_H']) > 0 and m.frame() != page, 'back to the lyrics')
    right(m); expect(m.px(160, 200) == green, 'and to the cover')
    m = lyrics(); tagged(m); m.tick(60); left(m); page = m.frame(); drag(m, 160, 300, 160); m.point('up', 160, 160); m.settle(); down = m.frame()
    expect(down != page and m.up() == 1 and down[28 * W * 4:72 * W * 4] == page[28 * W * 4:72 * W * 4], 'a drag up scrolls the rows, the header stays')
    drag(m, 160, 120, 320); m.point('up', 160, 320); m.settle(); expect(m.up() == 1 and m.frame() == page, 'a drag down brings them back')
    drag(m, 160, 120, 400); m.point('up', 160, 400); m.settle(); expect(m.up() == 0, 'from the top a pull down closes the page')

def np_facts_tests(ctx):
    """What LVGL Now Playing's track information shows (patch/lvinfo.c)."""
    expect = ctx.expect; left = lambda m: (m.swipe(250, 90, 6, y=200), m.settle())
    m = lyrics(); tagged(m); m.tick(60); left(m); cd = m.frame(); m.info = dict(br=2900000, rate=96000, fmt='FLAC', bits=24); m.tick(60); m.settle(); expect(m.frame() != cd, "the player's record follows")
    gold = lambda f: any(f[(y * W + x) * 4] > 170 and f[(y * W + x) * 4 + 2] < 150 for y in range(LYV_Y, LYV_Y + 33) for x in range(150, 292))
    expect(gold(m.frame()) and not gold(cd), 'a hi-res track has its badge beside the format')
    m.files[m.read_cstr(m.word(m.songs[1] + O['REC_PATH']))] = 78 * 1024 * 1024 + 512 * 1024; m.play_pos = 2; m.reports(2, at=(1, 200)); m.tick(60); m.play_pos = 1; m.reports(1, at=(1, 200)); tagged(m); m.tick(60); m.settle()
    at = PSYMS['lvin']; text = bytes(m.u.mem_read(at + 16, 1536)).split(b'\0'); expect(b'82.3 MB' in text and b'96 kHz' in text and b'24-bit' in text and b'2900 kbps' in text and b'1971' in text and any(t.startswith(b'SD:/') and b'.' not in t for t in text), f"the texts: the size in MB, the folder on the card ({[t for t in text if t][:9]})")
    n = len(info_rows(m)); m.info = dict(br=0, rate=0, fmt='', bits=0); m.tick(60); m.settle(); expect(len(info_rows(m)) < n, 'a row without a value is left out')
    m.info = dict(br=320000, rate=44100, fmt='MP3', bits=0); drag(m, 160, 300, 160); m.point('up', 160, 160); m.settle(); m.play_pos = 2; m.reports(2, at=(1, 200)); m.tick(80); m.settle(); first = info_rows(m)
    expect(first and first[0] < LYV_Y + 20, f'another track begins at the top ({first})')
    m.destroy(); expect(list(m.owned.values()) == [65536] and not m.bitmaps, 'every block is freed')
    m = playing(server=True); m.settle(); left(m); left(m)
    expect('m1_open_now_playing' not in m.names() and len(info_rows(m)) > 0, "a server track's sides stay in LVGL (lyrics and track info)")

def over_page(m):
    """What the status bar's paint puts over the bar: its pixels, None for nothing."""
    hook = m.bound.get((m.bar, O['EVT_AFTER_PAINT'])); m.canvas = m.oy_canvas = getattr(m, 'canvas', 0) or m.alloc(0x80); m.calls = []
    if not hook: return None
    m.call(hook[0], a0=hook[1], a1=m.paint_event(), count=400000); put = [c[1] for c in m.calls if c[0] == 'canvas_draw_image']
    if not put: return None
    data, w, h = m.bitmaps[put[0]]; assert (w, h) == (W, 30); return bytes(m.u.mem_read(data, w * h * 4))

def np_bar_tests(ctx):
    """LVGL Now Playing has the whole screen unless Settings > Now Playing > Status Bar is on: the rows above the page are its own (patch/lvgl/lvnow.c lvn_over, patch/lvplay.c lvp_strip)."""
    expect = ctx.expect; row = W * 4
    near = lambda a, b: max(abs(p - q) for p, q in zip(a, b)) <= 12
    m = playing(bare=True); m.tick(20, us=200_000); m.settle(); px = over_page(m)   # (no worker here: stock's cover is shown once ours is late)
    expect(set(px[3::4]) == {255} and near(px[29 * row:], m.frame()[:row]) and len({px[y * row:][:row] for y in range(30)}) > 10, 'the ground goes on above the page, with the grabber, opaque')
    expect(max(px[(y * W + 160) * 4] for y in range(10, 22)) > px[(4 * W + 160) * 4] + 60, 'the grabber is there')
    green = [(x, y) for y in range(300) for x in range(W) if m.frame()[(y * W + x) * 4:][:3] == bytes((10, 200, 30))]
    expect((min(green)[0], max(green)[0], min(p[1] for p in green), max(p[1] for p in green)) == (20, 299, 2, 281), 'the cover is 280 px wide, just under it')
    m.tick(5); m.calls = []; m.tick(20); expect(not any(c == ('widget_invalidate_force', m.bar) for c in m.calls), 'at rest it is not drawn again')
    m.point('down', 160, 200); m.tick()
    for y in (260, 330, 420): m.point('move', 160, y); m.tick()
    part = over_page(m); expect(part and 20 < part[3] < 240, f'pulled down, the bar comes back through it ({part and part[3]})')
    m.point('up', 160, 440); m.settle(); m.tick(5); expect(m.up() == 0 and over_page(m) is None, 'closed: the bar is there')
    m = playing(bare=True); front = m.top_main; m.top_main = m.alloc(0x80); expect(over_page(m) is None, 'not over another window'); m.tick(3)
    m.call(PSYMS['np_bar_toggle'], count=4000000); m.art = O['NP_ART']; m.reports(1); m.top_main = front; m.tick(80); old = playing(); old.settle(); m.settle()
    expect(over_page(m) is None and m.frame() == old.frame(), 'the setting turned on meanwhile: the bar, and the page under it')
    m.destroy(); expect(kept(m) == [65536] and not m.bitmaps, f'closed with the window: nothing stays ({kept(m)})')
    m = playing(); expect(m.up() and over_page(m) is None and m.call(PSYMS['lvh_own_top'], count=2000) == 0, 'with the setting on the bar shows, and its tap is the volume\'s')
    # Center Info: Audio Quality (Hi-Res gold) and Track Position crossfade with the page dots
    m = playing(); m.call(PSYMS['np_pos_set'], a0=2, count=4000000); m.info = {'fmt': 'FLAC', 'rate': 96000, 'bits': 24, 'br': 2800000}; m.tick(40); m.settle()
    # Steady 200 ms poll does no flash read (np_pos_setting cached) and no /tmp cover fopen once cover is settled
    m.calls = []
    m.tick(4, us=250_000)
    steady_fs = [c for c in m.calls if (c[0] == 'open' and c[1] == '/mnt/data/m1plus/nowplaying-position')
                 or (c[0] == 'fopen' and c[1] in ('/tmp/coverpic.jpg', '/tmp/externpic.jpg'))]
    expect(not steady_fs, f'steady Now Playing poll does zero setting/cover FS reads ({steady_fs})')
    mid = lambda f: [(f[(y * W + x) * 4 + 0], f[(y * W + x) * 4 + 1], f[(y * W + x) * 4 + 2]) for y in range(O['NP_IDX_Y'], O['NP_IDX_Y'] + O['NP_IDX_H']) for x in range(100, 220)]
    qpx = mid(m.frame())
    expect(any(r > b + 20 and g > b + 10 for r, g, b in qpx), 'Audio Quality shows Hi-Res spec in gold between the times')
    m.info_reads = 0
    m.call(PSYMS['lvp_front'], count=BIG)
    expect(m.info_reads == 1, 'Audio Quality and the track details share one player read on return')
    m.swipe(250, 90, 6, y=200); m.settle(); m.tick(20)
    expect(not any(r > b + 20 and g > b + 10 for r, g, b in mid(m.frame())), 'swiping to Lyrics crossfades back to the page dots')

def np_top_tests(ctx):
    """The touches on the status bar's place while Now Playing has it (patch/lvhost.c lvh_contact), and the Queue drawn there."""
    expect = ctx.expect; own = lambda m: m.call(PSYMS['lvh_own_top'], count=2000)
    m = LVNP(); m.album(); expect(own(m) == 0, 'the album page leaves the bar alone')
    m.tap_at(120, NP_ROW); m.settle(); m.reports(1); m.tick(80); expect(m.up() == 1 and own(m) == 1, 'Now Playing: a tap at the top opens no volume')
    m.pull(-20, 120); m.settle(); expect(m.up() == 1, "a pull from the bar's place is the Control Center's")
    m.tap_at(40, -15); m.settle(); expect(m.up() == 1, 'a tap beside the grabber does nothing')
    m.install_libcstl(); m.tap_at(288, 420); m.settle(); m.tick(60); expect(qup(m) == 1, 'the queue is up')
    first = over_page(m)
    expect(m.px(30, qrow(0) - 30) != rgba(0, 0, 0) and any(first), 'it begins at the top of the screen')
    m.touch([(12 * i, 330 - 16 * min(i, 6)) for i in range(30)], 360, x=160, wait=40); m.settle(); m.tick(80); back = over_page(m)
    off = m.call(PSYMS['lyq_off'], count=10000)
    expect(off > 30 and any(back), f'scrolled, the top bar stays drawn over the blurred ground ({off})')
    m.tap_at(160, -15); m.settle(); expect(qup(m) == 0 and m.up() == 1, "its top grabber takes a tap there")
    # Reopen Queue and pull down on the playing-track header block -> dismisses Queue directly
    m.tap_at(288, 420); m.settle(); m.tick(60); expect(qup(m) == 1, 'queue reopened for header pull')
    m.pull(40, 260); m.settle(); expect(qup(m) == 0 and m.up() == 1, 'pulling down on the playing track header dismisses Queue')
    m.tap_at(160, -15); m.settle(); expect(m.up() == 0 and own(m) == 0, 'the grabber closes the page')

def np_roll_tests(ctx):
    """A long title goes round: one way, a second copy behind it, slow at both ends, with a rest; the artist waits for it (patch/lvgl/lvcore.c lvu_roll_step)."""
    expect = ctx.expect; X0, X1 = 28, 210
    class Long(LVN):
        def record(self, **k):
            if k.get('title'): k['title'] = 'Lanterns on the Water, Counted Twice'
            return super().record(**k)
    def text(m, y=344):
        """The bright columns of the title's rows, None where the ends fade."""
        f = m.frame(); return tuple(max(f[(r * W + x) * 4 + 1] for r in range(y - 30, y - 8)) > 210 for x in range(X0 + 14, X1 - 14))
    def shift(a, b): return next((s for s in range(9) if a[s:] == b[:len(b) - s]), None)
    m = Long(); m.album(); m.tap_at(120, NP_ROW); m.settle(); m.reports(1); m.tick(2, us=16667); first = text(m); still = 0; seen = [first]
    while text(m) == first and still < 250: m.tick(us=16667); still += 1
    expect(any(first) and 90 < still < 200, f'it stands about two and a half seconds ({still})')
    for _ in range(3000 // 4):
        m.tick(4, us=16667); seen.append(text(m))
        if len(set(seen[-9:])) == 1 and len(seen) > 40: break   # (the test's glyphs are all alike: only standing still tells the end)
    seen = seen[:-8]; steps = [shift(a, b) for a, b in zip(seen[1:], seen[2:])]
    expect(None not in steps and seen[-1] == first, f'always to the left, until the second copy stands where the first stood ({steps})')
    mid = steps[len(steps) // 2 - 10:len(steps) // 2 + 10]
    expect(set(mid) == {2} and max(steps) == 2 and sum(steps[:4]) < 6 and sum(steps[-6:]) < 6, f'one px in two frames on the way, less as it starts and stops ({steps[:20]}, {steps[-20:]})')
    m.tick(90, us=16667); expect(text(m) == first, 'and it rests again'); m.tick(75, us=16667); expect(text(m) != first, 'before the next round')
    m.swipe(200, 100, 5, y=200); m.settle(); m.swipe(100, 200, 5, y=200); m.settle(); expect(text(m) == first, 'back from the lyrics it is at its start')
    m = playing(); f = m.frame(); m.tick(300, us=16667); expect(m.frame() == f, 'a short one never moves')

def np_full_tests(ctx):
    """The lyrics take the whole screen (patch/lvgl/lvnow.c)."""
    expect = ctx.expect; green = struct.unpack('<I', bytes((10, 200, 30, 255)))[0]
    m = lyrics(); low = lambda: m.frame()[360 * W * 4:]; part = m.frame()[28 * W * 4: 270 * W * 4]; grab = m.frame()[: 28 * W * 4]; rest = low()
    m.tap_at(276, 328); m.tick(3); expect(m.moving(), 'the disc gives the lines the screen, on a spring'); m.settle()
    expect(m.frame()[28 * W * 4: 270 * W * 4] == part and m.frame()[: 28 * W * 4] != grab and low() != rest and not m.did, f'the header and lines stay in place, the grabber and controls are gone ({m.did})')
    full = m.frame(); m.tap_at(160, 420); m.tick(2); expect(m.frame() != full and not m.did, 'a tap where the buttons were presses none'); m.settle()
    expect(low() == rest and m.frame()[28 * W * 4: 270 * W * 4] == part and m.frame()[: 28 * W * 4] == grab, 'it brings the grabber and controls back')
    m.tap_at(276, 328); m.settle(); m.swipe(60, 250, 6, y=200); m.settle(); expect(m.px(160, 200) != green and low() != rest, 'a swipe across does nothing there')
    m.swipe(250, 60, 6, y=50); m.settle(); expect(m.call(PSYMS['lvn_side'], count=1000) == 1 and m.call(PSYMS['lvn_full'], count=1000) == 1, 'a horizontal swipe on the top header stays on fullscreen lyrics (no jump to page 3)')
    m.lines = []; m.play_pos = 2; m.reports(2, at=(23, 200)); m.tick(80); m.settle(); expect(low() == rest, 'a track without lyrics brings them back too')

def np_entry_tests(ctx):
    """LVGL Now Playing: the Now Playing button, what stays the stock-drawn page's, the "..." sheet."""
    expect = ctx.expect
    lib = lambda: (lambda m: (m.open(), m.settle(), m.tick(60), m)[-1])(LVN())
    m = lib(); m.songs = m.album_tracks['D03']; m.reports(1, at=(50, 200)); at = cover_box(m, 3); m.tap_at(237 + 53, 25); m.settle(); m.tick(5)
    expect(m.up() and 'm1_open_now_playing' not in m.names(), 'LVGL Albums: the Now Playing button opens it over the grid')
    m.tap_at(160, 20); m.settle(); expect(m.up() == 0 and cover_box(m, 3) == at, f'and it goes back to the cell ({at}, {cover_box(m, 3)})')
    for what, change in (('radio', lambda m: setattr(m, 'radio', 1)),
                         ('a Now Playing page underneath', lambda m: m.windows.__setitem__('playing_page', 0x24700000))):
        m = lib(); m.songs = m.album_tracks['D03']; m.reports(1); change(m); m.tap_at(290, 25)
        expect(m.up() == 0 and m.names().count('m1_open_now_playing') == 1, f'{what}: the stock-drawn page ({m.did})')
    m = lib(); m.songs = m.album_tracks['D03']; m.reports(1); m.play([], 0); m.tap_at(290, 25); m.settle()
    expect(m.up() == 0 and 'm1_open_now_playing' not in m.names(), f'nothing playing: navbar Now Playing button is disabled ({m.did})')
    # Direct lvp_now with nothing playing opens disabled Not Playing placeholder (no side swipe, no active transport)
    expect(m.call(PSYMS['lvp_now'], a0=WIN, a1=0xffffffff, count=BIG) == 1, 'direct lvp_now opens Not Playing placeholder')
    m.settle()
    expect(m.up() == 1 and m.call(PSYMS['lvn_side'], count=1000) == 0, 'empty Now Playing opens on cover side')
    m.swipe(280, 40, 6, y=200); m.settle()
    expect(m.call(PSYMS['lvn_side'], count=1000) == 0, 'empty Now Playing disables side swipe to lyrics/info')
    m.did.clear(); m.tap_at(160, 400); m.tap_at(276, 328); m.settle()
    expect('playpause_quick_click' not in m.names() and not menu(m), f'empty Now Playing disables transport and More ({m.did})')
    m.tap_at(160, 20); m.settle()
    expect(m.up() == 0, 'idle LVGL Now Playing closes cleanly')
    m = lib(); m.songs = m.album_tracks['D03']; m.reports(1); m.kind = O['QP_STREAM_A']; m.tap_at(290, 25); m.settle()
    expect(m.up() == 1 and 'm1_open_now_playing' not in m.names(), f'a stream opens LVGL Now Playing ({m.did})')
    m = playing(); m.reports(1, at=(50, 200)); m.tick(10); m.tap_at(276, 328); m.settle(); rows = menu(m)
    expect(rows == ['Go to Album', 'Go to Artist', 'Add to Playlist', 'Display Mode', 'powerm_sleep'], f'"..." page 1 ({rows})')
    expect([m.read_cstr(m.word(PSYMS['mnu'] + 20 * i + 8)) for i in range(2)] == ['player_albuminfo', 'player_songerinfo'],
           'Album & Artist rows use 24 px sheet glyphs (player_albuminfo / player_songerinfo)')
    # Swipe left to Page 2 (Speed, A-B Repeat, Cover & Lyrics, Get Info, Delete); tapping top dots flips pages
    m.swipe(270, 50, 5, y=300); m.settle(); rows2 = menu(m)
    expect(rows2 == ['Playback Speed', 'player_abrepeat', 'Cover & Lyrics', 'Get Info', 'Delete'], f'"..." page 2 ({rows2})')
    top_strip = H - 8 - m.word(PSYMS['mnu'] + 268) + 9
    m.tap_at(160, top_strip); m.settle()
    expect(menu(m) == rows, f'tapping top page dots toggles back to page 1 ({menu(m)})')
    m.tap_at(160, top_strip); m.settle()
    expect(menu(m) == rows2, f'tapping top page dots toggles to page 2 ({menu(m)})')
    # Playback Speed cycles 1x -> 1.25x -> 1.5x -> 2x -> 1x in place without closing or opening a sub-sheet
    m.did.clear(); pick(m, 'Playback Speed')
    expect(menu(m) == rows2 and m.word(pod.DATA['PLAYSPEED_MODE'][0]) == 1 and m.read_cstr(m.word(PSYMS['mnu'] + 304 + 4)) == '1.25\xc3\x97',
           f'Playback Speed steps to 1.25x in place ({m.did})')
    pick(m, 'Playback Speed'); pick(m, 'Playback Speed'); pick(m, 'Playback Speed')
    expect(menu(m) == rows2 and m.word(pod.DATA['PLAYSPEED_MODE'][0]) == 0 and m.read_cstr(m.word(PSYMS['mnu'] + 304 + 4)) == '1\xc3\x97',
           'Playback Speed wraps back to 1x in place')
    # A-B Repeat stays open: set A, advance and set B (seeks to A), persists across close/sleep & loops via timer/dark
    m.did.clear(); pick(m, 'player_abrepeat')
    expect(menu(m) == rows2 and m.read_cstr(m.word(PSYMS['mnu'] + 304 + 20 * 1 + 4)).startswith('A '), 'A-B Repeat sets A in place')
    m.reports(1, at=(100, 200)); m.tick(5); m.did.clear(); pick(m, 'player_abrepeat')
    expect(menu(m) == rows2 and ('seek_time', 50) in m.did, f'A-B Repeat sets B and seeks to A ({m.did})')
    m.us += 1500000; m.reports(1, at=(101, 200)); m.did.clear(); m.tick(20)
    expect(('seek_time', 50) in m.did, f'A-B Repeat loops back to A on reaching B ({m.did})')
    # Short A-B loop (A=50, B=51, within LVLY_NEAR_S so lvly_sought does not mask pos):
    # foreground check must share the 500 ms seek cooldown and not seek again at 208 ms.
    pick(m, 'player_abrepeat')  # clear A-B
    m.reports(1, at=(50, 200)); m.us += 1500000; m.tick(20); pick(m, 'player_abrepeat')  # set A = 50
    m.reports(1, at=(51, 200)); m.us += 1500000; m.tick(20); m.did.clear(); pick(m, 'player_abrepeat')  # set B = 51 -> seeks to 50
    expect(('seek_time', 50) in m.did, f'short A-B (50..51) sets B and seeks to A ({m.did})')
    # Delayed decoder still reports pos = 51 at 208 ms: cooldown suppresses a duplicate seek
    m.reports(1, at=(51, 200)); m.us += 208000; m.did.clear(); m.tick(10)
    expect(('seek_time', 50) not in m.did, f'short A-B foreground check respects 500 ms seek cooldown ({m.did})')
    # Once the 500 ms cooldown expires, pos = 51 loops back to A again
    m.us += 400000; m.did.clear(); m.tick(15)
    expect(('seek_time', 50) in m.did, f'short A-B foreground check loops again after 500 ms cooldown ({m.did})')
    # Close Now Playing: A-B persists and background timer keeps looping when reaching B
    m.tap_at(160, 100); m.settle(); m.tap_at(160, 20); m.settle()
    expect(m.up() == 0, 'Now Playing closed with A-B active')
    m.reports(1, at=(101, 200)); m.us += 1000000; m.did.clear()
    m.call(PSYMS['lvp_ab_tick'], a0=0, count=2000000)
    expect(('seek_time', 50) in m.did, f'A-B Repeat loops via background timer while Now Playing is closed ({m.did})')
    # Reopen Now Playing on the same track: A-B state is restored and survives dark ticks too
    m.tap_at(290, 25); m.settle(); m.tick(5)
    m.reports(1, at=(102, 200)); m.us += 1000000; m.did.clear()
    m.call(PSYMS['lvp_dark'], count=2000000)
    expect(('seek_time', 50) in m.did, f'A-B Repeat loops while screen is off ({m.did})')
    m.tap_at(276, 328); m.settle(); m.swipe(270, 50, 5, y=300); m.settle()
    expect(m.read_cstr(m.word(PSYMS['mnu'] + 304 + 20 * 1 + 4)) != 'Off', 'A-B Repeat state restored after reopening Now Playing')
    # Nested Now Playing clearing global lvp_ab while this player sleeps must not resurrect stale A-B on wake
    m.tap_at(160, 100); m.settle()
    m.call(PSYMS['lvp_sleep'], a0=0, count=2000000)
    m.call(PSYMS['lvp_ab_clear'], count=2000000)
    m.call(PSYMS['lvp_wake'], count=2000000)
    m.reports(1, at=(101, 200)); m.us += 1500000; m.did.clear(); m.tick(20)
    expect(('seek_time', 50) not in m.did, f'waking after nested A-B clear does not loop ({m.did})')
    m.tap_at(276, 328); m.settle(); m.swipe(270, 50, 5, y=300); m.settle()
    expect(m.read_cstr(m.word(PSYMS['mnu'] + 304 + 20 * 1 + 4)) == 'Off', 'waking after nested A-B clear shows Off')
    # Cover & Lyrics and Get Info on Page 2
    m.did.clear(); pick(m, 'Cover & Lyrics'); expect('onlineart_open' in m.names(), f'Cover & Lyrics ({m.did})')
    m.tick(5); m.tap_at(276, 328); m.settle(); m.swipe(270, 50, 5, y=300); m.settle()
    m.did.clear(); calls = pick(m, 'Get Info'); expect('songinfo_open' in [c[0] for c in calls], 'Get Info')
    # Display Mode sub-sheet has Back header + 4 modes (Lyrics Mode dimmed when no lyrics)
    m.tick(5); m.tap_at(276, 328); pick(m, 'Display Mode')
    expect(menu(m) == ['Display Mode', 'Cassette Mode', 'Vinyl Mode', 'VU Meter Mode', 'Lyrics Mode'], f'Display Mode ({menu(m)})')
    pick(m, 'Display Mode'); m.settle()
    expect(menu(m) == rows, f'Display Mode Back returns to "..." page 1 ({menu(m)})')
    pick(m, 'Display Mode'); m.did.clear(); pick(m, 'Vinyl Mode'); expect(m.names()[:1] == ['vinyl_open'], f'Vinyl ({m.did})')
    # Downloaded Subsonic track keeps Add to Playlist enabled (not dimmed)
    m.server = True; m.tick(5); m.tap_at(276, 328); m.settle()
    expect(m.u.mem_read(PSYMS['mnu'] + 20 * 2 + 16, 1)[0] == 0, 'downloaded Subsonic track enables Add to Playlist')
    m.server = False; m.tap_at(160, 100); m.settle()
    m.tick(5); m.tap_at(276, 328); pick(m, 'Go to Album'); m.settle(); expect(m.up() == 0 and 'pm_goto' not in m.names(), 'Go to album: the one underneath')
    m.tap_at(290, NP_ROW); expect('Play Next' in menu(m), "the album page's own sheet has its rows again")
    # Standalone LVGL Now Playing: local stock list playback (0xf001) redirects to LVGL; Tidal & HiFi stay on stock
    m = lib()
    m.handlers[pod.PLAYING_INIT + 12] = 'stock_playing_resume'
    stock_win = m.alloc(0x80)
    m.windows['m1plus_lvgl'] = LVS.OVER
    rec = m.record(title='Local Track', artist='Local Artist', album='Local Album', path='/mnt/mmc/m/1.flac', rid=1)
    dq = m.new_deque([rec])
    pctx = m.alloc(16)
    m.u.mem_write(pctx, struct.pack('<IIII', dq, 0, 0xf001, 2))
    m.kind = 0xf001
    m.top_main = stock_win
    m.u.hook_add(UC_HOOK_CODE, lambda u, a, s, _: (u.reg_write(UC_MIPS_REG_V0, 1), u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))),
                 begin=PSYMS['home_ready'], end=PSYMS['home_ready'])
    m.calls = []
    r = m.call(PSYMS['m1plus_playing_init'], a0=stock_win, a1=pctx, count=BIG)
    expect(r == 0 and ('start_player', 0, 0xf001, 2) in m.calls
           and ('window_open', 'm1plus_lvgl') in m.calls
           and ('window_close', stock_win) in m.calls
           and m.call(PSYMS['lvp_on'], count=10000) == 1,
           f'local stock playback redirects to standalone LVGL Now Playing ({[c for c in m.calls if c[0] in ("start_player", "window_open", "window_close")]})')
    m.top_main = LVS.OVER; m.settle()
    expect(m.call(PSYMS['lvn_up'], count=10000) == 1 and m.call(PSYMS['lvn_open'], count=10000) == 1,
           'standalone LVGL Now Playing stands open with full cover UI')
    # Tapping the grabber closes standalone LVGL Now Playing
    seen = m.tap_at(160, 20)
    for _ in range(5): m.tick(); seen += m.calls
    expect(('navigator_back',) in seen, f'grabber closes standalone LVGL Now Playing ({seen})')
    # Folder track (empty title/artist/album in stSongInfo): falls back to PLAYSONG_ID3INFO for display and addMyFav
    m = lib()
    m.windows['m1plus_lvgl'] = LVS.OVER
    fpath = '/mnt/mmc/Music/01_file.flac'
    frec = m.record(title='', artist='', album='', path=fpath, name='01_file.flac', rid=0)
    m.songs = [frec]
    m.kind = 1
    m.reports(0)
    id3 = pod.DATA['PLAYSONG_ID3INFO'][0]
    m.u.mem_write(id3, bytes(0x780))
    m.u.mem_write(id3, fpath.encode() + b'\0')
    m.setword(id3 + 0x400, 0)
    m.u.mem_write(id3 + 0x404, b'Folder Album\0')
    m.u.mem_write(id3 + 0x504, b'Folder Artist\0')
    m.u.mem_write(id3 + 0x604, b'Jazz\0')
    m.u.mem_write(id3 + 0x684, b'Folder Title\0')
    m.u.hook_add(UC_HOOK_CODE, lambda u, a, s, _: (u.reg_write(UC_MIPS_REG_V0, 1), u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))),
                 begin=PSYMS['home_ready'], end=PSYMS['home_ready'])
    m.top_main = stock_win
    r = m.call(PSYMS['rn_backtoplayer'], a0=0, a1=0, count=BIG)
    expect(r == 0 and m.call(PSYMS['lvp_on'], count=10000) == 1, 'Folder track opens standalone LVGL Now Playing')
    lvp_t = m.read_cstr(m.word(PSYMS['lvp'] + 8))   # lvp.m.title
    lvp_a = m.read_cstr(m.word(PSYMS['lvp'] + 12))  # lvp.m.artist
    expect(lvp_t == 'Folder Title' and lvp_a == 'Folder Artist',
           f'Folder track displays PLAYSONG_ID3INFO title and artist ({lvp_t!r}, {lvp_a!r})')
    fav_seen = []
    def _cap_fav(u, addr, sz, _):
        rec_p = u.reg_read(UC_MIPS_REG_A0)
        fav_seen.append(tuple(m.read_cstr(m.word(rec_p + off)) for off in (O['REC_TITLE'], O['REC_ALBUM'], O['REC_ARTIST'], 0x1c)))
        u.reg_write(UC_MIPS_REG_V0, 1); u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))
    m.u.hook_add(UC_HOOK_CODE, _cap_fav, begin=pod.FUNCTIONS['addMyFav'][2], end=pod.FUNCTIONS['addMyFav'][2])
    m.call(PSYMS['lvp_fav_add'], a0=frec, count=100000)
    expect(fav_seen == [('Folder Title', 'Folder Album', 'Folder Artist', 'Jazz')],
           f'lvp_fav_add enriches Folder track with PLAYSONG_ID3INFO tags before addMyFav ({fav_seen})')
    # Tidal (QP_STREAM_D) and HiFi (QP_STREAM_C) pass straight through to stock playing_page and on_backtoplayer_onclick
    for cls, label in ((O['QP_STREAM_C'], 'HiFi'), (O['QP_STREAM_D'], 'Tidal')):
        m = lib()
        stock_hit = []
        m.u.hook_add(UC_HOOK_CODE, lambda u, a, s, _, sh=stock_hit: (sh.append('playing_init'), u.reg_write(UC_MIPS_REG_V0, 0), u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))),
                     begin=pod.PLAYING_INIT + 12, end=pod.PLAYING_INIT + 12)
        m.handlers[pod.BACKTOPLAYER + 12] = 'on_backtoplayer_onclick'
        m.windows['m1plus_lvgl'] = LVS.OVER
        srec = m.record(title='Stream Track', artist='Stream Artist', album='Stream Album', path='https://stream.example/1', rid=1)
        m.songs = [srec]; m.kind = cls; m.reports(0); m.top_main = stock_win
        m.u.hook_add(UC_HOOK_CODE, lambda u, a, s, _: (u.reg_write(UC_MIPS_REG_V0, 1), u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))),
                     begin=PSYMS['home_ready'], end=PSYMS['home_ready'])
        dq = m.new_deque([srec]); pctx = m.alloc(16); m.u.mem_write(pctx, struct.pack('<IIII', dq, 0, cls, 2))
        m.calls = []
        m.call(PSYMS['m1plus_playing_init'], a0=stock_win, a1=pctx, count=BIG)
        expect(('window_open', 'm1plus_lvgl') not in m.calls and stock_hit == ['playing_init'],
               f'{label} m1plus_playing_init stays on stock playing_page ({stock_hit})')
        m.calls = []
        m.call(PSYMS['rn_backtoplayer'], a0=0, a1=0, count=BIG)
        expect(('window_open', 'm1plus_lvgl') not in m.calls and ('on_backtoplayer_onclick',) in [(c[0],) for c in m.calls],
               f'{label} rn_backtoplayer stays on stock playing_page')

    # P2: Playback Speed refuses >48 kHz and DSD tracks with player_msgmul toast (no persist or restart),
    # while still allowing a return to 1x (mode == 0).
    for label, bad_info in (('96 kHz', dict(br=2800000, rate=96000, fmt='FLAC', bits=24)),
                            ('DSD', dict(br=5644800, rate=44100, fmt='DSD', bits=1))):
        m = playing(); m.info = bad_info; m.reports(1, at=(50, 200)); m.tick(10)
        m.setword(pod.DATA['PLAYSPEED_MODE'][0], 0)
        m.tap_at(276, 328); m.settle(); m.swipe(270, 50, 5, y=300); m.settle()
        m.did.clear(); calls = pick(m, 'Playback Speed')
        toasts = [c[1] for c in calls if c[0] == 'toast']
        expect(m.word(pod.DATA['PLAYSPEED_MODE'][0]) == 0
               and 'mclSetPlaySpeed' not in m.names()
               and 'write_int_config' not in m.names()
               and 'save_stop_player' not in m.names()
               and 'player_msgmul' in toasts,
               f'{label}: Playback Speed blocked with player_msgmul toast ({m.did}, {toasts})')
        # Returning to 1x (mode 3 -> 0) stays allowed even on >48 kHz / DSD
        m.setword(pod.DATA['PLAYSPEED_MODE'][0], 3)
        m.did.clear(); pick(m, 'Playback Speed')
        expect(m.word(pod.DATA['PLAYSPEED_MODE'][0]) == 0 and 'mclSetPlaySpeed' in m.names(),
               f'{label}: stepping Playback Speed back to 1x is allowed ({m.did})')

    # P1: Delete refuses if playback changes to a podcast, audiobook, or different music track
    # either while the More sheet is open or while the confirmation dialog is up.
    def _del_case(switch_when, target_kind):
        m = playing(); m.reports(1, at=(50, 200)); m.tick(10)
        alt_song = m.songs[2]
        pod_rec = m.record(title='Ep 1', artist='Show', album='Show', path='/mnt/mmc/Podcasts/Show/ep1.mp3', rid=90)
        bk_rec = m.record(title='Ch 1', artist='Author', album='Book', path='/mnt/mmc/Audiobooks/Book/ch1.m4b', rid=91)
        swap_to = {'podcast': pod_rec, 'book': bk_rec, 'other': alt_song, 'same': None}[target_kind]
        conf_n = [0]

        def _confirm(u, a, s, _):
            conf_n[0] += 1
            if switch_when == 'confirm' and swap_to is not None:
                m.play([swap_to], 0)
            u.reg_write(UC_MIPS_REG_V0, 20)  # LVP_DEL_FILE
            u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))

        m.u.hook_add(UC_HOOK_CODE, _confirm, begin=PSYMS['pod_confirm_dialog'], end=PSYMS['pod_confirm_dialog'])
        m.tap_at(276, 328); m.settle(); m.swipe(270, 50, 5, y=300); m.settle()
        if switch_when == 'sheet' and swap_to is not None:
            m.play([swap_to], 0)
        m.did.clear(); calls = pick(m, 'Delete')
        return conf_n[0], 'delete_playqueue_file' in m.names(), [c[1] for c in calls if c[0] == 'toast']

    for when, kind in (('sheet', 'podcast'), ('sheet', 'other'), ('confirm', 'podcast'), ('confirm', 'book'), ('confirm', 'other')):
        cn, deleted, toasts = _del_case(when, kind)
        expect(not deleted and 'msg_delsongfailed' in toasts and (when != 'sheet' or cn == 0),
               f'Delete race ({when} -> {kind}): refused safely (confirms={cn}, deleted={deleted}, toasts={toasts})')
    cn, deleted, toasts = _del_case('none', 'same')
    expect(cn == 1 and deleted and 'msg_delsongsuccess' in toasts,
           f'Delete same music track succeeds after confirm (confirms={cn}, deleted={deleted}, toasts={toasts})')

    # First-use Now Playing close hint (NPTIP_FILE): shows once after 500 ms rest on page 0 and writes "1\n"
    m = lib(); m.fs.pop('/mnt/data/m1plus/nowplaying-tip', None); m.songs = m.album_tracks['D03']; m.reports(1, at=(50, 200))
    tip_toasts = []
    m.tap_at(290, 25)
    for _ in range(80):
        m.tick()
        tip_toasts += [c[1] for c in m.calls if c[0] == 'toast']
    expect('Tap the bar to go back' in tip_toasts and m.fs.get('/mnt/data/m1plus/nowplaying-tip') == b'1\n',
           f'first-use close hint fires once and persists NPTIP_FILE ({tip_toasts}, {m.fs.get("/mnt/data/m1plus/nowplaying-tip")!r})')
    again = []
    m.us += 1000000
    for _ in range(4):
        m.tick()
        again += [c[1] for c in m.calls if c[0] == 'toast']
    expect('Tap the bar to go back' not in again,
           f'first-use close hint does not fire a second time ({again})')

def albums_tap_tests(ctx):
    expect = ctx.expect
    m = album_page(files=LIST)
    opened_page = ('navigator_to_with_context', 'albuminfo_page', O['CLASS_ALBUMS'], 0)
    calls = m.tap_at(150, TOP + HEAD + 30)
    expect(opened_page in calls, f'a tap on a row opens its album ({calls})')
    m.top_main = WIN; m.settle()
    expect(opened_page not in m.tap_at(150, TOP + HEAD + ROW + 10), 'a tap on a heading does not')
    m.point('down', 150, TOP + HEAD + 30); m.tick(6)
    expect(m.px(200, TOP + HEAD + 3) & 0xffffff == 0x343333, f'a pressed row lights up ({m.px(200, TOP + HEAD + 3):x})')
    m.tick(40); m.point('up', 150, TOP + HEAD + 30); m.tick(30)
    calls = m.tap_at(150, 175)
    expect('loadAlbumdetailList' in [c[0] for c in calls] and opened_page not in calls, f'a long press opens the sheet, whose first row plays the album ({[c[0] for c in calls]})')
    m.settle()
    m.point('down', 150, TOP + HEAD + 30); m.tick(50); m.point('up', 150, TOP + HEAD + 30); m.tick(30)
    calls = m.tap_at(150, 90); m.settle()
    expect(opened_page not in calls and shows(m, 36, TOP + HEAD + 45, 0), 'a tap beside the sheet only closes it')
    calls = m.tap_at(290, 25); m.settle()
    expect(m.call(PSYMS['lvn_up']) == 0 and ('on_backtoplayer_onclick',) not in calls, f'the Now Playing button is disabled when nothing plays ({calls})')
    m.top_main = WIN; m.settle()
    expect('navigator_back' in [c[0] for c in m.tap_at(30, 25)], 'the back button leaves the page')
    m = album_page(files=LIST); m.settle()
    m.point('down', 190, 25); m.tick(2); lit = m.px(182, 25)
    m.point('move', 190, 200); m.point('up', 190, 300); m.settle()
    expect(lit != m.px(182, 25), 'a pressed button lights up')
    m = album_page(files=LIST); calls = m.tap_at(190, 25)
    expect(('window_open', 'm1plus_lvgl') in calls, f'the Cover Flow button ({calls})')

def albums_life_tests(ctx):
    expect = ctx.expect
    m = album_page(); m.present.add('/mnt/mmc/m1plus-log')
    m.top_main = 0x20001000; m.tick(2)
    m.showlist = m.showlist[1:]
    m.top_main = WIN; m.settle(); m.tick(30)
    expect(shows(m, 60, TOP + 10 + 108, 1), 'in front again it reads the list: the first album is gone')
    m.destroy()
    expect(not m.owned and not m.bitmaps, f'a closed page frees every block ({list(m.owned.values())})')
    expect('== LVGL Albums, build' in m.fs[LOG].decode() and '\n25 items, covers decoded' in m.fs[LOG].decode(), 'the visit is in the log')
    expect(m.open() == 0, 'it opens again')
    m.destroy()
    m = album_page(missing=range(26))
    expect('pthread_create' in m.names() or m.word(PSYMS['cb'] + 4 * 6) > 0, 'missing covers are built by the shared worker')
    m.destroy()
    running = lambda m: m.word(PSYMS['cb'] + 4 * 4)
    for row, name, stays in ((0, 'Play', 0), (1, 'Shuffle', 0), (4, 'Play Next', 1)):
        m = album_page(files=LIST, missing=range(26)); m.tick(80); was = running(m)
        m.point('down', 150, TOP + HEAD + 30); m.tick(50); m.point('up', 150, TOP + HEAD + 30); m.tick(30)
        words = menu(m); m.tap_at(150, H - 8 - 6 - 44 * (len(words) - row) + 22)
        expect(words[row] == name and was == 1 and running(m) == stays,
               f'{name} in the sheet while covers are built: the worker is {"kept" if stays else "free for Now Playing"} ({words}, {was}, {running(m)})')
    m = LVA(0)
    expect(m.open() == 0, 'an empty library opens the page'); m.tick(3); m.drag(300, 100, 4); m.settle(); m.menu(2)
    expect(m.fs[VIEW] == b'0\n' and not m.moving(), 'which has a line of text and its card'); m.destroy()

class LVS(LVP):
    """LVGL Radio over LVGL Albums, each in a window of its own, with the panel's events; where the last paint put the frames."""
    OVER = 0x24310000

    def _hook(self, u, address, size, _):
        if self.handlers.get(address) == 'canvas_draw_image':
            sp = u.reg_read(UC_MIPS_REG_A0 + 2), u.reg_read(UC_MIPS_REG_A0 + 3)
            self.put.append((u.reg_read(UC_MIPS_REG_A1), *(struct.unpack('<4i', self.u.mem_read(p, 16)) for p in sp)))
        return super()._hook(u, address, size, _)

    def __init__(self):
        self.put = []
        super().__init__()

    def above(self):
        self.windows['m1plus_lvgl'] = self.OVER
        ret = self.call(PSYMS['lvradio_open'], count=BIG)
        self.top_main = self.OVER
        return ret

    def painted(self, win):
        """[(bitmap, first column of it, screen column, width)] of the paint of that window."""
        self.put = []
        e = self.alloc(0x40); self.setword(e + O['EVENT_PAINT_CANVAS'], 0x1234)
        self.call(PSYMS['lvh_on_paint'], a0=win, a1=e, count=100000)
        return [(b, src[0], dst[0], dst[2]) for b, src, dst in self.put]

    def leave(self):
        """What stock does for navigator_back: the window in front ends, the one under it is in front."""
        fn, cx = self.bound[(self.OVER, O['EVT_DESTROY'])]
        self.call(fn, a0=cx, a1=0, count=BIG); self.top_main = WIN

    def pull(self, xs, lift, y=300):
        """A contact at 12 ms steps along xs; the calls of all its ticks."""
        seen, t0 = [], self.us // 1000 + 4
        for i, x in enumerate(xs):
            at = t0 + 12 * i
            self.report(at, (3, 0, x), (3, 1, y), *([(3, 24, 1), (3, 24, 0)] if not i else [(3, 24, 1)] if i == 1 else []))
            self.tick(us=12000); seen += self.calls
        self.report(t0 + 12 * len(xs) + lift, (3, 24, 0))
        for us in (8000 + lift * 1000, 8000, 8000): self.tick(us=us); seen += self.calls
        return seen

def stack_tests(ctx):
    """One LVGL page over another (patch/lvhost.c)."""
    expect = ctx.expect
    m = LVS(); m.play([(0, 330), (12, 318), (34, 296), (46, 284)], 70); m.settle(); row = m.span()[0]; under = m.word(PSYMS['lvh'] + 12)
    expect(m.painted(WIN) == [(under, 0, 0, W)], 'alone a page is painted whole')
    expect(m.above() == 0 and row > 3, 'a second page opens over the list'); over = m.word(PSYMS['lvh'] + 12)
    expect(m.painted(WIN) == [(under, 0, 0, W)], 'the list keeps its last frame for its own window')
    way = []
    for _ in range(30):
        m.tick(); way.append(m.painted(m.OVER))
        if way[-1][0][0] == over: break
    lines = [p for p in way if len(p) == 2]
    expect(len(lines) >= 10 and all(a[0] == under and b[0] == over and a[3] == b[2] and b[2] + b[3] == W and a[1] == (W - b[2]) // 3 for a, b in lines), f'they slide side by side, no column drawn twice ({lines[:3]})')
    expect(all(p[1][2] >= q[1][2] for p, q in zip(lines, lines[1:])) and way[-1] == [(over, 0, 0, W)], 'from the right until the new page has the window')
    m.settle(); m.calls = []; expect(m.call(PSYMS['lvradio_open'], count=BIG) == 0 and ('window_open', 'm1plus_lvgl') not in m.calls, 'a page without per-instance state does not open a second time')
    m.leave(); m.tick(4); p = m.painted(WIN)
    expect(len(p) == 2 and {x[0] for x in p} == {under, over}, f'on the way back both show, before LVGL runs again ({p})')
    m.tick(25)
    expect(m.painted(WIN) == [(under, 0, 0, W)] and over not in m.bitmaps, "then the list has its window, and the other's frame is freed")
    m.settle(); expect(m.span()[0] == row, f'it stands where it was ({m.span()[0]}, {row})')
    m.play([(0, 330), (12, 318), (34, 296), (46, 284)], 70); expect(m.moving(), 'and scrolls again'); m.settle()
    # quick taps: Back while the page still comes in, the paint before stock ends the window, a tap while the page below is asleep
    back = [(0, 55), (12, 55)]   # (the bar's 30 px over the page)
    m.above(); m.tick(6); p = m.painted(m.OVER); m.seen = []; m.play(back, 24, x=30, wait=16); calls = m.seen; half = m.painted(m.OVER)
    expect(('navigator_back',) in calls and len(p) == len(half) == 2 and p[1][2] > half[1][2] > 0, f'Back works while the page comes in ({p}, {half})')
    expect(m.painted(WIN) == half, 'until its window is gone the one below is painted with it, where it was')
    m.leave(); expect(m.painted(WIN) == half, f'then it goes away from there ({m.painted(WIN)})')
    m.tick(3); q = m.painted(WIN); expect(q[1][2] > half[1][2], f'without coming nearer ({q})')
    m.point('down', 30, 55); m.tick(2); m.point('up', 30, 55); seen = []
    for _ in range(60): m.tick(); seen += m.calls
    expect(seen.count(('navigator_back',)) == 1, 'a second tap on Back during the slide counts once the page stands')
    m.destroy(); m = LVS(); m.play([(0, 330), (12, 318), (34, 296), (46, 284)], 70); m.settle(); m.above(); m.tick(30); m.settle(); m.play(back, 40, x=30, wait=30); p = [q for q in m.painted(WIN) if q[3]]
    expect(p == m.painted(m.OVER), f'closed at rest the paint before the slide is the whole page, not a flash of the list ({p})')
    m.leave(); m.point('down', 30, 55); m.tick(); m.point('move', 90, 55); m.point('up', 90, 55); seen = []
    for _ in range(40): m.tick(); seen += m.calls
    expect(('navigator_back',) not in seen, 'a drag during the slide does nothing'); m.settle()
    # the edge
    m.above(); m.tick(30); m.settle()
    seen = m.pull([6, 30, 60, 90], 60); expect(('navigator_back',) in seen, 'a quick pull from the left edge leaves the page')
    m.leave(); m.tick(1); p = m.painted(WIN); expect(len(p) == 2 and p[1][2] > 60, f'which goes on from where the finger left it ({p})')
    m.tick(30); m.settle(); m.above(); m.tick(30); m.settle()
    seen = m.pull([6, 30, 60, 62, 62, 62, 62, 62, 62, 62, 62, 62], 60); m.tick(30)
    expect(('navigator_back',) not in seen and len(m.painted(m.OVER)) == 1, 'a short one that stopped lets it go back in place')
    seen = m.pull([100, 130, 180], 60); expect(('navigator_back',) not in seen and len(m.painted(m.OVER)) == 1, 'nor does a swipe from elsewhere move it'); m.settle()
    # an edge press interrupted by a dialog does not synthesize a Back tap
    t0 = m.us // 1000 + 4; m.report(t0, (3, 0, 6), (3, 1, 25), (3, 24, 1)); m.tick(us=8000)
    m.top_window = 0x20002000; m.tick(us=8000); m.top_window = 0; m.tick(us=8000); m.tick(us=8000)
    expect(('navigator_back',) not in m.calls, 'an edge press cut off by a dialog does not fire Back')
    # everything closes, in either order
    for order in ((WIN, m.OVER), (m.OVER, WIN)):
        m = LVS(); kept = dict(m.owned); m.above(); m.tick(30)
        for win in order: fn, cx = m.bound[(win, O['EVT_DESTROY'])]; m.call(fn, a0=cx, a1=0, count=BIG)
        expect(not m.owned and not m.bitmaps and not m.word(PSYMS['lvh'] + 4), f'Home closes both and nothing is left ({list(m.owned.values())}, {len(kept)})')

def deep_tests(ctx):
    """A page over one of its own kind, over an open album and over Now Playing (lvh_page.data, lvt_sleep, lvp_sleep)."""
    expect = ctx.expect
    ends = lambda m, win: (lambda b: m.call(b[0], a0=b[1], a1=0, count=BIG))(m.bound[(win, O['EVT_DESTROY'])])

    def push(m, win, fn, *args):
        m.windows['m1plus_lvgl'] = win
        r = m.call(PSYMS[fn], **{f'a{i}': a for i, a in enumerate(args)}, count=BIG)
        m.top_main = win; m.tick(30); m.settle(); m.tick(60)
        return r

    def pop(m, win, under):
        ends(m, win); m.top_main = under; m.tick(40); m.settle(); m.tick(60)
    plain = LVR(); plain.artist('A00'); plain.tap_at(150, 330); plain.settle(); plain.tick(60); plain.destroy(); kept = sorted(plain.owned.values())   # (the tables of the covers' colours and the lengths stay)
    wins = [0x24310000 + 0x10000 * i for i in range(9)]
    scope = O['CLASS_ARTISTS']
    m = LVR(); m.artist('A00'); page = m.frame()
    m.tap_at(150, 330); m.settle(); m.tick(60); album = m.frame()
    expect(album != page and m.call(PSYMS['lvd_shown'], count=1000), "an artist's album is open")
    expect(push(m, wins[0], 'lvalbums_artist_open', m.rec('Unknown Artist' if 'B00' not in NAMES else 'B00'), scope) == 0, 'another artist opens over it')
    other = m.frame(); expect(other not in (album, page) and not m.call(PSYMS['lvd_shown'], count=1000), 'with its own page')
    expect(push(m, wins[1], 'lvalbums_artist_open', m.rec('A00'), scope) == 0 and m.frame() == page, 'and the first one once more, over that')
    pop(m, wins[1], wins[0]); expect(m.frame() == other, 'Back: the second artist')
    pop(m, wins[0], WIN); expect(m.frame() == album and m.call(PSYMS['lvd_shown'], count=1000), 'Back: the album is open as it was')
    m.tap_at(30, 25); m.settle(); m.tick(60); expect(m.frame() == page, 'which closes into its list'); m.destroy()
    expect(sorted(m.owned.values()) == kept and not m.bitmaps, f'every block is freed ({list(m.owned.values())})')
    m = LVR(); m.artist('A00'); m.tap_at(150, 330); m.settle(); m.tick(30)
    seen = [push(m, w, 'lvalbums_artist_open', m.rec('A00'), scope) for w in wins]
    expect(seen == [0] * 8 + [0xffffffff], f'as many as there is room for ({seen})')
    for w in (WIN, *wins[3:8], *wins[:3]): ends(m, w)
    expect(sorted(m.owned.values()) == kept and not m.bitmaps and not m.word(PSYMS['lvh'] + 4), f'Home closes them in any order ({list(m.owned.values())})')
    m = LVN().album(); m.tap_at(120, NP_ROW); m.settle(); m.reports(1); m.tick(80); m.settle(); m.tick(80); np = m.frame()
    expect(m.up() == 1 and push(m, wins[0], 'lvradio_open') == 0 and not m.up(), 'a page opens over Now Playing')
    pop(m, wins[0], WIN); expect(m.up() == 1 and m.frame() == np, 'Back: it is there as it was')
    m.tap_at(160, 20); m.settle(); expect(m.up() == 0 and m.call(PSYMS['lvd_shown'], count=1000), 'it closes to the album under it')
    m.tap_at(30, 25); m.settle(); m.tick(30); m.destroy(); expect(not m.bitmaps and list(m.owned.values()) == [65536], f'and all of it is freed ({list(m.owned.values())})')
    # Back while a page still slides within its window: the window goes from full screen, not from where that slide was
    m = LVR(); m.artist('A00')
    expect(push(m, wins[0], 'lvalbums_artist_open', m.rec('A00'), scope) == 0, 'an artist over an artist')
    m.call(PSYMS['lvh_slide_local'], a0=0xffffffff, count=BIG); m.tick(4)
    busy, seen = m.call(PSYMS['lvh_busy'], count=10000), []
    m.point('down', 30, 25); m.tick(1); seen += [c[0] for c in m.calls]
    m.point('up', 30, 25); m.tick(1); seen += [c[0] for c in m.calls]
    ends(m, wins[0]); m.top_main = WIN
    p = m.painted(WIN)
    expect(busy == 1 and 'navigator_back' in seen and len(p) == 1 and p[0][2] == 0 and p[0][3] == W,
           f'Back during a slide within the window starts from full screen (busy={busy}, {seen}, {p})')
    m.destroy()

PL_VIEW, PL_SORT, PINS = '/mnt/data/m1plus/playlists-view', '/mnt/data/m1plus/playlists-sort', '/mnt/mmc/.m1plus/home-pins'
PL_WIN = 0x24320000
PL_Y = TOP + 10   # the grid's first cover
LISTS = ((3, 'Beta', (0, 1, 2, 3)), (1, 'alpha', (4,)), (2, 'Gamma', ()))   # (id, name, its songs' albums)

class LVPL(LVN):
    """LVGL Playlists: LISTS over LVD's albums."""
    TRAPS = LVN.TRAPS + ('pal_light',)

    def __init__(self, lists=LISTS, files=(), **kw):
        self.light = 0
        super().__init__(**kw)
        self.fs[PL_SORT] = b'0\n'
        self.fs.update(dict(files))
        self.db = {'/mnt/data/database.db': [100, 0, 4096]}
        self.playlists, self.playlist_songs = [], {}
        for pid, name, songs in lists: self.add(pid, name, songs)
        xx = os.path.join(WORK, 'rootfs/release/assets/default/raw/images/xx')
        for f in os.listdir(xx):
            if f.startswith(('pl_ic_', 'rm_', 'pod_ic_vs', 'pod_nav_listplus', 'pod_chev', 'sg_tick')) and f.endswith('.png'):
                with Image.open(os.path.join(xx, f)) as im: self.images[f[:-4]] = (*im.size, im.convert('RGBA').tobytes())

    def add(self, pid, name, songs):
        rec = self.record(album='', artist='', title=name, rid=pid)
        self.setword(rec + O['REC_DISC'], pid)
        self.playlists.append(rec)
        self.playlist_songs[pid] = [self.album_tracks[sorted(self.album_tracks)[a]][0] for a in songs]

    def _hook(self, u, address, size, _):
        name = self.handlers.get(address, '')
        if name == 'pal_light':
            u.reg_write(UC_MIPS_REG_V0, self.light); u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))
            return None
        return super()._hook(u, address, size, _)

    def open(self): return self.call(PSYMS['playlists_open'], count=BIG)

    def cell(self, i):
        """The colours of cell i's four quarters."""
        x, y = 12 + i % 2 * 152, PL_Y + i // 2 * 200
        return [self.px(x + qx, y + qy) for qy in (36, 108) for qx in (36, 108)]

    def rest(self, n=60):
        self.settle(); self.tick(n); self.settle()

    def card(self, row, x=237):
        """A row of the "..." card (x 237) or of the list-plus card (190); the calls."""
        self.tap_at(x, 25); self.settle()
        calls = self.tap_at(200, card_y(self, row)); self.settle()
        return calls

    def hold(self, x, y):
        self.point('down', x, y); self.tick(50); self.point('up', x, y); self.settle()

    def sheet(self, x, y, row):
        """Holds the item at (x, y) and taps the sheet's row (Play, Shuffle, Pin, Add to Playlist, Play Next, Play After)."""
        self.hold(x, y)
        words = menu(self)
        y0 = H - 8 - 6 - 44 * (len(words) - row) + 22
        calls = self.tap_at(150, y0)
        for _ in range(60): self.tick(); calls += self.calls
        return calls

def model(m, i):
    """Word i of the model the list draws (patch/lvpage.h lvl_model): 19 title, 46 select, 55 seltitle."""
    return m.word(m.word(PSYMS['lst']) + 4 * i)

def selected(m):
    """(select, the title shown in select mode): (0, None) outside it."""
    return model(m, 46), m.read_cstr(model(m, 55)) if model(m, 55) else None

def tool(m, k, n=2):
    """The bottom bar's pill k of n."""
    seen = m.tap_at((W - 60 * n) // 2 + 60 * k + 30, H - O['SG_BAR_H'] // 2 - 1)
    for _ in range(20): m.tick(); seen += m.calls
    return seen

def tap(m, x, y):
    seen = m.tap_at(x, y)
    for _ in range(20): m.tick(); seen += m.calls
    return seen

def shown_lists(**kw):
    m = LVPL(**kw)
    assert m.open() == 0
    m.rest()
    return m

def playlists_page_tests(ctx):
    """LVGL Playlists (patch/lvplaylists.c): the opener, the grid and list, the orders and the list-plus card."""
    expect = ctx.expect
    m = LVPL(); m.calls = []
    expect(m.open() == 0 and ('window_open', 'm1plus_lvgl') in m.calls and ('window_open', 'm1plus_playlists') not in m.calls, f'the opener opens the LVGL page ({m.names()})')
    most = 0
    for _ in range(40):
        m.tick(); most = max(most, sum(1 for c in m.calls if c[0] == 'widget_load_image' and c[1].startswith('file://')))
    m.rest()
    red = [colour(i) for i in range(5)]
    expect(m.cell(0) == [red[4]] * 4, 'Title order: alpha first, one album full size')
    expect(m.cell(1) == [red[0], red[1], red[2], red[3]], f'then Beta, a mosaic of four ({m.cell(1)})')
    expect(len(set(m.cell(2))) <= 2 and not set(m.cell(2)) & set(red), 'then Gamma, without songs: the placeholder')
    expect(most == 1, f'one source picture a tick ({most})')
    m.card(2)
    expect(m.fs[PL_SORT] == b'a\n' and m.cell(1) == [red[0], red[1], red[2], red[3]] and m.cell(2) == [red[4]] * 4, 'the ticked Title reverses: Z-A')
    for row, text in ((3, b'1\n'), (4, b'2\n'), (5, b'3\n'), (2, b'0\n')):
        calls = m.card(row)
        expect(m.fs[PL_SORT] == text, f'order row {row} saves {text!r} ({m.fs[PL_SORT]!r})')
    m.card(1)
    expect(m.fs[PL_VIEW] == b'0\n' and m.px(36, TOP + 30) == red[4], 'List: rows of a cover and two lines')
    m.card(0)
    expect(m.fs[PL_VIEW] == b'1\n' and m.cell(0) == [red[4]] * 4, 'Grid again')
    m.windows['m1plus_lvgl'] = PL_WIN
    calls = m.card(0, x=190)
    expect(('window_open', 'm1plus_lvgl') in calls and ('window_open', 'm1plus_keyboard') not in calls,
           f'New Playlist: LVGL keyboard prompt ({[c for c in calls if c[0] == "window_open"]})')
    m.top_main = PL_WIN; m.settle()
    expect(m.call(PSYMS['lvkb_shown'], count=1000) == 1, 'New Playlist prompt opens with LVGL keyboard shown')
    m.call(PSYMS['lvkb_set_text'], a0=m.cstr('  Mix  '), count=BIG)
    m.call(PSYMS['lkp_act'], a0=160, a1=0, count=BIG)   # LVK_CHANGE
    # Park/wake across Control Center preserves typed text
    cc_win = m.alloc(0x80); m.u.mem_write(cc_win, bytes(0x80))
    m.setword(cc_win + 8, 320); m.setword(cc_win + 12, 450)
    m.windows['m1plus_lvgl'] = cc_win
    r = m.call(PSYMS['pd_open_dialog'], a0=m.cstr('dialog/dropdown_dialog'), count=BIG)
    m.top_main = cc_win; m.settle()
    m.call(PSYMS['lvh_on_destroy'], a0=cc_win, a1=0, count=20000000)
    m.window = m.top_main = PL_WIN; m.tick(3); m.settle()
    expect(r == 0 and m.read_cstr(m.call(PSYMS['lvkb_text'], count=10000)) == '  Mix  ',
           f'prompt text preserved across Control Center ({r}, {m.read_cstr(m.call(PSYMS["lvkb_text"], count=10000))!r})')
    m.create_ret = 7; m.calls = []
    # Submit via navbar right Done pill (x=285, y=25)
    calls = m.tap_at(285, 25)
    expect(('navigator_back',) in calls and ('createPlayListItem', 'Mix', 3) in calls,
           f'Done trims and creates playlist ({[c for c in calls if c[0] in ("navigator_back", "createPlayListItem")]})')
    m.add(7, 'Mix', (5,)); m.db['/mnt/data/database.db'][0] += 1
    fn, cx = m.bound[(PL_WIN, O['EVT_DESTROY'])]; m.call(fn, a0=cx, a1=0, count=BIG)
    m.top_main = WIN; m.windows['m1plus_lvgl'] = WIN; m.rest()
    expect(m.cell(3) == [red[0]] * 4 or m.cell(3) == [colour(5)] * 4, 'the list is read again')
    m.calls = []; m.call(PSYMS['pl_new_fire'], a0=0, count=BIG)
    expect(('window_open', 'm1plus_lvgl') in m.calls, f'and the new playlist opens ({[c for c in m.calls if c[0] == "window_open"]})')
    m = shown_lists()
    calls = m.card(2, x=190); calls += m.calls
    expect('stock_playlist_export' in [c[0] for c in calls], f'Export: the stock code ({[c[0] for c in calls]})')
    m.u.mem_map(WIN, 0x1000)   # (the confirm dialog sizes its scrim by the window)
    m.confirm_yes = True; calls = m.card(1, x=190)
    expect('importPlayList' in [c[0] for c in calls], 'Import: asked, then the stock import')
    calls = m.card(3, x=190)
    expect(('window_open', 'm1plus_playlists') not in calls and selected(m) == (1, 'Select Items'), 'Delete Playlists: select mode on this page')
    m = shown_lists(); plain = m.cell(1)
    tones = m.alloc(12); m.setword(tones, 0xff8040a0)
    m.setword(STACK + 16, tones); m.setword(STACK + 20, 1)   # (plc_set's 5th and 6th argument)
    expect(m.call(PSYMS['plc_set'], a0=3, a1=m.cstr('Beta'), a2=1, a3=1, count=BIG) == 0, 'Beta gets a chosen cover, its name on it')
    m.top_main = 0x20001000; m.tick(2); m.top_main = WIN; m.rest()
    white = lambda: sum(m.px(x, y) == 0xffffffff for y in range(PL_Y + 6, PL_Y + 60) for x in range(172, 296))
    expect(not set(m.cell(1)) & set(plain) and white() > 20, f'which the list shows when it is back in front ({m.cell(1)}, {white()})')
    m = shown_lists(lists=())
    expect(m.open() == 0 and m.word(PSYMS['lvh'] + 12), 'without playlists the page still opens')
    empty = m.frame(); m.add(4, 'New', (0,)); m.top_main = 0x20001000; m.tick(2); m.top_main = WIN; m.rest()
    expect(m.cell(0) == [colour(0)] * 4 and m.frame()[W * 250 * 4:] != empty[W * 250 * 4:], 'the first playlist takes the place of the empty line')

def playlists_use_tests(ctx):
    """LVGL Playlists: tap, sheet, park and close (patch/lvplaylists.c)."""
    expect = ctx.expect
    m = shown_lists()
    calls = m.tap_at(80, PL_Y + 70)
    expect(('window_open', 'm1plus_lvgl') in calls, f'a tap opens the playlist ({[c for c in calls if c[0] == "window_open"]})')
    for row, what in ((0, 'Play'), (1, 'Shuffle')):
        m = shown_lists(); calls = m.sheet(232, PL_Y + 70, row)
        expect(m.up() == 1 and m.played and len(m.played[0]) == 4 and (row or m.played[1] == 0), f'{what}: Now Playing, then the four songs ({m.played and m.played[1]})')
    m = shown_lists(); m.sheet(232, PL_Y + 70, 2)
    expect('Beta' in m.fs.get(PINS, b'').decode('utf-8', 'replace'), f'Pin Playlist pins it ({m.fs.get(PINS)!r})')
    m.sheet(232, PL_Y + 70, 2)
    expect('Beta' not in m.fs.get(PINS, b'').decode('utf-8', 'replace'), 'and then unpins it')
    calls = m.sheet(232, PL_Y + 70, 3)
    expect(('picker_open', O['CLASS_PLAYLIST_SONGS']) in [c[:2] for c in calls], 'Add to Playlist: the picker')
    for row in (4, 5):
        m.up_calls.clear(); m.sheet(232, PL_Y + 70, row)
        expect(len(m.up_calls) == 1 and len(m.up_calls[0][0]) == 4, f'row {row} queues its songs ({m.up_calls})')
    m = shown_lists(); m.sheet(232, PL_Y + 70, 0); m.reports(1); m.tick(80); m.tap_at(276, 328); m.tick(20); rows = menu(m); m.did.clear()
    pick(m, 'powerm_sleep'); expect(rows and not menu(m) and 'pod_open_sleeptimer' in m.names(), f'the sheet of the player over it takes its taps ({rows}, {m.did})')
    m = shown_lists(); m.played = None; calls = m.sheet(80, PL_Y + 270, 0)
    expect(not m.up() and not m.played, 'an empty playlist plays nothing')
    m = shown_lists(lists=[(i, f'P{i:02d}', (i % 5,)) for i in range(1, 31)])
    m.drag(380, 100, 6); m.rest(); first = m.span()[0]; still = m.frame()
    m.windows['m1plus_lvgl'] = PL_WIN
    expect(first > 0 and m.call(PSYMS['lvradio_open'], count=BIG) == 0, 'another LVGL page opens over the list')
    m.top_main = PL_WIN; m.tick(30)
    fn, cx = m.bound[(PL_WIN, O['EVT_DESTROY'])]; m.call(fn, a0=cx, a1=0, count=BIG); m.top_main = WIN
    m.windows['m1plus_lvgl'] = WIN; m.rest()
    expect(m.span()[0] == first and m.frame() == still, f'and the list stands where it was ({m.span()[0]}, {first})')
    m.destroy()
    expect(list(m.owned.values()) in ([], [65536]) and not m.bitmaps, f'a closed page frees every block ({list(m.owned.values())})')

def playlists_select_tests(ctx):
    """Delete Playlists: select mode on the LVGL page, stock's delete."""
    expect = ctx.expect
    m = shown_lists(); m.card(3, x=190)
    tap(m, 80, PL_Y + 70); expect(selected(m) == (1, '1 Selected'), f'a tap marks ({selected(m)})')
    tap(m, O['SG_SELALL_R'] - 30, 25); expect(selected(m)[1] == '3 Selected', f'Select All ({selected(m)})')
    tap(m, O['SG_SELALL_R'] - 30, 25); expect(selected(m)[1] == 'Select Items', 'and none')
    tap(m, 232, PL_Y + 70)
    m.u.mem_map(WIN, 0x1000); m.confirm_yes = False
    calls = tool(m, 0, 1)
    expect('batch_delete_file' not in [c[0] for c in calls] and selected(m)[1] == '1 Selected', 'No: nothing is deleted, the mode stays')
    m.confirm_yes = True; calls = tool(m, 0, 1)
    bd = [c for c in calls if c[0] == 'batch_delete_file']
    expect(bd and bd[0][1] == O['CLASS_PLAYLISTS'] and bd[0][4:] == (0, 0, [next(i for i, r in enumerate(m.playlists) if m.read_cstr(m.word(r + O['REC_TITLE'])) == 'Beta')]), f'Yes: batch_delete_file on the stock list with that row ({bd})')
    expect(selected(m) == (0, None), 'and the mode ends')
    m = shown_lists(); m.card(3, x=190); tap(m, 30, 25)
    expect(selected(m) == (0, None) and 'navigator_back' not in m.names() and m.cell(0) == [colour(4)] * 4, 'the x leaves the mode, not the page')

def playlists_picker_tests(ctx):
    """The Add to Playlist picker drawn by LVGL (patch/lvpick.c) over the page whose sheet asked for it."""
    expect = ctx.expect
    def picker():
        m = shown_lists(); del m.handlers[PSYMS['picker_open']]
        m.windows['m1plus_lvgl'] = PL_WIN
        calls = m.sheet(232, PL_Y + 70, 3); m.top_main = PL_WIN; m.rest()
        return m, calls
    def closed(m, calls):
        """The picker's window went: its page is destroyed, the one below in front."""
        assert ('navigator_back',) in calls, [c[0] for c in calls]
        fn, cx = m.bound[(PL_WIN, O['EVT_DESTROY'])]; m.call(fn, a0=cx, a1=0, count=BIG); m.top_main = WIN
        m.windows['m1plus_lvgl'] = WIN; m.rest()
    row = lambda i: 50 + O['LIST_ROW_H'] * i + 30
    name = lambda m: m.read_cstr(model(m, 19))
    m, calls = picker()
    expect(name(m) == 'Add to Playlist' and ('window_open', 'm1plus_playlists') not in calls and model(m, 0) == 2 + len(LISTS), f'the LVGL picker, New Playlist and Favorites first ({name(m)}, {model(m, 0)})')
    m.frame(); tap(m, 150, row(4)); expect(model(m, 33) == 2, 'a tap asks for an add: x and the check')
    calls = tap(m, 290, 25)
    added = [c for c in calls if c[0] == 'batch_add_file']
    expect(len(added) == 1 and ('toast', 'msg_addplaylistsuccess') in [c[:2] for c in calls], f'Done: batch_add_file, said ({[c[0] for c in calls][:20]})')
    closed(m, calls); expect(name(m) != 'Add to Playlist', f'and the page is back ({name(m)})')
    m, _ = picker(); calls = tap(m, 30, 25); closed(m, calls)
    expect(name(m) != 'Add to Playlist' and 'batch_add_file' not in [c[0] for c in calls], 'Back, nothing asked, closes it')
    m, _ = picker()
    kb_win = PL_WIN + 0x1000
    m.windows['m1plus_lvgl'] = kb_win
    calls = tap(m, 150, row(0))
    expect(('window_open', 'm1plus_lvgl') in calls and ('window_open', 'm1plus_keyboard') not in calls,
           f'New Playlist in picker: LVGL keyboard prompt ({[c for c in calls if c[0] == "window_open"]})')
    m.top_main = kb_win; m.settle()
    m.create_ret = 9; m.calls = []
    m.call(PSYMS['lvkb_set_text'], a0=m.cstr('Fresh'), count=BIG)
    m.call(PSYMS['lkp_act'], a0=161, a1=0, count=BIG)   # LVK_GO
    expect(('navigator_back',) in m.calls and ('createPlayListItem', 'Fresh', 3) in m.calls,
           f'picker New Playlist submits via LVK_GO ({[c for c in m.calls if c[0] in ("navigator_back", "createPlayListItem")]})')
    fn, cx = m.bound[(kb_win, O['EVT_DESTROY'])]; m.call(fn, a0=cx, a1=0, count=BIG)
    m.top_main = PL_WIN; m.windows['m1plus_lvgl'] = PL_WIN; m.rest()
    # Direct lvkb_prompt_open with initial text (e.g. Rename Playlist) pre-fills field and submits edited name
    m.windows['m1plus_lvgl'] = kb_win; m.calls = []
    m.setword(STACK + 16, 63); m.setword(STACK + 20, PSYMS['lpk_named'])
    r = m.call(PSYMS['lvkb_prompt_open'], a0=m.cstr('Rename Playlist'), a1=m.cstr('Playlist name'),
               a2=m.cstr('OldName'), a3=m.cstr('Done'), count=BIG)
    expect(r == 0 and ('window_open', 'm1plus_lvgl') in m.calls and ('window_open', 'm1plus_keyboard') not in m.calls,
           f'lvkb_prompt_open opens LVGL window ({r})')
    m.top_main = kb_win; m.settle()
    expect(m.read_cstr(m.call(PSYMS['lvkb_text'], count=10000)) == 'OldName',
           f'initial text loaded ({m.read_cstr(m.call(PSYMS["lvkb_text"], count=10000))!r})')
    # Shift must be OFF when non-empty initial text is loaded (typing 's' appends lowercase 's', not 'S')
    m.tap_at(64, 338); m.settle()   # QWERTY row 1 key 1 = 's' (pad top 270 + row1 68 = 338)
    expect(m.read_cstr(m.call(PSYMS['lvkb_text'], count=10000)) == 'OldNames',
           f'Rename opens with Shift OFF so typing appends lowercase ({m.read_cstr(m.call(PSYMS["lvkb_text"], count=10000))!r})')
    m.call(PSYMS['lvkb_set_text'], a0=m.cstr('Renamed'), count=BIG)
    m.calls = []
    m.call(PSYMS['lkp_act'], a0=161, a1=0, count=BIG)
    expect(('navigator_back',) in m.calls and ('createPlayListItem', 'Renamed', 3) in m.calls,
           f'lvkb_prompt_open submits renamed text ({[c for c in m.calls if c[0] in ("navigator_back", "createPlayListItem")]})')
    # Saved Z-A playlist sort is followed by the picker (row 4 is alpha -> colour(4))
    m = shown_lists(files={PL_SORT: b'a\n'}); del m.handlers[PSYMS['picker_open']]
    m.windows['m1plus_lvgl'] = PL_WIN
    m.sheet(232, PL_Y + 70, 3); m.top_main = PL_WIN; m.rest()
    expect(m.px(36, row(4)) == colour(4), f'picker follows saved Z-A sort ({m.px(36, row(4)):#x} vs {colour(4):#x})')

AR = sibling('artists')
AR_SORT = '/mnt/data/m1plus/artists-sort'
BG = '/mnt/data/m1plus/appearance-background'
RED = bytes((200, 40, 40, 255))
RED_PX = struct.unpack('<I', RED)[0]
ROW_H = 52   # LVL_LINE_H
NAMES = [f'{chr(65 + i // 2)}{i:02d}' for i in range(20)] + ['Unknown Artist']

class LVR(LVS):
    """LVGL Artists and one artist's albums. Artist A00 has a photo; every artist has the albums "<name> One" (1990) and "<name> Two" (2001)."""
    def __init__(self, files=(), photo=(0,)):
        self.put = []
        LVM.__init__(self, 0)
        self.handlers[pod.FUNCTIONS['is_playing'][2]] = 'is_playing'
        self.sync, self.seen = set(), []
        self.stock_songlist = True
        self.fs.update(LIST); self.fs.update(dict(files))
        self.class_lists[O['CLASS_ARTISTS']] = [artist_rec(self, n, -1 if n == 'Unknown Artist' else i + 1) for i, n in enumerate(NAMES)]
        self.class_lists[O['CLASS_COMPOSERS']] = [artist_rec(self, n, i + 1) for i, n in enumerate(('Bach', 'Mozart'))]
        self.class_lists[O['CLASS_GENRES']] = [artist_rec(self, n, i + 1) for i, n in enumerate(('Jazz', 'Rock'))]
        self.album_artists = [artist_rec(self, n, i + 1) for i, n in enumerate(('Zed', 'Various'))]
        library, songs = [], []
        for i, name in enumerate(NAMES + ['Bach', 'Mozart']):
            self.artist_albums[name], self.artist_songs[name] = [], []
            for k, (tail, year) in enumerate((('One', 1990), ('Two', 2001))):
                album = f'{name} {tail}'
                path = f'/mnt/mmc/{name}/{tail}/1.flac'
                self.artist_albums[name].append(self.record(album=album, artist=name, path=path, rid=100 + len(library)))
                library.append(self.record(album=album, artist=name, path=path, rid=len(library) + 1))
                song = self.record(album=album, artist=name, path=path, title='Song', rid=900 + len(library))
                self.setword(song + O['REC_YEAR'], year); songs.append(song); self.artist_songs[name].append(song)
                self.present.add(path)
                c = art_file(album_key(name, album)); self.present.add(c); self.files[c] = 4096
                self.images['file://' + c] = (ART, ART, art(k))
        self.composer_songs = self.artist_songs
        self.class_lists[O['CLASS_ALBUMS']] = library
        self.class_lists[O['CLASS_ALL_SONGS']] = songs
        for i in photo:
            for size, d in ((44, 44), (168, 168)):
                p = f'{AR.AP_DIR}/a{AR.ap_key(NAMES[i]):08x}-{size}.jpg'
                self.present.add(p); self.files[p] = 4096
                self.images['file://' + p] = (d, d, RED * (d * d))
        for name in NAV_PICS:
            with Image.open(os.path.join(WORK, 'rootfs/release/assets/default/raw/images/xx', name + '.png')) as im: self.images[name] = (*im.size, im.convert('RGBA').tobytes())

    def _hook(self, u, address, size, _):
        name, a1 = self.handlers.get(address, ''), u.reg_read(UC_MIPS_REG_A1)
        if name == 'is_playing':
            u.reg_write(UC_MIPS_REG_V0, 0); u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))
            return
        info = pod.DATA['CLASSINFO'][0]
        again = name == 'loadLocalClassList' and u.reg_read(UC_MIPS_REG_A0) == O['CLASS_ARTIST_SONGS'] and self.read_cstr(info + O['CLASSINFO_ALBUM'])   # the same from the browsing record
        if not again and (name != 'loadAlbumdetailList' or self.word(a1 + O['REC_ID']) == O['ID_ALL_SONGS'] & 0xffffffff): return super()._hook(u, address, size, _)
        # one album of an artist: its tracks (the harness's own query knows the All songs row alone)
        album = again or self.read_cstr(self.word(a1 + O['REC_ALBUM']))
        self.u.mem_write(info + O['CLASSINFO_ALBUM'], album.encode() + b'\0')
        tracks = [r for rows in self.artist_songs.values() for r in rows if self.read_cstr(self.word(r + O['REC_ALBUM'])) == album]
        self.calls.append((name, u.reg_read(UC_MIPS_REG_A0), a1))
        self.setword(info, O['CLASS_ARTIST_SONGS'])
        self.setword(pod.DATA['PDEQ_SHOWLIST'][0], self.new_deque(tracks))
        u.reg_write(UC_MIPS_REG_V0, len(tracks)); u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))

    def show(self, home=0):
        r = self.call(PSYMS['artists_open'], a0=home, count=BIG)
        self.settle(); self.tick(30)
        return r

    def rec(self, name):
        return next(r for r in self.class_lists[O['CLASS_ARTISTS']] if self.read_cstr(self.word(r + O['REC_TITLE'])) == name)

    def artist(self, name='A00', scope=None):
        r = self.call(PSYMS['lvalbums_artist_open'], a0=self.rec(name), a1=scope or O['CLASS_ARTISTS'], count=BIG)
        if not r: self.settle(); self.tick(60)
        return r

    def over(self):
        """The next page gets a window of its own."""
        self.windows['m1plus_lvgl'] = self.OVER

    def arrive(self):
        self.top_main = self.OVER
        self.tick(30); self.settle(); self.tick(60)

    def card(self, row):
        self.tap_at(237, 25); self.settle()
        calls = self.tap_at(200, card_y(self, row)); self.settle(); self.tick(20)
        return calls

    def hold(self, x, y):
        self.point('down', x, y); self.tick(50); self.point('up', x, y); self.tick(30); self.settle()

    def drawn(self, text, px):
        """Every letter of text was drawn at px since the glyphs were cleared."""
        return {c for c, s in self.glyphs if s == px} >= set(map(ord, text.replace(' ', '')))

    def redraw(self):
        self.call(PSYMS['lvl_redraw'], count=100000); self.tick()

def artists_list_tests(ctx):
    """LVGL Artists (patch/lvartists.c): the opener, the rows, the card."""
    expect = ctx.expect
    y0 = TOP + HEAD   # the first row, under the letter A
    m = LVR(); r = m.call(PSYMS['artists_open'], a0=0, count=BIG)
    expect(r == 0 and ('window_open', 'm1plus_lvgl') in m.calls and ('window_open', 'm1plus_artists') not in m.calls, f'artists_open opens the LVGL page ({r})')
    m.settle(); m.tick(30)
    expect(m.px(36, y0 + 26) == RED_PX and m.px(17, y0 + 7) != RED_PX, 'an artist with a photo has its round picture')
    expect(m.px(36, y0 + ROW_H + 10) & 0xffffff == 0x333333, f'one without has the placeholder ({m.px(36, y0 + ROW_H + 10):x})')
    m.redraw()
    expect(m.drawn('A00A01', 20) and m.drawn('ABCDEFGHIJ', 12), 'names, and every letter on the rail')
    m.drag(400, 100, 10, hold=8); m.settle(); at = m.call(PSYMS['lvl_off'], count=1000)
    expect(at > 100, 'the list scrolls')
    m.destroy()
    expect(not m.owned and not m.bitmaps, f'a closed page frees every block ({list(m.owned.values())})')

    for home, cls, text in ((O['HOME_GENRE'], 'CLASS_GENRES', 'Jazz'), (O['HOME_COMPOSER'], 'CLASS_COMPOSERS', 'Bach')):
        m = LVR(); m.show(home); m.redraw()
        expect(('loadLocalClassList', O[cls]) not in m.calls and m.drawn(text, 20) and m.px(36, y0 + 26) != RED_PX, f'{cls}: the same page without pictures')
        m.card(0)
        expect(m.fs[f'/mnt/data/m1plus/{cls[6:].lower()}-sort'] == b'a\n', f'{cls}: the card is Name alone, and Z-A is kept')
        m.setword(PSYMS['lvse_pending_scope'], 99)
        m.point('down', 150, 100); m.tick()
        for yy in range(130, 310, 30): m.point('move', 150, yy); m.tick(3)
        m.point('up', 150, 300); seen = []
        for _ in range(10): m.tick(); seen += m.calls
        expect(m.word(PSYMS['lvse_pending_scope']) == 99 and ('window_open', 'm1plus_lvgl') not in seen,
               f'{cls}: pull-down does not open Search (scope={m.word(PSYMS["lvse_pending_scope"])})')

    m = LVR(); m.show()
    m.setword(PSYMS['lvse_pending_scope'], 99)
    m.point('down', 150, 100); m.tick()
    for yy in range(130, 310, 30): m.point('move', 150, yy); m.tick(3)
    m.point('up', 150, 300); seen = []
    for _ in range(10): m.tick(); seen += m.calls
    expect(m.word(PSYMS['lvse_pending_scope']) == 1 and ('window_open', 'm1plus_lvgl') in seen,
           f'Artists pull-down opens Search Artists (scope={m.word(PSYMS["lvse_pending_scope"])})')

    m = LVR(); r = m.call(PSYMS['artists_open_src'], a0=0, count=BIG)
    expect(r == 0 and ('window_open', 'm1plus_lvgl') in m.calls, 'no source is the library: the LVGL page')

    m = LVR(); m.show()
    m.card(3)
    expect(m.fs[AR_SORT] == b'a\n' and m.px(36, y0 + 26) != RED_PX, 'Name turns the order round')
    m.card(3)
    expect(m.fs[AR_SORT] == b'0\n' and m.px(36, y0 + 26) == RED_PX, 'and back')
    calls = m.card(2); m.redraw()
    expect(('write_int_config', 1, 'PLAYSET', 'ARTISTTYPE') in calls and m.word(pod.DATA['ARTIST_TYPE'][0]) == 1 and m.drawn('ZedVarious', 20), f'Album Artists: the setting and the other list ({[c for c in calls if c[0] == "write_int_config"]})')
    calls = m.card(1)
    expect(('write_int_config', 0, 'PLAYSET', 'ARTISTTYPE') in calls, 'Artists again')
    calls = m.card(0)
    expect(('window_open', 'm1plus_lvgl') in calls and m.call(PSYMS['se_eng_lo'], count=1000) == 0
           and m.call(PSYMS['se_eng_hi'], count=1000) == 5 and m.call(PSYMS['se_eng_chip_now'], count=1000) == 1,
           'Search Artists opens unified LVGL Search with Artists pre-selected')
    # DB signature gating: returning to Albums, Artist Albums, or Artists with database.db unchanged skips SQLite queries
    def bounce(mm):
        seen = []
        mm.top_main = 0x20001000
        for _ in range(2): mm.tick()
        mm.top_main = WIN
        for _ in range(4): mm.tick(); seen += mm.calls
        return seen
    db = '/mnt/data/database.db'
    m = LVA(6, files=LIST); m.db = {db: [100, 0, 4096]}; assert m.open() == 0; m.settle()
    expect(('loadLocalClassList', O['CLASS_ALBUMS']) not in bounce(m), 'Albums return with unchanged DB skips loadLocalClassList')
    m.showlist = m.showlist[:-1]; m.db[db][0] += 1
    expect(('loadLocalClassList', O['CLASS_ALBUMS']) in bounce(m), 'Albums return after DB mtime bump reloads')
    m = LVR(); m.db = {db: [100, 0, 4096]}; m.show(); m.settle()
    expect(('loadLocalClassList', O['CLASS_ARTISTS']) not in bounce(m), 'Artists return with unchanged DB skips loadLocalClassList')
    m.db[db][0] += 1
    expect(('loadLocalClassList', O['CLASS_ARTISTS']) in bounce(m), 'Artists return after DB mtime bump reloads')
    m = LVR(); m.db = {db: [100, 0, 4096]}; m.artist('A00'); m.settle()
    seen = bounce(m)
    expect(not any(c[0] in ('loadAlbumList', 'loadLocalClassList') for c in seen),
           f'Artist Albums return with unchanged DB skips SQLite queries ({[c[0] for c in seen]})')
    m.db[db][0] += 1
    expect(any(c[0] == 'loadAlbumList' for c in bounce(m)), 'Artist Albums return after DB mtime bump reloads')
    # Failed/empty initial DB read must not cache db_ok, so returning retries even with identical DB stat
    m = LVA(0, files=LIST); m.db = {db: [100, 0, 4096]}; assert m.open() == 0; m.settle()
    m.showlist = [m.record(album='Recovered', artist='Art', path='/mnt/mmc/m/r.flac', rid=1)]
    expect(('loadLocalClassList', O['CLASS_ALBUMS']) in bounce(m),
           'Albums retries loadLocalClassList on return after an empty/failed initial read')
    m = LVR(); saved_artists = list(m.class_lists[O['CLASS_ARTISTS']]); m.class_lists[O['CLASS_ARTISTS']] = []
    m.db = {db: [100, 0, 4096]}; m.show(); m.settle()
    m.class_lists[O['CLASS_ARTISTS']] = saved_artists
    expect(('loadLocalClassList', O['CLASS_ARTISTS']) in bounce(m),
           'Artists retries loadLocalClassList on return after an empty/failed initial read')
    # Artist Albums: if albums load but artist songs fail (years missing), db_ok is not cached so return retries
    m = LVR(); saved_songs = list(m.artist_songs['A00']); m.artist_songs['A00'] = []
    m.db = {db: [100, 0, 4096]}; m.artist('A00'); m.settle()
    m.artist_songs['A00'] = saved_songs
    expect(any(c[0] == 'loadAlbumList' for c in bounce(m)),
           'Artist Albums retries on return when songs/years query previously failed')
    # Artists: simultaneous DB mtime bump + Use Sort Tags toggle with identical artist rows still re-sorts
    ST = sibling('sorttags')
    m = LVR(files={ST.SETTING: b'0\n', ST.ST: ST.table({(ST.PERSON, 'Coldplay'): 'AAA'})})
    m.class_lists[O['CLASS_ARTISTS']] = [artist_rec(m, 'Adele', 1), artist_rec(m, 'Coldplay', 2), artist_rec(m, 'Daft Punk', 3)]
    m.db = {db: [100, 0, 4096]}; m.show(); m.settle()
    order_before = [m.read_cstr(m.word(m.call(PSYMS['lva_rec'], a0=i, count=10000) + O['REC_TITLE'])) for i in range(3)]
    m.db[db][0] += 1; m.fs[ST.SETTING] = b'1\n'
    bounce(m)
    order_after = [m.read_cstr(m.word(m.call(PSYMS['lva_rec'], a0=i, count=10000) + O['REC_TITLE'])) for i in range(3)]
    expect(order_before == ['Adele', 'Coldplay', 'Daft Punk'] and order_after == ['Coldplay', 'Adele', 'Daft Punk'],
           f'Artists re-sorts when DB mtime and Use Sort Tags change together ({order_before} -> {order_after})')

def artists_row_tests(ctx):
    """LVGL Artists: the hold sheet and the taps."""
    expect = ctx.expect
    y0, row = TOP + HEAD, TOP + HEAD + 26
    m = LVR(); m.show()
    m.hold(150, row)
    before = dict(m.fs); m.tap_at(150, 425); m.settle()
    wrote = [p for p, v in m.fs.items() if before.get(p) != v and 'pin' in p]
    expect(wrote and b'A00' in m.fs[wrote[0]], f'the sheet\'s third row pins the artist ({wrote})')
    for y, how in ((325, 'Play'), (375, 'Shuffle')):
        m = LVR(); m.show(); m.hold(150, row)
        seen = m.tap_at(150, y)
        for _ in range(60): m.tick(); seen += m.calls
        names = [c[0] for c in seen]
        expect('start_player' in names and ('loadAlbumdetailList', O['CLASS_ARTIST_ALBUMS']) in [c[:2] for c in seen], f'{how}: the artist\'s songs start')
        expect(m.word(PSYMS['lvp'] + 4) == 1, f'{how}: over the list, in LVGL Now Playing')
    m = LVR(); m.show(O['HOME_GENRE']); m.hold(150, row)
    expect(not [c for c in m.tap_at(150, 425) if c[0] == 'start_player'], 'Genres have no sheet')

    m = LVR(); m.show(); m.drag(400, 200, 10, hold=8); m.settle(); m.tick(30); at = m.call(PSYMS['lvl_off'], count=1000)
    m.over(); calls = m.tap_at(150, 260)
    loads = [c for c in calls if c[0] == 'loadAlbumList']
    expect(('window_open', 'm1plus_lvgl') in calls and loads and loads[0][1] == O['CLASS_ARTISTS'], f'a tap opens that artist\'s albums ({loads[:1]})')
    m.arrive(); m.leave(); m.tick(40); m.settle()
    expect(m.call(PSYMS['lvl_off'], count=1000) == at > 0, 'back: the list stands where it was')
    m = LVR(); m.show(O['HOME_COMPOSER']); m.over()
    calls = m.tap_at(150, row)
    expect([c[1] for c in calls if c[0] == 'loadAlbumList'][:1] == [O['CLASS_COMPOSERS']], 'a composer\'s albums')
    m = LVR(); m.show(O['HOME_GENRE'])
    calls = m.tap_at(150, row)
    expect([c for c in calls if c[0] == 'window_open' and c[1] == 'm1plus_lvgl'], f'a genre opens its songs ({[c for c in calls if c[0] == "window_open"]})')

    m = LVR(); m.show()
    m.top_main = 0x20001000; m.tick(2)
    m.class_lists[O['CLASS_ARTISTS']] = m.class_lists[O['CLASS_ARTISTS']][1:]
    m.top_main = WIN; m.settle(); m.tick(30)
    expect(m.px(36, y0 + 26) != RED_PX, 'in front again the list is read again')

def artist_albums_tests(ctx):
    """One artist's albums in LVGL (patch/lvalbums.c, scoped)."""
    expect = ctx.expect
    pill = 50 + O['AL_HEAD_PILL_Y'] + O['SG_PILL_H'] // 2
    first = 50 + O['AL_HEAD_END']
    at = lambda i, top=first: top + ROW * i + 45
    m = LVR(); expect(m.artist() == 0, 'it opens')
    m.redraw()
    expect(m.px(160, 50 + O['AL_PHOTO_Y'] + 30) == RED_PX, 'the head has the photo')
    expect((m.px(10, 10) & 255) > 40 and (m.px(10, 10) & 255) > (m.px(10, 10) >> 8 & 255), f'and a blurred background from the photo ({m.px(10, 10):08x})')
    # Seamless 480-row blurred background extends under the 30 px status bar with smooth top darkening
    bp = m.call(PSYMS['lvl_bar_px'], count=10000)
    expect(bp != 0, f'artist page exposes 320x30 blurred status bar strip ({bp:#x})')
    bar_raw = bytes(m.u.mem_read(bp, W * 30 * 4))
    pg_raw = m.frame()
    # Row 29 of status bar matches row 0 of page seamlessly (no hard seam)
    seam_max = max(abs(bar_raw[(29 * W + x) * 4 + c] - pg_raw[x * 4 + c]) for x in range(0, W, 8) for c in range(3))
    expect(seam_max <= 4, f'status bar row 29 meets artist page row 0 seamlessly (max diff={seam_max})')
    # Every pixel in the 30 px status bar stays within NP_BAR_LUM_MAX for white icon contrast
    lum_max = max(2126 * bar_raw[i] ** 2 + 7152 * bar_raw[i + 1] ** 2 + 722 * bar_raw[i + 2] ** 2
                  for i in range(0, W * 30 * 4, 32))
    expect(lum_max <= O['NP_BAR_LUM_MAX'], f'status bar pixels stay readable (lum_max={lum_max} <= {O["NP_BAR_LUM_MAX"]})')
    # Bright-cover Album/Podcast top gradient row matches m1_bar_color (no status bar seam)
    m.setword(STACK + 16, O['AH_TINT_ROWS'])
    raw0 = m.call(PSYMS['m1_shade'], a0=0x00ffffff, a1=0, a2=O['AH_TINT_A_TOP'], a3=O['AH_TINT_A_BOT'], count=10000)
    want_top = m.call(PSYMS['lvh_rgb'], a0=m.call(PSYMS['m1_bar_color'], a0=raw0, count=10000), count=10000) & 0xffffff
    m.setword(STACK + 16, O['AH_TINT_ROWS'])
    got_top = m.call(PSYMS['lvh_ground'], a0=0x00ffffff, a1=0, a2=O['AH_TINT_A_TOP'], a3=O['AH_TINT_A_BOT'], count=10000)
    expect(got_top == want_top, f'bright cover lvh_ground(y=0) matches m1_bar_color ({got_top:#x} == {want_top:#x})')
    expect(m.drawn('A00', 22) and m.drawn('PlayShuffle', 18) and m.drawn('19902001', 18), 'name, pills and the years')
    expect(shows(m, 36, at(0), 0) and shows(m, 36, at(1), 1) and not shows(m, 36, at(2), 0), 'the albums by title, then All Songs without a cover')
    # The pills stand midway between the name and the first cover, in the list and in the grid of 2
    cover = first + O['LIST_ART_Y']
    above, below = O['AL_HEAD_PILL_Y'] - O['AL_NAME_Y'] - O['PH_NAME_H'], cover - (pill + O['SG_PILL_H'] // 2)
    expect(abs(above - below) <= 2, f'the pills have the same room above and below ({above}, {below})')
    covered = lambda p, y: p.px(36, y + 2) == 0xffffffff != p.px(36, y - 2)   # (a picture begins with its white band)
    expect(covered(m, cover), 'the first row starts under that room')
    g = LVR(files={VIEW: b'1\n'}); g.artist()
    expect(covered(g, cover), 'and so does the grid')
    n = LVR(photo=()); n.artist()
    up = O['AL_PHOTO_Y'] + O['AL_PHOTO_D']
    expect((n.px(10, 10) & 0xffffff) == 0, f'without a photo the background stays black ({n.px(10, 10):08x})')
    expect(shows(n, 36, at(0) - up, 0), f'without a photo the head is the name and the pills ({up} px higher)')

    for y_row, want, why in ((6, b'3\n', 'Year'), (4, b'0\n', 'Title')):
        m.card(y_row)
        expect(m.fs[SORT_FILE] == want and shows(m, 36, at(0), 1 if why == 'Year' else 0), f'{why}: the card\'s sort row ({m.fs[SORT_FILE]})')
    m.card(2)
    expect(m.fs[VIEW] == b'1\n', 'Grid')
    m.card(3)
    before = dict(m.fs); m.card(1)
    wrote = [p for p, v in m.fs.items() if before.get(p) != v and 'pin' in p]
    expect(wrote and b'A00' in m.fs[wrote[0]], f'Pin Artist ({wrote})')
    calls = m.card(0)
    expect([c for c in calls if c[0] == 'window_open'], f'Find Artist Photo opens its page ({[c[:2] for c in calls if c[0] == "window_open"]})')
    # Pushing an LVGL page from the "..." card snap-closes the menu first so the parked snapshot has no menu/scrim flash
    mp = LVR(); mp.artist(); clean = mp.frame()
    mp.over()
    mp.tap_at(237, 25); mp.settle()
    expect(mp.frame() != clean, 'opening "..." card changes the frame')
    mp.tap_at(200, 56 + 22)
    u_ptr = mp.call(PSYMS['lvh_under_pixels'], count=10000)
    expect(u_ptr != 0, 'opening Find Artist Photo parks the artist page under it')
    # Sample parked bitmap pixels at card area (x=220, y=100) and top background (x=10, y=10): must match clean frame, not menu/scrim
    u_px = bytes(mp.u.mem_read(u_ptr, W * H * 4))
    expect(u_px[(100 * W + 220) * 4:(100 * W + 220) * 4 + 3] == clean[(100 * W + 220) * 4:(100 * W + 220) * 4 + 3]
           and u_px[(10 * W + 10) * 4:(10 * W + 10) * 4 + 3] == clean[(10 * W + 10) * 4:(10 * W + 10) * 4 + 3],
           'parked snapshot under Find Artist Photo has the "..." card and scrim dismissed cleanly')

    for x, how in ((80, 'Play'), (240, 'Shuffle')):
        m = LVR(); m.artist()
        seen = m.tap_at(x, pill)
        for _ in range(60): m.tick(); seen += m.calls
        names = [c[0] for c in seen]
        expect('start_player' in names and m.word(PSYMS['lvp'] + 4) == 1, f'{how}: the artist\'s songs, in LVGL Now Playing')
        expect(not any(n in ('loadAlbumList', 'loadAlbumdetailList', 'loadSongList') for n in names),
               f'{how}: reuses cached artist song list without redundant DB queries ({[n for n in names if "load" in n]})')

    m = LVR(); m.artist()
    calls = m.tap_at(150, at(1) - 10); m.settle(); m.tick(30)
    details = [c for c in calls if c[0] == 'loadAlbumdetailList']
    expect(details and details[-1][1] == O['CLASS_ARTIST_ALBUMS'] and m.call(PSYMS['lvd_shown'], count=1000) == 256, f'a tap opens the album page from the row ({details[-1:]})')
    # A row of the artist split (Settings > Library > Split Artists): the album from the row the page has, no list read again
    m = LVR(files={'/mnt/data/m1plus/library-artist-split': b'1\n'}); m.setword(m.rec('A00') + O['REC_CLASS'], 0x41535031)   # (AS_MARK, patch/artsplit.h)
    m.real_album = True
    opened = m.artist() == 0; m.redraw(); m.over()
    calls = m.tap_at(150, at(1) - 10)
    lists = [c[:2] for c in calls if c[0] in ('loadLocalClassList', 'loadAlbumList')]
    details = [c for c in calls if c[0] == 'loadAlbumdetailList']
    expect(opened and ('window_open', 'm1plus_lvgl') in calls and details and details[0][1] == O['CLASS_ALBUMS'] and not lists,
           f'a split name: the tap opens the library album without reading the songs or the albums ({lists}, {details})')
    m = LVR(); m.artist()
    calls = m.tap_at(150, at(2) - 10)
    expect([c for c in calls if c[0] == 'window_open' and c[1] == 'm1plus_lvgl'], 'All Songs opens the artist\'s songs')
    m = LVR(); m.artist()
    calls = m.tap_at(190, 25)
    expect(('window_open', 'm1plus_lvgl') in calls, 'Cover Flow')

    # Scrolled Artist page: progressive top blur updates status bar strip, keeps navbar tap-proof, and resets at top
    m = LVR()
    for k in range(2, 8):
        al = f'A00 Extra {k}'
        p = f'/mnt/mmc/A00/ex{k}/1.flac'
        m.artist_albums['A00'].append(m.record(album=al, artist='A00', path=p, rid=500 + k))
        m.present.add(p)
        c = art_file(album_key('A00', al)); m.present.add(c); m.files[c] = 4096
        m.images['file://' + c] = (ART, ART, art(k))
    m.artist()
    expect(m.call(PSYMS['lvl_bar_gen'], count=10000) == 0, 'at top progressive blur is off (gen == 0)')
    m.drag(380, 120, 8, hold=10); m.settle(); m.tick(10)
    gen = m.call(PSYMS['lvl_bar_gen'], count=10000)
    bp_sc = m.call(PSYMS['lvl_bar_px'], count=10000)
    expect(m.call(PSYMS['lvl_off'], count=10000) > 100 and gen > 0 and bp_sc != 0,
           f'scrolled artist page runs progressive top blur (off={m.call(PSYMS["lvl_off"], count=10000)}, gen={gen}, bp={bp_sc:#x})')
    # Tapping empty navbar area (y=25 < VIEW_Y) must not open an album cover obscured behind the navbar
    nav_calls = m.tap_at(115, 25)
    expect(not [c for c in nav_calls if c[0] == 'loadAlbumdetailList'] and m.call(PSYMS['lvd_shown'], count=1000) == 0,
           f'tapping behind-navbar area ignores obscured covers ({nav_calls[:4]})')
    # Scrolling back to top returns cleanly to static amb_bg_bar (gen == 0)
    m.call(PSYMS['lvl_changed'], a0=0, count=BIG); m.tick(4)
    expect(m.call(PSYMS['lvl_off'], count=10000) == 0 and m.call(PSYMS['lvl_bar_gen'], count=10000) == 0,
           f'back at top resets progressive blur (off={m.call(PSYMS["lvl_off"], count=10000)}, gen={m.call(PSYMS["lvl_bar_gen"], count=10000)})')

def artist_stack_tests(ctx):
    """An artist's albums over the library's Albums page: each keeps its own state."""
    expect = ctx.expect
    first = 50 + O['AL_HEAD_END']
    m = LVR(); m.fs[SORT_FILE] = b'0\n'
    assert m.open() == 0
    m.settle(); m.tick(60); m.drag(400, 100, 10, hold=8); m.settle(); m.tick(30)
    span = m.span()[:2]; frame = m.frame()
    m.over(); expect(m.artist() == 0, 'an artist over the parked Albums page'); m.top_main = m.OVER; m.tick(30); m.settle(); m.tick(30)
    expect(shows(m, 36, first + 45, 0), 'with its own list')
    m.leave(); m.tick(40); m.settle(); m.tick(30)
    expect(m.span()[:2] == span and span[0] > 0 and m.frame() == frame, f'Back: Albums as it was ({m.span()[:2]}, {span})')
    expect(m.artist('B02') == 0, 'and another artist opens then')

    for order in ((WIN, LVR.OVER), (LVR.OVER, WIN)):
        m = LVR(); assert m.open() == 0
        m.settle(); m.over(); m.artist(); m.arrive()
        for win in order: fn, cx = m.bound[(win, O['EVT_DESTROY'])]; m.call(fn, a0=cx, a1=0, count=BIG)
        left = [n for n in m.owned.values() if n != 16]   # (the cover worker's job set stays for its thread, which never runs here)
        expect(not left and not m.bitmaps, f'Home closes both and nothing is left ({left})')

# LVGL Songs (patch/lvsongs.c): the local song lists, in the AWTK page's place.
SONGS_SORT, RV_VIEW, APPEARANCE = '/mnt/data/m1plus/songs-sort-rev', '/mnt/data/m1plus/recently-added-view', '/mnt/data/m1plus/appearance-background'
SG_NAMES = ('Alpha', 'Bravo', 'Charlie', 'Delta', 'Echo', 'Foxtrot', 'Golf', 'Hotel', 'India', 'Juliet', 'Kilo', 'Lima')

class LVG(LVS, LVD):
    """A song list over the library: song i is SG_NAMES[i] on an album of its own, whose cover is colour(i). Every list class holds the same songs;
    playlist 7 too. The window has the two menus, and the AWTK Songs page's widgets for what that page is opened for."""
    def __init__(self, n=12, sort=1, files=(), names=SG_NAMES):
        self.put = []
        LVM.__init__(self, 0)
        SG = sibling('songs'); self.SG = SG
        self.setword(SG.SORT_FLAG, sort); self.setword(AP.SEL_VEC, self.alloc(8))
        self.real_album = self.stock_songlist = True
        recs = self.songs = []
        for i, t in enumerate(names[:n]):
            album, artist = f'Album {i}', f'Artist {i}'
            recs.append(SG.make_song(self, t, artist, album, rid=i + 1))
            self.present.add(f'/mnt/mmc/m/{i + 1}.flac')
            p = art_file(album_key(artist, album)); self.present.add(p); self.files[p] = 4096
            self.images['file://' + p] = (ART, ART, art(i))
        self.showlist = list(recs)
        for k in ('CLASS_ALL_SONGS', 'CLASS_FAV', 'CLASS_RECENTADD', 'CLASS_RECENT', 'CLASS_GENRE_SONGS'): self.class_lists[O[k]] = recs
        self.class_lists[O['CLASS_ALBUMS']] = [self.record(album=f'Album {i}', artist=f'Artist {i}', path=f'/mnt/mmc/m/{i + 1}.flac', rid=900 + i) for i in range(n)]
        self.playlist_songs = {7: recs[:4]}
        for k, rows in self.playlist_songs.items():
            for j, r in enumerate(rows): self.setword(r + O['REC_DISC'], k); self.setword(r + O['REC_ID'], 1000 + j)   # (a playlist row's own id)
        self.fs.update(dict(files))
        xx = os.path.join(WORK, 'rootfs/release/assets/default/raw/images/xx')
        for f in os.listdir(xx):
            if f.startswith(('ah_', 'pod_nav', 'rm_dots', 'sg_', 'nb_', 'pod_ic_vs')) and f.endswith('.png'):
                with Image.open(os.path.join(xx, f)) as im: self.images[f[:-4]] = (*im.size, im.convert('RGBA').tobytes())
        with_queue(self)
        for w in SG.WIDGETS: self.widget(w)
        sv = self.widgets['songs_scrollview'] = self.alloc(0x180); self.u.mem_write(sv, bytes(0x180))
        for off, v in ((8, 310), (0xc, H)): self.setword(sv + off, v)
        self.sv = sv

    def show(self, fn='songs_open', *args):
        a = dict(zip(('a0', 'a1', 'a2'), args))
        self.calls = []
        r = self.call(PSYMS[fn], count=900000000, **a)
        self.opening = list(self.calls)
        if r == 0: self.settle(); self.tick(60)
        return r

    def playlist(self, name='Road'):
        a = self.alloc(64); self.u.mem_write(a, name.encode() + b'\0')
        return self.show('songs_open_playlist', 7, a)

    def row(self, i, x=36, head=0):
        """The colour of row i's cover."""
        return self.px(x, 50 + (head or O['SG_TOP']) + ROW * i + 30)

    def tap_row(self, i, x=150, head=0):
        seen = self.tap_at(x, 50 + (head or O['SG_TOP']) + ROW * i + 30); self.settle(); self.tick(3); return seen

    def card(self, row):
        self.tap_at(O['NAV_VIEW_X'] + 23, 25); self.settle()
        seen = self.tap_at(200, card_y(self, row)); self.settle(); return seen

    def pill(self, i):
        seen = self.tap_at(O['SG_PILL_X1' if i else 'SG_PILL_X0'] + 40, 50 + O['SG_PILL_Y'] + 18); self.settle(); self.tick(3); return seen

    def opened_windows(self, seen): return [c[1] for c in seen if c[0] == 'window_open']
    def shown_rm(self): return 'Play Next' in menu(self)

    def rm(self, word):
        pick(self, word); self.tick(3); self.settle()

    def away(self):
        """Another window over the page, and gone again."""
        self.top_main = 0x20001000; self.tick(2); self.top_main = WIN; self.tick(3); self.settle()

def songs_page_tests(ctx):
    """LVGL Songs: it opens in the AWTK page's place, its rows, a tap and the pills."""
    expect = ctx.expect
    m = LVG()
    expect(m.show() == 0 and m.opened_windows(m.opening) == ['m1plus_lvgl'], f'songs_open opens the LVGL page alone ({m.opened_windows(m.opening)})')
    expect(('loadLocalClassList', O['CLASS_ALL_SONGS']) in m.opening, 'with the library\'s query')
    expect([m.row(i) for i in range(4)] == [colour(i) for i in range(4)], 'a row a song, each with its cover')
    m.tap_row(2); expect(m.played and m.played[1] == 2 and m.played[0][:3] == m.songs[:3], f'a tap plays the list from that row ({m.played and m.played[1]})')
    m = LVG(); m.show(); m.pill(0); expect(m.played and m.played[1] == 0, 'Play: from the first')
    for light, want, down in ((0, 0x3c3a3a, 0x525050), (1, 0xe2dcdc, 0xccc7c7)):   # (blue first)
        m = LVG(files={'/mnt/data/m1plus/appearance-background': b'2\n'} if light else ()); m.show()
        x0, x1, y = O['SG_PILL_X0'] + 20, O['SG_PILL_X1'] + 20, 50 + O['SG_PILL_Y'] + 6
        at = lambda: [m.px(x, y) & 0xffffff for x in (x0, x1)]
        rest = at(); m.point('down', x0, y + 12); m.tick(12)
        expect(rest == [want] * 2 and at() == [down, want], f'light {light}: Play and Shuffle are one grey, and a pressed one shows ({rest}, {at()})')
    m = LVG(); m.show(); m.pill(1)
    expect((any(c[0] == 'set_playmode' or c[0] == 'start_player' for c in m.calls) or m.played)
           and m.call(PSYMS['lvp_on'], count=100000) == 1
           and ('navigator_to_with_context', 'playing_page') not in [(c[0], c[1]) for c in m.calls if len(c) > 1],
           f'the library\'s Shuffle opens LVGL Now Playing, not stock playing_page ({m.calls[:8]})')
    m = LVG(); m.show(); m.calls = []; m.call(PSYMS['songs_open'], count=900000000)
    expect(m.opened_windows(m.calls) == ['m1plus_lvgl'], 'a second list opens over the first')
    for fn, args, cls in (('songs_open_list', (O['HOME_FAV'],), 'CLASS_FAV'), ('songs_open_list', (O['HOME_RECENT'],), 'CLASS_RECENT')):
        m = LVG(); expect(m.show(fn, *args) == 0 and ('loadLocalClassList', O[cls]) in m.opening and m.opened_windows(m.opening) == ['m1plus_lvgl'], f'{cls} is this page too')
    m = LVG(); name = m.alloc(16); m.u.mem_write(name, b'Jazz\0')
    expect(m.show('songs_open_genre', name, 0) == 0 and m.opened_windows(m.opening) == ['m1plus_lvgl'], 'and a genre\'s songs')
    m = LVG(n=0); expect(m.show() == 0, 'an empty library opens the page'); m.tap_at(150, 200); expect(not m.shown_rm(), 'with no rows')

def songs_card_tests(ctx):
    """The "..." card: Search (folded from navbar), Select, and the library's orders."""
    expect = ctx.expect
    m = LVG(); m.show(); m.card(2); flag = lambda: m.word(m.SG.SORT_FLAG)
    expect(flag() == 0, f'Title sets sort_flag 0 ({flag()})')
    m.card(3); expect(flag() == 1, 'File Name sets 1')
    m.card(3); expect(m.fs.get(SONGS_SORT) == b'a\n' and flag() == 1 and m.row(0) == colour(11), 'the ticked row turns the order round')
    m.card(3); expect(m.fs.get(SONGS_SORT) == b'0\n' and m.row(0) == colour(0), 'and back')
    m.card(5); expect(flag() == 3, 'Recently Added sets 3')
    m.card(5); expect(flag() == 4, 'ticked: Oldest First, 4')
    calls = m.card(0)
    expect(('window_open', 'm1plus_lvgl') in calls and m.call(PSYMS['se_eng_chip_now'], count=1000) == 3,
           'Search row in "..." opens unified LVGL Search with Songs pre-selected')

def songs_select_tests(ctx):
    """LVGL Songs: select mode, its Add and Delete."""
    expect = ctx.expect
    # All 27 sections must fit between Select All and the toolbar, including the touch targets.
    m = LVG(n=27, sort=0, names='1ABCDEFGHIJKLMNOPQRSTUVWXYZ'); m.show(); m.card(1)
    top = m.call(PSYMS['rail_top'], count=10000)
    x = O['SG_RAIL_CX'] - 5
    tap(m, x, H - O['SG_BAR_H'] - 8)
    end = m.call(PSYMS['lvl_off'], count=10000)
    tap(m, x, top + 1)
    start = m.call(PSYMS['lvl_off'], count=10000)
    expect(top >= 50 and end > start and selected(m) == (1, 'Select Items'),
           f'tapping Z then # jumps back without selecting songs ({top}, {end}, {start}, {selected(m)})')
    tap(m, x, 25)
    expect(selected(m)[1] == '27 Selected', 'Select All still owns the navbar above the rail')
    m = LVG(); m.show(); seen = m.card(1)
    expect(not m.opened_windows(seen) and selected(m) == (1, 'Select Items'), f'Select: marks on this page ({selected(m)})')
    at = lambda i: 50 + O['SG_TOP'] + ROW * i + 30
    m.swipe(80, 80 + O['SC_DRAG_PX'], 5, y=at(1)); m.tick(6)
    expect(selected(m)[1] == 'Select Items', 'a sideways drag at the threshold does not mark a song')
    m.point('down', 80, at(1)); m.tick(4); m.point('up', 230, at(1)); m.tick(6)
    expect(selected(m)[1] == 'Select Items', 'a distant release cancels even without intermediate moves')
    m.swipe(80, 80 + O['SC_DRAG_PX'] - 1, 5, y=at(1)); m.tick(6)
    expect(selected(m)[1] == '1 Selected' and not m.played, f'a small drift still marks without playing ({selected(m)})')
    tap(m, 150, at(1)); expect(selected(m)[1] == 'Select Items', 'and unmarks')
    tap(m, O['SG_SELALL_R'] - 30, 25); expect(selected(m)[1] == '12 Selected', f'Select All ({selected(m)})')
    tap(m, O['SG_SELALL_R'] - 30, 25); expect(selected(m)[1] == 'Select Items', 'Deselect All')
    # Pull down from top during multi-select must NOT trigger pull-to-search (lvlist.c) or open Search (lvsongs.c)
    m.watch[PSYMS['lvu_ask']] = 'lvu_ask'
    seen = []
    m.point('down', 160, 100); m.tick(); seen += m.calls
    for y_ in (140, 200, 260): m.point('move', 160, y_); m.tick(); seen += m.calls
    m.point('up', 160, 260)
    for _ in range(10): m.tick(); seen += m.calls
    m.settle()
    m.watch.pop(PSYMS['lvu_ask'], None)
    expect(selected(m)[0] == 1 and not any(c[0] in ('lvu_ask', 'window_open') for c in seen),
           f'pull-down during multi-select neither fires pull-search nor opens Search ({[c for c in seen if c[0] in ("lvu_ask", "window_open")]})')
    # Also verify lvsongs.c LSG_SEARCH guard independently while selecting (LVL_PICK=8, LSG_SEARCH=9)
    m.calls = []
    m.call(PSYMS['lsg_act'], a0=8, a1=9, count=BIG)
    expect('window_open' not in [c[0] for c in m.calls],
           f'lsg_act(LVL_PICK, LSG_SEARCH) refuses to open Search during multi-select ({[c[0] for c in m.calls]})')
    tap(m, 30, 25); expect(selected(m) == (0, None) and 'navigator_back' not in m.names(), 'the x leaves the mode, not the page')
    m.tap_row(0); expect(m.played, 'and a tap plays again')
    m = LVG(); m.show(); m.card(1); tap(m, 150, at(0)); tap(m, 150, at(2))
    m.pk_calls.clear(); tool(m, 0)
    expect(len(m.pk_calls) == 1 and m.pk_calls[0][:3] == (O['CLASS_ALL_SONGS'], 12, b'\x05\x00'), f'Add: the picker with the marked rows ({m.pk_calls})')
    m.u.mem_map(WIN, 0x1000); m.confirm_yes = True
    m.away(); m.card(1); tap(m, 150, at(0)); tap(m, 150, at(2))
    calls = tool(m, 1)
    bd = [c for c in calls if c[0] == 'batch_delete_file']
    expect(bd and bd[0][1] == O['CLASS_ALL_SONGS'] and bd[0][4:] == (0, 0, [0, 2]), f'Delete: asked, then batch_delete_file with those rows ({bd})')
    expect(selected(m) == (0, None), 'and the mode ends')
    # Regression S2: exiting Select Mode via Delete snaps lst.slide back to 0 (rows must not stay indented right)
    m.settle()
    row0_y = at(0)
    lit_left = sum(1 for x in range(16, 48) if (m.px(x, row0_y) & 0xffffff) != 0)
    expect(lit_left > 10, f'row 0 thumbnail returns to un-indented left edge after Select Delete (lit_left={lit_left})')
    # Reproducer: swapping two tracks from the same album (or same CUE file with different offsets) during a refresh
    # must change the refresh signature and reset selection so Delete can never target the wrong file.
    m = LVG()
    same_a = m.record(title='Track 1', artist='Shared Artist', album='Shared Album', rid=1, path='/mnt/mmc/m/1.flac', name='1.flac')
    same_b = m.record(title='Track 2', artist='Shared Artist', album='Shared Album', rid=2, path='/mnt/mmc/m/2.flac', name='2.flac')
    cue_a = m.record(title='Cue 1', artist='Shared Artist', album='Shared Album', rid=3, path='/mnt/mmc/m/sheet.flac', name='sheet.flac')
    m.setword(cue_a + O['REC_CUE_START'], 0); m.setword(cue_a + O['REC_CUE_END'], 120)
    cue_b = m.record(title='Cue 2', artist='Shared Artist', album='Shared Album', rid=4, path='/mnt/mmc/m/sheet.flac', name='sheet.flac')
    m.setword(cue_b + O['REC_CUE_START'], 120); m.setword(cue_b + O['REC_CUE_END'], 240)
    m.class_lists[O['CLASS_RECENT']] = [same_a, same_b, cue_a, cue_b]
    m.show('songs_open_list', O['HOME_RECENT'])
    m.u.mem_map(WIN, 0x1000); m.confirm_yes = True
    m.card(0); tap(m, 150, at(0))
    expect(selected(m)[1] == '1 Selected', f'Recently Played: selected 1.flac ({selected(m)})')
    m.class_lists[O['CLASS_RECENT']] = [same_b, same_a, cue_a, cue_b]
    m.away()
    expect(selected(m)[1] == 'Select Items', f'swapping same-album tracks resets selection ({selected(m)})')
    calls = tool(m, 1)
    expect(not [c for c in calls if c[0] == 'batch_delete_file'], f'Delete after same-album swap deletes nothing ({calls})')
    tap(m, 150, at(2))
    expect(selected(m)[1] == '1 Selected', f'selected CUE track 1 ({selected(m)})')
    m.class_lists[O['CLASS_RECENT']] = [same_b, same_a, cue_b, cue_a]
    m.away()
    expect(selected(m)[1] == 'Select Items', f'swapping CUE tracks with same path resets selection ({selected(m)})')

def songs_delete_files_tests(ctx):
    """Songs Delete (patch/songops.c so_delete): No, CONFIRM_YES (0xa, library only), CONFIRM_DELETE_FILE (0x14, files too), stale selection."""
    expect = ctx.expect
    at = lambda i: 50 + O['SG_TOP'] + ROW * i + 30
    m = LVG(); m.show()
    m.u.mem_map(WIN, 0x1000)
    m.card(1)
    tap(m, 150, at(1)); tap(m, 150, at(3))
    expect(selected(m) == (1, '2 Selected'), f'two songs marked ({selected(m)})')
    # No (0): confirm shown with CONFIRM_KIND_DELETE, nothing deleted, selection stays
    m.confirm_answer = 0
    calls = tool(m, 1)
    expect(('confirm', 'msg_delsong', O['CONFIRM_KIND_DELETE']) in calls
           and not any(c[0] in ('batch_delete_file', 'select_recordinit') for c in calls)
           and selected(m) == (1, '2 Selected'),
           f'No deletes nothing and keeps select mode ({[c[0] for c in calls]})')
    # CONFIRM_YES / CONFIRM_DELETE_LIBRARY (0xa): library only (delete-file flag 0)
    expect(O['CONFIRM_DELETE_LIBRARY'] == O['CONFIRM_YES'] == 0xa, 'CONFIRM_DELETE_LIBRARY == CONFIRM_YES == 0xa')
    m.confirm_answer = O['CONFIRM_DELETE_LIBRARY']
    list_h = m.word(AP.SHOWLIST)
    calls = tool(m, 1)
    bd = [c for c in calls if c[0] == 'batch_delete_file']
    expect(('select_recordinit', 12) in calls
           and [c[1] for c in calls if c[0] == 'set_selectindex'] == [1, 3]
           and bd and bd[0][1:6] == (O['CLASS_ALL_SONGS'], list_h, m.word(AP.SEL_VEC), 0, 0) and bd[0][6] == [1, 3],
           f'CONFIRM_YES (0xa) calls batch_delete_file with file flag 0 ({bd})')
    expect(calls.index(bd[0]) < next(i for i, c in enumerate(calls) if c[0] == 'toast' and c[1] == 'msg_delsongsuccess')
           and ('loadLocalClassList', O['CLASS_ALL_SONGS']) in calls and selected(m) == (0, None),
           'library-only delete toasts success, reloads list, and ends select mode')
    # CONFIRM_DELETE_FILE (0x14): also delete files (delete-file flag 1)
    expect(O['CONFIRM_DELETE_FILE'] == 0x14, 'CONFIRM_DELETE_FILE == 0x14')
    m.card(1)
    tap(m, 150, at(0)); tap(m, 150, at(2))
    m.confirm_answer = O['CONFIRM_DELETE_FILE']
    list_h = m.word(AP.SHOWLIST)
    calls = tool(m, 1)
    bd = [c for c in calls if c[0] == 'batch_delete_file']
    expect(bd and bd[0][1:6] == (O['CLASS_ALL_SONGS'], list_h, m.word(AP.SEL_VEC), 0, 1) and bd[0][6] == [0, 2]
           and any(c[0] == 'toast' and c[1] == 'msg_delsongsuccess' for c in calls) and selected(m) == (0, None),
           f'CONFIRM_DELETE_FILE (0x14) passes file-delete flag 1 ({bd})')
    # Stale selection: stock list replaced WHILE confirm dialog is open (lsg_valid() == 0 after so_ask) deletes nothing and reloads
    m.card(1)
    tap(m, 150, at(1)); tap(m, 150, at(4))
    m.confirm_answer = O['CONFIRM_DELETE_FILE']
    m.on_confirm = lambda m_: m_.setword(AP.SHOWLIST, m_.new_deque(m_.songs[:3]))
    m.calls = []
    m.call(PSYMS['lsg_act'], a0=14, a1=1, count=BIG)
    m.on_confirm = None
    calls = list(m.calls)
    m.settle()
    expect(('confirm', 'msg_delsong', O['CONFIRM_KIND_DELETE']) in calls
           and not any(c[0] == 'batch_delete_file' for c in calls)
           and not any(c[0] == 'toast' and c[1] == 'msg_delsongsuccess' for c in calls)
           and ('loadLocalClassList', O['CLASS_ALL_SONGS']) in calls and selected(m) == (0, None),
           f'stock list replaced during confirm dialog: deletes nothing, exits select mode, reloads ({[c[0] for c in calls]})')
    # Stale selection: track list changed before Delete tap resets selection and deletes nothing
    m.card(1)
    tap(m, 150, at(0))
    expect(selected(m) == (1, '1 Selected'), f're-entered select and marked row 0 ({selected(m)})')
    m.class_lists[O['CLASS_ALL_SONGS']] = m.songs[1:]
    m.setword(AP.SHOWLIST, m.new_deque(m.songs[1:]))
    calls = tool(m, 1)
    expect(not any(c[0] == 'batch_delete_file' for c in calls) and selected(m) == (1, 'Select Items'),
           f'track list changed before Delete tap: resets selection and deletes nothing ({selected(m)})')
    m.confirm_answer = None
    m.destroy()

def songs_sheet_tests(ctx):
    """A row's "..." and long press: rowmenu's track sheet over the list."""
    expect = ctx.expect
    m = LVG(); m.show(); m.tap_row(1, x=290)
    expect(m.shown_rm() and not m.played, 'the "..." opens the sheet and plays nothing')
    m.up_calls.clear(); m.rm('Play Next'); expect(len(m.up_calls) == 1 and m.up_calls[0][0] == [m.songs[1]], f'Play Next queues that song ({m.up_calls})')
    m.tap_row(3, x=290); m.rm('Favorite'); expect([c for c in m.calls if c[0] == 'addMyFav'] or m.fav_rows, 'Favorite adds it')
    m.pk_calls.clear(); m.tap_row(2, x=290); m.rm('Add to Playlist'); expect(len(m.pk_calls) == 1 and m.pk_calls[0][2] == b'\x04\x00', f'Add to Playlist opens the picker with one song ({m.pk_calls})')
    m.away(); expect(m.row(2) == colour(2), 'and the list is read again after it')
    # Go to Album reads stock's list of albums: one that finds nothing leaves the page on its own songs
    for word in ('Go to Album', 'Go to Artist'):
        m = LVG(); m.show(); m.setword(m.songs[1] + O['REC_ALBUM'], m.cstr('No Such Album')); m.setword(m.songs[1] + O['REC_ARTIST'], m.cstr('Nobody'))
        m.class_lists[O['CLASS_ALBUMS']] = [m.record(title='Other', album='Other', artist='Other', rid=900)]
        m.tap_row(1, x=290); calls = pick(m, word); m.tick(3); m.settle()
        expect([c[1] for c in calls if c[0] == 'toast'] == ['Not found'] and not [c for c in calls if c[0] == 'window_open'], f'{word}: nothing of that name ({[c[:2] for c in calls if c[0] in ("toast", "window_open")]})')
        want = list(m.songs); m.tap_row(2); m.settle(); m.tick(3)
        expect(m.played and m.played[0][m.played[1]] == want[2] and len(m.played[0]) == len(want), f'{word}, not found: a tap still plays the song tapped ({m.played and (m.played[1], len(m.played[0]))})')
    m = LVG(); m.show(); y = 50 + O['SG_TOP'] + 30; m.point('down', 150, y); m.tick(50); m.point('up', 150, y); m.tick(3)
    expect(m.shown_rm() and not m.played, 'a long press opens it too')

def songs_playlist_tests(ctx):
    """A playlist: the head, its card, Remove from Playlist, the empty one."""
    expect = ctx.expect
    head = O['PH_TOP']
    # Local playlist mosaic and ambient background tint are ready synchronously on frame 0 (no black->color flash)
    m0 = LVG()
    expect(m0.call(PSYMS['songs_open_playlist'], a0=7, a1=m0.cstr('Road'), count=BIG) == 0, 'playlist opens cleanly')
    m0.tick(1)
    expect(m0.px(100, 50 + O['PH_COVER_Y'] + 60) == colour(0) and (m0.px(10, 10) & 0xffffff) != 0,
           f'playlist mosaic and tinted background are ready on frame 0 ({m0.px(10, 10):08x})')
    m = LVG(); expect(m.playlist() == 0 and m.opened_windows(m.opening) == ['m1plus_lvgl'], 'songs_open_playlist opens the page')
    mosaic = [m.px(x, 50 + O['PH_COVER_Y'] + y) for x, y in ((100, 60), (220, 60), (100, 140), (220, 140))]
    expect(mosaic == [colour(i) for i in range(4)], f'the mosaic of its first four albums heads it ({[hex(c) for c in mosaic]})')
    expect(m.row(0, head=head) == colour(0), 'its songs under the pills')
    m.tap_row(1, head=head); expect(m.played and m.played[1] == 1 and len(m.played[0]) == 4, 'a tap plays the playlist from that row')
    m = LVG(); m.playlist(); m.tap_at(O['AH_PLAY_X'] + 30, 50 + O['PH_PILL_Y'] + 18); m.settle(); m.tick(3); expect(m.played and m.played[1] == 0, 'Play')
    m = LVG(); m.playlist(); m.tap_at(O['AH_SHUF_X'] + 20, 50 + O['PH_PILL_Y'] + 18); m.settle(); m.tick(3); expect(m.played, 'Shuffle')
    m = LVG(); m.playlist(); m.tap_row(1, x=290, head=head)
    rm_calls = []
    m.u.hook_add(UC_HOOK_CODE, lambda u, a, s, _: rm_calls.append(u.reg_read(UC_MIPS_REG_A0)),
                 begin=PSYMS['lvl_removing'], end=PSYMS['lvl_removing'])
    sheet_page(m)
    expect(menu(m)[-1] == 'Remove from Playlist', f'last on the second page ({menu(m)})')
    pick(m, 'Remove from Playlist'); m.tick(1)
    p1 = m.row(1, head=head)
    expect(rm_calls == [1] and ((p1 >> 8) & 0xff) > (p1 & 0xff) and ((p1 >> 8) & 0xff) > ((p1 >> 16) & 0xff),
           f'Remove from Playlist runs lvl_removing(1) ghost animation (calls={rm_calls}, row1={p1:#x})')
    m.settle()
    expect(len(m.playlist_songs[7]) == 3 and m.row(1, head=head) == colour(2), f'Remove from Playlist takes that row out ({len(m.playlist_songs[7])})')
    # Regression T18: lsg_remove receives a copied record (distinct pointer, same REC_ID/path/cue) on hardware;
    # row-delete animation must still trigger when rec != deque_at(lsg.list, i)
    m_cp = LVG(); m_cp.playlist()
    rm_cp = []
    m_cp.u.hook_add(UC_HOOK_CODE, lambda u, a, s, _: rm_cp.append(u.reg_read(UC_MIPS_REG_A0)),
                    begin=PSYMS['lvl_removing'], end=PSYMS['lvl_removing'])
    orig_r = m_cp.playlist_songs[7][1]
    copy_r = m_cp.alloc(O['REC_SIZE'])
    m_cp.u.mem_write(copy_r, bytes(m_cp.u.mem_read(orig_r, O['REC_SIZE'])))
    m_cp.call(PSYMS['lsg_remove'], a0=copy_r, count=BIG)
    m_cp.tick(1)
    p_cp = m_cp.row(1, head=head)
    expect(copy_r != orig_r and rm_cp == [1]
           and ((p_cp >> 8) & 0xff) > (p_cp & 0xff) and ((p_cp >> 8) & 0xff) > ((p_cp >> 16) & 0xff),
           f'lsg_remove with copied record triggers lvl_removing(1) ghost animation (calls={rm_cp}, row1={p_cp:#x})')
    m_cp.settle()
    expect(len(m_cp.playlist_songs[7]) == 3 and m_cp.row(1, head=head) == colour(2),
           'lsg_remove with copied record settles to next song')
    m_cp.add_playlist_ret = 0
    writes = [c for c in m_cp.tap_at(260, 28) if c[0] == 'addPlayList']
    expect(len(writes) == 2 and writes[0][1] != writes[1][1] and m_cp.read_cstr(PSYMS['lvh_tst']) == 'Undo failed',
           'Undo reports a playlist write failure after retrying with a fresh ID')
    # Tap Undo inside floating toast -> restores removed song to playlist via addPlayList
    m.pl_rows.clear()
    m.tap_at(260, 28); m.settle(); m.tick(5)
    expect(len(m.pl_rows) == 1 and m.pl_rows[0][1] == 7 and m.pl_rows[0][2] == '/mnt/mmc/m/2.flac',
           f'Undo toast restores song removed from playlist ({m.pl_rows})')
    m = LVG(); m.playlist(); seen = m.card(0)
    expect(not m.opened_windows(seen) and selected(m) == (2, 'Select Items') and model(m, 53), f'Edit: marks, grips and the badge on this page ({selected(m)})')
    m = LVG(); m.present.add('/tmp/mmc_add'); m.card_mounted = True; m.playlist()
    m.tap_at(O['NAV_VIEW_X'] + 23, 25); m.settle()
    expect(menu(m) == ['Edit', 'Clean Up', 'Sort', 'Pin Playlist', 'Add to Playlist', 'Play Next', 'Play After'],
           f'playlist "..." card aligns with album page ({menu(m)})')
    pick(m, 'Pin Playlist'); m.settle(); pins = m.fs.get('/mnt/mmc/.m1plus/home-pins', b'')
    expect(b'Road' in pins, f'Pin Playlist pins it ({pins[:80]})')
    m.tap_at(O['NAV_VIEW_X'] + 23, 25); m.settle()
    expect('Unpin Playlist' in menu(m), f'pinned playlist shows Unpin Playlist ({menu(m)})')
    m.up_calls.clear(); pick(m, 'Play Next'); m.settle()
    expect(len(m.up_calls) == 1 and m.up_calls[0] == (m.playlist_songs[7], 0),
           f'Play Next queues every playlist song next ({m.up_calls})')
    m.tap_at(O['NAV_VIEW_X'] + 23, 25); m.settle()
    m.up_calls.clear(); pick(m, 'Play After'); m.settle()
    expect(len(m.up_calls) == 1 and m.up_calls[0] == (m.playlist_songs[7], 1),
           f'Play After queues every playlist song after ({m.up_calls})')
    m.tap_at(O['NAV_VIEW_X'] + 23, 25); m.settle()
    m.pk_calls.clear(); pick(m, 'Add to Playlist'); m.settle()
    expect(len(m.pk_calls) == 1 and m.pk_calls[0][:3] == (O['CLASS_PLAYLIST_SONGS'], 4, b'\x0f'),
           f'Add to Playlist opens the picker with every playlist song ({m.pk_calls})')
    m.away(); expect(m.row(0, head=head) == colour(0), 'returning from picker keeps the playlist')
    m = LVG(); m.playlist_songs[7] = []; expect(m.playlist() == 0, 'an empty playlist opens')
    m.tap_at(O['NAV_VIEW_X'] + 23, 25); m.settle()
    expect(menu(m) == ['Edit', 'Clean Up', 'Pin Playlist'],
           f'an empty playlist omits Add to Playlist, Play Next and Play After ({menu(m)})')
    m.tap_at(40, 200); m.settle()
    # Regression T12: empty playlist returning to front after songs were added elsewhere reloads instead of staying on Add Songs
    m.playlist_songs[7] = [m.songs[0]]
    m.away()
    expect(m.row(0, head=head) == colour(0), f'empty playlist reloads added songs on return to front ({m.row(0, head=head):#x})')
    m = LVG(); m.playlist_songs[7] = []; expect(m.playlist() == 0, 'an empty playlist opens for Add Songs tap')
    seen = m.tap_row(0, head=O['PH_TOP'] - O['PH_EDIT_UP'])
    expect(not m.opened_windows(seen) and selected(m) == (0, 'Add to Road'), f'its Add Songs row shows the library here ({selected(m)})')
    m = LVG(); m.playlist('A very long playlist name that takes two lines'); expect(m.row(0, head=head + O['AH_TITLE_LH']) == colour(0), 'a long name takes two lines, the rows lower')

def songs_edit_tests(ctx):
    """A playlist's Edit mode: remove, reorder, Add Songs, the name and the cover."""
    expect = ctx.expect
    head = O['PH_TOP'] - O['PH_EDIT_UP']
    at = lambda i: 50 + head + ROW * i + 30
    def edit():
        m = LVG(); m.playlist(); m.card(0); return m
    m = edit(); tap(m, 150, at(1)); expect(selected(m)[1] == '1 Selected', f'a tap marks ({selected(m)})')
    m.u.mem_map(WIN, 0x1000); m.confirm_yes = True
    tool(m, 0)
    expect([r for r in m.playlist_songs[7]] == [m.songs[i] for i in (0, 2, 3)], f'Remove from Playlist takes the marked row ({len(m.playlist_songs[7])})')
    expect(selected(m) == (2, 'Select Items'), 'Edit stays')
    m = edit(); m.calls = []
    m.point('down', O['SG_HANDLE_CX'], at(0)); m.tick(3); seen = []
    for i in range(1, 9): m.point('move', O['SG_HANDLE_CX'], at(0) + 2 * ROW * i // 8); m.tick(2); seen += m.calls
    m.point('up', O['SG_HANDLE_CX'], at(0) + 2 * ROW)
    for _ in range(30): m.tick(); seen += m.calls
    sql = [a for c in seen for a in c[1:] if isinstance(a, str) and a.startswith('SAVEPOINT so_reorder;')]
    ids = [f'where id=-{1000 + j};' for j in range(3)]
    expect(len(sql) == 1 and all(w in sql[0] for w in ids), f'a grip dragged two rows down: the stock rows renumbered ({[c[0] for c in seen][:20]})')
    m = edit(); tool(m, 1); expect(selected(m) == (0, 'Add to Road'), 'the bar\'s +: Add Songs')
    y = 50 + ROW * 5 + 30
    m.swipe(80, 230, 8, y=y, release=False); m.point('up', 230, y)
    seen = []
    for _ in range(8): m.tick(); seen += m.calls
    expect(not any(c[0] == 'batch_add_file' for c in seen), 'a horizontal drag cannot add a song to the playlist')
    calls = [c[:2] for c in tap(m, 150, 50 + ROW * 5 + 30)]
    expect(('set_selectindex', 5) in calls and ('batch_add_file', O['CLASS_ALL_SONGS']) in calls, f'a tap adds that song at once ({calls[:12]})')
    tap(m, 30, 25); expect(selected(m) == (2, 'Select Items'), 'x: back to Edit')
    # Add Songs follows saved Z-A sort (SONGS_SORT = 'a\n')
    m = LVG(sort=1, files={SONGS_SORT: b'a\n'}); m.playlist(); m.card(0); tool(m, 1); m.tick(60)
    expect(m.row(0, head=1) == colour(11), f'Add Songs follows saved Z-A sort ({m.row(0, head=1):#x} vs {colour(11):#x})')
    tap(m, 30, 25); expect(selected(m) == (2, 'Select Items'), 'leaving Z-A Add Songs returns to Edit')
    m = edit(); seen = tap(m, 160, 50 + O['PH_NAME_Y'] + 8)
    expect('m1plus_lvgl' in m.opened_windows(seen), f'the name: the LVGL keyboard ({m.opened_windows(seen)})')
    m = edit(); seen = tap(m, 160, 50 + O['PH_COVER_Y'] + 80)
    expect(m.opened_windows(seen), f'the picture: the Cover page ({m.opened_windows(seen)})')
    m = edit(); tap(m, 30, 25); expect(selected(m) == (0, None) and not model(m, 53), 'the check leaves Edit')
    # Empty playlist in Edit mode keeps the Add Songs row (no selection checkbox; tap opens Add Songs)
    m = LVG(); m.playlist_songs[7] = []; m.playlist(); m.card(0)
    expect(model(m, 0) == 1 and m.call(PSYMS['lsg_mark'], a0=0, count=10000) == 0xffffffff,
           f'an empty playlist in Edit shows Add Songs without a mark ({model(m, 0)}, {m.call(PSYMS["lsg_mark"], a0=0, count=10000):#x})')
    seen = tap(m, 150, at(0))
    expect(not m.opened_windows(seen) and selected(m) == (0, 'Add to Road'),
           f'tapping Add Songs in empty playlist Edit opens Add Songs ({selected(m)})')
    m = LVG(); m.playlist_songs[7] = []; m.playlist(); m.card(0)
    seen = tap(m, 160, 50 + O['PH_NAME_Y'] + 8)
    expect('m1plus_lvgl' in m.opened_windows(seen), f'an empty playlist in Edit still opens rename ({m.opened_windows(seen)})')
    m = LVG(); m.playlist_songs[7] = []; m.playlist(); m.card(0)
    seen = tap(m, 160, 50 + O['PH_COVER_Y'] + 80)
    expect(m.opened_windows(seen), f'an empty playlist in Edit still opens Cover ({m.opened_windows(seen)})')
    # Removing the last song in Edit shows the Add Songs row immediately
    m = LVG(); m.playlist_songs[7] = m.songs[:1]; m.playlist(); m.card(0)
    tap(m, 150, at(0)); m.u.mem_map(WIN, 0x1000); m.confirm_yes = True; tool(m, 0)
    expect(model(m, 0) == 1 and selected(m) == (1, 'Select Items'),
           f'removing last song in Edit shows Add Songs row ({model(m, 0)}, {selected(m)})')
    # Regression (P2): duration measurement finishing mid-drag must not cancel drag-to-reorder
    m = LVG()
    for j in range(4):
        p = f'/mnt/mmc/m/{j + 1}.flac'
        m.files[p] = 10_000_000 + 1000 * j; m.durations[p] = 200 + 100 * j
    m.playlist(); m.card(0)
    for _ in range(30):
        m.tick()
        if build_state(m)['mode'] == 2 and build_state(m)['running'] == 1: break
    expect(build_state(m)['mode'] == 2 and build_state(m)['running'] == 1, 'CC_DURATIONS running in Edit mode')
    m.calls = []
    m.point('down', O['SG_HANDLE_CX'], at(0)); m.tick(3); seen = []
    for i in range(1, 5): m.point('move', O['SG_HANDLE_CX'], at(0) + 2 * ROW * i // 8); m.tick(2); seen += m.calls
    # Complete CC_DURATIONS while finger is still dragging row 0
    m.call(PSYMS['cc_worker'], count=40000000)
    for _ in range(4): m.tick(); seen += m.calls
    for i in range(5, 9): m.point('move', O['SG_HANDLE_CX'], at(0) + 2 * ROW * i // 8); m.tick(2); seen += m.calls
    m.point('up', O['SG_HANDLE_CX'], at(0) + 2 * ROW)
    for _ in range(30): m.tick(); seen += m.calls
    sql = [a for c in seen for a in c[1:] if isinstance(a, str) and a.startswith('SAVEPOINT so_reorder;')]
    expect(len(sql) == 1, f'duration completion mid-drag does not abort reorder (writes={len(sql)})')
    foot_p = model(m, 21)
    expect(foot_p and m.read_cstr(foot_p) == '4 tracks, 23 minutes',
           f'deferred footer duration still appears after drag ends ({m.read_cstr(foot_p) if foot_p else None!r})')
    m.destroy()


def songs_playlist_search_tests(ctx):
    """In-playlist pull-down search: pull gesture, live filtering (title/artist/album/Pinyin), play, remove, suspend/wake, Light mode, over parked Search."""
    expect = ctx.expect
    def pull_down(m):
        m.calls = []
        m.point('down', 160, 120); m.tick(2)
        for y_ in (170, 220, 280, 340):
            m.point('move', 160, y_); m.tick(2)
        m.point('up', 160, 340)
        m.settle(); m.tick(10)

    def has_kb(m): return model(m, 66) != 0
    def empty_text(m): p = model(m, 20); return m.read_cstr(p) if p else ''
    def titles(m):
        out, buf = [], m.alloc(44)
        for i in range(model(m, 0)):
            m.u.mem_write(buf, bytes(44))
            m.call(model(m, 18), a0=i, a1=buf, count=BIG)
            t = m.word(buf)
            out.append(m.read_cstr(t).encode('latin-1').decode('utf-8') if t else '')
        return out

    def type_query(m, text):
        m.call(PSYMS['lvkb_set_text'], a0=m.cstr(text), count=BIG)
        m.call(PSYMS['lsg_act'], a0=160, a1=0, count=BIG)  # LVK_CHANGE
        m.settle(); m.tick(10)

    # 1. Pull down on a local playlist enters in-playlist search with keyboard; empty query shows all songs
    for light in (0, 1):
        m = LVG(files={'/mnt/data/m1plus/appearance-background': b'2\n'} if light else ())
        m.playlist()
        pull_down(m)
        expect(has_kb(m) and m.call(PSYMS['lvkb_shown'], count=1000) == 1
               and not m.opened_windows(m.calls) and model(m, 0) == 4,
               f'light {light}: pull-down opens in-playlist search without new window (kb={has_kb(m)}, n={model(m, 0)})')
        # Filter by title, artist, album, and no-match
        type_query(m, 'Charlie')
        expect(titles(m) == ['Charlie'], f'light {light}: filter by title ({titles(m)})')
        type_query(m, 'Artist 3')
        expect(titles(m) == ['Delta'], f'light {light}: filter by artist ({titles(m)})')
        type_query(m, 'Album 1')
        expect(titles(m) == ['Bravo'], f'light {light}: filter by album ({titles(m)})')
        type_query(m, 'zzzzzz')
        expect(model(m, 0) == 0 and empty_text(m) == 'No results', f'light {light}: no match ({model(m, 0)}, {empty_text(m)!r})')
        type_query(m, '')
        expect(model(m, 0) == 4, f'light {light}: clearing query restores all playlist songs ({model(m, 0)})')
        # Tap filtered song plays the full playlist starting from that song's real index
        type_query(m, 'Delta')
        m.call(PSYMS['lsg_act'], a0=161, a1=0, count=BIG)  # LVK_GO hides keyboard
        m.settle()
        expect(m.call(PSYMS['lvkb_shown'], count=1000) == 0, f'light {light}: Search key hides keyboard')
        m.played = None
        m.call(PSYMS['lsg_act'], a0=4, a1=0, count=BIG)  # LVL_OPEN row 0 ("Delta" = raw index 3)
        m.settle(); m.tick(3)
        expect(m.played and m.played[1] == 3 and len(m.played[0]) == 4,
               f'light {light}: tapping filtered song plays full playlist from raw index 3 ({m.played and (m.played[1], len(m.played[0]))})')
        m.call(PSYMS['lvn_close'], count=BIG); m.settle(); m.tick(10)
        # Back exits find mode back to playlist header
        tap(m, 25, 25); m.tick(30)
        expect(not has_kb(m) and model(m, 0) == 4 and m.row(0, head=O['PH_TOP']) == colour(0),
               f'light {light}: Back leaves in-playlist search back to playlist cover view (kb={has_kb(m)})')
        m.destroy()

    # 2. Pinyin initials + concurrent use while global Search (se_eng_open) is active underneath
    m = LVG()
    srch = sibling('search')
    srch.install_pinyin(m, srch.PINYIN)
    cn_a = m.SG.make_song(m, '晴天', '周杰伦', '叶惠美', rid=50)
    cn_b = m.SG.make_song(m, '七里香', '林俊杰', '第二天堂', rid=51)
    for j, r in enumerate((cn_a, cn_b)):
        m.setword(r + O['REC_DISC'], 7); m.setword(r + O['REC_ID'], 2000 + j)
    m.playlist_songs[7] = [cn_a, cn_b]
    expect(m.call(PSYMS['se_eng_open'], a0=0, a1=0, count=BIG) == 0, 'global Search engine open underneath')
    m.playlist()
    snaps_before = sum(1 for _, bw, bh in m.bitmaps.values() if bw == 320 and bh == 450)
    pull_down(m)
    expect(has_kb(m), 'pull-down in-playlist search still opens over parked global Search')
    type_query(m, 'zjl')
    expect(titles(m) == ['晴天'], f'Pinyin initials match artist inside playlist ({titles(m)})')
    type_query(m, 'qlx')
    expect(titles(m) == ['七里香'], f'Pinyin initials match title inside playlist ({titles(m)})')
    # Remove filtered song via "..." sheet removes the real row and updates results
    m.call(PSYMS['lsg_act'], a0=6, a1=0, count=BIG)  # LVL_DOTS on display row 0 ("七里香")
    m.settle()
    sheet_page(m); pick(m, 'Remove from Playlist'); m.settle(); m.tick(10)
    expect(len(m.playlist_songs[7]) == 1 and m.playlist_songs[7][0] == cn_a and model(m, 0) == 0,
           f'Remove from Playlist in find mode removes the filtered track ({len(m.playlist_songs[7])}, n={model(m, 0)})')
    # Removing the last song exits find mode back to Add Songs and pops the pushed snapshot bitmap
    type_query(m, '')
    expect(titles(m) == ['晴天'], f'clearing shows remaining song ({titles(m)})')
    m.call(PSYMS['lsg_act'], a0=6, a1=0, count=BIG); m.settle()
    sheet_page(m); pick(m, 'Remove from Playlist'); m.settle(); m.tick(10)
    snaps_after = sum(1 for _, bw, bh in m.bitmaps.values() if bw == 320 and bh == 450)
    expect(not has_kb(m) and len(m.playlist_songs[7]) == 0 and snaps_after == snaps_before,
           f'removing last song in find mode exits find mode and pops snapshot (kb={has_kb(m)}, snaps={snaps_before}->{snaps_after})')
    m.destroy()
    m.call(PSYMS['se_eng_close'], count=BIG)

    # 3. Control Center park/wake preserves query text and keyboard visibility
    m = LVG(); m.playlist(); pull_down(m)
    type_query(m, 'Bravo')
    expect(titles(m) == ['Bravo'], f'filtered to Bravo ({titles(m)})')
    m.call(PSYMS['lsg_suspend'], count=BIG)
    m.call(PSYMS['lsg_wake'], count=BIG)
    m.call(PSYMS['lsg_front'], count=BIG)
    m.settle(); m.tick(10)
    got_q = m.read_cstr(m.call(PSYMS['lvkb_text'], count=10000))
    expect(has_kb(m) and got_q == 'Bravo' and titles(m) == ['Bravo'] and m.call(PSYMS['lvkb_shown'], count=1000) == 1,
           f'suspend/wake preserves query and keyboard ({got_q!r}, {titles(m)})')
    m.destroy()

    # 4. Empty playlist and Edit mode do NOT trigger pull-down search
    m = LVG(); m.playlist_songs[7] = []; m.playlist(); pull_down(m)
    expect(not has_kb(m), 'empty playlist does not open pull-down search')
    m.destroy()
    m = LVG(); m.playlist(); m.card(0); pull_down(m)
    expect(not has_kb(m) and selected(m)[0] == 2, 'Edit mode does not open pull-down search')
    m.destroy()


def songs_playlist_sort_tests(ctx):
    """Playlist detail sort sub-card: Playlist Order, Title, Artist, Album, Release Date (with reverse, play order, Last Played, mosaic stability, Edit order)."""
    expect = ctx.expect
    head = O['PH_TOP']

    def titles(m):
        out, buf = [], m.alloc(44)
        for i in range(model(m, 0)):
            m.u.mem_write(buf, bytes(44))
            m.call(model(m, 18), a0=i, a1=buf, count=BIG)
            t = m.word(buf)
            out.append(m.read_cstr(t) if t else '')
        return out

    def open_sort(m):
        m.tap_at(O['NAV_VIEW_X'] + 23, 25); m.settle()
        pick(m, 'Sort'); m.settle()

    m = LVG()
    m.fresh_rows = True  # (playlist sort mutates *pdeq_showlist in place; stock queries return fresh copies)
    # 4 tracks with distinct title, artist, album, year (one without a valid year = 0)
    spec = [
        ('Zulu', 'Beta', 'Sky', 2010, 1, 1),
        ('Alpha', 'Delta', 'Moon', 2024, 1, 2),
        ('Echo', 'Alpha', 'Moon', 1995, 1, 1),
        ('Bravo', 'Charlie', 'Ocean', 0, 1, 1),
    ]
    rows = []
    for j, (t, ar, al, yr, ds, tr) in enumerate(spec):
        r = m.SG.make_song(m, t, ar, al, rid=300 + j)
        m.present.add(f'/mnt/mmc/m/{300 + j}.flac')
        m.setword(r + O['REC_DISC'], 7); m.setword(r + O['REC_ID'], 1000 + j)
        m.setword(r + O['REC_YEAR'], yr); m.setword(r + O['REC_TRACK'], tr)
        rows.append(r)
    m.playlist_songs[7] = rows
    m.playlist('Mix')
    orig_mosaic = [m.px(x, 50 + O['PH_COVER_Y'] + y) for x, y in ((100, 60), (220, 60), (100, 140), (220, 140))]
    expect(titles(m) == ['Zulu', 'Alpha', 'Echo', 'Bravo'], f'default Playlist Order ({titles(m)})')

    # Sort sub-card shows all 5 options
    open_sort(m)
    expect(menu(m) == ['Playlist Order', 'Title', 'Artist', 'Album', 'Release Date'],
           f'Sort sub-card lists the 5 playlist sort options ({menu(m)})')

    # Playlist Order reversed (tap ticked row) and back
    pick(m, 'Playlist Order'); m.settle()
    expect(titles(m) == ['Bravo', 'Echo', 'Alpha', 'Zulu'], f'Playlist Order reversed ({titles(m)})')
    open_sort(m); pick(m, 'Playlist Order'); m.settle()
    expect(titles(m) == ['Zulu', 'Alpha', 'Echo', 'Bravo'], f'Playlist Order restored ({titles(m)})')

    # Title A-Z and Z-A
    open_sort(m); pick(m, 'Title'); m.settle()
    expect(titles(m) == ['Alpha', 'Bravo', 'Echo', 'Zulu'], f'Title A-Z ({titles(m)})')
    open_sort(m); pick(m, 'Title'); m.settle()
    expect(titles(m) == ['Zulu', 'Echo', 'Bravo', 'Alpha'], f'Title Z-A ({titles(m)})')

    # Artist A-Z and Z-A
    open_sort(m); pick(m, 'Artist'); m.settle()
    expect(titles(m) == ['Echo', 'Zulu', 'Bravo', 'Alpha'], f'Artist A-Z ({titles(m)})')
    open_sort(m); pick(m, 'Artist'); m.settle()
    expect(titles(m) == ['Alpha', 'Bravo', 'Zulu', 'Echo'], f'Artist Z-A ({titles(m)})')

    # Album A-Z (Echo track 1 before Alpha track 2 in Moon) and Z-A
    open_sort(m); pick(m, 'Album'); m.settle()
    expect(titles(m) == ['Echo', 'Alpha', 'Bravo', 'Zulu'], f'Album A-Z ({titles(m)})')
    open_sort(m); pick(m, 'Album'); m.settle()
    expect(titles(m) == ['Zulu', 'Bravo', 'Echo', 'Alpha'], f'Album Z-A ({titles(m)})')

    # Release Date: Newest First (missing year last) and Oldest First (missing year still last)
    open_sort(m); pick(m, 'Release Date'); m.settle()
    expect(titles(m) == ['Alpha', 'Zulu', 'Echo', 'Bravo'], f'Release Date Newest First ({titles(m)})')
    open_sort(m); pick(m, 'Release Date'); m.settle()
    expect(titles(m) == ['Echo', 'Zulu', 'Alpha', 'Bravo'], f'Release Date Oldest First ({titles(m)})')

    # Mosaic stays in Playlist Order while sorted
    now_mosaic = [m.px(x, 50 + O['PH_COVER_Y'] + y) for x, y in ((100, 60), (220, 60), (100, 140), (220, 140))]
    expect(now_mosaic == orig_mosaic, 'playlist cover mosaic stays unchanged across sort orders')

    # Playing a sorted playlist queues in displayed order AND stamps Last Played
    m.played = None
    m.tap_row(0, head=head)
    q_titles = [m.read_cstr(m.word(r + O['REC_TITLE'])) for r in m.played[0]] if m.played else []
    meta = m.fs.get('/mnt/data/m1plus/playlists-meta', b'')
    expect(m.played and m.played[1] == 0 and q_titles == ['Echo', 'Zulu', 'Alpha', 'Bravo'] and b'Mix' in meta,
           f'sorted play queues displayed order and stamps Last Played ({q_titles}, meta={meta!r})')
    m.call(PSYMS['lvn_close'], count=BIG); m.settle(); m.tick(10)

    # Entering Edit restores true Playlist Order; exiting Edit re-applies active sort
    m.card(0)
    expect(selected(m)[0] == 2 and titles(m) == ['Zulu', 'Alpha', 'Echo', 'Bravo'],
           f'Edit temporarily switches to true Playlist Order ({titles(m)})')
    tap(m, 30, 25); m.settle()
    expect(selected(m)[0] == 0 and titles(m) == ['Echo', 'Zulu', 'Alpha', 'Bravo'],
           f'exiting Edit restores sorted view ({titles(m)})')
    m.destroy()

    # Regression (P3): Pin Playlist while sorted/reversed stores Playlist Order mosaic keys [0,1,2,3], not [7,6,5,4]
    m = LVG(n=8)
    m.fresh_rows = True
    m.present.add('/tmp/mmc_add'); m.card_mounted = True
    m.playlist_songs[7] = m.songs[:8]
    for j, r in enumerate(m.playlist_songs[7]):
        m.setword(r + O['REC_DISC'], 7); m.setword(r + O['REC_ID'], 1000 + j)
    m.playlist('Eight')
    open_sort(m); pick(m, 'Playlist Order'); m.settle()  # reversed: [7..0]
    m.tap_at(O['NAV_VIEW_X'] + 23, 25); m.settle()
    pick(m, 'Pin Playlist'); m.settle()
    pins = m.fs.get('/mnt/mmc/.m1plus/home-pins', b'').decode()
    want_keys = '\t'.join(f'{album_key(f"Artist {i}", f"Album {i}"):08x}' for i in range(4))
    expect(want_keys in pins, f'Pin Playlist while reversed keeps Playlist Order cover keys {want_keys} ({pins!r})')
    m.destroy()

    # Regression (P3): local covers built lazily after opening are picked up on Pin Playlist (both unsorted and reversed)
    for reverse in (False, True):
        m = LVG(n=8)
        m.fresh_rows = True
        m.present.add('/tmp/mmc_add'); m.card_mounted = True
        m.playlist_songs[7] = m.songs[:8]
        for j, r in enumerate(m.playlist_songs[7]):
            m.setword(r + O['REC_DISC'], 7); m.setword(r + O['REC_ID'], 1000 + j)
            ap = art_file(album_key(f'Artist {j}', f'Album {j}'))
            m.files.pop(ap, None); m.present.discard(ap)
        m.playlist('Lazy')
        if reverse:
            open_sort(m); pick(m, 'Playlist Order'); m.settle()
        for j in range(8):
            ap = art_file(album_key(f'Artist {j}', f'Album {j}'))
            m.files[ap] = 4096; m.present.add(ap)
        m.tap_at(O['NAV_VIEW_X'] + 23, 25); m.settle()
        pick(m, 'Pin Playlist'); m.settle()
        pins = m.fs.get('/mnt/mmc/.m1plus/home-pins', b'').decode()
        expect(want_keys in pins, f'Pin Playlist picks up lazily built local covers (reverse={reverse}, {pins!r})')
        m.destroy()

    # Regression: multi-disc albums in a local playlist keep disc then track order when sorted by Album or Artist
    # (playlist rows store the playlist id in REC_DISC, so real disc numbers come from songtable)
    for pl_id in (7, 0):
        m = LVG()
        m.fresh_rows = True
        # Interleaved disc 1 & disc 2 tracks of "Epic" (plus a CUE pair sharing one path, and a second album "Air")
        md_spec = [
            # (title, artist, album, disc, track, path, cue_start, cue_end)
            ('D2T1', 'Band', 'Epic', 2, 1, '/mnt/mmc/m/epic_d2t1.flac', 0, 0),
            ('D1T2', 'Band', 'Epic', 1, 2, '/mnt/mmc/m/epic_cue.flac', 200, 400),
            ('D2T2', 'Band', 'Epic', 2, 2, '/mnt/mmc/m/epic_cue.flac', 400, 600),
            ('D1T1', 'Band', 'Epic', 1, 1, '/mnt/mmc/m/epic_d1t1.flac', 0, 0),
            ('Solo', 'Act', 'Air', 1, 1, '/mnt/mmc/m/air.flac', 0, 0),
        ]
        lib_rows, pl_rows = [], []
        for j, (t, ar, al, ds, tr, path, cs, ce) in enumerate(md_spec):
            lr = m.SG.make_song(m, t, ar, al, rid=500 + j)
            m.setword(lr + O['REC_PATH'], m.cstr(path))
            m.setword(lr + O['REC_DISC'], ds); m.setword(lr + O['REC_TRACK'], tr)
            m.setword(lr + O['REC_CUE_START'], cs); m.setword(lr + O['REC_CUE_END'], ce)
            lib_rows.append(lr)
            pr = m.SG.make_song(m, t, ar, al, rid=1000 + j)
            m.setword(pr + O['REC_PATH'], m.cstr(path))
            m.setword(pr + O['REC_DISC'], pl_id); m.setword(pr + O['REC_TRACK'], tr)
            m.setword(pr + O['REC_CUE_START'], cs); m.setword(pr + O['REC_CUE_END'], ce)
            m.present.add(path)
            pl_rows.append(pr)
        m.class_lists[O['CLASS_ALL_SONGS']] = lib_rows
        m.playlist_songs[pl_id] = pl_rows
        m.show('songs_open_playlist', pl_id, m.cstr('Multi'))
        # Title / Release Date do NOT run the disc join query
        m.queries = []
        open_sort(m); pick(m, 'Title'); m.settle()
        open_sort(m); pick(m, 'Release Date'); m.settle()
        expect(not any('cross join playlist' in q for q in m.queries),
               f'pl {pl_id}: Title/Release Date skip disc lookup ({m.queries})')
        # Album A-Z and Z-A: Epic stays D1T1, D1T2, D2T1, D2T2 (not interleaved D2T1, D1T1, D1T2, D2T2)
        open_sort(m); pick(m, 'Album'); m.settle()
        want_az = ['Solo', 'D1T1', 'D1T2', 'D2T1', 'D2T2']
        expect(titles(m) == want_az, f'pl {pl_id}: Album A-Z keeps multi-disc order ({titles(m)})')
        open_sort(m); pick(m, 'Album'); m.settle()
        want_za = ['D1T1', 'D1T2', 'D2T1', 'D2T2', 'Solo']
        expect(titles(m) == want_za, f'pl {pl_id}: Album Z-A keeps multi-disc order within album ({titles(m)})')
        # Artist A-Z and Z-A: Epic stays D1T1, D1T2, D2T1, D2T2
        open_sort(m); pick(m, 'Artist'); m.settle()
        expect(titles(m) == want_az, f'pl {pl_id}: Artist A-Z keeps multi-disc order ({titles(m)})')
        open_sort(m); pick(m, 'Artist'); m.settle()
        expect(titles(m) == want_za, f'pl {pl_id}: Artist Z-A keeps multi-disc order within album ({titles(m)})')
        # Playback order follows the non-interleaved sorted list
        m.played = None
        m.tap_row(0, head=head)
        q_titles = [m.read_cstr(m.word(r + O['REC_TITLE'])) for r in m.played[0]] if m.played else []
        expect(m.played and m.played[1] == 0 and q_titles == want_za,
               f'pl {pl_id}: playback queues non-interleaved multi-disc order ({q_titles})')
        m.call(PSYMS['lvn_close'], count=BIG); m.settle(); m.tick(10)
        # REC_DISC of playlist rows stays pl_id so Remove from Playlist still works while sorted
        shown_recs = m.deques[m.word(AP.SHOWLIST)]
        expect(all(m.s32(r + O['REC_DISC']) == pl_id for r in shown_recs),
               f'pl {pl_id}: playlist rows keep REC_DISC == pl_id after sort')
        if pl_id == 7:
            # Query failure falls back gracefully to Album + track order (without disc numbers),
            # and does not cache ldb_ok so returning after recovery restores multi-disc order even with unchanged DB stat
            m.db = {'/mnt/data/database.db': [100, 0, 4096]}
            m.pl_discs_fail = True
            open_sort(m); pick(m, 'Album'); m.settle()
            expect(titles(m) == ['Solo', 'D2T1', 'D1T1', 'D1T2', 'D2T2'],
                   f'pl {pl_id}: disc query failure falls back to Album+track order ({titles(m)})')
            m.pl_discs_fail = False
            m.away()
            expect(titles(m) == want_az,
                   f'pl {pl_id}: returning after disc query recovery restores multi-disc order ({titles(m)})')
            seen = []
            m.top_main = 0x20001000
            for _ in range(2): m.tick()
            m.top_main = WIN
            for _ in range(4): m.tick(); seen += m.calls
            expect(('loadLocalClassList', O['CLASS_PLAYLIST_SONGS']) not in seen,
                   f'pl {pl_id}: subsequent return after complete sort skips reload ({[c[0] for c in seen]})')
            open_sort(m); pick(m, 'Artist'); m.settle()
            m.call(PSYMS['lsg_act'], a0=6, a1=0, count=BIG); m.settle()  # row 0 = Solo
            sheet_page(m); pick(m, 'Remove from Playlist'); m.settle(); m.tick(10)
            expect(titles(m) == ['D1T1', 'D1T2', 'D2T1', 'D2T2'],
                   f'pl {pl_id}: Remove from Playlist works while sorted by Artist ({titles(m)})')
        m.destroy()

    # Regression: playlist Artist/Album sort cache tracks Sort Tags (both st_begin OOM recovery and Use Sort Tags toggle)
    ST = sibling('sorttags')
    st_blob = ST.table({(ST.PERSON, 'Band'): 'AAA'})
    db = '/mnt/data/database.db'
    # 1. st_begin OOM while Use Sort Tags is ON must not cache ldb_ok; returning after memory recovers applies Sort Tags
    m = LVG(files={ST.SETTING: b'1\n', ST.ST: st_blob})
    m.fresh_rows = True; m.db = {db: [100, 0, 4096]}
    r_act = m.SG.make_song(m, 'Solo', 'Act', 'Air', rid=600)
    r_band = m.SG.make_song(m, 'Epic', 'Band', 'Sky', rid=601)
    for j, r in enumerate((r_act, r_band)):
        m.setword(r + O['REC_DISC'], 7); m.setword(r + O['REC_ID'], 1200 + j)
    m.playlist_songs[7] = [r_act, r_band]
    m.show('songs_open_playlist', 7, m.cstr('SortTagPl'))
    m.calloc_fail_size = len(st_blob) + 2
    open_sort(m); pick(m, 'Artist'); m.settle()
    expect(titles(m) == ['Solo', 'Epic'], f'st_begin OOM falls back to raw Artist order ({titles(m)})')
    m.calloc_fail_size = 0
    m.away()
    expect(titles(m) == ['Epic', 'Solo'], f'returning after st_begin OOM recovery applies Sort Tags ({titles(m)})')
    # 2. Toggling Use Sort Tags OFF -> ON (or ON -> OFF) with unchanged DB reloads and updates order; unchanged return skips reload
    seen = []
    m.top_main = 0x20001000
    for _ in range(2): m.tick()
    m.top_main = WIN
    for _ in range(4): m.tick(); seen += m.calls
    expect(('loadLocalClassList', O['CLASS_PLAYLIST_SONGS']) not in seen,
           f'unchanged return with Sort Tags loaded skips reload ({[c[0] for c in seen]})')
    m.fs[ST.SETTING] = b'0\n'
    m.away()
    expect(titles(m) == ['Solo', 'Epic'], f'toggling Use Sort Tags OFF with unchanged DB restores raw order ({titles(m)})')
    m.fs[ST.SETTING] = b'1\n'
    m.away()
    expect(titles(m) == ['Epic', 'Solo'], f'toggling Use Sort Tags ON with unchanged DB re-sorts with Sort Tags ({titles(m)})')
    # 3. Replacing the sort-names table with unchanged DB and switch ON reloads and applies the new table
    m.fs[ST.ST] = ST.table({(ST.PERSON, 'Band'): 'ZZZ'})
    m.away()
    expect(titles(m) == ['Solo', 'Epic'], f'replacing sort-names table with unchanged DB reloads ({titles(m)})')
    # 4. Sorting while card is unmounted, then remounting card with unchanged DB reloads and applies Sort Tags
    m.card_mounted = False
    m.fs[ST.ST] = st_blob
    m.away()
    expect(titles(m) == ['Solo', 'Epic'], f'card unmounted falls back to raw Artist order ({titles(m)})')
    m.card_mounted = True
    m.away()
    expect(titles(m) == ['Epic', 'Solo'], f'remounting card with unchanged DB reloads and applies Sort Tags ({titles(m)})')
    seen = []
    m.top_main = 0x20001000
    for _ in range(2): m.tick()
    m.top_main = WIN
    for _ in range(4): m.tick(); seen += m.calls
    expect(('loadLocalClassList', O['CLASS_PLAYLIST_SONGS']) not in seen,
           f'unchanged sort-names table still skips reload ({[c[0] for c in seen]})')
    m.destroy()

GENRE_VIEW, HIRES_VIEW = '/mnt/data/m1plus/genre-view', '/mnt/data/m1plus/hi-res-view'
# A genre's songs as the scan has them: title, artist, the album's number, disc, track. Album 1 is by two artists; album 9 is not of the genre.
GENRE = [('Delta', 'Cee', 3, 1, 2), ('Alpha', 'Cee', 3, 1, 1), ('Echo', 'Bee', 1, 2, 1), ('Bravo', 'Dee', 1, 1, 2), ('Charlie', 'Bee', 1, 1, 1), ('The Beta', 'Ann', 5, 1, 1), ('Zulu', '', 5, 1, 2)]

class LVGG(LVG):
    """The genre Rock over the library of LVG: GENRE's songs, on its albums 1, 3 and 5."""
    def __init__(self, files=(), rows=GENRE, open=True):
        super().__init__(files=files)
        self.fresh_rows = True   # (the page sorts the stock list in place)
        recs = []
        for i, (t, artist, album, disc, track) in enumerate(rows):
            r = self.SG.make_song(self, t, artist, f'Album {album}', rid=100 + i); recs.append(r)
            self.setword(r + O['REC_DISC'], disc); self.setword(r + O['REC_TRACK'], track); self.present.add(f'/mnt/mmc/m/{100 + i}.flac')
        self.genre_songs['Rock', 0] = recs; self.class_lists[O['CLASS_HIRES']] = recs
        if open: self.genre()

    def _hook(self, u, address, size, _):
        if self.handlers.get(address) != 'mclGetInfo': return super()._hook(u, address, size, _)
        u.reg_write(UC_MIPS_REG_V0, 0); u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))   # the player has no stream

    def genre(self): return self.show('songs_open_genre', self.cstr('Rock'), 0)
    def words(self):
        """The "..." card's rows; it is closed again."""
        self.tap_at(O['NAV_VIEW_X'] + 23, 25); self.settle(); w = menu(self); self.tap_at(20, 400); self.settle(); return w
    def choose(self, word):
        self.tap_at(O['NAV_VIEW_X'] + 23, 25); self.settle(); seen = pick(self, word); self.settle(); self.tick(3); return seen
    def shown(self):
        """The titles of the list, in its order (the rows of the stock list)."""
        return [self.read_cstr(self.word(r + O['REC_TITLE'])) for r in self.deques[self.word(AP.SHOWLIST)]]
    def albums(self):
        """The numbers of the first two albums of the grid: a cover's colour each."""
        side = O['GRID_COVER']; at = [(W - 2 * side - 8) // 2 + 70 + k * (side + 8) for k in (0, 1)]
        return [next((k for k in range(12) if colour(k) == self.px(x, 50 + O['SG_TITLE_H'] + O['GRID_GAP'] + 100)), None) for x in at]

def lettered(rail):
    """The genre's albums as a list by title, on three letters; rail: the Index Rail setting."""
    m = LVGG(files={GENRE_VIEW: b'1l200\n', '/mnt/data/m1plus/appearance-index-rail': rail + b'\n'}, open=False)
    for i, name in ((1, 'Moon'), (3, 'Sun'), (5, 'Zoo')):
        for r in [m.class_lists[O['CLASS_ALBUMS']][i]] + [r for r, g in zip(m.genre_songs['Rock', 0], GENRE) if g[2] == i]: m.setword(r + O['REC_ALBUM'], m.cstr(name))
    m.genre(); return m

class Once:
    """True the at-th time it is asked: one allocation fails."""
    def __init__(self, at=1): self.left = at
    def __bool__(self): self.left -= 1; return self.left == 0

def songs_views_tests(ctx):
    """A genre and Hi-Res: the Albums and the Songs view, each with its own orders."""
    expect = ctx.expect
    m = LVGG()
    expect(m.words() == ['Albums', 'Songs', 'Title', 'Artist', 'Album', 'Select'], f'the songs view: the views, its orders, Select last ({m.words()})')
    expect(m.shown() == ['Alpha', 'The Beta', 'Bravo', 'Charlie', 'Delta', 'Echo', 'Zulu'] and GENRE_VIEW not in m.fs, f'first the songs by title, "The" skipped ({m.shown()})')
    m.choose('Title'); expect(m.shown() == ['Zulu', 'Echo', 'Delta', 'Charlie', 'Bravo', 'The Beta', 'Alpha'] and m.fs[GENRE_VIEW] == b'0g21a\n', f'the ticked row turns it round ({m.shown()}, {m.fs.get(GENRE_VIEW)})')
    m.choose('Artist'); expect(m.shown() == ['The Beta', 'Charlie', 'Echo', 'Alpha', 'Delta', 'Bravo', 'Zulu'] and m.fs[GENRE_VIEW] == b'0g211\n', f'by artist, an album in disc and track order, no artist last ({m.shown()})')
    m.choose('Artist'); expect(m.shown() == ['Bravo', 'Alpha', 'Delta', 'Charlie', 'Echo', 'The Beta', 'Zulu'], f'Z-A: the artists alone turn round ({m.shown()})')
    m.choose('Album'); by_album = ['Charlie', 'Bravo', 'Echo', 'Alpha', 'Delta', 'The Beta', 'Zulu']
    expect(m.shown() == by_album and m.fs[GENRE_VIEW] == b'0g212\n', f'by album: one of two artists stays together ({m.shown()})')
    m.tap_row(3); q = [m.read_cstr(m.word(r + O['REC_TITLE'])) for r in m.played[0]]
    expect(m.played[1] == 3 and q == by_album, f'a tap plays the list as it is shown ({q}, {m.played[1]})')
    m = LVGG(files={GENRE_VIEW: b'0g212\n'}); expect(m.shown() == by_album, 'the order is kept')
    m.choose('Select'); expect(selected(m)[0] == 1, 'Select')
    # the albums
    m = LVGG(); own = lambda: [m.fs.get(f) for f in (SORT_FILE, VIEW, COLS)]; was = own(); m.choose('Albums')
    expect(m.fs[GENRE_VIEW] == b'1g210\n' and model(m, 0) == 3 and m.albums() == [1, 3], f'the albums that hold a song of it, by artist ({model(m, 0)}, {m.albums()})')
    expect(m.words() == ['Albums', 'Songs', 'Grid', 'List', 'Title', 'Artist', 'Recently Added', 'Year'], f'with the Albums page\'s rows ({m.words()})')
    expect(model(m, 24) == 0 and model(m, 25) == 0, 'no Play and Shuffle')
    m.choose('Artist'); expect(m.albums() == [5, 3] and m.fs[GENRE_VIEW] == b'1g2b0\n', f'turned round ({m.albums()})')
    m.choose('Title'); m.choose('Grid'); expect(m.fs[GENRE_VIEW] == b'1g300\n' and model(m, 2) == 3, f'three a row ({m.fs[GENRE_VIEW]})')
    expect(own() == was, f'the Albums page keeps its own ({was}, {own()})')
    m.choose('List'); expect(m.fs[GENRE_VIEW] == b'1l300\n' and m.px(36, 50 + O['SG_TITLE_H'] + O['SG_HDR_H'] + 30) == colour(1), 'a list, under its letter')
    copies = lambda: sum(len(d) == 3 for d in m.deques.values())
    expect(not m.shown() and copies() == 1, f'the songs read for the albums are not kept ({m.shown()}, {copies()})')
    m.choose('Songs'); expect(m.shown()[0] == 'Alpha' and m.row(0) == colour(3), f'the songs again, in their own order ({m.shown()})')
    expect(copies() == 0, f'nor the albums under the songs ({copies()})')
    m = LVGG(files={GENRE_VIEW: b'1l200\n'}); seen = m.tap_at(150, 50 + O['SG_TITLE_H'] + O['SG_HDR_H'] + 30)
    expect('loadAlbumdetailList' in [c[0] for c in seen], 'a tap opens the album')
    on, off = lettered(b'1'), lettered(b'0')
    expect((model(on, 5), model(on, 6)) == (3, 3) and (model(off, 5), model(off, 6)) == (3, 0),
           f'its list by title has the letters and the rail, no rail with Index Rail off ({[(model(x, 5), model(x, 6)) for x in (on, off)]})')
    # a song deleted on the album page: its album leaves
    m = LVGG(files={GENRE_VIEW: b'1g200\n'})
    m.genre_songs['Rock', 0] = [r for r, g in zip(m.genre_songs['Rock', 0], GENRE) if g[2] != 1]; del m.class_lists[O['CLASS_ALBUMS']][1]
    m.away()
    expect(model(m, 0) == 2 and m.albums() == [3, 5], f'in front again it reads the albums again ({model(m, 0)}, {m.albums()})')
    # Regression: the genre's last song of an album that stays in the library
    db = '/mnt/data/database.db'; m = LVGG(files={GENRE_VIEW: b'1g200\n'}, open=False); m.db[db] = [1, 0, 10]; m.genre()
    m.calls = []; m.away(); expect('loadLocalClassList' not in m.names(), 'the database as it was: nothing is read again')
    m.genre_songs['Rock', 0] = [r for r, g in zip(m.genre_songs['Rock', 0], GENRE) if g[2] != 1]; m.db[db] = [2, 0, 10]; m.away()
    expect(model(m, 0) == 2 and m.albums() == [3, 5], f'its album leaves ({model(m, 0)}, {m.albums()})')
    m.deque_fail = Once(); m.db[db] = [3, 0, 10]; m.away(); m.deque_fail = False
    expect(model(m, 0) == 2, f'a failed read of the library keeps the albums ({model(m, 0)})')
    m.genre_songs['Rock', 0] = []; m.class_lists[O['CLASS_ALBUMS']] = []; m.db[db] = [4, 0, 10]; m.away()
    expect(model(m, 0) == 0, f'an empty library has none ({model(m, 0)})')
    # Regression: the library was read but its filtered copy was not; the database unchanged, the view stayed empty
    for name, view, open_, n in (('a genre', GENRE_VIEW, lambda m: m.genre(), 3), ('Hi-Res', HIRES_VIEW, lambda m: m.show('songs_open_list', O['HOME_HIRES']), 3),
                                 ('Recently Added', RV_VIEW, lambda m: m.show('songs_open_list', O['HOME_RECENTADD']), None)):
        m = LVGG(files={view: b'1g200\n'}, open=False); m.db[db] = [1, 0, 10]; m.deque_fail = Once(2); open_(m); m.deque_fail = False; none = model(m, 0)
        m.away(); got = model(m, 0)
        expect(none == 0 and (got == n if n else got > 0), f'{name}: no memory for the albums, they are there on the way back ({none}, {got})')
    # Regression: a missing file started nothing, yet Now Playing opened on what was playing
    m = LVGG(); m.present.add('/tmp/mmc_add'); m.setword(pod.DATA['PLAY_QUEUE'][0], m.new_deque(m.songs)); m.play_pos = 0
    m.present.discard(m.read_cstr(m.word(m.deques[m.word(AP.SHOWLIST)][1] + O['REC_PATH']))); m.played = None; m.tap_row(1)
    up = m.call(PSYMS['lvp_on'], count=100000); said = m.read_cstr(PSYMS['lvh_tst'])
    expect((m.played, up, said) == (None, 0, 'File not found'), f'a missing file: said, no Now Playing over the list ({m.played}, {up}, {said!r})')
    m.tap_row(0); expect(m.played and m.call(PSYMS['lvp_on'], count=100000) == 1, 'a song that is there opens it')
    # the other lists
    m = LVGG(open=False); m.show('songs_open_list', O['HOME_HIRES']); m.choose('Album')
    expect(m.fs.get(HIRES_VIEW) == b'0g212\n' and GENRE_VIEW not in m.fs and m.shown() == by_album, f'Hi-Res keeps its own ({m.shown()})')
    m = LVGG(files={RV_VIEW: b'1\n'}, open=False); m.show('songs_open_list', O['HOME_RECENTADD'])
    expect(m.words() == ['Albums', 'Songs', 'Grid', 'List'], f'Recently Added is newest first: no orders ({m.words()})')
    m.choose('List'); expect(m.fs[RV_VIEW] == b'1l210\n' and m.px(36, 50 + O['SG_TITLE_H'] + 30) == colour(0) and model(m, 5) == 0, 'its albums as a list, without letters')
    m.choose('Songs'); expect(m.words() == ['Albums', 'Songs', 'Select'], f'its songs ({m.words()})')
    m.destroy(); kept = list(m.owned.values())
    expect(kept in ([], [65536]) and not m.bitmaps, f'closed, the page frees every block ({kept})')

def songs_life_tests(ctx):
    """Another list over the stock one, a page over it, Recently Added's albums, the end."""
    expect = ctx.expect
    m = LVG(); m.show(); m.setword(AP.SHOWLIST, m.new_deque([])); seen = []
    for _ in range(4): m.tick(); seen += m.calls
    m.settle()
    expect(('loadLocalClassList', O['CLASS_ALL_SONGS']) in seen and m.row(0) == colour(0), 'a replaced stock list is read again')
    m.drag(400, 120, 8, hold=8); m.settle(); at = m.span()[0]
    expect(at > 1, 'the list scrolls')
    expect(m.above() == 0, 'another LVGL page opens over it'); m.tick(30); m.settle(); m.leave(); m.tick(30); m.settle()
    expect(m.span()[0] == at, f'and on the way back it stands where it was ({m.span()[0]}, {at})')
    m.destroy(); kept = list(m.owned.values())
    expect(kept in ([], [65536]) and not m.bitmaps, f'closed, the page frees every block ({kept}, {len(m.bitmaps)})')
    m = LVG(files={RV_VIEW: b'1\n'}); expect(m.show('songs_open_list', O['HOME_RECENTADD']) == 0, 'Recently Added opens')
    side, gap = O['GRID_COVER'], O['GRID_GAP']; x0 = (W - 2 * side - 8) // 2
    expect(m.px(x0 + 70, 50 + O['SG_TITLE_H'] + gap + 100) == colour(0), 'in its albums view')
    seen = m.tap_at(x0 + 70, 50 + O['SG_TITLE_H'] + gap + 100)
    expect('loadAlbumdetailList' in [c[0] for c in seen], 'a tap opens the album')
    m = LVG(files={RV_VIEW: b'1\n'}); m.show('songs_open_list', O['HOME_RECENTADD']); m.card(1)
    expect(m.fs.get(RV_VIEW) == b'0g210\n' and m.row(0) == colour(0), 'the Songs row of its card shows the songs, and is kept')
    # Regression: Shuffle + Control Center/overlay park + return to Songs must not flash blank song titles/artists.
    # Test both (a) Shuffle invalidating *PDEQ_SHOWLIST and (b) another page replacing *PDEQ_SHOWLIST while parked.
    def row0_ink(m):
        y0 = 50 + O['SG_TOP']
        return sum(1 for y in range(y0 + 8, y0 + 54, 2) for x in range(76, 180, 2) if (m.px(x, y) & 0xffffff) > 0x303030)
    for wipe in (False, True):
        m = LVG(); m.show()
        base_ink = row0_ink(m)
        m.pill(1)
        expect(m.call(PSYMS['lvp_on'], count=100000) == 1, f'Shuffle opens Now Playing (wipe={wipe})')
        expect(m.above() == 0, f'overlay parks Songs+Now Playing (wipe={wipe})')
        m.tick(10); m.settle()
        if wipe: m.setword(AP.SHOWLIST, m.new_deque([]))
        m.leave(); m.tick(30); m.settle()
        expect(m.call(PSYMS['lvp_on'], count=100000) == 1, f'Now Playing stays open after overlay closes (wipe={wipe})')
        m.call(PSYMS['lvn_close'], count=100000)
        # Advance ticks until Now Playing has finished closing (lvp_on drops to 0); check the very first frame after
        # Now Playing closes (before an extra lsg_work tick could recover blank text).
        for _ in range(40):
            m.tick(1)
            if m.call(PSYMS['lvp_on'], count=100000) == 0:
                break
        ink_now = row0_ink(m)
        expect(base_ink > 20 and ink_now >= base_ink // 2,
               f'row 0 title/artist stay visible immediately on return to Songs (wipe={wipe}: base={base_ink}, now={ink_now})')
    # Non-blocking LVGL toast: renders floating pill on lv_layer_top(), never opens stock dialog/msginfo_dialog,
    # allows touches/taps to pass straight through while visible, and auto-dismisses after hold + fade-out.
    m = LVG(); m.show()
    before_top = [m.px(x, 24) for x in range(110, 210, 4)]
    m.calls = []
    m.call(PSYMS['pod_toast'], a0=m.cstr('Playing Next'), count=BIG)
    expect(('lvgl_toast', 'Playing Next', O['MSGINFO_MS']) in m.calls
           and ('navigator_to_with_context', 'dialog/msginfo_dialog') not in [(c[0], c[1]) for c in m.calls if len(c) > 1],
           f'pod_toast uses non-blocking LVGL toast on active LVGL window ({[c[0] for c in m.calls[:8]]})')
    # Advance past 180 ms slide-in: pill is rendered at y=8..44
    m.us += 250000; m.tick(4)
    during_top = [m.px(x, 24) for x in range(110, 210, 4)]
    expect(during_top != before_top, 'LVGL toast pill renders visibly in top HUD band')
    # Touch passes straight through while toast is visible (tapping row 1 plays immediately!)
    m.played = None
    m.tap_row(1)
    expect(m.played and m.played[1] == 1, f'touch passes through non-blocking toast to list underneath ({m.played and m.played[1]})')
    # Auto-dismiss after hold (2000 ms) + slide-out (160 ms)
    m = LVG(); m.show()
    before_top = [m.px(x, 24) for x in range(110, 210, 4)]
    m.call(PSYMS['pod_toast_ms'], a0=m.cstr('Saved'), a1=800, count=BIG)
    m.us += 250000; m.tick(4)
    expect([m.px(x, 24) for x in range(110, 210, 4)] != before_top, 'short toast visible during hold')
    m.us += 900000; m.tick(4)
    expect([m.px(x, 24) for x in range(110, 210, 4)] == before_top, 'toast auto-dismisses cleanly after hold + fade-out')
    # Fallback to stock dialog/msginfo_dialog when another (non-LVGL) window is on top
    m.top_main = 0x20001000; m.calls = []
    m.call(PSYMS['pod_toast'], a0=m.cstr('Stock fallback'), count=BIG)
    expect(('toast', 'Stock fallback', 1, O['MSGINFO_MS']) in m.calls
           and not any(c[0] == 'lvgl_toast' for c in m.calls),
           f'pod_toast falls back to stock msginfo_dialog when LVGL is not top ({m.calls[:6]})')
    # Playlist toasts (playlists_make full / exists) route through LVGL non-blocking toast on LVGL pages
    m = LVG(); m.show()
    for ret, key in ((-1, 'msg_playlistfull'), (-2, 'msg_playlistexist')):
        m.create_ret = ret; m.calls = []
        m.call(PSYMS['playlists_make'], a0=m.cstr('Dup'), count=BIG)
        expect(('lvgl_toast', key, O['MSGINFO_MS']) in m.calls
               and not any(c[0] == 'nav_ctx' and 'msginfo' in str(c) for c in m.calls),
               f'playlists_make ({key}) shows non-blocking LVGL toast ({m.calls[:6]})')
    # LVGL Volume Key HUD: hardware volume key renders natively on lv_layer_top(), no AWTK view, non-blocking, auto-hides
    class LVGV(LVG):
        def __init__(self):
            super().__init__()
            for n in ('VOLP_ADD', 'VOLP_DEC', 'VOLP_STOP'): self.handlers[pod.DATA[n][0]] = n
        def _hook(self, u, address, size, _):
            name = self.handlers.get(address)
            if name in ('VOLP_ADD', 'VOLP_DEC', 'VOLP_STOP'):
                self.calls.append((name, u.reg_read(UC_MIPS_REG_A0)))
                v = self.word(pod.DATA['G_VOLUME'][0])
                if name == 'VOLP_ADD' and v < min(100, self.word(pod.DATA['MAX_VOLUME'][0])):
                    self.setword(pod.DATA['G_VOLUME'][0], v + 1)
                elif name == 'VOLP_DEC' and v > 0:
                    self.setword(pod.DATA['G_VOLUME'][0], v - 1)
                u.reg_write(UC_MIPS_REG_V0, 0); u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA)); return
            return super()._hook(u, address, size, _)

    for light in (False, True):
        m = LVGV()
        if light: m.fs['/mnt/data/m1plus/appearance-background'] = b'2\n'
        m.show()
        m.top_window = WIN
        m.setword(pod.DATA['G_VOLUME'][0], 40)
        m.setword(pod.DATA['MAX_VOLUME'][0], 80)
        m.setword(pod.DATA['HEADSET_OUTPUT'][0], 0)
        before_hud = [m.px(x, 24) for x in range(80, 220, 8)]
        ev = m.alloc(0x40); m.setword(ev + O['EV_KEY'], O['KEY_VOL_UP'])
        m.calls = []
        r = m.call(PSYMS['vol_key_open'], a0=ev, a1=1, count=BIG)
        expect(r == 0 and m.word(pod.DATA['G_VOLUME'][0]) == 41,
               f'vol_key_open steps volume on LVGL page (light={light}, r={r}, vol={m.word(pod.DATA["G_VOLUME"][0])})')
        expect(not any(c[0] == 'view_create' for c in m.calls)
               and not any(c[0] == 'nav_ctx' for c in m.calls)
               and not [c for c in m.calls if c[0] in ('access', 'stat', '__xstat', 'open') and 'off' in str(c)],
               f'LVGL vol HUD creates no AWTK view, no stock strip, and reads no kill switch ({m.calls[:6]})')
        m.us += 200000; m.tick(4)
        after_hud = [m.px(x, 24) for x in range(80, 220, 8)]
        expect(after_hud != before_hud, f'LVGL vol HUD renders capsule pixels on lv_layer_top (light={light})')
        if not light:
            m.setword(ev + O['EV_KEY'], O['KEY_VOL_UP'])
            m.call(PSYMS['vol_key_open'], a0=ev, a1=1, count=BIG)
            expect(m.word(pod.DATA['G_VOLUME'][0]) == 42, 'second volume key press steps again while HUD is up')
        m.us += 1800000; m.tick(4)
        expect([m.px(x, 24) for x in range(80, 220, 8)] == before_hud,
               f'LVGL vol HUD auto-dismisses cleanly after VH_MS + slide-out (light={light})')
        if not light:
            m.call(PSYMS['vol_key_open'], a0=ev, a1=1, count=BIG)
            m.us += 200000; m.tick(4)
            m.played = None
            m.tap_row(1)
            expect(m.played and m.played[1] == 1,
                   f'touch passes through non-blocking LVGL vol HUD ({m.played and m.played[1]})')
    # Locking screen while LVGL vol HUD is visible clears it immediately from lvh.bitmap (no flash on unlock)
    m = LVGV(); m.show(); m.top_window = WIN
    m.setword(pod.DATA['G_VOLUME'][0], 40); m.setword(pod.DATA['MAX_VOLUME'][0], 80); m.setword(pod.DATA['HEADSET_OUTPUT'][0], 0)
    before_hud = [m.px(x, 24) for x in range(80, 220, 8)]
    ev = m.alloc(0x40); m.setword(ev + O['EV_KEY'], O['KEY_VOL_UP'])
    m.call(PSYMS['vol_key_open'], a0=ev, a1=1, count=BIG)
    m.us += 200000; m.tick(4)
    expect([m.px(x, 24) for x in range(80, 220, 8)] != before_hud, 'vol HUD visible before screen lock')
    m.u.mem_write(pod.DATA['BACKLIGHT_STATUS'][0], b'\x00')
    m.tick(1)   # screen turned off: HUD cleared off bitmap immediately
    m.u.mem_write(pod.DATA['BACKLIGHT_STATUS'][0], b'\x01')
    expect([m.px(x, 24) for x in range(80, 220, 8)] == before_hud, 'vol HUD cleared on screen lock (zero flash on unlock)')
    # Hardware volume key while screen is off steps volume without painting HUD onto lvh.bitmap
    m.u.mem_write(pod.DATA['BACKLIGHT_STATUS'][0], b'\x00')
    m.call(PSYMS['vol_key_open'], a0=ev, a1=1, count=BIG)
    expect(m.word(pod.DATA['G_VOLUME'][0]) == 42 and [m.px(x, 24) for x in range(80, 220, 8)] == before_hud,
           'pocket volume key while screen off steps volume without drawing ghost HUD')
    # Foreground return gating: Songs, Favorites, Most Played and Playlists skip myfav and list reloads when DB and fs_epoch are unchanged
    def bounce_lsg(mm):
        seen = []
        mm.top_main = 0x20001000
        for _ in range(2): mm.tick()
        mm.top_main = WIN
        for _ in range(4): mm.tick(); seen += mm.calls
        return seen
    db = '/mnt/data/database.db'
    # 1. Songs: returning with unchanged DB runs zero myfav and zero song queries; fs_dirty triggers one myfav reload;
    #    ordinary Songs list read does not stat database.db for ldb
    m = LVG(); m.db = {db: [100, 0, 4096]}; m.show()
    fav_n = len(getattr(m, 'fav_queries', []))
    m.calls = []
    m.call(PSYMS['lsg_read'], count=BIG)
    expect(not any(c[0] == '__xstat' and db in str(c[1]) for c in m.calls),
           f'Songs lsg_read skips lib_db_sig stat calls ({[c for c in m.calls if c[0] == "__xstat"]})')
    seen = bounce_lsg(m)
    expect(len(getattr(m, 'fav_queries', [])) == fav_n and not any(c[0] == 'loadLocalClassList' for c in seen),
           f'Songs return with unchanged DB skips myfav and song queries (fav {fav_n}->{len(getattr(m, "fav_queries", []))})')
    m.call(PSYMS['fs_dirty'], count=10000)
    bounce_lsg(m)
    expect(len(getattr(m, 'fav_queries', [])) == fav_n + 1,
           f'Songs return after fs_dirty reloads myfav once ({fav_n}->{len(getattr(m, "fav_queries", []))})')
    m.destroy()
    # 2. Favorites: unchanged return skips reload; fs_dirty (epoch) reloads even with same DB stat; DB mtime bump reloads too
    m = LVG(); m.db = {db: [100, 0, 4096]}; m.show('songs_open_list', O['HOME_FAV'])
    fav_n = len(getattr(m, 'fav_queries', []))
    seen = bounce_lsg(m)
    expect(('loadLocalClassList', O['CLASS_FAV']) not in seen and len(getattr(m, 'fav_queries', [])) == fav_n,
           f'Favorites return with unchanged DB and epoch skips reload ({[c[0] for c in seen]})')
    m.call(PSYMS['fs_dirty'], count=10000)
    seen = bounce_lsg(m)
    expect(('loadLocalClassList', O['CLASS_FAV']) in seen, 'Favorites return after fs_dirty reloads even with same DB stat')
    m.db[db][0] += 1
    seen = bounce_lsg(m)
    expect(('loadLocalClassList', O['CLASS_FAV']) in seen, 'Favorites return after DB mtime bump reloads')
    m.destroy()
    # 3. Most Played and Playlist: unchanged return skips reload; DB mtime bump reloads
    m = LVG(); m.db = {db: [100, 0, 4096]}; m.class_lists[O['CLASS_OFTEN']] = list(m.songs)
    m.show('songs_open_list', O['HOME_MOST'])
    expect(('loadLocalClassList', O['CLASS_OFTEN']) not in bounce_lsg(m), 'Most Played return with unchanged DB skips reload')
    m.db[db][0] += 1
    expect(('loadLocalClassList', O['CLASS_OFTEN']) in bounce_lsg(m), 'Most Played return after DB mtime bump reloads')
    m.destroy()
    m = LVG(); m.db = {db: [100, 0, 4096]}; m.playlist()
    expect(('loadLocalClassList', O['CLASS_PLAYLIST_SONGS']) not in bounce_lsg(m), 'Playlist return with unchanged DB skips reload')
    m.db[db][0] += 1
    expect(('loadLocalClassList', O['CLASS_PLAYLIST_SONGS']) in bounce_lsg(m), 'Playlist return after DB mtime bump reloads')
    m.destroy()
    # 4. Empty/failed initial Favorites read does not cache ldb_ok so return retries
    m = LVG(); m.db = {db: [100, 0, 4096]}; m.class_lists[O['CLASS_FAV']] = []
    m.show('songs_open_list', O['HOME_FAV'])
    m.class_lists[O['CLASS_FAV']] = list(m.songs)
    expect(('loadLocalClassList', O['CLASS_FAV']) in bounce_lsg(m), 'empty initial Favorites read retries on return')
    m.destroy()
    # 5. In-window Now Playing return (lsg.stale -> lsg_again) skips queries when unchanged, and reloads after fs_dirty
    m = LVG(); m.db = {db: [100, 0, 4096]}; m.show('songs_open_list', O['HOME_FAV'])
    m.pill(0)
    expect(m.call(PSYMS['lvp_on'], count=100000) == 1, 'Play opens Now Playing over Favorites')
    fav_n = len(getattr(m, 'fav_queries', []))
    m.calls = []
    m.call(PSYMS['lvn_close'], count=100000)
    seen = []
    for _ in range(40):
        m.tick(1); seen += m.calls
        if m.call(PSYMS['lvp_on'], count=100000) == 0:
            break
    for _ in range(4): m.tick(1); seen += m.calls
    expect(len(getattr(m, 'fav_queries', [])) == fav_n and ('loadLocalClassList', O['CLASS_FAV']) not in seen,
           f'returning from in-window Now Playing to Favorites skips myfav and list reload ({len(getattr(m, "fav_queries", []))}, {[c[0] for c in seen if c[0] == "loadLocalClassList"]})')
    m.pill(0)
    m.call(PSYMS['fs_dirty'], count=10000)
    m.calls = []
    m.call(PSYMS['lvn_close'], count=100000)
    seen = []
    for _ in range(40):
        m.tick(1); seen += m.calls
        if m.call(PSYMS['lvp_on'], count=100000) == 0:
            break
    for _ in range(4): m.tick(1); seen += m.calls
    expect(('loadLocalClassList', O['CLASS_FAV']) in seen,
           'returning from in-window Now Playing after fs_dirty reloads Favorites')
    m.destroy()

# LVGL Folders (patch/lvfolders.c), over the stock folder model of test/pod/folders.py
FOL, RM = sibling('folders'), sibling('rowmenu')
SORT, BG = '/mnt/data/m1plus/folders-sort', '/mnt/data/m1plus/appearance-background'
ROOT_LIST, LINE = 50, 52                  # the list's first row on the screen; a row
CARD = 56                                 # the card's first row top
T_DIR, T_FILE = FOL.T_DIR, FOL.T_FILE

class LVFO(LVM):
    """The stock folder model with LVGL's window over it. (LVM's methods; __init__ is lv_folders.)"""
    report, play, waits = LVP.report, LVP.play, LVP.waits
    painted, pull = LVS.painted, LVS.pull

    def _hook(self, u, address, size, _):
        if self.handlers.get(address) == 'canvas_draw_image':
            sp = u.reg_read(UC_MIPS_REG_A0 + 2), u.reg_read(UC_MIPS_REG_A0 + 3)
            self.put.append((u.reg_read(UC_MIPS_REG_A1), *(struct.unpack('<4i', self.u.mem_read(p, 16)) for p in sp)))
        return super()._hook(u, address, size, _)

    def word_of(self, off): return self.s32(PSYMS['lvo'] + off)

    def recs(self):
        """The records shown, in order (lvo.l: list 4, count 12, vis 16, nvis 20)."""
        vis, n = self.word(PSYMS['lvo'] + 16), self.word_of(20)
        return [self.shown[self.s32(vis + 4 * i)] for i in range(n)]

    def rows(self): return [self.read_cstr(self.word(r + O['REC_NAME'])) for r in self.recs()]
    def pills(self): return any(self.s32(r + O['REC_TYPE']) == T_FILE for r in self.recs())
    def top(self): return ROOT_LIST + (O['SG_TOP'] if self.pills() else 60)

    def row_y(self, name): return self.top() + self.rows().index(name) * LINE + 26

    def tap_row(self, name):
        seen = self.tap_at(150, self.row_y(name)); self.tick(30); seen += self.calls
        return seen

    def back(self):
        seen = self.tap_at(30, 25); self.tick(5)
        return seen

    def dots(self):
        self.tap_at(237, 25); self.tick(30)

    def card(self, i):
        """The card's row i."""
        self.dots(); seen = self.tap_at(280, card_y(self, i)); self.tick(30)
        return seen

    def hold(self, name):
        y = self.row_y(name)
        self.point('down', 150, y); self.tick(50)
        self.point('up', 150, y); self.tick(5)

    def sheet(self, word):
        seen = pick(self, word)
        for _ in range(120): self.tick(); seen += self.calls
        return seen

    def fg(self):
        """Another window was over the page and is gone."""
        self.top_main = 0x20001000; self.tick(2); self.top_main = WIN; self.settle()

    def words(self): return menu(self)

def lv_folders(flag=None, fs=None, open_it=True, panel=False, lib=None, covered=None):
    m = FOL.folder_machine() if flag is None else FOL.cover_machine(
        flag, lib=FOL.LIB if lib is None else lib, covered=FOL.COVERED if covered is None else covered)
    RM.with_menu(m); m.pk_ret = 1
    m.__class__ = type('LV' + type(m).__name__, (LVFO, type(m)), {})
    m.windows = {'m1plus_lvgl': WIN}
    m.widget('lv_view')
    for off, v in ((0, 0), (4, 0), (8, W), (0xc, H), (0x44, 0)): m.setword(m.widgets['lv_view'] + off, v)
    m.us, m.areas, m.asked, m.owned, m.put, m.seen, m.sync = 5000000, [], [], {}, [], [], set()
    m.fm, m.font = 0x24400000, m.alloc(0x100)   # (read by the lyrics' tg_apply: no font of stock's, left alone)
    m.screen(True); m.top_main = WIN
    if panel: m.fs[PANEL], m.fs[SYNC] = b'', b'1\n'
    m.fs.update(fs or {})
    if open_it:
        m.calls = []
        assert m.call(PSYMS['folders_open'], a0=4, count=BIG) == 0
        m.opening = list(m.calls)
        m.settle()
    return m

def music(**kw):
    m = lv_folders(**kw); m.tap_row('SD'); m.tap_row('Music')
    return m

def names(calls): return [c[0] for c in calls]

def folders_open_tests(ctx):
    expect = ctx.expect
    m = lv_folders()
    expect(('window_open', 'm1plus_lvgl') in m.opening and ('window_open', 'm1plus_folders') not in m.opening and ('folder_enter', -1, 0) in m.opening,
           'Folders opens the LVGL page at the root, not the AWTK one')
    expect(m.rows() == ['SD', 'OTG', 'CD Library'] and not m.pills(), f'the three storages ({m.rows()})')
    glyph = lambda i: any(m.px(x, m.top() + i * LINE + y) == 0xffeeeeee for x in range(16, 40) for y in range(14, 38))
    expect(all(glyph(i) for i in range(3)) and not glyph(3), 'each row has its 24 px glyph at x 16, from y 60 under the title')
    calls = m.back()
    expect('navigator_back' in names(calls) and 'folder_back' in names(calls), 'Back at the root closes the window')

def folders_level_tests(ctx):
    expect = ctx.expect
    m = lv_folders()
    calls = m.tap_row('SD')
    expect(('folder_enter', 0, 0) in calls and ('window_open', 'm1plus_lvgl') not in calls, 'a tap on a folder is folder_enter, in the same window')
    expect('.hidden' not in m.rows() and m.rows()[0] == 'Blank' and m.rows()[-1] == 'readme.mp3' and m.pills(), f'the level: no dot names, folders first, pills with an audio file ({m.rows()})')
    m.tap_row('Music')
    expect(m.rows() == ['Kind of Blue', '01 So What.flac', '02 Freddie Freeloader.FLAC', '03 Blue in Green.flac', 'Mix.m3u8'], f'Music ({m.rows()})')
    # Left-edge swipe right pops one folder level in-window (folder_back, not navigator_back)
    seen = []
    m.point('down', 6, 220); m.tick(1); seen += m.calls
    for x in (40, 100, 180):
        m.point('move', x, 220); m.tick(1); seen += m.calls
    m.point('up', 180, 220)
    for _ in range(5): m.tick(1); seen += m.calls
    m.settle()
    expect('folder_back' in names(seen) and 'navigator_back' not in names(seen) and 'Music' in m.rows(),
           f'left-edge swipe on subfolder pops one level up ({names(seen)})')
    m.tap_row('Music')
    calls = m.back()
    expect('folder_back' in names(calls) and 'navigator_back' not in names(calls) and 'Music' in m.rows(), 'Back below the root is one level up')
    m.tap_row('Blank')
    expect(m.path == '/mnt/mmc' and 'Music' in m.rows(), 'a folder with nothing to list: the level stays')
    # a level scrolled: Back puts it where it was
    FOL.TREE['/mnt/mmc/Deep'] = [(T_DIR, f'd{i:02d}') for i in range(30)]
    FOL.TREE['/mnt/mmc/Deep/d20'] = [(T_FILE, 'a.flac')]
    old = FOL.TREE['/mnt/mmc']; FOL.TREE['/mnt/mmc'] = old + [(T_DIR, 'Deep')]
    try:
        m = lv_folders(); m.tap_row('SD'); m.tap_row('Deep')
        for _ in range(2): m.point('down', 150, 400); m.tick(); m.point('move', 150, 250); m.tick(); m.point('move', 150, 100); m.tick(20); m.point('up', 150, 100); m.settle()
        m.tick(60); off = m.call(PSYMS['lvl_off'], count=10000)
        m.tap_at(150, 50 + 60 + 15 * LINE - off + 26); m.tick(30)
        inside = m.path
        m.back(); m.settle()
        expect(off > 200 and inside.startswith('/mnt/mmc/Deep/d') and m.path == '/mnt/mmc/Deep' and m.call(PSYMS['lvl_off'], count=10000) == off,
               f'Back restores the offset the level was left at ({off}, {inside}, {m.call(PSYMS["lvl_off"], count=10000)})')
    finally:
        FOL.TREE['/mnt/mmc'] = old; del FOL.TREE['/mnt/mmc/Deep'], FOL.TREE['/mnt/mmc/Deep/d20']

def folders_play_tests(ctx):
    expect = ctx.expect
    loads = lambda calls: [c for c in calls if c[0] == 'loadSongList']
    def run(m, x, y):
        seen = m.tap_at(x, y)
        for _ in range(120): m.tick(); seen += m.calls
        return seen
    def shuffled():
        m = music(fs={SHUFFLED: b'1\n'}); m.mode = O['MODE_REPEAT_ONE']
        m.present.update(f'/mnt/mmc/Music/{e[-1] if len(e) < 3 else e[2]}' for e in FOL.TREE['/mnt/mmc/Music'] if e[0] == T_FILE)
        return m
    m = shuffled(); calls = run(m, 150, m.row_y('02 Freddie Freeloader.FLAC'))
    expect(loads(calls) == [('loadSongList', '02 Freddie Freeloader.FLAC', 0, 1)], f'a tap on a file plays the folder from it, class 1 ({loads(calls)})')
    expect(m.played and play_mode(m) == (O['MODE_REPEAT_ONE'], b'1\n'), f'Shuffle and Repeat one stay on ({play_mode(m)})')
    pill = 50 + O['SG_PILL_Y'] + O['SG_PILL_H'] // 2
    m = shuffled(); calls = run(m, O['SG_PILL_X0'] + 60, pill)
    expect(loads(calls) == [('loadSongList', '01 So What.flac', 0, 1)], f'Play: the first file shown ({loads(calls)})')
    expect(m.played and play_mode(m) == (O['MODE_ORDER'], b'0\n'), f'in order: both go off ({play_mode(m)})')
    m = music(); calls = run(m, O['SG_PILL_X1'] + 60, pill)
    expect(len(loads(calls)) == 1 and loads(calls)[0][1][:2] in ('01', '02', '03'), f'Shuffle: an audio file of the folder ({loads(calls)})')
    m = lv_folders(); m.tap_row('SD')
    m.playing_dir = '/mnt/mmc/Music/x.flac'; m.tick(40); m.settle()
    y = m.row_y('Music') - 26
    wave = lambda: any(m.px(x, y + dy) == 0xffffffff for x in range(254, 290) for dy in range(14, 38))
    expect(wave(), 'the wave on the folder that plays, before the chevron, without a touch')
    m.playing_dir = None; m.tick(40); m.settle()
    expect(not wave(), 'and gone when it no longer plays')

def folders_card_tests(ctx):
    expect = ctx.expect
    m = music()
    before = m.rows()
    m.card(2)     # Select, Pin Folder, Name (ticked)
    expect(m.fs.get(SORT) == b'a\n' and m.rows() == ['Kind of Blue', 'Mix.m3u8', '03 Blue in Green.flac', '02 Freddie Freeloader.FLAC', '01 So What.flac'],
           f'the ticked Name reverses: Z-A inside each group ({m.fs.get(SORT)}, {m.rows()})')
    m.card(2); expect(m.fs[SORT] == b'0\n' and m.rows() == before, 'and back')
    m.mtimes.update({f'/mnt/mmc/Music/{n}': t for n, t in (('01 So What.flac', 1), ('02 Freddie Freeloader.FLAC', 3), ('03 Blue in Green.flac', 2), ('Mix.m3u8', 0), ('Kind of Blue', 0))})
    m.card(3)
    expect(m.fs[SORT] == b'1\n' and m.rows()[1:4] == ['02 Freddie Freeloader.FLAC', '03 Blue in Green.flac', '01 So What.flac'], f'Date Modified, newest first ({m.rows()})')
    m.card(4); expect(m.fs[SORT] == b'2\n', 'Type')
    m.back(); expect(m.fs[SORT] == b'2\n' and 'Music' in m.rows(), 'one order for every level')
    m = music(); m.card(1)
    expect(b'/mnt/mmc/Music' in b''.join(v for k, v in m.fs.items() if 'pin' in k), 'Pin Folder pins the folder listed')
    m = lv_folders(); m.tap_at(237, 25); m.tick(30); calls = m.tap_at(280, CARD + 25); m.tick(5)
    expect(SORT not in m.fs and ('window_open', 'm1plus_folders') not in calls, 'no card at the root')

def folders_select_tests(ctx):
    """LVGL Folders: select mode, its Add and Delete."""
    expect = ctx.expect
    m = music(); seen = m.card(0)
    expect(selected(m) == (1, 'Select Items') and ('window_open', 'm1plus_folders') not in seen, f'Select: marks on this page ({selected(m)})')
    one, two = '01 So What.flac', '02 Freddie Freeloader.FLAC'
    tap(m, 150, m.row_y(one)); expect(selected(m)[1] == '1 Selected' and not m.played, f'a tap marks ({selected(m)})')
    tap(m, O['SG_SELALL_R'] - 30, 25); expect(selected(m)[1] == '4 Selected', f'Select All: folders and audio files, not the playlist file ({selected(m)})')
    tap(m, 30, 25); expect(selected(m) == (0, None) and m.path == '/mnt/mmc/Music', 'the x leaves the mode, not the level')
    m.card(0); tap(m, 150, m.row_y(one)); tap(m, 150, m.row_y(two))
    at = sum(1 << m.shown.index(r) for r in m.recs() if m.read_cstr(m.word(r + O['REC_NAME'])) in (one, two))
    count = len(m.shown)
    m.pk_calls.clear(); tool(m, 0)
    expect(m.pk_calls and m.pk_calls[-1][:3] == (1, count, at.to_bytes((count + 7) // 8, 'little')), f'Add: class 1, the marked records ({m.pk_calls})')
    m = music(); m.card(0); tap(m, 150, m.row_y(one))
    m.u.mem_map(WIN, 0x1000); m.confirm_yes = True
    calls = tool(m, 1)
    bd = [c for c in calls if c[0] == 'batch_delete_file']
    expect(bd and bd[0][1] == 1 and len(bd[0][6]) == 1, f'Delete: asked, then batch_delete_file, class 1 ({bd})')
    expect(selected(m) == (0, None), 'and the mode ends')
    # Multi-select delete preserves scroll position (clamped to the new end)
    FOL.TREE['/mnt/mmc/Many'] = [(T_FILE, f'f{i:02d}.flac') for i in range(30)]
    old = FOL.TREE['/mnt/mmc']; FOL.TREE['/mnt/mmc'] = old + [(T_DIR, 'Many')]
    try:
        m = lv_folders(); m.tap_row('SD'); m.tap_row('Many')
        for _ in range(2):
            m.point('down', 150, 400); m.tick(); m.point('move', 150, 250); m.tick(); m.point('move', 150, 100); m.tick(20); m.point('up', 150, 100); m.settle()
        m.tick(60); off = m.call(PSYMS['lvl_off'], count=10000)
        expect(off > 200, f'Many scrolled down ({off})')
        m.card(0); tap(m, 150, 220)
        m.u.mem_map(WIN, 0x1000); m.confirm_yes = True
        tool(m, 1)
        after = m.call(PSYMS['lvl_off'], count=10000)
        expect(selected(m) == (0, None) and after == off,
               f'multi-select delete preserves scroll offset ({after} vs {off})')
    finally:
        FOL.TREE['/mnt/mmc'] = old; del FOL.TREE['/mnt/mmc/Many']

def folders_m3u_tests(ctx):
    expect = ctx.expect
    key = '/mnt/mmc/Music/Mix.m3u8'
    FOL.TREE[key] = [(T_FILE, 'one.flac'), (T_FILE, 'two.flac')]
    try:
        m = music()
        m.u.mem_write(pod.DATA['FOLDER_M3U'][0], b'\1')
        m.tap_row('Mix.m3u8'); m.calls = []
        expect(m.rows() == ['one.flac', 'two.flac'], f'a playlist file\'s tracks, in the file\'s order ({m.rows()})')
        calls = m.tap_at(237, 25)
        for _ in range(5): m.tick(); calls += m.calls
        expect(selected(m)[0] == 1 and SORT not in m.fs, 'the navbar has Select where the "..." was')
    finally:
        del FOL.TREE[key]

def folders_sheet_tests(ctx):
    expect = ctx.expect
    m = music()
    for r in (r for d in m.deques.values() for r in d if r and m.read_cstr(m.word(r + O['REC_NAME'])) == '02 Freddie Freeloader.FLAC'):   # (stock's folder records have no tags)
        for field in ('REC_ALBUM', 'REC_ARTIST'): m.setword(r + O[field], m.cstr(''))
    m.hold('02 Freddie Freeloader.FLAC')
    expect(m.words() == ['Add to Playlist', 'Favorite', 'Play Next', 'Play After'], f'held on a file: the track sheet ({m.words()})')
    calls = m.sheet('Play Next')
    expect(len(m.up_calls) == 1 and m.read_cstr(m.word(m.up_calls[0][0][0] + O['REC_NAME'])) == '02 Freddie Freeloader.FLAC' and 'loadSongList' not in names(calls), 'Play Next queues the held file; the release played nothing')
    m.hold('01 So What.flac'); m.sheet('Add to Playlist')
    expect(m.pk_calls[-1][:3] == (1, 5, bytes([1 << 1])), f'Add to Playlist: class 1, that record alone ({m.pk_calls})')
    m.fg()
    expect(m.rows()[0] == 'Kind of Blue', 'back from the picker: the level is read again')
    m.hold('Kind of Blue')
    expect(m.words() == ['Play', 'Shuffle', 'Pin Folder', 'Add to Playlist', 'Play Next', 'Play After'], f'held on a folder: its six rows ({m.words()})')
    calls = m.sheet('Play Next')
    expect(('toolsLoadDirectory', '/mnt/mmc/Music/Kind of Blue') in calls and len(m.up_calls) == 2 and m.path == '/mnt/mmc/Music', 'Play Next: its direct files; the page stays')
    m.hold('Kind of Blue'); calls = m.sheet('Play')
    expect(m.path == '/mnt/mmc/Music/Kind of Blue' and ('loadSongList', 'a.flac', 0, 1) in calls, f'Play: the page goes into the folder and plays ({[c for c in calls if c[0] == "loadSongList"]})')
    m = music(); m.hold('Mix.m3u8')
    expect(not menu(m) and m.path == '/mnt/mmc/Music/Mix.m3u8', f'a playlist file has no sheet: the release enters it ({m.path})')
    m = lv_folders(); m.point('down', 150, m.row_y('SD')); m.tick(50); m.point('up', 150, m.row_y('SD')); m.tick(30)
    expect(m.path == '/mnt/mmc', 'a storage has none either: a long press enters it as a tap')

def folders_park_tests(ctx):
    expect = ctx.expect
    def above(m):
        m.windows['m1plus_lvgl'] = LVS.OVER
        r = m.call(PSYMS['lvradio_open'], count=BIG)
        if not r: m.top_main = LVS.OVER
        return r
    def leave(m):
        fn, cx = m.bound[(LVS.OVER, O['EVT_DESTROY'])]; m.call(fn, a0=cx, a1=0, count=BIG); m.top_main = WIN
    m = music()
    expect(above(m) == 0, 'below the root too a page opens over this one'); at = m.rows(); m.tick(30); leave(m); m.tick(30); m.settle(); expect(m.rows() == at, f'which is back in its folder ({at}, {m.rows()})')
    m = lv_folders()
    expect(above(m) == 0, 'at the root one does'); m.tick(30)
    m.showlist = []; leave(m); m.tick(30); m.settle()
    expect(m.rows() == ['SD', 'OTG', 'CD Library'], 'and the page is back as it was')
    m.destroy()
    expect(not m.bitmaps, 'closed: the bitmaps are freed')
    m = music(); m.f_list(); m.settle(); m.tick(40)
    expect(m.rows()[0] == 'Kind of Blue', 'a list another query replaced is read again')
    m.destroy()
    left = [n for n in m.owned.values() if n != 65536]   # (the favourites' set stays, patch/favset.c)
    expect(not left, f'a closed page frees every block ({left})')

def folders_pin_tests(ctx):
    expect = ctx.expect
    def world():
        m = lv_folders(open_it=False)
        m.dirs.update(FOL.TREE); m.dirs.add('/mnt/mmc'); m.present.add('/tmp/mmc_add')
        m.present.update(f'/mnt/mmc/Music/{e[1]}' for e in FOL.TREE['/mnt/mmc/Music'] if e[0] == T_FILE)
        return m
    def pin(path):
        m = world()
        m.calls = []
        r = m.call(PSYMS['folders_open_pin'], a0=m.cstr(path), count=BIG)
        return m, r, list(m.calls)
    m, r, calls = pin('/mnt/mmc/Music')
    expect(r == 0 and ('window_open', 'm1plus_lvgl') in calls and m.path == '/mnt/mmc/Music', f'a pin opens the LVGL page at its folder ({r}, {m.path})')
    m.settle()
    calls = m.back()
    expect('navigator_back' in names(calls) and m.layer == 0, f'Back at that level leaves to Home with the stock state cleared ({m.layer})')
    m, r, _ = pin('/mnt/mmc/Music'); m.settle()
    m.calls = []
    n = m.alloc(4)
    d = m.call(PSYMS['folders_pin_files'], a0=m.cstr('/mnt/mmc/Music/Kind of Blue'), a1=n, count=BIG)
    expect(d and m.s32(n) == 1 and 'folder_reload' in names(m.calls), 'folders_pin_files with the page open reads the level again')
    m.settle()
    expect(m.rows()[0] == 'Kind of Blue', 'which stands')
    m = world(); m.calls = []
    r = m.call(PSYMS['folders_play_pin'], a0=m.cstr('/mnt/mmc/Music'), a1=0, count=BIG)
    calls = list(m.calls)
    for _ in range(150): m.tick(); calls += m.calls
    expect(r == 0 and ('loadSongList', '01 So What.flac', 0, 1) in calls, f'folders_play_pin plays the folder in order ({r}, {[c for c in calls if c[0] == "loadSongList"]})')

def folders_walk_tests(ctx):
    """A pin's way to its folder: the storage of the longest prefix, each component by the stock enter, and what cannot be reached."""
    expect = ctx.expect
    def go(path, fn='folders_open_pin', card=True, **tree):
        m = lv_folders(open_it=False)
        m.dirs.update(FOL.TREE); m.dirs.update({'/mnt/mmc', '/mnt/mmc/Music/Ghost/Deep', '/mnt/usb/Disk/Rock', '/mnt/other/a/b'})
        if card: m.present.add('/tmp/mmc_add')
        m.calls = []; r = m.call(PSYMS[fn], a0=m.cstr(path), a1=0, count=BIG); calls = list(m.calls); m.settle()
        said = [c[1] if isinstance(c[1], str) else m.read_cstr(c[1]) for c in calls if c[0] == 'toast']
        return m, r - (1 << 32) if r >> 31 else r, calls, said
    tree = {'/mnt/mmc/Ripper': [(T_DIR, 'Rock')], '/mnt/mmc/Ripper/Rock': [(T_FILE, 'r.flac')], '/mnt/mmc/' + 'L' * 200: [(T_FILE, 'l.flac')]}
    chain = ['/mnt/mmc' + '/a' * k for k in range(1, 71)]
    tree.update({d: [(T_DIR, 'a')] for d in chain[:-1]}); tree[chain[-1]] = [(T_FILE, 'a.flac')]
    old = FOL.TREE['/mnt/mmc']; FOL.TREE['/mnt/mmc'] = old + [(T_DIR, 'L' * 200), (T_DIR, 'a')]; FOL.TREE.update(tree)
    try:
        m, r, calls, said = go('/mnt/mmc/Ripper/Rock')
        expect(r == 0 and m.path == '/mnt/mmc/Ripper/Rock' and m.layer == 3 and not said, f'CD Library is the storage of a path under it, not SD ({m.path}, {m.layer})')
        m, r, calls, said = go('/mnt/mmc/' + 'L' * 200); expect(r == 0 and m.layer == 3 and not said, f'a 200 byte name ({m.layer}, {said})')
        m, r, calls, said = go(chain[-1]); expect(r == 0 and m.layer == 72, f'70 levels ({m.layer})')
        calls = m.back(); expect(m.layer == 0 and names(calls).count('folder_back') == 72 and 'navigator_back' in names(calls), 'Back there clears every level and leaves')
    finally:
        FOL.TREE['/mnt/mmc'] = old
        for d in tree: del FOL.TREE[d]
    for what, path, card in (('gone', '/mnt/mmc/Gone/Deeper', True), ('the card out', '/mnt/mmc/Music', False)):
        for fn in ('folders_open_pin', 'folders_play_pin'):
            m, r, calls, said = go(path, fn, card); expect(r == -1 and not {'window_open', 'folder_enter', 'loadSongList'} & set(names(calls)) and not said, f'{what}, {fn}: -1 and no window')
    for path, says, layer in (('/mnt/mmc/Music/Ghost/Deep', 'Not found', 3), ('/mnt/usb/Disk/Rock', 'msg_nototg', 1), ('/mnt/other/a/b', 'Not found', 1), ('/mnt/mmc/Blank', 'No music in this folder', 2)):
        m, r, calls, said = go(path); expect(r == 0 and said == [says] and m.layer == layer, f'{path}: {says!r}, the page stays on the deepest level ({said}, {m.layer})')
    m, r, calls, said = go('/mnt/mmc/Music/Ghost/Deep'); calls = m.back()
    expect(names(calls).count('folder_back') == 1 and 'navigator_back' not in names(calls), 'and Back is one level up there')
    m, r, calls, said = go('/mnt/mmc/Podcasts', 'folders_play_pin'); expect(r == 0 and said == ['No music in this folder'] and 'loadSongList' not in names(calls), f'no direct file to play: it says so ({said})')

def folders_cover_tests(ctx):
    expect = ctx.expect
    m = lv_folders(flag=1)
    m.tap_row('SD'); m.tick(60); m.settle()
    y = m.row_y('Music') - 26
    pix = FOL.PIX['Kind of Blue']
    expect(m.px(28, y + 26) == pix and m.px(8, y + 6) != pix, f'a folder shows a 40 px cover at x 8, corners cut ({m.px(28, y + 26):x})')
    q = [s for s in m.queries if 'where fileurl' in s]
    expect(len(q) == 1, f'one batch prefix query for the whole directory ({len(q)}, {q})')
    # Enter Music (mix of subfolder + files): one batch query covers both subfolder and files, re-sort adds zero queries
    m.queries = []
    m.tap_row('Music'); m.tick(60); m.settle()
    q2 = [s for s in m.queries if 'where fileurl' in s]
    yf = m.row_y('01 So What.flac') - 26
    yd = m.row_y('Kind of Blue') - 26
    expect(len(q2) == 1 and m.px(28, yf + 26) == pix and m.px(28, yd + 26) == pix,
           f'subfolder and files both get covers from one batch query ({len(q2)}, file={m.px(28, yf + 26):x}, dir={m.px(28, yd + 26):x})')
    m.queries = []
    m.card(2); m.tick(20); m.settle()   # reverse Name sort in same directory
    expect(not [s for s in m.queries if 'where fileurl' in s], 're-sorting the same directory reuses the batch cover map')
    m.destroy()
    left = [n for n in m.owned.values() if n != 65536]
    expect(not left, f'folders cover teardown frees every block ({left})')
    # Regression P1 (folders.c): 64-album folder must not fopen cover files for off-screen rows during batch query
    many_dirs = [(T_DIR, f'Alb{i:03d}') for i in range(64)]
    many_lib = [(f'/mnt/mmc/Many/Alb{i:03d}/01.flac', 'Art', f'ManyAlb{i:03d}') for i in range(64)]
    old_sd = FOL.TREE['/mnt/mmc']
    FOL.TREE['/mnt/mmc'] = old_sd + [(T_DIR, 'Many')]
    FOL.TREE['/mnt/mmc/Many'] = many_dirs
    for i in range(64):
        FOL.PIX[f'ManyAlb{i:03d}'] = 0xff200000 | (i * 3)
    try:
        mm = lv_folders(flag=1, lib=FOL.LIB + many_lib, covered={**FOL.COVERED, **{f'ManyAlb{i:03d}': 'Art' for i in range(64)}})
        mm.tap_row('SD'); mm.tick(5)
        mm.queries = []
        mm.xstats = []
        mm.fopens = []
        mm.tap_row('Many')
        q_many = [s for s in mm.queries if 'where fileurl' in s]
        cov_stats = {p for p in mm.xstats if '/.m1plus/covers/' in p}
        expect(len(q_many) == 1 and 1 <= len(cov_stats) <= 18,
               f'64-album folder runs 1 SQL query and defers cover stats to visible/lookahead rows (q={len(q_many)}, distinct_stats={len(cov_stats)})')
        mm.destroy()
    finally:
        FOL.TREE['/mnt/mmc'] = old_sd
        FOL.TREE.pop('/mnt/mmc/Many', None)
        for i in range(64):
            FOL.PIX.pop(f'ManyAlb{i:03d}', None)
    # Regression P2 (lvfolders.c): entering a child dir that reuses deque handle, count & first-record address drops parent cache
    old_sd2 = FOL.TREE['/mnt/mmc']
    FOL.TREE['/mnt/mmc'] = old_sd2 + [(T_DIR, 'Parent')]
    FOL.TREE['/mnt/mmc/Parent'] = [(T_DIR, 'Alpha'), (T_DIR, 'DirA')]
    FOL.TREE['/mnt/mmc/Parent/Alpha'] = [(T_FILE, 'x.flac')]
    FOL.TREE['/mnt/mmc/Parent/DirA'] = [(T_FILE, 'a.flac'), (T_FILE, 'b.flac')]
    alias_lib = [
        ('/mnt/mmc/Parent/Alpha/x.flac', 'Art', 'ParentAlb'),
        ('/mnt/mmc/Parent/DirA/a.flac', 'Art', 'ChildAlb'),
    ]
    FOL.PIX['ParentAlb'], FOL.PIX['ChildAlb'] = 0xffaa1122, 0xff22bb44
    try:
        ma = lv_folders(flag=1, lib=FOL.LIB + alias_lib, covered={**FOL.COVERED, 'ParentAlb': 'Art', 'ChildAlb': 'Art'})
        ma.tap_row('SD'); ma.tick(5)
        ma.tap_row('Parent'); ma.tick(5)
        parent_rec0 = ma.shown[0]
        orig_flist = ma.f_list
        def alias_flist():
            if ma.path == '/mnt/mmc/Parent/DirA':
                # Reuse exact same deque handle, count=2, and first record address parent_rec0
                ma.setword(parent_rec0 + O['REC_TYPE'], T_FILE)
                ma.setword(parent_rec0 + O['REC_NAME'], ma.cstr('a.flac'))
                ma.setword(parent_rec0 + O['REC_PATH'], ma.cstr('/mnt/mmc/Parent/DirA/a.flac'))
                rec1 = ma.record(path='/mnt/mmc/Parent/DirA/b.flac', name='b.flac')
                ma.setword(rec1 + O['REC_TYPE'], T_FILE)
                ma.shown = [parent_rec0, rec1]
                ma.deques[ma.shown_h] = ma.shown
                ma.setword(FOL.SHOWLIST, ma.shown_h)
                ma.setword(FOL.LAYER, ma.layer)
                return
            orig_flist()
        ma.f_list = alias_flist
        ma.queries = []
        ma.tap_row('DirA'); ma.tick(10)
        q_child = [s for s in ma.queries if 'where fileurl' in s]
        yc = ma.row_y('a.flac') - 26
        expect(len(q_child) == 1 and ma.px(28, yc + 26) == FOL.PIX['ChildAlb'],
               f'entering child dir with aliased deque/first/count resets cover cache (q={len(q_child)}, px={ma.px(28, yc + 26):x})')
        ma.destroy()
    finally:
        FOL.TREE['/mnt/mmc'] = old_sd2
        FOL.TREE.pop('/mnt/mmc/Parent', None)
        FOL.TREE.pop('/mnt/mmc/Parent/Alpha', None)
        FOL.TREE.pop('/mnt/mmc/Parent/DirA', None)
        FOL.PIX.pop('ParentAlb', None)
        FOL.PIX.pop('ChildAlb', None)
    m = lv_folders(flag=0); m.tap_row('SD'); m.tick(20)
    expect(not [s for s in m.__dict__.get('queries', []) if 'where fileurl' in s], 'the switch off: the library is never asked')

def queued(**kw):
    """The Queue up over Now Playing, the album's second track playing: rows 0.. are tracks 3.. of the album."""
    m = playing(**kw)
    m.install_libcstl()
    m.tap_at(288, 420); m.settle(); m.tick(60)
    m.did.clear()
    return m

def qrow(i, off=0): return 182 + i * ROW + ROW // 2 - off

def qup(m): return m.call(PSYMS['lyq_up'], count=1000)
def qpaths(m): return [m.read_cstr(m.word(r + O['REC_PATH'])) for r in m.deques[m.word(pod.DATA['PLAY_QUEUE'][0])]]
def qn(m): return len(qpaths(m)) - m.play_pos - 1

def qfirst(m):
    """The first row in view."""
    p = m.alloc(8); m.call(PSYMS['lyq_window'], a0=p, a1=p + 4, count=100000); return m.word(p)
def played_at(m): return [c[1] for c in m.calls if c[0] == 'start_playqueue']

def queue_blank_tests(ctx):
    """A space other than U+0020 in a title (U+3000 between a Japanese title and its subtitle) is room, not LVGL's box for a missing glyph."""
    m = playing(); m.install_libcstl()
    rec = m.deques[m.word(pod.DATA['PLAY_QUEUE'][0])][m.play_pos + 1]
    def ink(title):
        """The title's inked columns, from its first pixel's."""
        m.setword(rec + O['REC_TITLE'], m.cstr(title))
        m.tap_at(288, 420); m.settle(); m.tick(60)
        f, y0, x0 = m.frame(), qrow(0) - ROW // 2 + O['LIST_TITLE_Y'], O['LIST_TEXT_X']
        m.tap_at(160, 12); m.settle()
        return [x - x0 for x in range(x0, x0 + 60) if any(min(f[(y * W + x) * 4:(y * W + x) * 4 + 3]) > 200 for y in range(y0, y0 + O['LIST_TITLE_H']))]
    for ch, adv in ((0x3000, 17), (0xa0, 9), (0x2009, 9)):   # (the stub's advance + 1)
        got, want = ink('A' + chr(ch) + 'B'), [*range(1, 7), *range(10 + adv, 16 + adv)]
        ctx.expect(got == want, f'U+{ch:04X} in a queue title draws nothing and keeps its width ({got})')
    got = ink('A\ufffdB')   # (LVGL's box: half a line wide, from A's advance on)
    ctx.expect(got == [*range(1, 7), *range(9, 21), *range(22, 28)], f'a character the font lacks still has its box ({got})')

def queue_open_tests(ctx):
    """The queue button: a layer over Now Playing on its blurred ground with a top grabber; no window."""
    expect = ctx.expect
    m = playing(); under = m.frame(); calls = m.tap_at(288, 420); m.tick(2); early = m.frame()
    while m.moving(): m.tick(); calls += m.calls
    m.tick(60)
    expect(qup(m) == 1 and not [c for c in calls if c[0] == 'window_open'], f'the queue button opens a layer: no window, not the stock-drawn page ({m.names()})')
    expect(early != under and early != m.frame(), 'it rises over the page')
    bg = m.px(3, 300)
    expect(bg != rgba(0, 0, 0), f'reuses blurred cover ground ({bg:x})')
    expect(m.px(30, qrow(0)) != bg, 'the rows have covers')
    m.areas = []; quiet = 0
    for _ in range(10): m.tick(); quiet += not m.areas
    expect(quiet >= 9 and not m.moving(), f'at rest it draws nothing ({quiet})')
    m.tap_at(160, 12); m.settle()
    expect(qup(m) == 0 and m.up() == 1 and m.frame() == under, 'tapping the top grabber takes it down to Now Playing')
    m.tap_at(288, 420); m.settle(); m.point('down', 160, 12); m.tick()
    for y in range(40, 340, 30): m.point('move', 160, y); m.tick()
    m.point('up', 160, 340); m.settle()
    expect(qup(m) == 0 and m.up() == 1, 'pulling down from the top grabber takes it down too')
    m = queued(); m.destroy()
    expect(list(m.owned.values()) == [65536] and not m.bitmaps, f'every block is freed with the page up ({list(m.owned.values())})')
    m = queued(); m.tap_at(160, 12); m.settle(); m.tick(60); m.destroy()
    expect(list(m.owned.values()) == [65536] and not m.bitmaps, f'and after it closed ({list(m.owned.values())})')
    # C12a: tapping header cover/title closes Queue back to Now Playing; A4: tap works once open spring reaches p >= 0.97
    m = playing(); m.tap_at(288, 420)
    while m.call(PSYMS['lyq_shown'], count=1000) < 248: m.tick(1)
    m.tap_at(120, 48); m.settle()
    expect(qup(m) == 0 and m.up() == 1, 'tapping header cover/title near end of open spring (p >= 0.97) closes Queue')
    m.destroy()
    # Opening Queue from Page 2 (Lyrics): the cover grows from its place there into the rows' column, and goes back
    m = playing(); m.swipe(280, 40, 200); m.settle(); m.tick(10)
    def _cov_box(fb):
        bg = fb[(10 * W + 10) * 4:(10 * W + 10) * 4 + 3]
        xs, ys = [], []
        for y in range(20, 84):
            for x in range(4, 70):
                o = (y * W + x) * 4
                if sum(abs(fb[o + k] - bg[k]) for k in range(3)) > 60:
                    xs.append(x); ys.append(y)
        return (min(xs), max(xs), min(ys), max(ys)) if xs else None
    p2 = m.frame(); p2_box = _cov_box(p2)
    m.tap_at(288, 420); m.tick(4); mid_box = _cov_box(m.frame())
    m.settle(); m.tick(10); rest_box = _cov_box(m.frame())
    x0, side = O['LIST_ART_X'], O['LIST_ART']
    expect(p2_box[0] == 28, f'the lyrics page has its small cover ({p2_box})')
    expect(rest_box == (x0, x0 + side - 1, 28, 28 + side - 1), f"the playing track's cover has a row's size and column ({rest_box})")
    expect(x0 < mid_box[0] < 28, f'on its way between the two ({mid_box})')
    m.tap_at(160, 12); m.settle(); m.tick(10)
    expect(m.frame() == p2, 'and closing it gives the lyrics page back')
    m.destroy()
    # Up Next scrolled: the "Queue" line stays under the grabber, takes Clear, and pulls the page down
    m = queued(tracks=40); m.drag(400, 120, 10, hold=8); m.settle(); m.tick(60)
    off = m.call(PSYMS['lyq_off'], count=10000); band = lambda fb: fb[W * 26 * 4:W * 60 * 4]
    stuck = band(m.frame()); m.drag(400, 250, 10, hold=8); m.settle(); m.tick(60)
    expect(off > 122 and m.call(PSYMS['lyq_off'], count=10000) > off and band(m.frame()) == stuck, f'the line stays while the rows go under it ({off})')
    pos = m.play_pos; m.tap_at(100, 45); m.settle(); m.tick(10)
    expect(m.play_pos == pos and qup(m) == 1, 'a tap on it does not reach the row under it')
    m.point('down', 100, 45); m.tick()
    for y in range(60, 340, 30): m.point('move', 100, y); m.tick()
    m.point('up', 100, 340); m.settle()
    expect(qup(m) == 0 and m.up() == 1, 'pulling the line down closes the Queue from anywhere in the list')
    m.tap_at(288, 420); m.settle(); m.tick(60); m.drag(400, 120, 10, hold=8); m.settle(); m.tick(60)
    right = O['QP_CLEAR_X'] + O['QP_CLEAR_W']
    before = qpaths(m)
    m.point('down', right - 1, 45); m.tick(3); m.point('up', right + 5, 45); m.settle()
    expect(qpaths(m) == before, 'releasing past the right edge of sticky Clear cancels the tap')
    m.tap_at(290, 45); m.settle(); m.tick(10)
    expect(qn(m) == 0, 'its Clear works there')
    m.destroy()
    # Stationary burst cover decode: Queue loads multiple distinct visible album covers in one tick
    mb = playing(tracks=16)
    for idx, rec in enumerate(mb.songs):
        al = f'BurstAlb{idx}'; ar = f'BurstArt{idx}'
        mb.setword(rec + O['REC_ALBUM'], mb.cstr(al))
        mb.setword(rec + O['REC_ARTIST'], mb.cstr(ar))
        k = mb.call(PSYMS['cc_album_key'], a0=rec, count=100000)
        p = art_file(k)
        mb.present.add(p); mb.files[p] = 1024
        mb.images['file://' + p] = (ART, ART, art(idx + 1))
    mb.play(mb.songs, 1)
    mb.tap_at(288, 420); mb.settle(); mb.tick(10)
    # Advance to track 7 while Queue is open & stationary -> 6 new visible Up Next rows burst-decode in one tick
    mb.play_pos = 7; mb.us += 600000
    mb.calls = []
    mb.call(PSYMS['lvk_work'], count=BIG)
    decoded = [c for c in mb.calls if c[0] == 'widget_load_image']
    expect(len(decoded) >= 4, f'stationary Queue bursts multiple visible covers in one tick ({len(decoded)})')
    mb.destroy()
    # The Queue line travels with the list until it reaches the grabber at offset 122.
    for off in (90, 122):
        m = queued()
        m.call(PSYMS['lyq_stand'], a0=off, count=BIG); m.tick(60)
        y = 148 - off + O['QP_HEAD_H'] // 2
        m.drag(y, y + 250, 10, x=100); m.settle()
        expect(qup(m) == 0 and m.up() == 1, f'pulling the visible Queue line closes the page at offset {off}')
        m.destroy()
    # Uncached playing track: Queue header falls back to Now Playing's /tmp cover once parsed, waits while busy, ignores stale parsed path
    mt = playing()
    rec0 = mt.songs[0]
    k0 = mt.call(PSYMS['cc_album_key'], a0=rec0, count=100000)
    mt.present.discard(art_file(k0)); mt.files.pop(art_file(k0), None)
    mt.reports(0, (220, 30, 30))
    mt.tap_at(288, 420); mt.settle(); mt.tick(10)
    hx, hy = O['LIST_ART_X'] + O['LIST_ART'] // 2, 28 + O['LIST_ART'] // 2
    p_hit = mt.px(hx, hy)
    expect((p_hit & 0xff) > 180 and ((p_hit >> 8) & 0xff) < 60, f'uncached playing track uses /tmp cover in Queue header ({p_hit:#x})')
    mt.tap_at(160, 12); mt.settle()
    # Stale COVER_PARSED (another track) must not bleed into Queue header
    mt.parsed(1)
    mt.tap_at(288, 420); mt.settle(); mt.tick(10)
    p_stale = mt.px(hx, hy)
    expect((p_stale & 0xff) < 120, f'stale /tmp cover for another path is not shown in Queue header ({p_stale:#x})')
    mt.tap_at(160, 12); mt.settle()
    # Busy while opening: waits and updates header cover once demo finishes parsing
    mt.setword(pod.DATA['COVER_SRC'][0], O['COVER_SRC_BUSY'])
    mt.tap_at(288, 420); mt.settle(); mt.tick(10)
    p_busy = mt.px(hx, hy)
    mt.setword(pod.DATA['COVER_SRC'][0], O['COVER_SRC_FOLDER']); mt.parsed(0)
    mt.us += 600000; mt.call(PSYMS['lvk_work'], count=BIG); mt.tick(5)
    p_done = mt.px(hx, hy)
    expect((p_busy & 0xff) < 120 and (p_done & 0xff) > 180, f'busy header cover retries once parsed ({p_busy:#x} -> {p_done:#x})')
    mt.destroy()

def queue_use_tests(ctx):
    """A row plays, Shuffle, Repeat, Clear, the held row's sheet, the player moving on."""
    expect = ctx.expect
    m = queued(); n = qn(m); expect(n == 10, f'Up Next is what follows the playing track ({n})')
    def release_away(x, end, y):
        m.point('down', x, y); m.tick(3)
        m.point('up', end, y); m.tick(20)
    release_away(260, 100, 160)
    expect(qn(m) == n, 'a release away from Clear without a move sample keeps the queue')
    release_away(100, 235, qrow(2))
    expect(m.play_pos == 1 and qn(m) == n, 'a horizontal flick without a move sample does not play the row')
    release_away(O['QP_CLEAR_X'] + 2, O['QP_CLEAR_X'] - 2, 160)
    expect(qn(m) == n, 'even a short slip off the Clear button cancels the tap')
    m.tap_at(100, qrow(2)); m.settle(); m.tick(20)
    expect(m.play_pos == 4 and qn(m) == 7 and qup(m), f'a tap on a row plays it and the page stays ({m.play_pos}, {qn(m)})')
    m.tap_at(100, qrow(0) - 0); m.settle(); m.tick(20); expect(m.play_pos == 5, f'the next tap counts from the new place ({m.play_pos})')
    m.tap_at(237, 115); m.tick(10)
    expect(m.fs.get('/mnt/data/m1plus/playback-shuffle') in (None, b'0\n') and m.read_cstr(PSYMS['lvh_tst']) == 'Repeat All',
           f"the Repeat pill leaves Shuffle and toasts mode ({m.read_cstr(PSYMS['lvh_tst'])!r})")
    m = queued()
    m.point('down', 82, 115); m.tick(3); m.point('up', 82, 115); m.tick(2)
    row_box = lambda fb: b''.join(fb[(y * W + 16) * 4:(y * W + 180) * 4] for y in range(qrow(0) - 24, qrow(0) + 24))
    row_early = row_box(m.frame()); toast = m.read_cstr(PSYMS['lvh_tst'])
    m.tick(15)
    row_rest = row_box(m.frame())
    expect(row_early != row_rest and m.fs.get('/mnt/data/m1plus/playback-shuffle') == b'1\n' and toast == 'Shuffle On',
           f"the Shuffle pill turns it on, fades Up Next in and toasts ({toast!r})")
    m = queued(); before_clr = qpaths(m)
    cnt_box = lambda fb: b''.join(fb[(y * W + 75) * 4:(y * W + 150) * 4] for y in range(138, 168))
    cnt_with = cnt_box(m.frame())
    m.tap_at(260, 160); m.settle(); m.tick(10)
    expect(qn(m) == 0 and len(qpaths(m)) == 2 and cnt_box(m.frame()) != cnt_with,
           f'Clear takes what follows and clears the remaining count beside Queue ({qn(m)}, {len(qpaths(m))})')
    # Tap Undo inside floating toast -> restores cleared Up Next tracks in order
    m.point('down', 224, 28); m.tick(2); m.point('up', 224, 28); m.settle(); m.tick(10)
    expect(qn(m) == 10 and qpaths(m) == before_clr, f'Undo toast restores cleared queue ({qn(m)})')
    m.destroy()

    def undo(m):
        m.tick(10); m.tap_at(224, 28); m.settle(); m.tick(10)

    for replace in (False, True):
        m = queued(); m.tap_at(260, 160); m.tick(10)
        expect(m.call(PSYMS['pod_queue_undo_ready']), 'Clear has a live backup during Undo')
        if replace:
            m.call(PSYMS['lvh_toast'], a0=m.cstr('New message'), a1=1500, count=BIG)
        else:
            m.tick(6, us=900000)
        expect(qup(m) and not m.call(PSYMS['pod_queue_undo_ready']),
               'replacing or expiring the banner releases the backup while Queue stays open')
        m.destroy()

    m = queued(); m.tap_at(260, 160); m.tick(10); m.play_pos = 0
    undo(m)
    expect(len(qpaths(m)) == 2 and m.read_cstr(PSYMS['lvh_tst']) == 'Queue changed',
           'Undo explains why a change of play position cancelled the restore')
    m.destroy()

    for pos in (2, 0):
        m = queued(); before = qpaths(m)
        m.point('down', 260, 160); m.tick(3); m.play_pos = pos
        m.point('up', 260, 160); m.tick(3)
        expect(qpaths(m) == before[:pos + 1], f'Clear uses the live position {pos}')
        undo(m)
        expect(qpaths(m) == before and m.play_pos == pos, f'Undo restores just the tail removed at {pos}')
        m.destroy()

    m = queued(); m.tap_at(260, 160)
    pq = pod.DATA['PLAY_QUEUE'][0]; old = m.word(pq)
    replacement = m.new_deque([m.record(title=str(i), path=f'/mnt/mmc/new/{i}.flac') for i in range(2)])
    m.call(PSYMS['sh_load_playlist'], a0=replacement, a1=1, a2=0xf001, count=BIG)
    # Stock can refill the same deque in place. Keep even the first slot's address.
    for dst, src in zip(m.deques[old], m.deques[m.word(pq)]):
        m.u.mem_write(dst, bytes(m.u.mem_read(src, O['REC_SIZE'])))
    m.setword(pq, old); current = qpaths(m)
    m.call(PSYMS['lvk_undo_run'], count=BIG)
    expect(qpaths(m) == current and m.play_pos == 1, 'Undo ignores a same-size replacement in the same deque')
    m.destroy()

    for single in (False, True):
        m = queued(); rows = m.deques[m.word(pq)]
        rows[-1] = m.record(title='Repeated track', path=qpaths(m)[2])
        before = qpaths(m)
        m.tap_at(82, 115); m.tick(90); shuffled = qpaths(m)
        if single:
            m.point('down', 120, qrow(1)); m.tick(45); m.point('up', 120, qrow(1)); m.tick(20)
            pick(m, 'Remove from Queue'); m.settle()
        else:
            m.tap_at(260, 160)
        expect(qpaths(m) == (shuffled[:2] + shuffled[3:] if single else shuffled[:1]), 'edit removes the shuffled rows')
        undo(m)
        expect(shuffled != before and qpaths(m) == shuffled and m.play_pos == 0, 'Undo restores shuffled order and playing track')
        m.tap_at(82, 115); m.tick(30)
        expect(qpaths(m) == before and m.play_pos == 1 and not m.call(PSYMS['pod_shuffle_on'], count=BIG),
               f'Shuffle off follows the playing track after {"Remove" if single else "Clear"} and Undo')
        m.destroy()
    m = queued(); before = qpaths(m); m.point('down', 120, qrow(1)); m.tick(45); m.point('up', 120, qrow(1)); m.tick(20)
    expect(menu(m) == ['Go to Album', 'Go to Artist', 'Add to Playlist', 'Favorite', 'Play Next', 'Play After', 'Remove from Queue'],
           f'a held row has the full queue sheet ({menu(m)})')
    pick(m, 'Play Next'); m.settle(); m.tick(20); after = qpaths(m)
    expect(after[2] == before[3] and after[3] == before[2], f'Play Next moves it up ({after[2:4]})')
    # Up Next row Favorite toggles myfav live without playing (verify fav_rows, not just toast)
    fav_p = qpaths(m)[3]
    m.point('down', 120, qrow(1)); m.tick(45); m.point('up', 120, qrow(1)); m.tick(20)
    pick(m, 'Favorite'); m.settle(); m.tick(10)
    expect(any(r[1] == fav_p for r in m.fav_rows) and m.read_cstr(PSYMS['lvh_tst']) == 'Added to Favorites' and m.play_pos == 1,
           f'queue row Favorite adds track to myfav ({m.fav_rows}, {m.read_cstr(PSYMS["lvh_tst"])!r})')
    m.point('down', 120, qrow(1)); m.tick(45); m.point('up', 120, qrow(1)); m.tick(20)
    expect('Undo Favorite' in menu(m), f'favorited queue row sheet shows Undo Favorite ({menu(m)})')
    pick(m, 'Undo Favorite'); m.settle(); m.tick(10)
    expect(not any(r[1] == fav_p for r in m.fav_rows) and m.read_cstr(PSYMS['lvh_tst']) == 'Removed from Favorites',
           f'queue row Undo Favorite removes track from myfav ({m.fav_rows})')
    # Queue header Star toggles favorite on playing track, and "..." opens trimmed single-page basic sheet (no Display Mode)
    playing_p = qpaths(m)[1]
    m.tap_at(256, 48); m.settle(); m.tick(10)
    expect(any(r[1] == playing_p for r in m.fav_rows),
           f'Queue header Star adds playing track to favorites ({m.fav_rows})')
    m.tap_at(256, 48); m.settle(); m.tick(10)
    expect(not any(r[1] == playing_p for r in m.fav_rows),
           f'Queue header Star toggles favorite off on second tap ({m.fav_rows})')
    m.tap_at(294, 48); m.settle(); m.tick(10)
    expect(menu(m) == ['Go to Album', 'Go to Artist', 'Add to Playlist'],
           f'Queue header "..." opens trimmed single-page basic sheet without Display Mode, Sleep Timer or Delete ({menu(m)})')
    m.tap_at(20, 20); m.settle(); m.tick(10)   # dismiss sheet
    # Up Next row Add to Playlist, Go to Album and Go to Artist (both found -> opens artist page, and missing -> Not found)
    def _hit(mach, sym):
        seen = []
        a = PSYMS[sym]
        mach.u.hook_add(UC_HOOK_CODE, lambda *_: seen.append(1), begin=a, end=a)
        return seen
    seen_pick = _hit(m, 'picker_open_rec')
    m.point('down', 120, qrow(1)); m.tick(45); m.point('up', 120, qrow(1)); m.tick(20)
    pick(m, 'Add to Playlist'); m.tick(4)
    expect(bool(seen_pick), 'queue row Add to Playlist opens playlist picker')
    m = queued(); seen_alb = _hit(m, 'cc_open_album')
    m.point('down', 120, qrow(1)); m.tick(45); m.point('up', 120, qrow(1)); m.tick(20)
    pick(m, 'Go to Album'); m.tick(4)
    expect(bool(seen_alb), 'queue row Go to Album opens album page')
    m = queued(); seen_art_open = _hit(m, 'pm_artist_open')
    art_name = m.read_cstr(m.word(m.deques[m.word(pod.DATA['PLAY_QUEUE'][0])][3] + O['REC_ARTIST']))
    m.class_lists[O['CLASS_ARTISTS']] = [m.record(title=art_name, artist=art_name, rid=1)]
    m.point('down', 120, qrow(1)); m.tick(45); m.point('up', 120, qrow(1)); m.tick(20)
    pick(m, 'Go to Artist'); m.tick(4)
    expect(bool(seen_art_open) and m.read_cstr(PSYMS['lvh_tst']) != 'Not found',
           f'queue row Go to Artist opens artist page when artist exists ({seen_art_open}, {art_name!r})')
    m = queued(); seen_art = _hit(m, 'pm_goto_names')
    m.point('down', 120, qrow(1)); m.tick(45); m.point('up', 120, qrow(1)); m.tick(20)
    pick(m, 'Go to Artist'); m.tick(4)
    expect(bool(seen_art) and m.read_cstr(PSYMS['lvh_tst']) == 'Not found',
           f'queue row Go to Artist calls pm_goto_names and toasts Not found when artist absent ({seen_art}, {m.read_cstr(PSYMS["lvh_tst"])!r})')
    # Server track Queue header Star syncs when sba_gen moves (e.g. rejected star reverts icon on next lvk_look)
    ms = playing(); ms.install_libcstl()
    srv_gen, srv_fav = [1], [1]
    ms.handlers[PSYMS['sba_rec_track']] = 'srv_rec_track'
    ms.handlers[PSYMS['sba_gen']] = 'srv_gen'
    ms.handlers[PSYMS['nd_row']] = 'srv_nd_row'
    orig_ms_hook = ms._hook
    def _srv_q_hook(u, address, size, ud):
        name = ms.handlers.get(address, '')
        if name == 'srv_rec_track':
            u.reg_write(UC_MIPS_REG_V0, ms.cstr('t1'))
            u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))
            return
        if name == 'srv_gen':
            u.reg_write(UC_MIPS_REG_V0, srv_gen[0])
            u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))
            return
        if name == 'srv_nd_row':
            outp = u.reg_read(UC_MIPS_REG_A2)
            u.mem_write(outp, bytes(20))
            ms.setword(outp + 12, srv_fav[0])
            u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))
            return
        return orig_ms_hook(u, address, size, ud)
    ms._hook = _srv_q_hook
    ms.tap_at(288, 420); ms.settle(); ms.tick(20)
    star_box = lambda fb: b''.join(fb[(y * W + 240) * 4:(y * W + 272) * 4] for y in range(28, 72))
    star_on = star_box(ms.frame())
    srv_fav[0] = 0; srv_gen[0] = 2
    ms.us += 600_000; ms.tick(6)
    star_reverted = star_box(ms.frame())
    expect(star_reverted != star_on, 'server track Queue header Star reverts when sba_gen moves with fav=0')
    ms.destroy()
    # Podcast Save button in Queue header & Now Playing toggles myfav and visually updates bookmark icon
    # (harness filters /mnt/mmc/podcasts/ out of select * from myfav just like pq_filter, so fs_has_rec would fail)
    mp = playing(); mp.install_libcstl()
    pq = mp.word(pod.DATA['PLAY_QUEUE'][0])
    pc_rec = mp.record(title='Ep 1', artist='Show', album='Show', path='/mnt/mmc/Podcasts/Show/ep1.mp3', rid=0x7302)
    mp.deques[pq] = [pc_rec]
    mp.play_pos = 0
    mp.tap_at(288, 420); mp.settle(); mp.tick(20)
    expect(qup(mp) == 1, 'Queue opens on podcast track')
    pod_off = star_box(mp.frame())
    mp.tap_at(256, 48); mp.tick(6)
    pod_on = star_box(mp.frame())
    expect(len(mp.fav_rows) == 1 and pod_on != pod_off,
           f'podcast Queue header Save toggles myfav and updates bookmark icon ({len(mp.fav_rows)})')
    mp.tap_at(256, 48); mp.tick(6)
    expect(len(mp.fav_rows) == 0 and star_box(mp.frame()) == pod_off,
           f'second tap on podcast Queue header Save unsaves and restores icon ({len(mp.fav_rows)})')
    mp.destroy()
    # Audiobook hides Queue header "..." (tapping its spot closes Queue via H_HEAD instead of opening a dead sheet)
    mb = playing(); mb.install_libcstl()
    pq = mb.word(pod.DATA['PLAY_QUEUE'][0])
    bk_rec = mb.record(title='Chapter 1', artist='Author', album='Novel', path='/mnt/mmc/Audiobooks/Novel/01.mp3', rid=0x7301)
    mb.deques[pq] = [bk_rec]
    mb.play_pos = 0
    mb.tap_at(288, 420); mb.settle(); mb.tick(20)
    expect(qup(mb) == 1, 'Queue opens on audiobook track')
    mb.tap_at(294, 48); mb.settle(); mb.tick(10)
    expect(not menu(mb) and qup(mb) == 0, f'audiobook hides Queue header "..." and tapping that spot closes Queue ({menu(mb)}, up={qup(mb)})')
    mb.destroy()
    m = queued()
    m.point('down', 120, qrow(1)); m.tick(45); m.point('up', 120, qrow(1)); m.tick(20); gone = qpaths(m)[3]
    pick(m, 'Remove from Queue'); m.settle(); m.tick(20)
    expect(gone not in qpaths(m) and qn(m) == 9, f'Remove takes it out ({qn(m)})')
    m.play_pos = 3; m.tick(80); m.tap_at(100, qrow(0)); m.settle(); m.tick(20)
    expect(m.play_pos == 4 and qup(m), f'the player moving on is followed: row 0 is the one after the new track ({m.play_pos})')
    m = queued(); m.swipe(160, 160, 1, y=300)
    m.drag(400, 100, 8); m.settle(); expect(qfirst(m) > 0, f'the list scrolls ({qfirst(m)})')

def queue_sort_tests(ctx):
    """A row's handle lifts it after an 80 ms hold (fast vertical drags scroll instead), the others make room, edge scrolls, drop moves once."""
    expect = ctx.expect
    m = queued(tracks=40); before = qpaths(m); h = 286
    # A3: fast vertical thumb-scroll UP starting on the handle scrolls the list without lifting or reordering
    m.point('down', h, qrow(2)); m.tick(1)
    for y in range(qrow(2) - 20, qrow(2) - 140, -24): m.point('move', h, y); m.tick(1)
    m.point('up', h, qrow(2) - 140); m.settle(); m.tick(10)
    expect(qfirst(m) > 0 and qpaths(m) == before, f'fast vertical drag on handle scrolls without lifting ({qfirst(m)})')
    # V2: at top with no History (off == 0), dragging a handle downward within 80 ms lifts & reorders instead of dismissing Queue
    m = queued(); before = qpaths(m)
    m.point('down', h, qrow(0)); m.tick(1)
    for y in range(qrow(0) + 16, qrow(2) + 1, 16): m.point('move', h, y); m.tick(1)
    m.point('up', h, qrow(2)); m.tick(); m.settle(); m.tick(10)
    expect(qup(m) == 1 and qpaths(m)[2:5] == [before[3], before[4], before[2]],
           f'V2: downward drag on handle at top with no History reorders instead of dismissing ({qup(m)}, {qpaths(m)[2:5]})')
    m = queued(); before = qpaths(m)
    rest0, rest2 = m.px(2, qrow(0)), m.px(2, qrow(2))
    m.point('down', h, qrow(0)); m.tick(6)
    expect(m.px(2, qrow(0)) != rest0, f'holding the handle 80 ms lifts the row ({m.px(2, qrow(0)):x} vs {rest0:x})')
    for y in range(qrow(0), qrow(2) + 1, 16): m.point('move', h, y); m.tick()
    m.tick(30)
    expect(m.px(2, qrow(2)) != rest2 and m.px(2, qrow(0)) == rest0 and qpaths(m) == before, 'it follows the finger, the queue untouched')
    m.point('up', h, qrow(2)); m.tick(); m.settle(); m.tick(10)
    after = qpaths(m)
    want = before[:2] + [before[3], before[4], before[2]] + before[5:]
    expect(after == want, f'the drop moves it there, once ({after[2:6]})')
    expect(m.px(2, qrow(2)) == rest2 and not m.moving(), 'and it settles into its place')
    m.point('down', h, qrow(1)); m.tick(6); m.point('up', h, qrow(1)); m.tick(20); m.settle()
    expect(qpaths(m) == after and not menu(m), 'let go where it was: nothing moves, nothing plays')
    m.point('down', h, qrow(1)); m.tick(45); expect(not menu(m), 'a hold on the handle opens no sheet'); m.point('up', h, qrow(1)); m.settle()
    # the edge
    m = queued(tracks=40); before = qpaths(m); m.point('down', h, qrow(0)); m.tick(6); m.point('move', h, 440); m.tick(60)
    first = qfirst(m); expect(first > 3, f'near the foot the list runs on ({first})')
    m.point('move', h, 225); m.tick(20); still = qfirst(m); m.tick(20); expect(qfirst(m) == still, 'away from the edge it stands')
    m.point('up', h, 225); m.tick(); m.settle()
    moved = qpaths(m); at = moved.index(before[2])
    expect(at > 5 and sorted(moved) == sorted(before) and moved[:2] == before[:2], f'the drop lands far down ({at})')
    m.point('down', h, qrow(0, 0)); m.tick(6); m.point('move', h, 30); m.tick(90); first = qfirst(m); m.point('up', h, 30); m.tick(); m.settle()
    expect(first == 0, f'and near the top it runs back ({first})')
    # the DLNA renderer: refused
    m = queued(); before = qpaths(m); m.setword(pod.DATA['DMR_SERVERFLAG'][0], 1); m.tick(60)
    m.point('down', h, qrow(0)); m.tick(6); m.point('move', h, qrow(3)); m.tick(20); m.point('up', h, qrow(3)); m.tick(20); m.settle()
    expect(qpaths(m) == before, 'refused: the row goes back')

def queue_swipe_tests(ctx):
    """A row swiped left past 96 px leaves and is removed once; short of it, or for a scroll, it stays."""
    expect = ctx.expect
    m = queued(); before = qpaths(m); y = qrow(1); bg = m.px(315, y - 28)
    m.point('down', 200, y); m.tick()
    for x in (180, 160, 140): m.point('move', x, y); m.tick()
    expect(m.px(315, y - 28) != bg and qpaths(m) == before, f'the row follows the finger over a strip ({m.px(315, y - 28):x})')
    m.point('up', 140, y); m.settle(); m.tick(10)
    expect(qpaths(m) == before and m.px(315, y - 28) == bg and not m.moving(), 'short of 96 px it comes back')
    m.point('down', 250, y); m.tick()
    for x in (200, 150, 100): m.point('move', x, y); m.tick()
    m.calls = []; m.point('up', 100, y); m.tick()
    expect(qpaths(m) == before[:3] + before[4:] and m.moving(), f'past it the release removes it, once, and it is on its way ({len(qpaths(m))})')
    m.settle(); m.tick(10)
    expect(qn(m) == 9 and not m.moving() and not menu(m) and not m.calls and qup(m), 'the gap closed, nothing played')
    # Tap Undo inside floating toast -> restores removed track at original slot
    m.point('down', 240, 28); m.tick(2); m.point('up', 240, 28); m.settle(); m.tick(10)
    expect(qn(m) == 10 and qpaths(m) == before, f'Undo toast restores swiped track at original slot ({qn(m)})')
    # Two consecutive removals reuse one slot. Replacing the banner must keep the second backup.
    twice = queued()
    for _ in range(2):
        twice.point('down', 250, y); twice.tick()
        for x in (200, 150, 100): twice.point('move', x, y); twice.tick()
        twice.point('up', 100, y); twice.settle(); twice.tick(10)
    expect(qn(twice) == 8, 'two consecutive swipes remove two rows')
    twice.tap_at(240, 28); twice.settle(); twice.tick(10)
    expect(qpaths(twice) == before[:3] + before[4:], 'the latest Undo restores only the second removal')
    twice.destroy()
    # Remove it again to continue edge/scroll checks below
    m.point('down', 250, y); m.tick()
    for x in (200, 150, 100): m.point('move', x, y); m.tick()
    m.point('up', 100, y); m.settle(); m.tick(10)
    before = qpaths(m)
    m.point('down', 10, y); m.tick()
    for x in (60, 30, 2): m.point('move', x, y); m.tick()
    m.point('up', 2, y); m.settle(); expect(qpaths(m) == before, 'from the left edge it is no swipe')
    m.point('down', 250, y); m.tick()
    for k in range(1, 6): m.point('move', 250 - 20 * k, y - 30 * k); m.tick()
    m.point('up', 150, y - 150); m.settle(); m.tick(10)
    expect(qpaths(m) == before and qfirst(m) >= 0, 'a slanted scroll removes nothing')
    m = queued(); before = qpaths(m)
    # A1: horizontal drag that does not enter swipe (e.g. right-swiping row 0 or read-only DLNA row) cancels tap instead of playing
    m.point('down', 80, qrow(0)); m.tick()
    for x in (110, 150, 190): m.point('move', x, qrow(0)); m.tick()
    m.point('up', 190, qrow(0)); m.settle(); m.tick(10)
    expect(m.play_pos == 1 and qpaths(m) == before, f'A1: horizontal drag on row 0 cancels tap instead of playing ({m.play_pos})')
    # V1: returning within +-12 px deadzone after starting swipe stays at x=0 (no sign flip or wrong strip flash)
    bg_l, bg_r = m.px(4, qrow(2) - 28), m.px(315, qrow(2) - 28)
    m.point('down', 160, qrow(2)); m.tick()
    m.point('move', 130, qrow(2)); m.tick()      # enter swipe left
    m.point('move', 154, qrow(2)); m.tick()      # dx = -6 (inside deadzone) -> must stay at 0, not jump right
    expect(m.px(4, qrow(2) - 28) == bg_l and m.px(315, qrow(2) - 28) == bg_r,
           'V1: swipe inside -12..0 deadzone does not flip right to Play Next strip')
    m.point('move', 161, qrow(2)); m.tick()      # dx = +1 (inside deadzone) -> must stay at 0, not jump left
    expect(m.px(4, qrow(2) - 28) == bg_l and m.px(315, qrow(2) - 28) == bg_r,
           'V1: swipe inside 0..+12 deadzone does not flip left to Remove strip')
    m.point('up', 161, qrow(2)); m.settle(); m.tick(10)
    # C11 + V4: right-swiping row 2 past 96 px moves it to Play Next and clears sw_row immediately (no wrong-song snap-back)
    m.point('down', 60, qrow(2)); m.tick()
    for x in (110, 160, 210): m.point('move', x, qrow(2)); m.tick()
    m.point('up', 210, qrow(2)); m.tick(1)
    expect(m.px(4, qrow(2) - 28) == bg_l, 'V4: right-swipe Play Next clears swipe offset immediately without bouncing new row back')
    m.settle(); m.tick(10)
    after_pn = qpaths(m)
    expect(after_pn[2] == before[4] and after_pn[3] == before[2] and m.read_cstr(PSYMS['lvh_tst']) == 'Playing Next',
           f'C11: right swipe moves row 2 to Play Next ({after_pn[2:5]}, toast={m.read_cstr(PSYMS["lvh_tst"])!r})')
    # A2: consecutive left-swipe while first removal's fly-out animation is still running removes the second row without playing
    before2 = qpaths(m)
    m.point('down', 250, qrow(0)); m.tick()
    for x in (200, 120, 60): m.point('move', x, qrow(0)); m.tick()
    m.point('up', 60, qrow(0)); m.tick(2)   # still flying out (que.gone == 1)
    m.point('down', 250, qrow(1)); m.tick()
    for x in (200, 120, 60): m.point('move', x, qrow(1)); m.tick()
    m.point('up', 60, qrow(1)); m.settle(); m.tick(10)
    expect(qn(m) == 8 and m.play_pos == 1 and qpaths(m) == before2[:2] + before2[4:],
           f'A2: second left swipe during fly-out removes next row without mis-tapping ({qn(m)}, pos={m.play_pos})')
    m = queued(); before = qpaths(m)
    # a fast swipe whose move and release arrive in one tick queues both LYQ_GRAB and LYQ_REMOVE without losing the grab
    m.point('down', 250, qrow(0)); m.point('move', 200, qrow(0)); m.point('move', 100, qrow(0)); m.point('up', 100, qrow(0))
    m.tick(); m.settle(); m.tick(10)
    expect(qpaths(m) == before[:2] + before[3:] and qn(m) == 9, f'a same-tick swipe still removes the row ({qn(m)})')
    m = queued(); before = qpaths(m)
    for _ in range(10):
        m.point('down', 250, qrow(0)); m.tick()
        for x in (200, 120, 60): m.point('move', x, qrow(0)); m.tick()
        m.point('up', 60, qrow(0)); m.settle(); m.tick(10)
    expect(qn(m) == 0 and qpaths(m) == before[:2], f'the last one goes too ({qn(m)})')
    # Clear Queue Undo preserves >512 upcoming tracks without truncation, and toasts on insert refusal (DLNA)
    m = playing(); m.install_libcstl()
    pq = m.word(pod.DATA['PLAY_QUEUE'][0])
    extra = [m.record(title=f'Song {i}', artist='Art', album='Alb', path=f'/mnt/mmc/q/s{i:03}.flac', rid=0x5000 + i)
             for i in range(520)]
    m.deques[pq] = list(m.deques[pq][:2]) + extra
    m.tap_at(288, 420); m.settle(); m.tick(20)
    expect(qn(m) == 520, f'520 upcoming tracks loaded ({qn(m)})')
    before_big = qpaths(m)
    m.call(PSYMS['lvk_act'], a0=133, a1=0, count=BIG)   # LYQ_CLEAR (128 + 5)
    expect(qn(m) == 0, 'LYQ_CLEAR emptied all 520 upcoming tracks')
    m.call(PSYMS['lvk_undo_run'], count=BIG)
    expect(qn(m) == 520 and qpaths(m) == before_big, f'Undo restores all 520 cleared tracks without 512-track cap ({qn(m)})')
    # Refused Undo (DLNA active -> POD_INSERT_DLNA) shows toast instead of failing silently
    m.call(PSYMS['lvk_act'], a0=133, a1=0, count=BIG)   # LYQ_CLEAR again
    m.setword(pod.DATA['DMR_SERVERFLAG'][0], 1)
    m.call(PSYMS['lvk_undo_run'], count=BIG)
    m.setword(pod.DATA['DMR_SERVERFLAG'][0], 0)
    expect(qn(m) == 0 and m.read_cstr(PSYMS['lvh_tst']) == 'Not available while DLNA is on',
           f'refused Undo under DLNA keeps queue empty and shows toast ({m.read_cstr(PSYMS["lvh_tst"])!r})')

def queue_block_tests(ctx):
    """The block above the header: sticky History/Clear bar, magnetic snap-back to Queue, and folder earlier tracks."""
    expect = ctx.expect
    Q = sibling('queuepage')
    block = lambda n: 60 + n * ROW - 18
    hrow = lambda k: 60 + k * ROW + ROW // 2
    up = lambda m: (m.drag(240, 440, 8), m.settle(), m.tick(20))
    entries = [(0x1000 + i, 0, f'Played {i}', 'Gone', f'Disc {i}', f'/mnt/mmc/h/{i}.flac') for i in range(3)]

    def opened_on(history=(), kind=0):
        m = playing(); m.install_libcstl(); m.kind = kind
        if history: m.fs[Q.HFILE] = Q.hist_file(history)
        m.tap_at(288, 420); m.settle(); m.tick(60)
        return m
    for cue in (0, 180):
        m = playing(); m.install_libcstl()
        rows = m.deques[m.word(pod.DATA['PLAY_QUEUE'][0])]
        if cue:
            rows[2] = m.record(title='CUE Two', path=qpaths(m)[0], name='CUE Two', rid=0x7102)
            m.setword(rows[2] + O['REC_CUE_START'], cue); m.setword(rows[2] + O['REC_CUE_END'], 360)
        paths = qpaths(m)
        m.fs[Q.HFILE] = Q.hist_file([(0x1234, cue if i == 2 else 0, f'Track {i}', 'Artist', 'Album', paths[i])
                                    for i in (0, 2, 3)])
        m.tap_at(288, 420); m.settle(); m.tick(60); up(m)
        m.point('down', 120, hrow(1)); m.tick(45); m.point('up', 120, hrow(1)); m.tick(20)
        m.play_pos = 2; m.tick(90)
        pick(m, 'Favorite'); m.tick(12)
        expect([(r[1], r[3] if len(r) > 3 else 0) for r in m.fav_rows] == [(paths[2], cue)],
               f'History Favorite keeps the held path and CUE start across a track change ({m.fav_rows})')
        m.destroy()
    # With a short History the Queue line is still reachable at the very top.
    m = opened_on(entries[:1])
    m.call(PSYMS['lyq_stand'], a0=0, count=BIG); m.tick(20)
    y = block(1) + 148 + O['QP_HEAD_H'] // 2
    m.drag(y, y + 160, 10, x=100, hold=8); m.settle()
    expect(qup(m) == 1 and m.call(PSYMS['lyq_off'], count=10000) == 0, 'pulling the Queue line at the start of History stays in History')
    m.destroy()
    plain = opened_on(); m = opened_on(entries)
    expect(m.frame()[W * 60 * 4:] == plain.frame()[W * 60 * 4:], 'with History the page opens at the header, the block out of view')
    expect(qfirst(m) == 0, f'Up Next first ({qfirst(m)})')
    # Slow drag (2 px/step, crossing lvscroll's 5 px SLOP) anywhere in the top header block (0..154) dismisses Queue
    for y0 in (80, 130):
        m.point('down', 160, y0); m.tick()
        for y in range(y0 + 2, y0 + 180, 2): m.point('move', 160, y); m.tick()
        m.point('up', 160, y0 + 180); m.settle()
        expect(qup(m) == 0, f'slow pull down from y={y0} in header block dismisses Queue with History present')
        m.tap_at(288, 420); m.settle(); m.tick(60)
    up(m); first = qfirst(m) - (1 << 32)
    expect(first == -3 and qup(m), f'pulled down on Up Next it shows History, and does not close ({first})')
    # With History in view the "Queue" line scrolls the list as its rows do
    m.call(PSYMS['lyq_stand'], a0=block(3) - 60, count=BIG); m.tick(20)
    y = 148 + 60 + O['QP_HEAD_H'] // 2; m.drag(y, y + 150, 10, x=100, hold=8); m.settle(); off = m.call(PSYMS['lyq_off'], count=10000)
    expect(qup(m) == 1 and off < block(3) - 60, f'pulling the Queue line with History in view shows more of it ({qup(m)}, {off})')
    if not qup(m): m.tap_at(288, 420); m.settle(); m.tick(60)
    up(m)
    # Magnetic snap-back from History: swiping back toward Queue snaps playing song cleanly back to home (off == que.h)
    m.drag(300, 180, 6); m.settle(); m.tick(20)
    off = m.call(PSYMS['lyq_off'], count=10000)
    expect(qfirst(m) == 0 and off == block(3), f'swiping back from History magnetically snaps to Queue home (first={qfirst(m)}, off={off}, want={block(3)})')
    up(m)
    # Seed a matching song in the stock DB for History row 0 (a=-3 -> oldest /mnt/mmc/h/0.flac) BEFORE A1 so a real tap would play it
    hrec = m.record(title='Played 0', artist='Gone', album='Disc 0', path='/mnt/mmc/h/0.flac', name='0.flac', rid=0x7000)
    m.present.add('/mnt/mmc/h/0.flac')
    m.class_lists[0xf001] = [hrec]
    # A1: horizontal drag on a playable History row cancels tap instead of playing
    before = qpaths(m)
    m.point('down', 80, hrow(0)); m.tick()
    for x in (120, 160): m.point('move', x, hrow(0)); m.tick()
    m.point('up', 160, hrow(0)); m.settle(); m.tick(10)
    expect(qpaths(m) == before and m.play_pos == 1, 'A1: horizontal drag on playable History row cancels tap')
    # Tapping a History row whose file is not in the library toasts Not found without playing
    m.tap_at(100, hrow(1)); m.settle(); m.tick(10)
    expect(qpaths(m) == before and m.play_pos == 1 and m.read_cstr(PSYMS['lvh_tst']) == 'Not found',
           f'missing History file toasts Not found ({m.read_cstr(PSYMS["lvh_tst"])!r})')
    # C9: long-pressing a History row opens full sheet (Play Next / Play After / Favorite / Add to Playlist / Go to Album / Go to Artist)
    m.point('down', 120, hrow(0)); m.tick(45); m.point('up', 120, hrow(0)); m.tick(20)
    expect(menu(m) == ['Go to Album', 'Go to Artist', 'Add to Playlist', 'Favorite', 'Play Next', 'Play After'],
           f'C9: History long-press opens full sheet ({menu(m)})')
    m.up_calls.clear()
    pick(m, 'Play Next'); m.settle(); m.tick(10)
    expect(m.play_pos == 1 and m.up_calls == [([hrec], 0)] and m.read_cstr(PSYMS['lvh_tst']) == 'Playing Next',
           f'C9: History Play Next calls upnext_add(row, 0) without interrupting current track ({m.play_pos}, {m.up_calls}, {m.read_cstr(PSYMS["lvh_tst"])!r})')
    # History row Favorite writes to myfav and updates label to Undo Favorite; missing History row toasts Not found
    m.point('down', 120, hrow(0)); m.tick(45); m.point('up', 120, hrow(0)); m.tick(20)
    pick(m, 'Favorite'); m.settle(); m.tick(10)
    expect(any(r[1] == '/mnt/mmc/h/0.flac' for r in m.fav_rows),
           f'C9: History Favorite adds track to myfav ({m.fav_rows})')
    m.point('down', 120, hrow(0)); m.tick(45); m.point('up', 120, hrow(0)); m.tick(20)
    expect('Undo Favorite' in menu(m), f'C9: favorited History row shows Undo Favorite ({menu(m)})')
    pick(m, 'Undo Favorite'); m.settle(); m.tick(10)
    m.point('down', 120, hrow(1)); m.tick(45); m.point('up', 120, hrow(1)); m.tick(20)
    pick(m, 'Favorite'); m.settle(); m.tick(10)
    expect(m.read_cstr(PSYMS['lvh_tst']) == 'Not found',
           f'C9: History Favorite on missing file toasts Not found ({m.read_cstr(PSYMS["lvh_tst"])!r})')
    # History CUE track 1 (cue==0) and track 2 (cue>0) report Undo Favorite via silent lookup, and missing CUE emits no Not found toast on long-press
    cue_entries = [
        (0x2000, 0, 'CUE One', 'Artist', 'Album', '/mnt/mmc/c/disc.cue'),
        (0x2001, 180, 'CUE Two', 'Artist', 'Album', '/mnt/mmc/c/disc.cue'),
        (0x2002, 90, 'CUE Missing', 'Artist', 'Album', '/mnt/mmc/c/gone.cue'),
    ]
    mc = opened_on(cue_entries)
    c1 = mc.record(title='CUE One', artist='Artist', album='Album', path='/mnt/mmc/c/disc.cue', name='CUE One', rid=0x7101)
    c2 = mc.record(title='CUE Two', artist='Artist', album='Album', path='/mnt/mmc/c/disc.cue', name='CUE Two', rid=0x7102)
    mc.setword(c1 + O['REC_CUE_START'], 0); mc.setword(c1 + O['REC_CUE_END'], 180)
    mc.setword(c2 + O['REC_CUE_START'], 180); mc.setword(c2 + O['REC_CUE_END'], 360)
    mc.class_lists[0xf001] = [c1, c2]
    mc.fav_rows.append(('CUE One', '/mnt/mmc/c/disc.cue', 'CUE One', 0, 180))
    mc.fav_rows.append(('CUE Two', '/mnt/mmc/c/disc.cue', 'CUE Two', 180, 360))
    mc.call(PSYMS['fs_dirty'], count=10000)
    up(mc)
    # History is newest-first at bottom: hrow(0)=oldest (cue 0), hrow(1)=cue 180, hrow(2)=missing cue 90
    mc.point('down', 120, hrow(0)); mc.tick(45); mc.point('up', 120, hrow(0)); mc.tick(20)
    expect('Undo Favorite' in menu(mc), f'History CUE track 1 (cue==0) shows Undo Favorite ({menu(mc)})')
    mc.tap_at(20, 20); mc.settle(); mc.tick(10)
    mc.point('down', 120, hrow(1)); mc.tick(45); mc.point('up', 120, hrow(1)); mc.tick(20)
    expect('Undo Favorite' in menu(mc), f'History CUE track 2 (cue>0) shows Undo Favorite ({menu(mc)})')
    mc.tap_at(20, 20); mc.settle(); mc.tick(10)
    mc.u.mem_write(PSYMS['lvh_tst'], b'\x00' * 32)
    mc.point('down', 120, hrow(2)); mc.tick(45); mc.point('up', 120, hrow(2)); mc.tick(20)
    expect('Favorite' in menu(mc) and mc.read_cstr(PSYMS['lvh_tst']) == '',
           f'long-pressing missing History CUE opens sheet silently without Not found toast ({menu(mc)}, {mc.read_cstr(PSYMS["lvh_tst"])!r})')
    mc.destroy()
    # Sticky History Clear sits at y = 26..60 right under the grabber; C10 + V3: Undo restores exact raw file bytes and order,
    # keeping any entry appended during the 4 s Undo window after (newer than) the restored lines
    orig_hist = m.fs[Q.HFILE]
    m.tap_at(260, 42); m.settle(); m.tick(10)
    expect(m.fs.get(Q.HFILE, b'').count(b'/mnt/mmc/h/') == 0 and m.read_cstr(PSYMS['lvh_tst']) == 'History Cleared',
           f"History's Clear empties it and shows Undo toast ({m.read_cstr(PSYMS['lvh_tst'])!r})")
    new_line = b'00001234\t0\tNew Song\tArt\tAlb\t/mnt/mmc/h/new.flac\n'
    m.fs[Q.HFILE] = m.fs[Q.HFILE] + new_line
    m.point('down', 240, 28); m.tick(2); m.point('up', 240, 28); m.settle(); m.tick(10)
    expect(m.fs.get(Q.HFILE, b'') == orig_hist + new_line,
           f'C10+V3: History Clear Undo atomically restores exact order and keeps newly played entry newest ({m.fs.get(Q.HFILE, b"")!r})')
    # Clear History again cleanly and verify block goes away pixel-exact
    up(m)
    m.tap_at(260, 42); m.settle(); m.tick(60)
    expect(m.fs.get(Q.HFILE, b'').count(b'/mnt/mmc/h/') == 0 and qfirst(m) == 0 and m.frame()[W * 60 * 4:] == plain.frame()[W * 60 * 4:],
           "History's Clear empties it: the block goes")
    m.card_mounted = False
    m.tap_at(240, 28); m.tick(10)
    expect(m.read_cstr(PSYMS['lvh_tst']) == 'Undo failed', 'History Undo reports an unavailable card')
    m.card_mounted = True
    m.point('down', 150, 100); m.tick()
    for y in range(120, 420, 30): m.point('move', 150, y); m.tick()
    m.point('up', 150, 410); m.settle(); expect(qup(m) == 0, 'and a pull down closes it again')
    m = opened_on(kind=1); expect(qfirst(m) == 0, 'folder playback opens at the header too')
    up(m); first = qfirst(m) - (1 << 32)
    expect(first == -1, f'its one earlier track above ({first})')
    before = qpaths(m); m.tap_at(100, hrow(0)); m.settle(); m.tick(60)
    expect(m.play_pos == 0 and qpaths(m) == before, f'a tap plays it ({m.play_pos})')
    m.destroy(); expect(list(m.owned.values()) == [65536] and not m.bitmaps, f'every block is freed ({list(m.owned.values())})')

def fullscreen_tests(ctx):
    """Fullscreen LVGL host (m1plus_lvgl_fs, 320x480) integration: Control Center overlay over a fullscreen page
    (lvcc_top_is_lvgl, lvh_under_pixels offset +30 rows, lvh_under_bar top 30 rows), Volume HUD and Toast overlays
    on fullscreen, and clean wake + bitmap teardown."""
    expect = ctx.expect
    vn_mod = sibling('vinyl')
    m = vn_mod.machine(cover=True, title='Midnight City', artist='M83', status=3)
    fs_win = m.alloc(0x80); m.u.mem_write(fs_win, bytes(0x80))
    m.setword(fs_win + 8, 320); m.setword(fs_win + 12, 480)
    m.setword(fs_win + O['WIDGET_NAME'], m.cstr('m1plus_lvgl_fs_page'))
    m.window = m.top_main = m.windows['m1plus_lvgl_fs'] = fs_win
    assert m.open() == 0; m.timers = []; m.first()
    fs_bmp_handle = m.word(PSYMS['lvh'] + 12)
    fs_data, fw, fh = m.bitmaps[fs_bmp_handle]
    expect((fw, fh) == (320, 480), f'fullscreen LVGL bitmap is 320x480 ({fw}x{fh})')

    # Volume HUD and Toast render onto the 320x480 fullscreen frame and auto-dismiss cleanly
    base_top = m.lv_frame().crop((0, 0, 320, 70)).tobytes()
    m.call(PSYMS['lvh_volhud'], a0=42, a1=80, a2=800, count=20000000)
    m.mock_ms += 100
    m.call(PSYMS['lvh_tick'], a0=0, count=20000000)
    hud_top = m.lv_frame().crop((0, 0, 320, 70)).tobytes()
    expect(hud_top != base_top, 'Volume HUD renders onto fullscreen 320x480 LVGL frame')
    m.mock_ms += 1100
    m.call(PSYMS['lvh_tick'], a0=0, count=20000000)
    expect(m.lv_frame().crop((0, 0, 320, 70)).tobytes() == base_top, 'Volume HUD dismisses cleanly back to fullscreen frame')

    m.call(PSYMS['lvh_toast'], a0=m.cstr('Saved'), a1=800, count=20000000)
    m.mock_ms += 100
    m.call(PSYMS['lvh_tick'], a0=0, count=20000000)
    toast_top = m.lv_frame().crop((0, 0, 320, 70)).tobytes()
    expect(toast_top != base_top, 'Toast renders onto fullscreen 320x480 LVGL frame')
    m.mock_ms += 1100
    m.call(PSYMS['lvh_tick'], a0=0, count=20000000)
    expect(m.lv_frame().crop((0, 0, 320, 70)).tobytes() == base_top, 'Toast dismisses cleanly back to fullscreen frame')

    # Control Center overlay over fullscreen Vinyl: lvh_under_pixels (+30 rows) and lvh_under_bar (top 30 rows)
    cc_win = m.alloc(0x80); m.u.mem_write(cc_win, bytes(0x80))
    m.setword(cc_win + 8, 320); m.setword(cc_win + 12, 450)
    m.windows['m1plus_lvgl'] = cc_win
    r_cc = m.call(PSYMS['lvcc_open'], count=400000000)
    expect(r_cc == 0 and m.call(PSYMS['lvcc_is_open'], count=10000) == 1, f'Control Center opens over fullscreen Vinyl ({r_cc})')
    under_px = m.call(PSYMS['lvh_under_pixels'], count=100000) & 0xffffffff
    expect(under_px == fs_data + 320 * 30 * 4, f'lvh_under_pixels skips top 30 rows of parked 320x480 bitmap ({under_px:#x} vs {fs_data + 320 * 30 * 4:#x})')
    rgb_p, bar_p = m.alloc(4), m.alloc(4)
    m.call(PSYMS['lvh_under_bar'], a0=rgb_p, a1=bar_p, count=100000)
    expect(m.word(bar_p) == fs_data, f'lvh_under_bar supplies top 30 rows of parked 320x480 bitmap ({m.word(bar_p):#x} vs {fs_data:#x})')
    # Dismiss Control Center -> fullscreen Vinyl wakes cleanly with 320x480 bitmap
    m.top_main = cc_win
    m.call(PSYMS['lvh_on_destroy'], a0=cc_win, a1=0, count=40000000)
    m.top_main = fs_win
    m.mock_ms += 20
    m.call(PSYMS['lvh_tick'], a0=0, count=400000000)
    wake_bmp = m.bitmaps[m.word(PSYMS['lvh'] + 12)]
    expect(wake_bmp[1:] == (320, 480) and m.call(PSYMS['lvcc_is_open'], count=10000) == 0, f'after CC closes, fullscreen Vinyl wakes cleanly at 320x480 ({wake_bmp[1:]})')
    # Destroy fullscreen Vinyl -> every bitmap freed
    m.call(PSYMS['lvh_on_destroy'], a0=fs_win, a1=0, count=40000000)
    expect(not m.bitmaps, f'destroy frees every bitmap ({m.bitmaps})')

    # Fullscreen Pod View + Control Center overlay: parks cleanly, hands over 320x480 bitmap, wakes and frees cleanly
    ip_mod = sibling('ipod')
    pm = ip_mod.machine(albums=[('Kind of Blue', 'Miles Davis')])
    ip_win = pm.alloc(0x80); pm.u.mem_write(ip_win, bytes(0x80))
    pm.setword(ip_win + 8, 320); pm.setword(ip_win + 12, 480)
    pm.setword(ip_win + O['WIDGET_NAME'], pm.cstr('m1plus_lvgl_fs_page'))
    pm.window = pm.top_main = pm.windows['m1plus_lvgl_fs'] = ip_win
    assert pm.open() == 0; pm.timers = []; pm.first()
    ip_data, ip_w, ip_h = pm.bitmaps[pm.word(PSYMS['lvh'] + 12)]
    expect((ip_w, ip_h) == (320, 480), f'fullscreen Pod View LVGL bitmap is 320x480 ({ip_w}x{ip_h})')
    cc_win2 = pm.alloc(0x80); pm.u.mem_write(cc_win2, bytes(0x80))
    pm.setword(cc_win2 + 8, 320); pm.setword(cc_win2 + 12, 450)
    pm.windows['m1plus_lvgl'] = cc_win2
    r_cc2 = pm.call(PSYMS['lvcc_open'], count=400000000)
    expect(r_cc2 == 0 and pm.call(PSYMS['lvcc_is_open'], count=10000) == 1, f'Control Center opens over fullscreen Pod View ({r_cc2})')
    under_ip = pm.call(PSYMS['lvh_under_pixels'], count=100000) & 0xffffffff
    expect(under_ip == ip_data + 320 * 30 * 4, f'Pod View lvh_under_pixels skips top 30 rows ({under_ip:#x} vs {ip_data + 320 * 30 * 4:#x})')
    pm.top_main = cc_win2
    pm.call(PSYMS['lvh_on_destroy'], a0=cc_win2, a1=0, count=40000000)
    pm.top_main = ip_win
    pm.tick(20)
    wake_ip = pm.bitmaps[pm.word(PSYMS['lvh'] + 12)]
    expect(wake_ip[1:] == (320, 480) and pm.call(PSYMS['lvcc_is_open'], count=10000) == 0, f'after CC closes, fullscreen Pod View wakes cleanly at 320x480 ({wake_ip[1:]})')
    pm.call(PSYMS['lvh_on_destroy'], a0=ip_win, a1=0, count=40000000)
    expect(not pm.bitmaps, f'Pod View destroy frees every bitmap ({pm.bitmaps})')

    # A stock window can cover the current LVGL page without parking it in lvhs.under.
    for name, mod in (('tape', sibling('tape')), ('vinyl', sibling('vinyl')), ('vu', sibling('vu')), ('ipod', ip_mod)):
        page = mod.machine()
        assert page.open() == 0
        first, second = page.cover('settings', 'playing_page')
        page.top_main = second
        expect(page.open() == 0 and [c for c in page.calls if c[0] in ('window_open', 'window_close')] ==
               [('window_close', second), ('window_close', first)], f'{name}: reopen uncovers the same window top first')
        page.children[page.wm].remove(page.window)   # detached, waiting for EVT_DESTROY
        page.open()
        expect(not any(c[0] == 'window_close' for c in page.calls), f'{name}: a missing target leaves unrelated windows alone')

def under_tests(ctx):
    """A cassette over Now Playing: pulled away after a change of track, it uncovers that track's page (lvh_under_refresh, tape.c tp_under_sync)."""
    expect = ctx.expect; tape = sibling('tape'); fs_win = 0x24320000; red = (200, 20, 30)

    def over(theme):
        m = playing(); del m.handlers[PSYMS['tape_open']]
        m.fs[tape.THEME_FILE] = b'%d\n' % theme; m.fs[PANEL] = b''
        for n in tape.tape_art.NAMES: im = tape.asset_image(n); m.images[n] = (*im.size, im.tobytes())
        m.windows['m1plus_lvgl_fs'] = fs_win
        expect(m.call(PSYMS['tape_open'], count=BIG) == 0, f'theme {theme}: the cassette opens over Now Playing')
        m.top_main = fs_win; m.tick(90); return m
    def under(m): return bytes(m.u.mem_read(m.call(PSYMS['lvh_under_pixels'], count=100000) & 0xffffffff, W * H * 4))
    def at(f, x, y): return struct.unpack_from('<I', f, (y * W + x) * 4)[0]
    def gone(m):   # the cassette's window ends: Now Playing is in front
        fn, cx = m.bound[(fs_win, O['EVT_DESTROY'])]; m.call(fn, a0=cx, a1=0, count=BIG); m.top_main = WIN; m.tick()
    # Control Center closes before its shortcut opens a page. That page has its own Now Playing layer.
    m = over(0); original = m.word(PSYMS['lvh'] + 12)
    cc, albums = 0x24330000, 0x24340000
    m.windows['m1plus_lvgl'] = cc
    expect(m.call(PSYMS['lvcc_open'], count=BIG) == 0, 'Control Center opens over Cassette')
    m.top_main = cc
    m.call(PSYMS['lvh_on_destroy'], a0=cc, count=BIG)
    m.top_main = fs_win; m.tick(4)
    del m.fs[PANEL]   # use AWTK pointer events on the new window
    m.windows['m1plus_lvgl'] = albums
    expect(m.open() == 0, 'Albums opens above the cassette')
    m.children[m.wm] = [WIN, fs_win, albums]
    for win in m.children[m.wm]: m.types[win] = 'window'
    m.top_main = albums; m.tick(40); m.settle()
    m.tap_at(290, 25); m.settle(); m.tick(5)
    expect(m.up(), 'the top-right button opens Now Playing on Albums')
    expect(m.call(PSYMS['tape_open_idle'], count=BIG) == 0 and not any(c[0] in ('window_close', 'window_open') for c in m.calls),
           'an idle timeout cannot unwind the stack')
    m.tap_at(276, 328); pick(m, 'Display Mode')
    calls = pick(m, 'Cassette Mode')
    expect([c for c in calls if c[0] in ('window_close', 'window_open')] == [('window_close', albums)],
           'selecting Cassette again closes only the window above the original cassette')
    m.children[m.wm].pop(); m.top_main = fs_win
    m.call(PSYMS['lvh_on_destroy'], a0=albums, count=BIG); m.tick(40)
    expect(m.word(PSYMS['lvh'] + 4) == fs_win and m.word(PSYMS['lvh'] + 12) == original, 'the original cassette resumes')
    gone(m); m.tick(40); expect(m.up(), 'Back from Cassette still returns to its Now Playing')
    m.destroy(); expect(not m.bitmaps, 'nested Cassette navigation frees all bitmaps')

    for theme in (0, tape.COVER):
        m = over(theme); was = under(m); maps, fds = len(m.bitmaps), len(m.fds)
        expect(at(was, 160, 200) == rgba(10, 200, 30), f'theme {theme}: under it is Now Playing with the cover of then')
        if (m.us // 1000) & 1: m.us += 1000  # P2 regression: even millisecond must not underflow now - under_t
        m.setword(pod.DATA['COVER_SRC'][0], O['COVER_SRC_BUSY']); m.play(m.songs, 2); m.pt = (0, 200, 1); m.tick(20)
        expect(under(m) == was, f'theme {theme}: another track on even ms, demo still at its cover: it waits')
        m.us += 1280 * 1000; m.tick(5)
        expect(under(m) == was, f'theme {theme}: after 1280 ms with cover still busy, it still waits for the 1.5 s timeout')
        # P2 regression: consecutive skip resets under_t so the 3rd track gets its full 1.5 s cover wait
        m.play(m.songs, 3); m.tick(20); m.us += 976 * 1000; m.tick(5)
        expect(under(m) == was, f'theme {theme}: consecutive skip resets under_t (still waiting at 976 ms on 3rd track)')
        m.play(m.songs, 2); m.tick(20)
        m.reports(2, red); n = m.until(lambda: at(under(m), 160, 200) == rgba(*red), 200); m.tick(60)
        now = under(m); expect(m.word(PSYMS['lvh']) and m.word(PSYMS['lvh'] + 4) == fs_win and m.word(PSYMS['tp']), f'theme {theme}: then the page under it has the new cover ({n} ticks), the cassette in front')
        blocks = sorted(m.owned.values()); costs = []
        if PERF: m.count()
        for i, rgb in ((3, (20, 30, 220)), (2, red)):   # (Now Playing has two cover buffers: both are there by now)
            if theme: m.setword(m.songs[i] + O['REC_ALBUM'], m.cstr(f'Album {i + 3}'))   # another album: another cassette comes in
            m.reports(i, rgb); was, empty = under(m), None
            for _ in range(200):
                m.tick()
                if PERF: costs.append(m.icount)
                if empty is None and under(m) != was: m.tick(); f = m.frame(); empty = f == f[:4] * (len(f) // 4)
            expect(empty is False, f'theme {theme}: the cassette stays (crossfades in place, deck never blank)')
            expect(at(under(m), 160, 200) == rgba(*rgb), f'theme {theme}: and at every change after it')
        now = under(m)
        if PERF: print(f'  theme {theme}: the longest ticks {sorted(costs)[-6:]} instructions')
        if PERF: expect(max(costs) < 60000000, f'theme {theme}: in one tick, as long as Now Playing takes to come back ({max(costs)} instructions)')
        expect((sorted(m.owned.values()), len(m.bitmaps), len(m.fds)) == (blocks, maps, fds), f'theme {theme}: nothing is left behind ({len(m.owned)}/{len(blocks)}, {len(m.bitmaps)}/{maps}, {len(m.fds)}/{fds})')
        m.pt = (0, 200, 1); gone(m)
        expect(m.up() and m.frame()[:W * 330 * 4] == now[:W * 330 * 4], f'theme {theme}: and Now Playing comes back as the cassette uncovered it')
        m.settle(); m.destroy(); expect(not m.bitmaps, f'theme {theme}: every bitmap is freed')
    # A temporary frame at timeout must not hide the final cover when it arrives for that same track.
    m = over(tape.COVER); original = under(m)
    m.setword(pod.DATA['COVER_SRC'][0], O['COVER_SRC_BUSY']); m.play(m.songs, 2); m.pt = (0, 200, 1)
    m.tick(200)
    expect(under(m) != original, 'after timeout the page underneath shows the new track without waiting for its cover')
    m.reports(2, red); m.tick(120)
    expect(at(under(m), 160, 200) == rgba(*red), 'the cover arriving after timeout replaces the temporary frame')
    gone(m); m.destroy()
    expect(not m.bitmaps, 'the delayed cover leaves no bitmaps behind')
    # Regression: Now Playing (bare, no status bar) over a host page without bar_px -> Cassette -> dismiss Cassette
    # (bar strip re-arms synchronously on EVT_DESTROY, no status-bar flash) -> dismiss Now Playing (host page's
    # m1_bar_under must stay clear, never leaking Now Playing's dragger strip behind the clock).
    def under_bar_img(m):
        hook = m.bound.get((m.bar, O['EVT_BEFORE_PAINT']))
        if not hook: return False
        m.canvas = m.oy_canvas = getattr(m, 'canvas', 0) or m.alloc(0x80); m.calls = []
        m.call(hook[0], a0=hook[1], a1=m.paint_event(), count=400000)
        return any(c[0] == 'canvas_draw_image' for c in m.calls)
    m = playing(bare=True); m.settle(); del m.handlers[PSYMS['tape_open']]
    m.fs[tape.THEME_FILE] = b'0\n'
    for n in tape.tape_art.NAMES: im = tape.asset_image(n); m.images[n] = (*im.size, im.tobytes())
    m.windows['m1plus_lvgl_fs'] = fs_win
    expect(over_page(m) is not None and not under_bar_img(m), 'bare Now Playing paints bar_over strip and leaves host bar_under clear')
    expect(m.call(PSYMS['tape_open'], count=BIG) == 0, 'Cassette opens over bare Now Playing')
    m.top_main = fs_win; m.tick(40)
    rgb_p = m.alloc(4); bar_p = m.alloc(4)
    m.call(PSYMS['lvh_under_bar'], a0=rgb_p, a1=bar_p, count=100000)
    expect(m.word(bar_p) != 0, 'lvh_under_bar supplies parked Now Playing strip during Cassette slide')
    m.call(PSYMS['lvh_back'], count=BIG); m.top_main = WIN
    expect(over_page(m) is not None, 'lvh_back pre-arms Now Playing bar_over before deferred EVT_DESTROY (no white status-bar flash)')
    fn, cx = m.bound[(fs_win, O['EVT_DESTROY'])]; m.call(fn, a0=cx, a1=0, count=BIG)
    expect(over_page(m) is not None, 'dismissing Cassette keeps Now Playing bar_over armed on EVT_DESTROY')
    m.tick(5); m.settle()
    m.point('down', 160, 200); m.tick()
    for y in (260, 330, 420): m.point('move', 160, y); m.tick()
    m.point('up', 160, 440); m.settle(); m.tick(5)
    expect(m.up() == 0 and over_page(m) is None and not under_bar_img(m),
           f'dismissing Now Playing after Cassette leaves host status bar clean ({m.up()}, {over_page(m) is not None}, {under_bar_img(m)})')
    m.destroy(); expect(not m.bitmaps, 'bare Now Playing + Cassette lifecycle frees every bitmap')

def mode_pull_tests(ctx):
    """Vinyl and VU Meter over Now Playing: pulled down they uncover it, dimmed, with the track of now (patch/pagepull.c)."""
    expect = ctx.expect; fs_win = 0x24320000; red = (200, 20, 30); PH = 480
    for name, entry in (('vinyl', 'vinyl_open'), ('vu', 'vupage_open')):
        mod = sibling(name)
        for bare in (False, True):
            m = playing(bare=bare); m.settle(); m.handlers.pop(PSYMS[entry], None); m.status = 3
            for n in mod.A.NAMES: im = mod.asset_image(n); m.images[n] = (*im.size, im.tobytes())
            m.windows['m1plus_lvgl_fs'] = fs_win
            expect(m.call(PSYMS[entry], count=BIG) == 0, f'{name}: opens over Now Playing'); m.top_main = fs_win; m.tick(90)
            under = lambda: bytes(m.u.mem_read(m.call(PSYMS['lvh_under_pixels'], count=100000) & 0xffffffff, W * H * 4))
            word = lambda f, x, y: struct.unpack_from('<I', f, (y * W + x) * 4)[0]
            rest = m.frame(); now = under(); was = now
            m.reports(2, red); m.status = 3; n = m.until(lambda: word(under(), 160, 200) == rgba(*red), 300); m.tick(60)
            expect(under() != was, f'{name}: another track: the page under it has its cover ({n} ticks)')
            rest, now = m.frame(), under()
            m.point('down', 100, 150); m.tick()
            for y in (180, 260, 364): m.point('move', 100, y); m.tick()
            m.tick(2); f = m.frame(); d = 200
            expect(len(f) == W * PH * 4 and f[d * W * 4:] == rest[:(PH - d) * W * 4], f'{name}: held {d} px down')
            dim = 255 - (PH - d) * 176 // PH
            off = [(x, y) for y in range(30, d, 7) for x in range(3, W, 13) for c in range(3)
                   if abs(f[(y * W + x) * 4 + c] - now[((y - 30) * W + x) * 4 + c] * dim // 255) > 3]
            expect(not off, f'{name}: above it Now Playing, dimmed ({len(off)}, {off[:3]})')
            if not bare: Image.frombytes('RGBA', (W, PH), f).convert('RGB').save(os.path.join(ROOT, 'out', 'preview', f'{name}-emu-pull.png'))
            m.calls = []; m.point('up', 100, 364); seen = []
            for _ in range(20): m.tick(); seen += [c[0] for c in m.calls]
            expect(seen.count('navigator_back') == 1, f'{name}: let go it leaves ({seen.count("navigator_back")})')
            f = m.frame(); expect(f[30 * W * 4:] == now, f'{name}: its last frame is Now Playing as it is')
            fn, cx = m.bound[(fs_win, O['EVT_DESTROY'])]; m.call(fn, a0=cx, a1=0, count=BIG); m.top_main = WIN; m.tick(5); m.settle()
            expect(m.up(), f'{name}: Now Playing is in front'); m.destroy(); expect(not m.bitmaps, f'{name}: every bitmap is freed')

def over_playing(name, make=None, fs_win=0x24320000):
    """Vinyl, VU Meter or Cassette open over Now Playing (`make`: that machine, playing() without one), and what is under it."""
    mod = sibling(name); entry = {'vinyl': 'vinyl_open', 'vu': 'vupage_open', 'tape': 'tape_open'}[name]
    m = make() if make else playing(); m.handlers.pop(PSYMS[entry], None)
    for n in (mod.tape_art.NAMES if name == 'tape' else mod.A.NAMES): im = mod.asset_image(n); m.images[n] = (*im.size, im.tobytes())
    m.windows['m1plus_lvgl_fs'] = fs_win; m.redrawn = seen = []   # (a hook that held m would keep its engine out of the pool)
    m.u.hook_add(UC_HOOK_CODE, lambda *_: seen.append(1), begin=PSYMS['lvh_under_refresh'], end=PSYMS['lvh_under_refresh']); m.u.ctl_flush_tb()   # (a pooled engine may have run it already: its translation has no hook)
    r = m.call(PSYMS[entry], count=BIG); assert r == 0, (name, r)
    m.top_main = fs_win
    return m, lambda: bytes(m.u.mem_read(m.call(PSYMS['lvh_under_pixels'], count=100000) & 0xffffffff, W * H * 4))

def mode_dialog_tests(ctx):
    """A dialog comes up while a pulled page slides out: the page waits for it, and Back is its own (patch/pagepull.c pgp_step, patch/tape.c tp_deck_snap)."""
    for name in ('vinyl', 'vu', 'tape'):
        m, _ = over_playing(name); m.tick(90)
        path = [(300 - 40 * i, 200) for i in range(6)] if name == 'tape' else [(100, 150 + 40 * i) for i in range(6)]
        m.point('down', *path[0]); m.tick()
        for q in path[1:]: m.point('move', *q); m.tick()
        m.point('up', *path[-1]); m.tick(2); left = [c[0] for c in m.calls]
        m.top_window = 0x20002000; backs = []
        for _ in range(80): m.tick(); backs += [c[0] for c in m.calls if c[0] == 'navigator_back']
        ctx.expect('navigator_back' not in left and not backs, f'{name}: a dialog over it on its way out is not sent away ({len(backs)})')
        m.top_window = 0
        for _ in range(20): m.tick(); backs += [c[0] for c in m.calls if c[0] == 'navigator_back']
        ctx.expect(len(backs) == 1, f'{name}: the dialog gone, it leaves, once ({len(backs)})')

def mode_skip_tests(ctx):
    """A track change as a mode opens: Now Playing under it had not drawn it yet, and does so soon after (lvh_under_shows)."""
    red = (200, 20, 30)
    def unseen(): m = playing(); m.reports(2, red); return m                                       # the page has not looked since
    def titled():                                                                                  # it has the title, demo is at the cover
        m = playing(); m.setword(pod.DATA['COVER_SRC'][0], O['COVER_SRC_BUSY']); m.play(m.songs, 2); m.pt = (0, 200, 1); m.tick(40); return m
    def started(): m = LVN().album(); m.tap_at(120, NP_ROW); m.settle(); m.reports(1, red); return m   # the player has only now moved to it
    def turning(): m = playing(); m.reports(2, red); m.until(lambda: m.word(PSYMS['lvp'] + 8) and m.moving(), 60); return m
    for name in ('vinyl', 'vu', 'tape'):
        for make in (unseen, titled, started, turning):
            m, under = over_playing(name, make); m.tick(30)
            if make is titled: m.reports(2, red)
            m.tick(250); f = under(); got = struct.unpack_from('<I', f, (200 * W + 160) * 4)[0]
            ctx.expect(got == rgba(*red), f'{name}, {make.__name__}: the track\'s cover is under it ({got:x})')
            m.top_main = WIN; fn, cx = m.bound[(0x24320000, O['EVT_DESTROY'])]; m.call(fn, a0=cx, a1=0, count=BIG); m.tick(60); m.settle()
            ctx.expect(m.frame()[:W * 330 * 4] == f[:W * 330 * 4], f'{name}, {make.__name__}: and Now Playing is just that when it is back')
        m, _ = over_playing(name, lambda: (lambda m: (m.tick(60), m)[1])(playing())); m.tick(250)
        ctx.expect(not m.redrawn, f'{name}: opened at rest, nothing is drawn again ({len(m.redrawn)})')

def mode_late_tests(ctx):
    """After a track without a cover, the next one's comes only once the page under the mode was drawn without it: it is drawn again then (patch/lvplay.c lvp_cover_known)."""
    red = (200, 20, 30); src = pod.DATA['COVER_SRC'][0]; at = lambda f: struct.unpack_from('<I', f, (200 * W + 160) * 4)[0]
    def none(server=False):   # the track before: demo is done with it and found nothing
        m = playing(server=server); m.present.discard(m.COVER); m.files.pop(m.COVER, None)
        m.setword(src, 0); m.play(m.songs, 3); m.pt = (0, 200, 1); m.parsed(3); m.tick(500); m.settle(); return m
    for name in ('vinyl', 'vu', 'tape'):
        m, under = over_playing(name, none); m.tick(90); first = m.redrawn[:]
        m.play(m.songs, 2); m.tick(200); tile = at(under()); m.reports(2, red); m.tick(120); got = at(under()); n = len(m.redrawn); m.tick(120)
        ctx.expect(not first and tile != rgba(*red) and got == rgba(*red), f'{name}: the late cover takes the place of the tile ({tile:x}, {got:x})')
        ctx.expect(n == 2 and len(m.redrawn) == n, f'{name}: drawn once without it and once with it ({n}, {len(m.redrawn)})')
    # a server's track: its own file is still being fetched, though demo is done
    m = none(server=True); f = '/mnt/mmc/.m1plus/subsonic/covers/late.jpg'; path, way, base = m.cstr(f), dict(have=0), m._hook
    for n in ('sba_rec_cover', 'sba_now_cover'): m.handlers[PSYMS[n]] = n

    def hook(u, address, size, user):
        name = m.handlers.get(address, '')
        if name not in ('sba_rec_cover', 'sba_now_cover'): return base(u, address, size, user)
        got = way['have'] == 1
        if got and name == 'sba_rec_cover': u.mem_write(u.reg_read(UC_MIPS_REG_A1), f.encode() + b'\0')
        u.reg_write(UC_MIPS_REG_V0, way['have'] & 0xffffffff if name == 'sba_rec_cover' else path if got else 0); u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))
    m._hook = hook
    way['have'] = -1; m, under = over_playing('vinyl', lambda: m); m.tick(90)
    way['have'] = 0; m.play(m.songs, 2); m.parsed(2); m.tick(200); tile = at(under())
    m.files[f] = 7000; m.present.add(f); m.images['file://' + f] = (m.art, m.art, bytes((*red, 255)) * m.art ** 2)
    way['have'] = 1; m.tick(120); got = at(under())
    ctx.expect(tile != rgba(*red) and got == rgba(*red), f'a server\'s cover fetched late, too ({tile:x}, {got:x})')

SECTIONS = [under_tests, mode_pull_tests, mode_dialog_tests, mode_skip_tests, mode_late_tests, stack_tests, deep_tests, page_tests, fullscreen_tests, albums_shape_tests, albums_order_tests, albums_motion_tests, albums_panel_tests, albums_coast_tests, album_way_tests, album_page_tests, glyph_store_tests, album_tracks_tests, album_menu_tests, album_alone_tests, album_bars_tests, album_cover_tests, np_way_tests, np_stale_tests, np_touch_tests, np_lyrics_tests, np_sung_tests, np_info_tests, np_facts_tests, np_bar_tests, np_top_tests, np_roll_tests, np_full_tests, np_entry_tests, albums_tap_tests, albums_life_tests, playlists_page_tests, playlists_use_tests, playlists_select_tests, playlists_picker_tests, artists_list_tests, artists_row_tests, artist_albums_tests, artist_stack_tests, songs_page_tests, songs_card_tests, songs_select_tests, songs_delete_files_tests, songs_sheet_tests, songs_playlist_tests, songs_playlist_search_tests, songs_playlist_sort_tests, songs_edit_tests, songs_views_tests, songs_life_tests, folders_open_tests, folders_level_tests, folders_play_tests, folders_card_tests, folders_select_tests, folders_m3u_tests, folders_sheet_tests, folders_park_tests, folders_pin_tests, folders_walk_tests, folders_cover_tests, np_flow_tests, accent_tests, light_tests, np_blur_tests, np_turn_tests, np_small_tests, lists_press_tests, lists_fade_tests, lists_rail_tests, lists_lift_tests, lists_pull_tests, lists_swipe_tests, queue_open_tests, queue_blank_tests, queue_use_tests, queue_sort_tests, queue_swipe_tests, queue_block_tests]
