"""NetEase Cloud Music direct module (docs/modules/netease.md): registry/quality, QR, API/parsers, login page, playback bridge/queue refresh/hook 51, browse UI and shared UI isolation."""
import os
from harness import *   # noqa: F401,F403  (test/patch.py initialises the harness before loading a module)
import awtk_ui


def registry_tests(ctx):
    """Pages, actions, menu item, quality picker and persistence."""
    expect = ctx.expect
    P = pod_pages
    expect((getattr(P, 'ACT_NEMUSIC', None), getattr(P, 'ACT_NEQUAL', None), getattr(P, 'ACT_NEQUALSET', None)) == (230, 231, 232),
           'NetEase actions are the next three ids')
    expect(P.ACT_NEQUAL in P.VALUE_ACTIONS and P.ACT_NEQUALSET in P.CHECK_ACTIONS and P.VALUE_INIT.get(P.ACT_NEQUAL) == 'Lossless',
           'quality row is a value row and its picker rows are checks')
    expect(P.ITEMS[-1].label == 'NetEase Cloud Music' and P.ITEMS[-1].action == P.ACT_NEMUSIC and len(P.ITEMS) == 26,
           'the 26th menu item is NetEase Cloud Music')
    expect(P.ITEM_IDS[-1] == 'NetEase Cloud Music' and P.ID_CHARS == '012345678abcdefghijklmnopq' and len(P.ID_CHARS) == len(P.ITEMS)
           and P.MENU_FILE_MAX == 29, 'the saved menu has a character and file cap for 26 items')
    expect(P.parse_menu(b'q\n') == [25] and P.parse_menu(b'012345678abcdefghijklmnopq\n') == list(range(26))
           and len(P.format_menu(list(range(26)))) < P.MENU_FILE_MAX
           and P.parse_menu(b'0123456789abcdefghijklmnopq\n') == P.DEFAULT_MENU,
           'the menu model reads and writes the 26th item and still rejects unknown characters')
    expect(('Streaming', ('Subsonic', 'Tidal', 'NetEase Cloud Music')) in P.EXTRAS_GROUPS,
           'NetEase Cloud Music is listed in the Streaming group of Extras')
    expect(P.PAGE_ORDER[-3:] == ['m1plus_nemusic', 'm1plus_nelogin', 'm1plus_netquality']
           and P.PAGES[P.NEMUSIC_PAGE_INDEX] is P.NEMUSIC_PAGE and P.PAGES[P.NELOGIN_PAGE_INDEX] is P.NELOGIN_PAGE
           and P.PAGES[P.NEQUAL_PAGE_INDEX] is P.NEQUAL_PAGE,
           'the three pages are appended at the end of PAGE_ORDER')
    expect((P.NEMUSIC_PAGE.kind, P.NELOGIN_PAGE.kind, P.NEQUAL_PAGE.kind) == ('nemusic', 'nelogin', 'cards')
           and [r.label for r in P.NEQUAL_PAGE.rows] == ['Standard', 'Higher', 'Very High', 'Lossless', 'Hi-Res', 'Master']
           and [P.row_kind(r) for r in P.NEQUAL_PAGE.rows] == ['check'] * 6,
           'NetEase and Sign In are custom pages; Audio Quality is a standard cards picker')
    raw = os.path.join(WORK, 'rootfs/release/assets/default/raw/ui')
    for page in (P.NEMUSIC_PAGE, P.NELOGIN_PAGE, P.NEQUAL_PAGE):
        path = os.path.join(raw, page.key + '.bin')
        expect(os.path.exists(path), f'{page.key} asset is built')
        if os.path.exists(path):
            tree = awtk_ui.parse(open(path, 'rb').read())
            expect(tree.name == page.name and tree.find('label_title') is not None, f'{page.key}: window name and navbar title')
    expect('netease-quality' in P.SETTING_FILES and P.INFO_SFOLD == P.INFO_SF + 79 and P.INFO_DUR == P.INFO_SFOLD + 1,
           'the quality setting file is listed and the Settings Files rows still fit')

    m = Machine()
    expect(m.call(PSYMS['ne_quality_get']) == 3, 'default quality is lossless (index 3)')
    expect(m.call(PSYMS['ne_quality_set'], a0=5) == 5
           and m.fs.get('/mnt/data/m1plus/netease-quality') == b'5\n'
           and m.call(PSYMS['ne_quality_get']) == 5,
           'quality is saved as one digit and read back')
    m.fs['/mnt/data/m1plus/netease-quality'] = b'9\n'
    expect(m.call(PSYMS['ne_quality_get']) == 3, 'an out-of-range quality digit falls back to lossless')
    expect(m.call(PSYMS['ne_quality_set'], a0=6) == 0xffffffff, 'setting quality 6 is refused')
    expect(m.read_cstr(m.call(PSYMS['ne_quality_level'], a0=2)) == 'exhigh'
           and m.read_cstr(m.call(PSYMS['ne_quality_label'], a0=5)) == 'Master'
           and m.read_cstr(m.call(PSYMS['ne_level_label'], a0=m.cstr('jyeffect'))) == 'HD Effect'
           and m.read_cstr(m.call(PSYMS['ne_level_label'], a0=m.cstr('hires'))) == 'Hi-Res',
           'quality and returned level names are mapped for display')


