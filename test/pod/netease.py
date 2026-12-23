"""NetEase Cloud Music direct module (docs/modules/netease.md): registry/quality, QR, API/parsers, login page, playback bridge/queue refresh/hook 51, browse UI and shared UI isolation."""
import json
import os
import re
import urllib.parse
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


s32 = _s32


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


CA = '/etc/m1plus-cacert.pem'
NE_COOKIE = '/mnt/mmc/.m1plus/netease-cookie'
NE_IMPORT = '/mnt/mmc/.m1plus/netease-cookie-import.txt'
RES_SIZE = 232
K_KEY, K_POLL, K_VERIFY, K_IMPORT, K_LOGOUT, K_ACCOUNT, K_ROWS, K_URLS, K_LIKE, K_SCROBBLE = 1, 2, 3, 4, 5, 6, 7, 8, 9, 10
NE_OK, NE_ERR, NE_NOWIFI, NE_NOCLOCK, NE_NOCERT, NE_CERT, NE_AUTH, NE_BLOCKED = 0, 1, 2, 3, 4, 5, 6, 7
NL_IDLE, NL_KEY_LOADING, NL_SHOW_QR, NL_SCANNED, NL_EXPIRED, NL_VERIFYING, NL_BLOCKED, NL_ERROR, NL_LOGGED_IN_VIEW = range(9)


class ApiSite:
    """Scripted NetEase server for the worker tests: records every request (URL, form body, header lines, options) and answers."""
    def __init__(self, m, answers=None):
        self.m, self.reqs = m, []
        self.answers = list(answers) if answers is not None else None

    def __call__(self, url, o):
        m = self.m
        body = bytes(m.u.mem_read(o[10015], o[60])) if 10015 in o else None
        heads, p = [], o.get(10023, 0)
        while p:
            heads.append(m.read_cstr(m.word(p))); p = m.word(p + 4)
        form = urllib.parse.parse_qsl(body.decode('ascii'), keep_blank_values=True, strict_parsing=True) if body is not None and 'Content-Type: application/x-www-form-urlencoded' in heads else None
        req = {'url': url, 'o': dict(o), 'body': body, 'headers': heads, 'form': form}
        self.reqs.append(req)
        if self.answers is None: return {'rc': 0, 'code': 200, 'body': b'{"code":200}'}
        if len(self.answers) == 1: ans = self.answers[0]
        else: ans = self.answers.pop(0)
        return ans(req) if callable(ans) else ans


def api_m(answers=None, jar=None):
    """A machine with the CA bundle, a deterministic /dev/urandom, a clock and the scripted NetEase server."""
    m = Machine()
    m.wall = 1800000000
    m.present.add(CA)
    m.fs['/dev/urandom'] = bytes(range(128))
    if jar is not None: m.fs[NE_COOKIE] = jar.encode() if isinstance(jar, str) else jar
    m.site = ApiSite(m, answers)
    m.curl_site = m.site
    return m


def api_take(m):
    """Takes the next result into a Python record and frees it in the payload."""
    out = m.alloc(RES_SIZE); m.u.mem_write(out, bytes(RES_SIZE))
    if m.call(PSYMS['ne_api_take'], a0=out, count=5_000_000) != 1: return None
    code = lambda addr: m.read_cstr(addr).encode('latin-1').decode('utf-8')
    p, n, trunc = m.word(out + 212), m.word(out + 216), m.word(out + 220)
    rows = [_row(m, p + i * ROW_SIZE) for i in range(n)] if p else []
    up, un = m.word(out + 224), m.word(out + 228)
    urls = [_url(m, up + i * URL_SIZE) for i in range(un)] if up else []
    res = {'kind': _s32(m.word(out)), 'gen': m.word(out + 4), 'code': _s32(m.word(out + 8)), 'login_code': _s32(m.word(out + 12)),
           'vip': _s32(m.word(out + 16)), 'unikey': code(out + 20), 'uid': code(out + 84), 'nick': code(out + 116),
           'rows': rows, 'truncated': trunc, 'urls': urls}
    m.call(PSYMS['ne_result_free'], a0=out, count=2_000_000)
    res['freed'] = m.word(out + 212) == 0 and m.word(out + 224) == 0
    return res


def hdr(req, name):
    for h in req['headers']:
        if h.lower().startswith(name.lower() + ':'): return h[len(name) + 1:].strip()
    return None


def cookie_in(req):
    c = hdr(req, 'Cookie') or ''
    out = {}
    for part in c.split(';'):
        if '=' in part:
            k, v = part.strip().split('=', 1); out[k] = v
    return out


def form_dict(req):
    return dict(req['form'] or [])


