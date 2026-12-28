"""The pull-down's hooks and headless helpers (patch/pulldown.c, docs/modules/pulldown.md): the hook on dialog_dropdown_dialog_init,
the saved tile order and labels parsers, headless actions, inside-settings flag reconciliation, swipe gates and slide-timer close guard."""
import os, random, struct
from unicorn import UC_HOOK_MEM_WRITE, UC_HOOK_CODE
from unicorn.mips_const import UC_MIPS_REG_S0
import cdefs
from harness import *   # noqa: F401,F403  (test/patch.py initialises the harness before loading a module)

FILE, TMP = '/mnt/data/m1plus/pulldown-tiles', '/mnt/data/m1plus/pulldown-tiles.tmp'
LABELS_FILE, LABELS_TMP = '/mnt/data/m1plus/pulldown-labels', '/mnt/data/m1plus/pulldown-labels.tmp'
UI = os.path.join('rootfs', 'release/assets/default/raw/ui/dialog/dropdown_dialog.bin')
N = 8    # the stock tiles (and the slots: the pull-down holds eight)
NT = 17  # every tile: the stock ones and the nine of ours


class PD(Machine):
    """The pull-down dialog init hook harness: stock init mocked at its resume point."""

    def __init__(self, fs=None):
        super().__init__()
        self.handlers[pod.PULLDOWN_INIT + 12] = 'stock_pulldown_resume'
        self.dlg = self.alloc(0x80)
        if fs is not None: self.fs[FILE] = fs

    def _hook(self, u, address, size, _):
        if self.handlers.get(address) == 'stock_pulldown_resume':
            self.calls.append(('stock_pulldown_resume', u.reg_read(UC_MIPS_REG_A0), u.reg_read(UC_MIPS_REG_A1)))
            u.reg_write(UC_MIPS_REG_V0, self.init_ret & 0xffffffff); u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA)); return
        super()._hook(u, address, size, _)

    def open(self, dlg=None):
        return self.call(PSYMS['m1plus_pulldown_init'], a0=self.dlg if dlg is None else dlg, a1=0, count=3000000)

    def load_order(self):
        """Call pd_load_order(buf) directly and return the shown tile ids."""
        buf = self.alloc(NT)
        self.u.mem_write(buf, bytes([0xff] * NT))
        n = self.call(PSYMS['pd_load_order'], a0=buf, count=3000000)
        return list(self.u.mem_read(buf, n)) if n else []


def hook_tests(ctx):
    expect, P = ctx.expect, pod_pages
    d = built_demo_bytes(); image = bytearray(d)
    word = lambda a: struct.unpack_from('<I', d, pod.fileoff(image, a))[0]

    # -- 0. the hook and what it relies on ---------------------------------------------------------------------------
    w0, w1, w2, w3 = (word(pod.PULLDOWN_INIT + 4 * i) for i in range(4))
    expect(pod.PULLDOWN_INIT == 0x476514 and pod.PULLDOWN_INIT_PROLOGUE == (0x3c1c0059, 0x279c203c, 0x0399e021)
           and w0 == pod.j(PSYMS['m1plus_pulldown_init']) and w1 == 0 and w2 == pod.PULLDOWN_INIT_PROLOGUE[2] and w3 == 0x1080003c == pod.PULLDOWN_PINS[0][1],
           'dialog_dropdown_dialog_init starts with j m1plus_pulldown_init; nop; the trampoline resumes at its beqz a0')
    expect(MANIFEST['hook_pulldown']['addr'] == pod.PULLDOWN_INIT and MANIFEST['hook_pulldown']['target'] == PSYMS['m1plus_pulldown_init'], 'the manifest records the hook')
    expect(all(word(a) == old for a, old, _ in pod.PULLDOWN_PINS[1:]), 'every pinned stock word of the dialog init, its dispatcher and its handlers is as pinned')
    expect([a for a, _, _ in pod.PULLDOWN_PINS][1:4] == [0x4d1fa4, 0x4d1fb0, 0x4d1fb8] and word(0x4d1fa4) == 0x24a5dec0,
           'the navigator\'s dialog-init dispatcher (strcmp "dialog/dropdown_dialog", then the GOT call of the init) is pinned')
    expect(d[pod.fileoff(image, 0x74dec0):][:23] == b'dialog/dropdown_dialog\0', 'the dispatcher compares with the dialog\'s name')
    expect(pod.PULLDOWN_INIT not in range(pod.PLAYMORE_INIT - 12, pod.PLAYMORE_INIT + 12) and 'pulldown.c' in pod.SOURCES, 'a hook of its own, in the payload sources')
    gp = []
    m = PD(); m.u.hook_add(UC_HOOK_CODE, lambda u, a, s, _: gp.append(u.reg_read(UC_MIPS_REG_GP)), begin=pod.PULLDOWN_INIT + 12, end=pod.PULLDOWN_INIT + 12)
    m.open()
    expect(gp == [pod.GP], f'the trampoline restores $gp before the stock body ({[hex(g) for g in gp]})')
    expect(m.calls[0] == ('stock_pulldown_resume', m.dlg, 0), 'the stock init runs first, with its arguments')
    m = PD(); m.init_ret = 0x10; ret = m.open()
    expect(ret == 0x10 and not [c for c in m.calls if c[0] in ('widget_on', 'widget_lookup')], 'a stock init that fails: its result is returned and nothing else runs')
    m = PD(); ret = m.open(dlg=0)
    expect(ret == 0 and not [c for c in m.calls if c[0] in ('widget_on', 'widget_lookup')], 'a null dialog: the stock result, nothing bound or looked up')

    # -- 3b. the bar copy at the dialog's init: the Battery Percentage and the EQ mark are there in the first frame, not one timer tick later ---------
    bp, lo = (cdefs.defines(os.path.join(ROOT, 'patch', f), strings=True) for f in ('battery.h', 'lineout.h'))

    def bar_machine(pct=b'87\n', eq=1, digital=0, kill=False):
        m = PD(); m.fs[bp['BP_FILE']] = b'1\n'; m.fs[bp['BP_GAUGE']] = pct
        m.lbl = m.widget(bp['BP_LABEL_DD']); m.props[(m.lbl, 'visible')] = 0
        m.bg = m.widget(bp['BP_BG_DD']); m.props[(m.bg, 'visible')] = 0
        m.left = m.widget(lo['LO_GROUP']); m.eq = m.widget(lo['EQ_IND']); m.props[(m.eq, 'visible')] = 0
        m.dig = m.widget(lo['EQ_DIGITAL']); m.props[(m.dig, 'visible')] = digital   # what stock's face call left of the glyph
        m.u.mem_write(pod.DATA['EQ_FLAG'][0], bytes([eq]))
        if kill: m.present.add('/mnt/mmc/m1plus-off')
        m.open()
        return m

    shown = lambda m, h: [c[2] for c in m.calls if c[0] == 'widget_set_visible' and c[1] == h]
    m = bar_machine()
    expect([c[2] for c in m.calls if c[0] == 'widget_set_text_utf8' and c[1] == m.lbl] == ['87'] and shown(m, m.lbl) == [1] and shown(m, m.bg) == [1] and shown(m, m.eq) == [1],
           'the init shows the Battery Percentage (the bare number and its backdrop) and the EQ mark at once (Equalizer on, the digital-out glyph hidden by stock\'s face)')
    m = bar_machine(digital=1)
    expect(shown(m, m.eq) == [] and shown(m, m.lbl) == [1], 'the digital-out glyph still shows: the mark stays hidden, the percentage is there')
    m = bar_machine(eq=0)
    expect(shown(m, m.eq) == [] and shown(m, m.lbl) == [1], 'Equalizer off: no mark')
    m = bar_machine(pct=b'x')
    expect(shown(m, m.lbl) == [] and shown(m, m.bg) == [] and not [c for c in m.calls if c[0] == 'widget_set_text_utf8'], 'a bad gauge: the label and its backdrop stay hidden')
    m = bar_machine(kill=True)
    expect(shown(m, m.lbl) == [] and shown(m, m.bg) == [] and shown(m, m.eq) == [] and not [c for c in m.calls if c[0] == 'widget_set_text_utf8'] and 'view_bar_left' not in {c[1] for c in m.calls if c[0] == 'widget_lookup'},
           'kill switch: nothing of this happens')

    # -- 3c. the bar copy's clock follows 24-Hour Time as the real bar does (patch/pulldown.c pd_clock): stock's change_time24h_12h formats only the real bar
    C = cdefs.defines(os.path.join(ROOT, 'patch', 'offsets.inc'), strings=True)
    CLOCK, H24 = C['PD_CLOCK_NAME'], pod.DATA['TIME_24H'][0]
    def clocked(byte, kill=False, widget=True):
        m = PD()
        if widget: m.clock = m.widget(CLOCK)
        m.u.mem_write(H24, bytes([byte]))
        if kill: m.present.add('/mnt/mmc/m1plus-off')
        m.open()
        return [c for c in m.calls if c[0] == 'digit_clock_set_format' and widget and c[1] == m.clock]
    sets = clocked(0)
    expect(pod.DATA['TIME_24H'] == (0xa0a1d0, 'time24hflag') and CLOCK == 'bar_dclock' and awtk_ui.parse(open(os.path.join(WORK, UI), 'rb').read()).find(CLOCK).get('format') == 'hh:mm'
           and len(sets) == 1 and sets[0][2] == C['PD_CLOCK_12H'] == 'HH:TT', '24-Hour Time off: the bar copy\'s clock takes the real bar\'s 12 h format "HH:TT", once')
    expect(not clocked(1) and not clocked(0, kill=True) and not clocked(0, widget=False), '24-Hour Time on, the kill switch, or no clock widget: the asset\'s "hh:mm" stays')

    # -- 4. the parser (pd_load_order): explicit cases and 600-case fuzz against pod_pages.parse_pulldown ---------------
    default = list(range(N))
    for name, fs in (('no file', None), ('the default file', b'01234567\n'), ('without the newline', b'01234567'), ('the default with an empty hidden part', b'01234567-\n'), ('the default with ours listed as hidden', b'01234567-89abcdef\n')):
        m = PD(fs=fs); got = m.load_order()
        expect(got == default and P.parse_pulldown(fs) == default, f'{name}: pd_load_order returns the default stock order ({got})')
    for name, fs in (('an unknown character', b'0123456x\n'), ('an id twice', b'0120\n'), ('an id twice across the parts', b'01-1\n'), ('a second dash', b'0-1-2\n'),
                     ('an empty file', b''), ('too long', b'01234567-0123\n'), ('upper case', b'ABC\n'), ('a character out of range', b'h\n'), ('nine tiles shown', b'012345678\n'), ('nine shown, the rest listed', b'012345678-9a\n'), ('a space', b'01 2\n'), ('a second line', b'01\n23\n')):
        m = PD(fs=fs); got = m.load_order()
        expect(got == default and P.parse_pulldown(fs) == default, f'{name} ({fs!r}): pd_load_order returns the default ({got})')
    cases = [('reversed', b'76543210\n', list(range(7, -1, -1))), ('two swapped', b'10234567\n', [1, 0, 2, 3, 4, 5, 6, 7]),
             ('the second row first', b'45670123\n', [4, 5, 6, 7, 0, 1, 2, 3]), ('some hidden, the rest in the file\'s order', b'5130-2467\n', [5, 1, 3, 0]),
             ('hidden tiles listed in any order', b'6-5740132\n', [6]), ('without the hidden part', b'72\n', [7, 2]), ('one tile', b'3\n', [3]),
             ('the default order with the hidden part empty and tile 7 hidden', b'0123456-7\n', [0, 1, 2, 3, 4, 5, 6]), ('no newline', b'201', [2, 0, 1]),
             ('our tile Sleep', b'8\n', [8]), ('our tiles EQ + Settings', b'a9\n', [10, 9]), ('seven stock + EQ', b'0123456a\n', [0, 1, 2, 3, 4, 5, 6, 10]),
             ('mixed stock and ours', b'9831a-0\n', [9, 8, 3, 1, 10]), ('AirPlay + DLNA + Transfer + Shot + Appearance', b'cdefg\n', [12, 13, 14, 15, 16])]
    for name, fs, order in cases:
        m = PD(fs=fs); got = m.load_order()
        expect(got == order and P.parse_pulldown(fs) == order, f'{name} ({fs!r}): pd_load_order returns {order} ({got})')
    for name, fs in (('a bare newline', b'\n'), ('a bare dash', b'-'), ('all listed as hidden', b'-01234567\n'), ('all hidden, any order', b'-76543210')):
        m = PD(fs=fs); got = m.load_order()
        expect(got == [] and P.parse_pulldown(fs) == [], f'{name} ({fs!r}): pd_load_order returns [] ({got})')
    rnd = random.Random(11)
    for _ in range(600):
        n = rnd.choice((0, 1, 2, 3, 5, 8, 9, 10, 11, 12, 13, 15, 16, 17, 18, 19, 20, 21))
        pool = b'0123456789abcdefg\n -x' if rnd.random() < 0.3 else b'0123456789abcdefg-' if rnd.random() < 0.6 else b'01234567'
        data = bytes(rnd.choice(pool) for _ in range(n))
        if rnd.random() < 0.5:   # a valid-looking permutation with at most one '-'
            ids = list(b'0123456789abcdefg'); rnd.shuffle(ids); ids = ids[:rnd.randrange(0, 18)]
            if rnd.random() < 0.8: ids.insert(rnd.randrange(0, len(ids) + 1), ord('-'))
            data = bytes(ids) + rnd.choice((b'', b'\n'))
        m = PD(fs=data); got = m.load_order()
        order = P.parse_pulldown(data)
        if got != order: expect(False, f'parser model differs for {data!r}: got {got}, wanted {order}'); break
    else: expect(True, 'pd_load_order reads 600 random files as the Python model does (shown tiles in order; more than eight shown is the default)')
    expect(P.parse_pulldown(None) == default and P.parse_pulldown(b'') == default and P.parse_pulldown(b'01234567\n') == default and P.parse_pulldown(b'\n') == [] and P.parse_pulldown(b'-') == []
           and P.parse_pulldown(b'20-1') == [2, 0] and P.parse_pulldown(b'0-0') == default and P.parse_pulldown(b'0-1-2') == default and P.parse_pulldown(b'8') == [8]
           and P.parse_pulldown(b'a') == [10] and P.parse_pulldown(b'a98-01234567') == [10, 9, 8] and P.parse_pulldown(b'b') == [11] and P.parse_pulldown(b'c') == [12] and P.parse_pulldown(b'dc') == [13, 12] and P.parse_pulldown(b'e') == [14] and P.parse_pulldown(b'g') == [16] and P.parse_pulldown(b'h') == default and P.parse_pulldown(b'0123456-7890') == default and P.parse_pulldown('31\n') == [3, 1]
           and P.parse_pulldown(b'01234567a') == default and P.parse_pulldown(b'0123456a') == [0, 1, 2, 3, 4, 5, 6, 10] and P.parse_pulldown(b'01234567-89a\n') == default
           and P.parse_pulldown(b'-0123456789abcdefg') == [] and P.parse_pulldown(b'0123456789abcdefg-') == default and P.parse_pulldown(b'a' * 17) == default,
           'the Python model: "<shown>[-<hidden>]" over the ids 0-9 and a-g, a bare newline or dash hides all, an invalid file (or more than eight shown) is the default')
    expect(P.format_pulldown(default) == '01234567-89abcdefg\n' and P.format_pulldown([]) == '-0123456789abcdefg\n' and P.format_pulldown([3, 1]) == '31-02456789abcdefg\n' and P.format_pulldown([10, 8]) == 'a8-012345679bcdefg\n'
           and all(P.parse_pulldown(P.format_pulldown(o)) == o for o in ([], [0], [7, 6], [4, 0, 2], list(range(7, -1, -1)), [10, 9, 8, 0, 1, 2, 3, 4], [8], [16], [11, 10, 9, 8, 7, 6, 5, 4], [13, 12, 11, 10, 9, 8, 7, 6])) and len(P.format_pulldown([3, 1])) < P.PULLDOWN_FILE_MAX
           and P.PULLDOWN_FILE_MAX == 21 and len(P.format_pulldown([])) < P.PULLDOWN_FILE_MAX and P.PULLDOWN_SLOTS == 8 and len(P.PULLDOWN_TILES) == 17 and P.PULLDOWN_CHARS == '0123456789abcdefg',
           'what the page saves is what the parser reads, and fits the file cap')


