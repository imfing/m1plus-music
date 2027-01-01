"""Sort tags (patch/sorttags.c, docs/modules/sorttags.md): the tags read while the scan has a file open (payload hook 58), the table on the card, and the Artists and Albums orders with Settings > Library > Use Sort Tags.
The library's code is not run: its real bytes are mapped (the payload compares the first words of the four calls) and the property calls are answered here; toolsGetMusicInfo is a stand-in that fills the record as stock does
and ends in the hooked taglib_file_free, below a frame of stock's size."""
import importlib.util
import os
import random
from harness import *   # noqa: F401,F403  (test/patch.py initialises the harness before loading a module)
import cdefs
import pod_pages

HERE = os.path.dirname(os.path.abspath(__file__))
_spec = importlib.util.spec_from_file_location('podtest_artists', os.path.join(HERE, 'artists.py'))
_artists = importlib.util.module_from_spec(_spec); _spec.loader.exec_module(_artists)   # (its page machine and what the page shows)
artists_machine, sections = _artists.artists_machine, _artists.sections

ST, SETTING = '/mnt/mmc/.m1plus/sort-names', '/mnt/data/m1plus/library-sort-tags'
TAGC_BASE, CODE = 0x77100000, 0x77200000
GMI = pod.FUNCTIONS['toolsGetMusicInfo'][2]
FNV_P = 16777619
PERSON, ALBUM, TITLE = 1, 2, 3
OFF = '/mnt/mmc/m1plus-off'
TAG_SLOT = []   # demo's slot of taglib_file_new, parsed once


def fold(s): return bytes(c + 32 if 65 <= c <= 90 else c for c in s.encode())


def hashes(kind, name):
    out = []
    for seed in (2166136261, 0x9e3779b9):
        h = (seed ^ kind) * FNV_P & 0xffffffff
        for c in fold(name): h = (h ^ c) * FNV_P & 0xffffffff
        out.append(h)
    return tuple(out)


def table(names):
    """The file for {(kind, name): sort name}, written independently of the payload."""
    pool, ents = b'\0', []
    for (kind, name), sort in names.items():
        ents.append((*hashes(kind, name), len(pool))); pool += sort.encode() + b'\0'
    body = b''.join(struct.pack('<III', *e) for e in sorted(ents)) + pool
    return struct.pack('<4sIII', b'M1SN', len(ents), len(pool), fnv_plain(body)) + body


def read_table(data):
    """{hashes: sort name} of a file the payload wrote; asserts its shape."""
    magic, n, used, summ = struct.unpack_from('<4sIII', data)
    body = data[16:]
    ents = [struct.unpack_from('<III', body, 12 * i) for i in range(n)]
    assert magic == b'M1SN' and len(body) == 12 * n + used and fnv_plain(body) == summ and ents == sorted(ents) and len({e[:2] for e in ents}) == n, 'the file is not well formed'
    pool = body[12 * n:]
    return {e[:2]: pool[e[2]:pool.index(b'\0', e[2])].decode() for e in ents}


def want_table(names): return {hashes(k, n): s for (k, n), s in names.items()}


class Scan(Machine):
    """The scan's side. tags: path -> (artist, album artist, album, {key: [values]}) or (artist, album artist, album, title, {key: [values]})."""
    def __init__(self, tags=(), card=True, lib=True):
        super().__init__()
        self.card_mounted, self.tags, self.props_asked, self.freed, self.live = card, dict(tags), [], [], set()
        if card: self.present.add('/mnt/mmc/.m1plus')
        data = open(os.path.join(WORK, 'rootfs', pod.LIBTAGC), 'rb').read()
        self.u.mem_map(TAGC_BASE, 0x20000); self.u.mem_write(TAGC_BASE, data[:0x10000])
        self.u.mem_map(CODE, 0x1000)
        for stem, fn in (('KEYS', 'tag_keys'), ('GET', 'tag_get'), ('FREE', 'tag_free')): self.handlers[TAGC_BASE + pod.TAGC[stem][1]] = fn
        self.handlers[GMI] = 'get_music_info'
        if not TAG_SLOT: TAG_SLOT.append(cdefs.defines(os.path.join(BUILD, 'stock.h'), ['GOT_TAGLIB_FILE_NEW'])['GOT_TAGLIB_FILE_NEW'])
        self.setword(TAG_SLOT[0], TAGC_BASE + pod.TAGC['NEW'][1] if lib else 0x747840)
        close = PSYMS['st_tag_close']   # toolsGetMusicInfo's end: a 0x150 byte frame, the close (a0 = the file)
        for i, w in enumerate((0x27bdfeb0, 0xafbf014c, 0x3c190000 | close >> 16, 0x37390000 | close & 0xffff, 0x0320f809, 0, 0x8fbf014c, 0x03e00008, 0x27bd0150)): self.setword(CODE + 4 * i, w)

    def strs(self, vals):
        p = self.alloc(4 * (len(vals) + 1))
        for i, v in enumerate(vals): self.setword(p + 4 * i, self.cstr(v))
        self.setword(p + 4 * len(vals), 0); self.live.add(p)
        return p

    def _hook(self, u, address, size, _):
        name = self.handlers.get(address)
        if name not in ('get_music_info', 'tag_keys', 'tag_get', 'tag_free', 'sqlite3_exec', 'toolsDatabaseCommit'): return super()._hook(u, address, size, _)
        a0, a1, a2 = (u.reg_read(r) for r in (UC_MIPS_REG_A0, UC_MIPS_REG_A1, UC_MIPS_REG_A2))
        ret = 0
        if name == 'get_music_info':
            self.path = self.read_cstr(a2); row = self.tags[self.path]
            ar, aa, al, ti = (row[0], row[1], row[2], row[3]) if len(row) == 5 else (row[0], row[1], row[2], '')
            for off, s in ((0x100, ar), (0x580, aa), (0, al), (0x280, ti)): u.mem_write(a1 + off, s.encode() + b'\0')
            u.reg_write(UC_MIPS_REG_A0, 0x1234); u.reg_write(UC_MIPS_REG_PC, CODE)
            return
        props = self.tags[self.path][-1] if name.startswith('tag_') else {}
        if name == 'tag_keys': self.props_asked.append('keys'); ret = self.strs(sorted(props)) if props else 0
        elif name == 'tag_get':
            k = self.read_cstr(a1); self.props_asked.append(k); ret = self.strs(props[k]) if k in props else 0
        elif name == 'tag_free': assert a0 in self.live, 'freed twice'; self.live.discard(a0)
        u.reg_write(UC_MIPS_REG_V0, ret); u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))

    def scan(self, paths=None, full=True, commit=True):
        for p in paths if paths is not None else list(self.tags):
            self.call(PSYMS['st_scan_info'], a0=1, a1=self.record(), a2=self.cstr(p), count=3000000)
            assert self.names().count('taglib_file_free') == 1, 'the file is freed once'
        if commit: self.call(PSYMS['lu_commit' if full else 'lu_commit_folders'], count=90000000)

    def record(self):
        self.rec = getattr(self, 'rec', 0) or self.alloc(0x698)   # (one record for every song, zeroed as stock does)
        self.u.mem_write(self.rec, bytes(0x698)); return self.rec

    def names(self): return [c[0] for c in self.calls]


