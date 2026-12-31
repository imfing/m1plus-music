"""Storage and Files (patch/storage.c, patch/lvstorage.c, patch/lvfiles.c, docs/modules/storage.md): the walk of the card, its kept result and when it is
made again; the Storage page's rows; the levels of Files, their order, hidden names, the previews, playing a folder, Delete with the library's rows, Move, Rename and New Folder with the tables and pins that keep a path."""
import os, sqlite3, struct
from PIL import Image
from unicorn.mips_const import UC_MIPS_REG_A0, UC_MIPS_REG_PC, UC_MIPS_REG_RA, UC_MIPS_REG_SP, UC_MIPS_REG_V0
from harness import *   # noqa: F401,F403

L = sibling('lvgl')
BIG = 400000000
XX = os.path.join(WORK, 'rootfs', 'release', 'assets', 'default', 'raw', 'images', 'xx')
CARD, KEPT, IN = '/mnt/mmc', '/mnt/mmc/.m1plus/storage', '/tmp/mmc_add'   # IN: made anew each time a card is put in
KB, MB = 1024, 1 << 20
NOW = 1766000000
DAY = 86400
AUDIO = ('.flac', '.mp3', '.m4a', '.m4b', '.wav')

# The card: name -> size, or a dict for a folder.
TREE = {
    'Music': {'Bruno Mars': {'Doo-Wops': {
        'Artwork': {'back.jpg': 5 * MB, 'front.jpg': 4 * MB},
        '01 Grenade.flac': 29 * MB, '03 Our First Time.flac': 31 * MB, '02 Just the Way.flac': 27 * MB,
        'cover.jpg': 1300 * KB, 'rip.log': 11 * KB, 'data.bin': 300 * KB, '.hidden.txt': 1 * KB}}},
    'Podcasts': {'Show': {'ep1.mp3': 50 * MB, 'show.jpg': 200 * KB}},
    'Audiobooks': {'Emma': {'p1.mp3': 100 * MB}},
    'Loose.mp3': 6 * MB,
    'update.bin': 28 * MB,
    '.m1plus': {'covers': {'a.bmp': 70 * KB}},
    'System Volume Information': {'WPSettings.dat': 12},
}
ALBUM = CARD + '/Music/Bruno Mars/Doo-Wops'


class Card(L.LVN):
    """A player with that card; the confirm's answer in self.yes."""
    KEPT = ('opendir', 'pthread_join', 'toolsUpdateDbTable', 'navigator_back', 'window_close', 'window_close_force')   # calls remembered over the page's ticks
    ANSWERED = ('pod_toast', 'pod_confirm', 'lvtext_open', 'lvsonginfo_open', 'lvkb_prompt_open')

    def __init__(self, tree=None, total_mb=1024, free_mb=700, **kw):
        super().__init__(albums=0, **kw)
        self.all_calls = []; self.wall, self.total_mb, self.free_mb, self.card_mounted = NOW, total_mb, free_mb, True
        self.item = self.alloc(96)   # an lvl_item or lvc_item
        self.toasts, self.asked_yes, self.texts, self.infos, self.typed, self.yes = [], [], [], [], None, 1
        self.mtimes, self.contents, self.dir_rows = {IN: (1, 0, 0)}, {}, {}
        self.on_ask, self.db_ok, self.read_error = None, 1, False
        for n in self.ANSWERED: self.handlers[PSYMS[n]] = n
        self.put_dir(CARD, TREE if tree is None else tree)
        for p in os.listdir(XX):
            if p.startswith(('ah_nav_', 'pod_', 'sg_', 'fo_', 'fi_', 'rm_')) and p.endswith('.png'):
                with Image.open(os.path.join(XX, p)) as im: self.images.setdefault(p[:-4], (*im.size, im.convert('RGBA').tobytes()))

    def put_dir(self, path, tree):
        self.dirs.add(path); self.present.add(path); self.mtimes[path] = (NOW - 3 * DAY, 0, 1)
        self.listing[path] = [('.', 4), ('..', 4)] + [(n, 4 if isinstance(v, dict) else 8) for n, v in tree.items()]
        rows = []
        for i, (n, v) in enumerate(tree.items()):
            full = f'{path}/{n}'
            if isinstance(v, dict): self.put_dir(full, v); continue
            self.mtimes[full] = (NOW - (40 + i) * DAY, v, 0); self.present.add(full)
            if n.endswith(AUDIO): rows.append(self.record(path=full, name=n, title=n))
        self.dir_rows[path] = rows

    def picture(self, path, w, h, rgba=None):
        """A picture at path; its size is what the guard before the decoder reads from a PNG's head."""
        self.contents[path] = b'\x89PNG\r\n\x1a\n' + struct.pack('>I4sII', 13, b'IHDR', w, h); self.files[path] = len(self.contents[path])
        self.images['file://' + path] = (w, h, rgba) if rgba else (w, h, bytes(4)) if w * h > 2100000 else (w, h, bytes((90, 60, 40, 255)) * (w * h))

    def _hook(self, u, address, size, _):
        name = self.handlers.get(address, ''); a0 = u.reg_read(UC_MIPS_REG_A0)
        if name in self.KEPT: self.all_calls.append((name, a0, self.read_cstr(u.reg_read(UC_MIPS_REG_A0 + 1)) if name == 'toolsUpdateDbTable' else 0))
        if name in self.ANSWERED:
            ret = 0
            if name == 'pod_toast': self.toasts.append(undo(self.read_cstr(a0)))
            if name == 'pod_confirm': self.asked_yes.append(undo(self.read_cstr(a0))); ret = self.yes; self.on_ask and self.on_ask()
            if name == 'lvtext_open': self.texts.append([undo(self.read_cstr(u.reg_read(UC_MIPS_REG_A0 + i))) for i in (0, 2)])
            if name == 'lvkb_prompt_open':   # (title, the text it starts with, the most bytes), and who gets the answer: named()
                sp = u.reg_read(UC_MIPS_REG_SP); self.typed = (undo(self.read_cstr(a0)), self.read_cstr(u.reg_read(UC_MIPS_REG_A0 + 2)) if u.reg_read(UC_MIPS_REG_A0 + 2) else '', self.word(sp + 16)); self.done = self.word(sp + 20)
            if name == 'lvsonginfo_open': self.infos.append(self.read_cstr(self.word(a0 + O['REC_PATH'])))
        elif name == 'access' and ('access', self.read_cstr(a0)) in self.fail: self.set_errno(5); ret = 0xffffffff
        elif name == 'readdir' and self.read_error and not self.open_dirs.get(a0): self.set_errno(5); ret = 0
        elif name == 'rmdir':
            p = self.read_cstr(a0); self.calls.append(('rmdir', p))
            left = [e for e in self.listing.get(p, ()) if e[0] not in ('.', '..')]
            ret = 0xffffffff if left or p not in self.listing else 0
            if not ret:
                parent, me = p.rsplit('/', 1)
                self.listing.pop(p); self.dirs.discard(p); self.present.discard(p); self.mtimes.pop(p, None)
                self.listing[parent] = [e for e in self.listing[parent] if e[0] != me]
        elif name == 'rename' and self.read_cstr(a0) in self.mtimes:
            src, dst = self.read_cstr(a0), self.read_cstr(u.reg_read(UC_MIPS_REG_A0 + 1)); self.calls.append(('rename', src, dst)); ret = 0xffffffff
            if ('rename', dst) not in self.fail: self.moved(src, dst); ret = 0
        elif name == 'mkdir' and self.read_cstr(a0) not in self.listing and self.read_cstr(a0).rsplit('/', 1)[0] in self.listing:
            p = self.read_cstr(a0); self.put_dir(p, {}); self.listing[p.rsplit('/', 1)[0]].append((p.rsplit('/', 1)[1], 4)); ret = 0
        else:
            super()._hook(u, address, size, _)
            if name == 'unlink': self.mtimes.pop(self.read_cstr(a0), None)
            if name == 'toolsUpdateDbTable': u.reg_write(UC_MIPS_REG_V0, self.db_ok)
            return
        u.reg_write(UC_MIPS_REG_V0, ret); u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))

    def moved(self, src, dst):
        """The card after rename(src, dst): everything under src has the new path."""
        to = lambda p: dst + p[len(src):] if p == src or p.startswith(src + '/') else p
        (a, was), (b, now) = src.rsplit('/', 1), dst.rsplit('/', 1); kind = next(k for n, k in self.listing[a] if n == was)
        self.listing[a] = [e for e in self.listing[a] if e[0] != was]; self.listing[b] = self.listing[b] + [(now, kind)]
        for d in (self.listing, self.mtimes, self.contents, self.files, self.dir_rows):
            for p in [p for p in d if to(p) != p]: d[to(p)] = d.pop(p)
        for keep in (self.dirs, self.present):
            for p in [p for p in keep if to(p) != p]: keep.discard(p); keep.add(to(p))

    def swap(self, tree=None, unsure=False):
        """The card is taken out and another put in (none: the same one again), before the page looks. unsure: what tells them apart cannot be read."""
        if unsure: self.mtimes.pop(IN, None)
        else: self.mtimes[IN] = (self.mtimes[IN][0] + 1, 0, 0)
        self.card_mounted = True
        if tree is None: return
        for d in (self.listing, self.mtimes, self.contents, self.files, self.dir_rows, self.fs):
            for p in [p for p in d if p.startswith(CARD)]: del d[p]
        for keep in (self.dirs, self.present): keep.difference_update([p for p in keep if p.startswith(CARD)])
        self.put_dir(CARD, tree)

    def named(self, text):
        """The keyboard's answer."""
        self.call(self.done, a0=self.cstr(text), count=BIG); self.tick(3); self.run(); self.settle()

    def run(self):
        """The thread that was started last, to its end."""
        th, self.thread = self.thread, None
        if th: self.call(th[0], a0=th[1], count=BIG)
        return th

    def page(self, sym, path=None, walk=True):
        self.thread = None
        r = self.call(PSYMS[sym], a0=self.cstr(path) if path else 0, count=BIG); self.tick(3)
        if walk: self.run()
        self.settle(); return r

    # Storage
    def cards(self):
        """The rows of the card page in front: (title, sub, value)."""
        out, m = [], self.model
        for i in range(self.word(m + 16)):
            it = self.item; self.u.mem_write(it, bytes(96)); self.call(self.word(m + 20), a0=i, a1=it, count=4000000)
            text = lambda off: undo(self.read_cstr(self.word(it + off))) if self.word(it + off) else ''
            out.append((text(4), text(8), text(12)))
        return out

    @property
    def model(self): return self.word(PSYMS['vc'])   # patch/lvgl/lvcard.c vc.m

    # Files
    def rows(self):
        """(name, second line, glyph) of the level's rows."""
        out = []
        for i in range(self.count()):
            it = self.item; self.u.mem_write(it, bytes(96)); self.call(PSYMS['lvfi_item'], a0=i, a1=it, count=4000000)
            out.append(tuple(undo(self.read_cstr(self.word(it + o))) for o in (0, 4, 16)))
        return out

    def names(self): return [r[0] for r in self.rows()]
    def count(self): return self.word(self.lmodel)

    @property
    def lmodel(self): return PSYMS['lvfi'] + 4   # after the window

    def head(self): return [undo(self.read_cstr(self.word(self.lmodel + 4 * i))) for i in (O_TITLE, O_LINE)]
    def row_y(self, name):
        """Where the row is, after a drag that brings it into view."""
        at = lambda: 115 + 64 * self.names().index(name) + 32 - self.call(PSYMS['lvl_off'], count=100000)
        while at() > 420:
            self.point('down', 150, 350); self.tick()
            for y in range(330, 149, -20): self.point('move', 150, y); self.tick()
            self.tick(12); self.point('up', 150, 150); self.settle(); self.tick(30)   # (a tap on a list that still moves only stops it)
        return at()

    def tap(self, name): seen = self.tap_at(150, self.row_y(name)); self.settle(); return seen + self.calls
    def hold(self, name): y = self.row_y(name); self.point('down', 150, y); self.tick(50); self.point('up', 150, y); self.tick(5)

    def sheet(self, name, word):
        self.hold(name); seen = L.pick(self, word); self.tick(40); return seen

    def card(self, word):
        self.tap_at(237, 25); seen = L.pick(self, word); self.tick(40); self.settle(); return seen

    def back(self): self.tap_at(30, 25); self.settle()
    def sql(self): return [c[2] for c in self.all_calls if c[0] == 'toolsUpdateDbTable']


