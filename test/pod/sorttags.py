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
PERSON, ALBUM = 1, 2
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
    """The scan's side. tags: path -> (artist, album artist, album, {key: [values]})."""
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
            self.path = self.read_cstr(a2); ar, aa, al, _p = self.tags[self.path]
            for off, s in ((0x100, ar), (0x580, aa), (0, al)): u.mem_write(a1 + off, s.encode() + b'\0')
            u.reg_write(UC_MIPS_REG_A0, 0x1234); u.reg_write(UC_MIPS_REG_PC, CODE)
            return
        props = self.tags[self.path][3] if name.startswith('tag_') else {}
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
        '/1.flac': ('米津玄師', '米津玄師', 'STRAY SHEEP', {'ARTIST': ['米津玄師'], 'ARTISTSORT': ['Yonezu Kenshi'], 'ALBUMARTISTSORT': ['Other'], 'ALBUMSORT': ['stray sheep']}),
        '/2.flac': ('米津玄師', '米津玄師', 'STRAY SHEEP', {'ARTISTSORT': ['ignored']}),
        '/3.mp3': ('椎名林檎', '', '無罪モラトリアム', {'ARTISTSORT': ['  しいなりんご'], 'ALBUMSORT': ['むざいモラトリアム']}),
        '/4.mp3': ('Abba', 'Abba', 'Gold', {}),
        '/5.flac': ('A / B', '', '', {'ARTIST': ['A', 'B'], 'ARTISTSORT': ['Zed', 'Yak'], 'ALBUMSORT': ['no album']}),
        '/6.flac': ('C / D', '', '', {'ARTIST': ['C', 'D'], 'ARTISTSORT': ['Only one']}),
        '/7.mp3': ('Blank', '', 'Long', {'ARTISTSORT': ['   '], 'ALBUMSORT': ['あ' * 60]}),
        '/9.mp3': ('Odd', '', 'Cut', {'ALBUMSORT': ['a' + 'あ' * 60]}),
        '/8.mp3': ('Abba', '', 'Gold', {'ARTISTSORT': ['Late']}),
    }
    want = {(PERSON, '米津玄師'): 'Yonezu Kenshi', (PERSON, '椎名林檎'): 'しいなりんご', (ALBUM, '無罪モラトリアム'): 'むざいモラトリアム', (PERSON, 'A'): 'Zed', (PERSON, 'B'): 'Yak', (PERSON, 'A / B'): 'Zed',
            (PERSON, 'C / D'): 'Only one', (ALBUM, 'Long'): 'あ' * 32, (ALBUM, 'Cut'): 'a' + 'あ' * 31, (PERSON, 'Abba'): 'Late'}
    m = Scan(tags); m.scan()
    got = read_table(m.fs[ST])
    expect(got == want_table(want), f'the table: the first sort name of a name, white space cut, a value a name of several values, 96 bytes on a character, none for a blank tag or one that only changes case ({got})')
    expect(not m.live and [p for p in m.fs if p.endswith('.tmp')] == [], 'every list TagLib gave is freed, no temp file is left')
    m = Scan(tags); m.scan(['/1.flac'], commit=False); m.props_asked.clear(); m.scan(['/2.flac'], commit=False)
    expect(m.props_asked == [], 'a song whose artist and album are known asks TagLib for nothing')
    m.props_asked.clear(); m.scan(['/4.mp3'], commit=False)
    expect(m.props_asked == ['keys'], 'a song without sort tags costs one property map')
    # a folder scan merges, a full scan replaces
    old = {(PERSON, '米津玄師'): 'Old', (PERSON, 'Kept'): 'Tpek'}
    m = Scan(tags); m.fs[ST] = table(old); m.scan(['/1.flac'], full=False)
    expect(read_table(m.fs[ST]) == want_table({(PERSON, '米津玄師'): 'Yonezu Kenshi', (PERSON, 'Kept'): 'Tpek'}), 'Choose Folders: the new name wins, the others stay')
    m = Scan(tags); m.fs[ST] = table(old); m.scan(['/4.mp3'], full=False)
    expect(m.fs[ST] == table(old), 'Choose Folders without sort tags leaves the table')
    m = Scan(tags); m.fs[ST] = table({**old, (PERSON, 'Abba'): 'Old', (ALBUM, 'Gold'): 'Old'})
    m.scan(['/4.mp3'], full=False)
    expect(read_table(m.fs[ST]) == want_table(old), 'Choose Folders removes stale artist and album keys only for scanned names')
    m = Scan(tags); m.fs[ST] = table({(PERSON, 'Blank'): 'Old'})
    m.scan(['/7.mp3'], full=False)
    expect(read_table(m.fs[ST]) == want_table({(ALBUM, 'Long'): 'あ' * 32}), 'a blank tag also clears an old key')
    m = Scan(tags); m.fs[ST] = table({(PERSON, 'Abba'): 'Old'})
    m.scan(['/4.mp3', '/8.mp3'], full=False)
    expect(read_table(m.fs[ST]) == want_table({(PERSON, 'Abba'): 'Late'}), 'a later song can still supply the sort tag')
    m.scan(['/4.mp3'], full=False)
    expect(ST not in m.fs, 'removing the final tag removes the table')
    m = Scan(tags); m.fs[ST] = table(old); m.scan(['/3.mp3'])
    expect(read_table(m.fs[ST]) == want_table({k: want[k] for k in ((PERSON, '椎名林檎'), (ALBUM, '無罪モラトリアム'))}), 'a full scan replaces the table')
    m = Scan(tags); m.fs[ST] = table(old); m.scan(['/4.mp3'])
    expect(ST not in m.fs, 'a full scan of a library without sort tags removes it')
    m = Scan(tags); m.fs[ST] = b'junk' * 40; m.scan(['/3.mp3'], full=False)
    expect(len(read_table(m.fs[ST])) == 2, 'a damaged table is replaced by what the folder scan read')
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
    expect(read_table(m.fs[ST]) == want_table({**old, **{k: want[k] for k in ((PERSON, '椎名林檎'), (ALBUM, '無罪モラトリアム'))}}), '... and the next folder scan merges')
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


SECTIONS = [pin_tests, scan_tests, order_tests, page_tests, kana_tests]