def pin_tests(ctx):
    """The two hook sites, the library's pins, and the fallbacks when the library is another one."""
    expect = ctx.expect
    stock, built = stock_demo_bytes(), built_demo_bytes()
    w = lambda b, a: struct.unpack_from('<I', b, pod.fileoff(b, a))[0]
    for site, fn, key, old in ((pod.SORTTAGS_SITE, 'st_scan_info', 'hook_sorttags', 0x0411faa2), (pod.SORTTAGS_CLOSE_SITE, 'st_tag_close', 'hook_sorttags_close', 0x0320f809)):
        expect(w(stock, site) == old and w(built, site) >> 26 == 3 and (w(built, site) & 0x3ffffff) << 2 == PSYMS[fn] and w(built, site + 4) == w(stock, site + 4) and MANIFEST[key] == {'addr': site, 'target': PSYMS[fn]},
               f'{site:#x} became jal {fn}, its delay slot is stock\'s')
    lib = open(os.path.join(WORK, 'rootfs', pod.LIBTAGC), 'rb').read()
    pod.check_libtag_c_bytes(lib)
    for stem, (name, at, _) in pod.TAGC.items():
        bad = bytearray(lib); bad[at + 8] ^= 1
        try: pod.check_libtag_c_bytes(bytes(bad)); ok = False
        except (ValueError, AssertionError, SystemExit): ok = True
        expect(ok, f'the build refuses a library whose {name} differs')
    tags = {'/a': ('米津玄師', '', 'STRAY SHEEP', {'ARTISTSORT': ['Yonezu Kenshi']})}
    m = Scan(tags, lib=False); m.scan()
    expect(not m.props_asked and ST not in m.fs, 'the slot not bound to the library: nothing is called, no table')
    m = Scan(tags); m.u.mem_write(TAGC_BASE + pod.TAGC['GET'][1] + 4, b'\1\2\3\4'); m.scan()
    expect(not m.props_asked and ST not in m.fs, 'other words at the property call: nothing is called')
    # the player's own toolsGetMusicInfo: the close alone, outside the scan's frame
    m = Scan(tags); m.path = '/a'; m.call(PSYMS['st_tag_close'], a0=0x1234, count=100000)
    expect(not m.props_asked and m.names() == ['taglib_file_free'], 'a call that is not the scan\'s: stock\'s free and nothing else')