# words of lvl_model (patch/lvpage.h)
O_TITLE, O_LINE = 19, 22


def walk_tests(ctx):
    """The walk of the card: what each kind takes, the kept result, and when the card is walked again."""
    expect = ctx.expect
    m = Card(); r = m.page('lvstorage_open', walk=False)
    rows = m.cards()
    expect(r == 0 and [x[0] for x in rows] == ['', 'Calculating…', '', 'Browse Files'] and rows[1][1] == '0 files', f'the first time the rows say that it counts ({rows})')
    expect(KEPT not in m.fs, 'nothing is kept before it ends')
    th = m.run(); m.settle(); rows = m.cards()
    expect(th and th[0] == PSYMS['sto_main'] and (4097, 0, 0, 10) in m.sys, 'the card is walked on a thread of its own, below the player')
    # 32 KB clusters: each file rounds up. Music: the three songs and the loose one; what lies beside them is Other
    want = [('Music', '93.0 MB'), ('Podcasts', '50.2 MB'), ('Audiobooks', '100 MB'), ('Other', '80.8 MB')]
    expect([(t, v) for t, _, v in rows[1:5]] == want, f'the kinds and what they take; the empty Subsonic is left out ({rows})')
    expect(rows[-1][0] == 'Browse Files' and len(rows) == 7, 'Browse Files is below')
    kept = m.fs.get(KEPT, b'')
    expect(kept[:4] == b'STA1' and len(kept) == 36 + 12 * struct.unpack_from('<I', kept, 4)[0], 'the result is kept on the card')
    keys = [struct.unpack_from('<I', kept, 36 + 12 * i)[0] for i in range(struct.unpack_from('<I', kept, 4)[0])]
    expect(keys == sorted(keys) and len(keys) == 12, f'every folder is in it, by key ({len(keys)})')
    m.destroy()
    m.thread = None; m.page('lvstorage_open', walk=False)
    expect(m.thread is None and [x[0] for x in m.cards()][1] == 'Music', 'opened again: the kept result, no walk')
    m.destroy(); m.free_mb -= 20; m.page('lvstorage_open', walk=False)
    expect(m.thread is not None and [x[0] for x in m.cards()][1] == 'Music', 'the free space moved: walked again, the old rows stay meanwhile')
    m.run(); m.settle(); m.destroy()
    m.fs[KEPT] = m.fs[KEPT][:-5]; m.page('lvstorage_open', walk=False)
    expect(m.thread is not None and m.cards()[1][0] == 'Calculating…', 'a damaged file is not used')
    m.destroy()


def stop_tests(ctx):
    """The walk ends with the page and lets go of the card for Standby; no card."""
    expect = ctx.expect
    m = Card(); m.page('lvstorage_open', walk=False); th = m.thread
    m.destroy(); m.call(th[0], a0=th[1], count=BIG)
    expect(KEPT not in m.fs, 'the page closed: the walk stops and keeps nothing')
    m.thread = None; m.page('lvstorage_open', walk=False)
    expect(m.thread is not None and 'pthread_join' in [c[0] for c in m.all_calls], 'the next page joins that thread and starts anew')
    m.call(PSYMS['rd_save_stop'], count=BIG); th = m.thread; opened = len([c for c in m.all_calls if c[0] == 'opendir'])
    m.call(th[0], a0=th[1], count=BIG); m.thread = None
    expect(len([c for c in m.all_calls if c[0] == 'opendir']) <= opened + 1 and KEPT not in m.fs, 'Standby stops the player: the walk stops too')
    m.tick(3); expect(m.thread is not None, 'awake with the page still there: it starts again')
    m.destroy()
    m = Card(); m.card_mounted = False; m.page('lvstorage_open', walk=False)
    expect([x[0] for x in m.cards()] == ['msg_nottf'] and m.thread is None, f'without a card it says so ({m.cards()})')
    m.card_mounted = True; m.tick(60); expect(m.cards()[1][0] == 'Calculating…' and m.thread and m.thread[0] == PSYMS['sto_main'], f'the card is put in: it is walked ({m.cards()}, {m.thread})')
    m.run(); m.settle(); expect(m.cards()[1][0] == 'Music', f'and the rows come ({m.cards()})')
    m.card_mounted = False; m.tick(60); expect([x[0] for x in m.cards()] == ['msg_nottf'], 'taken out: it says so')
    m.thread = None; m.card_mounted = True; m.tick(60); expect(m.cards()[1][0] == 'Music' and m.thread is None, 'the same card again: its kept result'); m.destroy()
    m = Card(); tree, m.listing[CARD] = m.listing[CARD], []; m.card_mounted = False; m.page('lvfiles_open', CARD, walk=False); expect(m.names() == [], 'Files without a card')
    m.listing[CARD] = tree; m.card_mounted = True; m.tick(60); expect('Music' in m.names() and m.head()[1].endswith('700 MB free'), f'and with it ({m.names()}, {m.head()})'); m.destroy()


