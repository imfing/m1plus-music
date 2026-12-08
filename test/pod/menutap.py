"""Taps on the Main Menu page (patch/menu.c) and the Control Center page (patch/pulldown.c, pulldown_tests; both lift through patch/lift.c): demo's own widget pointer dispatch, list_item, button and scroll_view code,
executed under Unicorn on a tree of real widget structs laid out from the built asset (ui/m1plus_mainmenu.bin), with
the payload's click handlers bound by menu_custom_opened. Only the leaves are mocked (the emitter: an emitted event is
queued with a copy of its bytes and handed to the handlers the payload bound, after the stock event code returned;
timers, animators, widget states). One tap must do one thing: a tap on the up arrow zone moves the item up and does not
toggle it, a tap anywhere else on the row toggles it and moves nothing."""
import struct
from harness import *   # noqa: F401,F403  (test/patch.py initialises the harness before loading a module)

VT = {'list_view': LV_VT, 'scroll_view': SV_VT, 'list_item': LI_VT, 'button': BTN_VT, 'image': IMG_VT, 'window': LV_VT}
CLICK = O['EVT_CLICK']
WIN_Y = 30                       # the window sits under the 30 px system bar: screen y = window y + 30
MENU_FILE = '/mnt/data/m1plus/home-menu'
PD_FILE = '/mnt/data/m1plus/pulldown-tiles'
SEC_FILE, DAILY_FILE, SHELF_FILE = '/mnt/data/m1plus/home-sections', '/mnt/data/m1plus/home-daily-mix', '/mnt/data/m1plus/home-recent-albums'
WEEK_FILE = '/mnt/data/m1plus/home-listening-stats'
F_VIS, F_SENS = 4, 8


class AllBound(dict):
    """Machine.bound keeps the last handler of a (widget, event); an emitter keeps them all (stock binds its own UP handler on the list at a press, after ours): every one is kept in .all."""
    def __init__(self): super().__init__(); self.all = {}
    def __setitem__(self, k, v): super().__setitem__(k, v); self.all.setdefault(k, []).append(v)


