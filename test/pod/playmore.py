"""Now Playing lookup helpers (pm_goto) and stock More dialog pass-through hook
(patch/playmore.c, docs/modules/playmore.md)."""
import os, struct
from harness import *   # noqa: F401,F403  (test/patch.py initialises the harness before loading a module)

INIT = pod.PLAYMORE_INIT
FLAG = pod.DATA['SONGER_FLAG'][0]
DESTROY = O['EVT_DESTROY']
CLS_ALB = O['CLASS_ALBUMS']
CLS_ART = O['CLASS_ARTISTS']


class PM(Machine):
    """Machine plus the navigator window stack, stock playmore trampoline, and lookup targets."""

    def __init__(self):
        super().__init__()
        self.handlers[INIT + 12] = 'stock_playmore_resume'
        for n in ('sba_rec_track', 'sbs_playing_album', 'sbs_playing_artist',
                  'album_open_src', 'albums_open_src', 'albums_open_artist', 'coverflow_artist'):
            self.handlers[PSYMS[n]] = n
        self.init_ret = 0
        self.navs = []                 # navigator stack: [(name, window_ptr)]
        self.no_window = False         # if True, opening a page pushes no window on top
        self.sbtrack = {}              # server track REC_ID -> track id
        self.src_rec = {'album': None, 'artist': None}
        self.src_ret = 0
        self.am_ret = 0
        self.cf_ret = 0

    def page(self, name):
        w = self.alloc(0x80)
        self.u.mem_write(w, bytes(0x80))
        self.setword(w + 0x10, self.cstr(name))
        self.navs.append((name, w))
        return w

    def stack_names(self):
        return [n for n, _ in self.navs]

    def flag(self):
        return self.u.mem_read(FLAG, 1)[0]

    def set_flag(self, v):
        self.u.mem_write(FLAG, bytes([v]))

    _PM_HOOKS = frozenset((
        'stock_playmore_resume', 'navigator_window_is_exist', 'navigator_close',
        'window_manager_get_top_window', 'navigator_to_with_context',
        'albums_open_artist', 'coverflow_artist', 'sba_rec_track',
        'sbs_playing_album', 'sbs_playing_artist', 'album_open_src', 'albums_open_src',
    ))

    def _hook(self, u, address, size, _):
        name = self.handlers.get(address)
        if name not in self._PM_HOOKS:
            return super()._hook(u, address, size, _)
        a0 = u.reg_read(UC_MIPS_REG_A0)
        a1 = u.reg_read(UC_MIPS_REG_A1)
        a2 = u.reg_read(UC_MIPS_REG_A2)
        if name == 'stock_playmore_resume':
            self.calls.append(('stock_playmore_resume', a0, a1))
            ret = self.init_ret
        elif name == 'navigator_window_is_exist':
            ret = int(self.read_cstr(a0) in [n for n, _ in self.navs])
        elif name == 'navigator_close':
            nm = self.read_cstr(a0)
            self.calls.append(('navigator_close', nm))
            self.navs = [e for e in self.navs if e[0] != nm]
            ret = 0
        elif name == 'window_manager_get_top_window':
            ret = self.navs[-1][1] if self.navs else 0
        elif name == 'navigator_to_with_context':
            if self.read_cstr(a0) == 'albuminfo_page' and not self.no_window:
                self.page('albuminfo_page')
            return super()._hook(u, address, size, _)
        elif name == 'albums_open_artist':
            rows = [self.read_cstr(self.word(r + O['REC_TITLE'])) for r in self.deques.get(a0, [])]
            self.calls.append(('albums_open_artist', tuple(rows), a1, a2))
            ret = self.am_ret
            if ret == 0 and not self.no_window:
                self.page('m1plus_albums')
        elif name == 'coverflow_artist':
            rows = [self.read_cstr(self.word(r + O['REC_TITLE'])) for r in self.deques.get(a0, [])]
            self.calls.append(('coverflow_artist', tuple(rows), a1, a2))
            ret = self.cf_ret
            if ret == 0 and not self.no_window:
                self.page('m1plus_cover')
        elif name == 'sba_rec_track':
            rid = a0 - (1 << 32) if a0 >= 1 << 31 else a0
            ret = self.cstr(self.sbtrack.get(rid, ''))
        elif name in ('sbs_playing_album', 'sbs_playing_artist'):
            r = self.src_rec[name[12:]]
            self.calls.append((name,))
            ret = self.new_deque([r]) if r else 0
        elif name in ('album_open_src', 'albums_open_src'):
            row = a2 if name == 'album_open_src' else a1
            self.calls.append((name, a0, self.read_cstr(self.word(row + O['REC_TITLE']))))
            ret = self.src_ret
            if ret == 0 and not self.no_window:
                self.page('m1plus_album_page' if name == 'album_open_src' else 'm1plus_albums_page')
        u.reg_write(UC_MIPS_REG_V0, ret & 0xffffffff)
        u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))

    def goto(self, artist):
        self.calls = []
        return self.call(PSYMS['pm_goto'], a0=artist, count=4000000)