def level_tests(ctx):
    """The levels: folders first, second lines, orders, hidden names, the way in and back."""
    expect = ctx.expect
    m = Card(); r = m.page('lvfiles_open', CARD)
    expect(r == 0 and m.head() == ['Files', 'microSD Card · 700 MB free'], f'the top: its name and the free space ({m.head()})')
    expect(m.names() == ['Audiobooks', 'Music', 'Podcasts', 'Loose.mp3', 'update.bin'], f'folders first, no hidden names ({m.names()})')
    rows = {r[0]: r for r in m.rows()}
    expect(rows['Podcasts'][1] == '50.2 MB · 1 item' and rows['update.bin'][1].startswith('28.0 MB · '), f'the second lines ({rows})')
    expect([rows[n][2] for n in ('Music', 'Loose.mp3', 'update.bin')] == ['pod_ic_folders', 'fo_ic_file', 'fi_ic_file'], 'and the glyphs')
    m.tap('Music'); expect(m.head() == ['Music', 'microSD Card'] and m.names() == ['Bruno Mars'], f'a folder is entered ({m.head()})')
    m.tap('Bruno Mars'); m.tap('Doo-Wops')
    expect(m.head() == ['Doo-Wops', 'Music / Bruno Mars'], f'the line has the way ({m.head()})')
    byname = ['Artwork', '01 Grenade.flac', '02 Just the Way.flac', '03 Our First Time.flac', 'cover.jpg', 'data.bin', 'rip.log']
    expect(m.names() == byname, f'by name ({m.names()})')
    m.card('Size'); expect(m.names() == ['Artwork', '03 Our First Time.flac', '01 Grenade.flac', '02 Just the Way.flac', 'cover.jpg', 'data.bin', 'rip.log'], f'by size, the largest first ({m.names()})')
    m.card('Size'); expect(m.names()[1:4] == ['rip.log', 'data.bin', 'cover.jpg'] and m.names()[0] == 'Artwork', 'again: the smallest first, folders still on top')
    m.card('Date Modified'); expect(m.names()[1] == '01 Grenade.flac' and m.names()[-1] == 'data.bin', f'by date, the newest first ({m.names()})')
    m.card('Name'); m.card('Show Hidden Files'); expect('.hidden.txt' in m.names() and len(m.names()) == 8, 'hidden names on ask')
    m.card('Show Hidden Files')
    m.back(); m.back(); expect(m.head()[0] == 'Music', 'Back goes up a level'); m.back(); expect(m.head()[0] == 'Files', 'to the top')
    m.destroy()
    m.page('lvfiles_open', CARD + '/Podcasts', walk=False); expect(m.head()[0] == 'Podcasts' and m.names() == ['Show'], 'opened at a folder')
    m.all_calls.clear(); m.back(); expect(any(c[0] in ('navigator_back', 'window_close', 'window_close_force') for c in m.all_calls), 'Back there leaves the page')
    m.destroy()


def open_tests(ctx):
    """A tap: a song plays with its folder in the order shown, texts and pictures are shown, the rest has its sheet."""
    expect = ctx.expect
    m = Card(); m.page('lvfiles_open', ALBUM)
    m.tap('02 Just the Way.flac')
    q = [m.read_cstr(m.word(r + O['REC_PATH'])).rsplit('/', 1)[1] for r in m.played[0]] if m.played else None
    expect(q == ['01 Grenade.flac', '02 Just the Way.flac', '03 Our First Time.flac'] and m.played[1] == 1, f'the folder is the queue, as shown, from that song ({q})')
    m.destroy()
    m = Card(); m.contents[ALBUM + '/rip.log'] = b'\xef\xbb\xbfline one\nline two'; m.present.add(ALBUM + '/rip.log'); m.files[ALBUM + '/rip.log'] = 20
    m.page('lvfiles_open', ALBUM); m.tap('rip.log')
    expect(m.texts == [['rip.log', 'line one\nline two']], f'a text is read, without its byte order mark ({m.texts})')
    m.contents[ALBUM + '/rip.log'] = 'é'.encode() * 9000; m.tap('rip.log')
    expect(m.texts[-1][1].endswith('é\n…') and len(m.texts[-1][1]) < 8300, f'a long one is cut at a character ({m.texts[-1][1][-4:]!r})')
    m.picture(ALBUM + '/cover.jpg', 600, 400); m.tap('cover.jpg')
    expect(m.model and m.word(m.model + 16) == 2 and not m.toasts, f'a picture has a page of its own ({m.model and m.word(m.model + 16)}, {m.toasts})'); m.destroy()
    m = Card(); m.page('lvfiles_open', ALBUM); m.picture(ALBUM + '/cover.jpg', 4000, 3000); m.tap('cover.jpg')
    expect(m.toasts == ["This picture can't be shown"] and m.head()[0] == 'Doo-Wops', f'one too large for the memory is refused ({m.toasts})')
    m.contents[ALBUM + '/data.bin'] = b'key=1\n'; m.files[ALBUM + '/data.bin'] = 6
    m.tap('data.bin'); m.tick(20); expect(L.menu(m) == ['View as Text', 'Get Info', 'Move', 'Rename', 'Delete'], f'any other file has its sheet ({L.menu(m)})')
    L.pick(m, 'View as Text'); m.tick(40); expect(m.texts == [['data.bin', 'key=1\n']], f'and is shown when it is a text ({m.texts})')
    m.contents[ALBUM + '/data.bin'] = b'QU1\0\1\2'; m.sheet('data.bin', 'View as Text')
    expect(m.toasts[-1] == 'Not a text file' and len(m.texts) == 1, f'not when it is none ({m.toasts})')
    for bom, enc in ((b'\xff\xfe', 'utf-16-le'), (b'\xfe\xff', 'utf-16-be')):
        m.contents[ALBUM + '/rip.log'] = bom + 'Ripper é 音 𝄞'.encode(enc); m.files[ALBUM + '/rip.log'] = 40; m.tap('rip.log')
        expect(m.texts[-1] == ['rip.log', 'Ripper é 音 𝄞'], f'a UTF-16 text ({enc}, {m.texts[-1]})')
    m.destroy()
    m = Card(); m.page('lvfiles_open', ALBUM); m.hold('01 Grenade.flac'); m.tick(20)
    expect(L.menu(m) == ['Play', 'Get Info', 'Move', 'Rename', 'Delete'], f"a song's sheet ({L.menu(m)})")
    L.pick(m, 'Get Info'); m.tick(40); expect(m.infos == [ALBUM + '/01 Grenade.flac'], "a song's Get Info is the one it has elsewhere")
    m.sheet('Artwork', 'Get Info'); m.settle()
    rows = m.cards(); expect(rows[0][1] == 'Artwork' and rows[2][2] == '9.0 MB' and rows[3] == ('Items', '', '2') and rows[-1][1] == 'SD:/Music/Bruno Mars/Doo-Wops/Artwork', f"a folder's ({rows})")
    m.destroy()


