"""Search engine (patch/search.c, docs/modules/search.md): folding (case, Latin diacritics, hiragana / katakana, half and full width, NFD),
matching (every term, any order, any field, qualities, incremental filter, Pinyin initials, Split Artists), chips and Top Results ranking/caps,
recent search history, source search queries, favourites star and sheet actions, title matcher (search_titles_*), and LVGL entry delegation.
The LVGL Search page itself is tested in test/pod/lvsearch.py. Helpers (RAW, ASSET, D, SC_YOFF, LIST_Y0, PY_DICT_PATH, PINYIN, search_widgets,
page_machine) are also imported by test/pod/autoeq.py, test/pod/pcfind.py and test/pod/lvsearch.py."""
import os, re, struct
from harness import *   # noqa: F401,F403  (test/patch.py initialises the harness before loading a module)
import awtk_ui
import mod_icons
import pod_search as PS
from awtk_text import Ttf, StbText

RAW = os.path.join(WORK, 'rootfs', 'release', 'assets', 'default', 'raw')
ASSET = os.path.join(RAW, 'ui', 'm1plus_search.bin')
FONT = Ttf(os.path.join(RAW, 'fonts', 'default.ttf'))
D = PS.D
ALL, ARTISTS, ALBUMS, PLAYLISTS = O['CLASS_ALL_SONGS'], O['CLASS_ARTISTS'], O['CLASS_ALBUMS'], O['CLASS_PLAYLISTS']
SHOWLIST = pod.DATA['PDEQ_SHOWLIST'][0]
SC_YOFF = O['SC_YOFF']
LIST_Y0 = 30 + D['SE_LIST_Y']          # the list's top on the screen: the status bar and the page's own top bar
ROW_H, LIST_H = D['SE_ROW_H'], D['SE_LIST_H']
ARTIST, ALBUM, SONG, PLAYLIST = 0, 1, 2, 3
CH_TOP, CH_ARTISTS, CH_ALBUMS, CH_SONGS, CH_PLAYLISTS = range(5)
CAPS = {ARTIST: D['SE_CAP_ARTISTS'], ALBUM: D['SE_CAP_ALBUMS'], SONG: D['SE_CAP_SONGS'], PLAYLIST: D['SE_CAP_PLAYLISTS']}
PY_DICT_PATH = '/release/assets/default/raw/data/gpinyin.dat'   # PINYIN_DICT (patch/keyboard.h)
NDREC = '/mnt/mmc/.m1plus/subsonic/search-history'
REC_FILE, REC_TMP = '/mnt/data/m1plus/search-history', '/mnt/data/m1plus/search-history.tmp'
REC_MAX = D['SE_REC_MAX']

PINYIN = {'周': ['zhou'], '杰': ['jie'], '伦': ['lun'], '七': ['qi'], '里': ['li'], '香': ['xiang'], '林': ['lin'], '俊': ['jun'], '晴': ['qing'], '天': ['tian'], '银': ['yin'],
          '行': ['hang', 'heng', 'xing'], '走': ['zou'], '歌': ['ge'], '大': ['da', 'dai']}   # 精 and 选 are not in it: a character the dictionary lacks stays as it is


def big_record(m, album, artist, path, title, name, rid):
    """A song record on the emulated heap (a big library does not fit the 1 MB the page's other records come from)."""
    r = m.malloc(REC_SIZE); m.u.mem_write(r, bytes(REC_SIZE))
    def s(text):
        a = m.malloc(len(text.encode()) + 1); m.u.mem_write(a, text.encode() + b'\0'); return a
    m.setword(r + O['REC_ID'], rid); m.setword(r + O['REC_TYPE'], 8)
    for off, text in ((O['REC_PATH'], path), (O['REC_TITLE'], title), (O['REC_ALBUM'], album), (O['REC_ARTIST'], artist), (O['REC_NAME'], name)): m.setword(r + off, s(text))
    return r


def width(t, px=18): return StbText(FONT, px).layout(t)[1]


def search_widgets(m, window=0x20003000, asset=ASSET, key='m1plus_search', list_y=None):
    """The Search-shaped page's widgets on machine m (shared by test/pod/autoeq.py for m1plus_autoeq)."""
    px = {}
    page = next(p for p in pod_pages.PAGES if p.key == key)
    for w in (awtk_ui.parse(open(asset, 'rb').read()) if os.path.exists(asset) else pod_ui.build_page(page)).walk():
        if not w.name: continue
        h = m.widget(w.name)
        px[h] = int(w.get('style:normal:font_size') or 18)
        if w.name not in ('kb_pad', 'kb_strip', 'kb_cands', 'se_scrollview'):
            m.rect(h, w.x, w.y, w.w, w.h)
        m.props[(h, 'visible')] = 0 if w.get('visible') == 'false' else 1
        m.props[(h, 'sensitive')] = 0 if w.get('sensitive') == 'false' else 1
    m.measure_w = lambda h, t: width(t, px.get(h, 18))
    win, lv, sv, view = m.alloc(0x80), m.widgets['se_listview'], m.alloc(0x180), m.widgets['view_grid']
    for w in (lv, view): m.u.mem_write(w, bytes(0x80))
    m.u.mem_write(sv, bytes(0x180))
    LY = D['SE_LIST_Y'] if list_y is None else list_y
    for w, y, h, parent in ((win, 30, 450, 0), (lv, LY, LIST_H, win), (sv, 0, LIST_H, lv), (view, 0, LIST_H, sv)):
        for off, v in ((4, y), (8, 320), (0xc, h), (0x44, parent)): m.setword(w + off, v)
    m.setword(sv + 8, 310)
    m.widgets['se_scrollview'] = sv
    m.mem_geometry, m.live_scroll = True, frozenset({sv})
    m.sv, m.view, m.lv = sv, view, lv
    m.canvas = m.alloc(0x80); m.oy_canvas = m.canvas
    m.window = window; m.windows[key] = window; m.top_main = window
    m.load_image = 0
    m.images['p_default'] = (24, 24, bytes((0x40, 0x40, 0x40, 255)) * (24 * 24))
    m.strings['album'] = 'Album'
    return m


def page_machine(songs=(), artists=(), albums=(), playlists=(), window=0x20003000, covers=(), pinyin=None, cls=ListMachine):
    """A machine with a library: songs [(title, artist, album)], artists [name], albums [(album, artist)], playlists [name].
    covers: (artist, album) pairs that have a cover file in the cache. Also imported by test/pod/pcfind.py."""
    m = search_widgets(cover_machine(albums=0, cls=cls), window)
    big = len(songs) > 500
    m.class_lists[ARTISTS] = [artist_rec(m, a, i + 1) for i, a in enumerate(artists)]
    m.class_lists[ALBUMS] = [m.record(album=al, artist=ar, path=f'/mnt/mmc/lib/{i}/1.flac', title=al, rid=i + 1) for i, (al, ar) in enumerate(albums)]
    m.songs = [big_record(m, al, ar, f'/mnt/mmc/m/{i}.flac', t, f'{i}.flac', i + 1) if big else m.record(album=al, artist=ar, path=f'/mnt/mmc/m/{i}.flac', title=t, name=f'{i}.flac', rid=i + 1)
               for i, (t, ar, al) in enumerate(songs)]
    m.class_lists[ALL] = m.songs
    m.playlists = [m.record(album='', artist='', path='', title=n, name='', rid=i + 1) for i, n in enumerate(playlists)]
    for i, r in enumerate(m.playlists): m.setword(r + O['REC_DISC'], 40 + i)
    m.present.update(f'/mnt/mmc/m/{i}.flac' for i in range(len(songs)))
    for ar, al in covers:
        p = art_file(album_key(ar, al)); m.present.add(p); m.files[p] = 4096
        m.images['file://' + p] = (24, 24, struct.pack('<I', 0xff3070a0) * (24 * 24))
    m.stock_songlist = True
    m.showlist = m.songs
    if pinyin is not None: install_pinyin(m, pinyin)
    return m


def install_pinyin(m, pinyin):
    m.present.add(PY_DICT_PATH); m.py_dict = pinyin; m.py_ids = {}
    m.handlers.update({0x5c1c54: 'py_lemma_id', 0x5c1a84: 'py_splids', 0x5cacdc: 'py_spelling'})


def _read_utf8(m, addr):
    if not addr: return ''
    b = bytes(m.u.mem_read(addr, 256))
    return b[:b.index(0)].decode('utf-8', 'replace') if 0 in b else b.decode('utf-8', 'replace')


def eng_open(m, scope=0, src=0):
    return m.call(PSYMS['se_eng_open'], a0=scope & 0xffffffff, a1=src, count=40000000)


def eng_close(m):
    m.call(PSYMS['se_eng_close'], count=40000000)


def opened(*a, scope=0, **k):
    """Open the shared search engine (se_eng_open) on a library machine."""
    m = page_machine(*a, **k)
    assert eng_open(m, scope=scope) == 0
    return m


def typed(m, text):
    m.call(PSYMS['se_eng_apply'], a0=m.cstr(text), count=900000000)


def chip(m, k):
    m.call(PSYMS['se_eng_chip'], a0=k, count=900000000)


def row_info(m, r):
    """se_eng_row(r, &kind, &idx, title, sub, &star) -> (rec, kind, idx, title, sub, star)."""
    kp, ip, tp, sp, stp = m.alloc(4), m.alloc(4), m.alloc(160), m.alloc(160), m.alloc(4)
    m.setword(STACK + 16, sp); m.setword(STACK + 20, stp)
    rec = m.call(PSYMS['se_eng_row'], a0=r, a1=kp, a2=ip, a3=tp, count=4000000)
    return rec, m.s32(kp), m.word(ip), _read_utf8(m, tp), _read_utf8(m, sp), m.s32(stp)


