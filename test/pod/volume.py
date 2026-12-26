"""The Volume page (patch/volume.c, docs/modules/volume.md): our page for the status bar tap, running stock's own volume dialog code (refresh, - / + / slider / key handlers) on our window.

The payload and stock's handlers run under the emulator: the stock handlers' stores, saves and calls are stock's (the loudness machine of test/pod/playset.py, LM), the window manager is a stack of named windows, and the widgets'
timers are ids a test can let run (stock's 3 s auto-close callback 0x47e090 runs from the stock bytes when it comes due)."""
import os, struct
from harness import *   # noqa: F401,F403  (test/patch.py initialises the harness before loading a module)

PS = sibling('playset')
D = pod.DATA
VOLUME, BTVOL, MAXV, HEADSET, SHOWPAGE = (D[n][0] for n in ('G_VOLUME', 'BT_VOLUME', 'MAX_VOLUME', 'HEADSET_OUTPUT', 'VOLP_SHOWPAGE'))
STOCK = {n: D[n][0] for n in ('VOLP_REFRESH', 'VOLP_STOP', 'VOLP_ADD', 'VOLP_DEC', 'VOLP_SLIDER', 'VOLP_KEY')}
NAME, ASSET = 'm1plus_volume_page', 'm1plus_volume'
EVT_CHANGING, EVT_CLICK_, EVT_KEY, EVT_FG, EVT_BG = 0x11d, 0x10c, 0x113, 0x12d, 0x12c
KEY_UP_, KEY_DOWN_, RET_STOP_ = 0xdc, 0xdd, 0xb
TIMER_CB, ADD_TIMER, SLIDER_INTERNAL = 0x47e090, 0x66ce78, 0x635770   # stock's auto-close callback, widget_add_timer, slider_set_value_internal (the cap's pull-back)
MINE = {'window_manager_get_top_window', 'window_manager_switch_to', 'window_open', 'window_close', 'navigator_to_with_context', 'widget_is_window_opened', 'widget_on', 'widget_get_prop', 'widget_set_prop', 'value_uint32',
        'timer_count', 'timer_modify', 'widget_remove_timer', 'v_add_timer', 'v_slider_internal', 'window_manager_get_top_main_window', 'lvh_open'}
WIDGETS = ('btn_return', 'btn_backtoplayer', 'vol_label', 'pod_volnum', 'pod_volinfo', 'vol_slider', 'btn_add', 'btn_dec', 'pod_volbar', 'pod_row0', 'pod_row1', 'pod_row2', 'pod_value0', 'pod_value1')
PAGES_OF = {'m1plus_volume': 'm1plus_volume_page', 'm1plus_psgain': 'm1plus_psgain_page', 'm1plus_psmaxvol': 'm1plus_psmaxvol_page', 'm1plus_peq': 'm1plus_peq_page', 'm1plus_psvolume': 'm1plus_psvolume_page', 'm1plus_settings': 'm1plus_settings_page', 'm1plus_sleeptimer': 'm1plus_sleeptimer_page', 'm1plus_playset': 'm1plus_playset_page', 'm1plus_autoeq': 'm1plus_autoeq_page'}   # the assets the page's rows open, and their windows
IMG = os.path.join('rootfs', 'release/assets/default/raw/images/xx')   # (under WORK)
UI = os.path.join('rootfs', 'release/assets/default/raw/ui/m1plus_volume.bin')


def art():
    """The bar's four images as the built tree has them (what widget_load_image decodes): name -> (w, h, RGBA bytes)."""
    from PIL import Image
    out = {}
    for n in ('pod_vol_track', 'pod_vol_fill', 'pod_vol_ink', 'pod_ci_volume'):
        im = Image.open(os.path.join(WORK, IMG, n + '.png')).convert('RGBA'); out[n] = (im.width, im.height, im.tobytes())
    return out


def hud_art():
    """The Key HUD's two capsules as the built tree has them: name -> (w, h, RGBA bytes)."""
    from PIL import Image
    out = {}
    for n in ('pod_volhud_track', 'pod_volhud_fill'):
        im = Image.open(os.path.join(WORK, IMG, n + '.png')).convert('RGBA'); out[n] = (im.width, im.height, im.tobytes())
    return out


