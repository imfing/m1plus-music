"""Stock window manager & list_view layout/pointer harness (shared with test/pod/playmore.py): demo's own widget_layout,
scroll_view and list_view layout code (children_layouter_list_view), the list_view's paint-children hook, the default
painter, widget_restack/visible/move and the pointer path (widget_on_pointer_down / _move / _up with the window_base
abort a dialog's TO_BACKGROUND sends) run under Unicorn on a tree of real widget structs."""
import struct
from harness import *   # noqa: F401,F403  (test/patch.py initialises the harness before loading a module)

LEAVES = {**STOCK_LEAVES, 0x6f5a6c: 'darray_push', 0x6f5f70: 'darray_deinit', 0x67b3dc: 'window_base_set_need_relayout', 0x679dc4: 'window_base_cast',
          0x66b8bc: 'widget_get_prop', 0x64772c: 'canvas_get_width', 0x647754: 'canvas_get_height',
          0x64799c: 'canvas_is_rect_in_clip_rect', 0x671e08: 'widget_paint'}
STOCK = ('widget_move', 'widget_resize', 'widget_set_visible', 'widget_get_visible', 'widget_set_sensitive', 'widget_set_need_relayout_children',
         'widget_count_children', 'widget_get_child', 'widget_get_type')   # pinned for the payload, but here the real stock code runs
LAYOUTER_VT, LV_HOOK, PAINT_HOOK, PAINT_DEFAULT = 0x908e30, 0x6102fc, 0x610364, 0x678890
CHECK_AND_LAYOUT = 0x67bc80       # window_manager_check_and_layout: the main loop calls it before every paint (@0x697bf4), the snapshots too (@0x693394)
ROW_H, ITEMS = 52, len(pod_pages.ITEMS)
MENU_ROWS, EX = ITEMS + 1, ITEMS   # the menu's rows; the Extras row is the last, its index the item count
LCD_W, LCD_H = 320, 480
SAVED = '/mnt/data/m1plus/home-menu'