def rows(m):
    """The rows of the selected chip via se_eng_nrows / se_eng_row: [(kind, record index)]."""
    n = m.call(PSYMS['se_eng_nrows'], count=400000)
    assert 0 <= n <= D['SE_MAX_ROWS'], n
    out = []
    for i in range(n):
        _, k, idx, _, _, _ = row_info(m, i)
        out.append((k, idx))
    return out


def titles(m, kind=None):
    """The titles of the rows (of a kind), from se_eng_row."""
    n = m.call(PSYMS['se_eng_nrows'], count=400000)
    out = []
    for i in range(n):
        _, k, _, t, _, _ = row_info(m, i)
        if kind is None or k == kind: out.append(t)
    return out


def titles_all(m, chip_k):
    chip(m, chip_k)
    t = titles(m)
    chip(m, CH_TOP)
    return t


def recs(m):
    n = m.call(PSYMS['se_eng_nrec'], count=400000)
    return [_read_utf8(m, m.call(PSYMS['se_eng_rec'], a0=i, count=400000)) for i in range(n)]


def fold(m, text, max_=160):
    """se_fold(text, out, max): the folded code points."""
    s = m.cstr(text); out = m.alloc(4 * (max_ + 2))
    n = m.call(PSYMS['se_fold'], a0=s, a1=out, a2=max_, count=2000000)
    cps = struct.unpack(f'<{n + 1}I', m.u.mem_read(out, 4 * (n + 1)))
    assert cps[-1] == 0, 'the folded text is NUL terminated'
    return ''.join(map(chr, cps[:-1]))


def fold_tests(ctx):
    """The folding: case, Latin diacritics, kana, widths, marks."""
    expect = ctx.expect
    m = Machine()
    cases = [
        ('Beyoncé', 'beyonce'), ('ÀÁÂÃÄÅ àáâãäå', 'aaaaaa aaaaaa'), ('Müller ÜBER', 'muller uber'), ('Straße', 'strasse'), ('Ørsted', 'orsted'),
        ('Æon æon', 'aeon aeon'), ('Łódź', 'lodz'), ('Þór', 'thor'), ('Œuvre', 'oeuvre'), ('Đorđe', 'dorde'), ('Çağlar', 'caglar'), ('İstanbul ıi', 'istanbul ii'),
        ('Ñandú', 'nandu'), ('Zażółć', 'zazolc'), ('Nguyễn Ánh', 'nguyen anh'), ('Ǎǐǒǔ', 'aiou'), ('ŠČŘŽ šč', 'scrz sc'),
        ('Café Müller', 'cafe muller'),                               # NFD: the combining marks go
        ('ЁЛКА Йод', 'елка йод'), ('ΑΘΗΝΑ Άλφα', 'αθηνα αλφα'),         # Cyrillic and Greek lower case; ё is е
        ('ＡＢＣ１２３ ａｂｃ', 'abc123 abc'), ('a　b c\td', 'a b c d'), # full-width Latin, every kind of space
        ('Don’t “Stop”', 'don\'t "stop"'), ('A–B', 'a-b'),
        ('周杰伦 Jay', '周杰伦 jay'), ('Café del Mar', 'cafe del mar'), ('', ''),
        ('カタカナ', 'かたかな'), ('ひらがな', 'ひらがな'), ('ｶﾀｶﾅ', 'かたかな'), ('ｱｲｳｴｵｦﾝ', 'あいうえおをん'), ('ｧｨｩｪｫｬｭｮｯ', 'ぁぃぅぇぉゃゅょっ'),
        ('ｶﾞｷﾞｸﾞ', 'がぎぐ'), ('ﾊﾟﾋﾟ ﾊﾞ', 'ぱぴ ば'), ('ｳﾞ', 'ゔ'), ('ヴァイオリン', 'ゔぁいおりん'), ('ガ ヅ', 'が づ'), ('ハ゜', 'ぱ'),
        ('が ぱ ゔ', 'が ぱ ゔ'), ('カ゛', 'が'), ('ー・', 'ー・'), ('ヽヾ', 'ゝゞ'), ('ﾆｭｰｽ', 'にゅーす'),
        ('か', 'か'), ('ゆ゙', 'ゆ゙'.replace('゙', '')),
    ]
    bad = [(a, fold(m, a), b) for a, b in cases if fold(m, a) != b]
    expect(not bad, f'the folding of {len(cases)} texts (accents, ligatures, NFD, Cyrillic, Greek, kana, widths, spaces): {bad[:4]}')
    expect(fold(m, 'が') != fold(m, 'か') and fold(m, 'ガ') == fold(m, 'が') and fold(m, 'ｶﾞ') == fold(m, 'が') and fold(m, 'ｶ') == fold(m, 'か'),
           'a dakuten is kept: か and が differ, katakana and half-width katakana fold onto the hiragana of the same sound')
    n = fold(m, 'x' * 300, 160)
    expect(len(n) == 160 or len(n) == 159, f'a long text is cut at the room it has ({len(n)})')
    expect(len(fold(m, 'é' * 200, 17)) in (16, 17), 'two-letter folds never write past the room')
    expect('a' in fold(m, '\xc3a\xe2\x82b'), 'invalid UTF-8 does not hang and keeps the letters')


def found(q):
    """The matches of a query by type: (songs, artists, albums, playlists) titles, read through each type's chip."""
    songs = [('Halo', 'Beyoncé', 'I Am... Sasha Fierce'), ('Blue in Green', 'Miles Davis', 'Kind of Blue'), ('So What', 'Miles Davis', 'Kind of Blue'),
             ('Die Straße', 'Müller', 'Heimat'), ('Straight', 'Nobody', 'Blue Note'), ('カタカナ', 'ｱｲｳ', 'ひらがな'), ('Ørn', 'Sigur Rós', 'Ágætis byrjun'),
             ('Davis Cup', 'Someone', 'Else'), ('Anthem', 'Miles', 'Davis')]
    artists = ['Beyoncé', 'Miles Davis', 'Müller', 'Sigur Rós', 'Unknown Artist']
    albums = [('Kind of Blue', 'Miles Davis'), ('Heimat', 'Müller'), ('Ágætis byrjun', 'Sigur Rós'), ('Unknown Album', 'Unknown Artist')]
    m = page_machine(songs, artists, albums, playlists=['Miles Mix', 'Road Trip'])
    m.class_lists[ARTISTS][-1] = artist_rec(m, 'Unknown Artist', -1)
    m.class_lists[ALBUMS][-1] = m.record(album='Unknown Album', artist='Unknown Artist', path='', title='Unknown Album', rid=-1)
    assert eng_open(m) == 0
    typed(m, q)
    out = []
    for c in (CH_SONGS, CH_ARTISTS, CH_ALBUMS, CH_PLAYLISTS):
        chip(m, c)
        out.append(titles(m))
    return tuple(out)


def query_tests(ctx):
    """Which records a query finds: every term, any order, any field; folded on both sides; kana; the tiers; the unknown rows."""
    expect = ctx.expect
    s, a, al, pl = found('miles davis')
    expect(s == ['Blue in Green', 'So What', 'Anthem'] and a == ['Miles Davis'] and al == ['Kind of Blue'] and pl == [],
           f'two words: every term, in any field (the artist, the album): {s} {a} {al} {pl}')
    expect(found('davis miles') == (s, a, al, pl), 'the order of the words does not matter')
    expect(found('  MILES   davis ') == (s, a, al, pl), 'case and extra spaces do not matter')
    s, a, al, pl = found('davis')
    expect(s == ['Davis Cup', 'Blue in Green', 'So What', 'Anthem'] and a == ['Miles Davis'], f'one word: the titles that start with it come first, then the rest in the library order ({s})')
    expect(found('miles')[3] == ['Miles Mix'], 'the playlists are searched by name')
    expect(found('blue')[0] == ['Blue in Green', 'So What', 'Straight'] and found('blue')[2] == ['Kind of Blue'], f'a word in the album name: {found("blue")}')
    expect(found('kind blue')[0] == ['Blue in Green', 'So What'], 'two words of one field')
    expect(found('what davis')[0] == ['So What'] and found('what nobody')[0] == [], 'a term that matches nothing leaves nothing (AND)')
    for q in ('beyonce', 'BEYONCE', 'Beyoncé', 'beyoncé', 'BEYONCÉ'):
        r = found(q)
        expect(r[0] == ['Halo'] and r[1] == ['Beyoncé'], f'accent and case insensitive both ways: {q} -> {r[:2]}')
    expect(found('strasse')[0] == ['Die Straße'] and found('straße')[0] == ['Die Straße'] and found('STRASSE muller')[0] == ['Die Straße'], 'ß is ss, in the title; the artist ü is u')
    expect(found('orn')[0] == ['Ørn'] and found('sigur ros')[1] == ['Sigur Rós'], 'ø is o; ros finds Rós')
    expect(found('agætis')[2] == ['Ágætis byrjun'] and found('AGAETIS')[2] == ['Ágætis byrjun'] and found('agaetis byrjun')[2] == ['Ágætis byrjun'] and found('agtis')[2] == [],
           'Á is a, æ is ae (agaetis finds it, agtis does not)')
    for q in ('カタカナ', 'かたかな', 'ｶﾀｶﾅ', 'タカ'):
        expect(found(q)[0] == ['カタカナ'], f'katakana, hiragana and half-width katakana find each other: {q}')
    expect(found('ひらがな')[0] == ['カタカナ'] and found('ヒラガナ')[0] == ['カタカナ'] and found('ｱｲｳ')[0] == ['カタカナ'] and found('あいう')[0] == ['カタカナ'],
           'in the album and the artist too (the half-width artist ｱｲｳ is あいう)')
    expect(found('かたかな ひらがな あいう')[0] == ['カタカナ'], 'three terms')
    expect(found('')[0] == [] and found('   ')[0:2] == ([], []), 'an empty query finds nothing')
    expect(found('unknown')[1] == [] and found('unknown')[2] == [], 'the "Unknown Artist" and "Unknown Album" rows (id -1) are never results')
    expect(found('a' * 63)[0] == [], 'the longest query')
    expect(found('miles davis kind of blue what so what')[0] == ['So What'], 'eight terms are used')