class TapMachine(StockEventMachine):
    """The Main Menu page as real widget structs, the payload opened on it, stock pointer dispatch on top."""
    WIN_Y, DELIVER = WIN_Y, True

    def __init__(self, data=None, pd=False, sec=False, fs=None):   # pd: the Control Center page (patch/pulldown.c) instead of the Main Menu page; sec: the Sections page (patch/menu.c); fs: more files
        super().__init__()
        self.pd, self.sec, self.path = pd, sec, PD_FILE if pd else SEC_FILE if sec else MENU_FILE
        self.u.mem_write(0x97e9c0, struct.pack('<I', PSYMS['m1plus_scroll_event']))   # the list gesture hook, as built (patch/scroll.c)
        self.widgets, self.bound = {}, AllBound()
        self.tree = asset_tree_raw('m1plus_pulldown.bin' if pd else 'm1plus_sections.bin' if sec else 'm1plus_mainmenu.bin')
        self.n = len(pod_pages.PULLDOWN_TILES if pd else pod_pages.SECTIONS_ROWS if sec else pod_pages.ITEMS)
        self.fs.update(fs or {})
        self.build()
        if data is not None: self.fs[self.path] = data
        self.on_open()

    def leaf(self, name, a0, a1, a2, a3, sp):
        if name == 'widget_dispatch_simple_event': return 0
        return super().leaf(name, a0, a1, a2, a3, sp)

    def deliver(self):
        for owner, evt, raw in self.queue:
            self.fired.append((self.name_of(owner), evt))
            for fn, ctx in list(self.bound.all.get((owner, evt), [])):
                ev = self.alloc(0x30); self.u.mem_write(ev, raw)
                self.call(fn, a0=ctx, a1=ev, count=self.DELIVER_COUNT)
                self.calls_all += self.calls
                self.handled()
        self.queue = []

    # ---- the widget tree, from the asset
    def widget(self, vt, node, parent=0, name=None, emitter=False):
        a = self.alloc(0x180); self.u.mem_write(a, bytes(0x180))
        flags = 0xd & ~(F_SENS if node.get('sensitive') == 'false' else 0)
        for off, v in ((0, node.x), (4, node.y), (8, node.w), (0xc, node.h), (0x24, flags), (0x44, parent), (0x70, vt)): self.setword(a + off, v)
        if emitter:
            em = self.alloc(0x20); self.owner[em] = a; self.setword(a + 0x5c, em)
        if node.name:
            self.widgets[node.name] = a
            self.props[(a, 'x')], self.props[(a, 'w')] = node.x, node.w   # widget_get_prop_int, as the payload reads the arrow's rectangle
        return a

    def build(self):
        t = self.tree
        win = self.widget(VT['window'], t, 0)
        self.setword(win + 4, WIN_Y); self.setword(win + 8, 320); self.setword(win + 0xc, 450)
        self.root = win
        lv_n = next(c for c in t.children if c.type == 'list_view')
        lv = self.widget(LV_VT, lv_n, win)
        sv_n = lv_n.children[0]
        self.sv = sv = self.widget(SV_VT, sv_n, lv, emitter=True)
        self.widgets['pod_scrollview'] = sv
        rows = []
        for r in sv_n.children:
            row = self.widget(LI_VT, r, sv, emitter=True)
            kids = []
            for c in r.children:
                kids.append(self.widget(VT[c.type] if c.type in VT else IMG_VT, c, row, emitter=c.type == 'button'))
            self.kids(row, kids)
            rows.append(row)
        self.kids(sv, rows)
        self.kids(lv, [sv]); self.kids(win, [lv])
        for off, v in ((0x78, sv_n.w), (0x7c, len(rows) * pod_ui.ROW_H), (0xec, 0x615650)): self.setword(sv + off, v)   # virtual size; scroll_view_create's clamp hook
        self.u.mem_write(sv + 0x90, bytes([0, 1, 0]))
        speed = self.word(0x75e544); self.setword(sv + 0x88, speed); self.setword(sv + 0x8c, speed)
        for nm in ('btn_return', 'btn_backtoplayer', 'btn_restore'): self.widgets[nm] = self.alloc(0x80)
        self.props[(sv, 'h')] = lv_n.h
        self.window = win

    def on_open(self):
        on_row = PSYMS['on_row']
        host, target = (pod_pages.APPEARANCE_PAGE, pod_pages.PULLDOWN_PAGE_INDEX) if self.pd else (pod_pages.HOMESET_PAGE, pod_pages.SECTIONS_PAGE_INDEX if self.sec else pod_pages.MENUCFG_PAGE_INDEX)
        rows_s = PSYMS[f'pod_rows_{pod_pages.PAGES.index(host)}']
        mm_i = next(i for i, r in enumerate(host.rows) if r.action == pod_pages.ACT_PAGE and r.arg == target)
        self.call(on_row, a0=rows_s + 12 * mm_i, count=3000000)
        self.sync()

    # ---- what the payload's mocked widget calls changed, written back into the structs the stock code reads
    def sync(self):
        for nm, a in self.widgets.items():
            if (a, 'y') in self.props: self.setword(a + 4, self.props[(a, 'y')])
            f = self.word(a + 0x24)
            if (a, 'visible') in self.props: f = f & ~F_VIS | (F_VIS if self.props[(a, 'visible')] else 0)
            if (a, 'sensitive') in self.props: f = f & ~F_SENS | (F_SENS if self.props[(a, 'sensitive')] else 0)
            self.setword(a + 0x24, f)

    # ---- the window manager's pointer events (StockEventMachine.pointer); the emitted events reach the payload's handlers
    def handled(self): self.sync()

    def play(self, steps):
        self.fired = []
        for s in steps: self.pointer(s[0], s[1], s[2], *s[3:])

    def tap(self, x, y): self.play([('d', x, y, 0), ('u', x, y, 60)])
    def restore(self, yes):   # a tap on the navbar's restore button: the confirm answers `yes`
        self.confirm_yes = yes; self.calls = []; self.click('btn_restore', count=6000000); self.handled()
        return [c[1] for c in self.calls if c[0] == 'confirm']
    def file(self): return self.fs.get(self.path)
    def clicked(self): return [n for n, e in self.fired if e == CLICK]
    def row_y(self, i): return self.props.get((self.widgets[f'pod_row{i}'], 'y'), self.word(self.widgets[f'pod_row{i}'] + 4))


def asset_tree_raw(name):
    import awtk_ui
    return awtk_ui.parse(open(os.path.join(WORK, 'rootfs', 'release/assets/default/raw/ui', name), 'rb').read())