def delete_tests(ctx):
    """Delete: asked first, on a thread, the library's rows with it; never what plays or the player's own data."""
    expect = ctx.expect
    m = Card(); m.page('lvfiles_open', ALBUM); m.thread = None; m.yes = 0
    m.sheet('cover.jpg', 'Delete'); expect(m.asked_yes == ['msg_delfile'] and m.thread is None and 'cover.jpg' in m.names(), 'No: nothing happens')
    m.yes = 1; m.sheet('01 Grenade.flac', 'Delete'); th = m.run(); m.tick(3); m.run(); m.settle()
    expect(th and th[0] == PSYMS['lvfd_main'] and '01 Grenade.flac' not in m.names() and m.toasts[-1] == 'msg_delfilesuccess', f'Yes: the file goes ({m.names()}, {m.toasts})')
    expect(m.sql() == [f"delete from songtable where fileurl='{ALBUM}/01 Grenade.flac'"] and m.u.mem_read(pod.DATA['DELETE_FLAG'][0], 1) == b'\1', f'and its row of the library ({m.sql()})')
    m.back(); m.destroy()
    m = Card({"It's": {'a.mp3': MB, 'sub': {'b.txt': KB}}, 'x.mp3': MB, 'y.txt': KB}); m.page('lvfiles_open', CARD)
    m.card('Select'); m.tap("It's"); m.tap('x.mp3'); m.tap_at(190, 420); m.tick(5); th = m.run(); m.tick(3); m.run(); m.settle()
    expect(m.names() == ['y.txt'] and m.asked_yes == ['Delete folder and everything in it?'], f'the marked ones, a folder with all in it ({m.names()}, {m.asked_yes})')
    expect(m.sql() == [f"delete from songtable where (fileurl>='{CARD}/It''s/' and fileurl<'{CARD}/It''s0') or fileurl='{CARD}/x.mp3'"], f'one statement for them ({m.sql()})')
    m.destroy()
    m = Card(); m.page('lvfiles_open', ALBUM); m.thread = None; m.yes = 0; m.card('Select'); m.tap('Artwork'); m.tap('rip.log')
    marks = lambda: [m.call(PSYMS['lvfi_mark'], a0=i, count=200000) for i in range(m.count())]
    expect(marks() == [1, 0, 0, 0, 0, 0, 1], f'marks above and below the screen ({marks()})')
    m.tap('rip.log'); m.tap_at(190, 420); m.tick(5)
    expect(marks() == [1] + [0] * 6 and len(m.asked_yes) == 1 and m.thread is None, f'a second tap takes the mark off; No keeps the rest ({m.asked_yes})'); m.destroy()
    m = Card(); m.setword(pod.DATA['PLAY_QUEUE'][0], m.new_deque(m.dir_rows[ALBUM])); m.play_pos = 0; m.page('lvfiles_open', CARD + '/Music'); m.thread = None
    m.sheet('Bruno Mars', 'Delete'); expect(m.toasts == ['This file is playing'] and not m.asked_yes and m.thread is None, f'not the folder of the song that plays ({m.toasts})')
    m.destroy()
    m = Card(); m.page('lvfiles_open', CARD); m.card('Show Hidden Files'); m.hold('.m1plus'); m.tick(20)
    expect(L.menu(m) == ['Get Info'], f"the player's own folder cannot be deleted ({L.menu(m)})")
    L.pick(m, 'Get Info'); m.settle(); m.destroy(); m.page('lvfiles_open', CARD + '/.m1plus', walk=False); m.hold('covers'); m.tick(20)
    expect(L.menu(m) == ['Get Info'], 'nor what is in it'); m.destroy()


def U(s): return s.encode().decode('latin-1')   # a path as the harness reads it from the player's memory
TABLES = ('songtable', 'playlist', 'myfav', 'recentplay', 'oftenplay')


def tables(sql, paths):
    """What those paths are in every table once the statements have run on a real SQLite: {table: [(fileurl, filename)]}."""
    db = sqlite3.connect(':memory:'); db.isolation_level = None
    for t in TABLES:
        db.execute(f'create table {t}(id INTEGER PRIMARY KEY, filename, fileurl)')
        for p in paths: db.execute(f'insert into {t}(filename, fileurl) values(?, ?)', (p.rsplit('/', 1)[1], p))
    for q in sql: db.executescript(q.encode('latin-1').decode())
    return {t: db.execute(f'select fileurl, filename from {t} order by id').fetchall() for t in TABLES}


def pin(kind, path, name, start=''): return f"{kind}\t{fnv(path):08x}\t{'00000000' if kind == 'f' else '00000007'}\t" + '00000000\t' * 3 + f'{name}\t{start}{path}\n'


def fnv(s, h=2166136261):
    for c in s.encode(): h = (h ^ c) * 16777619 & 0xffffffff
    return h


def pins_of(m): return [tuple(l.split('\t')[i] for i in (0, 1, 6, 7)) for l in m.fs[PINS].decode().splitlines()[1:]]


PINS = CARD + '/.m1plus/home-pins'
CANCEL, HERE = (85, 420), (205, 420)   # the words of the bar while a target is chosen


def move_tests(ctx):
    """Move: the levels show folders alone, nothing is replaced, and the tables and pins that keep a path follow."""
    expect = ctx.expect
    tree = {"It's": {U('é'): {'a.mp3': MB, 'b.mp3': MB, 'a.lrc': KB}, U('été'): {'c.mp3': MB}}, 'To': {'b.mp3': MB, 'Deep': {}}, '.m1plus': {'x': KB}, 'z.txt': KB}
    A, OLD = CARD + "/It's/é", [CARD + "/It's/é/a.mp3", CARD + "/It's/é/b.mp3", CARD + "/It's/été/c.mp3", CARD + '/To/b.mp3']
    m = Card(tree); m.fs[PINS] = ('M1P1\n' + pin('s', OLD[0], 'A song') + pin('f', A, 'é') + pin('s', OLD[2], 'C')).encode(); m.page('lvfiles_open', A); m.thread = None
    m.sheet('a.mp3', 'Move')
    expect(m.head() == ['é', 'Move a.mp3'] and m.names() == [], f'the page asks where to, where the file is ({m.head()}, {m.names()})')
    m.tap_at(*HERE); m.tick(5); expect(m.thread is None and m.head()[1] == 'Move a.mp3', 'it is there already: Move Here is off')
    m.back(); m.back(); expect(m.names() == ["It's", 'To'] and m.head()[0] == 'Files', f'up to the top, folders alone ({m.names()})')
    m.tap('To'); expect(m.names() == ['Deep'], 'and down'); m.tap('Deep'); m.tap_at(*HERE); m.tick(5); th = m.run(); m.tick(3); m.run(); m.settle()
    new = CARD + '/To/Deep/a.mp3'
    expect(th and th[0] == PSYMS['lvfd_main'] and new in m.present and U(OLD[0]) not in m.present and m.toasts[-1] == 'Moved', f'moved on a thread ({m.toasts})')
    expect(m.head() == ['é', "It's"] and m.names() == ['a.lrc', 'b.mp3'], f'and the page is back where it was ({m.head()}, {m.names()})')
    got = tables(m.sql(), OLD); expect(len(m.sql()) == 1 and all(got[t] == [(new, 'a.mp3')] + [(p, p.rsplit('/', 1)[1]) for p in OLD[1:]] for t in TABLES), f'every table has the new path, in one call ({got})')
    expect(pins_of(m) == [('s', f'{fnv(new):08x}', 'A song', new), ('f', f'{fnv(A):08x}', 'é', A), ('s', f'{fnv(OLD[2]):08x}', 'C', OLD[2])], f'the pin of the song too ({pins_of(m)})')
    # a name that is there already: nothing moves, another folder can be taken
    m.all_calls.clear(); m.card('Select'); m.tap('a.lrc'); m.tap('b.mp3'); m.tap_at(130, 420); m.tick(5); m.settle(); expect(m.head()[1] == 'Move 2 items', f'the marked ones ({m.head()})')
    m.back(); m.back(); m.tap('To'); m.tap_at(*HERE); m.tick(5); m.run(); m.tick(3); m.settle()
    expect(m.toasts[-1] == 'Name already in use' and U(A) + '/a.lrc' in m.present and U(OLD[1]) in m.present and not m.sql() and m.head() == ['To', 'Move 2 items'], f'one is there already: none moves ({m.toasts}, {m.head()})')
    m.tap_at(*CANCEL); m.tick(5); m.settle(); expect(m.head() == ['é', "It's"] and m.names() == ['a.lrc', 'b.mp3'], f'Cancel: back ({m.head()})')
    m.destroy()
    # a folder: not into itself, with all in it
    m = Card(tree); m.fs[PINS] = ('M1P1\n' + pin('f', CARD + "/It's", "It's") + pin('s', OLD[2], 'C')).encode(); m.page('lvfiles_open', CARD); m.thread = None; m.card('Show Hidden Files'); m.sheet("It's", 'Move')
    expect(m.names() == ['To'], f"neither the folder itself nor the player's own is a target ({m.names()})")
    m.tap('To'); m.tap_at(*HERE); m.tick(5); m.run(); m.tick(3); m.run(); m.settle()
    got = tables(m.sql(), OLD); to = [p.replace(CARD, CARD + '/To') for p in OLD[:3]]
    expect(all([x[0] for x in got[t]] == to + OLD[3:] for t in TABLES) and U(CARD + "/To/It's/é/a.mp3") in m.present, f'all in it follow ({got})')
    expect([p[3] for p in pins_of(m)] == [CARD + "/To/It's", to[2]], f'and the pins ({pins_of(m)})'); m.card('Show Hidden Files'); m.destroy()
    # a card that refuses one: the others are moved, and only they follow
    m = Card(tree); m.page('lvfiles_open', A); m.thread = None; m.fail.add(('rename', CARD + '/To/Deep/a.mp3')); m.card('Select'); m.tap('a.mp3'); m.tap('b.mp3'); m.tap_at(130, 420); m.tick(5); m.settle()
    m.back(); m.back(); m.tap('To'); m.tap('Deep'); m.tap_at(*HERE); m.tick(5); m.run(); m.tick(3); m.run(); m.settle()
    got = tables(m.sql(), OLD); expect(m.toasts[-1] == "Can't move everything" and [x[0] for x in got['playlist']] == [OLD[0], CARD + '/To/Deep/b.mp3'] + OLD[2:], f'one is refused ({m.toasts}, {got["playlist"]})'); m.destroy()


