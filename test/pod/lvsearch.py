"""LVGL Search & Keyboard (patch/lvsearch.c, patch/lvgl/lvsrch.c, patch/lvkb.c, patch/lvgl/lvkb.c) and LVGL Now Playing
spoken-audio extensions (patch/lvplay.c, patch/lvgl/lvnow.c, patch/lvgl/lvlyr.c)."""
import os, struct
from PIL import Image
from unicorn import mips_const as MC
from harness import *   # noqa: F401,F403

L = sibling('lvgl')
SE = sibling('search')
WIN = L.WIN
BIG = 200000000
PAD_TOP = 450 - 180
XX = os.path.join(WORK, 'rootfs', 'release', 'assets', 'default', 'raw', 'images', 'xx')
SEARCH_RECENT_FILE = '/mnt/data/m1plus/search-history'
KBZH_FILE = '/mnt/data/m1plus/keyboard-pinyin'
KBFR_FILE = '/mnt/data/m1plus/keyboard-french'
BG_FILE = '/mnt/data/m1plus/appearance-background'


def key_pos(ch, page='abc', lang=False, zh=False, fr=False):
    """Window (x, y) centre of a char or fn key from pod_keyboard.layout."""
    import pod_keyboard as PK
    lay = PK.layout(page, lang=lang, zh=zh, fr=fr)
    for lab, x, y, w in lay['keys']:
        if lab == ch: return x + w // 2, PAD_TOP + y + PK.KB_KH // 2
    x, y, w = lay['fn'][ch]
    return x + w // 2, PAD_TOP + y + PK.KB_KH // 2


def read_utf8(m, addr):
    if not addr: return ''
    b = bytes(m.u.mem_read(addr, 256))
    return b[:b.index(0)].decode('utf-8', 'replace') if 0 in b else b.decode('utf-8', 'replace')


class LVSearchMachine(L.LVN):
    def __init__(self, songs=(), artists=(), albums=(), playlists=(), zh=False, light=False, recent=None, fr=False):
        super().__init__()
        self.class_lists[O['CLASS_ARTISTS']] = [artist_rec(self, a, i + 1) for i, a in enumerate(artists)]
        self.class_lists[O['CLASS_ALBUMS']] = [self.record(album=al, artist=ar, path=f'/mnt/mmc/lib/{i}/1.flac', title=al, rid=i + 1)
                                               for i, (al, ar) in enumerate(albums)]
        self.songs = [self.record(album=al, artist=ar, path=f'/mnt/mmc/m/{i}.flac', title=t, name=f'{i}.flac', rid=i + 1)
                      for i, (t, ar, al) in enumerate(songs)]
        self.class_lists[O['CLASS_ALL_SONGS']] = self.songs
        self.playlists = [self.record(album='', artist='', path='', title=n, name='', rid=i + 1) for i, n in enumerate(playlists)]
        for i, r in enumerate(self.playlists): self.setword(r + O['REC_DISC'], 40 + i)
        self.present.update(f'/mnt/mmc/m/{i}.flac' for i in range(len(songs)))
        self.stock_songlist = True
        self.showlist = self.songs
        self.strings['album'] = 'Album'
        self.py_cands = []
        self.py_preds = []
        self.py_sp = 0
        if recent:
            self.fs[SEARCH_RECENT_FILE] = recent.encode()
        if zh:
            self.fs[KBZH_FILE] = b'1\n'
            self.present.add(SE.PY_DICT_PATH)
        if fr:
            self.fs[KBFR_FILE] = b'1\n'
        if light:
            self.fs[BG_FILE] = b'2\n'
        for p in os.listdir(XX):
            if p.startswith(('qk_', 'se_close', 'right_arrow', 'pod_', 'rm_ic_', 'np_', 'rn_')) and p.endswith('.png'):
                with Image.open(os.path.join(XX, p)) as im: self.images.setdefault(p[:-4], (*im.size, im.convert('RGBA').tobytes()))

    def _hook(self, u, address, size, _):
        name = self.handlers.get(address)
        a0, a1, a2, a3 = (u.reg_read(r) for r in (MC.UC_MIPS_REG_A0, MC.UC_MIPS_REG_A1, MC.UC_MIPS_REG_A2, MC.UC_MIPS_REG_A3))
        def ret(v):
            u.reg_write(MC.UC_MIPS_REG_V0, v & 0xffffffff)
            u.reg_write(MC.UC_MIPS_REG_PC, u.reg_read(MC.UC_MIPS_REG_RA))
        if name == 'im_reset_search':
            return ret(0)
        if name == 'im_search':
            return ret(len(self.py_cands))
        if name == 'im_get_spl_start_pos':
            self.setword(a0, self.py_sp); return ret(1)
        if name == 'im_get_candidate':
            if a0 < len(self.py_cands):
                u16 = self.py_cands[a0].encode('utf-16-le') + b'\0\0'
                self.u.mem_write(a1, u16); return ret(a1)
            return ret(0)
        if name == 'im_choose':
            return ret(1)
        if name == 'im_get_fixed_len':
            return ret(1)
        if name == '_ZN10ime_pinyin12MatrixSearch12get_predictsEPKtPA8_tj':
            for i, w in enumerate(self.py_preds):
                u16 = w.encode('utf-16-le') + b'\0\0'
                self.u.mem_write(a2 + i * 16, u16)
            return ret(len(self.py_preds))
        super()._hook(u, address, size, _)

    def kb_text(self):
        return read_utf8(self, self.call(PSYMS['lvkb_text'], count=10000))

    def kb_shown(self): return self.call(PSYMS['lvkb_shown'], count=10000)
    def nrows(self): return self.call(PSYMS['se_eng_nrows'], count=10000)

    def tap_key(self, ch, **kw):
        x, y = key_pos(ch, **kw)
        self.tap_at(x, y); self.tick(2)

    def wait_debounce(self):
        for _ in range(25): self.us += 16000; self.tick(1)


def open_search(scope=0, **kw):
    m = LVSearchMachine(**kw)
    m.calls = []
    if scope:
        assert m.call(PSYMS['search_open_in'], a0=scope, count=BIG) == 0
    else:
        assert m.call(PSYMS['search_open'], count=BIG) == 0
    m.opened = list(m.calls)
    m.settle()
    return m


