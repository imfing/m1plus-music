"""Bluetooth settings entry and Audio Codec helper (patch/btpage.c, docs/modules/bluetooth.md) on the real compiled payload under Unicorn, over the control layer (patch/btset.c).

Tests bp_codec / bp_codec_set, Settings > Bluetooth (on_row -> btpage_open -> lvbt_open + stock fallback), and the All System Settings hub row hook 32 (bt_hub_open -> lvbt_open + kill switch / fallback)."""
import importlib.util, os, re, struct, sys
import pod_pages
from harness import *   # noqa: F401,F403  (test/patch.py initialises the harness before loading a module)


def _btset():
    """The control layer's test machine (test/pod/btset.py), loaded once under its own name."""
    if 'btpage_btset' not in sys.modules:
        spec = importlib.util.spec_from_file_location('btpage_btset', os.path.join(ROOT, 'test', 'pod', 'btset.py'))
        mod = importlib.util.module_from_spec(spec)
        sys.modules['btpage_btset'] = mod
        spec.loader.exec_module(mod)
    return sys.modules['btpage_btset']


BT = _btset()
D = BT.D
MAC = BT.mac
PAIRED = [(MAC(1), 'AirPods Pro'), (MAC(2), 'Sony WH-1000XM5')]


def bm(flag=1, paired=(), others=(), linked=(), init=0, conn=0, coding=3, show=0, wifi=0, confirm=True, link=0, search=0, **kw):
    m = BT.BM()
    m.reset(flag=flag, init=init, conn=conn, coding=coding, show=show, wifi=wifi, confirm=confirm, link=link, search=search, **kw)
    m.set_lists(list(paired), list(others))
    m.linked = list(linked)
    return m


def codec_tests(ctx):
    """bp_codec and bp_codec_set over patch/btset.c."""
    expect = ctx.expect
    stock = lambda m, *names: [e for e in m.log if e[0] in names]
    toasts = lambda m: [e[1] for e in m.log if e[0] == 'toast']
    i32 = lambda v: struct.unpack('<i', struct.pack('<I', v))[0]

    for c in range(8):
        m = bm(coding=c)
        expect(m.call(PSYMS['bp_codec'], count=2000000) == c, f'bp_codec reads btcoding {c}')

    m = bm(coding=3)
    m.log = []
    r = i32(m.call(PSYMS['bp_codec_set'], a0=6, count=20000000))
    expect(r == 0 and m.call(PSYMS['bp_codec']) == 6 and m.word(D['BT_CODING']) == 6
           and [e[:4] for e in stock(m, 'write_int_config')] == [('write_int_config', 6, 'SYSSET', 'BTCODING')]
           and [e[1] for e in stock(m, 'switchBtPriority')] == [6]
           and not stock(m, 'bluetoothLink') and m.u.mem_read(D['BT_REFRESH'], 1)[0] == 1,
           f'bp_codec_set(6): switchBtPriority, BTCODING saved, redraw flag set ({m.log})')

    m.log = []
    r = i32(m.call(PSYMS['bp_codec_set'], a0=6, count=20000000))
    expect(r == 0 and not stock(m, 'write_int_config', 'switchBtPriority'), 'setting the active codec writes nothing')

    for c in range(8):
        m = bm(coding=(c + 3) % 8)
        r = i32(m.call(PSYMS['bp_codec_set'], a0=c, count=20000000))
        expect(r == 0 and m.word(D['BT_CODING']) == c and [e[1] for e in stock(m, 'write_int_config')] == [c], f'bp_codec_set({c})')

    # connected: reconnect confirm; Cancel leaves codec unchanged and returns -1, OK reconnects and returns 0
    m = bm(coding=3, link=1, show=3, linked=[(3, MAC(1))], paired=PAIRED, confirm=False)
    m.log = []
    r = i32(m.call(PSYMS['bp_codec_set'], a0=0, count=20000000))
    expect(r == -1 and [e[1] for e in m.log if e[0] == 'confirm'] == ['Reconnect Bluetooth?']
           and m.word(D['BT_CODING']) == 3 and not stock(m, 'write_int_config', 'switchBtPriority', 'bluetoothLink', 'save_stop_player'),
           'connected, confirm cancelled: -1, nothing changes')
    m.confirm_yes = True; m.log = []
    r = i32(m.call(PSYMS['bp_codec_set'], a0=0, count=20000000))
    expect(r == 0 and m.word(D['BT_CODING']) == 0 and [e[1] for e in stock(m, 'bluetoothLink')] == [2]
           and [e[0] for e in stock(m, 'save_stop_player')], f'connected, confirm OK: codec applied and reconnected ({[e[0] for e in m.log]})')

    # init guard comes first
    m = bm(coding=3, init=1); m.log = []
    r = i32(m.call(PSYMS['bp_codec_set'], a0=0, count=20000000))
    expect(r == -1 and toasts(m) == ['Bluetooth Starting'] and m.word(D['BT_CODING']) == 3 and not stock(m, 'write_int_config', 'switchBtPriority'),
           'while init runs: -1, toast, nothing written')

    # connect in progress: ignored, returns -1
    m = bm(coding=3, conn=1); m.log = []
    r = i32(m.call(PSYMS['bp_codec_set'], a0=0, count=20000000))
    expect(r == -1 and not stock(m, 'write_int_config') and m.word(D['BT_CODING']) == 3, 'while connecting: -1, ignored')


