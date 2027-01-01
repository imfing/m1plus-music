"""The Artists, Genres and Composers rules (patch/artists.c, docs/modules/artists.md): the name order and its sections, the artist and genre splits (patch/artsplit.c, patch/genresplit.c), a row's
tap, one artist's row by name, and Cover Flow scoped to an artist or a composer (patch/coverflow.c coverflow_artist). The pages: test/pod/lvgl.py."""
import struct
from harness import *   # noqa: F401,F403  (test/patch.py initialises the harness before loading a module)

HOW = {'SO_IN_ORDER': 1, 'SO_SHUFFLE': 2}   # patch/songops.h


def songs_open(m):
    """The song list drawn by LVGL opens (patch/lvsongs.c lvsongs_open, trapped: ('songs', its class)); without it that window does not (artists_machine)."""
    inner = m._hook
    m.handlers[PSYMS['lvsongs_open']] = 'lvsongs_open'

    def hook(u, address, size, _):
        if m.handlers.get(address) != 'lvsongs_open': return inner(u, address, size, _)
        m.calls.append(('songs', m.word(u.reg_read(UC_MIPS_REG_A0))))
        u.reg_write(UC_MIPS_REG_V0, 0); u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))
    m._hook = hook


def artists_tests(ctx):
    """Artist-scoped coverflow_artist delegation to LVGL Cover Flow."""
    expect = ctx.expect
    m = artists_machine()
    m.handlers[PSYMS["lvcover_artist"]] = "lvcover_artist"
    inner = m._hook
    seen = []
    def hook(u, address, size, _):
        if m.handlers.get(address) == "lvcover_artist":
            seen.append((u.reg_read(UC_MIPS_REG_A1), u.reg_read(UC_MIPS_REG_A2)))
            u.reg_write(UC_MIPS_REG_V0, 0); u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA)); return
        return inner(u, address, size, _)
    m._hook = hook
    artists_tap(m, 0)
    expect(seen == [(0, O["CLASS_ARTISTS"])], f"an artist tap delegates to lvcover_artist ({seen})")

def index_tests(ctx):
    """An artist's albums take the cache key of the library's album of the same name (ASCII case folded, the FIRST
    library row of a name), through an index when there are IDX_MIN or more of them and a scan below that. Both give the
    same keys; the index does far less work on a big library."""
    expect = ctx.expect
    ascii_fold = lambda s: ''.join(c.lower() if c.isascii() else c for c in s)
    def query(m, n):
        deq = m.new_deque([m.class_lists[O['CLASS_ARTISTS']][0]])
        out, outk = m.alloc(4), m.alloc(4); m.setword(out, 0); m.setword(outk, 0)
        got_n = sibling('coverflow')._call_stack(m, 'coverflow_artist_albums', deq, O['CLASS_ARTISTS'], 1, out, (outk,), count=200000000)
        kp = m.word(outk)
        return [m.word(kp + 4 * i) for i in range(got_n)] if kp and got_n == n else None
    def build(lib_n, k):
        m = artists_machine(['Miles Davis'])
        library, lib = [], []
        names = [f'Album {i}' for i in range(lib_n)]
        names[lib_n // 2] = 'ALBUM 7'                      # a later duplicate in another case: the first row (7) wins
        names[lib_n - 2] = 'album 3'                       # ... and again, at the end
        names[10] = 'Éclat'                                # not ASCII: no folding
        for i, nm in enumerate(names):
            artist = f'Lib {i}'
            library.append(m.record(album=nm, artist=artist, path=f'/mnt/mmc/L/{i}/1.flac', rid=i + 1)); lib.append((artist, nm))
        wants = ['album 7', 'ALBUM 3', 'éclat', 'Éclat', 'No such album', 'aLbUm 12'] + [f'Album {lib_n - 1 - j}' for j in range(k)]
        wants = wants[:k] if k < len(wants) else wants
        arts = [m.record(album=w, artist='Miles Davis', path=f'/mnt/mmc/M/{j}/1.flac', rid=500 + j) for j, w in enumerate(wants)]
        m.artist_albums['Miles Davis'] = arts
        m.class_lists[O['CLASS_ALBUMS']] = library; m.showlist = library
        exp = []
        for w in wants:
            row = next((i for i, (_, nm) in enumerate(lib) if ascii_fold(nm) == ascii_fold(w)), None)
            a, nm = lib[row] if row is not None else ('Miles Davis', w)
            exp.append(fnv(fnv(O['FNV_SEED'], a), nm) or 1)
        return m, exp + [0]                                # the All albums card: key 0
    for lib_n, k in ((1000, 16), (1000, 30), (1000, 200), (40, 30)):
        m, exp = build(lib_n, k)
        if PERF: m.count()
        got = query(m, len(exp))
        expect(got == exp, f'{k} artist albums over {lib_n} library albums: every key is the first case-insensitive match\'s (or its own)')
        if PERF: INDEX_COST[(lib_n, k)] = m.icount
        idx = [c for c in m.calls if c[0] == 'calloc' and c[1] == 4 * 2048]
        frees = [c[1] for c in m.calls if c[0] == 'free']
        expect(bool(idx) == (k >= 24 and lib_n == 1000) and all(c[2] in frees for c in idx), f'{k} albums: the index is built only from 24 albums up, and freed')
    # no memory for the index: the scan gives the same keys
    m, exp = build(1000, 200)
    if PERF: m.count()
    m.calloc_fail_size = 4 * 2048
    got = query(m, len(exp))
    expect(got == exp and not [c for c in m.calls if c[0] == 'calloc' and c[1] == 4 * 2048 and c[2]], 'a refused index: the scan finds the same keys')
    if PERF: expect(INDEX_COST[(1000, 200)] < 1500000 and m.icount > 5000000,
           f'200 albums over 1000: {INDEX_COST[(1000, 200)]:,} payload instructions with the index, {m.icount:,} with the scan (10.2 M before the index existed; the index run includes the Title sort of the 200 albums)')


INDEX_COST = {}


def genre_composer_tests(ctx):
    """A genre's tap (its songs: songs_open_genre, or the stock row tap's own sequence where the page does not open) and a composer's in Cover Flow (loadAlbumList(0xf005): class 0xff02)."""
    expect = ctx.expect
    CI = pod.DATA['CLASSINFO'][0]
    names = ('Rock', 'Jazz', 'Unknown Genre')
    for k, (name, unknown) in enumerate(zip(names, (0, 0, 1))):
        m = artists_machine(genres=names); songs_open(m); artists_tap(m, k, O['CLASS_GENRES'])
        expect(('songs', O['CLASS_GENRE_SONGS']) in m.calls and 'loadAlbumList' not in m.names() and ('window_open', 'm1plus_cover') not in m.calls, f'a tap on genre {name!r} opens its songs, not Cover Flow')
        m = artists_machine(genres=names); artists_tap(m, k, O['CLASS_GENRES'])
        nav = [c for c in m.calls if c[0] == 'navigator_to_with_context']
        expect(nav and nav[0][:3] == ('navigator_to_with_context', 'allmusic_page', O['CLASS_GENRE_SONGS']) and m.word(CI) == O['CLASS_GENRE_SONGS']
               and m.read_cstr(CI + O['CLASSINFO_GENRE']) == name and m.u.mem_read(CI + O['CLASSINFO_GENRE_UNKNOWN'], 1)[0] == unknown,
               f'songs window will not open: the stock row tap\'s sequence for {name!r} (classinfo[0] 0xff09, the name at +0x30d, byte +0xc = {unknown}, then allmusic_page 0xff09)')

    # a composer's tap delegates to lvcover_artist with CLASS_COMPOSERS
    comps = ('Mozart', 'Bach', 'Unknown Composer')
    m = artists_machine(composers=comps)
    m.handlers[PSYMS['lvcover_artist']] = 'lvcover_artist'
    inner = m._hook
    seen = []
    def hook(u, address, size, _):
        if m.handlers.get(address) == 'lvcover_artist':
            seen.append((u.reg_read(UC_MIPS_REG_A1), u.reg_read(UC_MIPS_REG_A2)))
            u.reg_write(UC_MIPS_REG_V0, 0); u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA)); return
        return inner(u, address, size, _)
    m._hook = hook
    artists_tap(m, 1, O['CLASS_COMPOSERS'])
    expect(seen == [(1, O['CLASS_COMPOSERS'])] and 'songs' not in m.names(),
           f'a composer tap delegates to lvcover_artist with CLASS_COMPOSERS ({seen})')


