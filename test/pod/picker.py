"""The Add to Playlist picker's rules (patch/picker.c, docs/modules/picker.md), under a page of three playlists and Favorites that this module plays: it is opened over a page that owns the
stock list and copies the list and the marks, keeps the caller's browsing record through its own stock queries, says how many of the songs each list holds, cycles a row's mark, and commits
all changes in one Done (batch_add_file for adds, so_remove_ids for playlist removes, deleteMusicFromFav for Favourites removes) with one message. The page itself (patch/lvpick.c) is
tested in test/pod/lvgl.py."""
from harness import *   # noqa: F401,F403  (test/patch.py initialises the harness before loading a module)

PL = sibling('playlists')
CLS = 0xf001
NAV_TITLE, G_CLASS, CLASSINFO = pod.DATA['NAV_TITLE'][0], pod.DATA['G_CLASS_TYPE'][0], pod.DATA['CLASSINFO'][0]
SHOWLIST, SEL_VEC = pod.DATA['PDEQ_SHOWLIST'][0], pod.DATA['SEL_VEC'][0]
LISTS = [(1, 'Road Trip', [0, 1, 2, 3]), (2, 'Late Night', [1, 4]), (3, 'Focus', [5])]
FAV, ROAD, LATE, FOCUS = range(4)   # the rows
ROWS = [(-1, 'Favorites')] + [(i, name) for i, name, _ in LISTS]
META = '/mnt/data/m1plus/playlists-meta'
MARK = {0: 'off', 1: 'part', 2: 'on'}


class Page:
    """The caller (six songs in *pdeq_showlist, rows 1 and 3 marked) and the picker's page: per row how many of the songs it holds and what is asked for it (1 add, -1 remove)."""
    def __init__(self, stored=False, fav=False, sel=0b00001010, folder=None, rec=None, scan=True, page=0):
        m = self.m = PL.PM(LISTS)
        path = (lambda i: f'/mnt/mmc/m/{i}/1.flac') if stored else (lambda i: f'/mnt/mmc/s/{i}.flac')   # stored: the playlists hold them
        m.songs = [m.record(title=f'S{i}', path=path(i), rid=100 + i) for i in range(6)]
        if folder is not None: m.setword(m.songs[folder] + O['REC_TYPE'], 4)
        if fav: m.fav_rows = [('1.flac', path(i), f'S{i}') for i in (1, 3, 5)]
        m.class_lists[0xf00a] = []
        m.setword(SEL_VEC, m.alloc(8))
        m.sel = m.alloc(8); m.u.mem_write(m.sel, bytes([sel]))
        self.has, self.want = m.alloc(16), m.alloc(4)
        self.names = [m.cstr(n) for _, n in ROWS]
        self.fns, self.page, self.fail = {'pg_ref': m.alloc(16), 'pg_rescan': m.alloc(16)}, page, []
        for n, a in self.fns.items(): m.handlers[a] = n
        m.handlers[PSYMS['playlists_pick']] = 'pg_open'
        self.again, inner = [], m._hook

        def hook(u, address, size, _):
            name, a0, a1, a2 = m.handlers.get(address), *(u.reg_read(r) for r in (UC_MIPS_REG_A0, UC_MIPS_REG_A1, UC_MIPS_REG_A2))
            if name == 'toolsDeleteItemById' and a2 in self.fail: self.fail.remove(a2); ret = 0
            elif name == 'pg_open': m.calls.append(('pick',)); ret = self.page
            elif name == 'pg_rescan': self.again.append(a0); ret = 0
            elif name == 'pg_ref':
                m.u.mem_write(a1, struct.pack('<iIII', ROWS[a0][0], self.names[a0], self.has + 4 * a0, self.want + a0)); ret = 1
            else: return inner(u, address, size, _)
            u.reg_write(UC_MIPS_REG_V0, ret & 0xffffffff); u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))
        m._hook = hook
        self.browse()
        self.opened = self.open() if rec is None else self.call('picker_open_rec', CLS, rec and m.record(title='Playing', path=rec, rid=900))
        if scan and self.opened == 1:
            for i in range(len(ROWS)): self.scan(i)

    def call(self, fn, *a): return s32(self.m.call(PSYMS[fn], *a[:2], count=60000000, **dict(zip(('a2', 'a3'), a[2:]))))

    def browse(self):
        """The caller's list and browsing record."""
        m = self.m
        m.setword(SHOWLIST, m.new_deque(m.songs))
        m.u.mem_write(NAV_TITLE, b'Songs title\0'); m.setword(G_CLASS, CLS); m.setword(CLASSINFO, CLS); m.setword(CLASSINFO + 4, 77)

    def record_ok(self):
        m = self.m
        return m.word(G_CLASS) == CLS and m.read_cstr(NAV_TITLE) == 'Songs title' and m.word(CLASSINFO) == CLS and m.word(CLASSINFO + 4) == 77

    def open(self, count=6): return self.call('picker_open', CLS, count, self.m.sel)

    def scan(self, i):
        """How many of the songs row i holds, as the page asks."""
        if i == FAV: n = self.call('picker_in_fav')
        else:
            songs = self.m.playlist_songs[ROWS[i][0]]
            n = self.call('picker_in', self.m.new_deque(songs)) if songs else 0
        self.m.setword(self.has + 4 * i, n)

    def wants(self): return [struct.unpack('b', self.m.u.mem_read(self.want + i, 1))[0] for i in range(len(ROWS))]

    def marks(self): return [MARK[self.call('picker_state', self.m.word(self.has + 4 * i), w)] for i, w in enumerate(self.wants())]

    def tap(self, i, fresh=0): self.call('picker_flip', self.m.word(self.has + 4 * i), self.want + i, fresh)

    def done(self):
        """Done: (its answer, the calls); the rows it asks to be read again are."""
        self.again.clear()
        r, calls = self.call('picker_done', len(ROWS), self.fns['pg_ref'], self.fns['pg_rescan']), list(self.m.calls)
        for i in list(self.again): self.scan(i)
        return r, calls