def settings_tests(ctx):
    """Settings > Bluetooth (on_row -> btpage_open -> lvbt_open) and All System Settings hub hook 32 (bt_hub_open)."""
    expect, P = ctx.expect, pod_pages
    L = sibling('lvgl')
    rows = P.SETTINGS_PAGE.rows
    bt = [r for r in rows if r.label == 'Bluetooth']
    expect(len(bt) == 1 and bt[0].action == P.ACT_STOCK and bt[0].arg == P.STOCK_BLUETOOTH == 1 and P.STOCK_PAGES[1][0] == 'systemset/bluetooth_page' and P.row_kind(bt[0]) == 'value',
           'Settings > Bluetooth is still the stock row (its value shows On / Off), arg 1')
    src = open(os.path.join(ROOT, 'patch', 'm1plus.c')).read()
    expect(re.search(r'row->arg == 1 /\* STOCK_BLUETOOTH \*/ && pd_open_page\("m1plus_bluetooth_page", btpage_open, 0\)\)\s*return RET_OK;[^\n]*\n[\s\S]{0,400}?m1_open_stock\(\s*POD_STOCK\[row->arg\]\.name,\s*POD_STOCK\[row->arg\]\.window\)', src),
           'the row opens our page first, and the stock page where it will not open')
    expect(not any(k.startswith('ACT_') and ('BTPAGE' in k or k == 'ACT_BT') for k in vars(P)) and P.ACT_BTCODECSET == 184,
           'one action id was added: 184, the picker\'s row')

    class LVBTHub(L.LVN, BT.BM):
        def __init__(self, fail_lvgl=False):
            super().__init__(albums=0)
            self.hist = []
            self.reset(flag=1, coding=3)
            self.set_lists(list(PAIRED), [])
            if fail_lvgl:
                self.windows['m1plus_lvgl'] = 0

        def call(self, *a, **k):
            r = super().call(*a, **k)
            self.hist += self.calls
            return r

    def row_machine(window=True):
        m = LVBTHub(fail_lvgl=not window)
        row = m.alloc(12)
        m.setword(row, m.cstr('pod_row1')); m.setword(row + 4, P.ACT_STOCK); m.setword(row + 8, 1)
        m.call(PSYMS['on_row'], a0=row, count=200000000)
        return m

    m = row_machine()
    expect(('window_open', 'm1plus_lvgl') in m.hist and not [c for c in m.hist if c[0] == 'navigator_to'], 'Settings > Bluetooth opens LVGL Bluetooth, not stock')
    m = row_machine(window=False)
    expect([c for c in m.hist if c[0] == 'navigator_to'] == [('navigator_to', 'systemset/bluetooth_page')], 'LVGL failure falls back to stock navigator_to')

    # the All System Settings hub's row (payload hook 32, tools/pod.py BTHUB_SITE)
    NAME = 'systemset/bluetooth_page'
    stock_demo, built = stock_demo_bytes(), built_demo_bytes()
    w = lambda b, a: struct.unpack_from('<I', b, pod.fileoff(b, a))[0]
    site = pod.BTHUB_SITE
    expect(site == 0x4b1e88 and w(stock_demo, site) == 0x0320f809 and w(built, site) >> 26 == 3 and (w(built, site) & 0x3ffffff) << 2 == PSYMS['bt_hub_open'],
           'the build replaced stock\'s `jalr t9` (navigator_to) at 0x4b1e88 by `jal bt_hub_open`')
    pins = [(a, old) for a, old, what in pod.SETTINGS_PINS if 0x4b1e68 <= a <= 0x4b1e90]
    expect(len(pins) == 8 and all(w(stock_demo, a) == old and (a == site or w(built, a) == old) for a, old in pins) and w(built, site + 4) == 0x2484d280,
           'the thunk\'s prologue, GOT loads, the delay slot (a0 = "systemset/bluetooth_page") and the result are stock\'s')
    expect(MANIFEST['hook_bthub'] == {'addr': site, 'target': PSYMS['bt_hub_open']} and site != pod.WIFIHUB_SITE, 'the manifest records the hook')

    def hub(kill=False, bad=False):
        m = LVBTHub(fail_lvgl=bad)
        if kill: m.present.add('/mnt/mmc/m1plus-off')
        r = m.call(PSYMS['bt_hub_open'], a0=m.cstr(NAME), count=200000000)
        return m, struct.unpack('<i', struct.pack('<I', r))[0]

    m, r = hub()
    expect(r == 0 and ('window_open', 'm1plus_lvgl') in m.hist and not [c for c in m.hist if c[0] == 'navigator_to'], 'the hub row opens LVGL Bluetooth, without stock')
    m, r = hub(kill=True)
    expect(('window_open', 'm1plus_lvgl') not in m.hist and [c for c in m.hist if c[0] == 'navigator_to'] == [('navigator_to', NAME)], 'with the kill switch the stock page opens, nothing of ours')
    m, r = hub(bad=True)
    expect([c for c in m.hist if c[0] == 'navigator_to'] == [('navigator_to', NAME)], 'a page that will not open falls back to stock navigator_to with its argument')


SECTIONS = [codec_tests, settings_tests]