def sort_model(names):
    """Independent model: every row but Unknown Artist sorted by (name_sort_key, stock position); Unknown Artist rows keep their stock positions."""
    fixed = [i for i, n in enumerate(names) if n == 'Unknown Artist']
    rest = iter(sorted((i for i in range(len(names)) if i not in fixed), key=lambda k: (name_sort_key(names[k]), k)))
    return [names[i if i in fixed else next(rest)] for i in range(len(names))]


def sections(m, rev=0, tags=1):
    """The section letters of the rows artists_shown listed last (artists_sections into an az_t: its section count at AZ_NSEC, then the first rows and the letters)."""
    al = m.alloc(0x400); m.u.mem_write(al, bytes(0x400))
    rows, order, _, ptr = m.ar_rows
    m.setword(al, len(order))   # az_t.count
    m.setword(STACK + 16, rev); m.setword(STACK + 20, tags)   # rev, tags
    m.call(PSYMS['artists_sections'], a0=al, a1=rows, a2=ptr, a3=len(order), count=400000000)
    n = m.word(al + AZ_NSEC)
    return bytes(m.u.mem_read(al + AZ_NSEC + 4 + 4 * AZ_MAX, n)).decode(), [m.word(al + AZ_NSEC + 4 + 4 * i) for i in range(n)]


AZ_NSEC, AZ_MAX = 4, O['SG_MAX_SEC']   # az_t (patch/azlist.h): count, nsec, then sec_start[], sec_letter[]