def scan_tests(ctx):
    """What a scan leaves on the card."""
    expect = ctx.expect
    tags = {
        '/1.flac': ('米津玄師', '米津玄師', 'STRAY SHEEP', '感電', {'ARTIST': ['米津玄師'], 'ARTISTSORT': ['Yonezu Kenshi'], 'ALBUMARTISTSORT': ['Other'], 'ALBUMSORT': ['stray sheep'], 'TITLESORT': ['  かんでん']}),
        '/2.flac': ('米津玄師', '米津玄師', 'STRAY SHEEP', '感電', {'ARTISTSORT': ['ignored'], 'TITLESORT': ['ignored']}),
        '/3.mp3': ('椎名林檎', '', '無罪モラトリアム', '歌舞伎町の女王', {'ARTISTSORT': ['  しいなりんご'], 'ALBUMSORT': ['むざいモラトリアム'], 'TITLESORT': ['かぶきちょうのじょおう']}),
        '/4.mp3': ('Abba', 'Abba', 'Gold', 'Dancing Queen', {}),
        '/5.flac': ('A / B', '', '', 'Same Case', {'ARTIST': ['A', 'B'], 'ARTISTSORT': ['Zed', 'Yak'], 'ALBUMSORT': ['no album'], 'TITLESORT': ['same case']}),
        '/6.flac': ('C / D', '', '', '', {'ARTIST': ['C', 'D'], 'ARTISTSORT': ['Only one'], 'TITLESORT': ['no title']}),
        '/7.mp3': ('Blank', '', 'Long', 'LongTitle', {'ARTISTSORT': ['   '], 'ALBUMSORT': ['あ' * 60], 'TITLESORT': ['あ' * 60]}),
        '/9.mp3': ('Odd', '', 'Cut', 'BlankTitle', {'ALBUMSORT': ['a' + 'あ' * 60], 'TITLESORT': ['   ']}),
        '/8.mp3': ('Abba', '', 'Gold', 'Dancing Queen', {'ARTISTSORT': ['Late'], 'TITLESORT': ['Queen, Dancing']}),
    }
    want = {(PERSON, '米津玄師'): 'Yonezu Kenshi', (TITLE, '感電'): 'かんでん', (PERSON, '椎名林檎'): 'しいなりんご', (ALBUM, '無罪モラトリアム'): 'むざいモラトリアム',
            (TITLE, '歌舞伎町の女王'): 'かぶきちょうのじょおう', (PERSON, 'A'): 'Zed', (PERSON, 'B'): 'Yak', (PERSON, 'A / B'): 'Zed',
            (PERSON, 'C / D'): 'Only one', (ALBUM, 'Long'): 'あ' * 32, (TITLE, 'LongTitle'): 'あ' * 32, (ALBUM, 'Cut'): 'a' + 'あ' * 31,
            (PERSON, 'Abba'): 'Late', (TITLE, 'Dancing Queen'): 'Queen, Dancing'}
    m = Scan(tags); m.scan()
    got = read_table(m.fs[ST])
    expect(got == want_table(want), f'the table: the first sort name of a name, white space cut, a value a name of several values, 96 bytes on a character, none for a blank tag or one that only changes case ({got})')
    expect(not m.live and [p for p in m.fs if p.endswith('.tmp')] == [], 'every list TagLib gave is freed, no temp file is left')
    m = Scan(tags); m.scan(['/1.flac'], commit=False); m.props_asked.clear(); m.scan(['/2.flac'], commit=False)
    expect(m.props_asked == [], 'a song whose artist, album and title are known asks TagLib for nothing')
    m.props_asked.clear(); m.scan(['/4.mp3'], commit=False)
    expect(m.props_asked == ['keys'], 'a song without sort tags costs one property map')
    # a folder scan merges, a full scan replaces
    old = {(PERSON, '米津玄師'): 'Old', (TITLE, '感電'): 'OldTitle', (PERSON, 'Kept'): 'Tpek'}
    m = Scan(tags); m.fs[ST] = table(old); m.scan(['/1.flac'], full=False)
    expect(read_table(m.fs[ST]) == want_table({(PERSON, '米津玄師'): 'Yonezu Kenshi', (TITLE, '感電'): 'かんでん', (PERSON, 'Kept'): 'Tpek'}), 'Choose Folders: the new name wins, the others stay')
    m = Scan(tags); m.fs[ST] = table(old); m.scan(['/4.mp3'], full=False)
    expect(m.fs[ST] == table(old), 'Choose Folders without sort tags leaves the table')
    m = Scan(tags); m.fs[ST] = table({**old, (PERSON, 'Abba'): 'Old', (ALBUM, 'Gold'): 'Old', (TITLE, 'Dancing Queen'): 'Old'})
    m.scan(['/4.mp3'], full=False)
    expect(read_table(m.fs[ST]) == want_table(old), 'Choose Folders removes stale artist, album and title keys only for scanned names')
    m = Scan(tags); m.fs[ST] = table({(PERSON, 'Blank'): 'Old', (TITLE, 'BlankTitle'): 'Old'})
    m.scan(['/7.mp3', '/9.mp3'], full=False)
    expect(read_table(m.fs[ST]) == want_table({(ALBUM, 'Long'): 'あ' * 32, (TITLE, 'LongTitle'): 'あ' * 32, (ALBUM, 'Cut'): 'a' + 'あ' * 31}), 'a blank tag also clears an old key')
    m = Scan(tags); m.fs[ST] = table({(PERSON, 'Abba'): 'Old', (TITLE, 'Dancing Queen'): 'Old'})
    m.scan(['/4.mp3', '/8.mp3'], full=False)
    expect(read_table(m.fs[ST]) == want_table({(PERSON, 'Abba'): 'Late', (TITLE, 'Dancing Queen'): 'Queen, Dancing'}), 'a later song can still supply the sort tag')
    m.scan(['/4.mp3'], full=False)
    expect(ST not in m.fs, 'removing the final tag removes the table')
    m = Scan(tags); m.fs[ST] = table(old); m.scan(['/3.mp3'])
    expect(read_table(m.fs[ST]) == want_table({k: want[k] for k in ((PERSON, '椎名林檎'), (ALBUM, '無罪モラトリアム'), (TITLE, '歌舞伎町の女王'))}), 'a full scan replaces the table')
    m = Scan(tags); m.fs[ST] = table(old); m.scan(['/4.mp3'])
    expect(ST not in m.fs, 'a full scan of a library without sort tags removes it')
    m = Scan(tags); m.fs[ST] = b'junk' * 40; m.scan(['/3.mp3'], full=False)
    expect(len(read_table(m.fs[ST])) == 3, 'a damaged table is replaced by what the folder scan read')
    m = Scan(tags); m.scan(['/3.mp3']); m.scan(['/3.mp3'])
    expect(not any(c[0] == 'rename' for c in m.calls), 'the same table again is not written')
    good = m.fs[ST]
    for broken in (good[:-1], good[:-2] + b'x\0', good + b'x'):
        m.fs[ST] = broken
        m.scan(['/3.mp3'])
        expect(m.fs[ST] == good, 'a full scan repairs a damaged body even with an unchanged header')
    m = Scan(tags); m.scan(['/3.mp3'], commit=False); m.call(PSYMS['st_scan_drop'], count=100000); m.scan([])
    expect(ST not in m.fs, 'a scan without a commit leaves nothing for the next')
    # the old table cannot be read back for want of memory: it stays, and the next scan merges into it
    m = Scan(tags); m.fs[ST] = table(old); m.calloc_fail_size = len(table(old)) + 2; m.scan(['/3.mp3'], full=False)
    expect(m.fs[ST] == table(old), 'Choose Folders, no memory for the old table: it is not overwritten')
    m.calloc_fail_size = 0; m.scan(['/3.mp3'], full=False)
    expect(read_table(m.fs[ST]) == want_table({**old, **{k: want[k] for k in ((PERSON, '椎名林檎'), (ALBUM, '無罪モラトリアム'), (TITLE, '歌舞伎町の女王'))}}), '... and the next folder scan merges')
    # the kill switch: stock's calls alone, the table as it was, asked for once a scan
    for full in (True, False):
        for paths in (list(tags), []):
            m = Scan(tags); m.present.add(OFF); m.fs[ST] = table(old); m.scan(paths, full=full)
            expect(not m.props_asked and m.fs[ST] == table(old), f'the kill switch, full {full}, {len(paths)} songs: no tag is asked for and the table stays')
    m = Scan(tags); m.present.add(OFF); m.scan(); m.present.discard(OFF); m.scan()
    expect(read_table(m.fs[ST]) == want_table(want), 'the switch gone: the next scan reads the tags')
    m = Scan(tags, card=False); m.scan()
    expect(not [p for p in m.fs if p.startswith('/mnt/mmc')], 'no card: nothing is written')
    big = {f'/{i}': (f'歌手{i}', '', f'盤{i}', {'ARTISTSORT': [f'Kashu {i}'], 'ALBUMSORT': [f'Ban {i}']}) for i in range(700)}
    m = Scan(big); m.scan()
    expect(read_table(m.fs[ST]) == want_table({**{(PERSON, f'歌手{i}'): f'Kashu {i}' for i in range(700)}, **{(ALBUM, f'盤{i}'): f'Ban {i}' for i in range(700)}}), '1400 names: the index and the pool grow')