def rank_tests(ctx):
    """Top Results: the best quality first, in each quality artists, albums, playlists, songs; the cap; a type chip shows its type only, best quality first, up to its cap."""
    expect = ctx.expect
    songs = [('Love Letter', 'Zed', 'Q'), ('Lovely', 'Zed', 'Q'), ('Love', 'Zed', 'Q'), ('I Love You', 'Zed', 'Q'), ('Nothing', 'Zed', 'Q')]
    artists = ['Lover Boy', 'Love', 'Be Loved', 'Other']
    albums = [('Love', 'Y'), ('Only Love', 'Y'), ('Lovesick', 'Y')]
    m = opened(songs, artists, albums, playlists=['Love', 'Mix'])
    typed(m, 'love')
    names = {ARTIST: 'artist', ALBUM: 'album', SONG: 'song', PLAYLIST: 'playlist'}
    got = [(names[k], t) for (k, _), t in zip(rows(m), titles(m))]
    expect(got == [('artist', 'Love'), ('album', 'Love'), ('playlist', 'Love'), ('song', 'Love'),
                   ('artist', 'Lover Boy'), ('album', 'Lovesick'), ('song', 'Love Letter'), ('song', 'Lovely'),
                   ('artist', 'Be Loved'), ('album', 'Only Love'), ('song', 'I Love You')],
           f'Top Results: whole-name matches first (artist, album, playlist, song), then names that start with the query, then the rest, each in the library order ({got})')
    expect(m.call(PSYMS['se_eng_chip_now'], count=400000) == CH_TOP, 'Top Results is selected on open')
    chip(m, CH_SONGS)
    expect(titles(m) == ['Love', 'Love Letter', 'Lovely', 'I Love You'] and all(k == SONG for k, _ in rows(m)), f'the Songs chip: songs only, best quality first ({titles(m)})')
    chip(m, CH_ARTISTS)
    expect(titles(m) == ['Love', 'Lover Boy', 'Be Loved'], 'the Artists chip')
    chip(m, CH_TOP)
    expect(len(rows(m)) == 11 and titles(m)[0] == 'Love', 'back to Top Results')
    # the caps: Top Results SE_CAP_TOP, a type chip its own cap
    songs = [(f'Love Song {i}', f'Artist {i % 3}', f'Album {i % 4}') for i in range(260)]
    artists = [f'Lover {i}' for i in range(130)]
    albums = [(f'Love Album {i}', 'Z') for i in range(130)]
    m = opened(songs, artists, albums, playlists=[f'Loved {i}' for i in range(120)])
    typed(m, 'love')
    expect(len(rows(m)) == D['SE_CAP_TOP'], f'Top Results has {D["SE_CAP_TOP"]} rows ({len(rows(m))})')
    for c, cap in ((CH_SONGS, D['SE_CAP_SONGS']), (CH_ARTISTS, D['SE_CAP_ARTISTS']), (CH_ALBUMS, D['SE_CAP_ALBUMS']), (CH_PLAYLISTS, D['SE_CAP_PLAYLISTS'])):
        chip(m, c)
        expect(len(rows(m)) == cap, f'chip {c}: its matches up to the cap {cap} ({len(rows(m))})')
    chip(m, CH_SONGS)
    expect(titles(m)[0].startswith('Love Song'), 'the first matches of the library order')


def incremental_tests(ctx):
    """Filter on extension, reuse a selective prefix on backspace, and discard it on unrelated edits."""
    expect = ctx.expect
    n_songs = 180   # under SE_CAP_SONGS (200) so se_eng_nrows on CH_SONGS is the exact match count
    songs = [(f'{"ab" if i % 3 == 0 else "ac"}{i} tune {i % 7}', f'Artist {i % 5}', 'Album') for i in range(n_songs)]
    n_ac = sum(1 for i in range(n_songs) if i % 3 != 0)
    n_ab = n_songs - n_ac
    n_ac1 = sum(1 for i in range(n_songs) if i % 3 != 0 and str(i).startswith('1'))
    m = opened(songs, ['Artist 1'], [('Album', 'Artist 1')])
    typed(m, '')   # loads library
    chip(m, CH_SONGS)
    songs_h = m.call(PSYMS['se_eng_list'], a0=SONG, count=400000)

    def apply(text):
        d0 = dict(m.deque_reads)
        typed(m, text)
        return sum(n - d0.get(h, 0) for h, n in m.deque_reads.items()), m.call(PSYMS['se_eng_nrows'], count=400000)

    n_a, c_a = apply('a')
    expect(c_a == n_songs and n_a >= n_songs, f'a first query scans the whole library ({n_a} record reads, {c_a} matches)')
    n_ac_r, c_ac = apply('ac')
    expect(c_ac == n_ac and n_ac_r <= n_songs + 12, f'"ac" extends "a": only its matches are tested ({n_ac_r} reads); {c_ac} match')
    n_ac1_r, c_ac1 = apply('ac1')
    expect(c_ac1 == n_ac1 and n_ac1_r <= n_ac + 12, f'"ac1" extends "ac": only its {n_ac} matches are read ({n_ac1_r}), {c_ac1} match')
    n_term_r, c_term = apply('ac1 tune')
    expect(c_term == n_ac1 and n_term_r <= n_ac1 + 12, f'a second term extends the query too ({n_term_r}: only the {n_ac1} are read)')
    n_back_r, c_back = apply('a')
    expect(n_back_r >= n_songs and c_back == n_songs, f'deleting back to "a" is a new query: the library is scanned again ({n_back_r})')
    apply('ac')
    n_other_r, c_other = apply('ab')
    expect(n_other_r >= n_songs and c_other == n_ab, f'a query that does not extend the last one scans the library ({n_other_r})')
    apply('ac')
    a_r, _ = apply('ac1')
    ref = opened(songs, ['Artist 1'], [('Album', 'Artist 1')])
    typed(ref, 'ac1')
    expect(titles_all(m, CH_SONGS) == titles_all(ref, CH_SONGS) and a_r < n_other_r, 'the filtered answer is the scanned one')
    expect(songs_h == m.call(PSYMS['se_eng_list'], a0=SONG, count=400000), 'the song list is not read again by a query')
    chip(m, CH_SONGS)
    apply('ab')
    apply('ab12')
    for text in ('ab1', 'ab', 'ab3', 'ab'):
        reads, count = apply(text)
        typed(ref, '')
        typed(ref, text)
        expect(reads <= n_ab + 12 and titles(m) == titles_all(ref, CH_SONGS),
               f'{text!r} reuses the wider prefix and ranks like a fresh search ({reads} reads, {count} rows)')
    expect(apply('ac')[1] == n_ac, 'leaving the saved prefix can fill the candidate array again')
    # stale song list detection via se_eng_valid
    expect(m.call(PSYMS['se_eng_valid'], count=400000) == 1, 'valid while *pdeq_showlist is ours')
    m.setword(SHOWLIST, m.new_deque([]))
    expect(m.call(PSYMS['se_eng_valid'], count=400000) == 0, 'invalid when *pdeq_showlist is replaced')


def scope_tests(ctx):
    """se_eng_open with a scope: unified chip rail [0, 5) with scope pre-selected, switching chips works."""
    expect = ctx.expect
    lib = dict(songs=[('Love', 'A', 'B')], artists=['Love'], albums=[('Love', 'A')], playlists=['Love'])
    m = opened(**lib, scope=CH_ALBUMS)
    expect((m.call(PSYMS['se_eng_lo'], count=400000), m.call(PSYMS['se_eng_hi'], count=400000),
            m.call(PSYMS['se_eng_chip_now'], count=400000)) == (0, 5, CH_ALBUMS),
           'scoped open exposes all chips and pre-selects Albums')
    typed(m, 'love')
    expect(titles(m) == ['Love'] and all(k == ALBUM for k, _ in rows(m)), f'only album rows appear ({rows(m)})')
    typed(m, 'lov'); typed(m, 'love')
    expect(all(k == ALBUM for k, _ in rows(m)) and rows(m), 'a changed query keeps the selected chip')
    for k in (CH_TOP, CH_ARTISTS, CH_SONGS, CH_PLAYLISTS):
        chip(m, k)
        expect(m.call(PSYMS['se_eng_chip_now'], count=400000) == k, f'se_eng_chip({k}) switches freely in unified rail')
    for scope, kind in ((CH_ARTISTS, ARTIST), (CH_SONGS, SONG), (CH_PLAYLISTS, PLAYLIST)):
        mm = opened(**lib, scope=scope)
        typed(mm, 'love')
        expect(mm.call(PSYMS['se_eng_chip_now'], count=400000) == scope and len(rows(mm)) == 1 and rows(mm)[0][0] == kind,
               f'scope {scope}: only that type\'s row ({rows(mm)})')
    for bad in (-1, 5, 99):
        mm = page_machine(**lib)
        expect(eng_open(mm, scope=bad) == 0xffffffff, f'scope {bad} is refused')
    mm = opened(**lib, scope=CH_SONGS)
    expect(eng_open(mm, scope=CH_ALBUMS) == 0xffffffff, 'a second se_eng_open while open refuses')
    eng_close(mm)
    expect(eng_open(mm, scope=CH_ALBUMS) == 0, 'and opens again after se_eng_close')


def pinyin_found(q, pinyin=PINYIN, songs=None, **kw):
    songs = songs or [('七里香', '周杰伦', 'Jay'), ('晴天', '周杰伦', 'Jay'), ('晴天', '林俊杰', 'JJ'), ('银行', 'Bank', 'x'), ('行走', 'Walk', 'x'), ('Jay Chou Mix', 'Other', 'x'), ('歌', '大', 'x')]
    m = opened(songs, ['周杰伦', '林俊杰', 'Jay Chou'], [('七里香', '周杰伦'), ('Jay', 'Jay Chou')], playlists=['周杰伦精选', 'Road'], pinyin=pinyin, **kw)
    typed(m, q)
    out = []
    for c in (CH_SONGS, CH_ARTISTS, CH_ALBUMS, CH_PLAYLISTS):
        chip(m, c)
        out.append(titles(m))
    return m, tuple(out)