def http_tests(ctx):
    """NetEase API transport: form POST, headers, cookie base, guards/caps, tls/3xx/429/overflow and cancellation."""
    expect = ctx.expect
    m = api_m([{'rc': 0, 'code': 200, 'body': b'{"code":200,"unikey":"abc123"}'}])
    before = s32(m.call(PSYMS['ne_auth_gen'], count=100000))
    r = s32(m.call(PSYMS['ne_api_key'], a0=7, count=2_000_000))
    expect(r == NE_OK and m.thread is not None and [c[0] for c in m.calls].count('pthread_create') == 1, 'ne_api_key queues and starts one detached worker')
    expect(m.call(PSYMS['ne_api_step'], count=50_000_000) == 1, 'the job runs through ne_api_step')
    res = api_take(m)
    expect(res['kind'] == K_KEY and res['gen'] == 7 and res['code'] == NE_OK and res['login_code'] == 200 and res['unikey'] == 'abc123' and res['freed'],
           f'QR unikey result is signed with gen 7 and freed after take ({res})')
    req = m.site.reqs[0]; o = req['o']
    expect(req['url'] == 'https://interface.music.163.com/api/login/qrcode/unikey' and form_dict(req) == {'type': '3'}
           and o.get(13) == 25 and o.get(78) == 10 and o.get(52) == 0 and o.get(68) == 0 and o.get(45) == 1 and o.get(181) == 2 and o.get(182) == 2
           and o.get(99) == 1 and o.get(10065) == CA and o.get(20011) and o.get(20079) and o.get(20219),
           'the request is a strict HTTPS POST (flags, 10 s connect, 25 s total, no redirects, CA bundle, callbacks)')
    expect(hdr(req, 'Content-Type') == 'application/x-www-form-urlencoded' and hdr(req, 'Referer') == 'https://music.163.com'
           and hdr(req, 'User-Agent') == 'NeteaseMusic 9.0.90/5038 (iPhone; iOS 16.2; zh_CN)', 'the NetEase headers and iPhone user agent are sent')
    ck = cookie_in(req)
    expect(ck.get('__remember_me') == 'true' and ck.get('ntes_kaola_ad') == '1' and ck.get('WEVNSM') == '1.0.0'
           and ck.get('osver') == 'Microsoft-Windows-10-Professional-build-19045-64bit' and ck.get('os') == 'pc' and ck.get('channel') == 'netease'
           and ck.get('appver') == '3.1.17.204416' and re.fullmatch(r'[0-9a-f]{64}', ck.get('_ntes_nuid', '')) and re.fullmatch(r'[0-9a-f]{52}', ck.get('deviceId', ''))
           and re.fullmatch(r'00O[0-9a-f]{38}', ck.get('NMTID', '')) and re.fullmatch(r'[0-9a-f]{6}\.\d+\.01\.0', ck.get('WNMCID', '')) and ',' in ck.get('_ntes_nnid', ''),
           f'the generated base cookies travel with every request ({sorted(ck)})')
    expect(m.call(PSYMS['ne_auth_gen'], count=100000) == before, 'a QR key request does not change the auth generation')

    # 3xx, 429, 5xx fail even if curl returns 0; TLS failures are told apart; the 2 MiB cap aborts a huge body
    for label, ans, want in (('302 redirect', {'rc': 0, 'code': 302, 'body': b''}, NE_ERR), ('429', {'rc': 0, 'code': 429, 'body': b''}, NE_ERR),
                             ('500', {'rc': 0, 'code': 500, 'body': b''}, NE_ERR), ('bad certificate', {'rc': 60, 'code': 0}, NE_CERT),
                             ('bad CA file', {'rc': 77, 'code': 0}, NE_NOCERT), ('network error', {'rc': 6, 'code': 0}, NE_ERR),
                             ('body over 2 MiB', {'rc': 0, 'code': 200, 'body': b'x' * (2 * 1024 * 1024 + 1)}, NE_ERR)):
        mm = api_m([ans])
        expect(s32(mm.call(PSYMS['ne_api_key'], a0=1, count=2_000_000)) == NE_OK and mm.call(PSYMS['ne_api_step'], count=60_000_000) == 1
               and (res := api_take(mm)) is not None and res['code'] == want, f'{label}: the worker returns code {want} ({res if "res" in locals() else None})')
    mm = api_m([{'rc': 0, 'code': 200, 'body': b'{"code":200,"unikey":"k"}'}])
    mm.call(PSYMS['ne_api_key'], a0=1, count=2_000_000); mm.call(PSYMS['ne_api_key'], a0=2, count=2_000_000)
    mm.call(PSYMS['ne_api_cancel_all'], count=1_000_000)
    expect(mm.call(PSYMS['ne_api_step'], count=1_000_000) == 0 and api_take(mm) is None and not mm.site.reqs, 'cancel_all drops queued jobs and their results')
    mm = api_m([{'rc': 0, 'code': 200, 'body': b'{"code":200,"unikey":"k"}'}]); mm.thread_ok = False
    expect(s32(mm.call(PSYMS['ne_api_key'], a0=1, count=2_000_000)) == NE_ERR and mm.call(PSYMS['ne_api_step'], count=1_000_000) == 0,
           'a worker thread that cannot start fails the command')