def qr_tests(ctx):
    """QR Model 2 version 5-L byte mode (patch/necode.c) against the independent model tools/necode.py and a fixed reference symbol."""
    expect = ctx.expect
    import necode
    REF_URL = 'https://music.163.com/login?codekey=' + 'a' * 36
    REF_HEX = ('fee8213bfc170581506ead794cbb75a742f5dba06a17aec14f982107faaaaaafe0094ca600ce17de8179af4108c59cffd3e534c12bca47d5fcc5eb728a83508cf8dc'
               '033ece13294ca54e2217be862a69430bcfb0afcbe4a048ab0a426abcc1e9a3da3350b8f80e033e6c94ad4ca4462ed7be967c8e420bce8fe7cbe4a8512b0a7b6dfec1e9fe0'
               '06350b443f9833e2a10514ca516baf7be8fa5d1420bf96e9fcbe38905ab0a676fe8c1e95b80')
    expect(len(REF_URL.encode()) == 72 and necode.bits(REF_URL) == bytes.fromhex(REF_HEX),
           'the model encodes the 72-byte login URL to the fixed reference symbol (qrencode 5-L agrees on this input)')
    m = Machine()
    buf = m.alloc(necode.BYTES + 8)

    def c_make(text):
        m.u.mem_write(buf, bytes(necode.BYTES + 8))
        r = m.call(PSYMS['neqr_make'], a0=m.cstr(text) if text is not None else 0, a1=buf, count=60000000)
        return r, m.u.mem_read(buf, necode.BYTES)

    r, bits = c_make(REF_URL)
    expect(r == necode.SIDE == 37 and bits == bytes.fromhex(REF_HEX) == necode.bits(REF_URL), 'the payload makes the fixed 37 x 37, 172-byte symbol, row-major MSB-first')
    rows = necode.encode(REF_URL)
    finder_ring = [[1] * 7, [1, 0, 0, 0, 0, 0, 1], [1, 0, 1, 1, 1, 0, 1], [1, 0, 1, 1, 1, 0, 1],
                   [1, 0, 1, 1, 1, 0, 1], [1, 0, 0, 0, 0, 0, 1], [1] * 7]
    expect(all(rows[y][:7] == finder_ring[y] for y in range(7)) and all(rows[y][30:] == finder_ring[y] for y in range(7))
           and all(rows[30 + y][:7] == finder_ring[y] for y in range(7)) and [rows[7][x] for x in range(7)] == [0] * 7
           and rows[28][28:33] == [1] * 5 and rows[29][28:33] == [1, 0, 0, 0, 1] and rows[30][28:33] == [1, 0, 1, 0, 1]
           and rows[31][28:33] == [1, 0, 0, 0, 1] and rows[32][28:33] == [1] * 5 and rows[29][8] == 1,
           'finder patterns with separators at three corners, the 5 x 5 alignment pattern at (30, 30), the dark module at (8, 29)')
    fmt = [necode.format_bits(k) for k in range(8)]
    mask = next(k for k in range(8) if fmt[k] == sum((rows[i][8] << i) for i in range(6)) + (rows[7][8] << 6) + (rows[8][8] << 7) + (rows[8][7] << 8)
                + sum((rows[8][14 - i] << i) for i in range(9, 15)))
    expect(mask == 4 and all((rows[8][37 - 1 - i] == (fmt[4] >> i) & 1) for i in range(8))
           and all((rows[37 - 15 + i][8] == (fmt[4] >> i) & 1) for i in range(8, 15)), 'the format bits carry level L (01) and mask 4 in both copies')
    for text in ('', 'A', 'hello', '网易云音乐', 'x' * necode.MAX, 'https://music.163.com/login?codekey=abcdefghijklmnopqrstuvwxyz012345',
                 'https://music.163.com/login?codekey=0123456789abcdef0123456789abcdef', 'The quick brown fox jumps over the lazy dog 0123456789 abcdefghijklmnopqrstuvwxyz'):
        r, got = c_make(text)
        expect(r == 37 and got == necode.bits(text), f'{len(text.encode())} bytes: the payload symbol equals the model')
    expect(c_make('x' * (necode.MAX + 1))[0] == 0 and c_make('x' * 500)[0] == 0, '107 bytes and longer are refused')
    expect(m.call(PSYMS['neqr_make'], a0=0, a1=buf, count=60000000) == 0
           and m.call(PSYMS['neqr_make'], a0=m.cstr('ok'), a1=0, count=60000000) == 0, 'NULL text or bits is refused')