def pinyin_tests(ctx):
    """Pinyin initials: the initials of the readings of Chinese characters are a second key tested like the first."""
    expect = ctx.expect
    m, (s, a, al, pl) = pinyin_found('zjl')
    expect(s == ['七里香', '晴天'] and a == ['周杰伦'] and al == ['七里香'] and pl == ['周杰伦精选'],
           f'zjl finds 周杰伦 as artist, song artist, album artist and playlist prefix: {s} {a} {al} {pl}')
    expect(pinyin_found('qlx')[1][0] == ['七里香'] and pinyin_found('qlx')[1][2] == ['七里香'], 'qlx finds 七里香')
    expect(pinyin_found('ljj')[1][1] == ['林俊杰'] and pinyin_found('qt')[1][0] == ['晴天', '晴天'], 'ljj finds 林俊杰; qt finds both 晴天')
    expect(pinyin_found('ZJL')[1] == pinyin_found('zjl')[1] and pinyin_found('周杰伦')[1][1] == ['周杰伦'], 'folded query and raw characters both match')
    expect(pinyin_found('zhou')[1][1] == [] and pinyin_found('zh')[1][1] == [], 'syllables are not initials: zhou/zh find no 周')
    expect(pinyin_found('jl')[1][1] == ['周杰伦'] and pinyin_found('jlx')[1][1] == [], 'initials match anywhere in a field')
    s, a, al, pl = pinyin_found('jay zjl')[1]
    expect(s == ['七里香', '晴天'] and a == [] and al == [] and pl == [], f'jay zjl: album Jay and artist initials: {s} {a} {al} {pl}')
    expect(pinyin_found('zjl jay')[1] == (s, a, al, pl) and pinyin_found('jj ljj')[1][0] == ['晴天'] and pinyin_found('jay zjl nobody')[1][0] == [], 'multi-term order independent')
    expect(pinyin_found('chou zjl')[1][0] == [], 'Latin text and initials stay in separate fields')
    expect(pinyin_found('yh')[1][0] == ['银行'] and pinyin_found('yx')[1][0] == ['银行'] and pinyin_found('yz')[1][0] == [], 'polyphone 银行 matches yh and yx, not yz')
    expect(pinyin_found('hz')[1][0] == ['行走'] and pinyin_found('xz')[1][0] == ['行走'] and pinyin_found('zh')[1][0] == [], '行走 matches hz and xz')
    expect(pinyin_found('gd')[1][0] == [] and pinyin_found('dg')[1][0] == [], 'two fields are not one run')
    m = opened([('周杰伦', 'x', 'y'), ('zjl', 'x', 'y'), ('zjl live', 'x', 'y')], [], [], pinyin=PINYIN)
    typed(m, 'zjl'); chip(m, CH_SONGS)
    expect(titles(m) == ['zjl', '周杰伦', 'zjl live'], f'exact Latin title first (quality 0), then prefix and initials (quality 1): {titles(m)}')
    # engine lifecycle & caching
    m, _ = pinyin_found('zjl')
    names = [c[0] for c in m.py_log]
    expect(names.count('im_open_decoder') == 1 and 'im_close_decoder' not in names, 'engine opened once and held')
    lem = [c[1] for c in m.py_log if c[0] == 'py_lemma_id']
    expect(len(lem) == len(set(lem)) and set(lem) <= set(PINYIN) | {'精', '选'} and {'周', '精'} <= set(lem), f'one check per distinct hanzi ({len(lem)})')
    expect(sorted(c[1] for c in m.py_log if c[0] == 'py_splids') == sorted(c for c in lem if c in PINYIN), 'get_splids_for_hanzi only for dictionary entries')
    n0 = len(lem)
    typed(m, 'qlx'); typed(m, 'zj')
    expect(len([c for c in m.py_log if c[0] == 'py_lemma_id']) == n0, 'later queries read cached sets')
    eng_close(m)
    expect([c[0] for c in m.py_log].count('im_close_decoder') == 1 and m.word(pod.DATA['PY_ENGINE'][0]) == 0, 'se_eng_close releases the engine')
    m = opened(playlists=['周杰伦'], pinyin=PINYIN)
    typed(m, '周杰伦')
    for _ in range(2):
        assert m.call(PSYMS['lkb_py_open'], count=4000000) == 0
    m.call(PSYMS['lvkb_release'], count=4000000)
    typed(m, 'zjl')
    expect(titles(m) == ['周杰伦'] and ('im_close_decoder',) not in m.py_log, 'keyboard release leaves the matcher alive')
    eng_close(m)
    expect(m.py_log.count(('im_close_decoder',)) == 1, 'repeated keyboard opens take only one hold')
    # fallbacks
    m, r = pinyin_found('zjl', pinyin=None)
    expect(r == ([], [], [], []) and not m.py_log, 'no dictionary file: no initials, no engine call')
    expect(pinyin_found('jay', pinyin=None)[1] == pinyin_found('jay')[1], 'Latin queries unchanged without engine')
    m = page_machine([('周杰伦', 'x', 'y'), ('Jay', 'x', 'y')], [], [], pinyin=PINYIN); m.py_open_ok = False
    assert eng_open(m) == 0; typed(m, 'zjl'); chip(m, CH_SONGS)
    expect(titles(m) == [] and not [c for c in m.py_log if c[0] == 'py_lemma_id'] and ('im_close_decoder',) in m.py_log, 'failing open: no initials, no crash')
    typed(m, 'jay'); chip(m, CH_SONGS)
    expect(titles(m) == ['Jay'], 'Latin search still works')
    m = opened([('周杰伦', 'x', 'y')], [], [], pinyin={}); typed(m, 'zjl'); chip(m, CH_SONGS)
    expect(titles(m) == [] and 'py_splids' not in [c[0] for c in m.py_log], 'missing hanzi never calls get_splids_for_hanzi')
    if not PERF: return
    chars = list(PINYIN)
    for count in (5000, 20000):
        songs = [(''.join(chars[(i * 7 + j * 3) % len(chars)] for j in range(4)), f'{chars[i % 15]}{chars[(i // 15) % 15]}{chars[(i // 225) % 15]}', f'Album {i % 800}') for i in range(count)]
        base = opened(songs, [], [], pinyin=None); init = opened(songs, [], [], pinyin=PINYIN)
        costs = []
        for mm in (base, init):
            typed(mm, '')
            mm.count(); typed(mm, 'zjl')
            costs.append(mm.icount)
        print(f'PERF pinyin {count}: first query without engine {costs[0] / 1e6:.1f} M, with initials {costs[1] / 1e6:.1f} M')
        expect(costs[1] < costs[0] * 3.5 and costs[1] / count < 9000, f'{count} Chinese songs: {costs[1] / 1e6:.1f} M ({costs[1] / count:.0f}/song)')


def recent_tests(ctx):
    """Recent searches (se_eng_nrec / se_eng_rec / se_eng_rec_add / se_eng_rec_remove): load, bad files, trim, fold dedupe, cap, remove, write failure, i18n."""
    expect = ctx.expect
    def fresh(data=None):
        m = page_machine([('Alpha one', 'Ann', 'First')], ['Alphaville'], [('Alpha Album', 'Ann')])
        if data is not None: m.fs[REC_FILE] = data
        assert eng_open(m) == 0
        return m
    writes = lambda m: [c for c in m.calls if c[0] == 'write' and c[1] == REC_TMP]

    m = fresh()
    expect(recs(m) == [] and REC_FILE not in m.fs, 'no file: no history, nothing written')
    m = fresh(b'taylor\nzed\n')
    expect(not writes(m) and m.fs[REC_FILE] == b'taylor\nzed\n' and recs(m) == ['taylor', 'zed'], 'reads saved history without writing')
    bad = {'oversized': b'a\n' * 200, 'a line over 63 bytes': b'x' * 64 + b'\n', 'six lines': b'a\nb\nc\nd\ne\nf\n', 'a repeat': b'Abc\nabc\n', 'an empty line': b'a\n\nb\n',
           'a control character': b'a\x01b\n', 'only a newline': b'\n'}
    for name, data in bad.items():
        m = fresh(data)
        expect(not writes(m) and m.fs[REC_FILE] == data and recs(m) == [], f'{name}: no history, nothing written')
    expect(recs(fresh(b'')) == [], 'empty file: no history')
    expect(recs(fresh(b'no newline')) == ['no newline'], 'last line without newline is taken')
    # remove
    m = fresh(b'a1\nb2\nc3\n')
    m.calls = []
    m.call(PSYMS['se_eng_rec_remove'], a0=1, count=2000000)
    expect(len(writes(m)) >= 1 and ('rename', REC_TMP, REC_FILE) in m.calls and m.fs[REC_FILE] == b'a1\nc3\n' and recs(m) == ['a1', 'c3'], 'remove middle entry rewrites atomically')
    m.call(PSYMS['se_eng_rec_remove'], a0=1, count=2000000)
    m.call(PSYMS['se_eng_rec_remove'], a0=0, count=2000000)
    expect(m.fs[REC_FILE] == b'' and recs(m) == [], 'removing last entry leaves empty file')
    # add, trim, whitespace-only, dedupe by fold, move to top, cap
    m = fresh()
    m.calls = []
    m.call(PSYMS['se_eng_rec_add'], a0=m.cstr('alpha'), count=2000000)
    expect(m.fs.get(REC_FILE) == b'alpha\n' and len(writes(m)) == 1, 'se_eng_rec_add saves query')
    m.calls = []
    m.call(PSYMS['se_eng_rec_add'], a0=m.cstr('alpha'), count=2000000)
    expect(not writes(m), 'same top query does not rewrite')
    m = fresh(b'x\n')
    for blank in ('', '   \t '):
        m.calls = []; m.call(PSYMS['se_eng_rec_add'], a0=m.cstr(blank), count=2000000)
        expect(m.fs[REC_FILE] == b'x\n' and not writes(m), f'blank {blank!r} ignored')
    m = fresh()
    m.call(PSYMS['se_eng_rec_add'], a0=m.cstr('  Ab \t'), count=2000000)
    expect(m.fs.get(REC_FILE) == b'Ab\n', 'trimmed before save')
    m = fresh(b'c\nb\na\n')
    m.call(PSYMS['se_eng_rec_add'], a0=m.cstr('Aa'), count=2000000)
    expect(m.fs[REC_FILE] == b'Aa\nc\nb\na\n', 'new query goes to top')
    m = fresh(b'c\nb\na\n')
    m.call(PSYMS['se_eng_rec_add'], a0=m.cstr('A'), count=2000000)
    expect(m.fs[REC_FILE] == b'A\nc\nb\n', 'folded match moves to top and replaces casing')
    m = fresh(b'e\nd\nc\nb\na\n')
    m.call(PSYMS['se_eng_rec_add'], a0=m.cstr('Zz'), count=2000000)
    expect(m.fs[REC_FILE] == b'Zz\ne\nd\nc\nb\n', f'only the last {REC_MAX} are kept')
    m = fresh(b'e\nd\nc\nb\na\n')
    m.call(PSYMS['se_eng_rec_add'], a0=m.cstr('A'), count=2000000)
    expect(m.fs[REC_FILE] == b'A\ne\nd\nc\nb\n', 're-searching oldest moves it to top')
    m = fresh('Éclair\nb\n'.encode())
    m.call(PSYMS['se_eng_rec_add'], a0=m.cstr('Eclair'), count=2000000)
    expect(m.fs[REC_FILE] == b'Eclair\nb\n', 'fold ignores diacritics')
    m = fresh(b'abc\n'); m.fail.add(('write', REC_TMP))
    m.call(PSYMS['se_eng_rec_add'], a0=m.cstr('Zz'), count=2000000)
    expect(m.fs[REC_FILE] == b'abc\n', 'failed write leaves old file intact')
    expect('Recently Searched' in pod_i18n.TEXT and set(pod_i18n.TEXT['Recently Searched']) == set(pod_i18n.LOCALES), 'Recently Searched translated in 13 languages')