def hook_tests(ctx):
    """m1plus_playmore_init: hook installation, $gp restoration, and pure pass-through to stock."""
    expect = ctx.expect
    stock = stock_demo_bytes()
    built = built_demo_bytes()
    word = lambda b, a: struct.unpack_from('<I', b, pod.fileoff(b, a))[0]

    w0, w1, w2, w3 = (word(built, INIT + 4 * i) for i in range(4))
    expect(w0 == pod.j(PSYMS['m1plus_playmore_init']) and w1 == 0
           and w2 == pod.PLAYMORE_INIT_PROLOGUE[2] and w3 == 0x10800059 == pod.PLAYMORE_PINS[0][1],
           'dialog_playmore_dialog_init starts with j m1plus_playmore_init; nop; trampoline resumes at beqz a0')
    expect(INIT == 0x47a2d4 and MANIFEST['hook_playmore'] == {'addr': INIT, 'target': PSYMS['m1plus_playmore_init']},
           'the manifest records the playmore hook')
    expect(all(word(stock, a) == old and word(built, a) == old for a, old, _ in pod.PLAYMORE_PINS[1:]),
           'every pinned stock word of dialog_playmore_dialog_init is untouched')
    tramp = struct.unpack_from('<4I', open(os.path.join(BUILD, 'patch.bin'), 'rb').read(),
                               PSYMS['stock_playmore_init_trampoline'] - pod.BASE)
    expect(tramp == (0x3c1c0000 | pod.GP >> 16, 0x379c0000 | pod.GP & 0xffff, pod.j(INIT + 12), 0),
           'stock_playmore_init_trampoline restores $gp and jumps to INIT + 12')

    # pure pass-through: preserves args, restores $gp, returns stock result, no side effects
    for dlg, arg, ret_val in ((0x24001234, 0x77, 0), (0x24001234, 0, 0x10), (0, 0x99, 0)):
        m = PM()
        m.init_ret = ret_val
        gp = []
        m.u.hook_add(UC_HOOK_CODE, lambda u, a, s, _: gp.append(u.reg_read(UC_MIPS_REG_GP)),
                     begin=INIT + 12, end=INIT + 12)
        r = m.call(INIT, a0=dlg, a1=arg, count=200000)
        expect(r == ret_val and gp == [pod.GP] and m.calls == [('stock_playmore_resume', dlg, arg)],
               f'm1plus_playmore_init({dlg:#x}, {arg:#x}) passes straight through with $gp restored ({r}, {m.calls})')