NE_ROW_SONG, NE_ROW_PLAYLIST, NE_ROW_PODCAST, NE_ROW_PROGRAM, NE_ROW_ALBUM = 1, 2, 3, 4, 5
NE_BADGE_VIP, NE_BADGE_TRIAL, NE_BADGE_PLAYING = 1, 2, 4
NE_ROW_LIKED, NE_ROW_OWNED, NE_ROW_SUBSCRIBED = 8, 16, 32
NE_SCOPE_PERSONALIZED, NE_SCOPE_RECOMMEND, NE_SCOPE_PLAYLISTS, NE_SCOPE_PLAYLIST_TRACKS = 1, 2, 3, 4
NE_SCOPE_RECENT, NE_SCOPE_ALBUMS, NE_SCOPE_ALBUM_TRACKS, NE_SCOPE_DJ_SUB = 5, 6, 7, 8
NE_SCOPE_DJ_HOT, NE_SCOPE_DJ_PROGRAMS, NE_SCOPE_SONG_DETAILS = 9, 10, 11
ROW_SIZE, URL_SIZE, ROWS_SIZE = 680, 588, 12
O_KIND, O_FLAGS, O_ID, O_TITLE, O_SUB, O_ALBUM, O_ART, O_DUR = 0, 1, 2, 34, 162, 290, 418, 676


def _s32(v):
    return v - (1 << 32) if v & 0x80000000 else v


def _utf8(m, addr):
    return m.read_cstr(addr).encode('latin-1').decode('utf-8')


def _row(m, base):
    raw = bytes(m.u.mem_read(base, ROW_SIZE))
    def field(off, n):
        return raw[off:off + n].split(b'\0', 1)[0].decode('utf-8', 'replace')
    return {'kind': raw[O_KIND], 'flags': raw[O_FLAGS], 'id': field(O_ID, 32), 'title': field(O_TITLE, 128),
            'sub': field(O_SUB, 128), 'album': field(O_ALBUM, 128), 'art': field(O_ART, 256),
            'dur': int.from_bytes(raw[O_DUR:O_DUR + 4], 'little')}


def _url(m, base):
    raw = bytes(m.u.mem_read(base, URL_SIZE))
    def field(off, n):
        return raw[off:off + n].split(b'\0', 1)[0].decode('utf-8', 'replace')
    words = [int.from_bytes(raw[off:off + 4], 'little') for off in (568, 572, 576, 580)]
    return {'id': field(0, 32), 'url': field(32, 512), 'level': field(544, 16), 'type': field(560, 8),
            'br': words[0], 'sr': words[1], 'size': words[2], 'expi': words[3], 'valid': raw[584], 'trial': raw[585]}


def _rows(m, scope, j, count=30_000_000):
    out = m.alloc(ROWS_SIZE); m.u.mem_write(out, bytes(ROWS_SIZE))
    r = m.call(PSYMS['ne_parse_rows'], a0=scope, a1=m.cstr(j), a2=len(j.encode()), a3=out, count=count)
    p, n, trunc = m.word(out), m.word(out + 4), m.word(out + 8)
    rows = [_row(m, p + i * ROW_SIZE) for i in range(n)] if p else []
    return r, rows, trunc, out, p


# --------------------------------------------------------------------------- Task 3: pure JSON/cookie helpers and POST
SONG_A = '{"id":1001,"name":"Song A","ar":[{"name":"Artist 1"},{"name":"Artist 2"}],"al":{"name":"Album A","picUrl":"https://img/a"},"dt":234000,"fee":1,"freeTrialInfo":{"start":0,"end":30}}'
SONG_B = '{"id":"1002","name":"Song B","artists":[{"name":"Solo"}],"album":{"name":"Album B","picUrl":"https://img/b"},"duration":12345,"fee":0}'
SONG_C = '{"id":1003,"name":"Song C","ar":[],"al":{"name":"Album C","picUrl":"https://img/c"},"dt":1000,"fee":4}'