class CopyMachine(ListMachine):
    """The stock deque's copy: _deque_push_back copies the 0x58 byte record and strdups the strings at +4..+0x2c."""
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


class SrcHooks:
    """The Search engine over a library source: lib_src_t and sba_* mocked."""
    def __init__(self):
        super().__init__()
        self.results, self.search_rc, self.sstate, self.state_code, self.gen, self.asked = {}, 0, 0, 0, 1, []

    def _hook(self, u, address, size, _):
        name = self.handlers.get(address, '')
        if not name.startswith('x_'): return super()._hook(u, address, size, _)
        a0, a1, a2, a3 = (u.reg_read(r) for r in (UC_MIPS_REG_A0, UC_MIPS_REG_A1, UC_MIPS_REG_A2, UC_MIPS_REG_A3))
        ret = 0
        if name == 'x_list':
            rs = self.results.get(a1, [])
            self.asked.append(('list', a1, a2))
            ret = self.new_deque(self.record(album=al, artist=ar, path=f'nd://id{i}', title=t, rid=-3 - i) for i, (t, al, ar) in enumerate(rs)) if rs else 0
        elif name == 'x_row':
            self.asked.append(('row',))
            self.u.mem_write(a2, struct.pack('<5i', 0, 0, 0, int(self.read_cstr(self.word(a1 + O['REC_TITLE'])) in getattr(self, 'row_fav', ())), 0))
        elif name == 'x_cover':
            if getattr(self, 'cover_pending', False): ret = 0
            elif getattr(self, 'cover_file', None): self.u.mem_write(a3, self.cover_file.encode() + b'\0'); ret = 1
            else: ret = 0xffffffff
        elif name == 'x_search':
            self.asked.append(('search', self.read_cstr(a0))); ret = self.search_rc
            if ret == 0: self.sstate = 1
        elif name == 'x_is':
            ret = int(getattr(self, 'done', None) in (None, self.read_cstr(a0)))
        elif name == 'x_state':
            if a2: self.setword(a2, self.state_code)
            ret = self.sstate
        elif name == 'x_gen': ret = self.gen
        u.reg_write(UC_MIPS_REG_V0, ret & 0xffffffff)
        u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))


class SrcMachine(SrcHooks, ListMachine):
    pass


def src_machine(results=None, machine=None):
    m = machine if machine is not None else search_widgets(cover_machine(albums=0, cls=SrcMachine), 0x20003000)
    m.results = results or {}
    m.class_lists[ARTISTS], m.class_lists[ALBUMS], m.songs = [], [], []
    m.class_lists[ALL] = m.songs; m.showlist = m.songs; m.stock_songlist = True
    for sym, nm in (('sba_search', 'x_search'), ('sba_state', 'x_state'), ('sba_gen', 'x_gen'), ('sba_search_is', 'x_is')):
        m.handlers[PSYMS[sym]] = nm
    fake = m.alloc(64)
    m.fake_src = m.alloc(48)
    m.setword(m.fake_src, m.cstr('navidrome'))
    for off, nm in ((4, 'x_list'), (16, 'x_cover'), (24, 'x_row')):
        m.setword(m.fake_src + off, fake + off); m.handlers[fake + off] = nm
    return m


def src_tests(ctx):
    """se_eng_* over a library source: server query, poll, stale-answer filter, source history file, covers, errors, scope."""
    expect = ctx.expect
    res = {6: [('Miles Davis', '', '')], 7: [('Kind of Blue', 'Kind of Blue', 'Miles Davis')],
           8: [('So What', 'Kind of Blue', 'Miles Davis'), ('Blue in Green', 'Kind of Blue', 'Miles Davis')]}
    m = src_machine(res)
    m.dirs.add('/mnt/mmc/.m1plus/subsonic')
    expect(eng_open(m, scope=CH_PLAYLISTS, src=m.fake_src) == 0xffffffff, 'remote Playlists is unsupported')
    expect(eng_open(m, src=m.fake_src) == 0, 'se_eng_open accepts a source')
    expect(m.call(PSYMS['se_eng_hi'], count=400000) == CH_PLAYLISTS, 'remote chips end after Songs')
    typed(m, 'mile')
    expect([a for a in m.asked if a[0] == 'search'] == [('search', 'mile')]
           and m.call(PSYMS['se_eng_srch'], count=400000) == 1 and rows(m) == [],
           'source apply starts search, srch=1, rows empty while pending')
    expect(m.call(PSYMS['se_eng_poll'], count=4000000) == 0, 'poll returns 0 while gen unchanged')
    m.done, m.sstate, m.gen = 'mil', 2, 2
    expect(m.call(PSYMS['se_eng_poll'], count=4000000) == 0 and m.call(PSYMS['se_eng_srch'], count=400000) == 1,
           'older query answer is ignored while newer query is out')
    m.done, m.gen = 'mile', 3
    expect(m.call(PSYMS['se_eng_poll'], count=4000000) == 1 and m.call(PSYMS['se_eng_srch'], count=400000) == 0,
           'matching answer finishes poll')
    expect(rows(m) == [(ARTIST, 0), (ALBUM, 0), (SONG, 0), (SONG, 1)], f'Top Results in server order ({rows(m)})')
    # When a remote source returns many artists, Top Results interleaves across types rather than filling all 30 slots with artists
    many = {
        6: [(f'Artist {i}', '', '') for i in range(35)],
        7: [(f'Album {i}', f'Album {i}', f'Artist {i}') for i in range(5)],
        8: [(f'Song {i}', f'Album {i}', f'Artist {i}') for i in range(5)],
    }
    m_mix = src_machine(many)
    assert eng_open(m_mix, src=m_mix.fake_src) == 0
    typed(m_mix, 'a'); m_mix.sstate, m_mix.gen = 2, 2; m_mix.call(PSYMS['se_eng_poll'], count=4000000)
    top = rows(m_mix)
    expect(len(top) == D['SE_CAP_TOP'] and top[:6] == [(ARTIST, 0), (ALBUM, 0), (SONG, 0), (ARTIST, 1), (ALBUM, 1), (SONG, 1)],
           f'remote Top Results interleaves types in server order ({top[:9]})')
    expect({k for k, _ in top} == {ARTIST, ALBUM, SONG}, f'remote Top Results includes all returned kinds ({set(k for k, _ in top)})')
    chip(m, CH_SONGS)
    chip(m, CH_PLAYLISTS)
    expect(m.call(PSYMS['se_eng_chip_now'], count=400000) == CH_SONGS, 'remote Playlists cannot be selected')
    expect(len(rows(m)) == 2, 'Songs chip filters source results')
    # source history stays in SBA_DIR/search-history, separate from library
    m.call(PSYMS['se_eng_rec_add'], a0=m.cstr('mile'), count=2000000)
    expect(REC_FILE not in m.fs and m.fs.get(NDREC) == b'mile\n', 'source history writes to SBA_DIR/search-history only')
    # cover resolution (present vs pending)
    urlp, askp = m.alloc(80), m.alloc(4)
    m.cover_file = '/mnt/mmc/.m1plus/subsonic/covers/0123abcd-168.jpg'
    expect(m.call(PSYMS['se_eng_cover'], a0=0, a1=urlp, a2=askp, count=4000000) == 1
           and _read_utf8(m, urlp) == 'file://' + m.cover_file and m.s32(askp) == 0, 'source cover returns file:// URL')
    m.cover_pending = True
    expect(m.call(PSYMS['se_eng_cover'], a0=0, a1=urlp, a2=askp, count=4000000) == 0 and m.s32(askp) == 1,
           'pending source cover sets asked=1')
    # source history load
    m = src_machine(res)
    m.fs[REC_FILE] = b'library\n'; m.fs[NDREC] = b'jazz\nblue\n'
    assert eng_open(m, src=m.fake_src) == 0
    expect(recs(m) == ['jazz', 'blue'], 'source reads only its own history')
    # scoped source search
    m = src_machine(res)
    assert eng_open(m, scope=CH_ARTISTS, src=m.fake_src) == 0
    typed(m, 'mile'); m.sstate, m.gen = 2, 2; m.call(PSYMS['se_eng_poll'], count=4000000)
    expect(rows(m) == [(ARTIST, 0)], 'scoped source search keeps only artists')
    # offline / failed request
    m = src_machine(res); assert eng_open(m, src=m.fake_src) == 0
    m.search_rc = 2; typed(m, 'miles')
    expect(m.call(PSYMS['se_eng_srch'], count=400000) == 0 and m.call(PSYMS['se_eng_rc'], count=400000) == 2, 'offline records rc=2')
    m = src_machine(res); assert eng_open(m, src=m.fake_src) == 0
    typed(m, 'miles'); m.sstate, m.state_code, m.gen = 3, 6, 5
    expect(m.call(PSYMS['se_eng_poll'], count=4000000) == 1 and rows(m) == [] and m.call(PSYMS['se_eng_rc'], count=400000) == 6,
           'failed request clears results and records rc')