def keyboard_tests(ctx):
    """LVGL keyboard: auto-cap, typing, backspace, 123/#+=, accents, spacebar trackpad, clear."""
    expect = ctx.expect
    m = open_search()
    expect(('window_open', 'm1plus_lvgl') in m.opened and ('window_open', 'm1plus_search') not in m.opened, f'search_open opens LVGL Search ({m.opened})')
    expect(m.kb_shown() == 1, 'keyboard starts shown')
    # Auto-cap on empty field -> drops to lower after first letter
    m.tap_key('M', page='ABC')
    m.tap_key('i', page='abc')
    m.tap_key('l', page='abc')
    m.tap_key('e', page='abc')
    m.tap_key('s', page='abc')
    expect(m.kb_text() == 'Miles', f'typed Miles ({m.kb_text()!r})')
    # Delete key removes character immediately
    m.tap_key('del', page='abc')
    expect(m.kb_text() == 'Mile', f'del removed s ({m.kb_text()!r})')
    # Long-press accent strip on 'e': hold >= 500 ms -> lift inserts first variant ('é')
    ex, ey = key_pos('e', page='abc')
    m.point('down', ex, ey); m.tick(2)
    for _ in range(36): m.us += 16000; m.tick(1)
    m.point('up', ex, ey); m.tick(2)
    expect(m.kb_text() == 'Mileé', f'long-press accent inserted é ({m.kb_text()!r})')
    # Spacebar trackpad: hold space 500 ms, drag left, lift, type -> inserts inside word
    sx, sy = key_pos('space', page='abc')
    m.point('down', sx, sy); m.tick(2)
    for _ in range(36): m.us += 16000; m.tick(1)
    m.point('move', sx - 40, sy); m.tick(2)
    m.point('up', sx - 40, sy); m.tick(2)
    m.tap_key('x', page='abc')
    expect('x' in m.kb_text() and not m.kb_text().endswith('x'), f'trackpad moved caret inside word ({m.kb_text()!r})')
    # Numbers page (123 -> 5)
    m.tap_key('mode', page='abc')
    m.tap_key('5', page='123')
    expect('5' in m.kb_text(), f'123 page typed 5 ({m.kb_text()!r})')
    # Clear button at right end of search capsule (x = 12 + 250 - 18 = 244, y = 26)
    m.tap_at(244, 26); m.tick(2)
    expect(m.kb_text() == '', f'clear button emptied field ({m.kb_text()!r})')
    # Emptied field turns auto-cap back on
    m.tap_key('A', page='ABC')
    expect(m.kb_text() == 'A', f'auto-cap restored after clear ({m.kb_text()!r})')


def caps_tests(ctx):
    """LVGL keyboard, caps lock: two quick taps on shift."""
    expect = ctx.expect
    def shift_ink(m):
        """The shift key's picture: the frame's pixels inside the key."""
        x, y = key_pos('shift')
        f = m.frame()
        return b''.join(f[((y + dy) * L.W + x - 12) * 4:((y + dy) * L.W + x + 12) * 4] for dy in range(-12, 12))
    def shift(m, wait=0):
        m.us += wait * 1000; m.tap_key('shift')
    def typed(m, text, page, **kw):
        for c in text: m.tap_key(c, page=page, **kw)
        return m.kb_text()
    for light in (False, True):
        m = open_search(light=light)
        typed(m, 'A', 'ABC')
        shift(m, 1000); lit = shift_ink(m)
        shift(m); lock = shift_ink(m)
        expect(all(len(set(struct.unpack(f'<{len(p) // 4}I', p))) > 2 for p in (lit, lock)) and lit != lock, f'light={light}: the lit and the locked key have a glyph each, not the same')
        expect(typed(m, 'BC', 'ABC') == 'ABC', f'two quick taps lock capitals ({m.kb_text()!r})')
        expect(shift_ink(m) == lock, 'letters keep the lock')
        m.tap_key('mode'); m.tap_key('5', page='123'); m.tap_key('mode', page='123')
        m.tap_key('space')
        expect(typed(m, 'D', 'ABC') == 'ABC5 D', f'so do the 123 page and space ({m.kb_text()!r})')
        m.tap_at(244, 26); m.tick(2)
        expect(typed(m, 'EF', 'ABC') == 'EF', f'and the clear button ({m.kb_text()!r})')
        m.tap_key('del'); m.tap_key('del')
        expect(typed(m, 'GH', 'ABC') == 'GH', f'and deleting to an empty field ({m.kb_text()!r})')
        shift(m, 1000)
        expect(typed(m, 'i', 'abc') == 'GHi', f'one tap ends it ({m.kb_text()!r})')
    m = open_search()
    shift(m, 1000); shift(m)
    expect(typed(m, 'AB', 'ABC') == 'AB', f'an empty field, where shift is on already ({m.kb_text()!r})')
    shift(m, 1000); shift(m)
    expect(typed(m, 'C', 'ABC') == 'ABC' and typed(m, 'd', 'abc') == 'ABCd', f'the tap that ends it is not the first of two: one capital ({m.kb_text()!r})')
    shift(m, 1000); shift(m, 600)
    expect(typed(m, 'e', 'abc') == 'ABCde', f'slow taps: on and off ({m.kb_text()!r})')
    shift(m, 1000); typed(m, 'F', 'ABC'); shift(m); typed(m, 'G', 'ABC')
    expect(typed(m, 'h', 'abc') == 'ABCdeFGh', f'a letter between the taps: no lock ({m.kb_text()!r})')
    shift(m, 1000); m.tap_at(200, 26); shift(m)
    expect(typed(m, 'i', 'abc') == 'ABCdeFGhi', f'nor with a tap in the field between them ({m.kb_text()!r})')
    shift(m, 1000); shift(m)
    m.call(PSYMS['lvkb_set_text'], a0=m.cstr('x'), count=BIG)
    expect(typed(m, 'y', 'abc') == 'xy', f'another text ends it ({m.kb_text()!r})')
    m = open_search(fr=True)
    typed(m, 'A', 'ABC', lang=True); shift(m, 1000); shift(m)
    x, y = key_pos('E', page='ABC', lang=True)
    m.point('down', x, y); m.tick(38); m.point('up', x, y); m.tick(2)
    expect(typed(m, 'B', 'ABC', lang=True) == 'AÉB', f'an accented capital keeps it ({m.kb_text()!r})')
    m.tap_key('lang', page='ABC', lang=True)
    expect(typed(m, 'a', 'abc', lang=True, fr=True) == 'AÉBa', f'the language key ends it ({m.kb_text()!r})')
    shift(m, 1000); shift(m)
    expect(typed(m, 'ZA', 'ABC', lang=True, fr=True) == 'AÉBaZA', f'the French layout has it too ({m.kb_text()!r})')