# ---------------------------------------------------------------------------------------------------------------------------------
# The Settings Files page lists the new file like home-menu

def files_tests(ctx):
    expect, P = ctx.expect, pod_pages
    expect(P.SETTING_FILES.index('pulldown-tiles') == P.SETTING_FILES.index('home-menu') + 1 and P.SETTING_FILES.count('pulldown-tiles') == 1, 'the Settings Files page lists pulldown-tiles right after home-menu (patch/setfiles.c has it in the same place)')
    src = open(os.path.join(ROOT, 'patch', 'setfiles.c')).read()
    expect('{PULLDOWN_FILE, K_MENU}' in src and src.index('{MENU_FILE, K_MENU}') < src.index('{PULLDOWN_FILE, K_MENU}') < src.index('{KBZH_FILE, K_CHAR}'),
           'and shows its first 12 characters like home-menu (the seeded value is checked in homecover.py files_tests)')


# ---------------------------------------------------------------------------------------------------------------------------------
# The "inside settings" flags (stock syssetinto_flag / playsetinto_flag): a settings page left through the top-right Now Playing button stays in the window stack behind
# the player with its flag set, which disables and unbinds its pull-down tile. The hook reconciles the flags with the window stack before the stock init reads them, and
# the call site that opens the page after a tile tap restacks the page that is still there.

SYS, PLAY = pod.DATA['SYSSET_FLAG'][0], pod.DATA['PLAYSET_FLAG'][0]
NAV = {'sysset_page': 'systemset/sysset_page', 'playset_page': 'playset/playset_page'}
FLAG = {'sysset_page': SYS, 'playset_page': PLAY}


# What the stock pages' handlers start and stop (disassembled; docs/modules/settings.md "Stock pages"): page -> event -> (resources started, resources stopped).
# Bluetooth: init 0x4a4b7c starts discovery (btStartSearch, when Bluetooth is on) and the list timer, 0x12c handler 0x4a3480 removes the timer and calls btStopSearch, 0x12d handler 0x4a4488 only rebuilds the list and restores the timer.
# Wi-Fi: init 0x4b1aa8.. scans (wifi_scan, when Wi-Fi is on) on every open and adds the poll timer, 0x12c handler 0x4b0928 clears the scan countdown and removes the timer, 0x12d handler 0x4b1494 rebuilds the list and restores the timer.
# Display: a list built once, no 0x12c / 0x12d handler.
STOCK_LIFE = {'bluetooth_page': {'init': (('bt_search', 'bt_timer'), ()), 'bg': ((), ('bt_search', 'bt_timer')), 'fg': (('bt_timer',), ())},
              'wifi_page': {'init': (('wifi_scan', 'wifi_timer'), ()), 'bg': ((), ('wifi_timer',)), 'fg': (('wifi_timer',), ())},
              'display_page': {}}


class SF(PD):
    """The window manager's children as a stack of named windows (the name at +0x10, as the payload reads it), the two flags, and the stock calls the page opening makes."""

    def __init__(self, stack=(), sys=0, play=0, lv_ok=False, **kw):
        super().__init__(**kw)
        self.stack, self.nav_fail, self.switch_fail, self.seen = [], False, False, None
        self.open_fail = True   # our own page (window_open) will not open: the older tests below run the stock route; playtile_tests opens it (SFO)
        self.lv_ok = lv_ok
        if lv_ok: self.handlers[PSYMS['lvh_open']] = 'lvh_open'
        self.run, self.life, self.bt_on, self.wifi_on = set(), [], False, True   # what the stock pages have started (STOCK_LIFE), the events they got, Bluetooth and Wi-Fi enabled
        self.did = []   # every resource start, in order: what init does per open ('wifi_scan', 'bt_search') shows up once per open
        for n in stack: self.push(n)
        self.setword(SYS, sys); self.setword(PLAY, play)

    def push(self, name):
        w = self.alloc(0x40); self.u.mem_write(w, bytes(0x40)); self.setword(w + O['WIDGET_NAME'], self.cstr(name))
        self.stack.append((name, w)); self.sync()

    def sync(self):
        self.children[self.wm] = [w for _, w in self.stack]
        main = [w for n, w in self.stack if 'dialog' not in n]
        self.top_main = main[-1] if main else 0

    def event(self, page, ev):
        """One stock lifecycle event of a stock page (STOCK_LIFE): init on a new open, 'bg' = EVT_WINDOW_TO_BG (0x12c), 'fg' = EVT_WINDOW_TO_FG (0x12d)."""
        self.life.append((page, ev))
        if page not in STOCK_LIFE or ev not in STOCK_LIFE[page]: return
        start, stop = STOCK_LIFE[page][ev]
        start = [r for r in start if (r != 'bt_search' or self.bt_on) and (r != 'wifi_scan' or self.wifi_on)]
        self.did += start
        self.run |= set(start)
        self.run -= set(stop)

    def names_(self): return [n for n, _ in self.stack if 'dialog' not in n]
    def flags(self): return (self.word(SYS), self.word(PLAY))
    def name_of(self, w): return next((n for n, h in self.stack if h == w), None)

    def _hook(self, u, address, size, _):
        name = self.handlers.get(address)
        a0, a1, a2, a3 = (u.reg_read(r) for r in (UC_MIPS_REG_A0, UC_MIPS_REG_A1, UC_MIPS_REG_A2, UC_MIPS_REG_A3))
        if name == 'stock_pulldown_resume':
            self.seen = self.flags()   # what the stock init's tile visitor reads
            return super()._hook(u, address, size, _)
        elif name == 'window_manager_get_top_window':
            ret = self.stack[-1][1] if self.stack else 0
        elif name == 'window_manager_switch_to':
            self.calls.append(('switch_to', self.name_of(a1), self.name_of(a2), a3))
            ret = 1
            if not self.switch_fail and a0 == self.wm:
                ent = next(e for e in self.stack if e[1] == a2); old = self.name_of(a1)
                self.stack.remove(ent); self.stack.append(ent); self.sync(); ret = 0
                self.event(old, 'bg')   # window_manager_switch_to with a3 0 (0x67cc04): EVT_WINDOW_TO_BG (0x12c) to the window left, then the old window is not closed
                self.calls.append(('to_fg', ent[0])); self.event(ent[0], 'fg')   # and EVT_WINDOW_TO_FG (0x12d) (0x67cbe8) to the restacked window
        elif name == 'lvh_open':
            self.calls.append(('window_open', 'm1plus_lvgl'))
            if self.open_fail or self.windows.get('m1plus_lvgl', 1) == 0:
                ret = 0xffffffff
            else:
                self.push('m1plus_lvgl'); ret = 0
        elif name == 'window_open' and self.read_cstr(a0).startswith(('m1plus_playset', 'm1plus_ps')):   # (other assets: the base machine's)
            asset = self.read_cstr(a0); self.calls.append(('window_open', asset)); ret = 0
            if not self.open_fail:   # a Playback Settings page of ours: its window is named by the asset's root (<asset>_page), stacked on top
                self.push(asset + '_page'); ret = self.stack[-1][1]
        elif name == 'window_close' and self.name_of(a0):   # a window of the stack: it leaves the stack
            self.calls.append(('window_close', self.name_of(a0))); ret = 0
            self.stack.remove(next(e for e in self.stack if e[1] == a0)); self.sync()
        elif name == 'navigator_to':
            page = self.read_cstr(a0); self.calls.append(('navigator_to', page)); ret = 0x10
            if not self.nav_fail:
                short = page.split('/')[-1]; self.push(short); ret = 0; self.event(short, 'init')   # a new window: its init runs
                if short in FLAG: self.setword(FLAG[short], 1)   # the page's init
        else:
            return super()._hook(u, address, size, _)
        u.reg_write(UC_MIPS_REG_V0, ret & 0xffffffff); u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))

    def pulldown(self):
        """The swipe: the dialog is built over the stack (flags reconciled, then the stock init reads them)."""
        self.push('dropdown_dialog'); self.open(); self.seen_now = self.seen
        self.stack = [e for e in self.stack if e[0] != 'dropdown_dialog']; self.sync()   # the modal dialog quits
        return self.seen

    def tap(self, page):
        """A tile tap on a tile the stock handler took: flag 2, dialog quit; the caller's call opens the page."""
        self.setword(FLAG[page], 2)
        return self.call(PSYMS['pd_open_settings'], a0=self.cstr(NAV[page]), count=3000000)

    def back(self):
        """The page's Back handler: clears a positive flag, closes the front window."""
        n, _ = self.stack[-1]
        if n in FLAG and self.word(FLAG[n]) > 0: self.setword(FLAG[n], 0)
        self.stack.pop(); self.sync()


def flags_tests(ctx):
    expect = ctx.expect
    P, S, R, H = 'playing_page', 'sysset_page', 'playset_page', 'home_page'
    RN = 'm1plus_radionp'

    def seen(stack, sys=0, play=0, **kw):
        m = SF(stack, sys, play, **kw); return m.pulldown(), m

    # -- the stock init reads the reconciled flags
    f, _ = seen([H, S, P], sys=1)
    expect(f == (0, 0), f'System Settings behind the player: its flag is 0 when the stock init binds the tile ({f})')
    f, _ = seen([H, R, P], play=1)
    expect(f == (0, 0), f'Playback Settings behind the player: flag 0 ({f})')
    f, _ = seen([H, S, RN], sys=1)
    expect(f == (0, 0), f'behind Radio Now Playing: flag 0 ({f})')
    f, _ = seen([H, S], sys=1)
    expect(f == (1, 0), f'the settings page in front: stock, its flag stays 1 and the tile stays disabled ({f})')
    f, _ = seen([H, R], play=1)
    expect(f == (0, 1), f'Playback Settings in front: flag stays 1 ({f})')
    f, _ = seen([H, S, 'display_page'], sys=1)
    expect(f == (1, 0), f'a sub-page over the settings page: still inside settings, flag stays 1 ({f})')
    f, _ = seen([H, S, R], sys=1, play=1)
    expect(f == (1, 1), f'System Settings -> Playback sub-page: both flags stay 1 ({f})')
    f, _ = seen([H, S, R, P], sys=1, play=1)
    expect(f == (0, 0), f'System Settings -> Playback sub-page -> Now Playing leaves both flags 1 in stock; both pages are behind the player now, both 0 ({f})')
    f, _ = seen([H, S, R], sys=0, play=0)
    expect(f == (1, 1), f'back from the player to the sub-page: both pages are live again, both 1 ({f})')
    f, _ = seen([H, S], sys=0)
    expect(f == (1, 0), f'back from the player to the settings page: flag 1 again, the tile disabled as stock ({f})')
    f, _ = seen([H], sys=1, play=1)
    expect(f == (0, 0), f'no settings window at all (a stale flag): both 0 ({f})')
    f, _ = seen([H], sys=2, play=2)
    expect(f == (0, 0), f'a flag left at 2 by a page that failed to open: 0 ({f})')
    f, _ = seen([H, S], sys=2)
    expect(f == (1, 0), f'a flag at 2 with the page in front: 1 ({f})')
    f, _ = seen([S, H], sys=1)
    expect(f == (0, 0), f'a settings window left under Home: not inside settings, 0 ({f})')
    f, _ = seen([S, H], sys=0)
    expect(f == (0, 0), f'and it is not revived under Home ({f})')
    f, _ = seen([H, S, P, 'albuminfo_page'], sys=1)
    expect(f == (0, 0), f'the player between the settings page and the front: 0 ({f})')
    m = SF([H, S], sys=1); m.home_opened = 0; m.pulldown()
    expect(m.seen == (0, 0), 'a settings window that is not (or no longer) opened, still closing after Back, is not inside settings')
    m = SF([H, S, P], sys=1); m.init_ret = 5; m.pulldown()
    expect(m.seen == (0, 0), 'a stock init that fails is still run with the reconciled flags')

    # -- the tile tap opens the page
    for page in (S, R):
        m = SF([H, page, P]); fl = FLAG[page]
        r = m.tap(page)
        sw = [c for c in m.calls if c[0] == 'switch_to']
        expect(r == 0 and sw == [('switch_to', P, page, 0)] and not [c for c in m.calls if c[0] == 'navigator_to'] and m.names_() == [H, P, page] and m.word(fl) == 1,
               f'{page} behind the player: its window is restacked in front (switch_to, nothing closed), no second page, flag 1 ({sw}, {m.names_()}, {m.word(fl)})')
        m.back()
        expect(m.names_() == [H, P] and m.word(fl) == 0, f'Back from it: stock clears the flag and returns to the player ({m.names_()})')
        m = SF([H], 0, 0); r = m.tap(page)
        expect(r == 0 and [c for c in m.calls if c[0] in ('navigator_to', 'switch_to')] == [('navigator_to', NAV[page])] and m.names_() == [H, page] and m.word(fl) == 1,
               f'{page} gone: opened fresh by the stock call')
        m = SF([H], 0, 0); m.nav_fail = True; r = m.tap(page)
        expect(r == 0x10 and m.word(fl) == 0, f'{page} that will not open: the failure is returned and the flag is not left at 2 ({r:#x}, {m.word(fl)})')
        m = SF([H, page, P]); m.switch_fail = True; r = m.tap(page)
        expect(r == 0 and [c[0] for c in m.calls if c[0] in ('switch_to', 'navigator_to')] == ['switch_to', 'navigator_to'] and m.word(fl) == 1,
               'a restack that fails falls back to the stock open')
    m = SF([H]); r = m.call(PSYMS['pd_open_settings'], a0=m.cstr('systemset/display_page'), count=3000000)
    expect(r == 0 and [c for c in m.calls if c[0] in ('navigator_to', 'switch_to')] == [('navigator_to', 'systemset/display_page')] and m.flags() == (0, 0),
           'any other page is the stock call, flags untouched')

    # -- repeated cycles: page -> Now Playing -> pull-down -> tile -> Back, in both visit orders, never a second window
    for first, second in ((S, R), (R, S)):
        m = SF([H])
        m.call(PSYMS['pd_open_settings'], a0=m.cstr(NAV[first]), count=3000000)   # (flag 1 by the page's init)
        m.push(second); m.setword(FLAG[second], 1)                                 # the other settings page opened from it
        m.push(P)                                                                  # top-right Now Playing: switch_to with nothing closed
        for cycle in range(3):
            f = m.pulldown()
            expect(f == (0, 0), f'cycle {cycle} ({first} then {second}): both tiles enabled behind the player ({f})')
            m.tap(first)
            expect(m.names_()[-1] == first and sorted(m.names_()) == sorted([H, first, second, P]) and m.word(FLAG[first]) == 1,
                   f'cycle {cycle}: the first page is in front, the stack unchanged in size ({m.names_()}, {m.flags()})')
            f = m.pulldown()
            expect(f[0 if first == S else 1] == 1, f'cycle {cycle}: with the page in front its own tile is disabled again ({f})')
            m.back()   # to the player
            expect(m.names_()[-1] == P, f'Back returns to the player ({m.names_()})')
        m.tap(second)
        expect(m.names_() == [H, P, second] and m.word(FLAG[second]) == 1, f'{second}, still behind the player, comes forward too ({m.names_()})')

    # -- the build
    d = built_demo_bytes(); image = bytearray(d)
    word = lambda a: struct.unpack_from('<I', d, pod.fileoff(image, a))[0]
    stock = stock_demo_bytes()
    sw = lambda a: struct.unpack_from('<I', stock, pod.fileoff(stock, a))[0]
    jal = 0x0c000000 | (PSYMS['pd_open_settings'] >> 2)
    sites = pod.PULLDOWN_OPEN_SITES
    expect(sites == (0x4cdb34, 0x4cdb5c) and [sw(a) for a in sites] == [0x0411115f, 0x04111155] and [word(a) for a in sites] == [jal] * 2,
           'the two navigator_to calls after the pull-down dialog quits (flag 2) are jal pd_open_settings in the build; stock has bal navigator_to')
    expect([word(a + 4) for a in sites] == [0x2484ded8, 0x2484def0] and word(0x4cdb18) == 0x8f82a954 and word(0x4cdb28) == 0x8f82a964,
           'their delay slots (a0 = "playset/playset_page", "systemset/sysset_page") and the flag loads around them are stock\'s')
    expect(MANIFEST['hook_pulldown_open'] == {'sites': [hex(a) for a in sites], 'target': PSYMS['pd_open_settings']}, 'the manifest records the call sites')
    expect(pod.DATA['SYSSET_FLAG'] == (0xa0a168, 'syssetinto_flag') and pod.DATA['PLAYSET_FLAG'] == (0xa0a16c, 'playsetinto_flag'), 'the flags are stock\'s two words')
    expect(all(word(a) == old for a, old, _ in pod.PULLDOWN_PINS) and any(a == 0x475b04 for a, _, _ in pod.PULLDOWN_PINS) and any(a == 0x475b94 for a, _, _ in pod.PULLDOWN_PINS),
           'the tile handlers\' flag tests (they reject a nonzero flag; stock is untouched) are pinned with the rest')