def stay_tests(ctx):
    """What does not move: the file that plays, the folders whose place is their meaning, the player's own."""
    expect = ctx.expect
    m = Card(); m.page('lvfiles_open', CARD); m.thread = None
    for word in ('Move', 'Rename'):
        m.sheet('Podcasts', word); expect(m.toasts[-1] == "This folder can't be moved or renamed" and m.typed is None and m.head()[1] != 'Move Podcasts', f'{word}: not Podcasts ({m.toasts})')
    m.setword(pod.DATA['PLAY_QUEUE'][0], m.new_deque(m.dir_rows[ALBUM])); m.play_pos = 0
    for word in ('Move', 'Rename'):
        m.sheet('Music', word); expect(m.toasts[-1] == 'This file is playing' and m.typed is None and 'Move' not in m.head()[1], f'{word}: not the folder of the song that plays')
    m.destroy()
    m = Card(); m.contents[CARD + '/.m1plus/queue'] = b'a\n'; m.listing[CARD + '/.m1plus'].append(('queue', 8)); m.mtimes[CARD + '/.m1plus/queue'] = (NOW, 2, 0); m.files[CARD + '/.m1plus/queue'] = 2
    m.page('lvfiles_open', CARD + '/.m1plus'); m.tap('queue'); m.tick(20); expect(L.menu(m) == ['View as Text', 'Get Info'], f"the player's own can be looked at ({L.menu(m)})")
    L.pick(m, 'View as Text'); m.tick(40); expect(m.texts == [['queue', 'a\n']], 'as text'); m.tap_at(237, 25); m.tick(20)
    expect('New Folder' not in L.menu(m) and 'Select' not in L.menu(m) and 'Show Hidden Files' in L.menu(m), f'nothing is made there ({L.menu(m)})'); m.destroy()


def rename_tests(ctx):
    """Rename and New Folder: the extension stays, names the card refuses, another case, what follows."""
    expect = ctx.expect
    X, Y = ALBUM + '/01 Grenade.flac', ALBUM + "/01 It's.flac"
    m = Card(); m.fs[PINS] = ('M1P1\n' + pin('s', X, 'Grenade') + pin('f', ALBUM, 'Doo-Wops')).encode(); m.page('lvfiles_open', ALBUM)
    m.sheet('01 Grenade.flac', 'Rename'); expect(m.typed == ('Rename', '01 Grenade', 250), f'the keyboard has the name without its extension ({m.typed})')
    m.named("01 It's"); expect("01 It's.flac" in m.names() and Y in m.present and X not in m.present, f'renamed ({m.names()})')
    got = tables(m.sql(), [X, ALBUM + '/02 Just the Way.flac']); expect(all(got[t] == [(Y, "01 It's.flac"), (ALBUM + '/02 Just the Way.flac', '02 Just the Way.flac')] for t in TABLES), f'the tables have its path and name ({got})')
    expect(pins_of(m)[0][1:] == (f'{fnv(Y):08x}', 'Grenade', Y), f'and its pin ({pins_of(m)})')
    m.all_calls.clear(); n = len(m.toasts)
    for name, bad in (('Artwork', 'dot.'), ('rip.log', 'a/b'), ('rip.log', 'what?'), ('rip.log', '.gone'), ('rip.log', 'x' * 252)): m.sheet(name, 'Rename'); m.named(bad)
    expect(m.toasts[n:] == ["This name can't be used"] * 5 and ALBUM + '/Artwork' in m.present and ALBUM + '/rip.log' in m.present, f'names the card would not take ({m.toasts[n:]})')
    m.sheet('cover.jpg', 'Rename'); m.present.add(ALBUM + '/data.jpg'); m.named('data'); expect(m.toasts[-1] == 'Name already in use' and ALBUM + '/cover.jpg' in m.present, 'a name that is taken')
    n = len(m.toasts); m.sheet('cover.jpg', 'Rename'); m.named('Cover'); expect('Cover.jpg' in m.names() and 'cover.jpg' not in m.names() and len(m.toasts) == n, f'only another case ({m.names()}, {m.toasts[n:]})')
    m.destroy(); m.page('lvfiles_open', ALBUM); m.sheet('Artwork', 'Rename'); expect(m.typed[1] == 'Artwork', 'a folder has its whole name'); m.named('Scans v1.2'); expect('Scans v1.2' in m.names() and ALBUM + '/Scans v1.2/back.jpg' in m.present, f'({m.names()})')
    expect(not [q for q in m.sql() if 'Artwork' in q and 'filename=' in q], 'a folder has no file name in the tables')
    m.card('New Folder'); expect(m.typed[0] == 'New Folder' and m.typed[1] == '', f'New Folder asks for a name ({m.typed})'); m.named('Bonus'); expect('Bonus' in m.names() and ALBUM + '/Bonus' in m.dirs, f'and makes it ({m.names()})')
    m.card('New Folder'); m.named('Bonus'); expect(m.toasts[-1] == 'Name already in use', 'one time'); m.destroy()
    m = Card(); m.fs[PINS] = ('M1P1\n' + pin('f', ALBUM, 'Doo-Wops')).encode(); m.page('lvfiles_open', ALBUM.rsplit('/', 1)[0]); m.sheet('Doo-Wops', 'Rename'); m.named('Live')
    new = ALBUM.replace('Doo-Wops', 'Live'); expect(pins_of(m) == [('f', f'{fnv(new):08x}', 'Live', new)], f'a pinned folder has its new name ({pins_of(m)})')
    got = tables(m.sql(), [X]); expect(got['myfav'] == [(X.replace('Doo-Wops', 'Live'), '01 Grenade.flac')], f'its songs follow ({got["myfav"]})')
    m.destroy()
    m = Card(); m.page('lvfiles_open', ALBUM); m.thread = None; m.sheet('rip.log', 'Move'); m.tap_at(250, 25); expect(m.typed and m.typed[0] == 'New Folder', 'New Folder while a target is chosen'); m.named('Logs')
    expect(m.names() == ['Artwork', 'Logs'], f'it can be entered ({m.names()})'); m.tap('Logs'); m.tap_at(*HERE); m.tick(5); m.run(); m.tick(3); m.run(); m.settle(); expect(ALBUM + '/Logs/rip.log' in m.present and not m.sql(), 'and takes the file; a text is in no table')
    m.destroy()
    m = Card(); del m.handlers[PSYMS['lvkb_prompt_open']]; m.page('lvfiles_open', ALBUM); over = L.LVS.OVER; m.windows['m1plus_lvgl'] = over   # the keyboard's window, over the page's
    m.sheet('01 Grenade.flac', 'Rename'); m.top_main = over; m.settle(); m.tap_at(34, 333); m.settle(); m.tap_at(281, 25)
    fn, cx = m.bound[(over, O['EVT_DESTROY'])]; m.call(fn, a0=cx, a1=0, count=BIG); m.top_main = L.WIN; m.tick(40); m.run(); m.settle()   # what navigator_back does
    expect('01 Grenadea.flac' in m.names() and m.head()[0] == 'Doo-Wops', f'with the keyboard itself: a letter, Done, and the list has it ({m.names()}, {m.toasts})'); m.destroy()