class SM(StockEventMachine):
    """The machine: demo's code and data, the payload and the mocks. fixed False: the arrangement V2.1mY left (see the module doc)."""
    LEAVES = LEAVES
    EXTRA = ("widget_animator_destroy",)

    def __init__(self, fixed=True):
        super().__init__()
        self.fixed = fixed
        for n in STOCK + (("widget_restack",) if fixed else ()):
            if n in pod.FUNCTIONS: self.handlers.pop(pod.FUNCTIONS[n][2], None)
        self.win, self.painted, self.canvas_h = 0, [], LCD_H

    def _hook(self, u, address, size, _):
        name = self.handlers.get(address)
        if name == "widget_set_prop_int":   # scroll_view_set_prop's two stores (virtual_h @0x7c, yoffset @0x84; the scroll bar callback left out)
            a0, a1, a2 = (u.reg_read(r) for r in (UC_MIPS_REG_A0, UC_MIPS_REG_A1, UC_MIPS_REG_A2))
            prop = self.read_cstr(a1)
            self.log.append(("prop", prop, struct.unpack("<i", struct.pack("<I", a2))[0]))
            if prop == "yslidable":   # a byte of the struct (SC_YSLIDE 0x91): the stock MOVE and the payload's UP read it; props keeps it for widget_get_prop_int
                self.u.mem_write(a0 + 0x91, bytes([a2 & 0xff])); self.props[(a0, prop)] = a2
            else:
                self.setword(a0 + {"virtual_h": 0x7c, "yoffset": 0x84}[prop], a2)
            u.reg_write(UC_MIPS_REG_V0, 0); u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))
            return
        super()._hook(u, address, size, _)

    def leaf(self, name, a0, a1, a2, a3, sp):
        if name == "widget_get_window": return self.win
        if name == "window_base_cast": return a0
        if name == "window_base_set_need_relayout":
            self.u.mem_write(a0 + 0xcc, bytes([a1 & 1])); self.log.append(("relayout", a1))
        elif name == "widget_get_prop": return 0x10          # no layout_w / layout_h: the parent's size
        elif name == "canvas_get_width": return LCD_W
        elif name == "canvas_get_height": return self.canvas_h
        elif name == "canvas_is_rect_in_clip_rect":         # the clip is the whole screen
            sx = lambda v: struct.unpack("<i", struct.pack("<I", v))[0]
            x, y, w, h = sx(a1), sx(a2), sx(a3), sx(self.word(sp + 16))
            return int(x < LCD_W and y < LCD_H and x + w > 0 and y + h > 0)
        elif name == "widget_paint": self.painted.append(a0)
        elif name == "darray_init":
            for off, v in ((0, 0), (4, max(a1, 1)), (8, self.alloc(4 * max(a1, 1))), (0xc, 0), (0x10, 0)): self.setword(a0 + off, v)
        elif name == "darray_push":
            n, elms = self.word(a0), self.word(a0 + 8)
            self.setword(elms + 4 * n, a1); self.setword(a0, n + 1)
        else: return super().leaf(name, a0, a1, a2, a3, sp)
        return 0

    def build(self, rows=MENU_ROWS, lvy=10, lvh=430, main=False, pad=False, hdrs=False):
        """window > list_view > scroll_view > rows as m1plus_menu.bin lays them out in the Home instance (lvy 10, lvh 430); main: the
        Main Menu page's rows, each with its mark, handle and veil, and its two captions, under a navbar (list_view at 50, 400 px)."""
        if main: rows, lvy, lvh, hdrs = ITEMS, 50, 400, True
        self.root = self.win = self.widget(LI_VT, 0, 0, 320, 450)
        self.lv = self.widget(LV_VT, 0, lvy, 320, lvh, self.root)
        self.sv = sv = self.widget(SV_VT, 0, 0, 310, lvh, self.lv)
        self.kids(self.root, [self.lv]); self.kids(self.lv, [sv])
        self.rows = [self.widget(LI_VT, 0, i * ROW_H, 310, ROW_H, sv, emitter=True) for i in range(rows)]
        self.pad = None
        if pad:   # the menu's trailing spacer row pod_pad (the mini player bar's list padding): hidden in the asset, the last child, O['MB_PAD'] high
            self.pad = self.widget(LI_VT, 0, rows * ROW_H, 310, O['MB_PAD'], sv); self.u.mem_write(self.pad + 0x24, struct.pack('<H', 0x1))   # enabled, not visible, not sensitive
        self.hdrs = []
        if hdrs:   # the Extras page's section headers pod_hdr0..4 (tools/pod_ui.py extras_headers): hidden views HDR_H high after the rows, which the list_view layouter sums with their own heights
            self.hdrs = [self.widget(LI_VT, 0, 0, 310, pod_pages.HDR_H, sv) for _ in (pod_pages.MENUCFG_TITLES if main else pod_pages.EXTRAS_GROUPS)]
            for h in self.hdrs: self.u.mem_write(h + 0x24, struct.pack('<H', 0x1))
        self.kids(sv, self.rows + self.hdrs + ([self.pad] if pad else []))
        for off, v in ((0x78, 310), (0x7c, rows * ROW_H), (0xec, 0x615650), (0xf0, LV_HOOK), (0xf4, PAINT_HOOK)): self.setword(sv + off, v)   # what list_view_on_add_child leaves
        self.u.mem_write(sv + 0x90, bytes([0, 1, 0]))
        speed = self.word(0x75e544); self.setword(sv + 0x88, speed); self.setword(sv + 0x8c, speed)
        for off, v in ((0x7c, ROW_H), (0x84, sv)): self.setword(self.lv + off, v)   # list_view: default_item_height 52, its scroll_view
        lay = self.alloc(0x1c); self.u.mem_write(lay, bytes(0x1c)); self.setword(lay + 0xc, LAYOUTER_VT); self.u.mem_write(lay + 0x1a, bytes([4]))
        self.setword(sv + 0x64, lay)                                                   # "list_view(m=0,s=0)", as the layout hook installs it
        self.widgets = {'pod_scrollview': sv, **{f'pod_row{i}': r for i, r in enumerate(self.rows)}, **({'pod_pad': self.pad} if pad else {}), **{f'pod_hdr{g}': h for g, h in enumerate(self.hdrs)}}
        if main:
            for i, r in enumerate(self.rows):
                kids = []
                for k in ('mark', 'handle', 'dim'):
                    w = self.widget(IMG_VT, 240, 12, 40, 40, r); kids.append(w); self.widgets[f'pod_{k}{i}'] = w
                self.kids(r, kids)
            self.props[(sv, 'h')] = lvh
        self.wm = self.widget(LI_VT, 0, 0, 320, 480); self.kids(self.wm, [self.root])

    # ---- the window manager
    def relayout(self):
        """window_manager_check_and_layout: what the main loop does before every paint (and the snapshot before it paints the page)."""
        self.log = []
        self.call(CHECK_AND_LAYOUT, a0=self.wm, count=4000000)
        return self.log

    def mark(self): self.u.mem_write(self.root + 0xcc, bytes([1]))   # window_base_set_need_relayout(window, 1)
    def marked(self): return bool(self.u.mem_read(self.root + 0xcc, 1)[0])

    def paint(self, d=None):
        """The rows scroll_view_on_paint_children paints: its hook (list_view's, stock) if set, else the default painter."""
        c = self.alloc(0x40); self.u.mem_write(c, bytes(0x40))
        self.setword(c, self.s32(self.lv) + self.s32(self.sv) - self.s32(self.sv + 0x80))
        self.setword(c + 4, 30 + self.s32(self.lv + 4) + self.s32(self.sv + 4) - (self.yoff() if d is None else d))   # 30: the system bar
        self.painted = []
        self.call(self.word(self.sv + 0xf4) or PAINT_DEFAULT, a0=self.sv, a1=c, count=4000000)
        return [self.rows.index(r) for r in self.painted]

    # ---- reading the page
    def yoff(self): return self.s32(self.sv + 0x84)
    def vh(self): return self.s32(self.sv + 0x7c)
    def wa(self): return self.word(self.sv + 0xe8)
    def shown(self, r): return bool(struct.unpack('<H', self.u.mem_read(r + 0x24, 2))[0] & 4)
    def order(self): return [i for _, i in sorted((self.s32(r + 4), i) for i, r in enumerate(self.rows) if self.shown(r))]
    def hdr_ys(self): return {g: self.s32(h + 4) for g, h in enumerate(self.hdrs) if self.shown(h)}
    def ys(self): return {i: self.s32(r + 4) for i, r in enumerate(self.rows) if self.shown(r)}
    def stack(self):
        arr = self.word(self.sv + 0x58); elms = self.word(arr + 8)
        return [self.rows.index(c) if c in self.rows else f'hdr{self.hdrs.index(c)}' if c in self.hdrs else 'pad' for c in (self.word(elms + 4 * i) for i in range(self.word(arr)))]