def playtile_tests(ctx):
    """The Playback tile opens our Playback Settings page (LVGL), not stock's list; the flag follows our page, its sub-pages and stock's list; the System tile is as before."""
    expect = ctx.expect

    def SFO(*a, **kw):
        m = SF(*a, lv_ok=True, **kw); m.open_fail = False; return m
    P, S, R, H, O = 'playing_page', 'sysset_page', 'playset_page', 'home_page', 'm1plus_playset_page'
    own = lambda m: [c for c in m.calls if c[0] in ('window_open', 'navigator_to', 'switch_to')]
    seen = lambda stack, **kw: (lambda m: (m.pulldown(), m))(SFO(stack, **kw))

    m = SFO([H]); r = m.tap(R)
    expect(r == 0 and own(m) == [('window_open', 'm1plus_lvgl')] and m.names_() == [H, 'm1plus_lvgl'] and m.word(PLAY) == 1,
           f'no page open: the Playback tile opens LVGL Playback Settings, stock\'s list is not asked for ({own(m)}, {m.names_()}, {m.word(PLAY)})')
    m.back()
    m = SFO([H, O, P]); r = m.tap(R)
    expect(r == 0 and own(m) == [('switch_to', P, O, 0)] and m.names_() == [H, P, O] and m.word(PLAY) == 1,
           f'ours behind Now Playing: restacked, not opened twice ({own(m)}, {m.names_()})')
    closed = lambda m: [c[1] for c in m.calls if c[0] == 'window_close']
    m = SFO([H, O, 'm1plus_psmode_page', P]); r = m.tap(R)
    expect(r == 0 and own(m) == [('switch_to', P, O, 0)] and closed(m) == ['m1plus_psmode_page'] and m.names_() == [H, P, O],
           f'a picker of ours below the player: closed, then our page restacked, so the picker cannot be opened twice ({closed(m)}, {m.names_()})')
    m = SFO([H, O, 'm1plus_psbootvol_page', P, 'lyric_page']); r = m.tap(R)
    expect(r == 0 and closed(m) == ['m1plus_psbootvol_page'] and m.names_() == [H, P, 'lyric_page', O],
           f'a slider page below the player: closed, the windows above the player are left ({closed(m)}, {m.names_()})')
    m = SFO([H, O, 'm1plus_psmode_page', 'm1plus_psx_page', P]); r = m.tap(R)
    expect(closed(m) == ['m1plus_psx_page', 'm1plus_psmode_page'] and m.names_() == [H, P, O], f'two sub-pages: both closed, the topmost first ({closed(m)})')
    m = SFO([H, O, 'm1plus_psvolume_page', 'm1plus_psmaxvol_page', P]); r = m.tap(R)
    expect(closed(m) == ['m1plus_psmaxvol_page', 'm1plus_psvolume_page'] and m.names_() == [H, P, O], f'Volume & Sound and a slider page below the player: both closed, the hub restacked ({closed(m)}, {m.names_()})')
    m = SFO([H, O, P]); r = m.tap(R)
    expect(closed(m) == [], f'no sub-page: nothing is closed ({closed(m)})')
    m = SFO([H, S, 'display_page', P]); r = m.tap(S)
    expect(closed(m) == [] and m.names_() == [H, 'display_page', P, S], f'System: stock\'s sub-pages are left as before ({closed(m)}, {m.names_()})')
    m = SFO([H]); m.open_fail = True; r = m.tap(R)
    expect(r == 0 and own(m) == [('window_open', 'm1plus_lvgl'), ('navigator_to', NAV[R])] and m.names_() == [H, R] and m.word(PLAY) == 1,
           f'our page that will not open: the stock call, as before ({own(m)})')
    m = SFO([H]); m.open_fail = True; m.nav_fail = True; r = m.tap(R)
    expect(r == 0x10 and m.word(PLAY) == 0, f'neither opens: the failure is returned and the flag is not left at 2 ({r:#x}, {m.word(PLAY)})')
    m = SFO([H, R, P]); r = m.tap(R)
    expect(r == 0 and own(m) == [('window_open', 'm1plus_lvgl')] and m.names_() == [H, R, P, 'm1plus_lvgl'],
           f'stock\'s list left behind the player (reached from stock Home): the tile opens ours ({m.names_()})')

    # -- the flag
    f, _ = seen([H, O], play=0)
    expect(f == (0, 1), f'our page in front: flag 1, the tile disabled ({f})')
    f, _ = seen([H, O, 'm1plus_psmode_page'])
    expect(f == (0, 1), f'a picker of ours in front: flag 1 ({f})')
    f, _ = seen([H, O, 'm1plus_psmaxvol_page'])
    expect(f == (0, 1), f'a slider page of ours in front: flag 1 ({f})')
    f, _ = seen([H, O, 'm1plus_psvolume_page', 'm1plus_psmaxvol_page'])
    expect(f == (0, 1), f'a slider page over Volume & Sound over the hub: flag 1, the tile stays disabled on the sub-pages too ({f})')
    f, _ = seen([H, O, 'm1plus_psoutput_page'])
    expect(f == (0, 1), f'the Output page in front: flag 1 ({f})')
    f, _ = seen([H, O, 'm1plus_psoutput_page', P], play=1)
    expect(f == (0, 0), f'the player above Output: flag 0, the tile live ({f})')
    f, _ = seen([H, O, P], play=1)
    expect(f == (0, 0), f'the player above our page: flag 0, the tile live ({f})')
    f, _ = seen([H, O, 'm1plus_psmode_page', 'm1plus_radionp'])
    expect(f == (0, 0), f'Radio Now Playing above our picker: 0 ({f})')
    f, _ = seen([O, H])
    expect(f == (0, 0), f'our page left under Home: 0 ({f})')
    f, _ = seen([H, R], play=1)
    expect(f == (0, 1), f'stock\'s list reached from stock Home: flag 1 as before ({f})')
    f, _ = seen([H, R, P], play=1)
    expect(f == (0, 0), f'stock\'s list behind the player: 0 ({f})')
    f, _ = seen([H, R, P, O])
    expect(f == (0, 1), f'stock\'s list under the player with ours in front: 1 ({f})')
    f, _ = seen([H, O, P, R])
    expect(f == (0, 1), f'ours under the player with stock\'s list in front: 1 ({f})')
    m = SFO([H, O], play=1); m.home_opened = 0; m.pulldown()
    expect(m.seen == (0, 0), 'our page that is not opened (closing after Back) is not inside settings')
    f, _ = seen([H, S, O], sys=1)
    expect(f == (1, 1), f'System Settings -> our Playback page: both flags 1 ({f})')
    f, _ = seen([H, S, O, P], sys=1)
    expect(f == (0, 0), f'both behind the player: 0, 0 ({f})')

    # -- the System tile is as before
    m = SFO([H]); r = m.tap(S)
    expect(r == 0 and own(m) == [('navigator_to', NAV[S])] and m.names_() == [H, S] and m.word(SYS) == 1, 'System: no page open, the stock call')
    m = SFO([H, S, P]); r = m.tap(S)
    expect(r == 0 and own(m) == [('switch_to', P, S, 0)] and m.names_() == [H, P, S], 'System: restacked behind the player')


# ---------------------------------------------------------------------------------------------------------------------------------
# Headless actions (pd_exec_action, pd_toggle_net, pd_is_blocked, pd_open_dialog) and their stock pins

PD_SLEEP, PD_SETTINGS, PD_EQ, PD_POWER, PD_AIRPLAY, PD_DLNA, PD_TRANSFER, PD_SHOT, PD_APPEARANCE = range(8, 17)
PD_ACT_WIFI, PD_ACT_BT, PD_ACT_NP, PD_ACT_QUEUE, PD_ACT_ARTIST, PD_ACT_ALBUM = (NT + i for i in range(6))
PD_ACT_PODS, PD_ACT_BOOKS, PD_ACT_NOTES = NT + 7, NT + 8, NT + 10
PD_ACT_RD_NP, PD_ACT_RD_MY, PD_ACT_RD_RECENT, PD_ACT_RD_INFO, PD_ACT_RD_SEARCH = (NT + 20 + i for i in range(5))
QUIT = 0xd


class PT(SF):
    """Headless pull-down action harness: mocks lvcc_open/lvcc_is_open, airplay/dlna switches, poweroff helpers, and page-2 action targets."""

    def __init__(self, *a, **kw):
        kw.setdefault('lv_ok', True)
        super().__init__(*a, **kw)
        self.airplay, self.dialog_ret = 0, QUIT
        self.lvcc_ret, self.lvcc_opened = 0xffffffff, 0
        self.open_fail = False
        self.goto_ret, self.sinfo_ret = 1, 0
        self.lvh_player_ret, self.lvh_queue_ret, self.lvh_radio_ret = 0, 0, 0
        self.u.mem_write(pod.DATA['WIFI_FLAG'][0], b'\0')
        self.u.mem_write(pod.DATA['BT_FLAG'][0], b'\0')
        for n in ('lvcc_open', 'lvcc_is_open', 'lvh_player', 'lvh_queue', 'lvh_player_radio', 'pm_goto', 'podcasts_goto', 'books_goto', 'radio_open_at', 'sinfo_open', 'rn_open'):
            self.handlers[PSYMS[n]] = n

    def _hook(self, u, address, size, _):
        name = self.handlers.get(address)
        a0, a1 = u.reg_read(UC_MIPS_REG_A0), u.reg_read(UC_MIPS_REG_A1)
        if name == 'lvcc_open':
            self.calls.append(('lvcc_open',)); ret = self.lvcc_ret
        elif name == 'lvcc_is_open': ret = self.lvcc_opened
        elif name == 'lvh_player': ret = self.lvh_player_ret
        elif name == 'lvh_queue': self.calls.append(('lvh_queue',)); ret = self.lvh_queue_ret
        elif name == 'lvh_player_radio': ret = self.lvh_radio_ret
        elif name == 'pm_goto': self.calls.append(('pm_goto', a0)); ret = self.goto_ret
        elif name == 'podcasts_goto': self.calls.append(('podcasts_goto', self.read_cstr(a0) if a0 else None, a1)); ret = 0
        elif name == 'books_goto': self.calls.append(('books_goto', self.read_cstr(a0) if a0 else None)); ret = 0
        elif name == 'radio_open_at': self.calls.append(('radio_open_at', a0)); ret = 0
        elif name == 'sinfo_open': self.calls.append(('sinfo_open',)); ret = self.sinfo_ret
        elif name == 'rn_open': self.calls.append(('rn_open',)); ret = 0
        elif name == 'airplayGetFlag': ret = self.airplay
        elif name in ('stop_player', 'switch_wifitransport'): self.calls.append((name, a0)); ret = 0
        elif name in ('airplay_switch', 'dlna_switch'):   # stock's own switch: flip the setting byte (the ini write is its tail call, not modelled)
            addr = pod.DATA['AIRPLAY_FLAG' if name == 'airplay_switch' else 'DLNA_FLAG'][0]
            self.calls.append((name,)); self.u.mem_write(addr, bytes([self.u.mem_read(addr, 1)[0] ^ 1])); ret = 0
        elif name == 'awake_screen': self.calls.append(('awake_screen', self.word(pod.DATA['STANDBY_MODE'][0]))); ret = 0   # (standby_mode as it is when the screen is lit)
        elif name == 'getFormatString':
            self.calls.append(('getFormatString', self.read_cstr(a0), u.reg_read(UC_MIPS_REG_A2))); self.u.mem_write(a1, b'Confirm Shutdown?\0'); ret = 0
        elif name == 'navigator_to' and self.read_cstr(a0) == 'dialog/dropdown_dialog':
            self.calls.append(('navigator_to', 'dialog/dropdown_dialog')); ret = self.dialog_ret
        else: return super()._hook(u, address, size, _)
        u.reg_write(UC_MIPS_REG_V0, ret & 0xffffffff); u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))

    def exec_action(self, act):
        self.call(PSYMS['pd_exec_action'], a0=act, count=6000000)
        return list(self.calls)

    def toggle_net(self, tid):
        self.call(PSYMS['pd_toggle_net'], a0=tid, count=3000000)
        return list(self.calls)

    def is_blocked(self):
        return self.call(PSYMS['pd_is_blocked'], count=1000000)

    def open_dialog(self):
        ret = self.call(PSYMS['pd_open_dialog'], a0=self.cstr('dialog/dropdown_dialog'), count=3000000)
        return ret, list(self.calls)


