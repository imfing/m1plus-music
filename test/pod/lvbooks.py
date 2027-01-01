"""The LVGL Audiobooks page (patch/lvbooks.c, docs/modules/lvgl.md): the Library, See All and Book levels, their sheets and acts, LibriVox over it, the fallbacks."""
import os
from PIL import Image
from harness import *   # noqa: F401,F403
L, BKF = sibling('lvgl'), sibling('bkfind')
BKP, BKM, PCP, BKD = BKF.BKP, BKF.BKM, BKF.PCP, BKF.BKD
globals().update({k: v for k, v in vars(L).items() if k in ('WIN', 'BIG', 'W', 'H', 'menu', 'pick')})

BR, ROW = BKP.BR, 64
AWTK = 0x20001000
LEVEL = 244   # patch/bkpage.h bk_t.level: 7 widgets, 12 styles, root[148], books, nbooks, parts, nparts, bst
XX = os.path.join(WORK, 'rootfs/release/assets/default/raw/images/xx')
NAV = 50
# patch/lvpage.h lvl_model, words
COUNT, NSEC, M_TITLE, LINE, PILL, LIGHT, NOTES = 0, 5, 19, 22, 24, 41, 42


class LVK(L.LVM, BKF.FM):
    def __init__(self):
        super().__init__(0)
        for n in L.LVN.STOCK: self.handlers.setdefault(pod.FUNCTIONS[n][2], n)

    def _hook(self, u, address, size, _):
        """The player LVGL's Now Playing asks: nothing to say."""
        name = self.handlers.get(address)
        if name not in L.LVN.STOCK: return super()._hook(u, address, size, _)
        u.reg_write(UC_MIPS_REG_V0, 0); u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))

    def model(self, i): return self.word(PSYMS['lbk'] + 8 + 4 * i)
    def text(self, i): return BKF.fixed(self.read_cstr(self.model(i))) if self.model(i) else None
    def count(self): return self.model(COUNT)

    def items(self):
        """(title, grey line, flags) of every item, as the list asks for them."""
        out, at = [], self.alloc(24)
        for i in range(self.count()):
            self.u.mem_write(at, bytes(24))
            self.call(PSYMS['lbk_item'], a0=i, a1=at, count=BIG)
            t, s, *_, f = struct.unpack('<6I', self.u.mem_read(at, 24))
            out.append((BKF.fixed(self.read_cstr(t)), BKF.fixed(self.read_cstr(s)) if s else '', f))
        return out

    def titles(self): return [t for t, *_ in self.items()]
    def off(self): return self.call(PSYMS['lvl_off'], count=10000)
    def level(self): return self.word(self.word(PSYMS['lbk'] + 4) + LEVEL)

    def y(self, i):
        """The screen y of item i's middle: the head, then sections."""
        if self.level():
            top = O['PH_TOP'] + 22 + (0 if self.model(PILL) else -O['PH_EDIT_UP'])
            return NAV + top + ROW * i + 32 - self.off()
        n = self.model(NSEC)
        if not n: return NAV + ROW * i + 32 - self.off()
        starts = [self.word(self.model(13) + 4 * s) for s in range(n)]
        shelf = n == 3
        y = O['SG_TITLE_H']
        for s in range(n):
            if s: y += O['PP_SEC_GAP']
            y += O['PP_HEAD_PITCH']
            end = starts[s + 1] if s + 1 < n else self.count()
            if i < end:
                return NAV + y + (50 if shelf and not s else ROW * (i - starts[s]) + 32) - self.off()
            y += O['PP_SHELF_PITCH_Y'] if shelf and not s else ROW * (end - starts[s])
        return NAV + y - self.off()

    def x_of(self, i): return 58 if not self.level() and self.model(NSEC) == 3 and not i else 150

    def reach(self, i):
        """Drags, ending at rest, until item i is on the screen; its y."""
        for _ in range(40):
            y = self.y(i)
            if NAV + 30 < y < H - 30: return y
            to = 150 if y >= H - 30 else 370
            self.point('down', 150, 260); self.tick()
            for k in (1, 2, 3): self.point('move', 150, 260 + (to - 260) * k // 3); self.tick()
            self.tick(20); self.point('up', 150, to); self.settle(); self.tick(20)
        raise AssertionError(f'item {i} never in view')

    def row(self, title):
        i = self.titles().index(title)
        calls = self.tap_at(self.x_of(i), self.reach(i)); self.settle()
        return calls

    def hold(self, title):
        i = self.titles().index(title)
        y = self.reach(i)
        self.point('down', self.x_of(i), y); self.tick(45); self.point('up', self.x_of(i), y); self.tick(30)

    def back(self):
        calls = self.tap_at(30, 25); self.settle(); return calls

    def dots(self): self.tap_at(237, 25); self.tick(30)
    def pill(self):
        y = NAV + O['PH_PILL_Y'] + 22 + 20 - self.off()
        return self.tap_at(160, y)

    def words(self): return menu(self)
    def sheet(self, word): return pick(self, word)
    def second(self, n=1):
        """n runs of the page's one second step."""
        for _ in range(n): self.us += 1100000; self.tick(3)


def machine(ring=None, cardf=None, site=None, books=0):
    def card(m):
        BKP.card(m, ring)
        for i in range(books): m.put(f'{BR}/x{i:02d}.mp3', b'x')
        if cardf: cardf(m)
    m = PCP.page_machine(card, LVK)
    for n in BKP.WIDGETS: m.widget(n)
    m.widgets['books_scrollview'] = m.sv
    m.px_of = {}
    m.dirs.update({BR, '/mnt/mmc/.m1plus'})
    m.present.add(BKF.PCN.CA)
    m.curl_site = site or (lambda url, o: {'rc': 6})
    m.jinit()
    m.windows['m1plus_keyboard'] = 0
    m.windows['m1plus_books'] = AWTK
    for p in os.listdir(XX):
        if p.startswith(('ah_', 'pod_', 'pc_ic', 'nb_')) and p.endswith('.png'):
            with Image.open(os.path.join(XX, p)) as im: m.images.setdefault(p[:-4], (*im.size, im.convert('RGBA').tobytes()))
    m.playing = None
    return m


def opened(**kw):
    m = machine(**kw)
    assert m.call(PSYMS['books_open'], count=BIG) == 0
    m.settle()
    return m


def names(calls): return [c[0] for c in calls]
def toasts(m): return BKP.toasts(m)


def open_tests(ctx):
    expect = ctx.expect
    m = machine(); m.calls = []
    expect(m.call(PSYMS['books_open'], count=BIG) == 0 and ('window_open', 'm1plus_lvgl') in m.calls and ('window_open', 'm1plus_books') not in m.calls, 'Audiobooks opens in the LVGL window')
    expect(m.call(PSYMS['books_open'], count=BIG) == 0xffffffff, 'a second open is refused')
    m.settle()
    expect(m.titles() == BKP.ORDER + ['LibriVox'] and m.model(NSEC) == 2 and m.text(M_TITLE) == 'Audiobooks', f'Books and Discover ({m.titles()})')
    expect([s for _, s, _ in m.items()] == ['Not started · 3 parts', 'Not started', 'Not started · 12 parts', 'Not started', 'Not started · 2 parts', 'Public domain audiobooks'], f'the progress lines ({m.items()})')
    m = opened(ring=BKP.ring_alpha())
    expect(m.titles()[0] == 'Alpha' and m.model(NSEC) == 3 and m.items()[0][1].endswith('%'), f'Continue Listening, the book played last ({m.items()[0]})')
    calls = m.tap_at(58, m.y(0)); m.tick(5); calls += m.calls
    expect(m.call(PSYMS['lvp_on'], count=1000) == 1 and 'start_player' in names(calls), 'its tap plays it in LVGL Now Playing')
    m = machine(cardf=lambda m: [m.fs.pop(p) for p in list(m.fs) if p.startswith(BR)] and None)
    m.sizes.clear(); m.dirs.discard(BR)
    for d in [d for d in m.dirs if d.startswith(BR)]: m.dirs.discard(d)
    assert m.call(PSYMS['books_open'], count=BIG) == 0
    m.settle()
    expect(m.titles() == ['LibriVox'] and (m.text(NOTES) or '').startswith('No audiobooks.'), f'no book: the hint and LibriVox ({m.titles()}, {m.text(NOTES)})')
    killed = machine(); killed.present.add('/mnt/mmc/m1plus-off')
    expect(killed.call(PSYMS['books_open'], count=BIG) == 0xffffffff, 'the kill switch: neither page')


def level_tests(ctx):
    expect = ctx.expect
    m = opened(books=25)
    expect(m.titles()[-2:] == ['See All (30)', 'LibriVox'] and m.count() == 22, f'20 books, See All, LibriVox ({m.titles()[-3:]})')
    m.reach(20); off = m.off()
    m.row('See All (30)')
    expect(m.count() == 30 and m.model(NSEC) == 0 and m.off() == 0, f'See All: every book from the top ({m.count()})')
    m.back()
    expect(m.count() == 22 and m.off() == off > 0, f'Back: the Library where it was ({m.off()}, {off})')
    m = opened()
    # Tapping a book in Library morphs its cover smoothly into the Book page
    i = m.titles().index('Alpha')
    m.tap_at(m.x_of(i), m.reach(i))
    expect(m.call(PSYMS['lvu_moving'], count=10000) == 1, 'opening a book starts cover morph animation')
    m.settle()
    expect(m.level() == 1 and m.titles() == ['Part 1', 'Part 2', 'Part 3'] and m.text(M_TITLE) == 'Alpha' and m.text(PILL) == 'Play' and m.text(LINE) == 'Not started · 3 parts',
           f'a book: head and parts ({m.titles()}, {m.text(M_TITLE)}, {m.text(PILL)}, {m.text(LINE)})')
    # Back reverse-morphs back to Library cleanly
    m.tap_at(30, 25)
    expect(m.call(PSYMS['lvu_moving'], count=10000) == 1, 'Back from morphed book starts reverse cover morph')
    m.settle()
    expect(m.level() == 0 and m.titles()[0] == 'Alpha', 'Back: the Library')
    calls = m.back()
    expect('navigator_back' in names(calls), 'and Back there leaves')
    # Scrolled past its cover, a book closes as ever, over a Library that has the book's cover from the start
    def long_book(mm):
        for p in range(1, 13): mm.put(f'{BR}/LongBook/{p:02d}_part.mp3', b'x')
    ml = opened(cardf=long_book)
    i = ml.titles().index('LongBook')
    y = ml.reach(i); ml.settle(); lib = ml.frame(); ml.tap_at(ml.x_of(i), y); ml.settle()
    ml.reach(10)
    off = ml.off()
    ml.point('down', 30, 25); ml.tick(3); ml.point('up', 30, 25); way = []
    while ml.level() == 1 and len(way) < 60: ml.tick(us=16667); way.append(ml.frame())
    ml.settle()
    o = (y * W + 40) * 4
    near = [sum(abs(a - b) for a, b in zip(f[o:o + 3], lib[o:o + 3])) for f in way]
    expect(off >= O['PH_COVER_Y'] + O['PH_COVER'] and len(way) > 6 and ml.level() == 0, f'a scrolled book closes as one at its top ({off}, {len(way)}, level={ml.level()})')
    expect(near[0] > 200 and near[len(near) // 2] < 100 and near[-1] == 0 and ml.frame() == lib, f'its cover is in the Library halfway, not a hole ({near})')


def play_tests(ctx):
    expect = ctx.expect
    def played(m, calls): return m.call(PSYMS['lvp_on'], count=1000) == 1 and 'start_player' in names(calls)
    def state(ring, book):
        m = opened(ring=ring); i = m.titles()[1:].index(book) + 1
        m.tap_at(150, m.reach(i)); m.settle()
        return m
    ring = BKP.ring_alpha()
    for book, word in (('Alpha', 'Resume'), ('Gamma', 'Play Again'), ('Zed', 'Play')):
        m = state(ring, book)
        expect(m.text(PILL) == word, f'{book}: the pill says {word} ({m.text(PILL)})')
    m = state(ring, 'Alpha')
    expect([s for _, s, _ in m.items()][0] == 'Played' and m.items()[0][2] == 8 and m.items()[1][2] == 0, f'a played part is grey ({m.items()})')
    calls = m.pill(); m.tick(5)
    expect(played(m, calls + m.calls), 'the pill plays')
    m = state(ring, 'Alpha')
    calls = m.row('Part 3'); expect(played(m, calls), 'a tap on a part plays from it')


def sheet_tests(ctx):
    expect = ctx.expect
    m = opened()
    m.row('Alpha'); m.dots()
    expect(m.words() == ['Playback Speed'], f'"...": the speed ({m.words()})')
    m.sheet('Playback Speed'); m.tick(30)
    expect(m.words() == ['Playback Speed'] and m.call(PSYMS['pc_speed_get'], a0=PCP.pc_hash('audiobooks/Alpha'), count=BIG) == 1, 'a tap cycles it and the sheet is there again')
    m.tap_at(160, 100); m.settle()
    m.hold('Part 2')
    expect(m.words() == ['Play', 'Mark as Played'], f'held on a part ({m.words()})')
    m.sheet('Mark as Played'); m.second()
    expect(m.items()[1][1] == 'Played' and m.items()[1][2] == 8, f'marked ({m.items()[1]})')
    m.back()
    m.hold('Alpha')
    expect(m.words() == ['Resume', 'Play from Beginning', 'Mark as Finished'], f'held on a book ({m.words()})')
    m.sheet('Mark as Finished'); m.second()
    line = dict((t, s) for t, s, _ in m.items())['Alpha']
    expect(line == 'Finished', f'finished ({line})')
    m.hold('Alpha')
    expect(m.words() == ['Play Again', 'Mark as Unplayed'], f'then ({m.words()})')
    m.sheet('Mark as Unplayed'); m.second()
    expect(dict((t, s) for t, s, _ in m.items())['Alpha'] == 'Not started · 3 parts', 'unplayed again')
    m.destroy()
    left = [n for n in m.owned.values() if n not in (65536, 80)]   # (the favourites' set; the set of a cover worker that was started is its thread's to free)
    expect(not left and not m.bitmaps, f'closed: every block is freed ({left})')


def download_tests(ctx):
    expect = ctx.expect
    d = 'Pride and Prejudice'
    man = BKD.man_text([(f'{i} {t}.mp3', 60, s, n, t) for i, (n, t, s) in enumerate(BKF.DLP, 1)], ident=BKF.ID, title=d)
    m = opened(cardf=lambda m: m.put(f'{BR}/{d}/.librivox', man), site=BKF.book_site())
    expect(dict((t, s) for t, s, _ in m.items())[d] == '0 of 3 parts downloaded', f'the Library line ({m.items()})')
    m.row(d)
    expect(m.text(PILL) == 'Resume' and m.text(40) == 'pc_ic_down' and [t for t, *_ in m.items()] == BKF.TITLES, f'a book of no part yet: the pill is the download\'s ({m.text(PILL)}, {m.text(40)})')
    expect(m.model(LIGHT) == 1, 'a solid pill')
    m.thread = None; m.pill(); m.tick(5)
    expect(m.thread is not None and m.text(PILL) == 'Pause' and m.text(40) == 'pod_ic_pause' and m.model(LIGHT) == 1, f'it starts the download, the pill as solid ({m.text(PILL)}, {m.text(40)})')
    BKF.step(m, total=70000, got=35000); m.second()
    expect(m.items()[0][1] == '50%', f'the part\'s percent follows ({m.items()[0]})')
    buf = m.alloc(64); m.u.mem_write(buf, bytes(64))
    m.call(PSYMS['lbk_item'], a0=0, a1=buf, count=100000)
    r0 = m.word(buf + 44)
    m.u.mem_write(buf, bytes(64))
    m.call(PSYMS['lbk_item'], a0=1, a1=buf, count=100000)
    r1 = m.word(buf + 44)
    expect(r0 == 51 and r1 == 0, f'downloading part row carries progress ring (r0={r0}, r1={r1})')
    m.back()
    expect(dict((t, s) for t, s, _ in m.items())[d] == 'Downloading · 1/3', f'the Library line while it runs ({m.items()})')
    m.hold(d)
    expect(m.words() == ['Pause Download', 'Delete Book'], f'the held book\'s sheet ({m.words()})')
    BKF.work(m); m.second()
    expect(dict((t, s) for t, s, _ in m.items())[d].startswith('Not started'), f'the parts landed ({m.items()})')
    m.tap_at(160, 100); m.settle(); m.row(d)
    m.playing_row = None
    m.play([m.record(path=f'{BR}/{d}/{BKF.TITLES[0]}.mp3', title='x')], 0); m.second()
    expect(m.items()[0][2] & 2, f'the wave on the playing part ({m.items()})')
    m.calls = []; m.dots(); calls = m.sheet('Delete Book')
    expect('This book is playing' in [c[1] for c in calls + m.calls if c[0] == 'toast'] and f'{BR}/{d}/.librivox' in m.fs, 'delete is refused while the book plays')
    m.play([m.record(path='/mnt/mmc/Music/a.flac', title='a')], 0); m.second()
    m.u.mem_map(WIN, 0x1000)   # (the confirm dialog sizes its scrim by the window)
    m.confirm_yes = True; m.dots(); m.sheet('Delete Book'); m.settle()
    expect(m.level() == 0 and f'{BR}/{d}/.librivox' not in m.fs and d not in m.titles(), f'deleted: the Library without it ({m.titles()})')


def player_tests(ctx):
    """The navbar's Now Playing: LVGL's over the page for both music and audiobook parts."""
    expect = ctx.expect
    for path in ('/mnt/mmc/Music/a.flac', f'{BR}/Alpha/01.mp3'):
        m = opened(); m.play([m.record(path=path, title='a')], 0); m.second()
        m.calls = []; calls = m.tap_at(290, 25); m.settle(); calls += m.calls
        expect(m.call(PSYMS['lvp_on'], count=1000) == 1 and 'on_backtoplayer_onclick' not in names(calls), f'{path}: over the page')
    m = opened(); m.play([m.record(path='/mnt/mmc/Music/a.flac', title='a')], 0); m.second(); m.tap_at(290, 25); m.settle()
    m.call(PSYMS['books_goto'], a0=m.cstr(f'{BR}/Alpha/01.mp3'), count=BIG); m.settle(); m.tick(30)
    expect(not m.call(PSYMS['lvp_on'], count=1000) and m.level() == 1 and m.text(M_TITLE) == 'Alpha', 'the shortcut to a book closes it first')


def librivox_tests(ctx):
    expect = ctx.expect
    m = opened()
    m.calls = []
    calls = m.row('LibriVox')
    expect(('window_open', 'm1plus_books') not in calls and m.level() == 2 and m.text(M_TITLE) == 'LibriVox',
           f'LibriVox opens inside LVGL ({m.level()}, {m.text(M_TITLE)}, {calls})')
    # Magnifier enters LibriVox Search with embedded LVGL keyboard
    m.tap_at(237, 25); m.settle()
    expect(m.level() == 4 and m.call(PSYMS['lvkb_shown'], count=1000) == 1, f'LibriVox Search in LVGL ({m.level()})')
    m.back()
    expect(m.level() == 2, f'Back from LibriVox Search returns to Popular ({m.level()})')
    # Control Center shortcut while on LibriVox lands directly on the book in lvbooks
    m.call(PSYMS['books_goto'], a0=m.cstr(f'{BR}/Alpha/01.mp3'), count=BIG)
    m.settle(); m.tick(10)
    expect(m.level() == 1 and m.text(M_TITLE) == 'Alpha', f'books_goto from LibriVox lands on book ({m.level()}, {m.text(M_TITLE)})')
    # Back to Library, re-enter LibriVox, Back returns to Library
    m.back(); m.row('LibriVox')
    m.put(f'{BR}/New.mp3', b'x')
    m.back()
    expect(m.level() == 0 and 'New' in m.titles(), f'Back from LibriVox reloads Library ({m.level()}, {m.titles()})')


def delete_rules_tests(ctx):
    """Delete Book rules (patch/bkpage.c bk_delete_run): only manifest files unlinked, extra user files & non-empty folder kept, manifest kept on unlink failure, empty folder rmdir'd."""
    expect = ctx.expect
    d = 'Pride and Prejudice'
    book_dir = f'{BR}/{d}'
    man = BKD.man_text([(f'{i} {t}.mp3', 60, s, n, t) for i, (n, t, s) in enumerate(BKF.DLP, 1)], ident=BKF.ID, title=d)
    confirms = lambda calls: [c[1] for c in calls if c[0] == 'confirm']
    unlinks = lambda calls: [c[1] for c in calls if c[0] == 'unlink']

    def book_machine(extra=None):
        def setup(mm):
            mm.put(f'{book_dir}/.librivox', man)
            for t in BKF.TITLES: mm.put(f'{book_dir}/{t}.mp3', b'audio')
            mm.put(f'{book_dir}/cover.jpg', b'jpg')
            if extra: extra(mm)
        m = opened(cardf=setup, site=BKF.book_site())
        m.u.mem_map(WIN, 0x1000)
        m.row(d)
        return m

    def ask(m, yes=True):
        m.confirm_yes = yes
        m.dots(); m.calls = []
        calls = m.sheet('Delete Book') + list(m.calls)
        m.settle()
        return calls

    # 1. Confirm No: nothing touched, stays on Book level
    m = book_machine(lambda mm: (mm.put(f'{book_dir}/Note.txt', b'mine'), mm.put(f'{book_dir}/1 Chapter One.mp3.part', b'x')))
    calls = ask(m, False)
    expect(confirms(calls) == ['Delete this book and its files?'] and not unlinks(calls)
           and f'{book_dir}/.librivox' in m.fs and m.level() == 1,
           f'Delete Book No touches nothing and stays on book ({confirms(calls)}, {unlinks(calls)})')

    # 2. Extra user file (Note.txt) + .part: only manifest files + .part + cover + manifest unlinked; user file & folder kept
    calls = ask(m, True)
    gone = sorted(p.replace(book_dir + '/', '') for p in unlinks(calls))
    expect(gone == sorted([f'{t}.mp3' for t in BKF.TITLES] + [f'{t}.mp3.part' for t in BKF.TITLES] + ['cover.jpg', 'cover.png', '.librivox']),
           f'only manifest files, their .part, cover, and manifest are unlinked ({gone})')
    expect(f'{book_dir}/Note.txt' in m.fs and f'{book_dir}/1 Chapter One.mp3.part' not in m.fs
           and not [p for p in m.fs if p.startswith(book_dir + '/') and p != f'{book_dir}/Note.txt']
           and book_dir in m.dirs and ('rmdir', book_dir) in calls,
           'extra user Note.txt and non-empty folder are kept')
    expect(m.level() == 0 and d not in m.titles(), f'back at Library without book ({m.level()}, {m.titles()})')
    m.destroy()

    # 3. Extra user audio file (Extra.mp3) not named by manifest is kept with its folder
    m = book_machine(lambda mm: (mm.put(f'{book_dir}/Extra.mp3', b'user'), mm.sizes.__setitem__(f'{book_dir}/Extra.mp3', 1000)))
    calls = ask(m, True)
    expect(f'{book_dir}/Extra.mp3' in m.fs and book_dir in m.dirs
           and not [p for p in m.fs if p.startswith(book_dir + '/') and p != f'{book_dir}/Extra.mp3'],
           'user audio file not in manifest is kept with its folder')
    m.destroy()

    # 4. Empty folder after all manifest files removed: manifest removed and folder rmdir'd, Audiobooks root kept
    m = book_machine()
    calls = ask(m, True)
    expect(not [p for p in m.fs if p.startswith(book_dir + '/')]
           and ('rmdir', book_dir) in calls and book_dir not in m.dirs and BR in m.dirs
           and m.level() == 0 and d not in m.titles(),
           'empty folder is rmdir\'d after all manifest files and manifest are removed; Audiobooks root stays')
    m.destroy()

    # 5. A manifest file fails to unlink: .librivox manifest is kept, folder not rmdir'd, toast shown
    m = book_machine()
    m.fail.add(('unlink', f'{book_dir}/{BKF.TITLES[1]}.mp3'))
    calls = ask(m, True)
    expect(f'{book_dir}/.librivox' in m.fs and f'{book_dir}/{BKF.TITLES[1]}.mp3' in m.fs
           and ('rmdir', book_dir) not in calls and book_dir in m.dirs
           and 'Storage unavailable' in [c[1] for c in calls if c[0] == 'toast'],
           f'unlink failure keeps .librivox manifest and folder and toasts ({[c for c in calls if c[0] == "toast"]})')
    m.destroy()


SECTIONS = [open_tests, level_tests, play_tests, sheet_tests, download_tests, librivox_tests, player_tests, delete_rules_tests]