def run(ctx):
    expect = ctx.expect
    m = TapMachine()
    t = m.tree
    ROW_H, HDR_H = pod_ui.ROW_H, pod_pages.HDR_H
    HX, HW, CX = O['SG_HANDLE_X'], O['SG_HANDLE_W'], O['SG_HANDLE_CX']
    row0 = next(w for w in t.walk() if w.name == 'pod_row0')
    mark0, hd0, dim0, lab0 = row0.find('pod_mark0'), row0.find('pod_handle0'), row0.find('pod_dim0'), next(c for c in row0.children if c.type == 'hscroll_label')
    expect(hd0.get('sensitive') == 'false' and mark0.get('sensitive') == 'false' and dim0.get('sensitive') == 'false' and hd0.x + hd0.w // 2 == CX and lab0.x + lab0.w == HX,
           f'the mark, the handle and the veil are pictures (insensitive): the handle is centred at x {CX}, the label ends where its zone x {HX}..{HX + HW - 1} starts')
    lv_y = t.find('pod_listview').y
    m0 = m   # the default page: y_at is where the middle of row i is then (the list is not scrolled)
    y_at = lambda i: lv_y + m0.row_y(i) + ROW_H // 2
    expect(m.file() is None and m.row_y(1) == HDR_H and m.row_y(5) == HDR_H + 4 * ROW_H and m.row_y(0) == HDR_H + 5 * ROW_H + HDR_H, 'the default list: the shown items under the first caption, the hidden ones under the second')
    cap = lambda m, k: m.props.get((m.widgets[f'pod_hdr{k}'], 'y'), 0)
    expect(cap(m, 0) == 0 and cap(m, 1) == HDR_H + 5 * ROW_H, 'the captions: On Home at the top, In Extras under the shown rows')

    # 1. a tap anywhere on a shown row but the handle's zone toggles it
    for x, what in ((4, 'the left edge'), (20, 'the mark'), (lab0.x + 10, 'the label'), (HX - 1, 'the last pixel before the zone')):
        m = TapMachine(); m.tap(x, y_at(3))
        expect(m.file() == b'1245\n' and m.clicked() == ['pod_row3'], f'a tap on {what} (x {x}) hides the item and moves nothing ({m.file()!r})')
    # 2. a hidden row has no handle: the zone is a toggle
    for x in (HX, CX, HX + HW - 1):
        m = TapMachine(); m.tap(x, y_at(0))
        expect(m.file() == b'123450\n', f'a hidden row: a tap in the zone (x {x}) shows it at the end ({m.file()!r})')
    expect(m.row_y(0) == HDR_H + 5 * ROW_H and m.row_y(6) == HDR_H + 6 * ROW_H + HDR_H and m.row_y(1) == HDR_H, 'and the page re-arranged at once (Now Playing is the sixth shown row, the second caption moved down)')
    # 3. a press in a shown row's zone lifts it at once; released where it was: nothing written, nothing toggled
    for x in (HX, CX, HX + HW - 1):
        m = TapMachine(); m.play([('d', x, y_at(3), 0)])
        expect(m.word(PSYMS['m1_lift_sv']) == m.sv, f'a press at x {x} in the handle zone lifts the row: the list\'s sliding is off and the touch grabbed at the list')
        m.play([('u', x, y_at(3), 80)])
        expect(m.file() is None and m.word(PSYMS['m1_lift_sv']) == 0 and m.row_y(3) == HDR_H + 2 * ROW_H and m.states.get(m.widgets['pod_row3']) == 'normal',
               f'released where it was: nothing written (the row\'s own click does nothing), the row in its place and its normal look ({m.file()!r})')
    # 4. the drag: the row follows the finger, the others close up around the empty slot; the drop writes the order
    m = TapMachine()
    m.play([('d', CX, y_at(3), 0), ('m', CX, y_at(3) - 30), ('m', CX, y_at(3) - 60)])
    expect(m.row_y(3) == HDR_H + 2 * ROW_H - 60 and m.row_y(1) == HDR_H and m.row_y(2) == HDR_H + 2 * ROW_H and m.file() is None,
           f'the lifted row is at the finger ({m.row_y(3)}), the others closed up around its slot, nothing is written while it moves')
    m.play([('m', CX, y_at(3) - 2 * ROW_H)])
    ys = [m.row_y(i) for i in (3, 1, 2, 4, 5)]
    expect(ys == [HDR_H, HDR_H + ROW_H, HDR_H + 2 * ROW_H, HDR_H + 3 * ROW_H, HDR_H + 4 * ROW_H], f'two rows up: Artists is the lifted row at the top, the others closed up around its slot ({ys})')
    m.play([('u', CX, y_at(3) - 2 * ROW_H, 80)])
    ys = [m.row_y(i) for i in (3, 1, 2, 4, 5)]
    expect(m.file() == b'31245\n' and ys == [HDR_H + k * ROW_H for k in range(5)] and m.word(PSYMS['m1_lift_sv']) == 0 and m.states.get(m.widgets['pod_row3']) == 'normal',
           f'the drop writes the order and the rows stay in it ({m.file()!r}, {ys})')
    m = TapMachine(); m.play([('d', CX, y_at(2), 0), ('m', CX, y_at(2) + 100), ('m', CX, y_at(2) + 2 * ROW_H), ('u', CX, y_at(2) + 2 * ROW_H, 80)])
    expect(m.file() == b'13425\n', f'a row dragged two places down (Albums below Songs and Playlists... two rows): {m.file()!r}')
    m = TapMachine(); m.play([('d', CX, y_at(1), 0), ('m', CX, y_at(1) + 400), ('u', CX, y_at(1) + 400, 80)])
    expect(m.file() == b'23451\n' and m.row_y(0) == HDR_H + 5 * ROW_H + HDR_H, f'dragged far below: it lands in the last shown slot, never among the hidden rows ({m.file()!r})')
    m = TapMachine(); m.play([('d', CX, y_at(5), 0), ('m', CX, y_at(5) - 400), ('u', CX, y_at(5) - 400, 80)])
    expect(m.file() == b'51234\n', f'dragged far above: the first slot ({m.file()!r})')
    m = TapMachine(); m.fail.add(('write', MENU_FILE + '.tmp')); m.play([('d', CX, y_at(3), 0), ('m', CX, y_at(3) - 2 * ROW_H), ('u', CX, y_at(3) - 2 * ROW_H, 80)])
    expect(m.file() is None and m.row_y(3) == HDR_H + 2 * ROW_H and m.row_y(1) == HDR_H and m.word(PSYMS['m1_lift_sv']) == 0, 'a drop that could not be saved: the file as it was and the rows back in their places')
    # the edge: a finger near the bottom of the list starts the timer, a tick scrolls the list and places the rows again
    m = TapMachine(); m.play([('d', CX, y_at(3), 0), ('m', CX, lv_y + 340)])
    tick = [c for c in m.calls_all if c[0] == 'timer_add' and c[2] == O['SG_EDGE_MS']]
    expect(len(tick) >= 1 and tick[-1][1] > 0xb00000, 'a finger within SG_EDGE of the bottom of the list arms the edge timer')
    m.calls = []; m.call(tick[-1][1], a0=0, count=2000000)
    expect(('widget_set_prop_int', m.sv, 'yoffset', O['SG_EDGE_STEP']) in m.calls and 'widget_move' in m.names(), 'a tick scrolls the list by one step and places the rows again (the lift\'s moved callback)')
    # 5. an abort writes nothing and puts the row back
    m = TapMachine(); m.play([('d', CX, y_at(3), 0), ('m', CX, y_at(3) - 2 * ROW_H)]); m.pointer('u', CX, y_at(3) - 2 * ROW_H, 40, abort=True)
    expect(m.file() is None and m.row_y(3) == HDR_H + 2 * ROW_H and m.row_y(1) == HDR_H and m.word(PSYMS['m1_lift_sv']) == 0, 'an abort: nothing written, the row back, the list slides again')
    # 6. a drag that starts outside the zone is the list\'s: no toggle, no lift
    for name, steps in (('a swipe', [('d', 20, y_at(3), 0), ('m', 20, y_at(3) + 25), ('m', 20, y_at(3) + 50), ('u', 20, y_at(3) + 70, 40)]),
                        ('a slow scroll', [('d', 20, y_at(3), 0)] + [('m', 20, y_at(3) + 6 * i) for i in range(1, 15)] + [('u', 20, y_at(3) + 90, 300)])):
        m = TapMachine(); m.play(steps)
        expect(m.file() is None and m.word(PSYMS['m1_lift_sv']) == 0 and m.row_y(3) == HDR_H + 2 * ROW_H, f'{name} that starts outside the handle zone: no lift, no toggle, no move ({m.file()!r})')
    # 7. a failed save changes nothing for a toggle either
    m = TapMachine(); m.fail.add(('write', MENU_FILE + '.tmp')); m.tap(20, y_at(3))
    expect(m.file() is None and m.row_y(3) == HDR_H + 2 * ROW_H, 'a failed save (a tap) is undone')
    # 8. the navbar's restore button: the confirm, then the default list in the default order; the off part kept but for the items now shown
    nb = t.find('navigationbar_view')
    rb = next((c for c in nb.children if c.name == 'btn_restore'), None)
    expect(rb is not None and (rb.x, rb.w) == (O['NAV_VIEW_X'], O['NAV_VIEW_W']) and rb.get('style:normal:icon') == 'pod_nav_restore' and rb.get('style:pressed:icon') == 'pod_nav_restore_down',
           'the page has a restore button on the 214 slot, the capsule\'s left cap, with its own name')
    saved = b'0a-1b\n'
    m = TapMachine(saved); asked = m.restore(False)
    expect(asked == ['Restore the default Main Menu?'] and m.file() == saved and m.row_y(0) == HDR_H and m.word(PSYMS['m1_lift_sv']) == 0, f'No: nothing is written, the rows stay ({asked}, {m.file()!r})')
    m = TapMachine(saved); m.props[(m.sv, 'yoffset')] = 120; m.restore(True)
    expect(m.file() == b'12345-b\n' and m.row_y(1) == HDR_H and m.row_y(5) == HDR_H + 4 * ROW_H and m.row_y(0) == HDR_H + 5 * ROW_H + HDR_H and m.props[(m.sv, 'yoffset')] == 0 and m.word(PSYMS['m1_lift_sv']) == 0
           and m.states.get(m.widgets['pod_row1']) != 'pressed', f'Yes: the default list in the default order, Extras still turned off for the item that stays hidden, the list back at the top ({m.file()!r})')
    m = TapMachine(saved); m.fail.add(('write', MENU_FILE + '.tmp')); m.restore(True)
    expect(m.file() == saved and m.row_y(0) == HDR_H, 'Yes with a failed save: the file and the rows as they were')
    m = TapMachine(); m.restore(True); m.tap(20, y_at(3))
    expect(m.file() == b'1245\n', f'the page keeps working after a restore ({m.file()!r})')
    pulldown_tests(ctx)
    sections_tests(ctx)