def own_tests(ctx):
    expect = ctx.expect
    H, P_, SET, PEQ, SL, WT = 'home_page', 'playing_page', 'm1plus_settings_page', 'm1plus_peq_page', 'm1plus_sleeptimer_page', 'm1plus_wifitransfer_page'
    WIFI, BT = 'm1plus_wifi_page', 'm1plus_bluetooth_page'
    pages = lambda c: [x for x in c if x[0] in ('window_open', 'navigator_to', 'switch_to', 'window_close')]

    # -- pd_is_blocked: matches stock tile guards (DROPDOWN_BUSY == 2, POWER_USBSTATE == 2, airplayGetFlag() == 2)
    m = PT([H])
    expect(m.is_blocked() == 0, 'pd_is_blocked is 0 by default')
    for what, setup, want in (
        ('DROPDOWN_BUSY is 2', lambda m: m.setword(pod.DATA['DROPDOWN_BUSY'][0], 2), 1),
        ('DROPDOWN_BUSY is 1', lambda m: m.setword(pod.DATA['DROPDOWN_BUSY'][0], 1), 0),
        ('POWER_USBSTATE is 2', lambda m: m.setword(pod.DATA['POWER_USBSTATE'][0], 2), 1),
        ('POWER_USBSTATE is 1', lambda m: m.setword(pod.DATA['POWER_USBSTATE'][0], 1), 0),
        ('AirPlay is 2', lambda m: setattr(m, 'airplay', 2), 1),
        ('AirPlay is 1', lambda m: setattr(m, 'airplay', 1), 0),
    ):
        m = PT([H]); setup(m)
        expect(m.is_blocked() == want, f'pd_is_blocked with {what}: {want}')

    # -- Sleep Timer, Wi-Fi Transfer, Screenshot, Settings, Equalizer via pd_exec_action
    m = PT([H]); calls = m.exec_action(PD_SLEEP)
    expect(pages(calls) == [('window_open', 'm1plus_lvgl')], f'Sleep: opens our LVGL Sleep Timer page, never the stock Power page ({pages(calls)})')
    m = PT([H, SL, P_]); calls = m.exec_action(PD_SLEEP)
    expect(pages(calls) == [('switch_to', P_, SL, 0)] and m.names_() == [H, P_, SL], f'a Sleep Timer page left behind the player is brought to the front, not stacked twice ({pages(calls)})')
    m = PT([H, SL]); calls = m.exec_action(PD_SLEEP)
    expect(pages(calls) == [] and m.names_() == [H, SL], 'the Sleep Timer page already in front is left alone')
    m = PT([H]); m.windows = {'m1plus_lvgl': 0}; calls = m.exec_action(PD_SLEEP)
    expect(pages(calls) == [('window_open', 'm1plus_lvgl')] and m.names_() == [H], 'a Sleep Timer page that will not open: nothing else happens')

    m = PT([H]); m.net = 1; calls = m.exec_action(PD_TRANSFER)
    expect(pages(calls) == [('window_open', 'm1plus_lvgl')], f'Wi-Fi Transfer: with Wi-Fi up our LVGL Wi-Fi Transfer page opens ({pages(calls)})')
    m = PT([H]); m.net = 0; calls = m.exec_action(PD_TRANSFER)
    expect(pages(calls) == [] and toasts(m) == ['Connect to Wi-Fi first'], f'Wi-Fi Transfer without Wi-Fi: the toast, no page ({pages(calls)})')
    m = PT([H, WT, P_]); m.net = 1; calls = m.exec_action(PD_TRANSFER)
    expect(pages(calls) == [('switch_to', P_, WT, 0)] and m.names_() == [H, P_, WT], f'a Wi-Fi Transfer page left behind the player is brought to the front, not stacked twice ({pages(calls)})')
    m = PT([H, WT]); m.net = 1; calls = m.exec_action(PD_TRANSFER)
    expect(pages(calls) == [], 'the Wi-Fi Transfer page already in front is left alone')

    m = PT([H]); calls = m.exec_action(PD_SHOT)
    expect(('confirm', 'Take a screenshot?', 5) in calls and [c for c in calls if c[0] == 'navigator_to_with_context'] and not [c for c in pages(calls) if c[0] == 'window_open'],
           f'Screenshot: shot_start asks "Take a screenshot?", the Developer row\'s confirm, and opens no page ({calls})')

    m = PT([H]); calls = m.exec_action(PD_SETTINGS)
    expect(pages(calls) == [('window_open', 'm1plus_lvgl')], f'Settings: our LVGL Settings page is opened ({pages(calls)})')
    m = PT([H, SET, 'm1plus_display_page', P_]); calls = m.exec_action(PD_SETTINGS)
    expect(pages(calls) == [('window_close', 'm1plus_display_page'), ('switch_to', P_, SET, 0)] and m.names_() == [H, P_, SET],
           f'Settings already in the stack: its sub-pages are closed, then it is brought to the front (never a second instance) ({pages(calls)})')
    m = PT([H, SET]); calls = m.exec_action(PD_SETTINGS)
    expect(pages(calls) == [], 'Settings already in front: left alone')

    m = PT([H]); calls = m.exec_action(PD_EQ)
    expect(pages(calls) == [('window_open', 'm1plus_lvgl')], f'Equalizer: the LVGL Equalizer page opens ({pages(calls)})')
    m = PT([H, PEQ, 'm1plus_peqp_page', P_])
    h = {n: w for n, w in m.stack}; m.call(PSYMS['pd_note_opener'], a0=h['m1plus_peqp_page'], a1=h[PEQ])
    calls = m.exec_action(PD_EQ)
    expect(pages(calls) == [('window_close', 'm1plus_peqp_page'), ('switch_to', P_, PEQ, 0)], f'Equalizer already in the stack: the sub-pages it opened are closed, brought to the front ({pages(calls)})')
    m = PT([H, PEQ, 'm1plus_peqp_page', P_]); calls = m.exec_action(PD_EQ)
    expect(pages(calls) == [('switch_to', P_, PEQ, 0)] and 'm1plus_peqp_page' in m.names_(), f'a window above the Equalizer that it did not open is not closed ({pages(calls)})')
    m = PT([H]); m.windows = {'m1plus_lvgl': 0}; calls = m.exec_action(PD_EQ)
    expect(pages(calls) == [('window_open', 'm1plus_lvgl')], 'a page of ours that will not open: no further call, no crash')

    # -- Power Off: what the power key's long press does (on_wm_keylong_fun 0x4ce03c); shutdown itself is stock's poweroff_page
    STANDBY, KEYBLK = pod.DATA['STANDBY_MODE'][0], pod.DATA['POWERKEY_BLOCK'][0]
    opened = lambda c: [x for x in c if x[0] in ('awake_screen', 'getFormatString', 'confirm', 'navigator_to', 'system', 'reboot')]

    def power(answer=None, setup=None, nav_fail=False):
        m = PT([H]); m.confirm_yes = answer == 'yes'
        if answer == 'back': m.confirm_answer = 4
        m.nav_fail = nav_fail
        if setup: setup(m)
        calls = m.exec_action(PD_POWER)
        return m, opened(calls)

    m, c = power('yes')
    expect(c == [('awake_screen', 0), ('getFormatString', 'msg_poweroff', 0x200), ('confirm', 'Confirm Shutdown?', 1), ('navigator_to', 'poweroff_page')] and m.word(STANDBY) == 1 and m.names_() == [H, 'poweroff_page'],
           f'Power Off, Yes: the screen is lit, the confirm asks the text of msg_poweroff (kind 1, as the key), then poweroff_page opens; standby_mode stays 1 for it to take over ({c}, {m.word(STANDBY)})')
    expect(not any(x[0] in ('system', 'reboot', 'device_reboot') for x in m.calls), 'nothing powers the player off from our code (poweroff_page does it, after the resume record is saved)')
    for how in ('no', 'back'):
        m, c = power(how)
        expect(c == [('awake_screen', 0), ('getFormatString', 'msg_poweroff', 0x200), ('confirm', 'Confirm Shutdown?', 1)] and m.word(STANDBY) == 0 and m.names_() == [H],
               f'Power Off, {how}: nothing is opened and standby_mode is back to 0 ({c}, {m.word(STANDBY)})')
    m, c = power('yes', nav_fail=True)
    expect(c[-1] == ('navigator_to', 'poweroff_page') and m.word(STANDBY) == 0 and m.names_() == [H], 'a poweroff_page that will not open: standby_mode is released (the player is not left ignoring the key)')
    for what, setup in (('standby_mode 1 (a confirm is up)', lambda m: m.setword(STANDBY, 1)), ('standby_mode 2 (poweroff_page ran)', lambda m: m.setword(STANDBY, 2)), ('the key block word 2', lambda m: m.setword(KEYBLK, 2))):
        m, c = power('yes', setup)
        expect(c == [] and m.names_() == [H], f'Power Off with {what}: ignored, as the key is (no light, no dialog, no page)')
    m, c = power('yes', lambda m: m.setword(KEYBLK, 1))
    expect(c[-1] == ('navigator_to', 'poweroff_page'), 'the key block word is only checked for 2')

    # -- Wi-Fi and Bluetooth long-press actions (PD_ACT_WIFI / PD_ACT_BT) and shared window with Settings rows
    for act, label, page_win, stock_nav, sub_win, stock_arg in (
        (PD_ACT_WIFI, 'Wi-Fi', WIFI, 'systemset/wifi_page', 'm1plus_wifiinfo_page', pod_pages.STOCK_WIFI),
        (PD_ACT_BT, 'Bluetooth', BT, 'systemset/bluetooth_page', 'm1plus_btdevice_page', pod_pages.STOCK_BLUETOOTH),
    ):
        m = PT([H]); calls = m.exec_action(act)
        expect(pages(calls) == [('window_open', 'm1plus_lvgl')] and m.names_() == [H, 'm1plus_lvgl'], f'{label} hold action: opens our LVGL page, not stock ({pages(calls)})')
        m = PT([H, page_win]); calls = m.exec_action(act)
        expect(pages(calls) == [] and m.names_() == [H, page_win], f'{label}: {page_win} already in front is left alone ({pages(calls)})')
        m = PT([H, page_win, sub_win, P_])
        h = {n: w for n, w in m.stack}; m.call(PSYMS['pd_note_opener'], a0=h[sub_win], a1=h[page_win])
        calls = m.exec_action(act)
        expect(pages(calls) == [('window_close', sub_win), ('switch_to', P_, page_win, 0)] and m.names_() == [H, P_, page_win],
               f'{label}: behind player with {sub_win}, closes sub-page and restacks {page_win} ({pages(calls)}, {m.names_()})')
        m = PT([H]); m.windows = {'m1plus_lvgl': 0}; calls = m.exec_action(act)
        expect(pages(calls) == [('window_open', 'm1plus_lvgl'), ('navigator_to', stock_nav)], f'{label}: failed LVGL open falls back to stock {stock_nav} ({pages(calls)})')
        m = PT([H]); m.present.add('/mnt/mmc/m1plus-off'); calls = m.exec_action(act)
        expect(pages(calls) == [('navigator_to', stock_nav)], f'{label}: kill switch opens stock {stock_nav}, not LVGL ({pages(calls)})')
        m = PT([H, page_win, P_])
        row = m.alloc(12); m.setword(row, m.cstr('pod_row0')); m.setword(row + 4, pod_pages.ACT_STOCK); m.setword(row + 8, stock_arg)
        m.calls.clear(); m.call(PSYMS['on_row'], a0=row, count=6000000)
        expect(m.names_() == [H, P_, page_win] and ('switch_to', P_, page_win, 0) in pages(m.calls) and ('window_open', 'm1plus_lvgl') not in m.calls,
               f'{label}: Settings row restacks {page_win} behind player instead of opening a second ({pages(m.calls)}, {m.names_()})')

    # -- Page 2 headless actions (Now Playing, Queue, Artist/Album, Podcasts/Books/Notes, Radio)
    m = PT([H]); calls = m.exec_action(PD_ACT_NP)
    expect(('on_backtoplayer_onclick',) in calls, f'PD_ACT_NP falls back to m1_open_now_playing when lvh_player returns 0 ({calls})')
    m = PT([H]); m.lvh_player_ret = 1; calls = m.exec_action(PD_ACT_NP)
    expect(('on_backtoplayer_onclick',) not in calls, 'PD_ACT_NP does not call stock player when lvh_player handles it')
    m = PT([H]); calls = m.exec_action(PD_ACT_QUEUE)
    expect([c for c in calls if c[0] in ('lvh_queue', 'navigator_to')] == [('lvh_queue',), ('navigator_to', 'dialog/playqueue_dialog')],
           f'PD_ACT_QUEUE falls back to stock drawer when lvh_queue returns 0 ({calls})')
    m = PT([H]); m.lvh_queue_ret = 1; calls = m.exec_action(PD_ACT_QUEUE)
    expect([c for c in calls if c[0] in ('lvh_queue', 'navigator_to')] == [('lvh_queue',)],
           f'PD_ACT_QUEUE skips stock drawer when lvh_queue handles it ({calls})')
    for act, arg in ((PD_ACT_ARTIST, 1), (PD_ACT_ALBUM, 0)):
        m = PT([H]); calls = m.exec_action(act)
        expect(('pm_goto', arg) in calls and toasts(m) == [], f'action {act} calls pm_goto({arg}) ({calls})')
        m = PT([H]); m.goto_ret = 0; calls = m.exec_action(act)
        expect(('pm_goto', arg) in calls and toasts(m) == ['Not found'], f'action {act} toasts Not found when pm_goto returns 0 ({toasts(m)})')
    m = PT([H]); calls = m.exec_action(PD_ACT_PODS)
    expect(('podcasts_goto', None, 0) in calls, f'PD_ACT_PODS calls podcasts_goto(NULL, 0) ({calls})')
    m = PT([H]); calls = m.exec_action(PD_ACT_BOOKS)
    expect(('books_goto', None) in calls, f'PD_ACT_BOOKS calls books_goto(NULL) ({calls})')
    EP, BKP = '/mnt/mmc/Podcasts/Hardcore History/ep2.mp3', '/mnt/mmc/Audiobooks/Moby Dick/part03.mp3'
    m = PT([H]); t = m.record(title='Ep', artist='Show', path=EP, name='ep2.mp3'); m.play([t], 0); calls = m.exec_action(PD_ACT_NOTES)
    expect(('podcasts_goto', EP, 1) in calls, f'PD_ACT_NOTES on podcast calls podcasts_goto(path, 1) ({calls})')
    m = PT([H]); t = m.record(title='Ch3', artist='Book', path=BKP, name='part03.mp3'); m.play([t], 0); calls = m.exec_action(PD_ACT_NOTES)
    expect(('books_goto', BKP) in calls, f'PD_ACT_NOTES on audiobook calls books_goto(path) ({calls})')
    m = PT([H]); calls = m.exec_action(PD_ACT_NOTES)
    expect(toasts(m) == ['Not found'], f'PD_ACT_NOTES with no spoken track toasts Not found ({toasts(m)})')
    m = PT([H]); calls = m.exec_action(PD_ACT_RD_NP)
    expect(('rn_open',) in calls, f'PD_ACT_RD_NP calls rn_open when lvh_player_radio returns 0 ({calls})')
    m = PT([H]); m.lvh_radio_ret = 1; calls = m.exec_action(PD_ACT_RD_NP)
    expect(('rn_open',) not in calls, 'PD_ACT_RD_NP skips rn_open when lvh_player_radio handles it')
    for act, at in ((PD_ACT_RD_MY, 0), (PD_ACT_RD_RECENT, 1), (PD_ACT_RD_SEARCH, 2)):
        m = PT([H]); calls = m.exec_action(act)
        expect(('radio_open_at', at) in calls, f'radio action {act} calls radio_open_at({at}) ({calls})')
    m = PT([H]); calls = m.exec_action(PD_ACT_RD_INFO)
    expect(('sinfo_open',) in calls and toasts(m) == [], f'PD_ACT_RD_INFO calls sinfo_open ({calls})')
    m = PT([H]); m.sinfo_ret = 1; calls = m.exec_action(PD_ACT_RD_INFO)
    expect(('sinfo_open',) in calls and toasts(m) == ['Not found'], 'PD_ACT_RD_INFO toasts Not found when sinfo_open fails')

    # -- AirPlay and DLNA (pd_toggle_net): calls stock's switch, toasts when turned on without Wi-Fi
    SW = (('AirPlay', PD_AIRPLAY, 'AIRPLAY_FLAG', 'airplay_switch'), ('DLNA', PD_DLNA, 'DLNA_FLAG', 'dlna_switch'))
    expect(pod.FUNCTIONS['airplay_switch'][2] == 0x507d78 and pod.FUNCTIONS['dlna_switch'][2] == 0x507d44 and pod.DATA['AIRPLAY_FLAG'][0] == 0xa0a1dd and pod.DATA['DLNA_FLAG'][0] == 0xa0a1de
           and pod_pages.PULLDOWN_TILES[12:14] == ('AirPlay', 'DLNA') and pod_pages.PULLDOWN_CHARS[12:14] == 'cd', 'the switches and setting bytes are stock\'s (0x507d78 / 0xa0a1dd, 0x507d44 / 0xa0a1de); ids c and d are AirPlay and DLNA')
    for label, tid, flag, fn in SW:
        addr = pod.DATA[flag][0]
        m = PT([H]); m.net = 1; calls = m.toggle_net(tid)
        expect([c for c in calls if c[0] in ('navigator_to', 'window_open')] == [] and calls[:1] == [(fn,)] and m.u.mem_read(addr, 1)[0] == 1 and toasts(m) == [],
               f'{label}: pd_toggle_net calls stock\'s {fn}, sets the byte to 1, no toast with Wi-Fi up ({calls})')
        calls = m.toggle_net(tid)
        expect(calls[:1] == [(fn,)] and m.u.mem_read(addr, 1)[0] == 0 and toasts(m) == [], f'{label}: second toggle turns it off, no toast')
        m = PT([H]); m.net = 0; calls = m.toggle_net(tid)
        expect(m.u.mem_read(addr, 1)[0] == 1 and toasts(m) == ['Connect to Wi-Fi first'],
               f'{label}: turned on with no Wi-Fi keeps preference on and toasts to connect first ({toasts(m)})')
        calls = m.toggle_net(tid)
        expect(m.u.mem_read(addr, 1)[0] == 0 and toasts(m) == [], f'{label}: turned off with no Wi-Fi: no toast')
    m = PT([H]); m.net = 1; both = m.toggle_net(PD_AIRPLAY) + m.toggle_net(PD_DLNA)
    expect([c[0] for c in both if c[0] in ('airplay_switch', 'dlna_switch')] == ['airplay_switch', 'dlna_switch'] and m.u.mem_read(pod.DATA['AIRPLAY_FLAG'][0], 1)[0] == 1 == m.u.mem_read(pod.DATA['DLNA_FLAG'][0], 1)[0],
           f'both switches flip their own byte ({both})')
    expect(not any(c[0] in ('system', 'airplay_start', 'dmr_serverstart', 'popen') for c in both), 'our code starts and stops no service: the stock network-status timer does, to match the byte')
    m = PT([H]); calls = m.toggle_net(PD_SLEEP)
    expect(not [c for c in calls if c[0] in ('airplay_switch', 'dlna_switch')] and toasts(m) == [], 'pd_toggle_net ignores non-network ids')
    # the stock timer that follows the byte (on_wm_timer_networkstatus 0x4d009c) is as the tile relies on it (pinned)
    d = built_demo_bytes(); image = bytearray(d)
    expect(all(struct.unpack_from('<I', d, pod.fileoff(image, a))[0] == w for a, w in ((0x507d84, 0x8f82afc4), (0x507da0, 0x38840001), (0x507da8, 0xa0440000), (0x507d50, 0x8f82afc0), (0x507d6c, 0x38840001), (0x507d74, 0xa0440000), (0x4d00ec, 0x8f99b494), (0x4d00f0, 0x0320f809), (0x4d0120, 0x8f99b498), (0x4d0124, 0x0320f809)))
           and all(a in [x for x, _, _ in pod.PULLDOWN_PINS] for a in (0x507d84, 0x507da0, 0x507da8, 0x507d50, 0x507d6c, 0x507d74, 0x4d00ec, 0x4d00f0, 0x4d0120, 0x4d0124)),
           'airplay_switch and dlna_switch flip one byte each; the network-status timer calls airplay_start and dmr_serverstart (pinned)')

    # -- pd_open_dialog: tries lvcc_open first, falls back to stock navigator_to on failure or kill switch, guards re-entry and modal dialogs
    m = PT([H]); m.lvcc_ret = 0; ret, calls = m.open_dialog()
    expect(ret == 0 and ('lvcc_open',) in calls and ('navigator_to', 'dialog/dropdown_dialog') not in calls, f'pd_open_dialog uses lvcc_open when available ({ret}, {calls})')
    m = PT([H]); m.lvcc_ret = 0xffffffff; ret, calls = m.open_dialog()
    expect(ret == QUIT and ('lvcc_open',) in calls and ('navigator_to', 'dialog/dropdown_dialog') in calls, f'pd_open_dialog falls back to stock dropdown_dialog when lvcc_open fails ({ret}, {calls})')
    m = PT([H]); m.lvcc_ret = 0; m.present.add('/mnt/mmc/m1plus-off'); ret, calls = m.open_dialog()
    expect(ret == QUIT and ('lvcc_open',) not in calls and ('navigator_to', 'dialog/dropdown_dialog') in calls, f'pd_open_dialog skips lvcc_open under kill switch ({ret}, {calls})')
    m = PT([H]); m.lvcc_opened = 1; ret, calls = m.open_dialog()
    expect(ret == 0 and ('lvcc_open',) not in calls and ('navigator_to', 'dialog/dropdown_dialog') not in calls, 'pd_open_dialog returns 0 when LVCC is already open')
    m = PT([H, 'volume_dialog']); m.lvcc_ret = 0; ret, calls = m.open_dialog()
    expect(ret == 0 and ('lvcc_open',) not in calls and ('navigator_to', 'dialog/dropdown_dialog') not in calls, 'pd_open_dialog returns 0 when a modal dialog sits above the top main window')

    # -- the build: the call that opens the dialog is the hook's, the words around it are stock's
    d = built_demo_bytes(); image = bytearray(d); stock = stock_demo_bytes()
    word = lambda a: struct.unpack_from('<I', d, pod.fileoff(image, a))[0]
    sw = lambda a: struct.unpack_from('<I', stock, pod.fileoff(stock, a))[0]
    site = pod.PULLDOWN_DIALOG_SITE
    expect(site == 0x4cdb04 and sw(site) == 0x0411116b and word(site) == 0x0c000000 | (PSYMS['pd_open_dialog'] >> 2) and word(site + 4) == 0x2484dec0 == sw(site + 4),
           'on_wm_tsmove_fun\'s modal navigator_to("dialog/dropdown_dialog") is jal pd_open_dialog in the build (stock: bal navigator_to), its delay slot (a0 = the name) is stock\'s')
    expect(word(0x4cdb0c) == 0x2403000d and word(0x4cdb10) == 0x14430014 and word(0x475b40) == 0x2405000d and word(0x475b44) == 0x0320f809,
           'stock\'s code after it only goes on for the result 0xd, which the tile handlers quit the dialog with (dialog_quit(a0, 0xd))')
    expect(MANIFEST['hook_pulldown_dialog'] == {'site': hex(site), 'target': PSYMS['pd_open_dialog']}, 'the manifest records the call site')
    expect(pod.FUNCTIONS['awake_screen'][2] == 0x4e76a8 and pod.FUNCTIONS['getFormatString'][2] == 0x4cceb8 and pod.DATA['STANDBY_MODE'][0] == 0xa0a100 and pod.DATA['POWERKEY_BLOCK'][0] == 0xa0a0fc
           and [(a, w) for a, w, _ in pod.PULLDOWN_PINS if 0x4ce03c < a < 0x4ce148] == [(0x4ce064, 0x8f91b360), (0x4ce06c, 0x1043002d), (0x4ce074, 0x8f84b06c), (0x4ce07c, 0x10830029), (0x4ce0ac, 0xae320000), (0x4ce0b0, 0x0411657d), (0x4ce0dc, 0xafb20018), (0x4ce0d0, 0x24060200),
                                                                                              (0x4ce0e8, 0x0411fb73), (0x4ce0ec, 0x2484df54), (0x4ce100, 0x04110fde), (0x4ce104, 0x24848840), (0x4ce10c, 0x1443000c), (0x4ce11c, 0x04110fe5), (0x4ce120, 0x248483fc), (0x4ce144, 0xae200000)]
           and d[pod.fileoff(image, 0x74df54):][:13] == b'msg_poweroff\0' and d[pod.fileoff(image, 0x7483fc):][:14] == b'poweroff_page\0' and d[pod.fileoff(image, 0x748840):][:26] == b'dialog/confirminfo_dialog\0',
           'the power key\'s long press (on_wm_keylong_fun) is as the Power Off tile copies it: its guards, the light, the confirm\'s context, the strings and Yes -> poweroff_page (pinned)')
    expect(pod.FUNCTIONS['dialog_quit'][2] == 0x653578 and pod.FUNCTIONS['airplayGetFlag'][2] == 0x5d1834 and pod.DATA['DROPDOWN_BUSY'][0] == 0xa0a120
           and all(word(a) == old for a, old, _ in pod.PULLDOWN_PINS), 'the stock functions and word the tap uses are the ones the tile handlers use (pinned)')
    p = [(a, old) for a, old, _ in pod.PULLDOWN_PINS if 0x4cdac8 <= a <= 0x4cdad4]
    expect(pod.DATA['PRESSDOWN_Y'][0] == 0xa0a150 and len(p) == 4 and all(sw(a) == old and word(a) == old for a, old in p),
           f'pressdown_y (0xa0a150) and the < 81 threshold words in on_wm_tsmove_fun are pinned and stock ({p})')