def order_tests(ctx):
    """The Artists page and the album orders with the switch on and off."""
    expect = ctx.expect
    stock = ['Zed', '米津玄師', 'Abba', 'Chou', '周杰伦', 'The Beatles', 'Unknown Artist']
    tab = table({(PERSON, '米津玄師'): 'よねづけんし', (PERSON, 'ABBA'): 'The Queen', (ALBUM, '周杰伦'): 'Aaa', (PERSON, 'Unknown Artist'): 'Aaa'})

    def page(setting, data=tab, tags=1):
        m = artists_machine(stock)
        if setting is not None: m.fs[SETTING] = setting
        if data is not None: m.fs[ST] = data
        return artists_shown(m, tags=tags), sections(m, tags=tags)[0]
    plain = ['Abba', 'The Beatles', 'Chou', '米津玄師', 'Zed', '周杰伦', 'Unknown Artist']
    got, heads = page(b'1\n')
    expect(got == ['The Beatles', 'Chou', 'Abba', '米津玄師', 'Zed', '周杰伦', 'Unknown Artist'] and heads == 'BCQYZ',
           f'on: 米津玄師 (よねづけんし) under Y, Abba under its sort name\'s Q ("The " dropped, matched whatever its case), the names shown as tagged, an album\'s sort name not an artist\'s ({got}, {heads})')
    for setting, data, what, *lib in ((None, tab, 'nothing saved (off)'), (b'0\n', tab, 'off'), (b'1\n', None, 'on, no table'), (b'1\n', tab[:-1], 'on, a cut table'), (b'1\n', tab[:-2] + b'x\0', 'on, a damaged table'), (b'1\n', tab, "on, a server's list", 0)):
        got, heads = page(setting, data, *lib)
        expect(got == plain and heads == 'ABCMZ', f'{what}: today\'s order ({got}, {heads})')
    # one session: the switch turned on, another table on the card, no table, the switch turned off
    m = artists_machine(stock); m.fs[ST] = tab
    sw = lambda what: m.call(PSYMS['pod_switch_' + what], a0=pod_pages.ACT_SORTTAGS, count=2000000)
    held = lambda: m.word(PSYMS['st_mem'])
    expect(sw('get') == 0 and artists_shown(m) == plain and not held(), 'off with nothing saved: no table in memory')
    expect(sw('toggle') == 1 and m.fs[SETTING] == b'1\n' and SETTING + '.tmp' not in m.fs and sw('get') == 1, 'the row turns it on and saves it')
    first = artists_shown(m); buf = held()
    expect(first.index('米津玄師') == 3 and buf and artists_shown(m) == first and held() == buf, 'the table is read once while the file is the same')
    m.fs[ST] = table({(PERSON, 'Zed'): 'Aaa'})
    expect(artists_shown(m) == ['Zed', 'Abba', 'The Beatles', 'Chou', '米津玄師', '周杰伦', 'Unknown Artist'], 'a scan wrote another table: the next list uses it')
    del m.fs[ST]
    expect(artists_shown(m) == plain and not held(), 'the table is gone: today\'s order, the memory freed')
    m.fs[ST] = tab; artists_shown(m)
    m.fail.add(('write', SETTING + '.tmp'))
    expect(sw('toggle') == 0xffffffff and sw('get') == 1, 'a failed write keeps the switch')
    m.fail.clear()
    expect(sw('toggle') == 0 and m.fs[SETTING] == b'0\n' and artists_shown(m) == plain and not held(), 'off again: today\'s order, the memory freed')
    # the album orders
    rows = [('Best', '米津玄師'), ('無罪', 'Abba'), ('Cake', 'Dido')]
    tab2 = table({(PERSON, '米津玄師'): 'Yonezu', (ALBUM, '無罪'): 'Aaa', (PERSON, 'Dido'): 'Zzz', (PERSON, '無罪'): 'wrong'})
    for setting, src, title, artist in ((b'1\n', 0, [1, 0, 2], [1, 0, 2]), (b'0\n', 0, [0, 2, 1], [1, 2, 0]), (b'1\n', 1, [0, 2, 1], [1, 2, 0])):
        for mode, want in ((0, title), (1, artist)):
            m = Machine(); m.fs[SETTING], m.fs[ST] = setting, tab2
            recs = []
            for i, (al, ar) in enumerate(rows):
                r = m.alloc(O['REC_SIZE']); m.u.mem_write(r, bytes(O['REC_SIZE'])); m.setword(r + O['REC_ID'], i + 1); m.setword(r + O['REC_ALBUM'], m.cstr(al)); m.setword(r + O['REC_ARTIST'], m.cstr(ar)); recs.append(r)
            v = m.call(PSYMS['cc_album_order_src' if src else 'cc_album_order_mode'], a0=m.new_deque(recs), a1=mode, a2=0, count=8000000)
            got = [m.word(v + 4 * i) for i in range(3)]
            expect(got == want, f'albums, {"a source" if src else "the library"}, switch {setting}, mode {mode}: {got} (want {want})')


    # song title/artist/album sort orders (local vs library source)
    # 感電 (pinyin G) -> よる (Y), 夜 (pinyin Y) -> あい (A)
    srows = [('感電', '米津玄師', '無罪'), ('夜', 'Dido', 'Cake'), ('Lemon', 'Abba', 'Best')]
    stab = table({(TITLE, '感電'): 'よる', (TITLE, '夜'): 'あい', (PERSON, '米津玄師'): 'Yonezu', (PERSON, 'Dido'): 'Zzz', (ALBUM, '無罪'): 'Aaa', (PERSON, '夜'): 'wrong'})
    for fn, setting, by, rev, want in (
        ('songs_sort', b'1\n', 0, 0, ['夜', 'Lemon', '感電']),
        ('songs_sort', b'1\n', 0, 1, ['感電', 'Lemon', '夜']),
        ('songs_sort', b'0\n', 0, 0, ['感電', 'Lemon', '夜']),
        ('songs_sort_src', b'1\n', 0, 0, ['感電', 'Lemon', '夜']),
        ('songs_sort', b'1\n', 1, 0, ['Lemon', '感電', '夜']),
        ('songs_sort_src', b'1\n', 1, 0, ['Lemon', '夜', '感電']),
        ('songs_sort', b'1\n', 2, 0, ['感電', 'Lemon', '夜']),
        ('songs_sort_src', b'1\n', 2, 0, ['Lemon', '夜', '感電']),
    ):
        m = Machine(); m.fs[SETTING], m.fs[ST] = setting, stab
        recs = []
        for i, (ti, ar, al) in enumerate(srows):
            r = m.alloc(O['REC_SIZE']); m.u.mem_write(r, bytes(O['REC_SIZE'])); m.setword(r + O['REC_ID'], i + 1)
            m.setword(r + O['REC_TITLE'], m.cstr(ti)); m.setword(r + O['REC_ARTIST'], m.cstr(ar)); m.setword(r + O['REC_ALBUM'], m.cstr(al))
            recs.append(r)
        dq = m.new_deque(recs)
        ok = m.call(PSYMS[fn], a0=dq, a1=by, a2=rev, count=12000000)
        got = [m.read_cstr(m.word(r + O['REC_TITLE'])).encode('latin-1').decode() for r in m.deques[dq]]
        expect(ok == 1 and got == want, f'{fn}, switch {setting}, by {by}, rev {rev}: {got} (want {want})')
    # songs_sort_src_from: keeps [0..from-1] fixed and ignores local sort tags on [from..n-1]
    frows = [('Pending', 'Zzz', 'Zzz'), ('感電', '米津玄師', '無罪'), ('夜', 'Dido', 'Cake'), ('Lemon', 'Abba', 'Best')]
    for by, want in ((0, ['Pending', '感電', 'Lemon', '夜']), (1, ['Pending', 'Lemon', '夜', '感電']), (2, ['Pending', 'Lemon', '夜', '感電'])):
        m = Machine(); m.fs[SETTING], m.fs[ST] = b'1\n', stab
        recs = []
        for i, (ti, ar, al) in enumerate(frows):
            r = m.alloc(O['REC_SIZE']); m.u.mem_write(r, bytes(O['REC_SIZE'])); m.setword(r + O['REC_ID'], i + 1)
            m.setword(r + O['REC_TITLE'], m.cstr(ti)); m.setword(r + O['REC_ARTIST'], m.cstr(ar)); m.setword(r + O['REC_ALBUM'], m.cstr(al))
            recs.append(r)
        dq = m.new_deque(recs)
        ok = m.call(PSYMS['songs_sort_src_from'], a0=dq, a1=1, a2=by, a3=0, count=12000000)
        got = [m.read_cstr(m.word(r + O['REC_TITLE'])).encode('latin-1').decode() for r in m.deques[dq]]
        expect(ok == 1 and got == want, f'songs_sort_src_from, by {by}: {got} (want {want})')