def album_goto_tests(ctx):
    """pm_goto(0): Go to Album for local tracks, SONGER_FLAG management, and fallbacks."""
    expect = ctx.expect

    def lib(m, playing='Kind of Blue', albums=('Other', 'KIND OF BLUE', 'Zed'), flag=0, pos=0, with_np=True):
        rows = [m.record(album=a, rid=i + 1) for i, a in enumerate(albums)] + [m.record(album='Unknown Album', rid=-1)]
        m.class_lists[CLS_ALB] = rows
        if playing is not None:
            m.play([m.record(album=playing)], pos)
        m.set_flag(flag)
        if with_np:
            m.page('playing_page')
        return rows

    def opened(m):
        return [c[2:] for c in m.calls if c[0] == 'navigator_to_with_context' and c[1] == 'albuminfo_page']

    # with playing_page on stack: sets SONGER_FLAG=1 and restores on destroy
    m = PM(); lib(m)
    ret = m.goto(0)
    names = [c[0] for c in m.calls]
    expect(ret == 1 and opened(m) == [(CLS_ALB, 1)] and 'window_close' not in names,
           f'pm_goto(0): opens album row 1 (case-insensitive), closes no dialog ({ret}, {opened(m)})')
    expect(names.count('albumcoverinfo_init') == 1 and names.count('batchadd_albumcover_task') == 1,
           'pm_goto(0): prepares album cover tasks before navigating')
    expect(m.flag() == 1 and m.stack_names() == ['playing_page', 'albuminfo_page'],
           f'pm_goto(0) with playing_page: sets SONGER_FLAG=1, albuminfo_page on top ({m.flag()}, {m.stack_names()})')
    page = m.navs[-1][1]
    expect(m.bound.get((page, DESTROY), (0,))[0] == PSYMS['pm_on_album_gone'],
           'pm_goto(0): watches albuminfo_page EVT_DESTROY')
    m.call(m.bound[(page, DESTROY)][0], a0=page, a1=0, count=200000)
    expect(m.flag() == 0, 'destroying albuminfo_page restores SONGER_FLAG to 0')

    # without playing_page on stack (LVGL Now Playing / Control Center): leaves SONGER_FLAG unchanged
    m = PM(); lib(m, with_np=False, flag=0)
    ret = m.goto(0)
    expect(ret == 1 and opened(m) == [(CLS_ALB, 1)] and m.flag() == 0 and m.stack_names() == ['albuminfo_page'],
           f'pm_goto(0) without playing_page: opens album without setting SONGER_FLAG ({ret}, {m.flag()})')
    page = m.navs[-1][1]
    m.call(m.bound[(page, DESTROY)][0], a0=page, a1=0, count=200000)
    expect(m.flag() == 0, 'destroy leaves SONGER_FLAG at 0')

    # existing albuminfo_page closed before opening new one; late destroy of old page ignored
    m = PM(); lib(m); old = m.page('albuminfo_page')
    ret = m.goto(0)
    expect(ret == 1 and ('navigator_close', 'albuminfo_page') in m.calls
           and m.stack_names() == ['playing_page', 'albuminfo_page'] and m.navs[-1][1] != old,
           'existing albuminfo_page is closed before opening the new one')
    new = m.navs[-1][1]
    m.call(m.bound[(new, DESTROY)][0], a0=old, a1=0, count=200000)
    expect(m.flag() == 1, 'late destroy of replaced albuminfo_page leaves flag intact')
    m.call(m.bound[(new, DESTROY)][0], a0=new, a1=0, count=200000)
    expect(m.flag() == 0, 'destroy of current albuminfo_page clears flag')
    m.set_flag(1)
    m.call(m.bound[(new, DESTROY)][0], a0=new, a1=0, count=200000)
    expect(m.flag() == 1, 'second destroy is a no-op')

    # pre-existing SONGER_FLAG=1 preserved across open and destroy
    m = PM(); lib(m, flag=1); m.goto(0); page = m.navs[-1][1]
    m.call(m.bound[(page, DESTROY)][0], a0=page, a1=0, count=200000)
    expect(m.flag() == 1, 'pre-existing SONGER_FLAG=1 is preserved on destroy')

    # two sequential opens with first destroy arriving late: restores pre-first value
    m = PM(); lib(m); m.goto(0); first = m.navs[-1][1]
    m.goto(0); second = m.navs[-1][1]
    m.call(m.bound[(second, DESTROY)][0], a0=first, a1=0, count=200000)
    expect(m.flag() == 1, 'late destroy of first page does not clear second page\'s flag')
    m.call(m.bound[(second, DESTROY)][0], a0=second, a1=0, count=200000)
    expect(m.flag() == 0, 'destroy of second page restores pre-first flag')

    # fallbacks: returns 0, nothing closed or opened, flag unchanged
    def no_op(m, what):
        before = list(m.navs)
        ret = m.goto(0)
        acted = [c for c in m.calls if c[0] in ('window_close', 'navigator_close', 'navigator_to_with_context', 'albumcoverinfo_init')]
        expect(ret == 0 and not acted and m.flag() == 0 and m.navs == before,
               f'album fallback ({what}): returns 0, no navigation ({ret}, {acted}, {m.flag()})')

    m = PM(); lib(m, playing=None); no_op(m, 'nothing playing')
    m = PM(); lib(m, playing=''); no_op(m, 'empty album')
    m = PM(); lib(m, playing='Not In The Library'); no_op(m, 'album missing from library')
    m = PM(); lib(m, playing='Unknown Album'); no_op(m, 'Unknown Album (rid -1) never matched')
    m = PM(); lib(m, albums=()); no_op(m, 'empty library')
    m = PM(); lib(m, pos=5); no_op(m, 'play position past queue')

    # no top window / refused EVT_DESTROY watch: flag not leaked
    m = PM(); lib(m); m.no_window = True; ret = m.goto(0)
    expect(ret == 1 and m.flag() == 0 and opened(m) == [(CLS_ALB, 1)], 'no new top window: flag not leaked')
    m = PM(); lib(m); m.widget_on_fail = frozenset({DESTROY}); ret = m.goto(0)
    expect(ret == 1 and m.flag() == 0, 'refused EVT_DESTROY bind: flag not leaked')