def pinyin_tests(ctx):
    """LVGL keyboard Chinese Pinyin layer: language key -> pinyin compose -> candidate strip -> commit + predictions."""
    expect = ctx.expect
    m = open_search(zh=True)
    py_eng = m.alloc(16); m.u.mem_write(py_eng, b'\x01' + bytes(15))
    m.setword(pod.DATA['PY_ENGINE'][0], py_eng)
    m.py_sp = m.alloc(16); m.u.mem_write(m.py_sp, struct.pack('<HHH', 0, 2, 2))
    m.py_cands = ['你', '拟', '泥']
    m.py_preds = ['好', '们']
    # Tap language key to switch EN -> 中
    m.tap_key('lang', page='abc', lang=True)
    m.tap_key('n', page='abc', lang=True, zh=True)
    m.tap_key('i', page='abc', lang=True, zh=True)
    expect(m.kb_text() == '', 'composing pinyin does not commit to field yet')
    # Tap first candidate in the strip (y = PAD_TOP - 18, x = 50)
    m.tap_at(50, PAD_TOP - 18); m.tick(2)
    expect(m.kb_text() == '你', f'candidate tap committed 你 ({m.kb_text()!r})')
    # Tap first prediction in the strip (predictions start at x = 0)
    m.tap_at(24, PAD_TOP - 18); m.tick(2)
    expect(m.kb_text() == '你好', f'prediction tap committed 好 ({m.kb_text()!r})')

    # A long composition keeps the letters being typed in view.
    shown = []
    put = PSYMS['lvu_put_text']
    hook = m._hook
    def strip(u, address, size, data):
        if address == put and u.reg_read(UC_MIPS_REG_A3) == PAD_TOP - 36:
            shown.append(read_utf8(m, u.reg_read(UC_MIPS_REG_A1)))
        return hook(u, address, size, data)
    m._hook = strip
    m.watch[put] = 'draw'
    for ch in 'zhongguorenminyinyue': m.tap_key(ch, lang=True, zh=True)
    m._hook = hook
    expect(any(s.startswith('…') and s.endswith('yinyue') for s in shown), f'pinyin shows its suffix ({shown[-4:]})')

    # A cancelled rename must leave the parent matcher working, first cold and then cached.
    m = LVSearchMachine(playlists=['周杰伦'])
    SE.install_pinyin(m, SE.PINYIN)
    assert m.call(PSYMS['search_open_in'], a0=SE.CH_PLAYLISTS, count=BIG) == 0
    m.settle()
    def query(q):
        m.call(PSYMS['lvkb_set_text'], a0=m.cstr(q), count=BIG)
        m.call(PSYMS['lvse_act'], a0=160, count=BIG)  # LVK_CHANGE
        m.wait_debounce()
    for _ in range(2):
        query('周杰伦')
        expect(SE.titles(m) == ['周杰伦'], 'exact Hanzi matches before opening the prompt')
        win = m.alloc(0x80)
        m.u.mem_write(win, bytes(0x80))
        m.setword(win + 8, 320); m.setword(win + 12, 450)
        m.windows['m1plus_lvgl'] = win
        m.setword(STACK + 16, 63); m.setword(STACK + 20, 0)
        assert m.call(PSYMS['lvkb_prompt_open'], a0=m.cstr('Rename Playlist'), a1=m.cstr('Name'), count=BIG) == 0
        m.top_main = win
        m.settle()
        m.tap_at(28, 25)
        m.call(PSYMS['lvh_on_destroy'], a0=win, count=BIG)
        m.window = m.top_main = WIN
        m.tick(35)
        query('zjl')
        expect(SE.titles(m) == ['周杰伦'] and ('im_close_decoder',) not in m.py_log, 'initials survive prompt cancellation')
    m.call(PSYMS['lvh_on_destroy'], a0=WIN, count=BIG)
    expect(m.py_log.count(('im_close_decoder',)) == 1, 'closing the parent releases the decoder once')