def split_tests(ctx):
    """With Split Artists on, artist results come from the split names; off, from the stock artists."""
    expect = ctx.expect
    songs = [('Apeshit', 'Jay-Z; Beyonce', 'Everything'), ('Halo', 'Beyonce', 'Fighter'), ('Other', 'Ann', 'Own')]
    for saved, want in ((None, 2), (b'1\n', 1)):
        m = page_machine(songs, ['Ann', 'Jay-Z; Beyonce', 'Beyonce'], [('Everything', 'Jay-Z; Beyonce')], cls=CopyMachine)
        if saved: m.fs['/mnt/data/m1plus/library-artist-split'] = saved
        assert eng_open(m) == 0
        typed(m, 'beyonce')
        r = rows(m)
        expect([k for k, _ in r].count(ARTIST) == want, f'setting {saved!r}: artist results for "beyonce" ({r})')


def fav_star_tests(ctx):
    """se_eng_row formatting & favourite star (card vs source), se_eng_cover for library, se_eng_artist_pinnable, se_eng_sheet_act."""
    expect = ctx.expect
    import pod_pins_home as PH_
    PINS = '/mnt/mmc/.m1plus/home-pins'
    m = opened([('Guest Song', 'Guest', 'Sampler')], [],
               [(f'Album {i}', 'Band') for i in range(100)] + [('SAMPLER', 'Band')], scope=CH_SONGS)
    typed(m, 'guest')
    url = m.alloc(80)
    def cover_lookup():
        return m.call(PSYMS['se_eng_cover'], a0=0, a1=url, a2=0, count=400000)
    if PERF: m.count()
    expect(not cover_lookup(), 'compilation cover is missing')
    if PERF: first = m.icount
    expect(not cover_lookup(), 'repeated lookup still misses')
    if PERF: expect(m.icount < first // 2, 'repeated miss skips the album scan')
    path = art_file(album_key('Band', 'SAMPLER'))
    m.present.add(path); m.files[path] = 4096
    expect(cover_lookup() and _read_utf8(m, url) == 'file://' + path, 'a newly built compilation cover appears')
    m.files[path] = 0
    expect(not cover_lookup() and not m.read_cstr(url), 'a cleared cover leaves no stale URL')
    eng_close(m)
    songs = [('Alpha one', 'Taylor Swift', 'Folklore'), ('Alpha two', 'Bob', 'Other')]
    m = opened(songs, ['Taylor Swift', 'Unknown Artist'], [('Folklore', 'Taylor Swift'), ('Encore', 'Taylor Swift')],
               playlists=['Alpha Mix'], covers=[('Taylor Swift', 'Folklore')])
    m.class_lists[ARTISTS][1] = artist_rec(m, 'Unknown Artist', -1)
    m.fav_rows = [('0.flac', '/mnt/mmc/m/0.flac', '')]
    typed(m, 'alpha')
    # Check row formatting & star on local library
    info = [row_info(m, i) for i in range(len(rows(m)))]
    expect(any(k == PLAYLIST and t == 'Alpha Mix' and sub == 'Playlist' and st == 0 for _, k, _, t, sub, st in info), 'playlist row formatted')
    expect(any(k == SONG and t == 'Alpha one' and sub == 'Song · Taylor Swift' and st == 1 for _, k, _, t, sub, st in info), 'favourite song has star=1')
    expect(any(k == SONG and t == 'Alpha two' and sub == 'Song · Bob' and st == 0 for _, k, _, t, sub, st in info), 'non-favourite song has star=0')
    # Library cover resolution (album, song, artist's first album with cover, playlist=0)
    typed(m, 'taylor')
    cover = 'file://' + art_file(album_key('Taylor Swift', 'Folklore'))
    urlp, askp = m.alloc(80), m.alloc(4)
    got_cov = []
    for i, (k, _) in enumerate(rows(m)):
        ok = m.call(PSYMS['se_eng_cover'], a0=i, a1=urlp, a2=askp, count=4000000)
        got_cov.append((k, ok, _read_utf8(m, urlp)))
    expect(any(k == ARTIST and ok == 1 and u == cover for k, ok, u in got_cov)
           and any(k == ALBUM and ok == 1 and u == cover for k, ok, u in got_cov)
           and any(k == SONG and ok == 1 and u == cover for k, ok, u in got_cov),
           f'artist, album and song resolve to library cover ({got_cov})')
    # Pinnable & sheet actions (pin/unpin artist, album, playlist)
    rec0, k0, idx0, _, _, _ = row_info(m, 0)
    expect(k0 == ARTIST and m.call(PSYMS['se_eng_artist_pinnable'], a0=rec0, count=400000) == 1, 'named artist is pinnable')
    expect(m.call(PSYMS['se_eng_artist_pinnable'], a0=m.class_lists[ARTISTS][1], count=400000) == 0, 'Unknown Artist (-1) is not pinnable')
    RMA_PIN = 2
    m.call(PSYMS['se_eng_sheet_act'], a0=ARTIST, a1=idx0, a2=RMA_PIN, count=40000000)
    expect(any(p[0] == 'r' and p[3] == 'Taylor Swift' for p in PH_.parse(m.fs.get(PINS, b''))), 'se_eng_sheet_act pins artist')
    m.call(PSYMS['se_eng_sheet_act'], a0=ARTIST, a1=idx0, a2=RMA_PIN, count=40000000)
    expect(PH_.parse(m.fs.get(PINS, b'')) == [], 'and unpins artist')
    m.call(PSYMS['se_eng_sheet_act'], a0=ALBUM, a1=0, a2=RMA_PIN, count=40000000)
    expect(any(p[0] == 'a' and p[3] == 'Folklore' for p in PH_.parse(m.fs.get(PINS, b''))), 'se_eng_sheet_act pins album')
    m.call(PSYMS['se_eng_sheet_act'], a0=ALBUM, a1=0, a2=RMA_PIN, count=40000000)
    m.call(PSYMS['se_eng_sheet_act'], a0=PLAYLIST, a1=0, a2=RMA_PIN, count=40000000)
    expect(any(p[0] == 'p' and p[1] == 40 and p[3] == 'Alpha Mix' for p in PH_.parse(m.fs.get(PINS, b''))), 'se_eng_sheet_act pins playlist')
    # Source star comes from src->row, never reads local favourites set
    m = src_machine({8: [('Fav Song', 'Alb', 'Art'), ('Plain Song', 'Alb', 'Art')]})
    m.row_fav = {'Fav Song'}
    assert eng_open(m, src=m.fake_src) == 0
    typed(m, 'song'); m.sstate, m.gen = 2, 2; m.call(PSYMS['se_eng_poll'], count=4000000)
    chip(m, CH_SONGS)
    stars = [(row_info(m, i)[3], row_info(m, i)[5]) for i in range(len(rows(m)))]
    expect(stars == [('Fav Song', 1), ('Plain Song', 0)] and not m.__dict__.get('fav_queries'),
           f'source songs read fav from src->row without touching local favset ({stars})')


def titles_tests(ctx):
    """search_titles_*: standalone title matcher (folding, whole-number digit rule, hanzi detection, Pinyin initials, mutual exclusion)."""
    expect = ctx.expect
    m = page_machine(pinyin=PINYIN)
    expect(m.call(PSYMS['search_titles_open'], count=400000) == 0, 'search_titles_open succeeds')
    expect(m.call(PSYMS['search_titles_open'], count=400000) == 0xffffffff, 'refuses double open')
    expect(eng_open(m) == 0xffffffff, 'se_eng_open refuses while search_titles is open')
    expect(m.call(PSYMS['search_titles_hanzi'], a0=m.cstr('Ep 37'), count=400000) == 0
           and m.call(PSYMS['search_titles_hanzi'], a0=m.cstr('周杰伦'), count=400000) == 1, 'search_titles_hanzi detects CJK')
    expect(m.call(PSYMS['search_titles_query'], a0=m.cstr('37'), count=400000) == 1, 'one numeric term')
    match = lambda s: m.call(PSYMS['search_titles_match'], a0=m.cstr(s), count=400000)
    expect(match('Ep 37') == 1 and match('EP037') == 1 and match('#37') == 1
           and match('Ep 137') == 0 and match('Ep 370') == 0 and match('2037') == 0,
           'whole-number digit matching with leading zeros')
    m.call(PSYMS['search_titles_hold'], count=4000000)
    expect(m.call(PSYMS['search_titles_query'], a0=m.cstr('zjl'), count=400000) == 1 and match('周杰伦') == 1 and match('林俊杰') == 0,
           'search_titles_hold enables Pinyin initials')
    m.call(PSYMS['search_titles_close'], count=4000000)
    expect(eng_open(m) == 0, 'se_eng_open succeeds after search_titles_close')

    # search_filter_*: reentrant multi-field song matcher (works concurrently while se_eng_open is active)
    f = m.alloc(360); m.u.mem_write(f, bytes(360))
    r_cn = m.record(title='晴天', artist='周杰伦', album='叶惠美', path='/mnt/mmc/cn.flac', rid=1)
    r_en = m.record(title='Blue Bird', artist='Miles', album='Kind of Blue', path='/mnt/mmc/en.flac', rid=2)
    m.call(PSYMS['search_filter_hold'], a0=f, count=4000000)
    q = lambda s: m.call(PSYMS['search_filter_query'], a0=f, a1=m.cstr(s), count=400000)
    fm = lambda r: m.call(PSYMS['search_filter_song'], a0=f, a1=r, count=400000)
    expect(q('blue') == 1 and fm(r_en) == 1 and fm(r_cn) == 0, 'search_filter_song matches title/album')
    expect(q('miles kind') == 2 and fm(r_en) == 1, 'matches terms across artist and album fields')
    expect(q('birdmiles') == 1 and fm(r_en) == 0, 'never matches across two fields')
    expect(q('zjl') == 1 and fm(r_cn) == 1 and fm(r_en) == 0, 'matches Pinyin initials while se_eng is open')
    expect(q('qt') == 1 and fm(r_cn) == 1, 'matches title Pinyin initials')
    fa = lambda r: m.call(PSYMS['search_filter_album'], a0=f, a1=r, count=400000)
    fn = lambda r: m.call(PSYMS['search_filter_name'], a0=f, a1=r, count=400000)
    r_al = m.record(title='Kind of Blue', artist='Miles Davis', album='Kind of Blue', path='', rid=3)
    r_al_cn = m.record(title='七里香', artist='周杰伦', album='七里香', path='', rid=4)
    r_ar = m.record(title='Björk', artist='', album='', path='', rid=5)
    expect(q('miles kind') == 2 and fa(r_al) == 1 and fa(r_al_cn) == 0, 'search_filter_album matches album and artist')
    expect(q('qlx') == 1 and fa(r_al_cn) == 1 and q('zjl') == 1 and fa(r_al_cn) == 1, 'search_filter_album matches Pinyin initials')
    expect(q('bjork') == 1 and fn(r_ar) == 1 and fn(r_al) == 0, 'search_filter_name matches folded title')
    expect(q('qlx') == 1 and fn(r_al_cn) == 1, 'search_filter_name matches title Pinyin initials')
    m.call(PSYMS['search_filter_close'], a0=f, count=4000000)
    m.call(PSYMS['se_eng_close'], count=4000000)


def entry_tests(ctx):
    """Menu/Extras registration, patch/search.h geometry contract, i18n, and search_open* direct delegation to lvsearch_open."""
    expect = ctx.expect
    P = pod_pages
    item = next(i for i, r in enumerate(P.ITEMS) if r.label == 'Search')
    expect(item == 21 == len(P.ITEMS) - 4 and P.ITEMS[item].action == P.ACT_SEARCH == 35 and P.ID_CHARS[item] == 'm' and item not in P.DEFAULT_MENU
           and P.EXTRAS_GROUPS[1][1][-1:] == ('Search',) and P.EXTRAS_GROUPS[3][1][0] == 'Subsonic'
           and P.parse_menu_full(b'123456m\n') == ([1, 2, 3, 4, 5, 6, 21], []) and P.format_menu([1, 2, 21]) == '12m\n'
           and pod_i18n.key_for('Search') == 'Search' and all(pod_i18n.TEXT['Search'][pod_i18n.table_for(loc)] for loc in pod_i18n.LOCALES)
           and os.path.isfile(os.path.join(mod_icons.PNG, 'pod_ic_search.png')) and mod_icons.POD_ROWS['Search'][0] == 'pod_ic_search',
           'Search is item 21 ("m"), in Extras Library group, translated with its icon')
    src = open(os.path.join(ROOT, 'patch', 'search.h')).read()
    expect(all(re.search(rf'#define {k}(?: \\\n\s*|\s+){re.escape(str(v))}\b', src) for k, v in D.items()),
           'tools/pod_search.py and patch/search.h share one set of SE_* constants')
    for k in ('Top Results', 'No Results', 'Search', 'Artists', 'Albums', 'Songs', 'Playlists', 'Artist', 'Song', 'Playlist'):
        expect(k in pod_i18n.TEXT and set(pod_i18n.TEXT[k]) == set(pod_i18n.LOCALES), f'{k} translated in 13 languages')
    # Entry points delegate directly to lvsearch_open with no AWTK fallback
    m = page_machine()
    seen = []
    orig = m._hook
    m.handlers[PSYMS['lvsearch_open']] = 'lvsearch_open_spy'
    m.lv_ret = 0

    def hook(u, address, size, d):
        if m.handlers.get(address) == 'lvsearch_open_spy':
            seen.append((u.reg_read(UC_MIPS_REG_A0), u.reg_read(UC_MIPS_REG_A1)))
            u.reg_write(UC_MIPS_REG_V0, m.lv_ret & 0xffffffff)
            u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))
            return
        return orig(u, address, size, d)

    m._hook = hook
    expect(m.call(PSYMS['search_open'], count=400000) == 0 and seen[-1] == (0, 0), 'search_open -> lvsearch_open(0, NULL)')
    expect(m.call(PSYMS['search_open_in'], a0=CH_ALBUMS, count=400000) == 0 and seen[-1] == (CH_ALBUMS, 0),
           'search_open_in -> lvsearch_open(scope, NULL)')
    expect(m.call(PSYMS['search_open_src'], a0=PSYMS['lib_stock'], count=400000) == 0 and seen[-1] == (0, 0),
           'search_open_src(&lib_stock) normalises to NULL')
    fake = 0x20004444
    expect(m.call(PSYMS['search_open_src'], a0=fake, count=400000) == 0 and seen[-1] == (0, fake),
           'search_open_src(src) -> lvsearch_open(0, src)')
    expect(m.call(PSYMS['search_open_src_in'], a0=fake, a1=CH_ARTISTS, count=400000) == 0 and seen[-1] == (CH_ARTISTS, fake),
           'search_open_src_in(src, scope) -> lvsearch_open(scope, src)')
    n0 = len(seen)
    expect(m.call(PSYMS['search_open_src_in'], a0=fake, a1=CH_PLAYLISTS, count=400000) == 0xffffffff and len(seen) == n0,
           'remote Playlists refused before opening a window')
    m.lv_ret = -1
    expect(m.call(PSYMS['search_open'], count=400000) == 0xffffffff and 'window_open' not in m.names(),
           'lvsearch_open failure returns -1 with no AWTK fallback')
    m.lv_ret = 0
    for bad in (-1, 5, 99):
        n0 = len(seen)
        expect(m.call(PSYMS['search_open_in'], a0=bad & 0xffffffff, count=400000) == 0xffffffff and len(seen) == n0,
               f'invalid scope {bad} rejected before lvsearch_open')
    assert m.call(PSYMS['search_titles_open'], count=400000) == 0
    expect(m.call(PSYMS['search_open'], count=400000) == 0xffffffff, 'search_open refuses while search_titles is open')
    m.call(PSYMS['search_titles_close'], count=400000)