def downloads_tests(ctx):
    """Subsonic and TIDAL Downloads ignore local sort-names even when Use Sort Tags is on."""
    expect = ctx.expect
    lv, vnd, sd, td = sibling('lvgl'), sibling('lvnd'), sibling('sbdl'), sibling('tidal')
    dtab = table({(TITLE, 'Alpha'): 'Zzz', (TITLE, 'Charlie'): 'Aaa',
                  (PERSON, 'Ann'): 'Zzz', (PERSON, 'Cid'): 'Aaa',
                  (ALBUM, 'Alb A'): 'Zzz', (ALBUM, 'Alb C'): 'Aaa'})
    # 1. Subsonic Downloads
    m = vnd.LVND(wifi=-1); m.install_libcstl(); m.thread = None
    m.handlers.pop(PSYMS['songs_open_src'], None)
    m.fs[SETTING], m.fs[ST] = b'1\n', dtab
    m.dirs.add('/mnt/mmc/.m1plus/subsonic')
    tracks = (
        {**sd.track('t1', 'Charlie', 'flac'), 'artist': 'Ann', 'album': 'Alb B', 'album_id': 'a1', 'year': 2020, 'track': 1},
        {**sd.track('t2', 'Alpha', 'flac'), 'artist': 'Cid', 'album': 'Alb C', 'album_id': 'a2', 'year': 2021, 'track': 1},
        {**sd.track('t3', 'Bravo', 'flac'), 'artist': 'Bea', 'album': 'Alb A', 'album_id': 'a3', 'year': 2022, 'track': 1},
    )
    lines = ['M1PLUS-DL 1']
    for t in tracks:
        name = sd.name_of(t); m.put(f'{sd.MUSIC}/{name}', b'abc')
        lines.append('\t'.join(f'{k}={v}' for k, v in (('i', t['id']), ('t', t['title']), ('a', t['artist']), ('l', t['album']), ('b', t['album_id']), ('p', name), ('w', 3), ('x', t['suffix']), ('c', t['cover']), ('s', t['seconds']), ('n', t['track']), ('d', t['disc']), ('y', t['year']))))
    m.put('/mnt/mmc/.m1plus/subsonic/dl.idx', ('\n'.join(lines) + '\n').encode())
    m.call(PSYMS['songs_open_src'], a0=PSYMS['lib_nd'], a1=5, a2=m.cstr('Downloads'), count=1 << 40); m.settle()
    def sb_rows(): return [m.read_cstr(m.word(r + O['REC_TITLE'])) for r in (m.call(PSYMS['lsg_rec'], a0=i, count=1 << 30) for i in range(3)) if r]
    def pick_sort(mach, word):
        mach.tap_at(O['NAV_VIEW_X'] + 23, 25); mach.settle(); mach.tick(20)
        lv.pick(mach, 'Sort'); mach.settle(); lv.pick(mach, word); mach.settle(); mach.tick(20); mach.settle()
    for word, want in (('Title', ['Alpha', 'Bravo', 'Charlie']), ('Artist', ['Charlie', 'Bravo', 'Alpha']), ('Album', ['Bravo', 'Charlie', 'Alpha'])):
        pick_sort(m, word)
        expect(sb_rows() == want, f'Subsonic Downloads {word} ignores local sort-names ({sb_rows()})')
    m.call(PSYMS['lvh_back'], count=1 << 30); m.destroy()
    # 2. TIDAL Downloads
    m = td.LVTD(signed_in=True); m.thread = None
    m.fs[SETTING], m.fs[ST] = b'1\n', dtab
    m.call(PSYMS['tda_quality_set'], a0=2, count=td.BIG)
    for tid, title, artist, album, year in (('1', 'Charlie', 'Ann', 'Alb B', 2020), ('2', 'Alpha', 'Cid', 'Alb C', 2021), ('3', 'Bravo', 'Bea', 'Alb A', 2022)):
        p = td._track(m, tid, title=title)
        for at, text in ((td.TD_ID + td.TD_TEXT, artist), (2 * td.TD_ID + 2 * td.TD_TEXT, album), (2 * td.TD_ID + 3 * td.TD_TEXT, 'alb' + tid)):
            m.u.mem_write(p + at, text.encode() + b'\0')
        m.u.mem_write(p + 3 * td.TD_ID + 3 * td.TD_TEXT + td.TD_COVER + 4, struct.pack('<HHH', 1, 1, year))
        m.fs[f'/mnt/mmc/.m1plus/tidal/cache/{tid}_q2.flac'] = td._fake_flac(8192)
        m.call(PSYMS['tda_dl_add'], a0=p, count=td.BIG)
    m.call(PSYMS['songs_open_src'], a0=PSYMS['lib_td'], a1=5, a2=m.cstr('Downloads'), count=td.BIG); m.settle()
    def td_rows(): return [m.read_cstr(m.word(r + O['REC_TITLE'])) for r in (m.call(PSYMS['lsg_rec'], a0=i, count=td.BIG) for i in range(3)) if r]
    for word, want in (('Title', ['Alpha', 'Bravo', 'Charlie']), ('Artist', ['Charlie', 'Bravo', 'Alpha']), ('Album', ['Bravo', 'Charlie', 'Alpha'])):
        pick_sort(m, word)
        expect(td_rows() == want, f'TIDAL Downloads {word} ignores local sort-names ({td_rows()})')
    m.call(PSYMS['lvh_back'], count=td.BIG); m.destroy()