def order_tests(ctx):
    """The Name order (docs/modules/artists.md): the album Artist order's rule (ASCII case aside, a leading "The " dropped, ties stable), non-Latin names, digit runs, Z-A, the sections."""
    expect = ctx.expect

    def shown(stock, rev=0):
        nonlocal m
        m = artists_machine(stock)
        return artists_shown(m, rev=rev)
    m = None
    stock = ['the Beatles', 'Zed', 'The Who', 'Theo', 'Them', 'Abba', 'Beach Boys', 'THE ROLLING STONES', 'The', 'The ',
             'Abba', 'abba', 'Miles Davis', 'Unknown Artist']
    want = sort_model(stock)
    got = shown(stock)
    expect(got == want, f'artists sorted: {got}')
    ix = got.index
    expect(ix('Beach Boys') < ix('the Beatles') < ix('Miles Davis') < ix('THE ROLLING STONES') < ix('Them') < ix('Theo') < ix('The Who') < ix('Zed'),
           '"The " (any case) is ignored (Beatles under B, Rolling Stones under R, The Who under W); "Them" and "Theo" are not stripped and file under T')
    expect(got[:3] == ['Abba', 'Abba', 'abba'], 'ties keep the stock order: the two "Abba" rows (stock 5, 10) before "abba" (11)')
    expect(got[-1] == 'Unknown Artist', 'Unknown Artist stays last')
    expect(got.index('The') < got.index('The ') < got.index('Them'),
           '"The" and "The " (nothing after it) are not stripped: they file under T, ahead of "Them"')
    # 41. Non-Latin names: a CJK name is placed by its pinyin initials and a kana name by its romaji initials among the Latin names, an accented Latin letter its base letter, any other script leads with the symbols; only Unknown Artist is fixed.
    stock = ['Zed', '周杰伦', 'The Beatles', 'Abba', 'Мумий Тролль', 'Bob', 'Éric', 'Aaa', 'あいみょん', 'Unknown Artist']
    want = sort_model(stock)
    got = shown(stock)
    expect(got == want, f'mixed scripts: {got}')
    expect(got == ['Мумий Тролль', 'Aaa', 'Abba', 'あいみょん', 'The Beatles', 'Bob', 'Éric', 'Zed', '周杰伦', 'Unknown Artist'],
           'other scripts first by byte (symbols), then the Latin names (あいみょん = "aimyon" after Abba; Éric = "eric" after Bob; Zed before 周杰伦 = "zjl"); Unknown Artist last')
    # 41b. Kana by romaji initial (the Album Artists page listed ヨルシカ under Z), the rest of the non-ASCII names with the symbols under "#".
    stock = ['Zedd', 'ヨルシカ', '米津玄師', 'Ólafur Arnalds', '아이유', '123', 'Yorushika', 'ガール', 'ひかる', 'ーx', 'ヴァ', 'ヲ', 'Éric', 'Eric', 'Beyoncé', 'Mумий Тролль', 'Ångström', '×÷', 'Þór', 'Łódź', 'Æon', 'Straße']
    got = shown(stock)
    expect(got == sort_model(stock), f'kana model: {got}')
    pos = got.index
    expect(pos('123') < pos('×÷') < pos('아이유') < pos('Ångström') and pos('ガール') < pos('Zedd') and pos('ヨルシカ') < pos('Yorushika') < pos('Zedd'),
           f'digits, then non-ASCII with no initial (米津玄師 "mjxs" is a letter), then letters; ヨルシカ reads "yorushika" (a tie with Yorushika: stock order), ガール "garu" under G: {got}')
    expect(pos('Ångström') < pos('Æon') < pos('Beyoncé') < pos('Éric') < pos('Eric') < pos('ガール') < pos('Łódź') < pos('Mумий Тролль') < pos('Ólafur Arnalds') < pos('Straße') < pos('Þór') < pos('Yorushika'),
           f'accented Latin letters file under their base letter (Æ a, Ł l, ß s, Þ t); Éric and Eric tie on "eric": stock order; × ÷ are symbols: {got}')
    letters, starts = sections(m)
    expect(letters == ''.join(sorted(letters)) and letters[0] == '#' and all(l in letters for l in 'AEOSTLYZ') and got[starts[letters.index('Y')]] == 'ヨルシカ',
           f'sections: an accented name has its base letter, ヨルシカ files under Y, not Z ({letters})')
    stock = ['Zed', 'Zebra', '周杰伦', 'Abc', '孙燕姿', 'Sam', 'Bob', '陈奕迅', 'Yo', 'The Chef']
    got = shown(stock)
    expect(got == ['Abc', 'Bob', 'The Chef', '陈奕迅', 'Sam', '孙燕姿', 'Yo', 'Zebra', 'Zed', '周杰伦'] and got == sort_model(stock),
           f'CJK names sort by pinyin initials among the Latin ones (陈奕迅 "cyx" after "Chef", 孙燕姿 "syz" after Sam; Zed before 周杰伦 "zjl"): {got}')
    expect(sections(m)[0] == 'ABCSYZ', f'sections: a CJK name files under its pinyin initial, not "#" ({sections(m)})')
    # The Beatles reaches B across a fixed row
    stock = ['Zed', 'Unknown Artist', 'The Beatles', 'Abba', 'Unknown Artist']
    expect(shown(stock) == ['Abba', 'Unknown Artist', 'The Beatles', 'Zed', 'Unknown Artist'], f'ASCII names are one set across the fixed rows ({shown(stock)})')
    # digit runs by value, digits before letters, symbols before letters, leading white space skipped, ties stable
    stock = ['Vol. 10', 'vol. 2', 'Vol. 1', '  Zed', '2 Pac', '10 Pac', '_&', 'Abc', '007', '7', '  Abc']
    got = shown(stock)
    expect(got == sort_model(stock), f'natural order: {got}')
    expect(got.index('Vol. 1') < got.index('vol. 2') < got.index('Vol. 10'), 'digit runs compare by value ("Vol. 2" before "Vol. 10")')
    expect(got.index('2 Pac') < got.index('10 Pac') < got.index('_&') < got.index('Abc'), 'digits before symbols before letters')
    expect(got.index('Abc') < got.index('  Abc') < got.index('Vol. 1') and got[-1] == '  Zed', 'leading white space is skipped; the equal names keep the stock order (Abc 7, "  Abc" 10)')
    expect(got.index('007') < got.index('7'), 'equal values keep the stock order ("007" is stock row 8, "7" row 9)')

    # Z-A: the mirror, "#" last, the Unknown row still last; and the file that keeps it
    stock = ['the Beatles', 'Zed', 'Abba', 'Miles Davis', '2 Pac', 'Unknown Artist']
    for rev, want, letters in ((0, ['2 Pac', 'Abba', 'the Beatles', 'Miles Davis', 'Zed', 'Unknown Artist'], '#ABMZ'), (1, ['Zed', 'Miles Davis', 'the Beatles', 'Abba', '2 Pac', 'Unknown Artist'], 'ZMBA#')):
        got = shown(stock, rev)
        expect(got == want and sections(m, rev)[0] == letters, f'{"Z-A" if rev else "A-Z"}: {want}, the sections {letters} ({got}, {sections(m, rev)[0]})')
    genres = ('Rock', 'jazz', '周', 'Unknown Genre')
    m = artists_machine(genres=genres)
    expect(artists_shown(m, O['CLASS_GENRES']) == list(genres) and artists_shown(m, O['CLASS_GENRES'], 1) == ['周', 'jazz', 'Rock', 'Unknown Genre'],
           'Genres and Composers keep the stock order; Z-A turns it round, the Unknown row still last')
    expect([m.read_cstr(m.call(PSYMS['artists_sort_file'], a0=O[c], count=100000)).rsplit('/', 1)[1] for c in ('CLASS_ARTISTS', 'CLASS_GENRES', 'CLASS_COMPOSERS')]
           == ['artists-sort', 'genres-sort', 'composers-sort'], 'each page keeps its own order')
    # the Show rows: the stock setting, as the stock switch flips it
    AT = pod.DATA['ARTIST_TYPE'][0]
    at = m.word(AT); m.calls = []
    r = m.call(PSYMS['artists_set_type'], a0=1 - at, count=100000)
    expect(r == 1 and m.word(AT) == 1 - at and ('write_int_config', 1 - at, 'PLAYSET', 'ARTISTTYPE') in m.calls and m.call(PSYMS['artists_set_type'], a0=1 - at, count=100000) == 0,
           'Artists / Album Artists: ARTISTTYPE in memory and in [PLAYSET]; the one already shown does nothing')