def pulldown_tests(ctx):
    """The Control Center page (patch/pulldown.c) takes the same lift through patch/lift.c: a tap toggles, the handle drags, the drop writes the file."""
    expect = ctx.expect
    ROW_H, HDR_H = pod_ui.ROW_H, pod_pages.HDR_H
    HX, HW, CX = O['SG_HANDLE_X'], O['SG_HANDLE_W'], O['SG_HANDLE_CX']
    S = pod_pages.PULLDOWN_SLOTS
    new = lambda data=None: TapMachine(data, pd=True)
    y_at = lambda m, i: m.tree.find('pod_listview').y + m.row_y(i) + ROW_H // 2
    m = new()
    expect(m.file() is None and m.row_y(1) == HDR_H + ROW_H and m.row_y(S) == HDR_H + S * ROW_H + HDR_H, 'the default list: the eight stock tiles under the first caption, ours under the second')
    lab = next(c for c in m.tree.find('pod_row0').children if c.type == 'hscroll_label')
    for x, what in ((4, 'the left edge'), (20, 'the mark'), (lab.x + 10, 'the label'), (HX - 1, 'the last pixel before the zone')):
        m = new(); m.tap(x, y_at(m, 3))
        expect(m.file() == b'0124567-389abcdef\n' and m.clicked() == ['pod_row3'], f'a tap on {what} (x {x}) hides the tile and moves nothing ({m.file()!r})')
    m = new(); m.tap(CX, y_at(m, 8))
    expect(m.file() is None and m.row_y(8) == HDR_H + S * ROW_H + HDR_H, 'a ninth tile is refused (the toast): nothing written, nothing moved')
    for x in (HX, CX, HX + HW - 1):
        m = new(b'01-234567\n'); m.tap(x, y_at(m, 2))
        expect(m.file() == b'012-3456789abcdef\n' and m.row_y(2) == HDR_H + 2 * ROW_H, f'a hidden row has no handle: a tap in the zone (x {x}) shows it at the end ({m.file()!r})')
    m = new(); m.play([('d', CX, y_at(m, 3), 0)])
    expect(m.word(PSYMS['m1_lift_sv']) == m.sv, 'a press in a shown row\'s handle zone lifts it at once')
    m.play([('u', CX, y_at(m, 3), 80)])
    expect(m.file() is None and m.word(PSYMS['m1_lift_sv']) == 0 and m.row_y(3) == HDR_H + 3 * ROW_H, 'released where it was: nothing written, nothing toggled')
    m = new(); y3 = y_at(m, 3)
    m.play([('d', CX, y3, 0), ('m', CX, y3 - 30), ('m', CX, y3 - 2 * ROW_H)])
    ys = [m.row_y(i) for i in (0, 3, 1, 2, 4)]
    expect(ys == [HDR_H + k * ROW_H for k in range(5)] and m.file() is None, f'the lifted row is at its slot, the others closed up around it; nothing is written while it moves ({ys})')
    m.play([('u', CX, y3 - 2 * ROW_H, 80)])
    expect(m.file() == b'03124567-89abcdef\n' and m.states.get(m.widgets['pod_row3']) == 'normal', f'the drop writes the order ({m.file()!r})')
    m = new(); y1 = y_at(m, 1); m.play([('d', CX, y1, 0), ('m', CX, y1 + 600), ('u', CX, y1 + 600, 80)])
    expect(m.file() == b'02345671-89abcdef\n', f'dragged far below: the last shown slot, never among the hidden rows ({m.file()!r})')
    m = new(); y5 = y_at(m, 5); m.play([('d', CX, y5, 0), ('m', CX, y5 - 600), ('u', CX, y5 - 600, 80)])
    expect(m.file() == b'50123467-89abcdef\n', f'dragged far above: the first slot ({m.file()!r})')
    m = new(); m.fail.add(('write', PD_FILE + '.tmp')); y3 = y_at(m, 3); m.play([('d', CX, y3, 0), ('m', CX, y3 - 2 * ROW_H), ('u', CX, y3 - 2 * ROW_H, 80)])
    expect(m.file() is None and m.row_y(3) == HDR_H + 3 * ROW_H and m.row_y(1) == HDR_H + ROW_H and m.word(PSYMS['m1_lift_sv']) == 0, 'a drop that could not be saved: the file as it was and the rows back in their places')
    m = new(); y3 = y_at(m, 3); m.play([('d', CX, y3, 0), ('m', CX, y3 - 2 * ROW_H)]); m.pointer('u', CX, y3 - 2 * ROW_H, 40, abort=True)
    expect(m.file() is None and m.row_y(3) == HDR_H + 3 * ROW_H and m.word(PSYMS['m1_lift_sv']) == 0, 'an abort: nothing written, the row back, the list slides again')
    m = new(); y3 = y_at(m, 3); m.play([('d', 20, y3, 0), ('m', 20, y3 + 25), ('m', 20, y3 + 50), ('u', 20, y3 + 70, 40)])
    expect(m.file() is None and m.word(PSYMS['m1_lift_sv']) == 0 and m.row_y(3) == HDR_H + 3 * ROW_H, 'a swipe that starts outside the handle zone: no lift, no toggle, no move')
    # the navbar's restore button: the confirm, then the default tiles in the default order
    rb = next((c for c in m.tree.find('navigationbar_view').children if c.name == 'btn_restore'), None)
    expect(rb is not None and (rb.x, rb.w) == (O['NAV_VIEW_X'], O['NAV_VIEW_W']) and rb.get('style:normal:icon') == 'pod_nav_restore', 'the page has a restore button on the 214 slot with its own name')
    saved = b'9a-012345678bcdef\n'
    m = new(saved); asked = m.restore(False)
    expect(asked == ['Restore the default controls?'] and m.file() == saved and m.row_y(9) == HDR_H, f'No: nothing is written, the rows stay ({asked}, {m.file()!r})')
    m = new(saved); m.props[(m.sv, 'yoffset')] = 120; m.restore(True)
    expect(m.file() == b'01234567-89abcdef\n' and m.row_y(0) == HDR_H and m.row_y(7) == HDR_H + 7 * ROW_H and m.row_y(8) == HDR_H + S * ROW_H + HDR_H and m.props[(m.sv, 'yoffset')] == 0 and m.word(PSYMS['m1_lift_sv']) == 0,
           f'Yes: the eight stock tiles in stock order, ours hidden, the list back at the top ({m.file()!r})')
    m = new(saved); m.fail.add(('write', PD_FILE + '.tmp')); m.restore(True)
    expect(m.file() == saved and m.row_y(9) == HDR_H, 'Yes with a failed save: the file and the rows as they were')
    m = new(); m.restore(True); m.tap(20, y_at(m, 3))
    expect(m.file() == b'0124567-389abcdef\n', f'the page keeps working after a restore ({m.file()!r})')