def songs_tests(ctx):
    """TITLESORT on LVGL Songs (order, sections, playback, Shuffle, reload), Genres and Playlists."""
    expect = ctx.expect
    lv = sibling('lvgl')
    u8 = lambda m, p: m.read_cstr(p).encode('latin-1').decode()
    titles = lambda m: [u8(m, m.word(r + O['REC_TITLE'])) for r in m.deques[m.word(lv.AP.SHOWLIST)]]
    rail = lambda m: {chr(ch) for ch, px in m.glyphs if px == 12}
    # Stock order in harness is insertion order: 感電 (pinyin G), Lemon (L), The Beginning (T/B), レモン (kana), 夜 (pinyin Y)
    names = ['感電', 'Lemon', 'The Beginning', 'レモン', '夜']
    tab = table({(TITLE, '感電'): 'よる', (TITLE, '夜'): 'あいのうた'})
    no_title_tab = table({(PERSON, 'Artist 0'): 'Zzz'})
    # 1. All Songs: ON + TITLESORT sorts A-Z and updates section letters, plays sorted queue, survives Shuffle
    m = lv.LVG(n=len(names), sort=0, names=names, files={SETTING: b'1\n', ST: tab})
    m.fresh_rows = True
    expect(m.show() == 0, 'Songs opens with TITLESORT')
    want_az = ['夜', 'The Beginning', 'Lemon', 'レモン', '感電']
    expect(titles(m) == want_az and rail(m) == set('ABLRY'), f'All Songs A-Z with TITLESORT ({titles(m)}, {sorted(rail(m))})')
    m.tap_at(150, 50 + O['SG_TOP'] + 2 * O['SG_HDR_H'] + lv.ROW + 30); m.settle(); m.tick(3)   # row 1 under A and B headers
    q = [u8(m, m.word(r + O['REC_TITLE'])) for r in m.played[0]]
    expect(m.played[1] == 1 and q == want_az, f'tapping a row plays the TITLESORT order ({m.played[1]}, {q})')
    m.call(PSYMS['lvn_close'], count=100000); m.tick(40); m.settle()
    m.pill(1)
    expect(titles(m) == want_az, f'Shuffle on All Songs preserves TITLESORT order ({titles(m)})')
    m.call(PSYMS['lvn_close'], count=100000); m.tick(40); m.settle()
    # Toggling Use Sort Tags OFF/ON and changing sort-names reloads on return
    m.fs[SETTING] = b'0\n'; m.away()
    expect(titles(m) == names, f'toggling Use Sort Tags OFF restores stock order ({titles(m)})')
    m.fs[SETTING] = b'1\n'; m.away()
    expect(titles(m) == want_az, f'toggling Use Sort Tags ON re-applies TITLESORT ({titles(m)})')
    m.fs[ST] = table({(TITLE, '感電'): 'aaa'}); m.away()
    expect(titles(m)[0] == '感電', f'replacing sort-names updates All Songs on return ({titles(m)})')
    m.destroy()
    # 2. All Songs Z-A with TITLESORT: order and section letters mirror cleanly
    m = lv.LVG(n=len(names), sort=0, names=names, files={SETTING: b'1\n', ST: tab, lv.SONGS_SORT: b'a\n'})
    m.fresh_rows = True; m.show()
    want_za = list(reversed(want_az))
    expect(titles(m) == want_za and rail(m) == set('ABLRY'), f'All Songs Z-A with TITLESORT ({titles(m)}, {sorted(rail(m))})')
    m.destroy()
    # 3. All Songs: ON without TITLESORT (or with no table at all) still uses our name order, and toggling OFF/ON updates
    want_no_tag = ['The Beginning', '感電', 'Lemon', 'レモン', '夜']
    m = lv.LVG(n=len(names), sort=0, names=names, files={SETTING: b'1\n', ST: no_title_tab})
    m.fresh_rows = True; m.show()
    expect(titles(m) == want_no_tag and rail(m) == set('BGLRY'), f'ON without TITLESORT uses name order ({titles(m)}, {sorted(rail(m))})')
    m.destroy()
    m = lv.LVG(n=len(names), sort=0, names=names, files={SETTING: b'0\n'})
    m.fresh_rows = True; m.show()
    expect(titles(m) == names, f'OFF with no table uses stock order ({titles(m)})')
    m.fs[SETTING] = b'1\n'; m.away()
    expect(titles(m) == want_no_tag and rail(m) == set('BGLRY'), f'toggling ON with no table switches to name order ({titles(m)}, {sorted(rail(m))})')
    m.fs[SETTING] = b'0\n'; m.away()
    expect(titles(m) == names, f'toggling OFF with no table restores stock order ({titles(m)})')
    m.destroy()
    # 4. All Songs: st_begin OOM falls back to stock order and recovers on return
    m = lv.LVG(n=len(names), sort=0, names=names, files={SETTING: b'1\n', ST: tab})
    m.fresh_rows = True; m.calloc_fail_size = len(tab) + 2; m.show()
    expect(titles(m) == names, f'All Songs st_begin OOM falls back to stock order ({titles(m)})')
    m.calloc_fail_size = 0; m.away()
    expect(titles(m) == want_az, f'All Songs recovers TITLESORT after OOM on return ({titles(m)})')
    m.destroy()
    # 5. Genre Songs view: Title order uses TITLESORT (A-Z, Z-A, and toggle on return)
    grows = [('感電', 'Cee', 3, 1, 1), ('Lemon', 'Bee', 1, 1, 1), ('夜', 'Ann', 5, 1, 1)]
    m = lv.LVGG(files={SETTING: b'1\n', ST: tab}, rows=grows)
    expect(titles(m) == ['夜', 'Lemon', '感電'], f'Genre Songs Title A-Z uses TITLESORT ({titles(m)})')
    m.choose('Title')
    expect(titles(m) == ['感電', 'Lemon', '夜'], f'Genre Songs Title Z-A uses TITLESORT ({titles(m)})')
    m.fs[SETTING] = b'0\n'; m.away()
    expect(titles(m) == ['夜', 'Lemon', '感電'], f'Genre Songs toggling OFF updates Title order ({titles(m)})')
    m.destroy()
    # 6. Local Playlist: Title sort uses TITLESORT and reloads on toggle / OOM recovery
    db = '/mnt/data/database.db'
    m = lv.LVG(files={SETTING: b'1\n', ST: tab})
    m.fresh_rows = True; m.db = {db: [100, 0, 4096]}
    recs = [m.SG.make_song(m, t, 'Art', 'Alb', rid=700 + j) for j, t in enumerate(('感電', 'Lemon', '夜'))]
    for j, r in enumerate(recs): m.setword(r + O['REC_DISC'], 7); m.setword(r + O['REC_ID'], 1300 + j)
    m.playlist_songs[7] = recs
    m.show('songs_open_playlist', 7, m.cstr('TitleSortPl'))
    m.calloc_fail_size = len(tab) + 2
    m.tap_at(O['NAV_VIEW_X'] + 23, 25); m.settle(); lv.pick(m, 'Sort'); m.settle(); lv.pick(m, 'Title'); m.settle()
    expect(titles(m) == ['感電', 'Lemon', '夜'], f'Playlist Title sort st_begin OOM falls back to raw order ({titles(m)})')
    m.calloc_fail_size = 0; m.away()
    expect(titles(m) == ['夜', 'Lemon', '感電'], f'Playlist Title sort applies TITLESORT after OOM recovery ({titles(m)})')
    m.fs[SETTING] = b'0\n'; m.away()
    expect(titles(m) == ['感電', 'Lemon', '夜'], f'Playlist Title sort toggling OFF restores raw order ({titles(m)})')
    m.destroy()