def s32(v): return v - (1 << 32) if v >= 1 << 31 else v


adds = lambda calls: [c for c in calls if c[0] == 'batch_add_file']
said = lambda calls: [c[1] for c in calls if c[0] == 'toast']
gone = lambda calls: [c[3] for c in calls if c[0] == 'toolsDeleteItemById' and c[1] == 'playlist']


def open_tests(ctx):
    """Opening: the copies, the browsing record, and where it cannot open (-1, nothing left behind)."""
    expect = ctx.expect
    p = Page(); m = p.m
    expect(p.opened == 1 and p.record_ok(), 'picker_open opens the page (1); the browsing class, classinfo[0..1] and the navigation title are the caller\'s after the picker\'s own stock queries')
    expect(p.open() == -1, 'but not twice')
    m.setword(CLASSINFO + 4, 5); m.u.mem_write(NAV_TITLE, b'x\0')
    p.call('picker_release')
    expect(p.record_ok(), 'the page gone: the caller\'s browsing record is back')
    p.browse()
    expect(p.open(5) == -1 and ('pick',) not in m.calls, 'a list that is not the one the marks are of: -1, no page')
    m.setword(SHOWLIST, 0)
    expect(p.open() == -1 and p.call('picker_open_rec', CLS, 0) == -1, 'no stock list, no record: -1')
    p.browse(); p.page = -1
    expect(p.open() == -1 and p.record_ok() and p.call('picker_open_rec', CLS, m.songs[0]) == -1, 'a page that does not open: -1')
    p.page = 0
    expect(p.open() == 1, 'and the state it left lets a picker open afterwards')