def find_tests(ctx):
    """artists_find: one row for a name (Go to Artist, a pin, a Listening Stats row), the caller's own deque of it."""
    expect = ctx.expect
    m = artists_machine()
    for name, want in (('miles davis', 'Miles Davis'), ('Nina Simone', 'Nina Simone'), ('Nobody', None), ('', None), ('Unknown Artist', None)):
        d = m.call(PSYMS['artists_find'], a0=m.cstr(name), count=40000000)
        got = [m.read_cstr(m.word(r + O['REC_TITLE'])) for r in m.deques[d]] if d else None
        expect(got == ([want] if want else None), f'{name!r}: {want!r}, one row (ASCII case aside; the Unknown row is no artist) ({got})')
    m = split_machine()
    d = m.call(PSYMS['artists_find'], a0=m.cstr('John Coltrane & Cannonball Adderley'), count=400000000)
    expect(m.read_cstr(m.word(m.deques[d][0] + O['REC_TITLE'])) == 'John Coltrane', 'the split on: the first name of the field')


AP_DIR = '/mnt/mmc/.m1plus/artists'


def ap_key(name):
    """patch/artistphoto.c ap_key, written again: FNV of the name trimmed, ASCII case folded, without a leading "The "."""
    s = ''.join(chr(ord(c) + 32) if 'A' <= c <= 'Z' else c for c in name.strip(' \t'))
    if len(s) > 4 and s.startswith('the '): s = s[4:].lstrip(' \t')
    h = fnv(O['FNV_SEED'], s)
    return h or 1


def seed_photos(m, names=('Miles Davis', 'Nina Simone'), color=(40, 40, 40)):
    """The -168 file (a flat picture) of each name: an artist's page with a photo in the cache has the circle header."""
    m.load_image = 0
    for n in names:
        p = f'{AP_DIR}/a{ap_key(n):08x}-168.jpg'
        m.files[p] = 5000; m.present.add(p); m.images['file://' + p] = (168, 168, bytes((*color, 255)) * (168 * 168))


SPLIT_FILE, SPLIT_EXC = '/mnt/data/m1plus/library-artist-split', '/mnt/mmc/artist-exceptions.txt'
SPLIT_SONGS = [   # (artist field, album, title)
    ('Miles Davis feat. John Coltrane', 'Kind of Blue', 'So What'),
    ('Miles Davis', 'Bitches Brew', 'Pharaoh'),
    ('john coltrane', 'Blue Train', 'Moment'),
    ('John Coltrane', 'Blue Train', 'Locomotion'),
    ('Simon & Garfunkel', 'Bookends', 'America'),
    ('周杰伦/蔡依林', 'Duet', 'One'),
    ('Jay-Z; Beyoncé', 'Everything Is Love', 'Apeshit'),
    ('Custom & Band', 'Own', 'Song'),
    ('', 'Lost', 'Nameless'),
    ('Miles Davis; John Coltrane & Cannonball Adderley', 'Kind of Blue', 'Blue in Green'),
]


class SplitMachine(ListMachine):
    """The stock deque's copy: _deque_push_back copies the 0x58 byte record and strdups the strings at +4..+0x2c (docs/modules/addresses.md), as the device does."""
    def _hook(self, u, address, size, _):
        if self.handlers.get(address, '') == '_deque_push_back':
            a0, a1 = u.reg_read(UC_MIPS_REG_A0), u.reg_read(UC_MIPS_REG_A1)
            rec = bytearray(bytes(u.mem_read(a1, 0x58)))
            for off in range(4, 0x30, 4):
                p = struct.unpack_from('<I', rec, off)[0]
                if p:
                    t = self.read_cstr(p).encode('latin-1'); a = self.malloc(len(t) + 1)
                    u.mem_write(a, t + b'\0'); struct.pack_into('<I', rec, off, a)
            c = self.malloc(0x58); u.mem_write(c, bytes(rec))
            self.deques.setdefault(a0, []).append(c); self.calls.append(('_deque_push_back', a0, c))
            u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))
            return
        return super()._hook(u, address, size, _)


def split_machine(setting=b'1\n', exceptions=None, songs=SPLIT_SONGS):
    """A library whose artist fields name several artists, the split setting as given (None: no file)."""
    m = artists_machine(artists=('Miles Davis', 'Nina Simone', 'Unknown Artist'), cls=SplitMachine)
    if len(songs) > 2000: m.next = m.malloc(12 << 20)   # (the records and their texts: more than the small data area holds)
    recs, albums, seen = [], [], set()
    for n, (artist, album, title) in enumerate(songs):
        path = f'/mnt/mmc/Lib/{n}.flac'
        recs.append(m.record(album=album, artist=artist, title=title, path=path, name=f'{n}.flac', rid=500 + n)); m.present.add(path)
        if album.lower() not in seen:
            seen.add(album.lower()); albums.append(m.record(album=album, artist=artist, path=path, rid=700 + len(albums)))
    m.class_lists[0xf001] = recs
    m.class_lists[O['CLASS_ALBUMS']] = albums
    if setting is not None: m.fs[SPLIT_FILE] = setting
    if exceptions is not None: m.fs[SPLIT_EXC] = exceptions
    return m