def order_tests(ctx):
    """A walk that ends under an open sheet: the sheet's item stays the one that was held, and the order waits for the sheet."""
    expect = ctx.expect
    for word in ('Delete', 'Rename', 'Move'):
        m = Card({'A': {'a.txt': MB}, 'B': {'b.txt': 9 * MB}}); m.page('lvfiles_open', CARD, walk=False); walk, m.thread = m.thread, None
        m.card('Size'); expect(m.names() == ['A', 'B'], f'no sizes yet: by name ({m.names()})')
        m.hold('A'); m.tick(20); m.call(walk[0], a0=walk[1], count=BIG); m.tick(5); expect(m.names() == ['A', 'B'] and m.rows()[1][1].startswith('9.0 MB'), f'the sizes come under the sheet, the rows stay ({m.rows()})')
        if word == 'Move': m.call(PSYMS['lvfi_order'], count=BIG)   # even when the rows have changed under it
        L.pick(m, word); m.tick(5)
        if word == 'Rename': expect(m.typed and m.typed[1] == 'A', f'Rename has the held one ({m.typed})')
        elif word == 'Move': expect(m.head()[1] == 'Move A', f'Move has the held one ({m.head()})')
        else: m.run(); m.tick(3); m.settle(); expect(CARD + '/A' not in m.present and CARD + '/B/b.txt' in m.present, f'Delete takes the held one ({m.names()})')
        if word == 'Rename': m.tick(40); expect(m.names() == ['B', 'A'], f'the sheet closed: the order follows ({m.names()})')
        m.destroy()
    m = Card({'A': {'a.txt': MB}, 'B': {'b.txt': 9 * MB}}); m.page('lvfiles_open', CARD, walk=False); walk, m.thread = m.thread, None
    m.card('Size'); m.card('Select'); m.tap('A'); m.call(walk[0], a0=walk[1], count=BIG); m.tick(40)
    marks = [m.call(PSYMS['lvfi_mark'], a0=i, count=200000) for i in range(2)]
    expect(m.names() == ['A', 'B'] and marks == [1, 0] and m.rows()[1][1].startswith('9.0 MB'), f'the sizes come while rows are marked: they stay ({m.rows()}, {marks})')
    m.back(); m.tick(10); expect(m.names() == ['B', 'A'], f'the marks gone: the order follows ({m.names()})'); m.destroy()
    m = Card({'A': {'a.txt': MB}, 'B': {'b.txt': 9 * MB}}); m.page('lvfiles_open', CARD, walk=False); walk, m.thread = m.thread, None
    m.card('Size'); m.windows['m1plus_lvgl'] = over = 0x24310000; m.sheet('A', 'Get Info'); m.top_main = over; m.tick(30); m.call(walk[0], a0=walk[1], count=BIG); m.tick(5); expect(('Size', '1.0 MB') in [(r[0], r[2]) for r in m.cards()], f'Get Info has the size once the walk ends ({m.cards()})')
    fn, cx = m.bound[(over, O['EVT_DESTROY'])]; m.call(fn, a0=cx, a1=0, count=BIG); m.top_main = L.WIN; m.tick(40)   # Back
    expect(m.names() == ['B', 'A'] and m.rows()[0][1].startswith('9.0 MB'), f'and the level has the sizes and the order after it ({m.rows()})'); m.destroy()


def gone_tests(ctx):
    """The card is taken out while something is asked or runs: nothing is written to its mount point, and the library keeps its rows."""
    expect = ctx.expect
    wrote = []
    def card(at=ALBUM):
        m = Card(); hook = m._hook
        def seen(u, address, size, x):
            n = m.handlers.get(address, '')
            if n in ('mkdir', 'rename', 'unlink', 'rmdir') and not m.card_mounted: wrote.append((n, m.read_cstr(u.reg_read(UC_MIPS_REG_A0))))
            hook(u, address, size, x)
        m._hook = seen; m.page('lvfiles_open', at); m.thread = None; wrote.clear(); return m
    m = card(); m.card('New Folder'); m.card_mounted = False; m.named('Bonus'); expect(m.toasts == ['msg_nottf'] and not wrote and ALBUM + '/Bonus' not in m.dirs, f'New Folder ({m.toasts}, {wrote})'); m.destroy()
    m = card(); m.sheet('rip.log', 'Rename'); m.card_mounted = False; m.named('log'); expect(m.toasts == ['msg_nottf'] and not wrote and not m.sql(), f'Rename ({m.toasts}, {wrote})'); m.destroy()
    m = card(); m.sheet('rip.log', 'Move'); m.back(); m.card_mounted = False; m.tap_at(*HERE); m.tick(5); expect('Move' not in m.head()[1] and m.names() == [] and m.thread is None and not wrote, f'Move ({m.head()}, {wrote})'); m.destroy()
    m = card(); m.card_mounted = False; m.tick(60); expect(m.names() == [], f'the level is empty ({m.names()})'); m.destroy()
    m = card(); m.on_ask = lambda: setattr(m, 'card_mounted', False); m.sheet('Artwork', 'Delete'); expect(m.asked_yes and m.toasts == ['msg_nottf'] and m.thread is None and not wrote, f'Delete ({m.toasts}, {wrote})'); m.destroy()
    m = card(ALBUM.rsplit('/', 1)[0]); m.sheet('Doo-Wops', 'Delete'); m.card_mounted = False; m.listing.clear(); m.present.clear(); m.run(); m.tick(3); m.settle()
    expect(m.toasts[-1:] == ['msg_delfilefailed'] and not m.sql() and not wrote, f'taken out once Delete runs: the songs stay in the library ({m.toasts}, {m.sql()}, {wrote})'); m.destroy()
    # one the card refuses, among others; a folder that cannot be read, far down
    m = Card({'x.mp3': MB, 'y.mp3': MB}); m.page('lvfiles_open', CARD); m.fail.add(('unlink', CARD + '/x.mp3')); m.card('Select'); m.tap('x.mp3'); m.tap('y.mp3'); m.tap_at(190, 420); m.tick(5); m.run(); m.tick(3); m.settle()
    expect(m.sql() == [f"delete from songtable where fileurl='{CARD}/y.mp3'"] and m.toasts[-1] == 'msg_delfilefailed', f'only what was deleted leaves the library ({m.sql()})'); m.destroy()
    m = Card({'1': {'2': {'3': {'4': {'a.mp3': MB}, 'b.mp3': MB}, 'c.mp3': MB}}}); m.page('lvfiles_open', CARD); m.fail.add(('opendir', CARD + '/1/2/3/4')); m.all_calls.clear(); m.sheet('1', 'Delete'); m.run()
    n = len([c for c in m.all_calls if c[0] == 'opendir']); expect(n <= 16 and CARD + '/1/2/3/b.mp3' not in m.present and CARD + '/1/2/c.mp3' not in m.present, f'one that cannot be read is not tried over and over ({n})'); m.tick(3); m.settle()
    expect(not m.sql(), 'a folder that is still there keeps its rows'); m.destroy()


