"""What patch/keyboard.c keeps beside the LVGL keyboard (test/pod/lvsearch.py has that): Settings > General > Keyboards (the files, the last one on, the forgotten layer)
and the lifetime of stock's Pinyin engine (pinyin_hold / pinyin_release). The compiled payload runs under Unicorn over demo's real engine code."""
import importlib.util, os, sys
from harness import *   # noqa: F401,F403  (test/patch.py initialises the harness before loading a module)

HERE = os.path.dirname(os.path.abspath(__file__))


def load_pinyin():
    """test/pod/pinyin.py as a module (its Engine machine runs demo's real engine code on the real dictionary); loaded once, as test/patch.py loads the others."""
    if 'podtest_pinyin' not in sys.modules:
        spec = importlib.util.spec_from_file_location('podtest_pinyin', os.path.join(HERE, 'pinyin.py'))
        mod = importlib.util.module_from_spec(spec)
        sys.modules['podtest_pinyin'] = mod
        spec.loader.exec_module(mod)
    return sys.modules['podtest_pinyin']


PY = load_pinyin()
KBEN = '/mnt/data/m1plus/keyboard-english'
KBFR = '/mnt/data/m1plus/keyboard-french'
KBZH = '/mnt/data/m1plus/keyboard-pinyin'
KBLAST = '/mnt/data/m1plus/keyboard-last'   # the layer the language key last chose ("0" English, "1" Chinese, "2" French)
DICT_DATA = open(PY.DICT, 'rb').read()


class ZhMachine(PY.Engine, ListMachine):
    """demo's real pinyin engine (the stock im_* functions run, only libc is Python)."""


def zh_machine(dictionary=True):
    m = ZhMachine({PY.SYS_PATH: DICT_DATA} if dictionary else {})
    if dictionary: m.present.add(PY.SYS_PATH)
    return m


def setting_tests(ctx):
    expect = ctx.expect
    for data, on in ((None, 1), (b'1\n', 1), (b'', 1), (b'x', 1), (b'0\n', 0), (b'0', 0)):
        m = ListMachine()
        if data is not None: m.fs[KBEN] = data
        expect(m.call(PSYMS['kb_en_setting']) == on, f'the English file {data!r}: {"on" if on else "off"} (only "0" is off)')
    for path, sym in ((KBFR, 'kb_fr_setting'), (KBZH, 'kb_zh_setting')):
        for data, on in ((None, 0), (b'1', 1), (b'1\n', 1), (b'0\n', 0), (b'', 0), (b'x', 0), (b'\n1', 0), (b'1x', 0), (b'11', 0)):
            m = ListMachine()
            if data is not None: m.fs[path] = data
            expect(m.call(PSYMS[sym]) == on, f'{path} {data!r}: {"on" if on else "off"}')

    # The last keyboard on cannot be turned off; any other can
    m = ListMachine()
    tog = lambda n: m.call(PSYMS[f'kb_{n}_toggle'], count=4000000)
    expect(tog('en') == 1 and KBEN not in m.fs, 'English alone: its toggle keeps it on, nothing written')
    m.fs[KBFR] = b'1\n'
    expect(tog('en') == 0 and m.fs[KBEN] == b'0\n', 'with French on English turns off (saved "0")')
    expect(tog('fr') == 1 and m.fs[KBFR] == b'1\n', 'and now French is the last one: it stays on')
    m.fs[KBZH] = b'1\n'
    expect(tog('fr') == 0 and tog('zh') == 1 and m.fs[KBZH] == b'1\n', 'French off with Chinese on; then Chinese is the last')
    expect(tog('en') == 1 and m.fs[KBEN] == b'1\n', 'English on again')

    # Turning a keyboard off forgets it as the saved layer, and only it
    for name, digit, other in (('en', b'0', b'1'), ('zh', b'1', b'2'), ('fr', b'2', b'1')):
        m = ListMachine()
        m.fs.update({KBFR: b'1\n', KBZH: b'1\n', KBLAST: other + b'\n'})
        tog = lambda n: m.call(PSYMS[f'kb_{n}_toggle'], count=4000000)
        expect(tog(name) == 0 and m.fs.get(KBLAST) == other + b'\n', f'turning {name} off leaves another layer\'s memo alone')
        expect(tog(name) == 1 and m.fs.get(KBLAST) == other + b'\n', 'and on again')
        m.fs[KBLAST] = digit + b'\n'
        expect(tog(name) == 0 and KBLAST not in m.fs, f'turning {name} off forgets its saved layer')