def run(ctx):
    expect = ctx.expect
    # -- what the stock list_view / window manager code is ---------------------------------------------------------------
    d = built_demo_bytes(); image = bytearray(d)
    word = lambda a: struct.unpack_from('<I', d, pod.fileoff(image, a))[0]
    for a, w, what in ((0x610364, 0x3c1c0040, 'list_view paint hook prologue (lui gp, 0x3f)'), (0x610368, 0x279c81ec, 'list_view paint hook prologue (addiu gp, gp, 0x7d6c)'),
                       (0x610f08, 0x24630364, 'list_view_on_add_child: v1 = 0x610364'), (0x610f10, 0xac4300f4, 'list_view_on_add_child: sw v1, 0xf4(v0)'),
                       (0x6150d0, 0x8e7900f4, 'scroll_view_on_paint_children: lw t9, 0xf4(s3)'), (0x671f6c, 0x8e020070, 'widget_paint: lw v0, 0x70(s0)'),
                       (0x6102fc, 0x3c1c0040, 'list_view layout hook prologue (installed in sv + 0xf0)')):
        expect(word(a) == w, f'pinned {a:#x} ({what})')
    bal = word(0x697bf4)   # bal imm16: pc + 4 + 4 * imm
    expect(bal >> 16 == 0x0411 and 0x697bf4 + 4 + 4 * struct.unpack('<h', struct.pack('<H', bal & 0xffff))[0] == CHECK_AND_LAYOUT,
           'pinned 0x697bf4: the main loop calls window_manager_check_and_layout (0x67bc80) before every window_manager_paint')
    expect('SV_VTABLE' in pod.DATA and pod.DATA['SV_VTABLE'] == (SV_VT, 'g_scroll_view_vtable') and pod.DATA['LV_PAINT_HOOK'][0] == PAINT_HOOK,
           'the payload knows the scroll_view vtable and the list_view paint hook')

    # -- 1. stock list_view relayout & pull-down pointer abort ------------------------------------------------------------
    n = 9
    m = SM(True); m.build(rows=n); m.mark(); m.relayout()
    want = list(range(n))
    expect(m.order() == want and m.vh() == n * ROW_H and m.ys() == {i: i * ROW_H for i in want} and not m.marked(),
           f'stock list_view relayout stacks {n} rows cleanly (virtual_h {m.vh()})')
    for ys_ in ((34, 42), (34, 42, 58)):
        m = SM(True); m.build(rows=n); m.mark(); m.relayout()
        m.pointer('d', 100, 30, 0)
        for y in ys_: m.pointer('m', 100, y)
        expect(m.word(m.root + 0x4c) != 0 and m.word(m.lv + 0x4c) != 0, f'pull-down after {len(ys_)} moves: the list owns the finger')
        m.pointer('u', 100, ys_[-1], 16, abort=True)
        expect(m.word(m.root + 0x4c) == 0 and m.word(m.lv + 0x4c) == 0 and m.word(m.sv + 0x4c) == 0,
               f'pull-down after {len(ys_)} moves: TO_BACKGROUND abort ungrabs the list')
        expect((m.yoff() == 0) or (m.wa() != 0 and any(a['y1'] == 0 for a in m.anims.values())),
               f'pull-down after {len(ys_)} moves: scroll_view returns to offset 0 ({m.yoff()})')
        m.mark(); m.relayout()
        expect(m.order() == want and m.vh() == n * ROW_H and sorted(m.paint(d=0)) == want,
               f'pull-down snapshot keeps all {n} rows laid out and painted')

    # -- 2. plain painter vs stock list_view paint hook on overscroll / short canvas -------------------------------------
    bad = []
    for d_off in range(0, 480, 20):
        for h in (LCD_H, 240):
            m = SM(True); m.build(rows=n); m.mark(); m.relayout(); m.setword(m.sv + 0xf4, 0); m.canvas_h = h
            got = m.paint(d=-d_off)
            exp = [i for i, y in m.ys().items() if 40 + y + d_off < LCD_H and 40 + y + d_off + ROW_H > 0]
            if got != exp: bad.append((d_off, h, got, exp))
    expect(not bad, f'the plain painter paints exactly the rows on the screen at every overscroll ({bad[:2]})')
    m = SM(True); m.build(rows=n); m.mark(); m.relayout(); m.canvas_h = 240
    expect(m.paint(d=0) == [0, 1, 2, 3] and m.paint(d=-150) == [0], f'stock paint hook with 240 px canvas stops early ({m.paint(d=-150)})')
    m.setword(m.sv + 0xf4, 0)
    expect(m.paint(d=-150) == [0, 1, 2, 3, 4, 5], f'plain painter with 240 px canvas paints all visible rows ({m.paint(d=-150)})')

    # -- 3. scroll drag and tap on stock list_view -----------------------------------------------------------------------
    m = SM(True); m.build(rows=n); m.mark(); m.relayout()
    steps = [('d', 100, 300, 0)] + [('m', 100, 300 - 12 * i) for i in range(1, 16)] + [('u', 100, 120, 400)]
    for s in steps: m.pointer(s[0], s[1], s[2], *s[3:])
    expect(m.yoff() > 100 and m.vh() == n * ROW_H, f'a slow drag up scrolls the list ({m.yoff()}), virtual_h stays {m.vh()}')
    m.setword(m.sv + 0x84, 0)
    tap = lambda: [e[1] for s in (('d', 100, 20 + ROW_H, 0), ('u', 100, 20 + ROW_H, 60)) for _ in [m.pointer(s[0], s[1], s[2], *s[3:])]
                   for e in m.log if e[0] == 'emit' and e[2] == O['EVT_CLICK']]
    expect(tap() == [], 'the first touch after a drag stops coasting and presses nothing')
    expect(tap() == [m.rows[1]], 'a tap on the second row clicks row 1')