def api_tests(ctx):
    """API commands, row scopes (including unordered 32-batch details), URL pairing, like, scrobble and logout."""
    expect = ctx.expect
    JAR = 'MUSIC_U=token; __csrf=csrf'
    def run_job(m, fn, *args, count=120_000_000):
        rr = s32(m.call(fn, count=2_000_000, **{f'a{i}': v for i, v in enumerate(args)}))
        return rr, m.call(PSYMS['ne_api_step'], count=count), api_take(m)

    # account and auth errors
    prof = {'rc': 0, 'code': 200, 'body': b'{"code":200,"profile":{"userId":"42","nickname":"Nick","vipType":3},"account":{"id":42}}'}
    m = api_m([prof], jar=JAR)
    rr, st, res = run_job(m, PSYMS['ne_api_account'], 5)
    expect(rr == NE_OK and st == 1 and res['kind'] == K_ACCOUNT and res['gen'] == 5 and res['code'] == NE_OK and res['uid'] == '42' and res['nick'] == 'Nick' and res['vip'] == 1,
           f'account returns uid/nick/vip ({res})')
    req = m.site.reqs[0]
    expect(req['url'] == 'https://interface.music.163.com/api/nuser/account/get' and req['form'] == [] and cookie_in(req).get('MUSIC_U') == 'token' and hdr(req, 'Cookie') is not None,
           'account is a form POST with the stored login cookie')
    for label, ans, want in (('301', {'rc': 0, 'code': 200, 'body': b'{"code":301}'}, NE_AUTH),
                             ('null profile', {'rc': 0, 'code': 200, 'body': b'{"code":200,"account":{"id":1}}'}, NE_AUTH),
                             ('blocked -462', {'rc': 0, 'code': 200, 'body': b'{"code":-462}'}, NE_BLOCKED)):
        mm = api_m([ans], jar=JAR); rr, st, res = run_job(mm, PSYMS['ne_api_account'], 1)
        expect(rr == NE_OK and res['code'] == want, f'account {label}: {want} ({res})')

    # rows: every scope's request shape and parsed result
    def rows_case(scope, ident, answers, check_rows=None, check_req=None):
        mm = api_m(answers, jar=JAR)
        rr, st, res = run_job(mm, PSYMS['ne_api_rows'], scope, mm.cstr(ident) if ident is not None else 0, 9)
        expect(rr == NE_OK and st == 1 and res is not None and res['kind'] == K_ROWS and res['gen'] == 9 and res['code'] == NE_OK and res['freed'],
               f'{scope}: rows result ({res})')
        if check_rows: check_rows(res, mm)
        if check_req: check_req(mm.site.reqs[0], mm.site.reqs)
        return mm, res
    def body(x): return {'rc': 0, 'code': 200, 'body': json.dumps(x, ensure_ascii=False).encode()}
    _, res = rows_case(NE_SCOPE_PERSONALIZED, None, [body({'code': 200, 'result': [{'id': 10, 'name': 'Daily', 'copywriter': 'Ed', 'picUrl': 'https://p'}]})],
                       lambda r, m: expect([x['title'] for x in r['rows']] == ['Daily'], 'personalized rows'),
                       lambda req, allr: expect(req['url'].endswith('/api/personalized/playlist') and form_dict(req).get('limit') == '30' and form_dict(req).get('total') == 'true', 'personalized request'))
    _, res = rows_case(NE_SCOPE_RECOMMEND, None, [body({'code': 200, 'data': {'dailySongs': [json.loads(SONG_A), json.loads(SONG_B)]}})],
                       lambda r, m: expect([x['id'] for x in r['rows']] == ['1001', '1002'] and r['rows'][0]['flags'] & NE_BADGE_VIP, 'recommend rows'),
                       lambda req, allr: expect(req['url'].endswith('/api/v3/discovery/recommend/songs') and req['form'] == [], 'recommend request'))
    _, res = rows_case(NE_SCOPE_PLAYLISTS, '42', [body({'code': 200, 'playlist': [{'id': 1, 'name': 'C', 'subscribed': False, 'specialType': 0}, {'id': 9, 'name': 'Liked', 'subscribed': False, 'specialType': 5}]})],
                       lambda r, m: expect([x['id'] for x in r['rows']] == ['9', '1'], 'playlists rows'),
                       lambda req, allr: expect(req['url'].endswith('/api/user/playlist') and form_dict(req).get('uid') == '42' and form_dict(req).get('limit') == '1000', 'playlists request'))
    _, res = rows_case(NE_SCOPE_RECENT, None, [body({'code': 200, 'data': {'list': [{'data': json.loads(SONG_A)}, {'data': json.loads(SONG_C)}]}})],
                       lambda r, m: expect([x['id'] for x in r['rows']] == ['1001', '1003'], 'recent rows'),
                       lambda req, allr: expect(req['url'].endswith('/api/play-record/song/list') and form_dict(req).get('limit') == '1000', 'recent request'))
    _, res = rows_case(NE_SCOPE_ALBUMS, None, [body({'code': 200, 'data': [{'id': 77, 'name': 'A', 'artist': {'name': 'Art'}, 'picUrl': 'https://a'}]})],
                       lambda r, m: expect(r['rows'][0]['kind'] == NE_ROW_ALBUM and r['rows'][0]['sub'] == 'Art', 'albums rows'),
                       lambda req, allr: expect(req['url'].endswith('/api/album/sublist') and form_dict(req).get('limit') == '1000', 'albums request'))
    _, res = rows_case(NE_SCOPE_ALBUM_TRACKS, '77', [body({'code': 200, 'album': {'id': 77}, 'songs': [json.loads(SONG_A)]})],
                       lambda r, m: expect([x['id'] for x in r['rows']] == ['1001'], 'album tracks rows'),
                       lambda req, allr: expect(req['url'].endswith('/api/v1/album/77') and req['form'] == [], 'album tracks request'))
    for sc, scope in (('sub', NE_SCOPE_DJ_SUB), ('hot', NE_SCOPE_DJ_HOT)):
        rows_case(scope, None, [body({'code': 200, 'djRadios': [{'id': 88, 'name': 'Pod', 'dj': {'nickname': 'DJ'}, 'picUrl': 'https://p'}]})],
                  lambda r, m: expect(r['rows'][0]['kind'] == NE_ROW_PODCAST and r['rows'][0]['sub'] == 'DJ', f'{sc} rows'),
                  lambda req, allr, sc=sc: expect(req['url'].endswith('/api/djradio/get/subed' if sc == 'sub' else '/api/djradio/hot/v1'), f'{sc} request'))
    rows_case(NE_SCOPE_DJ_PROGRAMS, '88', [body({'code': 200, 'programs': [{'name': 'Ep', 'mainTrackId': 1001, 'duration': 5000, 'radio': {'name': 'Pod', 'picUrl': 'https://p'}}]})],
              lambda r, m: expect(r['rows'][0]['kind'] == NE_ROW_PROGRAM and r['rows'][0]['id'] == '1001', 'program rows'),
              lambda req, allr: expect(req['url'].endswith('/api/dj/program/byradio') and form_dict(req).get('radioId') == '88' and form_dict(req).get('limit') == '50', 'programs request'))
    # playlist detail with missing tracks: two song-detail batches (32 + 1), reordered by requested trackIds
    ids = [1000 + i for i in range(33)]
    detail1 = {'code': 200, 'playlist': {'trackCount': 33, 'trackIds': [{'id': i} for i in ids], 'tracks': []}}
    songs1 = [{'id': i, 'name': f'Song {i}', 'ar': [{'name': 'A'}], 'al': {'name': 'Al', 'picUrl': 'https://a'}, 'dt': 1000} for i in reversed(ids[:32])]
    songs2 = [{'id': 1032, 'name': 'Song 1032', 'ar': [{'name': 'A'}], 'al': {'name': 'Al', 'picUrl': 'https://a'}, 'dt': 1000}]
    mm, res = rows_case(NE_SCOPE_PLAYLIST_TRACKS, '999', [body(detail1), body({'code': 200, 'songs': songs1}), body({'code': 200, 'songs': songs2})],
                        lambda r, m: expect([x['id'] for x in r['rows']] == [str(i) for i in ids] and r['rows'][0]['title'] == 'Song 1000' and r['rows'][32]['title'] == 'Song 1032',
                                            'playlist tracks are rebuilt in trackIds order across batches'),
                        lambda req, allr: expect(req['url'].endswith('/api/v6/playlist/detail') and form_dict(req).get('id') == '999', 'playlist detail request'))
    expect(len(mm.site.reqs) == 3 and all(q['url'].endswith('/api/v3/song/detail') for q in mm.site.reqs[1:])
           and [len(json.loads(form_dict(q)['c'])) for q in mm.site.reqs[1:]] == [32, 1]
           and json.loads(form_dict(mm.site.reqs[1])['c']) == [{'id': i} for i in ids[:32]], 'missing playlist tracks are fetched in 32-id song detail batches')

    # URLs: requested order, out-of-order response, downgraded level, trial and invalid flags, 32 batch
    ids = [2000 + i for i in range(32)]
    data = []
    for sid in reversed(ids):
        if sid == 2003: continue
        u = {'id': sid, 'code': 200, 'url': f'https://m7.music.126.net/{sid}.flac', 'level': 'jyeffect' if sid == 2010 else 'lossless',
             'type': 'flac', 'br': 999000, 'sr': 44100, 'size': 1000, 'expi': 600}
        if sid == 2010: u['freeTrialInfo'] = {'start': 0, 'end': 30}
        if sid == 2001: u['url'] = 'https://m7.music.126.net/bad|url.flac'
        if sid == 2002: u['level'] = 'hires'
        data.append(u)
    mm = api_m([body({'code': 200, 'data': data})], jar=JAR)
    ptrs = [mm.cstr(str(i)) for i in ids]
    arr = mm.alloc(len(ptrs) * 4)
    for i, p in enumerate(ptrs): mm.setword(arr + 4 * i, p)
    rr = s32(mm.call(PSYMS['ne_api_urls'], a0=arr, a1=len(ids), a2=5, a3=12, count=2_000_000))
    expect(rr == NE_OK and mm.call(PSYMS['ne_api_step'], count=120_000_000) == 1, 'the URL job runs')
    res = api_take(mm)
    expect(res['kind'] == K_URLS and res['gen'] == 12 and res['code'] == NE_OK and res['freed'] and len(res['urls']) == 32, f'32 URL entries returned in one result ({len(res["urls"])})')
    urls = {u['id']: u for u in res['urls']}
    expect([u['id'] for u in res['urls']] == [str(i) for i in ids], 'URL results are aligned with the requested ids, not response order')
    expect(urls['2000']['valid'] == 1 and urls['2000']['level'] == 'lossless' and urls['2000']['trial'] == 0 and urls['2000']['expi'] == 600
           and urls['2010']['valid'] == 1 and urls['2010']['level'] == 'jyeffect' and urls['2010']['trial'] == 1
           and urls['2001']['valid'] == 0 and urls['2002']['level'] == 'hires' and urls['2003']['valid'] == 0,
           'URL entries carry the actual returned level, trial/valid flags and a missing id is invalid')
    req = mm.site.reqs[0]; fd = form_dict(req)
    expect(req['url'].endswith('/api/song/enhance/player/url/v1') and fd.get('ids') == '[' + ','.join(str(i) for i in ids) + ']'
           and fd.get('level') == 'jymaster' and fd.get('encodeType') == 'flac', 'the URL request batches ids and asks the chosen level with encodeType=flac')

    # like (both states) and scrobble (startplay then play)
    for like, want in (('true', 1), ('false', 0)):
        mm = api_m([body({'code': 200})], jar=JAR)
        rr = s32(mm.call(PSYMS['ne_api_like'], a0=mm.cstr('123'), a1=want, a2=3, count=2_000_000))
        expect(rr == NE_OK and mm.call(PSYMS['ne_api_step'], count=50_000_000) == 1, f'like {like} runs')
        res = api_take(mm); req = mm.site.reqs[0]
        expect(res['kind'] == K_LIKE and res['code'] == NE_OK and res['gen'] == 3 and req['url'].endswith('/api/radio/like')
               and form_dict(req) == {'alg': 'itembased', 'trackId': '123', 'like': like, 'time': '3'}, f'like {like} request ({req["form"]})')
    mm = api_m([body({'code': 200}), body({'code': 200})], jar=JAR)
    rr = s32(mm.call(PSYMS['ne_api_scrobble'], a0=mm.cstr('123'), a1=8, count=2_000_000))
    expect(rr == NE_OK and mm.call(PSYMS['ne_api_step'], count=80_000_000) == 1, 'scrobble runs')
    res = api_take(mm)
    expect(res['kind'] == K_SCROBBLE and res['code'] == NE_OK and res['gen'] == 8 and len(mm.site.reqs) == 2
           and all(q['url'].endswith('/api/feedback/weblog') for q in mm.site.reqs)
           and json.loads(form_dict(mm.site.reqs[0])['logs'])[0]['action'] == 'startplay' and json.loads(form_dict(mm.site.reqs[1])['logs'])[0]['action'] == 'play'
           and all(str(json.loads(form_dict(q)['logs'])[0]['json']['id']) == '123' for q in mm.site.reqs), 'scrobble sends startplay then play logs to weblog')

    # logout always clears the local session (also on a network error)
    for ans in (body({'code': 200}), {'rc': 0, 'code': 500, 'body': b''}):
        mm = api_m([ans], jar=JAR); g0 = mm.call(PSYMS['ne_auth_gen'], count=100000)
        rr = s32(mm.call(PSYMS['ne_api_logout'], a0=4, count=2_000_000))
        expect(rr == NE_OK and mm.call(PSYMS['ne_api_step'], count=50_000_000) == 1, 'logout runs')
        res = api_take(mm)
        expect(res['kind'] == K_LOGOUT and res['code'] == NE_OK and res['gen'] == 4 and mm.site.reqs[0]['url'].endswith('/api/logout')
               and NE_COOKIE not in mm.fs and mm.call(PSYMS['ne_api_logged_in'], count=1_000_000) == 0
               and mm.call(PSYMS['ne_auth_gen'], count=100000) == g0 + 1, 'logout clears the cookie file, memory and bumps auth_gen even if the request fails')