def search_flow_tests(ctx):
    """LVGL Search: live results, chips, recent searches, drag hides keyboard, song tap opens LVGL Now Playing, long-press sheet, light mode."""
    expect = ctx.expect
    m = open_search(scope=SE.CH_SONGS, songs=[('Ma', 'X', 'Y')])
    m.tap_key('M', page='ABC'); m.wait_debounce()
    m.point('down', 80, 114); m.tick(3); m.point('up', 230, 114); m.tick(6)
    expect(not m.played and not m.call(PSYMS['lvp_on'], count=1000), 'a distant release without a move cannot play a result')
    drag = O['SC_DRAG_PX']
    m.point('down', 80, 114); m.tick(2); m.point('move', 80 + drag, 114); m.tick(2)
    m.point('up', 80, 114); m.tick(5)
    expect(not m.played, 'a horizontal drag back to the same result cancels the tap')
    m.point('down', 80, 114); m.tick(3); m.point('up', 80 + drag - 1, 114); m.tick(6)
    expect(m.played, 'a release just inside the shared horizontal drag threshold plays the result')
    m = open_search(recent='Bill\n')
    for start, end in ((268, 264), (264, 268)):
        m.point('down', start, 149); m.tick(2); m.point('up', end, 149); m.tick(5)
        expect(not m.kb_text() and m.fs[SEARCH_RECENT_FILE] == b'Bill\n', 'crossing the delete boundary neither searches nor deletes')
    for ticks in (14, 35):
        m = open_search(scope=SE.CH_SONGS, songs=[('Ma', 'X', 'Y'), ('Mi', 'X', 'Y')])
        m.tap_key('M', page='ABC')
        m.wait_debounce()
        m.tap_key('i')
        expect(SE.titles(m) == ['Ma', 'Mi'], 'Ma still visible during debounce')
        m.point('down', 150, 114); m.tick(ticks)
        expect(SE.titles(m) == ['Mi'], 'Mi replaces Ma under the finger')
        m.point('up', 150, 114); m.tick(6)
        expect(not m.played and not m.call(PSYMS['lvp_on'], count=1000) and 'Add to Playlist' not in L.menu(m),
               'replacement row cannot inherit a tap or hold')

    class RemoteSearch(SE.SrcHooks, LVSearchMachine):
        pass
    m = SE.src_machine({8: [('Ma', 'Y', 'X')]}, machine=RemoteSearch())
    assert m.call(PSYMS['search_open_src_in'], a0=m.fake_src, a1=SE.CH_SONGS, count=BIG) == 0
    m.settle()
    m.tap_key('M', page='ABC'); m.wait_debounce()
    m.sstate, m.gen = 2, 2
    m.tick(4)
    expect(SE.titles(m) == ['Ma'], 'remote result visible before the next request')
    m.tap_key('i'); m.tick(20)
    m.point('down', 150, 114)
    m.tick(11)
    expect(not m.nrows() and m.sstate == 1, 'remote query pending during press')
    m.results, m.sstate, m.gen = {8: [('Mi', 'Y', 'X')]}, 2, 3
    m.tick(4)
    expect(SE.titles(m) == ['Mi'], 'remote reply replaces the pressed row')
    m.point('up', 150, 114); m.tick(6)
    expect(not m.played and not SE.recs(m) and not m.call(PSYMS['lvp_on'], count=1000), 'remote replacement cancels play')

    class PendingCovers(RemoteSearch):
        cgen = reads = 0
        cover_file = '/mnt/mmc/.m1plus/subsonic/covers/0123abcd-168.jpg'

        def _hook(self, u, address, size, _):
            if address == PSYMS['sba_cover_gen']:
                self.reads += 1
                u.reg_write(MC.UC_MIPS_REG_V0, self.cgen)
                u.reg_write(MC.UC_MIPS_REG_PC, u.reg_read(MC.UC_MIPS_REG_RA))
                return
            if self.handlers.get(address) == 'x_cover':
                rec = u.reg_read(MC.UC_MIPS_REG_A1)
                title = self.read_cstr(self.word(rec + O['REC_TITLE']))
                self.covers.append(title)
                # Ma lands between requests. Mi stays pending. Mu is already cached.
                if title == 'Mi': self.cgen = 1
                self.cover_pending = title == 'Mi' or (title == 'Ma' and not self.cgen)
            super()._hook(u, address, size, _)

    m = SE.src_machine({8: [('Ma', 'Y', 'X'), ('Mi', 'Z', 'X'), ('Mu', 'W', 'X')]}, machine=PendingCovers())
    m.handlers[PSYMS['sba_cover_gen']] = 'x_cover_gen'
    m.present.add(m.cover_file); m.files[m.cover_file] = 4096
    m.images['file://' + m.cover_file] = (L.ART, L.ART, L.art(1))
    m.covers = []
    assert m.call(PSYMS['search_open_src_in'], a0=m.fake_src, a1=SE.CH_SONGS, count=BIG) == 0
    m.settle()
    m.tap_key('M', page='ABC'); m.wait_debounce()
    m.sstate, m.gen = 2, 2
    m.tick(6)
    expect(m.covers == ['Ma', 'Mi', 'Mu'] and m.px(36, 234) == L.colour(1), f'third result has art ({m.covers})')
    ls = sibling('libsrc')
    period = ls.COVER_MS * 1000
    reads = m.reads
    m.screen(False); m.tick(us=period)
    m.screen(True); m.top_main = 0x20001000; m.tick(us=period)
    expect(m.reads == reads, 'dark or background search suspends cover polling')
    m.top_main = WIN; m.tick(us=period); m.tick()
    expect(m.px(36, 234) == L.colour(1), 'a pending cover landing never blanks an unrelated thumbnail')
    m.tick(6)
    expect(m.covers.count('Mu') == 1, 'already decoded artwork is not requested again')
    expect(m.covers.count('Ma') == 2, f'later pending tile cannot swallow the first cover arrival ({m.covers})')
    ls.last_poll(m)
    reads = m.reads
    m.tick(3, us=period)
    expect(m.reads == reads + 1, 'the last retry stops checking the cover generation')
    m.tap_at(244, 26); m.wait_debounce()
    m.tap_key('M', page='ABC'); m.wait_debounce()
    m.sstate, m.gen = 2, 3
    m.tick(6)
    reads = m.reads
    m.tick(2, us=period)
    expect(m.reads == reads + 2, 'new query has a fresh cover poll budget')
    m.tap_at(244, 26); m.wait_debounce()
    reads = m.reads
    m.tick(us=period)
    expect(m.reads == reads, 'clearing a pending search stops its cover checks')

    m = open_search(
        songs=[('So What', 'Miles Davis', 'Kind of Blue'), ('Freddie Freeloader', 'Miles Davis', 'Kind of Blue')],
        artists=['Miles Davis', 'Bill Evans'],
        albums=[('Kind of Blue', 'Miles Davis')],
        playlists=['Jazz Classics'],
        recent='Bill\n',
    )
    # Recent search shown initially; tap it to search immediately
    m.tap_at(120, 84 + 40 + 25); m.tick(4)
    expect(m.kb_text() == 'Bill' and m.nrows() == 1, f'tapping recent search filled and matched Bill ({m.kb_text()!r}, {m.nrows()})')
    # Clear and type "miles"
    m.tap_at(244, 26); m.tick(2)
    for ch, pg in (('M', 'ABC'), ('i', 'abc'), ('l', 'abc'), ('e', 'abc'), ('s', 'abc')): m.tap_key(ch, page=pg)
    m.wait_debounce()
    expect(m.nrows() == 4, f'Top Results matched artist + album + 2 songs ({m.nrows()})')
    # Tap Search action key -> saves recent and hides keyboard
    m.tap_key('go', page='abc')
    m.settle()
    expect(m.kb_shown() == 0, 'Search action key hides keyboard')
    # Tap field -> brings keyboard back; drag list -> hides keyboard again
    m.tap_at(100, 26); m.settle()
    expect(m.kb_shown() == 1, 'tapping field brings keyboard back')
    m.point('down', 160, 180); m.tick(2)
    for y in (165, 145, 125): m.point('move', 160, y); m.tick(2)
    m.point('up', 160, 125); m.settle()
    expect(m.kb_shown() == 0, 'dragging list hides keyboard')
    # Switch to Songs chip -> 2 songs
    m.call(PSYMS['se_eng_chip'], a0=3, count=BIG); m.call(PSYMS['lvsr_changed'], a0=1, count=BIG); m.tick(2)
    expect(m.nrows() == 2, f'Songs chip has 2 songs ({m.nrows()})')
    # Long-press first song row opens LVGL sheet
    m.point('down', 150, 84 + 30); m.tick(2)
    for _ in range(34): m.us += 16000; m.tick(1)
    m.point('up', 150, 84 + 30); m.tick(4)
    expect('Add to Playlist' in L.menu(m), f'long-press on song opens LVGL sheet ({L.menu(m)})')
    m.tap_at(160, 100); m.settle()   # close sheet
    # Tap first song row -> opens LVGL Now Playing right over Search
    m.tap_at(150, 84 + 30); m.settle()
    expect(m.call(PSYMS['lvp_on'], count=1000) == 1, 'tapping a song opens LVGL Now Playing over Search')
    # Light mode opens and draws cleanly: Shift-on arrow stays dark on white key, clear disc is light grey with white X
    ml = open_search(songs=[('So What', 'Miles Davis', 'Kind of Blue')], light=True)
    expect(ml.kb_shown() == 1 and any(ml.px(x, y) & 0xffffff for x in range(0, 320, 13) for y in range(280, 440, 13)), 'light mode keyboard renders')
    shx, shy = key_pos('shift', page='ABC')
    sh_dark = [ml.px(x, y) & 255 for x in range(shx - 6, shx + 7) for y in range(shy - 6, shy + 7) if (ml.px(x, y) & 255) < 80]
    expect(len(sh_dark) >= 20, f'Light keyboard Shift-on arrow is dark on the white key ({len(sh_dark)} dark px)')
    ml.tap_key('A', page='ABC')
    clr_c = ml.px(244, 25) & 0xffffff
    clr_ring = [ml.px(244 + dx, 25) & 255 for dx in (-6, 6)]
    expect(clr_c == 0xffffff and all(150 <= v <= 190 for v in clr_ring),
           f'Light search clear button has white X on light grey disc (center={clr_c:#x}, ring={clr_ring})')
    # Unified search with pre-selected scope: shows all filter chips with scope pre-selected
    ms = open_search(scope=2, albums=[('Kind of Blue', 'Miles Davis')])
    expect(ms.call(PSYMS['se_eng_lo'], count=1000) == 0 and ms.call(PSYMS['se_eng_hi'], count=1000) == 5
           and ms.call(PSYMS['se_eng_chip_now'], count=1000) == 2,
           'scoped search opens unified chip rail with Albums pre-selected')
    expect((ms.px(40, 65) & 0xffffff) != 0 and (ms.px(220, 65) & 0xffffff) != 0,
           f'unified search renders full filter chip rail (left={ms.px(40, 65):#x}, right={ms.px(220, 65):#x})')
    # Close button (X at top right) calls navigator_back and destroys cleanly without crashing on NULL page->log
    calls = ms.tap_at(293, 26)
    expect('navigator_back' in [c[0] for c in calls], f'tapping X closes Search ({calls})')
    ms.present.add('/mnt/mmc/m1plus-log')
    ms.destroy()
    expect('== LVGL Search,' in ms.fs.get(L.LOG, b'').decode(), 'Search closes and logs cleanly with NULL page->log')
    expect(not ms.bitmaps, f'Search close frees bitmaps ({ms.bitmaps})')

    # Stationary burst cover decode + round mask cache (m1_corner_tab): interleaved artist (r=22) and album/song (r=5)
    # decode multiple visible tiles in a single stationary tick and compute m1_corner_fill at most once per radius.
    mb = open_search(
        artists=['BurstOne', 'BurstTwo'],
        albums=[('BurstAlb1', 'BurstOne'), ('BurstAlb2', 'BurstTwo')],
        songs=[('BurstSong1', 'BurstOne', 'BurstAlb1'), ('BurstSong2', 'BurstTwo', 'BurstAlb2')],
    )
    for nm in ('BurstOne', 'BurstTwo'):
        ak = mb.call(PSYMS['ap_key'], a0=mb.cstr(nm), count=10000)
        ap = f'/mnt/mmc/.m1plus/artists/a{ak:08x}-44.jpg'
        mb.present.add(ap); mb.files[ap] = 1024; mb.fs[ap] = b'\xff\xd8' * 64
        mb.images['file://' + ap] = (44, 44, L.art(1))
    for i, rec in enumerate(list(mb.class_lists[O['CLASS_ALBUMS']]) + list(mb.songs)):
        k = mb.call(PSYMS['cc_album_key'], a0=rec, count=100000)
        cp = art_file(k)
        mb.present.add(cp); mb.files[cp] = 1024; mb.images['file://' + cp] = (44, 44, L.art(i + 2))
    fills = []
    orig_b = mb._hook
    cf_addr = PSYMS['m1_corner_fill']
    def cf_hook(u, address, size, data):
        if address == cf_addr: fills.append(u.reg_read(MC.UC_MIPS_REG_A1))
        return orig_b(u, address, size, data)
    mb._hook = cf_hook
    mb.watch[cf_addr] = 'cf'
    mb.call(PSYMS['lvkb_set_text'], a0=mb.cstr('Burst'), count=BIG)
    mb.call(PSYMS['lvse_act'], a0=160, a1=0, count=BIG)
    mb.wait_debounce()
    mb.tap_key('go', page='abc'); mb.settle()
    # Reset slots via lvse_sync_model and run one stationary lvse_work() tick to verify burst decoding + zero extra m1_corner_fill
    mb.call(PSYMS['lvse_sync_model'], a0=0, count=BIG)
    fills.clear(); mb.calls = []
    mb.call(PSYMS['lvse_work'], count=BIG)
    burst_loads = [c for c in mb.calls if c[0] == 'widget_load_image']
    expect(len(burst_loads) >= 4, f'stationary Search bursts multiple visible covers in one tick ({len(burst_loads)})')
    expect(not fills, f'm1_corner_tab caches interleaved r=22 and r=5 masks with zero recomputes ({fills})')
    mb._hook = orig_b
    mb.destroy()