class VM(PS.LM):
    """Stock's volume handlers for real, the payload's page over a stack of named windows, widget timers as ids."""

    def __init__(self, stack=('home_page',), open_fail=False, page_widgets=True, timer_fail=False, **kw):
        super().__init__(**kw)
        self.stack, self.open_fail, self.win, self.bindings, self.closed = [], open_fail, None, {}, []
        self.active, self.removed, self.next_id, self.fg_pending = {}, [], 21, False
        self.dying, self.timer_fail, self.scoped = [], timer_fail, not page_widgets   # (page_widgets False: widget_lookup answers only what a test registered in self.lookups, as AWTK scopes it to the widget's subtree)
        for a, n in ((ADD_TIMER, 'v_add_timer'), (SLIDER_INTERNAL, 'v_slider_internal'), (PSYMS['lvh_open'], 'lvh_open')): self.handlers[a] = n
        for n in WIDGETS if page_widgets else (): self.widget(n)
        self.load_image, self.images = 0, art()   # the bar's four images decode (m1_asset_rgba)
        self.images.update(hud_art())
        for n in stack: self.push(n)
        self.screen(True)
        self.timer_info = self.alloc(0x60); self.u.mem_write(self.timer_info, bytes(0x60))

    def push(self, name, opener=None):
        """A window on top. opener: the name of the window it was opened from (a row tap on that page): recorded as open_page does."""
        w = self.alloc(0x40); self.u.mem_write(w, bytes(0x40)); self.setword(w + O['WIDGET_NAME'], self.cstr(name))
        self.stack.append((name, w)); self.sync()
        if opener: self.call(PSYMS['pd_note_opener'], a0=w, a1=next(h for n, h in reversed(self.stack) if n == opener))
        return w

    def tile_eq(self, tile=10):
        """A Control Center tile (10: Equalizer, 9: Settings): runs pd_exec_action(tile) as LVGL Control Center does."""
        return self.call(PSYMS['pd_exec_action'], a0=tile, count=6000000)

    def sync(self): self.children[self.wm] = [w for _, w in self.stack]
    def name_of(self, w): return next((n for n, h in self.stack if h == w), None)
    def names_(self): return [n for n, _ in self.stack]
    def seen(self, *names): return [c for c in self.calls if c[0] in names]

    def _hook(self, u, address, size, _):
        name = self.handlers.get(address, '')
        if name == 'widget_lookup' and self.scoped:
            u.reg_write(UC_MIPS_REG_V0, self.lookups.get((u.reg_read(UC_MIPS_REG_A0), self.read_cstr(u.reg_read(UC_MIPS_REG_A1))), 0)); u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA)); return
        if name == 'widget_destroy': self.dying.append(u.reg_read(UC_MIPS_REG_A0))
        if name == 'navigator_to' and self.read_cstr(u.reg_read(UC_MIPS_REG_A0)) == 'dialog/dropdown_dialog':   # the pull-down's modal call: a tile quit it (0xd)
            u.reg_write(UC_MIPS_REG_V0, 0xd); u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA)); return
        if name not in MINE: return super()._hook(u, address, size, _)
        a0, a1, a2, a3 = (u.reg_read(r) for r in (UC_MIPS_REG_A0, UC_MIPS_REG_A1, UC_MIPS_REG_A2, UC_MIPS_REG_A3))
        ret = 0
        if name == 'widget_on':
            self.bindings.setdefault((a0, a1), []).append((a2, a3))
            return super()._hook(u, address, size, _)
        elif name == 'lvh_open':
            self.calls.append(('window_open', 'm1plus_lvgl'))
            if self.open_fail:
                ret = 0xffffffff
            else:
                self.push('m1plus_lvgl'); ret = 0
        elif name == 'window_open':
            asset = self.read_cstr(a0)
            if asset not in PAGES_OF: return super()._hook(u, address, size, _)
            self.calls.append(('window_open', asset))
            if not self.open_fail:
                ret = self.push(PAGES_OF[asset])
                if asset == ASSET: self.win = ret
        elif name == 'window_manager_get_top_window': ret = self.stack[-1][1] if self.stack else 0
        elif name == 'window_manager_get_top_main_window': ret = next((w for n, w in reversed(self.stack) if not n.endswith('dialog')), 0)   # (a dialog is not a main window)
        elif name == 'window_manager_switch_to':
            self.calls.append(('switch_to', self.name_of(a1), self.name_of(a2)))
            ent = next(e for e in self.stack if e[1] == a2)
            self.stack.remove(ent); self.stack.append(ent); self.sync()
            self.fg_pending = ent[0] == NAME   # (EVT_WINDOW_TO_FG is delivered once the call is over)
        elif name == 'window_close':
            nm = self.name_of(a0); self.calls.append(('window_close', nm))
            if nm: self.closed.append(nm); self.stack.remove(next(e for e in self.stack if e[1] == a0)); self.sync()
        elif name == 'navigator_to_with_context': self.calls.append(('nav_ctx', self.read_cstr(a0), a1))
        elif name == 'widget_is_window_opened': ret = 1
        elif name == 'widget_get_prop':   # stock's value_t: the uint32 at 8; a missing property is an error result and leaves the value alone
            key = (a0, self.read_cstr(a1))
            if key in self.props: self.setword(a2 + 8, self.props[key])
            else: ret = 9
        elif name == 'widget_set_prop': self.props[(a0, self.read_cstr(a1))] = self.word(a2 + 8)
        elif name == 'value_uint32': ret = self.word(a0 + 8)
        elif name == 'timer_count': ret = len(self.active)
        elif name == 'timer_modify':   # stock's reset: a live id gets the new interval, an unknown one answers RET_NOT_FOUND (9)
            self.calls.append(('timer_modify', a0, a1)); ret = 9
            if a0 in self.active: self.active[a0] = self.active[a0][:2] + (a1,); ret = 0
        elif name == 'widget_remove_timer': self.removed.append((a0, a1)); self.active.pop(a1, None)
        elif name == 'v_add_timer':
            self.calls.append(('add_timer', a0, a1, a2))
            if not self.timer_fail: ret = self.next_id; self.next_id += 1; self.active[ret] = (a0, a1, a2)
        elif name == 'v_slider_internal': self.calls.append(('slider_internal', a0, struct.unpack('<d', struct.pack('<II', a2, a3))[0]))
        u.reg_write(UC_MIPS_REG_V0, ret & 0xffffffff); u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))

    def dispatch(self, w, evt, e=0):
        """The emitter: every handler bound to (widget, event), the newest first, until one answers RET_STOP. The calls of all of them."""
        ret, acc = 0, []
        for fn, ctx in reversed(self.bindings.get((w, evt), [])):
            ret = self.call(fn, a0=ctx, a1=e, count=6000000); acc += self.calls
            if ret == RET_STOP_: break
        self.calls = acc
        return ret

    def tap(self):
        """The status bar tap: on_wm_tsup_fun's call, now vol_tap_open(name, 2); a restacked page then gets EVT_WINDOW_TO_FG."""
        self.fg_pending = False
        ret = self.call(PSYMS['vol_tap_open'], a0=self.cstr('dialog/volume_dialog'), a1=2, count=6000000)
        calls = list(self.calls)
        if self.fg_pending: self.dispatch(self.win, EVT_FG); calls += self.calls
        self.calls = calls
        return ret

    def advance(self, ms=4000):
        """Let the widget timers due within ms run: stock's callback, which closes the window it was added to; True when one did."""
        ran = False
        for tid, (w, cb, d) in sorted(self.active.items()):
            if d <= ms:
                self.setword(self.timer_info + 0x24, w); self.call(cb, a0=self.timer_info, count=2000000); ran = True
                self.active.pop(tid, None)   # (RET_REMOVE)
        return ran

    def settle(self):
        """What AWTK does after the payload's calls: the widgets it destroyed (now, or in an idle) leave their parents and their EVT_DESTROY handlers run (the children go with them, no handler of ours on those)."""
        dying, self.dying = self.dying, []
        for w in dying:
            for kids in self.children.values():
                if w in kids: kids.remove(w)
            for fn, c in reversed(self.bindings.get((w, 0x0c), [])): self.call(fn, a0=c, a1=0, count=1000000)

    def txt(self, name): return [c[2] for c in self.calls if c[0] == 'widget_set_text_utf8' and c[1] == self.widgets[name]]
    def slider_sets(self): return [c[2] for c in self.calls if c[0] == 'slider_set_value' and c[1] == self.widgets['vol_slider']]
    def words(self): return (self.word(VOLUME), self.word(BTVOL), self.word(MAXV))
    def idle(self): return not self.active and self.props.get((self.win, 'timer_idex'), 0xffffffff) == 0xffffffff


def page(stack=('home_page',), **state):
    """A machine with the page opened by the tap."""
    m = VM(stack, **state)
    m.tap()
    return m


def act(m, what, v=0):
    """One change on the page: 'add' / 'dec' (the buttons), 'slider' (value v), 'up' / 'down' (the volume keys: the window's EVT_KEY_UP, the key's code in the event). The calls of every handler it ran; the last answer."""
    if what == 'slider':
        s = m.widgets['vol_slider']
        return m.dispatch(s, EVT_CHANGING, PS.event(m, s, v))
    if what in ('add', 'dec'): return m.dispatch(m.widgets['btn_' + what], EVT_CLICK_)
    e = m.alloc(0x30); m.u.mem_write(e, bytes(0x30)); m.setword(e + 0x18, KEY_UP_ if what == 'up' else KEY_DOWN_)
    return m.dispatch(m.win, EVT_KEY, e)


