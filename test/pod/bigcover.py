"""Idle Display settings, Keep Screen On helper, and stock bigcover / timed-open pass-through hooks
(patch/bigcover.c, docs/modules/bigcover.md)."""
import os, struct
from harness import *   # noqa: F401,F403  (test/patch.py initialises the harness before loading a module)

INIT = pod.BIGCOVER_INIT
SITE = pod.IDLE_SITE
WIN = 0x24000000
KILL = '/mnt/mmc/m1plus-off'
IDLE = '/mnt/data/m1plus/nowplaying-idle'
AWAKE = '/mnt/data/m1plus/nowplaying-awake'
COVER_MODE = pod.DATA['COVER_MODE'][0]
NAME = 'bigcover_page'
CFG_ON = ('write_int_config', 1, 'SYSSET', 'COVERMODE')
CFG_OFF = ('write_int_config', 0, 'SYSSET', 'COVERMODE')


class BC(Machine):
    """Machine with the stock bigcover_page_init resume point and configurable navigator_to return."""

    def __init__(self):
        super().__init__()
        self.handlers[INIT + 12] = 'stock_bigcover_resume'
        self.init_ret = 0
        self.nav_ret = 0

    def _hook(self, u, address, size, _):
        name = self.handlers.get(address)
        if name == 'stock_bigcover_resume':
            self.calls.append(('stock_bigcover_resume', u.reg_read(UC_MIPS_REG_A0), u.reg_read(UC_MIPS_REG_A1)))
            u.reg_write(UC_MIPS_REG_V0, self.init_ret & 0xffffffff)
            u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))
            return
        if name == 'navigator_to' and self.nav_ret:
            self.calls.append(('navigator_to', self.read_cstr(u.reg_read(UC_MIPS_REG_A0))))
            u.reg_write(UC_MIPS_REG_V0, self.nav_ret & 0xffffffff)
            u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))
            return
        return super()._hook(u, address, size, _)