def kept_tests(ctx):
    """The kept result after a change in Files, and the folder of a kind as the card names it."""
    expect = ctx.expect
    m = Card(); m.page('lvfiles_open', ALBUM); expect(KEPT in m.fs, 'the walk is kept'); m.thread = None
    m.sheet('Artwork', 'Rename'); m.call(m.done, a0=m.cstr('Scans'), count=BIG); m.tick(3); expect(KEPT not in m.fs and m.thread, 'a new name: no longer'); m.destroy()   # before the new walk ends
    m.run(); expect(KEPT not in m.fs, 'nor by the walk that was cut short'); m.page('lvfiles_open', ALBUM)
    rows = {r[0]: r[1] for r in m.rows()}; expect(rows.get('Scans') == '9.0 MB · 2 items' and KEPT in m.fs, f'the next page walks the card: the folder has its size ({rows})'); m.destroy()
    m = Card({'music': {'a.mp3': MB, 'b.mp3': MB}}); m.page('lvstorage_open')
    for d in (m.listing, m.mtimes, m.dir_rows): d.update({p.replace('/music', '/Music'): v for p, v in list(d.items()) if '/music' in p})   # what the card's file system does
    m.listing[CARD] = [('.', 4), ('..', 4), ('music', 4)]
    m.tap_at(150, 190); m.tick(40); m.settle(); expect(m.head()[0] == 'music', f"Music opens the card's own name for it ({m.head()})")
    m.sheet('a.mp3', 'Rename'); m.named('c'); got = tables(m.sql(), [CARD + '/music/a.mp3']); expect(all(got[t] == [(CARD + '/music/c.mp3', 'c.mp3')] for t in TABLES), f'and the library follows ({got})'); m.destroy()


def swap_tests(ctx):
    """Another card with the same names: what was marked, asked or about to move on the first one is not done to it."""
    expect = ctx.expect
    OTHER = {'Music': {'mine.mp3': MB}, 'To': {}, 'z.txt': KB}
    def card(at=CARD):
        m = Card(); hook = m._hook; m.wrote = []
        def seen(u, address, size, x):
            n = m.handlers.get(address, '')
            if n in ('mkdir', 'rename', 'unlink', 'rmdir') and m.read_cstr(u.reg_read(UC_MIPS_REG_A0)) != KEPT: m.wrote.append(n)
            hook(u, address, size, x)
        m._hook = seen; m.page('lvfiles_open', at); m.thread = None; m.wrote.clear(); return m
    m = card(); m.on_ask = lambda: m.swap(OTHER); m.sheet('Music', 'Delete'); expect(m.toasts == ['The card was changed'] and not m.wrote and CARD + '/Music/mine.mp3' in m.present, f'changed while it is asked ({m.toasts}, {m.wrote})')
    m.tick(60); m.settle(); expect(m.names() == ['Music', 'To', 'z.txt'], f'the new card is read ({m.names()})'); m.destroy()
    m = card(); m.card('Select'); m.tap('Music'); m.swap(OTHER); m.tap_at(190, 420); m.tick(60); m.settle()
    marks = [m.call(PSYMS['lvfi_mark'], a0=i, count=200000) for i in range(m.count())]
    expect(not m.asked_yes and not m.wrote and m.names() == ['Music', 'To', 'z.txt'] and 1 not in marks and m.head()[0] == 'Files', f'the marks go ({m.asked_yes}, {marks}, {m.head()})')
    m.tap_at(190, 420); m.tick(5); expect(not m.asked_yes and not m.wrote, f'and Delete with them ({m.asked_yes})'); m.destroy()
    m = card(); m.hold('Music'); m.tick(20); m.swap(OTHER); m.tick(60); expect(not m.call(PSYMS['lvm_up'], count=100000), 'an open sheet closes'); m.destroy()
    m = card(); m.sheet('Loose.mp3', 'Move'); m.tap('Music'); m.swap(OTHER); m.tick(60); m.settle(); expect(m.head()[0] == 'Files' and 'Move' not in m.head()[1] and 'z.txt' in m.names(), f'a move ends ({m.head()}, {m.names()})')
    m.tap_at(*HERE); m.tick(5); expect(not m.wrote and not any(t == PSYMS['lvfd_main'] for t in (m.thread or ())), f'nothing moves ({m.wrote})'); m.destroy()
    for word in ('Rename', 'New Folder'):
        m = card(); m.sheet('Music', word) if word == 'Rename' else m.card(word); m.swap(OTHER); m.named('New'); m.tick(60); expect(m.toasts == ['The card was changed'] and not m.wrote and 'z.txt' in m.names(), f'{word}: the answer was for the first card ({m.toasts}, {m.wrote}, {m.names()})'); m.destroy()
    m = card(ALBUM); m.swap(); m.tick(60); m.settle(); expect(m.head()[0] == 'Doo-Wops' and '01 Grenade.flac' in m.names(), f'the same card again: the page stays ({m.head()})')
    m.swap(OTHER); m.tick(60); m.settle(); expect(m.head()[0] == 'Files' and 'z.txt' in m.names(), f'one without the folder: its top ({m.head()})'); m.destroy()
    # while Delete runs: after the first file that goes, and after the only one of a folder
    for at, name, lost in ((ALBUM, 'Artwork', False), (ALBUM, 'Artwork', True), (CARD, 'Audiobooks', False), (CARD, 'Audiobooks', True)):
        m = card(at); hook = m._hook
        def gone(u, address, size, x):
            hook(u, address, size, x)
            if m.handlers.get(address) == 'unlink' and m.wrote == ['unlink']:
                if lost: m.card_mounted = False
                else: m.swap()
        m._hook = gone; m.sheet(name, 'Delete'); m.run(); expect(m.wrote == ['unlink'], f'{name}: nothing after the card has {"gone" if lost else "changed"} ({m.wrote})')
        m.tick(3); m.settle(); expect('msg_delfilefailed' in m.toasts and not m.sql(), f'and it says so ({m.toasts}, {m.sql()})'); m.destroy()


def unsure_tests(ctx):
    """A card that cannot be told from another can be looked at, and nothing is written to it."""
    expect = ctx.expect
    OTHER = {'Music': {'mine.mp3': MB}, 'To': {}, 'z.txt': KB}
    def card(at=CARD, sure=False):
        m = Card(); hook = m._hook; m.wrote = []
        if not sure: del m.mtimes[IN]
        def seen(u, address, size, x):
            n = m.handlers.get(address, '')
            if n in ('mkdir', 'rename', 'unlink', 'rmdir'): m.wrote.append(n)
            hook(u, address, size, x)
        m._hook = seen; m.page('lvfiles_open', at); m.thread = None; return m
    m = card(); expect('Music' in m.names() and dict((r[0], r[1]) for r in m.rows())['Music'].endswith('1 item') and KEPT not in m.fs, f'it is read and walked, the result not kept ({m.rows()})')
    m.on_ask = lambda: m.swap(OTHER, unsure=True); m.sheet('Music', 'Delete'); m.run(); m.tick(3)
    expect(not m.wrote and m.toasts == ["Can't write to the card"], f'Delete, and another card while it is asked ({m.toasts}, {m.wrote})'); m.destroy()
    for word in ('Rename', 'New Folder'):
        m = card(); m.sheet('Music', word) if word == 'Rename' else m.card(word)
        if m.typed: m.named('New')
        expect(not m.wrote and m.toasts == ["Can't write to the card"], f'{word} ({m.toasts}, {m.wrote})'); m.destroy()
    m = card(); m.sheet('Loose.mp3', 'Move'); expect(not m.wrote and m.toasts == ["Can't write to the card"] and 'Move' not in m.head()[1], f'Move ({m.toasts}, {m.head()})'); m.destroy()
    m = card(ALBUM, sure=True); hook = m._hook; m.wrote.clear()
    def lose(u, address, size, x):
        hook(u, address, size, x)
        if m.handlers.get(address) == 'unlink' and m.read_cstr(u.reg_read(UC_MIPS_REG_A0)) != KEPT: m.mtimes.pop(IN, None)
    m._hook = lose; m.sheet('Artwork', 'Delete'); m.wrote.clear(); m.run(); expect(m.wrote == ['unlink'], f'not to be told any more while Delete runs: it stops ({m.wrote})'); m.destroy()