def split_tests(ctx):
    """The artist split (docs/modules/artist-split.md "Split index"): off = the stock rows; on = one row per name from the songs, merged ASCII case-insensitively, exceptions, the artist's albums and songs."""
    expect = ctx.expect
    for off in (None, b'0\n', b'm0\n', b'x\n'):   # off: today's code path, no library scan
        m = split_machine(off)
        expect(artists_shown(m) == ['Miles Davis', 'Nina Simone', 'Unknown Artist'] and not [c for c in m.calls if c[0] == 'loadLocalClassList' and c[1] == 0xf001], f'setting {off!r}: the stock rows, no scan of the songs ({artists_shown(m)})')
    m = split_machine()
    names = artists_shown(m)
    want = ['Beyoncé', 'Cannonball Adderley', 'Jay-Z', 'John Coltrane', 'Miles Davis', 'Simon & Garfunkel', 'Custom', 'Band', '周杰伦', '蔡依林', 'Unknown Artist']
    expect(sorted(names) == sorted(want), f'one row per name, merged ({names})')
    expect(names.count('John Coltrane') == 1 and 'john coltrane' not in names, 'the first spelling seen is the row (John Coltrane, case-merged)')
    expect(names[-1] == 'Unknown Artist', 'Unknown Artist stays last')
    # the mask from the file: "m1" is semicolons alone, so feat. and & stay inside the name
    m = split_machine(b'm1\n')
    names = artists_shown(m)
    expect('Jay-Z' in names and 'Beyoncé' in names and any(n.startswith('Miles Davis feat.') for n in names) and any(n.startswith('John Coltrane &') for n in names), f'm1: semicolons only ({names})')
    # exceptions: the built-in Simon & Garfunkel stays whole (above); the card's file adds a name
    m = split_machine(exceptions=b'# mine\n  Custom & Band \r\n\n')
    names = artists_shown(m)
    expect('Custom & Band' in names and 'Custom' not in names and 'Band' not in names, f'the card file keeps Custom & Band whole ({names})')
    m = split_machine()
    names = artists_shown(m)
    expect('Custom' in names and 'Band' in names and 'Custom & Band' not in names, f'without the file it splits ({names})')
    # an artist's albums, songs, Play and an album's tap
    def row_of(m, name, unknown=False):
        r = artist_rec(m, name, -1 if unknown else 3); m.setword(r + O['REC_CLASS'], 0x41535031); return r
    def paths(m, recs): return [m.read_cstr(m.word(r + O['REC_PATH'])) for r in recs]
    lib = lambda *ix: [f'/mnt/mmc/Lib/{i}.flac' for i in ix]
    m = split_machine()
    row = row_of(m, 'John Coltrane')
    m.calls = []
    m.call(PSYMS['songs_artist_list'], a0=row, a1=O['CLASS_ARTISTS'], count=400000000)
    show = m.word(pod.DATA['PDEQ_SHOWLIST'][0])
    expect(paths(m, m.deques[show]) == lib(0, 2, 3, 9), f"Coltrane's songs, in library order, under every spelling and as a featured name ({paths(m, m.deques[show])})")
    expect([c for c in m.calls if c[0] == 'loadAlbumList'][0][3] == 'John Coltrane' and m.word(pod.DATA['CLASSINFO'][0]) == O['CLASS_ARTIST_SONGS'], 'the browsing record is set as the stock artist songs page leaves it (class 0xff11, the artist)')
    row = row_of(m, 'Unknown Artist', True)
    m.call(PSYMS['songs_artist_list'], a0=row, a1=O['CLASS_ARTIST_ALBUMS'], count=400000000)
    expect(paths(m, m.deques[m.word(pod.DATA['PDEQ_SHOWLIST'][0])]) == lib(8), 'the Unknown Artist row lists the songs with no artist')
    # Play and Shuffle (songs_play_artist) queue exactly the artist's songs
    def play(m, name, how):
        m.mode = 0; m.calls = []
        return m.call(PSYMS['songs_play_artist'], a0=row_of(m, name), a1=O['CLASS_ARTISTS'], a2=HOW[how], count=2000000000)
    m = split_machine()
    play(m, 'John Coltrane', 'SO_IN_ORDER')
    expect(m.played and paths(m, m.played[0]) == lib(0, 2, 3, 9) and m.played[1] == 0 and not [c for c in m.calls if c[0] == 'loadSongList']
           and all(m.word(r + O['REC_CLASS']) == O['CLASS_ALL_SONGS'] for r in m.played[0]), f'Play: exactly his songs, class All Songs (so a restart resumes the track), no stock query of the queue ({m.played and paths(m, m.played[0])})')
    play(m, 'John Coltrane', 'SO_SHUFFLE')
    expect(m.played and sorted(paths(m, m.played[0])) == lib(0, 2, 3, 9) and m.fs.get('/mnt/data/m1plus/playback-shuffle') == b'1\n', 'Shuffle: the same songs with the flag on')
    # an album tap: the library album's own page (class 0xf003 and its row), not a browsing record keyed on the name
    m = split_machine()
    row = row_of(m, 'John Coltrane')
    out, outk = m.alloc(4), m.alloc(4); m.setword(out, 0); m.setword(outk, 0)
    m.call(PSYMS['as_albums'], a0=row, a1=0, a2=out, a3=outk, count=400000000)
    albs = m.deques[m.word(out)]
    m.calls = []
    m.call(PSYMS['as_open_album'], a0=albs[1], count=400000000)
    nav = [c for c in m.calls if c[0] == 'navigator_to_with_context' and c[1] == 'albuminfo_page']
    expect(nav and nav[0][2:] == (0xf003, 2), f"the second of Coltrane's albums (Blue Train) opens as library album 2 ({nav})")
    expect(not [c for c in m.calls if c[0] == 'loadLocalClassList' and c[1] == 0xf001], 'and the songs are not read again for it')
    tries = [c[0] for c in m.calls if c[0] in ('album_open', 'loadAlbumList')]
    expect(tries == ['album_open', 'loadAlbumList'], f'our page that will not open is tried once, then the albums are read once for the stock page ({tries})')
    m.calls = []
    expect(m.call(PSYMS['as_open_album'], a0=albs[2], count=400000000) == 0xffffffff and not [c for c in m.calls if c[0].startswith('navigator')], 'the All Songs record is not an album')

    # Cover Flow's and the Albums page's list (coverflow_artist_albums asks as_albums): the library album rows holding his songs, the All Songs card last with their cache keys
    m = split_machine()
    row = row_of(m, 'John Coltrane')
    out, outk = m.alloc(4), m.alloc(4); m.setword(out, 0); m.setword(outk, 0)
    n = m.call(PSYMS['as_albums'], a0=row, a1=1, a2=out, a3=outk, count=400000000)
    albs, keys = m.deques[m.word(out)], m.word(outk)
    expect(n == 3 and [m.read_cstr(m.word(r + O['REC_ALBUM'])) for r in albs[:2]] == ['Kind of Blue', 'Blue Train'] and m.word(albs[2] + O['REC_ID']) == O['ID_ALL_SONGS'] & 0xffffffff
           and keys and m.word(keys + 8) == 0 and m.word(keys) and m.word(keys + 4), f'Cover Flow: two albums and the All Songs card, keyed ({n})')
    # back on the page the rows are built again and compared (artists_changed)
    m = split_machine(); artists_shown(m)
    same = m.call(PSYMS['artists_changed'], a0=O['CLASS_ARTISTS'], a1=1, a2=m.ar_rows[0], a3=len(m.ar_rows[1]), count=2000000000)
    m.class_lists[0xf001] = [r for r in m.class_lists[0xf001] if m.read_cstr(m.word(r + O['REC_ARTIST'])) != 'Custom & Band']
    other = m.call(PSYMS['artists_changed'], a0=O['CLASS_ARTISTS'], a1=1, a2=m.ar_rows[0], a3=len(m.ar_rows[1]), count=2000000000)
    expect((same, other) == (0, 1) and 'Custom' not in artists_shown(m), f'the same library: the same rows; two names with no songs left: another list ({same}, {other})')

    # one field naming four artists lists all four (the index holds up to eight names a song)
    m = split_machine(songs=[('Alpha; Beta; Gamma; Delta', 'Quartet', 'One')])
    names = artists_shown(m)
    expect(sorted(names) == ['Alpha', 'Beta', 'Delta', 'Gamma'], f'a four-name tag: every name is a row ({names})')
    # an artist whose songs have no album tag: no albums, but the All Songs record is kept (as the stock list), so his songs open and play
    m = split_machine(songs=[('Solo', '', 'Loose 1'), ('Solo', '', 'Loose 2')])
    row = row_of(m, 'Solo')
    out, outk = m.alloc(4), m.alloc(4); m.setword(out, 0); m.setword(outk, 0)
    n = m.call(PSYMS['as_albums'], a0=row, a1=1, a2=out, a3=outk, count=400000000)
    albs = m.deques.get(m.word(out), [])
    expect(n == 1 and len(albs) == 1 and m.word(albs[0] + O['REC_ID']) == O['ID_ALL_SONGS'] & 0xffffffff, f'no album tags: the All Songs card alone is the list ({n}, {len(albs)})')
    m = split_machine(songs=[('Solo', '', 'Loose 1'), ('Solo', '', 'Loose 2')])
    play(m, 'Solo', 'SO_IN_ORDER')
    expect(m.played and len(m.played[0]) == 2, 'no album tags: Play queues his songs')
    # a single-album artist: the card is kept in the list but not counted, so Cover Flow's Songs button stays
    m = split_machine(songs=[('Solo', 'Only Album', 'One'), ('Solo', 'Only Album', 'Two')])
    row = row_of(m, 'Solo')
    out, outk = m.alloc(4), m.alloc(4); m.setword(out, 0); m.setword(outk, 0)
    n = m.call(PSYMS['as_albums'], a0=row, a1=1, a2=out, a3=outk, count=400000000)
    albs = m.deques.get(m.word(out), [])
    expect(n == 1 and len(albs) == 2 and m.word(albs[1] + O['REC_ID']) == O['ID_ALL_SONGS'] & 0xffffffff, f'one album: counted once, the All Songs record kept after it ({n}, {len(albs)})')

    # a larger library: 20,000 songs by 6,000 names, a fifth of the fields naming two or three (the cost the doc reports; the instruction counts need PERF=1)
    songs = []
    for i in range(20000):
        a = f'Artist {i % 6000:04d}'
        if i % 5 == 0: a += f' feat. Guest {i % 1500:04d}'
        elif i % 7 == 0: a += f'; Artist {(i * 7) % 6000:04d} & Artist {(i * 13) % 6000:04d}'
        songs.append((a, f'Album {i % 2500:04d}', f'Title {i}'))
    m = split_machine(songs=songs)
    expect(artists_shown(m)[:2] == ['Artist 0000', 'Artist 0001'], 'the big library: the rows are in name order')
    if PERF:
        m.count(); m.call(PSYMS['as_rows'], count=2000000000); print(f'artist split: as_rows alone (split, merge, rows): {m.icount:,}')
    if PERF: m.count()
    play(m, 'Artist 0042', 'SO_IN_ORDER')
    if PERF: print(f'artist split: Play (its songs, the queue): {m.icount:,}')
    expect(m.played and all(m.read_cstr(m.word(r + O['REC_ARTIST'])).startswith('Artist 0042') or 'Artist 0042' in m.read_cstr(m.word(r + O['REC_ARTIST'])) for r in m.played[0]) and len(m.played[0]) >= 3, 'the big library: Play queues only his songs')