def hook_tests(ctx):
    """m1plus_bigcover_init and bc_timed_open: pinned binary hooks and pure stock pass-throughs."""
    expect = ctx.expect
    stock = stock_demo_bytes()
    built = built_demo_bytes()
    word = lambda b, a: struct.unpack_from('<I', b, pod.fileoff(b, a))[0]

    # -- BIGCOVER_INIT hook & trampoline
    expect(INIT == 0x52b624 and pod.BIGCOVER_INIT_PROLOGUE == (0x3c1c004e, 0x279ccf2c, 0x0399e021)
           and tuple(word(stock, INIT + 4 * i) for i in range(3)) == pod.BIGCOVER_INIT_PROLOGUE,
           'stock has the three PIC prologue words the hook pins (bigcover_page_init)')
    expect(0x4e0000 - 0x30d4 + INIT == pod.GP, 'the prologue computes $gp = 0xa08550')
    expect((word(built, INIT), word(built, INIT + 4), word(built, INIT + 8), word(built, INIT + 12))
           == (pod.j(PSYMS['m1plus_bigcover_init']), 0, pod.BIGCOVER_INIT_PROLOGUE[2], 0x10800046),
           'the build has `j m1plus_bigcover_init; nop` over the first two prologue words; trampoline resumes at beqz a0')
    tramp = struct.unpack_from('<4I', open(os.path.join(BUILD, 'patch.bin'), 'rb').read(),
                               PSYMS['stock_bigcover_init_trampoline'] - pod.BASE)
    expect(tramp == (0x3c1c0000 | pod.GP >> 16, 0x379c0000 | pod.GP & 0xffff, pod.j(INIT + 12), 0),
           'the trampoline restores $gp and resumes at the 4th instruction')
    expect(MANIFEST['hook_bigcover'] == {'addr': INIT, 'target': PSYMS['m1plus_bigcover_init']},
           'the manifest records hook_bigcover')
    expect(all(word(stock, a) == old and word(built, a) == old for a, old, _ in pod.BIGCOVER_PINS[1:]),
           'the pinned stock words around bigcover_page_init are untouched')
    expect(stock[pod.fileoff(stock, 0x74e43c):][:14] == b'bigcover_page\0',
           'stock string "bigcover_page" matches')

    # m1plus_bigcover_init: pure stock pass-through (preserves args, $gp, return value; no side effects)
    for win, arg, ret_val, kill in ((WIN, 0x55, 0, False), (WIN, 0, 0x10, False), (0, 0, 0, False), (WIN, 0x22, 0, True)):
        m = BC()
        m.init_ret = ret_val
        if kill:
            m.present.add(KILL)
        gp = []
        m.u.hook_add(UC_HOOK_CODE, lambda u, a, s, _: gp.append(u.reg_read(UC_MIPS_REG_GP)),
                     begin=INIT + 12, end=INIT + 12)
        r = m.call(INIT, a0=win, a1=arg, count=200000)
        expect(r == ret_val and gp == [pod.GP] and m.calls == [('stock_bigcover_resume', win, arg)]
               and not m.timers and not m.bound,
               f'm1plus_bigcover_init({win:#x}, {arg:#x}, kill={kill}) passes straight through with $gp restored ({r}, {m.calls})')

    # -- IDLE_SITE hook & bc_timed_open pure pass-through to navigator_to
    expect(SITE == 0x53ecec and word(stock, SITE) == 0x0320f809
           and word(built, SITE) >> 26 == 3 and (word(built, SITE) & 0x3ffffff) << 2 == PSYMS['bc_timed_open'],
           'the build replaced stock `jalr t9` (navigator_to) at 0x53ecec with `jal bc_timed_open`')
    expect(all(word(stock, a) == old and (a == SITE or word(built, a) == old) for a, old, _ in pod.IDLE_PINS),
           'every pinned word of IDLE_PINS matches stock except the one call site')
    expect(word(built, 0x53ecf0) == 0x2484e43c and stock[pod.fileoff(stock, 0x74e43c):][:14] == b'bigcover_page\0',
           'the delay slot still loads "bigcover_page" into a0')
    expect(MANIFEST['hook_idle'] == {'addr': SITE, 'target': PSYMS['bc_timed_open']},
           'the manifest records hook_idle')
    expect([word(stock, a) for a in (0x4a0af8, 0x4a0b1c, 0x4a0b20)] == [0x8f92ae4c, 0x38840001, 0x0320f809]
           and COVER_MODE == 0xa0a1c5,
           'stock Cover mode byte is at 0xa0a1c5 and saved with write_int_config')

    for data in (None, b'0\n', b'1\n', b'2\n', b'3\n', b'4\n', b'x\n'):
        m = BC()
        if data is not None:
            m.fs[IDLE] = data
        r = m.call(PSYMS['bc_timed_open'], a0=m.cstr(NAME), count=200000)
        expect(r == 0 and m.calls == [('navigator_to', NAME)],
               f'bc_timed_open({NAME!r}) with IDLE={data!r} passes straight through to navigator_to ({r}, {m.calls})')

    for nm, nav_ret, kill in (('playing_page', 0, False), ('', 0, False), (NAME, -1, False), (NAME, 0, True)):
        m = BC()
        m.nav_ret = nav_ret
        if kill:
            m.present.add(KILL)
        r = m.call(PSYMS['bc_timed_open'], a0=m.cstr(nm), count=200000)
        expect(r == (nav_ret & 0xffffffff) and m.calls == [('navigator_to', nm)] and IDLE not in m.fs,
               f'bc_timed_open({nm!r}, nav_ret={nav_ret}, kill={kill}) passes straight through without writing ({r}, {m.calls})')