def parse_tests(ctx):
    """NetEase JSON snapshots (patch/neparse.c) for login, account, ids, rows, URLs and malformed input."""
    expect = ctx.expect
    m = Machine()
    code = lambda j, n=None: _s32(m.call(PSYMS['ne_parse_login_code'], a0=m.cstr(j), a1=len(j.encode()) if n is None else n, count=10_000_000))
    got_codes = [code(x) for x in ('{"code":801}', '{"code":-462}', '{"code":200,"unikey":"abc"}', '{"code":', '{"ok":true}', 'null')]
    expect(got_codes == [801, -462, 200, -1, -1, -1], f'login code parses signed business codes and rejects missing/truncated answers ({got_codes})')
    keybuf = m.alloc(160)
    key = lambda j, cap=160: (m.u.mem_write(keybuf, bytes(160)),
                              m.call(PSYMS['ne_parse_qr_key'], a0=m.cstr(j), a1=len(j.encode()), a2=keybuf, a3=cap, count=10_000_000),
                              m.read_cstr(keybuf))[1:]
    r, k = key('{"code":200,"unikey":"0123456789abcdef0123456789abcdef"}')
    expect(r == 1 and k == '0123456789abcdef0123456789abcdef', 'unikey is decoded')
    km = [key('{"code":200,"unikey":""}'), key('{"code":200,"unikey":"' + 'x' * 200 + '"}'),
          key('{"code":200,"unikey":"' + 'x' * 100 + '"}', cap=80), key('{"code":200,"unikey":"a\\u0031"}')]
    expect(km[0][0] == 0 and km[1][0] == 0 and km[2][0] == 0 and km[3] == (1, 'a1'),
           'unikey must be non-empty, under 128 bytes and fit the caller\'s cap; JSON escapes decode')

    uidd, nick = m.alloc(64), m.alloc(128)
    def acct2(j):
        m.u.mem_write(uidd, bytes(64)); m.u.mem_write(nick, bytes(128)); vp = m.alloc(4); m.setword(vp, 0xdead)
        m.setword(STACK + 16, nick); m.setword(STACK + 20, 128); m.setword(STACK + 24, vp)
        r = m.call(PSYMS['ne_parse_account'], a0=m.cstr(j), a1=len(j.encode()), a2=uidd, a3=64, count=10_000_000)
        return r, m.read_cstr(uidd), _utf8(m, nick), m.word(vp)
    r, uid, nk, vp = acct2('{"code":200,"profile":{"userId":12345678901234567890,"nickname":"Long昵称\\u4e2d","vipType":11},"account":{"id":12345678901234567890}}')
    expect(r == 1 and uid == '12345678901234567890' and nk == 'Long昵称中' and vp == 1, 'account keeps a >64-bit id as its digit string, decodes the nickname and marks vip')
    r, uid, nk, vp = acct2('{"code":200,"profile":{"userId":"77","nickname":"Free","vipType":0},"account":{"id":77}}')
    expect(r == 1 and uid == '77' and nk == 'Free' and vp == 0, 'a non-vip string id account parses')
    r, uid, nk, vp = acct2('{"code":200,"account":{"id":9}}')
    expect(r == 0 and acct2('{"code":301,"profile":{"userId":1,"nickname":"x"}}')[0] == 0 and acct2('{"code":200,"profile":{"userId":1,"nickname":"x"')[0] == 0,
           'missing profile, code 301 and truncated account answers fail')

    ids = m.alloc(8 * 32); ids_n = 8 * 32; cnt = m.alloc(4)
    def get_ids(j, max_=8):
        m.u.mem_write(ids, bytes(ids_n)); m.setword(cnt, 0xdead); m.setword(STACK + 16, cnt)
        r = m.call(PSYMS['ne_parse_ids'], a0=m.cstr(j), a1=len(j.encode()), a2=ids, a3=max_, count=10_000_000)
        return r, [m.read_cstr(ids + i * 32) for i in range(max_ if m.word(cnt) > max_ else m.word(cnt))], m.word(cnt)
    r, got, c = get_ids('{"code":200,"playlist":{"trackCount":3,"trackIds":[{"id":100},{"id":9007199254740993},{"id":"555"}]}}')
    expect(r == 1 and c == 3 and got == ['100', '9007199254740993', '555'], 'trackIds preserve numeric and string ids, including beyond 2^53')
    r, got, c = get_ids('{"playlist":{"trackIds":[{"id":1},{"id":2},{"id":3}]}}', max_=2)
    expect(r == 1 and c == 2 and got == ['1', '2'], 'ne_parse_ids respects max')
    expect(get_ids('{"playlist":{"trackIds":{}}}')[0] == 0 and get_ids('{"playlist":{"trackIds":[{"id":1}')[0] == 0, 'missing or truncated trackIds fail')

    # personalized
    scope = lambda name: globals()['NE_SCOPE_' + name]
    r, rows, trunc, out, p = _rows(m, scope('PERSONALIZED'), '{"code":200,"result":[{"id":10,"name":"Daily 推荐","copywriter":"编辑","trackCount":12,"picUrl":"https://p1"},{"id":11,"name":"No Copywrite","trackCount":7,"picUrl":"https://p2"}]}')
    expect(r == 1 and len(rows) == 2 and rows[0]['kind'] == NE_ROW_PLAYLIST and rows[0]['id'] == '10' and rows[0]['title'] == 'Daily 推荐' and rows[0]['sub'] == '编辑' and rows[0]['art'] == 'https://p1'
           and rows[1]['sub'] == '7', 'personalized playlists: name, copywriter (or track count), artwork and playlist rows')
    m.call(PSYMS['ne_rows_free'], a0=out, count=1_000_000)
    expect(m.word(out) == 0 and m.word(out + 4) == 0 and m.word(out + 8) == 0, 'ne_rows_free releases and zeroes the vector')

    # daily recommendations
    j = '{"code":200,"data":{"dailySongs":[' + SONG_A + ',' + SONG_B + ']}}'
    r, rows, trunc, out, p = _rows(m, scope('RECOMMEND'), j)
    expect(r == 1 and len(rows) == 2 and rows[0]['kind'] == NE_ROW_SONG and rows[0]['id'] == '1001' and rows[0]['title'] == 'Song A' and rows[0]['sub'] == 'Artist 1, Artist 2'
           and rows[0]['album'] == 'Album A' and rows[0]['art'] == 'https://img/a' and rows[0]['dur'] == 234000 and rows[0]['flags'] & (NE_BADGE_VIP | NE_BADGE_TRIAL) == (NE_BADGE_VIP | NE_BADGE_TRIAL)
           and rows[1]['id'] == '1002' and rows[1]['sub'] == 'Solo' and rows[1]['album'] == 'Album B' and rows[1]['dur'] == 12345 and rows[1]['flags'] & (NE_BADGE_VIP | NE_BADGE_TRIAL) == 0,
           'daily songs: artists joined, album/art/duration, VIP+TRIAL flags from fee/freeTrialInfo, old artists/album/duration names too')
    m.call(PSYMS['ne_rows_free'], a0=out, count=1_000_000)

    # user playlists: specialType 5 first, created vs subscribed flags
    j = '{"code":200,"playlist":[{"id":1,"name":"Created 2","userId":42,"subscribed":false,"specialType":0,"trackCount":3,"picUrl":"https://c2"},{"id":9,"name":"Liked","userId":42,"subscribed":false,"specialType":5,"trackCount":69,"picUrl":"https://liked"},{"id":10,"name":"Fav","userId":7,"subscribed":true,"specialType":100,"trackCount":5,"picUrl":"https://fav"}]}'
    r, rows, trunc, out, p = _rows(m, scope('PLAYLISTS'), j)
    expect(r == 1 and [x['id'] for x in rows] == ['9', '1', '10'] and [x['title'] for x in rows] == ['Liked', 'Created 2', 'Fav']
           and rows[0]['flags'] & NE_ROW_LIKED and rows[0]['flags'] & NE_ROW_OWNED and not rows[0]['flags'] & NE_ROW_SUBSCRIBED
           and rows[1]['flags'] & NE_ROW_OWNED and not rows[1]['flags'] & NE_ROW_LIKED and rows[2]['flags'] & NE_ROW_SUBSCRIBED and not rows[2]['flags'] & NE_ROW_OWNED,
           'playlists: the specialType 5 liked list is moved first; flags carry liked/owned/subscribed')
    m.call(PSYMS['ne_rows_free'], a0=out, count=1_000_000)

    # playlist tracks, truncation and missing tracks
    j = '{"code":200,"playlist":{"trackCount":2,"trackIds":[{"id":1001},{"id":1002}],"tracks":[' + SONG_A + ',' + SONG_B + ']}}'
    r, rows, trunc, out, p = _rows(m, scope('PLAYLIST_TRACKS'), j)
    expect(r == 1 and len(rows) == 2 and [x['id'] for x in rows] == ['1001', '1002'] and trunc == 0, 'playlist detail tracks parse as song rows')
    m.call(PSYMS['ne_rows_free'], a0=out, count=1_000_000)
    r, rows, trunc, out, p = _rows(m, scope('PLAYLIST_TRACKS'), '{"code":200,"playlist":{"trackCount":1001,"trackIds":[],"tracks":[' + SONG_A + ']}}')
    expect(r == 1 and len(rows) == 1 and trunc == 1, 'a playlist claiming more than 1000 tracks marks the result truncated')
    m.call(PSYMS['ne_rows_free'], a0=out, count=1_000_000)
    r, rows, trunc, out, p = _rows(m, scope('PLAYLIST_TRACKS'), '{"code":200,"playlist":{"trackCount":2,"trackIds":[{"id":1},{"id":2}],"tracks":[' + SONG_A + ']}}')
    expect(r == 1 and len(rows) == 1 and trunc == 0, 'fewer embedded tracks than trackIds: the worker compares with ne_parse_ids')
    m.call(PSYMS['ne_rows_free'], a0=out, count=1_000_000)

    # recent: data.list[].data, dedupe by id
    j = '{"code":200,"data":{"list":[{"data":' + SONG_A + '},{"data":' + SONG_A + '},{"data":' + SONG_C + '}]}}'
    r, rows, trunc, out, p = _rows(m, scope('RECENT'), j)
    expect(r == 1 and [x['id'] for x in rows] == ['1001', '1003'] and rows[1]['flags'] & NE_BADGE_VIP, 'recent songs parse from data.list[].data and keep the first of duplicate ids')
    m.call(PSYMS['ne_rows_free'], a0=out, count=1_000_000)

    # albums, album tracks
    r, rows, trunc, out, p = _rows(m, scope('ALBUMS'), '{"code":200,"data":[{"id":77,"name":"Album X","artist":{"name":"Artist X"},"picUrl":"https://alb/x"}]}')
    expect(r == 1 and len(rows) == 1 and rows[0]['kind'] == NE_ROW_ALBUM and rows[0]['id'] == '77' and rows[0]['title'] == 'Album X' and rows[0]['sub'] == 'Artist X' and rows[0]['art'] == 'https://alb/x',
           'album sublist rows: name, artist and cover')
    m.call(PSYMS['ne_rows_free'], a0=out, count=1_000_000)
    r, rows, trunc, out, p = _rows(m, scope('ALBUM_TRACKS'), '{"code":200,"album":{"id":77},"songs":[' + SONG_A + ',' + SONG_B + ']}')
    expect(r == 1 and [x['title'] for x in rows] == ['Song A', 'Song B'], 'album details parse their songs into song rows')
    m.call(PSYMS['ne_rows_free'], a0=out, count=1_000_000)

    # podcasts: subscription/hot lists and programs (mainTrackId as the song id)
    for sc, extra in (('DJ_SUB', '{"code":200,"djRadios":['), ('DJ_HOT', '{"code":200,"djRadios":[')):
        r, rows, trunc, out, p = _rows(m, scope(sc), extra + '{"id":88,"name":"Podcast X","dj":{"nickname":"DJ X"},"picUrl":"https://pod/x"}]}')
        expect(r == 1 and len(rows) == 1 and rows[0]['kind'] == NE_ROW_PODCAST and rows[0]['id'] == '88' and rows[0]['title'] == 'Podcast X' and rows[0]['sub'] == 'DJ X' and rows[0]['art'] == 'https://pod/x', f'{sc} podcasts parse')
        m.call(PSYMS['ne_rows_free'], a0=out, count=1_000_000)
    j = '{"code":200,"programs":[{"id":9001,"name":"Ep 1","mainTrackId":1001,"duration":180000,"coverUrl":"https://ep/1","radio":{"name":"Podcast X","picUrl":"https://r/x"},"dj":{"nickname":"DJ X"}},{"id":9002,"name":"Ep 2","mainSong":{"id":1002},"duration":90000,"radio":{"name":"Podcast Y","picUrl":"https://r/y"}}]}'
    r, rows, trunc, out, p = _rows(m, scope('DJ_PROGRAMS'), j)
    expect(r == 1 and len(rows) == 2 and rows[0]['kind'] == NE_ROW_PROGRAM and rows[0]['id'] == '1001' and rows[0]['title'] == 'Ep 1' and rows[0]['sub'] == 'Podcast X' and rows[0]['art'] == 'https://ep/1' and rows[0]['dur'] == 180000
           and rows[1]['id'] == '1002' and rows[1]['sub'] == 'Podcast Y' and rows[1]['art'] == 'https://r/y' and rows[1]['dur'] == 90000,
           'programs use mainTrackId or mainSong.id as the playable song id and carry the show cover/title/duration')
    m.call(PSYMS['ne_rows_free'], a0=out, count=1_000_000)
    r, rows, trunc, out, p = _rows(m, scope('SONG_DETAILS'), '{"code":200,"songs":[' + SONG_B + ',' + SONG_A + ']}')
    expect(r == 1 and [x['id'] for x in rows] == ['1002', '1001'], 'song details keep the response order (the worker pairs with the requested ids)')
    m.call(PSYMS['ne_rows_free'], a0=out, count=1_000_000)
    expect(_rows(m, scope('RECOMMEND'), '{"code":200,"data":{"dailySongs":[]}}')[:3] == (1, [], 0)
           and _rows(m, scope('RECOMMEND'), '{"code":200,"data":{"dailySongs":[{"id":1')[:3] == (0, [], 0)
           and _rows(m, scope('RECOMMEND'), 'not json')[:3] == (0, [], 0) and _rows(m, 99, '{}')[:3] == (0, [], 0),
           'empty arrays succeed, truncated/malformed/unknown-scope answers fail cleanly')
    for _, _, _, out, p in (_rows(m, scope('RECOMMEND'), '{"data":{"dailySongs":[]}}'),):
        if p: m.call(PSYMS['ne_rows_free'], a0=out, count=1_000_000)

    # URLs: actual level, defaults, trial, invalid URL rules, out-of-order batch preserved
    datas = [
        '{"id":1002,"code":200,"url":"https://m7.music.126.net/aaa.flac","level":"lossless","type":"flac","br":999000,"sr":44100,"size":123456,"freeTrialInfo":null}',
        '{"id":1001,"code":200,"url":"https://m7.music.126.net/bbb.flac","level":"jyeffect","type":"flac","br":96000,"sr":96000,"size":1,"expi":600,"freeTrialInfo":{"start":0,"end":30}}',
        '{"id":1003,"code":200,"url":"https://m7.music.126.net/c|d.flac","level":"standard","type":"mp3","br":128000,"sr":44100,"size":2,"expi":1200}',
        '{"id":1004,"code":200,"url":"ftp://m7.music.126.net/e.flac","level":"standard","type":"mp3","br":1,"sr":1,"size":1}',
        '{"id":1005,"code":200,"url":"https://m7.music.126.net/bad}.flac","level":"standard","type":"mp3","br":1,"sr":1,"size":1}',
        '{"id":1006,"code":200,"url":"https://m7.music.126.net/' + 'x' * 500 + '.flac","level":"standard","type":"mp3","br":1,"sr":1,"size":1}',
        '{"id":1007,"code":404,"url":"https://m7.music.126.net/g.flac","level":"standard","type":"mp3","br":1,"sr":1,"size":1}',
    ]
    uj = '{"code":200,"data":[' + ','.join(datas) + ']}'
    ubuf = m.alloc(8 * URL_SIZE); m.u.mem_write(ubuf, bytes(8 * URL_SIZE))
    r = m.call(PSYMS['ne_parse_urls'], a0=m.cstr(uj), a1=len(uj.encode()), a2=ubuf, a3=8, count=20_000_000)
    urls = [_url(m, ubuf + i * URL_SIZE) for i in range(7)]
    expect(r == 7 and [u['id'] for u in urls] == ['1002', '1001', '1003', '1004', '1005', '1006', '1007'], 'batch URLs keep their response order for pairing by id')
    expect(urls[0]['level'] == 'lossless' and urls[0]['type'] == 'flac' and urls[0]['br'] == 999000 and urls[0]['sr'] == 44100 and urls[0]['size'] == 123456 and urls[0]['expi'] == 1200 and urls[0]['valid'] == 1 and urls[0]['trial'] == 0,
           'a URL entry defaults expi to 1200 s, valid and not trial when freeTrialInfo is null')
    expect(urls[1]['level'] == 'jyeffect' and urls[1]['expi'] == 600 and urls[1]['valid'] == 1 and urls[1]['trial'] == 1, 'a downgraded level is kept as returned and a trial object sets trial')
    expect(urls[2]['valid'] == 0 and urls[3]['valid'] == 0 and urls[4]['valid'] == 0 and urls[5]['valid'] == 0 and urls[6]['valid'] == 0,
           'URLs with | or }, non-http(s), 512+ bytes or an error code are marked invalid')
    r = m.call(PSYMS['ne_parse_urls'], a0=m.cstr(uj), a1=len(uj.encode()), a2=ubuf, a3=2, count=20_000_000)
    expect(r == 2, 'ne_parse_urls stops at max')
    expect(_s32(m.call(PSYMS['ne_parse_urls'], a0=m.cstr('{"code":200}'), a1=12, a2=ubuf, a3=8, count=10_000_000)) == -1
           and _s32(m.call(PSYMS['ne_parse_urls'], a0=m.cstr('{"code":200,"data":[{"id":1'), a1=25, a2=ubuf, a3=8, count=10_000_000)) == -1,
           'missing/truncated URL answers return -1')