def word_of(b, a): return struct.unpack_from('<I', b, pod.fileoff(b, a))[0]


def stores(m):
    """The saves and device calls a change made (stock's reset_poweroptions_timer, which every handler ends with, apart)."""
    return [c for c in PS.loud_calls(m) if c[0] != 'reset_poweroptions_timer']


def pin_tests(ctx):
    expect = ctx.expect
    stock, built = stock_demo_bytes(), built_demo_bytes()
    site = pod.VOLUME_SITE
    sw, bw = word_of(stock, site), word_of(built, site)
    expect(site == 0x4cdc04 and sw == 0x0411111d and word_of(stock, site + 4) == 0x2484df08 and word_of(stock, 0x4cdbfc) == 0x24050002,
           'stock\'s status bar tap is `bal navigator_to_with_context` at 0x4cdc04, a0 = "dialog/volume_dialog" in the delay slot, a1 = 2 before it')
    expect(bw >> 26 == 3 and (bw & 0x3ffffff) << 2 == PSYMS['vol_tap_open'] and word_of(built, site + 4) == 0x2484df08 and word_of(built, site + 8) == 0x8fbc0010, 'the build replaced it by `jal vol_tap_open`; the delay slot and the gp reload are stock\'s')
    expect(MANIFEST['hook_volume'] == {'addr': site, 'target': PSYMS['vol_tap_open']}, 'the manifest records the hook')
    expect(all(word_of(stock, a) == w for a, w, _ in pod.VOLUME_PINS) and all(word_of(built, a) == w for a, w, _ in pod.VOLUME_PINS if a != site), 'every pinned word is stock\'s, in the stock image and the build (the hook site apart)')
    pins = {a for a, _, _ in pod.VOLUME_PINS}
    expect(all(a in pins for a in STOCK.values()) and word_of(stock, 0x4d207c) == 0x3c1c0053, 'the six stock entries the page binds or calls are pinned by their prologues')
    expect((D['VOLP_SHOWPAGE'], D['BT_VOLUME'], D['G_VOLUME']) == ((0x980e20, 'volume_showpage'), (0x981198, 'btsource_volume'), (0x98119c, 'volume')), 'the words are stock\'s (checked against demo\'s dynsym by the build)')
    expect(all(a in pins for a in (0x47e628, 0x47e67c, 0x47e6a8, 0x47e6d4, 0x47e6dc, 0x47eef4, 0x47ef10)) or all(word_of(stock, a) == w for a, w in ((0x47eef4, 0x24050113), (0x47ef10, 0x24c6ed90))),
           'stock\'s init binds the keys (0x113), the buttons (0x10c) and the slider (0x11d) to the handlers we run')
    expect(word_of(stock, 0x47e908) == 0x24050bb8 and word_of(stock, 0x47e748) == 0x24060bb8 and word_of(stock, 0x47e0b0) == 0x8c840024, 'the auto-close timer: 3000 ms, its callback closes the window the timer belongs to')
    expect(pod_pages.PAGES[pod_pages.VOLUME_PAGE_INDEX] is pod_pages.VOLUME_PAGE and pod_pages.VOLUME_PAGE.key == ASSET and pod_pages.VOLUME_PAGE.name == NAME and pod_pages.PAGE_ORDER[-17] == ASSET, 'the page is the sixteenth from last in PAGE_ORDER (the Update Library page, its folder picker, Split Genres, the three Card Script pages, Crossfade, the playlist Cover page, the Cover Flow Start At picker, Tap to Wake, Display Mode, Center Info, Listening Stats, its ranking and the Sections page follow)')


def page_tests(ctx):
    """The page metadata and translations."""
    expect = ctx.expect
    import pod_i18n
    import pod_pages
    expect(pod_pages.VOLUME_PAGE.name == NAME and pod_pages.VOLUME_PAGE.title == 'Volume' and [r.label for r in pod_pages.VOLUME_PAGE.rows] == ['Max Volume', 'Equalizer', 'Volume & Sound'],
           'the Volume page is m1plus_volume_page, titled Volume, with Max Volume, Equalizer and Volume & Sound rows')
    for loc in pod_i18n.LOCALES:
        expect(all(pod_i18n.TEXT[k][pod_i18n.table_for(loc)] for k in ('Headphones', 'Line Out', 'USB DAC', 'Max', 'Bluetooth', 'Volume')), f'the page\'s texts have a translation in {loc}')


def open_tests(ctx):
    """The tap's hook: open LVGL Volume, restack, leave alone, or stock's own call; Tap for Volume setting."""
    expect = ctx.expect
    m = VM(('home_page', 'playing_page'))
    m.tap()
    expect(m.seen('window_open') == [('window_open', 'm1plus_lvgl')] and not m.seen('nav_ctx') and m.names_() == ['home_page', 'playing_page', 'm1plus_lvgl'],
           f'the tap opens LVGL Volume over the others and does not call stock ({m.calls[:4]}, {m.names_()})')
    # a tap with our page in front: nothing
    m = VM(('home_page', 'playing_page', NAME)); m.win = m.stack[-1][1]
    m.tap()
    expect(not m.seen('window_open', 'switch_to', 'nav_ctx', 'window_close') and m.names_() == ['home_page', 'playing_page', NAME], f'a tap while our page is in front changes nothing ({m.calls})')
    # in the stack under the player: restacked, the player stays
    m = VM(('home_page', NAME, 'playing_page')); m.win = m.stack[1][1]
    m.tap()
    expect(m.seen('switch_to') == [('switch_to', 'playing_page', NAME)] and not m.seen('window_open', 'nav_ctx', 'window_close') and m.names_() == ['home_page', 'playing_page', NAME], f'with the player on top the page is restacked, not opened again ({m.calls[:3]})')
    # a sub-page above it is closed first
    m = VM(('home_page', NAME)); m.win = m.stack[-1][1]; m.push('m1plus_psvolume_page', NAME)
    m.tap()
    expect(m.closed == ['m1plus_psvolume_page'] and m.names_() == ['home_page', NAME] and not m.seen('window_open', 'nav_ctx'), f'a page opened from ours is closed and ours comes to the front ({m.closed}, {m.names_()})')
    # Settings pages the Control Center opened over it are not its sub-pages: they stay, and Back from Volume returns to them
    m = VM(('home_page', NAME)); m.win = m.stack[-1][1]; m.push('m1plus_playset_page'); m.push('m1plus_psvolume_page')
    m.tap()
    expect(not m.closed and m.names_() == ['home_page', 'm1plus_playset_page', 'm1plus_psvolume_page', NAME] and m.seen('switch_to') and not m.seen('window_open'), f'Volume under Playback > Volume & Sound: restacked, nothing closed ({m.closed}, {m.names_()})')
    m = VM(('home_page', NAME)); m.win = m.stack[-1][1]; m.push('m1plus_psgain_page', NAME); m.push('m1plus_playset_page'); m.push('m1plus_psvolume_page')
    m.tap()
    expect(m.closed == ['m1plus_psgain_page'] and m.names_() == ['home_page', 'm1plus_playset_page', 'm1plus_psvolume_page', NAME], f'its own Gain picker is closed, the Playback pages above stay ({m.closed}, {m.names_()})')
    # our open fails: stock's call, same arguments
    m = VM(('home_page',), open_fail=True)
    m.tap()
    expect(m.seen('nav_ctx') == [('nav_ctx', 'dialog/volume_dialog', 2)] and m.names_() == ['home_page'], f'when our page will not open stock\'s dialog call is made with its own arguments ({m.calls})')
    # Tap for Volume off: the tap does nothing, except over stock's own strip; vol_tap_on / vol_tap_toggle
    for stack, nav in ((('home_page',), 0), (('home_page', 'playing_page'), 0), (('home_page', 'volume_dialog'), 1)):
        m = VM(stack); m.fs['/mnt/data/m1plus/volume-tap'] = b'0\n'
        m.tap()
        expect(not m.seen('window_open', 'switch_to', 'window_close') and len(m.seen('nav_ctx')) == nav and m.names_() == list(stack), f'with Tap for Volume off the tap opens nothing over {stack}, stock only for its own strip ({m.calls})')
    for val in (b'1\n', b'2\n', b'x\n'):
        m = VM(('home_page',)); m.fs['/mnt/data/m1plus/volume-tap'] = val; m.tap()
        expect(m.names_() == ['home_page', 'm1plus_lvgl'], f'with the file {val!r} the page opens: only 0 turns it off')
    m = VM(('home_page',))
    expect(m.call(PSYMS['vol_tap_on']) == 1 and m.call(PSYMS['vol_tap_toggle']) == 0 and m.call(PSYMS['vol_tap_on']) == 0 and m.fs.get('/mnt/data/m1plus/volume-tap') == b'0\n'
           and m.call(PSYMS['vol_tap_toggle']) == 1 and m.call(PSYMS['vol_tap_on']) == 1 and m.fs.get('/mnt/data/m1plus/volume-tap') == b'1\n', 'vol_tap_on / vol_tap_toggle read and flip volume-tap atomically')
    # stock's strip in front: stock
    m = VM(('home_page', 'volume_dialog'))
    m.tap()
    expect(m.seen('nav_ctx') == [('nav_ctx', 'dialog/volume_dialog', 2)] and not m.seen('window_open'), 'with stock\'s own volume dialog in front the call is stock\'s')