def stockopen_tests(ctx):
    """m1_open_stock (patch/common.c), which the Settings ACT_STOCK rows, the Wi-Fi row of the All System Settings hub (wifi_hub_open) and the Sleep Timer link use: a stock page
    that has no single_instance property is restacked when its window is still in the stack (the top-right Now Playing button leaves it there under the player), else opened by
    navigator_to. The model: navigator_to always adds a window, the Now Playing button restacks the player, a restack delivers EVT_WINDOW_TO_FG."""
    expect, P = ctx.expect, pod_pages
    H, PL = 'home_page', 'playing_page'

    def to_player(m):
        """The top-right Now Playing button: the player is restacked (EVT_WINDOW_TO_BG to the page it leaves, EVT_WINDOW_TO_FG to the player), or opened."""
        old = m.stack[-1][0] if m.stack else None
        ent = next((e for e in m.stack if e[0] == PL), None)
        if ent: m.stack.remove(ent); m.stack.append(ent); m.sync(); m.event(old, 'bg'); m.event(PL, 'fg')
        else: m.push(PL); m.event(old, 'bg'); m.event(PL, 'init')

    def open_(m, path, window):
        return m.call(PSYMS['m1_open_stock'], a0=m.cstr(path), a1=m.cstr(window) if window else 0, count=3000000)

    kinds = lambda m: [c for c in m.calls if c[0] in ('navigator_to', 'switch_to', 'to_fg')]
    names = [(path, window) for path, _, window in P.STOCK_PAGES]
    fresh = {'systemset/bluetooth_page', 'systemset/wifi_page'}
    expect(len(names) == 4 and {p for p, w in names if w is None} == fresh and {w for p, w in names if w} == {'usbset_page', 'synclink_page'},
           'the stock pages a Settings row opens: Bluetooth (its background handler stops discovery and only init restarts it), Wi-Fi (init scans on every open, the foreground handler only rebuilds the list) are opened afresh each time; the two pages of the USB Mode and SyncLink rows (no window event bound) are restacked')
    for path, window in names + [('systemset/display_page', 'display_page')]:   # (a page that names its window, the last component of its path: stock\'s Display list, which no row of ours opens now, as the model of the restack)
        if window is None: continue
        m = SF([H, PL])
        for cycle in range(5):
            m.calls = []; r = open_(m, path, window)
            if cycle == 0: R0 = set(m.run)
            if cycle == 0: ok = kinds(m) == [('navigator_to', path)]
            else: ok = [c[0] for c in kinds(m)] == ['switch_to', 'to_fg'] and kinds(m)[1] == ('to_fg', window) and kinds(m)[0][2:] == (window, 0)
            expect(r == 0 and ok and m.names_().count(window) == 1 and m.names_()[-1] == window,
                   f'{window} cycle {cycle}: {"opened by navigator_to" if cycle == 0 else "restacked, nothing opened, its foreground event delivered"}; one window, in front ({kinds(m)}, {m.names_()})')
            expect(m.run == R0 and m.life.count((window, 'init')) == 1 and m.life.count((window, 'fg')) == cycle,
                   f'{window} cycle {cycle}: what init started is running (the restack runs no init, a new open does): {sorted(m.run)} against {sorted(R0)}, {m.life.count((window, "init"))} init(s)')
            to_player(m)
            expect(m.names_()[-1] == PL and m.names_().count(window) == 1 and m.life.count((window, 'bg')) == cycle + 1, f'{window} cycle {cycle}: the Now Playing button leaves the page under the player, its background event delivered')
            expect(m.run == R0, f'{window} cycle {cycle}: the background event stops nothing ({sorted(m.run)})')
        m = SF([H, window, 'albuminfo_page', PL, 'allmusic_page']); m.calls = []; r = open_(m, path, window)
        expect(r == 0 and [c[0] for c in kinds(m)] == ['switch_to', 'to_fg'] and m.names_() == [H, 'albuminfo_page', PL, 'allmusic_page', window], f'{window} deep in the stack is brought to the front, the others keep their order ({m.names_()})')
        m = SF([H, window]); m.switch_fail = True; m.calls = []; r = open_(m, path, window)
        expect(r == 0 and [c[0] for c in kinds(m)] == ['switch_to', 'navigator_to'], f'{window}: a restack that stock refuses falls back to navigator_to')
        m = SF([H, window]); m.home_opened = 0; m.calls = []; r = open_(m, path, window)
        expect(r == 0 and [c[0] for c in kinds(m)] == ['navigator_to'] and m.names_().count(window) == 2, f'{window} that is closing is not restacked: navigator_to')
        m = SF([H, window]); m.wm = 0; m.calls = []; r = open_(m, path, window)
        expect(r == 0 and [c[0] for c in kinds(m)] == ['navigator_to'], f'{window}: no window manager, navigator_to')
        m = SF([H]); m.nav_fail = True; m.calls = []; r = open_(m, path, window)
        expect(r == 0x10 and [c[0] for c in kinds(m)] == ['navigator_to'] and m.names_() == [H], f'{window} that will not open: the navigator_to result is returned ({r:#x})')
        m = SF([H, window]); m.nav_fail = True; m.calls = []; r = open_(m, path, window)
        expect(r == 0 and [c[0] for c in kinds(m)] == ['switch_to', 'to_fg'], f'{window} in the stack: opened though navigator_to would refuse')

    # -- Bluetooth: its background handler stops discovery and only init restarts it, so the page is opened afresh, init (btStartSearch) running each time
    bt = next(p for p, w, win in P.STOCK_PAGES if p.endswith('bluetooth_page')); bwin = dict(names)[bt]
    for enabled in (True, False):
        m = SF([H, PL]); m.bt_on = enabled
        for cycle in range(3):
            m.calls = []; r = open_(m, bt, bwin)
            expect(r == 0 and kinds(m) == [('navigator_to', bt)] and m.names_().count('bluetooth_page') == cycle + 1 and m.names_()[-1] == 'bluetooth_page'
                   and m.life.count(('bluetooth_page', 'init')) == cycle + 1 and ('bt_search' in m.run) == enabled and 'bt_timer' in m.run,
                   f'Bluetooth ({"on" if enabled else "off"}) reopened after the Now Playing button, cycle {cycle}: a fresh window, init ran again, discovery is {"running" if enabled else "not started"} ({kinds(m)}, {sorted(m.run)})')
            to_player(m)
            expect('bt_search' not in m.run and m.names_()[-1] == PL, f'Bluetooth cycle {cycle}: the background handler stopped discovery')
    m = SF([H, 'bluetooth_page', PL]); m.bt_on = True; m.event('bluetooth_page', 'init'); m.event('bluetooth_page', 'bg'); m.calls = []; r = open_(m, bt, bwin)
    expect(r == 0 and kinds(m) == [('navigator_to', bt)] and 'bt_search' in m.run, 'a Bluetooth window deeper in the stack is not restacked: a new one is opened and discovery runs')

    # -- every page: what init does per open (STOCK_LIFE: wifi_scan with Wi-Fi on, btStartSearch with Bluetooth on) has happened again after open, Now Playing button, reopen,
    #    whether through a fresh init or through the foreground handler
    per_open = {'wifi_page': 'wifi_scan', 'bluetooth_page': 'bt_search', 'usbset_page': None, 'synclink_page': None}
    for path, _, window in P.STOCK_PAGES:
        page = path.split('/')[-1]
        m = SF([H, PL]); m.bt_on = True
        for cycle in range(3):
            open_(m, path, window); to_player(m)
        assert page in per_open
        eff = per_open[page]
        expect(eff is None or m.did.count(eff) == 3, f'{page}: {eff} ran once for each of the three opens, one open, Now Playing button, reopen apart ({m.did})')
    wp = next(p for p, w, win in P.STOCK_PAGES if p.endswith('wifi_page'))
    m = SF([H, PL]); m.wifi_on = False; open_(m, wp, None); to_player(m); open_(m, wp, None)
    expect('wifi_scan' not in m.did and m.names_().count('wifi_page') == 2, 'Wi-Fi off: no scan on either open')

    # -- the stock Wi-Fi page from the Settings row (our page refused) and from the hub row (kill switch): a fresh window and a scan on every reopen
    def settings_row(m): return open_(m, wp, None)   # the ACT_STOCK row's call (patch/m1plus.c) with the window of POD_STOCK
    def hub_row(m): return m.call(PSYMS['wifi_hub_open'], a0=m.cstr(wp), count=30000000)
    for name, opener, kill in (('Settings row', settings_row, False), ('hub row', hub_row, True)):
        m = SF([H, PL])
        if kill: m.present.add('/mnt/mmc/m1plus-off')
        for cycle in range(4):
            m.calls = []; r = opener(m)
            expect(r == 0 and kinds(m) == [('navigator_to', wp)] and m.names_().count('wifi_page') == cycle + 1 and m.names_()[-1] == 'wifi_page'
                   and m.life.count(('wifi_page', 'init')) == cycle + 1 and m.did.count('wifi_scan') == cycle + 1 and 'wifi_timer' in m.run,
                   f'Wi-Fi {name}, Wi-Fi on, cycle {cycle}: a fresh window, init ran and scanned again ({kinds(m)}, {m.did})')
            to_player(m)
        m = SF([H, 'wifi_page', PL]); m.wifi_on = True
        if kill: m.present.add('/mnt/mmc/m1plus-off')
        m.event('wifi_page', 'init'); m.event('wifi_page', 'bg'); m.calls = []; r = opener(m)
        expect(r == 0 and kinds(m) == [('navigator_to', wp)] and m.did.count('wifi_scan') == 2, f'Wi-Fi {name}: a stock window deeper in the stack is not restacked, a new one scans')
    m = SF([H]); m.present.add('/mnt/mmc/m1plus-off'); m.nav_fail = True
    r = m.call(PSYMS['wifi_hub_open'], a0=m.cstr('systemset/wifi_page'), count=30000000)
    expect(r == 0x10, 'hub Wi-Fi row: a page that will not open returns the navigator_to result, as before')