def sections_tests(ctx):
    """Settings > Home Screen > Sections (patch/menu.c menu_sections_opened, patch/lift.c single list): three Edit-mode rows, a tap toggles the setting, the handle moves a row, an off row stays in place."""
    expect = ctx.expect
    ROW_H, HDR_H = pod_ui.ROW_H, pod_pages.HDR_H
    HX, CX = O['SG_HANDLE_X'], O['SG_HANDLE_CX']
    files = {'daily': DAILY_FILE, 'shelf': SHELF_FILE, 'week': WEEK_FILE}
    new = lambda order=None, **fs: TapMachine(order, sec=True, fs={files[k]: v for k, v in fs.items()})
    y_at = lambda m, i: m.tree.find('pod_listview').y + m.row_y(i) + ROW_H // 2
    img = lambda m, n: [c[2] for c in m.calls_all + m.calls if c[0] == 'image_base_set_image' and c[1] == m.widgets[n]][-1:]
    vis = lambda m, n: m.props.get((m.widgets[n], 'visible'))
    m = new()
    t = m.tree
    expect([c.name for c in t.find('pod_scrollview').children if c.name.startswith('pod_hdr')] == ['pod_hdr0'] and 'pod_hdr1' not in m.widgets and [pod_i18n.shown_english(c.children[0]) for c in t.find('pod_scrollview').children if c.name == 'pod_hdr0'] == pod_pages.SECTIONS_TITLES == ['Below the Menu'],
           'the page has the one caption Below the Menu')
    expect(m.file() is None and m.row_y(0) == HDR_H and m.row_y(1) == HDR_H + ROW_H and m.row_y(2) == HDR_H + 2 * ROW_H and m.props.get((m.widgets['pod_hdr0'], 'y'), 0) == 0 and all(vis(m, f'pod_dim{i}') == 0 and vis(m, f'pod_handle{i}') == 1 and img(m, f'pod_mark{i}') == ['selected'] for i in range(3)),
           'no files: Daily Mix, Recent Albums, Listening Stats, all on (marks, no veil), all with a handle, nothing written')
    # a tap toggles the row's own setting; the row stays in place with its handle, the veil shows
    for x, what in ((4, 'the left edge'), (20, 'the mark'), (HX - 1, 'the last pixel before the zone')):
        m = new(); m.tap(x, y_at(m, 0))
        expect(m.fs.get(DAILY_FILE) == b'0\n' and SHELF_FILE not in m.fs and m.file() is None and m.clicked() == ['pod_row0'] and img(m, 'pod_mark0') == ['unselect'] and vis(m, 'pod_dim0') == 1 and vis(m, 'pod_handle0') == 1
               and m.row_y(0) == HDR_H and m.row_y(1) == HDR_H + ROW_H, f'a tap on {what} (x {x}) turns Daily Mix off: its file, the mark, the veil; the row stays and keeps its handle')
    m = new(); m.tap(20, y_at(m, 1))
    expect(m.fs.get(SHELF_FILE) == b'0\n' and DAILY_FILE not in m.fs and img(m, 'pod_mark1') == ['unselect'] and vis(m, 'pod_dim1') == 1 and vis(m, 'pod_dim0') == 0, 'a tap on Recent Albums turns Recent Albums off')
    m.tap(20, y_at(m, 1))
    expect(m.fs.get(SHELF_FILE) == b'1\n' and img(m, 'pod_mark1') == ['selected'] and vis(m, 'pod_dim1') == 0, 'and on again')
    m = new(); m.tap(20, y_at(m, 2))
    expect(m.fs.get(WEEK_FILE) == b'0\n' and DAILY_FILE not in m.fs and SHELF_FILE not in m.fs and m.file() is None and img(m, 'pod_mark2') == ['unselect'] and vis(m, 'pod_dim2') == 1 and vis(m, 'pod_handle2') == 1 and vis(m, 'pod_dim0') == 0,
           'a tap on Listening Stats turns the Listening Stats card off: its file, the mark, the veil, the handle stays')
    m.tap(20, y_at(m, 2))
    expect(m.fs.get(WEEK_FILE) == b'1\n' and img(m, 'pod_mark2') == ['selected'] and vis(m, 'pod_dim2') == 0, 'and on again')
    m = new(); m.fail.add(('write', DAILY_FILE + '.tmp')); m.tap(20, y_at(m, 0))
    expect(DAILY_FILE not in m.fs and img(m, 'pod_mark0') != ['unselect'] and not vis(m, 'pod_dim0'), 'a failed save changes nothing')
    m = new(daily=b'0\n', shelf=b'0\n', week=b'0\n')
    expect(all(img(m, f'pod_mark{i}') == ['unselect'] and vis(m, f'pod_dim{i}') == 1 and vis(m, f'pod_handle{i}') == 1 for i in range(3)),
           'all off: all marks off, all veils, all handles')
    # the order: the saved value, any other content is the default; remembered while a section is off
    # (the letters in turn, unknown or repeated ones skipped, the sections not named after them in the default order d, r, l)
    for content, order in ((b'r\n', 'rdl'), (b'r', 'rdl'), (b'd\n', 'drl'), (b'x', 'drl'), (b'', 'drl'), (b'rx', 'rdl'), (b'l\n', 'ldr'), (b'rld\n', 'rld'), (b'lrd', 'lrd'), (b'ldr\n', 'ldr'), (b'rr\n', 'rdl'), (b'xlx', 'ldr')):
        m = new(content, daily=b'0\n'); ys = tuple(m.row_y(i) for i in range(3))
        want = tuple(HDR_H + order.index(c) * ROW_H for c in 'drl')
        expect(ys == want, f'order file {content!r}: the rows in the order {order} (Daily Mix off, still in its place) ({ys})')
    # a press in the handle zone lifts the row, released where it was: nothing is written or toggled
    m = new(); y0 = y_at(m, 0); m.play([('d', CX, y0, 0)])
    expect(m.word(PSYMS['m1_lift_sv']) == m.sv, 'a press in the handle zone lifts the row')
    m.play([('u', CX, y0, 80)])
    expect(m.file() is None and DAILY_FILE not in m.fs and m.word(PSYMS['m1_lift_sv']) == 0 and m.row_y(0) == HDR_H, 'released where it was: nothing written, nothing toggled')
    # the drag swaps the two and saves the order
    m = new(); y0 = y_at(m, 0)
    m.play([('d', CX, y0, 0), ('m', CX, y0 + 30), ('m', CX, y0 + ROW_H)])
    expect(m.row_y(1) == HDR_H and m.file() is None, 'the other row closes up around the lifted one, nothing is written while it moves')
    m.play([('u', CX, y0 + ROW_H, 80)])
    expect(m.file() == b'rdl\n' and m.row_y(1) == HDR_H and m.row_y(0) == HDR_H + ROW_H and m.row_y(2) == HDR_H + 2 * ROW_H and m.states.get(m.widgets['pod_row0']) == 'normal' and DAILY_FILE not in m.fs and SHELF_FILE not in m.fs,
           f'the drop saves the order (Daily Mix down one row: rdl) and nothing else ({m.file()!r})')
    m = new(); y1 = y_at(m, 1); m.play([('d', CX, y1, 0), ('m', CX, y1 - 400), ('u', CX, y1 - 400, 80)])
    expect(m.file() == b'rdl\n' and m.row_y(1) == HDR_H, f'Recent Albums dragged up: first ({m.file()!r})')
    m = new(); y2 = y_at(m, 2); m.play([('d', CX, y2, 0), ('m', CX, y2 - 400), ('u', CX, y2 - 400, 80)])
    expect(m.file() == b'ldr\n' and m.row_y(2) == HDR_H and m.row_y(0) == HDR_H + ROW_H and m.row_y(1) == HDR_H + 2 * ROW_H, f'Listening Stats dragged to the top: ldr ({m.file()!r})')
    m = new(b'r\n'); y1 = y_at(m, 0); m.play([('d', CX, y1, 0), ('m', CX, y1 - 400), ('u', CX, y1 - 400, 80)])
    expect(m.file() == b'drl\n' and m.row_y(0) == HDR_H, f'Daily Mix dragged up from the second place: back to the default order ({m.file()!r})')
    m = new(); y0 = y_at(m, 2); m.play([('d', CX, y0, 0), ('m', CX, y0 + 400), ('u', CX, y0 + 400, 80)])
    expect(m.file() is None and m.row_y(2) == HDR_H + 2 * ROW_H, 'the last row dragged far below: it lands in the last slot, the order as it was, nothing written')
    m = new(); y0 = y_at(m, 0); m.play([('d', CX, y0, 0), ('m', CX, y0 + 400), ('u', CX, y0 + 400, 80)])
    expect(m.file() == b'rld\n', 'the first row dragged far below: the last slot (rld)')
    m = new(daily=b'0\n'); y0 = y_at(m, 0); m.play([('d', CX, y0, 0), ('m', CX, y0 + ROW_H), ('u', CX, y0 + ROW_H, 80)])
    expect(m.file() == b'rdl\n' and m.fs.get(DAILY_FILE) == b'0\n', 'a row that is off is dragged by its handle too: the order follows, the setting stays off')
    m = new(); m.fail.add(('write', SEC_FILE + '.tmp')); y0 = y_at(m, 0); m.play([('d', CX, y0, 0), ('m', CX, y0 + ROW_H), ('u', CX, y0 + ROW_H, 80)])
    expect(m.file() is None and m.row_y(0) == HDR_H and m.row_y(1) == HDR_H + ROW_H and m.word(PSYMS['m1_lift_sv']) == 0, 'a drop that could not be saved: the file as it was and the rows back in their places')
    m = new(); y0 = y_at(m, 0); m.play([('d', CX, y0, 0), ('m', CX, y0 + ROW_H)]); m.pointer('u', CX, y0 + ROW_H, 40, abort=True)
    expect(m.file() is None and m.row_y(0) == HDR_H and m.word(PSYMS['m1_lift_sv']) == 0, 'an abort: nothing written, the row back')
    # the navbar's restore button
    rb = next((c for c in t.find('navigationbar_view').children if c.name == 'btn_restore'), None)
    expect(rb is not None and (rb.x, rb.w) == (O['NAV_VIEW_X'], O['NAV_VIEW_W']) and rb.get('style:normal:icon') == 'pod_nav_restore', 'the page has a restore button on the 214 slot with its own name')
    saved = dict(daily=b'0\n', shelf=b'0\n', week=b'0\n')
    m = new(b'r\n', **saved); asked = m.restore(False)
    expect(asked == ['Restore the default sections?'] and m.file() == b'r\n' and all(m.fs[f] == b'0\n' for f in (DAILY_FILE, SHELF_FILE, WEEK_FILE)) and m.row_y(1) == HDR_H, f'No: nothing is written, the rows stay ({asked})')
    m = new(b'rld\n', **saved); m.props[(m.sv, 'yoffset')] = 120; m.restore(True)
    expect(m.file() == b'drl\n' and all(m.fs[f] == b'1\n' for f in (DAILY_FILE, SHELF_FILE, WEEK_FILE)) and tuple(m.row_y(i) for i in range(3)) == (HDR_H, HDR_H + ROW_H, HDR_H + 2 * ROW_H)
           and all(img(m, f'pod_mark{i}') == ['selected'] and vis(m, f'pod_dim{i}') == 0 for i in range(3)) and m.props[(m.sv, 'yoffset')] == 0, 'Yes: all three on, the default order drl written, the list back at the top')
    m = new(); m.restore(True); m.tap(20, y_at(m, 0))
    expect(m.fs.get(DAILY_FILE) == b'0\n', 'the page keeps working after a restore')