def row_tests(ctx):
    """volpage_go / open_shared routing (LVGL open or restack)."""
    expect = ctx.expect
    # volpage_go(0/1/2) opens LVGL or restacks an existing window
    for k, asset in enumerate(('m1plus_psmaxvol', 'm1plus_peq', 'm1plus_psvolume')):
        win = PAGES_OF[asset]
        m = VM(('home_page', NAME)); m.calls = []; m.call(PSYMS['volpage_go'], a0=k, count=6000000)
        expect(m.seen('window_open') == [('window_open', 'm1plus_lvgl')] and m.names_() == ['home_page', NAME, 'm1plus_lvgl'], f'volpage_go({k}) opens LVGL over the page ({m.seen("window_open")}, {m.names_()})')
        # in the stack under our page: the target is restacked, no second window; our page is not closed
        m = VM(('home_page', win, NAME)); m.calls = []
        m.call(PSYMS['volpage_go'], a0=k, count=6000000)
        expect(not m.seen('window_open', 'window_close') and m.names_() == ['home_page', NAME, win], f'volpage_go({k}) with {asset} already in the stack: it is restacked in front of our page, never opened twice, nothing closed ({m.calls[:5]}, {m.names_()})')
        # its own sub-page directly above it is closed, our page stays
        m = VM(('home_page', win)); m.push('m1plus_psvolume_page' if k != 2 else 'm1plus_peqlib_page', win); m.push(NAME); m.calls = []
        m.call(PSYMS['volpage_go'], a0=k, count=6000000)
        expect(m.closed and NAME not in m.closed and m.names_().count(win) == 1 and m.names_()[-1] == win and NAME in m.names_(), f'volpage_go({k}): a sub-page left above {asset} is closed, our page is not ({m.closed}, {m.names_()})')
        # under the player: the target is brought to the front, the player and our page stay below it
        m = VM(('home_page', win, 'playing_page', NAME)); m.calls = []
        m.call(PSYMS['volpage_go'], a0=k, count=6000000)
        expect(not m.seen('window_open') and m.names_().count(win) == 1 and m.names_()[-1] == win and 'playing_page' in m.names_(), f'volpage_go({k}) with {asset} under the player: restacked, no second window ({m.names_()})')

    # the Settings route (Playback > Volume & Sound > Gain, Max Volume, Equalizer, Volume & Sound) shares the one window
    import pod_pages
    for act_, idx, asset in ((pod_pages.ACT_GAIN, pod_pages.PSGAIN_PAGE_INDEX, 'm1plus_psgain'), (pod_pages.ACT_MAXVOL, pod_pages.PSMAXVOL_PAGE_INDEX, 'm1plus_psmaxvol'), (pod_pages.ACT_PEQ, pod_pages.PEQ_PAGE_INDEX, 'm1plus_peq'), (pod_pages.ACT_PAGE, pod_pages.PSVOLUME_PAGE_INDEX, 'm1plus_psvolume')):
        win = PAGES_OF[asset]
        def settings_row(m):
            row = m.alloc(12); m.setword(row, m.cstr('pod_row0')); m.setword(row + 4, act_); m.setword(row + 8, idx)
            m.calls = []; m.call(PSYMS['on_row'], a0=row, count=6000000)
        m = VM(('home_page', NAME, win, 'm1plus_playset_page') + (('m1plus_psvolume_page',) if asset != 'm1plus_psvolume' else ()))
        before = m.names_()
        settings_row(m)
        expect(not m.seen('window_open', 'window_close') and m.names_().count(win) == 1 and m.names_()[-1] == win and sorted(m.names_()) == sorted(before), f'Settings route, {asset} already open under the Volume page: restacked, no second window, nothing closed ({m.calls[:4]}, {before} -> {m.names_()})')
        m = VM(('home_page', 'm1plus_playset_page')); settings_row(m)
        expect(m.seen('window_open') == [('window_open', 'm1plus_lvgl')] and m.names_() == ['home_page', 'm1plus_playset_page', 'm1plus_lvgl'], f'Settings route, {asset} not open: opens LVGL ({m.calls[:3]})')
        m = VM(('home_page', win)); settings_row(m)
        expect(not m.seen('window_open') and m.names_() == ['home_page', win], f'Settings route, {asset} already in front: left alone ({m.calls[:3]})')