def page_tests(ctx):
    """The letters the pages show: the Albums list's headings and Cover Flow's bubble, each from the sort tag the order used."""
    expect = ctx.expect
    lv, cf = sibling('lvgl'), sibling('lvcover')
    tab = table({(ALBUM, 'A00'): 'Yy', (ALBUM, 'C02'): 'よる', (PERSON, 'Artist 99'): 'Zz', (PERSON, 'Artist 88'): 'Bb'})
    for setting, want in ((b'1\n', 'BDEY'), (b'0\n', 'ABCDE')):
        m = lv.LVA(5, files={lv.VIEW: b'0\n', SETTING: setting, ST: tab})
        expect(m.open() == 0, 'the Albums list opens'); m.settle(); m.tick(60)
        heads = {chr(ch) for ch, px in m.glyphs if px == 12}   # (the rail: a letter a section)
        expect(heads == set(want), f'Albums, switch {setting}: the sections {want} ({"".join(sorted(heads))})')
    for sort, setting, want in ((b'0\n', b'1\n', 'Y'), (b'0\n', b'0\n', 'L'), (b'1\n', b'1\n', 'Z'), (b'1\n', b'0\n', 'A')):
        m = cf.LVCF(albums=12); m.fs.update({SETTING: setting, ST: tab, SORT_FILE: sort})
        m.open_cf()
        m.point('down', 300, O['CF_SCRUB_Y'] + 30); m.tick(4)
        p = m.word(m.word(PSYMS['cfv']) + 48)   # lcf.m.bub
        got = m.read_cstr(p) if p else ''
        expect(got == want, f'Cover Flow, sort {sort}, switch {setting}: the bubble at the end is {want} ({got!r})')