def warm_tests(ctx):
    """Staged local library warming (se_eng_warm_step / se_eng_loaded / se_eng_invalidate) and indexed artist cover lookup."""
    expect = ctx.expect
    songs = [('So What', 'Miles Davis', 'Kind of Blue'), ('Halo', 'Beyoncé', 'I Am')]
    artists = ['Miles Davis', 'Beyoncé']
    albums = [('Kind of Blue', 'Miles Davis'), ('I Am', 'Beyoncé')]
    playlists = ['Jazz']
    loads = lambda m: [c[1] for c in m.calls if c[0] == 'loadLocalClassList']

    # 1. Step-by-step warm runs one stage per step (Pinyin -> Artists -> Albums -> Playlists -> Songs)
    m = opened(songs, artists, albums, playlists=playlists, pinyin=PINYIN)
    q = loads(m)
    expect(not q and m.call(PSYMS['se_eng_loaded'], count=400000) == 0,
           f'se_eng_open runs no library queries before warming ({q})')
    steps = []
    for _ in range(8):
        m.calls = []
        py0 = len(m.py_log)
        did = m.call(PSYMS['se_eng_warm_step'], count=40000000)
        steps.append((did, loads(m), len(m.py_log) - py0, m.call(PSYMS['se_eng_loaded'], count=400000)))
        if not did: break
    expect(steps == [
        (1, [], 1, 0),
        (1, [ARTISTS], 0, 0),
        (1, [ALBUMS], 0, 0),
        (1, [PLAYLISTS], 0, 0),
        (1, [ALL], 0, 1),
        (0, [], 0, 1),
    ], f'staged warm runs Pinyin then one SQLite table per step ({steps})')
    expect(m.word(pod.DATA['G_CLASS_TYPE'][0]) == ALL, 'final warm stage leaves G_CLASS_TYPE at CLASS_ALL_SONGS')
    m.calls = []
    typed(m, 'miles')
    q = loads(m)
    expect(not q and len(rows(m)) == 3, f'first query after warm runs zero SQLite queries ({q}, {rows(m)})')
    # se_eng_invalidate resets loaded state; Pinyin stays held so re-warming starts directly at Artists
    m.call(PSYMS['se_eng_invalidate'], count=4000000)
    expect(m.call(PSYMS['se_eng_loaded'], count=400000) == 0, 'se_eng_invalidate clears loaded state')
    m.calls = []
    expect(m.call(PSYMS['se_eng_warm_step'], count=40000000) == 1 and loads(m) == [ARTISTS],
           f're-warm skips already-held Pinyin and loads Artists first ({loads(m)})')
    eng_close(m)

    # 2. Early se_eng_apply after partial warm finishes only the remaining stages (no duplicate queries)
    m = opened(songs, artists, albums, playlists=playlists, pinyin=PINYIN)
    for _ in range(3):   # PY + ARTISTS + ALBUMS
        assert m.call(PSYMS['se_eng_warm_step'], count=40000000) == 1
    expect(m.call(PSYMS['se_eng_loaded'], count=400000) == 0, 'not loaded yet after 3 warm stages')
    m.calls = []
    typed(m, 'jazz')
    q = loads(m)
    expect(q == [PLAYLISTS, ALL] and m.call(PSYMS['se_eng_loaded'], count=400000) == 1
           and titles(m) == ['Jazz'],
           f'early apply finishes only Playlists + Songs without re-querying Artists/Albums ({q}, {titles(m)})')
    eng_close(m)

    # 3. Remote source search never warms local tables
    ms = src_machine({8: [('So What', 'Kind of Blue', 'Miles Davis')]})
    assert eng_open(ms, src=ms.fake_src) == 0
    ms.calls = []
    expect(ms.call(PSYMS['se_eng_warm_step'], count=4000000) == 0 and not loads(ms),
           'source search ignores se_eng_warm_step')
    eng_close(ms)

    # 4. Indexed artist cover lookup: order, case folding, single cc_url per hit, O(1) per artist, cache invalidation
    n_other = 120
    art_list = [f'Band {i:02d}' for i in range(10)] + ['miles davis', 'NoAlbumArtist']
    alb_list = [(f'Filler {i}', f'Other {i}') for i in range(n_other)]
    alb_list += [
        ('Band 00 Missing', 'Band 00'), ('Band 00 Hit', 'Band 00'),
        ('Miles First', 'Miles Davis'), ('Miles Second', 'Miles Davis'),
        ('Band 01 Later', 'Band 01'),
    ]
    for i in range(2, 10):
        alb_list.append((f'Band {i:02d} Hit', f'Band {i:02d}'))
    covs = [('Band 00', 'Band 00 Hit'), ('Miles Davis', 'Miles First'), ('Miles Davis', 'Miles Second')]
    covs += [(f'Band {i:02d}', f'Band {i:02d} Hit') for i in range(2, 10)]
    mc = opened([], art_list, alb_list, covers=covs, scope=CH_ARTISTS)
    typed(mc, 'band')
    alb_h = mc.call(PSYMS['se_eng_list'], a0=ALBUM, count=400000)
    url = mc.alloc(80)
    d0 = mc.deque_reads.get(alb_h, 0)
    mc.calls = []
    # Band 00 has album 0 missing and album 1 present -> finds album 1 with only 1 file probe for the hit key (not 2)
    hit_path = art_file(album_key('Band 00', 'Band 00 Hit'))
    ok0 = mc.call(PSYMS['se_eng_cover'], a0=0, a1=url, a2=0, count=4000000)
    hit_probes = [c for c in mc.calls if c[0] in ('__xstat', 'fopen') and c[1] == hit_path]
    expect(ok0 == 1 and _read_utf8(mc, url) == 'file://' + hit_path and len(hit_probes) == 1,
           f'artist cover skips missing first album and probes hit file once ({ok0}, {len(hit_probes)})')
    # Lookup remaining 9 Band rows: index already built, so album deque reads stay tiny (O(1) per artist, not 9 * 133)
    d1 = mc.deque_reads.get(alb_h, 0)
    for r in range(1, 10):
        ok = mc.call(PSYMS['se_eng_cover'], a0=r, a1=url, a2=0, count=4000000)
        if r == 1:
            expect(ok == 0 and not _read_utf8(mc, url), 'missing artist cover returns 0 with empty URL')
        else:
            expect(ok == 1 and _read_utf8(mc, url) == 'file://' + art_file(album_key(f'Band {r:02d}', f'Band {r:02d} Hit')),
                   f'Band {r:02d} resolves via artist index')
    d2 = mc.deque_reads.get(alb_h, 0)
    expect(d1 - d0 <= len(alb_list) + 4 and d2 - d1 < 30,
           f'artist index scans album list once ({d1 - d0} build+first, {d2 - d1} for 9 more artists vs {9 * len(alb_list)})')
    # Repeated lookup on Band 02 (its first album has a cover) uses cached cover key with 0 album deque reads
    d3 = mc.deque_reads.get(alb_h, 0)
    p_b2 = art_file(album_key('Band 02', 'Band 02 Hit'))
    ok2_again = mc.call(PSYMS['se_eng_cover'], a0=2, a1=url, a2=0, count=400000)
    expect(ok2_again == 1 and _read_utf8(mc, url) == 'file://' + p_b2 and mc.deque_reads.get(alb_h, 0) == d3,
           f'cached first-album artist cover skips album deque completely ({mc.deque_reads.get(alb_h, 0) - d3} reads)')
    # Band 00 previously fell back to its second album; once its first album gains a cover, first album wins and caches
    p_b0_first = art_file(album_key('Band 00', 'Band 00 Missing'))
    mc.present.add(p_b0_first); mc.files[p_b0_first] = 4096
    expect(mc.call(PSYMS['se_eng_cover'], a0=0, a1=url, a2=0, count=400000) == 1 and _read_utf8(mc, url) == 'file://' + p_b0_first,
           'newly built earlier album cover supersedes fallback second album')
    d3b = mc.deque_reads.get(alb_h, 0)
    expect(mc.call(PSYMS['se_eng_cover'], a0=0, a1=url, a2=0, count=400000) == 1 and _read_utf8(mc, url) == 'file://' + p_b0_first
           and mc.deque_reads.get(alb_h, 0) == d3b,
           'once first album hits, it is cached with zero album deque reads')
    # Newly built cover for Band 01 appears on next lookup
    p_b1 = art_file(album_key('Band 01', 'Band 01 Later'))
    mc.present.add(p_b1); mc.files[p_b1] = 4096
    expect(mc.call(PSYMS['se_eng_cover'], a0=1, a1=url, a2=0, count=400000) == 1 and _read_utf8(mc, url) == 'file://' + p_b1,
           'newly built cover for previously missing artist appears')
    # Case-insensitive match + cleared first album falls through to second, restoring first wins again, clearing all leaves empty
    typed(mc, 'miles')
    p_m1 = art_file(album_key('Miles Davis', 'Miles First'))
    p_m2 = art_file(album_key('Miles Davis', 'Miles Second'))
    expect(mc.call(PSYMS['se_eng_cover'], a0=0, a1=url, a2=0, count=400000) == 1 and _read_utf8(mc, url) == 'file://' + p_m1,
           'case-insensitive artist matches first album in library order')
    mc.files[p_m1] = 0
    expect(mc.call(PSYMS['se_eng_cover'], a0=0, a1=url, a2=0, count=400000) == 1 and _read_utf8(mc, url) == 'file://' + p_m2,
           'clearing cached first cover falls back to next album with cover')
    mc.files[p_m1] = 4096
    expect(mc.call(PSYMS['se_eng_cover'], a0=0, a1=url, a2=0, count=400000) == 1 and _read_utf8(mc, url) == 'file://' + p_m1,
           'restoring first album cover supersedes fallback second album again')
    mc.files[p_m1] = 0; mc.files[p_m2] = 0
    expect(mc.call(PSYMS['se_eng_cover'], a0=0, a1=url, a2=0, count=400000) == 0 and not _read_utf8(mc, url),
           'clearing all album covers leaves empty URL')
    # Artist with zero albums does zero album deque reads
    typed(mc, 'noalbumartist')
    d4 = mc.deque_reads.get(alb_h, 0)
    expect(mc.call(PSYMS['se_eng_cover'], a0=0, a1=url, a2=0, count=400000) == 0 and not _read_utf8(mc, url)
           and mc.deque_reads.get(alb_h, 0) == d4,
           'artist with no albums does zero album deque reads')
    eng_close(mc)