def login_tests(ctx):
    """QR login flows, cookie persistence/403 handling, manual cookie import and guards."""
    expect = ctx.expect
    JAR = 'MUSIC_U=old; __csrf=oldc'
    # guards: Wi-Fi, clock, CA; a failed guard starts no worker
    m = api_m([], jar=JAR)
    expect(s32(m.call(PSYMS['ne_api_guard'], count=2_000_000)) == NE_OK, 'guard passes with Wi-Fi, clock and CA')
    m.wifi = -1; expect(s32(m.call(PSYMS['ne_api_guard'], count=2_000_000)) == NE_NOWIFI, 'guard: no Wi-Fi')
    m.wifi = 4; m.wall = 1700000000; expect(s32(m.call(PSYMS['ne_api_guard'], count=2_000_000)) == NE_NOCLOCK, 'guard: clock never set')
    m.wall = 1800000000; m.present.discard(CA); m.fs.pop(CA, None)
    expect(s32(m.call(PSYMS['ne_api_guard'], count=2_000_000)) == NE_NOCERT, 'guard: no CA bundle')
    m.wifi = 0
    m.present.add(CA)
    before_thread = m.thread
    expect(s32(m.call(PSYMS['ne_api_key'], a0=1, count=2_000_000)) == NE_NOWIFI and m.thread is before_thread and 'pthread_create' not in m.names(),
           'a guard failure refuses the command before starting a thread')

    def simple_job(m, fn, *args, count=120_000_000):
        rr = s32(m.call(fn, count=2_000_000, **{f'a{i}': v for i, v in enumerate(args)}))
        return rr, m.call(PSYMS['ne_api_step'], count=count), api_take(m)

    # QR key and poll states
    m = api_m([{'rc': 0, 'code': 200, 'body': b'{"code":200,"unikey":"kc"}'}], jar=JAR)
    rr, st, res = simple_job(m, PSYMS['ne_api_key'], 1)
    expect(rr == NE_OK and st == 1 and res['kind'] == K_KEY and res['code'] == NE_OK and res['unikey'] == 'kc' and m.site.reqs[0]['url'].endswith('/api/login/qrcode/unikey'), 'QR key request')
    for code in (801, 802, 800):
        m = api_m([{'rc': 0, 'code': 200, 'body': json.dumps({'code': code}).encode()}], jar=JAR)
        rr, st, res = simple_job(m, PSYMS['ne_api_poll_qr'], m.cstr('kc'), 4)
        expect(rr == NE_OK and st == 1 and res['kind'] == K_POLL and res['gen'] == 4 and res['code'] == NE_OK and res['login_code'] == code
               and m.site.reqs[0]['url'].endswith('/api/login/qrcode/client/login') and form_dict(m.site.reqs[0]) == {'key': 'kc', 'type': '3'}, f'QR poll {code} is a normal login_code')
    for code, want in ((-462, NE_BLOCKED), (8821, NE_BLOCKED), (8810, NE_BLOCKED)):
        m = api_m([{'rc': 0, 'code': 200, 'body': json.dumps({'code': code}).encode()}], jar=JAR)
        rr, st, res = simple_job(m, PSYMS['ne_api_poll_qr'], m.cstr('kc'), 4)
        expect(rr == NE_OK and res['kind'] == K_POLL and res['code'] == want and res['login_code'] == code, f'QR poll {code} is blocked ({res})')

    # 803: fresh Set-Cookie whitelist with MUSIC_U commits the cookie, persists it and bumps auth_gen
    ok_803 = {'rc': 0, 'code': 200, 'body': b'{"code":803}', 'head': ['Set-Cookie: MUSIC_U=secret-u; Path=/; HttpOnly', 'Set-Cookie: __csrf=csrf; Path=/',
              'Set-Cookie: BAIDUID=drop; Path=/', 'Set-Cookie: MUSIC_A_T=at; Path=/', 'Set-Cookie: MUSIC_R_T=rt; Path=/', 'Set-Cookie: MUSIC_R_U=ru; Path=/',
              'Set-Cookie: MUSIC_SNS=sns; Path=/', 'Set-Cookie: NMTID=00O' + '1' * 38 + '; Path=/']}
    m = api_m([ok_803], jar=JAR); g0 = m.call(PSYMS['ne_auth_gen'], count=100000)
    rr, st, res = simple_job(m, PSYMS['ne_api_poll_qr'], m.cstr('kc'), 2)
    expect(rr == NE_OK and res['kind'] == K_POLL and res['code'] == NE_OK and res['login_code'] == 803, f'803 with MUSIC_U succeeds ({res})')
    expect(NE_COOKIE in m.fs and b'MUSIC_U=secret-u' in m.fs[NE_COOKIE] and b'__csrf=csrf' in m.fs[NE_COOKIE] and b'MUSIC_A_T=at' in m.fs[NE_COOKIE]
           and b'BAIDUID' not in m.fs[NE_COOKIE] and b'_ntes_nuid=' in m.fs[NE_COOKIE], 'the official cookie file is written with whitelisted cookies and base cookies only')
    expect(m.call(PSYMS['ne_api_logged_in'], count=1_000_000) == 1 and m.call(PSYMS['ne_auth_gen'], count=100000) == g0 + 1, '803 logs in and bumps auth_gen')
    # 803 without a non-empty MUSIC_U fails and keeps the old cookie/auth_gen
    for head in (['Set-Cookie: __csrf=only; Path=/'], ['Set-Cookie: MUSIC_U=; Path=/']):
        mm = api_m([{'rc': 0, 'code': 200, 'body': b'{"code":803}', 'head': head}], jar=JAR); g1 = mm.call(PSYMS['ne_auth_gen'], count=100000)
        rr, st, res = simple_job(mm, PSYMS['ne_api_poll_qr'], mm.cstr('kc'), 2)
        expect(res['code'] == NE_ERR and res['login_code'] == 803 and mm.call(PSYMS['ne_api_logged_in'], count=1_000_000) == 1
               and mm.fs.get(NE_COOKIE) == JAR.encode() and mm.call(PSYMS['ne_auth_gen'], count=100000) == g1, '803 without a fresh MUSIC_U is an error and leaves the jar alone')
    # verify: same account call as account, but kind VERIFY
    prof = {'rc': 0, 'code': 200, 'body': b'{"code":200,"profile":{"userId":"42","nickname":"Nick","vipType":3},"account":{"id":42}}'}
    mm = api_m([prof], jar=JAR)
    rr, st, res = simple_job(mm, PSYMS['ne_api_verify'], 6)
    expect(rr == NE_OK and st == 1 and res['kind'] == K_VERIFY and res['code'] == NE_OK and res['gen'] == 6 and res['uid'] == '42' and res['nick'] == 'Nick' and res['vip'] == 1, 'verify returns the account')
    mm = api_m([{'rc': 0, 'code': 200, 'body': b'{"code":301}'}], jar=JAR)
    rr, st, res = simple_job(mm, PSYMS['ne_api_verify'], 6)
    expect(res['code'] == NE_AUTH and res['kind'] == K_VERIFY, 'verify with an expired login is NE_AUTH')

    # manual cookie import: success saves, bumps auth_gen and unlinks the import file; failure keeps it
    imp_txt = 'Cookie: MUSIC_U=imported-u; __csrf=ic; BAIDUID=drop\r\n'
    mm = api_m([prof], jar=JAR); mm.fs[NE_IMPORT] = imp_txt.encode(); g0 = mm.call(PSYMS['ne_auth_gen'], count=100000)
    rr, st, res = simple_job(mm, PSYMS['ne_api_import'], 7)
    expect(rr == NE_OK and st == 1 and res['kind'] == K_IMPORT and res['code'] == NE_OK and res['gen'] == 7 and res['uid'] == '42' and res['nick'] == 'Nick' and res['vip'] == 1,
           f'import verifies the account and returns it ({res})')
    req = mm.site.reqs[0]
    expect(req['url'].endswith('/api/nuser/account/get') and cookie_in(req).get('MUSIC_U') == 'imported-u' and cookie_in(req).get('__csrf') == 'ic'
           and cookie_in(req).get('_ntes_nuid') and 'BAIDUID' not in cookie_in(req), 'the import account check uses the imported whitelist plus base cookies')
    expect(NE_COOKIE in mm.fs and b'MUSIC_U=imported-u' in mm.fs[NE_COOKIE] and b'__csrf=ic' in mm.fs[NE_COOKIE] and NE_IMPORT not in mm.fs
           and mm.call(PSYMS['ne_api_logged_in'], count=1_000_000) == 1
           and mm.call(PSYMS['ne_auth_gen'], count=100000) == g0 + 1, f'a successful import writes the official cookie, removes the source and bumps auth_gen ({mm.fs.get(NE_COOKIE)})')
    mm = api_m([{'rc': 0, 'code': 200, 'body': b'{"code":301}'}], jar=JAR); mm.fs[NE_IMPORT] = imp_txt.encode(); g0 = mm.call(PSYMS['ne_auth_gen'], count=100000)
    rr, st, res = simple_job(mm, PSYMS['ne_api_import'], 7)
    expect(res['code'] == NE_AUTH and NE_IMPORT in mm.fs and mm.fs.get(NE_COOKIE) == JAR.encode()
           and mm.call(PSYMS['ne_auth_gen'], count=100000) == g0, 'a failed import keeps the source file and leaves the old session alone')
    mm = api_m([prof], jar=JAR); mm.fs[NE_IMPORT] = b'MUSIC_U=broken; BROKEN'
    rr, st, res = simple_job(mm, PSYMS['ne_api_import'], 7)
    expect(res['code'] == NE_ERR and NE_IMPORT in mm.fs and not mm.site.reqs, 'a malformed import file is refused without a request and kept')

    # logout from a logged-in machine (file removed, auth_gen bumped)
    mm = api_m([{'rc': 0, 'code': 200, 'body': b'{"code":200}'}], jar=JAR); g0 = mm.call(PSYMS['ne_auth_gen'], count=100000)
    rr, st, res = simple_job(mm, PSYMS['ne_api_logout'], 3)
    expect(res['kind'] == K_LOGOUT and res['code'] == NE_OK and NE_COOKIE not in mm.fs and mm.call(PSYMS['ne_api_logged_in'], count=1_000_000) == 0
           and mm.call(PSYMS['ne_auth_gen'], count=100000) == g0 + 1, 'logout removes the cookie file, clears the login and bumps auth_gen')