def spoken_np_tests(ctx):
    """LVGL Now Playing for podcasts: bookmark, speed button, skip -15/+30, show notes on side 1, spoken sheet."""
    expect = ctx.expect
    m = L.LVN()
    m.open(); m.settle(); m.tick(60)
    ep_path = '/mnt/mmc/Podcasts/bravo/ep1.mp3'
    m.fs['/mnt/mmc/Podcasts/bravo/.episodes'] = b'g=g1\tp=1700000000\td=600\tf=ep1.mp3\tt=Ep One\ts=Short desc\n'
    m.fs['/mnt/mmc/Podcasts/bravo/.notes'] = b'M1PLUS-NOTES 1\ng=g1\tDetailed episode notes paragraph one.\\nParagraph two.\n'
    rec = m.record(album='Bravo', artist='Host', path=ep_path, title='Ep One')
    m.songs = [rec]; m.play([rec], 0); m.reports(0, at=(100, 600))
    m.tap_at(290, 25); m.settle(); m.tick(5)
    expect(m.up() == 1, 'podcast opens LVGL Now Playing')
    # More sheet shows podcast rows (with live Speed and A-B Repeat)
    m.tap_at(276, 328); m.tick(5)
    expect(L.menu(m) == ['Go to Podcasts', 'Playback Speed', 'player_abrepeat', 'powerm_sleep'], f'podcast "..." sheet ({L.menu(m)})')
    L.pick(m, 'Playback Speed'); m.settle()
    expect(L.menu(m) == ['Go to Podcasts', 'Playback Speed', 'player_abrepeat', 'powerm_sleep'],
           'podcast Playback Speed cycles in place and stays on the sheet')
    m.tap_at(160, 100); m.settle()
    # Skip forward (+30s) and skip back (-15s)
    m.did.clear()
    m.tap_at(226, 420); m.tick(5)
    expect(('seek_time', 130) in m.did, f'skip forward seeks +30s ({m.did})')
    m.did.clear()
    m.tap_at(94, 420); m.tick(5)
    expect(any(c[0] == 'seek_time' for c in m.did), f'skip back seeks ({m.did})')
    # Swipe left to side 1 (Show Notes)
    m.point('down', 280, 200); m.tick(2)
    for x in (200, 120, 40): m.point('move', x, 200); m.tick(2)
    m.point('up', 40, 200); m.settle()
    expect(m.up() == 1 and any(m.px(x, y) & 0xffffff for x in range(30, 280, 11) for y in range(110, 320, 11)), 'show notes drawn on side 1')
    expect(b'10m' in bytes(m.u.mem_read(PSYMS['lvp'], 1200)) and b'10m' in bytes(m.u.mem_read(PSYMS['now'], 2400)),
           'podcast Now Playing populates episode date & duration in header')