def route_tests(ctx):
    """Back navigation across the routes to the shared pages: a window is closed only when the route that is reopening its page opened it (docs/modules/pulldown.md, opener tracking)."""
    expect = ctx.expect
    PEQ = 'm1plus_peq_page'
    # Volume (already in stack), then Equalizer pushed over it (not opened by Volume), then status bar tap: Equalizer stays under Volume
    m = VM(('home_page', NAME, PEQ)); m.win = m.stack[1][1]
    m.tap()
    expect(not m.closed and m.names_() == ['home_page', PEQ, NAME], f'Volume > EQ tile > status bar tap: Volume is restacked and the Equalizer stays under it ({m.closed}, {m.names_()})')
    # the reverse: Equalizer open, Volume pushed over it, Equalizer tile: Volume stays under Equalizer
    m = VM(('home_page', PEQ, NAME)); m.tile_eq()
    expect(not m.closed and m.names_() == ['home_page', NAME, PEQ], f'EQ > Volume > EQ tile: the Equalizer is restacked and Volume stays under it ({m.closed}, {m.names_()})')
    # a sub-page opened by Volume is closed on status bar tap, even with other windows above it
    m = VM(('home_page', NAME)); m.win = m.stack[-1][1]; m.push('m1plus_psmaxvol_page', NAME)
    m.push('m1plus_playset_page'); m.tap()
    expect(m.closed == ['m1plus_psmaxvol_page'] and m.names_() == ['home_page', 'm1plus_playset_page', NAME], f'Volume > Max Volume (opened by Volume) > Playback over it > status bar tap: only Max Volume is closed ({m.closed}, {m.names_()})')
    # the Settings tile (pd_open_own) keeps a Volume page opened over it, and closes what Settings opened
    m = VM(('home_page', 'm1plus_settings_page')); m.push('m1plus_display_page', 'm1plus_settings_page'); w = m.push(NAME); m.call(PSYMS['pd_note_opener'], a0=w, a1=0); m.tile_eq(9)
    expect(m.closed == ['m1plus_display_page'] and m.names_() == ['home_page', NAME, 'm1plus_settings_page'], f'Settings > Display > Volume > Settings tile: Display (Settings\' own) is closed, Volume stays ({m.closed}, {m.names_()})')
    # Volume > Equalizer > player > Equalizer tile: Equalizer comes to the front, Volume stays
    m = VM(('home_page', NAME)); m.push(PEQ, NAME); m.push('playing_page'); m.tile_eq()
    expect(not m.closed and m.names_() == ['home_page', NAME, 'playing_page', PEQ], f'Volume > Equalizer > player > tile: one Equalizer window, in front, nothing closed ({m.closed}, {m.names_()})')
    # the Settings and Sleep Timer tiles over Volume: a tile's page is not the sub-page of Volume
    for own in ('m1plus_settings_page', 'm1plus_sleeptimer_page'):
        m = VM(('home_page', NAME, own)); m.win = m.stack[1][1]
        m.tap()
        expect(not m.closed and m.names_() == ['home_page', own, NAME], f'Volume > {own} > status bar tap: Volume is restacked and the page stays under it ({m.closed}, {m.names_()})')




# ---- the Key HUD (patch/volume.c vol_key_open, payload hook 46)

HUD_NAME, STOCK_STRIP = 'pod_volhud', 'dialog/volume_dialog'


def hud(m):
    """The HUD view the payload made on the window (the last 'pod_volhud'), or None; its label child."""
    v = m.widgets.get(HUD_NAME)
    return v


def hud_alive(m):
    return [w for kids in m.children.values() for w in kids if w == m.widgets.get(HUD_NAME)]


def key_event(m, key):
    e = m.alloc(0x30); m.u.mem_write(e, bytes(0x30)); m.setword(e + O['EV_KEY'], key)
    return e


def press(m, key=KEY_UP_, ctx=1, event=None):
    """on_wm_keyup_fun's call, now vol_key_open(event, 1). Calls of the whole press; the answer."""
    m.calls = []
    e = key_event(m, key) if event is None else event
    ret = m.call(PSYMS['vol_key_open'], a0=e, a1=ctx, count=6000000)
    return ret


def hmachine(stack=('home_page',), **kw):
    """A machine for the HUD: no Volume page widgets (nothing but the HUD's own exists under the window to find)."""
    return VM(stack, page_widgets=False, **kw)