GS_FILE, GS_EXC = '/mnt/data/m1plus/library-genre-split', '/mnt/mmc/genre-exceptions.txt'
GS_TAGS = ('Rock', 'rock; Pop', 'Pop; Jazz', 'R&B', 'Folk, World, & Country', 'Rock/Pop', 'Pop/Rock', 'ambient;electronic', 'Unknown Genre')


def gsplit_machine(setting=b'1\n', exceptions=None, tags=GS_TAGS, artist_exceptions=None):
    """The Genres page (the stock list is one row per distinct tag) with the genre split setting as given (None: no file)."""
    m = artists_machine(genres=tags, cls=SplitMachine)
    if setting is not None: m.fs[GS_FILE] = setting
    if exceptions is not None: m.fs[GS_EXC] = exceptions
    if artist_exceptions is not None: m.fs[SPLIT_EXC] = artist_exceptions
    return m


def gsplit_tests(ctx):
    """The genre split (docs/modules/artist-split.md "Split Genres"): off = the stock rows; on = one row per name from the stock genre list, semicolons only by default, merged ASCII case-insensitively, first spelling kept, sorted, the card's exceptions, a tap on our Songs page."""
    expect = ctx.expect
    genres = lambda m, rev=0: artists_shown(m, O['CLASS_GENRES'], rev)
    stock = list(GS_TAGS)
    for off in (None, b'0\n', b'm0\n', b'o1\n', b'x\n'):
        m = gsplit_machine(off)
        expect(genres(m) == stock, f'setting {off!r}: the stock rows ({genres(m)})')
    m = gsplit_machine()
    names = genres(m)
    want = ['ambient', 'electronic', 'Folk, World, & Country', 'Jazz', 'Pop', 'Pop/Rock', 'R&B', 'Rock', 'Rock/Pop', 'Unknown Genre']
    expect(names == want, f'one row per name, merged, sorted A-Z with the Unknown row last, only semicolons split ({names})')
    expect(names.count('Pop') == 1 and names.count('Rock') == 1, 'the first spelling seen is the row (Rock, Pop)')
    m = gsplit_machine(b'm3\n')   # semicolon and slash
    names = genres(m)
    expect('Rock/Pop' not in names and 'Pop/Rock' not in names and names.count('Pop') == 1 and names.count('Rock') == 1, f'm3: the slash splits too ({names})')
    m = gsplit_machine(b'm3\n', exceptions=b'# mine\n  Rock/Pop \r\n\n')
    names = genres(m)
    expect('Rock/Pop' in names and 'Pop/Rock' not in names, f'the card file keeps Rock/Pop whole, an unlisted Pop/Rock splits ({names})')
    BI = ('r&b', 'Folk, World, & Country', 'Hip-Hop/Rap; Singer/Songwriter', 'R&B/Soul', 'Soul & Funk', 'Drum & Bass, Jungle', 'Simon & Garfunkel', 'Mine & Yours', 'Jazz+Funk')
    m = gsplit_machine(b'm143\n', tags=BI)   # every separator on: the built-in genres stay whole wherever they stand, and only their own bytes are protected
    names = genres(m)
    expect(names == ['Drum & Bass', 'Folk, World, & Country', 'Funk', 'Garfunkel', 'Hip-Hop', 'Jazz', 'Jungle', 'Mine', 'r&b', 'Rap', 'Simon', 'Singer/Songwriter', 'Soul', 'Yours'],
           f'm143: the built-in genre exceptions stay whole (R&B/Soul gives R&B and Soul, merged with r&b); names joining two genres (Hip-Hop/Rap, Jazz+Funk) and the artist exceptions split ({names})')
    m = gsplit_machine(b'm143\n', tags=('Rhythm & Blues', 'Rock & Roll', 'Folk, World & Country', 'Stage & Screen', 'Brass & Military', 'Brass & Woodwinds', 'Devotional & Spiritual', 'Fitness & Workout', 'Praise & Worship',
                                        'Slowed & Reverb', 'Melodic House & Techno'))
    expect(len(genres(m)) == 11 and not any(n in genres(m) for n in ('Rock', 'Roll', 'Folk', 'Stage', 'Brass', 'Techno')), f'm143: every other built-in name is one row ({genres(m)})')
    m = gsplit_machine(b'm143\n', tags=BI, exceptions=b'Mine & Yours\n', artist_exceptions=b'Soul & Funk\n')
    names = genres(m)
    expect('Mine & Yours' in names and 'Drum & Bass' in names and 'Soul & Funk' not in names, f'genre-exceptions.txt adds to the built-in names; artist-exceptions.txt is not read for genres ({names})')
    WORDS = ['Drum and Bass', 'Rock feat. Pop', 'A x B', 'C with D', 'E vs. F']
    m = gsplit_machine(b'm880\n', tags=WORDS)   # the word separators' bits (0x370) are not a genre's: the mask reads 0, the stock rows
    expect(genres(m) == WORDS and m.call(PSYMS['gs_mask'], count=2000000) == 0, f'm880: a genre never splits on feat., vs., x, with or and ({genres(m)})')
    m = gsplit_machine(exceptions=b'ambient;electronic\n')
    expect('ambient;electronic' in genres(m) and 'ambient' not in genres(m), 'a whole tag listed on the card stays one row')
    # a tap opens the songs of the split name; a window that will not open does nothing (the stock query on a split name finds nothing)
    for name in ('Pop', 'Unknown Genre'):
        m = gsplit_machine(); songs_open(m); artists_tap(m, genres(m).index(name), O['CLASS_GENRES'])
        expect(('songs', O['CLASS_GENRE_SONGS']) in m.calls and 'loadAlbumList' not in m.names() and 'navigator_to_with_context' not in m.names(), f'a tap on the split genre {name!r} opens its songs')
    m = gsplit_machine(); artists_tap(m, genres(m).index('Pop'), O['CLASS_GENRES'])
    expect('navigator_to_with_context' not in m.names(), 'a window that will not open: no stock page on a split name')
    m = gsplit_machine(setting=None); artists_tap(m, 0, O['CLASS_GENRES'])
    expect('navigator_to_with_context' in m.names(), 'the setting off: the stock row takes the stock sequence')
    # back in front: the same library keeps the rows, a tag gone takes its names with it; each fresh index is freed
    m = gsplit_machine(); genres(m)
    same = m.call(PSYMS['artists_changed'], a0=O['CLASS_GENRES'], a1=1, a2=m.ar_rows[0], a3=len(m.ar_rows[1]), count=2000000000)
    freed = m.names().count('_create_deque') == m.names().count('deque_destroy')
    m.class_lists[O['CLASS_GENRES']] = [r for r in m.class_lists[O['CLASS_GENRES']] if m.read_cstr(m.word(r + O['REC_TITLE'])) != 'Pop; Jazz']
    other = m.call(PSYMS['artists_changed'], a0=O['CLASS_GENRES'], a1=1, a2=m.ar_rows[0], a3=len(m.ar_rows[1]), count=2000000000)
    expect((same, other, freed) == (0, 1, True) and 'Jazz' not in genres(m) and 'Pop' in genres(m), f'a name no tag holds any more is gone ({same}, {other}, {freed})')
    # a name in CJK sorts by its pinyin initial among the Latin ones (the Artists page's order), so the section letters stay in order; the Unknown row stays last
    m = gsplit_machine(tags=('Blues; Zed', 'Dub', '春', 'Unknown Genre'))
    names = genres(m)
    expect(names == ['Blues', '春', 'Dub', 'Zed', 'Unknown Genre'], f'春 (pinyin C) sorts between B and D, Unknown last ({names})')
    # a 129-byte tag still names its second name, a 255-byte name is one whole row, a name beyond 255 bytes is dropped (the tag's other names stay; a tag left with none is the Unknown row's),
    # a tag beyond 300 bytes names nothing, and '_' stays a plain character
    m = gsplit_machine(tags=('x' * 123 + '; Jazz', 'w' * 255, 'v' * 256, 'Soul; ' + 'u' * 256, 'y' * 294 + '; Blues', 'Rock; 80s_', 'Rock; 80sX'))
    names = genres(m)
    expect(names[:5] == ['80s_', '80sX', 'Jazz', 'Rock', 'Soul'] and len(names) == 8 and names[5].startswith('wwww') and names[6].startswith('xxxx') and names[7] == 'Unknown Genre',
           f'a 129-byte tag still names Jazz; a 255-byte name is a row; names beyond 255 bytes are dropped (Soul stays, a tag left with none is Unknown); a tag beyond 300 bytes names nothing; "80s_" and "80sX" stay two rows ({[n[:12] for n in names]})')
    # an index the build made with no row (every tag beyond 300 bytes) is an empty page, never the stock rows (whose taps would ask a cut name)
    m = gsplit_machine(tags=('q' * 301,))
    expect(genres(m) == [], f'only overlong tags: an empty split page, not the stock rows ({[n[:12] for n in genres(m)]})')
    # the Z-A switch reverses the split rows and keeps the Unknown row last
    m = gsplit_machine()
    names = genres(m, 1)
    expect(names[:2] == ['Rock/Pop', 'Rock'] and names[-1] == 'Unknown Genre', f'Z-A: the split rows reversed, the Unknown row last ({names})')