class LoginM(Machine):
    """Machine that also keeps every call across calls (the page's text is the last text set on its widget)."""
    def __init__(self):
        super().__init__()
        self.allcalls = []

    def call(self, *a, **k):
        r = super().call(*a, **k)
        self.allcalls.extend(self.calls)
        return r

    def text(self, name):
        w = self.widgets[name]
        for c in reversed(self.allcalls):
            if c[0] == 'widget_set_text_utf8' and c[1] == w:
                return c[2].encode('latin-1').decode('utf-8')
            if c[0] == 'widget_set_text_utf8' and c[1] == w:
                return c[2]
        return ''


def login_m(answers=None, jar=None):
    """A machine with the NELOGIN page widgets bound, the CA bundle, deterministic /dev/urandom and the scripted server."""
    m = LoginM()
    m.wall = 1800000000
    m.present.add(CA)
    m.fs['/dev/urandom'] = bytes(range(128))
    if jar is not None: m.fs[NE_COOKIE] = jar.encode() if isinstance(jar, str) else jar
    m.site = ApiSite(m, answers)
    m.curl_site = m.site
    names = ['btn_return', 'btn_backtoplayer', 'ne_qr_card', 'ne_qr_code', 'ne_login_status', 'ne_login_nick',
             'ne_login_vip', 'ne_login_retry', 'ne_login_import', 'ne_login_logout']
    m.widgets = {n: 0x30000000 + 0x100 * i for i, n in enumerate(names)}
    m.win = m.window
    return m