# ---------------------------------------------------------------------------------------------------------------------------------
# The swipe's gates (docs/modules/pulldown.md "Swipe gates and the window stack"): stock's on_wm_tsmove_fun opens the pull-down only while lockscreen_pageflag is not 1 and dropdown_menu_state is 0;
# a window that goes away without its EVT_WINDOW_CLOSE leaves the word set. The real stock on_wm_tsdown_fun / on_wm_tsmove_fun run under the emulator, once from the stock bytes and once from the built image.

TSDOWN, TSMOVE = pod.TSDOWN, 0x4cda28
LOCKW, STATEW, PRESSW = pod.DATA['LOCK_PAGEFLAG'][0], pod.DATA['DROPDOWN_STATE'][0], 0xa0a150
USBW, EXTW, PENDB, CHECK_USB = 0xa0a114, 0xa0a118, 0xa088d1, 0x4ce488   # usblink_status, usbdet_value, the USB page's pending byte, check_usb_status (TSDOWN_PINS)
SYSTEM_STUB, SETPCLINK, GETPCLINK = 0x747990, 0x5e9cb8, 0x5e9b3c; USB_LIBC = {0x7470b0: 'puts', 0x747030: 'memset', 0x747820: 'strcpy', 0x746d30: 'sprintf', 0x4d7cf0: 'get_mountdev'}   # V2.3's check_usb_status also calls these (the start branch)   # stock's lazy stub for system (its GOT slot 0xa07878 holds it), toolsSetpclinkStatus, toolsGetpclinkStatus: the poll's calls, trapped
SCAN = 'scanmusic_dialog'   # Auto Update's modal scan dialog (opened inside the response timer)
KILL_SD_ = '/mnt/mmc/m1plus-off'


class TG(SF):
    """The window stack (SF) with stock's two touch handlers run for real; stock=True restores stock's bytes over both functions (the build's hook and its two page-opening call sites)."""

    def __init__(self, stack, lock=0, state=0, stock=False):
        super().__init__(stack)
        if stock:
            s = stock_demo_bytes(); self.u.mem_write(TSDOWN, s[pod.fileoff(s, TSDOWN):][:0x4cdb7c - TSDOWN])
            self.u.mem_write(pod.USBPOLL_SITE, s[pod.fileoff(s, pod.USBPOLL_SITE):][:4])   # the idle pass's check_usb_status call
            self.u.mem_write(pod.USBTAKE_SITE, s[pod.fileoff(s, pod.USBTAKE_SITE):][:8])   # the response timer's read of the USB page request
        for a in (0xa0a100, 0xa0b470, 0xa0a0fc, 0xa0a114, 0xa0a1dc, 0xa08d05, 0x98116c, 0xa0a154): self.setword(a, 0)   # tsdown's / tsmove's other gates: open
        self.handlers[0x5d1834] = 'airplayGetFlag'; self.handlers.pop(CHECK_USB, None)   # (check_usb_status runs for real)
        self.setword(LOCKW, lock); self.setword(STATEW, state); self.setword(PRESSW, 0x90); self.pclink = 1   # (a stale press point: only this touch's own store lets the swipe through)
        self.writes = []
        self.write_hooks = [self.u.hook_add(UC_HOOK_MEM_WRITE, lambda u, t, a, s, v, d: self.writes.append((a, v & 0xffffffff)), begin=w, end=w + 3) for w in (LOCKW, STATEW)]

    def _hook(self, u, address, size, _):
        if self.handlers.get(address) == 'airplayGetFlag':
            u.reg_write(UC_MIPS_REG_V0, 0); u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA)); return
        name = self.handlers.get(address)
        if name == 'toolsGetpclinkStatus':   # the host's answer (pc_check)
            self.calls.append((name,)); u.reg_write(UC_MIPS_REG_V0, self.pclink); u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA)); return
        if name == 'toolsSetpclinkStatus':   # pc_check written: the kernel keeps 1 after an enumeration until firmware writes it
            self.pclink = u.reg_read(UC_MIPS_REG_A0)
        if name in ('puts', 'strcpy', 'get_mountdev'):   # the start branch's logging, the mount device (a stub path) and its copy
            if name == 'strcpy': u.mem_write(u.reg_read(UC_MIPS_REG_A0), self.read_cstr(u.reg_read(UC_MIPS_REG_A1)).encode() + b'\0')
            u.reg_write(UC_MIPS_REG_V0, 0); u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA)); return
        if name == 'sprintf':   # the one format check_usb_status uses: "storage_config.sh start %s"
            u.mem_write(u.reg_read(UC_MIPS_REG_A0), self.read_cstr(u.reg_read(UC_MIPS_REG_A1)).replace('%s', self.read_cstr(u.reg_read(UC_MIPS_REG_A2))).encode() + b'\0')
            u.reg_write(UC_MIPS_REG_V0, 0); u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA)); return
        if name in ('awake_screen', 'system', 'toolsSetpclinkStatus', 'config_usbdac_lookback'):   # check_usb_status's unplug calls (the idle poll, run for real); the loopback stop
            a0 = u.reg_read(UC_MIPS_REG_A0); self.calls.append((name, self.read_cstr(a0) if name == 'system' else a0))
            u.reg_write(UC_MIPS_REG_V0, 0); u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA)); return
        super()._hook(u, address, size, _)

    def pev(self, y):
        e = self.alloc(0x30); self.u.mem_write(e, bytes(0x30)); self.setword(e + 0x1c, y); return e

    def down(self, y=20):
        """A touch down on the status bar: on_wm_tsdown_fun. Returns the calls and the writes it made to the two words."""
        self.writes = []
        self.call(TSDOWN, a0=0, a1=self.pev(y), count=2000000)
        return list(self.calls), list(self.writes)

    def move(self, y=60):
        """The move: on_wm_tsmove_fun. True when it called navigator_to("dialog/dropdown_dialog")."""
        self.call(TSMOVE, a0=0, a1=self.pev(y), count=2000000)
        return ('navigator_to', 'dialog/dropdown_dialog') in self.calls

    def _usb_mocks(self):
        self.handlers.update(USB_LIBC); self.handlers[SYSTEM_STUB], self.handlers[SETPCLINK], self.handlers[GETPCLINK] = 'system', 'toolsSetpclinkStatus', 'toolsGetpclinkStatus'; self.u.mem_write(0xa0a1c6, b'\0')   # (0xa0a1c6 0: the poll runs)
        self.calls, self._icount, self.limit = [], 0, 4000000

    def poll(self):
        """The idle pass's USB step, from the call site's own words (0x4cf20c .. 0x4cf218): stock's check_usb_status, or the build's pd_usb_poll then it. Returns the calls."""
        self._usb_mocks()
        self.u.reg_write(UC_MIPS_REG_SP, STACK); self.u.reg_write(UC_MIPS_REG_GP, pod.GP)
        self.u.emu_start(pod.USBPOLL_SITE - 4, pod.USBPOLL_SITE + 8)
        assert self.u.reg_read(UC_MIPS_REG_PC) == pod.USBPOLL_SITE + 8, 'the poll did not return to its call site'
        return list(self.calls)

    def take(self):
        """The response timer's USB page step, from its read of the request (0x4cf55c) to the next check (0x4cf5d4), both paths: stock's read, or the build's stub and pd_usb_take. Returns the calls."""
        self._usb_mocks()
        sp = STACK - 0x4c0   # (the timer's own frame: its saved gp at 0x18)
        self.u.reg_write(UC_MIPS_REG_SP, sp); self.setword(sp + 0x18, pod.GP); self.u.reg_write(UC_MIPS_REG_GP, pod.GP); self.u.reg_write(UC_MIPS_REG_V0, 0xa10000)
        reached = []   # (a code hook at the next check: unicorn's PC register can still read the block's start when an end address stops it)
        h = self.u.hook_add(UC_HOOK_CODE, lambda u, a, sz, d: (reached.append(u.reg_read(UC_MIPS_REG_S0)), u.emu_stop()), begin=pod.USBTAKE_SKIP, end=pod.USBTAKE_SKIP)
        try: self.u.emu_start(pod.USBTAKE_SITE, 0, count=1000000)
        finally: self.u.hook_del(h)
        assert reached == [0xa10000], f'the timer did not reach its next check with s0 the page: {reached}, {self.calls}'
        return list(self.calls)

    def swipe(self):
        c, w = self.down(); self.after_down = (self.word(LOCKW), self.word(STATEW), self.word(PRESSW))   # (the move itself stores state 1 when it opens)
        return self.move(), c, w