def hud_kind(m, b):
    """Which of the HUD's images a blitted bitmap is (the track #3A3A3C or the white fill: the centre pixel; the glyphs by the first opaque pixel)."""
    data, w, h = m.bitmaps[b]
    px = bytes(m.u.mem_read(data, w * h * 4))
    if (w, h) == (O['VH_W'], O['VH_H']):
        c = (h // 2 * w + w // 2) * 4
        return 'fill' if px[c:c + 3] == b'\xff\xff\xff' else 'track'
    i = next(i for i in range(w * h) if px[i * 4 + 3] > 200)
    return 'ink' if px[i * 4] < 64 else 'glyph'


def hud_paint(m, canvas=True):
    cv, ev = m.alloc(0x100), m.alloc(0x40)
    m.setword(ev + O['EVENT_PAINT_CANVAS'], cv)
    m.blits.clear(); m.fills.clear()
    m.dispatch(hud(m), O['EVT_BEFORE_PAINT'], ev if canvas else 0)
    return [(hud_kind(m, b), s_, d) for b, s_, d in m.blits], list(m.fills)


def hud_label(m):
    """The number's label: the view's child."""
    return next((c for c in m.children.get(hud(m), []) if m.types.get(c) == 'label'), None)


def hud_text(m):
    lab = hud_label(m)
    return [c[2] for c in m.calls if c[0] == 'widget_set_text_utf8' and c[1] == lab]


def hud_pin_tests(ctx):
    """The site: stock's strip call with its three loads of a0, and what the build made of it."""
    expect = ctx.expect
    stock, built = stock_demo_bytes(), built_demo_bytes()
    site, nops = pod.VOLKEY_SITE, pod.VOLKEY_NOPS
    expect(site == 0x4cdee0 and nops == (0x4cdebc, 0x4cded4, 0x4cdee4) and word_of(stock, site) == 0x04111066 and all(word_of(stock, a) == w for a, w in ((0x4cdebc, 0x8f848020), (0x4cded4, 0x8f848020), (0x4cdee4, 0x2484df08), (0x4cded8, 0x24050001))),
           'stock opens the strip with `bal navigator_to_with_context` at 0x4cdee0, a1 = 1 at 0x4cded8, a0 = the string loaded at 0x4cdebc / 0x4cded4 and in the delay slot 0x4cdee4')
    bw = word_of(built, site)
    expect(bw >> 26 == 3 and (bw & 0x3ffffff) << 2 == PSYMS['vol_key_open'] and all(word_of(built, a) == 0 for a in nops) and word_of(built, 0x4cded8) == 0x24050001 and word_of(built, 0x4cdeec) == 0x8fbc0010,
           'the build made it `jal vol_key_open` with the three loads of a0 nopped; a1 = 1 and the gp reload are stock\'s')
    expect(MANIFEST['hook_volume_key'] == {'addr': site, 'target': PSYMS['vol_key_open']}, 'the manifest records the hook')
    patched = {site, *nops}
    expect(all(word_of(stock, a) == w for a, w, _ in pod.VOLKEY_PINS) and all(word_of(built, a) == w for a, w, _ in pod.VOLKEY_PINS if a not in patched), 'every pinned word is stock\'s, in the stock image and the build (the patched ones apart)')
    expect(stock[pod.fileoff(stock, 0x74df08):pod.fileoff(stock, 0x74df08) + 21] == b'dialog/volume_dialog\0' and O['VOLKEY_NAME'] == 0x74df08, 'the fallback\'s string is stock\'s "dialog/volume_dialog"')
    # a0 is the event on every path to the call: the only branches into the loads are these two (a scan of the function), and nothing between sets a0
    from capstone import Cs, CS_ARCH_MIPS, CS_MODE_MIPS32, CS_MODE_LITTLE_ENDIAN
    md = Cs(CS_ARCH_MIPS, CS_MODE_MIPS32 + CS_MODE_LITTLE_ENDIAN); md.detail = False
    lo, hi = 0x4cdc4c, 0x4cdc4c + 0x3f0
    ins = list(md.disasm(stock[pod.fileoff(stock, lo):pod.fileoff(stock, hi)], lo))
    into = [i.address for i in ins if i.mnemonic in ('b', 'beq', 'bne', 'beqz', 'bnez', 'bal', 'bgez', 'blez', 'bgtz', 'bltz') and int(i.op_str.split(',')[-1].strip(), 0) in (0x4cded4, 0x4cded8, 0x4cdedc, site, 0x4cdee4)]
    expect(into == [0x4cdeac, 0x4cdeb8], f'only 0x4cdeac and 0x4cdeb8 branch to the loads of a0 and the call ({[hex(a) for a in into]})')
    between = [i for i in ins if 0x4cde8c <= i.address < site and i.address not in nops and i.op_str.split(',')[0].strip() == '$a0']
    expect(not between, 'nothing from the key test (0x4cde8c) to the call writes a0 but the nopped loads')
    expect(all(i.mnemonic == 'nop' for i in md.disasm(built[pod.fileoff(built, 0x4cdee4):pod.fileoff(built, 0x4cdee4) + 4], 0x4cdee4)), 'the delay slot is a nop')


def hud_art_tests(ctx):
    """The capsules and their constants."""
    expect = ctx.expect
    import mod_icons
    A = hud_art()
    expect((O['VH_W'], O['VH_H']) == (mod_icons.VOLHUD_W, mod_icons.VOLHUD_H) == (304, 42) and (A['pod_volhud_track'][:2], A['pod_volhud_fill'][:2]) == ((304, 42), (304, 42)), 'the payload\'s capsule size is the art\'s: 304 x 42, the navbar row (x 8, y 34)')
    px = lambda n, x, y: tuple(A[n][2][(y * A[n][0] + x) * 4:(y * A[n][0] + x) * 4 + 4])
    expect(px('pod_volhud_track', 152, 21) == (0x3A, 0x3A, 0x3C, 255) and px('pod_volhud_fill', 152, 21) == (255, 255, 255, 255), 'the track is #3A3A3C and the fill white')
    expect([px(n, x, y)[3] for n in A for x in (0, 303) for y in (0, 41)] == [0] * 8 and all(px(n, x, 21)[3] >= 200 for n in A for x in (0, 303)) and all(px(n, x, y)[3] == 255 for n in A for x in (21, 152, 282) for y in (0, 41)),
           'both ends are half circles (radius 21): the corners are clear, the middle of each end and the straight top and bottom solid')
    expect(O['VH_ICON_CX'] == 21 and O['VH_NUM_R'] == 304 - 21 and O['VH_NUM'] == 0xff938e8e and O['VH_MS'] == 1500 and (O['VH_X'], O['VH_Y']) == (8, 34) and 2 * 8 + O['VH_W'] == 320, 'the glyph is centred 21 px in (the cap\'s radius), the number ends 21 px from the right end in #8E8E93, the HUD stays 1.5 s and covers the navbar row')
    # the page's bar is the same capsule drawn by the shared helper (no change to it)
    expect(mod_icons.vol_capsule(mod_icons.VOLBAR_TRACK).size == (276, 52) and mod_icons.vol_capsule(mod_icons.WHITE, 304, 42).size == (304, 42), 'vol_capsule makes either size')


def hud_press_tests(ctx):
    """A volume key: stock's step through the HUD view, stock's timer stopped, ours started; a second press reuses the view; the timer ends it."""
    expect = ctx.expect
    m = hmachine(('home_page', 'playing_page'), volume=30, maxv=100)
    win = m.stack[-1][1]
    expect(press(m, KEY_UP_) is not None and not m.seen('nav_ctx'), f'vol+ does not open stock\'s strip ({m.calls[:4]})')
    v = hud(m)
    kids = m.children.get(win, [])
    expect(m.words()[0] == 31 and [c[:2] for c in stores(m)] == [('set_devicevolume', 31), ('write_int_config', 31)], f'it steps by one with stock\'s code on the first press: saved and set ({stores(m)})')
    expect(v and kids == [v] and m.parent.get(v) == win and len([c for c in m.calls if c[0] == 'view_create']) == 1 and m.props.get((v, 'sensitive')) == 0, f'one view on the top main window, insensitive ({kids})')
    expect((m.props[(v, 'x')], m.props[(v, 'y')], m.props[(v, 'w')], m.props[(v, 'h')]) == (8, 34, 304, 42), f'at screen (8, 34), 304 x 42 ({[m.props[(v, k)] for k in "xywh"]})')
    adds = [c for c in m.calls if c[0] == 'add_timer']
    expect([c[1] for c in adds] == [v, v] and [c[3] for c in adds] == [3000, 1500] and adds[0][2] == TIMER_CB and len(m.active) == 1 and list(m.active.values())[0][2] == 1500, f'stock\'s 3 s timer was added to the view and stopped, ours (1.5 s) is the only one left ({adds}, {m.active})')
    expect(m.props.get((v, 'timer_idex')) == 0xffffffff and len(m.removed) == 1 and m.removed[0][0] == v, f'stock\'s stop removed its timer and left timer_idex at -1 ({m.removed})')
    lab = hud_label(m)
    expect(hud_text(m) == ['31'] and lab and m.props[(lab, 'h')] == 42 and m.props[(lab, 'x')] + m.props[(lab, 'w')] == O['VH_NUM_R'] + 1 and m.props.get((lab, 'sensitive')) == 0, f'the number 31 in a label ending at the cap\'s inner edge ({hud_text(m)})')
    styles = [(n, val) for w, n, val in m.styled if w == lab]
    expect(all(n in [f'{st}:{p}' for st in ('normal', 'disable', 'focused') for p in ('font_size', 'text_color')] for n, _ in styles) and {val for n, val in styles if n.endswith('font_size')} == {18} and {val for n, val in styles if n.endswith('text_color')} == {0xff938e8e} and len(styles) == 6,
           f'18 px, #8E8E93, in the normal, disable and focused styles ({styles})')
    expect(not [c for c in m.calls if c[0] in ('slider_set_value', 'widget_set_enable')], 'stock\'s refresh found no widget of the dialog in the view')
    expect(any(c[0] == 'widget_invalidate_force' and c[1] == v for c in m.calls), 'the HUD is invalidated')
    first_id = next(iter(m.active))
    press(m, KEY_UP_)
    expect(len([c for c in m.calls if c[0] == 'view_create']) == 0 and m.words()[0] == 32 and hud_text(m) == ['32'], f'a second press reuses the view and steps again ({m.words()}, {hud_text(m)})')
    expect(first_id not in m.active and len(m.active) == 1 and list(m.active.values())[0][2:] == (1500,) and any(r[1] == first_id for r in m.removed), f'our timer was removed and added again ({m.active}, {m.removed})')
    press(m, KEY_DOWN_)
    expect(m.words()[0] == 31 and hud_text(m) == ['31'] and len(m.active) == 1, 'vol- steps down')
    expect(not m.advance(1400) and hud_alive(m), 'nothing happens before 1.5 s')
    expect(m.advance(1500) and not m.active and not m.seen('window_close'), 'our timer ends at 1.5 s and closes nothing')
    expect(('widget_set_visible', v, 0) in m.calls and not [c for c in m.calls if c[0] in ('widget_destroy', 'destroy_async')] and hud_alive(m) and len(m.bitmaps) == 4, 'the tick only hides the view: not destroyed, label and images kept')
    expect(not m.dying, 'nothing is destroyed')
    press(m, KEY_UP_)
    expect(hud(m) == v and not [c for c in m.calls if c[0] in ('view_create', 'widget_destroy')] and ('widget_set_visible', v, 1) in m.calls and m.words()[0] == 32 and hud_text(m) == ['32'] and len(m.active) == 1 and len(m.bitmaps) == 4,
           'the next press on the same window shows the same view again and steps; one timer')
    # ROTATEMODE: the event already carries the swapped key; the hook never swaps again, nor writes the event
    m = hmachine(volume=30, maxv=100); m.setword(pod.DATA['ROTATEMODE'][0], 1)
    e = key_event(m, KEY_DOWN_)   # (on_wm_keyup_fun's swap has turned a vol+ into this)
    press(m, event=e)
    expect(m.words()[0] == 29 and m.word(e + O['EV_KEY']) == KEY_DOWN_, 'the swapped key is taken as it comes; the event is not written')
    # the Max Volume cap and the ends: stock's refusals, the HUD still shows
    for kw, key, want in ((dict(volume=80, maxv=80), KEY_UP_, 80), (dict(volume=100, maxv=100), KEY_UP_, 100), (dict(volume=0, maxv=100), KEY_DOWN_, 0)):
        m = hmachine(**kw); press(m, key)
        expect(m.words()[0] == want and not stores(m) and hud_text(m) == [str(want)] and len(m.active) == 1, f'{kw}: the step is refused, nothing saved, the HUD shows {want}')
    # Bluetooth: the Bluetooth word, no Max Volume
    m = hmachine(volume=20, maxv=40, headset=2); m.setword(BTVOL, 70); press(m, KEY_UP_)
    expect(m.words() == (20, 71, 40) and hud_text(m) == ['71'] and ('write_int_config', 71, 'PLAYSET', 'BTVOLUME') in [c[:4] for c in PS.loud_calls(m)], f'on Bluetooth btsource_volume steps and shows ({m.words()})')
    # the window's own position: the main window sits under the status bar
    m = hmachine(); w = m.stack[-1][1]; m.setword(w + O['W_Y'], 30)
    press(m)
    expect((m.props[(hud(m), 'x')], m.props[(hud(m), 'y')]) == (8, 4), f'a window at y 30 puts the view at y 4, the same screen row ({m.props[(hud(m), "y")]})')
    # a page whose widgets carry stock's names (Max Volume, Boot Volume) is not touched by the step
    m = hmachine(('home_page', 'm1plus_psmaxvol_page'), volume=30, maxv=100)
    pw = m.stack[-1][1]
    for n in ('label_vol', 'vol_slider', 'vol_label'): m.lookups[(pw, n)] = m.widget(n)
    m.setword(SHOWPAGE, 1); press(m); m.setword(SHOWPAGE, 2); press(m)
    expect(m.words()[0] == 32 and not [c for c in m.calls if c[0] in ('slider_set_value', 'widget_set_text_utf8') and c[1] in (m.widgets['label_vol'], m.widgets['vol_slider'], m.widgets['vol_label'])],
           'with a Max Volume page under it the step writes nothing into the page\'s own label or slider: stock\'s refresh runs on the view')
    # the window under the HUD changes: the old view is destroyed at once, a new one is made there
    m = hmachine(('home_page',), volume=30, maxv=100); press(m); v = hud(m); old_bm = set(m.bitmaps)
    m.push('playing_page'); press(m); v2 = hud(m)
    expect(v2 != v and ('widget_destroy', v) in m.calls and m.parent[v2] == m.stack[-1][1] and len(m.active) == 1 and any(r[0] == v for r in m.removed) and not old_bm & set(m.bitmaps) and len(m.bitmaps) == 4 and m.words()[0] == 32,
           f'on another top window the old view is destroyed synchronously (timer removed, images freed) and a new one is made there ({m.calls[:3]})')
    m.settle()
    expect(len(m.bitmaps) == 4 and hud_alive(m) and m.children.get(m.stack[0][1], []) == [], 'the old view is gone from its window; the new view and its four bitmaps remain')
    # the window goes first: its destroy takes the view; the images are freed, the timer removed
    m = hmachine(volume=30); press(m); v = hud(m)
    m.dying.append(v); m.removed.clear(); m.settle()
    expect(not m.bitmaps and any(r[0] == v for r in m.removed) and not hud_alive(m), 'the view\'s own EVT_DESTROY (its window closed) frees the images and removes the timer')
    m.active.clear(); press(m)
    expect(hud_alive(m) and len(m.bitmaps) == 4, 'and the next press makes a new one')


def hud_fallback_tests(ctx):
    """Stock's strip, no step, no view."""
    expect = ctx.expect
    cases = [
        ('a dialog on top', hmachine(('home_page', 'dropdown_dialog'), volume=30), KEY_UP_),
        ('stock\'s own strip on top', hmachine(('home_page', 'volume_dialog'), volume=30), KEY_UP_),
        ('another key', hmachine(volume=30), 0x30),
        ('no window', hmachine((), volume=30), KEY_UP_),
        ('no volume key (the play key)', hmachine(volume=30), 0xd5),
    ]
    for why, m, key in cases:
        press(m, key)
        expect(m.seen('nav_ctx') == [('nav_ctx', STOCK_STRIP, 1)] and m.words()[0] == 30 and not stores(m) and not m.seen('view_create') and not m.active and not m.bitmaps and not [c for c in m.calls if c[0] == 'view_create'],
               f'{why}: stock\'s call with its own arguments, no step, no view ({m.calls[:4]})')
    m = hmachine(volume=30); press(m, event=0)
    expect(m.seen('nav_ctx') == [('nav_ctx', STOCK_STRIP, 1)], 'no event: stock\'s call')
    # an asset that will not decode, a label that will not be made, a view that will not be made: stock, nothing left behind, no step
    def refused(m, why):
        nav = m.seen('nav_ctx') == [('nav_ctx', STOCK_STRIP, 1)] and m.words()[0] == 30 and not stores(m) and not m.active
        m.settle()   # (the view's destroy: AWTK runs its EVT_DESTROY handler, which frees what was made)
        expect(nav and not m.bitmaps and not hud_alive(m), f'{why}: stock\'s call, no step, the view and the images are gone ({len(m.bitmaps)} bitmaps)')
    m = hmachine(volume=30); m.images.pop('pod_volhud_fill'); press(m); refused(m, 'a missing image')
    m = hmachine(volume=30); m.create_fail = {'label_create'}; press(m); refused(m, 'no label')
    m = hmachine(volume=30); m.create_fail = {'view_create'}; press(m)
    expect(m.seen('nav_ctx') == [('nav_ctx', STOCK_STRIP, 1)] and m.words()[0] == 30 and not m.bitmaps, 'no view: stock\'s call')
    m = hmachine(volume=30); m.widget_on_fail = {O['EVT_DESTROY']}; press(m); refused(m, 'a refused destroy listener')
    m = hmachine(volume=30); m.widget_on_fail = {O['EVT_BEFORE_PAINT']}; press(m); refused(m, 'a refused paint listener')
    # a timer that will not start: the step is made, the view is hidden (nothing would hide it)
    m = hmachine(volume=30, timer_fail=True); press(m); m.settle()
    expect(m.words()[0] == 31 and not m.seen('nav_ctx') and ('widget_set_visible', hud(m), 0) in m.calls and not m.active, 'no timer: the volume still stepped and the HUD is hidden again, not destroyed')
    # the kill switch is not read (hook 33's rule)
    m = hmachine(volume=30); m.fs['/mnt/mmc/m1plus-off'] = b''; press(m)
    expect(m.words()[0] == 31 and not m.seen('nav_ctx') and [c for c in m.calls if c[0] in ('access', 'stat', '__xstat', 'open') and 'off' in str(c)] == [], 'the hook does not read the kill switch')


def hud_paint_tests(ctx):
    """The paint: track, fill cut at the value, the glyph split at its edge."""
    expect = ctx.expect
    m = hmachine(volume=41, maxv=100); press(m, KEY_UP_)   # the step makes it 42
    bl, fl = hud_paint(m)
    expect(bl == [('track', (0, 0, 304, 42), (0, 0, 304, 42)), ('fill', (0, 0, 127, 42), (0, 0, 127, 42)), ('ink', (0, 0, 24, 24), (9, 9, 24, 24))] and not fl, f'42: the fill is cut at 42 % of 304 = 127 px, the whole glyph dark over it, centred 21 px in; Max 100: no tick ({bl}, {fl})')
    TC = O['VB_TICK']
    m = hmachine(volume=41, maxv=80); press(m, KEY_UP_)
    bl, fl = hud_paint(m)
    expect([k for k, _, _ in bl] == ['track', 'fill', 'ink'] and fl == [(TC, 242, 10, 2, 22)] and O['VH_TICK_INSET'] == 10, f'Max 80: the page\'s tick at 80 % of 304 (x 242, y 10 .. 32, inset 10), painted after the fill ({fl})')
    m = hmachine(volume=5, maxv=1); press(m, KEY_DOWN_)
    _, fl = hud_paint(m)
    expect(len(fl) == 1 and fl[0][1] == 2 and fl[0][3] == 2 and 0 < fl[0][4] < 22, f'Max 1: the tick is kept inside the left end, shortened to its chord ({fl})')
    m = hmachine(volume=19, maxv=80, headset=2); m.setword(BTVOL, 63); press(m, KEY_UP_)
    _, fl = hud_paint(m)
    expect(not fl, f'Bluetooth: no tick (stock does not apply Max Volume there) ({fl})')
    m = hmachine(volume=5, maxv=100); press(m, KEY_UP_)   # 6
    bl, _ = hud_paint(m)
    expect(bl == [('track', (0, 0, 304, 42), (0, 0, 304, 42)), ('fill', (0, 0, 18, 42), (0, 0, 18, 42)), ('ink', (0, 0, 9, 24), (9, 9, 9, 24)), ('glyph', (9, 0, 15, 24), (18, 9, 15, 24))], f'6: an 18 px sliver, the glyph split at its edge: 9 px dark, 15 px white ({bl})')
    m = hmachine(volume=1, maxv=100); press(m, KEY_DOWN_)   # 0
    bl, _ = hud_paint(m)
    expect([k for k, _, _ in bl] == ['track', 'glyph'] and bl[1][1] == (0, 0, 24, 24), f'0: only the track and the white glyph ({bl})')
    m = hmachine(volume=99, maxv=100); press(m, KEY_UP_)   # 100
    bl, _ = hud_paint(m)
    expect([k for k, _, _ in bl] == ['track', 'fill', 'ink'] and bl[1][2] == (0, 0, 304, 42), f'100: the fill is whole, the glyph dark ({bl})')
    m = hmachine(volume=19, maxv=100, headset=2); m.setword(BTVOL, 63); press(m, KEY_UP_); txt = hud_text(m)   # 64 on Bluetooth
    bl, _ = hud_paint(m)
    expect([d for k, _, d in bl if k == 'fill'] == [(0, 0, 194, 42)] and txt == ['64'], f'Bluetooth: the Bluetooth volume sets the fill (64 % = 194 px) ({bl})')
    m = hmachine(volume=42, maxv=100); press(m)
    expect(hud_paint(m, canvas=False) == ([], []), 'an event without a canvas paints nothing')
    # a destroyed view (its window closed) paints nothing: its images are freed
    m = hmachine(volume=42, maxv=100); press(m); v = hud(m); m.dying.append(v); m.settle()
    cv, ev = m.alloc(0x100), m.alloc(0x40); m.setword(ev + O['EVENT_PAINT_CANVAS'], cv); m.blits.clear()
    m.dispatch(v, O['EVT_BEFORE_PAINT'], ev)
    expect(not m.blits, 'a view whose window went paints nothing')


SECTIONS = [pin_tests, page_tests, open_tests, row_tests, route_tests, hud_pin_tests, hud_art_tests, hud_press_tests, hud_fallback_tests, hud_paint_tests]