def login_open(m):
    r = m.call(PSYMS['nelogin_open'], count=20_000_000)
    t = [c for c in m.calls if c[0] == 'timer_add' and c[2] == 250]
    return r, (t[0][1] if t else 0)


def login_tick(m, tick):
    return m.call(tick, count=80_000_000)


def login_step(m):
    return m.call(PSYMS['ne_api_step'], count=120_000_000)


def shows(m, name):
    return m.props.get((m.widgets[name], 'visible'), 1) == 1


def visible_names(m):
    return {n for n in ('ne_qr_card', 'ne_qr_code', 'ne_login_status', 'ne_login_nick', 'ne_login_vip', 'ne_login_retry', 'ne_login_import', 'ne_login_logout') if shows(m, n)}


def status_now(m):
    return m.text('ne_login_status')


def login_ui_tests(ctx):
    """Sign In/account page asset, guards, QR states/poll timing/180 s timeout, 803 verify, import and logout."""
    expect = ctx.expect
    import necode
    from awtk_ui import parse as parse_ui
    asset = parse_ui(open(os.path.join(WORK, 'rootfs/release/assets/default/raw/ui/m1plus_nelogin.bin'), 'rb').read())
    W = lambda n: asset.find(n)
    card, qr = W('ne_qr_card'), W('ne_qr_code')
    expect(asset.name == 'm1plus_nelogin_page' and W('label_title').get('tr_text') == 'Sign In'
           and all(W(n) is not None for n in ('btn_return', 'btn_backtoplayer', 'ne_login_status', 'ne_login_nick', 'ne_login_vip', 'ne_login_retry', 'ne_login_import', 'ne_login_logout')),
           'the Sign In asset has the navbar, card, code, status, account and action controls')
    expect((card.x, card.y, card.w, card.h) == (16, 54, 288, 288) and (qr.x, qr.y, qr.w, qr.h) == (9, 9, 270, 270)
           and all(card.get(f'style:{st}:bg_color') == '#FFFFFF' and card.get(f'style:{st}:round_radius') == '18' for st in ('normal', 'pressed', 'focused')),
           'the white rounded NEQR_CARD 288 x 288 at x 16 holds the 270 x 270 code view 9 px inset (6 px modules, 4-module quiet zone)')
    expect(W('ne_qr_card').get('visible') == 'false' and W('ne_qr_card').get('sensitive') == 'false'
           and all(W(n).get('visible') == 'false' and W(n).get('sensitive') == 'false' for n in ('ne_login_nick', 'ne_login_vip', 'ne_login_logout')),
           'hidden widgets start invisible and insensitive')
    expect(all(W(n).y + W(n).h <= 450 and W(n).x + W(n).w <= 320 for n in ('ne_login_status', 'ne_login_nick', 'ne_login_vip', 'ne_login_retry', 'ne_login_import', 'ne_login_logout')),
           'every login control sits inside the 320 x 450 window')

    # guards: no worker thread, message shown, retry available
    for setup, key in ((lambda m: setattr(m, 'wifi', -1), 'No Wi-Fi'), (lambda m: setattr(m, 'wall', 1700000000), 'Set the date first'),
                       (lambda m: (m.present.discard(CA), m.fs.pop(CA, None)), 'Certificates missing')):
        m = login_m([{'rc': 0, 'code': 200, 'body': b'{"code":200,"unikey":"k"}'}])
        setup(m)
        rr, tick = login_open(m)
        expect(rr == 0 and tick and m.call(PSYMS['nelogin_state'], count=100000) == NL_ERROR and m.thread is None
               and 'pthread_create' not in [x[0] for x in m.calls] and not m.site.reqs and status_now(m) == key
               and shows(m, 'ne_login_retry') and shows(m, 'ne_login_import') and not shows(m, 'ne_qr_card'),
               f'guard failure displays {key!r}, shows retry/import and starts no worker ({status_now(m)})')
        expect(m.call(PSYMS['ne_api_step'], count=1_000_000) == 0, 'nothing was queued')

    # key -> SHOW_QR -> timed polls (no overlap) -> SCANNED -> EXPIRED; QR paint
    answers = [{'rc': 0, 'code': 200, 'body': b'{"code":200,"unikey":"kc"}'},
               {'rc': 0, 'code': 200, 'body': b'{"code":801}'},
               {'rc': 0, 'code': 200, 'body': b'{"code":802}'},
               {'rc': 0, 'code': 200, 'body': b'{"code":800}'}]
    m = login_m(answers)
    rr, tick = login_open(m)
    expect(rr == 0 and m.call(PSYMS['nelogin_state'], count=100000) == NL_KEY_LOADING and status_now(m) == 'Loading…'
           and shows(m, 'ne_login_status') and not shows(m, 'ne_qr_card') and m.thread is not None and tick,
           'opening without a cookie starts the QR key request in KEY_LOADING')
    expect(login_step(m) == 1 and login_tick(m, tick) is not None, 'key result arrives')
    expect(m.call(PSYMS['nelogin_state'], count=100000) == NL_SHOW_QR and shows(m, 'ne_qr_card') and shows(m, 'ne_qr_code')
           and m.text('ne_login_status') == 'Scan with NetEase Cloud Music'
           and shows(m, 'ne_login_retry') and m.site.reqs[0]['url'].endswith('/api/login/qrcode/unikey'),
           'SHOW_QR shows the card and prompt')
    # paint the QR: white paper then dark runs, all inside the 270 px view and its quiet zone
    fn, cctx = m.bound[(m.widgets['ne_qr_code'], O['EVT_AFTER_PAINT'])]
    e = m.alloc(0x30); m.u.mem_write(e, bytes(0x30)); m.setword(e + O['EVENT_PAINT_CANVAS'], m.alloc(64))
    m.fills = []; m.fill_color = 0; m.call(fn, a0=cctx, a1=e, count=20_000_000)
    fills = list(m.fills)
    rows = necode.encode('https://music.163.com/login?codekey=kc')
    dark = set()
    for col, x, y, w, h in fills[1:]:
        expect(col == 0xff000000 and y % 6 == 0 and h == 6 and w % 6 == 0 and x >= 24 and x + w <= 24 + 37 * 6 and y >= 24 and y + h <= 24 + 37 * 6, f'a dark QR run at ({x},{y},{w},{h})')
        for xx in range(x // 6, (x + w) // 6):
            dark.add((y // 6 - 4, xx - 4))
    want_dark = {(y, x) for y in range(37) for x in range(37) if rows[y][x]}
    expect(fills[0] == (0xffffffff, 0, 0, 270, 270) and dark == want_dark
           and all(0 <= y < 37 and 0 <= x < 37 for y, x in dark),
           f'the paint fills white 270 x 270 then the merged dark runs of the model inside the 4-module quiet zone ({len(fills)} fills)')
    # poll not before 2 s, then one at a time
    m.clock += 1999; m.calls = []; login_tick(m, tick)
    expect(m.call(PSYMS['ne_api_step'], count=1_000_000) == 0 and len(m.site.reqs) == 1, 'no poll before 2.0 s')
    m.clock += 1; login_tick(m, tick)   # queues one poll
    m.clock += 3000; m.calls = []; login_tick(m, tick)
    expect(login_step(m) == 1 and login_step(m) == 0 and len(m.site.reqs) == 2, 'one poll at a time: a second tick while it waits queues no other job')
    login_tick(m, tick)
    expect(m.call(PSYMS['nelogin_state'], count=100000) == NL_SHOW_QR and len(m.site.reqs) == 2
           and m.site.reqs[1]['url'].endswith('/api/login/qrcode/client/login') and form_dict(m.site.reqs[1]) == {'key': 'kc', 'type': '3'},
           'poll 801 returns SHOW_QR and asks client/login with key=kc&type=3')
    m.clock += 2000; login_tick(m, tick); login_step(m); login_tick(m, tick)
    expect(m.call(PSYMS['nelogin_state'], count=100000) == NL_SCANNED and status_now(m) == 'Scanned, confirm on phone' and shows(m, 'ne_qr_card') and shows(m, 'ne_qr_code'),
           '802 enters SCANNED with the confirmation prompt and keeps the card')
    m.clock += 2000; login_tick(m, tick); login_step(m); login_tick(m, tick)
    expect(m.call(PSYMS['nelogin_state'], count=100000) == NL_EXPIRED and status_now(m) == 'QR code expired' and shows(m, 'ne_login_retry'),
           '800 enters EXPIRED, stops polling and shows Refresh QR Code')
    m.clock += 5000; m.calls = []; login_tick(m, tick)
    expect(m.call(PSYMS['ne_api_step'], count=1_000_000) == 0 and len(m.site.reqs) == 4, 'EXPIRED sends no more polls')

    # local 180 s timeout; retry starts a new key flow
    m = login_m([{'rc': 0, 'code': 200, 'body': b'{"code":200,"unikey":"k1"}'}, {'rc': 0, 'code': 200, 'body': b'{"code":200,"unikey":"k2"}'}])
    rr, tick = login_open(m); login_step(m); login_tick(m, tick)
    m.clock += 180000
    m.calls = []; login_tick(m, tick)
    expect(m.call(PSYMS['nelogin_state'], count=100000) == NL_EXPIRED and status_now(m) == 'QR code expired', '180 s local timeout enters EXPIRED')
    m.click('ne_login_retry')
    expect(m.call(PSYMS['nelogin_state'], count=100000) == NL_KEY_LOADING and status_now(m) == 'Loading…', 'Retry starts a new key request')
    login_step(m); login_tick(m, tick)
    expect(m.call(PSYMS['nelogin_state'], count=100000) == NL_SHOW_QR and len(m.site.reqs) == 2 and m.site.reqs[1]['url'].endswith('/api/login/qrcode/unikey'), 'the retried key reaches SHOW_QR')

    # blocked -462: no auto retry, import and retry buttons are offered
    m = login_m([{'rc': 0, 'code': 200, 'body': b'{"code":200,"unikey":"kc"}'}, {'rc': 0, 'code': 200, 'body': b'{"code":-462}'}])
    rr, tick = login_open(m); login_step(m); login_tick(m, tick); m.clock += 2000; login_tick(m, tick); login_step(m); login_tick(m, tick)
    expect(m.call(PSYMS['nelogin_state'], count=100000) == NL_BLOCKED and status_now(m).startswith('NetEase requested verification')
           and shows(m, 'ne_login_retry') and shows(m, 'ne_login_import') and not shows(m, 'ne_qr_card'),
           'blocked shows the human-verification message with retry and import')
    m.clock += 5000; m.calls = []; login_tick(m, tick)
    expect(m.call(PSYMS['ne_api_step'], count=1_000_000) == 0 and len(m.site.reqs) == 2, 'blocked does not auto-retry')

    # 803 with MUSIC_U -> verify -> account success closes back to the root; missing MUSIC_U fails
    ok803 = {'rc': 0, 'code': 200, 'body': b'{"code":803}', 'head': ['Set-Cookie: MUSIC_U=secret-u; Path=/', 'Set-Cookie: __csrf=csrf; Path=/', 'Set-Cookie: BAIDUID=drop; Path=/']}
    prof = {'rc': 0, 'code': 200, 'body': b'{"code":200,"profile":{"userId":"42","nickname":"Nick","vipType":3},"account":{"id":42}}'}
    m = login_m([{'rc': 0, 'code': 200, 'body': b'{"code":200,"unikey":"kc"}'}, ok803, prof])
    rr, tick = login_open(m); login_step(m); login_tick(m, tick); m.clock += 2000; login_tick(m, tick); login_step(m); login_tick(m, tick)
    expect(m.call(PSYMS['nelogin_state'], count=100000) == NL_VERIFYING and status_now(m) == 'Verifying…' and not shows(m, 'ne_qr_card')
           and len(m.site.reqs) == 2, '803 enters VERIFYING and queues the account check')
    login_step(m); m.calls = []; login_tick(m, tick)
    expect(('navigator_back',) in m.calls and len(m.site.reqs) == 3 and m.site.reqs[2]['url'].endswith('/api/nuser/account/get')
           and NE_COOKIE in m.fs and b'MUSIC_U=secret-u' in m.fs[NE_COOKIE] and m.call(PSYMS['ne_api_logged_in'], count=1_000_000) == 1,
           'verify success writes the cookie and returns to the root page')
    m2 = login_m([{'rc': 0, 'code': 200, 'body': b'{"code":200,"unikey":"kc"}'}, {'rc': 0, 'code': 200, 'body': b'{"code":803}', 'head': ['Set-Cookie: __csrf=only; Path=/']}])
    rr, tick = login_open(m2); login_step(m2); login_tick(m2, tick); m2.clock += 2000; login_tick(m2, tick); login_step(m2); login_tick(m2, tick)
    expect(m2.call(PSYMS['nelogin_state'], count=100000) == NL_ERROR and status_now(m2) == 'Could not sign in' and len(m2.site.reqs) == 2 and NE_COOKIE not in m2.fs,
           '803 without MUSIC_U is an error, no verify request and no cookie file')

    # import: guard/error states and success closing to root
    imp_txt = b'Cookie: MUSIC_U=imported-u; __csrf=ic; BAIDUID=drop\r\n'
    m = login_m([prof]); m.wifi = -1; rr, tick = login_open(m)
    expect(m.call(PSYMS['nelogin_state'], count=100000) == NL_ERROR and m.thread is None, 'import test starts from a guarded page')
    m.wifi = 4; m.fs[NE_IMPORT] = imp_txt; g0 = m.call(PSYMS['ne_auth_gen'], count=100000)
    m.click('ne_login_import')
    expect(m.call(PSYMS['nelogin_state'], count=100000) == NL_VERIFYING and status_now(m) == 'Verifying…' and m.thread is not None, 'Import Cookie starts the worker')
    login_step(m); m.calls = []; login_tick(m, tick)
    expect(('navigator_back',) in m.calls and NE_COOKIE in m.fs and b'MUSIC_U=imported-u' in m.fs[NE_COOKIE] and NE_IMPORT not in m.fs
           and m.call(PSYMS['ne_api_logged_in'], count=1_000_000) == 1 and m.call(PSYMS['ne_auth_gen'], count=100000) == g0 + 1,
           'import success writes the cookie, removes the source and closes the page')
    m = login_m([{'rc': 0, 'code': 200, 'body': b'{"code":301}'}]); m.wifi = -1; rr, tick = login_open(m); m.wifi = 4; m.fs[NE_IMPORT] = imp_txt
    m.click('ne_login_import'); login_step(m); m.calls = []; login_tick(m, tick)
    expect(m.call(PSYMS['nelogin_state'], count=100000) == NL_ERROR and status_now(m) == 'Import failed' and NE_IMPORT in m.fs and NE_COOKIE not in m.fs
           and ('navigator_back',) not in m.calls, 'import failure keeps the source file and shows Import failed')
    m = login_m([prof]); m.wifi = -1; rr, tick = login_open(m); m.wifi = 4; m.fs[NE_IMPORT] = b'MUSIC_U=broken; BROKEN'
    m.click('ne_login_import'); login_step(m); m.calls = []; login_tick(m, tick)
    expect(m.call(PSYMS['nelogin_state'], count=100000) == NL_ERROR and status_now(m) == 'Import failed' and NE_IMPORT in m.fs and len(m.site.reqs) == 0,
           'malformed import file fails without a request and is kept')

    # logged-in account view, rescan, logout confirm and cleanup
    m = login_m([prof, {'rc': 0, 'code': 200, 'body': b'{"code":200}'}], jar='MUSIC_U=token; __csrf=c')
    rr, tick = login_open(m)
    expect(m.call(PSYMS['nelogin_state'], count=100000) == NL_LOGGED_IN_VIEW and shows(m, 'ne_login_nick') and shows(m, 'ne_login_vip')
           and shows(m, 'ne_login_logout') and not shows(m, 'ne_qr_card') and not shows(m, 'ne_login_status')
           , 'a saved login opens the account view')
    login_step(m); login_tick(m, tick)
    expect(m.text('ne_login_nick') == 'Nick'
           and m.text('ne_login_vip') == 'VIP member'
           and m.text('ne_login_retry') == 'Scan Again',
           'the account view shows nickname, VIP membership and Scan Again')
    m.confirm_yes = False; m.calls = []; m.click('ne_login_logout')
    expect(m.site.reqs and len(m.site.reqs) == 1 and NE_COOKIE in m.fs, 'answering No to logout changes nothing')
    m.confirm_yes = True; g0 = m.call(PSYMS['ne_auth_gen'], count=100000); m.click('ne_login_logout')
    expect(len(m.site.reqs) == 1, 'answering Yes queues logout')
    login_step(m); m.calls = []; login_tick(m, tick)
    expect(all(q['url'].endswith('/api/logout') for q in m.site.reqs[1:]) and ('navigator_back',) in m.calls and NE_COOKIE not in m.fs
           and m.call(PSYMS['ne_api_logged_in'], count=1_000_000) == 0 and m.call(PSYMS['ne_auth_gen'], count=100000) == g0 + 1,
           'logout calls /api/logout, clears the file and login, bumps auth_gen and returns to root')
    # retry from the account view switches to QR sign-in for another account
    m = login_m([prof, {'rc': 0, 'code': 200, 'body': b'{"code":200,"unikey":"new"}'}], jar='MUSIC_U=token; __csrf=c')
    rr, tick = login_open(m); login_step(m); login_tick(m, tick)
    m.click('ne_login_retry')
    expect(m.call(PSYMS['nelogin_state'], count=100000) == NL_KEY_LOADING and not shows(m, 'ne_login_nick') and status_now(m) == 'Loading…',
           'Scan Again leaves the account view for KEY_LOADING')
    login_step(m); login_tick(m, tick)
    expect(m.call(PSYMS['nelogin_state'], count=100000) == NL_SHOW_QR and len(m.site.reqs) == 2, 'the new sign-in reaches SHOW_QR')

    # closing the page removes the timer; late worker results and an old tick touch no widget
    m = login_m([{'rc': 0, 'code': 200, 'body': b'{"code":200,"unikey":"kc"}'}])
    rr, tick = login_open(m)
    dfn, dctx = m.bound[(m.win, O['EVT_DESTROY'])]
    m.calls = []; m.call(dfn, a0=dctx, a1=0, count=5_000_000)
    expect(('timer_remove',) in [x[:1] for x in m.calls] or any(x[0] == 'timer_remove' for x in m.calls), 'destroy removes the page timer')
    expect(m.call(PSYMS['nelogin_state'], count=100000) == NL_IDLE, 'destroy clears the page state')
    login_step(m); m.calls = []; login_tick(m, tick)
    expect(not any(x[0].startswith('widget_') for x in m.calls), 'a late tick after close touches no widget')
    rr2, tick2 = login_open(m)
    expect(rr2 == 0 and tick2 and m.call(PSYMS['nelogin_state'], count=100000) == NL_KEY_LOADING, 'the page can open again after destroy')


SECTIONS = [registry_tests, qr_tests, parse_tests, cookie_tests, format_tests, http_tests, api_tests, login_tests, login_ui_tests]