def cache_tests(ctx):
    """The kept result of the card that was changed goes, before the first file does; that of the card that is in by then stays."""
    expect = ctx.expect
    OTHER = {'Music': {'mine.mp3': MB}}
    for word in ('Delete', 'Move'):
        m = Card(); m.page('lvfiles_open', CARD); m.thread = None; expect(KEPT in m.fs, 'the walk is kept')
        m.sheet('Loose.mp3', word)
        if word == 'Move': m.tap('Podcasts'); m.tap_at(*HERE); m.tick(5)
        expect(m.thread and m.thread[0] == PSYMS['lvfd_main'] and KEPT not in m.fs, f'{word} begins: it is gone, whenever the card is pulled ({m.thread}, {KEPT in m.fs})')
        m.swap(OTHER); m.fs[KEPT] = b'its own'; m.run(); m.tick(3)
        expect(m.fs.get(KEPT) == b'its own' and CARD + '/Music/mine.mp3' in m.present, f"{word} stopped by another card: that one's stays ({m.fs.get(KEPT)})"); m.destroy()


def check_tests(ctx):
    """Move looks for every new name first: a look that fails at any point leaves everything as it is. Delete tells when the library did not follow."""
    expect = ctx.expect
    tree = {'A': {'a.mp3': MB, 'b.mp3': 2 * MB}, 'To': {'b.mp3': 9 * MB}}
    def ready():
        m = Card(tree); m.page('lvfiles_open', CARD + '/A'); m.thread = None; m.card('Select'); m.tap('a.mp3'); m.tap('b.mp3'); m.tap_at(130, 420); m.tick(5); m.settle(); m.back(); m.tap('To'); m.tap_at(*HERE); m.tick(5); m.calls.clear(); return m
    for k in range(1, 9):
        m = ready(); seen = []
        def once(p):
            seen.append(p); (m.fail.add if len(seen) == k else m.fail.discard)(('statfs', p))
            if len(seen) == k: m.failed = p
            elif getattr(m, 'failed', None): m.fail.discard(('statfs', m.failed))
        m.on_statfs = once; m.run(); m.on_statfs = None; m.fail.clear()
        moved = [c for c in m.calls if c[0] == 'rename' and c[1].startswith(CARD + '/A')]
        expect(not moved and m.mtimes[CARD + '/To/b.mp3'][1] == 9 * MB and CARD + '/A/a.mp3' in m.present, f'the look {k} for the card fails: nothing moves ({moved})'); m.tick(3); m.settle(); expect(m.toasts[-1] != 'Moved', f'nor does it say so ({m.toasts})'); m.destroy()
    m = ready(); m.fail.add(('access', CARD + '/To/b.mp3')); m.run(); expect(CARD + '/A/a.mp3' in m.present and m.mtimes[CARD + '/To/b.mp3'][1] == 9 * MB, 'a name the card does not tell about is not free'); m.tick(3); m.settle(); expect(m.toasts[-1] == "Can't move everything", f'({m.toasts})'); m.destroy()
    m = Card(); m.page('lvfiles_open', ALBUM); m.db_ok = 0; m.sheet('01 Grenade.flac', 'Delete'); m.run(); m.tick(3); m.run(); m.settle()
    expect('01 Grenade.flac' not in m.names() and m.toasts[-1] == 'Update the library to remove the songs', f'deleted, but still in the library: it asks for an update ({m.toasts})'); m.destroy()


def fail_tests(ctx):
    """A walk that cannot start or read the card: nothing false is kept, it is tried again, and then the page says so."""
    expect = ctx.expect
    WAIT = 260   # ticks: more than STO_RETRY_MS
    for what in ('opendir', 'thread'):
        m = Card(); m.thread_ok = what != 'thread'; what == 'opendir' and m.fail.add(('opendir', CARD)); m.page('lvstorage_open'); expect(m.cards()[1][0] == 'Calculating…' and KEPT not in m.fs, f'{what}: nothing is known, nothing kept ({m.cards()})')
        m.thread_ok = True; m.fail.clear(); m.tick(WAIT); expect(m.run(), 'it is tried again'); m.settle(); expect(m.cards()[1][0] == 'Music' and KEPT in m.fs, f'and works ({m.cards()})'); m.destroy()
        m = Card(); m.thread_ok = what != 'thread'; what == 'opendir' and m.fail.add(('opendir', CARD)); m.page('lvstorage_open')
        for _ in range(4): m.tick(WAIT); m.run()
        m.settle(); expect(m.cards()[1][:2] == ("Can't read the card", 'Tap to Retry') and m.thread is None and KEPT not in m.fs, f'{what}: after some tries the page says so ({m.cards()})')
        m.thread_ok = True; m.fail.clear(); m.tap_at(150, 190); m.tick(3); expect(m.cards()[1][0] == 'Calculating…', f'a tap tries again ({m.cards()})'); m.run(); m.settle(); expect(m.cards()[1][0] == 'Music', f'({m.cards()})'); m.destroy()
    # with old numbers: they stay, and the page says that they could not be read again
    m = Card({'a.mp3': MB, 'b.txt': MB}); m.page('lvstorage_open'); m.destroy(); m.free_mb -= 100; m.fail.add(('opendir', CARD)); m.page('lvstorage_open')
    expect([r[0] for r in m.cards()[1:]] == ['Music', 'Other', '', 'Browse Files'], f'the old numbers while it is tried ({m.cards()})')
    for _ in range(4): m.tick(WAIT); m.run()
    m.settle(); expect(m.cards()[1][0] == 'Music' and m.cards()[3][:2] == ("Can't read the card", 'Tap to Retry') and m.thread is None, f'then the row below them ({m.cards()})')
    m.tap_at(150, 286); m.tick(3); expect(m.cards()[3][0] == 'Calculating…' and m.thread, f'a tap tries again ({m.cards()})'); m.run()
    for _ in range(4): m.tick(WAIT); m.run()
    m.settle(); expect(m.cards()[3][0] == "Can't read the card", f'in vain ({m.cards()})')
    m.fail.clear(); m.tap_at(150, 286); m.tick(3); m.run(); m.settle(); expect([r[0] for r in m.cards()[1:]] == ['Music', 'Other', '', 'Browse Files'] and KEPT in m.fs, f'and it works: the row goes ({m.cards()})'); m.destroy()
    m = Card(); m.fail.add(('opendir', CARD + '/Podcasts/Show')); m.page('lvstorage_open'); expect(m.cards()[1][0] == 'Music' and KEPT not in m.fs, f'one folder that cannot be read: the rest is shown, not kept ({m.cards()})'); m.destroy()
    m.page('lvfiles_open', CARD); rows = {r[0]: r[1] for r in m.rows()}; expect(' item' in rows['Music'] and 'item' not in rows['Podcasts'], f'and what it is in has no size ({rows})'); m.destroy()
    m.fail.clear(); m.thread = None; m.page('lvstorage_open', walk=False); expect(m.thread, 'the next page walks again'); m.run(); m.settle(); expect(KEPT in m.fs and ('Podcasts', '', '50.2 MB') in m.cards(), f'({m.cards()})'); m.destroy()
    m = Card(); m.read_error = True; m.page('lvstorage_open'); expect(KEPT not in m.fs and m.cards()[1][0] == 'Calculating…', f'a read that breaks off is not the end of the folder ({m.cards()})'); m.destroy()
    m = Card(); m.page('lvstorage_open', walk=False); th = m.thread; m.swap({'z.mp3': MB}); m.call(th[0], a0=th[1], count=BIG); m.thread = None; expect(KEPT not in m.fs, 'a walk is not kept on another card'); m.tick(WAIT); m.run(); m.settle(); expect(('Music', '', '1.0 MB') in m.cards(), f'which is walked itself ({m.cards()})'); m.destroy()


SECTIONS = [walk_tests, stop_tests, level_tests, open_tests, delete_tests, move_tests, stay_tests, rename_tests, order_tests, gone_tests, kept_tests, swap_tests, unsure_tests, cache_tests, check_tests, fail_tests]