def engine_tests(ctx):
    expect = ctx.expect
    ENG = PY.ENGINE_PTR
    hold = lambda m: m.call(PSYMS['pinyin_hold'], count=40000000)
    release = lambda m: m.call(PSYMS['pinyin_release'], count=4000000)

    m = zh_machine()
    expect(hold(m) == 0 and m.engine()[1] == 1, 'pinyin_hold opens and initialises the engine')
    held = m.word(ENG)
    expect(hold(m) == 0 and m.word(ENG) == held, 'a second holder shares it')
    release(m)
    expect(m.word(ENG) == held and m.engine()[1] == 1, 'the first release leaves it open')
    release(m)
    expect(m.engine() == (0, None), 'the last release closes the engine we opened')
    release(m)
    expect(hold(m) == 0 and m.engine()[1] == 1, 'an extra release is ignored: the next hold still opens')
    release(m)
    expect(m.engine() == (0, None), 'and its release closes')

    m = zh_machine(dictionary=False)
    expect(hold(m) == 0xffffffff and m.word(ENG) == 0, 'no dictionary: the hold fails, nothing is opened')
    m = ListMachine(); m.present.add(PY.SYS_PATH); m.py_open_ok = False   # (the scripted open: the real engine cannot be made to fail)
    expect(hold(m) == 0xffffffff and m.word(ENG) == 0, 'an engine that fails to initialise is closed again (no dead object left)')
    m = zh_machine()
    m.run(PY.IM['im_open_decoder'], m.cstr('/usr/dict_pinyin.dat'), m.cstr('/usr/dict/dict_pinyin_user.dat'))   # stock's keyboard was opened once: a dead object sits there
    expect(m.engine()[0] and m.engine()[1] == 0, 'setup: stock\'s failed init left an object that is not initialised')
    expect(hold(m) == 0 and m.engine()[1] == 1, 'ours replaces the dead object')
    release(m)
    expect(m.engine() == (0, None), 'and is closed on release')
    m = zh_machine()
    m.open_engine(); live = m.word(ENG)
    expect(hold(m) == 0 and m.word(ENG) == live, 'an engine somebody else opened and initialised is used as it is')
    release(m)
    expect(m.word(ENG) == live and m.engine()[1] == 1, 'and left open')

    expect('hook_pinyin' not in MANIFEST and all(n in pod.FUNCTIONS for n in ('im_get_spl_start_pos', 'im_get_fixed_len')) and len(pod.PINYIN_PINS) >= 26, 'no new hook; the two extra engine functions are declared and pinned')
    stock_demo = stock_demo_bytes()
    wd = lambda b, a: struct.unpack_from('<I', b, pod.fileoff(b, a))[0]
    expect(all(wd(stock_demo, a) == old and wd(m.data, a) == old for a, old, _ in pod.PINYIN_PINS), 'every pinned word of the engine is stock\'s in the stock demo and unchanged in the build')
    expect({n: pod.FUNCTIONS[n][2] for n in PY.IM} == {'im_open_decoder': 0x5c8e00, 'im_close_decoder': 0x5c8fe4, 'im_search': 0x5c90bc, 'im_reset_search': 0x5c9198, 'im_get_candidate': 0x5c9204,
           'im_choose': 0x5c9270, 'im_get_fixed_len': 0x5c92d4, 'im_get_spl_start_pos': 0x5c923c}, 'the engine functions are at the addresses docs/modules/addresses.md records')


SECTIONS = [setting_tests, engine_tests]   # tools/check.py runs each as its own task