def split_lookup_tests(ctx):
    """The split's other entry points (docs/modules/artist-split.md "Split index"): Now Playing's Go to Artist gets the first name's row (as_first_row), the Home photo pass keys an album by its first name (as_session, as_lead)."""
    expect = ctx.expect
    def u8(t): return t.encode('latin-1').decode('utf-8')
    def first(m, field):
        d = m.call(PSYMS['as_first_row'], a0=m.cstr(field), count=4000000)
        if not d: return None
        r = m.deques[d][0]
        return (u8(m.read_cstr(m.word(r + O['REC_TITLE']))), u8(m.read_cstr(m.word(r + O['REC_ARTIST']))), m.word(r + O['REC_ID']), m.word(r + O['REC_CLASS']), len(m.deques[d]))
    m = split_machine()
    expect(first(m, 'Miles Davis feat. John Coltrane') == ('Miles Davis', 'Miles Davis', 1, 0x41535031, 1) and first(m, '周杰伦/蔡依林')[0] == '周杰伦' and first(m, 'Simon & Garfunkel')[0] == 'Simon & Garfunkel'
           and first(m, 'Beyoncé')[0] == 'Beyoncé' and first(m, '') is None, 'Go to Artist: the first name as a marked one-row deque (a name that is one stays; an exception stays whole; no name: none)')
    expect(first(split_machine(b'm1\n'), 'A & B; C') [0] == 'A & B' and first(split_machine(b'm4\n'), 'A & B; C')[0] == 'A', 'the mask decides what the first name is')
    for off in (None, b'0\n', b'o23\n', b'm0\n'):
        expect(first(split_machine(off), 'A feat. B') is None, f'setting {off!r}: Go to Artist keeps the stock lookup (no row)')
    m = split_machine(exceptions=b'Custom & Band\n')
    buf = m.malloc(256)
    expect(m.call(PSYMS['as_lead'], a0=m.cstr('A feat. B'), a1=buf, a2=256, count=4000000) == 0, 'no session: no lead name')
    expect(m.call(PSYMS['as_session'], a0=1, count=4000000) == 1, 'a session opens while the setting is on')
    got = []
    for f in ('A feat. B', 'Custom & Band', 'Solo', '周杰伦/蔡依林', ''):
        got.append(u8(m.read_cstr(buf)) if m.call(PSYMS['as_lead'], a0=m.cstr(f), a1=buf, a2=256, count=4000000) else None)
    expect(got == ['A', 'Custom & Band', 'Solo', '周杰伦', None], f'the pass keys an album by its first name, the card exceptions kept whole ({got})')
    expect(m.call(PSYMS['as_lead'], a0=m.cstr('A feat. B'), a1=buf, a2=1, count=4000000) == 0, 'a name that does not fit gives none')
    m.call(PSYMS['as_session'], a0=0, count=4000000)
    expect(m.call(PSYMS['as_lead'], a0=m.cstr('A feat. B'), a1=buf, a2=256, count=4000000) == 0, 'the session ended: no lead name')
    expect(split_machine(None).call(PSYMS['as_session'], a0=1, count=4000000) == 0, 'setting off: no session')


SECTIONS = [artists_tests, index_tests, genre_composer_tests, order_tests, find_tests, split_tests, gsplit_tests, split_lookup_tests]