def artist_goto_tests(ctx):
    """pm_goto(1): Go to Artist for local tracks, Cover Flow fallback, Split Artists, and fallbacks."""
    expect = ctx.expect

    def alib(m, playing='Miles Davis', artists=('Other', 'MILES DAVIS', 'Zed'), flag=0, pos=0, with_np=True):
        rows = [m.record(title=a, rid=i + 1) for i, a in enumerate(artists)] + [m.record(title='Unknown Artist', rid=-1)]
        m.class_lists[CLS_ART] = rows
        if playing is not None:
            m.play([m.record(artist=playing)], pos)
        m.set_flag(flag)
        if with_np:
            m.page('playing_page')
        return rows

    def am_calls(m):
        return [c[1:] for c in m.calls if c[0] == 'albums_open_artist']

    m = PM(); alib(m)
    ret = m.goto(1)
    names = [c[0] for c in m.calls]
    expect(ret == 1 and am_calls(m) == [(('MILES DAVIS',), 0, CLS_ART)]
           and ('loadLocalClassList', CLS_ART) in m.calls
           and 'deque_destroy' in names and 'window_close' not in names
           and m.flag() == 1 and m.stack_names() == ['playing_page', 'm1plus_albums'],
           f'pm_goto(1): opens scoped Albums page for artist, frees carrier deque, sets flag ({ret}, {am_calls(m)})')
    page = m.navs[-1][1]
    expect(m.bound.get((page, DESTROY), (0,))[0] == PSYMS['pm_on_album_gone'], 'watches artist page EVT_DESTROY')
    m.call(m.bound[(page, DESTROY)][0], a0=page, a1=0, count=200000)
    expect(m.flag() == 0, 'destroying artist page clears SONGER_FLAG')

    # without playing_page on stack: SONGER_FLAG stays 0
    m = PM(); alib(m, with_np=False)
    ret = m.goto(1)
    expect(ret == 1 and m.flag() == 0 and m.stack_names() == ['m1plus_albums'],
           f'pm_goto(1) without playing_page: does not set SONGER_FLAG ({ret}, {m.flag()})')

    # closes existing albuminfo_page
    m = PM(); alib(m); m.page('albuminfo_page')
    ret = m.goto(1)
    expect(ret == 1 and ('navigator_close', 'albuminfo_page') in m.calls and 'albuminfo_page' not in m.stack_names(),
           'pm_goto(1) closes existing albuminfo_page')

    # pre-existing SONGER_FLAG=1 preserved
    m = PM(); alib(m, flag=1); m.goto(1); page = m.navs[-1][1]
    m.call(m.bound[(page, DESTROY)][0], a0=page, a1=0, count=200000)
    expect(m.flag() == 1, 'pre-existing SONGER_FLAG=1 preserved after artist page destroy')

    # fallback to coverflow_artist when albums_open_artist returns -1
    m = PM(); alib(m); m.am_ret = -1
    ret = m.goto(1)
    expect(ret == 1 and [c[0] for c in m.calls if c[0] in ('albums_open_artist', 'coverflow_artist')] == ['albums_open_artist', 'coverflow_artist']
           and m.stack_names() == ['playing_page', 'm1plus_cover'] and m.flag() == 1,
           'albums_open_artist == -1 falls back to coverflow_artist with same flag handling')

    # Split Artists enabled: uses first split artist without querying loadLocalClassList
    m = PM(); alib(m, playing='Miles Davis feat. Zed')
    m.fs['/mnt/data/m1plus/library-artist-split'] = b'm17\n'
    ret = m.goto(1)
    expect(ret == 1 and am_calls(m) == [(('Miles Davis',), 0, CLS_ART)] and ('loadLocalClassList', CLS_ART) not in m.calls,
           f'Split Artists on: opens first artist without loadLocalClassList ({ret}, {am_calls(m)})')

    # fallbacks
    def no_op(m, what):
        before = list(m.navs)
        ret = m.goto(1)
        acted = [c for c in m.calls if c[0] in ('window_close', 'navigator_close', 'navigator_to_with_context')]
        expect(ret == 0 and not acted and m.flag() == 0 and m.navs == before,
               f'artist fallback ({what}): returns 0, no navigation ({ret}, {acted}, {m.flag()})')

    m = PM(); alib(m, playing=None); no_op(m, 'nothing playing')
    m = PM(); alib(m, playing=''); no_op(m, 'empty artist')
    m = PM(); alib(m, playing='Nobody'); no_op(m, 'artist missing from library')
    m = PM(); alib(m, playing='Unknown Artist'); no_op(m, 'Unknown Artist never matched')
    m = PM(); alib(m, artists=()); no_op(m, 'empty library')
    m = PM(); alib(m, pos=5); no_op(m, 'play position past queue')
    m = PM(); alib(m, playing='Miles Davis feat. Zed'); no_op(m, 'joined artist with Split Artists off')
    m = PM(); alib(m); m.am_ret = -1; m.cf_ret = -1; no_op(m, 'both albums_open_artist and coverflow_artist fail')
    m = PM(); alib(m); m.am_ret = -2; no_op(m, 'albums_open_artist returns -2 (no fallback)')

    # no window / refused destroy watch: flag not leaked
    m = PM(); alib(m); m.no_window = True; ret = m.goto(1)
    expect(ret == 1 and m.flag() == 0, 'artist: no top window does not leak SONGER_FLAG')
    m = PM(); alib(m); m.widget_on_fail = frozenset({DESTROY}); ret = m.goto(1)
    expect(ret == 1 and m.flag() == 0, 'artist: refused EVT_DESTROY bind does not leak SONGER_FLAG')