def idle_setting_tests(ctx):
    """idle_view, idle_choice, idle_set and Settings > Now Playing > Idle Display row/picker."""
    expect, P = ctx.expect, pod_pages
    N, I = P.NPSET_PAGE, P.IDLE_PAGE
    rows_n = PSYMS[f'pod_rows_{P.NPSET_PAGE_INDEX}']
    expect(('Idle Display', P.ACT_IDLE, P.IDLE_PAGE_INDEX) in [(r.label, r.action, r.arg) for r in N.rows]
           and P.ACT_IDLE == 82 and P.ACT_IDLESET == 83
           and P.ACT_IDLE in P.VALUE_ACTIONS and P.ACT_IDLESET in P.CHECK_ACTIONS,
           'Settings > Now Playing has the Idle Display value row, picker rows are check rows')
    idle_i = next(i for i, x in enumerate(N.layout) if getattr(x, 'label', None) == 'Idle Display')
    expect([type(x).__name__ for x in N.layout][idle_i - 1:idle_i + 2] == ['Row', 'Row', 'Note']
           and N.layout[idle_i + 1].text == 'Shown after 10 seconds on Now Playing.'
           and N.layout[0].label == 'Display Mode',
           'Idle Display shares the first card with Display Mode, followed by its note')
    expect([(r.label, r.action, r.arg) for r in I.rows] == [('Off', P.ACT_IDLESET, 0), ('Album Cover', P.ACT_IDLESET, 1),
                                                            ('Cassette', P.ACT_IDLESET, 2), ('Vinyl', P.ACT_IDLESET, 3),
                                                            ('Lyrics', P.ACT_IDLESET, 4), ('VU Meter', P.ACT_IDLESET, 5)]
           and I.title == 'Idle Display' and I.key == 'm1plus_idleview'
           and P.IDLE_VALUES == ('Off', 'Album Cover', 'Cassette', 'Vinyl', 'Lyrics', 'VU Meter')
           and I.layout[-1].text == 'Shown after 10 seconds on Now Playing.'
           and P.PAGES[P.IDLE_PAGE_INDEX] is I,
           'the picker has Off, Album Cover, Cassette, Vinyl, Lyrics, VU Meter with note')
    expect(IDLE.rsplit('/', 1)[1] in P.SETTING_FILES and 'nowplaying-idle' not in ' '.join(P.RETIRED_FILES),
           'nowplaying-idle is a Settings Files row and not retired')
    ids = [v for k, v in vars(P).items() if k.startswith('ACT_')]
    expect(len(set(ids)) == len(ids), 'the action ids are distinct')

    def bytes_on(m, on):
        m.u.mem_write(COVER_MODE, bytes([on]))

    def mk(data=None, on=1, language=None):
        m = Machine()
        if data is not None:
            m.fs[IDLE] = data
        if language:
            m.set_language(language)
        bytes_on(m, on)
        return m

    def checks(m):
        return [m.call(PSYMS['pod_pick_checked'], a0=P.ACT_IDLESET, a1=i, count=2000000) for i in range(6)]

    def choose(m, k):
        m.calls = []
        return m.call(PSYMS['pod_pick_choose'], a0=P.ACT_IDLESET, a1=k, count=3000000)

    def label(m):
        buf = m.alloc(64)
        m.u.mem_write(buf, bytes(64))
        m.call(PSYMS['pod_value_str'], a0=P.ACT_IDLE, a1=P.IDLE_PAGE_INDEX, a2=buf, a3=64, count=2000000)
        return m.read_cstr(buf).encode('latin-1').decode('utf-8')

    # direct idle_view / idle_choice / idle_set bounds checks
    expect([mk(d, on=1).call(PSYMS['idle_view']) for d in (None, b'0\n', b'1\n', b'2\n', b'3\n', b'4\n', b'5\n', b'x')]
           == [0, 0, 1, 2, 3, 4, 0, 0], 'idle_view maps 1..4 to Tape/Vinyl/Lyrics/VU and everything else to Cover (0)')
    expect(mk(b'2\n', on=0).call(PSYMS['idle_choice']) == 0 and mk(b'2\n', on=1).call(PSYMS['idle_choice']) == 3,
           'idle_choice returns 0 when COVER_MODE is 0, else 1 + idle_view()')
    m = mk(b'1\n', on=1)
    expect(m.call(PSYMS['idle_set'], a0=(-1) & 0xffffffff) == 0xffffffff
           and m.call(PSYMS['idle_set'], a0=6) == 0xffffffff and m.fs.get(IDLE) == b'1\n',
           'idle_set rejects out-of-range choices (< 0 or > 5)')

    m = mk()
    m.call(PSYMS['on_row'], a0=rows_n + 12 * 1, count=3000000)   # the Idle Display row (second row, after Display Mode)
    expect(('window_open', 'm1plus_lvgl') in m.calls, 'the Idle Display row opens LVGL')
    m = mk()
    expect(checks(m) == [0, 1, 0, 0, 0, 0] and IDLE not in m.fs and not any(c[0] == 'write_int_config' for c in m.calls),
           'with the byte on and nothing saved the check is on Album Cover; reading writes nothing')
    expect([checks(mk(d)) for d in (b'1\n', b'2\n', b'3\n', b'4\n', b'0\n', b'9', b'', b'1\n\n')]
           == [[0, 0, 1, 0, 0, 0], [0, 0, 0, 1, 0, 0], [0, 0, 0, 0, 1, 0], [0, 0, 0, 0, 0, 1],
               [0, 1, 0, 0, 0, 0], [0, 1, 0, 0, 0, 0], [0, 1, 0, 0, 0, 0], [0, 1, 0, 0, 0, 0]],
           'a saved Cassette, Vinyl, Lyrics or VU Meter has the check; an invalid file is Album Cover')
    expect([checks(mk(d, on=0)) for d in (None, b'1\n', b'2\n', b'3\n', b'4\n')] == [[1, 0, 0, 0, 0, 0]] * 5,
           'with the byte off the check is on Off, whatever the destination')

    # picks: destination first (atomically), stock byte only when it changes
    m = mk(b'1\n', on=1)
    r = choose(m, 3)
    expect(r != 0xffffffff and m.fs.get(IDLE) == b'2\n' and IDLE + '.tmp' not in m.fs
           and ('rename', IDLE + '.tmp', IDLE) in m.calls and ('fsync', '/mnt/data/m1plus') in m.calls
           and not any(c[0] == 'write_int_config' for c in m.calls)
           and checks(m) == [0, 0, 0, 1, 0, 0] and m.u.mem_read(COVER_MODE, 1)[0] == 1,
           'Vinyl while the byte is on: file written atomically, stock save untouched, check follows')
    r = choose(m, 0)
    expect(r != 0xffffffff and CFG_OFF in m.calls and m.u.mem_read(COVER_MODE, 1)[0] == 0
           and m.fs.get(IDLE) == b'2\n' and checks(m) == [1, 0, 0, 0, 0, 0],
           'Off: [SYSSET] COVERMODE = 0 saved via write_int_config, byte off, destination kept')
    r = choose(m, 2)
    expect(r != 0xffffffff and CFG_ON in m.calls and m.u.mem_read(COVER_MODE, 1)[0] == 1
           and m.fs.get(IDLE) == b'1\n' and checks(m) == [0, 0, 1, 0, 0, 0],
           'Cassette while off: destination saved and byte turned on via write_int_config')
    choose(m, 0); choose(m, 0)
    expect(CFG_OFF not in m.calls and m.u.mem_read(COVER_MODE, 1)[0] == 0 and checks(m)[0] == 1,
           'Off twice: second tap saves nothing')
    m = mk(b'1\n', on=0); choose(m, 0)
    expect(not any(c[0] == 'write_int_config' for c in m.calls), 'Off while off saves nothing')
    m = mk(None, on=0); r = choose(m, 1)
    expect(r != 0xffffffff and CFG_ON in m.calls and m.u.mem_read(COVER_MODE, 1)[0] == 1
           and m.fs.get(IDLE) == b'0\n' and checks(m)[1] == 1,
           'Album Cover while off with nothing saved writes "0" and turns byte on')
    m = mk(b'1\n', on=1); r = choose(m, 4)
    expect(r != 0xffffffff and m.fs.get(IDLE) == b'3\n' and IDLE + '.tmp' not in m.fs
           and not any(c[0] == 'write_int_config' for c in m.calls)
           and checks(m) == [0, 0, 0, 0, 1, 0] and m.u.mem_read(COVER_MODE, 1)[0] == 1,
           'Lyrics while byte is on: "3" written atomically, stock save untouched')
    m = mk(b'3\n', on=0); r = choose(m, 4)
    expect(r != 0xffffffff and CFG_ON in m.calls and m.u.mem_read(COVER_MODE, 1)[0] == 1
           and m.fs.get(IDLE) == b'3\n' and checks(m)[4] == 1,
           'Lyrics (already saved) while off: file left, byte turned on')
    m = mk(b'1\n', on=0); r = choose(m, 4)
    expect(r != 0xffffffff and CFG_ON in m.calls and m.u.mem_read(COVER_MODE, 1)[0] == 1
           and m.fs.get(IDLE) == b'3\n' and checks(m) == [0, 0, 0, 0, 1, 0],
           'Lyrics while off: destination saved, byte turned on')
    r = choose(m, 0)
    expect(r != 0xffffffff and CFG_OFF in m.calls and m.u.mem_read(COVER_MODE, 1)[0] == 0
           and m.fs.get(IDLE) == b'3\n' and checks(m)[0] == 1,
           'Off after Lyrics: byte off, "3" kept')
    m = mk(b'1\n', on=1); r = choose(m, 5)
    expect(r != 0xffffffff and m.fs.get(IDLE) == b'4\n' and IDLE + '.tmp' not in m.fs
           and not any(c[0] == 'write_int_config' for c in m.calls)
           and checks(m) == [0, 0, 0, 0, 0, 1] and m.u.mem_read(COVER_MODE, 1)[0] == 1,
           'VU Meter while byte is on: "4" written atomically, stock save untouched')
    m = mk(b'1\n', on=0); r = choose(m, 5)
    expect(r != 0xffffffff and CFG_ON in m.calls and m.u.mem_read(COVER_MODE, 1)[0] == 1
           and m.fs.get(IDLE) == b'4\n' and checks(m) == [0, 0, 0, 0, 0, 1],
           'VU Meter while off: destination saved, byte turned on')
    m = mk(b'4\n', on=0); r = choose(m, 5)
    expect(r != 0xffffffff and CFG_ON in m.calls and m.u.mem_read(COVER_MODE, 1)[0] == 1
           and m.fs.get(IDLE) == b'4\n' and checks(m)[5] == 1,
           'VU Meter (already saved) while off: file left, byte turned on')

    # failures change neither file nor byte nor check (and roll back file on config failure)
    m = mk(b'1\n', on=0); m.config_ret = -1
    expect(choose(m, 5) == 0xffffffff and m.u.mem_read(COVER_MODE, 1)[0] == 0
           and m.fs.get(IDLE) == b'1\n' and checks(m) == [1, 0, 0, 0, 0, 0],
           'VU Meter while off with failed config save: byte off, file restored to "1"')
    m = mk(b'1\n', on=1); m.fail.add(('write', IDLE + '.tmp'))
    expect(choose(m, 5) == 0xffffffff and m.fs.get(IDLE) == b'1\n' and IDLE + '.tmp' not in m.fs
           and checks(m) == [0, 0, 1, 0, 0, 0], 'VU Meter with failed file write: nothing changes')
    m = mk(b'1\n', on=1); m.fail.add(('write', IDLE + '.tmp'))
    expect(choose(m, 3) == 0xffffffff and m.fs.get(IDLE) == b'1\n' and IDLE + '.tmp' not in m.fs
           and m.u.mem_read(COVER_MODE, 1)[0] == 1 and checks(m) == [0, 0, 1, 0, 0, 0]
           and not any(c[0] == 'write_int_config' for c in m.calls),
           'failed file write: file, byte and check unchanged, stock save not called')
    m = mk(b'2\n', on=1); m.fail.add(('rename', IDLE))
    expect(choose(m, 2) == 0xffffffff and m.fs.get(IDLE) == b'2\n'
           and checks(m) == [0, 0, 0, 1, 0, 0] and m.u.mem_read(COVER_MODE, 1)[0] == 1,
           'failed rename changes neither')
    m = mk(b'1\n', on=1); m.config_ret = -1
    expect(choose(m, 0) == 0xffffffff and m.u.mem_read(COVER_MODE, 1)[0] == 1
           and m.fs.get(IDLE) == b'1\n' and checks(m) == [0, 0, 1, 0, 0, 0],
           'Off with failed config save: byte stays on, file and check unchanged')
    m = mk(b'1\n', on=0); m.config_ret = -1
    expect(choose(m, 3) == 0xffffffff and m.u.mem_read(COVER_MODE, 1)[0] == 0
           and m.fs.get(IDLE) == b'1\n' and checks(m) == [1, 0, 0, 0, 0, 0] and IDLE + '.tmp' not in m.fs,
           'Vinyl while off with failed config save: byte off, file rolled back')
    m = mk(None, on=0); m.config_ret = -1
    expect(choose(m, 3) == 0xffffffff and m.u.mem_read(COVER_MODE, 1)[0] == 0
           and IDLE not in m.fs and IDLE + '.tmp' not in m.fs,
           'Vinyl while off with no prior file and failed config save: unlinks newly written file')
    m = mk(b'1\n', on=1); m.fail.add(('write', IDLE + '.tmp'))
    expect(choose(m, 4) == 0xffffffff and m.fs.get(IDLE) == b'1\n' and IDLE + '.tmp' not in m.fs
           and m.u.mem_read(COVER_MODE, 1)[0] == 1 and checks(m) == [0, 0, 1, 0, 0, 0],
           'Lyrics with failed file write: nothing changes')
    m = mk(b'1\n', on=0); m.config_ret = -1
    expect(choose(m, 4) == 0xffffffff and m.u.mem_read(COVER_MODE, 1)[0] == 0
           and m.fs.get(IDLE) == b'1\n' and checks(m) == [1, 0, 0, 0, 0, 0],
           'Lyrics while off with failed config save: byte off, file rolled back')
    m = mk(b'2\n', on=0); m.config_ret = -1
    expect(choose(m, 3) == 0xffffffff and m.u.mem_read(COVER_MODE, 1)[0] == 0 and m.fs.get(IDLE) == b'2\n',
           'pick of already-saved destination while off with failed config save leaves file alone')

    # row value follows COVER_MODE live, translated in all locales
    expect([label(mk(d, on)) for d, on in ((None, 1), (b'1\n', 1), (b'2\n', 1), (b'0\n', 1), (b'7', 1),
                                           (None, 0), (b'1\n', 0), (b'2\n', 0), (b'3\n', 1), (b'3\n', 0), (b'4\n', 1), (b'4\n', 0))]
           == ['Album Cover', 'Cassette', 'Vinyl', 'Album Cover', 'Album Cover',
               'Off', 'Off', 'Off', 'Lyrics', 'Off', 'VU Meter', 'Off'],
           'row reads Off when COVER_MODE is 0, else the saved destination')
    m = mk(b'2\n', on=1)
    first = label(m)
    bytes_on(m, 0)
    expect(first == 'Vinyl' and label(m) == 'Off', 'COVER_MODE switched off live shows Off')
    bytes_on(m, 1)
    expect(label(m) == 'Vinyl', 'COVER_MODE switched back on shows saved destination')
    for loc in pod_i18n.ALL_TABLES:
        for d, on, key in ((None, 1, 'Album Cover'), (b'1\n', 1, 'Cassette'), (b'2\n', 1, 'Vinyl'),
                           (b'3\n', 1, 'Lyrics'), (b'4\n', 1, 'VU Meter'), (None, 0, 'Off')):
            m_ = mk(d, on, loc)
            expect(label(m_) == m_.tr(key).encode('latin-1').decode('utf-8'), f'{loc}: {key} is translated')
    for key in ('Idle Display', 'Album Cover', 'Cassette', 'Vinyl', 'Lyrics', 'VU Meter',
                'Shown after 10 seconds on Now Playing.'):
        expect(all(pod_i18n.TEXT[key].get(loc) for loc in pod_i18n.LOCALES), f'{key!r} has a text in every language')