def cookie_tests(ctx):
    """Cookie jar merging/reading/import (patch/neparse.c) and the POST option of net_perform (patch/net.c)."""
    expect = ctx.expect
    m = Machine()
    jar = m.alloc(300); out = m.alloc(300)
    def merge(line, cap=300, reset=None):
        if reset is not None: m.u.mem_write(jar, reset.encode() + b'\0' + bytes(299 - len(reset)))
        return m.call(PSYMS['ne_cookie_merge'], a0=jar, a1=cap, a2=m.cstr(line), count=5_000_000), m.read_cstr(jar)
    m.u.mem_write(jar, bytes(300))
    r, j = merge('Set-Cookie: MUSIC_U=token123; Path=/; Domain=.music.163.com; HttpOnly\r\n')
    expect(r == 1 and j == 'MUSIC_U=token123', 'a Set-Cookie line merges the whitelisted MUSIC_U and drops attributes')
    r, j = merge('__csrf=csrf456; Path=/')
    expect(r == 1 and j == 'MUSIC_U=token123; __csrf=csrf456', 'a second whitelisted key appends')
    r, j = merge('BAIDUID=abc; Path=/')
    expect(r == 0 and j == 'MUSIC_U=token123; __csrf=csrf456', 'a non-whitelisted key is ignored')
    r, j = merge('MUSIC_U=token123; Path=/')
    expect(r == 0 and j == 'MUSIC_U=token123; __csrf=csrf456', 'an unchanged value is not a change')
    for line in ('MUSIC_U=a', 'MUSIC_A_T=t', 'MUSIC_R_T=rt', 'MUSIC_R_U=ru', 'MUSIC_SNS=sns', 'NMTID=nmt', 'MUSIC_A=a'):
        r, j = merge(line)
        expect(r == 1, f'whitelisted login key {line!r} is merged')
    expect(all(k in j for k in ('MUSIC_U=a', 'MUSIC_A_T=t', 'MUSIC_R_T=rt', 'MUSIC_R_U=ru', 'MUSIC_SNS=sns', 'NMTID=nmt', 'MUSIC_A=a'))
           and j.count('MUSIC_U=') == 1, f'whitelisted login keys are kept without duplicates ({j})')
    r, j = merge('MUSIC_U=abc\x01def')
    expect(r == 0 and j.count('MUSIC_U=a') == 1, 'a control byte in a Set-Cookie line is refused')
    r, j = merge('MUSIC_U=a', reset='MUSIC_U=a')
    r2, j2 = merge('MUSIC_U=this-value-is-far-too-long-for-the-tiny-buffer', cap=16)
    expect(r2 == 0 and j2 == 'MUSIC_U=a', 'a merge that would overflow the jar leaves it unchanged')
    def value(key, jar_text):
        m.u.mem_write(jar, jar_text.encode() + b'\0'); m.u.mem_write(out, bytes(300))
        r = m.call(PSYMS['ne_cookie_value'], a0=jar, a1=m.cstr(key), a2=out, a3=300, count=5_000_000)
        return r, m.read_cstr(out)
    r, v = value('MUSIC_U', 'MUSIC_U=token123; __csrf=csrf456')
    expect(r == out and v == 'token123' and value('__csrf', 'MUSIC_U=token123; __csrf=csrf456') == (out, 'csrf456')
           and value('MUSIC_U', 'MUSIC_U=token123; __csrf=csrf456')[1] == 'token123' and value('NOPE', 'MUSIC_U=token123') == (0, ''),
           'ne_cookie_value returns the exact key\'s value or NULL')
    def imp(text, cap=300, n=None):
        m.u.mem_write(out, bytes(300))
        r = m.call(PSYMS['ne_cookie_parse_import'], a0=m.cstr(text) if text is not None else 0, a1=(len(text.encode()) if text is not None else 0) if n is None else n,
                   a2=out, a3=cap, count=5_000_000)
        return _s32(r), m.read_cstr(out)
    r, j = imp('Cookie: NMTID=nmt; MUSIC_U=u1; __csrf=c1; BAIDUID=drop; MUSIC_R_T=rt\r\n')
    expect(r == 1 and j == 'NMTID=nmt; MUSIC_U=u1; __csrf=c1; MUSIC_R_T=rt', 'browser cookie import keeps only whitelisted keys in order')
    expect(imp('FOO=bar')[0] == 0 and imp('FOO=bar')[1] == '' and imp('MUSIC_U=abc; BROKEN')[0] == -1 and imp('MUSIC_U=abc\x01')[0] == -1
           and imp('MUSIC_U')[0] == -1 and imp('x' * 16385)[0] == -1 and imp(None)[0] == -1 and imp('', n=0)[0] == -1,
           'import rejects malformed, control-byte, over-16KB and missing input; no whitelisted key returns 0')
    ov = imp('MUSIC_U=' + 'y' * 250, cap=64)
    expect(ov[0] == -1, f'an import that does not fit the output buffer fails ({ov})')