def gate_tests(ctx):
    expect = ctx.expect
    H, LOCK, USB, VOL, DLG = 'home_page', 'screensaver_page', 'usbmode_page', 'volume_dialog', 'dropdown_dialog'

    def run(stack, lock=0, state=0, stock=False):
        m = TG(stack, lock, state, stock); opened, calls, writes = m.swipe()
        return (opened,) + m.after_down + (calls, writes)

    # -- the reproducer: stale words (stock refuses for ever, the build clears them and opens, with this touch's press point)
    for tag, stack, lock, state in (('a lock flag with no lock page', [H], 1, 0),
                                    ('a lock flag with only other pages in the stack', [H, USB], 1, 0),
                                    ('dropdown_menu_state 1 with no dialog', [H], 0, 1), ('dropdown_menu_state 2 with no dialog', [H], 0, 2), ('dropdown_menu_state 3 with no dialog', [H], 0, 3),
                                    ('dropdown_menu_state 3 with no dialog under a page', [H, USB], 0, 3),
                                    ('both words stale', [H, USB], 1, 2)):
        o, lk, st, pr, _, _ = run(stack, lock, state, stock=True)
        expect(not o and (lk, st) == (lock, state), f'STOCK, {tag}: no pull-down, the words stay ({o}, {lk}, {st})')
        o, lk, st, pr, _, w = run(stack, lock, state)
        expect(o and (lk, st) == (0, 0) and pr == 20, f'BUILT, {tag}: the words are cleared and the pull-down opens with this touch\'s press point ({o}, {lk}, {st}, {pr})')
        expect(all(v == 0 for _, v in w) and {a for a, _ in w} <= {LOCKW, STATEW}, f'BUILT, {tag}: the hook only stores 0 ({w})')
        m = TG(stack, lock, state); c, _ = m.down()
        expect([n for n, _ in m.stack] == stack and not [x for x in c if x[0] in ('window_close', 'navigator_to', 'switch_to', 'widget_destroy')], f'BUILT, {tag}: the hook opens, closes and restacks nothing')

    # -- the words that are true stay (the stack says so): stock and build agree
    for tag, stack, lock, state in (('the lock page on top', [H, LOCK], 1, 0), ('the lock page with only a dialog above it', [H, LOCK, VOL], 1, 0),
                                    ('the pull-down on top, state 1', [H, DLG], 0, 1), ('the pull-down on top, state 3', [H, DLG], 0, 3), ('the pull-down on top, state 2', [H, USB, DLG], 0, 2),
                                    ('the pull-down above a dialog', [H, USB, DLG, VOL], 0, 1),
                                    ('a lock page under another page', [H, LOCK, USB], 1, 0), ('a dropdown_dialog under a page', [H, DLG, USB], 0, 1),
                                    ('a dropdown_dialog under a page, state 3', [H, DLG, USB], 0, 3), ('both windows under a page', [H, LOCK, DLG, USB], 1, 2),
                                    ('a lock page under a page, the dialog gone', [H, LOCK, USB], 1, 0)):
        for stock in (True, False):
            o, lk, st, _, _, w = run(stack, lock, state, stock)
            expect(not o and (lk, st) == (lock, state) and not w, f'{"STOCK" if stock else "BUILT"}, {tag}: blocked, the words and the stores unchanged ({o}, {lk}, {st}, {w})')

    # -- a window under another page keeps its word, so its gate still holds when the page above closes (its init does not run again): no pull-down over the lock screen, no second pull-down
    for tag, stack, lock, state in (('the lock page', [H, LOCK, USB], 1, 0), ('the pull-down, state 3', [H, DLG, USB], 0, 3), ('the pull-down, state 1', [H, DLG, USB], 0, 1)):
        m = TG(stack, lock, state)
        covered = m.swipe()[0]
        m.stack.pop(); m.sync(); m.calls.clear()   # the page above closes: the window is in front again
        o = m.swipe()[0]
        expect(not covered and not o and (m.word(LOCKW), m.word(STATEW)) == (lock, state), f'BUILT, {tag} covered by a page and then uncovered: blocked both times, the word kept ({covered}, {o}, {m.word(LOCKW)}, {m.word(STATEW)})')
    for tag, stack, lock, state, part in (('the lock page gone under a page, the dialog still there', [H, DLG, USB], 1, 3, (0, 3)), ('the dialog gone, the lock page still there', [H, LOCK, USB], 1, 2, (1, 0))):
        o, lk, st, _, _, w = run(stack, lock, state)
        expect(not o and (lk, st) == part, f'BUILT, {tag}: only the word with no window is cleared ({o}, {lk}, {st})')

    # -- both words 0: the same swipe as stock, and the hook does nothing else
    for stack in ([H], [H, USB], [H, LOCK]):
        os_, *_ = run(stack, stock=True)
        o, lk, st, pr, calls, w = run(stack)
        expect(os_ and o and (lk, st, pr) == (0, 0, 20) and not w, f'both words 0 {stack}: opens as stock, the hook stores nothing ({o}, {w})')
        names = [c[0] for c in calls]
        expect(set(names) <= {'reset_poweroptions_timer'}, f'both words 0 {stack}: no window manager, kill switch or other call from the hook ({names})')
    m = TG([H]); m.down()
    expect(not [c for c in m.calls if c[0] in ('get_top_main_window', 'access')], 'no lookup on a touch with both words 0')

    # -- the kill switch: stock behaviour, read once, only when a word is nonzero
    for kill in (KILL_SD_, '/mnt/data/m1plus-off'):
        m = TG([H], lock=1); m.present.add(kill)
        o = m.swipe()[0]
        expect(not o and m.word(LOCKW) == 1, f'kill switch {kill}: the stale lock flag is stock\'s ({o})')
        m = TG([H], state=2); m.present.add(kill)
        expect(not m.swipe()[0] and m.word(STATEW) == 2, f'kill switch {kill}: the stale state is stock\'s')
    m = TG([H], lock=1); seen = []
    c, _ = m.down(); seen += [x for x in c if x[0] == 'access']
    expect(seen == [('access', KILL_SD_), ('access', '/mnt/data/m1plus-off')] and m.word(LOCKW) == 0, f'the first touch with a stale word reads the kill switch, both files ({seen})')
    m.setword(LOCKW, 1)
    c, _ = m.down()
    expect(not [x for x in c if x[0] == 'access'] and m.word(LOCKW) == 0, 'and never again (the answer is kept)')
    m = TG([H]); m.down(); m.setword(STATEW, 1)
    c, _ = m.down()
    expect(len([x for x in c if x[0] == 'access']) == 2 and m.word(STATEW) == 0, 'a touch with both words 0 does not read it: the first stale word does')

    # -- the third gate, usblink_status 2 (a computer has the card): left at 2 by a USB page that never opened or closed without usbmode_exit (the report: a reconnect during Auto Update's scan, whose
    # modal dialog runs inside the response timer, so the page's pending byte stays 1 until the scan returns)
    def usb(stack, ext=0, pending=0, stock=False, kill=None):
        m = TG(stack, stock=stock); m.setword(USBW, 2); m.setword(EXTW, ext); m.u.mem_write(PENDB, bytes([pending]))
        if kill: m.present.add(kill)
        return m
    pend = lambda m: m.u.mem_read(PENDB, 1)[0]
    stop = ('system', 'storage_config.sh stop')

    def plug(m, pc):
        """A cable in: stock's state-0 branch (storage_config.sh start, then 1; not run here), and for a PC a new enumeration latching pc_check 1."""
        m.setword(EXTW, 1); m.setword(USBW, m.word(USBW) or 1)
        if pc: m.pclink = 1
    for pending, tag in ((0, 'no page pending'), (1, 'the USB page still pending (the scan held the response timer)')):
        m = usb([H], pending=pending, stock=True); c = m.poll(); o = m.swipe()[0]
        expect(not o and m.word(USBW) == 2 and pend(m) == pending and stop not in c, f'STOCK, state 2 with no cable, {tag}, no USB page: the poll leaves it, no pull-down ({o}, {m.word(USBW)}, {pend(m)})')
        m = usb([H], pending=pending); c = m.poll()
        expect(m.word(USBW) == 0 and pend(m) == 0 and stop in c, f'BUILT, the same: the poll drops the page and runs stock\'s own unplug: storage_config.sh stop, state 0 ({m.word(USBW)}, {pend(m)}, {c})')
        o = m.swipe()[0]
        expect(o and m.after_down[2] == 20, f'BUILT, then the pull-down opens ({o})')
    # USB DAC mode (POWER_FLAG 1): only usbmode_exit stops uac2_loopback (config_usbdac_lookback(0)); the unplug's script does not, so the poll stops it for a page that went without its exit
    dacstop = [('config_usbdac_lookback', 0)]
    for tag, mk in (('no page', lambda: usb([H], pending=1)), ('the pending request taken by the timer', lambda: usb([H], pending=1)), ('over the scan dialog', lambda: usb([H, SCAN], pending=1))):
        m = mk(); m.u.mem_write(0xa0a1c8, b'\x01'); c = m.take() if 'timer' in tag else m.poll()
        expect(m.word(USBW) == 0 and [x for x in c if x[0] == 'config_usbdac_lookback'] == dacstop and pod.FUNCTIONS['config_usbdac_lookback'][2] == 0x4e8a38, f'BUILT, DAC mode, state 2 with no cable, {tag}: the loopback stop runs once, then the unplug ({m.word(USBW)}, {c})')
    for tag, flag, stack, ext in (('storage mode', 0, [H], 0), ('the USB page open', 1, [H, USB], 0), ('the cable in', 1, [H], 1), ('state 0', 1, [H], 0)):
        m = usb(stack, ext, 1); m.u.mem_write(0xa0a1c8, bytes([flag]))
        if tag == 'state 0': m.setword(USBW, 0)
        c = m.poll()
        expect(not [x for x in c if x[0] == 'config_usbdac_lookback'], f'BUILT, {tag}: no loopback stop from the poll ({c})')
    m = usb([H], pending=1, kill=KILL_SD_); m.u.mem_write(0xa0a1c8, b'\x01'); c = m.poll()
    expect(not [x for x in c if x[0] == 'config_usbdac_lookback'], f'kill switch, DAC mode: no loopback stop ({c})')
    # over Auto Update's scan dialog: stock's own scan (after a USB page's close, or from Settings) runs with the state 0 or 3, so its swipe is open; the build unplugs a stale 2 there too
    m = TG([H, SCAN], stock=True); o = m.swipe()[0]
    expect(o, f'STOCK, state 0 over the scan dialog: the pull-down opens ({o})')
    m = usb([H, SCAN], pending=1); c = m.poll()
    expect(m.word(USBW) == 0 and pend(m) == 0 and stop in c and m.pclink == 0, f'BUILT, state 2 with no cable over the scan dialog: the page dropped, stock\'s unplug (stop, pc_check 0, state 0) ({m.word(USBW)}, {c})')
    # replugs during the same scan run through stock's own 0 -> 1 -> 2: a PC asks for the page (opened once the scan returns), a charger leaves 1
    plug(m, 1); m.poll()
    expect(m.word(USBW) == 2 and pend(m) == 1, f'BUILT, the PC back during the scan: stock\'s start and host check, state 2 and the page asked for ({m.word(USBW)}, {pend(m)})')
    m.setword(EXTW, 0); c = m.poll()
    expect(m.word(USBW) == 0 and pend(m) == 0 and stop in c and m.pclink == 0, f'BUILT, a second unplug over the scan: unplugged again, pc_check cleared again ({m.word(USBW)}, {c})')
    plug(m, 0); m.poll(); m.stack = [x for x in m.stack if x[0] != SCAN]; m.sync(); m.poll(); c = m.take()   # (a charger: pc_check as firmware left it)
    expect(m.word(USBW) == 1 and pend(m) == 0 and not [x for x in c if x[0] == 'navigator_to'], f'BUILT, a charger after it, the scan closed: state 1, no USB Storage ({m.word(USBW)}, {c})')
    m = usb([H, SCAN], pending=1); m.poll(); plug(m, 1); m.poll(); m.stack = [x for x in m.stack if x[0] != SCAN]; m.sync(); c = m.take()
    expect(('navigator_to', 'usbmode_page') in c, f'BUILT, the PC back during the scan, the scan closed: the response timer opens USB Storage ({c})')
    m = usb([H, SCAN], ext=1, pending=1, stock=True); m.poll(); m.setword(EXTW, 0); m.poll(); m.setword(EXTW, 1); m.stack = [x for x in m.stack if x[0] != SCAN]; m.sync(); m.poll()
    expect(m.word(USBW) == 2 and pend(m) == 1, f'STOCK, the same unplug and replug: the old request is all there is ({m.word(USBW)}, {pend(m)})')
    # a normal unplug of a USB session: usbmode_page's own close (usbmode_exit, then stock's unplug) is left to run, nothing written meanwhile
    for pending in (0, 1):
        m = usb([H, USB], pending=pending); c = m.poll()
        expect(m.word(USBW) == 2 and not [x for x in c if x[0] in ('system', 'toolsSetpclinkStatus')], f'BUILT, state 2 with no cable and the USB page open, pending {pending}: the state and pc_check kept for usbmode_exit ({c})')
    # the timer first after the unplug: the request dropped and the state unplugged at once, so a cable back before the next poll meets stock's 0 -> 1 -> 2
    m = usb([H], pending=1); c = m.take()
    expect(m.word(USBW) == 0 and pend(m) == 0 and stop in c and m.pclink == 0 and not [x for x in c if x[0] == 'navigator_to'], f'BUILT, the timer takes a request with no cable: dropped, stock\'s unplug at once ({m.word(USBW)}, {c})')
    plug(m, 1); m.poll()
    expect(m.word(USBW) == 2 and pend(m) == 1 and ('navigator_to', 'usbmode_page') in m.take(), f'BUILT, then the PC back: the host asked, USB Storage opens ({m.word(USBW)})')
    m = usb([H], pending=1); m.take(); plug(m, 0); m.poll(); c = m.take()   # (a charger)
    expect(m.word(USBW) == 1 and not [x for x in c if x[0] == 'navigator_to'], f'BUILT, or a charger: state 1, no USB Storage ({m.word(USBW)}, {c})')
    # the response timer before the poll: the request is read with the cable already gone
    for stock in (True, False):
        m = usb([H], pending=1, stock=stock); c = m.take()
        expect((('navigator_to', 'usbmode_page') in c) == stock and pend(m) == 0,
               f'{"STOCK" if stock else "BUILT"}, the timer takes the request with no cable: ' + ('USB Storage opens' if stock else 'dropped, nothing opens') + f' ({c})')
    m = usb([H, LOCK], pending=1); c = m.take()
    expect(not [x for x in c if x[0] in ('navigator_to', 'navigator_close', 'window_manager')] and m.names_() == [H, LOCK],
           f'BUILT, the same over the lock page: the top window is not even asked for, so stock does not close the lock page for the page ({c})')
    for stock in (True, False):
        m = usb([H], ext=1, pending=1, stock=stock); c = m.take()
        expect(('navigator_to', 'usbmode_page') in c and pend(m) == 0, f'{"STOCK" if stock else "BUILT"}, the timer takes the request with the cable in: USB Storage opens ({c})')
        m = usb([H], ext=1, stock=stock); c = m.take()
        expect(not [x for x in c if x[0] == 'navigator_to'], f'{"STOCK" if stock else "BUILT"}, nothing pending: nothing opens ({c})')
    m = usb([H], pending=1, kill=KILL_SD_); c = m.take()
    expect(('navigator_to', 'usbmode_page') in c, f'kill switch: the timer is stock\'s ({c})')
    for tag, stack in (('the USB page in the stack', [H, USB]), ('the USB page under the lock page', [H, USB, LOCK])):
        m = usb(stack, pending=1); m.poll(); c = m.take()
        expect(m.word(USBW) == 2 and pend(m) == 0 and not [x for x in c if x[0] in ('navigator_to', 'system')], f'BUILT, state 2 with no cable and {tag}: the timer drops the page request, the state kept for usbmode_exit ({m.word(USBW)}, {pend(m)}, {c})')
    for stock in (True, False):
        m = usb([H], ext=1, stock=stock); c = m.poll()
        expect(m.word(USBW) == 2 and pend(m) == 0 and not [x for x in c if x[0] in ('widget_count_children', 'access')],
               f'{"STOCK" if stock else "BUILT"}, state 2 with the cable in: the poll changes nothing and walks no window stack ({m.word(USBW)}, {c})')
    # the cable still in: a touch asks for the lost page again
    for stock in (True, False):
        m = usb([H], ext=1, stock=stock); o = m.swipe()[0]
        expect(not o and m.word(USBW) == 2 and pend(m) == (0 if stock else 1),
               f'{"STOCK" if stock else "BUILT"}, state 2 with the cable in, no page pending and no USB page: blocked, ' + ('nothing pending' if stock else 'the page pending again (the next response tick opens it)') + f' ({o}, {pend(m)})')
    for tag, stack, pending in (('the page pending (its first 500 ms, or the scan holds the timer)', [H], 1), ('the USB page in the stack (a USB session)', [H, USB], 0),
                                ('the USB page under the lock page', [H, USB, LOCK], 0)):
        for stock in (True, False):
            m = usb(stack, 1, pending, stock); o = m.swipe()[0]
            expect(not o and m.word(USBW) == 2 and pend(m) == pending, f'{"STOCK" if stock else "BUILT"}, state 2, the cable in, {tag}: blocked, all kept ({o}, {m.word(USBW)}, {pend(m)})')
    m = usb([H], 1, 1); c, _ = m.down()
    expect(not [x for x in c if x[0] in ('widget_count_children', 'access')], 'state 2 with the cable in and the page pending: no window stack walk, no kill switch read')
    for kill in (KILL_SD_, '/mnt/data/m1plus-off'):
        m = usb([H], 0, 1, kill=kill); c = m.poll()
        expect(m.word(USBW) == 2 and pend(m) == 1 and stop not in c, f'kill switch {kill}, no cable: the poll is stock\'s ({m.word(USBW)}, {pend(m)})')
        m = usb([H], 1, kill=kill); o = m.swipe()[0]
        expect(not o and pend(m) == 0, f'kill switch {kill}, cable in: the touch is stock\'s ({o}, {pend(m)})')

    # -- the build
    stock, built = stock_demo_bytes(), built_demo_bytes()
    word = lambda b, a: struct.unpack_from('<I', b, pod.fileoff(b, a))[0]
    expect(pod.DATA['POWER_USBSTATE'][0] == USBW and pod.DATA['POWER_EXT'][0] == EXTW and pod.DATA['USB_PAGE_PENDING'][0] == PENDB, 'the USB words the hooks read are the pinned ones')
    expect(word(stock, pod.USBPOLL_SITE) == 0x0411fc9d and word(built, pod.USBPOLL_SITE) == pod.jal(PSYMS['pd_usb_poll'], pod.USBPOLL_SITE) and pod.FUNCTIONS['check_usb_status'][2] == CHECK_USB
           and MANIFEST['hook_usbpoll'] == {'addr': pod.USBPOLL_SITE, 'target': PSYMS['pd_usb_poll']}, 'the idle pass calls pd_usb_poll where stock calls check_usb_status (hook 38)')
    expect((word(stock, pod.USBTAKE_SITE), word(stock, pod.USBTAKE_SITE + 4)) == (0x904388d1, 0x1060001c) and (word(built, pod.USBTAKE_SITE), word(built, pod.USBTAKE_SITE + 4)) == (pod.j(PSYMS['pod_usb_site']), 0)
           and MANIFEST['hook_usbtake'] == {'addr': pod.USBTAKE_SITE, 'target': PSYMS['pod_usb_site']}, 'the response timer reads the USB page request through pod_usb_site (hook 39)')
    expect(TSDOWN == 0x4cd988 and pod.TSDOWN_PROLOGUE == (0x3c1c0054, 0x279cabc8, 0x0399e021) and tuple(word(stock, TSDOWN + 4 * i) for i in range(3)) == pod.TSDOWN_PROLOGUE,
           'stock has the three PIC prologue words the hook pins (on_wm_tsdown_fun)')
    expect((0x54 << 16) + (0xabc8 - 0x10000) + TSDOWN == pod.GP, 'the prologue computes $gp = 0xa08550 from t9 = the entry')
    expect(tuple(word(built, TSDOWN + 4 * i) for i in range(4)) == (pod.j(PSYMS['m1plus_tsdown']), 0, pod.TSDOWN_PROLOGUE[2], 0x27bdffe0),
           'the build has `j m1plus_tsdown; nop` over the first two prologue words; the trampoline resumes at the addiu sp')
    tramp = struct.unpack_from('<4I', open(os.path.join(BUILD, 'patch.bin'), 'rb').read(), PSYMS['stock_tsdown_trampoline'] - pod.BASE)
    expect(tramp == (0x3c1c0000 | pod.GP >> 16, 0x379c0000 | pod.GP & 0xffff, pod.j(TSDOWN + 12), 0), 'the trampoline restores $gp and resumes at the 4th instruction')
    expect(MANIFEST['hook_tsdown'] == {'addr': TSDOWN, 'target': PSYMS['m1plus_tsdown']}, 'the manifest records the hook')
    expect(pod.DATA['LOCK_PAGEFLAG'] == (0xa0a11c, 'lockscreen_pageflag') and pod.DATA['DROPDOWN_STATE'] == (0xa0a14c, 'dropdown_menu_state'), 'the two words are stock\'s dynsym names')
    expect(len(pod.TSDOWN_PINS) >= 20 and all(word(stock, a) == old and word(built, a) == old for a, old, _ in pod.TSDOWN_PINS) and set(pod.TSDOWN_PINS) <= set(pod.PULLDOWN_PINS),
           'the words the reasoning relies on (tsdown\'s press point, tsmove\'s two gates, the writers of the two words) are pinned and stock in the build')
    expect(all(not TSDOWN - 12 < h < TSDOWN + 12 for h in (pod.PULLDOWN_INIT, pod.PLAYMORE_INIT, pod.LOCKSCREEN_INIT, pod.BIGCOVER_INIT, pod.HOME_INIT)), 'a hook of its own')