def awake_tests(ctx):
    """idle_awake_setting, idle_awake_toggle, and idle_keep_awake (Settings > Now Playing > Display Mode > Keep Screen On)."""
    expect = ctx.expect
    N = pod_pages.DISPMODE_PAGE
    expect(('Keep Screen On', pod_pages.ACT_NPAWAKE) in [(r.label, r.action) for r in N.rows]
           and pod_pages.ACT_NPAWAKE in pod_pages.SWITCH_ACTIONS
           and 'nowplaying-awake' in pod_pages.SETTING_FILES,
           'Settings > Now Playing > Display Mode has Keep Screen On switch, saved in nowplaying-awake')
    m = Machine()
    expect(m.call(PSYMS['idle_awake_setting']) == 0, 'missing file: Keep Screen On defaults to off')
    m.fs[AWAKE] = b'x\n'
    expect(m.call(PSYMS['idle_awake_setting']) == 0, 'invalid file: off')
    expect(m.call(PSYMS['idle_awake_toggle']) == 1 and m.fs.get(AWAKE) == b'1\n'
           and m.call(PSYMS['idle_awake_setting']) == 1,
           'first toggle turns it on and writes 1\\n')
    expect(m.call(PSYMS['idle_awake_toggle']) == 0 and m.fs.get(AWAKE) == b'0\n'
           and m.call(PSYMS['idle_awake_setting']) == 0,
           'second toggle turns it off and writes 0\\n')

    def awake_calls(mach):
        return [c for c in mach.calls if c[0] == 'reset_poweroptions_timer']

    m = Machine(); m.screen(True); m.play_status = 2; m.clock = 5000
    m.call(PSYMS['idle_keep_awake'])
    expect(awake_calls(m) == [], 'setting off: screen-off countdown is not reset')
    expect(m.call(PSYMS['idle_awake_toggle']) == 1, 'toggle on clears throttle arm')
    m.call(PSYMS['idle_keep_awake'])
    expect(awake_calls(m) == [('reset_poweroptions_timer', 0, 0, 1)],
           'setting on, lit, playing: resets only the screen countdown')
    m.clock += 1500
    m.call(PSYMS['idle_keep_awake'])
    expect(awake_calls(m) == [], 'within 2 s: throttled, no second reset')
    m.clock += 500
    m.call(PSYMS['idle_keep_awake'])
    expect(awake_calls(m) == [('reset_poweroptions_timer', 0, 0, 1)], 'after 2 s: resets again')
    m.clock += 3000; m.play_status = 3
    m.call(PSYMS['idle_keep_awake'])
    expect(awake_calls(m) == [], 'paused: screen-off countdown is not reset')
    m.clock += 3000; m.play_status = 1
    m.call(PSYMS['idle_keep_awake'])
    expect(awake_calls(m) == [], 'stopped: screen-off countdown is not reset')
    m.clock += 3000; m.play_status = 2; m.screen(False)
    m.call(PSYMS['idle_keep_awake'])
    expect(awake_calls(m) == [], 'dark screen: never resets the screen countdown')


SECTIONS = [hook_tests, idle_setting_tests, awake_tests]