def open_cc_and_dismiss(m, on_under=None):
    """Open LVGL Control Center overlay over the current page, optionally run on_under(), then dismiss and wake."""
    cc_win = m.alloc(0x80)
    m.u.mem_write(cc_win, bytes(0x80))
    m.setword(cc_win + 8, 320)
    m.setword(cc_win + 12, 450)
    m.windows['m1plus_lvgl'] = cc_win
    r = m.call(PSYMS['pd_open_dialog'], a0=m.cstr('dialog/dropdown_dialog'), count=BIG)
    m.top_main = cc_win
    m.settle()
    cc_up = m.call(PSYMS['lvcc_is_open'], count=100000)
    if on_under:
        on_under()
    m.call(PSYMS['lvh_on_destroy'], a0=cc_win, a1=0, count=20000000)
    m.window = m.top_main = WIN
    m.tick(3)
    m.settle()
    return r, cc_up


def regression_tests(ctx):
    """Search UAF on Playlist/Album Play Next, parkability with Now Playing open, and scroll offset across park/wake."""
    expect = ctx.expect
    m = open_search()
    for end in (180, 65):
        m.point('down', 155, 65); m.tick(3)
        for y in range(78, 181, 13):
            m.point('move', 155, y); m.tick()
        m.point('up', 155, end); m.tick(5)
        expect(m.call(PSYMS['se_eng_chip_now']) == 0, 'dragging off a chip cancels it even on return')
    m.tap_at(155, 65); m.tick(5)
    expect(m.call(PSYMS['se_eng_chip_now']) == 1, 'a tap still selects the Artists chip')
    m.destroy()
    # 1. UAF guard + recovery when *PDEQ_SHOWLIST is replaced during Playlist Play Next
    m = open_search(
        songs=[('Jazz Blues', 'Miles', 'Jazz Album'), ('Jazz Waltz', 'Miles', 'Jazz Album')],
        albums=[('Jazz Album', 'Miles')],
        playlists=['Jazz List'],
    )
    m.playlist_songs[40] = [m.songs[0]]
    m.play([m.songs[0]], 0)
    m.call(PSYMS['lvkb_set_text'], a0=m.cstr('Jazz'), count=BIG)
    m.call(PSYMS['lvse_act'], a0=160, a1=0, count=BIG)   # LVK_CHANGE
    m.wait_debounce()
    expect(m.nrows() == 4, f'matched album + playlist + 2 songs ({m.nrows()})')
    # Directly simulate freed *PDEQ_SHOWLIST: se_eng_list/row/cover must refuse to dereference old deque
    old_dq = m.word(pod.DATA['PDEQ_SHOWLIST'][0])
    m.setword(pod.DATA['PDEQ_SHOWLIST'][0], m.new_deque([]))
    del m.deques[old_dq]
    expect(m.call(PSYMS['se_eng_list'], a0=2, count=10000) == 0, 'se_eng_list(SE_SONG) returns NULL when stale')
    expect(m.call(PSYMS['se_eng_row'], a0=2, a1=0, a2=0, a3=0, count=10000) == 0, 'se_eng_row returns NULL for stale song row')
    url_buf = m.alloc(80)
    expect(m.call(PSYMS['se_eng_cover'], a0=2, a1=url_buf, a2=0, count=10000) == 0, 'se_eng_cover returns 0 for stale song row')
    # Artist Search uses cached artist photo (a<key>-44.jpg) when available instead of album cover
    ma = open_search(
        artists=['Miles'],
        albums=[('Kind of Blue', 'Miles')],
        songs=[('So What', 'Miles', 'Kind of Blue')],
    )
    ak = ma.call(PSYMS['ap_key'], a0=ma.cstr('Miles'), count=10000)
    ap_file = f'/mnt/mmc/.m1plus/artists/a{ak:08x}-44.jpg'
    ma.present.add(ap_file); ma.files[ap_file] = 1024; ma.fs[ap_file] = b'\xff\xd8' * 64
    ma.call(PSYMS['se_eng_apply'], a0=ma.cstr('Miles'), count=BIG)
    ub = ma.alloc(80); ma.u.mem_write(ub, bytes(80))
    ok = ma.call(PSYMS['se_eng_cover'], a0=0, a1=ub, a2=0, count=200000)
    got_url = ma.read_cstr(ub)
    expect(ok == 1 and got_url == 'file://' + ap_file,
           f'Artists Search prefers cached artist photo over album cover ({ok}, {got_url!r})')
    m.tick(2)   # redraw must not crash on freed deque
    # Reload via se_eng_apply, then long-press Playlist row (row 1: album=0, playlist=1, songs=2,3) -> Play Next
    m.call(PSYMS['se_eng_apply'], a0=m.cstr('Jazz'), count=BIG)
    m.call(PSYMS['lvse_sync_model'], a0=0, count=BIG)
    m.tap_key('go', page='abc'); m.settle()   # hide keyboard so rows are visible
    old_dq2 = m.word(pod.DATA['PDEQ_SHOWLIST'][0])
    # Wrap loadLocalClassList to delete old_dq2 from m.deques as soon as *PDEQ_SHOWLIST is replaced
    orig_hook = m._hook
    def drop_old_hook(u, address, size, user):
        was = m.word(pod.DATA['PDEQ_SHOWLIST'][0])
        orig_hook(u, address, size, user)
        if m.handlers.get(address) == 'loadLocalClassList':
            now = m.word(pod.DATA['PDEQ_SHOWLIST'][0])
            if was == old_dq2 and now != was and old_dq2 in m.deques:
                del m.deques[old_dq2]
    m._hook = drop_old_hook
    # Find playlist row index via se_eng_row
    kind_p = m.alloc(4)
    pl_row = -1
    for i in range(m.nrows()):
        m.call(PSYMS['se_eng_row'], a0=i, a1=kind_p, a2=0, a3=0, count=10000)
        if m.word(kind_p) == 3:
            pl_row = i
            break
    expect(pl_row >= 0, f'found playlist row ({pl_row})')
    py = 84 + pl_row * 60 + 30
    m.point('down', 150, py); m.tick(2)
    for _ in range(34): m.us += 16000; m.tick(1)
    m.point('up', 150, py); m.tick(4)
    expect('Play Next' in L.menu(m), f'playlist sheet has Play Next ({L.menu(m)})')
    L.pick(m, 'Play Next'); m.tick(4)
    expect(old_dq2 not in m.deques, 'Playlist Play Next replaced and freed old *PDEQ_SHOWLIST')
    expect(m.call(PSYMS['se_eng_valid'], count=10000) == 1 and m.nrows() == 4,
           f'se_eng_sheet_act restored valid song list and kept rows ({m.nrows()})')
    tbuf = m.alloc(160)
    expect(m.call(PSYMS['se_eng_row'], a0=3, a1=0, a2=0, a3=tbuf, count=10000) != 0 and read_utf8(m, tbuf).startswith('Jazz'),
           f'song row readable after redraw ({read_utf8(m, tbuf)!r})')

    # 2. Parkability when LVGL Now Playing is open over Search (Control Center overlay works + text kept)
    song_row = -1
    for i in range(m.nrows()):
        m.call(PSYMS['se_eng_row'], a0=i, a1=kind_p, a2=0, a3=0, count=10000)
        if m.word(kind_p) == 2:
            song_row = i
            break
    m.tap_at(150, 84 + song_row * 60 + 30); m.settle()
    expect(m.call(PSYMS['lvp_on'], count=1000) == 1, 'Now Playing opened over Search')
    expect(m.call(PSYMS['lvse_park'], count=10000) == 0xffffffff, 'lvse_park returns -1 when Now Playing is open')
    r, cc_up = open_cc_and_dismiss(m)
    expect(r == 0 and cc_up == 1 and m.call(PSYMS['lvp_on'], count=1000) == 1,
           f'Control Center opens and wakes cleanly over Search + Now Playing ({r}, {cc_up})')
    expect(m.kb_text() == 'Jazz', f'Search keyboard text preserved across CC while Now Playing open ({m.kb_text()!r})')
    m.destroy()

    # 3. Scroll offset preserved across park/wake and return when *PDEQ_SHOWLIST was invalidated
    ms = open_search(songs=[(f'Track {i:02d}', 'Artist', 'Album') for i in range(15)])
    ms.call(PSYMS['lvkb_set_text'], a0=ms.cstr('Track'), count=BIG)
    ms.call(PSYMS['lvse_act'], a0=160, a1=0, count=BIG)
    ms.wait_debounce()
    ms.tap_key('go', page='abc'); ms.settle()
    expect(ms.nrows() == 15 and ms.kb_shown() == 0, f'15 matching songs, kb hidden ({ms.nrows()})')
    ms.point('down', 160, 380); ms.tick(2)
    for y in (320, 240, 160, 100): ms.point('move', 160, y); ms.tick(2)
    ms.point('up', 160, 100); ms.settle()
    off = ms.call(PSYMS['lvsr_off'], count=10000)
    expect(off > 100, f'Search scrolled down ({off})')
    r, cc_up = open_cc_and_dismiss(ms)
    expect(r == 0 and cc_up == 1 and ms.call(PSYMS['lvsr_off'], count=10000) == off,
           f'scroll offset preserved across Control Center park/wake ({ms.call(PSYMS["lvsr_off"], count=10000)} vs {off})')
    expect(ms.kb_text() == 'Track' and ms.kb_shown() == 0, f'text and hidden kb preserved ({ms.kb_text()!r}, {ms.kb_shown()})')
    # Also when *PDEQ_SHOWLIST is replaced while parked (e.g. returning from opened Album/Playlist)
    r, cc_up = open_cc_and_dismiss(ms, on_under=lambda: ms.setword(pod.DATA['PDEQ_SHOWLIST'][0], ms.new_deque([])))
    expect(r == 0 and cc_up == 1 and ms.call(PSYMS['lvsr_off'], count=10000) == off and ms.nrows() == 15,
           f'scroll offset preserved on return after *PDEQ_SHOWLIST invalidation ({ms.call(PSYMS["lvsr_off"], count=10000)} vs {off})')
    ms.present.add('/mnt/mmc/m1plus-log')
    ms.destroy()

    # 4. Tinted keyboard palette: Dark Tinted and Light Tinted wash keyboard backdrop away from neutral grey
    for light_mode, tag in ((False, 'dark'), (True, 'light')):
        def kb_bg(tinted_flag):
            mk = LVSearchMachine(light=light_mode)
            w = mk.alloc(0x80); mk.u.mem_write(w, bytes(0x80))
            mk.window = mk.top_main = mk.windows['m1plus_lvgl'] = w
            mk.fs['/mnt/data/m1plus/appearance-accent'] = b'1\n'   # Red accent
            mk.fs['/mnt/data/m1plus/appearance-tinted'] = b'1\n' if tinted_flag else b'0\n'
            assert mk.call(PSYMS['search_open'], count=BIG) == 0
            mk.settle()
            px = mk.px(2, 446)
            mk.call(PSYMS['lvh_on_destroy'], a0=w, a1=0, count=BIG)
            return px
        px_plain = kb_bg(False)
        px_tint = kb_bg(True)
        # LVGL bitmap words are 0xFFBBGGRR (R in low byte, B in byte 2)
        r_t, b_t = px_tint & 0xff, (px_tint >> 16) & 0xff
        expect(px_tint != px_plain and r_t > b_t,
               f'{tag} Tinted keyboard backdrop shifts warmer than non-tinted ({px_tint:#x} vs {px_plain:#x})')