def perf_tests(ctx):
    """A big library: the first query (a full scan), an extending query, and a shortening one."""
    expect = ctx.expect
    if not PERF: return
    for count in (5000, 20000):
        words = ('qzebra', 'alpha', 'beta', 'gamma', 'delta', 'omega', 'sigma', 'theta')
        songs = [(f'{words[i % 8]} {i} Ünder ñandú', f'Artist {i % 300}', f'Album {i % 800}') for i in range(count)]
        m = opened(songs, [f'Artist {i}' for i in range(300)], [(f'Album {i}', f'Artist {i % 300}') for i in range(800)])
        m.count(); typed(m, ''); load = m.icount
        m.count(); typed(m, 'qz'); first = m.icount
        m.count(); typed(m, 'qzeb'); ext = m.icount
        m.count(); typed(m, 'qzeb 4'); ext2 = m.icount
        m.count(); typed(m, 'qze'); back = m.icount
        expect(back < first * 0.5, f'{count} songs: backspace reuses "qz" ({back / 1e6:.1f} M)')
        m.count(); typed(m, 'x'); scan = m.icount
        print(f'PERF {count}: read {load / 1e6:.1f} M, first "qz" {first / 1e6:.1f} M, "qzeb" {ext / 1e6:.1f} M, "qzeb 4" {ext2 / 1e6:.1f} M, "x" {scan / 1e6:.1f} M')
        expect(scan / count < 6000, f'{count} songs: full scan {scan / 1e6:.1f} M ({scan / count:.0f}/song)')
        expect(ext < first * 0.5 and ext2 < first * 0.5, f'{count} songs: extending queries under half of first scan')
        expect(load < 3_000_000, f'{count} songs: initial load {load / 1e6:.2f} M')


SECTIONS = [recent_tests, fold_tests, query_tests, pinyin_tests, rank_tests, incremental_tests, scope_tests, src_tests, split_tests, fav_star_tests, titles_tests, entry_tests, warm_tests, perf_tests]   # tools/check.py runs each as its own task