CLOSE_STOCK, SLIDE_CB, ADD_TIMER, REFRESH_ID_W, SLIDE_ID, REFRESH_ID, EVT_CLOSE = 0x4756fc, 0x47596c, 0x66ce78, 0x980de0, 21, 22, 0x12e
DIRW = 0xa0a154


class CG(TG):
    """TG with the pull-down dialog's close event and its pending slide timer: stock's real close handler (0x4756fc) and slide callback (0x47596c) run from the stock bytes, the payload's handler as the build binds it.
    The timers are ids (widget_add_timer / widget_remove_timer); a removed timer does not fire; the dialog's property "timer_idex" is stock's uint32 value_t."""

    def __init__(self, y, slide=SLIDE_ID, stock=False):
        super().__init__(['home_page'], 0, 1, stock)
        for h in self.write_hooks: self.u.hook_del(h)   # (a write hook on the state store in stock's branch delay slot, 0x475ad4, breaks the branch under unicorn)
        self.mem_geometry = True
        from disasm import Bin   # (tools/ is on the path: the harness imports pod)
        for slot, nm in Bin(DEMO).got.items():   # stock's GOT slots for the calls the callbacks make (libc and the mocked widget calls)
            hit = [a for a, n in self.handlers.items() if n == nm]
            if hit: self.setword(slot, hit[0])
        for nm, off in (('widget_get_prop', 0x57c4), ('widget_set_prop', 0x57b8), ('value_uint32', 0x57b4), ('widget_remove_timer', 0x57ac), ('cg_add_timer', 0x57c0), ('timer_count', 0x57b0), ('value_set_uint32', 0x57bc)):
            self.handlers[self.word(pod.GP - off)] = nm   # stock's GOT slots (the callbacks reach these by $gp, 0xa08550)
        self.removed, self.active, self.nexttimer = [], {REFRESH_ID: 'refresh'}, 23
        self.handlers[ADD_TIMER] = 'cg_add_timer'
        self.dialog = self.alloc(0x120); self.u.mem_write(self.dialog, bytes(0x120)); self.setword(self.dialog + 4, y & 0xffffffff)
        self.timer = self.alloc(0x60); self.u.mem_write(self.timer, bytes(0x60)); self.setword(self.timer + 0x24, self.dialog)
        self.props[(self.dialog, 'timer_idex')] = slide
        if slide != 0xffffffff: self.active[slide] = 'slide'
        self.setword(REFRESH_ID_W, REFRESH_ID); self.setword(STATEW, 1); self.setword(DIRW, 1)
        self.bound_close = [(CLOSE_STOCK, self.dialog)]   # the handlers of EVT_WINDOW_CLOSE in bind order: stock's init binds its own first

    def _hook(self, u, address, size, _):
        name = self.handlers.get(address, '')
        if name not in ('widget_get_prop', 'widget_set_prop', 'value_uint32', 'timer_count', 'widget_remove_timer', 'cg_add_timer'):
            return super()._hook(u, address, size, _)
        a0, a1, a2 = (u.reg_read(r) for r in (UC_MIPS_REG_A0, UC_MIPS_REG_A1, UC_MIPS_REG_A2))
        ret = 0
        if name == 'widget_get_prop': self.setword(a2 + 8, self.props.get((a0, self.read_cstr(a1)), 0xffffffff))
        elif name == 'widget_set_prop': self.props[(a0, self.read_cstr(a1))] = self.word(a2 + 8)
        elif name == 'value_uint32': ret = self.word(a0 + 8)
        elif name == 'timer_count': ret = len(self.active)
        elif name == 'widget_remove_timer':
            self.removed.append((a0, a1)); self.active.pop(a1, None)
        else:
            ret = self.nexttimer; self.nexttimer += 1; self.active[ret] = 'refresh'
        u.reg_write(UC_MIPS_REG_V0, ret & 0xffffffff); u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))

    def build_init(self, fail=False):
        """The payload's init hook over this dialog (stock's init mocked): the EVT_WINDOW_CLOSE handlers it binds join the dialog's."""
        if fail: self.widget_on_fail = frozenset({EVT_CLOSE})
        ret = self.call(PSYMS['m1plus_pulldown_init'], a0=self.dialog, a1=0, count=3000000)
        self.bound_close += [(a2, a3) for n, a0, a1, a2, a3 in (c for c in self.calls if c[0] == 'widget_on' and len(c) == 5) if a0 == self.dialog and a1 == EVT_CLOSE and a1 not in self.widget_on_fail]
        return ret

    def close(self):
        """EVT_WINDOW_CLOSE: every bound handler, in order (the event struct is not read)."""
        for fn, ctx in self.bound_close: self.call(fn, a0=ctx, a1=0, count=2000000)

    def tick(self):
        """The 10 ms slide timer, when it still exists: stock's callback. True when it ran."""
        if SLIDE_ID not in self.active: return False
        self.call(SLIDE_CB, a0=self.timer, count=2000000)
        return True


def close_tests(ctx):
    expect = ctx.expect
    stock, built = stock_demo_bytes(), built_demo_bytes()
    word = lambda b, a: struct.unpack_from('<I', b, pod.fileoff(b, a))[0]

    def run(y, ours, stock_tsdown, slide=SLIDE_ID):
        """close, one late slide tick if the timer is still there, then a touch down at y 20 and a move to y 60 with the dialog gone. (state after the tick, ran, opens, the machine)"""
        m = CG(y, slide, stock_tsdown)
        if ours: m.build_init()
        m.close()
        ran = m.tick() if slide != 0xffffffff else False
        state = m.word(STATEW)
        opened = m.swipe()[0]
        return state, ran, opened, m

    # -- the reproducer: stock's close handler alone (the slide timer outlives the dialog) against the build's handler too
    for y in (-60, -40, 0):
        state, ran, opened, m = run(y, False, True)
        expect(ran and state == 3 and not opened and m.removed == [(m.dialog, REFRESH_ID)], f'STOCK handlers, y {y}: the close removes only the refresh timer, the late tick stores state 3, the swipe is refused ({ran}, {state}, {opened}, {m.removed})')
        state, ran, opened, m = run(y, True, False)
        expect(m.removed == [(m.dialog, REFRESH_ID), (m.dialog, SLIDE_ID)] and m.props[(m.dialog, 'timer_idex')] == 0xffffffff and not ran and state == 0 and opened,
               f'BUILT, y {y}: the slide timer is removed at the close, timer_idex is -1, no tick runs, the state stays 0, the swipe opens ({m.removed}, {ran}, {state}, {opened})')
        state, ran, opened, m = run(y, False, False)
        expect(ran and state == 3 and opened,
               f'hook 30 without our close handler, y {y}: the late tick still fires and the swipe still opens (the two fixes are independent) ({ran}, {state}, {opened})')
    for y in (-340, -120):
        state, ran, opened, m = run(y, False, True)
        expect(ran and state == 0 and opened, f'STOCK handlers, y {y}: a late tick before the last frame leaves state 0 ({ran}, {state}, {opened})')
        state, ran, opened, m = run(y, True, False)
        expect(not ran and state == 0 and opened and m.removed == [(m.dialog, REFRESH_ID), (m.dialog, SLIDE_ID)], f'BUILT, y {y}: the timer is removed, state 0, opens ({ran}, {state}, {opened}, {m.removed})')

    # -- no slide timer pending: ours removes nothing (stock's own refresh removal only); no timer left at all: ours removes nothing either
    state, ran, opened, m = run(-60, True, False, slide=0xffffffff)
    expect(m.removed == [(m.dialog, REFRESH_ID)] and m.props[(m.dialog, 'timer_idex')] == 0xffffffff and state == 0 and opened, f'BUILT, timer_idex -1: only stock\'s refresh timer is removed ({m.removed}, {state}, {opened})')
    m = CG(-60, SLIDE_ID); m.build_init(); m.active.clear(); m.close()
    expect(m.removed == [(m.dialog, REFRESH_ID)], f'BUILT, no timer alive: ours removes no id ({m.removed})')
    expect((m.dialog, SLIDE_ID) not in m.removed and m.props[(m.dialog, 'timer_idex')] == SLIDE_ID, 'BUILT, no timer alive: the property is left alone')

    # -- the bind: one more handler on the dialog's EVT_WINDOW_CLOSE after stock's; a refused bind leaves the rest of the init as stock
    m = CG(-60); m.build_init()
    expect(len(m.bound_close) == 2 and m.bound_close[1][1] == m.dialog and m.bound_close[1][0] != CLOSE_STOCK, f'the build binds one more handler on the close event, context the dialog ({m.bound_close})')
    m = CG(-60); r = m.build_init(fail=True)
    expect(r == 0 and len(m.bound_close) == 1 and ('stock_pulldown_resume', m.dialog, 0) in m.calls, f'a refused bind: stock\'s result and no extra handler ({r}, {m.bound_close})')
    m = CG(-60); m.close()
    expect(m.word(STATEW) == 0, 'stock close handler alone: state 0')

    # -- pins: the words the reasoning relies on are stock in both images
    pins = [p for p in pod.TSDOWN_PINS if 0x475724 <= p[0] <= 0x4765c0 or 0x475acc <= p[0] <= 0x475ad4]
    expect(len(pins) >= 18 and all(word(stock, a) == old and word(built, a) == old for a, old, _ in pins), 'the close handler\'s bind, its one timer removal, the slide callback\'s state 3 store and stock\'s cancel sequence are pinned and stock in the build')
    expect(word(stock, 0x4765a4) == 0x2405012e and word(stock, 0x4765c0) == 0x24c60000 | 0x56fc, 'init binds 0x4756fc to 0x12e')


def labels_tests(ctx):
    """Settings > Appearance > Control Labels (ACT_PDLABELS, /mnt/data/m1plus/pulldown-labels): pd_labels_setting() / pd_labels_toggle() and switch backend."""
    expect, P = ctx.expect, pod_pages
    A = P.APPEARANCE_PAGE
    li = next(i for i, r in enumerate(A.rows) if r.action == P.ACT_PDLABELS)
    expect(P.ACT_PDLABELS == 209 and P.ACT_PDLABELS in P.SWITCH_ACTIONS and P.row_kind(A.rows[li]) == 'switch'
           and A.rows[li].label == 'Control Labels' and A.rows[li - 1].label == 'Control Center'
           and 'pulldown-labels' in P.SETTING_FILES,
           'Control Labels switch (ACT_PDLABELS 209) sits under Control Center on Appearance and is listed in Settings Files')
    src = open(os.path.join(ROOT, 'patch', 'setfiles.c')).read()
    expect('{PDLABELS_FILE, K_CHAR}' in src, 'patch/setfiles.c lists PDLABELS_FILE as K_CHAR')

    # -- direct pd_labels_setting() / pd_labels_toggle() checks
    lbl_get = lambda m: m.call(PSYMS['pd_labels_setting'], count=2000000)
    lbl_tog = lambda m: m.call(PSYMS['pd_labels_toggle'], count=2000000)
    for name, val, want in (('missing', None, 1), ('0 with newline', b'0\n', 0), ('bare 0', b'0', 0), ('1', b'1\n', 1), ('invalid', b'x\n', 1), ('empty', b'', 1)):
        m = Machine()
        if val is not None: m.fs[LABELS_FILE] = val
        expect(lbl_get(m) == want, f'pd_labels_setting ({name}): {want}')
    m = Machine()
    expect(lbl_tog(m) == 0 and m.fs.get(LABELS_FILE) == b'0\n' and LABELS_TMP not in m.fs and ('rename', LABELS_TMP, LABELS_FILE) in m.calls and lbl_get(m) == 0,
           'pd_labels_toggle turns labels off atomically')
    expect(lbl_tog(m) == 1 and m.fs.get(LABELS_FILE) == b'1\n' and LABELS_TMP not in m.fs and lbl_get(m) == 1,
           'pd_labels_toggle again turns labels back on')
    m = Machine(); m.fs[LABELS_FILE] = b'0\n'; m.fail.add(('write', LABELS_TMP))
    expect(lbl_tog(m) == 0xffffffff and m.fs.get(LABELS_FILE) == b'0\n' and LABELS_TMP not in m.fs and lbl_get(m) == 0,
           'pd_labels_toggle: failed write leaves file and setting unchanged')
    m = Machine(); m.fs[LABELS_FILE] = b'0\n'; m.fail.add(('rename', LABELS_FILE))
    expect(lbl_tog(m) == 0xffffffff and m.fs.get(LABELS_FILE) == b'0\n' and lbl_get(m) == 0,
           'pd_labels_toggle: failed rename leaves file and setting unchanged')

    # -- Appearance switch backend: default on, saved off, toggle off/on atomically, failed save keeps state
    sw_get = lambda m: m.call(PSYMS['pod_switch_get'], a0=P.ACT_PDLABELS, count=2000000)
    sw_tog = lambda m: m.call(PSYMS['pod_switch_toggle'], a0=P.ACT_PDLABELS, count=2000000)
    m = Machine()
    expect(sw_get(m) == 1 and LABELS_FILE not in m.fs, 'Control Labels is on by default, writing nothing')
    m = Machine(); m.fs[LABELS_FILE] = b'0\n'
    expect(sw_get(m) == 0, 'Control Labels reads off when file has 0')
    m = Machine()
    expect(sw_tog(m) == 0 and m.fs.get(LABELS_FILE) == b'0\n' and LABELS_TMP not in m.fs and ('rename', LABELS_TMP, LABELS_FILE) in m.calls,
           'toggling Control Labels turns it off atomically')
    expect(sw_tog(m) == 1 and m.fs.get(LABELS_FILE) == b'1\n' and LABELS_TMP not in m.fs,
           'toggling again turns it back on')
    m = Machine(); m.fs[LABELS_FILE] = b'0\n'; m.fail.add(('write', LABELS_TMP))
    expect(sw_tog(m) == 0xffffffff and m.fs.get(LABELS_FILE) == b'0\n' and LABELS_TMP not in m.fs and sw_get(m) == 0, 'failed save leaves file and switch unchanged')


SECTIONS = [hook_tests, labels_tests, files_tests, own_tests, flags_tests, playtile_tests, stockopen_tests, gate_tests, close_tests]