def prewarm_tests(ctx):
    """LVGL Search staged idle prewarm: frame 0 paints before any query, busy ticks defer warming, first key runs 0 queries."""
    expect = ctx.expect
    m = LVSearchMachine(
        songs=[('So What', 'Miles Davis', 'Kind of Blue')],
        artists=['Miles Davis'],
        albums=[('Kind of Blue', 'Miles Davis')],
        playlists=['Jazz'],
    )
    SE.install_pinyin(m, SE.PINYIN)
    # Accumulate loadLocalClassList calls across m.call() invocations (Machine.call resets m.calls on every entry).
    qlog = []
    orig_hook = m._hook
    def spy_hook(u, address, size, data):
        if m.handlers.get(address) == 'loadLocalClassList':
            qlog.append(u.reg_read(MC.UC_MIPS_REG_A0))
        return orig_hook(u, address, size, data)
    m._hook = spy_hook
    want_order = [O['CLASS_ARTISTS'], O['CLASS_ALBUMS'], O['CLASS_PLAYLISTS'], O['CLASS_ALL_SONGS']]

    qlog.clear()
    assert m.call(PSYMS['search_open'], count=BIG) == 0
    expect(not qlog and m.call(PSYMS['se_eng_loaded'], count=10000) == 0,
           f'search_open runs no SQLite queries synchronously ({qlog})')
    # Tick 1 paints frame 0 with keyboard up and runs no SQLite queries
    qlog.clear()
    m.tick(1)
    expect(not qlog and m.kb_shown() == 1 and m.call(PSYMS['se_eng_loaded'], count=10000) == 0,
           f'opening frame paints keyboard before any warm query ({qlog})')
    # While finger is down (lvh_busy), prewarm defers across all ticks
    qlog.clear()
    m.point('down', 160, 120); m.tick(3)
    expect(not qlog, f'prewarm defers while lvh_busy() is true ({qlog})')
    qlog.clear()
    m.point('up', 160, 120); m.tick(1)
    per_tick = [list(qlog)] if qlog else []
    # Subsequent idle ticks warm at most one table per tick until loaded
    for _ in range(12):
        qlog.clear()
        m.tick(1)
        if qlog: per_tick.append(list(qlog))
        if m.call(PSYMS['se_eng_loaded'], count=10000) == 1: break
    expect(m.call(PSYMS['se_eng_loaded'], count=10000) == 1 and all(len(q) == 1 for q in per_tick)
           and [q[0] for q in per_tick] == want_order,
           f'idle ticks warm one table per tick in order ({per_tick})')
    # First keystroke + full debounce runs zero SQLite queries across every tick
    qlog.clear()
    m.tap_key('M', page='ABC')
    m.wait_debounce()
    expect(not qlog and m.nrows() == 3,
           f'first keystroke after prewarm runs zero SQLite queries ({qlog}, nrows={m.nrows()})')
    # Clear search, then open Control Center BEFORE 200 ms debounce fires while *PDEQ_SHOWLIST is invalidated:
    # front() must drop stale rows & pending debounce without synchronous queries, then re-warm one table per idle tick.
    m.tap_at(244, 26); m.tick(2)
    expect(m.kb_text() == '' and m.nrows() == 3, 'clear button emptied input with debounce still pending')
    cc_win = m.alloc(0x80)
    m.u.mem_write(cc_win, bytes(0x80))
    m.setword(cc_win + 8, 320); m.setword(cc_win + 12, 450)
    m.windows['m1plus_lvgl'] = cc_win
    assert m.call(PSYMS['pd_open_dialog'], a0=m.cstr('dialog/dropdown_dialog'), count=BIG) == 0
    m.top_main = cc_win
    m.settle()
    m.setword(pod.DATA['PDEQ_SHOWLIST'][0], m.new_deque([]))
    qlog.clear()
    m.call(PSYMS['lvh_on_destroy'], a0=cc_win, a1=0, count=20000000)
    m.window = m.top_main = WIN
    # Tick 1 wakes Search and runs front(): clears stale rows & pending debounce, runs zero SQLite queries
    m.tick(1)
    expect(not qlog and m.kb_text() == '' and m.nrows() == 0 and m.call(PSYMS['se_eng_loaded'], count=10000) == 0,
           f'return on cleared input drops stale rows and runs zero queries on front ({qlog}, nrows={m.nrows()})')
    # Step idle ticks: each tick loads at most one table, and cancelled debounce never triggers a multi-table burst
    re_tick = []
    for _ in range(30):
        qlog.clear()
        m.us += 16000
        m.tick(1)
        if qlog: re_tick.append(list(qlog))
        if m.call(PSYMS['se_eng_loaded'], count=10000) == 1: break
    expect(m.call(PSYMS['se_eng_loaded'], count=10000) == 1 and m.nrows() == 0
           and all(len(q) == 1 for q in re_tick) and [q[0] for q in re_tick] == want_order,
           f'return re-warms one table per idle tick with no stale debounce burst ({re_tick})')
    m._hook = orig_hook
    m.destroy()


SECTIONS = [keyboard_tests, caps_tests, pinyin_tests, search_flow_tests, spoken_np_tests, regression_tests, prewarm_tests]