def format_tests(ctx):
    """net_perform sends form POST fields only when post is set and not NET_HEAD."""
    expect = ctx.expect
    m = Machine()
    opts = []
    def site(url, o):
        opts.append(dict(o)); return {'rc': 0, 'code': 200, 'body': b''}
    m.curl_site = site
    req = m.alloc(128)
    def run(flags=0, post=None, plen=0):
        m.u.mem_write(req, bytes(128))
        m.setword(req + 0, m.cstr('https://interface.music.163.com/api/login/qrcode/unikey'))
        m.setword(req + 4, 0)    # write callback (empty body: never called)
        m.setword(req + 80, flags)
        if post is not None:
            m.setword(req + 84, m.cstr(post)); m.setword(req + 88, len(post.encode()) if plen == 'len' else plen)
        opts.clear()
        rc = m.call(PSYMS['net_perform'], a0=req, count=20_000_000)
        return rc, opts[-1] if opts else {}
    rc, o = run()
    expect(rc == 0 and 10015 not in o and 60 not in o, 'GET (post NULL) sets neither POSTFIELDS nor POSTFIELDSIZE')
    rc, o = run(post='type=3&key=abc', plen='len')
    expect(rc == 0 and o.get(10015) and o.get(60) == len('type=3&key=abc'), 'a POST sets the body pointer and length')
    rc, o = run(post='', plen='len')
    expect(rc == 0 and o.get(10015) is not None and o.get(60) == 0, 'an empty post pointer is still a POST with a zero length')
    rc, o = run(flags=4, post='type=3', plen='len')   # NET_HEAD
    expect(rc == 0 and o.get(44) == 1 and 10015 not in o and 60 not in o, 'NET_HEAD ignores post and sends headers only')


SECTIONS = [registry_tests, qr_tests, parse_tests, cookie_tests, format_tests]