def add_tests(ctx):
    """Adds: the stock add on the picker's own copy, one message, the times."""
    expect = ctx.expect
    p = Page(); m = p.m
    expect(p.marks() == ['off'] * 4, f'songs no list holds: every row is off ({p.marks()})')
    p.tap(LATE)
    expect(p.marks()[LATE] == 'on' and not p.tap(LATE) and p.marks()[LATE] == 'off', 'a tap asks for an add, another takes it back')
    p.tap(LATE); r, calls = p.done(); add = adds(calls)
    expect(r == 1 and len(add) == 1 and add[0][1:3] == (CLS, O['CLASS_PLAYLISTS']) and add[0][4] == m.word(SEL_VEC) and add[0][5] == 2 and add[0][6] == [1, 3],
           f'Done: batch_add_file({CLS:#x}, 0xf00b, list, the stock vector, 2) with rows 1 and 3 selected ({add})')
    expect(add[0][3] != m.word(SHOWLIST) and m.deques[add[0][3]] == m.songs, 'the list is the picker\'s copy of the songs')
    expect([c for c in calls if c[0] == 'select_recordinit'] == [('select_recordinit', 6)] and [c[1] for c in calls if c[0] == 'set_selectindex'] == [1, 3],
           'the stock vector is filled from the marks just before')
    expect(said(calls) == ['msg_addplaylistsuccess'] and m.fs.get(META) == b'M1PLMETA 1\n2 0 %d 0 Late Night\n' % m.wall, f'"Added To Playlist"; the playlist is stamped as updated ({m.fs.get(META)})')
    expect(not adds(p.done()[1]), 'a second Done commits nothing again')
    p = Page(); p.tap(FAV); r, calls = p.done(); add = adds(calls)
    expect(r == 1 and len(add) == 1 and add[0][1:3] == (CLS, 0xf00a) and add[0][5] == 0 and add[0][6] == [1, 3] and said(calls) == ['msg_addfavsuccess'] and p.m.fs.get(META) is None,
           f'Favorites: batch_add_file({CLS:#x}, 0xf00a, list, the stock vector, 0), "Added To Fav", no playlist time ({add})')
    p = Page(); p.tap(FAV); p.tap(FOCUS); r, calls = p.done()
    expect([(c[2], c[5]) for c in adds(calls)] == [(0xf00a, 0), (O['CLASS_PLAYLISTS'], 3)] and said(calls) == ['Playlists updated'], f'two rows: both adds, one message ({said(calls)})')
    # one record that is in no shown list (Now Playing's Add to playlist)
    p = Page(rec='/mnt/mmc/p/1.flac'); m = p.m
    p.tap(LATE); r, calls = p.done(); add = adds(calls)
    expect(p.opened == 1 and len(add) == 1 and add[0][5] == 2 and add[0][6] == [0] and len(m.deques[add[0][3]]) == 1 and m.read_cstr(m.word(m.deques[add[0][3]][0] + O['REC_TITLE'])) == 'Playing'
           and [c for c in calls if c[0] == 'select_recordinit'] == [('select_recordinit', 1)], f'one record: a list of its own, row 0 ({add})')
    expect(Page(rec='/mnt/mmc/m/1/1.flac').marks() == ['off', 'on', 'on', 'off'], 'one record two playlists hold: both start checked')