def subsonic_goto_tests(ctx):
    """pm_goto(0/1) on a Subsonic track opens the source's album/artist pages, never the card library."""
    expect = ctx.expect
    LIB_ND = PSYMS['lib_nd']

    def nd(m, album='Kind of Blue', artist='Miles Davis', stack=(), with_np=True):
        m.class_lists[CLS_ALB] = [m.record(album='Kind of Blue', rid=1)]
        m.class_lists[CLS_ART] = [m.record(title='Miles Davis', rid=1)]
        m.sbtrack[-77] = 'tr-9'
        m.play([m.record(album='Kind of Blue', artist='Miles Davis', rid=-77)], 0)
        m.src_rec = {
            'album': m.record(title=album, rid=-5) if album else None,
            'artist': m.record(title=artist, rid=-6) if artist else None,
        }
        m.set_flag(0)
        for n in stack:
            m.page(n)
        if with_np:
            m.page('playing_page')

    # album lookup on Subsonic track
    m = PM(); nd(m)
    ret = m.goto(0)
    names = [c[0] for c in m.calls]
    expect(ret == 1 and ('album_open_src', LIB_ND, 'Kind of Blue') in m.calls
           and 'navigator_to_with_context' not in names and 'loadLocalClassList' not in names
           and 'deque_destroy' in names and m.flag() == 1
           and m.stack_names() == ['playing_page', 'm1plus_album_page'],
           f'Subsonic pm_goto(0): opens source album page, skips local library ({ret}, {m.stack_names()})')
    page = m.navs[-1][1]
    expect(m.bound.get((page, DESTROY), (0,))[0] == PSYMS['pm_on_album_gone'], 'watches source album page destroy')
    m.call(m.bound[(page, DESTROY)][0], a0=page, a1=0, count=200000)
    expect(m.flag() == 0, 'source album destroy clears SONGER_FLAG')

    # preserves existing source pages on stack
    m = PM(); nd(m, stack=('m1plus_albums_page', 'm1plus_album_page'))
    m.goto(0)
    expect(m.stack_names() == ['m1plus_albums_page', 'm1plus_album_page', 'playing_page', 'm1plus_album_page'],
           'Subsonic pm_goto(0) preserves underlying source pages')

    # artist lookup on Subsonic track
    m = PM(); nd(m, stack=('m1plus_albums_page',))
    ret = m.goto(1)
    names = [c[0] for c in m.calls]
    expect(ret == 1 and ('albums_open_src', LIB_ND, 'Miles Davis') in m.calls
           and 'albums_open_artist' not in names and 'loadLocalClassList' not in names
           and 'navigator_close' not in names and m.flag() == 1
           and m.stack_names() == ['m1plus_albums_page', 'playing_page', 'm1plus_albums_page'],
           f'Subsonic pm_goto(1): opens source artist albums page ({ret}, {m.stack_names()})')
    page = m.navs[-1][1]
    m.call(m.bound[(page, DESTROY)][0], a0=page, a1=0, count=200000)
    expect(m.flag() == 0, 'source artist destroy clears SONGER_FLAG')

    # missing source record -> toast "Not found", returns 1 (handled), no local fallback
    for artist_flag, key in ((0, 'album'), (1, 'artist')):
        m = PM(); nd(m, **{key: None})
        before = list(m.navs)
        ret = m.goto(artist_flag)
        toasts = [c[1] for c in m.calls if c[0] == 'toast']
        opened = [c for c in m.calls if c[0] in ('album_open_src', 'albums_open_src', 'albums_open_artist')]
        expect(ret == 1 and not opened and toasts == ['Not found'] and m.flag() == 0 and m.navs == before,
               f'Subsonic {key} not in cache: toasts "Not found", no local fallback ({ret}, {toasts})')
        m = PM(); nd(m); m.src_ret = -1
        ret = m.goto(artist_flag)
        expect(ret == 1 and m.flag() == 0, f'Subsonic {key}: failed open restores SONGER_FLAG')


SECTIONS = [hook_tests, album_goto_tests, artist_goto_tests, subsonic_goto_tests]