def kana_tests(ctx):
    """Kana as romaji in the name keys (cc_name_keys)."""
    expect = ctx.expect
    m = Machine()
    m.u.mem_map(CODE, 0x1000)
    for i, w in enumerate((0x00052880, 0x00852021, 0x03e00008, 0x8c820000)): m.setword(CODE + 4 * i, w)   # name(ctx, i): ((char **)ctx)[i]

    def keys(names):
        p = m.alloc(4 * len(names))
        for i, n in enumerate(names): m.setword(p + 4 * i, m.cstr(n))
        k = m.call(PSYMS['cc_name_keys'], a0=len(names), a1=CODE, a2=p, count=30000000)
        return [m.read_cstr(m.word(k + 4 * i)).encode('latin-1').decode() for i in range(len(names))]
    known = {'よねづけんし': 'YONEZUKENSHI', 'しゃちょう': 'SHACHOU', 'きゃりー': 'KYARI', 'ひゃく': 'HYAKU', 'じゅん': 'JUN', 'マッチ': 'MATCHI', 'ポルカドットスティングレイ': 'PORUKADOTTOSUTINGUREI', 'ファン': 'FAN', 'ヴァ': 'VA',
             'ラーメン': 'RAMEN', 'っ': 'T', 'あっ': 'AT', 'チェ': 'CHE', 'ウィ': 'UI', 'ヷ': 'VA', 'Aきゃ B': 'AKYA B', 'スピッツ': 'SUPITTSU'}
    got = keys(list(known))
    expect(got == list(known.values()), f'known readings ({got})')
    rnd = random.Random(26)
    chars = [chr(c) for c in (*range(0x3041, 0x3097), *range(0x30a1, 0x30fb))] + ['ー'] * 12 + list('っゃゅょぁぃッャュョ') * 4 + list('a1 ')
    names = ['x' + ''.join(rnd.choice(chars) for _ in range(rnd.randrange(1, 14))) for _ in range(300)]
    want = [KANA_RUN.sub(lambda r: kana_romaji(r.group(0)), n) for n in names]
    got = keys(names)
    bad = [(n, a, b) for n, a, b in zip(names, got, want) if a != b]
    expect(not bad, f'300 random runs read as the model does ({bad[:3]})')
    first = [chr(c) for c in (*range(0x3041, 0x3097), *range(0x30a1, 0x30fb))]
    got = keys(first)
    expect(all(k[0] == chr(m.call(PSYMS['cc_name_initial'], a0=m.cstr(c), count=100000)) for c, k in zip(first, got)), 'a key starts with the section letter of its name, for every kana')


SECTIONS = [pin_tests, scan_tests, order_tests, songs_tests, downloads_tests, page_tests, kana_tests]