def member_tests(ctx):
    """What the lists hold already: the three marks, the removes, a mix, a folder among the marks, a row that was not read before its tap."""
    expect = ctx.expect
    there = lambda **k: Page(stored=True, **{'fav': True, **k})
    p = there()
    expect(p.marks() == ['on', 'on', 'part', 'off'] and p.record_ok(), f'Favorites and Road Trip hold both songs, Late Night one, Focus none; the browsing record is put back ({p.marks()})')
    seen = []
    for _ in range(3): p.tap(LATE); seen.append((p.marks()[LATE], p.wants()[LATE]))
    expect(seen == [('on', 1), ('off', -1), ('part', 0)], f'some of them: a tap adds the rest, the next removes, the third is as it was ({seen})')
    p.tap(LATE); r, calls = p.done()
    expect(r == 1 and [(c[5], c[6]) for c in adds(calls)] == [(2, [1, 3])] and said(calls) == ['Added 1 of 2 songs'], f'the rest added: "Added 1 of 2 songs" ({said(calls)})')

    p = there(); p.tap(ROAD); m = p.m
    expect(p.marks()[ROAD] == 'off', 'a tap on a checked row asks for the removal')
    r, calls = p.done()
    expect(r == 1 and gone(calls) == [1001, 1003] and not [c for c in calls if c[0] in ('batch_add_file', 'batch_delete_file')] and said(calls) == ['Removed from Playlist'],
           f'only the matching rows leave, by their ids ({gone(calls)}, {said(calls)})')
    expect(m.fs.get(META) == b'M1PLMETA 1\n1 0 %d 0 Road Trip\n' % m.wall and p.record_ok(), 'the playlist is stamped as updated')

    p = there(); m = p.m
    in_set = lambda i: m.call(PSYMS['fs_has'], a0=m.cstr('1.flac'), a1=m.cstr(f'/mnt/mmc/m/{i}/1.flac'), count=4000000) & 0xff   # the favourites set (patch/favset.c)
    expect([in_set(i) for i in (1, 3, 5, 2)] == [1, 1, 1, 0], 'the favourites set has the three favourites')
    p.tap(FAV); r, calls = p.done()
    expect(r == 1 and len([c for c in calls if c[0] == 'deleteMusicFromFav']) == 2 and [f[2] for f in m.fav_rows] == ['S5'] and said(calls) == ['Removed from Favorites']
           and [in_set(i) for i in (1, 3, 5)] == [0, 0, 1], f'Favorites unchecked: deleteMusicFromFav for the two songs, the set read again without them ({said(calls)})')
    p = there(fav=False); m = p.m
    before = in_set(1); p.tap(FAV); p.done(); m.fav_rows = [('1.flac', '/mnt/mmc/m/1/1.flac', 'S1')]
    expect(before == 0 and in_set(1) == 1, 'an add to Favorites makes the set dirty too')

    p = there(); p.tap(ROAD); p.tap(FOCUS); r, calls = p.done()
    expect(gone(calls) == [1001, 1003] and [c[5] for c in adds(calls)] == [3] and said(calls) == ['Playlists updated'], f'an add and a removal in one Done, one message ({said(calls)})')
    p = there(folder=3)
    expect(p.marks() == ['off'] * 4, f'a folder among the marks: no row claims to hold them ({p.marks()})')
    p.tap(LATE); expect(said(p.done()[1]) == ['msg_addplaylistsuccess'], 'and the add says the stock message, no count')

    p = there(scan=False)   # a row read by the tap itself
    p.scan(ROAD); p.tap(ROAD, fresh=1)
    first = p.marks()[ROAD], p.wants()[ROAD]
    p.tap(ROAD); p.scan(FOCUS); p.tap(FOCUS, fresh=1)
    expect(first == ('on', 0) and p.marks()[ROAD] == 'off' and p.marks()[FOCUS] == 'on', 'a tap on a row not read yet that holds songs only shows its mark, the next asks for the removal; an empty one is added to at once')


def fail_tests(ctx):
    """A Done that fails: an error, 0 (the page stays), the failed rows still asked for."""
    expect = ctx.expect
    p = Page(stored=True); m = p.m
    p.tap(FAV); p.tap(FOCUS)
    vec = m.word(SEL_VEC); m.setword(SEL_VEC, 0)
    r, calls = p.done()
    expect(r == 0 and said(calls) == ['msg_addfailed'] and p.wants() == [1, 0, 0, 1], f'two adds that fail: the message, both still asked for ({said(calls)}, {p.wants()})')
    m.setword(SEL_VEC, vec); r, calls = p.done()
    expect(r == 1 and len(adds(calls)) == 2 and said(calls) == ['Playlists updated'], 'the next Done does both')
    p = Page(stored=True); p.tap(ROAD); p.m.playlist_songs[1] = []
    r, calls = p.done()
    expect(r == 0 and said(calls) == ["Can't remove from playlist"] and p.wants()[ROAD] == -1, 'a removal that finds no row: "Can\'t remove from playlist", still asked for')
    # one of the two rows is deleted, the other fails: the row is read again and keeps its removal
    for again in ('retry', 'revert'):
        p = Page(stored=True); m = p.m; p.tap(ROAD); p.fail = [1003]
        r, calls = p.done()
        left = [m.word(x + O['REC_ID']) for x in m.playlist_songs[1]]
        expect(r == 0 and p.again == [ROAD] and 1001 not in left and 1003 in left and said(calls) == ["Can't remove from playlist"] and p.marks()[ROAD] == 'off',
               f'a removal that half fails: the row is read again, the removal still asked for ({left})')
        if again == 'retry':
            r, calls = p.done()
            expect(r == 1 and gone(calls) == [1003] and said(calls) == ['Removed from Playlist'], f'the next Done deletes the row that is left ({gone(calls)})')
        else:
            p.tap(ROAD); part = p.marks()[ROAD]; p.tap(ROAD); r, calls = p.done()
            expect(part == 'part' and r == 1 and [c[5] for c in adds(calls)] == [1] and said(calls) == ['Added 1 of 2 songs'], f'or a tap shows it holds some, another adds the lost song back ({part}, {said(calls)})')


SECTIONS = [open_tests, add_tests, member_tests, fail_tests]
